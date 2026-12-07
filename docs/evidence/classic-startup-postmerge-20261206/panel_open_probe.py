#!/usr/bin/env python3
"""Driver for the measurement-only first-open probe (CANOPY_STARTUP_OPEN_PANEL).

Same discipline as tools/qa/classic_startup_measure.py: deterministic 520-entry
XDG fixture, same per-user state redirection, offscreen, labels alternate
round-robin, and every conclusion is a same-cycle paired difference.

Difference: one child is asked to press one panel's real keyboard entry point
once after the first frame, so the cost of the build that #1164 moved out of
startup is paid where it now happens. The child exits by itself.

Marks the probe build emits on the same StageClock (ms since entry to main):
  panel_open_begin       immediately before the QShortcut dispatch
  panel_open_end         immediately after it returns (build + attach done)
  panel_open_close_end   after the second dispatch closed it again
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import statistics as st
import subprocess
import sys
import threading
import time

MARKER = "CANOPY_STARTUP_STAGE "


def fixture_entry(index: int) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name=Fixture Application {index:03d}\n"
        f"Comment=Deterministic startup fixture entry {index:03d}\n"
        f"Exec=/snap/bin/fixture-app-{index:03d} %U\n"
        f"Icon=fixture-app-{index:03d}\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "StartupNotify=true\n"
        "X-GNOME-Autostart-enabled=false\n"
    )


def build_fixture(root: Path, human: int, snap: int) -> str:
    share = root / "usr" / "share" / "applications"
    snapd = root / "var" / "lib" / "snapd" / "desktop" / "applications"
    for directory in (share, snapd):
        directory.mkdir(parents=True, exist_ok=True)
        for stale in directory.glob("*.desktop"):
            stale.unlink()
    for index in range(human):
        (share / f"fixture-human-{index:03d}.desktop").write_text(
            fixture_entry(index), encoding="utf-8")
    for index in range(snap):
        (snapd / f"fixture-snap-{index:03d}.desktop").write_text(
            fixture_entry(human + index), encoding="utf-8")
    return (f"{(root / 'usr' / 'share').as_posix()}:"
            f"{(root / 'var' / 'lib' / 'snapd' / 'desktop').as_posix()}")


def run_once(binary: Path, env: dict, timeout: float) -> dict:
    started = time.perf_counter()
    child = subprocess.Popen(
        [str(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        env=env, cwd=str(binary.parent),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    expired = threading.Event()

    def expire():
        expired.set()
        if child.poll() is None:
            child.kill()

    watchdog = threading.Timer(timeout, expire)
    watchdog.daemon = True
    watchdog.start()
    stages, tail = {}, []
    try:
        assert child.stderr is not None
        for line in child.stderr:
            text = line.decode("utf-8", "replace").rstrip("\r\n")
            if text.startswith(MARKER):
                parts = text[len(MARKER):].split()
                if len(parts) == 2 and parts[1].isdigit():
                    stages.setdefault(parts[0], int(parts[1]))
            elif text:
                tail.append(text)
                del tail[:-10]
    finally:
        watchdog.cancel()
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
        if child.stderr is not None:
            child.stderr.close()
    wall = (time.perf_counter() - started) * 1000.0
    if expired.is_set():
        raise SystemExit(f"probe run expired after {timeout:.0f}s: {tail[-3:]}")
    if child.returncode != 0:
        raise SystemExit(f"probe run exited {child.returncode}: {tail[-3:]}")
    return {"stage_ms": stages, "wall_ms": round(wall, 1),
            "stderr_tail": tail[-3:]}


INTERVALS = {
    "first_open": ("panel_open_begin", "panel_open_end"),
    "close": ("panel_open_end", "panel_open_close_end"),
    "reopen": ("panel_reopen_begin", "panel_reopen_end"),
}


def interval(run, name):
    if name in INTERVALS:
        a, b = INTERVALS[name]
        s = run["stage_ms"]
        if a not in s or b not in s:
            return None
        return s[b] - s[a]
    return run["stage_ms"].get(name)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--binary", action="append", required=True, metavar="LABEL=PATH")
    p.add_argument("--panel", required=True, choices=["quick_controls", "settings"])
    p.add_argument("--runs", type=int, default=8)
    p.add_argument("--state-dir", required=True)
    p.add_argument("--qt-prefix", default="C:/msys64/ucrt64")
    p.add_argument("--timeout", type=float, default=90.0)
    p.add_argument("--json-out", required=True)
    args = p.parse_args(argv)

    binaries = []
    for spec in args.binary:
        label, path = spec.split("=", 1)
        binaries.append((label, Path(path).resolve()))

    work = Path(args.state_dir).resolve()
    xdg = build_fixture(work / "xdg-fixture", 120, 400)

    base = dict(os.environ)
    base["PATH"] = f"{Path(args.qt_prefix) / 'bin'}{os.pathsep}{base.get('PATH','')}"
    base["CANOPY_STARTUP_TIMING"] = "1"
    base["CANOPY_STARTUP_OPEN_PANEL"] = args.panel
    base["QT_QPA_PLATFORM"] = "offscreen"
    base["XDG_DATA_DIRS"] = xdg
    base.pop("CANOPY_STARTUP_OPEN_LAUNCHER", None)

    runs = []
    for index in range(args.runs * len(binaries)):
        label, binary = binaries[index % len(binaries)]
        state = work / "state"
        for sub in ("LocalAppData", "data"):
            (state / sub).mkdir(parents=True, exist_ok=True)
        env = dict(base)
        env["LOCALAPPDATA"] = str(state / "LocalAppData")
        env["XDG_DATA_HOME"] = str(state / "data")
        result = run_once(binary, env, args.timeout)
        result.update({"label": label, "cycle": index // len(binaries) + 1,
                       "panel": args.panel, "binary": str(binary)})
        runs.append(result)
        print(f"panel={args.panel:14s} cycle {result['cycle']:02d} {label:10s} "
              f"frame={result['stage_ms'].get('frame.first')} "
              f"first_open={interval(result,'first_open')} "
              f"close={interval(result,'close')} wall={result['wall_ms']}")
        sys.stdout.flush()

    report = {"tool": "canopy.panel-open-probe/1", "panel": args.panel,
              "runs": runs, "labels": [l for l, _ in binaries],
              "runs_per_label": args.runs}
    Path(args.json_out).write_text(json.dumps(report, indent=2) + "\n",
                                   encoding="utf-8")

    labels = [l for l, _ in binaries]
    for name in ["first_open", "close", "reopen"]:
        print(f"\n{args.panel} {name}")
        for label in labels:
            vals = [v for r in runs if r["label"] == label
                    for v in [interval(r, name)] if v is not None]
            if not vals:
                print(f"  {label:10s} (absent)")
                continue
            print(f"  {label:10s} n={len(vals)} median={st.median(vals):7.1f} "
                  f"range=[{min(vals)},{max(vals)}] vals={vals}")
        if len(labels) == 2:
            a, b = labels
            deltas = []
            for c in range(1, args.runs + 1):
                ra = next((r for r in runs if r["label"] == a and r["cycle"] == c), None)
                rb = next((r for r in runs if r["label"] == b and r["cycle"] == c), None)
                if not ra or not rb:
                    continue
                va, vb = interval(ra, name), interval(rb, name)
                if va is None or vb is None:
                    continue
                deltas.append(vb - va)
            if deltas:
                print(f"  paired {b} - {a}: median={st.median(deltas):+.1f} "
                      f"mean={sum(deltas)/len(deltas):+.1f} "
                      f"range=[{min(deltas):+.0f},{max(deltas):+.0f}] "
                      f"+{sum(1 for d in deltas if d>0)}/-"
                      f"{sum(1 for d in deltas if d<0)} vals={deltas}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
