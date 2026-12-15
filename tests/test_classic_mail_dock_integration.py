"""Source contracts for the Mail dock -> host GIO launcher bridge.

Workstream A third app. These are source-level invariants, not runtime Qt
tests: the compiled self-tests and isolated GIO fixture are exercised by the
classic-qt CI workflow. The bridge must reuse the already-validated
SystemAppLauncher adapter, accept only the exact frozen ``Mail`` dock label,
and leave all QML/artwork bytes untouched.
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
class ClassicMailDockIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = (SOURCE / "main.cpp").read_text(encoding="utf-8")
        cls.launcher_cpp = (SOURCE / "SystemAppLauncher.cpp").read_text(encoding="utf-8")

    def test_mail_dock_reuses_validated_host_launcher(self):
        cpp = self.cpp
        # The exact-name allowlist still lives only in SystemAppLauncher.
        assert_rows(self, (
            ("line 31", self.assertIn, lambda: 'class MailDockLaunchBridge final : public QObject', lambda: cpp),
            ("line 32", self.assertIn, lambda: 'if (name != QStringLiteral("Mail"))', lambda: cpp),
            ("line 33", self.assertIn, lambda: 'm_launcher.launchOutcome(name)', lambda: cpp),
            ("line 34", self.assertIn, lambda: 'QObject::connect(mailLaunchTile, SIGNAL(activated(QString)),', lambda: cpp),
            ("line 38", self.assertIn, lambda: 'mailBridge, SLOT(activate(QString)))', lambda: cpp),
            ("line 39", self.assertIn, lambda: 'CANOPY_MAIL_DOCK_NATIVE_LAUNCH_CONNECTED', lambda: cpp),
            ("line 41", self.assertIn, lambda: 'candidates.value(dockName)', lambda: self.launcher_cpp),
            ("line 42", self.assertIn, lambda: 'QStringLiteral("Mail")', lambda: self.launcher_cpp),
        ))

    def test_mail_is_removed_from_direct_connect_loop(self):
        cpp = self.cpp
        self.assertIn('if (name == QStringLiteral("Mail"))', cpp)
        # No second launch path: no shell, argv builder or new GIO code. One
        # child exists in the shell and it is the argv-only status probe
        # (tests/test_c100_probe_consumption.py).
        for forbidden in ("build_launch_argv", "gio launch",
                          "g_app_info_launch"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, cpp)
        self.assertEqual(cpp.count("QProcess probe;"), 1)
        self.assertNotIn("startDetached", cpp,
                         "the one probe child is never detached")

    def test_fail_closed_user_visible_refusal(self):
        cpp = self.cpp
        assert_rows(self, (
            ("line 60", self.assertIn, lambda: 'CANOPY_MAIL_DOCK_LAUNCH_REFUSED', lambda: cpp),
            ("line 61", self.assertIn, lambda: 'CANOPY_MAIL_DOCK_STATUS_UNAVAILABLE', lambda: cpp),
            ("line 62", self.assertIn, lambda: 'QStringLiteral("Mail could not be launched")', lambda: cpp),
        ))
        # One surface: the dock card, never the launcher footer.
        body = cpp[cpp.index("class MailDockLaunchBridge final : public QObject"):]
        body = body[:body.index("\n};")]
        assert_rows(self, (
            ("line 66", self.assertIn, lambda: 'm_disclosure->show(', lambda: body),
            ("line 67", self.assertNotIn, lambda: 'setProperty("selectionMessage"', lambda: body),
        ))
        overlay = (SOURCE / "LauncherOverlay.qml").read_text(encoding="utf-8")
        assert_rows(self, (
            ("line 69", self.assertIn, lambda: 'objectName: "canopyLauncherStatus"', lambda: overlay),
            ("line 70", self.assertIn, lambda: 'launcher.selectionMessage', lambda: overlay),
        ))

    def test_mail_compiled_selftests_exposed(self):
        cpp = self.cpp
        for marker in (
            "--self-test-mail-dock-status",
            "--self-test-mail-dock-fixture",
            "MAIL_DOCK_STATUS_FIXTURE_PASS",
            "MAIL_DOCK_WITHHELD_FIXTURE_PASS",
            "MAIL_DOCK_LAUNCH_FIXTURE_PASS",
            "MAIL_DOCK_FIXTURE_FAIL: unknown action accepted",
            "MAIL_DOCK_FIXTURE_FAIL: refusal not visible to user",
            'QStringLiteral("Mail;echo bad")',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, cpp)

    def test_ci_exercises_isolated_mail_gio_fixture(self):
        workflow = (ROOT / ".github" / "workflows" / "classic-qt.yml").read_text(
            encoding="utf-8")
        # Mail exists only in the approved eight-icon dock; the fixture must
        # request that same frozen visual mode without editing any QML.
        assert_rows(self, (
            ("line 90", self.assertIn, lambda: '--self-test-mail-dock-fixture', lambda: workflow),
            ("line 91", self.assertIn, lambda: '--self-test-mail-dock-status', lambda: workflow),
            ("line 92", self.assertIn, lambda: 'mail-dock-launch-marker', lambda: workflow),
            ("line 93", self.assertIn, lambda: 'thunderbird.desktop', lambda: workflow),
            ("line 96", self.assertIn, lambda: 'prototype/classic/assets/approved --self-test-mail-dock-fixture', lambda: workflow),
            ("line 100", self.assertIn, lambda: 'tests.test_classic_mail_dock_integration', lambda: workflow),
        ))

    def test_frozen_visual_dock_and_assets_unchanged(self):
        main = (SOURCE / "Main.qml").read_text(encoding="utf-8")
        start = main.index("    Rectangle {\n        id: dock")
        # No Mail-specific visual behaviour was introduced in the frozen QML.
        assert_rows(self, (
            ("line 105", self.assertEqual, lambda: fnv1a64(main[start:-1].encode('ascii')), lambda: APPROVED_DOCK_FNV64),
            ("line 107", self.assertIn, lambda: 'signal activated(string applicationName)', lambda: (SOURCE / 'DockTile.qml').read_text(encoding='utf-8')),
            ("line 110", self.assertIn, lambda: 'if (applicationName === "Files")', lambda: main),
            ("line 111", self.assertNotIn, lambda: 'applicationName === "Mail"', lambda: main),
        ))


if __name__ == "__main__":
    unittest.main()
