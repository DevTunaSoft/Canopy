#!/usr/bin/env python3
"""Assemble one acceptance run into one bounded record that refuses to overstate.

An acceptance run leaves several artefacts behind: a capture manifest with a
digest per state, a captured startup log (and sometimes the JSON report a
startup parser made from it), a before/after PNG pair, and the build SHA the
run claims. Assembled by hand into a report, an absent artefact silently turns
into a claim: "six verified behaviours" survives a run where four parts failed
or were never produced. This tool assembles those artefacts into one JSON
object plus a short human summary and never invents a part.

What it does
------------
* Every input is optional and named on the command line: ``--manifest-dir``,
  ``--startup-log``, ``--before``/``--after``, ``--build-sha``.
* For every artefact present it records what the producing tool said and the
  SHA-256 of the artefact bytes it read.
* Every recorded digest this head can recompute is recomputed, not quoted: the
  screenshots' bytes, and ``capture_script_sha256`` against
  ``tools/qa/capture_classic_acceptance.sh``. A manifest whose harness digest is
  absent, malformed or from another script fails by name. Two digests stay
  informational because the file they name is on the guest —
  ``build.binary_sha256`` and ``build.git_sha`` — and are only compared with
  each other and with ``--build-sha``.
* For every artefact absent it records an explicit ``status: missing`` entry
  and lists the name in the top-level ``missing`` array. An absent part has
  ``verdict: null``: nothing is synthesised for it.
* The overall verdict is the worst present part: ``failed`` if any present
  part is not clean, otherwise ``incomplete`` if anything is missing or cannot
  be checked, and ``clean`` only when every part is present and clean.
* Output is one JSON object on stdout and a short human summary on stderr;
  ``--json PATH`` also writes the same bytes to a file.

Verdict vocabulary
------------------
Parts report ``clean``, ``failed``, ``unverified`` or ``missing``. A producing
tool that says ``warnings``, ``REGRESSED`` or ``REFUSED`` is recorded as
``failed`` with its own verdict preserved under ``said``: none of those is a
clean result, and this record must not turn "not clean" into "clean". A part
that is present but cannot be judged honestly (the visual gate is absent and
the two PNGs differ) is ``unverified``, never ``failed`` and never ``clean``.

Missing versus failed versus unverified
---------------------------------------
``missing``    the artefact (or the build SHA) was not supplied, or the named
               file does not exist. No verdict is attributed.
``failed``     the artefact exists and its producer, or a local digest check
               on bytes the artefact names, says it is not clean.
``unverified`` the artefact exists but this head cannot check it, because the
               producing tool is absent and no recorded verdict was supplied.

Precedence, stated once
-----------------------
``failed`` outranks ``incomplete``: a proven failure is not softened into
"incomplete" by a second, absent part. ``missing`` names are still listed in
that case, and the summary says both. ``incomplete`` covers both a missing
part and an unverified one; ``missing`` lists only truly absent artefacts.

Producing tools absent at this head
-----------------------------------
``tools/qa/startup_report.py`` (PR #892) and ``tools/qa/visual_gate.py`` are
not at this head. This module never imports them. It reads their documented
output:

* a captured startup log is parsed here with the marker and finding rules that
  tool documents (standalone ``CANOPY_CLASSIC_WINDOW_READY``, one marker
  required, ``Cannot open:`` and QML errors fatal, warnings not clean), and a
  pre-produced ``canopy.startup-report`` JSON document is accepted as-is;
* a visual ``--visual-verdict`` file in the gate's ``canopy.visual-gate.verdict/1``
  format is accepted as-is, and its recorded PNG digests must match the bytes
  on disk;
* if neither a verdict file nor the gate tool is available, equal PNG digests
  are clean by byte identity and differing digests are ``unverified``.

Recorded fallbacks are named per part under ``fallback`` so a reader can see
that a part was not produced by its own tool at this head.

What this record cannot prove (fixed text, the same on every run)
-----------------------------------------------------------------
Bytes were not altered after hashing, the frame shows the claimed state, the
run was on a guest, and a human looked at it. See ``cannot_prove``.

Exit codes: 0 clean, 1 failed, 3 incomplete, 2 usage or IO error.

Usage
-----
    python tools/qa/acceptance_bundle.py \
        --manifest-dir out/run-01 --startup-log out/run-01/run.log \
        --before out/before.png --after out/after.png \
        --build-sha 07943b25 --json out/bundle.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SCHEMA = "canopy.acceptance-bundle/1"
SCHEMA_VERSION = 1
TOOL = "tools/qa/acceptance_bundle.py"

PART_NAMES = ("capture_manifest", "startup_log", "visual_pair", "build_sha")
PART_COUNT = len(PART_NAMES)

CLEAN = "clean"
FAILED = "failed"
UNVERIFIED = "unverified"
MISSING = "missing"

CLEAN_OVERALL = "clean"
FAILED_OVERALL = "failed"
INCOMPLETE_OVERALL = "incomplete"

MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_LOG_BYTES = 262_144
MAX_VERDICT_BYTES = 1 * 1024 * 1024
MAX_STATES = 64
MAX_REASONS = 32
READ_CHUNK = 65_536

CAPTURE_SCRIPT = ("tools", "qa", "capture_classic_acceptance.sh")
MAX_SCRIPT_BYTES = 4 * 1024 * 1024

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HEX_RE = re.compile(r"^[0-9a-f]{7,40}$")
MARKER = "CANOPY_CLASSIC_WINDOW_READY"
MARKER_RE = re.compile(r"(?<![A-Za-z0-9_])" + MARKER + r"(?![A-Za-z0-9_])")
ASSET_OPEN_RE = re.compile(r"Cannot open:\s*\S")
QML_ERROR_SIGNALS = (
    "TypeError:",
    "ReferenceError:",
    "RangeError:",
    "SyntaxError:",
    "is not a type",
    "Unable to assign",
    "Cannot assign",
    "Failed to load component",
    "QQmlApplicationEngine failed to load component",
)
QML_WARNING_SIGNALS = (
    "is not declared",
    "Injection of parameters into signal handlers is deprecated",
    "The current style does not support customization",
    "Binding loop detected",
)
BUILD_COMMIT_RE = re.compile(
    r"(?:CANOPY_BUILD_COMMIT|build[ _]commit|git[ _]commit|commit)"
    r"\s*[:=]\s*([0-9a-fA-F]{40})\b",
    re.IGNORECASE,
)
BINARY_SHA_RE = re.compile(
    r"(?:CANOPY_BINARY_SHA256|binary[ _]sha256)\s*[:=]\s*([0-9a-fA-F]{64})\b"
)

CANNOT_PROVE = (
    "bytes were not altered after hashing: this record compares recorded"
    " digests, not the chain that produced them",
    "the frame shows the claimed state: a correct render of the wrong window,"
    " overlay or scroll position is still a valid PNG",
    "the run was on a guest: a manifest or log can name a VM without proof the"
    " process ran there",
    "a human looked at it: no part of this record is owner visual acceptance",
)
CANNOT_PROVE_SHORT = (
    "bytes unaltered after hashing",
    "frame shows the claimed state",
    "run was on a guest",
    "a human looked at it",
)

STARTUP_FALLBACK = {
    "tool": "tools/qa/startup_report.py",
    "absent_at_head": True,
    "method": "parse_captured_log",
    "note": "startup_report.py is not at this head; the captured log is parsed"
    " here with its documented marker and finding rules",
}
VISUAL_FALLBACK = {
    "tool": "tools/qa/visual_gate.py",
    "absent_at_head": True,
    "method": "read_recorded_verdict_or_compare_digests",
    "note": "visual_gate.py is not at this head; a recorded"
    " canopy.visual-gate.verdict/1 file is read, otherwise equal digests are"
    " identical bytes and differing digests cannot be judged",
}


class BundleError(ValueError):
    """An input cannot be used without inventing a claim."""


# ---------------------------------------------------------------------------
# Small bounded helpers
# ---------------------------------------------------------------------------


def _path_string(value):
    if value is None:
        return None
    if not isinstance(value, (str, os.PathLike)):
        raise BundleError("path input must be a string or path-like object")
    return os.fspath(value)


def _describe(path):
    return os.fspath(path)


def _digest_file(path, cap):
    """Return (sha256, size, error). Streams; never loads a whole PNG."""
    try:
        if os.path.islink(path):
            return None, None, "path_is_symlink"
        stat = os.stat(path)
        if not os.path.isfile(path):
            return None, None, "not_a_regular_file"
        if stat.st_size > cap:
            return None, stat.st_size, "artifact_too_large"
        digest = hashlib.sha256()
        size = 0
        with open(path, "rb") as stream:
            while True:
                chunk = stream.read(READ_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > cap:
                    return None, size, "artifact_too_large"
                digest.update(chunk)
        return digest.hexdigest(), size, None
    except OSError as exc:
        return None, None, "artifact_unreadable:" + (exc.strerror or "error")


def _read_bytes(path, cap):
    """Return (bytes, error) for a bounded regular file."""
    try:
        if path.is_symlink():
            return None, "path_is_symlink"
        if not path.is_file():
            return None, "not_a_regular_file"
        size = path.stat().st_size
        if size > cap:
            return None, "artifact_too_large"
        return path.read_bytes(), None
    except OSError as exc:
        return None, "artifact_unreadable:" + (exc.strerror or "error")


def _missing(name, reason, path=None):
    entry = {
        "name": name,
        "status": MISSING,
        "missing": True,
        "reason": reason,
        "verdict": None,
    }
    if path is not None:
        entry["path"] = _describe(path)
    return entry


def _unverified(name, reasons, *, artifact=None, said=None, fallback=None):
    entry = {
        "name": name,
        "status": "present",
        "missing": False,
        "verdict": UNVERIFIED,
        "reasons": _bounded(reasons),
    }
    if artifact is not None:
        entry["artifact"] = artifact
    if said is not None:
        entry["said"] = said
    if fallback is not None:
        entry["fallback"] = fallback
    return entry


def _present(name, verdict, reasons, *, artifact, said, fallback=None, extra=None):
    entry = {
        "name": name,
        "status": "present",
        "missing": False,
        "verdict": verdict,
        "reasons": _bounded(reasons),
        "artifact": artifact,
        "said": said,
    }
    if fallback is not None:
        entry["fallback"] = fallback
    if extra:
        entry.update(extra)
    return entry


def _bounded(reasons):
    seen = []
    for reason in reasons:
        if reason not in seen:
            seen.append(reason)
    return seen[:MAX_REASONS]


def _normalise_hex(value):
    return value.strip().lower() if isinstance(value, str) else None


def _shas_compatible(left, right):
    """Full or abbreviated hex SHAs agree when one is a prefix of the other."""
    if left is None or right is None:
        return False
    if not HEX_RE.match(left) or not HEX_RE.match(right):
        return False
    return left.startswith(right) or right.startswith(left)


# ---------------------------------------------------------------------------
# Capture manifest
# ---------------------------------------------------------------------------


def _manifest_verdict(record):
    """Return (verdict, reasons) from what the manifest itself records."""
    reasons = []
    verdict = None
    declared = record.get("verdict")
    if isinstance(declared, str):
        token = declared.strip().lower()
        if token in ("clean", "pass", "passed", "ok", "complete"):
            verdict = CLEAN
        elif token in ("failed", "fail", "regressed", "refused", "incomplete"):
            verdict = FAILED
            reasons.append("manifest_verdict_" + token)
        else:
            verdict = FAILED
            reasons.append("manifest_verdict_unrecognised")
    complete = record.get("complete")
    exit_code = record.get("exit_code")
    if verdict is None:
        if isinstance(complete, bool):
            verdict = CLEAN if complete else FAILED
            if not complete:
                reasons.append("capture_incomplete")
        elif isinstance(exit_code, int) and not isinstance(exit_code, bool):
            verdict = CLEAN if exit_code == 0 else FAILED
            if exit_code != 0:
                reasons.append("capture_exit_code_nonzero")
        else:
            verdict = FAILED
            reasons.append("manifest_verdict_absent")
    if isinstance(exit_code, int) and not isinstance(exit_code, bool) and exit_code != 0:
        if verdict == CLEAN:
            verdict = FAILED
        reasons.append("capture_exit_code_nonzero")
    if complete is False and "capture_incomplete" not in reasons:
        reasons.append("capture_incomplete")
        verdict = FAILED
    return verdict, reasons


def _state_digests(record):
    """Return (states, reasons, mismatches) after checking on-disk bytes."""
    states = record.get("states")
    if not isinstance(states, list):
        return [], ["manifest_states_absent"], []
    if len(states) > MAX_STATES:
        return [], ["manifest_states_exceed_cap"], []
    kept = []
    reasons = []
    mismatches = []
    for index, state in enumerate(states):
        if not isinstance(state, dict):
            reasons.append("manifest_state_not_an_object")
            mismatches.append({"index": index, "reason": "state_not_an_object"})
            continue
        name = state.get("name")
        shot = state.get("screenshot")
        digest = state.get("screenshot_sha256")
        entry = {
            "name": name if isinstance(name, str) else None,
            "screenshot": shot if isinstance(shot, str) else None,
            "sha256": _normalise_hex(digest),
        }
        kept.append(entry)
        if not isinstance(name, str) or not name:
            reasons.append("manifest_state_name_absent")
        if not isinstance(digest, str) or not SHA256_RE.match(digest.strip().lower()):
            reasons.append("manifest_state_digest_absent")
            mismatches.append({
                "state": entry["name"],
                "reason": "digest_absent",
            })
            continue
        entry["sha256"] = digest.strip().lower()
    return kept, reasons, mismatches


def _verify_state_files(states, base, reasons, mismatches):
    """Re-hash each screenshot the manifest names; never trust the claim alone."""
    for state in states:
        shot = state.get("screenshot")
        expected = state.get("sha256")
        if not isinstance(shot, str) or not shot:
            continue
        name = Path(shot).name
        path = base / name
        if path.is_symlink():
            reasons.append("screenshot_is_symlink")
            mismatches.append({"state": state.get("name"), "reason": "symlink"})
            continue
        if not path.exists():
            reasons.append("screenshot_missing")
            mismatches.append({"state": state.get("name"), "reason": "file_missing"})
            continue
        actual, size, error = _digest_file(path, 64 * 1024 * 1024)
        if error is not None:
            reasons.append("screenshot_" + error)
            mismatches.append({
                "state": state.get("name"), "reason": error})
            continue
        state["bytes_on_disk"] = size
        if expected is not None and actual != expected:
            reasons.append("screenshot_digest_mismatch")
            mismatches.append({
                "state": state.get("name"),
                "reason": "digest_mismatch",
                "expected_sha256": expected,
                "actual_sha256": actual,
            })


def _verify_capture_script(record, reasons, verdict, root=None):
    """Compare the manifest's harness digest with the script at this head.

    ``capture_script_sha256`` names the script that produced the capture, so it
    is the one field that says whether the record still describes this harness.
    It was recorded and never compared, which let a manifest claiming
    ``deadbeef`` pass; the pin vocabulary applies: ``absent_from_manifest`` is a
    capture older than the field, ``mismatch`` is a value that cannot be a
    sha256, and ``stale`` is a real digest of a different script. All three
    fail, because a manifest this head cannot tie to a harness describes no
    run this head can vouch for.
    """
    base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    path = base.joinpath(*CAPTURE_SCRIPT)
    actual, _size, error = _digest_file(path, MAX_SCRIPT_BYTES)
    recorded = _normalise_hex(record.get("capture_script_sha256"))
    check = {
        "script": _describe(path),
        "recorded_sha256": recorded,
        "actual_sha256": actual,
    }
    if recorded is None:
        check["status"] = "absent_from_manifest"
        reasons.append("capture_script_digest_absent")
        verdict = FAILED
    elif error is not None:
        check["status"] = "script_" + error
        reasons.append("capture_script_" + error)
        verdict = FAILED
    elif not SHA256_RE.match(recorded):
        check["status"] = "mismatch"
        reasons.append("capture_script_digest_mismatch")
        verdict = FAILED
    elif recorded != actual:
        check["status"] = "stale"
        reasons.append("capture_script_digest_stale")
        verdict = FAILED
    else:
        check["status"] = "match"
    return check, verdict


def analyse_capture_manifest(manifest_dir, root=None):
    """Read ``<dir>/manifest.json`` and the screenshots it names."""
    if manifest_dir is None:
        return _missing("capture_manifest", "not_supplied")
    directory = Path(manifest_dir)
    manifest = directory / "manifest.json"
    if not manifest.exists():
        return _missing("capture_manifest", "manifest_json_not_found", _describe(manifest))
    raw, error = _read_bytes(manifest, MAX_MANIFEST_BYTES)
    if error is not None:
        artifact = {"kind": "capture_manifest", "path": _describe(manifest), "sha256": None}
        return _present(
            "capture_manifest", FAILED, [error],
            artifact=artifact, said={"error": error})
    digest = hashlib.sha256(raw).hexdigest()
    artifact = {
        "kind": "capture_manifest",
        "path": _describe(manifest),
        "sha256": digest,
        "size_bytes": len(raw),
    }
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _present(
            "capture_manifest", FAILED, ["manifest_unparseable"],
            artifact=artifact, said={"error": "manifest_unparseable"})
    if not isinstance(record, dict):
        return _present(
            "capture_manifest", FAILED, ["manifest_not_an_object"],
            artifact=artifact, said={"error": "manifest_not_an_object"})

    verdict, reasons = _manifest_verdict(record)
    states, state_reasons, mismatches = _state_digests(record)
    reasons.extend(state_reasons)
    _verify_state_files(states, directory, reasons, mismatches)
    script_check, verdict = _verify_capture_script(record, reasons, verdict, root)
    if any(reason in ("screenshot_missing", "screenshot_digest_mismatch")
           or reason.startswith("screenshot_artifact_") for reason in reasons):
        verdict = FAILED
    if state_reasons:
        verdict = FAILED
    if not states and verdict == CLEAN:
        verdict = FAILED
        reasons.append("manifest_states_empty")
    build = record.get("build") if isinstance(record.get("build"), dict) else {}
    said = {
        "schema": record.get("schema"),
        "complete": record.get("complete"),
        "exit_code": record.get("exit_code"),
        "verdict": record.get("verdict"),
        "state_count": record.get("state_count"),
        "harness_version": record.get("harness_version"),
        "capture_script_sha256": script_check["recorded_sha256"],
        "generated_utc": record.get("generated_utc"),
        "build": {
            "git_sha": _normalise_hex(build.get("git_sha")),
            "binary_sha256": _normalise_hex(build.get("binary_sha256")),
        },
    }
    extra = {
        "states": states,
        "state_mismatches": mismatches[:MAX_STATES],
        "capture_script": script_check,
        "producer": "tools/qa/capture_classic_acceptance.sh",
    }
    return _present(
        "capture_manifest", verdict, reasons,
        artifact=artifact, said=said, extra=extra)


# ---------------------------------------------------------------------------
# Startup log / startup report
# ---------------------------------------------------------------------------


def _parse_startup_log(raw):
    """Documented fallback for startup_report.py, which is absent at this head."""
    non_utf8 = False
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
        non_utf8 = True
    lines = text.splitlines()
    marker_lines = [
        index + 1 for index, line in enumerate(lines) if MARKER_RE.search(line)]
    counts = {"qml_warning": 0, "qml_error": 0, "asset_open_failure": 0}
    findings = []
    for index, line in enumerate(lines):
        if ASSET_OPEN_RE.search(line):
            counts["asset_open_failure"] += 1
            findings.append({"line": index + 1, "kind": "asset_open_failure"})
        elif any(signal in line for signal in QML_ERROR_SIGNALS):
            counts["qml_error"] += 1
            findings.append({"line": index + 1, "kind": "qml_error"})
        elif any(signal in line for signal in QML_WARNING_SIGNALS):
            counts["qml_warning"] += 1
            findings.append({"line": index + 1, "kind": "qml_warning"})
    reasons = []
    if not lines:
        verdict = FAILED
        reasons.append("log_empty")
    elif not marker_lines:
        verdict = FAILED
        reasons.append("window_ready_marker_missing")
    elif len(marker_lines) > 1:
        verdict = FAILED
        reasons.append("window_ready_marker_duplicated")
    elif counts["asset_open_failure"]:
        verdict = FAILED
        reasons.append("asset_open_failure")
    elif counts["qml_error"]:
        verdict = FAILED
        reasons.append("qml_error")
    elif counts["qml_warning"]:
        verdict = FAILED
        reasons.append("startup_warnings")
    else:
        verdict = CLEAN
    build_commit = None
    match = BUILD_COMMIT_RE.search(text)
    if match:
        build_commit = match.group(1).lower()
    binary_sha = None
    match = BINARY_SHA_RE.search(text)
    if match:
        binary_sha = match.group(1).lower()
    said = {
        "format": "captured_log",
        "verdict": "warnings" if "startup_warnings" in reasons else verdict,
        "marker": {"present": bool(marker_lines), "count": len(marker_lines),
                   "lines": marker_lines[:8]},
        "counts": counts,
        "findings": findings[:MAX_REASONS],
        "findings_truncated": len(findings) > MAX_REASONS,
        "non_utf8": non_utf8,
        "build_commit": build_commit,
        "binary_sha256": binary_sha,
    }
    return verdict, reasons, said


def _parse_startup_report(raw):
    """Read the JSON record startup_report.py documents, without importing it."""
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(record, dict):
        return None
    if record.get("schema") != "canopy.startup-report":
        return None
    declared = record.get("verdict")
    completeness = record.get("completeness")
    reasons = [str(item) for item in record.get("reasons") or [] if isinstance(item, str)]
    if declared == CLEAN:
        verdict = CLEAN
    elif declared in ("warnings", FAILED):
        verdict = FAILED
        if declared == "warnings" and "startup_warnings" not in reasons:
            reasons.append("startup_warnings")
    else:
        verdict = FAILED
        reasons.append("startup_report_verdict_unknown")
    if completeness in ("incomplete", "refused"):
        verdict = FAILED
        if "startup_report_" + completeness not in reasons:
            reasons.append("startup_report_" + completeness)
    build = record.get("build_commit")
    binary = record.get("binary") if isinstance(record.get("binary"), dict) else {}
    said = {
        "format": "canopy.startup-report",
        "schema": record.get("schema"),
        "verdict": declared,
        "completeness": completeness,
        "reasons": reasons[:MAX_REASONS],
        "window_ready": record.get("window_ready"),
        "counts": record.get("counts"),
        "build_commit": _normalise_hex(build) if isinstance(build, str) else None,
        "binary_sha256": _normalise_hex(binary.get("sha256")),
    }
    return verdict, reasons, said


def analyse_startup_log(startup_log):
    if startup_log is None:
        return _missing("startup_log", "not_supplied")
    path = Path(startup_log)
    if not path.exists():
        return _missing("startup_log", "file_not_found", _describe(path))
    raw, error = _read_bytes(path, MAX_LOG_BYTES)
    if error is not None:
        return _present(
            "startup_log", FAILED, [error],
            artifact={"kind": "startup_log", "path": _describe(path), "sha256": None},
            said={"error": error}, fallback=dict(STARTUP_FALLBACK))
    digest = hashlib.sha256(raw).hexdigest()
    artifact = {
        "kind": "startup_log",
        "path": _describe(path),
        "sha256": digest,
        "size_bytes": len(raw),
    }
    parsed = _parse_startup_report(raw)
    if parsed is not None:
        verdict, reasons, said = parsed
        fallback = dict(STARTUP_FALLBACK)
        fallback["method"] = "read_recorded_startup_report_json"
        return _present(
            "startup_log", verdict, reasons,
            artifact=artifact, said=said, fallback=fallback)
    verdict, reasons, said = _parse_startup_log(raw)
    return _present(
        "startup_log", verdict, reasons,
        artifact=artifact, said=said, fallback=dict(STARTUP_FALLBACK))


# ---------------------------------------------------------------------------
# Visual pair
# ---------------------------------------------------------------------------


def _normalise_visual_verdict(record):
    verdict = record.get("verdict")
    reasons = []
    if verdict == "PASS":
        return CLEAN, reasons
    if verdict == "REGRESSED":
        failed = [str(item) for item in record.get("failed_thresholds") or []
                  if isinstance(item, str)]
        reasons.append("visual_regressed")
        reasons.extend(failed)
        return FAILED, reasons
    if verdict == "REFUSED":
        reasons.append("visual_gate_refused")
        if isinstance(record.get("reason"), str):
            reasons.append("visual_refused_" + record["reason"])
        return FAILED, reasons
    reasons.append("visual_verdict_unrecognised")
    return FAILED, reasons


def _run_visual_gate(gate, before, after):
    try:
        result = subprocess.run(
            [sys.executable, os.fspath(gate), "--json", os.fspath(before),
             os.fspath(after)],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "VisualGateUnavailable:" + type(exc).__name__
    if result.returncode not in (0, 1):
        return None, "VisualGateExit:" + str(result.returncode)
    try:
        return json.loads(result.stdout), None
    except json.JSONDecodeError:
        return None, "VisualGateOutputUnparseable"


def analyse_visual_pair(before, after, *, visual_verdict=None, root=None):
    if before is None and after is None and visual_verdict is None:
        return _missing("visual_pair", "not_supplied")
    if (before is None) != (after is None):
        raise BundleError("--before and --after must be supplied together")
    if before is None:
        return _missing("visual_pair", "pngs_not_supplied")
    before_path, after_path = Path(before), Path(after)
    absent = [
        _missing(name, "file_not_found", _describe(path))
        for name, path in (("before_png", before_path), ("after_png", after_path))
        if not path.exists()
    ]
    if absent:
        # One entry per absent artefact; the pair itself cannot be judged.
        entry = _missing("visual_pair", "png_missing")
        entry["absent"] = absent
        return entry
    before_digest, before_size, before_error = _digest_file(
        before_path, 64 * 1024 * 1024)
    after_digest, after_size, after_error = _digest_file(
        after_path, 64 * 1024 * 1024)
    artifact = {
        "kind": "visual_pair",
        "before": {"path": _describe(before_path), "sha256": before_digest,
                   "size_bytes": before_size},
        "after": {"path": _describe(after_path), "sha256": after_digest,
                  "size_bytes": after_size},
    }
    if before_error or after_error:
        reasons = [item for item in (before_error, after_error) if item]
        return _present(
            "visual_pair", FAILED, reasons, artifact=artifact,
            said={"error": reasons[0]}, fallback=dict(VISUAL_FALLBACK))

    record = None
    method = None
    fallback = dict(VISUAL_FALLBACK)
    if visual_verdict is not None:
        verdict_path = Path(visual_verdict)
        if not verdict_path.exists():
            return _present(
                "visual_pair", FAILED, ["visual_verdict_file_not_found"],
                artifact=artifact, said={"error": "file_not_found"},
                fallback=fallback)
        raw, error = _read_bytes(verdict_path, MAX_VERDICT_BYTES)
        if error is not None:
            return _present(
                "visual_pair", FAILED, ["visual_verdict_" + error],
                artifact=artifact, said={"error": error}, fallback=fallback)
        try:
            record = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _present(
                "visual_pair", FAILED, ["visual_verdict_unparseable"],
                artifact=artifact, said={"error": "unparseable"}, fallback=fallback)
        method = "read_recorded_verdict"
        fallback["method"] = method
    else:
        gate = (Path(root) if root is not None else Path(__file__).resolve().parents[2]
                ) / "tools" / "qa" / "visual_gate.py"
        if gate.is_file():
            record, error = _run_visual_gate(gate, before_path, after_path)
            if error is not None:
                return _present(
                    "visual_pair", FAILED, [error], artifact=artifact,
                    said={"error": error}, fallback=None)
            method = "ran_visual_gate"
            fallback = None
        elif before_digest == after_digest:
            return _present(
                "visual_pair", CLEAN, ["byte_identical"],
                artifact=artifact,
                said={"format": "digest_comparison", "verdict": "identical"},
                fallback=fallback)
        else:
            entry = _unverified(
                "visual_pair", ["visual_gate_absent_and_bytes_differ"],
                artifact=artifact,
                said={"format": "digest_comparison",
                      "verdict": "bytes_differ_unjudged"},
                fallback=fallback)
            entry["absent"] = []
            return entry

    if not isinstance(record, dict):
        return _present(
            "visual_pair", FAILED, ["visual_verdict_not_an_object"],
            artifact=artifact, said={"error": "not_an_object"}, fallback=fallback)
    reasons = []
    for side, digest in (("before", before_digest), ("after", after_digest)):
        claimed = record.get(side)
        claimed_sha = claimed.get("sha256") if isinstance(claimed, dict) else None
        claimed_sha = _normalise_hex(claimed_sha)
        if claimed_sha is not None and claimed_sha != digest:
            reasons.append("visual_verdict_" + side + "_digest_mismatch")
    verdict, verdict_reasons = _normalise_visual_verdict(record)
    reasons.extend(verdict_reasons)
    if any(reason.endswith("digest_mismatch") for reason in reasons):
        verdict = FAILED
    said = {
        "format": record.get("schema"),
        "verdict": record.get("verdict"),
        "merged_thresholds_verdict": record.get("merged_thresholds_verdict"),
        "failed_thresholds": record.get("failed_thresholds"),
        "reason": record.get("reason"),
        "metrics": record.get("metrics"),
    }
    return _present(
        "visual_pair", verdict, reasons, artifact=artifact,
        said=said, fallback=fallback)


# ---------------------------------------------------------------------------
# Build SHA
# ---------------------------------------------------------------------------


def analyse_build_sha(build_sha, manifest_part, startup_part):
    if build_sha is None:
        return _missing("build_sha", "not_supplied")
    claimed = _normalise_hex(build_sha)
    artifact = {"kind": "build_sha_value", "sha256": None, "value": claimed}
    if claimed is None or not HEX_RE.match(claimed):
        return _present(
            "build_sha", FAILED, ["build_sha_not_hex"],
            artifact=artifact, said={"supplied": build_sha})
    claims = []
    if manifest_part.get("status") == "present":
        build = (manifest_part.get("said") or {}).get("build") or {}
        if build.get("git_sha"):
            claims.append({"source": "capture_manifest", "field": "build.git_sha",
                           "sha": build["git_sha"]})
    if startup_part.get("status") == "present":
        commit = (startup_part.get("said") or {}).get("build_commit")
        if commit:
            claims.append({"source": "startup_log", "field": "build_commit",
                           "sha": commit})
    disagreements = [claim for claim in claims
                     if not _shas_compatible(claimed, claim["sha"])]
    binary_claims = []
    if manifest_part.get("status") == "present":
        binary = ((manifest_part.get("said") or {}).get("build") or {}
                  ).get("binary_sha256")
        if binary:
            binary_claims.append({"source": "capture_manifest",
                                  "field": "build.binary_sha256", "sha256": binary})
    if startup_part.get("status") == "present":
        binary = (startup_part.get("said") or {}).get("binary_sha256")
        if binary:
            binary_claims.append({"source": "startup_log",
                                  "field": "binary_sha256", "sha256": binary})
    distinct_binary = {item["sha256"] for item in binary_claims}
    said = {
        "supplied": claimed,
        "claims": claims,
        "disagreements": disagreements,
        "binary_claims": binary_claims,
    }
    reasons = []
    if disagreements:
        reasons.append("build_sha_disagrees")
    if len(distinct_binary) > 1:
        reasons.append("binary_sha256_disagrees")
    if reasons:
        return _present(
            "build_sha", FAILED, reasons, artifact=artifact, said=said)
    if not claims:
        entry = _unverified(
            "build_sha", ["build_sha_not_recorded_in_any_artifact"],
            artifact=artifact, said=said)
        return entry
    return _present("build_sha", CLEAN, [], artifact=artifact, said=said)


# ---------------------------------------------------------------------------
# Assembly, precedence, summary
# ---------------------------------------------------------------------------


def _overall(parts):
    missing = [name for name in PART_NAMES if parts[name]["status"] == MISSING]
    for name in PART_NAMES:
        for item in parts[name].get("absent") or []:
            if isinstance(item, dict) and item.get("name") not in missing:
                missing.append(item["name"])
    failed = [name for name in PART_NAMES
              if parts[name].get("verdict") == FAILED]
    unverified = [name for name in PART_NAMES
                  if parts[name].get("verdict") == UNVERIFIED]
    present = [name for name in PART_NAMES if parts[name]["status"] == "present"]
    clean = [name for name in PART_NAMES if parts[name].get("verdict") == CLEAN]
    if failed:
        verdict = FAILED_OVERALL
    elif missing or unverified:
        verdict = INCOMPLETE_OVERALL
    else:
        verdict = CLEAN_OVERALL
    return {
        "verdict": verdict,
        "missing": missing,
        "failed": failed,
        "unverified": unverified,
        "coverage": {
            "parts_expected": PART_COUNT,
            "parts_present": len(present),
            "parts_clean": len(clean),
            "parts_missing": len(missing),
        },
    }


def _part_line(name, part):
    if part["status"] == MISSING:
        return f"{name}: MISSING ({part['reason']})"
    verdict = part["verdict"]
    reasons = part.get("reasons") or []
    detail = ", ".join(reasons[:4]) if reasons else "no findings"
    if verdict == UNVERIFIED:
        return f"{name}: UNVERIFIED ({detail})"
    if part.get("fallback") and part["fallback"].get("method"):
        detail += "; fallback: " + part["fallback"]["method"]
    digest = (part.get("artifact") or {}).get("sha256")
    tail = f"; sha256 {digest[:12]}" if digest else ""
    return f"{name}: {verdict.upper()} ({detail}{tail})"


def summary_text(record):
    parts = record["parts"]
    lines = [f"ACCEPTANCE BUNDLE: {record['verdict'].upper()}"]
    for name in PART_NAMES:
        lines.append("  " + _part_line(name, parts[name]))
    coverage = record["coverage"]
    lines.append(
        f"  coverage: {coverage['parts_present']} of {coverage['parts_expected']}"
        f" parts present, {coverage['parts_clean']} clean")
    if record["missing"]:
        lines.append("  missing: " + ", ".join(record["missing"]))
    if record["unverified"]:
        lines.append("  unverified: " + ", ".join(record["unverified"]))
        lines.append("  NOT a pass: unverified parts were present but could not be checked")
    lines.append("  cannot prove: " + "; ".join(CANNOT_PROVE_SHORT))
    return "\n".join(lines)


def assemble(*, manifest_dir=None, startup_log=None, before=None, after=None,
             build_sha=None, visual_verdict=None, root=None):
    """Return the bundle record for whatever inputs are present."""
    manifest_dir = _path_string(manifest_dir)
    startup_log = _path_string(startup_log)
    before = _path_string(before)
    after = _path_string(after)
    visual_verdict = _path_string(visual_verdict)
    build_sha = _path_string(build_sha)

    manifest_part = analyse_capture_manifest(manifest_dir, root=root)
    startup_part = analyse_startup_log(startup_log)
    visual_part = analyse_visual_pair(
        before, after, visual_verdict=visual_verdict, root=root)
    build_part = analyse_build_sha(build_sha, manifest_part, startup_part)
    parts = {
        "capture_manifest": manifest_part,
        "startup_log": startup_part,
        "visual_pair": visual_part,
        "build_sha": build_part,
    }
    overall = _overall(parts)
    inputs = {
        "manifest_dir": manifest_dir,
        "startup_log": startup_log,
        "before": before,
        "after": after,
        "visual_verdict": visual_verdict,
        "build_sha": build_sha,
    }
    record = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL,
        "verdict": overall["verdict"],
        "missing": overall["missing"],
        "failed": overall["failed"],
        "unverified": overall["unverified"],
        "coverage": overall["coverage"],
        "parts": parts,
        "inputs": inputs,
        "cannot_prove": list(CANNOT_PROVE),
    }
    record["summary"] = summary_text(record)
    return record


def serialize(record):
    return (json.dumps(record, indent=2, sort_keys=True, ensure_ascii=True,
                       allow_nan=False) + "\n").encode("ascii")


def _parser():
    parser = argparse.ArgumentParser(
        description="Assemble acceptance artefacts into one honest record")
    parser.add_argument("--manifest-dir",
                        help="directory holding manifest.json and its screenshots")
    parser.add_argument("--startup-log",
                        help="captured startup log, or its canopy.startup-report JSON")
    parser.add_argument("--before", help="before/approved PNG of the visual pair")
    parser.add_argument("--after", help="after/fresh PNG of the visual pair")
    parser.add_argument("--visual-verdict",
                        help="recorded canopy.visual-gate.verdict/1 JSON for the pair")
    parser.add_argument("--build-sha", help="build commit the run claims")
    parser.add_argument("--json", help="write the record here as well as stdout")
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        record = assemble(
            manifest_dir=args.manifest_dir,
            startup_log=args.startup_log,
            before=args.before,
            after=args.after,
            build_sha=args.build_sha,
            visual_verdict=args.visual_verdict,
        )
    except (BundleError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    data = serialize(record)
    if args.json:
        try:
            Path(args.json).write_bytes(data)
        except OSError as exc:
            print(f"ERROR: cannot write record: {exc}", file=sys.stderr)
            return 2
    sys.stdout.write(data.decode("ascii"))
    sys.stderr.write(record["summary"] + "\n")
    if record["verdict"] == CLEAN_OVERALL:
        return 0
    if record["verdict"] == FAILED_OVERALL:
        return 1
    return 3


if __name__ == "__main__":
    sys.exit(main())
