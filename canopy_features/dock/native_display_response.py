"""Additive KWin/KScreen push adapter for the merged display contract.

Additive #758 successor implementation. It translates ONE trusted
KWin/KScreen/Qt logical-DPI push payload into the merged ``DisplayEvent``
vocabulary, including the merged ``changes`` signature. It imports the merged
decision contract and never edits or forks it.

Pure Python: no Qt import, no polling, no timer, no thread, no socket, no I/O
and no hardware observation. No new host-event topic, wire version or field is
introduced; the payload ``source`` tokens below are already present in #758's
fixtures and are not registered as new Canopy host topics. This module makes
no compiled-Qt, guest, real-monitor or visual claim.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from canopy_features.dock.display_change_response import (
    CONNECTOR,
    EVENT_CONNECT,
    EVENT_DISCONNECT,
    EVENT_PRIMARY_CHANGED,
    EVENT_RESOLUTION_CHANGED,
    MAX_CHANGE_LEN,
    MAX_CHANGES,
    MAX_HEIGHT,
    MAX_WIDTH,
    DisplayChangeResponse,
    DisplayEvent,
)
from canopy_features.dock.display_geometry_contract import round_half_up
from canopy_features.dock.display_scaling_contract import (
    logical_size_from_physical,
    validate_scale,
)
from canopy_features.reliability.screen_topology_change import (
    MAX_CONNECTOR_LEN,
    MAX_MONITORS,
)

SOURCE_KSCREEN = "kscreen.configChanged"
SOURCE_KWIN = "kwin.screensChanged"
SOURCE_QT_DPI = "qt.logicalDpiChanged"
ALLOWED_SOURCES = frozenset({SOURCE_KSCREEN, SOURCE_KWIN, SOURCE_QT_DPI})

# Derived from merged bounds; no second source of truth is introduced.
MAX_OUTPUTS = MAX_MONITORS
MAX_NAME_LEN = min(MAX_CONNECTOR_LEN, MAX_CHANGE_LEN)

_KEYS = frozenset({
    "source", "connector", "width", "height", "scale",
    "outputs", "screens", "primary",
})
_KEYS_BY_SOURCE = {
    SOURCE_KSCREEN: frozenset({"source", "outputs"}),
    SOURCE_KWIN: frozenset({"source", "screens", "primary", "width", "height", "scale"}),
    SOURCE_QT_DPI: frozenset({"source", "connector", "width", "height", "scale"}),
}

__all__ = [
    "SOURCE_KSCREEN", "SOURCE_KWIN", "SOURCE_QT_DPI", "ALLOWED_SOURCES",
    "MAX_OUTPUTS", "NativeDisplayResponseError", "NativeDisplayResponse",
]


class NativeDisplayResponseError(ValueError):
    """Malformed or untrusted native push; refused before any plan is issued."""


def _fields(payload, allowed):
    if not isinstance(payload, Mapping):
        raise NativeDisplayResponseError("native payload must be a mapping")
    result = dict(payload)
    if any(type(key) is not str or key not in allowed for key in result):
        raise NativeDisplayResponseError("native payload has an unexpected field")
    return result


def _text(value, limit=MAX_CHANGE_LEN):
    if type(value) is not str or not 0 < len(value) <= limit:
        raise NativeDisplayResponseError("invalid native text field")
    return value


def _connector(value):
    name = _text(value, MAX_NAME_LEN)
    if not CONNECTOR.fullmatch(name):
        raise NativeDisplayResponseError("invalid native connector")
    return name


def _dimension(value, limit):
    if type(value) is not int or not 1 <= value <= limit:
        raise NativeDisplayResponseError("invalid native dimension")
    return value


@dataclass(frozen=True)
class _Output:
    connector: str
    width: int | None
    height: int | None
    scale: float
    primary: bool


class NativeDisplayResponse:
    """One bounded adapter over one merged ``DisplayChangeResponse``."""

    def __init__(self, response=None):
        self._response = (response if isinstance(response, DisplayChangeResponse)
                          else DisplayChangeResponse())
        self._previous = None
        self._last_changes = ()
        self._last_kind = EVENT_RESOLUTION_CHANGED
        self._recent_changes = ()

    @property
    def response(self):
        return self._response

    @property
    def last_changes(self):
        """The changes signature used by the most recent merged event."""
        return self._recent_changes

    def handle_native_change(self, payload):
        """Consume one trusted push; hostile data yields a merged hold plan.

        A rejected payload never mutates the remembered snapshot. The caller
        invokes this only on a real KScreen configChanged, KWin screensChanged
        or Qt logical-DPI signal; nothing here subscribes or observes.
        """
        try:
            fields = _fields(payload, _KEYS)
            source = _text(fields.get("source"))
            if source not in ALLOWED_SOURCES:
                raise NativeDisplayResponseError("unsupported native source")
            fields = _fields(fields, _KEYS_BY_SOURCE[source])
            if source == SOURCE_QT_DPI:
                return self._handle_dpi(fields)
            return self._handle_snapshot(source, self._snapshot(source, fields))
        except Exception:
            # Never crash a shell signal handler; merged handle(None) gives
            # KIND_HOLD / invalid_event at the last safe size.
            self._recent_changes = ()
            return self._response.handle(None)

    def _handle_dpi(self, fields):
        connector = (_connector(fields["connector"])
                     if "connector" in fields else None)
        width = _dimension(fields.get("width"), MAX_WIDTH)
        height = _dimension(fields.get("height"), MAX_HEIGHT)
        scale = validate_scale(fields.get("scale", 1.0))
        # A pure DPI event carries no topology signature of its own.
        self._recent_changes = ()
        return self._response.handle_logical_dpi_change(
            width, height, scale, connector=connector)

    def _snapshot(self, source, fields):
        if source == SOURCE_KSCREEN:
            outputs = fields.get("outputs")
            if type(outputs) not in (tuple, list) or len(outputs) > MAX_OUTPUTS:
                raise NativeDisplayResponseError("invalid KScreen output set")
            records = []
            for item in outputs:
                if not isinstance(item, Mapping):
                    raise NativeDisplayResponseError("invalid KScreen output")
                entry = _fields(item, frozenset({
                    "connector", "width", "height", "scale", "primary"}))
                records.append(_Output(
                    _connector(entry.get("connector")),
                    _dimension(entry.get("width"), MAX_WIDTH),
                    _dimension(entry.get("height"), MAX_HEIGHT),
                    validate_scale(entry.get("scale", 1.0)),
                    self._primary_flag(entry),
                ))
            return self._finish_snapshot(records)

        screens = fields.get("screens")
        if type(screens) not in (tuple, list) or len(screens) > MAX_OUTPUTS:
            raise NativeDisplayResponseError("invalid KWin screen set")
        names = tuple(_connector(name) for name in screens)
        if not names:
            if (any(key in fields for key in
                    ("primary", "width", "height", "scale"))):
                raise NativeDisplayResponseError("empty KWin topology carries geometry")
            return ()
        primary = _connector(fields.get("primary"))
        if primary not in names:
            raise NativeDisplayResponseError("KWin primary is not present")
        width = _dimension(fields.get("width"), MAX_WIDTH)
        height = _dimension(fields.get("height"), MAX_HEIGHT)
        scale = validate_scale(fields.get("scale", 1.0))
        records = [
            _Output(name, width, height, scale, name == primary)
            for name in names
        ]
        return self._finish_snapshot(records)

    @staticmethod
    def _primary_flag(entry):
        primary = entry.get("primary", False)
        if type(primary) is not bool:
            raise NativeDisplayResponseError("invalid primary flag")
        return primary

    @staticmethod
    def _finish_snapshot(records):
        names = tuple(record.connector for record in records)
        if len(set(names)) != len(names):
            raise NativeDisplayResponseError("duplicate connector")
        primaries = tuple(record for record in records if record.primary)
        if len(primaries) > 1:
            raise NativeDisplayResponseError("more than one primary")
        if names and not primaries:
            raise NativeDisplayResponseError("nonempty topology needs a primary")
        return tuple(sorted(records, key=lambda record: record.connector))

    @staticmethod
    def _diff(before, current, source):
        if before is None:
            return tuple(sorted(("connect", record.connector)
                                for record in current))
        old = {record.connector: record for record in before}
        new = {record.connector: record for record in current}
        changes = []
        for name in sorted(old):
            if name not in new:
                changes.append(("disconnect", name))
        for name in sorted(new):
            if name not in old:
                changes.append(("connect", name))
                continue
            previous, observed = old[name], new[name]
            # Compare projected logical geometry, not raw KScreen physical
            # pixels: a scale change with the same logical layout is a DPI
            # decision, not a resolution delta.
            if (previous.width is not None and observed.width is not None
                    and NativeDisplayResponse._logical(source, previous)
                    != NativeDisplayResponse._logical(source, observed)):
                changes.append(("resolution_changed", name))
            if previous.primary != observed.primary:
                changes.append(("primary_changed", name))
        return tuple(sorted(changes))

    @staticmethod
    def _logical(source, record):
        if source == SOURCE_KWIN:
            return (record.width, record.height)
        return logical_size_from_physical(
            record.width, record.height, record.scale)

    @staticmethod
    def _physical(source, record):
        if source == SOURCE_KSCREEN:
            return (record.width, record.height)
        return (
            round_half_up(record.width * record.scale),
            round_half_up(record.height * record.scale),
        )

    @staticmethod
    def _primary_of(records):
        if not records:
            return None
        return next((record for record in records if record.primary), None)

    def _handle_snapshot(self, source, current):
        changes = self._diff(self._previous, current, source)
        if len(changes) > MAX_CHANGES:
            raise NativeDisplayResponseError("topology delta exceeds bound")
        primary = self._primary_of(current)
        before_primary = self._primary_of(self._previous)
        kinds = tuple(kind for kind, _ in changes)
        structural = any(kind in ("connect", "disconnect", "primary_changed")
                         for kind in kinds)
        last_kind = self._last_kind
        if (primary is not None and before_primary is not None
                and not structural and before_primary.scale != primary.scale):
            # A scale-only push goes through the merged DPI handler, so an
            # unchanged logical layout stays logical_size_unchanged. This
            # covers KScreen physical-pixel changes at 2x as well as KWin.
            physical = self._physical(source, primary)
            self._recent_changes = ()
            plan = self._response.handle_logical_dpi_change(
                physical[0], physical[1], primary.scale,
                connector=primary.connector)
        elif primary is None:
            # Last monitor removed: no width/height, merged _plan suspends.
            self._recent_changes = changes
            plan = self._response.handle(
                DisplayEvent(EVENT_DISCONNECT, changes=changes))
            last_kind = EVENT_DISCONNECT
        elif self._previous is None or not self._previous:
            logical = self._logical(source, primary)
            self._recent_changes = changes
            plan = self._response.handle(DisplayEvent(
                EVENT_RESOLUTION_CHANGED, connector=primary.connector,
                width=logical[0], height=logical[1], scale=primary.scale,
                changes=changes))
            last_kind = EVENT_RESOLUTION_CHANGED
        elif changes:
            kinds = tuple(kind for kind, _ in changes)
            if EVENT_DISCONNECT in kinds:
                kind = EVENT_DISCONNECT
            elif EVENT_PRIMARY_CHANGED in kinds:
                kind = EVENT_PRIMARY_CHANGED
            elif EVENT_RESOLUTION_CHANGED in kinds:
                kind = EVENT_RESOLUTION_CHANGED
            else:
                kind = EVENT_CONNECT
            logical = self._logical(source, primary)
            self._recent_changes = changes
            plan = self._response.handle(DisplayEvent(
                kind, connector=primary.connector,
                width=logical[0], height=logical[1], scale=primary.scale,
                changes=changes))
            last_kind = kind
        else:
            # Identical snapshot: replay the last delta signature so the
            # merged dedupe sees the same signature and returns no_op.
            logical = self._logical(source, primary)
            self._recent_changes = self._last_changes
            plan = self._response.handle(DisplayEvent(
                self._last_kind, connector=primary.connector,
                width=logical[0], height=logical[1], scale=primary.scale,
                changes=self._last_changes))
        self._previous = current
        if changes:
            self._last_changes = changes
            self._last_kind = last_kind
        return plan
