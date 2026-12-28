"""Synthetic decisions, not production consent. No Blender or provider required."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from test_validate_brief import ProjectCase, ROOT

sys.path.insert(0, str(ROOT / "scripts"))
from blender_shots import contract as c
from blender_shots.local import begin, check_attempt, current_job
from blender_shots.studio import configure, errors
from stitch_clip import sequence_command
from validate_brief import parse_storyboard


BOARD = """---
format: 1920x1080
content_mode: showcase
product_surface: none
---
## Frame 1 — Layers
- src: scenes/00-layers.html
- scene: Separate the layers
- duration: 3s
- camera: exploded-3d
- capture: blender
- blender_shot: layers
- clip: public/clips/scene-00-layers.mp4
- clip_out: 3

## Frame 2 — Path
- src: scenes/01-path.html
- capture: none
- duration: 5s
- transition_in: crossfade
"""
OPTIONS = dict(preset="architecture", safe_pixels=[96, 80, 1800, 990], fps=30, seed=32,
               accent="52dab4", samples=4, seconds=60, backend="CPU", devices=[], move="exploded")


class ShotCase(ProjectCase):
    def setUp(self):
        super().setUp()
        self.write_plan({"mode": "showcase", "product_surface": "none"})
        self.write_storyboard(BOARD)
        self.cli = [sys.executable, "-B", str(ROOT / "scripts/render_blender.py"),
                    "--project-dir", str(self.project)]

    def command(self, *args, body=None, ok=True):
        result = subprocess.run(self.cli + list(args), input=json.dumps(body), text=True, capture_output=True)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def approve(self):
        self.command("enable", "--confirmed")
        self.assertEqual(self.run_cli("confirm-story").returncode, 0)
        self.command("approve", "--confirmed", body={"layers": OPTIONS})
        self.assertEqual(self.run_cli("stamp", "phase-1").returncode, 0)

    def accept_fixture(self, stage):
        task = begin(self.project, "layers", stage)
        path = c.media(self.project, "layers", stage, task)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic media")
        folder = c.directory(self.project, "layers", stage)
        c.write(folder / "accepted.json", dict(key=task["key"], media=c.checksum(path), version="5.0.1"))
        (folder / "pending.json").unlink()
        return path


class LocalShotTests(ShotCase):
    def test_undecided_declined_and_legacy_do_not_launch(self):
        trap = self.project / "not Blender"
        marker = self.project / "called"
        trap.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
        trap.chmod(0o755)
        for choice in ("undecided", "declined"):
            if choice == "declined":
                self.command("decline", "--confirmed")
            self.assertEqual(c.decision(self.project)["choice"], choice)
            self.command("probe", "--blender", str(trap), ok=False)
            self.command("approve", "--confirmed", body={"layers": OPTIONS}, ok=False)
            self.assertFalse(marker.exists())
            self.assertFalse((self.project / ".hve/blender").exists())
        self.write_storyboard(BOARD.split("## Frame 1")[0])
        self.confirm_and_stamp_all()
        self.assertIsNone(self.json_cli("status")[1]["earliest_stale_phase"])

    def test_stamp_chain_retake_and_revocation(self):
        self.approve()
        self.assertEqual(self.run_cli("stamp", "phase-2").returncode, 1)
        self.accept_fixture("draft")
        self.assertEqual(self.run_cli("stamp", "phase-2").returncode, 0)
        self.assertEqual(self.run_cli("stamp", "phase-3").returncode, 1)
        design = self.project / "DESIGN.md"
        design.write_text("Graphite")
        dest = self.accept_fixture("final")
        self.confirm_and_stamp_all()
        self.assertIsNone(self.json_cli("status")[1]["earliest_stale_phase"])
        design.write_text("Amber")
        self.assertEqual(self.json_cli("status")[1]["earliest_stale_phase"], "phase-3")
        attempt = begin(self.project, "layers", "final")
        self.assertEqual(dest.read_bytes(), b"synthetic media")
        self.assertEqual(self.run_cli("require", "phase-4").returncode, 1)
        self.command("decline", "--confirmed")
        with self.assertRaises(ValueError):
            check_attempt(self.project, "layers", "final", attempt)
        self.assertEqual(self.json_cli("status")[1]["earliest_stale_phase"], "phase-1")
        self.assertEqual(dest.read_bytes(), b"synthetic media")

    def test_changed_shot_and_missing_record_cannot_resume(self):
        self.approve()
        self.write_storyboard(BOARD.replace("Separate the layers", "New camera intent"))
        self.assertEqual(self.run_cli("require", "phase-1").returncode, 1)
        self.write_storyboard(BOARD)
        (self.project / c.STATE).unlink()
        self.assertEqual(self.run_cli("require", "phase-1").returncode, 1)

    def test_flat_and_real_product_gate(self):
        self.command("enable", "--confirmed")
        for settings in ({"visual_ceiling": "flat"}, {"product_surface": "ui"}):
            self.write_plan(settings)
            self.command("approve", "--confirmed", body={"layers": OPTIONS}, ok=False)
        self.write_storyboard(BOARD.replace("capture: none", "capture: screenshot\n- screenshot: public/screenshots/x.png"))
        self.command("approve", "--confirmed", body={"layers": OPTIONS})

    def test_hero_count_and_footage_clock(self):
        board = BOARD.replace("clip_out: 3", "clip_in: 1\n- clip_out: 7\n- speed: 2")
        self.write_storyboard(board)
        _, audit = self.json_cli("keys-audit")
        self.assertEqual(audit["hero_budget"]["counted"], 1)
        self.approve()
        self.assertEqual(current_job(self.project, "layers", "draft")["count"], 252)
        frames = parse_storyboard(board.replace("crossfade", "cut"))["frames"]
        binding = c.bindings(frames, dict(visual_ceiling="derived", aspect_ratio="1920x1080",
                                          transition_speed="medium"))["layers"]
        self.assertEqual(binding["frames"], 210)

    def test_invalid_settings_and_path_escapes(self):
        self.command("enable", "--confirmed")
        for changes in ({"preset": "../x"}, {"expression": "1+1"}, {"safe_pixels": [9, 2, 1, 4]},
                        {"backend": "METAL"}, {"devices": [0]}, {"seconds": -1}, {"fps": True}):
            self.command("approve", "--confirmed", body={"layers": dict(OPTIONS, **changes)}, ok=False)
        self.write_storyboard(BOARD.replace("public/clips/", "../"))
        self.command("approve", "--confirmed", body={"layers": OPTIONS}, ok=False)


class AdapterTests(unittest.TestCase):
    def test_installed_package_outside_checkout_and_modified_builder(self):
        with tempfile.TemporaryDirectory() as tmp:
            install = Path(tmp) / "installed skill"
            shutil.copytree(ROOT / "scripts", install / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "compat/blender", install / "compat/blender")
            cmd = [sys.executable, "-B", "-c", "from blender_shots.contract import builder; print(builder())"]
            result = subprocess.run(cmd, cwd=install / "scripts", text=True, check=True, capture_output=True)
            self.assertEqual(result.stdout.strip(), c.builder())
            (install / "scripts/blender_shots/studio.py").write_text("changed")
            self.assertNotEqual(subprocess.run(cmd, cwd=install / "scripts", capture_output=True).returncode, 0)

    def test_nvidia_shots_denoise_on_the_gpu(self):
        def configured(backend, samples=64, **settings):
            gpu = SimpleNamespace(type=backend, id="gpu", name="GPU", use=False)
            prefs = SimpleNamespace(devices=[gpu], get_devices_for_type=lambda kind: [gpu],
                                    has_active_device=lambda: gpu.use)
            bpy = SimpleNamespace(context=SimpleNamespace(preferences=SimpleNamespace(
                addons={"cycles": SimpleNamespace(preferences=prefs)})))
            scene = SimpleNamespace(render=SimpleNamespace(), cycles=SimpleNamespace(**settings))
            configure(bpy, scene, dict(backend=backend, samples=samples, seed=1,
                                       devices=[] if backend == "CPU" else [0]))
            return scene.cycles

        for backend in ("OPTIX", "CUDA"):
            self.assertTrue(configured(backend, denoising_use_gpu=False).denoising_use_gpu, backend)
        for backend in ("CPU", "METAL", "HIP", "ONEAPI"):
            self.assertFalse(configured(backend, denoising_use_gpu=False).denoising_use_gpu, backend)
        self.assertFalse(hasattr(configured("OPTIX"), "denoising_use_gpu"), "older release without the setting")
        self.assertFalse(configured("OPTIX", samples=2, denoising_use_gpu=False).use_denoising)

    def test_moving_panel_interior_crossing_on_both_canvases(self):
        for w, h in ((1920, 1080), (1080, 1920)):
            safe = c.safe_rectangle([0, 0, w*7//10, h*85//100], w, h)
            self.assertEqual(safe, [0, .15, .7, 1])
            for excursion in (.2, .05):
                bounds = [[.1, .2, .6 + excursion * (1 - abs(i/44.5-1)), .8] for i in range(90)]
                failed = [i for i, box in enumerate(bounds) if errors(box, safe)]
                self.assertNotIn(0, failed)
                self.assertNotIn(89, failed)
                self.assertEqual(45 in failed, excursion == .2)
                self.assertNotEqual(bounds[0], bounds[45])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_sequence_clock_and_color(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for fps in (24, 30):
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                                f"color=red:s=64x64:r={fps}:d=3,format=rgb24", str(folder / "%06d.png")], check=True)
                clip = folder / "clip.mp4"
                subprocess.run(sequence_command(folder, clip, fps, 90), check=True)
                info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                           "-of", "json", clip]))["streams"][0]
                self.assertEqual((int(info["nb_frames"]), info["avg_frame_rate"], info["color_space"]),
                                 (90, "30/1", "bt709"))
                pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-i", clip, "-frames:v", "1",
                                                  "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"])
                for actual, expected in zip((pixels[0], pixels[4096], pixels[5120]), (63, 102, 240)):
                    self.assertLessEqual(abs(actual-expected), 3)
