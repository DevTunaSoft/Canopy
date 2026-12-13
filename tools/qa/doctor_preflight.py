#!/usr/bin/env python3
"""Merge-train preflight: the host doctor plus the four gates that matter.

``tools/doctor.py`` answers "can I work in this checkout?" and exits 0 with
WARNs. It runs when a human remembers, which is after the merge train has
already examined twelve pull requests against a trunk nobody checked. This
preflight is the same question asked at the one moment it is cheap: before the
train takes a trunk.

Five gates run, one line each:

* ``doctor`` - the environment table from ``tools/doctor.py`` (delegated, so
  there is one implementation of each host check).
* ``conflict-markers`` - no tracked file may be a Git conflict document
  (``<<<<<<<`` / ``=======`` / ``>>>>>>>`` left in the text, #1059).
* ``pin-freshness`` - every protected asset digest must still match the bytes
  in this tree, and the pin tip must still be in this history.
* ``read-bound`` - ``readBounded`` in ``prototype/classic/main.cpp`` must decide
  on the bytes it read, not on ``QFileInfo::size()`` (#1035). The rule may live
  one function down: a wrapper that opens the path and delegates to a helper
  that reads ``limit + 1`` bytes and compares what came back passes, and the
  PASS names the delegate so the path can be read.
* ``overlay-registry`` - the QML scene and ``kClassicOverlayItems`` must agree,
  and no second stacking authority may appear (#1019).

Severity follows consequence, the same rule ``tools/doctor.py`` uses. A FAIL
means the train must not start: CI cannot parse a file, bytes moved under a pin,
an overlay can be stacked by two owners, or a bound is gone. A WARN means a real
defect that is named, located and tracked but does not make every downstream
check unreliable - the current trunk's ``readBounded`` shape is that case until
#1035 lands. WARN never changes the exit code.

Read-only: no installs, no network, no VM, no writes. Every subprocess is
bounded, every scan has a size cap, and a gate that cannot run is a named FAIL
rather than a skip - a gate that silently disappears is worse than a red one.

Usage:
    python tools/qa/doctor_preflight.py [--root PATH] [--json] [--verbose]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"

MAX_DETAIL = 240
MAX_SCAN_BYTES = 4 << 20          # a text file larger than this is not source
MAX_EVIDENCE = 10
DOCTOR_TIMEOUT = 240.0

READ_BOUND_SOURCE = "prototype/classic/main.cpp"
READ_BOUND_SIGNATURE = "static QString readBounded("
# The bound may be enforced one function down (readBounded opens the path and
# hands the device to readDeviceBounded). Follow the delegation, but only a
# bounded number of hops: a cycle must be a named FAIL, not a hang.
MAX_DELEGATION_DEPTH = 3
PIN_MANIFEST = "tools/protected_asset_guard.py"
DOCTOR = "tools/doctor.py"
CLASSIC_DIR = "prototype/classic"

# QML stacking declarations that pre-date the one order. main.cpp overwrites
# both at startup; the set is exact, a third declaration fails, and a stale
# entry fails too so the ledger cannot rot.
LEGACY_OVERLAY_Z = {("Main.qml", "20"), ("Main.qml", "101")}
OVERLAY_TYPES = ("LauncherOverlay", "QuickControlsOverlay", "SettingsPanel",
                 "NotificationCenter")


class GateError(Exception):
    """A gate could not evaluate the tree it was given."""


@dataclass(frozen=True)
class GateResult:
    name: str
    status: str
    detail: str
    evidence: Tuple[str, ...] = ()
    seconds: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "detail", _one_line(self.detail))
        object.__setattr__(self, "evidence", tuple(self.evidence[:MAX_EVIDENCE]))

    def row(self, width: int = 17) -> str:
        return "%-*s  %-4s  %s" % (width, self.name, self.status, self.detail)


def _one_line(text: object, limit: int = MAX_DETAIL) -> str:
    for line in str(text or "").splitlines():
        line = " ".join(line.split())
        if line:
            if len(line) <= limit:
                return line
            cut = line[: limit - 3].rsplit(" ", 1)[0]
            return (cut or line[: limit - 3]) + "..."
    return ""


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def scrub(text: str) -> str:
    """Blank C/C++/QML comments, keep strings and every newline in place."""
    out: List[str] = []
    index = 0
    length = len(text)
    in_line = False
    in_block = False
    in_string = False
    while index < length:
        character = text[index]
        if in_line:
            out.append("\n" if character == "\n" else " ")
            if character == "\n":
                in_line = False
            index += 1
            continue
        if in_block:
            if character == "*" and text[index:index + 2] == "*/":
                out.append("  ")
                index += 2
                in_block = False
                continue
            out.append("\n" if character == "\n" else " ")
            index += 1
            continue
        if in_string:
            out.append(character)
            if character == "\\" and index + 1 < length:
                out.append(text[index + 1])
                index += 2
                continue
            if character == '"':
                in_string = False
            index += 1
            continue
        if character == "/" and text[index:index + 2] == "//":
            in_line = True
            out.append("  ")
            index += 2
            continue
        if character == "/" and text[index:index + 2] == "/*":
            in_block = True
            out.append("  ")
            index += 2
            continue
        if character == '"':
            in_string = True
        out.append(character)
        index += 1
    return "".join(out)


def _brace_body(code: str, start: int, label: str) -> Tuple[str, int]:
    """Return (body, opening offset) of the brace block opening at ``start``."""
    opening = code.find("{", start)
    if opening < 0:
        raise GateError("%s: no opening brace" % label)
    depth = 0
    for index in range(opening, len(code)):
        character = code[index]
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return code[opening + 1:index], opening
    raise GateError("%s: unbalanced braces" % label)


def _overlay_instance_spans(body: str) -> List[Tuple[int, int]]:
    """Character spans of each ``OverlayType { ... }`` instance in ``body``.

    ``body`` is already comment-scrubbed but still carries strings, so the
    brace walk skips quoted text. Only a ``z:`` inside one of these spans is a
    stacking declaration about an overlay.
    """
    opener = re.compile(r"(?m)^[ \t]*(?:%s)[ \t]*\{"
                        % "|".join(OVERLAY_TYPES))
    spans: List[Tuple[int, int]] = []
    for match in opener.finditer(body):
        depth = 0
        quote = ""
        index = match.end() - 1
        while index < len(body):
            character = body[index]
            if quote:
                if character == "\\":
                    index += 2
                    continue
                if character == quote:
                    quote = ""
            elif character in "\"'":
                quote = character
            elif character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                if depth == 0:
                    spans.append((match.start(), index))
                    break
            index += 1
    return spans


# --------------------------------------------------------------------- gate 1


OPENER = re.compile(r"^<<<<<<< ")
CLOSER = re.compile(r"^>>>>>>> ")
SEPARATOR = re.compile(r"^=======(?:[ \t].*)?$")
FENCE = re.compile(r"^(`{3,}|~{3,})(.*)$")


def _tracked_paths(root: Path) -> Tuple[List[str], bool]:
    """Relative paths to scan. Tracked files when this is a repository."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120,
            check=False, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        proc = None
    if proc is not None and proc.returncode == 0:
        names = [item.decode("utf-8", "surrogateescape")
                 for item in proc.stdout.split(b"\0") if item]
        return sorted(dict.fromkeys(names)), True
    walked: List[str] = []
    for base, directories, files in os.walk(str(root)):
        directories[:] = [d for d in directories if d != ".git"]
        for name in files:
            walked.append((Path(base) / name).relative_to(root).as_posix())
    return sorted(walked), False


def _scan_text(relative: str, text: str) -> List[str]:
    """Conflict markers at column 0, ignoring closed fenced quotations."""
    findings: List[str] = []
    depth = 0
    fence: Optional[Tuple[str, int]] = None
    quoted: List[Tuple[int, str]] = []

    def classify(number: int, line: str) -> None:
        nonlocal depth
        if OPENER.match(line):
            depth += 1
            findings.append("%s:%d: %s" % (relative, number, line.strip()))
        elif CLOSER.match(line):
            depth = max(0, depth - 1)
            findings.append("%s:%d: %s" % (relative, number, line.strip()))
        elif depth and SEPARATOR.match(line):
            findings.append("%s:%d: %s" % (relative, number, line.strip()))

    for number, line in enumerate(text.splitlines(), 1):
        if fence is not None:
            character, length = fence
            run = len(line) - len(line.lstrip(character))
            if run >= length and not line[run:].strip():
                fence = None
                quoted = []
            else:
                quoted.append((number, line))
            continue
        opening = FENCE.match(line)
        if opening:
            run = opening.group(1)
            fence = (run[0], len(run))
            quoted = []
            continue
        classify(number, line)
    for number, line in quoted:          # an unterminated fence hides nothing
        classify(number, line)
    return findings


CANDIDATE_PATTERN = r"^(<<<<<<< |>>>>>>> |=======)"


def _candidate_paths(root: Path, paths: Sequence[str], tracked: bool) -> List[str]:
    """Narrow a repository scan to files that can hold a column-0 marker.

    All three markers are anchored at column 0, so ``git grep`` decides which
    files are worth the line scan at pack speed instead of stat-ing every
    tracked path - the difference between two seconds and four minutes on a
    host whose antivirus inspects each open.
    """
    if not tracked:
        return list(paths)
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "grep", "-I", "-l", "-E", CANDIDATE_PATTERN,
             "--", "."],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120,
            check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return list(paths)
    if proc.returncode not in (0, 1):
        return list(paths)
    found = {item.decode("utf-8", "surrogateescape")
             for item in proc.stdout.splitlines() if item}
    return sorted(found)


def check_conflict_markers(root: Path) -> GateResult:
    root = Path(root)
    if not root.is_dir():
        return GateResult("conflict-markers", FAIL,
                          "cannot scan %s: not a directory" % root)
    paths, tracked = _tracked_paths(root)
    if not paths:
        return GateResult("conflict-markers", FAIL,
                          "no files to scan under %s" % root)
    candidates = _candidate_paths(root, paths, tracked)
    findings: List[str] = []
    scanned = binary = oversize = missing = 0
    for relative in candidates:
        path = root / relative
        try:
            if path.stat().st_size > MAX_SCAN_BYTES:
                oversize += 1
                continue
            data = path.read_bytes()
        except OSError:
            missing += 1
            continue
        if b"\0" in data[:8192]:
            binary += 1
            continue
        scanned += 1
        findings.extend(_scan_text(relative, data.decode("utf-8", "replace")))
    scope = ("%d tracked files considered, %d candidate file(s)"
             % (len(paths), scanned) if tracked
             else "%d files scanned" % scanned)
    if findings:
        files = sorted({finding.split(":", 1)[0] for finding in findings})
        lines: Dict[str, List[str]] = {}
        for finding in findings:
            path_part, rest = finding.split(":", 1)
            lines.setdefault(path_part, []).append(rest.split(":", 1)[0])
        located = ", ".join(
            "%s:%s" % (path_part, ",".join(lines[path_part][:6]))
            for path_part in files[:2])
        if len(files) > 2:
            located += " and %d more file(s)" % (len(files) - 2)
        return GateResult(
            "conflict-markers", FAIL,
            "%s carry an unresolved merge marker block" % located,
            tuple(findings))
    detail = "%s scanned, no conflict document" % scope
    if binary or oversize:
        detail += " (%d binary, %d over %d KiB skipped)" % (
            binary, oversize, MAX_SCAN_BYTES // 1024)
    if missing:
        detail += " (%d unreadable)" % missing
    return GateResult("conflict-markers", PASS, detail)


# --------------------------------------------------------------------- gate 2


def _load_module(path: Path, name: str) -> Optional[Any]:
    """Load a repository tool by path without disturbing sys.path."""
    if not path.is_file():
        return None
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module          # dataclasses resolve through sys.modules
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        return None
    return module


def check_pin_freshness(root: Path, pins: Optional[Dict[str, Tuple[str, int]]] = None
                        ) -> GateResult:
    root = Path(root)
    manifest = root / PIN_MANIFEST
    module = _load_module(manifest, "canopy_preflight_pin_guard")
    if module is None or not hasattr(module, "check"):
        return GateResult(
            "pin-freshness", FAIL,
            "%s missing or unloadable - pinned bytes are unverified" % PIN_MANIFEST)
    try:
        report = module.check(root, pins) if pins is not None else module.check(root)
    except Exception as exc:
        return GateResult("pin-freshness", FAIL,
                          "pin check crashed: %s" % type(exc).__name__)
    problems = list(report.get("problems") or ())
    if problems:
        return GateResult(
            "pin-freshness", FAIL,
            "%d pin problem(s): %s" % (len(problems), "; ".join(problems[:3])),
            tuple(problems))
    checked = report.get("checked_files", 0)
    tip = str(report.get("pin_tip_commit") or "")
    detail = "%d/%d protected files match their pinned bytes" % (checked, checked)
    if tip:
        detail += " (tip %s)" % tip[:7]
    ancestry = _pin_tip_state(root, tip)
    if ancestry == "stale":
        return GateResult(
            "pin-freshness", WARN,
            detail + " - pin tip %s is not in this history" % tip[:7])
    if ancestry == "unknown":
        detail += " (pin tip ancestry unchecked)"
    return GateResult("pin-freshness", PASS, detail)


def _pin_tip_state(root: Path, tip: str) -> str:
    if not tip:
        return "unknown"
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "merge-base", "--is-ancestor", tip, "HEAD"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if proc.returncode == 0:
        return "current"
    if proc.returncode == 1:
        return "stale"
    return "unknown"                    # 128: no repo, shallow or unknown commit


# --------------------------------------------------------------------- gate 3


def _read_bound_helpers(code: str) -> Dict[str, Tuple[str, int]]:
    """Every ``static QString name(`` in this file: scrubbed body and offset.

    The gate has to be able to look one function down. ``readBounded`` opens
    the path and hands the open device to ``readDeviceBounded``, which is the
    single owner of the limit rule; demanding the rule be transcribed into the
    wrapper would make the wrapper a second copy of it.
    """
    bodies: Dict[str, Tuple[str, int]] = {}
    for match in re.finditer(r"static QString (\w+)\s*\(", code):
        name = match.group(1)
        if name in bodies:
            continue
        try:
            body, opening = _brace_body(code, match.start(), READ_BOUND_SOURCE)
        except GateError:
            continue
        bodies[name] = (body, opening)
    return bodies


def _read_bound_shape(body: str, helpers: Dict[str, Tuple[str, int]],
                      name: str) -> Tuple[str, int, str]:
    """Classify one function body: unbounded, stat, bounded, delegate or none.

    ``offset`` is relative to the body so the caller can name the offending
    line; ``other`` is the delegate's name when the shape is ``delegate``.
    """
    unbounded = re.search(r"\b\w+\.readAll\(\)|\b\w+\.read\(\s*\)", body)
    if unbounded:
        return "unbounded", unbounded.start(), ""
    stat_gate = re.search(r"\binfo\.size\(\)\s*>\s*limit", body)
    if stat_gate:
        return "stat", stat_gate.start(), ""
    if re.search(r"\b\w+\.size\(\)\s*>\s*limit", body) \
            and re.search(r"\.read\(\s*limit\s*\+\s*1\s*\)", body):
        return "bounded", 0, ""
    # Delegation: this body hands the work to another helper in this file.
    candidates = [
        (body.find(call), other)
        for other in helpers
        if other != name
        for call in ("%s(" % other,)
        if call in body
    ]
    if candidates:
        offset, other = min(candidates)
        return "delegate", offset, other
    return "none", 0, ""


def _read_bound_walk(body: str, opening: int,
                     helpers: Dict[str, Tuple[str, int]]) -> Tuple[str, int, str, Tuple[str, ...]]:
    """Follow delegates from ``readBounded`` to the function that owns the bound.

    Returns ``(shape, absolute_offset, owner_name, trail)``. The trail names
    every function the gate had to enter, so a PASS can say where the rule
    actually lives and the reader can check that path themselves.
    """
    name = "readBounded"
    trail: List[str] = [name]
    for _ in range(MAX_DELEGATION_DEPTH + 1):
        shape, offset, other = _read_bound_shape(body, helpers, name)
        if shape != "delegate":
            return shape, opening + 1 + offset, name, tuple(trail)
        if other in trail or other not in helpers:
            return "none", opening + 1, name, tuple(trail)
        name = other
        trail.append(name)
        body, opening = helpers[other]
    return "none", opening + 1, name, tuple(trail)


def check_read_bound(root: Path) -> GateResult:
    root = Path(root)
    path = root / READ_BOUND_SOURCE
    text = _read_text(path)
    if text is None:
        return GateResult(
            "read-bound", FAIL,
            "%s missing - the bounded read cannot be evaluated" % READ_BOUND_SOURCE)
    code = scrub(text)
    start = code.find(READ_BOUND_SIGNATURE)
    if start < 0:
        return GateResult(
            "read-bound", FAIL,
            "no readBounded helper in %s - reads are not bounded by one owner"
            % READ_BOUND_SOURCE)
    try:
        body, opening = _brace_body(code, start, READ_BOUND_SOURCE)
    except GateError as error:
        return GateResult("read-bound", FAIL, str(error))
    signature_line = _line_at(code, start)

    helpers = _read_bound_helpers(code)
    shape, offset, owner, trail = _read_bound_walk(body, opening, helpers)
    # ``offset`` is absolute, so every message names a line a reader can open.
    offset_line = _line_at(code, offset)
    owner_line = offset_line if owner != "readBounded" else signature_line

    if shape == "unbounded":
        return GateResult(
            "read-bound", FAIL,
            "prototype/classic/main.cpp:%d reads the whole file with no limit"
            % offset_line)
    if shape == "stat":
        return GateResult(
            "read-bound", WARN,
            "%s:%d refuses a file on QFileInfo::size() before opening it - a "
            "5-byte sysfs row with st_size 4096 reads as unreadable (#1035)"
            % (READ_BOUND_SOURCE, offset_line))
    if shape == "none":
        return GateResult(
            "read-bound", FAIL,
            "%s:%d reads limit+1 bytes but never compares the bytes returned "
            "with limit" % (READ_BOUND_SOURCE, signature_line))
    if shape != "bounded":
        return GateResult(
            "read-bound", FAIL,
            "%s:%d does not bound the read at limit + 1"
            % (READ_BOUND_SOURCE, signature_line))
    if len(trail) > 1:
        return GateResult(
            "read-bound", PASS,
            "%s:%d delegates to %s at %s:%d, which bounds the read at "
            "limit + 1 and decides on the bytes returned"
            % (READ_BOUND_SOURCE, signature_line, owner, READ_BOUND_SOURCE,
               owner_line))
    if "limit + 1" not in body:
        return GateResult(
            "read-bound", FAIL,
            "%s:%d does not bound the read at limit + 1"
            % (READ_BOUND_SOURCE, signature_line))
    return GateResult(
        "read-bound", PASS,
        "readBounded at prototype/classic/main.cpp:%d bounds the read at "
        "limit + 1 and decides on the bytes returned" % signature_line)


# --------------------------------------------------------------------- gate 4


def check_overlay_registry(root: Path) -> GateResult:
    root = Path(root)
    main = root / READ_BOUND_SOURCE
    text = _read_text(main)
    if text is None:
        return GateResult(
            "overlay-registry", FAIL,
            "%s missing - the overlay registry cannot be evaluated" % READ_BOUND_SOURCE)
    code = scrub(text)
    table = re.search(r"kClassicOverlayItems\[\]\s*=\s*\{(.*?)\};", code, re.S)
    if not table:
        return GateResult(
            "overlay-registry", FAIL,
            "no kClassicOverlayItems table in %s - no registry to gate"
            % READ_BOUND_SOURCE)
    entries = re.findall(r'\{"(canopy[A-Za-z0-9]+)",\s*"([a-z_]+)"\}',
                         table.group(1))
    if not entries:
        return GateResult(
            "overlay-registry", FAIL,
            "kClassicOverlayItems has no {\"objectName\", \"overlayId\"} entry")
    names = [name for name, _ in entries]
    ids = [overlay for _, overlay in entries]
    if len(set(names)) != len(names) or len(set(ids)) != len(ids):
        duplicates = sorted({item for item in names + ids
                             if (names + ids).count(item) > 1})
        return GateResult(
            "overlay-registry", FAIL,
            "duplicate registry entry: %s" % ", ".join(duplicates))
    order = re.search(
        r"classicOverlayOrder\(\)\s*\{\s*static const QStringList order\{(.*?)\};",
        code, re.S)
    if not order:
        return GateResult(
            "overlay-registry", FAIL,
            "classicOverlayOrder() is missing - there is no declared order")
    ordered = re.findall(r'QStringLiteral\("([a-z_]+)"\)', order.group(1))
    if not ordered or ordered[0] != "menu" or ordered[1:] != ids:
        return GateResult(
            "overlay-registry", FAIL,
            "classicOverlayOrder() %r and kClassicOverlayItems %r disagree"
            % (ordered, ids))
    if "100 + (classicOverlayOrder().size() - rank)" not in code:
        return GateResult(
            "overlay-registry", FAIL,
            "classicOverlayZ() no longer derives stacking from the one order")

    classic = root / CLASSIC_DIR
    qml_files = sorted(classic.rglob("*.qml")) if classic.is_dir() else []
    if not qml_files:
        return GateResult(
            "overlay-registry", FAIL,
            "no QML under %s - the scene half of the registry is missing"
            % CLASSIC_DIR)
    carriers: Dict[str, List[str]] = {name: [] for name in names}
    for path in qml_files:
        source = _read_text(path) or ""
        body = scrub(source)
        for name in names:
            if re.search(r'objectName:\s*"%s"' % re.escape(name), body):
                carriers[name].append(path.name)
    orphaned = [name for name, files in carriers.items() if not files]
    if orphaned:
        return GateResult(
            "overlay-registry", FAIL,
            "registered overlay(s) with no QML carrier: %s"
            % ", ".join(orphaned),
            tuple("registered but not declared in QML: " + name
                  for name in orphaned))
    shadowed = [name for name, files in carriers.items() if len(set(files)) > 1]
    if shadowed:
        return GateResult(
            "overlay-registry", FAIL,
            "overlay(s) declared by more than one QML root: %s"
            % ", ".join(shadowed))

    extra: List[str] = []
    seen_legacy = set()
    for path in qml_files:
        body = scrub(_read_text(path) or "")
        instantiates = any(re.search(r"(?m)^\s*%s\s*\{" % kind, body)
                           for kind in OVERLAY_TYPES)
        declares = any(re.search(r'objectName:\s*"%s"' % re.escape(name), body)
                       for name in names)
        if not (instantiates or declares):
            continue
        # A stacking declaration only counts when it is a property of an
        # overlay instance. A scene layer such as Main.qml's dockBadgeLayer
        # legitimately carries `z: 10` between the dock surface and the
        # overlays, and flagging it would make the gate fail on a file that
        # also happens to instantiate LauncherOverlay/NotificationCenter.
        spans = _overlay_instance_spans(body)
        for match in re.finditer(r"(?m)^[ \t]*z:\s*(\d+)\s*$", body):
            if not any(start <= match.start() <= end for start, end in spans):
                continue
            key = (path.name, match.group(1))
            if key in LEGACY_OVERLAY_Z:
                seen_legacy.add(key)
            else:
                extra.append("%s:%d declares z: %s"
                             % (path.relative_to(root).as_posix(),
                                _line_at(body, match.start()), match.group(1)))
    if extra:
        return GateResult(
            "overlay-registry", FAIL,
            "second stacking authority: %s" % "; ".join(extra[:3]), tuple(extra))
    stale = sorted(LEGACY_OVERLAY_Z - seen_legacy)
    if stale:
        return GateResult(
            "overlay-registry", FAIL,
            "stale legacy z ledger entr(y/ies): %s"
            % ", ".join("%s z %s" % item for item in stale))
    return GateResult(
        "overlay-registry", PASS,
        "%d overlays, one declared order, %d legacy z declaration(s) in ledger"
        % (len(ids), len(seen_legacy)))


# --------------------------------------------------------------------- doctor


def check_doctor(root: Path, timeout: float = DOCTOR_TIMEOUT) -> GateResult:
    root = Path(root)
    script = root / DOCTOR
    if not script.is_file():
        return GateResult(
            "doctor", FAIL, "%s missing - the environment gate is not installed" % DOCTOR)
    try:
        proc = subprocess.run(
            [sys.executable, str(script), "--json"],
            cwd=str(root), capture_output=True, text=True, errors="replace",
            timeout=timeout, check=False, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return GateResult("doctor", FAIL, "tools/doctor.py did not finish in %ds"
                          % int(timeout))
    except OSError as exc:
        return GateResult("doctor", FAIL, "tools/doctor.py could not start: %s" % exc)
    try:
        report = json.loads(proc.stdout)
    except ValueError:
        return GateResult(
            "doctor", FAIL,
            "tools/doctor.py printed no JSON (exit %d)" % proc.returncode)
    counts = report.get("counts") or {}
    failures = [check for check in report.get("checks", ())
                if check.get("status") == FAIL]
    warnings = [check.get("check") for check in report.get("checks", ())
                if check.get("status") == WARN]
    summary = "%d pass, %d warn, %d fail" % (
        counts.get(PASS, 0), counts.get(WARN, 0), counts.get(FAIL, 0))
    if failures or proc.returncode != 0:
        first = failures[0] if failures else {}
        return GateResult(
            "doctor", FAIL,
            "doctor exit %d (%s): %s" % (
                proc.returncode, summary,
                first.get("detail") or "no failing row reported"),
            tuple("%s: %s" % (row.get("check"), row.get("detail"))
                  for row in failures))
    if counts.get(WARN):
        named = ", ".join(str(name) for name in warnings[:3])
        return GateResult("doctor", WARN,
                          "doctor exit 0 (%s): %s" % (summary, named))
    return GateResult("doctor", PASS, "doctor exit 0 (%s)" % summary)


# --------------------------------------------------------------------- report


GATES = (
    ("doctor", check_doctor),
    ("conflict-markers", check_conflict_markers),
    ("pin-freshness", check_pin_freshness),
    ("read-bound", check_read_bound),
    ("overlay-registry", check_overlay_registry),
)


def run_preflight(root: Path) -> List[GateResult]:
    """Run every gate; a gate that cannot run is a named FAIL, never a skip."""
    results: List[GateResult] = []
    for name, gate in GATES:
        started = time.perf_counter()
        try:
            result = gate(Path(root))
        except Exception as exc:        # a gate must not take the report down
            result = GateResult(name, FAIL, "gate crashed: %s: %s"
                                % (type(exc).__name__, exc))
        results.append(GateResult(result.name, result.status, result.detail,
                                  result.evidence,
                                  time.perf_counter() - started))
    return results


def counts(results: Sequence[GateResult]) -> Dict[str, int]:
    total = {PASS: 0, WARN: 0, FAIL: 0}
    for result in results:
        total[result.status] = total.get(result.status, 0) + 1
    return total


def exit_code(results: Sequence[GateResult]) -> int:
    return 1 if counts(results)[FAIL] else 0


def verdict_message(results: Sequence[GateResult]) -> str:
    total = counts(results)
    if total[FAIL]:
        return "FAIL (%d gate(s) failed, %d warning(s)) - do not start the merge train" % (
            total[FAIL], total[WARN])
    if total[WARN]:
        return "WARN (%d warning(s), 0 failed) - the train may start, read the WARN rows" % (
            total[WARN])
    return "PASS (%d gates) - the trunk is fit for the merge train" % len(results)


def render(root: Path, results: Sequence[GateResult]) -> str:
    width = max([len(result.name) for result in results] + [6])
    lines = ["Canopy preflight - %d gates - %s" % (len(results), root),
             "%-*s  %-4s  %s" % (width, "GATE", "STAT", "REASON")]
    lines.extend(result.row(width) for result in results)
    findings = [line for result in results if result.status == FAIL
                for line in result.evidence]
    if findings:
        lines.append("")
        lines.append("FINDINGS:")
        lines.extend("  ! " + line for line in findings[:MAX_EVIDENCE])
        if len(findings) > MAX_EVIDENCE:
            lines.append("  ... %d more" % (len(findings) - MAX_EVIDENCE))
    slowest = max(results, key=lambda result: result.seconds) if results else None
    wall = sum(result.seconds for result in results)
    lines.append("")
    lines.append("VERDICT: " + verdict_message(results))
    if slowest is not None:
        lines.append("TIME: %.1fs across %d gates (slowest: %s %.1fs)" % (
            wall, len(results), slowest.name, slowest.seconds))
    return "\n".join(lines)


def to_json(root: Path, results: Sequence[GateResult]) -> Dict[str, Any]:
    return {
        "tool": "canopy-doctor-preflight",
        "root": str(root),
        "verdict": FAIL if counts(results)[FAIL] else (
            WARN if counts(results)[WARN] else PASS),
        "summary": verdict_message(results),
        "counts": counts(results),
        "wall_seconds": round(sum(result.seconds for result in results), 3),
        "gates": [
            {"gate": result.name, "status": result.status,
             "detail": result.detail, "findings": list(result.evidence),
             "seconds": round(result.seconds, 3)}
            for result in results
        ],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="doctor-preflight",
        description="Merge-train preflight: doctor plus four gates, one line each.")
    parser.add_argument("--root", default=None,
                        help="tree to examine (default: the repository root)")
    parser.add_argument("--json", action="store_true",
                        help="print machine-readable JSON instead of the table")
    args = parser.parse_args(argv)
    root = Path(args.root or Path(__file__).resolve().parents[2]).resolve()
    results = run_preflight(root)
    if args.json:
        print(json.dumps(to_json(root, results), indent=2, sort_keys=True))
    else:
        print(render(root, results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
