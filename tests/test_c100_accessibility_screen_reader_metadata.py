"""Offline unit tests for accessible role, label and name metadata validation.

These tests exercise metadata records only. They do not compile Qt, run a
screen reader or prove Linux Mint desktop acceptance.
"""
import unittest

from canopy_features.accessibility.screen_reader_metadata import (
    EMPTY_NAME,
    INVALID_DESCRIPTION,
    INVALID_ELEMENT,
    INVALID_NAME,
    INVALID_ROLE,
    MISSING_LABEL,
    validate_metadata,
)


class ScreenReaderMetadataTests(unittest.TestCase):
    def codes(self, elements):
        return [issue.code for issue in validate_metadata(elements)]
    # One row per former method: the elements handed to the validator, the
    # codes it must report, and the element the first issue must name (None
    # when the method asserted only the codes).  The label is the method name.
    METADATA_ROWS = (
        ("test_named_button_is_valid",
         [{"objectName": "filesButton", "role": "button",
           "name": "Toggle Files preview"}], [], None),
        ("test_missing_label_on_button_is_reported",
         [{"objectName": "filesButton", "role": "button"}], [MISSING_LABEL],
         "filesButton"),
        ("test_none_name_on_button_is_reported_as_missing_label",
         [{"role": "button", "name": None}], [MISSING_LABEL], None),
        ("test_empty_button_name_is_reported",
         [{"objectName": "filesButton", "role": "button", "name": ""}],
         [EMPTY_NAME], "filesButton"),
        ("test_whitespace_only_button_name_is_reported",
         [{"role": "button", "name": "   \t"}], [EMPTY_NAME], None),
        ("test_empty_menu_item_name_is_reported",
         [{"role": "menuItem", "label": " "}], [EMPTY_NAME], None),
        ("test_label_field_is_accepted_as_accessible_name",
         [{"role": "button", "label": "Canopy penguin launcher"}], [], None),
        ("test_missing_and_empty_role_are_reported",
         [{"name": "Go"}], [INVALID_ROLE], None),
        ("test_missing_and_empty_role_are_reported",
         [{"role": "", "name": "Go"}], [INVALID_ROLE], None),
        # Informative non-interactive roles (image/staticText/alert) do require
        # a name now; these structural roles still do not. See PE-082.
        ("test_plain_decorative_roles_do_not_require_a_name",
         [{"role": "menuSeparator"},
          {"role": "label", "name": "Files"},
          {"role": "container"}], [], None),
        ("test_unknown_role_is_reported",
         [{"role": "flyingCarpet", "name": "Go"}], [INVALID_ROLE], None),
        ("test_non_string_name_and_description_are_reported",
         [{"role": "button", "name": 42, "description": ["bad"]}],
         [INVALID_NAME, INVALID_DESCRIPTION], None),
        ("test_non_mapping_element_is_reported_without_crashing",
         ["not a record", None], [INVALID_ELEMENT, INVALID_ELEMENT], None),
        ("test_classic_style_metadata_matches_source_conventions",
         [{"objectName": "canopyLauncher", "role": "button",
           "name": "Canopy penguin launcher"},
          {"objectName": "canopyDockTile", "role": "button",
           "name": "Files preview",
           "description": "Original demonstration artwork, not a working app launcher"},
          {"objectName": "canopyMenuFileOpen", "role": "menuItem",
           "name": "Open Files window"},
          {"objectName": "canopyMenuFileSeparator", "role": "menuSeparator"}], [], None),
    )

    def test_each_metadata_row_reports_its_own_codes(self):
        for label, elements, expected, first_element in self.METADATA_ROWS:
            with self.subTest(label):
                issues = validate_metadata(elements)
                self.assertEqual([issue.code for issue in issues], expected)
                if first_element is not None:
                    self.assertEqual(issues[0].element, first_element)

    def test_index_identifier_used_when_object_name_absent(self):
        issues = validate_metadata([{"role": "button"}])
        self.assertEqual(issues[0].element, "elements[0]")

    def test_only_defective_elements_are_reported(self):
        elements = [
            {"objectName": "good", "role": "button", "name": "Open Files"},
            {"objectName": "bad", "role": "button", "name": ""},
            {"objectName": "separator", "role": "menuSeparator"},
        ]
        issues = validate_metadata(elements)
        self.assertEqual([(issue.element, issue.code) for issue in issues],
                         [("bad", EMPTY_NAME)])

    def test_classic_style_metadata_matches_source_conventions(self):
        # Shapes mirror Accessible.name / objectName in the Classic Qt source.
        elements = [
            {"objectName": "canopyLauncher", "role": "button",
             "name": "Canopy penguin launcher"},
            {"objectName": "canopyDockTile", "role": "button",
             "name": "Files",
             "description": "opens the Files preview"},
            {"objectName": "canopyMenuFileOpen", "role": "menuItem",
             "name": "Open Files window"},
            {"objectName": "canopyMenuFileSeparator", "role": "menuSeparator"},
        ]
        self.assertEqual(self.codes(elements), [])

    def test_validation_is_pure_and_deterministic(self):
        elements = [{"role": "button", "name": ""}]
        # Oracle: the literal issue the validator must report, and the input
        # unchanged.  Repeating validate_metadata() only proves one call
        # equals another, not that either names the right defect.
        self.assertEqual(
            [(issue.element, issue.code) for issue in validate_metadata(elements)],
            [("elements[0]", EMPTY_NAME)])
        self.assertEqual(elements, [{"role": "button", "name": ""}])


if __name__ == "__main__":
    unittest.main()
