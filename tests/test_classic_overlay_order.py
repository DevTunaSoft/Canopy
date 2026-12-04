"""One Classic overlay ordering: stacking value and focus rank must agree.

The shell declares the overlay order exactly once, in
``prototype/classic/main.cpp`` (``classicOverlayOrder()``). The stacking value
(z) and the focus rank are both derived from that list, so this file derives
both the same way and fails if any overlay, in C++ or in QML, declares a
competing number. It also models the Escape chain over the parsed order.

This is a source/contract test: it does not start Qt, open a window or claim a
desktop result. Runtime frames for the same rule live in the evidence
directory named by the PR.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"

# The two overlays this change owns. NotificationCenter.qml and ShellMenuBar.qml
# are owned by other changes: their declared rank is only checked against the
# order, never rewritten here.
OWNED_QML = ("SettingsPanel.qml", "QuickControlsOverlay.qml")

Z_BASE = 100
SENTINEL_RANK = 1000


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def code_only(source: str) -> str:
    """Drop full-line comments so a comment cannot satisfy a code assertion."""
    return "\n".join(line for line in normalized(source).split("\n")
                     if not line.lstrip().startswith("//"))


def function_body(source: str, name: str) -> str:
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


def overlay_order(main_source: str | None = None) -> list[str]:
    source = code_only(main_source if main_source is not None
                       else MAIN.read_text(encoding="utf-8"))
    match = re.search(
        r"static\s+const\s+QStringList\s*&\s*classicOverlayOrder\(\)\s*\{(.*?)\}",
        source, re.S)
    if not match:
        raise AssertionError("main.cpp has no classicOverlayOrder()")
    order = re.findall(r'QStringLiteral\("([a-z_]+)"\)', match.group(1))
    if not order:
        raise AssertionError("classicOverlayOrder() names no overlays")
    return order


def rank_of(order: list[str], overlay_id: str) -> int:
    try:
        return order.index(overlay_id) + 1
    except ValueError:
        return SENTINEL_RANK


def z_of(order: list[str], overlay_id: str) -> int:
    rank = rank_of(order, overlay_id)
    if rank == SENTINEL_RANK:
        return 0
    return Z_BASE + (len(order) - rank)


def declared_rank_problems(code: str, overlay_id: str, order: list[str],
                           allow_derived: bool) -> list[str]:
    """Return every place a file contradicts the one ordering."""
    problems: list[str] = []
    expected = rank_of(order, overlay_id)
    literals = re.findall(
        r"readonly\s+property\s+int\s+escapePrecedence\s*:\s*(\d+)", code)
    if allow_derived:
        if literals:
            problems.append("literal escapePrecedence %s" % literals)
        if not re.search(
                r"readonly\s+property\s+int\s+escapePrecedence\s*:\s*"
                r"overlayPriority", code):
            problems.append("escapePrecedence is not derived from overlayPriority")
        if not re.search(r"property\s+int\s+overlayPriority\s*:\s*%d"
                         % SENTINEL_RANK, code):
            problems.append("overlayPriority has no fail-closed sentinel")
    else:
        if literals != [str(expected)]:
            problems.append("literal escapePrecedence %s != order rank %d"
                            % (literals, expected))
    # A hard-coded comparison against one overlay's rank is the original bug.
    for value in re.findall(r"(\d+)\s*<\s*bestPriority", code):
        if int(value) != expected:
            problems.append("hard-coded rank comparison %s" % value)
    return problems


class OverlayOrderSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main_source = MAIN.read_text(encoding="utf-8")
        cls.order = overlay_order(cls.main_source)
        cls.code = {name: code_only((CLASSIC / name).read_text(encoding="utf-8"))
                    for name in OWNED_QML}

    def body(self, name: str, function: str) -> str:
        return function_body(self.code[name], function)


class SingleOrderTests(OverlayOrderSource):
    def test_the_order_is_the_documented_topmost_first_list(self):
        self.assertEqual(
            self.order,
            ["menu", "launcher", "quick_controls", "settings", "notifications"])

    def test_ranks_are_consecutive_and_z_falls_with_rank(self):
        ranks = [rank_of(self.order, name) for name in self.order]
        self.assertEqual(ranks, list(range(1, len(self.order) + 1)))
        values = [z_of(self.order, name) for name in self.order]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(len(set(values)), len(values))
        # Quick controls must stack above settings: that is the defect.
        self.assertGreater(z_of(self.order, "quick_controls"),
                           z_of(self.order, "settings"))
        self.assertLess(rank_of(self.order, "quick_controls"),
                        rank_of(self.order, "settings"))

    def test_every_content_overlay_is_above_the_dock(self):
        for overlay_id in ("launcher", "quick_controls", "settings",
                           "notifications"):
            with self.subTest(overlay=overlay_id):
                self.assertGreater(z_of(self.order, overlay_id), 20)

    def test_cpp_derives_z_from_the_order_and_never_literals_it(self):
        source = code_only(self.main_source)
        self.assertRegex(source, r"return\s+100\s*\+\s*\(classicOverlayOrder\(\)"
                                 r"\.size\(\)\s*-\s*rank\)")
        # The four overlay items may not carry a literal stacking value.
        self.assertNotRegex(
            source,
            r"(?:quickControlsOverlay|settingsOverlay|launcherItem|"
            r"notificationItem)->setZ\(\s*\d+\s*\)")
        self.assertIn("classicOverlayZ(id)", source)
        for overlay in ("quick_controls", "settings"):
            with self.subTest(overlay=overlay):
                needle = 'classicOverlayZ(QStringLiteral("%s"))' % overlay
                self.assertTrue(needle in source, "missing derived z for " + overlay)

    def test_cpp_injects_the_same_rank_into_each_owned_overlay(self):
        source = code_only(self.main_source)
        for overlay in ("quick_controls", "settings"):
            with self.subTest(overlay=overlay):
                self.assertIn(
                    'initial.insert(QStringLiteral("overlayPriority"),\n'
                    '                       classicOverlayRank(QStringLiteral("%s")));'
                    % overlay, source)
        self.assertIn('item->setProperty("overlayPriority", rank);', source)

    def test_owned_qml_declares_no_rank_and_no_z_of_its_own(self):
        for name in OWNED_QML:
            with self.subTest(file=name):
                code = self.code[name]
                overlay_id = "quick_controls" if "Quick" in name else "settings"
                self.assertEqual(
                    declared_rank_problems(code, overlay_id, self.order, True),
                    [])
                self.assertNotRegex(code, r"(?m)^\s*z:\s*\d+\s*$")

    def test_a_competing_literal_rank_is_rejected(self):
        """The checker fails closed: a number that disagrees never passes."""
        tampered = self.code["SettingsPanel.qml"].replace(
            "readonly property int escapePrecedence: overlayPriority",
            "readonly property int escapePrecedence: 2")
        problems = declared_rank_problems(tampered, "settings", self.order, True)
        self.assertIn("literal escapePrecedence ['2']", problems)

    def test_a_hard_coded_peer_rank_is_rejected(self):
        tampered = self.code["SettingsPanel.qml"] + (
            "\n        if (quick && quick.opened === true && 2 < bestPriority)"
            "\n            best = \"quick_controls\"\n")
        problems = declared_rank_problems(tampered, "settings", self.order, True)
        self.assertTrue(any("hard-coded rank comparison" in p for p in problems),
                        problems)

    def test_the_scene_table_mirrors_the_order_without_the_popup_layer(self):
        source = code_only(self.main_source)
        match = re.search(
            r"kClassicOverlayItems\[\]\s*=\s*\{(.*?)\};", source, re.S)
        self.assertIsNotNone(match)
        scene_ids = re.findall(r'\{"canopy\w+",\s*"([a-z_]+)"\}', match.group(1))
        self.assertEqual(scene_ids, self.order[1:])


class EscapeChainModel:
    """Model of the QML stack, parameterised by the parsed order.

    open(): the merged single-owner rule closes every other registered overlay.
    escape(): closes the topmost open overlay exactly once, then focus falls to
    the next open overlay beneath it, then to the dock tile, then to nothing.
    """

    def __init__(self, order: list[str]):
        self.order = order
        self.open_overlays: set[str] = set()
        self.focus = "none"
        self.events: list[tuple[str, str]] = []

    def priority(self, overlay_id: str) -> int:
        return rank_of(self.order, overlay_id)

    def topmost(self) -> str:
        open_ids = [name for name in self.open_overlays
                    if self.priority(name) != SENTINEL_RANK]
        if not open_ids:
            return ""
        return min(open_ids, key=self.priority)

    def open(self, overlay_id: str) -> None:
        self.open_overlays = {overlay_id}
        self.focus = overlay_id
        self.events.append(("open", overlay_id))

    def escape(self) -> str:
        top = self.topmost()
        if top:
            self.open_overlays.discard(top)
            self.events.append(("close", top))
            beneath = self.topmost()
            if beneath:
                self.focus = beneath
                self.events.append(("focus", beneath))
                return "overlay"
            self.focus = "dock"
            self.events.append(("focus", "dock"))
            return "dock"
        if self.focus != "dock":
            self.focus = "dock"
            self.events.append(("focus", "dock"))
            return "dock"
        self.focus = "none"
        self.events.append(("focus", "none"))
        return "none"


class EscapeChainTests(OverlayOrderSource):
    def test_escape_closes_the_topmost_once_then_the_dock_then_nothing(self):
        model = EscapeChainModel(self.order)
        model.open("launcher")
        model.open("settings")
        model.open("quick_controls")
        self.assertEqual(model.open_overlays, {"quick_controls"})
        self.assertEqual(model.escape(), "dock")
        self.assertEqual(model.events[-1], ("focus", "dock"))
        self.assertEqual(model.escape(), "none")
        self.assertEqual(model.events[-1], ("focus", "none"))
        self.assertEqual(model.focus, "none")
        closes = [event for event in model.events if event[0] == "close"]
        self.assertEqual(closes, [("close", "quick_controls")])

    def test_escape_hands_focus_to_the_overlay_beneath_first(self):
        model = EscapeChainModel(self.order)
        model.open("quick_controls")
        # A host path may have a second overlay registered beneath; the chain
        # must prefer it over the dock.
        model.open_overlays = {"quick_controls", "settings"}
        self.assertEqual(model.escape(), "overlay")
        self.assertEqual(model.focus, "settings")
        self.assertEqual(model.events[-1], ("focus", "settings"))

    def test_the_topmost_of_a_pair_comes_from_the_order_not_the_test(self):
        model = EscapeChainModel(self.order)
        model.open_overlays = {"settings", "quick_controls"}
        self.assertEqual(model.topmost(), "quick_controls")
        flipped = EscapeChainModel(list(reversed(self.order)))
        flipped.open_overlays = {"settings", "quick_controls"}
        self.assertEqual(flipped.topmost(), "settings")

    def test_opening_closes_the_overlay_beneath_and_keeps_focus(self):
        for first, second in (("launcher", "settings"),
                              ("settings", "quick_controls"),
                              ("notifications", "quick_controls")):
            with self.subTest(first=first, second=second):
                model = EscapeChainModel(self.order)
                model.open(first)
                model.open(second)
                self.assertEqual(model.open_overlays, {second})
                self.assertEqual(model.focus, second)

    def test_each_step_is_an_observable_event(self):
        for name in OWNED_QML:
            with self.subTest(file=name):
                code = self.code[name]
                claim = function_body(code, "claimOverlayFocus")
                release = function_body(code, "releaseOverlayFocus")
                close = function_body(code, "closeTopmostOverlay")
                self.assertIn('overlayStackEvent("open", overlayId, "")', claim)
                self.assertIn("topmostOverlay()", release)
                self.assertIn("dockTile()", release)
                self.assertIn('overlayStackEvent("focus", overlayId, beneath)',
                              release)
                self.assertIn('overlayStackEvent("focus", overlayId, "dock")',
                              release)
                self.assertIn('overlayStackEvent("focus", overlayId, "none")',
                              release)
                # One close per Escape: every dismiss path returns immediately,
                # so no branch can dismiss twice.
                dismisses = close.count("dismiss")
                self.assertGreaterEqual(dismisses, 1)
                self.assertEqual(
                    len(re.findall(
                        r"dismiss\w*\([^)]*\)\s*\n\s*return true", close)),
                    dismisses)
                # The close event belongs to the dismiss function, so a peer
                # that closes this overlay is logged exactly once, like Escape.
                dismiss_fn = ("dismissPanel" if "settingsPanel" in code
                              else "dismissControls")
                dismiss = function_body(code, dismiss_fn)
                self.assertEqual(
                    dismiss.count(
                        'overlayStackEvent("close", overlayId, reason)'), 1)
                self.assertNotIn('overlayStackEvent("close", overlayId', close)
                self.assertIn("closeTopmostOverlay()", code)
                self.assertNotIn("Qt.quit()", code)

    def test_escape_never_closes_the_window(self):
        for name in OWNED_QML:
            with self.subTest(file=name):
                code = self.code[name]
                for forbidden in ("window.close()", "Qt.quit()",
                                  "root.close()", "ApplicationWindow.close()"):
                    self.assertNotIn(forbidden, code)

    def test_previous_focus_is_captured_before_the_overlay_takes_focus(self):
        for name in OWNED_QML:
            with self.subTest(file=name):
                claim = function_body(self.code[name], "claimOverlayFocus")
                capture = claim.index("previousFocusItem = Window.window")
                forced = claim.index("focusFirst()")
                self.assertLess(capture, forced)


if __name__ == "__main__":
    unittest.main()
