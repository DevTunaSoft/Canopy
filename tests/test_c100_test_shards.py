"""Tests for ``tools/ci/run_tests_sharded.py``.

Everything here runs against generated fake test modules inside a temporary
directory: no real Canopy test module is imported, no VM, no Qt, no network.
The shard runner is exercised end to end through its real CLI in a subprocess,
which is the only way to prove the crash, timeout and output-cap contracts.

SYNTHETIC classification: these are host-side runner-contract tests, not
evidence about any product component.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests.subtest_tables_support import require_each, require_values

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "ci" / "run_tests_sharded.py"


def _load_runner():
    spec = importlib.util.spec_from_file_location("canopy_run_tests_sharded", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses need the module registered
    spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()

PASS_BODY = """\
import unittest


class Passing(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(1 + 1, 2)
"""

FAIL_BODY = """\
import unittest


class Failing(unittest.TestCase):
    def test_known_failure(self):
        self.assertEqual(1 + 1, 3)
"""

SKIP_BODY = """\
import unittest


class Skipping(unittest.TestCase):
    def test_skipped_a(self):
        pass

    def test_skipped_b(self):
        pass


Skipping.test_skipped_a = unittest.skip("not applicable here")(Skipping.test_skipped_a)
Skipping.test_skipped_b = unittest.skip("also not applicable")(Skipping.test_skipped_b)
"""

CRASH_BODY = """\
import os
import unittest


class Crashing(unittest.TestCase):
    def test_ok_before_crash(self):
        self.assertTrue(True)

    def test_hard_crash(self):
        os._exit(3)
"""

SLEEP_BODY = """\
import time
import unittest


class Sleeping(unittest.TestCase):
    def test_never_finishes(self):
        time.sleep(120)
"""

NOISY_BODY = """\
import unittest


class Noisy(unittest.TestCase):
    def test_chatter(self):
        for index in range(4000):
            print("noise line %d %s" % (index, "x" * 40))
        self.assertTrue(True)
"""


def _pad(body: str, size: int) -> str:
    """Pad a module body with a trailing comment to an exact byte size."""
    body = body.rstrip("\n") + "\n"
    pad = size - len(body.encode("utf-8"))
    if pad < 1:
        raise ValueError(f"body already {len(body)} bytes, cannot pad to {size}")
    padded = body + "#" * (pad - 1) + "\n"
    if len(padded.encode("utf-8")) != size:  # guard against newline translation
        raise AssertionError("padding produced the wrong byte size")
    return padded


class FakeRepo:
    """A throwaway repo root holding a generated ``tests/`` directory."""

    def __init__(self, base: Path, name: str = "fake"):
        self.root = base / name
        self.tests = self.root / "tests"
        self.tests.mkdir(parents=True, exist_ok=True)

    def add(self, module: str, body: str = PASS_BODY, size: int = 1024) -> str:
        path = self.tests / f"{module}.py"
        path.write_text(_pad(body, size), encoding="utf-8", newline="\n")
        if path.stat().st_size != size:
            raise AssertionError(f"{path} is {path.stat().st_size} bytes, wanted {size}")
        return module

    def add_many(self, names, body=PASS_BODY, size=1024) -> list[str]:
        return [self.add(name, body, size) for name in names]

    def sizes(self, names) -> dict:
        return RUNNER.module_sizes(self.tests, names)

    def run(self, *args, timeout=180, json_out=True) -> subprocess.CompletedProcess:
        out = self.root / "summary.json"
        cmd = [
            sys.executable,
            str(SCRIPT),
            "--repo-root",
            str(self.root),
            "--tests-dir",
            str(self.tests),
            # These tests also run themselves inside a shard when the real suite
            # is sharded; opt in to the inner run so the nested guard does not
            # turn the runner's own contract tests into failures.
            "--allow-nested-workers",
            *[str(a) for a in args],
        ]
        if json_out:
            cmd.extend(["--json-out", str(out)])
        proc = run_required(
            cmd,
            timeout,
            cwd=str(self.root),
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            label="python run_tests_sharded.py " + " ".join(str(a) for a in args),
            )
        proc.summary_path = out  # type: ignore[attr-defined]
        return proc

    def summary(self, proc) -> dict:
        path: Path = proc.summary_path  # type: ignore[attr-defined]
        return json.loads(path.read_text(encoding="utf-8"))


class RunnerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="canopy-shard-test-")
        self.base = Path(self._tmp)
        self.addCleanup(shutil.rmtree, self._tmp, True)

    def repo(self, name="repo") -> FakeRepo:
        return FakeRepo(self.base, name)


class DiscoveryTests(RunnerTestCase):
    def test_discovers_only_test_modules_sorted(self):
        repo = self.repo()
        repo.add("test_zeta")
        repo.add("test_alpha")
        (repo.tests / "helper.py").write_text("x = 1\n", encoding="utf-8")
        (repo.tests / "notes.txt").write_text("x\n", encoding="utf-8")
        self.assertEqual(RUNNER.discover_modules(repo.tests), ["test_alpha", "test_zeta"])

    def test_missing_tests_dir_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            RUNNER.discover_modules(self.base / "nope")

    def test_module_sizes_measured_in_bytes(self):
        repo = self.repo()
        repo.add("test_sized", PASS_BODY, size=2048)
        sizes = repo.sizes(["test_sized", "test_missing"])
        require_values(self, sizes, (("test_sized", 2048), ("test_missing", 0)))


class AssignmentTests(RunnerTestCase):
    def test_assignment_is_deterministic_across_runs(self):
        modules = [f"test_m{i:02d}" for i in range(23)]
        sizes = {name: (i * 37) % 4000 for i, name in enumerate(modules)}
        first, second = (
            RUNNER.assign_shards(modules, sizes, 4),
            RUNNER.assign_shards(list(reversed(modules)), sizes, 4),
        )
        self.assertEqual(first, second)

    def test_assignment_covers_every_module_exactly_once(self):
        modules = [f"test_m{i:02d}" for i in range(30)]
        sizes = {name: 100 + i for i, name in enumerate(modules)}
        buckets = RUNNER.assign_shards(modules, sizes, 5)
        flat = [name for bucket in buckets for name in bucket]
        self.assertEqual(sorted(flat), sorted(modules))
        self.assertEqual(len(flat), len(set(flat)))

    def test_balanced_on_module_count_when_sizes_are_equal(self):
        modules = [f"test_m{i:02d}" for i in range(17)]
        sizes = {name: 1000 for name in modules}
        buckets = RUNNER.assign_shards(modules, sizes, 4)
        counts = [len(bucket) for bucket in buckets]
        self.assertLessEqual(max(counts) - min(counts), 1)

    def test_balanced_on_module_size_when_sizes_are_uneven(self):
        modules = [f"test_m{i:02d}" for i in range(12)]
        sizes = {name: 100 for name in modules}
        sizes["test_m00"] = 10000
        sizes["test_m01"] = 8000
        buckets = RUNNER.assign_shards(modules, sizes, 4)
        weights, where = (
            [RUNNER.shard_weight(bucket, sizes) for bucket in buckets],
            {name: index for index, bucket in enumerate(buckets) for name in bucket},
        )
        # The two heaviest modules must never share a shard.
        self.assertNotEqual(where["test_m00"], where["test_m01"])
        # The heaviest shard is the big module plus only a trickle of fillers.
        self.assertEqual(max(weights), 10000 + 100 + 100)
        # And no shard is left with nothing but the leftovers.
        self.assertGreaterEqual(sum(weights), 19000)

    def test_count_balance_rule_splits_exactly(self):
        modules = [f"test_m{i:02d}" for i in range(7)]
        sizes = {name: 5000 - i for i, name in enumerate(modules)}
        buckets = RUNNER.assign_shards(modules, sizes, 3, balance="count")
        self.assertEqual([len(bucket) for bucket in buckets], [3, 2, 2])

    def test_empty_shards_are_kept_when_shards_exceed_modules(self):
        buckets = RUNNER.assign_shards(["test_a", "test_b"], {"test_a": 10, "test_b": 10}, 5)
        self.assertEqual(len(buckets), 5)
        self.assertEqual([len(bucket) for bucket in buckets], [1, 1, 0, 0, 0])

    def test_single_shard_holds_everything(self):
        modules = [f"test_m{i}" for i in range(5)]
        buckets = RUNNER.assign_shards(modules, {m: 10 for m in modules}, 1)
        self.assertEqual(buckets, [sorted(modules)])

    def test_zero_shards_rejected(self):
        with self.assertRaises(ValueError):
            RUNNER.assign_shards(["test_a"], {"test_a": 1}, 0)

    def test_unknown_balance_rule_rejected(self):
        with self.assertRaises(ValueError):
            RUNNER.assign_shards(["test_a"], {"test_a": 1}, 2, balance="random")

    def test_costs_fall_back_to_source_bytes(self):
        modules = ["test_a", "test_b"]
        costs = RUNNER.module_costs(modules, {"test_a": 100, "test_b": 300}, None)
        self.assertEqual(costs, {"test_a": 100.0, "test_b": 300.0})

    def test_measured_durations_override_the_size_proxy(self):
        modules, sizes, durations = (
            ["test_small_slow", "test_big_fast", "test_medium"],
            {"test_small_slow": 10, "test_big_fast": 10000, "test_medium": 1000},
            {"test_small_slow": 300.0, "test_big_fast": 1.0},
        )
        costs = RUNNER.module_costs(modules, sizes, durations)
        require_values(self, costs, (("test_small_slow", 300.0), ("test_big_fast", 1.0)))
        # Unmeasured modules are priced in seconds via the median throughput,
        # not left as raw byte counts.
        self.assertGreater(costs["test_medium"], 0.0)
        self.assertNotEqual(costs["test_medium"], 1000.0)
        self.assertLess(costs["test_medium"], 300.0)

    def test_measured_costs_separate_the_slow_module(self):
        modules, sizes, durations = (
            ["test_slow", "test_big", "test_c", "test_d"],
            {"test_slow": 10, "test_big": 9000, "test_c": 50, "test_d": 50},
            {"test_slow": 400.0, "test_big": 5.0, "test_c": 0.1, "test_d": 0.1},
        )
        costs = RUNNER.module_costs(modules, sizes, durations)
        buckets = RUNNER.assign_shards(modules, sizes, 2, costs=costs)
        where = {name: index for index, bucket in enumerate(buckets) for name in bucket}
        self.assertNotEqual(where["test_slow"], where["test_big"])
        loads = [sum(costs[name] for name in bucket) for bucket in buckets]
        self.assertLess(max(loads), 500.0)

    def test_timings_file_round_trip(self):
        path = self.base / "timings.json"
        path.write_text(json.dumps({"test_a": 1.5, "test_b": 2}), encoding="utf-8")
        self.assertEqual(RUNNER.read_timings(path), {"test_a": 1.5, "test_b": 2.0})
        path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
        with self.assertRaises(ValueError):
            RUNNER.read_timings(path)


class ListModeTests(RunnerTestCase):
    def test_list_prints_assignment_without_running(self):
        repo = self.repo()
        names, proc = (
            repo.add_many([f"test_m{i:02d}" for i in range(8)]),
            repo.run("-w", "4", "--list", json_out=False),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for name in names:
            self.assertIn(name, proc.stdout)
        self.assertIn("shard 0", proc.stdout)
        self.assertNotIn("VERDICT", proc.stdout)
        self.assertFalse((repo.root / "summary.json").exists())
        self.assertEqual(list(repo.root.glob("shard-*-payload.json")), [])

    def test_list_output_identical_across_two_runs(self):
        repo = self.repo()
        repo.add_many([f"test_m{i:02d}" for i in range(13)], size=700 + 13 * 11)
        first, second = (
            repo.run("-w", "3", "--list", json_out=False),
            repo.run("-w", "3", "--list", json_out=False),
        )
        self.assertEqual(first.returncode, 0)
        self.assertEqual(first.stdout, second.stdout)

    def test_list_reports_balance_figures(self):
        repo = self.repo()
        repo.add_many([f"test_m{i:02d}" for i in range(9)], size=1000)
        proc = repo.run("-w", "3", "--list", json_out=False)
        require_each(self, proc.stdout, ("bytes per shard: min", "module count per shard: min 3  max 3"))

    def test_list_shows_estimates_when_timings_are_supplied(self):
        repo = self.repo()
        names, timings = (
            repo.add_many([f"test_m{i:02d}" for i in range(6)], size=1000),
            repo.root / "timings.json",
        )
        timings.write_text(json.dumps({name: 10.0 for name in names}), encoding="utf-8")
        proc = repo.run("-w", "2", "--list", "--timings", timings, json_out=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        require_each(self, proc.stdout, ("estimated seconds per shard", "whole suite ~60s"))
        plain = repo.run("-w", "2", "--list", json_out=False)
        self.assertNotIn("estimated seconds per shard", plain.stdout)


class ExecutionTests(RunnerTestCase):
    def test_all_pass_exits_zero(self):
        repo = self.repo()
        repo.add_many([f"test_m{i:02d}" for i in range(8)])
        proc = repo.run("-w", "4")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        require_values(self, summary, (("verdict", "PASS"), ("total_tests", 8)))
        self.assertEqual(summary["failed_shards"], [])

    def test_one_failure_in_shard_three_is_attributed(self):
        repo = self.repo()
        names = repo.add_many([f"test_m{i:02d}" for i in range(12)])
        sizes = repo.sizes(names)
        buckets = RUNNER.assign_shards(names, sizes, 4)
        target = buckets[3][0]
        repo.add(target, FAIL_BODY, size=sizes[target])
        proc = repo.run("-w", "4")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        self.assertEqual(summary["verdict"], "FAIL")
        self.assertEqual(summary["failed_shards"], [3])
        self.assertEqual(len(summary["failures"]), 1)
        failure = summary["failures"][0]
        self.assertEqual(failure["shard"], 3)
        self.assertEqual(failure["module"], target)
        self.assertIn(f"{target}.Failing.test_known_failure", failure["test"])
        self.assertIn("assertEqual", failure["detail"])
        # Every other shard still ran and passed.
        for shard in summary["per_shard"]:
            if shard["shard"] != 3:
                self.assertEqual(shard["status"], "pass")

    def test_crashing_shard_fails_with_crash_text(self):
        repo = self.repo()
        names = repo.add_many([f"test_m{i:02d}" for i in range(8)])
        sizes = repo.sizes(names)
        target = RUNNER.assign_shards(names, sizes, 4)[1][0]
        repo.add(target, CRASH_BODY, size=sizes[target])
        proc = repo.run("-w", "4")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        crashed = [shard for shard in summary["per_shard"] if shard["shard"] == 1][0]
        require_values(self, crashed, (("status", "crash"), ("exit_code", 3)))
        crash_errors = [item for item in summary["failures"] if item["kind"] == "crash"]
        self.assertEqual(len(crash_errors), 1)
        self.assertEqual(crash_errors[0]["module"], target)
        require_each(self, crash_errors[0]["detail"], ("crashed", "--- output tail ---"))

    def test_timeout_shard_is_a_failure(self):
        repo = self.repo()
        names = repo.add_many([f"test_m{i:02d}" for i in range(4)])
        sizes = repo.sizes(names)
        target = RUNNER.assign_shards(names, sizes, 4)[2][0]
        repo.add(target, SLEEP_BODY, size=sizes[target])
        proc = repo.run("-w", "4", "--timeout", "2")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        timed_out = [shard for shard in summary["per_shard"] if shard["shard"] == 2][0]
        self.assertEqual(timed_out["status"], "timeout")
        kinds = {item["kind"] for item in summary["failures"]}
        self.assertIn("timeout", kinds)
        self.assertEqual(summary["verdict"], "FAIL")
        self.assertLess(timed_out["duration_s"], 60)

    def test_empty_shard_passes(self):
        repo = self.repo()
        repo.add_many([f"test_m{i:02d}" for i in range(3)])
        proc = repo.run("-w", "6")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        self.assertEqual(summary["verdict"], "PASS")
        empty = [shard for shard in summary["per_shard"] if shard["module_count"] == 0]
        self.assertEqual(len(empty), 3)
        for shard in empty:
            self.assertEqual(shard["status"], "pass")
            self.assertEqual(shard["ran"], 0)

    def test_skipped_tests_are_summed_not_counted_as_passes(self):
        repo = self.repo()
        repo.add("test_alpha", SKIP_BODY, size=1024)
        repo.add("test_beta", PASS_BODY, size=1024)
        proc = repo.run("-w", "2")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        require_values(self, summary, (("total_tests", 3), ("total_skipped", 2)))
        self.assertEqual(summary["per_shard"][0]["skipped"] + summary["per_shard"][1]["skipped"], 2)

    def test_import_error_is_an_error_not_a_pass(self):
        repo = self.repo()
        repo.add("test_broken", "import a_module_that_does_not_exist\n", size=1024)
        proc = repo.run("-w", "1")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        self.assertEqual(summary["verdict"], "FAIL")
        kinds = {item["kind"] for item in summary["failures"]}
        self.assertIn("import_error", kinds)
        self.assertEqual(summary["failures"][0]["module"], "test_broken")

    def test_output_cap_truncates_and_reports_dropped_bytes(self):
        repo = self.repo()
        repo.add("test_noisy", NOISY_BODY, size=1024)
        proc = repo.run("-w", "1", "--max-output-bytes", "4096")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        shard = summary["per_shard"][0]
        self.assertGreater(shard["output_truncated_bytes"], 0)
        log = Path(shard["log_path"])
        self.assertTrue(log.exists())
        text = log.read_text(encoding="utf-8", errors="replace")
        self.assertIn("output truncated", text)
        self.assertLessEqual(shard["output_bytes"], 4096)

    def test_pump_accounts_written_and_dropped_bytes_exactly(self):
        # Direct unit for the drain loop behind the test above: the cap
        # keeps the head verbatim, dropped counts every byte past the cap,
        # and the appended note names both numbers exactly.
        import io

        cap = 1000
        payload = b"A" * 2500 + b"B" * 500
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "shard.log"
            outcome = {}
            RUNNER._pump(io.BytesIO(payload), log_path, cap, outcome)
            self.assertEqual(outcome, {"written": cap, "dropped": 2000})
            data = log_path.read_bytes()
            self.assertEqual(data[:cap], payload[:cap])
            self.assertNotIn(b"B", data[:cap])
            note = (b"\n[run_tests_sharded] output truncated: 2000 bytes "
                    b"beyond the 1000-byte per-shard cap were dropped\n")
            self.assertTrue(data.endswith(note))
            self.assertEqual(len(data), cap + len(note))

    def test_pump_under_and_at_cap_writes_verbatim_without_a_note(self):
        import io

        for payload, cap in ((b"hello\n", 1000), (b"A" * 1000, 1000)):
            with self.subTest(size=len(payload), cap=cap):
                with tempfile.TemporaryDirectory() as directory:
                    log_path = Path(directory) / "shard.log"
                    outcome = {}
                    RUNNER._pump(io.BytesIO(payload), log_path, cap, outcome)
                    self.assertEqual(
                        outcome, {"written": len(payload), "dropped": 0})
                    self.assertEqual(log_path.read_bytes(), payload)

    def test_uneven_distribution_stays_balanced(self):
        repo, names = self.repo(), []
        for index in range(16):
            names.append(repo.add(f"test_m{index:02d}", PASS_BODY, size=512 + 900 * index))
        proc = repo.run("-w", "4")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        summary = repo.summary(proc)
        counts = [shard["module_count"] for shard in summary["per_shard"]]
        self.assertLessEqual(max(counts) - min(counts), 3)
        self.assertEqual(sum(counts), 16)
        self.assertEqual(summary["total_tests"], 16)
        weights = [RUNNER.shard_weight(shard["modules"], repo.sizes(names)) for shard in summary["per_shard"]]
        mean = sum(weights) / len(weights)
        self.assertLessEqual(max(weights), mean * 1.2)

    def test_timings_out_feeds_the_next_assignment(self):
        repo = self.repo()
        repo.add_many([f"test_m{i:02d}" for i in range(6)])
        timings = repo.root / "timings.json"
        first = repo.run("-w", "2", "--timings-out", timings)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        measured = json.loads(timings.read_text(encoding="utf-8"))
        self.assertEqual(sorted(measured), [f"test_m{i:02d}" for i in range(6)])
        self.assertTrue(all(value >= 0 for value in measured.values()))
        second = repo.run("-w", "2", "--timings", timings)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertTrue(repo.summary(second)["used_measured_timings"])
        self.assertEqual(repo.summary(second)["total_tests"], 6)

    def test_no_shard_spawns_its_own_workers(self):
        repo = self.repo()
        repo.add_many([f"test_m{i:02d}" for i in range(6)])
        work = repo.root / "work"
        proc = repo.run("-w", "3", "--work-dir", work)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payloads = sorted(work.glob("shard-*-payload.json"))
        self.assertEqual(len(payloads), 3)
        for payload in payloads:
            data = json.loads(payload.read_text(encoding="utf-8"))
            self.assertEqual(data["workers"], 1)

    def test_child_entry_point_refuses_workers(self):
        repo = self.repo()
        repo.add("test_alpha")
        payload = repo.root / "payload.json"
        payload.write_text(
            json.dumps(
                {
                    "modules": ["test_alpha"],
                    "repo_root": str(repo.root),
                    "tests_dir": str(repo.tests),
                    "result_path": str(repo.root / "results.jsonl"),
                    "workers": 4,
                }
            ),
            encoding="utf-8",
        )
        proc = run_required(
            [sys.executable, str(SCRIPT), "--child-payload", str(payload)],
            60,
            label="python run_tests_sharded.py --child-payload",
            )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("workers", proc.stderr)

    def test_nested_orchestration_inside_a_shard_is_refused(self):
        repo = self.repo()
        repo.add_many(["test_alpha", "test_beta"])
        env = {**os.environ, RUNNER.CHILD_ENV_FLAG: "1"}
        base_cmd = [
            sys.executable,
            str(SCRIPT),
            "--repo-root",
            str(repo.root),
            "--tests-dir",
            str(repo.tests),
        ]
        proc = run_required(base_cmd + ["-w", "2"], 60, env=env,
            label="python run_tests_sharded.py -w 2")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("must not spawn its own workers", proc.stderr)
        # A single-worker inner run is still allowed: the guard is about fan-out.
        allowed = run_required(base_cmd + ["-w", "1"], 120, env=env,
            label="python run_tests_sharded.py -w 1")
        self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)


class SummaryArithmeticTests(RunnerTestCase):
    def _shard(self, index, ran, skipped=0, failures=(), errors=(), status="pass"):
        return RUNNER.ShardResult(
            index=index,
            modules=["test_x"],
            status=status,
            ran=ran,
            skipped=skipped,
            failures=list(failures),
            errors=list(errors),
        )

    def test_totals_are_sums_over_shards(self):
        results = [
            self._shard(0, 100, skipped=5),
            self._shard(1, 150, skipped=2),
            self._shard(2, 7, failures=[{"module": "test_z", "test": "test_z.T.test_1", "kind": "failure"}]),
            self._shard(3, 43, skipped=1, errors=[{"module": "test_y", "test": "test_y.T.test_2", "kind": "error"}]),
        ]
        summary = RUNNER.summarize(results, elapsed_s=12.5)
        require_values(self, summary, (
            ("total_tests", 300),
            ("total_skipped", 8),
            ("total_failures", 1),
            ("total_errors", 1),
            ("verdict", "FAIL"),
            ("exit_code", 1),
            ("elapsed_s", 12.5),
        ))
        self.assertEqual(len(summary["failures"]), 2)
        self.assertEqual(summary["failed_shards"], [2, 3])

    def test_verdict_pass_only_when_every_shard_passed(self):
        results = [self._shard(0, 10), self._shard(1, 10), self._shard(2, 0)]
        summary = RUNNER.summarize(results, elapsed_s=1.0)
        require_values(self, summary, (("verdict", "PASS"), ("exit_code", 0), ("total_tests", 20)))

    def test_crash_shard_contributes_a_failure_and_flips_verdict(self):
        crashed = self._shard(
            2,
            10,
            status="crash",
            errors=[{"module": "test_c", "test": "<shard-crash>", "kind": "crash"}],
        )
        summary = RUNNER.summarize([self._shard(0, 10), self._shard(1, 10), crashed], elapsed_s=3.0)
        require_values(self, summary, (("verdict", "FAIL"), ("total_tests", 30)))
        self.assertEqual(summary["failed_shards"], [2])
        require_values(self, summary["failures"][0], (("kind", "crash"), ("shard", 2)))

    def test_failure_entries_carry_module_and_test_name(self):
        shard = self._shard(
            1,
            5,
            failures=[{"module": "test_mod", "test": "test_mod.Case.test_it", "kind": "failure", "traceback": "tb"}],
        )
        summary = RUNNER.summarize([shard], elapsed_s=0.5)
        entry = summary["failures"][0]
        require_values(self, entry, (
            ("module", "test_mod"),
            ("test", "test_mod.Case.test_it"),
            ("shard", 1),
            ("detail", "tb"),
        ))

    def test_text_report_renders_totals_and_verdict(self):
        summary = RUNNER.summarize([self._shard(0, 25, skipped=1)], elapsed_s=9.0)
        text = RUNNER.format_summary(summary)
        require_each(self, text, ("TOTAL: 25 tests ran", "VERDICT: PASS", "wall time: 9.0s"))


if __name__ == "__main__":
    unittest.main()
