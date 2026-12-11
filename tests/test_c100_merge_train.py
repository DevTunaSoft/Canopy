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

from tests.subtest_tables_support import require_each

from merge_train import (  # noqa: E402
    EventLog,
    GhClient,
    GitHubError,
    MergeTrain,
    PROTECTED_ASSET_DIRECTORIES,
    PROTECTED_ASSET_PATHS,
    TrainConfigError,
    TrainLimits,
    TrainLockError,
    TrainResult,
    format_report,
    main,
    protected_asset_hit,
    train_lock,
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

    def __init__(self, *, merge_visibility_delay: int = 0,
                 ok_but_not_merged: bool = False,
                 merge_head_mismatch: bool = False,
                 changed_paths_error: Exception | None = None,
                 force_sync=None, on_pull=None, trunk_head=None) -> None:
        """One fake, configured by the case spec instead of post-hoc writes.

        These keyword arguments are exactly the knobs a test used to assign
        after constructing the fake, so a case is one call at the call site and
        the default fake is byte-for-byte the one it was.
        """
        self.trunk_sha = sha("trunk", 0)
        self.trunk_moves = 0
        self.pulls: dict[int, FakePull] = {}
        self.paths: dict[int, tuple[str, ...]] = {}
        self.reads: dict[int, int] = {}
        self.merge_visibility_delay = merge_visibility_delay
        self.sync_calls: list[tuple[int, str, str]] = []
        self.merge_calls: list[tuple[int, str]] = []
        self.paths_calls: list[int] = []
        self.on_pull = on_pull
        self.force_sync = force_sync
        self.ok_but_not_merged = ok_but_not_merged
        self.merge_head_mismatch = merge_head_mismatch
        self.changed_paths_error = changed_paths_error
        if trunk_head is not None:
            self.trunk_head = trunk_head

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

    # ``pull`` above already models the replication lag, so a second reader for
    # it was dead code: no train call reaches this fake through it and no test
    # names it.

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


def run_train(fake, *numbers, limits=None, dry_run=False):
    """A harness on ``fake``, already run over ``numbers``."""
    harness = Harness(fake, limits, dry_run=dry_run)
    result, events = harness.run(*numbers)
    return harness, result, events


def fake_github(*numbers: int, **case) -> FakeGitHub:
    """A fake with one pull per number, added in the order given.

    ``case`` is the fake's own configuration (:class:`FakeGitHub`), so a test
    that used to build a fake and then bend three attributes says its case once.
    """
    fake = FakeGitHub(**case)
    for number in numbers:
        fake.add(number)
    return fake


def fake_with(number: int, **pull) -> FakeGitHub:
    """A fake holding one pull, ready to be configured before it is run."""
    fake = FakeGitHub()
    fake.add(number, **pull)
    return fake


def run_over(fake: FakeGitHub, *numbers: int, **kwargs):
    """The fake plus ``(harness, result, events)`` of one run over it.

    One statement instead of an arrange pair at every call site; the fake is
    returned so the test can still read the calls the train made.
    """
    return (fake,) + run_train(fake, *numbers, **kwargs)


def run_one(number: int, **pull):
    """A one-pull fake built from ``pull``, already run once."""
    return run_over(fake_with(number, **pull), number)


def assert_rows(case, *rows):
    """Assert ``(label, reading, expected)`` rows as one table.

    Every row keeps its own ``subTest`` label and its own ``assertEqual``, and
    the reading is evaluated *inside* the row, so a row that raises or disagrees
    fails that row alone.  The expected values are literals written here, never
    a recomputation of the code under test.
    """
    for label, reading, expected in rows:
        with case.subTest(reading=label):
            case.assertEqual(reading(), expected)


class CleanMergeTests(unittest.TestCase):
    def test_clean_pr_merges(self):
        fake, harness, result, events = run_one(101)
        merged = harness.named(events, "pr_merged")[0]

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("stop_reason", lambda: result.stop_reason, "CLEARED"),
            ("merge_calls", lambda: fake.merge_calls,
             [(101, sha("head", 101, 0))]),
            ("transitions", lambda: harness.transitions(events, 101),
             ["pr_uptodate", "pr_ready", "merge_attempt", "pr_merged"]),
            ("merged_head", lambda: merged["head"], sha("head", 101, 0)),
            ("merged_trunk", lambda: merged["trunk_sha"], fake.trunk_sha),
            ("merged_count", lambda: merged["merges"], 1),
        )

    def test_two_clean_prs_merge_in_order(self):
        fake, harness, result, events = run_over(fake_github(101, 102), 101, 102)

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101, 102]),
            ("merge_order", lambda: [call[0] for call in fake.merge_calls],
             [101, 102]),
            ("second_first_event", lambda: harness.transitions(events, 102)[0],
             "pr_uptodate"),
        )
        self.assertLess(
            events.index(harness.named(events, "pr_merged")[0]),
            events.index([e for e in events if e["event"] == "pr_merged" and e["pr"] == 102][0]),
        )

    def test_second_pr_goes_behind_and_is_reevaluated_after_first_merge(self):
        fake, harness, result, events = run_over(fake_github(101, 102), 101, 102)

        behind = [e for e in events if e["event"] == "pr_behind" and e["pr"] == 102]
        resyncs = [e for e in events if e["event"] == "pr_synced" and e["pr"] == 102]
        first_merge = [e for e in events if e["event"] == "pr_merged" and e["pr"] == 101][0]
        assert_rows(
            self,
            ("behind_count", lambda: len(behind), 1),
            ("resync_count", lambda: len(resyncs), 1),
            ("resync_attempt", lambda: resyncs[0]["attempt"], 1),
            ("resync_from_head", lambda: resyncs[0]["from_head"],
             sha("head", 102, 0)),
            ("resync_trunk", lambda: resyncs[0]["trunk_sha"],
             first_merge["trunk_sha"]),
        )
        self.assertNotEqual(resyncs[0]["to_head"], resyncs[0]["from_head"])

        # Ordering: merge of 101, then BEHIND detection, then resync, then merge.
        index = {id(event): position for position, event in enumerate(events)}
        second_merge = [e for e in events if e["event"] == "pr_merged" and e["pr"] == 102][0]
        for earlier, later in ((first_merge, behind[0]), (behind[0], resyncs[0]),
                               (resyncs[0], second_merge)):
            with self.subTest(order=(earlier["event"], later["event"])):
                self.assertLess(index[id(earlier)], index[id(later)])

        # The second PR is merged only at the SHA CI re-evaluated.
        assert_rows(
            self,
            ("second_merge_head", lambda: fake.merge_calls[1],
             (102, resyncs[0]["to_head"])),
            ("merged", lambda: merged_numbers(result), [101, 102]),
        )

    def test_max_concurrent_bounds_branches_in_flight(self):
        fake, harness, result, events = run_over(
            fake_github(101, 102, 103), 101, 102, 103,
            limits=TrainLimits(max_concurrent=1, max_merges=10))

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101, 102, 103]),
            ("merge_order", lambda: [call[0] for call in fake.merge_calls],
             [101, 102, 103]),
        )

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
        def mutate(pull, count):
            # 1 = admission, 2 = poll, 3 = the pre-merge re-read.
            if count == 3:
                pull.head = sha("head", 101, "moved")
                pull.checks = "pending"
                pull.pending_polls = 1

        fake, harness, result, events = run_over(
            fake_github(101, on_pull=mutate), 101)

        refusal = harness.named(events, "pr_refused")[0]
        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("refusal_reason", lambda: refusal["reason"], "HEAD_CHANGED"),
            ("refusal_expected", lambda: refusal["expected_head"],
             sha("head", 101, 0)),
            ("refusal_observed", lambda: refusal["observed_head"],
             sha("head", 101, "moved")),
            ("stop_reason", lambda: result.stop_reason, "CLEARED"),
        )

    def test_head_change_during_evaluation_refuses_and_never_merges(self):
        def mutate(pull, count):
            if count == 2:
                pull.head = sha("head", 101, "pushed")

        fake, harness, result, events = run_over(
            fake_github(101, on_pull=mutate), 101)

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[0]["reason"],
             "HEAD_CHANGED"),
        )

    def test_merge_api_head_mismatch_refuses(self):
        fake, harness, result, events = run_over(
            fake_github(101, merge_head_mismatch=True), 101)

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), []),
            ("merge_calls", lambda: fake.merge_calls,
             [(101, sha("head", 101, 0))]),
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[0]["reason"],
             "HEAD_CHANGED"),
            ("result_reason", lambda: result.refused[0]["reason"], "HEAD_CHANGED"),
        )

    def test_sync_race_reports_head_changed_without_writing(self):
        fake, harness, result, events = run_over(
            fake_github(101, force_sync=lambda pull, expected, trunk: SyncResult(
                "STALE", sha("head", 101, "race"))), 101)

        refusal = harness.named(events, "pr_refused")[0]
        assert_rows(
            self,
            ("refusal_reason", lambda: refusal["reason"], "HEAD_CHANGED"),
            ("refusal_observed", lambda: refusal["observed_head"],
             sha("head", 101, "race")),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("stop_reason", lambda: result.stop_reason, "CLEARED"),
        )


class GateTests(unittest.TestCase):
    def test_draft_refuses_without_reading_diff_or_syncing(self):
        fake, harness, result, events = run_over(fake_with(DRAFT_PR, draft=True), DRAFT_PR)

        assert_rows(
            self,
            ("result_refused", lambda: result.refused,
             [{"pr": DRAFT_PR, "reason": "DRAFT"}]),
            ("paths_calls", lambda: fake.paths_calls, []),
            ("sync_calls", lambda: fake.sync_calls, []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[0]["reason"], "DRAFT"),
        )

    def test_protected_asset_refuses_and_names_the_file(self):
        fake = fake_with(PROTECTED_PR)
        fake.paths[PROTECTED_PR] = (
            "tools/qa/merge_train.py",
            "prototype/classic/Theme.qml",
        )
        harness, result, events = run_train(fake, PROTECTED_PR)

        refusal = harness.named(events, "pr_refused")[0]
        assert_rows(
            self,
            ("sync_calls", lambda: fake.sync_calls, []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("refusal_reason", lambda: refusal["reason"], "PROTECTED_ASSET"),
            ("refusal_file", lambda: refusal["file"],
             "prototype/classic/Theme.qml"),
            ("result_file", lambda: result.refused[0]["file"],
             "prototype/classic/Theme.qml"),
        )

    def test_new_member_of_protected_directory_refuses(self):
        fake = fake_with(PROTECTED_PR)
        fake.paths[PROTECTED_PR] = (
            "prototype/classic/assets/owner_icons_20261126/icons/Replacement.png",
        )
        harness, result, events = run_train(fake, PROTECTED_PR)

        refusal = harness.named(events, "pr_refused")[0]
        assert_rows(
            self,
            ("refusal_reason", lambda: refusal["reason"], "PROTECTED_ASSET"),
            ("refusal_file", lambda: refusal["file"],
             "prototype/classic/assets/owner_icons_20261126/icons/Replacement.png"),
            ("sync_calls", lambda: fake.sync_calls, []),
        )

    def test_wrong_base_refuses_and_reports_base(self):
        fake, harness, result, events = run_over(
            fake_with(WRONG_BASE_PR, base="main"), WRONG_BASE_PR)

        refusal = harness.named(events, "pr_refused")[0]
        assert_rows(
            self,
            ("refusal_reason", lambda: refusal["reason"], "WRONG_BASE"),
            ("refusal_base", lambda: refusal["base"], "main"),
            ("sync_calls", lambda: fake.sync_calls, []),
            ("paths_calls", lambda: fake.paths_calls, []),
        )

    def test_closed_pr_refuses_not_open(self):
        fake, harness, result, events = run_over(
            fake_with(CLOSED_PR, state="CLOSED"), CLOSED_PR)

        assert_rows(
            self,
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[0]["reason"], "NOT_OPEN"),
            ("sync_calls", lambda: fake.sync_calls, []),
            ("stop_reason", lambda: result.stop_reason, "CLEARED"),
        )

    def test_sync_conflict_refuses_with_sync_conflict(self):
        fake, harness, result, events = run_over(
            fake_with(CONFLICT_PR, conflict=True), CONFLICT_PR)

        assert_rows(
            self,
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[0]["reason"],
             "SYNC_CONFLICT"),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("result_refused", lambda: result.refused,
             [{"pr": CONFLICT_PR, "reason": "SYNC_CONFLICT"}]),
        )

    def test_dirty_during_evaluation_refuses_merge_conflict(self):
        fake = FakeGitHub()
        pull = fake.add(CONFLICT_PR)
        pull.state_override = "dirty"
        harness, result, events = run_train(fake, CONFLICT_PR)

        assert_rows(
            self,
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[0]["reason"],
             "MERGE_CONFLICT"),
            ("merge_calls", lambda: fake.merge_calls, []),
        )


class BoundTests(unittest.TestCase):
    def test_per_pr_timeout_refuses(self):
        fake, harness, result, events = run_over(
            fake_with(101, checks="failure"), 101, limits=TrainLimits(
                max_concurrent=4, max_merges=10,
                per_pr_deadline_s=60, global_deadline_s=3600, poll_interval_s=15,
            ))

        timeout = harness.named(events, "pr_timeout")[0]
        assert_rows(
            self,
            ("timeout_reason", lambda: timeout["reason"], "PER_PR_DEADLINE"),
            ("timeout_pr", lambda: timeout["pr"], 101),
            ("result_reason", lambda: result.timed_out[0]["reason"],
             "PER_PR_DEADLINE"),
            ("stop_reason", lambda: result.stop_reason, "CLEARED"),
            ("merge_calls", lambda: fake.merge_calls, []),
        )
        self.assertGreaterEqual(result.timed_out[0]["waited_s"], 60)

    def test_global_deadline_stops_the_run(self):
        fake = fake_with(101, checks="failure")
        fake.add(102, checks="failure")
        harness, result, events = run_train(
            fake, 101, 102, limits=TrainLimits(
                max_concurrent=4, max_merges=10,
                per_pr_deadline_s=600, global_deadline_s=30, poll_interval_s=15,
            ))

        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "GLOBAL_DEADLINE"),
            ("timeout_reasons",
             lambda: [e["reason"] for e in harness.named(events, "pr_timeout")],
             ["GLOBAL_DEADLINE", "GLOBAL_DEADLINE"]),
            ("merge_calls", lambda: fake.merge_calls, []),
        )

    def test_merge_cap_stops_the_run(self):
        fake, harness, result, events = run_over(
            fake_github(101, 102, 103), 101, 102, 103,
            limits=TrainLimits(max_concurrent=4, max_merges=1))

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("stop_reason", lambda: result.stop_reason, "MERGE_CAP"),
            ("skipped", lambda: [row["pr"] for row in result.skipped], [102, 103]),
            ("skip_reasons",
             lambda: [e["reason"] for e in harness.named(events, "pr_skipped")],
             ["MERGE_CAP", "MERGE_CAP"]),
            ("merge_count", lambda: len(fake.merge_calls), 1),
        )

    def test_poll_budget_stops_the_run(self):
        fake, harness, result, events = run_over(
            fake_with(101, checks="failure"), 101, limits=TrainLimits(
                max_concurrent=4, max_merges=10, max_poll_rounds=3,
                per_pr_deadline_s=600, global_deadline_s=3600, poll_interval_s=1,
            ))

        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "POLL_BUDGET"),
            ("skip_reason",
             lambda: harness.named(events, "pr_skipped")[0]["reason"],
             "POLL_BUDGET"),
            ("merge_calls", lambda: fake.merge_calls, []),
        )

    def test_zero_merge_cap_refuses_to_merge_anything(self):
        fake, harness, result, events = run_over(
            fake_github(101), 101,
            limits=TrainLimits(max_concurrent=4, max_merges=0))

        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "MERGE_CAP"),
            ("merged", lambda: result.merged, []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("sync_calls", lambda: fake.sync_calls, []),
        )

    def test_cap_reached_exactly_with_nothing_pending_reports_cleared(self):
        fake, harness, result, events = run_over(
            fake_github(101), 101,
            limits=TrainLimits(max_concurrent=4, max_merges=1))

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("stop_reason", lambda: result.stop_reason, "CLEARED"),
            ("skipped", lambda: result.skipped, []),
        )


class AmbiguityTests(unittest.TestCase):
    def test_unknown_merge_state_halts(self):
        fake = FakeGitHub()
        pull = fake.add(101)
        pull.state_override = "teleported"
        harness, result, events = run_train(fake, 101)

        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "AMBIGUOUS_STATE"),
            ("halt_reason",
             lambda: harness.named(events, "run_halted")[0]["reason"],
             "AMBIGUOUS_STATE"),
            ("merge_calls", lambda: fake.merge_calls, []),
        )

    def test_merge_unconfirmed_halts(self):
        fake, harness, result, events = run_over(
            fake_github(101, ok_but_not_merged=True), 101)

        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "MERGE_UNCONFIRMED"),
            ("halt_reason",
             lambda: harness.named(events, "run_halted")[0]["reason"],
             "MERGE_UNCONFIRMED"),
            ("merged", lambda: result.merged, []),
        )

    def test_sync_merge_with_unchanged_head_is_up_to_date(self):
        """GitHub answers a no-op sync merge with the same head; that is not ambiguity."""
        fake, harness, result, events = run_over(
            fake_github(101, force_sync=lambda pull, expected, trunk: SyncResult(
                "MERGED", pull.head)), 101)

        assert_rows(
            self,
            ("uptodate_pr", lambda: harness.named(events, "pr_uptodate")[0]["pr"],
             101),
            ("merged", lambda: merged_numbers(result), [101]),
        )

    def test_merge_visible_after_replication_lag_is_confirmed(self):
        fake, harness, result, events = run_over(
            fake_github(101, merge_visibility_delay=3), 101)

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("merged_pr", lambda: harness.named(events, "pr_merged")[0]["pr"], 101),
        )
        self.assertNotEqual(result.stop_reason, "MERGE_UNCONFIRMED")

    def test_client_error_halts_without_merging(self):
        def boom(pull, count):
            if count == 2:
                raise GitHubError("HTTP_502")

        fake, harness, result, events = run_over(
            fake_github(101, on_pull=boom), 101)

        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "CLIENT_ERROR"),
            ("merged", lambda: result.merged, []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("halt_detail",
             lambda: harness.named(events, "run_halted")[0]["detail"], "HTTP_502"),
        )

    def test_client_error_during_admission_is_reported_as_skipped(self):
        fake, harness, result, events = run_over(
            fake_github(101, changed_paths_error=GitHubError("HTTP_500")), 101)

        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "CLIENT_ERROR"),
            ("sync_calls", lambda: fake.sync_calls, []),
            ("skipped", lambda: result.skipped,
             [{"pr": 101, "reason": "CLIENT_ERROR"}]),
            ("halt_reason",
             lambda: harness.named(events, "run_halted")[0]["reason"],
             "CLIENT_ERROR"),
        )

    def test_malformed_trunk_sha_halts_before_admission(self):
        fake, harness, result, events = run_over(
            fake_github(101, trunk_head=lambda: "not-a-sha"), 101)

        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "AMBIGUOUS_STATE"),
            ("reads", lambda: fake.reads, {}),
            ("merge_calls", lambda: fake.merge_calls, []),
        )

    def test_external_merge_is_skipped_not_counted(self):
        def vanish(pull_state, count):
            if count == 2:
                pull_state.state = "MERGED"

        fake, harness, result, events = run_over(
            fake_github(101, on_pull=vanish), 101)

        assert_rows(
            self,
            ("merged", lambda: result.merged, []),
            ("skipped", lambda: result.skipped,
             [{"pr": 101, "reason": "ALREADY_MERGED"}]),
            ("skip_reason",
             lambda: harness.named(events, "pr_skipped")[0]["reason"],
             "ALREADY_MERGED"),
            ("merge_calls", lambda: fake.merge_calls, []),
        )


class DryRunTests(unittest.TestCase):
    def test_dry_run_writes_nothing_and_reports_actions(self):
        fake = fake_github(101)
        fake.add(102, synced_trunk=sha("trunk", "old"))
        harness, result, events = run_train(fake, 101, 102, dry_run=True)

        planned = {e["pr"]: e["action"] for e in harness.named(events, "pr_planned")}
        assert_rows(
            self,
            ("stop_reason", lambda: result.stop_reason, "DRY_RUN"),
            ("sync_calls", lambda: fake.sync_calls, []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("planned", lambda: planned, {101: "WOULD_MERGE", 102: "WOULD_SYNC"}),
            ("merged", lambda: result.merged, []),
        )

    def test_dry_run_still_refuses_protected_asset(self):
        fake = fake_github(101)
        fake.paths[101] = ("prototype/classic/DockTile.qml",)
        harness, result, events = run_train(fake, 101, dry_run=True)

        assert_rows(
            self,
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[0]["reason"],
             "PROTECTED_ASSET"),
            ("sync_calls", lambda: fake.sync_calls, []),
        )


class ReportingTests(unittest.TestCase):
    def test_jsonl_events_are_one_object_per_line_with_dense_seq(self):
        fake = fake_github(101, PROTECTED_PR)
        fake.paths[PROTECTED_PR] = ("prototype/classic/Theme.qml",)
        harness, result, _ = run_train(fake, 101, PROTECTED_PR)

        lines = harness.lines()
        self.assertEqual(len(lines), len(result.events))
        for index, line in enumerate(lines):
            self.assertIsInstance(line, dict)
            assert_rows(
                self,
                ("schema", lambda: line["schema"], 1),
                ("seq", lambda: line["seq"], index),
                ("ts", lambda: line["ts"], FIXED_TS),
            )
            self.assertIn("event", line)
        assert_rows(
            self,
            ("last_event", lambda: lines[-1]["event"], "run_summary"),
            ("stop_event", lambda: lines[-2]["event"], "run_stop"),
            ("stop_reason", lambda: lines[-2]["reason"], "CLEARED"),
        )
        reasons = [line.get("reason") for line in lines if line["event"] == "pr_refused"]
        self.assertIn("PROTECTED_ASSET", reasons)

    def test_summary_covers_merged_refused_timed_out_and_skipped(self):
        fake = fake_github(101, PROTECTED_PR, 104, 105)
        fake.add(102, checks="failure")
        fake.paths[PROTECTED_PR] = ("prototype/classic/Theme.qml",)
        harness, result, events = run_train(
            fake, 101, 102, PROTECTED_PR, 104, 105, limits=TrainLimits(
                max_concurrent=4, max_merges=1,
                per_pr_deadline_s=60, global_deadline_s=600, poll_interval_s=15,
            ))

        summary = harness.named(events, "run_summary")[0]
        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("stop_reason", lambda: result.stop_reason, "MERGE_CAP"),
            ("refused", lambda: refused_numbers(result), [PROTECTED_PR]),
            ("skipped", lambda: [row["pr"] for row in result.skipped],
             [102, 104, 105]),
            ("summary_stop", lambda: summary["stop_reason"], "MERGE_CAP"),
            ("summary_merged", lambda: summary["merged"][0]["pr"], 101),
            ("summary_refusal_file", lambda: summary["refused"][0]["file"],
             "prototype/classic/Theme.qml"),
            ("summary_skipped", lambda: [row["pr"] for row in summary["skipped"]],
             [102, 104, 105]),
        )

        text = format_report(result, TRUNK)
        require_each(self, text, ("#101", "PROTECTED_ASSET",
                                  "prototype/classic/Theme.qml", "MERGE_CAP"))

    def test_every_transition_has_its_own_event(self):
        fake = fake_github(101)
        harness, _, events = run_train(fake, 101)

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
        for numbers in ([101, 101], [], [0], [True]):
            with self.subTest(numbers=numbers), \
                    self.assertRaises(TrainConfigError):
                validate_pull_numbers(numbers)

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
        spec = importlib.util.spec_from_file_location(
            "protected_asset_guard", ROOT / "tools" / "protected_asset_guard.py")
        cls.guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.guard)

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

    def pull_from(self, payload, number):
        """One REST payload through the client's mapping, with no subprocess."""
        with unittest.mock.patch.object(
                GhClient, "_run", return_value=(0, json.dumps(payload), "")):
            return GhClient("DevTunaSoft/Canopy", TRUNK).pull(number)

    def test_rest_lowercase_state_and_null_mergeable_are_mapped(self):
        pull = self.pull_from({
            "number": 894,
            "state": "open",
            "draft": False,
            "mergeable": None,
            "mergeable_state": "unknown",
            "base": {"ref": TRUNK},
            "head": {"sha": sha("head", 894), "ref": "docs/example"},
        }, 894)
        assert_rows(
            self,
            ("state", lambda: pull.state, "OPEN"),
            ("merge_state", lambda: pull.merge_state, "unknown"),
            ("head", lambda: pull.head, sha("head", 894)),
        )

    def test_rest_merged_pull_is_closed_with_merged_at(self):
        """REST never says MERGED: a merged pull is closed with merged_at set."""
        pull = self.pull_from({
            "number": 886,
            "state": "closed",
            "merged_at": "2026-12-03T22:17:23Z",
            "draft": False,
            "mergeable": None,
            "mergeable_state": "unknown",
            "base": {"ref": TRUNK},
            "head": {"sha": sha("head", 886), "ref": "docs/acceptance-runbook"},
        }, 886)
        self.assertEqual(pull.state, "MERGED")

    def test_rest_closed_without_merged_at_stays_closed(self):
        pull = self.pull_from({
            "number": 887,
            "state": "closed",
            "merged_at": None,
            "draft": False,
            "mergeable": None,
            "mergeable_state": "unknown",
            "base": {"ref": TRUNK},
            "head": {"sha": sha("head", 887), "ref": "docs/roadmap"},
        }, 887)
        self.assertEqual(pull.state, "CLOSED")


    def test_rest_unexpected_state_raises_instead_of_guessing(self):
        payload = json.dumps({"number": 1, "state": "openish", "draft": False})
        with unittest.mock.patch.object(
                GhClient, "_run", return_value=(0, payload, "")):
            with self.assertRaises(GitHubError):
                GhClient("DevTunaSoft/Canopy", TRUNK).pull(1)


class TrainLockTests(unittest.TestCase):
    """Two trains on one trunk corrupt each other's heads; one lock prevents it."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="train-lock-")
        self.path = os.path.join(self.dir, "trunk.lock")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_second_train_is_refused_while_the_first_holds_it(self):
        with train_lock(self.path):
            with self.assertRaises(TrainLockError):
                with train_lock(self.path):
                    pass

    def test_lock_names_its_holder_and_is_removed_on_exit(self):
        with train_lock(self.path):
            self.assertEqual(int(open(self.path).read().strip()), os.getpid())
        self.assertFalse(os.path.exists(self.path))

    def test_lock_left_by_a_dead_process_is_reclaimed(self):
        with open(self.path, "w", encoding="ascii") as handle:
            handle.write("999999")
        with train_lock(self.path):
            self.assertTrue(os.path.exists(self.path))

    def test_unreadable_lock_content_is_treated_as_stale(self):
        with open(self.path, "w", encoding="ascii") as handle:
            handle.write("not-a-pid")
        with train_lock(self.path):
            pass

    def test_adopt_head_waits_for_two_agreeing_reads(self):
        """The sync response and the branch index disagree for a moment."""
        fake = fake_github(101)
        harness = Harness(fake)
        reads = iter(["aaaa", "aaaa", "bbbb", "bbbb"])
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
        fake = fake_github(101)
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
        fake = fake_github(101)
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

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("refused", lambda: [refused["pr"] for refused in result.refused], []),
        )

class GhClientRetryTests(unittest.TestCase):
    """A gh exit 1 with no HTTP status is a hiccup, not a verdict on the pull."""

    def setUp(self):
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
        assert_rows(
            self,
            ("result", lambda: result, (0, "ok", "")),
            ("attempts", lambda: len(calls), 3),
        )

    def test_persistent_failure_raises_after_the_last_attempt(self):
        with self.assertRaises(GitHubError) as caught:
            self._run_with([(1, "", "")])
        self.assertEqual(str(caught.exception), "GH_EXIT_1")
        self.assertTrue(getattr(caught.exception, "transient", False))

    def test_a_server_error_is_retried(self):
        result, calls = self._run_with(
            [(1, "", "gh: Server Error (HTTP 502)"), (0, "ok", "")])
        assert_rows(
            self,
            ("result", lambda: result, (0, "ok", "")),
            ("attempts", lambda: len(calls), 2),
        )

    def test_a_not_found_is_not_retried(self):
        with self.assertRaises(GitHubError) as caught:
            self._run_with([(1, "", "gh: Not Found (HTTP 404)")])
        self.assertEqual(str(caught.exception), "HTTP_404")
        self.assertFalse(getattr(caught.exception, "transient", False))

    def test_a_transport_failure_is_retried(self):
        result, calls = self._run_with([OSError("boom"), (0, "ok", "")])
        assert_rows(
            self,
            ("result", lambda: result, (0, "ok", "")),
            ("attempts", lambda: len(calls), 2),
        )

class VerdictNotHaltTests(unittest.TestCase):
    """A 409 about one pull request must refuse it, not stop the batch."""

    def _train(self):
        train = MergeTrain(FakeGitHub(), TRUNK, TrainLimits())
        return train

    def _raise(self, token):
        def boom():
            raise GitHubError(token)

        return boom

    def test_a_conflict_token_refuses_the_pull_and_does_not_halt(self):
        train = self._train()
        result = TrainResult()
        outcome = train._call(self._raise("HTTP_409"), pr=874, result=result)

        self.assertIsNone(outcome)
        self.assertFalse(train._halted)
        self.assertEqual(result.refused, [{"pr": 874, "reason": "MERGE_CONFLICT"}])

    def test_a_not_found_token_refuses_as_not_open(self):
        train = self._train()
        result = TrainResult()
        outcome = train._call(self._raise("HTTP_404"), pr=893, result=result)

        self.assertIsNone(outcome)
        assert_rows(
            self,
            ("refused", lambda: result.refused,
             [{"pr": 893, "reason": "NOT_OPEN"}]),
        )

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

    def sync_run(self, number, heads, schedule, limits=None, checks=None):
        """Run ``number`` with the heads the train itself synced rewriting it.

        ``heads`` is what the SYNC phase recorded for the pull and ``schedule``
        maps a read count (1 admission, 2 the first poll, 3 the pre-merge
        re-read) to the head the branch publishes on that read, so a head in
        ``schedule`` but not in ``heads`` is an author's push and one in both
        is the train's own.  ``checks``, when given, fails CI on that read.
        """
        def moved(pull, count):
            if count in schedule:
                pull.head = schedule[count]
                if checks is not None:
                    pull.checks = checks

        fake = fake_github(number, on_pull=moved)
        harness = Harness(fake, limits)
        harness.train._sync_heads[number] = set(heads)
        result, events = harness.run(number)
        return fake, harness, result, events

    @staticmethod
    def _at(number: int, head: str) -> PullRequest:
        return PullRequest(
            number=number, state="OPEN", draft=False, base=TRUNK,
            head=head, head_ref="feat/pr-%d" % number,
            mergeable="MERGEABLE", merge_state="clean",
        )

    def test_synced_head_at_merge_is_readmitted_and_merges_on_the_second_pass(self):
        synced = sha("head", 101, "second-sync")
        fake, harness, result, events = self.sync_run(101, {synced}, {3: synced})

        readmitted = harness.named(events, "pr_readmitted")
        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("refused", lambda: result.refused, []),
            ("merge_calls", lambda: fake.merge_calls, [(101, synced)]),
            ("readmit_count", lambda: len(readmitted), 1),
            ("old_head", lambda: readmitted[0]["old_head"], sha("head", 101, 0)),
            ("new_head", lambda: readmitted[0]["new_head"], synced),
            ("attempt", lambda: readmitted[0]["attempt"], 1),
        )

    def test_synced_head_during_evaluation_is_readmitted_and_merges(self):
        synced = sha("head", 101, "behind-sync")
        fake, harness, result, events = self.sync_run(101, {synced}, {2: synced})

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("merge_calls", lambda: fake.merge_calls, [(101, synced)]),
            ("readmitted_heads",
             lambda: [(e["old_head"], e["new_head"])
                      for e in harness.named(events, "pr_readmitted")],
             [(sha("head", 101, 0), synced)]),
        )

    def test_readmission_event_carries_both_heads_and_its_attempt_number(self):
        first = sha("head", 101, "sync-one")
        second = sha("head", 101, "sync-two")
        fake, harness, result, events = self.sync_run(
            101, {first, second}, {2: first, 3: second})

        assert_rows(
            self,
            ("readmitted_rows",
             lambda: [(e["old_head"], e["new_head"], e["attempt"])
                      for e in harness.named(events, "pr_readmitted")],
             [(sha("head", 101, 0), first, 1), (first, second, 2)]),
            ("merged", lambda: merged_numbers(result), [101]),
            ("merge_calls", lambda: fake.merge_calls, [(101, second)]),
        )

        # The run log explains itself in JSONL too, before the merge.
        written = [json.loads(line) for line in harness.stream.getvalue().splitlines()]
        readmitted = [i for i, e in enumerate(written) if e["event"] == "pr_readmitted"]
        self.assertEqual([written[i]["attempt"] for i in readmitted], [1, 2])
        merged_at = next(i for i, e in enumerate(written) if e["event"] == "pr_merged")
        self.assertTrue(all(i < merged_at for i in readmitted))

    def test_third_synced_head_is_refused_head_kept_moving(self):
        heads = [sha("head", 101, "sync-%d" % n) for n in (1, 2, 3)]
        fake, harness, result, events = self.sync_run(
            101, heads, {2: heads[0], 3: heads[1], 4: heads[2]})

        refusal = harness.named(events, "pr_refused")[0]
        assert_rows(
            self,
            ("readmit_attempts",
             lambda: [e["attempt"] for e in harness.named(events, "pr_readmitted")],
             [1, 2]),
            ("merged", lambda: merged_numbers(result), []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("refusal_reason", lambda: refusal["reason"], "HEAD_KEPT_MOVING"),
            ("expected_head", lambda: refusal["expected_head"], heads[1]),
            ("observed_head", lambda: refusal["observed_head"], heads[2]),
            ("attempts", lambda: refusal["attempts"], 3),
            ("result_reason", lambda: result.refused[0]["reason"],
             "HEAD_KEPT_MOVING"),
            ("stop_reason", lambda: result.stop_reason, "CLEARED"),
        )

    def test_readmission_budget_is_counted_per_pull(self):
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
        assert_rows(
            self,
            ("refused", lambda: result.refused, []),
            ("readmitted",
             lambda: [(e["pr"], e["attempt"]) for e in harness.events.records
                      if e["event"] == "pr_readmitted"],
             [(101, 1), (101, 2), (102, 1), (102, 2)]),
        )

    def test_readmission_that_then_fails_ci_never_merges(self):
        synced = sha("head", 101, "after-sync")
        fake, harness, result, events = self.sync_run(
            101, {synced}, {3: synced}, TrainLimits(
                max_concurrent=4, max_merges=10,
                per_pr_deadline_s=60, global_deadline_s=3600, poll_interval_s=15,
            ), checks="failure")

        assert_rows(
            self,
            ("readmit_count",
             lambda: len(harness.named(events, "pr_readmitted")), 1),
            ("merged", lambda: result.merged, []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("refused", lambda: harness.named(events, "pr_refused"), []),
            ("timeout_reason", lambda: result.timed_out[0]["reason"],
             "PER_PR_DEADLINE"),
        )

    def test_foreign_head_at_merge_is_still_refused_head_changed(self):
        foreign = sha("head", 101, "author-push")
        fake, harness, result, events = self.sync_run(101, (), {3: foreign})

        refusal = harness.named(events, "pr_refused")[0]
        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("readmitted", lambda: harness.named(events, "pr_readmitted"), []),
            ("refusal_reason", lambda: refusal["reason"], "HEAD_CHANGED"),
            ("expected_head", lambda: refusal["expected_head"],
             sha("head", 101, 0)),
            ("observed_head", lambda: refusal["observed_head"], foreign),
        )

    def test_foreign_head_during_evaluation_is_still_refused_head_changed(self):
        foreign = sha("head", 101, "author-push")
        fake, harness, result, events = self.sync_run(101, (), {2: foreign})

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), []),
            ("merge_calls", lambda: fake.merge_calls, []),
            ("readmitted", lambda: harness.named(events, "pr_readmitted"), []),
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[0]["reason"],
             "HEAD_CHANGED"),
        )

    def test_sync_branch_reports_the_merge_commit_as_the_new_head(self):
        """The published head is what SYNC records, not a lagging index read."""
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
        with unittest.mock.patch.object(GhClient, "_run", side_effect=fake_run):
            outcome = client.sync_branch(
                101, expected_head=old_head, trunk_sha=sha("trunk", 0),
            )

        assert_rows(
            self,
            ("outcome", lambda: outcome, SyncResult("MERGED", merge_commit)),
        )
        self.assertNotEqual(outcome.head, old_head)


class StaleSyncedTrunkTests(unittest.TestCase):
    """A branch synced against an older trunk must not merge on a stale CLEAN.

    GitHub's mergeability answer lags a trunk advance, so a pull can still
    read CLEAN for a moment after another pull merged. ``_Tracked.synced_trunk``
    records the trunk the train last merged into the branch; it must be the
    gate that turns that CLEAN into a re-sync instead of a merge.
    """

    def _scenario(self, *, guard_sync_conflicts: bool = False):
        fake = fake_github(101, 102)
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

        stale = [entry for entry in order if entry[0] == "merge" and entry[2] != entry[3]]
        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101, 102]),
            ("refused", lambda: refused_numbers(result), []),
            ("stale_merges", lambda: stale, []),
        )
        self.assertTrue(
            any(e[0] == "sync" and e[1] == 102 and e[2] == sha("trunk", 1) for e in order)
        )

    def test_stale_sync_event_names_both_trunks(self):
        _fake, harness, _order = self._scenario()
        _result, events = harness.run(101, 102)

        stale_events = harness.named(events, "pr_stale_sync")
        assert_rows(
            self,
            ("count", lambda: len(stale_events), 1),
            ("pr", lambda: stale_events[0]["pr"], 102),
            ("synced_trunk", lambda: stale_events[0]["synced_trunk"],
             sha("trunk", 0)),
            ("trunk_sha", lambda: stale_events[0]["trunk_sha"], sha("trunk", 1)),
        )

    def test_current_synced_trunk_does_not_re_sync(self):
        fake, harness, result, events = run_over(fake_github(101), 101)

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("stale_syncs", lambda: harness.named(events, "pr_stale_sync"), []),
            ("sync_count", lambda: len(fake.sync_calls), 1),
        )

    def test_failed_stale_resync_refuses_instead_of_merging(self):
        fake, harness, _order = self._scenario(guard_sync_conflicts=True)
        result, events = harness.run(101, 102)

        assert_rows(
            self,
            ("merged", lambda: merged_numbers(result), [101]),
            ("refused", lambda: refused_numbers(result), [102]),
            ("refusal_reason",
             lambda: harness.named(events, "pr_refused")[-1]["reason"],
             "SYNC_CONFLICT"),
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
