"""C100: pin_merge_resolve turns a pin conflict into a computed rewrite.

The tool must not own a second hashing scheme.  These tests build a synthetic
pin module with a conflict marker in its table, let the tool resolve it, and
check that the digest is the one the module's own ``visual_projection``
produces.  A real-repository test then compares every rewritable pin against
``pin_audit.audit`` so the two computations cannot drift.

The refusal case is the point of the tool: a digest over a file that still
carries conflict markers is meaningless, so nothing may be written.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.qa import pin_audit, pin_merge_resolve

REPO = Path(__file__).resolve().parents[1]
MODULE = "tests/test_classic_status_a11y.py"
PANEL = "prototype/classic/Panel.qml"

MODULE_BODY = '''"""Synthetic pin module: one projection table and its function."""
import hashlib

BASE_VISUAL_PROJECTION_SHA256 = {
%s}

def visual_projection(source: str) -> str:
    return "\\n".join(
        line for line in source.replace("\\r\\n", "\\n").split("\\n")
        if "Accessible." not in line)
'''

PANEL_BODY = (
    "import QtQuick\n"
    "Item {\n"
    "    Accessible.name: \"panel status\"\n"
    "    visible: opened\n"
    "    Text { text: \"hello\" }\n"
    "}\n")


class Tree:
    def __init__(self, base: Path) -> None:
        self.root = base / "repo"
        self.root.mkdir(parents=True)

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def read(self, relative: str) -> str:
        return (self.root / relative).read_bytes().decode("utf-8")

    def table(self) -> dict[str, str]:
        return pin_merge_resolve._table_values(
            self.read(MODULE), "BASE_VISUAL_PROJECTION_SHA256", MODULE)

    def expected(self, source: str = PANEL_BODY) -> str:
        namespace = pin_merge_resolve.load_namespace(
            self.root / MODULE, self.read(MODULE))
        return hashlib.sha256(
            namespace["visual_projection"](source).encode("utf-8")).hexdigest()


def module_text(table_body: str) -> str:
    return MODULE_BODY % table_body


def conflict(key_in_block: bool, ours: str, theirs: str,
             ours_note: str = "branch note: the row gained a label",
             theirs_note: str = "trunk note: the row gained a ring") -> str:
    if key_in_block:
        block = (
            '<<<<<<< HEAD\n'
            '    "Panel.qml":\n'
            '        # %s\n'
            '        "%s",\n'
            '=======\n'
            '    "Panel.qml":\n'
            '        # %s\n'
            '        "%s",\n'
            '>>>>>>> trunk\n' % (ours_note, ours, theirs_note, theirs))
    else:
        block = (
            '    "Panel.qml":\n'
            '<<<<<<< HEAD\n'
            '        # %s\n'
            '        "%s",\n'
            '=======\n'
            '        # %s\n'
            '        "%s",\n'
            '>>>>>>> trunk\n'
            % (ours_note, ours, theirs_note, theirs))
    return module_text(block)


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self._base = Path(tempfile.mkdtemp(prefix="pin_merge_resolve_"))
        self.tree = Tree(self._base)
        self.tree.write(PANEL, PANEL_BODY)
        self.tree.write(MODULE, module_text(
            '    "Panel.qml":\n        "%s",\n' % ("0" * 64)))
        self.digest = self.tree.expected()
        self.ours = "1" * 64
        self.theirs = "2" * 64
        self.tree.write(MODULE, conflict(False, self.ours, self.theirs))

    def tearDown(self) -> None:
        shutil.rmtree(self._base, ignore_errors=True)

    def run_cli(self, *extra: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pin_merge_resolve.main(
                ["--root", str(self.tree.root), "--reason",
                 "the two panels merged", *extra])
        return code, out.getvalue(), err.getvalue()


class ResolveTests(Fixture):
    def test_resolves_one_projection_entry_from_the_merged_bytes(self) -> None:
        result = pin_merge_resolve.resolve(
            self.tree.root, reason="the two panels merged")
        self.assertEqual(len(result.applied), 1)
        entry = result.applied[0]
        self.assertEqual(entry.entry, "Panel.qml")
        self.assertEqual(entry.file, PANEL)
        self.assertEqual(entry.digest, self.digest)
        self.assertEqual(self.tree.table(), {"Panel.qml": self.digest})
        self.assertEqual(pin_merge_resolve.detect_markers(
            self.tree.read(MODULE)), [])

    def test_keeps_the_provenance_comments_from_both_sides(self) -> None:
        pin_merge_resolve.resolve(self.tree.root, reason="merged")
        text = self.tree.read(MODULE)
        self.assertIn("# branch note: the row gained a label", text)
        self.assertIn("# trunk note: the row gained a ring", text)
        # Neither recorded value is silently dropped: both are named.
        self.assertIn("Old pin (HEAD): " + self.ours, text)
        self.assertIn("Old pin (trunk): " + self.theirs, text)

    def test_records_which_tool_and_reason_resolved_the_conflict(self) -> None:
        pin_merge_resolve.resolve(self.tree.root, reason="the panels merged")
        text = self.tree.read(MODULE)
        self.assertIn("Pin resolved from a merge conflict by "
                      "tools/qa/pin_merge_resolve.py", text)
        self.assertIn("panels merged", text)

    def test_resolves_a_conflict_that_contains_the_key_line(self) -> None:
        self.tree.write(MODULE, conflict(True, self.ours, self.theirs))
        result = pin_merge_resolve.resolve(self.tree.root, reason="merged")
        self.assertEqual(result.applied[0].digest, self.digest)
        self.assertEqual(self.tree.table(), {"Panel.qml": self.digest})
        compile(self.tree.read(MODULE), MODULE, "exec")
        text = self.tree.read(MODULE)
        self.assertIn("branch note", text)
        self.assertIn("trunk note", text)

    def test_dry_run_writes_nothing(self) -> None:
        before = self.tree.read(MODULE)
        result = pin_merge_resolve.resolve(
            self.tree.root, reason="merged", dry_run=True)
        self.assertEqual(result.applied, [])
        self.assertEqual(self.tree.read(MODULE), before)
        self.assertIn("Nothing written", pin_merge_resolve.render(result))

    def test_second_run_is_a_no_op(self) -> None:
        pin_merge_resolve.resolve(self.tree.root, reason="merged")
        settled = self.tree.read(MODULE)
        result = pin_merge_resolve.resolve(self.tree.root, reason="again")
        self.assertEqual(result.modules, [])
        self.assertEqual(self.tree.read(MODULE), settled)

    def test_preserves_crlf_line_endings(self) -> None:
        self.tree.write(MODULE,
                        conflict(False, self.ours, self.theirs)
                        .replace("\n", "\r\n"))
        pin_merge_resolve.resolve(self.tree.root, reason="crlf")
        data = (self.tree.root / MODULE).read_bytes()
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"),
                         "a resolution must not mix CRLF and LF")
        self.assertEqual(pin_merge_resolve._table_values(
            data.decode("utf-8"), "BASE_VISUAL_PROJECTION_SHA256",
            MODULE)["Panel.qml"], self.digest)

    def test_prints_a_table_naming_the_file_entry_and_both_sides(self) -> None:
        code, out, _ = self.run_cli()
        self.assertEqual(code, pin_merge_resolve.EXIT_OK)
        self.assertIn("PINNED FILE", out)
        self.assertIn(PANEL, out)
        self.assertIn("Panel.qml", out)
        self.assertIn(self.ours[:12], out)
        self.assertIn(self.theirs[:12], out)
        self.assertIn(self.digest[:12], out)


class RefusalTests(Fixture):
    def test_refuses_when_the_pinned_file_is_itself_conflicted(self) -> None:
        conflicted = (PANEL_BODY
                      + "<<<<<<< HEAD\n// ours\n=======\n// theirs\n"
                      + ">>>>>>> trunk\n")
        self.tree.write(PANEL, conflicted)
        before = self.tree.read(MODULE)
        with self.assertRaises(pin_merge_resolve.ResolveError) as caught:
            pin_merge_resolve.resolve(self.tree.root, reason="merged")
        message = str(caught.exception)
        self.assertIn("refusing to hash a conflicted file", message)
        self.assertIn(PANEL, message)
        self.assertEqual(self.tree.read(MODULE), before,
                         "a refusal must write nothing")

    def test_cli_exits_non_zero_when_the_pinned_file_is_conflicted(self) -> None:
        self.tree.write(PANEL, PANEL_BODY
                        + "<<<<<<< HEAD\n// ours\n=======\n// theirs\n"
                        + ">>>>>>> trunk\n")
        code, _, err = self.run_cli()
        self.assertEqual(code, pin_merge_resolve.EXIT_REFUSED)
        self.assertIn("REFUSED", err)
        self.assertIn("conflict markers", err)
        self.assertIn("<<<<<<< HEAD", self.tree.read(MODULE),
                      "the pin conflict must be left for the caller")

    def test_refuses_a_conflict_outside_a_pin_table(self) -> None:
        text = module_text('    "Panel.qml":\n        "%s",\n' % self.ours)
        text = text.replace(
            'def visual_projection(source: str) -> str:\n',
            'def visual_projection(source: str) -> str:\n'
            '<<<<<<< HEAD\n'
            '    return source\n'
            '=======\n'
            '    return source.upper()\n'
            '>>>>>>> trunk\n')
        self.tree.write(MODULE, text)
        before = self.tree.read(MODULE)
        with self.assertRaises(pin_merge_resolve.ResolveError) as caught:
            pin_merge_resolve.resolve(self.tree.root, reason="merged")
        self.assertIn("outside every pin table", str(caught.exception))
        self.assertEqual(self.tree.read(MODULE), before)

    def test_refuses_a_conflict_block_with_code_on_one_side(self) -> None:
        self.tree.write(MODULE, conflict(
            False, self.ours, self.theirs,
            ours_note="note", theirs_note="note").replace(
                "        \"%s\",\n>>>>>>> trunk"
                % self.theirs,
                "        raise SystemExit(1)\n>>>>>>> trunk"))
        with self.assertRaises(pin_merge_resolve.ResolveError) as caught:
            pin_merge_resolve.resolve(self.tree.root, reason="merged")
        self.assertIn("not a comment, a key or a digest",
                      str(caught.exception))

    def test_reason_is_required(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                pin_merge_resolve.main(["--root", str(self.tree.root)])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("--reason", err.getvalue())

    def test_empty_reason_is_refused(self) -> None:
        with self.assertRaises(pin_merge_resolve.ResolveError):
            pin_merge_resolve.resolve(self.tree.root, reason="   ")


OTHER = "prototype/classic/Other.qml"
SECOND_MODULE = "tests/test_nd041_native_settings_controls_wiring.py"

SECOND_MODULE_BODY = '''"""Synthetic rendered-visual pin module: a second table, for atomicity."""
import hashlib

RENDERED_VISUAL_SHA256 = {
%s}

def rendered_visual_half(source: str) -> str:
    return source.replace("\\r\\n", "\\n")
'''


def comment_block(ours_note: str = "branch note: the panel gained a label",
                  theirs_note: str = "trunk note: the panel gained a ring",
                  indent: str = "    ") -> str:
    """A conflict that carries provenance comments and no value of its own."""

    return (
        "<<<<<<< HEAD\n"
        "%s# %s\n"
        "=======\n"
        "%s# %s\n"
        ">>>>>>> trunk\n" % (indent, ours_note, indent, theirs_note))


def value_conflict(ours: str, theirs: str, indent: str = "        ") -> str:
    return (
        "<<<<<<< HEAD\n"
        '%s"%s",\n'
        "=======\n"
        '%s"%s",\n'
        ">>>>>>> trunk\n" % (indent, ours, indent, theirs))


class TwoEntryTests(Fixture):
    """The real shape: a comment block between one entry's value and the next key."""

    def setUp(self) -> None:
        super().setUp()
        self.other_body = PANEL_BODY.replace("panel status", "other status")
        self.tree.write(OTHER, self.other_body)
        # A clean module, so ``expected`` can execute its projection.
        self.tree.write(MODULE, module_text(
            '    "Panel.qml":\n        "%s",\n' % self.digest))
        self.other_digest = self.tree.expected(self.other_body)

    def module(self, middle: str, tail: str = "") -> str:
        return module_text(
            '    "Panel.qml":\n        "%s",\n' % self.digest + middle + tail)

    def test_merges_a_comment_block_that_sits_between_two_entries(self) -> None:
        self.tree.write(MODULE, self.module(
            comment_block(),
            '    "Other.qml":\n        "%s",\n' % self.other_digest))

        result = pin_merge_resolve.resolve(
            self.tree.root, reason="the two panels merged")

        text = self.tree.read(MODULE)
        self.assertEqual(pin_merge_resolve.detect_markers(text), [])
        compile(text, MODULE, "exec")
        self.assertIn("branch note: the panel gained a label", text)
        self.assertIn("trunk note: the panel gained a ring", text)
        # No value was disputed by that block, so no value may be invented.
        self.assertEqual(result.applied, [])
        self.assertEqual(
            self.tree.table(),
            {"Panel.qml": self.digest, "Other.qml": self.other_digest})
        self.assertEqual(text.count('"Panel.qml"'), 1)
        self.assertEqual(text.count('"Other.qml"'), 1)

    def test_writes_the_digest_of_the_entry_below_a_merged_comment_block(self) -> None:
        self.tree.write(MODULE, self.module(
            comment_block(),
            '    "Other.qml":\n' + value_conflict(self.ours, self.theirs)))

        result = pin_merge_resolve.resolve(
            self.tree.root, reason="the two panels merged")

        self.assertEqual([entry.entry for entry in result.applied], ["Other.qml"])
        self.assertEqual(result.applied[0].digest, self.other_digest)
        text = self.tree.read(MODULE)
        compile(text, MODULE, "exec")
        self.assertEqual(pin_merge_resolve.detect_markers(text), [])
        self.assertEqual(
            self.tree.table(),
            {"Panel.qml": self.digest, "Other.qml": self.other_digest})
        self.assertIn("branch note: the panel gained a label", text)
        self.assertIn("trunk note: the panel gained a ring", text)

    def test_keeps_every_comment_line_the_merge_preserved(self) -> None:
        ours_notes = ["branch one", "branch two", "branch three"]
        theirs_notes = ["trunk one", "trunk two"]
        middle = (
            "<<<<<<< HEAD\n"
            + "".join("    # %s\n" % note for note in ours_notes)
            + "=======\n"
            + "".join("    # %s\n" % note for note in theirs_notes)
            + ">>>>>>> trunk\n")
        self.tree.write(MODULE, self.module(
            middle,
            '    "Other.qml":\n' + value_conflict(self.ours, self.theirs)))

        pin_merge_resolve.resolve(self.tree.root, reason="merged")

        text = self.tree.read(MODULE)
        for note in ours_notes + theirs_notes:
            self.assertEqual(text.count("# " + note), 1,
                             "comment %r must survive exactly once" % note)
        compile(text, MODULE, "exec")

    def test_refusal_after_a_resolvable_block_leaves_the_file_byte_identical(self) -> None:
        # A pin conflict that could be resolved, followed by a conflict that is
        # not a pin conflict at all: the second must refuse first, and the first
        # must never be written.
        body = self.module(
            comment_block(),
            '    "Other.qml":\n' + value_conflict(self.ours, self.theirs))
        body = body.replace(
            'def visual_projection(source: str) -> str:\n',
            'def visual_projection(source: str) -> str:\n'
            '<<<<<<< HEAD\n'
            '    return source\n'
            '=======\n'
            '    return source.upper()\n'
            '>>>>>>> trunk\n')
        self.tree.write(MODULE, body)
        before = (self.tree.root / MODULE).read_bytes()

        with self.assertRaises(pin_merge_resolve.ResolveError) as caught:
            pin_merge_resolve.resolve(self.tree.root, reason="merged")

        self.assertIn("outside every pin table", str(caught.exception))
        self.assertEqual((self.tree.root / MODULE).read_bytes(), before,
                         "a refusal must leave every byte on disk untouched")


class AtomicWriteTests(unittest.TestCase):
    """A failure while committing one module must roll the others back."""

    def setUp(self) -> None:
        self._base = Path(tempfile.mkdtemp(prefix="pin_merge_atomic_"))
        self.tree = Tree(self._base)
        self.tree.write(PANEL, PANEL_BODY)
        self.tree.write(MODULE, module_text(
            '    "Panel.qml":\n' + value_conflict("1" * 64, "2" * 64)))
        self.digest = "0" * 64
        self.tree.write(SECOND_MODULE, SECOND_MODULE_BODY % (
            '    "Panel.qml":\n' + value_conflict("3" * 64, "4" * 64)))

    def tearDown(self) -> None:
        shutil.rmtree(self._base, ignore_errors=True)

    def test_a_failure_on_the_second_module_restores_the_first(self) -> None:
        before = {
            module: (self.tree.root / module).read_bytes()
            for module in (MODULE, SECOND_MODULE)
        }
        real = pin_merge_resolve._write_atomic
        calls: list[Path] = []

        def failing(path: Path, text: str) -> None:
            calls.append(Path(path))
            if len(calls) == 2:
                raise OSError("simulated write failure")
            real(path, text)

        with mock.patch.object(pin_merge_resolve, "_write_atomic", failing):
            with self.assertRaises(OSError):
                pin_merge_resolve.resolve(self.tree.root, reason="merged")

        for module, original in before.items():
            self.assertEqual((self.tree.root / module).read_bytes(), original,
                             "%s must be byte-identical after a failed write"
                             % module)


class RealRepositoryTests(unittest.TestCase):
    """The production arithmetic: same digests as the gate CI runs."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.report = pin_audit.audit(REPO)

    def test_tool_computes_every_rewritable_pin_like_pin_audit(self) -> None:
        checked = 0
        for module, tables in pin_merge_resolve.MODULE_TABLES.items():
            path = REPO / module
            namespace = pin_merge_resolve.load_namespace(
                path, path.read_bytes().decode("utf-8"))
            for pin in self.report.pins:
                if pin.module != module or pin.table not in tables:
                    continue
                if pin.computed is None:
                    continue
                relative, digest = pin_merge_resolve.compute_digest(
                    tables[pin.table], namespace, REPO, pin.entry)
                self.assertEqual(relative, pin.file)
                self.assertEqual(digest, pin.computed)
                checked += 1
        self.assertGreater(checked, 0)

    def test_no_pin_module_on_trunk_carries_conflict_markers(self) -> None:
        for module in pin_merge_resolve.MODULE_TABLES:
            path = REPO / module
            if path.is_file():
                self.assertEqual(
                    pin_merge_resolve.detect_markers(
                        path.read_bytes().decode("utf-8")), [], module)


if __name__ == "__main__":
    unittest.main()
