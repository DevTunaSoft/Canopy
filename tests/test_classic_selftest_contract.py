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
        # are still present: 46 before either branch, 48 after the union.
        entries = re.findall(r'"[^"]+"', block)
        self.assertEqual(len(entries), int(match.group(1)))
        self.assertGreaterEqual(int(match.group(1)), 48)

    # ---- report shape and failure path -----------------------------------
    def test_shared_report_prints_pass_fail_and_done(self):
        self.assertIn('_PASS:"', self.report)
        self.assertIn('_FAIL:"', self.report)
        self.assertIn('_DONE:"', self.report)
        self.assertIn("return failures == 0 ? 0 : 1", self.report)

    def test_overlay_self_test_stops_on_first_violation(self):
        self.assertIn("return report.finish();", self.overlay)
        self.assertGreaterEqual(self.overlay.count("return report.finish();"), 5)
        # The report's non-zero branch is the exit status; no bypass.
        self.assertNotIn("return 0;", self.overlay.replace("return 0 :", ""))

    def test_menu_self_test_returns_nonzero_on_violation(self):
        self.assertIn("return report.finish();", self.menu)
        self.assertIn('QStringLiteral("SELFTEST_MENUS")', self.menu)
        self.assertIn("disabledActs", self.menu)
        self.assertIn("missingReasons", self.menu)

    # ---- overlay assertions ---------------------------------------------
    def test_overlay_checks_exactly_one_open_after_each_open(self):
        self.assertIn("openCount() == 1", self.overlay)
        self.assertIn("exactlyOne(quick)", self.overlay)
        self.assertIn("exactlyOne(launcher)", self.overlay)
        self.assertIn("exactlyOne(settings)", self.overlay)
        self.assertIn("exactlyOne(notifications)", self.overlay)
        self.assertIn("opening notifications closed the launcher", self.overlay)
        self.assertIn("opening settings closed notifications", self.overlay)
        self.assertIn("escape closed quick controls", self.overlay)

    def test_overlay_checks_escape_precedence_and_window_survival(self):
        self.assertIn("Qt::Key_Escape", self.escape)
        self.assertIn("sendEscapeKey(window)", self.overlay)
        self.assertIn("escape closed only the topmost menu", self.overlay)
        self.assertIn("window survived the menu escape", self.overlay)
        self.assertIn("window survived the overlay escape", self.overlay)
        self.assertIn("window->isVisible()", self.overlay)

    def test_overlay_checks_focus_restoration(self):
        self.assertIn("previousFocusItem", self.overlay)
        self.assertIn("focus rests on the Files dock tile", self.overlay)
        self.assertIn("focus returned to the dock tile", self.overlay)

    # ---- menu assertions -------------------------------------------------
    def test_menu_checks_acts_discloses_and_reasons(self):
        self.assertIn('property("outcome")', self.menu)
        self.assertIn('QStringLiteral("acts")', self.menu)
        self.assertIn('QStringLiteral("discloses")', self.menu)
        self.assertIn('property("disclosure")', self.menu)
        self.assertIn("every ACTS item is enabled", self.menu)
        self.assertIn("every DISCLOSES item has a non-empty reason", self.menu)
        self.assertIn("no DISCLOSES item is enabled", self.menu)

    # ---- CI and how-to ---------------------------------------------------
    def test_ci_builds_the_compiled_shell_and_runs_both_flags(self):
        self.assertIn("canopy-classic-spike --parallel", self.script)
        self.assertIn("--self-test-overlays SELFTEST_OVERLAYS", self.script)
        self.assertIn("--self-test-menus SELFTEST_MENUS", self.script)
        self.assertIn("QT_QPA_PLATFORM=offscreen", self.script)
        self.assertIn("timeout 10", self.script)
        self.assertIn("${marker}_DONE: checks=", self.script)
        self.assertIn("${marker}_FAIL:", self.script)

    def test_ci_rejects_empty_or_incomplete_reports(self):
        self.assertIn("zero assertions", self.script)
        self.assertIn("did not print a complete", self.script)
        self.assertIn("exceeded its 10 second bound", self.script)

    def test_acceptance_howto_lists_both_invocations(self):
        self.assertIn("--self-test-overlays", self.howto)
        self.assertIn("--self-test-menus", self.howto)
        self.assertIn("SELFTEST_OVERLAYS_DONE", self.howto)
        self.assertIn("SELFTEST_MENUS_DONE", self.howto)


if __name__ == "__main__":
    unittest.main()
