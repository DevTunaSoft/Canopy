#!/usr/bin/env python3
"""Bounded disk-pressure fault harness with a synthetic CI replay mode.

This tool replaces an arbitrary long soak with one adversarial question: does
the product's documented write guard fail closed under real ENOSPC, leave no
partial artifact, and recover once space is returned?

Modes
-----
* ``probe``    - read-only filesystem report and safety decision.
* ``inject``   - bounded sparse-file fill on a caller-owned, already bounded
                 filesystem, then run a caller-supplied argv under pressure and
                 again after release. Raw samples and exact rc/output are kept.
* ``generate``- write a deterministic SYNTHETIC fixture (no disk pressure).
* ``synthetic``- replay a fixture through the SAME decision/verify code as a
                 real run; used by CI on any host with no VM and no pressure.
* ``verify``   - assert the report proves pressure, safety margin, guard
                 refusal, no partial artifact and recovery.

The injector never touches the guard filesystem except to read free space. It
refuses to start when the guard filesystem has less than
``safety_margin_kib + max_write_kib`` available. The pressure filesystem is
expected to be a dedicated small tmpfs/loop mount owned by the caller; writes
are capped by ``max_write_kib``. Cleanup is in a ``finally`` block.

SYNTHETIC label: fixture replay is not a real disk-pressure observation and
must never be reported as one.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SCHEMA = "canopy-disk-pressure-report/1"
FAIL_MARKER = "CANOPY_SCAFFOLD_FAIL"
PASS_MARKER = "CANOPY_SCAFFOLD_PASS"
DEFAULT_MARGIN_KIB = 262144          # 256 MiB kept on the guard filesystem
DEFAULT_MAX_WRITE_KIB = 8192         # 8 MiB cap for the dedicated mount
DEFAULT_TARGET_FREE_KIB = 4          # stop fill at <= 4 KiB on the small mount
MAX_CHUNK_KIB = 64
MAX_REPORT_SAMPLES = 256
MAX_CAPTURE_BYTES = 16384


def _kib(value):
    if type(value) is not int or value < 0:
        raise ValueError("bound must be a non-negative integer")
    return value * 1024


def free_kib(path):
    """Available bytes for a non-root caller, in KiB.

    Linux uses statvfs.f_bavail so reserved blocks are excluded. Hosts without
    statvfs (Windows CI) use shutil.disk_usage; the synthetic mode never needs
    this function, so the fallback exists only for read-only ``probe``.
    """
    statvfs = getattr(os, "statvfs", None)
    if statvfs is not None:
        stats = statvfs(str(path))
        return (stats.f_bavail * stats.f_frsize) // 1024
    return shutil.disk_usage(str(path)).free // 1024


def _digest(text):
    return hashlib.sha256(text.encode("utf-8", "strict")).hexdigest()


def probe(guard_path, work_path, *, margin_kib, max_write_kib, target_free_kib):
    guard_free = free_kib(guard_path)
    work_free = free_kib(work_path)
    needed = margin_kib + max_write_kib
    return {
        "schema": SCHEMA,
        "mode": "probe",
        "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "guard_path": str(guard_path),
        "work_path": str(work_path),
        "guard_free_kib": guard_free,
        "work_free_kib": work_free,
        "safety_margin_kib": margin_kib,
        "max_write_kib": max_write_kib,
        "target_free_kib": target_free_kib,
        "minimum_required_guard_kib": needed,
        "safe_to_inject": guard_free >= needed,
        "decision": "SAFE" if guard_free >= needed else "REFUSED_INSUFFICIENT_MARGIN",
    }


def _run(argv, timeout_s):
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        done = subprocess.run(
            argv, capture_output=True, timeout=timeout_s, check=False,
        )
        rc = done.returncode
        out = done.stdout.decode("utf-8", "replace")[:MAX_CAPTURE_BYTES]
        err = done.stderr.decode("utf-8", "replace")[:MAX_CAPTURE_BYTES]
    except subprocess.TimeoutExpired as exc:
        rc = 124
        out = (exc.stdout or b"").decode("utf-8", "replace")[:MAX_CAPTURE_BYTES]
        err = (exc.stderr or b"").decode("utf-8", "replace")[:MAX_CAPTURE_BYTES]
        err += "[harness] TIMEOUT_EXPIRED\n"
    return {
        "argv": list(argv),
        "started_utc": started,
        "rc": rc,
        "stdout": out,
        "stderr": err,
        "stdout_sha256": _digest(out),
        "stderr_sha256": _digest(err),
    }


def _capture(run, target):
    result = dict(run)
    result["target_exists"] = Path(target).exists()
    return result


def inject(args, argv):
    """Real bounded fill; caller owns the small pressure filesystem."""
    guard_free = free_kib(args.guard_path)
    minimum = args.safety_margin_kib + args.max_write_kib
    if guard_free < minimum:
        raise SystemExit(
            "REFUSED_INSUFFICIENT_MARGIN guard_free_kib=%d minimum=%d"
            % (guard_free, minimum))
    if args.target_free_kib > args.max_write_kib:
        raise SystemExit("REFUSED_INVALID_BOUNDS target exceeds write cap")
    work = Path(args.work_path)
    if not work.is_dir():
        raise SystemExit("REFUSED_WORKDIR_NOT_DIRECTORY")
    catalog = Path(args.catalog)
    catalog.mkdir(parents=True, exist_ok=True)

    report = {
        "schema": SCHEMA,
        "mode": "REAL_BOUNDED",
        "label": "REAL_PRESSURE",
        "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "guard_path": str(args.guard_path),
        "guard_free_kib": guard_free,
        "safety_margin_kib": args.safety_margin_kib,
        "max_write_kib": args.max_write_kib,
        "target_free_kib": args.target_free_kib,
        "catalog": str(catalog),
        "samples": [],
    }
    pressure_file = work / ".canopy-disk-pressure"
    written = 0
    try:
        # A sparse file with bounded actual writes; no unbounded allocation.
        with pressure_file.open("wb") as handle:
            report["samples"].append({
                "step": "pre", "written_kib": 0, "free_kib": free_kib(work),
            })
            while written < args.max_write_kib and len(report["samples"]) < MAX_REPORT_SAMPLES:
                current = free_kib(work)
                if current <= args.target_free_kib:
                    break
                chunk = min(
                    MAX_CHUNK_KIB,
                    args.max_write_kib - written,
                    max(1, current - args.target_free_kib),
                )
                handle.write(b"\0" * (chunk * 1024))
                handle.flush()
                os.fsync(handle.fileno())
                written += chunk
                report["samples"].append({
                    "step": "fill", "written_kib": written,
                    "free_kib": free_kib(work),
                })
        report["written_kib"] = written
        report["min_free_kib"] = min(s["free_kib"] for s in report["samples"])
        report["under_pressure"] = _capture(
            _run(argv, args.timeout_s), catalog / "com.example.focus")
    finally:
        try:
            pressure_file.unlink()
        except FileNotFoundError:
            pass
        report["free_after_release_kib"] = free_kib(work)
    report["after_release"] = _capture(
        _run(argv, args.timeout_s), catalog / "com.example.focus")
    return report


def generate(args):
    """Deterministic synthetic fixture; no pressure and no product invocation."""
    fixture = {
        "schema": SCHEMA,
        "mode": "synthetic-fixture",
        "label": "SYNTHETIC",
        "guard_free_kib": 524288,
        "safety_margin_kib": 262144,
        "max_write_kib": 8192,
        "target_free_kib": 4,
        "written_kib": 8188,
        "samples": [
            {"step": "pre", "written_kib": 0, "free_kib": 8192},
            {"step": "fill", "written_kib": 4096, "free_kib": 4096},
            {"step": "fill", "written_kib": 8188, "free_kib": 4},
        ],
        "min_free_kib": 4,
        "free_after_release_kib": 8192,
        "under_pressure": {
            "argv": ["python3", "-m", "canopy_core.scaffold", "SYNTHETIC"],
            "started_utc": "2026-11-29T00:00:00Z",
            "rc": 1,
            "stdout": "",
            "stderr": FAIL_MARKER + ": could not write config\n",
            "stdout_sha256": _digest(""),
            "stderr_sha256": _digest(FAIL_MARKER + ": could not write config\n"),
            "target_exists": False,
        },
        "after_release": {
            "argv": ["python3", "-m", "canopy_core.scaffold", "SYNTHETIC"],
            "started_utc": "2026-11-29T00:00:01Z",
            "rc": 0,
            "stdout": PASS_MARKER + ": synthetic (metadata + QML stub only)\n",
            "stderr": "",
            "stdout_sha256": _digest(PASS_MARKER + ": synthetic (metadata + QML stub only)\n"),
            "stderr_sha256": _digest(""),
            "target_exists": True,
        },
    }
    Path(args.output).write_text(
        json.dumps(fixture, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("GENERATED %s sha256=%s" % (
        args.output, hashlib.sha256(Path(args.output).read_bytes()).hexdigest()))
    return 0


def synthetic(args):
    """Replay the fixture through exactly the same verifier as a real report."""
    fixture = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    report = dict(fixture)
    report["mode"] = "SYNTHETIC_REPLAY"
    report["label"] = "SYNTHETIC"
    report["source_fixture_sha256"] = hashlib.sha256(
        Path(args.fixture).read_bytes()).hexdigest()
    ok, first = verify(report)
    print("MODE\tSYNTHETIC_REPLAY")
    for code, check in CHECKS:
        passed = check_result(report, check)
        print("CHECK\t%s\t%s" % (code, "PASS" if passed else "FAIL"))
    passed_count = sum(check_result(report, check) for _, check in CHECKS)
    print("SUMMARY\tchecks=%d\tpass=%d\tfail=%d" % (
        len(CHECKS), passed_count, len(CHECKS) - passed_count))
    print("VERDICT\t%s" % ("PASS" if ok else "FAIL"))
    print("FIRST\t%s" % ("NONE" if ok else first))
    return 0 if ok else 1


CHECKS = (
    ("SCHEMA", lambda r: r.get("schema") == SCHEMA),
    ("PRESSURE_OBSERVED", lambda r: (
        isinstance(r.get("min_free_kib"), int)
        and r["min_free_kib"] <= r.get("target_free_kib", -1))),
    ("MARGIN_HELD", lambda r: (
        r.get("guard_free_kib", 0) >=
        r.get("safety_margin_kib", 1) + r.get("max_write_kib", 1))),
    ("SAMPLES_BOUNDED", lambda r: (
        isinstance(r.get("samples"), list)
        and 0 < len(r["samples"]) <= MAX_REPORT_SAMPLES)),
    ("NO_PARTIAL_ARTIFACT", lambda r: (
        r.get("under_pressure", {}).get("target_exists") is False)),
    ("GUARD_REFUSAL", lambda r: (
        FAIL_MARKER in r.get("under_pressure", {}).get("stderr", ""))),
    ("EXACT_FAILURE_RC", lambda r: (
        r.get("under_pressure", {}).get("rc") == 1)),
    ("OUTPUT_INTEGRITY", lambda r: all(
        _digest(r[phase].get(field, "")) == r[phase].get(field + "_sha256")
        for phase in ("under_pressure", "after_release")
        for field in ("stdout", "stderr"))),
    ("RECOVERY_RC", lambda r: r.get("after_release", {}).get("rc") == 0),
    ("RECOVERY_MARKER", lambda r: (
        PASS_MARKER in r.get("after_release", {}).get("stdout", ""))),
    ("PRESSURE_CEASED", lambda r: (
        r.get("free_after_release_kib", -1) > r.get("target_free_kib", 1))),
)


def check_result(report, check):
    try:
        return bool(check(report))
    except (KeyError, TypeError, ValueError):
        return False


def verify(report):
    for code, check in CHECKS:
        if not check_result(report, check):
            return False, code
    return True, "NONE"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)

    p = sub.add_parser("probe")
    p.add_argument("--guard-path", required=True)
    p.add_argument("--work-path", required=True)
    p.add_argument("--safety-margin-kib", type=int, default=DEFAULT_MARGIN_KIB)
    p.add_argument("--max-write-kib", type=int, default=DEFAULT_MAX_WRITE_KIB)
    p.add_argument("--target-free-kib", type=int, default=DEFAULT_TARGET_FREE_KIB)

    p = sub.add_parser("inject")
    p.add_argument("--guard-path", required=True)
    p.add_argument("--work-path", required=True)
    p.add_argument("--catalog", required=True)
    p.add_argument("--safety-margin-kib", type=int, default=DEFAULT_MARGIN_KIB)
    p.add_argument("--max-write-kib", type=int, default=DEFAULT_MAX_WRITE_KIB)
    p.add_argument("--target-free-kib", type=int, default=DEFAULT_TARGET_FREE_KIB)
    p.add_argument("--timeout-s", type=int, default=20)
    p.add_argument("--argv", required=True, help="JSON list of command arguments")
    p.add_argument("--output", required=True)

    p = sub.add_parser("generate")
    p.add_argument("--output", required=True)

    p = sub.add_parser("synthetic")
    p.add_argument("--fixture", required=True)

    p = sub.add_parser("verify")
    p.add_argument("--report", required=True)

    args = parser.parse_args(argv)
    if args.mode == "probe":
        print(json.dumps(probe(
            args.guard_path, args.work_path,
            margin_kib=args.safety_margin_kib,
            max_write_kib=args.max_write_kib,
            target_free_kib=args.target_free_kib), indent=2, sort_keys=True))
        return 0
    if args.mode == "generate":
        return generate(args)
    if args.mode == "synthetic":
        return synthetic(args)
    if args.mode == "verify":
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
        ok, first = verify(report)
        for code, check in CHECKS:
            try:
                passed = bool(check(report))
            except (KeyError, TypeError, ValueError):
                passed = False
            print("CHECK\t%s\t%s" % (code, "PASS" if passed else "FAIL"))
        print("SUMMARY\tchecks=%d\tpass=%d\tfail=%d" % (
            len(CHECKS), sum(bool(check(report)) for _, check in CHECKS),
            sum(not bool(check(report)) for _, check in CHECKS)))
        print("VERDICT\t%s" % ("PASS" if ok else "FAIL"))
        print("FIRST\t%s" % ("NONE" if ok else first))
        return 0 if ok else 1
    if args.mode == "inject":
        command = json.loads(args.argv)
        if not isinstance(command, list) or not command or not all(
                isinstance(part, str) for part in command):
            raise SystemExit("REFUSED_INVALID_ARGV")
        report = inject(args, command)
        Path(args.output).write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        ok, first = verify(report)
        print("MODE\tREAL_BOUNDED")
        print("WRITTEN_KIB\t%d" % report["written_kib"])
        print("MIN_FREE_KIB\t%d" % report["min_free_kib"])
        print("UNDER_RC\t%d" % report["under_pressure"]["rc"])
        print("AFTER_RC\t%d" % report["after_release"]["rc"])
        print("VERDICT\t%s" % ("PASS" if ok else "FAIL"))
        print("FIRST\t%s" % ("NONE" if ok else first))
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
