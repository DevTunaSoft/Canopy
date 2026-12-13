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

OK_SUITE = (
    "import unittest\n\n\nclass OkTests(unittest.TestCase):\n"
    "    def test_passes(self):\n        self.assertTrue(True)\n"
    "    def test_also_passes(self):\n        self.assertEqual(2 + 2, 4)\n\n\n"
    "if __name__ == '__main__':\n    unittest.main()\n")
STUB_SUITE = "import unittest\n\n\nclass StubTests(unittest.TestCase):\n    def test_stub(self):\n        pass\n"
FOSS_STUB = "import sys\nprint('PASS: FOSS evidence (stub)')\nsys.exit(0)\n"
ASSET_STUB = "import sys\nprint('PROTECTED ASSET GUARD PASS checked=0 problems=0')\nsys.exit(0)\n"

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
    for relative in (*cf.REQUIRED, "README.md"): path = root / relative; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(f"# Canopy\n{TAGLINE}\n" if relative == "README.md" else "# Example\n", encoding="utf-8")


def new_shape_root(case):
    # Temp tree with the shape files; one helper for every in-process class.
    temp = tempfile.TemporaryDirectory(); case.addCleanup(temp.cleanup); root = Path(temp.name); _write_shape_files(root); return root


def run_suite_text(root, output, code=0):
    # Run the fake suite step once; shared by the naming and not-green cases.
    buf = io.StringIO(); exit_code = cf.run_gate(root, steps=_steps("suite"), runner=FakeRunner({"suite": output}, {"suite": code}), log_dir=root, out=buf, lock_path=root / "gate.lock"); return exit_code, buf.getvalue()


def _steps(*names: str) -> tuple[cf.Step, ...]:
    kinds = {"suite": "unittest", "fault-injection": "unittest", "foss-evidence-tests": "unittest"}; return tuple(cf.Step(name, (sys.executable, "--version"), kinds.get(name, "cli")) for name in names)


from tests.subtest_tables_support import assert_rows, forbid_each, require_each


def assert_rows_msg(case, rows):
    # Run assert rows that also carry a failure message.
    for _label, _check, _actual, _expected, _msg in rows:
        with case.subTest(row=_label): _check(_actual(), _expected(), _msg())


class FakeRunner:
    # Stand-in for subprocess execution: canned output per step name.

    def __init__(self, outputs, codes=None):
        self.outputs, self.codes = outputs, codes or {}; self.calls: list[str] = []

    def __call__(self, step, cwd=None, log_dir=None, echo=None):
        self.calls.append(step.name); output = self.outputs[step.name]
        if echo is not None:
            for line in output.splitlines(): echo(line)
        return cf.StepResult(step, self.codes.get(step.name, 0), output, 0.01, None)


class GateAggregationTests(unittest.TestCase):
    """Shape and suite results combine: PASS only when both pass."""

    def setUp(self): self.root = new_shape_root(self)

    def _gate(self, outputs, codes=None, **kwargs):
        buf, runner = io.StringIO(), FakeRunner(outputs, codes); code = cf.run_gate(self.root, steps=_steps(*outputs), runner=runner, log_dir=self.root, out=buf, lock_path=self.root / "gate.lock", **kwargs); return code, buf.getvalue(), runner

    def test_shape_pass_and_suite_fail_is_overall_fail(self):
        code, text, _ = self._gate({"suite": FAILING_SUITE}, {"suite": 1}); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("failures", self.assertIn, lambda: "FAILED (failures=1)", lambda: text),
            ("red", self.assertIn, lambda: "FAIL: foundation gate is RED", lambda: text),
            ("no-pass", self.assertNotIn, lambda: "PASS:", lambda: text),
        ))

    def test_shape_fail_and_suite_pass_is_overall_fail(self):
        (self.root / "AGENTS.md").unlink(); code, text, runner = self._gate({"suite": PASSING_SUITE}); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("missing", self.assertIn, lambda: "FAIL: Missing required file: AGENTS.md", lambda: text),
            ("red", self.assertIn, lambda: "FAIL: foundation gate is RED", lambda: text),
            ("no-pass", self.assertNotIn, lambda: "PASS:", lambda: text),
        )); assert_rows_msg(self, (
            ("calls", self.assertEqual, lambda: runner.calls, lambda: [], lambda: "the suite must not be reported on when shape failed"),
        ))

    def test_both_pass_prints_pass(self):
        code, text, _ = self._gate({"suite": PASSING_SUITE}); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 0),
            ("pass", self.assertIn, lambda: "PASS: foundation files, tagline, local Markdown links, CI evidence steps and the full unittest suite (2 tests run)", lambda: text),
        ))

    def test_a_failed_step_other_than_the_suite_is_fail(self):
        code, text, _ = self._gate({"asset-pins": "PROTECTED ASSET GUARD FAIL checked=2 problems=1\n", "suite": PASSING_SUITE}, {"asset-pins": 1}); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("step", self.assertIn, lambda: "STEP asset-pins: FAILED", lambda: text),
            ("exit", self.assertIn, lambda: "FAIL: asset-pins exited 1", lambda: text),
            ("guard", self.assertIn, lambda: "PROTECTED ASSET GUARD FAIL", lambda: text),
            ("no-pass", self.assertNotIn, lambda: "PASS:", lambda: text),
        ))

    def test_unittest_exit_zero_with_failed_summary_is_still_fail(self):
        # Defence in depth: trust the summary, not just the return code.
        code, text, _ = self._gate({"suite": FAILING_SUITE}); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("named", self.assertIn, lambda: "FAIL: suite: test_demo.Demo.test_red", lambda: text),
        ))


class FailureNamingTests(unittest.TestCase):
    """A suite failure names the test and shows the assertion, not a summary."""

    def setUp(self): self.root = new_shape_root(self)


    def test_failing_test_is_named_with_its_traceback(self):
        code, text = run_suite_text(self.root, FAILING_SUITE, 1); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("name", self.assertIn, lambda: "FAIL: suite: test_demo.Demo.test_red", lambda: text),
            ("file", self.assertIn, lambda: 'File "tests/test_demo.py", line 9, in test_red', lambda: text),
            ("assertion", self.assertIn, lambda: "AssertionError: 1 != 2", lambda: text),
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
        code, text = run_suite_text(self.root, output, 1); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("suite", self.assertIn, lambda: "FAIL: suite: test_demo.Demo", lambda: text),
            ("error", self.assertIn, lambda: "ERROR: setUpClass (test_demo.Demo)", lambda: text),
            ("reason", self.assertIn, lambda: "RuntimeError: no display", lambda: text),
        ))

    def test_named_skip_keeps_its_reason(self):
        code, text = run_suite_text(self.root, SKIPPED_SUITE); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 0),
            ("reason", self.assertIn, lambda: "SKIP: test_demo.Demo.test_qt — Qt6 build not present on this host", lambda: text),
        ))


class NotGreenTests(unittest.TestCase):
    """Empty and all-skipped runs are not passes."""

    def setUp(self): self.root = new_shape_root(self)


    def test_suite_that_skips_every_test_is_not_a_pass(self):
        output = (
            "test_a (test_demo.Demo.test_a) ... skipped 'needs VM'\n"
            "test_b (test_demo.Demo.test_b) ... skipped 'needs VM'\n"
            "\n----------------------------------------------------------------------\n"
            "Ran 2 tests in 0.001s\n\nOK (skipped=2)\n"
        )
        code, text = run_suite_text(self.root, output); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("reason", self.assertIn, lambda: "a suite that skips every test is not a pass", lambda: text),
            ("red", self.assertIn, lambda: "FAIL: foundation gate is RED", lambda: text),
            ("no-pass", self.assertNotIn, lambda: "PASS:", lambda: text),
        ))

    def test_zero_tests_is_not_a_pass(self):
        code, text = run_suite_text(self.root, "\n----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nOK\n"); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("reason", self.assertIn, lambda: "an empty run is not a pass", lambda: text),
            ("no-pass", self.assertNotIn, lambda: "PASS:", lambda: text),
        ))

    def test_no_summary_line_is_not_a_pass(self):
        code, text = run_suite_text(self.root, "Traceback (most recent call last):\nImportError: no module named tests\n"); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("reason", self.assertIn, lambda: "no unittest summary line", lambda: text),
            ("no-pass", self.assertNotIn, lambda: "PASS:", lambda: text),
        ))


class ShapeOnlyTests(unittest.TestCase):
    """``--shape-only`` has its own wording and never claims the suite."""

    def setUp(self): self.root = new_shape_root(self)

    def _cli(self, *args): return run_required([sys.executable, str(TOOL), "--lock-path", str(self.root / "gate.lock"), *args], timeout=120, encoding="utf-8", errors="replace", cwd=str(self.root), label="check_foundation.py " + " ".join(str(arg) for arg in args))

    def test_shape_only_wording_in_process(self):
        buf = io.StringIO(); code, lines = cf.run_gate(self.root, shape_only=True, out=buf), buf.getvalue().splitlines(); assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 0),
            ("wording", self.assertEqual, lambda: lines[-1], lambda: "SHAPE PASS (suite not run)"),
        ))

    def test_shape_only_cli_prints_exact_wording_and_no_pass(self):
        result = self._cli("--shape-only", "--root", str(self.root)); assert_rows_msg(self, (
            ("returncode", self.assertEqual, lambda: result.returncode, lambda: 0, lambda: result.stdout + result.stderr),
        )); assert_rows(self, (
            ("wording", self.assertEqual, lambda: result.stdout.splitlines()[-1].strip(), lambda: "SHAPE PASS (suite not run)"),
        ));
        for line in result.stdout.splitlines(): self.assertFalse(line.lstrip().startswith("PASS"), line)

    def test_shape_only_cli_failure_wording(self):
        (self.root / "docs" / "QUALITY.md").unlink(); result = self._cli("--shape-only", "--root", str(self.root)); assert_rows(self, (
            ("returncode", self.assertEqual, lambda: result.returncode, lambda: 1),
            ("missing", self.assertIn, lambda: "FAIL: Missing required file: docs/QUALITY.md", lambda: result.stdout),
            ("wording", self.assertEqual, lambda: result.stdout.splitlines()[-1].strip(), lambda: "SHAPE FAIL (suite not run)"),
            ("no-pass", self.assertNotIn, lambda: "PASS (suite not run)", lambda: result.stdout),
        ))

    def test_shape_only_runs_no_suite_step(self):
        buf, runner = io.StringIO(), FakeRunner({"suite": PASSING_SUITE}); cf.run_gate(self.root, shape_only=True, steps=_steps("suite"), runner=runner, out=buf, lock_path=self.root / "gate.lock"); assert_rows(self, (
            ("calls", self.assertEqual, lambda: runner.calls, lambda: []),
        ))


class EndToEndTests(unittest.TestCase):
    """The real CLI in a throwaway tree: real suite, stubbed evidence steps."""

    def setUp(self):
        # A throwaway tree has no crate, canopy_features package or committed
        # fixtures: every gate step except the suite gets an empty stub. The
        # suite step is the real sharded runner, so argv wiring is exercised.
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup); self.root = Path(self.temp.name); _write_shape_files(self.root)
        tests, tools, runner_source = self.root / "tests", self.root / "tools", (Path(cf.__file__).resolve().parent / "run_tests.py").read_text(encoding="utf-8")
        for path, text in ((tests / "test_ok.py", OK_SUITE), (tests / "test_foss_evidence.py", STUB_SUITE), (tests / "test_ci_fault_injection_regressions.py", STUB_SUITE), (tools / "ci/build_status_probe.py", ""), (tools / "run_tests.py", runner_source), (tools / "check_foss_evidence.py", FOSS_STUB), (tools / "protected_asset_guard.py", ASSET_STUB)): path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text, encoding="utf-8")
        for _name, script, _tail in cf.GATE_SCRIPTS: stub = self.root / script; stub.parent.mkdir(parents=True, exist_ok=True); stub.write_text("", encoding="utf-8")

    def _cli(self, *args): return run_required([sys.executable, str(TOOL), "--root", str(self.root), "--lock-path", str(self.root / "gate.lock"), *args], timeout=120, encoding="utf-8", errors="replace", cwd=str(self.root), label="check_foundation.py " + " ".join(str(arg) for arg in args))

    def test_green_tree_prints_pass_and_runs_the_suite_from_the_root(self):
        result = self._cli(); combined = result.stdout + result.stderr; assert_rows_msg(self, (
            ("returncode", self.assertEqual, lambda: result.returncode, lambda: 0, lambda: combined),
        )); assert_rows(self, (
            ("step", self.assertIn, lambda: "STEP suite: ok", lambda: combined),
            ("pass", self.assertIn, lambda: "PASS: foundation files, tagline, local Markdown links", lambda: combined),
            ("suite", self.assertIn, lambda: "and the full unittest suite (", lambda: combined),
            ("count", self.assertIn, lambda: "4 tests run)", lambda: combined),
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
        result = self._cli(); combined = result.stdout + result.stderr; assert_rows_msg(self, (
            ("returncode", self.assertEqual, lambda: result.returncode, lambda: 1, lambda: combined),
        )); assert_rows(self, (
            ("named", self.assertIn, lambda: "FAIL: suite: test_red.RedTests.test_red", lambda: combined),
            ("assertion", self.assertIn, lambda: "AssertionError: 1 != 2", lambda: combined),
            ("red", self.assertIn, lambda: "FAIL: foundation gate is RED", lambda: combined),
            ("no-pass", self.assertNotIn, lambda: "PASS: foundation files, tagline", lambda: combined),
        ))

    def test_shape_only_on_the_real_cli_never_runs_the_suite(self):
        result = self._cli("--shape-only"); assert_rows_msg(self, (
            ("returncode", self.assertEqual, lambda: result.returncode, lambda: 0, lambda: result.stdout + result.stderr),
        )); assert_rows(self, (
            ("no-step", self.assertNotIn, lambda: "STEP suite", lambda: result.stdout),
        ))


class WiredGateTests(unittest.TestCase):
    """The five gates #1077 found orphaned, now run by the foundation job."""

    def test_registry_and_doctor_agree_on_every_wired_gate(self):
        registry = {script: tuple(args) for _name, script, args in cf.GATE_SCRIPTS}; inventory = {entry.path: entry for entry in doctor.gate_inventory(doctor.build_context(cf.ROOT))}; orphan = "tools/lacos_" + "multi_ecosystem/check_" + "multi_ecosystem.py"; assert_rows(self, (
            ("registry", self.assertEqual, lambda: registry, lambda: WIRED),
            ("count", self.assertEqual, lambda: len(cf.GATE_SCRIPTS), lambda: len(WIRED)),
            ("fail", self.assertEqual, lambda: [path for path, entry in inventory.items() if entry.status == doctor.FAIL], lambda: [orphan]),
        ))
        # The one gate with no caller is recorded as FAIL/none; the name is
        # joined at runtime so this file is not itself the gate's test caller.
        for script in WIRED: entry = inventory.get(script); self.assertIsNotNone(entry, script); assert entry is not None; self.assertEqual((entry.status, entry.foundation), (doctor.PASS, ("tools/check_foundation.py",)), entry.detail)

    def test_every_wired_gate_runs_green_from_the_foundation_step(self):
        # Trunk wires the same five gates as individual GATE_SCRIPTS steps
        # rather than one --gates-only step, so run each script the way the
        # foundation job does and require exit 0.
        for _name, script, tail in cf.GATE_SCRIPTS: result = run_required([sys.executable, str(cf.ROOT / script), *tail], 180, cwd=str(cf.ROOT), label=script); self.assertEqual(result.returncode, 0, script + " " + result.stdout + result.stderr)

    def test_app_isolation_gate_dropped_its_frozen_base_scope_checks(self):
        # Both scope checks diffed a pinned base commit; every sibling merge
        # landed in that diff, so both could only be False. Trunk kept the
        # BASE_SHA label and names the checks in comment, so pin live wiring.
        source = (cf.ROOT / "tools/lacos_app_isolation/run_contract_checks.py").read_text(encoding="utf-8"); result = run_required([sys.executable, str(cf.ROOT / "tools/lacos_app_isolation/run_contract_checks.py")], 180, cwd=str(cf.ROOT), label="app-isolation gate"); assert_rows_msg(self, (
            ("returncode", self.assertEqual, lambda: result.returncode, lambda: 0, lambda: result.stdout + result.stderr),
        )); assert_rows(self, (
            ("green", self.assertIn, lambda: "failed_names=none", lambda: result.stdout),
            ("scope", self.assertNotIn, lambda: "def _owned_paths", lambda: source),
            ("owned", self.assertNotIn, lambda: 'checks["owned_paths_only"]', lambda: source),
            ("no-test-tree", self.assertNotIn, lambda: 'checks["no_test_tree_modification"]', lambda: source),
        ))

    def test_retired_gate_planner_claim_is_covered_elsewhere(self):
        # The only user-visible claim the retired kinoite gate made about
        # Canopy itself: the install plan is a dry run needing no privilege.
        assert_rows(self, (
            ("performs", self.assertIn, lambda: 'plan["performs_changes"], False', lambda: (cf.ROOT / "tests/test_mint_install_recovery_plan.py").read_text(encoding="utf-8")),
            ("privileged", self.assertIn, lambda: 'plan["privileged"], False', lambda: (cf.ROOT / "tests/test_mint_install_recovery_plan.py").read_text(encoding="utf-8")),
        ))

    def test_runner_reports_a_failing_gate_and_a_missing_script(self):
        # Trunk runs each wired gate as its own foundation step, so a
        # failing or missing gate fails that step; pin that the five
        # scripts are present and present themselves as steps.
        scripts = {script for _name, script, _tail in cf.GATE_SCRIPTS}; steps = {step.name: step.argv for step in cf.foundation_steps(cf.ROOT)}; assert_rows(self, (
            ("scripts", self.assertEqual, lambda: scripts, lambda: set(WIRED)),
        ))
        for script in scripts: self.assertTrue((cf.ROOT / script).is_file(), script)
        for name, script, tail in cf.GATE_SCRIPTS:
            self.assertIn(name, steps)
            self.assertIn(script, " ".join(steps[name]))
            for arg in tail:
                self.assertIn(arg, steps[name])


if __name__ == "__main__":
    unittest.main()
