"""Offline unit tests for the bounded event-queue latency analyzer.

No real queue, Qt event loop, Mint host or desktop session is exercised here;
every case is pure computation over frozen samples.
"""
from dataclasses import FrozenInstanceError
import ast
import unittest
from pathlib import Path

from canopy_features.performance import queue_latency as ql


def sample(sequence, enqueued, latency, depth=0):
    return ql.LatencySample(
        sequence=sequence,
        enqueued_ns=enqueued,
        dequeued_ns=enqueued + latency,
        depth=depth,
    )


def ordered_trace():
    return [sample(i, 1000 * (i + 1), 100 * (i + 1), i % 4) for i in range(10)]


class LatencyAnalysisTests(unittest.TestCase):
    def test_empty_trace_is_no_data_and_never_passes(self):
        for budget in (None, 1, ql.MAX_LATENCY_NS):
            with self.subTest(budget=budget):
                report = ql.analyze([], capacity=8, budget_ns=budget)
                self.assertEqual(report.status, "NO_DATA")
                self.assertEqual(report.sample_count, 0)
                self.assertEqual((report.min_ns, report.max_ns, report.mean_ns),
                                 (0, 0, 0.0))
                self.assertEqual((report.median_ns, report.p95_ns, report.p99_ns),
                                 (0, 0, 0))
                self.assertEqual((report.peak_depth, report.saturated_samples),
                                 (0, 0))

    def test_metrics_of_a_known_trace(self):
        report = ql.analyze(ordered_trace(), capacity=8)
        self.assertEqual(report.status, "MEASURED")
        self.assertEqual(report.sample_count, 10)
        self.assertEqual((report.min_ns, report.max_ns), (100, 1000))
        self.assertEqual(report.mean_ns, 550.0)
        self.assertEqual((report.median_ns, report.p95_ns, report.p99_ns),
                         (500, 1000, 1000))
        self.assertEqual((report.peak_depth, report.saturated_samples), (3, 0))
        self.assertEqual(report.out_of_order_steps, 0)
        self.assertEqual(report.schema, ql.SCHEMA_VERSION)

    def test_out_of_order_timestamps_match_the_sorted_trace(self):
        ordered = ordered_trace()
        permutation = [5, 0, 7, 2, 9, 1, 4, 8, 3, 6]
        shuffled = [ordered[i] for i in permutation]
        expected = ql.analyze(ordered, capacity=8)
        actual = ql.analyze(shuffled, capacity=8)
        # Shuffling reorders four adjacent pairs into a backwards step each.
        self.assertEqual(actual.out_of_order_steps, 4)
        from dataclasses import replace
        self.assertEqual(replace(actual, out_of_order_steps=0), expected)

    def test_budget_classification_applies_only_to_nonempty_traces(self):
        trace = ordered_trace()
        self.assertEqual(ql.analyze(trace, capacity=8, budget_ns=1000).status,
                         "PASS")
        self.assertEqual(ql.analyze(trace, capacity=8, budget_ns=999).status,
                         "FAIL")
        self.assertEqual(ql.analyze([], capacity=8, budget_ns=10 ** 15).status,
                         "NO_DATA")

    def test_saturation_is_reported_against_capacity(self):
        trace = [sample(i, i, 10, 8 if i == 2 else 1) for i in range(5)]
        report = ql.analyze(trace, capacity=8)
        self.assertEqual(report.peak_depth, 8)
        self.assertEqual(report.saturated_samples, 1)

    def test_report_and_samples_are_frozen_and_input_is_not_mutated(self):
        trace = ordered_trace()
        before = tuple(trace)
        report = ql.analyze(trace, capacity=8)
        self.assertEqual(tuple(trace), before)
        with self.assertRaises(FrozenInstanceError):
            report.status = "PASS"
        with self.assertRaises(FrozenInstanceError):
            trace[0].depth = 1

    def test_nearest_rank_is_integer_only_and_bounded(self):
        values = (10, 20, 30, 40)
        self.assertEqual(ql.nearest_rank(values, 50), 20)
        self.assertEqual(ql.nearest_rank(values, 100), 40)
        self.assertEqual(ql.nearest_rank((7,), 1), 7)


class LatencyRefusalTests(unittest.TestCase):
    def test_impossible_or_unbounded_samples_are_refused_at_construction(self):
        with self.assertRaises(ql.LatencyEvidenceError):
            sample(0, 100, -1)  # dequeue before enqueue
        with self.assertRaises(ql.LatencyEvidenceError):
            sample(0, 100, ql.MAX_LATENCY_NS + 1)
        for bad in (True, 1.0, "1", None):
            with self.subTest(sequence=bad):
                with self.assertRaises(ql.LatencyEvidenceError):
                    sample(bad, 100, 10)

    def test_duplicate_sequence_and_depth_over_capacity_are_refused(self):
        with self.assertRaisesRegex(ql.LatencyEvidenceError, "duplicate"):
            ql.analyze([sample(0, 100, 10), sample(0, 200, 10)], capacity=8)
        with self.assertRaisesRegex(ql.LatencyEvidenceError, "depth"):
            ql.analyze([sample(0, 100, 10, depth=9)], capacity=8)

    def test_oversized_trace_is_refused_before_analysis(self):
        trace = [sample(i, i, 1) for i in range(ql.MAX_SAMPLES + 1)]
        with self.assertRaisesRegex(ql.LatencyEvidenceError, "sample bound"):
            ql.analyze(trace, capacity=8)

    def test_invalid_bounds_and_container_are_refused(self):
        for capacity in (0, -1, True, 8.0, ql.MAX_SAMPLES + 1):
            with self.subTest(capacity=capacity):
                with self.assertRaises(ql.LatencyEvidenceError):
                    ql.analyze([], capacity=capacity)
        for budget in (0, -1, True, 1.0, ql.MAX_LATENCY_NS + 1):
            with self.subTest(budget=budget):
                with self.assertRaises(ql.LatencyEvidenceError):
                    ql.analyze([], capacity=8, budget_ns=budget)
        for trace in (None, "trace", iter([]), {0: 1}, [{"sequence": 0}]):
            with self.subTest(trace=type(trace).__name__):
                with self.assertRaises(ql.LatencyEvidenceError):
                    ql.analyze(trace, capacity=8)

    def test_module_has_no_clock_thread_socket_or_file_dependency(self):
        source = (Path(__file__).resolve().parents[1] /
                  "canopy_features/performance/queue_latency.py").read_text()
        # Scan the executable module, not its prose: the docstring names the
        # dependencies it promises not to use.
        code = source
        docstring = ast.get_docstring(ast.parse(source))
        if docstring:
            code = source.replace(docstring, "")
        for token in ("QTimer", "Thread(", "socket", "subprocess", "asyncio",
                      "time.sleep", "import time", "import os", "open(",
                      "random", "requests", "while True"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
