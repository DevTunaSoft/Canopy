"""Regression pin for the Classic top-bar menu click path.

Two independent defects made a real click a silent no-op on the deferred
popup loader:

1. ``ShellMenuBar.openOwnedMenu()`` asked the loader for its item and gave up
   when the item was not there yet. Nothing replayed the click, so the first
   click after start - and any click during loading - was dropped.
2. ``ShellMenuPopupSet.menuPopupSize()`` skipped entries whose ``visible`` was
   false. A ``Menu`` hides every entry until the popup is mapped, so the very
   first measurement returned zero for all entries and the popup was opened
   two pixels wide: the button highlighted, a sliver appeared, and the menu
   read as "does not open".

The size function ships as plain JavaScript and is evaluated here with a
JavaScript engine against the pre-open item metrics measured in the guest
(File menu: items 180.8/180.3/198/174.6 px wide, all ``visible: false``,
``menu.implicitWidth`` 2, ``menu.padding`` 1). A source gate pins the
load-then-open ordering that the runtime measurement cannot see.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
BAR = (CLASSIC / "ShellMenuBar.qml").read_text(encoding="utf-8")
POPUPS = (CLASSIC / "ShellMenuPopupSet.qml").read_text(encoding="utf-8")
MAIN = (CLASSIC / "Main.qml").read_text(encoding="utf-8")
MENU_NAMES = ("File", "Edit", "View", "Go", "Window", "Help")

HARNESS = r"""
const chunks = [];
process.stdin.on("data", (chunk) => chunks.push(chunk));
process.stdin.on("end", () => {
  const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  const make = new Function(payload.rule + "\nreturn menuPopupSize;");
  const measure = make();
  const menus = payload.menus.map((menu) => ({
    count: menu.items.length,
    padding: menu.padding,
    implicitWidth: menu.implicitWidth,
    implicitHeight: menu.implicitHeight,
    itemAt: (index) => menu.items[index],
  }));
  process.stdout.write(JSON.stringify(menus.map(measure)));
});
"""


def engine_path() -> str | None:
    for name in ("node", "nodejs"):
        found = shutil.which(name)
        if found:
            return found
    return None


def extract_size_rule() -> str:
    if "function menuPopupSize(menu) {" not in POPUPS:
        raise AssertionError("ShellMenuPopupSet.qml lost menuPopupSize()")
    body = POPUPS.split("function menuPopupSize(menu) {", 1)[1].split("\n    }", 1)[0]
    return "function menuPopupSize(menu) {" + body + "\n    }"


def measure(menus: list[dict]) -> list[dict]:
    engine = engine_path()
    if engine is None:
        raise unittest.SkipTest("no JavaScript engine (node) available")
    payload = {"rule": extract_size_rule(), "menus": menus}
    with tempfile.TemporaryDirectory() as scratch:
        harness = Path(scratch) / "menu_size_harness.js"
        harness.write_text(HARNESS, encoding="utf-8")
        result = run_required(
            [engine, str(harness)],
            60,
            input=json.dumps(payload),
            label="node menu size harness",
            )
    if result.returncode != 0:
        raise AssertionError("JS engine failed: " + result.stderr.strip()[:400])
    return json.loads(result.stdout)


def measured_menu(visible: bool) -> dict:
    # Metrics captured from the real File menu immediately before open().
    return {
        "padding": 1,
        "implicitWidth": 2,
        "implicitHeight": 101,
        "items": [
            {"text": "Open Files", "visible": visible, "implicitWidth": 180.828125, "implicitHeight": 32},
            {"text": "Close Files", "visible": visible, "implicitWidth": 180.296875, "implicitHeight": 32},
            {"text": "separator", "visible": visible, "implicitWidth": 198, "implicitHeight": 3},
            {"text": "Go Home", "visible": visible, "implicitWidth": 174.640625, "implicitHeight": 32},
        ],
    }


class PopupSizeBeforeFirstOpen(unittest.TestCase):
    """The shipped size rule must survive the pre-open hidden-entry state."""

    def test_hidden_entries_still_measure_the_real_width(self):
        # Regression: this returned 2 px (the frame only) before the fix.
        size = measure([measured_menu(visible=False)])[0]
        self.assertGreater(size["width"], 100)
        self.assertEqual(size["width"], 198 + 2 * 1)
        self.assertEqual(size["height"], 32 + 32 + 3 + 32 + 2 * 1)

    def test_visible_and_hidden_entries_measure_identically(self):
        hidden = measure([measured_menu(visible=False)])[0]
        shown = measure([measured_menu(visible=True)])[0]
        self.assertEqual(hidden, shown)

    def test_empty_menu_falls_back_to_the_menu_metrics(self):
        size = measure([{"padding": 1, "implicitWidth": 2, "implicitHeight": 101, "items": []}])[0]
        self.assertEqual(size, {"width": 2, "height": 101})

    def test_size_rule_does_not_gate_on_item_visibility(self):
        rule = extract_size_rule()
        self.assertIn("entry.implicitWidth", rule)
        self.assertIn("entry.implicitHeight", rule)
        self.assertNotIn("entry.visible", rule)


class LoadThenOpenOrdering(unittest.TestCase):
    """Source contracts for queueing a click that arrives during loading."""

    def test_click_during_loading_is_queued_not_dropped(self):
        helper = BAR.split("function openOwnedMenu(", 1)[1].split("\n    }", 1)[0]
        self.assertIn('pendingMenuRequest = { "name": name, "anchor": anchor }', helper)
        # The request is stored before the loader is activated, so onLoaded
        # can never miss it.
        self.assertLess(helper.index("pendingMenuRequest ="),
                        helper.index("menusLoader.active = true"))
        self.assertIn("if (!menusLoader.item) {", helper)
        self.assertNotIn("return false\n        }\n        dismissToolTip()", helper)

    def test_loaded_loader_replays_the_queued_request(self):
        self.assertIn("property var pendingMenuRequest: null", BAR)
        loaded = BAR.split("onLoaded: {", 1)[1].split("\n        }", 1)[0]
        self.assertIn("if (pendingMenuRequest !== null) {", loaded)
        self.assertIn("Qt.callLater(function() {", loaded)
        self.assertIn("menusLoader.item.openMenuAt(pending.name, pending.anchor)", loaded)

    def test_a_ready_loader_opens_immediately_and_clears_the_queue(self):
        helper = BAR.split("function openOwnedMenu(", 1)[1].split("\n    }", 1)[0]
        self.assertIn("pendingMenuRequest = null", helper)
        self.assertLess(helper.index("pendingMenuRequest = null"),
                        helper.index("menusLoader.item.openMenuAt(name, anchor)"))
        # The pre-existing tooltip rule still runs before the popup opens.
        self.assertLess(helper.index("dismissToolTip()"),
                        helper.index("menusLoader.item.openMenuAt(name, anchor)"))

    def test_every_proxy_still_supplies_its_own_anchor(self):
        self.assertEqual(BAR.count('shellMenus.openOwnedMenu("'), len(MENU_NAMES))
        for name in MENU_NAMES:
            with self.subTest(menu=name):
                self.assertIn('shellMenus.openOwnedMenu("%s", anchorItem)' % name, BAR)
        self.assertIn('property: "anchorItem"', MAIN)
        self.assertIn("value: topMenuButton", MAIN)
        self.assertIn("onClicked: actionMenu.open()", MAIN)

    def test_first_painted_frame_gets_the_measured_width(self):
        open_body = POPUPS.split("function openMenuAt(", 1)[1]
        self.assertIn("let size = menuPopupSize(menu)", open_body)
        # Width is the dimension a Menu leaves at its frame until layout.
        self.assertLess(open_body.index("menu.width = size.width"),
                        open_body.index("menu.popup("))
        # A disclosure line's height needs that width first, so it settles
        # on the next event-loop turn, still before the popup is painted.
        self.assertIn("Qt.callLater(function() {", open_body)
        self.assertGreater(open_body.index("menu.height = settled.height"),
                           open_body.index("menu.popup("))
        self.assertIn("if (!menu.visible)", open_body)
        self.assertIn("menu.popup(space, Qt.point(position.x, position.y))", open_body)
        self.assertIn("let position = menuPopupPosition(anchor, size, screen)", open_body)


if __name__ == "__main__":
    unittest.main()
