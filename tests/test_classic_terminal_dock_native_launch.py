"""Source contract for the last remaining Classic dock launch: Terminal.

The native result recorded a preview-only Terminal tile with a refusal footer
while a GIO ``konsole.desktop`` launch succeeded at all three tested sizes.
The frozen dock label must instead resolve through the one host-owned native
launcher when an installed desktop entry is available, or through the
documented launcher fallback with no refusal footer. These are source-level
invariants; compiled fixtures and CI continue to exercise the real GIO path.

Ported to the live plasma6 head surface: the head's TerminalDockLaunchBridge is
the later observed-launch implementation (native backend probe first, host-owned
GIO desktop entry second) rather than the retired classic-branch adapter. The
safety contract is unchanged: one frozen label, one host-owned launcher, truthful
outcomes, no second GIO path, and no launcher overlay used as an error surface.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_classic_dock_frozen import (
    APPROVED_DOCK_FNV64,
    fnv1a64,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "prototype" / "classic"
MAIN = SOURCE / "main.cpp"
DOC = SOURCE / "HOST_EVENT_BRIDGE.md"


def bridge_block(cpp):
    marker = "class TerminalDockLaunchBridge final : public QObject"
    if marker not in cpp:
        return ""
    return cpp.split(marker, 1)[1].split(
        "// Host-owned window-activation snapshot source", 1)[0]


def fixture_block(cpp):
    marker = "static bool runTerminalDockFixture("
    if marker not in cpp:
        return ""
    start = cpp.index(marker)
    end = cpp.find("\nstatic ", start + len(marker))
    return cpp[start:] if end < 0 else cpp[start:end]


def name_list_block(cpp, marker):
    if marker not in cpp:
        return ""
    return cpp.split(marker, 1)[1].split("};", 1)[0]


class ClassicTerminalDockNativeLaunchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN.read_text(encoding="utf-8")
        cls.doc = DOC.read_text(encoding="utf-8")
        cls.block = bridge_block(cls.cpp)
        cls.fixture = fixture_block(cls.cpp)

    def test_native_launch_uses_the_single_host_launcher(self):
        self.assertIn("class TerminalDockLaunchBridge final : public QObject",
                      self.cpp)
        self.assertTrue(self.block, "Terminal bridge block is missing")
        self.assertIn('name == QStringLiteral("Terminal")', self.block)
        self.assertIn("m_state.resolveActivation(", self.block)
        # The head observes the native backend first, then the one host-owned
        # desktop-entry launcher; there is still exactly one launcher service.
        self.assertIn("SystemAppLauncher &launcher", self.block)
        self.assertIn("m_launcher.canLaunch(name)", self.block)
        self.assertIn("m_launcher.launchOutcome(name)", self.block)
        self.assertIn("CANOPY_TERMINAL_DOCK_LAUNCH_REQUESTED", self.block)
        self.assertIn("CANOPY_TERMINAL_DOCK_REJECTED", self.block)
        self.assertNotIn("could not be launched", self.block)

    def test_documented_fallback_never_shows_a_refusal_footer(self):
        # On the head the launcher overlay is never an error surface: an
        # unresolvable Terminal reports on the dock capsule with the launcher's
        # own truthful reason, and a failed route is never called a success.
        for forbidden in ("openLauncher", "selectionMessage",
                          "showActivationStatus(", "activationRefusal("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.block)
        self.assertIn("CANOPY_TERMINAL_DOCK_UNAVAILABLE", self.block)
        self.assertIn("logDockActivated(name", self.block)
        self.assertIn('QStringLiteral("refused:no_terminal")', self.block)
        self.assertNotIn('name + QStringLiteral(" could not be launched")',
                         self.block)
        # The observed native route is tried before the desktop entry and a
        # spent route is never chained into a second unobserved spawn.
        self.assertLess(self.block.index("m_backend.open()"),
                        self.block.index("m_launcher.canLaunch(name)"))
        self.assertNotIn("QProcess", self.block)

    def test_terminal_is_wired_once_and_is_not_gated_preview_only(self):
        cpp = self.cpp
        remaining = name_list_block(
            cpp, "static const QStringList remainingDockNames = {")
        gated = name_list_block(cpp, "static const QStringList gatedDockNames = {")
        self.assertTrue(remaining and gated)
        self.assertNotIn('QStringLiteral("Terminal")', gated)
        self.assertIn('QStringLiteral("Terminal")', remaining)
        # The dedicated bridge owns Terminal; the generic remaining-app bridge
        # is never handed that frozen label.
        self.assertEqual(cpp.count("new TerminalDockLaunchBridge("), 1)
        self.assertIn('if (name == QStringLiteral("Terminal"))', cpp)
        self.assertIn("terminalDockBridge, SLOT(activate(QString))", cpp)
        self.assertLess(cpp.index("terminalDockBridge, SLOT(activate(QString))"),
                        cpp.index("auto *bridge = new RemainingDockLaunchBridge("))
        self.assertIn("CANOPY_TERMINAL_DOCK_NATIVE_LAUNCH_CONNECTED", cpp)

    def test_compiled_fixture_exposes_both_terminal_cases(self):
        cpp = self.cpp
        self.assertIn("static bool runTerminalDockFixture", cpp)
        for token in ('"--self-test-terminal-dock-status"',
                      '"--self-test-terminal-dock-fixture"',
                      'TERMINAL_DOCK_STATUS_FIXTURE_PASS',
                      'TERMINAL_DOCK_GIO_NO_CARD_FIXTURE_PASS',
                      'TERMINAL_DOCK_PROBE_FIXTURE_PASS',
                      'QStringLiteral(";echo bad")'):
            with self.subTest(token=token):
                self.assertIn(token, cpp)

    def test_native_result_and_fallback_are_documented(self):
        for token in ("konsole.desktop", "1920x1080", "1200x750", "760x500",
                      "documented fallback", "NOT_RUN", "SYNTHETIC",
                      "screen-reader", "no visual approval"):
            with self.subTest(token=token):
                self.assertIn(token, self.doc)

    def test_frozen_visual_dock_and_single_launch_path_unchanged(self):
        main = (SOURCE / "Main.qml").read_text(encoding="utf-8")
        start = main.index("    Rectangle {\n        id: dock")
        self.assertEqual(fnv1a64(main[start:-1].encode("ascii")),
                         APPROVED_DOCK_FNV64)
        for forbidden in ("g_app_info_launch", "gio launch", "QUrl(name)"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.cpp)
        # QProcess is used by the shared launcher elsewhere in this much larger
        # compiled file; the Terminal dock path itself never spawns directly.
        for region in (self.block, self.fixture):
            with self.subTest(region="terminal bridge/fixture"):
                self.assertNotIn("QProcess", region)


if __name__ == "__main__":
    unittest.main()
