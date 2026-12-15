"""Tests for tools/qa/state_matrix.py -- the shell interactive state matrix.

These are pure offline tests: no Qt, no guest, no VM and no acceptance claim.
Claims are fixtures written to temporary directories; no coverage is asserted
for this tree.

Run with:
    python -m unittest tests.test_c100_state_matrix -v
"""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from tests.subtest_tables_support import assert_rows

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.qa import state_matrix as matrix_module  # noqa: E402
from tools.qa.state_matrix import (  # noqa: E402
    COVERED,
    IMPOSSIBLE,
    MISSING,
    ClaimsError,
    Dimension,
    ImpossibilityRule,
    StateMatrixError,
    build_matrix,
    enumerate_states,
    first_impossibility,
    load_claims,
    main,
    parse_claims,
    parse_state_id,
    render_json,
    render_matrix,
    render_summary,
    state_id_for,
)

SMALL = (
    Dimension("session", ("unlocked", "locked")),
    Dimension("menu", ("none", "open")),
)
SMALL_RULES = (
    ImpossibilityRule(
        "SMALL_LOCK_MENU",
        "a menu cannot be open while the session is locked",
        lambda state: state["session"] == "locked" and state["menu"] == "open",
    ),
)


def full_claims(dimensions=matrix_module.DIMENSIONS, rules=matrix_module.RULES, claim="tests/fixture.py::test_state"):
    """Every reachable state claimed exactly once."""
    return {
        state.id: claim
        for state in enumerate_states(dimensions)
        if first_impossibility(state.fields, rules) is None
    }


class Ledger:
    """Write a claims fixture to a temporary directory."""

    def __init__(self):
        self._directory = tempfile.TemporaryDirectory(prefix="canopy-state-matrix-")
        self.root = Path(self._directory.name)

    def write(self, body, name="claims.json"):
        if not isinstance(body, str):
            body = json.dumps(body)
        path = self.root / name
        path.write_text(body, encoding="utf-8")
        return path

    def cleanup(self):
        self._directory.cleanup()


class DeclaredDimensionsTests(unittest.TestCase):
    def test_dimensions_are_the_declared_shell_surfaces_in_order(self):
        self.assertEqual(
            [(dimension.name, dimension.values) for dimension in matrix_module.DIMENSIONS],
            [
                ("panel", ("closed", "launcher", "quick-controls", "settings", "notifications")),
                ("menu", ("none", "open-unfocused", "open-focused", "submenu")),
                ("pointer", ("idle", "hover-dock", "hover-panel", "dragging")),
                ("focus", ("none", "overlays", "dock-tile", "window-content")),
                ("session", ("unlocked", "locked")),
                ("input-method", ("none", "active")),
            ],
        )

    def test_state_count_is_the_product_of_the_dimensions(self):
        expected = 1
        for dimension in matrix_module.DIMENSIONS:
            expected *= len(dimension.values)
        self.assertEqual(len(enumerate_states()), expected)
        self.assertEqual(len(enumerate_states()), 1280)

    def test_state_ids_are_unique_and_sorted(self):
        ids = [state.id for state in enumerate_states()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, sorted(ids))

    def test_every_state_id_parses_back_to_its_fields(self):
        for state in enumerate_states():
            self.assertEqual(parse_state_id(state.id), dict(state.fields))
            self.assertEqual(state_id_for(state.fields), state.id)

    def test_duplicate_dimension_value_is_rejected(self):
        with self.assertRaises(StateMatrixError):
            enumerate_states((Dimension("session", ("locked", "locked")),))

    def test_duplicate_dimension_name_is_rejected(self):
        with self.assertRaises(StateMatrixError):
            enumerate_states((Dimension("session", ("a",)), Dimension("session", ("b",))))

    def test_parse_rejects_wrong_arity_and_undeclared_value(self):
        with self.assertRaises(ClaimsError):
            parse_state_id("closed/none")
        with self.assertRaises(ClaimsError):
            parse_state_id("closed/none/idle/none/unlocked/mystery")

    def test_state_id_for_rejects_extra_and_missing_fields(self):
        fields = dict(next(iter(enumerate_states())).fields)
        with self.assertRaises(ClaimsError):
            state_id_for(dict(fields, bogus="x"))
        fields.pop("session")
        with self.assertRaises(ClaimsError):
            state_id_for(fields)


class CoverageTests(unittest.TestCase):
    def test_empty_claims_reports_every_reachable_state_missing(self):
        matrix = build_matrix({})
        assert_rows(self, (
            ('matrix.total', self.assertEqual, lambda: matrix.total, lambda: 1280),
            ('matrix.covered', self.assertEqual, lambda: matrix.covered, lambda: 0),
            ('matrix.missing', self.assertEqual, lambda: matrix.missing, lambda: matrix.reachable),
            ('matrix.covered + matrix.missing + matrix.impossible', self.assertEqual, lambda: matrix.covered + matrix.missing + matrix.impossible, lambda: matrix.total),
            ('len(matrix.missing_ids())', self.assertEqual, lambda: len(matrix.missing_ids()), lambda: matrix.missing),
        ))

    def test_fully_covered_matrix_has_no_missing_cells(self):
        claims = full_claims()
        matrix = build_matrix(claims)
        assert_rows(self, (
            ('matrix.covered', self.assertEqual, lambda: matrix.covered, lambda: matrix.reachable),
            ('matrix.missing', self.assertEqual, lambda: matrix.missing, lambda: 0),
            ('matrix.missing_ids()', self.assertEqual, lambda: matrix.missing_ids(), lambda: ()),
        ))
        statuses = {cell.status for cell in matrix.cells}
        self.assertEqual(statuses, {COVERED, IMPOSSIBLE})
        for cell in matrix.cells:
            if cell.status == COVERED:
                self.assertEqual(cell.claim, claims[cell.state.id])

    def test_every_reachable_state_can_be_claimed(self):
        matrix = build_matrix(full_claims())
        for cell in matrix.cells:
            if cell.status == IMPOSSIBLE:
                self.assertIsNone(cell.claim)
            elif cell.status == COVERED:
                self.assertEqual(cell.claim, "tests/fixture.py::test_state")
            else:  # pragma: no cover - guarded by the fully covered assertion
                self.fail("unexpected {} for {}".format(cell.status, cell.state.id))

    def test_covered_cell_always_names_its_claim(self):
        state_id = "launcher/none/idle/overlays/unlocked/none"
        matrix = build_matrix({state_id: "tests/test_c100_launcher_open.py::test_launcher_opens"})
        cell = matrix.cell(state_id)
        assert_rows(self, (
            ('cell.status', self.assertEqual, lambda: cell.status, lambda: COVERED),
            ('cell.claim', self.assertEqual, lambda: cell.claim, lambda: "tests/test_c100_launcher_open.py::test_launcher_opens"),
            ('"tests/test_c100_launcher_open.py::test_launcher_opens"', self.assertIn, lambda: "tests/test_c100_launcher_open.py::test_launcher_opens", lambda: render_summary(matrix)),
        ))

    def test_missing_cell_is_named_and_not_counted_as_covered(self):
        state_id = "closed/none/idle/none/unlocked/none"
        matrix = build_matrix({})
        cell = matrix.cell(state_id)
        self.assertEqual(cell.status, MISSING)
        self.assertIsNone(cell.claim)
        self.assertIn(state_id, matrix.missing_ids())
        self.assertIn(state_id, render_summary(matrix))

    def test_missing_ids_are_sorted(self):
        missing = build_matrix({}).missing_ids()
        self.assertEqual(list(missing), sorted(missing))

    def test_impossible_cell_reports_its_rule_and_reason(self):
        state_id = "launcher/open-focused/idle/overlays/locked/none"
        matrix = build_matrix({})
        cell = matrix.cell(state_id)
        assert_rows(self, (
            ('cell.status', self.assertEqual, lambda: cell.status, lambda: IMPOSSIBLE),
            ('cell.rule_id', self.assertEqual, lambda: cell.rule_id, lambda: "LOCK_PANEL"),
            ('cell.reason', self.assertEqual, lambda: cell.reason, lambda: "the lock screen covers every shell surface; no panel flyout can be presented behind it"),
            ('cell.reason #2', self.assertIn, lambda: cell.reason, lambda: render_summary(matrix)),
        ))

    def test_every_impossible_cell_has_a_declared_rule_and_reason(self):
        rules = {rule.rule_id: rule for rule in matrix_module.RULES}
        matrix = build_matrix({})
        impossible = [cell for cell in matrix.cells if cell.status == IMPOSSIBLE]
        self.assertEqual(len(impossible), matrix.impossible)
        for cell in impossible:
            self.assertIn(cell.rule_id, rules)
            self.assertEqual(cell.reason, rules[cell.rule_id].reason)
            self.assertTrue(cell.reason.strip())

    def test_no_state_is_both_covered_and_missing(self):
        claims = full_claims()
        for state_id in list(claims)[:50]:
            claims.pop(state_id)
        matrix = build_matrix(claims)
        covered = set(matrix.ids_with(COVERED))
        missing = set(matrix.missing_ids())
        self.assertFalse(covered & missing)
        self.assertEqual(matrix.covered, len(covered))
        self.assertEqual(matrix.missing, len(missing))

    def test_menu_open_with_no_focus_owner_is_declared_impossible(self):
        matrix = build_matrix({})
        cell = matrix.cell("closed/open-unfocused/idle/none/unlocked/none")
        self.assertEqual(cell.status, IMPOSSIBLE)
        self.assertEqual(cell.rule_id, "MENU_FOCUS")

    def test_locked_session_with_active_input_method_is_reachable(self):
        state_id = "closed/none/idle/overlays/locked/active"
        matrix = build_matrix({})
        cell = matrix.cell(state_id)
        self.assertEqual(cell.status, MISSING)
        self.assertNotIn(state_id, [c.state.id for c in matrix.cells if c.status == IMPOSSIBLE])

    def test_locked_menu_is_impossible_with_the_declared_reason(self):
        matrix = build_matrix({})
        cell = matrix.cell("closed/open-unfocused/idle/none/locked/none")
        assert_rows(self, (
            ('cell.status', self.assertEqual, lambda: cell.status, lambda: IMPOSSIBLE),
            ('cell.rule_id', self.assertIn, lambda: cell.rule_id, lambda: ("LOCK_MENU", "MENU_FOCUS")),
            ('"menu"', self.assertIn, lambda: "menu", lambda: "{} {}".format(cell.rule_id, cell.reason).lower()),
        ))


class SmallMatrixTests(unittest.TestCase):
    def test_small_matrix_counts(self):
        matrix = build_matrix(
            {"unlocked/none": "tests/small.py::test_open"},
            dimensions=SMALL,
            rules=SMALL_RULES,
        )
        self.assertEqual(
            matrix.counts(),
            {"total": 4, "reachable": 3, "covered": 1, "missing": 2, "impossible": 1},
        )

    def test_small_matrix_names_the_missing_cells(self):
        matrix = build_matrix(
            {"unlocked/none": "tests/small.py::test_open"},
            dimensions=SMALL,
            rules=SMALL_RULES,
        )
        assert_rows(self, (
            ('matrix.missing_ids()', self.assertEqual, lambda: matrix.missing_ids(), lambda: ("locked/none", "unlocked/open")),
            ('matrix.impossible_by_rule', self.assertEqual, lambda: matrix.impossible_by_rule, lambda: {"SMALL_LOCK_MENU": 1}),
            ('matrix.reasons["SMALL_LOCK_MENU"]', self.assertEqual, lambda: matrix.reasons["SMALL_LOCK_MENU"], lambda: "a menu cannot be open while the session is locked"),
        ))

    def test_small_matrix_ids_follow_the_declared_order(self):
        matrix = build_matrix({}, dimensions=SMALL, rules=SMALL_RULES)
        self.assertEqual(
            [cell.state.id for cell in matrix.cells],
            ["locked/none", "locked/open", "unlocked/none", "unlocked/open"],
        )


class ClaimsFileTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger()

    def tearDown(self):
        self.ledger.cleanup()

    def test_claim_naming_a_state_that_does_not_exist_is_reported(self):
        path = self.ledger.write({"schema": 1, "claims": {"closed/none/idle": "tests/x.py::test"}})
        claims = load_claims(path)
        matrix = build_matrix(claims)
        assert_rows(self, (
            ('matrix.unknown_claim_ids', self.assertEqual, lambda: matrix.unknown_claim_ids, lambda: ("closed/none/idle",)),
            ('matrix.covered', self.assertEqual, lambda: matrix.covered, lambda: 0),
            ('"UNKNOWN closed/none/idle"', self.assertIn, lambda: "UNKNOWN closed/none/idle", lambda: render_summary(matrix)),
        ))

    def test_duplicate_state_in_json_claims_is_rejected(self):
        path = self.ledger.write(
            '{"schema": 1, "claims": {'
            '"closed/none/idle/none/unlocked/none": "tests/a.py::test", '
            '"closed/none/idle/none/unlocked/none": "tests/b.py::test"}}'
        )
        with self.assertRaises(ClaimsError) as caught:
            load_claims(path)
        self.assertIn("duplicate", str(caught.exception))

    def test_duplicate_state_in_text_claims_is_rejected(self):
        path = self.ledger.write(
            "closed/none/idle/none/unlocked/none -> tests/a.py::test\n"
            "closed/none/idle/none/unlocked/none -> tests/b.py::test\n",
            name="claims.txt",
        )
        with self.assertRaises(ClaimsError) as caught:
            load_claims(path)
        self.assertIn("duplicate", str(caught.exception))

    def test_claim_for_an_impossible_state_is_rejected(self):
        path = self.ledger.write({"schema": 1, "claims": {
            "launcher/open-focused/idle/overlays/locked/none": "tests/a.py::test"}})
        with self.assertRaises(ClaimsError) as caught:
            build_matrix(load_claims(path))
        self.assertIn("impossible", str(caught.exception))

    def test_text_claims_ignore_comments_and_blank_lines(self):
        path = self.ledger.write(
            "# coverage ledger\n\n"
            "closed/none/idle/overlays/unlocked/none -> tests/a.py::test_dock\n"
            "   \n"
            "launcher/none/idle/overlays/unlocked/none -> tests/b.py::test_launcher\n",
            name="claims.txt",
        )
        claims = load_claims(path)
        self.assertEqual(len(claims), 2)
        matrix = build_matrix(claims)
        self.assertEqual(matrix.covered, 2)
        self.assertEqual(matrix.unknown_claim_ids, ())

    def test_blank_and_control_character_claims_are_rejected(self):
        for claim in ("", "   ", "tests/a.py::test\x07bell", "tests/a.py::test\ninjected"):
            with self.subTest(claim=repr(claim)):
                with self.assertRaises(ClaimsError):
                    parse_claims({"schema": 1, "claims": {
                        "closed/none/idle/none/unlocked/none": claim}})

    def test_non_string_claim_is_rejected(self):
        with self.assertRaises(ClaimsError):
            parse_claims({"schema": 1, "claims": {
                "closed/none/idle/none/unlocked/none": 7}})

    def test_schema_mismatch_and_unknown_keys_are_rejected(self):
        with self.assertRaises(ClaimsError):
            parse_claims({"schema": 2, "claims": {}})
        with self.assertRaises(ClaimsError):
            parse_claims({"schema": 1, "claims": {}, "extra": True})

    def test_missing_claims_file_is_a_claims_error(self):
        with self.assertRaises(ClaimsError):
            load_claims(self.ledger.root / "absent.json")

    def test_text_line_without_arrow_is_rejected(self):
        path = self.ledger.write("closed/none/idle/none/unlocked/none\n", name="claims.txt")
        with self.assertRaises(ClaimsError) as caught:
            load_claims(path)
        self.assertIn("line 1", str(caught.exception))


class RenderingTests(unittest.TestCase):
    @staticmethod
    def rendered_rows(text):
        return [
            line for line in text.splitlines()
            if line.count("/") == 5 and not line.startswith("id order")
        ]

    def test_render_is_deterministic_for_the_same_claims(self):
        claims = {"launcher/none/idle/overlays/unlocked/none": "tests/a.py::test"}
        # Oracle: the documented matrix for one claim, as literals.  Two
        # separate renders must both match it; comparing a render to itself
        # could not detect a changed count, claim or status.
        summary = render_summary(build_matrix(claims)).splitlines()
        assert_rows(self, (
            ('summary[0]', self.assertEqual, lambda: summary[0], lambda: "state matrix: 1280 combinations, 524 reachable, 756 impossible"),
            ('summary[2]', self.assertEqual, lambda: summary[2], lambda: "COVERED 1  MISSING 523  IMPOSSIBLE 756"),
            ('[line for line in summary\n             if line.startswith("  launcher/none/idle/overlays/unlocked/none ->")]', self.assertEqual, lambda: [line for line in summary
             if line.startswith("  launcher/none/idle/overlays/unlocked/none ->")], lambda: ["  launcher/none/idle/overlays/unlocked/none -> tests/a.py::test"]),
        ))
        document = json.loads(render_json(build_matrix(claims)))
        assert_rows(self, (
            ('document["counts"]', self.assertEqual, lambda: document["counts"], lambda: {
            "total": 1280, "reachable": 524, "covered": 1,
            "missing": 523, "impossible": 756}),
            ('document["unknown_claims"]', self.assertEqual, lambda: document["unknown_claims"], lambda: []),
            ('[cell for cell in document["cells"] if cell["status"] == COVERED]', self.assertEqual, lambda: [cell for cell in document["cells"] if cell["status"] == COVERED], lambda: [{"id": "launcher/none/idle/overlays/unlocked/none",
              "status": COVERED, "claim": "tests/a.py::test",
              "rule": None, "reason": None}]),
        ))

    def test_matrix_rendering_has_a_row_per_state_by_default(self):
        text = render_matrix(build_matrix({}))
        self.assertIn("id order: panel | menu | pointer | focus | session | input-method", text)
        rows = self.rendered_rows(text)
        assert_rows(self, (
            ('len(rows)', self.assertEqual, lambda: len(rows), lambda: 1280),
            ('sum(1 for row in rows if row.rstrip().endswith("MISSING"))', self.assertEqual, lambda: sum(1 for row in rows if row.rstrip().endswith("MISSING")), lambda: 524),
            ('sum(1 for row in rows if "IMPOSSIBLE (" in row)', self.assertEqual, lambda: sum(1 for row in rows if "IMPOSSIBLE (" in row), lambda: 756),
        ))

    def test_matrix_only_missing_lists_only_missing_rows(self):
        text = render_matrix(build_matrix({}), only="missing")
        rows = self.rendered_rows(text)
        self.assertEqual(len(rows), 524)
        self.assertTrue(all(row.rstrip().endswith("MISSING") for row in rows))
        self.assertNotIn("IMPOSSIBLE (", text)

    def test_json_report_carries_counts_and_missing_ids(self):
        matrix = build_matrix({})
        document = json.loads(render_json(matrix))
        assert_rows(self, (
            ('document["counts"]', self.assertEqual, lambda: document["counts"], lambda: matrix.counts()),
            ('document["missing_ids"]', self.assertEqual, lambda: document["missing_ids"], lambda: list(matrix.missing_ids())),
            ('len(document["cells"])', self.assertEqual, lambda: len(document["cells"]), lambda: 1280),
            ('document["id_order"]', self.assertEqual, lambda: document["id_order"], lambda: [d.name for d in matrix_module.DIMENSIONS]),
        ))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger()

    def tearDown(self):
        self.ledger.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_json_cli_report_matches_in_process_counts(self):
        path = self.ledger.write({"schema": 1, "claims": {
            "launcher/none/idle/overlays/unlocked/none": "tests/a.py::test"}})
        code, out, _ = self.run_cli("--claims", str(path), "--format", "json")
        self.assertEqual(code, 0)
        document = json.loads(out)
        self.assertEqual(document["counts"]["covered"], 1)
        self.assertEqual(document["counts"]["total"], 1280)

    def test_cli_unknown_claim_exits_two(self):
        path = self.ledger.write({"schema": 1, "claims": {"nope/nope": "tests/a.py::test"}})
        code, _, err = self.run_cli("--claims", str(path))
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)

    def test_cli_fail_on_missing_exits_one(self):
        code, _, err = self.run_cli("--fail-on", "missing")
        self.assertEqual(code, 1)
        self.assertIn("unclaimed", err)

    def test_cli_fully_claimed_matrix_passes_the_gate(self):
        path = self.ledger.write({"schema": 1, "claims": full_claims()})
        code, out, _ = self.run_cli("--claims", str(path), "--fail-on", "missing")
        self.assertEqual(code, 0)
        self.assertIn("MISSING 0", out)

    def test_cli_invalid_claims_exit_two(self):
        path = self.ledger.write("{\"schema\": 1, \"claims\": {\"a\": \"x\", \"a\": \"y\"}}")
        code, _, err = self.run_cli("--claims", str(path))
        self.assertEqual(code, 2)
        self.assertIn("INVALID CLAIMS", err)


if __name__ == "__main__":
    unittest.main()
