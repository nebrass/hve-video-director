"""Interrupted, rejected and half-published shots. A stand-in process replaces Blender."""

import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_blender_shots import BOARD, ShotCase, c
from blender_shots import local

SPEC = {"frames": 4, "width": 64, "height": 64}


class RecoveryTests(ShotCase):
    def setUp(self):
        super().setUp()
        self.cache = self.project / "cache"
        self.calls = []
        for name, stub in (("validate_spec", mock.Mock()), ("validate_audit", mock.Mock()),
                           ("builder", mock.Mock()), ("png", lambda path, _: c.checksum(path))):
            patch = mock.patch.object(local, name, stub)
            patch.start()
            self.addCleanup(patch.stop)

    def blender(self, *, log=b"", report=True, error=None):
        def run(cmd, *, cwd, stdout, **_):
            numbers = c.read(cwd / "request.json")["numbers"]
            self.calls.append(numbers)
            for n in numbers:
                (cwd / f"{n:06}.png").write_bytes(b"frame")
            if report:
                c.write(cwd / "response.json", {"frame_seconds": [1.5] * len(numbers)})
            stdout.write(log)
            if error:
                raise error
            process = mock.MagicMock(returncode=0)
            process.__enter__.return_value = process
            process.poll.return_value = 0
            return process
        return mock.patch.object(local.subprocess, "Popen", side_effect=run)

    def execute(self, **options):
        return local.execute(Path("blender"), self.cache, SPEC, 60, **options)

    def test_cpu_fallback_leaves_nothing_to_reuse(self):
        late = subprocess.TimeoutExpired("blender", 60)
        for settings, expected in (({}, ValueError), ({"report": False, "error": late}, subprocess.TimeoutExpired)):
            with self.blender(log=b"Falling back to CPU\n", **settings), self.assertRaises(expected):
                self.execute()
            self.assertFalse((self.cache / "response.json").exists())
            self.assertEqual(c.read(self.cache / "frames.json"), {})
        with self.blender():
            self.execute()
        self.assertEqual(self.calls[-1], [1, 2, 3, 4])

    def test_admissible_interruption_keeps_its_frames(self):
        with self.blender(report=False, error=subprocess.TimeoutExpired("blender", 60)), \
                self.assertRaises(subprocess.TimeoutExpired):
            self.execute()
        with self.blender():
            self.execute()
        self.assertEqual(self.calls[-1], [])

    def test_sample_without_timing_is_rendered_again(self):
        with self.blender(report=False, error=subprocess.TimeoutExpired("blender", 60)), \
                self.assertRaises(subprocess.TimeoutExpired):
            self.execute(sample=True)
        with self.blender():
            self.assertEqual(self.execute(sample=True)["frame_seconds"], [1.5])

    def test_one_deadline_covers_discovery_render_and_delivery(self):
        self.approve()
        clock = [1000.0]
        seen = {}

        def probe(*_, deadline, **__):
            clock[0] += 20
            return {"selected": {"path": "blender", "version": "5.0.1"}, "reason": "test"}

        def execute(_, folder, spec, seconds, **__):
            seen["render"] = seconds
            clock[0] += 30
            return {"version": "5.0.1"}

        def encode(cmd, timeout, **_):
            seen["encode"] = timeout
            clock[0] += 4

        def validate(path, duration, timeout):
            seen["validate"] = timeout
            raise ValueError("stop here")

        with mock.patch.multiple(local, probe=probe, execute=execute, validate_clip_contract=validate,
                                 time=SimpleNamespace(monotonic=lambda: clock[0])), \
                mock.patch.object(local.subprocess, "run", side_effect=encode), \
                self.assertRaisesRegex(ValueError, "stop here"):
            local.render(self.project, "layers", "draft", None, False)
        self.assertEqual(seen, {"render": 40, "encode": 10, "validate": 6})
        with self.assertRaisesRegex(ValueError, "exhausted"):
            local.remaining(time.monotonic() - 1)

    def publish(self, task):
        stream = {"width": 480, "height": 270, "nb_read_frames": task["count"], "color_space": "bt709"}

        def encode(cmd, **_):
            Path(cmd[-1]).write_bytes(b"new movie")

        with mock.patch.object(local, "validate_clip_contract", return_value={"streams": [stream]}), \
                mock.patch.object(local.subprocess, "run", side_effect=encode):
            return local.publish(self.project, "layers", "draft", task, self.cache, {"version": "5.0.1"})

    def test_failed_publication_restores_movie_and_seal(self):
        self.approve()
        movie = self.accept_fixture("draft")
        state = c.directory(self.project, "layers", "draft")
        before = {p.name: p.read_bytes() for p in (movie, state / "accepted.json")}
        task = local.begin(self.project, "layers", "draft")
        write, unlink = c.write, Path.unlink

        def bad_write(path, data):
            if path.name == "accepted.json":
                raise OSError("disk full")
            write(path, data)

        def bad_unlink(path, *args, **kwargs):
            if path.name == "pending.json":
                raise OSError("busy")
            unlink(path, *args, **kwargs)

        for fault in (mock.patch.object(local, "write", bad_write), mock.patch.object(Path, "unlink", bad_unlink)):
            with fault, self.assertRaises(OSError):
                self.publish(task)
            self.assertEqual({p.name: p.read_bytes() for p in (movie, state / "accepted.json")}, before)
            self.assertTrue((state / "pending.json").exists())
            self.assertEqual(list(state.glob("previous-*")), [])
        self.publish(task)
        self.assertEqual(movie.read_bytes(), b"new movie")
        self.assertFalse((state / "pending.json").exists())
        self.assertEqual(list(state.glob("previous-*")), [])

    def test_first_failed_publication_leaves_no_movie(self):
        self.approve()
        task = local.begin(self.project, "layers", "draft")
        with mock.patch.object(local, "write", side_effect=OSError("disk full")), \
                mock.patch.object(local.releases, "remember"), self.assertRaises(OSError):
            self.publish(task)
        self.assertFalse(c.media(self.project, "layers", "draft", task).exists())

    def test_changed_event_order_reopens_approval(self):
        board = BOARD.replace("- clip_out: 3\n", "- clip_out: 3\n\nTop layer lifts first.\n")
        self.write_storyboard(board)
        self.approve()
        self.assertEqual(self.run_cli("require", "phase-1").returncode, 0)
        self.write_storyboard(board.replace("Top layer", "Bottom layer"))
        self.assertEqual(self.run_cli("require", "phase-1").returncode, 1)
