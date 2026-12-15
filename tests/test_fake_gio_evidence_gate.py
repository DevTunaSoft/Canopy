"""Deterministic tests for the synthetic fake-GIO evidence gate.

All log text here is fabricated fixture input; these tests validate the gate,
not a real launch, Mint guest or visual result.
"""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.qa import fake_gio_evidence_gate as gate

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.qt_toolchain_support import qt_toolchain
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from qt_toolchain_support import qt_toolchain
    from test_c100_subprocess_bounds import run_bounded


def fixture_log():
    lines = []
    for name, calls in gate.EXPECTED_MAPPING_CALLS.items():
        lines.append("CASE_PASS: %s | can=1 launch=1 calls=%s"
                     % (name, " > ".join(calls)))
    for name in gate.CORE_CASE_NAMES[len(gate.EXPECTED_MAPPING_CALLS):]:
        lines.append("CASE_PASS: %s | %s"
                     % (name, gate.EXPECTED_REFUSAL_DETAILS[name]))
    lines.append("SUMMARY: cases=%d result=ALL_PASS" % len(gate.CORE_CASE_NAMES))
    return "\n".join(lines) + "\n"


# The capability group is a separate log with its own summary; the case names
# are read from the gate, so this text cannot drift from the group it describes.
CAPABILITY_LOG = "".join(
    "CASE_PASS: %s | %s\n" % (name, gate.EXPECTED_REFUSAL_DETAILS[name])
    for name in gate.CAPABILITY_CASE_NAMES) + "SUMMARY: cases=%d result=ALL_PASS\n" % len(gate.CAPABILITY_CASE_NAMES)
FALLBACK_LOG = ("CASE_PASS: %s | %s\nSUMMARY: cases=1 result=ALL_PASS\n"
                % (gate.FALLBACK_CASE_NAMES[0],
                   gate.EXPECTED_REFUSAL_DETAILS[gate.FALLBACK_CASE_NAMES[0]]))


class FakeGioEvidenceGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log_dir = Path(self.tmp.name)
        self.write_defaults()

    def write_defaults(self):
        for name, text in (("gio-fixture.log", fixture_log()),
                           ("gio-capability.log", CAPABILITY_LOG),
                           ("gio-fallback.log", FALLBACK_LOG)):
            (self.log_dir / name).write_text(text, encoding="utf-8")
        (self.log_dir / "fake-gio-call-log.txt").write_text(
            "\n".join(gate.EXPECTED_FINAL_CALL_LOG) + "\n", encoding="utf-8")
        (self.log_dir / "source-sha256-check.txt").write_text(
            "".join("%s  %s\n" % (digest, name)
                    for name, digest in sorted(gate.SOURCE_SHA256.items())),
            encoding="utf-8")

    def test_valid_logs_give_synthetic_not_mint_evidence(self):
        evidence = gate.assess(self.log_dir)
        self.assertEqual(evidence["status"], "PASS")
        self.assertEqual(evidence["classification"], "SYNTHETIC")
        self.assertFalse(evidence["linux_mint"])
        self.assertFalse(evidence["real_gio"])
        self.assertFalse(evidence["real_desktop_launch"])
        self.assertFalse(evidence["visual_approval"])
        self.assertEqual(evidence["screen_reader"], "NOT_RUN")
        self.assertEqual(evidence["case_count"], 17)
        self.assertEqual(evidence["case_groups"],
                         {"core": 11, "capability": 5, "no_gio_fallback": 1})
        self.assertEqual(len(evidence["mapping"]), 7)
        self.assertEqual(len(evidence["refusals"]), 10)
        self.assertEqual(len(evidence["artifact_sha256"]), 4)
        # The present-but-Hidden=true case is counted in the capability group,
        # not in the owner-gated workflow: this counted, non-workflow module
        # asserts its #1217 regression token directly.
        self.assertEqual(evidence["refusals"]["refusal:hidden-entry"],
                         "can=0 refusal=hidden launch=0")

    def test_six_dock_mappings_are_exact(self):
        mapping = gate.assess(self.log_dir)["mapping"]
        self.assertEqual(
            [mapping["mapping:" + label][-1] for label in
             ("Browser", "Terminal", "Calendar", "Photos", "Mail", "Files")],
            ["launch firefox.desktop", "launch gnome-terminal.desktop",
             "launch org.gnome.Calendar.desktop", "launch pix.desktop",
             "launch thunderbird.desktop", "launch nemo.desktop"],
        )

    def test_msys_binary_marker_source_hashes_accepted(self):
        (self.log_dir / "source-sha256-check.txt").write_text(
            "".join("%s *%s\n" % (digest, name)
                    for name, digest in sorted(gate.SOURCE_SHA256.items())),
            encoding="utf-8")
        self.assertEqual(gate.assess(self.log_dir)["case_count"], 17)

    def test_wrong_mapping_call_fails_closed(self):
        text = fixture_log().replace(
            "new firefox.desktop > should_show firefox.desktop",
            "new chromium.desktop > should_show firefox.desktop", 1)
        (self.log_dir / "gio-fixture.log").write_text(text, encoding="utf-8")
        with self.assertRaises(gate.FakeGioEvidenceError):
            gate.assess(self.log_dir)

    def test_case_fail_and_missing_case_fail_closed(self):
        text = fixture_log().replace(
            "CASE_PASS: mapping:Browser |", "CASE_FAIL: mapping:Browser |", 1)
        (self.log_dir / "gio-fixture.log").write_text(text, encoding="utf-8")
        with self.assertRaises(gate.FakeGioEvidenceError):
            gate.assess(self.log_dir)
        self.write_defaults()
        text = fixture_log().replace(
            "CASE_PASS: mapping:Files | can=1 launch=1 calls=", "", 1)
        (self.log_dir / "gio-fixture.log").write_text(text, encoding="utf-8")
        with self.assertRaises(gate.FakeGioEvidenceError):
            gate.assess(self.log_dir)
        # #1217 conflated a present-but-hidden entry with an absent one; the
        # counted capability case must fail closed if that token returns.
        self.write_defaults()
        text = (self.log_dir / "gio-capability.log").read_text(
            encoding="utf-8").replace("refusal=hidden launch=0",
                                      "refusal=not-installed launch=0", 1)
        (self.log_dir / "gio-capability.log").write_text(text, encoding="utf-8")
        with self.assertRaises(gate.FakeGioEvidenceError):
            gate.assess(self.log_dir)

    def test_final_call_log_and_source_hash_mutations_fail_closed(self):
        (self.log_dir / "fake-gio-call-log.txt").write_text(
            "launch firefox.desktop\n", encoding="utf-8")
        with self.assertRaises(gate.FakeGioEvidenceError):
            gate.assess(self.log_dir)
        self.write_defaults()
        (self.log_dir / "source-sha256-check.txt").write_text(
            "0" * 64 + "  SystemAppLauncher.cpp\n", encoding="utf-8")
        with self.assertRaises(gate.FakeGioEvidenceError):
            gate.assess(self.log_dir)

    def test_cli_writes_json_with_sha256_artifacts(self):
        output = self.log_dir / "evidence" / "fake-gio-evidence.json"
        rc = gate.main([
            "--log-dir", str(self.log_dir), "--output", str(output),
        ])
        self.assertEqual(rc, 0)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["classification"], "SYNTHETIC")
        self.assertEqual(len(payload["artifact_sha256"]["gio-fixture.log"]), 64)


REPO_ROOT = Path(__file__).resolve().parent.parent
RUN_FIXTURE = REPO_ROOT / "tools" / "qa" / "fake_gio_launch_fixture" / "run_fixture.sh"
MISSING_REASON = "bash is not available on this host"


class RunFixturePathGuardTests(unittest.TestCase):
    """run_fixture.sh must fail loudly on a relative/missing REPO, never
    silently run zero cases and exit 0 (hit twice in PR #1318: a relative
    REPO=$(pwd) printed STAGE 1 only and exited 0)."""

    def setUp(self):
        if shutil.which("bash") is None:
            self.skipTest(MISSING_REASON)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.outside = Path(self.tmp.name) / "elsewhere"
        self.outside.mkdir()
        self.env = dict(os.environ)
        self.env.pop("GITHUB_WORKSPACE", None)
        self.env.pop("RUNNER_TEMP", None)

    # A rejected invocation exits at the guard in <1s. The one accepted
    # invocation (test_absolute_repo_passes_the_path_guard) runs the whole
    # fixture: configure+build+16 cases took 146s measured under onlyone.sh
    # (started 2026-12-11T06:41:07-06:00), so it carries its own larger cap.
    GUARD_TIMEOUT = 30
    FULL_FIXTURE_TIMEOUT = 300

    def _invoke(self, repo, output_dir=None, timeout=None):
        env = dict(self.env)
        env["REPO"] = repo
        env["TIP"] = "HEAD"
        env["OUTPUT_DIR"] = (str(output_dir) if output_dir is not None
                             else str(Path(self.tmp.name) / "out"))
        # bash spawns the fixture's cmake/ninja/compiler tree, so a direct
        # subprocess.run(timeout=) would kill only bash and leave the tree
        # holding the pipes (tests/test_c100_subprocess_tree_bound.py);
        # run_bounded kills the tree and returns the same CompletedProcess
        # shape (returncode/stdout/stderr) these tests assert on.
        return run_bounded(
            ["bash", str(RUN_FIXTURE)],
            timeout=self.GUARD_TIMEOUT if timeout is None else timeout,
            cwd=str(self.outside), env=env)

    def test_relative_repo_fails_loudly(self):
        for repo in (".", "wt-fixtureguard3", "./nonexistent"):
            with self.subTest(repo=repo):
                completed = self._invoke(repo)
                output = completed.stdout + completed.stderr
                self.assertNotEqual(completed.returncode, 0, output[-2000:])
                self.assertIn("REPO", output)
                self.assertNotIn("GIO_LAUNCH_FIXTURE_PASS", output)

    def test_missing_repo_fails_loudly(self):
        missing = str(Path(self.tmp.name) / "no-such-dir")
        completed = self._invoke(missing)
        output = completed.stdout + completed.stderr
        self.assertNotEqual(completed.returncode, 0, output[-2000:])
        self.assertIn("REPO", output)
        self.assertNotIn("GIO_LAUNCH_FIXTURE_PASS", output)

    def test_relative_output_dir_fails_loudly(self):
        completed = self._invoke(str(REPO_ROOT), output_dir="relative-out")
        output = completed.stdout + completed.stderr
        self.assertNotEqual(completed.returncode, 0, output[-2000:])
        self.assertIn("OUTPUT_DIR", output)
        self.assertNotIn("GIO_LAUNCH_FIXTURE_PASS", output)

    def test_absolute_repo_passes_the_path_guard(self):
        # Absolute path to a real repo: the guard lets it through and the
        # full fixture runs to GIO_LAUNCH_FIXTURE_PASS (measured 146s under
        # onlyone.sh; FULL_FIXTURE_TIMEOUT covers it with headroom).
        if not (REPO_ROOT / ".git").exists():
            self.skipTest("not a git checkout")
        # Missing toolchain -> skip with a stated reason (the sibling Qt
        # gate shape: qt_toolchain() -> None -> SkipTest). The foundation
        # full-suite job (.github/workflows/foundation.yml) installs no
        # cmake/ninja/Qt6, so the full fixture cannot configure there; the
        # dedicated fixture workflow (classic-launch-fixture.yml) installs
        # them and runs run_fixture.sh directly. A present toolchain runs
        # the test and any build failure fails below naming the artifact.
        missing = [name for name in ("cmake", "ninja")
                   if shutil.which(name) is None]
        if qt_toolchain(require_qmake=True) is None:
            missing.append("Qt 6 (qmake6 and its g++)")
        if missing:
            self.skipTest(
                "fake-GIO fixture toolchain absent here (missing: %s): "
                "the full fixture needs cmake+ninja+Qt6 to configure and "
                "build; the foundation full-suite job installs no fixture "
                "toolchain (classic-launch-fixture.yml runs the fixture "
                "directly)"
                % ", ".join(missing))
        completed = self._invoke(str(REPO_ROOT),
                                   timeout=self.FULL_FIXTURE_TIMEOUT)
        output = completed.stdout + completed.stderr
        self.assertNotIn("must be an absolute path", output)
        self.assertIn("STAGE 1", output)
        self.assertEqual(completed.returncode, 0, output[-2000:])
        self.assertIn("GIO_LAUNCH_FIXTURE_PASS", output)


if __name__ == "__main__":
    unittest.main()
