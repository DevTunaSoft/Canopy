"""C-100: source contract for the keyboard path through the notification centre.

The centre is the third panel a keyboard user opens (after quick controls and
settings), but it never had their contract: rows and their dismiss actions were
not tab stops, nothing defined where focus went when a keyboard dismissal
removed the focused delegate, and closing fell back to the window root. These
tests pin the QML structure that makes the same contract true here.

What is pinned:

* every notification row and its dismiss action are tab stops in reading
  order, each with a focus ring bound to ``activeFocus``;
* Escape is handled by the panel's own focus scope and closes it through the
  shared overlay stack;
* close hands focus back in the documented order - the overlay beneath, the
  opener, the dock's first tile, the first shell tab stop - never the window
  root and never nowhere;
* dismissing a row moves focus to its replacement row (or the last row, or
  Close) and leaves the panel open;
* opening moves focus only through the first tab stop of an already-open
  panel, so a hidden panel neither holds nor grabs focus;
* each row is one announced node: title and body composed once, with the
  visible child labels ignored; the dismiss action names the title it removes.

This is a STATIC / SYNTHETIC source gate. It reads the checked-in QML and never
compiles Qt, opens a window, drives a keyboard or claims a Mint or AT-SPI
result.

Run: python -m unittest tests.test_c100_notification_center_keyboard -v
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "prototype" / "classic" / "NotificationCenter.qml"

ROW = "canopyNotificationRow"
DISMISS = "canopyNotificationDismissButton"
ROW_RING = "canopyNotificationRowFocusRing"
DISMISS_RING = "canopyNotificationDismissFocusRing"
CLOSE = "canopyNotificationCloseButton"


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
    """The balanced QML element that declares ``objectName`` once, or \"\"."""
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


class NotificationKeyboardSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = normalized(OVERLAY.read_text(encoding="utf-8"))
        cls.code = code_only(cls.text)
        cls.row = element_block(cls.text, ROW)
        cls.dismiss = element_block(cls.text, DISMISS)
        cls.row_ring = element_block(cls.text, ROW_RING)
        cls.dismiss_ring = element_block(cls.text, DISMISS_RING)
        cls.close = element_block(cls.text, CLOSE)

    def body(self, name: str) -> str:
        return function_block(self.code, name)


class TabOrderTests(NotificationKeyboardSources):
    def test_every_notification_row_is_a_tab_stop(self):
        self.assertTrue(self.row, "no delegate declares " + ROW)
        self.assertIn("activeFocusOnTab: true", self.row)

    def test_every_dismiss_action_is_a_tab_stop(self):
        self.assertTrue(self.dismiss, "no element declares " + DISMISS)
        self.assertIn("activeFocusOnTab: true", self.dismiss)

    def test_row_precedes_its_dismiss_action_in_source_order(self):
        row_at = self.row.index("activeFocusOnTab: true")
        dismiss_at = self.row.index('objectName: "%s"' % DISMISS)
        self.assertLess(row_at, dismiss_at)

    def test_focus_collection_keeps_the_same_order_and_filters(self):
        collect = self.body("collectFocusTargets")
        self.assertIn("item.activeFocusOnTab === true", collect)
        self.assertIn("item.visible === true", collect)
        self.assertIn("item.enabled === true", collect)
        # A container is pushed before its children are visited, so reading
        # order is source order: row, then its dismiss action, then the next
        # row.
        self.assertLess(collect.index("out.push(item)"),
                        collect.index("collectFocusTargets(children[i], out)"))
        # No name whitelist: a row cannot be skipped or reordered by objectName.
        self.assertNotIn("objectName", collect)

    def test_tab_and_backtab_cycle_through_the_panel(self):
        self.assertEqual(
            self.code.count("Keys.onTabPressed: function(event) {"), 3)
        self.assertEqual(
            self.code.count("Keys.onBacktabPressed: function(event) {"), 3)
        for match in re.finditer(
                r"Keys\.onTabPressed:\s*function\s*\(event\)\s*\{(.*?)\}",
                self.code, re.DOTALL):
            self.assertIn("focusCycleNext()", match.group(1))
            self.assertIn("event.accepted = true", match.group(1))
        for match in re.finditer(
                r"Keys\.onBacktabPressed:\s*function\s*\(event\)\s*\{(.*?)\}",
                self.code, re.DOTALL):
            self.assertIn("focusCyclePrevious()", match.group(1))
            self.assertIn("event.accepted = true", match.group(1))

    def test_no_row_or_dismiss_action_swallows_tab(self):
        for block in (self.row, self.dismiss):
            self.assertNotIn("Keys.onTabPressed", block)
            self.assertNotIn("Keys.onBacktabPressed", block)

    def test_the_cycle_wraps_in_both_directions(self):
        cycle = self.body("focusCycle")
        self.assertIn("% targets.length", cycle)
        self.assertIn("step > 0 ? -1 : 0", cycle)
        self.assertIn("return focusCycle(1)", self.body("focusCycleNext"))
        self.assertIn("return focusCycle(-1)", self.body("focusCyclePrevious"))


class FocusRingTests(NotificationKeyboardSources):
    def test_the_row_ring_is_bound_to_active_focus(self):
        self.assertTrue(self.row_ring, "no element declares " + ROW_RING)
        self.assertIn("visible: notificationRow.activeFocus", self.row_ring)
        self.assertIn("border.width: 2", self.row_ring)
        self.assertIn('color: "transparent"', self.row_ring)

    def test_the_dismiss_ring_is_bound_to_active_focus(self):
        self.assertTrue(self.dismiss_ring, "no element declares " + DISMISS_RING)
        self.assertIn("visible: dismissButton.activeFocus", self.dismiss_ring)
        self.assertIn("border.width: 2", self.dismiss_ring)
        self.assertIn('color: "transparent"', self.dismiss_ring)

    def test_rings_reuse_the_shared_theme_token(self):
        self.assertIn("Theme { id: focusTheme }", self.code)
        for ring in (self.row_ring, self.dismiss_ring):
            self.assertIn("border.color: focusTheme.accent", ring)

    def test_rings_add_no_new_colour_literal(self):
        for ring in (self.row_ring, self.dismiss_ring):
            self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b", ring), [])

    def test_rows_and_dismiss_actions_do_not_steal_focus(self):
        for block in (self.row, self.dismiss):
            self.assertNotIn("forceActiveFocus", block)
            self.assertNotIn("focus: true", block)


class EscapeTests(NotificationKeyboardSources):
    def test_escape_is_bound_to_the_panel_scope_exactly_once(self):
        self.assertEqual(
            self.code.count(
                "Keys.onEscapePressed: notificationCenter.closeCenter()"),
            1)

    def test_no_row_swallows_escape(self):
        for block in (self.row, self.dismiss):
            self.assertNotIn("Keys.onEscapePressed", block)

    def test_escape_closes_through_the_topmost_overlay(self):
        self.assertIn("closeTopmostOverlay()", self.body("closeCenter"))
        dismiss = self.body("dismissCenter")
        self.assertIn("opened = false", dismiss)
        self.assertIn('overlayStackEvent("close", overlayId, reason)', dismiss)
        close = self.body("closeTopmostOverlay")
        self.assertIn('notificationCenter.dismissCenter("topmost")', close)


class HandbackTests(NotificationKeyboardSources):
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
        self.assertIn("item === notificationCenter", valid)
        self.assertIn("node === notificationCenter", valid)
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


class NoFocusGrabTests(NotificationKeyboardSources):
    def test_opening_focuses_only_after_the_panel_is_open(self):
        claim = self.body("claimOverlayFocus")
        self.assertLess(claim.index("opened = true"), claim.index("focusFirst()"))
        first = self.body("focusFirst")
        self.assertIn("if (!notificationCenter.opened)", first)
        self.assertIn("targets[0].forceActiveFocus()", first)

    def test_the_cycle_is_guarded_by_the_open_state(self):
        self.assertIn("if (!notificationCenter.opened)",
                      self.body("focusCycle"))

    def test_a_hidden_panel_cannot_hold_focus(self):
        self.assertIn("property bool opened: false", self.code)
        self.assertIn("visible: opened", self.code)
        self.assertIn("focus: opened", self.code)
        self.assertNotRegex(self.code,
                            r"Component\.onCompleted[^\n]*forceActiveFocus")

    def test_the_panel_is_dismissable_without_a_pointer(self):
        # Tab wraps inside the panel, so Escape must still reach the scope:
        # one Escape binding on the panel root plus no child Escape handlers.
        self.assertEqual(self.code.count("Keys.onEscapePressed"), 1)
        self.assertIn("% targets.length", self.body("focusCycle"))


class DismissalFocusTests(NotificationKeyboardSources):
    def test_the_dismiss_action_names_the_row_that_had_focus(self):
        self.assertIn("notificationCenter.dismissRow(", self.dismiss)
        self.assertIn("notificationRow.modelData.identity, index", self.dismiss)

    def test_dismiss_row_records_the_index_before_the_model_decision(self):
        dismiss = self.body("dismissRow")
        self.assertIn("dismissFocusIndex =", dismiss)
        self.assertIn("Math.floor(rowIndex)", dismiss)
        self.assertIn("notificationCenter.dismissNotification(identity)",
                      dismiss)

    def test_the_public_dismiss_signature_is_unchanged(self):
        self.assertIn("function dismissNotification(identity) {", self.code)

    def test_dismissal_moves_focus_after_the_model_reloads(self):
        dismiss = self.body("dismissNotification")
        self.assertIn("notificationCenter.focusAfterDismiss(dismissFocusIndex)",
                      dismiss)
        self.assertLess(dismiss.index("notificationCenter.reload()"),
                        dismiss.index("focusAfterDismiss(dismissFocusIndex)"))

    def test_focus_goes_to_the_next_row_or_the_new_last_row(self):
        focus = self.body("focusAfterDismiss")
        self.assertIn("Math.min(rowIndex, panelRows.length - 1)", focus)
        self.assertIn("rows.forceLayout()", focus)
        self.assertLess(focus.index("rows.forceLayout()"),
                        focus.index("rows.itemAtIndex(target)"))
        self.assertIn("item.forceActiveFocus()", focus)

    def test_the_last_row_falls_back_to_the_close_control(self):
        focus = self.body("focusAfterDismiss")
        self.assertIn("if (panelRows.length === 0)", focus)
        empty_at = focus.index("if (panelRows.length === 0)")
        self.assertIn("closeButton.forceActiveFocus()", focus[empty_at:])

    def test_a_missing_delegate_also_falls_back_to_close(self):
        focus = self.body("focusAfterDismiss")
        else_at = focus.index("var item = rows.itemAtIndex(target)")
        self.assertIn("closeButton.forceActiveFocus()", focus[else_at:])

    def test_dismissal_never_closes_the_panel(self):
        dismiss = self.body("dismissNotification")
        self.assertNotIn("opened = false", dismiss)
        self.assertNotIn("dismissCenter", dismiss)
        self.assertNotIn("closeCenter", dismiss)
        self.assertNotIn("overlayStackEvent(\"close\"", dismiss)

    def test_dismissal_focus_is_guarded_by_the_open_state(self):
        self.assertIn("if (!notificationCenter.opened)",
                      self.body("focusAfterDismiss"))

    def test_the_close_control_used_for_fallback_is_a_tab_stop(self):
        self.assertTrue(self.close, "no element declares " + CLOSE)
        self.assertIn("activeFocusOnTab: true", self.close)


class AnnouncementTests(NotificationKeyboardSources):
    def test_the_row_announces_the_composed_name(self):
        self.assertIn(
            "Accessible.name: notificationCenter.rowAccessibleName(modelData)",
            self.row)

    def test_the_visible_labels_stay_ignored(self):
        # The row is the one announced node; the app, title and body labels
        # must not repeat themselves as three more accessible stops.
        self.assertEqual(self.row.count("Accessible.ignored: true"), 3)
        self.assertEqual(self.row.count("Accessible.name:"), 2)

    def test_the_name_is_title_then_body_each_once(self):
        name = self.body("rowAccessibleName")
        return_line = [line for line in name.split("\n")
                       if line.strip().startswith("return row.summary + ")]
        self.assertEqual(len(return_line), 1)
        self.assertEqual(return_line[0].count("row.summary"), 1)
        self.assertEqual(return_line[0].count("row.body"), 1)
        self.assertNotIn("row.app", name)

    def test_an_empty_body_returns_only_the_title(self):
        name = self.body("rowAccessibleName")
        self.assertIn('if (row.body === "")', name)
        empty_at = name.index('if (row.body === "")')
        self.assertIn("return row.summary", name[empty_at:])

    def test_the_dismiss_action_announces_what_it_dismisses(self):
        self.assertIn('Accessible.name: "Dismiss "', self.dismiss)
        self.assertIn("notificationRow.modelData.summary", self.dismiss)


if __name__ == "__main__":
    unittest.main()
