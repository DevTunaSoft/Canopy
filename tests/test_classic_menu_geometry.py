"""Offline pin for the Classic menu-bar popup placement rule.

The placement arithmetic ships as plain JavaScript inside
``ShellMenuPopupSet.qml`` (between the ``canopy-menu-geometry`` markers).
This test extracts that function verbatim and evaluates it with a JavaScript
engine, so the real rule - not a re-implementation of it - is exercised
without Qt, a display, a window manager or a compiled binary.

The rule: a popup opens with its left edge under the left edge of the button
that owns it and its top edge at the menu bar's bottom edge. It is clamped
inside the screen on all four edges; near the right edge the clamp slides it
left, near the bottom it flips above the button, and a popup taller or wider
than the screen is pinned to the screen's leading edge.

A JS engine (node) is the only external dependency. Where none exists the
arithmetic tests are skipped and the source contracts below still run.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from tests.qt_toolchain_support import node_engine
except ImportError:
    from qt_toolchain_support import node_engine


try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
BAR = (CLASSIC / "ShellMenuBar.qml").read_text(encoding="utf-8")
POPUPS = (CLASSIC / "ShellMenuPopupSet.qml").read_text(encoding="utf-8")
MAIN = (CLASSIC / "Main.qml").read_text(encoding="utf-8")

BEGIN = "// --- canopy-menu-geometry:begin ---"
END = "// --- canopy-menu-geometry:end ---"
MENU_NAMES = ("File", "Edit", "View", "Go", "Window", "Help")
ACTION_OBJECT_NAMES = (
    "canopyMenuFileOpen", "canopyMenuFileClose", "canopyMenuFileHome",
    "canopyMenuEditFind", "canopyMenuEditClear",
    "canopyMenuViewToggle", "canopyMenuViewFocusSearch", "canopyMenuViewPath",
    "canopyMenuGoBack", "canopyMenuGoUp", "canopyMenuGoHome",
    "canopyMenuWindowFiles", "canopyMenuWindowClose",
    "canopyMenuHelpApplications", "canopyMenuHelpAbout",
)

HARNESS = r"""
const chunks = [];
process.stdin.on("data", (chunk) => chunks.push(chunk));
process.stdin.on("end", () => {
  const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  const make = new Function(payload.rule + "\nreturn menuPopupPosition;");
  const place = make();
  const out = payload.cases.map((item) => place(item.anchor, item.size, item.screen));
  process.stdout.write(JSON.stringify(out));
});
"""


def extract_rule() -> str:
    if BEGIN not in POPUPS or END not in POPUPS:
        raise AssertionError("ShellMenuPopupSet.qml lost its geometry markers")
    body = POPUPS.split(BEGIN, 1)[1].split(END, 1)[0]
    if "function menuPopupPosition(" not in body:
        raise AssertionError("marked block does not define menuPopupPosition")
    return body.strip()


def place_all(cases: list[dict], rule: str | None = None) -> list[dict]:
    """Run the shipped rule over every case in one engine process."""
    engine = node_engine()
    if engine is None:
        raise unittest.SkipTest("no JavaScript engine (node) available")
    payload = {"rule": rule if rule is not None else extract_rule(), "cases": cases}
    with tempfile.TemporaryDirectory() as scratch:
        harness = Path(scratch) / "menu_geometry_harness.js"
        harness.write_text(HARNESS, encoding="utf-8")
        result = run_required(
            [engine, str(harness)],
            60,
            input=json.dumps(payload),
            label="node menu geometry harness",
            )
    if result.returncode != 0:
        raise AssertionError("JS engine failed: " + result.stderr.strip()[:400])
    return json.loads(result.stdout)


def case(anchor, size, screen):
    return {
        "anchor": {"x": anchor[0], "y": anchor[1], "width": anchor[2], "height": anchor[3]},
        "size": {"width": size[0], "height": size[1]},
        "screen": {"x": screen[0], "y": screen[1], "width": screen[2], "height": screen[3]},
    }


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


def forbid_each(case, container, needles):
    """Assert no needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertNotIn(needle, container)


class MenuPopupPlacementRule(unittest.TestCase):
    """Arithmetic of the shipped rule, evaluated offscreen."""

    def test_popup_opens_under_its_own_button(self):
        # File button 36 px wide at x=117 in the 1200 px window; the bar is
        # 30 px tall, so the popup's top edge is y=30 and its left is 117.
        result = place_all([case((117, 0, 36, 30), (152, 55), (0, 0, 1200, 750))])
        self.assertEqual(result[0], {"x": 117, "y": 30})

    def test_two_buttons_get_two_different_origins(self):
        # Go sits further right than File; neither may collapse to (0, 0).
        results = place_all([
            case((117, 0, 36, 30), (152, 55), (0, 0, 1200, 750)),
            case((471, 0, 31, 30), (152, 55), (0, 0, 1200, 750)),
        ])
        self.assertEqual([item["x"] for item in results], [117, 471])
        self.assertNotEqual(results[0], {"x": 0, "y": 0})
        self.assertNotEqual(results[1], {"x": 0, "y": 0})

    def test_popup_near_the_right_edge_is_clamped_on_screen(self):
        # 1100 + 152 would end at 1252; the clamp puts the right edge at 1198.
        result = place_all([case((1100, 0, 60, 30), (152, 55), (0, 0, 1200, 750))])
        self.assertEqual(result[0]["x"], 1200 - 2 - 152)
        self.assertLessEqual(result[0]["x"] + 152, 1200)

    def test_popup_that_fits_keeps_the_button_edge(self):
        result = place_all([case((800, 0, 60, 30), (152, 55), (0, 0, 1200, 750))])
        self.assertEqual(result[0], {"x": 800, "y": 30})

    def test_popup_taller_than_the_screen_is_pinned_to_the_top(self):
        result = place_all([case((117, 0, 36, 30), (152, 900), (0, 0, 1200, 750))])
        self.assertEqual(result[0]["y"], 2)
        self.assertGreaterEqual(result[0]["y"], 0)

    def test_popup_wider_than_the_screen_is_pinned_to_the_left(self):
        result = place_all([case((117, 0, 36, 30), (2000, 55), (0, 0, 1200, 750))])
        self.assertEqual(result[0]["x"], 2)

    def test_popup_flips_above_the_button_when_the_bottom_is_crowded(self):
        # Bottom edge 730 with a 200 px popup: above = 500, still on screen.
        result = place_all([case((117, 700, 36, 30), (152, 200), (0, 0, 1200, 750))])
        self.assertEqual(result[0]["y"], 500)

    def test_popup_with_no_room_above_stays_on_the_bottom_edge(self):
        # 100 - 700 is off the top, so the popup's bottom sits at 748 instead.
        result = place_all([case((117, 100, 36, 30), (152, 700), (0, 0, 1200, 750))])
        self.assertEqual(result[0]["y"], 748 - 700)

    def test_window_offset_screen_is_honoured(self):
        # An application window at (360, 152) on a 1920x1080 screen: the same
        # local rectangle must not shift toward either screen edge.
        result = place_all([
            case((117, 0, 36, 30), (152, 55), (-360, -152, 1920, 1080)),
            case((1500, 0, 60, 30), (152, 55), (-360, -152, 1920, 1080)),
        ])
        self.assertEqual(result[0], {"x": 117, "y": 30})
        # Right edge of that screen is at local x=1558, less the 152 px popup.
        self.assertEqual(result[1]["x"], 1558 - 152)

    def test_right_edge_clamp_is_load_bearing(self):
        rules = extract_rule()
        mutated = rules.replace("x = right - popupSize.width", "x = anchorRect.x", 1)
        self.assertNotEqual(mutated, rules, "clamp mutation did not apply")
        result = place_all(
            [case((1100, 0, 60, 30), (152, 55), (0, 0, 1200, 750))], rule=mutated)
        self.assertGreater(result[0]["x"] + 152, 1200)

    def test_top_clamp_is_load_bearing(self):
        rules = extract_rule()
        mutated = rules.replace("if (y < top)", "if (false)", 1)
        self.assertNotEqual(mutated, rules, "top clamp mutation did not apply")
        result = place_all(
            [case((117, 0, 36, 30), (152, 900), (0, 0, 1200, 750))], rule=mutated)
        self.assertLess(result[0]["y"], 0)

    def test_rule_is_pure_and_has_no_qt_types(self):
        rules = extract_rule()
        for token in ("Qt.", "parent", "mapTo", "Screen", "width:", "height:"):
            with self.subTest(token=token):
                self.assertNotIn(token, rules)
        self.assertIn("return { x: Math.round(x), y: Math.round(y) }", rules)


class MenuAnchoringWiring(unittest.TestCase):
    """Source contracts: the UI hands every popup its own button."""

    def test_each_bar_proxy_passes_its_own_name_and_anchor(self):
        for name in MENU_NAMES:
            with self.subTest(menu=name):
                self.assertIn('function open() { return shellMenus.openOwnedMenu("%s", anchorItem) }'
                              % name, BAR)
                self.assertIn("property var anchorItem: null", BAR)
        require_each(self, BAR, (
            "function openOwnedMenu(name, anchor)",
            'return menusLoader.item.openMenuAt(name, anchor)',
        ))
        self.assertEqual(BAR.count('shellMenus.openOwnedMenu("'), len(MENU_NAMES))

    def test_main_binds_each_button_to_its_menu(self):
        require_each(self, MAIN, (
            "property: \"anchorItem\"", "value: topMenuButton",
            'readonly property var actionMenu: shellMenus.menuFor(modelData)',
            "onClicked: actionMenu.open()",
        ))
        # The existing call contract stays untouched.

    def test_popup_opens_at_the_computed_position(self):
        open_body = POPUPS.split("function openMenuAt(", 1)[1]
        require_each(self, open_body, (
            "menu.popup(space, Qt.point(position.x, position.y))",
            "menuPopupPosition(anchor, size, screen)",
            "let position = menuPopupPosition(anchor, size, screen)",
            "position = menuPopupPosition(anchor, settled, screen)",
            "menu.x = position.x", "menu.y = position.y",
        ))
        # Opening creates the popup's content, so the real size can arrive
        # only after the first position; the rule is re-applied with it.
        self.assertLess(open_body.index("menu.popup("),
                        open_body.index("const settled = menuPopupSize(menu)"))

    def test_popup_size_comes_from_item_metrics(self):
        # Menu.implicitWidth is not populated until the popup window is laid
        # out, which is too late to clamp against a screen edge.
        self.assertIn("function menuPopupSize(menu)", POPUPS)
        size_body = POPUPS.split("function menuPopupSize(", 1)[1].split("\n    }", 1)[0]
        require_each(self, size_body, (
            "menu.itemAt(i)", "entry.implicitWidth", "entry.implicitHeight",
            "2 * menu.padding",
        ))

    def test_anchor_column_reaches_the_menu_bar_edge(self):
        # The button is vertically centred in the 32 px bar; the popup must
        # start at the bar's bottom, not 3 px inside it.
        require_each(self, POPUPS, (
            "const rowBottom = row ? row.mapToItem(space, 0, row.height).y",
            "height: Math.max(anchorItem.height, rowBottom - origin.y)",
        ))

    def test_bar_closes_the_other_popup_before_opening(self):
        require_each(self, POPUPS, ("if (popups[i] !== menu && popups[i].visible)", "popups[i].close()"))

    def test_button_metrics_derive_from_the_rendered_label(self):
        self.assertIn(
            "Layout.preferredWidth: menuLabel.implicitWidth + 2 * root.menuButtonGutter", MAIN)
        self.assertIn(
            "Layout.preferredHeight: menuLabel.implicitHeight + 2 * root.menuButtonGutter", MAIN)
        require_each(self, MAIN, (
            "readonly property int menuButtonGutter: 6",
            "leftPadding: root.menuButtonGutter", "rightPadding: root.menuButtonGutter",
        ))
        # The old fixed-size button is gone.
        forbid_each(self, MAIN, ("Layout.preferredHeight: 27", "padding: 6"))

    def test_files_entry_is_not_an_inert_label(self):
        self.assertNotIn('text: "Files"', MAIN)
        self.assertIn('model: ["File", "Edit", "View", "Go", "Window", "Help"]', MAIN)
        # Removing "Files" must not invent a seventh menu.
        self.assertEqual(POPUPS.count("component PremiumMenu: Menu {"), 1)
        self.assertEqual(POPUPS.count("PremiumMenu {"), 6)

    def test_every_menu_item_and_enabled_state_is_preserved(self):
        self.assertEqual(POPUPS.count("PremiumMenuItem {"), 15)
        self.assertEqual(POPUPS.count("MenuRule {}"), 4)
        for name in ACTION_OBJECT_NAMES:
            with self.subTest(objectName=name):
                self.assertIn('objectName: "%s"' % name, POPUPS)
        for binding in (
            "enabled: shellMenus.filesWindow && shellMenus.filesWindow.visible",
            "enabled: shellMenus.filesWindow && shellMenus.filesWindow.canGoBack",
            "enabled: shellMenus.filesWindow && shellMenus.filesWindow.canGoUp",
            "enabled: false\n            text: shellMenus.filesWindow",
        ):
            with self.subTest(binding=binding):
                self.assertIn(binding.replace("\n", "\n"), POPUPS.replace("\r\n", "\n"))

    def test_tooltip_is_dismissed_as_a_popup_opens(self):
        require_each(self, BAR, ("ToolTip.toolTip.hide()", "function dismissToolTip()"))
        helper = BAR.split("function openOwnedMenu(", 1)[1]
        self.assertLess(helper.index("        dismissToolTip()"),
                        helper.index("openMenuAt(name, anchor)"))
        self.assertIn("if (appLauncher.visible)\n                shellMenus.dismissToolTip()", MAIN)


if __name__ == "__main__":
    unittest.main()
