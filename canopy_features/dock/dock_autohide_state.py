"""Pure state machine for optional user-controlled dock autohide visibility.

The module models dock visibility as immutable state transitions driven by
focus, modal-window and edge events. It performs no I/O, Qt, compositor or
service work and keeps all collections bounded.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_ID_LENGTH = 128


def _valid_id(value: object) -> bool:
    return type(value) is str and bool(value) and len(value) <= MAX_ID_LENGTH


@dataclass(frozen=True)
class AutohideState:
    autohide_enabled: bool
    visible: bool
    focused: bool
    modal: bool
    edge: bool
    reason: str

    def __post_init__(self) -> None:
        if type(self.autohide_enabled) is not bool:
            raise ValueError("autohide_enabled must be a bool")
        if type(self.visible) is not bool:
            raise ValueError("visible must be a bool")
        if type(self.focused) is not bool:
            raise ValueError("focused must be a bool")
        if type(self.modal) is not bool:
            raise ValueError("modal must be a bool")
        if type(self.edge) is not bool:
            raise ValueError("edge must be a bool")
        if type(self.reason) is not str or not self.reason:
            raise ValueError("reason must be a non-empty string")


VisibilityState = AutohideState
DockAutohideState = AutohideState


@dataclass(frozen=True)
class AutohideToggled:
    enabled: bool


@dataclass(frozen=True)
class FocusGained:
    pass


@dataclass(frozen=True)
class FocusLost:
    pass


@dataclass(frozen=True)
class ModalOpened:
    pass


@dataclass(frozen=True)
class ModalClosed:
    pass


@dataclass(frozen=True)
class EdgeEntered:
    pass


@dataclass(frozen=True)
class EdgeLeft:
    pass


Event = (AutohideToggled | FocusGained | FocusLost | ModalOpened
         | ModalClosed | EdgeEntered | EdgeLeft)


def empty() -> AutohideState:
    return AutohideState(
        autohide_enabled=False, visible=True, focused=False,
        modal=False, edge=False, reason="initial")


def initial() -> AutohideState:
    return empty()


def initial_state() -> AutohideState:
    return empty()


def _visible(state: AutohideState) -> bool:
    if not state.autohide_enabled:
        return True
    if state.modal:
        return False
    if state.edge:
        return True
    return state.focused


def apply_event(state: AutohideState, event: object) -> AutohideState:
    if not isinstance(state, AutohideState):
        raise ValueError("state must be an AutohideState")
    if isinstance(event, AutohideToggled):
        if type(event.enabled) is not bool:
            raise ValueError("enabled must be a bool")
        new_state = AutohideState(
            autohide_enabled=event.enabled, visible=state.visible,
            focused=state.focused, modal=state.modal, edge=state.edge,
            reason="toggled")
        return AutohideState(
            autohide_enabled=event.enabled,
            visible=_visible(new_state),
            focused=state.focused, modal=state.modal, edge=state.edge,
            reason="toggled")
    if isinstance(event, FocusGained):
        new = AutohideState(
            autohide_enabled=state.autohide_enabled, visible=state.visible,
            focused=True, modal=state.modal, edge=state.edge, reason="focus-gained")
        return AutohideState(
            autohide_enabled=state.autohide_enabled,
            visible=_visible(new),
            focused=True, modal=state.modal, edge=state.edge,
            reason="focus-gained")
    if isinstance(event, FocusLost):
        new = AutohideState(
            autohide_enabled=state.autohide_enabled, visible=state.visible,
            focused=False, modal=state.modal, edge=state.edge, reason="focus-lost")
        return AutohideState(
            autohide_enabled=state.autohide_enabled,
            visible=_visible(new),
            focused=False, modal=state.modal, edge=state.edge,
            reason="focus-lost")
    if isinstance(event, ModalOpened):
        new = AutohideState(
            autohide_enabled=state.autohide_enabled, visible=state.visible,
            focused=state.focused, modal=True, edge=state.edge, reason="modal-opened")
        return AutohideState(
            autohide_enabled=state.autohide_enabled,
            visible=_visible(new),
            focused=state.focused, modal=True, edge=state.edge,
            reason="modal-opened")
    if isinstance(event, ModalClosed):
        new = AutohideState(
            autohide_enabled=state.autohide_enabled, visible=state.visible,
            focused=state.focused, modal=False, edge=state.edge, reason="modal-closed")
        return AutohideState(
            autohide_enabled=state.autohide_enabled,
            visible=_visible(new),
            focused=state.focused, modal=False, edge=state.edge,
            reason="modal-closed")
    if isinstance(event, EdgeEntered):
        new = AutohideState(
            autohide_enabled=state.autohide_enabled, visible=state.visible,
            focused=state.focused, modal=state.modal, edge=True, reason="edge-entered")
        return AutohideState(
            autohide_enabled=state.autohide_enabled,
            visible=_visible(new),
            focused=state.focused, modal=state.modal, edge=True,
            reason="edge-entered")
    if isinstance(event, EdgeLeft):
        new = AutohideState(
            autohide_enabled=state.autohide_enabled, visible=state.visible,
            focused=state.focused, modal=state.modal, edge=False, reason="edge-left")
        return AutohideState(
            autohide_enabled=state.autohide_enabled,
            visible=_visible(new),
            focused=state.focused, modal=state.modal, edge=False,
            reason="edge-left")
    raise ValueError("unsupported event")


def apply_events(state: AutohideState, events) -> AutohideState:
    if not isinstance(state, AutohideState):
        raise ValueError("state must be an AutohideState")
    if type(events) in (str, bytes) or not isinstance(events, (list, tuple)):
        raise ValueError("events must be a sequence")
    if len(events) > 1024:
        raise ValueError("too many events")
    current = state
    for event in events:
        current = apply_event(current, event)
    return current


def is_visible(state: AutohideState) -> bool:
    if not isinstance(state, AutohideState):
        raise ValueError("state must be an AutohideState")
    return state.visible


def should_hide(state: AutohideState) -> bool:
    if not isinstance(state, AutohideState):
        raise ValueError("state must be an AutohideState")
    return not state.visible


def set_autohide(state: AutohideState, enabled: bool) -> AutohideState:
    return apply_event(state, AutohideToggled(enabled=enabled))


def toggle_autohide(state: AutohideState, enabled=None) -> AutohideState:
    if enabled is None:
        enabled = not state.autohide_enabled
    return apply_event(state, AutohideToggled(enabled=bool(enabled)))


# Aliases
apply = apply_event
step = apply_event
transition = apply_event