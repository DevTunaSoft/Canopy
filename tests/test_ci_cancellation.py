"""Collected tests for ``tools/qa/ci_cancellation.py``.

The cause-attribution and pricing rules of the CI cancellation report were
written as an embedded ``--self-test`` class inside the tool, where no
collector saw them. They live here so ``unittest discover -s tests`` runs
them; the tool's ``--self-test`` now delegates to this module.

Every row is a fixture pair (``gh run list`` records in, expected cause or
summary field out). Rows are subTests: one broken rule fails one labelled row.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "qa"))

from ci_cancellation import (  # noqa: E402
    CAUSE_BASE_MERGE,
    CAUSE_FAILURE_ELSEWHERE,
    CAUSE_MANUAL,
    CAUSE_NEW_COMMIT,
    CAUSE_ORDER,
    CAUSE_SAME_HEAD_RERUN,
    CAUSE_UNCLASSIFIED,
    DEFAULT_BASE_BRANCH,
    build_report,
    parse_ts,
    render_table,
)


def _run(
    run_id: int,
    sha: str,
    branch: str = "feat/a",
    event: str = "pull_request",
    created: str = "2026-12-04T10:00:00Z",
    started: str | None = "2026-12-04T10:00:00Z",
    updated: str = "2026-12-04T10:08:00Z",
    conclusion: str | None = "cancelled",
    status: str = "completed",
) -> dict:
    return {
        "databaseId": run_id,
        "event": event,
        "status": status,
        "conclusion": conclusion,
        "headSha": sha,
        "headBranch": branch,
        "createdAt": created,
        "startedAt": started,
        "updatedAt": updated,
        "displayTitle": "fixture",
        "url": f"https://example.invalid/run/{run_id}",
        "attempt": 1,
    }


def _dig(report: dict, path: str):
    for part in path.split("."):
        report = report[int(part)] if isinstance(report, list) else report[part]
    return report


def _check(case: unittest.TestCase, report: dict, expect: dict) -> None:
    for path, want in expect.items():
        if callable(want):
            case.assertTrue(want(report), path)
        else:
            case.assertEqual(_dig(report, path), want, path)


def _report(row: dict) -> dict:
    findings, summary = build_report(
        row["runs"], merges=row.get("merges"), commit_facts=row.get("facts"), peer_failures=row.get("peer")
    )
    return {"findings": findings, "summary": summary}


def _after(
    run_id: int,
    sha: str,
    at: str,
    started: str | None = None,
    updated: str = "2026-12-04T10:16:00Z",
    conclusion: str = "success",
    **over,
) -> dict:
    """A run created at ``at`` that reached a verdict; timing defaults to a 10:16 end."""
    return _run(run_id, sha, created=at, started=started or at, updated=updated, conclusion=conclusion, **over)


CAUSES = [
    {
        "label": "single-parent successor is the author's new commit",
        "runs": [_run(1, "aaa"), _after(2, "bbb", "2026-12-04T10:08:01Z")],
        "facts": {"bbb": {"parents": ["aaa"], "message": "fix: more"}},
        "expect": {"findings.0.cause": CAUSE_NEW_COMMIT, "findings.0.successor_id": 2},
    },
    {
        "label": "base commit landing mid-run makes the successor a base merge",
        "runs": [
            _run(1, "aaa", updated="2026-12-04T10:08:30Z"),
            _run(9, "tip2", branch="integration/x", event="push",
                 created="2026-12-04T10:04:00Z", started="2026-12-04T10:04:00Z", updated="2026-12-04T10:13:00Z", conclusion="success"),
            _after(2, "ccc", "2026-12-04T10:08:31Z"),
        ],
        "facts": {"ccc": {"parents": ["aaa", "tip2"], "message": "Merge integration/x into feat/a"}},
        "expect": {
            "findings.0.cause": CAUSE_BASE_MERGE,
            "findings.0.evidence": "merged a base-branch commit that landed after this run started",
        },
    },
    {
        "label": "merge commit without the base branch in its message is not a base merge",
        "runs": [_run(1, "aaa", updated="2026-12-04T10:05:00Z"), _after(2, "bbb", "2026-12-04T10:05:01Z")],
        "facts": {"bbb": {"parents": ["aaa", "sibling"], "message": "Merge feat/other into feat/a"}},
        "expect": {"findings.0.cause": CAUSE_NEW_COMMIT},
    },
    {
        "label": "push run on the base branch is superseded by definition",
        "runs": [
            _run(1, "tip1", branch=DEFAULT_BASE_BRANCH, event="push", updated="2026-12-04T10:06:00Z"),
            _run(2, "tip2", branch=DEFAULT_BASE_BRANCH, event="push",
                 created="2026-12-04T10:06:01Z", started="2026-12-04T10:06:01Z", updated="2026-12-04T10:15:00Z", conclusion="success"),
        ],
        "facts": {},
        "expect": {
            "findings.0.cause": CAUSE_BASE_MERGE,
            "findings.0.evidence": "base-branch push superseded by the next merge commit",
        },
    },
    {
        "label": "PR run killed by another PR's merge names that merge as successor",
        "runs": [
            _run(1, "bbb", branch="fix/b"),
            _run(5, "tip7", branch=DEFAULT_BASE_BRANCH, event="push",
                 created="2026-12-04T10:03:00Z", started="2026-12-04T10:03:00Z", updated="2026-12-04T10:11:00Z", conclusion="success"),
            _after(2, "ddd", "2026-12-04T10:08:05Z", branch="fix/b"),
        ],
        "facts": {"ddd": {"parents": ["bbb", "tip7"], "message": "Merge branch 'integration/x' into fix/b"}},
        "expect": {"findings.0.cause": CAUSE_BASE_MERGE, "findings.0.successor_head_sha": "ddd"},
    },
    {
        "label": "identical head SHA re-run is its own cause",
        "runs": [_run(1, "aaa", updated="2026-12-04T10:04:00Z"), _after(2, "aaa", "2026-12-04T10:04:01Z")],
        "expect": {"findings.0.cause": CAUSE_SAME_HEAD_RERUN},
    },
    {
        "label": "no later run on the ref is a manual cancel",
        "runs": [_run(1, "aaa", updated="2026-12-04T10:03:00Z"), _after(2, "bbb", "2026-12-04T10:01:00Z", branch="feat/b")],
        "expect": {"findings.0.cause": CAUSE_MANUAL, "findings.0.successor_id": None},
    },
    {
        "label": "no successor while a peer workflow failed is failure elsewhere",
        "runs": [_run(1, "aaa", updated="2026-12-04T10:03:00Z")],
        "peer": {"aaa": parse_ts("2026-12-04T10:02:00Z")},
        "expect": {"findings.0.cause": CAUSE_FAILURE_ELSEWHERE},
    },
    {
        "label": "missing commit facts are unclassified, never guessed",
        "runs": [_run(1, "aaa", updated="2026-12-04T10:05:00Z"), _after(2, "bbb", "2026-12-04T10:05:01Z")],
        "expect": {
            "findings.0.cause": CAUSE_UNCLASSIFIED,
            "summary.by_cause.unclassified.count": 1,
        },
    },
    {
        "label": "successor is found from unsorted input",
        "runs": [_after(2, "bbb", "2026-12-04T10:08:01Z"), _run(1, "aaa")],
        "facts": {"bbb": {"parents": ["aaa"], "message": "x"}},
        "expect": {"findings.0.successor_id": 2},
    },
]

PRICING = [
    {
        "label": "wasted minutes run from started_at, not created_at",
        "runs": [
            _run(1, "aaa", started="2026-12-04T10:02:00Z", updated="2026-12-04T10:12:00Z"),
            _after(2, "bbb", "2026-12-04T10:12:30Z"),
        ],
        "facts": {"bbb": {"parents": ["aaa"], "message": "x"}},
        "expect": {"summary.cancelled_runner_minutes": 10.0},
    },
    {
        "label": "a queued run that never started costs nothing",
        "runs": [
            _run(1, "aaa", started=None, updated="2026-12-04T10:00:00Z"),
            _after(2, "bbb", "2026-12-04T10:00:05Z"),
        ],
        "facts": {"bbb": {"parents": ["aaa"], "message": "x"}},
        "expect": {"summary.cancelled_runner_minutes": 0.0, "summary.cancelled_runs": 1},
    },
    {
        "label": "cause shares sum to one hundred",
        "runs": [
            _run(1, "aaa", updated="2026-12-04T10:05:00Z"),
            _run(2, "bbb", created="2026-12-04T10:05:01Z", started="2026-12-04T10:05:01Z", updated="2026-12-04T10:12:00Z"),
            _after(3, "ccc", "2026-12-04T10:12:01Z", updated="2026-12-04T10:20:00Z"),
        ],
        "facts": {"bbb": {"parents": ["aaa"], "message": "fix: next"}, "ccc": {"parents": ["bbb"], "message": "fix: last"}},
        "expect": {
            "findings.0.cause": CAUSE_NEW_COMMIT,
            "summary.by_cause.new_commit.count": 2,
            "shares": lambda r: abs(sum(r["summary"]["by_cause"][c]["share_of_cancellations"] for c in CAUSE_ORDER) - 100.0) < 0.1,
        },
    },
    {
        "label": "per-merge cost divides by the merge denominator",
        "runs": [_run(1, "aaa", updated="2026-12-04T10:10:00Z"), _after(2, "bbb", "2026-12-04T10:10:01Z", updated="2026-12-04T10:20:00Z")],
        "facts": {"bbb": {"parents": ["aaa"], "message": "x"}},
        "merges": 2,
        "expect": {"summary.merges": 2, "summary.cost_per_merge.wasted_minutes_per_merge": 5.0},
    },
    {
        "label": "never-cancel estimate tops each cancelled run up to the success median",
        "runs": [
            _run(1, "aaa", updated="2026-12-04T10:02:00Z"),
            _after(2, "bbb", "2026-12-04T10:02:00Z", updated="2026-12-04T10:12:00Z"),
            _after(3, "ccc", "2026-12-04T10:02:00Z", branch="feat/b", updated="2026-12-04T10:12:00Z"),
        ],
        "facts": {"bbb": {"parents": ["aaa"], "message": "x"}},
        "expect": {"summary.no_cancel_extra_minutes": 8.0, "summary.no_cancel_total_minutes": 30.0},
    },
    {
        "label": "a failed baseline prices the worst case",
        "runs": [
            _run(1, "aaa", updated="2026-12-04T10:02:00Z"),
            _after(2, "bbb", "2026-12-04T10:02:00Z", updated="2026-12-04T10:12:00Z"),
            _after(3, "ccc", "2026-12-04T10:00:00Z", branch="feat/c", updated="2026-12-04T10:30:00Z", conclusion="failure"),
        ],
        "facts": {"bbb": {"parents": ["aaa"], "message": "x"}},
        "expect": {"summary.median_failure_minutes": 30.0, "summary.no_cancel_extra_minutes_if_failed": 28.0},
    },
]

WINDOW = [
    {
        "label": "empty history renders a zero report",
        "runs": [],
        "expect": {
            "findings": [],
            "summary.concluded_runs": 0,
            "summary.cancelled_runs": 0,
            "summary.total_runner_minutes": 0.0,
            "render": lambda r: "no concluded runs" in render_table(r["findings"], r["summary"]),
        },
    },
    {
        "label": "in-progress runs are not concluded runs",
        "runs": [_run(1, "aaa", status="in_progress", conclusion=None, updated="2026-12-04T10:01:00Z")],
        "expect": {"findings": [], "summary.concluded_runs": 0},
    },
    {
        "label": "PR pass rate excludes cancelled runs",
        "runs": [
            _after(1, "aaa", "2026-12-04T10:00:00Z", updated="2026-12-04T10:09:00Z"),
            _after(2, "bbb", "2026-12-04T10:00:00Z", branch="feat/b", updated="2026-12-04T10:09:00Z", conclusion="failure"),
            _run(3, "ccc", branch="feat/c", updated="2026-12-04T10:09:00Z"),
        ],
        "expect": {"summary.pr_decided_runs": 2, "summary.pr_pass_rate": 50.0},
    },
    {
        "label": "queue time is the median of started minus created",
        "runs": [
            _after(1, "aaa", "2026-12-04T10:00:00Z", updated="2026-12-04T10:09:00Z"),
            _after(2, "bbb", "2026-12-04T10:00:00Z", branch="feat/b", started="2026-12-04T10:00:30Z", updated="2026-12-04T10:09:00Z"),
        ],
        "expect": {"summary.median_queue_seconds": 15.0},
    },
]


class CiCancellationTests(unittest.TestCase):
    """One subTest row per rule the report depends on."""

    def test_cause_is_attributed_from_the_successor_graph(self):
        for row in CAUSES:
            with self.subTest(label=row["label"]):
                _check(self, _report(row), row["expect"])

    def test_pricing_prices_the_window(self):
        for row in PRICING:
            with self.subTest(label=row["label"]):
                _check(self, _report(row), row["expect"])

    def test_window_bookkeeping_ignores_unfinished_runs(self):
        for row in WINDOW:
            with self.subTest(label=row["label"]):
                _check(self, _report(row), row["expect"])


if __name__ == "__main__":
    unittest.main()
