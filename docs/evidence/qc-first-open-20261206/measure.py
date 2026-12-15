#!/usr/bin/env python3
"""Paired measurement driver for the idle host-panel warm-up.

Two modes, one discipline (same as tools/qa/classic_startup_measure.py): a
deterministic 520-entry XDG fixture, per-user state redirected, offscreen QPA,
labels alternate round-robin inside every cycle, and every conclusion is a
same-cycle paired difference. ``--reverse`` reverses the label order so a
position-inside-the-cycle effect cannot look like a winner.

``--mode startup``   spawn, read stages until the first presented frame, stop.
                     Answers: did the warm-up give back any first-frame time?
``--mode open``      spawn with CANOPY_STARTUP_OPEN_PANEL and
                     CANOPY_STARTUP_OPEN_DELAY_MS, let the child perform one
                     real open that many ms after the first frame and exit by
                     itself. Answers: what does that open cost, and how late did
                     the click arrive?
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
    return ("[Desktop Entry]\nType=Application\n"
            f"Name=Fixture Application {index:03d}\n"
            f"Comment=Deterministic startup fixture entry {index:03d}\n"
            f"Exec=/snap/bin/fixture-app-{index:03d} %U\n"
            f"Icon=fixture-app-{index:03d}\nTerminal=false\n"
            "Categories=Utility;\nStartupNotify=true\n"
            "X-GNOME-Autostart-enabled=false\n")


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


def run_once(binary: Path, env: dict, timeout: float, stop_at_frame: bool):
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
    stages: dict[str, int] = {}
    repeats: dict[str, int] = {}
    tail: list[str] = []
    try:
        assert child.stderr is not None
        for line in child.stderr:
            text = line.decode("utf-8", "replace").rstrip("\r\n")
            if text.startswith(MARKER):
                parts = text[len(MARKER):].split()
                if len(parts) == 2 and parts[1].isdigit():
                    stages.setdefault(parts[0], int(parts[1]))
                    repeats[parts[0]] = repeats.get(parts[0], 0) + 1
                    if stop_at_frame and parts[0] == "frame.first":
                        break
            elif text:
                tail.append(text)
                del tail[:-12]
    finally:
        watchdog.cancel()
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
        if child.stderr is not None:
            child.stderr.close()
    wall = (time.perf_counter() - started) * 1000.0
    if expired.is_set():
        raise SystemExit(f"run expired after {timeout:.0f}s: {tail[-3:]}")
    if stop_at_frame is False and child.returncode not in (0, None):
        raise SystemExit(f"child exited {child.returncode}: {tail[-3:]}")
    return {"stage_ms": stages, "stage_counts": repeats,
            "wall_ms": round(wall, 1), "stderr_tail": tail[-6:]}


INTERVALS = {
    "engine.load": lambda s: s["main_qml_loaded"] - s["engine_created"],
    "load->loop": lambda s: s["event_loop_enter"] - s["main_qml_loaded"],
    "frame.gap": lambda s: s["frame.second"] - s["frame.first"],
    "first_open": lambda s: s["panel_open_end"] - s["panel_open_begin"],
    "visible": lambda s: s["panel_open_frame"] - s["panel_open_begin"],
    "close": lambda s: s["panel_open_close_end"] - s["panel_open_end"],
    "reopen": lambda s: s["panel_reopen_end"] - s["panel_reopen_begin"],
    "settings_warm": lambda s: s["settings_warm_end"] - s["settings_warm_begin"],
    "qc_warm": lambda s: s["quick_controls_warm_end"]
    - s["quick_controls_warm_begin"],
    # Quick controls build, split at the marks the factory already emits: the
    # component fetch/parse, the object tree + binding evaluation, the overlay
    # ordering pass, and what is left until the open returns.
    "qc.build": lambda s: s["qc_ordered"] - s["qc_build_begin"],
    "qc.component": lambda s: s["qc_component_ready"] - s["qc_build_begin"],
    "qc.instantiate": lambda s: s["qc_instantiated"] - s["qc_component_ready"],
    "qc.order": lambda s: s["qc_ordered"] - s["qc_instantiated"],
    "qc.tail": lambda s: s["panel_open_end"] - s["qc_ordered"],
    "qc.paint": lambda s: s["panel_open_frame"] - s["panel_open_end"],
    # The open path itself, split where the QML open marks it.
    "qc.enter": lambda s: s["qc_open_enter"] - s["panel_open_begin"],
    "qc.status": lambda s: s["qc_open_done"] - s["qc_open_enter"],
    "qc.status_probe": lambda s: s["qc_probe_done"] - s["qc_probe_begin"],
    "qc.status_rows": lambda s: s["qc_open_done"] - s["qc_probe_done"],
    "qc.open_after": lambda s: s["panel_open_end"] - s["qc_open_done"],
}


def metric(run: dict, name: str):
    stages = run["stage_ms"]
    if name in INTERVALS:
        try:
            return INTERVALS[name](stages)
        except KeyError:
            return None
    return stages.get(name)


def cpu_load() -> str:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Processor).LoadPercentage"],
            capture_output=True, text=True, timeout=20).stdout.strip()
        return out.replace("\n", " ")
    except Exception as error:  # noqa: BLE001 - a probe, reported as absent
        return f"unavailable ({error.__class__.__name__})"


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--binary", action="append", required=True,
                   metavar="LABEL=PATH")
    p.add_argument("--mode", choices=["startup", "open"], required=True)
    p.add_argument("--panel", default="settings",
                   choices=["settings", "settings_dock", "quick_controls"])
    p.add_argument("--open-delay-ms", type=int, default=0)
    p.add_argument("--runs", type=int, default=8)
    p.add_argument("--warmup", type=int, default=1,
                   help="discarded runs per label before the counted cycles")
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--decompose", action="store_true",
                   help="print the quick-controls build split instead of the "
                        "open/close/reopen intervals")
    p.add_argument("--env-for", action="append", default=[],
                   metavar="LABEL:KEY=VALUE",
                   help="extra environment for one label (the arm definition)")
    p.add_argument("--state-dir", required=True)
    p.add_argument("--qt-prefix", default="C:/msys64/ucrt64")
    p.add_argument("--timeout", type=float, default=120.0)
    p.add_argument("--json-out", required=True)
    args = p.parse_args(argv)

    binaries = []
    for spec in args.binary:
        label, path = spec.split("=", 1)
        binaries.append((label, Path(path).resolve()))
    if args.reverse:
        binaries.reverse()
    arm_env: dict[str, dict[str, str]] = {}
    for spec in args.env_for:
        label, assignment = spec.split(":", 1)
        key, _, value = assignment.partition("=")
        arm_env.setdefault(label, {})[key] = value

    work = Path(args.state_dir).resolve()
    xdg = build_fixture(work / "xdg-fixture", 120, 400)
    base = dict(os.environ)
    base["PATH"] = f"{Path(args.qt_prefix) / 'bin'}{os.pathsep}{base.get('PATH', '')}"
    base["CANOPY_STARTUP_TIMING"] = "1"
    base["QT_QPA_PLATFORM"] = "offscreen"
    base["QT_FORCE_STDERR_LOGGING"] = "1"
    base["XDG_DATA_DIRS"] = xdg
    base.pop("CANOPY_STARTUP_OPEN_LAUNCHER", None)
    if args.mode == "open":
        base["CANOPY_STARTUP_OPEN_PANEL"] = args.panel
        base["CANOPY_STARTUP_OPEN_DELAY_MS"] = str(args.open_delay_ms)

    load_before = cpu_load()
    runs = []

    def one(label: str, binary: Path, cycle: int) -> dict:
        state = work / "state"
        for sub in ("LocalAppData", "data"):
            (state / sub).mkdir(parents=True, exist_ok=True)
        env = dict(base)
        env.update(arm_env.get(label, {}))
        env["LOCALAPPDATA"] = str(state / "LocalAppData")
        env["XDG_DATA_HOME"] = str(state / "data")
        result = run_once(binary, env, args.timeout,
                          stop_at_frame=args.mode == "startup")
        # Sampled immediately after the run: a delta without the load it was
        # taken under is not evidence on a shared host.
        result.update({"label": label, "cycle": cycle, "binary": str(binary),
                       "host_load_percent": cpu_load()})
        return result

    for index in range(args.warmup * len(binaries)):  # discarded: page cache
        label, binary = binaries[index % len(binaries)]
        one(label, binary, 0)

    for index in range(args.runs * len(binaries)):
        label, binary = binaries[index % len(binaries)]
        result = one(label, binary, index // len(binaries) + 1)
        runs.append(result)
        print(f"{args.mode:7s} {args.panel:14s} cycle {result['cycle']:02d} "
              f"{label:12s} frame={result['stage_ms'].get('frame.first')} "
              f"loop={result['stage_ms'].get('event_loop_enter')} "
              f"first_open={metric(result, 'first_open')}")
        sys.stdout.flush()


    load_after = cpu_load()
    report = {"tool": "canopy.classic-idle-warmup/1", "mode": args.mode,
              "panel": args.panel, "open_delay_ms": args.open_delay_ms,
              "runs_per_label": args.runs,
              "label_order": [label for label, _ in binaries],
              "host_load_percent_before": load_before,
              "host_load_percent_after": load_after,
              "runs": runs}
    Path(args.json_out).write_text(json.dumps(report, indent=2) + "\n",
                                   encoding="utf-8")

    names = (["engine.load", "load->loop", "frame.first", "frame.gap"]
             if args.mode == "startup" else
             [["first_open", "visible", "close", "reopen", "settings_warm",
              "qc_warm"],
              ["qc.component", "qc.instantiate", "qc.order", "qc.tail",
               "qc.paint", "qc.enter", "qc.status", "qc.status_probe",
               "qc.status_rows", "qc.open_after"]][args.decompose])
    labels = [label for label, _ in binaries]
    for name in names:
        print(f"\n{name}")
        for label in labels:
            vals = [v for r in runs if r["label"] == label
                    for v in [metric(r, name)] if v is not None]
            if not vals:
                print(f"  {label:12s} (absent)")
                continue
            print(f"  {label:12s} n={len(vals)} median={st.median(vals):8.1f} "
                  f"min={min(vals):6d} max={max(vals):6d} vals={vals}")
        if len(labels) == 2:
            a, b = labels
            deltas = []
            for cycle in range(1, args.runs + 1):
                ra = next((r for r in runs if r["label"] == a
                           and r["cycle"] == cycle), None)
                rb = next((r for r in runs if r["label"] == b
                           and r["cycle"] == cycle), None)
                if not ra or not rb:
                    continue
                va, vb = metric(ra, name), metric(rb, name)
                if va is not None and vb is not None:
                    deltas.append(vb - va)
            if deltas:
                print(f"  paired {b} - {a}: median={st.median(deltas):+.1f} "
                      f"mean={sum(deltas)/len(deltas):+.1f} "
                      f"range=[{min(deltas):+.0f},{max(deltas):+.0f}] "
                      f"+{sum(1 for d in deltas if d > 0)}/-"
                      f"{sum(1 for d in deltas if d < 0)} vals={deltas}")
    print(f"\nhost load before={load_before} after={load_after}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
