#!/usr/bin/env python3
"""Measure the test modules that ``tools/ci/module_timings.json`` has no cost for.

``tools/check_foundation.py:estimated_timings`` weighs an unmeasured module from
its source bytes.  That keeps LPT comparable, but a byte-derived guess is wrong
by orders of magnitude for a module that waits on subprocesses, and those are
exactly the modules that make a shard lopsided.  This script replaces the guess
with a measurement.

It runs **one module per process**, so a hang, a crash or an import bomb costs
one row instead of the run, and it appends each row the moment the module
finishes, so the results file is also the resume log: re-running with the same
``--out`` skips what is already measured.

The duration recorded is the same quantity the shard runner records in
``module_timings.json``: import + ``loadTestsFromModule`` + run, measured inside
the child (interpreter startup excluded).

    python tools/ci/measure_module_timings.py --list
    python tools/ci/measure_module_timings.py --out timings.tsv
    python tools/ci/measure_module_timings.py --only test_c100_load_sensitivity

Host load matters -- a saturated box makes every module slower -- so the mean
and max CPU utilisation over each module's window are recorded alongside it
(psutil is used when present, otherwise the columns stay empty).  Keep the
``--timeout`` bounded: a module that needs a toolchain, a D-Bus session or a VM
fails in ``setUpClass`` quickly, and one that hangs past the ceiling is reported
as ``timeout`` rather than allowed to own the run.

Only rows with status ``pass`` should be merged into ``module_timings.json``.  A
module that could not run here keeps its estimate: an absent entry is honest, a
fabricated second is not.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TIMINGS = ROOT / "tools" / "ci" / "module_timings.json"
HEADER = "name\tseconds\trc\tload_mean_pct\tload_max_pct\tstatus\n"


def load_table() -> dict[str, float]:
    if not TIMINGS.is_file():
        return {}
    return {str(k): float(v) for k, v in json.loads(TIMINGS.read_text(encoding="utf-8")).items()}


def untimed() -> list[str]:
    table = load_table()
    return [p.stem for p in sorted((ROOT / "tests").glob("test*.py")) if not table.get(p.stem, 0.0) > 0]


# --------------------------------------------------------------------------
# child: measure one module
# --------------------------------------------------------------------------


def measure(name: str) -> dict:
    import importlib
    import io
    import traceback
    import unittest

    tests_dir = ROOT / "tests"
    for entry in (str(ROOT), str(tests_dir)):
        if entry in sys.path:
            sys.path.remove(entry)
        sys.path.insert(0, entry)
    os.chdir(ROOT)

    record = {"module": name, "status": "pass", "ran": 0, "failures": 0,
              "errors": 0, "skipped": 0, "duration_s": 0.0, "first_failure": ""}
    started = time.monotonic()
    try:
        module = importlib.import_module(name)
    except BaseException:
        record["status"], record["first_failure"] = "import_error", traceback.format_exc()[-1800:]
    else:
        try:
            suite = unittest.TestLoader().loadTestsFromModule(module)
            result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=2).run(suite)
        except BaseException:
            record["status"], record["first_failure"] = "run_error", traceback.format_exc()[-1800:]
        else:
            record["ran"] = int(result.testsRun)
            record["failures"] = len(result.failures)
            record["errors"] = len(result.errors)
            record["skipped"] = len(result.skipped)
            if result.failures or result.errors or result.unexpectedSuccesses:
                record["status"] = "fail"
                first = (result.failures + result.errors)[:1]
                record["first_failure"] = "\n".join(f"{t}\n{tb}" for t, tb in first)[-1800:]
    record["duration_s"] = round(time.monotonic() - started, 3)
    return record


# --------------------------------------------------------------------------
# parent: bounded child with a load sample over the same window
# --------------------------------------------------------------------------


def _sampler():
    try:
        import psutil
    except ImportError:
        return None, None
    psutil.cpu_percent(interval=None)
    return psutil, []


def _run_child(name: str, timeout: float) -> dict:
    psutil, samples = _sampler()
    stop = threading.Event()

    def loop():
        while not stop.wait(2.0):
            samples.append(psutil.cpu_percent(interval=None))

    thread = threading.Thread(target=loop, daemon=True) if psutil else None
    if thread:
        thread.start()
    started = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--one", name],
            cwd=str(ROOT), capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace",
        )
        rc, out = proc.returncode, proc.stdout
    except subprocess.TimeoutExpired:
        rc, out = 124, ""
    wall = time.monotonic() - started
    stop.set()
    if thread:
        thread.join(5)

    record = None
    for line in reversed((out or "").splitlines()):
        if line.startswith("{") and line.endswith("}"):
            try:
                record = json.loads(line)
                break
            except ValueError:
                pass
    if record is None:
        record = {"module": name, "status": "timeout" if rc == 124 else "no_record",
                  "duration_s": round(wall, 3), "ran": 0, "first_failure": ""}
    record["rc"] = rc
    vals = samples or []
    record["load_mean_pct"] = round(sum(vals) / len(vals), 1) if vals else ""
    record["load_max_pct"] = round(max(vals), 1) if vals else ""
    return record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--one", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--list", action="store_true", help="print untimed modules and exit")
    ap.add_argument("--only", action="append", default=None, help="measure this module (repeatable)")
    ap.add_argument("--out", default=None, help="append a row per finished module to this TSV")
    ap.add_argument("--timeout", type=float, default=480.0, help="per-module ceiling in seconds")
    args = ap.parse_args(argv)

    if args.one:
        record = measure(args.one)
        sys.stderr.write(f"[measure] {args.one} {record['status']} {record['duration_s']}s\n")
        print(json.dumps(record, sort_keys=True))
        return 0

    names = args.only or untimed()
    if args.list:
        for name in names:
            print(name)
        print(f"{len(names)} untimed module(s)", file=sys.stderr)
        return 0
    if not args.out:
        print("--out is required unless --list or --one is given", file=sys.stderr)
        return 2

    out = Path(args.out)
    done = set()
    if out.exists():
        done = {line.split("\t")[0] for line in out.read_text(encoding="utf-8").splitlines()[1:] if line.strip()}
    todo = [n for n in names if n not in done]
    print(f"{len(names)} requested, {len(done)} already measured, {len(todo)} to run", flush=True)

    new = not out.exists()
    with out.open("a", encoding="utf-8", newline="\n") as fh:
        if new:
            fh.write(HEADER)
        for i, name in enumerate(todo, 1):
            rec = _run_child(name, args.timeout)
            fh.write(
                f"{name}\t{rec['duration_s']:.6f}\t{rec.get('rc', '')}\t"
                f"{rec.get('load_mean_pct', '')}\t{rec.get('load_max_pct', '')}\t{rec['status']}\n"
            )
            fh.flush()
            os.fsync(fh.fileno())
            print(f"[{i}/{len(todo)}] {name} {rec['status']} {rec['duration_s']}s "
                  f"load {rec.get('load_mean_pct', '')}%", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
