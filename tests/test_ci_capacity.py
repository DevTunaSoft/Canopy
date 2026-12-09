"""Tests for the CI capacity measurement tool. No network, no real gh.

Every test builds the same run objects ``gh run list --json`` returns, so the
aggregation and the sustainable-rate arithmetic are pinned without a live
repository.
"""
from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "qa"))

from ci_capacity import (  # noqa: E402
    CapacityError,
    DEFAULT_CONTEXTS,
    INVALIDATION_ASSUMPTION,
    burst_hours,
    burst_schedule,
    bottleneck_capacity,
    build_report,
    discover_workflows,
    format_table,
    main,
    percentile,
    sustainable_merges_per_hour,
    summarise,
)

T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)


def run(
    conclusion: str = "success",
    duration: int = 600,
    wait: int = 0,
    branch: str = "feat/x",
    created: datetime = T0,
    status: str = "completed",
) -> dict:
    started = created + timedelta(seconds=wait)
    updated = started + timedelta(seconds=duration)
    return {
        "databaseId": 1,
        "status": status,
        "conclusion": conclusion,
        "createdAt": created.isoformat(),
        "startedAt": started.isoformat(),
        "updatedAt": updated.isoformat(),
        "headSha": "a" * 40,
        "headBranch": branch,
        "event": "pull_request",
        "attempt": 1,
    }


def stats_with_rate(rate: float):
    return summarise("c", "w.yml", [run(duration=int(3600 / rate))] if rate > 0 else [])


class PercentileTests(unittest.TestCase):
    def test_nearest_rank_p90_is_an_observed_value(self):
        values = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
        self.assertEqual(percentile(values, 0.90), 90)

    def test_single_value_is_its_own_p90(self):
        self.assertEqual(percentile([77], 0.90), 77)

    def test_empty_sample_is_an_error_not_a_zero(self):
        with self.assertRaises(ValueError):
            percentile([], 0.90)


def _stats(rows: list):
    return summarise("qt-evidence", "classic-qt.yml", rows)


AGGREGATION_CASES = [
    {
        "label": "even sample: median of 100/200/300/400",
        "runs": [run(duration=d) for d in (100, 200, 300, 400)],
        "expect": {"completed": 4, "median_duration_s": 250.0},
    },
    {
        "label": "odd sample: median and nearest-rank p90",
        "runs": [run(duration=d) for d in (100, 200, 300, 400, 500)],
        "expect": {"median_duration_s": 300.0, "p90_duration_s": 500.0},
    },
    {
        "label": "queue wait is the median and p90 of started minus created",
        "runs": [run(duration=100, wait=w) for w in (0, 0, 0, 0, 0, 0, 0, 0, 0, 743)],
        "expect": {"median_wait_s": 0.0, "p90_wait_s": 0.0},
    },
    {
        "label": "cancelled fraction is over terminal runs",
        "runs": [run(), run(), run(), run(conclusion="cancelled")],
        "expect": {"completed": 4, "cancelled": 1, "cancelled_fraction": 0.25},
    },
    {
        "label": "superseded needs a later run on the same branch",
        "runs": [
            run(conclusion="cancelled", created=T0),
            run(conclusion="success", branch="feat/x", created=T0 + timedelta(hours=1)),
            run(conclusion="cancelled", branch="feat/y", created=T0 + timedelta(hours=2)),
        ],
        "expect": {"cancelled": 2, "superseded": 1, "superseded_fraction": 1 / 3},
    },
    {
        "label": "cancelled on a different branch is not superseded",
        "runs": [run(conclusion="cancelled", branch="feat/a"), run(conclusion="success", branch="feat/b")],
        "expect": {"superseded": 0},
    },
    {
        "label": "empty history has no durations and no rate",
        "runs": [],
        "expect": {
            "runs": 0,
            "completed": 0,
            "median_duration_s": None,
            "p90_duration_s": None,
            "runs_per_hour": 0.0,
            "cancelled_fraction": 0.0,
        },
    },
    {
        "label": "in-progress runs stay out of duration and rate",
        "runs": [run(duration=600), run(status="in_progress", conclusion="", duration=9)],
        "expect": {"runs": 2, "completed": 1, "median_duration_s": 600.0},
    },
    {
        "label": "negative duration is skipped, not averaged in",
        "runs": lambda: [
            dict(run(duration=60), updatedAt=(T0 - timedelta(seconds=30)).isoformat()),
            run(duration=120),
        ],
        "expect": {"completed": 1, "skipped": 1, "median_duration_s": 120.0},
    },
    {
        "label": "runs per hour uses the sample window",
        "runs": [run(duration=0, created=T0), run(duration=0, created=T0 + timedelta(hours=1))],
        "expect": {"window_hours": 1.0, "runs_per_hour": 2.0},
    },
]


class AggregationTests(unittest.TestCase):
    def test_aggregation_table(self):
        for case in AGGREGATION_CASES:
            with self.subTest(label=case["label"]):
                stats = _stats(case["runs"]() if callable(case["runs"]) else case["runs"])
                for field, want in case["expect"].items():
                    if isinstance(want, float):
                        self.assertAlmostEqual(getattr(stats, field), want, places=6, msg=field)
                    else:
                        self.assertEqual(getattr(stats, field), want, field)


class SustainableRateTests(unittest.TestCase):
    def test_full_invalidation_divides_capacity_by_open_pulls(self):
        self.assertEqual(sustainable_merges_per_hour(40.0, 80), 0.5)
        self.assertEqual(sustainable_merges_per_hour(43.3, 1), 43.3)

    def test_bottleneck_is_the_slowest_lane(self):
        lanes = [stats_with_rate(30), stats_with_rate(12), stats_with_rate(25)]
        self.assertEqual(bottleneck_capacity(lanes), 12.0)

    def test_zero_capacity_yields_zero_not_a_division_error(self):
        self.assertEqual(sustainable_merges_per_hour(0.0, 10), 0.0)

    def test_open_pulls_below_one_is_rejected(self):
        with self.assertRaises(ValueError):
            sustainable_merges_per_hour(40.0, 0)

    def test_burst_schedule_doubles_the_queue_each_merge(self):
        self.assertEqual(burst_schedule(2, 4), [2, 4, 8, 16])

    def test_burst_cost_grows_and_last_merge_exceeds_one_hour(self):
        schedule = burst_schedule(2, 4)
        hours = burst_hours(schedule, 10.0)
        self.assertEqual(hours, [0.2, 0.4, 0.8, 1.6])
        self.assertGreater(hours[-1], 1.0)
        self.assertAlmostEqual(sum(hours), 3.0)

    def test_burst_rate_falls_as_the_queue_doubles(self):
        schedule = burst_schedule(2, 4)
        rates = [sustainable_merges_per_hour(10.0, depth) for depth in schedule]
        self.assertEqual(rates, [5.0, 2.5, 1.25, 0.625])


class ReportTests(unittest.TestCase):
    def test_table_names_every_column_and_the_assumption(self):
        stats = [
            summarise("foundation", "foundation.yml", [run(duration=200)]),
            summarise("qt-evidence", "classic-qt.yml", [run(duration=500, conclusion="cancelled"),
                                                        run(duration=500)]),
        ]
        report = build_report(stats, 8, 500, "fixtures")
        table = format_table(report)
        for heading in ("CONTEXT", "MED s", "P90 s", "WAIT", "RUNS/H", "CANC", "SUP"):
            self.assertIn(heading, table)
        self.assertIn(INVALIDATION_ASSUMPTION, table)
        self.assertIn("sustainable merge rate at 8 open pull requests", table)

    def test_report_sensitivity_halves_the_queue(self):
        stats = [summarise("qt-evidence", "classic-qt.yml", [run(duration=600)])]
        report = build_report(stats, 16, 500, "fixtures")
        widths = [point["open_pulls"] for point in report["invalidation"]["sensitivity"]]
        self.assertEqual(widths, [16, 8, 4, 2, 1])
        self.assertEqual(report["capacity_runs_per_hour"], 6.0)


def _write_fixture(raw: str) -> str:
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    with handle:
        handle.write(raw)
    return handle.name


FAIL_CLOSED_CASES = [
    {
        "label": "fixture missing a requested context",
        "raw": json.dumps({"foundation": [run(duration=200)]}),
        "contexts": ("foundation", "qt-evidence"),
        "expect": "missing context",
    },
    {
        "label": "fixture with an unknown context",
        "raw": json.dumps({"foundation": [], "surprise": []}),
        "contexts": ("foundation",),
        "expect": "unknown context",
    },
    {
        "label": "fixture that is not JSON",
        "raw": "{not json",
        "contexts": ("foundation",),
        "expect": "cannot read fixture file",
    },
]


class FixtureCliTests(unittest.TestCase):
    def _fixture(self, contexts=("foundation", "qt-evidence")) -> str:
        payload = {
            "foundation": [run(duration=200)],
            "qt-evidence": [run(duration=600), run(duration=600, conclusion="cancelled")],
        }
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        with handle:
            json.dump({key: payload[key] for key in contexts}, handle)
        self.addCleanup(Path(handle.name).unlink)
        return handle.name

    def test_json_output_is_machine_readable_and_computes_the_rate(self):
        path = self._fixture()
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([
                "--fixtures", path,
                "--context", "foundation",
                "--context", "qt-evidence",
                "--open-prs", "8",
                "--json",
            ])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["schema"], 1)
        self.assertEqual(len(payload["contexts"]), 2)
        self.assertEqual(payload["open_pulls"], 8)
        self.assertIsNotNone(payload["invalidation"]["sustainable_merges_per_hour"])

    def test_table_output_runs_without_network(self):
        path = self._fixture()
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--fixtures", path, "--context", "foundation", "--context", "qt-evidence"])
        self.assertEqual(code, 0)
        self.assertIn("CONTEXT", out.getvalue())
        self.assertIn("not computed", out.getvalue())

    def test_fixture_errors_fail_closed(self):
        for case in FAIL_CLOSED_CASES:
            with self.subTest(label=case["label"]):
                path = _write_fixture(case["raw"])
                self.addCleanup(Path(path).unlink)
                err = io.StringIO()
                args = ["--fixtures", path] + [part for ctx in case["contexts"] for part in ("--context", ctx)]
                with redirect_stderr(err), redirect_stdout(io.StringIO()):
                    code = main(args)
                self.assertEqual(code, 2)
                self.assertIn(case["expect"], err.getvalue())


class WorkflowDiscoveryTests(unittest.TestCase):
    def test_context_maps_to_the_workflow_that_declares_it_as_a_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "foundation.yml").write_text(
                "name: Foundation\njobs:\n  foundation:\n    runs-on: ubuntu-latest\n",
                encoding="utf-8",
            )
            (root / "qt.yml").write_text(
                "name: Qt\njobs:\n  qt-evidence:\n    runs-on: ubuntu-latest\n", encoding="utf-8"
            )
            found = discover_workflows(("foundation", "qt-evidence"), root)
        self.assertEqual(found, {"foundation": "foundation.yml", "qt-evidence": "qt.yml"})

    def test_missing_job_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "foundation.yml").write_text("jobs:\n  foundation:\n", encoding="utf-8")
            with self.assertRaises(CapacityError):
                discover_workflows(("foundation", "qt-evidence"), root)


if __name__ == "__main__":
    unittest.main()
