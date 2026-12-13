#!/usr/bin/env python3
"""Per-label median of every stage mark, plus the derived intervals.

Usage: stage_table.py campA.json [campA2.json ...]
Reads classic_startup_measure.py JSON, prints one table per file so the three
arms can be laid side by side.
"""
import json
import statistics as st
import sys

ORDER = ["gui_app_constructed", "instance_guard", "engine_created",
         "engine_context_ready", "qml_root", "launcher", "main_qml_loaded",
         "window_visible", "quick_controls_created", "settings_created",
         "event_loop_enter", "frame.first"]


def main(paths):
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            report = json.load(fh)
        runs = [r for r in report["runs"] if r["condition"] == report["conditions"][0]]
        labels = []
        for r in runs:
            if r["label"] not in labels:
                labels.append(r["label"])
        print(f"\n== {path} ({report['conditions'][0]}, n per label "
              f"{report['runs_per_condition']})")
        header = f"{'stage':24s}" + "".join(f"{l:>12s}" for l in labels)
        print(header)
        for stage in ORDER:
            cells = []
            for label in labels:
                vals = [r["stage_ms"][stage] for r in runs
                        if r["label"] == label and stage in r["stage_ms"]]
                cells.append(f"{st.median(vals):12.1f}" if vals else f"{'-':>12s}")
            print(f"{stage:24s}" + "".join(cells))
        print(f"{'derived':24s}" + "".join(f"{l:>12s}" for l in labels))
        derived = {
            "engine.load": lambda s: s["main_qml_loaded"] - s["engine_context_ready"],
            "panel leg": lambda s: s["event_loop_enter"] - s["main_qml_loaded"],
            "frame leg": lambda s: s["frame.first"] - s["event_loop_enter"],
            "pre_main": lambda s: None,
        }
        for name, fn in derived.items():
            cells = []
            for label in labels:
                if name == "pre_main":
                    vals = [r["pre_main_ms"] for r in runs if r["label"] == label]
                else:
                    vals = [fn(r["stage_ms"]) for r in runs if r["label"] == label]
                cells.append(f"{st.median(vals):12.1f}")
            print(f"{name:24s}" + "".join(cells))


if __name__ == "__main__":
    main(sys.argv[1:])
