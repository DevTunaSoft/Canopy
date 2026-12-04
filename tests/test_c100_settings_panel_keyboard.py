"""C-100: source contract for the keyboard path through the settings panel.

The settings panel is reached from the dock and from Ctrl+, but what happened
next was unverified: whether Tab reached the domain rows, whether Escape closed
the panel and where focus landed after it closed. These tests pin the QML
structure that makes those answers true by construction, in the same shape the
quick controls overlay uses (``tests/test_c100_quick_controls_keyboard.py``).

What is pinned here:

* every domain row and its disclosure are tab stops, in reading order, each
  with a focus ring bound to ``activeFocus``;
* Escape is handled by the panel's own focus scope and closes it;
* close hands focus back to the element that opened the panel — the dock tile
  or the affordance — never to the window root and never nowhere;
* opening moves focus only through the first tab stop of an already-open
  panel, so an unopened panel neither holds nor grabs focus;
* Tab wraps inside the panel but is not a trap, because Escape still closes;
* each row is one announced node: domain, badge and status sentence composed
  into a single ``Accessible.name``.

This is a STATIC / SYNTHETIC source gate. It reads the checked-in QML and
never compiles Qt, opens a window, drives a keyboard or claims a Mint or
AT-SPI result.

Run: python -m unittest tests.test_c100_settings_panel_keyboard -v
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "prototype" / "classic" / "SettingsPanel.qml"

ROW = "canopySettingsRow"
DISCLOSURE = "canopySettingsDisclosure"
OPTION = "canopySettingsOptionButton"
ROW_RING = "canopySettingsRowFocusRing"
DISCLOSURE_RING = "canopySettingsDisclosureFocusRing"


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


class SettingsKeyboardSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = normalized(PANEL.read_text(encoding="utf-8"))
        cls.code = code_only(cls.text)
        cls.row = element_block(cls.text, ROW)
        cls.disclosure = element_block(cls.text, DISCLOSURE)
        cls.option = element_block(cls.text, OPTION)
        cls.row_ring = element_block(cls.text, ROW_RING)
        cls.disclosure_ring = element_block(cls.text, DISCLOSURE_RING)

    def body(self, name: str) -> str:
        return function_block(self.code, name)


class TabOrderTests(SettingsKeyboardSources):
    def test_every_domain_row_is_a_tab_stop(self):
        self.assertTrue(self.row, "no row delegate declares " + ROW)
        self.assertIn("activeFocusOnTab: true", self.row)

    def test_every_row_disclosure_is_a_tab_stop(self):
        self.assertIn("activeFocusOnTab: true", self.disclosure)

    def test_every_row_control_is_a_tab_stop(self):
        # Both the option buttons and the system Settings button were already
        # tab stops; this pins that the keyboard work kept the controls
        # reachable rather than replacing them with the row itself.
        self.assertIn("activeFocusOnTab: true", self.option)
        system = element_block(self.text, "canopySettingsOpenSystem")
        self.assertIn("activeFocusOnTab: true", system)

    def test_row_precedes_its_disclosure_and_control_in_source_order(self):
        # Tab walks children in source order, so source order is reading
        # order: the row, then the status sentence, then the row's control.
        row_at = self.row.index("activeFocusOnTab: true")
        disclosure_at = self.row.index('objectName: "%s"' % DISCLOSURE)
        option_at = self.row.index('objectName: "%s"' % OPTION)
        self.assertLess(row_at, disclosure_at)
        self.assertLess(disclosure_at, option_at)

    def test_focus_collection_keeps_the_same_order_and_filters(self):
        collect = self.body("collectFocusTargets")
        self.assertIn("item.activeFocusOnTab === true", collect)
        self.assertIn("item.visible === true", collect)
        self.assertIn("item.enabled === true", collect)
        # No name whitelist: a row cannot be skipped or reordered by objectName.
        self.assertNotIn("objectName", collect)

    def test_tab_and_backtab_cycle_through_the_panel(self):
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


class FocusRingTests(SettingsKeyboardSources):
    def test_the_row_ring_is_bound_to_active_focus(self):
        self.assertIn("visible: settingRow.activeFocus", self.row_ring)
        self.assertIn("border.width: 2", self.row_ring)
        self.assertIn('color: "transparent"', self.row_ring)

    def test_the_disclosure_ring_is_bound_to_active_focus(self):
        self.assertIn("visible: disclosureLabel.activeFocus",
                      self.disclosure_ring)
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


class EscapeTests(SettingsKeyboardSources):
    def test_escape_is_bound_to_the_panel_scope_exactly_once(self):
        self.assertEqual(
            self.code.count("Keys.onEscapePressed: "
                            "settingsPanel.closePanel()"), 1)

    def test_no_row_swallows_escape(self):
        for block in (self.row, self.disclosure):
            self.assertNotIn("Keys.onEscapePressed", block)

    def test_escape_closes_the_panel(self):
        self.assertIn("closeTopmostOverlay()", self.body("closePanel"))
        dismiss = self.body("dismissPanel")
        self.assertIn("opened = false", dismiss)
        self.assertIn('overlayStackEvent("close", overlayId, reason)', dismiss)


class HandbackTests(SettingsKeyboardSources):
    def test_close_hands_focus_to_the_opener_first(self):
        release = self.body("releaseOverlayFocus")
        self.assertIn("validHandbackTarget(previousFocusItem)", release)
        self.assertIn("previousFocusItem.forceActiveFocus()", release)
        self.assertLess(release.index("validHandbackTarget(previousFocusItem)"),
                        release.index("dockTile()"))

    def test_the_handback_targets_are_named(self):
        release = self.body("releaseOverlayFocus")
        # "dock" is the dock tile the user came from, "opener" is any other
        # affordance; both are real visible elements, not the window root.
        self.assertIn('dockContains(previousFocusItem) ? "dock"', release)
        self.assertIn(': "opener"', release)
        self.assertIn('overlayStackEvent("focus", overlayId, "dock")', release)

    def test_handback_rejects_the_window_root(self):
        self.assertNotIn("contentItem.forceActiveFocus", self.code)
        valid = self.body("validHandbackTarget")
        self.assertIn("item === Window.window.contentItem", valid)

    def test_handback_rejects_the_panel_that_is_closing(self):
        valid = self.body("validHandbackTarget")
        self.assertIn("item === settingsPanel", valid)
        self.assertIn("node === settingsPanel", valid)
        self.assertIn("item.enabled !== true", valid)
        self.assertIn("item.visible !== true", valid)

    def test_handback_has_a_dock_tile_and_shell_last_resort(self):
        release = self.body("releaseOverlayFocus")
        self.assertIn("dockTile()", release)
        self.assertIn("shellFocusFallback()", release)
        fallback = self.body("shellFocusFallback")
        self.assertIn("collectFocusTargets(host, [])", fallback)
        self.assertIn("validHandbackTarget(targets[i])", fallback)

    def test_handback_reports_none_without_moving_focus(self):
        release = self.body("releaseOverlayFocus")
        none_at = release.rindex('overlayStackEvent("focus", overlayId, "none")')
        self.assertNotIn("forceActiveFocus", release[none_at:])

    def test_the_nothing_open_escape_does_not_touch_the_window_root(self):
        close = self.body("closeTopmostOverlay")
        self.assertNotIn("contentItem", close)
        self.assertIn('overlayStackEvent("focus", overlayId, "none")', close)


class NoFocusGrabTests(SettingsKeyboardSources):
    def test_opening_focuses_only_after_the_panel_is_open(self):
        claim = self.body("claimOverlayFocus")
        self.assertLess(claim.index("opened = true"), claim.index("focusFirst()"))
        first = self.body("focusFirst")
        self.assertIn("if (!settingsPanel.opened)", first)
        self.assertIn("targets[0].forceActiveFocus()", first)

    def test_the_cycle_is_guarded_by_the_open_state(self):
        self.assertIn("if (!settingsPanel.opened)", self.body("focusCycle"))

    def test_a_hidden_panel_cannot_hold_focus(self):
        self.assertIn("visible: opened", self.code)
        self.assertIn("focus: opened", self.code)
        self.assertNotRegex(self.code,
                            r"Component\.onCompleted[^\n]*forceActiveFocus")
        self.assertIn("property bool opened: false", self.code)

    def test_the_panel_is_dismissable_without_a_pointer(self):
        # Tab wraps inside the panel, so Escape must still reach the scope.
        self.assertEqual(self.code.count("Keys.onEscapePressed"), 1)
        self.assertIn("% targets.length", self.body("focusCycle"))


class AnnouncementTests(SettingsKeyboardSources):
    def test_the_row_announces_the_composed_name(self):
        self.assertIn(
            "Accessible.name: settingsPanel.rowAccessibleName(modelData)",
            self.row)

    def test_the_old_two_word_row_name_is_gone(self):
        # The row used to announce "Network setting" and leave the badge and
        # the sentence to two more focus stops.
        self.assertNotIn('+ " setting"', self.row)

    def test_the_name_is_domain_then_badge_then_sentence(self):
        name = self.body("rowAccessibleName")
        self.assertIn("var parts = [titleFor(key), rowBadgeText(key)]", name)
        self.assertIn("var sentence = rowSentence(key)", name)
        self.assertIn("parts.push(sentence)", name)
        # One separator for the whole row, and the same one the quick-controls
        # badge uses between its word and its domain. The cross-panel gate
        # (tests/test_c100_cross_panel_sentences.py) requires the two panels to
        # join a row's parts identically, so the separator is the em dash and
        # not a comma.
        self.assertIn('parts.join(" — ")', name)
        # One phrase, not three nodes joined by newlines.
        self.assertNotIn('"\\n"', name)

    def test_a_read_only_row_states_its_badge(self):
        badge = self.body("rowBadgeText")
        self.assertIn("view.readOnly === true", badge)
        self.assertIn('return "Read-only"', badge)

    def test_the_sentence_comes_from_the_row_s_own_view(self):
        sentence = self.body("rowSentence")
        self.assertIn("var view = viewFor(key)", sentence)
        self.assertIn('typeof view.disclosure === "string"', sentence)

    def test_the_badge_reads_the_same_view_as_the_row(self):
        badge = self.body("rowBadgeText")
        self.assertIn("var view = viewFor(key)", badge)
        self.assertIn("view.available === true", badge)

    def test_the_announcement_adds_no_second_state_source(self):
        for name in ("rowBadgeText", "rowSentence", "rowAccessibleName"):
            body = self.body(name)
            self.assertNotIn("canopyHostState", body)
            self.assertNotIn("hostState", body)
            self.assertNotIn("adapter.view", body)


if __name__ == "__main__":
    unittest.main()
