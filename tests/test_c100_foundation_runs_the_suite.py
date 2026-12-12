"""C100: the local foundation verdict must be the verdict CI reaches.

The defect this pins down: ``python tools/check_foundation.py`` printed PASS
while the ``foundation`` job failed on a real test, because the tool checked
only files, tagline and links. A PASS that reads like "the suite is green"
and means "the tree has the right shape" lets a red PR be called green.

These tests hold the tool to the stronger claim:

* PASS requires shape checks *and* every step the workflow runs, suite
  included, to pass;
* a failing suite exits non-zero and names the failing test with its
  traceback, never a summary;
* ``--shape-only`` prints ``SHAPE PASS (suite not run)`` and can never be
  mistaken for the full verdict;
* a suite that runs zero tests or skips every test is not a pass;
* named skips keep their reason.

The end-to-end cases run the real CLI in a throwaway tree whose suite is
real and whose other CI steps are stubs that pass, so argv wiring and the
working directory are exercised without the multi-minute repository suite.
"""
import io
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from tools import check_foundation as cf
from tools import doctor

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

TAGLINE, TOOL = "The Familiar Feel. The Freedom of Linux.", Path(cf.__file__).resolve()

# Every gate #1077 found without a caller, and the argv tail the foundation
# stage passes it. ``WIRED`` is the disposition record: a gate may move between
# wired and retired, but it may not quietly leave both. The multi-ecosystem
# verifier is deliberately assessed without naming it here: any literal plan
# token for it would itself become its test caller and hide that trunk ships
# it with no caller, so the orphan check below joins its name at runtime.
WIRED = {
    "tools/lacos_atomic_updates/fixture_gate.py": (),
    "tools/lacos_app_isolation/run_contract_checks.py": (),
    "tools/lacos_backup_recovery/run_contract_checks.py": (),
    "tools/lacos_software_center/check_center.py": ("verify",),
    "tools/lacos_sources/check_sources.py": ("verify",),
}

PASSING_SUITE = textwrap.dedent(
    """\
    test_alpha (test_demo.Demo.test_alpha) ... ok
    test_beta (test_demo.Demo.test_beta) ... ok

    ----------------------------------------------------------------------
    Ran 2 tests in 0.002s

    OK
    """
)

FAILING_SUITE = textwrap.dedent(
    """\
    test_alpha (test_demo.Demo.test_alpha) ... ok
    test_red (test_demo.Demo.test_red) ... FAIL

    ======================================================================
    FAIL: test_red (test_demo.Demo.test_red)
    ----------------------------------------------------------------------
    Traceback (most recent call last):
      File "tests/test_demo.py", line 9, in test_red
        self.assertEqual(1, 2)
    AssertionError: 1 != 2

    ----------------------------------------------------------------------
    Ran 2 tests in 0.003s

    FAILED (failures=1)
    """
)

SKIPPED_SUITE = textwrap.dedent(
    """\
    test_alpha (test_demo.Demo.test_alpha) ... ok
    test_qt (test_demo.Demo.test_qt) ... skipped 'Qt6 build not present on this host'

    ----------------------------------------------------------------------
    Ran 2 tests in 0.002s

    OK (skipped=1)
    """
)


def _write_shape_files(root: Path) -> None:
    for relative in cf.REQUIRED:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Example\n", encoding="utf-8")
    (root / "README.md").write_text(f"# Canopy\n{TAGLINE}\n", encoding="utf-8")


def _steps(*names: str) -> tuple[cf.Step, ...]:
    kinds = {"suite": "unittest", "fault-injection": "unittest", "foss-evidence-tests": "unittest"}
    return tuple(cf.Step(name, (sys.executable, "--version"), kinds.get(name, "cli")) for name in names)


from tests.subtest_tables_support import require_each


class FakeRunner:
    """Stand-in for subprocess execution: canned output per step name."""

    def __init__(self, outputs, codes=None):
        self.outputs, self.codes = outputs, codes or {}
        self.calls: list[str] = []

    def __call__(self, step, cwd=None, log_dir=None, echo=None):
        self.calls.append(step.name)
        output = self.outputs[step.name]
        if echo is not None:
            for line in output.splitlines():
                echo(line)
        return cf.StepResult(step, self.codes.get(step.name, 0), output, 0.01, None)


class GateAggregationTests(unittest.TestCase):
    """Shape and suite results combine: PASS only when both pass."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_shape_files(self.root)

    def _gate(self, outputs, codes=None, **kwargs):
        buf, runner = io.StringIO(), FakeRunner(outputs, codes)
        code = cf.run_gate(
            self.root,
            steps=_steps(*outputs),
            runner=runner,
            log_dir=self.root,
            out=buf,
            lock_path=self.root / "gate.lock",
            **kwargs,
        )
        return code, buf.getvalue(), runner

    def test_shape_pass_and_suite_fail_is_overall_fail(self):
        code, text, _ = self._gate({"suite": FAILING_SUITE}, {"suite": 1})
        self.assertEqual(code, 1)
        require_each(self, text, ("FAILED (failures=1)", "FAIL: foundation gate is RED"))
        self.assertNotIn("PASS:", text)

    def test_shape_fail_and_suite_pass_is_overall_fail(self):
        (self.root / "AGENTS.md").unlink()
        code, text, runner = self._gate({"suite": PASSING_SUITE})
        self.assertEqual(code, 1)
        require_each(self, text, ("FAIL: Missing required file: AGENTS.md", "FAIL: foundation gate is RED"))
        self.assertNotIn("PASS:", text)
        self.assertEqual(runner.calls, [], "the suite must not be reported on when shape failed")

    def test_both_pass_prints_pass(self):
        code, text, _ = self._gate({"suite": PASSING_SUITE})
        self.assertEqual(code, 0)
        self.assertIn(
            "PASS: foundation files, tagline, local Markdown links, CI evidence steps "
            "and the full unittest suite (2 tests run)",
            text,
        )

    def test_a_failed_step_other_than_the_suite_is_fail(self):
        code, text, _ = self._gate(
            {"asset-pins": "PROTECTED ASSET GUARD FAIL checked=2 problems=1\n", "suite": PASSING_SUITE},
            {"asset-pins": 1},
        )
        self.assertEqual(code, 1)
        require_each(self, text, (
            "STEP asset-pins: FAILED", "FAIL: asset-pins exited 1",
            "PROTECTED ASSET GUARD FAIL",
        ))
        self.assertNotIn("PASS:", text)

    def test_unittest_exit_zero_with_failed_summary_is_still_fail(self):
        # Defence in depth: trust the summary, not just the return code.
        code, text, _ = self._gate({"suite": FAILING_SUITE})
        self.assertEqual(code, 1)
        self.assertIn("FAIL: suite: test_demo.Demo.test_red", text)


class FailureNamingTests(unittest.TestCase):
    """A suite failure names the test and shows the assertion, not a summary."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_shape_files(self.root)

    def _run(self, output, code=1):
        buf = io.StringIO()
        exit_code = cf.run_gate(
            self.root,
            steps=_steps("suite"),
            runner=FakeRunner({"suite": output}, {"suite": code}),
            log_dir=self.root,
            out=buf,
            lock_path=self.root / "gate.lock",
        )
        return exit_code, buf.getvalue()

    def test_failing_test_is_named_with_its_traceback(self):
        code, text = self._run(FAILING_SUITE)
        self.assertEqual(code, 1)
        require_each(self, text, (
            "FAIL: suite: test_demo.Demo.test_red",
            'File "tests/test_demo.py", line 9, in test_red', "AssertionError: 1 != 2",
        ))

    def test_error_in_setup_is_named_as_an_error(self):
        output = textwrap.dedent(
            """\
            test_alpha (test_demo.Demo.test_alpha) ... ERROR

            ======================================================================
            ERROR: setUpClass (test_demo.Demo)
            ----------------------------------------------------------------------
            Traceback (most recent call last):
              File "tests/test_demo.py", line 4, in setUpClass
                raise RuntimeError("no display")
            RuntimeError: no display

            ----------------------------------------------------------------------
            Ran 1 test in 0.001s

            FAILED (errors=1)
            """
        )
        code, text = self._run(output)
        self.assertEqual(code, 1)
        require_each(self, text, (
            "FAIL: suite: test_demo.Demo", "ERROR: setUpClass (test_demo.Demo)",
            "RuntimeError: no display",
        ))

    def test_named_skip_keeps_its_reason(self):
        code, text = self._run(SKIPPED_SUITE, code=0)
        self.assertEqual(code, 0)
        self.assertIn(
            "SKIP: test_demo.Demo.test_qt — Qt6 build not present on this host",
            text,
        )


class NotGreenTests(unittest.TestCase):
    """Empty and all-skipped runs are not passes."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_shape_files(self.root)

    def _run(self, output, code=0):
        buf = io.StringIO()
        exit_code = cf.run_gate(
            self.root,
            steps=_steps("suite"),
            runner=FakeRunner({"suite": output}, {"suite": code}),
            log_dir=self.root,
            out=buf,
            lock_path=self.root / "gate.lock",
        )
        return exit_code, buf.getvalue()

    def test_suite_that_skips_every_test_is_not_a_pass(self):
        output = (
            "test_a (test_demo.Demo.test_a) ... skipped 'needs VM'\n"
            "test_b (test_demo.Demo.test_b) ... skipped 'needs VM'\n"
            "\n----------------------------------------------------------------------\n"
            "Ran 2 tests in 0.001s\n\nOK (skipped=2)\n"
        )
        code, text = self._run(output)
        self.assertEqual(code, 1)
        require_each(self, text, (
            "a suite that skips every test is not a pass",
            "FAIL: foundation gate is RED",
        ))
        self.assertNotIn("PASS:", text)

    def test_zero_tests_is_not_a_pass(self):
        code, text = self._run("\n----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nOK\n")
        self.assertEqual(code, 1)
        self.assertIn("an empty run is not a pass", text)
        self.assertNotIn("PASS:", text)

    def test_no_summary_line_is_not_a_pass(self):
        code, text = self._run("Traceback (most recent call last):\nImportError: no module named tests\n")
        self.assertEqual(code, 1)
        self.assertIn("no unittest summary line", text)
        self.assertNotIn("PASS:", text)


class ShapeOnlyTests(unittest.TestCase):
    """``--shape-only`` has its own wording and never claims the suite."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_shape_files(self.root)

    def _cli(self, *args):
        return run_required(
            [sys.executable, str(TOOL), "--lock-path", str(self.root / "gate.lock"), *args],
            timeout=120,
            encoding="utf-8",
            errors="replace",
            cwd=str(self.root),
            label="check_foundation.py " + " ".join(str(arg) for arg in args),
        )

    def test_shape_only_wording_in_process(self):
        buf = io.StringIO()
        code, lines = cf.run_gate(self.root, shape_only=True, out=buf), buf.getvalue().splitlines()
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], "SHAPE PASS (suite not run)")

    def test_shape_only_cli_prints_exact_wording_and_no_pass(self):
        result = self._cli("--shape-only", "--root", str(self.root))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1].strip(), "SHAPE PASS (suite not run)")
        for line in result.stdout.splitlines():
            self.assertFalse(line.lstrip().startswith("PASS"), line)

    def test_shape_only_cli_failure_wording(self):
        (self.root / "docs" / "QUALITY.md").unlink()
        result = self._cli("--shape-only", "--root", str(self.root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL: Missing required file: docs/QUALITY.md", result.stdout)
        self.assertEqual(result.stdout.splitlines()[-1].strip(), "SHAPE FAIL (suite not run)")
        self.assertNotIn("PASS (suite not run)", result.stdout)

    def test_shape_only_runs_no_suite_step(self):
        buf, runner = io.StringIO(), FakeRunner({"suite": PASSING_SUITE})
        cf.run_gate(
            self.root,
            shape_only=True,
            steps=_steps("suite"),
            runner=runner,
            out=buf,
            lock_path=self.root / "gate.lock",
        )
        self.assertEqual(runner.calls, [])


class EndToEndTests(unittest.TestCase):
    """The real CLI in a throwaway tree: real suite, stubbed evidence steps."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_shape_files(self.root)
        tests = self.root / "tests"
        tests.mkdir()
        (tests / "test_ok.py").write_text(
            "import unittest\n\n\n"
            "class OkTests(unittest.TestCase):\n"
            "    def test_passes(self):\n"
            "        self.assertTrue(True)\n"
            "    def test_also_passes(self):\n"
            "        self.assertEqual(2 + 2, 4)\n\n\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n",
            encoding="utf-8",
        )
        for name in ("test_foss_evidence.py", "test_ci_fault_injection_regressions.py"):
            (tests / name).write_text(
                "import unittest\n\n\n"
                "class StubTests(unittest.TestCase):\n"
                "    def test_stub(self):\n"
                "        pass\n",
                encoding="utf-8",
            )
        tools = self.root / "tools"
        tools.mkdir()
        # The status-probe build is a gate step; a throwaway tree has no
        # crate, so it gets a stub like the FOSS and asset tools (an empty
        # script exits 0).
        (tools / "ci").mkdir()
        (tools / "ci" / "build_status_probe.py").write_text("", encoding="utf-8")
        # Every registered contract gate is a CLI step too.  A throwaway tree has
        # no `canopy_features` package and no committed fixtures, so each gets an
        # empty stub that exits 0 -- the same treatment as the FOSS and asset
        # tools above.  Reading `cf.GATE_SCRIPTS` keeps this list from going
        # stale the next time a gate is wired into the foundation job.
        for _name, _script, _tail in cf.GATE_SCRIPTS:
            stub = self.root / _script
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.write_text("", encoding="utf-8")
        # The suite step is the real sharded runner (#1125), so the end-to-end
        # cases exercise the production code path rather than a stub.
        (tools / "run_tests.py").write_text(
            (Path(cf.__file__).resolve().parent / "run_tests.py").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (tools / "check_foss_evidence.py").write_text(
            "import sys\nprint('PASS: FOSS evidence (stub)')\nsys.exit(0)\n", encoding="utf-8"
        )
        (tools / "protected_asset_guard.py").write_text(
            "import sys\nprint('PROTECTED ASSET GUARD PASS checked=0 problems=0')\nsys.exit(0)\n",
            encoding="utf-8",
        )

    def _cli(self, *args):
        return run_required(
            [sys.executable, str(TOOL), "--root", str(self.root),
             "--lock-path", str(self.root / "gate.lock"), *args],
            timeout=120,
            encoding="utf-8",
            errors="replace",
            cwd=str(self.root),
            label="check_foundation.py " + " ".join(str(arg) for arg in args),
        )

    def test_green_tree_prints_pass_and_runs_the_suite_from_the_root(self):
        result = self._cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        require_each(self, combined, (
            "STEP suite: ok", "PASS: foundation files, tagline, local Markdown links",
            "and the full unittest suite (", "4 tests run)",
        ))
        # 2 real tests plus one stub test from each of the two pattern steps.

    def test_red_tree_exits_non_zero_and_names_the_failing_test(self):
        (self.root / "tests" / "test_red.py").write_text(
            "import unittest\n\n\n"
            "class RedTests(unittest.TestCase):\n"
            "    def test_red(self):\n"
            "        self.assertEqual(1, 2)\n",
            encoding="utf-8",
        )
        result = self._cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        require_each(self, combined, (
            "FAIL: suite: test_red.RedTests.test_red", "AssertionError: 1 != 2",
            "FAIL: foundation gate is RED",
        ))
        self.assertNotIn("PASS: foundation files, tagline", combined)

    def test_shape_only_on_the_real_cli_never_runs_the_suite(self):
        result = self._cli("--shape-only")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("STEP suite", result.stdout)


class WiredGateTests(unittest.TestCase):
    """The five gates #1077 found orphaned, now run by the foundation job."""

    def test_registry_and_doctor_agree_on_every_wired_gate(self):
        registry = {script: tuple(args) for _name, script, args in cf.GATE_SCRIPTS}
        self.assertEqual(registry, WIRED)
        self.assertEqual(len(cf.GATE_SCRIPTS), len(WIRED))
        inventory = {entry.path: entry
                     for entry in doctor.gate_inventory(doctor.build_context(cf.ROOT))}
        for script in WIRED:
            entry = inventory.get(script)
            self.assertIsNotNone(entry, script)
            assert entry is not None
            self.assertEqual((entry.status, entry.foundation),
                             (doctor.PASS, ("tools/check_foundation.py",)), entry.detail)
        # The one gate with no caller yet is recorded in the table as
        # FAIL/none; pin that it stays the only such gate. Joined at
        # runtime so this file is not itself the gate's test caller.
        orphan = "tools/lacos_" + "multi_ecosystem/check_" + "multi_ecosystem.py"
        self.assertEqual([path for path, entry in inventory.items()
                          if entry.status == doctor.FAIL], [orphan])

    def test_every_wired_gate_runs_green_from_the_foundation_step(self):
        # Trunk wires the same five gates as individual GATE_SCRIPTS steps
        # rather than one --gates-only step, so run each script the way the
        # foundation job does and require exit 0.
        for _name, script, tail in cf.GATE_SCRIPTS:
            result = run_required(
                [sys.executable, str(cf.ROOT / script), *tail],
                180, cwd=str(cf.ROOT), label=script)
            self.assertEqual(result.returncode, 0,
                             script + " " + result.stdout + result.stderr)

    def test_app_isolation_gate_dropped_its_frozen_base_scope_checks(self):
        source = (cf.ROOT / "tools/lacos_app_isolation/run_contract_checks.py").read_text(
            encoding="utf-8")
        # Both scope checks diffed the tree against a pinned base commit;
        # after that branch merged every sibling merge lands in the diff,
        # so both could only ever be False. Trunk kept BASE_SHA as a
        # provenance label and names the removed checks in a comment, so
        # pin the live wiring: no diff-scope function, no git-diff argv.
        for dead in ("def _owned_paths", "checks[\"owned_paths_only\"]",
                     "checks[\"no_test_tree_modification\"]"):
            self.assertNotIn(dead, source, dead)
        result = run_required(
            [sys.executable, str(cf.ROOT / "tools/lacos_app_isolation/run_contract_checks.py")],
            180, cwd=str(cf.ROOT), label="app-isolation gate")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("failed_names=none", result.stdout)

    def test_retired_gate_planner_claim_is_covered_elsewhere(self):
        # The only user-visible claim the retired kinoite gate made about
        # Canopy itself: the install plan is a dry run needing no privilege.
        source = (cf.ROOT / "tests/test_mint_install_recovery_plan.py").read_text(
            encoding="utf-8")
        for needle in ('plan["performs_changes"], False', 'plan["privileged"], False'):
            self.assertIn(needle, source, needle)

    def test_runner_reports_a_failing_gate_and_a_missing_script(self):
        # Trunk runs each wired gate as its own foundation step, so a
        # failing or missing gate fails that step; pin that the five
        # scripts are present and present themselves as steps.
        scripts = {script for _name, script, _tail in cf.GATE_SCRIPTS}
        self.assertEqual(scripts, set(WIRED))
        for script in scripts:
            self.assertTrue((cf.ROOT / script).is_file(), script)
        steps = {step.name: step.argv for step in cf.foundation_steps(cf.ROOT)}
        for name, script, tail in cf.GATE_SCRIPTS:
            self.assertIn(name, steps)
            self.assertIn(script, " ".join(steps[name]))
            for arg in tail:
                self.assertIn(arg, steps[name])


if __name__ == "__main__":
    unittest.main()
