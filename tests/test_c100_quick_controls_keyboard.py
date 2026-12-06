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

Run: python -m unittest tests.test_c100_quick_controls_keyboard -v
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml"

ROW = "canopyQuickControlRow"
DISCLOSURE = "canopyQuickDisclosure"
ROW_RING = "canopyQuickControlRowFocusRing"
DISCLOSURE_RING = "canopyQuickDisclosureFocusRing"


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Drop // comments so a comment cannot satisfy a code assertion."""
    return "\n".join(re.sub(r"//.*$", "", line) for line in source.split("\n"))


def function_block(source: str, name: str) -> str:
    lines = normalized(source).split("\n")
    starts = [i for i, line in enumerate(lines)
              if line.strip().startswith("function " + name + "(")]
    if len(starts) != 1:
        raise AssertionError("%s found %d times" % (name, len(starts)))
    depth = 0
    for index in range(starts[0], len(lines)):
        depth += lines[index].count("{") - lines[index].count("}")
        if depth == 0 and index > starts[0]:
            return "\n".join(lines[starts[0]:index + 1])
    raise AssertionError("unbalanced function " + name)


def element_block(source: str, object_name: str) -> str:
    """The balanced QML element that declares ``objectName`` once, or ""."""
    lines = normalized(source).split("\n")
    hits = [i for i, line in enumerate(lines)
            if 'objectName: "%s"' % object_name in line]
    if not hits:
        # Absent is reported by each test's assertion, not by setUpClass, so a
        # regression names the behaviour it broke.
        return ""
    if len(hits) > 1:
        raise AssertionError("%s found %d times" % (object_name, len(hits)))
    start = None
    for i in range(hits[0], -1, -1):
        if re.search(r"^\s*(?:delegate:\s*)?"
                     r"(Rectangle|Label|Item|Button|FocusScope)\s*\{", lines[i]):
            start = i
            break
    if start is None:
        raise AssertionError("no element start for " + object_name)
    depth = 0
    for index in range(start, len(lines)):
        depth += lines[index].count("{") - lines[index].count("}")
        if depth == 0 and index > start:
            return "\n".join(lines[start:index + 1])
    raise AssertionError("unbalanced element " + object_name)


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
    def test_every_row_is_a_tab_stop(self):
        self.assertIn("activeFocusOnTab: true", self.row)

    def test_every_disclosure_is_a_tab_stop(self):
        self.assertIn("activeFocusOnTab: true", self.disclosure)

    def test_row_precedes_its_disclosure_and_controls_in_source_order(self):
        self.assertTrue(self.row, "no row delegate declares " + ROW)
        self.assertIn("activeFocusOnTab: true", self.row)
        # Tab walks children in source order, so source order is reading
        # order: the row, then the bounded reason, then the row's buttons.
        row_at = self.row.index("activeFocusOnTab: true")
        disclosure_at = self.row.index('objectName: "%s"' % DISCLOSURE)
        settings_at = self.row.index('objectName: "canopyQuickSettingsButton"')
        control_at = self.row.index('objectName: "canopyQuickControlButton"')
        self.assertLess(row_at, disclosure_at)
        self.assertLess(disclosure_at, settings_at)
        self.assertLess(settings_at, control_at)

    def test_focus_collection_keeps_the_same_order_and_filters(self):
        collect = self.body("collectFocusTargets")
        self.assertIn("item.activeFocusOnTab === true", collect)
        self.assertIn("item.visible === true", collect)
        self.assertIn("item.enabled === true", collect)
        # No name whitelist: a row cannot be skipped or reordered by objectName.
        self.assertNotIn("objectName", collect)

    def test_tab_and_backtab_cycle_through_the_panel(self):
        self.assertEqual(
            re.findall(r"Keys\.onTabPressed:\s*function\s*\(event\)\s*\{",
                       self.code), ["Keys.onTabPressed: function(event) {"])
        self.assertEqual(
            re.findall(r"Keys\.onBacktabPressed:\s*function\s*\(event\)\s*\{",
                       self.code),
            ["Keys.onBacktabPressed: function(event) {"])
        tab = re.search(r"Keys\.onTabPressed:\s*function\s*\(event\)\s*\{(.*?)\}",
                        self.code, re.DOTALL).group(1)
        backtab = re.search(
            r"Keys\.onBacktabPressed:\s*function\s*\(event\)\s*\{(.*?)\}",
            self.code, re.DOTALL).group(1)
        self.assertIn("focusCycleNext()", tab)
        self.assertIn("event.accepted = true", tab)
        self.assertIn("focusCyclePrevious()", backtab)
        self.assertIn("event.accepted = true", backtab)

    def test_the_cycle_wraps_in_both_directions(self):
        cycle = self.body("focusCycle")
        self.assertIn("% targets.length", cycle)
        self.assertIn("step > 0 ? -1 : 0", cycle)
        self.assertIn("return focusCycle(1)", self.body("focusCycleNext"))
        self.assertIn("return focusCycle(-1)", self.body("focusCyclePrevious"))


class FocusRingTests(QuickControlsKeyboardSources):
    def test_the_row_ring_is_bound_to_active_focus(self):
        self.assertIn("visible: controlRow.activeFocus", self.row_ring)
        self.assertIn("border.width: 2", self.row_ring)
        self.assertIn('color: "transparent"', self.row_ring)

    def test_the_disclosure_ring_is_bound_to_active_focus(self):
        self.assertIn("visible: disclosure.activeFocus", self.disclosure_ring)
        self.assertIn("border.width: 1", self.disclosure_ring)

    def test_rings_reuse_the_shared_theme_token(self):
        self.assertIn("Theme { id: focusTheme }", self.code)
        for ring in (self.row_ring, self.disclosure_ring):
            self.assertIn("border.color: focusTheme.accent", ring)

    def test_rings_add_no_new_colour_literal(self):
        for ring in (self.row_ring, self.disclosure_ring):
            self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b", ring), [])

    def test_rows_and_disclosures_do_not_steal_focus(self):
        for block in (self.row, self.disclosure):
            self.assertNotIn("forceActiveFocus", block)
            self.assertNotIn("focus: true", block)


class EscapeTests(QuickControlsKeyboardSources):
    def test_escape_is_bound_to_the_panel_scope_exactly_once(self):
        self.assertEqual(
            self.code.count("Keys.onEscapePressed: quickControls.closeControls()"),
            1)

    def test_no_row_swallows_escape(self):
        for block in (self.row, self.disclosure):
            self.assertNotIn("Keys.onEscapePressed", block)

    def test_escape_closes_the_panel(self):
        self.assertIn("closeTopmostOverlay()", self.body("closeControls"))
        dismiss = self.body("dismissControls")
        self.assertIn("opened = false", dismiss)
        self.assertIn('overlayStackEvent("close", overlayId, reason)', dismiss)


class HandbackTests(QuickControlsKeyboardSources):
    def test_close_hands_focus_to_the_opener(self):
        release = self.body("releaseOverlayFocus")
        self.assertIn("var opener = previousFocusItem", release)
        self.assertIn("validHandbackTarget(opener)", release)
        self.assertIn("opener.forceActiveFocus()", release)

    def test_the_handback_targets_are_named(self):
        release = self.body("releaseOverlayFocus")
        # "dock" is the dock tile the user came from, "opener" is any other
        # affordance; both are real visible elements, not the window root.
        self.assertIn('dockContains(opener) ? "dock" : "opener"', release)
        self.assertIn('overlayStackEvent("focus", overlayId, "dock")', release)

    def test_handback_rejects_the_window_root(self):
        self.assertNotIn("contentItem.forceActiveFocus", self.code)
        valid = self.body("validHandbackTarget")
        self.assertIn("item === Window.window.contentItem", valid)

    def test_handback_rejects_the_panel_that_is_closing(self):
        valid = self.body("validHandbackTarget")
        self.assertIn("item === quickControls", valid)
        self.assertIn("node === quickControls", valid)
        self.assertIn("item.enabled !== true", valid)
        self.assertIn("item.visible !== true", valid)

    def test_handback_reports_none_without_moving_focus(self):
        release = self.body("releaseOverlayFocus")
        none_at = release.rindex('overlayStackEvent("focus", overlayId, "none")')
        self.assertNotIn("forceActiveFocus", release[none_at:])

    def test_handback_has_a_last_resort_shell_stop(self):
        self.assertIn("shellFocusFallback()", self.body("releaseOverlayFocus"))
        fallback = self.body("shellFocusFallback")
        self.assertIn("collectFocusTargets(host, [])", fallback)
        self.assertIn("validHandbackTarget(targets[i])", fallback)


class NoFocusGrabTests(QuickControlsKeyboardSources):
    def test_opening_does_not_force_focus_directly(self):
        self.assertNotIn("forceActiveFocus", self.body("openControls"))
        self.assertNotIn("forceActiveFocus", self.body("claimOverlayFocus"))

    def test_opening_focuses_the_first_tab_stop_after_the_panel_is_open(self):
        claim = self.body("claimOverlayFocus")
        self.assertLess(claim.index("opened = true"), claim.index("focusFirst()"))
        first = self.body("focusFirst")
        self.assertIn("if (!quickControls.opened)", first)
        self.assertIn("targets[0].forceActiveFocus()", first)

    def test_the_cycle_is_guarded_by_the_open_state(self):
        self.assertIn("if (!quickControls.opened)", self.body("focusCycle"))

    def test_a_hidden_panel_cannot_hold_focus(self):
        self.assertIn("visible: opened", self.code)
        self.assertIn("focus: opened", self.code)
        self.assertNotRegex(self.code,
                            r"Component\.onCompleted[^\n]*forceActiveFocus")

    def test_the_panel_is_dismissable_without_a_pointer(self):
        # Tab wraps inside the panel, so Escape must still reach the scope:
        # one Escape binding on the panel root plus no child Escape handlers.
        self.assertIn("Keys.onEscapePressed", self.code)
        self.assertEqual(self.code.count("Keys.onEscapePressed"), 1)


if __name__ == "__main__":
    unittest.main()
