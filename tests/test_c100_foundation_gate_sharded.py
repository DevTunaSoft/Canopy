"""C100: the foundation gate runs the sharded suite without weakening its verdict.

#1106 made ``tools/check_foundation.py`` print ``PASS`` only when the suite
actually ran and passed. That gate took 61 minutes here, which is long enough
that people skip it -- and a gate people skip is not a gate. The suite step now
goes through ``tools/run_tests.py`` (11 minutes, proven fidelity in #1125).

Fast is only acceptable if it is not weaker. These tests hold the sharded gate
to every property the serial gate had, plus the two the sharded runner creates:

* a shard with no verdict, a timed-out shard, a runner exit that names nothing,
  and fewer executed ids than discovery holds are each a failure, named;
* ``PASS`` never appears unless the suite ran and its ids are all accounted
  for;
* ``--shape-only`` still prints ``SHAPE PASS (suite not run)`` and never runs
  the suite or takes the lock;
* a second gate on the same host is refused, naming the holder, using the
  repository's existing lock primitive (``tools/qa/integrator_lock.py``);
* the load-sensitive verdict is driven by a table, and the production table is
  empty because the units that used to flip now wait for a child signal; the
  mechanism is exercised with an injected unit so it stays proved, and a
  failure in a converted unit is a product failure, not "load".

The end-to-end cases run the real CLI against the real ``tools/run_tests.py``
in a throwaway tree whose other CI steps are stubs, so argv wiring, the JSON
report and the lock are exercised without the multi-minute repository suite.
"""

import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tools import check_foundation as cf

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

TAGLINE = "The Familiar Feel. The Freedom of Linux."
TOOL = Path(cf.__file__).resolve()
RUNNER = TOOL.parent / "run_tests.py"
RUNNER_SOURCE = RUNNER.read_text(encoding="utf-8")

LS_MODULE = "test_synthetic_load_module"
LS_CLASS = "test_synthetic_load_module.SyntheticStubCaptureTests"
LS_REASON = ("setUpClass drives a stubbed capture under a fixed internal timeout; "
             "measured to flip between an idle and a busy host")


def _write_shape_files(root: Path) -> None:
    for relative in cf.REQUIRED:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Example\n", encoding="utf-8")
    (root / "README.md").write_text(f"# Canopy\n{TAGLINE}\n", encoding="utf-8")


def record(test_id, outcome="success", message=""):
    return {"id": test_id, "outcome": outcome, "seconds": 0.01, "message": message}


def payload(tests, problems=(), jobs=8, elapsed=120.0, serial=()):
    return {
        "tests": list(tests),
        "problems": list(problems),
        "jobs": jobs,
        "elapsed": elapsed,
        "serial": list(serial),
        "modules": {},
        "units": [],
    }


def cli_step(name="asset-pins", code=0):
    return cf.Step(name, (sys.executable, "-c", "pass"))


def suite_step():
    return cf.Step(cf.SUITE_STEP, (sys.executable, "-c", "pass"), "sharded")


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


class FakeShardedRunner:
    """Writes a canned sharded report where ``run_step`` would, and remembers the steps."""

    def __init__(self, report=None, code=0, seconds=2.5, write_report=True):
        self.report = report
        self.code = code
        self.seconds = seconds
        self.write_report = write_report
        self.calls: list[str] = []

    def __call__(self, step, cwd=None, log_dir=None, echo=None):
        self.calls.append(step.name)
        if step.kind == "sharded" and self.write_report and self.report is not None:
            target = cf.shard_report_path(log_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(self.report), encoding="utf-8")
        return cf.StepResult(step, self.code, "canned output\n", self.seconds, None)


class GateCase(unittest.TestCase):
    """A throwaway shape-valid root and an isolated gate lock."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_shape_files(self.root)
        self.lock = self.root / "gate.lock"

    def run_gate(self, report=None, *, code=0, discovered=None, steps=None, seconds=2.5,
                 write_report=True, lock_path=None, lock_wait=0.0, patched_state=None,
                 confirmed=None):
        buffer = io.StringIO()
        if discovered is None:
            discovered = []
        runner = FakeShardedRunner(report, code, seconds, write_report)
        from unittest import mock

        patcher = mock.patch.object(
            cf, "validate_state_matrix",
            return_value=patched_state if patched_state is not None else ([], ""),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        confirm = mock.patch.object(
            cf, "confirm_serially",
            side_effect=lambda _root, ids, **_kw: (
                set(ids) if confirmed is None else set(confirmed),
                "stub rerun",
            ),
        )
        confirm.start()
        self.addCleanup(confirm.stop)
        exit_code = cf.run_gate(
            self.root,
            steps=steps if steps is not None else (cli_step(), suite_step()),
            runner=runner,
            log_dir=self.root,
            out=buffer,
            lock_path=self.lock if lock_path is None else lock_path,
            lock_wait=lock_wait,
            discover=lambda _root: (list(discovered), "", 0.5),
        )
        return exit_code, buffer.getvalue(), runner


class StateMatrixTests(GateCase):
    """Trunk's state-matrix recount stays inside the gate (#1097)."""

    def test_a_state_matrix_disagreement_is_red_and_runs_no_suite(self):
        from unittest import mock

        code, output, runner = self.run_gate(
            {"verdict": "pass", "tests": [], "elapsed": 1.0},
            discovered=[],
            steps=(suite_step(),),
            patched_state=(["docs/QUALITY.md has no numeric state-matrix row"], ""),
        )
        self.assertEqual(code, 1)
        require_each(self, output, (
            "FAIL: docs/QUALITY.md has no numeric state-matrix row",
            "FAIL: foundation gate is RED",
        ))
        self.assertFalse(runner.calls, "the suite must not run past a failed state check")

    def test_the_state_matrix_summary_prints_before_the_pass_line(self):
        code, output, _ = self.run_gate(
            {"verdict": "pass",
             "tests": [{"id": "t.A.test_b", "outcome": "success", "module": "t"}],
             "elapsed": 1.0},
            discovered=["t.A.test_b"],
            steps=(suite_step(),),
            patched_state=([], "1280 total, 524 reachable, 756 impossible, 1 covered, 523 missing"),
        )
        self.assertEqual(code, 0, output)
        self.assertIn("STEP state-matrix: ok — 1280 total", output)
        self.assertLess(output.index("STEP state-matrix"), output.index("PASS:"))


class BalanceTests(GateCase):
    """A module the timing table does not know must not collapse the balance."""

    def write_module(self, name, body_lines=40):
        tests_dir = self.root / "tests"
        tests_dir.mkdir(exist_ok=True)
        (tests_dir / f"{name}.py").write_text(
            "import unittest\n\n\nclass T(unittest.TestCase):\n"
            + "".join(f"    def test_{i}(self):\n        self.assertTrue(True)\n" for i in range(body_lines)),
            encoding="utf-8",
        )
        return tests_dir / f"{name}.py"

    def write_table(self, costs):
        path = self.root / "tools" / "ci" / "module_timings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(costs), encoding="utf-8")
        return path

    def test_an_unknown_module_is_estimated_in_seconds(self):
        short = self.write_module("test_short", 10)
        long = self.write_module("test_long", 60)
        self.write_table({"test_short": 1.0})
        path, estimated, _total = cf.estimated_timings(self.root, self.root / "out.json")
        self.assertEqual(estimated, 1)
        table = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(table["test_short"], 1.0, "a measured entry must survive unchanged")
        ratio = long.stat().st_size / short.stat().st_size
        # the estimate is in seconds and scales with source size, so it is the
        # same unit as the measured entry instead of a byte count.
        self.assertAlmostEqual(table["test_long"] / table["test_short"], ratio, places=1)

    def test_no_module_is_left_weighed_in_bytes(self):
        self.write_module("test_measured", 20)
        self.write_module("test_new_one", 20)
        self.write_table({"test_measured": 2.0})
        path, _estimated, _total = cf.estimated_timings(self.root, self.root / "out.json")
        table = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(table), {"test_measured", "test_new_one"})
        for cost in table.values():
            self.assertLess(cost, 100.0, "a weight must be seconds, not source bytes")

    def test_an_empty_table_still_yields_weights(self):
        self.write_module("test_a", 5)
        path, estimated, total = cf.estimated_timings(self.root, self.root / "out.json")
        self.assertEqual(estimated, 1)
        self.assertGreater(total, 0)
        self.assertEqual(set(json.loads(path.read_text(encoding="utf-8"))), {"test_a"})

    def test_the_suite_step_carries_the_timings_file(self):
        timings = self.root / "module_timings.json"
        timings.write_text("{}", encoding="utf-8")
        step = next(s for s in cf.foundation_steps(self.root, timings=timings) if s.name == cf.SUITE_STEP)
        self.assertIn("--timings", step.argv)
        self.assertEqual(step.argv[step.argv.index("--timings") + 1], str(timings))
        plain = next(s for s in cf.foundation_steps(self.root) if s.name == cf.SUITE_STEP)
        self.assertNotIn("--timings", plain.argv)


class ShardedPassTests(GateCase):
    """A green sharded report is the only thing that prints PASS."""

    def test_pass_prints_shard_count_and_wall_time(self):
        report = payload([record("test_demo.Demo.test_a"), record("test_demo.Demo.test_b")])
        code, text, _ = self.run_gate(
            report, discovered=["test_demo.Demo.test_a", "test_demo.Demo.test_b"]
        )
        self.assertEqual(code, 0, text)
        require_each(self, text, (
            "STEP suite: ok (2.5s) — 8 shard(s), 2 tests run", "PASS: foundation files",
        ))

    def test_no_suite_step_is_not_a_pass(self):
        code, text, runner = self.run_gate(steps=(cli_step(),))
        self.assertEqual(code, 1)
        require_each(self, text, ("no suite step", "FAIL: foundation gate is RED"))
        self.assertNotIn("PASS:", text)
        self.assertEqual(runner.calls, [], "nothing should run when the suite step is absent")

    def test_discovery_failure_is_not_a_pass(self):
        report = payload([record("test_demo.Demo.test_a")])
        buffer = io.StringIO()
        code = cf.run_gate(
            self.root,
            steps=(suite_step(),),
            runner=FakeShardedRunner(report),
            log_dir=self.root,
            out=buffer,
            lock_path=self.lock,
            discover=lambda _root: (None, "discovery exited 1: boom", 0.2),
        )
        self.assertEqual(code, 1)
        self.assertIn("test discovery failed", buffer.getvalue())
        self.assertNotIn("PASS:", buffer.getvalue())


class ShardVerdictTests(GateCase):
    """Every way a shard can decline to answer is a failure, and it is named."""

    def test_missing_report_names_the_runner_exit(self):
        code, text, _ = self.run_gate(None, code=7, write_report=False, steps=(suite_step(),))
        self.assertEqual(code, 1)
        require_each(self, text, (
            "FAIL: suite: the sharded runner wrote no report file (runner exit 7)",
            "FAIL: foundation gate is RED (1 of 1 step(s) failed)",
        ))
        self.assertNotIn("PASS:", text)

    def test_shard_with_no_verdict_fails_and_names_the_shard(self):
        report = payload([record("test_demo.Demo.test_a")], problems=["shard 3: no verdict (exit 7)"])
        code, text, _ = self.run_gate(report, code=1, discovered=["test_demo.Demo.test_a"])
        self.assertEqual(code, 1)
        self.assertIn("FAIL: suite: shard 3: no verdict (exit 7)", text)
        self.assertNotIn("PASS:", text)

    def test_shard_timeout_fails_and_names_the_phase(self):
        report = payload([record("test_demo.Demo.test_a")], problems=["serial: no verdict (timed out)"])
        code, text, _ = self.run_gate(report, code=1, discovered=["test_demo.Demo.test_a"])
        self.assertEqual(code, 1)
        self.assertIn("FAIL: suite: serial: no verdict (timed out)", text)

    def test_count_shortfall_fails_and_names_the_missing_ids(self):
        report = payload([record("test_demo.Demo.test_a")], jobs=8)
        discovered = [
            "test_demo.Demo.test_a",
            "test_demo.Demo.test_b",
            "test_demo.Demo.test_c",
        ]
        code, text, _ = self.run_gate(report, discovered=discovered)
        self.assertEqual(code, 1)
        require_each(self, text, (
            "2 discovered test(s) never executed", "test_demo.Demo.test_b",
            "test_demo.Demo.test_c",
        ))
        self.assertNotIn("PASS:", text)

    def test_setupclass_skip_excuses_only_its_own_class(self):
        report = payload(
            [
                record("test_demo.Demo.test_a"),
                record("setUpClass (test_skippy.Cls)", "skip"),
            ]
        )
        discovered = [
            "test_demo.Demo.test_a",
            "test_skippy.Cls.test_b",
            "test_skippy.Cls.test_c",
        ]
        code, text, _ = self.run_gate(report, discovered=discovered)
        self.assertEqual(code, 0, text)
        require_each(self, text, ("2 covered by a setUpClass skip", "0 never executed", "PASS:"))

    def test_zero_tests_is_not_a_pass(self):
        code, text, _ = self.run_gate(payload([]), discovered=[])
        self.assertEqual(code, 1)
        self.assertIn("executed 0 tests", text)
        self.assertNotIn("PASS:", text)

    def test_all_skipped_is_not_a_pass(self):
        report = payload([record("test_demo.Demo.test_a", "skip"), record("test_demo.Demo.test_b", "skip")])
        code, text, _ = self.run_gate(
            report, discovered=["test_demo.Demo.test_a", "test_demo.Demo.test_b"]
        )
        self.assertEqual(code, 1)
        self.assertIn("skipped all of them", text)
        self.assertNotIn("PASS:", text)

    def test_exit_zero_with_failures_in_the_report_is_still_fail(self):
        report = payload([record("test_demo.Demo.test_red", "failure", "AssertionError: 1 != 2")])
        code, text, _ = self.run_gate(
            report, code=0, discovered=["test_demo.Demo.test_red"]
        )
        self.assertEqual(code, 1)
        require_each(self, text, ("FAIL: suite: test_demo.Demo.test_red", "AssertionError: 1 != 2"))
        self.assertNotIn("PASS:", text)

    def test_nonzero_exit_with_a_clean_report_names_the_exit(self):
        report = payload([record("test_demo.Demo.test_a")], jobs=None)
        code, text, _ = self.run_gate(report, code=3, discovered=["test_demo.Demo.test_a"])
        self.assertEqual(code, 1)
        self.assertIn("exited 3 without naming a problem", text)


class SerialConfirmationTests(GateCase):
    """A shard-only failure is not a product failure; a reproduced one is."""

    def test_a_failure_that_passes_without_shards_is_not_a_product_failure(self):
        code, output, _ = self.run_gate(
            {"verdict": "fail",
             "tests": [{"id": "test_demo.Demo.test_red", "outcome": "failure",
                        "module": "test_demo", "message": "AssertionError: 1 != 2"}],
             "elapsed": 9.0},
            code=1,
            steps=(suite_step(),),
            confirmed=set(),
        )
        self.assertEqual(code, 0, output)
        require_each(self, output, (
            "SHARD_ONLY: test_demo.Demo.test_red",
            "1 test(s) failed only under sharding",
        ))
        self.assertNotIn("FAIL: suite: test_demo.Demo.test_red", output)

    def test_a_failure_that_reproduces_without_shards_stays_red(self):
        code, output, _ = self.run_gate(
            {"verdict": "fail",
             "tests": [{"id": "test_demo.Demo.test_red", "outcome": "failure",
                        "module": "test_demo", "message": "AssertionError: 1 != 2"}],
             "elapsed": 9.0},
            code=1,
            steps=(suite_step(),),
            confirmed={"test_demo.Demo.test_red"},
        )
        self.assertEqual(code, 1)
        require_each(self, output, (
            "FAIL: suite: test_demo.Demo.test_red",
            "FAIL: foundation gate is RED (1 of 1 step(s) failed)",
        ))

    def test_an_unattributable_rerun_keeps_every_failure(self):
        code, output, _ = self.run_gate(
            {"verdict": "fail",
             "tests": [{"id": "test_demo.Demo.test_red", "outcome": "failure",
                        "module": "test_demo", "message": "boom"}],
             "elapsed": 9.0},
            code=1,
            steps=(suite_step(),),
            confirmed={"test_demo.Demo.test_red"},
        )
        self.assertEqual(code, 1)
        self.assertNotIn("SHARD_ONLY", output)


class SerialConfirmationRerunTests(unittest.TestCase):
    """``confirm_serially`` asks the reference run, and reads its verdict, not its progress.

    The previous implementation matched ``(id)`` anywhere in ``unittest -v``
    output -- which is where it prints *every* test it touches, passing or
    failing.  Every id that merely executed was therefore returned as
    "confirmed failing", so a failure that only happens under sharding was
    reported as a product failure and the suite went red for a reason no part
    of the product had.  These cases call the real function against a throwaway
    tree, because the gate-level tests stubbed its answer and could not see it.
    """

    PROBE = """import unittest


class GreenTests(unittest.TestCase):
    def test_passes(self):
        self.assertTrue(True)


class RedTests(unittest.TestCase):
    def test_fails(self):
        self.fail("deliberate")
"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="canopy-confirm-"))
        (self.root / "tests").mkdir()
        (self.root / "tests" / "probe_confirmation.py").write_text(self.PROBE, encoding="utf-8")

    def test_a_test_that_passes_without_shards_is_excused(self):
        still, text = cf.confirm_serially(
            self.root, ["probe_confirmation.GreenTests.test_passes"], timeout=120)
        self.assertEqual(still, set(), text)

    def test_a_test_that_fails_without_shards_keeps_its_failure(self):
        still, text = cf.confirm_serially(
            self.root, ["probe_confirmation.RedTests.test_fails"], timeout=120)
        self.assertEqual(still, {"probe_confirmation.RedTests.test_fails"}, text)

    def test_a_rerun_that_cannot_import_confirms_nothing(self):
        still, text = cf.confirm_serially(
            self.root, ["no_such_module.NoTests.test_none"], timeout=120)
        self.assertEqual(still, {"no_such_module.NoTests.test_none"}, text)

    def test_the_ids_resolve_from_the_tests_directory(self):
        # Discovery starts at tests/, so ids have no package prefix. Asking for
        # one from the repository root used to be a ModuleNotFoundError, which
        # looked exactly like a reproduced failure.
        _, text = cf.confirm_serially(
            self.root, ["probe_confirmation.GreenTests.test_passes"], timeout=120)
        self.assertNotIn("ModuleNotFoundError", text)
        self.assertIn("Ran 1 test", text)


class LoadSensitiveTests(GateCase):
    """A load-dependent outcome is neither a pass nor a product failure."""

    def listed_unit(self, module=LS_MODULE, cls=LS_CLASS):
        """Install a measured load-sensitive unit for the duration of one test.

        The production table is empty, so the mechanism needs a unit that still
        flips: injecting a synthetic one keeps it proved without reintroducing a
        name the gate would then use to excuse a real failure.
        """
        from unittest import mock

        for table, entry in ((cf.LOAD_SENSITIVE_MODULES, {module: LS_REASON}),
                             (cf.LOAD_SENSITIVE_CLASSES, {cls: LS_REASON})):
            patcher = mock.patch.dict(table, entry)
            patcher.start()
            self.addCleanup(patcher.stop)
        return module, cls

    def test_no_production_unit_is_listed_as_load_sensitive(self):
        # The three units this table used to name carried fixed internal
        # timeouts; they now wait for a child signal, so a busy host no longer
        # flips them. A stale entry would report a real defect as the machine's
        # load, which is the one thing this verdict must never do.
        self.assertEqual(cf.LOAD_SENSITIVE_MODULES, {})
        self.assertEqual(cf.LOAD_SENSITIVE_CLASSES, {})
        report = payload([record("test_demo.Demo.test_a")])
        code, text, _ = self.run_gate(report, discovered=["test_demo.Demo.test_a"])
        self.assertEqual(code, 0, text)
        self.assertIn("LOAD_SENSITIVE units: none", text)
        for converted in ("test_c100_launcher_runtime_catalog",
                          "test_c100_acceptance_run_script",
                          "test_c100_acceptance_script_contract_capture"
                          ".StubCaptureTests"):
            self.assertNotIn(converted, text,
                             "a converted unit must not be excused as load")

    def test_a_listed_unit_is_named_on_a_passing_run(self):
        module, cls = self.listed_unit()
        report = payload([record("test_demo.Demo.test_a")])
        code, text, _ = self.run_gate(report, discovered=["test_demo.Demo.test_a"])
        self.assertEqual(code, 0, text)
        self.assertIn("LOAD_SENSITIVE units", text)
        self.assertIn(f"{module} —", text)
        self.assertIn(cls, text)
        self.assertIn(LS_REASON, text)

    def test_only_failure_is_reported_as_load_sensitive_not_as_a_pass_or_product_failure(self):
        module, _cls = self.listed_unit()
        report = payload([record(f"{module}.SomeTests.test_compile", "failure", "timed out")])
        code, text, _ = self.run_gate(
            report, code=1, discovered=[f"{module}.SomeTests.test_compile"]
        )
        self.assertEqual(code, 1)
        require_each(self, text, ("FAIL: suite: LOAD_SENSITIVE only", "neither a pass nor a product failure"))
        self.assertIn(f"LOAD_SENSITIVE: {module}", text)
        self.assertNotIn(f"FAIL: suite: {module}", text)
        self.assertNotIn("PASS:", text)

    def test_class_fixture_failure_is_load_sensitive(self):
        _module, cls = self.listed_unit()
        test_id = f"{cls}.test_capture_manifest"
        report = payload([record(test_id, "error", "AssertionError: stub capture failed")])
        code, text, _ = self.run_gate(report, code=1, discovered=[test_id])
        self.assertEqual(code, 1)
        self.assertIn("FAIL: suite: LOAD_SENSITIVE only", text)
        self.assertIn(cls, text)

    def test_product_failure_alongside_load_sensitivity_names_the_product_failure(self):
        module, _cls = self.listed_unit()
        report = payload(
            [
                record(f"{module}.SomeTests.test_compile", "failure", "timed out"),
                record("test_demo.Demo.test_red", "failure", "AssertionError: 1 != 2"),
            ]
        )
        code, text, _ = self.run_gate(
            report,
            code=1,
            discovered=[f"{module}.SomeTests.test_compile", "test_demo.Demo.test_red"],
        )
        self.assertEqual(code, 1)
        self.assertIn("FAIL: suite: test_demo.Demo.test_red", text)
        self.assertIn(f"LOAD_SENSITIVE: {module}", text)
        self.assertNotIn("LOAD_SENSITIVE only", text)

    def test_a_converted_unit_failure_is_a_product_failure(self):
        # Not a style point: an entry that outlived its fixed timeout would
        # relabel a real regression in the catalogue compile or the acceptance
        # replay as the host's load, and the gate would not name it as a defect.
        test_id = ("test_c100_launcher_runtime_catalog.RuntimeCatalogCompiledTests"
                   ".test_compiled_model_consumes_python_snapshot_and_fails_closed")
        report = payload([record(test_id, "failure", "ChildWentSilent: no output for 600s")])
        code, text, _ = self.run_gate(report, code=1, discovered=[test_id])
        self.assertEqual(code, 1)
        self.assertIn(f"FAIL: suite: {test_id}", text)
        self.assertNotIn(f"LOAD_SENSITIVE: {test_id}", text)


class LockTests(GateCase):
    """Two gates on one host collide on machine-wide resources; the second refuses."""

    def _hold(self):
        module = cf.load_lock_module()
        self.assertIsNotNone(module, "the repository must ship tools/qa/integrator_lock.py")
        return module, module.acquire(self.lock, owner="foundation-gate")

    def test_concurrent_invocation_is_refused_and_names_the_holder(self):
        module, handle = self._hold()
        self.addCleanup(handle.release)
        report = payload([record("test_demo.Demo.test_a")])
        code, text, runner = self.run_gate(report, discovered=["test_demo.Demo.test_a"])
        self.assertEqual(code, 1)
        require_each(self, text, (
            "FAIL: gate lock held by pid", "owner foundation-gate",
            "FAIL: foundation gate did not run (another gate holds the lock)",
        ))
        self.assertNotIn("PASS:", text)
        self.assertEqual(runner.calls, [], "the suite must not start while the lock is held")

    def test_lock_wait_bounds_the_refusal(self):
        module, handle = self._hold()
        self.addCleanup(handle.release)
        started = time.monotonic()
        report = payload([record("test_demo.Demo.test_a")])
        original = cf.LOCK_POLL_SECONDS
        cf.LOCK_POLL_SECONDS = 0.05
        self.addCleanup(setattr, cf, "LOCK_POLL_SECONDS", original)
        code, text, _ = self.run_gate(
            report, discovered=["test_demo.Demo.test_a"], lock_wait=0.2
        )
        self.assertLess(time.monotonic() - started, 10.0)
        self.assertEqual(code, 1)
        self.assertIn("gate lock held by pid", text)

    def test_lock_is_released_after_the_run(self):
        report = payload([record("test_demo.Demo.test_a")])
        code, text, _ = self.run_gate(report, discovered=["test_demo.Demo.test_a"])
        self.assertEqual(code, 0, text)
        self.assertFalse(self.lock.exists(), "the gate must release its lock")
        again, text_again, _ = self.run_gate(report, discovered=["test_demo.Demo.test_a"])
        self.assertEqual(again, 0, text_again)

    def test_failing_run_also_releases_the_lock(self):
        report = payload([record("test_demo.Demo.test_red", "failure", "boom")])
        code, _, _ = self.run_gate(report, code=1, discovered=["test_demo.Demo.test_red"])
        self.assertEqual(code, 1)
        self.assertFalse(self.lock.exists(), "a red gate must not leave the lock behind")


class ShapeOnlyTests(GateCase):
    """``--shape-only`` keeps its own wording, runs no suite and takes no lock."""

    def test_shape_only_wording_and_no_lock(self):
        buffer = io.StringIO()
        runner = FakeShardedRunner(payload([]))
        code = cf.run_gate(
            self.root,
            shape_only=True,
            steps=(suite_step(),),
            runner=runner,
            log_dir=self.root,
            out=buffer,
            lock_path=self.lock,
        )
        lines = buffer.getvalue().splitlines()
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], "SHAPE PASS (suite not run)")
        self.assertEqual(runner.calls, [])
        self.assertFalse(self.lock.exists())

    def test_shape_only_cli_is_never_a_pass(self):
        result = run_required(
            [sys.executable, str(TOOL), "--shape-only", "--root", str(self.root),
             "--lock-path", str(self.lock)],
            timeout=120, encoding="utf-8", errors="replace",
            cwd=str(self.root), label="check_foundation.py --shape-only",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1].strip(), "SHAPE PASS (suite not run)")
        for line in result.stdout.splitlines():
            self.assertFalse(line.lstrip().startswith("PASS"), line)


class EndToEndTests(unittest.TestCase):
    """The real CLI, the real sharded runner, a throwaway tree."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        _write_shape_files(self.root)
        self.lock = self.root / "gate.lock"
        tests = self.root / "tests"
        tests.mkdir()
        (tests / "test_ok.py").write_text(
            "import unittest\n\n\n"
            "class OkTests(unittest.TestCase):\n"
            "    def test_passes(self):\n"
            "        self.assertTrue(True)\n"
            "    def test_also_passes(self):\n"
            "        self.assertEqual(2 + 2, 4)\n",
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
        # crate, so it gets the same kind of stub as the FOSS and asset tools
        # (an empty script exits 0).
        (tools / "ci").mkdir()
        (tools / "ci" / "build_status_probe.py").write_text("", encoding="utf-8")
        # Every registered contract gate is a CLI step; a throwaway tree has no
        # `canopy_features` package and no committed fixtures, so each gets an
        # empty stub that exits 0.  Reading `cf.GATE_SCRIPTS` keeps this list
        # from going stale the next time a gate is wired into the job.
        for _name, _script, _tail in cf.GATE_SCRIPTS:
            stub = self.root / _script
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.write_text("", encoding="utf-8")

        # The real sharded runner: argv wiring, the JSON report and the
        # per-test records are all the production code path.
        (tools / "run_tests.py").write_text(RUNNER_SOURCE, encoding="utf-8")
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
             "--lock-path", str(self.lock), *args],
            timeout=120, encoding="utf-8", errors="replace",
            cwd=str(self.root),
            label="check_foundation.py " + " ".join(str(arg) for arg in args),
        )

    def test_green_tree_prints_pass_with_a_shard_count(self):
        result = self._cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        require_each(self, combined, ("STEP suite: ok", "PASS: foundation files", "4 tests run"))
        self.assertRegex(combined, r"STEP suite: ok \(\d+\.\d+s\) — \d+ shard\(s\), 4 tests run")
        self.assertFalse(self.lock.exists())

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
            "FAIL: suite: test_red.RedTests.test_red", "FAIL: foundation gate is RED",
        ))
        self.assertNotIn("PASS: foundation files", combined)

    def test_runner_argv_carries_the_json_report_flag(self):
        # ``run_step`` is what appends --json; prove it lands in the argv the
        # sharded step actually receives by using a runner stub that records it.
        stub = self.root / "tools" / "run_tests.py"
        stub.write_text(
            "import json, pathlib, sys\n"
            "report = pathlib.Path(sys.argv[sys.argv.index('--json') + 1])\n"
            "report.write_text(json.dumps({'tests': [], 'problems': ['stub'], 'jobs': 1}))\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )
        result = self._cli()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        # The stub can only report "stub" if run_step passed --json: it reads
        # sys.argv[sys.argv.index("--json") + 1] and would otherwise crash.
        self.assertIn("FAIL: suite: stub", result.stdout)


if __name__ == "__main__":
    unittest.main()
