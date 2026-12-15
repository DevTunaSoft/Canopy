"""Read-only EWMH active-window observation for the Classic dock.

The dock can *request* activation (``_NET_ACTIVE_WINDOW`` client message via
``ForeignWindowRaiser``), but until something reads the same property back a
successful request is only a claim about a syscall.  This module is the pure
half of the read-back: given the raw value of ``_NET_ACTIVE_WINDOW`` on the
root window and one client lookup, it says which window is active, which
approved application owns it, and how that compares to the window the dock
asked to raise.

What it is
----------
A closed-vocabulary observation, nothing more::

    active       the observed window is exactly the window that was requested
    other_active a different window is active (or the request named none)
    not_observed no value could be read (no EWMH property, no active window,
                 or an unreadable property)
    unsupported  this platform has no observer at all (non-xcb)

The observer is **observational, not authoritative**.  ``focused`` in the dock
log keeps its existing meaning -- the raise request was accepted by the window
system -- and no observation below can turn that success into a refusal.  A
missing observer therefore yields ``unsupported``/``not_observed`` beside the
outcome; it never changes the outcome.  The value is useful precisely when it
disagrees with the request, because that is the window manager swallowing a
raise.

Why a pure module
-----------------
The compiled reader needs Qt's own xcb connection, so it lives in
``prototype/classic/main.cpp``.  This module mirrors the parts that can be
proven without an X server: attribute tables, ``WM_CLASS`` normalisation, PID
bounds, full 32-bit window ids (``0xFFFFFFFF`` is a legal X id and must never
become ``-1``), and the request/observation comparison.  The companion test
module fakes the connection; a real-X read is gated behind
``CANOPY_X11_ACTIVE_WINDOW_LIVE=1`` and skips cleanly.

Non-claims: no Qt build, no X server, no window manager and no Plasma session
is touched by the default test run.  This module never opens a display, starts
a process, polls, or writes anything.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Protocol, Tuple

__all__ = [
    "ACTIVE",
    "OTHER_ACTIVE",
    "NOT_OBSERVED",
    "UNSUPPORTED",
    "STATES",
    "PROPERTY",
    "MAX_WINDOW_ID",
    "MAX_PID",
    "APP_EXECUTABLES",
    "APP_CLASSES",
    "ClientFacts",
    "ClientConnection",
    "Observation",
    "normalize_wm_class",
    "executable_basename",
    "app_for_executable",
    "app_for_class",
    "attribute",
    "observe",
    "dock_focus_detail",
    "dock_focus_line",
]

PROPERTY = "_NET_ACTIVE_WINDOW"
WM_PID_PROPERTY = "_NET_WM_PID"
WM_CLASS_PROPERTY = "WM_CLASS"

# Closed vocabulary.  No other value may leave this module.
ACTIVE = "active"
OTHER_ACTIVE = "other_active"
NOT_OBSERVED = "not_observed"
UNSUPPORTED = "unsupported"
STATES: Tuple[str, ...] = (ACTIVE, OTHER_ACTIVE, NOT_OBSERVED, UNSUPPORTED)

# An X window id is a CARD32; 0xFFFFFFFF is valid and must stay unsigned.
MAX_WINDOW_ID = 0xFFFF_FFFF
# An owner row is a pid; the compiled WindowActivationState bounds it to int32.
MAX_PID = 2_147_483_647
MAX_TOKEN_CHARS = 128

# Mirrors the executable families SystemAppLauncher already resolves for the
# approved dock names.  An app outside this set can never be a focus target.
APP_EXECUTABLES: Tuple[Tuple[str, str], ...] = (
    ("firefox", "Browser"), ("firefox-esr", "Browser"),
    ("firefox-bin", "Browser"), ("chromium", "Browser"),
    ("chromium-browser", "Browser"), ("google-chrome", "Browser"),
    ("google-chrome-stable", "Browser"), ("epiphany", "Browser"),
    ("epiphany-browser", "Browser"),
    ("thunderbird", "Mail"), ("thunderbird-bin", "Mail"),
    ("evolution", "Mail"),
    ("nemo", "Files"), ("nautilus", "Files"), ("thunar", "Files"),
    ("gnome-calendar", "Calendar"), ("evolution", "Calendar"),
    ("pix", "Photos"), ("loupe", "Photos"), ("gthumb", "Photos"),
    ("rhythmbox", "Music"), ("lollypop", "Music"),
    ("gnome-terminal", "Terminal"), ("mate-terminal", "Terminal"),
    ("xfce4-terminal", "Terminal"), ("konsole", "Terminal"),
    ("cinnamon-settings", "Settings"),
    ("gnome-control-center", "Settings"),
    ("xfce4-settings-manager", "Settings"),
)

# Mirrors WM_CLASS class halves.  ``evolution`` is deliberately ambiguous
# (Mail and Calendar); an ambiguous token is never attributed.
APP_CLASSES: Tuple[Tuple[str, str], ...] = (
    ("firefox", "Browser"), ("navigator", "Browser"),
    ("chromium", "Browser"), ("google-chrome", "Browser"),
    ("epiphany", "Browser"), ("epiphany-browser", "Browser"),
    ("thunderbird", "Mail"), ("evolution", "Mail"),
    ("nemo", "Files"), ("nautilus", "Files"), ("thunar", "Files"),
    ("org.gnome.nautilus", "Files"),
    ("gnome-calendar", "Calendar"), ("org.gnome.calendar", "Calendar"),
    ("evolution", "Calendar"),
    ("pix", "Photos"), ("loupe", "Photos"), ("gthumb", "Photos"),
    ("org.gnome.loupe", "Photos"),
    ("rhythmbox", "Music"), ("lollypop", "Music"),
    ("org.gnome.rhythmbox3", "Music"),
    ("gnome-terminal", "Terminal"), ("mate-terminal", "Terminal"),
    ("xfce4-terminal", "Terminal"), ("konsole", "Terminal"),
    ("cinnamon-settings", "Settings"),
    ("gnome-control-center", "Settings"),
    ("xfce4-settings-manager", "Settings"), ("org.gnome.settings", "Settings"),
)


def _app_for_token(token: str, table: Tuple[Tuple[str, str], ...]) -> str:
    match = ""
    for candidate, app in table:
        if candidate != token:
            continue
        if not match:
            match = app
        elif match != app:
            return ""  # two approved apps claim the token: ambiguous
    return match


def normalize_wm_class(value: object) -> str:
    """Return the lower-case ``WM_CLASS`` class half, bounded and sanitised.

    ``WM_CLASS`` is ``instance\\0class\\0``.  The class half is the stable
    identity; the instance half is used only when class is empty.  Non-text
    input yields ``""`` rather than a guess.
    """
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8", "replace")
        except Exception:  # pragma: no cover - decode above cannot fail
            return ""
    if not isinstance(value, str):
        return ""
    parts = value.split("\x00")
    if len(parts) > 1 and parts[1]:
        value = parts[1]
    elif parts:
        value = parts[0]
    cleaned = "".join(
        " " if (ord(char) < 0x20 or ord(char) == 0x7F) else char for char in value
    )
    cleaned = " ".join(cleaned.split()).lower()
    return cleaned[:MAX_TOKEN_CHARS]


def executable_basename(value: object) -> str:
    """Return the lower-case basename of a ``/proc/<pid>/exe`` target."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    suffix = " (deleted)"
    if text.endswith(suffix):
        text = text[: -len(suffix)]
    text = text.rsplit("/", 1)[-1].lower().strip()
    return text[:MAX_TOKEN_CHARS]


def app_for_executable(path: object) -> str:
    return _app_for_token(executable_basename(path), APP_EXECUTABLES)


def app_for_class(raw: object) -> str:
    return _app_for_token(normalize_wm_class(raw), APP_CLASSES)


@dataclass(frozen=True)
class ClientFacts:
    """What one client read produced.  Bounds are strict; a bad pid is refused."""

    pid: int = 0
    wm_class: str = ""
    executable: str = ""

    def __post_init__(self) -> None:
        if type(self.pid) is not int or isinstance(self.pid, bool):
            raise TypeError("pid must be an int")
        if not 0 <= self.pid <= MAX_PID:
            raise ValueError("pid out of range")
        for name in ("wm_class", "executable"):
            if type(getattr(self, name)) is not str:
                raise TypeError(name + " must be a string")
        if not isinstance(self.wm_class, str):  # pragma: no cover - defensive
            raise TypeError("wm_class must be a string")


def attribute(facts: Optional[ClientFacts]) -> str:
    """Resolve one client to an approved app, or ``""`` when evidence is unclear.

    PID is primary and ``WM_CLASS`` is the fallback.  When both resolve and
    disagree the window is unattributed: neither evidence wins.
    """
    if facts is None:
        return ""
    pid_app = app_for_executable(facts.executable)
    class_app = app_for_class(facts.wm_class)
    if pid_app and class_app and pid_app != class_app:
        return ""
    return pid_app or class_app


class ClientConnection(Protocol):
    """The two reads the observer needs.  Tests supply a fake; C++ supplies xcb."""

    supported: bool

    def read_active_window(self) -> Optional[int]:
        """Return the raw 32-bit ``_NET_ACTIVE_WINDOW`` value, or None."""

    def read_client(self, window_id: int) -> Optional[ClientFacts]:
        """Return pid/class/executable for one window, or None if it is gone."""


@dataclass(frozen=True)
class Observation:
    """One bounded observation, with the request/observation comparison."""

    state: str
    observed: bool
    window_id: int = 0
    pid: int = 0
    app_id: str = ""
    reason: str = ""

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError("state outside the closed vocabulary")
        if type(self.observed) is not bool:
            raise TypeError("observed must be a bool")
        if type(self.window_id) is not int or isinstance(self.window_id, bool):
            raise TypeError("window id must be an int")
        if not 0 <= self.window_id <= MAX_WINDOW_ID:
            raise ValueError("window id out of range")
        if type(self.pid) is not int or isinstance(self.pid, bool):
            raise TypeError("pid must be an int")
        if not 0 <= self.pid <= MAX_PID:
            raise ValueError("pid out of range")
        for name in ("app_id", "reason"):
            if type(getattr(self, name)) is not str:
                raise TypeError(name + " must be a string")

    @property
    def owners(self) -> Tuple[dict, ...]:
        """The ``owners`` rows ``hostActivationSnapshot`` may publish.

        An owner row is a pid and an app id.  A window with no pid or no
        attribution publishes nothing rather than borrowing either.
        """
        if self.observed and self.pid > 0 and self.app_id:
            return ({"pid": self.pid, "app_id": self.app_id},)
        return ()

    def with_request(self, requested: int = 0) -> "Observation":
        """Classify this observation against the window id that was requested."""
        if self.state == UNSUPPORTED:
            return self
        if type(requested) is not int or isinstance(requested, bool):
            raise TypeError("requested window id must be an int")
        if not 0 <= requested <= MAX_WINDOW_ID:
            raise ValueError("requested window id out of range")
        if not self.observed or self.window_id == 0:
            return replace(self, state=NOT_OBSERVED)
        if requested == 0:
            return replace(self, state=OTHER_ACTIVE)
        return replace(
            self,
            state=ACTIVE if self.window_id == requested else OTHER_ACTIVE,
        )


def observe(connection: ClientConnection, requested: int = 0) -> Observation:
    """Read ``_NET_ACTIVE_WINDOW`` once and classify it against ``requested``.

    ``requested=0`` means "report only"; the state is then ``active`` never.
    A connection that cannot observe yields ``unsupported`` with no owner, and
    an unreadable or zero property yields ``not_observed``.  Nothing here
    raises from host data: a malformed raw value becomes ``not_observed``.
    """
    if not isinstance(getattr(connection, "supported", False), bool):
        return Observation(UNSUPPORTED, False, reason="invalid connection")
    if not connection.supported:
        return Observation(UNSUPPORTED, False, reason="no xcb connection")
    raw = connection.read_active_window()
    if raw is None:
        return Observation(
            NOT_OBSERVED, False, reason="_NET_ACTIVE_WINDOW unavailable"
        )
    if type(raw) is not int or isinstance(raw, bool) or not 0 <= raw <= MAX_WINDOW_ID:
        return Observation(
            NOT_OBSERVED, False, reason="invalid _NET_ACTIVE_WINDOW"
        )
    if raw == 0:
        return Observation(NOT_OBSERVED, True, 0, reason="no active window")
    facts = connection.read_client(raw)
    pid = facts.pid if facts is not None else 0
    app_id = attribute(facts)
    reason = "" if app_id else "active window has no readable owner"
    return Observation(
        NOT_OBSERVED, True, raw, pid=pid, app_id=app_id, reason=reason
    ).with_request(requested)


def dock_focus_detail(requested: int, observation: Observation) -> str:
    """The bounded detail appended to the ``focused`` activation line."""
    return "requested=%d observed=%d active=%s" % (
        requested,
        observation.window_id,
        observation.state,
    )


def dock_focus_line(tile: str, requested: int, observation: Observation) -> str:
    """The exact one-line dock outcome carrying both request and observation."""
    return 'CANOPY_DOCK_ACTIVATED "%s" focused %s' % (
        tile,
        dock_focus_detail(requested, observation),
    )
