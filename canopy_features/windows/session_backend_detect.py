"""Read-only X11/Wayland capability hints from supplied environment values.

Pure classification of three caller-supplied strings: the declared session
type and the two display variables. A valid display value is reported as a
hint; an implausible one is listed as invalid and can never produce a
graphical backend. Missing values are ``None``, never read from the process.

It does not read ``os.environ``, open a display socket, run ``xrandr`` or
``wayland-info``, start or stop a compositor, or prove that a session is
connected. It also does not validate that the socket exists or is owned by
the caller; that is a host probe, not a pure decision.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SCHEMA_VERSION = 1
BACKEND_X11 = "x11"
BACKEND_WAYLAND = "wayland"
BACKEND_HEADLESS = "headless"

MAX_VALUE_CHARS = 256
MAX_SESSION_CHARS = 32
MAX_NOTES = 8

_X11_DISPLAY = re.compile(
    r"^(?P<host>[A-Za-z0-9_.\[\]/:\-]*):(?P<display>\d{1,5})"
    r"(?:\.(?P<screen>\d{1,5}))?$"
)
_WL_SOCKET = re.compile(r"^wayland-[A-Za-z0-9_.\-]{1,127}$")


class SessionBackendError(ValueError):
    """A supplied environment value is not a bounded string or None."""


@dataclass(frozen=True)
class BackendReport:
    """Immutable hint report. ``probe_only`` is always True."""

    backend: str
    session_type: str
    x11_hint: bool
    wayland_hint: bool
    x11_display: object
    wayland_display: object
    invalid_display_vars: tuple
    notes: tuple
    schema_version: int = SCHEMA_VERSION
    probe_only: bool = True

    def __post_init__(self) -> None:
        if self.backend not in (BACKEND_X11, BACKEND_WAYLAND, BACKEND_HEADLESS):
            raise SessionBackendError("backend is not a known value")
        if type(self.x11_hint) is not bool or type(self.wayland_hint) is not bool:
            raise SessionBackendError("hints must be bools")
        if self.probe_only is not True:
            raise SessionBackendError("probe_only must be True")
        if type(self.invalid_display_vars) is not tuple:
            raise SessionBackendError("invalid_display_vars must be a tuple")
        if type(self.notes) is not tuple or len(self.notes) > MAX_NOTES:
            raise SessionBackendError("notes must be a bounded tuple")

    @property
    def headless(self) -> bool:
        """True when no usable graphical hint was found."""
        return self.backend == BACKEND_HEADLESS


def valid_x11_display(value: object) -> bool:
    """True for ``:N``, ``:N.M``, ``host:N`` or ``host:N.M``, bounded."""
    return (type(value) is str and 0 < len(value) <= MAX_VALUE_CHARS
            and bool(_X11_DISPLAY.match(value)))


def valid_wayland_display(value: object) -> bool:
    """True for a bounded ``wayland-N`` socket name or a safe absolute path."""
    if type(value) is not str or not value or len(value) > MAX_VALUE_CHARS:
        return False
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        return False
    if value.startswith("/"):
        return ".." not in value.split("/")
    return bool(_WL_SOCKET.match(value))


def _optional_text(value: object, field: str) -> str:
    """Return a bounded single-line string, or '' for None."""
    if value is None:
        return ""
    if type(value) is not str:
        raise SessionBackendError(field + " must be a string or None")
    if len(value) > MAX_VALUE_CHARS:
        raise SessionBackendError(field + " exceeds its character bound")
    value = value.strip()
    if not value:
        return ""
    return value


def detect(
    session_type: object,
    x11_display: object = None,
    wayland_display: object = None,
) -> BackendReport:
    """Classify one environment snapshot without observing the host.

    ``None`` means the variable was absent. ``session_type`` must be a string
    or ``None``; an unknown declared type is preserved in the report but does
    not grant a backend. When no session type is declared, a single valid
    display variable infers a backend and the report says so in ``notes``.
    """
    raw_session = _optional_text(session_type, "session_type")
    session = raw_session.lower()[:MAX_SESSION_CHARS] or "unknown"

    x11_raw = _optional_text(x11_display, "x11_display")
    wayland_raw = _optional_text(wayland_display, "wayland_display")
    x11_ok = valid_x11_display(x11_raw)
    wayland_ok = valid_wayland_display(wayland_raw)

    invalid = []
    notes = []
    if x11_display is not None and not x11_ok:
        invalid.append("DISPLAY")
    if wayland_display is not None and not wayland_ok:
        invalid.append("WAYLAND_DISPLAY")

    if session in (BACKEND_X11, BACKEND_WAYLAND):
        wanted_ok = wayland_ok if session == BACKEND_WAYLAND else x11_ok
        backend = session if wanted_ok else BACKEND_HEADLESS
        if not wanted_ok:
            key = "WAYLAND_DISPLAY" if session == BACKEND_WAYLAND else "DISPLAY"
            notes.append("declared " + session + " session lacks a valid " + key)
    elif wayland_ok or x11_ok:
        if wayland_ok and x11_ok:
            notes.append("both display variables valid without a declared "
                         "session type")
        backend = BACKEND_WAYLAND if wayland_ok else BACKEND_X11
        notes.append("backend inferred from display variables, not compositor "
                     "state")
    else:
        backend = BACKEND_HEADLESS
        if session in ("tty", "unspecified"):
            notes.append("no graphical display variables in a non-graphical "
                         "session")
        elif not x11_raw and not wayland_raw:
            notes.append("no graphical display variables present")

    return BackendReport(
        backend=backend,
        session_type=session,
        x11_hint=x11_ok,
        wayland_hint=wayland_ok,
        x11_display=x11_raw if x11_ok else None,
        wayland_display=wayland_raw if wayland_ok else None,
        invalid_display_vars=tuple(invalid),
        notes=tuple(notes[:MAX_NOTES]),
    )
