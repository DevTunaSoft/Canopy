"""The Files sidebar's Trash row: one click, one honest outcome.

The row used to be swapped for the home folder: clicking "Preview Trash"
navigated to home while the row highlighted and the heading read "Trash". On a
real system with items in the trash that showed the wrong folder and said
nothing. This module proves the two outcomes the row may now have, and that
neither of them is the old one.

Two layers, both behavioural - the module pins no source text:

1. ``TrashRowSentenceTests`` executes ``openTrash()`` from the real
   PreviewWindow.qml under ``node`` with a stubbed model, so each arm (no
   location / target refused / opened) runs. The negative control is the old
   behaviour: the section was marked *before* the move succeeded.
2. ``TrashRowCompiledTests`` drives the row's own ``clicked`` handler in the
   compiled shell (``CANOPY_CLASSIC_BINARY``). The fixture manufactures the old
   outcome first and proves its own check rejects it, so the check cannot pass
   by being unable to fail.

Not covered: a pointer click at screen coordinates, a screen reader, and the
Linux guest. A green run is not visual acceptance.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
    from tests.qml_source_support import qml_function
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
    from qml_source_support import qml_function

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "prototype" / "classic"
WINDOW = (SOURCE / "PreviewWindow.qml").read_text(encoding="utf-8")
NO_LOCATION = "Trash — this session names no trash folder"
UNREADABLE = "Trash — the trash folder cannot be read in this session"
BINARY = os.environ.get("CANOPY_CLASSIC_BINARY", "")


def run_js(program: str):
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("node is not installed")
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "trash_row.js"
        script.write_text(program, encoding="utf-8")
        completed = run_required([node, str(script)], 60,
                                 label="node running the Trash row arms")
    if completed.returncode != 0:
        raise AssertionError("node refused the QML function: "
                             + completed.stderr.strip()[:400])
    return json.loads(completed.stdout)


class TrashRowSentenceTests(unittest.TestCase):
    """``openTrash()`` executed, one case per fact the row can meet."""

    def _after_click(self, trash_path, accepts):
        program = "\n".join((
            "const preview = {",
            "  trashPath: %s," % json.dumps(trash_path),
            "  sectionStatus: \"stale sentence from the previous row\",",
            "  currentSection: \"Home\",",
            "  navigated: null,",
            "  navigate: function (path) { this.navigated = path; return %s; }"
            % ("true" if accepts else "false"),
            "};",
            qml_function(WINDOW, "openTrash"),
            "const opened = openTrash();",
            "console.log(JSON.stringify({",
            "  opened: opened, status: preview.sectionStatus,",
            "  section: preview.currentSection, navigated: preview.navigated",
            "}));",
        ))
        return run_js(program)

    def test_no_location_refuses_by_name_and_stays_put(self):
        out = self._after_click("", accepts=True)
        self.assertFalse(out["opened"])
        self.assertEqual(out["status"], NO_LOCATION)
        # The row must not be marked for a folder it did not open.
        self.assertNotEqual(out["section"], "Trash")
        self.assertIsNone(out["navigated"], "no path may be attempted")

    def test_a_refused_target_names_the_folder_not_a_failed_launch(self):
        out = self._after_click("/home/tester/.local/share/Trash/files", accepts=False)
        self.assertFalse(out["opened"])
        self.assertEqual(out["status"], UNREADABLE)
        self.assertNotEqual(out["section"], "Trash")
        # The model was asked for the trash folder itself, never for home.
        self.assertEqual(out["navigated"], "/home/tester/.local/share/Trash/files")
        self.assertNotIn("installed", out["status"])

    def test_an_opened_trash_marks_the_section_and_says_nothing(self):
        out = self._after_click("/home/tester/.local/share/Trash/files", accepts=True)
        self.assertTrue(out["opened"])
        self.assertEqual(out["status"], "")
        self.assertEqual(out["section"], "Trash")
        self.assertEqual(out["navigated"], "/home/tester/.local/share/Trash/files")

    def test_negative_control_the_old_mapping_is_gone(self):
        # The defect, as source text: Trash was folded into the home branch.
        self.assertNotIn('|| name === "Trash"', WINDOW)
        # And QML derives no trash location of its own; the host names it.
        self.assertNotIn("Trash/files", WINDOW)
        self.assertNotIn(".local/share", WINDOW)

    def test_recent_and_starred_do_not_show_home_under_their_own_name(self):
        # Same defect in the same function: two rows with no model behind them.
        for name, sentence in (
                ("Recent", "Recent — this session does not track recent files"),
                ("Starred", "Starred — this session does not track starred files")):
            with self.subTest(name=name):
                program = "\n".join((
                    "const fileModel = { homePath: \"/home/tester\" };",
                    "const preview = {",
                    "  trashPath: \"\", sectionStatus: \"\",",
                    "  currentSection: \"Home\", selectedFolder: \"Desktop\",",
                    "  navigated: null,",
                    "  setSearch: function () {},",
                    "  navigate: function (path) { this.navigated = path;",
                    "    return true; },",
                    "  openTrash: function () { throw new Error(\"wrong arm\"); }",
                    "};",
                    qml_function(WINDOW, "navigateSection"),
                    "const moved = navigateSection(%s);" % json.dumps(name),
                    "console.log(JSON.stringify({ moved: moved,",
                    "  status: preview.sectionStatus, section: preview.currentSection,",
                    "  navigated: preview.navigated }));",
                ))
                out = run_js(program)
                self.assertFalse(out["moved"])
                self.assertIsNone(out["navigated"], "home is not a substitute")
                self.assertNotEqual(out["section"], name)
                self.assertEqual(out["status"], sentence)


class TrashRowCompiledTests(unittest.TestCase):
    """The real row, clicked, in the compiled shell."""

    def test_one_click_on_the_trash_row_has_one_honest_outcome(self):
        if not BINARY:
            self.skipTest("set CANOPY_CLASSIC_BINARY to the built "
                          "canopy-classic-spike")
        completed = run_required(
            [BINARY, "--self-test-files-trash-row"], 90,
            label="compiled Trash row click fixture", text=False,
            # A Windows GUI-subsystem build writes nothing to a redirected
            # stderr unless Qt is told the handle is real.
            env=dict(os.environ, QT_ASSUME_STDERR_HAS_CONSOLE="1"))
        output = (completed.stdout or b"").decode("utf-8", "replace")
        output += (completed.stderr or b"").decode("utf-8", "replace")
        self.assertEqual(completed.returncode, 0, output[-1200:])
        # The fixture proves its own check can fail before trusting it.
        self.assertIn("TRASH_ROW_FIXTURE_PASS", output)
        self.assertIn("SELF_TEST_PASS: Trash row leads to", output)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
