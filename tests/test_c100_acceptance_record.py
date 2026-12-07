"""Contract tests for tools/qa/acceptance_record.py.

Every fixture is synthetic and lives under a temporary directory. No guest,
VM, Qt binary, network or real capture is touched. The tests pin the property
that matters: a record cannot claim a gate passed without evidence that exists,
cannot omit or duplicate a gate, and cannot call a gate passed while its own
``not_observed`` list says it was not seen. A record where every gate is
``not-run`` is valid and is distinguishable from no record at all.

Run: python -m unittest tests.test_c100_acceptance_record -v
"""
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.qa import acceptance_record as record

# A host head recorded in a synthetic record. It names no file and pins
# nothing: the name deliberately avoids the *_SHA / SHA256 shape the pin
# inventory reads as a pin table.
HOST_HEAD = "0cd706fcef8a936d44538da3b0217d2f2c582b9c"
GATES = record.GATE_NAMES
_MISSING = object()


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = record.main(argv)
    return code, out.getvalue(), err.getvalue()


class RecordFixture(unittest.TestCase):
    """Temporary evidence files and small builders shared by the cases."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="canopy-record-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def path(self, name):
        return Path(self.tmp) / name

    def evidence(self, name="doctor.json", content=b'{"ok": true}\n'):
        path = self.path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return name

    def gate(self, name, outcome="passed", evidence=_MISSING):
        if evidence is _MISSING:
            evidence = self.evidence("evidence-%s.json" % name) if outcome == "passed" else None
        return {"name": name, "outcome": outcome, "evidence": evidence}

    def make_record(self, **overrides):
        gates = overrides.pop("gates", None)
        if gates is None:
            gates = [self.gate(name) for name in GATES]
        payload = {
            "schema": record.SCHEMA,
            "host_sha": HOST_HEAD,
            "installed_from": [889, 907],
            "guest": {
                "name": "Canopy-Test-Plasma6",
                "resolution": "1920x1080",
                "os": "Ubuntu 26.04 LTS, Plasma 6.6.7, X11",
            },
            "window_seconds": 1800,
            "gates": gates,
            "not_observed": ["owner visual approval"],
        }
        payload.update(overrides)
        return payload

    def write_json(self, payload, name="record.json"):
        path = self.path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def verify(self, payload_or_path):
        if isinstance(payload_or_path, dict):
            path = self.write_json(payload_or_path)
        else:
            path = Path(payload_or_path)
        return run_cli(["--verify", str(path)])

    def write_argv(self, path, *, gates=None, sha=HOST_HEAD, window=1800,
                   pulls=(889, 907), guest_name="Canopy-Test-Plasma6",
                   resolution="1920x1080", guest_os="Ubuntu 26.04 LTS",
                   not_observed=("owner visual approval",), force=False):
        if gates is None:
            parent = Path(path).parent
            parent.mkdir(parents=True, exist_ok=True)
            gates = []
            for name in GATES:
                evidence_path = parent / ("evidence-%s.json" % name)
                evidence_path.write_text('{"ok": true}\n', encoding="utf-8")
                gates.append("%s=passed:%s" % (name, evidence_path.name))
        argv = [
            "--write", str(path),
            "--host-sha", sha,
            "--guest-name", guest_name,
            "--guest-resolution", resolution,
            "--guest-os", guest_os,
            "--window-seconds", str(window),
        ]
        for pull in pulls:
            argv.extend(["--pull", str(pull)])
        for gate in gates:
            argv.extend(["--gate", gate])
        for claim in not_observed:
            argv.extend(["--not-observed", claim])
        if force:
            argv.append("--force")
        return argv


class ValidRecords(RecordFixture):
    def test_valid_complete_record_verifies(self):
        code, out, err = self.verify(self.make_record())
        self.assertEqual(code, 0, err)
        self.assertIn("passed=5", out)
        self.assertIn("failed=0", out)
        self.assertIn("not-run=0", out)
        self.assertNotIn("INVALID", err)

    def test_valid_all_not_run_record_verifies(self):
        record_data = self.make_record(
            gates=[self.gate(name, outcome="not-run") for name in GATES],
        )
        code, out, err = self.verify(record_data)
        self.assertEqual(code, 0, err)
        self.assertIn("passed=0", out)
        self.assertIn("not-run=5", out)
        self.assertIn("did not happen", out)

    def test_all_not_run_is_distinguishable_from_no_record(self):
        missing = self.path("not-written.json")
        code, _, err = run_cli(["--verify", str(missing)])
        self.assertEqual(code, 2)
        self.assertIn("cannot read record", err)

        written = self.path("all-not-run.json")
        argv = self.write_argv(
            written,
            gates=["%s=not-run" % name for name in GATES],
        )
        code, out, err = run_cli(argv)
        self.assertEqual(code, 0, err)
        self.assertTrue(written.is_file())
        code, out, err = run_cli(["--verify", str(written)])
        self.assertEqual(code, 0, err)
        self.assertIn("not-run=5", out)

    def test_failed_gate_without_evidence_is_an_honest_record(self):
        record_data = self.make_record(
            gates=[
                self.gate("host_doctor"),
                self.gate("vm_preflight"),
                self.gate("launch", outcome="failed", evidence=None),
                self.gate("capture", outcome="not-run", evidence=None),
                self.gate("bundle", outcome="not-run", evidence=None),
            ],
        )
        code, out, err = self.verify(record_data)
        self.assertEqual(code, 0, err)
        self.assertIn("failed=1", out)
        self.assertIn("not-run=2", out)

    def test_absolute_evidence_path_verifies(self):
        absolute = str(self.path("absolute-doctor.json"))
        Path(absolute).write_text("{}", encoding="utf-8")
        gates = [self.gate(name) for name in GATES]
        gates[0] = self.gate("host_doctor", evidence=absolute)
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 0, err)

    def test_evidence_is_resolved_against_the_record_directory(self):
        nested = self.path("run-01")
        (nested / "evidence").mkdir(parents=True)
        (nested / "evidence" / "doctor.json").write_text("{}", encoding="utf-8")
        record_path = nested / "record.json"
        gates = [self.gate(name, outcome="not-run") for name in GATES]
        gates[0] = {
            "name": "host_doctor",
            "outcome": "passed",
            "evidence": "evidence/doctor.json",
        }
        record_path.write_text(json.dumps(self.make_record(gates=gates)), encoding="utf-8")
        code, _, err = run_cli(["--verify", str(record_path)])
        self.assertEqual(code, 0, err)


class EvidenceRefusals(RecordFixture):
    def test_passed_gate_without_evidence_path_is_refused(self):
        gates = [self.gate(name) for name in GATES]
        gates[0] = {"name": "host_doctor", "outcome": "passed"}
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 1)
        self.assertIn("gate 'host_doctor' claims passed but has no evidence path", err)

    def test_passed_gate_with_empty_evidence_is_refused(self):
        gates = [self.gate(name) for name in GATES]
        gates[0] = {"name": "host_doctor", "outcome": "passed", "evidence": ""}
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 1)
        self.assertIn("claims passed but has no evidence path", err)
        self.assertIn("host_doctor", err)

    def test_passed_gate_with_missing_file_is_refused(self):
        gates = [self.gate(name) for name in GATES]
        gates[2] = {
            "name": "launch",
            "outcome": "passed",
            "evidence": "never-produced.log",
        }
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 1)
        self.assertIn("gate 'launch' claims passed but evidence", err)
        self.assertIn("does not exist", err)

    def test_passed_gate_with_directory_evidence_is_refused(self):
        self.path("manifest-dir").mkdir()
        gates = [self.gate(name) for name in GATES]
        gates[3] = {
            "name": "capture",
            "outcome": "passed",
            "evidence": "manifest-dir",
        }
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 1)
        self.assertIn("gate 'capture' claims passed but evidence", err)
        self.assertIn("not a regular file", err)

    def test_passing_gate_also_in_not_observed_is_refused(self):
        record_data = self.make_record(not_observed=["capture"])
        code, _, err = self.verify(record_data)
        self.assertEqual(code, 1)
        self.assertIn("gate 'capture' claims passed", err)
        self.assertIn("also listed in not_observed", err)


class GateShapeRefusals(RecordFixture):
    def test_missing_gate_is_refused(self):
        gates = [self.gate(name) for name in GATES if name != "bundle"]
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 1)
        self.assertIn("gate 'bundle' is missing", err)
        self.assertIn("all five gates must be reported", err)

    def test_duplicate_gate_is_refused(self):
        gates = [self.gate(name) for name in GATES]
        gates.append(self.gate("capture"))
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 1)
        self.assertIn("gate 'capture' appears 2 times", err)
        self.assertIn("each gate is reported once", err)

    def test_unknown_gate_is_refused(self):
        gates = [self.gate(name) for name in GATES]
        gates.append({"name": "visual_gate", "outcome": "not-run"})
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 1)
        self.assertIn("gate 'visual_gate' is not one of the five gates", err)

    def test_invalid_outcome_is_refused(self):
        gates = [self.gate(name) for name in GATES]
        gates[0] = self.gate("host_doctor", outcome="pass")
        code, _, err = self.verify(self.make_record(gates=gates))
        self.assertEqual(code, 1)
        self.assertIn("gate 'host_doctor' outcome 'pass'", err)
        self.assertIn("not passed, failed or not-run", err)

    def test_gates_must_be_a_list(self):
        code, _, err = self.verify(self.make_record(gates={}))
        self.assertEqual(code, 1)
        self.assertIn("gates must be a list", err)


class IdentityAndWindowRefusals(RecordFixture):
    def test_short_sha_is_refused(self):
        code, _, err = self.verify(self.make_record(host_sha="a" * 39))
        self.assertEqual(code, 1)
        self.assertIn("host_sha", err)
        self.assertIn("is not 40 hex characters", err)

    def test_non_hex_sha_is_refused(self):
        code, _, err = self.verify(self.make_record(host_sha="g" * 40))
        self.assertEqual(code, 1)
        self.assertIn("is not 40 hex characters", err)

    def test_zero_window_is_refused(self):
        code, _, err = self.verify(self.make_record(window_seconds=0))
        self.assertEqual(code, 1)
        self.assertIn("observation window is zero seconds", err)
        self.assertIn("observes nothing", err)

    def test_negative_window_is_refused(self):
        code, _, err = self.verify(self.make_record(window_seconds=-1))
        self.assertEqual(code, 1)
        self.assertIn("window_seconds -1 is negative", err)

    def test_bool_window_is_refused(self):
        code, _, err = self.verify(self.make_record(window_seconds=True))
        self.assertEqual(code, 1)
        self.assertIn("window_seconds True is not an integer", err)

    def test_wrong_schema_is_refused(self):
        code, _, err = self.verify(
            self.make_record(schema="canopy.acceptance-record/2")
        )
        self.assertEqual(code, 1)
        self.assertIn("schema", err)
        self.assertIn("canopy.acceptance-record/1", err)

    def test_guest_missing_field_is_refused(self):
        code, _, err = self.verify(
            self.make_record(
                guest={"name": "Canopy-Test-Plasma6", "resolution": "1920x1080"}
            )
        )
        self.assertEqual(code, 1)
        self.assertIn("guest.os is missing or empty", err)

    def test_guest_resolution_must_be_width_by_height(self):
        code, _, err = self.verify(
            self.make_record(
                guest={
                    "name": "Canopy-Test-Plasma6",
                    "resolution": "large",
                    "os": "Ubuntu 26.04 LTS",
                }
            )
        )
        self.assertEqual(code, 1)
        self.assertIn("guest.resolution 'large' is not WIDTHxHEIGHT", err)

    def test_installed_from_must_be_a_list(self):
        code, _, err = self.verify(self.make_record(installed_from="889"))
        self.assertEqual(code, 1)
        self.assertIn("installed_from must be a list", err)

    def test_installed_from_rejects_a_non_integer_pull(self):
        code, _, err = self.verify(self.make_record(installed_from=[889, "907"]))
        self.assertEqual(code, 1)
        self.assertIn("installed_from entry 1 ('907')", err)
        self.assertIn("not a positive integer", err)

    def test_installed_from_rejects_a_duplicate_pull(self):
        code, _, err = self.verify(self.make_record(installed_from=[889, 889]))
        self.assertEqual(code, 1)
        self.assertIn("PR #889 more than once", err)

    def test_not_observed_must_be_a_list(self):
        code, _, err = self.verify(
            self.make_record(not_observed="owner visual approval")
        )
        self.assertEqual(code, 1)
        self.assertIn("not_observed must be a list", err)

    def test_not_observed_rejects_duplicates(self):
        code, _, err = self.verify(
            self.make_record(not_observed=["owner approval", "owner approval"])
        )
        self.assertEqual(code, 1)
        self.assertIn("not_observed names 'owner approval' more than once", err)


class VerifyCli(RecordFixture):
    def test_verify_reports_every_lie_not_just_the_first(self):
        gates = [self.gate(name) for name in GATES if name != "bundle"]
        gates.append(self.gate("capture"))
        record_data = self.make_record(
            gates=gates,
            host_sha="short",
            window_seconds=0,
        )
        code, _, err = self.verify(record_data)
        self.assertEqual(code, 1)
        self.assertIn("host_sha", err)
        self.assertIn("observation window is zero seconds", err)
        self.assertIn("gate 'bundle' is missing", err)
        self.assertIn("gate 'capture' appears 2 times", err)

    def test_verify_missing_record_exits_2(self):
        code, _, err = run_cli(["--verify", str(self.path("absent.json"))])
        self.assertEqual(code, 2)
        self.assertIn("cannot read record", err)

    def test_verify_invalid_json_exits_2(self):
        path = self.path("broken.json")
        path.write_text("{not json", encoding="utf-8")
        code, _, err = run_cli(["--verify", str(path)])
        self.assertEqual(code, 2)
        self.assertIn("is not valid JSON", err)

    def test_no_action_is_a_usage_error(self):
        code, _, err = run_cli([])
        self.assertEqual(code, 2)
        self.assertIn("--verify RECORD or --write RECORD is required", err)


class WriteCli(RecordFixture):
    def test_write_valid_complete_record(self):
        path = self.path("out/record.json")
        argv = self.write_argv(path)
        code, out, err = run_cli(argv)
        self.assertEqual(code, 0, err)
        self.assertTrue(path.is_file())
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema"], record.SCHEMA)
        self.assertEqual(payload["host_sha"], HOST_HEAD)
        self.assertEqual(payload["installed_from"], [889, 907])
        self.assertEqual([gate["name"] for gate in payload["gates"]], list(GATES))
        self.assertIn("passed=5", out)

        code, out, err = run_cli(["--verify", str(path)])
        self.assertEqual(code, 0, err)
        self.assertIn("passed=5", out)

    def test_write_all_not_run_record(self):
        path = self.path("run-that-did-not-happen.json")
        argv = self.write_argv(
            path,
            gates=["%s=not-run" % name for name in GATES],
        )
        code, _, err = run_cli(argv)
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(["--verify", str(path)])
        self.assertEqual(code, 0, err)
        self.assertIn("not-run=5", out)
        self.assertIn("did not happen", out)

    def test_write_refuses_incomplete_record_and_creates_no_file(self):
        path = self.path("refused.json")
        argv = self.write_argv(
            path,
            gates=["host_doctor=passed:%s" % self.evidence("doctor.json")],
        )
        code, _, err = run_cli(argv)
        self.assertEqual(code, 1)
        self.assertFalse(path.exists())
        self.assertIn("REFUSED", err)
        self.assertIn("gate 'vm_preflight' is missing", err)
        self.assertIn("record not written", err)

    def test_write_refuses_passed_gate_without_existing_evidence(self):
        path = self.path("refused-evidence.json")
        argv = self.write_argv(
            path,
            gates=["%s=passed:%s" % (name, self.evidence("e-%s.json" % name)) for name in GATES],
        )
        argv = [
            item.replace("capture=passed:e-capture.json", "capture=passed:gone.png")
            for item in argv
        ]
        code, _, err = run_cli(argv)
        self.assertEqual(code, 1)
        self.assertFalse(path.exists())
        self.assertIn("gate 'capture' claims passed but evidence 'gone.png' does not exist", err)

    def test_write_resolves_evidence_relative_to_record_directory(self):
        nested = self.path("run-02")
        (nested / "evidence").mkdir(parents=True)
        (nested / "evidence" / "doctor.json").write_text("{}", encoding="utf-8")
        gates = ["host_doctor=passed:evidence/doctor.json"]
        for name in GATES[1:]:
            gates.append("%s=not-run" % name)
        code, _, err = run_cli(self.write_argv(nested / "record.json", gates=gates))
        self.assertEqual(code, 0, err)
        code, _, err = run_cli(["--verify", str(nested / "record.json")])
        self.assertEqual(code, 0, err)

    def test_write_refuses_overwrite_without_force(self):
        path = self.path("durable.json")
        code, _, err = run_cli(self.write_argv(path))
        self.assertEqual(code, 0, err)
        original = path.read_bytes()
        code, _, err = run_cli(self.write_argv(path))
        self.assertEqual(code, 2)
        self.assertIn("record already exists", err)
        self.assertEqual(path.read_bytes(), original)

    def test_write_force_replaces_existing_record(self):
        path = self.path("replaceable.json")
        code, _, _ = run_cli(self.write_argv(path))
        self.assertEqual(code, 0)
        argv = self.write_argv(
            path,
            gates=["%s=not-run" % name for name in GATES],
            force=True,
        )
        code, _, err = run_cli(argv)
        self.assertEqual(code, 0, err)
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(all(gate["outcome"] == "not-run" for gate in payload["gates"]))

    def test_write_refuses_malformed_gate_spec(self):
        path = self.path("bad-gate.json")
        code, _, err = run_cli(self.write_argv(path, gates=["host_doctor"]))
        self.assertEqual(code, 2)
        self.assertIn("expected NAME=OUTCOME[:EVIDENCE]", err)
        self.assertFalse(path.exists())

    def test_write_refuses_gate_with_empty_outcome(self):
        path = self.path("empty-outcome.json")
        code, _, err = run_cli(self.write_argv(path, gates=["host_doctor="]))
        self.assertEqual(code, 2)
        self.assertIn("outcome is empty", err)
        self.assertFalse(path.exists())

    def test_write_pr_list_is_explicit(self):
        path = self.path("no-prs.json")
        argv = self.write_argv(
            path,
            gates=["%s=not-run" % name for name in GATES],
            pulls=(),
        )
        code, _, err = run_cli(argv)
        self.assertEqual(code, 0, err)
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(payload["installed_from"], [])


if __name__ == "__main__":
    unittest.main()
