#!/usr/bin/env python3
"""Bounded startup-log parser and gate for the compiled Canopy Classic app.

The compiled Classic app prints ``CANOPY_CLASSIC_WINDOW_READY`` once its window
is up, and Qt prints QML warnings, QML errors and ``Cannot open`` asset failures
on the same stream. This tool turns such a captured log into a small, stable,
machine-checkable JSON record so "it starts fast" and "it starts clean" are
facts with a schema rather than an impression.

What this tool does
-------------------
* Reads at most ``MAX_LOG_BYTES`` bytes of one regular file (never a FIFO, never
  a directory) and hashes exactly the bytes it read.
* Finds the window-ready marker, every QML warning, every QML error and every
  ``Cannot open:`` failure, plus an optional binary path, binary sha256, build
  commit and process exit code when the log names them.
* Emits ``canopy.startup-report`` schema 1: counts per warning class, a verdict
  of ``clean`` / ``warnings`` / ``failed``, and the reasons behind it.

What it deliberately refuses to do
----------------------------------
* No marker is NOT clean. It is ``completeness: incomplete`` with the reason
  ``window_ready_marker_missing``; two markers are a refusal
  (``window_ready_marker_duplicated``), not a tie-break.
* An oversized log is refused, not silently clipped: only the prefix is hashed
  and parsed and ``counts_scope`` says ``prefix``.
* A final line without a trailing newline is reported
  (``final_line_truncated``) and still parsed, never dropped.
* Timestamps are read only to produce ``offset_ms`` values relative to the
  first marker. Absolute wall-clock is never emitted: no timezone is known, and
  a delta survives clock format and DST assumptions that an absolute instant
  would invent. Offsets are only computed between two lines that used the same
  timestamp shape (absolute vs time-of-day), otherwise ``offset_ms`` is null.

Precedence per line: ``Cannot open:`` > QML error > QML warning, so one line is
counted exactly once. The marker is a standalone token, so
``CANOPY_CLASSIC_WINDOW_READY_FAIL`` and ``CANOPY_CLASSIC_WINDOW_READY2`` are
not markers; a timestamp prefix in front of the token is allowed.

What the record cannot tell you
-------------------------------
The parser is a reader of one text file. It does not prove the binary existed,
that its recorded sha256 matches the file on disk, that the run happened on a
guest, that wall-clock startup was fast, or that the log is complete when the
capture tool itself stopped early. See the record's ``notes`` field.
"""
from __future__ import annotations

import argparse
import calendar
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

SCHEMA = "canopy.startup-report"
SCHEMA_VERSION = 1
TOOL = "tools/qa/startup_report.py"

MAX_LOG_BYTES = 262_144
MAX_FINDINGS = 256
MAX_TEXT = 240
MAX_PATH_CHARS = 512
MAX_MARKER_LINES_IN_DETAIL = 8
EXIT_MIN = 0
EXIT_MAX = 255

MARKER = "CANOPY_CLASSIC_WINDOW_READY"
# A standalone token only: CANOPY_CLASSIC_WINDOW_READY_FAIL must not count.
MARKER_RE = re.compile(r"(?<![A-Za-z0-9_])" + MARKER + r"(?![A-Za-z0-9_])")

# Timestamp shapes Qt and capture scripts actually print. Both require trailing
# whitespace so a bare "12:00:00" value is not mistaken for a prefix.
TS_ISO_RE = re.compile(
    r"^\s*\[?(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})"
    r"(?:[.,](\d{1,9}))?\]?\s+"
)
TS_CLOCK_RE = re.compile(
    r"^\s*\[?(\d{1,2}):(\d{2}):(\d{2})(?:[.,](\d{1,9}))?\]?\s+"
)

ASSET_OPEN_RE = re.compile(r"Cannot open:\s*(\S.*)")
QML_LOCATION_RE = re.compile(r"(?:qrc:|file:)?/[^\s]*\.qml:\d+")
QML_CONTEXT_RE = re.compile(r"^\s*(?:qt\.qml\.context|qt\.qml|qml):")
QML_ENGINE_FAILURE = "QQmlApplicationEngine failed to load component"
QML_ERROR_SIGNALS = (
    "TypeError:",
    "ReferenceError:",
    "RangeError:",
    "SyntaxError:",
    "is not a type",
    "Unable to assign",
    "Cannot assign",
    "Failed to load component",
    "error:",
    "Error:",
)

WARNING_CLASSES = (
    (
        "parameter_injection_deprecated",
        re.compile(
            r'Parameter "[^"]*" is not declared'
            r"|Injection of parameters into signal handlers is deprecated"
        ),
    ),
    (
        "style_customization_unsupported",
        re.compile(r"The current style does not support customization"),
    ),
    ("binding_loop", re.compile(r"Binding loop detected")),
)
WARNING_CLASS_OTHER = "other"
WARNING_ORDER = tuple(name for name, _ in WARNING_CLASSES) + (WARNING_CLASS_OTHER,)

BINARY_PATH_RE = re.compile(
    r"^\s*(?:CANOPY_BINARY|binary_path|binary|executable)\s*[:=]\s*(.+?)\s*$",
    re.IGNORECASE,
)
BINARY_SHA_RE = re.compile(
    r"(?:CANOPY_BINARY_SHA256|binary[ _]sha256)\s*[:=]\s*([0-9a-fA-F]{64})\b"
)
GENERIC_SHA_RE = re.compile(r"^\s*sha256\s*[:=]\s*([0-9a-fA-F]{64})\s*$", re.IGNORECASE)
BUILD_COMMIT_RE = re.compile(
    r"(?:CANOPY_BUILD_COMMIT|build[ _]commit|git[ _]commit|commit)"
    r"\s*[:=]\s*([0-9a-fA-F]{40})\b",
    re.IGNORECASE,
)
EXIT_CODE_RE = re.compile(
    r"(?:exit[ _]code|exit[ _]status|returncode|return[ _]code)"
    r"\s*[:=]\s*(\d{1,3})\b",
    re.IGNORECASE,
)
EXIT_PHRASE_RE = re.compile(
    r"process exited with (?:code|status)\s+(\d{1,3})\b", re.IGNORECASE
)
EXIT_BRACKET_RE = re.compile(r"\[exit\s+(\d{1,3})\]", re.IGNORECASE)

NOTES = (
    "Reads one text log only; no process is launched and no guest is contacted.",
    "Recorded binary sha256 and build commit are strings copied from the log and"
    " are NOT verified against any file or repository.",
    "Timestamps are never emitted absolutely; only offsets in milliseconds from"
    " the first window-ready marker, and only between lines of the same shape.",
    "A complete-looking log still cannot prove the capture tool ran to exit;"
    " use window_ready plus exit presence to judge completeness.",
)


class ReportError(ValueError):
    """The source log cannot be turned into a record at all."""


def _cap_text(text: str, limit: int = MAX_TEXT) -> str:
    if len(text) <= limit:
        return text
    return text[: max(limit - 3, 0)] + "..."


def _read_bounded(path: "os.PathLike[str] | str") -> tuple[bytes, int, bool]:
    """Return (bytes_read, size_bytes, truncated) with a hard read cap."""
    try:
        with open(path, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ReportError("source log is not a regular file")
            raw = handle.read(MAX_LOG_BYTES + 1)
    except ReportError:
        raise
    except FileNotFoundError as exc:
        raise ReportError(f"source log not found: {path}") from exc
    except IsADirectoryError as exc:
        raise ReportError("source log is a directory") from exc
    except OSError as exc:
        raise ReportError(f"source log unreadable: {exc.strerror or exc}") from exc
    truncated = len(raw) > MAX_LOG_BYTES
    return raw[:MAX_LOG_BYTES], info.st_size, truncated


def _decode(raw: bytes) -> tuple[str, bool]:
    """Decode strictly, falling back once to a lossy decode we report."""
    try:
        text = raw.decode("utf-8")
        lossy = False
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
        lossy = True
    if text.startswith("\ufeff"):
        text = text[1:]
    return text, lossy


def _fraction_ms(fraction: "str | None") -> int:
    if not fraction:
        return 0
    return int((fraction + "000")[:3])


def parse_timestamp(line: str) -> "tuple[str | None, int | None, str]":
    """Return (shape, ms, rest) for a timestamp prefix, else (None, None, line).

    ``shape`` is ``"absolute"`` (date known) or ``"clock"`` (time of day only).
    The millisecond value is internal only: callers must emit deltas from the
    first marker, never this number.
    """
    match = TS_ISO_RE.match(line)
    if match:
        year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
        if hour > 23 or minute > 59 or second > 59:
            return None, None, line
        try:
            stamp = datetime.datetime(year, month, day, hour, minute, second)
        except ValueError:
            return None, None, line
        epoch_ms = calendar.timegm(stamp.timetuple()) * 1000
        return "absolute", epoch_ms + _fraction_ms(match.group(7)), line[match.end():]
    match = TS_CLOCK_RE.match(line)
    if match:
        hour, minute, second = (int(match.group(i)) for i in range(1, 4))
        if hour > 23 or minute > 59 or second > 59:
            return None, None, line
        day_ms = ((hour * 60 + minute) * 60 + second) * 1000
        return "clock", day_ms + _fraction_ms(match.group(4)), line[match.end():]
    return None, None, line


def classify_warning(text: str) -> str:
    for name, pattern in WARNING_CLASSES:
        if pattern.search(text):
            return name
    return WARNING_CLASS_OTHER


def classify_line(text: str) -> "str | None":
    """Classify one timestamp-stripped line, or None when it is not a finding."""
    if ASSET_OPEN_RE.search(text):
        return "asset_open_failure"
    has_location = bool(QML_LOCATION_RE.search(text))
    if QML_ENGINE_FAILURE in text:
        return "qml_error"
    if has_location and any(signal in text for signal in QML_ERROR_SIGNALS):
        return "qml_error"
    if QML_CONTEXT_RE.match(text) or has_location:
        return "qml_warning"
    return None


def _valid_exit_code(raw: str) -> "int | None":
    value = int(raw)
    return value if EXIT_MIN <= value <= EXIT_MAX else None


def _clean_binary_path(raw: str) -> "str | None":
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    if not value or len(value) > MAX_PATH_CHARS:
        return None
    if any(ord(char) < 32 for char in value):
        return None
    return value


def build_record(path: "os.PathLike[str] | str") -> dict:
    """Parse one captured startup log into a bounded, deterministic record."""
    raw, size_bytes, truncated_read = _read_bounded(path)
    digest = hashlib.sha256(raw).hexdigest()
    text, lossy_utf8 = _decode(raw)

    if text == "":
        lines: "list[str]" = []
    else:
        lines = text.split("\n")
        if text.endswith("\n"):
            lines.pop()
    final_line_truncated = bool(text) and not text.endswith("\n")

    marker_lines: "list[tuple[int, str | None, int | None]]" = []
    findings: "list[dict]" = []
    exit_hits: "list[tuple[int, str, int, int | None]]" = []
    binary_path = None
    binary_path_line = None
    binary_sha = None
    generic_sha = None
    build_commit = None

    for number, raw_line in enumerate(lines, start=1):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        shape, stamp_ms, rest = parse_timestamp(line)

        if MARKER_RE.search(rest):
            marker_lines.append((number, shape, stamp_ms))

        kind = classify_line(rest)
        if kind is not None:
            findings.append(
                {
                    "kind": kind,
                    "class": classify_warning(rest) if kind == "qml_warning" else None,
                    "line": number,
                    "text": _cap_text(rest),
                    "_shape": shape,
                    "_ms": stamp_ms,
                }
            )

        code = None
        for pattern in (EXIT_CODE_RE, EXIT_PHRASE_RE, EXIT_BRACKET_RE):
            match = pattern.search(rest)
            if match:
                candidate = _valid_exit_code(match.group(1))
                if candidate is not None:
                    code = candidate
        if code is not None:
            exit_hits.append((number, shape, code, stamp_ms))

        if binary_path is None:
            match = BINARY_PATH_RE.match(rest)
            if match:
                cleaned = _clean_binary_path(match.group(1))
                if cleaned is not None:
                    binary_path = cleaned
                    binary_path_line = number
        if binary_sha is None:
            match = BINARY_SHA_RE.search(rest)
            if match:
                binary_sha = match.group(1).lower()
            elif generic_sha is None:
                match = GENERIC_SHA_RE.match(rest)
                if match:
                    generic_sha = match.group(1).lower()
        if build_commit is None:
            match = BUILD_COMMIT_RE.search(rest)
            if match:
                build_commit = match.group(1).lower()

    marker_count = len(marker_lines)
    marker_line = marker_lines[0] if marker_lines else None
    if binary_sha is None and binary_path is not None:
        # A bare "sha256:" line only means the binary's hash when the log also
        # names a binary; otherwise it could be any artefact.
        binary_sha = generic_sha
    marker_shape = marker_line[1] if marker_line else None
    marker_ms = marker_line[2] if marker_line else None
    exit_hit = exit_hits[-1] if exit_hits else None

    for finding in findings:
        offset = None
        if (
            marker_ms is not None
            and finding["_ms"] is not None
            and finding["_shape"] is not None
            and finding["_shape"] == marker_shape
        ):
            offset = int(finding["_ms"]) - int(marker_ms)
        finding["offset_ms"] = offset
        del finding["_shape"]
        del finding["_ms"]

    marker_to_exit_ms = None
    exit_before_marker = False
    if exit_hit is not None and marker_ms is not None:
        _, exit_shape, _, exit_ms = exit_hit
        if exit_ms is not None and exit_shape == marker_shape:
            marker_to_exit_ms = int(exit_ms) - int(marker_ms)
            if marker_to_exit_ms < 0:
                marker_to_exit_ms = None
                exit_before_marker = True

    counts = {
        "qml_warning": 0,
        "qml_error": 0,
        "asset_open_failure": 0,
        "warning_classes": {name: 0 for name in WARNING_ORDER},
    }
    for finding in findings:
        counts[finding["kind"]] += 1
        if finding["kind"] == "qml_warning":
            counts["warning_classes"][finding["class"]] += 1
    counts["warning_classes"] = {
        name: value for name, value in counts["warning_classes"].items() if value
    }

    failures: "list[dict]" = []
    reasons: "list[str]" = []

    def fail(code: str, detail: str, line: "int | None" = None) -> None:
        failures.append({"code": code, "line": line, "detail": _cap_text(detail)})
        if code not in reasons:
            reasons.append(code)

    def note(code: str) -> None:
        if code not in reasons:
            reasons.append(code)

    if truncated_read:
        fail(
            "log_exceeds_byte_cap",
            f"log is {size_bytes} bytes, cap is {MAX_LOG_BYTES}; only the prefix"
            " was read and hashed",
        )
    if text == "":
        fail("log_empty", "source log contains no bytes")
    else:
        if marker_count == 0:
            fail(
                "window_ready_marker_missing",
                f"no {MARKER} marker in {len(lines)} line(s); startup is unproven,"
                " not clean",
            )
        elif marker_count > 1:
            shown = ", ".join(str(item[0]) for item in marker_lines[:MAX_MARKER_LINES_IN_DETAIL])
            fail(
                "window_ready_marker_duplicated",
                f"{marker_count} {MARKER} markers on lines {shown}; refusing to pick one",
            )
        if lossy_utf8:
            note("non_utf8_byte_present")
        if final_line_truncated:
            note("final_line_truncated")
        if exit_before_marker:
            note("exit_timestamp_before_marker")

    for finding in findings:
        if finding["kind"] == "asset_open_failure":
            fail(
                "asset_open_failure",
                ASSET_OPEN_RE.search(finding["text"]).group(0),
                finding["line"],
            )
        elif finding["kind"] == "qml_error":
            fail("qml_error", finding["text"], finding["line"])

    if counts["qml_warning"]:
        note("qml_warning")

    fatal = bool(failures)
    verdict = "failed" if fatal else ("warnings" if reasons else "clean")
    if "log_exceeds_byte_cap" in reasons or "window_ready_marker_duplicated" in reasons:
        completeness = "refused"
    elif (
        "log_empty" in reasons
        or "window_ready_marker_missing" in reasons
        or "non_utf8_byte_present" in reasons
        or "final_line_truncated" in reasons
    ):
        completeness = "incomplete"
    else:
        completeness = "complete"

    kept = findings[:MAX_FINDINGS]
    record = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL,
        "source": {
            "path": os.fspath(path),
            "sha256": digest,
            "sha256_whole_file": not truncated_read,
            "byte_cap": MAX_LOG_BYTES,
            "size_bytes": size_bytes,
            "bytes_read": len(raw),
            "non_utf8": lossy_utf8,
        },
        "verdict": verdict,
        "completeness": completeness,
        "reasons": reasons,
        "window_ready": {
            "present": marker_count > 0,
            "count": marker_count,
            "line": marker_line[0] if marker_line else None,
            "timestamp_present": marker_shape is not None,
            "timestamp_format": marker_shape,
        },
        "exit": {
            "present": exit_hit is not None,
            "code": exit_hit[2] if exit_hit else None,
            "line": exit_hit[0] if exit_hit else None,
            "timestamp_present": bool(exit_hit and exit_hit[1] is not None),
        },
        "marker_to_exit_ms": marker_to_exit_ms,
        "binary": {
            "path": binary_path,
            "sha256": binary_sha,
            "line": binary_path_line,
        },
        "build_commit": build_commit,
        "counts": {
            "counts_scope": "prefix" if truncated_read else "whole_file",
            "qml_warning": counts["qml_warning"],
            "qml_error": counts["qml_error"],
            "asset_open_failure": counts["asset_open_failure"],
            "warning_classes": counts["warning_classes"],
        },
        "truncated_final_line": None if truncated_read else final_line_truncated,
        "findings": kept,
        "findings_truncated": len(findings) > len(kept),
        "failures": failures,
        "notes": list(NOTES),
    }
    return record


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(
        description="Parse a captured Canopy Classic startup log into a bounded"
        " canopy.startup-report JSON record."
    )
    parser.add_argument("log", help="captured startup log to read (one regular file)")
    parser.add_argument(
        "--json", dest="json_path", metavar="PATH", help="also write the record here"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 on any 'Cannot open', any QML error or a missing marker;"
        " print one line per failure",
    )
    args = parser.parse_args(argv)

    try:
        record = build_record(args.log)
    except ReportError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    payload = json.dumps(record, indent=2, sort_keys=True) + "\n"
    data = payload.encode("utf-8")
    if args.json_path:
        try:
            # bytes, not text: keep LF on every host so the record's own hash is
            # reproducible instead of picking up Windows CRLF translation.
            Path(args.json_path).write_bytes(data)
        except OSError as exc:
            print(f"ERROR: cannot write record: {exc}", file=sys.stderr)
            return 2

    if args.check:
        failures = record["failures"]
        for failure in failures:
            where = f" line {failure['line']}:" if failure["line"] else ""
            print(f"FAIL: {failure['code']}:{where} {failure['detail']}")
        if failures:
            return 1
        print(f"PASS: {record['verdict']}: {record['source']['path']}")
        return 0

    if not args.json_path:
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is not None:
            buffer.write(data)
            buffer.flush()
        else:
            sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
