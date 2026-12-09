"""Lightweight source contract tests; not Qt runtime tests."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "prototype" / "classic"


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


class ClassicSourceTests(unittest.TestCase):
    def test_required_files(self):
        for name in ("CMakeLists.txt", "main.cpp", "Main.qml", "Theme.qml", "DockTile.qml", "PreviewWindow.qml", "Wallpaper.qml", "FolderTile.qml", "README.md"):
            with self.subTest(name=name):
                self.assertTrue((ROOT / name).is_file())

    def test_theme_is_embedded_without_background_services(self):
        cmake = (ROOT / "CMakeLists.txt").read_text()
        qml = (ROOT / "Main.qml").read_text()
        theme = (ROOT / "Theme.qml").read_text()
        self.assertIn("Main.qml Theme.qml", cmake)
        self.assertIn(
            "Theme { id: canopyTheme; Component.onCompleted: "
            "root.startupMark(\"theme\") }", qml)
        forbid_each(self, qml, ("palette.", "Timer {", "NumberAnimation"))
        self.assertIn("dockSurface", theme)

    def test_classic_defaults_to_light_appearance(self):
        theme = (ROOT / "Theme.qml").read_text()
        dock = (ROOT / "DockTile.qml").read_text()
        require_each(self, theme, (
            'backgroundBottom: "#eef2f8"', 'foreground: "#273345"',
            'chrome: "#ed1f2326"',
        ))
        self.assertIn('source: tile.iconUrl', dock)

    def test_dock_has_original_vector_artwork(self):
        cmake = (ROOT / "CMakeLists.txt").read_text()
        qml = (ROOT / "Main.qml").read_text()
        dock = (ROOT / "DockTile.qml").read_text()
        self.assertIn("DockTile.qml", cmake)
        self.assertIn("delegate: DockTile", qml)
        require_each(self, dock, (
            "contentItem: Item", "Image {", "readonly property bool iconReady",
            'objectName: "canopyDockIcon"', "source: tile.iconUrl",
            'iconName.toLowerCase()', 'assets/icons/',
            'ToolTip.text: iconName === "Files" ? "Toggle Files preview" : iconName + " — preview only"',
        ))
        forbid_each(self, dock, ("Canvas {", "NumberAnimation", "Timer {"))

    def test_files_dock_button_toggles_preview_without_launching_apps(self):
        dock = (ROOT / "DockTile.qml").read_text()
        desktop = (ROOT / "Main.qml").read_text()
        require_each(self, dock, (
            "signal activated(string applicationName)",
            "onClicked: tile.activated(tile.iconName)",
        ))
        require_each(self, desktop, (
            'if (applicationName === "Files")',
            "filesPreview.visible = !filesPreview.visible",
            'previewActive: modelData.title === "Files" && filesPreview.visible',
        ))
        # Exactly one child exists in the shell: the argv-only
        # `canopy-status probe` consumer pinned in
        # tests/test_c100_probe_consumption.py. The Files dock still launches
        # no application, and nothing is ever detached.
        source = (ROOT / "main.cpp").read_text()
        self.assertEqual(source.count("QProcess probe;"), 1)
        self.assertNotIn("startDetached", source)

    def test_runtime_dock_toggle_is_checked_in_screenshot_smoke(self):
        cpp = (ROOT / "main.cpp").read_text()
        require_each(self, cpp, (
            'findDockTile(dock, QStringLiteral("Files"))',
            'QMetaObject::invokeMethod(filesTile, "clicked", Qt::DirectConnection)',
            'SELF_TEST_FAIL: Files dock did not hide preview',
            'SELF_TEST_FAIL: Files dock did not restore preview',
            'SELF_TEST_PASS: Files dock hide/restore and activity indicator',
        ))

    def test_preview_close_button_and_dock_reopen_runtime_gate(self):
        window = (ROOT / "PreviewWindow.qml").read_text()
        cpp = (ROOT / "main.cpp").read_text()
        require_each(self, window, (
            'objectName: "canopyPreviewClose"',
            'Accessible.name: "Close Files preview"',
            "onClicked: preview.visible = false",
        ))
        require_each(self, cpp, (
            'findVisualItem(preview, QStringLiteral("canopyPreviewClose"))',
            'SELF_TEST_PASS: Files close control and dock reopen',
            'SELF_TEST_FAIL: Files preview failed to reopen after close',
        ))

    def test_keyboard_shortcut_bindings_and_runtime_gate(self):
        qml = (ROOT / "Main.qml").read_text()
        runtime = (ROOT / "main.cpp").read_text()
        require_each(self, qml, (
            'objectName: "canopyFilesCloseShortcut"', 'sequence: "Ctrl+W"',
            'objectName: "canopyFilesOpenShortcut"', 'sequence: "Ctrl+Shift+F"',
        ))
        self.assertIn('SELF_TEST_PASS: Files keyboard close and reopen bindings', runtime)

    def test_representative_preview_is_included(self):
        cmake = (ROOT / "CMakeLists.txt").read_text()
        desktop = (ROOT / "Main.qml").read_text()
        window = (ROOT / "PreviewWindow.qml").read_text()
        require_each(self, cmake, ("PreviewWindow.qml", 'assets/ui/folder-blue.svg'))
        require_each(self, desktop, (
            "PreviewWindow {", "root.width * 0.56", "root.height * 0.56",
            "canopyTheme.barHeight - 166",
        ))
        require_each(self, window, (
            'objectName: "canopyPreviewWindow"', 'not a filesystem browser',
            'FolderTile {', 'objectName: "canopyPreviewSearch"',
            'onClicked: preview.selectedFolder = folderName',
            'No local files are loaded in this preview.',
            'objectName: "canopyFolderScroller"', 'objectName: "canopySidebarScroller"',
            'name: "Templates"', 'name: "Public"',
            '"Recent", "Starred", "Home", "Desktop", "Documents"',
            "ScrollBar.vertical: ScrollBar", "clip: true",
            "contentHeight: Math.max(height, folders.height + 10)",
            "height: childrenRect.height", "policy: ScrollBar.AsNeeded",
            "compact: preview.condensed", "width: Math.min(folderScroller.width - 13",
            'objectName: "canopyFolderFlow"',
            "4 * 108 + 3 * (preview.condensed ? 6 : 10)",
        ))
        cpp = (ROOT / "main.cpp").read_text()
        require_each(self, cpp, (
            "SELF_TEST_PASS: preview window fits above dock",
            "SELF_TEST_FAIL: preview overlaps desktop chrome or is too small",
            "previewOrigin.y() + preview->height() <= dockOrigin.y() - 12",
        ))
        tiles = (ROOT / "FolderTile.qml").read_text()
        # Compact Files cards must fit two rows without a forced scrollbar.
        require_each(self, tiles, (
            "height: compact ? 68 : 90", "Accessible.description:",
            "source: \"qrc:/Canopy/Classic/assets/ui/folder-blue.svg\"",
            "readonly property bool imageReady",
        ))
        # A four-column cap prevents the 1920x1080 7+1 orphan row.
        self.assertIn("const bool fourColumnGrid = folderFlow", (ROOT / "main.cpp").read_text())

        forbid_each(self, tiles, ("gradient: Gradient", "Canvas {", "Timer {"))
        forbid_each(self, window, ("Timer {", "NumberAnimation"))

    def test_original_wallpaper_replaces_geometric_placeholders(self):
        cmake = (ROOT / "CMakeLists.txt").read_text()
        desktop = (ROOT / "Main.qml").read_text()
        wallpaper = (ROOT / "Wallpaper.qml").read_text()
        require_each(self, cmake, (
            "Wallpaper.qml",
            'qt_add_resources(canopy-classic-spike "canopy-original-art"',
            "assets/wallpapers/blue-current.svg",
        ))
        self.assertIn(
            "Wallpaper { anchors.fill: parent; Component.onCompleted: "
            "root.startupMark(\"wallpaper\") }", desktop)
        forbid_each(self, desktop, ("root.width * 1.04", "root.width * 0.83", 'title: "Canopy"'))
        require_each(self, wallpaper, (
            'objectName: "canopyWallpaper"',
            "canopyApprovedMode ? canopyApprovedWallpaperUrl",
            '"qrc:/Canopy/Classic/assets/wallpapers/blue-current.svg"',
            'readonly property bool imageReady',
        ))
        forbid_each(self, wallpaper, ("Canvas {", "Timer {", "NumberAnimation", "ShaderEffect"))
        require_each(self, desktop, (
            'title: "Browser"', 'title: "Terminal"', 'title: "Trash"', 'title: "Mail"',
            'title: "Calendar"', 'title: "Music"',
            'approvedAssetsActive: canopyApprovedMode', 'model: canopyApprovedMode',
            'previewActive: modelData.title === "Files"',
        ))
        runtime = (ROOT / "main.cpp").read_text()
        require_each(self, runtime, (
            "SELF_TEST_PASS: original wallpaper and six dock icon candidates present",
            "SELF_TEST_FAIL: wallpaper bounds or dock icon count invalid",
            "countVisualItems", "parent->childItems()",
            "SELF_TEST_PASS: eight demo folders and one search control present",
            "SELF_TEST_FAIL: sample Files preview content incomplete",
            "SELF_TEST_PASS: wallpaper regions visually distinct",
            "SELF_TEST_FAIL: Blue Current wallpaper image did not load",
            "SELF_TEST_PASS: original SVG wallpaper image loaded",
            "SELF_TEST_PASS: all six SVG dock candidates loaded",
            "SELF_TEST_PASS: all eight original sample folder images loaded",
            "SELF_TEST_PASS: compact folder grid fits and four-column cap verified",
            "SELF_TEST_FAIL: Files folder grid clipped or unbalanced",
            "SELF_TEST_FAIL: folder artwork did not load",
            "SELF_TEST_FAIL: original dock artwork failed to load",
            "countReadyDockTiles",
        ))
        for icon in ("files", "browser", "photos", "settings",
                     "terminal", "trash"):
            self.assertIn(f"assets/icons/{icon}.svg", cmake)
            self.assertTrue((ROOT / f"assets/icons/{icon}.svg").is_file())
        self.assertIn('objectName: "canopyFolderTile"', (ROOT / "FolderTile.qml").read_text())
        self.assertNotIn("dock->findChildren<QQuickItem *>", runtime)

    def test_menu_bar_actions_are_real_files_interface_calls(self):
        menus = ((ROOT / "ShellMenuBar.qml").read_text()
                 + (ROOT / "ShellMenuPopupSet.qml").read_text())
        main = (ROOT / "Main.qml").read_text()
        for title in ("File", "Edit", "View", "Go", "Window", "Help"):
            self.assertIn('title: "' + title + '"', menus)
        for action in ("requestClose()", "setSearch(", "goBack()", "goUp()",
                       "showLauncherRequested()", "aboutRequested()"):
            self.assertIn(action, menus)
        self.assertIn("property var filesWindow: null", menus)
        require_each(self, main, (
            "ShellMenuBar {", "filesWindow: filesPreview",
            "onClosed: filesPreview.visible = false", "sequence: \"Ctrl+W\"",
            'title: "Canopy Classic Preview"', "width: 360", "implicitWidth: 290",
        ))
        forbid_each(self, main, ("Timer {", "selectedFolder = \"\""))

    def test_screenshot_rejects_uniform_frames(self):
        source = (ROOT / "main.cpp").read_text()
        require_each(self, source, (
            "sampledColors.size() < 8",
            "SELF_TEST_FAIL: screenshot appears blank or uniform",
            "SELF_TEST_PASS: nonuniform window screenshot captured",
        ))

    def test_wallpaper_visual_gate_samples_both_unobscured_edges(self):
        source = (ROOT / "main.cpp").read_text()
        require_each(self, source, (
            "QVector<QRgb> wallpaperSamples", "frame.width() - edgeX - 1",
            "maxArtworkDifference",
            'SELF_TEST_FAIL: wallpaper regions unexpectedly uniform',
        ))

    def test_chrome_geometry_is_runtime_verified(self):
        source = (ROOT / "main.cpp").read_text()
        qml = (ROOT / "Main.qml").read_text()
        require_each(self, qml, (
            'objectName: "canopyTopBar"', 'objectName: "canopyDock"',
            'objectName: "canopyLauncher"', 'assets/brand/penguin-launcher.svg',
            'onClicked: launcherMenu.open()',
            'readonly property bool imageReady: penguinArt.status === Image.Ready',
        ))
        require_each(self, source, (
            "launcherFits", "SELF_TEST_FAIL: desktop chrome geometry invalid",
            "SELF_TEST_FAIL: original Canopy launcher icon did not load",
            "SELF_TEST_PASS: original Canopy penguin launcher loaded",
            "SELF_TEST_PASS: desktop chrome geometry",
        ))

    def test_explicit_nonproduction_scope(self):
        self.assertIn("not a Linux desktop session", (ROOT / "README.md").read_text())
        self.assertIn("Qt6::Quick", (ROOT / "CMakeLists.txt").read_text())
        self.assertIn("ApplicationWindow", (ROOT / "Main.qml").read_text())

if __name__ == "__main__":
    unittest.main()
