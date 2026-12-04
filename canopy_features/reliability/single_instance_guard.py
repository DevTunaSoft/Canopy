"""Offline lock-and-takeover policy for shell-owned single-instance processes.

Pure decision surface for one advisory lock: the caller reads the lock bytes,
asks the operating system whether the recorded PID is alive, and performs the
write or unlink itself. This module classifies what it was told, so the whole
policy is testable without a process table, a lock file or a second instance.

Three takeover policies exist. ``never`` keeps any existing lock, ``stale_only``
(the default) reclaims a lock whose owner is dead, and ``always`` replaces even
a live owner. ``always`` is an explicit opt-in and is never the default,
because replacing a live owner silently would give two shells the same lock.

It does not open, create, lock, replace or delete a lock file, probe or signal
a process, sleep, retry, poll, spawn a service, read a clock or use
randomness, and it proves nothing about a running shell. A compiled host must
still call this policy at startup, write atomically and release at exit; a
recycled PID of a dead owner is indistinguishable from a live competing
instance, so a live PID is always reported as competing unless the caller
explicitly chose ``always``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Optional, Tuple

LOCK_VERSION = 1
MAX_LOCK_BYTES = 4096
MAX_OWNER_BYTES = 64
MAX_PID = 2_147_483_647

ABSENT = "ABSENT"
VALID = "VALID"
INVALID = "INVALID"
STATES: Tuple[str, ...] = (ABSENT, VALID, INVALID)

ACQUIRED = "ACQUIRED"
STALE_TAKEN_OVER = "STALE_TAKEN_OVER"
LIVE_TAKEN_OVER = "LIVE_TAKEN_OVER"
ALREADY_OWNED = "ALREADY_OWNED"
COMPETING_INSTANCE = "COMPETING_INSTANCE"
STALE_LOCK_BLOCKED = "STALE_LOCK_BLOCKED"
INVALID_LOCK = "INVALID_LOCK"
STATUSES: Tuple[str, ...] = (
    ACQUIRED, STALE_TAKEN_OVER, LIVE_TAKEN_OVER, ALREADY_OWNED,
    COMPETING_INSTANCE, STALE_LOCK_BLOCKED, INVALID_LOCK,
)
# Statuses that authorise the caller to write its own record. Every other
# status is a refusal: the caller must keep whatever is on disk.
WRITE_STATUSES: Tuple[str, ...] = (
    ACQUIRED, STALE_TAKEN_OVER, LIVE_TAKEN_OVER, ALREADY_OWNED,
)
# Statuses that report a different, validated PID than the caller's own.
# ``STALE_TAKEN_OVER`` is absent on purpose: a malformed lock is also replaced
# under ``always``, and that state has no PID to report.
PREVIOUS_PID_STATUSES: Tuple[str, ...] = (
    LIVE_TAKEN_OVER, ALREADY_OWNED, COMPETING_INSTANCE,
    STALE_LOCK_BLOCKED,
)

NEVER = "never"
STALE_ONLY = "stale_only"
ALWAYS = "always"
POLICIES: Tuple[str, ...] = (NEVER, STALE_ONLY, ALWAYS)

OWNER = re.compile(r"[A-Za-z][A-Za-z0-9 ._:-]{0,63}\Z")


class SingleInstanceError(ValueError):
    """Invalid lock bytes, record, state, policy or decision (fail closed)."""


def _valid_pid(value: object) -> int:
    if type(value) is not int or not 1 <= value <= MAX_PID:
        raise SingleInstanceError("pid must be an int in 1.." + str(MAX_PID))
    return value


def _valid_owner(value: object) -> str:
    if type(value) is not str or not OWNER.fullmatch(value):
        raise SingleInstanceError("owner must be a simple non-empty label")
    if len(value.encode("utf-8")) > MAX_OWNER_BYTES:
        raise SingleInstanceError("owner exceeds the byte bound")
    return value


@dataclass(frozen=True)
class LockRecord:
    """Validated contents of one lock file: the owner PID and a label."""

    pid: int
    owner: str = "canopy-shell"

    def __post_init__(self) -> None:
        _valid_pid(self.pid)
        _valid_owner(self.owner)

    def to_text(self) -> str:
        """Return the canonical single-line lock text, newline terminated."""
        return json.dumps(
            {"version": LOCK_VERSION, "pid": self.pid, "owner": self.owner},
            sort_keys=True,
        ) + "\n"

    @classmethod
    def parse(cls, raw: object) -> "LockRecord":
        """Parse lock bytes strictly. Unknown fields or versions are refused.

        The caller supplies at most :data:`MAX_LOCK_BYTES`; a longer value is
        refused before it is decoded so a hostile file cannot cost memory.
        """
        if type(raw) is str:
            data = raw
        elif isinstance(raw, (bytes, bytearray)):
            if len(raw) > MAX_LOCK_BYTES:
                raise SingleInstanceError("lock record exceeds the byte bound")
            try:
                data = bytes(raw).decode("utf-8", "strict")
            except UnicodeError as exc:
                raise SingleInstanceError("lock record is not UTF-8") from exc
        else:
            raise SingleInstanceError("lock record must be bytes or str")
        if not data or len(data.encode("utf-8")) > MAX_LOCK_BYTES:
            raise SingleInstanceError("empty or oversized lock record")
        try:
            payload = json.loads(data)
        except ValueError as exc:
            raise SingleInstanceError("lock record is not valid JSON") from exc
        if type(payload) is not dict:
            raise SingleInstanceError("lock record root must be an object")
        if set(payload) != {"version", "pid", "owner"}:
            raise SingleInstanceError("lock record has unexpected fields")
        if type(payload["version"]) is not int or payload["version"] != LOCK_VERSION:
            raise SingleInstanceError("unsupported lock record version")
        return cls(payload["pid"], payload["owner"])


@dataclass(frozen=True)
class LockState:
    """Classification of what the caller read from the lock path.

    ``record`` is present only for :data:`VALID`; an ``ABSENT`` or ``INVALID``
    state carries no record so a decision cannot act on unverified bytes.
    """

    status: str
    record: Optional[LockRecord] = None

    def __post_init__(self) -> None:
        if type(self.status) is not str or self.status not in STATES:
            raise SingleInstanceError("unknown lock state")
        if self.status == VALID:
            if not isinstance(self.record, LockRecord):
                raise SingleInstanceError("a valid state requires a lock record")
        elif self.record is not None:
            raise SingleInstanceError("only a valid state may carry a record")


@dataclass(frozen=True)
class LockDecision:
    """One acquire outcome. ``granted`` is the only thing a caller must check."""

    status: str
    pid: int
    previous_pid: Optional[int] = None
    reason: str = ""

    def __post_init__(self) -> None:
        if type(self.status) is not str or self.status not in STATUSES:
            raise SingleInstanceError("unknown lock decision status")
        _valid_pid(self.pid)
        if self.previous_pid is not None:
            _valid_pid(self.previous_pid)
        if self.status in PREVIOUS_PID_STATUSES and self.previous_pid is None:
            raise SingleInstanceError(
                self.status + " requires the previous owner pid")
        if self.status == ACQUIRED and self.previous_pid is not None:
            raise SingleInstanceError("a fresh acquire has no previous owner")
        if type(self.reason) is not str or len(self.reason) > 256:
            raise SingleInstanceError("decision reason must be a short string")

    @property
    def granted(self) -> bool:
        """True when the caller may write its own record and run."""
        return self.status in WRITE_STATUSES


def observe_lock(raw: object) -> LockState:
    """Classify lock bytes the caller read: ``None`` is absent, else parsed.

    Pure. Oversized, torn or foreign lock bytes become :data:`INVALID` rather
    than an exception, because an unreadable lock is a decision input, not a
    programming error.
    """
    if raw is None:
        return LockState(ABSENT)
    try:
        return LockState(VALID, LockRecord.parse(raw))
    except SingleInstanceError:
        return LockState(INVALID)


def decide_acquire(
    state: object,
    own_pid: object,
    owner: object = "canopy-shell",
    policy: object = STALE_ONLY,
    owner_alive: object = False,
) -> LockDecision:
    """Decide whether ``own_pid`` may take the lock described by ``state``.

    ``owner_alive`` is the caller's liveness probe result for the recorded
    PID and is ignored when the lock is absent, invalid, or already records
    ``own_pid``. A non-bool probe result is refused rather than coerced, so a
    failing probe cannot be read as "dead" by accident.
    """
    if not isinstance(state, LockState):
        raise SingleInstanceError("state must be a LockState")
    mine = _valid_pid(own_pid)
    _valid_owner(owner)
    if type(policy) is not str or policy not in POLICIES:
        raise SingleInstanceError("policy must be one of " + ", ".join(POLICIES))
    if type(owner_alive) is not bool:
        raise SingleInstanceError("owner_alive must be a bool probe result")

    if state.status == ABSENT:
        return LockDecision(ACQUIRED, mine, reason="no lock present")
    if state.status == INVALID:
        if policy == ALWAYS:
            return LockDecision(
                STALE_TAKEN_OVER, mine,
                reason="malformed lock replaced by explicit policy")
        return LockDecision(
            INVALID_LOCK, mine, reason="lock is unreadable or malformed")

    record = state.record
    assert record is not None  # guaranteed by LockState
    if record.pid == mine:
        return LockDecision(
            ALREADY_OWNED, mine, previous_pid=mine,
            reason="lock already records this pid")
    if owner_alive:
        if policy == ALWAYS:
            return LockDecision(
                LIVE_TAKEN_OVER, mine, previous_pid=record.pid,
                reason="live owner replaced by explicit policy")
        return LockDecision(
            COMPETING_INSTANCE, mine, previous_pid=record.pid,
            reason="another live process owns the lock")
    if policy == NEVER:
        return LockDecision(
            STALE_LOCK_BLOCKED, mine, previous_pid=record.pid,
            reason="dead owner kept by the never policy")
    return LockDecision(
        STALE_TAKEN_OVER, mine, previous_pid=record.pid,
        reason="dead owner's lock reclaimed")


def may_release(state: object, own_pid: object) -> bool:
    """True only when the lock still records ``own_pid`` and can be removed.

    Pure. The caller unlinks the path; this function decides whether doing so
    would delete another process's lock.
    """
    if not isinstance(state, LockState):
        raise SingleInstanceError("state must be a LockState")
    mine = _valid_pid(own_pid)
    return (state.status == VALID and state.record is not None
            and state.record.pid == mine)
