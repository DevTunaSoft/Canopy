"""Fail-closed regression tests for hostile-but-bounded wrong-type inputs.

Every public entry point of ``resize_reflow_evidence`` must translate a
wrong-type caller value into the module's domain ``ValueError``. A raw
built-in exception (TypeError/KeyError/AttributeError) is a contract breach,
and no wrong-type input may yield a false reflow-safe PASS.
"""
import unittest

from canopy_features.accessibility import resize_reflow_evidence as evidence


class HostileWrongTypeTests(unittest.TestCase):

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

    def test_size_wrong_arity_is_rejected_with_domain_error(self):
        with self.assertRaisesRegex(ValueError, "size must be a .width, height. pair"):
            evidence.check_layout_contract(size=(760, 500, 1))

    def test_size_mapping_is_rejected_with_domain_error(self):
        with self.assertRaisesRegex(ValueError, "size must be a .width, height. pair"):
            evidence.check_layout_contract(size={"width": 760, "height": 500})

    def test_size_string_components_are_rejected_with_domain_error(self):
        with self.assertRaisesRegex(ValueError, "size components must be numbers"):
            evidence.check_layout_contract(size=("760", "500"))

    # --- check_layout_contract: sources ---------------------------------
    def test_sources_list_is_rejected_with_domain_error(self):
        with self.assertRaisesRegex(ValueError, "sources must be a mapping"):
            evidence.check_layout_contract(sources=["main", "theme", "preview"])

    def test_sources_missing_key_is_rejected_with_domain_error(self):
        with self.assertRaisesRegex(ValueError, "sources missing"):
            evidence.check_layout_contract(sources={"main": "x"})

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
    def test_load_sources_rejects_non_path_source_dir(self):
        with self.assertRaisesRegex(ValueError, "source_dir must be"):
            evidence.load_sources(source_dir=42)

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

    def test_evaluate_rejects_non_mapping_variables(self):
        with self.assertRaisesRegex(ValueError, "variables must be a mapping"):
            evidence.evaluate("root.width", None)

    # --- screenshot_evidence: path and size -----------------------------

    def test_screenshot_rejects_non_path_argument(self):
        with self.assertRaisesRegex(ValueError, "screenshot path must be"):
            evidence.screenshot_evidence(None, (760, 500))

    def test_screenshot_rejects_malformed_size(self):
        with self.assertRaisesRegex(ValueError, "screenshot size must be"):
            evidence.screenshot_evidence("x", 760)


if __name__ == "__main__":
    unittest.main()
