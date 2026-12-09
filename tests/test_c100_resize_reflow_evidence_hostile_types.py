"""Fail-closed regression tests for hostile-but-bounded wrong-type inputs.

Every public entry point of ``resize_reflow_evidence`` must translate a
wrong-type caller value into the module's domain ``ValueError``. A raw
built-in exception (TypeError/KeyError/AttributeError) is a contract breach,
and no wrong-type input may yield a false reflow-safe PASS.
"""
import unittest

from canopy_features.accessibility import resize_reflow_evidence as evidence


class HostileWrongTypeTests(unittest.TestCase):
    # One row per former sibling method; the label is that method's name.
    WRONG_TYPE_ROWS = (
        # label, expected message, call that must raise ValueError
        (
            'test_size_wrong_arity_is_rejected_with_domain_error',
            "size must be a .width, height. pair",
            lambda: evidence.check_layout_contract(size=(760, 500, 1)),
        ),
        (
            'test_size_mapping_is_rejected_with_domain_error',
            "size must be a .width, height. pair",
            lambda: evidence.check_layout_contract(
                size={"width": 760, "height": 500}),
        ),
        (
            'test_size_string_components_are_rejected_with_domain_error',
            "size components must be numbers",
            lambda: evidence.check_layout_contract(size=("760", "500")),
        ),
        (
            'test_sources_list_is_rejected_with_domain_error',
            "sources must be a mapping",
            lambda: evidence.check_layout_contract(
                sources=["main", "theme", "preview"]),
        ),
        (
            'test_sources_missing_key_is_rejected_with_domain_error',
            "sources missing",
            lambda: evidence.check_layout_contract(sources={"main": "x"}),
        ),
        (
            'test_load_sources_rejects_non_path_source_dir',
            "source_dir must be",
            lambda: evidence.load_sources(source_dir=42),
        ),
        (
            'test_evaluate_rejects_non_mapping_variables',
            "variables must be a mapping",
            lambda: evidence.evaluate("root.width", None),
        ),
        (
            'test_screenshot_rejects_non_path_argument',
            "screenshot path must be",
            lambda: evidence.screenshot_evidence(None, (760, 500)),
        ),
        (
            'test_screenshot_rejects_malformed_size',
            "screenshot size must be",
            lambda: evidence.screenshot_evidence("x", 760),
        ),
    )

    def test_wrong_type_rows(self):
        for label, message, call in self.WRONG_TYPE_ROWS:
            with self.subTest(label):
                with self.assertRaisesRegex(ValueError, message):
                    call()

    # --- check_layout_contract: size -------------------------------------
    # One row per former sibling method; the label is that method's name.
    SIZE_REJECTION_ROWS_CASES = (
        # label, expected, v1
        ('test_size_string_is_rejected_with_domain_error', 'size must be a .width, height. pair', '760x500'),
        ('test_size_bool_is_rejected_with_domain_error', 'size must be a .width, height. pair', True),
    )

    def test_size_rejection_rows(self):
        for label, expected, v1 in self.SIZE_REJECTION_ROWS_CASES:
            with self.subTest(label):
                with self.assertRaisesRegex(ValueError, expected):
                    evidence.check_layout_contract(size=v1)

    # --- check_layout_contract: sources ---------------------------------

    # One row per former sibling method; the label is that method's name.
    SOURCE_VALUE_REJECTION_ROWS_CASES = (
        # label, value, v1, expected
        ('test_sources_none_value_is_rejected_with_domain_error', None, 'main', 'QML source text'),
        ('test_sources_bytes_value_is_rejected_with_domain_error', b'clip: true', 'preview', 'QML source text'),
    )

    def test_source_value_rejection_rows(self):
        for label, value, v1, expected in self.SOURCE_VALUE_REJECTION_ROWS_CASES:
            with self.subTest(label):
                sources = dict(evidence.load_sources())
                sources[v1] = value
                with self.assertRaisesRegex(ValueError, expected):
                    evidence.check_layout_contract(sources=sources)

    def test_wrong_type_inputs_never_return_a_safe_verdict(self):
        hostile = (
            dict(size="760x500"),
            dict(size=True),
            dict(sources=[]),
            dict(sources={"main": None}),
        )
        for kwargs in hostile:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    report = evidence.check_layout_contract(**kwargs)
                    self.assertNotEqual(report["status"], "PASS")

    # --- load_sources: source_dir ---------------------------------------

    # --- evaluate: expression and variables -----------------------------

    # One row per former sibling method; the label is that method's name.
    EVALUATE_REJECTS_NON_STRING_ROWS_CASES = (
        # label, expected, v1
        ('test_evaluate_rejects_non_string_expression', 'expression must be a string', 123),
        ('test_evaluate_missing_attribute_is_domain_error_not_keyerror', 'unknown QML reference: root.width', 'root.width'),
    )

    def test_evaluate_rejects_non_string_rows(self):
        for label, expected, v1 in self.EVALUATE_REJECTS_NON_STRING_ROWS_CASES:
            with self.subTest(label):
                with self.assertRaisesRegex(ValueError, expected):
                    evidence.evaluate(v1, {})

    # --- screenshot_evidence: path and size -----------------------------


if __name__ == "__main__":
    unittest.main()
