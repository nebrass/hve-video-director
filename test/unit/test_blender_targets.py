"""Offline target matrix; transport and pricing are synthetic unless explicitly run live."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import patch

from test_blender_shots import OPTIONS, ShotCase, c
from test_blender_worker import synthetic_execute, synthetic_probe
from blender_shots import jobs, targets
from blender_shots.local import begin


def policy(*routes, **overrides):
    values = dict(targets=[dict(name=name, transport=name, queue_seconds=0, mbps=1000) for name in routes],
                  backends=["CPU", "METAL"], multi_gpu=False, hybrid=False, local_only=False,
                  expires=int(time.time())+1800, probe_seconds=25, max_cents=0)
    return dict(values, **overrides)


class SimulatedTarget:
    def __init__(self, folder, seconds=.05, lose_ack=False):
        self.root = folder
        self.info = dict(protocol=1, version="5.2.0", cycle="release",
                         operations=list(targets.OPERATIONS), builder=c.builder(),
                         cycles={"METAL": ["GPU 0", "GPU 1"]}, environment="a"*64, limit=600, cents=0)
        self.seconds = seconds
        self.calls = []
        self.lose_ack = lose_ack

    def call(self, action, *, data=None, identifier=None, output=None, **kwargs):
        self.calls.append(action)
        if action == "capabilities":
            return self.info
        if action == "measure":
            jobs.validate_order(data, 600)
            if data["release"] != self.info["version"]:
                raise ValueError("measurement changed versions")
            return dict(activity="render-tested", spec=c.identity(data["spec"]), seconds=self.seconds,
                        bytes_per_frame=20000, startup=1, discovery=1, version=self.info["version"])
        if action == "submit":
            result = jobs.receive(self.root, data, 600)
            if self.lose_ack:
                raise TimeoutError("simulated acknowledgement loss")
            return result
        if action == "run":
            with patch.object(targets, "environment", return_value=self.info), \
                    patch.object(jobs, "probe", synthetic_probe), \
                    patch.object(jobs, "execute", synthetic_execute):
                return jobs.work(self.root, identifier, "unused", 600, cents=self.info["cents"],
                                 resume=kwargs.get("resume", False))
        if action == "fetch":
            return jobs.collect(self.root, identifier, output)
        if action == "cancel" and self.root is None:
            return {"state": "cancelled"}
        return {"status": jobs.status, "cancel": jobs.cancel, "cleanup": jobs.cleanup}[action](self.root, identifier)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.spec = c.make_spec(dict(canvas="1920x1080", frames=90, start=0, end=3), OPTIONS, "draft")
        self.task = dict(spec=self.spec, seconds=90)

    def test_eligibility_before_transfer(self):
        remote = SimulatedTarget(None)
        for invalid in (dict(local_only=True), dict(expires=1), dict(max_cents=-1)):
            with self.assertRaises(ValueError):
                targets.plan(self.task, policy("ssh", **invalid), lambda _: remote)
        self.assertEqual(remote.calls, [])
        for gap in (dict(operations=["inference"]), dict(cents=5), dict(cents=None),
                    dict(builder="unknown"), dict(limit=0)):
            remote = SimulatedTarget(None)
            remote.info.update(gap)
            result = targets.plan(self.task, policy("ssh"), lambda _: remote)
            self.assertIsNone(result["selected"])
            self.assertEqual(remote.calls, ["capabilities"])

    def test_end_to_end_estimates_and_platform_independence(self):
        for local, external, delay, winner in (
            (.08, .01, 0, "ssh"), (.01, .01, 0, "local"), (.08, .01, 10, "local"),
        ):
            grant = policy("local", "ssh")
            grant["targets"][1]["queue_seconds"] = delay
            hosts = {"local": SimulatedTarget(None, local), "ssh": SimulatedTarget(None, external)}
            hosts["ssh"].info.update(os="Linux", arch="aarch64")
            result = targets.plan(self.task, grant, lambda t: hosts[t["name"]])
            self.assertEqual(result["selected"]["target"]["name"], winner)
        slow = targets.plan(self.task, policy("local"), lambda _: SimulatedTarget(None, seconds=100))
        self.assertIsNone(slow["selected"])

    def test_multi_device_and_hybrid_are_opt_in(self):
        for name in ("CUDA", "METAL", "OPTIX", "HIP", "ONEAPI"):
            info = {"cycles": {name: ["a", "b"]}}
            single = policy("local", backends=[name])
            self.assertEqual([s["devices"] for s in targets.variants(self.spec, info, single)], [[0], [1]])
            mixed = dict(single, multi_gpu=True, hybrid=True)
            sets = [c.validate_spec(s)["devices"] for s in targets.variants(self.spec, info, mixed)]
            self.assertIn([0, 1, -1], sets)
        self.assertEqual(list(targets.variants(self.spec, {"cycles": {}},
                                              policy("local", backends=["EEVEE", "CUDA"]))), [])

    def test_newest_eligible_release_precedes_speed_and_respects_resume(self):
        hosts = {"local": SimulatedTarget(None, .01), "ssh": SimulatedTarget(None, .1)}
        hosts["ssh"].info["version"] = "5.10.1"
        hosts["local"].info["version"] = "5.9.4 LTS"
        grant = policy("local", "ssh")
        def connect(target):
            return hosts[target["name"]]
        fresh = targets.plan(self.task, grant, connect)
        self.assertEqual(fresh["selected"]["target"]["name"], "ssh")
        hosts["ssh"].calls.clear()
        resumed = targets.plan(dict(self.task, release="5.9.4 LTS"), grant, connect)
        self.assertEqual(resumed["selected"]["target"]["name"], "local")
        self.assertEqual(hosts["ssh"].calls, ["capabilities"])
        hosts["ssh"].info["cycle"] = "beta"
        self.assertEqual(targets.plan(self.task, grant, connect)["selected"]["target"]["name"], "local")
        hosts["ssh"].info.update(cycle="release", version="5.10.2 RC")
        self.assertEqual(targets.plan(self.task, grant, connect)["selected"]["target"]["name"], "local")

    def test_ssh_has_fixed_entry_point_and_no_remote_paths(self):
        target = policy("ssh")["targets"][0]
        for alias in ("-oOptions", "a b", "https://host", "id@target"):
            with self.assertRaises(ValueError):
                targets.Transport(dict(target, name=alias), Path("."))
        transport = targets.Transport(target, Path("."))
        self.assertEqual(transport.prefix[-2:], ["ssh", "hve-blender-worker"])
        with self.assertRaises(ValueError):
            transport.call("run", identifier="../other")


class DispatchTests(ShotCase):
    def setUp(self):
        super().setUp()
        self.approve()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.remote = SimulatedTarget(Path(self.temp.name), seconds=.01, lose_ack=True)
        self.local = SimulatedTarget(None, seconds=.25)
        self.where = (self.project, "layers", "draft")

    def control(self, action):
        return targets.control(*self.where, action,
                               lambda t: self.remote if t["name"] == "ssh" else self.local)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_faster_external_job_reconciles_lost_ack_without_second_submission(self):
        self.remote.info["cents"] = 24
        grant = targets.authorize(*self.where, policy("local", "ssh", max_cents=24))
        with self.assertRaises(TimeoutError):
            self.control("dispatch")
        self.assertNotIn("submit", self.local.calls)
        with self.assertRaises(ValueError):
            self.control("dispatch")
        with self.assertRaises(ValueError):
            begin(*self.where)
        result = self.control("resume")
        self.assertEqual(result["state"], "accepted")
        self.assertEqual(result["id"], grant["id"])
        self.assertEqual(self.remote.calls.count("submit"), 1)
        self.assertEqual(self.remote.calls.count("run"), 1)
        self.assertEqual(self.control("cleanup")["state"], "cleaned")

    def test_revoke_and_cancel_after_disconnect(self):
        targets.authorize(*self.where, policy("ssh"))
        with self.assertRaises(TimeoutError):
            self.control("dispatch")
        self.assertEqual(self.control("revoke")["state"], "cancelled")
        with self.assertRaises(ValueError):
            self.control("resume")
        self.assertEqual(self.control("cleanup")["state"], "cleaned")
        self.assertNotIn("run", self.remote.calls)

    def test_no_probe_before_approval_or_after_decline(self):
        self.command("decline", "--confirmed")
        with self.assertRaises(ValueError):
            targets.authorize(*self.where, policy("ssh"))
        self.assertFalse(self.remote.calls)

    def test_changed_project_lock_stops_dispatch_after_a_plan(self):
        targets.authorize(*self.where, policy("ssh"))
        self.control("plan")
        targets.releases.remember(self.project, "5.3.1")
        with self.assertRaisesRegex(ValueError, "release changed"):
            self.control("dispatch")
        self.assertNotIn("submit", self.remote.calls)

    def test_worker_change_blocks_run_after_measurement(self):
        targets.authorize(*self.where, policy("ssh"))
        with self.assertRaises(TimeoutError):
            self.control("dispatch")
        self.remote.info["environment"] = "b"*64
        with self.assertRaisesRegex(ValueError, "runtime changed"):
            self.control("resume")
        self.assertNotIn("fetch", self.remote.calls)

    def record(self, **changes):
        path = c.directory(*self.where) / "dispatch.json"
        if changes:
            c.write(path, dict(c.read(path), **changes))
        return c.read(path)

    def reserve(self, *routes):
        targets.authorize(*self.where, policy(*routes or ("ssh",)))
        with self.assertRaises(TimeoutError):
            self.control("dispatch")

    def test_revocation_survives_an_unreachable_target(self):
        self.reserve()
        with self.assertRaises(OSError):
            targets.control(*self.where, "revoke", unittest.mock.Mock(side_effect=OSError))
        self.assertEqual(self.record()["state"], "revoked")
        with self.assertRaises(ValueError):
            self.control("resume")
        with self.assertRaisesRegex(ValueError, "clean up"):
            (c.directory(*self.where) / "pending.json").unlink()
            targets.authorize(*self.where, policy("ssh"))
        self.control("revoke")
        self.assertEqual(self.control("cleanup")["state"], "cleaned")
        targets.authorize(*self.where, policy("ssh"))

    def test_revoke_stops_a_sample_in_flight(self):
        targets.authorize(*self.where, policy("ssh"))
        measure = self.remote.call

        def call(action, **options):
            if action == "measure":
                self.assertEqual(self.record()["probes"][0]["id"], options["data"]["id"])
                self.assertEqual(self.control("revoke")["state"], "revoked")
                self.assertEqual(jobs.receive(self.remote.root, options["data"], 600)["state"], "cancelled")
            return measure(action, **options)

        with patch.object(self.remote, "call", call), self.assertRaises(ValueError):
            self.control("plan")
        self.assertEqual((self.record()["state"], self.record()["probes"]), ("revoked", []))
        self.assertEqual(self.remote.calls.count("measure"), 1)

    def test_unconfirmed_sample_stays_on_the_grant(self):
        targets.authorize(*self.where, policy("ssh"))
        reach = self.remote.call

        def call(action, **options):
            if action in ("measure", "cancel"):
                raise TimeoutError
            return reach(action, **options)

        with patch.object(self.remote, "call", call):
            self.assertIsNone(self.control("plan")["selected"])
            with self.assertRaises(TimeoutError):
                self.control("revoke")
        self.assertEqual(len(self.record()["probes"]), 1)
        with self.assertRaisesRegex(ValueError, "revoke the prior"):
            targets.authorize(*self.where, policy("ssh"))
        self.control("revoke")
        targets.authorize(*self.where, policy("ssh"))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_resume_after_every_interrupted_step(self):
        targets.authorize(*self.where, policy("ssh"))
        reach, folder = self.remote.call, c.directory(*self.where)
        self.remote.lose_ack = False

        def lost(action, **options):
            if action == "submit":
                raise TimeoutError("never delivered")
            return reach(action, **options)

        with patch.object(self.remote, "call", lost), self.assertRaises(TimeoutError):
            self.control("dispatch")
        (folder / "pending.json").unlink()  # Stopped between the two reservation writes.
        with patch.object(targets, "finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.control("resume")  # Same order delivered, rendered and imported, but not recorded.
        self.assertEqual(self.remote.calls.count("submit"), 1)
        self.assertFalse((folder / "pending.json").exists())
        self.assertEqual(self.record()["state"], "unknown")
        self.assertEqual(self.control("resume")["state"], "accepted")
        self.assertEqual(self.remote.calls.count("run"), 1)
        self.assertEqual(self.control("cleanup")["state"], "cleaned")

    def test_undelivered_reservation_can_be_closed_but_a_lost_one_stays_blocked(self):
        self.reserve()
        shutil.rmtree(self.remote.root / self.record()["id"])
        self.record(acknowledged=True)
        for action in ("resume", "status", "cancel"):
            with self.assertRaisesRegex(ValueError, "lost"):
                self.control(action)
        shutil.rmtree(self.remote.root / self.record()["id"])
        self.record(acknowledged=False)
        self.assertEqual(self.control("status")["state"], "absent")
        self.assertEqual(self.control("cancel")["state"], "cancelled")
        self.assertEqual(self.control("cleanup")["state"], "cleaned")
        targets.authorize(*self.where, policy("ssh"))

    @unittest.skipUnless(os.name != "nt" and shutil.which("ffmpeg") and shutil.which("ffprobe"), "POSIX, ffmpeg")
    def test_dead_worker_is_resumed_only_once_it_has_stopped(self):
        self.reserve()
        job = self.remote.root / self.record()["id"]
        c.write(job / "state.json", {"state": "running", "remaining": 60, "started": time.time()})
        with c.locked(job / "renderer"):
            self.assertEqual(self.control("resume")["state"], "running")
        self.assertNotIn("run", self.remote.calls)
        self.assertEqual(self.control("resume")["state"], "accepted")


class ExchangeTests(unittest.TestCase):
    def exchange(self, code, *, timeout=20, limit=1000):
        sink = io.BytesIO()
        targets.exchange([sys.executable, "-c", code], b"{}", sink, timeout, limit)
        return sink.getvalue()

    def test_response_is_bounded_and_failures_are_reported(self):
        self.assertEqual(self.exchange("import sys; print(sys.stdin.read())").strip(), b"{}")
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.exchange("import sys\nwhile True: sys.stdout.write('x' * 65536)")
        with self.assertRaises(subprocess.CalledProcessError):
            self.exchange("raise SystemExit(3)")

    @unittest.skipIf(os.name == "nt", "process groups are POSIX")
    def test_timeout_ends_the_renderer_with_its_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid = Path(tmp) / "pid"
            code = ("import subprocess, time; p = subprocess.Popen(['sleep', '60']); "
                    f"open({str(pid)!r}, 'w').write(str(p.pid)); time.sleep(60)")
            with self.assertRaises(subprocess.TimeoutExpired):
                self.exchange(code, timeout=2)
            child = int(pid.read_text())
            for _ in range(50):
                state = subprocess.run(["ps", "-o", "stat=", "-p", str(child)], capture_output=True, text=True).stdout
                if not state.strip() or state.startswith("Z"):
                    return
                time.sleep(.1)
            self.fail("renderer survived its worker")

    def test_estimate_and_ceiling_cover_the_whole_job(self):
        spec = c.make_spec(dict(canvas="1920x1080", frames=90, start=0, end=3), OPTIONS, "final")
        grant, host = policy("local"), SimulatedTarget(None, .1)
        row = targets.plan(dict(spec=spec, seconds=90), grant, lambda _: host)["selected"]
        self.assertGreaterEqual(row["total"], row["compute"] + row["finishing"])
        self.assertGreater(row["finishing"], 10)
        self.assertEqual(row["compute"], 1 + 1 + .1 * 90)
        self.assertIsNone(targets.plan(dict(spec=spec, seconds=int(row["compute"]) + 1), grant, lambda _: host)["selected"])
        prefix = targets.Transport(grant["targets"][0], Path(".")).prefix
        self.assertEqual(prefix[prefix.index("--max-seconds") + 1], "86400")
