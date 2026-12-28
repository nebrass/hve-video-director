#!/usr/bin/env python3

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from shell_helpers import platform_environment, shell_executable, shell_path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_requirements.sh"
WORK_ROOT = ROOT / "test" / ".work"


class RequirementsCheckerTestCase(unittest.TestCase):
    def setUp(self):
        self.work = WORK_ROOT / uuid.uuid4().hex
        self.bin = self.work / "bin"
        self.home = self.work / "home"
        self.log = self.work / "commands.log"
        self.bin.mkdir(parents=True)
        self.home.mkdir()
        self.sandbox = Path(tempfile.mkdtemp(prefix="hve-checker-cwd-"))
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.write_executable("uname", "printf 'Darwin\\n'")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def write_executable(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8", newline="\n")
        path.chmod(0o755)
        return path

    def environment(self):
        return {
            **platform_environment(),
            "PATH": shell_path(self.bin),
            "HOME": shell_path(self.home),
            "CHECKER_TEST_LOG": shell_path(self.log),
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def install_required_shims(self, include_hyperframes=True, include_chrome=True):
        self.write_executable("node", "printf 'v22.12.0\\n'")
        self.write_executable(
            "npx",
            'printf "npx %s\\n" "$*" >> "$CHECKER_TEST_LOG"\nexit 0',
        )
        self.write_executable("python3", "printf 'Python 3.11.9\\n'")
        self.write_executable("ffmpeg", "printf 'ffmpeg version 7.0\\n'")
        self.write_executable("ffprobe", "printf 'ffprobe version 7.0\\n'")
        if include_hyperframes:
            self.write_executable(
                "hyperframes",
                'if [ "$1" = "--version" ]; then printf "1.2.3\\n"; exit 0; fi\n'
                'if [ "$1" = "transcribe" ]; then exit 0; fi\nexit 0',
            )
        if include_chrome:
            self.write_executable("chrome-headless-shell", "exit 0")

    def install_optional_shims(self, include_whisper=True):
        self.write_executable(
            "pip3",
            'printf "pip3 %s\\n" "$*" >> "$CHECKER_TEST_LOG"\nexit 0',
        )
        names = ["espeak-ng", "asciinema", "agg", "timeout"]
        if include_whisper:
            names.append("whisper")
        for name in names:
            self.write_executable(name, "exit 0")

    def install_skills(self, *names):
        # Defaults to the pair every pre-existing test assumed. Companion skills
        # under test are passed explicitly so their absent case stays absent.
        for name in names or ("hyperframes", "gsap"):
            skill = self.home / ".claude" / "skills" / name / "SKILL.md"
            skill.parent.mkdir(parents=True, exist_ok=True)
            skill.write_text(f"# {name}\n", encoding="utf-8")
        return self.home / ".claude" / "skills"

    def json_checks(self, *args, env=None):
        result = self.run_checker("--json", *args, env=env)
        report = json.loads(result.stdout)
        return result, {check["id"]: check for check in report["checks"]}

    def run_checker(self, *args, env=None, cwd=None):
        # The default cwd MUST stay outside this repository: $SKILL_HOMES holds
        # cwd-relative homes (.claude/skills, .agents/skills, …) and
        # $SKILL_ROOT-relative ones, and $SKILL_ROOT falls back to $PWD. Running
        # from ROOT would let the repo's own installed skills — and any repo
        # .npmrc or node_modules/ — decide what the checker reports.
        return subprocess.run(
            [shell_executable(), SCRIPT.as_posix(), *args],
            cwd=cwd or self.sandbox,
            env=env or self.environment(),
            encoding="utf-8",
            capture_output=True,
            check=False,
        )

    def test_help_and_unknown_argument(self):
        help_result = self.run_checker("--help")
        self.assertEqual(help_result.returncode, 0)
        for flag in ("--json", "--plan", "--fix=<id,id>"):
            self.assertIn(flag, help_result.stdout)

        unknown = self.run_checker("--wat")
        self.assertEqual(unknown.returncode, 2)
        self.assertIn("unknown arg: --wat", unknown.stderr)

    def test_human_output_preserves_essentials_and_required_exit_codes(self):
        self.install_required_shims()
        self.install_optional_shims()
        self.install_skills()
        env = self.environment()
        env.update({"ELEVENLABS_API_KEY": "test"})
        ready = self.run_checker(env=env)
        self.assertEqual(ready.returncode, 0, ready.stdout + ready.stderr)
        self.assertIn("hve-video-director requirements check", ready.stdout)
        self.assertIn("Required", ready.stdout)
        self.assertIn("Node.js 22.12.0", ready.stdout)
        self.assertIn("All required dependencies satisfied.", ready.stdout)

        blocked_bin = self.work / "blocked-bin"
        blocked_bin.mkdir()
        blocked_uname = blocked_bin / "uname"
        blocked_uname.write_text(
            "#!/bin/sh\nprintf 'Darwin\\n'\n", encoding="utf-8", newline="\n",
        )
        blocked_uname.chmod(0o755)
        blocked_env = self.environment()
        blocked_env["PATH"] = shell_path(blocked_bin)
        blocked = self.run_checker(env=blocked_env)
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("Node.js — not found", blocked.stdout)
        self.assertIn("Python 3 — not found", blocked.stdout)
        self.assertIn("Missing required dependencies", blocked.stdout)

    def test_recommended_and_optional_gaps_do_not_fail(self):
        self.install_required_shims()
        self.install_skills()
        result = self.run_checker()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("All required dependencies satisfied.", result.stdout)
        self.assertIn("○", result.stdout)

    def test_language_intake_and_guards_report_their_node_dependency(self):
        _, absent = self.json_checks()
        self.assertEqual(absent["node"]["phases"], [1, 2, 3, 4, 5])
        self.assertEqual(absent["npx"]["phases"], [1, 3, 4, 5])
        self.install_required_shims()
        _, present = self.json_checks()
        self.assertEqual(present["node"]["phases"], absent["node"]["phases"])
        self.assertEqual(present["npx"]["phases"], absent["npx"]["phases"])
        self.assertFalse(self.log.exists(), "reporting dependencies must not invoke online npx")

    def test_small_icu_node_blocks_because_the_language_layer_needs_full_icu(self):
        self.install_required_shims()
        self.install_skills()
        # Clears `node --version` and then fails the way language_tools.mjs fails
        # on a small-icu build. Phase -1 called this ready until the gate probed
        # the helper, so the run died later at the first language-catalog call.
        self.write_executable(
            "node",
            'if [ "$1" = "--version" ]; then printf "v22.14.0\\n"; exit 0; fi\n'
            'printf "Language error: cannot resolve script/direction for ar\\n" >&2\n'
            "exit 2",
        )
        result, checks = self.json_checks()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(checks["node"]["state"], "blocked")
        self.assertEqual(checks["node"]["version"], "22.14.0")
        self.assertIn("full-ICU", checks["node"]["detail"])
        self.assertIn("nodejs.org", checks["node"]["fixability"]["command"])
        self.assertFalse(self.log.exists(), "the ICU probe must stay offline")

    def test_standalone_copy_uses_offline_language_capability_probe(self):
        # The README supports downloading only this script. Without its sibling,
        # the checker must remain self-contained while testing the same Node
        # capabilities rather than failing solely because language_tools.mjs is
        # unavailable.
        self.install_required_shims()
        self.install_skills()
        orphan = self.work / "orphan"
        orphan.mkdir()
        copied = orphan / SCRIPT.name
        shutil.copy(SCRIPT, copied)
        result = subprocess.run(
            [shell_executable(), copied.as_posix(), "--json"],
            cwd=self.sandbox,
            env=self.environment(),
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        checks = {check["id"]: check for check in json.loads(result.stdout)["checks"]}
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(checks["node"]["state"], "ready")

    def test_stdin_execution_does_not_require_bash_source_or_language_helper(self):
        self.install_required_shims()
        self.install_skills()
        result = subprocess.run(
            [shell_executable(), "-s", "--", "--json"],
            input=SCRIPT.read_text(encoding="utf-8"),
            cwd=self.sandbox,
            env=self.environment(),
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        checks = {check["id"]: check for check in json.loads(result.stdout)["checks"]}
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(checks["node"]["state"], "ready")

    def test_installed_skill_without_language_helper_is_blocked(self):
        self.install_required_shims()
        self.install_skills()
        root = self.work / "installed skill"
        scripts = root / "scripts"
        scripts.mkdir(parents=True)
        (root / "SKILL.md").write_text(
            "---\nname: hve-video-director\n---\n", encoding="utf-8",
        )
        copied = scripts / SCRIPT.name
        shutil.copyfile(SCRIPT, copied)
        for path, cwd in (
            (copied.as_posix(), self.sandbox),
            ("scripts/" + SCRIPT.name, root),
            (SCRIPT.name, scripts),
        ):
            with self.subTest(path=path):
                result = subprocess.run(
                    [shell_executable(), path, "--json"],
                    cwd=cwd, env=self.environment(), encoding="utf-8",
                    capture_output=True, check=False,
                )
                checks = {
                    check["id"]: check for check in json.loads(result.stdout)["checks"]
                }
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(checks["node"]["state"], "blocked")
                self.assertIn("language_tools.mjs is missing", checks["node"]["detail"])
                self.assertIn("Reinstall hve-video-director", checks["node"]["fixability"]["command"])
                self.assertNotIn("nodejs.org", checks["node"]["fixability"]["command"])
        piped = subprocess.run(
            [shell_executable(), "-s", "--", "--json"],
            input=copied.read_text(encoding="utf-8"),
            cwd=scripts, env=self.environment(), encoding="utf-8",
            capture_output=True, check=False,
        )
        self.assertEqual(piped.returncode, 0, piped.stdout + piped.stderr)
        self.assertFalse(self.log.exists(), "an incomplete installation must not trigger installers")

    def assert_companion_skill_degrades(self, name, check_id, phases):
        """A recommended companion skill: present -> ready, absent -> degraded.

        Both directions run the side-effect-free JSON report, so the assertions
        double as proof that discovery never reaches for an installer: the `npx`
        shim appends to $CHECKER_TEST_LOG, and that file must never appear.

        Returns the absent-case check so the caller can assert on the wording
        that is specific to its skill.
        """
        self.install_required_shims()
        home = self.install_skills("hyperframes", "gsap", name)

        present, checks = self.json_checks()
        check = checks[check_id]
        self.assertEqual(present.returncode, 0, present.stdout + present.stderr)
        self.assertEqual(check["state"], "ready")
        self.assertEqual(check["tier"], "recommended")
        self.assertEqual(check["phases"], phases)
        self.assertIn(shell_path(home), check["detail"])
        # The registry check owns the scoped repair, not individual skills.
        self.assertEqual(check["fixability"]["kind"], "manual-online")
        self.assertIsNone(check["fixability"]["id"])
        self.assertEqual(
            check["fixability"]["command"],
            'python3 "$SKILL_DIR/scripts/ecosystem.py" --recover',
        )
        self.assertFalse(self.log.exists())

        shutil.rmtree(home / name)
        absent, checks = self.json_checks()
        check = checks[check_id]
        # Degraded, never blocked: a missing recommended companion costs a
        # capability, it does not stop the pipeline.
        self.assertEqual(absent.returncode, 0, absent.stdout + absent.stderr)
        self.assertEqual(check["state"], "degraded")
        self.assertEqual(check["tier"], "recommended")
        self.assertEqual(check["phases"], phases)
        self.assertFalse(self.log.exists())
        return check

    def test_motion_doctrine_skill_degrades_without_blocking_phase_4(self):
        check = self.assert_companion_skill_degrades(
            "motion-doctrine", "motion-doctrine-skill", [4]
        )
        # The seam gate is a quality gate. Losing it changes what Phase 4 may
        # claim, which is what the degraded detail has to say.
        self.assertIn("unverified", check["detail"])

    def test_media_use_skill_degrades_to_local_synthesis_plus_assembly(self):
        """M6 left no local *acquisition* fallback, only local assembly.

        The degraded detail has to say what actually survives, or an agent
        reads it as "run the old ElevenLabs script" — a path that no longer
        exists. Narration comes from a confirmed local voice, the music bed
        from the user, and only the placement is still this skill's.
        """
        check = self.assert_companion_skill_degrades(
            "media-use", "media-use-skill", [5]
        )
        self.assertIn("--assemble-only", check["detail"])
        self.assertIn("user-provided", check["detail"])
        self.assertNotIn("search_music", check["detail"])

    def test_elevenlabs_key_is_reported_as_the_delegated_route_only(self):
        """The key gates the engine's ElevenLabs route, nothing local.

        Post-M6 the assembler needs no key, so a degraded detail claiming the
        local script "cannot run" would send a user hunting for a credential
        that stopped mattering to it.
        """
        self.install_required_shims()
        self.install_skills()

        env = self.environment()
        env["ELEVENLABS_API_KEY"] = "test"
        _, checks = self.json_checks(env=env)
        ready = checks["elevenlabs-key"]
        self.assertEqual(ready["state"], "ready")
        self.assertEqual(ready["phases"], [5])

        _, checks = self.json_checks()
        absent = checks["elevenlabs-key"]
        self.assertEqual(absent["state"], "degraded")
        self.assertEqual(absent["tier"], "recommended")
        for check in (ready, absent):
            self.assertNotIn("generate_voiceover.py cannot run", check["detail"])
            self.assertNotIn("deprecated", check["detail"])

    def test_freesound_key_is_reported_because_search_music_reads_it(self):
        """FREESOUND_API_KEY is the one env var a script in this repo reads.

        This assertion used to say the opposite — that no check may mention
        Freesound at all — on the premise that M6 had retired
        `scripts/search_music.py`. The script was then restored, deliberately:
        a real recording has an author, a stable URL and an auditable licence.
        The premise was reverted and the assertion was not, so the suite went on
        certifying the absence of a probe the recommended music strategy needs.
        A user could pick "Search Freesound" in Phase 1, pass setup clean, and
        fail in Phase 5 on a key Phase -1 had pronounced irrelevant.

        Kept as a named test rather than deleted, because the failure mode is
        specific: a green suite asserting a gap is correct.
        """
        self.install_required_shims()
        self.install_skills()

        env = self.environment()
        env["FREESOUND_API_KEY"] = "test"
        _, checks = self.json_checks(env=env)
        ready = checks["freesound-key"]
        self.assertEqual(ready["state"], "ready")
        self.assertEqual(ready["tier"], "recommended")
        self.assertEqual(ready["phases"], [5])

        _, checks = self.json_checks()
        absent = checks["freesound-key"]
        self.assertEqual(absent["state"], "degraded")
        # Recommended, not required: the other three music strategies need no key,
        # so a missing key must never block a run that was never going to search.
        self.assertEqual(absent["tier"], "recommended")
        self.assertEqual(absent["fixability"]["kind"], "manual-env")
        self.assertIn("music strategy", absent["detail"])
        # An env var is the user's to export; the checker may never set one.
        self.assertFalse(self.log.exists())

    def test_heygen_credential_reports_presence_without_running_the_cli(self):
        self.install_required_shims()
        self.install_skills()
        # Installed throughout: if a presence branch broke, the check would fall
        # through to the CLI-found-but-no-credential degrade instead of silently
        # passing on some other signal.
        self.write_executable(
            "heygen",
            'printf "heygen %s\\n" "$*" >> "$CHECKER_TEST_LOG"\nexit 0',
        )

        for variable in ("HEYGEN_API_KEY", "HYPERFRAMES_API_KEY"):
            with self.subTest(signal=variable):
                env = self.environment()
                env[variable] = "test-token"
                _, checks = self.json_checks(env=env)
                check = checks["heygen-credential"]
                self.assertEqual(check["state"], "ready")
                self.assertIn(f"{variable} is set", check["detail"])
                self.assertFalse(self.log.exists(), "the heygen CLI was run")

        with self.subTest(signal="default credential file"):
            credential = self.home / ".heygen" / "credentials"
            credential.parent.mkdir(parents=True)
            credential.write_text("token\n", encoding="utf-8")
            _, checks = self.json_checks()
            check = checks["heygen-credential"]
            self.assertEqual(check["state"], "ready")
            self.assertIn(shell_path(credential), check["detail"])
            self.assertFalse(self.log.exists(), "the heygen CLI was run")
            shutil.rmtree(credential.parent)

        with self.subTest(signal="HEYGEN_CONFIG_DIR"):
            custom = self.work / "heygen config dir"
            custom.mkdir()
            (custom / "credentials").write_text("token\n", encoding="utf-8")
            env = self.environment()
            env["HEYGEN_CONFIG_DIR"] = shell_path(custom)
            _, checks = self.json_checks(env=env)
            check = checks["heygen-credential"]
            self.assertEqual(check["state"], "ready")
            self.assertIn(shell_path(custom / "credentials"), check["detail"])
            self.assertFalse(self.log.exists(), "the heygen CLI was run")

    def test_heygen_credential_degrades_with_and_without_the_cli(self):
        self.install_required_shims()
        self.install_skills()

        nothing, checks = self.json_checks()
        check = checks["heygen-credential"]
        self.assertEqual(nothing.returncode, 0, nothing.stdout + nothing.stderr)
        self.assertEqual(check["state"], "degraded")
        self.assertEqual(check["tier"], "recommended")
        self.assertEqual(check["phases"], [5])
        self.assertIn("no heygen CLI", check["detail"])

        cli = self.write_executable(
            "heygen",
            'printf "heygen %s\\n" "$*" >> "$CHECKER_TEST_LOG"\nexit 0',
        )
        installed, checks = self.json_checks()
        check = checks["heygen-credential"]
        self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
        self.assertEqual(check["state"], "degraded")
        self.assertIn(shell_path(cli), check["detail"])
        self.assertFalse(
            self.log.exists(),
            "presence detection executed the heygen CLI — it must resolve the "
            "binary without running it",
        )

    def test_json_is_parseable_and_complete_without_node_or_python(self):
        result = self.run_checker("--json")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("\x1b", result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["summary"]["state"], "blocked")

        checks = {check["id"]: check for check in report["checks"]}
        expected_ids = {
            "node", "npx", "python", "ffmpeg", "ffprobe", "chrome-shell",
            "hyperframes-cli", "hyperframes-skill", "hyperframes-references", "gsap-skill",
            "motion-doctrine-skill", "media-use-skill", "heygen-credential",
            "elevenlabs-key", "freesound-key", "whisper", "espeak-ng",
            "terminal-capture",
        }
        # Exact equality, not issubset: `docker-wsl` is the only conditional
        # check and this run is pinned to Darwin, so the id set is fully
        # determined here. An added check that no test names is exactly how
        # `media-use-skill` and `heygen-credential` shipped uncovered.
        self.assertEqual(set(checks), expected_ids)
        self.assertEqual(checks["node"]["state"], "blocked")
        self.assertEqual(checks["python"]["state"], "blocked")

        required_fields = {
            "id", "label", "tier", "state", "phases", "detail", "version",
            "fixability",
        }
        for check in checks.values():
            self.assertTrue(required_fields.issubset(check))
            self.assertIn(check["tier"], {"required", "recommended", "optional"})
            self.assertIn(check["state"], {"ready", "degraded", "blocked"})
            self.assertIsInstance(check["phases"], list)
            self.assertEqual(
                set(check["fixability"]),
                {"kind", "id", "command"},
            )

    def test_json_escapes_control_characters_and_discovered_paths(self):
        self.write_executable("uname", "printf 'Odd\"\\n\\033OS\\n'")
        name = 'chrome"\n\x1bheadless-shell' if os.name != "nt" else "chrome & headless-shell"
        chrome = self.work / name
        chrome.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8", newline="\n")
        chrome.chmod(0o755)
        env = self.environment()
        env["PUPPETEER_EXECUTABLE_PATH"] = shell_path(chrome)
        result = self.run_checker("--json", env=env)
        report = json.loads(result.stdout)
        self.assertEqual(report["platform"], 'Odd"\n\x1bOS')
        check = next(item for item in report["checks"]
                     if item["id"] == "chrome-shell")
        self.assertIn(shell_path(chrome), check["detail"])

    def test_report_json_and_plan_never_invoke_install_or_network_stubs(self):
        self.install_required_shims(include_hyperframes=False, include_chrome=False)
        self.install_optional_shims(include_whisper=False)
        env = self.environment()

        for mode in ((), ("--json",), ("--plan",)):
            with self.subTest(mode=mode):
                if self.log.exists():
                    self.log.unlink()
                self.run_checker(*mode, env=env)
                self.assertFalse(
                    self.log.exists(),
                    f"{mode or ('default',)} invoked: "
                    f"{self.log.read_text(encoding='utf-8') if self.log.exists() else ''}",
                )

    def test_cached_hyperframes_is_ready_without_invoking_npx(self):
        self.install_required_shims(include_hyperframes=False)
        self.install_skills()
        cached = (
            self.home / ".npm" / "_npx" / "cache-id"
            / "node_modules" / ".bin" / "hyperframes"
        )
        cached.parent.mkdir(parents=True)
        cached.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--version\" ]; then printf '1.2.3\\n'; exit 0; fi\n"
            "if [ \"$1\" = \"transcribe\" ]; then exit 0; fi\n"
            "exit 0\n",
            encoding="utf-8", newline="\n",
        )
        cached.chmod(0o755)

        result = self.run_checker("--json")
        report = json.loads(result.stdout)
        checks = {check["id"]: check for check in report["checks"]}

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(checks["hyperframes-cli"]["state"], "ready")
        self.assertEqual(checks["hyperframes-cli"]["version"], "1.2.3")
        self.assertIn(shell_path(cached), checks["hyperframes-cli"]["detail"])
        self.assertEqual(checks["whisper"]["state"], "ready")
        self.assertFalse(self.log.exists())

    def test_a_local_hyperframes_is_reported_before_the_global_one(self):
        """`npx hyperframes` runs the local copy, so that is the version to report."""
        self.install_required_shims()
        self.install_skills()
        local = self.sandbox / "node_modules" / ".bin" / "hyperframes"
        local.parent.mkdir(parents=True)
        local.write_text(
            "#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then printf '0.0.7\\n'; fi\nexit 0\n",
            encoding="utf-8", newline="\n",
        )
        local.chmod(0o755)

        report = json.loads(self.run_checker("--json").stdout)
        check = next(item for item in report["checks"] if item["id"] == "hyperframes-cli")

        self.assertEqual("ready", check["state"])
        self.assertEqual("0.0.7", check["version"])

    def test_hyperframes_uses_custom_npmrc_cache_without_invoking_npm(self):
        self.install_required_shims(include_hyperframes=False)
        self.install_skills()
        cache = self.work / "custom npm cache"
        cached = (
            cache / "_npx" / "cache-id"
            / "node_modules" / ".bin" / "hyperframes"
        )
        cached.parent.mkdir(parents=True)
        cached.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--version\" ]; then printf '2.0.0\\n'; exit 0; fi\n"
            "if [ \"$1\" = \"transcribe\" ]; then exit 0; fi\n"
            "exit 0\n",
            encoding="utf-8", newline="\n",
        )
        cached.chmod(0o755)
        (self.home / ".npmrc").write_text(
            f'cache = "{shell_path(cache)}"\n',
            encoding="utf-8",
        )

        result = self.run_checker("--json")
        report = json.loads(result.stdout)
        check = next(
            item for item in report["checks"]
            if item["id"] == "hyperframes-cli"
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(check["state"], "ready")
        self.assertEqual(check["version"], "2.0.0")
        self.assertIn(shell_path(cached), check["detail"])
        self.assertFalse(self.log.exists())

    @unittest.skipIf(os.name == "nt", "Windows filenames cannot contain newline characters")
    def test_hyperframes_cache_path_preserves_trailing_newline(self):
        self.install_required_shims(include_hyperframes=False)
        self.install_skills()
        cache = self.work / "npm cache\n"
        cached = (
            cache / "_npx" / "cache-id"
            / "node_modules" / ".bin" / "hyperframes"
        )
        cached.parent.mkdir(parents=True)
        cached.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--version\" ]; then printf '4.0.0\\n'; exit 0; fi\n"
            "if [ \"$1\" = \"transcribe\" ]; then exit 0; fi\n"
            "exit 0\n",
            encoding="utf-8", newline="\n",
        )
        cached.chmod(0o755)
        env = self.environment()
        env["npm_config_cache"] = shell_path(cache)

        result = self.run_checker("--json", env=env)
        report = json.loads(result.stdout)
        check = next(
            item for item in report["checks"]
            if item["id"] == "hyperframes-cli"
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(check["version"], "4.0.0")
        self.assertIn(shell_path(cached), check["detail"])

    def test_hyperframes_uses_expanded_global_npmrc_cache(self):
        self.install_required_shims(include_hyperframes=False)
        self.install_skills()
        cache_root = self.work / "xdg cache"
        cache = cache_root / "npm"
        cached = (
            cache / "_npx" / "cache-id"
            / "node_modules" / ".bin" / "hyperframes"
        )
        cached.parent.mkdir(parents=True)
        cached.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--version\" ]; then printf '3.0.0\\n'; exit 0; fi\n"
            "if [ \"$1\" = \"transcribe\" ]; then exit 0; fi\n"
            "exit 0\n",
            encoding="utf-8", newline="\n",
        )
        cached.chmod(0o755)
        global_npmrc = self.work / "etc" / "npmrc"
        global_npmrc.parent.mkdir()
        global_npmrc.write_text(
            "cache = ${CUSTOM_CACHE_ROOT}/npm\n",
            encoding="utf-8",
        )
        env = self.environment()
        env["CUSTOM_CACHE_ROOT"] = shell_path(cache_root)

        result = self.run_checker("--json", env=env)
        report = json.loads(result.stdout)
        check = next(
            item for item in report["checks"]
            if item["id"] == "hyperframes-cli"
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(check["state"], "ready")
        self.assertEqual(check["version"], "3.0.0")
        self.assertIn(shell_path(cached), check["detail"])
        self.assertFalse(self.log.exists())

    def test_plan_is_side_effect_free_and_prints_exact_actions(self):
        self.install_required_shims(include_hyperframes=False, include_chrome=False)
        self.install_optional_shims()
        result = self.run_checker("--plan")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Setup plan", result.stdout)
        self.assertIn("No changes will be made.", result.stdout)
        self.assertIn(
            "npx --yes puppeteer browsers install chrome-headless-shell",
            result.stdout,
        )
        self.assertIn("npm install --global hyperframes", result.stdout)
        self.assertFalse(self.log.exists())

    def test_scoped_fix_runs_only_selected_safe_action(self):
        self.install_required_shims(include_hyperframes=False, include_chrome=False)
        self.install_optional_shims(include_whisper=False)
        result = self.run_checker("--fix=whisper")
        self.assertEqual(result.returncode, 1)
        calls = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(calls, ["pip3 install --user openai-whisper"])
        self.assertNotIn("sudo", "\n".join(calls))

    def test_hyperframes_fix_is_pinned_project_only_even_with_discoverable_core(self):
        self.install_required_shims()
        self.install_optional_shims()
        home = self.install_skills()
        self.write_executable("python3", '''
if [ "$3" = "--recover" ]; then
  printf '%s %s\\n' "$2" "$3" >> "$CHECKER_TEST_LOG"
elif [ "$3" = "--homes" ]; then
  printf 'missing required references\\n'
else
  printf 'Python 3.11.9\\n'
fi''')
        result = self.run_checker("--fix=hyperframes-skill")
        self.assertIn("fix unavailable or failed", result.stdout + result.stderr)
        self.assertEqual(
            self.log.read_text(encoding="utf-8").splitlines(),
            [f"{SCRIPT.with_name('ecosystem.py').as_posix()} --recover"],
        )
        self.assertEqual((home / "hyperframes/SKILL.md").read_text(), "# hyperframes\n")

    def test_incomplete_global_shadows_local_but_project_recovery_is_isolated(self):
        self.install_required_shims()
        self.install_skills()
        self.write_executable("python3", f'exec "{shell_path(Path(sys.executable))}" "$@"')
        local = self.sandbox / ".agents/skills"
        import test_compat_pointers as pointers
        for _, owner, cell, *_ in pointers.registry_rows():
            for rel in ["SKILL.md", *pointers.expand_paths(cell)[0]]:
                path = local / owner / rel
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text("synthetic companion")
        _, checks = self.json_checks()
        self.assertEqual(checks["hyperframes-skill"]["state"], "ready")
        self.assertEqual(checks["hyperframes-references"]["state"], "degraded")
        self.assertIn("shadows", checks["hyperframes-references"]["detail"])
        recovery = self.sandbox / ".hve-ecosystem"
        local.rename(recovery)
        marker = recovery / ".hve-pin"
        marker.write_text("outdated")
        _, checks = self.json_checks()
        self.assertIn("does not match", checks["hyperframes-references"]["detail"])
        pin = json.loads((ROOT / "compat/ecosystem-pin.json").read_text(encoding="utf-8"))
        if pin.get("skill_refs"):
            # A set restored before a skill moved to a later commit still holds the old copy.
            marker.write_text(pin["ref"])
            _, checks = self.json_checks()
            self.assertEqual(checks["hyperframes-references"]["state"], "degraded")
            self.assertIn("move it aside", checks["hyperframes-references"]["detail"])
        current = "\n".join([pin["ref"], *(f"{name} {ref}" for name, ref
                                           in sorted(pin.get("skill_refs", {}).items()))])
        marker.write_text(current + "\n")
        _, checks = self.json_checks()
        self.assertEqual(checks["hyperframes-references"]["state"], "ready")
        self.assertIn(".hve-ecosystem", checks["hyperframes-skill"]["detail"])
        self.assertFalse(self.log.exists())
        refused = subprocess.run([sys.executable, str(ROOT / "scripts/ecosystem.py"), "--recover"],
                                 cwd=self.sandbox, text=True, capture_output=True)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("Refusing to replace", refused.stderr)
        self.assertEqual(marker.read_text(), current + "\n")

    def test_wsl_reports_never_contact_docker_daemon(self):
        self.install_required_shims()
        self.install_skills()
        self.write_executable("uname", "printf 'Linux\\n'")
        self.write_executable("grep", "exit 0")
        self.write_executable(
            "docker",
            'printf "docker %s\\n" "$*" >> "$CHECKER_TEST_LOG"\nexit 0',
        )
        env = self.environment()
        env["DOCKER_HOST"] = "ssh://example.invalid"

        result = self.run_checker("--json", env=env)
        report = json.loads(result.stdout)
        check = next(
            item for item in report["checks"]
            if item["id"] == "docker-wsl"
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(check["state"], "ready")
        self.assertIn("do not contact the daemon", check["detail"])
        self.assertFalse(self.log.exists())

    def test_unknown_fix_fails_before_any_action(self):
        self.install_required_shims(include_hyperframes=False, include_chrome=False)
        self.install_optional_shims()
        result = self.run_checker("--fix=unknown")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown fix ID: unknown", result.stderr)
        self.assertFalse(self.log.exists())

    def test_wildcard_fix_id_is_rejected_without_expansion(self):
        self.install_required_shims(include_hyperframes=False)
        (self.work / "chrome-shell").write_text("", encoding="utf-8")

        result = self.run_checker("--fix=chrome-*", cwd=self.work)

        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown fix ID: chrome-*", result.stderr)
        self.assertFalse(self.log.exists())

    def test_unselected_safe_fixes_and_sudo_are_never_run(self):
        self.install_required_shims(include_hyperframes=False, include_chrome=False)
        self.install_optional_shims()
        self.write_executable(
            "sudo",
            'printf "sudo %s\\n" "$*" >> "$CHECKER_TEST_LOG"\nexit 99',
        )
        result = self.run_checker("--fix=chrome-shell")
        self.assertEqual(result.returncode, 1)
        calls = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            calls,
            ["npx --yes puppeteer browsers install chrome-headless-shell"],
        )

    def test_repeated_scoped_fix_form_runs_each_selected_action(self):
        self.install_required_shims(include_hyperframes=False, include_chrome=False)
        self.install_optional_shims(include_whisper=False)
        result = self.run_checker("--fix=chrome-shell", "--fix=whisper")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            self.log.read_text(encoding="utf-8").splitlines(),
            [
                "npx --yes puppeteer browsers install chrome-headless-shell",
                "pip3 install --user openai-whisper",
            ],
        )


if __name__ == "__main__":
    unittest.main()
