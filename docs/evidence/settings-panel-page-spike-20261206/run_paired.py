#!/usr/bin/env python3
"""Paired arm runner for the settings page-surface probe.

Each invocation is a fresh process (the cold QML compile), and inside it the
probe builds the panel in a fresh QQmlEngine per run. Arms alternate A,B,C,D /
D,C,B,A per invocation so a drift in host load lands on both sides.

SYNTHETIC_OFFSCREEN_HOST: source QML, offscreen platform, Windows host. The
guest's compiled shell and its cached QML are a different regime; only the
paired difference between arms is read here.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import statistics as st
import subprocess
import sys

ROOT = Path(r"C:/Users/X1/scratch/settings-page-probe")
EXE = ROOT / "build" / "settings_page_probe.exe"
SPIKE = Path(r"C:/Users/X1/scratch/wt-settings-page-spike-20261206/"
             r"prototype/classic/SettingsPanel.qml")
BASE = ROOT / "base" / "SettingsPanel.qml"

ARMS = {
    "A_base_page": (BASE, "page"),
    "B_spike_page": (SPIKE, "page"),
    "C_spike_none": (SPIKE, "none"),
    "D_base_none": (BASE, "none"),
}

ENV = dict(os.environ)
ENV["QT_QPA_PLATFORM"] = "offscreen"
ENV["PATH"] = r"C:/msys64/ucrt64/bin;" + ENV.get("PATH", "")


def run_arm(qml: Path, target: str, runs: int) -> dict:
    proc = subprocess.run(
        [str(EXE), "--qml", str(qml), "--target", target,
         "--runs", str(runs)],
        capture_output=True, text=True, env=ENV, timeout=300,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode != 0:
        raise SystemExit("probe failed for %s/%s: %s" %
                         (qml, target, proc.stderr[-800:]))
    return json.loads(proc.stdout)


def main() -> int:
    invocations = int(sys.argv[1]) if len(sys.argv) > 1 else 9
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    order = list(ARMS)
    records = {name: {"create": [], "open": [], "reopen": [], "items": set()}
               for name in ARMS}
    log = []
    for index in range(invocations):
        sequence = order if index % 2 == 0 else list(reversed(order))
        for name in sequence:
            qml, target = ARMS[name]
            report = run_arm(qml, target, runs)
            records[name]["create"].append(report["median_create_ms"])
            records[name]["open"].append(report["median_open_ms"])
            records[name]["reopen"].append(report["median_reopen_ms"])
            records[name]["items"].add(report["items"])
            log.append({"invocation": index, "arm": name, **report})
            print("%2d %-13s create=%8.2f open=%6.2f items=%d"
                  % (index, name, report["median_create_ms"],
                     report["median_open_ms"], report["items"]))

    summary = {}
    for name, data in records.items():
        summary[name] = {
            "label": "SYNTHETIC_OFFSCREEN_HOST",
            "invocations": len(data["create"]),
            "median_create_ms": round(st.median(data["create"]), 2),
            "median_open_ms": round(st.median(data["open"]), 2),
            "median_reopen_ms": round(st.median(data["reopen"]), 2),
            "min_create_ms": round(min(data["create"]), 2),
            "min_open_ms": round(min(data["open"]), 2),
            "items": sorted(data["items"]),
        }

    # Paired per-invocation differences: same host state, adjacent runs. The
    # median of the deltas is the claim; the sign count says how often it
    # repeated.
    paired = {}
    for left, right in (("B_spike_page", "A_base_page"),
                        ("C_spike_none", "D_base_none")):
        dc = [b - a for b, a in zip(records[left]["create"],
                                    records[right]["create"])]
        do = [b - a for b, a in zip(records[left]["open"],
                                    records[right]["open"])]
        dr = [b - a for b, a in zip(records[left]["reopen"],
                                    records[right]["reopen"])]
        paired["%s_minus_%s" % (left, right)] = {
            "label": "SYNTHETIC_OFFSCREEN_HOST",
            "n": len(dc),
            "median_create_delta_ms": round(st.median(dc), 2),
            "median_open_delta_ms": round(st.median(do), 2),
            "median_reopen_delta_ms": round(st.median(dr), 2),
            "create_delta_nonpositive": sum(1 for v in dc if v <= 0),
            "open_delta_nonpositive": sum(1 for v in do if v <= 0),
            "reopen_delta_nonpositive": sum(1 for v in dr if v <= 0),
        }

    payload = {"label": "SYNTHETIC_OFFSCREEN_HOST",
               "runs_per_invocation": runs,
               "summary": summary,
               "paired": paired,
               "records": log}
    out = ROOT / "paired.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
