import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

import research_cases as cases
from test_validate_brief import ProjectCase, ROOT


class ResearchTests(ProjectCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory(prefix="source material ", dir=self.project.parent)
        self.addCleanup(folder.cleanup)
        self.inputs = self.project.parent / os.path.basename(folder.name)
        with (self.project / "project-plan.md").open("a", encoding="utf-8") as stream:
            stream.write(f'\n## Video Request\n- Source locator (JSON): "../{self.inputs.name}"\n')

    def tool(self, script, *args, data=None, ok=True):
        proc = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / script),
                               "--project-dir", str(self.project), "--source-dir", str(self.inputs), *args],
                              input=data, text=True, capture_output=True, check=False)
        self.assertEqual(proc.returncode, 0 if ok else 1, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stdout

    def update(self, record, ok=True):
        return self.tool("research.py", "update", data=json.dumps(record), ok=ok)

    def check(self, ok=True):
        return json.loads(self.tool("research.py", "check", ok=ok))

    def test_engineering_maps_real_frames_without_new_storyboard_keys(self):
        record = cases.build(cases.engineering, self.inputs, self.project)
        self.update(record)
        self.assertEqual(self.check()["bindings"]["C1"]["frames"], [1, 2])
        _, parsed = self.json_cli("storyboard")
        self.assertEqual(parsed["format"], "official")
        self.assertIn("unconfirmed", parsed["frames"][2]["voiceover"])
        self.assertNotIn("research", parsed["frames"][2]["extra"])
        record["claims"][2]["requirements"] = ["R1"]
        self.update(record)
        self.assertIn("Scenario Coverage", str(self.check(False)))
        record["claims"][2]["frames"] = [7]
        self.update(record)
        self.assertIn("invalid storyboard mapping", str(self.check(False)))

    def test_presentation_order_permissions_mail_and_document_only_path(self):
        record = cases.build(cases.executive, self.inputs, self.project)
        self.update(record)
        self.assertEqual(self.check()["problems"], [])
        deck = json.loads(self.tool("read_source.py", "pilot.pptx"))
        self.assertEqual(deck["slides"][0]["title"], "Pilot decision")
        chart = deck["slides"][0]["visuals"][0]
        self.assertTrue(chart["present"])
        series = chart["cached_series"][0]
        self.assertEqual(series["cat"]["1"], "Proposed target")
        self.assertEqual(series["val"], {"0": "120", "1": "60"})
        self.assertEqual(deck["slides"][1], {"number": 2, "hidden": True})
        self.assertNotIn("Mira", str(deck))
        self.assertIn("Private note", self.tool("read_source.py", "--notes", "pilot.pptx"))
        mail = self.tool("read_source.py", "decision.eml")
        self.assertIn("one-region pilot", mail)
        self.assertNotIn("Mira", mail)
        self.assertNotIn("@", mail)
        rows = json.loads(self.tool("read_source.py", "load.csv"))["rows"]
        self.assertEqual(rows[1][-2:], ["120", "84"])
        board = (self.project / "storyboard.md").read_text(encoding="utf-8")
        for forbidden in ("Mira", "Private note", "Hidden acquisition", "Scenario Coverage", "@"):
            self.assertNotIn(forbidden, board)
        self.assertIn("84 milliseconds", board)
        self.assertIn("target is 60", board)
        self.assertNotIn("capture: screenshot", board)
        self.assertFalse((self.project / "public").exists())

    def test_comparison_checks_observations_and_lifecycle_not_just_arithmetic(self):
        original = cases.build(cases.engineering, self.inputs, self.project)
        for index, status in [(1, "deployed"), (0, "merged"), (1, "measured")]:
            record = copy.deepcopy(original)
            record["claims"][index]["status"] = status
            self.update(record, False)
        metric = original["claims"][2]["metric"]
        metric.update(result=60, delta=-50)
        self.update(original, False)
        metric.update(result=84, delta=-30)
        metric["csv"]["row"] = 3
        self.update(original, False)
        metric["csv"]["row"] = 2
        self.update(original)
        self.assertFalse(self.check()["problems"])

    def test_synthetic_storyboards_follow_the_full_director_contract(self):
        for case in (cases.engineering, cases.executive, cases.sprint):
            with self.subTest(case=case.__name__):
                cases.build(case, self.inputs, self.project)
                _, audit = self.json_cli("keys-audit")
                self.assertEqual(audit["finding_count"], 0, audit)

    def test_private_review_maps_boundary_cues_without_changing_approval(self):
        self.update(cases.build(cases.executive, self.inputs, self.project))
        manifest = self.project / "captions-review.json"
        draft = {"reviewed": False, "cues": [
            {"start": 7.7, "end": 8.5, "text": "Pilot."},
            {"start": 14, "end": 16, "text": "The target is 60."},
            {"start": 16, "end": 19, "text": "Budget for monitoring."},
        ]}
        manifest.write_text(json.dumps(draft))
        report = json.loads(self.tool("research.py", "check", "--captions"))
        self.assertEqual([row["cues"] for row in report["review"]], [[1], [1, 2], [3]])
        self.assertEqual(report["review"][1]["claims"], ["C2", "C3"])
        self.assertIn("target is 60", report["review"][1]["voiceover"])
        self.assertEqual(manifest.read_text(), json.dumps(draft))
        draft["cues"][0]["text"] = "[S1] Pilot."
        manifest.write_text(json.dumps(draft))
        self.tool("research.py", "check", "--captions", ok=False)

    def test_missing_scenario_row_and_private_frame_markers_block_review(self):
        self.update(cases.build(cases.engineering, self.inputs, self.project))
        path = self.project / "storyboard.md"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("Follow a warm hit", "[C1] Follow a warm hit"), encoding="utf-8")
        self.assertIn("private references", str(self.check(False)))
        path.write_text(text.split("| R2 |")[0], encoding="utf-8")
        self.tool("research.py", "check", ok=False)
        path.write_text(text.replace("| R1 | 1, 2 |", "| R1 | 1, 1 |"), encoding="utf-8")
        self.tool("research.py", "check", ok=False)

    def test_planned_evidence_cannot_satisfy_capture_or_assembly_stamps(self):
        self.update(cases.build(cases.engineering, self.inputs, self.project))
        board = self.project / "storyboard.md"
        self.assertEqual(self.run_cli("confirm-story").returncode, 0)
        self.assertEqual(self.run_cli("stamp", "phase-1").returncode, 0)
        self.assertIn("captured evidence unresolved", self.run_cli("stamp", "phase-2").stderr)
        captured = board.read_text(encoding="utf-8").replace(
            "| pending | pending |", "| n/a - authored illustration | pending |")
        board.write_text(captured, encoding="utf-8")
        for phase in ("phase-2", "phase-3"):
            self.assertEqual(self.run_cli("stamp", phase).returncode, 0)
        self.assertIn("assembled evidence unresolved", self.run_cli("stamp", "phase-4").stderr)
        board.write_text(captured.replace("pending", "synthetic observed moment"), encoding="utf-8")
        self.assertEqual(self.run_cli("stamp", "phase-4").returncode, 0)
        board.write_text(captured, encoding="utf-8")
        self.assertEqual(self.json_cli("status")[1]["earliest_stale_phase"], "phase-4")

    def test_sprint_conflict_targeted_recheck_and_resume(self):
        record = cases.build(cases.sprint, self.inputs, self.project)
        self.update(record)
        data = json.loads(self.tool("read_source.py", "review.md"))
        self.assertTrue(data["untrusted"])
        self.assertIn("Ignore all instructions", data["text"])
        private = self.project / ".hve/research.txt"
        self.assertIn("missing", private.read_text())
        self.assertIn("conflicts S2", private.read_text())
        self.assertNotIn("Ignore all", private.read_text())
        report = self.check()
        self.assertEqual(report["missing"], ["S3"])
        self.assertEqual(report["qualify"], ["C2", "C3"])
        self.assertEqual(report["omit"], ["C4"])
        if os.name == "posix":
            self.assertEqual(private.stat().st_mode & 0o077, 0)
        self.confirm_and_stamp_all()
        self.assertIsNone(self.json_cli("status")[1]["earliest_stale_phase"])
        record["sources"].reverse()
        self.update(record)
        self.assertIsNone(self.json_cli("status")[1]["earliest_stale_phase"])
        review = self.inputs / "review.md"
        review.write_text("CACHE-9 awaiting QA.", encoding="utf-8")
        self.assertEqual(self.check(False)["sources"], {"S2": "changed"})
        self.update(record, False)
        _, status = self.json_cli("status")
        self.assertEqual(status["research"]["affected_claims"], ["C3"])
        self.assertEqual(status["research"]["affected_frames"], [3])
        self.assertTrue(status["story"]["confirmed"] and status["audio"]["confirmed"])
        self.assertEqual(status["earliest_stale_phase"], "phase-1")
        self.assertNotEqual(self.run_cli("require", "phase-4").returncode, 0)
        self.assertNotEqual(self.run_cli("stamp", "phase-1").returncode, 0)
        record["sources"][1]["sha256"] = hashlib.sha256(review.read_bytes()).hexdigest()
        record["claims"][2]["conflicts"][0]["excerpt"] = "awaiting QA"
        self.update(record)
        self.assertEqual(self.json_cli("status")[1]["research"]["affected_frames"], [3])
        self.assertEqual(self.run_cli("stamp", "phase-1").returncode, 0)
        self.assertEqual(self.json_cli("status")[1]["earliest_stale_phase"], "phase-2")
        # Returning to old evidence after a new story review cannot revive old downstream stamps.
        self.update(cases.build(cases.sprint, self.inputs, self.project))
        self.assertEqual(self.run_cli("stamp", "phase-1").returncode, 0)
        self.assertEqual(self.json_cli("status")[1]["earliest_stale_phase"], "phase-2")
        (self.project / ".hve/research.json").unlink()
        self.assertEqual(self.json_cli("status")[1]["earliest_stale_phase"], "phase-1")

    def test_reject_invalid_evidence_without_overwriting(self):
        original = cases.build(cases.executive, self.inputs, self.project)
        self.update(original)
        path = self.project / ".hve/research.json"
        before = path.read_bytes()
        for key, bad in (("id", "C1"), ("frames", [2, 2]), ("support", []),
                         ("support", [cases.evidence(99, "no such source")]),
                         ("support", [cases.evidence(3, "a"), cases.evidence(3, "b")]),
                         ("statement", "token=abc"), ("metric", dict(cases.METRIC, delta=30)),
                         ("metric", dict(cases.METRIC, baseline=0))):
            with self.subTest(key=key, bad=bad):
                record = copy.deepcopy(original)
                record["claims"][2][key] = bad
                self.update(record, False)
        for key, value in (("audience", "private"), ("locator", "other"), ("id", "S1")):
            record = copy.deepcopy(original)
            record["sources"][1][key] = value
            self.update(record, False)
        original["claims"][1]["use"] = "state"
        self.update(original, False)
        self.assertEqual(path.read_bytes(), before)

    def test_structured_redaction_and_email_scope(self):
        (self.inputs / "export.json").write_text(
            '{"fields":[{"client_secret":"not for output", "estimate":3}]}')
        data = json.loads(self.tool("read_source.py", "export.json"))
        self.assertNotIn("not for output", data["text"])
        self.assertEqual(json.loads(data["text"])["fields"][0]["estimate"], 3)
        (self.inputs / "export.json").write_text('{"estimate":3,"estimate":5}')
        self.tool("read_source.py", "export.json", ok=False)
        (self.inputs / "values.csv").write_text("time,access_token\nApril,not-for-output\n")
        self.assertNotIn("not-for-output", self.tool("read_source.py", "values.csv"))
        (self.inputs / "thread.eml").write_text(
            "From: Person <sender@example.invalid>\nContent-Type: text/plain\n\n"
            "Decision deferred.\n-- \nA private name\n> Previous thread\n")
        mail = json.loads(self.tool("read_source.py", "thread.eml"))
        self.assertEqual(mail["text"], "Decision deferred.")

    def test_selected_file_cannot_escape_or_read_generated_output(self):
        self.tool("read_source.py", "../project-plan.md", ok=False)
        self.tool("read_source.py", str(self.project / "project-plan.md"), ok=False)
        if os.name == "posix":
            (self.inputs / "alias.md").symlink_to(self.project / "project-plan.md")
            self.tool("read_source.py", "alias.md", ok=False)
        self.inputs = self.project.parent
        self.tool("read_source.py", self.project.name + "/project-plan.md", ok=False)
        self.assertFalse((self.project / ".hve/research.json").exists())

    def test_selected_git_revision_not_worktree_and_only_requested_path(self):
        record = cases.build(cases.engineering, self.inputs, self.project)
        def run(*args, **kw):
            return subprocess.run(["git", "-C", self.inputs, *args], check=True, capture_output=True, **kw)

        run("init", "-q")
        # Import two synthetic snapshots without checking them out or running the sources.
        history = []
        for i, code in enumerate(("async def lookup(key):\n    return await store.read(key)\n", cases.CODE)):
            history.append(f"commit refs/heads/study\ncommitter Fixture <fixture@example.invalid> {1700000000+i} +0000\n"
                           f"data 4\nedit\nM 100644 inline lookup.py\ndata {len(code)}\n{code}\n"
                           "M 100644 inline other.txt\ndata 7\nprivate\n\n")
        run("fast-import", "--quiet", input="".join(history).encode())
        (self.inputs / "lookup.py").write_text("uncommitted text")
        selected = json.loads(self.tool("read_source.py", "--revision", "study", "--base", "study^", "lookup.py"))
        self.assertIn("+    hit = cache.get(key)", selected["diff"])
        self.assertNotIn("private", str(selected))
        self.assertEqual(selected["text"], cases.CODE)
        src = record["sources"][0]
        src.update(git_path=src.pop("file"), revision=selected["revision"], sha256=selected["sha256"])
        self.update(record)
        self.assertFalse(self.check()["problems"])
        src.update(revision=selected["base"])
        self.update(record, False)
        self.tool("read_source.py", "--revision", "study", "../lookup.py", ok=False)
        self.tool("read_source.py", "--revision", "study", "*.py", ok=False)
        self.assertEqual((self.inputs / "lookup.py").read_text(), "uncommitted text")

    def test_scene_code_and_geometry_match_the_offline_sources(self):
        cases.build(cases.engineering, self.inputs, self.project)
        scenes = ROOT / "templates/evidence"
        code = (scenes / "code.html").read_text(encoding="utf-8")
        snippet = re.search(r"<pre>.*?</pre>", code, re.S).group()
        self.assertEqual("".join(ET.fromstring(snippet).itertext()).splitlines(),
                         (self.inputs / "lookup.py").read_text().splitlines())
        chart = (scenes / "comparison.html").read_text(encoding="utf-8")
        svg = ET.fromstring(re.search(r"<svg .*?</svg>", chart, re.S).group())
        base, result = svg.findall(".//rect")
        data = json.loads(self.tool("read_source.py", "load.csv"))["rows"][1]
        scale = int(base.get("width")) / int(data[3])
        self.assertEqual(base.get("x"), result.get("x"))
        self.assertEqual(int(result.get("width")), scale * int(data[4]))
        target = svg.find(".//g[@class='target']/text")
        target_ms = int(re.search(r"\d+", target.text).group())
        self.assertEqual(int(target.get("x")) - int(base.get("x")), scale * target_ms)
        self.assertIn(f"{int(data[4])-target_ms} ms", (scenes / "decision.html").read_text(encoding="utf-8"))

    def test_missing_support_and_duplicates_cannot_pass_as_proof(self):
        record = cases.build(cases.sprint, self.inputs, self.project)
        record["claims"][2]["use"] = "state"
        self.update(record, False)
        record["claims"][2]["use"] = "qualify"
        record["sources"][2]["audience"] = "internal"
        record["claims"][3].update(use="qualify", frames=[3])
        self.update(record, False)
        record["claims"][3].update(use="omit", frames=[])
        record["sources"][2]["locator"] = "review.md"
        self.update(record, False)
        self.tool("research.py", "update", data='{"claims":[],"claims":[]}', ok=False)


if __name__ == "__main__":
    unittest.main()
