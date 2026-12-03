"""Bounded, versioned, in-process shell event queue.

Trusted shell-core producers publish versioned events; trusted consumers drain
them in deterministic FIFO order. The queue is an immutable
:class:`QueueState` plus pure transitions, so storage never grows past the
configured capacity and a caller can hold an old snapshot without it changing
underneath. This module starts no timer, polling loop, worker thread or child
process; it opens no socket, reads no file and uses no clock or randomness.

This is an in-memory data structure only. It does not observe real desktop
events, load Shell Packs, authenticate callers or sandbox already-trusted shell
code. Overflow and invalid events are handled by explicit policy
(``reject``, ``drop_oldest`` or ``drop_newest``), never by silent loss.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Optional, Tuple

PROTOCOL_VERSION = 1
TOPICS = frozenset({
    "app.catalog.changed", "window.state.changed", "session.state.changed",
})
OVERFLOW_POLICIES = frozenset({"reject", "drop_oldest", "drop_newest"})
REJECT = "reject"
DROP_OLDEST = "drop_oldest"
DROP_NEWEST = "drop_newest"
DEFAULT_OVERFLOW = REJECT
DEFAULT_CAPACITY = 64
MAX_CAPACITY = 1024
MAX_SEQUENCE = 1_000_000_000_000
MAX_PAYLOAD_FIELDS = 8
MAX_VALUE_BYTES = 512
FORBIDDEN_FIELDS = frozenset({
    "__proto__", "prototype", "constructor", "password", "secret", "token",
    "credential", "cookie", "authorization", "private_key",
})
FIELD = re.compile(r"[a-z][a-z0-9_]{0,47}\Z")


class QueueError(ValueError):
    """Invalid event, topic, payload, version, policy or configuration."""


class QueueOverflow(QueueError):
    """Queue is full and the overflow policy is 'reject'."""


class QueueClosed(QueueError):
    """Queue is closed; publishing or draining is no longer allowed."""


@dataclass(frozen=True)
class ShellEvent:
    """Immutable queued event with a read-only payload view."""

    version: int
    topic: str
    sequence: int
    fields: Tuple[Tuple[str, object], ...]

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version != PROTOCOL_VERSION:
            raise QueueError("unsupported event protocol version")
        if type(self.topic) is not str or self.topic not in TOPICS:
            raise QueueError("unsupported shell event topic")
        if type(self.sequence) is not int or not 0 <= self.sequence <= MAX_SEQUENCE:
            raise QueueError("invalid event sequence")
        if not isinstance(self.fields, (tuple, list)):
            raise QueueError("event fields must be a tuple of pairs")
        for pair in self.fields:
            if type(pair) is not tuple or len(pair) != 2:
                raise QueueError("event fields must be a tuple of pairs")
        object.__setattr__(self, "fields", _encode_fields(dict(self.fields)))

    @property
    def payload(self) -> "MappingProxyType":
        return MappingProxyType(dict(self.fields))


@dataclass(frozen=True)
class PublishResult:
    """Outcome of one publish: the stamped event, whether it queued, evictions."""

    event: ShellEvent
    queued: bool
    evicted: int


def _valid_topic(topic: object) -> str:
    if type(topic) is not str or topic not in TOPICS:
        raise QueueError("unsupported shell event topic")
    return topic


def _encode_fields(payload: object) -> Tuple[Tuple[str, object], ...]:
    """Validate and freeze a payload into a sorted tuple of scalar pairs."""
    if type(payload) is not dict or len(payload) > MAX_PAYLOAD_FIELDS:
        raise QueueError("invalid or oversized shell event payload")
    result = []
    for key, value in payload.items():
        if (type(key) is not str or not FIELD.fullmatch(key)
                or key.casefold() in FORBIDDEN_FIELDS):
            raise QueueError("unsupported shell event field name")
        if type(value) is str:
            try:
                encoded = value.encode("utf-8", "strict")
            except UnicodeError as exc:
                raise QueueError("invalid UTF-8 event value") from exc
            if len(encoded) > MAX_VALUE_BYTES:
                raise QueueError("event string exceeds bound")
        elif type(value) is int:
            if abs(value) > MAX_SEQUENCE:
                raise QueueError("integer value exceeds bound")
        elif type(value) is float:
            if not math.isfinite(value) or abs(value) > MAX_SEQUENCE:
                raise QueueError("non-finite or unbounded float")
        elif type(value) not in (bool, type(None)):
            raise QueueError("nested, executable or untrusted event value")
        result.append((key, value))
    return tuple(sorted(result))


def validate_event(event: object) -> Tuple[Tuple[str, object], ...]:
    """Validate a pre-built event and return its normalized field tuple."""
    if not isinstance(event, ShellEvent):
        raise QueueError("not a ShellEvent")
    return _encode_fields(dict(event.fields))


@dataclass(frozen=True)
class QueueState:
    """Immutable bounded FIFO owned by trusted shell-core code."""

    capacity: int = DEFAULT_CAPACITY
    overflow: str = DEFAULT_OVERFLOW
    events: Tuple[ShellEvent, ...] = ()
    sequence: int = 0
    dropped: int = 0
    closed: bool = False

    def __post_init__(self) -> None:
        if type(self.capacity) is not int or not 1 <= self.capacity <= MAX_CAPACITY:
            raise QueueError("invalid queue capacity")
        if type(self.overflow) is not str or self.overflow not in OVERFLOW_POLICIES:
            raise QueueError("unsupported overflow policy")
        if not isinstance(self.events, (tuple, list)):
            raise QueueError("queued events must be a tuple")
        if len(self.events) > self.capacity:
            raise QueueError("queue exceeds its capacity")
        for event in self.events:
            if not isinstance(event, ShellEvent):
                raise QueueError("queue holds ShellEvent only")
        if type(self.sequence) is not int or self.sequence < 0:
            raise QueueError("invalid queue sequence")
        if type(self.dropped) is not int or self.dropped < 0:
            raise QueueError("invalid dropped count")
        if type(self.closed) is not bool:
            raise QueueError("closed must be a bool")
        if self.closed and self.events:
            raise QueueError("a closed queue keeps no events")
        object.__setattr__(self, "events", tuple(self.events))

    @property
    def size(self) -> int:
        return len(self.events)

    @property
    def is_empty(self) -> bool:
        return not self.events


def new_queue(
    *,
    capacity: int = DEFAULT_CAPACITY,
    overflow: str = DEFAULT_OVERFLOW,
    version: int = PROTOCOL_VERSION,
) -> QueueState:
    """Return an empty queue with validated configuration."""
    if type(version) is not int or version != PROTOCOL_VERSION:
        raise QueueError("unsupported shell event protocol version")
    return QueueState(capacity=capacity, overflow=overflow)


def _ready(state: object) -> QueueState:
    if not isinstance(state, QueueState):
        raise QueueError("queue state required")
    if state.closed:
        raise QueueClosed("shell event queue is closed")
    return state


def _replace(state: QueueState, **changes: object) -> QueueState:
    values = {
        "capacity": state.capacity,
        "overflow": state.overflow,
        "events": state.events,
        "sequence": state.sequence,
        "dropped": state.dropped,
        "closed": state.closed,
    }
    values.update(changes)
    return QueueState(**values)


def _enqueue(
    state: QueueState,
    topic: str,
    fields: Tuple[Tuple[str, object], ...],
) -> Tuple[QueueState, PublishResult]:
    full = len(state.events) >= state.capacity
    if full and state.overflow == REJECT:
        raise QueueOverflow("shell event queue is full")
    if full and state.overflow == DROP_NEWEST:
        dropped_event = ShellEvent(PROTOCOL_VERSION, topic, 0, fields)
        return (_replace(state, dropped=state.dropped + 1),
                PublishResult(dropped_event, False, 0))
    events = state.events
    evicted = 0
    dropped = state.dropped
    if full:
        events = events[1:]
        evicted = 1
        dropped += 1
    sequence = state.sequence + 1
    event = ShellEvent(PROTOCOL_VERSION, topic, sequence, fields)
    return (_replace(state, events=events + (event,), sequence=sequence,
                     dropped=dropped),
            PublishResult(event, True, evicted))


def publish(
    state: object, topic: object, payload: object,
) -> Tuple[QueueState, PublishResult]:
    """Validate a payload, stamp a sequence and enqueue under the policy."""
    current = _ready(state)
    _valid_topic(topic)
    return _enqueue(current, topic, _encode_fields(payload))


def publish_event(
    state: object, event: object,
) -> Tuple[QueueState, PublishResult]:
    """Validate a pre-built versioned event, then re-stamp its sequence."""
    current = _ready(state)
    fields = validate_event(event)
    return _enqueue(current, event.topic, fields)


def drain(
    state: object, limit: Optional[int] = None,
) -> Tuple[QueueState, Tuple[ShellEvent, ...]]:
    """Remove and return up to ``limit`` events in FIFO order."""
    current = _ready(state)
    if limit is None:
        count = len(current.events)
    else:
        if type(limit) is not int or limit < 0:
            raise QueueError("invalid drain limit")
        count = min(limit, len(current.events))
    drained = current.events[:count]
    return _replace(current, events=current.events[count:]), drained


def pop(state: object) -> Tuple[QueueState, Optional[ShellEvent]]:
    """Remove and return the oldest event, or None when empty."""
    current = _ready(state)
    if not current.events:
        return current, None
    return _replace(current, events=current.events[1:]), current.events[0]


def peek(state: object) -> Optional[ShellEvent]:
    """Return the oldest event without removing it, or None when empty."""
    current = _ready(state)
    return current.events[0] if current.events else None


def clear(state: object) -> QueueState:
    """Drop all queued events; dropped counter and sequence are unchanged."""
    current = _ready(state)
    return _replace(current, events=())


def close(state: object) -> QueueState:
    """Release queued events and make later publish/drain invalid.

    Closing is idempotent; a second close returns the same closed state.
    """
    if not isinstance(state, QueueState):
        raise QueueError("queue state required")
    if state.closed:
        return state
    return _replace(state, events=(), closed=True)
