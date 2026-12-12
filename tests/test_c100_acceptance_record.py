"""Contract tests for tools/qa/acceptance_record.py.

Every fixture is synthetic and lives under a temporary directory. No guest,
VM, Qt binary, network or real capture is touched. The tests pin the property
that matters: a record cannot claim a gate passed without evidence that exists,
cannot omit or duplicate a gate, and cannot call a gate passed while its own
``not_observed`` list says it was not seen. A record where every gate is
``not-run`` is valid and is distinguishable from no record at all.

Run: python -m unittest tests.test_c100_acceptance_record -v
"""
import io, json, shutil, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.qa import acceptance_record as record

# A host head recorded in a synthetic record. It names no file and pins
# nothing: the name deliberately avoids the *_SHA / SHA256 shape the pin
# inventory reads as a pin table.
HOST_HEAD = "0cd706fcef8a936d44538da3b0217d2f2c582b9c"; GATES = record.GATE_NAMES; _MISSING = object()


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err): code = record.main(argv)
    return code, out.getvalue(), err.getvalue()


class RecordFixture(unittest.TestCase):
    """Temporary evidence files and small builders shared by the cases."""

    def setUp(self): self.tmp = tempfile.mkdtemp(prefix="canopy-record-"); self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def path(self, name): return Path(self.tmp) / name

    def evidence(self, name="doctor.json", content=b'{"ok": true}\n'): path = self.path(name); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(content); return name

    def gate(self, name, outcome="passed", evidence=_MISSING): ev = (self.evidence("evidence-%s.json" % name) if outcome == "passed" else None) if evidence is _MISSING else evidence; return {"name": name, "outcome": outcome, "evidence": ev}

    def make_record(self, **overrides): gates = overrides.pop("gates", None); gates = [self.gate(n) for n in GATES] if gates is None else gates; payload = {"schema": record.SCHEMA, "host_sha": HOST_HEAD, "installed_from": [889, 907], "guest": {"name": "Canopy-Test-Plasma6", "resolution": "1920x1080", "os": "Ubuntu 26.04 LTS, Plasma 6.6.7, X11"}, "window_seconds": 1800, "gates": gates, "not_observed": ["owner visual approval"]}; payload.update(overrides); return payload

    def write_json(self, payload, name="record.json"): path = self.path(name); path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(payload), encoding="utf-8"); return path

    def verify(self, payload_or_path): path = self.write_json(payload_or_path) if isinstance(payload_or_path, dict) else Path(payload_or_path); return run_cli(["--verify", str(path)])

    def write_argv(self, path, *, gates=None, sha=HOST_HEAD, window=1800, pulls=(889, 907), guest_name="Canopy-Test-Plasma6", resolution="1920x1080", guest_os="Ubuntu 26.04 LTS", not_observed=("owner visual approval",), force=False):
        if gates is None: parent = Path(path).parent; parent.mkdir(parents=True, exist_ok=True); gates = ["%s=passed:evidence-%s.json" % (n, n) for n in GATES]; [((parent / ("evidence-%s.json" % n)).write_text('{"ok": true}\n', encoding="utf-8")) for n in GATES]
        argv = ["--write", str(path), "--host-sha", sha, "--guest-name", guest_name, "--guest-resolution", resolution, "--guest-os", guest_os, "--window-seconds", str(window)]; argv += [x for pull in pulls for x in ("--pull", str(pull))]; argv += [x for gate in gates for x in ("--gate", gate)]; argv += [x for claim in not_observed for x in ("--not-observed", claim)]; argv.append("--force") if force else None; return argv

    def assert_refused(self, payload, *needles): code, out, err = self.verify(payload); self.assertEqual(code, 1, err); [self.assertIn(n, err) for n in needles]


    def assert_ok(self, result, *needles): code, out, err = result; self.assertEqual(code, 0, err); [self.assertIn(n, out) for n in needles]

    def assert_ok_code(self, result): code, out, err = result; self.assertEqual(code, 0, err)

    def write_and_verify(self, path, argv): self.assert_ok_code(run_cli(argv)); code, out, err = run_cli(["--verify", str(path)]); self.assertEqual(code, 0, err); return out

    def assert_written_refused(self, path, code, err, *needles): self.assertFalse(path.exists()); [self.assertIn(n, err) for n in needles]

    def assert_exit2(self, result, *needles): code, out, err = result; self.assertEqual(code, 2); [self.assertIn(n, err) for n in needles]

    def refused(self, *needles, **kwargs): self.assert_refused(self.make_record(**kwargs), *needles)

ROWS_VALID = (
    ('valid_complete_record_verifies', lambda t: (((_tmp := t.verify(t.make_record())), (code := _tmp[0]), (out := _tmp[1]), (err := _tmp[2])), t.assert_ok((code, out, err), 'passed=5', 'failed=0', 'not-run=0'), t.assertNotIn('INVALID', err))),
    ('valid_all_not_run_record_verifies', lambda t: t.assert_ok(t.verify(t.make_record(gates=[t.gate(n, outcome='not-run') for n in GATES])), 'passed=0', 'not-run=5', 'did not happen')),
    ('all_not_run_is_distinguishable_from_no_record', lambda t: ((missing := t.path('not-written.json')), t.assert_exit2(run_cli(['--verify', str(missing)]), 'cannot read record'), (written := t.path('all-not-run.json')), (out := t.write_and_verify(written, t.write_argv(written, gates=['%s=not-run' % n for n in GATES]))), t.assertTrue(written.is_file()), t.assertIn('not-run=5', out))),
    ('failed_gate_without_evidence_is_an_honest_record', lambda t: ((gates := [t.gate('host_doctor'), t.gate('vm_preflight'), t.gate('launch', outcome='failed', evidence=None), t.gate('capture', outcome='not-run', evidence=None), t.gate('bundle', outcome='not-run', evidence=None)]), t.assert_ok(t.verify(t.make_record(gates=gates)), 'failed=1', 'not-run=2'))),
    ('absolute_evidence_path_verifies', lambda t: ((absolute := str(t.path('absolute-doctor.json'))), Path(absolute).write_text('{}', encoding='utf-8'), (gates := [t.gate('host_doctor', evidence=absolute)] + [t.gate(n) for n in GATES[1:]]), t.assert_ok_code(t.verify(t.make_record(gates=gates))))),
    ('evidence_is_resolved_against_the_record_directory', lambda t: ((nested := t.path('run-01')), (nested / 'evidence').mkdir(parents=True), (nested / 'evidence' / 'doctor.json').write_text('{}', encoding='utf-8'), (gates := [{'name': 'host_doctor', 'outcome': 'passed', 'evidence': 'evidence/doctor.json'}] + [t.gate(n, outcome='not-run') for n in GATES[1:]]), (nested / 'record.json').write_text(json.dumps(t.make_record(gates=gates)), encoding='utf-8'), t.assert_ok_code(run_cli(['--verify', str(nested / 'record.json')])))),
)

ROWS_EVIDENCE = (
    ('passed_gate_without_evidence_path_is_refused', lambda t: ((gates := [{'name': 'host_doctor', 'outcome': 'passed'}] + [t.gate(n) for n in GATES[1:]]), t.assert_refused(t.make_record(gates=gates), "gate 'host_doctor' claims passed but has no evidence path"))),
    ('passed_gate_with_empty_evidence_is_refused', lambda t: ((gates := [t.gate('host_doctor', evidence='')] + [t.gate(n) for n in GATES[1:]]), t.assert_refused(t.make_record(gates=gates), 'claims passed but has no evidence path', 'host_doctor'))),
    ('passed_gate_with_missing_file_is_refused', lambda t: ((gates := [t.gate(n) for n in GATES[:2]] + [{'name': 'launch', 'outcome': 'passed', 'evidence': 'never-produced.log'}] + [t.gate(n) for n in GATES[3:]]), t.assert_refused(t.make_record(gates=gates), "gate 'launch' claims passed but evidence", 'does not exist'))),
    ('passed_gate_with_directory_evidence_is_refused', lambda t: (t.path('manifest-dir').mkdir(), (gates := [t.gate(n) for n in GATES[:3]] + [{'name': 'capture', 'outcome': 'passed', 'evidence': 'manifest-dir'}] + [t.gate(n) for n in GATES[4:]]), t.assert_refused(t.make_record(gates=gates), "gate 'capture' claims passed but evidence", 'not a regular file'))),
    ('passing_gate_also_in_not_observed_is_refused', lambda t: t.assert_refused(t.make_record(not_observed=['capture']), "gate 'capture' claims passed", 'also listed in not_observed')),
)

ROWS_GATE_SHAPE = (
    ('missing_gate_is_refused', lambda t: ((gates := [t.gate(n) for n in GATES if n != 'bundle']), t.assert_refused(t.make_record(gates=gates), "gate 'bundle' is missing", 'all five gates must be reported'))),
    ('duplicate_gate_is_refused', lambda t: ((gates := [t.gate(n) for n in GATES] + [t.gate('capture')]), t.assert_refused(t.make_record(gates=gates), "gate 'capture' appears 2 times", 'each gate is reported once'))),
    ('unknown_gate_is_refused', lambda t: ((gates := [t.gate(n) for n in GATES] + [{'name': 'visual_gate', 'outcome': 'not-run'}]), t.assert_refused(t.make_record(gates=gates), "gate 'visual_gate' is not one of the five gates"))),
    ('invalid_outcome_is_refused', lambda t: ((gates := [t.gate('host_doctor', outcome='pass')] + [t.gate(n) for n in GATES[1:]]), t.assert_refused(t.make_record(gates=gates), "gate 'host_doctor' outcome 'pass'", 'not passed, failed or not-run'))),
    ('gates_must_be_a_list', lambda t: t.assert_refused(t.make_record(gates={}), 'gates must be a list')),
)

ROWS_IDENTITY = (
    ('short_sha_is_refused', lambda t: t.assert_refused(t.make_record(host_sha='a' * 39), 'host_sha', 'is not 40 hex characters')),
    ('non_hex_sha_is_refused', lambda t: t.assert_refused(t.make_record(host_sha='g' * 40), 'is not 40 hex characters')),
    ('zero_window_is_refused', lambda t: t.assert_refused(t.make_record(window_seconds=0), 'observation window is zero seconds', 'observes nothing')),
    ('negative_window_is_refused', lambda t: t.assert_refused(t.make_record(window_seconds=-1), 'window_seconds -1 is negative')),
    ('bool_window_is_refused', lambda t: t.assert_refused(t.make_record(window_seconds=True), 'window_seconds True is not an integer')),
    ('wrong_schema_is_refused', lambda t: t.assert_refused(t.make_record(schema='canopy.acceptance-record/2'), 'schema', 'canopy.acceptance-record/1')),
    ('guest_missing_field_is_refused', lambda t: ((guest := {'name': 'Canopy-Test-Plasma6', 'resolution': '1920x1080'}), t.assert_refused(t.make_record(guest=guest), 'guest.os is missing or empty'))),
    ('guest_resolution_must_be_width_by_height', lambda t: ((guest := {'name': 'Canopy-Test-Plasma6', 'resolution': 'large', 'os': 'Ubuntu 26.04 LTS'}), t.assert_refused(t.make_record(guest=guest), "guest.resolution 'large' is not WIDTHxHEIGHT"))),
    ('installed_from_must_be_a_list', lambda t: t.assert_refused(t.make_record(installed_from='889'), 'installed_from must be a list')),
    ('installed_from_rejects_a_non_integer_pull', lambda t: t.assert_refused(t.make_record(installed_from=[889, '907']), "installed_from entry 1 ('907')", 'not a positive integer')),
    ('installed_from_rejects_a_duplicate_pull', lambda t: t.assert_refused(t.make_record(installed_from=[889, 889]), 'PR #889 more than once')),
    ('not_observed_must_be_a_list', lambda t: t.assert_refused(t.make_record(not_observed='owner visual approval'), 'not_observed must be a list')),
    ('not_observed_rejects_duplicates', lambda t: t.assert_refused(t.make_record(not_observed=['owner approval', 'owner approval']), "not_observed names 'owner approval' more than once")),
)

ROWS_VERIFY_CLI = (
    ('verify_reports_every_lie_not_just_the_first', lambda t: ((gates := [t.gate(name) for name in GATES if name != 'bundle'] + [t.gate('capture')]), t.assert_refused(t.make_record(gates=gates, host_sha='short', window_seconds=0), 'host_sha', 'observation window is zero seconds', "gate 'bundle' is missing", "gate 'capture' appears 2 times"))),
    ('verify_missing_record_exits_2', lambda t: t.assert_exit2(run_cli(['--verify', str(t.path('absent.json'))]), 'cannot read record')),
    ('verify_invalid_json_exits_2', lambda t: (t.path('broken.json').write_text('{not json', encoding='utf-8'), t.assert_exit2(run_cli(['--verify', str(t.path('broken.json'))]), 'is not valid JSON'))),
    ('no_action_is_a_usage_error', lambda t: t.assert_exit2(run_cli([]), '--verify RECORD or --write RECORD is required')),
)

ROWS_WRITE_CLI = (
    ('write_valid_complete_record', lambda t: ((path := t.path('out/record.json')), (out := t.write_and_verify(path, t.write_argv(path))), t.assertTrue(path.is_file()), t.assertIn('passed=5', out), (payload := json.loads(path.read_text(encoding='utf-8'))), t.assertEqual((payload['schema'], payload['host_sha'], payload['installed_from'], [g['name'] for g in payload['gates']]), (record.SCHEMA, HOST_HEAD, [889, 907], list(GATES))))),
    ('write_all_not_run_record', lambda t: ((path := t.path('run-that-did-not-happen.json')), (out := t.write_and_verify(path, t.write_argv(path, gates=['%s=not-run' % name for name in GATES]))), t.assertIn('not-run=5', out), t.assertIn('did not happen', out))),
    ('write_refuses_incomplete_record_and_creates_no_file', lambda t: ((path := t.path('refused.json')), ((_tmp := run_cli(t.write_argv(path, gates=['host_doctor=passed:%s' % t.evidence('doctor.json')]))), (code := _tmp[0]), (_ := _tmp[1]), (err := _tmp[2])), t.assertEqual(code, 1), t.assert_written_refused(path, code, err, 'REFUSED', "gate 'vm_preflight' is missing", 'record not written'))),
    ('write_refuses_passed_gate_without_existing_evidence', lambda t: ((path := t.path('refused-evidence.json')), (argv := t.write_argv(path, gates=['%s=passed:%s' % (n, t.evidence('e-%s.json' % n)) for n in GATES])), (argv := [i.replace('capture=passed:e-capture.json', 'capture=passed:gone.png') for i in argv]), ((_tmp := run_cli(argv)), (code := _tmp[0]), (_ := _tmp[1]), (err := _tmp[2])), t.assertEqual(code, 1), t.assert_written_refused(path, code, err, "gate 'capture' claims passed but evidence 'gone.png' does not exist"))),
    ('write_resolves_evidence_relative_to_record_directory', lambda t: ((nested := t.path('run-02')), (nested / 'evidence').mkdir(parents=True), (nested / 'evidence' / 'doctor.json').write_text('{}', encoding='utf-8'), (gates := ['host_doctor=passed:evidence/doctor.json'] + ['%s=not-run' % n for n in GATES[1:]]), t.write_and_verify(nested / 'record.json', t.write_argv(nested / 'record.json', gates=gates)))),
    ('write_refuses_overwrite_without_force', lambda t: ((path := t.path('durable.json')), t.write_and_verify(path, t.write_argv(path)), (original := path.read_bytes()), t.assert_exit2(run_cli(t.write_argv(path)), 'record already exists'), t.assertEqual(path.read_bytes(), original))),
    ('write_force_replaces_existing_record', lambda t: ((path := t.path('replaceable.json')), ((_tmp := run_cli(t.write_argv(path))), (code := _tmp[0]), (_ := _tmp[1]), (_ := _tmp[2])), t.assertEqual(code, 0), t.write_and_verify(path, t.write_argv(path, gates=['%s=not-run' % name for name in GATES], force=True)), (payload := json.loads(path.read_text(encoding='utf-8'))), t.assertTrue(all((g['outcome'] == 'not-run' for g in payload['gates']))))),
    ('write_refuses_malformed_gate_spec', lambda t: ((path := t.path('bad-gate.json')), ((_tmp := run_cli(t.write_argv(path, gates=['host_doctor']))), (code := _tmp[0]), (_ := _tmp[1]), (err := _tmp[2])), t.assertEqual(code, 2), t.assert_written_refused(path, code, err, 'expected NAME=OUTCOME[:EVIDENCE]'))),
    ('write_refuses_gate_with_empty_outcome', lambda t: ((path := t.path('empty-outcome.json')), ((_tmp := run_cli(t.write_argv(path, gates=['host_doctor=']))), (code := _tmp[0]), (_ := _tmp[1]), (err := _tmp[2])), t.assertEqual(code, 2), t.assert_written_refused(path, code, err, 'outcome is empty'))),
    ('write_pr_list_is_explicit', lambda t: ((path := t.path('no-prs.json')), t.write_and_verify(path, t.write_argv(path, gates=['%s=not-run' % name for name in GATES], pulls=())), t.assertEqual(json.loads(path.read_text(encoding='utf-8'))['installed_from'], []))),
)

class AcceptanceRecordRows(RecordFixture):
    def _row(self, label, run):
        with self.subTest(label=label): self.setUp(); run(self)
    def test_valid_records(self): [self._row(label, run) for label, run in ROWS_VALID]
    def test_evidence_refusals(self): [self._row(label, run) for label, run in ROWS_EVIDENCE]
    def test_gate_shape_refusals(self): [self._row(label, run) for label, run in ROWS_GATE_SHAPE]
    def test_identity_and_window_refusals(self): [self._row(label, run) for label, run in ROWS_IDENTITY]
    def test_verify_cli(self): [self._row(label, run) for label, run in ROWS_VERIFY_CLI]
    def test_write_cli(self): [self._row(label, run) for label, run in ROWS_WRITE_CLI]

if __name__ == "__main__": unittest.main()
