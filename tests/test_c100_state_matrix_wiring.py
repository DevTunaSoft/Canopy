"""Wiring tests for the state-matrix coverage gate.

These tests pin the numbers ``docs/QUALITY.md`` carries, the claims the tool
accepts as coverage, the skip path for ``--execute`` and the two negative
controls that stop a ledger or a docs edit from inflating coverage silently.
They are offline: no Qt, no compiled binary, no session.

Run with:
    python -m unittest tests.test_c100_state_matrix_wiring -v
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import check_foundation  # noqa: E402
from tools.qa import state_matrix_verify as verify  # noqa: E402
from tools.qa.state_matrix import build_matrix, load_claims  # noqa: E402

QUICK_CONTROLS = "quick-controls/none/idle/overlays/unlocked/none"
SETTINGS = "settings/none/idle/overlays/unlocked/none"
IME_STATES = (
    "closed/none/hover-dock/window-content/unlocked/active",
    "closed/none/idle/window-content/unlocked/active",
    "launcher/none/hover-dock/overlays/unlocked/active",
    "launcher/none/hover-panel/overlays/unlocked/active",
    "launcher/none/idle/overlays/unlocked/active",
)
COVERED_STATES = frozenset((SETTINGS,) + IME_STATES)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = verify.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def shipped_matrix():
    return build_matrix(load_claims(verify.CLAIMS_PATH))


class CountTests(unittest.TestCase):
    def test_counts_at_the_current_trunk(self):
        matrix = shipped_matrix()
        self.assertEqual(matrix.total, 1280)
        self.assertEqual(matrix.reachable, 524)
        self.assertEqual(matrix.impossible, 756)
        self.assertEqual(matrix.covered, 6)
        self.assertEqual(matrix.missing, 518)

    def test_reachable_plus_impossible_is_the_whole_product(self):
        matrix = shipped_matrix()
        self.assertEqual(matrix.reachable + matrix.impossible, matrix.total)
        self.assertEqual(sum(matrix.impossible_by_rule.values()), matrix.impossible)
        self.assertEqual(matrix.covered + matrix.missing, matrix.reachable)

    def test_covered_set_is_exactly_the_six_claimed_states(self):
        matrix = shipped_matrix()
        covered = dict(verify.covered_states(matrix))
        self.assertEqual(set(covered), set(COVERED_STATES))
        self.assertIn("test_classic_settings_reachability.py", covered[SETTINGS])
        for state_id in IME_STATES:
            self.assertIn("test_c100_classic_ime_facility.py", covered[state_id])

    def test_every_covered_claim_is_honest(self):
        matrix = shipped_matrix()
        for state_id, claim in matrix.claims.items():
            with self.subTest(state=state_id):
                audit = verify.audit_claim(state_id, claim)
                self.assertTrue(audit.honest, audit.problems)

    def test_covered_count_equals_the_honest_claims(self):
        matrix = shipped_matrix()
        audits = [verify.audit_claim(sid, claim) for sid, claim in matrix.claims.items()]
        self.assertEqual(matrix.covered, sum(1 for audit in audits if audit.honest))


class DocsAgreementTests(unittest.TestCase):
    def test_docs_row_matches_the_tool(self):
        matrix = shipped_matrix()
        self.assertEqual(verify.docs_disagreements(matrix), ())
        documented = verify.documented_counts()
        self.assertIsNotNone(documented)
        self.assertEqual(documented, verify.measured_counts(matrix))

    def test_docs_row_names_the_command_that_produces_it(self):
        text = verify.QUALITY_PATH.read_text(encoding="utf-8")
        self.assertIn(verify.CLAIMS_COMMAND, text)

    def test_a_docs_figure_of_ten_is_rejected(self):
        matrix = shipped_matrix()
        with tempfile.TemporaryDirectory(prefix="canopy-docs-") as directory:
            copy = Path(directory) / "QUALITY.md"
            shutil.copyfile(verify.QUALITY_PATH, copy)
            original = copy.read_text(encoding="utf-8")
            inflated = original.replace(
                "| 1280 | 524 | 756 | 6 | 518 |",
                "| 1280 | 524 | 756 | 10 | 514 |",
            )
            self.assertNotEqual(inflated, original)
            copy.write_text(inflated, encoding="utf-8")
            problems = verify.docs_disagreements(matrix, copy)
        self.assertTrue(any("10 covered" in problem for problem in problems), problems)
        self.assertTrue(any("514 missing" in problem for problem in problems), problems)

    def test_foundation_check_runs_the_state_matrix(self):
        errors, summary = check_foundation.validate_state_matrix()
        self.assertEqual(errors, [])
        self.assertIn("1280 total", summary)
        self.assertIn("6 covered", summary)
        self.assertIn("518 missing", summary)


class SkipPathTests(unittest.TestCase):
    def test_missing_compiled_binary_is_a_named_skip_not_a_pass(self):
        claim = load_claims(verify.CLAIMS_PATH)[SETTINGS]
        audit = verify.audit_claim(SETTINGS, claim)
        with mock.patch.dict(os.environ, {"CANOPY_CLASSIC_BINARY": ""}):
            verdict, detail = verify.execute_claim(audit)
        self.assertEqual(verdict, "SKIP")
        self.assertIn("CANOPY_CLASSIC_BINARY", detail)
        self.assertNotEqual(verdict, "PASS")

    def test_skipped_unittest_output_is_classified_skip(self):
        output = (
            "test_compiled_settings_shortcut_and_dock_paths "
            "(tests.test_classic_settings_reachability.CompiledFixtureTests) ... "
            "skipped 'set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike'\n"
            "\n----------------------------------------------------------------------\n"
            "Ran 1 test in 0.001s\n\nOK (skipped=1)\n"
        )
        verdict, reason = verify.classify_execution(0, output)
        self.assertEqual(verdict, "SKIP")
        self.assertIn("CANOPY_CLASSIC_BINARY", reason)

    def test_a_real_pass_is_the_only_pass(self):
        verdict, _ = verify.classify_execution(0, "Ran 1 test in 0.001s\n\nOK\n")
        self.assertEqual(verdict, "PASS")


class NegativeControlTests(unittest.TestCase):
    def _ledger_with_one_extra_claim(self, directory):
        body = {
            "schema": 1,
            "claims": dict(load_claims(verify.CLAIMS_PATH)),
        }
        body["claims"][QUICK_CONTROLS] = (
            "test=tests/test_c100_state_claims_quick_controls.py::"
            "QuickControlsBridgeCompiledTests::test_bridge_open_transitions_the_real_overlay"
            " | drives=QuickControlsBridge | assert=BRIDGE_OPENED 1"
            " | verified=2026-12-04"
        )
        path = Path(directory) / "claims.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        return path

    def test_an_extra_claim_inflates_the_raw_count_but_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="canopy-claims-") as directory:
            path = self._ledger_with_one_extra_claim(directory)
            matrix = build_matrix(load_claims(path))
            self.assertEqual(matrix.covered, 7)
            audit = verify.audit_claim(QUICK_CONTROLS, matrix.claims[QUICK_CONTROLS])
            self.assertFalse(audit.honest)
            self.assertTrue(any("test method not found" in p for p in audit.problems))
            errors, _ = verify.foundation_report(root=ROOT, claims_path=path)
            self.assertTrue(any("not transition-dependent" in e for e in errors), errors)

    def test_fail_on_false_verified_exits_one_for_the_extra_claim(self):
        with tempfile.TemporaryDirectory(prefix="canopy-claims-") as directory:
            path = self._ledger_with_one_extra_claim(directory)
            code, _, err = run_cli("--claims", str(path), "--fail-on", "false-verified")
        self.assertEqual(code, 1)
        self.assertIn("not transition-dependent", err)

    def test_a_missing_ledger_is_an_error_not_an_empty_pass(self):
        with tempfile.TemporaryDirectory(prefix="canopy-claims-") as directory:
            errors, summary = verify.foundation_report(
                root=ROOT, claims_path=Path(directory) / "absent.json"
            )
        self.assertTrue(any("ledger missing" in e for e in errors), errors)
        self.assertIn("not measured", summary)


class ClaimExecutionTests(unittest.TestCase):
    """A claim counts only when its cited test ran and passed."""

    def claim(self):
        return load_claims(verify.CLAIMS_PATH)[SETTINGS]

    def records(self, outcome, message=""):
        test = self.claim().split("|")[0].partition("=")[2].strip()
        return [{"id": verify.unittest_id(test), "outcome": outcome, "message": message}]

    def test_a_passing_cited_test_proves_the_claim(self):
        self.assertEqual(verify.execution_problems({SETTINGS: self.claim()}, self.records("success")), ())

    def test_a_skipped_test_without_a_declared_prerequisite_fails(self):
        claims = {SETTINGS: self.claim().replace(" | skip=CANOPY_CLASSIC_BINARY", "")}
        problems = verify.execution_problems(claims, self.records("skip", "no artifact"))
        self.assertTrue(any("ended skip" in problem for problem in problems), problems)

    def test_a_declared_prerequisite_accepts_only_that_skip_reason(self):
        claims = {SETTINGS: self.claim()}
        self.assertEqual(
            verify.execution_problems(claims, self.records("skip", "set CANOPY_CLASSIC_BINARY first")), ())
        self.assertTrue(verify.execution_problems(claims, self.records("skip", "something else")))

    def test_a_cited_test_that_never_ran_fails(self):
        problems = verify.execution_problems({SETTINGS: self.claim()}, [])
        self.assertTrue(any("never ran" in problem for problem in problems), problems)

    def test_a_cited_test_that_can_skip_must_declare_the_prerequisite(self):
        audit = verify.audit_claim(
            SETTINGS, self.claim().replace(" | skip=CANOPY_CLASSIC_BINARY", ""))
        self.assertFalse(audit.honest)
        self.assertTrue(any("can skip" in problem for problem in audit.problems), audit.problems)

    def test_the_foundation_guard_judges_the_suite_report(self):
        claims = load_claims(verify.CLAIMS_PATH)
        passed = [
            {"id": verify.unittest_id(claim.split("|")[0].split("=", 1)[1].strip()),
             "outcome": "success"}
            for claim in claims.values()
        ]
        self.assertEqual(check_foundation.claim_execution_errors(passed), ())
        skipped = [dict(record, outcome="skip", message="no artifact") for record in passed]
        self.assertTrue(check_foundation.claim_execution_errors(skipped))


class MachineReadableTests(unittest.TestCase):
    def test_json_report_carries_the_same_counts(self):
        code, out, err = run_cli("--format", "json")
        self.assertEqual(code, 0, err)
        document = json.loads(out)
        self.assertEqual(document["matrix"]["total"], 1280)
        self.assertEqual(document["matrix"]["reachable"], 524)
        self.assertEqual(document["matrix"]["impossible"], 756)
        self.assertEqual(document["matrix"]["covered"], 6)
        self.assertEqual(document["matrix"]["missing"], 518)
        self.assertTrue(document["docs"]["agree"])
        self.assertEqual(
            {entry["state"] for entry in document["covered"]}, set(COVERED_STATES)
        )


if __name__ == "__main__":
    unittest.main()
