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

What is refused
---------------
* a ``passed`` gate with no evidence path, or a path that does not exist or is
  not a regular file;
* a record that omits any of the five gates, reports one twice, or invents a
  sixth;
* a gate reported ``passed`` while ``not_observed`` names the same gate;
* a host SHA that is not exactly 40 hexadecimal characters;
* an observation window of zero (or negative) seconds;
* malformed top-level fields, outcomes, PR numbers or guest identity.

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
        --window-seconds 1800 \
        --gate host_doctor=not-run \
        --gate vm_preflight=passed:preflight.json \
        --gate launch=passed:launch.log \
        --gate capture=passed:manifest.json \
        --gate bundle=passed:bundle.json \
        --not-observed "owner visual approval"
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from typing import TypeGuard

SCHEMA = "canopy.acceptance-record/1"
TOOL = "tools/qa/acceptance_record.py"

GATE_NAMES = ("host_doctor", "vm_preflight", "launch", "capture", "bundle")
GATE_COUNT = len(GATE_NAMES)
OUTCOMES = ("passed", "failed", "not-run")

SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
RESOLUTION_RE = re.compile(r"^[0-9]{3,5}x[0-9]{3,5}$")

GATE_LIST = ", ".join(GATE_NAMES)


class UsageError(ValueError):
    """The command line cannot be turned into a record."""


# ---------------------------------------------------------------------------
# Reading and validating
# ---------------------------------------------------------------------------


def _is_nonempty_string(value) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip())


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

    gates = record.get("gates")
    if not isinstance(gates, list):
        errors.append("gates must be a list of gate objects")
        gates = []

    counts = {name: 0 for name in GATE_NAMES}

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
                "gate %r is not one of the five gates: %s" % (name, GATE_LIST)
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
                elif not path.is_file():
                    errors.append(
                        "gate %r claims passed but evidence %r is not a"
                        " regular file" % (name, evidence)
                    )

        if outcome == "passed" and name in not_observed:
            errors.append(
                "gate %r claims passed but is also listed in not_observed"
                % name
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


def build_record(args):
    gates = [_parse_gate(raw) for raw in (args.gate or [])]
    order = {name: index for index, name in enumerate(GATE_NAMES)}
    gates.sort(key=lambda gate: order.get(gate["name"], len(order)))

    for gate in gates:
        gate["evidence"] = _portable_path(gate["evidence"])

    return {
        "schema": SCHEMA,
        "host_sha": args.host_sha,
        "installed_from": list(args.pull or []),
        "guest": {
            "name": args.guest_name,
            "resolution": args.guest_resolution,
            "os": args.guest_os,
        },
        "window_seconds": args.window_seconds,
        "gates": gates,
        "not_observed": list(args.not_observed or []),
    }


def write_record(path, record, *, force=False):
    """Validate then atomically write *record*. Returns a process exit code."""
    path = Path(path)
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
    return "gates=%d passed=%d failed=%d not-run=%d" % (
        len(gates),
        passed,
        failed,
        not_run,
    )


def _verify(path):
    record, error = load_record(path)
    if error is not None:
        print(error, file=sys.stderr)
        return 2

    base_dir = Path(path).parent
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
    outcomes = [gate.get("outcome") for gate in record.get("gates", [])]
    if outcomes and all(outcome == "not-run" for outcome in outcomes):
        print(
            "NOTE all five gates are not-run: this record documents a run"
            " that did not happen"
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
            "report one of the five gates; OUTCOME is passed, failed or"
            " not-run; repeat once per gate"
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
