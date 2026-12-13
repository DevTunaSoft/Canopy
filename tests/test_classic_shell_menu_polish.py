"""Source contracts for the Classic shell-menu presentation polish.

These are deterministic text-level checks over the two owned QML documents.
They keep the six approved menus, their actions and the explicit filesPreview
interface intact while proving that typography, spacing, hover/pressed/focus
states and disabled disclosure come only from existing Theme tokens.
"""
import re
import unittest
from pathlib import Path
from tests.subtest_tables_support import assert_rows

ROOT = Path(__file__).resolve().parents[1]
BAR = (ROOT / "prototype" / "classic" / "ShellMenuBar.qml").read_text(encoding="utf-8")
POPUP = (ROOT / "prototype" / "classic" / "ShellMenuPopupSet.qml").read_text(encoding="utf-8")
THEME = (ROOT / "prototype" / "classic" / "Theme.qml").read_text(encoding="utf-8")
SOURCES = (BAR, POPUP)

TOKEN_RE = re.compile(r"readonly property (?:color|int|real|bool|string)\s+(\w+)\s*:")
HEX_RE = re.compile(r'"#[0-9a-fA-F]{3,8}"')
GEOMETRY_RE = re.compile(r"(?m)^\s*(?:width|height):")

MENU_NAMES = ("File", "Edit", "View", "Go", "Window", "Help")
ACTION_OBJECT_NAMES = (
    "canopyMenuFileOpen", "canopyMenuFileClose", "canopyMenuFileHome",
    "canopyMenuEditFind", "canopyMenuEditClear",
    "canopyMenuViewToggle", "canopyMenuViewFocusSearch", "canopyMenuViewPath",
    "canopyMenuGoBack", "canopyMenuGoUp", "canopyMenuGoHome",
    "canopyMenuWindowFiles", "canopyMenuWindowClose",
    "canopyMenuHelpApplications", "canopyMenuHelpAbout",
)


class ClassicShellMenuPolishContracts(unittest.TestCase):
    def test_bar_supplies_existing_theme_to_deferred_popup(self):
        assert_rows(self, (
            ("'objectName: 'canopyShellMenuBar''", self.assertIn, lambda: 'objectName: "canopyShellMenuBar"', lambda: BAR),
            ("'Theme { id: menuTheme }'", self.assertIn, lambda: 'Theme { id: menuTheme }', lambda: BAR),
            ("'menusLoader.item.menuPaletteSource = Qt.bi...", self.assertIn, lambda: 'menusLoader.item.menuPaletteSource = Qt.binding(function() { return menuTheme })', lambda: BAR),
            ("'menusLoader.item.presentation'", self.assertIn, lambda: 'menusLoader.item.presentation', lambda: BAR),
            ("'readonly property var menuPresentation:'", self.assertIn, lambda: 'readonly property var menuPresentation:', lambda: BAR),
            ("'property var menuPaletteSource: null'", self.assertIn, lambda: 'property var menuPaletteSource: null', lambda: POPUP),
            ("'Theme { id: fallbackPalette }'", self.assertIn, lambda: 'Theme { id: fallbackPalette }', lambda: POPUP),
            ("'readonly property var effectivePalette: me...", self.assertIn, lambda: 'readonly property var effectivePalette: menuPaletteSource || fallbackPalette', lambda: POPUP),
            ("'readonly property var presentation: menuPr...", self.assertIn, lambda: 'readonly property var presentation: menuPresentation', lambda: POPUP),
        ))
        # The explicit filesPreview bridge and signals are untouched.
        for text in ("property var filesWindow: null",
                     'property string homePath: "Home"',
                     "signal showLauncherRequested()",
                     "signal aboutRequested()"):
            with self.subTest(text=text):
                self.assertTrue(all(text in source for source in SOURCES))
        self.assertIn('source: "ShellMenuPopupSet.qml"', BAR)
        self.assertIn("active: false", BAR)

    def test_presentation_references_only_existing_theme_tokens(self):
        available = set(TOKEN_RE.findall(THEME))
        referenced = set(re.findall(r"shellMenus\.effectivePalette\.(\w+)", POPUP))
        self.assertTrue(referenced)
        self.assertLessEqual(referenced, available)
        for token in ("foreground", "muted", "accent", "tile", "tileHover", "dockBorder", "cornerRadius"):
            with self.subTest(token=token):
                self.assertIn(token, referenced)
        for source in SOURCES:
            self.assertIsNone(HEX_RE.search(source))
        self.assertIn("pragma ComponentBehavior: Bound", POPUP)

    def test_typography_and_spacing_are_one_contract_for_all_actions(self):
        for declaration in (
            "readonly property int leftPadding: 18",
            "readonly property int rightPadding: 18",
            "readonly property int topPadding: 7",
            "readonly property int bottomPadding: 7",
            "readonly property int labelPixelSize: 13",
            "readonly property int labelWeight: Font.Medium",
            "readonly property real disabledOpacity: 0.55",
        ):
            with self.subTest(declaration=declaration):
                self.assertIn(declaration, POPUP)
        for binding in (
            "leftPadding: menuPresentation.leftPadding",
            "rightPadding: menuPresentation.rightPadding",
            "topPadding: menuPresentation.topPadding",
            "bottomPadding: menuPresentation.bottomPadding",
            "font.pixelSize: menuPresentation.labelPixelSize",
            "font.weight: menuPresentation.labelWeight",
        ):
            with self.subTest(binding=binding):
                self.assertIn(binding, POPUP)
        # The approved source gate reads these literal markers from the same
        # contract object; no cramped padding value may be reintroduced.
        for marker in ("leftPadding: 18", "rightPadding: 18",
                       "topPadding: 7", "bottomPadding: 7",
                       "// font.pixelSize: 13", "// font.weight: Font.Medium"):
            with self.subTest(marker=marker):
                self.assertEqual(POPUP.count(marker), 1)
        for stale in ("leftPadding: 8", "rightPadding: 8", "topPadding: 5"):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, POPUP)
        assert_rows(self, (
            ("POPUP.count('component PremiumMenuItem: Men...", self.assertEqual, lambda: POPUP.count('component PremiumMenuItem: MenuItem {'), lambda: 1),
            ("POPUP.count('PremiumMenuItem {')", self.assertEqual, lambda: POPUP.count('PremiumMenuItem {'), lambda: 15),
            ("POPUP.count('component PremiumMenu: Menu {')", self.assertEqual, lambda: POPUP.count('component PremiumMenu: Menu {'), lambda: 1),
            ("POPUP.count('PremiumMenu {')", self.assertEqual, lambda: POPUP.count('PremiumMenu {'), lambda: 6),
            ("POPUP.count('MenuRule {}')", self.assertEqual, lambda: POPUP.count('MenuRule {}'), lambda: 4),
            ("'PremiumSeparator'", self.assertNotIn, lambda: 'PremiumSeparator', lambda: POPUP),
        ))

    def test_hover_pressed_focus_states_are_distinct_and_token_backed(self):
        self.assertIn("hoverEnabled: true", POPUP)
        for clause in (
            'if (!premiumItem.enabled) return "transparent"',
            "if (premiumItem.down) return menuPresentation.pressedColor",
            "if (premiumItem.highlighted || premiumItem.activeFocus) return menuPresentation.focusColor",
            "if (premiumItem.hovered) return menuPresentation.hoverColor",
            'return "transparent"',
            "border.color: premiumItem.enabled && premiumItem.activeFocus",
            "border.width: premiumItem.enabled && premiumItem.activeFocus ? 1 : 0",
        ):
            with self.subTest(clause=clause):
                self.assertIn(clause, POPUP)
        for mapping in (
            "readonly property color hoverColor: shellMenus.effectivePalette.tileHover",
            "readonly property color pressedColor: shellMenus.effectivePalette.accent",
            "readonly property color focusColor: shellMenus.effectivePalette.tile",
            "readonly property color focusBorderColor: shellMenus.effectivePalette.accent",
            "readonly property color textColor: shellMenus.effectivePalette.foreground",
            "readonly property color pressedTextColor: shellMenus.effectivePalette.tile",
            "readonly property color surfaceColor: shellMenus.effectivePalette.tile",
        ):
            with self.subTest(mapping=mapping):
                self.assertIn(mapping, POPUP)

        for mapping in (
            "visible: premiumItem.checkable",
            "visible: premiumItem.checked",
            "? menuPresentation.focusBorderColor\n                                  : menuPresentation.dividerColor",
        ):
            with self.subTest(checked_state=mapping):
                self.assertIn(mapping.replace("\r\n", "\n"), POPUP.replace("\r\n", "\n"))

    def test_disabled_entries_disclose_unavailability(self):
        assert_rows(self, (
            ("'Accessible.description: enabled ? 'Activat...", self.assertIn, lambda: 'Accessible.description: enabled ? "Activate " + text : text + " (unavailable)"', lambda: POPUP),
            ("'text: premiumItem.text + (premiumItem.enab...", self.assertIn, lambda: 'text: premiumItem.text + (premiumItem.enabled ? "" : " (unavailable)")', lambda: POPUP),
            ("'color: !premiumItem.enabled ? menuPresenta...", self.assertIn, lambda: 'color: !premiumItem.enabled ? menuPresentation.mutedTextColor', lambda: POPUP),
            ("'readonly property color mutedTextColor: sh...", self.assertIn, lambda: 'readonly property color mutedTextColor: shellMenus.effectivePalette.muted', lambda: POPUP),
            ("'opacity: premiumItem.enabled ? 1 : menuPre...", self.assertIn, lambda: 'opacity: premiumItem.enabled ? 1 : menuPresentation.disabledOpacity', lambda: POPUP),
            ("'enabled: false\\n            text: shellMen...", self.assertIn, lambda: 'enabled: false\n            text: shellMenus.filesWindow', lambda: POPUP.replace('\r\n', '\n')),
        ))
        for binding in (
            "enabled: shellMenus.filesWindow && shellMenus.filesWindow.visible",
            "enabled: shellMenus.filesWindow && shellMenus.filesWindow.canGoBack",
            "enabled: shellMenus.filesWindow && shellMenus.filesWindow.canGoUp",
        ):
            with self.subTest(binding=binding):
                self.assertIn(binding, POPUP)

    def test_approved_menu_structure_and_interface_are_unchanged(self):
        for name in MENU_NAMES:
            with self.subTest(menu=name):
                self.assertIn('id: %sMenu' % name.lower(), POPUP)
                self.assertIn('title: "%s"' % name, POPUP)
                self.assertIn('case "%s": return %sMenu' % (name, name.lower()), POPUP)
        for object_name in ACTION_OBJECT_NAMES:
            with self.subTest(objectName=object_name):
                self.assertIn('objectName: "%s"' % object_name, POPUP)
        for member in ("shellMenus.filesWindow.currentPath",
                       "shellMenus.filesWindow.searchQuery",
                       "shellMenus.filesWindow.canGoBack",
                       "shellMenus.filesWindow.canGoUp",
                       "shellMenus.filesWindow.navigate(",
                       "shellMenus.filesWindow.goBack()",
                       "shellMenus.filesWindow.goUp()",
                       "shellMenus.filesWindow.setSearch(",
                       "shellMenus.filesWindow.requestClose()",
                       "onTriggered: shellMenus.showLauncherRequested()",
                       "onTriggered: shellMenus.aboutRequested()",
                       "checkable: true"):
            with self.subTest(member=member):
                self.assertIn(member, POPUP)

    def test_no_new_geometry_artwork_animation_or_process(self):
        forbidden = (
            "Image {", "Timer {", "Animation {",
            "NumberAnimation", "SequentialAnimation", "Behavior on", "QProcess",
            "Qt.createQmlObject", "Qt.createComponent", "Process {", "exec(",
            "canopySystemLauncher", "wallpaper", "dockSpacing", "dockSize",
        )
        for source_name, source in (("ShellMenuBar.qml", BAR),
                                    ("ShellMenuPopupSet.qml", POPUP)):
            self.assertIsNone(GEOMETRY_RE.search(source), source_name)
            for text in forbidden:
                with self.subTest(source=source_name, forbidden=text):
                    self.assertNotIn(text, source)


if __name__ == "__main__":
    unittest.main()
