"""Offline tests for monotonic, bounded idle-CPU arithmetic.

No host measurement, clock read or background sampling is performed.
"""
import math
from pathlib import Path
import unittest

from canopy_features.performance.cpu_idle_samples import (
    MAX_SAMPLES,
    MAX_TICKS,
    CounterResetError,
    CpuSample,
    SampleError,
    ZeroDurationError,
    idle_percentage,
    window_idle_percentage,
)

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features"
          / "performance" / "cpu_idle_samples.py")


def sample(time_seconds, idle, total):
    return CpuSample(time_seconds, idle, total)


class IdlePercentageTests(unittest.TestCase):
    def test_fully_idle_and_fully_busy(self):
        a = sample(10.0, 100, 1000)
        b = sample(11.0, 1100, 2000)
        self.assertAlmostEqual(idle_percentage(a, b), 100.0)
        c = sample(12.0, 1100, 3000)
        self.assertAlmostEqual(idle_percentage(b, c), 0.0)

    def test_mixed_idle_fraction(self):
        a = sample(0.0, 100, 1000)
        b = sample(2.5, 160, 1500)
        self.assertAlmostEqual(idle_percentage(a, b), 12.0)

    def test_counter_reset_is_a_distinct_refusal(self):
        a = sample(1.0, 300, 900)
        for bad in (sample(2.0, 50, 950), sample(2.0, 310, 850)):
            with self.subTest(bad=bad):
                with self.assertRaises(CounterResetError) as ctx:
                    idle_percentage(a, bad)
                self.assertIsInstance(ctx.exception, SampleError)

    # One row per former sibling method: the label is that method's name and the
    # pair is that method's own two samples. Each row demands its own error.
    REFUSED_PAIRS = (
        # label, first sample, second sample, expected error
        ('test_zero_duration_is_refused', (5.0, 100, 1000), (5.0, 110, 1100),
         ZeroDurationError),
        ('test_non_monotonic_time_is_refused', (6.0, 100, 1000), (5.0, 110, 1100),
         SampleError),
        ('test_unchanged_total_is_refused', (5.0, 100, 1000), (6.0, 100, 1000),
         SampleError),
    )

    def test_bad_windows_are_refused(self):
        for label, first, second, error in self.REFUSED_PAIRS:
            with self.subTest(label):
                with self.assertRaises(error):
                    idle_percentage(sample(*first), sample(*second))

    def test_invalid_samples_are_refused(self):
        good = sample(5.0, 100, 1000)
        bad_samples = (
            ("not a sample", lambda: None),
            ("bool time", lambda: CpuSample(True, 100, 1000)),
            ("nan time", lambda: CpuSample(float("nan"), 100, 1000)),
            ("infinite time", lambda: CpuSample(float("inf"), 100, 1000)),
            ("negative time", lambda: sample(-1.0, 100, 1000)),
            ("bool tick", lambda: CpuSample(1.0, True, 1000)),
            ("float tick", lambda: CpuSample(1.0, 100.0, 1000)),
            ("negative tick", lambda: sample(1.0, -1, 1000)),
            ("idle exceeds total", lambda: sample(1.0, 1100, 1000)),
            ("counter over bound", lambda: sample(1.0, 100, MAX_TICKS + 1)),
        )
        for label, build in bad_samples:
            with self.subTest(label=label):
                with self.assertRaises(SampleError):
                    idle_percentage(build(), good)

    def test_sample_is_immutable_and_self_validating(self):
        with self.assertRaises(SampleError):
            CpuSample(math.inf, 0, 1)
        self.assertEqual(sample(1.0, 2, 3).idle_ticks, 2)


class WindowTests(unittest.TestCase):
    def test_last_pair_of_a_bounded_history_is_used(self):
        samples = tuple(sample(float(i), i * 10, i * 100 + 1000)
                        for i in range(10))
        self.assertAlmostEqual(window_idle_percentage(samples), 10.0)

    def test_a_reset_anywhere_in_the_window_is_refused(self):
        samples = (sample(1.0, 300, 900), sample(2.0, 320, 1000),
                   sample(3.0, 10, 1100))
        with self.assertRaises(CounterResetError):
            window_idle_percentage(samples)

    def test_too_few_or_too_many_samples_are_refused(self):
        with self.assertRaises(SampleError):
            window_idle_percentage((sample(1.0, 100, 1000),))
        history = tuple(sample(float(i), i, i + 1) for i in range(MAX_SAMPLES + 1))
        with self.assertRaises(SampleError):
            window_idle_percentage(history)

    def test_non_sequence_and_non_sample_entries_are_refused(self):
        with self.assertRaises(SampleError):
            window_idle_percentage("samples")
        with self.assertRaises(SampleError):
            window_idle_percentage((sample(1.0, 1, 2), "not a sample"))

    def test_list_input_is_accepted(self):
        self.assertAlmostEqual(
            window_idle_percentage([sample(1.0, 10, 100), sample(2.0, 20, 200)]),
            10.0)


class NoBackgroundWorkTests(unittest.TestCase):
    def test_source_has_no_polling_clock_or_file_hooks(self):
        code = MODULE.read_text(encoding="utf-8")
        for token in ("time.sleep", "QTimer", "while True", "threading",
                      "subprocess", "socket", "import os", "open("):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
