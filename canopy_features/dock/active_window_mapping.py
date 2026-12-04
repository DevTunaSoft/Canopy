"""Offline mapping from focused window IDs to trusted Classic dock tiles.

A pure, event-driven model: each transition takes a frozen :class:`FocusState`
plus one explicit observation and returns a new state with a
:class:`MappingResult` explaining the outcome. Nothing is observed here - a
future reviewed Qt/compositor adapter must feed it focus events, and the caller
owns event ordering and lifecycle.

Trust model: only names in :data:`TRUSTED_TILES` (the settled Classic dock set)
can ever be returned. Owner-to-tile resolution uses an explicit allowlist;
window event data can never add an entry, and an owner outside the allowlist
maps to no tile (fail closed). Focus events carry a host/compositor sequence
number, so a late or out-of-order event cannot override a newer focus; an equal
sequence is applied, last writer wins.

It does not import Qt, open a window, talk to a compositor, poll, spawn
threads, read a clock or use randomness, and it proves nothing about a live
desktop session. This module also does not decide which window should be
focused - the host supplies that.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional, Tuple, TypeGuard

# Exact settled Classic dock labels. Nothing from a window event can create a
# tile outside this set. Mirrors the approved icon manifest and Main.qml.
TRUSTED_TILES = frozenset({
    "Browser", "Mail", "Files", "Calendar",
    "Photos", "Music", "Terminal", "Settings",
})

# Trusted owner -> tile allowlist. Tokens mirror the exact desktop IDs in
# SystemAppLauncher.cpp so a focused window resolves to the same tile its
# launcher would open. Ambiguous IDs (e.g. org.gnome.Evolution.desktop,
# listed for both Mail and Calendar) are intentionally absent: ambiguity fails
# closed instead of guessing a tile. A future host adapter supplies its own
# curated allowlist, still restricted to TRUSTED_TILES.
DEFAULT_OWNER_TILES: Tuple[Tuple[str, str], ...] = (
    ("firefox.desktop", "Browser"),
    ("org.mozilla.firefox.desktop", "Browser"),
    ("chromium.desktop", "Browser"),
    ("google-chrome.desktop", "Browser"),
    ("org.gnome.Epiphany.desktop", "Browser"),
    ("thunderbird.desktop", "Mail"),
    ("org.mozilla.Thunderbird.desktop", "Mail"),
    ("nemo.desktop", "Files"),
    ("org.gnome.Nautilus.desktop", "Files"),
    ("thunar.desktop", "Files"),
    ("org.gnome.Calendar.desktop", "Calendar"),
    ("pix.desktop", "Photos"),
    ("org.gnome.Loupe.desktop", "Photos"),
    ("gthumb.desktop", "Photos"),
    ("rhythmbox.desktop", "Music"),
    ("org.gnome.Rhythmbox3.desktop", "Music"),
    ("org.gnome.Lollypop.desktop", "Music"),
    ("gnome-terminal.desktop", "Terminal"),
    ("org.gnome.Terminal.desktop", "Terminal"),
    ("mate-terminal.desktop", "Terminal"),
    ("xfce4-terminal.desktop", "Terminal"),
    ("cinnamon-settings.desktop", "Settings"),
    ("org.gnome.Settings.desktop", "Settings"),
    ("xfce4-settings-manager.desktop", "Settings"),
)

# Bounds keep inputs finite and memory constant; the model has no dynamic growth.
MAX_OWNER_ENTRIES = 256
MAX_OWNER_CHARS = 128
MAX_WINDOW_ID = 1_000_000_000_000
MAX_SEQUENCE = 1_000_000_000_000

STATE_FOCUSED = "focused"
STATE_CLOSED = "closed"

MAPPED = "MAPPED"
UNKNOWN_OWNER = "UNKNOWN_OWNER"
STALE_EVENT = "STALE_EVENT"
IGNORED = "IGNORED"
WINDOW_CLOSED = "WINDOW_CLOSED"
STATUSES: Tuple[str, ...] = (
    MAPPED, UNKNOWN_OWNER, STALE_EVENT, IGNORED, WINDOW_CLOSED,
)


class MappingError(ValueError):
    """Invalid allowlist, event or host payload at a trust boundary."""


def _valid_window_id(window_id: object) -> TypeGuard[int]:
    return type(window_id) is int and 1 <= window_id <= MAX_WINDOW_ID


def _valid_sequence(sequence: object) -> TypeGuard[int]:
    return type(sequence) is int and 0 <= sequence <= MAX_SEQUENCE


def _valid_owner(owner: object) -> bool:
    return type(owner) is str and 0 < len(owner) <= MAX_OWNER_CHARS


@dataclass(frozen=True)
class OwnerAllowlist:
    """Explicit, bounded owner-to-tile table supplied by trusted host code."""

    entries: Tuple[Tuple[str, str], ...] = DEFAULT_OWNER_TILES

    def __post_init__(self) -> None:
        if type(self.entries) not in (tuple, list):
            raise MappingError("allowlist must be a tuple of (owner, tile) pairs")
        if len(self.entries) > MAX_OWNER_ENTRIES:
            raise MappingError("allowlist exceeds bounded entry count")
        seen = set()
        validated = []
        for entry in self.entries:
            if type(entry) is not tuple or len(entry) != 2:
                raise MappingError("allowlist entries must be (owner, tile) pairs")
            owner, tile = entry
            if not _valid_owner(owner):
                raise MappingError("invalid owner token in allowlist")
            if type(tile) is not str or tile not in TRUSTED_TILES:
                raise MappingError("allowlist may only target trusted dock tiles")
            if owner in seen:
                raise MappingError("duplicate owner in allowlist")
            seen.add(owner)
            validated.append((owner, tile))
        object.__setattr__(self, "entries", tuple(validated))

    def tile_for(self, owner: str) -> Optional[str]:
        """Return the trusted tile for ``owner``, or None (fail closed)."""
        for candidate, tile in self.entries:
            if candidate == owner:
                return tile
        return None


DEFAULT_ALLOWLIST = OwnerAllowlist()


@dataclass(frozen=True)
class FocusEvent:
    """One focus transition from a trusted window source."""

    window_id: int
    owner: str
    sequence: int

    def __post_init__(self) -> None:
        if not _valid_window_id(self.window_id):
            raise MappingError("invalid window ID")
        if not _valid_owner(self.owner):
            raise MappingError("invalid owner token")
        if not _valid_sequence(self.sequence):
            raise MappingError("invalid focus sequence")


@dataclass(frozen=True)
class FocusState:
    """Bounded snapshot a presentation adapter can render.

    ``tile`` is None when nothing is focused or the focused owner is not on the
    allowlist, and ``sequence`` is -1 before the first applied event.
    """

    window_id: Optional[int] = None
    tile: Optional[str] = None
    sequence: int = -1

    def __post_init__(self) -> None:
        if self.window_id is not None and not _valid_window_id(self.window_id):
            raise MappingError("invalid focused window ID")
        if self.tile is not None and self.tile not in TRUSTED_TILES:
            raise MappingError("focused tile must be a trusted dock tile")
        if not _valid_sequence(self.sequence) and self.sequence != -1:
            raise MappingError("invalid focus sequence")


@dataclass(frozen=True)
class MappingResult:
    """Outcome of one event: what is focused now and why."""

    status: str
    state: FocusState

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise MappingError("unknown mapping status")
        if not isinstance(self.state, FocusState):
            raise MappingError("result state must be a FocusState")

    @property
    def active(self) -> bool:
        return self.state.tile is not None


def _result(status: str, state: FocusState) -> MappingResult:
    return MappingResult(status, state)


def apply_focus(
    state: object,
    event: object,
    allowlist: object = DEFAULT_ALLOWLIST,
) -> Tuple[FocusState, MappingResult]:
    """Apply one focus event; drop stale events and fail closed on the owner.

    An event strictly older than the applied sequence leaves the state
    untouched. A newer (or equal) event replaces the focus even when the owner
    is unknown, so the dock shows no active tile rather than a stale one.
    """
    if not isinstance(state, FocusState):
        raise MappingError("focus state required")
    if not isinstance(event, FocusEvent):
        raise MappingError("focus event required")
    if not isinstance(allowlist, OwnerAllowlist):
        raise MappingError("owner allowlist required")
    if event.sequence < state.sequence:
        return state, _result(STALE_EVENT, state)
    tile = allowlist.tile_for(event.owner)
    updated = FocusState(event.window_id, tile, event.sequence)
    return updated, _result(MAPPED if tile is not None else UNKNOWN_OWNER,
                            updated)


def close_window(
    state: object,
    window_id: object,
    sequence: object,
) -> Tuple[FocusState, MappingResult]:
    """Clear focus only for the matching window and a non-stale sequence."""
    if not isinstance(state, FocusState):
        raise MappingError("focus state required")
    if not _valid_window_id(window_id):
        raise MappingError("invalid window ID")
    if not _valid_sequence(sequence):
        raise MappingError("invalid focus sequence")
    if sequence < state.sequence:
        return state, _result(STALE_EVENT, state)
    if window_id != state.window_id:
        return state, _result(IGNORED, state)
    updated = FocusState(None, None, sequence)
    return updated, _result(WINDOW_CLOSED, updated)


def clear_focus(state: object) -> FocusState:
    """Host lifecycle cleanup: drop focus, keep the applied sequence."""
    if not isinstance(state, FocusState):
        raise MappingError("focus state required")
    return FocusState(None, None, state.sequence)


def from_host_payload(
    state: object,
    payload: object,
    allowlist: object = DEFAULT_ALLOWLIST,
) -> Tuple[FocusState, MappingResult]:
    """Consume a ``window.state.changed`` payload from the host event bus.

    Accepted fields: ``window_id`` (int), ``sequence`` (int), optional
    ``state`` (``"focused"`` by default or ``"closed"``) and ``owner`` (str,
    focused only). A payload that is not a mapping, or that omits a field its
    state needs, is refused; an unrecognized state name is an explicit no-op so
    a newer producer cannot crash an older shell.
    """
    if not isinstance(state, FocusState):
        raise MappingError("focus state required")
    if not isinstance(payload, Mapping):
        raise MappingError("window event payload must be a mapping")
    kind = payload.get("state", STATE_FOCUSED)
    if "window_id" not in payload or "sequence" not in payload:
        raise MappingError("window event payload needs window_id and sequence")
    if kind == STATE_CLOSED:
        return close_window(state, payload["window_id"], payload["sequence"])
    if kind != STATE_FOCUSED:
        return state, _result(IGNORED, state)
    if "owner" not in payload:
        raise MappingError("focused window event payload needs an owner")
    return apply_focus(
        state,
        FocusEvent(payload["window_id"], payload["owner"], payload["sequence"]),
        allowlist,
    )
