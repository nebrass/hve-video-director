"""`test/verify_film_checks.py` needs a browser and the network; these parts of it do not.

The live check caught nothing if its film stops exercising the failure it exists for, so
that is what is held here: a clip beside every transition, and an answer that depends on
what the scripts measured.
"""

import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("verify_film_checks", ROOT / "test/verify_film_checks.py")
live = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(live)


class FilmTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.film = Path(scratch.name) / "film"

    def test_every_transition_has_a_clip_on_one_side(self):
        """The 2026-10-21 transition check passed this film's shape without the clips."""
        live.write_film(self.film)
        clips = {f"#slot-{path.name[:2].lstrip('0') or '0'}"
                 for path in (self.film / "scenes").glob("*.html")
                 if "<video" in path.read_text(encoding="utf-8")}
        seams = json.loads((self.film / "ledger.json").read_text(encoding="utf-8"))["seams"]
        self.assertEqual(len(live.SCENES) - 1, len(seams))
        sides = [{seam["exit"]["selector"], seam["entry"]["selector"]} & clips for seam in seams]
        self.assertTrue(all(sides), sides)
        # One clip leaves and one arrives: the old check failed each in a different way.
        self.assertIn(seams[0]["exit"]["selector"], clips)
        self.assertIn(seams[-1]["entry"]["selector"], clips)

    def test_a_gate_that_cannot_start_is_not_counted_as_catching_the_bad_ledger(self):
        live.write_film(self.film)
        with mock.patch.object(live, "run", return_value=(2, "preview server never became ready")):
            answers = [holds for _, holds, _ in live.questions(self.film, Path("companions"), "0")]
        self.assertEqual([False] * 4, answers)

    def test_the_animation_map_must_have_measured_movement(self):
        report = self.film / ".hyperframes/anim-map/animation-map.json"
        self.assertFalse(live.transition_moves(self.film), "no report is not a pass")
        report.parent.mkdir(parents=True)
        for widths, moved in (((1920, 1920), False), ((1920, 2087), True)):
            report.write_text(json.dumps({"tweens": [
                {"selector": "#slot-0", "props": ["autoAlpha"], "bboxes": [{"w": 1}, {"w": 2}]},
                {"selector": "#slot-0", "props": ["scale", "filter"], "bboxes": [{"w": w} for w in widths]},
            ]}), encoding="utf-8")
            with self.subTest(widths=widths):
                self.assertEqual(moved, live.transition_moves(self.film))

    def test_a_setup_problem_is_not_reported_as_a_mismatch(self):
        with mock.patch.object(live, "run", return_value=(1, "registry unreachable")), \
                mock.patch("sys.stderr"):
            self.assertEqual(2, live.main([]))

    def test_the_recorded_cli_is_one_exact_version(self):
        """A range or a tag would move, and then nothing is recorded."""
        self.assertRegex(live.recorded_cli(), re.compile(r"\A\d+\.\d+\.\d+\Z"))


if __name__ == "__main__":
    unittest.main()
