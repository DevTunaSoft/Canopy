#!/usr/bin/env python3
"""Resolve a pin-table merge conflict by recomputing from the merged bytes.

A PR that touches a pinned QML file conflicts in exactly one place with the
next PR that touched the same entry: the digest line in the pin table.  Neither
side's recorded digest describes the merged file, so the only correct value is
computed from the bytes the merge would commit.  This tool does that, keeps
both sides' provenance comments, and refuses when the pinned file is itself
conflicted.

What it reuses
    It does not implement a second hashing scheme.  The table's own projection
    (``visual_projection`` / ``rendered_visual_half``) is imported from the pin
    module and hashed exactly as ``tools/qa/pin_audit.py`` hashes it.  The
    module cannot be imported while it carries conflict markers, so the tool
    first replaces each conflict with its "ours" side -- which is valid Python
    and leaves the functions outside the table untouched -- and imports that.
    The audit and this tool therefore cannot disagree about the projection.

What it resolves, and what it leaves
    Every module in the conflict set is attempted on its own.  A module this
    tool owns is rewritten and written; a module it does not own -- a test file
    that is not a pin table, or a pin table whose conflict cannot be proved --
    is left exactly as git left it, still carrying its markers, and named on a
    machine-readable line.  One module it cannot handle therefore no longer
    costs the caller the modules it can, which is the difference between
    "these two files need a human" and "the tool broke".

What it refuses, per module
    - a pinned file that still carries conflict markers: a digest over markers
      is meaningless, so that module stays unresolved;
    - a conflict outside a pin table this tool may rewrite (git-blob and
      protected-asset pins are owner-gated, see docs/PIN_WORKFLOW.md);
    - a conflict block that carries anything other than comments, one key line
      and one digest line per side;
    - a block that records a value where its key already records one, or two
      conflicting blocks for the same entry, or a table that would not parse
      after the rewrite.

    A module that fails any of these is not written; the other modules in the
    same set still are.  When no module in the set can be resolved the tool
    refuses as a whole: nothing is written anywhere.

A block whose sides are only provenance comments records no value, so there is
nothing to recompute: those comments are merged in place, above the key they
describe, and no digest is invented for the entry above them.  That distinction
is what keeps the rewrite parseable -- a digest written after the entry above
would be a bare string literal in the dict, not a value.

Every rewrite is proved before it is written: no marker survives, the file
parses, each written entry reads back as the digest that was written, and every
comment line the merge preserved is still present.  A module that fails any
proof is never written.  If a write fails part-way, every file this run already
wrote is restored from the text read before the merge, byte for byte.

It never decides whether the change was approved.  It proves only that the
recorded digest equals the merged bytes; a reviewer still needs the diff of the
pinned file and the merge's own review (docs/PIN_WORKFLOW.md).  It also never
stages, commits or aborts the merge: resolved files are left clean on disk for
the caller to stage, and unresolved ones keep their markers for a human.

Usage
    python tools/qa/pin_merge_resolve.py [--root PATH] [--reason "..."]
                                         [--dry-run] [PATH ...]

    A PATH need not be a pin module.  Whatever this tool does not own is
    reported rather than rejected, so the caller may hand it the whole
    conflict set.

Exit codes
    0  every conflicted module in the set was resolved (or there was nothing
       to resolve)
    1  refused as a whole: no module in the set could be resolved, so nothing
       was written.  stderr names every path still carrying markers and why
    2  fail closed: a module could not be read, or a write failed and was
       rolled back
    3  partial: the modules this tool owns were resolved and written, and the
       rest are still conflicted.  stdout ends with
       ``PIN-RESOLVE REMAINING: <path> ...`` naming them, so a caller can
       distinguish "a human must finish these files" from "the tool broke"
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

# ``python tools/qa/pin_merge_resolve.py`` puts tools/qa, not the repo root, on
# sys.path.  Add the root so ``tools.qa.pin_audit`` imports the same way it does
# under -m and from the CI job.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.qa import pin_audit

ROOT = Path(__file__).resolve().parents[2]

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_ERROR = 2
# Some modules were written and the rest are still conflicted.  Distinct from
# EXIT_REFUSED so a caller can tell a job for a human from a broken tool.
EXIT_PARTIAL = 3

# One stable line each, so a caller never has to parse prose.
RESULT_TAG = "PIN-RESOLVE RESULT:"
REMAINING_TAG = "PIN-RESOLVE REMAINING:"

TOOL = "tools/qa/pin_merge_resolve.py"

# What the tool says it did when a block carried provenance and no value.  It
# must not claim a digest was recomputed for a block that never recorded one.
COMMENT_ONLY_LEAD = "Pin conflict comments merged by "
PROMOTION_LEAD = "Pin resolved from a merge conflict by "

# The tables a merge conflict can be resolved in.  Named as module *and* table,
# because a pin kind can now cover more than one table and whether a conflict
# can be proved is a per-table question: the dock-intent module's whole-file
# pin is ``pin_refresh.py``'s job, not this tool's.  Still built from
# ``pin_audit.KINDS`` rather than copied, so a table that stops existing cannot
# linger here as a stale permission.
RESOLVABLE: frozenset[tuple[str, str]] = frozenset({
    ("tests/test_classic_status_a11y.py", "BASE_VISUAL_PROJECTION_SHA256"),
    ("tests/test_nd041_native_settings_controls_wiring.py",
     "RENDERED_VISUAL_SHA256"),
    ("tests/test_native_display_response.py", "MERGED_SHA256"),
})
REWRITABLE_KINDS: dict[str, pin_audit.PinKind] = {
    kind.key: kind for kind in pin_audit.KINDS
    if (kind.module, kind.table) in RESOLVABLE
}
MODULE_TABLES: dict[str, dict[str, pin_audit.PinKind]] = {}
for _kind in REWRITABLE_KINDS.values():
    MODULE_TABLES.setdefault(_kind.module, {})[_kind.table] = _kind

# The function each kind hashes, exactly the one pin_audit calls.
PROJECTIONS = {
    "visual_projection": "visual_projection",
    "rendered_visual": "rendered_visual_half",
}

OPEN = re.compile(r"^<<<<<<<(?: .*)?$")
BASE = re.compile(r"^\|\|\|\|\|\|\|(?: .*)?$")
SEP = re.compile(r"^={7}$")
CLOSE = re.compile(r"^>>>>>>>(?: .*)?$")

KEY_LINE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<q>[\"'])(?P<key>[^\"'\r\n]+)(?P=q)\s*:")
DIGEST_LINE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<q>[\"'])(?P<digest>[0-9a-f]{64})(?P=q)\s*,?\s*$")
DIGEST_TOKEN = re.compile(r"^(?P<q>[\"'])(?P<digest>[0-9a-f]{64})(?P=q),?$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")

DOES_NOT = (
    "This tool does not decide whether the change was approved. It proves only "
    "that the new digest equals the merged bytes; a reviewer still needs the "
    "diff of the pinned file and the merge's own review (docs/PIN_WORKFLOW.md)."
)


class ResolveError(RuntimeError):
    """The conflict was refused.  Nothing is written when this is raised."""


class WriteError(RuntimeError):
    """A planned rewrite did not land as planned; every write was rolled back."""


@dataclass
class Conflict:
    """One git conflict block, as lines without their terminators."""

    start: int
    end: int
    ours: list[str]
    base: list[str]
    theirs: list[str]
    ours_label: str
    theirs_label: str
    san_start: int = -1
    san_end: int = -1

    @property
    def ours_digest(self) -> str | None:
        return _digests(self.ours)[0] if _digests(self.ours) else None

    @property
    def theirs_digest(self) -> str | None:
        return _digests(self.theirs)[0] if _digests(self.theirs) else None


@dataclass
class Entry:
    """One conflicted pin entry and the value the merged bytes produce."""

    module: str
    table: str
    entry: str
    file: str
    ours: str | None
    theirs: str | None
    digest: str
    comments: list[str]


@dataclass
class ModuleEdit:
    module: str
    before: str
    after: str
    entries: list[Entry] = field(default_factory=list)
    comments_merged: int = 0
    preserved: list[str] = field(default_factory=list)


@dataclass
class Unresolved:
    """One module in the conflict set this tool left for a human, and why."""

    module: str
    reason: str


@dataclass
class Result:
    modules: list[ModuleEdit]
    applied: list[Entry]
    dry_run: bool = False
    unresolved: list[Unresolved] = field(default_factory=list)
    already_clean: list[str] = field(default_factory=list)

    @property
    def remaining(self) -> list[str]:
        return [item.module for item in self.unresolved]

    @property
    def exit_code(self) -> int:
        if self.unresolved:
            # Something was resolved and written, something was not: the
            # caller needs a human for the named paths only.
            return EXIT_PARTIAL if self.modules else EXIT_REFUSED
        return EXIT_OK


# ---------------------------------------------------------------------------
# Conflict parsing
# ---------------------------------------------------------------------------

def _strip_eol(line: str) -> str:
    return line.rstrip("\r\n")


def detect_markers(text: str) -> list[int]:
    """0-based line numbers of git conflict markers, ``|||||||`` included.

    A bare ``=======`` only counts while a ``<<<<<<<`` is open, so a line of
    equals inside a docstring is not mistaken for a conflict.
    """

    found: list[int] = []
    opened = False
    for index, line in enumerate(text.splitlines()):
        stripped = _strip_eol(line)
        if stripped.startswith("<<<<<<< ") or stripped == "<<<<<<<":
            found.append(index)
            opened = True
        elif stripped.startswith(">>>>>>> ") or stripped == ">>>>>>>":
            found.append(index)
            opened = False
        elif stripped.startswith("||||||| ") or stripped == "|||||||":
            found.append(index)
        elif stripped == "=======" and opened:
            found.append(index)
    return found


def parse_conflicts(text: str) -> list[Conflict]:
    lines = text.splitlines(keepends=True)
    conflicts: list[Conflict] = []
    index = 0
    while index < len(lines):
        line = _strip_eol(lines[index])
        if not OPEN.match(line):
            index += 1
            continue
        start = index
        ours_label = line[len("<<<<<<<"):].strip()
        ours: list[str] = []
        base: list[str] = []
        theirs: list[str] = []
        section = "ours"
        index += 1
        while index < len(lines) and not CLOSE.match(_strip_eol(lines[index])):
            current = _strip_eol(lines[index])
            if OPEN.match(current):
                raise ResolveError(
                    "nested conflict marker at line %d; refusing to guess"
                    % (index + 1))
            if BASE.match(current) and section == "ours":
                section = "base"
                index += 1
                continue
            if SEP.match(current) and section in ("ours", "base"):
                section = "theirs"
                index += 1
                continue
            if section == "ours":
                ours.append(current)
            elif section == "base":
                base.append(current)
            else:
                theirs.append(current)
            index += 1
        if index >= len(lines):
            raise ResolveError(
                "conflict opened at line %d has no closing marker"
                % (start + 1))
        theirs_label = _strip_eol(lines[index])[len(">>>>>>>"):].strip()
        conflicts.append(Conflict(
            start=start, end=index, ours=ours, base=base, theirs=theirs,
            ours_label=ours_label or "ours",
            theirs_label=theirs_label or "theirs"))
        index += 1
    return conflicts


def _sanitise(lines: list[str], conflicts: list[Conflict]
              ) -> tuple[str, list[int]]:
    """Replace every conflict with its ours side; return text and line map."""

    by_start = {conflict.start: conflict for conflict in conflicts}
    kept: list[str] = []
    mapping: list[int] = []
    index = 0
    while index < len(lines):
        conflict = by_start.get(index)
        if conflict is None:
            kept.append(lines[index])
            mapping.append(index)
            index += 1
            continue
        conflict.san_start = len(kept)
        for offset, line in enumerate(conflict.ours):
            kept.append(line + _newline_of(lines[index]))
            mapping.append(conflict.start + 1 + offset)
        conflict.san_end = len(kept)
        index = conflict.end + 1
    return "".join(kept), mapping


def _newline_of(line: str) -> str:
    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    return "\n"


def _digests(lines: Sequence[str]) -> list[str]:
    found: list[str] = []
    for line in lines:
        match = DIGEST_LINE.match(line)
        if match:
            found.append(match.group("digest"))
    return found


def _check_side(lines: Sequence[str], which: str) -> None:
    """A side may hold comments, one key line and one digest line -- nothing else."""

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key_match = KEY_LINE.match(line)
        if key_match:
            rest = line[key_match.end():].strip()
            if rest and not DIGEST_TOKEN.match(rest):
                raise ResolveError(
                    "%s side carries %r beside a key; only a digest belongs "
                    "there" % (which, rest))
            continue
        if DIGEST_LINE.match(line):
            continue
        raise ResolveError(
            "%s side carries a line that is not a comment, a key or a digest: "
            "%r" % (which, stripped))


def _side_key(lines: Sequence[str]) -> re.Match[str] | None:
    for line in lines:
        match = KEY_LINE.match(line)
        if match:
            return match
    return None


def _comments(lines: Sequence[str]) -> list[str]:
    return [line.rstrip() for line in lines if line.strip().startswith("#")]


def _merged_comments(conflict: "Conflict") -> list[str]:
    """Every distinct comment the merge kept, ours first then theirs."""

    merged: list[str] = []
    for line in _comments(conflict.ours) + _comments(conflict.theirs):
        if line not in merged:
            merged.append(line)
    return merged


def _comment_indent(conflict: "Conflict") -> str:
    for line in list(conflict.ours) + list(conflict.theirs):
        if line.strip().startswith("#"):
            return line[:len(line) - len(line.lstrip())]
    return ""


def _digest_indent(lines: Sequence[str]) -> str:
    for line in lines:
        match = DIGEST_LINE.match(line)
        if match:
            return match.group("indent")
    return ""


# ---------------------------------------------------------------------------
# Table discovery
# ---------------------------------------------------------------------------

def _target_name(node: ast.stmt) -> str | None:
    target = None
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target = node.targets[0]
    elif isinstance(node, ast.AnnAssign):
        target = node.target
    return target.id if isinstance(target, ast.Name) else None


def _table_spans(source: str, module: str,
                 tables: Sequence[str]) -> dict[str, tuple[int, int]]:
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise ResolveError(
            "cannot parse %s even with every conflict reduced to its ours "
            "side: %s" % (module, error)) from error
    spans: dict[str, tuple[int, int]] = {}
    for node in tree.body:
        name = _target_name(node)
        if name in tables:
            spans[name] = (node.lineno - 1, node.end_lineno)
    missing = sorted(set(tables) - set(spans))
    if missing:
        raise ResolveError(
            "%s does not define %s; refusing to guess which table the "
            "conflict belongs to" % (module, ", ".join(missing)))
    return spans


def _nearest_key_above(lines: list[str], conflict: Conflict,
                       table_start: int) -> tuple[int, re.Match[str]]:
    for index in range(conflict.start - 1, table_start - 1, -1):
        match = KEY_LINE.match(_strip_eol(lines[index]))
        if match:
            return index, match
    raise ResolveError(
        "conflict at line %d has no pin key above it inside the table"
        % (conflict.start + 1))


# ---------------------------------------------------------------------------
# Projection (the pin module's own function)
# ---------------------------------------------------------------------------

def load_namespace(module_path: Path, source: str) -> dict[str, object]:
    """Execute the conflict-free projection of a pin module, not a copy.

    ``pin_audit._import_module`` cannot be used while the file on disk carries
    markers, so the same source is executed from memory with its real
    ``__file__``.  Nothing is written and no bytecode is produced.
    """

    name = "_pin_merge_resolve_" + hashlib.sha1(
        str(module_path.resolve()).encode("utf-8")).hexdigest()[:12]
    namespace: dict[str, object] = {
        "__name__": name,
        "__file__": str(module_path),
        "__builtins__": __builtins__,
    }
    # Mirror pin_audit._import_module: the repository root is on sys.path so a
    # pin module's own package imports resolve exactly as they do under the
    # gate.
    repository = str(module_path.resolve().parents[1])
    added = repository not in sys.path
    if added:
        sys.path.insert(0, repository)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        exec(compile(source, str(module_path), "exec"), namespace)
    finally:
        sys.dont_write_bytecode = previous
        if added:
            with contextlib.suppress(ValueError):
                sys.path.remove(repository)
    return namespace


def compute_digest(kind: pin_audit.PinKind, namespace: dict[str, object],
                   root: Path, key: str) -> tuple[str, str]:
    """Return ``(pinned file, digest)`` the way pin_audit computes it."""

    relative = ((Path(kind.source_root) / key).as_posix()
                if kind.source_root else key)
    target = Path(root) / relative
    if not target.is_file():
        raise ResolveError(
            "refusing to guess: %s[%r] pins %s, which does not exist"
            % (kind.table, key, relative))
    raw = target.read_bytes()
    if detect_markers(raw.decode("utf-8", "replace")):
        # The refusal this tool exists for: a digest over a file that still
        # carries conflict markers is meaningless.
        raise ResolveError(
            "refusing to hash a conflicted file: %s still carries conflict "
            "markers, so any digest over it would be meaningless. Resolve the "
            "pinned file first, then run this tool again." % relative)
    if kind.key == "file_sha256":
        return relative, hashlib.sha256(raw).hexdigest()
    function_name = PROJECTIONS[kind.key]
    function = namespace.get(function_name)
    if not callable(function):
        raise ResolveError(
            "%s does not define %s(), so the projection cannot be reused"
            % (kind.module, function_name))
    text = raw.decode("utf-8")
    # Same expression as pin_audit._audit_visual_projection and
    # _audit_rendered_visual: sha256 of the UTF-8 projection.
    return relative, hashlib.sha256(
        function(text).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Rewrite
# ---------------------------------------------------------------------------

def _attribution(indent: str, reason: str, newline: str,
                 width: int = 78,
                 lead: str = "Pin resolved from a merge conflict by "
                 ) -> list[str]:
    prefix = indent + "# " + lead + TOOL + ": "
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
    return [line + newline for line in lines]


def _entry_replacement(conflict: Conflict, key: str, key_in_block: bool,
                       digest: str, key_indent: str, value_indent: str,
                       quote: str, newline: str, reason: str) -> list[str]:
    """Comments from both sides, both old values, then the merged digest."""

    _check_side(conflict.ours, "ours")
    _check_side(conflict.theirs, "theirs")
    if len(_digests(conflict.ours)) > 1 or len(_digests(conflict.theirs)) > 1:
        raise ResolveError(
            "a conflict side records more than one digest; refusing to choose")
    comments = _merged_comments(conflict)

    old_values: list[str] = []
    seen_text = "\n".join(comments)
    for label, value in ((conflict.ours_label, conflict.ours_digest),
                         (conflict.theirs_label, conflict.theirs_digest)):
        if not value or value == digest:
            continue
        if value in seen_text or any(value in line for line in old_values):
            continue
        old_values.append("%s# Old pin (%s): %s" % (value_indent, label, value))

    body: list[str] = []
    if key_in_block:
        body.extend(_attribution(key_indent, reason, newline))
    body.extend(line + newline for line in comments)
    body.extend(line + newline for line in old_values)
    if key_in_block:
        body.append("%s%s%s%s:%s" % (key_indent, quote, key, quote, newline))
    body.append("%s%s%s%s,%s" % (value_indent, quote, digest, quote, newline))
    return body


def _comment_only_replacement(conflict: Conflict, key_indent: str,
                              newline: str, reason: str) -> list[str]:
    """A block that records no value: keep the comments where they were.

    A conflict whose sides are only provenance comments has no digest of its
    own.  Those comments usually sit *above* the next entry's key, so the
    nearest key *above* is the wrong entry to write a value for -- writing one
    there appends a bare string literal to the dict and the table stops
    parsing.  The block is therefore merged in place, and the entry it
    describes keeps the digest the rest of the merge (or pin_audit) proves.
    """

    _check_side(conflict.ours, "ours")
    _check_side(conflict.theirs, "theirs")
    comments = _merged_comments(conflict)
    if not comments:
        raise ResolveError(
            "the conflict block at line %d carries no comment on either side; "
            "there is nothing here this tool can merge"
            % (conflict.start + 1))
    body = _attribution(key_indent, reason, newline, lead=COMMENT_ONLY_LEAD)
    body.extend(line + newline for line in comments)
    return body


def _plan_module(root: Path, module: str, reason: str) -> ModuleEdit | None:
    path = Path(root) / module
    if not path.is_file():
        raise ResolveError("pin module %s does not exist under %s"
                           % (module, root))
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ResolveError("cannot read %s as UTF-8: %s" % (module, error)) from error
    if not detect_markers(text):
        return None

    lines = text.splitlines(keepends=True)
    conflicts = parse_conflicts(text)
    _standalone_marker_check(lines, conflicts)

    tables = MODULE_TABLES[module]
    sanitised, mapping = _sanitise(lines, conflicts)
    spans = _table_spans(sanitised, module, list(tables))
    namespace = load_namespace(path, sanitised)

    entries: list[Entry] = []
    edits: list[tuple[int, int, list[str]]] = []
    used_keys: set[str] = set()
    preserved: list[str] = []
    comment_blocks = 0

    for conflict in conflicts:
        table = None
        for name, (start, end) in spans.items():
            if start <= conflict.san_start < end:
                table = name
                break
        if table is None:
            raise ResolveError(
                "%s: conflict at line %d is outside every pin table this tool "
                "may rewrite (%s)"
                % (module, conflict.start + 1, ", ".join(sorted(tables))))
        kind = tables[table]

        ours_key = _side_key(conflict.ours)
        theirs_key = _side_key(conflict.theirs)
        side_keys = {match.group("key") for match in (ours_key, theirs_key)
                     if match}
        table_start = mapping[spans[table][0]]

        if not side_keys and not conflict.ours_digest and not conflict.theirs_digest:
            # Provenance only: no key, no value.  Nothing to compute, and
            # nothing may be invented -- this is the block that used to be
            # given a digest for the entry above it.
            newline = _newline_of(lines[conflict.start])
            replacement = _comment_only_replacement(
                conflict, _comment_indent(conflict) or "    ", newline, reason)
            edits.append((conflict.start, conflict.end + 1, replacement))
            preserved.extend(_merged_comments(conflict))
            comment_blocks += 1
            continue

        if side_keys:
            if len(side_keys) != 1:
                raise ResolveError(
                    "%s: conflict at line %d names several keys: %s"
                    % (module, conflict.start + 1, ", ".join(sorted(side_keys))))
            key = side_keys.pop()
            key_in_block = True
            key_line = ours_key or theirs_key
            key_indent = key_line.group("indent")
            quote = key_line.group("q")
        else:
            key_line_index, key_match = _nearest_key_above(
                lines, conflict, table_start)
            # A value belongs between its key and the next key (comments may
            # sit in between).  If that key already records a value, this block
            # is not where the value lives, so writing one here would append a
            # bare string literal to the dict rather than a value.
            already = [
                _strip_eol(lines[index])
                for index in range(key_line_index + 1, conflict.start)]
            if any(DIGEST_LINE.match(line) for line in already):
                raise ResolveError(
                    "%s: the conflict at line %d follows the value already "
                    "recorded for %r; it is not a value block, and writing a "
                    "digest here would append a bare literal to the table"
                    % (module, conflict.start + 1, key_match.group("key")))
            key = key_match.group("key")
            key_in_block = False
            key_indent = key_match.group("indent")
            quote = key_match.group("q")

        if key not in _table_keys(sanitised, table, module):
            raise ResolveError(
                "%s: conflict resolves to %r, which is not an entry of %s"
                % (module, key, table))
        if key in used_keys:
            raise ResolveError(
                "%s: two conflicts resolve the same entry %r; refusing to "
                "pick one" % (module, key))
        used_keys.add(key)

        relative, digest = compute_digest(kind, namespace, root, key)
        if not HEX64.match(digest):
            raise ResolveError("%s: computed a non-sha256 value for %s"
                               % (module, relative))

        indent = (_digest_indent(conflict.ours)
                  or _digest_indent(conflict.theirs)
                  or key_indent + "    ")
        newline = _newline_of(lines[conflict.start])
        replacement = _entry_replacement(
            conflict, key, key_in_block, digest, key_indent, indent, quote,
            newline, reason)
        edits.append((conflict.start, conflict.end + 1, replacement))
        if not key_in_block:
            edits.append((key_line_index, key_line_index,
                          _attribution(key_indent, reason, newline)))
        preserved.extend(_merged_comments(conflict))
        entries.append(Entry(
            module=module, table=table, entry=key, file=relative,
            ours=conflict.ours_digest, theirs=conflict.theirs_digest,
            digest=digest,
            comments=_comments(conflict.ours) + _comments(conflict.theirs)))

    after = _apply(lines, edits, module)
    _verify(after, module, entries, preserved)
    return ModuleEdit(module=module, before=text, after=after, entries=entries,
                      comments_merged=comment_blocks, preserved=preserved)


def _standalone_marker_check(lines: list[str], conflicts: list[Conflict]) -> None:
    """Every marker line must belong to a parsed conflict block."""

    inside: set[int] = set()
    for conflict in conflicts:
        inside.update(range(conflict.start, conflict.end + 1))
    strays = [index + 1 for index in detect_markers("".join(lines))
              if index not in inside]
    if strays:
        raise ResolveError(
            "unpaired conflict marker(s) at line(s) %s; refusing to edit a "
            "file whose conflicts this parser cannot pair"
            % ", ".join(str(number) for number in strays))


def _table_keys(source: str, table: str, module: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise ResolveError("cannot parse %s: %s" % (module, error)) from error
    for node in tree.body:
        if _target_name(node) == table:
            try:
                value = ast.literal_eval(node.value)
            except ValueError as error:
                raise ResolveError(
                    "%s: %s is not a literal" % (module, table)) from error
            if not isinstance(value, dict):
                raise ResolveError("%s: %s is not a dict" % (module, table))
            return [str(key) for key in value]
    raise ResolveError("%s: %s not found" % (module, table))


def _apply(lines: list[str],
           edits: list[tuple[int, int, list[str]]], module: str) -> str:
    ordered = sorted(edits, key=lambda item: (item[0], item[1]))
    previous_end = -1
    for start, end, _ in ordered:
        if start < previous_end:
            raise ResolveError(
                "%s: overlapping edits at line %d; refusing to write"
                % (module, start + 1))
        previous_end = max(previous_end, end)
    rewritten = list(lines)
    for start, end, replacement in sorted(ordered, key=lambda item: item[0],
                                          reverse=True):
        rewritten[start:end] = replacement
    return "".join(rewritten)


def _verify(after: str, module: str, entries: list[Entry],
            preserved: Sequence[str] = ()) -> None:
    """Prove the rewrite before anything is written.

    Three properties, in the order they can fail: no marker survives, the file
    parses, every entry the rewrite names reads back as the digest it wrote,
    and every comment line the merge preserved is still in the file.
    """

    if detect_markers(after):
        raise ResolveError(
            "%s still carries conflict markers after the rewrite; refusing to "
            "write a half-resolved pin module" % module)
    try:
        ast.parse(after)
    except SyntaxError as error:
        raise ResolveError(
            "%s does not parse after the rewrite: %s" % (module, error)) from error
    for entry in entries:
        values = _table_values(after, entry.table, module)
        if values.get(entry.entry) != entry.digest:
            raise ResolveError(
                "%s: after rewriting, %s[%r] is %r, expected %r"
                % (module, entry.table, entry.entry,
                   values.get(entry.entry), entry.digest))
    if preserved:
        survivors = {_strip_eol(line) for line in after.splitlines()}
        dropped = [comment for comment in preserved if comment not in survivors]
        if dropped:
            raise ResolveError(
                "%s: the rewrite would drop %d comment(s) the merge preserved: "
                "%s" % (module, len(dropped), "; ".join(dropped[:3])))


def _table_values(source: str, table: str, module: str) -> dict[str, str]:
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise ResolveError("cannot parse %s: %s" % (module, error)) from error
    for node in tree.body:
        if _target_name(node) == table:
            try:
                value = ast.literal_eval(node.value)
            except ValueError as error:
                raise ResolveError(
                    "%s: %s is not a literal" % (module, table)) from error
            if not isinstance(value, dict):
                raise ResolveError("%s: %s is not a dict" % (module, table))
            return {str(key): str(digest) for key, digest in value.items()}
    raise ResolveError("%s: %s not found" % (module, table))


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def _relative_module(root: Path, raw: str) -> str:
    """Repo-relative POSIX path for a CLI argument, or refuse if outside."""

    candidate = Path(raw)
    if candidate.is_absolute():
        try:
            relative = candidate.resolve().relative_to(
                Path(root).resolve()).as_posix()
        except ValueError as error:
            raise ResolveError(
                "%s is outside the worktree %s" % (raw, root)) from error
    else:
        relative = raw.replace("\\", "/")
    while relative.startswith("./"):
        relative = relative[2:]
    return relative


def _candidate_modules(root: Path, paths: Sequence[str]
                       ) -> tuple[list[str], list[str]]:
    """Split the conflict set into modules this tool may rewrite and the rest.

    A caller hands over the whole conflict set, so a path that is not a pin
    module is *reported*, not rejected: refusing the set because of one file it
    never owned is what made the tool abort a merge it could mostly finish.
    """

    if not paths:
        return ([module for module in sorted(MODULE_TABLES)
                 if (Path(root) / module).is_file()], [])
    owned: list[str] = []
    foreign: list[str] = []
    for raw in paths:
        relative = _relative_module(Path(root), raw)
        bucket = owned if relative in MODULE_TABLES else foreign
        if relative not in bucket:
            bucket.append(relative)
    return owned, foreign


def _marker_state(path: Path) -> bool | None:
    """True if conflicted, False if clean, None if it cannot be read."""

    if not path.is_file():
        return None
    try:
        return bool(detect_markers(
            path.read_bytes().decode("utf-8", "replace")))
    except OSError:
        return None


def resolve(root: Path = ROOT, paths: Sequence[str] = (), reason: str = "",
            dry_run: bool = False) -> Result:
    reason = " ".join(reason.split())
    if not reason:
        raise ResolveError(
            'a merge resolution needs --reason "<sentence>": the digest is a '
            "record of the merged state, and the sentence is the evidence a "
            "reviewer reads")
    if reason.startswith("-"):
        raise ResolveError("--reason must be a sentence, not an option: %r"
                           % reason)

    candidates, foreign = _candidate_modules(Path(root), paths)

    plans: list[ModuleEdit] = []
    unresolved: list[Unresolved] = []
    already_clean: list[str] = []

    # Every module is attempted on its own: one module this tool cannot prove
    # must not cost the caller the modules it can.
    for module in candidates:
        try:
            plan = _plan_module(Path(root), module, reason)
        except ResolveError as error:
            unresolved.append(Unresolved(module, str(error)))
            continue
        if plan is None:
            already_clean.append(module)
        else:
            plans.append(plan)

    for module in foreign:
        state = _marker_state(Path(root) / module)
        if state is None:
            unresolved.append(Unresolved(
                module,
                "absent or unreadable in the worktree (a delete/modify "
                "conflict, or the path is wrong); this tool cannot resolve it"))
        elif state:
            unresolved.append(Unresolved(
                module,
                "not a pin module this tool may rewrite (%s); left conflicted"
                % ", ".join(sorted(MODULE_TABLES))))
        else:
            already_clean.append(module)

    result = Result(modules=plans, applied=[], dry_run=dry_run,
                    unresolved=unresolved, already_clean=already_clean)

    if unresolved and not plans:
        # Nothing anywhere: refuse as a whole, exactly as before, so a caller
        # that only understands "refused" is never given a half result.
        raise ResolveError(_nothing_resolved(unresolved))

    if not dry_run:
        _commit(Path(root), plans)
        result.applied = [entry for plan in plans for entry in plan.entries]
    return result


def _nothing_resolved(unresolved: Sequence[Unresolved]) -> str:
    lines = ["no module in the conflict set could be resolved; nothing was "
             "written. Resolve these by hand and rerun:"]
    for item in unresolved:
        lines.append("  %s: %s" % (item.module, item.reason))
    return "\n".join(lines)


def _commit(root: Path, plans: Sequence[ModuleEdit]) -> None:
    """Write every planned module, or leave every file byte-identical.

    Planning proves each rewrite; this proves the bytes that actually landed
    and, if any write or re-read fails, restores every file it already touched
    from the text it read before the merge.  A tool that half-writes and then
    fails turns a conflicted file into an unparseable one.
    """

    originals = {plan.module: plan.before for plan in plans}
    written: list[str] = []
    try:
        for plan in plans:
            path = root / plan.module
            _write_atomic(path, plan.after)
            written.append(plan.module)
            on_disk = path.read_bytes().decode("utf-8")
            if on_disk != plan.after:
                raise ResolveError(
                    "%s: on-disk bytes differ from the planned rewrite"
                    % plan.module)
            for entry in plan.entries:
                values = _table_values(on_disk, entry.table, plan.module)
                if values.get(entry.entry) != entry.digest:
                    raise WriteError(
                        "%s: on-disk %s[%r] is %r after the write, expected %r"
                        % (plan.module, entry.table, entry.entry,
                           values.get(entry.entry), entry.digest))
    except BaseException:
        for module in written:
            _write_atomic(root / module, originals[module])
        raise


def _write_atomic(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".pinresolve.tmp")
    try:
        temporary.write_bytes(text.encode("utf-8"))
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def render(result: Result) -> str:
    entries = [entry for module in result.modules for entry in module.entries]
    comments = sum(module.comments_merged for module in result.modules)
    lines = [
        "Canopy pin merge resolve",
        "digests reuse each module's own projection, exactly as "
        "tools/qa/pin_audit.py computes them",
        "",
    ]
    if not entries and not comments and not result.unresolved:
        lines.append("No conflicted pin entries found; nothing to resolve.")
        return "\n".join(lines)

    if entries:
        header = ("PINNED FILE", "ENTRY", "TABLE", "OURS", "THEIRS", "MERGED")
        rows: list[tuple[str, ...]] = []
        for entry in entries:
            rows.append((
                entry.file, entry.entry, entry.table,
                (entry.ours or "-")[:12], (entry.theirs or "-")[:12],
                entry.digest[:12]))
        widths = [max(len(row[index]) for row in rows + [header])
                  for index in range(len(header))]
        lines.append("  ".join(cell.ljust(widths[index])
                               for index, cell in enumerate(header)).rstrip())
        lines.append("  ".join("-" * width for width in widths))
        for row in rows:
            lines.append("  ".join(cell.ljust(widths[index])
                                   for index, cell in enumerate(row)).rstrip())
        lines.append("")
    for module in result.modules:
        lines.append("%s %s (%d entr%s)"
                     % ("would rewrite" if result.dry_run else "rewriting",
                        module.module, len(module.entries),
                        "y" if len(module.entries) == 1 else "ies"))
        for entry in module.entries:
            kept = len([line for line in entry.comments
                        if line.strip().startswith("#")])
            lines.append(
                "  %s[%r]  %d provenance comment(s) kept"
                % (entry.table, entry.entry, kept))
        if module.comments_merged:
            lines.append(
                "  %d comment-only conflict block(s) merged in place; no digest "
                "written for them" % module.comments_merged)
        if module.preserved:
            lines.append("  %d comment line(s) preserved verbatim"
                         % len(module.preserved))
        lines.append("")
    lines.append("%d conflicted pin entr%s resolved in %d module(s).%s"
                 % (len(entries), "y" if len(entries) == 1 else "ies",
                    len(result.modules),
                    " Nothing written (dry run)." if result.dry_run else ""))
    if comments:
        lines.append("%d comment-only block(s) merged; run " % comments
                     + "python tools/qa/pin_audit.py check to prove the table "
                       "is current.")

    for item in result.unresolved:
        lines.append("")
        lines.append("left conflicted for a human: %s" % item.module)
        for reason in _wrap(item.reason, 72):
            lines.append("  " + reason)
    for module in result.already_clean:
        lines.append("already clean, nothing to do: %s" % module)

    lines.append("")
    if result.unresolved:
        if result.modules:
            lines.append(
                "%s partial resolved=%d remaining=%d"
                % (RESULT_TAG, len(result.modules), len(result.unresolved)))
            if result.dry_run:
                lines.append("  (dry run: the resolved modules were not written)")
        else:
            lines.append("%s declined remaining=%d"
                         % (RESULT_TAG, len(result.unresolved)))
        lines.append("%s %s" % (REMAINING_TAG, " ".join(result.remaining)))
        if not result.dry_run and result.modules:
            lines.append(
                "Resolved files are clean on disk and NOT staged; the remaining "
                "files still carry markers. Staging, committing and finishing "
                "the merge are the caller's.")
    else:
        lines.append("%s ok resolved=%d remaining=0"
                     % (RESULT_TAG, len(result.modules)))

    lines.append("")
    lines.append("Note - the pin is not an approval:")
    lines.extend("  " + line for line in _wrap(DOES_NOT, 74))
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Resolve a pin-table merge conflict from the merged bytes.")
    parser.add_argument("modules", nargs="*", metavar="PATH",
                        help="module(s) or file(s) in the conflict set "
                             "(default: every pin module that carries "
                             "conflict markers). A path this tool does not "
                             "own is reported, not rejected")
    parser.add_argument("--root", default=str(ROOT),
                        help="worktree to resolve (default: this repository)")
    parser.add_argument("--reason", default=None,
                        help='one sentence saying what the merge combines and '
                             'why the recomputed digest is the merged value')
    parser.add_argument("--dry-run", action="store_true",
                        help="plan and print, write nothing")
    arguments = parser.parse_args(argv)

    if arguments.reason is None:
        parser.error('resolve needs --reason "<sentence>"')
    try:
        result = resolve(Path(arguments.root), arguments.modules,
                         arguments.reason, dry_run=arguments.dry_run)
        print(render(result))
        return result.exit_code
    except ResolveError as error:
        print("%s: REFUSED: %s" % (TOOL, error), file=sys.stderr)
        return EXIT_REFUSED
    except WriteError as error:
        print("%s: ERROR: %s (every write was rolled back)" % (TOOL, error),
              file=sys.stderr)
        return EXIT_ERROR
    except OSError as error:
        print("%s: ERROR: %s" % (TOOL, error), file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
