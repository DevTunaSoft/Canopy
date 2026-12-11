"""Source contracts for the Classic quick-controls pointer affordance.

Why this gate exists
--------------------
At trunk ``51be4015`` the panel that reports network, sound, power and session
could only be opened with ``Ctrl+Alt+Q``. ``prototype/classic/main.cpp``
registers ``canopyQuickControlsOverlay`` hidden and wires that one shortcut;
``Main.qml`` declared no pointer affordance at all, so a mouse user could not
reach the panel. Nothing was zero-sized, unparented or buried by a z-order: the
declaration was simply absent (the PR that adds it is still open).

This module is a read-only source contract over committed working-tree bytes.
It does not build Qt, does not run a compositor, and makes no screen-reader or
Mint-acceptance claim. ``audit()`` is the one place the rules live; the
negative-control tests mutate the real bytes and prove the gate fails when the
affordance is hidden, removed, or disconnected from the host bridge.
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
MAIN_CPP = CLASSIC / "main.cpp"
DOCK_TILE = CLASSIC / "DockTile.qml"
QUICK_CONTROLS = CLASSIC / "QuickControlsOverlay.qml"

AFFORDANCE_ID = "id: quickControlsAffordance"
AFFORDANCE_OBJECT = 'objectName: "canopyQuickControlsAffordance"'
AFFORDANCE_START = "    Button {\n        id: quickControlsAffordance"
DOCK_START = "    Rectangle {\n        id: dock"
OPENER_START = "    function openQuickControls() {"

APPROVED_DOCK_TITLES = ("Browser", "Mail", "Files", "Calendar", "Photos",
                        "Music", "Terminal", "Settings")
FALLBACK_DOCK_TITLES = ("Files", "Browser", "Settings", "Photos", "Terminal",
                        "Trash")


def committed(relative):
    """Committed bytes, so core.autocrlf cannot masquerade as a change."""
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "show", "HEAD:" + relative], timeout=60)


def block(source, start_marker, end_marker="\n    }\n"):
    """Return the item/function starting at start_marker, braces balanced by reread."""
    start = source.index(start_marker)
    end = source.index(end_marker, start) + len(end_marker)
    return source[start:end]


def affordance(source):
    return block(source, AFFORDANCE_START)


def opener(source):
    return block(source, OPENER_START)


def dock_block(source):
    return source[source.index(DOCK_START):-1]


def audit(source, cpp):
    """Every rule the affordance must satisfy. Empty list means the gate passes."""
    problems = []

    # -- existence, placement, visibility --------------------------------
    if AFFORDANCE_START not in source:
        return ["affordance missing from Main.qml"]
    pill = affordance(source)
    if AFFORDANCE_OBJECT not in pill:
        problems.append("affordance has no stable objectName")
    if AFFORDANCE_ID not in pill:
        problems.append("affordance has no id")
    if re.search(r"^\s*visible:\s*false\s*$", pill, re.M):
        problems.append("affordance is hidden (visible: false)")
    if re.search(r"^\s*opacity:\s*0(\.0*)?\s*$", pill, re.M):
        problems.append("affordance is transparent (opacity: 0)")
    if re.search(r"^\s*width:\s*0\s*$", pill, re.M) or \
            re.search(r"^\s*height:\s*0\s*$", pill, re.M):
        problems.append("affordance is zero-sized")

    dock_at = source.index(DOCK_START)
    pill_at = source.index(AFFORDANCE_START)
    if pill_at > dock_at:
        problems.append("affordance is declared inside/after the pinned dock block")
    if "canopyQuickControlsAffordance" in dock_block(source):
        problems.append("affordance leaked into the frozen dock fingerprint")
    if pill_at < source.index("Wallpaper {"):
        problems.append("affordance is painted behind the wallpaper")
    if "anchors.left: dock.right" not in pill:
        problems.append("affordance is not anchored beside the dock")
    if "anchors.verticalCenter: dock.verticalCenter" not in pill:
        problems.append("affordance is not in the dock's band")

    # -- one stacking authority ------------------------------------------
    if re.search(r"^\s*z:\s*\S", pill, re.M):
        problems.append("affordance declares its own z")
    if "overlayPriority" in pill or "escapePrecedence" in pill:
        problems.append("affordance declares an overlay rank")

    # -- the click reaches the same bridge the keyboard uses --------------
    if "onClicked: if (visible) root.openQuickControls()" not in pill:
        problems.append("click does not call root.openQuickControls()")
    if OPENER_START not in source:
        problems.append("openQuickControls() is missing")
        body = ""
    else:
        body = opener(source)
    if "canopyQuickControls.open()" not in body:
        problems.append("opener does not call canopyQuickControls.open()")
    if "CANOPY_QUICK_CONTROLS_UNAVAILABLE" not in body:
        problems.append("opener does not fail closed when the bridge is absent")
    if "root.contentItem" in body:
        problems.append("opener walks a tree it cannot see")

    # -- accessibility ----------------------------------------------------
    if "activeFocusOnTab: true" not in pill:
        problems.append("affordance is not reachable with Tab")
    if 'Accessible.name: "Quick controls"' not in pill:
        problems.append("affordance has no accessible name")
    if "Accessible.description:" not in pill:
        problems.append("affordance does not announce what it opens")
    # One press action, not two. QQuickAbstractButton already publishes
    # "Press" through its own accessible interface; declaring
    # Accessible.onPressAction as well is what made AT read
    # "Press, Set Focus, Press" for both dock capsules.
    if re.search(r"^\s*Accessible\.onPressAction\s*:", pill, re.M):
        problems.append("affordance declares a second screen-reader press action")
    label_text = pill[pill.index("contentItem: Label {"):]
    labels = re.findall(r'text: "([^"]+)"', label_text)
    if not labels or labels[0].lower() not in "quick controls":
        problems.append("visible label is not contained in the accessible name")

    # -- host side --------------------------------------------------------
    if "class QuickControlsBridge final : public QObject" not in cpp:
        problems.append("host bridge class missing")
    if "Q_INVOKABLE bool open()" not in cpp:
        problems.append("host bridge has no open() invokable")
    if 'QMetaObject::invokeMethod(m_overlay, "openControls"' not in cpp:
        problems.append("host bridge does not call the panel's openControls()")
    if 'QStringLiteral("canopyQuickControls"), &quickControlsBridge' not in cpp:
        problems.append("host bridge is not registered as canopyQuickControls")
    if "quickControlsBridge.attach(quickControlsOverlay);" not in cpp:
        problems.append("host bridge is never attached to the created overlay")
    else:
        attach = cpp.index("quickControlsBridge.attach(quickControlsOverlay);")
        create = cpp.index("quickControlsOverlay = qobject_cast<QQuickItem *>(")
        if attach < create:
            problems.append("host bridge attaches before the overlay exists")
    if 'QKeySequence(QStringLiteral("Ctrl+Alt+Q"))' not in cpp:
        problems.append("keyboard shortcut was removed")
    if "quickControlsBridge.toggle()" not in cpp:
        problems.append("keyboard shortcut bypasses the one bridge")

    # -- nothing else moved ------------------------------------------------
    if fnv1a64(dock_block(source).encode("ascii")) != APPROVED_DOCK_FNV64:
        problems.append("dock fingerprint moved")
    if "QuickControlsOverlay {" in source:
        problems.append("Main.qml instantiates a second overlay")
    return problems


class QuickControlsAffordanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = MAIN_QML.read_text(encoding="utf-8")
        cls.cpp = MAIN_CPP.read_text(encoding="utf-8")
        cls.pill = affordance(cls.main)
        cls.opener = opener(cls.main)

    # ---- exists and is visible -----------------------------------------
    def test_affordance_is_declared_in_main_qml(self):
        self.assertIn(AFFORDANCE_OBJECT, self.main)
        self.assertIn(AFFORDANCE_ID, self.main)

    def test_affordance_is_visible_by_default(self):
        self.assertNotRegex(self.pill, r"^\s*visible:\s*false\s*$")
        self.assertNotRegex(self.pill, r"^\s*opacity:\s*0(\.0*)?\s*$")
        self.assertIn("height: canopyTheme.barHeight", self.pill)
        self.assertNotRegex(self.pill, r"^\s*width:\s*0\s*$")

    def test_affordance_sits_beside_the_dock_not_inside_it(self):
        self.assertLess(self.main.index(AFFORDANCE_START),
                        self.main.index(DOCK_START))
        self.assertNotIn("canopyQuickControlsAffordance", dock_block(self.main))
        self.assertIn("anchors.left: dock.right", self.pill)
        self.assertIn("anchors.verticalCenter: dock.verticalCenter", self.pill)

    def test_affordance_paints_above_the_wallpaper_and_declares_no_z(self):
        self.assertGreater(self.main.index(AFFORDANCE_START),
                           self.main.index("Wallpaper {"))
        self.assertNotRegex(self.pill, r"^\s*z:\s*\S")
        self.assertNotIn("overlayPriority", self.pill)
        self.assertNotIn("escapePrecedence", self.pill)

    # ---- the click uses the one bridge ---------------------------------
    def test_click_calls_the_qml_opener(self):
        self.assertIn("onClicked: if (visible) root.openQuickControls()",
                      self.pill)

    def test_opener_calls_the_host_bridge(self):
        self.assertIn("canopyQuickControls.open()", self.opener)
        self.assertNotIn("root.contentItem", self.opener)

    def test_opener_fails_closed_without_the_bridge(self):
        self.assertIn("typeof canopyQuickControls !== \"undefined\"",
                      self.opener)
        self.assertIn("CANOPY_QUICK_CONTROLS_UNAVAILABLE", self.opener)
        self.assertIn("return false", self.opener)

    def test_host_bridge_calls_the_same_entry_point_as_the_shortcut(self):
        overlay = QUICK_CONTROLS.read_text(encoding="utf-8")
        self.assertIn("function openControls()", overlay)
        self.assertIn("function toggleControls()", overlay)
        self.assertIn('QMetaObject::invokeMethod(m_overlay, "openControls"',
                      self.cpp)

    def test_host_bridge_is_registered_and_attached_after_creation(self):
        self.assertIn("class QuickControlsBridge final : public QObject",
                      self.cpp)
        self.assertIn("Q_INVOKABLE bool open()", self.cpp)
        self.assertIn(
            'QStringLiteral("canopyQuickControls"), &quickControlsBridge',
            self.cpp)
        attach = self.cpp.index("quickControlsBridge.attach(quickControlsOverlay);")
        create = self.cpp.index("quickControlsOverlay = qobject_cast<QQuickItem *>(")
        self.assertGreater(attach, create)

    def test_keyboard_path_still_works_through_the_one_bridge(self):
        self.assertIn('QKeySequence(QStringLiteral("Ctrl+Alt+Q"))', self.cpp)
        self.assertIn("quickControlsBridge.toggle()", self.cpp)
        self.assertIn("&QShortcut::activated", self.cpp)

    # ---- accessibility --------------------------------------------------
    def test_affordance_is_tab_reachable(self):
        self.assertIn("activeFocusOnTab: true", self.pill)
        self.assertIn("hoverEnabled: true", self.pill)
        self.assertIn("ToolTip.visible: hovered || activeFocus", self.pill)

    def test_affordance_has_accessible_name_and_description(self):
        self.assertIn('Accessible.name: "Quick controls"', self.pill)
        self.assertIn(
            'Accessible.description: "Open network, sound, power and session '
            'controls"', self.pill)

    def test_visible_label_is_part_of_the_accessible_name(self):
        label_item = self.pill[self.pill.index("contentItem: Label {"):]
        labels = re.findall(r'text: "([^"]+)"', label_item)
        names = re.findall(r'Accessible\.name: "([^"]+)"', self.pill)
        self.assertEqual(labels, ["Controls"])
        self.assertEqual(names, ["Quick controls"])
        self.assertIn(labels[0].lower(), names[0].lower())

    def test_affordance_exposes_exactly_one_screen_reader_press_action(self):
        """The button's own accessible interface is the only press action.

        Declaring Accessible.onPressAction as well gave AT two identical
        "Press" entries ("Press, Set Focus, Press"), and the second one fired
        even while the control was invisible. The activation lives in
        onClicked, which every path - pointer, Space, Enter and the single
        Press action - lands in, and which refuses while the control is not
        visible. tests/test_classic_interaction_semantics.py measures that
        against a real QAccessibleInterface; this is the source contract.
        """
        self.assertNotRegex(self.pill, r"(?m)^\s*Accessible\.onPressAction\s*:")
        self.assertIn("onClicked: if (visible) root.openQuickControls()",
                      self.pill)

    def test_affordance_never_steals_focus_on_startup(self):
        for forbidden in ("focus: true", "forceActiveFocus", "activeFocus = true"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.pill)

    # ---- the dock did not move -----------------------------------------
    def test_dock_fingerprint_is_unchanged(self):
        self.assertTrue(self.main.endswith("\n}\n"))
        self.assertEqual(fnv1a64(dock_block(self.main).encode("ascii")),
                         APPROVED_DOCK_FNV64)

    def test_dock_width_still_derives_from_the_tile_row_only(self):
        dock = dock_block(self.main)
        self.assertEqual(dock.count(
            "width: Math.min(root.width - 32, dockRow.implicitWidth "
            "+ 2 * canopyTheme.dockPadding)"), 1)
        self.assertEqual(dock.count("height: canopyTheme.dockSize"), 1)
        self.assertEqual(dock.count("spacing: canopyTheme.dockSpacing"), 1)
        self.assertEqual(dock.count("anchors.bottomMargin: 22"), 1)

    def test_dock_tile_order_and_count_are_unchanged(self):
        dock = dock_block(self.main)
        # The model is the filtered composition: the declared candidates live
        # above the pinned block and the population policy decides which of
        # them are drawn. Both are checked, so neither list can drift.
        self.assertEqual(
            dock.count("model: canopyApprovedMode\n"
                       "                    ? root.approvedDockTiles\n"
                       "                    : root.previewDockTiles"), 1)
        approved = re.findall(
            r'\{ title: "([^"]+)" \}',
            self.main[self.main.index(
                "readonly property var approvedDockCandidates: ["):
                self.main.index("]", self.main.index(
                    "readonly property var approvedDockCandidates: ["))])
        fallback = re.findall(
            r'\{ title: "([^"]+)" \}',
            self.main[self.main.index(
                "readonly property var previewDockCandidates: ["):
                self.main.index("]", self.main.index(
                    "readonly property var previewDockCandidates: ["))])
        self.assertEqual(approved, list(APPROVED_DOCK_TITLES))
        self.assertEqual(fallback, list(FALLBACK_DOCK_TITLES))
        self.assertEqual(dock.count("delegate: DockTile {"), 1)

    def test_dock_tile_asset_bytes_are_still_frozen(self):
        self.assertEqual(
            git_blob_sha1(committed("prototype/classic/DockTile.qml")),
            DOCK_TILE_GIT_BLOB_SHA1)
        self.assertEqual(
            git_blob_sha1(DOCK_TILE.read_bytes().replace(b"\r\n", b"\n")),
            DOCK_TILE_GIT_BLOB_SHA1)

    def test_the_full_gate_passes_on_the_real_tree(self):
        self.assertEqual(audit(self.main, self.cpp), [])

    # ---- negative controls: the gate must fail when the pill is gone ----
    def test_negative_control_hidden_pill_fails(self):
        hidden = self.main.replace(
            '        Accessible.name: "Quick controls"\n',
            '        visible: false\n        Accessible.name: "Quick controls"\n', 1)
        self.assertNotEqual(hidden, self.main)
        self.assertIn("affordance is hidden (visible: false)",
                      audit(hidden, self.cpp))

    def test_negative_control_removed_pill_fails(self):
        removed = self.main.replace(self.pill, "", 1)
        self.assertNotEqual(removed, self.main)
        self.assertEqual(audit(removed, self.cpp),
                         ["affordance missing from Main.qml"])

    def test_negative_control_disconnected_click_fails(self):
        dead = self.main.replace(
            "onClicked: if (visible) root.openQuickControls()",
            "onClicked: {}", 1)
        self.assertNotEqual(dead, self.main)
        self.assertIn("click does not call root.openQuickControls()",
                      audit(dead, self.cpp))

    def test_negative_control_unregistered_bridge_fails(self):
        unregistered = self.cpp.replace(
            'engine.rootContext()->setContextProperty(\n'
            '        QStringLiteral("canopyQuickControls"), &quickControlsBridge);\n',
            "", 1)
        self.assertNotEqual(unregistered, self.cpp)
        self.assertIn("host bridge is not registered as canopyQuickControls",
                      audit(self.main, unregistered))


if __name__ == "__main__":
    unittest.main()
