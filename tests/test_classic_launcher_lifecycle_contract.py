"""Source contract for the launcher lifecycle self-test (T-D2, Classic Qt).

The compiled fixture --self-test-launcher-lifecycle drives the shipped
Ctrl+Space shortcut, typed search, filtered selection, Return into the
Files preview, the dock tile toggle and Escape dismissal against the
real QML scene. This module does not run Qt; it pins the wiring that
keeps that fixture reachable and honest: the flag is registered in the
pure CLI union and dispatched in main.cpp, the fixture judges scene
state (opened, searchQuery, filteredCount, preview visibility, focus)
rather than source text, and tools/ci/run_qt_tests.sh executes it
bounded with a complete-report requirement.

Behaviour is proven by executing the compiled binary; see the T-D2
evidence. This file prevents the gate from silently losing the flag,
a check step, or the failure path during a later refactor.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"
CLI_H = ROOT / "prototype" / "classic" / "cli_argument_validation.h"
MAIN_QML = ROOT / "prototype" / "classic" / "Main.qml"
CI_SCRIPT = ROOT / "tools" / "ci" / "run_qt_tests.sh"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def function_body(source: str, name: str) -> str:
    """Return the balanced-brace body of one C++ declaration.

    Anchored to the full name: a short name such as ``check`` would match
    the first ``report.check(...)`` call site (now the lifecycle fixture)
    instead of the declaration, so full-name anchoring is required here.
    """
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


class LauncherLifecycleSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = read(MAIN_CPP)
        cls.cli = read(CLI_H)
        cls.main_qml = read(MAIN_QML)
        cls.script = read(CI_SCRIPT)
        cls.lifecycle = function_body(cls.main, "runLauncherLifecycleSelfTest")
        cls.send_key = function_body(cls.main, "sendKeyPress")

    def test_flag_registered_and_dispatched(self):
        self.assertIn('"--self-test-launcher-lifecycle"', self.cli)
        self.assertIn(
            'args.contains(QStringLiteral("--self-test-launcher-lifecycle"))',
            self.main)
        self.assertIn("runLauncherLifecycleSelfTest(window)", self.main)

    def test_cli_union_extent_matches_entries(self):
        match = re.search(
            r"std::array<std::string_view,\s*(\d+)>\s+kFlagOptions\s*=\s*\{(.*?)\};",
            self.cli, re.S)
        self.assertIsNotNone(match)
        entries = re.findall(r'"[^"]+"', match.group(2))
        self.assertEqual(len(entries), int(match.group(1)))
        self.assertGreaterEqual(int(match.group(1)), 49)

    def test_shortcut_shipped_in_main_qml(self):
        # The fixture sends Ctrl+Space; the scene must own that shortcut.
        self.assertIn('sequence: "Ctrl+Space"', self.main_qml)
        self.assertIn("appLauncher.toggleLauncher()", self.main_qml)

    def test_fixture_sends_real_key_events(self):
        self.assertIn("QEvent::KeyPress", self.send_key)
        self.assertIn("QEvent::KeyRelease", self.send_key)
        self.assertIn("QCoreApplication::sendEvent(window", self.send_key)
        self.assertIn("Qt::Key_Space", self.lifecycle)
        self.assertIn("Qt::ControlModifier", self.lifecycle)
        self.assertIn("Qt::Key_Return", self.lifecycle)
        self.assertIn("sendEscapeKey(window)", self.lifecycle)

    def test_fixture_judges_scene_state(self):
        for token in (
            "SELFTEST_LAUNCHER_LIFECYCLE",
            "canopyApplicationLauncher",
            "canopyLauncherSearch",
            "canopyPreviewWindow",
            "filteredCount",
            "searchQuery",
            "selectedName",
            "preview->isVisible()",
            "activeFocusItem() == filesTile",
            "return report.finish();",
        ):
            self.assertIn(token, self.lifecycle, token)

    def test_fixture_stops_on_first_violation(self):
        self.assertGreaterEqual(
            self.lifecycle.count("return report.finish();"), 5)
        self.assertNotIn("return 0;", self.lifecycle.replace("return 0 :", ""))

    def test_ci_runs_lifecycle_bounded(self):
        self.assertIn(
            '--self-test-launcher-lifecycle SELFTEST_LAUNCHER_LIFECYCLE',
            self.script)
        self.assertIn("Launcher lifecycle contract", self.script)


if __name__ == "__main__":
    unittest.main()
