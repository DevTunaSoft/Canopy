#!/usr/bin/env python3
"""Parallel-CI, serial-merge train for Canopy pull requests.

The integration branch takes one merge at a time: status checks are strict and
require the head to contain the current trunk tip. A serial shell loop pays a
full Qt evidence rebuild per pull request, so throughput is bounded by build
time rather than by reviewable supply. This tool keeps every admitted branch's
CI in flight at once and spends the serial part only on the merge itself.

Each admitted pull request goes through three phases:

``SYNC``
    Merge the current trunk into the branch (never force-push; the only write
    is a server-side merge commit on the branch). Up-to-date branches are
    left byte-identical.
``EVALUATE``
    Poll the pull request until GitHub reports ``clean`` (mergeable and every
    required check green at the head we synced), or until a bound expires.
``MERGE``
    Re-read the head immediately before merging and merge only when it is
    still the exact SHA that CI evaluated. A merge moves the trunk, so every
    other branch is re-checked; branches that are now ``BEHIND`` go back
    through ``SYNC`` and a fresh CI run.

Refusals (checked before any write, so a refused branch is never touched):

``DRAFT``             the pull request is a draft;
``WRONG_BASE``        its base is not the configured trunk;
``PROTECTED_ASSET``   its diff contains a pinned owner asset; the offending
                      path is reported;
``NOT_OPEN``          it is already closed or merged;
``MERGE_CONFLICT``    GitHub reports the branch conflicting with its base;
``SYNC_CONFLICT``     merging trunk into the branch conflicts;
``HEAD_CHANGED``      the head moved after it was evaluated (also enforced by
                      the merge API's ``sha`` parameter, which is atomic); a
                      head this run synced itself is re-admitted instead, but
``HEAD_KEPT_MOVING``  it moved to a head this run created more than
                      ``MAX_READMISSIONS`` times, so it is spinning.

The train stops instead of merging anything further at the first of:

* ``MERGE_CAP`` -- the configured maximum number of merges was reached;
* ``GLOBAL_DEADLINE`` -- the whole run's wall-clock budget expired;
* ``CLEARED`` -- no pull request remains that could still become clean (all
  merged, refused, timed out or skipped);
* ``POLL_BUDGET`` -- the poll-round budget was exhausted without progress;
* ``DRY_RUN`` -- plan mode completed without a write;
* ``AMBIGUOUS_STATE`` / ``MERGE_UNCONFIRMED`` / ``CLIENT_ERROR`` -- GitHub
  returned a state this tool does not recognise, a merge was not confirmed at
  the expected head, or a client call failed. These halt the run rather than
  guess.

Every transition is one JSON object per line (see :class:`EventLog`), and a
human summary is printed at the end. The tool holds no credentials and makes
no network call of its own: :class:`GhClient` shells out to an authenticated
``gh``, and tests inject a fake client instead.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Protocol, Sequence

SCHEMA = 1

MAX_PULLS = 200
MAX_CONCURRENT_CEILING = 16
MAX_MERGES_CEILING = 200
MAX_POLL_ROUNDS_CEILING = 100_000

SHA40 = re.compile(r"[0-9a-f]{40}\Z")
MAX_PATH_CHARS = 4096

#: Mirrors ``tools/protected_asset_guard.PROTECTED_FILES``. The test suite
#: asserts set equality against that module, so drifting away fails closed.
PROTECTED_ASSET_PATHS: tuple[str, ...] = (
    "prototype/classic/DockTile.qml",
    "prototype/classic/Theme.qml",
    "prototype/classic/assets/approved/wallpaper/"
    "Canopy_Classic_Master_Wallpaper_1920x1080.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Browser.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Calendar.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Files.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Mail.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Music.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Photos.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Settings.png",
    "prototype/classic/assets/owner_icons_20261126/icons/Terminal.png",
    "prototype/classic/assets/wallpapers/"
    "Canopy_Classic_Master_Wallpaper_1920x1080.png",
)

#: Mirrors ``tools/protected_asset_guard.EXTRA_SCAN_DIRECTORIES``: an added or
#: substituted member inside any of these directories is a protected change.
PROTECTED_ASSET_DIRECTORIES: tuple[str, ...] = (
    "prototype/classic/assets/approved/wallpaper",
    "prototype/classic/assets/wallpapers",
    "prototype/classic/assets/owner_icons_20261126/icons",
)

PR_STATES = frozenset({"OPEN", "CLOSED", "MERGED"})
CLEAN = "clean"
BEHIND = "behind"
DIRTY = "dirty"
WAITING_STATES = frozenset({"blocked", "unstable", "draft", "unknown"})

#: How many times one pull may be re-admitted at a head this run created after
#: it synced the branch. A third move means the branch is thrashing (its author
#: or another writer keeps pushing), so the train refuses it instead of looping.
MAX_READMISSIONS = 2

REFUSAL_REASONS = frozenset({
    "DRAFT",
    "WRONG_BASE",
    "PROTECTED_ASSET",
    "NOT_OPEN",
    "MERGE_CONFLICT",
    "SYNC_CONFLICT",
    "HEAD_CHANGED",
    "HEAD_KEPT_MOVING",
})

STOP_REASONS = frozenset({
    "CLEARED",
    "MERGE_CAP",
    "GLOBAL_DEADLINE",
    "POLL_BUDGET",
    "DRY_RUN",
    "AMBIGUOUS_STATE",
    "MERGE_UNCONFIRMED",
    "CLIENT_ERROR",
})


class MergeTrainError(RuntimeError):
    """A caller-facing failure with a fixed, non-echoing message token."""


class TrainConfigError(ValueError):
    """Invalid or unbounded configuration; raised before any client call."""


class GitHubError(RuntimeError):
    """A client call failed or returned a shape this tool will not guess at."""


# --------------------------------------------------------------------------
# Values exchanged with a client
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class PullRequest:
    """The bounded subset of a pull request this train reasons about."""

    number: int
    state: str
    draft: bool
    base: str
    head: str
    head_ref: str
    mergeable: str
    merge_state: str


@dataclass(frozen=True)
class SyncResult:
    """Outcome of merging trunk into a branch.

    ``kind`` is one of ``MERGED`` (new merge commit on the branch),
    ``UP_TO_DATE`` (nothing to do), ``CONFLICT`` (trunk does not merge
    cleanly) or ``STALE`` (head moved before the write; nothing was written).
    """

    kind: str
    head: str


@dataclass(frozen=True)
class MergeResult:
    """Outcome of a merge attempt. ``reason`` is ``MERGED``, ``HEAD_CHANGED``,
    ``NOT_CLEAN`` or ``CONFLICT``."""

    ok: bool
    reason: str
    merge_commit: str = ""


class GitHubClient(Protocol):
    """Five capabilities; the train performs no I/O of its own."""

    def trunk_head(self) -> str: ...

    def pull(self, number: int) -> PullRequest: ...

    def changed_paths(self, number: int) -> tuple[str, ...]: ...

    def sync_branch(self, number: int, *, expected_head: str, trunk_sha: str) -> SyncResult: ...

    def merge(self, number: int, *, expected_head: str) -> MergeResult: ...


# --------------------------------------------------------------------------
# Bounds
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class TrainLimits:
    """Hard bounds. Every field is validated before the train starts."""

    max_concurrent: int = 4
    per_pr_deadline_s: float = 3600.0
    global_deadline_s: float = 14400.0
    max_merges: int = 20
    poll_interval_s: float = 15.0
    max_poll_rounds: int = 5000
    confirm_seconds: float = 180.0

    def validate(self) -> None:
        if type(self.max_concurrent) is not int or not 1 <= self.max_concurrent <= MAX_CONCURRENT_CEILING:
            raise TrainConfigError("max_concurrent must be an int in [1, %d]" % MAX_CONCURRENT_CEILING)
        if type(self.max_merges) is not int or not 0 <= self.max_merges <= MAX_MERGES_CEILING:
            raise TrainConfigError("max_merges must be an int in [0, %d]" % MAX_MERGES_CEILING)
        for name, value in (
            ("per_pr_deadline_s", self.per_pr_deadline_s),
            ("global_deadline_s", self.global_deadline_s),
            ("poll_interval_s", self.poll_interval_s),
            ("confirm_seconds", self.confirm_seconds),
        ):
            if type(value) not in (int, float) or not 0 <= value <= 7 * 24 * 3600:
                raise TrainConfigError("%s must be a number of seconds in [0, 604800]" % name)
        if self.poll_interval_s <= 0:
            raise TrainConfigError("poll_interval_s must be positive")
        if self.per_pr_deadline_s <= 0:
            raise TrainConfigError("per_pr_deadline_s must be positive")
        if self.global_deadline_s <= 0:
            raise TrainConfigError("global_deadline_s must be positive")
        if type(self.max_poll_rounds) is not int or not 1 <= self.max_poll_rounds <= MAX_POLL_ROUNDS_CEILING:
            raise TrainConfigError("max_poll_rounds must be an int in [1, %d]" % MAX_POLL_ROUNDS_CEILING)

    def as_dict(self) -> dict:
        return {
            "max_concurrent": self.max_concurrent,
            "per_pr_deadline_s": self.per_pr_deadline_s,
            "global_deadline_s": self.global_deadline_s,
            "max_merges": self.max_merges,
            "poll_interval_s": self.poll_interval_s,
            "max_poll_rounds": self.max_poll_rounds,
            "confirm_seconds": self.confirm_seconds,
        }


@dataclass
class TrainResult:
    merged: list[dict] = field(default_factory=list)
    refused: list[dict] = field(default_factory=list)
    timed_out: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    stop_reason: str = ""
    events: list[dict] = field(default_factory=list)
    elapsed_s: float = 0.0

    @property
    def merges(self) -> int:
        return len(self.merged)


# --------------------------------------------------------------------------
# Event log
# --------------------------------------------------------------------------


class EventLog:
    """One JSON object per line. ``seq`` is dense and monotonic from 0."""

    def __init__(self, stream=None, wall_clock: Callable[[], str] | None = None) -> None:
        self._stream = stream
        self._wall_clock = wall_clock or _utc_now
        self._seq = 0
        self.records: list[dict] = []

    def emit(self, event: str, **fields) -> dict:
        record = {
            "schema": SCHEMA,
            "seq": self._seq,
            "ts": self._wall_clock(),
            "event": event,
        }
        record.update(fields)
        self._seq += 1
        self.records.append(record)
        if self._stream is not None:
            self._stream.write(json.dumps(record, sort_keys=True) + "\n")
            self._stream.flush()
        return record


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# Protected assets
# --------------------------------------------------------------------------


def protected_asset_hit(paths: Iterable[str]) -> str | None:
    """Return the first protected path in *paths*, or ``None``.

    Exact pins and every member of the three pinned asset directories count:
    the guard fails closed on unexpected members there, so a new file under
    those directories is a protected change even if its name is new.
    """
    for path in sorted(paths):
        if path in PROTECTED_ASSET_PATHS:
            return path
        for directory in PROTECTED_ASSET_DIRECTORIES:
            if path.startswith(directory + "/"):
                return path
    return None


# --------------------------------------------------------------------------
# The train
# --------------------------------------------------------------------------


@dataclass
class _Tracked:
    number: int
    seq: int
    head: str
    head_ref: str
    admitted_at: float
    synced_trunk: str
    syncs: int = 0
    readmits: int = 0
    ready: bool = False
    phase: str = "SYNC"


class _Stop(Exception):
    """Internal non-local exit carrying a fixed stop reason."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class MergeTrain:
    """Runs the bounded loop. All effects go through *client*."""

    def __init__(
        self,
        client: GitHubClient,
        trunk: str,
        limits: TrainLimits,
        *,
        events: EventLog | None = None,
        dry_run: bool = False,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if (
            type(trunk) is not str
            or not trunk
            or trunk != trunk.strip()
            or any(char.isspace() for char in trunk)
            or trunk.startswith("-")
            or ".." in trunk
        ):
            raise TrainConfigError("trunk must be a plain branch name")
        limits.validate()
        self._client = client
        self._trunk = trunk
        self._limits = limits
        self._events = events if events is not None else EventLog()
        self._dry_run = dry_run
        self._clock = clock
        self._sleep = sleep
        self._halted = False
        self._sync_heads: dict[int, set[str]] = {}
        self._halt_reason = ""
        self._trunk_sha = ""

    # -- public ------------------------------------------------------------

    def run(self, numbers: Sequence[int]) -> TrainResult:
        pulls = validate_pull_numbers(numbers)
        self._events.records.clear()
        if self._dry_run:
            return self._plan(pulls)

        started = self._clock()
        result = TrainResult()
        self._events.emit(
            "run_start",
            trunk=self._trunk,
            pulls=list(pulls),
            dry_run=False,
            limits=self._limits.as_dict(),
        )
        self._trunk_sha = self._read_trunk()
        if self._halted:
            for number in pulls:
                self._skip(result, number, self._halt_reason)
            return self._finish(result, started)

        active: dict[int, _Tracked] = {}
        queue = list(pulls)
        seq = 0
        rounds = 0
        try:
            while True:
                if self._halted:
                    raise _Stop(self._halt_reason)
                now = self._clock()
                if result.merges >= self._limits.max_merges:
                    if queue or active:
                        raise _Stop("MERGE_CAP")
                    raise _Stop("CLEARED")
                if now - started >= self._limits.global_deadline_s:
                    for tracked in list(active.values()):
                        self._timeout(result, tracked, "GLOBAL_DEADLINE", now)
                    active.clear()
                    raise _Stop("GLOBAL_DEADLINE")

                for number, tracked in list(active.items()):
                    if now - tracked.admitted_at >= self._limits.per_pr_deadline_s:
                        self._timeout(result, tracked, "PER_PR_DEADLINE", now)
                        del active[number]

                # Admit at most ``max_concurrent`` branches, so at most that
                # many CI runs are ever in flight from this train.
                while queue and len(active) < self._limits.max_concurrent:
                    if self._clock() - started >= self._limits.global_deadline_s:
                        break
                    number = queue.pop(0)
                    seq += 1
                    tracked = self._admit(result, number, seq)
                    if self._halted:
                        self._skip(result, number, self._halt_reason)
                        raise _Stop(self._halt_reason)
                    if tracked is not None:
                        active[tracked.number] = tracked

                if not active:
                    if queue:
                        rounds += 1
                        if rounds > self._limits.max_poll_rounds:
                            raise _Stop("POLL_BUDGET")
                        continue
                    raise _Stop("CLEARED")

                rounds += 1
                if rounds > self._limits.max_poll_rounds:
                    raise _Stop("POLL_BUDGET")

                progressed = self._poll_once(result, active)
                if self._halted:
                    raise _Stop(self._halt_reason)

                merged_number = self._merge_one(result, active)
                if self._halted:
                    raise _Stop(self._halt_reason)
                if merged_number is None:
                    if not progressed:
                        self._idle(started, active)
                    continue

                self._recheck_after_merge(result, active)
                if self._halted:
                    raise _Stop(self._halt_reason)
        except _Stop as stop:
            reason = stop.reason
            for number in list(queue) + [t.number for t in active.values()]:
                if result.merges >= self._limits.max_merges and reason == "MERGE_CAP":
                    self._skip(result, number, "MERGE_CAP")
                else:
                    self._skip(result, number, reason)
            return self._finish(result, started, reason)

    # -- orchestration -----------------------------------------------------

    def _poll_once(self, result: TrainResult, active: dict[int, _Tracked]) -> bool:
        progressed = False
        behind: list[int] = []
        for number, tracked in list(active.items()):
            pull = self._read(number)
            if pull is None:
                return progressed
            if pull.state == "MERGED":
                self._skip(result, number, "ALREADY_MERGED")
                del active[number]
                progressed = True
                continue
            if pull.state != "OPEN":
                self._refuse(result, number, "NOT_OPEN", state=pull.state)
                del active[number]
                continue
            if pull.head != tracked.head:
                if self._readmit(result, tracked, pull):
                    if tracked.phase == "FAILED":
                        del active[number]
                        continue
                else:
                    self._refuse(
                        result, number, "HEAD_CHANGED",
                        expected_head=tracked.head, observed_head=pull.head,
                    )
                    del active[number]
                    continue

            if pull.merge_state == CLEAN:
                if not tracked.ready:
                    tracked.ready = True
                    self._events.emit("pr_ready", pr=number, head=tracked.head)
                continue
            if tracked.ready:
                tracked.ready = False
                self._events.emit("pr_not_ready", pr=number, head=tracked.head, state=pull.merge_state)
            if pull.merge_state == BEHIND:
                behind.append(number)
            elif pull.merge_state == DIRTY:
                self._refuse(result, number, "MERGE_CONFLICT")
                del active[number]
            elif pull.merge_state in WAITING_STATES:
                continue
            else:
                self._halt("AMBIGUOUS_STATE", pr=number, state=pull.merge_state)
                return progressed

        # A branch that is BEHIND after some other merge goes straight back to
        # SYNC inside the same slot; its per-PR deadline is not reset.
        for number in behind:
            tracked = active.get(number)
            if tracked is None:
                continue
            self._events.emit("pr_behind", pr=number, head=tracked.head, trunk_sha=self._trunk_sha)
            self._sync(result, tracked)
            if self._halted:
                return progressed
            if tracked.phase == "FAILED":
                del active[number]
            progressed = True
        return progressed

    def _merge_one(self, result: TrainResult, active: dict[int, _Tracked]) -> int | None:
        ready = sorted(
            (t for t in active.values() if t.ready),
            key=lambda t: t.seq,
        )
        if not ready:
            return None
        tracked = ready[0]
        if result.merges >= self._limits.max_merges:
            return None

        # Re-read immediately before merging; the merge call also carries the
        # expected SHA, so GitHub refuses atomically if it moved again.
        pull = self._read(tracked.number)
        if pull is None:
            return None
        if pull.state == "OPEN" and pull.head != tracked.head:
            if self._readmit(result, tracked, pull):
                if tracked.phase == "FAILED":
                    del active[tracked.number]
                return None
        if pull.state != "OPEN" or pull.head != tracked.head:
            self._refuse(
                result, tracked.number, "HEAD_CHANGED",
                expected_head=tracked.head, observed_head=pull.head,
            )
            del active[tracked.number]
            return None
        # The branch contains the trunk as of its last sync. If this train has
        # merged something since then, the pull is behind that merge even
        # while GitHub still answers CLEAN from its cached mergeability; a
        # merge now would land a branch that predates the previous one, which
        # is exactly the ordering the train exists to guarantee. Re-sync
        # against the trunk this train knows about instead of merging.
        if tracked.synced_trunk != self._trunk_sha:
            self._events.emit(
                "pr_stale_sync",
                pr=tracked.number,
                synced_trunk=tracked.synced_trunk,
                trunk_sha=self._trunk_sha,
            )
            self._sync(result, tracked)
            if tracked.phase == "FAILED":
                del active[tracked.number]
            return None
        if pull.merge_state != CLEAN:
            tracked.ready = False
            self._events.emit(
                "pr_not_ready", pr=tracked.number, head=tracked.head, state=pull.merge_state,
            )
            return None

        self._events.emit(
            "merge_attempt",
            pr=tracked.number, expected_head=tracked.head, observed_head=pull.head,
        )
        outcome = self._call(
            lambda: self._client.merge(tracked.number, expected_head=tracked.head),
            pr=tracked.number,
            result=result,
        )
        if outcome is None:
            return None
        if not outcome.ok:
            if outcome.reason == "HEAD_CHANGED":
                self._refuse(
                    result, tracked.number, "HEAD_CHANGED",
                    expected_head=tracked.head, observed_head=pull.head,
                )
                del active[tracked.number]
            elif outcome.reason == "NOT_CLEAN":
                tracked.ready = False
                self._events.emit(
                    "pr_not_ready", pr=tracked.number, head=tracked.head, state=pull.merge_state,
                )
            elif outcome.reason == "CONFLICT":
                self._refuse(result, tracked.number, "MERGE_CONFLICT")
                del active[tracked.number]
            else:
                self._halt("AMBIGUOUS_STATE", pr=tracked.number, merge_reason=outcome.reason)
            return None

        confirmed = self._await_merge(tracked.number, tracked.head)
        if confirmed is None:
            return None
        if confirmed.state != "MERGED" or confirmed.head != tracked.head:
            self._halt("MERGE_UNCONFIRMED", pr=tracked.number, expected_head=tracked.head)
            return None
        new_trunk = self._await_trunk(tracked.number)
        if self._halted:
            return None
        if new_trunk == self._trunk_sha:
            self._halt("MERGE_UNCONFIRMED", pr=tracked.number, trunk_sha=new_trunk)
            return None

        self._trunk_sha = new_trunk
        del active[tracked.number]
        result.merged.append({
            "pr": tracked.number,
            "head": tracked.head,
            "merge_commit": outcome.merge_commit,
            "trunk_sha": new_trunk,
        })
        self._events.emit(
            "pr_merged",
            pr=tracked.number,
            head=tracked.head,
            merge_commit=outcome.merge_commit,
            trunk_sha=new_trunk,
            merges=len(result.merged),
        )
        return tracked.number

    def _recheck_after_merge(self, result: TrainResult, active: dict[int, _Tracked]) -> None:
        """A merge moved the trunk: every other branch must be re-read."""
        self._events.emit("trunk_advanced", trunk_sha=self._trunk_sha, remaining=sorted(active))
        for number, tracked in list(active.items()):
            pull = self._read(number)
            if pull is None:
                return
            if pull.state != "OPEN":
                self._refuse(result, number, "NOT_OPEN", state=pull.state)
                del active[number]
                continue
            if pull.head != tracked.head:
                if self._readmit(result, tracked, pull):
                    if tracked.phase == "FAILED":
                        del active[number]
                        continue
                else:
                    self._refuse(
                        result, number, "HEAD_CHANGED",
                        expected_head=tracked.head, observed_head=pull.head,
                    )
                    del active[number]
                    continue
            if pull.merge_state != BEHIND:
                continue
            self._events.emit("pr_behind", pr=number, head=tracked.head, trunk_sha=self._trunk_sha)
            self._sync(result, tracked)
            if self._halted:
                return
            if tracked.phase == "FAILED":
                del active[number]

    # -- phases ------------------------------------------------------------

    def _admit(self, result: TrainResult, number: int, seq: int) -> _Tracked | None:
        pull = self._read(number)
        if pull is None:
            return None
        if pull.state != "OPEN":
            self._refuse(result, number, "NOT_OPEN", state=pull.state)
            return None
        if pull.draft:
            self._refuse(result, number, "DRAFT")
            return None
        if pull.base != self._trunk:
            self._refuse(result, number, "WRONG_BASE", base=pull.base)
            return None

        paths = self._call(lambda: self._client.changed_paths(number), pr=number)
        if paths is None:
            return None
        hit = protected_asset_hit(paths)
        if hit is not None:
            self._refuse(result, number, "PROTECTED_ASSET", file=hit)
            return None

        tracked = _Tracked(
            number=number,
            seq=seq,
            head=pull.head,
            head_ref=pull.head_ref,
            admitted_at=self._clock(),
            synced_trunk=self._trunk_sha,
        )
        self._sync(result, tracked)
        if self._halted or tracked.phase == "FAILED":
            return None
        return tracked

    def _sync(self, result: TrainResult, tracked: _Tracked) -> None:
        """Merge current trunk into the branch. Never forces anything."""
        before = tracked.head
        outcome = self._call(
            lambda: self._client.sync_branch(
                tracked.number, expected_head=before, trunk_sha=self._trunk_sha,
            ),
            pr=tracked.number,
            result=result,
        )
        if outcome is None:
            tracked.phase = "FAILED"
            return
        if outcome.kind == "STALE":
            self._refuse(
                result, tracked.number, "HEAD_CHANGED",
                expected_head=before, observed_head=outcome.head,
            )
            tracked.phase = "FAILED"
            return
        if outcome.kind == "CONFLICT":
            self._refuse(result, tracked.number, "SYNC_CONFLICT")
            tracked.phase = "FAILED"
            return
        if outcome.kind == "UP_TO_DATE":
            if outcome.head != before:
                self._halt("AMBIGUOUS_STATE", pr=tracked.number, sync_kind=outcome.kind)
                tracked.phase = "FAILED"
                return
            tracked.synced_trunk = self._trunk_sha
            tracked.phase = "EVALUATE"
            tracked.ready = False
            self._events.emit(
                "pr_uptodate", pr=tracked.number, head=before, trunk_sha=self._trunk_sha,
            )
            return
        if outcome.kind != "MERGED":
            self._halt("AMBIGUOUS_STATE", pr=tracked.number, sync_kind=outcome.kind)
            tracked.phase = "FAILED"
            return
        if outcome.head == before:
            # GitHub reports a sync merge as merged with an unchanged head when
            # the branch already contains the trunk. That is up to date, not an
            # ambiguity: the live run halted every admitted branch on it.
            tracked.synced_trunk = self._trunk_sha
            tracked.phase = "EVALUATE"
            tracked.ready = False
            self._events.emit(
                "pr_uptodate", pr=tracked.number, head=before, trunk_sha=self._trunk_sha,
            )
            return
        # The merge API answers with the merge commit before the branch index
        # reflects it, so adopt the head the pull request actually reports now
        # rather than the head the sync call named. Otherwise the merge phase
        # compares against a head GitHub never published and refuses a branch
        # nobody touched.
        tracked.head = self._adopt_head(tracked.number, outcome.head)
        self._sync_heads.setdefault(tracked.number, set()).add(tracked.head)
        tracked.synced_trunk = self._trunk_sha
        tracked.syncs += 1
        tracked.phase = "EVALUATE"
        tracked.ready = False
        self._events.emit(
            "pr_synced",
            pr=tracked.number,
            from_head=before,
            to_head=outcome.head,
            trunk_sha=self._trunk_sha,
            attempt=tracked.syncs,
        )

    # -- dry run -----------------------------------------------------------

    def _plan(self, pulls: Sequence[int]) -> TrainResult:
        """Read-only plan: no branch update, no merge, no merge call."""
        started = self._clock()
        result = TrainResult()
        self._events.emit(
            "run_start",
            trunk=self._trunk,
            pulls=list(pulls),
            dry_run=True,
            limits=self._limits.as_dict(),
        )
        self._trunk_sha = self._read_trunk()
        if self._halted:
            return self._finish(result, started)
        for number in pulls:
            pull = self._read(number)
            if pull is None:
                break
            if pull.state != "OPEN":
                self._refuse(result, number, "NOT_OPEN", state=pull.state)
                continue
            if pull.draft:
                self._refuse(result, number, "DRAFT")
                continue
            if pull.base != self._trunk:
                self._refuse(result, number, "WRONG_BASE", base=pull.base)
                continue
            paths = self._call(lambda: self._client.changed_paths(number), pr=number)
            if paths is None:
                break
            hit = protected_asset_hit(paths)
            if hit is not None:
                self._refuse(result, number, "PROTECTED_ASSET", file=hit)
                continue
            if pull.merge_state == CLEAN:
                action = "WOULD_MERGE"
            elif pull.merge_state == BEHIND:
                action = "WOULD_SYNC"
            elif pull.merge_state in WAITING_STATES:
                action = "WOULD_WAIT"
            elif pull.merge_state == DIRTY:
                action = "WOULD_CONFLICT"
            else:
                self._halt("AMBIGUOUS_STATE", pr=number, state=pull.merge_state)
                break
            self._events.emit(
                "pr_planned",
                pr=number, action=action, head=pull.head, state=pull.merge_state,
            )
        return self._finish(result, started, "DRY_RUN")

    # -- plumbing ----------------------------------------------------------

    def _read_trunk(self) -> str:
        sha = self._call(self._client.trunk_head)
        if sha is None:
            return ""
        if type(sha) is not str or not SHA40.fullmatch(sha):
            self._halt("AMBIGUOUS_STATE", trunk=self._trunk)
            return ""
        return sha

    def _adopt_head(self, number: int, reported: str) -> str:
        """Wait for the branch index to publish the head the sync created.

        A sync merge answers with the commit it made before the branch index
        publishes it. Reading too early returns the pre-sync head; adopting that
        made the merge phase refuse every synced branch as HEAD_CHANGED. The
        reported head is authoritative, so this waits for the read to agree with
        it and falls back to it when the index never catches up.
        """
        for _ in range(12):
            pull = self._read(number)
            if pull is not None and pull.head == reported:
                return reported
            self._sleep(1.0)
        return reported

    def _await_merge(self, number: int, head: str) -> PullRequest | None:
        """Poll until the merge is visible.

        A successful merge call is not proof: GitHub answers before the branch
        index reflects it, so an immediate read still reports OPEN and the run
        halts as unconfirmed after a real merge. Poll within the confirmation
        budget instead, and give up only when the budget expires.
        """
        deadline = self._clock() + self._limits.confirm_seconds
        pull = None
        while True:
            pull = self._read(number)
            if pull is None:
                return None
            if pull.state == "MERGED" and pull.head == head:
                return pull
            if pull.state not in ("OPEN", "MERGED"):
                return pull
            if self._clock() >= deadline:
                return pull
            self._sleep(min(2.0, self._limits.poll_interval_s))

    def _await_trunk(self, number: int) -> str:
        """Poll until the trunk moves past the SHA recorded before the merge."""
        deadline = self._clock() + self._limits.confirm_seconds
        while True:
            sha = self._read_trunk()
            if self._halted:
                return ""
            if sha and sha != self._trunk_sha:
                return sha
            if self._clock() >= deadline:
                self._halt("MERGE_UNCONFIRMED", pr=number, trunk_sha=sha)
                return ""
            self._sleep(min(2.0, self._limits.poll_interval_s))

    def _read(self, number: int) -> PullRequest | None:
        pull = self._call(lambda: self._client.pull(number), pr=number)
        if pull is None:
            return None
        if (
            type(pull.number) is not int
            or pull.number != number
            or pull.state not in PR_STATES
            or type(pull.draft) is not bool
            or type(pull.base) is not str
            or not pull.base
            or type(pull.head) is not str
            or not SHA40.fullmatch(pull.head)
            or type(pull.head_ref) is not str
            or not pull.head_ref
            or type(pull.merge_state) is not str
            or not pull.merge_state
        ):
            self._halt("AMBIGUOUS_STATE", pr=number, detail="MALFORMED_PULL")
            return None
        return pull

    def _call(self, fn, pr: int | None = None, result=None):
        """Run a client call, separating a verdict about one pull from a failure.

        A 409 or a 405 from GitHub is a statement about the pull request -- it
        conflicts, or it may not be merged -- not a sign that the client is
        broken. Halting a batch on one is how eighteen queued pulls were lost.
        """
        try:
            return fn()
        except GitHubError as exc:
            verdict = VERDICT_TOKENS.get(str(exc))
            if verdict and pr is not None and result is not None:
                self._refuse(result, pr, verdict)
                return None
            self._halt("CLIENT_ERROR", pr=pr, detail=str(exc)[:120] or "GITHUB_ERROR")
        except (OSError, subprocess.SubprocessError):
            self._halt("CLIENT_ERROR", pr=pr, detail="TRANSPORT")
        except ValueError:
            self._halt("AMBIGUOUS_STATE", pr=pr, detail="MALFORMED_RESPONSE")
        return None

    def _readmit(self, result: TrainResult, tracked: _Tracked, pull: PullRequest) -> bool:
        """Decide what a moved head means: ours, or someone else's.

        A head this run created for *pull* is re-admitted at that head and
        evaluated again -- CI ran at it, so refusing it throws away a green
        branch for a move the train made itself. A head this run did not record
        for the pull is not ours: return ``False`` and let the caller refuse
        ``HEAD_CHANGED`` exactly as before.

        Re-admission is bounded: after ``MAX_READMISSIONS`` moves the pull is
        refused ``HEAD_KEPT_MOVING`` instead of spinning. Returns ``True``
        whenever the caller must not refuse ``HEAD_CHANGED`` -- which includes
        that budget refusal, signalled by ``tracked.phase == "FAILED"``.
        """
        if pull.head == tracked.head:
            return False
        if pull.head not in self._sync_heads.get(tracked.number, ()):
            return False
        tracked.readmits += 1
        if tracked.readmits > MAX_READMISSIONS:
            self._refuse(
                result, tracked.number, "HEAD_KEPT_MOVING",
                expected_head=tracked.head, observed_head=pull.head,
                attempts=tracked.readmits,
            )
            tracked.phase = "FAILED"
            return True
        self._events.emit(
            "pr_readmitted",
            pr=tracked.number,
            old_head=tracked.head,
            new_head=pull.head,
            attempt=tracked.readmits,
        )
        tracked.head = pull.head
        tracked.ready = False
        tracked.phase = "EVALUATE"
        return True

    def _refuse(self, result: TrainResult, number: int, reason: str, **fields) -> None:
        assert reason in REFUSAL_REASONS
        entry = {"pr": number, "reason": reason}
        entry.update(fields)
        result.refused.append(entry)
        self._events.emit("pr_refused", **entry)

    def _skip(self, result: TrainResult, number: int, reason: str) -> None:
        result.skipped.append({"pr": number, "reason": reason})
        self._events.emit("pr_skipped", pr=number, reason=reason)

    def _timeout(self, result: TrainResult, tracked: _Tracked, reason: str, now: float) -> None:
        entry = {
            "pr": tracked.number,
            "reason": reason,
            "phase": tracked.phase,
            "head": tracked.head,
            "waited_s": round(max(0.0, now - tracked.admitted_at), 3),
        }
        result.timed_out.append(entry)
        self._events.emit("pr_timeout", **entry)

    def _halt(self, reason: str, **fields) -> None:
        if self._halted:
            return
        self._halted = True
        self._halt_reason = reason
        self._events.emit("run_halted", reason=reason, **fields)

    def _idle(self, started: float, active: dict[int, _Tracked]) -> None:
        now = self._clock()
        remaining = self._limits.global_deadline_s - (now - started)
        nearest = remaining
        for tracked in active.values():
            nearest = min(nearest, self._limits.per_pr_deadline_s - (now - tracked.admitted_at))
        if nearest > 0:
            self._sleep(min(self._limits.poll_interval_s, nearest))

    def _finish(self, result: TrainResult, started: float, reason: str | None = None) -> TrainResult:
        if reason is None:
            reason = self._halt_reason if self._halted else "CLEARED"
        assert reason in STOP_REASONS
        result.stop_reason = reason
        result.elapsed_s = round(max(0.0, self._clock() - started), 3)
        self._events.emit(
            "run_stop", reason=reason, merges=len(result.merged), elapsed_s=result.elapsed_s,
        )
        self._events.emit(
            "run_summary",
            stop_reason=reason,
            merged=list(result.merged),
            refused=list(result.refused),
            timed_out=list(result.timed_out),
            skipped=list(result.skipped),
            merges=len(result.merged),
            events=len(self._events.records) + 1,
        )
        result.events = list(self._events.records)
        return result


def validate_pull_numbers(numbers: Sequence[int]) -> tuple[int, ...]:
    """Dedupe-free, bounded validation: duplicates are a caller error."""
    if not isinstance(numbers, (list, tuple)):
        raise TrainConfigError("pull numbers must be a list")
    if not numbers:
        raise TrainConfigError("at least one pull number is required")
    if len(numbers) > MAX_PULLS:
        raise TrainConfigError("at most %d pull numbers are accepted" % MAX_PULLS)
    seen: set[int] = set()
    for number in numbers:
        if type(number) is not int or not 1 <= number <= 10_000_000:
            raise TrainConfigError("pull numbers must be positive ints")
        if number in seen:
            raise TrainConfigError("duplicate pull number in input")
        seen.add(number)
    return tuple(numbers)


# --------------------------------------------------------------------------
# Human summary
# --------------------------------------------------------------------------


def format_report(result: TrainResult, trunk: str = "") -> str:
    lines = ["MERGE TRAIN  stop=%s  merges=%d  elapsed=%ss" % (
        result.stop_reason, len(result.merged), result.elapsed_s)]
    if trunk:
        lines.append("  trunk: %s" % trunk)
    lines.append("  merged (%d):" % len(result.merged))
    for row in result.merged:
        lines.append("    #%d @ %s merge=%s" % (row["pr"], row["head"][:12], row["merge_commit"][:12] or "-"))
    lines.append("  refused (%d):" % len(result.refused))
    for row in result.refused:
        detail = ""
        if row.get("file"):
            detail = ": " + row["file"]
        elif row.get("base"):
            detail = " (base " + row["base"] + ")"
        lines.append("    #%d %s%s" % (row["pr"], row["reason"], detail))
    lines.append("  timed out (%d):" % len(result.timed_out))
    for row in result.timed_out:
        lines.append("    #%d %s after %ss in %s" % (
            row["pr"], row["reason"], row.get("waited_s", "?"), row.get("phase", "?")))
    lines.append("  skipped (%d):" % len(result.skipped))
    for row in result.skipped:
        lines.append("    #%d %s" % (row["pr"], row["reason"]))
    lines.append("  events: %d" % len(result.events))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Live client: authenticated ``gh`` CLI, no credentials of its own
# --------------------------------------------------------------------------

MAX_FILE_PAGES = 10
PER_PAGE = 100
HTTP_STATUS = re.compile(r"\(HTTP (\d{3})\)")

#: A 4xx that is a statement about one pull request, not about the client.
VERDICT_TOKENS = {
    "HTTP_409": "MERGE_CONFLICT",
    "HTTP_405": "NOT_CLEAN",
    "HTTP_422": "CONFLICT",
    "HTTP_404": "NOT_OPEN",
}


class GhClient:
    """Thin, fail-closed wrapper over ``gh api`` for the five capabilities.

    Every response shape is checked here; anything unexpected raises
    :class:`GitHubError` so the train halts instead of guessing. Branch
    updates use the merge API (a merge commit on the branch), never a push,
    so nothing is ever force-updated.
    """

    def __init__(self, slug: str, trunk: str, *, gh: str = "gh", timeout: float = 120.0) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug or ""):
            raise TrainConfigError("repo slug must look like owner/name")
        if not trunk or not trunk.strip():
            raise TrainConfigError("trunk must be a non-empty branch name")
        self._slug = slug
        self._trunk = trunk
        self._gh = gh
        self._timeout = timeout

    # -- raw ---------------------------------------------------------------

    RETRY_ATTEMPTS = 3
    RETRY_BACKOFF_S = 0.5

    def _run(self, args: list[str]) -> tuple[int, str, str]:
        """Run one gh invocation, retrying the failures that are worth retrying.

        A single `gh` exit 1 with no HTTP status in its output is the CLI or the
        network hiccuping, not a verdict about the pull request. Halting a whole
        batch on it threw away sixteen queued pull requests in one night.
        """
        last: GitHubError | None = None
        for attempt in range(self.RETRY_ATTEMPTS):
            try:
                proc = subprocess.run(
                    [self._gh, *args],
                    capture_output=True,
                    text=True,
                    timeout=self._timeout,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                last = GitHubError("GH_TRANSPORT")
                last.transient = True
            else:
                if proc.returncode == 0:
                    return proc.returncode, proc.stdout, proc.stderr
                token = self._error_token(proc.returncode, proc.stderr)
                if not self._is_transient(token):
                    raise GitHubError(token)
                last = GitHubError(token)
                last.transient = True
            if attempt + 1 < self.RETRY_ATTEMPTS:
                time.sleep(self.RETRY_BACKOFF_S * (2 ** attempt))
        raise last if last else GitHubError("GH_TRANSPORT")

    @staticmethod
    def _is_transient(token: str) -> bool:
        if token in {"GH_TRANSPORT", "EMPTY_RESPONSE"}:
            return True
        if token.startswith("GH_EXIT_"):
            return True
        if token.startswith("HTTP_"):
            return token[5:6] == "5" or token[5:] in {"429", "408"}
        return False

    def _json(self, args: list[str], *, allow_empty: bool = False):
        code, out, err = self._run(args)
        if code != 0:
            raise GitHubError(self._error_token(code, err))
        text = out.strip()
        if not text:
            if allow_empty:
                return None
            raise GitHubError("EMPTY_RESPONSE")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise GitHubError("MALFORMED_JSON") from exc

    @staticmethod
    def _error_token(code: int, err: str) -> str:
        match = HTTP_STATUS.search(err)
        if match:
            return "HTTP_" + match.group(1)
        return "GH_EXIT_" + str(code)

    def _api(self, method: str, path: str, fields: dict | None = None) -> str:
        args = ["api", "--method", method, path, "-H", "Accept: application/vnd.github+json"]
        for key, value in (fields or {}).items():
            args += ["-f", "%s=%s" % (key, value)]
        code, out, err = self._run(args)
        if code != 0:
            raise GitHubError(self._error_token(code, err))
        return out

    # -- capabilities ------------------------------------------------------

    def trunk_head(self) -> str:
        data = self._json(["api", "repos/%s/git/ref/heads/%s" % (self._slug, self._trunk)])
        sha = data.get("object", {}).get("sha") if isinstance(data, dict) else None
        if type(sha) is not str or not SHA40.fullmatch(sha):
            raise GitHubError("MALFORMED_TRUNK_REF")
        return sha

    def pull(self, number: int) -> PullRequest:
        data = self._json(["api", "repos/%s/pulls/%d" % (self._slug, number)])
        if not isinstance(data, dict):
            raise GitHubError("MALFORMED_PULL")
        base = data.get("base") or {}
        head = data.get("head") or {}
        # REST returns "open"/"closed" and never "merged": a merged pull is
        # "closed" with a merged_at timestamp. GraphQL returns "MERGED".
        state = data.get("state")
        if type(state) is not str or state.upper() not in PR_STATES:
            raise GitHubError("MALFORMED_PULL")
        if state.upper() == "CLOSED" and data.get("merged_at"):
            state = "MERGED"
        merge_state = data.get("mergeable_state")
        if data.get("mergeable") is None:
            merge_state = "unknown"
        if type(merge_state) is not str or not merge_state:
            raise GitHubError("MALFORMED_PULL")
        return PullRequest(
            number=data.get("number"),
            state=state.upper(),
            draft=data.get("draft"),
            base=base.get("ref"),
            head=head.get("sha"),
            head_ref=head.get("ref"),
            mergeable=data.get("mergeable"),
            merge_state=merge_state,
        )

    def changed_paths(self, number: int) -> tuple[str, ...]:
        paths: list[str] = []
        for page in range(1, MAX_FILE_PAGES + 1):
            data = self._json([
                "api",
                "repos/%s/pulls/%d/files?per_page=%d&page=%d"
                % (self._slug, number, PER_PAGE, page),
            ])
            if not isinstance(data, list):
                raise GitHubError("MALFORMED_FILE_LIST")
            for item in data:
                if not isinstance(item, dict):
                    raise GitHubError("MALFORMED_FILE_LIST")
                for key in ("filename", "previous_filename"):
                    value = item.get(key)
                    if value is None:
                        continue
                    if type(value) is not str or not value or len(value) > MAX_PATH_CHARS:
                        raise GitHubError("MALFORMED_DIFF_PATH")
                    if "\x00" in value or "\\" in value:
                        raise GitHubError("MALFORMED_DIFF_PATH")
                    paths.append(value)
            if len(data) < PER_PAGE:
                break
            if page == MAX_FILE_PAGES:
                # A truncated diff could hide a protected asset; refuse to guess.
                raise GitHubError("FILE_LIST_TRUNCATED")
        return tuple(paths)

    def _head_ref(self, number: int) -> tuple[str, str]:
        pull = self.pull(number)
        if type(pull.head_ref) is not str or not pull.head_ref:
            raise GitHubError("MALFORMED_HEAD_REF")
        return pull.head, pull.head_ref

    def sync_branch(self, number: int, *, expected_head: str, trunk_sha: str) -> SyncResult:
        head, head_ref = self._head_ref(number)
        if head != expected_head:
            return SyncResult("STALE", head)
        args = [
            "api", "--method", "POST", "repos/%s/merges" % self._slug,
            "-f", "base=" + head_ref,
            "-f", "head=" + self._trunk,
            "-f", "commit_message=Merge %s into %s (merge train)" % (self._trunk, head_ref),
        ]
        code, out, err = self._run(args)
        if code != 0:
            token = self._error_token(code, err)
            if token == "HTTP_409":
                return SyncResult("CONFLICT", head)
            raise GitHubError(token)
        if not out.strip():
            return SyncResult("UP_TO_DATE", head)
        try:
            data = json.loads(out)
        except json.JSONDecodeError as exc:
            raise GitHubError("MALFORMED_MERGE_RESPONSE") from exc
        sha = data.get("sha") if isinstance(data, dict) else None
        if type(sha) is not str or not SHA40.fullmatch(sha):
            raise GitHubError("MALFORMED_MERGE_RESPONSE")
        # The merge API answers with the commit it created on the branch, and
        # that commit is the branch's new head even while the branch index
        # still reports the pre-merge head. Reading the pull here instead
        # returned the head the sync had just replaced, so the train recorded
        # a head the branch no longer had and then refused the real one.
        return SyncResult("MERGED", sha)

    def merge(self, number: int, *, expected_head: str) -> MergeResult:
        args = [
            "api", "--method", "PUT", "repos/%s/pulls/%d/merge" % (self._slug, number),
            "-f", "sha=" + expected_head,
            "-f", "merge_method=merge",
        ]
        code, out, err = self._run(args)
        if code != 0:
            token = self._error_token(code, err)
            if token == "HTTP_409":
                return MergeResult(False, "HEAD_CHANGED")
            if token == "HTTP_405":
                return MergeResult(False, "NOT_CLEAN")
            if token == "HTTP_422":
                return MergeResult(False, "CONFLICT")
            raise GitHubError(token)
        try:
            data = json.loads(out) if out.strip() else {}
        except json.JSONDecodeError as exc:
            raise GitHubError("MALFORMED_MERGE_RESPONSE") from exc
        if not isinstance(data, dict):
            raise GitHubError("MALFORMED_MERGE_RESPONSE")
        if data.get("merged") is not True:
            return MergeResult(False, "NOT_CLEAN")
        sha = data.get("sha")
        if type(sha) is not str or not SHA40.fullmatch(sha):
            raise GitHubError("MALFORMED_MERGE_RESPONSE")
        return MergeResult(True, "MERGED", sha)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Parallel-CI, serial-merge train for Canopy pull requests.",
    )
    parser.add_argument(
        "--trunk", required=True,
        help="integration branch every pull request must target (e.g. integration/canopy-plasma6-20261127)",
    )
    parser.add_argument("--prs", nargs="+", type=int, required=True, metavar="N",
                        help="pull request numbers, in preferred merge order")
    parser.add_argument("--repo-slug", default=None, metavar="OWNER/NAME",
                        help="GitHub repository; resolved with `gh repo view` when omitted")
    parser.add_argument("--max-concurrent", type=int, default=4,
                        help="branches with CI in flight at once (default 4)")
    parser.add_argument("--per-pr-deadline", type=float, default=3600.0, metavar="SECONDS",
                        help="wall-clock budget per pull request from admission (default 3600)")
    parser.add_argument("--global-deadline", type=float, default=14400.0, metavar="SECONDS",
                        help="wall-clock budget for the whole run (default 14400)")
    parser.add_argument("--max-merges", type=int, default=20,
                        help="hard cap on merges in one run (default 20)")
    parser.add_argument("--confirm-seconds", type=float, default=180.0, metavar="SECONDS",
                        help="budget for the merge to become visible before halting"),
    parser.add_argument("--poll-interval", type=float, default=15.0, metavar="SECONDS",
                        help="sleep between poll rounds (default 15)")
    parser.add_argument("--max-poll-rounds", type=int, default=5000,
                        help="poll-round ceiling (default 5000)")
    parser.add_argument("--events", default=None, metavar="PATH",
                        help="write JSONL events here as well as to stdout")
    parser.add_argument("--lock-path", default=None, metavar="PATH",
                        help="one train per trunk; default is a temp file named for the trunk")
    parser.add_argument("--dry-run", action="store_true",
                        help="read-only plan: no branch update, no merge")
    return parser


def resolve_slug(explicit: str | None) -> str:
    if explicit:
        return explicit
    try:
        proc = subprocess.run(
            ["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise TrainConfigError("could not resolve repo slug; pass --repo-slug") from exc
    slug = proc.stdout.strip()
    if proc.returncode != 0 or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug):
        raise TrainConfigError("could not resolve repo slug; pass --repo-slug")
    return slug

def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class TrainLockError(RuntimeError):
    """Another live train holds this trunk's lock."""


@contextmanager
def train_lock(path: str, *, pid: int | None = None):
    """One train per trunk: two interleaved trains corrupt each other's heads.

    A lock held by a dead process is reclaimed. The lock names its holder so the
    person who finds it knows what to look at.
    """
    pid = os.getpid() if pid is None else pid
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    for attempt in (0, 1):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                held = int(Path(path).read_text(encoding="ascii").strip() or "0")
            except (OSError, ValueError):
                held = 0
            if attempt == 1 or _pid_alive(held):
                raise TrainLockError(
                    f"another merge train is running on this trunk (pid {held}); "
                    f"remove {path} only if that process is gone"
                )
            try:
                os.unlink(path)
            except OSError:
                pass
    else:
        raise TrainLockError(f"cannot take the train lock at {path}")
    try:
        os.write(fd, str(pid).encode("ascii"))
        os.close(fd)
        yield
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _default_lock_path(trunk: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", trunk).strip("-") or "trunk"
    return os.path.join(tempfile.gettempdir(), "canopy-merge-train-%s.lock" % slug)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        limits = TrainLimits(
            max_concurrent=args.max_concurrent,
            per_pr_deadline_s=args.per_pr_deadline,
            global_deadline_s=args.global_deadline,
            max_merges=args.max_merges,
            poll_interval_s=args.poll_interval,
            confirm_seconds=args.confirm_seconds,
            max_poll_rounds=args.max_poll_rounds,
        )
        limits.validate()
        pulls = validate_pull_numbers(args.prs)
        slug = resolve_slug(args.repo_slug)
        client = GhClient(slug, args.trunk)
    except (TrainConfigError, MergeTrainError) as exc:
        print("merge-train: %s" % exc, file=sys.stderr)
        return 1

    event_stream = None
    if args.events:
        try:
            event_stream = open(args.events, "w", encoding="utf-8")
        except OSError as exc:
            print("merge-train: cannot open events file (%s)" % type(exc).__name__, file=sys.stderr)
            return 1
    lock_path = args.lock_path or _default_lock_path(args.trunk)
    try:
        with train_lock(lock_path):
            events = EventLog(stream=event_stream)
            train = MergeTrain(client, args.trunk, limits, events=events, dry_run=args.dry_run)
            result = train.run(pulls)
    except TrainLockError as exc:
        print("merge-train: %s" % exc, file=sys.stderr)
        return 3
    except TrainConfigError as exc:
        print("merge-train: %s" % exc, file=sys.stderr)
        return 1
    finally:
        if event_stream is not None:
            event_stream.close()

    print(format_report(result, args.trunk))
    halted = result.stop_reason in {"AMBIGUOUS_STATE", "MERGE_UNCONFIRMED", "CLIENT_ERROR", "POLL_BUDGET"}
    return 2 if halted else 0


if __name__ == "__main__":
    sys.exit(main())
