"""Pure mapping of focused window IDs to trusted dock tiles.

The module maps a focused window to its owning application tile using a
trusted owner registry, ignoring stale focus races and unknown owners. It
performs no I/O, Qt, compositor or service work and keeps all collections
bounded.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_TILES = 64
MAX_OWNERS = 4096
MAX_ID_LENGTH = 128
MAX_SEQUENCE = 2**31 - 1


def _valid_id(value: object) -> bool:
    return type(value) is str and bool(value) and len(value) <= MAX_ID_LENGTH


def _valid_window_id(value: object) -> bool:
    return (type(value) is int and not isinstance(value, bool)
            and 0 <= value <= 2**31 - 1) or (type(value) is str and bool(value))


@dataclass(frozen=True)
class ActiveWindowMapping:
    sequence: int
    trusted_tiles: tuple[str, ...]
    owners: tuple[tuple, ...]
    focused_window_id: object

    def __post_init__(self) -> None:
        if type(self.sequence) is bool or type(self.sequence) is not int:
            raise ValueError("sequence must be an integer")
        if self.sequence < -1 or self.sequence > MAX_SEQUENCE:
            raise ValueError("sequence out of range")
        if type(self.trusted_tiles) is not tuple:
            raise ValueError("trusted_tiles must be a tuple")
        if len(self.trusted_tiles) > MAX_TILES:
            raise ValueError("too many trusted tiles")
        seen = set()
        for tile in self.trusted_tiles:
            if not _valid_id(tile):
                raise ValueError("invalid trusted tile")
            if tile in seen:
                raise ValueError("duplicate trusted tile")
            seen.add(tile)
        if type(self.owners) is not tuple:
            raise ValueError("owners must be a tuple")
        if len(self.owners) > MAX_OWNERS:
            raise ValueError("too many owners")
        for entry in self.owners:
            if type(entry) is not tuple or len(entry) != 2:
                raise ValueError("invalid owner entry")
            window_id, app_id = entry
            if not _valid_window_id(window_id):
                raise ValueError("invalid window id")
            if not _valid_id(app_id):
                raise ValueError("invalid app id")
        if self.focused_window_id is not None and not _valid_window_id(self.focused_window_id):
            raise ValueError("invalid focused window id")


WindowMappingState = ActiveWindowMapping
ActiveWindow = ActiveWindowMapping


@dataclass(frozen=True)
class WindowOwnerRegistered:
    sequence: int
    window_id: object
    app_id: str


@dataclass(frozen=True)
class WindowFocusChanged:
    sequence: int
    window_id: object


@dataclass(frozen=True)
class WindowClosed:
    sequence: int
    window_id: object


Event = WindowOwnerRegistered | WindowFocusChanged | WindowClosed


def empty_state() -> ActiveWindowMapping:
    return ActiveWindowMapping(sequence=-1, trusted_tiles=(), owners=(), focused_window_id=None)


def empty() -> ActiveWindowMapping:
    return empty_state()


def initial_state() -> ActiveWindowMapping:
    return empty_state()


def _owner_map(state: ActiveWindowMapping):
    result = {}
    for window_id, app_id in state.owners:
        result[window_id] = app_id
    return result


def apply_event(state: ActiveWindowMapping, event: object) -> ActiveWindowMapping:
    if not isinstance(state, ActiveWindowMapping):
        raise ValueError("state must be an ActiveWindowMapping")
    if isinstance(event, WindowOwnerRegistered):
        if type(event.sequence) is bool or type(event.sequence) is not int:
            raise ValueError("sequence must be an integer")
        if event.sequence <= state.sequence:
            return state
        if not _valid_window_id(event.window_id):
            raise ValueError("invalid window id")
        if not _valid_id(event.app_id):
            raise ValueError("invalid app id")
        owners = [entry for entry in state.owners if entry[0] != event.window_id]
        owners.append((event.window_id, event.app_id))
        return ActiveWindowMapping(
            sequence=event.sequence,
            trusted_tiles=state.trusted_tiles,
            owners=tuple(owners),
            focused_window_id=state.focused_window_id)
    if isinstance(event, WindowFocusChanged):
        if type(event.sequence) is bool or type(event.sequence) is not int:
            raise ValueError("sequence must be an integer")
        if event.sequence <= state.sequence:
            return state
        if event.window_id is not None and not _valid_window_id(event.window_id):
            raise ValueError("invalid window id")
        return ActiveWindowMapping(
            sequence=event.sequence,
            trusted_tiles=state.trusted_tiles,
            owners=state.owners,
            focused_window_id=event.window_id)
    if isinstance(event, WindowClosed):
        if type(event.sequence) is bool or type(event.sequence) is not int:
            raise ValueError("sequence must be an integer")
        if event.sequence <= state.sequence:
            return state
        owners = [entry for entry in state.owners if entry[0] != event.window_id]
        focused = state.focused_window_id
        if focused == event.window_id:
            focused = None
        return ActiveWindowMapping(
            sequence=event.sequence,
            trusted_tiles=state.trusted_tiles,
            owners=tuple(owners),
            focused_window_id=focused)
    raise ValueError("unsupported event")


def apply_events(state: ActiveWindowMapping, events) -> ActiveWindowMapping:
    if not isinstance(state, ActiveWindowMapping):
        raise ValueError("state must be an ActiveWindowMapping")
    if type(events) in (str, bytes) or not isinstance(events, (list, tuple)):
        raise ValueError("events must be a sequence")
    if len(events) > 1024:
        raise ValueError("too many events")
    current = state
    for event in events:
        current = apply_event(current, event)
    return current


def set_trusted_tiles(state: ActiveWindowMapping, tiles) -> ActiveWindowMapping:
    if not isinstance(state, ActiveWindowMapping):
        raise ValueError("state must be an ActiveWindowMapping")
    if type(tiles) not in (list, tuple):
        raise ValueError("tiles must be a sequence")
    if len(tiles) > MAX_TILES:
        raise ValueError("too many tiles")
    seen = set()
    result = []
    for tile in tiles:
        if not _valid_id(tile):
            raise ValueError("invalid tile")
        if tile in seen:
            raise ValueError("duplicate tile")
        seen.add(tile)
        result.append(tile)
    return ActiveWindowMapping(
        sequence=state.sequence,
        trusted_tiles=tuple(result),
        owners=state.owners,
        focused_window_id=state.focused_window_id)


def map_focused_window(state: ActiveWindowMapping):
    """Return the trusted tile for the focused window, or None."""
    if not isinstance(state, ActiveWindowMapping):
        raise ValueError("state must be an ActiveWindowMapping")
    if state.focused_window_id is None:
        return None
    owners = _owner_map(state)
    app_id = owners.get(state.focused_window_id)
    if app_id is None:
        return None
    if app_id not in state.trusted_tiles:
        return None
    return app_id


def active_tile(state: ActiveWindowMapping):
    return map_focused_window(state)


def active_window_tile(state: ActiveWindowMapping):
    return map_focused_window(state)


def resolve_active_tile(state: ActiveWindowMapping):
    return map_focused_window(state)


def focused_window_id(state: ActiveWindowMapping):
    if not isinstance(state, ActiveWindowMapping):
        raise ValueError("state must be an ActiveWindowMapping")
    return state.focused_window_id


def focused_window(state: ActiveWindowMapping):
    return focused_window_id(state)


def map_window_to_tile(window_id, owners, trusted_tiles):
    """Functional helper: map a window id to a trusted tile."""
    if not _valid_window_id(window_id):
        raise ValueError("invalid window id")
    if type(owners) not in (dict, list, tuple):
        raise ValueError("owners must be a mapping or sequence")
    owner_map = {}
    if isinstance(owners, dict):
        owner_map = dict(owners)
    else:
        for entry in owners:
            if type(entry) is not tuple or len(entry) != 2:
                raise ValueError("invalid owner entry")
            owner_map[entry[0]] = entry[1]
    if type(trusted_tiles) not in (list, tuple, set, frozenset):
        raise ValueError("trusted_tiles must be a collection")
    trusted = set(trusted_tiles)
    app_id = owner_map.get(window_id)
    if app_id is None or app_id not in trusted:
        return None
    return app_id


# Aliases
map_active_window = map_focused_window
resolve = map_focused_window
get_active_tile = map_focused_window
apply = apply_event
step = apply_event
transition = apply_event