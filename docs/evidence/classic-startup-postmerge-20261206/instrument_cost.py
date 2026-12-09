#!/usr/bin/env python3
"""Instrument-cost control: same binary, same arguments, wall clock to exit,
with CANOPY_STARTUP_TIMING present vs absent, alternating inside each cycle.

The stage clock with the variable absent is one bool test per mark and prints
nothing; with it present it writes one flushed stderr line per mark. If the
instrument cost anything visible, this paired difference is where it shows.
"""
import argparse
import json
import os
from pathlib import Path
import statistics as st
import subprocess
import sys
import time


def run_once(binary: Path, env: dict, child_args, timeout: float) -> dict:
    started = time.perf_counter()
    child = subprocess.run(
        [str(binary), *child_args], stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, env=env, cwd=str(binary.parent), timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return {"wall_ms": round((time.perf_counter() - started) * 1000.0, 1),
            "returncode": child.returncode,
            "stderr_tail": [l for l in child.stderr.decode("utf-8", "replace")
                            .splitlines() if l][-3:]}


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True)
    p.add_argument("--runs", type=int, default=8)
    p.add_argument("--state-dir", required=True)
    p.add_argument("--child-arg", action="append", default=[])
    p.add_argument("--timeout", type=float, default=180.0)
    p.add_argument("--json-out", required=True)
    args = p.parse_args(argv)

    binary = Path(args.binary).resolve()
    work = Path(args.state_dir).resolve()
    base = dict(os.environ)
    base["PATH"] = f"C:/msys64/ucrt64/bin{os.pathsep}{base.get('PATH','')}"
    base["QT_QPA_PLATFORM"] = "offscreen"
    base["XDG_DATA_DIRS"] = f"{(work / 'apps').as_posix()}:"
    (work / "apps").mkdir(parents=True, exist_ok=True)

    runs = []
    for cycle in range(1, args.runs + 1):
        for label in ("absent", "present"):
            env = dict(base)
            env["LOCALAPPDATA"] = str(work / f"state-{label}")
            env["XDG_DATA_HOME"] = str(work / f"data-{label}")
            (work / f"state-{label}").mkdir(parents=True, exist_ok=True)
            (work / f"data-{label}").mkdir(parents=True, exist_ok=True)
            if label == "present":
                env["CANOPY_STARTUP_TIMING"] = "1"
            else:
                env.pop("CANOPY_STARTUP_TIMING", None)
            result = run_once(binary, env, args.child_arg, args.timeout)
            result.update({"label": label, "cycle": cycle})
            runs.append(result)
            print(f"cycle {cycle:02d} timing={label:7s} wall={result['wall_ms']:8.1f} "
                  f"exit={result['returncode']}")
            sys.stdout.flush()

    Path(args.json_out).write_text(json.dumps(runs, indent=2) + "\n",
                                   encoding="utf-8")
    codes = {}
    for r_ in ("absent", "present"):
        codes[r_] = sorted({run["returncode"] for run in runs
                            if run["label"] == r_})

    print(f"\nexit codes absent={codes['absent']} present={codes['present']}")
    deltas = []
    for cycle in range(1, args.runs + 1):
        a = next(r for r in runs if r["cycle"] == cycle and r["label"] == "absent")
        b = next(r for r in runs if r["cycle"] == cycle and r["label"] == "present")
        deltas.append(b["wall_ms"] - a["wall_ms"])
    for label in ("absent", "present"):
        vals = [r["wall_ms"] for r in runs if r["label"] == label]
        print(f"{label:8s} n={len(vals)} median={st.median(vals):8.1f} "
              f"range=[{min(vals)},{max(vals)}]")
    print(f"paired present-absent: median={st.median(deltas):+.1f} "
          f"mean={sum(deltas)/len(deltas):+.1f} "
          f"range=[{min(deltas):+.0f},{max(deltas):+.0f}] "
          f"+{sum(1 for d in deltas if d>0)}/-{sum(1 for d in deltas if d<0)} "
          f"vals={deltas}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
