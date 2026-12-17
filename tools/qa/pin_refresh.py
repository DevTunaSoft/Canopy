#!/usr/bin/env python3
"""Make a stale pin an explicit, reviewable step instead of a forgotten one.

The digest arithmetic is **not** reimplemented here.  ``check`` calls
``tools/qa/pin_audit.py:audit()`` -- the same function the Pins CI job runs --
and only adds the reporting this workflow needs.  If this tool and CI ever
disagree about whether a pin is stale, the bug is in this file, not in two
divergent hash functions.

Modes
    check     report every pinned file whose bytes differ from its pin, with
              both digests; exit 1 when any pin is stale.
    refresh   rewrite exactly the stale digests of the plain sha256 and
              committed-blob tables, record the reason, print the pin-table
              diff, and prove the result by re-reading the table it just
              wrote.
    explain   say which pin covers a file, which tests read that pin, and what
              a change to the file means for each of them.

A refresh is a digest swap plus one attribution line.  It is deliberately not
able to touch a pin whose file did not change, and it refuses rather than
guesses in every case it cannot handle (unknown table, missing source, dirty
pinned file, an edit larger than the file it describes).

What this does not do
    It does not decide whether a visual change was approved.  It only proves
    that the recorded digest equals the bytes on disk, and it cannot tell a
    changed file from a mistyped pin.  A reviewer still needs the diff of the
    pinned file itself, a rendering or projection diff for a visual change, the
    owner's recorded decision for approved art, and the refresh in its own
    commit, separate from the change it describes (docs/PIN_WORKFLOW.md).

Usage
    python tools/qa/pin_refresh.py check [--root PATH]
    python tools/qa/pin_refresh.py refresh --reason "..." [--root PATH]
    python tools/qa/pin_refresh.py explain <file> [--root PATH]

Exit codes
    0  check: every pin matches.  refresh: every stale pin was rewritten.
       explain: the file is covered and described.
    1  check: at least one pin is stale.  refresh: something was refused, so
       the tree is not clean.  explain: no pin covers this file.
    2  fail closed: the audit could not complete, a pin names a missing file,
       a reason was missing/empty, an edit would exceed the file it describes,
       or a target table is not one this tool may rewrite.
"""
from __future__ import annotations

import argparse
import ast
import difflib
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

# ``python tools/qa/pin_refresh.py`` puts tools/qa, not the repo root, on
# sys.path.  Add the root so the shared audit imports the same way it does
# under ``-m`` and from the CI job.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.qa import pin_audit

ROOT = Path(__file__).resolve().parents[2]

EXIT_OK = 0
EXIT_STALE = 1
EXIT_REFUSED = 1
EXIT_ERROR = 2

TOOL = "tools/qa/pin_refresh.py"

# The tables this tool may rewrite.  They are keyed by module *and* table so a
# new sha256 table in an old module is refused rather than edited blind.  Each
# one is a flat literal mapping of key -> digest -- 64-hex sha256, or the
# 40-hex git blob id of the same committed bytes -- which is what makes a
# byte-precise, line-addressed rewrite possible.
REWRITABLE: dict[tuple[str, str], str] = {
    ("tests/test_classic_status_a11y.py",
     "BASE_VISUAL_PROJECTION_SHA256"):
        "sha256 of the visible projection: the five Classic panels with every "
        "Accessible.* line and the A11Y-ANNOUNCE block removed",
    ("tests/test_nd041_native_settings_controls_wiring.py",
     "RENDERED_VISUAL_SHA256"):
        "sha256 of the rendered half, from the first `visible: opened` line "
        "to EOF",
    ("tests/test_native_display_response.py",
     "MERGED_SHA256"):
        "sha256 of the whole file: every byte, comments and whitespace "
        "included; it cannot tell a visual change from a nonvisual one",
    ("tests/test_c100_dock_intent_wiring.py",
     "MAIN_CPP_SHA256"):
        "sha256 of the whole of prototype/classic/main.cpp: every byte, "
        "comments and whitespace included; the module asserts it to prove its "
        "dock contract was written against these bytes",
    ("tests/test_c100_dock_intent_wiring.py",
     "MAIN_CPP_GIT_BLOB_SHA1"):
        "git blob id of the same bytes -- sha1('blob <len>\\0' + bytes) over "
        "HEAD:prototype/classic/main.cpp, so it can only move when the "
        "committed bytes move",
    ("tests/test_native_archive_rebuild.py",
     "KPKG_SHA256"):
        "sha256 of the committed shipped KPackage archive; a rebuilt archive "
        "must be re-pinned in its own commit",
}

# Rectangular gap pins (a bare scalar, not a dict table) that this tool may
# move.  A gap is deliberately absent from pin_audit.audit().stale, so it needs
# an explicit declaration here; its digest is recomputed with the same
# pin_audit.projection() arithmetic the census uses.
SCALAR_TABLES = frozenset({
    ("tests/test_native_archive_rebuild.py", "KPKG_SHA256"),
})

# What a change means for the modules that reference a table.  Keyed by pin
# kind, so explain() never invents a consequence the owning test does not have.
CONSEQUENCE: dict[str, str] = {
    "file_sha256":
        "any byte change to the file fails the assertion until the digest "
        "moves, comment-only and whitespace edits included; the pin cannot "
        "distinguish a visual change from a nonvisual one",
    "visual_projection":
        "the assertion fails as 'visual/geometry input changed' only when the "
        "visible projection moves; an Accessible.*-only edit is dropped before "
        "hashing and leaves the digest unchanged",
    "rendered_visual":
        "the assertion fails when bytes at or below the first `visible: "
        "opened` line move; state wiring above that boundary does not move it",
    "git_blob_sha1":
        "the pin compares the commit's blob (HEAD:<path>), not the working "
        "tree, so an uncommitted edit neither moves nor satisfies it",
    "protected_asset":
        "the file is owner-approved artwork or theme: moving this pin is an "
        "owner decision recorded in the PR, never a mechanical repair",
    "manifest_asset":
        "the entry is an approved-art manifest digest; a substitute or "
        "resized asset moves it",
}

HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX40 = re.compile(r"^[0-9a-f]{40}$")

# Said on every refresh and every explain, because the risk of a pin tool is
# that it looks like an approval.  It is not one.
DOES_NOT = (
    "This tool does not decide whether a change was approved. It proves only "
    "that the recorded digest equals the bytes on disk. It also cannot tell a "
    "file that changed from a pin that was mistyped; it only makes them agree. "
    "A reviewer still needs the diff of the pinned file itself, a rendering or "
    "projection diff for a visual change, the owner's recorded decision for "
    "approved art, and this refresh in its own commit, separate from the "
    "change (docs/PIN_WORKFLOW.md).")


class RefreshError(RuntimeError):
    """A refresh was refused.  Nothing is written when this is raised."""


@dataclass(frozen=True)
class Edit:
    """One digest swap plus the attribution line that explains it."""

    pin: pin_audit.Pin
    added_bytes: int
    segment_before: str
    segment_after: str
    offset: int


@dataclass
class FileEdit:
    path: Path
    relative: str
    table: str
    before: str
    after: str
    edits: list[Edit] = field(default_factory=list)

    @property
    def diff(self) -> str:
        return "".join(difflib.unified_diff(
            self.before.splitlines(keepends=True),
            self.after.splitlines(keepends=True),
            fromfile="a/" + self.relative, tofile="b/" + self.relative,
            n=3))


@dataclass
class RefreshResult:
    files: list[FileEdit]
    applied: list[pin_audit.Pin]
    refused: list[pin_audit.Pin]
    stale_before: int
    dry_run: bool = False

    @property
    def exit_code(self) -> int:
        if self.refused:
            return EXIT_REFUSED
        return EXIT_OK


# ---------------------------------------------------------------------------
# Reused audit
# ---------------------------------------------------------------------------

def collect(root: Path = ROOT,
            audit_fn: Callable[[Path], pin_audit.AuditReport] | None = None
            ) -> pin_audit.AuditReport:
    """Return the audit ``tools/qa/pin_audit.py`` already performs.

    This is the only place pins are identified as stale.  The CI job in
    ``.github/workflows/pins.yml`` runs ``pin_audit.py check``; this function
    runs the same ``audit()``, so a refresh can never satisfy a different
    definition of "stale" than the gate that rejected the merge.
    """

    run = audit_fn or pin_audit.audit
    return run(Path(root))


def _stale(report: pin_audit.AuditReport) -> list[pin_audit.Pin]:
    return sorted(report.stale, key=lambda p: (p.module, p.table, p.entry))


def render_check(report: pin_audit.AuditReport) -> str:
    lines = [
        "Canopy pin refresh - check",
        "digests computed by tools/qa/pin_audit.py:audit() (the gate CI runs)"
        "; nothing is written",
        "root %s @ %s (%s)" % (report.root.as_posix(), report.branch,
                               report.head),
        "",
    ]
    if report.errors:
        lines.append("FAIL CLOSED - the audit could not evaluate every pin:")
        lines.extend("  ERROR " + error for error in report.errors)
        lines.append("")
    stale = _stale(report)
    for pin in stale:
        lines.append("STALE  %s" % pin.file)
        lines.append("  kind     %s" % pin.kind)
        lines.append("  table    %s (%s)" % (pin.table, pin.module))
        lines.append("  recorded %s" % pin.recorded)
        lines.append("  computed %s" % pin.computed)
        if pin.note:
            lines.append("  note     %s" % pin.note)
        lines.append("")
    for pin in report.missing:
        lines.append("SOURCE_MISSING  %s" % pin.file)
        lines.append("  kind     %s" % pin.kind)
        lines.append("  table    %s (%s)" % (pin.table, pin.module))
        lines.append("  recorded %s" % pin.recorded)
        lines.append("")
    lines.append("%d pin(s): %d match, %d stale, %d source-missing"
                 % (len(report.pins), len(report.matched), len(stale),
                    len(report.missing)))
    if stale:
        lines.append("")
        lines.append("Refusing to guess.  To move a digest, run:")
        lines.append('  python %s refresh --reason "<sentence>"' % TOOL)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Text surgery on a pin table
# ---------------------------------------------------------------------------

def _target_name(node: ast.stmt) -> str | None:
    target = None
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target = node.targets[0]
    elif isinstance(node, ast.AnnAssign):
        target = node.target
    return target.id if isinstance(target, ast.Name) else None


def _table_span(text: str, table: str, module: str) -> tuple[int, int]:
    """Character offsets of a top-level literal table assignment.

    Raises RefreshError unless the module has exactly one such assignment and
    its value is a dict literal -- the shape a byte-addressed rewrite needs.
    """

    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        raise RefreshError("cannot parse %s: %s" % (module, error)) from error
    nodes = [node for node in tree.body if _target_name(node) == table]
    if len(nodes) != 1:
        raise RefreshError(
            "%s: expected exactly one top-level %s assignment, found %d"
            % (module, table, len(nodes)))
    node = nodes[0]
    if not isinstance(node.value, ast.Dict):
        raise RefreshError(
            "%s: %s is not a dict literal; refusing to edit it" % (module,
                                                                   table))
    lines = text.splitlines(keepends=True)
    start = sum(len(line) for line in lines[:node.lineno - 1])
    end = sum(len(line) for line in lines[:node.end_lineno])
    return start, end


def _entry_pattern(key: str) -> re.Pattern[str]:
    # The real tables carry refresh notes between a key and its digest, e.g.
    # ``"prototype/classic/main.cpp":`` then several ``# ...`` lines then the
    # value.  Those notes belong to the entry, so the matcher must step over
    # them rather than assume the value is on the next line.
    return re.compile(
        r"(?P<q>[\"'])%s(?P=q)\s*:\s*"
        r"(?:\#[^\n]*\n\s*)*"
        r"(?P<vq>[\"'])(?P<digest>[0-9a-f]{64}|[0-9a-f]{40})(?![0-9a-f])"
        r"(?P=vq)" % re.escape(key))


def _comment_block(indent: str, reason: str, width: int = 78,
                   newline: str = "\n") -> str:
    prefix = indent + "# Pin refreshed by " + TOOL + ": "
    continuation = indent + "# "
    lines: list[str] = []
    current = prefix
    for word in reason.split():
        candidate = current + ("" if current.endswith(" ") else " ") + word
        if len(candidate) > width and current.strip() not in ("#", ""):
            lines.append(current.rstrip())
            current = continuation + word
        else:
            current = candidate
    lines.append(current.rstrip())
    return "".join(line + newline for line in lines)


def _plan_entry(text: str, table: str, pin: pin_audit.Pin, reason: str,
                span: tuple[int, int]) -> Edit:
    """Return the single edit that moves exactly this pin's digest."""

    if pin.computed is None or not (HEX64.match(pin.computed)
                                    or HEX40.match(pin.computed)):
        raise RefreshError(
            "%s: refusing to write a non-digest value %r"
            % (pin.file, pin.computed))
    if pin.computed == pin.recorded:
        raise RefreshError("%s is not stale; refusing to touch it" % pin.file)

    matches = list(_entry_pattern(pin.entry).finditer(text, *span))
    if len(matches) != 1:
        raise RefreshError(
            "%s: expected exactly one %s[%r] entry inside the table, found %d"
            % (pin.module, table, pin.entry, len(matches)))
    match = matches[0]
    if match.group("digest") != pin.recorded:
        raise RefreshError(
            "%s: table records %s for %r but the audit recorded %s; "
            "re-run check instead of refreshing a table that moved"
            % (pin.module, match.group("digest"), pin.entry, pin.recorded))

    swapped = (match.group(0)[:match.start("digest") - match.start()]
               + pin.computed
               + match.group(0)[match.end("digest") - match.start():])

    line_start = text.rfind("\n", 0, match.start()) + 1
    indent = text[line_start:match.start()]
    newline = "\r\n" if "\r\n" in text else "\n"
    if indent.strip() == "":
        # The entry owns its line, so an attribution line can sit above it.
        # Use the file's own line ending: a pin refresh must not mix CRLF and
        # LF in a file that git will then show as wholly rewritten.
        segment_before = text[line_start:match.end()]
        segment_after = (_comment_block(indent, reason, newline=newline)
                         + indent + swapped)
    else:
        # A shared line (``{"a": ..., "b": ...}``) has nowhere clean to put a
        # comment; the digest still moves, and the reason is in the commit.
        line_start = match.start()
        segment_before = match.group(0)
        segment_after = swapped

    return Edit(
        pin=pin,
        added_bytes=len(segment_after) - len(segment_before),
        segment_before=segment_before,
        segment_after=segment_after,
        offset=line_start,
    )


def _table_values(text: str, table: str, module: str) -> dict[str, str]:
    """Parse the literal table back out of rewritten text."""

    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        raise RefreshError("rewritten %s does not parse: %s"
                           % (module, error)) from error
    for node in tree.body:
        if _target_name(node) == table:
            try:
                value = ast.literal_eval(node.value)
            except ValueError as error:
                raise RefreshError(
                    "rewritten %s: %s is not a literal" % (module, table)
                ) from error
            if not isinstance(value, dict):
                raise RefreshError(
                    "rewritten %s: %s is not a dict" % (module, table))
            return {str(key): str(digest) for key, digest in value.items()}
    raise RefreshError("rewritten %s: %s disappeared" % (module, table))


def _scalar_value(text: str, table: str, module: str) -> str:
    """Read a top-level scalar digest assignment without executing the module."""
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        raise RefreshError("cannot parse %s: %s" % (module, error)) from error
    nodes = [node for node in tree.body if _target_name(node) == table]
    if len(nodes) != 1:
        raise RefreshError(
            "%s: expected exactly one top-level %s assignment, found %d"
            % (module, table, len(nodes)))
    try:
        value = ast.literal_eval(getattr(nodes[0], "value"))
    except (ValueError, TypeError) as error:
        raise RefreshError("%s: %s is not a literal" % (module, table)) from error
    if not isinstance(value, str) or not (HEX64.match(value) or HEX40.match(value)):
        raise RefreshError("%s: %s is not a digest literal" % (module, table))
    return value


def _scalar_span(text: str, table: str, module: str) -> tuple[int, int]:
    """Character offsets of the scalar assignment, for a byte-addressed edit."""
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        raise RefreshError("cannot parse %s: %s" % (module, error)) from error
    nodes = [node for node in tree.body if _target_name(node) == table]
    if len(nodes) != 1:
        raise RefreshError(
            "%s: expected exactly one top-level %s assignment, found %d"
            % (module, table, len(nodes)))
    lines = text.splitlines(keepends=True)
    return (sum(len(line) for line in lines[:nodes[0].lineno - 1]),
            sum(len(line) for line in lines[:nodes[0].end_lineno]))


def _plan_scalar(text: str, table: str, pin: pin_audit.Pin, reason: str,
                 span: tuple[int, int]) -> Edit:
    """Plan the single digest swap for a scalar pin, with an attribution line."""
    if pin.computed is None or not (HEX64.match(pin.computed)
                                    or HEX40.match(pin.computed)):
        raise RefreshError(
            "%s: refusing to write a non-digest value %r" % (pin.file, pin.computed))
    recorded = _scalar_value(text, table, pin.module)
    if recorded != pin.recorded:
        raise RefreshError(
            "%s: table records %s for %s but the audit recorded %s; re-run check"
            % (pin.module, recorded, table, pin.recorded))
    pattern = re.compile(r"(?P<q>[\"'])(?P<digest>%s)(?![0-9a-f])(?P=q)"
                         % pin.recorded)
    matches = list(pattern.finditer(text, *span))
    if len(matches) != 1:
        raise RefreshError(
            "%s: expected exactly one %s digest inside the table, found %d"
            % (pin.module, table, len(matches)))
    match = matches[0]
    swapped = (match.group(0)[:match.start("digest") - match.start()]
               + pin.computed
               + match.group(0)[match.end("digest") - match.start():])
    line_start = text.rfind("\n", 0, match.start()) + 1
    indent = text[line_start:match.start()]
    newline = "\r\n" if "\r\n" in text else "\n"
    if indent.strip() == "":
        segment_before = text[line_start:match.end()]
        segment_after = (_comment_block(indent, reason, newline=newline)
                         + indent + swapped)
    else:
        line_start = match.start()
        segment_before = match.group(0)
        segment_after = swapped
    return Edit(
        pin=pin,
        added_bytes=len(segment_after) - len(segment_before),
        segment_before=segment_before,
        segment_after=segment_after,
        offset=line_start,
    )


def _gap_pins(root: Path, audit: pin_audit.AuditReport) -> tuple[list[pin_audit.Pin],
                                                                 list[pin_audit.Pin]]:
    """Recompute gap pins whose sources are committed and whose table is owned.

    Returns (stale, all).  The arithmetic is the census's own projection, so a
    gap cannot be refreshed to a value the census would immediately reject.
    """
    stale: list[pin_audit.Pin] = []
    all_pins: list[pin_audit.Pin] = []
    for gap in audit.gaps:
        key = (gap.module, gap.table)
        if key not in SCALAR_TABLES or key not in REWRITABLE:
            continue
        try:
            computed = pin_audit.projection(gap.how, root)
        except pin_audit.PinAuditError as error:
            raise RefreshError("cannot recompute %s: %s" % (gap.name, error)) from error
        if computed is None:
            continue
        module_path = root / gap.module
        if not module_path.is_file():
            raise RefreshError("pin module missing: " + gap.module)
        recorded = _scalar_value(_read_text(module_path), gap.table, gap.module)
        status = pin_audit.MATCH if computed == recorded else pin_audit.STALE
        pin = pin_audit.Pin(
            kind="file_sha256", table=gap.table, module=gap.module,
            file=gap.target, entry=gap.entry, recorded=recorded,
            computed=computed, status=status,
            function="pin_audit.projection(%s)" % gap.how,
            note="gap pin recomputed from committed bytes")
        all_pins.append(pin)
        if status == pin_audit.STALE:
            stale.append(pin)
    return stale, all_pins


def _read_text(path: Path) -> str:
    try:
        # Keep the file's own line endings; a pin refresh must not turn a
        # byte-addressed table into a whole-file line-ending diff.
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise RefreshError("cannot read %s as UTF-8: %s"
                           % (path.as_posix(), error)) from error


def _write_atomic(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".pinrefresh.tmp")
    try:
        temporary.write_bytes(text.encode("utf-8"))
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _pin_file_size(root: Path, pin: pin_audit.Pin) -> int:
    target = root / pin.file
    if not target.is_file():
        raise RefreshError(
            "refusing to guess: %s is pinned by %s[%r] but does not exist"
            % (pin.file, pin.table, pin.entry))
    return target.stat().st_size


# ---------------------------------------------------------------------------
# refresh
# ---------------------------------------------------------------------------

def refresh(root: Path = ROOT, reason: str = "",
            report: pin_audit.AuditReport | None = None,
            dry_run: bool = False) -> RefreshResult:
    """Rewrite exactly the stale, rewritable pins; refuse everything else."""

    reason = " ".join(reason.split())
    if not reason:
        raise RefreshError(
            'a refresh needs --reason "<sentence>": the pin is a record of an '
            "approved state, and the sentence is the evidence a reviewer reads")
    if reason.startswith("-"):
        raise RefreshError("--reason must be a sentence, not an option: %r"
                           % reason)

    audit = report if report is not None else collect(root)
    if audit.errors:
        raise RefreshError(
            "the audit could not evaluate every pin, so a refresh would be a "
            "guess: " + "; ".join(audit.errors))
    if audit.missing:
        raise RefreshError(
            "refusing to guess: a pin names a file that does not exist: "
            + ", ".join(pin.file for pin in audit.missing))

    gap_stale, gap_all = _gap_pins(Path(root), audit)
    stale = sorted(_stale(audit) + gap_stale,
                   key=lambda p: (p.module, p.table, p.entry))
    applied: list[pin_audit.Pin] = []
    refused: list[pin_audit.Pin] = []
    groups: dict[tuple[str, str], list[pin_audit.Pin]] = {}
    for pin in stale:
        if (pin.module, pin.table) in REWRITABLE:
            groups.setdefault((pin.module, pin.table), []).append(pin)
        else:
            refused.append(pin)

    # A refresh commit must not contain the change it describes.  If the
    # pinned source itself is dirty, the digest came from uncommitted bytes and
    # writing it would make the check prove only that the file equals itself.
    if groups:
        _, _, dirty = pin_audit._worktree_state(Path(root).resolve())
        dirty_sources = sorted({pin.file for pin in stale
                                if pin.file in dirty})
        if dirty_sources:
            raise RefreshError(
                "refusing to refresh a pin over an uncommitted change: %s. "
                "Commit the change first, then refresh the pin in its own "
                "commit -- a pin written by the change it pins proves nothing"
                % ", ".join(dirty_sources))

    # Two tables can live in one module (the dock-intent module pins the same
    # bytes twice: whole-file sha256 and committed blob id).  Plan each table
    # against the text the previous one left behind and hand back one edit per
    # *file*, so the second write cannot clobber the first.
    files: list[FileEdit] = []
    by_path: dict[str, FileEdit] = {}
    for (module, table), pins in sorted(groups.items()):
        path = Path(root) / module
        previous = by_path.get(module)
        text = previous.after if previous is not None else _read_text(path)
        scalar = (module, table) in SCALAR_TABLES
        span = (_scalar_span(text, table, module) if scalar
                else _table_span(text, table, module))
        edits: list[Edit] = []
        for pin in sorted(pins, key=lambda p: p.entry):
            edit = (_plan_scalar(text, table, pin, reason, span) if scalar
                    else _plan_entry(text, table, pin, reason, span))
            size = _pin_file_size(Path(root), pin)
            if edit.added_bytes > size:
                raise RefreshError(
                    "refusing to write: the edit for %s adds %d bytes, more "
                    "than the %d-byte file it describes. A pin refresh is a "
                    "digest swap plus one attribution line, not a rewrite."
                    % (pin.file, edit.added_bytes, size))
            edits.append(edit)

        after = text
        for edit in sorted(edits, key=lambda e: e.offset, reverse=True):
            begin = edit.offset
            end = begin + len(edit.segment_before)
            if after[begin:end] != edit.segment_before:
                raise RefreshError(
                    "%s: overlapping edits for %s; refusing to write"
                    % (module, edit.pin.entry))
            after = after[:begin] + edit.segment_after + after[end:]

        # Prove the edit did what it claims before anything is written.
        if scalar:
            values: dict[str, str] = {"": _scalar_value(after, table, module)}
        else:
            values = _table_values(after, table, module)
        for edit in edits:
            expected = values.get(edit.pin.entry)
            if expected != edit.pin.computed:
                raise RefreshError(
                    "%s: after rewriting, %s[%r] is %r, expected %r"
                    % (module, table, edit.pin.entry, expected,
                       edit.pin.computed))
        unchanged = {pin.entry: pin.recorded for pin in audit.pins
                     if pin.module == module and pin.table == table
                     and pin.status == pin_audit.MATCH}
        unchanged.update({pin.entry: pin.recorded for pin in gap_all
                          if pin.module == module and pin.table == table
                          and pin.status == pin_audit.MATCH})
        for entry, digest in unchanged.items():
            if values.get(entry) != digest:
                raise RefreshError(
                    "%s: refresh would have touched the matching pin %r"
                    % (module, entry))
        ast.parse(after)  # final syntax gate

        if previous is None:
            file_edit = FileEdit(path=path, relative=module, table=table,
                                 before=text, after=after)
            by_path[module] = file_edit
            files.append(file_edit)
        else:
            file_edit = previous
            file_edit.after = after
        file_edit.edits.extend(edits)

    if not dry_run:
        for file_edit in files:
            _write_atomic(file_edit.path, file_edit.after)
        # Re-read from disk: a successful write is not a successful refresh.
        for file_edit in files:
            written_text = _read_text(file_edit.path)
            for edit in file_edit.edits:
                if (edit.pin.module, edit.pin.table) in SCALAR_TABLES:
                    written = {"": _scalar_value(written_text, edit.pin.table,
                                                 file_edit.relative)}
                else:
                    written = _table_values(written_text, edit.pin.table,
                                            file_edit.relative)
                if written.get(edit.pin.entry) != edit.pin.computed:
                    raise RefreshError(
                        "%s: on-disk %r is %r after the write, expected %r"
                        % (file_edit.relative, edit.pin.entry,
                           written.get(edit.pin.entry), edit.pin.computed))
        applied = [edit.pin for file_edit in files for edit in file_edit.edits]

    return RefreshResult(files=files, applied=applied, refused=refused,
                         stale_before=len(stale), dry_run=dry_run)


def render_refresh(result: RefreshResult, reason: str) -> str:
    lines = [
        "Canopy pin refresh - refresh",
        "digests computed by tools/qa/pin_audit.py:audit(); only stale "
        "entries are touched",
        "reason: " + " ".join(reason.split()),
        "",
    ]
    if not result.stale_before:
        lines.append("0 pins stale; nothing to refresh (idempotent no-op).")
        return "\n".join(lines)
    for file_edit in result.files:
        lines.append("%s %s (%d pin(s))"
                     % ("would rewrite" if result.dry_run else "rewriting",
                        file_edit.relative, len(file_edit.edits)))
        for edit in file_edit.edits:
            lines.append("  %s  %s[%r]" % (edit.pin.file, edit.pin.table,
                                           edit.pin.entry))
            lines.append("    %s -> %s" % (edit.pin.recorded, edit.pin.computed))
        lines.append("")
        lines.append(file_edit.diff.rstrip("\n"))
        lines.append("")
    if result.refused:
        lines.append("REFUSED - no rewrite is defined for these pins; move them "
                     "by hand under docs/PIN_WORKFLOW.md:")
        for pin in result.refused:
            lines.append("  %s  kind=%s  table=%s (%s)"
                         % (pin.file, pin.kind, pin.table, pin.module))
            lines.append("    " + pin_audit._refresh_line(pin))
        lines.append("")
    touched = [edit.pin for file_edit in result.files
               for edit in file_edit.edits]
    lines.append("%d pin(s) %s in %d file(s); %d refused."
                 % (len(touched) if result.dry_run else len(result.applied),
                    "planned (nothing written)" if result.dry_run
                    else "refreshed",
                    len(result.files), len(result.refused)))
    if result.applied or (result.dry_run and touched):
        lines.append("")
        lines.append("Suggested commit message (pin refresh only, no source "
                     "change):")
        lines.append("")
        lines.append("  test(pins): refresh %d stale pin%s"
                     % (len(touched),
                        "" if len(touched) == 1 else "s"))
        lines.append("")
        for paragraph in _wrap(" ".join(reason.split()), 74):
            lines.append("  " + paragraph)
        lines.append("")
        for pin in touched:
            lines.append("  %-58s %s  %s -> %s"
                         % (pin.file, pin.table, pin.recorded[:8],
                            (pin.computed or "")[:8]))
    lines.append("")
    lines.append("Note - the pin is not an approval:")
    lines.extend("  " + paragraph for paragraph in _wrap(DOES_NOT, 74))
    return "\n".join(lines)


def _wrap(text: str, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = (current + " " + word).strip()
        if len(candidate) > width and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------

def _normalise(root: Path, target: str) -> str:
    candidate = Path(target)
    if candidate.is_absolute():
        try:
            return candidate.resolve().relative_to(
                Path(root).resolve()).as_posix()
        except ValueError:
            return candidate.as_posix()
    text = target.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def covers(pin: pin_audit.Pin, target: str) -> bool:
    if pin.file == target or pin.entry == target:
        return True
    # A projection table keys on the bare QML file name.
    return "/" in pin.file and pin.file.rsplit("/", 1)[-1] == target


def _readers(root: Path, table: str) -> list[str]:
    pattern = re.compile(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])"
                         % re.escape(table))
    found: list[str] = []
    for base in ("tests", "tools"):
        directory = Path(root) / base
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.py")):
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if pattern.search(text):
                found.append(path.relative_to(root).as_posix())
    return found


def _reader_meaning(pin: pin_audit.Pin, reader: str,
                    consequence: str) -> str:
    if reader == pin.module:
        return "this is where the assertion fails: " + consequence
    if reader == "tools/qa/pin_audit.py":
        return ("recomputes the same table with the same function and reports "
                "STALE; it never writes a digest")
    if reader == TOOL:
        return ("rewrites exactly the stale entry, and only for the tables it "
                "owns; it needs --reason")
    return "reads the same table; " + consequence


def explain(root: Path, target: str,
            report: pin_audit.AuditReport | None = None) -> str:
    normalised = _normalise(root, target)
    audit = report if report is not None else collect(root)
    if audit.errors:
        raise RefreshError("the audit could not evaluate every pin: "
                           + "; ".join(audit.errors))
    pins = [pin for pin in audit.pins if covers(pin, normalised)]
    lines = ["Canopy pin refresh - explain", "file: " + normalised, ""]
    if not pins:
        lines.append("No pin covers this file.")
        lines.append("")
        lines.append(
            "A file with no pin can change without any test noticing, and "
            "refreshing cannot invent a pin: adding one is a review decision "
            "about what the file is allowed to look like.")
        return "\n".join(lines)

    lines.append("%d pin(s) cover it." % len(pins))
    for index, pin in enumerate(pins, start=1):
        lines.append("")
        lines.append("%d. kind=%s  table=%s  module=%s"
                     % (index, pin.kind, pin.table, pin.module))
        lines.append("   recorded %s" % pin.recorded)
        if pin.computed is None:
            lines.append("   computed <source file missing>")
        else:
            lines.append("   computed %s  (%s)" % (pin.computed, pin.status))
        lines.append("   computes %s" % pin.function)
        consequence = str(CONSEQUENCE.get(pin.kind)
                          or ("see " + pin.module))
        lines.append("   a change here means: %s" % consequence)
        readers = _readers(Path(root), pin.table)
        if pin.module not in readers:
            readers.insert(0, pin.module)
        lines.append("   readers:")
        for reader in readers:
            lines.append("     %s" % reader)
            lines.append("       " + _reader_meaning(pin, reader,
                                                     consequence))
        if pin.kind == "protected_asset":
            lines.append("   refresh: refused by this tool; owner-gated, see "
                         "docs/PIN_WORKFLOW.md")
        elif (pin.module, pin.table) in REWRITABLE:
            lines.append("   refresh: this tool may move it after review")
        else:
            lines.append("   refresh: no rewrite defined; move it by hand")

    lines.append("")
    lines.append("Note - the pin is not an approval:")
    lines.extend("  " + paragraph for paragraph in _wrap(DOES_NOT, 74))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Make a stale pin an explicit, reviewable step.")
    parser.add_argument("mode", choices=("check", "refresh", "explain"))
    parser.add_argument("target", nargs="?", help="file to explain")
    parser.add_argument("--reason", default=None,
                        help='required for refresh: one sentence saying what '
                             'moved and why it is acceptable')
    parser.add_argument("--root", default=str(ROOT),
                        help="tree to audit (default: this repository)")
    parser.add_argument("--dry-run", action="store_true",
                        help="refresh: plan and diff, write nothing")
    arguments = parser.parse_args(argv)
    root = Path(arguments.root)

    try:
        if arguments.mode == "check":
            report = collect(root)
            print(render_check(report))
            return report.exit_code("check")

        if arguments.mode == "explain":
            if not arguments.target:
                parser.error("explain needs a file argument")
            report = collect(root)
            normalised = _normalise(root, arguments.target)
            covered = [pin for pin in report.pins
                       if covers(pin, normalised)]
            if not covered and not (root / normalised).is_file():
                print("%s: REFUSED: %s does not exist under %s"
                      % (TOOL, normalised, root), file=sys.stderr)
                return EXIT_ERROR
            print(explain(root, arguments.target, report=report))
            return EXIT_OK if covered else EXIT_STALE

        if arguments.reason is None:
            parser.error('refresh needs --reason "<sentence>"')
        result = refresh(root, arguments.reason, dry_run=arguments.dry_run)
        print(render_refresh(result, arguments.reason))
        return result.exit_code
    except RefreshError as error:
        print("%s: REFUSED: %s" % (TOOL, error), file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
