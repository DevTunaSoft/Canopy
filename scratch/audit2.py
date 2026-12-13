"""Re-measure the suite budget instrument's subject on the current trunk scope.

Scope: every ``tests/*.py`` (653 modules, test + support), exactly what
``collect_suite_cost`` prices since #1290.  Prints one JSON blob to stdout and
appends the same blob to scratch/audit2.jsonl.

Read-only: reads the tree, writes only its own JSON.
"""
from __future__ import annotations

import ast
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_c100_suite_duration_budget import (  # noqa: E402
    _iter_statements,
    collect_suite_cost,
    count_code_lines,
    count_test_methods,
)

FIXTURE_NAMES = {
    "setUp", "tearDown", "setUpClass", "tearDownClass", "setUpModule", "tearDownModule",
}


def walk_functions(node, prefix=""):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = f"{prefix}{child.name}"
            yield name, child
            yield from walk_functions(child, name + ".")
        elif isinstance(child, ast.ClassDef):
            yield from walk_functions(child, f"{prefix}{child.name}.")
        else:
            yield from walk_functions(child, prefix)


def call_names(func):
    out = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute):
                out.add(f.attr)
    return out


def analyse_module(path: Path):
    tree = ast.parse(path.read_bytes().decode("utf-8-sig"), filename=str(path))
    stmts = list(_iter_statements(iter(tree.body)))
    total = count_code_lines(tree)
    methods = count_test_methods(tree)
    funcs = dict(walk_functions(tree))
    func_lines = {q: {s.lineno for s in _iter_statements(iter(fn.body))} for q, fn in funcs.items()}

    test_lines, fixture_lines, helper_lines = set(), set(), set()
    for qname, lines in func_lines.items():
        short = qname.rsplit(".", 1)[-1]
        if short.startswith("test"):
            test_lines |= lines
        elif short in FIXTURE_NAMES:
            fixture_lines |= lines
        else:
            helper_lines |= lines

    claimed = test_lines | fixture_lines | helper_lines
    module_level = {stmt.lineno for stmt in stmts} - claimed
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            module_level.discard(node.lineno)
    return {
        "name": path.name,
        "total": total,
        "methods": methods,
        "test_lines": len(test_lines),
        "fixture_lines": len(fixture_lines),
        "helper_lines": len(helper_lines),
        "module_level": len(module_level),
    }


def reachable_count(path: Path):
    tree = ast.parse(path.read_bytes().decode("utf-8-sig"), filename=str(path))
    funcs = dict(walk_functions(tree))
    by_short = defaultdict(list)
    for q, _fn in funcs.items():
        by_short[q.rsplit(".", 1)[-1]].append(q)
    roots = [q for q in funcs if q.rsplit(".", 1)[-1].startswith("test")]
    roots += [q for q in funcs if q.rsplit(".", 1)[-1] in FIXTURE_NAMES]
    seen, stack = set(), list(roots)
    while stack:
        q = stack.pop()
        if q in seen or q not in funcs:
            continue
        seen.add(q)
        for name in call_names(funcs[q]):
            for target in by_short.get(name, ()):
                if target not in seen:
                    stack.append(target)
    lines = set()
    for q in seen:
        lines |= {s.lineno for s in _iter_statements(iter(funcs[q].body))}
    return {"name": path.name, "total": count_code_lines(tree), "reachable": len(lines)}


def normalise(func: ast.AST) -> str:
    node = ast.parse(ast.unparse(func)).body[0]
    for n in ast.walk(node):
        for field in ("id", "attr", "arg", "name"):
            if hasattr(n, field) and isinstance(getattr(n, field), str):
                setattr(n, field, "_")
    for n in ast.walk(node):
        if isinstance(n, ast.Constant):
            n.value = "_"
    return ast.dump(node)


def duplication_scan(paths):
    shapes = Counter()
    lines_by_shape = {}
    for path in paths:
        tree = ast.parse(path.read_bytes().decode("utf-8-sig"), filename=str(path))
        for q, fn in walk_functions(tree):
            if not q.rsplit(".", 1)[-1].startswith("test"):
                continue
            shape = normalise(fn)
            n = len({s.lineno for s in _iter_statements(iter(fn.body))})
            shapes[shape] += 1
            lines_by_shape[shape] = n
    repeated_mass = sum(lines_by_shape[s] * (c - 1) for s, c in shapes.items() if c > 1)
    groups = sorted(((c, lines_by_shape[s]) for s, c in shapes.items() if c > 1), reverse=True)
    return {
        "test_functions": sum(shapes.values()),
        "distinct_shapes": len(shapes),
        "repeated_test_line_mass": repeated_mass,
        "top_groups": groups[:12],
    }


def main():
    paths = sorted((ROOT / "tests").glob("*.py"))
    rows = [analyse_module(p) for p in paths]
    total = sum(r["total"] for r in rows)
    agg = {k: sum(r[k] for r in rows) for k in ("test_lines", "fixture_lines", "helper_lines", "module_level", "methods")}
    cost = collect_suite_cost(ROOT)
    reach = [reachable_count(p) for p in paths]
    dup = duplication_scan(paths)
    out = {
        "modules": len(rows),
        "collector_total": cost.total_code_lines,
        "collector_methods": cost.total_test_methods,
        "suite_total": total,
        "breakdown": agg,
        "reachable_total": sum(r["reachable"] for r in reach),
        "reachable_abs": sum(r["total"] for r in reach),
        "duplication": dup,
        "support_modules": sum(1 for p in paths if not p.name.startswith("test_")),
        "support_lines": sum(r["total"] for r, p in zip(rows, paths) if not p.name.startswith("test_")),
    }
    out["non_test"] = total - agg["test_lines"]
    out["non_test_pct"] = round(100 * (total - agg["test_lines"]) / total, 1)
    out["reachable_pct"] = round(100 * out["reachable_total"] / out["reachable_abs"], 1)
    print(json.dumps(out, indent=2))
    with (ROOT / "scratch" / "audit2.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(out) + "\n")


if __name__ == "__main__":
    main()
