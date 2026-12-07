"""Bounded, host-owned relaunch backoff policy for application launches.

Pure decision logic: this module starts no process, opens no socket, owns no
timer, spawns no thread and never polls. A trusted host calls :func:`admit`
before a launch and reports the outcome with :func:`report_success` or
:func:`report_failure`. Time is always supplied by the caller as ``now``, so
offline tests never sleep and this module never reads a wall or monotonic
clock. No lock is taken: state is a frozen value, so concurrency belongs to
whoever sequences the calls.

State is bounded by ``max_keys`` (least-recently-used key eviction) and by
``max_attempts_per_window`` per key. It does not launch, kill, escalate, or
decide whether an application is healthy; a ``BACKOFF`` or ``SUSPENDED``
decision is a refusal to launch now, never a claim that the app is broken.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
import re
from typing import Optional, Tuple

MAX_MAX_KEYS = 256
MAX_ATTEMPTS_LIMIT = 1024
MAX_FAILURES_LIMIT = 64
MAX_WINDOW_SECONDS = 86400.0

KEY = re.compile(r"[a-z][a-z0-9._-]{0,127}\Z")

ADMITTED = "ADMITTED"
RATE_LIMITED = "RATE_LIMITED"
BACKOFF = "BACKOFF"
SUSPENDED = "SUSPENDED"

REASONS: Tuple[str, ...] = (ADMITTED, RATE_LIMITED, BACKOFF, SUSPENDED)


class LaunchBackoffError(ValueError):
    """Invalid configuration, application key, clock input or state."""


def _finite_positive(value: float, name: str) -> float:
    if type(value) not in (int, float):
        raise LaunchBackoffError("invalid " + name)
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise LaunchBackoffError("invalid " + name)
    return number


def _bounded_int(value: int, name: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise LaunchBackoffError("invalid " + name)
    return value


def _require_key(key: str) -> str:
    if type(key) is not str or not KEY.fullmatch(key):
        raise LaunchBackoffError("invalid application key")
    return key


def _require_now(now: float) -> float:
    if type(now) not in (int, float):
        raise LaunchBackoffError("invalid clock value")
    number = float(now)
    if not math.isfinite(number):
        raise LaunchBackoffError("invalid clock value")
    return number


@dataclass(frozen=True)
class BackoffConfig:
    """Bounded relaunch policy; every field has a hard upper limit."""

    base_delay: float = 1.0
    max_delay: float = 60.0
    max_failures: int = 6
    max_attempts_per_window: int = 5
    window_seconds: float = 60.0
    max_keys: int = 128

    def __post_init__(self) -> None:
        base = _finite_positive(self.base_delay, "base_delay")
        ceiling = _finite_positive(self.max_delay, "max_delay")
        if ceiling < base:
            raise LaunchBackoffError("max_delay below base_delay")
        window = _finite_positive(self.window_seconds, "window_seconds")
        if window > MAX_WINDOW_SECONDS:
            raise LaunchBackoffError("window_seconds exceeds the bound")
        _bounded_int(self.max_failures, "max_failures", 1, MAX_FAILURES_LIMIT)
        _bounded_int(self.max_attempts_per_window, "max_attempts_per_window",
                     1, MAX_ATTEMPTS_LIMIT)
        _bounded_int(self.max_keys, "max_keys", 1, MAX_MAX_KEYS)


@dataclass(frozen=True)
class LaunchDecision:
    """Policy answer; ``retry_after`` is 0 unless an attempt was withheld.

    ``SUSPENDED`` is terminal for that key until :func:`report_success` or
    :func:`reset` is called, even though its ``retry_after`` is 0.
    """

    allowed: bool
    reason: str
    retry_after: float
    failures: int

    def __post_init__(self) -> None:
        if type(self.allowed) is not bool:
            raise LaunchBackoffError("allowed must be a bool")
        if self.reason not in REASONS:
            raise LaunchBackoffError("unknown decision reason %r" % (self.reason,))
        if (type(self.retry_after) not in (int, float)
                or not math.isfinite(self.retry_after)
                or self.retry_after < 0):
            raise LaunchBackoffError("retry_after must be a finite non-negative number")
        if type(self.failures) is not int or self.failures < 0:
            raise LaunchBackoffError("failures must be a non-negative int")


@dataclass(frozen=True)
class KeyState:
    """Per-application history: failure streak, gate time, recent attempts."""

    failures: int = 0
    next_allowed: Optional[float] = None
    attempts: Tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if type(self.failures) is not int or self.failures < 0:
            raise LaunchBackoffError("failures must be a non-negative int")
        if self.next_allowed is not None:
            if (type(self.next_allowed) not in (int, float)
                    or not math.isfinite(self.next_allowed)):
                raise LaunchBackoffError("next_allowed must be finite or None")
        if type(self.attempts) is not tuple:
            raise LaunchBackoffError("attempts must be a tuple")
        previous = None
        for value in self.attempts:
            _require_now(value)
            if previous is not None and value < previous:
                raise LaunchBackoffError("attempts must be in call order")
            previous = value


@dataclass(frozen=True)
class BackoffState:
    """Immutable per-key history plus the policy it was created with."""

    config: BackoffConfig = BackoffConfig()
    keys: Tuple[Tuple[str, KeyState], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.config, BackoffConfig):
            raise LaunchBackoffError("config must be a BackoffConfig")
        if type(self.keys) is not tuple:
            raise LaunchBackoffError("keys must be a tuple of (key, state)")
        if len(self.keys) > self.config.max_keys:
            raise LaunchBackoffError("state exceeds max_keys")
        seen = set()
        for entry in self.keys:
            if type(entry) is not tuple or len(entry) != 2:
                raise LaunchBackoffError("keys must be (key, state) pairs")
            name, value = entry
            _require_key(name)
            if name in seen:
                raise LaunchBackoffError("duplicate tracked key")
            seen.add(name)
            if not isinstance(value, KeyState):
                raise LaunchBackoffError("keys must hold KeyState values")

    @property
    def tracked_key_count(self) -> int:
        """Number of applications currently tracked (bounded by max_keys)."""
        return len(self.keys)

    def state_for(self, key: str) -> Optional[KeyState]:
        """Return the stored state for ``key``, or None when untracked."""
        _require_key(key)
        for name, value in self.keys:
            if name == key:
                return value
        return None


@dataclass(frozen=True)
class BackoffTransition:
    """The new immutable state plus the decision that produced it."""

    state: BackoffState
    decision: LaunchDecision


def new_state(config: Optional[BackoffConfig] = None) -> BackoffState:
    """Return an empty state using ``config`` (hard low-resource defaults)."""
    if config is None:
        config = BackoffConfig()
    if not isinstance(config, BackoffConfig):
        raise LaunchBackoffError("config must be a BackoffConfig")
    return BackoffState(config)


def _replace_key(state, key, value):
    """Return a copy with ``key`` set, moved to the most-recent end."""
    entries = [(name, current) for name, current in state.keys if name != key]
    entries.append((key, value))
    if len(entries) > state.config.max_keys:
        # Least-recently-used keys fall off first, so state stays bounded.
        entries = entries[-state.config.max_keys:]
    return replace(state, keys=tuple(entries))


def _lookup(state, key):
    """Return the stored ``KeyState`` for ``key``, or None when untracked."""
    for name, value in state.keys:
        if name == key:
            return value
    return None


def _trim(attempts, now, config):
    """Drop attempts that fell out of the rate-limit window."""
    kept = tuple(value for value in attempts
                 if now - value < config.window_seconds)
    if len(kept) > config.max_attempts_per_window:
        kept = kept[-config.max_attempts_per_window:]
    return kept


def admit(state: BackoffState, key: str, now: float) -> BackoffTransition:
    """Consume one launch slot when allowed; never record on refusal."""
    if not isinstance(state, BackoffState):
        raise LaunchBackoffError("state must be a BackoffState")
    key = _require_key(key)
    now = _require_now(now)
    config = state.config
    current = _lookup(state, key)
    if current is None:
        current = KeyState()
    attempts = _trim(current.attempts, now, config)
    trimmed = replace(current, attempts=attempts)

    failures = trimmed.failures
    if failures >= config.max_failures:
        new_state_ = _replace_key(state, key, trimmed)
        return BackoffTransition(
            new_state_, LaunchDecision(False, SUSPENDED, 0.0, failures))

    backoff = 0.0
    if trimmed.next_allowed is not None and trimmed.next_allowed > now:
        backoff = trimmed.next_allowed - now
    limited = 0.0
    if len(attempts) >= config.max_attempts_per_window:
        limited = min(config.window_seconds,
                      max(0.0, config.window_seconds - (now - attempts[0])))
    if backoff > 0.0 or limited > 0.0:
        new_state_ = _replace_key(state, key, trimmed)
        if backoff >= limited:
            return BackoffTransition(
                new_state_, LaunchDecision(False, BACKOFF, backoff, failures))
        return BackoffTransition(
            new_state_, LaunchDecision(False, RATE_LIMITED, limited, failures))

    granted = replace(trimmed, attempts=attempts + (now,))
    return BackoffTransition(
        _replace_key(state, key, granted),
        LaunchDecision(True, ADMITTED, 0.0, failures))


def report_failure(state: BackoffState, key: str, now: float) -> BackoffTransition:
    """Record a crash or failed launch and arm capped exponential backoff."""
    if not isinstance(state, BackoffState):
        raise LaunchBackoffError("state must be a BackoffState")
    key = _require_key(key)
    now = _require_now(now)
    config = state.config
    current = _lookup(state, key) or KeyState()
    failures = min(current.failures + 1, config.max_failures)
    if failures >= config.max_failures:
        updated = replace(current, failures=failures, next_allowed=None)
        return BackoffTransition(
            _replace_key(state, key, updated),
            LaunchDecision(False, SUSPENDED, 0.0, failures))
    delay = min(config.base_delay * (2 ** (failures - 1)), config.max_delay)
    updated = replace(current, failures=failures, next_allowed=now + delay)
    return BackoffTransition(
        _replace_key(state, key, updated),
        LaunchDecision(False, BACKOFF, delay, failures))


def report_success(state: BackoffState, key: str) -> BackoffState:
    """Clear the failure streak and backoff; keep the recent-attempt window."""
    if not isinstance(state, BackoffState):
        raise LaunchBackoffError("state must be a BackoffState")
    key = _require_key(key)
    current = _lookup(state, key)
    if current is None:
        return state
    return _replace_key(state, key, replace(current, failures=0, next_allowed=None))


def reset(state: BackoffState, key: Optional[str] = None) -> BackoffState:
    """Drop one key's history, or all history during host recovery."""
    if not isinstance(state, BackoffState):
        raise LaunchBackoffError("state must be a BackoffState")
    if key is None:
        return replace(state, keys=())
    key = _require_key(key)
    return replace(state, keys=tuple(
        (name, value) for name, value in state.keys if name != key))


def tracked_keys(state: BackoffState) -> Tuple[str, ...]:
    """Return tracked keys in least-recently-used to most-recent order."""
    if not isinstance(state, BackoffState):
        raise LaunchBackoffError("state must be a BackoffState")
    return tuple(name for name, _ in state.keys)
