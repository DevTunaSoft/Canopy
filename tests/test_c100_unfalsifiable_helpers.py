"""Contract tests for the unfalsifiable-equality audit.

Every case is a synthetic fragment: the analyzer never imports or executes the
code it inspects, so the test doubles as the specification of each shape.
"""
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from tools.qa import unfalsifiable_helpers as audit

PROLOGUE = "from canopy_features.launcher import render, panel_identity\n"


def findings(source: str) -> list[audit.Finding]:
    return audit.analyze_source(PROLOGUE + source, "synthetic.py")


def one(source: str) -> audit.Finding:
    found = findings(source)
    assert len(found) == 1, found
    return found[0]


class DirectShapeTests(unittest.TestCase):
    def test_direct_same_call_is_a_tautology(self):
        item = one(
            "def test_x(self):\n"
            "    self.assertEqual(render(record), render(record))\n"
        )
        self.assertEqual((item.shape, item.classification), ("same-expression", "tautology"))
        self.assertIn("render(record)", item.expression)

    def test_direct_same_call_wrapped_in_json_dumps(self):
        item = one(
            "import json\n"
            "def test_bytes(self):\n"
            "    self.assertEqual(json.dumps(render(record), sort_keys=True),\n"
            "                     json.dumps(render(record), sort_keys=True))\n"
        )
        self.assertEqual(item.classification, "tautology")
        self.assertEqual(item.shape, "same-expression")

    def test_same_call_on_a_bound_receiver(self):
        item = one(
            "def test_bytes(self):\n"
            "    first = render(record)\n"
            "    self.assertEqual(first.to_json_bytes(), first.to_json_bytes())\n"
        )
        self.assertEqual(item.classification, "tautology")
        self.assertEqual(item.expression, "first.to_json_bytes()")

    def test_assert_true_equality_is_covered(self):
        item = one(
            "def test_x(self):\n"
            "    self.assertTrue(render(record) == render(record))\n"
        )
        self.assertEqual((item.shape, item.classification), ("same-expression", "tautology"))

    def test_assert_dict_equal_is_covered(self):
        item = one(
            "def test_x(self):\n"
            "    self.assertDictEqual(render(record), render(record))\n"
        )
        self.assertEqual(item.classification, "tautology")

    DIFFERENT_ARGUMENTS_ARE_NOT_A_TAUTOLOGY_ROWS = (
        (
            'test_different_arguments_are_not_a_tautology',
            'def test_x(self):\n    self.assertEqual(render(one), render(two))\n',
        ),
        (
            'test_different_receivers_are_not_a_tautology',
            'def test_x(self):\n    self.assertEqual(left.read_bytes(), right.read_bytes())\n',
        ),
        (
            'test_equality_without_a_call_is_not_reported',
            'def test_x(self):\n    self.assertEqual(value, value)\n',
        ),
        # The mirror defect (an assertion that can never pass) is a different
        # class; this audit only reports assertions that can never fail.
        (
            'test_assert_not_equal_is_out_of_scope',
            'def test_x(self):\n    self.assertNotEqual(render(record), render(record))\n',
        ),
    )

    def test_different_arguments_are_not_a_tautology_rows(self):
        for label, *row in self.DIFFERENT_ARGUMENTS_ARE_NOT_A_TAUTOLOGY_ROWS:
            with self.subTest(label):
                self.assertEqual(findings(row[0]), [])


class IndirectShapeTests(unittest.TestCase):
    def test_variable_rebind_is_indirect_tautology(self):
        item = one(
            "def test_x(self):\n"
            "    expected = render(record)\n"
            "    self.assertEqual(render(record), expected)\n"
        )
        self.assertEqual((item.shape, item.classification), ("variable-rebind", "tautology"))

    VARIABLE_REBIND_IN_REVERSE_ORDER_ROWS = (
        (
            'test_variable_rebind_in_reverse_order',
            'def test_x(self):\n    expected = render(record)\n    self.assertEqual(expected, render(record))\n',
            'tautology',
        ),
        (
            'test_rebinding_without_intervening_work_is_a_tautology',
            'def test_x(self):\n    first = render(record)\n    self.assertEqual(render(record), first)\n',
            'tautology',
        ),
    )

    def test_variable_rebind_in_reverse_order_rows(self):
        for label, *row in self.VARIABLE_REBIND_IN_REVERSE_ORDER_ROWS:
            with self.subTest(label):
                item = one(row[0])
                self.assertEqual(item.classification, row[1])

    BEFORE_AFTER_SNAPSHOT_WITH_INTERVENING_WORK_IS_EXCLUDED_ROWS = (
        (
            'test_before_after_snapshot_with_intervening_work_is_excluded',
            'def test_x(self):\n    before = path.read_bytes()\n    render(record)\n    self.assertEqual(path.read_bytes(), before)\n',
        ),
        (
            'test_prior_snapshot_name_is_excluded_even_adjacent',
            'def test_x(self):\n    original = path.read_bytes()\n    self.assertEqual(path.read_bytes(), original)\n',
        ),
        (
            'test_invariant_test_name_excludes_adjacent_rebind',
            'def test_x_never_writes(self):\n    first = path.read_bytes()\n    self.assertEqual(path.read_bytes(), first)\n',
        ),
    )

    def test_before_after_snapshot_with_intervening_work_is_excluded_rows(self):
        for label, *row in self.BEFORE_AFTER_SNAPSHOT_WITH_INTERVENING_WORK_IS_EXCLUDED_ROWS:
            with self.subTest(label):
                self.assertEqual(findings(row[0]), [])


class HelperShapeTests(unittest.TestCase):
    def test_helper_that_returns_its_argument_is_a_tautology(self):
        item = one(
            "def passthrough(value):\n"
            "    return value\n"
            "def test_x(self):\n"
            "    self.assertEqual(passthrough(record), record)\n"
        )
        self.assertEqual((item.shape, item.classification), ("identity-helper", "tautology"))
        self.assertIn("passthrough", item.reason)

    def test_helper_returning_its_argument_in_reverse_order(self):
        item = one(
            "def echo(value):\n"
            "    return value\n"
            "def test_x(self):\n"
            "    self.assertEqual(record, echo(record))\n"
        )
        self.assertEqual(item.classification, "tautology")

    def test_helper_that_returns_a_different_value_is_not_flagged(self):
        self.assertEqual(findings(
            "def transform(value):\n"
            "    return value.strip()\n"
            "def test_x(self):\n"
            "    self.assertEqual(transform(record), record)\n"
        ), [])


class FixtureShapeTests(unittest.TestCase):
    def test_fixture_built_expectation_is_self_referential(self):
        item = one(
            "def expected_plan(record):\n"
            "    return render(record)\n"
            "def test_x(self):\n"
            "    self.assertEqual(render(record), expected_plan(record))\n"
        )
        self.assertEqual(
            (item.shape, item.classification), ("fixture-expectation", "self-referential")
        )
        self.assertIn("expected_plan", item.reason)

    def test_fixture_expectation_inside_a_list(self):
        item = one(
            "def identity_of(row_id):\n"
            "    return panel_identity(row_id)\n"
            "def test_x(self):\n"
            "    view = render(record)\n"
            "    self.assertEqual([row.identity for row in view.rows],\n"
            "                     [identity_of('a')])\n"
        )
        self.assertEqual(item.classification, "self-referential")
        self.assertIn("identity_of", item.reason)

    def test_fixture_built_in_setup_is_self_referential(self):
        results = findings(
            "class Tests(unittest.TestCase):\n"
            "    def setUp(self):\n"
            "        self.expected = render(record)\n"
            "    def test_x(self):\n"
            "        self.assertEqual(render(record), self.expected)\n"
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].shape, "setup-fixture")
        self.assertEqual(results[0].classification, "self-referential")

    FIXTURE_USED_ONLY_TO_BUILD_INPUT_IS_NOT_AN_ORACLE_ROWS = (
        (
            'test_fixture_used_only_to_build_input_is_not_an_oracle',
            "def record():\n    return WindowRecord(1, 'nemo')\ndef test_x(self):\n    self.assertEqual(classify(record()), ResolvedRole('app', True))\n",
        ),
        (
            'test_constructor_only_helper_is_not_an_oracle',
            "def manifest():\n    return ReleaseManifest('1.0')\ndef test_x(self):\n    self.assertEqual(ReleaseManifest.from_mapping(data), manifest())\n",
        ),
    )

    def test_fixture_used_only_to_build_input_is_not_an_oracle_rows(self):
        for label, *row in self.FIXTURE_USED_ONLY_TO_BUILD_INPUT_IS_NOT_AN_ORACLE_ROWS:
            with self.subTest(label):
                self.assertEqual(findings(row[0]), [])


class RoundTripTests(unittest.TestCase):
    def test_named_round_trip_against_the_input_is_legitimate(self):
        item = one(
            "def test_round_trip(self):\n"
            "    doc = load()\n"
            "    self.assertEqual(decode(encode(doc)), doc)\n"
        )
        self.assertEqual((item.shape, item.classification), ("round-trip", "legitimate"))

    ROUND_TRIP_THROUGH_A_NAMED_WIRE_VALUE_IS_LEGITIMATE_ROWS = (
        (
            'test_round_trip_through_a_named_wire_value_is_legitimate',
            'def test_round_trip_through_wire(self):\n    wire = to_wire(record)\n    self.assertEqual(from_wire(wire), wire)\n',
            'legitimate',
        ),
        # A test whose name contains "round_trip" does not make every assertion
        # a round trip: the oracle must still be the input, not a second call.
        (
            'test_flat_call_in_a_round_trip_named_test_is_not_legitimate',
            'def test_round_trip(self):\n    self.assertEqual(render(record), render(record))\n',
            'tautology',
        ),
    )

    def test_round_trip_through_a_named_wire_value_is_legitimate_rows(self):
        for label, *row in self.ROUND_TRIP_THROUGH_A_NAMED_WIRE_VALUE_IS_LEGITIMATE_ROWS:
            with self.subTest(label):
                item = one(row[0])
                self.assertEqual(item.classification, row[1])

    LITERAL_ORACLE_WITH_A_FLAT_CALL_IS_NOT_A_ROUND_TRIP_ROWS = (
        (
            'test_literal_oracle_with_a_flat_call_is_not_a_round_trip',
            "def test_round_trip(self):\n    self.assertEqual('INSTALLED', status(home))\n",
        ),
        (
            'test_idempotence_is_not_reported_as_a_tautology',
            'def test_normalise_is_idempotent(self):\n    self.assertEqual(normalise(normalise(text)), normalise(text))\n',
        ),
    )

    def test_literal_oracle_with_a_flat_call_is_not_a_round_trip_rows(self):
        for label, *row in self.LITERAL_ORACLE_WITH_A_FLAT_CALL_IS_NOT_A_ROUND_TRIP_ROWS:
            with self.subTest(label):
                self.assertEqual(findings(row[0]), [])


class ReportTests(unittest.TestCase):
    def test_score_ranks_broader_tests_first(self):
        source = (
            "def test_small(self):\n"
            "    self.assertEqual(render(a), render(a))\n"
            "def test_large_all_fields_deterministic(self):\n"
            "    self.assertEqual(render(a), render(a))\n"
            "    self.assertEqual(render(b), render(b))\n"
            "    self.assertEqual(render(c), render(c))\n"
        )
        ranked = audit.rank(findings(source))
        self.assertEqual(ranked[0].test, "test_large_all_fields_deterministic")
        self.assertGreaterEqual(ranked[0].score, ranked[-1].score)

    def test_json_cli_emits_one_record_per_finding(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test_sample.py"
            path.write_text(
                PROLOGUE
                + "def test_x(self):\n"
                + "    self.assertEqual(render(record), render(record))\n",
                encoding="utf-8",
            )
            stream = StringIO()
            with redirect_stdout(stream):
                code = audit.main([str(path), "--json"])
        self.assertEqual(code, 0)
        records = json.loads(stream.getvalue())
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["classification"], "tautology")

    def test_analyze_paths_walks_a_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test_sample.py"
            path.write_text(
                PROLOGUE
                + "def test_x(self):\n"
                + "    expected = render(record)\n"
                + "    self.assertEqual(render(record), expected)\n",
                encoding="utf-8",
            )
            found = audit.analyze_paths([Path(directory)])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].shape, "variable-rebind")

    def test_unparseable_source_is_skipped(self):
        self.assertEqual(audit.analyze_source("def broken(:\n", "broken.py"), [])

    def test_bom_prefixed_source_is_parsed(self):
        source = (
            "\ufeff"
            + PROLOGUE
            + "def test_x(self):\n"
            + "    self.assertEqual(render(record), render(record))\n"
        )
        self.assertEqual(len(audit.analyze_source(source, "bom.py")), 1)


if __name__ == "__main__":
    unittest.main()
