"""Pure state machine for optional, user-controlled dock autohide.

One frozen :class:`AutohideState` plus one frozen event produces a new state.
The visible flag is always recomputed from the declared flags, never toggled
in place, so replaying the same events from the same start is deterministic.

It does not run a timer, read pointer or focus signals, talk to a compositor,
animate anything or apply visibility to a running dock. It does not model
keyboard focus within the dock, multi-monitor edges or a hidden-but-focused
dock; a host adapter must feed events and honour the result.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_EVENTS = 256

REASON_INITIAL = "initial"


class AutohideError(ValueError):
    """A state, event or event batch is not a valid autohide transition."""


@dataclass(frozen=True)
class AutohideState:
    """Immutable dock visibility decision.

    ``visible`` is derived by :func:`transition`; constructing a state with a
    contradictory flag/value pair is refused rather than trusted.
    """

    autohide_enabled: bool = False
    focused: bool = False
    modal: bool = False
    edge: bool = False
    visible: bool = True
    reason: str = REASON_INITIAL

    def __post_init__(self) -> None:
        for field in ("autohide_enabled", "focused", "modal", "edge", "visible"):
            if type(getattr(self, field)) is not bool:
                raise AutohideError(field + " must be a bool")
        if type(self.reason) is not str or not self.reason:
            raise AutohideError("reason must be a non-empty string")
        if len(self.reason) > 64:
            raise AutohideError("reason exceeds its character bound")
        expected = _visible(self.autohide_enabled, self.focused, self.modal,
                            self.edge)
        if self.visible is not expected:
            raise AutohideError("visible contradicts the state flags")


class AutohideEvent:
    """Marker base class; every concrete event is a frozen dataclass."""


@dataclass(frozen=True)
class AutohideToggled(AutohideEvent):
    enabled: bool

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise AutohideError("enabled must be a bool")


@dataclass(frozen=True)
class FocusGained(AutohideEvent):
    pass


@dataclass(frozen=True)
class FocusLost(AutohideEvent):
    pass


@dataclass(frozen=True)
class ModalOpened(AutohideEvent):
    pass


@dataclass(frozen=True)
class ModalClosed(AutohideEvent):
    pass


@dataclass(frozen=True)
class EdgeEntered(AutohideEvent):
    pass


@dataclass(frozen=True)
class EdgeLeft(AutohideEvent):
    pass


_EVENT_REASONS = (
    (AutohideToggled, "toggled"),
    (FocusGained, "focus-gained"),
    (FocusLost, "focus-lost"),
    (ModalOpened, "modal-opened"),
    (ModalClosed, "modal-closed"),
    (EdgeEntered, "edge-entered"),
    (EdgeLeft, "edge-left"),
)


def _visible(enabled: bool, focused: bool, modal: bool, edge: bool) -> bool:
    if not enabled:
        return True
    if modal:
        return False
    return edge or focused


def initial_state() -> AutohideState:
    """Return the default state: autohide off and the dock visible."""
    return AutohideState()


def transition(state: AutohideState, event: AutohideEvent) -> AutohideState:
    """Apply one event and return a new state; unknown events are refused."""
    if not isinstance(state, AutohideState):
        raise AutohideError("state must be an AutohideState")
    if not isinstance(event, AutohideEvent):
        raise AutohideError("event must be an AutohideEvent")
    enabled = state.autohide_enabled
    focused = state.focused
    modal = state.modal
    edge = state.edge
    if isinstance(event, AutohideToggled):
        enabled = event.enabled
    elif isinstance(event, FocusGained):
        focused = True
    elif isinstance(event, FocusLost):
        focused = False
    elif isinstance(event, ModalOpened):
        modal = True
    elif isinstance(event, ModalClosed):
        modal = False
    elif isinstance(event, EdgeEntered):
        edge = True
    elif isinstance(event, EdgeLeft):
        edge = False
    else:
        raise AutohideError("unsupported event")
    reason = next(reason for kind, reason in _EVENT_REASONS
                  if isinstance(event, kind))
    return AutohideState(
        autohide_enabled=enabled,
        focused=focused,
        modal=modal,
        edge=edge,
        visible=_visible(enabled, focused, modal, edge),
        reason=reason,
    )


def apply_events(state: AutohideState, events: tuple) -> AutohideState:
    """Replay a bounded sequence of events in order."""
    if not isinstance(state, AutohideState):
        raise AutohideError("state must be an AutohideState")
    if type(events) not in (tuple, list):
        raise AutohideError("events must be a tuple or list")
    if len(events) > MAX_EVENTS:
        raise AutohideError("too many events")
    current = state
    for event in events:
        current = transition(current, event)
    return current
