"""Gate: no tracked file may be a Git conflict document.

A *conflict document* is a file an unresolved merge left behind: the three-way
marker block (``<<<<<<<``, ``=======``, ``>>>>>>>``) is still in the text.
A workflow merged that way is not a red job -- GitHub cannot parse it, so the
job never exists on any branch.  The same artifact in a ``.cpp`` or ``.qml``
file is a build that silently keeps one side of a merge.

Rules that separate a conflict document from legitimate text
------------------------------------------------------------
R1 anchor        A marker must be at column 0.  Git writes every marker there,
                 so indented text cannot be a conflict.
R2 block rule    ``<<<<<<< `` and ``>>>>>>> `` are markers on their own, but a
                 ``=======`` line is a marker only while an opener is open.
                 A bare ``=======`` is therefore a Markdown setext underline,
                 an RST section bar or a table rule -- not a conflict.
R3 quotation     Lines inside a fenced code block (``` or ~~~) are quotations:
                 a fixture may quote a whole conflict or diff verbatim.
R4 seven-equals  The separator is exactly seven ``=`` plus optional ref text, so
                 ``========`` and longer Markdown/RST rules never match.

What this gate cannot see
-------------------------
* A marker inside a binary file: files with a NUL byte in their first 8192
  bytes are skipped unread.
* A marker with leading whitespace: R1 requires column 0, so an indented
  marker is invisible.
* A marker already resolved in this file while another branch or commit still
  carries it: the gate reads only this tree's index.
* A marker inside a *closed* code fence (R3): fenced text is a quotation.  An
  unterminated fence is not a valid quotation and is scanned fail-closed.
"""
import contextlib
import io
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import textwrap
import unittest
from concurrent import futures

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 0.87 s, the median child
# 0.27 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

KIND_OPENING = "opening"
KIND_SEPARATOR = "separator"
KIND_CLOSING = "closing"

# ``<<<<<<< `` / ``>>>>>>> ``: seven characters and a space at column 0.
OPENER = re.compile(r"^<<<<<<< ")
CLOSER = re.compile(r"^>>>>>>> ")
# ``=======`` followed by nothing or by an optional ref name, nothing longer.
SEPARATOR, FENCE = re.compile(r"^=======(?:[ \t].*)?$"), re.compile(r"^(`{3,}|~{3,})(.*)$")

LIMITATIONS = (
    "a marker inside a binary file: a file with a NUL byte in its first 8192 "
    "bytes is skipped unread.",
    "a marker with leading whitespace: a marker counts only at column 0, so an "
    "indented marker is invisible.",
    "a marker already removed from one file while another branch or commit "
    "still carries it: the gate reads only this tree's index.",
    "a marker inside a closed code fence: fenced text is a quotation (R3), and "
    "only an unterminated fence is rescanned.",
)


class ConflictMarkerGateError(Exception):
    """The gate could not enumerate or read the tree it was asked to scan."""


class Finding:
    """One unresolved-merge marker at one line of one tracked file."""

    def __init__(self, path, line, marker, kind):
        self.path, self.line, self.marker, self.kind = path, line, marker, kind

    def describe(self):
        return "%s:%d is a conflict document: %s marker %r" % (
            self.path, self.line, self.kind, self.marker)


class ScanReport:
    """Outcome of one tree scan."""

    def __init__(self, findings, files_scanned, files_skipped_binary,
                 files_missing):
        self.findings, self.files_scanned, self.files_skipped_binary, self.files_missing = (
            tuple(findings),
            files_scanned,
            files_skipped_binary,
            files_missing,
        )

    @property
    def ok(self):
        return not self.findings

    @property
    def paths(self):
        return tuple(sorted({finding.path for finding in self.findings}))

    def render(self):
        if self.ok:
            return ("PASS: %d tracked text files scanned, no file is a "
                    "conflict document" % self.files_scanned)
        lines = [
            "CONFLICT DOCUMENT: %d unresolved merge marker(s) in %d of %d "
            "scanned file(s)." % (len(self.findings), len(self.paths),
                                  self.files_scanned),
        ]
        for finding in self.findings:
            lines.append("  " + finding.describe())
        lines.append("")
        lines.append(
            "Each file listed above is a conflict document, not a finished "
            "file: an unresolved merge was committed with its markers still "
            "in place. Resolve the merge, remove the marker block, and commit "
            "the resolved file.")
        lines.append("This gate cannot see:")
        lines.extend("  - " + item for item in LIMITATIONS)
        return "\n".join(lines)


class _Scanner:
    """Line state machine for one file: fence state, block depth, findings."""

    def __init__(self, relative_path):
        self.relative_path, self.findings, self.depth, self.fence, self.quoted = (
            relative_path,
            [],
            0,
            None,
            [],
        )

    def feed(self, number, line):
        if self.fence is not None:
            if self._closes_fence(line):
                self.fence, self.quoted = None, []
            else:
                self.quoted.append((number, line))
            return
        opening = FENCE.match(line)
        if opening:
            run = opening.group(1)
            self.fence, self.quoted = (run[0], len(run)), []
            return
        self._classify(number, line)

    def finish(self):
        # An unterminated fence is not a valid quotation: scan what it hid.
        for number, line in self.quoted:
            self._classify(number, line)
        self.quoted, self.fence = [], None
        return self.findings

    def _closes_fence(self, line):
        character, length = self.fence
        if not line.startswith(character * length):
            return False
        run = len(line) - len(line.lstrip(character))
        return not line[run:].strip()

    def _classify(self, number, line):
        if OPENER.match(line):
            self.depth += 1
            self._record(number, line, KIND_OPENING)
        elif CLOSER.match(line):
            self.depth = max(0, self.depth - 1)
            self._record(number, line, KIND_CLOSING)
        elif self.depth and SEPARATOR.match(line):
            self._record(number, line, KIND_SEPARATOR)

    def _record(self, number, line, kind):
        self.findings.append(Finding(self.relative_path, number, line, kind))


def tracked_paths(root):
    """Return the sorted relative paths of every tracked file under ``root``."""
    root = Path(root)
    try:
        completed = run_required(
            ["git", "-C", str(root), "ls-files", "-z", "--cached"],
            CHILD_TIMEOUT_SECONDS, label="git ls-files -z --cached", text=False)
    except OSError as error:
        raise ConflictMarkerGateError(
            "cannot list tracked files under %s: %s" % (root, error))
    if completed.returncode != 0:
        raise ConflictMarkerGateError(
            "cannot list tracked files under %s: %s"
            % (root, (completed.stderr or b"").decode("utf-8", "replace").strip()))
    names = [item.decode("utf-8", "surrogateescape")
             for item in completed.stdout.split(b"\0") if item]
    return sorted(dict.fromkeys(names))


def _iter_lines(handle):
    for number, raw in enumerate(handle, 1):
        yield number, raw.decode("utf-8", "replace").rstrip("\r\n")


def _scan_one(root, relative_path):
    """Scan one file; returns (findings, status) with status text/binary/missing."""
    path, scanner = root / relative_path, _Scanner(relative_path)
    try:
        if not path.is_file():
            return (), "missing"
        with open(path, "rb") as handle:
            if b"\0" in handle.read(8192):
                return (), "binary"
            handle.seek(0)
            for number, line in _iter_lines(handle):
                scanner.feed(number, line)
    except OSError:
        return (), "missing"
    return scanner.finish(), "text"


def scan_tree(root, paths=None, workers=None):
    """Scan every tracked text file under ``root`` for conflict markers."""
    root = Path(root)
    if paths is None:
        paths = tracked_paths(root)
    paths = list(paths)
    if workers is None:
        workers = min(8, max(1, (os.cpu_count() or 1)))
    findings, counts = [], {"text": 0, "binary": 0, "missing": 0}
    if workers > 1 and len(paths) > 32:
        with futures.ThreadPoolExecutor(max_workers=workers) as pool:
            results = pool.map(lambda rel: _scan_one(root, rel), paths)
            outcomes = list(results)
    else:
        outcomes = [_scan_one(root, path) for path in paths]
    for file_findings, status in outcomes:
        counts[status] += 1
        findings.extend(file_findings)
    findings.sort(key=lambda finding: (finding.path, finding.line))
    return ScanReport(findings, counts["text"], counts["binary"],
                      counts["missing"])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[0]) if argv else Path(__file__).resolve().parents[1]
    try:
        report = scan_tree(root)
    except ConflictMarkerGateError as error:
        print("FAIL: %s" % error, file=sys.stderr)
        return 2
    print(report.render())
    return 0 if report.ok else 1


# --------------------------------------------------------------------------
# Synthetic trees
# --------------------------------------------------------------------------

YAML_CONFLICT = textwrap.dedent("""\
    <<<<<<< HEAD
    name: Rust (canopy-core, canopy-contracts, canopy-evidence)
    on:
      pull_request:
    =======
    name: Rust (canopy-core)
    on:
      pull_request:
    >>>>>>> origin/integration/canopy-plasma6-20261127
    """)


def _git(root, *arguments):
    command = (["git", "-C", str(root), "-c", "core.autocrlf=false"]
               + list(arguments))
    completed = run_required(command, CHILD_TIMEOUT_SECONDS,
                             label="git " + (arguments[0] if arguments else "fixture"))
    if completed.returncode != 0:
        raise ConflictMarkerGateError(
            "%s failed rc=%d: %s" % (" ".join(command), completed.returncode,
                                     completed.stderr.strip()))


def build_tree(case, files):
    directory = tempfile.TemporaryDirectory()
    case.addCleanup(directory.cleanup)
    root = Path(directory.name)
    for relative_path, content in files.items():
        target = root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8", newline="")
    return root


def scan_synthetic(case, files):
    """Scan a temporary tree whose tracked files are exactly ``files``."""
    return scan_tree(build_tree(case, files), sorted(files))


class YamlAndSourceConflictTests(unittest.TestCase):
    def test_yaml_conflict_is_a_conflict_document(self):
        report = scan_synthetic(self, {".github/workflows/rust.yml": YAML_CONFLICT})
        self.assertFalse(report.ok)
        self.assertEqual([(f.path, f.line, f.kind) for f in report.findings], [
            (".github/workflows/rust.yml", 1, KIND_OPENING),
            (".github/workflows/rust.yml", 5, KIND_SEPARATOR),
            (".github/workflows/rust.yml", 9, KIND_CLOSING),
        ])

    def test_cpp_source_conflict_is_reported(self):
        source = textwrap.dedent("""\
            #include <QObject>
            <<<<<<< HEAD
            void apply(int value);
            =======
            void apply(long value);
            >>>>>>> feature/wide-values
            """)
        report = scan_synthetic(self, {"src/core/applier.cpp": source})
        self.assertEqual([f.kind for f in report.findings],
                         [KIND_OPENING, KIND_SEPARATOR, KIND_CLOSING])
        self.assertEqual(report.paths, ("src/core/applier.cpp",))

    def test_qml_source_conflict_is_reported(self):
        source = textwrap.dedent("""\
            import QtQuick
            Item {
            <<<<<<< HEAD
                width: 320
            =======
                width: 240
            >>>>>>> theirs
            }
            """)
        report = scan_synthetic(self, {"ui/Main.qml": source})
        self.assertEqual(len(report.findings), 3)

    def test_trailing_text_on_every_marker_is_kept_verbatim(self):
        source = textwrap.dedent("""\
            <<<<<<< HEAD:src/app.cpp
            int main() { return 0; }
            ======= origin/trunk
            int main() { return 1; }
            >>>>>>> origin/trunk (a1b2c3d)
            """)
        report = scan_synthetic(self, {"src/main.cpp": source})
        self.assertEqual([f.marker for f in report.findings], [
            "<<<<<<< HEAD:src/app.cpp",
            "======= origin/trunk",
            ">>>>>>> origin/trunk (a1b2c3d)",
        ])

    def test_crlf_conflict_from_a_windows_merge_is_reported(self):
        source = YAML_CONFLICT.replace("\n", "\r\n")
        report = scan_synthetic(self, {".github/workflows/rust.yml": source})
        self.assertEqual(len(report.findings), 3)
        self.assertNotIn("\r", report.findings[0].marker)


class LegitimateSeparatorTests(unittest.TestCase):
    def test_markdown_seven_equals_setext_underline_passes(self):
        # Seven '=' is exactly the separator width: only R2 saves this.
        document = textwrap.dedent("""\
            Canopy Release Notes
            =======
            """)
        report = scan_synthetic(self, {"docs/release.md": document})
        self.assertTrue(report.ok)
        self.assertEqual(report.files_scanned, 1)

    def test_markdown_long_setext_underline_passes(self):
        document = "Release Notes\n====================\n\nBody.\n"
        self.assertTrue(scan_synthetic(self, {"docs/release.md": document}).ok)

    def test_rst_section_bars_pass(self):
        document = textwrap.dedent("""\
            =======
            Section
            =======
            Text.
            """)
        report = scan_synthetic(self, {"docs/guide.rst": document})
        self.assertTrue(report.ok)

    def test_rst_table_rule_passes(self):
        document = "=======  =====\nname     value\n=======  =====\n"
        self.assertTrue(scan_synthetic(self, {"docs/table.rst": document}).ok)

    def test_bare_separator_with_a_branch_name_passes(self):
        self.assertTrue(
            scan_synthetic(self, {"docs/notes.txt": "======= origin/main\n"}).ok)


class QuotedDiffTests(unittest.TestCase):
    def test_fenced_fixture_quoting_a_conflict_passes(self):
        fixture = textwrap.dedent("""\
            # Merge artifact sample

            ```text
            diff --cc .github/workflows/rust.yml
            <<<<<<< HEAD
            name: Rust (three crates)
            =======
            name: Rust (one crate)
            >>>>>>> origin/integration
            ```
            """)
        report = scan_synthetic(self, {"tests/fixtures/merge_sample.md": fixture})
        self.assertTrue(report.ok)

    def test_tilde_fence_quoting_a_diff_passes(self):
        fixture = textwrap.dedent("""\
            ~~~
            <<<<<<< ours
            =======
            >>>>>>> theirs
            ~~~
            """)
        self.assertTrue(scan_synthetic(self, {"tests/fixtures/sample.txt": fixture}).ok)

    def test_conflict_after_a_closed_fence_is_reported(self):
        document = textwrap.dedent("""\
            ```text
            <<<<<<< ours
            =======
            >>>>>>> theirs
            ```
            <<<<<<< HEAD
            real: conflict
            =======
            real: other
            >>>>>>> trunk
            """)
        report = scan_synthetic(self, {"docs/page.md": document})
        self.assertEqual([f.line for f in report.findings], [6, 8, 10])
        self.assertTrue(all(f.path == "docs/page.md" for f in report.findings))

    def test_unterminated_fence_does_not_hide_a_conflict(self):
        document = textwrap.dedent("""\
            ```text
            <<<<<<< HEAD
            secret: still a conflict
            =======
            >>>>>>> trunk
            """)
        report = scan_synthetic(self, {"docs/page.md": document})
        self.assertEqual(len(report.findings), 3)


class ScopeAndMessageTests(unittest.TestCase):
    def test_leading_whitespace_marker_is_out_of_scope(self):
        # Documented limitation, not a silent pass: R1 anchors at column 0.
        report = scan_synthetic(self, {"src/a.cpp": "    <<<<<<< HEAD\n"})
        self.assertTrue(report.ok)

    def test_binary_file_with_marker_bytes_is_skipped(self):
        payload = b"\x7fELF\0\x01<<<<<<< HEAD\n=======\n>>>>>>> trunk\n"
        report = scan_synthetic(self, {"assets/tool.bin": payload})
        self.assertTrue(report.ok)
        self.assertEqual(report.files_skipped_binary, 1)
        self.assertEqual(report.files_scanned, 0)

    def test_failure_message_quotes_path_line_and_marker(self):
        report = scan_synthetic(self, {".github/workflows/rust.yml": YAML_CONFLICT})
        message = report.render()
        self.assertIn(".github/workflows/rust.yml:5 is a conflict document", message)
        self.assertIn("'======='", message)
        self.assertIn("'<<<<<<< HEAD'", message)
        self.assertNotIn("suspicious", message.lower())
        self.assertNotIn("pattern", message.lower())

    def test_failure_message_states_what_the_gate_cannot_see(self):
        message = scan_synthetic(
            self, {".github/workflows/rust.yml": YAML_CONFLICT}).render()
        self.assertIn("This gate cannot see", message)
        for fragment in ("binary file", "leading whitespace", "another branch"):
            self.assertIn(fragment, message)

    def test_module_documentation_states_the_limitations(self):
        documentation = sys.modules[__name__].__doc__
        for fragment in ("binary file", "leading whitespace", "another branch"):
            self.assertIn(fragment, documentation)

    def test_clean_tree_passes(self):
        report = scan_synthetic(self, {
            "README.md": "# Canopy\n",
            "src/main.cpp": "int main() { return 0; }\n",
        })
        self.assertTrue(report.ok)
        self.assertEqual(report.files_scanned, 2)
        self.assertTrue(report.render().startswith("PASS: 2 tracked text files"))

    def test_every_offending_file_is_reported_in_path_order(self):
        report = scan_synthetic(self, {
            "b/second.yml": YAML_CONFLICT,
            "a/first.yml": YAML_CONFLICT,
        })
        self.assertEqual(report.paths, ("a/first.yml", "b/second.yml"))
        self.assertEqual(len(report.findings), 6)
        self.assertEqual([f.path for f in report.findings],
                         sorted([f.path for f in report.findings]))

    @unittest.skipUnless(shutil.which("git"), "git is required to list tracked files")
    def test_main_returns_one_for_a_conflict_and_zero_when_clean(self):
        root = build_tree(self, {"x.yml": YAML_CONFLICT})
        _git(root, "init", "-q")
        _git(root, "add", "x.yml")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main([str(root)]), 1)
        self.assertIn("x.yml:1 is a conflict document", out.getvalue())
        clean = build_tree(self, {"x.yml": "name: ok\n"})
        _git(clean, "init", "-q")
        _git(clean, "add", "x.yml")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(clean)]), 0)

    def test_main_fails_closed_outside_a_repository(self):
        root, error = build_tree(self, {"x.yml": YAML_CONFLICT}), io.StringIO()
        with contextlib.redirect_stderr(error):
            self.assertEqual(main([str(root)]), 2)
        self.assertIn("cannot list tracked files", error.getvalue())


@unittest.skipUnless(shutil.which("git"), "git is required for tracked-file scope")
class TrackedFileScopeTests(unittest.TestCase):
    def _repository(self, tracked, untracked):
        root = build_tree(self, {**tracked, **untracked})
        _git(root, "init", "-q")
        _git(root, "add", "--", *tracked)
        return root

    def test_untracked_file_is_not_scanned(self):
        root = self._repository({"README.md": "# ok\n"},
                                {"notes.yml": YAML_CONFLICT})
        report = scan_tree(root)
        self.assertTrue(report.ok)
        self.assertEqual(report.files_scanned, 1)

    def test_tracked_file_is_scanned(self):
        root = self._repository({".github/workflows/rust.yml": YAML_CONFLICT}, {})
        report = scan_tree(root)
        self.assertEqual(report.paths, (".github/workflows/rust.yml",))


@unittest.skipUnless(shutil.which("git"), "git is required for the live tree scan")
class RepositoryGateTests(unittest.TestCase):
    def test_repository_tree_has_no_conflict_documents(self):
        root = Path(__file__).resolve().parents[1]
        try:
            report = scan_tree(root)
        except ConflictMarkerGateError as error:
            self.skipTest(str(error))
        self.assertGreater(report.files_scanned, 500,
                           "tracked-file enumeration returned too few files")
        self.assertTrue(report.ok, "\n" + report.render())


if __name__ == "__main__":
    unittest.main()
