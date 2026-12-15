"""Uncovered launcher lifecycle edges left by the T-D2 contract (host lane).

PR #1352 landed ``--self-test-launcher-lifecycle``: Ctrl+Space opens,
typing filters, Down/Up return to search, Return opens the Files
preview, the dock tile toggles it, a second Ctrl+Space *reopens* from
closed, and Escape from the search field closes. The overlays fixture
adds peer dismissal (notifications/settings) and quick-controls on its
own. Six lifecycle branches in ``LauncherOverlay.qml`` / ``Main.qml``
are wired in the shipped scene but executed by no compiled fixture:

1. toggle-close -- a second Ctrl+Space *while open* reaches
   ``toggleLauncher()``'s ``if (opened) closeLauncher()`` branch. Both
   real Ctrl+Space sends in the lifecycle fixture start closed, and
   the launcher-state probe toggles only from closed.
2. grid-focus keys -- ``Keys.onEscapePressed`` /
   ``Keys.onReturnPressed`` on the launcher grid itself. The fixture
   sends Down then Up (focus back in search) before Return, and its
   Escape runs with search focus.
3. backdrop click -- the scrim ``MouseArea`` ``onClicked`` close. No
   compiled fixture sends a mouse event to the launcher backdrop.
4. sibling detach -- ``watchSiblingOverlays()`` dismissing the
   launcher when quick-controls opens over it. The overlays fixture
   opens quick-controls only after asserting zero overlays open.
5. launcher handback recording -- ``claimOverlayFocus()`` storing the
   dock tile in ``previousFocusItem``. The overlays fixture reads that
   property for settings; no fixture reads it for the launcher.
6. dock reattach indicator -- ``previewActive`` on the Files tile
   after the *launcher* Return path. The screenshot self-test checks
   it for dock clicks; the lifecycle fixture checks only visibility.

This module pins both halves so neither can drift silently: the QML
wiring of each branch, and the compiled fixtures' continued absence
of an execution (a fixture that gains one must retire the matching
pin here). The compiled legs run the real spike binary through
``run_bounded`` and require complete PASS reports with no gap label;
when no binary exists they skip naming the artifact and its build
command, following ``test_classic_host_self_test_rows``. Behaviour of
the six branches themselves is proven only when a fixture drives
them; this file claims wiring and measured absence, nothing more.
"""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from tests.subtest_tables_support import forbid_each, require_each

try:
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # imported from inside tests/
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_CPP = CLASSIC / "main.cpp"
LAUNCHER_QML = CLASSIC / "LauncherOverlay.qml"
MAIN_QML = CLASSIC / "Main.qml"
BUILD_DIRS = (ROOT / "build" / "classic", ROOT / "build")
BINARY_NAMES = ("canopy-classic-spike", "canopy-classic-spike.exe")

# Report labels a future fixture would print for the gap branches. The
# compiled legs require today's reports to contain none of them. The
# handback needle names the launcher specifically: the overlays report
# already prints "settings recorded the dock tile as previous focus".
GAP_LABELS = (
    "toggle closes",
    "second Ctrl+Space closes",
    "grid Escape",
    "grid Return",
    "backdrop",
    "sibling",
    "quick controls dismiss",
    "launcher recorded",
    "launcher previous focus",
    "previewActive",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def function_body(source: str, name: str) -> str:
    """Balanced-brace body of one QML/C++ function, as in the T-D2 contract."""
    match = re.search(r"\b" + re.escape(name) + r"\s*\([^;{}]*\)\s*\{", source)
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


def find_binary() -> Path | None:
    override = os.environ.get("CANOPY_CLASSIC_BINARY")
    if override and Path(override).is_file():
        return Path(override)
    for directory in BUILD_DIRS:
        for name in BINARY_NAMES:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


class LauncherLifecycleGapSource(unittest.TestCase):
    """QML wiring for each gap, plus the fixtures' measured absence."""

    @classmethod
    def setUpClass(cls):
        cls.main = read(MAIN_CPP)
        cls.launcher = read(LAUNCHER_QML)
        cls.main_qml = read(MAIN_QML)
        cls.toggle = function_body(cls.launcher, "toggleLauncher")
        cls.sibling = function_body(cls.launcher, "watchSiblingOverlays")
        cls.claim = function_body(cls.launcher, "claimOverlayFocus")
        cls.lifecycle = function_body(cls.main, "runLauncherLifecycleSelfTest")
        cls.overlays = function_body(cls.main, "runOverlayContractSelfTest")
        grid_at = cls.launcher.index('objectName: "canopyLauncherGrid"')
        cls.grid = cls.launcher[grid_at:cls.launcher.index(
            'objectName: "canopyLauncherKeyHints"', grid_at)]

    def test_toggle_close_branch_is_wired(self):
        require_each(self, self.toggle, (
            "if (opened) closeLauncher()",
            "else openLauncher()",
        ))
        self.assertIn('sequence: "Ctrl+Space"', self.main_qml)
        self.assertIn("appLauncher.toggleLauncher()", self.main_qml)

    def test_no_fixture_toggles_from_open(self):
        # Both real Ctrl+Space sends in the lifecycle fixture start
        # closed: the first before any open, the second after Return
        # closed the launcher and the dock toggles ran.
        self.assertEqual(self.lifecycle.count("Qt::Key_Space"), 2)
        self.assertLess(self.lifecycle.index("Qt::Key_Space"),
                        self.lifecycle.index("Ctrl+Space opens the launcher"))
        self.assertLess(
            self.lifecycle.index("Return opens Files preview and closes launcher"),
            self.lifecycle.rindex("Qt::Key_Space"))
        self.assertNotIn("toggleLauncher", self.main)
        self.assertNotIn("Key_Space", self.overlays)

    def test_grid_focus_escape_and_return_are_wired(self):
        require_each(self, self.grid, (
            "Keys.onEscapePressed: launcher.closeLauncher()",
            "Keys.onReturnPressed",
            "launcher.chooseAt(launcher.selectedIndex)",
        ))

    def test_no_fixture_drives_keys_from_the_grid(self):
        # Down then Up hand focus back to search before Return, and the
        # only Escape follows the reopen with search focus.
        self.assertLess(self.lifecycle.index("Qt::Key_Down"),
                        self.lifecycle.index("Qt::Key_Up"))
        self.assertLess(self.lifecycle.index("Qt::Key_Up"),
                        self.lifecycle.index("Qt::Key_Return"))
        self.assertEqual(self.lifecycle.count("sendEscapeKey(window)"), 1)
        forbid_each(self, self.overlays, ("Key_Down", "Key_Return"))

    def test_backdrop_click_close_is_wired(self):
        self.assertEqual(self.launcher.count("MouseArea"), 1)
        require_each(self, self.launcher, (
            "onClicked: launcher.closeLauncher()",
            'color: "#690d1a2b"',
        ))

    def test_no_fixture_clicks_the_backdrop(self):
        self.assertNotIn("MouseArea", self.main)

    def test_sibling_detach_is_wired(self):
        require_each(self, self.sibling, (
            '"canopyQuickControlsOverlay"',
            "quick.openedChanged.connect",
            "if (quick.opened && launcher.opened)",
            "launcher.dismissLauncher()",
        ))
        self.assertIn("watchSiblingOverlays()", self.claim)

    def test_overlays_fixture_opens_quick_only_from_zero(self):
        # Quick-controls is exercised with no other overlay open, so
        # the sibling callback never sees both open at once.
        self.assertLess(
            self.overlays.index("no overlay remains open"),
            self.overlays.index('invokeNoArg(quick, "openControls")'))
        self.assertNotIn("watchSibling", self.main)

    def test_launcher_handback_recording_is_wired(self):
        require_each(self, self.claim, (
            "previousFocusItem = Window.window"
            " ? Window.window.activeFocusItem : null",
            "opened = true",
        ))
        self.assertIn("stack.owner = overlayId", self.claim)

    def test_no_fixture_reads_launcher_previous_focus(self):
        # Settings handback is read back in the overlays fixture; the
        # launcher's recorded item is read by no compiled fixture.
        self.assertIn('settings->property("previousFocusItem")', self.overlays)
        self.assertNotIn('launcher->property("previousFocusItem")', self.main)

    def test_dock_reattach_indicator_is_wired(self):
        self.assertIn(
            'previewActive: modelData.title === "Files"'
            " && filesPreview.visible",
            self.main_qml)

    def test_lifecycle_fixture_never_reads_preview_active(self):
        self.assertIn("preview->isVisible()", self.lifecycle)
        self.assertNotIn("previewActive", self.lifecycle)


@unittest.skipUnless(find_binary() is not None,
                     "no canopy-classic-spike binary under build/classic or "
                     "build (CANOPY_CLASSIC_BINARY unset); build with: "
                     "cmake -S prototype/classic -B build/classic "
                     "-DCANOPY_RUST_LAUNCH=OFF && "
                     "cmake --build build/classic --target canopy-classic-spike")
class LauncherLifecycleGapCompiledTests(unittest.TestCase):
    """Real runs: complete reports today, and no gap label in either."""

    @classmethod
    def setUpClass(cls):
        cls.binary = find_binary()

    def run_self_test(self, *arguments: str) -> str:
        environment = dict(os.environ)
        environment.setdefault("QT_QPA_PLATFORM", "offscreen")
        environment.setdefault("QT_FORCE_STDERR_LOGGING", "1")
        with tempfile.TemporaryDirectory() as lock:
            environment["CANOPY_SINGLE_INSTANCE_LOCK"] = str(
                Path(lock) / "canopy-classic-spike.lock")
            # The classic binary can launch applications, so its child
            # can spawn: run_bounded, never subprocess.run(timeout=).
            completed = run_bounded(
                [str(self.binary), *arguments], timeout=180,
                env=environment, text=False)
        output = (completed.stdout or b"") + (completed.stderr or b"")
        text = output.decode("utf-8", "replace").replace("\r\n", "\n")
        self.assertEqual(completed.returncode, 0,
                         f"binary={self.binary}\n{text[-3000:]}")
        return text

    def test_lifecycle_report_is_complete_and_gap_free(self):
        text = self.run_self_test("--self-test-launcher-lifecycle")
        self.assertIn(
            "SELFTEST_LAUNCHER_LIFECYCLE_DONE: checks=", text)
        self.assertIn("failures=0", text)
        for label in ("Ctrl+Space opens the launcher",
                      "Return opens Files preview and closes launcher",
                      "dock tile restores the preview",
                      "launcher reopens on second Ctrl+Space",
                      "focus returns to the dock tile"):
            with self.subTest(label=label):
                self.assertIn(label, text)
        forbid_each(self, text, GAP_LABELS)

    def test_overlays_report_is_complete_and_gap_free(self):
        text = self.run_self_test("--self-test-overlays")
        self.assertIn("SELFTEST_OVERLAYS_DONE: checks=", text)
        self.assertIn("failures=0", text)
        for label in ("launcher opens",
                      "opening notifications closed the launcher",
                      "quick controls open",
                      "escape closed quick controls"):
            with self.subTest(label=label):
                self.assertIn(label, text)
        forbid_each(self, text, GAP_LABELS)


if __name__ == "__main__":
    unittest.main()
