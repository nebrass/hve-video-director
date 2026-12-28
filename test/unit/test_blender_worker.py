"""Isolated spool protocol. No Blender installation or shared project path required."""

import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile
import zlib

from test_blender_shots import ROOT, ShotCase, c
from blender_shots import jobs


def synthetic_probe(executable, *, pin=None, offline=False):
    return {"selected": {"path": "unused", "version": pin or "5.2.0"}, "reason": "synthetic"}


def synthetic_execute(executable, folder, spec, seconds):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    w, h = spec["width"], spec["height"]
    image = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
             + chunk(b"IDAT", zlib.compress((b"\0" + b"\x20\x80\x90"*w)*h)) + chunk(b"IEND", b""))
    hashes, samples = {}, []
    for i in range(1, spec["frames"]+1):
        p = folder / f"{i:06}.png"
        p.write_bytes(image)
        hashes[str(i)] = c.checksum(p)
        samples.append(dict(frame=i, bounds=[.2, .2, .8, .8], camera=[0, i, 0], lens=40+i))
    report = dict(version="5.2.0", passed=True, reopened=True, failures=[], samples=samples,
                  backend=spec["backend"])
    c.write(folder / "response.json", report)
    c.write(folder / "frames.json", hashes)
    (folder / "shot.blend").write_bytes(b"BLENDER synthetic fixture")
    return report


class WorkerTests(ShotCase):
    def setUp(self):
        super().setUp()
        self.approve()
        self.tmp = tempfile.TemporaryDirectory(prefix="worker with spaces ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = jobs.export(self.project, "layers", "draft")
        self.identifier = self.data["id"]

    def test_submit_is_idempotent_and_rejects_drift_or_over_budget(self):
        self.assertNotIn(str(self.project), json.dumps(self.data))
        self.assertNotIn("layers", json.dumps(self.data))
        self.assertEqual(self.data, jobs.export(self.project, "layers", "draft", retry=True))
        with self.assertRaises(ValueError):
            jobs.export(self.project, "layers", "draft")
        first = jobs.receive(self.root, self.data, 60)
        self.assertEqual(jobs.receive(self.root, self.data, 60), first)
        for change in ({"seconds": 61}, {"seconds": 10}, {"id": "../path"}, {"builder": "other"},
                       {"script": "untrusted"}, {"spec": dict(self.data["spec"], assets=["../a"])}):
            with self.assertRaises(ValueError):
                jobs.receive(self.root, dict(self.data, **change), 60)
        self.assertEqual(jobs.cancel(self.root, self.identifier)["state"], "cancelled")
        with self.assertRaises(ValueError):
            jobs.work(self.root, self.identifier, "unused", 60)
        sentinel = self.root / "shared"
        sentinel.write_text("other workload")
        jobs.cleanup(self.root, self.identifier)
        self.assertEqual(jobs.receive(self.root, self.data, 60)["state"], "cleaned")
        self.assertTrue(sentinel.exists())

    def test_bundle_rejects_incomplete_foreign_and_damaged_output(self):
        jobs.receive(self.root, self.data, 60)
        with patch.object(jobs, "probe", synthetic_probe), patch.object(jobs, "execute", synthetic_execute):
            jobs.work(self.root, self.identifier, "unused", 60)
        bundle = io.BytesIO()
        jobs.collect(self.root, self.identifier, bundle)
        for bad in ("gap", "escape", "corrupt", "other"):
            stream = io.BytesIO()
            with zipfile.ZipFile(bundle) as src, zipfile.ZipFile(stream, "w") as dst:
                for name in src.namelist():
                    if bad == "gap" and name == "000001.png":
                        continue
                    payload = src.read(name)
                    if bad == "corrupt" and name == "000002.png":
                        payload = payload[:-10]
                    if bad == "other" and name == "receipt.json":
                        payload = json.dumps(dict(json.loads(payload), order="foreign")).encode()
                    dst.writestr(name, payload)
                if bad == "escape":
                    dst.writestr("../unexpected", "no")
            with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
                jobs.verify_bundle(self.data, stream, Path(directory))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_separate_worker_roundtrip(self):
        # Use the same stdio commands as an independent host. Replace only the Blender executable.
        for folder in ("scripts", "compat/blender"):
            shutil.copytree(ROOT / folder, self.root / folder, ignore=shutil.ignore_patterns("__pycache__"))
        cmd = [sys.executable, "-B", "scripts/blender_worker.py", "--root", "spool"]
        submitted = subprocess.check_output(cmd + ["submit"], input=c.canonical(self.data), cwd=self.root)
        self.assertEqual(json.loads(submitted)["state"], "ready")
        with patch.object(jobs, "probe", synthetic_probe), patch.object(jobs, "execute", synthetic_execute):
            jobs.work(self.root / "spool", self.identifier, "unused", 60)
        output = subprocess.check_output(cmd + ["fetch", self.identifier], cwd=self.root)
        seal = jobs.accept(self.project, "layers", "draft", io.BytesIO(output))
        self.assertEqual(seal["frames"], 111)
        self.assertEqual(self.run_cli("stamp", "phase-2").returncode, 0)
        with self.assertRaises(FileNotFoundError):
            jobs.accept(self.project, "layers", "draft", io.BytesIO(output))

    def test_interrupted_work_requires_the_same_release(self):
        jobs.receive(self.root, self.data, 60)
        with patch.object(jobs, "probe", synthetic_probe), patch.object(jobs, "execute", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                jobs.work(self.root, self.identifier, None, 60)
        with patch.object(jobs, "probe", return_value={"selected": None, "reason": "missing pin"}) as probe:
            with self.assertRaisesRegex(ValueError, "missing pin"):
                jobs.work(self.root, self.identifier, None, 60, resume=True)
            probe.assert_called_once_with(None, pin="5.2.0", offline=False)

    def test_order_and_return_must_match_the_pinned_version(self):
        data = dict(self.data, release="5.3.1")
        with self.assertRaises(ValueError):
            jobs.validate_order(dict(data, release="5.3.1 Beta"), 60)
        jobs.receive(self.root, data, 60)
        with patch.object(jobs, "probe", synthetic_probe), patch.object(jobs, "execute", synthetic_execute):
            with self.assertRaisesRegex(ValueError, "changed during execution"):
                jobs.work(self.root, self.identifier, None, 60)


def live_roundtrip(binary):
    case = WorkerTests("test_separate_worker_roundtrip")
    case.setUp()
    try:
        for folder in ("scripts", "compat/blender"):
            shutil.copytree(ROOT / folder, case.root / folder, ignore=shutil.ignore_patterns("__pycache__"))
        cmd = [sys.executable, "-B", "scripts/blender_worker.py", "--root", "spool"]
        if binary is not None:
            cmd += ["--blender", str(binary.resolve(strict=True))]
        started = time.monotonic()
        for _ in range(2):
            subprocess.run(cmd + ["submit"], input=c.canonical(case.data), cwd=case.root, check=True)
        with subprocess.Popen(cmd + ["run", case.identifier], cwd=case.root) as proc:
            time.sleep(.7)
            subprocess.run(cmd + ["status", case.identifier], cwd=case.root, check=True)
            if proc.wait(timeout=90):
                raise RuntimeError("worker failed")
        output = subprocess.check_output(cmd + ["fetch", case.identifier], cwd=case.root)
        seal = jobs.accept(case.project, "layers", "draft", io.BytesIO(output))
        case.command("check", "layers", "--stage", "draft")
        subprocess.run(cmd + ["cleanup", case.identifier], cwd=case.root, check=True)
        print({"seconds": time.monotonic()-started, "sent": len(c.canonical(case.data)),
               "received": len(output), "seal": seal})
    finally:
        case.tearDown()
        case.doCleanups()


if __name__ == "__main__":
    if len(sys.argv) in (2, 3) and sys.argv[1] == "--live":
        live_roundtrip(Path(sys.argv[2]) if len(sys.argv) == 3 else None)
    else:
        unittest.main()
