#!/usr/bin/env python3
"""Measure Classic shell startup from process spawn to first presented frame.

What it measures
----------------
Two clocks, both printed for every run because they answer different
questions:

``wall_ms``
    Monotonic time in *this* process from immediately before ``Popen`` to the
    arrival of the ``frame.first`` stage line on the child's stderr. It
    includes process creation and image/DLL loading, which is a real part of
    "how long until I see the desktop".
``stage_ms``
    The child's own ``QElapsedTimer`` from entry to ``main``. The stage lines
    ``CANOPY_STARTUP_STAGE <name> <ms>`` are written by the compiled host only
    when ``CANOPY_STARTUP_TIMING`` is in its environment; without it the
    binary prints nothing and this tool refuses the run. The difference
    ``wall_ms - stage_ms(frame.first)`` is the process/image load outside
    ``main`` and is printed as ``pre_main_ms`` rather than being hidden.

The harness never invents a number. A run that does not produce the
``frame.first`` marker inside ``--timeout`` is a failed measurement: the tool
names the missing marker and exits non-zero. A missing binary is named and
exits non-zero. A non-zero exit code from the child is reported with its
stderr tail and fails the run.

Environment
-----------
The dock runs on a Plasma session whose ``XDG_DATA_DIRS`` includes
``/var/lib/snapd/desktop``. ``fixture`` builds a deterministic tree of that
shape (``usr/share/applications`` plus
``var/lib/snapd/desktop/applications``) so a launcher scan sees a realistic
entry count instead of an empty directory. ``--xdg-data-dirs`` overrides it
with any literal value. Per-user state (``LOCALAPPDATA``, ``XDG_DATA_HOME``)
is redirected under ``--state-dir`` so ``--condition cold`` can delete it
before every run and every binary starts from the same state.

Cold and warm
-------------
``cold`` deletes the redirected per-user state before each run, including the
Qt QML disk cache, so the run pays whatever first-launch compile the binary
does. ``warm`` keeps it. Both conditions are measured; a cold number is never
presented as a warm one.

Alternation
-----------
Pass ``--binary LABEL=PATH`` more than once and runs alternate labels
round-robin. Both binaries therefore see the same interleaving of machine
noise, and the before/after pair cannot be an artifact of one label always
running first.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import threading
import time

TOOL = "canopy.classic-startup-measure/1"
MARKER_PREFIX = "CANOPY_STARTUP_STAGE "
FRAME_STAGE = "frame.first"
# Stage lines that bound the synchronous XDG catalogue scan. Present when the
# launcher discovers at startup; absent when discovery is deferred, which is a
# measurement of the fix rather than a missing stage.
DISCOVERY_START = "launcher_discovery_start"
DISCOVERY_DONE = "launcher_discovery_done"

DEFAULT_TIMEOUT = 60.0


class MeasureError(Exception):
    """A run that could not produce a measurement, with the reason named."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fixture_entry(index: int) -> str:
    """One deterministic desktop entry shaped like a real snap/gui file."""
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


def build_fixture(root: Path, human: int, snap: int) -> dict:
    """Write a dock-shaped XDG tree and return the paths and counts used."""
    share = root / "usr" / "share" / "applications"
    snapd = root / "var" / "lib" / "snapd" / "desktop" / "applications"
    for directory in (share, snapd):
        if directory.exists():
            shutil.rmtree(directory)
        directory.mkdir(parents=True)
    for index in range(human):
        (share / f"fixture-human-{index:03d}.desktop").write_text(
            fixture_entry(index), encoding="utf-8")
    for index in range(snap):
        (snapd / f"fixture-snap-{index:03d}.desktop").write_text(
            fixture_entry(human + index), encoding="utf-8")
    return {
        "root": str(root),
        "human_entries": human,
        "snap_entries": snap,
        # XDG lists are colon separated even on Windows (the backend splits on
        # ':' and skips a drive-letter colon). os.pathsep would be ';' here and
        # the backend would read the whole thing as one unusable path.
        "xdg_data_dirs": f"{(root / 'usr' / 'share').as_posix()}:"
                         f"{(root / 'var' / 'lib' / 'snapd' / 'desktop').as_posix()}",
    }


def parse_stage_line(line: str):
    if not line.startswith(MARKER_PREFIX):
        return None
    parts = line[len(MARKER_PREFIX):].split()
    if len(parts) != 2:
        return None
    name, value = parts
    try:
        return name, int(value)
    except ValueError:
        return None


def run_once(binary: Path, environment: dict, timeout: float,
             stop_at_frame: bool = True) -> dict:
    """Spawn one child, read stage lines until the first frame, then stop it.

    With ``stop_at_frame=False`` the reader keeps going after the first frame
    until the child exits by itself (the measurement-only launcher probe does
    that), so stages that only happen on open are captured too.
    """
    started = time.perf_counter()
    try:
        child = subprocess.Popen(
            [str(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            env=environment, cwd=str(binary.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        raise MeasureError(f"cannot start {binary}: {error}") from error
    expired = threading.Event()

    def expire():
        expired.set()
        if child.poll() is None:
            child.terminate()

    watchdog = threading.Timer(timeout, expire)
    watchdog.daemon = True
    watchdog.start()
    stages = {}
    counts = {}
    stderr_tail = []
    wall_ms = None
    entries = None
    try:
        assert child.stderr is not None
        while True:
            line = child.stderr.readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").rstrip("\r\n")
            parsed = parse_stage_line(text)
            if parsed is not None:
                name, value = parsed
                stages.setdefault(name, value)
                if name == FRAME_STAGE and wall_ms is None:
                    wall_ms = (time.perf_counter() - started) * 1000.0
                    if stop_at_frame:
                        break
            elif text:
                if text.startswith("CANOPY_STARTUP_COUNT "):
                    parts = text[len("CANOPY_STARTUP_COUNT "):].split()
                    if len(parts) == 2 and parts[1].lstrip("-").isdigit():
                        counts[parts[0]] = int(parts[1])
                if text.startswith("CANOPY_LAUNCHER_DISCOVERY_ENTRIES "):
                    try:
                        entries = int(text.rsplit(" ", 1)[1])
                    except ValueError:
                        entries = None
                stderr_tail.append(text)
                del stderr_tail[:-20]
    finally:
        watchdog.cancel()
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=10)
        if child.stderr is not None:
            child.stderr.close()
    if FRAME_STAGE not in stages:
        detail = " | ".join(stderr_tail[-5:]) or "no stderr"
        if expired.is_set():
            reason = f"no {FRAME_STAGE!r} stage within {timeout:.0f}s"
        else:
            reason = f"no {FRAME_STAGE!r} stage line (child exited)"
        raise MeasureError(
            f"{reason}; child exit={child.returncode} stderr={detail}")
    return {
        "wall_ms": round(wall_ms, 1),
        "stage_ms": stages,
        "counts": counts,
        "discovered_entries": entries,
        "pre_main_ms": round(wall_ms - stages[FRAME_STAGE], 1),
        "exit_after_kill": child.returncode,
    }


def stage_deltas(stage_ms: dict) -> list:
    """Ordered stage list with per-stage deltas; unmeasured stages are absent."""
    ordered = sorted(stage_ms.items(), key=lambda item: item[1])
    deltas = []
    previous = 0
    for name, value in ordered:
        deltas.append({"stage": name, "at_ms": value, "delta_ms": value - previous})
        previous = value
    return deltas


def summarize(runs: list) -> list:
    grouped = {}
    for run in runs:
        grouped.setdefault(run["label"], []).append(run)
    table = []
    for label in sorted(grouped):
        rows = grouped[label]
        for condition in sorted({row["condition"] for row in rows}):
            selected = [row for row in rows if row["condition"] == condition]
            walls = [row["wall_ms"] for row in selected]
            frames = [row["stage_ms"][FRAME_STAGE] for row in selected]
            table.append({
                "label": label,
                "condition": condition,
                "runs": len(selected),
                "wall_min_ms": min(walls),
                "wall_median_ms": round(statistics.median(walls), 1),
                "wall_max_ms": max(walls),
                "frame_min_ms": min(frames),
                "frame_median_ms": round(statistics.median(frames), 1),
                "frame_max_ms": max(frames),
            })
    return table


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--binary", action="append", default=[],
                        metavar="LABEL=PATH", required=True,
                        help="binary to measure; repeat to alternate labels")
    parser.add_argument("--runs", type=int, default=5,
                        help="runs per binary per condition (default 5)")
    parser.add_argument("--conditions", default="cold,warm",
                        help="comma separated conditions (default cold,warm)")
    parser.add_argument("--fixture-root", default=None,
                        help="fixture directory (default <state>/xdg-fixture)")
    parser.add_argument("--human-entries", type=int, default=120)
    parser.add_argument("--snap-entries", type=int, default=400)
    parser.add_argument("--xdg-data-dirs", default=None,
                        help="override XDG_DATA_DIRS with this literal value")
    parser.add_argument("--state-dir", default=None,
                        help="sandbox for LOCALAPPDATA/XDG_DATA_HOME")
    parser.add_argument("--qt-prefix", default="C:/msys64/ucrt64")
    parser.add_argument("--platform", default="offscreen")
    parser.add_argument("--open-launcher", action="store_true",
                        help="after the first frame, open the launcher once "
                             "(CANOPY_STARTUP_OPEN_LAUNCHER) and read to exit")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    binaries = []
    for spec in args.binary:
        if "=" not in spec:
            parser.error(f"--binary needs LABEL=PATH, got {spec!r}")
        label, path = spec.split("=", 1)
        candidate = Path(path)
        if not candidate.is_file():
            print(f"FAIL missing binary for {label}: {candidate}", file=sys.stderr)
            return 2
        binaries.append((label, candidate.resolve()))

    work_root = Path(args.state_dir) if args.state_dir else Path(
        os.environ.get("TEMP") or ".").resolve() / "canopy-startup-measure"
    work_root.mkdir(parents=True, exist_ok=True)
    fixture_root = Path(args.fixture_root) if args.fixture_root else work_root / "xdg-fixture"
    fixture = build_fixture(fixture_root, args.human_entries, args.snap_entries)
    xdg_data_dirs = args.xdg_data_dirs if args.xdg_data_dirs is not None \
        else fixture["xdg_data_dirs"]

    qt_bin = Path(args.qt_prefix) / "bin"
    environment_base = dict(os.environ)
    environment_base["PATH"] = f"{qt_bin}{os.pathsep}{environment_base.get('PATH', '')}"
    environment_base["CANOPY_STARTUP_TIMING"] = "1"
    environment_base["QT_QPA_PLATFORM"] = args.platform
    environment_base["XDG_DATA_DIRS"] = xdg_data_dirs
    environment_base.pop("QML_DISABLE_DISK_CACHE", None)
    if args.open_launcher:
        environment_base["CANOPY_STARTUP_OPEN_LAUNCHER"] = "1"

    conditions = [part.strip() for part in args.conditions.split(",") if part.strip()]
    runs = []
    for condition in conditions:
        if condition not in ("cold", "warm"):
            parser.error(f"unknown condition {condition!r}")
        for index in range(args.runs * len(binaries)):
            label, binary = binaries[index % len(binaries)]
            state = work_root / "state"
            if state.exists():
                shutil.rmtree(state)
            (state / "LocalAppData").mkdir(parents=True)
            (state / "data").mkdir(parents=True)
            environment = dict(environment_base)
            environment["LOCALAPPDATA"] = str(state / "LocalAppData")
            environment["XDG_DATA_HOME"] = str(state / "data")
            if condition == "warm":
                # Warm the disk cache with the same binary, unmeasured, so the
                # cold and warm conditions differ only in that cache.
                try:
                    run_once(binary, environment, args.timeout,
                             stop_at_frame=not args.open_launcher)
                except MeasureError:
                    pass
            run = run_once(binary, environment, args.timeout,
                           stop_at_frame=not args.open_launcher)
            run.update({"run": index + 1, "condition": condition, "label": label,
                        "binary": str(binary), "binary_sha256": sha256_file(binary)})
            run["stages"] = stage_deltas(run["stage_ms"])
            if DISCOVERY_START in run["stage_ms"] and DISCOVERY_DONE in run["stage_ms"]:
                run["discovery_ms"] = (run["stage_ms"][DISCOVERY_DONE]
                                       - run["stage_ms"][DISCOVERY_START])
            runs.append(run)
            discovery = run.get("discovery_ms", "absent")
            print(f"run {index + 1:02d} {condition:4s} {label:8s} "
                  f"wall={run['wall_ms']:7.1f}ms "
                  f"frame={run['stage_ms'][FRAME_STAGE]:7d}ms "
                  f"pre_main={run['pre_main_ms']:6.1f}ms "
                  f"discovery={discovery}ms "
                  f"entries={run['counts'].get('launcher_entries', run['discovered_entries'])}")
            sys.stdout.flush()

    table = summarize(runs)
    print("\nlabel     condition runs  wall min/median/max ms   frame min/median/max ms")
    for row in table:
        print(f"{row['label']:9s} {row['condition']:9s} {row['runs']:4d}  "
              f"{row['wall_min_ms']:8.1f}/{row['wall_median_ms']:8.1f}/"
              f"{row['wall_max_ms']:8.1f}   {row['frame_min_ms']:6d}/"
              f"{row['frame_median_ms']:6.1f}/{row['frame_max_ms']:6d}")

    report = {
        "tool": TOOL,
        "schema": 1,
        "host": {"platform": sys.platform, "qt_prefix": args.qt_prefix,
                 "qpa_platform": args.platform},
        "fixture": {**fixture, "xdg_data_dirs": xdg_data_dirs},
        "conditions": conditions,
        "runs_per_condition": args.runs,
        "binaries": [{"label": label, "path": str(path),
                      "sha256": sha256_file(path)} for label, path in binaries],
        "runs": runs,
        "summary": table,
    }
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2) + "\n",
                                       encoding="utf-8")
        print(f"\nwrote {args.json_out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except MeasureError as error:
        print(f"FAIL {error}", file=sys.stderr)
        sys.exit(3)
