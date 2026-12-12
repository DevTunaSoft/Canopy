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
from tests.subtest_tables_support import assert_rows  # noqa: E402
from tools.qa import state_matrix_verify as verify  # noqa: E402
from tools.qa.state_matrix import build_matrix, load_claims  # noqa: E402

QUICK_CONTROLS = "quick-controls/none/idle/overlays/unlocked/none"
SETTINGS = "settings/none/idle/overlays/unlocked/none"
LAUNCHER = "launcher/none/idle/overlays/unlocked/none"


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
        assert_rows(self, (("total", self.assertEqual, lambda: matrix.total, lambda: 1280), ("reachable", self.assertEqual, lambda: matrix.reachable, lambda: 524), ("impossible", self.assertEqual, lambda: matrix.impossible, lambda: 756), ("covered", self.assertEqual, lambda: matrix.covered, lambda: 2), ("missing", self.assertEqual, lambda: matrix.missing, lambda: 522)))

    def test_reachable_plus_impossible_is_the_whole_product(self):
        matrix = shipped_matrix()
        assert_rows(self, (("sum", self.assertEqual, lambda: matrix.reachable + matrix.impossible, lambda: matrix.total), ("by_rule", self.assertEqual, lambda: sum(matrix.impossible_by_rule.values()), lambda: matrix.impossible), ("split", self.assertEqual, lambda: matrix.covered + matrix.missing, lambda: matrix.reachable)))

    def test_covered_set_is_exactly_the_two_driven_states(self):
        matrix = shipped_matrix()
        covered = dict(verify.covered_states(matrix))
        assert_rows(self, (("set", self.assertEqual, lambda: set(covered), lambda: {SETTINGS, QUICK_CONTROLS}), ("settings_file", self.assertIn, lambda: "test_classic_settings_reachability.py", lambda: covered[SETTINGS]), ("qc_file", self.assertIn, lambda: "test_c100_state_claims_quick_controls.py", lambda: covered[QUICK_CONTROLS])))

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
        documented = verify.documented_counts()
        assert_rows(self, (("disagreements", self.assertEqual, lambda: verify.docs_disagreements(matrix), lambda: ()), ("documented", self.assertIsNotNone, lambda: documented, lambda: True), ("agree", self.assertEqual, lambda: documented, lambda: verify.measured_counts(matrix))))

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
                "| 1280 | 524 | 756 | 2 | 522 |",
                "| 1280 | 524 | 756 | 10 | 514 |",
            )
            self.assertNotEqual(inflated, original)
            copy.write_text(inflated, encoding="utf-8")
            problems = verify.docs_disagreements(matrix, copy)
        assert_rows(self, (("covered", self.assertTrue, lambda: any("10 covered" in problem for problem in problems), lambda: True), ("missing", self.assertTrue, lambda: any("514 missing" in problem for problem in problems), lambda: True)))

    def test_foundation_check_runs_the_state_matrix(self):
        errors, summary = check_foundation.validate_state_matrix()
        assert_rows(self, (("errors", self.assertEqual, lambda: errors, lambda: []), ("total", self.assertIn, lambda: "1280 total", lambda: summary), ("covered", self.assertIn, lambda: "2 covered", lambda: summary), ("missing", self.assertIn, lambda: "522 missing", lambda: summary)))


class SkipPathTests(unittest.TestCase):
    def test_missing_compiled_binary_is_a_named_skip_not_a_pass(self):
        claim = load_claims(verify.CLAIMS_PATH)[SETTINGS]
        audit = verify.audit_claim(SETTINGS, claim)
        with mock.patch.dict(os.environ, {"CANOPY_CLASSIC_BINARY": ""}):
            verdict, detail = verify.execute_claim(audit)
        assert_rows(self, (("verdict", self.assertEqual, lambda: verdict, lambda: "SKIP"), ("detail_name", self.assertIn, lambda: "CANOPY_CLASSIC_BINARY", lambda: detail), ("not_pass", self.assertNotEqual, lambda: verdict, lambda: "PASS")))

    def test_skipped_unittest_output_is_classified_skip(self):
        output = (
            "test_compiled_settings_shortcut_and_dock_paths "
            "(tests.test_classic_settings_reachability.CompiledFixtureTests) ... "
            "skipped 'set CANOPY_CLASSIC_BINARY to the built canopy-classic-spike'\n"
            "\n----------------------------------------------------------------------\n"
            "Ran 1 test in 0.001s\n\nOK (skipped=1)\n"
        )
        verdict, reason = verify.classify_execution(0, output)
        assert_rows(self, (("verdict", self.assertEqual, lambda: verdict, lambda: "SKIP"), ("reason_name", self.assertIn, lambda: "CANOPY_CLASSIC_BINARY", lambda: reason)))

    def test_a_real_pass_is_the_only_pass(self):
        verdict, _ = verify.classify_execution(0, "Ran 1 test in 0.001s\n\nOK\n")
        self.assertEqual(verdict, "PASS")


class NegativeControlTests(unittest.TestCase):
    def _ledger_with_one_extra_claim(self, directory):
        # The shipped ledger already carries the honest quick-controls claim,
        # so the negative control needs a genuinely dishonest extra: a claim
        # whose asserted token never appears after the drive is rejected by
        # audit_claim() even though the raw enumerator still counts it.
        body = {
            "schema": 1,
            "claims": dict(load_claims(verify.CLAIMS_PATH)),
        }
        body["claims"][LAUNCHER] = (
            "test=tests/test_c100_state_claims_quick_controls.py::"
            "QuickControlsBridgeCompiledTests::test_bridge_open_transitions_the_real_overlay"
            " | drives=QuickControlsBridge | assert=NEVER_PRINTED_TOKEN"
            " | verified=2026-12-04"
        )
        path = Path(directory) / "claims.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        return path

    def test_an_extra_claim_inflates_the_raw_count_but_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="canopy-claims-") as directory:
            path = self._ledger_with_one_extra_claim(directory)
            matrix = build_matrix(load_claims(path))
            self.assertEqual(matrix.covered, 3)
            audit = verify.audit_claim(LAUNCHER, matrix.claims[LAUNCHER])
            self.assertFalse(audit.honest)
            self.assertTrue(
                any("assert token absent" in p for p in audit.problems),
                audit.problems)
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


class MachineReadableTests(unittest.TestCase):
    def test_json_report_carries_the_same_counts(self):
        code, out, err = run_cli("--format", "json")
        self.assertEqual(code, 0, err)
        document = json.loads(out)
        assert_rows(self, (("total", self.assertEqual, lambda: document["matrix"]["total"], lambda: 1280), ("reachable", self.assertEqual, lambda: document["matrix"]["reachable"], lambda: 524), ("impossible", self.assertEqual, lambda: document["matrix"]["impossible"], lambda: 756), ("covered", self.assertEqual, lambda: document["matrix"]["covered"], lambda: 2), ("missing", self.assertEqual, lambda: document["matrix"]["missing"], lambda: 522), ("agree", self.assertTrue, lambda: document["docs"]["agree"], lambda: True), ("states", self.assertEqual, lambda: {entry["state"] for entry in document["covered"]}, lambda: {SETTINGS, QUICK_CONTROLS})))


if __name__ == "__main__":
    unittest.main()
