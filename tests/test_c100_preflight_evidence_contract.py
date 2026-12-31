"""Contract tests: what each of the five acceptance gates must produce.

The acceptance record (#979/#987) reports five gates in run order --
``host_doctor``, ``vm_preflight``, ``launch``, ``capture`` and ``bundle``. A gate
may only be reported ``passed`` if it cites evidence, and evidence is a file an
operator saved from the tool that ran the gate -- not a note describing what the
operator believes happened. This module states, as tests, the artifact each gate
must produce, the exit code and stdout it may cite, and what makes a citation
invalid.

Two rules are separated on purpose:

* what ``tools/qa/acceptance_record.py`` already enforces -- a ``passed`` gate
  must name a path, and that path must exist and be a regular file;
* what this contract adds -- that file must be the artifact the gate's own
  producer emits, carrying its marker, or the record has cited a note and not an
  artifact. The record tool does not check markers, so a markerless file is
  *accepted* by ``validate_record`` and *refused* by ``record_problems`` below.
  That gap is asserted, not hidden.

Everything that can be read at this head is read from it: the five producers
that exist under ``tools/`` are parsed for the flags, exit codes and markers
they are credited with, and the suite fails if one of them stops emitting what
this contract claims. ``tools/doctor.py`` is present at this head and
``host_doctor`` cites its ``--json`` artifact (``doctor.json``); the saved
table (``doctor.log``) remains the fallback an operator can cite.

No guest, VM, SSH, Qt binary or network is touched. Fixtures are written under a
temporary directory.

Run: python -m unittest tests.test_c100_preflight_evidence_contract -v
"""

import atexit
import io
import json
import re
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from tools.qa import acceptance_bundle, acceptance_record, vm_preflight

ROOT = Path(__file__).resolve().parents[1]
GATES = acceptance_record.GATE_NAMES
SHA = "25fe10d790dd7b667d6d0b2fd42a2167d3074ce4"

#: Sentinel: the field must be present, any value.
PRESENT = object()

#: The eight states the capture harness drives, in its own order.
CAPTURE_STATES = 8

_SCRATCH = None


@dataclass(frozen=True)
class GateArtifact:
    """One gate's citable artifact: what it is, and when it is not evidence."""

    gate: str
    producer: str
    filename: str
    kind: str  # "json" for a tool-written document, "text" for a saved stdout
    required: Tuple[Tuple[str, object], ...] = ()  # dotted key -> value or PRESENT
    markers: Tuple[str, ...] = ()  # literal substrings a saved stdout must carry
    exit_ok: Tuple[int, ...] = (0,)
    exit_refused: Tuple[int, ...] = ()
    invalid_when: Tuple[str, ...] = ()
    #: (filename, markers) for a producer that prints prose only, or is absent.
    fallback: Optional[Tuple[str, Tuple[str, ...]]] = None


ARTIFACTS = {
    "host_doctor": GateArtifact(
        gate="host_doctor",
        producer="tools/doctor.py",
        filename="doctor.json",
        kind="json",
        required=(
            ("tool", "canopy-doctor"),
            ("verdict", PRESENT),
            ("counts", PRESENT),
            ("checks", PRESENT),
        ),
        exit_ok=(0,),
        exit_refused=(1,),
        invalid_when=(
            "the file is a transcript of the table with no VERDICT line, or a"
            " doctor that exited 1 (a FAIL row) is cited as passed",
            "the JSON has no 'checks' array, so no row can be re-read",
            "a WARN row is described as a pass without naming the warning",
        ),
        fallback=("doctor.log", ("Canopy doctor - ", "VERDICT:")),
    ),
    "vm_preflight": GateArtifact(
        gate="vm_preflight",
        producer="tools/qa/vm_preflight.py",
        filename="preflight.json",
        kind="json",
        required=(
            ("schema_version", 1),
            ("read_only", True),
            ("verdict", "READY"),
            ("exit_code", 0),
            ("checks", PRESENT),
        ),
        exit_ok=(0,),
        exit_refused=(1,),
        invalid_when=(
            "the prose report is saved under a .json name; it is not JSON and"
            " no verdict or check can be re-read from it",
            "verdict is BLOCKED (a FAIL row, exit 1) or WARNINGS (a WARN or"
            " SKIPPED check) and the gate is still cited as passed",
            "the document has no 'checks', so a blocking verdict cannot be"
            " traced to the check that produced it",
        ),
    ),
    "launch": GateArtifact(
        gate="launch",
        producer="tools/qa/guest_launch.sh",
        filename="launch.log",
        kind="text",
        markers=(
            "STEP 1/5 guest-reachable",
            "READY marker=",
            "FRAME path=",
            "LAUNCH_OK pid=",
        ),
        exit_ok=(0,),
        exit_refused=(2, 3, 4, 5, 6),
        invalid_when=(
            "the log stops at TIMEOUT or CAPTURE_REFUSED; the frame was never"
            " taken because the window was never ready",
            "the log carries no exit status, so a truncated transcript cannot"
            " be told from a completed run",
            "exit 3 (guest unreachable), 4 (live lock), 5 (ready timeout) or"
            " 6 (capture refused) is recorded and the gate is still passed",
            "it is the app's own log (canopy-launch.log); that is the bundle's"
            " startup_log input, not proof the launch sequence ran",
        ),
    ),
    "capture": GateArtifact(
        gate="capture",
        producer="tools/qa/capture_classic_acceptance.sh",
        filename="manifest.json",
        kind="json",
        required=(
            ("schema", "canopy.classic.acceptance/1"),
            ("complete", True),
            ("exit_code", 0),
            ("state_count", CAPTURE_STATES),
            ("states", PRESENT),
        ),
        exit_ok=(0,),
        exit_refused=(2,),
        invalid_when=(
            "complete is false or exit_code is non-zero: the run stopped part"
            " way and the manifest says so",
            "state_count disagrees with the number of states[] entries",
            "a state carries no screenshot_sha256, so the PNG is named but not"
            " pinned",
            "the named PNG no longer hashes to the recorded digest and"
            " --verify exits 2 (re-hashing is the only check of the bytes)",
        ),
    ),
    "bundle": GateArtifact(
        gate="bundle",
        producer="tools/qa/acceptance_bundle.py",
        filename="bundle.json",
        kind="json",
        required=(
            ("schema", "canopy.acceptance-bundle/1"),
            ("verdict", "clean"),
            ("parts", PRESENT),
            ("coverage", PRESENT),
            ("missing", PRESENT),
        ),
        exit_ok=(0,),
        exit_refused=(1, 3, 2),
        invalid_when=(
            "verdict is incomplete (exit 3): a part was missing or could not be"
            " checked, which is not a pass",
            "verdict is failed (exit 1) or carries a non-empty 'failed' list",
            "verdict says clean while 'missing' names a part; the tool cannot"
            " produce that and a hand-edited file must not be cited",
            "coverage.parts_present is below parts_expected",
        ),
    ),
}


def citable_filename(gate):
    """The artifact name an operator can actually save at this head.

    Every producer is present at this head, so each gate cites its own
    document; the doctor's saved table (doctor.log) stays available as a
    fallback when only stdout was captured.
    """
    artifact = ARTIFACTS[gate]
    if artifact.fallback is not None and not (ROOT / artifact.producer).is_file():
        return artifact.fallback[0]
    return artifact.filename


# ---------------------------------------------------------------------------
# The contract, as code: what counts as evidence for a named gate
# ---------------------------------------------------------------------------


def _lookup(document, dotted):
    """Return (found, value) for a dotted key path in a JSON object."""
    value = document
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            return False, None
        value = value[part]
    return True, value


def _capture_problems(document):
    """Checks that only the capture manifest can fail."""
    problems = []
    states = document.get("states")
    count = document.get("state_count")
    if isinstance(states, list) and isinstance(count, int) and count != len(states):
        problems.append(
            "capture: state_count is %d but states[] holds %d entries"
            % (count, len(states))
        )
    if isinstance(states, list):
        for index, state in enumerate(states):
            if not isinstance(state, dict):
                problems.append("capture: states[%d] is not an object" % index)
                continue
            digest = state.get("screenshot_sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                problems.append(
                    "capture: states[%d] (%r) has no 64-hex screenshot_sha256"
                    % (index, state.get("name"))
                )
            if not state.get("screenshot"):
                problems.append(
                    "capture: states[%d] (%r) names no screenshot"
                    % (index, state.get("name"))
                )
    return problems


def _bundle_problems(document):
    """Checks that only a bundle record can fail."""
    problems = []
    missing = document.get("missing")
    if document.get("verdict") == "clean" and isinstance(missing, list) and missing:
        problems.append(
            "bundle: verdict is clean but missing names %s" % ", ".join(map(str, missing))
        )
    coverage = document.get("coverage")
    if isinstance(coverage, dict):
        present = coverage.get("parts_present")
        expected = coverage.get("parts_expected")
        if isinstance(present, int) and isinstance(expected, int) and present < expected:
            problems.append(
                "bundle: coverage reports %d of %d parts present" % (present, expected)
            )
    return problems


def _doctor_problems(document):
    """A doctor JSON that says FAIL is not a passed host gate."""
    if document.get("verdict") == "FAIL":
        return ["host_doctor: verdict is FAIL; a failing doctor is not a passed gate"]
    return []


EXTRA = {
    "host_doctor": _doctor_problems,
    "capture": _capture_problems,
    "bundle": _bundle_problems,
}


def evidence_problems(gate, evidence, *, require_exit_status=True):
    """Return every reason *evidence* cannot be cited for *gate*.

    An empty list means the file is the artifact the contract names: its name is
    the one the gate's producer writes, it is a regular file, it parses as that
    format, it carries every required field or marker, and (for a saved stdout)
    it records its exit status.
    """
    artifact = ARTIFACTS[gate]
    path = Path(evidence)
    if not path.exists():
        return ["%s: evidence %r does not exist" % (gate, str(evidence))]
    if not path.is_file():
        return ["%s: evidence %r is not a regular file" % (gate, str(evidence))]

    fallback_name, fallback_markers = artifact.fallback or (None, ())
    allowed = {artifact.filename}
    if fallback_name:
        allowed.add(fallback_name)
    if path.name not in allowed:
        return [
            "%s: evidence is named %r; the gate produces %s"
            % (gate, path.name, " or ".join(sorted(allowed)))
        ]

    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return ["%s: evidence %r is unreadable: %s" % (gate, str(evidence), exc)]
    if not raw.strip():
        return ["%s: evidence %r is empty" % (gate, str(evidence))]

    kind = artifact.kind
    markers = artifact.markers
    if kind == "json" and fallback_name and path.name == fallback_name:
        kind, markers = "text", fallback_markers

    if kind == "text":
        problems = [
            "%s: saved stdout %r is missing the marker %r"
            % (gate, str(evidence), marker)
            for marker in markers
            if marker not in raw
        ]
        if require_exit_status and not re.search(r"(?m)^exit 0$", raw):
            problems.append(
                "%s: saved stdout %r records no 'exit 0' line; a transcript"
                " without its exit status cannot be told from a truncated run"
                % (gate, str(evidence))
            )
        return problems

    try:
        document = json.loads(raw)
    except ValueError:
        return [
            "%s: evidence %r is not JSON; a saved note is not an artifact"
            % (gate, str(evidence))
        ]
    if not isinstance(document, dict):
        return ["%s: evidence %r is not a JSON object" % (gate, str(evidence))]

    problems = []
    for dotted, expected in artifact.required:
        found, value = _lookup(document, dotted)
        if not found:
            problems.append(
                "%s: evidence %r has no %r field" % (gate, str(evidence), dotted)
            )
        elif expected is not PRESENT and value != expected:
            problems.append(
                "%s: evidence %r has %s=%r, expected %r"
                % (gate, str(evidence), dotted, value, expected)
            )
    extra = EXTRA.get(gate)
    if extra is not None:
        problems.extend(extra(document))
    return problems


def record_problems(document, base_dir):
    """The record's rules plus this contract's marker rule, as one refusal list."""
    problems = list(acceptance_record.validate_record(document, base_dir))
    for gate in document.get("gates") or []:
        if not isinstance(gate, dict) or gate.get("outcome") != "passed":
            continue
        name = gate.get("name")
        evidence = gate.get("evidence")
        if name not in ARTIFACTS or not isinstance(evidence, str) or not evidence:
            # validate_record already refused the unknown gate or the absent path.
            continue
        resolved = Path(evidence)
        if not resolved.is_absolute():
            resolved = Path(base_dir) / resolved
        problems.extend(evidence_problems(name, resolved))
    return problems


# ---------------------------------------------------------------------------
# A minimal honest artifact per gate, used to prove the contract accepts one
# ---------------------------------------------------------------------------


def _digest(seed):
    return (seed * 64)[:64]


def honest_artifacts():
    """Return {filename: content} -- one citable artifact for each of the five gates."""
    states = [
        {
            "name": "0%d-state" % index,
            "screenshot": "0%d-state.png" % index,
            "screenshot_sha256": _digest("%d" % index),
            "screenshot_bytes": 1024,
            "screenshot_width": 1920,
            "screenshot_height": 1080,
        }
        for index in range(1, CAPTURE_STATES + 1)
    ]
    return {
        "doctor.json": json.dumps(
            {
                "tool": "canopy-doctor",
                "repo_root": "C:/work/canopy",
                "verdict": "PASS",
                "summary": "PASS (13 checks, 0 warnings) - environment ready",
                "counts": {"PASS": 13, "WARN": 0, "FAIL": 0},
                "checks": [
                    {"check": "python", "status": "PASS", "detail": "Python 3.14 at C:/Python/python.exe"}
                ],
                "gates": [],
            },
            indent=2,
            sort_keys=True,
        ),
        "preflight.json": json.dumps(
            {
                "schema_version": 1,
                "read_only": True,
                "vm": "Canopy-Test-Plasma6",
                "target": "canopy@127.0.0.1:2223",
                "vm_state": "running",
                "verdict": "READY",
                "exit_code": 0,
                "counts": {"pass": 11, "warn": 0, "fail": 0, "skipped": 0},
                "checks": [{"name": "vm", "status": "PASS", "detail": "running"}],
            },
            indent=2,
            sort_keys=True,
        ),
        "launch.log": (
            "STEP 1/5 guest-reachable host=127.0.0.1 port=2223 user=canopy\n"
            "STEP 2/5 clear-stale-lock path=/home/canopy/.cache/canopy/x.lock\n"
            "LOCK=absent path=/home/canopy/.cache/canopy/x.lock\n"
            "APP_PID=4242\n"
            "READY marker=CANOPY_CLASSIC_WINDOW_READY window=mapped pid=4242\n"
            "FRAME path=/home/canopy/canopy-launch-frame.png sha256="
            + _digest("a")
            + "\n"
            "LAUNCH_OK pid=4242 frame=/home/canopy/canopy-launch-frame.png\n"
            "exit 0\n"
        ),
        "manifest.json": json.dumps(
            {
                "schema": "canopy.classic.acceptance/1",
                "generated_utc": "2026-12-04T10:00:00Z",
                "harness_version": "canopy.classic.acceptance.capture/2",
                "complete": True,
                "exit_code": 0,
                "state_count": CAPTURE_STATES,
                "states": states,
            },
            indent=2,
        ),
        "bundle.json": json.dumps(
            {
                "schema": "canopy.acceptance-bundle/1",
                "verdict": "clean",
                "missing": [],
                "failed": [],
                "unverified": [],
                "coverage": {
                    "parts_expected": 4,
                    "parts_present": 4,
                    "parts_clean": 4,
                    "parts_missing": 0,
                },
                "parts": {},
            },
            indent=2,
            sort_keys=True,
        ),
    }


def _write(document, filename):
    """Write *document* under the gate's own artifact name and return the path."""
    global _SCRATCH
    if _SCRATCH is None:
        _SCRATCH = Path(tempfile.mkdtemp(prefix="canopy-gate-live-"))
        atexit.register(shutil.rmtree, _SCRATCH, ignore_errors=True)
    path = _SCRATCH / filename
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 1. The five gates and the artifact each must name
# ---------------------------------------------------------------------------


class FiveGateContract(unittest.TestCase):
    def test_the_contract_covers_exactly_the_five_record_gates(self):
        self.assertEqual(len(GATES), 5)
        self.assertEqual(set(ARTIFACTS), set(GATES))
        self.assertEqual([ARTIFACTS[name].gate for name in GATES], list(GATES))

    def test_each_gate_names_one_artifact_one_producer_and_one_format(self):
        for name in GATES:
            artifact = ARTIFACTS[name]
            self.assertTrue(artifact.filename, name)
            self.assertIn(artifact.kind, ("json", "text"), name)
            self.assertTrue(artifact.producer.startswith("tools/"), name)
            self.assertTrue(
                (ROOT / artifact.producer).is_file()
                or artifact.producer == "tools/doctor.py",
                "%s names a producer that is neither at this head nor the known"
                " unmerged doctor" % name,
            )

    def test_artifact_filename_suffix_matches_its_format(self):
        for name in GATES:
            artifact = ARTIFACTS[name]
            suffix = Path(artifact.filename).suffix
            expected = ".json" if artifact.kind == "json" else ".log"
            self.assertEqual(suffix, expected, name)

    def test_no_two_gates_claim_the_same_artifact_name(self):
        names = [ARTIFACTS[name].filename for name in GATES]
        self.assertEqual(len(names), len(set(names)))

    def test_each_gate_states_at_least_two_ways_its_artifact_is_invalid(self):
        for name in GATES:
            self.assertGreaterEqual(
                len(ARTIFACTS[name].invalid_when), 2,
                "%s does not say what makes its evidence invalid" % name,
            )

    def test_each_gate_separates_the_pass_exit_from_the_refusal_exits(self):
        for name in GATES:
            artifact = ARTIFACTS[name]
            self.assertTrue(artifact.exit_ok, name)
            self.assertTrue(artifact.exit_refused, name)
            self.assertFalse(
                set(artifact.exit_ok) & set(artifact.exit_refused),
                "%s lists an exit code as both a pass and a refusal" % name,
            )
            self.assertIn(0, artifact.exit_ok, name)

    def test_every_json_artifact_pins_a_positive_verdict_or_refuses_a_bad_one(self):
        for name, artifact in ARTIFACTS.items():
            if artifact.kind != "json":
                continue
            keys = {dotted: expected for dotted, expected in artifact.required}
            if "verdict" not in keys:
                # The capture manifest carries no verdict string; its positive
                # claim is completeness plus a zero exit, pinned to exact values.
                self.assertEqual(keys.get("complete"), True, name)
                self.assertEqual(keys.get("exit_code"), 0, name)
                continue
            self.assertIn("verdict", keys, name)
            if keys["verdict"] is PRESENT:
                # A verdict that cannot be pinned must be refused by a rule of
                # its own; the doctor accepts PASS and WARN but never FAIL.
                self.assertTrue(
                    EXTRA[name]({"verdict": "FAIL"}),
                    "%s accepts any verdict, so a failed run could be cited" % name,
                )
            else:
                self.assertNotEqual(keys["verdict"], "FAIL", name)


    def test_each_json_artifact_pins_the_schema_that_names_its_producer(self):
        self.assertEqual(ARTIFACTS["host_doctor"].required[0], ("tool", "canopy-doctor"))
        self.assertEqual(
            ARTIFACTS["capture"].required[0],
            ("schema", "canopy.classic.acceptance/1"),
        )
        self.assertEqual(
            ARTIFACTS["bundle"].required[0],
            ("schema", "canopy.acceptance-bundle/1"),
        )


# ---------------------------------------------------------------------------
# 2. The producers at this head: what they emit, and what they do not
# ---------------------------------------------------------------------------


class ProducersAtThisHead(unittest.TestCase):
    def setUp(self):
        self.sources = {
            name: (ROOT / ARTIFACTS[name].producer).read_text(encoding="utf-8")
            for name in GATES
            if (ROOT / ARTIFACTS[name].producer).is_file()
        }

    def test_all_five_producers_are_at_this_head(self):
        self.assertEqual(
            sorted(self.sources),
            ["bundle", "capture", "host_doctor", "launch", "vm_preflight"],
        )

    def test_the_doctor_is_named_by_the_record_and_present_at_this_head(self):
        # host_doctor can cite doctor --json here: the tool has landed, so the
        # citable artifact is doctor.json. The saved-table fallback remains for
        # an operator who only captured stdout.
        self.assertTrue((ROOT / "tools" / "doctor.py").exists())
        self.assertEqual(citable_filename("host_doctor"), "doctor.json")

    def test_the_record_names_the_same_producer_for_each_gate(self):
        record_source = (ROOT / "tools" / "qa" / "acceptance_record.py").read_text(
            encoding="utf-8"
        )
        for name in GATES:
            self.assertRegex(
                record_source,
                r"``%s``[^\n]*%s" % (name, re.escape(ARTIFACTS[name].producer)),
                "%s is not tied to %s in the record" % (name, ARTIFACTS[name].producer),
            )

    def test_vm_preflight_has_a_json_flag_and_a_read_only_schema(self):
        source = self.sources["vm_preflight"]
        self.assertIn('parser.add_argument("--json"', source)
        self.assertIn('"schema_version": 1', source)
        self.assertIn('"read_only": True', source)
        self.assertIn('"verdict": report.verdict', source)

    def test_vm_preflight_exits_one_only_on_a_blocked_verdict(self):
        self.assertIn('exit_code=1 if verdict == "BLOCKED" else 0', self.sources["vm_preflight"])

    def test_vm_preflight_json_document_is_citable_without_a_guest(self):
        report = vm_preflight.Report(
            vm="Canopy-Test-Plasma6",
            target="canopy@127.0.0.1:2223",
            vm_state="running",
            checks=(vm_preflight.Check("vm", "PASS", "registered, state=running"),),
            verdict="READY",
            exit_code=0,
        )
        document = vm_preflight.report_as_dict(report)
        self.assertEqual(document["schema_version"], 1)
        self.assertIs(document["read_only"], True)
        self.assertEqual(document["verdict"], "READY")
        self.assertEqual(document["exit_code"], 0)
        self.assertEqual(document["checks"][0]["status"], "PASS")
        self.assertEqual(
            evidence_problems("vm_preflight", _write(document, "preflight.json")), []
        )

    def test_vm_preflight_prose_report_opens_and_closes_with_a_marker(self):
        report = vm_preflight.Report(
            vm="Canopy-Test-Plasma6",
            target="canopy@127.0.0.1:2223",
            vm_state="running",
            checks=(vm_preflight.Check("vm", "PASS", "registered, state=running"),),
            verdict="READY",
            exit_code=0,
        )
        lines = vm_preflight.format_report(report)
        self.assertTrue(lines[0].startswith("VM PREFLIGHT (read-only)"))
        self.assertTrue(any(line.startswith("VERDICT") for line in lines))

    def test_guest_launch_prints_prose_only_and_has_no_json_flag(self):
        source = self.sources["launch"]
        self.assertNotIn("--json", source)
        self.assertIn("LAUNCH_OK pid=%s", source)
        self.assertIn("STEP 1/5 guest-reachable", source)
        self.assertIn("FRAME path=%s sha256=%s", source)

    def test_guest_launch_declares_every_refusal_exit_this_contract_names(self):
        source = self.sources["launch"]
        for code in ARTIFACTS["launch"].exit_refused:
            self.assertRegex(
                source, r"(?m)^\s*exit %d\b" % code,
                "guest_launch.sh has no documented 'exit %d'" % code,
            )

    def test_guest_launch_waits_on_the_marker_the_bundle_parses(self):
        self.assertIn("READY_MARKER=CANOPY_CLASSIC_WINDOW_READY", self.sources["launch"])
        self.assertEqual(acceptance_bundle.MARKER, "CANOPY_CLASSIC_WINDOW_READY")
        self.assertIn("READY marker=", self.sources["launch"])

    def test_capture_writes_a_manifest_that_names_its_schema_and_completeness(self):
        source = self.sources["capture"]
        self.assertIn('"schema": "canopy.classic.acceptance/1"', source)
        self.assertIn('"complete": %s', source)
        self.assertIn('"state_count": %s', source)
        self.assertIn('"screenshot_sha256"', source)

    def test_capture_writes_the_manifest_filename_the_bundle_reads(self):
        self.assertIn('"$OUT_DIR/manifest.json"', self.sources["capture"])
        self.assertIn('manifest = directory / "manifest.json"', self.sources["bundle"])

    def test_capture_drives_exactly_the_states_the_contract_requires(self):
        rows = re.findall(r'(?m)^"0\d-[a-z-]+\|', self.sources["capture"])
        self.assertEqual(len(rows), CAPTURE_STATES)
        self.assertEqual(ARTIFACTS["capture"].required[3], ("state_count", CAPTURE_STATES))

    def test_capture_has_a_host_only_verify_mode_that_refuses_a_bad_manifest(self):
        source = self.sources["capture"]
        self.assertIn("--verify", source)
        self.assertIn("verify: OK manifest=", source)
        self.assertIn("verify: FAILED manifest=", source)
        self.assertIn("exit 2", source)

    def test_bundle_writes_json_from_a_flag_and_carries_its_own_schema(self):
        self.assertEqual(acceptance_bundle.SCHEMA, "canopy.acceptance-bundle/1")
        self.assertIn('parser.add_argument("--json"', self.sources["bundle"])
        self.assertEqual(
            acceptance_bundle.PART_NAMES,
            ("capture_manifest", "startup_log", "visual_pair", "build_sha"),
        )

    def test_bundle_with_no_inputs_is_incomplete_and_cannot_be_cited_as_passed(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = acceptance_bundle.main([])
        self.assertEqual(code, 3)
        document = json.loads(out.getvalue())
        self.assertEqual(document["verdict"], "incomplete")
        self.assertEqual(sorted(document["missing"]), sorted(acceptance_bundle.PART_NAMES))
        self.assertTrue(evidence_problems("bundle", _write(document, "bundle.json")))


# ---------------------------------------------------------------------------
# 3. The record's own rules, and the marker rule layered on top
# ---------------------------------------------------------------------------


class RecordRuleAgreement(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="canopy-gate-ev-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def save(self, name, content):
        path = self.tmp / name
        path.write_text(content if isinstance(content, str) else json.dumps(content),
                        encoding="utf-8")
        return name

    def record(self, gates=None, **overrides):
        if gates is None:
            gates = [
                {"name": name, "outcome": "not-run", "evidence": None} for name in GATES
            ]
        document = {
            "schema": acceptance_record.SCHEMA,
            "host_sha": SHA,
            "built_from": "cmake --build build --target canopy-classic",
            "installed_from": [979, 987],
            "guest": {
                "name": "Canopy-Test-Plasma6",
                "resolution": "1920x1080",
                "os": "Ubuntu 26.04 LTS, Plasma 6.6.7, X11",
            },
            "window_seconds": 1800,
            "gates": gates,
            "not_observed": ["owner visual approval"],
        }
        document.update(overrides)
        return document

    def only(self, name, **gate):
        return [dict({"name": name}, **gate)] + [
            {"name": other, "outcome": "not-run"} for other in GATES if other != name
        ]

    def test_a_passed_gate_without_a_path_is_refused_by_the_record(self):
        document = self.record(gates=self.only("vm_preflight", outcome="passed"))
        errors = acceptance_record.validate_record(document, self.tmp)
        self.assertTrue(any("no evidence path" in error for error in errors), errors)

    def test_a_passed_gate_naming_an_absent_file_is_refused(self):
        document = self.record(gates=self.only(
            "vm_preflight", outcome="passed", evidence="gone.json"))
        errors = acceptance_record.validate_record(document, self.tmp)
        self.assertTrue(any("does not exist" in error for error in errors), errors)

    def test_a_passed_gate_naming_a_directory_is_refused(self):
        (self.tmp / "dir.json").mkdir()
        document = self.record(gates=self.only(
            "capture", outcome="passed", evidence="dir.json"))
        errors = acceptance_record.validate_record(document, self.tmp)
        self.assertTrue(any("not a regular file" in error for error in errors), errors)

    def test_a_gate_passed_and_listed_in_not_observed_is_refused(self):
        self.save("preflight.json", honest_artifacts()["preflight.json"])
        document = self.record(
            gates=self.only("vm_preflight", outcome="passed", evidence="preflight.json"),
            not_observed=["vm_preflight"],
        )
        errors = acceptance_record.validate_record(document, self.tmp)
        self.assertTrue(any("not_observed" in error for error in errors), errors)

    def test_the_five_honest_artifacts_satisfy_the_whole_contract(self):
        artifacts = honest_artifacts()
        for name, content in artifacts.items():
            self.save(name, content)
        gates = [
            {"name": name, "outcome": "passed", "evidence": citable_filename(name)}
            for name in GATES
        ]
        document = self.record(gates=gates)
        self.assertEqual(acceptance_record.validate_record(document, self.tmp), [])
        self.assertEqual(record_problems(document, self.tmp), [])

    def test_a_record_with_all_five_gates_not_run_is_valid_and_cites_nothing(self):
        document = self.record()
        self.assertEqual(acceptance_record.validate_record(document, self.tmp), [])
        self.assertEqual(record_problems(document, self.tmp), [])
        self.assertTrue(all(gate["evidence"] is None for gate in document["gates"]))

    def test_the_record_alone_accepts_a_markerless_file_the_contract_refuses(self):
        # The gap this contract closes: existence is not evidence.
        self.save("preflight.json", {"ok": True})
        document = self.record(gates=self.only(
            "vm_preflight", outcome="passed", evidence="preflight.json"))
        self.assertEqual(acceptance_record.validate_record(document, self.tmp), [])
        problems = record_problems(document, self.tmp)
        self.assertTrue(problems)
        self.assertIn("schema_version", " ".join(problems))

    def test_the_write_cli_stores_a_markerless_citation_that_this_contract_refuses(self):
        self.save("preflight.json", {"ok": True})
        target = self.tmp / "record.json"
        argv = [
            "--write", str(target),
            "--host-sha", SHA,
            "--built-from", "cmake --build build --target canopy-classic",
            "--pull", "979",
            "--guest-name", "Canopy-Test-Plasma6",
            "--guest-resolution", "1920x1080",
            "--guest-os", "Ubuntu 26.04 LTS, Plasma 6.6.7, X11",
            "--window-seconds", "1800",
            "--gate", "host_doctor=not-run",
            "--gate", "vm_preflight=passed:preflight.json",
            "--gate", "launch=not-run",
            "--gate", "capture=not-run",
            "--gate", "bundle=not-run",
        ]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = acceptance_record.main(argv)
        self.assertEqual(code, 0, err.getvalue())
        written = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(acceptance_record.validate_record(written, self.tmp), [])
        self.assertTrue(record_problems(written, self.tmp))


# ---------------------------------------------------------------------------
# 4. Refusal paths: an artifact that lacks its marker is not evidence
# ---------------------------------------------------------------------------


class RefusedArtifacts(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="canopy-gate-refuse-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def save(self, name, content):
        path = self.tmp / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_a_prose_preflight_saved_under_a_json_name_is_refused(self):
        path = self.save(
            "preflight.json",
            "VM PREFLIGHT (read-only)  VM=Canopy-Test-Plasma6  target=canopy@127.0.0.1:2223\n"
            "PASS    vm            registered, state=running\n"
            "VERDICT READY         pass=1 warn=0 fail=0 skipped=0\n",
        )
        problems = evidence_problems("vm_preflight", path)
        self.assertEqual(len(problems), 1)
        self.assertIn("is not JSON", problems[0])

    def test_a_blocked_preflight_is_not_a_pass(self):
        document = json.loads(honest_artifacts()["preflight.json"])
        document["verdict"] = "BLOCKED"
        document["exit_code"] = 1
        path = self.save("preflight.json", json.dumps(document))
        problems = evidence_problems("vm_preflight", path)
        self.assertTrue(any("verdict" in problem for problem in problems), problems)
        self.assertIn(1, ARTIFACTS["vm_preflight"].exit_refused)

    def test_a_preflight_with_warnings_is_not_a_pass(self):
        document = json.loads(honest_artifacts()["preflight.json"])
        document["verdict"] = "WARNINGS"
        path = self.save("preflight.json", json.dumps(document))
        problems = evidence_problems("vm_preflight", path)
        self.assertTrue(any("WARNINGS" in problem for problem in problems), problems)

    def test_an_incomplete_capture_manifest_is_refused(self):
        document = json.loads(honest_artifacts()["manifest.json"])
        document["complete"] = False
        document["state_count"] = 3
        document["states"] = document["states"][:3]
        path = self.save("manifest.json", json.dumps(document))
        problems = evidence_problems("capture", path)
        self.assertTrue(any("complete" in problem for problem in problems), problems)

    def test_a_capture_manifest_whose_state_count_lies_is_refused(self):
        document = json.loads(honest_artifacts()["manifest.json"])
        document["state_count"] = CAPTURE_STATES + 1
        path = self.save("manifest.json", json.dumps(document))
        problems = evidence_problems("capture", path)
        self.assertTrue(any("state_count" in problem for problem in problems), problems)

    def test_a_capture_state_without_a_digest_is_refused(self):
        document = json.loads(honest_artifacts()["manifest.json"])
        document["states"][4]["screenshot_sha256"] = ""
        path = self.save("manifest.json", json.dumps(document))
        problems = evidence_problems("capture", path)
        self.assertTrue(
            any("screenshot_sha256" in problem for problem in problems), problems
        )

    def test_a_launch_log_that_timed_out_is_refused(self):
        path = self.save(
            "launch.log",
            "STEP 1/5 guest-reachable host=127.0.0.1 port=2223 user=canopy\n"
            "STEP 4/5 wait-ready marker=CANOPY_CLASSIC_WINDOW_READY timeout=45s\n"
            "TIMEOUT reason=ready_not_seen marker=CANOPY_CLASSIC_WINDOW_READY"
            " timeout=45s window_mapped=0 pid=4242\n"
            "exit 5\n",
        )
        problems = evidence_problems("launch", path)
        self.assertTrue(any("LAUNCH_OK pid=" in problem for problem in problems), problems)
        self.assertTrue(any("FRAME path=" in problem for problem in problems), problems)

    def test_a_launch_log_without_its_exit_status_is_refused(self):
        honest = honest_artifacts()["launch.log"].replace("exit 0\n", "")
        path = self.save("launch.log", honest)
        problems = evidence_problems("launch", path)
        self.assertEqual(len(problems), 1)
        self.assertIn("exit 0", problems[0])

    def test_an_incomplete_bundle_is_refused(self):
        document = json.loads(honest_artifacts()["bundle.json"])
        document["verdict"] = "incomplete"
        document["missing"] = ["startup_log"]
        path = self.save("bundle.json", json.dumps(document))
        problems = evidence_problems("bundle", path)
        self.assertTrue(any("verdict" in problem for problem in problems), problems)

    def test_a_bundle_that_claims_clean_while_naming_a_missing_part_is_refused(self):
        document = json.loads(honest_artifacts()["bundle.json"])
        document["missing"] = ["visual_pair"]
        document["coverage"]["parts_present"] = 3
        path = self.save("bundle.json", json.dumps(document))
        problems = evidence_problems("bundle", path)
        self.assertTrue(any("missing" in problem for problem in problems), problems)
        self.assertTrue(any("parts present" in problem for problem in problems), problems)

    def test_a_doctor_json_that_says_fail_is_refused(self):
        document = {
            "tool": "canopy-doctor",
            "verdict": "FAIL",
            "counts": {"PASS": 10, "WARN": 0, "FAIL": 1},
            "checks": [{"check": "cmake", "status": "FAIL", "detail": "not found"}],
        }
        path = self.save("doctor.json", json.dumps(document))
        problems = evidence_problems("host_doctor", path)
        self.assertEqual(len(problems), 1)
        self.assertIn("FAIL", problems[0])

    def test_a_doctor_table_without_a_verdict_line_is_refused(self):
        path = self.save(
            "doctor.log",
            "Canopy doctor - 13 checks - C:/work/canopy\n"
            "CHECK    STAT  DETAIL\n"
            "python   PASS  Python 3.14\n"
            "exit 0\n",
        )
        problems = evidence_problems("host_doctor", path)
        self.assertEqual(len(problems), 1)
        self.assertIn("VERDICT:", problems[0])

    def test_an_empty_file_is_refused_for_every_gate(self):
        path = self.save("empty.json", "")
        for name in GATES:
            self.assertTrue(evidence_problems(name, path), name)

    def test_an_absent_file_is_refused_for_every_gate(self):
        missing = self.tmp / "never-written.json"
        for name in GATES:
            problems = evidence_problems(name, missing)
            self.assertTrue(any("does not exist" in problem for problem in problems), name)

    def test_a_renamed_artifact_is_refused_even_when_its_content_is_right(self):
        path = self.save("capture-notes.json", honest_artifacts()["manifest.json"])
        problems = evidence_problems("capture", path)
        self.assertEqual(len(problems), 1)
        self.assertIn("manifest.json", problems[0])


if __name__ == "__main__":
    unittest.main()
