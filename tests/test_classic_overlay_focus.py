"""Source contract for one explicit Classic overlay focus and Escape rule.

These tests parse the three owned overlay files. They do not run Qt, open a
window or claim a desktop acceptance result: they pin the QML structure that
makes focus a rule instead of a z-order accident.

Documented Escape precedence, topmost first:

    menu, launcher, quick controls, settings, notifications

The menu and quick-controls components are owned elsewhere. Quick controls'
rank is no longer repeated here: the owned files read the priority the host
injected, and the one ordering itself is read from main.cpp, so a future change
cannot silently renumber one overlay without failing this file.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"

ESCAPE_ORDER = (
    "menu",
    "launcher",
    "quick controls",
    "settings",
    "notifications",
)
# Numeric rank used by the QML stack. Menu is a Popup and quick controls are
# host-registered, so they are not declared in the three owned files, but the
# owned files must rank around them consistently.
FIXED_RANKS = {"menu": 1, "quick controls": 3}

OVERLAYS = {
    "LauncherOverlay.qml": {
        "id": "launcher",
        "root": "launcher",
        "object": "canopyApplicationLauncher",
        "rank": 2,
        "open": "openLauncher",
        "close": "closeLauncher",
        "dismiss": "dismissLauncher",
    },
    "SettingsPanel.qml": {
        "id": "settings",
        "root": "settingsPanel",
        "object": "canopySettingsPanel",
        "rank": 4,
        "open": "openPanel",
        "close": "closePanel",
        "dismiss": "dismissPanel",
    },
    "NotificationCenter.qml": {
        "id": "notifications",
        "root": "notificationCenter",
        "object": "canopyNotificationCenterOverlay",
        "rank": 5,
        "open": "openCenter",
        "close": "closeCenter",
        "dismiss": "dismissCenter",
    },
}

# The launcher's colour set is owner-approved; this change may remove literals
# in favour of Theme tokens but must not add a new visual identity.
LAUNCHER_APPROVED_COLORS = {
    "#263a4f", "#2b3e52", "#2c4055", "#5687b3", "#5c8fb8", "#657b90",
    "#690d1a2b", "#b7d0dce8", "#cad7e2", "#dceaf5", "#f3f8fc", "#ffffff",
}


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Drop full-line comments so a comment cannot satisfy a code assertion."""
    return "\n".join(line for line in normalized(source).split("\n")
                     if not line.lstrip().startswith("//"))


MAIN_SOURCE = CLASSIC / "main.cpp"


def host_overlay_order() -> list[str]:
    """The one ordering, read from main.cpp, never re-declared in a test."""
    source = code_only(MAIN_SOURCE.read_text(encoding="utf-8"))
    match = re.search(
        r"static\s+const\s+QStringList\s*&\s*classicOverlayOrder\(\)\s*\{(.*?)\}",
        source, re.S)
    if not match:
        raise AssertionError("main.cpp has no classicOverlayOrder()")
    block = match.group(1)
    order = re.findall(r'QStringLiteral\("([a-z_]+)"\)', block)
    if not order:
        raise AssertionError("classicOverlayOrder() names no overlays")
    return order


def function_body(source: str, name: str) -> str:
    """Return the balanced-brace body of one QML function declaration."""
    match = re.search(r"\bfunction\s+" + re.escape(name) + r"\s*\(", source)
    if not match:
        raise AssertionError("missing function " + name)
    brace = source.index("{", match.end())
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced function " + name)


class OverlaySources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = {name: normalized((CLASSIC / name).read_text(encoding="utf-8"))
                    for name in OVERLAYS}
        cls.code = {name: code_only(text) for name, text in cls.text.items()}

    def body(self, name: str, function: str) -> str:
        return function_body(self.code[name], function)


class EscapePrecedenceTests(OverlaySources):
    def test_every_overlay_declares_its_escape_rank(self):
        # A ranked overlay either derives escapePrecedence from the rank the
        # host injects, or — where the file is owned elsewhere — keeps a
        # literal that must equal the one host ordering. A literal that
        # disagrees with main.cpp fails here instead of splitting the stack.
        order = host_overlay_order()
        for name, spec in OVERLAYS.items():
            with self.subTest(file=name):
                self.assertIn(spec["id"], order)
                literals = re.findall(
                    r"readonly\s+property\s+int\s+escapePrecedence\s*:\s*(\d+)",
                    self.code[name])
                derived = re.findall(
                    r"readonly\s+property\s+int\s+escapePrecedence\s*:\s*overlayPriority",
                    self.code[name])
                # Widened from the SettingsPanel-only branch: every parsed
                # overlay now derives its rank from the host-injected
                # priority, so a reintroduced literal or a missing derivation
                # fails for any of them. Quick controls is one of the four
                # and is covered by the registry gate, which parses all four.
                self.assertEqual(literals, [])
                self.assertEqual(len(derived), 1)
                self.assertIn("property int overlayPriority: 1000",
                              self.code[name])
        self.assertIn(
            'classicOverlayRank(QStringLiteral("settings"))',
            code_only(MAIN_SOURCE.read_text(encoding="utf-8")))

    def test_every_overlay_declares_a_stable_overlay_id(self):
        for name, spec in OVERLAYS.items():
            with self.subTest(file=name):
                found = re.findall(
                    r'readonly\s+property\s+string\s+overlayId\s*:\s*"([^"]+)"',
                    self.code[name])
                self.assertEqual(found, [spec["id"]])

    def test_every_overlay_documents_the_same_topmost_first_order(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                match = re.search(r"Paint order[^\n]*\n(?:[^\n]*\n){0,2}",
                                  self.text[name])
                self.assertIsNotNone(match, name)
                block = match.group(0).lower()
                positions = [block.index(entry) for entry in ESCAPE_ORDER]
                self.assertEqual(positions, sorted(positions), block)

    def test_declared_ranks_match_the_documented_order(self):
        order = host_overlay_order()
        self.assertEqual(
            order,
            ["menu", "launcher", "quick_controls", "settings", "notifications"])
        ranks = [order.index(name) + 1 for name in (
            "menu", "launcher", "quick_controls", "settings", "notifications")]
        self.assertEqual(ranks, [1, 2, 3, 4, 5])
        for name, spec in OVERLAYS.items():
            with self.subTest(file=name):
                self.assertEqual(order.index(spec["id"]) + 1, spec["rank"])

    def test_every_overlay_records_the_open_order_without_a_rank(self):
        # The rank decides paint order only. The stack records membership in
        # `order` and names the top in `owner`; a per-entry priority would be
        # the second authority ADR-0008 R2 deletes.
        for name, spec in OVERLAYS.items():
            with self.subTest(file=name):
                claim = self.body(name, "claimOverlayFocus")
                self.assertIn("stack.meta[overlayId] = { open: true }", claim)
                self.assertIn("stack.order = open", claim)
                self.assertIn("stack.owner = overlayId", claim)
                self.assertNotIn("priority", claim)
                self.assertNotIn("priority", self.code[name])


class FocusOwnershipTests(OverlaySources):
    def test_one_shared_stack_carrier_is_discovered_not_guessed(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                self.assertEqual(
                    self.code[name].count("id: localOverlayFocusStack"), 1)
                self.assertIn(
                    "readonly property QtObject focusStackCarrier: "
                    "localOverlayFocusStack", self.code[name])
                stack = self.body(name, "overlayStack")
                self.assertIn("findOverlayItem", stack)
                self.assertIn("item.focusStackCarrier", stack)
                self.assertIn("return localOverlayFocusStack", stack)
                # No z-order or creation-order shortcut decides the owner.
                self.assertNotIn(".z", stack)

    def test_only_the_claim_path_sets_opened_true(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                self.assertEqual(self.code[name].count("opened = true"), 1)
                self.assertIn("opened = true", self.body(name, "claimOverlayFocus"))

    def test_only_the_dismiss_path_sets_opened_false(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                self.assertEqual(self.code[name].count("opened = false"), 1)
                self.assertIn("opened = false",
                              self.body(name, OVERLAYS[name]["dismiss"]))

    def test_open_claims_and_close_releases_with_exactly_one_owner(self):
        for name, spec in OVERLAYS.items():
            with self.subTest(file=name):
                self.assertIn(spec["root"] + ".claimOverlayFocus()",
                              self.body(name, spec["open"]))
                self.assertIn(spec["root"] + ".closeTopmostOverlay()",
                              self.body(name, spec["close"]))
                self.assertIn("releaseOverlayFocus()",
                              self.body(name, spec["dismiss"]))
                release = self.body(name, "releaseOverlayFocus")
                # Closing the owner pops the one open order and names the
                # overlay beneath, or nobody. No second field can disagree.
                self.assertIn("if (stack.owner === overlayId)", release)
                self.assertIn(
                    'stack.owner = open.length > 0 ? open[open.length - 1] : ""',
                    release)
                self.assertIn("stack.order = open", release)
                claim = self.body(name, "claimOverlayFocus")
                self.assertEqual(claim.count("stack.owner = overlayId"), 1)

    def test_claim_closes_every_registered_sibling_before_taking_ownership(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                claim = self.body(name, "claimOverlayFocus")
                loop = claim.index("for (var key in stack.handlers)")
                owner = claim.index("stack.owner = overlayId")
                self.assertLess(loop, owner)
                self.assertIn("stack.handlers[keys[i]]()", claim)
                self.assertIn("keys[i] !== overlayId", claim)
                # Opening also closes the host-registered overlay it cannot
                # register itself, plus any open shell menu.
                self.assertIn("closeUnownedOverlays()", claim)

    def test_exactly_one_overlay_can_be_visible_by_focus_binding(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                self.assertIn("visible: opened", self.code[name])
                self.assertIn("focus: opened", self.code[name])


class EscapeActionTests(OverlaySources):
    def test_escape_handlers_close_the_topmost_overlay_only(self):
        for name, spec in OVERLAYS.items():
            with self.subTest(file=name):
                self.assertIn(
                    "Keys.onEscapePressed: %s.%s()" % (spec["root"], spec["close"]),
                    self.code[name])
                close = self.body(name, spec["close"])
                self.assertIn("closeTopmostOverlay()", close)

    def test_topmost_selection_reads_the_owner_only(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                top = self.body(name, "topmostOverlay")
                # One read path: owner, gated by its own open meta entry.
                self.assertIn("stack.owner", top)
                self.assertIn(
                    "return (meta && meta.open === true) ? stack.owner : \"\"",
                    top)
                self.assertNotIn("priority", top)
                self.assertNotIn('"quick_controls"', top)
                self.assertNotRegex(top, r"\d+\s*<")
                close = self.body(name, "closeTopmostOverlay")
                # Menu is a Popup: it owns Escape first when anything is open.
                menu = close.index("closeShellMenus()")
                top_call = close.index("topmostOverlay()")
                self.assertLess(menu, top_call)
                self.assertIn("top === overlayId", close)
                self.assertIn("stack.handlers[top]()", close)

    def test_escape_never_closes_the_window(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                code = self.code[name]
                for forbidden in ("Qt.quit()", "Window.window.close()",
                                  "root.close()", "window.close()",
                                  "ApplicationWindow.close()"):
                    self.assertNotIn(forbidden, code)

    def test_escape_falls_back_to_own_overlay_then_no_op(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                close = self.body(name, "closeTopmostOverlay")
                self.assertIn("if (stack && typeof stack.handlers[top]",
                              close)
                self.assertIn("if (%s.opened)" % OVERLAYS[name]["root"], close)
                self.assertTrue(close.rstrip().endswith("return false"))


class FocusCycleTests(OverlaySources):
    def test_cycle_functions_exist_and_wrap_in_both_directions(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                self.assertIn("function focusCycle(step)", self.code[name])
                self.assertIn("function focusCycleNext()", self.code[name])
                self.assertIn("function focusCyclePrevious()", self.code[name])
                cycle = self.body(name, "focusCycle")
                self.assertIn("% targets.length", cycle)
                self.assertIn("step > 0 ? -1 : 0", cycle)
                self.assertIn("return focusCycle(1)", self.body(name, "focusCycleNext"))
                self.assertIn("return focusCycle(-1)",
                              self.body(name, "focusCyclePrevious"))

    def test_tab_and_shift_tab_are_trapped_and_accepted(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                code = self.code[name]
                tab_handlers = re.findall(
                    r"Keys\.onTabPressed:\s*function\s*\(event\)\s*\{(.*?)\}",
                    code, re.DOTALL)
                backtab_handlers = re.findall(
                    r"Keys\.onBacktabPressed:\s*function\s*\(event\)\s*\{(.*?)\}",
                    code, re.DOTALL)
                self.assertGreaterEqual(len(tab_handlers), 2)
                self.assertGreaterEqual(len(backtab_handlers), 2)
                for handler in tab_handlers:
                    self.assertIn("focusCycleNext()", handler)
                    self.assertIn("event.accepted = true", handler)
                for handler in backtab_handlers:
                    self.assertIn("focusCyclePrevious()", handler)
                    self.assertIn("event.accepted = true", handler)

    def test_first_focusable_is_focused_on_open(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                claim = self.body(name, "claimOverlayFocus")
                self.assertIn("focusFirst()", claim)
                first = self.body(name, "focusFirst")
                self.assertIn("focusTargets()", first)
                self.assertIn("targets[0].forceActiveFocus()", first)
                targets = self.body(name, "collectFocusTargets")
                self.assertIn("activeFocusOnTab === true", targets)
                self.assertIn("item.enabled === true", targets)
                self.assertIn("item.visible === true", targets)

    def test_focus_returns_to_the_previous_item_on_close(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                self.assertIn("property Item previousFocusItem: null",
                              self.code[name])
                claim = self.body(name, "claimOverlayFocus")
                self.assertIn(
                    "previousFocusItem = Window.window ? "
                    "Window.window.activeFocusItem : null", claim)
                release = self.body(name, "releaseOverlayFocus")
                self.assertIn("previousFocusItem.forceActiveFocus()", release)
                self.assertIn("previousFocusItem = null", release)


class FocusRingTests(OverlaySources):
    def test_launcher_focus_rings_cover_search_grid_and_tiles_with_tokens(self):
        text = self.code["LauncherOverlay.qml"]
        self.assertIn("border.width: searchField.activeFocus ? 2 : 1", text)
        self.assertIn(
            'border.color: searchField.activeFocus ? focusTheme.accent : "#cad7e2"',
            text)
        self.assertIn('objectName: "canopyLauncherGridFocusRing"', text)
        self.assertIn("border.width: grid.activeFocus ? 2 : 0", text)
        self.assertIn("border.color: focusTheme.accent", text)
        self.assertIn("border.width: appButton.activeFocus ||", text)

    def test_notification_focus_rings_cover_both_buttons(self):
        text = self.code["NotificationCenter.qml"]
        for button in ("refreshButton", "closeButton"):
            with self.subTest(button=button):
                self.assertIn("border.width: %s.activeFocus ? 2 : 1" % button, text)
                self.assertIn("focusTheme.accent", text)

    def test_settings_focus_rings_cover_options_and_system_button(self):
        text = self.code["SettingsPanel.qml"]
        self.assertIn("border.width: optionButton.activeFocus ? 2 : 1", text)
        self.assertIn("border.width: systemButton.activeFocus ? 2 : 1", text)
        self.assertIn("focusTheme.accent", text)

    def test_focus_rings_use_existing_theme_tokens_not_new_colours(self):
        for name in OVERLAYS:
            with self.subTest(file=name):
                self.assertGreaterEqual(self.code[name].count("focusTheme."), 2)
        found = {match.lower() for match in
                 re.findall(r"#[0-9a-fA-F]{3,8}\b", self.code["LauncherOverlay.qml"])}
        self.assertEqual(found - LAUNCHER_APPROVED_COLORS, set())

    def test_every_visible_focusable_asks_for_tab_focus(self):
        expected = {"LauncherOverlay.qml": 3, "NotificationCenter.qml": 2,
                    "SettingsPanel.qml": 2}
        for name, minimum in expected.items():
            with self.subTest(file=name):
                self.assertGreaterEqual(
                    self.code[name].count("activeFocusOnTab: true"), minimum)


if __name__ == "__main__":
    unittest.main()
