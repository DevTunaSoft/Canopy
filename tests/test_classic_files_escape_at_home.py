"""Cold Escape for the Files window: the close key must not need a folder.

`PreviewWindow.qml`'s only Escape handler used to hang on `fileList`, which is
`visible: currentPath !== homePath`: Files opens at home, so the list is hidden
and Escape did nothing while `Ctrl+W` still closed the window. The handler now
sits on the window root, where it receives the key that bubbles up from
whichever child has focus, and `--self-test-files-escape-at-home` sends a real
`QKeyEvent` to a process that never entered a folder.

The root block is pinned by `tools/qa/classic_keyboard_accessibility_gate.py`,
which also binds the `files_escape` step to the compiled marker below, so a
handler re-nested under the hidden list fails the gate before it can pass here.

A green source check is not compiled Qt evidence and not desktop acceptance.
"""

from __future__ import annotations

import os
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOW, APPROVED, MARKER = (
    ROOT / "prototype" / "classic" / "PreviewWindow.qml",
    ROOT / "prototype" / "classic" / "assets" / "approved",
    "FILES_ESCAPE_AT_HOME_PASS: root Escape closed Files at home",
)
ROOT_BLOCK = ("    focus: visible\n"
              "    Keys.onEscapePressed: preview.requestClose()")


def _built_binary() -> Path | None:
    override, builds, names = (
        os.environ.get("CANOPY_CLASSIC_BINARY"),
        (ROOT / "build" / "classic", ROOT / "build"),
        ("canopy-classic-spike", "canopy-classic-spike.exe"),
    )
    candidates = [Path(override)] if override else []
    return next((path for path in candidates + [d / n for d in builds for n in names]
                 if path.is_file()), None)


class FilesEscapeAtHomeTests(unittest.TestCase):
    """One handler, on the root, and a real key closing Files in a cold process."""

    @classmethod
    def setUpClass(cls):
        cls.window = WINDOW.read_text(encoding="utf-8")

    def test_the_root_owns_the_close_key_and_the_list_does_not(self):
        handler, listing = (
            self.window.index("Keys.onEscapePressed"),
            self.window.index("id: fileList"),
        )
        self.assertEqual(self.window.count("Keys.onEscapePressed"), 1)
        self.assertEqual(self.window.count("Keys.onPressed"), 1)
        self.assertIn(ROOT_BLOCK, self.window)
        self.assertLess(handler, listing, "the close key must precede the list")
        block = self.window[listing:self.window.index("delegate: Item {", listing)]
        self.assertNotIn("Keys.on", block, "the list must not own a key handler")
        # Backspace stays path-dependent, which is why the guard is on the root.
        self.assertIn("event.key === Qt.Key_Backspace && preview.canGoUp", self.window)
        # The gate binds this step to the marker the compiled fixture prints.
        from tools.qa import classic_keyboard_accessibility_gate as gate
        self.assertEqual(dict((step, invocation) for step, invocation, _
                              in gate.COMPILED_STEP_EVIDENCE)["files_escape"], "escape")
        self.assertIn(MARKER, gate.COMPILED_ESCAPE_MARKERS)
        self.assertEqual(gate.inspect_source(ROOT)["status"], "PASS")

    def test_escape_closes_files_without_entering_a_folder(self):
        binary = _built_binary()
        if binary is None:
            self.skipTest("no built canopy-classic-spike (configure build/classic)")
        from tools.qa import classic_keyboard_accessibility_gate as gate
        lines = gate._run_binary(
            binary,
            ("--approved-art-dir", str(APPROVED),
             "--self-test-approved", "--self-test-files-escape-at-home"),
            60, "files escape at home")
        self.assertTrue(gate._marker_present(lines, MARKER))


if __name__ == "__main__":
    unittest.main()
