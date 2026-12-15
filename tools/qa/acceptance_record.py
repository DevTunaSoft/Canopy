#!/usr/bin/env python3
"""Record one guest acceptance run without letting it overstate itself.

A run leaves evidence scattered across five gates: the host doctor, the VM
preflight, the launch, the eight-state capture and the bundle. A report written
afterwards can silently drop a gate, cite a file that was never produced, or
call a gate passed while its own ``not_observed`` list says it was not seen.
This module writes that run as one small JSON record and refuses to write or
verify a record that claims more than its evidence carries.

The five gates, in run order
----------------------------
``host_doctor``   ``tools/doctor.py``
``vm_preflight``  ``tools/qa/vm_preflight.py``
``launch``        ``tools/qa/guest_launch.sh``
``capture``       ``tools/qa/capture_classic_acceptance.sh``
``bundle``        ``tools/qa/acceptance_bundle.py``

Each gate has exactly one outcome: ``passed``, ``failed`` or ``not-run``. A
gate that was not executed is ``not-run``; it is not omitted, and it is not
``failed``. A record where all five are ``not-run`` is a valid, honest record
of a run that did not happen. It is a different artifact from no record: the
file exists, it names the SHA and guest it would have exercised, and it says
explicitly that nothing was observed.

The optional click gate
-----------------------
``click`` is a sixth gate and the only optional one. The five above say a run
happened; none of them can say that one control was clicked and that the click
produced the state the frame shows. A panel can render four plausible rows
while the control that should have opened it was never pressed, and a
screenshot cannot tell that apart from success. So ``click`` records one row
per verified control:

``control``      the control's name, as the driver logged it;
``marker``       the exact log text that must follow the click, for example
                 ``CLASSIC_OVERLAY_EVENT open overlay=settings``;
``click_line``   1-based line where the driver recorded the click; that line
                 must name the control;
``marker_line``  1-based line where the marker appears; it must follow
                 ``click_line`` and the cited line must contain the marker;
``marker_epoch`` when the marker appeared, seconds since the Unix epoch, taken
                 from the log line when it is stamped and otherwise from the
                 moment the runner saw that line;
``frame``        the frame captured after the marker;
``log_sha256``   SHA-256 of the log those line numbers refer to.

The gate's own ``evidence`` is that log, shared by every row. The verifier
refuses a row whose marker is missing, whose marker already appears before the
click line (a startup banner such as ``CANOPY_CLASSIC_WINDOW_READY`` is not
evidence of a later action), whose ``marker_line`` does not contain the marker,
whose frame is older than the marker, whose log hash does not match, and whose
control appears in more than one row. As written in a record::

    {"name": "click", "outcome": "passed", "evidence": "trunk-run.log",
     "checks": [
       {"control": "settings-dock",
        "marker": "CLASSIC_OVERLAY_EVENT open overlay=settings",
        "click_line": 76,
        "marker_line": 77,
        "marker_epoch": 1796454077,
        "frame": "guest-09.png",
        "log_sha256": "<64 hex characters>"}]}

What this gate still cannot see
-------------------------------
It sees that a line containing the marker follows the line the driver called
the click, and that a frame file is newer than that line. It does not see
whether the frame shows the state the marker named, and it does not see
whether a human was watching. A frame can postdate a marker and still show the
wrong window, and a marker is emitted whether or not anyone is in front of it.
A record written before this gate existed is still valid: the verifier reports
it as ``click=not-run`` rather than assuming a pass.

What is refused
---------------
* a ``passed`` gate with no evidence path, or a path that does not exist, is
  not a regular file, is empty (zero bytes), or cannot be read;
* a record that omits any of the five gates, reports one twice, or invents a
  sixth;
* a gate reported ``passed`` while ``not_observed`` names the same gate;
* an empty ``not_observed`` list on a record where all five gates passed,
  unless the record also carries ``not_observed_reviewed: true``;
* a ``host_sha`` with no ``built_from`` naming the command or record that
  produced the binary, or a ``built_from`` with no ``host_sha``;
* a host SHA that is not exactly 40 hexadecimal characters;
* an observation window of zero (or negative) seconds;
* malformed top-level fields, outcomes, PR numbers or guest identity.

What this schema cannot check
-----------------------------
Every check above is a check on the record, not on the guest. A verification
pass does not establish any of the following, and must not be read as if it
did:

* **Whether an artefact is relevant.** A gate's evidence must exist, be a
  regular file, be non-empty and be readable. Nothing checks that the file was
  produced by this run or this build, or that it shows what the gate claims.
  Any non-empty file at the named path passes.
* **Whether the observation window was long enough.** ``window_seconds`` is a
  claim about the operator's clock. There is no start, end, event log or
  recording to measure it against, so one second and forty minutes are the
  same value to this tool.
* **Whether the binary is the one CI built.** ``built_from`` names the command
  or record that produced the binary and ``host_sha`` names the commit, but
  neither is a digest. A record can name a build that was never run and a
  commit that was never checked out; the tool cannot compare the binary the
  guest executed with a CI artefact or an attestation.
* **Whether a human actually watched.** A record can be written from
  artefacts alone. There is no operator identity, timestamp or signature, so a
  record can describe a run nobody sat through.

Naming a build in ``built_from`` is a statement a reviewer can check against
the log it names; it is not proof that the statement is true.

Evidence paths
--------------
An evidence path in a record is interpreted relative to the directory that
holds the record file. Absolute paths are used as written. The writer checks
existence against the same base, so a record cannot be written pointing at a
file the verifier will not find.

Exit codes
----------
``0`` record valid / written
``1`` record refused: at least one claim is false
``2`` usage error, unreadable file, invalid JSON, or refusal to overwrite

Usage
-----
    python tools/qa/acceptance_record.py --verify out/record.json

    python tools/qa/acceptance_record.py --write out/record.json \
        --host-sha 0cd706fcef8a936d44538da3b0217d2f2c582b9c \
        --pull 889 --pull 907 \
        --guest-name Canopy-Test-Plasma6 \
        --guest-resolution 1920x1080 \
        --guest-os "Ubuntu 26.04 LTS, Plasma 6.6.7, X11" \
        --built-from "guest: cmake --build build --target canopy-classic" \
        --window-seconds 1800 \
        --gate host_doctor=not-run \
        --gate vm_preflight=passed:preflight.json \
        --gate launch=passed:launch.log \
        --gate capture=passed:manifest.json \
        --gate bundle=passed:bundle.json \
        --not-observed "owner visual approval"

    python tools/qa/acceptance_record.py --write out/record.json ... \
        --gate click=passed:run.log \
        --click "control=settings-dock;marker=CLASSIC_OVERLAY_EVENT open overlay=settings;click-line=76;marker-line=77;marker-epoch=1796454077;frame=guest-09.png"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat as stat_module
import sys
from typing import TypeGuard

SCHEMA = "canopy.acceptance-record/1"
TOOL = "tools/qa/acceptance_record.py"

GATE_NAMES = ("host_doctor", "vm_preflight", "launch", "capture", "bundle")
GATE_COUNT = len(GATE_NAMES)
CLICK_GATE = "click"
ALL_GATE_NAMES = GATE_NAMES + (CLICK_GATE,)
OUTCOMES = ("passed", "failed", "not-run")

SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
RESOLUTION_RE = re.compile(r"^[0-9]{3,5}x[0-9]{3,5}$")

GATE_LIST = ", ".join(GATE_NAMES)

_CLICK_CLI_FIELDS = {
    "control": "control",
    "marker": "marker",
    "click-line": "click_line",
    "marker-line": "marker_line",
    "marker-epoch": "marker_epoch",
    "frame": "frame",
}


class UsageError(ValueError):
    """The command line cannot be turned into a record."""


# ---------------------------------------------------------------------------
# Reading and validating
# ---------------------------------------------------------------------------


def _is_nonempty_string(value) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip())


def _evidence_problem(path: Path, evidence: str) -> str | None:
    """Return why *path* cannot carry a passed gate, or None if it can.

    Existence alone was not enough: a zero-byte file, a directory and a file
    the process cannot open all passed the old check. ``path`` has already been
    resolved against the record directory. The reported size is the size on
    disk, so an operator can tell a truncation from a wrong path.
    """
    try:
        details = path.stat()
    except OSError as exc:
        return "evidence %r cannot be inspected: %s" % (
            evidence,
            exc.strerror or exc,
        )
    size = details.st_size
    if not stat_module.S_ISREG(details.st_mode):
        return "evidence %r is not a regular file (size %d bytes)" % (
            evidence,
            size,
        )
    if size == 0:
        return (
            "evidence %r is empty (0 bytes); a zero-byte file carries no"
            " gate result" % (evidence,)
        )
    if not os.access(path, os.R_OK):
        return "evidence %r is not readable by this process (%d bytes)" % (
            evidence,
            size,
        )
    try:
        with path.open("rb"):
            pass
    except OSError as exc:
        return "evidence %r cannot be opened for reading (%d bytes): %s" % (
            evidence,
            size,
            exc.strerror or exc,
        )
    return None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _resolve_path(base_dir, value):
    """Resolve an evidence path the same way for the writer and the verifier."""
    path = Path(value)
    if not path.is_absolute():
        path = Path(base_dir) / path
    return path


def _sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def _click_errors(gate, outcome, base_dir, window_seconds):
    """Return every false claim in one ``click`` gate's control rows.

    A ``passed`` gate is read against its own evidence log: the marker must
    appear after the click line, the click line must name the control, the
    cited marker line must contain the marker, the log hash must match and the
    frame must not be older than the marker. A ``failed`` or ``not-run`` gate
    is only shape-checked, because a gate that did not observe a click cannot
    be asked to prove one.
    """
    errors = []

    rows = gate.get("checks")
    if rows is None:
        rows = []
    if not isinstance(rows, list):
        return ["gate 'click' checks must be a list of control rows"]
    if outcome == "not-run" and rows:
        errors.append(
            "gate 'click' claims not-run but carries %d control row(s); a"
            " gate that did not run saw no control" % len(rows)
        )
    if outcome == "passed" and not rows:
        errors.append("gate 'click' claims passed but has no verified control row")

    strict = outcome == "passed"
    lines = []
    digest = None
    log_mtime = None
    evidence = gate.get("evidence")
    if strict and _is_nonempty_string(evidence):
        log_path = _resolve_path(base_dir, evidence.strip())
        try:
            raw = log_path.read_bytes()
        except OSError as exc:
            errors.append(
                "gate 'click' evidence %r cannot be read: %s"
                % (evidence, exc.strerror or exc)
            )
        else:
            digest = _sha256_bytes(raw)
            lines = raw.decode("utf-8", "replace").splitlines()
            try:
                log_mtime = log_path.stat().st_mtime
            except OSError:
                log_mtime = None
    has_log = digest is not None

    seen_controls = set()

    for index, row in enumerate(rows):
        where = "click row %d" % (index + 1)
        if not isinstance(row, dict):
            errors.append("%s is not an object" % where)
            continue

        control = row.get("control")
        if not _is_nonempty_string(control):
            errors.append("%s has no control name" % where)
            control = None
        else:
            control = control.strip()
            where = "click row %d (%s)" % (index + 1, control)
            if control in seen_controls:
                errors.append(
                    "control %r appears in more than one click row; one row"
                    " per verified control" % control
                )
            seen_controls.add(control)

        marker = row.get("marker")
        if not _is_nonempty_string(marker):
            errors.append("%s has no marker" % where)
            marker = None
        elif "\n" in marker or "\r" in marker:
            errors.append("%s marker must be a single line of log text" % where)
            marker = None

        click_line = row.get("click_line")
        marker_line = row.get("marker_line")
        marker_epoch = row.get("marker_epoch")
        if not _is_int(click_line) or click_line < 1:
            errors.append(
                "%s click_line %r is not a 1-based line number"
                % (where, click_line)
            )
            click_line = None
        if not _is_int(marker_line) or marker_line < 1:
            errors.append(
                "%s marker_line %r is not a 1-based line number"
                % (where, marker_line)
            )
            marker_line = None
        if not _is_int(marker_epoch) or marker_epoch < 0:
            errors.append(
                "%s marker_epoch %r is not a non-negative integer"
                % (where, marker_epoch)
            )
            marker_epoch = None

        frame = row.get("frame")
        if not _is_nonempty_string(frame):
            errors.append("%s has no frame path" % where)
            frame = None

        claimed = row.get("log_sha256")
        if not _is_nonempty_string(claimed) or not SHA256_RE.match(claimed.strip()):
            errors.append(
                "%s log_sha256 %r is not 64 hex characters" % (where, claimed)
            )
            claimed = None

        if not (strict and has_log):
            continue
        # Invalid fields were replaced with None above; Pyright needs the
        # explicit isinstance narrowing to see the same thing the runtime does.
        if not (
            isinstance(control, str)
            and isinstance(marker, str)
            and isinstance(frame, str)
            and isinstance(click_line, int)
            and isinstance(marker_line, int)
            and isinstance(marker_epoch, int)
        ):
            continue

        if click_line > len(lines):
            errors.append(
                "%s click_line %d is beyond the %d-line log"
                % (where, click_line, len(lines))
            )
        else:
            click_text = lines[click_line - 1]
            if control.lower() not in click_text.lower():
                errors.append(
                    "%s click_line %d does not name the control: %r"
                    % (where, click_line, click_text.strip())
                )
            for number in range(1, click_line):
                if marker in lines[number - 1]:
                    errors.append(
                        "%s marker %r already appears at line %d, before the"
                        " click at line %d; a marker that precedes an action"
                        " is not evidence of that action"
                        % (where, marker, number, click_line)
                    )
                    break

        if marker_line > len(lines):
            errors.append(
                "%s marker_line %d is beyond the %d-line log"
                % (where, marker_line, len(lines))
            )
        elif marker_line <= click_line:
            errors.append(
                "%s marker_line %d does not follow click_line %d; a marker"
                " before the click cannot be its effect"
                % (where, marker_line, click_line)
            )
        elif marker not in lines[marker_line - 1]:
            errors.append(
                "%s marker_line %d does not contain the marker %r: %r"
                % (where, marker_line, marker, lines[marker_line - 1].strip())
            )

        if claimed is not None and digest is not None:
            if claimed.strip().lower() != digest:
                errors.append(
                    "%s log_sha256 %s does not match the %s of the gate's"
                    " evidence" % (where, claimed.strip(), digest)
                )

        if log_mtime is not None:
            if marker_epoch > log_mtime:
                errors.append(
                    "%s marker_epoch %d is after the log's last write (%d)"
                    % (where, marker_epoch, int(log_mtime))
                )
            elif (
                _is_int(window_seconds)
                and window_seconds > 0
                and marker_epoch < log_mtime - window_seconds
            ):
                errors.append(
                    "%s marker_epoch %d lies outside the record's %d-second"
                    " observation window"
                    % (where, marker_epoch, window_seconds)
                )

        frame_path = _resolve_path(base_dir, frame)
        if not frame_path.exists():
            errors.append("%s frame %r does not exist" % (where, frame))
        elif not frame_path.is_file():
            errors.append("%s frame %r is not a regular file" % (where, frame))
        else:
            frame_mtime = frame_path.stat().st_mtime
            if frame_mtime < marker_epoch:
                errors.append(
                    "%s frame %r predates the marker: frame written at %d,"
                    " marker at %d"
                    % (where, frame, int(frame_mtime), marker_epoch)
                )

    return errors



def validate_record(record, base_dir: str | os.PathLike[str] = "."):
    """Return every false or malformed claim in *record*.

    The list is empty only when the record is honest about what it observed.
    ``base_dir`` is the directory evidence paths are resolved against; the
    verifier uses the record file's own directory. Nothing here mutates the
    record or touches the network.
    """
    if not isinstance(record, dict):
        return ["record must be a JSON object"]

    errors = []

    schema = record.get("schema")
    if schema != SCHEMA:
        errors.append(
            "schema %r is not %r" % (schema, SCHEMA)
        )

    host_sha = record.get("host_sha")
    if not isinstance(host_sha, str) or not SHA_RE.match(host_sha):
        errors.append(
            "host_sha %r is not 40 hex characters" % (host_sha,)
        )

    # built_from is optional-but-paired: a record that names a SHA must also
    # name what produced the binary, and a built_from with no SHA names
    # nothing. Existing records fail here until their author adds the build
    # command or record deliberately; it is never inferred from host_sha.
    has_host_sha = "host_sha" in record
    built_from = record.get("built_from")
    has_built_from = "built_from" in record and built_from is not None
    if has_built_from and not _is_nonempty_string(built_from):
        errors.append(
            "built_from must be a non-empty string naming the command or"
            " record that produced the binary"
        )
    if has_host_sha and not has_built_from:
        errors.append(
            "host_sha %r is present but built_from is absent; name the"
            " command or record that produced the binary (a build log, a"
            " script, a CI run) so the SHA can be checked against a build"
            " instead of assumed" % (host_sha,)
        )
    if has_built_from and not has_host_sha:
        errors.append(
            "built_from is present but host_sha is absent; the two fields"
            " name one build and must appear together"
        )

    installed = record.get("installed_from")
    if not isinstance(installed, list):
        errors.append("installed_from must be a list of pull request numbers")
    else:
        seen_pulls = set()
        for index, pull in enumerate(installed):
            if isinstance(pull, bool) or not isinstance(pull, int) or pull <= 0:
                errors.append(
                    "installed_from entry %d (%r) is not a positive integer"
                    % (index, pull)
                )
                continue
            if pull in seen_pulls:
                errors.append(
                    "installed_from reports PR #%d more than once" % pull
                )
            seen_pulls.add(pull)

    guest = record.get("guest")
    if not isinstance(guest, dict):
        errors.append("guest must be an object with name, resolution and os")
    else:
        for field in ("name", "os"):
            if not _is_nonempty_string(guest.get(field)):
                errors.append("guest.%s is missing or empty" % field)
        resolution = guest.get("resolution")
        if not _is_nonempty_string(resolution):
            errors.append("guest.resolution is missing or empty")
        elif not RESOLUTION_RE.match(resolution.strip()):
            errors.append(
                "guest.resolution %r is not WIDTHxHEIGHT" % (resolution,)
            )

    window = record.get("window_seconds")
    if isinstance(window, bool) or not isinstance(window, int):
        errors.append("window_seconds %r is not an integer" % (window,))
    elif window == 0:
        errors.append(
            "observation window is zero seconds; a zero-length window"
            " observes nothing"
        )
    elif window < 0:
        errors.append(
            "window_seconds %d is negative; an observation window cannot run"
            " backwards" % window
        )

    not_observed = record.get("not_observed")
    if not isinstance(not_observed, list):
        errors.append("not_observed must be a list of strings")
        not_observed = []
    else:
        seen_observations = set()
        for index, entry in enumerate(not_observed):
            if not _is_nonempty_string(entry):
                errors.append(
                    "not_observed entry %d (%r) is not a non-empty string"
                    % (index, entry)
                )
                continue
            if entry in seen_observations:
                errors.append(
                    "not_observed names %r more than once" % entry
                )
            seen_observations.add(entry)

    reviewed = record.get("not_observed_reviewed")
    if reviewed is not None and not isinstance(reviewed, bool):
        errors.append(
            "not_observed_reviewed %r must be true or false" % (reviewed,)
        )

    gates = record.get("gates")
    if not isinstance(gates, list):
        errors.append("gates must be a list of gate objects")
        gates = []

    counts = {name: 0 for name in ALL_GATE_NAMES}

    for index, gate in enumerate(gates):
        if not isinstance(gate, dict):
            errors.append("gate entry %d is not an object" % index)
            continue

        name = gate.get("name")
        if not _is_nonempty_string(name):
            errors.append("gate entry %d has no name" % index)
            continue
        name = name.strip()

        if name not in counts:
            errors.append(
                "gate %r is not one of the five gates: %s (or the optional"
                " 'click' gate)" % (name, GATE_LIST)
            )
        else:
            counts[name] += 1

        outcome = gate.get("outcome")
        if outcome not in OUTCOMES:
            errors.append(
                "gate %r outcome %r is not passed, failed or not-run"
                % (name, outcome)
            )

        evidence = gate.get("evidence")
        if evidence is not None and not _is_nonempty_string(evidence):
            errors.append(
                "gate %r evidence must be a path string or null" % name
            )
            evidence = None

        if outcome == "passed":
            if evidence is None:
                errors.append(
                    "gate %r claims passed but has no evidence path" % name
                )
            else:
                path = Path(evidence)
                if not path.is_absolute():
                    path = Path(base_dir) / path
                if not path.exists():
                    errors.append(
                        "gate %r claims passed but evidence %r does not exist"
                        % (name, evidence)
                    )
                else:
                    problem = _evidence_problem(path, evidence)
                    if problem is not None:
                        errors.append(
                            "gate %r claims passed but %s" % (name, problem)
                        )

        if outcome == "passed" and name in not_observed:
            errors.append(
                "gate %r claims passed but is also listed in not_observed"
                % name
            )

        if name == CLICK_GATE:
            errors.extend(
                _click_errors(gate, outcome, base_dir, window)
            )

    for name in GATE_NAMES:
        if counts[name] == 0:
            errors.append(
                "gate %r is missing; all five gates must be reported: %s"
                % (name, GATE_LIST)
            )
        elif counts[name] > 1:
            errors.append(
                "gate %r appears %d times; each gate is reported once"
                % (name, counts[name])
            )

    # An empty not_observed list is a positive claim that nothing was left
    # unseen. That claim is only plausible on a run where every gate passed,
    # and even then it needs either a sentence or an explicit review flag.
    # The flag is preferred over a mandatory invented entry: filler in the
    # most important field teaches operators to write filler.
    if isinstance(gates, list) and len(gates) == GATE_COUNT:
        reported = [
            gate.get("name") for gate in gates if isinstance(gate, dict)
        ]
        every_gate_passed = (
            all(gate.get("outcome") == "passed" for gate in gates
                if isinstance(gate, dict))
            and sorted(name for name in reported if isinstance(name, str))
            == sorted(GATE_NAMES)
            and reviewed is not True
        )
        if (
            every_gate_passed
            and isinstance(not_observed, list)
            and not not_observed
        ):
            errors.append(
                "every gate passed but not_observed is empty; a run in which"
                " nothing went unobserved is a claim that needs a sentence."
                " Name at least one thing you did not observe, or set"
                " not_observed_reviewed: true to state that you checked the"
                " field and found nothing"
            )

    if counts[CLICK_GATE] > 1:
        errors.append(
            "gate 'click' appears %d times; each gate is reported once"
            % counts[CLICK_GATE]
        )

    return errors


def load_record(path):
    """Return (record, error). Error is a message for exit code 2."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        return None, "cannot read record %r: %s" % (
            os.fspath(path),
            exc.strerror or exc,
        )
    try:
        return json.loads(raw), None
    except (ValueError, TypeError) as exc:
        return None, "record %r is not valid JSON: %s" % (
            os.fspath(path),
            exc,
        )


# ---------------------------------------------------------------------------
# Building and writing
# ---------------------------------------------------------------------------


def _parse_gate(raw):
    if "=" not in raw:
        raise UsageError(
            "invalid --gate %r; expected NAME=OUTCOME[:EVIDENCE]" % (raw,)
        )
    name, spec = raw.split("=", 1)
    name = name.strip()
    if not name:
        raise UsageError(
            "invalid --gate %r; gate name is empty" % (raw,)
        )
    outcome, separator, evidence = spec.partition(":")
    outcome = outcome.strip()
    if not outcome:
        raise UsageError(
            "invalid --gate %r; outcome is empty" % (raw,)
        )
    evidence = evidence.strip() if separator else None
    if evidence == "":
        evidence = None
    return {"name": name, "outcome": outcome, "evidence": evidence}


def _portable_path(value):
    if value is None:
        return None
    return os.fspath(value).replace("\\", "/")


def _parse_click(raw):
    """Parse one ``--click`` row: KEY=VALUE pairs separated by semicolons."""
    spec = (
        "control=NAME;marker=TEXT;click-line=N;marker-line=N;"
        "marker-epoch=SECONDS;frame=PATH"
    )
    if not _is_nonempty_string(raw):
        raise UsageError("invalid --click %r; expected %s" % (raw, spec))

    row = {}
    for part in raw.split(";"):
        part = part.strip()
        if not part:
            continue
        key, separator, value = part.partition("=")
        if not separator:
            raise UsageError(
                "invalid --click %r; %r is not KEY=VALUE" % (raw, part)
            )
        key = key.strip().lower().replace("_", "-")
        field = _CLICK_CLI_FIELDS.get(key)
        if field is None:
            raise UsageError(
                "invalid --click %r; unknown field %r (expected control,"
                " marker, click-line, marker-line, marker-epoch, frame)"
                % (raw, key)
            )
        if field in row:
            raise UsageError(
                "invalid --click %r; %s is given twice" % (raw, key)
            )
        value = value.strip()
        if field in ("click_line", "marker_line", "marker_epoch"):
            if not value.isdigit():
                raise UsageError(
                    "invalid --click %r; %s %r is not a non-negative integer"
                    % (raw, key, value)
                )
            row[field] = int(value)
        else:
            row[field] = value

    missing = [key for key, field in _CLICK_CLI_FIELDS.items() if field not in row]
    if missing:
        raise UsageError(
            "invalid --click %r; missing %s" % (raw, ", ".join(sorted(missing)))
        )
    return row


def _fill_click_hashes(record, base_dir):
    """Attach the evidence log's SHA-256 to click rows that do not state one.

    The writer hashes the log instead of trusting a typed-in digest, but an
    explicit ``log_sha256`` is left untouched so a wrong one is refused rather
    than silently corrected.
    """
    gates = record.get("gates")
    if not isinstance(gates, list):
        return
    for gate in gates:
        if not isinstance(gate, dict) or gate.get("name") != CLICK_GATE:
            continue
        rows = gate.get("checks")
        evidence = gate.get("evidence")
        if not isinstance(rows, list) or not _is_nonempty_string(evidence):
            continue
        try:
            digest = _sha256_bytes(_resolve_path(base_dir, evidence).read_bytes())
        except OSError:
            continue
        for row in rows:
            if isinstance(row, dict) and not _is_nonempty_string(row.get("log_sha256")):
                row["log_sha256"] = digest


def build_record(args):
    gates = [_parse_gate(raw) for raw in (args.gate or [])]
    rows = [_parse_click(raw) for raw in (args.click or [])]

    order = {name: index for index, name in enumerate(ALL_GATE_NAMES)}
    gates.sort(key=lambda gate: order.get(gate["name"], len(order)))

    for gate in gates:
        gate["evidence"] = _portable_path(gate["evidence"])

    if rows:
        click_gate = next(
            (gate for gate in gates if gate["name"] == CLICK_GATE), None
        )
        if click_gate is None:
            raise UsageError(
                "--click rows need --gate click=passed:LOGFILE naming the log"
                " their line numbers refer to"
            )
        if click_gate["outcome"] != "passed":
            raise UsageError(
                "--click rows need the click gate to be passed, not %r"
                % click_gate["outcome"]
            )
        if click_gate["evidence"] is None:
            raise UsageError("--click rows need the click gate to name its log")
        click_gate["checks"] = rows


    record = {
        "schema": SCHEMA,
        "host_sha": args.host_sha,
    }
    if args.built_from is not None:
        record["built_from"] = args.built_from
    record.update({
        "installed_from": list(args.pull or []),
        "guest": {
            "name": args.guest_name,
            "resolution": args.guest_resolution,
            "os": args.guest_os,
        },
        "window_seconds": args.window_seconds,
        "gates": gates,
        "not_observed": list(args.not_observed or []),
    })
    if args.not_observed_reviewed:
        record["not_observed_reviewed"] = True
    return record


def write_record(path, record, *, force=False):
    """Validate then atomically write *record*. Returns a process exit code."""
    path = Path(path)
    _fill_click_hashes(record, path.parent)
    errors = validate_record(record, path.parent)
    if errors:
        for error in errors:
            print("REFUSED " + error, file=sys.stderr)
        print(
            "record not written: %d invalid claim(s)" % len(errors),
            file=sys.stderr,
        )
        return 1

    if path.exists() and not force:
        print(
            "REFUSED record already exists: %s (pass --force to replace it)"
            % path,
            file=sys.stderr,
        )
        return 2

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(
            json.dumps(record, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        os.replace(temporary, path)
    except OSError as exc:
        print(
            "cannot write record %r: %s" % (path, exc.strerror or exc),
            file=sys.stderr,
        )
        return 2

    summary = _summary(record)
    print("wrote %s %s" % (path, summary))
    return 0


def _summary(record):
    gates = record.get("gates", [])
    passed = sum(1 for gate in gates if gate.get("outcome") == "passed")
    failed = sum(1 for gate in gates if gate.get("outcome") == "failed")
    not_run = sum(1 for gate in gates if gate.get("outcome") == "not-run")
    click_outcome = "not-run"
    controls = 0
    for gate in gates:
        if isinstance(gate, dict) and gate.get("name") == CLICK_GATE:
            if gate.get("outcome") in OUTCOMES:
                click_outcome = gate["outcome"]
            rows = gate.get("checks")
            if isinstance(rows, list):
                controls = len(rows)
    return "gates=%d passed=%d failed=%d not-run=%d click=%s controls=%d" % (
        len(gates),
        passed,
        failed,
        not_run,
        click_outcome,
        controls,
    )


def _verify(path):
    record, error = load_record(path)
    if error is not None:
        print(error, file=sys.stderr)
        return 2

    base_dir = Path(path).parent
    if not isinstance(record, dict):
        print("INVALID record must be a JSON object", file=sys.stderr)
        print("record refused: 1 invalid claim(s)", file=sys.stderr)
        return 1
    errors = validate_record(record, base_dir)
    if errors:
        for item in errors:
            print("INVALID " + item, file=sys.stderr)
        print(
            "record refused: %d invalid claim(s)" % len(errors),
            file=sys.stderr,
        )
        return 1

    print("OK record=%s %s" % (path, _summary(record)))
    outcomes = [
        gate.get("outcome")
        for gate in record.get("gates", [])
        if isinstance(gate, dict)
    ]
    if outcomes and all(outcome == "not-run" for outcome in outcomes):
        print(
            "NOTE all five gates are not-run: this record documents a run"
            " that did not happen"
        )
    if not any(
        isinstance(gate, dict) and gate.get("name") == CLICK_GATE
        for gate in record.get("gates", [])
    ):
        print(
            "NOTE no click gate: no control is evidenced as clicked"
            " (click=not-run)"
        )
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser():
    parser = argparse.ArgumentParser(
        prog=TOOL,
        description=(
            "Write or verify one guest acceptance record. A record cannot"
            " claim a gate passed without evidence that exists."
        ),
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--verify",
        metavar="RECORD",
        help="verify an existing record and name every false claim",
    )
    action.add_argument(
        "--write",
        metavar="RECORD",
        help="validate and write a record; refuses to write a false one",
    )

    parser.add_argument("--host-sha", help="the 40-hex commit installed in the guest")
    parser.add_argument(
        "--built-from",
        metavar="TEXT",
        help=(
            "the command or record that produced the binary installed in the"
            " guest (for example the build log); required whenever host_sha is"
            " present, and never inferred from it"
        ),
    )
    parser.add_argument(
        "--pull",
        type=int,
        action="append",
        default=[],
        help="pull request installed in that commit; repeat for each PR",
    )
    parser.add_argument("--guest-name", help="guest VM or machine identifier")
    parser.add_argument("--guest-resolution", help="guest resolution, WIDTHxHEIGHT")
    parser.add_argument("--guest-os", help="guest OS, session type and version")
    parser.add_argument("--window-seconds", type=int, help="observation window in seconds")
    parser.add_argument(
        "--gate",
        action="append",
        default=[],
        metavar="NAME=OUTCOME[:EVIDENCE]",
        help=(
            "report one of the five gates, or the optional click gate;"
            " OUTCOME is passed, failed or not-run; repeat once per gate"
        ),
    )
    parser.add_argument(
        "--click",
        action="append",
        default=[],
        metavar="KEYS",
        help=(
            "add one verified control row to the click gate:"
            " control=NAME;marker=TEXT;click-line=N;marker-line=N;"
            "marker-epoch=SECONDS;frame=PATH (requires"
            " --gate click=passed:LOGFILE)"
        ),
    )
    parser.add_argument(
        "--not-observed",
        action="append",
        default=[],
        metavar="CLAIM",
        help="a claim this run did not observe; repeat for each",
    )
    parser.add_argument(
        "--not-observed-reviewed",
        action="store_true",
        help=(
            "state that not_observed was reviewed and is empty on purpose;"
            " required when every gate passed and nothing was left unobserved"
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing record file",
    )
    return parser


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)

    if args.verify:
        return _verify(args.verify)

    if not args.write:
        parser.print_usage(sys.stderr)
        print(
            "error: one of --verify RECORD or --write RECORD is required",
            file=sys.stderr,
        )
        return 2

    try:
        record = build_record(args)
    except UsageError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    return write_record(args.write, record, force=args.force)


if __name__ == "__main__":
    sys.exit(main())
