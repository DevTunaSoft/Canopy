#!/usr/bin/env python3
"""Measure what the required-check lanes can absorb, from real run history.

The integration branch requires three contexts and a strict up-to-date head
(``required_status_checks.strict``).  Every merge therefore moves the trunk and
makes every other open pull request stale: its previously green runs no longer
count, and it must be re-synced and re-evaluated.  This tool reads the run
history of those contexts with ``gh run list --json`` and reports, per context:

* median and p90 run duration (``updatedAt - startedAt``);
* median and p90 queue-to-start wait (``startedAt - createdAt``);
* completed runs per hour over the measured window;
* the fraction of terminal runs that GitHub cancelled, and of those, the
  fraction superseded by a newer run of the same workflow on the same branch.

It then computes the merge rate the lanes can sustain when every merge
re-runs the other open pull requests.  The assumption is stated in the output
and in the document it backs: a merge consumes one evaluation of *every* open
pull request (its own plus ``N - 1`` invalidated peers), so the sustainable
rate is ``bottleneck_runs_per_hour / open_pull_requests``.  This is the literal
reading of the strict rule and a lower bound on cost; it is not a prediction of
what a train that lets peers starve will do.

No credentials and no network access beyond an authenticated ``gh``.  Tests
inject fixture run lists through ``--fixtures`` and never touch the network.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

SCHEMA = 1

# Contexts protected on integration/canopy-plasma6-20261127, in the order the
# branch protection API reports them.  Kept here rather than discovered from the
# network so a run is reproducible offline; ``discover_workflows`` still checks
# that each context is a job in a real workflow file and fails closed if not.
DEFAULT_CONTEXTS = ("foundation", "qt-evidence", "fake-gio-launch-fixture")

RUN_FIELDS = (
    "databaseId",
    "status",
    "conclusion",
    "createdAt",
    "startedAt",
    "updatedAt",
    "headSha",
    "headBranch",
    "event",
    "attempt",
)

JOB_KEY = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")


class CapacityError(RuntimeError):
    """A measurement could not be taken; the tool refuses to guess."""


# ---------------------------------------------------------------------------
# Time and statistics
# ---------------------------------------------------------------------------


def parse_time(value: str) -> datetime:
    """Parse a GitHub ISO-8601 UTC timestamp (``...Z`` or offset)."""
    if not isinstance(value, str) or not value:
        raise ValueError("empty timestamp")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest-rank percentile: rank ``ceil(fraction * n)``, no interpolation.

    Nearest rank is used so a p90 of an integer-second sample is itself an
    observed run time, not a synthetic midpoint.  An empty sample has no
    percentile; callers must handle that explicitly.
    """
    if not values:
        raise ValueError("percentile of empty sample")
    if not 0.0 < fraction <= 1.0:
        raise ValueError("fraction must be in (0, 1]")
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return float(ordered[rank - 1])


def sample_median(values: Sequence[float]) -> float | None:
    return float(statistics.median(values)) if values else None


def sample_p90(values: Sequence[float]) -> float | None:
    return percentile(values, 0.90) if values else None


# ---------------------------------------------------------------------------
# Run-list aggregation
# ---------------------------------------------------------------------------


@dataclass
class ContextStats:
    context: str
    workflow: str
    runs: int = 0
    completed: int = 0
    cancelled: int = 0
    superseded: int = 0
    skipped: int = 0
    window_hours: float = 0.0
    runs_per_hour: float = 0.0
    median_duration_s: float | None = None
    p90_duration_s: float | None = None
    median_wait_s: float | None = None
    p90_wait_s: float | None = None

    @property
    def cancelled_fraction(self) -> float:
        terminal = self.completed
        return self.cancelled / terminal if terminal else 0.0

    @property
    def superseded_fraction(self) -> float:
        terminal = self.completed
        return self.superseded / terminal if terminal else 0.0


def _terminal(run: dict) -> bool:
    return run.get("status") == "completed" and bool(run.get("conclusion"))


def _timestamps(run: dict) -> tuple[datetime, datetime | None, datetime | None]:
    created = parse_time(run.get("createdAt", ""))
    started = parse_time(run["startedAt"]) if run.get("startedAt") else None
    updated = parse_time(run["updatedAt"]) if run.get("updatedAt") else None
    return created, started, updated


def summarise(context: str, workflow: str, runs: Iterable[dict]) -> ContextStats:
    """Aggregate one context's run list.

    Only terminal runs with a non-negative duration and wait enter the
    duration/wait samples.  A run with ``updatedAt < startedAt`` is malformed
    (clock skew or a cancelled placeholder); it is counted in ``skipped``
    instead of silently contributing a negative duration.
    """
    rows = list(runs)
    durations: list[float] = []
    waits: list[float] = []
    starts: list[datetime] = []
    ends: list[datetime] = []
    completed = cancelled = superseded = skipped = 0

    by_branch: dict[str, list[datetime]] = {}
    for run in rows:
        if run.get("createdAt"):
            try:
                by_branch.setdefault(str(run.get("headBranch") or run.get("headSha")), []).append(
                    parse_time(run["createdAt"])
                )
            except ValueError:
                pass

    for run in rows:
        try:
            created, started, updated = _timestamps(run)
        except ValueError:
            skipped += 1
            continue
        starts.append(created)
        ends.append(updated or created)
        if not _terminal(run):
            continue
        if started is None or updated is None:
            skipped += 1
            continue
        duration = (updated - started).total_seconds()
        wait = (started - created).total_seconds()
        if duration < 0 or wait < 0:
            skipped += 1
            continue
        completed += 1
        durations.append(duration)
        waits.append(wait)
        if run.get("conclusion") == "cancelled":
            cancelled += 1
            branch = str(run.get("headBranch") or run.get("headSha"))
            later = [t for t in by_branch.get(branch, []) if t > created]
            if later:
                superseded += 1

    window = 0.0
    if starts and ends:
        window = max(0.0, (max(ends) - min(starts)).total_seconds() / 3600.0)
    rate = completed / window if window > 0 else 0.0

    return ContextStats(
        context=context,
        workflow=workflow,
        runs=len(rows),
        completed=completed,
        cancelled=cancelled,
        superseded=superseded,
        skipped=skipped,
        window_hours=round(window, 4),
        runs_per_hour=round(rate, 3),
        median_duration_s=sample_median(durations),
        p90_duration_s=sample_p90(durations),
        median_wait_s=sample_median(waits),
        p90_wait_s=sample_p90(waits),
    )


# ---------------------------------------------------------------------------
# Sustainable merge rate
# ---------------------------------------------------------------------------

INVALIDATION_ASSUMPTION = (
    "every merge advances the trunk and re-syncs/re-runs every other open pull "
    "request exactly once; one merge therefore consumes one evaluation of each "
    "context for all N open pull requests"
)


def bottleneck_capacity(stats: Iterable[ContextStats]) -> float:
    """Slowest lane in completed runs/hour; 0.0 when nothing was measured."""
    rates = [s.runs_per_hour for s in stats if s.completed > 0]
    return min(rates) if rates else 0.0


def sustainable_merges_per_hour(capacity_runs_per_hour: float, open_pulls: int) -> float:
    """Merges/hour under full per-merge invalidation of the queue.

    Each merge costs ``open_pulls`` evaluations of the bottleneck context
    (the merged PR's own plus every peer that the trunk move invalidates).
    """
    if open_pulls < 1:
        raise ValueError("open_pulls must be >= 1")
    if capacity_runs_per_hour <= 0:
        return 0.0
    return capacity_runs_per_hour / open_pulls


def burst_schedule(initial_open: int, merges: int) -> list[int]:
    """Queue depth before each merge when every merge doubles the queue.

    Models the pathological fan-out: merge ``i`` runs against ``initial * 2**i``
    open pull requests, so the cost of the next merge grows geometrically.
    """
    if initial_open < 1 or merges < 0:
        raise ValueError("initial_open must be >= 1 and merges >= 0")
    return [initial_open * (2 ** i) for i in range(merges)]


def burst_hours(schedule: Sequence[int], capacity_runs_per_hour: float) -> list[float]:
    """Hours each merge costs at the given bottleneck capacity."""
    if capacity_runs_per_hour <= 0:
        return [math.inf for _ in schedule]
    return [depth / capacity_runs_per_hour for depth in schedule]


# ---------------------------------------------------------------------------
# Data acquisition
# ---------------------------------------------------------------------------


def discover_workflows(contexts: Sequence[str], workflows_dir: Path) -> dict[str, str]:
    """Map each required context to the workflow file that defines it as a job.

    Dependency-free parse: a job key is a two-space-indented key directly under
    a top-level ``jobs:`` block.  Every required context must resolve to exactly
    one workflow; anything else is a configuration error, not a default.
    """
    found: dict[str, str] = {}
    if not workflows_dir.is_dir():
        raise CapacityError(f"workflow directory not found: {workflows_dir}")
    for path in sorted(workflows_dir.glob("*.yml")) + sorted(workflows_dir.glob("*.yaml")):
        in_jobs = False
        jobs: set[str] = set()
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^jobs:\s*$", line):
                in_jobs = True
                continue
            if in_jobs and re.match(r"^[A-Za-z0-9_-]+:", line):
                in_jobs = False
            if in_jobs:
                match = JOB_KEY.match(line)
                if match:
                    jobs.add(match.group(1))
        for context in contexts:
            if context in jobs:
                found.setdefault(context, path.name)
    missing = [c for c in contexts if c not in found]
    if missing:
        raise CapacityError(
            "required context(s) not found as workflow jobs: " + ", ".join(missing)
        )
    return found


def gh_run_list(workflow: str, limit: int, repo: str | None) -> list[dict]:
    command = ["gh", "run", "list", "--workflow", workflow, "--limit", str(limit), "--json", ",".join(RUN_FIELDS)]
    if repo:
        command.extend(["--repo", repo])
    try:
        completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)
    except OSError as exc:  # gh not installed
        raise CapacityError(f"cannot execute gh: {exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise CapacityError(f"gh run list failed for {workflow}: {detail}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise CapacityError(f"gh run list returned non-JSON for {workflow}: {exc}") from exc


def load_fixtures(path: Path, contexts: Sequence[str]) -> dict[str, list[dict]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CapacityError(f"cannot read fixture file {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise CapacityError("fixture file must be a JSON object keyed by context")
    unknown = [key for key in payload if key not in contexts]
    if unknown:
        raise CapacityError("fixture has unknown context(s): " + ", ".join(unknown))
    missing = [c for c in contexts if c not in payload]
    if missing:
        raise CapacityError("fixture is missing context(s): " + ", ".join(missing))
    for context, rows in payload.items():
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise CapacityError(f"fixture context {context} must be a list of run objects")
    return payload


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _row(stats: ContextStats) -> dict:
    row = asdict(stats)
    row["cancelled_fraction"] = stats.cancelled_fraction
    row["superseded_fraction"] = stats.superseded_fraction
    return row


def build_report(
    stats: Sequence[ContextStats],
    open_pulls: int,
    limit: int,
    source: str,
) -> dict:
    capacity = bottleneck_capacity(stats)
    rate = sustainable_merges_per_hour(capacity, open_pulls) if open_pulls >= 1 else None
    sensitivity = []
    width = open_pulls
    while width >= 1:
        sensitivity.append(
            {"open_pulls": width, "merges_per_hour": round(sustainable_merges_per_hour(capacity, width), 3)}
        )
        if width == 1:
            break
        width = max(1, width // 2)
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": source,
        "sample_limit": limit,
        "contexts": [_row(s) for s in stats],
        "capacity_runs_per_hour": round(capacity, 3),
        "open_pulls": open_pulls,
        "invalidation": {
            "assumption": INVALIDATION_ASSUMPTION,
            "sustainable_merges_per_hour": round(rate, 3) if rate is not None else None,
            "sensitivity": sensitivity,
        },
    }


def _fmt(value: float | None, digits: int = 1) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def format_table(report: dict) -> str:
    header = (
        f"{'CONTEXT':<26} {'RUNS':>5} {'DONE':>5} {'MED s':>7} {'P90 s':>7} "
        f"{'WAIT':>6} {'WAIT90':>7} {'RUNS/H':>7} {'CANC':>6} {'SUP':>6}"
    )
    lines = [header, "-" * len(header)]
    for row in report["contexts"]:
        lines.append(
            f"{row['context']:<26} {row['runs']:>5} {row['completed']:>5} "
            f"{_fmt(row['median_duration_s']):>7} {_fmt(row['p90_duration_s']):>7} "
            f"{_fmt(row['median_wait_s']):>6} {_fmt(row['p90_wait_s']):>7} "
            f"{row['runs_per_hour']:>7.1f} {row['cancelled_fraction']:>6.1%} "
            f"{row['superseded_fraction']:>6.1%}"
        )
    capacity = report["capacity_runs_per_hour"]
    rate = report["invalidation"]["sustainable_merges_per_hour"]
    lines.append("")
    lines.append(f"bottleneck capacity: {capacity:.1f} completed runs/hour")
    lines.append(f"invalidation assumption: {INVALIDATION_ASSUMPTION}")
    if rate is None:
        lines.append("sustainable merge rate: not computed (no open pull request count)")
    else:
        lines.append(
            f"sustainable merge rate at {report['open_pulls']} open pull requests: "
            f"{rate:.2f} merges/hour ({rate * 24:.1f}/day)"
        )
        for point in report["invalidation"]["sensitivity"]:
            lines.append(f"  at {point['open_pulls']:>3} open: {point['merges_per_hour']:.2f} merges/hour")
    lines.append(f"window is the span of the {report['sample_limit']}-run sample per context.")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=500, help="runs per context to sample (default 500)")
    parser.add_argument("--repo", default=None, metavar="OWNER/NAME", help="pass through to gh")
    parser.add_argument("--open-prs", type=int, default=None, metavar="N", help="open pull requests to model")
    parser.add_argument("--context", action="append", dest="contexts", metavar="NAME", help="required context (repeatable)")
    parser.add_argument("--workflow-dir", default=None, metavar="PATH", help="default: <repo>/.github/workflows")
    parser.add_argument("--fixtures", default=None, metavar="PATH", help="offline run lists, JSON keyed by context")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    if args.limit < 1:
        print("error: --limit must be >= 1", file=sys.stderr)
        return 2
    if args.open_prs is not None and args.open_prs < 1:
        print("error: --open-prs must be >= 1", file=sys.stderr)
        return 2

    contexts = tuple(args.contexts) if args.contexts else DEFAULT_CONTEXTS
    repo_root = Path(__file__).resolve().parents[2]
    workflow_dir = Path(args.workflow_dir) if args.workflow_dir else repo_root / ".github" / "workflows"

    try:
        if args.fixtures:
            workflows = {context: "fixture" for context in contexts}
            runs = load_fixtures(Path(args.fixtures), contexts)
            source = f"fixtures:{args.fixtures}"
        else:
            workflows = discover_workflows(contexts, workflow_dir)
            runs = {
                context: gh_run_list(workflows[context], args.limit, args.repo)
                for context in contexts
            }
            source = "gh run list"
    except CapacityError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    stats = [summarise(context, workflows[context], runs[context]) for context in contexts]
    report = build_report(stats, args.open_prs or 0, args.limit, source)

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"source: {source}   contexts: {', '.join(contexts)}")
        print(format_table(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
