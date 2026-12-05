"""Dispositions for the six gates nothing had ever run (#1077 follow-up).

#1077 counted 43 gates and found six with no caller of any kind: not a
workflow, not ``check_foundation.py``, not another tool, not even a test.
This module is the executable record of what happened to each one:

* ``tools/kinoite/validate_evidence.py`` is retired. It asserted upstream
  quote fidelity for an archived ``DO_NOT_USE_HISTORICAL_ONLY`` document,
  and its one behavioural claim (the installer plan is a dry run that needs no
  privilege) is already asserted by ``tests/test_mint_install_recovery_plan``.
* the other five are wired into ``tools/check_foundation.py``, so the
  ``foundation`` workflow job runs them on every push.

Two of them could not pass as committed, and the repairs are asserted here:
the app-isolation gate carried two ``git diff <frozen base>`` scope checks
that can never pass again after the branch merged, and the backup-recovery
gate crashed with ``ImportError`` when run exactly as its docstring said.

The negative controls keep this file honest: dropping a gate from the
``check_foundation`` registry, or pointing it at a script that fails, must
make these tests fail rather than pass vacuously.
"""
from __future__ import annotations

import functools
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import check_foundation  # noqa: E402  # type: ignore[import-not-found]
from tools import doctor  # noqa: E402  # type: ignore[import-not-found]

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Every gate #1077 found without a caller, and where it went. ``WIRED`` maps
# the script to the argv tail the foundation stage passes it.
WIRED = {
    "tools/lacos_atomic_updates/fixture_gate.py": (),
    "tools/lacos_app_isolation/run_contract_checks.py": (),
    "tools/lacos_backup_recovery/run_contract_checks.py": (),
    "tools/lacos_software_center/check_center.py": ("verify",),
    "tools/lacos_sources/check_sources.py": ("verify",),
}
RETIRED = ("tools/kinoite/validate_evidence.py",)
GATE_TIMEOUT = 180


def wired_scripts(gates) -> dict:
    """Map each registry entry's script to its argv tail."""
    return {script: tuple(arguments) for _label, script, arguments in gates}


def unregistered(gates, expected=WIRED) -> list:
    """Gates expected in the registry but absent from it."""
    present = wired_scripts(gates)
    return sorted(set(expected) - set(present))


@functools.lru_cache(maxsize=None)
def gate_run(script: str):
    """Run one wired gate exactly the way the foundation stage runs it."""
    completed = run_required(
        [sys.executable, str(ROOT / script)], GATE_TIMEOUT, cwd=str(ROOT),
        label="gate " + script,
    )
    return (completed.returncode, completed.stdout, completed.stderr)


def gate_exit_code(script: str) -> int:
    return gate_run(script)[0]


@functools.lru_cache(maxsize=None)
def doctor_inventory():
    """The doctor's real gate inventory for this worktree."""
    context = doctor.Context(
        repo_root=ROOT,
        home=ROOT,
        fs=doctor.HostFilesystem(),
        run=lambda argv, timeout: doctor.CommandResult(127, "", "not run", missing=True),
        python_version=(3, 12, 0),
        executable=sys.executable,
        elevated=False,
        now=0.0,
        lock_path=ROOT / "build.lock",
        vm_key=ROOT / "key",
        lock_reader=lambda path: ("absent", "no build lock"),
    )
    return doctor.gate_inventory(context)


def entry_for(script: str):
    for entry in doctor_inventory():
        if entry.path == script:
            return entry
    return None


class DispositionTests(unittest.TestCase):
    """One test per gate: wired, or retired, and recorded that way."""

    def test_atomic_update_fixture_gate_is_wired(self):
        self.assertEqual(wired_scripts(check_foundation.GATES).get(
            "tools/lacos_atomic_updates/fixture_gate.py"), ())
        self.assertEqual(gate_exit_code("tools/lacos_atomic_updates/fixture_gate.py"), 0)

    def test_app_isolation_contract_gate_is_wired(self):
        self.assertEqual(wired_scripts(check_foundation.GATES).get(
            "tools/lacos_app_isolation/run_contract_checks.py"), ())
        self.assertEqual(gate_exit_code("tools/lacos_app_isolation/run_contract_checks.py"), 0)

    def test_backup_recovery_contract_gate_is_wired(self):
        self.assertEqual(wired_scripts(check_foundation.GATES).get(
            "tools/lacos_backup_recovery/run_contract_checks.py"), ())
        self.assertEqual(gate_exit_code("tools/lacos_backup_recovery/run_contract_checks.py"), 0)

    def test_software_center_gate_is_wired_with_verify(self):
        self.assertEqual(wired_scripts(check_foundation.GATES).get(
            "tools/lacos_software_center/check_center.py"), ("verify",))

    def test_sources_gate_is_wired_with_verify(self):
        self.assertEqual(wired_scripts(check_foundation.GATES).get(
            "tools/lacos_sources/check_sources.py"), ("verify",))

    def test_kinoite_evidence_gate_is_retired(self):
        self.assertFalse((ROOT / RETIRED[0]).exists(),
                         "the retired kinoite evidence gate is back on disk")
        self.assertIsNone(entry_for(RETIRED[0]),
                          "a retired gate must not linger in the doctor inventory")

    def test_every_wired_gate_exists_and_is_registered(self):
        self.assertEqual(unregistered(check_foundation.GATES), [])
        for script in WIRED:
            self.assertTrue((ROOT / script).is_file(), script)


class RepairTests(unittest.TestCase):
    """The two gates that failed when first executed, and why they no longer do."""

    def test_app_isolation_gate_dropped_its_frozen_base_scope_checks(self):
        source = (ROOT / "tools/lacos_app_isolation/run_contract_checks.py").read_text(
            encoding="utf-8")
        # These two checks diffed the whole tree against a base commit from the
        # branch that introduced the gate. After that branch merged, every
        # sibling merge lands in the diff, so both could only ever be False.
        for dead in ("BASE_SHA", "owned_paths_only", "no_test_tree_modification",
                     "git\", \"diff"):
            self.assertNotIn(dead, source, dead)

    def test_app_isolation_gate_reports_only_live_checks(self):
        returncode, stdout, _stderr = gate_run(
            "tools/lacos_app_isolation/run_contract_checks.py")
        self.assertEqual(returncode, 0, stdout)
        self.assertIn("failed_names=none", stdout)

    def test_backup_gate_runs_as_the_script_its_docstring_documents(self):
        # It used to be a package-relative import, so the documented
        # `python tools/lacos_backup_recovery/run_contract_checks.py` raised
        # ImportError: attempted relative import with no known parent package.
        returncode, _stdout, stderr = gate_run(
            "tools/lacos_backup_recovery/run_contract_checks.py")
        self.assertEqual(returncode, 0, stderr)
        self.assertNotIn("ImportError", stderr)

    def test_retired_gate_planner_claim_is_covered_elsewhere(self):
        # The only user-visible assertion the kinoite gate made about Canopy
        # itself: the install plan is a dry run that performs nothing and needs
        # no privilege. A discovered test already owns that claim.
        source = (ROOT / "tests/test_mint_install_recovery_plan.py").read_text(
            encoding="utf-8")
        self.assertIn('plan["performs_changes"], False', source)
        self.assertIn('plan["privileged"], False', source)


class FoundationStageTests(unittest.TestCase):
    """The registry is a step list, and a bad entry fails rather than skips."""

    def test_foundation_runs_every_wired_gate_green(self):
        with tempfile.TemporaryDirectory() as directory:
            log_dir = Path(directory)
            for step in check_foundation.gate_steps(ROOT):
                result = check_foundation.run_step(step, cwd=ROOT, log_dir=log_dir)
                self.assertEqual(result.returncode, 0,
                                 "%s: %s" % (step.name, result.output[-800:]))

    def test_foundation_registry_covers_every_wired_gate(self):
        self.assertEqual(unregistered(check_foundation.GATES), [])
        self.assertEqual(len(check_foundation.GATES), len(WIRED))

    def test_foundation_steps_include_one_step_per_gate(self):
        steps = check_foundation.foundation_steps(ROOT)
        named = {step.name: step for step in steps}
        for label, script, arguments in check_foundation.GATES:
            step = named.get("gate: " + label)
            self.assertIsNotNone(step, label)
            self.assertEqual(step.kind, "cli")
            self.assertEqual(Path(step.argv[1]), ROOT / script)
            self.assertEqual(tuple(step.argv[2:]), tuple(arguments))

    def test_foundation_runner_reports_a_failing_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tools").mkdir()
            gate = root / "tools/failing_gate.py"
            gate.write_text("raise SystemExit(3)\n", encoding="utf-8")
            step = check_foundation.Step(
                "gate: failing", (sys.executable, str(gate)))
            result = check_foundation.run_step(step, cwd=root)
        self.assertEqual(result.returncode, 3, result.output)

    def test_foundation_runner_reports_a_removed_gate_script(self):
        # Negative control for deletion: a registry entry whose script is gone
        # must fail the step instead of being skipped silently.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            step = check_foundation.Step(
                "gate: gone", (sys.executable, str(root / "tools/gone_gate.py")))
            result = check_foundation.run_step(step, cwd=root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("gone_gate.py", result.output)

    def test_registry_negative_control_detects_a_removed_gate(self):
        trimmed = tuple(entry for entry in check_foundation.GATES
                        if entry[1] != "tools/lacos_sources/check_sources.py")
        self.assertEqual(unregistered(check_foundation.GATES), [])
        self.assertEqual(unregistered(trimmed),
                         ["tools/lacos_sources/check_sources.py"])


class DoctorInventoryTests(unittest.TestCase):
    """Doctor's own verdict on the six: no orphans left."""

    def test_doctor_reports_zero_gates_without_a_caller(self):
        orphans = [entry.path for entry in doctor_inventory()
                   if entry.status == doctor.FAIL]
        self.assertEqual(orphans, [])

    def test_doctor_names_check_foundation_as_the_caller(self):
        for script in WIRED:
            entry = entry_for(script)
            self.assertIsNotNone(entry, script)
            self.assertEqual(entry.status, doctor.PASS, entry.detail)
            self.assertEqual(entry.foundation, ("tools/check_foundation.py",))

    def test_doctor_gate_summary_is_not_a_failure(self):
        context = doctor.Context(
            repo_root=ROOT, home=ROOT, fs=doctor.HostFilesystem(),
            run=lambda argv, timeout: doctor.CommandResult(127, "", "not run", missing=True),
            python_version=(3, 12, 0), executable=sys.executable, elevated=False,
            now=0.0, lock_path=ROOT / "build.lock", vm_key=ROOT / "key",
            lock_reader=lambda path: ("absent", "no build lock"),
        )
        rows = doctor.check_gates(context)
        self.assertNotEqual(rows[0].status, doctor.FAIL, rows[0].detail)
        self.assertFalse([row for row in rows if row.status == doctor.FAIL])


if __name__ == "__main__":
    unittest.main()
