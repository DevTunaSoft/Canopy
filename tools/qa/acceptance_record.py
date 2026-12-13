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
"""
from __future__ import annotations

import argparse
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
