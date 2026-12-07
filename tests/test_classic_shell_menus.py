"""Source contracts for Classic shell menus and opt-in launcher navigation.

These are text-level checks, not Qt runtime tests. They keep the menu bar
bound to the explicit filesPreview interface and reject stale demo copy.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "prototype" / "classic"
MAIN = (ROOT / "Main.qml").read_text(encoding="utf-8")
# The six approved popups now live in a deferred QML document. Source
# contracts inspect both documents as one menu definition surface.
MENUS = ((ROOT / "ShellMenuBar.qml").read_text(encoding="utf-8")
         + (ROOT / "ShellMenuPopupSet.qml").read_text(encoding="utf-8"))
LAUNCHER = (ROOT / "LauncherOverlay.qml").read_text(encoding="utf-8")

MENU_NAMES = ("File", "Edit", "View", "Go", "Window", "Help")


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


class ClassicShellMenuContracts(unittest.TestCase):
    def test_shell_menu_bar_is_used_by_main(self):
        require_each(self, MENUS, ('objectName: "canopyShellMenuBar"', "function menuFor(name)"))
        require_each(self, MAIN, (
            "ShellMenuBar {", "filesWindow: filesPreview",
            'model: ["File", "Edit", "View", "Go", "Window", "Help"]',
            "readonly property var actionMenu: shellMenus.menuFor(modelData)",
            "onClicked: actionMenu.open()",
        ))
        for name in MENU_NAMES:
            with self.subTest(menu=name):
                self.assertIn('id: %sMenu' % name.lower(), MENUS)
                self.assertIn('title: "%s"' % name, MENUS)
                self.assertIn('case "%s": return %sMenu' % (name, name.lower()), MENUS)

    def test_actions_use_exact_files_preview_interface(self):
        required = (
            "shellMenus.filesWindow.currentPath",
            "shellMenus.filesWindow.searchQuery",
            "shellMenus.filesWindow.canGoBack",
            "shellMenus.filesWindow.canGoUp",
            "shellMenus.filesWindow.navigate(",
            "shellMenus.filesWindow.goBack()",
            "shellMenus.filesWindow.goUp()",
            "shellMenus.filesWindow.setSearch(",
            "shellMenus.filesWindow.requestClose()",
        )
        for member in required:
            with self.subTest(member=member):
                self.assertIn(member, MENUS)
        # Close requests go through the interface, including the keyboard path.
        require_each(self, MAIN, (
            "onActivated: filesPreview.requestClose()",
            "onClosed: filesPreview.visible = false",
        ))
        # Stale preview properties must not leak into the menu wiring.
        forbid_each(self, MAIN, ("filesPreview.currentSection", "filesPreview.selectedFolder"))
        forbid_each(self, MENUS, ("currentSection", "selectedFolder"))

    def test_named_actions_are_wired(self):
        pairs = (
            ("onShowLauncherRequested: appLauncher.openLauncher()", MAIN),
            ("onAboutRequested: aboutPopup.open()", MAIN),
            ("signal showLauncherRequested()", MENUS),
            ("signal aboutRequested()", MENUS),
            ("onTriggered: shellMenus.showLauncherRequested()", MENUS),
            ("onTriggered: shellMenus.aboutRequested()", MENUS),
            ("shellMenus.filesWindow.visible = true", MENUS),
            ("shellMenus.filesWindow.navigate(shellMenus.homePath)", MENUS),
            ("onTriggered: shellMenus.filesWindow.goBack()", MENUS),
            ("onTriggered: shellMenus.filesWindow.goUp()", MENUS),
            ("shellMenus.filesWindow.searchQuery)", MENUS),
            ("enabled: shellMenus.filesWindow && shellMenus.filesWindow.canGoBack", MENUS),
            ("enabled: shellMenus.filesWindow && shellMenus.filesWindow.canGoUp", MENUS),
            ("checkable: true", MENUS),
            ("onTriggered: shellMenus.filesWindow.visible = checked", MENUS),
        )
        for text, source in pairs:
            with self.subTest(text=text):
                self.assertIn(text, source)

    def test_no_placeholder_menu_copy_remains(self):
        stale = (
            "demo menu",
            "Reset demo view",
            "Clear selection",
            "About this preview",
            "Show Files preview",
            "preview-only",
            "are not implemented",
            "visual-only composition",
            "Target only this standalone demo",
        )
        for source_name, source in (("Main.qml", MAIN),
                                    ("ShellMenuBar.qml", MENUS),
                                    ("LauncherOverlay.qml", LAUNCHER)):
            for text in stale:
                with self.subTest(source=source_name, text=text):
                    self.assertNotIn(text, source)

    def test_accessibility_names_exist(self):
        # Menu entries announce exactly their own visible label. The shared
        # components own the role and the name binding, so no entry can read
        # out copy the user cannot see, and a new entry is annotated by
        # construction.
        for binding in (
            "Accessible.name: premiumItem.enabled",
            "? premiumItem.text",
            'Accessible.role: Accessible.MenuItem',
            "Accessible.role: Accessible.Separator",
            'Accessible.name: "Menu separator"',
        ):
            with self.subTest(binding=binding):
                self.assertIn(binding, MENUS)
        # No entry may keep a private paraphrase over the shared name.
        self.assertNotIn('Accessible.name: "Open Files window"', MENUS)
        require_each(self, MAIN, (
            'Accessible.name: modelData + " menu"',
            'Accessible.name: "Canopy penguin launcher"',
        ))
        require_each(self, LAUNCHER, (
            'Accessible.name: "Search available preview applications"',
            'Accessible.name: "Select " + modelData.title',
        ))
        self.assertIn(
            "Accessible.description: launcher.launchRefusalDescription(modelData.title)",
            LAUNCHER)

    def test_launcher_uses_existing_host_bridge_only(self):
        require_each(self, LAUNCHER, (
            "canopySystemLaunchEnabled", "canopySystemLauncher.launch(",
            "canopySystemLauncher.refusal(", "function refusalToken(name)",
            "function launchRefusalLine(name)", "canopySystemLauncher.refusal(",
            "applicationSelected(name)", "Files opens the in-preview window",
            "could not be launched", "Not installed on this system",
        ))
        # `canLaunch(` is deliberately not read here any more: it is false for
        # three different facts, so the launcher asks for the refusal itself.
        forbid_each(self, LAUNCHER, ("canopySystemLauncher.canLaunch(", "function isInstalled(name)"))
        # The sentence comes from the launcher's own refusal, not from the
        # canLaunch() boolean: that boolean is false for three different
        # conditions and a sentence built from it can only guess.
        for text in ("QProcess", "Process {", "Qt.createProcess", "exec("):
            with self.subTest(forbidden=text):
                self.assertNotIn(text, LAUNCHER)
        # Native launch code stays in the launcher overlay, not the menus.
        self.assertNotIn("canopySystemLauncher", MENUS)
        self.assertNotIn("canopySystemLauncher", MAIN)

    def test_eight_icon_catalog_and_navigation_preserved(self):
        for title in ("Browser", "Mail", "Files", "Calendar",
                      "Photos", "Music", "Terminal", "Settings"):
            with self.subTest(title=title):
                self.assertIn('{ title: "%s" }' % title, LAUNCHER)
        for binding in (
            "Keys.onEscapePressed",
            "Keys.onDownPressed",
            "Keys.onReturnPressed",
            "Keys.onUpPressed",
            "Keys.onBacktabPressed",
            "keyNavigationWraps: true",
            "forceActiveFocus()",
            "width < 470 ? 3 : 4",
            "panel.height < 410 ? 98 : 116",
        ):
            with self.subTest(binding=binding):
                self.assertIn(binding, LAUNCHER)

    def test_approved_chrome_geometry_and_shortcuts_unchanged(self):
        frozen = (
            'objectName: "canopyTopBar"',
            'height: canopyTheme.barHeight',
            'color: canopyApprovedMode ? "#995e89a9" : canopyTheme.chrome',
            'objectName: "canopyLauncher"',
            'assets/brand/penguin-launcher.svg',
            'readonly property bool imageReady: penguinArt.status === Image.Ready',
            'onClicked: launcherMenu.open()',
            'objectName: "canopyDock"',
            "root.width * 0.56",
            "root.height * 0.56",
            "canopyTheme.barHeight - 166",
            "root.compactLayout",
            'objectName: "canopyFilesCloseShortcut"',
            'sequence: "Ctrl+W"',
            'objectName: "canopyFilesOpenShortcut"',
            'sequence: "Ctrl+Shift+F"',
        )
        for text in frozen:
            with self.subTest(text=text):
                self.assertIn(text, MAIN)


if __name__ == "__main__":
    unittest.main()
