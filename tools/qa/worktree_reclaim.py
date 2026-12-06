#!/usr/bin/env python3
"""Reclaim provably stale git worktree registrations, one decision per line.

The registry that ``git worktree list`` reads is shared state: every entry makes
every git command in the repository a little slower, and a registration whose
directory is gone is a branch nobody can find.  This tool turns the cleanup into
one reviewable command.  It is deliberately hard to make it destroy work.

Evidence order (first matching rule wins)
    primary          the main worktree, or the worktree named by --repo
    locked           ``locked`` in ``git worktree list --porcelain``
    nested           another registered worktree lives inside this path, or
                     this path lives inside another one.  Removing either side
                     would delete files a retained tree owns, so neither is
                     touched (a registration can alias a directory another
                     live worktree also uses).
    missing          the directory does not exist -> prune the registration.
                     The branch ref survives; nothing on disk is deleted.
    busy             a build marker was written inside the window, or a live
                     build/test process names the path -> somebody is building
                     there and it is not ours to kill.
    dirty-tracked    real content differs from HEAD (byte-for-byte; a
                     carriage-return-only difference is not content)
    dirty-untracked  untracked files that are not build output
    unmerged         HEAD is not an ancestor of the trunk ref -> unique work
    local-branch     the registration sits on refs/heads/*.  A local branch can
                     exist nowhere else, so it is skipped unless the operator
                     passes --local-branches.
    clean-merged     clean, on a merged commit -> remove.

``--dry-run`` is the default; ``--apply`` is the only way to change anything.
The closing summary counts the decisions by rule -- how many are reclaimable
and how many are kept, by rule (dirty, locked, local-branch, busy, unmerged,
nested, primary) -- so a dry run states what it would leave alone and why
instead of only what it would delete.
Removal never uses ``--force`` unless the only dirt was build output, and never
uses ``--force --force`` (that would remove a locked tree).

Usage
    python tools/qa/worktree_reclaim.py                 # dry run, full report
    python tools/qa/worktree_reclaim.py --local-branches
    python tools/qa/worktree_reclaim.py --apply --local-branches
    python tools/qa/worktree_reclaim.py --json /tmp/plan.json --quiet

Exit codes
    0  every decision was reached and, with --apply, every action succeeded
    1  at least one --apply action failed (the plan is printed either way)
    2  the repository or trunk ref could not be read
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

TRUNK_DEFAULT = "origin/integration/canopy-plasma6-20261127"
BUSY_WINDOW_DEFAULT = 3600

KEEP, SKIP, PRUNE, REMOVE = "KEEP", "SKIP", "PRUNE", "REMOVE"

# Build output: a top-level directory (or file) that a build writes.  Only the
# top-level entry decides, because `git status` collapses untracked directories.
BUILD_DIRS = re.compile(r"^(build($|[-_.])|cmake-build-|CMakeFiles$|\.qt$|out$|Testing$)")
BUILD_FILES = {
    "compile_commands.json", "CMakeCache.txt", "build.ninja",
    ".ninja_log", ".ninja_deps",
}

# Marker files a build touches while it runs.  Their mtime is the cheap,
# bounded liveness signal; the process probe is the direct one.
BUILD_MARKERS = (
    ".ninja_log",
    ".ninja_deps",
    "build.ninja",
    "CMakeCache.txt",
    "Makefile",
    "CMakeFiles",
)

BUILD_PROCESSES = {
    "ninja", "ninja.exe", "cmake", "cmake.exe", "ctest", "ctest.exe",
    "make", "make.exe", "mingw32-make.exe", "nmake.exe", "msbuild.exe",
    "cl.exe", "link.exe", "clang++.exe", "g++.exe", "gcc.exe",
    "qmake.exe", "qmake6.exe", "moc.exe", "rcc.exe", "uic.exe",
}

# KEEP rules, grouped the way the summary reports them.  Every rule that leaves
# a tree in place appears here -- including `local-branch`, which is a SKIP
# only because it needs `--local-branches`; the tree stays either way.
KEPT_BY_RULE = (
    ("dirty", ("dirty-tracked", "dirty-untracked")),
    ("locked", ("locked",)),
    ("local-branch", ("local-branch",)),
    ("busy", ("active-build", "busy-process")),
    ("unmerged", ("unmerged",)),
    ("nested", ("nested-children", "nested-in-parent")),
    ("primary", ("primary",)),
    ("unreadable", ("status-unreadable",)),
)


def norm(path: str) -> str:
    """Compare paths the way this filesystem does: absolute, case-folded."""
    return os.path.normcase(os.path.abspath(path)).replace("\\", "/")


def run(args: list[str], cwd: str | None = None, *, timeout: int = 180,
        check: bool = False) -> subprocess.CompletedProcess:
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} failed: {proc.stderr.strip()}")
    return proc


@dataclass
class Worktree:
    path: str
    head: str = ""
    branch: str | None = None
    locked: str | None = None
    main: bool = False
    exists: bool = True
    status: list[str] = field(default_factory=list)
    status_error: str = ""
    build_dirt: list[str] = field(default_factory=list)
    busy: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return Path(self.path).name


@dataclass
class Decision:
    path: str
    action: str
    rule: str
    detail: str = ""
    force: bool = False
    head: str = ""
    branch: str | None = None
    ok: bool | None = None
    error: str = ""

    def line(self) -> str:
        bits = [f"{self.action:<6}", self.path, f"rule={self.rule}"]
        if self.detail:
            bits.append(self.detail)
        if self.head:
            bits.append(f"head={self.head[:8]}")
        if self.branch:
            bits.append(f"branch={self.branch}")
        if self.ok is not None:
            bits.append("applied" if self.ok else "FAILED " + self.error)
        return "  ".join(bits)


def list_worktrees(repo: str) -> list[Worktree]:
    out = run(["git", "-C", repo, "worktree", "list", "--porcelain"],
              check=True).stdout
    trees: list[Worktree] = []
    cur: Worktree | None = None
    for line in out.splitlines():
        if line.startswith("worktree "):
            cur = Worktree(path=line[len("worktree "):], main=not trees)
            trees.append(cur)
        elif cur is None:
            continue
        elif line.startswith("HEAD "):
            cur.head = line[5:]
        elif line.startswith("branch "):
            cur.branch = line[7:]
        elif line.startswith("locked"):
            cur.locked = line[6:].strip() or "locked"
    return trees


def merged_commits(repo: str, trunk: str) -> set[str]:
    """Every commit reachable from trunk.  One call instead of n merge-bases."""
    proc = run(["git", "-C", repo, "rev-list", trunk], timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"cannot read trunk {trunk}: {proc.stderr.strip()}")
    return set(proc.stdout.split())


def is_build_path(entry: str) -> bool:
    entry = entry.strip().rstrip("/")
    if not entry:
        return False
    first = entry.split("/")[0]
    return bool(BUILD_DIRS.match(first)) or first in BUILD_FILES


def build_activity(path: str, window: float) -> list[str]:
    """Build markers inside this worktree touched within `window` seconds.

    Only a *configured* build directory counts as busy.  A directory named
    ``build/`` holding a stray object file has a fresh mtime because it was just
    created, which is not a build; a directory holding ``build.ninja`` or
    ``CMakeCache.txt`` whose marker files were written a moment ago is.
    """
    now = time.time()
    fresh: list[str] = []
    try:
        entries = list(os.scandir(path))
    except OSError:
        return fresh
    for entry in entries:
        if not entry.is_dir() or not is_build_path(entry.name):
            continue
        candidates = [os.path.join(entry.path, marker) for marker in BUILD_MARKERS
                      if os.path.exists(os.path.join(entry.path, marker))]
        for probe in candidates:
            try:
                age = now - os.stat(probe).st_mtime
            except OSError:
                continue
            # A marker dated in the near future is clock skew, not idleness.
            if abs(age) <= window:
                fresh.append(os.path.relpath(probe, path).replace("\\", "/"))
                break
    return fresh


def crlf_only_diff(worktree: str) -> bool:
    """True when every tracked change is a carriage-return difference.

    ``core.autocrlf`` is off in CI and in the workers, so a checkout written by
    a CRLF-emitting tool looks dirty while holding no new content.  That is not
    somebody's work; deleting it loses nothing.
    """
    for args in (["diff", "--quiet", "--ignore-cr-at-eol"],
                 ["diff", "--cached", "--quiet", "--ignore-cr-at-eol"]):
        proc = run(["git", "-C", worktree, *args], timeout=300)
        if proc.returncode not in (0, 1):
            return False
        if proc.returncode == 1:
            return False
    return True


def probe_path_activity(worktrees: list[Worktree], window: float,
                        exclude: set[str]) -> dict[str, list[str]]:
    """Map worktree path -> live build/test processes naming it.

    On a host where the process table cannot be read this returns {} and the
    caller reports that the probe was unavailable; build-marker freshness is
    still checked, so the decision never rests on a silent failure alone.
    """
    targets = {norm(w.path): w.path for w in worktrees if w.exists}
    found: dict[str, list[str]] = {}
    if os.name == "nt":
        ps = ("Get-CimInstance Win32_Process | "
              "Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress")
        proc = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                   timeout=120)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError(proc.stderr.strip()[:200] or "no process table")
        raw = json.loads(proc.stdout)
        rows = raw if isinstance(raw, list) else [raw]
        procs = [(int(r.get("ProcessId") or 0), (r.get("Name") or "").lower(),
                  r.get("CommandLine") or "") for r in rows]
    else:
        proc = run(["ps", "-eo", "pid=,args="], timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip()[:200] or "no process table")
        procs = []
        for line in proc.stdout.splitlines():
            head, _, args = line.strip().partition(" ")
            name = os.path.basename(args.split(" ")[0]) if args else ""
            procs.append((int(head or 0), name.lower(), args))
    me = os.getpid()
    for pid, name, cmd in procs:
        if pid == me or not cmd or name not in BUILD_PROCESSES:
            continue
        flat = cmd.replace("\\", "/").lower()
        for key, original in targets.items():
            if key in exclude or key not in flat:
                continue
            found.setdefault(original, []).append(f"pid={pid} name={name}")
    return found


def decide(trees: list[Worktree], merged: set[str], *, trunk: str,
           local_branches: bool, busy_processes: dict[str, list[str]]) -> list[Decision]:
    by_path = {norm(t.path): t for t in trees}
    paths = sorted(by_path)
    decisions: list[Decision] = []

    def keep(t: Worktree, rule: str, detail: str = "") -> None:
        decisions.append(Decision(t.path, KEEP, rule, detail, head=t.head,
                                  branch=t.branch))

    for t in trees:
        mine = norm(t.path)

        if t.main:
            keep(t, "primary", "main worktree is never touched")
            continue
        if t.locked:
            keep(t, "locked", t.locked)
            continue

        inside = [p for p in paths if p != mine and p.startswith(mine + "/")]
        if inside:
            keep(t, "nested-children",
                 f"{len(inside)} registered worktree(s) inside this path")
            continue
        parent = [p for p in paths if p != mine and mine.startswith(p + "/")]
        if parent:
            keep(t, "nested-in-parent", f"inside {by_path[parent[0]].path}")
            continue

        if not t.exists:
            decisions.append(Decision(t.path, PRUNE, "missing-directory",
                                      "registration only; branch ref survives",
                                      head=t.head, branch=t.branch))
            continue

        if t.busy:
            keep(t, "active-build", t.busy[0])
            continue
        if busy_processes.get(t.path):
            keep(t, "busy-process", busy_processes[t.path][0])
            continue

        if t.status_error:
            keep(t, "status-unreadable", t.status_error)
            continue

        tracked = [s for s in t.status if s[:2].strip() and s[:2] != "??"]
        untracked = [s[3:].strip() for s in t.status if s.startswith("??")]
        source_untracked = [u for u in untracked if not is_build_path(u)]
        if tracked and not crlf_only_diff(t.path):
            keep(t, "dirty-tracked", f"{len(tracked)} changed file(s)")
            continue
        if source_untracked:
            keep(t, "dirty-untracked",
                 f"{len(source_untracked)} untracked source path(s), first={source_untracked[0]}")
            continue

        if t.head not in merged:
            keep(t, "unmerged", f"HEAD not in {trunk}")
            continue

        if t.branch and t.branch.startswith("refs/heads/") and not local_branches:
            decisions.append(Decision(
                t.path, SKIP, "local-branch",
                f"{t.branch[len('refs/heads/'):]} needs --local-branches",
                head=t.head, branch=t.branch))
            continue

        build_only = [s[3:].strip() for s in t.status if s.startswith("??")]
        detail = ("clean" if not t.status
                  else "dirt is not source: " + ", ".join(
                      (build_only or ["carriage-return-only"])[:3]))
        decisions.append(Decision(
            t.path, REMOVE, "clean-merged", detail, force=bool(t.status),
            head=t.head, branch=t.branch))
    return decisions


def guard(repo: str, decision: Decision) -> str:
    """Re-read the registry immediately before acting.

    The fleet is live: another agent can create, lock or dirty a worktree
    between the plan and the action.  If anything moved, refuse.
    """
    trees = list_worktrees(repo)
    me = norm(decision.path)
    live = {norm(t.path): t for t in trees}
    target = live.get(me)
    if target is None:
        return "registration vanished"
    if target.locked:
        return f"now locked ({target.locked})"
    for other in live:
        if other != me and (other.startswith(me + "/") or me.startswith(other + "/")):
            return "now nested with another registered worktree"
    if os.path.isdir(decision.path):
        proc = run(["git", "-C", decision.path, "status", "--porcelain"], timeout=180)
        if proc.returncode != 0:
            return f"status unreadable: {proc.stderr.strip()[:120]}"
        dirty = proc.stdout.splitlines()
        if dirty:
            if not decision.force:
                return "now dirty"
            # A forced removal was planned for build output or a carriage-return
            # difference only.  Re-check both: new source must stop the removal.
            non_build = [s for s in dirty
                         if s.startswith("??") and not is_build_path(s[3:].strip())]
            if non_build:
                return f"now dirty with source: {non_build[0][3:].strip()}"
            tracked = [s for s in dirty if not s.startswith("??")]
            if tracked and not crlf_only_diff(decision.path):
                return "now dirty with tracked edits"
    return ""


def apply_decisions(repo: str, decisions: list[Decision]) -> int:
    failures = 0
    pruned_any = False
    cwd = os.getcwd()
    os.chdir(repo)  # never run remove from inside the tree being removed
    for d in decisions:
        if d.action not in (REMOVE, PRUNE):
            continue
        refusal = guard(repo, d)
        if refusal:
            d.ok = False
            d.error = refusal
            failures += 1
            print(d.line(), flush=True)
            continue
        if d.action == REMOVE:
            args = ["git", "-C", repo, "worktree", "remove"]
            if d.force:
                args.append("--force")  # build output only; never -f -f
            args.append(d.path)
            proc = run(args, timeout=600)
            if proc.returncode != 0:
                d.ok = False
                d.error = (proc.stderr or proc.stdout).strip()[:200]
                failures += 1
            else:
                d.ok = True
        else:
            pruned_any = True
            d.ok = True
        print(d.line(), flush=True)
    os.chdir(cwd)
    if pruned_any:
        # `prune` only drops entries whose directory is gone; locked entries and
        # live directories are checked by git itself.
        proc = run(["git", "-C", repo, "worktree", "prune", "--expire=now", "--verbose"],
                   timeout=300)
        if proc.returncode != 0:
            failures += 1
            print(f"prune FAILED: {proc.stderr.strip()[:200]}", flush=True)
        else:
            print(f"prune: {proc.stdout.strip() or 'no output'}", flush=True)
    return failures


def summarise(decisions: list[Decision], total: int, dry: bool) -> None:
    counts: dict[str, int] = {}
    for d in decisions:
        counts[d.rule] = counts.get(d.rule, 0) + 1
    actions: dict[str, int] = {}
    for d in decisions:
        actions[d.action] = actions.get(d.action, 0) + 1
    print("")
    print(f"worktrees: {total}  " + "  ".join(
        f"{k.lower()}: {actions.get(k, 0)}" for k in (REMOVE, PRUNE, SKIP, KEEP)))
    print("rules: " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    # A keep is only useful with its reason: the grouped line answers "how many
    # does this run leave alone, and on which rule" without reading every line.
    kept = "  ".join(
        f"kept-{label}: " + str(sum(counts.get(rule, 0) for rule in rules))
        for label, rules in KEPT_BY_RULE)
    reclaimable = actions.get(REMOVE, 0) + actions.get(PRUNE, 0)
    print(f"{kept}  reclaimable: {reclaimable} "
          f"(remove {actions.get(REMOVE, 0)}, prune {actions.get(PRUNE, 0)})")
    if dry:
        plan = actions.get(REMOVE, 0) + actions.get(PRUNE, 0)
        print(f"dry-run: {plan} action(s) planned, nothing was changed "
              f"(pass --apply to act)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Reclaim stale git worktree registrations (dry-run by default).")
    ap.add_argument("--repo", default=".", help="any worktree of the repository")
    ap.add_argument("--trunk", default=TRUNK_DEFAULT,
                    help=f"ref whose history counts as merged (default {TRUNK_DEFAULT})")
    ap.add_argument("--apply", action="store_true", help="actually remove/prune")
    ap.add_argument("--dry-run", action="store_true", help="the default; explicit no-op")
    ap.add_argument("--local-branches", action="store_true",
                    help="allow removing worktrees on local refs/heads/* branches")
    ap.add_argument("--busy-window", type=int, default=BUSY_WINDOW_DEFAULT,
                    help="seconds a build marker stays 'busy' (default 3600)")
    ap.add_argument("--jobs", type=int, default=8, help="parallel git status probes")
    ap.add_argument("--json", dest="json_path", help="write the plan as JSON")
    ap.add_argument("--quiet", action="store_true", help="only print actions, not keeps")
    args = ap.parse_args(argv)

    repo = os.path.abspath(args.repo)
    if run(["git", "-C", repo, "rev-parse", "--git-dir"]).returncode != 0:
        print(f"not a git repository: {repo}", file=sys.stderr)
        return 2
    try:
        merged = merged_commits(repo, args.trunk)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    trees = list_worktrees(repo)
    main_path = norm(trees[0].path) if trees else ""
    for t in trees:
        t.exists = os.path.isdir(t.path)

    def probe(t: Worktree) -> None:
        if not t.exists or t.path and norm(t.path) == main_path:
            return
        proc = run(["git", "-C", t.path, "status", "--porcelain"], timeout=180)
        if proc.returncode != 0:
            t.status_error = (proc.stderr or proc.stdout).strip()[:160] or "status failed"
            return
        t.status = proc.stdout.splitlines()
        t.build_dirt = [s[3:].strip() for s in t.status if s.startswith("??")]
        t.busy = build_activity(t.path, args.busy_window)

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(probe, [t for t in trees if t.exists]))

    exclude = {main_path}
    try:
        busy_processes = probe_path_activity(trees, args.busy_window, exclude)
    except Exception as exc:  # noqa: BLE001 - a failed probe is reported, not hidden
        print(f"note: process probe unavailable ({exc}); build-marker freshness still used",
              file=sys.stderr)
        busy_processes = {}

    decisions = decide(trees, merged, trunk=args.trunk,
                       local_branches=args.local_branches,
                       busy_processes=busy_processes)
    for d in decisions:
        if args.quiet and d.action == KEEP:
            continue
        print(d.line(), flush=True)
    summarise(decisions, len(trees), dry=not args.apply)

    if args.json_path:
        write_plan(args.json_path, repo, args.trunk, len(trees), decisions)

    if not args.apply:
        return 0
    failures = apply_decisions(repo, decisions)
    remaining = len(list_worktrees(repo))
    removed = sum(1 for d in decisions if d.action == REMOVE and d.ok)
    arrivals = remaining - len(trees) + removed
    print(f"after: {remaining} worktrees registered  "
          f"(removed {removed}, net {remaining - len(trees):+d}, "
          f"concurrent registrations during this run: {max(arrivals, 0)})")
    if args.json_path:
        write_plan(args.json_path, repo, args.trunk, len(trees), decisions,
                   remaining=remaining)
    return 1 if failures else 0


def write_plan(path: str, repo: str, trunk: str, total: int,
               decisions: list[Decision], remaining: int | None = None) -> None:
    payload = {
        "repo": repo,
        "trunk": trunk,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "total": total,
        "remaining": remaining,
        "decisions": [d.__dict__ for d in decisions],
    }
    Path(path).write_text(json.dumps(payload, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
