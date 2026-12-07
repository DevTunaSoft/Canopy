"""Bounded application-process lifecycle events from explicit observations.

Trusted host code supplies each observation together with a monotonic timestamp
and receives a new immutable :class:`LifecycleState` plus the events that
observation produced. Nothing here starts, inspects or signals a process; reads
a clock; polls; opens a socket; creates a thread; or loads a Shell Pack. It is
deterministic and testable offline on Windows and Linux without a desktop
session.

``canopy_core.host_events`` is the project's synchronous event bus with a fixed
topic allowlist and no process semantics. This is not a second bus: it is a
bounded immutable history plus PID-incarnation and crash-loop state. A future
reviewed Qt/session adapter must translate these events onto the host bus; that
integration is not part of this module.

Limits: one tracked primary process per application ID, fixed-capacity history
and bookkeeping, no automatic restart policy, and no claim of observing a real
desktop process. A stale exit whose generation does not match the live
incarnation is ignored rather than closing the newer process.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import Optional, Tuple

PROTOCOL_VERSION = 1

START = "START"
EXIT = "EXIT"
PID_REUSED = "PID_REUSED"
CRASH_LOOP = "CRASH_LOOP"
KINDS = frozenset((START, EXIT, PID_REUSED, CRASH_LOOP))

MAX_EVENTS = 256
MAX_APPS = 128
MAX_RECENT_EXITS = 16
MAX_PID = (1 << 22) - 1  # above Linux 32-bit pid_max, below signed 32-bit limit
MAX_EXIT_CODE = 255
MAX_CRASH_WINDOW = 86_400
MAX_CRASH_THRESHOLD = 16

DEFAULT_MAX_EVENTS = 128
DEFAULT_MAX_APPS = 64
DEFAULT_CRASH_WINDOW = 60
DEFAULT_CRASH_THRESHOLD = 3

APP_ID = re.compile(r"[a-z][a-z0-9_.-]{0,47}\Z")


class ProcessEventError(ValueError):
    """Invalid observation, caller bound, or use of a closed state."""


def _check_app_id(app_id: object) -> str:
    if type(app_id) is not str or not APP_ID.fullmatch(app_id):
        raise ProcessEventError("invalid application ID")
    return app_id


def _check_pid(pid: object) -> int:
    if type(pid) is not int or not 1 <= pid <= MAX_PID:
        raise ProcessEventError("invalid process ID")
    return pid


def _check_generation(generation: object) -> int:
    if type(generation) is not int or generation < 1:
        raise ProcessEventError("invalid incarnation generation")
    return generation


def _check_exit_code(exit_code: object) -> int:
    if type(exit_code) is not int or not -MAX_EXIT_CODE <= exit_code <= MAX_EXIT_CODE:
        raise ProcessEventError("invalid exit code")
    return exit_code


def _check_observed_at(observed_at: object) -> float:
    if (type(observed_at) not in (int, float)
            or not math.isfinite(observed_at) or observed_at < 0):
        raise ProcessEventError("invalid observation time")
    return float(observed_at)


def _bounded_int(name: str, value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ProcessEventError("invalid " + name + " bound")
    return value


@dataclass(frozen=True)
class ProcessEvent:
    """Immutable lifecycle record. All fields are scalar and log-safe."""

    sequence: int
    kind: str
    app_id: str
    pid: int
    generation: int
    observed_at: float
    exit_code: int = 0

    def __post_init__(self) -> None:
        if type(self.sequence) is not int or self.sequence < 1:
            raise ProcessEventError("invalid event sequence")
        if type(self.kind) is not str or self.kind not in KINDS:
            raise ProcessEventError("invalid event kind")
        _check_app_id(self.app_id)
        _check_pid(self.pid)
        _check_generation(self.generation)
        _check_observed_at(self.observed_at)
        _check_exit_code(self.exit_code)


@dataclass(frozen=True)
class Incarnation:
    """One live (application, pid, generation) triple."""

    app_id: str
    pid: int
    generation: int

    def __post_init__(self) -> None:
        _check_app_id(self.app_id)
        _check_pid(self.pid)
        _check_generation(self.generation)


@dataclass(frozen=True)
class LifecycleState:
    """Bounded, immutable lifecycle snapshot; every transition returns a new one.

    ``recent_exits`` holds ``(app_id, observed_at...)`` pairs ordered by last
    touch, oldest first, and is what crash-loop detection reads. ``generation``
    is the last issued incarnation counter; it never decreases.
    """

    max_events: int = DEFAULT_MAX_EVENTS
    max_apps: int = DEFAULT_MAX_APPS
    crash_window: int = DEFAULT_CRASH_WINDOW
    crash_threshold: int = DEFAULT_CRASH_THRESHOLD
    events: Tuple[ProcessEvent, ...] = ()
    live: Tuple[Incarnation, ...] = ()
    recent_exits: Tuple[Tuple[str, Tuple[float, ...]], ...] = ()
    crash_looping: Tuple[str, ...] = ()
    sequence: int = 0
    generation: int = 0
    last_time: Optional[float] = None
    closed: bool = False

    def __post_init__(self) -> None:
        _bounded_int("max_events", self.max_events, 1, MAX_EVENTS)
        _bounded_int("max_apps", self.max_apps, 1, MAX_APPS)
        _bounded_int("crash_window", self.crash_window, 0, MAX_CRASH_WINDOW)
        _bounded_int("crash_threshold", self.crash_threshold, 1,
                     MAX_CRASH_THRESHOLD)
        if not isinstance(self.events, (tuple, list)):
            raise ProcessEventError("events must be a tuple")
        if len(self.events) > self.max_events:
            raise ProcessEventError("event history exceeds its bound")
        for event in self.events:
            if not isinstance(event, ProcessEvent):
                raise ProcessEventError("event history holds ProcessEvent only")
        if not isinstance(self.live, (tuple, list)):
            raise ProcessEventError("live set must be a tuple")
        if len(self.live) > self.max_apps:
            raise ProcessEventError("live set exceeds its bound")
        apps = set()
        pids = set()
        for incarnation in self.live:
            if not isinstance(incarnation, Incarnation):
                raise ProcessEventError("live set holds Incarnation only")
            if incarnation.app_id in apps or incarnation.pid in pids:
                raise ProcessEventError("duplicate live application or pid")
            apps.add(incarnation.app_id)
            pids.add(incarnation.pid)
        if not isinstance(self.recent_exits, (tuple, list)):
            raise ProcessEventError("recent exits must be a tuple")
        if len(self.recent_exits) > self.max_apps:
            raise ProcessEventError("recent exit table exceeds its bound")
        if type(self.sequence) is not int or self.sequence < 0:
            raise ProcessEventError("invalid event sequence")
        if type(self.generation) is not int or self.generation < 0:
            raise ProcessEventError("invalid incarnation counter")
        if self.last_time is not None:
            _check_observed_at(self.last_time)
        if type(self.closed) is not bool:
            raise ProcessEventError("closed must be a bool")
        if self.closed and (self.events or self.live):
            raise ProcessEventError("a closed state keeps no events or processes")
        object.__setattr__(self, "events", tuple(self.events))
        object.__setattr__(self, "live", tuple(self.live))
        object.__setattr__(self, "recent_exits", tuple(self.recent_exits))
        object.__setattr__(self, "crash_looping", tuple(self.crash_looping))

    @property
    def event_count(self) -> int:
        return len(self.events)

    def live_generation(self, app_id: object) -> Optional[int]:
        """Current incarnation generation for ``app_id``, or None."""
        _check_app_id(app_id)
        for incarnation in self.live:
            if incarnation.app_id == app_id:
                return incarnation.generation
        return None

    def is_crash_looping(self, app_id: object) -> bool:
        """True when ``app_id`` has crossed the crash threshold."""
        _check_app_id(app_id)
        return app_id in self.crash_looping


def new_state(
    *,
    max_events: int = DEFAULT_MAX_EVENTS,
    max_apps: int = DEFAULT_MAX_APPS,
    crash_window: int = DEFAULT_CRASH_WINDOW,
    crash_threshold: int = DEFAULT_CRASH_THRESHOLD,
) -> LifecycleState:
    """Return an empty state with validated, bounded configuration."""
    return LifecycleState(max_events=max_events, max_apps=max_apps,
                          crash_window=crash_window,
                          crash_threshold=crash_threshold)


def _ready(state: object) -> LifecycleState:
    if not isinstance(state, LifecycleState):
        raise ProcessEventError("lifecycle state required")
    if state.closed:
        raise ProcessEventError("lifecycle tracker is closed")
    return state


def _check_time(state: LifecycleState, observed_at: object) -> float:
    moment = _check_observed_at(observed_at)
    if state.last_time is not None and moment < state.last_time:
        raise ProcessEventError("observation time moved backwards")
    return moment


def _emit(state: LifecycleState, kind: str, app_id: str, pid: int,
          generation: int, observed_at: float, exit_code: int = 0,
          ) -> Tuple[LifecycleState, ProcessEvent]:
    sequence = state.sequence + 1
    event = ProcessEvent(sequence, kind, app_id, pid, generation,
                         observed_at, exit_code)
    events = (state.events + (event,))[-state.max_events:]
    return replace(state, events=events, sequence=sequence), event


def _with_tracking(
    state: LifecycleState,
    recent_exits: Tuple[Tuple[str, Tuple[float, ...]], ...],
    crash_looping: Tuple[str, ...],
) -> LifecycleState:
    return replace(state, recent_exits=recent_exits,
                   crash_looping=crash_looping)


def start(
    state: object, app_id: object, pid: object, observed_at: object,
) -> Tuple[LifecycleState, Tuple[ProcessEvent, ...]]:
    """Record a process start; force-close a live PID that was reused.

    Returns the new state plus any ``PID_REUSED`` events followed by the
    ``START`` event. Starting a second process for an application that is
    already running closes the older incarnation rather than tracking two.
    """
    current = _ready(state)
    app = _check_app_id(app_id)
    process = _check_pid(pid)
    moment = _check_time(current, observed_at)
    running = [item for item in current.live if item.app_id == app]
    if not running and len(current.live) >= current.max_apps:
        raise ProcessEventError("application limit reached")

    emitted = []
    victims = []
    for incarnation in current.live:
        if incarnation.app_id == app or incarnation.pid == process:
            if incarnation not in victims:
                victims.append(incarnation)
    for victim in victims:
        current, event = _emit(current, PID_REUSED, victim.app_id, victim.pid,
                               victim.generation, moment)
        emitted.append(event)
    live = tuple(item for item in current.live if item not in victims)

    generation = current.generation + 1
    incarnation = Incarnation(app, process, generation)
    current = replace(current, live=live + (incarnation,),
                      generation=generation, last_time=moment)
    current, event = _emit(current, START, app, process, generation, moment)
    emitted.append(event)
    return current, tuple(emitted)


def exit_process(
    state: object, app_id: object, pid: object, generation: object,
    observed_at: object, exit_code: object = 0,
) -> Tuple[LifecycleState, Tuple[ProcessEvent, ...]]:
    """Record an exit. A mismatched generation means a stale exit: ignore it.

    A zero exit clears that application's crash history. A non-zero exit adds
    the observation to a bounded window and emits ``CRASH_LOOP`` exactly once,
    when the threshold is first crossed.
    """
    current = _ready(state)
    app = _check_app_id(app_id)
    process = _check_pid(pid)
    incarnation_generation = _check_generation(generation)
    code = _check_exit_code(exit_code)
    moment = _check_time(current, observed_at)

    match = None
    for incarnation in current.live:
        if (incarnation.pid == process and incarnation.app_id == app
                and incarnation.generation == incarnation_generation):
            match = incarnation
            break
    if match is None:
        return current, ()

    live = tuple(item for item in current.live if item != match)
    current = replace(current, live=live, last_time=moment)
    current, event = _emit(current, EXIT, app, process, incarnation_generation,
                          moment, code)
    emitted = [event]

    recent = [(name, times) for name, times in current.recent_exits
              if name != app]
    looping = tuple(name for name in current.crash_looping if name != app)

    if code == 0:
        return _with_tracking(current, tuple(recent), looping), tuple(emitted)

    previous = [times for name, times in current.recent_exits if name == app]
    times = list(previous[0]) if previous else []
    times.append(moment)
    times = [value for value in times if moment - value <= current.crash_window]
    times = times[-MAX_RECENT_EXITS:]
    known = [name for name, _ in recent]
    if app not in known and len(recent) >= current.max_apps:
        # Bounded table: evict the least recently touched application.
        evicted = recent[0][0]
        recent = recent[1:]
        looping = tuple(name for name in looping if name != evicted)
    recent.append((app, tuple(times)))

    if (len(times) >= current.crash_threshold
            and app not in current.crash_looping):
        looping = looping + (app,)
        current = _with_tracking(current, tuple(recent), looping)
        current, event = _emit(current, CRASH_LOOP, app, process,
                              incarnation_generation, moment, code)
        emitted.append(event)
        return current, tuple(emitted)
    return _with_tracking(current, tuple(recent), looping), tuple(emitted)


def clear_crash_state(state: object, app_id: object) -> LifecycleState:
    """Re-arm crash detection after a reviewed backoff or operator action."""
    current = _ready(state)
    app = _check_app_id(app_id)
    recent = tuple((name, times) for name, times in current.recent_exits
                   if name != app)
    looping = tuple(name for name in current.crash_looping if name != app)
    return _with_tracking(current, recent, looping)


def close(state: object) -> LifecycleState:
    """Fail-closed cleanup: drop all state and reject later transitions.

    Closing is idempotent; a second close returns the same empty state.
    """
    if not isinstance(state, LifecycleState):
        raise ProcessEventError("lifecycle state required")
    if state.closed:
        return state
    current = state
    return replace(current, events=(), live=(), recent_exits=(),
                   crash_looping=(), sequence=0, last_time=None, closed=True)
