"""Extract revisions and compute per-change deltas with both counters.

Compares the gate's own ``module_cost`` against ``tools/qa/suite_growth.py``'s
duplicated ``_statement_lines``/``_methods`` on the same trees, and reports the
per-change deltas the landed tool would print (without spawning one ``git show``
per module).
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_c100_suite_duration_budget import module_cost  # noqa: E402
from tools.qa.suite_growth import _methods, _statement_lines  # noqa: E402

CACHE = ROOT / "scratch" / "revcosts.json"


def extract(rev: str) -> Path:
    dest = ROOT / "scratch" / "revs3" / rev.replace("^", "_").replace("=", "_")
    if not (dest / "tests").is_dir():
        dest.mkdir(parents=True, exist_ok=True)
        arch = subprocess.run(
            ["git", "archive", "--format=tar", rev, "tests"], cwd=ROOT, capture_output=True, check=True
        ).stdout
        with tarfile.open(fileobj=io.BytesIO(arch)) as tar:
            tar.extractall(dest)
    return dest / "tests"


def costs(rev: str) -> dict[str, list[int]]:
    files = sorted(extract(rev).glob("*.py"))
    out = {}
    for path in files:
        tree = ast.parse(path.read_bytes().decode("utf-8-sig"), filename=str(path))
        cost = module_cost(path)
        assert (cost.code_lines, cost.test_methods) == (_statement_lines(tree), _methods(tree)), path.name
        out[path.name] = [cost.code_lines, cost.test_methods]
    return out


def main() -> None:
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    revs = sys.argv[1:]
    for rev in revs:
        if rev not in cache:
            cache[rev] = costs(rev)
            CACHE.write_text(json.dumps(cache))
        rows = cache[rev]
        print(f"{rev:12} lines={sum(v[0] for v in rows.values()):6d} methods={sum(v[1] for v in rows.values()):6d} modules={len(rows)}")

    pairs = [("a4edc667", "c9214e80", "#1044"), ("042eeec6", "adb1102", "#877"),
             ("c46f64a5", "754fdcbb", "#1284"), ("c7f07dff", "98c18f7f", "#1282"),
             ("65de4fbd^1", "65de4fbd", "#1287")]
    for base, head, label in pairs:
        if base not in cache or head not in cache:
            continue
        b, h = cache[base], cache[head]
        dl = sum(h.get(k, [0, 0])[0] - b.get(k, [0, 0])[0] for k in set(b) | set(h))
        dm = sum(h.get(k, [0, 0])[1] - b.get(k, [0, 0])[1] for k in set(b) | set(h))
        print(f"{label:6} {base} -> {head}: {dl:+5d} lines {dm:+5d} methods")


if __name__ == "__main__":
    main()
