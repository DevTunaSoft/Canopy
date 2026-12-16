"""C-100: source contract for the keyboard path through quick controls.

The panel opens by mouse and by Ctrl+Alt+Q, but what happened next was
unverified: whether Tab reached the rows, whether Escape closed the panel and
where focus landed after it closed. These tests pin the QML structure that
makes those three answers true by construction, in the same shape the other
Classic overlays already use (``tests/test_classic_overlay_focus.py``).

What is pinned here:

* every row and its disclosure are tab stops, in reading order, each with a
  focus ring bound to ``activeFocus``;
* Escape is handled by the panel's own focus scope and closes it;
* close hands focus back to the element that opened the panel — the dock tile
  or the affordance — never to the window root and never nowhere;
* opening moves focus only through the first tab stop of an already-open
  panel, so an unopened panel neither holds nor grabs focus;
* Tab wraps inside the panel but is not a trap, because Escape still closes.

This is a STATIC / SYNTHETIC source gate. It reads the checked-in QML and
never compiles Qt, opens a window, drives a keyboard or claims a Mint or
AT-SPI result.

The original 25 test methods are now five subTest tables. Every row keeps
its original method name as its label and every assertion as a lambda, so
unittest reports the same 25 behaviours without spending 25 method slots.

Run: python -m unittest tests.test_c100_quick_controls_keyboard -v
"""
from __future__ import annotations

import re
import unittest

from tests.qml_source_support import (
    CLASSIC, code_only, element_block, function_block, normalized)

OVERLAY = CLASSIC / "QuickControlsOverlay.qml"

ROW = "canopyQuickControlRow"
DISCLOSURE = "canopyQuickDisclosure"
ROW_RING = "canopyQuickControlRowFocusRing"
DISCLOSURE_RING = "canopyQuickDisclosureFocusRing"


def each(case, rows):
    """Run each (label, checks) row in its own subTest, assertions intact."""
    for label, checks in rows:
        with case.subTest(label):
            for check in checks:
                check(case)


def check_tab_handlers(case):
    # Five tab stops own the cycle: the panel scope, each row, its disclosure
    # and its two buttons. Every copy must cycle the panel and swallow the
    # event, or Tab would leak to the shell (measured on Shift+Tab: 16 shell
    # stops before the row and disclosure carried handlers).
    for name, call in ((r"Keys\.onTabPressed", "focusCycleNext()"),
                       (r"Keys\.onBacktabPressed", "focusCyclePrevious()")):
        handlers = re.findall(
            name + r":\s*function\s*\(event\)\s*\{([^}]*)\}", case.code)
        case.assertEqual(len(handlers), 5, name)
        for body in handlers:
            case.assertIn(call, body)
            case.assertIn("event.accepted = true", body)


class QuickControlsKeyboardSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = normalized(OVERLAY.read_text(encoding="utf-8"))
        cls.code = code_only(cls.text)
        cls.row = element_block(cls.text, ROW)
        cls.disclosure = element_block(cls.text, DISCLOSURE)
        cls.row_ring = element_block(cls.text, ROW_RING)
        cls.disclosure_ring = element_block(cls.text, DISCLOSURE_RING)

    def body(self, name: str) -> str:
        return function_block(self.code, name)


class TabOrderTests(QuickControlsKeyboardSources):
    def test_tab_order(self):
        each(self, (
            ("every_row_is_a_tab_stop", (
                lambda c: c.assertIn("activeFocusOnTab: true", c.row),)),
            ("every_disclosure_is_a_tab_stop", (
                lambda c: c.assertIn("activeFocusOnTab: true", c.disclosure),)),
            ("row_precedes_its_disclosure_and_controls_in_source_order", (
                lambda c: c.assertTrue(c.row, "no row delegate declares " + ROW),
                lambda c: c.assertIn("activeFocusOnTab: true", c.row),
                lambda c: c.assertLess(
                    c.row.index("activeFocusOnTab: true"),
                    c.row.index('objectName: "%s"' % DISCLOSURE)),
                lambda c: c.assertLess(
                    c.row.index('objectName: "%s"' % DISCLOSURE),
                    c.row.index('objectName: "canopyQuickSettingsButton"')),
                lambda c: c.assertLess(
                    c.row.index('objectName: "canopyQuickSettingsButton"'),
                    c.row.index('objectName: "canopyQuickControlButton"')),)),
            ("focus_collection_keeps_the_same_order_and_filters", (
                lambda c: c.assertIn("item.activeFocusOnTab === true",
                                     c.body("collectFocusTargets")),
                lambda c: c.assertIn("item.visible === true",
                                     c.body("collectFocusTargets")),
                lambda c: c.assertIn("item.enabled === true",
                                     c.body("collectFocusTargets")),
                lambda c: c.assertNotIn("objectName",
                                        c.body("collectFocusTargets")),)),
            ("tab_and_backtab_cycle_through_the_panel", (
                lambda c: check_tab_handlers(c),)),
            ("the_cycle_wraps_in_both_directions", (
                lambda c: c.assertIn("% targets.length", c.body("focusCycle")),
                lambda c: c.assertIn("step > 0 ? -1 : 0", c.body("focusCycle")),
                lambda c: c.assertIn("return focusCycle(1)",
                                     c.body("focusCycleNext")),
                lambda c: c.assertIn("return focusCycle(-1)",
                                     c.body("focusCyclePrevious")),)),
        ))


class FocusRingTests(QuickControlsKeyboardSources):
    def test_focus_rings(self):
        each(self, (
            ("the_row_ring_is_bound_to_active_focus", (
                lambda c: c.assertIn("visible: qcRow.activeFocus", c.row_ring),
                lambda c: c.assertIn("border.width: 2", c.row_ring),
                lambda c: c.assertIn('color: "transparent"', c.row_ring),)),
            ("the_disclosure_ring_is_bound_to_active_focus", (
                lambda c: c.assertIn("visible: disclosure.activeFocus",
                                     c.disclosure_ring),
                lambda c: c.assertIn("border.width: 1", c.disclosure_ring),)),
            ("rings_reuse_the_shared_theme_token", (
                lambda c: c.assertIn("Theme { id: focusTheme }", c.code),
                lambda c: [c.assertIn("border.color: focusTheme.accent", ring)
                           for ring in (c.row_ring, c.disclosure_ring)],)),
            ("rings_add_no_new_colour_literal", (
                lambda c: [c.assertEqual(
                    re.findall(r"#[0-9a-fA-F]{3,8}\b", ring), [])
                    for ring in (c.row_ring, c.disclosure_ring)],)),
            ("rows_and_disclosures_do_not_steal_focus", (
                lambda c: [c.assertNotIn("forceActiveFocus", block)
                           for block in (c.row, c.disclosure)],
                lambda c: [c.assertNotIn("focus: true", block)
                           for block in (c.row, c.disclosure)],)),
        ))


class EscapeTests(QuickControlsKeyboardSources):
    def test_escape(self):
        each(self, (
            ("escape_is_bound_to_the_panel_scope_exactly_once", (
                lambda c: c.assertEqual(
                    c.code.count("Keys.onEscapePressed: quickControls.closeControls()"),
                    1),)),
            ("no_row_swallows_escape", (
                lambda c: [c.assertNotIn("Keys.onEscapePressed", block)
                           for block in (c.row, c.disclosure)],)),
            ("escape_closes_the_panel", (
                lambda c: c.assertIn("closeTopmostOverlay()",
                                     c.body("closeControls")),
                lambda c: c.assertIn("opened = false", c.body("dismissControls")),
                lambda c: c.assertIn('overlayStackEvent("close", overlayId, reason)',
                                     c.body("dismissControls")),)),
        ))


class HandbackTests(QuickControlsKeyboardSources):
    def test_handback(self):
        each(self, (
            ("close_hands_focus_to_the_opener", (
                lambda c: c.assertIn("var opener = previousFocusItem",
                                     c.body("releaseOverlayFocus")),
                lambda c: c.assertIn("validHandbackTarget(opener)",
                                     c.body("releaseOverlayFocus")),
                lambda c: c.assertIn("opener.forceActiveFocus()",
                                     c.body("releaseOverlayFocus")),)),
            ("the_handback_targets_are_named", (
                lambda c: c.assertIn('dockContains(opener) ? "dock" : "opener"',
                                     c.body("releaseOverlayFocus")),
                lambda c: c.assertIn('overlayStackEvent("focus", overlayId, "dock")',
                                     c.body("releaseOverlayFocus")),)),
            ("handback_rejects_the_window_root", (
                lambda c: c.assertNotIn("contentItem.forceActiveFocus", c.code),
                lambda c: c.assertIn("item === Window.window.contentItem",
                                     c.body("validHandbackTarget")),)),
            ("handback_rejects_the_panel_that_is_closing", (
                lambda c: c.assertIn("item === quickControls",
                                     c.body("validHandbackTarget")),
                lambda c: c.assertIn("node === quickControls",
                                     c.body("validHandbackTarget")),
                lambda c: c.assertIn("item.enabled !== true",
                                     c.body("validHandbackTarget")),
                lambda c: c.assertIn("item.visible !== true",
                                     c.body("validHandbackTarget")),)),
            ("handback_reports_none_without_moving_focus", (
                lambda c: c.assertNotIn(
                    "forceActiveFocus",
                    c.body("releaseOverlayFocus")[
                        c.body("releaseOverlayFocus").rindex(
                            'overlayStackEvent("focus", overlayId, "none")'):]),)),
            ("handback_has_a_last_resort_shell_stop", (
                lambda c: c.assertIn("shellFocusFallback()",
                                     c.body("releaseOverlayFocus")),
                lambda c: c.assertIn("collectFocusTargets(host, [])",
                                     c.body("shellFocusFallback")),
                lambda c: c.assertIn("validHandbackTarget(targets[i])",
                                     c.body("shellFocusFallback")),)),
        ))


class NoFocusGrabTests(QuickControlsKeyboardSources):
    def test_no_focus_grab(self):
        each(self, (
            ("opening_does_not_force_focus_directly", (
                lambda c: c.assertNotIn("forceActiveFocus", c.body("openControls")),
                lambda c: c.assertNotIn("forceActiveFocus",
                                        c.body("claimOverlayFocus")),)),
            ("opening_focuses_the_first_tab_stop_after_the_panel_is_open", (
                lambda c: c.assertLess(
                    c.body("claimOverlayFocus").index("opened = true"),
                    c.body("claimOverlayFocus").index("focusFirst()")),
                lambda c: c.assertIn("if (!quickControls.opened)",
                                     c.body("focusFirst")),
                lambda c: c.assertIn("targets[0].forceActiveFocus()",
                                     c.body("focusFirst")),)),
            ("the_cycle_is_guarded_by_the_open_state", (
                lambda c: c.assertIn("if (!quickControls.opened)",
                                     c.body("focusCycle")),)),
            ("a_hidden_panel_cannot_hold_focus", (
                lambda c: c.assertIn("visible: opened", c.code),
                lambda c: c.assertIn("focus: opened", c.code),
                lambda c: c.assertNotRegex(
                    c.code, r"Component\.onCompleted[^\n]*forceActiveFocus"),)),
            ("the_panel_is_dismissable_without_a_pointer", (
                lambda c: c.assertIn("Keys.onEscapePressed", c.code),
                lambda c: c.assertEqual(c.code.count("Keys.onEscapePressed"), 1),)),
        ))


if __name__ == "__main__":
    unittest.main()
