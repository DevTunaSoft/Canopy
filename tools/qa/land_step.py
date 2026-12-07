#!/usr/bin/env python3
"""Execute exactly one step of a ``merge_plan``, and refuse a stale one.

``tools/qa/merge_plan.py`` decides the order.  It prints ``SYNC``, ``MERGE`` and
``REFRESH`` steps and it never executes one, so a person does it by hand — and
by hand, two mistakes happen: a pin is refreshed from a tree that is not the
merged trunk, and a pin-table conflict is resolved by keeping the branch side,
which rewinds the pin to pre-arbitration bytes.

This tool performs one numbered step of that plan and nothing else:

``SYNC #n``
    Retarget the pull request to the trunk, merge the trunk into the branch,
    resolve a conflict **only** when it is confined to a pin table — and there
    the trunk's recorded digest wins, never the branch's.
``MERGE #n``
    The GitHub merge, after checking the exact head SHA, every required check
    and ``mergeStateStatus``.  ``--apply`` also needs ``--i-mean-it``.
``REFRESH <pin>``
    Recompute the pin table from the merged working tree with the derivation
    function the owning module itself uses, and commit that file alone.

Refusals, in order of application (each has its own exit code and message):

==========================================  ====  =============================
condition                                    exit  message begins
==========================================  ====  =============================
no such step / step belongs to another PR      2  ``REFUSED:``
``--apply`` on MERGE without ``--i-mean-it``   2  ``REFUSED:``
plan's trunk SHA is not the trunk              3  ``STALE PLAN:``
plan is blocked                                7  ``REFUSED:`` (plan blocked)
head SHA moved since planning                  4  ``MERGE #n refused:``
a required check is not success                4  ``MERGE #n refused:``
``mergeStateStatus`` is not ``CLEAN``          4  ``MERGE #n refused:``
the pull request is a draft                    4  ``MERGE #n refused:``
SYNC conflicts outside a pin table             5  ``SYNC #n refused:``
SYNC in the wrong worktree / dirty tree        5  ``SYNC #n refused:``
REFRESH would change nothing                   6  ``REFRESH <pin> refused:``
REFRESH with a tree that is not the trunk      6  ``REFRESH <pin> refused:``
REFRESH has no importable derivation           6  ``REFRESH <pin> refused:``
a post-condition failed after writing          8  ``FAILED:``
==========================================  ====  =============================

Dry run is the default: the step's exact commands and pin deltas are printed
and nothing is executed.  ``--apply`` acts.

Usage
    python tools/qa/land_step.py 1117 --step 2
    python tools/qa/land_step.py 1117 --step 2 --apply
    python tools/qa/land_step.py 1099 --step 4 --apply --i-mean-it
    python tools/qa/land_step.py 1099 --step 4 --plan plan-20-15.json
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import importlib.util
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.qa import merge_plan  # noqa: E402  (path bootstrap must run first)

TRUNK_DEFAULT = merge_plan.TRUNK_DEFAULT

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_STALE_PLAN = 3
EXIT_MERGE_REFUSED = 4
EXIT_SYNC_REFUSED = 5
EXIT_REFRESH_REFUSED = 6
EXIT_PLAN_BLOCKED = 7
EXIT_FAILED = 8

CONFLICT_MARKERS = (b"<<<<<<<", b">>>>>>>", b"=======")


class Refusal(RuntimeError):
    """A step was not executed, for a stated reason.  Never a bare ``exit 1``."""

    def __init__(self, code: int, reason: str, *, reprint_plan: bool = False):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.reprint_plan = reprint_plan


class Failure(RuntimeError):
    """A write was attempted and its post-condition did not hold."""


# ---------------------------------------------------------------------------
# Git
# ---------------------------------------------------------------------------

@dataclass
class Git:
    root: Path

    def run(self, *arguments: str, check: bool = True,
            stdin: str | None = None) -> subprocess.CompletedProcess:
        completed = subprocess.run(
            ["git", "-C", str(self.root), *arguments],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            input=stdin, check=False,
        )
        if check and completed.returncode != 0:
            raise Failure(
                "git %s failed in %s: %s"
                % (" ".join(arguments), self.root,
                   (completed.stderr or completed.stdout).strip()))
        return completed

    def out(self, *arguments: str, check: bool = True,
            stdin: str | None = None) -> str:
        return self.run(*arguments, check=check, stdin=stdin).stdout.strip()

    def rev(self, ref: str) -> str:
        """The commit ``ref`` names, or "" when it is not present."""
        return self.run("rev-parse", "--verify", "-q", ref, check=False).stdout.strip()

    def branch(self) -> str:
        return self.out("rev-parse", "--abbrev-ref", "HEAD")

    def dirty(self, paths: Sequence[str] | None = None) -> list[str]:
        """Tracked paths that differ from HEAD (staged or not)."""
        arguments = ["status", "--porcelain=v1", "--untracked-files=no"]
        if paths:
            arguments += ["--", *paths]
        raw = self.run(*arguments).stdout
        found: list[str] = []
        for line in raw.splitlines():
            if len(line) < 4:
                continue
            path = line[3:]
            if " -> " in path:
                path = path.split(" -> ", 1)[1]
            found.append(path)
        return found

    def show(self, revision: str, relative: str) -> bytes | None:
        completed = subprocess.run(
            ["git", "-C", str(self.root), "show", "%s:%s" % (revision, relative)],
            capture_output=True, check=False)
        return completed.stdout if completed.returncode == 0 else None

    def conflicts(self) -> list[str]:
        out = self.run("diff", "--name-only", "--diff-filter=U",
                       check=False).stdout
        return [line for line in out.splitlines() if line]

    def merge_conflicts(self, left: str, right: str) -> list[str]:
        """Paths ``git merge-tree`` says a merge of the two revisions hits."""
        completed = self.run("merge-tree", "--write-tree", "--messages", left,
                             right, check=False)
        paths: list[str] = []
        for line in completed.stdout.splitlines():
            if line.startswith("CONFLICT") and " in " in line:
                paths.append(line.split(" in ", 1)[1].strip())
        return paths

    def staged(self) -> list[str]:
        return [p for p in self.out("diff", "--cached", "--name-only").splitlines() if p]


# ---------------------------------------------------------------------------
# Pin tables: read, derive, rewrite
# ---------------------------------------------------------------------------

def _table_node(source: str, key: str, scope: str = "") -> ast.Dict:
    """The dict literal assigned to ``key``, at module scope or inside ``scope``."""
    tree = ast.parse(source)

    def find(body: Sequence[ast.stmt]) -> ast.Dict | None:
        for node in body:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            else:
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id == key:
                    if isinstance(node.value, ast.Dict):
                        return node.value
        return None

    if scope:
        for node in ast.walk(tree):
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == scope):
                found = find(node.body)
                if found is not None:
                    return found
        raise Refusal(EXIT_REFRESH_REFUSED,
                      "pin table %s not found inside %s()" % (key, scope))
    found = find(tree.body)
    if found is None:
        raise Refusal(EXIT_REFRESH_REFUSED, "pin table %s not found at module scope" % key)
    return found


def table_literal(source: str, key: str, scope: str = "") -> dict:
    """The recorded ``{entry: digest}`` mapping, without executing the module."""
    node = _table_node(source, key, scope)
    try:
        value = ast.literal_eval(node)
    except ValueError as error:
        raise Refusal(EXIT_REFRESH_REFUSED,
                      "pin table %s is not a literal: %s" % (key, error)) from error
    if not isinstance(value, dict) or not value:
        raise Refusal(EXIT_REFRESH_REFUSED, "pin table %s is not a non-empty dict" % key)
    return value


@contextlib.contextmanager
def _no_bytecode() -> Iterator[None]:
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        yield
    finally:
        sys.dont_write_bytecode = previous


@contextlib.contextmanager
def _root_on_path(root: Path) -> Iterator[None]:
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


def import_pin_module(root: Path, relative: str) -> object:
    """Import the module that owns a pin table, without writing bytecode."""
    path = root / relative
    if not path.is_file():
        raise Refusal(EXIT_REFRESH_REFUSED, "pin module missing: " + relative)
    name = "_land_step_" + hashlib.sha1(
        str(path.resolve()).encode("utf-8")).hexdigest()[:16]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise Refusal(EXIT_REFRESH_REFUSED, "cannot load pin module: " + relative)
    module = importlib.util.module_from_spec(spec)
    try:
        with _no_bytecode(), _root_on_path(root):
            spec.loader.exec_module(module)
    except Exception as error:  # noqa: BLE001 - importing user code fails closed
        raise Refusal(
            EXIT_REFRESH_REFUSED,
            "cannot import %s: %s: %s" % (relative, type(error).__name__, error)
        ) from error
    return module


def _callable(module: object, dotted: str, relative: str) -> Callable:
    target: object = module
    for part in dotted.split("."):
        target = getattr(target, part, None)
        if target is None:
            raise Refusal(
                EXIT_REFRESH_REFUSED,
                "no derivation function %s() in %s" % (dotted, relative))
    if not callable(target):
        raise Refusal(
            EXIT_REFRESH_REFUSED,
            "%s.%s is not callable" % (relative, dotted))
    return target  # type: ignore[return-value]


@dataclass(frozen=True)
class Derivation:
    """How one pin table's values are computed, and by whose code.

    ``function`` names a callable **inside the pin module itself**, so a
    projection is always the module's own projection and a digest is always the
    module's own ``hashlib``.  ``""`` means the pin is a git blob id, which git
    computes; the test's inline function is that id.
    """

    key: str
    kind: str
    module: str
    function: str
    root: str = ""
    scope: str = ""

    def paths(self, entries: Sequence[str]) -> list[str]:
        return [f"{self.root}/{name}" if self.root and "/" not in name else name
                for name in entries]


# One derivation per pin kind, keyed by ``merge_plan.PinSpec.kind`` so a new
# pin kind in the planner refuses here instead of being refreshed with the
# wrong function.
BY_KIND: dict[str, str] = {
    "file_sha256": "hashlib.sha256",
    "visual_projection": "visual_projection",
    "rendered_visual": "rendered_visual_half",
    "git_blob_sha1": "",
    "protected_asset": "sha256_file",
}


# Pin kinds whose bytes are an owner decision, not an integrator's edit.
PROTECTED_KINDS = frozenset({"protected_asset", "git_blob_sha1"})


def derivations(specs: Sequence[merge_plan.PinSpec] = merge_plan.PIN_SPECS
                ) -> dict[str, Derivation]:
    table: dict[str, Derivation] = {}
    for spec in specs:
        if spec.kind not in BY_KIND:
            continue
        table[spec.key] = Derivation(spec.key, spec.kind, spec.module,
                                     BY_KIND[spec.kind], spec.root, spec.scope)
    return table


def derivation_for(key: str) -> Derivation:
    try:
        return derivations()[key]
    except KeyError as error:
        raise Refusal(
            EXIT_REFRESH_REFUSED,
            "no derivation is registered for pin %s; add it to BY_KIND before "
            "landing a REFRESH" % key) from error


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Check:
    name: str
    bucket: str

    @property
    def ok(self) -> bool:
        return self.bucket == "pass"

    def render(self) -> str:
        return "%s is %s" % (self.name, self.bucket.upper())


@dataclass(frozen=True)
class Review:
    head_oid: str
    merge_state: str
    draft: bool
    state: str = "OPEN"
    merge_commit: str = ""


class GitHubCLI:
    """The only part that talks to GitHub: ``gh pr view``, ``checks``, ``merge``."""

    FIELDS = "number,state,headRefOid,mergeStateStatus,isDraft,baseRefName,headRefName"

    def __init__(self, repo: Path):
        self.repo = repo

    def _gh(self, *arguments: str) -> str:
        completed = subprocess.run(
            ["gh", *arguments], cwd=str(self.repo), capture_output=True,
            text=True, encoding="utf-8", errors="replace", check=False)
        if completed.returncode != 0:
            raise Refusal(EXIT_MERGE_REFUSED,
                          "gh %s failed: %s" % (" ".join(arguments),
                                                completed.stderr.strip()))
        return completed.stdout

    def view(self, number: int) -> Review:
        row = json.loads(self._gh("pr", "view", str(number), "--json", self.FIELDS))
        return Review(head_oid=str(row.get("headRefOid") or ""),
                      merge_state=str(row.get("mergeStateStatus") or "UNKNOWN"),
                      draft=bool(row.get("isDraft")),
                      state=str(row.get("state") or "OPEN"))

    def checks(self, number: int) -> list[Check]:
        raw = self._gh("pr", "checks", str(number), "--required",
                       "--json", "name,bucket,state")
        rows = json.loads(raw or "[]")
        found: list[Check] = []
        for row in rows:
            bucket = str(row.get("bucket") or "").lower()
            if not bucket:
                bucket = {
                    "SUCCESS": "pass", "FAILURE": "fail", "ERROR": "fail",
                    "PENDING": "pending", "IN_PROGRESS": "pending",
                    "QUEUED": "pending", "SKIPPED": "skipping",
                    "NEUTRAL": "skipping",
                }.get(str(row.get("state") or "").upper(), "pending")
            found.append(Check(str(row.get("name") or "check"), bucket))
        return found

    def retarget(self, number: int, base: str) -> None:
        self._gh("pr", "edit", str(number), "--base", base)

    def merge(self, number: int, head_oid: str) -> None:
        self._gh("pr", "merge", str(number), "--merge",
                 "--match-head-commit", head_oid)

    def after_merge(self, number: int) -> Review:
        row = json.loads(self._gh("pr", "view", str(number), "--json",
                                  "state,mergeCommit,headRefOid,mergeStateStatus"))
        commit = row.get("mergeCommit") or {}
        return Review(head_oid=str(row.get("headRefOid") or ""),
                      merge_state=str(row.get("mergeStateStatus") or "UNKNOWN"),
                      draft=False, state=str(row.get("state") or "UNKNOWN"),
                      merge_commit=str(commit.get("oid") or ""))


class GitHubFixture:
    """Offline stand-in: one JSON row per pull request, in the same file the
    planner's ``--fixture`` reads.  Shape::

        {"pull_requests": [{"number": 1, "head_oid": "...",
                            "merge_state": "CLEAN", "isDraft": false,
                            "checks": [{"name": "foundation", "bucket": "pass"}]}]}

    It records every ``merge`` call, so a test can prove that a refused step
    never reached the merge button.
    """

    def __init__(self, data: Mapping):
        self.rows: dict[int, Mapping] = {}
        for row in data.get("pull_requests", []):
            self.rows[int(row["number"])] = row
        self.merged: list[tuple[int, str]] = []
        self.retargeted: list[tuple[int, str]] = []

    def _row(self, number: int) -> Mapping:
        try:
            return self.rows[number]
        except KeyError as error:
            raise Refusal(EXIT_MERGE_REFUSED,
                          "#%d is not in the fixture" % number) from error

    def view(self, number: int) -> Review:
        row = self._row(number)
        return Review(head_oid=str(row.get("head_oid") or row.get("headRefOid") or ""),
                      merge_state=str(row.get("merge_state")
                                      or row.get("mergeStateStatus") or "UNKNOWN"),
                      draft=bool(row.get("isDraft") or row.get("draft") or False),
                      state=str(row.get("state") or "OPEN"))

    def checks(self, number: int) -> list[Check]:
        row = self._row(number)
        return [Check(str(item.get("name") or "check"),
                      str(item.get("bucket") or item.get("state") or "").lower())
                for item in row.get("checks", [])]

    def retarget(self, number: int, base: str) -> None:
        self._row(number)  # validates presence
        self.retargeted.append((number, base))

    def merge(self, number: int, head_oid: str) -> None:
        self._row(number)
        self.merged.append((number, head_oid))

    def after_merge(self, number: int) -> Review:
        return Review(head_oid=self.view(number).head_oid, merge_state="CLEAN",
                      draft=False, state="MERGED",
                      merge_commit="0" * 40 if self.merged else "")


# ---------------------------------------------------------------------------
# The plan snapshot
# ---------------------------------------------------------------------------

@dataclass
class Snapshot:
    """The steps and the trunk SHA the plan was computed against."""

    trunk: str
    trunk_tip: str
    steps: list[merge_plan.Step]
    prs: dict[int, merge_plan.PullRequest] = field(default_factory=dict)
    blocked: bool = False
    reasons: list[str] = field(default_factory=list)

    @classmethod
    def from_plan(cls, plan: merge_plan.Plan) -> "Snapshot":
        return cls(trunk=plan.trunk, trunk_tip=plan.trunk_tip,
                   steps=list(plan.steps),
                   prs={pr.number: pr for pr in plan.prs},
                   blocked=plan.blocked, reasons=list(plan.reasons))

    @classmethod
    def load(cls, path: Path) -> "Snapshot":
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise Refusal(EXIT_USAGE, "cannot read plan %s: %s" % (path, error)) from error
        if not isinstance(data, Mapping):
            raise Refusal(EXIT_USAGE, "plan %s is not a JSON object" % path)

        def text(name: str) -> str:
            value = data.get(name)
            return value if isinstance(value, str) else ""

        steps: list[merge_plan.Step] = []
        for row in data.get("steps") or ():
            if not isinstance(row, Mapping) or not isinstance(row.get("step"), int):
                raise Refusal(EXIT_USAGE, "plan %s has a malformed step %r" % (path, row))
            action = str(row.get("action") or "")
            if action not in (merge_plan.SYNC, merge_plan.MERGE, merge_plan.REFRESH):
                raise Refusal(EXIT_USAGE,
                              "plan %s step %s has unknown action %r"
                              % (path, row.get("step"), action))
            steps.append(merge_plan.Step(
                index=int(row["step"]), action=action,
                pr=int(row["pr"]) if row.get("pr") is not None else None,
                pin=str(row["pin"]) if row.get("pin") else None,
                file=str(row["file"]) if row.get("file") else None,
                note=str(row.get("note") or "")))
        if not steps:
            raise Refusal(EXIT_USAGE, "plan %s contains no steps" % path)
        if [step.index for step in steps] != list(range(1, len(steps) + 1)):
            raise Refusal(EXIT_USAGE,
                          "plan %s step indexes are not 1..%d in order"
                          % (path, len(steps)))

        prs: dict[int, merge_plan.PullRequest] = {}
        for row in data.get("pull_requests") or ():
            if not isinstance(row, Mapping) or "number" not in row:
                continue
            number = int(row["number"])
            prs[number] = merge_plan.PullRequest(
                number=number,
                base=str(row.get("base") or ""),
                head=str(row.get("head") or ""),
                head_oid=str(row.get("head_oid") or ""),
                merge_state=str(row.get("merge_state") or "UNKNOWN"),
                draft=bool(row.get("draft") or False),
                blocker=row.get("blocker"),
                files=tuple(str(p) for p in row.get("pinned_files") or ()))

        return cls(trunk=text("trunk") or TRUNK_DEFAULT,
                   trunk_tip=text("trunk_tip"), steps=steps, prs=prs,
                   blocked=bool(data.get("blocked")),
                   reasons=[str(r) for r in data.get("reasons") or ()])

    def step(self, index: int) -> merge_plan.Step:
        for step in self.steps:
            if step.index == index:
                return step
        raise Refusal(EXIT_USAGE,
                      "the plan has no step %d (it has %d)" % (index, len(self.steps)))

    def trunc(self, sha: str) -> str:
        return sha[:8] if sha else "<unknown>"


def build_snapshot(repo: Path, trunk: str, numbers: Sequence[int],
                   fixture: Path | None = None,
                   tree: str | None = None) -> tuple[Snapshot, merge_plan.Plan]:
    """Recompute the plan the way ``merge_plan`` does, snapshot and all."""
    if fixture:
        try:
            with open(fixture, encoding="utf-8") as handle:
                provider: object = merge_plan.FixtureProvider(json.load(handle))
        except (OSError, ValueError) as error:
            raise Refusal(EXIT_USAGE,
                          "cannot read fixture %s: %s" % (fixture, error)) from error
        if not numbers:
            numbers = [row.number for row in provider.rows]
    else:
        if not numbers:
            raise Refusal(EXIT_USAGE, "name a pull request, or --fixture")
        provider = merge_plan.GitHubProvider(repo, trunk)

    read = (merge_plan.reader_from_git(repo, tree) if tree
            else merge_plan.reader_from_disk(repo))
    pins = merge_plan.PinIndex.load(read)
    prs = [provider.pull(number) for number in numbers]

    plan = merge_plan.build_plan(
        provider.trunk, prs, pins,
        conflicts=getattr(provider, "conflicts", None),
        contains=getattr(provider, "ancestor", None),
        sync_conflicts=getattr(provider, "sync_conflicts", None),
        needs_sync=getattr(provider, "needs_sync", None))
    plan.trunk_tip = (merge_plan.rev_parse(repo, f"refs/remotes/origin/{provider.trunk}")
                      or merge_plan.rev_parse(repo, provider.trunk))
    problems = merge_plan.validate_plan(plan)
    if problems:
        plan.reasons.extend(problems)
    return Snapshot.from_plan(plan), plan


# ---------------------------------------------------------------------------
# Writing a pin table without touching anything else
# ---------------------------------------------------------------------------

def _line_starts(lines: Sequence[bytes]) -> list[int]:
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    return starts


def _span(node: ast.expr, starts: Sequence[int]) -> tuple[int, int]:
    """Byte offsets of one literal's source text (``col_offset`` is UTF-8)."""
    if (node.lineno is None or node.col_offset is None
            or node.end_lineno is None or node.end_col_offset is None):
        raise Refusal(EXIT_REFRESH_REFUSED,
                      "cannot locate a literal in the pin source")
    return (starts[node.lineno - 1] + node.col_offset,
            starts[node.end_lineno - 1] + node.end_col_offset)


def _value_spans(node: ast.Dict, entry: str) -> list[ast.expr] | None:
    for key, value in zip(node.keys, node.values):
        if isinstance(key, ast.Constant) and key.value == entry:
            if isinstance(value, ast.Tuple) and value.elts:
                return list(value.elts)
            return [value]
    return None


def render_pin_table(source: str, key: str, scope: str,
                     updates: Mapping[str, str],
                     sizes: Mapping[str, int] | None = None) -> str:
    """Rewrite only the changed digest literals of one table, comments intact."""
    raw = source.encode("utf-8")
    if b"\r\n" in raw:
        raise Refusal(EXIT_REFRESH_REFUSED,
                      "%s uses CRLF line endings; a pin rewrite would move bytes "
                      "it should not" % key)
    lines = raw.split(b"\n")
    starts = _line_starts(lines)
    node = _table_node(source, key, scope)
    replacements: list[tuple[int, int, bytes]] = []
    for entry, digest in updates.items():
        spans = _value_spans(node, entry)
        if not spans:
            raise Refusal(EXIT_REFRESH_REFUSED,
                          "%s has no entry %r to rewrite" % (key, entry))
        head = spans[0]
        start, end = _span(head, starts)
        old = raw[start:end].decode("utf-8")
        if not (old.startswith("\"") or old.startswith("'")):
            raise Refusal(EXIT_REFRESH_REFUSED,
                          "%s[%r] is not a string literal" % (key, entry))
        quote = old[0]
        replacements.append((start, end, f"{quote}{digest}{quote}".encode("utf-8")))
        if sizes is not None and entry in sizes and len(spans) > 1:
            size = spans[1]
            if (isinstance(size, ast.Constant) and isinstance(size.value, int)
                    and size.value != sizes[entry]):
                s_start, s_end = _span(size, starts)
                replacements.append((s_start, s_end,
                                     str(sizes[entry]).encode("utf-8")))
    for start, end, new in sorted(replacements, reverse=True):
        raw = raw[:start] + new + raw[end:]
    result = raw.decode("utf-8")
    try:
        ast.parse(result)
    except SyntaxError as error:
        raise Failure("rewriting %s produced invalid Python: %s" % (key, error)) from error
    return result


# ---------------------------------------------------------------------------
# The step executor
# ---------------------------------------------------------------------------

@dataclass
class Outcome:
    code: int
    lines: list[str]
    applied: bool = False

    @property
    def message(self) -> str:
        return "\n".join(self.lines)


class Landing:
    """One plan, one step, one pull request."""

    def __init__(self, repo: Path, snapshot: Snapshot, git: Git,
                 github: object, trunk_tip: str | None = None,
                 worktree: Path | None = None,
                 fixture: Path | None = None,
                 tree: str | None = None,
                 owner_approved: str | None = None) -> None:
        self.repo = Path(repo)
        self.git = git
        self.snapshot = snapshot
        self.github = github
        self.worktree = Path(worktree) if worktree else self.repo
        self.fixture = Path(fixture) if fixture else None
        self.tree = tree
        self.owner_approved = owner_approved or ""
        self._trunk_tip = trunk_tip

    # -- facts ---------------------------------------------------------

    def trunk_tip(self) -> str:
        if self._trunk_tip is None:
            trunk = self.snapshot.trunk
            self._trunk_tip = (self.git.rev(f"refs/remotes/origin/{trunk}")
                               or self.git.rev(trunk))
        return self._trunk_tip

    def ensure_fresh(self) -> None:
        """A plan built against one trunk tip may not run on another."""
        recorded = self.snapshot.trunk_tip
        live = self.trunk_tip()
        if not recorded:
            raise Refusal(
                EXIT_STALE_PLAN,
                "the plan does not record the trunk SHA it was built against, so "
                "there is no way to tell whether these steps still describe "
                "the trunk; re-print it with tools/qa/merge_plan.py",
                reprint_plan=True)
        if not live:
            raise Refusal(
                EXIT_STALE_PLAN,
                "trunk %s is not present locally, so the plan's %s cannot be "
                "checked; fetch it first" % (self.snapshot.trunk, recorded[:8]),
                reprint_plan=True)
        if recorded == live:
            return
        foreign = self._foreign_advance(recorded, live)
        if foreign:
            raise Refusal(
                EXIT_STALE_PLAN,
                "the plan was built against trunk %s at %s, which is now %s, and "
                "%s. A step of that plan would act on bytes it was not computed "
                "for" % (self.snapshot.trunk, recorded[:8], live[:8], foreign),
                reprint_plan=True)

    def _foreign_advance(self, recorded: str, live: str) -> str:
        """Why the trunk moved, when it did not move by this plan's own work.

        A plan's own merges and pin refreshes advance the trunk legitimately;
        anything else (another pull request, a hand push) means the remaining
        steps describe a trunk that no longer exists.
        """
        if self.git.run("merge-base", "--is-ancestor", recorded, live,
                        check=False).returncode != 0:
            return "the trunk no longer contains %s" % recorded[:8]
        heads = {pr.head_oid for pr in self.snapshot.prs.values() if pr.head_oid}
        for commit in self.git.out("rev-list", "--first-parent",
                                   "%s..%s" % (recorded, live)).splitlines():
            parents = self.git.out("rev-list", "--parents", "-n", "1", commit).split()
            if len(parents) >= 3 and parents[2] in heads:
                continue
            subject = self.git.out("log", "-1", "--format=%s", commit)
            if subject.startswith("chore(pins): refresh "):
                continue
            return ("it advanced by %s %r, which this plan did not cause"
                    % (commit[:8], subject[:60]))
        return ""

    # -- entry point ---------------------------------------------------

    def execute(self, number: int, index: int, *, apply: bool = False,
                i_mean_it: bool = False) -> Outcome:
        try:
            step = self.snapshot.step(index)
            if step.pr != number:
                raise Refusal(
                    EXIT_USAGE,
                    "step %d is %s, not #%d; one step, one pull request"
                    % (index, step.render().split(". ", 1)[-1], number))
            if self.snapshot.blocked:
                raise Refusal(EXIT_PLAN_BLOCKED,
                              "the plan is blocked (%s); no step of it is executable"
                              % "; ".join(self.snapshot.reasons))
            if step.action == merge_plan.MERGE and apply and not i_mean_it:
                raise Refusal(
                    EXIT_USAGE,
                    "MERGE #%d is a real GitHub merge: --apply also needs --i-mean-it"
                    % number)
            self.ensure_fresh()
            handler = {merge_plan.SYNC: self._sync,
                       merge_plan.MERGE: self._merge,
                       merge_plan.REFRESH: self._refresh}[step.action]
            return handler(step, apply)
        except Refusal as refusal:
            lines = [f"REFUSED: {refusal.reason}"]
            if refusal.code == EXIT_STALE_PLAN:
                lines[0] = f"STALE PLAN: {refusal.reason}"
                lines.extend(self._reprint())
            return Outcome(refusal.code, lines)
        except Failure as failure:
            return Outcome(EXIT_FAILED, [f"FAILED: {failure}"])
        except OSError as error:
            return Outcome(EXIT_FAILED, [f"FAILED: {error}"])

    def _reprint(self) -> list[str]:
        """Re-print the plan, so the operator can pick a real step."""
        numbers = sorted(self.snapshot.prs) or []
        try:
            _, plan = build_snapshot(self.repo, self.snapshot.trunk, numbers,
                                     fixture=self.fixture, tree=self.tree)
        except Exception as error:  # noqa: BLE001 - a reprint is best effort
            return ["", "re-printing the plan failed: %s: %s"
                    % (type(error).__name__, error),
                    "run: python tools/qa/merge_plan.py <pr> ... --json"]
        return ["", "re-printed plan (build a fresh step from this):", plan.render()]

    # -- SYNC ----------------------------------------------------------

    def _sync(self, step: merge_plan.Step, apply: bool) -> Outcome:
        pr = self.snapshot.prs.get(step.pr)
        if pr is None:
            raise Refusal(EXIT_SYNC_REFUSED,
                          "the plan carries no row for #%d" % step.pr)
        trunk = self.snapshot.trunk
        worktree = self.worktree
        lines: list[str] = []
        commands: list[str] = []

        if not pr.head:
            raise Refusal(EXIT_SYNC_REFUSED, "the plan has no head branch for #%d" % pr.number)
        if apply:
            self._require_branch(worktree, pr.head, pr.number)
            dirty = self.git.dirty()
            if dirty:
                raise Refusal(
                    EXIT_SYNC_REFUSED,
                    "the worktree has %d uncommitted path(s) (%s); a trunk merge "
                    "into a dirty tree is not attributable"
                    % (len(dirty), ", ".join(dirty[:3])))
            head_sha = self.git.rev("HEAD")
            if pr.head_oid and head_sha != pr.head_oid:
                raise Refusal(
                    EXIT_SYNC_REFUSED,
                    "the worktree HEAD is %s but the plan's head is %s; fetch the "
                    "branch before syncing" % (head_sha[:8], pr.head_oid[:8]))

        if pr.base != trunk:
            commands.append(f"gh pr edit {pr.number} --base {trunk}")
        commands.append(f"git -C {worktree} merge --no-ff --no-commit {trunk}")

        conflicts = self.git.merge_conflicts(trunk, pr.head or "HEAD")
        pin_modules = {spec.module for spec in merge_plan.PIN_SPECS}
        resolution = [path for path in conflicts if path in pin_modules]
        content = [path for path in conflicts if path not in pin_modules]
        if content:
            raise Refusal(
                EXIT_SYNC_REFUSED,
                "merging %s into %s conflicts on %s, which is not a pin table; "
                "that is content — resolve it by hand and re-plan before syncing"
                % (trunk, pr.head, ", ".join(content)))
        for path in resolution:
            commands.append(f"git -C {worktree} checkout --ours -- {path}")
            for spec in merge_plan.PIN_SPECS:
                if spec.module == path:
                    commands.append(
                        f"# {path}: take the trunk value of {spec.key} "
                        f"(pin table only, branch keeps every other hunk)")
        commands.append(
            f"git -C {worktree} commit -m 'Merge {trunk} into {pr.head}'")
        commands.append(f"git -C {worktree} push origin HEAD:refs/heads/{pr.head}")

        if apply:
            if pr.base != trunk:
                self.github.retarget(pr.number, trunk)
                lines.append(f"retargeted #{pr.number}: base {pr.base} -> {trunk}")
            merge = self.git.run("merge", "--no-ff", "--no-commit", trunk, check=False)
            conflicted = self.git.conflicts()
            if merge.returncode != 0 and not conflicted:
                raise Refusal(EXIT_SYNC_REFUSED,
                              "git merge failed: %s"
                              % (merge.stderr or merge.stdout).strip())
            for path in conflicted:
                if path not in pin_modules:
                    self.git.run("merge", "--abort", check=False)
                    raise Refusal(
                        EXIT_SYNC_REFUSED,
                        "merging %s into %s conflicts on %s, which is not a pin "
                        "table; the merge was aborted" % (trunk, pr.head, path))
                self._take_trunk_pins(path, trunk)
                self.git.run("add", "--", path)
            if conflicted:
                lines.append("resolved pin-table conflicts to the trunk digest: "
                             + ", ".join(conflicted))
            commit = self.git.run(
                "commit", "-m", f"Merge {trunk} into {pr.head} "
                                f"(land_step SYNC #{pr.number})", check=False)
            if commit.returncode != 0:
                raise Failure("the trunk merge commit was not created: %s"
                              % (commit.stderr or commit.stdout).strip())
            if self.git.rev(trunk) and self.git.run(
                    "merge-base", "--is-ancestor", trunk, "HEAD",
                    check=False).returncode != 0:
                raise Failure("after the merge, %s is still not an ancestor of "
                              "the branch" % trunk[:8])
            push = self.git.run("push", "origin",
                                f"HEAD:refs/heads/{pr.head}", check=False)
            if push.returncode != 0:
                raise Failure("the merge commit is local but the push failed: %s"
                              % push.stderr.strip())
            lines.append(f"pushed {pr.head}: {self.git.rev('HEAD')[:8]}")

        head = ["step %d/%d — SYNC #%d" % (step.index, len(self.snapshot.steps), pr.number),
                ""]
        head += ["would run:" if not apply else "ran:", *("  " + c for c in commands)]
        return Outcome(EXIT_OK, head + lines, applied=apply)

    def _require_branch(self, worktree: Path, branch: str, number: int) -> None:
        current = self.git.branch()
        if current == branch:
            return
        raise Refusal(
            EXIT_SYNC_REFUSED,
            "#%d must be synced in a worktree with %s checked out; %s has %s. "
            "Run: git worktree add <path> %s && land_step --repo <path>"
            % (number, branch, worktree, current, branch))

    def _take_trunk_pins(self, relative: str, trunk: str) -> None:
        """Rewrite a conflicted pin module to the trunk's recorded digests."""
        path = self.worktree / relative
        ours = self.git.show(":2", relative) or self.git.show("HEAD", relative)
        theirs = self.git.show(trunk, relative)
        if ours is None or theirs is None:
            raise Failure("cannot read both sides of the conflict in " + relative)
        source = ours.decode("utf-8")
        trunk_source = theirs.decode("utf-8")
        specs = [spec for spec in merge_plan.PIN_SPECS if spec.module == relative]
        if not specs:
            raise Refusal(EXIT_SYNC_REFUSED,
                          "%s holds no pin table" % relative)
        touched = False
        for spec in specs:
            try:
                wanted = table_literal(trunk_source, spec.key, spec.scope)
            except Refusal:
                continue
            mine = table_literal(source, spec.key, spec.scope)
            updates = {entry: value for entry, value in wanted.items()
                       if entry in mine and mine[entry] != value
                       and isinstance(value, str)}
            if not updates:
                continue
            source = render_pin_table(source, spec.key, spec.scope, updates)
            touched = True
        if not touched:
            raise Refusal(
                EXIT_SYNC_REFUSED,
                "%s conflicts outside its pin table; resolve it by hand" % relative)
        for marker in CONFLICT_MARKERS:
            if marker in source.encode("utf-8"):
                raise Refusal(EXIT_SYNC_REFUSED,
                              "%s still carries conflict markers after resolution"
                              % relative)
        path.write_text(source, encoding="utf-8")
        ast.parse(source)  # a resolution that is not Python raises and stops here

    # -- MERGE ---------------------------------------------------------

    def _merge(self, step: merge_plan.Step, apply: bool) -> Outcome:
        number = step.pr
        pr = self.snapshot.prs.get(number)
        if pr is None:
            raise Refusal(EXIT_MERGE_REFUSED,
                          "the plan carries no row for #%d" % number)
        review = self.github.view(number)

        if not review.head_oid:
            raise Refusal(EXIT_MERGE_REFUSED,
                          "MERGE #%d refused: GitHub reports no head SHA; nothing can "
                          "be matched" % number)
        if review.head_oid != pr.head_oid:
            raise Refusal(
                EXIT_MERGE_REFUSED,
                "MERGE #%d refused: the head moved after planning (planned %s, now "
                "%s); the plan was computed for other bytes"
                % (number, pr.head_oid[:8] or "<none>", review.head_oid[:8]))
        if pr.draft or review.draft:
            raise Refusal(EXIT_MERGE_REFUSED,
                          "MERGE #%d refused: the pull request is a draft" % number)

        checks = self.github.checks(number)
        if not checks:
            raise Refusal(
                EXIT_MERGE_REFUSED,
                "MERGE #%d refused: GitHub reports no required checks; a merge with "
                "nothing verified is not a landing" % number)
        bad = [check for check in checks if not check.ok]
        if bad:
            raise Refusal(
                EXIT_MERGE_REFUSED,
                "MERGE #%d refused: required check %s; %d of %d required checks are "
                "not success" % (number, ", ".join(c.render() for c in bad),
                                 len(bad), len(checks)))

        if review.merge_state != "CLEAN":
            raise Refusal(
                EXIT_MERGE_REFUSED,
                "MERGE #%d refused: mergeStateStatus is %s, not CLEAN"
                % (number, review.merge_state))

        command = (f"gh pr merge {number} --merge "
                   f"--match-head-commit {review.head_oid}")
        lines = ["step %d/%d — MERGE #%d"
                 % (step.index, len(self.snapshot.steps), number),
                 f"head {review.head_oid[:8]}, {len(checks)} required check(s) success, "
                 f"mergeStateStatus {review.merge_state}",
                 ""]
        if not apply:
            lines += ["would run:", "  " + command]
            return Outcome(EXIT_OK, lines)

        self.github.merge(number, review.head_oid)
        after = self.github.after_merge(number)
        if after.state != "MERGED":
            raise Failure("gh reported success but #%d is %s" % (number, after.state))
        lines += ["ran:", "  " + command,
                  f"merged #{number} as {after.merge_commit[:8] or '<no merge commit>'}"]
        return Outcome(EXIT_OK, lines, applied=True)

    # -- REFRESH -------------------------------------------------------

    def _refresh(self, step: merge_plan.Step, apply: bool) -> Outcome:
        key = step.pin or ""
        spec = derivation_for(key)
        module_path = self.repo / spec.module
        if not module_path.is_file():
            raise Refusal(EXIT_REFRESH_REFUSED,
                          "pin module %s does not exist in the tree" % spec.module)
        source = module_path.read_text(encoding="utf-8")
        recorded = table_literal(source, key, spec.scope)
        entries = list(recorded)

        if spec.kind in PROTECTED_KINDS and not self.owner_approved:
            raise Refusal(
                EXIT_REFRESH_REFUSED,
                "REFRESH %s refused: %s pins cover owner-approved bytes, and "
                "docs/PIN_WORKFLOW.md moves them only on an owner decision "
                "recorded in the pull request. An agent may prepare that patch "
                "and may not move the pin on its own authority; re-run with "
                "--owner-approved \"<the recorded decision>\" once it exists"
                % (key, spec.kind))

        tip = self.trunk_tip()
        head = self.git.rev("HEAD")
        if not tip:
            raise Refusal(EXIT_REFRESH_REFUSED,
                          "the trunk tip cannot be read; a refresh needs the merged "
                          "tree, not a guess")
        if head != tip:
            current = self.git.branch()
            raise Refusal(
                EXIT_REFRESH_REFUSED,
                "REFRESH %s refused: HEAD is %s on %s, but the merged trunk is %s; "
                "a pin refreshed from this tree would describe bytes the trunk does "
                "not have" % (key, head[:8] or "<none>", current, tip[:8]))
        dirty = self.git.dirty()
        if dirty:
            raise Refusal(
                EXIT_REFRESH_REFUSED,
                "REFRESH %s refused: %d path(s) differ from HEAD (%s); the pin covers "
                "committed bytes" % (key, len(dirty), ", ".join(dirty[:3])))

        computed, sizes = derive_table(self.repo, spec, entries)
        updates = {
            entry: digest for entry, digest in computed.items()
            if recorded_digest(recorded.get(entry)) != digest
            or (entry in sizes
                and isinstance(recorded.get(entry), tuple)
                and recorded[entry][1] != sizes[entry])
        }
        if not updates:
            raise Refusal(
                EXIT_REFRESH_REFUSED,
                "REFRESH %s would change nothing: all %d recorded value(s) already "
                "match the bytes at %s. The step is misplaced (the merge did not move "
                "these files, or this refresh already ran)"
                % (key, len(recorded), tip[:8]))

        rewritten = render_pin_table(source, key, spec.scope, updates, sizes)
        deltas = [render_delta(spec, entry, recorded[entry], computed[entry], sizes)
                  for entry in updates]
        subject, body = refresh_message(key, tip, deltas)
        if self.owner_approved:
            body = "owner decision: %s; %s" % (self.owner_approved, body)
        commands = [f"git -C {self.repo} add -- {spec.module}",
                    f"git -C {self.repo} commit -m '{subject}' -m '{body}'",
                    f"git -C {self.repo} push origin HEAD:refs/heads/{self.snapshot.trunk}"]

        lines = ["step %d/%d — REFRESH %s -> %s"
                 % (step.index, len(self.snapshot.steps), key, spec.module),
                 f"derivation: {derivation_line(spec)}",
                 f"recorded against {tip[:8]}",
                 "", "pin deltas:"]
        lines += ["  " + delta for delta in deltas]
        lines += ["", ("would run:" if not apply else "ran:"),
                  *("  " + command for command in commands)]
        if not apply:
            return Outcome(EXIT_OK, lines)

        module_path.write_text(rewritten, encoding="utf-8")
        reread = table_literal(module_path.read_text(encoding="utf-8"), key, spec.scope)
        for entry, digest in computed.items():
            actual = reread.get(entry)
            if recorded_digest(actual) != digest:
                raise Failure("after writing, %s[%r] is %r, not %r"
                              % (key, entry, actual, digest))
            if (entry in sizes and isinstance(actual, tuple)
                    and actual[1] != sizes[entry]):
                raise Failure("after writing, %s[%r] records %s bytes, not %d"
                              % (key, entry, actual[1], sizes[entry]))
        self.git.run("add", "--", spec.module)
        staged = self.git.staged()
        if staged != [spec.module]:
            raise Failure("staging %s also staged %s; a pin commit is one file"
                          % (spec.module, ", ".join(staged)))
        commit = self.git.run("commit", "-m", subject, "-m", body, check=False)
        if commit.returncode != 0:
            raise Failure("the pin commit was not created: %s"
                          % (commit.stderr or commit.stdout).strip())
        touched = [line for line in self.git.out(
            "show", "--name-only", "--format=", "HEAD").splitlines() if line]
        if touched != [spec.module]:
            raise Failure("the pin commit touched %s, not only %s"
                          % (", ".join(touched) or "nothing", spec.module))
        push = self.git.run("push", "origin",
                            f"HEAD:refs/heads/{self.snapshot.trunk}", check=False)
        if push.returncode != 0:
            raise Failure("the pin commit is local but the push failed: %s"
                          % push.stderr.strip())
        lines.append(f"committed {self.git.rev('HEAD')[:8]} and pushed "
                     f"{self.snapshot.trunk}")
        return Outcome(EXIT_OK, lines, applied=True)


# ---------------------------------------------------------------------------
# Derivation
# ---------------------------------------------------------------------------

def derive_table(root: Path, spec: Derivation, entries: Sequence[str]
                 ) -> tuple[dict[str, str], dict[str, int]]:
    """Every entry of one pin table, computed the way its own module computes it."""
    module = import_pin_module(root, spec.module)
    if not spec.function:
        return _derive_blobs(root, spec, entries), {}
    target = _callable(module, spec.function, spec.module)
    digest = _callable(module, "hashlib.sha256", spec.module)
    computed: dict[str, str] = {}
    sizes: dict[str, int] = {}
    for name, relative in zip(entries, spec.paths(entries)):
        path = root / relative
        if not path.is_file():
            raise Refusal(EXIT_REFRESH_REFUSED,
                          "pinned file %s is missing" % relative)
        if spec.function == "sha256_file":
            value, size = target(path)
            computed[name] = value
            sizes[name] = size
        else:
            text = path.read_text(encoding="utf-8")
            computed[name] = digest(_guard(target, text, relative).encode("utf-8")).hexdigest()
    return computed, sizes


def _guard(function: Callable, text: str, relative: str) -> str:
    try:
        return function(text)
    except Exception as error:  # noqa: BLE001 - the module's own function refused
        raise Refusal(EXIT_REFRESH_REFUSED,
                      "%s cannot be derived from %s: %s"
                      % (getattr(function, "__name__", "derivation"), relative, error)
                      ) from error


def _derive_blobs(root: Path, spec: Derivation, entries: Sequence[str]) -> dict[str, str]:
    """Blob ids for the committed bytes: exactly what the test's function is."""
    git = Git(root)
    computed: dict[str, str] = {}
    for name, relative in zip(entries, spec.paths(entries)):
        sha = git.rev("HEAD:" + relative)
        if not sha:
            raise Refusal(EXIT_REFRESH_REFUSED,
                          "%s is not committed at HEAD, so it has no blob id"
                          % relative)
        computed[name] = sha
    return computed


def recorded_digest(value: object) -> str:
    """The digest inside a pin value: a string, or the first half of a tuple."""
    if isinstance(value, tuple) and value:
        return str(value[0])
    return str(value)


def derivation_line(spec: Derivation) -> str:
    if not spec.function:
        return "git blob id of HEAD:<path> (the test's committed_blob_sha1)"
    if spec.function == "sha256_file":
        return "sha256_file() from %s (digest and byte count)" % spec.module
    return "%s() from %s, hashed with that module's own hashlib" % (
        spec.function, spec.module)


def render_delta(spec: Derivation, entry: str, old: object, new: str,
                 sizes: Mapping[str, int]) -> str:
    label = "%s[\"%s\"]" % (spec.key, entry)
    line = "%s: %s -> %s" % (label, recorded_digest(old), new)
    if isinstance(old, tuple) and len(old) > 1:
        line += " (bytes %s -> %s)" % (old[1], sizes.get(entry, old[1]))
    elif entry in sizes:
        line += " (bytes %d)" % sizes[entry]
    return line


def refresh_message(key: str, tip: str,
                    deltas: Sequence[str]) -> tuple[str, str]:
    """Subject and body of the one-file pin commit."""
    return ("chore(pins): refresh %s for %s" % (key, tip[:8]),
            "; ".join(deltas))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="land_step",
        description="Execute exactly one step of a merge plan, refusing a stale one.")
    parser.add_argument("prs", nargs="+", type=int, metavar="PR",
                        help="the pull request to act on, then the rest of the queue "
                             "so --step numbers the same plan merge_plan printed")
    parser.add_argument("--step", type=int, required=True, metavar="N",
                        help="the plan step to execute (1-based)")
    parser.add_argument("--plan", default=None,
                        help="a plan snapshot from `merge_plan.py --json`; its trunk "
                             "SHA is what the freshness check compares")
    parser.add_argument("--repo", default=".", help="repository root (default: cwd)")
    parser.add_argument("--worktree", default=None,
                        help="branch worktree for a SYNC (default: --repo)")
    parser.add_argument("--trunk", default=TRUNK_DEFAULT)
    parser.add_argument("--tree", default=None,
                        help="read pin tables from this revision while planning")
    parser.add_argument("--fixture", default=None,
                        help="plan and check against a JSON fixture instead of gh")
    parser.add_argument("--apply", action="store_true", help="execute; default is dry run")
    parser.add_argument("--i-mean-it", dest="i_mean_it", action="store_true",
                        help="required with --apply on a MERGE step")
    parser.add_argument("--owner-approved", default=None, metavar="DECISION",
                        help="the owner decision recorded in the pull request; "
                             "required to refresh a protected pin")
    parser.add_argument("--json", action="store_true", help="machine-readable outcome")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    repo = Path(arguments.repo).resolve()
    target, queue = arguments.prs[0], arguments.prs

    snapshot: Snapshot | None = None
    plan_rendered = ""
    try:
        if arguments.plan:
            snapshot = Snapshot.load(Path(arguments.plan))
            if arguments.trunk != TRUNK_DEFAULT and arguments.trunk != snapshot.trunk:
                raise Refusal(EXIT_USAGE,
                              "the plan is for trunk %s, not %s"
                              % (snapshot.trunk, arguments.trunk))
        else:
            snapshot, plan = build_snapshot(
                repo, arguments.trunk, queue,
                fixture=Path(arguments.fixture) if arguments.fixture else None,
                tree=arguments.tree)
            plan_rendered = plan.render()
    except Refusal as refusal:
        sys.stderr.write(f"REFUSED: {refusal.reason}\n")
        return refusal.code
    except merge_plan.PlanError as error:
        sys.stderr.write(f"land_step: the plan could not be computed: {error}\n")
        return EXIT_USAGE

    github: object
    if arguments.fixture:
        github = GitHubFixture(json.loads(Path(arguments.fixture).read_text("utf-8")))
    else:
        github = GitHubCLI(repo)

    git = Git(Path(arguments.worktree) if arguments.worktree else repo)
    landing = Landing(repo, snapshot, git, github,
                      worktree=Path(arguments.worktree) if arguments.worktree else None,
                      fixture=Path(arguments.fixture) if arguments.fixture else None,
                      tree=arguments.tree,
                      owner_approved=arguments.owner_approved)
    outcome = landing.execute(target, arguments.step,
                              apply=arguments.apply, i_mean_it=arguments.i_mean_it)

    if arguments.json:
        print(json.dumps({"code": outcome.code, "step": arguments.step,
                          "pr": target, "queue": list(queue),
                          "applied": outcome.applied,
                          "lines": outcome.lines}, indent=2))
    else:
        print(outcome.message)
        if plan_rendered and outcome.code != EXIT_OK:
            print()
            print(plan_rendered)
    return outcome.code


if __name__ == "__main__":
    raise SystemExit(main())
