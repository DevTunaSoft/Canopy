"""Measure module verdicts idle and under deliberate CPU load.

Task-1125 load-sensitivity evidence. Spawns 8 CPU-bound children (the task's
prescribed load, no VM involvement), then runs a module and kills them.

Usage:
  python scratch/load_matrix.py --mode idle --repeats 3 --modules A B
  python scratch/load_matrix.py --mode load --repeats 3 --modules A B

Appends one JSON object per run to scratch/load_matrix_results.jsonl.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "scratch" / "load_matrix_results.jsonl"
LOAD_CHILDREN = 8
BURN = (
    "import time\n"
    "end = time.time() + 3600\n"
    "n = 0\n"
    "while time.time() < end:\n"
    "    n = (n * 1103515245 + 12345) & 0x7FFFFFFF\n"
)


def spawn_load():
    children = []
    for _ in range(LOAD_CHILDREN):
        children.append(subprocess.Popen(
            [sys.executable, "-c", BURN],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cwd=str(ROOT)))
    time.sleep(2.0)
    return children


def stop(children):
    for child in children:
        if child.poll() is None:
            child.kill()
    for child in children:
        try:
            child.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass


def run_module(module):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    started = time.time()
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", module, "-v"],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, timeout=None)
    elapsed = round(time.time() - started, 1)
    combined = (proc.stdout or "") + (proc.stderr or "")
    ran = None
    verdict = "UNKNOWN"
    for line in combined.splitlines():
        if line.startswith("Ran ") and " test" in line:
            ran = line.strip()
        if line.strip() in ("OK",) or line.startswith("OK ("):
            verdict = line.strip()
        if line.startswith("FAILED"):
            verdict = line.strip()
    timed_out = [line.strip() for line in combined.splitlines()
                 if "TimeoutExpired" in line]
    errors = [line.strip() for line in combined.splitlines()
              if line.startswith(("ERROR:", "FAIL:"))]
    return {
        "module": module, "elapsed_s": elapsed, "returncode": proc.returncode,
        "ran": ran, "verdict": verdict, "errors": errors[:8],
        "timeout_expired": timed_out[:4],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("idle", "load"), required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--modules", nargs="+", required=True)
    args = parser.parse_args()

    for module in args.modules:
        for index in range(args.repeats):
            children = spawn_load() if args.mode == "load" else []
            try:
                row = run_module(module)
            finally:
                stop(children)
            row.update({"mode": args.mode, "repeat": index + 1,
                        "load_children": LOAD_CHILDREN if children else 0,
                        "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                             time.gmtime())})
            with RESULTS.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
