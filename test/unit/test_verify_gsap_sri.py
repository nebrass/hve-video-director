"""The networked GSAP check tells a missing version from a refused download.

A CDN once answered one CI runner with HTTP 403 for a version that is published, and the check
reported that the version does not exist. Every case here runs offline against scripted answers.
"""

import base64
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "test"))

import verify_gsap_sri as sri  # noqa: E402

BODY = b"gsap"
GOOD = "sha384-" + base64.b64encode(hashlib.sha384(BODY).digest()).decode()
PIN = {"package": "gsap", "version": "1.2.3", "integrity": GOOD,
       "url": "https://first.example/gsap@{version}/dist/gsap.min.js"}


class VerifyGsapSriTest(unittest.TestCase):
    def run_with(self, *answers):
        """Verify PIN against scripted answers; return (code, message, urls asked)."""
        asked, queue = [], list(answers)

        def fetch(url):
            asked.append(url)
            return queue.pop(0)

        code, message = sri.verify(PIN, fetch)
        return code, message, asked

    def test_matching_hash_passes_without_a_second_request(self):
        code, message, asked = self.run_with(("200", BODY))
        self.assertEqual((0, 1), (code, len(asked)))
        self.assertNotIn("::warning::", message)

    def test_missing_version_fails_at_once(self):
        code, message, asked = self.run_with(("404", b""))
        self.assertEqual((1, 1), (code, len(asked)))
        self.assertIn("not published", message)

    def test_wrong_hash_fails_at_once(self):
        code, message, asked = self.run_with(("200", b"other"))
        self.assertEqual((1, 1), (code, len(asked)))
        self.assertIn("SRI mismatch", message)

    def test_unanswered_download_is_checked_against_the_second_source(self):
        for status in ("403", "503", "000"):
            with self.subTest(status=status):
                code, message, asked = self.run_with((status, b""), ("200", BODY))
                self.assertEqual(0, code)
                self.assertEqual("https://unpkg.com/gsap@1.2.3/dist/gsap.min.js", asked[1])
                self.assertIn("::warning::", message)
                self.assertIn(f"HTTP {status}", message)

    def test_second_source_can_still_fail_the_pin(self):
        for answer, reason in ((("404", b""), "not published"), (("200", b"other"), "SRI mismatch")):
            with self.subTest(reason=reason):
                code, message, _ = self.run_with(("403", b""), answer)
                self.assertEqual(1, code)
                self.assertIn(reason, message)

    def test_no_answer_from_either_is_reported_as_unverified(self):
        code, message, _ = self.run_with(("403", b""), ("000", b""))
        self.assertEqual(0, code)
        self.assertIn("UNVERIFIED", message)

    def test_an_incomplete_transfer_is_never_hashed(self):
        def partial(argv, **_):
            Path(argv[argv.index("-o") + 1]).write_bytes(BODY)
            return subprocess.CompletedProcess(argv, 28, stdout="200")

        with mock.patch.object(sri.subprocess, "run", partial):
            self.assertEqual(("000", b""), sri.fetch("https://first.example/x"))

    def test_ci_runs_this_check_on_the_real_pin(self):
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("python3 test/verify_gsap_sri.py", workflow)
        pin = json.loads(sri.PIN_FILE.read_text(encoding="utf-8"))
        self.assertIn("{version}", pin["url"])


if __name__ == "__main__":
    unittest.main()
