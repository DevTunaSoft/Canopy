"""Tests for tools/qa/state_matrix_verify.py -- the recount, not the ledger.

These are offline: they read the QML and the tests as bytes, evaluate no Qt and
start no session.  They pin the recound's rules so a future edit cannot silently
re-inflate the matrix with row states or accept a claim that is true with the
state off.

Run with:
    python -m unittest tests.test_c100_state_matrix_verify -v
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.qa import state_matrix as matrix_module  # noqa: E402
from tools.qa import state_matrix_verify as verify  # noqa: E402
from tools.qa.state_matrix import IMPOSSIBLE, build_matrix, load_claims  # noqa: E402


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = verify.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CountsTests(unittest.TestCase):
    def test_shipped_ledger_recounts_to_two_of_five_twenty_four(self):
        matrix = build_matrix(load_claims(verify.CLAIMS_PATH))
        self.assertEqual(matrix.total, 1280)
        self.assertEqual(matrix.reachable, 524)
        self.assertEqual(matrix.impossible, 756)
        self.assertEqual(matrix.covered, 2)
        self.assertEqual(matrix.missing, 522)

    def test_cli_exits_zero_on_the_shipped_tree(self):
        code, out, err = run_cli()
        self.assertEqual(code, 0, err)
        self.assertIn("COVERED 2  MISSING 522  IMPOSSIBLE 756", out)
        self.assertIn("panel states gained tonight: 9 values in 6 roster groups", out)

    def test_roster_does_not_change_the_shell_counts(self):
        matrix = build_matrix(load_claims(verify.CLAIMS_PATH))
        audits = verify.audit_roster(matrix)
        self.assertEqual(len(audits), 6)
        totals = verify._totals(audits)
        self.assertEqual(totals["panel_state_values"], 9)
        self.assertEqual(totals["panel_state_reachable"], 3)
        self.assertEqual(totals["panel_state_unreachable"], 6)


class RosterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matrix = build_matrix(load_claims(verify.CLAIMS_PATH))
        cls.audits = verify.audit_roster(cls.matrix)

    def test_every_owner_cell_is_a_reachable_shell_state(self):
        for audit in self.audits:
            with self.subTest(key=audit.state.key):
                cell = self.matrix.cell(audit.state.owner_cell)
                self.assertNotEqual(cell.status, IMPOSSIBLE)
                self.assertIn(audit.state.owner_cell, (verify.ROW_CELL, verify.SETTINGS_CELL))

    def test_no_roster_problem(self):
        problems = [p for audit in self.audits for p in audit.problems]
        self.assertEqual(problems, [])

    def test_reachability_partitions_every_row(self):
        for audit in self.audits:
            with self.subTest(key=audit.state.key):
                self.assertEqual(
                    set(audit.state.reachable_values) | set(audit.state.unreachable),
                    set(audit.state.values),
                )
                self.assertEqual(
                    set(audit.state.reachable_values) & set(audit.state.unreachable),
                    set(),
                )

    def test_every_unreachable_value_names_a_reason(self):
        for audit in self.audits:
            for value, reason in audit.state.unreachable.items():
                with self.subTest(key=audit.state.key, value=value):
                    self.assertTrue(reason.strip())

    def test_a_static_parse_is_never_claimable(self):
        for audit in self.audits:
            with self.subTest(key=audit.state.key):
                self.assertIn(audit.state.drive_kind, ("static", "transition", "none"))
                if audit.state.drive_kind != "transition":
                    self.assertFalse(audit.claimable)

    def test_the_six_groups_are_the_states_named_in_the_brief(self):
        keys = {audit.state.key for audit in self.audits}
        self.assertEqual(
            keys,
            {
                "network-available",
                "network-pending",
                "network-read-only",
                "network-unavailable",
                "settings-host-status",
                "volume-detail",
            },
        )

    def test_the_three_state_row_lists_all_three_values(self):
        by_key = {audit.state.key: audit for audit in self.audits}
        values = set()
        for key in ("network-available", "network-read-only", "network-unavailable"):
            values |= set(by_key[key].state.values)
        self.assertEqual(values, {"available", "read-only", "unavailable"})


class ClaimRuleTests(unittest.TestCase):
    def test_the_two_shipped_claims_are_transition_dependent(self):
        claims = load_claims(verify.CLAIMS_PATH)
        for state_id, claim in claims.items():
            with self.subTest(state=state_id):
                audit = verify.audit_claim(state_id, claim)
                self.assertTrue(audit.honest, audit.problems)
                self.assertTrue(audit.post_transition)

    def test_an_assertion_absent_from_the_body_is_rejected(self):
        audit = verify.audit_claim(
            "quick-controls/none/idle/overlays/unlocked/none",
            "test=tests/test_c100_state_claims_quick_controls.py::"
            "QuickControlsBridgeCompiledTests::test_bridge_open_transitions_the_real_overlay"
            " | drives=QuickControlsBridge | assert=NEVER_EMITTED_TOKEN | verified=2026-12-04",
        )
        self.assertFalse(audit.honest)
        self.assertTrue(any("assert token absent" in p for p in audit.problems))

    def test_a_claim_without_all_four_fields_is_rejected(self):
        audit = verify.audit_claim(
            "quick-controls/none/idle/overlays/unlocked/none",
            "tests/test_a.py::test_b just names a test",
        )
        self.assertFalse(audit.honest)
        self.assertTrue(any("test id is not" in p for p in audit.problems))

    def test_fail_on_false_verified_exits_one(self):
        body = {
            "schema": 1,
            "claims": {
                "quick-controls/none/idle/overlays/unlocked/none":
                    "test=tests/test_c100_state_claims_quick_controls.py::"
                    "QuickControlsBridgeCompiledTests::test_bridge_open_transitions_the_real_overlay"
                    " | drives=QuickControlsBridge | assert=NEVER_EMITTED_TOKEN | verified=2026-12-04"
            },
        }
        with tempfile.TemporaryDirectory(prefix="canopy-recount-") as directory:
            path = Path(directory) / "claims.json"
            path.write_text(json.dumps(body), encoding="utf-8")
            code, _, err = run_cli("--claims", str(path), "--fail-on", "false-verified")
        self.assertEqual(code, 1)
        self.assertIn("not transition-dependent", err)

    def test_the_demoted_states_are_not_in_the_ledger(self):
        claims = load_claims(verify.CLAIMS_PATH)
        for state_id, _, _ in verify.DEMOTIONS:
            with self.subTest(state=state_id):
                self.assertNotIn(state_id, claims)


if __name__ == "__main__":
    unittest.main()
