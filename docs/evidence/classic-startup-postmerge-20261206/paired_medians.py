#!/usr/bin/env python3
"""Turn classic_startup_measure.py JSON into the intervals and paired diffs.

Intervals (all from the child's StageClock, ms since entry to main):
  engine_load      = main_qml_loaded  - engine_context_ready
  panel_leg        = event_loop_enter - main_qml_loaded   (the #1164 win)
  frame_leg        = frame.first      - event_loop_enter
  first_frame      = frame.first
  wall_first_frame = wall_ms
"""
import json
import statistics as st
import sys


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def interval(run, name):
    s = run["stage_ms"]
    return {
        "engine_load": lambda: s["main_qml_loaded"] - s["engine_context_ready"],
        "panel_leg": lambda: s["event_loop_enter"] - s["main_qml_loaded"],
        "frame_leg": lambda: s["frame.first"] - s["event_loop_enter"],
        "first_frame": lambda: s["frame.first"],
        "wall": lambda: run["wall_ms"],
        "pre_main": lambda: run["pre_main_ms"],
        "visible_to_frame": lambda: (s["frame.first"] - s["window_visible"]
                                     if "window_visible" in s else None),
        "qc_created": lambda: s.get("quick_controls_created"),
        "settings_created": lambda: s.get("settings_created"),
    }[name]()


def median(values):
    vals = [v for v in values if v is not None]
    return st.median(vals) if vals else None


def describe(report, names, condition="warm"):
    runs = [r for r in report["runs"] if r["condition"] == condition]
    labels = []
    for r in runs:
        if r["label"] not in labels:
            labels.append(r["label"])
    out = []
    for label in labels:
        rows = [r for r in runs if r["label"] == label]
        row = {"label": label, "n": len(rows)}
        for name in names:
            vals = [interval(r, name) for r in rows]
            present = [v for v in vals if v is not None]
            row[name] = median(vals)
            row[name + "_min"] = min(present) if present else None
            row[name + "_max"] = max(present) if present else None
            row[name + "_vals"] = vals
        out.append(row)
    return labels, out


def paired(report, label_a, label_b, name, condition="warm"):
    runs = [r for r in report["runs"] if r["condition"] == condition]
    labels = []
    for r in runs:
        if r["label"] not in labels:
            labels.append(r["label"])
    width = len(labels)
    cycles = len(runs) // width
    deltas = []
    for c in range(cycles):
        row = runs[c * width:(c + 1) * width]
        by = {r["label"]: r for r in row}
        if label_a not in by or label_b not in by:
            continue
        a = interval(by[label_a], name)
        b = interval(by[label_b], name)
        if a is None or b is None:
            continue
        deltas.append((b - a, c + 1))
    vals = [d for d, _ in deltas]
    if not vals:
        return None
    return {
        "n": len(vals),
        "median": st.median(vals),
        "mean": sum(vals) / len(vals),
        "min": min(vals),
        "max": max(vals),
        "positive": sum(1 for v in vals if v > 0),
        "negative": sum(1 for v in vals if v < 0),
        "zero": sum(1 for v in vals if v == 0),
        "vals": vals,
    }


def main(argv):
    report = load(argv[0])
    names = ["engine_load", "panel_leg", "frame_leg", "first_frame", "wall",
             "pre_main", "visible_to_frame", "qc_created", "settings_created"]
    conditions = sorted({r["condition"] for r in report["runs"]})
    for condition in conditions:
        labels, rows = describe(report, names, condition)
        print(f"\n=== {condition} ({argv[0]}) labels: {labels}")
        header = f"{'label':10s} {'n':>3s} " + " ".join(f"{n:>10s}" for n in
                                                        ["engine_load", "panel_leg",
                                                         "frame_leg", "frame.first",
                                                         "wall"])
        print(header)
        for row in rows:
            cells = []
            for n in ["engine_load", "panel_leg", "frame_leg", "first_frame", "wall"]:
                v = row[n]
                cells.append(f"{v:10.1f}" if isinstance(v, (int, float)) else f"{str(v):>10s}")
            print(f"{row['label']:10s} {row['n']:3d} " + " ".join(cells))
        for row in rows:
            print(f"  {row['label']}: engine_load vals {row['engine_load_vals']}")
            print(f"  {row['label']}: panel_leg   vals {row['panel_leg_vals']}")
            print(f"  {row['label']}: first_frame vals {row['first_frame_vals']}")
            qc = row["qc_created_vals"]
            sc = row["settings_created_vals"]
            print(f"  {row['label']}: qc_created {qc} settings_created {sc}")
    # paired diffs for every label pair, B-A
    labels = []
    for r in report["runs"]:
        if r["label"] not in labels:
            labels.append(r["label"])
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            a, b = labels[i], labels[j]
            print(f"\n--- paired {b} - {a} (positive = {b} slower)")
            for name in ["engine_load", "panel_leg", "frame_leg", "first_frame", "wall"]:
                p = paired(report, a, b, name, condition=report["conditions"][0])
                if p:
                    print(f"  {name:11s} n={p['n']:2d} median={p['median']:+7.1f} "
                          f"mean={p['mean']:+7.1f} range=[{p['min']:+6.1f},{p['max']:+6.1f}] "
                          f"+{p['positive']}/-{p['negative']}/0:{p['zero']}")
                    print(f"              vals={[round(v,1) for v in p['vals']]}")


if __name__ == "__main__":
    main(sys.argv[1:])
