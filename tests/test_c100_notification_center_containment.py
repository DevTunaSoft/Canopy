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
never compiles Qt, opens a window or claims a visual acceptance.

The second half of this module is not static. ``releaseOverlayFocus()``,
``dismissCenter()``, ``closeCenter()``, ``closeTopmostOverlay()`` and the
helpers they call are cut out of the QML file as text and executed under
``node`` against a modelled scene (a content item, a dock with repeated tiles,
one shell tab stop, one overlay above). The scene is small enough to read and
the code under test is the shipped code, not a paraphrase, so the four
dismissal paths are observed instead of asserted about:

* Escape closes the centre and focus returns to the opener that opened it;
* the opener is gone, so focus takes the next target in the documented order;
* no opener was ever recorded, so focus takes the shell tab stop -- never a
  name remembered from an earlier open;
* closing does not steal focus from an overlay or a control the user has
  already moved to.

None of the four was observed before this gate. The static halves here and in
``test_c100_notification_center_keyboard`` pin that the Escape binding exists,
that it routes through ``closeTopmostOverlay()`` into
``dismissCenter("topmost")``, and the order of the handback branches; both
read text. No test closed the panel and asked where focus went, so the
opener-gone, no-opener and no-steal paths were unproven (and the no-opener
path had no test at all).

Nothing here is a Qt claim: no QML engine, no window, no paint, no AT-SPI. A
mutation of the QML text that drops one handback step must flip the observed
target, and that is what ``HandbackSensitivityTests`` runs. Run:

    python -m unittest tests.test_c100_notification_center_containment -v
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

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


# ---------------------------------------------------------------------------
# The dismissal half, executed
# ---------------------------------------------------------------------------

#: Every function the close path reaches, cut out of the QML and run as-is.
#: The list is deliberately the whole transitive closure: a name missing here
#: fails at the first undefined call under node instead of passing quietly.
HARNESS_FUNCTIONS = (
    "overlayHost",
    "findOverlayItem",
    "overlayStack",
    "overlayItem",
    "menusOwner",
    "closeShellMenus",
    "closeUnownedOverlays",
    "watchSiblingOverlays",
    "collectFocusTargets",
    "focusTargets",
    "focusFirst",
    "claimOverlayFocus",
    "dockContains",
    "dockTile",
    "topmostOverlay",
    "validHandbackTarget",
    "shellFocusFallback",
    "releaseOverlayFocus",
    "dismissCenter",
    "closeCenter",
    "closeTopmostOverlay",
)

#: The one branch that hands focus to the opener, used by the mutation
#: controls. Read from the file, never re-flowed here.
OPENER_BRANCH = ("if (previousFocusItem && "
                 "validHandbackTarget(previousFocusItem)) {")

PRELUDE = r"""
// The smallest scene the shipped functions need. Nothing here decides a
// handback; every branch under test is the QML's own text.
var events = [];
var opened = false;
var previousFocusItem = null;
var dockFocusTarget = null;
var siblingWatchConnected = false;
var overlayId = "notifications";
var notificationCenter = null;
var Window = { window: { contentItem: null, activeFocusItem: null } };
var localOverlayFocusStack = null;

function Item(name, options) {
    options = options || {};
    this.objectName = name || "";
    this.tag = options.tag || name || "unnamed";
    this.children = [];
    this.parent = null;
    this.visible = options.visible !== false;
    this.enabled = options.enabled !== false;
    this.activeFocusOnTab = options.tab === true;
    this.opened = false;
}
Item.prototype.forceActiveFocus = function() {
    Window.window.activeFocusItem = this;
    return true;
};
Item.prototype.add = function(child) {
    child.parent = this;
    this.children.push(child);
    return child;
};

// Qt gives count/itemAt to the repeat, not to Item: dockTile() probes for it.
function Repeat(name, count) {
    Item.call(this, name, {});
    this.count = count;
}
Repeat.prototype = Object.create(Item.prototype);
Repeat.prototype.itemAt = function(index) {
    return this.children[index] || null;
};

function overlayStackEvent(action, overlay, target) {
    events.push(action + "|" + overlay + "|" + target);
}

function newWorld() {
    events = [];
    opened = false;
    previousFocusItem = null;
    dockFocusTarget = null;
    siblingWatchConnected = false;
    localOverlayFocusStack = { owner: "", priority: 99,
                               handlers: {}, meta: {} };
    var host = new Item("", { tag: "content-item" });
    Window = { window: { contentItem: host, activeFocusItem: null } };
    notificationCenter = new Item("canopyNotificationCenterOverlay",
                                  { tag: "panel-root" });
    // In QML these are methods of the root item, not free functions; bind them
    // the way the engine does, so notificationCenter.closeCenter() runs the
    // shipped body. Function declarations hoist, so this is safe here.
    notificationCenter.closeCenter = closeCenter;
    notificationCenter.dismissCenter = dismissCenter;
    notificationCenter.closeTopmostOverlay = closeTopmostOverlay;
    notificationCenter.releaseOverlayFocus = releaseOverlayFocus;
    notificationCenter.claimOverlayFocus = claimOverlayFocus;
    notificationCenter.focusFirst = focusFirst;
    // `opened` is one property: the file assigns it bare (a root-property
    // write) and reads it through notificationCenter.opened. One storage slot,
    // or the panel would never be open when focusFirst() asks.
    Object.defineProperty(notificationCenter, "opened", {
        get: function() { return opened; },
        set: function(value) { opened = value === true; }
    });
    host.add(notificationCenter);
    // The centre's own first tab stop, so opening has somewhere real to go.
    notificationCenter.add(new Item("canopyNotificationCloseButton",
                                    { tag: "panel-close", tab: true }));
    return { host: host, panel: notificationCenter };
}

function addDock(host, count) {
    var dock = new Item("canopyDock", { tag: "dock" });
    host.add(dock);
    var repeat = new Repeat("canopyDockTiles", count);
    dock.add(repeat);
    var tiles = [];
    for (var i = 0; i < count; ++i) {
        var tile = new Item("canopyDockTile",
                            { tag: "dock-tile-" + (i + 1), tab: true });
        repeat.add(tile);
        tiles.push(tile);
    }
    return tiles;
}

function report(name, extra) {
    var focus = Window.window.activeFocusItem;
    var out = {
        scenario: name,
        opened: opened,
        focus: focus ? focus.tag : null,
        previous: previousFocusItem ? previousFocusItem.tag : null,
        events: events.slice()
    };
    for (var key in (extra || {}))
        out[key] = extra[key];
    return out;
}
"""

CASES = r"""
var results = [];

// Escape returns focus to the dock tile that opened the centre.
(function() {
    var w = newWorld();
    var tiles = addDock(w.host, 2);
    Window.window.activeFocusItem = tiles[1];
    claimOverlayFocus();
    var focusAfterOpen = Window.window.activeFocusItem
        ? Window.window.activeFocusItem.tag : null;
    var openedAfterClaim = opened;
    pressEscape();
    results.push(report("escape-to-dock-opener",
                        { focusAfterOpen: focusAfterOpen,
                          openedAfterClaim: openedAfterClaim }));
})();

// Escape returns focus to an affordance that does not live in the dock.
(function() {
    var w = newWorld();
    var tray = new Item("canopyTrayButton", { tag: "tray-button", tab: true });
    w.host.add(tray);
    Window.window.activeFocusItem = tray;
    claimOverlayFocus();
    pressEscape();
    results.push(report("escape-to-opener-affordance"));
})();

// The pane holding the opener closed while the centre was open.
(function() {
    var w = newWorld();
    var tiles = addDock(w.host, 2);
    Window.window.activeFocusItem = tiles[1];
    claimOverlayFocus();
    tiles[1].visible = false;
    pressEscape();
    results.push(report("opener-gone-to-first-dock-tile",
                        { openerStillValid: validHandbackTarget(tiles[1]) }));
})();

// No opener was ever recorded: the centre was opened with nothing focused.
(function() {
    var w = newWorld();
    w.host.add(new Item("canopyWindowControl",
                        { tag: "hidden-control", tab: true, visible: false }));
    var menubar = new Item("canopyShellMenuBar", { tag: "menubar-root" });
    w.host.add(menubar);
    menubar.add(new Item("canopyShellMenuFile",
                         { tag: "menubar-file", tab: true }));
    // A tile-shaped decoy, later in traversal order, never found by name.
    w.host.add(new Item("canopyDockTile", { tag: "decoy-tile", tab: true }));
    claimOverlayFocus();
    var openerRecorded = previousFocusItem !== null;
    pressEscape();
    results.push(report("no-opener-to-shell",
                        { openerRecorded: openerRecorded }));
})();

// A stale close arrives after the user has already moved on.
(function() {
    var w = newWorld();
    var tiles = addDock(w.host, 2);
    var elsewhere = new Item("canopyWindowControl",
                             { tag: "user-moved-control", tab: true });
    w.host.add(elsewhere);
    Window.window.activeFocusItem = tiles[0];
    claimOverlayFocus();
    pressEscape();
    Window.window.activeFocusItem = elsewhere;
    notificationCenter.dismissCenter();
    results.push(report("stale-close-keeps-user-focus"));
})();

// Another overlay opened above the centre and took the user's focus.
(function() {
    var w = newWorld();
    var tiles = addDock(w.host, 2);
    Window.window.activeFocusItem = tiles[0];
    claimOverlayFocus();
    var settings = new Item("canopySettingsPanel", { tag: "settings-panel" });
    settings.opened = true;
    w.host.add(settings);
    localOverlayFocusStack.meta["settings"] = { priority: 4, open: true };
    localOverlayFocusStack.handlers["settings"] = function() {};
    localOverlayFocusStack.owner = "settings";
    var openerStillValid = validHandbackTarget(tiles[0]);
    localOverlayFocusStack.handlers["notifications"]();
    results.push(report("peer-above-keeps-its-focus",
                        { openerStillValid: openerStillValid }));
})();

console.log(JSON.stringify(results));
"""


def js_function(source: str, name: str) -> str:
    """One top-level QML function, declaration to its four-space close."""
    lines = source.replace("\r\n", "\n").split("\n")
    starts = [index for index, line in enumerate(lines)
              if line.startswith("    function " + name + "(")]
    if len(starts) != 1:
        raise AssertionError("%s found %d times" % (name, len(starts)))
    block = [lines[starts[0]]]
    for line in lines[starts[0] + 1:]:
        block.append(line)
        if line == "    }":
            return "\n".join(block)
    raise AssertionError("unterminated function " + name)


def escape_precedence(source: str) -> int:
    """The Escape rank the panel registers, read rather than re-declared."""
    match = re.search(r"readonly property int escapePrecedence:\s*(\d+)",
                      source)
    if not match:
        raise AssertionError("the panel no longer declares escapePrecedence")
    return int(match.group(1))


def escape_expression(source: str) -> str:
    """The expression the panel's Escape binding actually runs."""
    found = re.findall(r"Keys\.onEscapePressed:\s*([^\n]+)", source)
    if len(found) != 1:
        raise AssertionError("Escape binding found %d times" % len(found))
    expression = found[0].strip()
    if expression != "notificationCenter.closeCenter()":
        raise AssertionError(
            "the Escape binding is no longer a direct closeCenter() call: %r; "
            "this harness executes that expression and must be updated"
            % expression)
    return expression


def harness_program(source: str) -> str:
    """The whole node program for one QML text."""
    parts = [PRELUDE, "var escapePrecedence = %d;"
             % escape_precedence(source)]
    parts.extend(js_function(source, name) for name in HARNESS_FUNCTIONS)
    parts.append("function pressEscape() {\n    %s;\n}"
                 % escape_expression(source))
    parts.append(CASES)
    return "\n\n".join(parts) + "\n"


def run_dismissal_scenarios(source: str = QML) -> list[dict]:
    """Execute the shipped close path for the six modelled scenes."""
    node = shutil.which("node")
    if node is None:
        return []
    with tempfile.TemporaryDirectory() as root:
        script = Path(root) / "notification_dismissal.js"
        script.write_text(harness_program(source), encoding="utf-8")
        completed = run_required(
            [node, str(script)], 60,
            label="node NotificationCenter dismissal harness")
    if completed.returncode != 0:
        raise AssertionError("node refused the QML dismissal functions: "
                             + (completed.stderr or "").strip()[:600])
    return json.loads(completed.stdout)


def cut_block(source: str, start_marker: str) -> str:
    """Remove the brace-balanced block that begins with ``start_marker``."""
    index = source.index(start_marker)
    brace = source.index("{", index)
    depth = 0
    for position in range(brace, len(source)):
        if source[position] == "{":
            depth += 1
        elif source[position] == "}":
            depth -= 1
            if depth == 0:
                end = position + 1
                while end < len(source) and source[end] in " \t":
                    end += 1
                if end < len(source) and source[end] == "\n":
                    end += 1
                return source[:index] + source[end:]
    raise AssertionError("unbalanced block after " + start_marker)


@unittest.skipUnless(shutil.which("node"),
                     "node is not installed; the shipped close path was not "
                     "executed on this machine")
class DismissalHandbackTests(unittest.TestCase):
    """The four dismissal paths, observed on the shipped functions."""

    @classmethod
    def setUpClass(cls):
        cls.results = {entry["scenario"]: entry
                       for entry in run_dismissal_scenarios()}

    def scenario(self, name: str) -> dict:
        self.assertIn(name, self.results)
        return self.results[name]

    def test_escape_closes_the_centre_and_returns_focus_to_the_opener(self):
        result = self.scenario("escape-to-dock-opener")
        self.assertTrue(result["openedAfterClaim"],
                        "the scene must actually open the centre")
        self.assertEqual(result["focusAfterOpen"], "panel-close",
                         "opening must have taken focus into the panel, or "
                         "the handback proves nothing")
        self.assertFalse(result["opened"], "Escape must close the centre")
        self.assertEqual(result["focus"], "dock-tile-2",
                         "focus must return to the tile that opened it, "
                         "not the dock's first tile")
        self.assertEqual(
            result["events"],
            ["open|notifications|",
             "close|notifications|topmost",
             "focus|notifications|dock"])
        self.assertIsNone(result["previous"],
                          "the handback must clear the remembered opener")

    def test_escape_returns_focus_to_a_non_dock_affordance_as_opener(self):
        result = self.scenario("escape-to-opener-affordance")
        self.assertFalse(result["opened"])
        self.assertEqual(result["focus"], "tray-button")
        self.assertEqual(result["events"][-1], "focus|notifications|opener",
                         "an opener outside the dock is \"opener\"")

    def test_a_gone_opener_hands_focus_to_the_dock_first_tile(self):
        result = self.scenario("opener-gone-to-first-dock-tile")
        self.assertFalse(result["openerStillValid"],
                         "the scene must hold an opener that is no longer a "
                         "valid handback target, or the path is not exercised")
        self.assertEqual(result["focus"], "dock-tile-1",
                         "with the opener gone, the next documented target is "
                         "the dock's own first repeated entry")
        self.assertEqual(result["events"][-1], "focus|notifications|dock")
        self.assertIsNone(result["previous"])

    def test_no_recorded_opener_hands_focus_to_the_shell_tab_stop(self):
        result = self.scenario("no-opener-to-shell")
        self.assertFalse(result["openerRecorded"],
                         "the scene must open the centre with nothing focused")
        self.assertEqual(result["focus"], "menubar-file",
                         "with no opener ever recorded the first shell tab "
                         "stop outside the panel takes focus")
        self.assertEqual(result["events"][-1], "focus|notifications|shell")
        self.assertNotEqual(result["focus"], "decoy-tile",
                            "a tile-shaped name must not be searched for")
        self.assertNotEqual(result["focus"], "panel-root")

    def test_a_stale_second_close_does_not_steal_the_users_focus(self):
        result = self.scenario("stale-close-keeps-user-focus")
        self.assertEqual(result["focus"], "user-moved-control",
                         "a close that arrives after the user moved must not "
                         "pull focus back")
        self.assertEqual(
            result["events"],
            ["open|notifications|",
             "close|notifications|topmost",
             "focus|notifications|dock"],
            "the stale close must add no event and move no focus")

    def test_a_peer_above_the_centre_keeps_the_focus_the_user_moved_to(self):
        result = self.scenario("peer-above-keeps-its-focus")
        self.assertTrue(result["openerStillValid"],
                        "the opener is still live here, so only the beneath "
                        "step can explain the peer keeping focus")
        self.assertEqual(result["focus"], "settings-panel")
        self.assertEqual(
            result["events"],
            ["open|notifications|",
             "close|notifications|peer",
             "focus|notifications|settings"])


class HandbackSensitivityTests(unittest.TestCase):
    """Each handback step is load-bearing: drop it and the target flips."""

    def outcomes(self, source: str) -> dict[str, dict]:
        if shutil.which("node") is None:
            self.skipTest("node is not installed; the mutations were not run")
        self.assertNotEqual(source, QML, "the mutation did not change the QML")
        return {entry["scenario"]: entry
                for entry in run_dismissal_scenarios(source)}

    def test_dropping_the_opener_step_falls_through_to_the_first_tile(self):
        mutated = cut_block(QML, OPENER_BRANCH)
        outcomes = self.outcomes(mutated)
        self.assertEqual(outcomes["escape-to-dock-opener"]["focus"],
                         "dock-tile-1")
        self.assertEqual(outcomes["escape-to-dock-opener"]["events"][-1],
                         "focus|notifications|dock")

    def test_accepting_a_dead_opener_hands_focus_to_nothing_visible(self):
        mutated = QML.replace(OPENER_BRANCH, "if (previousFocusItem) {", 1)
        outcomes = self.outcomes(mutated)
        self.assertEqual(outcomes["opener-gone-to-first-dock-tile"]["focus"],
                         "dock-tile-2",
                         "without the liveness check it lands on the "
                         "opener that is gone")
        # The live-opener path is unchanged, so the mutation is targeted.
        self.assertEqual(outcomes["escape-to-dock-opener"]["focus"],
                         "dock-tile-2")

    def test_dropping_the_beneath_step_steals_the_peer_focus(self):
        mutated = cut_block(QML, 'if (beneath !== "") {')
        outcomes = self.outcomes(mutated)
        self.assertEqual(outcomes["peer-above-keeps-its-focus"]["focus"],
                         "dock-tile-1")

    def test_dropping_the_shell_step_leaves_focus_on_the_hidden_panel(self):
        mutated = cut_block(QML, "if (shell) {")
        outcomes = self.outcomes(mutated)
        result = outcomes["no-opener-to-shell"]
        self.assertEqual(result["focus"], "panel-close",
                         "with no shell step the last resort focuses nothing")
        self.assertEqual(result["events"][-1], "focus|notifications|none")


if __name__ == "__main__":
    unittest.main()
