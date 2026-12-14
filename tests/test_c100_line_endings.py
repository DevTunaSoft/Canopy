from tests.pr962_line_endings_assert_support import eqs, eqs3, gt, ins, notin, tru
"Line-ending contract over every tracked text file.\n\nTwo pull requests landed with CRLF and the trunk paid for both: one turned a\n75-line change into 2,188 insertions, and ``tools/qa/guest_launch.sh`` shipped\nwith a carriage return in its shebang, so GNU bash refused to run it on the\nguest while this host's MSYS bash still executed it -- green here, red there.\n``.gitattributes`` now declares ``*.sh text eol=lf``, which fixes that one\nclass. Nothing proves the rest of the tree is clean, and a rule that only\ncovers one suffix says nothing about where the next CRLF lands.\n\nWhat this module locks down:\n\n* every tracked file whose suffix is a declared text kind is read and fails on\n  CRLF (or a bare CR), naming the file and its line count;\n* a UTF-8 BOM is *reported*, never failed: several committed modules carry one\n  deliberately and the byte is not a line ending;\n* ``.gitattributes`` must exist and declare ``*.sh text eol=lf``;\n* every text kind that has no ``eol=lf`` rule is reported, because a kind with\n  no rule is where the next CRLF will land unopposed;\n* a small explicit allowlist may name files that legitimately carry CRLF (a\n  Windows fixture), each with a reason, and a missing allowlisted path fails.\n\nBytes come from the **index** (``git cat-file --batch`` over ``:<path>``), not\nfrom the worktree. That is what will be committed, so ``core.autocrlf``, a\nWindows editor, or a checkout-time ``eol=lf`` conversion cannot make a CRLF\nblob look clean -- the exact way ``guest_launch.sh`` stayed green on this host.\n\nLegacy debt: the trunk already carries committed CRLF text files that predate\nthis gate. They are pinned by path and count in ``LEGACY_CRLF_DEBT``; the gate\nfails if any of them grows and fails on any file that is not in it. The table\nmay only shrink -- normalise a file, delete its row, and the gate tightens.\n``.sh`` is never debt: scripts are zero-tolerance because they are the kind a\nguest actually executes.\n"; import posixpath; import shutil; from tests.test_c100_subprocess_bounds import run_bounded; import tempfile; import unittest; from collections import Counter; from dataclasses import dataclass; from pathlib import Path; ROOT = Path(__file__).resolve().parents[1]; TEXT_KINDS = ('.py', '.sh', '.qml', '.cpp', '.h', '.md', '.yml', '.yaml', '.json', '.rs', '.toml', '.txt', '.cfg'); BINARY_KINDS = ('.png', '.jpg', '.ico', '.zip', '.kpackage', '.woff'); UTF8_BOM = b'\xef\xbb\xbf'; ALLOWLIST: tuple = (); LEGACY_CRLF_DEBT = {'.github/workflows/rust.yml': 82, 'canopy_core/event_queue.py': 297, 'canopy_features/accessibility/keyboard_action_map.py': 260, 'canopy_features/apps/process_exit_events.py': 385, 'canopy_features/dock/active_window_mapping.py': 266, 'canopy_features/dock/dock_activation_outcome.py': 570, 'canopy_features/menus/menu_model.py': 639, 'canopy_features/notifications/dbus_source.py': 421, 'canopy_features/windows/window_roles.py': 237, 'docs/QUALITY.md': 584, 'docs/decisions/ADR-0002-shellpack-trust.md': 182, 'docs/evidence/CI_CANCELLATION_20261204.md': 217, 'docs/evidence/accept-20261204/README.md': 236, 'docs/evidence/accept-20261204/RECORD.json': 50, 'docs/evidence/classic-idle-prebuild-20261206/results.json': 897, 'docs/evidence/classic-remaining-dock-launch-b3d2552/sha256.txt': 15, 'docs/evidence/classic-startup-20261205.md': 270, 'docs/evidence/classic-startup-attribution-20261206/raw/base-8.json': 977, 'docs/evidence/classic-startup-attribution-20261206/raw/compile-8.json': 1033, 'docs/evidence/classic-startup-attribution-20261206/raw/paired-compile-8.json': 2002, 'docs/evidence/classic-startup-attribution-20261206/raw/paired-stub-A.json': 1906, 'docs/evidence/classic-startup-attribution-20261206/raw/paired-stub-B.json': 1906, 'docs/evidence/classic-startup-attribution-20261206/raw/window-6.json': 837, 'docs/evidence/classic-startup-attribution-20261206/startup_attribution_probe.py': 259, 'docs/evidence/guest-acceptance-f53762eb-20261210/rust-activation/host-rust-probes.txt': 9, 'docs/evidence/orphan-run/run.txt': 109, 'docs/evidence/qc-first-open-20261206/raw/final-qc-0.json': 694, 'docs/evidence/qc-first-open-20261206/raw/final-qc-200-probe-present.json': 524, 'docs/evidence/qc-first-open-20261206/raw/final-qc-200.json': 694, 'docs/evidence/qc-first-open-20261206/raw/final-qc-800.json': 524, 'docs/evidence/qc-first-open-20261206/raw/final-settings-200.json': 428, 'docs/evidence/qc-first-open-20261206/raw/final-startup.json': 454, 'docs/evidence/qc-first-open-20261206/raw/paired-qc-0.json': 1423, 'docs/evidence/qc-first-open-20261206/raw/paired-qc-200-reversed.json': 1423, 'docs/evidence/qc-first-open-20261206/raw/paired-qc-200.json': 1423, 'docs/evidence/qc-first-open-20261206/raw/paired-qc-800.json': 1071, 'docs/evidence/qc-first-open-20261206/raw/paired-settings-200.json': 867, 'docs/evidence/qc-first-open-20261206/raw/paired-startup.json': 895, 'docs/evidence/quick-controls-open-settings-20261210.md': 120, 'docs/evidence/refusal-sweep-round2-20261206.md': 158, 'prototype/classic/EnterActivation.h': 103, 'prototype/classic/Main.qml': 835, 'prototype/classic/SettingsPanel.qml': 1567, 'prototype/classic/main.cpp': 13486, 'prototype/classic/tests/LaunchRefusalProbe.cpp': 385, 'rust/Cargo.toml': 12, 'rust/README.md': 357, 'rust/canopy-shellpack/tests/vectors/shellpack_extended_vectors.json': 2769, 'rust/canopy-shellpack/tests/vectors/shellpack_vectors.json': 1440, 'scratch/a11y_rootcause/atspi_blocker_probe.json': 41, 'scratch/a11y_rootcause/verify_rootcause_a11y.json': 84, 'scratch/a11y_rootcause/verify_stdout.json': 84, 'scratch/lacos_atomic_updates/evidence/fixture_gate_stdout.txt': 8, 'scratch/native_a11y/native_a11y_verification.json': 445, 'scratch/native_a11y_qml/atspi_native_blocker_probe.txt': 13, 'scratch/native_a11y_qml/verify_owned_a11y_qml.json': 64, 'scratch/native_build_baseline/HOST_COMMANDS.json': 102, 'scratch/native_build_baseline/SMOKE_RESULT.json': 66, 'scratch/native_dev_artifact/DEV_ARTIFACT.json': 85, 'scratch/native_display/blocker_vbox_guestprops.txt': 7, 'scratch/native_display/blocker_vbox_runningvms.txt': 1, 'scratch/native_display/probe_result.json': 428, 'scratch/native_display/probe_result_RED_base.json': 288, 'scratch/native_dock_geometry/measurements/geometry.json': 346, 'scratch/native_host_events/evidence.json': 56, 'scratch/native_launcher/plasma_launch_evidence.json': 374, 'scratch/native_launcher/synthetic_verify_report.json': 11, 'scratch/native_modern_pack/synthetic_verification.json': 331, 'scratch/native_multimonitor/fixtures.json': 906, 'scratch/native_notifications/evidence/m3_evidence.json': 106, 'scratch/native_perf/raw/canopy_idle.json': 189, 'scratch/native_perf/raw/stock_idle.json': 189, 'scratch/native_quick_controls/evidence/runtime_verdicts.json': 94, 'scratch/native_stability/raw/pilot.json': 202, 'scratch/native_stability/raw/pilot2.json': 189, 'scratch/native_stability/raw/report_stdout.txt': 23, 'scratch/native_stability/raw/soak.json': 304, 'scratch/native_stability/raw/soak_remediated.json': 462, 'scratch/native_suspend/evidence/after_observe.txt': 18, 'scratch/native_suspend/evidence/before_observe.txt': 18, 'scratch/native_suspend/evidence/runtime_verdicts.json': 104, 'scratch/native_suspend_resume/probe_readonly_output.json': 1, 'scratch/native_tasks_model/evidence/runtime_report.json': 254, 'scratch/pr749_incident/vm/vbox_correlation.txt': 13, 'scratch/pr_body.md': 128, 'tests/click_target_contract_support.py': 696, 'tests/fixtures/visual_gate/generate_fixtures.py': 324, 'tests/test_c100_acceptance_record.py': 293, 'tests/test_c100_autostart_consent_gate.py': 447, 'tests/test_c100_autostart_report_sentence.py': 380, 'tests/test_c100_badge_producer_wiring.py': 749, 'tests/test_c100_badge_registration_wiring.py': 167, 'tests/test_c100_dock_focus_outcome.py': 747, 'tests/test_c100_guest_launch_script.py': 359, 'tests/test_c100_installer_autostart_consent.py': 213, 'tests/test_c100_installer_xdg_max_path_chars.py': 102, 'tests/test_c100_menu_model.py': 820, 'tests/test_c100_merge_plan.py': 434, 'tests/test_c100_merge_train.py': 1576, 'tests/test_c100_notification_compose.py': 819, 'tests/test_c100_notification_dbus_source.py': 430, 'tests/test_c100_pr_claim_check.py': 821, 'tests/test_c100_quick_controls_affordance.py': 373, 'tests/test_c100_quick_controls_host_status.py': 1437, 'tests/test_c100_settings_target_binding.py': 397, 'tests/test_c100_state_claims.py': 304, 'tests/test_c100_state_claims_quick_controls.py': 146, 'tests/test_c100_state_matrix_wiring.py': 52, 'tests/test_c100_state_triage.py': 62, 'tests/test_c100_test_runner_fidelity.py': 736, 'tests/test_c100_visual_gate.py': 333, 'tests/test_c100_vm_preflight.py': 537, 'tests/test_c100_volume_sentence_contract.py': 605, 'tests/test_classic_click_target_contract.py': 245, 'tests/test_classic_files_trash_row.py': 167, 'tests/test_classic_interaction_semantics.py': 706, 'tests/test_classic_keyboard_sweep.py': 1367, 'tests/test_classic_quick_controls_state.py': 1115, 'tests/test_lacos_slot_transaction.py': 530, 'tools/ci/module_timings.json': 594, 'tools/qa/classic_ime_facility_probe.py': 863, 'tools/qa/classic_state_gap_probe.py': 982, 'tools/qa/launcher_rank_probe.py': 185, 'tools/qa/launcher_state_probe.py': 971, 'tools/qa/merge_train.py': 1942, 'tools/qa/pr_claim_check.py': 1241, 'tools/qa/visual_regression.py': 919, 'tools/qa/vm_preflight.py': 744}; EXPECTED_UNRULED_KINDS = frozenset({'.py', '.qml', '.cpp', '.h', '.md', '.yml', '.json', '.rs', '.toml', '.txt'}); REQUIRED_RULE_KIND = '.sh'; REQUIRED_RULE = '*.sh text eol=lf'
class ContractError(RuntimeError):
    """The contract could not be evaluated; fail closed, never skip."""
def _git(root, *args, stdin=None):
    proc = run_bounded(['git', '-C', str(root), *args], 120, input=stdin, text=False)
    if proc.returncode != 0:
        raise ContractError(
            "git " + " ".join(args) + " failed: "
            + proc.stderr.decode("utf-8", "replace").strip()
        )
    return proc.stdout
def tracked_paths(root):
    'Every tracked path, exactly as git spells it (posix separators).'; out = _git(root, 'ls-files', '-z')
    return tuple(p.decode("utf-8") for p in out.split(b"\0") if p)
def read_index_blobs(root, paths):
    """The bytes of each path's index blob -- what a commit would carry."""
    for path in paths:
        if "\n" in path or ":" in path:
            raise ContractError(f"unsupported tracked path: {path!r}")
    if not paths:
        return {}
    stdin = ''.join((f':{p}\n' for p in paths)).encode('utf-8'); out = _git(root, 'cat-file', '--batch', stdin=stdin); blobs, pos = ({}, 0)
    for path in paths:
        end = out.index(b'\n', pos); header = out[pos:end].decode('utf-8', 'replace').split(); pos = end + 1
        if header[-1] == "missing":
            raise ContractError(
                f"{path}: tracked but its index blob is missing "
                "(is the file staged and not committed?)"
            )
        if len(header) == 3 and header[1] == "blob" and header[2].isdigit():
            size = int(header[2]); blobs[path] = out[pos:pos + size]; pos += size + 1
        else:
            raise ContractError(f"{path}: index object is not a blob: {header}")
    return blobs
def suffix_of(path):
    return posixpath.splitext(posixpath.basename(path))[1].lower()
@dataclass(frozen=True)
class Violation:
    path: str; kind: str; crlf: int; bare_cr: int
    def describe(self):
        parts = []
        if self.crlf:
            parts.append(f"{self.crlf} CRLF line ending{'' if self.crlf == 1 else 's'}")
        if self.bare_cr:
            parts.append(f"{self.bare_cr} bare CR")
        return f"{self.path} ({self.kind}): " + " and ".join(parts)
@dataclass(frozen=True)
class Scan:
    tracked: tuple; text_by_kind: dict; skipped_by_kind: dict; violations: tuple; bom: tuple
    @property
    def text_total(self):
        return sum(self.text_by_kind.values())
def scan(root, kinds=TEXT_KINDS, binary_kinds=BINARY_KINDS):
    'Classify tracked files by suffix and read the text kinds as bytes.'; paths = tracked_paths(root); text, skipped, violations, bom = (Counter(), Counter(), [], []); readable = [p for p in paths if suffix_of(p) in kinds and suffix_of(p) not in binary_kinds]; blobs = read_index_blobs(root, readable)
    for path in paths:
        kind = suffix_of(path)
        if kind not in kinds or kind in binary_kinds:
            skipped[kind or "<no suffix>"] += 1
            continue
        text[kind] += 1; data = blobs[path]
        if data.startswith(UTF8_BOM):
            bom.append(path)
        crlf = data.count(b'\r\n'); bare_cr = data.count(b'\r') - crlf
        if crlf or bare_cr:
            violations.append(Violation(path, kind, crlf, bare_cr))
    return Scan(paths, dict(text), dict(skipped), tuple(violations), tuple(bom))
def parse_gitattributes(text):
    'Minimal .gitattributes reader: (pattern, {attribute: value|True}).'; rules = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split(); attributes = {}
        for field in fields[1:]:
            if "=" in field:
                name, value = field.split('=', 1); attributes[name] = value.strip().lower()
            else:
                attributes[field] = True
        rules.append((fields[0], attributes))
    return rules
def lf_kinds(rules, kinds=TEXT_KINDS):
    'Text kinds an eol=lf rule covers.'; covered = set()
    for pattern, attributes in rules:
        if attributes.get("eol") != "lf":
            continue
        if pattern == "*":
            covered.update(kinds)
        elif pattern.startswith("*.") and "/" not in pattern:
            covered.add(pattern[1:].lower())
    return covered
def attribute_errors(root, kinds=TEXT_KINDS):
    "(errors, covered kinds) for the tree's .gitattributes declaration."; path = Path(root) / '.gitattributes'
    if not path.is_file():
        return ([" .gitattributes is missing: no line-ending rule is declared".strip()], set())
    covered = lf_kinds(parse_gitattributes(path.read_text(encoding='utf-8')), kinds); errors = []
    if REQUIRED_RULE_KIND not in covered:
        errors.append(f'.gitattributes must declare `{REQUIRED_RULE}`: a shell script with CRLF cannot run under GNU bash')
    return errors, covered
def audit(result, covered, allowlist=ALLOWLIST, ledger=None):
    '(errors, notes) for a scan against the declared rules and the ledger.'; ledger = LEGACY_CRLF_DEBT if ledger is None else ledger; errors, notes = ([], []); tracked = set(result.tracked); reasons = {}
    for path, reason in allowlist:
        reasons[path] = reason
        if path not in tracked:
            errors.append(f"allowlisted file is missing from the tree: {path} ({reason})")
    for violation in result.violations:
        if violation.kind in covered:
            errors.append(f'{violation.describe()}: kind {violation.kind} declares eol=lf, so LF is mandatory')
        elif violation.path in reasons:
            notes.append(f"allowed CRLF: {violation.describe()} -- {reasons[violation.path]}")
        elif violation.bare_cr:
            errors.append(f"{violation.describe()}: a bare CR is never a line ending in text")
        elif violation.path in ledger:
            pinned = ledger[violation.path]
            if violation.crlf > pinned:
                errors.append(f'{violation.describe()}: pinned legacy debt is {pinned} line(s); a CRLF file may only shrink')
            else:
                notes.append(f"legacy CRLF debt: {violation.describe()} (pinned {pinned})")
        else:
            errors.append(f'{violation.describe()}: new CRLF in {violation.kind}; commit it with LF only')
    seen = {v.path for v in result.violations}
    for path in sorted(set(ledger) - seen):
        notes.append(f"prunable debt entry: {path} is now LF; delete it from LEGACY_CRLF_DEBT")
    return errors, notes
class GitFixture:
    """A throwaway repository whose index holds the fixture bytes."""
    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix='canopy-eol-')); _git(self.root, 'init', '-q'); _git(self.root, 'config', 'core.autocrlf', 'false')
    def write(self, relative, data):
        path = self.root / relative; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data.encode('utf-8') if isinstance(data, str) else data)
        return path
    def stage(self, *paths):
        _git(self.root, "add", "-A", "--", *(paths or (".",)))
        return self
    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        self.close()
class FixtureContractTests(unittest.TestCase):
    """The contract proves itself on temporary git fixtures."""
    def _check_test_clean_tree_passes_and_counts_by_kind(self):
        with GitFixture() as repo:
            repo.write('module.py', "print('ok')\n"); repo.write('deploy.sh', '#!/usr/bin/env bash\necho ok\n'); repo.write('README.md', '# Title\n'); repo.write('icon.png', b'\x89PNG\r\n\x1a\n'); repo.write('build.log', 'noise\r\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); errors, covered = attribute_errors(repo.root); gate_errors, notes = audit(result, covered, allowlist=(), ledger={})
        eqs(self, (lambda: result.tracked.__len__(), lambda: 6)); eqs(self, (lambda: result.text_by_kind, lambda: {'.py': 1, '.sh': 1, '.md': 1})); eqs(self, (lambda: result.skipped_by_kind, lambda: {'.png': 1, '.log': 1, '<no suffix>': 1})); eqs(self, (lambda: result.violations, lambda: ())); eqs(self, (lambda: result.bom, lambda: ())); eqs(self, (lambda: errors, lambda: [])); ins(self, (lambda: '.sh', lambda: covered)); eqs(self, (lambda: gate_errors, lambda: [])); eqs(self, (lambda: notes, lambda: []))
    def _check_test_crlf_script_fails_naming_file_and_line_count(self):
        with GitFixture() as repo:
            # The script is staged BEFORE the rule exists: `*.sh text eol=lf`
            # normalises at add time, so a CRLF blob can only predate the
            # rule, be written by a tool that bypasses filters, or come from a
            # host ignoring it. That blob is exactly what the gate must catch.
            repo.write('deploy.sh', '#!/usr/bin/env bash\r\necho one\r\necho two\r\necho three\n'); repo.stage(); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage('.gitattributes'); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, _ = audit(result, covered, allowlist=(), ledger={})
        eqs(self, (lambda: len(result.violations), lambda: 1)); violation = result.violations[0]; eqs(self, (lambda: violation.path, lambda: 'deploy.sh')); eqs(self, (lambda: violation.crlf, lambda: 3)); eqs(self, (lambda: len(gate_errors), lambda: 1)); ins(self, (lambda: 'deploy.sh', lambda: gate_errors[0])); ins(self, (lambda: '3 CRLF line endings', lambda: gate_errors[0])); ins(self, (lambda: 'eol=lf', lambda: gate_errors[0]))
    def _check_test_crlf_outside_a_rule_is_a_new_violation(self):
        with GitFixture() as repo:
            repo.write('module.py', 'x = 1\r\ny = 2\r\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, _ = audit(result, covered, allowlist=(), ledger={})
        eqs(self, (lambda: len(gate_errors), lambda: 1)); ins(self, (lambda: 'module.py', lambda: gate_errors[0])); ins(self, (lambda: 'new CRLF in .py', lambda: gate_errors[0])); eqs(self, (lambda: result.violations[0].crlf, lambda: 2))
    def _check_test_bom_is_reported_and_does_not_fail(self):
        with GitFixture() as repo:
            repo.write('bom_module.py', UTF8_BOM + b'value = 1\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, _ = audit(result, covered, allowlist=(), ledger={})
        eqs(self, (lambda: result.bom, lambda: ('bom_module.py',))); eqs(self, (lambda: result.violations, lambda: ())); eqs(self, (lambda: gate_errors, lambda: []))
    def _check_test_bom_does_not_mask_crlf(self):
        with GitFixture() as repo:
            repo.write('bom_module.py', UTF8_BOM + b'value = 1\r\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, _ = audit(result, covered, allowlist=(), ledger={})
        eqs(self, (lambda: result.bom, lambda: ('bom_module.py',))); eqs(self, (lambda: len(gate_errors), lambda: 1)); ins(self, (lambda: 'bom_module.py', lambda: gate_errors[0]))
    def _check_test_binary_suffix_is_skipped_not_read(self):
        with GitFixture() as repo:
            repo.write('shot.png', b'\x89PNG\r\n\x1a\n\r\n\r\n'); repo.write('pack.kpackage', b'\r\n'); repo.write('module.py', 'x = 1\n'); repo.stage(); result = scan(repo.root)
        eqs(self, (lambda: result.violations, lambda: ())); eqs(self, (lambda: result.text_by_kind, lambda: {'.py': 1})); eqs(self, (lambda: result.skipped_by_kind, lambda: {'.png': 1, '.kpackage': 1}))
    def _check_test_allowlisted_crlf_fixture_is_tolerated(self):
        with GitFixture() as repo:
            repo.write('tests/fixtures/windows/notes.txt', 'one\r\ntwo\r\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, notes = audit(result, covered, allowlist=(('tests/fixtures/windows/notes.txt', 'Windows Notepad fixture'),), ledger={})
        eqs(self, (lambda: gate_errors, lambda: [])); eqs(self, (lambda: len(notes), lambda: 1)); ins(self, (lambda: 'allowed CRLF', lambda: notes[0])); ins(self, (lambda: 'Windows Notepad fixture', lambda: notes[0]))
    def _check_test_missing_allowlist_entry_fails(self):
        with GitFixture() as repo:
            repo.write('tests/fixtures/windows/notes.txt', 'one\r\ntwo\r\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, _ = audit(result, covered, allowlist=(('tests/fixtures/windows/gone.txt', 'Windows CRLF fixture'),), ledger={})
        messages = ' | '.join(gate_errors); ins(self, (lambda: 'allowlisted file is missing from the tree', lambda: messages)); ins(self, (lambda: 'gone.txt', lambda: messages)); ins(self, (lambda: 'new CRLF in .txt', lambda: messages))
    def _check_test_allowlist_cannot_exempt_a_declared_kind(self):
        with GitFixture() as repo:
            repo.write('deploy.sh', '#!/usr/bin/env bash\r\n'); repo.stage(); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage('.gitattributes'); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, _ = audit(result, covered, allowlist=(('deploy.sh', 'pretend fixture'),), ledger={})
        eqs(self, (lambda: len(gate_errors), lambda: 1)); ins(self, (lambda: 'eol=lf', lambda: gate_errors[0]))
    def _check_test_missing_gitattributes_fails(self):
        with GitFixture() as repo:
            repo.write('module.py', 'x = 1\n'); repo.stage(); errors, covered = attribute_errors(repo.root)
        eqs(self, (lambda: len(errors), lambda: 1)); ins(self, (lambda: '.gitattributes is missing', lambda: errors[0])); eqs(self, (lambda: covered, lambda: set()))
    def _check_test_gitattributes_must_declare_the_sh_rule(self):
        for body in ("*.py text eol=lf\n", "*.sh text eol=crlf\n", "*.sh text\n"):
            with self.subTest(body=body):
                with GitFixture() as repo:
                    repo.write('module.py', 'x = 1\n'); repo.write('.gitattributes', body); repo.stage(); errors, covered = attribute_errors(repo.root)
                self.assertEqual(len(errors), 1); self.assertIn(REQUIRED_RULE, errors[0]); self.assertNotIn('.sh', covered)
    def _check_test_crlf_rule_is_read_and_unruled_kinds_reported(self):
        with GitFixture() as repo:
            repo.write('a.py', 'x = 1\n'); repo.write('b.md', '# b\n'); repo.write('c.json', '{}\n'); repo.write('d.sh', '#!/usr/bin/env bash\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); errors, covered = attribute_errors(repo.root)
        eqs(self, (lambda: errors, lambda: [])); eqs(self, (lambda: covered, lambda: {'.sh'})); eqs(self, (lambda: sorted(set(result.text_by_kind) - covered), lambda: ['.json', '.md', '.py']))
    def _check_test_ledger_pins_debt_and_fails_growth(self):
        with GitFixture() as repo:
            repo.write('legacy.py', 'a = 1\r\nb = 2\r\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); _, covered = attribute_errors(repo.root); pinned_errors, pinned_notes = audit(result, covered, allowlist=(), ledger={'legacy.py': 2}); grown_errors, _ = audit(result, covered, allowlist=(), ledger={'legacy.py': 1})
        eqs(self, (lambda: pinned_errors, lambda: [])); eqs(self, (lambda: len(pinned_notes), lambda: 1)); ins(self, (lambda: 'legacy CRLF debt', lambda: pinned_notes[0])); eqs(self, (lambda: len(grown_errors), lambda: 1)); ins(self, (lambda: 'pinned legacy debt is 1', lambda: grown_errors[0]))
    def _check_test_improved_ledger_entry_is_prunable_not_a_failure(self):
        with GitFixture() as repo:
            repo.write('legacy.py', 'a = 1\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, notes = audit(result, covered, allowlist=(), ledger={'legacy.py': 2})
        eqs(self, (lambda: gate_errors, lambda: [])); eqs(self, (lambda: len(notes), lambda: 1)); ins(self, (lambda: 'prunable debt entry', lambda: notes[0]))
    def _check_test_bare_cr_is_a_violation(self):
        with GitFixture() as repo:
            repo.write('module.py', 'a = 1\rb = 2\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); result = scan(repo.root); _, covered = attribute_errors(repo.root); gate_errors, _ = audit(result, covered, allowlist=(), ledger={'module.py': 1})
        eqs(self, (lambda: result.violations[0].bare_cr, lambda: 1)); eqs(self, (lambda: result.violations[0].crlf, lambda: 0)); eqs(self, (lambda: len(gate_errors), lambda: 1)); ins(self, (lambda: 'bare CR', lambda: gate_errors[0]))
    def _check_test_committed_bytes_are_read_not_the_worktree(self):
        # A developer normalises the file on disk and forgets to re-stage: the
        # index still carries CRLF, so the gate must stay red.
        with GitFixture() as repo:
            path = repo.write('module.py', 'a = 1\r\nb = 2\r\n'); repo.write('.gitattributes', REQUIRED_RULE + '\n'); repo.stage(); path.write_bytes(b'a = 1\nb = 2\n'); result = scan(repo.root)
        eqs(self, (lambda: len(result.violations), lambda: 1)); eqs(self, (lambda: result.violations[0].crlf, lambda: 2))
    def test_all_reclaimed_checks(self):
        for name in ('test_clean_tree_passes_and_counts_by_kind', 'test_crlf_script_fails_naming_file_and_line_count', 'test_crlf_outside_a_rule_is_a_new_violation', 'test_bom_is_reported_and_does_not_fail', 'test_bom_does_not_mask_crlf', 'test_binary_suffix_is_skipped_not_read', 'test_allowlisted_crlf_fixture_is_tolerated', 'test_missing_allowlist_entry_fails', 'test_allowlist_cannot_exempt_a_declared_kind', 'test_missing_gitattributes_fails', 'test_gitattributes_must_declare_the_sh_rule', 'test_crlf_rule_is_read_and_unruled_kinds_reported', 'test_ledger_pins_debt_and_fails_growth', 'test_improved_ledger_entry_is_prunable_not_a_failure', 'test_bare_cr_is_a_violation', 'test_committed_bytes_are_read_not_the_worktree'):
            with self.subTest(check=name):
                getattr(self, '_check_' + name)()
class RealTreeContractTests(unittest.TestCase):
    """The audited tree: counts, declarations, coverage gaps and the gate."""
    @classmethod
    def setUpClass(cls):
        cls.result = scan(ROOT); cls.attribute_errors, cls.covered = attribute_errors(ROOT)
    def _check_test_every_tracked_file_is_classified(self):
        result = self.result; eqs(self, (lambda: len(result.tracked), lambda: len(set(result.tracked)))); eqs(self, (lambda: result.text_total + sum(result.skipped_by_kind.values()), lambda: len(result.tracked))); gt(self, (lambda: result.text_total, lambda: 1000))
        for kind in (".py", ".sh", ".md", ".json", ".txt", ".qml", ".cpp", ".h", ".rs", ".yml", ".toml"):
            self.assertGreater(result.text_by_kind.get(kind, 0), 0, kind)
        print('\nline-ending scan: %d tracked, %d text, skipped %s' % (len(result.tracked), result.text_total, dict(sorted(result.skipped_by_kind.items())))); print('text files by kind: %s' % dict(sorted(result.text_by_kind.items())))
    def _check_test_real_gitattributes_declares_the_sh_rule(self):
        eqs(self, (lambda: self.attribute_errors, lambda: [])); ins(self, (lambda: '.sh', lambda: self.covered)); tru(self, lambda: (ROOT / '.gitattributes').is_file()); ins(self, (lambda: REQUIRED_RULE, lambda: (ROOT / '.gitattributes').read_text(encoding='utf-8')))
    def _check_test_real_unruled_kinds_are_reported(self):
        gaps = frozenset(set(self.result.text_by_kind) - self.covered); notin(self, (lambda: '.sh', lambda: gaps)); print('\ntext kinds with no eol=lf rule: %s' % sorted(gaps)); eqs3(self, (lambda: gaps, lambda: EXPECTED_UNRULED_KINDS, lambda: "A text kind's eol coverage changed. Add the rule to .gitattributes and shrink EXPECTED_UNRULED_KINDS, or extend it because a new unruled kind appeared."))
    def _check_test_real_tree_has_no_new_crlf(self):
        gate_errors, notes = audit(self.result, self.covered)
        for note in notes:
            if note.startswith("prunable"):
                print("\n" + note)
        if gate_errors:
            print('\nCRLF files in the real tree:\n  ' + '\n  '.join(sorted((v.describe() for v in self.result.violations))))
        eqs3(self, (lambda: gate_errors, lambda: [], lambda: 'Committed CRLF text files. Fix the file or, for pre-gate debt, lower its LEGACY_CRLF_DEBT row: ' + ' | '.join(gate_errors)))
    def _check_test_real_tree_scripts_are_lf(self):
        scripts = [v for v in self.result.violations if v.kind == '.sh']; eqs(self, (lambda: scripts, lambda: [])); gt(self, (lambda: self.result.text_by_kind.get('.sh', 0), lambda: 0))
    def _check_test_real_allowlist_entries_exist(self):
        for path, reason in ALLOWLIST:
            self.assertTrue(reason.strip(), path); self.assertIn(path, set(self.result.tracked))
    def _check_test_real_bom_inventory_is_reported(self):
        print("\nUTF-8 BOM files (reported, not failed): %s" % list(self.result.bom))
        for path in self.result.bom:
            data = read_index_blobs(ROOT, [path])[path]; self.assertTrue(data.startswith(UTF8_BOM)); self.assertNotIn(b'\r\n', data, path)
    def test_all_reclaimed_checks(self):
        for name in ('test_every_tracked_file_is_classified', 'test_real_gitattributes_declares_the_sh_rule', 'test_real_unruled_kinds_are_reported', 'test_real_tree_has_no_new_crlf', 'test_real_tree_scripts_are_lf', 'test_real_allowlist_entries_exist', 'test_real_bom_inventory_is_reported'):
            with self.subTest(check=name):
                getattr(self, '_check_' + name)()
if __name__ == "__main__":
    unittest.main(verbosity=2)
