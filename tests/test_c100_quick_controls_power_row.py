"""C-100: source contract for the total quick-controls power row.

The C++ host model (PR #938) now exposes a total power mapping: `power_state`
carries the model's eight-state vocabulary and `power_row` carries the
already-formatted primary sentence. The overlay must render that row as the
primary text, choose its glyph from `power_state`, honour the model's
`observed` flag (so an unobserved state can never become `0%`) and keep the
old token/label sentence only as a fallback.

This is a STATIC / SYNTHETIC source gate. It reads the checked-in QML and
never compiles Qt, launches a shell or reads a battery. The model itself is
covered by tests/test_c100_power_status_matrix.py and is not retested here.

Run: python -m unittest tests.test_c100_quick_controls_power_row -v
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.qml_source_support import ROOT, code_only, function_block, normalized

OVERLAY = ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml"

# The model's total vocabulary: charging, discharging, full, not-charging,
# unknown, unrecognised, absent and the defensive unreadable spelling.
POWER_STATES = (
    "charging",
    "discharging",
    "full",
    "not-charging",
    "unknown",
    "unrecognised",
    "absent",
    "unreadable",
)


class QuickControlsPowerRowContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qml = normalized(OVERLAY.read_text(encoding="utf-8"))
        cls.icons = function_block(cls.qml, "powerIconFor")
        cls.bounded = function_block(cls.qml, "boundedPowerText")
        cls.row = function_block(cls.qml, "powerSentence")
        cls.sentence = function_block(cls.qml, "sentenceFor")
        cls.observed = function_block(cls.qml, "observedSentence")

    def test_every_model_state_has_an_explicit_icon_choice(self):
        for state in POWER_STATES:
            with self.subTest(state=state):
                self.assertRegex(
                    self.icons,
                    r'case "%s":\s*return "[^"]+"' % re.escape(state))

    def test_icon_choices_are_distinct_per_state(self):
        glyphs = re.findall(r'case "[^"]+":\s*return "([^"]+)"', self.icons)
        self.assertEqual(len(glyphs), len(POWER_STATES))
        self.assertEqual(len(set(glyphs)), len(POWER_STATES),
                         "two battery states share one glyph")

    def test_unknown_state_falls_back_to_a_bounded_glyph(self):
        self.assertIn("default: return", self.icons)
        self.assertIn('default: return "?"', self.icons)

    def test_power_row_is_the_primary_text(self):
        self.assertIn("boundedPowerText(view.power_row)", self.row)
        self.assertIn('powerIconFor(state) + " " + row', self.row)

    def test_icon_is_chosen_from_power_state(self):
        self.assertIn("view.power_state", self.row)
        self.assertIn("powerIconFor(state)", self.row)

    def test_observed_flag_gates_every_non_absent_state(self):
        self.assertIn("if (view.observed !== true)", self.row)
        self.assertLess(
            self.row.index("if (view.observed !== true)"),
            self.row.index('powerIconFor(state) + " " + row'),
            "the row is returned before the observed gate")

    # One row per former sibling method: the label is that method's name and
    # each need is that method's own (document, needle) pair, so a row that read
    # two documents still says which one carried which needle. Every need keeps
    # its own subTest.
    ROW_SOURCE_ROWS = (
        ('test_absent_shows_the_no_battery_line', (
            ("row", 'if (state === "absent")'),
            ("row", '"No battery present"'),
            ("row", 'powerIconFor("absent")'))),
        ('test_empty_power_row_falls_back_to_the_previous_sentence', (
            ("row", 'if (row === "")'),
            ("row", 'return ""'),
            ("observed", "return label"))),
        ('test_sentence_for_prefers_the_total_power_row', (
            ("sentence", 'if (domain === "power")'),
            ("sentence", "powerSentence(view)"),
            ("sentence", "return power"))),
        ('test_power_row_text_is_bounded_and_printable', (
            ("bounded", "value.length <= 96"),
            ("bounded", "[\\x20-\\x7e"),
            ("bounded", "\u00b7"))),
        ('test_legacy_battery_branch_is_retained_as_fallback', (
            ("observed", 'kind === "battery"'),
            ("observed", "Battery present \u00b7 "))),
    )

    def test_row_source_contracts(self):
        for label, needs in self.ROW_SOURCE_ROWS:
            for attribute, needle in needs:
                with self.subTest(label, needle=needle):
                    self.assertIn(needle, getattr(self, attribute))

    def test_absent_never_renders_a_percentage(self):
        absent = self.row[self.row.index('if (state === "absent")'):
                          self.row.index("if (view.observed !== true)")]
        self.assertNotRegex(code_only(absent), r"\d+\s*%")

    def test_power_binding_builds_no_hardcoded_percentage(self):
        code = code_only(self.icons + "\n" + self.bounded + "\n" + self.row)
        self.assertNotRegex(code, r"\d+\s*%")
        self.assertNotIn('"%"', code)
        self.assertNotIn('+ "%"', code)

    def test_unrecognised_state_carries_the_model_raw_string(self):
        self.assertIn('state === "unrecognised"', self.row)
        self.assertIn("view.power_raw_status", self.row)
        self.assertIn('Unknown battery status \\"', self.row)
        self.assertNotRegex(code_only(self.row), r"unrecognised.*Unknown — no host status")






if __name__ == "__main__":
    unittest.main()
