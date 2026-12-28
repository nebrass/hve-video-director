"""`scripts/ecosystem.py --film-cli` gives one new film its own copy of the recorded CLI.

A film's commands all say `npx hyperframes`, which runs the nearest installed copy. A copy
in the film's folder therefore pins every one of them, and the transition check's own calls,
without a version in any command.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ecosystem.py"
VERSION = json.loads((ROOT / "compat/ecosystem-pin.json").read_text(encoding="utf-8"))["cli"]["version"]

# Stands in for npm: records its arguments, then installs what FAKE_NPM says it should.
FAKE_NPM = """
import json, os, sys
from pathlib import Path
Path(os.environ["NPM_LOG"]).write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
prefix = Path(sys.argv[sys.argv.index("--prefix") + 1])
package = prefix / "node_modules/hyperframes"
package.mkdir(parents=True)
(package / "package.json").write_text(json.dumps({"version": os.environ["FAKE_NPM"]}), encoding="utf-8")
(prefix / "package-lock.json").write_text("{}", encoding="utf-8")
sys.exit(1 if os.environ["FAKE_NPM"] == "fails" else 0)
"""


class FilmCliTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.film = self.work / "my film"
        self.film.mkdir()
        (self.film / "project-plan.md").write_text("plan", encoding="utf-8")
        self.log = self.work / "npm.json"
        tools = self.work / "tools"
        tools.mkdir()
        (tools / "fake_npm.py").write_text(FAKE_NPM, encoding="utf-8")
        if os.name == "nt":
            (tools / "npm.cmd").write_text(f'@"{sys.executable}" "{tools / "fake_npm.py"}" %*\n', encoding="utf-8")
        else:
            shim = tools / "npm"
            shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{tools / "fake_npm.py"}" "$@"\n', encoding="utf-8")
            shim.chmod(0o755)
        self.tools = tools

    def run_script(self, installs=VERSION, path=None):
        env = {**os.environ, "NPM_LOG": str(self.log), "FAKE_NPM": installs,
               "PATH": str(self.tools) + os.pathsep + os.environ["PATH"] if path is None else path}
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--film-cli", str(self.film)],
                              env=env, text=True, capture_output=True)

    def contents(self):
        return sorted(path.name for path in self.film.iterdir())

    def test_a_new_film_gets_the_recorded_version(self):
        result = self.run_script()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(VERSION, result.stdout)
        self.assertEqual(["node_modules", "package-lock.json", "package.json", "project-plan.md"], self.contents())
        arguments = json.loads(self.log.read_text(encoding="utf-8"))
        self.assertIn(f"hyperframes@{VERSION}", arguments)
        # Exact, or a later `npm install` in the folder moves it. No package scripts run.
        self.assertIn("--save-exact", arguments)
        self.assertIn("--ignore-scripts", arguments)

    def test_running_it_again_downloads_nothing(self):
        self.run_script()
        self.log.unlink()
        result = self.run_script()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(self.log.exists())

    def test_a_film_with_its_own_packages_is_left_alone(self):
        """An older film keeps the version it was made with; so does a user's own choice."""
        (self.film / "package.json").write_text('{"dependencies": {"hyperframes": "0.9.21"}}', encoding="utf-8")
        before = self.contents()
        result = self.run_script()
        self.assertNotEqual(0, result.returncode)
        self.assertIn("left unchanged", result.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(before, self.contents())

    def test_a_failed_download_leaves_the_film_as_it_was(self):
        for installs in ("fails", "9.9.9"):
            with self.subTest(installs=installs):
                result = self.run_script(installs=installs)
                self.assertNotEqual(0, result.returncode)
                self.assertIn("left unchanged", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(["project-plan.md"], self.contents())

    def test_without_npm_it_says_so(self):
        result = self.run_script(path=str(self.work / "empty"))
        self.assertNotEqual(0, result.returncode)
        self.assertIn("npm", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_a_missing_film_folder_is_refused(self):
        self.film = self.work / "typo"
        result = self.run_script()
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(self.film.exists())


class ContractTests(unittest.TestCase):
    def test_no_document_repeats_the_recorded_version(self):
        """One authority: an instruction that names a CLI version goes stale at the next bump."""
        documents = [ROOT / "README.md", ROOT / "SKILL.md", ROOT / "CLAUDE.md",
                     ROOT / ".github/copilot-instructions.md", *ROOT.glob("workflows/*.md"),
                     *ROOT.glob("scripts/*")]
        repeated = [f"{path.relative_to(ROOT)}: {found}" for path in documents if path.is_file()
                    for found in re.findall(r"hyperframes@\d[\w.]*", path.read_text(encoding="utf-8"))]
        self.assertEqual([], repeated)

    def test_the_download_is_offered_for_a_new_film_only(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        new, rest = skill.split("\n### `continue`\n", 1)
        self.assertEqual(1, new.count("--film-cli"))
        self.assertNotIn("--film-cli", rest)
        offer = new.split("**Offer the film its own HyperFrames CLI.**", 1)[1]
        self.assertLess(offer.index('"questions"'), offer.index("--film-cli"), "ask before downloading")

    def test_the_animation_map_uses_the_films_version(self):
        """Its helper packages come from npm too, and default to the newest."""
        phase = (ROOT / "workflows/phase-4-production.md").read_text(encoding="utf-8")
        command = next(line for line in phase.splitlines() if "scripts/animation-map.mjs" in line)
        self.assertIn('HYPERFRAMES_SKILL_PKG_VERSION="$(npx --no-install hyperframes --version)"', command)


if __name__ == "__main__":
    unittest.main()
