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
        self.tmp = tempfile.mkdtemp(prefix="canopy-record-"); self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def path(self, name):
        return Path(self.tmp) / name

    def evidence(self, name="doctor.json", content=b'{"ok": true}\n'):
        path = self.path(name); path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content); return name

    def gate(self, name, outcome="passed", evidence=_MISSING):
        ev = (self.evidence("evidence-%s.json" % name) if outcome == "passed" else None) if evidence is _MISSING else evidence
        return {"name": name, "outcome": outcome, "evidence": ev}

    def make_record(self, **overrides):
        gates = overrides.pop("gates", None)
        gates = [self.gate(n) for n in GATES] if gates is None else gates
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
        payload.update(overrides); return payload

    def write_json(self, payload, name="record.json"):
        path = self.path(name); path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8"); return path

    def verify(self, payload_or_path):
        path = self.write_json(payload_or_path) if isinstance(payload_or_path, dict) else Path(payload_or_path)
        return run_cli(["--verify", str(path)])

    def write_argv(self, path, *, gates=None, sha=HOST_HEAD, window=1800,
                   pulls=(889, 907), guest_name="Canopy-Test-Plasma6",
                   resolution="1920x1080", guest_os="Ubuntu 26.04 LTS",
                   not_observed=("owner visual approval",), force=False):
        if gates is None:
            parent = Path(path).parent; parent.mkdir(parents=True, exist_ok=True)
            gates = ["%s=passed:evidence-%s.json" % (n, n) for n in GATES]
            for n in GATES:
                (parent / ("evidence-%s.json" % n)).write_text('{"ok": true}\n', encoding="utf-8")
        argv = ["--write", str(path), "--host-sha", sha, "--guest-name", guest_name,
                "--guest-resolution", resolution, "--guest-os", guest_os,
                "--window-seconds", str(window)]
        for pull in pulls:
            argv.extend(["--pull", str(pull)])
        for gate in gates:
            argv.extend(["--gate", gate])
        for claim in not_observed:
            argv.extend(["--not-observed", claim])
        if force:
            argv.append("--force")
        return argv

    def assert_refused(self, payload, *needles):
        code, out, err = self.verify(payload); self.assertEqual(code, 1, err)
        for needle in needles:
            self.assertIn(needle, err)


    def assert_ok(self, result, *needles):
        code, out, err = result; self.assertEqual(code, 0, err)
        for needle in needles:
            self.assertIn(needle, out)

    def assert_ok_code(self, result):
        code, out, err = result; self.assertEqual(code, 0, err)

    def write_and_verify(self, path, argv):
        self.assert_ok_code(run_cli(argv))
        code, out, err = run_cli(["--verify", str(path)]); self.assertEqual(code, 0, err)
        return out

    def assert_written_refused(self, path, code, err, *needles):
        self.assertFalse(path.exists())
        for needle in needles:
            self.assertIn(needle, err)

    def assert_exit2(self, result, *needles):
        code, out, err = result; self.assertEqual(code, 2)
        for needle in needles:
            self.assertIn(needle, err)

    def read_payload(self, path):
        return json.loads(path.read_text(encoding="utf-8"))


class ValidRecords(RecordFixture):
    def test_valid_complete_record_verifies(self):
        code, out, err = self.verify(self.make_record())
        self.assert_ok((code, out, err), "passed=5", "failed=0", "not-run=0"); self.assertNotIn("INVALID", err)

    def test_valid_all_not_run_record_verifies(self):
        self.assert_ok(self.verify(self.make_record(gates=[self.gate(n, outcome="not-run") for n in GATES])), "passed=0", "not-run=5", "did not happen")

    def test_all_not_run_is_distinguishable_from_no_record(self):
        missing = self.path("not-written.json"); self.assert_exit2(run_cli(["--verify", str(missing)]), "cannot read record")

        written = self.path("all-not-run.json")
        out = self.write_and_verify(written, self.write_argv(written, gates=["%s=not-run" % n for n in GATES]))
        self.assertTrue(written.is_file()); self.assertIn("not-run=5", out)

    def test_failed_gate_without_evidence_is_an_honest_record(self):
        gates = [self.gate("host_doctor"), self.gate("vm_preflight"), self.gate("launch", outcome="failed", evidence=None), self.gate("capture", outcome="not-run", evidence=None), self.gate("bundle", outcome="not-run", evidence=None)]; self.assert_ok(self.verify(self.make_record(gates=gates)), "failed=1", "not-run=2")

    def test_absolute_evidence_path_verifies(self):
        absolute = str(self.path("absolute-doctor.json")); Path(absolute).write_text("{}", encoding="utf-8")
        gates = [self.gate("host_doctor", evidence=absolute)] + [self.gate(n) for n in GATES[1:]]; self.assert_ok_code(self.verify(self.make_record(gates=gates)))

    def test_evidence_is_resolved_against_the_record_directory(self):
        nested = self.path("run-01"); (nested / "evidence").mkdir(parents=True); (nested / "evidence" / "doctor.json").write_text("{}", encoding="utf-8")
        gates = [{"name": "host_doctor", "outcome": "passed", "evidence": "evidence/doctor.json"}] + [self.gate(n, outcome="not-run") for n in GATES[1:]]
        (nested / "record.json").write_text(json.dumps(self.make_record(gates=gates)), encoding="utf-8"); self.assert_ok_code(run_cli(["--verify", str(nested / "record.json")]))


class EvidenceRefusals(RecordFixture):
    def test_passed_gate_without_evidence_path_is_refused(self):
        gates = [{"name": "host_doctor", "outcome": "passed"}] + [self.gate(n) for n in GATES[1:]]
        self.assert_refused(self.make_record(gates=gates), "gate 'host_doctor' claims passed but has no evidence path")

    def test_passed_gate_with_empty_evidence_is_refused(self):
        gates = [self.gate("host_doctor", evidence="")] + [self.gate(n) for n in GATES[1:]]
        self.assert_refused(self.make_record(gates=gates), "claims passed but has no evidence path", "host_doctor")

    def test_passed_gate_with_missing_file_is_refused(self):
        gates = [self.gate(n) for n in GATES[:2]] + [{"name": "launch", "outcome": "passed", "evidence": "never-produced.log"}] + [self.gate(n) for n in GATES[3:]]
        self.assert_refused(self.make_record(gates=gates), "gate 'launch' claims passed but evidence", "does not exist")

    def test_passed_gate_with_directory_evidence_is_refused(self):
        self.path("manifest-dir").mkdir()
        gates = [self.gate(n) for n in GATES[:3]] + [{"name": "capture", "outcome": "passed", "evidence": "manifest-dir"}] + [self.gate(n) for n in GATES[4:]]
        self.assert_refused(self.make_record(gates=gates), "gate 'capture' claims passed but evidence", "not a regular file")

    def test_passing_gate_also_in_not_observed_is_refused(self):
        self.assert_refused(self.make_record(not_observed=["capture"]), "gate 'capture' claims passed", "also listed in not_observed")


class GateShapeRefusals(RecordFixture):
    def test_missing_gate_is_refused(self):
        gates = [self.gate(name) for name in GATES if name != "bundle"]
        self.assert_refused(self.make_record(gates=gates), "gate 'bundle' is missing", "all five gates must be reported")

    def test_duplicate_gate_is_refused(self):
        gates = [self.gate(n) for n in GATES] + [self.gate("capture")]
        self.assert_refused(self.make_record(gates=gates), "gate 'capture' appears 2 times", "each gate is reported once")

    def test_unknown_gate_is_refused(self):
        gates = [self.gate(n) for n in GATES] + [{"name": "visual_gate", "outcome": "not-run"}]
        self.assert_refused(self.make_record(gates=gates), "gate 'visual_gate' is not one of the five gates")

    def test_invalid_outcome_is_refused(self):
        gates = [self.gate("host_doctor", outcome="pass")] + [self.gate(n) for n in GATES[1:]]
        self.assert_refused(self.make_record(gates=gates), "gate 'host_doctor' outcome 'pass'", "not passed, failed or not-run")

    def test_gates_must_be_a_list(self):
        self.assert_refused(self.make_record(gates={}), "gates must be a list")


class IdentityAndWindowRefusals(RecordFixture):
    def test_short_sha_is_refused(self):
        self.assert_refused(self.make_record(host_sha="a" * 39), "host_sha", "is not 40 hex characters")

    def test_non_hex_sha_is_refused(self):
        self.assert_refused(self.make_record(host_sha="g" * 40), "is not 40 hex characters")

    def test_zero_window_is_refused(self):
        self.assert_refused(self.make_record(window_seconds=0), "observation window is zero seconds", "observes nothing")

    def test_negative_window_is_refused(self):
        self.assert_refused(self.make_record(window_seconds=-1), "window_seconds -1 is negative")

    def test_bool_window_is_refused(self):
        self.assert_refused(self.make_record(window_seconds=True), "window_seconds True is not an integer")

    def test_wrong_schema_is_refused(self):
        self.assert_refused(self.make_record(schema="canopy.acceptance-record/2"), "schema", "canopy.acceptance-record/1")

    def test_guest_missing_field_is_refused(self):
        self.assert_refused(self.make_record(
                guest={"name": "Canopy-Test-Plasma6", "resolution": "1920x1080"}
            ), "guest.os is missing or empty")

    def test_guest_resolution_must_be_width_by_height(self):
        self.assert_refused(self.make_record(
                guest={
                    "name": "Canopy-Test-Plasma6",
                    "resolution": "large",
                    "os": "Ubuntu 26.04 LTS",
                }
            ), "guest.resolution 'large' is not WIDTHxHEIGHT")

    def test_installed_from_must_be_a_list(self):
        self.assert_refused(self.make_record(installed_from="889"), "installed_from must be a list")

    def test_installed_from_rejects_a_non_integer_pull(self):
        self.assert_refused(self.make_record(installed_from=[889, "907"]), "installed_from entry 1 ('907')", "not a positive integer")

    def test_installed_from_rejects_a_duplicate_pull(self):
        self.assert_refused(self.make_record(installed_from=[889, 889]), "PR #889 more than once")

    def test_not_observed_must_be_a_list(self):
        self.assert_refused(self.make_record(not_observed="owner visual approval"), "not_observed must be a list")

    def test_not_observed_rejects_duplicates(self):
        self.assert_refused(self.make_record(not_observed=["owner approval", "owner approval"]), "not_observed names 'owner approval' more than once")


class VerifyCli(RecordFixture):
    def test_verify_reports_every_lie_not_just_the_first(self):
        gates = [self.gate(name) for name in GATES if name != "bundle"] + [self.gate("capture")]
        self.assert_refused(self.make_record(gates=gates, host_sha="short", window_seconds=0), "host_sha", "observation window is zero seconds", "gate 'bundle' is missing", "gate 'capture' appears 2 times")

    def test_verify_missing_record_exits_2(self):
        self.assert_exit2(run_cli(["--verify", str(self.path("absent.json"))]), "cannot read record")

    def test_verify_invalid_json_exits_2(self):
        self.path("broken.json").write_text("{not json", encoding="utf-8"); self.assert_exit2(run_cli(["--verify", str(self.path("broken.json"))]), "is not valid JSON")

    def test_no_action_is_a_usage_error(self):
        self.assert_exit2(run_cli([]), "--verify RECORD or --write RECORD is required")


class WriteCli(RecordFixture):
    def test_write_valid_complete_record(self):
        path = self.path("out/record.json"); out = self.write_and_verify(path, self.write_argv(path))
        self.assertTrue(path.is_file()); self.assertIn("passed=5", out)
        payload = self.read_payload(path); self.assertEqual((payload["schema"], payload["host_sha"], payload["installed_from"], [g["name"] for g in payload["gates"]]), (record.SCHEMA, HOST_HEAD, [889, 907], list(GATES)))

    def test_write_all_not_run_record(self):
        path = self.path("run-that-did-not-happen.json"); out = self.write_and_verify(path, self.write_argv(path, gates=["%s=not-run" % name for name in GATES]))
        self.assertIn("not-run=5", out); self.assertIn("did not happen", out)

    def test_write_refuses_incomplete_record_and_creates_no_file(self):
        path = self.path("refused.json"); code, _, err = run_cli(self.write_argv(path, gates=["host_doctor=passed:%s" % self.evidence("doctor.json")]))
        self.assertEqual(code, 1)
        self.assert_written_refused(path, code, err, "REFUSED", "gate 'vm_preflight' is missing", "record not written")

    def test_write_refuses_passed_gate_without_existing_evidence(self):
        path = self.path("refused-evidence.json"); argv = self.write_argv(path, gates=["%s=passed:%s" % (n, self.evidence("e-%s.json" % n)) for n in GATES])
        argv = [i.replace("capture=passed:e-capture.json", "capture=passed:gone.png") for i in argv]
        code, _, err = run_cli(argv); self.assertEqual(code, 1)
        self.assert_written_refused(path, code, err, "gate 'capture' claims passed but evidence 'gone.png' does not exist")

    def test_write_resolves_evidence_relative_to_record_directory(self):
        nested = self.path("run-02"); (nested / "evidence").mkdir(parents=True); (nested / "evidence" / "doctor.json").write_text("{}", encoding="utf-8")
        gates = ["host_doctor=passed:evidence/doctor.json"] + ["%s=not-run" % n for n in GATES[1:]]
        self.write_and_verify(nested / "record.json", self.write_argv(nested / "record.json", gates=gates))

    def test_write_refuses_overwrite_without_force(self):
        path = self.path("durable.json"); self.write_and_verify(path, self.write_argv(path)); original = path.read_bytes()
        self.assert_exit2(run_cli(self.write_argv(path)), "record already exists")
        self.assertEqual(path.read_bytes(), original)

    def test_write_force_replaces_existing_record(self):
        path = self.path("replaceable.json"); code, _, _ = run_cli(self.write_argv(path)); self.assertEqual(code, 0)
        self.write_and_verify(path, self.write_argv(path, gates=["%s=not-run" % name for name in GATES], force=True))
        payload = self.read_payload(path); self.assertTrue(all(g["outcome"] == "not-run" for g in payload["gates"]))

    def test_write_refuses_malformed_gate_spec(self):
        path = self.path("bad-gate.json"); code, _, err = run_cli(self.write_argv(path, gates=["host_doctor"])); self.assertEqual(code, 2)
        self.assert_written_refused(path, code, err, "expected NAME=OUTCOME[:EVIDENCE]")

    def test_write_refuses_gate_with_empty_outcome(self):
        path = self.path("empty-outcome.json"); code, _, err = run_cli(self.write_argv(path, gates=["host_doctor="])); self.assertEqual(code, 2)
        self.assert_written_refused(path, code, err, "outcome is empty")

    def test_write_pr_list_is_explicit(self):
        path = self.path("no-prs.json"); self.write_and_verify(path, self.write_argv(path, gates=["%s=not-run" % name for name in GATES], pulls=()))
        self.assertEqual(self.read_payload(path)["installed_from"], [])


if __name__ == "__main__":
    unittest.main()
