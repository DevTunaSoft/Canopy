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
from tests.subtest_tables_support import assert_rows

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
        assert_rows(self, (
            ('entry.entry', self.assertEqual, lambda: entry.entry, lambda: 'Panel.qml'),
            ('entry.file', self.assertEqual, lambda: entry.file, lambda: PANEL),
            ('entry.digest', self.assertEqual, lambda: entry.digest, lambda: self.digest),
            ('self.tree.table()', self.assertEqual, lambda: self.tree.table(), lambda: {'Panel.qml': self.digest}),
            ('pin_merge_resolve.detect_markers(self.tree....', self.assertEqual, lambda: pin_merge_resolve.detect_markers(self.tree.read(MODULE)), lambda: []),
        ))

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
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: pin_merge_resolve.EXIT_OK),
            ("'PINNED FILE'", self.assertIn, lambda: 'PINNED FILE', lambda: out),
            ('PANEL', self.assertIn, lambda: PANEL, lambda: out),
            ("'Panel.qml'", self.assertIn, lambda: 'Panel.qml', lambda: out),
            ('self.ours[:12]', self.assertIn, lambda: self.ours[:12], lambda: out),
            ('self.theirs[:12]', self.assertIn, lambda: self.theirs[:12], lambda: out),
            ('self.digest[:12]', self.assertIn, lambda: self.digest[:12], lambda: out),
        ))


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
        assert_rows(self, (
            ('pin_merge_resolve.detect_markers(text)', self.assertEqual, lambda: pin_merge_resolve.detect_markers(text), lambda: []),
            ('self.tree.table()', self.assertEqual, lambda: self.tree.table(), lambda: {'Panel.qml': self.digest, 'Other.qml': self.other_digest}),
            ("'branch note: the panel gained a label'", self.assertIn, lambda: 'branch note: the panel gained a label', lambda: text),
            ("'trunk note: the panel gained a ring'", self.assertIn, lambda: 'trunk note: the panel gained a ring', lambda: text),
        ))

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


FOREIGN = "tests/test_c100_dock_intent_wiring.py"

FOREIGN_TEXT = (
    '"""A wiring test, not a pin table: this tool does not own it."""\n'
    "import unittest\n"
    "\n"
    "\n"
    "class WiredTests(unittest.TestCase):\n"
    "    def test_widget_is_wired(self) -> None:\n"
    "<<<<<<< HEAD\n"
    "        self.assertTrue(panel.wired)\n"
    "=======\n"
    "        self.assertEqual(panel.wired, 1)\n"
    ">>>>>>> trunk\n")


class ScopeTests(Fixture):
    """One file this tool does not own must not cost it the files it does.

    Today's shape: a conflict set of three files where the two pin modules were
    perfectly resolvable and one wiring test was not.  Refusing the set meant a
    human did by hand what the tool could have done for two of the three.
    """

    def setUp(self) -> None:
        super().setUp()
        self.other_body = PANEL_BODY.replace("panel status", "other status")
        self.tree.write(OTHER, self.other_body)
        self.tree.write(SECOND_MODULE, SECOND_MODULE_BODY % (
            '    "Other.qml":\n        "%s",\n' % ("0" * 64)))
        namespace = pin_merge_resolve.load_namespace(
            self.tree.root / SECOND_MODULE, self.tree.read(SECOND_MODULE))
        self.other_digest = hashlib.sha256(
            namespace["rendered_visual_half"](self.other_body)
            .encode("utf-8")).hexdigest()
        # A resolvable pin module whose only conflict is provenance comments.
        self.tree.write(MODULE, module_text(
            '    "Panel.qml":\n        "%s",\n' % self.digest + comment_block()))
        # A resolvable pin module with a real value conflict.
        self.tree.write(SECOND_MODULE, SECOND_MODULE_BODY % (
            '    "Other.qml":\n' + value_conflict(self.ours, self.theirs)))
        self.tree.write(FOREIGN, FOREIGN_TEXT)

    def conflicts(self) -> list[str]:
        return [MODULE, SECOND_MODULE, FOREIGN]

    def test_resolves_the_pin_modules_and_names_the_one_it_does_not_own(self) -> None:
        foreign_before = (self.tree.root / FOREIGN).read_bytes()

        result = pin_merge_resolve.resolve(
            self.tree.root, self.conflicts(), reason="the panels merged")

        # Both modules the tool owns are finished: the comment-only block was
        # merged in place and the real conflict carries the merged digest.
        self.assertEqual(
            pin_merge_resolve.detect_markers(self.tree.read(MODULE)), [])
        self.assertEqual(
            pin_merge_resolve.detect_markers(self.tree.read(SECOND_MODULE)), [])
        self.assertEqual(self.tree.table(), {"Panel.qml": self.digest})
        self.assertEqual(pin_merge_resolve._table_values(
            self.tree.read(SECOND_MODULE), "RENDERED_VISUAL_SHA256",
            SECOND_MODULE), {"Other.qml": self.other_digest})
        self.assertIn("branch note: the panel gained a label",
                      self.tree.read(MODULE))

        # The module it does not own is untouched, marker for marker.
        self.assertEqual((self.tree.root / FOREIGN).read_bytes(), foreign_before)
        self.assertEqual(result.remaining, [FOREIGN])
        self.assertEqual([module.module for module in result.modules],
                         [MODULE, SECOND_MODULE])
        self.assertEqual(result.exit_code, pin_merge_resolve.EXIT_PARTIAL)

    def test_cli_exits_partial_with_a_machine_readable_remaining_line(self) -> None:
        code, out, err = self.run_cli(*self.conflicts())

        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: pin_merge_resolve.EXIT_PARTIAL),
            ('err', self.assertEqual, lambda: err, lambda: ''),
            ("'%s partial resolved=2 remaining=1' % pin_m...", self.assertIn, lambda: '%s partial resolved=2 remaining=1' % pin_merge_resolve.RESULT_TAG, lambda: out),
            ("'%s %s' % (pin_merge_resolve.REMAINING_TAG,...", self.assertIn, lambda: '%s %s' % (pin_merge_resolve.REMAINING_TAG, FOREIGN), lambda: out),
            ("'left conflicted for a human: ' + FOREIGN", self.assertIn, lambda: 'left conflicted for a human: ' + FOREIGN, lambda: out),
            ("'<<<<<<< HEAD'", self.assertIn, lambda: '<<<<<<< HEAD', lambda: self.tree.read(FOREIGN)),
        ))

    def test_dry_run_predicts_the_partial_code_and_writes_nothing(self) -> None:
        before = {path: (self.tree.root / path).read_bytes()
                  for path in self.conflicts()}

        result = pin_merge_resolve.resolve(
            self.tree.root, self.conflicts(), reason="merged", dry_run=True)

        self.assertEqual(result.exit_code, pin_merge_resolve.EXIT_PARTIAL)
        self.assertIn("Nothing written", pin_merge_resolve.render(result))
        for path, original in before.items():
            self.assertEqual((self.tree.root / path).read_bytes(), original)

    def test_a_clean_non_pin_path_is_already_done_not_remaining(self) -> None:
        self.tree.write(FOREIGN, FOREIGN_TEXT.replace(
            "<<<<<<< HEAD\n"
            "        self.assertTrue(panel.wired)\n"
            "=======\n"
            "        self.assertEqual(panel.wired, 1)\n"
            ">>>>>>> trunk\n", "        self.assertTrue(panel.wired)\n"))

        result = pin_merge_resolve.resolve(
            self.tree.root, [MODULE, FOREIGN], reason="merged")

        self.assertEqual(result.remaining, [])
        self.assertEqual(result.already_clean, [FOREIGN])
        self.assertEqual(result.exit_code, pin_merge_resolve.EXIT_OK)

    def test_an_absent_path_is_never_reported_as_already_done(self) -> None:
        # A delete/modify conflict leaves no file to read: calling that "clean"
        # would tell the caller the merge is finished when it is not.
        (self.tree.root / FOREIGN).unlink()

        result = pin_merge_resolve.resolve(
            self.tree.root, [MODULE, FOREIGN], reason="merged")

        self.assertEqual(result.remaining, [FOREIGN])
        self.assertEqual(result.exit_code, pin_merge_resolve.EXIT_PARTIAL)
        self.assertIn("absent", result.unresolved[0].reason)

    def test_a_pin_module_that_cannot_be_proved_writes_nothing_at_all(self) -> None:
        # The pinned file itself still carries markers, so no digest over it can
        # mean anything.  Alone in the set, that is still a whole refusal.
        self.tree.write(MODULE, module_text(
            '    "Panel.qml":\n' + value_conflict(self.ours, self.theirs)))
        self.tree.write(PANEL, PANEL_BODY
                        + "<<<<<<< HEAD\n// ours\n=======\n// theirs\n"
                        + ">>>>>>> trunk\n")
        before = (self.tree.root / MODULE).read_bytes()

        with self.assertRaises(pin_merge_resolve.ResolveError) as caught:
            pin_merge_resolve.resolve(self.tree.root, [MODULE], reason="merged")

        self.assertIn("refusing to hash a conflicted file", str(caught.exception))
        self.assertIn(MODULE, str(caught.exception))
        self.assertEqual((self.tree.root / MODULE).read_bytes(), before,
                         "a whole refusal must leave every byte untouched")

    def test_one_unprovable_pin_module_does_not_stop_the_other(self) -> None:
        self.tree.write(MODULE, module_text(
            '    "Panel.qml":\n' + value_conflict(self.ours, self.theirs)))
        self.tree.write(PANEL, PANEL_BODY
                        + "<<<<<<< HEAD\n// ours\n=======\n// theirs\n"
                        + ">>>>>>> trunk\n")
        unprovable = (self.tree.root / MODULE).read_bytes()

        result = pin_merge_resolve.resolve(
            self.tree.root, [MODULE, SECOND_MODULE], reason="merged")

        assert_rows(self, (
            ('(self.tree.root / MODULE).read_bytes()', self.assertEqual, lambda: (self.tree.root / MODULE).read_bytes(), lambda: unprovable),
            ('pin_merge_resolve.detect_markers(self.tree....', self.assertEqual, lambda: pin_merge_resolve.detect_markers(self.tree.read(SECOND_MODULE)), lambda: []),
            ('result.remaining', self.assertEqual, lambda: result.remaining, lambda: [MODULE]),
            ('result.exit_code', self.assertEqual, lambda: result.exit_code, lambda: pin_merge_resolve.EXIT_PARTIAL),
            ("'conflicted file'", self.assertIn, lambda: 'conflicted file', lambda: result.unresolved[0].reason),
        ))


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
