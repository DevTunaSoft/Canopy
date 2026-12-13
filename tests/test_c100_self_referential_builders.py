"""Contract tests for the self-referential shapes of the unfalsifiable audit.

Every case is a synthetic fragment: the analyzer never imports or executes the
code it inspects, so the test doubles as the specification of each shape.

The class is subtler than a tautology.  The test's *setup* calls the code under
test to build its own expectation, so both sides move together: a fixture that
asks the parser what the parser should have said cannot fail for any parser
output.  These tests pin the three indirect shapes the audit must catch and the
two controls it must not:

* ``fixture-expectation`` / ``setup-fixture`` -- a fixture calls the module.
* ``copied-helper`` -- a helper's body is a verbatim copy of the module.
* ``instance-pair`` -- two module-built instances; same input is one value
  computed twice, different inputs are real coverage.
"""
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from tools.qa import unfalsifiable_helpers as audit

PROLOGUE = (
    "from canopy_features.launcher import (\n"
    "    NotificationPanelModel,\n"
    "    panel_identity,\n"
    "    render,\n"
    ")\n"
)

PRODUCTION = {
    "canopy_features.launcher": (
        "def panel_identity(row_id):\n"
        "    \"\"\"Stable identity for one host row.\"\"\"\n"
        "    return 'note:' + row_id\n"
        "\n\n"
        "def render(record):\n"
        "    return record\n"
    )
}


def findings(source: str, production=None) -> list[audit.Finding]:
    return audit.analyze_source(PROLOGUE + source, "synthetic.py", production)


def one(source: str, production=None) -> audit.Finding:
    found = findings(source, production)
    assert len(found) == 1, found
    return found[0]


def classified(found: list[audit.Finding], classification: str) -> list[audit.Finding]:
    return [item for item in found if item.classification == classification]


class FixtureBuildsExpectationTests(unittest.TestCase):
    def test_helper_that_calls_the_module_is_self_referential(self):
        item = one(
            "def expected_plan(record):\n"
            "    return render(record)\n"
            "def test_x(self):\n"
            "    self.assertEqual(render(record), expected_plan(record))\n"
        )
        self.assertEqual(
            (item.shape, item.classification),
            ("fixture-expectation", "self-referential"),
        )
        self.assertIn("expected_plan", item.reason)

    LIST_EXPECTATION_BUILT_BY_THE_MODULE_HELPER_ROWS = (
        (
            'test_list_expectation_built_by_the_module_helper',
            "def identity_of(row_id):\n    return panel_identity(row_id)\ndef test_rows(self):\n    view = render(record)\n    self.assertEqual([row.identity for row in view.rows],\n                     [identity_of('a'), identity_of('b')])\n",
            'self-referential',
            'fixture-expectation',
        ),
        (
            'test_comprehension_expectation_is_self_referential',
            "def identity_of(row_id):\n    return panel_identity(row_id)\ndef test_bounded(self):\n    view = render(record)\n    self.assertEqual([row.identity for row in view.rows],\n                     [identity_of('id-%03d' % index) for index in range(3)])\n",
            'self-referential',
            'fixture-expectation',
        ),
    )

    def test_list_expectation_built_by_the_module_helper_rows(self):
        for label, *row in self.LIST_EXPECTATION_BUILT_BY_THE_MODULE_HELPER_ROWS:
            with self.subTest(label):
                item = one(row[0])
                self.assertEqual(item.classification, row[1])
                self.assertEqual(item.shape, row[2])

    def test_fixture_attribute_built_in_setup(self):
        item = one(
            "class Tests(unittest.TestCase):\n"
            "    def setUp(self):\n"
            "        self.expected = render(record)\n"
            "    def test_x(self):\n"
            "        self.assertEqual(render(record), self.expected)\n"
        )
        self.assertEqual((item.shape, item.classification), ("setup-fixture", "self-referential"))
        self.assertIn("self.expected", item.repair)

    HELPER_USED_ONLY_TO_BUILD_THE_INPUT_IS_IGNORED_ROWS = (
        (
            'test_helper_used_only_to_build_the_input_is_ignored',
            "def input_rows():\n    return [make_row('a')]\ndef test_x(self):\n    self.assertEqual(render(input_rows()), 'literal')\n",
        ),
        # An oracle that asks a *different* module for its value is independent
        # of the code under test; only the module under test builds defects.
        (
            'test_genuine_fixture_calling_an_unrelated_module_is_ignored',
            'from fixtures.builders import make_document\ndef expected_document():\n    return make_document()\ndef test_x(self):\n    self.assertEqual(render(record), expected_document())\n',
        ),
    )

    def test_helper_used_only_to_build_the_input_is_ignored_rows(self):
        for label, *row in self.HELPER_USED_ONLY_TO_BUILD_THE_INPUT_IS_IGNORED_ROWS:
            with self.subTest(label):
                self.assertEqual(findings(row[0]), [])

    def test_repair_names_the_call_that_must_become_a_literal(self):
        item = one(
            "def identity_of(row_id):\n"
            "    return panel_identity(row_id)\n"
            "def test_x(self):\n"
            "    self.assertEqual(render(record).identity, identity_of('a'))\n"
        )
        self.assertIn("literal", item.repair)
        self.assertIn("identity_of('a')", item.repair)


class CopiedHelperTests(unittest.TestCase):
    def test_helper_body_copied_from_production_is_self_referential(self):
        item = one(
            "def identity_of(row_id):\n"
            "    return 'note:' + row_id\n"
            "def test_x(self):\n"
            "    self.assertEqual(render(record).identity, identity_of('a'))\n",
            PRODUCTION,
        )
        self.assertEqual((item.shape, item.classification), ("copied-helper", "self-referential"))
        self.assertIn("canopy_features.launcher.panel_identity", item.reason)

    def test_copied_helper_repair_names_the_duplicated_function(self):
        item = one(
            "def identity_of(row_id):\n"
            "    return 'note:' + row_id\n"
            "def test_x(self):\n"
            "    self.assertEqual(render(record).identity, identity_of('a'))\n",
            PRODUCTION,
        )
        self.assertIn("literal", item.repair)
        self.assertIn("panel_identity", item.repair)

    HELPER_WITH_A_DIFFERENT_BODY_IS_NOT_FLAGGED_ROWS = (
        (
            'test_helper_with_a_different_body_is_not_flagged',
            "def identity_of(row_id):\n    return 'note:' + row_id.upper()\ndef test_x(self):\n    self.assertEqual(render(record).identity, identity_of('a'))\n",
        ),
        (
            'test_copied_helper_used_to_build_the_input_is_not_an_oracle',
            "def identity_of(row_id):\n    return 'note:' + row_id\ndef test_x(self):\n    self.assertEqual(render(identity_of('a')), 'literal')\n",
        ),
    )

    def test_helper_with_a_different_body_is_not_flagged_rows(self):
        for label, *row in self.HELPER_WITH_A_DIFFERENT_BODY_IS_NOT_FLAGGED_ROWS:
            with self.subTest(label):
                self.assertEqual(findings(row[0], PRODUCTION), [])

    def test_without_production_source_the_shape_stays_conservative(self):
        # Body comparison needs the production text; absent it the scanner
        # must not guess that a helper is a copy.
        self.assertEqual(findings(
            "def identity_of(row_id):\n"
            "    return 'note:' + row_id\n"
            "def test_x(self):\n"
            "    self.assertEqual(render(record).identity, identity_of('a'))\n"
        ), [])


class TwoInstanceTests(unittest.TestCase):
    SAME_INPUT_TWO_INSTANCES_IS_SELF_REFERENTIAL_ROWS = (
        (
            'test_same_input_two_instances_is_self_referential',
            'def test_identity_is_stable(self):\n    first = NotificationPanelModel(store_a).render(record)\n    second = NotificationPanelModel(store_a).render(record)\n    self.assertEqual(first.rows[0].identity, second.rows[0].identity)\n',
            'instance-pair',
            'self-referential',
            'same input',
        ),
        (
            'test_different_inputs_are_legitimate',
            'def test_two_documents(self):\n    first = render(record_a)\n    second = render(record_b)\n    self.assertEqual(first.rows, second.rows)\n',
            'instance-pair',
            'legitimate',
            'different inputs',
        ),
    )

    def test_same_input_two_instances_is_self_referential_rows(self):
        for label, *row in self.SAME_INPUT_TWO_INSTANCES_IS_SELF_REFERENTIAL_ROWS:
            with self.subTest(label):
                item = one(row[0])
                self.assertEqual((item.shape, item.classification), (row[1], row[2]))
                self.assertIn(row[3], item.reason)

    SAME_INPUT_IN_REVERSE_OPERAND_ORDER_IS_SELF_REFERENTIAL_ROWS = (
        (
            'test_same_input_in_reverse_operand_order_is_self_referential',
            'def test_identity_is_stable(self):\n    first = NotificationPanelModel(store_a).render(record)\n    second = NotificationPanelModel(store_a).render(record)\n    self.assertEqual(second.rows[0].identity, first.rows[0].identity)\n',
            'self-referential',
            'instance-pair',
        ),
        # A comparison-only assertion between the two constructions is not a
        # mutation; the same-input pair is still unfalsifiable.
        (
            'test_assertion_between_the_two_builds_does_not_hide_the_pair',
            'def test_x(self):\n    first = render(record)\n    self.assertIsInstance(first, bytes)\n    second = render(record)\n    self.assertEqual(first, second)\n',
            'self-referential',
            'instance-pair',
        ),
    )

    def test_same_input_in_reverse_operand_order_is_self_referential_rows(self):
        for label, *row in self.SAME_INPUT_IN_REVERSE_OPERAND_ORDER_IS_SELF_REFERENTIAL_ROWS:
            with self.subTest(label):
                item = one(row[0])
                self.assertEqual(item.classification, row[1])
                self.assertEqual(item.shape, row[2])

    def test_different_inputs_control_is_not_a_self_referential_finding(self):
        found = findings(
            "def test_two_documents(self):\n"
            "    first = render(record_a)\n"
            "    second = render(record_b)\n"
            "    self.assertEqual(first.rows, second.rows)\n"
        )
        self.assertEqual(classified(found, "self-referential"), [])
        self.assertEqual(len(classified(found, "legitimate")), 1)

    TWO_TEST_LOCAL_BUILDERS_ARE_NOT_MODULE_INSTANCES_ROWS = (
        (
            'test_two_test_local_builders_are_not_module_instances',
            "def build_a():\n    return make_view('a')\ndef build_b():\n    return make_view('b')\ndef test_x(self):\n    first = build_a()\n    second = build_b()\n    self.assertEqual(first.rows, second.rows)\n",
        ),
        (
            'test_before_after_reads_are_excluded',
            'def test_read_only(self):\n    before = render(record)\n    after = render(record)\n    self.assertEqual(after.rows, before.rows)\n',
        ),
        (
            'test_mutation_between_the_two_reads_is_excluded',
            'def test_x(self):\n    first = render(record)\n    store.write()\n    second = render(record)\n    self.assertEqual(first.rows, second.rows)\n',
        ),
        # Reading one local twice is the direct same-expression shape (and with
        # no call in the operands it is out of scope); it must never be
        # reported as a two-instance comparison.
        (
            'test_same_instance_on_both_sides_is_not_an_instance_pair',
            'def test_x(self):\n    first = render(record)\n    self.assertEqual(first.rows, first.rows)\n',
        ),
    )

    def test_two_test_local_builders_are_not_module_instances_rows(self):
        for label, *row in self.TWO_TEST_LOCAL_BUILDERS_ARE_NOT_MODULE_INSTANCES_ROWS:
            with self.subTest(label):
                self.assertEqual(findings(row[0]), [])


class RepairAndReportTests(unittest.TestCase):
    def test_every_self_referential_finding_says_what_must_be_a_literal(self):
        found = findings(
            "def expected_plan(record):\n"
            "    return render(record)\n"
            "def identity_of(row_id):\n"
            "    return 'note:' + row_id\n"
            "class Tests(unittest.TestCase):\n"
            "    def test_fixture(self):\n"
            "        self.assertEqual(render(record), expected_plan(record))\n"
            "    def test_copied(self):\n"
            "        self.assertEqual(render(record).identity, identity_of('a'))\n"
            "    def test_pair(self):\n"
            "        first = render(record)\n"
            "        second = render(record)\n"
            "        self.assertEqual(first.rows, second.rows)\n",
            PRODUCTION,
        )
        self_requested = classified(found, "self-referential")
        self.assertEqual(len(self_requested), 3)
        for item in self_requested:
            self.assertIn("literal", item.repair, item)
            self.assertTrue(item.repair.startswith("`"), item.repair)

    def test_json_record_carries_shape_and_repair(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test_sample.py"
            path.write_text(
                PROLOGUE
                + "def expected_plan(record):\n"
                + "    return render(record)\n"
                + "def test_x(self):\n"
                + "    self.assertEqual(render(record), expected_plan(record))\n",
                encoding="utf-8",
            )
            stream = StringIO()
            with redirect_stdout(stream):
                code = audit.main([str(path), "--json"])
        self.assertEqual(code, 0)
        records = json.loads(stream.getvalue())
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["shape"], "fixture-expectation")
        self.assertIn("literal", records[0]["repair"])

    def test_text_report_prints_the_repair_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test_sample.py"
            path.write_text(
                PROLOGUE
                + "def expected_plan(record):\n"
                + "    return render(record)\n"
                + "def test_x(self):\n"
                + "    self.assertEqual(render(record), expected_plan(record))\n",
                encoding="utf-8",
            )
            stream = StringIO()
            with redirect_stdout(stream):
                audit.main([str(path)])
        self.assertIn("repair:", stream.getvalue())
        self.assertIn("literal", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
