"""Pure, total and replayable state machine for optional dock autohide.

One frozen :class:`AutohideState` plus one frozen event produces a new state.
``visible`` is always recomputed from the declared facts, never toggled in
place, so replaying the same events from the same start is deterministic.

Every input the module reads is listed in :data:`INPUTS`.  An input the
machine cannot represent is refused with :class:`AutohideRejected` carrying a
named code from :data:`REJECTION_CODES`; nothing is defaulted silently.

Time is a caller-supplied integer carried by each event (``tick``).  The
module never reads a clock, performs I/O, or keeps mutable global state.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_EVENTS = 256

# Event reasons: why the input arrived.  The seven original event reasons are
# kept byte-identical so no pre-existing verdict or replay line moves.
REASON_INITIAL = "initial"

# Decision reasons: why the dock is visible or hidden afterwards.  A Rust port
# compares these strings operation by operation.
DECISION_ALWAYS_VISIBLE = "always-visible"
DECISION_HIDDEN_FULLSCREEN = "hidden-fullscreen"
DECISION_HELD_MENU_OPEN = "held-menu-open"
DECISION_REVEALED_DRAG = "revealed-drag"
DECISION_HIDDEN_MODAL = "hidden-modal"
DECISION_REVEALED_ATTENTION = "revealed-attention"
DECISION_REVEALED_EDGE = "revealed-edge"
DECISION_REVEALED_FOCUS = "revealed-focus"
DECISION_HELD_DELAY = "held-delay"
DECISION_HIDDEN_IDLE = "hidden-idle"

REVEAL_POINTER = "pointer-edge"
REVEAL_ATTENTION = "attention"
REVEAL_FOCUS = "focus"
REVEAL_MENU = "menu"
REVEAL_DRAG = "drag"
REVEAL_REASONS = (
    REVEAL_POINTER,
    REVEAL_ATTENTION,
    REVEAL_FOCUS,
    REVEAL_MENU,
    REVEAL_DRAG,
)

CODE_NON_INTEGER_DELAY = "non-integer-delay"
CODE_NEGATIVE_DELAY = "negative-delay"
CODE_NON_INTEGER_EDGE_MARGIN = "non-integer-edge-margin"
CODE_NEGATIVE_EDGE_MARGIN = "negative-edge-margin"
CODE_NON_INTEGER_TICK = "non-integer-tick"
CODE_NEGATIVE_TICK = "negative-tick"
CODE_NON_MONOTONIC_TICK = "non-monotonic-tick"
CODE_INVALID_POINTER_DISTANCE = "invalid-pointer-distance"
CODE_UNKNOWN_REVEAL_REASON = "unknown-reveal-reason"
CODE_SIMULTANEOUS_OWNERS = "simultaneous-owners"
CODE_UNKNOWN_INPUT = "unknown-input"

REJECTION_CODES = (
    CODE_NON_INTEGER_DELAY,
    CODE_NEGATIVE_DELAY,
    CODE_NON_INTEGER_EDGE_MARGIN,
    CODE_NEGATIVE_EDGE_MARGIN,
    CODE_NON_INTEGER_TICK,
    CODE_NEGATIVE_TICK,
    CODE_NON_MONOTONIC_TICK,
    CODE_INVALID_POINTER_DISTANCE,
    CODE_UNKNOWN_REVEAL_REASON,
    CODE_SIMULTANEOUS_OWNERS,
    CODE_UNKNOWN_INPUT,
)


class AutohideError(ValueError):
    """A state, event or event batch is not a valid autohide transition."""


class AutohideRejected(AutohideError):
    """An input the machine cannot represent, refused with a named code."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(code + ": " + detail)


@dataclass(frozen=True)
class AutohideInput:
    """One declared input the module reads, for the porting checklist."""

    name: str
    kind: str
    origin: str


INPUTS = (
    AutohideInput("autohide_enabled", "bool", "state"),
    AutohideInput("focused", "bool", "state"),
    AutohideInput("modal", "bool", "state"),
    AutohideInput("edge", "bool", "state"),
    AutohideInput("visible", "bool", "state"),
    AutohideInput("reason", "non-empty-str<=64", "state"),
    AutohideInput("menu_open", "bool", "state"),
    AutohideInput("fullscreen", "bool", "state"),
    AutohideInput("attention", "bool", "state"),
    AutohideInput("dragging", "bool", "state"),
    AutohideInput("hold", "bool", "state"),
    AutohideInput("delay_ticks", "int>=0", "state"),
    AutohideInput("edge_margin", "int>=0", "state"),
    AutohideInput("last_reveal_tick", "int>=0", "state"),
    AutohideInput("enabled", "bool", "event.AutohideToggled"),
    AutohideInput("tick", "int>=0", "event"),
    AutohideInput("distance", "int>=0", "event.PointerMoved"),
    AutohideInput("reason", "reveal-reason", "event.RevealRequested/Released"),
    AutohideInput("events", "sequence<=256", "replay"),
)


def input_names() -> tuple:
    """Return the sorted names of every input the module reads."""
    return tuple(sorted({entry.name for entry in INPUTS}))


def _check_int(name: str, value, non_integer_code: str,
               negative_code: str = "") -> int:
    if type(value) is not int:
        raise AutohideRejected(non_integer_code, name + " must be an integer")
    if negative_code and value < 0:
        raise AutohideRejected(negative_code, name + " must not be negative")
    return value


def _check_tick(value) -> int:
    return _check_int("tick", value, CODE_NON_INTEGER_TICK, CODE_NEGATIVE_TICK)


def _check_reveal_reason(reason) -> str:
    if type(reason) is not str or reason not in REVEAL_REASONS:
        raise AutohideRejected(
            CODE_UNKNOWN_REVEAL_REASON,
            "reveal reason is not one of " + ", ".join(REVEAL_REASONS))
    return reason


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
    menu_open: bool = False
    fullscreen: bool = False
    attention: bool = False
    dragging: bool = False
    hold: bool = False
    delay_ticks: int = 0
    edge_margin: int = 0
    last_reveal_tick: int = 0

    def __post_init__(self) -> None:
        for field in ("autohide_enabled", "focused", "modal", "edge",
                      "visible", "menu_open", "fullscreen", "attention",
                      "dragging", "hold"):
            if type(getattr(self, field)) is not bool:
                raise AutohideError(field + " must be a bool")
        if type(self.reason) is not str or not self.reason:
            raise AutohideError("reason must be a non-empty string")
        if len(self.reason) > 64:
            raise AutohideError("reason exceeds its character bound")
        _check_int("delay_ticks", self.delay_ticks, CODE_NON_INTEGER_DELAY,
                   CODE_NEGATIVE_DELAY)
        _check_int("edge_margin", self.edge_margin,
                   CODE_NON_INTEGER_EDGE_MARGIN, CODE_NEGATIVE_EDGE_MARGIN)
        _check_int("last_reveal_tick", self.last_reveal_tick,
                   CODE_NON_INTEGER_TICK, CODE_NEGATIVE_TICK)
        expected = _visible(
            self.autohide_enabled, self.focused, self.modal, self.edge,
            self.menu_open, self.fullscreen, self.attention, self.dragging,
            self.hold)
        if self.visible is not expected:
            raise AutohideError("visible contradicts the state flags")


class AutohideEvent:
    """Marker base class; every concrete event is a frozen dataclass."""

    # Concrete events redeclare ``tick`` as a dataclass field; the base keeps
    # the attribute so a static reader never sees an unknown member.
    tick: int = 0


@dataclass(frozen=True)
class AutohideToggled(AutohideEvent):
    enabled: bool
    tick: int = 0

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise AutohideError("enabled must be a bool")
        _check_tick(self.tick)


@dataclass(frozen=True)
class FocusGained(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class FocusLost(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class ModalOpened(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class ModalClosed(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class EdgeEntered(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class EdgeLeft(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class PointerMoved(AutohideEvent):
    """Pointer distance from the dock edge, in caller-defined units."""

    distance: int
    tick: int = 0

    def __post_init__(self) -> None:
        _check_int("distance", self.distance, CODE_INVALID_POINTER_DISTANCE,
                   CODE_INVALID_POINTER_DISTANCE)
        _check_tick(self.tick)


@dataclass(frozen=True)
class MenuOpened(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class MenuClosed(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class FullscreenEntered(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class FullscreenLeft(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class AttentionRequested(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class AttentionCleared(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class DragStarted(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class DragEnded(AutohideEvent):
    tick: int = 0

    def __post_init__(self) -> None:
        _check_tick(self.tick)


@dataclass(frozen=True)
class RevealRequested(AutohideEvent):
    """Host request to reveal for a named reason; feeds the matching fact."""

    reason: str
    tick: int = 0

    def __post_init__(self) -> None:
        _check_reveal_reason(self.reason)
        _check_tick(self.tick)


@dataclass(frozen=True)
class RevealReleased(AutohideEvent):
    reason: str
    tick: int = 0

    def __post_init__(self) -> None:
        _check_reveal_reason(self.reason)
        _check_tick(self.tick)


_EVENT_REASONS = (
    (AutohideToggled, "toggled"),
    (FocusGained, "focus-gained"),
    (FocusLost, "focus-lost"),
    (ModalOpened, "modal-opened"),
    (ModalClosed, "modal-closed"),
    (EdgeEntered, "edge-entered"),
    (EdgeLeft, "edge-left"),
    (PointerMoved, "pointer-moved"),
    (MenuOpened, "menu-opened"),
    (MenuClosed, "menu-closed"),
    (FullscreenEntered, "fullscreen-entered"),
    (FullscreenLeft, "fullscreen-left"),
    (AttentionRequested, "attention-requested"),
    (AttentionCleared, "attention-cleared"),
    (DragStarted, "drag-started"),
    (DragEnded, "drag-ended"),
    (RevealRequested, "reveal-requested"),
    (RevealReleased, "reveal-released"),
)

_REVEAL_FACTS = (
    (REVEAL_POINTER, "edge"),
    (REVEAL_ATTENTION, "attention"),
    (REVEAL_FOCUS, "focused"),
    (REVEAL_MENU, "menu_open"),
    (REVEAL_DRAG, "dragging"),
)


def _reveal_fact(reason: str) -> str:
    for name, fact in _REVEAL_FACTS:
        if name == reason:
            return fact
    raise AutohideRejected(CODE_UNKNOWN_REVEAL_REASON,
                           "reveal reason is not one of " + ", ".join(
                               REVEAL_REASONS))


def _visible(enabled: bool, focused: bool, modal: bool, edge: bool,
             menu_open: bool = False, fullscreen: bool = False,
             attention: bool = False, dragging: bool = False,
             hold: bool = False) -> bool:
    if not enabled:
        return True
    if fullscreen:
        return False
    if menu_open or dragging:
        return True
    if modal:
        return False
    return edge or focused or attention or hold


def _event_reason(event: AutohideEvent) -> str:
    for kind, reason in _EVENT_REASONS:
        if isinstance(event, kind):
            return reason
    raise AutohideRejected(CODE_UNKNOWN_INPUT, "unsupported event")


def _decide(enabled: bool, focused: bool, modal: bool, edge: bool,
            menu_open: bool, fullscreen: bool, attention: bool,
            dragging: bool, tick: int, last_reveal_tick: int,
            delay_ticks: int) -> tuple:
    """Return (visible, decision reason, last reveal tick, delay hold).

    Precedence is fixed and total: disabled, fullscreen, menu, drag, modal,
    attention, edge, focus, delay hold, idle hide.
    """
    if not enabled:
        return True, DECISION_ALWAYS_VISIBLE, tick, False
    if fullscreen:
        return False, DECISION_HIDDEN_FULLSCREEN, last_reveal_tick, False
    if menu_open:
        return True, DECISION_HELD_MENU_OPEN, tick, False
    if dragging:
        return True, DECISION_REVEALED_DRAG, tick, False
    if modal:
        return False, DECISION_HIDDEN_MODAL, last_reveal_tick, False
    if attention:
        return True, DECISION_REVEALED_ATTENTION, tick, False
    if edge:
        return True, DECISION_REVEALED_EDGE, tick, False
    if focused:
        return True, DECISION_REVEALED_FOCUS, tick, False
    if delay_ticks and tick - last_reveal_tick < delay_ticks:
        return True, DECISION_HELD_DELAY, last_reveal_tick, True
    return False, DECISION_HIDDEN_IDLE, last_reveal_tick, False


def _finish(state: AutohideState, enabled: bool, focused: bool, modal: bool,
            edge: bool, menu_open: bool, fullscreen: bool, attention: bool,
            dragging: bool, tick: int, last_reveal_tick: int,
            event_reason: str) -> tuple:
    visible, decision, reveal_tick, hold = _decide(
        enabled, focused, modal, edge, menu_open, fullscreen, attention,
        dragging, tick, last_reveal_tick, state.delay_ticks)
    new_state = AutohideState(
        autohide_enabled=enabled,
        focused=focused,
        modal=modal,
        edge=edge,
        visible=visible,
        reason=event_reason,
        menu_open=menu_open,
        fullscreen=fullscreen,
        attention=attention,
        dragging=dragging,
        hold=hold,
        delay_ticks=state.delay_ticks,
        edge_margin=state.edge_margin,
        last_reveal_tick=reveal_tick,
    )
    return new_state, decision


def _apply(state: AutohideState, event: AutohideEvent) -> tuple:
    """Return (new state, decision reason) for one event."""
    if not isinstance(state, AutohideState):
        raise AutohideError("state must be an AutohideState")
    if not isinstance(event, AutohideEvent):
        raise AutohideError("event must be an AutohideEvent")
    enabled = state.autohide_enabled
    focused = state.focused
    modal = state.modal
    edge = state.edge
    menu_open = state.menu_open
    fullscreen = state.fullscreen
    attention = state.attention
    dragging = state.dragging
    tick = event.tick
    last_reveal_tick = state.last_reveal_tick
    event_reason = _event_reason(event)
    if isinstance(event, AutohideToggled):
        enabled = event.enabled
        if enabled:
            # Enabling starts the delay window at this tick.
            last_reveal_tick = tick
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
    elif isinstance(event, PointerMoved):
        was_edge = edge
        edge = event.distance <= state.edge_margin
        if edge and not was_edge:
            event_reason = "edge-entered"
        elif was_edge and not edge:
            event_reason = "edge-left"
    elif isinstance(event, MenuOpened):
        menu_open = True
    elif isinstance(event, MenuClosed):
        menu_open = False
    elif isinstance(event, FullscreenEntered):
        fullscreen = True
    elif isinstance(event, FullscreenLeft):
        fullscreen = False
    elif isinstance(event, AttentionRequested):
        attention = True
    elif isinstance(event, AttentionCleared):
        attention = False
    elif isinstance(event, DragStarted):
        dragging = True
    elif isinstance(event, DragEnded):
        dragging = False
    elif isinstance(event, RevealRequested):
        fact = _reveal_fact(event.reason)
        if fact == "edge":
            edge = True
        elif fact == "attention":
            attention = True
        elif fact == "focused":
            focused = True
        elif fact == "menu_open":
            menu_open = True
        else:
            dragging = True
    elif isinstance(event, RevealReleased):
        fact = _reveal_fact(event.reason)
        if fact == "edge":
            edge = False
        elif fact == "attention":
            attention = False
        elif fact == "focused":
            focused = False
        elif fact == "menu_open":
            menu_open = False
        else:
            dragging = False
    else:
        raise AutohideRejected(CODE_UNKNOWN_INPUT, "unsupported event")
    return _finish(state, enabled, focused, modal, edge, menu_open, fullscreen,
                   attention, dragging, tick, last_reveal_tick, event_reason)


def initial_state(delay_ticks: int = 0, edge_margin: int = 0) -> AutohideState:
    """Return the default state: autohide off, dock visible, no delay."""
    return AutohideState(delay_ticks=delay_ticks, edge_margin=edge_margin)


def transition(state: AutohideState, event: AutohideEvent) -> AutohideState:
    """Apply one event and return a new state; unknown events are refused."""
    return _apply(state, event)[0]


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


@dataclass(frozen=True)
class Transition:
    """One replayed step: the input, the decision it produced and the state."""

    index: int
    tick: int
    event: str
    event_reason: str
    decision: str
    visible: bool
    state: AutohideState

    def as_row(self) -> dict:
        """Return a stable-key row a Rust port can compare field by field."""
        return {
            "index": self.index,
            "tick": self.tick,
            "event": self.event,
            "event_reason": self.event_reason,
            "decision": self.decision,
            "visible": self.visible,
        }


@dataclass(frozen=True)
class Replay:
    """Deterministic transition list plus the final state."""

    transitions: tuple
    final: AutohideState

    def rows(self) -> tuple:
        return tuple(step.as_row() for step in self.transitions)

    def decisions(self) -> tuple:
        return tuple((step.tick, step.event, step.decision, step.visible)
                     for step in self.transitions)


def _claims_reveal(event: AutohideEvent, edge_margin: int) -> bool:
    """True when the event asserts a reveal right for its tick."""
    if isinstance(event, (FocusGained, MenuOpened, AttentionRequested,
                          DragStarted, RevealRequested)):
        return True
    if isinstance(event, PointerMoved):
        return event.distance <= edge_margin
    return False


def replay(events, state: AutohideState | None = None) -> Replay:
    """Replay a sequence and return every transition, in order.

    Ticks must be non-decreasing, and two events that both assert a reveal
    right within one tick are refused: the ordering would be ambiguous and
    that transition would need two simultaneous owners.
    """
    if state is None:
        state = initial_state()
    if not isinstance(state, AutohideState):
        raise AutohideError("state must be an AutohideState")
    if type(events) not in (tuple, list):
        raise AutohideError("events must be a tuple or list")
    if len(events) > MAX_EVENTS:
        raise AutohideError("too many events")
    steps = []
    current = state
    current_tick = None
    claimants = 0
    for index, event in enumerate(events):
        if not isinstance(event, AutohideEvent):
            raise AutohideRejected(CODE_UNKNOWN_INPUT,
                                   "event must be an AutohideEvent")
        tick = event.tick
        if current_tick is not None and tick < current_tick:
            raise AutohideRejected(
                CODE_NON_MONOTONIC_TICK,
                "tick " + str(tick) + " precedes tick " + str(current_tick))
        if tick != current_tick:
            current_tick = tick
            claimants = 0
        if _claims_reveal(event, current.edge_margin):
            claimants += 1
            if claimants > 1:
                raise AutohideRejected(
                    CODE_SIMULTANEOUS_OWNERS,
                    "two reveal owners in tick " + str(tick))
        new_state, decision = _apply(current, event)
        steps.append(Transition(
            index=index,
            tick=tick,
            event=type(event).__name__,
            event_reason=new_state.reason,
            decision=decision,
            visible=new_state.visible,
            state=new_state,
        ))
        current = new_state
    return Replay(transitions=tuple(steps), final=current)
