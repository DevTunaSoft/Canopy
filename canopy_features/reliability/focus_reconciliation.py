"""Deterministic focus-selection recovery for a bounded set of windows.

Focus is tracked by stable window identity, never by a positional index, so a
window that disappears cannot leave a stale selection pointing at a different
window. Every transition takes a frozen :class:`WindowFocus` and returns a new
one, so a host can replay real window events (open, close, select, next,
previous) and a test can assert the outcome without a display.

When the focused window dies, the deterministic survivor is the window that
shifts into the vacated slot, matching a list/GridView model; when the last
item dies, focus wraps to the new last item. An empty set has no focus.

It does not import Qt, open a window, talk to a compositor, poll, spawn
threads, read a clock or use randomness, and it proves nothing about a live
desktop session. The compiled application must wire these transitions to real
window events before any keyboard-focus behaviour is claimed. This module also
does not decide window ordering - the caller supplies that order.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Tuple, Union

DEFAULT_MAX_WINDOWS = 256
MAX_ID_BYTES = 256

WindowId = Union[str, int]

# Transition reasons, exposed so a host can log why focus moved.
FOCUSED_FIRST = "focused-first"
ADDED = "added"
ALREADY_PRESENT = "already-present"
ALREADY_ABSENT = "already-absent"
REMOVED_UNFOCUSED = "removed-unfocused"
FOCUS_LOST_EMPTY = "focus-lost-empty"
RECOVERED_NEXT = "recovered-next"
RECOVERED_PREVIOUS = "recovered-previous"
SELECTED = "selected"
UNCHANGED = "unchanged"
CYCLED = "cycled"
EMPTY = "empty"

REASONS: Tuple[str, ...] = (
    FOCUSED_FIRST, ADDED, ALREADY_PRESENT, ALREADY_ABSENT, REMOVED_UNFOCUSED,
    FOCUS_LOST_EMPTY,
    RECOVERED_NEXT, RECOVERED_PREVIOUS, SELECTED, UNCHANGED, CYCLED, EMPTY,
)


class FocusError(ValueError):
    """Invalid window identity, unknown window, or capacity exceeded."""


def _require_window(window: object) -> WindowId:
    if type(window) is str:
        try:
            encoded = window.encode("utf-8", "strict")
        except UnicodeError as exc:
            raise FocusError("invalid window id encoding") from exc
        if len(encoded) > MAX_ID_BYTES:
            raise FocusError("window id exceeds the byte bound")
        return window
    if type(window) is int:
        return window
    raise FocusError("window id must be a str or int")


@dataclass(frozen=True)
class FocusResult:
    """Outcome of one focus operation; immutable so callers cannot corrupt it."""

    previous: Optional[WindowId]
    current: Optional[WindowId]
    reason: str
    changed: bool

    def __post_init__(self) -> None:
        if self.reason not in REASONS:
            raise FocusError("unknown transition reason %r" % (self.reason,))
        if type(self.changed) is not bool:
            raise FocusError("changed must be a bool")


@dataclass(frozen=True)
class FocusTransition:
    """The new state plus the reason focus moved; both are immutable."""

    state: "WindowFocus"
    result: FocusResult


@dataclass(frozen=True)
class WindowFocus:
    """Ordered, bounded focus model. ``current`` is None only when empty."""

    windows: Tuple[WindowId, ...] = ()
    current: Optional[WindowId] = None
    max_windows: int = DEFAULT_MAX_WINDOWS

    def __post_init__(self) -> None:
        if (type(self.max_windows) is not int
                or not 1 <= self.max_windows <= DEFAULT_MAX_WINDOWS):
            raise FocusError("max_windows must be an int between 1 and 256")
        if type(self.windows) is not tuple:
            raise FocusError("windows must be a tuple of window ids")
        if len(self.windows) > self.max_windows:
            raise FocusError("window capacity reached")
        seen = set()
        for window in self.windows:
            _require_window(window)
            if window in seen:
                raise FocusError("duplicate window id")
            seen.add(window)
        if self.current is not None and self.current not in seen:
            raise FocusError("current must be a live window or None")

    def __len__(self) -> int:
        return len(self.windows)

    @property
    def focus(self) -> Optional[WindowId]:
        """The focused window, or None when nothing is focusable."""
        return self.current


def new_focus(
    windows: Sequence[WindowId] = (),
    *,
    max_windows: int = DEFAULT_MAX_WINDOWS,
) -> WindowFocus:
    """Validate ``windows`` and focus the first one (or nothing when empty).

    Duplicate ids are refused rather than collapsed, so a host cannot silently
    lose a window it believes it registered.
    """
    if isinstance(windows, (str, bytes)) or not isinstance(windows, (tuple, list)):
        raise FocusError("windows must be a tuple or list of window ids")
    if (type(max_windows) is not int
            or not 1 <= max_windows <= DEFAULT_MAX_WINDOWS):
        raise FocusError("max_windows must be an int between 1 and 256")
    if len(windows) > max_windows:
        raise FocusError("window capacity reached")
    ordered = tuple(_require_window(window) for window in windows)
    state = WindowFocus(ordered, ordered[0] if ordered else None, max_windows)
    return state


def add(state: WindowFocus, window: WindowId) -> FocusTransition:
    """Append a live window; the first window added takes focus."""
    _require_state(state)
    window = _require_window(window)
    if window in state.windows:
        return FocusTransition(
            state, FocusResult(state.current, state.current, ALREADY_PRESENT, False))
    if len(state.windows) >= state.max_windows:
        raise FocusError("window capacity reached")
    previous = state.current
    windows = state.windows + (window,)
    if previous is None:
        return FocusTransition(
            WindowFocus(windows, window, state.max_windows),
            FocusResult(previous, window, FOCUSED_FIRST, True))
    return FocusTransition(
        WindowFocus(windows, previous, state.max_windows),
        FocusResult(previous, previous, ADDED, False))


def remove(state: WindowFocus, window: WindowId) -> FocusTransition:
    """Window death: if it held focus, move to a deterministic survivor."""
    _require_state(state)
    window = _require_window(window)
    if window not in state.windows:
        return FocusTransition(
            state, FocusResult(state.current, state.current, ALREADY_ABSENT, False))
    previous = state.current
    index = state.windows.index(window)
    windows = state.windows[:index] + state.windows[index + 1:]
    if previous != window:
        return FocusTransition(
            WindowFocus(windows, previous, state.max_windows),
            FocusResult(previous, previous, REMOVED_UNFOCUSED, False))
    if not windows:
        return FocusTransition(
            WindowFocus((), None, state.max_windows),
            FocusResult(previous, None, FOCUS_LOST_EMPTY, True))
    if index < len(windows):
        survivor, reason = windows[index], RECOVERED_NEXT
    else:
        survivor, reason = windows[-1], RECOVERED_PREVIOUS
    return FocusTransition(
        WindowFocus(windows, survivor, state.max_windows),
        FocusResult(previous, survivor, reason, True))


def focus_window(state: WindowFocus, window: WindowId) -> FocusTransition:
    """Explicitly select a live window; unknown windows are refused."""
    _require_state(state)
    window = _require_window(window)
    if window not in state.windows:
        raise FocusError("window not present")
    if state.current == window:
        return FocusTransition(
            state, FocusResult(window, window, UNCHANGED, False))
    return FocusTransition(
        WindowFocus(state.windows, window, state.max_windows),
        FocusResult(state.current, window, SELECTED, True))


def cycle(state: WindowFocus, delta: int) -> FocusTransition:
    """Move focus by ``delta`` slots in window order, wrapping at either end."""
    _require_state(state)
    if type(delta) is not int or delta == 0:
        raise FocusError("delta must be a non-zero int")
    previous = state.current
    if not state.windows:
        return FocusTransition(state, FocusResult(previous, None, EMPTY, False))
    if previous is None:
        index = 0 if delta > 0 else len(state.windows) - 1
    else:
        index = (state.windows.index(previous) + delta) % len(state.windows)
    current = state.windows[index]
    return FocusTransition(
        WindowFocus(state.windows, current, state.max_windows),
        FocusResult(previous, current, CYCLED, current != previous))


def next_window(state: WindowFocus) -> FocusTransition:
    """Repeatable 'next window' shortcut (wraps at the end)."""
    return cycle(state, 1)


def previous_window(state: WindowFocus) -> FocusTransition:
    """Repeatable 'previous window' shortcut (wraps at the start)."""
    return cycle(state, -1)


def _require_state(state: object) -> WindowFocus:
    if not isinstance(state, WindowFocus):
        raise FocusError("state must be a WindowFocus")
    return state
