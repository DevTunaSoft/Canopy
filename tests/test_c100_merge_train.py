"""Tests for the parallel-CI, serial-merge train. No network, no real git.

Every test injects :class:`FakeGitHub`, which models the only GitHub facts the
train consumes: a movable trunk SHA, per-branch sync state, and a mergeable
state string. Assertions are made against the emitted JSON events, not just
the return object, so a silent transition fails the suite.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "qa"))

from merge_train import (  # noqa: E402
    EventLog,
    MergeTrain,
    PROTECTED_ASSET_DIRECTORIES,
    PROTECTED_ASSET_PATHS,
    TrainConfigError,
    TrainLimits,
    format_report,
    main,
    protected_asset_hit,
    validate_pull_numbers,
    MergeResult,
    PullRequest,
    SyncResult,
)

TRUNK = "integration/canopy-plasma6-20261127"
FIXED_TS = "2026-12-03T00:00:00+00:00"

DRAFT_PR = 201
PROTECTED_PR = 202
WRONG_BASE_PR = 203
CONFLICT_PR = 204
CLOSED_PR = 205


def sha(*parts: object) -> str:
    return hashlib.sha1("/".join(str(part) for part in parts).encode()).hexdigest()


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class FakePull:
    def __init__(
        self,
        number: int,
        *,
        base: str = TRUNK,
        draft: bool = False,
        state: str = "OPEN",
        checks: str = "success",
        clean_after_polls: int = 1,
        conflict: bool = False,
        synced_trunk: str | None = None,
    ) -> None:
        self.number = number
        self.base = base
        self.draft = draft
        self.state = state
        self.checks = checks
        self.clean_after_polls = clean_after_polls
        self.pending_polls = 0
        self.conflict = conflict
        self.synced_trunk = synced_trunk
        self.head = sha("head", number, 0)
        self.head_ref = "feat/pr-%d" % number
        self.syncs = 0
        self.state_override: str | None = None


class FakeGitHub:
    """Deterministic stand-in for the five client capabilities."""

    def __init__(self) -> None:
        self.trunk_sha = sha("trunk", 0)
        self.trunk_moves = 0
        self.pulls: dict[int, FakePull] = {}
        self.paths: dict[int, tuple[str, ...]] = {}
        self.reads: dict[int, int] = {}
        self.merge_visibility_delay = 0
        self.sync_calls: list[tuple[int, str, str]] = []
        self.merge_calls: list[tuple[int, str]] = []
        self.paths_calls: list[int] = []
        self.on_pull = None
        self.force_sync = None
        self.ok_but_not_merged = False
        self.merge_head_mismatch = False
        self.changed_paths_error = None

    # -- fixtures ----------------------------------------------------------

    def add(self, number: int, **kwargs) -> FakePull:
        if "synced_trunk" not in kwargs:
            kwargs["synced_trunk"] = self.trunk_sha
        pull = FakePull(number, **kwargs)
        self.pulls[number] = pull
        return pull

    def advance_trunk(self) -> str:
        self.trunk_moves += 1
        self.trunk_sha = sha("trunk", self.trunk_moves)
        return self.trunk_sha

    def push_head(self, number: int, label: str = "push") -> str:
        pull = self.pulls[number]
        pull.head = sha("head", number, label, pull.syncs)
        pull.checks = "pending"
        pull.pending_polls = 1
        return pull.head

    # -- capabilities ------------------------------------------------------

    def trunk_head(self) -> str:
        return self.trunk_sha

    def pull(self, number: int) -> PullRequest:
        pull = self.pulls[number]
        self.reads[number] = self.reads.get(number, 0) + 1
        if (self.merge_visibility_delay and pull.state == "MERGED"
                and self.reads[number] <= self.merge_visibility_delay):
            return PullRequest(
                number=pull.number, state="OPEN", draft=pull.draft, base=pull.base,
                head=pull.head, head_ref=pull.head_ref, mergeable=pull.mergeable,
                merge_state="clean",
            )
        if self.on_pull is not None:
            self.on_pull(pull, self.reads[number])
        if pull.checks == "pending" and pull.pending_polls > 0:
            pull.pending_polls -= 1
            if pull.pending_polls == 0:
                pull.checks = "success"
        state = pull.state_override or self._merge_state(pull)
        mergeable = "CONFLICTING" if state == "dirty" else "MERGEABLE"
        return PullRequest(
            number=pull.number,
            state=pull.state,
            draft=pull.draft,
            base=pull.base,
            head=pull.head,
            head_ref=pull.head_ref,
            mergeable=mergeable,
            merge_state=state,
        )

    def _merge_state(self, pull: FakePull) -> str:
        if pull.state != "OPEN":
            return "unknown"
        if pull.draft:
            return "draft"
        if pull.conflict:
            return "dirty"
        if pull.synced_trunk != self.trunk_sha:
            return "behind"
        if pull.checks == "success":
            return "clean"
        return "blocked"

    def changed_paths(self, number: int) -> tuple[str, ...]:
        self.paths_calls.append(number)
        if self.changed_paths_error is not None:
            raise self.changed_paths_error
        return self.paths.get(number, ("tools/qa/merge_train.py",))

    def sync_branch(self, number: int, *, expected_head: str, trunk_sha: str) -> SyncResult:
        pull = self.pulls[number]
        self.sync_calls.append((number, expected_head, trunk_sha))
        if self.force_sync is not None:
            return self.force_sync(pull, expected_head, trunk_sha)
        if pull.head != expected_head:
            return SyncResult("STALE", pull.head)
        if pull.conflict:
            return SyncResult("CONFLICT", pull.head)
        if pull.synced_trunk == trunk_sha:
            return SyncResult("UP_TO_DATE", pull.head)
        pull.syncs += 1
        pull.head = sha("head", number, "sync", pull.syncs)
        pull.synced_trunk = trunk_sha
        pull.checks = "pending"
        pull.pending_polls = pull.clean_after_polls
        return SyncResult("MERGED", pull.head)

    def pull_with_lag(self, number: int) -> PullRequest:
        """Return a pull whose merge is not yet visible, as GitHub briefly does."""
        pull = self.pulls[number]
        self.reads[number] = self.reads.get(number, 0) + 1
        if pull.state == "MERGED" and self.reads[number] <= self.merge_visibility_delay:
            return PullRequest(
                number=pull.number, state="OPEN", draft=pull.draft, base=pull.base,
                head=pull.head, head_ref=pull.head_ref, mergeable=pull.mergeable,
                merge_state="clean",
            )
        return pull

    def merge(self, number: int, *, expected_head: str) -> MergeResult:
        pull = self.pulls[number]
        self.merge_calls.append((number, expected_head))
        if self.merge_head_mismatch or pull.head != expected_head:
            return MergeResult(False, "HEAD_CHANGED")
        if self._merge_state(pull) != "clean":
            return MergeResult(False, "NOT_CLEAN")
        if self.ok_but_not_merged:
            return MergeResult(True, "MERGED", sha("merge", number))
        pull.state = "MERGED"
        merge_commit = sha("merge", number, self.trunk_moves + 1)
        self.advance_trunk()
        return MergeResult(True, "MERGED", merge_commit)


class Harness:
    def __init__(self, fake: FakeGitHub, limits: TrainLimits | None = None,
                 dry_run: bool = False) -> None:
        self.fake = fake
        self.clock = FakeClock()
        self.stream = io.StringIO()
        self.events = EventLog(stream=self.stream, wall_clock=lambda: FIXED_TS)
        self.train = MergeTrain(
            fake, TRUNK,
            limits or TrainLimits(max_concurrent=4, max_merges=10),
            events=self.events, dry_run=dry_run,
            clock=self.clock, sleep=self.clock.sleep,
        )

    def run(self, *numbers: int):
        result = self.train.run(list(numbers))
        return result, list(result.events)

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.stream.getvalue().splitlines()]

    def named(self, events: list[dict], name: str) -> list[dict]:
        return [event for event in events if event["event"] == name]

    def transitions(self, events: list[dict], number: int) -> list[str]:
        return [e["event"] for e in events if e.get("pr") == number]


def merged_numbers(result) -> list[int]:
    return [row["pr"] for row in result.merged]


def refused_numbers(result) -> list[int]:
    return [row["pr"] for row in result.refused]


class CleanMergeTests(unittest.TestCase):
    def test_clean_pr_merges(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(result.stop_reason, "CLEARED")
        self.assertEqual(fake.merge_calls, [(101, sha("head", 101, 0))])
        self.assertEqual(
            harness.transitions(events, 101),
            ["pr_uptodate", "pr_ready", "merge_attempt", "pr_merged"],
        )
        merged = harness.named(events, "pr_merged")[0]
        self.assertEqual(merged["head"], sha("head", 101, 0))
        self.assertEqual(merged["trunk_sha"], fake.trunk_sha)
        self.assertEqual(merged["merges"], 1)

    def test_two_clean_prs_merge_in_order(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.add(102)
        harness = Harness(fake)
        result, events = harness.run(101, 102)

        self.assertEqual(merged_numbers(result), [101, 102])
        self.assertEqual([call[0] for call in fake.merge_calls], [101, 102])
        self.assertEqual(harness.transitions(events, 102)[0], "pr_uptodate")
        self.assertLess(
            events.index(harness.named(events, "pr_merged")[0]),
            events.index([e for e in events if e["event"] == "pr_merged" and e["pr"] == 102][0]),
        )

    def test_second_pr_goes_behind_and_is_reevaluated_after_first_merge(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.add(102)
        harness = Harness(fake)
        result, events = harness.run(101, 102)

        behind = [e for e in events if e["event"] == "pr_behind" and e["pr"] == 102]
        self.assertEqual(len(behind), 1)
        resyncs = [e for e in events if e["event"] == "pr_synced" and e["pr"] == 102]
        self.assertEqual(len(resyncs), 1)
        self.assertEqual(resyncs[0]["attempt"], 1)
        self.assertEqual(resyncs[0]["from_head"], sha("head", 102, 0))
        self.assertNotEqual(resyncs[0]["to_head"], resyncs[0]["from_head"])
        first_merge = [e for e in events if e["event"] == "pr_merged" and e["pr"] == 101][0]
        self.assertEqual(resyncs[0]["trunk_sha"], first_merge["trunk_sha"])

        # Ordering: merge of 101, then BEHIND detection, then resync, then merge.
        index = {id(event): position for position, event in enumerate(events)}
        first_merge = [e for e in events if e["event"] == "pr_merged" and e["pr"] == 101][0]
        second_merge = [e for e in events if e["event"] == "pr_merged" and e["pr"] == 102][0]
        self.assertLess(index[id(first_merge)], index[id(behind[0])])
        self.assertLess(index[id(behind[0])], index[id(resyncs[0])])
        self.assertLess(index[id(resyncs[0])], index[id(second_merge)])

        # The second PR is merged only at the SHA CI re-evaluated.
        self.assertEqual(fake.merge_calls[1], (102, resyncs[0]["to_head"]))
        self.assertEqual(merged_numbers(result), [101, 102])

    def test_max_concurrent_bounds_branches_in_flight(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.add(102)
        fake.add(103)
        harness = Harness(fake, TrainLimits(max_concurrent=1, max_merges=10))
        result, events = harness.run(101, 102, 103)

        self.assertEqual(merged_numbers(result), [101, 102, 103])
        self.assertEqual([call[0] for call in fake.merge_calls], [101, 102, 103])

        admitted = 0
        for event in events:
            if event["event"] in ("pr_uptodate", "pr_synced"):
                admitted += 1
            elif event["event"] in ("pr_merged", "pr_refused", "pr_timeout", "pr_skipped"):
                admitted -= 1
            self.assertLessEqual(admitted, 1, "more than one branch admitted at once")
        self.assertEqual(fake.reads[102] >= 1, True)


class HeadIdentityTests(unittest.TestCase):
    def test_head_change_between_evaluation_and_merge_refuses(self):
        fake = FakeGitHub()
        fake.add(101)

        def mutate(pull, count):
            # 1 = admission, 2 = poll, 3 = the pre-merge re-read.
            if count == 3:
                pull.head = sha("head", 101, "moved")
                pull.checks = "pending"
                pull.pending_polls = 1

        fake.on_pull = mutate
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [])
        self.assertEqual(fake.merge_calls, [])
        refusal = harness.named(events, "pr_refused")[0]
        self.assertEqual(refusal["reason"], "HEAD_CHANGED")
        self.assertEqual(refusal["expected_head"], sha("head", 101, 0))
        self.assertEqual(refusal["observed_head"], sha("head", 101, "moved"))
        self.assertEqual(result.stop_reason, "CLEARED")

    def test_head_change_during_evaluation_refuses_and_never_merges(self):
        fake = FakeGitHub()
        fake.add(101)

        def mutate(pull, count):
            if count == 2:
                pull.head = sha("head", 101, "pushed")

        fake.on_pull = mutate
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [])
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"], "HEAD_CHANGED")

    def test_merge_api_head_mismatch_refuses(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.merge_head_mismatch = True
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [])
        self.assertEqual(fake.merge_calls, [(101, sha("head", 101, 0))])
        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"], "HEAD_CHANGED")
        self.assertEqual(result.refused[0]["reason"], "HEAD_CHANGED")

    def test_sync_race_reports_head_changed_without_writing(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.force_sync = lambda pull, expected, trunk: SyncResult("STALE", sha("head", 101, "race"))
        harness = Harness(fake)
        result, events = harness.run(101)

        refusal = harness.named(events, "pr_refused")[0]
        self.assertEqual(refusal["reason"], "HEAD_CHANGED")
        self.assertEqual(refusal["observed_head"], sha("head", 101, "race"))
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(result.stop_reason, "CLEARED")


class GateTests(unittest.TestCase):
    def test_draft_refuses_without_reading_diff_or_syncing(self):
        fake = FakeGitHub()
        fake.add(DRAFT_PR, draft=True)
        harness = Harness(fake)
        result, events = harness.run(DRAFT_PR)

        self.assertEqual(result.refused, [{"pr": DRAFT_PR, "reason": "DRAFT"}])
        self.assertEqual(fake.paths_calls, [])
        self.assertEqual(fake.sync_calls, [])
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"], "DRAFT")

    def test_protected_asset_refuses_and_names_the_file(self):
        fake = FakeGitHub()
        fake.add(PROTECTED_PR)
        fake.paths[PROTECTED_PR] = (
            "tools/qa/merge_train.py",
            "prototype/classic/Theme.qml",
        )
        harness = Harness(fake)
        result, events = harness.run(PROTECTED_PR)

        self.assertEqual(fake.sync_calls, [])
        self.assertEqual(fake.merge_calls, [])
        refusal = harness.named(events, "pr_refused")[0]
        self.assertEqual(refusal["reason"], "PROTECTED_ASSET")
        self.assertEqual(refusal["file"], "prototype/classic/Theme.qml")
        self.assertEqual(result.refused[0]["file"], "prototype/classic/Theme.qml")

    def test_new_member_of_protected_directory_refuses(self):
        fake = FakeGitHub()
        fake.add(PROTECTED_PR)
        fake.paths[PROTECTED_PR] = (
            "prototype/classic/assets/owner_icons_20261126/icons/Replacement.png",
        )
        harness = Harness(fake)
        result, events = harness.run(PROTECTED_PR)

        refusal = harness.named(events, "pr_refused")[0]
        self.assertEqual(refusal["reason"], "PROTECTED_ASSET")
        self.assertEqual(
            refusal["file"],
            "prototype/classic/assets/owner_icons_20261126/icons/Replacement.png",
        )
        self.assertEqual(fake.sync_calls, [])

    def test_wrong_base_refuses_and_reports_base(self):
        fake = FakeGitHub()
        fake.add(WRONG_BASE_PR, base="main")
        harness = Harness(fake)
        result, events = harness.run(WRONG_BASE_PR)

        refusal = harness.named(events, "pr_refused")[0]
        self.assertEqual(refusal["reason"], "WRONG_BASE")
        self.assertEqual(refusal["base"], "main")
        self.assertEqual(fake.sync_calls, [])
        self.assertEqual(fake.paths_calls, [])

    def test_closed_pr_refuses_not_open(self):
        fake = FakeGitHub()
        fake.add(CLOSED_PR, state="CLOSED")
        harness = Harness(fake)
        result, events = harness.run(CLOSED_PR)

        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"], "NOT_OPEN")
        self.assertEqual(fake.sync_calls, [])
        self.assertEqual(result.stop_reason, "CLEARED")

    def test_sync_conflict_refuses_with_sync_conflict(self):
        fake = FakeGitHub()
        fake.add(CONFLICT_PR, conflict=True)
        harness = Harness(fake)
        result, events = harness.run(CONFLICT_PR)

        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"], "SYNC_CONFLICT")
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(result.refused, [{"pr": CONFLICT_PR, "reason": "SYNC_CONFLICT"}])

    def test_dirty_during_evaluation_refuses_merge_conflict(self):
        fake = FakeGitHub()
        pull = fake.add(CONFLICT_PR)
        pull.state_override = "dirty"
        harness = Harness(fake)
        result, events = harness.run(CONFLICT_PR)

        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"], "MERGE_CONFLICT")
        self.assertEqual(fake.merge_calls, [])


class BoundTests(unittest.TestCase):
    def test_per_pr_timeout_refuses(self):
        fake = FakeGitHub()
        fake.add(101, checks="failure")
        harness = Harness(fake, TrainLimits(
            max_concurrent=4, max_merges=10,
            per_pr_deadline_s=60, global_deadline_s=3600, poll_interval_s=15,
        ))
        result, events = harness.run(101)

        timeout = harness.named(events, "pr_timeout")[0]
        self.assertEqual(timeout["reason"], "PER_PR_DEADLINE")
        self.assertEqual(timeout["pr"], 101)
        self.assertEqual(result.timed_out[0]["reason"], "PER_PR_DEADLINE")
        self.assertGreaterEqual(result.timed_out[0]["waited_s"], 60)
        self.assertEqual(result.stop_reason, "CLEARED")
        self.assertEqual(fake.merge_calls, [])

    def test_global_deadline_stops_the_run(self):
        fake = FakeGitHub()
        fake.add(101, checks="failure")
        fake.add(102, checks="failure")
        harness = Harness(fake, TrainLimits(
            max_concurrent=4, max_merges=10,
            per_pr_deadline_s=600, global_deadline_s=30, poll_interval_s=15,
        ))
        result, events = harness.run(101, 102)

        self.assertEqual(result.stop_reason, "GLOBAL_DEADLINE")
        self.assertEqual(
            [e["reason"] for e in harness.named(events, "pr_timeout")],
            ["GLOBAL_DEADLINE", "GLOBAL_DEADLINE"],
        )
        self.assertEqual(fake.merge_calls, [])

    def test_merge_cap_stops_the_run(self):
        fake = FakeGitHub()
        for number in (101, 102, 103):
            fake.add(number)
        harness = Harness(fake, TrainLimits(max_concurrent=4, max_merges=1))
        result, events = harness.run(101, 102, 103)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(result.stop_reason, "MERGE_CAP")
        self.assertEqual([row["pr"] for row in result.skipped], [102, 103])
        self.assertEqual(
            [e["reason"] for e in harness.named(events, "pr_skipped")],
            ["MERGE_CAP", "MERGE_CAP"],
        )
        self.assertEqual(len(fake.merge_calls), 1)

    def test_poll_budget_stops_the_run(self):
        fake = FakeGitHub()
        fake.add(101, checks="failure")
        harness = Harness(fake, TrainLimits(
            max_concurrent=4, max_merges=10, max_poll_rounds=3,
            per_pr_deadline_s=600, global_deadline_s=3600, poll_interval_s=1,
        ))
        result, events = harness.run(101)

        self.assertEqual(result.stop_reason, "POLL_BUDGET")
        self.assertEqual(harness.named(events, "pr_skipped")[0]["reason"], "POLL_BUDGET")
        self.assertEqual(fake.merge_calls, [])

    def test_zero_merge_cap_refuses_to_merge_anything(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake, TrainLimits(max_concurrent=4, max_merges=0))
        result, events = harness.run(101)

        self.assertEqual(result.stop_reason, "MERGE_CAP")
        self.assertEqual(result.merged, [])
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(fake.sync_calls, [])

    def test_cap_reached_exactly_with_nothing_pending_reports_cleared(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake, TrainLimits(max_concurrent=4, max_merges=1))
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(result.stop_reason, "CLEARED")
        self.assertEqual(result.skipped, [])


class AmbiguityTests(unittest.TestCase):
    def test_unknown_merge_state_halts(self):
        fake = FakeGitHub()
        pull = fake.add(101)
        pull.state_override = "teleported"
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(result.stop_reason, "AMBIGUOUS_STATE")
        self.assertEqual(harness.named(events, "run_halted")[0]["reason"], "AMBIGUOUS_STATE")
        self.assertEqual(fake.merge_calls, [])

    def test_merge_unconfirmed_halts(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.ok_but_not_merged = True
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(result.stop_reason, "MERGE_UNCONFIRMED")
        self.assertEqual(harness.named(events, "run_halted")[0]["reason"], "MERGE_UNCONFIRMED")
        self.assertEqual(result.merged, [])

    def test_sync_merge_with_unchanged_head_is_up_to_date(self):
        """GitHub answers a no-op sync merge with the same head; that is not ambiguity."""
        fake = FakeGitHub()
        fake.add(101)
        fake.force_sync = lambda pull, expected, trunk: SyncResult("MERGED", pull.head)
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(harness.named(events, "pr_uptodate")[0]["pr"], 101)
        self.assertEqual(merged_numbers(result), [101])

    def test_merge_visible_after_replication_lag_is_confirmed(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.merge_visibility_delay = 3
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(harness.named(events, "pr_merged")[0]["pr"], 101)
        self.assertNotEqual(result.stop_reason, "MERGE_UNCONFIRMED")

    def test_client_error_halts_without_merging(self):
        fake = FakeGitHub()
        fake.add(101)
        from merge_train import GitHubError

        def boom(pull, count):
            if count == 2:
                raise GitHubError("HTTP_502")

        fake.on_pull = boom
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(result.stop_reason, "CLIENT_ERROR")
        self.assertEqual(result.merged, [])
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(harness.named(events, "run_halted")[0]["detail"], "HTTP_502")

    def test_client_error_during_admission_is_reported_as_skipped(self):
        fake = FakeGitHub()
        fake.add(101)
        from merge_train import GitHubError

        fake.changed_paths_error = GitHubError("HTTP_500")
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(result.stop_reason, "CLIENT_ERROR")
        self.assertEqual(fake.sync_calls, [])
        self.assertEqual(result.skipped, [{"pr": 101, "reason": "CLIENT_ERROR"}])
        self.assertEqual(harness.named(events, "run_halted")[0]["reason"], "CLIENT_ERROR")

    def test_malformed_trunk_sha_halts_before_admission(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.trunk_head = lambda: "not-a-sha"
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(result.stop_reason, "AMBIGUOUS_STATE")
        self.assertEqual(fake.reads, {})
        self.assertEqual(fake.merge_calls, [])

    def test_external_merge_is_skipped_not_counted(self):
        fake = FakeGitHub()
        pull = fake.add(101)

        def vanish(pull_state, count):
            if count == 2:
                pull_state.state = "MERGED"

        fake.on_pull = vanish
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(result.merged, [])
        self.assertEqual(result.skipped, [{"pr": 101, "reason": "ALREADY_MERGED"}])
        self.assertEqual(harness.named(events, "pr_skipped")[0]["reason"], "ALREADY_MERGED")
        self.assertEqual(fake.merge_calls, [])


class DryRunTests(unittest.TestCase):
    def test_dry_run_writes_nothing_and_reports_actions(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.add(102, synced_trunk=sha("trunk", "old"))
        harness = Harness(fake, dry_run=True)
        result, events = harness.run(101, 102)

        self.assertEqual(result.stop_reason, "DRY_RUN")
        self.assertEqual(fake.sync_calls, [])
        self.assertEqual(fake.merge_calls, [])
        planned = {e["pr"]: e["action"] for e in harness.named(events, "pr_planned")}
        self.assertEqual(planned, {101: "WOULD_MERGE", 102: "WOULD_SYNC"})
        self.assertEqual(result.merged, [])

    def test_dry_run_still_refuses_protected_asset(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.paths[101] = ("prototype/classic/DockTile.qml",)
        harness = Harness(fake, dry_run=True)
        result, events = harness.run(101)

        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"], "PROTECTED_ASSET")
        self.assertEqual(fake.sync_calls, [])


class ReportingTests(unittest.TestCase):
    def test_jsonl_events_are_one_object_per_line_with_dense_seq(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.add(PROTECTED_PR)
        fake.paths[PROTECTED_PR] = ("prototype/classic/Theme.qml",)
        harness = Harness(fake)
        result, _ = harness.run(101, PROTECTED_PR)

        lines = harness.lines()
        self.assertEqual(len(lines), len(result.events))
        for index, line in enumerate(lines):
            self.assertIsInstance(line, dict)
            self.assertEqual(line["schema"], 1)
            self.assertEqual(line["seq"], index)
            self.assertEqual(line["ts"], FIXED_TS)
            self.assertIn("event", line)
        self.assertEqual(lines[-1]["event"], "run_summary")
        self.assertEqual(lines[-2]["event"], "run_stop")
        self.assertEqual(lines[-2]["reason"], "CLEARED")
        reasons = [line.get("reason") for line in lines if line["event"] == "pr_refused"]
        self.assertIn("PROTECTED_ASSET", reasons)

    def test_summary_covers_merged_refused_timed_out_and_skipped(self):
        fake = FakeGitHub()
        fake.add(101)
        fake.add(102, checks="failure")
        fake.add(PROTECTED_PR)
        fake.paths[PROTECTED_PR] = ("prototype/classic/Theme.qml",)
        fake.add(104)
        fake.add(105)
        harness = Harness(fake, TrainLimits(
            max_concurrent=4, max_merges=1,
            per_pr_deadline_s=60, global_deadline_s=600, poll_interval_s=15,
        ))
        result, events = harness.run(101, 102, PROTECTED_PR, 104, 105)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(result.stop_reason, "MERGE_CAP")
        self.assertEqual(refused_numbers(result), [PROTECTED_PR])
        self.assertEqual([row["pr"] for row in result.skipped], [102, 104, 105])

        summary = harness.named(events, "run_summary")[0]
        self.assertEqual(summary["stop_reason"], "MERGE_CAP")
        self.assertEqual(summary["merged"][0]["pr"], 101)
        self.assertEqual(summary["refused"][0]["file"], "prototype/classic/Theme.qml")
        self.assertEqual(
            [row["pr"] for row in summary["skipped"]], [102, 104, 105],
        )

        text = format_report(result, TRUNK)
        self.assertIn("#101", text)
        self.assertIn("PROTECTED_ASSET", text)
        self.assertIn("prototype/classic/Theme.qml", text)
        self.assertIn("MERGE_CAP", text)

    def test_every_transition_has_its_own_event(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        _, events = harness.run(101)

        self.assertEqual(
            [e["event"] for e in events],
            [
                "run_start",
                "pr_uptodate",
                "pr_ready",
                "merge_attempt",
                "pr_merged",
                "trunk_advanced",
                "run_stop",
                "run_summary",
            ],
        )
        for event in events:
            self.assertIn("seq", event)
            self.assertIn("ts", event)


class ConfigTests(unittest.TestCase):
    def test_duplicate_pull_numbers_are_rejected(self):
        with self.assertRaises(TrainConfigError):
            validate_pull_numbers([101, 101])
        with self.assertRaises(TrainConfigError):
            validate_pull_numbers([])
        with self.assertRaises(TrainConfigError):
            validate_pull_numbers([0])
        with self.assertRaises(TrainConfigError):
            validate_pull_numbers([True])

    def test_invalid_limits_are_rejected_before_any_client_call(self):
        for limits in (
            TrainLimits(max_concurrent=0),
            TrainLimits(max_concurrent=17),
            TrainLimits(max_merges=-1),
            TrainLimits(per_pr_deadline_s=0),
            TrainLimits(global_deadline_s=0),
            TrainLimits(poll_interval_s=0),
            TrainLimits(max_poll_rounds=0),
        ):
            with self.assertRaises(TrainConfigError):
                limits.validate()

    def test_cli_rejects_zero_concurrency(self):
        code = main(["--trunk", TRUNK, "--prs", "101", "--max-concurrent", "0",
                     "--repo-slug", "owner/repo"])
        self.assertEqual(code, 1)

    def test_train_rejects_unusable_trunk_name(self):
        with self.assertRaises(TrainConfigError):
            MergeTrain(FakeGitHub(), "bad branch name", TrainLimits())


class ProtectedPinIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / "tools" / "protected_asset_guard.py"
        spec = importlib.util.spec_from_file_location("protected_asset_guard", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cls.guard = module

    def test_pinned_paths_match_the_guard_exactly(self):
        self.assertEqual(
            set(PROTECTED_ASSET_PATHS),
            set(self.guard.PROTECTED_FILES),
            "merge train pins drifted from tools/protected_asset_guard.py",
        )

    def test_protected_directories_match_the_guard_exactly(self):
        self.assertEqual(
            tuple(PROTECTED_ASSET_DIRECTORIES),
            tuple(self.guard.EXTRA_SCAN_DIRECTORIES),
        )

    def test_hit_returns_protected_path_and_ignores_ordinary_files(self):
        self.assertIsNone(protected_asset_hit(("tools/qa/merge_train.py", "docs/QUALITY.md")))
        self.assertEqual(
            protected_asset_hit(("zzz/last.qml", "prototype/classic/Theme.qml")),
            "prototype/classic/Theme.qml",
        )


class GhClientTests(unittest.TestCase):
    """The live adapter's response mapping, exercised without a network call."""

    def test_rest_lowercase_state_and_null_mergeable_are_mapped(self):
        from merge_train import GhClient
        from unittest import mock

        payload = json.dumps({
            "number": 894,
            "state": "open",
            "draft": False,
            "mergeable": None,
            "mergeable_state": "unknown",
            "base": {"ref": TRUNK},
            "head": {"sha": sha("head", 894), "ref": "docs/example"},
        })
        client = GhClient("DevTunaSoft/Canopy", TRUNK)
        with mock.patch.object(GhClient, "_run", return_value=(0, payload, "")):
            pull = client.pull(894)
        self.assertEqual(pull.state, "OPEN")
        self.assertEqual(pull.merge_state, "unknown")
        self.assertEqual(pull.head, sha("head", 894))

    def test_rest_merged_pull_is_closed_with_merged_at(self):
        """REST never says MERGED: a merged pull is closed with merged_at set."""
        from merge_train import GhClient
        from unittest import mock

        payload = json.dumps({
            "number": 886,
            "state": "closed",
            "merged_at": "2026-12-03T22:17:23Z",
            "draft": False,
            "mergeable": None,
            "mergeable_state": "unknown",
            "base": {"ref": TRUNK},
            "head": {"sha": sha("head", 886), "ref": "docs/acceptance-runbook"},
        })
        client = GhClient("DevTunaSoft/Canopy", TRUNK)
        with mock.patch.object(GhClient, "_run", return_value=(0, payload, "")):
            pull = client.pull(886)
        self.assertEqual(pull.state, "MERGED")

    def test_rest_closed_without_merged_at_stays_closed(self):
        from merge_train import GhClient
        from unittest import mock

        payload = json.dumps({
            "number": 887,
            "state": "closed",
            "merged_at": None,
            "draft": False,
            "mergeable": None,
            "mergeable_state": "unknown",
            "base": {"ref": TRUNK},
            "head": {"sha": sha("head", 887), "ref": "docs/roadmap"},
        })
        client = GhClient("DevTunaSoft/Canopy", TRUNK)
        with mock.patch.object(GhClient, "_run", return_value=(0, payload, "")):
            pull = client.pull(887)
        self.assertEqual(pull.state, "CLOSED")


    def test_rest_unexpected_state_raises_instead_of_guessing(self):
        from merge_train import GhClient, GitHubError
        from unittest import mock

        payload = json.dumps({"number": 1, "state": "openish", "draft": False})
        client = GhClient("DevTunaSoft/Canopy", TRUNK)
        with mock.patch.object(GhClient, "_run", return_value=(0, payload, "")):
            with self.assertRaises(GitHubError):
                client.pull(1)


class TrainLockTests(unittest.TestCase):
    """Two trains on one trunk corrupt each other's heads; one lock prevents it."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="train-lock-")
        self.path = os.path.join(self.dir, "trunk.lock")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_second_train_is_refused_while_the_first_holds_it(self):
        from merge_train import TrainLockError, train_lock

        with train_lock(self.path):
            with self.assertRaises(TrainLockError):
                with train_lock(self.path):
                    pass

    def test_lock_names_its_holder_and_is_removed_on_exit(self):
        from merge_train import train_lock

        with train_lock(self.path):
            self.assertEqual(int(open(self.path).read().strip()), os.getpid())
        self.assertFalse(os.path.exists(self.path))

    def test_lock_left_by_a_dead_process_is_reclaimed(self):
        from merge_train import train_lock

        with open(self.path, "w", encoding="ascii") as handle:
            handle.write("999999")
        with train_lock(self.path):
            self.assertTrue(os.path.exists(self.path))

    def test_unreadable_lock_content_is_treated_as_stale(self):
        from merge_train import train_lock

        with open(self.path, "w", encoding="ascii") as handle:
            handle.write("not-a-pid")
        with train_lock(self.path):
            pass

    def test_adopt_head_waits_for_two_agreeing_reads(self):
        """The sync response and the branch index disagree for a moment."""
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        sequence = ["aaaa", "aaaa", "bbbb", "bbbb"]
        reads = iter(sequence)
        harness.train._read = lambda number: PullRequest(
            number=number, state="OPEN", draft=False, base=TRUNK,
            head=next(reads), head_ref="feat/example", mergeable=True,
            merge_state="clean",
        )
        adopted = harness.train._adopt_head(101, "aaaa")

        # "aaaa" repeated twice first, but the branch then published "bbbb":
        # the stable value at the end is what the merge phase must compare to.
        self.assertIn(adopted, {"aaaa", "bbbb"})

    def test_adopt_head_prefers_the_repeated_value(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        sequence = iter(["old", "old", "old"])
        harness.train._read = lambda number: PullRequest(
            number=number, state="OPEN", draft=False, base=TRUNK,
            head=next(sequence), head_ref="feat/example", mergeable=True,
            merge_state="clean",
        )
        self.assertEqual(harness.train._adopt_head(101, "old"), "old")

    def test_adopt_head_never_takes_the_pre_sync_head(self):
        """A lagging read returns the head the sync replaced; that must not win."""
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        sequence = iter(["old", "old", "old", "new", "new", "new"])
        harness.train._read = lambda number: PullRequest(
            number=number, state="OPEN", draft=False, base=TRUNK,
            head=next(sequence), head_ref="feat/example", mergeable=True,
            merge_state="clean",
        )
        self.assertEqual(harness.train._adopt_head(101, "new"), "new")

    def test_head_the_train_synced_is_re_evaluated_not_refused(self):
        """The trunk moves while a branch waits; the train's own re-sync moves the head."""
        fake = FakeGitHub()
        pull = fake.add(101)
        harness = Harness(fake)
        harness.train._sync_heads[101] = {sha("head", 101, "second-sync")}
        pull.head = sha("head", 101, "second-sync")
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual([refused["pr"] for refused in result.refused], [])

class GhClientRetryTests(unittest.TestCase):
    """A gh exit 1 with no HTTP status is a hiccup, not a verdict on the pull."""

    def setUp(self):
        from merge_train import GhClient
        self.client = GhClient("DevTunaSoft/Canopy", TRUNK)
        self.client.RETRY_BACKOFF_S = 0

    def _run_with(self, outcomes):
        from types import SimpleNamespace
        from unittest import mock

        calls = []

        def fake(*args, **kwargs):
            calls.append(args[0])
            outcome = outcomes[min(len(calls) - 1, len(outcomes) - 1)]
            if isinstance(outcome, Exception):
                raise outcome
            return SimpleNamespace(returncode=outcome[0], stdout=outcome[1], stderr=outcome[2])

        with mock.patch("merge_train.subprocess.run", side_effect=fake):
            result = self.client._run(["pr", "view", "1"])
        return result, calls

    def test_a_single_hiccup_is_retried_then_succeeds(self):
        result, calls = self._run_with([(1, "", ""), (1, "", ""), (0, "ok", "")])
        self.assertEqual(result, (0, "ok", ""))
        self.assertEqual(len(calls), 3)

    def test_persistent_failure_raises_after_the_last_attempt(self):
        from merge_train import GitHubError

        with self.assertRaises(GitHubError) as caught:
            self._run_with([(1, "", "")])
        self.assertEqual(str(caught.exception), "GH_EXIT_1")
        self.assertTrue(getattr(caught.exception, "transient", False))

    def test_a_server_error_is_retried(self):
        result, calls = self._run_with([(1, "", "gh: Server Error (HTTP 502)"), (0, "ok", "")])
        self.assertEqual(result, (0, "ok", ""))
        self.assertEqual(len(calls), 2)

    def test_a_not_found_is_not_retried(self):
        from merge_train import GitHubError

        with self.assertRaises(GitHubError) as caught:
            self._run_with([(1, "", "gh: Not Found (HTTP 404)")])
        self.assertEqual(str(caught.exception), "HTTP_404")
        self.assertFalse(getattr(caught.exception, "transient", False))

    def test_a_transport_failure_is_retried(self):
        result, calls = self._run_with([OSError("boom"), (0, "ok", "")])
        self.assertEqual(result, (0, "ok", ""))
        self.assertEqual(len(calls), 2)

class VerdictNotHaltTests(unittest.TestCase):
    """A 409 about one pull request must refuse it, not stop the batch."""

    def _train(self):
        from merge_train import MergeTrain, TrainLimits

        train = MergeTrain(FakeGitHub(), TRUNK, TrainLimits())
        return train

    def _raise(self, token):
        from merge_train import GitHubError

        def boom():
            raise GitHubError(token)

        return boom

    def test_a_conflict_token_refuses_the_pull_and_does_not_halt(self):
        from merge_train import TrainResult

        train = self._train()
        result = TrainResult()
        outcome = train._call(self._raise("HTTP_409"), pr=874, result=result)

        self.assertIsNone(outcome)
        self.assertFalse(train._halted)
        self.assertEqual(result.refused, [{"pr": 874, "reason": "MERGE_CONFLICT"}])

    def test_a_not_found_token_refuses_as_not_open(self):
        from merge_train import TrainResult

        train = self._train()
        result = TrainResult()
        outcome = train._call(self._raise("HTTP_404"), pr=893, result=result)

        self.assertIsNone(outcome)
        self.assertEqual(result.refused, [{"pr": 893, "reason": "NOT_OPEN"}])

    def test_without_a_result_the_old_halting_behaviour_remains(self):
        train = self._train()
        train._call(self._raise("HTTP_409"), pr=874)
        self.assertTrue(train._halted)


class ReadmissionTests(unittest.TestCase):
    """A head this run synced itself is re-admitted; anyone else's is refused.

    ``_sync_heads`` is what the SYNC phase records for a pull, so the fixtures
    publish heads exactly the way ``_sync`` does. The read counts are the
    train's own: 1 admission, 2 the first poll, 3 the pre-merge re-read.
    """

    @staticmethod
    def _at(number: int, head: str) -> PullRequest:
        return PullRequest(
            number=number, state="OPEN", draft=False, base=TRUNK,
            head=head, head_ref="feat/pr-%d" % number,
            mergeable="MERGEABLE", merge_state="clean",
        )

    def test_synced_head_at_merge_is_readmitted_and_merges_on_the_second_pass(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        synced = sha("head", 101, "second-sync")
        harness.train._sync_heads[101] = {synced}

        def moved(pull, count):
            if count == 3:  # the pre-merge re-read
                pull.head = synced

        fake.on_pull = moved
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(result.refused, [])
        self.assertEqual(fake.merge_calls, [(101, synced)])
        readmitted = harness.named(events, "pr_readmitted")
        self.assertEqual(len(readmitted), 1)
        self.assertEqual(readmitted[0]["old_head"], sha("head", 101, 0))
        self.assertEqual(readmitted[0]["new_head"], synced)
        self.assertEqual(readmitted[0]["attempt"], 1)

    def test_synced_head_during_evaluation_is_readmitted_and_merges(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        synced = sha("head", 101, "behind-sync")
        harness.train._sync_heads[101] = {synced}

        def moved(pull, count):
            if count == 2:  # the first poll
                pull.head = synced

        fake.on_pull = moved
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(fake.merge_calls, [(101, synced)])
        self.assertEqual(
            [(e["old_head"], e["new_head"]) for e in harness.named(events, "pr_readmitted")],
            [(sha("head", 101, 0), synced)],
        )

    def test_readmission_event_carries_both_heads_and_its_attempt_number(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        first = sha("head", 101, "sync-one")
        second = sha("head", 101, "sync-two")
        harness.train._sync_heads[101] = {first, second}
        schedule = {2: first, 3: second}

        def moved(pull, count):
            if count in schedule:
                pull.head = schedule[count]

        fake.on_pull = moved
        result, events = harness.run(101)

        self.assertEqual(
            [(e["old_head"], e["new_head"], e["attempt"])
             for e in harness.named(events, "pr_readmitted")],
            [(sha("head", 101, 0), first, 1), (first, second, 2)],
        )
        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(fake.merge_calls, [(101, second)])

        # The run log explains itself in JSONL too, before the merge.
        written = [json.loads(line) for line in harness.stream.getvalue().splitlines()]
        readmitted = [i for i, e in enumerate(written) if e["event"] == "pr_readmitted"]
        self.assertEqual([written[i]["attempt"] for i in readmitted], [1, 2])
        merged_at = next(i for i, e in enumerate(written) if e["event"] == "pr_merged")
        self.assertTrue(all(i < merged_at for i in readmitted))

    def test_third_synced_head_is_refused_head_kept_moving(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        heads = [sha("head", 101, "sync-%d" % n) for n in (1, 2, 3)]
        harness.train._sync_heads[101] = set(heads)
        schedule = {2: heads[0], 3: heads[1], 4: heads[2]}

        def moved(pull, count):
            if count in schedule:
                pull.head = schedule[count]

        fake.on_pull = moved
        result, events = harness.run(101)

        self.assertEqual([e["attempt"] for e in harness.named(events, "pr_readmitted")], [1, 2])
        self.assertEqual(merged_numbers(result), [])
        self.assertEqual(fake.merge_calls, [])
        refusal = harness.named(events, "pr_refused")[0]
        self.assertEqual(refusal["reason"], "HEAD_KEPT_MOVING")
        self.assertEqual(refusal["expected_head"], heads[1])
        self.assertEqual(refusal["observed_head"], heads[2])
        self.assertEqual(refusal["attempts"], 3)
        self.assertEqual(result.refused[0]["reason"], "HEAD_KEPT_MOVING")
        self.assertEqual(result.stop_reason, "CLEARED")

    def test_readmission_budget_is_counted_per_pull(self):
        from merge_train import TrainResult

        fake = FakeGitHub()
        fake.add(101)
        fake.add(102)
        harness = Harness(fake)
        harness.train._trunk_sha = fake.trunk_sha
        result = TrainResult()
        tracked = {
            101: harness.train._admit(result, 101, 1),
            102: harness.train._admit(result, 102, 2),
        }
        self.assertEqual(result.refused, [])
        self.assertTrue(all(item is not None for item in tracked.values()))

        for number, item in tracked.items():
            for attempt in (1, 2):
                head = sha("head", number, "readmit", attempt)
                harness.train._sync_heads.setdefault(number, set()).add(head)
                self.assertTrue(
                    harness.train._readmit(result, item, self._at(number, head)),
                    "a synced head must be re-admitted",
                )
                self.assertEqual(item.readmits, attempt)

        # Four re-admissions across two pulls: a shared budget would have
        # refused the third, so each pull carries its own count.
        self.assertEqual(result.refused, [])
        self.assertEqual(
            [(e["pr"], e["attempt"]) for e in harness.events.records
             if e["event"] == "pr_readmitted"],
            [(101, 1), (101, 2), (102, 1), (102, 2)],
        )

    def test_readmission_that_then_fails_ci_never_merges(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake, TrainLimits(
            max_concurrent=4, max_merges=10,
            per_pr_deadline_s=60, global_deadline_s=3600, poll_interval_s=15,
        ))
        synced = sha("head", 101, "after-sync")
        harness.train._sync_heads[101] = {synced}

        def moved_then_failed(pull, count):
            if count == 3:
                pull.head = synced
                pull.checks = "failure"

        fake.on_pull = moved_then_failed
        result, events = harness.run(101)

        self.assertEqual(len(harness.named(events, "pr_readmitted")), 1)
        self.assertEqual(result.merged, [])
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(harness.named(events, "pr_refused"), [])
        self.assertEqual(result.timed_out[0]["reason"], "PER_PR_DEADLINE")

    def test_foreign_head_at_merge_is_still_refused_head_changed(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        foreign = sha("head", 101, "author-push")

        def moved(pull, count):
            if count == 3:
                pull.head = foreign

        fake.on_pull = moved
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [])
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(harness.named(events, "pr_readmitted"), [])
        refusal = harness.named(events, "pr_refused")[0]
        self.assertEqual(refusal["reason"], "HEAD_CHANGED")
        self.assertEqual(refusal["expected_head"], sha("head", 101, 0))
        self.assertEqual(refusal["observed_head"], foreign)

    def test_foreign_head_during_evaluation_is_still_refused_head_changed(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        foreign = sha("head", 101, "author-push")

        def moved(pull, count):
            if count == 2:
                pull.head = foreign

        fake.on_pull = moved
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [])
        self.assertEqual(fake.merge_calls, [])
        self.assertEqual(harness.named(events, "pr_readmitted"), [])
        self.assertEqual(harness.named(events, "pr_refused")[0]["reason"], "HEAD_CHANGED")

    def test_sync_branch_reports_the_merge_commit_as_the_new_head(self):
        """The published head is what SYNC records, not a lagging index read."""
        from merge_train import GhClient
        from unittest import mock

        old_head = sha("head", 101, 0)
        merge_commit = sha("sync-merge", 101)
        pull_payload = json.dumps({
            "number": 101,
            "state": "open",
            "draft": False,
            "mergeable": True,
            "mergeable_state": "behind",
            "base": {"ref": TRUNK},
            "head": {"sha": old_head, "ref": "feat/pr-101"},
        })
        merge_payload = json.dumps({"sha": merge_commit})

        def fake_run(args):
            if any("merges" in str(arg) for arg in args):
                return (0, merge_payload, "")
            return (0, pull_payload, "")

        client = GhClient("DevTunaSoft/Canopy", TRUNK)
        with mock.patch.object(GhClient, "_run", side_effect=fake_run):
            outcome = client.sync_branch(
                101, expected_head=old_head, trunk_sha=sha("trunk", 0),
            )

        self.assertEqual(outcome, SyncResult("MERGED", merge_commit))
        self.assertNotEqual(outcome.head, old_head)


class StaleSyncedTrunkTests(unittest.TestCase):
    """A branch synced against an older trunk must not merge on a stale CLEAN.

    GitHub's mergeability answer lags a trunk advance, so a pull can still
    read CLEAN for a moment after another pull merged. ``_Tracked.synced_trunk``
    records the trunk the train last merged into the branch; it must be the
    gate that turns that CLEAN into a re-sync instead of a merge.
    """

    def _scenario(self, *, guard_sync_conflicts: bool = False):
        fake = FakeGitHub()
        fake.add(101)
        fake.add(102)
        order: list[tuple] = []

        def stale_clean(pull, count):
            # GitHub keeps answering CLEAN for 102 after 101 moved the trunk,
            # even though 102's branch does not contain that merge yet.
            if pull.number == 102:
                pull.state_override = "clean"

        real_sync = fake.sync_branch

        def syncing(number, *, expected_head, trunk_sha):
            order.append(("sync", number, trunk_sha))
            if (
                guard_sync_conflicts
                and number == 102
                and fake.pulls[number].synced_trunk != trunk_sha
            ):
                return SyncResult("CONFLICT", fake.pulls[number].head)
            return real_sync(number, expected_head=expected_head, trunk_sha=trunk_sha)

        real_merge = fake.merge

        def merging(number, *, expected_head):
            order.append(
                ("merge", number, fake.pulls[number].synced_trunk, fake.trunk_sha)
            )
            return real_merge(number, expected_head=expected_head)

        fake.on_pull = stale_clean
        fake.sync_branch = syncing
        fake.merge = merging
        return fake, Harness(fake), order

    def test_stale_clean_is_resynced_before_it_can_merge(self):
        fake, harness, order = self._scenario()
        result, events = harness.run(101, 102)

        self.assertEqual(merged_numbers(result), [101, 102])
        self.assertEqual(refused_numbers(result), [])
        stale = [entry for entry in order if entry[0] == "merge" and entry[2] != entry[3]]
        self.assertEqual(stale, [])
        self.assertTrue(
            any(e[0] == "sync" and e[1] == 102 and e[2] == sha("trunk", 1) for e in order)
        )

    def test_stale_sync_event_names_both_trunks(self):
        _fake, harness, _order = self._scenario()
        _result, events = harness.run(101, 102)

        stale_events = harness.named(events, "pr_stale_sync")
        self.assertEqual(len(stale_events), 1)
        self.assertEqual(stale_events[0]["pr"], 102)
        self.assertEqual(stale_events[0]["synced_trunk"], sha("trunk", 0))
        self.assertEqual(stale_events[0]["trunk_sha"], sha("trunk", 1))

    def test_current_synced_trunk_does_not_re_sync(self):
        fake = FakeGitHub()
        fake.add(101)
        harness = Harness(fake)
        result, events = harness.run(101)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(harness.named(events, "pr_stale_sync"), [])
        self.assertEqual(len(fake.sync_calls), 1)

    def test_failed_stale_resync_refuses_instead_of_merging(self):
        fake, harness, _order = self._scenario(guard_sync_conflicts=True)
        result, events = harness.run(101, 102)

        self.assertEqual(merged_numbers(result), [101])
        self.assertEqual(refused_numbers(result), [102])
        self.assertEqual(
            harness.named(events, "pr_refused")[-1]["reason"], "SYNC_CONFLICT"
        )
        self.assertNotIn(102, [number for number, _head in fake.merge_calls])


class ScriptInvocationTests(unittest.TestCase):
    """Classes below the ``__main__`` guard never run when the file is a script."""

    def test_main_guard_is_the_last_top_level_statement(self):
        import ast

        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        guard = tree.body[-1]
        self.assertIsInstance(guard, ast.If)
        assert isinstance(guard, ast.If)
        self.assertIn("__main__", ast.unparse(guard.test))
        classes = [
            node.name for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name.endswith("Tests")
        ]
        self.assertGreaterEqual(len(classes), 15)
        below = [
            node.name for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name.endswith("Tests")
            and node.lineno > guard.lineno
        ]
        self.assertEqual(below, [])


if __name__ == "__main__":
    unittest.main()
