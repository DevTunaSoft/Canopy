#!/usr/bin/env python3
"""Attribute cancelled GitHub Actions runs to a cause and price the loss.

The Qt evidence workflow is the most expensive lane in this repository: a run
compiles Qt from source, stages the production icon pack and drives the
compiled binary under Xvfb. When such a run is cancelled it returns no verdict
and the runner minutes are gone.

This tool answers four questions for one workflow and one time window:

* which runs were cancelled, on what event and head SHA, and how long each ran;
* what replaced each one - a new commit on the same PR, a merge of another PR
  that forced the branch to re-sync, a manual cancel, or a failure elsewhere;
* how many runner minutes each cause wastes, and what that costs per merge;
* what would change if superseded runs were never cancelled.

Data comes from ``gh run list`` for the workflow plus, when available,
``gh api .../commits/<sha>`` to tell a base-branch merge apart from an author
commit, ``gh pr list --state merged`` for the merge denominator and a second
``gh run list`` for peer-workflow failures. Every fact can also come from a
captured fixture (``--from-json``) so the analysis is reproducible offline.

Causes
------
``base_merge``
    A commit landed on the base branch while the run was executing and the
    branch was re-synced onto it, producing a new head that superseded the
    running one. This is the up-to-date rule's cost, not a wasted push.
``new_commit``
    The author pushed new work (a non-merge commit) that superseded the run.
    This is the class a ``cancel-in-progress`` policy is designed to discard.
``same_head_rerun``
    The identical head SHA was run again (base moved without a head change).
``manual``
    Cancelled with no later run on the same ref: a manual cancel, or the ref
    was deleted.
``failure_elsewhere``
    Cancelled with no later run on the same ref while a different workflow was
    failing on the same head.

Usage::

    python tools/qa/ci_cancellation.py --workflow classic-qt.yml --limit 500
    python tools/qa/ci_cancellation.py --workflow classic-qt.yml --json
    python tools/qa/ci_cancellation.py --from-json fixture.json
    python tools/qa/ci_cancellation.py --self-test

Exit status is 0 on a successful report, 2 when the data cannot be read.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_REPO = "DevTunaSoft/Canopy"
DEFAULT_WORKFLOW = "classic-qt.yml"
DEFAULT_BASE_BRANCH = "integration/canopy-plasma6-20261127"

CAUSE_BASE_MERGE = "base_merge"
CAUSE_NEW_COMMIT = "new_commit"
CAUSE_SAME_HEAD_RERUN = "same_head_rerun"
CAUSE_MANUAL = "manual"
CAUSE_FAILURE_ELSEWHERE = "failure_elsewhere"
CAUSE_UNCLASSIFIED = "unclassified"

CAUSE_ORDER = (
    CAUSE_BASE_MERGE,
    CAUSE_NEW_COMMIT,
    CAUSE_SAME_HEAD_RERUN,
    CAUSE_MANUAL,
    CAUSE_FAILURE_ELSEWHERE,
    CAUSE_UNCLASSIFIED,
)

CAUSE_LABELS = {
    CAUSE_BASE_MERGE: "merge of another PR (base advanced, branch re-synced)",
    CAUSE_NEW_COMMIT: "new commit on the same PR",
    CAUSE_SAME_HEAD_RERUN: "same head SHA re-run",
    CAUSE_MANUAL: "manual cancel / ref gone",
    CAUSE_FAILURE_ELSEWHERE: "failure elsewhere",
    CAUSE_UNCLASSIFIED: "successor commit facts unavailable",
}

TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


# --------------------------------------------------------------------------
# field access helpers
# --------------------------------------------------------------------------


def _pick(record: Dict[str, Any], *names: str) -> Any:
    """Return the first present, non-None field under any of ``names``."""
    for name in names:
        if name in record and record[name] is not None:
            return record[name]
    return None


def parse_ts(value: Any) -> Optional[datetime]:
    """Parse an Actions/GraphQL timestamp; return None for missing values."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalise_run(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten a ``gh run list`` record into the fields this tool uses."""
    return {
        "id": _pick(raw, "databaseId", "id"),
        "event": (_pick(raw, "event") or "").strip(),
        "status": (_pick(raw, "status") or "").strip(),
        "conclusion": (_pick(raw, "conclusion") or "").strip() or None,
        "head_sha": _pick(raw, "headSha", "head_sha") or "",
        "head_branch": _pick(raw, "headBranch", "head_branch") or "",
        "created_at": parse_ts(_pick(raw, "createdAt", "created_at")),
        "started_at": parse_ts(_pick(raw, "startedAt", "run_started_at", "started_at")),
        "updated_at": parse_ts(_pick(raw, "updatedAt", "updated_at")),
        "display_title": _pick(raw, "displayTitle", "display_title") or "",
        "url": _pick(raw, "url") or "",
        "attempt": _pick(raw, "attempt") or 1,
    }


def run_seconds(run: Dict[str, Any]) -> float:
    """Seconds the job held a runner. Queued runs that never started are 0."""
    started = run["started_at"] or run["created_at"]
    if started is None or run["updated_at"] is None:
        return 0.0
    return max(0.0, (run["updated_at"] - started).total_seconds())


def queue_seconds(run: Dict[str, Any]) -> Optional[float]:
    """Seconds spent queued before the runner started, if it ever did."""
    if run["created_at"] is None or run["started_at"] is None:
        return None
    return max(0.0, (run["started_at"] - run["created_at"]).total_seconds())


def _ref_key(run: Dict[str, Any]) -> str:
    """Identity of the thing a run validates.

    ``gh run list`` exposes the head branch but not the pull request number, and
    a ``pull_request`` run's ref is ``refs/pull/<n>/merge``. The head branch is
    therefore the stable key usable from the run list alone: one open PR per
    branch in this repository's workflow.
    """
    return run["head_branch"] or run["head_sha"]


# --------------------------------------------------------------------------
# classification
# --------------------------------------------------------------------------


def sort_runs(runs: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(
        runs,
        key=lambda r: (r["created_at"] or datetime.min.replace(tzinfo=timezone.utc), r["id"] or 0),
    )


def build_successor_index(runs: Sequence[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Map ref key -> runs on that ref, oldest first."""
    index: Dict[str, List[Dict[str, Any]]] = {}
    for run in sort_runs(runs):
        index.setdefault(_ref_key(run), []).append(run)
    return index


def find_successor(run: Dict[str, Any], index: Dict[str, List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    """First run on the same ref created strictly after ``run``."""
    for candidate in index.get(_ref_key(run), ()):
        if candidate is run:
            continue
        if run["created_at"] is None or candidate["created_at"] is None:
            continue
        if candidate["created_at"] > run["created_at"]:
            return candidate
    return None


def is_base_merge(
    successor: Dict[str, Any],
    run: Dict[str, Any],
    commit_facts: Dict[str, Dict[str, Any]],
    tip_shas: Dict[str, datetime],
    base_branch: str,
) -> Tuple[Optional[bool], str]:
    """Was the successor's head produced by merging the base branch in?

    Returns ``(matched, evidence)``; ``matched`` is None when the successor's
    commit facts are unavailable, so the run is reported as unclassified rather
    than silently attributed to the wrong cause. A push run on the base branch
    is superseded by definition: the next merge commit replaced the tip it was
    testing.
    """
    sha = successor["head_sha"]
    facts = commit_facts.get(sha) or {}
    parents = list(facts.get("parents") or [])
    message = str(facts.get("message") or "")

    if successor["event"] == "push" and base_branch and successor["head_branch"] == base_branch:
        return True, "base-branch push superseded by the next merge commit"

    if "parents" not in facts:
        if message and base_branch and base_branch in message:
            return True, "successor message names the base branch"
        return None, "no commit facts for the successor head"

    if len(parents) < 2:
        if message and base_branch and base_branch in message:
            return True, "successor message names the base branch"
        return False, "successor head is a single-parent commit"

    merged_parents = parents[1:]
    landed = [
        parent
        for parent in merged_parents
        if parent in tip_shas
        and run["created_at"] is not None
        and tip_shas[parent] > run["created_at"]
    ]
    if landed:
        return True, "merged a base-branch commit that landed after this run started"
    if base_branch and base_branch in message:
        return True, "merged the base branch (landing time not in the window)"
    return False, "merge commit that does not include the base branch"


def classify_cancellations(
    runs: Sequence[Dict[str, Any]],
    commit_facts: Optional[Dict[str, Dict[str, Any]]] = None,
    tip_shas: Optional[Dict[str, datetime]] = None,
    peer_failures: Optional[Dict[str, datetime]] = None,
    base_branch: str = DEFAULT_BASE_BRANCH,
) -> List[Dict[str, Any]]:
    """Attribute every cancelled run in ``runs`` to one cause."""
    commit_facts = commit_facts or {}
    tip_shas = tip_shas or {}
    peer_failures = peer_failures or {}
    index = build_successor_index(runs)
    findings: List[Dict[str, Any]] = []

    for run in sort_runs(runs):
        if run["conclusion"] != "cancelled":
            continue
        successor = find_successor(run, index)
        cause = ""
        evidence = ""
        if successor is None:
            failed_peer = peer_failures.get(run["head_sha"])
            if failed_peer and run["updated_at"] and failed_peer <= run["updated_at"]:
                cause, evidence = CAUSE_FAILURE_ELSEWHERE, "peer workflow failed before the cancel"
            else:
                cause, evidence = CAUSE_MANUAL, "no later run on the same ref"
        elif successor["head_sha"] == run["head_sha"]:
            cause, evidence = CAUSE_SAME_HEAD_RERUN, "identical head SHA re-run"
        else:
            merged, why = is_base_merge(successor, run, commit_facts, tip_shas, base_branch)
            if merged is None:
                cause = CAUSE_UNCLASSIFIED
            else:
                cause = CAUSE_BASE_MERGE if merged else CAUSE_NEW_COMMIT
            evidence = why

        ran = run_seconds(run)
        findings.append(
            {
                "run_id": run["id"],
                "event": run["event"],
                "branch": run["head_branch"],
                "head_sha": run["head_sha"],
                "created_at": run["created_at"].isoformat().replace("+00:00", "Z")
                if run["created_at"]
                else None,
                "ran_seconds": round(ran, 1),
                "wasted_minutes": round(ran / 60.0, 2),
                "cause": cause,
                "evidence": evidence,
                "successor_id": successor["id"] if successor else None,
                "successor_head_sha": successor["head_sha"] if successor else None,
                "successor_lag_seconds": round(
                    (successor["created_at"] - run["created_at"]).total_seconds(), 1
                )
                if successor and successor["created_at"] and run["created_at"]
                else None,
                "url": run["url"],
            }
        )
    return findings


# --------------------------------------------------------------------------
# pricing
# --------------------------------------------------------------------------


def _percentile(values: Sequence[float], fraction: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def summarise(
    runs: Sequence[Dict[str, Any]],
    findings: Sequence[Dict[str, Any]],
    merges: Optional[int] = None,
) -> Dict[str, Any]:
    """Total up wastes, shares and per-merge costs for the window."""
    concluded = [run for run in runs if run["conclusion"]]
    successes = [run_seconds(run) for run in concluded if run["conclusion"] == "success"]
    failures = [run_seconds(run) for run in concluded if run["conclusion"] == "failure"]
    cancelled = [run for run in concluded if run["conclusion"] == "cancelled"]

    total_minutes = sum(run_seconds(run) for run in concluded) / 60.0
    wasted_minutes = sum(item["wasted_minutes"] for item in findings)
    baseline = statistics.median(successes) if successes else 0.0

    by_cause: Dict[str, Dict[str, Any]] = {}
    for cause in CAUSE_ORDER:
        items = [item for item in findings if item["cause"] == cause]
        by_cause[cause] = {
            "label": CAUSE_LABELS[cause],
            "count": len(items),
            "share_of_cancellations": round(100.0 * len(items) / len(findings), 1) if findings else 0.0,
            "share_of_runs": round(100.0 * len(items) / len(concluded), 1) if concluded else 0.0,
            "wasted_minutes": round(sum(item["wasted_minutes"] for item in items), 1),
            "median_run_minutes": round(statistics.median([item["ran_seconds"] for item in items]) / 60.0, 1)
            if items
            else 0.0,
            "evidence": sorted({item["evidence"] for item in items}),
        }

    # Cost of never cancelling: every superseded run would hold its runner for
    # as long as a run normally takes. Queued-and-killed runs therefore cost a
    # full run; already-long runs cost only their remaining tail. The second
    # figure prices the opposite assumption - that every cancelled run was on
    # its way to failing, and failures here run much longer than successes.
    failure_baseline = statistics.median(failures) if failures else baseline
    extra_seconds = sum(max(0.0, baseline - item["ran_seconds"]) for item in findings)
    extra_seconds_if_failed = sum(max(0.0, failure_baseline - item["ran_seconds"]) for item in findings)
    queue_samples = [q for q in (queue_seconds(run) for run in runs) if q is not None]
    pr_decided = [
        run for run in concluded if run["event"] == "pull_request" and run["conclusion"] in ("success", "failure")
    ]
    pr_passed = sum(1 for run in pr_decided if run["conclusion"] == "success")

    summary = {
        "runs": len(runs),
        "concluded_runs": len(concluded),
        "cancelled_runs": len(cancelled),
        "cancelled_share_of_runs": round(100.0 * len(cancelled) / len(concluded), 1) if concluded else 0.0,
        "failure_runs": len(failures),
        "success_runs": len(successes),
        "pr_pass_rate": round(100.0 * pr_passed / len(pr_decided), 1) if pr_decided else 0.0,
        "pr_decided_runs": len(pr_decided),
        "median_success_minutes": round(baseline / 60.0, 1) if successes else None,
        "p90_success_minutes": round((_percentile(successes, 0.9) or 0.0) / 60.0, 1) if successes else None,
        "median_failure_minutes": round(statistics.median(failures) / 60.0, 1) if failures else None,
        "median_cancelled_minutes": round(
            statistics.median([item["ran_seconds"] for item in findings]) / 60.0, 1
        )
        if findings
        else 0.0,
        "median_queue_seconds": round(statistics.median(queue_samples), 1) if queue_samples else None,
        "total_runner_minutes": round(total_minutes, 1),
        "cancelled_runner_minutes": round(wasted_minutes, 1),
        "cancelled_share_of_minutes": round(100.0 * wasted_minutes / total_minutes, 1) if total_minutes else 0.0,
        "no_cancel_extra_minutes": round(extra_seconds / 60.0, 1),
        "no_cancel_total_minutes": round(total_minutes + extra_seconds / 60.0, 1),
        "no_cancel_extra_minutes_if_failed": round(extra_seconds_if_failed / 60.0, 1),
        "by_cause": by_cause,
        "merges": merges,
        "cost_per_merge": {},
    }

    if merges:
        summary["cost_per_merge"] = {
            "runs_per_merge": round(len(concluded) / merges, 1),
            "runner_minutes_per_merge": round(total_minutes / merges, 1),
            "wasted_minutes_per_merge": round(wasted_minutes / merges, 1),
            "useful_minutes_per_merge": round((total_minutes - wasted_minutes) / merges, 1),
            "no_cancel_minutes_per_merge": round((total_minutes + extra_seconds / 60.0) / merges, 1),
            "no_cancel_extra_per_merge": round(extra_seconds / 60.0 / merges, 1),
            "no_cancel_extra_per_merge_if_failed": round(extra_seconds_if_failed / 60.0 / merges, 1),
        }
    return summary


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def render_table(findings: Sequence[Dict[str, Any]], summary: Dict[str, Any], rows: Optional[int] = None) -> str:
    """Human-readable report: per-run table plus the priced summary."""
    lines: List[str] = []
    if not summary["concluded_runs"]:
        lines.append("no concluded runs in the selected window")
        return "\n".join(lines)

    header = f"{'RUN':>12}  {'EVENT':<12} {'BRANCH':<34} {'HEAD':<10} {'RAN':>7}  {'LAG':>7}  CAUSE"
    lines.append(header)
    lines.append("-" * len(header))
    ordered = sorted(findings, key=lambda item: item["created_at"] or "", reverse=True)
    for item in ordered[: rows or len(ordered)]:
        ran = f"{item['ran_seconds'] / 60.0:.1f}m"
        lag = f"{item['successor_lag_seconds'] / 60.0:.1f}m" if item["successor_lag_seconds"] is not None else "-"
        lines.append(
            f"{str(item['run_id']):>12}  {item['event']:<12} {item['branch'][:34]:<34} "
            f"{item['head_sha'][:10]:<10} {ran:>7}  {lag:>7}  {item['cause']}"
        )
    if rows and len(ordered) > rows:
        lines.append(f"... {len(ordered) - rows} more cancelled runs")

    lines.append("")
    lines.append(f"window: {summary['concluded_runs']} concluded runs, {summary['cancelled_runs']} cancelled "
                 f"({summary['cancelled_share_of_runs']}%), {summary['failure_runs']} failed")
    lines.append(f"runner minutes: {summary['total_runner_minutes']} total, "
                 f"{summary['cancelled_runner_minutes']} cancelled "
                 f"({summary['cancelled_share_of_minutes']}%)")
    lines.append("")
    lines.append(f"{'CAUSE':<20} {'N':>4} {'%':>6} {'WASTED':>9} {'MED RUN':>8}  EVIDENCE")
    for cause in CAUSE_ORDER:
        row = summary["by_cause"][cause]
        if not row["count"]:
            continue
        evidence = "; ".join(row["evidence"])[:70]
        lines.append(
            f"{cause:<20} {row['count']:>4} {row['share_of_cancellations']:>5.1f}% "
            f"{row['wasted_minutes']:>8.1f}m {row['median_run_minutes']:>7.1f}m  {evidence}"
        )

    lines.append("")
    lines.append(f"median successful run: {summary['median_success_minutes']}m "
                 f"(p90 {summary['p90_success_minutes']}m); "
                 f"median cancelled run: {summary['median_cancelled_minutes']}m; "
                 f"median queue: {summary['median_queue_seconds']}s")
    lines.append(f"PR runs that reached a verdict: {summary['pr_decided_runs']}, "
                 f"{summary['pr_pass_rate']}% passed")
    if summary["cost_per_merge"]:
        cost = summary["cost_per_merge"]
        label = "merge" if summary["merges"] == 1 else "merges"
        lines.append("")
        lines.append(f"per useful merge ({summary['merges']} {label}):")
        lines.append(f"  current policy      {cost['runner_minutes_per_merge']}m runner, "
                     f"{cost['wasted_minutes_per_merge']}m of it cancelled, "
                     f"{cost['runs_per_merge']} runs")
        lines.append(f"  never cancel        {cost['no_cancel_minutes_per_merge']}m runner for the same merges: "
                     f"+{cost['no_cancel_extra_per_merge']}m if the cancelled runs would have passed, "
                     f"+{cost['no_cancel_extra_per_merge_if_failed']}m if they would have failed")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# live data collection
# --------------------------------------------------------------------------


def _gh(args: Sequence[str]) -> str:
    result = subprocess.run(list(args), capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"gh failed ({' '.join(args)}): {result.stderr.strip()[:400]}")
    return result.stdout


def fetch_runs(repo: str, workflow: str, limit: int) -> List[Dict[str, Any]]:
    payload = _gh(
        [
            "gh",
            "run",
            "list",
            "--repo",
            repo,
            "--workflow",
            workflow,
            "--limit",
            str(limit),
            "--json",
            "databaseId,event,status,conclusion,headSha,headBranch,createdAt,startedAt,"
            "updatedAt,displayTitle,url,attempt",
        ]
    )
    return [normalise_run(record) for record in json.loads(payload or "[]")]


def fetch_peer_failures(repo: str, limit: int, workflow: str) -> Dict[str, datetime]:
    """Earliest failure of a *different* workflow on each head SHA."""
    payload = _gh(
        [
            "gh",
            "run",
            "list",
            "--repo",
            repo,
            "--limit",
            str(limit),
            "--json",
            "headSha,conclusion,workflowName,updatedAt",
        ]
    )
    failures: Dict[str, datetime] = {}
    for record in json.loads(payload or "[]"):
        if record.get("conclusion") != "failure":
            continue
        if (record.get("workflowName") or "") == workflow:
            continue
        when = parse_ts(record.get("updatedAt"))
        sha = record.get("headSha") or ""
        if when and sha and (sha not in failures or when < failures[sha]):
            failures[sha] = when
    return failures


def fetch_merge_count(repo: str, base_branch: str, since: datetime, until: datetime) -> int:
    payload = _gh(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "merged",
            "--base",
            base_branch,
            "--limit",
            "400",
            "--json",
            "number,mergedAt",
        ]
    )
    count = 0
    for record in json.loads(payload or "[]"):
        merged = parse_ts(record.get("mergedAt"))
        if merged and since <= merged <= until:
            count += 1
    return count


def fetch_commit_facts(
    repo: str,
    shas: Iterable[str],
    cache_path: Optional[Path] = None,
    limit: int = 400,
) -> Dict[str, Dict[str, Any]]:
    """Parents and subject for each SHA, answered from a local cache when warm."""
    cache: Dict[str, Dict[str, Any]] = {}
    if cache_path and cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
    wanted = [sha for sha in dict.fromkeys(shas) if sha]
    facts: Dict[str, Dict[str, Any]] = {}
    fetched = 0
    for sha in wanted:
        if sha in cache:
            facts[sha] = cache[sha]
            continue
        if fetched >= limit:
            continue
        fetched += 1
        try:
            payload = _gh(
                ["gh", "api", f"repos/{repo}/commits/{sha}", "--jq",
                 '{parents: [.parents[].sha], message: (.commit.message | split("\\n")[0])}']
            )
            facts[sha] = json.loads(payload)
            cache[sha] = facts[sha]
        except (RuntimeError, ValueError):
            continue
    if cache_path:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(cache), encoding="utf-8")
        except OSError:
            pass
    return facts


def resolve_repo(explicit: Optional[str]) -> str:
    if explicit:
        return explicit
    try:
        return _gh(["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"]).strip()
    except RuntimeError:
        return DEFAULT_REPO


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def build_report(
    runs: Sequence[Dict[str, Any]],
    merges: Optional[int] = None,
    commit_facts: Optional[Dict[str, Dict[str, Any]]] = None,
    peer_failures: Optional[Dict[str, datetime]] = None,
    base_branch: str = DEFAULT_BASE_BRANCH,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Pure pipeline used by both the CLI and the tests."""
    normalised = [normalise_run(run) if "head_sha" not in run else run for run in runs]
    tips = {
        run["head_sha"]: run["created_at"]
        for run in normalised
        if run["event"] == "push" and run["head_sha"] and run["created_at"]
    }
    findings = classify_cancellations(
        normalised,
        commit_facts=commit_facts,
        tip_shas=tips,
        peer_failures=peer_failures,
        base_branch=base_branch,
    )
    summary = summarise(normalised, findings, merges=merges)
    return findings, summary


def load_fixture(path: Path) -> Dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return {"runs": payload}
    return payload


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--workflow", default=DEFAULT_WORKFLOW, help="workflow file name or id")
    parser.add_argument("--repo", default=None, help="owner/name (default: gh repo view)")
    parser.add_argument("--limit", type=int, default=500, help="runs to read (default 500)")
    parser.add_argument("--base-branch", default=DEFAULT_BASE_BRANCH, help="merge target branch")
    parser.add_argument("--merges", type=int, default=None, help="override the merged-PR count")
    parser.add_argument("--from-json", type=Path, default=None, help="read a captured fixture instead of gh")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--rows", type=int, default=40, help="table rows to print (0 = all)")
    parser.add_argument("--no-enrich", action="store_true", help="skip commit/peer/merge lookups")
    parser.add_argument("--cache", type=Path, default=None, help="commit-fact cache file")
    parser.add_argument("--self-test", action="store_true", help="run the embedded fixture tests")
    args = parser.parse_args(argv)

    if args.self_test:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(CiCancellationTests)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1

    commit_facts: Dict[str, Dict[str, Any]] = {}
    peer_failures: Dict[str, datetime] = {}
    merges = args.merges

    try:
        if args.from_json:
            fixture = load_fixture(args.from_json)
            runs = fixture.get("runs") or []
            commit_facts = fixture.get("commit_facts") or {}
            peer_failures = {
                sha: parse_ts(when) or datetime.min.replace(tzinfo=timezone.utc)
                for sha, when in (fixture.get("peer_failures") or {}).items()
            }
            if merges is None:
                merges = fixture.get("merges")
        else:
            repo = resolve_repo(args.repo)
            runs = fetch_runs(repo, args.workflow, args.limit)
            normalised = [normalise_run(run) for run in runs]
            window = [run for run in normalised if run["conclusion"] and run["created_at"]]
            if not args.no_enrich and window:
                index = build_successor_index(normalised)
                successors = [
                    successor["head_sha"]
                    for run in normalised
                    if run["conclusion"] == "cancelled"
                    for successor in [find_successor(run, index)]
                    if successor is not None
                ]
                cache_path = args.cache or Path(tempfile.gettempdir()) / "canopy-ci-cancellation-cache.json"
                commit_facts = fetch_commit_facts(repo, successors, cache_path=cache_path)
                peer_failures = fetch_peer_failures(repo, min(args.limit * 2, 1000), args.workflow)
                if merges is None:
                    merges = fetch_merge_count(
                        repo, args.base_branch, min(r["created_at"] for r in window), max(r["created_at"] for r in window)
                    )
            runs = normalised
    except (RuntimeError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    findings, summary = build_report(
        runs, merges=merges, commit_facts=commit_facts, peer_failures=peer_failures, base_branch=args.base_branch
    )
    summary["workflow"] = args.workflow
    summary["base_branch"] = args.base_branch

    if args.json:
        print(json.dumps({"summary": summary, "cancellations": findings}, indent=2, sort_keys=True))
    else:
        print(render_table(findings, summary, rows=args.rows or None))
    return 0


# --------------------------------------------------------------------------
# fixtures and tests
# --------------------------------------------------------------------------

def _run(
    run_id: int,
    event: str,
    branch: str,
    sha: str,
    created: str,
    started: Optional[str],
    updated: str,
    conclusion: Optional[str],
    status: str = "completed",
) -> Dict[str, Any]:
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


class CiCancellationTests(unittest.TestCase):
    """Fixture-driven checks for the classification and pricing rules."""

    def test_superseded_by_single_parent_commit_is_new_commit(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:08:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:08:01Z", "2026-12-04T10:08:01Z", "2026-12-04T10:16:00Z", "success"),
        ]
        findings, _ = build_report(runs, commit_facts={"bbb": {"parents": ["aaa"], "message": "fix: more"}})
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["cause"], CAUSE_NEW_COMMIT)
        self.assertEqual(findings[0]["successor_id"], 2)

    def test_wasted_minutes_use_started_at_not_created_at(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:02:00Z", "2026-12-04T10:12:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:12:30Z", "2026-12-04T10:12:30Z", "2026-12-04T10:20:00Z", "success"),
        ]
        _, summary = build_report(runs, commit_facts={"bbb": {"parents": ["aaa"], "message": "x"}})
        self.assertAlmostEqual(summary["cancelled_runner_minutes"], 10.0, places=2)

    def test_queued_run_that_never_started_costs_nothing(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", None, "2026-12-04T10:00:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:00:05Z", "2026-12-04T10:00:05Z", "2026-12-04T10:09:00Z", "success"),
        ]
        _, summary = build_report(runs, commit_facts={"bbb": {"parents": ["aaa"], "message": "x"}})
        self.assertEqual(summary["cancelled_runner_minutes"], 0.0)
        self.assertEqual(summary["cancelled_runs"], 1)

    def test_merge_of_base_landing_mid_run_is_base_merge(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:08:30Z", "cancelled"),
            _run(9, "push", "integration/x", "tip2", "2026-12-04T10:04:00Z", "2026-12-04T10:04:00Z", "2026-12-04T10:13:00Z", "success"),
            _run(2, "pull_request", "feat/a", "ccc", "2026-12-04T10:08:31Z", "2026-12-04T10:08:31Z", "2026-12-04T10:17:00Z", "success"),
        ]
        facts = {"ccc": {"parents": ["aaa", "tip2"], "message": "Merge integration/x into feat/a"}}
        findings, _ = build_report(runs, commit_facts=facts)
        self.assertEqual(findings[0]["cause"], CAUSE_BASE_MERGE)
        self.assertIn("landed after this run started", findings[0]["evidence"])

    def test_merge_commit_without_base_in_message_is_author_merge(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:05:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:05:01Z", "2026-12-04T10:05:01Z", "2026-12-04T10:14:00Z", "success"),
        ]
        facts = {"bbb": {"parents": ["aaa", "sibling"], "message": "Merge feat/other into feat/a"}}
        findings, _ = build_report(runs, commit_facts=facts)
        self.assertEqual(findings[0]["cause"], CAUSE_NEW_COMMIT)

    def test_push_run_superseded_on_base_branch_is_base_merge(self):
        runs = [
            _run(1, "push", DEFAULT_BASE_BRANCH, "tip1", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:06:00Z", "cancelled"),
            _run(2, "push", DEFAULT_BASE_BRANCH, "tip2", "2026-12-04T10:06:01Z", "2026-12-04T10:06:01Z", "2026-12-04T10:15:00Z", "success"),
        ]
        findings, _ = build_report(runs, commit_facts={})
        self.assertEqual(findings[0]["cause"], CAUSE_BASE_MERGE)
        self.assertIn("base-branch push", findings[0]["evidence"])

    def test_run_cancelled_by_merge_rather_than_push(self):
        """A PR run killed because another PR merged, not because of a new commit."""
        runs = [
            _run(1, "pull_request", "fix/b", "bbb", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:08:00Z", "cancelled"),
            _run(5, "push", DEFAULT_BASE_BRANCH, "tip7", "2026-12-04T10:03:00Z", "2026-12-04T10:03:00Z", "2026-12-04T10:11:00Z", "success"),
            _run(2, "pull_request", "fix/b", "ddd", "2026-12-04T10:08:05Z", "2026-12-04T10:08:05Z", "2026-12-04T10:16:00Z", "success"),
        ]
        facts = {"ddd": {"parents": ["bbb", "tip7"], "message": "Merge branch 'integration/x' into fix/b"}}
        findings, _ = build_report(runs, commit_facts=facts)
        self.assertEqual(findings[0]["cause"], CAUSE_BASE_MERGE)
        self.assertEqual(findings[0]["successor_head_sha"], "ddd")

    def test_same_head_rerun_is_its_own_cause(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:04:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "aaa", "2026-12-04T10:04:01Z", "2026-12-04T10:04:01Z", "2026-12-04T10:13:00Z", "success"),
        ]
        findings, _ = build_report(runs)
        self.assertEqual(findings[0]["cause"], CAUSE_SAME_HEAD_RERUN)

    def test_no_successor_is_manual_cancel(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:03:00Z", "cancelled"),
            _run(2, "pull_request", "feat/b", "bbb", "2026-12-04T10:01:00Z", "2026-12-04T10:01:00Z", "2026-12-04T10:10:00Z", "success"),
        ]
        findings, _ = build_report(runs)
        self.assertEqual(findings[0]["cause"], CAUSE_MANUAL)
        self.assertIsNone(findings[0]["successor_id"])

    def test_no_successor_with_peer_failure_is_failure_elsewhere(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:03:00Z", "cancelled"),
        ]
        peer = {"aaa": parse_ts("2026-12-04T10:02:00Z")}
        findings, _ = build_report(runs, peer_failures=peer)
        self.assertEqual(findings[0]["cause"], CAUSE_FAILURE_ELSEWHERE)

    def test_empty_history_is_a_zero_report(self):
        findings, summary = build_report([])
        self.assertEqual(findings, [])
        self.assertEqual(summary["concluded_runs"], 0)
        self.assertEqual(summary["cancelled_runs"], 0)
        self.assertEqual(summary["total_runner_minutes"], 0.0)
        self.assertIn("no concluded runs", render_table(findings, summary))

    def test_shares_sum_to_one_hundred(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:05:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:05:01Z", "2026-12-04T10:05:01Z", "2026-12-04T10:12:00Z", "cancelled"),
            _run(3, "pull_request", "feat/a", "ccc", "2026-12-04T10:12:01Z", "2026-12-04T10:12:01Z", "2026-12-04T10:20:00Z", "success"),
        ]
        findings, summary = build_report(runs, commit_facts={
            "bbb": {"parents": ["aaa"], "message": "fix: next"},
            "ccc": {"parents": ["bbb"], "message": "fix: last"},
        })
        self.assertEqual(len(findings), 2)
        total = sum(summary["by_cause"][cause]["share_of_cancellations"] for cause in CAUSE_ORDER)
        self.assertAlmostEqual(total, 100.0, places=1)

    def test_per_merge_cost_divides_by_merge_count(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:10:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:10:01Z", "2026-12-04T10:10:01Z", "2026-12-04T10:20:00Z", "success"),
        ]
        _, summary = build_report(runs, merges=2, commit_facts={"bbb": {"parents": ["aaa"], "message": "x"}})
        self.assertEqual(summary["merges"], 2)
        self.assertAlmostEqual(summary["cost_per_merge"]["wasted_minutes_per_merge"], 5.0, places=2)

    def test_no_cancel_estimate_tops_cancelled_runs_up_to_the_success_median(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:02:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:02:00Z", "2026-12-04T10:02:00Z", "2026-12-04T10:12:00Z", "success"),
            _run(3, "pull_request", "feat/b", "ccc", "2026-12-04T10:02:00Z", "2026-12-04T10:02:00Z", "2026-12-04T10:12:00Z", "success"),
        ]
        _, summary = build_report(runs, commit_facts={"bbb": {"parents": ["aaa"], "message": "x"}})
        # duration 2m cancelled; success median 10m -> 8m lost under "never cancel"
        self.assertAlmostEqual(summary["no_cancel_extra_minutes"], 8.0, places=1)
        self.assertAlmostEqual(summary["no_cancel_total_minutes"], 30.0, places=1)

    def test_in_progress_runs_are_ignored(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:01:00Z", None, status="in_progress"),
        ]
        findings, summary = build_report(runs)
        self.assertEqual(findings, [])
        self.assertEqual(summary["concluded_runs"], 0)

    def test_successor_must_be_later_with_unsorted_input(self):
        runs = [
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:08:01Z", "2026-12-04T10:08:01Z", "2026-12-04T10:16:00Z", "success"),
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:08:00Z", "cancelled"),
        ]
        findings, _ = build_report(runs, commit_facts={"bbb": {"parents": ["aaa"], "message": "x"}})
        self.assertEqual(findings[0]["successor_id"], 2)

    def test_queue_time_is_reported(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:09:00Z", "success"),
            _run(2, "pull_request", "feat/b", "bbb", "2026-12-04T10:00:00Z", "2026-12-04T10:00:30Z", "2026-12-04T10:09:00Z", "success"),
        ]
        _, summary = build_report(runs)
        self.assertEqual(summary["median_queue_seconds"], 15.0)

    def test_missing_commit_facts_are_unclassified_not_guessed(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:05:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:05:01Z", "2026-12-04T10:05:01Z", "2026-12-04T10:14:00Z", "success"),
        ]
        findings, summary = build_report(runs)
        self.assertEqual(findings[0]["cause"], CAUSE_UNCLASSIFIED)
        self.assertEqual(summary["by_cause"][CAUSE_UNCLASSIFIED]["count"], 1)

    def test_failed_baseline_prices_the_worst_case(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:02:00Z", "cancelled"),
            _run(2, "pull_request", "feat/a", "bbb", "2026-12-04T10:02:00Z", "2026-12-04T10:02:00Z", "2026-12-04T10:12:00Z", "success"),
            _run(3, "pull_request", "feat/c", "ccc", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:30:00Z", "failure"),
        ]
        _, summary = build_report(runs, commit_facts={"bbb": {"parents": ["aaa"], "message": "x"}})
        self.assertEqual(summary["median_failure_minutes"], 30.0)
        # cancelled run lasted 2m: 28m short of a failure-length run
        self.assertAlmostEqual(summary["no_cancel_extra_minutes_if_failed"], 28.0, places=1)

    def test_pass_rate_excludes_cancelled_runs(self):
        runs = [
            _run(1, "pull_request", "feat/a", "aaa", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:09:00Z", "success"),
            _run(2, "pull_request", "feat/b", "bbb", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:09:00Z", "failure"),
            _run(3, "pull_request", "feat/c", "ccc", "2026-12-04T10:00:00Z", "2026-12-04T10:00:00Z", "2026-12-04T10:09:00Z", "cancelled"),
        ]
        _, summary = build_report(runs)
        self.assertEqual(summary["pr_decided_runs"], 2)
        self.assertEqual(summary["pr_pass_rate"], 50.0)


if __name__ == "__main__":
    sys.exit(main())
