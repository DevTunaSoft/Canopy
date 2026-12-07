"""Offline unit tests for the cold/warm startup benchmark summarizer.

No process is started, no clock is read and no guest or compiled Qt build is
exercised; every case is a pure transform of recorded run values.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_features.performance import cold_warm_benchmark as bench

SOURCE_SHA = "1" * 40
BINARY_SHA = "2" * 64
METHOD = "elapsed-to-CANOPY_CLASSIC_WINDOW_READY"


def environment(**changes):
    values = {
        "distro": "linuxmint",
        "kernel": "6.8.0-48-generic",
        "session_type": "x11",
        "qt_version": "6.4.2",
        "backend": "opengl",
        "cpu": "test-cpu",
        "gpu": "test-gpu",
        "driver": "test-driver",
    }
    values.update(changes)
    return bench.Environment(**values)


def run(kind, milliseconds, *, source_sha=SOURCE_SHA,
        binary_sha=BINARY_SHA, method=METHOD, env=None):
    return bench.StartupRun(
        kind=kind,
        startup_ms=milliseconds,
        environment=env if env is not None else environment(),
        source_sha=source_sha,
        binary_sha256=binary_sha,
        measurement_method=method,
    )


def record(kind="cold", milliseconds=1000.0):
    return {
        "schema": 1,
        "kind": kind,
        "startup_ms": milliseconds,
        "environment": {
            "distro": "linuxmint", "kernel": "6.8", "session_type": "x11",
            "qt_version": "6.4.2", "backend": "opengl", "cpu": "c",
            "gpu": "g", "driver": "d",
        },
        "source_sha": SOURCE_SHA,
        "binary_sha256": BINARY_SHA,
        "measurement_method": METHOD,
    }


class SummarizeTests(unittest.TestCase):
    def test_paired_runs_report_order_statistics_and_delta(self):
        summary = bench.summarize((
            run("cold", 1200.0), run("cold", 1000.0), run("warm", 800.0),
        ))
        self.assertEqual(summary.run_count, 3)
        self.assertEqual(summary.paired_environment_count, 1)
        entry = summary.environments[0]
        self.assertTrue(entry.paired)
        self.assertIsNone(entry.unpaired_reason)
        self.assertEqual(entry.cold.count, 2)
        self.assertEqual(entry.cold.min_ms, 1000.0)
        self.assertEqual(entry.cold.median_ms, 1100.0)
        self.assertEqual(entry.cold.max_ms, 1200.0)
        self.assertEqual(entry.cold.mean_ms, 1100.0)
        self.assertEqual(entry.comparison.warm_median_ms, 800.0)
        self.assertEqual(entry.comparison.warm_minus_cold_ms, -300.0)
        self.assertTrue(entry.comparison.warm_faster)

    def test_unpaired_environment_is_reported_never_compared(self):
        summary = bench.summarize((run("cold", 1000.0), run("cold", 1100.0)))
        entry = summary.environments[0]
        self.assertFalse(entry.paired)
        self.assertIsNone(entry.comparison)
        self.assertEqual(entry.unpaired_reason, "no_warm_run")
        self.assertEqual(summary.unpaired_environment_count, 1)
        self.assertEqual(summary.unpaired_run_count, 2)

    def test_different_environments_are_never_mixed(self):
        opengl = environment()
        software = environment(backend="software")
        summary = bench.summarize((
            run("cold", 1000.0, env=opengl), run("warm", 500.0, env=software),
        ))
        self.assertEqual(summary.environment_count, 2)
        self.assertEqual(summary.paired_environment_count, 0)
        self.assertEqual(summary.unpaired_run_count, 2)

    def test_different_builds_are_separate_signatures(self):
        summary = bench.summarize((
            run("cold", 1000.0), run("warm", 900.0, source_sha="3" * 40),
        ))
        self.assertEqual(summary.environment_count, 2)
        self.assertEqual(summary.paired_environment_count, 0)

    def test_summary_never_claims_approval(self):
        summary = bench.summarize((run("cold", 1000.0), run("warm", 900.0)))
        self.assertFalse(summary.release_approved)
        self.assertFalse(summary.linux_mint_guest_proven)
        self.assertFalse(summary.compiled_qt_proven)
        self.assertFalse(summary.visual_approval)
        self.assertIn("offline", summary.scope)

    def test_parse_run_accepts_a_complete_record(self):
        parsed = bench.parse_run(record("warm", 750.5))
        self.assertEqual(parsed.kind, "warm")
        self.assertEqual(parsed.milliseconds, 750.5)
        self.assertEqual(parsed.environment.backend, "opengl")

    def test_parse_run_refuses_a_self_reported_claim(self):
        claimed = record()
        claimed["release_approved"] = True
        with self.assertRaises(bench.BenchmarkError):
            bench.parse_run(claimed)

    def test_summarize_refuses_a_pin_mismatch(self):
        with self.assertRaises(bench.BenchmarkError):
            bench.summarize((run("cold", 1000.0),),
                            expected_source_sha="4" * 40)

    def test_run_refuses_non_finite_and_out_of_range_measurements(self):
        with self.assertRaises(bench.BenchmarkError):
            run("cold", float("nan"))
        with self.assertRaises(bench.BenchmarkError):
            run("warm", 0)
        with self.assertRaises(bench.BenchmarkError):
            run("warm", bench.MAX_STARTUP_MS + 1)

    def test_summarize_refuses_more_than_the_run_bound(self):
        with self.assertRaises(bench.BenchmarkError):
            bench.summarize(tuple(run("cold", 1000.0)
                                  for _ in range(bench.MAX_RUNS + 1)))

    def test_environment_refuses_an_unknown_backend(self):
        with self.assertRaises(bench.BenchmarkError):
            environment(backend="magic")

    def test_results_are_immutable(self):
        summary = bench.summarize((run("cold", 1000.0),))
        with self.assertRaises(FrozenInstanceError):
            summary.run_count = 99
        with self.assertRaises(FrozenInstanceError):
            summary.environments[0].cold.count = 99


if __name__ == "__main__":
    unittest.main()
