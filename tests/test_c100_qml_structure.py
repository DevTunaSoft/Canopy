"""Contract and negative-control tests for ``tools/qa/structural_balance.py``.

The tool exists because a bad merge can leave a QML document with one brace
too many or too few and still look plausible to a reader.  The older
``brace_bounds`` helper in ``test_c100_overlay_registry_gate.py`` caught that
only when a class was instantiated, only for the roots it knew about, and only
in ``Main.qml``.  This module exercises the standalone check directly:

* synthetic documents prove that strings, template literals, comments, C++
  raw strings and character literals hide their delimiters;
* mutations of a real ``Main.qml`` copy prove that one removed or added brace
  is reported as a file, a line, and the lines around it;
* a duplicate ``id:`` fails, while an ``id:`` shadowing an outer id inside a
  ``delegate:``/``Component`` scope only warns;
* the current tree is scanned honestly.  If a checked-in file is already
  unbalanced, ``test_current_tree_has_no_structural_errors`` fails; the answer
  is to fix the file or report it, never to weaken this test.

Known blind spots are the tool's, and are asserted to be documented: QML/JS
regular-expression literals and C/C++ preprocessor branches are not lexed.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "qa" / "structural_balance.py"
CLASSIC = ROOT / "prototype" / "classic"

_spec = importlib.util.spec_from_file_location("structural_balance", TOOL)
assert _spec is not None and _spec.loader is not None
structural = importlib.util.module_from_spec(_spec)
sys.modules["structural_balance"] = structural
_spec.loader.exec_module(structural)


def analyze(source: str, name: str = "sample.qml"):
    return structural.analyze_source(source, name)


class TokenizerHidesNonCodeDelimiters(unittest.TestCase):
    """A brace inside text is not structure."""

    def test_qml_string_with_closing_brace_does_not_fail(self):
        source = 'Item {\n    text: "}"\n}\n'
        report = analyze(source)
        self.assertEqual(report.errors, [])

    def test_qml_string_with_open_brace_does_not_fail(self):
        source = 'Item {\n    text: "{"\n}\n'
        report = analyze(source)
        self.assertEqual(report.errors, [])

    def test_qml_escaped_quote_does_not_end_the_string(self):
        source = 'Item {\n    text: "a\\" } b"\n}\n'
        report = analyze(source)
        self.assertEqual(report.errors, [])

    def test_qml_line_comment_braces_are_ignored(self):
        source = "Item {\n    // } } } unbalanced in a comment\n}\n"
        report = analyze(source)
        self.assertEqual(report.errors, [])

    def test_qml_block_comment_braces_are_ignored(self):
        source = "Item {\n    /* { ( [ */\n}\n"
        report = analyze(source)
        self.assertEqual(report.errors, [])

    def test_qml_template_literal_braces_are_ignored(self):
        source = "Item {\n    property string s: `{ } ( [`\n}\n"
        report = analyze(source)
        self.assertEqual(report.errors, [])

    def test_qml_template_interpolation_is_still_code(self):
        source = "Item {\n    property string s: `v ${foo(1}`\n}\n"
        report = analyze(source)
        self.assertEqual(len(report.errors), 1)
        self.assertIn("closes '('", report.errors[0].message)
        self.assertEqual(report.errors[0].line, 2)

    def test_cpp_raw_string_with_braces_is_ignored(self):
        source = 'const char *qml = R"QML({{{{ ( ( [ )QML";\nint f() { return 0; }\n'
        report = analyze(source, "sample.cpp")
        self.assertEqual(report.errors, [])

    def test_cpp_raw_string_with_unbalanced_closers_is_ignored(self):
        source = 'const char *qml = R"QML(}}} ] ) )QML";\nint f() { return 0; }\n'
        report = analyze(source, "sample.cpp")
        self.assertEqual(report.errors, [])

    def test_prefixed_cpp_raw_string_is_ignored(self):
        source = 'const char8_t *qml = u8R"QML({{ )QML";\nint f() { return 0; }\n'
        report = analyze(source, "sample.cpp")
        self.assertEqual(report.errors, [])

    def test_cpp_char_literal_brace_is_ignored(self):
        source = "char open = '{';\nchar close = '}';\nint f() { return 0; }\n"
        report = analyze(source, "sample.cpp")
        self.assertEqual(report.errors, [])

    def test_cpp_line_comment_brace_is_ignored(self):
        source = "// } } } unbalanced in a comment\nint f() { return 0; }\n"
        report = analyze(source, "sample.cpp")
        self.assertEqual(report.errors, [])

    def test_cpp_string_brace_is_ignored(self):
        source = 'const char *s = "} { ) ]";\nint f() { return 0; }\n'
        report = analyze(source, "sample.cpp")
        self.assertEqual(report.errors, [])

    def test_masking_preserves_length_and_line_numbers(self):
        source = 'Item {\n    text: "}" // }\n}\n'
        masked = structural.mask_source(source, "qml")
        self.assertEqual(len(masked), len(source))
        self.assertEqual(masked.count("\n"), source.count("\n"))
        self.assertEqual(masked[source.index("}")], " ")
        self.assertEqual(masked[source.index("//") + 3], " ")


class BalanceReportsBraceLocations(unittest.TestCase):
    """A failure is a file, a line and the two lines around it."""

    def test_missing_closing_brace_reports_innermost_opener(self):
        source = "Rectangle {\n    Item {\n        id: panel\n"
        report = analyze(source)
        self.assertEqual(len(report.errors), 1)
        diagnostic = report.errors[0]
        self.assertEqual(diagnostic.kind, "balance")
        self.assertIn("unclosed", diagnostic.message)
        self.assertEqual(diagnostic.line, 2)
        context = structural.context_block(source, diagnostic.line)
        self.assertIn("Rectangle {", context)
        self.assertIn("id: panel", context)

    def test_extra_closing_brace_reports_first_unmatched_position(self):
        source = "Rectangle {\n    Item {\n    }\n}\n}\nItem {}\n"
        report = analyze(source)
        self.assertEqual(len(report.errors), 1)
        diagnostic = report.errors[0]
        self.assertEqual(diagnostic.line, 5)
        self.assertIn("unexpected", diagnostic.message)
        context = structural.context_block(source, diagnostic.line)
        self.assertIn("Item {}", context)
        self.assertIn("      4 | }", context)

    def test_mismatched_bracket_names_both_positions(self):
        source = "Item {\n    property var x: [1, 2}\n}\n"
        report = analyze(source)
        self.assertEqual(len(report.errors), 1)
        self.assertIn("'}' closes '['", report.errors[0].message)
        self.assertEqual(report.errors[0].line, 2)

    def test_unclosed_parenthesis_reports_opener(self):
        source = "int f() {\n    return (1 + 2;\n"
        report = analyze(source, "sample.cpp")
        self.assertEqual(len(report.errors), 1)
        self.assertEqual(report.errors[0].line, 2)
        self.assertIn("unclosed", report.errors[0].message)


class QmlIdStructure(unittest.TestCase):
    """Duplicate ids fail; delegate/Component shadowing only warns."""

    def test_duplicate_id_in_one_scope_fails(self):
        source = "Item {\n    id: root\n    id: root\n}\n"
        report = analyze(source)
        self.assertEqual(len(report.errors), 1)
        self.assertEqual(report.errors[0].kind, "duplicate-id")
        self.assertEqual(report.errors[0].line, 3)
        self.assertIn("first declared at line 2", report.errors[0].message)

    def test_duplicate_id_in_sibling_objects_fails(self):
        source = "Item {\n    id: root\n    Rectangle { id: root }\n}\n"
        report = analyze(source)
        self.assertEqual(len(report.errors), 1)
        self.assertEqual(report.errors[0].kind, "duplicate-id")
        self.assertEqual(report.errors[0].line, 3)

    def test_delegate_id_shadow_is_warning_not_error(self):
        source = (
            "Item {\n"
            "    id: root\n"
            "    ListView {\n"
            "        delegate: Item { id: root }\n"
            "    }\n"
            "}\n"
        )
        report = analyze(source)
        self.assertEqual(report.errors, [])
        self.assertEqual(len(report.warnings), 1)
        self.assertEqual(report.warnings[0].severity, "warning")
        self.assertEqual(report.warnings[0].kind, "id-shadow")
        self.assertEqual(report.warnings[0].line, 4)

    def test_component_id_shadow_is_warning_not_error(self):
        source = (
            "Item {\n"
            "    id: root\n"
            "    Component {\n"
            "        Item { id: root }\n"
            "    }\n"
            "}\n"
        )
        report = analyze(source)
        self.assertEqual(report.errors, [])
        self.assertEqual(len(report.warnings), 1)
        self.assertIn("shadows outer id 'root'", report.warnings[0].message)

    def test_delegate_with_distinct_id_is_clean(self):
        source = (
            "Item {\n"
            "    id: root\n"
            "    ListView { delegate: Item { id: tile } }\n"
            "}\n"
        )
        report = analyze(source)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])

    def test_id_inside_comment_is_not_counted(self):
        source = "Item {\n    id: root\n    // id: root\n}\n"
        report = analyze(source)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])


class SurfaceAndRepository(unittest.TestCase):
    """The gate covers exactly QML/C++, and it tells the truth about the tree."""

    def test_only_qml_cpp_h_are_recognized(self):
        self.assertEqual(set(structural.LANGUAGES), {".qml", ".cpp", ".h"})
        self.assertIsNone(structural.language_for_path("script.sh"))
        self.assertEqual(structural.language_for_path("Main.qml"), "qml")
        self.assertEqual(structural.language_for_path("main.cpp"), "cpp")
        self.assertEqual(structural.language_for_path("DockTile.h"), "cpp")

    def test_default_surface_is_every_classic_qml_cpp_and_header(self):
        discovered = structural.discover(CLASSIC)
        qml = [path for path in discovered if path.suffix == ".qml"]
        native = [path for path in discovered if path.suffix in (".cpp", ".h")]
        self.assertEqual(len(discovered), len(qml) + len(native))
        self.assertGreaterEqual(len(qml), 14)
        self.assertGreaterEqual(len(native), 29)
        self.assertEqual(len(qml), len(list(CLASSIC.rglob("*.qml"))))
        self.assertEqual(
            len(native),
            len(list(CLASSIC.rglob("*.cpp"))) + len(list(CLASSIC.rglob("*.h"))),
        )

    def test_current_tree_has_no_structural_errors(self):
        files = structural.discover(CLASSIC)
        reports = structural.analyze_paths(files, ROOT)
        failures = [
            "{0}:{1}: {2}".format(item.path, item.line, item.message)
            for report in reports for item in report.errors
        ]
        self.assertEqual(
            failures, [],
            "structural imbalance already present in the tree (report, do not "
            "weaken this test):\n" + "\n".join(failures),
        )
        self.assertEqual(len(reports), len(files))

    def test_current_tree_has_no_duplicate_ids(self):
        files = [path for path in structural.discover(CLASSIC)
                 if path.suffix == ".qml"]
        duplicates = []
        for path in files:
            report = structural.analyze_file(path, str(path.relative_to(ROOT)))
            duplicates.extend(item for item in report.errors
                              if item.kind == "duplicate-id")
        self.assertEqual(duplicates, [])

    def test_scan_is_fast_enough_to_run_before_a_commit(self):
        files = structural.discover(CLASSIC)
        started = time.perf_counter()
        reports = structural.analyze_paths(files, ROOT)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(reports), len(files))
        self.assertLess(elapsed, 5.0)

    def test_blind_spots_are_documented(self):
        text = structural.__doc__ or ""
        self.assertIn("regular-expression", text)
        self.assertIn("preprocessor", text)
        self.assertIn("Shell files are deliberately excluded", text)


class MergedCopyNegativeControls(unittest.TestCase):
    """The exact merge shape that escaped: one brace moved, one added."""

    @classmethod
    def setUpClass(cls):
        cls.main = (CLASSIC / "Main.qml").read_text(encoding="utf-8")

    def test_removing_one_closing_brace_from_main_fails_with_location(self):
        last = self.main.rstrip().rfind("}")
        self.assertGreater(last, 0)
        mutated = self.main[:last] + self.main[last + 1:]
        report = analyze(mutated, "Main.qml")
        self.assertEqual(len(report.errors), 1)
        diagnostic = report.errors[0]
        root_line = self.main[:self.main.find("{")].count("\n") + 1
        self.assertEqual(diagnostic.line, root_line)
        self.assertIn("unclosed", diagnostic.message)
        context = structural.context_block(mutated, diagnostic.line)
        self.assertIn("ApplicationWindow {", context)

    def test_adding_one_closing_brace_to_main_fails_with_location(self):
        mutated = self.main + "}\n"
        report = analyze(mutated, "Main.qml")
        self.assertEqual(len(report.errors), 1)
        diagnostic = report.errors[0]
        self.assertGreater(diagnostic.line, self.main.count("\n"))
        self.assertIn("unexpected '}'", diagnostic.message)
        context = structural.context_block(mutated, diagnostic.line)
        self.assertIn(">", context)


class CommandLine(unittest.TestCase):
    """The CLI is what a human or a pre-commit hook actually runs."""

    def run_tool(self, *arguments: str):
        return run_required(
            [sys.executable, str(TOOL), *arguments],
            timeout=120, label="structural_balance.py " + " ".join(arguments),
        )

    def test_clean_file_exits_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Clean.qml"
            path.write_text("Item {\n    id: root\n}\n", encoding="utf-8")
            result = self.run_tool(str(path))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("scanned 1 files: 0 error(s)", result.stdout)

    def test_unbalanced_file_exits_one_with_file_line_and_context(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Broken.qml"
            path.write_text("Item {\n    id: root\n}\n}\nTail {}\n", encoding="utf-8")
            result = self.run_tool(str(path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL", result.stdout)
        self.assertIn("{0}:4".format(path), result.stdout)
        self.assertIn("Tail {}", result.stdout)

    def test_json_output_counts_files_and_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Broken.cpp"
            path.write_text("int f() {\n    return 0;\n", encoding="utf-8")
            result = self.run_tool("--json", str(path))
        payload = json.loads(result.stdout)
        self.assertEqual(payload["scanned"], 1)
        self.assertEqual(payload["errors"], 1)
        self.assertEqual(payload["files"][0]["language"], "cpp")

    def test_shell_argument_is_skipped_not_guessed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.sh"
            path.write_text("if true; then\n  echo }\nfi\n", encoding="utf-8")
            result = self.run_tool(str(path))
        self.assertEqual(result.returncode, 0)
        self.assertIn("not .qml/.cpp/.h", result.stderr)


if __name__ == "__main__":
    unittest.main()
