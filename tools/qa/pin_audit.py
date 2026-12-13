#!/usr/bin/env python3
"""Read-only audit of every visual and asset pin in the Canopy tree.

A single change to one QML file or approved asset can invalidate up to four
different kinds of pin, each computed by a different function and each living
in a different module.  This tool discovers those tables where they actually
live, recomputes every entry with the same function the owning test uses, and
prints recorded/computed/candidate values so a refresh is copy and paste.

Nothing is written: the tool opens files for reading only, disables bytecode
writes while it imports the pin modules, and only ever runs read-only git
commands.

Modes
    report   (default) print every pin; exit 0 even when pins are stale
    check    print every pin; exit 1 when any pin is stale
    explain  print each pin kind's computation in one line

Gaps
    A pin can be recorded by the tree and *not* recomputed here: a digest of
    an artifact that is not committed, or one whose source path the constant
    does not name.  Those pins are rostered in
    ``tests/test_c100_pin_audit_live.py`` (``GAP``), and this tool reads that
    roster instead of keeping a second copy of it, so the census and the
    report cannot disagree.  Every rostered pin is printed below the pin
    sections, grouped by ``how``, with its reason and a count per group.  A
    gap whose ``how`` is ``unverified`` is listed with the warning that a
    change to it would not be caught automatically; an ``unverified`` gap
    with an empty reason is an error, because "not checked" without a reason
    is indistinguishable from an oversight.

Exit codes
    0  audit completed (stale pins are only a failure in ``check`` mode)
    1  ``check`` mode found at least one stale pin
    2  fail closed: a source file or pin table was missing/unreadable, a
       pin table in an audited module is not recognised, the gap roster
       could not be read, or a gap is classified without a reason

Usage:
    python tools/qa/pin_audit.py [report|check|explain] [--root PATH]
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Mapping, Sequence, cast

ROOT = Path(__file__).resolve().parents[2]

MATCH = "MATCH"
STALE = "STALE"
SOURCE_MISSING = "SOURCE_MISSING"

EXIT_OK = 0
EXIT_STALE = 1
EXIT_ERROR = 2

HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
# Names that look like a digest table.  Used only to detect an *unrecognised*
# table inside an audited module, so a new pin kind cannot be silently skipped.
PIN_NAME = re.compile(r"(?:^|_)(?:SHA256|SHA1|PROTECTED_FILES)$")

# Scalar digest constants in the repo that cannot be bound to a source file
# automatically: the constant name carries no path and the pinned file is only
# named by a neighbouring constant or comment.  They are listed explicitly so
# the omission is visible instead of silent.
#
# This tuple is *not* the roster.  The roster is ``GAP`` in
# ``tests/test_c100_pin_audit_live.py``, which is the only place a gap can be
# declared; this tuple marks which roster entries are also named here by hand.
# Anything added here must exist in the roster, and the report reads the
# roster so a gap cannot be invisible to it.
NOT_AUDITED: tuple[tuple[str, str], ...] = (
    ("tools/check_wallpaper.py", "APPROVED_SHA256"),
    ("tests/test_classic_five_icon_runtime_mode.py",
     "PROVIDER_SHA256_AT_A3714EF"),
    ("tests/test_wallpaper_selection.py", "MANIFEST_WALLPAPER_SHA256"),
)

# The census that freezes every pin the tree carries.  The tool reads its
# ``GAP`` roster rather than keeping a second copy: two copies is exactly how
# a gap ends up counted in one place and invisible in the other.
ROSTER_MODULE = "tests/test_c100_pin_audit_live.py"

MANIFEST_MODULE = "prototype/classic/assets/approved/manifest.json"
MANIFEST_TABLE = "manifest.json"

# Report order, so consecutive runs diff cleanly.  ``unverified`` is last and
# always present when it has members, because it is the group a reviewer must
# read.
GAP_HOW_ORDER = ("git-blob", "sha256", "text-sha256", "split-fidelity-sha256",
                 "unverified")

UNVERIFIED_MEANING = (
    "The pin is relied on but not recomputed by this audit, so a change to "
    "it would not be caught automatically."
)


class PinAuditError(RuntimeError):
    """The audit could not evaluate a pin; the tool fails closed."""


@dataclass(frozen=True)
class PinKind:
    """Where a pin table lives and how its entries are computed."""

    key: str
    table: str
    module: str
    mode: str  # "import" | "import-or-literal" | "literal-scope" | "json"
    function: str
    source_root: str = ""
    scope: str = ""


KINDS: tuple[PinKind, ...] = (
    PinKind(
        key="visual_projection",
        table="BASE_VISUAL_PROJECTION_SHA256",
        module="tests/test_classic_status_a11y.py",
        mode="import",
        source_root="prototype/classic",
        function=(
            "sha256(utf8(visual_projection(source_text))) where "
            "visual_projection() drops every Accessible.* line and the "
            "A11Y-ANNOUNCE block (tests/test_classic_status_a11y.py:"
            "visual_projection)"
        ),
    ),
    PinKind(
        key="rendered_visual",
        table="RENDERED_VISUAL_SHA256",
        module="tests/test_nd041_native_settings_controls_wiring.py",
        mode="import",
        source_root="prototype/classic",
        function=(
            "sha256(utf8(rendered_visual_half(source_text))) where the "
            "rendered half starts at the first `visible: opened` line "
            "(tests/test_nd041_native_settings_controls_wiring.py:"
            "rendered_visual_half)"
        ),
    ),
    PinKind(
        key="file_sha256",
        table="MERGED_SHA256",
        module="tests/test_native_display_response.py",
        mode="import-or-literal",
        function=(
            "sha256(path.read_bytes()) over the whole file "
            "(tests/test_native_display_response.py:"
            "test_merged_display_modules_byte_identical_at_tip)"
        ),
    ),
    PinKind(
        key="git_blob_sha1",
        table="pinned",
        module="tests/test_classic_qt_source.py",
        mode="literal-scope",
        scope="test_restored_geometry_leaves_approved_visual_blobs_unchanged",
        function=(
            "sha1(b'blob %d\\0' % len(bytes) + bytes) over committed bytes "
            "from git show HEAD:<path> (tests/test_classic_qt_source.py:"
            "committed_blob_sha1)"
        ),
    ),
    PinKind(
        key="protected_asset",
        table="PROTECTED_FILES",
        module="tools/protected_asset_guard.py",
        mode="import",
        function=(
            "sha256_file(path) plus the exact byte count "
            "(tools/protected_asset_guard.py:sha256_file)"
        ),
    ),
    PinKind(
        key="manifest_asset",
        table="icons[] + wallpaper",
        module="prototype/classic/assets/approved/manifest.json",
        mode="json",
        function=(
            "sha256(path.read_bytes()) for every manifest entry, checked by "
            "tools/prepare_approved_art.check_exact"
        ),
    ),
    # A kind is a computation, not a table: the two entries below reuse the
    # whole-file and committed-blob computations on a second module.  Their
    # tables key on the source path, so the constant name never has to carry
    # one -- which is why ``MAIN_CPP_SHA256`` sat in the gap roster, unseen by
    # ``check``, until a trunk day went red five times over one assertion.
    PinKind(
        key="file_sha256",
        table="MAIN_CPP_SHA256",
        module="tests/test_c100_dock_intent_wiring.py",
        mode="import-or-literal",
        function=(
            "sha256(path.read_bytes()) over the whole file "
            "(tests/test_c100_dock_intent_wiring.py:MAIN_CPP_SHA256)"
        ),
    ),
    PinKind(
        key="git_blob_sha1",
        table="MAIN_CPP_GIT_BLOB_SHA1",
        module="tests/test_c100_dock_intent_wiring.py",
        mode="literal-scope",
        scope="",
        function=(
            "sha1(b'blob %d\\0' % len(bytes) + bytes) over committed bytes "
            "from git show HEAD:<path> "
            "(tests/test_c100_dock_intent_wiring.py:MAIN_CPP_GIT_BLOB_SHA1)"
        ),
    ),
)


@dataclass(frozen=True)
class Pin:
    """One recorded pin and the value the owning test would compute now."""

    kind: str
    table: str
    module: str
    file: str
    entry: str
    recorded: str
    computed: str | None
    status: str
    function: str
    candidate: str | None = None
    note: str = ""
    extra: Mapping[str, object] | None = None


@dataclass(frozen=True)
class Gap:
    """A pin the tree records that this audit does not recompute.

    Read from ``GAP`` in ``tests/test_c100_pin_audit_live.py``; never declared
    here, so the census stays the only roster.
    """

    module: str
    table: str
    entry: str
    how: str            # "unverified" or "<projection>:<path>"
    reason: str = ""
    declared: bool = False  # also named in NOT_AUDITED

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.module, self.table, self.entry)

    @property
    def how_kind(self) -> str:
        """The ``how`` vocabulary word, without its projection target."""

        return self.how.partition(":")[0] or "unverified"

    @property
    def target(self) -> str:
        return self.how.partition(":")[2]

    @property
    def name(self) -> str:
        if self.entry:
            return "%s:%s[%s]" % (self.module, self.table, self.entry)
        return "%s:%s" % (self.module, self.table)

    @property
    def explanation(self) -> str:
        """Why the audit does not recompute this pin.

        A projected gap carries its evidence in ``how`` and needs no prose; an
        unverified gap has no evidence at all, so its reason is required and
        validated by :func:`load_gaps`.
        """

        if self.reason.strip():
            return self.reason.strip()
        if self.how_kind == "unverified":
            return ""
        return ("recomputed by the census from %s; this audit does not "
                "recompute it" % self.target)


@dataclass
class AuditReport:
    root: Path
    pins: list[Pin]
    errors: list[str]
    head: str
    branch: str
    gaps: list[Gap] = field(default_factory=list)
    gap_errors: list[str] = field(default_factory=list)
    gap_source: str | None = None

    @property
    def stale(self) -> list[Pin]:
        return [pin for pin in self.pins if pin.status == STALE]

    @property
    def missing(self) -> list[Pin]:
        return [pin for pin in self.pins if pin.status == SOURCE_MISSING]

    @property
    def matched(self) -> list[Pin]:
        return [pin for pin in self.pins if pin.status == MATCH]

    @property
    def unverified_gaps(self) -> list[Gap]:
        return [gap for gap in self.gaps if gap.how_kind == "unverified"]

    @property
    def declared_gaps(self) -> list[Gap]:
        return [gap for gap in self.gaps if gap.declared]

    @property
    def gaps_by_kind(self) -> dict[str, list[Gap]]:
        """Gaps grouped by ``how``, in a stable, reviewer-facing order."""

        grouped: dict[str, list[Gap]] = {}
        for gap in sorted(self.gaps, key=lambda item: item.key):
            grouped.setdefault(gap.how_kind, []).append(gap)
        order = [kind for kind in GAP_HOW_ORDER if kind in grouped]
        order.extend(sorted(kind for kind in grouped if kind not in order))
        return {kind: grouped[kind] for kind in order}

    def exit_code(self, mode: str) -> int:
        if self.errors or self.missing or self.gap_errors:
            return EXIT_ERROR
        if mode == "check" and self.stale:
            return EXIT_STALE
        return EXIT_OK


# --------------------------------------------------------------------------
# Read-only helpers
# --------------------------------------------------------------------------

@contextlib.contextmanager
def _no_bytecode() -> Iterator[None]:
    """Never let importing a pin module write a __pycache__ entry."""

    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        yield
    finally:
        sys.dont_write_bytecode = previous


@contextlib.contextmanager
def _repo_on_path(root: Path) -> Iterator[None]:
    entry = str(root)
    added = entry not in sys.path
    if added:
        sys.path.insert(0, entry)
    try:
        importlib.invalidate_caches()
        yield
    finally:
        if added:
            with contextlib.suppress(ValueError):
                sys.path.remove(entry)


_MODULE_CACHE: dict[tuple[str, int, int], object] = {}


def _import_module(path: Path) -> object:
    """Import a pin module by path without writing bytecode."""

    if not path.is_file():
        raise PinAuditError("pin module missing: " + str(path))
    stat = path.stat()
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    cached = _MODULE_CACHE.get(key)
    if cached is not None:
        return cached
    name = "_pin_audit_" + hashlib.sha1(
        str(path.resolve()).encode("utf-8")).hexdigest()[:16]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise PinAuditError("cannot load pin module: " + str(path))
    module = importlib.util.module_from_spec(spec)
    # Register before executing: ``dataclasses`` (used by the census module)
    # resolves ``cls.__module__`` through ``sys.modules`` and would fail with
    # a bare ``module_from_spec``.
    sys.modules[name] = module
    try:
        with _no_bytecode(), _repo_on_path(path.parents[1]):
            spec.loader.exec_module(module)
    except (ImportError, OSError, SyntaxError, ValueError) as error:
        sys.modules.pop(name, None)
        raise PinAuditError(
            "cannot import %s: %s: %s"
            % (path.name, type(error).__name__, error)) from error
    _MODULE_CACHE[key] = module
    if len(_MODULE_CACHE) > 64:
        _MODULE_CACHE.clear()
        _MODULE_CACHE[key] = module
    return module


def _literal_table(path: Path, table: str, scope: str = "") -> object:
    """Read a dict literal without executing the module."""

    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError) as error:
        raise PinAuditError(
            "cannot parse %s: %s" % (path, error)) from error
    body: Sequence[ast.stmt] = tree.body
    if scope:
        matches: list[ast.FunctionDef] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == scope:
                matches.append(node)
        if len(matches) != 1:
            raise PinAuditError(
                "pin scope %s() not found once in %s" % (scope, path.name))
        body = matches[0].body
    for node in body:
        target = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        if isinstance(target, ast.Name) and target.id == table:
            try:
                return ast.literal_eval(node.value)
            except ValueError as error:
                raise PinAuditError(
                    "pin table %s in %s is not a literal"
                    % (table, path.name)) from error
    raise PinAuditError(
        "pin table %s not found in %s%s"
        % (table, path.name, ("." + scope + "()" if scope else "")))


def _mapping(table: object, table_name: str, module: str) -> Mapping:
    if not isinstance(table, Mapping) or not table:
        raise PinAuditError(
            "pin table %s in %s is not a non-empty mapping"
            % (table_name, module))
    for key in table:
        if not isinstance(key, str) or not key:
            raise PinAuditError(
                "pin table %s in %s has a non-string key"
                % (table_name, module))
    return table


def _digest(value: object, pattern: re.Pattern, table_name: str,
            entry: str) -> str:
    if not isinstance(value, str) or not pattern.match(value):
        raise PinAuditError(
            "malformed pin value for %s[%r]: %r"
            % (table_name, entry, value))
    return value


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def _git(root: Path, *arguments: str) -> bytes | None:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), *arguments],
            capture_output=True, check=False)
    except OSError as error:
        raise PinAuditError("git unavailable: " + str(error)) from error
    if completed.returncode != 0:
        return None
    return completed.stdout


def _head_blobs(root: Path, relatives: Sequence[str]
                ) -> dict[str, bytes | None]:
    """Read every committed blob through one ``git cat-file --batch``."""

    if not relatives:
        return {}
    request = "".join("HEAD:%s\n" % relative
                      for relative in relatives).encode("utf-8")
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "cat-file", "--batch"],
            input=request, capture_output=True, check=False)
    except OSError as error:
        raise PinAuditError("git unavailable: " + str(error)) from error
    if completed.returncode != 0:
        raise PinAuditError(
            "git cat-file failed in %s: %s"
            % (root, completed.stderr.decode("utf-8", "replace").strip()))
    output = completed.stdout
    position = 0
    blobs: dict[str, bytes | None] = {}
    for relative in relatives:
        newline = output.find(b"\n", position)
        if newline < 0:
            raise PinAuditError(
                "truncated git cat-file output at " + relative)
        header = output[position:newline].decode("utf-8", "replace").split()
        position = newline + 1
        if len(header) >= 2 and header[-2] == "blob" and header[-1].isdigit():
            size = int(header[-1])
            blobs[relative] = output[position:position + size]
            position += size + 1
        else:
            blobs[relative] = None
    return blobs


def _worktree_state(root: Path) -> tuple[str, str, frozenset[str]]:
    """Head, branch and paths that differ from HEAD in one git call."""

    raw = _git(root, "status", "--porcelain=v2", "--branch",
               "--untracked-files=no")
    if raw is None:
        return "unknown", "unknown", frozenset()
    head = "unknown"
    branch = "unknown"
    dirty: set[str] = set()
    for line in raw.decode("utf-8", "replace").splitlines():
        if line.startswith("# branch.oid "):
            head = line[len("# branch.oid "):].strip()[:8]
        elif line.startswith("# branch.head "):
            branch = line[len("# branch.head "):].strip()
        elif line[:2] in ("1 ", "2 ", "u "):
            fields = line.split("\t", 1)[0].split(" ", 8)
            if len(fields) == 9 and fields[8]:
                dirty.add(fields[8])
    return head, branch, frozenset(dirty)


def _check_unrecognised_tables(root: Path) -> None:
    """Fail closed when an audited module carries a pin table we do not know."""

    seen: set[tuple[str, str]] = set()
    for kind in KINDS:
        if not kind.module.endswith(".py"):
            continue
        module_path = root / kind.module
        try:
            tree = ast.parse(module_path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError) as error:
            raise PinAuditError(
                "cannot read pin module %s: %s" % (kind.module, error)) from error
        known = {other.table for other in KINDS
                 if other.module == kind.module}
        found: list[str] = []
        for node in ast.walk(tree):
            target = None
            if isinstance(node, ast.Assign):
                if len(node.targets) == 1:
                    target = node.targets[0]
            elif isinstance(node, ast.AnnAssign):
                target = node.target
            if isinstance(target, ast.Name) and PIN_NAME.search(target.id):
                if target.id not in known:
                    found.append(target.id)
        if found:
            raise PinAuditError(
                "unrecognised pin table(s) %s in %s: add a PinKind or remove "
                "the table" % (", ".join(sorted(set(found))), kind.module))
        seen.update((kind.module, name) for name in known)
    if not seen:
        raise PinAuditError("no pin tables were discovered")


def _require_file(path: Path, relative: str) -> None:
    if not path.is_file():
        raise PinAuditError("pinned source file missing: " + relative)


# --------------------------------------------------------------------------
# The gap roster
# --------------------------------------------------------------------------

def _roster_cross_check(module: object, gaps: Sequence[Gap]) -> list[str]:
    """Hold the census's own ``UNVERIFIED`` set to the roster's ``how``.

    The census states the same fact twice: once as a set of keys, once as the
    ``how`` of each ``Gap``.  If the two disagree, one of them is lying about
    which pins are unchecked, and the report would repeat the lie.
    """

    declared = getattr(module, "UNVERIFIED", None)
    if not isinstance(declared, (set, frozenset)):
        return []
    expected = {gap.key for gap in gaps if gap.how_kind == "unverified"}
    actual = {tuple(key) for key in declared}
    if expected == actual:
        return []
    return ["gap roster disagreement: %s.UNVERIFIED names %d pin(s) but %d "
            "gap(s) are classified unverified (missing %s, extra %s)"
            % (ROSTER_MODULE, len(actual), len(expected),
               sorted(expected - actual), sorted(actual - expected))]


def load_gaps(root: Path) -> tuple[list[Gap], list[str], str | None]:
    """Read the census's ``GAP`` roster and validate every entry.

    Returns ``(gaps, errors, source)``.  ``source`` is None only when the tree
    has no census at all (a fixture tree); a census that exists and cannot be
    read is an error, because the audit must never report zero gaps for a tree
    that declares some.
    """

    path = Path(root) / ROSTER_MODULE
    if not path.is_file():
        return [], [], None
    module = _import_module(path)
    roster = getattr(module, "GAP", None)
    if not isinstance(roster, Mapping) or not roster:
        raise PinAuditError(
            "gap roster GAP in %s is not a non-empty mapping" % ROSTER_MODULE)
    gaps: list[Gap] = []
    errors: list[str] = []
    for raw_key in sorted(roster):
        entry = roster[raw_key]
        fields = tuple(getattr(entry, name, None)
                       for name in ("module", "table", "entry", "how"))
        if not all(isinstance(value, str) for value in fields):
            errors.append(
                "gap %r in %s does not carry module/table/entry/how strings"
                % (raw_key, ROSTER_MODULE))
            continue
        module_name, table, name, how = cast(
            tuple[str, str, str, str], fields)
        reason = getattr(entry, "reason", "")
        if not isinstance(reason, str):
            reason = ""
        gap = Gap(module_name, table, name, how, reason,
                  bool(getattr(entry, "declared", False)))
        if gap.key != tuple(raw_key):
            errors.append(
                "gap %s is keyed %r in %s; its key and its fields disagree"
                % (gap.name, tuple(raw_key), ROSTER_MODULE))
        if not gap.module.strip() or not gap.table.strip():
            errors.append("%s: gap has an empty module or table" % gap.name)
        elif not gap.how.strip():
            errors.append(
                "%s: gap has no 'how' classification, so nothing says how the "
                "pin is checked" % gap.name)
        elif gap.how_kind != "unverified" and not gap.target.strip():
            errors.append(
                "%s: gap how %r names no source, so the pin is unverified "
                "without saying so" % (gap.name, gap.how))
        elif gap.how_kind == "unverified" and not gap.reason.strip():
            errors.append(
                "%s: unverified gap has an empty reason; say why the audit "
                "cannot recompute it" % gap.name)
        gaps.append(gap)
    errors.extend(_roster_cross_check(module, gaps))
    return gaps, errors, ROSTER_MODULE


def _inventory_key(pin: Pin) -> tuple[str, str, str]:
    """A pin's key, with the manifest's display table name normalised."""

    table = MANIFEST_TABLE if pin.module == MANIFEST_MODULE else pin.table
    return (pin.module, table, pin.entry)


def _reconcile_gaps(gaps: Sequence[Gap], gap_errors: Sequence[str],
                    pins: Sequence[Pin]) -> list[str]:
    """A rostered pin must not also be a pin this audit recomputes."""

    audited = {_inventory_key(pin) for pin in pins}
    errors = list(gap_errors)
    for gap in gaps:
        if gap.key in audited:
            errors.append(
                "%s: rostered as a gap but the audit recomputes it; the "
                "roster and the audit disagree about this pin" % gap.name)
    return errors


# --------------------------------------------------------------------------
# Per-kind discovery
# --------------------------------------------------------------------------

def _audit_visual_projection(kind: PinKind, root: Path) -> list[Pin]:
    module_path = root / kind.module
    module = _import_module(module_path)
    projection = getattr(module, "visual_projection", None)
    if not callable(projection):
        raise PinAuditError(
            "visual_projection() missing from " + kind.module)
    table = _mapping(getattr(module, kind.table, None), kind.table,
                     kind.module)
    pins: list[Pin] = []
    for name in sorted(table):
        recorded = _digest(table[name], HEX64, kind.table, name)
        relative = (Path(kind.source_root) / name).as_posix()
        source = root / relative
        if not source.is_file():
            pins.append(_missing(kind, relative, name, recorded))
            continue
        text = source.read_text(encoding="utf-8")
        computed = _sha256_bytes(projection(text).encode("utf-8"))
        pins.append(_pin(kind, relative, name, recorded, computed))
    return pins


def _audit_rendered_visual(kind: PinKind, root: Path) -> list[Pin]:
    module = _import_module(root / kind.module)
    projection = getattr(module, "rendered_visual_half", None)
    if not callable(projection):
        raise PinAuditError(
            "rendered_visual_half() missing from " + kind.module)
    table = _mapping(getattr(module, kind.table, None), kind.table,
                     kind.module)
    pins: list[Pin] = []
    for name in sorted(table):
        recorded = _digest(table[name], HEX64, kind.table, name)
        relative = (Path(kind.source_root) / name).as_posix()
        source = root / relative
        if not source.is_file():
            pins.append(_missing(kind, relative, name, recorded))
            continue
        text = source.read_text(encoding="utf-8")
        computed = _sha256_bytes(projection(text).encode("utf-8"))
        pins.append(_pin(kind, relative, name, recorded, computed))
    return pins


def _audit_file_sha256(kind: PinKind, root: Path) -> list[Pin]:
    module_path = root / kind.module
    table: object = None
    try:
        table = getattr(_import_module(module_path), kind.table, None)
    except PinAuditError:
        table = None
    if table is None:
        # The table is a pure literal, so a module whose imports are
        # unavailable still yields every pin entry without executing it.
        table = _literal_table(module_path, kind.table)
    table = _mapping(table, kind.table, kind.module)
    pins: list[Pin] = []
    for relative in sorted(table):
        recorded = _digest(table[relative], HEX64, kind.table, relative)
        source = root / relative
        if not source.is_file():
            pins.append(_missing(kind, relative, relative, recorded))
            continue
        pins.append(_pin(kind, relative, relative, recorded,
                         _sha256_bytes(source.read_bytes())))
    return pins


def _audit_git_blob(kind: PinKind, root: Path,
                    blob_reader: Callable[[str], bytes | None] | None,
                    dirty: frozenset[str]) -> list[Pin]:
    module_path = root / kind.module
    table = _mapping(
        _literal_table(module_path, kind.table, kind.scope), kind.table,
        kind.module)
    paths = sorted(table)
    if blob_reader is None:
        blobs = _head_blobs(root, paths)
    else:
        blobs = {relative: blob_reader(relative) for relative in paths}
    pins: list[Pin] = []
    for relative in paths:
        recorded = _digest(table[relative], HEX40, kind.table, relative)
        raw = blobs[relative]
        if raw is None:
            pins.append(_missing(kind, relative, relative, recorded))
            continue
        computed = hashlib.sha1(
            b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        note = ""
        if dirty and relative in dirty:
            note = "working tree differs from HEAD; pin covers committed bytes"
        pins.append(_pin(kind, relative, relative, recorded, computed,
                         note=note))
    return pins


def _audit_protected_asset(kind: PinKind, root: Path) -> list[Pin]:
    module = _import_module(root / kind.module)
    table = _mapping(getattr(module, kind.table, None), kind.table,
                     kind.module)
    digest_file = getattr(module, "sha256_file", _sha256_file)
    pins: list[Pin] = []
    for relative in sorted(table):
        entry = table[relative]
        if (not isinstance(entry, tuple) or len(entry) != 2
                or not isinstance(entry[1], int)):
            raise PinAuditError(
                "malformed protected pin %r in %s" % (relative, kind.module))
        recorded = _digest(entry[0], HEX64, kind.table, relative)
        target = root / relative
        if not target.is_file() or target.is_symlink():
            pins.append(_missing(kind, relative, relative, recorded))
            continue
        computed, size = digest_file(target)
        status = MATCH if (computed == recorded and size == entry[1]) else STALE
        note = ""
        candidate = None
        if status == STALE:
            candidate = computed
            if size != entry[1]:
                note = "byte count also changed: %d -> %d" % (entry[1], size)
        pins.append(Pin(
            kind=kind.key, table=kind.table, module=kind.module,
            file=relative, entry=relative, recorded=recorded,
            computed=computed, status=status, function=kind.function,
            candidate=candidate, note=note,
            extra={"bytes": entry[1], "computed_bytes": size}))
    return pins


def _audit_manifest_asset(kind: PinKind, root: Path) -> list[Pin]:
    manifest_path = root / kind.module
    _require_file(manifest_path, kind.module)
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PinAuditError(
            "cannot read %s: %s" % (kind.module, error)) from error
    if not isinstance(document, dict):
        raise PinAuditError(kind.module + " is not a JSON object")
    entries: list[tuple[str, dict]] = []
    icons = document.get("icons")
    if not isinstance(icons, list) or not icons:
        raise PinAuditError(kind.module + " has no icons[] table")
    for index, entry in enumerate(icons):
        if not isinstance(entry, dict):
            raise PinAuditError(
                "%s icons[%d] is not an object" % (kind.module, index))
        entries.append(("icons[%d]" % index, entry))
    wallpaper = document.get("wallpaper")
    if not isinstance(wallpaper, dict):
        raise PinAuditError(kind.module + " has no wallpaper entry")
    entries.append(("wallpaper", wallpaper))
    pins: list[Pin] = []
    for entry_name, entry in entries:
        relative_path = entry.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            raise PinAuditError(
                "%s %s has no path" % (kind.module, entry_name))
        recorded = _digest(entry.get("sha256"), HEX64, kind.table, entry_name)
        target = manifest_path.parent / relative_path
        try:
            relative = target.resolve().relative_to(root).as_posix()
        except ValueError as error:
            raise PinAuditError(
                "%s %s escapes the audited tree: %s"
                % (kind.module, entry_name, relative_path)) from error
        if not target.is_file():
            pins.append(_missing(kind, relative, entry_name, recorded))
            continue
        pins.append(_pin(kind, relative, entry_name, recorded,
                         _sha256_bytes(target.read_bytes())))
    return pins


def _pin(kind: PinKind, relative: str, entry: str, recorded: str,
         computed: str, note: str = "") -> Pin:
    status = MATCH if computed == recorded else STALE
    return Pin(
        kind=kind.key, table=kind.table, module=kind.module, file=relative,
        entry=entry, recorded=recorded, computed=computed, status=status,
        function=kind.function,
        candidate=computed if status == STALE else None, note=note)


def _missing(kind: PinKind, relative: str, entry: str,
             recorded: str) -> Pin:
    return Pin(
        kind=kind.key, table=kind.table, module=kind.module, file=relative,
        entry=entry, recorded=recorded, computed=None,
        status=SOURCE_MISSING, function=kind.function,
        note="pinned source file missing")


# --------------------------------------------------------------------------
# The roster: every pin this audit does not recompute
# --------------------------------------------------------------------------
#
# A pin is trusted only when one of two things is true: a ``PinKind`` above
# recomputes it, or an explicit ``Gap`` entry in the roster says which file it
# pins and how that value is verified.  A pin that is neither is authority
# nobody reviewed.
#
# The roster lives in the inventory test rather than here because it describes
# pins this tool deliberately does not evaluate.  What lives here is the
# *mechanism*: the format of a roster line, the projections a roster entry may
# name, and the failure text that turns "this key is unknown" into the exact
# line that fixes it.  A failure that names only a key reads as a defect in
# whichever PR happened to run first; the remedy must name the pin, the file
# it pins and the line to add.

ROSTER_NAME = "GAP"
ROSTER_OWNER = "tests/test_c100_pin_audit_live.py"
RENDERED_HALF = "rendered-half-sha256"
VISUAL_PROJECTION = "visual-projection-sha256"
SPLIT_FIDELITY = "split-fidelity-sha256"
ROSTER_PROJECTIONS = (
    "sha256", "text-sha256", "git-blob", RENDERED_HALF, VISUAL_PROJECTION,
    SPLIT_FIDELITY, "unverified",
)
_GAP_WIDTH = 78


def _q(value: str) -> str:
    """Quote a roster field the way the roster is written: double quotes.

    The roster uses double quotes throughout, so a remedy that is meant to be
    pasted should look like its neighbours.  Anything that would need escaping
    falls back to ``repr``, which is still exact.
    """

    if '"' not in value and "\\" not in value and "\n" not in value:
        return '"%s"' % value
    return repr(value)


def gap_source_line(module: str, table: str, entry: str = "",
                    how: str = "unverified", reason: str = "",
                    declared: bool = False) -> str:
    """The exact ``Gap(...)`` source line a developer pastes into the roster.

    Indented four spaces because the roster is a module-level tuple, and
    wrapped onto a second line when one line would run past the file width.
    Stripping the indent and evaluating the text re-creates the same fields,
    so this is a remedy that can be tested rather than a prose suggestion.
    """

    head = ", ".join(_q(value) for value in (module, table, entry))
    tail = _q(how)
    if reason:
        tail += ", " + _q(reason)
    if declared:
        tail += ", declared=True"
    single = "    Gap(%s, %s)," % (head, tail)
    if len(single) <= _GAP_WIDTH:
        return single
    return "    Gap(%s,\n        %s)," % (head, tail)


def _git_blob_sha1(root: Path, relative: str) -> str | None:
    raw = _git(root, "show", "HEAD:" + relative)
    if raw is None:
        return None
    return hashlib.sha1(
        b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def _projection_owner(kind: PinKind, root: Path) -> Callable[[str], str]:
    name = ("visual_projection" if kind.key == "visual_projection"
            else "rendered_visual_half")
    function = getattr(_import_module(root / kind.module), name, None)
    if not callable(function):
        raise PinAuditError("%s() missing from %s" % (name, kind.module))
    return cast(Callable[[str], str], function)


def _split_fidelity_sha256(root: Path, target: str) -> str | None:
    """Recompute one frozen case digest through the census that freezes it.

    ``target`` is ``<census module>#<Class.test>``.  The census owns the
    canonicalisation rule (``_inventory``), so the audit asks it instead of
    keeping a second copy: two copies of a digest rule is how a pin and its
    check drift apart.  None means the census or the case is not in the tree.
    """

    module_rel, _, test_id = target.partition("#")
    path = root / module_rel
    if not test_id or not path.is_file():
        return None
    inventory = getattr(_import_module(path), "_inventory", None)
    if not callable(inventory):
        raise PinAuditError(
            "split census %s has no _inventory(); cannot recompute %s"
            % (module_rel, test_id))
    with _repo_on_path(root):
        sources = inventory()
    source = sources.get(test_id)
    if source is None:
        return None
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def projection(how: str, root: Path = ROOT) -> str | None:
    """Recompute one roster entry; None when its source is not in the tree.

    The kind names are the roster's vocabulary, not the audit's: ``sha256``
    and ``text-sha256`` hash bytes, ``git-blob`` hashes the committed blob,
    and the two projection kinds call the owning table's own function.  An
    unknown kind raises: a roster entry nobody can verify must not read as
    "not in the tree".
    """

    if how == "unverified":
        return None
    kind, _, target = how.partition(":")
    path = root / target if target else None
    if kind == "sha256":
        return _sha256_file(path)[0] if path and path.is_file() else None
    if kind == "text-sha256":
        if path is None or not path.is_file():
            return None
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    if kind == "git-blob":
        return _git_blob_sha1(root, target)
    if kind == SPLIT_FIDELITY:
        return _split_fidelity_sha256(root, target)
    owner = (KINDS[0] if kind == VISUAL_PROJECTION
             else KINDS[1] if kind == RENDERED_HALF else None)
    if owner is not None:
        if path is None or not path.is_file():
            return None
        function = _projection_owner(owner, root)
        text = path.read_text(encoding="utf-8")
        return hashlib.sha256(function(text).encode("utf-8")).hexdigest()
    raise PinAuditError(
        "unknown roster projection %r; expected one of %s"
        % (how, ", ".join(ROSTER_PROJECTIONS)))


def resolve_pin(recorded: str, table: str, root: Path = ROOT
                ) -> tuple[str, str, list[str]]:
    """Find the file a recorded projection value pins, by recomputation.

    Returns ``(projection, function name, matches)``.  A scalar
    ``RENDERED_VISUAL_SHA256`` carries no path key, so the only honest way to
    say which file it pins is to recompute the projection over every panel and
    keep the files that reproduce the digest.  Exactly one match is a binding;
    zero or several is not, and the remedy then asks for the path instead of
    guessing.  The recorded value is never trusted because of where it sits.
    """

    kind = next((item for item in KINDS if item.table == table), None)
    if kind is None or kind.key not in ("visual_projection",
                                        "rendered_visual"):
        return "", "", []
    name = (RENDERED_HALF if kind.key == "rendered_visual"
            else VISUAL_PROJECTION)
    function = _projection_owner(kind, root)
    base = root / kind.source_root
    if not base.is_dir():
        return name, function.__name__, []
    matches = []
    for path in sorted(base.rglob("*.qml")):
        text = path.read_text(encoding="utf-8")
        try:
            digest = hashlib.sha256(function(text).encode("utf-8")).hexdigest()
        except (AssertionError, ValueError, UnicodeDecodeError):
            # A file with no boundary is not a candidate for this projection;
            # a guess here would name the wrong file in the remedy.
            continue
        if digest == recorded:
            matches.append(path.relative_to(root).as_posix())
    return name, function.__name__, matches


def _declaration(declared_at, key: tuple[str, str, str]) -> int | None:
    if declared_at is None:
        return None
    if callable(declared_at):
        return declared_at(key)
    return declared_at.get(key)


def _roster_detail(roster_detail, key):
    detail = (roster_detail or {}).get(key)
    if not detail:
        return "unverified", "", False
    if len(detail) == 2:
        return detail[0], detail[1], False
    return detail


def _gap_lines(module: str, table: str, entry: str, how: str,
               reason: str, declared: bool = False) -> list[str]:
    return ["    " + part
            for part in gap_source_line(module, table, entry, how, reason,
                                        declared).splitlines()]


def _unrostered_block(key: tuple[str, str, str], recorded, root: Path,
                      declared_at) -> list[str]:
    module, table, entry = key
    lines = ["  pin:         %s:%s[%r]" % (module, table, entry)]
    where = _declaration(declared_at, key)
    if where:
        lines.append("  declared at: %s:%d" % (module, where))
    projection_name, function_name, matches = ("", "", [])
    if recorded:
        projection_name, function_name, matches = resolve_pin(
            recorded, table, root)
    if len(matches) == 1:
        lines.append(
            "  pins:        %s (%s(text) reproduces the recorded value)"
            % (matches[0], function_name))
        lines.append("  fix:         add this line to %s in %s:"
                     % (ROSTER_NAME, ROSTER_OWNER))
        lines.extend(_gap_lines(module, table, entry,
                                projection_name + ":" + matches[0], ""))
    else:
        if len(matches) > 1:
            lines.append("  pins:        ambiguous; %d files reproduce the "
                         "recorded value: %s"
                         % (len(matches), ", ".join(matches)))
        else:
            lines.append("  pins:        not determinable from the table; "
                         "name the pinned file in the reason")
        lines.append("  fix:         add this line to %s in %s, then fill in "
                     "the file and how it is recomputed:"
                     % (ROSTER_NAME, ROSTER_OWNER))
        lines.extend(_gap_lines(
            module, table, entry, "unverified",
            "name the pinned file and how its digest is recomputed"))
    sibling = next((item.module for item in KINDS
                    if item.table == table and item.module != module), None)
    if sibling:
        lines.append("  note:        %s is already a PinKind table in %s; if "
                     "this is the same pin, import it instead of declaring a "
                     "second copy" % (table, sibling))
    lines.append("  or:          teach %s to recompute the pin (add a "
                 "PinKind) and leave %s alone"
                 % ("tools/qa/pin_audit.py", ROSTER_NAME))
    return lines


def closure_failure_text(discovered, audited, roster, *, root: Path = ROOT,
                         declared_at=None, roster_detail=None
                         ) -> str | None:
    """Name every pin either side had that the other lacked, with the remedy.

    ``discovered`` is the tree's inventory (a mapping key -> recorded digest,
    or a set of keys when the values are unavailable), ``audited`` the tool's
    keys and ``roster`` the frozen roster keys.  Returns None when the three
    close exactly.  The text is a failure: the caller asserts on it, so a pin
    nobody rostered cannot become a warning by being printed.
    """

    if discovered is None:
        mine: dict = {}
    elif isinstance(discovered, Mapping):
        mine = dict(discovered)
    else:
        mine = {key: None for key in discovered}
    audited_set = set(audited)
    roster_set = set(roster)
    unknown = set(mine) - audited_set - roster_set
    invented = audited_set - set(mine)
    stale = roster_set - set(mine)
    both = roster_set & audited_set
    if not (unknown or invented or stale or both):
        return None
    lines = ["pin inventory does not close: %d discovered, %d audited, "
             "%d rostered" % (len(mine), len(audited_set), len(roster_set))]
    lines.append("  roster is %s in %s; a pin that is neither recomputed by a "
                 "PinKind nor rostered there fails here, it is not a warning"
                 % (ROSTER_NAME, ROSTER_OWNER))
    if unknown:
        lines.append("")
        lines.append(
            "1 pin in the tree has no roster entry:"
            if len(unknown) == 1 else
            "%d pins in the tree have no roster entry:" % len(unknown))
        for key in sorted(unknown):
            lines.extend(_unrostered_block(key, mine.get(key), root,
                                           declared_at))
    if both:
        lines.append("")
        lines.append(
            "1 roster entry is also recomputed by the audit:"
            if len(both) == 1 else
            "%d roster entries are also recomputed by the audit:" % len(both))
        for key in sorted(both):
            module, table, entry = key
            how, reason, declared = _roster_detail(roster_detail, key)
            lines.append("  entry:       %s:%s[%r]" % (module, table, entry))
            lines.append("  fix:         delete this line from %s in %s; the "
                         "audit already recomputes it:"
                         % (ROSTER_NAME, ROSTER_OWNER))
            lines.extend(_gap_lines(module, table, entry, how, reason,
                                    declared))
    if invented:
        lines.append("")
        lines.append(
            "1 pin is reported by the audit but absent from the tree:"
            if len(invented) == 1 else
            "%d pins are reported by the audit but absent from the tree:"
            % len(invented))
        for key in sorted(invented):
            lines.append("  pin:         %s:%s[%r]" % key)
        lines.append("  fix:         restore the pin, or remove its PinKind "
                     "from tools/qa/pin_audit.py")
    if stale:
        lines.append("")
        lines.append(
            "1 roster entry is stale (no such pin in the tree):"
            if len(stale) == 1 else
            "%d roster entries are stale (no such pin in the tree):"
            % len(stale))
        for key in sorted(stale):
            module, table, entry = key
            how, reason, declared = _roster_detail(roster_detail, key)
            lines.append("  entry:       %s:%s[%r]" % (module, table, entry))
            lines.append("  fix:         delete this line from %s in %s:"
                         % (ROSTER_NAME, ROSTER_OWNER))
            lines.extend(_gap_lines(module, table, entry, how, reason,
                                    declared))
    lines.append("")
    lines.append("a pin nobody rostered is an authority nobody reviewed")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def audit(root: Path = ROOT,
          blob_reader: Callable[[str], bytes | None] | None = None
          ) -> AuditReport:
    """Audit every pin under ``root`` without writing anything.

    ``blob_reader`` overrides ``git show HEAD:<path>`` for the git blob kind;
    the tests use it for temporary trees that are not git repositories.
    """

    root = Path(root).resolve()
    if blob_reader is None:
        head, branch, dirty = _worktree_state(root)
    else:
        head, branch, dirty = "fixture", "fixture", frozenset()
    errors: list[str] = []
    pins: list[Pin] = []
    discovered = False
    try:
        _check_unrecognised_tables(root)
        discovered = True
    except PinAuditError as error:
        errors.append(str(error))
    # Keyed by kind, not by position: one kind may cover more than one table,
    # so ``KINDS[i]`` and ``KINDS[i+1]`` can share a computation.  A kind with
    # no auditor fails closed here instead of being silently skipped.
    auditors: dict[str, Callable[[PinKind], list[Pin]]] = {
        "visual_projection": lambda kind: _audit_visual_projection(kind, root),
        "rendered_visual": lambda kind: _audit_rendered_visual(kind, root),
        "file_sha256": lambda kind: _audit_file_sha256(kind, root),
        "git_blob_sha1": lambda kind: _audit_git_blob(
            kind, root, blob_reader, dirty),
        "protected_asset": lambda kind: _audit_protected_asset(kind, root),
        "manifest_asset": lambda kind: _audit_manifest_asset(kind, root),
    }
    for kind in KINDS:
        run = auditors.get(kind.key)
        if run is None:
            errors.append("no auditor for pin kind " + kind.key)
            continue
        try:
            pins.extend(run(kind))
        except PinAuditError as error:
            errors.append("%s: %s" % (kind.table, error))
        except OSError as error:
            errors.append("%s: %s" % (kind.table, error))
    if not discovered and not pins:
        errors.append("no pins could be discovered")
    gaps: list[Gap] = []
    gap_errors: list[str] = []
    gap_source: str | None = None
    try:
        gaps, gap_errors, gap_source = load_gaps(root)
    except PinAuditError as error:
        gap_errors = ["gap roster %s: %s" % (ROSTER_MODULE, error)]
        if (root / ROSTER_MODULE).is_file():
            gap_source = ROSTER_MODULE
    gap_errors = _reconcile_gaps(gaps, gap_errors, pins)
    return AuditReport(root=root, pins=pins, errors=errors, head=head,
                       branch=branch, gaps=gaps, gap_errors=gap_errors,
                       gap_source=gap_source)


def _pin_kind(pin: Pin) -> PinKind | None:
    """The ``PinKind`` a reported pin came from, by module and table."""

    return next((kind for kind in KINDS
                 if (kind.key, kind.table, kind.module)
                 == (pin.kind, pin.table, pin.module)), None)


def _refresh_line(pin: Pin) -> str:
    if pin.kind == "protected_asset":
        extra = pin.extra or {}
        return '%s PROTECTED_FILES[%r] = (%r, %s)' % (
            pin.module, pin.entry, pin.candidate, extra.get("computed_bytes"))
    if pin.kind == "manifest_asset":
        if pin.entry == "wallpaper":
            return '%s wallpaper.sha256 -> %r' % (pin.module, pin.candidate)
        return '%s %s.sha256 -> %r' % (pin.module, pin.entry, pin.candidate)
    if pin.kind == "git_blob_sha1":
        kind = _pin_kind(pin)
        scope = kind.scope if kind is not None else ""
        return '%s %s[%r] = %r%s' % (
            pin.module, pin.table, pin.entry, pin.candidate,
            " (inside %s)" % scope if scope else "")
    return '%s %s[%r] = %r' % (pin.module, pin.table, pin.entry,
                               pin.candidate)


def _render_gaps(report: AuditReport) -> list[str]:
    lines: list[str] = []
    if report.gap_errors:
        lines.append(
            "Inventory: %d pin(s) - %d recomputed by this audit; the gap "
            "roster is invalid, so the not-recomputed count cannot be trusted"
            % (len(report.pins), len(report.pins)))
    elif report.gap_source is None:
        lines.append(
            "Inventory: %d pin(s) - all recomputed by this audit; %s is not "
            "present in this tree, so no pin is declared as a gap"
            % (len(report.pins), ROSTER_MODULE))
    else:
        grouped = report.gaps_by_kind
        tally = ", ".join("%d %s" % (len(group), kind)
                          for kind, group in grouped.items()) or "none"
        lines.append(
            "Inventory: %d pin(s) - %d recomputed by this audit, %d not "
            "recomputed (%s)"
            % (len(report.pins) + len(report.gaps), len(report.pins),
               len(report.gaps), tally))
        lines.append("  gap roster: " + report.gap_source)
        lines.append("  declared in NOT_AUDITED: %d"
                     % len(report.declared_gaps))
    if report.gap_errors:
        lines.append("")
        lines.append("FAIL CLOSED - the gap roster is not valid:")
        lines.extend("  ERROR " + error for error in report.gap_errors)
    for kind, group in report.gaps_by_kind.items():
        lines.append("")
        if kind == "unverified":
            lines.append("[unverified] %d gap(s). %s"
                         % (len(group), UNVERIFIED_MEANING))
        else:
            lines.append("[%s] %d gap(s) - the audit does not recompute these"
                         % (kind, len(group)))
        for gap in group:
            lines.append("  " + gap.name)
            lines.append("    reason: " + gap.explanation)
            if gap.declared:
                lines.append("    declared: %s:%s" % (gap.module, gap.table))
    return lines


def render(report: AuditReport) -> str:
    lines: list[str] = []
    lines.append("Canopy pin audit - root %s @ %s (%s)"
                 % (report.root.as_posix(), report.branch, report.head))
    kinds_present = len({pin.kind for pin in report.pins})
    lines.append("%d pin kind(s), %d pin(s)"
                 % (kinds_present, len(report.pins)))
    if report.errors:
        lines.append("")
        lines.append("FAIL CLOSED - the audit could not evaluate every pin:")
        lines.extend("  ERROR " + error for error in report.errors)
    for index, kind in enumerate(KINDS, start=1):
        group = [pin for pin in report.pins
                 if (pin.kind, pin.table, pin.module)
                 == (kind.key, kind.table, kind.module)]
        lines.append("")
        lines.append("[%d/%d] %s  kind=%s  module=%s"
                     % (index, len(KINDS), kind.table, kind.key,
                        kind.module))
        lines.append("      function: " + kind.function)
        if not group:
            lines.append("      (no pins discovered)")
        for pin in group:
            lines.append("  %s %s" % (pin.status, pin.file))
            lines.append("    recorded %s" % pin.recorded)
            if pin.computed is None:
                lines.append("    computed <unreadable>")
            else:
                lines.append("    computed %s" % pin.computed)
            if pin.candidate is not None:
                lines.append("    replace  %s" % pin.candidate)
            if pin.extra and "bytes" in pin.extra:
                lines.append("    bytes    %s recorded / %s now"
                             % (pin.extra["bytes"],
                                pin.extra.get("computed_bytes")))
            if pin.note:
                lines.append("    note     " + pin.note)
    lines.append("")
    lines.append("%d pin(s): %d match, %d stale, %d source-missing"
                 % (len(report.pins), len(report.matched), len(report.stale),
                    len(report.missing)))
    if report.stale:
        lines.append("")
        lines.append("Refresh - replace each recorded value with the "
                     "candidate below:")
        for pin in report.stale:
            lines.append("  " + _refresh_line(pin))
    if report.missing:
        lines.append("")
        lines.append("Source-missing pins (fail closed):")
        for pin in report.missing:
            lines.append("  %s %s" % (pin.module, pin.file))
    lines.append("")
    lines.extend(_render_gaps(report))
    return "\n".join(lines)


def explain() -> str:
    lines = []
    for kind in KINDS:
        lines.append("%-20s %s" % (kind.key, kind.function))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only audit of every visual and asset pin.")
    parser.add_argument("mode", nargs="?", default="report",
                        choices=("report", "check", "explain"))
    parser.add_argument("--root", default=str(ROOT),
                        help="tree to audit (default: this repository)")
    arguments = parser.parse_args(argv)
    if arguments.mode == "explain":
        print(explain())
        return EXIT_OK
    report = audit(Path(arguments.root))
    print(render(report))
    return report.exit_code(arguments.mode)


if __name__ == "__main__":
    sys.exit(main())
