"""Measure the current-scope suite total at each revision, from git objects only.

Extracts ``tests/`` with ``git archive`` into a scratch dir per revision and runs
the gate's own ``collect_suite_cost`` on it, so the number is the one CI would
print at that revision under today's scope (#1290: every ``tests/*.py``).

Appends one JSON row per revision to scratch/rev_counts3.jsonl.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tarfile
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_c100_suite_duration_budget import (  # noqa: E402
    MAX_CODE_LINES,
    MAX_TEST_METHODS,
    collect_suite_cost,
)

OUT = ROOT / "scratch" / "revs3"


def measure(rev: str) -> dict:
    dest = OUT / rev.replace("^", "_")
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    arch = subprocess.run(
        ["git", "archive", "--format=tar", rev, "tests"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(arch)) as tar:
        tar.extractall(dest)
    cost = collect_suite_cost(dest)
    return {
        "rev": rev,
        "lines": cost.total_code_lines,
        "methods": cost.total_test_methods,
        "modules": len(cost.modules),
        "free_lines": MAX_CODE_LINES - cost.total_code_lines,
        "free_methods": MAX_TEST_METHODS - cost.total_test_methods,
    }


def main() -> None:
    for rev in sys.argv[1:]:
        row = measure(rev)
        print(
            f"{rev:12} lines={row['lines']:6d} methods={row['methods']:6d} "
            f"modules={row['modules']:3d} free={row['free_lines']:+6d}/{row['free_methods']:+5d}",
            flush=True,
        )
        with (ROOT / "scratch" / "rev_counts3.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
