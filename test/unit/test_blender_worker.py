"""Isolated spool protocol. No Blender installation or shared project path required."""

import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import zipfile
import zlib

from test_blender_shots import ROOT, ShotCase, c
from blender_shots import jobs, local


def synthetic_probe(executable, *, pin=None, offline=False, deadline=None):
    return {"selected": {"path": "unused", "version": pin or "5.2.0"}, "reason": "synthetic"}


def synthetic_execute(executable, folder, spec, seconds, *, sample=False):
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
                  backend=spec["backend"], frame_seconds=[.5], configured=["CPU"], active="unknown")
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
            self.assertEqual({k: v for k, v in probe.call_args.kwargs.items() if k != "deadline"},
                             {"pin": "5.2.0", "offline": False})

    def test_order_and_return_must_match_the_pinned_version(self):
        data = dict(self.data, release="5.3.1")
        with self.assertRaises(ValueError):
            jobs.validate_order(dict(data, release="5.3.1 Beta"), 60)
        jobs.receive(self.root, data, 60)
        with patch.object(jobs, "probe", synthetic_probe), patch.object(jobs, "execute", synthetic_execute):
            with self.assertRaisesRegex(ValueError, "changed during execution"):
                jobs.work(self.root, self.identifier, None, 60)

    def work(self, execute=synthetic_execute, probe=synthetic_probe, **options):
        with patch.object(jobs, "probe", probe), patch.object(jobs, "execute", execute):
            return jobs.work(self.root, self.identifier, None, 60, **options)

    def test_transferred_attempt_is_exclusive_until_retired(self):
        pending = c.directory(self.project, "layers", "draft") / "pending.json"
        before = pending.read_bytes()
        with self.assertRaisesRegex(ValueError, "retire"):
            local.begin(self.project, "layers", "draft")
        with self.assertRaises(ValueError):
            jobs.export(self.project, "layers", "draft")
        self.assertEqual(pending.read_bytes(), before)
        with self.assertRaises(ValueError):
            jobs.retire(self.project, "layers", "draft", "0" * 32)
        unconfirmed = subprocess.run(self.cli + ["retire", "layers", "--stage", "draft", self.identifier],
                                     capture_output=True)
        self.assertEqual(unconfirmed.returncode, 2)
        self.assertTrue(pending.exists())
        self.command("retire", "layers", "--stage", "draft", self.identifier, "--confirmed-stopped")
        self.assertEqual((pending.parent / f"retired-{self.identifier}.json").read_bytes(), before)
        self.assertNotEqual(jobs.export(self.project, "layers", "draft")["id"], self.identifier)

    def test_local_attempt_is_not_exported_as_a_transfer(self):
        jobs.retire(self.project, "layers", "draft", self.identifier)
        local.begin(self.project, "layers", "draft")
        local.begin(self.project, "layers", "draft")
        with self.assertRaisesRegex(ValueError, "never transferred"):
            jobs.export(self.project, "layers", "draft", retry=True)

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_spool_is_private_despite_a_permissive_umask(self):
        spool = self.root / "new" / "spool"
        previous = os.umask(0o022)
        try:
            jobs.receive(spool, self.data, 60)
        finally:
            os.umask(previous)
        self.assertEqual((spool / self.identifier).stat().st_mode & 0o777, 0o700)
        (spool / self.identifier).chmod(0o755)
        with self.assertRaisesRegex(ValueError, "open to other users"):
            jobs.receive(spool, self.data, 60)

    def test_dead_worker_is_recovered_only_when_confirmed(self):
        jobs.receive(self.root, self.data, 60)
        folder = self.root / self.identifier
        c.write(folder / "state.json", {"state": "running", "remaining": 60, "started": time.time()})
        for owner in ("execution", "renderer"):  # A live worker, then a renderer that outlived it.
            with c.locked(folder / owner):
                self.assertIs(jobs.status(self.root, self.identifier)["stopped"], False)
                self.assertEqual(jobs.cancel(self.root, self.identifier, stopped=os.name != "nt" or owner == "execution")
                                 ["state"], "cancelling")
        with self.assertRaises(ValueError):
            jobs.cleanup(self.root, self.identifier)
        self.assertEqual(jobs.cancel(self.root, self.identifier, stopped=True)["state"], "cancelled")
        self.assertEqual(jobs.cleanup(self.root, self.identifier)["state"], "cleaned")

    def test_resume_refuses_another_build_of_the_same_release(self):
        def probe(build):
            return lambda *_, **__: {"selected": {"path": "x", "version": "5.2.0", "build": build}, "reason": ""}

        jobs.receive(self.root, self.data, 60)
        with self.assertRaises(TimeoutError):
            self.work(Mock(side_effect=TimeoutError), probe("aaa"))
        execute = Mock()
        with self.assertRaisesRegex(ValueError, "build changed"):
            self.work(execute, probe("bbb"), resume=True)
        execute.assert_not_called()
        self.assertEqual(self.work(probe=probe("aaa"), resume=True)["state"], "done")

    def test_cache_scan_honours_cancellation_and_the_deadline(self):
        folder = self.root / "job"
        folder.mkdir()
        with patch.object(local, "invoke") as invoke:
            with self.assertRaisesRegex(ValueError, "exhausted"):
                local.execute("unused", folder, self.data["spec"], 0)
            (folder / "cancelled").touch()
            with self.assertRaisesRegex(ValueError, "cancelled"):
                local.execute("unused", folder, self.data["spec"], 60)
            invoke.assert_not_called()

    def test_terminal_state_survives_a_concurrent_command(self):
        jobs.receive(self.root, self.data, 60)
        held, waiting = threading.Event(), []

        def hold():
            with c.locked(self.root / self.identifier):
                held.set()
                time.sleep(.3)

        def execute(*args, **options):
            waiting.append(threading.Thread(target=hold))
            waiting[0].start()
            held.wait(5)
            return synthetic_execute(*args, **options)

        self.assertEqual(self.work(execute)["state"], "done")
        waiting[0].join()

    def test_audit_allowance_follows_the_shot_length(self):
        spec = self.data["spec"]
        self.assertLess(jobs.largest("response.json", spec), 1_000_000)
        self.assertEqual(jobs.largest("response.json", dict(spec, frames=36000)), 128_000_000)
        jobs.receive(self.root, self.data, 60)
        self.work()
        report = self.root / self.identifier / "response.json"
        c.write(report, dict(c.read(report), padding="x" * 1_000_000))
        bundle = io.BytesIO()
        jobs.collect(self.root, self.identifier, bundle)
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(ValueError, "oversized"):
            jobs.verify_bundle(self.data, bundle, Path(folder))

    def test_sample_reports_cost_and_spends_the_same_budget(self):
        jobs.receive(self.root, self.data, 60)

        def execute(*args, sample, **options):
            self.assertTrue(sample)
            time.sleep(.05)
            return synthetic_execute(*args, **options)

        result = self.work(execute, sample=True)
        self.assertEqual((result["state"], result["sample_seconds"], result["configured"]), ("ready", .5, ["CPU"]))
        self.assertLessEqual(result["remaining"], 59.96)
        self.assertEqual(self.work()["state"], "done")

    def test_cancel_during_discovery_stops_the_render(self):
        jobs.receive(self.root, self.data, 60)
        execute = Mock()

        def probe(*args, **options):
            self.assertEqual(jobs.cancel(self.root, self.identifier)["state"], "cancelling")
            return synthetic_probe(*args, **options)

        with self.assertRaisesRegex(ValueError, "cancelled"):
            self.work(execute, probe)
        execute.assert_not_called()
        self.assertEqual(jobs.status(self.root, self.identifier)["state"], "cancelled")

    def test_discovery_spends_the_job_budget_even_when_it_fails(self):
        jobs.receive(self.root, self.data, 60)
        budgets = []

        def probe(*_, deadline, **__):
            budgets.append(deadline - time.monotonic())
            time.sleep(.05)
            return {"selected": None, "reason": "none installed"}

        with self.assertRaisesRegex(ValueError, "none installed"):
            self.work(probe=probe)
        state = jobs.status(self.root, self.identifier)
        self.assertEqual(state["state"], "ready")
        self.assertLessEqual(state["remaining"], 59.96)
        # Two readings on one tick of a coarse clock can round to just over 60.
        self.assertLess(budgets[0], 60.001)
        folder = self.root / self.identifier
        c.write(folder / "state.json", dict(c.read(folder / "state.json"), remaining=0))
        with self.assertRaisesRegex(ValueError, "exhausted"):
            self.work(probe=probe)
        self.assertEqual(len(budgets), 1)

    def test_cancelling_an_unknown_order_blocks_its_late_arrival(self):
        self.assertEqual(jobs.status(self.root, self.identifier)["state"], "absent")
        self.assertEqual(jobs.cancel(self.root, self.identifier)["state"], "cancelled")
        self.assertEqual(jobs.receive(self.root, self.data, 60)["state"], "cancelled")
        with self.assertRaises(ValueError):
            self.work()

    @unittest.skipIf(os.name == "nt", "inherited locks are POSIX")
    def test_orphaned_renderer_keeps_the_job_owned(self):
        folder = self.root / "job"
        folder.mkdir()
        with c.locked(folder / "renderer") as lock:
            orphan = subprocess.Popen(["sleep", "30"], pass_fds=(lock.fileno(),))
        try:
            self.assertFalse(jobs.halted(folder, confirmed=True))
        finally:
            orphan.kill()
            orphan.wait()
        self.assertTrue(jobs.halted(folder))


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
