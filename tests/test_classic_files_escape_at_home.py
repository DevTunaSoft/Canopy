"""Cold Escape for the Files window: the close key must not need a folder.

The only `Escape`/`Backspace` handler in `PreviewWindow.qml` used to hang on
`fileList`, which is `visible: currentPath !== homePath`. The Files window
opens at home, so the list is hidden and the handler could never run: Escape
did nothing and only `Ctrl+W` closed the window. That is the "works only after
something else warmed the state" class — the same shape as the `Ctrl+Alt+S`
defect, one view down.

Three layers keep it fixed:

* this module's source checks (always run, no Qt needed): one handler, on the
  root, in the block the accessibility gate pins;
* `tools/qa/classic_keyboard_accessibility_gate.py`: the `files_escape` step
  is backed by `FILES_ESCAPE_AT_HOME_PASS` from the compiled fixture below,
  not by the `Ctrl+W` marker it used to reuse;
* the compiled fixture `--self-test-files-escape-at-home` (run here only when
  a built binary is present): a real `QKeyEvent` delivered to the window in a
  process that never entered a folder.

A green source check is not compiled Qt evidence and not desktop acceptance.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
WINDOW = ROOT / "prototype" / "classic" / "PreviewWindow.qml"
BUILD_DIRS = (ROOT / "build" / "classic", ROOT / "build")
BINARY_NAMES = ("canopy-classic-spike", "canopy-classic-spike.exe")
APPROVED = ROOT / "prototype" / "classic" / "assets" / "approved"
MARKER = "FILES_ESCAPE_AT_HOME_PASS: root Escape closed Files at home"

ROOT_HANDLER = ("    focus: visible\n"
                "    Keys.onEscapePressed: preview.requestClose()")


def _find_binary() -> Path | None:
    override = os.environ.get("CANOPY_CLASSIC_BINARY")
    if override and Path(override).is_file():
        return Path(override)
    for directory in BUILD_DIRS:
        for name in BINARY_NAMES:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


class FilesEscapeSourceTests(unittest.TestCase):
    """Host-runnable: the handler is on the root, exactly once."""

    @classmethod
    def setUpClass(cls):
        cls.text = WINDOW.read_text(encoding="utf-8")

    def test_root_owns_the_close_key(self):
        self.assertIn(ROOT_HANDLER, self.text)

    def test_exactly_one_escape_handler_and_it_is_not_the_list(self):
        self.assertEqual(self.text.count("Keys.onEscapePressed"), 1)
        self.assertEqual(self.text.count("Keys.onPressed"), 1)
        handler_at = self.text.index("Keys.onEscapePressed")
        list_at = self.text.index("id: fileList")
        self.assertLess(handler_at, list_at,
                        "the close key must be declared before the list body")

    def test_the_list_no_longer_carries_a_key_handler(self):
        start = self.text.index("id: fileList")
        end = self.text.index("delegate: Item {", start)
        block = self.text[start:end]
        self.assertNotIn("Keys.on", block)

    def test_backspace_still_cannot_navigate_at_home(self):
        # The guard is the reason the handler can live on the root: Backspace
        # is path-dependent, Escape is not.
        self.assertIn("event.key === Qt.Key_Backspace && preview.canGoUp",
                      self.text)


class FilesEscapeGateContractTests(unittest.TestCase):
    """Host-runnable: the gate pins placement and the real-key marker."""

    def test_gate_source_contract_passes_for_this_tree(self):
        from tools.qa import classic_keyboard_accessibility_gate as gate
        result = gate.inspect_source(ROOT)
        self.assertEqual(result["status"], "PASS", result["missing"])

    def test_gate_step_is_backed_by_the_cold_process_marker(self):
        from tools.qa import classic_keyboard_accessibility_gate as gate
        evidence = dict((step_id, (invocation, marker))
                        for step_id, invocation, marker
                        in gate.COMPILED_STEP_EVIDENCE)
        invocation, marker = evidence["files_escape"]
        self.assertEqual(invocation, "escape")
        self.assertTrue(marker.startswith("FILES_ESCAPE_AT_HOME_PASS"))
        self.assertIn(marker, gate.COMPILED_ESCAPE_MARKERS)


class FilesEscapeCompiledTests(unittest.TestCase):
    """Compiled: a real QKeyEvent closes Files at home."""

    @classmethod
    def setUpClass(cls):
        binary = _find_binary()
        if binary is None:
            raise unittest.SkipTest(
                "no built canopy-classic-spike (set CANOPY_CLASSIC_BINARY or "
                "configure build/classic)")
        cls.binary = binary

    def test_escape_closes_files_without_entering_a_folder(self):
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_FORCE_STDERR_LOGGING"] = "1"
        env.pop("DISPLAY", None)
        completed = run_required(
            [str(self.binary), "--approved-art-dir", str(APPROVED),
             "--self-test-approved", "--self-test-files-escape-at-home"],
            60, cwd=str(self.binary.parent), text=False, env=env,
            label="files escape at home fixture")
        output = (completed.stdout or b"") + (completed.stderr or b"")
        decoded = output.decode("utf-8", "replace")
        self.assertEqual(completed.returncode, 0, decoded[-600:])
        self.assertIn(MARKER, decoded)


if __name__ == "__main__":
    unittest.main()
