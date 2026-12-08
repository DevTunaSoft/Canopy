"""C100: one contract for every checked-in file pin, by pin kind.

A pin is a literal digest of a file.  The repository uses five kinds, and each
kind is only correct for the table that owns it:

================  ==========================================================
kind              the value must equal
================  ==========================================================
projection        ``sha256(FUNCTION(text))`` for the table's own projection
                  (``BASE_VISUAL_PROJECTION_SHA256`` uses ``visual_projection``)
rendered          a second projection, from the first ``visible: opened`` line
projection        to EOF (``RENDERED_VISUAL_SHA256`` uses
                  ``rendered_visual_half``)
raw sha256        ``sha256(exact file bytes)``
git blob          the SHA-1 of the git blob at ``HEAD:<path>``
raw + bytes       ``(sha256(exact file bytes), byte count)``
                  (``PROTECTED_FILES``)
================  ==========================================================

The wrong-kind mistake has been made repeatedly: a raw file hash pasted into a
projection table, or a projection pasted into a raw table.  Either value looks
like a valid 64-hex digest, so nothing but the owning table's own computation
can tell them apart.  This contract recomputes every entry with the function
its table actually uses and fails with the module, table, file, kind, pin and
computed value.  It never re-derives a pin from the table it is checking.

Discovery is by parsing, never by a hardcoded table list.  A pin table is any
module-level or function-local ``dict`` whose keys name repository files and
whose values are digests (64-hex, 40-hex, or ``(64-hex, int)``).  A dict that
looks like a path pin table but whose shape is not understood is reported by
name rather than skipped.  Name-keyed manifest hashes (for example icon
``"Browser"`` keys) are not path pins and are out of scope.

Runtime is bounded: one ``git grep`` prefilters the Python files, only those
are parsed, and only pinned paths are read.  There is no repository walk.
"""
from __future__ import annotations

import ast
import functools
import hashlib
import importlib.util
import re
import sys
import unittest
from dataclasses import dataclass, field
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 0.91 s, the median child
# 0.46 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS, ROOT, SOURCE_ROOTS, _HEX64, _HEX40, _HEX_ANY = (
    30,
    Path(__file__).resolve().parents[1],
    ("tests", "tools", "canopy_features", "canopy_core"),
    re.compile(r"^[0-9a-f]{64}$"),
    re.compile(r"^[0-9a-f]{40}$"),
    re.compile(r"^[0-9a-f]{32,128}$"),
)
_SOURCE_SUFFIXES = (
    ".py", ".qml", ".cpp", ".h", ".json", ".png", ".md", ".toml", ".txt",
    ".xml", ".svg", ".yml", ".yaml", ".sh", ".rs", ".svgz",
)
_DIVERGENCE = re.compile(
    r"#\s*pin-kind-contract:\s*allow-divergence\s+(\S+)\s+(\S+)\s+\S"
)


class PinKindContractError(AssertionError):
    """A pin table could not be classified or resolved."""


@dataclass(frozen=True)
class PinTable:
    module: str            # repo-relative POSIX path
    name: str
    lineno: int
    kind: str              # "projection:<fn>" | "sha256" | "sha256+bytes" | "git-blob"
    entries: tuple[tuple[str, object], ...]
    source: str            # module source, for documented divergences


@dataclass(frozen=True)
class PinFailure:
    kind: str
    module: str
    table: str
    key: str
    path: str | None
    pin: object
    actual: object
    reason: str

    def text(self) -> str:
        path = self.path if self.path is not None else "<unresolved: %s>" % self.key
        return (
            "PIN_KIND_CONTRACT_FAILURE\n"
            "  kind:   %s\n"
            "  table:  %s (%s)\n"
            "  file:   %s\n"
            "  pin:    %r\n"
            "  actual: %r\n"
            "  reason: %s"
            % (self.kind, self.table, self.module, path, self.pin, self.actual,
               self.reason)
        )


@dataclass
class Audit:
    tables: list[PinTable] = field(default_factory=list)
    failures: list[PinFailure] = field(default_factory=list)
    unrecognised: list[str] = field(default_factory=list)
    records: list[tuple[str, str, str, object]] = field(default_factory=list)


# --------------------------------------------------------------------------
# git-backed file index; bounded and cached
# --------------------------------------------------------------------------

def _git(*args: str) -> str:
    result = run_required(
        ["git", "-C", str(ROOT), *args], CHILD_TIMEOUT_SECONDS,
        label="git " + " ".join(args), text=False,
    )
    stderr = (result.stderr or b"").decode("utf-8", "surrogateescape")
    if result.returncode != 0:
        raise PinKindContractError(
            "git %s failed: %s" % (" ".join(args), stderr.strip())
        )
    return (result.stdout or b"").decode("utf-8", "surrogateescape")


@functools.lru_cache(maxsize=1)
def _tracked() -> tuple[tuple[str, ...], dict[str, tuple[str, ...]]]:
    listed = [p for p in _git("ls-files", "-z").split("\0") if p]
    by_name: dict[str, list[str]] = {}
    for path in listed:
        by_name.setdefault(Path(path).name, []).append(path)
    return tuple(listed), {name: tuple(paths) for name, paths in by_name.items()}


@functools.lru_cache(maxsize=1)
def _head_blobs() -> dict[str, str]:
    blobs: dict[str, str] = {}
    for line in _git("ls-tree", "-r", "HEAD").splitlines():
        meta, _, path = line.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob":
            blobs[path] = parts[2]
    return blobs


@functools.lru_cache(maxsize=1)
def _candidate_files() -> tuple[str, ...]:
    """Python files likely to contain a digest literal, via one git grep."""
    result = run_required(
        ["git", "-C", str(ROOT), "grep", "--untracked", "-lE",
         "[0-9a-f]{32}", "--", "*.py"],
        CHILD_TIMEOUT_SECONDS, label="git grep for digest literals", text=False,
    )
    if result.returncode not in (0, 1):
        raise PinKindContractError(
            "git grep failed: %s"
            % (result.stderr or b"").decode("utf-8", "surrogateescape").strip()
        )
    files = []
    for line in (result.stdout or b"").decode("utf-8", "surrogateescape").splitlines():
        rel = line.replace("\\", "/")
        if rel.startswith(SOURCE_ROOTS) and rel.endswith(".py"):
            files.append(rel)
    return tuple(sorted(set(files)))


# --------------------------------------------------------------------------
# discovery
# --------------------------------------------------------------------------

def _shape(node: ast.AST) -> tuple[str, object] | None:
    """Classify a pin literal: 64-hex, 40-hex, or (64-hex, int)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if _HEX64.match(node.value):
            return "64", node.value
        if _HEX40.match(node.value):
            return "40", node.value
        return None
    if isinstance(node, ast.Tuple) and len(node.elts) == 2:
        digest, count = node.elts
        if (
            isinstance(digest, ast.Constant)
            and isinstance(digest.value, str)
            and _HEX64.match(digest.value)
            and isinstance(count, ast.Constant)
            and isinstance(count.value, int)
            and not isinstance(count.value, bool)
        ):
            return "64+int", (digest.value, count.value)
    return None


def _module_functions(tree: ast.Module) -> set[str]:
    return {
        node.name for node in tree.body
        if isinstance(node, ast.FunctionDef) and not node.decorator_list
    }


def _projection_functions(tree: ast.Module) -> set[str]:
    """Module functions applied to content inside hashlib.sha256(...)."""
    known = _module_functions(tree)
    found: set[str] = set()
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "sha256"
        ):
            continue
        for argument in node.args:
            for inner in ast.walk(argument):
                if (
                    isinstance(inner, ast.Call)
                    and isinstance(inner.func, ast.Name)
                    and inner.func.id in known
                ):
                    found.add(inner.func.id)
    return found


def _functions_referencing(tree: ast.Module, name: str) -> list[ast.AST]:
    owners = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Name) and inner.id == name:
                owners.append(node)
                break
    return owners


def _classify_64(tree: ast.Module, table_name: str) -> str:
    projections = _projection_functions(tree)
    used: set[str] = set()
    for owner in _functions_referencing(tree, table_name):
        for inner in ast.walk(owner):
            if (
                isinstance(inner, ast.Call)
                and isinstance(inner.func, ast.Name)
                and inner.func.id in projections
            ):
                used.add(inner.func.id)
    if len(used) == 1:
        return "projection:" + used.pop()
    if len(used) > 1:
        raise PinKindContractError(
            "%s is consumed with several projections (%s); refine the table"
            % (table_name, ", ".join(sorted(used)))
        )
    return "sha256"


def _path_like(key: str, basenames: dict[str, tuple[str, ...]]) -> bool:
    if "/" in key or key in basenames:
        return True
    return key.endswith(_SOURCE_SUFFIXES)


def _candidates(key: str) -> list[str]:
    tracked, basenames = _tracked()
    if "/" in key:
        return [key] if key in set(tracked) or (ROOT / key).is_file() else []
    return list(basenames.get(key, ()))


def _classify_assignment(
    tree: ast.Module,
    node: ast.Assign | ast.AnnAssign,
    module: str,
    basenames: dict[str, tuple[str, ...]],
    unrecognised: list[str],
) -> PinTable | None:
    """Classify one ``NAME = {...}`` literal; report, never skip, bad shapes."""
    if isinstance(node, ast.Assign):
        if len(node.targets) != 1:
            return None
        target = node.targets[0]
    else:
        target = node.target
    if not isinstance(target, ast.Name) or not isinstance(node.value, ast.Dict):
        return None
    if not node.value.keys:
        return None
    keys: list[str] = []
    values: list[ast.AST] = []
    for key_node, value_node in zip(node.value.keys, node.value.values):
        if (
            not isinstance(key_node, ast.Constant)
            or not isinstance(key_node.value, str)
            or not key_node.value
        ):
            return None  # not a plain string-keyed literal
        keys.append(key_node.value)
        values.append(value_node)
    if not any(_path_like(k, basenames) for k in keys):
        return None  # name-keyed manifest hashes are not path pins

    shapes = [_shape(v) for v in values]
    if any(shape is None for shape in shapes):
        hexes = []
        for value in values:
            if (isinstance(value, ast.Constant)
                    and isinstance(value.value, str)
                    and _HEX_ANY.match(value.value)):
                hexes.append(value.value)
            elif (isinstance(value, ast.Tuple) and len(value.elts) == 2
                    and isinstance(value.elts[0], ast.Constant)
                    and isinstance(value.elts[0].value, str)
                    and _HEX_ANY.match(value.elts[0].value)
                    and isinstance(value.elts[1], ast.Constant)
                    and isinstance(value.elts[1].value, int)):
                hexes.append(value.elts[0].value)
        if len(hexes) == len(values):
            lengths = sorted({len(h) for h in hexes})
            unrecognised.append(
                "%s:%s (line %d) has path keys and %s-hex values; the contract "
                "only knows 40-hex git blobs, 64-hex SHA-256 and "
                "(64-hex, byte-count) tuples"
                % (module, target.id, node.lineno, "/".join(map(str, lengths)))
            )
        return None
    known: list[tuple[str, object]] = []
    for shape in shapes:
        assert shape is not None
        known.append(shape)
    shapes = known
    kinds = {shape[0] for shape in shapes}
    if len(kinds) != 1:
        unrecognised.append(
            "%s:%s (line %d) mixes pin shapes %s; a table must use one kind"
            % (module, target.id, node.lineno, sorted(kinds))
        )
        return None
    shape = kinds.pop()
    if shape == "64":
        try:
            kind = _classify_64(tree, target.id)
        except PinKindContractError as error:
            unrecognised.append("%s:%s (line %d): %s"
                                % (module, target.id, node.lineno, error))
            return None
    elif shape == "40":
        kind = "git-blob"
    else:
        kind = "sha256+bytes"
    return PinTable(
        module=module,
        name=target.id,
        lineno=node.lineno,
        kind=kind,
        entries=tuple((k, s[1]) for k, s in zip(keys, shapes)),
        source="",
    )


def _discover() -> tuple[list[PinTable], list[str]]:
    tables: list[PinTable] = []
    unrecognised: list[str] = []
    _, basenames = _tracked()

    for module in _candidate_files():
        source = (ROOT / module).read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            table = _classify_assignment(
                tree, node, module, basenames, unrecognised)
            if table is not None:
                tables.append(
                    PinTable(
                        module=table.module,
                        name=table.name,
                        lineno=table.lineno,
                        kind=table.kind,
                        entries=table.entries,
                        source=source,
                    )
                )
    return tables, unrecognised


# --------------------------------------------------------------------------
# computation, by kind
# --------------------------------------------------------------------------

@functools.lru_cache(maxsize=16)
def _load_module(module: str):
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    name = "pin_kind_contract_" + hashlib.sha1(module.encode()).hexdigest()[:12]
    spec = importlib.util.spec_from_file_location(name, ROOT / module)
    if spec is None or spec.loader is None:
        raise PinKindContractError("cannot import pin owner %s" % module)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def _compute(kind: str, path: str, module: str) -> object:
    if kind == "sha256":
        return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
    if kind == "sha256+bytes":
        raw = (ROOT / path).read_bytes()
        return hashlib.sha256(raw).hexdigest(), len(raw)
    if kind == "git-blob":
        return _head_blobs().get(path)
    if kind.startswith("projection:"):
        function_name, owner = kind.split(":", 1)[1], _load_module(module)
        projection = getattr(owner, function_name, None)
        if projection is None:
            raise PinKindContractError(
                "%s uses %s() but the function is missing"
                % (module, function_name)
            )
        text = (ROOT / path).read_text(encoding="utf-8")
        return hashlib.sha256(projection(text).encode("utf-8")).hexdigest()
    raise PinKindContractError("unknown pin kind %r" % kind)


def _expected(pin: object) -> object:
    return pin[0] if isinstance(pin, tuple) else pin


def _reason(kind: str) -> str:
    if kind.startswith("projection:"):
        return (
            "this table pins sha256(%s(text)); a raw-bytes hash or a different "
            "projection is the wrong kind here" % kind.split(":", 1)[1]
        )
    if kind == "git-blob":
        return (
            "this table pins the git blob SHA-1 of HEAD:<path>; raw sha256 file "
            "bytes are a different kind"
        )
    if kind == "sha256+bytes":
        return (
            "this table pins raw sha256(file bytes) with a byte count; a "
            "projection or git-blob value is the wrong kind here"
        )
    return (
        "this table pins raw sha256(file bytes); a projection or git-blob "
        "value is the wrong kind here"
    )


def _resolve(key: str, kind: str, module: str, pin: object) -> list[str]:
    candidates = _candidates(key)
    if len(candidates) <= 1:
        return candidates
    # A bare basename can exist in several packages.  The table's own kind
    # says which file the pin is about; pick the unique one that reproduces it.
    expected, matching = _expected(pin), []
    for candidate in candidates:
        try:
            if _compute(kind, candidate, module) == expected:
                matching.append(candidate)
        except (OSError, PinKindContractError):
            continue
    return matching if len(matching) == 1 else candidates


def _evaluate(table: PinTable, key: str, pin: object) -> tuple[
        str | None, PinFailure | None, list[str]]:
    candidates = _resolve(key, table.kind, table.module, pin)
    if not candidates:
        return None, PinFailure(
            kind=table.kind, module=table.module, table=table.name, key=key,
            path=None, pin=pin, actual="<file does not exist>",
            reason="every file named in a pin must exist in the repository",
        ), []
    if len(candidates) > 1:
        observed = []
        for candidate in candidates:
            try:
                observed.append("%s=%r" % (
                    candidate, _compute(table.kind, candidate, table.module)))
            except (OSError, PinKindContractError) as error:
                observed.append("%s=<%s>" % (candidate, type(error).__name__))
        return None, PinFailure(
            kind=table.kind, module=table.module, table=table.name, key=key,
            path=None, pin=pin,
            actual="<ambiguous: %s>" % "; ".join(observed),
            reason="a bare pin key must resolve to exactly one repository file",
        ), []
    path = candidates[0]
    if not (ROOT / path).is_file():
        return path, PinFailure(
            kind=table.kind, module=table.module, table=table.name, key=key,
            path=path, pin=pin, actual="<file does not exist>",
            reason="every file named in a pin must exist in the repository",
        ), []
    try:
        actual = _compute(table.kind, path, table.module)
    except (OSError, PinKindContractError) as error:
        return path, PinFailure(
            kind=table.kind, module=table.module, table=table.name, key=key,
            path=path, pin=pin, actual="<%s: %s>" % (type(error).__name__, error),
            reason="the pinned file could not be hashed",
        ), []
    if table.kind == "git-blob" and actual is None:
        return path, PinFailure(
            kind=table.kind, module=table.module, table=table.name, key=key,
            path=path, pin=pin, actual="<not present in HEAD>",
            reason="this table pins the git blob SHA-1 of HEAD:<path>; the "
                   "file must be committed and present in HEAD",
        ), []
    if table.kind == "sha256+bytes":
        assert isinstance(actual, tuple)
        digest, count = actual
        if digest != pin[0]:
            return path, PinFailure(
                kind=table.kind, module=table.module, table=table.name, key=key,
                path=path, pin=pin, actual=actual, reason=_reason(table.kind),
            ), []
        if count != pin[1]:
            return path, PinFailure(
                kind=table.kind, module=table.module, table=table.name, key=key,
                path=path, pin=pin, actual=actual,
                reason="the pinned byte count does not match the file on disk",
            ), []
        return path, None, candidates
    if actual != pin:
        return path, PinFailure(
            kind=table.kind, module=table.module, table=table.name, key=key,
            path=path, pin=pin, actual=actual, reason=_reason(table.kind),
        ), []
    return path, None, candidates


# --------------------------------------------------------------------------
# audit
# --------------------------------------------------------------------------

def _family(kind: str) -> str:
    if kind.startswith("projection:"):
        return kind
    if kind in ("sha256", "sha256+bytes"):
        return "sha256"
    return kind


def _documented_divergence(source: str, path: str, family: str) -> bool:
    return any(
        match.group(1) == path and match.group(2) == family
        for match in _DIVERGENCE.finditer(source)
    )


@functools.lru_cache(maxsize=1)
def _scan() -> Audit:
    tables, unrecognised = _discover()
    audit = Audit(tables=tables, unrecognised=list(unrecognised))
    cross: dict[tuple[str, str], dict[str, tuple[str, object]]] = {}

    for table in tables:
        for key, pin in table.entries:
            path, failure, candidates = _evaluate(table, key, pin)
            if failure is not None:
                audit.failures.append(failure)
                continue
            assert path is not None
            digest = pin[0] if isinstance(pin, tuple) else pin
            cross.setdefault((path, _family(table.kind)), {})[
                "%s:%s" % (table.module, table.name)
            ] = (table.module, digest)
            audit.records.append((path, _family(table.kind), table.module, digest))

    sources = {table.module: table.source for table in tables}
    for (path, family), holders in sorted(cross.items()):
        if len({digest for _, digest in holders.values()}) <= 1:
            continue
        documented = any(
            _documented_divergence(sources.get(module, ""), path, family)
            for module, _ in holders.values()
        )
        if documented:
            continue
        audit.failures.append(PinFailure(
            kind=family, module=", ".join(sorted(holders)),
            table="cross-table", key=path, path=path,
            pin=sorted((name, digest) for name, (_, digest) in holders.items()),
            actual="tables disagree: %s" % ", ".join(
                "%s=%s" % (name, digest)
                for name, (_, digest) in sorted(holders.items())
            ),
            reason=(
                "two tables pin the same file with different %s values; add "
                "'# pin-kind-contract: allow-divergence %s %s <reason>' only "
                "for a documented, reviewed difference" % (family, path, family)
            ),
        ))
    return audit


# --------------------------------------------------------------------------
# tests
# --------------------------------------------------------------------------

class PinKindContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit = _scan()

    def test_every_discovered_table_is_recognised(self) -> None:
        if self.audit.unrecognised:
            self.fail(
                "PIN_KIND_UNRECOGNISED_TABLE\n  "
                + "\n  ".join(self.audit.unrecognised)
                + "\nEvery path-keyed digest table must be classified; add its "
                "kind to tests/test_c100_pin_kind_contract.py rather than "
                "letting it pass by omission."
            )
        self.assertTrue(self.audit.tables, "no pin tables were discovered")

    def test_every_pin_is_computed_by_its_own_tables_function(self) -> None:
        failures = [f for f in self.audit.failures if f.table != "cross-table"]
        if failures:
            self.fail("\n\n".join(f.text() for f in failures))

    def test_every_pinned_file_exists(self) -> None:
        missing = [
            f for f in self.audit.failures
            if f.actual == "<file does not exist>"
        ]
        if missing:
            self.fail("\n\n".join(f.text() for f in missing))

    def test_protected_files_byte_counts_match_disk(self) -> None:
        problems = [
            f for f in self.audit.failures
            if f.kind == "sha256+bytes" and "byte count" in f.reason
        ]
        if problems:
            self.fail("\n\n".join(f.text() for f in problems))

    def test_no_two_tables_disagree_without_a_documented_reason(self) -> None:
        problems = [f for f in self.audit.failures if f.table == "cross-table"]
        if problems:
            self.fail("\n\n".join(f.text() for f in problems))

    def test_all_five_pin_kinds_remain_covered(self) -> None:
        kinds = {table.kind for table in self.audit.tables}
        projections, missing = {kind for kind in kinds if kind.startswith("projection:")}, []
        if not projections:
            missing.append("projection sha256")
        if len(projections) < 2:
            missing.append("a second (rendered-half) projection")
        for kind, label in (
            ("sha256", "raw sha256"),
            ("git-blob", "git blob SHA-1"),
            ("sha256+bytes", "raw sha256 + byte count"),
        ):
            if kind not in kinds:
                missing.append(label)
        if missing:
            self.fail(
                "PIN_KIND_COVERAGE_GAP: discovery found no table for %s; the "
                "contract would pass by omission. Discovered kinds: %s"
                % (", ".join(missing), sorted(kinds))
            )

    # ---- negative controls: prove the classifier fails closed -------------

    def test_classifier_rejects_unknown_digest_length_by_name(self) -> None:
        tree = ast.parse(
            'SOMETHING = {\n'
            '    "prototype/classic/Main.qml": "%s",\n'
            '}\n' % ("0" * 32)
        )
        _, basenames = _tracked()
        problems: list[str] = []
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.Assign))
        table = _classify_assignment(tree, node, "synthetic/unknown.py",
                                     basenames, problems)
        self.assertIsNone(table)
        self.assertTrue(problems)
        self.assertIn("SOMETHING", problems[0])

    def test_classifier_rejects_mixed_shape_table_by_name(self) -> None:
        tree = ast.parse(
            'MIXED = {\n'
            '    "prototype/classic/Main.qml": "%s",\n'
            '    "prototype/classic/Theme.qml": "%s",\n'
            '}\n' % ("0" * 64, "1" * 40)
        )
        _, basenames = _tracked()
        problems: list[str] = []
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.Assign))
        table = _classify_assignment(tree, node, "synthetic/mixed.py",
                                     basenames, problems)
        self.assertIsNone(table)
        self.assertTrue(problems)
        self.assertIn("MIXED", problems[0])

    def test_raw_hash_in_a_projection_table_fails_with_both_values(self) -> None:
        base = next(
            table for table in self.audit.tables
            if table.kind.startswith("projection:")
        )
        key, pin = base.entries[0]
        path = _candidates(key)[0]
        raw = hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
        self.assertNotEqual(raw, pin, "fixture no longer distinguishes kinds")
        _, failure, _ = _evaluate(base, key, raw)
        self.assertIsNotNone(failure)
        assert failure is not None
        text = failure.text()
        self.assertIn(base.name, text)
        self.assertIn(path, text)
        self.assertIn(raw, text)
        self.assertIn(pin, text)
        self.assertIn(base.kind, text)


if __name__ == "__main__":
    unittest.main()
