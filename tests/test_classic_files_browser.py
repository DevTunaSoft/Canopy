"""Source-contract tests for the bounded Classic Files browser.

No Qt runtime is needed. These tests keep the C++/QML contract honest:
home-scoped model, capped listing, required shell/menu interface, retained
runtime self-test object names, and no shell, timers or polling.
"""
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "prototype" / "classic"


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


class ClassicFilesBrowserSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header = (SOURCE / "FileModel.h").read_text(encoding="utf-8")
        cls.model = (SOURCE / "FileModel.cpp").read_text(encoding="utf-8")
        cls.window = (SOURCE / "PreviewWindow.qml").read_text(encoding="utf-8")
        cls.cmake = (SOURCE / "CMakeLists.txt").read_text(encoding="utf-8")
        cls.main = (SOURCE / "main.cpp").read_text(encoding="utf-8")
        cls.qml_all = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted(SOURCE.glob("*.qml"))
        )

    def test_model_is_a_qml_element_in_the_embedded_module(self):
        require_each(self, self.header, (
            "class FileModel : public QAbstractListModel", "QML_ELEMENT",
            "Q_PROPERTY(QString currentPath", "Q_PROPERTY(QString searchQuery",
            "Q_PROPERTY(bool canGoBack", "Q_PROPERTY(bool canGoUp",
            "Q_INVOKABLE bool navigate(", "Q_INVOKABLE bool goBack(",
            "Q_INVOKABLE bool goUp(", "Q_INVOKABLE void setSearch(",
        ))
        self.assertIn("SOURCES FileModel.cpp FileModel.h", self.cmake)
        require_each(self, self.window, ("import Canopy.Classic", "FileModel { id: fileModel }"))

    def test_listing_is_lazy_and_bounded(self):
        require_each(self, self.header, (
            "kMaxEntries = 500", "int entryCount() const { return m_visible.size(); }",
            "int maxEntries() const { return kMaxEntries; }",
        ))
        require_each(self, self.model, (
            "m_all.size() < kMaxEntries", "QDirIterator it(",
            "QDirIterator::NoIteratorFlags", "beginResetModel();", "endResetModel();",
            "FileModel::rowCount(", "return parent.isValid() ? 0 : m_visible.size();",
        ))
        self.assertNotIn("QDir::entryInfoList", self.model)
        # Listing only runs from an explicit state change, never a tick.
        for tick in ("QTimer", "setInterval", "Timer {", "Qt.callLater"):
            self.assertNotIn(tick, self.model)
            self.assertNotIn(tick, self.window)

    def test_path_containment_refuses_outside_home(self):
        require_each(self, self.model, (
            "QDir::homePath()", "canonicalFilePath()", "resolveUnderHome(",
            "startsWith(prefix, kCase)", "return QString();",
            'navigationRejected(QStringLiteral("path outside home"))',
            "QFileInfo(target).isDir()", "parent.cdUp()",
        ))
        self.assertIn('navigationRejected(QStringLiteral("path outside home or unreadable"))',
                      self.model)
        # No process execution or network access anywhere in the browser.
        for forbidden in ("QProcess", "QNetworkAccessManager", "QUdpSocket",
                          "popen(", "std::system", "::system("):
            self.assertNotIn(forbidden, self.header)
            self.assertNotIn(forbidden, self.model)
            self.assertNotIn(forbidden, self.window)

    def test_shell_and_menu_interface_is_complete(self):
        for prop in ("currentPath", "searchQuery", "canGoBack", "canGoUp"):
            self.assertRegex(
                self.window,
                r"property (?:readonly )?(?:string|bool) " + prop + r"\b",
            )
        for function in ("navigate", "goBack", "goUp", "setSearch", "requestClose"):
            self.assertRegex(self.window, r"function " + function + r"\(")
        require_each(self, self.window, (
            "signal closed()", "onVisibleChanged: if (!visible) preview.closed()",
            "preview.goBack()", "preview.goUp()", "preview.navigate(",
            "preview.setSearch(text)", "onTextChanged: preview.setSearch(text)",
            "Keys.onPressed",
        ))
        self.assertIn("Accessible.name: name + (isDir ? \" folder\" : \" file\")",
                      self.window)

    def test_runtime_self_test_object_names_and_properties_survive(self):
        names = set(re.findall(r'QStringLiteral\("(canopy[A-Za-z]+)"\)', self.main))
        # Context properties are C++-provided globals, not QML objectNames.
        names -= set(re.findall(
            r'setContextProperty\(\s*QStringLiteral\("([A-Za-z]+)"\)', self.main))
        self.assertGreater(len(names), 10)
        for name in sorted(names):
            with self.subTest(objectName=name):
                self.assertIn('"' + name + '"', self.qml_all)
        properties = set(re.findall(r'property\("([A-Za-z]+)"\)', self.main))
        properties.add("previewActive")  # used through a live QML binding
        for prop in sorted(properties):
            with self.subTest(property=prop):
                self.assertRegex(self.qml_all, r"\b" + re.escape(prop) + r"\b")

    def test_home_grid_and_approved_visual_contract_unchanged(self):
        require_each(self, self.window, (
            'objectName: "canopyPreviewWindow"', 'objectName: "canopyPreviewClose"',
            'Accessible.name: "Close Files preview"',
            "onClicked: preview.visible = false", 'objectName: "canopyPreviewSearch"',
            'objectName: "canopyFolderScroller"', 'objectName: "canopyFolderFlow"',
            'objectName: "canopySidebarScroller"', "compact: preview.condensed",
            "onClicked: preview.selectedFolder = folderName", 'name: "Templates"',
            'name: "Public"', 'contentHeight: Math.max(height, folders.height + 10)',
            "height: childrenRect.height", "width: Math.min(folderScroller.width - 13",
            "4 * 108 + 3 * (preview.condensed ? 6 : 10)",
        ))
        self.assertIn('objectName: "canopyFolderTile"',
                      (SOURCE / "FolderTile.qml").read_text(encoding="utf-8"))
        self.assertIn("assets/ui/folder-blue.svg", self.cmake)
        self.assertNotIn("NumberAnimation", self.window)
        self.assertEqual(len(re.findall(r'\{ name: "[A-Za-z]+", tone:', self.window)), 8)


if __name__ == "__main__":
    unittest.main()
