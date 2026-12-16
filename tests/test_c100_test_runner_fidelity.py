"""Fidelity and fail-closed tests for tools/run_tests.py.

The runner is only allowed to make the suite faster, never weaker.  These
tests build throwaway discovery trees, run the real runner against them, and
compare the executed test ids and outcomes with a plain
``unittest discover`` of the same tree.
"""
import importlib.util
import json
import os
import sys
import textwrap
import time
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools" / "run_tests.py"

PROBE = """\
import json, sys, unittest


def walk(node, ids):
    if isinstance(node, unittest.TestSuite):
        for child in node:
            walk(child, ids)
    else:
        ids.append(node.id())


loader = unittest.TestLoader()
suite = loader.discover(sys.argv[1])
ids = []
walk(suite, ids)
print(json.dumps(sorted(ids)))
"""


def write_module(tree, name, source):
    path = Path(tree) / name
    path.write_text(textwrap.dedent(source), encoding="utf-8")
    return path


def run_runner(tree, *extra, timeout=180):
    """Run the real runner against ``tree``; return (proc, report)."""
    tree = Path(tree)
    report_path = tree / "_report.json"
    command = [sys.executable, str(RUNNER), "--start-dir", str(tree), "--json", str(report_path)]
    command.extend(extra)
    proc = run_required(command, timeout=timeout, cwd=str(ROOT),
                        label="tools/run_tests.py " + " ".join(str(part) for part in extra))
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else None
    return proc, report


def discover_ids(tree):
    """Ids that ``python -m unittest discover -s <tree>`` would execute."""
    tree = Path(tree)
    probe = tree / "_probe_discover.py"
    probe.write_text(PROBE, encoding="utf-8")
    proc = run_required(
        [sys.executable, str(probe), str(tree)],
        timeout=180, cwd=str(tree), label="unittest discover probe",
    )
    if proc.returncode != 0:
        raise AssertionError(f"probe failed: {proc.stderr}")
    return json.loads(proc.stdout)


def report_ids(report):
    return sorted(record["id"] for record in report["tests"])


def outcomes(report):
    return {record["id"]: record["outcome"] for record in report["tests"]}


class RunnerTestCase(unittest.TestCase):
    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory(prefix="canopy-runner-test-")
        self.addCleanup(self._tmp.cleanup)
        self.tree = Path(self._tmp.name)

    def module(self, name, source):
        return write_module(self.tree, name, source)


class DiscoveryFidelityTests(RunnerTestCase):
    """The parallel run must execute exactly the serial run's tests."""

    @classmethod
    def setUpClass(cls):
        import tempfile

        cls._shared = tempfile.TemporaryDirectory(prefix="canopy-runner-fidelity-")
        cls.shared_tree = Path(cls._shared.name)
        write_module(
            cls.shared_tree,
            "test_alpha.py",
            """
            import unittest


            class Alpha(unittest.TestCase):
                def test_one(self):
                    self.assertTrue(True)

                def test_two(self):
                    self.assertEqual(1 + 1, 2)
            """,
        )
        write_module(
            cls.shared_tree,
            "test_beta.py",
            """
            import unittest


            class Beta(unittest.TestCase):
                def test_skip_me(self):
                    self.skipTest("no host tool")

                def test_subtests(self):
                    for value in (1, 2, 3):
                        with self.subTest(value=value):
                            self.assertGreater(value, 0)
            """,
        )
        write_module(
            cls.shared_tree,
            "test_gamma.py",
            """
            import unittest


            @unittest.expectedFailure
            class Gamma(unittest.TestCase):
                def test_known_bad(self):
                    self.fail("known")
            """,
        )
        (cls.shared_tree / "notes.txt").write_text("not a test module\n", encoding="utf-8")
        cls.proc, cls.report = run_runner(cls.shared_tree, "--jobs", "3")
        cls.expected = discover_ids(cls.shared_tree)

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    def test_id_set_matches_unittest_discover(self):
        self.assertEqual(report_ids(self.report), self.expected)

    def test_executed_count_matches_discover(self):
        self.assertEqual(len(self.report["tests"]), len(self.expected))
        self.assertIn(f"Ran {len(self.expected)} tests", self.proc.stdout)

    def test_outcomes_match_serial_run(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stdout + self.proc.stderr)
        self.assertIn("OK", self.proc.stdout)
        self.assertEqual(outcomes(self.report)["test_beta.Beta.test_skip_me"], "skip")
        self.assertEqual(outcomes(self.report)["test_gamma.Gamma.test_known_bad"], "expectedFailure")

    def test_module_inventory_matches_report(self):
        self.assertEqual(sorted(self.report["modules"]), ["test_alpha", "test_beta", "test_gamma"])

    def test_shard_counts_are_printed(self):
        shard_lines = [line for line in self.proc.stdout.splitlines() if line.strip().startswith("shard ")]
        self.assertGreaterEqual(len(shard_lines), 2)
        for line in shard_lines:
            self.assertRegex(line, r"\d+ modules, \d+ units, \d+ tests")


class FailureReportingTests(RunnerTestCase):
    """A failing test still fails, and is named in the single verdict."""

    @classmethod
    def setUpClass(cls):
        import tempfile

        cls._shared = tempfile.TemporaryDirectory(prefix="canopy-runner-failure-")
        cls.shared_tree = Path(cls._shared.name)
        write_module(
            cls.shared_tree,
            "test_ok.py",
            """
            import unittest


            class Ok(unittest.TestCase):
                def test_passes(self):
                    pass
            """,
        )
        write_module(
            cls.shared_tree,
            "test_broken.py",
            """
            import unittest


            class Broken(unittest.TestCase):
                def test_deliberate_failure(self):
                    self.assertEqual(1, 2, "runner must surface this")

                def test_deliberate_error(self):
                    raise RuntimeError("runner must surface this too")
            """,
        )
        cls.proc, cls.report = run_runner(cls.shared_tree, "--jobs", "2")

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    def test_exit_code_is_nonzero(self):
        self.assertEqual(self.proc.returncode, 1)

    def test_failing_test_is_named(self):
        self.assertIn("test_broken.Broken.test_deliberate_failure", self.proc.stdout)
        self.assertIn("test_broken.Broken.test_deliberate_error", self.proc.stdout)

    def test_passing_test_still_reported_as_success(self):
        self.assertEqual(outcomes(self.report)["test_ok.Ok.test_passes"], "success")

    def test_verdict_counts_failures_and_errors_separately(self):
        self.assertIn("failures=1", self.proc.stdout)
        self.assertIn("errors=1", self.proc.stdout)

    def test_assertion_message_is_shown(self):
        self.assertIn("runner must surface this", self.proc.stdout)


class FailClosedTests(RunnerTestCase):
    """A shard that dies, hangs or writes nothing is a failure, never a skip."""

    def test_dying_shard_fails_the_run(self):
        self.module(
            "test_good.py",
            """
            import unittest


            class Good(unittest.TestCase):
                def test_ok(self):
                    pass
            """,
        )
        self.module("test_doomed.py", "import os\nos._exit(7)\n")
        proc, report = run_runner(self.tree, "--jobs", "2", timeout=120)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no verdict", proc.stdout)
        self.assertIn("test_doomed", proc.stdout)

    def test_hanging_shard_times_out_and_fails(self):
        self.module(
            "test_sleeper.py",
            """
            import time
            import unittest


            class Sleeper(unittest.TestCase):
                def test_hangs(self):
                    time.sleep(45)
            """,
        )
        self.module(
            "test_quick.py",
            """
            import unittest


            class Quick(unittest.TestCase):
                def test_ok(self):
                    pass
            """,
        )
        started = time.monotonic()
        proc, report = run_runner(self.tree, "--jobs", "2", "--timeout", "12")
        elapsed = time.monotonic() - started
        self.assertEqual(proc.returncode, 1)
        self.assertIn("timed out", proc.stdout)
        self.assertIn("test_sleeper", proc.stdout)
        self.assertLess(elapsed, 40)
        self.assertEqual(outcomes(report)["test_quick.Quick.test_ok"], "success")

    def test_missing_verdict_file_fails_the_run(self):
        # A worker that exits zero without writing its result file is still a
        # failure: the parent may not assume "no news is good news".
        self.module(
            "test_vanisher.py",
            """
            import os
            import sys

            os._exit(0)
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "1", timeout=120)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no verdict", proc.stdout)
        self.assertEqual(report["tests"], [])

    def test_surviving_shards_are_still_reported_alongside_a_dead_one(self):
        self.module("test_dead.py", "import os\nos._exit(3)\n")
        self.module(
            "test_alive.py",
            """
            import unittest


            class Alive(unittest.TestCase):
                def test_ok(self):
                    pass
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "2", timeout=120)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(report_ids(report), ["test_alive.Alive.test_ok"])


class ImportFailureTests(RunnerTestCase):
    """A module that cannot import behaves exactly as it does under discover."""

    def test_import_error_matches_discover_id(self):
        self.module(
            "test_broken_import.py",
            """
            raise RuntimeError("import exploded")
            """,
        )
        self.module(
            "test_healthy.py",
            """
            import unittest


            class Healthy(unittest.TestCase):
                def test_ok(self):
                    pass
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "2", timeout=120)
        self.assertEqual(report_ids(report), discover_ids(self.tree))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("unittest.loader._FailedTest.test_broken_import", proc.stdout)
        self.assertEqual(outcomes(report)["test_healthy.Healthy.test_ok"], "success")


class SerialPhaseTests(RunnerTestCase):
    """Serial modules run alone, after the parallel phase, and still run."""

    def events(self, tree):
        path = Path(tree) / "_events.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def emitter(self, phase):
        return f"""
            import json
            import os
            import time
            import unittest

            EVENTS = os.environ["CANOPY_RUNNER_TEST_EVENTS"]


            def record(name, started, ended):
                with open(EVENTS, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps({{"module": name, "start": started, "end": ended}}) + "\\n")


            class Emitted(unittest.TestCase):
                def test_records_window(self):
                    started = time.time()
                    time.sleep(0.05)
                    record(__name__, started, time.time())
            """

    def test_measured_artifact_modules_are_serial(self):
        spec = importlib.util.spec_from_file_location("canopy_run_tests_probe", RUNNER)
        runner = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = runner
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(runner)
        for name in ("test_c100_classic_startup_timing", "test_classic_lazy_host_panels"):
            with self.subTest(module=name):
                self.assertIn(name, runner.SERIAL_MODULES)
                self.assertIn("canopy-classic-spike", runner.SERIAL_MODULES[name])
                self.assertIn("serial rerun", runner.SERIAL_MODULES[name])
                parallel, serial, reasons = runner.classify(
                    [(name, ROOT / "tests" / (name + ".py"))])
                self.assertEqual(parallel, [])
                self.assertEqual(serial, [name])
                self.assertEqual(reasons, {name: runner.SERIAL_MODULES[name]})

    def test_serial_module_never_overlaps_the_parallel_phase(self):
        for index in range(4):
            self.module(f"test_parallel_{index}.py", self.emitter("parallel"))
        self.module("test_needs_port.py", self.emitter("serial"))
        env = dict(os.environ, CANOPY_RUNNER_TEST_EVENTS=str(self.tree / "_events.jsonl"))
        proc = run_required(
            [
                sys.executable,
                str(RUNNER),
                "--start-dir",
                str(self.tree),
                "--jobs",
                "4",
                "--serial",
                "test_needs_port",
                "--json",
                str(self.tree / "_report.json"),
            ],
            timeout=180,
            cwd=str(ROOT),
            env=env,
            label="tools/run_tests.py --jobs 4 --serial test_needs_port",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        events = self.events(self.tree)
        self.assertEqual(len(events), 5)
        serial = [event for event in events if event["module"] == "test_needs_port"]
        parallel = [event for event in events if event["module"] != "test_needs_port"]
        self.assertEqual(len(serial), 1)
        self.assertGreaterEqual(min(event["start"] for event in serial), max(event["end"] for event in parallel))

    def test_serial_module_is_classified_out_of_the_parallel_shards(self):
        self.module(
            "test_plain.py",
            """
            import unittest


            class Plain(unittest.TestCase):
                def test_ok(self):
                    pass
            """,
        )
        self.module(
            "test_holds_repo.py",
            """
            import unittest


            class Holder(unittest.TestCase):
                def test_ok(self):
                    pass
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "2", "--serial", "test_holds_repo")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report["serial"], ["test_holds_repo"])
        self.assertNotIn("test_holds_repo", report["parallel"])
        self.assertIn("serial phase", proc.stdout)
        self.assertIn("requested with --serial", proc.stdout)
        self.assertTrue(any(test_id.startswith("test_holds_repo.") for test_id in report_ids(report)))

    def test_serial_phase_failure_is_reported(self):
        self.module(
            "test_serial_bad.py",
            """
            import unittest


            class Bad(unittest.TestCase):
                def test_fails(self):
                    self.fail("serial failure must surface")
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "2", "--serial", "test_serial_bad")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("test_serial_bad.Bad.test_fails", proc.stdout)


class SerialDetectionTests(RunnerTestCase):
    """The built-in detector flags real resource use, not hostile strings."""

    def reasons(self, source):
        path = self.module("test_probe.py", source)
        import importlib.util

        spec = importlib.util.spec_from_file_location("_canopy_run_tests_probe", RUNNER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.detect_serial_reasons(path)

    # One row per former method: the label it reported under, the reason the
    # detector must name, and the module source that carries the real resource
    # use.  Every row asserts the same rule -- real use is flagged by name --
    # so the four run as one table.
    FLAGGED_USE_ROWS = (
        ("test_flags_a_bound_socket", "binds a fixed port",
         """
            import socket
            import unittest


            class UsesPort(unittest.TestCase):
                def test_bind(self):
                    sock = socket.socket()
                    sock.bind(("127.0.0.1", 47831))
                    sock.close()
            """),
        ("test_flags_a_git_worktree", "creates a git worktree",
         """
            import subprocess
            import unittest


            class UsesWorktree(unittest.TestCase):
                def test_worktree(self):
                    subprocess.run(["git", "worktree", "add", "x"], check=False)
            """),
        # A module that drops an imported entry hands every later module in
        # the same shard a second copy of the file; the runner must keep it
        # out of the parallel shards (PE-063: test_core_capabilities evicted
        # dock_pinned_items and six dock preview isinstance checks failed).
        ("test_flags_a_sys_modules_eviction", "replaces entries in sys.modules",
         """
            import sys
            import unittest


            class Evicts(unittest.TestCase):
                def test_pop(self):
                    sys.modules.pop("canopy_features.dock.dock_pinned_items", None)
            """),
        ("test_flags_deleting_a_sys_modules_entry", "replaces entries in sys.modules",
         """
            import sys
            import unittest


            class Evicts(unittest.TestCase):
                def test_delete(self):
                    del sys.modules["canopy_features.dock.dock_pinned_items"]
            """),
    )

    def test_each_real_resource_use_is_flagged_by_name(self):
        for label, reason, source in self.FLAGGED_USE_ROWS:
            with self.subTest(label):
                self.assertIn(reason, self.reasons(source))

    def test_hostile_path_strings_are_not_serial(self):
        reasons = self.reasons(
            """
            import unittest


            class PureData(unittest.TestCase):
                def test_strings(self):
                    self.assertIn("file:///tmp/a;rm -rf", ["file:///tmp/a;rm -rf"])
                    self.assertIn("/tmp/pwned", ["/tmp/pwned"])
            """
        )
        self.assertEqual(reasons, [])

    def test_detected_module_runs_in_the_serial_phase(self):
        self.module(
            "test_uses_port.py",
            """
            import socket
            import unittest


            class UsesPort(unittest.TestCase):
                def test_bind(self):
                    sock = socket.socket()
                    try:
                        sock.bind(("127.0.0.1", 47832))
                    finally:
                        sock.close()
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "2")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report["serial"], ["test_uses_port"])
        self.assertIn("binds a fixed port", proc.stdout)

    def test_detection_can_be_disabled(self):
        self.module(
            "test_uses_port.py",
            """
            import socket
            import unittest


            class UsesPort(unittest.TestCase):
                def test_bind(self):
                    sock = socket.socket()
                    try:
                        sock.bind(("127.0.0.1", 47833))
                    finally:
                        sock.close()
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "2", "--no-detect-serial")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report["serial"], [])


class EdgeCaseTests(RunnerTestCase):
    def test_unexpected_success_fails(self):
        self.module(
            "test_unexpected.py",
            """
            import unittest


            class Unexpected(unittest.TestCase):
                @unittest.expectedFailure
                def test_passes_anyway(self):
                    pass
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "1")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(outcomes(report)["test_unexpected.Unexpected.test_passes_anyway"], "unexpectedSuccess")

    def test_more_jobs_than_modules_is_not_a_failure(self):
        self.module(
            "test_only.py",
            """
            import unittest


            class Only(unittest.TestCase):
                def test_ok(self):
                    pass
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "8")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(len(report["tests"]), 1)

    def test_non_test_modules_are_not_imported(self):
        (self.tree / "helper.py").write_text("raise RuntimeError('must not import')\n", encoding="utf-8")
        self.module(
            "test_ok.py",
            """
            import unittest


            class Ok(unittest.TestCase):
                def test_ok(self):
                    pass
            """,
        )
        proc, report = run_runner(self.tree, "--jobs", "2")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report_ids(report), ["test_ok.Ok.test_ok"])

    def test_empty_start_dir_reports_zero_tests(self):
        proc, report = run_runner(self.tree, "--jobs", "2")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report["tests"], [])
        self.assertIn("Ran 0 tests", proc.stdout)

    def test_slicing_keeps_every_test_exactly_once(self):
        self.module(
            "test_big.py",
            """
            import unittest


            class Alpha(unittest.TestCase):
                def test_a(self):
                    pass

                def test_b(self):
                    pass


            class Beta(unittest.TestCase):
                def test_c(self):
                    pass

                def test_d(self):
                    pass
            """,
        )
        timings = self.tree / "_timings.json"
        timings.write_text(json.dumps({"test_big": 100.0}), encoding="utf-8")
        proc, report = run_runner(
            self.tree, "--jobs", "2", "--timings", str(timings), "--split-over", "1"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report_ids(report), discover_ids(self.tree))
        self.assertEqual(len(report["tests"]), 4)
        self.assertEqual(report["sliced"], ["test_big"])
        self.assertIn("sliced at class boundaries", proc.stdout)

    def test_module_with_a_module_fixture_is_never_sliced(self):
        self.module(
            "test_fixtured.py",
            """
            import unittest


            def setUpModule():
                pass


            class Alpha(unittest.TestCase):
                def test_a(self):
                    pass


            class Beta(unittest.TestCase):
                def test_b(self):
                    pass
            """,
        )
        timings = self.tree / "_timings.json"
        timings.write_text(json.dumps({"test_fixtured": 100.0}), encoding="utf-8")
        proc, report = run_runner(
            self.tree, "--jobs", "2", "--timings", str(timings), "--split-over", "1"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report["sliced"], [])
        self.assertEqual(report_ids(report), discover_ids(self.tree))

    def test_dry_run_classifies_without_running(self):
        self.module(
            "test_uses_port.py",
            """
            import socket


            class UsesPort(unittest.TestCase):
                def test_bind(self):
                    socket.socket().bind(("127.0.0.1", 47834))
            """,
        )
        proc, report = run_runner(self.tree, "--dry-run")
        self.assertEqual(proc.returncode, 0)
        self.assertIsNone(report)
        self.assertIn("serial: test_uses_port", proc.stdout)


if __name__ == "__main__":
    unittest.main()
