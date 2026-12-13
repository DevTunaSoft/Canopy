"""Render the 6-outcome matrix from load_matrix_results.jsonl as Markdown."""
import json
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
rows = [json.loads(line) for line in
        (ROOT / "scratch" / "load_matrix_results.jsonl").read_text(
            encoding="utf-8").splitlines() if line.strip()]

order = []
for row in rows:
    if row["module"] not in order:
        order.append(row["module"])

def short(module):
    return module.split(".")[-1]

print("| module | idle 1 | idle 2 | idle 3 | load 1 | load 2 | load 3 |")
print("|---|---|---|---|---|---|---|")
for module in order:
    cells = {}
    for row in rows:
        if row["module"] != module:
            continue
        cells[(row["mode"], row["repeat"])] = "%s, %.0f s" % (
            row["verdict"], row["elapsed_s"])
    line = ["`%s`" % short(module)]
    for mode in ("idle", "load"):
        for repeat in (1, 2, 3):
            line.append(cells.get((mode, repeat), "—"))
    print("| " + " | ".join(line) + " |")

print()
for module in order:
    for mode in ("idle", "load"):
        times = [row["elapsed_s"] for row in rows
                 if row["module"] == module and row["mode"] == mode]
        if times:
            print("%s %s: min %.0f s max %.0f s" % (
                short(module), mode, min(times), max(times)))
