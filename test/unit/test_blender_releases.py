"""Release discovery is hermetic here: no network, system Blender or user settings."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_blender_shots import ShotCase
from blender_shots import local, releases


def installed(label, cycle="release"):
    return {"version": label, "blender": True, "cycle": cycle}


class ReleaseTests(unittest.TestCase):
    def test_index_orders_series_and_patches_numerically_ignoring_candidates(self):
        pages = [
            '<a href="Blender5.9/"><a href="Blender5.10/"><a href="Blender6.0/">',
            '<a href="blender-6.0.0-rc.sha256">',
            '<a href="blender-5.10.12.sha256"><a href="blender-5.10.9.sha256">'
            '<a href="blender-5.10.13-beta.sha256"><a href="blender-9.9.9.sha256">',
        ]
        with patch.object(releases, "fetch", side_effect=pages):
            self.assertEqual(releases.latest(), "5.10.12")

    def test_archive_uses_only_the_requested_official_file(self):
        digest = "a"*64
        with patch.object(releases, "fetch", return_value=f"{digest}  blender-5.3.1-linux-x64.tar.xz\n"):
            package = releases.archive("5.3.1", "linux-x64.tar.xz")
            self.assertEqual(package["sha256"], digest)
            self.assertEqual(package["url"], releases.INDEX + "Blender5.3/blender-5.3.1-linux-x64.tar.xz")
            with self.assertRaises(ValueError):
                releases.archive("5.3.1", "macos-arm64.dmg")

    def test_explicit_and_resumed_versions_do_not_follow_an_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            releases.remember(root, "5.2.6 LTS")
            with self.assertRaises(ValueError):
                releases.remember(root, "5.3.1")
            with patch.object(releases, "latest") as network, \
                    patch.object(local, "candidates", return_value=[Path("new"), Path("old")]), \
                    patch.object(local, "invoke", side_effect=[installed("5.3.1"), installed("5.2.6 LTS")]):
                result = local.probe(pin=releases.pinned(root))
                self.assertEqual(result["selected"]["path"], "old")
                network.assert_not_called()
        self.assertIsNone(releases.choose([installed("5.3.1")], pin="5.2.6")[0])
        self.assertEqual(releases.choose([installed("5.0.1")], explicit=True)[0]["version"], "5.0.1")

    def test_rejects_unstable_builds_then_prefers_current_or_lts(self):
        rows = [installed("6.0.0", "beta"), installed("6.1.0 Alpha"), installed("6.2.0 RC"),
                installed("5.1.0"), installed("4.5.18 LTS"), installed("5.2.6 LTS")]
        self.assertEqual(releases.choose(rows, official="5.3.1")[0]["version"], "5.2.6 LTS")
        self.assertIsNone(releases.choose(rows[:4], official="5.3.1")[0])
        self.assertIsNone(releases.choose(rows[:3], explicit=True)[0])
        rows.append(installed("5.3.1"))
        self.assertEqual(releases.choose(rows, official="5.3.1")[0]["version"], "5.3.1")

    def test_unreachable_index_does_not_claim_installed_version_is_current(self):
        for offline in (True, False):
            with patch.object(local, "candidates", return_value=[Path("old"), Path("new"), Path("broken")]), \
                    patch.object(local, "invoke", side_effect=[installed("5.3.9"), installed("5.3.10"), OSError()]), \
                    patch.object(releases, "latest", side_effect=TimeoutError) as network:
                report = local.probe(offline=offline)
                self.assertEqual(report["selected"]["version"], "5.3.10")
                self.assertIn("unverified", report["reason"])
                self.assertEqual(network.call_count, int(not offline))


class ReleaseConsentTests(ShotCase):
    def test_accepted_draft_preserves_version_even_before_lock_files_existed(self):
        self.approve()
        self.accept_fixture("draft")
        self.assertEqual(releases.pinned(self.project), "5.0.1")
        with self.assertRaises(ValueError):
            releases.remember(self.project, "5.3.1")
        self.assertFalse((self.project / releases.PIN).exists())

    def test_release_lookup_requires_an_enabled_project(self):
        for choice in ("undecided", "declined"):
            if choice == "declined":
                self.command("decline", "--confirmed")
            result = self.command("release", ok=False)
            self.assertIn("not enabled", result.stderr)
            self.assertFalse((self.project / releases.PIN).exists())
