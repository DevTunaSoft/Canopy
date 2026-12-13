"""Synthetic/CI regressions for bounded disk-pressure fault injection.

SYNTHETIC: no test in this module fills a real filesystem, mounts a tmpfs,
starts a VM or changes a guest. It replays a deterministic fixture through the
same decision and verifier code used by the real bounded injector, then checks
four negative controls. The real, separately recorded guest run is reported in
the agent evidence file and is never implied by a green unit test here.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "tools" / "qa" / "disk_pressure_fault.py"
SCAFFOLD = REPO / "canopy_core" / "scaffold.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("disk_pressure_fault_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TOOL_MODULE = load_tool()


def run_cli(*args):
    return run_required(
        [sys.executable, str(TOOL), *args], 30, cwd=str(REPO),
        label="python disk_pressure_fault.py " + " ".join(str(a) for a in args),
        )


class SyntheticFixtureGreen(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.fixture = self.dir / "fixture.json"
        self.assertEqual(
            run_cli("generate", "--output", str(self.fixture)).returncode, 0)

    def tearDown(self):
        self.tmp.cleanup()

    def test_generated_fixture_is_byte_identical(self):
        first = self.fixture.read_bytes()
        other = self.dir / "again.json"
        self.assertEqual(run_cli("generate", "--output", str(other)).returncode, 0)
        self.assertEqual(other.read_bytes(), first)

    def test_synthetic_replay_is_green_with_exact_counts(self):
        done = run_cli("synthetic", "--fixture", str(self.fixture))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("MODE\tSYNTHETIC_REPLAY", done.stdout)
        self.assertIn("VERDICT\tPASS", done.stdout)
        self.assertIn("FIRST\tNONE", done.stdout)
        expected = len(TOOL_MODULE.CHECKS)
        self.assertIn(
            "SUMMARY\tchecks=%d\tpass=%d\tfail=0" % (expected, expected),
            done.stdout,
        )

    def test_report_verify_uses_the_same_checks(self):
        report = json.loads(self.fixture.read_text(encoding="utf-8"))
        ok, first = TOOL_MODULE.verify(report)
        self.assertTrue(ok)
        self.assertEqual(first, "NONE")


class NegativeControls(unittest.TestCase):
    """Every mutant must go RED with its own pinned FIRST code."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        source = self.dir / "source.json"
        self.assertEqual(run_cli("generate", "--output", str(source)).returncode, 0)
        self.source = json.loads(source.read_text(encoding="utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def _mutate(self, name, change):
        report = json.loads(json.dumps(self.source))
        change(report)
        target = self.dir / (name + ".json")
        target.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")
        done = run_cli("verify", "--report", str(target))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("VERDICT\tFAIL", done.stdout)
        return done.stdout

    def test_no_pressure_cannot_be_reported_as_pass(self):
        out = self._mutate("no-pressure", lambda r: r.update(min_free_kib=8192))
        self.assertIn("FIRST\tPRESSURE_OBSERVED", out)

    def test_margin_breach_is_refused(self):
        out = self._mutate("margin-breach", lambda r: r.update(guard_free_kib=262143))
        self.assertIn("FIRST\tMARGIN_HELD", out)

    def test_guard_marker_loss_is_detected(self):
        def change(report):
            report["under_pressure"]["stderr"] = "no guard marker\n"
            report["under_pressure"]["stderr_sha256"] = TOOL_MODULE._digest("no guard marker\n")
        out = self._mutate("guard-missing", change)
        self.assertIn("FIRST\tGUARD_REFUSAL", out)

    def test_recovery_failure_is_detected(self):
        def change(report):
            report["after_release"]["rc"] = 1
        out = self._mutate("recovery-fail", change)
        self.assertIn("FIRST\tRECOVERY_RC", out)

    def test_output_integrity_mismatch_is_detected(self):
        def change(report):
            report["under_pressure"]["stderr"] = TOOL_MODULE.FAIL_MARKER + ": different bytes\n"
        out = self._mutate("output-drift", change)
        self.assertIn("FIRST\tOUTPUT_INTEGRITY", out)


class SafetyGuard(unittest.TestCase):
    def test_injector_refuses_when_margin_is_unavailable(self):
        original = TOOL_MODULE.free_kib
        TOOL_MODULE.free_kib = lambda _path: 100
        try:
            with self.assertRaises(SystemExit) as caught:
                TOOL_MODULE.inject(
                    type("Args", (), {
                        "guard_path": str(REPO),
                        "work_path": str(REPO),
                        "catalog": str(REPO / "tests" / "fixtures"),
                        "safety_margin_kib": 262144,
                        "max_write_kib": 8192,
                        "target_free_kib": 4,
                        "timeout_s": 1,
                    })(),
                    [sys.executable, "--version"],
                )
            self.assertIn("REFUSED_INSUFFICIENT_MARGIN", str(caught.exception))
        finally:
            TOOL_MODULE.free_kib = original

    def test_probe_reports_refusal_without_writing(self):
        done = run_cli(
            "probe", "--guard-path", str(REPO), "--work-path", str(REPO),
            "--safety-margin-kib", "999999999", "--max-write-kib", "1",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload["decision"], "REFUSED_INSUFFICIENT_MARGIN")
        self.assertFalse(payload["safe_to_inject"])


class ProductContract(unittest.TestCase):
    def test_scaffold_preserves_documented_rollback_and_cli_guard(self):
        source = SCAFFOLD.read_text(encoding="utf-8")
        self.assertIn("shutil.rmtree(target)", source)
        self.assertIn("except (PackValidationError, OSError, ValueError)", source)
        self.assertIn("CANOPY_SCAFFOLD_FAIL", source)
        self.assertIn("CANOPY_SCAFFOLD_PASS", source)


if __name__ == "__main__":
    unittest.main()
