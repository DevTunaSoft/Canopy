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

Exit codes
    0  audit completed (stale pins are only a failure in ``check`` mode)
    1  ``check`` mode found at least one stale pin
    2  fail closed: a source file or pin table was missing/unreadable, or a
       pin table in an audited module is not recognised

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
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Mapping, Sequence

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
NOT_AUDITED: tuple[tuple[str, str], ...] = (
    ("tools/check_wallpaper.py", "APPROVED_SHA256"),
    ("tests/test_classic_five_icon_runtime_mode.py",
     "PROVIDER_SHA256_AT_A3714EF"),
    ("tests/test_wallpaper_selection.py", "MANIFEST_WALLPAPER_SHA256"),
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


@dataclass
class AuditReport:
    root: Path
    pins: list[Pin]
    errors: list[str]
    head: str
    branch: str

    @property
    def stale(self) -> list[Pin]:
        return [pin for pin in self.pins if pin.status == STALE]

    @property
    def missing(self) -> list[Pin]:
        return [pin for pin in self.pins if pin.status == SOURCE_MISSING]

    @property
    def matched(self) -> list[Pin]:
        return [pin for pin in self.pins if pin.status == MATCH]

    def exit_code(self, mode: str) -> int:
        if self.errors or self.missing:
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
    try:
        with _no_bytecode(), _repo_on_path(path.parents[1]):
            spec.loader.exec_module(module)
    except (ImportError, OSError, SyntaxError, ValueError) as error:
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
# Per-kind discovery
# --------------------------------------------------------------------------

def _audit_visual_projection(root: Path) -> list[Pin]:
    kind = KINDS[0]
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


def _audit_rendered_visual(root: Path) -> list[Pin]:
    kind = KINDS[1]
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


def _audit_file_sha256(root: Path) -> list[Pin]:
    kind = KINDS[2]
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


def _audit_git_blob(root: Path,
                    blob_reader: Callable[[str], bytes | None] | None,
                    dirty: frozenset[str]) -> list[Pin]:
    kind = KINDS[3]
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


def _audit_protected_asset(root: Path) -> list[Pin]:
    kind = KINDS[4]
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


def _audit_manifest_asset(root: Path) -> list[Pin]:
    kind = KINDS[5]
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
    audits: tuple[tuple[PinKind, Callable[[], list[Pin]]], ...] = (
        (KINDS[0], lambda: _audit_visual_projection(root)),
        (KINDS[1], lambda: _audit_rendered_visual(root)),
        (KINDS[2], lambda: _audit_file_sha256(root)),
        (KINDS[3], lambda: _audit_git_blob(root, blob_reader, dirty)),
        (KINDS[4], lambda: _audit_protected_asset(root)),
        (KINDS[5], lambda: _audit_manifest_asset(root)),
    )
    for kind, run in audits:
        try:
            pins.extend(run())
        except PinAuditError as error:
            errors.append("%s: %s" % (kind.table, error))
        except OSError as error:
            errors.append("%s: %s" % (kind.table, error))
    if not discovered and not pins:
        errors.append("no pins could be discovered")
    return AuditReport(root=root, pins=pins, errors=errors, head=head,
                       branch=branch)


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
        return '%s %s[%r] = %r (inside %s)' % (
            pin.module, pin.table, pin.entry, pin.candidate,
            KINDS[3].scope)
    return '%s %s[%r] = %r' % (pin.module, pin.table, pin.entry,
                               pin.candidate)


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
        group = [pin for pin in report.pins if pin.kind == kind.key]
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
    lines.append("Not audited automatically (scalar digest constants carry "
                 "no path binding):")
    for module, constant in NOT_AUDITED:
        lines.append("  %s:%s" % (module, constant))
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
