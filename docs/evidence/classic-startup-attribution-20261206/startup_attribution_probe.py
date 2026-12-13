#!/usr/bin/env python3
"""Paired startup attribution driver for Canopy Classic.

Same discipline as ``tools/qa/classic_startup_measure.py``: a deterministic
520-entry XDG fixture, per-user state redirected, offscreen QPA, labels
alternated round-robin inside every cycle, and every conclusion is a same-cycle
paired difference.  This copy exists for one reason: it samples the host CPU
load immediately before every spawn and records it on that run, so no number is
ever quoted without the load it was taken at.  A number without load is not
evidence on this host.

Two clocks per run:

  wall_ms      monotonic, this process, from just before Popen to the arrival of
               the child's ``frame.first`` line.
  stage_ms     the child's own QElapsedTimer from entry to ``main``.

  pre_main_ms  wall_ms - stage_ms(frame.first): process creation and image/DLL
               load, i.e. everything before ``main`` runs.

Usage:
  python startup_attribution_probe.py --binary A=path --binary B=path \
      --runs 8 --state-dir ... --json-out ...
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
COUNT_MARKER = "CANOPY_STARTUP_COUNT "
EPOCH_MARKER = "CANOPY_STARTUP_EPOCH "
FRAME = "frame.first"

# Stage names in the order they are expected to fire.  A run that skips one is
# not repaired: the stage is simply absent from that run's dict.
ORDER = [
    "gui_app_constructed", "instance_guard", "engine_created",
    "engine_context_ready", "probe_compile_done", "probe_window_created",
    "probe_window_destroyed", "qml_root", "theme", "wallpaper", "preview",
    "menuBar", "topBar", "aboutDialog", "launcher", "notificationCenter",
    "badgeLayer", "dock", "main_qml_loaded", "window_visible",
    "quick_controls_created", "settings_created", "event_loop_enter",
    "frame.first", "frame.second",
]

LOAD_PS = ("(Get-CimInstance Win32_Processor).LoadPercentage "
           "-join ','")


def host_load() -> str:
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", LOAD_PS],
                             capture_output=True, text=True, timeout=25)
        return out.stdout.strip().replace("\r", "").replace("\n", " ") or "blank"
    except Exception as error:  # noqa: BLE001 - a probe, reported as absent
        return f"unavailable({error.__class__.__name__})"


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
    return f"{share.as_posix()}:{snapd.as_posix()}"


def run_once(binary: Path, env: dict, timeout: float) -> dict:
    load = host_load()
    spawn_epoch = int(time.time() * 1000)
    started = time.perf_counter()
    child = subprocess.Popen([str(binary)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, env=env,
                             cwd=str(binary.parent),
                             creationflags=getattr(subprocess,
                                                   "CREATE_NO_WINDOW", 0))
    walls = {}
    stages = {}
    counts = {}
    epochs = {}
    tail = []
    killed = False
    timer = threading.Timer(timeout, lambda: (setattr(timer, "fired", True)))
    timer.daemon = True
    timer.start()
    try:
        assert child.stderr is not None
        for raw in child.stderr:
            if getattr(timer, "fired", False):
                killed = True
                child.kill()
                break
            text = raw.decode("utf-8", "replace").rstrip("\r\n")
            if text.startswith(MARKER):
                parts = text[len(MARKER):].split()
                if len(parts) == 2 and parts[1].lstrip("-").isdigit():
                    stages.setdefault(parts[0], int(parts[1]))
                    walls.setdefault(parts[0], (time.perf_counter() - started) * 1000.0)
                    if parts[0] == FRAME:
                        break
            elif text.startswith(COUNT_MARKER):
                parts = text[len(COUNT_MARKER):].split()
                if len(parts) == 2:
                    counts[parts[0]] = int(parts[1])
            elif text.startswith(EPOCH_MARKER):
                parts = text[len(EPOCH_MARKER):].split()
                if len(parts) == 2 and parts[1].isdigit():
                    epochs.setdefault(parts[0], int(parts[1]))
            elif text:
                tail.append(text)
                del tail[:-10]
    finally:
        timer.cancel()
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
        if child.stderr is not None:
            child.stderr.close()
    if FRAME not in stages:
        raise SystemExit(f"no {FRAME}: killed={killed} tail={tail[-4:]}")
    pre_main_epoch = None
    if "process_begin" in epochs:
        pre_main_epoch = epochs["process_begin"] - spawn_epoch
    return {"load": load, "stage_ms": stages, "counts": counts,
            "wall_ms": round(walls[FRAME], 1),
            "pre_main_ms": round(walls[FRAME] - stages[FRAME], 1),
            "pre_main_epoch_ms": pre_main_epoch,
            "ordered": sorted(stages.items(), key=lambda kv: kv[1]),
            "stderr_tail": tail[-4:]}


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--binary", action="append", required=True,
                   metavar="LABEL=PATH")
    p.add_argument("--runs", type=int, default=8)
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--env-for", action="append", default=[],
                   metavar="LABEL:KEY=VALUE")
    p.add_argument("--state-dir", required=True)
    p.add_argument("--qt-prefix", default="C:/msys64/ucrt64")
    p.add_argument("--timeout", type=float, default=90.0)
    p.add_argument("--json-out", required=True)
    args = p.parse_args(argv)

    binaries = []
    for spec in args.binary:
        label, path = spec.split("=", 1)
        binaries.append((label, Path(path).resolve()))
    if args.reverse:
        binaries.reverse()
    arm_env = {}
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
    base.pop("QML_DISABLE_DISK_CACHE", None)

    runs = []
    for index in range(args.runs * len(binaries)):
        label, binary = binaries[index % len(binaries)]
        state = work / "state"
        for sub in ("LocalAppData", "data"):
            (state / sub).mkdir(parents=True, exist_ok=True)
        env = dict(base)
        env.update(arm_env.get(label, {}))
        env["LOCALAPPDATA"] = str(state / "LocalAppData")
        env["XDG_DATA_HOME"] = str(state / "data")
        result = run_once(binary, env, args.timeout)
        result.update({"label": label, "cycle": index // len(binaries) + 1,
                       "binary": str(binary), "arm_env": arm_env.get(label, {})})
        runs.append(result)
        print(f"cycle {result['cycle']:02d} {label:10s} load={result['load']:>3s} "
              f"load_ms={result['stage_ms'].get('main_qml_loaded')} "
              f"frame={result['stage_ms'].get(FRAME)} "
              f"pre_main={result['pre_main_ms']:6.1f}", flush=True)

    report = {"tool": "canopy.classic-startup-attribution/1",
              "runs": args.runs, "label_order": [l for l, _ in binaries],
              "runs_data": runs}
    out = Path(args.json_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    names = [n for n in ORDER if any(n in r["stage_ms"] for r in runs)]
    names += ["pre_main_ms", "pre_main_epoch_ms", "wall_ms"]
    labels = [label for label, _ in binaries]
    print()
    for name in names:
        vals_by_label = {}
        for label in labels:
            sel = [r for r in runs if r["label"] == label]
            if name in ("pre_main_ms", "pre_main_epoch_ms", "wall_ms"):
                vals = [r[name] for r in sel if r.get(name) is not None]
            else:
                vals = [r["stage_ms"][name] for r in sel if name in r["stage_ms"]]
            vals_by_label[label] = vals
            if vals:
                print(f"{name:24s} {label:10s} n={len(vals):2d} "
                      f"median={st.median(vals):8.1f} "
                      f"min={min(vals):7.1f} max={max(vals):7.1f}")
            else:
                print(f"{name:24s} {label:10s} (absent)")
        if len(labels) == 2:
            a, b = labels
            deltas = []
            for cycle in range(1, args.runs + 1):
                ra = next((r for r in runs if r["label"] == a and r["cycle"] == cycle), None)
                rb = next((r for r in runs if r["label"] == b and r["cycle"] == cycle), None)
                if not ra or not rb:
                    continue
                def val(r):
                    return r[name] if name in ("pre_main_ms", "pre_main_epoch_ms", "wall_ms") else r["stage_ms"].get(name)
                va, vb = val(ra), val(rb)
                if va is not None and vb is not None:
                    deltas.append(vb - va)
            if deltas:
                print(f"{'':24s} paired {b}-{a}: median={st.median(deltas):+.1f} "
                      f"+{sum(1 for d in deltas if d > 0)}/-"
                      f"{sum(1 for d in deltas if d < 0)} vals={[round(d,1) for d in deltas]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
