#!/usr/bin/env python3
"""Run the Canopy unittest suite as deterministic, parallel shards.

The full suite is thousands of tests in independent modules and takes tens of
minutes single-threaded, which makes every trunk verification expensive.  This
runner splits the test *modules* into N shards with a deterministic rule, runs
one child process per shard (bounded worker count), captures each shard's
output to a file, and merges the results into one summary and one verdict.

Design constraints that the implementation deliberately keeps:

* Determinism - the same module set, sizes and shard count always produce the
  same shards.  Assignment uses longest-processing-time-first placement keyed
  on module source size (a cheap proxy for cost, no import needed), with module
  count as the tie-break, so both file count and module size are balanced.
* unittest semantics - each shard child runs ``unittest`` in-process, so skip
  counting, ``setUpClass``/``tearDownClass`` scope, ``expectedFailure`` and
  ``load_tests`` behave exactly as ``python -m unittest`` does.  A skipped test
  is a skip, not a pass; a module that fails to import is an error.
* Fail closed - a shard that crashes (segfault, ``os._exit``, killed process)
  or exceeds its timeout is a *failure* with the captured crash text, never a
  silent pass.  The overall exit status is 0 only when every shard passed.
* Bounded - per-shard timeout, per-shard output cap, and a child that never
  spawns further workers (it refuses to run with a worker count above 1).

Usage:
    python tools/ci/run_tests_sharded.py --list -w 4
    python tools/ci/run_tests_sharded.py -w 4 --timeout 2400
    python tools/ci/run_tests_sharded.py -w 4 --json-out summary.json

Timings outputs have ONE source: the run's measured per-module ``module_timings``
(stem -> seconds).  ``--timings-out`` writes that map byte-identically in the
balancer format (stem keys).  When the requested ``--timings-out`` path is the
canonical ``tools/ci/suite_timings.json`` or resolves beside it in ``tools/ci/``,
a companion ``suite_timings.json`` (filename -> seconds, the format
``tests/test_c100_suite_duration_budget.py`` reads) is written from the same
measured map.  Scratch/temp ``--timings-out`` paths emit the primary file only.

The child entry point (``--child-payload``) is private plumbing; do not call it
directly.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Sequence

DEFAULT_SHARDS = 4
MAX_SHARDS = 64
DEFAULT_TIMEOUT_S = 1800.0
DEFAULT_MAX_OUTPUT_BYTES = 2_000_000
CHILD_ENV_FLAG = "CANOPY_TEST_SHARD_CHILD"
CRASH_TAIL_CHARS = 4000

# Canonical companion timings path (filename -> seconds) read by
# tests/test_c100_suite_duration_budget.py.  Emitted only when the requested
# --timings-out path resolves to this file or beside it in tools/ci/.
SUITE_TIMINGS_PATH = Path(__file__).resolve().parent / "suite_timings.json"
SUITE_TIMINGS_NAME = SUITE_TIMINGS_PATH.name

EXIT_PASS = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2

# Restart-safe child drains: stop reading a dead pipe after this long.
_PUMP_JOIN_S = 10.0


# ---------------------------------------------------------------------------
# discovery and assignment (pure, deterministic, unit tested)
# ---------------------------------------------------------------------------


def discover_modules(tests_dir: Path | str) -> list[str]:
    """Return the sorted module names of ``tests/test_*.py``.

    Discovery is deliberately shallow and name-based, matching the Foundation
    CI invocation ``python -m unittest discover -s tests``: the suite is a flat
    directory of top-level modules (helper modules such as
    ``ci_fault_signature`` are imported by the tests, not discovered).
    """
    tests_dir = Path(tests_dir)
    if not tests_dir.is_dir():
        raise FileNotFoundError(f"tests directory not found: {tests_dir}")
    return sorted(p.stem for p in tests_dir.glob("test_*.py") if p.is_file())


def module_sizes(tests_dir: Path | str, modules: Iterable[str]) -> dict[str, int]:
    """Map module name -> source byte size (0 when the file is missing)."""
    tests_dir = Path(tests_dir)
    sizes: dict[str, int] = {}
    for name in modules:
        path = tests_dir / f"{name}.py"
        try:
            sizes[name] = path.stat().st_size
        except OSError:
            sizes[name] = 0
    return sizes


def module_costs(
    modules: Sequence[str],
    sizes: Mapping[str, int],
    durations: Mapping[str, float] | None = None,
) -> dict[str, float]:
    """Return a per-module cost in seconds for shard balancing.

    Source bytes are only a rough proxy: a small module that shells out to a
    build gate costs far more than a large module of pure string assertions.
    When ``durations`` (a measured ``module -> seconds`` map from an earlier
    run) covers part of the suite, the byte proxy is calibrated against it so
    measured and unmeasured modules share one unit.  Without any measurements
    the cost is simply the source size, and the rule stays deterministic.
    """
    if not durations:
        return {name: float(sizes.get(name, 0)) for name in modules}

    measured = {
        name: float(durations[name])
        for name in modules
        if name in durations and float(durations[name]) > 0.0
    }
    if not measured:
        return {name: float(sizes.get(name, 0)) for name in modules}

    measured_bytes = sum(sizes.get(name, 0) for name in measured) or 1
    measured_seconds = sum(measured.values())
    # Calibrate the byte proxy with the median measured throughput: a single
    # outlier (tiny module, huge runtime) must not skew every unmeasured module.
    rates = sorted(
        sizes.get(name, 0) / measured[name]
        for name in measured
        if sizes.get(name, 0) > 0 and measured[name] > 0
    )
    if rates:
        mid = len(rates) // 2
        median_rate = rates[mid] if len(rates) % 2 else (rates[mid - 1] + rates[mid]) / 2
    else:  # pragma: no cover - all measured modules had empty files
        median_rate = measured_bytes / measured_seconds
    median_rate = max(median_rate, 1.0)
    return {
        name: measured.get(name, max(sizes.get(name, 0) / median_rate, 0.0)) for name in modules
    }


def assign_shards(
    modules: Sequence[str],
    sizes: Mapping[str, int],
    shards: int,
    balance: str = "size",
    costs: Mapping[str, float] | None = None,
) -> list[list[str]]:
    """Split ``modules`` into exactly ``shards`` deterministic buckets.

    ``balance="size"`` (default) sorts by descending cost then name and places
    each module into the least loaded bucket, where load is
    ``(cost, module_count, bucket_index)`` and no bucket may exceed
    ``ceil(modules / shards)`` files.  That minimises the slowest shard while
    guaranteeing the file count stays within one of the ideal split - a single
    dominant module cannot starve the other shards.  ``costs`` defaults to the
    source sizes; pass ``module_costs(..., durations)`` to balance on measured
    run time instead.

    ``balance="count"`` round-robins the name-sorted list, which gives an exact
    file-count split and ignores size.

    Every bucket is returned sorted by name.  With more shards than modules the
    trailing buckets are empty rather than omitted - an empty shard is a valid
    shard that runs zero tests and passes.
    """
    if shards < 1:
        raise ValueError("shards must be >= 1")
    if balance not in ("size", "count"):
        raise ValueError(f"unknown balance rule: {balance!r}")
    weights = costs if costs is not None else {name: float(sizes.get(name, 0)) for name in modules}

    buckets: list[list[str]] = [[] for _ in range(shards)]

    if balance == "count":
        for index, name in enumerate(sorted(modules)):
            buckets[index % shards].append(name)
    else:
        ordered = sorted(modules, key=lambda name: (-weights.get(name, 0.0), name))
        load = [0.0] * shards
        counts = [0] * shards
        # Hard file-count quota so cost balancing can never starve a shard: a
        # dominant heavy module must not pull every filler into its own bucket.
        quota = -(-len(modules) // shards)
        for name in ordered:
            candidates = [i for i in range(shards) if counts[i] < quota] or list(range(shards))
            target = min(candidates, key=lambda i: (load[i], counts[i], i))
            buckets[target].append(name)
            load[target] += weights.get(name, 0.0)
            counts[target] += 1

    return [sorted(bucket) for bucket in buckets]


def shard_weight(modules: Sequence[str], sizes: Mapping[str, int]) -> int:
    """Total source bytes of a shard, the balance metric reported by --list."""
    return sum(sizes.get(name, 0) for name in modules)


def read_timings(path: Path | str) -> dict[str, float]:
    """Load a ``module -> seconds`` map written by ``--timings-out``."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"timings file must be a JSON object: {path}")
    return {str(name): float(value) for name, value in data.items()}


def _suite_timings_companion(requested: Path | str) -> Path | None:
    """Return the companion path, or None when emission is not requested.

    Companion ``suite_timings.json`` (filename -> seconds) is written only when
    the requested ``--timings-out`` path is the canonical
    ``tools/ci/suite_timings.json`` or resolves beside it in ``tools/ci/``.
    Scratch/temp paths get the primary balancer file only.
    """
    requested_path = Path(requested).resolve()
    if requested_path == SUITE_TIMINGS_PATH:
        return SUITE_TIMINGS_PATH
    if requested_path.parent == SUITE_TIMINGS_PATH.parent:
        return SUITE_TIMINGS_PATH
    return None


def write_timings_outputs(requested: Path | str, measured: Mapping[str, float]) -> list[Path]:
    """Write the primary timings file and, when gated on, its companion.

    Both files derive from the same measured ``module_timings`` map (ONE
    source).  The primary ``--timings-out`` file stays byte-identical to the
    pre-companion writer (stem -> seconds, balancer format).  The companion
    ``suite_timings.json`` is written only when ``_suite_timings_companion``
    requests it, with filename -> seconds keys for the budget reader.
    """
    requested_path = Path(requested)
    requested_path.write_text(
        json.dumps(measured, indent=1, sort_keys=True), encoding="utf-8", newline=""
    )
    written = [requested_path]
    companion = _suite_timings_companion(requested_path)
    if companion is not None:
        by_filename = {f"{name}.py": seconds for name, seconds in measured.items()}
        companion.parent.mkdir(parents=True, exist_ok=True)
        companion.write_text(
            json.dumps(by_filename, indent=1, sort_keys=True), encoding="utf-8", newline=""
        )
        written.append(companion)
    return written


# ---------------------------------------------------------------------------
# child process: runs one shard sequentially, in-process, unittest-native
# ---------------------------------------------------------------------------


def _json_line(handle, payload: Mapping) -> None:
    handle.write(json.dumps(payload, sort_keys=True) + "\n")
    handle.flush()
    os.fsync(handle.fileno())


def _test_id(test) -> str:
    try:
        return test.id()
    except Exception:  # pragma: no cover - defensive, custom TestCase subclass
        return repr(test)


def _record_failures(items, kind: str) -> list[dict]:
    out = []
    for test, text in items:
        out.append({"test": _test_id(test), "kind": kind, "traceback": text or ""})
    return out


def run_module(name: str, stream) -> dict:
    """Import one test module and run its suite, returning a result record.

    The record is written by the caller to the shard's JSONL file, so a crash
    in a later module still leaves the earlier modules' results on disk.
    """
    started = time.monotonic()
    record: dict = {
        "event": "module_result",
        "module": name,
        "status": "pass",
        "ran": 0,
        "failures": [],
        "errors": [],
        "skipped": 0,
        "expected_failures": 0,
        "unexpected_successes": 0,
        "duration_s": 0.0,
    }
    try:
        module = importlib.import_module(name)
    except BaseException:
        record["status"] = "import_error"
        record["import_error"] = traceback.format_exc()
        record["duration_s"] = round(time.monotonic() - started, 3)
        stream.write(f"\n=== IMPORT ERROR: {name} ===\n{record['import_error']}\n")
        stream.flush()
        return record

    loader = unittest.TestLoader()
    try:
        suite = loader.loadTestsFromModule(module)
    except BaseException:
        record["status"] = "load_error"
        record["import_error"] = traceback.format_exc()
        record["duration_s"] = round(time.monotonic() - started, 3)
        stream.write(f"\n=== TEST LOAD ERROR: {name} ===\n{record['import_error']}\n")
        stream.flush()
        return record

    runner = unittest.TextTestRunner(stream=stream, verbosity=2, failfast=False)
    result = runner.run(suite)

    record["ran"] = int(result.testsRun)
    record["failures"] = _record_failures(result.failures, "failure")
    record["errors"] = _record_failures(result.errors, "error")
    record["skipped"] = len(result.skipped)
    record["expected_failures"] = len(result.expectedFailures)
    record["unexpected_successes"] = len(result.unexpectedSuccesses)
    record["duration_s"] = round(time.monotonic() - started, 3)
    if record["failures"] or record["errors"] or record["unexpected_successes"]:
        record["status"] = "fail"
    return record


def child_main(payload_path: str) -> int:
    """Run one shard's modules sequentially in this process.

    Never spawns workers: this entry point exists so that a shard is one bounded
    process.  Exit status is 0 when every module passed, 1 for test failures or
    import errors, 2 for a malformed payload.
    """
    payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    modules = list(payload["modules"])
    workers = int(payload.get("workers", 1))
    if workers != 1:
        sys.stderr.write("refusing to run a shard child with workers != 1\n")
        return EXIT_USAGE

    repo_root = Path(payload["repo_root"]).resolve()
    tests_dir = Path(payload["tests_dir"]).resolve()
    result_path = Path(payload["result_path"])

    for entry in (str(repo_root), str(tests_dir)):
        if entry in sys.path:
            sys.path.remove(entry)
        sys.path.insert(0, entry)
    os.chdir(repo_root)

    for name in ("stdout", "stderr"):
        stream_obj = getattr(sys, name)
        reconfigure = getattr(stream_obj, "reconfigure", None)
        if reconfigure is None:  # pragma: no cover - already UTF-8 capable
            continue
        try:  # keep operator text readable even on a cp1252 console pipe
            reconfigure(encoding="utf-8", errors="replace", newline="\n")
        except Exception:  # pragma: no cover - non-reconfigurable stream
            pass

    stream = sys.stdout
    failures = 0
    total_ran = 0
    with open(result_path, "w", encoding="utf-8", newline="\n") as handle:
        _json_line(handle, {"event": "shard_start", "modules": modules, "pid": os.getpid()})
        for name in modules:
            _json_line(handle, {"event": "module_start", "module": name})
            try:
                record = run_module(name, stream)
            except BaseException:
                record = {
                    "event": "module_result",
                    "module": name,
                    "status": "error",
                    "ran": 0,
                    "failures": [],
                    "errors": [{"test": name, "kind": "error", "traceback": traceback.format_exc()}],
                    "skipped": 0,
                    "expected_failures": 0,
                    "unexpected_successes": 0,
                    "duration_s": 0.0,
                }
                sys.stderr.write(f"\n=== MODULE ERROR: {name} ===\n{record['errors'][0]['traceback']}\n")
            total_ran += int(record.get("ran", 0))
            if record["status"] != "pass":
                failures += 1
            _json_line(handle, record)

        _json_line(
            handle,
            {
                "event": "shard_end",
                "status": "fail" if failures else "pass",
                "modules": len(modules),
                "failed_modules": failures,
                "ran": total_ran,
            },
        )
    return EXIT_FAILURE if failures else EXIT_PASS


# ---------------------------------------------------------------------------
# parent process: bounded parallel execution with caps
# ---------------------------------------------------------------------------


@dataclass
class ShardResult:
    index: int
    modules: list[str]
    status: str = "pending"  # pass | fail | crash | timeout
    exit_code: int | None = None
    duration_s: float = 0.0
    ran: int = 0
    failures: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    skipped: int = 0
    expected_failures: int = 0
    unexpected_successes: int = 0
    modules_run: int = 0
    output_bytes: int = 0
    output_truncated_bytes: int = 0
    log_path: str = ""
    result_path: str = ""
    detail: str = ""
    module_timings: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict:
        data = {
            "shard": self.index,
            "status": self.status,
            "modules": self.modules,
            "module_count": len(self.modules),
            "modules_run": self.modules_run,
            "ran": self.ran,
            "failures": self.failures,
            "errors": self.errors,
            "skipped": self.skipped,
            "expected_failures": self.expected_failures,
            "unexpected_successes": self.unexpected_successes,
            "exit_code": self.exit_code,
            "duration_s": round(self.duration_s, 3),
            "output_bytes": self.output_bytes,
            "output_truncated_bytes": self.output_truncated_bytes,
            "log_path": self.log_path,
            "result_path": self.result_path,
        }
        if self.detail:
            data["detail"] = self.detail
        return data


def _pump(stream, log_path: Path, cap: int, outcome: dict) -> None:
    """Drain a child pipe into ``log_path``, keeping at most ``cap`` bytes.

    Draining happens on a thread so a large or chatty child cannot deadlock on
    a full pipe, and so the parent can still enforce the timeout.
    """
    written = 0
    dropped = 0
    try:
        with open(log_path, "wb") as handle:
            while True:
                chunk = stream.read(65536)
                if not chunk:
                    break
                if written < cap:
                    keep = chunk[: cap - written]
                    handle.write(keep)
                    handle.flush()
                    written += len(keep)
                    dropped += len(chunk) - len(keep)
                else:
                    dropped += len(chunk)
            if dropped:
                note = (
                    f"\n[run_tests_sharded] output truncated: {dropped} bytes beyond "
                    f"the {cap}-byte per-shard cap were dropped\n"
                ).encode("utf-8")
                handle.write(note)
                handle.flush()
    finally:
        try:
            stream.close()
        except Exception:
            pass
        outcome["written"] = written
        outcome["dropped"] = dropped


def _terminate_tree(proc: subprocess.Popen) -> None:
    """Kill a child and anything it started, never the parent's process group."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:  # pragma: no cover - exercised on POSIX CI
        try:
            os.killpg(os.getpgid(proc.pid), 9)
        except Exception:
            proc.kill()
    try:
        proc.wait(timeout=10)
    except Exception:  # pragma: no cover - defensive
        pass


def _read_records(result_path: Path) -> tuple[list[dict], list[dict], dict | None]:
    """Parse a shard's JSONL file; tolerate a torn final line after a crash."""
    module_results: list[dict] = []
    module_starts: list[dict] = []
    shard_end: dict | None = None
    if not result_path.exists():
        return module_results, module_starts, shard_end
    for line in result_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        event = record.get("event")
        if event == "module_result":
            module_results.append(record)
        elif event == "module_start":
            module_starts.append(record)
        elif event == "shard_end":
            shard_end = record
    return module_results, module_starts, shard_end


def _tail(path: Path, chars: int = CRASH_TAIL_CHARS) -> str:
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return data[-chars:]


def run_shard(
    index: int,
    modules: Sequence[str],
    *,
    repo_root: Path,
    tests_dir: Path,
    work_dir: Path,
    python: str,
    timeout_s: float,
    max_output_bytes: int,
    script: Path,
) -> ShardResult:
    """Run one shard in a single bounded child process."""
    result = ShardResult(index=index, modules=list(modules))
    payload_path = work_dir / f"shard-{index:02d}-payload.json"
    result_path = work_dir / f"shard-{index:02d}-results.jsonl"
    log_path = work_dir / f"shard-{index:02d}.log"
    result.result_path = str(result_path)
    result.log_path = str(log_path)

    payload = {
        "modules": list(modules),
        "repo_root": str(repo_root),
        "tests_dir": str(tests_dir),
        "result_path": str(result_path),
        "workers": 1,
        "python": python,
    }
    payload_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    env = dict(os.environ)
    env[CHILD_ENV_FLAG] = "1"
    env.pop("PYTHONWARNINGS", None)

    popen_kwargs: dict = dict(
        cwd=str(repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        bufsize=0,
    )
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:  # pragma: no cover - POSIX
        popen_kwargs["start_new_session"] = True

    started = time.monotonic()
    proc = subprocess.Popen([python, "-u", str(script), "--child-payload", str(payload_path)], **popen_kwargs)

    outcome: dict = {}
    pump = threading.Thread(target=_pump, args=(proc.stdout, log_path, max_output_bytes, outcome), daemon=True)
    pump.start()

    timed_out = False
    deadline = started + timeout_s
    while True:
        if proc.poll() is not None:
            break
        if time.monotonic() >= deadline:
            timed_out = True
            _terminate_tree(proc)
            break
        time.sleep(0.05)

    try:
        proc.wait(timeout=30)
    except Exception:  # pragma: no cover - defensive
        _terminate_tree(proc)

    pump.join(timeout=_PUMP_JOIN_S)
    result.duration_s = time.monotonic() - started
    result.exit_code = proc.returncode
    result.output_bytes = int(outcome.get("written", 0))
    result.output_truncated_bytes = int(outcome.get("dropped", 0))

    module_results, module_starts, shard_end = _read_records(result_path)
    result.modules_run = len(module_results)
    result.module_timings = {
        rec["module"]: float(rec.get("duration_s", 0.0)) for rec in module_results if rec.get("module")
    }
    result.ran = sum(int(rec.get("ran", 0)) for rec in module_results)
    result.skipped = sum(int(rec.get("skipped", 0)) for rec in module_results)
    result.expected_failures = sum(int(rec.get("expected_failures", 0)) for rec in module_results)
    result.unexpected_successes = sum(int(rec.get("unexpected_successes", 0)) for rec in module_results)

    for rec in module_results:
        for item in rec.get("failures", []):
            result.failures.append({"module": rec["module"], **item})
        for item in rec.get("errors", []):
            result.errors.append({"module": rec["module"], **item})
        if rec.get("status") == "import_error":
            result.errors.append(
                {
                    "module": rec["module"],
                    "test": rec["module"],
                    "kind": "import_error",
                    "traceback": rec.get("import_error", ""),
                }
            )
        elif rec.get("status") == "load_error":
            result.errors.append(
                {
                    "module": rec["module"],
                    "test": rec["module"],
                    "kind": "load_error",
                    "traceback": rec.get("import_error", ""),
                }
            )

    in_flight = ""
    completed = {rec["module"] for rec in module_results}
    for start_rec in module_starts:
        name = start_rec.get("module", "")
        if name not in completed:
            in_flight = name
            break

    if timed_out:
        result.status = "timeout"
        heading = (
            f"shard {index} exceeded its {timeout_s:g}s timeout "
            f"(killed after {result.duration_s:.1f}s)"
        )
        if in_flight:
            heading += f" while running module {in_flight}"
        result.detail = heading
        result.errors.append(
            {
                "module": in_flight or f"shard-{index}",
                "test": "<shard-timeout>",
                "kind": "timeout",
                "traceback": heading + "\n\n--- output tail ---\n" + _tail(log_path),
            }
        )
    elif shard_end is not None:
        result.status = str(shard_end.get("status", "fail"))
        if result.status not in ("pass", "fail"):
            result.status = "fail"
    else:
        result.status = "crash"
        why = f"shard {index} crashed (exit code {result.exit_code}) without writing a shard summary"
        if in_flight:
            why += f"; last module started: {in_flight}"
        result.detail = why
        result.errors.append(
            {
                "module": in_flight or f"shard-{index}",
                "test": "<shard-crash>",
                "kind": "crash",
                "traceback": why + "\n\n--- output tail ---\n" + _tail(log_path),
            }
        )

    if result.status == "pass" and (result.failures or result.errors):
        # Defensive: results on disk disagree with the child's own verdict.
        result.status = "fail"
    if result.status == "fail" and result.exit_code == 0 and not (result.failures or result.errors):
        result.status = "crash"
        result.detail = f"shard {index} reported failure but recorded no failing test"
        result.errors.append(
            {
                "module": in_flight or f"shard-{index}",
                "test": "<shard-inconsistent>",
                "kind": "crash",
                "traceback": result.detail + "\n\n--- output tail ---\n" + _tail(log_path),
            }
        )
    return result


# ---------------------------------------------------------------------------
# merged summary
# ---------------------------------------------------------------------------


def summarize(results: Sequence[ShardResult], elapsed_s: float | None = None) -> dict:
    """Merge per-shard results into totals, a flat failure list and a verdict.

    Arithmetic rule: totals are sums over all shards, so a skipped test is
    counted once (never as a pass), a crashed shard contributes its recorded
    tests plus one synthetic error, and the verdict is PASS only when every
    shard is ``pass`` and the failure/error list is empty.
    """
    failures: list[dict] = []
    for shard in results:
        for item in shard.failures:
            failures.append(
                {
                    "shard": shard.index,
                    "module": item.get("module", ""),
                    "test": item.get("test", ""),
                    "kind": item.get("kind", "failure"),
                    "detail": item.get("traceback", ""),
                }
            )
        for item in shard.errors:
            failures.append(
                {
                    "shard": shard.index,
                    "module": item.get("module", ""),
                    "test": item.get("test", ""),
                    "kind": item.get("kind", "error"),
                    "detail": item.get("traceback", ""),
                }
            )

    total_ran = sum(shard.ran for shard in results)
    total_skipped = sum(shard.skipped for shard in results)
    failed_shards = sorted(
        shard.index
        for shard in results
        if shard.status != "pass" or shard.failures or shard.errors
    )
    verdict = "PASS" if not failed_shards and not failures else "FAIL"

    return {
        "verdict": verdict,
        "shards": len(results),
        "failed_shards": failed_shards,
        "total_tests": total_ran,
        "total_skipped": total_skipped,
        "total_expected_failures": sum(shard.expected_failures for shard in results),
        "total_unexpected_successes": sum(shard.unexpected_successes for shard in results),
        "total_failures": sum(len(shard.failures) for shard in results),
        "total_errors": sum(len(shard.errors) for shard in results),
        "failures": failures,
        "per_shard": [shard.to_dict() for shard in results],
        "elapsed_s": round(elapsed_s, 3) if elapsed_s is not None else None,
        "exit_code": EXIT_PASS if verdict == "PASS" else EXIT_FAILURE,
    }


def format_summary(summary: Mapping, *, max_failures: int = 25) -> str:
    """Render a compact human-readable report."""
    lines = []
    lines.append("shard  modules  ran     fail  skip  time     status")
    lines.append("-----  -------  ------  ----  ----  -------  ------")
    for shard in summary["per_shard"]:
        lines.append(
            f"{shard['shard']:>5}  {shard['module_count']:>7}  {shard['ran']:>6}  "
            f"{len(shard['failures']) + len(shard['errors']):>4}  {shard['skipped']:>4}  "
            f"{shard['duration_s']:>6.1f}s  {shard['status']}"
        )
    lines.append("")
    lines.append(
        f"TOTAL: {summary['total_tests']} tests ran, {summary['total_skipped']} skipped, "
        f"{summary['total_failures']} failures, {summary['total_errors']} errors "
        f"across {summary['shards']} shards"
    )
    if summary.get("elapsed_s") is not None:
        lines.append(f"wall time: {summary['elapsed_s']:.1f}s")
    if summary["failures"]:
        lines.append("")
        lines.append("failures:")
        for item in summary["failures"][:max_failures]:
            lines.append(f"  [shard {item['shard']}] {item['kind']}: {item['module']} :: {item['test']}")
        remaining = len(summary["failures"]) - max_failures
        if remaining > 0:
            lines.append(f"  ... {remaining} more (see the JSON summary)")
    lines.append("")
    lines.append(f"VERDICT: {summary['verdict']}")
    return "\n".join(lines)


def format_listing(
    buckets: Sequence[Sequence[str]],
    sizes: Mapping[str, int],
    costs: Mapping[str, float] | None = None,
) -> str:
    """Render the --list assignment so a human can judge balance first."""
    lines = []
    header = "shard  modules  bytes" + ("  est_s" if costs else "")
    lines.append(header)
    lines.append("-----  -------  -------" + ("  -----" if costs else ""))
    for index, bucket in enumerate(buckets):
        row = f"{index:>5}  {len(bucket):>7}  {shard_weight(bucket, sizes):>7}"
        if costs:
            row += f"  {sum(costs.get(name, 0.0) for name in bucket):>5.0f}"
        lines.append(row)
    totals = [shard_weight(bucket, sizes) for bucket in buckets]
    counts = [len(bucket) for bucket in buckets]
    if totals:
        lines.append("")
        lines.append(f"modules: {sum(counts)}  bytes: {sum(totals)}")
        lines.append(
            f"bytes per shard: min {min(totals)}  max {max(totals)}  "
            f"spread {max(totals) - min(totals)}"
        )
        if min(counts) or max(counts):
            lines.append(f"module count per shard: min {min(counts)}  max {max(counts)}")
    if costs:
        estimates = [sum(costs.get(name, 0.0) for name in bucket) for bucket in buckets]
        lines.append(
            f"estimated seconds per shard: min {min(estimates):.0f}  max {max(estimates):.0f}  "
            f"(whole suite ~{sum(estimates):.0f}s)"
        )
    for index, bucket in enumerate(buckets):
        lines.append("")
        detail = f"shard {index} ({len(bucket)} modules, {shard_weight(bucket, sizes)} bytes"
        if costs:
            detail += f", ~{sum(costs.get(name, 0.0) for name in bucket):.0f}s"
        lines.append(detail + "):")
        if not bucket:
            lines.append("  <empty>")
        for name in bucket:
            lines.append(f"  {name}  ({sizes.get(name, 0)} bytes)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_tests_sharded.py",
        description="Deterministic parallel shard runner for the Canopy unittest suite.",
    )
    parser.add_argument("-w", "--workers", type=int, default=DEFAULT_SHARDS, help="shard/worker count (default 4)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="per-shard timeout in seconds")
    parser.add_argument(
        "--max-output-bytes",
        type=int,
        default=DEFAULT_MAX_OUTPUT_BYTES,
        help="per-shard captured output cap in bytes",
    )
    parser.add_argument("--tests-dir", default=None, help="test directory (default <repo>/tests)")
    parser.add_argument("--repo-root", default=None, help="repository root (default two levels above this file)")
    parser.add_argument("--python", default=sys.executable, help="interpreter for shard children")
    parser.add_argument(
        "--balance",
        choices=("size", "count"),
        default="size",
        help="assignment rule: size-aware LPT (default) or exact module count",
    )
    parser.add_argument("--list", action="store_true", help="print the shard assignment and exit without running")
    parser.add_argument("--json-out", default=None, help="write the merged summary JSON to this path")
    parser.add_argument(
        "--timings",
        default=None,
        help="module->seconds JSON from a previous --timings-out, used to balance on measured cost",
    )
    parser.add_argument("--timings-out", default=None, help="write measured module->seconds JSON to this path")
    parser.add_argument("--work-dir", default=None, help="directory for per-shard logs/results (default: temp)")
    parser.add_argument("--max-failures-shown", type=int, default=25, help="failures printed in the text report")
    parser.add_argument(
        "--allow-nested-workers",
        action="store_true",
        help=(
            "permit an inner shard run from inside a shard child; used only by "
            "run_tests_sharded.py's own contract tests"
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # Private child entry point: one shard, one process, no workers.
    if argv[:1] == ["--child-payload"]:
        if len(argv) != 2:
            sys.stderr.write("usage: --child-payload <path>\n")
            return EXIT_USAGE
        return child_main(argv[1])

    parser = build_parser()
    args = parser.parse_args(argv)

    if os.environ.get(CHILD_ENV_FLAG) == "1" and args.workers != 1 and not args.allow_nested_workers:
        sys.stderr.write(
            "run_tests_sharded.py: refusing to start workers inside a shard child "
            "(a shard must not spawn its own workers; pass --allow-nested-workers "
            "only for this runner's own contract tests)\n"
        )
        return EXIT_USAGE
    if args.workers < 1 or args.workers > MAX_SHARDS:
        parser.error(f"--workers must be between 1 and {MAX_SHARDS}")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.max_output_bytes < 1024:
        parser.error("--max-output-bytes must be at least 1024")

    repo_root = Path(args.repo_root).resolve() if args.repo_root else _default_repo_root()
    tests_dir = Path(args.tests_dir).resolve() if args.tests_dir else repo_root / "tests"
    script = Path(__file__).resolve()

    modules = discover_modules(tests_dir)
    sizes = module_sizes(tests_dir, modules)
    durations = read_timings(args.timings) if args.timings else None
    costs = module_costs(modules, sizes, durations)
    buckets = assign_shards(modules, sizes, args.workers, balance=args.balance, costs=costs)

    if args.list:
        print(format_listing(buckets, sizes, costs if durations else None))
        return EXIT_PASS

    work_dir = Path(args.work_dir) if args.work_dir else Path(tempfile.mkdtemp(prefix="canopy-test-shards-"))
    work_dir.mkdir(parents=True, exist_ok=True)
    print(f"run_tests_sharded: {len(modules)} modules in {args.workers} shards")
    print(f"run_tests_sharded: logs in {work_dir}")

    started = time.monotonic()
    results: list[ShardResult | None] = [None] * len(buckets)
    pending: queue.Queue[int] = queue.Queue()
    for index in range(len(buckets)):
        pending.put(index)

    lock = threading.Lock()

    def worker_loop() -> None:
        while True:
            try:
                index = pending.get_nowait()
            except queue.Empty:
                return
            result = run_shard(
                index,
                buckets[index],
                repo_root=repo_root,
                tests_dir=tests_dir,
                work_dir=work_dir,
                python=args.python,
                timeout_s=args.timeout,
                max_output_bytes=args.max_output_bytes,
                script=script,
            )
            with lock:
                results[index] = result
                print(
                    f"[shard {index}] {result.status}: {result.ran} tests, "
                    f"{len(result.failures) + len(result.errors)} problems, "
                    f"{result.duration_s:.1f}s",
                    flush=True,
                )

    threads = [threading.Thread(target=worker_loop, daemon=True) for _ in range(min(args.workers, len(buckets)))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    finished = [result for result in results if result is not None]
    finished.sort(key=lambda item: item.index)
    elapsed = time.monotonic() - started
    summary = summarize(finished, elapsed)
    summary["workers"] = args.workers
    summary["balance"] = args.balance
    summary["test_modules"] = len(modules)
    summary["work_dir"] = str(work_dir)
    summary["used_measured_timings"] = bool(durations)
    summary["baseline_note"] = "single-threaded full suite baseline: 27 minutes on this host"
    for entry in summary["per_shard"]:
        entry["planned_cost_s"] = round(
            sum(costs.get(name, 0.0) for name in entry["modules"]), 1
        )

    if args.timings_out:
        measured: dict[str, float] = {}
        for result in finished:
            measured.update(result.module_timings)
        written = write_timings_outputs(args.timings_out, measured)
        print(f"module timings: {args.timings_out} ({len(measured)} modules)")
        for path in written[1:]:
            print(f"suite timings companion: {path} ({len(measured)} modules)")

    print()
    print(format_summary(summary, max_failures=args.max_failures_shown))

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
        print(f"\nsummary JSON: {args.json_out}")

    if summary["verdict"] != "PASS":
        print(f"\nshard logs: {work_dir}")
    return int(summary["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
