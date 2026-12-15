"""Source contracts for the opt-in native app launcher on the Classic Qt port.

These are not Qt runtime tests. They guard that the ported GIO launcher stays
host-owned, opt-in and shell-free, and that the frozen visual dock is untouched.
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


from tests.subtest_tables_support import assert_rows
class ClassicDesktopIntegrationTests(unittest.TestCase):
    def test_host_launcher_files_exist(self):
        for name in ("SystemAppLauncher.h", "SystemAppLauncher.cpp"):
            with self.subTest(name=name):
                self.assertTrue((SOURCE / name).is_file())

    def test_launcher_is_gio_based_opt_in_and_shell_free(self):
        header = (SOURCE / "SystemAppLauncher.h").read_text(encoding="utf-8")
        cpp = (SOURCE / "SystemAppLauncher.cpp").read_text(encoding="utf-8")
        assert_rows(self, (
            ("line 29", self.assertIn, lambda: 'g_desktop_app_info_new', lambda: cpp),
            ("line 30", self.assertIn, lambda: 'g_app_info_should_show', lambda: cpp),
            ("line 31", self.assertIn, lambda: 'g_app_info_launch', lambda: cpp),
            ("line 32", self.assertIn, lambda: 'm_enabled', lambda: header),
            ("line 33", self.assertNotIn, lambda: 'QProcess', lambda: header + cpp),
        ))
        # One child exists in the shell, and it is the argv-only status probe
        # (tests/test_c100_probe_consumption.py): no dock launch spawns.
        main_cpp = (SOURCE / "main.cpp").read_text(encoding="utf-8")
        self.assertEqual(main_cpp.count("QProcess probe;"), 1)
        self.assertNotIn("startDetached", main_cpp,
                         "the one probe child is never detached")
        self.assertIn("SYSTEM_APP_LAUNCH_TEST_PASS", main_cpp)

    def test_fixed_allowlist_only(self):
        cpp = (SOURCE / "SystemAppLauncher.cpp").read_text(encoding="utf-8")
        for name in ("Browser", "Mail", "Files", "Calendar",
                     "Photos", "Music", "Terminal", "Settings"):
            self.assertIn(f'QStringLiteral("{name}")', cpp)
        self.assertIn("candidates.value(dockName)", cpp)

    def test_cmake_builds_and_links_gio(self):
        text = (SOURCE / "CMakeLists.txt").read_text(encoding="utf-8")
        assert_rows(self, (
            ("line 51", self.assertIn, lambda: 'find_package(PkgConfig QUIET)', lambda: text),
            ("line 52", self.assertIn, lambda: 'gio-unix-2.0', lambda: text),
            ("line 53", self.assertIn, lambda: 'SystemAppLauncher.cpp SystemAppLauncher.h', lambda: text),
            ("line 54", self.assertIn, lambda: 'PkgConfig::GIO_UNIX', lambda: text),
            ("line 55", self.assertIn, lambda: 'CANOPY_HAVE_GIO', lambda: text),
            ("line 56", self.assertIn, lambda: 'disabled fallback', lambda: text),
        ))

    def test_main_exposes_flag_selftests_and_bridge(self):
        cpp = (SOURCE / "main.cpp").read_text(encoding="utf-8")
        for marker in ("--enable-system-apps",
                       "--self-test-system-apps",
                       "--self-test-system-apps-fixture",
                       "--self-test-system-apps-capability",
                       "--self-test-launcher-launch-fixture",
                       "SYSTEM_APP_LAUNCH_FIXTURE_PASS",
                       "SYSTEM_APP_LAUNCH_TEST_PASS",
                       "canopySystemLauncher",
                       "canopySystemLaunchEnabled",
                       "SIGNAL(activated(QString))",
                       "SLOT(launch(QString))",
                       "LAUNCHER_LAUNCH_FIXTURE_PASS",
                       "CANOPY_FILES_DOCK_NATIVE_LAUNCH_CONNECTED",
                       "CANOPY_FILES_DOCK_LAUNCH_REFUSED",
                       "--self-test-files-dock-status",
                       "--self-test-files-dock-fixture",
                       "FILES_DOCK_STATUS_FIXTURE_PASS",
                       "FILES_DOCK_PREVIEW_FIXTURE_PASS"):
            with self.subTest(marker=marker):
                self.assertIn(marker, cpp)

    def test_launcher_overlay_uses_host_launcher_first(self):
        overlay = (SOURCE / "LauncherOverlay.qml").read_text(encoding="utf-8")
        # The no-bridge sentence is one arm of the derived line, not a constant
        # printed after a failed canLaunch() lookup.
        assert_rows(self, (
            ("line 83", self.assertIn, lambda: 'canopySystemLaunchEnabled && canopySystemLauncher.launch(name)', lambda: overlay),
            ("line 84", self.assertIn, lambda: 'applicationSelected(name)', lambda: overlay),
            ("line 87", self.assertIn, lambda: 'return name + " is not connected in this preview"', lambda: overlay),
            ("line 88", self.assertIn, lambda: 'selectionMessage = launchRefusalLine(name)', lambda: overlay),
        ))

    def test_frozen_visual_dock_unchanged(self):
        # read_text() uses universal newlines, so this holds on both LF CI and
        # CRLF Windows checkouts. Raw-byte blob hashes do not (core.autocrlf).
        main = (SOURCE / "Main.qml").read_text(encoding="utf-8")
        start = main.index("    Rectangle {\n        id: dock")
        self.assertEqual(fnv1a64(main[start:-1].encode("ascii")),
                         APPROVED_DOCK_FNV64)


    def test_files_dock_reuses_host_launcher_without_visual_edits(self):
        # One frozen dock interaction is adapted in C++ only: no QML,
        # icon, wallpaper, geometry, font or colour is touched.
        cpp = (SOURCE / "main.cpp").read_text(encoding="utf-8")
        # One child exists in the shell, and it is the argv-only status probe
        # (tests/test_c100_probe_consumption.py): the Files dock calls the host
        # launcher in process and still has no argv builder or GIO of its own.
        assert_rows(self, (
            ("line 103", self.assertIn, lambda: 'class FilesDockLaunchBridge final : public QObject', lambda: cpp),
            ("line 104", self.assertIn, lambda: 'SIGNAL(activated(QString))', lambda: cpp),
            ("line 105", self.assertIn, lambda: 'SLOT(activate(QString))', lambda: cpp),
            ("line 106", self.assertIn, lambda: 'if (name != QStringLiteral("Files"))', lambda: cpp),
            ("line 107", self.assertIn, lambda: 'm_launcher.launchOutcome(name)', lambda: cpp),
            ("line 108", self.assertIn, lambda: 'setProperty("selectionMessage"', lambda: cpp),
            ("line 109", self.assertIn, lambda: '"openLauncher"', lambda: cpp),
            ("line 113", self.assertEqual, lambda: cpp.count('QProcess probe;'), lambda: 1),
        ))
        self.assertNotIn("startDetached", cpp,
                         "the one probe child is never detached")
        assert_rows(self, (
            ("line 116", self.assertNotIn, lambda: 'build_launch_argv', lambda: cpp),
            ("line 117", self.assertNotIn, lambda: 'gio launch', lambda: cpp),
        ))
        overlay = (SOURCE / "LauncherOverlay.qml").read_text(encoding="utf-8")
        assert_rows(self, (
            ("line 119", self.assertIn, lambda: 'objectName: "canopyLauncherStatus"', lambda: overlay),
            ("line 120", self.assertIn, lambda: 'launcher.selectionMessage', lambda: overlay),
        ))


if __name__ == "__main__":
    unittest.main()
