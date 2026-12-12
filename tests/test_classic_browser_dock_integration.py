"""Source contracts for the Browser dock -> host GIO launcher bridge.

Workstream A second app. These are source-level invariants, not runtime Qt
tests: the compiled self-tests are exercised by the classic-qt CI workflow.
The bridge must reuse the already-validated SystemAppLauncher adapter, accept
only the exact frozen ``Browser`` dock label, and leave all QML/artwork bytes
untouched.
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


class ClassicBrowserDockIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = (SOURCE / "main.cpp").read_text(encoding="utf-8")
        cls.launcher_h = (SOURCE / "SystemAppLauncher.h").read_text(encoding="utf-8")
        cls.launcher_cpp = (SOURCE / "SystemAppLauncher.cpp").read_text(encoding="utf-8")

    def test_browser_dock_reuses_validated_host_launcher(self):
        cpp = self.cpp
        self.assertIn("class BrowserDockLaunchBridge final : public QObject", cpp)
        self.assertIn('if (name != QStringLiteral("Browser"))', cpp)
        self.assertIn("m_launcher.launchOutcome(name)", cpp)
        self.assertIn(
            "QObject::connect(browserLaunchTile, SIGNAL(activated(QString)),",
            cpp,
        )
        self.assertIn("browserBridge, SLOT(activate(QString)))", cpp)
        self.assertIn("CANOPY_BROWSER_DOCK_NATIVE_LAUNCH_CONNECTED", cpp)
        # The exact-name allowlist still lives only in SystemAppLauncher.
        self.assertIn("candidates.value(dockName)", self.launcher_cpp)
        self.assertIn('QStringLiteral("Browser")', self.launcher_cpp)

    def test_browser_is_removed_from_direct_connect_loop(self):
        cpp = self.cpp
        self.assertIn(
            'if (name == QStringLiteral("Files") || name == QStringLiteral("Browser"))',
            cpp,
        )
        # No second launch path: no shell, argv builder or new GIO code.
        # One child exists in the shell, and it is the argv-only status probe
        # (tests/test_c100_probe_consumption.py); the Browser dock still has no
        # second launch path of its own.
        for forbidden in ("build_launch_argv", "gio launch",
                          "g_app_info_launch"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, cpp)
        self.assertEqual(cpp.count("QProcess probe;"), 1)
        self.assertNotIn("startDetached", cpp,
                         "the one probe child is never detached")

    def test_fail_closed_user_visible_refusal(self):
        cpp = self.cpp
        self.assertIn("CANOPY_BROWSER_DOCK_LAUNCH_REFUSED", cpp)
        self.assertIn("CANOPY_BROWSER_DOCK_STATUS_UNAVAILABLE", cpp)
        # The failure sentence is composed once, from the tile's own label, by
        # the launcher's answer (see tests/test_c100_dock_activation_actions).
        # The bridge must answer through it rather than hardcode a sentence
        # that cannot distinguish "failed" from "absent" from "not opted in".
        self.assertIn("launchRefusalSentence(m_launcher, name)", cpp)
        composer = (SOURCE / "DockRefusalText.cpp").read_text(encoding="utf-8")
        self.assertIn('return name + QStringLiteral(" could not be launched")',
                      composer)
        # One surface: the dock card, never the launcher footer.
        body = cpp[cpp.index("class BrowserDockLaunchBridge final : public QObject"):]
        body = body[:body.index("\n};")]
        self.assertIn("m_disclosure->show(", body)
        self.assertNotIn('setProperty("selectionMessage"', body)
        overlay = (SOURCE / "LauncherOverlay.qml").read_text(encoding="utf-8")
        self.assertIn('objectName: "canopyLauncherStatus"', overlay)
        self.assertIn("launcher.selectionMessage", overlay)

    def test_browser_compiled_selftests_exposed(self):
        cpp = self.cpp
        for marker in (
            "--self-test-browser-dock-status",
            "--self-test-browser-dock-fixture",
            "BROWSER_DOCK_STATUS_FIXTURE_PASS",
            "BROWSER_DOCK_WITHHELD_FIXTURE_PASS",
            "BROWSER_DOCK_LAUNCH_FIXTURE_PASS",
            "BROWSER_DOCK_FIXTURE_FAIL: unknown action accepted",
            "BROWSER_DOCK_FIXTURE_FAIL: refusal not visible to user",
            'QStringLiteral("Browser;echo bad")',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, cpp)

    def test_frozen_visual_dock_and_assets_unchanged(self):
        # read_text() normalises newlines so this is stable on LF CI / CRLF host.
        main = (SOURCE / "Main.qml").read_text(encoding="utf-8")
        start = main.index("    Rectangle {\n        id: dock")
        self.assertEqual(fnv1a64(main[start:-1].encode("ascii")),
                         APPROVED_DOCK_FNV64)
        self.assertIn('signal activated(string applicationName)',
                      (SOURCE / "DockTile.qml").read_text(encoding="utf-8"))
        # No Browser-specific visual behaviour was introduced in the frozen QML.
        self.assertIn('if (applicationName === "Files")', main)
        self.assertNotIn('applicationName === "Browser"', main)


if __name__ == "__main__":
    unittest.main()
