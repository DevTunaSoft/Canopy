#!/usr/bin/env python3
"""Decide the order in which a set of pull requests can be merged, and say why.

The train admits pull requests by green checks alone.  A green pull request can
still be unmergeable *next*: it moves a pin (``MERGED_SHA256``, a projection or
a protected-asset digest), the merge lands new bytes, and the following pull
request's pin then correctly reports drift.  Each wrong order costs a full CI
cycle, and a stacked child cannot merge at all before its parent.

This tool answers one question only: given a set of pull requests, what is an
executable order, and what has to happen between the merges?  It reads:

* the pull request's base, head, state and changed files from GitHub (or a
  fixture file), and its base again from the local refs, so "base is the trunk"
  is a fact and not a body claim;
* the pin tables in the tree under test, by parsing the table literals, so
  "moves ``MERGED_SHA256``" is an intersection of the diff with the pinned
  paths and never a reading of the pull request body;
* whether two branches really conflict, with ``git merge-tree``, when both
  heads are present locally.

It then emits steps that are exactly one of ``SYNC``, ``MERGE #n`` or
``REFRESH <pin>`` and a table with ``pr | base | pins moved | position in
order | blocker``, followed by ``PLAN OK`` or ``PLAN BLOCKED: <reason>``.

It is a planner.  It never merges, never pushes, never rebases, and never
rewrites a pin: ``--apply`` is refused on purpose.  Dry run is the only mode.

Exit codes
    0  a full plan exists (``PLAN OK``)
    1  at least one input pull request cannot be placed (``PLAN BLOCKED``)
    2  the plan could not be computed: missing pin table, unreadable input,
       stack cycle, or an attempt to apply

Usage
    python tools/qa/merge_plan.py 1079 1099 1104 --json
    python tools/qa/merge_plan.py --fixture tests/fixtures/merge_plan_queue.json
"""
from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

TRUNK_DEFAULT = "integration/canopy-plasma6-20261127"

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_ERROR = 2

SYNC = "SYNC"
MERGE = "MERGE"
REFRESH = "REFRESH"

BLOCKER_NONE = "-"


class PlanError(RuntimeError):
    """The plan cannot be computed; fail closed instead of guessing."""


# ---------------------------------------------------------------------------
# Pin tables
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PinSpec:
    """Where one pin table lives and how its keys name a file.

    ``root`` is set for tables keyed by a bare basename (the five Classic QML
    panels); the pinned path is ``root/name``.  ``scope`` is set for a dict
    literal that lives inside one test method instead of at module level.
    """

    key: str
    module: str
    kind: str
    root: str = ""
    scope: str = ""


PIN_SPECS: tuple[PinSpec, ...] = (
    PinSpec("MERGED_SHA256", "tests/test_native_display_response.py", "file_sha256"),
    PinSpec("BASE_VISUAL_PROJECTION_SHA256", "tests/test_classic_status_a11y.py",
            "visual_projection", root="prototype/classic"),
    PinSpec("RENDERED_VISUAL_SHA256",
            "tests/test_nd041_native_settings_controls_wiring.py",
            "rendered_visual", root="prototype/classic"),
    PinSpec("pinned", "tests/test_classic_qt_source.py", "git_blob_sha1",
            scope="test_restored_geometry_leaves_approved_visual_blobs_unchanged"),
    PinSpec("PROTECTED_FILES", "tools/protected_asset_guard.py", "protected_asset"),
)

MANIFEST_PATH = "prototype/classic/assets/approved/manifest.json"


@dataclass(frozen=True)
class PinTable:
    key: str
    module: str
    kind: str
    paths: tuple[str, ...]

    def to_json(self) -> dict:
        return {"key": self.key, "module": self.module, "kind": self.kind,
                "paths": list(self.paths)}


def _string_keys(node: ast.AST) -> tuple[str, ...] | None:
    """Keys of a dict literal whose keys are all string constants."""
    if not isinstance(node, ast.Dict):
        return None
    keys: list[str] = []
    for key in node.keys:
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
            return None
        keys.append(key.value)
    return tuple(keys)


def _find_dict_keys(source: str, key: str, scope: str = "") -> tuple[str, ...]:
    """Locate ``key = {...}`` (module level, or inside ``scope``) and read keys.

    Only the dict literal assigned to the name counts, so an "Old pin:" comment
    or a neighbouring scalar digest can never be mistaken for a live entry.
    """
    tree = ast.parse(source)

    def assigned_keys(body: Sequence[ast.stmt]) -> tuple[str, ...] | None:
        for node in body:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            else:
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id == key:
                    keys = _string_keys(node.value)
                    if keys is not None:
                        return keys
        return None

    if scope:
        for node in ast.walk(tree):
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == scope):
                found = assigned_keys(node.body)
                if found is not None:
                    return found
        raise PlanError(f"pin table {key} not found inside {scope}()")

    found = assigned_keys(tree.body)
    if found is None:
        raise PlanError(f"pin table {key} not found at module scope")
    return found


def _manifest_paths(source: str) -> tuple[str, ...]:
    data = json.loads(source)
    base = MANIFEST_PATH.rsplit("/", 1)[0]
    paths: list[str] = []
    for entry in list(data.get("icons", [])) + [data.get("wallpaper")]:
        if not isinstance(entry, Mapping):
            continue
        rel = entry.get("path")
        if isinstance(rel, str) and rel:
            paths.append(rel if rel.startswith(base + "/") else f"{base}/{rel}")
    if not paths:
        raise PlanError(f"{MANIFEST_PATH} lists no pinned assets")
    return tuple(paths)


@dataclass(frozen=True)
class PinIndex:
    """Every pin table in the tree under test, with its pinned paths."""

    tables: tuple[PinTable, ...]

    @classmethod
    def load(cls, read: Callable[[str], str],
             specs: Sequence[PinSpec] = PIN_SPECS) -> "PinIndex":
        tables: list[PinTable] = []
        for spec in specs:
            try:
                source = read(spec.module)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise PlanError(f"cannot read pin module {spec.module}: {exc}") from exc
            names = _find_dict_keys(source, spec.key, spec.scope)
            paths = tuple(
                f"{spec.root}/{name}" if spec.root and "/" not in name else name
                for name in names
            )
            tables.append(PinTable(spec.key, spec.module, spec.kind, paths))
        try:
            manifest = _manifest_paths(read(MANIFEST_PATH))
        except (OSError, subprocess.CalledProcessError) as exc:
            raise PlanError(f"cannot read {MANIFEST_PATH}: {exc}") from exc
        tables.append(PinTable("manifest", MANIFEST_PATH, "manifest_asset", manifest))
        return cls(tuple(tables))

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(sorted({path for table in self.tables for path in table.paths}))

    def tables_for(self, path: str) -> tuple[PinTable, ...]:
        return tuple(table for table in self.tables if path in table.paths)

    def module_for(self, key: str) -> str:
        for table in self.tables:
            if table.key == key:
                return table.module
        raise PlanError(f"unknown pin table {key}")

    def key_for_path(self, path: str) -> str | None:
        for table in self.tables:
            if path in table.paths:
                return table.key
        return None


def reader_from_disk(root: Path) -> Callable[[str], str]:
    def read(rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")
    return read


def reader_from_git(repo: Path, rev: str) -> Callable[[str], str]:
    def read(rel: str) -> str:
        out = subprocess.run(
            ["git", "-C", str(repo), "show", f"{rev}:{rel}"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        return out.stdout
    return read


def rev_parse(repo: Path, ref: str) -> str:
    """The commit a ref points at, or "" when it is not present locally."""
    out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "-q", ref],
                         capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else ""


# ---------------------------------------------------------------------------
# Pull requests
# ---------------------------------------------------------------------------

@dataclass
class PullRequest:
    number: int
    base: str
    head: str
    title: str = ""
    head_oid: str = ""
    merge_state: str = "UNKNOWN"
    files: tuple[str, ...] = ()
    draft: bool = False
    pins: tuple[str, ...] = ()
    pinned_files: tuple[str, ...] = ()
    parent: int | None = None
    contains: tuple[int, ...] = ()
    blocker: str | None = None
    position: int | None = None
    deferred_after: str | None = None

    def annotate(self, pins: PinIndex) -> "PullRequest":
        moved: dict[str, list[str]] = {}
        for path in self.files:
            for table in pins.tables_for(path):
                moved.setdefault(table.key, []).append(path)
        self.pins = tuple(sorted(moved))
        self.pinned_files = tuple(
            sorted({path for paths in moved.values() for path in paths}))
        return self

    def to_json(self) -> dict:
        return {
            "number": self.number,
            "title": self.title,
            "base": self.base,
            "head": self.head,
            "head_oid": self.head_oid,
            "merge_state": self.merge_state,
            "draft": self.draft,
            "pins": list(self.pins),
            "pinned_files": list(self.pinned_files),
            "parent": self.parent,
            "contains": list(self.contains),
            "position": self.position,
            "blocker": self.blocker,
            "deferred_after": self.deferred_after,
        }


def from_mapping(row: Mapping) -> PullRequest:
    """One pull request from a fixture or a ``gh`` JSON payload."""
    files = row.get("files") or ()
    paths: list[str] = []
    for entry in files:
        if isinstance(entry, str):
            paths.append(entry)
        elif isinstance(entry, Mapping) and entry.get("path"):
            paths.append(str(entry["path"]))
    return PullRequest(
        number=int(row["number"]),
        base=str(row.get("baseRefName") or row.get("base") or ""),
        head=str(row.get("headRefName") or row.get("head") or ""),
        title=str(row.get("title") or ""),
        head_oid=str(row.get("headRefOid") or row.get("head_oid") or ""),
        merge_state=str(row.get("mergeStateStatus") or row.get("merge_state") or "UNKNOWN"),
        files=tuple(paths),
        draft=bool(row.get("isDraft") or row.get("draft") or False),
    )


class FixtureProvider:
    """Read the queue from a JSON file instead of GitHub.

    Shape::

        {"trunk": "integration/...",
         "pull_requests": [{"number": 1, "base": "...", "head": "...",
                            "files": ["a.cpp"], "merge_state": "CLEAN"}],
         "conflicts": [{"a": 1, "b": 2, "paths": ["a.cpp"]}]}

    Nothing here talks to a network or to git, so a test can describe the
    pathological queue exactly.
    """

    def __init__(self, data: Mapping):
        self.trunk = str(data.get("trunk") or TRUNK_DEFAULT)
        self.rows = [from_mapping(row) for row in data.get("pull_requests", [])]
        self._conflicts: dict[tuple[int, int], frozenset[str]] = {}
        for item in data.get("conflicts", []):
            key = (int(item["a"]), int(item["b"]))
            self._conflicts[key] = frozenset(item.get("paths", ()))
        self._sync: dict[int, frozenset[str]] = {
            int(item["pr"]): frozenset(item.get("paths", ()))
            for item in data.get("sync_conflicts", [])
        }
        self._behind = {int(number) for number in data.get("behind", [])}

    def pull(self, number: int) -> PullRequest:
        for row in self.rows:
            if row.number == number:
                return replace(row)
        raise PlanError(f"pull request #{number} is not in the fixture")

    def conflicts(self, a: PullRequest, b: PullRequest) -> frozenset[str]:
        return (self._conflicts.get((a.number, b.number))
                or self._conflicts.get((b.number, a.number))
                or frozenset())

    def sync_conflicts(self, pr: PullRequest) -> frozenset[str]:
        return frozenset(self._sync.get(pr.number, ()))

    def needs_sync(self, pr: PullRequest) -> bool:
        if pr.number in self._behind:
            return True
        return pr.merge_state == "BEHIND"


class GitHubProvider:
    """One ``gh pr view`` per pull request; no other network call is made."""

    FIELDS = ("number,title,baseRefName,headRefName,headRefOid,mergeStateStatus,"
              "files,isDraft")

    def __init__(self, repo: Path, trunk: str):
        self.repo = repo
        self.trunk = trunk
        self._cache: dict[int, PullRequest] = {}

    def pull(self, number: int) -> PullRequest:
        if number in self._cache:
            return self._cache[number]
        out = subprocess.run(
            ["gh", "pr", "view", str(number), "--json", self.FIELDS],
            cwd=str(self.repo), capture_output=True, text=True, encoding="utf-8",
        )
        if out.returncode != 0:
            raise PlanError(f"gh pr view {number} failed: {out.stderr.strip()}")
        row = from_mapping(json.loads(out.stdout))
        if not row.base or not row.head:
            raise PlanError(f"gh pr view {number} returned no base/head")
        self._cache[number] = row
        return row

    def _ref(self, pr: PullRequest) -> str | None:
        for candidate in (f"refs/remotes/origin/{pr.head}", pr.head_oid):
            if not candidate:
                continue
            ok = subprocess.run(["git", "-C", str(self.repo), "rev-parse",
                                 "--verify", "-q", candidate],
                                capture_output=True, text=True)
            if ok.returncode == 0 and ok.stdout.strip():
                return candidate
        return None

    def conflicts(self, a: PullRequest, b: PullRequest) -> frozenset[str]:
        """Paths that a real merge of the two heads conflicts on."""
        ref_a, ref_b = self._ref(a), self._ref(b)
        if not ref_a or not ref_b:
            return frozenset()  # not local: the file-level rule still applies
        out = subprocess.run(
            ["git", "-C", str(self.repo), "merge-tree", "--write-tree", "--messages",
             ref_a, ref_b],
            capture_output=True, text=True, encoding="utf-8",
        )
        paths = set()
        for line in out.stdout.splitlines():
            if line.startswith("CONFLICT") and " in " in line:
                paths.add(line.split(" in ", 1)[1].strip())
        return frozenset(paths)

    def ancestor(self, a: PullRequest, b: PullRequest) -> bool:
        """True when ``a``'s commits are already contained in ``b``'s head."""
        ref_a, ref_b = self._ref(a), self._ref(b)
        if not ref_a or not ref_b:
            return False
        out = subprocess.run(
            ["git", "-C", str(self.repo), "merge-base", "--is-ancestor", ref_a, ref_b],
            capture_output=True, text=True,
        )
        return out.returncode == 0

    def _trunk_ref(self) -> str | None:
        for candidate in (f"refs/remotes/origin/{self.trunk}", self.trunk):
            if subprocess.run(["git", "-C", str(self.repo), "rev-parse", "--verify",
                               "-q", candidate], capture_output=True,
                              text=True).returncode == 0:
                return candidate
        return None

    def needs_sync(self, pr: PullRequest) -> bool:
        """True when the branch does not already contain the trunk tip.

        ``gh`` reports ``mergeStateStatus`` asynchronously and returns UNKNOWN
        while it recomputes, so this is decided from the local refs instead.
        """
        head, trunk = self._ref(pr), self._trunk_ref()
        if not head or not trunk:
            return pr.merge_state == "BEHIND"
        base = subprocess.run(["git", "-C", str(self.repo), "merge-base", trunk, head],
                              capture_output=True, text=True).stdout.strip()
        tip = subprocess.run(["git", "-C", str(self.repo), "rev-parse", trunk],
                             capture_output=True, text=True).stdout.strip()
        return bool(base) and base != tip

    def sync_conflicts(self, pr: PullRequest) -> frozenset[str]:
        """Paths that merging the current trunk into this branch conflicts on."""
        head, trunk = self._ref(pr), self._trunk_ref()
        if not head or not trunk:
            return frozenset()
        out = subprocess.run(
            ["git", "-C", str(self.repo), "merge-tree", "--write-tree", "--messages",
             trunk, head],
            capture_output=True, text=True, encoding="utf-8",
        )
        paths = set()
        for line in out.stdout.splitlines():
            if line.startswith("CONFLICT") and " in " in line:
                paths.add(line.split(" in ", 1)[1].strip())
        return frozenset(paths)


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Step:
    index: int
    action: str
    pr: int | None = None
    pin: str | None = None
    file: str | None = None
    note: str = ""

    def render(self) -> str:
        if self.action == SYNC:
            text = f"SYNC #{self.pr}"
        elif self.action == MERGE:
            text = f"MERGE #{self.pr}"
        else:
            text = f"REFRESH {self.pin} -> {self.file}"
        if self.note:
            text = f"{text}  ({self.note})"
        return f"{self.index:>2}. {text}"

    def to_json(self) -> dict:
        return {"step": self.index, "action": self.action, "pr": self.pr,
                "pin": self.pin, "file": self.file, "note": self.note}


@dataclass
class Plan:
    trunk: str
    prs: list[PullRequest]
    steps: list[Step] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    pins: PinIndex | None = None
    trunk_tip: str = ""

    @property
    def blocked(self) -> bool:
        return bool(self.reasons)

    def merge_step(self, number: int) -> int | None:
        for step in self.steps:
            if step.action == MERGE and step.pr == number:
                return step.index
        return None

    def rows(self) -> list[list[str]]:
        rows = []
        for pr in sorted(self.prs, key=lambda p: p.number):
            rows.append([
                f"#{pr.number}",
                pr.base,
                ", ".join(pr.pins) if pr.pins else "-",
                str(pr.position) if pr.position else "-",
                pr.blocker or BLOCKER_NONE,
            ])
        return rows

    def table(self) -> str:
        header = ["pr", "base", "pins moved", "position in order", "blocker"]
        rows = [header] + self.rows()
        widths = [max(len(row[i]) for row in rows) for i in range(5)]
        lines = [" | ".join(cell.ljust(widths[i]) for i, cell in enumerate(rows[0])),
                 "-+-".join("-" * width for width in widths)]
        for row in rows[1:]:
            lines.append(" | ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)))
        return "\n".join(lines)

    def verdict(self) -> str:
        if not self.blocked:
            return "PLAN OK"
        return "PLAN BLOCKED: " + "; ".join(self.reasons)

    def render(self) -> str:
        head = f"Canopy merge plan — trunk {self.trunk}"
        if self.trunk_tip:
            head += f" @ {self.trunk_tip[:8]}"
        out = [
            head,
            f"queue: {len(self.prs)} pull request(s) — "
            + ", ".join(f"#{p.number}" for p in sorted(self.prs, key=lambda p: p.number)),
            "",
        ]
        out.extend(step.render() for step in self.steps)
        if not self.steps:
            out.append("(no executable step: nothing in the queue can be placed)")
        out.extend(["", self.table()])
        if self.notes:
            out.append("")
            out.extend(f"note: {note}" for note in self.notes)
        out.extend(["", self.verdict()])
        return "\n".join(out)

    def to_json(self) -> dict:
        return {
            "trunk": self.trunk,
            "trunk_tip": self.trunk_tip,
            "verdict": self.verdict(),
            "blocked": self.blocked,
            "reasons": list(self.reasons),
            "notes": list(self.notes),
            "pin_tables": [table.to_json() for table in (self.pins.tables if self.pins else ())],
            "steps": [step.to_json() for step in self.steps],
            "pull_requests": [pr.to_json() for pr in sorted(self.prs, key=lambda p: p.number)],
        }


def _resolve_parents(prs: Sequence[PullRequest], trunk: str) -> None:
    by_head = {pr.head: pr for pr in prs}
    for pr in prs:
        pr.parent = None
        pr.blocker = None
        pr.position = None
        if pr.base == trunk:
            continue
        parent = by_head.get(pr.base)
        if parent is None or parent.number == pr.number:
            pr.blocker = (
                f"base '{pr.base}' is not the trunk and its parent is not in the input"
            )
            continue
        pr.parent = parent.number


def _toposort(prs: Sequence[PullRequest]) -> list[PullRequest]:
    """Parents before children; the input order breaks every tie."""
    rank = {pr.number: i for i, pr in enumerate(prs)}
    by_number = {pr.number: pr for pr in prs}
    order: list[PullRequest] = []
    state: dict[int, int] = {}

    def visit(pr: PullRequest, trail: tuple[int, ...]) -> None:
        mark = state.get(pr.number, 0)
        if mark == 2:
            return
        if mark == 1:
            cycle = " -> ".join("#%d" % n for n in trail + (pr.number,))
            raise PlanError(f"stack cycle: {cycle}")
        state[pr.number] = 1
        if pr.parent is not None and pr.parent in by_number:
            visit(by_number[pr.parent], trail + (pr.number,))
        state[pr.number] = 2
        order.append(pr)

    for pr in sorted(prs, key=lambda p: rank[p.number]):
        visit(pr, ())
    return order


def build_plan(trunk: str, prs: Sequence[PullRequest], pins: PinIndex,
               conflicts: Callable[[PullRequest, PullRequest], Iterable[str]] | None = None,
               contains: Callable[[PullRequest, PullRequest], bool] | None = None,
               sync_conflicts: Callable[[PullRequest], Iterable[str]] | None = None,
               needs_sync: Callable[[PullRequest], bool] | None = None,
               order_override: Sequence[int] | None = None) -> Plan:
    """Order ``prs``; never touch a branch, a pin or a merge button.

    Blocked pull requests are reported, not dropped: the table names every
    input so an absent one is visible.
    """
    numbers = [pr.number for pr in prs]
    if len(set(numbers)) != len(numbers):
        raise PlanError(f"duplicate pull request in the input: {numbers}")

    for pr in prs:
        pr.annotate(pins)
    _resolve_parents(prs, trunk)

    plan = Plan(trunk=trunk, prs=list(prs), pins=pins)
    pin_modules = {table.module for table in pins.tables}

    # Syncing the trunk into the branch must itself be possible.  A conflict in
    # a content file blocks the branch; a conflict confined to a pin table is
    # the ordinary stale-digest case and the SYNC resolves it.
    if sync_conflicts is not None:
        for pr in prs:
            if pr.blocker is not None:
                continue
            paths = set(sync_conflicts(pr))
            content = sorted(paths - pin_modules)
            if content:
                pr.blocker = (f"merging the trunk into the branch conflicts on "
                              f"{', '.join(content)}; resolve before planning")
            elif paths:
                plan.notes.append(
                    f"#{pr.number} SYNC conflicts in the pin table only "
                    f"({', '.join(sorted(paths))}): take the trunk digest there, "
                    f"and the REFRESH after the merge recomputes it")

    plannable = [pr for pr in prs if pr.blocker is None]

    if order_override is not None:
        by_number = {pr.number: pr for pr in prs}
        ordered = [by_number[n] for n in order_override]
    else:
        ordered = _toposort(plannable)

    # A child of a pull request that could not be placed cannot be placed.
    placed = {pr.number for pr in ordered}
    changed = True
    while changed:
        changed = False
        for pr in prs:
            if pr.blocker or pr.parent is None or pr.number not in placed:
                continue
            if pr.parent not in placed:
                pr.blocker = f"parent #{pr.parent} is not in the executable plan"
                ordered = [item for item in ordered if item.number != pr.number]
                placed.discard(pr.number)
                changed = True

    if contains is not None:
        for pr in ordered:
            inner = tuple(sorted(other.number for other in ordered
                                 if other.number != pr.number and contains(other, pr)))
            pr.contains = inner
            if inner:
                plan.notes.append(
                    f"#{pr.number} already contains the commits of "
                    + ", ".join(f"#{n}" for n in inner)
                    + "; merge them first or its diff is counted twice"
                )

    # Same pin *and* a real content conflict in the same pinned file: the
    # later branch cannot move that pin at all until it is rebased, so it is
    # deferred rather than ordered.  A conflict that is confined to the pin
    # *table* is routine (both branches edit the same digest): the SYNC and
    # REFRESH steps below are what resolve it, so it never defers a branch.
    accepted: list[PullRequest] = []
    owners: dict[str, list[PullRequest]] = {}
    for pr in ordered:
        clash: tuple[PullRequest, str] | None = None
        for path in pr.pinned_files:
            for owner in owners.get(path, ()):
                if conflicts is None:
                    continue
                real = set(conflicts(owner, pr)) - pin_modules
                if path in real:
                    clash = (owner, path)
                    break
            if clash is not None:
                break
        if clash is not None:
            owner, path = clash
            pr.blocker = (f"conflicts with #{owner.number} on {path}; "
                          f"deferred until it is rebased")
            pr.deferred_after = pins.key_for_path(path)
            placed.discard(pr.number)
            continue
        for path in pr.pinned_files:
            owners.setdefault(path, []).append(pr)
        accepted.append(pr)

    # Anything that depended on a deferred pull request goes with it.
    changed = True
    while changed:
        changed = False
        for pr in list(accepted):
            if pr.parent is not None and pr.parent not in placed:
                pr.blocker = f"parent #{pr.parent} was deferred"
                accepted.remove(pr)
                placed.discard(pr.number)
                changed = True

    steps: list[Step] = []
    merged_any = False
    for pr in accepted:
        sync = needs_sync(pr) if needs_sync is not None else pr.merge_state == "BEHIND"
        if merged_any or sync:
            if pr.parent is not None:
                note = f"retarget base {pr.base} -> {trunk}, then merge trunk into the branch"
            else:
                note = f"merge {trunk} into the branch; drop stale pin hunks"
            steps.append(Step(len(steps) + 1, SYNC, pr=pr.number, note=note))
        steps.append(Step(len(steps) + 1, MERGE, pr=pr.number))
        pr.position = len(steps)
        for key in pr.pins:
            steps.append(Step(len(steps) + 1, REFRESH, pr=pr.number, pin=key,
                              file=pins.module_for(key),
                              note=f"recompute for the merged bytes; "
                                   f"one commit, pin only"))
        merged_any = True

    for pr in prs:
        if pr.blocker:
            plan.reasons.append(f"#{pr.number} {pr.blocker}")
        if pr.merge_state == "DIRTY" and sync_conflicts is None:
            plan.notes.append(
                f"#{pr.number} mergeState=DIRTY: it conflicts with its base now; "
                f"the SYNC step is the rebase, not a retry"
            )

    for key in sorted({pin for pr in accepted for pin in pr.pins}):
        movers = [pr.number for pr in accepted if key in pr.pins]
        if len(movers) > 1:
            plan.notes.append(
                f"{key} is moved by {', '.join('#%d' % n for n in movers)}: "
                f"each merge is followed by its own REFRESH, so exactly one is "
                f"ready at a time"
            )

    plan.steps = steps
    return plan


# ---------------------------------------------------------------------------
# Checking a plan
# ---------------------------------------------------------------------------

def validate_plan(plan: Plan) -> list[str]:
    """Independent invariants a plan must satisfy to be executable.

    This does not trust the planner: it reads the emitted steps.  A reversed
    stack or a missing ``REFRESH`` fails here even though the planner built it.
    """
    problems: list[str] = []
    merges = [step for step in plan.steps if step.action == MERGE]
    merged = [step.pr for step in merges]
    if len(merged) != len(set(merged)):
        problems.append("a pull request is merged twice")
    by_number = {pr.number: pr for pr in plan.prs}
    for number in merged:
        pr = by_number.get(number)
        if pr is not None and pr.blocker:
            problems.append(f"#{number} is blocked but appears as a MERGE step")
    positions = {step.pr: step.index for step in merges}
    for pr in plan.prs:
        if pr.parent is not None and pr.number in positions and pr.parent in positions:
            if positions[pr.parent] > positions[pr.number]:
                problems.append(
                    f"child #{pr.number} merges before parent #{pr.parent}")
    # Every pin move must be followed by its refresh before the next merge that
    # moves the same pin, and after the last one so the trunk itself is green.
    for key in {pin for pr in plan.prs for pin in pr.pins}:
        movers = sorted((pr for pr in plan.prs if key in pr.pins and pr.number in positions),
                        key=lambda pr: positions[pr.number])
        for first, second in zip(movers, movers[1:]):
            a, b = positions[first.number], positions[second.number]
            between = [s for s in plan.steps if a < s.index < b]
            if not any(s.action == REFRESH and s.pin == key for s in between):
                problems.append(
                    f"no REFRESH {key} between MERGE #{first.number} and "
                    f"MERGE #{second.number}")
        if movers:
            last = positions[movers[-1].number]
            if not any(s.action == REFRESH and s.pin == key and s.index > last
                       for s in plan.steps):
                problems.append(f"no REFRESH {key} after the last merge that moves it")
    for step in plan.steps:
        if step.action == MERGE:
            earlier = [s for s in plan.steps if s.index < step.index
                       and s.action == MERGE]
            if earlier:
                prev = max(s.index for s in earlier)
                if not any(s.action == SYNC and s.pr == step.pr and s.index > prev
                           for s in plan.steps):
                    problems.append(f"#{step.pr} merges without a SYNC after the "
                                    f"previous merge")
    return problems


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="merge_plan",
        description="Order pull requests so each pin-moving merge has its refresh "
                    "in the right place. Read-only: it never merges.",
    )
    parser.add_argument("prs", nargs="*", type=int, metavar="PR",
                        help="pull request numbers to order")
    parser.add_argument("--trunk", default=TRUNK_DEFAULT)
    parser.add_argument("--repo", default=".", help="repository root (default: cwd)")
    parser.add_argument("--tree", default=None,
                        help="read pin tables from this revision instead of the "
                             "working tree")
    parser.add_argument("--fixture", default=None,
                        help="read the queue from a JSON fixture instead of gh")
    parser.add_argument("--json", action="store_true", help="machine-readable plan")
    parser.add_argument("--no-conflict-check", action="store_true",
                        help="skip git merge-tree (file-level rule only)")
    parser.add_argument("--apply", action="store_true",
                        help="refused: the train merges, this tool only orders")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.apply:
        sys.stderr.write(
            "merge_plan never merges, rebases or rewrites a pin: --apply is "
            "refused. Hand the printed plan to the train.\n")
        return EXIT_ERROR

    repo = Path(args.repo).resolve()
    try:
        if args.fixture:
            try:
                with open(args.fixture, encoding="utf-8") as handle:
                    provider = FixtureProvider(json.load(handle))
            except (OSError, ValueError) as exc:
                raise PlanError(f"cannot read fixture {args.fixture}: {exc}") from exc
            if not args.prs:
                args.prs = [row.number for row in provider.rows]
        else:
            if not args.prs:
                raise PlanError("name at least one pull request, or --fixture")
            provider = GitHubProvider(repo, args.trunk)

        read = (reader_from_git(repo, args.tree) if args.tree
                else reader_from_disk(repo))
        pins = PinIndex.load(read)
        prs = [provider.pull(number) for number in args.prs]

        conflicts = None if args.no_conflict_check else provider.conflicts
        contains = getattr(provider, "ancestor", None)
        sync_conflicts = (None if args.no_conflict_check
                          else getattr(provider, "sync_conflicts", None))
        needs_sync = (None if args.no_conflict_check
                      else getattr(provider, "needs_sync", None))
        plan = build_plan(provider.trunk, prs, pins, conflicts=conflicts,
                          contains=contains, sync_conflicts=sync_conflicts,
                          needs_sync=needs_sync)
        plan.trunk_tip = (rev_parse(repo, f"refs/remotes/origin/{provider.trunk}")
                          or rev_parse(repo, provider.trunk))
    except PlanError as exc:
        sys.stderr.write(f"merge_plan: {exc}\n")
        return EXIT_ERROR

    problems = validate_plan(plan)
    if problems:
        plan.reasons.extend(problems)

    print(json.dumps(plan.to_json(), indent=2) if args.json else plan.render())
    return EXIT_BLOCKED if plan.blocked else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
