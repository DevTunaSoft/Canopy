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
from tests.subtest_tables_support import assert_rows

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
TOOL, CLASSIC = ROOT / "tools" / "qa" / "structural_balance.py", ROOT / "prototype" / "classic"

_spec = importlib.util.spec_from_file_location("structural_balance", TOOL)
assert _spec is not None and _spec.loader is not None
structural = importlib.util.module_from_spec(_spec)
sys.modules["structural_balance"] = structural
_spec.loader.exec_module(structural)


def analyze(source: str, name: str = "sample.qml"):
    return structural.analyze_source(source, name)


class TokenizerHidesNonCodeDelimiters(unittest.TestCase):
    """A brace inside text is not structure."""

    def assert_clean(self, source, name="sample.qml"):
        """A delimiter inside text must not produce a structural error."""
        report = analyze(source, name)
        self.assertEqual(report.errors, [])

    # One row per former sibling method; the label is that method's name.
    CLEAN_SNIPPET_ROWS_CASES = (
        # label, source
        ('test_qml_string_with_closing_brace_does_not_fail', 'Item {\n    text: "}"\n}\n'),
        ('test_qml_string_with_open_brace_does_not_fail', 'Item {\n    text: "{"\n}\n'),
        ('test_qml_escaped_quote_does_not_end_the_string', 'Item {\n    text: "a\\" } b"\n}\n'),
        ('test_qml_line_comment_braces_are_ignored', 'Item {\n    // } } } unbalanced in a comment\n}\n'),
        ('test_qml_block_comment_braces_are_ignored', 'Item {\n    /* { ( [ */\n}\n'),
        ('test_qml_template_literal_braces_are_ignored', 'Item {\n    property string s: `{ } ( [`\n}\n'),
    )

    def test_clean_snippet_rows(self):
        for label, source in self.CLEAN_SNIPPET_ROWS_CASES:
            with self.subTest(label):
                self.assert_clean(source)

    def test_qml_template_interpolation_is_still_code(self):
        source = "Item {\n    property string s: `v ${foo(1}`\n}\n"
        report = analyze(source)
        assert_rows(self, (
            ("len(report.errors)", self.assertEqual, lambda: len(report.errors), lambda: 1),
            ("closes '('", self.assertIn, lambda: "closes '('", lambda: report.errors[0].message),
            ("report.errors[0].line", self.assertEqual, lambda: report.errors[0].line, lambda: 2),
        ))

    # One row per former sibling method; the label is that method's name.
    CLEAN_ROWS_1_CASES = (
        # label, source, name
        ('test_cpp_raw_string_with_braces_is_ignored', 'const char *qml = R"QML({{{{ ( ( [ )QML";\nint f() { return 0; }\n', 'sample.cpp'),
        ('test_cpp_raw_string_with_unbalanced_closers_is_ignored', 'const char *qml = R"QML(}}} ] ) )QML";\nint f() { return 0; }\n', 'sample.cpp'),
        ('test_prefixed_cpp_raw_string_is_ignored', 'const char8_t *qml = u8R"QML({{ )QML";\nint f() { return 0; }\n', 'sample.cpp'),
        ('test_cpp_char_literal_brace_is_ignored', "char open = '{';\nchar close = '}';\nint f() { return 0; }\n", 'sample.cpp'),
        ('test_cpp_line_comment_brace_is_ignored', '// } } } unbalanced in a comment\nint f() { return 0; }\n', 'sample.cpp'),
        ('test_cpp_string_brace_is_ignored', 'const char *s = "} { ) ]";\nint f() { return 0; }\n', 'sample.cpp'),
    )

    def test_clean_rows_1(self):
        for label, source, name in self.CLEAN_ROWS_1_CASES:
            with self.subTest(label):
                self.assert_clean(source, name)

    def test_masking_preserves_length_and_line_numbers(self):
        source = 'Item {\n    text: "}" // }\n}\n'
        masked = structural.mask_source(source, "qml")
        assert_rows(self, (
            ("len(masked)", self.assertEqual, lambda: len(masked), lambda: len(source)),
            ("masked.count(\"\n\")", self.assertEqual, lambda: masked.count("\n"), lambda: source.count("\n")),
            ("masked[source.index(\"}\")]", self.assertEqual, lambda: masked[source.index("}")], lambda: " "),
            ("masked[source.index(\"//\") + 3]", self.assertEqual, lambda: masked[source.index("//") + 3], lambda: " "),
        ))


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
        report = analyze("Item {\n    property var x: [1, 2}\n}\n")
        assert_rows(self, (
            ("len(report.errors)", self.assertEqual, lambda: len(report.errors), lambda: 1),
            ("'}' closes '['", self.assertIn, lambda: "'}' closes '['", lambda: report.errors[0].message),
            ("report.errors[0].line", self.assertEqual, lambda: report.errors[0].line, lambda: 2),
        ))

    def test_unclosed_parenthesis_reports_opener(self):
        report = analyze("int f() {\n    return (1 + 2;\n", "sample.cpp")
        assert_rows(self, (
            ("len(report.errors)", self.assertEqual, lambda: len(report.errors), lambda: 1),
            ("report.errors[0].line", self.assertEqual, lambda: report.errors[0].line, lambda: 2),
            ("unclosed", self.assertIn, lambda: "unclosed", lambda: report.errors[0].message),
        ))


class QmlIdStructure(unittest.TestCase):
    """Duplicate ids fail; delegate/Component shadowing only warns."""

    def test_duplicate_id_in_one_scope_fails(self):
        report = analyze("Item {\n    id: root\n    id: root\n}\n")
        assert_rows(self, (
            ("len(report.errors)", self.assertEqual, lambda: len(report.errors), lambda: 1),
            ("report.errors[0].kind", self.assertEqual, lambda: report.errors[0].kind, lambda: "duplicate-id"),
            ("report.errors[0].line", self.assertEqual, lambda: report.errors[0].line, lambda: 3),
            ("first declared at line 2", self.assertIn, lambda: "first declared at line 2", lambda: report.errors[0].message),
        ))

    def test_duplicate_id_in_sibling_objects_fails(self):
        report = analyze("Item {\n    id: root\n    Rectangle { id: root }\n}\n")
        assert_rows(self, (
            ("len(report.errors)", self.assertEqual, lambda: len(report.errors), lambda: 1),
            ("report.errors[0].kind", self.assertEqual, lambda: report.errors[0].kind, lambda: "duplicate-id"),
            ("report.errors[0].line", self.assertEqual, lambda: report.errors[0].line, lambda: 3),
        ))

    def test_delegate_id_shadow_is_warning_not_error(self):
        report = analyze(
            "Item {\n"
            "    id: root\n"
            "    ListView {\n"
            "        delegate: Item { id: root }\n"
            "    }\n"
            "}\n"
        )
        assert_rows(self, (
            ("report.errors", self.assertEqual, lambda: report.errors, lambda: []),
            ("len(report.warnings)", self.assertEqual, lambda: len(report.warnings), lambda: 1),
            ("report.warnings[0].severity", self.assertEqual, lambda: report.warnings[0].severity, lambda: "warning"),
            ("report.warnings[0].kind", self.assertEqual, lambda: report.warnings[0].kind, lambda: "id-shadow"),
            ("report.warnings[0].line", self.assertEqual, lambda: report.warnings[0].line, lambda: 4),
        ))

    def test_component_id_shadow_is_warning_not_error(self):
        report = analyze(
            "Item {\n"
            "    id: root\n"
            "    Component {\n"
            "        Item { id: root }\n"
            "    }\n"
            "}\n"
        )
        assert_rows(self, (
            ("report.errors", self.assertEqual, lambda: report.errors, lambda: []),
            ("len(report.warnings)", self.assertEqual, lambda: len(report.warnings), lambda: 1),
            ("shadows outer id 'root'", self.assertIn, lambda: "shadows outer id 'root'", lambda: report.warnings[0].message),
        ))

    def test_delegate_with_distinct_id_is_clean(self):
        report = analyze(
            "Item {\n"
            "    id: root\n"
            "    ListView { delegate: Item { id: tile } }\n"
            "}\n"
        )
        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])

    def test_id_inside_comment_is_not_counted(self):
        report = analyze("Item {\n    id: root\n    // id: root\n}\n")
        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])


class SurfaceAndRepository(unittest.TestCase):
    """The gate covers exactly QML/C++, and it tells the truth about the tree."""

    def test_only_qml_cpp_h_are_recognized(self):
        self.assertEqual(set(structural.LANGUAGES), {".qml", ".cpp", ".h"})
        self.assertIsNone(structural.language_for_path("script.sh"))
        assert_rows(self, (
            ("structural.language_for_path(\"Main.qml\")", self.assertEqual, lambda: structural.language_for_path("Main.qml"), lambda: "qml"),
            ("structural.language_for_path(\"main.cpp\")", self.assertEqual, lambda: structural.language_for_path("main.cpp"), lambda: "cpp"),
            ("structural.language_for_path(\"DockTile.h\")", self.assertEqual, lambda: structural.language_for_path("DockTile.h"), lambda: "cpp"),
        ))

    def test_default_surface_is_every_classic_qml_cpp_and_header(self):
        discovered = structural.discover(CLASSIC)
        qml, native = (
            [path for path in discovered if path.suffix == ".qml"],
            [path for path in discovered if path.suffix in (".cpp", ".h")],
        )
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
        files, started = structural.discover(CLASSIC), time.perf_counter()
        reports, elapsed = structural.analyze_paths(files, ROOT), time.perf_counter() - started
        self.assertEqual(len(reports), len(files))
        self.assertLess(elapsed, 5.0)

    def test_blind_spots_are_documented(self):
        text = structural.__doc__ or ""
        assert_rows(self, (
            ("regular-expression", self.assertIn, lambda: "regular-expression", lambda: text),
            ("preprocessor", self.assertIn, lambda: "preprocessor", lambda: text),
            ("Shell files are deliberately excluded", self.assertIn, lambda: "Shell files are deliberately excluded", lambda: text),
        ))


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
        diagnostic, root_line = report.errors[0], self.main[:self.main.find("{")].count("\n") + 1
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
        assert_rows(self, (
            ("result.returncode", self.assertEqual, lambda: result.returncode, lambda: 1),
            ("FAIL", self.assertIn, lambda: "FAIL", lambda: result.stdout),
            ("\"{0}:4\".format(path)", self.assertIn, lambda: "{0}:4".format(path), lambda: result.stdout),
            ("Tail {}", self.assertIn, lambda: "Tail {}", lambda: result.stdout),
        ))

    def test_json_output_counts_files_and_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Broken.cpp"
            path.write_text("int f() {\n    return 0;\n", encoding="utf-8")
            result = self.run_tool("--json", str(path))
        payload = json.loads(result.stdout)
        assert_rows(self, (
            ("payload[\"scanned\"]", self.assertEqual, lambda: payload["scanned"], lambda: 1),
            ("payload[\"errors\"]", self.assertEqual, lambda: payload["errors"], lambda: 1),
            ("payload[\"files\"][0][\"language\"]", self.assertEqual, lambda: payload["files"][0]["language"], lambda: "cpp"),
        ))

    def test_shell_argument_is_skipped_not_guessed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.sh"
            path.write_text("if true; then\n  echo }\nfi\n", encoding="utf-8")
            result = self.run_tool(str(path))
        self.assertEqual(result.returncode, 0)
        self.assertIn("not .qml/.cpp/.h", result.stderr)


if __name__ == "__main__":
    unittest.main()
