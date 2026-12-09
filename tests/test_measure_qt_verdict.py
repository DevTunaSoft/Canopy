"""The idle verdict fails only on a gross regression and never invents one."""
import json
from pathlib import Path
import tempfile
import unittest

from tools import measure_qt

BASELINE = Path(__file__).resolve().parents[1] / "docs/evidence" / "qt-idle-baseline.json"


def sample(cpu=0.010, pss=65267, backend="software"):
    return {"cpu_percent_one_core": cpu, "pss_kib_start": 59511,
            "pss_kib_end": pss, "backend": backend}


class BaselineFileTests(unittest.TestCase):
    def test_recorded_envelope_is_the_measured_ci_baseline(self):
        data = json.loads(BASELINE.read_text(encoding="utf-8"))
        self.assertEqual(data["kind"], "qt-idle-baseline")
        self.assertEqual(data["environment"]["platform"], "linux")
        self.assertEqual(data["sample_count"], 8)
        self.assertEqual(data["cpu_percent_one_core"]["max"], 0.017)
        self.assertEqual(data["pss_kib"]["end_max"], 65267)
        baseline, reason = measure_qt.load_baseline(BASELINE)
        self.assertIsNone(reason)
        self.assertEqual(baseline["cpu_max"], 0.017)
        self.assertEqual(baseline["pss_max"], 65267)

    def test_missing_or_malformed_baseline_returns_no_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.json"
            broken.write_text('{"kind": "qt-idle-baseline"}', encoding="utf-8")
            self.assertIsNone(measure_qt.load_baseline(Path(tmp) / "nope.json")[0])
            self.assertIsNone(measure_qt.load_baseline(broken)[0])
        self.assertIsNone(measure_qt.load_baseline(None)[0])


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.baseline, _ = measure_qt.load_baseline(BASELINE)

    def check(self, value, platform="linux"):
        return measure_qt.verdict(value, self.baseline, platform=platform)

    def test_sample_at_baseline_passes_and_shows_the_comparison(self):
        status, line = self.check(sample())
        self.assertEqual(status, "PASS")
        self.assertTrue(line.startswith("QT_IDLE_VERDICT PASS"))
        self.assertIn("cpu=0.010%", line)
        self.assertIn("limit 0.034%", line)
        self.assertIn("pss_end=65267 KiB", line)
        self.assertIn("limit 130534 KiB", line)

    def test_synthetic_cpu_regression_fails(self):
        status, line = self.check(sample(cpu=100.0))
        self.assertEqual(status, "FAIL")
        self.assertIn("gross regression", line)
        self.assertIn("cpu=100.000%", line)

    def test_synthetic_memory_regression_fails(self):
        status, line = self.check(sample(pss=200_000))
        self.assertEqual(status, "FAIL")
        self.assertIn("pss_end=200000 KiB", line)

    def test_a_value_exactly_on_the_limit_is_not_a_regression(self):
        self.assertEqual(self.check(sample(cpu=0.034, pss=130534))[0], "PASS")

    def test_unknown_baseline_prints_no_baseline_and_passes(self):
        status, line = measure_qt.verdict(sample(), None, "no --baseline given",
                                          platform="linux")
        self.assertEqual(status, "NO_BASELINE")
        self.assertTrue(line.startswith("NO_BASELINE:"))
        self.assertIn("cpu=0.010%", line)

    def test_other_platform_or_backend_is_not_compared(self):
        self.assertEqual(self.check(sample(), platform="win32")[0], "NO_BASELINE")
        self.assertEqual(self.check(sample(backend="opengl"))[0], "NO_BASELINE")


if __name__ == "__main__":
    unittest.main()
