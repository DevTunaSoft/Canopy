"""Source contracts for the Classic quick-controls pointer entry point.

Measured in the guest on 2026-12-04: ``canopyQuickControlsOverlay`` is
registered and ``opened`` exists, but nothing a pointer can click opened it.
Settings has a dock tile and notifications has a shortcut; network, sound,
power and session had neither. This affordance closes that gap without
touching the frozen dock tile, the pinned dock block or the overlay itself.

These are read-only source contracts over committed bytes. They do not build
Qt, do not run a compositor and are NOT a screen-reader or Mint-acceptance
claim.
"""
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
sys.path.insert(0, str(ROOT / "tests"))
from test_classic_dock_frozen import (  # noqa: E402
    APPROVED_DOCK_FNV64,
    DOCK_TILE_GIT_BLOB_SHA1,
    fnv1a64,
    git_blob_sha1,
)

MAIN_QML = CLASSIC / "Main.qml"
DOCK_TILE = CLASSIC / "DockTile.qml"
QUICK_CONTROLS = CLASSIC / "QuickControlsOverlay.qml"
SETTINGS_PANEL = CLASSIC / "SettingsPanel.qml"
MAIN_CPP = CLASSIC / "main.cpp"

AFFORDANCE_OBJECT = 'objectName: "canopyQuickControlsAffordance"'
AFFORDANCE_START = "    Button {\n        id: quickControlsAffordance"
DOCK_START = "    Rectangle {\n        id: dock"

APPROVED_DOCK_TITLES = ("Browser", "Mail", "Files", "Calendar", "Photos",
                        "Music", "Terminal", "Settings")
FALLBACK_DOCK_TITLES = ("Files", "Browser", "Settings", "Photos", "Terminal",
                        "Trash")


def committed(relative):
    """Committed bytes, so core.autocrlf cannot masquerade as a change."""
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "show", "HEAD:" + relative])


class QuickControlsAffordanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = MAIN_QML.read_text(encoding="utf-8")
        cls.dock_start = cls.main.index(DOCK_START)
        cls.dock_block = cls.main[cls.dock_start:-1]
        cls.affordance_start = cls.main.index(AFFORDANCE_START)
        cls.affordance = cls.main[cls.affordance_start:cls.dock_start]

    # ---- the affordance exists, in Main.qml, outside the frozen block -----
    def test_affordance_is_declared_in_main_qml(self):
        self.assertIn(AFFORDANCE_OBJECT, self.main)
        self.assertIn("id: quickControlsAffordance", self.main)
        self.assertNotIn("canopyQuickControlsAffordance",
                         DOCK_TILE.read_text(encoding="utf-8"))

    def test_affordance_lives_beside_the_dock_and_never_inside_the_pin(self):
        # Declared before the pinned dock block, so the frozen fingerprint and
        # the dock's sizing row are untouched; anchored to the dock, so it is
        # still visibly part of the dock area.
        self.assertLess(self.affordance_start, self.dock_start)
        self.assertNotIn("canopyQuickControlsAffordance", self.dock_block)
        self.assertIn("anchors.left: dock.right", self.affordance)
        self.assertIn("anchors.verticalCenter: dock.verticalCenter",
                      self.affordance)

    def test_affordance_is_a_button_with_a_pointer_click(self):
        self.assertIn("Button {", self.affordance)
        self.assertIn("onClicked: root.openQuickControls()", self.affordance)

    # ---- one overlay order, no second stacking authority ------------------
    def test_click_uses_the_overlay_open_call_not_a_z_value(self):
        for forbidden in ("z:", "overlayPriority", "escapePrecedence",
                          "classicOverlayRank", "setZ", "raiseOverlay("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.affordance)
        self.assertNotIn("overlayPriority", self.main)
        self.assertNotIn("classicOverlayRank", self.main)

    def test_open_call_goes_through_the_host_bridge(self):
        body = self.main[self.main.index("    function openQuickControls()"):]
        body = body[:body.index("\n    }\n") + len("\n    }\n")]
        self.assertIn("canopyQuickControls.open()", body)
        self.assertIn("CANOPY_QUICK_CONTROLS_UNAVAILABLE", body)
        # The tree walk that could never succeed is gone: the overlay is a
        # sibling of ApplicationWindow's content control, not a descendant of
        # the item this window reaches as root.contentItem.
        self.assertNotIn("root.contentItem", body)
        self.assertNotIn("function quickControlsOverlay()", self.main)

    def test_host_bridge_is_wired_in_the_cpp_host(self):
        cpp = MAIN_CPP.read_text(encoding="utf-8")
        self.assertIn("class QuickControlsBridge final : public QObject", cpp)
        self.assertIn("Q_INVOKABLE bool open()", cpp)
        self.assertIn('QMetaObject::invokeMethod(m_overlay, "openControls"', cpp)
        self.assertIn('QStringLiteral("canopyQuickControls"), &quickControlsBridge', cpp)
        # Registration happens before the overlay exists; the attach is the
        # only thing that makes open() able to succeed.
        attach = cpp.index("quickControlsBridge.attach(quickControlsOverlay);")
        create = cpp.index("quickControlsOverlay = qobject_cast<QQuickItem *>(")
        self.assertGreater(attach, create)
        # The bridge must not invent a second opener: it calls the same
        # openControls() entry the shortcut path ends in.
        overlay = QUICK_CONTROLS.read_text(encoding="utf-8")
        self.assertIn("function openControls()", overlay)
        self.assertIn("property bool opened: false", overlay)

    # ---- accessibility and keyboard --------------------------------------
    def test_affordance_has_an_accessible_name_and_description(self):
        self.assertIn('Accessible.name: "Quick controls"', self.affordance)
        self.assertIn("Accessible.description:", self.affordance)
        self.assertIn('Accessible.description: "Open network, sound, power '
                      'and session controls"', self.affordance)

    def test_visible_label_is_part_of_the_accessible_name(self):
        # WCAG 2.5.3: speech input must be able to say the visible label.
        content = self.affordance[self.affordance.index("contentItem: Label {"):]
        labels = re.findall(r'text: "([^"]+)"', content)
        names = re.findall(r'Accessible\.name: "([^"]+)"', self.affordance)
        self.assertEqual(labels, ["Controls"])
        self.assertEqual(names, ["Quick controls"])
        self.assertIn(labels[0].lower(), names[0].lower())

    def test_affordance_is_keyboard_reachable(self):
        self.assertIn("activeFocusOnTab: true", self.affordance)
        self.assertIn("hoverEnabled: true", self.affordance)
        self.assertIn("ToolTip.visible: hovered || activeFocus",
                      self.affordance)

    def test_affordance_never_grabs_focus_from_the_dock_tiles(self):
        for forbidden in ("focus: true", "forceActiveFocus", "Keys.onPressed",
                          "Keys.onReturnPressed", "activeFocus = true"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.affordance)

    # ---- the dock did not widen and its layout literals did not move -----
    def test_dock_width_still_derives_from_the_tile_row_only(self):
        self.assertEqual(
            self.dock_block.count(
                "width: Math.min(root.width - 32, dockRow.implicitWidth "
                "+ 2 * canopyTheme.dockPadding)"),
            1)
        self.assertEqual(self.dock_block.count("height: canopyTheme.dockSize"),
                         1)
        self.assertEqual(self.dock_block.count("spacing: canopyTheme.dockSpacing"),
                         1)
        self.assertEqual(self.dock_block.count("radius: canopyTheme.cornerRadius"),
                         1)
        self.assertEqual(self.dock_block.count("anchors.bottomMargin: 22"), 1)

    def test_dock_tile_order_and_count_are_unchanged(self):
        lists = re.findall(r"model: canopyApprovedMode\s*\?\s*\[(.*?)\]\s*:\s*\[(.*?)\]",
                           self.dock_block, re.S)
        self.assertEqual(len(lists), 1)
        approved = re.findall(r'\{ title: "([^"]+)" \}', lists[0][0])
        fallback = re.findall(r'\{ title: "([^"]+)" \}', lists[0][1])
        self.assertEqual(approved, list(APPROVED_DOCK_TITLES))
        self.assertEqual(fallback, list(FALLBACK_DOCK_TITLES))
        self.assertEqual(self.dock_block.count("delegate: DockTile {"), 1)
        self.assertEqual(
            self.dock_block.count("previewActive: modelData.title === \"Files\" "
                                  "&& filesPreview.visible"), 1)

    def test_dock_block_fingerprint_is_unchanged(self):
        self.assertTrue(self.main.endswith("\n}\n"))
        self.assertEqual(fnv1a64(self.dock_block.encode("ascii")),
                         APPROVED_DOCK_FNV64)

    # ---- untouched neighbours --------------------------------------------
    def test_no_dock_tile_byte_changed(self):
        # DOCK_TILE_GIT_BLOB_SHA1 is the settled dock's committed-blob pin,
        # imported rather than restated: this change adds no new digest pin.
        self.assertEqual(
            git_blob_sha1(committed("prototype/classic/DockTile.qml")),
            DOCK_TILE_GIT_BLOB_SHA1)
        self.assertEqual(
            git_blob_sha1(DOCK_TILE.read_bytes().replace(bytes((13, 10)),
                                                        bytes((10,)))),
            DOCK_TILE_GIT_BLOB_SHA1)

    def test_quick_controls_overlay_is_not_modified_by_this_change(self):
        overlay = QUICK_CONTROLS.read_text(encoding="utf-8")
        self.assertNotIn("canopyQuickControlsAffordance", overlay)
        self.assertNotIn("openQuickControls", overlay)
        for kept in ('objectName: "canopyQuickControlsOverlay"',
                     "property bool opened: false",
                     "function openControls()",
                     "function claimOverlayFocus()",
                     "property int overlayPriority: 1000"):
            with self.subTest(kept=kept):
                self.assertIn(kept, overlay)
        # The overlay still declares no z value; stacking stays with the one
        # order the host injects.
        self.assertNotIn("z:", overlay)

    def test_main_qml_does_not_create_a_second_overlay_or_panel(self):
        for forbidden in ("QuickControlsOverlay {", "SettingsPanel {",
                          "component.create", "Qt.createComponent"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.main)
        # Unchanged host registration and panel sources stay outside this
        # change's two-file diff (reviewed on the PR); no new digest pin is
        # introduced here, so the tree's pin inventory stays closed.
        self.assertTrue(SETTINGS_PANEL.is_file())
        self.assertTrue(MAIN_CPP.is_file())

if __name__ == "__main__":
    unittest.main()
