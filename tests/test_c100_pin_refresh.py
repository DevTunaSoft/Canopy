"""C100: pin_refresh turns a stale pin into an explicit, reviewable step.

The digest arithmetic belongs to ``tools/qa/pin_audit.py``; these tests never
re-derive a digest by hand.  They build a temporary tree that holds a pin
module, the pinned bytes and the reader modules, then hand ``refresh`` an
``AuditReport`` shaped exactly like the one the real audit returns.  That keeps
the tests focused on the decisions this tool owns: which entries may move, what
it refuses, and what a reviewer is shown.

One integration test runs the real audit against this checkout and asserts the
tool agrees with the gate CI runs, so the injection above cannot drift from
production behaviour.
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

from tools.qa import pin_audit, pin_refresh
from tests.subtest_tables_support import assert_rows

REPO = Path(__file__).resolve().parents[1]

MERGED = ("tests/test_native_display_response.py", "MERGED_SHA256")
PROJECTION = ("tests/test_classic_status_a11y.py",
              "BASE_VISUAL_PROJECTION_SHA256")

MAIN = "prototype/classic/main.cpp"
PANEL = "prototype/classic/SettingsPanel.qml"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Tree:
    """A temporary checkout with just the files a pin decision needs."""

    def __init__(self, base: Path) -> None:
        self.root = base / "repo"
        self.root.mkdir(parents=True)

    def write(self, relative: str, text: str | bytes) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_bytes(text.encode("utf-8"))
        return path

    def read(self, relative: str) -> str:
        return (self.root / relative).read_bytes().decode("utf-8")

    def table(self, relative: str) -> dict[str, str]:
        check, table = MERGED if relative.endswith(
            "test_native_display_response.py") else PROJECTION
        return pin_refresh._table_values(self.read(relative), table, relative)

    def digest(self, relative: str) -> str:
        return sha(self.read(relative))

    def report(self, pins: list[pin_audit.Pin],
               missing: list[pin_audit.Pin] | None = None,
               errors: list[str] | None = None) -> pin_audit.AuditReport:
        return pin_audit.AuditReport(
            root=self.root, pins=pins + list(missing or []),
            errors=list(errors or []), head="deadbeef", branch="fixture")


def merged_text(entries: dict[str, str], extra: str = "") -> str:
    body = "".join('    %r:\n        %r,\n' % (key, digest)
                   for key, digest in entries.items())
    return "MERGED_SHA256 = {\n%s%s}\n" % (extra, body)


def projection_text(entries: dict[str, str]) -> str:
    body = "".join('    %r:\n        %r,\n' % (key, digest)
                   for key, digest in entries.items())
    return "BASE_VISUAL_PROJECTION_SHA256 = {\n%s}\n" % body


def pin(kind: str, module: str, table: str, file: str, entry: str,
        recorded: str, computed: str | None) -> pin_audit.Pin:
    if computed is None:
        status = pin_audit.SOURCE_MISSING
    elif computed == recorded:
        status = pin_audit.MATCH
    else:
        status = pin_audit.STALE
    return pin_audit.Pin(
        kind=kind, table=table, module=module, file=file, entry=entry,
        recorded=recorded, computed=computed, status=status,
        function="fixture", candidate=computed if status == pin_audit.STALE
        else None)


def merged_pin(tree: Tree, entry: str = MAIN,
               recorded: str | None = None) -> pin_audit.Pin:
    return pin("file_sha256", MERGED[0], MERGED[1], entry,
               entry, recorded or tree.table(MERGED[0])[entry],
               tree.digest(entry))


def run(argv: list[str], report: pin_audit.AuditReport | None = None
        ) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        if report is None:
            code = pin_refresh.main(argv)
        else:
            with mock.patch.object(pin_refresh.pin_audit, "audit",
                                   return_value=report):
                code = pin_refresh.main(argv)
    return code, out.getvalue(), err.getvalue()


class Fixture(unittest.TestCase):
    # Real sources are kilobytes, not bytes: the growth guard compares the
    # refresh's attribution line with the size of the file it describes, so a
    # fixture has to be shaped like the file the guard was written for.
    MAIN_BODY = ("// Canopy Classic host entry point.\n"
                 "// The display-response modules are wired here; nothing in\n"
                 "// this fixture renders, but the byte count is realistic so\n"
                 "// the refresh guard is exercised the way production uses it.\n"
                 "int main(int argc, char **argv) {\n"
                 "    const char *program = argc > 0 ? argv[0] : \"canopy\";\n"
                 "    (void)program;\n"
                 "    return 0;\n"
                 "}\n") * 8
    PANEL_BODY = ("import QtQuick\n"
                  "Item {\n"
                  "    // A11Y-ANNOUNCE-BEGIN\n"
                  "    Accessible.name: \"settings status\"\n"
                  "    // A11Y-ANNOUNCE-END\n"
                  "    property int dockSize: 96\n"
                  "    visible: opened\n"
                  "    Text { text: \"settings\" }\n"
                  "}\n") * 8

    def setUp(self) -> None:
        self._base = Path(tempfile.mkdtemp(prefix="pin_refresh_"))
        self.tree = Tree(self._base)
        self.tree.write(MAIN, self.MAIN_BODY)
        self.tree.write(PANEL, self.PANEL_BODY)
        self.tree.write(MERGED[0],
                        merged_text({MAIN: self.tree.digest(MAIN)}))

    def tearDown(self) -> None:
        shutil.rmtree(self._base, ignore_errors=True)

    def stale_main(self) -> None:
        """Change main.cpp without touching its pin: the real failure mode."""

        self.tree.write(MAIN, self.MAIN_BODY.replace("return 0;",
                                                     "return 1;", 1))


class CheckTests(Fixture):
    def test_check_reports_both_digests_for_one_stale_pin(self) -> None:
        self.stale_main()
        stale = merged_pin(self.tree)
        code, out, _ = run(["check", "--root", str(self.tree.root)],
                           self.tree.report([stale]))
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: pin_refresh.EXIT_STALE),
            ("'STALE  ' + MAIN", self.assertIn, lambda: 'STALE  ' + MAIN, lambda: out),
            ("'recorded ' + stale.recorded", self.assertIn, lambda: 'recorded ' + stale.recorded, lambda: out),
            ("'computed ' + stale.computed", self.assertIn, lambda: 'computed ' + stale.computed, lambda: out),
            ("'1 pin(s): 0 match, 1 stale, 0 source-missing'", self.assertIn, lambda: '1 pin(s): 0 match, 1 stale, 0 source-missing', lambda: out),
        ))

    def test_check_exits_zero_when_nothing_is_stale(self) -> None:
        good = merged_pin(self.tree)
        code, out, _ = run(["check", "--root", str(self.tree.root)],
                           self.tree.report([good]))
        self.assertEqual(code, 0)
        self.assertNotIn("STALE", out)
        self.assertIn("1 pin(s): 1 match, 0 stale", out)

    def test_check_lists_several_stale_pins(self) -> None:
        self.stale_main()
        self.tree.write(PANEL, "Item { visible: opened; radius: 4 }\n")
        pins = [merged_pin(self.tree),
                pin("visual_projection", PROJECTION[0], PROJECTION[1], PANEL,
                    "SettingsPanel.qml", "0" * 64, self.tree.digest(PANEL))]
        code, out, _ = run(["check", "--root", str(self.tree.root)],
                           self.tree.report(pins))
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: pin_refresh.EXIT_STALE),
            ("'STALE  ' + MAIN", self.assertIn, lambda: 'STALE  ' + MAIN, lambda: out),
            ("'STALE  ' + PANEL", self.assertIn, lambda: 'STALE  ' + PANEL, lambda: out),
            ("'0 match, 2 stale'", self.assertIn, lambda: '0 match, 2 stale', lambda: out),
        ))

    def test_check_fails_closed_when_a_pin_names_a_missing_file(self) -> None:
        gone = pin("file_sha256", MERGED[0], MERGED[1],
                   "prototype/classic/gone.cpp", "prototype/classic/gone.cpp",
                   "1" * 64, None)
        code, out, _ = run(["check", "--root", str(self.tree.root)],
                           self.tree.report([], missing=[gone]))
        self.assertEqual(code, pin_refresh.EXIT_ERROR)
        self.assertIn("SOURCE_MISSING  prototype/classic/gone.cpp", out)

    def test_check_fails_closed_when_the_audit_itself_errors(self) -> None:
        code, out, _ = run(["check", "--root", str(self.tree.root)],
                           self.tree.report([], errors=["cannot import"]))
        self.assertEqual(code, pin_refresh.EXIT_ERROR)
        self.assertIn("FAIL CLOSED", out)

    def test_check_writes_nothing(self) -> None:
        self.stale_main()
        before = {path: path.stat().st_mtime_ns
                  for path in self.tree.root.rglob("*") if path.is_file()}
        run(["check", "--root", str(self.tree.root)],
            self.tree.report([merged_pin(self.tree)]))
        after = {path: path.stat().st_mtime_ns
                 for path in self.tree.root.rglob("*") if path.is_file()}
        self.assertEqual(before.keys(), after.keys())
        self.assertEqual(before, after)


class RefreshRefusalTests(Fixture):
    def test_refresh_without_a_reason_is_a_usage_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                pin_refresh.main(["refresh", "--root", str(self.tree.root)])
        self.assertEqual(caught.exception.code, 2)

    def test_refresh_refuses_an_empty_reason(self) -> None:
        with self.assertRaises(pin_refresh.RefreshError) as caught:
            pin_refresh.refresh(self.tree.root, reason="")
        self.assertIn("--reason", str(caught.exception))

    def test_refresh_refuses_a_whitespace_only_reason(self) -> None:
        with self.assertRaises(pin_refresh.RefreshError):
            pin_refresh.refresh(self.tree.root, reason="  \t \n ")

    def test_refresh_refuses_a_reason_that_is_an_option(self) -> None:
        with self.assertRaises(pin_refresh.RefreshError) as caught:
            pin_refresh.refresh(self.tree.root, reason="--yes")
        self.assertIn("sentence", str(caught.exception))

    def test_refresh_refuses_when_a_pin_names_a_missing_file(self) -> None:
        before = self.tree.read(MERGED[0])
        gone = pin("file_sha256", MERGED[0], MERGED[1],
                   "prototype/classic/gone.cpp", "prototype/classic/gone.cpp",
                   "2" * 64, None)
        with self.assertRaises(pin_refresh.RefreshError) as caught:
            pin_refresh.refresh(self.tree.root, "should refuse",
                                report=self.tree.report([], missing=[gone]))
        self.assertIn("does not exist", str(caught.exception))
        self.assertEqual(self.tree.read(MERGED[0]), before)

    def test_refresh_refuses_when_the_audit_errors(self) -> None:
        with self.assertRaises(pin_refresh.RefreshError):
            pin_refresh.refresh(self.tree.root, "should refuse",
                                report=self.tree.report([], errors=["boom"]))

    def test_refresh_refuses_an_edit_larger_than_the_file_it_describes(
            self) -> None:
        tiny = "prototype/classic/tiny.cpp"
        self.tree.write(tiny, "x")
        self.tree.write(MERGED[0],
                        merged_text({tiny: self.tree.digest(tiny)}))
        before = self.tree.read(MERGED[0])
        self.tree.write(tiny, "y")
        with self.assertRaises(pin_refresh.RefreshError) as caught:
            pin_refresh.refresh(self.tree.root, reason="r" * 400,
                                report=self.tree.report(
                                    [merged_pin(self.tree, tiny)]))
        self.assertIn("more than the 1-byte file", str(caught.exception))
        self.assertEqual(self.tree.read(MERGED[0]), before)

    def test_refresh_refuses_a_table_it_does_not_own(self) -> None:
        guard = pin("protected_asset", "tools/protected_asset_guard.py",
                    "PROTECTED_FILES", "prototype/classic/Theme.qml",
                    "prototype/classic/Theme.qml", "3" * 64, "4" * 64)
        result = pin_refresh.refresh(self.tree.root, "owner decision pending",
                                     report=self.tree.report([guard]))
        self.assertEqual(result.refused, [guard])
        self.assertEqual(result.applied, [])
        self.assertEqual(result.exit_code, pin_refresh.EXIT_REFUSED)

    def test_refresh_refuses_a_dirty_pinned_source(self) -> None:
        self.stale_main()
        report = self.tree.report([merged_pin(self.tree)])
        with mock.patch.object(pin_refresh.pin_audit, "_worktree_state",
                               return_value=("deadbeef", "fixture",
                                             frozenset({MAIN}))):
            with self.assertRaises(pin_refresh.RefreshError) as caught:
                pin_refresh.refresh(self.tree.root, "would self-approve",
                                    report=report)
        self.assertIn("uncommitted change", str(caught.exception))
        self.assertIn(MAIN, str(caught.exception))

    def test_refresh_refuses_a_duplicated_entry(self) -> None:
        digest = self.tree.digest(MAIN)
        self.tree.write(MERGED[0], merged_text({MAIN: digest})[:-2]
                        + '    %r:\n        %r,\n}\n' % (MAIN, digest))
        self.stale_main()
        before = self.tree.read(MERGED[0])
        with self.assertRaises(pin_refresh.RefreshError) as caught:
            pin_refresh.refresh(self.tree.root, "ambiguous",
                                report=self.tree.report([merged_pin(self.tree)]))
        self.assertIn("exactly one", str(caught.exception))
        self.assertEqual(self.tree.read(MERGED[0]), before)

    def test_refresh_refuses_when_the_recorded_value_moved_since_check(
            self) -> None:
        self.stale_main()
        stale = merged_pin(self.tree)
        moved = pin_audit.Pin(
            kind=stale.kind, table=stale.table, module=stale.module,
            file=stale.file, entry=stale.entry, recorded="5" * 64,
            computed=stale.computed, status=pin_audit.STALE,
            function="fixture", candidate=stale.computed)
        with self.assertRaises(pin_refresh.RefreshError) as caught:
            pin_refresh.refresh(self.tree.root, "race",
                                report=self.tree.report([moved]))
        self.assertIn("re-run check", str(caught.exception))


class RefreshRewriteTests(Fixture):
    def test_refresh_rewrites_exactly_one_stale_digest(self) -> None:
        self.stale_main()
        result = pin_refresh.refresh(self.tree.root, "probe returns 1",
                                     report=self.tree.report(
                                         [merged_pin(self.tree)]))
        self.assertEqual(len(result.applied), 1)
        self.assertEqual(self.tree.table(MERGED[0])[MAIN],
                         self.tree.digest(MAIN))
        self.assertEqual(pin_refresh._table_values(
            self.tree.read(MERGED[0]), MERGED[1], MERGED[0])[MAIN],
            self.tree.digest(MAIN))

    def test_refresh_rewrites_several_entries_in_one_table(self) -> None:
        self.tree.write(MERGED[0], merged_text({
            MAIN: self.tree.digest(MAIN),
            PANEL: self.tree.digest(PANEL),
        }))
        self.stale_main()
        self.tree.write(PANEL, self.PANEL_BODY + "// radius 8\n")
        result = pin_refresh.refresh(
            self.tree.root, "the panel gains a radius",
            report=self.tree.report([merged_pin(self.tree, MAIN),
                                     merged_pin(self.tree, PANEL)]))
        self.assertEqual(len(result.applied), 2)
        table = self.tree.table(MERGED[0])
        self.assertEqual(table[MAIN], self.tree.digest(MAIN))
        self.assertEqual(table[PANEL], self.tree.digest(PANEL))

    def test_refresh_never_touches_a_matching_pin(self) -> None:
        other = "prototype/classic/dock.cpp"
        self.tree.write(other, "dock\n")
        good = self.tree.digest(other)
        self.tree.write(MERGED[0], merged_text({
            MAIN: self.tree.digest(MAIN), other: good,
        }))
        self.stale_main()
        pin_refresh.refresh(self.tree.root, "only main moved",
                            report=self.tree.report([merged_pin(self.tree)]))
        text = self.tree.read(MERGED[0])
        self.assertIn("    %r:\n        %r," % (other, good), text)
        self.assertNotIn("# Pin refreshed by tools/qa/pin_refresh.py: only "
                         "main moved\n    %r:" % other, text)

    def test_refresh_leaves_unrelated_table_comments_in_place(self) -> None:
        reason_comment = ("    # Old pin: 9b1bce7bf4c382118b43066a3d4e14abdb4531c"
                          "7fa7213b3a37a1ee2e20b2d17\n")
        self.tree.write(MERGED[0],
                        merged_text({MAIN: self.tree.digest(MAIN)},
                                    extra=reason_comment))
        self.stale_main()
        pin_refresh.refresh(self.tree.root, "new probe",
                            report=self.tree.report([merged_pin(self.tree)]))
        self.assertIn(reason_comment.strip(), self.tree.read(MERGED[0]))

    def test_refresh_steps_over_pin_notes_between_key_and_digest(self) -> None:
        note = ("        # Old pin: 9b1bce7bf4c382118b43066a3d4e14abdb4531c7fa"
                "7213b3a37a1ee2e20b2d17\n"
                "        # Refreshed for one context property.\n")
        self.tree.write(MERGED[0],
                        "MERGED_SHA256 = {\n    %r:\n%s        %r,\n}\n"
                        % (MAIN, note, self.tree.digest(MAIN)))
        self.stale_main()
        pin_refresh.refresh(self.tree.root, "notes must survive",
                            report=self.tree.report([merged_pin(self.tree)]))
        text = self.tree.read(MERGED[0])
        self.assertIn(note, text)
        self.assertEqual(self.tree.table(MERGED[0])[MAIN],
                         self.tree.digest(MAIN))
        # The new attribution line sits above the key, not between the key and
        # the notes that already document the entry.
        comment = text.index("Pin refreshed by tools/qa/pin_refresh.py")
        self.assertLess(comment, text.index("'prototype/classic/main.cpp'"))

    def test_refresh_handles_a_shared_line_entry_without_a_comment(self) -> None:
        self.tree.write(MERGED[0], "MERGED_SHA256 = {%r: %r}\n"
                        % (MAIN, self.tree.digest(MAIN)))
        self.stale_main()
        pin_refresh.refresh(self.tree.root, "shared line table",
                            report=self.tree.report([merged_pin(self.tree)]))
        text = self.tree.read(MERGED[0])
        self.assertEqual(self.tree.table(MERGED[0])[MAIN],
                         self.tree.digest(MAIN))
        self.assertNotIn("# Pin refreshed by", text)
        compile(text, MERGED[0], "exec")

    def test_refresh_preserves_crlf_line_endings(self) -> None:
        self.tree.write(MERGED[0], merged_text(
            {MAIN: self.tree.digest(MAIN)}).replace("\n", "\r\n"))
        self.stale_main()
        pin_refresh.refresh(self.tree.root, "crlf checkout",
                            report=self.tree.report([merged_pin(self.tree)]))
        data = (self.tree.root / MERGED[0]).read_bytes()
        self.assertIn(b"Pin refreshed by tools/qa/pin_refresh.py", data)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"),
                         "a refresh must not mix CRLF and LF")
        self.assertEqual(pin_refresh._table_values(
            data.decode("utf-8"), MERGED[1], MERGED[0])[MAIN],
            self.tree.digest(MAIN))

    def test_refresh_is_idempotent(self) -> None:
        self.stale_main()
        pin_refresh.refresh(self.tree.root, "first pass",
                            report=self.tree.report([merged_pin(self.tree)]))
        settled = self.tree.read(MERGED[0])
        clean = self.tree.report([merged_pin(self.tree)])
        result = pin_refresh.refresh(self.tree.root, "second pass",
                                     report=clean)
        assert_rows(self, (
            ('result.stale_before', self.assertEqual, lambda: result.stale_before, lambda: 0),
            ('result.files', self.assertEqual, lambda: result.files, lambda: []),
            ('result.exit_code', self.assertEqual, lambda: result.exit_code, lambda: 0),
            ('self.tree.read(MERGED[0])', self.assertEqual, lambda: self.tree.read(MERGED[0]), lambda: settled),
            ("'idempotent no-op'", self.assertIn, lambda: 'idempotent no-op', lambda: pin_refresh.render_refresh(result, 'second pass')),
        ))

    def test_refresh_records_the_reason_in_one_attribution_line(self) -> None:
        self.stale_main()
        pin_refresh.refresh(
            self.tree.root,
            "the launch probe now returns 1 so the smoke test can see a "
            "non-zero exit",
            report=self.tree.report([merged_pin(self.tree)]))
        lines = self.tree.read(MERGED[0]).splitlines()
        start = next(index for index, line in enumerate(lines)
                     if "Pin refreshed by tools/qa/pin_refresh.py" in line)
        key = next(index for index, line in enumerate(lines)
                   if "'prototype/classic/main.cpp':" in line)
        block = lines[start:key]
        self.assertTrue(block)
        self.assertTrue(all(line.strip().startswith("#") for line in block))
        self.assertTrue(all(len(line) <= 78 for line in block))
        self.assertIn("non-zero exit", " ".join(block))
        self.assertEqual(sum("# Pin refreshed by" in line for line in block), 1)

    def test_refresh_prints_a_unified_diff_of_the_pin_table(self) -> None:
        self.stale_main()
        stale = merged_pin(self.tree)
        result = pin_refresh.refresh(self.tree.root, "probe changed",
                                     report=self.tree.report([stale]))
        rendered = pin_refresh.render_refresh(result, "probe changed")
        assert_rows(self, (
            ("'--- a/' + MERGED[0]", self.assertIn, lambda: '--- a/' + MERGED[0], lambda: rendered),
            ("'+++ b/' + MERGED[0]", self.assertIn, lambda: '+++ b/' + MERGED[0], lambda: rendered),
            ("'@@'", self.assertIn, lambda: '@@', lambda: rendered),
            ("'-        '' + stale.recorded", self.assertIn, lambda: "-        '" + stale.recorded, lambda: rendered),
            ("'+        '' + (stale.computed or '')", self.assertIn, lambda: "+        '" + (stale.computed or ''), lambda: rendered),
            ("'Suggested commit message'", self.assertIn, lambda: 'Suggested commit message', lambda: rendered),
            ("'does not decide whether a change was appro...", self.assertIn, lambda: 'does not decide whether a change was approved', lambda: rendered),
        ))

    def test_refresh_dry_run_writes_nothing_but_shows_the_plan(self) -> None:
        self.stale_main()
        before = self.tree.read(MERGED[0])
        result = pin_refresh.refresh(self.tree.root, "plan only",
                                     report=self.tree.report(
                                         [merged_pin(self.tree)]),
                                     dry_run=True)
        self.assertEqual(self.tree.read(MERGED[0]), before)
        self.assertTrue(result.dry_run)
        rendered = pin_refresh.render_refresh(result, "plan only")
        self.assertIn("planned (nothing written)", rendered)
        self.assertIn("--- a/" + MERGED[0], rendered)

    def test_refresh_keeps_the_file_parseable_and_other_tables_alone(self) -> None:
        self.tree.write(PROJECTION[0],
                        projection_text({"SettingsPanel.qml":
                                         self.tree.digest(PANEL)}))
        projection_before = self.tree.read(PROJECTION[0])
        self.stale_main()
        pin_refresh.refresh(self.tree.root, "main only",
                            report=self.tree.report([merged_pin(self.tree)]))
        self.assertEqual(self.tree.read(PROJECTION[0]), projection_before)
        compile(self.tree.read(MERGED[0]), MERGED[0], "exec")


class ExplainTests(Fixture):
    def setUp(self) -> None:
        super().setUp()
        self.tree.write("tests/test_native_display_response.py",
                        self.tree.read(MERGED[0]))
        self.tree.write("tests/test_other_reader.py",
                        "from tests.test_native_display_response import "
                        "MERGED_SHA256\n\nassert MERGED_SHA256\n")

    def test_explain_names_the_pin_table_and_the_asserting_module(self) -> None:
        report = self.tree.report([merged_pin(self.tree)])
        text = pin_refresh.explain(self.tree.root, MAIN, report=report)
        self.assertIn("table=MERGED_SHA256", text)
        self.assertIn("module=tests/test_native_display_response.py", text)
        self.assertIn("this is where the assertion fails", text)

    def test_explain_names_every_reader_of_the_pin(self) -> None:
        report = self.tree.report([merged_pin(self.tree)])
        text = pin_refresh.explain(self.tree.root, MAIN, report=report)
        self.assertIn("tests/test_other_reader.py", text)
        self.assertIn("tests/test_other_reader.py\n       reads the same "
                      "table;", text)
        self.assertIn("readers:", text)

    def test_explain_reports_two_pins_for_one_file(self) -> None:
        self.tree.write(MERGED[0], merged_text({
            MAIN: self.tree.digest(MAIN),
            PANEL: self.tree.digest(PANEL),
        }))
        pins = [
            merged_pin(self.tree, PANEL),
            pin("visual_projection", PROJECTION[0], PROJECTION[1], PANEL,
                "SettingsPanel.qml", "0" * 64, self.tree.digest(PANEL)),
        ]
        text = pin_refresh.explain(self.tree.root, PANEL,
                                   report=self.tree.report(pins))
        self.assertIn("2 pin(s) cover it.", text)
        self.assertIn("MERGED_SHA256", text)
        self.assertIn("BASE_VISUAL_PROJECTION_SHA256", text)

    def test_explain_says_a_change_is_not_an_approval(self) -> None:
        text = pin_refresh.explain(self.tree.root, MAIN,
                                   report=self.tree.report(
                                       [merged_pin(self.tree)]))
        self.assertIn("does not decide whether a change was approved", text)
        self.assertIn("mistyped", text)

    def test_explain_reports_a_file_with_no_pin_and_exits_one(self) -> None:
        self.tree.write("prototype/classic/unpinned.qml", "Item {}\n")
        report = self.tree.report([merged_pin(self.tree)])
        code, out, _ = run(["explain", "prototype/classic/unpinned.qml",
                            "--root", str(self.tree.root)], report)
        self.assertEqual(code, pin_refresh.EXIT_STALE)
        self.assertIn("No pin covers this file.", out)

    def test_explain_of_a_missing_file_fails_closed(self) -> None:
        with mock.patch.object(pin_refresh.pin_audit, "audit",
                               return_value=self.tree.report([])):
            code, _, err = run(["explain", "prototype/classic/nothere.qml",
                                "--root", str(self.tree.root)])
        self.assertEqual(code, pin_refresh.EXIT_ERROR)
        self.assertIn("does not exist", err)


class RealRepositoryTests(unittest.TestCase):
    """The production path: the real audit, read-only, at this commit."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.report = pin_audit.audit(REPO)

    def test_check_agrees_with_the_gate_ci_runs(self) -> None:
        expected = self.report.exit_code("check")
        code, out, _ = run(["check", "--root", str(REPO)])
        self.assertEqual(code, expected)
        self.assertEqual(expected, 0,
                         "the trunk should have no stale pins; if this fails "
                         "the branch is carrying a stale pin")
        self.assertIn("pin_audit.py:audit()", out)

    def test_explain_main_cpp_names_the_merged_pin(self) -> None:
        text = pin_refresh.explain(REPO, MAIN, report=self.report)
        self.assertIn("MERGED_SHA256", text)
        self.assertIn("tests/test_native_display_response.py", text)

    def test_explain_of_an_unpinned_source_says_so(self) -> None:
        text = pin_refresh.explain(REPO, "tools/qa/pin_refresh.py",
                                   report=self.report)
        self.assertIn("No pin covers this file.", text)


class GapPinTests(unittest.TestCase):
    """A committed gap pin moves only by the census's own arithmetic."""

    def _tree(self, how: str, target: bytes | None) -> tuple[Tree, pin_audit.AuditReport, str]:
        base = Path(tempfile.mkdtemp(prefix="pin-gap-"))
        tree = Tree(base)
        module = "tests/test_native_archive_rebuild.py"
        tree.write(module, "KPKG_SHA256 = '%s'\n" % ("0" * 64))
        relative = "scratch/native_build_baseline/archive.tar.gz"
        if target is not None:
            tree.write(relative, target)
        gap = pin_audit.Gap(module, "KPKG_SHA256", "", how)
        report = pin_audit.AuditReport(
            root=tree.root, pins=[], errors=[], head="deadbeef",
            branch="fixture", gaps=[gap])
        return tree, report, module

    def test_committed_gap_pin_refreshes_from_the_census_projection(self):
        payload = b"rebuilt archive" * 64
        tree, report, module = self._tree(
            "sha256:scratch/native_build_baseline/archive.tar.gz", payload)
        code, out, err = run(
            ["refresh", "--root", str(tree.root),
             "--reason", "rebuilt the archive"], report)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("KPKG_SHA256", out)
        self.assertIn(hashlib.sha256(payload).hexdigest(), out)
        written = tree.read(module)
        self.assertEqual(pin_refresh._scalar_value(written, "KPKG_SHA256", module),
                         hashlib.sha256(payload).hexdigest())

    def test_unverified_gap_is_never_guessed(self):
        tree, report, module = self._tree("unverified", None)
        before = tree.read(module)
        code, _, err = run(["refresh", "--reason", "rebuilt the archive"], report)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(tree.read(module), before)


if __name__ == "__main__":
    unittest.main()
