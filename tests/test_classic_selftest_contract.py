"""Source contract for the two offscreen interaction self-tests.

These tests do not run Qt. They pin the wiring that makes the compiled checks
reachable from CI: both flags exist in the pure CLI registry and in main.cpp,
both report families print PASS/FAIL/DONE and return non-zero on a violation,
tools/ci/run_qt_tests.sh runs both offscreen under a ten second bound, and the
acceptance how-to lists both invocations.

The runtime behaviour itself is proven by executing the binary (see the PR
evidence); this file prevents the gate from silently losing a flag or a
failure path during a later refactor.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest
from tests.subtest_tables_support import assert_rows, require_each

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP, CLI_H, CI_SCRIPT, HOWTO = (
    ROOT / "prototype" / "classic" / "main.cpp",
    ROOT / "prototype" / "classic" / "cli_argument_validation.h",
    ROOT / "tools" / "ci" / "run_qt_tests.sh",
    ROOT / "docs" / "evidence" / "ACCEPTANCE_HOWTO.md",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def function_body(source: str, name: str) -> str:
    """Return the balanced-brace body of one C++ declaration."""
    match = re.search(r"\b" + re.escape(name) + r"\s*\([^;{}]*\)\s*(?:const\s*)?\{",
                      source)
    if not match:
        raise AssertionError("missing function " + name)
    brace, depth = source.index("{", match.start()), 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced function " + name)


class InteractionSelfTestSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main, cls.cli, cls.script, cls.howto = (
            read(MAIN_CPP),
            read(CLI_H),
            read(CI_SCRIPT),
            read(HOWTO),
        )
        cls.overlay, cls.menu = (
            function_body(cls.main, "runOverlayContractSelfTest"),
            function_body(cls.main, "runMenuContractSelfTest"),
        )
        cls.report = (function_body(cls.main, "check")
                      + function_body(cls.main, "finish"))
        cls.escape = function_body(cls.main, "sendEscapeKey")

    # ---- flags -----------------------------------------------------------
    def test_overlay_flag_is_registered_and_dispatched(self):
        self.assertIn('"--self-test-overlays"', self.cli)
        self.assertIn('args.contains(QStringLiteral("--self-test-overlays"))',
                      self.main)
        self.assertRegex(self.main,
                         r"runOverlayContractSelfTest\(\s*window,\s*"
                         r"\[&quickControlsPanel\]")
        self.assertRegex(self.main,
                         r"\[&settingsPanel\]\(\) \{ return settingsPanel\.get\(\); \}\)")

    def test_menu_flag_is_registered_and_dispatched(self):
        self.assertIn('"--self-test-menus"', self.cli)
        self.assertIn('args.contains(QStringLiteral("--self-test-menus"))',
                      self.main)
        self.assertIn("runMenuContractSelfTest(engine, nullptr)", self.main)

    def test_menu_self_test_runs_before_main_qml_loads(self):
        # A self-test that needs the whole desktop scene is not a bounded menu
        # classification check. It is instantiated against a fresh popup set.
        menu_at = self.main.index("runMenuContractSelfTest(engine, nullptr)")
        load_at = self.main.index(
            'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))')
        self.assertLess(menu_at, load_at)

    def test_cli_registry_declares_both_new_flags(self):
        match = re.search(
            r"std::array<std::string_view,\s*(\d+)>\s+kFlagOptions\s*=\s*\{(.*?)\};",
            self.cli, re.S)
        self.assertIsNotNone(match)
        block = match.group(2)
        self.assertIn('"--self-test-overlays"', block)
        self.assertIn('"--self-test-menus"', block)
        # The declared extent is the invariant std::array enforces, so assert it
        # against the entries actually listed rather than against a magic number
        # that every union of two flag-adding branches would have to bump.  The
        # floor records that both overlay/menu flags and the power-matrix flag
        # are still present: 46 before either branch, 48 after the union, 49
        # once the launcher lifecycle flag joined.
        entries = re.findall(r'"[^"]+"', block)
        self.assertEqual(len(entries), int(match.group(1)))
        self.assertGreaterEqual(int(match.group(1)), 48)

    # ---- report shape and failure path -----------------------------------
    def test_shared_report_prints_pass_fail_and_done(self):
        require_each(self, self.report, ('_PASS:"', '_FAIL:"', '_DONE:"', "return failures == 0 ? 0 : 1"))

    def test_overlay_self_test_stops_on_first_violation(self):
        # The report's non-zero branch is the exit status; no bypass.
        assert_rows(self, (
            ("return report.finish();", self.assertIn, lambda: "return report.finish();", lambda: self.overlay),
            ("self.overlay.count(\"return report.finish();\")", self.assertGreaterEqual, lambda: self.overlay.count("return report.finish();"), lambda: 5),
            ("return 0;", self.assertNotIn, lambda: "return 0;", lambda: self.overlay.replace("return 0 :", "")),
        ))

    def test_menu_self_test_returns_nonzero_on_violation(self):
        assert_rows(self, (
            ("return report.finish();", self.assertIn, lambda: "return report.finish();", lambda: self.menu),
            ("QStringLiteral(\"SELFTEST_MENUS\")", self.assertIn, lambda: 'QStringLiteral("SELFTEST_MENUS")', lambda: self.menu),
            ("disabledActs", self.assertIn, lambda: "disabledActs", lambda: self.menu),
            ("missingReasons", self.assertIn, lambda: "missingReasons", lambda: self.menu),
        ))

    # ---- overlay assertions ---------------------------------------------
    def test_overlay_checks_exactly_one_open_after_each_open(self):
        assert_rows(self, (
            ("openCount() == 1", self.assertIn, lambda: "openCount() == 1", lambda: self.overlay),
            ("exactlyOne(quick)", self.assertIn, lambda: "exactlyOne(quick)", lambda: self.overlay),
            ("exactlyOne(launcher)", self.assertIn, lambda: "exactlyOne(launcher)", lambda: self.overlay),
            ("exactlyOne(settings)", self.assertIn, lambda: "exactlyOne(settings)", lambda: self.overlay),
            ("exactlyOne(notifications)", self.assertIn, lambda: "exactlyOne(notifications)", lambda: self.overlay),
            ("opening notifications closed the launcher", self.assertIn, lambda: "opening notifications closed the launcher", lambda: self.overlay),
            ("opening settings closed notifications", self.assertIn, lambda: "opening settings closed notifications", lambda: self.overlay),
            ("escape closed quick controls", self.assertIn, lambda: "escape closed quick controls", lambda: self.overlay),
        ))

    def test_overlay_checks_escape_precedence_and_window_survival(self):
        assert_rows(self, (
            ("Qt::Key_Escape", self.assertIn, lambda: "Qt::Key_Escape", lambda: self.escape),
            ("sendEscapeKey(window)", self.assertIn, lambda: "sendEscapeKey(window)", lambda: self.overlay),
            ("escape closed only the topmost menu", self.assertIn, lambda: "escape closed only the topmost menu", lambda: self.overlay),
            ("window survived the menu escape", self.assertIn, lambda: "window survived the menu escape", lambda: self.overlay),
            ("window survived the overlay escape", self.assertIn, lambda: "window survived the overlay escape", lambda: self.overlay),
            ("window->isVisible()", self.assertIn, lambda: "window->isVisible()", lambda: self.overlay),
        ))

    def test_overlay_checks_focus_restoration(self):
        assert_rows(self, (
            ("previousFocusItem", self.assertIn, lambda: "previousFocusItem", lambda: self.overlay),
            ("focus rests on the Files dock tile", self.assertIn, lambda: "focus rests on the Files dock tile", lambda: self.overlay),
            ("focus returned to the dock tile", self.assertIn, lambda: "focus returned to the dock tile", lambda: self.overlay),
        ))

    # ---- menu assertions -------------------------------------------------
    def test_menu_checks_acts_discloses_and_reasons(self):
        assert_rows(self, (
            ("property(\"outcome\")", self.assertIn, lambda: 'property("outcome")', lambda: self.menu),
            ("QStringLiteral(\"acts\")", self.assertIn, lambda: 'QStringLiteral("acts")', lambda: self.menu),
            ("QStringLiteral(\"discloses\")", self.assertIn, lambda: 'QStringLiteral("discloses")', lambda: self.menu),
            ("property(\"disclosure\")", self.assertIn, lambda: 'property("disclosure")', lambda: self.menu),
            ("every ACTS item is enabled", self.assertIn, lambda: "every ACTS item is enabled", lambda: self.menu),
            ("every DISCLOSES item has a non-empty reason", self.assertIn, lambda: "every DISCLOSES item has a non-empty reason", lambda: self.menu),
            ("no DISCLOSES item is enabled", self.assertIn, lambda: "no DISCLOSES item is enabled", lambda: self.menu),
        ))

    # ---- CI and how-to ---------------------------------------------------
    def test_ci_builds_the_compiled_shell_and_runs_both_flags(self):
        assert_rows(self, (
            ("canopy-classic-spike --parallel", self.assertIn, lambda: "canopy-classic-spike --parallel", lambda: self.script),
            ("--self-test-overlays SELFTEST_OVERLAYS", self.assertIn, lambda: "--self-test-overlays SELFTEST_OVERLAYS", lambda: self.script),
            ("--self-test-menus SELFTEST_MENUS", self.assertIn, lambda: "--self-test-menus SELFTEST_MENUS", lambda: self.script),
            ("QT_QPA_PLATFORM=offscreen", self.assertIn, lambda: "QT_QPA_PLATFORM=offscreen", lambda: self.script),
            ("timeout 10", self.assertIn, lambda: "timeout 10", lambda: self.script),
            ("${marker}_DONE: checks=", self.assertIn, lambda: "${marker}_DONE: checks=", lambda: self.script),
            ("${marker}_FAIL:", self.assertIn, lambda: "${marker}_FAIL:", lambda: self.script),
        ))

    def test_ci_rejects_empty_or_incomplete_reports(self):
        assert_rows(self, (
            ("zero assertions", self.assertIn, lambda: "zero assertions", lambda: self.script),
            ("did not print a complete", self.assertIn, lambda: "did not print a complete", lambda: self.script),
            ("exceeded its 10 second bound", self.assertIn, lambda: "exceeded its 10 second bound", lambda: self.script),
        ))

    def test_acceptance_howto_lists_both_invocations(self):
        assert_rows(self, (
            ("--self-test-overlays", self.assertIn, lambda: "--self-test-overlays", lambda: self.howto),
            ("--self-test-menus", self.assertIn, lambda: "--self-test-menus", lambda: self.howto),
            ("SELFTEST_OVERLAYS_DONE", self.assertIn, lambda: "SELFTEST_OVERLAYS_DONE", lambda: self.howto),
            ("SELFTEST_MENUS_DONE", self.assertIn, lambda: "SELFTEST_MENUS_DONE", lambda: self.howto),
        ))


if __name__ == "__main__":
    unittest.main()
