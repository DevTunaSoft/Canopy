#!/usr/bin/env python3
"""Run the complete Canopy unittest suite in parallel shards: one verdict.

The shards use unittest's own loader on the same discovery root, so the tests
executed are the tests ``python -m unittest discover -s tests`` executes::

    python tools/run_tests.py                    # os.cpu_count() shards
    python tools/run_tests.py --jobs 1 --json out.json
    python tools/run_tests.py --dry-run          # classification only
    python tools/run_tests.py --serial test_c100_build_lock

The unit of work is a test *module*, distributed over worker processes (one
process per shard, never one process per test).  A module whose measured cost
would make it the critical path of a shard is instead sliced at its top-level
class boundaries -- still coarse, still one process per shard.  Every worker
writes a JSON result file; the parent merges per-test outcomes and prints the
usual ``Ran N tests`` verdict with the failing test ids.

A worker that dies, times out, or leaves no result file is a FAILURE, never a
skip: no code path turns a silent shard into a pass.

Modules that use a resource shared with other processes (a fixed port, a fixed
temp path, the repository's git state, a git worktree) run in a serial phase
after the parallel shards, so they never overlap anything.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import math
import multiprocessing
import os
import re
import sys
import time
import unittest
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
# ``python tools/run_tests.py`` puts tools/ (not the repo root) on sys.path.
# The repository is a namespace package (no tools/__init__.py), so the repo
# root must be importable for the spawn-based workers to re-import this module.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_START_DIR = ROOT / "tests"
DEFAULT_PATTERN = "test*.py"
DEFAULT_JOBS = os.cpu_count() or 1
DEFAULT_TIMEOUT = 1800.0
DEFAULT_TIMINGS = ROOT / "tools" / "ci" / "module_timings.json"
MAX_SLICES = 8

# Modules declared serial by a human decision.  Detection below is a
# heuristic; this table is the auditable override.
SERIAL_MODULES: Dict[str, str] = {
    # Measured at 8 shards on the 4-core host: the C++ compile and the bash
    # acceptance script exceed their own fixed timeouts when seven other
    # shards compete for the toolchain, and fail only under that load.
    "test_c100_launcher_runtime_catalog": "compiles C++ with a fixed timeout; measured flaky under shard load",
    "test_c100_acceptance_run_script": "runs bash steps with fixed timeouts; measured flaky under shard load",
    # Both classes raise in setUpClass when the built canopy-classic-spike is
    # not visible yet. Measured at 8 shards: RED inside a shard, green on the
    # serial rerun, leaving 10 discovered tests executed zero times. The serial
    # phase starts only after every shard, when the build has produced it.
    "test_c100_classic_startup_timing": "needs the built canopy-classic-spike; measured setUpClass RED in a shard, green on serial rerun",
    "test_classic_lazy_host_panels": "needs the built canopy-classic-spike; measured setUpClass RED in a shard, green on serial rerun",
}

# Heuristics for "this module uses a resource another process could also use".
# They are deliberately narrow.  A literal "/tmp/..." string is not evidence:
# tests use hostile inputs such as "file:///tmp/a;rm -rf" as *data*, and
# flagging those would serialize most of the suite.  ``os.chdir`` is not
# flagged either: cwd is per-process and each shard is its own process.
SERIAL_RULES: Sequence[Tuple[str, "re.Pattern[str]"]] = (
    ("binds a fixed port", re.compile(r"\.bind\s*\(\s*\(\s*[\"'][^\"']*[\"']\s*,\s*\d{3,5}\b")),
    ("creates a git worktree", re.compile(r"\bworktree\b[\"'\s,\]]+add\b")),
    ("writes repository git state", re.compile(r"[\"'][^\"'\n]*[/\\]\.git[/\\]")),
    ("writes repository build state", re.compile(r"[\"']build[/\\][\w./-]*[\"']\s*,\s*[\"']w")),
    ("uses a fixed shared temp path", re.compile(r"gettempdir\(\)[^\n]{0,48}?[\"']canopy[-_][^\"']*[\"']")),
    # Reloading, evicting or replacing an imported module mutates this
    # process's sys.modules for every module that runs after it in the same
    # shard: the class objects a later test imported no longer match the ones
    # its dependencies see (measured: test_pe063 dock preview isinstance
    # checks, broken by test_core_capabilities evicting dock_pinned_items).
    ("reloads an imported module in-process", re.compile(r"importlib\.reload\s*\(|\breload\s*\(\s*[A-Za-z_]")),
    ("replaces entries in sys.modules", re.compile(
        r"sys\.modules\s*\[|sys\.modules\.pop\s*\(|del\s+sys\.modules\s*\[")),
)

# A module with a module-level fixture cannot be sliced without changing when
# that fixture runs, so it always stays one unit.
MODULE_FIXTURE = re.compile(r"^\s*def\s+(setUpModule|tearDownModule|load_tests)\s*\(", re.MULTILINE)


# --------------------------------------------------------------------------
# discovery
# --------------------------------------------------------------------------
def discover_modules(start_dir: Path, pattern: str = DEFAULT_PATTERN) -> List[Tuple[str, Path]]:
    """Return (dotted_module_name, path) for every module ``discover`` imports.

    ``start_dir`` is also the top-level directory, which is what
    ``python -m unittest discover -s tests`` uses: modules are imported as
    ``test_foo``, not ``tests.test_foo``.  Sub-directories are only descended
    into when they are importable packages, matching unittest's own rules.
    """
    start = Path(start_dir).resolve()
    if not start.is_dir():
        raise SystemExit(f"start directory not found: {start}")

    found: List[Tuple[str, Path]] = []

    def walk(directory: Path, prefix: str) -> None:
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            if entry.is_dir():
                if entry.name.isidentifier() and (entry / "__init__.py").is_file():
                    walk(entry, f"{prefix}{entry.name}.")
                continue
            if entry.suffix != ".py" or not fnmatch.fnmatch(entry.name, pattern):
                continue
            stem = entry.name[:-3]
            if not stem.isidentifier():
                continue
            found.append((f"{prefix}{stem}", entry))

    walk(start, "")
    return found


def detect_serial_reasons(path: Path) -> List[str]:
    """Return the reasons a module must not run alongside another process."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ["unreadable source (conservative)"]
    return [reason for reason, rule in SERIAL_RULES if rule.search(text)]


def classify(
    modules: Iterable[Tuple[str, Path]],
    forced_serial: Iterable[str] = (),
    detect: bool = True,
) -> Tuple[List[str], List[str], Dict[str, str]]:
    """Split modules into (parallel, serial, reasons)."""
    forced = {name for name in forced_serial}
    parallel: List[str] = []
    serial: List[str] = []
    reasons: Dict[str, str] = {}
    for name, path in modules:
        reason: Optional[str] = None
        if name in SERIAL_MODULES:
            reason = SERIAL_MODULES[name]
        elif name in forced or path.name in forced:
            reason = "requested with --serial"
        elif detect:
            hits = detect_serial_reasons(path)
            if hits:
                reason = "; ".join(hits)
        if reason is None:
            parallel.append(name)
        else:
            serial.append(name)
            reasons[name] = reason
    return parallel, serial, reasons


def has_module_fixture(path: Path) -> bool:
    try:
        return bool(MODULE_FIXTURE.search(Path(path).read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return True


# --------------------------------------------------------------------------
# worker
# --------------------------------------------------------------------------
def _redirect_to(path: Path) -> None:
    """Send this process's stdout/stderr (and its children) to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sys.stdout.flush()
    sys.stderr.flush()
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    os.dup2(handle, 1)
    os.dup2(handle, 2)
    if handle > 2:
        os.close(handle)
    sys.stdout = os.fdopen(1, "w", buffering=1, encoding="utf-8", errors="replace")
    sys.stderr = os.fdopen(2, "w", buffering=1, encoding="utf-8", errors="replace")


class _RecordingResult(unittest.TextTestResult):
    """TextTestResult that also records every executed test id with timings."""

    def __init__(self, stream, descriptions: bool, verbosity: int) -> None:
        super().__init__(stream, descriptions, verbosity)
        self.executed: List[Tuple[str, float]] = []
        self._started: Optional[float] = None

    def startTest(self, test) -> None:
        self._started = time.monotonic()
        super().startTest(test)

    def stopTest(self, test) -> None:
        elapsed = time.monotonic() - (self._started or time.monotonic())
        self.executed.append((test.id(), elapsed))
        super().stopTest(test)


def _outcome_table(result: _RecordingResult) -> List[dict]:
    """Merge the authoritative result lists into one record per test id."""
    order: List[str] = []
    detail: Dict[str, dict] = {}

    for test_id, seconds in result.executed:
        if test_id not in detail:
            order.append(test_id)
            detail[test_id] = {
                "id": test_id,
                "outcome": "success",
                "seconds": round(seconds, 6),
                "message": "",
            }

    def apply(entries, outcome: str) -> None:
        for entry in entries:
            # skipped/failed lists hold (test, detail) pairs; the
            # unexpected-success list holds bare TestCase instances.
            test, info = entry if isinstance(entry, tuple) else (entry, "")
            # A failing or skipping subTest belongs to its parent test: the
            # serial runner counts it once, so it must be counted once here.
            parent = getattr(test, "test_case", None)
            if parent is not None:
                info = f"{test.id()}\n{info}" if isinstance(info, str) else info
                test = parent
            test_id = test.id()
            if test_id not in detail:
                order.append(test_id)
                detail[test_id] = {"id": test_id, "outcome": outcome, "seconds": 0.0, "message": ""}
            record = detail[test_id]
            # failure/error wins over skip; keep the first decisive outcome
            if record["outcome"] in ("success", "skip", "expectedFailure", "unexpectedSuccess"):
                record["outcome"] = outcome
            message = info if isinstance(info, str) else ""
            if message and not record["message"]:
                record["message"] = message

    apply(result.failures, "failure")
    apply(result.errors, "error")
    apply(result.skipped, "skip")
    apply(result.expectedFailures, "expectedFailure")
    apply(result.unexpectedSuccesses, "unexpectedSuccess")
    return [detail[test_id] for test_id in order]


def _failed_import_suite(name: str, exc: Optional[BaseException] = None):
    """Reproduce unittest.loader's failed/skipped import entry.

    ``discover`` turns an import error into ``unittest.loader._FailedTest.<name>``
    and a module-level ``SkipTest`` into a skipped entry; a worker must do the
    same or the merged id set would differ from the serial run.
    """
    try:
        from unittest import loader as _loader

        if exc is not None:
            return _loader._make_skipped_test(name, exc, unittest.TestSuite)
        made = _loader._make_failed_import_test(name, unittest.TestSuite)
        # Python 3.14 returns (suite, message); earlier versions return the suite.
        return made[0] if isinstance(made, tuple) else made
    except Exception:  # pragma: no cover - private API changed
        failure = _loader._FailedTest(name, ImportError(f"failed to import {name}"))
        return unittest.TestSuite([failure])


def _slice_suite(suite, index: int, parts: int):
    """Take every ``parts``-th top-level class of ``suite``.

    Round-robin, not contiguous: a module's cost is concentrated in one or two
    classes, so spreading them beats handing one slice all the heavy classes.
    """
    children = list(suite)
    return unittest.TestSuite(children[index::parts])


def shard_main(spec: dict) -> None:
    """Entry point of a worker process: run the assigned units, write JSON."""
    os.chdir(spec["root"])
    start_dir = Path(spec["start_dir"]).resolve()
    _redirect_to(Path(spec["log"]))

    if str(start_dir) not in sys.path:
        sys.path.insert(0, str(start_dir))

    loader = unittest.TestLoader()
    result = _RecordingResult(sys.stderr, False, 1)
    units: List[dict] = list(spec["units"])
    module_seconds: Dict[str, float] = {}
    verdict = "OK"
    error = ""
    started = time.monotonic()
    try:
        for unit in units:
            name = unit["module"]
            index, parts = unit.get("slice") or (0, 1)
            module_started = time.monotonic()
            try:
                suite = loader.loadTestsFromName(name)
            except unittest.SkipTest as exc:
                suite = _failed_import_suite(name, exc)
            except Exception:
                suite = _failed_import_suite(name)
            if parts > 1:
                suite = _slice_suite(suite, index, parts)
            suite.run(result)
            module_seconds[name] = round(
                module_seconds.get(name, 0.0) + time.monotonic() - module_started, 6
            )
        records = _outcome_table(result)
    except BaseException as exc:  # worker machinery failed, not a test failure
        records = _outcome_table(result)
        verdict = "ERROR"
        error = f"{type(exc).__name__}: {exc}"
    payload = {
        "shard": spec["shard"],
        "units": units,
        "modules": sorted({unit["module"] for unit in units}),
        "serial": bool(spec.get("serial")),
        "elapsed": round(time.monotonic() - started, 3),
        "verdict": verdict,
        "error": error,
        "tests": records,
        "module_seconds": module_seconds,
    }
    tmp = Path(spec["result"]).with_suffix(Path(spec["result"]).suffix + ".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, spec["result"])
    print(f"VERDICT {verdict}: {len(records)} tests, {len(units)} units", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    if verdict != "OK":
        os._exit(2)


# --------------------------------------------------------------------------
# parent
# --------------------------------------------------------------------------
def module_costs(
    modules: Sequence[str], paths: Dict[str, Path], timings: Dict[str, float]
) -> List[float]:
    """Measured seconds when known, source bytes as the fallback proxy."""
    costs = []
    for name in modules:
        if name in timings and timings[name] > 0:
            costs.append(float(timings[name]))
        else:
            try:
                costs.append(max(float(paths[name].stat().st_size), 1.0))
            except OSError:
                costs.append(1.0)
    return costs


def plan_units(
    modules: Sequence[str],
    paths: Dict[str, Path],
    timings: Dict[str, float],
    jobs: int,
    split_over: Optional[float] = None,
) -> List[dict]:
    """Expand modules into shard units, slicing only measured heavyweights."""
    costs = module_costs(modules, paths, timings)
    measured = {name for name in modules if timings.get(name, 0) > 0}
    if split_over is None:
        # Only measured costs can justify slicing: a byte count is not a time.
        split_over = (sum(costs) / max(1, jobs)) if measured else 0.0
    units: List[dict] = []
    for name, cost in zip(modules, costs):
        parts = 1
        if split_over and cost > split_over and name in measured and not has_module_fixture(paths[name]):
            parts = min(MAX_SLICES, max(2, math.ceil(cost / split_over)))
        for index in range(parts):
            units.append({"module": name, "slice": [index, parts], "weight": cost / parts})
    return units


def assign(units: Sequence[dict], jobs: int) -> List[List[dict]]:
    """Greedy longest-processing-time assignment of units to shards."""
    if not units:
        return []
    count = max(1, min(jobs, len(units)))
    shards: List[List[dict]] = [[] for _ in range(count)]
    load = [0.0] * count
    ordered = sorted(units, key=lambda unit: (-unit["weight"], unit["module"], unit["slice"]))
    for unit in ordered:
        index = min(range(count), key=lambda i: (load[i], i))
        shards[index].append(unit)
        load[index] += unit["weight"]
    for shard in shards:
        shard.sort(key=lambda unit: (unit["module"], unit["slice"]))
    return [shard for shard in shards if shard]


def _launch(specs: Sequence[dict], timeout: float) -> List[dict]:
    """Start one process per shard and wait for every verdict.

    A worker that hangs is terminated at the deadline; a worker that exits
    without a result file leaves its units unaccounted for, which the caller
    turns into a failure -- never into a skip.
    """
    ctx = multiprocessing.get_context("spawn")
    processes = []
    for spec in specs:
        process = ctx.Process(
            target=shard_main, args=(spec,), name=f"canopy-shard-{spec['shard']}"
        )
        process.daemon = False
        process.start()
        processes.append((process, spec, time.monotonic() + timeout))

    outcomes: List[dict] = []
    for process, spec, deadline in processes:
        process.join(max(0.0, deadline - time.monotonic()))
        timed_out = process.is_alive()
        if timed_out:
            process.terminate()
            process.join(10)
            if process.is_alive():
                process.kill()
                process.join(10)
        outcomes.append({"spec": spec, "exitcode": process.exitcode, "timed_out": timed_out})
    return outcomes


def _read_payload(spec: dict) -> Optional[dict]:
    try:
        return json.loads(Path(spec["result"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _tail(path: Path, limit: int = 4000) -> str:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-limit:]


def _load_timings(explicit: Optional[str]) -> Dict[str, float]:
    path = Path(explicit) if explicit else DEFAULT_TIMINGS
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(key): float(value) for key, value in data.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _spec(shard, start_dir: Path, units: List[dict], out_dir: Path, serial: bool) -> dict:
    label = "serial" if serial else f"shard-{shard}"
    return {
        "shard": shard,
        "root": str(ROOT),
        "start_dir": str(start_dir),
        "units": units,
        "log": str(out_dir / f"{label}.log"),
        "result": str(out_dir / f"{label}.json"),
        "serial": serial,
    }


def run(args) -> int:
    start_dir = Path(args.start_dir).resolve()
    modules = discover_modules(start_dir, args.pattern)
    paths = dict(modules)
    order = [name for name, _ in modules]

    parallel, serial, reasons = classify(
        modules, forced_serial=args.serial or (), detect=not args.no_detect_serial
    )
    jobs = max(1, args.jobs if args.jobs is not None else DEFAULT_JOBS)
    if args.serial_only:
        parallel = []

    timings = _load_timings(args.timings)
    units = plan_units(parallel, paths, timings, jobs, args.split_over)

    if args.dry_run:
        print(f"start-dir: {start_dir}")
        print(
            f"modules: {len(order)}  parallel modules: {len(parallel)}  units: {len(units)}  "
            f"serial: {len(serial)}  jobs: {jobs}"
        )
        for name in serial:
            print(f"  serial: {name} ({reasons[name]})")
        for name in sorted({unit["module"] for unit in units if unit["slice"][1] > 1}):
            parts = next(unit["slice"][1] for unit in units if unit["module"] == name)
            print(f"  sliced: {name} x{parts}")
        return 0

    out_dir = Path(args.result_dir).resolve() if args.result_dir else None
    if out_dir is None:
        import tempfile

        out_dir = Path(tempfile.mkdtemp(prefix="canopy-test-runner-"))
    out_dir.mkdir(parents=True, exist_ok=True)

    parallel_specs = [
        _spec(index, start_dir, shard, out_dir, False) for index, shard in enumerate(assign(units, jobs))
    ]
    serial_specs = (
        [
            _spec(
                "serial",
                start_dir,
                [{"module": name, "slice": [0, 1], "weight": 0.0} for name in sorted(serial)],
                out_dir,
                True,
            )
        ]
        if serial
        else []
    )

    started = time.monotonic()
    # Parallel shards first; the serial phase is a separate process launched
    # after them so a serial module never overlaps a parallel one.
    outcomes = _launch(parallel_specs, args.timeout) if parallel_specs else []
    if serial_specs:
        outcomes += _launch(serial_specs, args.timeout)
    elapsed = time.monotonic() - started

    problems: List[str] = []
    records: List[dict] = []
    module_seconds: Dict[str, float] = {}
    shard_lines: List[str] = []
    tested_modules = set()
    reported_units = set()

    for outcome in outcomes:
        spec = outcome["spec"]
        payload = _read_payload(spec)
        label = "serial" if spec["serial"] else f"shard {spec['shard']}"
        if payload is None:
            detail = "timed out" if outcome["timed_out"] else f"exit {outcome['exitcode']}"
            problems.append(f"{label}: no verdict ({detail})")
            shard_lines.append(f"{label}: FAILED - no verdict ({detail})")
            tail = _tail(Path(spec["log"]))
            if tail:
                problems.append(f"{label} log tail:\n{tail}")
            continue
        if payload.get("verdict") != "OK":
            problems.append(f"{label}: worker error {payload.get('error') or payload.get('verdict')}")
        counts = {"failure": 0, "error": 0, "skip": 0, "expectedFailure": 0, "unexpectedSuccess": 0}
        for record in payload["tests"]:
            records.append(record)
            if record["outcome"] in counts:
                counts[record["outcome"]] += 1
        tested_modules.update(unit["module"] for unit in payload.get("units", []))
        reported_units.update((unit["module"], tuple(unit["slice"])) for unit in payload.get("units", []))
        module_seconds.update(payload.get("module_seconds", {}))
        sliced_here = sum(1 for unit in payload.get("units", []) if unit["slice"][1] > 1)
        shard_lines.append(
            f"{label}: {len(payload['modules'])} modules, {len(payload.get('units', []))} units, "
            f"{len(payload['tests'])} tests, "
            f"{counts['failure'] + counts['error']} failed, "
            f"{counts['skip'] + counts['expectedFailure']} skipped, {payload['elapsed']:.1f}s"
            + (f", {sliced_here} sliced" if sliced_here else "")
        )

    expected = set(parallel) | set(serial)
    missing = sorted(expected - tested_modules)
    if missing:
        problems.append(f"modules with no shard result: {', '.join(missing)}")
    silent_units = [
        f"{unit['module']}[{unit['slice'][0]}/{unit['slice'][1]}]"
        for unit in units
        if (unit["module"], tuple(unit["slice"])) not in reported_units
    ]
    if silent_units:
        problems.append(f"units that never reported: {', '.join(silent_units)}")
    unclassified = [name for name in order if name not in parallel and name not in serial]
    if unclassified:
        problems.append(f"modules not classified: {', '.join(unclassified)}")

    position = {name: index for index, name in enumerate(order)}

    def sort_key(record: dict) -> Tuple[int, str]:
        # Re-exported suites carry a different module prefix than the file that
        # discovery loads, so match the longest module prefix, not the first
        # dotted component.
        for name in reversed(order):
            if record["id"].startswith(name + "."):
                return (position[name], record["id"])
        return (len(order), record["id"])

    records.sort(key=sort_key)

    failures = [r for r in records if r["outcome"] in ("failure", "error", "unexpectedSuccess")]
    skipped = [r for r in records if r["outcome"] in ("skip", "expectedFailure")]
    failure_count = sum(1 for r in records if r["outcome"] in ("failure", "unexpectedSuccess"))
    error_count = sum(1 for r in records if r["outcome"] == "error")
    sliced = sorted({unit["module"] for unit in units if unit["slice"][1] > 1})

    print(f"start-dir: {start_dir}")
    print(
        f"jobs: {jobs}  modules: {len(order)}  parallel modules: {len(parallel)}  "
        f"units: {len(units)}  serial modules: {len(serial)}"
    )
    for line in shard_lines:
        print("  " + line)
    if sliced:
        print("sliced at class boundaries (measured cost over the fair share): " + ", ".join(sliced))
    if serial:
        print("serial phase (never overlaps parallel shards):")
        for name in sorted(serial):
            print(f"  {name}  [{reasons[name]}]")
    for problem in problems:
        print(problem)

    if failures:
        print()
        print("FAILED TESTS")
        for record in failures:
            label = "ERROR" if record["outcome"] == "error" else "FAIL"
            print(f"{label}: {record['id']}")
            message = (record.get("message") or "").strip()
            if message:
                for line in message.splitlines()[-12:]:
                    print(f"    {line}")
    print()
    print(f"Ran {len(records)} tests in {elapsed:.3f}s")
    lost = sum(1 for problem in problems if "no verdict" in problem)
    if lost:
        print(f"{lost} shard(s) produced no verdict; tests inside them are unknown, not passed")
    if failures or problems:
        extra = f", shard_problems={len(problems)}" if problems else ""
        print(f"FAILED (failures={failure_count}, errors={error_count}, skipped={len(skipped)}{extra})")
    else:
        print(f"OK (skipped={len(skipped)})")

    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "tests": records,
                    "modules": {name: True for name in order},
                    "units": units,
                    "sliced": sliced,
                    "parallel": parallel,
                    "serial": serial,
                    "serial_reasons": reasons,
                    "module_seconds": module_seconds,
                    "shards": shard_lines,
                    "problems": problems,
                    "elapsed": round(elapsed, 3),
                    "jobs": jobs,
                }
            ),
            encoding="utf-8",
        )
    if args.timings_out and module_seconds:
        Path(args.timings_out).write_text(
            json.dumps(module_seconds, indent=0, sort_keys=True), encoding="utf-8"
        )

    return 0 if not failures and not problems else 1


def parse_args(argv: Optional[Sequence[str]] = None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start-dir", default=str(DEFAULT_START_DIR), help="discovery root (default: tests)")
    parser.add_argument("--pattern", default=DEFAULT_PATTERN, help="module pattern (default: test*.py)")
    parser.add_argument("--jobs", type=int, default=None, help="parallel shards (default: os.cpu_count())")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="per-phase timeout in seconds")
    parser.add_argument("--serial", action="append", default=[], help="module to run in the serial phase (repeatable)")
    parser.add_argument("--no-detect-serial", action="store_true", help="only use --serial and the built-in list")
    parser.add_argument("--serial-only", action="store_true", help="run only the serial phase")
    parser.add_argument(
        "--timings", default=None, help="module->seconds cost file (default: tools/ci/module_timings.json)"
    )
    parser.add_argument("--timings-out", default=None, help="write measured module->seconds here")
    parser.add_argument(
        "--split-over", type=float, default=None, help="slice modules costing more than this many seconds"
    )
    parser.add_argument("--json", default=None, help="write the merged report here")
    parser.add_argument("--result-dir", default=None, help="keep per-shard logs/results here")
    parser.add_argument("--dry-run", action="store_true", help="print the classification and exit")
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
