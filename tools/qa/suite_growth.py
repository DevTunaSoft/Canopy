"""Suite growth for one change: how many counted statements a branch adds.

The suite budget (``tests/test_c100_suite_duration_budget.py``) answers "is the
tree too large".  It cannot answer "did *this* change make it larger", which is
the question that decides whether a PR should carry its own proof or wait for
someone else to reclaim room.  When that answer is only discovered by CI, work
queues behind a wall: today a feature PR was refused four times and needed two
reclaim PRs to land behind it.

This tool measures the delta directly.  It parses ``tests/*.py`` at two
revisions and reports, per module, the counted statements and test methods
added and removed, plus the total.  It never checks anything out: both sides
are read from the object database with ``git show``, so it is safe to run
against the shared worktree while a lander is mid-train.

    python tools/qa/suite_growth.py --base origin/integration/canopy-plasma6-20261127

Exit status is 0 when the growth is within ``--limit`` (default 250 counted
statements) or when the change shrinks the suite, and 1 when it exceeds it, so
a CI step or a lander gate can use it.  ``--limit 0`` reports without failing.

Growth is not a defect, and this tool does not pretend it is: the fair reading
is that a change bigger than the limit should say what it did with the room,
and that a change which adds tests for a real behaviour is worth its lines.
"""
from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

DEFAULT_BASE = "origin/integration/canopy-plasma6-20261127"
DEFAULT_LIMIT = 250


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], capture_output=True, text=True, timeout=120, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _statement_lines(tree: ast.Module) -> int:
    seen: set[int] = set()

    def walk(nodes) -> None:
        for node in nodes:
            if isinstance(node, ast.stmt):
                seen.add(node.lineno)
                for field in ("body", "orelse", "finalbody"):
                    walk(getattr(node, field, ()) or ())
                for handler in getattr(node, "handlers", ()) or ():
                    walk(handler.body)
                for case in getattr(node, "cases", ()) or ():
                    walk(case.body)
            elif isinstance(node, (ast.ExceptHandler, ast.match_case)):
                walk(node.body)

    walk(tree.body)
    return len(seen)


def _bases(tree: ast.Module) -> dict[str, list[str]]:
    return {
        node.name: [ast.unparse(b).rsplit(".", 1)[-1] for b in node.bases]
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    }


def _is_case(name: str, bases: dict[str, list[str]], seen: frozenset[str] = frozenset()) -> bool:
    if name in seen:
        return False
    for base in bases.get(name, ()):
        if base == "TestCase" or base.endswith("TestCase"):
            return True
        if base in bases and _is_case(base, bases, seen | {name}):
            return True
    return False


def _methods(tree: ast.Module) -> int:
    bases = _bases(tree)
    total = 0
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and _is_case(node.name, bases):
            total += sum(
                1
                for member in node.body
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                and member.name.startswith("test")
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            total += 1
    return total


def _measure(rev: str) -> dict[str, tuple[int, int]]:
    """Map module name -> (statement lines, test methods) at ``rev``."""
    listing = _git("ls-tree", "-r", "--name-only", rev, "--", "tests")
    measured: dict[str, tuple[int, int]] = {}
    for path in listing.splitlines():
        if not path.startswith("tests/") or not path.endswith(".py"):
            continue
        if path.count("/") != 1:
            continue
        source = _git("show", f"{rev}:{path}")
        if source.startswith("\ufeff"):
            source = source.lstrip("\ufeff")
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError as exc:
            raise SystemExit(f"{rev}:{path} does not parse: {exc}")
        measured[Path(path).name] = (_statement_lines(tree), _methods(tree))
    return measured


def _resolve(rev: str) -> str:
    return _git("rev-parse", "--verify", f"{rev}^{{commit}}").strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=DEFAULT_BASE, help=f"revision to compare from (default {DEFAULT_BASE})")
    parser.add_argument("--head", default="HEAD", help="revision to compare to (default HEAD)")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="fail above this many added statements; 0 to report only")
    parser.add_argument("--top", type=int, default=15, help="rows to print (default 15)")
    args = parser.parse_args(argv)

    base = _resolve(args.base)
    head = _resolve(args.head)
    before = _measure(base)
    after = _measure(head)

    rows = []
    for name in sorted(set(before) | set(after)):
        old_lines, old_methods = before.get(name, (0, 0))
        new_lines, new_methods = after.get(name, (0, 0))
        if (old_lines, old_methods) != (new_lines, new_methods):
            rows.append((new_lines - old_lines, new_methods - old_methods, name, old_lines, new_lines))

    total_lines = sum(row[0] for row in rows)
    total_methods = sum(row[1] for row in rows)
    rows.sort(key=lambda row: (-abs(row[0]), row[2]))

    print(f"base {base[:12]}  head {head[:12]}")
    print(f"{'delta':>7} {'methods':>7}  module")
    for delta, methods, name, old, new in rows[: args.top]:
        print(f"{delta:>+7} {methods:>+7}  {name} ({old} -> {new})")
    if len(rows) > args.top:
        print(f"... {len(rows) - args.top} more module(s) changed")

    verdict = "within" if args.limit <= 0 or total_lines <= args.limit else "over"
    print(f"\ntotal: {total_lines:+d} statements, {total_methods:+d} test methods")
    print(f"limit {args.limit}: {verdict}")

    if args.limit > 0 and total_lines > args.limit:
        print(
            f"this change adds {total_lines} counted statements, {total_lines - args.limit} "
            "over the per-change limit; reclaim room first or state what the growth buys",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
