"""Pure freedesktop Desktop Entry visibility policy.

Given the already-parsed ``[Desktop Entry]`` keys of one entry and an ordered
list of current desktop names, decide whether a launcher should show it.
``Hidden``/``NoDisplay`` hide unconditionally; ``OnlyShowIn``/``NotShowIn``
are applied in the caller's desktop order, first match wins, and a match in
``OnlyShowIn`` beats a match in ``NotShowIn`` for the same name.

It does not read or parse ``.desktop`` files, read ``XDG_CURRENT_DESKTOP``,
query GIO, launch anything or cache a decision. Parsing belongs to
``canopy_features.launcher.desktop_entry_parser``; this module never touches
the filesystem and never invents an entry that was not supplied.
"""
from __future__ import annotations

from collections.abc import Mapping

MAX_FIELDS = 64
MAX_KEY_CHARS = 64
MAX_VALUE_CHARS = 1024
MAX_DESKTOPS = 32
MAX_DESKTOP_CHARS = 128
MAX_LIST_ITEMS = 16

_TRUE = frozenset(("1", "true", "yes", "on"))
_FALSE = frozenset(("", "0", "false", "no", "off"))


class DesktopEntryVisibilityError(ValueError):
    """A supplied entry field or desktop list is malformed or oversized."""


def _boolean(fields: Mapping, key: str) -> bool:
    """Return a Desktop Entry boolean; malformed values are refused."""
    if key not in fields:
        return False
    value = fields[key]
    if type(value) is not str:
        raise DesktopEntryVisibilityError(key + " must be a string")
    token = value.strip().lower()
    if token in _TRUE:
        return True
    if token in _FALSE:
        return False
    raise DesktopEntryVisibilityError(key + " is not a boolean token")


def _desktop_list(value: object, key: str) -> tuple:
    if type(value) is not str:
        raise DesktopEntryVisibilityError(key + " must be a string")
    if len(value) > MAX_VALUE_CHARS:
        raise DesktopEntryVisibilityError(key + " exceeds its character bound")
    items = [item.strip() for item in value.split(";") if item.strip()]
    if len(items) > MAX_LIST_ITEMS:
        raise DesktopEntryVisibilityError(key + " has too many entries")
    return tuple(items)


def _current_desktops(value: object) -> tuple:
    if value is None:
        return ()
    if type(value) is str:
        names = value.split(":")
    elif type(value) in (tuple, list):
        names = list(value)
    else:
        raise DesktopEntryVisibilityError(
            "current_desktops must be a string, tuple or list")
    if len(names) > MAX_DESKTOPS:
        raise DesktopEntryVisibilityError("too many current desktops")
    result = []
    for name in names:
        if type(name) is not str:
            raise DesktopEntryVisibilityError("desktop name must be a string")
        name = name.strip()
        if len(name) > MAX_DESKTOP_CHARS:
            raise DesktopEntryVisibilityError("desktop name exceeds its bound")
        if name:
            result.append(name)
    return tuple(result)


def should_show(fields: Mapping, current_desktops: object = None) -> bool:
    """Return True when the described entry should be visible.

    ``fields`` maps exact Desktop Entry keys to raw string values and is
    bounded to :data:`MAX_FIELDS` entries. ``current_desktops`` may be a
    colon-separated string, a tuple/list of names, or ``None`` for an unknown
    desktop. Unknown desktops are never guessed: an entry with
    ``OnlyShowIn`` stays hidden for them, matching GLib.
    """
    if not isinstance(fields, Mapping):
        raise DesktopEntryVisibilityError("fields must be a mapping")
    if len(fields) > MAX_FIELDS:
        raise DesktopEntryVisibilityError("too many entry fields")
    for key, value in fields.items():
        if type(key) is not str or not key or len(key) > MAX_KEY_CHARS:
            raise DesktopEntryVisibilityError("entry key is invalid")
        if type(value) is not str or len(value) > MAX_VALUE_CHARS:
            raise DesktopEntryVisibilityError("entry value is invalid")

    if _boolean(fields, "Hidden") or _boolean(fields, "NoDisplay"):
        return False

    only = _desktop_list(fields.get("OnlyShowIn", ""), "OnlyShowIn") \
        if "OnlyShowIn" in fields else None
    not_in = _desktop_list(fields.get("NotShowIn", ""), "NotShowIn") \
        if "NotShowIn" in fields else None

    for desktop in _current_desktops(current_desktops):
        if only is not None and desktop in only:
            return True
        if not_in is not None and desktop in not_in:
            return False
    return only is None
