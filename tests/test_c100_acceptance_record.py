"""Contract tests for tools/qa/acceptance_record.py.

Every fixture is synthetic and lives under a temporary directory. No guest,
VM, Qt binary, network or real capture is touched. The tests pin the property
that matters: a record cannot claim a gate passed without evidence that exists,
cannot omit or duplicate a gate, and cannot call a gate passed while its own
``not_observed`` list says it was not seen. A record where every gate is
``not-run`` is valid and is distinguishable from no record at all.

Run: python -m unittest tests.test_c100_acceptance_record -v
"""
import io, json, shutil, tempfile, unittest; from unittest import mock
from contextlib import redirect_stderr, redirect_stdout; from pathlib import Path

from tools.qa import acceptance_record as record

# A host head recorded in a synthetic record. It names no file and pins
# nothing: the name deliberately avoids the *_SHA / SHA256 shape the pin
# inventory reads as a pin table.
HOST_HEAD = "0cd706fcef8a936d44538da3b0217d2f2c582b9c"; GATES = record.GATE_NAMES; _MISSING = object(); BUILT_FROM = "guest: cmake --build build --target canopy-classic (build.log, 00:48)"; HISTORICAL = {
    # 61140767, 00:51: host_sha names a trunk tip no guest ever built;
    # guest-03.png predates the first guest build by 33 minutes; not_observed
    # asserts the window is "transparent by design".
    "61140767": {
        "host_sha": "4ab27a5037187a8d57c6adafb493e83b173a17bf",
        "launch": "overlay-capture.log",
        "capture": "guest-03.png",
        "not_observed": [
            "the window body with no overlay open renders nothing: the 1200x750"
            " surface is transparent by design, so the empty body in guest-03"
            " is not evidence of a fault",
            "quick controls overlay: no shortcut produced it and no dock"
            " affordance was located",
            "launcher overlay: not opened during this run",
            "menu overlay: not opened during this run",
            "dock tile hover, drag, keyboard focus on a tile",
            "locked-session state and active input method",
            "any notification row: the centre reported its empty state because"
            " no service is connected",
            "dock badge counts: the badge view is registered as absent and no"
            " producer is wired",
            "that the installed build matches host_sha: the guest runs"
            " ./build/canopy-classic-spike of unknown provenance, and no"
            " install step was performed in this run",
        ],
    },
    # 3d38caf1, 00:56: evidence set replaced with the c470bcc build's frames,
    # but host_sha left at the trunk tip; the frames still name a commit they
    # postdate, not the one that produced them.
    "3d38caf1": {
        "host_sha": "4ab27a5037187a8d57c6adafb493e83b173a17bf",
        "launch": "trunk-run-c470bccf.log",
        "capture": "guest-08-trunk-desktop.png",
        "not_observed": [
            "the window background: pixels inside the 1200x750 window body read"
            " wallpaper colours (254,202,139 at 400,400), not the"
            " ApplicationWindow colour #eef2f8 (238,242,248); no source sets"
            " translucency, so this is an unresolved discrepancy, not a"
            " confirmed design choice",
            "quick controls overlay: no shortcut was found and no dock"
            " affordance was located",
            "launcher overlay: not opened during this run",
            "menu overlay: not opened during this run",
            "dock tile hover, drag, keyboard focus on a tile",
            "locked-session state and active input method",
            "any notification row: the centre reports its empty state because"
            " no service is connected",
            "dock badge counts: the badge view is registered absent and no"
            " producer is wired",
            "that the guest build equals the trunk: two builds were run, the"
            " second cloned from integration/canopy-plasma6-20261127 at"
            " c470bcc and built in the guest (75/75 targets, exit 0), but no"
            " diff of the resulting binary against a CI artifact exists",
        ],
    },
    # ad8be8ed, 01:04: host_sha corrected to the built commit, still with no
    # build command or record naming what produced the binary.
    "ad8be8ed": {
        "host_sha": "c470bccfdc31b7d9d9938b652d9d63cae6abdfd4",
        "launch": "trunk-run-c470bccf.log",
        "capture": "guest-08-trunk-desktop.png",
        "not_observed": [
            "the window background: pixels inside the 1200x750 window body read"
            " wallpaper colours (254,202,139 at 400,400), not the"
            " ApplicationWindow colour #eef2f8 (238,242,248); no source sets"
            " translucency, so this is an unresolved discrepancy, not a"
            " confirmed design choice",
            "quick controls overlay: no shortcut was found and no dock"
            " affordance was located",
            "launcher overlay: not opened during this run",
            "menu overlay: not opened during this run",
            "dock tile hover, drag, keyboard focus on a tile",
            "locked-session state and active input method",
            "any notification row: the centre reports its empty state because"
            " no service is connected",
            "dock badge counts: the badge view is registered absent and no"
            " producer is wired",
            "that the guest build equals the trunk: two builds were run, the"
            " second cloned from integration/canopy-plasma6-20261127 at"
            " c470bcc and built in the guest (75/75 targets, exit 0), but no"
            " diff of the resulting binary against a CI artifact exists",
            "that the first run's binary had any known provenance: guest-01 to"
            " guest-06 were captured before any build in the guest, and no"
            " install or build step produced that binary",
        ],
    },
    # 22edf3c3, 01:06: the design claim replaced by a source reading. The
    # final version is the one a reviewer may rely on, and the only change it
    # needs is the migrated built_from field.
    "22edf3c3": {
        "host_sha": "c470bccfdc31b7d9d9938b652d9d63cae6abdfd4",
        "launch": "trunk-run-c470bccf.log",
        "capture": "guest-08-trunk-desktop.png",
        "not_observed": [
            "quick controls overlay: no shortcut was found and no dock"
            " affordance was located",
            "launcher overlay: not opened during this run",
            "menu overlay: not opened during this run",
            "dock tile hover, drag, keyboard focus on a tile",
            "locked-session state and active input method",
            "any notification row: the centre reports its empty state because"
            " no service is connected",
            "dock badge counts: the badge view is registered absent and no"
            " producer is wired",
            "that the guest build equals the trunk: two builds were run, the"
            " second cloned from integration/canopy-plasma6-20261127 at"
            " c470bcc and built in the guest (75/75 targets, exit 0), but no"
            " diff of the resulting binary against a CI artifact exists",
            "that the first run's binary had any known provenance: guest-01 to"
            " guest-06 were captured before any build in the guest, and no"
            " install or build step produced that binary",
            "that any observation here distinguishes the window from the"
            " desktop it covers: the client area is a viewport into a"
            " screen-sized wallpaper (Main.qml:32, Wallpaper.qml header), so"
            " body pixels equal desktop pixels by construction and this run"
            " cannot show the window's own colour",
        ],
    },
}


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err): return record.main(argv), out.getvalue(), err.getvalue()


class RecordFixture(unittest.TestCase):
    """Temporary evidence files and small builders shared by the cases."""

    def setUp(self): self.tmp = tempfile.mkdtemp(prefix="canopy-record-"); self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def path(self, name): return Path(self.tmp) / name

    def evidence(self, name="doctor.json", content=b'{"ok": true}\n'): path = self.path(name); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(content); return name

    def gate(self, name, outcome="passed", evidence=_MISSING): ev = (self.evidence("evidence-%s.json" % name) if outcome == "passed" else None) if evidence is _MISSING else evidence; return {"name": name, "outcome": outcome, "evidence": ev}

    def make_record(self, **overrides): gates = overrides.pop("gates", None); gates = [self.gate(n) for n in GATES] if gates is None else gates; payload = {"schema": record.SCHEMA, "host_sha": HOST_HEAD, "built_from": BUILT_FROM, "installed_from": [889, 907], "guest": {"name": "Canopy-Test-Plasma6", "resolution": "1920x1080", "os": "Ubuntu 26.04 LTS, Plasma 6.6.7, X11"}, "window_seconds": 1800, "gates": gates, "not_observed": ["owner visual approval"]}; payload.update(overrides); return payload

    def write_json(self, payload, name="record.json"): path = self.path(name); path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(payload), encoding="utf-8"); return path

    def verify(self, payload_or_path): path = self.write_json(payload_or_path) if isinstance(payload_or_path, dict) else Path(payload_or_path); return run_cli(["--verify", str(path)])

    def write_argv(self, path, *, gates=None, sha=HOST_HEAD, window=1800, pulls=(889, 907), guest_name="Canopy-Test-Plasma6", resolution="1920x1080", guest_os="Ubuntu 26.04 LTS", not_observed=("owner visual approval",), force=False, built_from=BUILT_FROM, not_observed_reviewed=False):
        if gates is None: parent = Path(path).parent; parent.mkdir(parents=True, exist_ok=True); gates = ["%s=passed:evidence-%s.json" % (n, n) for n in GATES]; [((parent / ("evidence-%s.json" % n)).write_text('{"ok": true}\n', encoding="utf-8")) for n in GATES]
        argv = ["--write", str(path), "--host-sha", sha, "--guest-name", guest_name, "--guest-resolution", resolution, "--guest-os", guest_os, "--window-seconds", str(window)]; argv += [x for pull in pulls for x in ("--pull", str(pull))]; argv += [x for gate in gates for x in ("--gate", gate)]; argv += [x for claim in not_observed for x in ("--not-observed", claim)]; argv.append("--force") if force else None; argv.extend(["--built-from", built_from]) if built_from is not None else None; argv.append("--not-observed-reviewed") if not_observed_reviewed else None; return argv

    def assert_refused(self, payload, *needles): code, out, err = self.verify(payload); self.assertEqual(code, 1, err); [self.assertIn(n, err) for n in needles]


    def assert_ok(self, result, *needles): code, out, err = result; self.assertEqual(code, 0, err); [self.assertIn(n, out) for n in needles]

    def assert_ok_code(self, result): code, out, err = result; self.assertEqual(code, 0, err)

    def write_and_verify(self, path, argv): self.assert_ok_code(run_cli(argv)); code, out, err = run_cli(["--verify", str(path)]); self.assertEqual(code, 0, err); return out

    def assert_written_refused(self, path, code, err, *needles): self.assertFalse(path.exists()); [self.assertIn(n, err) for n in needles]

    def assert_exit2(self, result, *needles): code, out, err = result; self.assertEqual(code, 2); [self.assertIn(n, err) for n in needles]

    def refused(self, *needles, **kwargs): self.assert_refused(self.make_record(**kwargs), *needles)
    def historical(self, commit): spec = HISTORICAL[commit]; [(self.path(n).write_bytes(b"\x89PNG\r\n\x1a\nfixture-bytes") if not self.path(n).exists() else None) for n in (spec["launch"], spec["capture"])]; return {"schema": record.SCHEMA, "host_sha": spec["host_sha"], "installed_from": [], "guest": {"name": "Canopy-Test-Plasma6", "resolution": "1920x1080", "os": "Ubuntu 26.04 LTS (Kubuntu), kernel 7.0.0-44-generic, X11 session"}, "window_seconds": 900, "gates": [{"name": "host_doctor", "outcome": "not-run", "evidence": None}, {"name": "vm_preflight", "outcome": "not-run", "evidence": None}, {"name": "launch", "outcome": "passed", "evidence": spec["launch"]}, {"name": "capture", "outcome": "passed", "evidence": spec["capture"]}, {"name": "bundle", "outcome": "not-run", "evidence": None}], "not_observed": list(spec["not_observed"])}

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

ROWS_ZERO_BYTE = (
    ('zero_byte_evidence_for_a_passed_gate_is_refused_with_its_size', lambda t: (t.evidence("empty.png", content=b""), (gates := [t.gate(n) for n in GATES[:3]] + [{"name": "capture", "outcome": "passed", "evidence": "empty.png"}] + [t.gate(n) for n in GATES[4:]]), (_r := t.verify(t.make_record(gates=gates))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("gate 'capture' claims passed", err), t.assertIn("evidence 'empty.png' is empty (0 bytes)", err))),
    ('zero_byte_evidence_is_refused_on_the_write_path_and_no_file_is_written', lambda t: ((out := t.path("zero-write")), out.mkdir(), (out / "capture.png").write_bytes(b""), (gates := ["capture=passed:capture.png" if n == "capture" else ((out / ("%s.json" % n)).write_text("{}", encoding="utf-8"), "%s=passed:%s.json" % (n, n))[1] for n in GATES]), (path := out / "record.json"), ((_tmp := run_cli(t.write_argv(path, gates=gates))), (code := _tmp[0]), (err := _tmp[2])), t.assertEqual(code, 1), t.assertFalse(path.exists()), t.assertIn("empty (0 bytes)", err))),
    ('directory_evidence_names_its_size_in_the_refusal', lambda t: (t.path("manifest-dir").mkdir(), (gates := [t.gate(n) for n in GATES[:3]] + [{"name": "capture", "outcome": "passed", "evidence": "manifest-dir"}] + [t.gate(n) for n in GATES[4:]]), (_r := t.verify(t.make_record(gates=gates))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("not a regular file", err), t.assertRegex(err, r"not a regular file \(size \d+ bytes\)"))),
    ('unreadable_evidence_is_refused_with_its_size', lambda t: ((_p := mock.patch.object(record.os, "access", return_value=False)), _p.start(), (_r := t.verify(t.make_record())), _p.stop(), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("gate 'host_doctor' claims passed", err), t.assertIn("is not readable by this process (13 bytes)", err))),
    ('one_byte_evidence_passes_because_the_rule_is_emptiness_not_smallness', lambda t: (t.evidence("one-byte.log", content=b"x"), (gates := [t.gate(n) for n in GATES[:2]] + [{"name": "launch", "outcome": "passed", "evidence": "one-byte.log"}] + [t.gate(n) for n in GATES[3:]]), (_r := t.verify(t.make_record(gates=gates))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 0, err))),
    ('zero_byte_evidence_on_a_failed_gate_is_allowed_because_it_claims_nothing', lambda t: (t.evidence("empty.log", content=b""), (gates := [t.gate(n) for n in GATES[:2]] + [{"name": "launch", "outcome": "failed", "evidence": "empty.log"}] + [t.gate(n) for n in GATES[3:]]), (_r := t.verify(t.make_record(gates=gates))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 0, err))),
)
ROWS_NOT_OBSERVED = (
    ('all_gates_passed_with_empty_not_observed_is_refused', lambda t: ((_r := t.verify(t.make_record(not_observed=[]))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("every gate passed but not_observed is empty", err), t.assertIn("not_observed_reviewed: true", err))),
    ('all_gates_passed_with_empty_not_observed_and_reviewed_true_passes', lambda t: ((_r := t.verify(t.make_record(not_observed=[], not_observed_reviewed=True))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 0, err))),
    ('not_observed_reviewed_must_be_boolean', lambda t: ((_r := t.verify(t.make_record(not_observed=[], not_observed_reviewed="yes"))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("not_observed_reviewed 'yes' must be true or false", err))),
    ('reviewed_false_does_not_excuse_an_empty_list', lambda t: ((_r := t.verify(t.make_record(not_observed=[], not_observed_reviewed=False))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("every gate passed but not_observed is empty", err))),
    ('empty_not_observed_with_one_failed_gate_is_allowed_because_the_run_admits_a_gap', lambda t: ((gates := [t.gate(n) for n in GATES[:2]] + [t.gate("launch", outcome="failed", evidence=None)] + [t.gate(n) for n in GATES[3:]]), (_r := t.verify(t.make_record(gates=gates, not_observed=[]))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 0, err))),
    ('empty_not_observed_on_an_all_not_run_record_is_allowed_because_nothing_passed', lambda t: ((gates := [t.gate(n, outcome="not-run") for n in GATES]), (_r := t.verify(t.make_record(gates=gates, not_observed=[]))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 0, err))),
    ('reviewed_true_with_a_populated_not_observed_is_allowed', lambda t: ((_r := t.verify(t.make_record(not_observed_reviewed=True))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 0, err))),
)
ROWS_BUILT_FROM = (
    ('host_sha_without_built_from_is_refused', lambda t: ((payload := {k: v for k, v in t.make_record().items() if k != "built_from"}), (_r := t.verify(payload)), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("host_sha %r is present but built_from is absent" % HOST_HEAD, err), t.assertIn("instead of assumed", err))),
    ('explicit_null_built_from_is_treated_as_absent', lambda t: ((_r := t.verify(t.make_record(built_from=None))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("built_from is absent", err))),
    ('empty_built_from_is_refused', lambda t: ((_r := t.verify(t.make_record(built_from="   "))), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("built_from must be a non-empty string", err))),
    ('built_from_without_host_sha_is_refused_as_unpaired', lambda t: ((payload := {k: v for k, v in t.make_record().items() if k != "host_sha"}), (_r := t.verify(payload)), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 1), t.assertIn("built_from is present but host_sha is absent", err), t.assertIn("must appear together", err))),
    ('write_without_built_from_is_refused_and_creates_no_file', lambda t: ((path := t.path("no-built-from.json")), ((_tmp := run_cli(t.write_argv(path, built_from=None))), (code := _tmp[0]), (err := _tmp[2])), t.assertEqual(code, 1), t.assertFalse(path.exists()), t.assertIn("built_from is absent", err))),
    ('write_with_built_from_persists_it_and_verifies', lambda t: ((path := t.path("with-built-from.json")), ((_tmp := run_cli(t.write_argv(path))), (code := _tmp[0]), (err := _tmp[2])), t.assertEqual(code, 0, err), (payload := json.loads(path.read_text(encoding="utf-8"))), t.assertEqual(payload["built_from"], BUILT_FROM), t.assertEqual(list(payload)[:3], ["schema", "host_sha", "built_from"]), ((_tmp2 := run_cli(["--verify", str(path)])), (code := _tmp2[0]), (err := _tmp2[2])), t.assertEqual(code, 0, err))),
    ('verify_reports_every_new_refusal_in_one_pass', lambda t: (t.evidence("empty.png", content=b""), (gates := [t.gate(n) for n in GATES[:3]] + [{"name": "capture", "outcome": "passed", "evidence": "empty.png"}] + [t.gate(n) for n in GATES[4:]]), (payload := {k: v for k, v in t.make_record(gates=gates, not_observed=[]).items() if k != "built_from"}), ((_r := t.verify(payload)), (code := _r[0]), (err := _r[2])), t.assertEqual(code, 1), t.assertEqual(err.count("INVALID"), 3, err), t.assertIn("empty (0 bytes)", err), t.assertIn("every gate passed but not_observed is empty", err), t.assertIn("built_from is absent", err))),
)
ROWS_HISTORICAL = (
    ('test_historical_61140767_refused_for_missing_built_from_while_its_unbuilt_sha_stays_invisible', lambda t: ((_r := t.verify(t.historical("61140767"))), (_code := _r[0]), (_err := _r[2]), t.assertEqual(_code, 1, _err), t.assertEqual(_err.count("INVALID"), 1, _err), t.assertIn("built_from is absent", _err))),
    ('test_historical_3d38caf1_refused_for_missing_built_from_while_its_predated_frames_stay_invisible', lambda t: ((_r := t.verify(t.historical("3d38caf1"))), (_code := _r[0]), (_err := _r[2]), t.assertEqual(_code, 1, _err), t.assertEqual(_err.count("INVALID"), 1, _err), t.assertIn("built_from is absent", _err))),
    ('test_historical_ad8be8ed_refused_for_missing_built_from_although_its_sha_was_corrected', lambda t: ((_r := t.verify(t.historical("ad8be8ed"))), (_code := _r[0]), (_err := _r[2]), t.assertEqual(_code, 1, _err), t.assertEqual(_err.count("INVALID"), 1, _err), t.assertIn("built_from is absent", _err))),
    ('test_historical_22edf3c3_refused_for_missing_built_from_although_it_is_the_corrected_version', lambda t: ((_r := t.verify(t.historical("22edf3c3"))), (_code := _r[0]), (_err := _r[2]), t.assertEqual(_code, 1, _err), t.assertEqual(_err.count("INVALID"), 1, _err), t.assertIn("built_from is absent", _err))),
    ('test_historical_61140767_migrated_passes_because_artefact_relevance_is_still_unchecked', lambda t: ((payload := {**t.historical("61140767"), "built_from": BUILT_FROM}), (_r := t.verify(payload)), (code := _r[0]), (err := _r[2]), t.assertEqual(code, 0, err))),
    ('test_historical_22edf3c3_migrated_passes_because_it_already_states_what_it_saw', lambda t: ((payload := {**t.historical("22edf3c3"), "built_from": BUILT_FROM}), (_r := t.verify(payload)), (code := _r[0]), (out := _r[1]), (err := _r[2]), t.assertEqual(code, 0, err), t.assertIn("passed=2", out))),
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
    def test_zero_byte_and_not_observed_refusals(self): [self._row(label, run) for label, run in ROWS_ZERO_BYTE + ROWS_NOT_OBSERVED]
    def test_built_from_refusals(self): [self._row(label, run) for label, run in ROWS_BUILT_FROM]
    def test_historical_records(self): [self._row(label, run) for label, run in ROWS_HISTORICAL]

if __name__ == "__main__": unittest.main()
