"""Contract tests: the notification centre hands focus back without a name.

#1033 gave the centre a focus handback to the dock, but to find the tile it
walked the window tree for ``item.objectName === "canopyDockTile"``. The
containment freeze test in ``test_c100_notification_center_model_wiring``
refuses exactly that shape: the component may not reach outside itself by
name. The test is right. A second file that decides what a sibling *is* by
comparing its objectName is the same second authority that made the
quick-controls panel unopenable.

This gate pins the replacement. The handback keeps the overlay stack's
documented target sequence, one observable event per step:

    the overlay beneath, then the element that opened the centre
    ("dock" when it was a dock tile, "opener" for any other affordance),
    then the dock's first tile, then the first shell tab stop outside the
    panel, then no focus move at all ("none")

The originating tile arrives through the handoff the stack already registers
(``previousFocusItem``, captured before the centre takes focus). The first tile
is not named: the dock repeats its tiles from one delegate, so the dock's own
first entry is the first tile. A host that knows the dock may inject
``dockFocusTarget`` and skip the walk entirely; that property is optional and
defaults to null.

The opener and shell steps are the keyboard contract's (#1047): a panel that
was opened from an affordance, or from a shell with no dock at all, still
hands focus to a real visible element instead of the window root. This gate
keeps the name-search assertions above byte-for-byte and names the longer
chain below; it did not license a name search.

It is a STATIC source contract plus a run of the untouched freeze test. It
never compiles Qt, opens a window or claims a visual acceptance. Run:

    python -m unittest tests.test_c100_notification_center_containment -v
"""
from __future__ import annotations

import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QML_PATH = ROOT / "prototype" / "classic" / "NotificationCenter.qml"
QML = QML_PATH.read_text(encoding="utf-8")
FREEZE_PATH = ROOT / "tests" / "test_c100_notification_center_model_wiring.py"

# A QML/JS identity comparison against a string literal, e.g.
# ``item.objectName === "canopyDockTile"``. Assignments (``objectName: "x"``)
# do not match, and neither does the registered carrier lookup, which compares
# against its own parameter (``item.objectName === name``).
OBJECT_NAME_LITERAL = re.compile(r"objectName\s*===?\s*[\"']")


def function_body(source: str, header: str) -> str:
    """Balanced-brace body of one QML/JS function, or fail closed."""
    if source.count(header) != 1:
        raise AssertionError("header %r found %d times"
                             % (header, source.count(header)))
    start = source.index(header)
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        character = source[index]
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced function body for " + header)


def string_literals(source: str) -> list[str]:
    """Every double-quoted literal in a snippet, in source order."""
    return re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', source)


def chain_positions(release: str) -> tuple[int, int, int, int]:
    """Source offsets of the four documented handback steps, in order."""
    return (
        release.index("topmostOverlay()"),
        release.index("previousFocusItem &&"),
        release.index("dockTile()"),
        release.index('"none"'),
    )


def handback(beneath: str | None, origin: str | None, first_tile: bool,
             shell: str | None):
    """Python mirror of the documented sequence, one outcome per step.

    ``origin`` is the opener's own class (``"dock"`` or ``"opener"``) or None
    when it is not a valid handback target; ``shell`` is the first shell tab
    stop outside the panel, or None.
    """
    if beneath:
        return "beneath", beneath
    if origin:
        return origin, "originating"
    if first_tile:
        return "dock", "first"
    if shell:
        return "shell", shell
    return "none", None


class NoNameSearchTests(unittest.TestCase):
    """The component no longer names the dock tile it hands focus to."""

    def test_the_file_names_no_dock_tile(self):
        self.assertNotIn("DockTile", QML)
        self.assertNotIn("canopyDockTile", QML)

    def test_no_object_name_is_compared_to_a_literal(self):
        found = OBJECT_NAME_LITERAL.findall(QML)
        self.assertEqual(found, [])
        # The registered carrier discovery may still compare the objectName it
        # is asked for; that is the overlay stack's documented lookup.
        self.assertIn("item.objectName === name", QML)

    def test_the_component_does_no_child_search_on_the_window(self):
        for forbidden in ("findChild", "findChildren"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)

    def test_the_tile_lookup_names_no_tile(self):
        body = function_body(QML, "function dockTile() {")
        literals = string_literals(body)
        for literal in literals:
            self.assertNotIn("tile", literal.lower(), literal)
        # "function" is the typeof probe; "canopyDock" is the registered dock
        # the host and every panel already bind to, not a tile identity.
        self.assertEqual([literal for literal in literals
                          if literal != "function"], ["canopyDock"])

    def test_the_tile_lookup_does_not_read_object_name(self):
        body = function_body(QML, "function dockTile() {")
        self.assertNotIn("objectName", body)


class FirstTileSourceTests(unittest.TestCase):
    """The first tile is the dock's own first repeated entry."""

    def test_the_dock_is_asked_for_its_first_repeated_entry(self):
        body = function_body(QML, "function dockTile() {")
        self.assertIn("typeof item.itemAt === \"function\"", body)
        self.assertIn("item.count > 0", body)
        self.assertIn("return item.itemAt(0)", body)

    def test_the_dock_is_found_by_the_name_every_panel_already_binds_to(self):
        body = function_body(QML, "function dockTile() {")
        self.assertEqual(body.count('"canopyDock"'), 1)
        self.assertIn('findOverlayItem(overlayHost(), "canopyDock")', body)

    def test_an_injected_target_is_used_before_the_dock_is_entered(self):
        self.assertIn("property Item dockFocusTarget: null", QML)
        body = function_body(QML, "function dockTile() {")
        injected = body.index("dockFocusTarget")
        walked = body.index("findOverlayItem")
        self.assertLess(injected, walked)

    def test_the_injected_target_is_optional_and_fails_closed(self):
        body = function_body(QML, "function dockTile() {")
        self.assertIn("if (dockFocusTarget)", body)
        # No dock and no injected target is null, which the caller reports as
        # "none" without moving focus anywhere.
        self.assertIn("if (!dock)\n            return null", body)


class HandbackOrderTests(unittest.TestCase):
    """The release path keeps the documented order and the none step."""

    def setUp(self):
        self.claim = function_body(QML, "function claimOverlayFocus() {")
        self.release = function_body(QML, "function releaseOverlayFocus() {")

    def test_the_overlay_beneath_is_checked_first(self):
        positions = chain_positions(self.release)
        self.assertEqual(positions, tuple(sorted(positions)))
        self.assertEqual(positions[0], self.release.index("topmostOverlay()"))
        self.assertIn('overlayStackEvent("focus", overlayId, beneath)',
                      self.release)

    def test_the_originating_tile_comes_before_the_first_tile(self):
        self.assertLess(
            self.release.index("validHandbackTarget(previousFocusItem)"),
            self.release.index("dockTile()"))
        self.assertIn("previousFocusItem.forceActiveFocus()", self.release)

    def test_the_first_tile_comes_before_the_none_step(self):
        self.assertLess(self.release.index("dockTile()"),
                        self.release.index('"none"'))
        self.assertIn("dock.forceActiveFocus()", self.release)

    def test_the_dock_step_is_reported_for_both_origins(self):
        # The originating move names its origin: "dock" when the opener was a
        # dock tile, "opener" for any other affordance. The first-tile move is
        # always the dock's. The keyboard contract adds the opener and shell
        # steps; it does not stop reporting which move ran.
        self.assertIn('dockContains(previousFocusItem) ? "dock"', self.release)
        self.assertIn(': "opener"', self.release)
        self.assertIn('overlayStackEvent("focus", overlayId, "dock")',
                      self.release)
        self.assertIn('overlayStackEvent("focus", overlayId, "shell")',
                      self.release)

    def test_the_none_branch_moves_no_focus(self):
        none_at = self.release.rindex(
            'overlayStackEvent("focus", overlayId, "none")')
        self.assertNotIn("forceActiveFocus", self.release[none_at:])
        self.assertIn('overlayStackEvent("focus", overlayId, "none")',
                      self.release[none_at:])
        # Four moves, each named: the beneath overlay, the opener, the dock's
        # first tile and the last shell tab stop. No fifth move can land focus
        # on the window root.
        self.assertEqual(self.release.count("forceActiveFocus()"), 4)

    def test_the_originating_tile_must_still_live_in_the_dock(self):
        self.assertIn("dockContains(previousFocusItem)", self.release)

    def test_previous_focus_is_captured_before_the_centre_takes_focus(self):
        capture = self.claim.index("previousFocusItem = Window.window")
        forced = self.claim.index("focusFirst()")
        self.assertLess(capture, forced)

    def test_one_outcome_per_step_in_the_documented_order(self):
        self.assertEqual(handback("settings", "dock", True, "dock"),
                         ("beneath", "settings"))
        self.assertEqual(handback(None, "dock", True, "dock"),
                         ("dock", "originating"))
        self.assertEqual(handback(None, "opener", True, "dock"),
                         ("opener", "originating"))
        self.assertEqual(handback(None, None, True, "dock"),
                         ("dock", "first"))
        self.assertEqual(handback(None, None, False, "dock"),
                         ("shell", "dock"))
        self.assertEqual(handback(None, None, False, None), ("none", None))


class FreezeTestStaysUnchangedTests(unittest.TestCase):
    """The containment freeze test passes, and was not edited to get there."""

    def test_the_freeze_test_file_still_refuses_the_name(self):
        source = FREEZE_PATH.read_text(encoding="utf-8")
        self.assertIn('("DockTile", "assets/", "Image {", ".png")', source)

    def test_the_containment_freeze_test_passes_unchanged(self):
        spec = importlib.util.spec_from_file_location(
            "canopy_notification_center_model_wiring", FREEZE_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        suite = unittest.TestLoader().loadTestsFromTestCase(
            module.LayoutFreezeTests)
        result = unittest.TestResult()
        suite.run(result)
        self.assertEqual([test for test, _ in result.failures], [])
        self.assertEqual([test for test, _ in result.errors], [])
        self.assertGreater(result.testsRun, 0)


class NegativeControlTests(unittest.TestCase):
    """The predicates above are sensitive to the defects they name."""

    def test_a_name_search_is_detected(self):
        hostile = QML.replace(
            'if (typeof item.itemAt === "function" && item.count > 0)',
            'if (item.objectName === "canopyDockTile")', 1)
        self.assertNotEqual(hostile, QML)
        self.assertTrue(OBJECT_NAME_LITERAL.search(hostile))
        self.assertIn("DockTile", hostile)

    def test_a_child_search_is_detected(self):
        hostile = QML.replace(
            "var dock = findOverlayItem(overlayHost(), \"canopyDock\")",
            "var dock = overlayHost().findChild(\"canopyDock\")", 1)
        self.assertNotEqual(hostile, QML)
        self.assertIn("findChild", hostile)

    def test_reordering_the_chain_is_detected(self):
        body = function_body(QML, "function releaseOverlayFocus() {")
        start = body.index("// The opener the user came from")
        end = body.index("var dock = dockTile()")
        originating = body[start:end]
        hostile = body[:start] + body[end:] + originating
        self.assertNotEqual(hostile, body)
        positions = chain_positions(hostile)
        self.assertNotEqual(positions, tuple(sorted(positions)))
        self.assertLess(positions[2], positions[1])

    def test_a_literal_dock_step_is_detected(self):
        hostile = QML.replace(
            "return item.itemAt(0)",
            'return item.children[0]', 1)
        self.assertNotEqual(hostile, QML)
        self.assertNotIn("itemAt(0)", hostile)


if __name__ == "__main__":
    unittest.main()
