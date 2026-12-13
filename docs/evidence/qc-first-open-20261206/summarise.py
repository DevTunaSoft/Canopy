"""Summarise one measure.py JSON: per interval, n, median, min/max, and the
paired per-cycle delta when two labels are present. Prints only; the numbers in
the evidence file are copied from this output."""
from __future__ import annotations

import json
import statistics
import sys

INTERVALS = {
    "first_open": ("panel_open_end", "panel_open_begin"),
    "visible": ("panel_open_frame", "panel_open_begin"),
    "build": ("qc_ordered", "qc_build_begin"),
    "component": ("qc_component_ready", "qc_build_begin"),
    "instantiate": ("qc_instantiated", "qc_component_ready"),
    "order": ("qc_ordered", "qc_instantiated"),
    "status": ("qc_open_done", "qc_open_enter"),
    "probe": ("qc_probe_done", "qc_probe_begin"),
    "rows": ("qc_open_done", "qc_probe_done"),
    "enter": ("qc_open_enter", "panel_open_begin"),
    "paint": ("panel_open_frame", "panel_open_end"),
}


def by_label(runs, key):
    out = {}
    for run in runs:
        stages = run["stage_ms"]
        if key[0] in stages and key[1] in stages:
            out.setdefault(run["label"], {})[run["cycle"]] = stages[key[0]] - stages[key[1]]
    return out


def main(path):
    data = json.load(open(path))
    runs = data["runs"]
    labels = sorted({r["label"] for r in runs})
    loads = [int(r["host_load_percent"]) for r in runs
             if str(r.get("host_load_percent", "")).isdigit()]
    print(f"{path}: runs={len(runs)} labels={labels} "
          f"load min/median/max={min(loads) if loads else '-'}/"
          f"{statistics.median(loads) if loads else '-'}/{max(loads) if loads else '-'}")
    for name, key in INTERVALS.items():
        table = by_label(runs, key)
        if not table:
            continue
        print(f"\n{name}")
        for label in labels:
            vals = list(table.get(label, {}).values())
            if not vals:
                continue
            spread = f"{min(vals)}/{statistics.median(vals)}/{max(vals)}"
            print(f"  {label:6s} n={len(vals)} min/median/max={spread}  {sorted(vals)}")
        if len(labels) == 2:
            a, b = labels
            shared = sorted(set(table.get(a, {})) & set(table.get(b, {})))
            if shared:
                deltas = [table[b][c] - table[a][c] for c in shared]
                print(f"  paired {b}-{a}: median={statistics.median(deltas):+.1f} "
                      f"mean={statistics.fmean(deltas):+.1f} "
                      f"range=[{min(deltas):+d},{max(deltas):+d}] "
                      f"+{sum(1 for d in deltas if d > 0)}/-{sum(1 for d in deltas if d < 0)} "
                      f"{deltas}")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        main(arg)
        print("=" * 70)
