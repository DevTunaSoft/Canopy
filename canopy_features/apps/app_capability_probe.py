"""Pure assessment of whether the host can launch desktop applications.

Answers one narrow question from already-collected facts: does the declared
session type match a graphical display variable, and does at least one
allowlisted launch tool resolve? Every field of :class:`CapabilityReport` is
derived from the arguments; nothing is observed here.

It does not read ``os.environ``, resolve binaries, stat files, start a
process, launch an application or contact a session bus. A CAPABLE report is
not evidence of a working desktop: desktop, visual and Qt acceptance stay
NOT_RUN, and the caller must supply the facts from its own probe.
"""
from __future__ import annotations

from dataclasses import dataclass

SCHEMA_VERSION = 1
MAX_NAME_CHARS = 128
MAX_DESKTOP_NAMES = 8
MAX_DISPLAY_CHARS = 256

# Fixed allowlist only. No user-supplied or environment-supplied tool names.
LAUNCH_TOOLS = ("gio", "gtk-launch", "xdg-open")
SUPPORTED_SESSIONS = ("x11", "wayland")

# Exact token matches only; substrings such as "NotX-Cinnamon" must not match.
DESKTOP_FAMILIES = (
    ("cinnamon", ("X-Cinnamon", "Cinnamon")),
    ("gnome", ("GNOME", "Unity")),
    ("xfce", ("XFCE",)),
    ("kde", ("KDE", "Plasma")),
)


class CapabilityProbeError(ValueError):
    """A supplied session fact is malformed or outside its bound."""


@dataclass(frozen=True)
class CapabilityReport:
    """Immutable capability verdict. ``probe_only`` is always True."""

    status: str
    session_type: str
    desktop_family: str
    graphical_display_present: bool
    runtime_dir_present: bool
    launch_tools: tuple
    blockers: tuple
    schema_version: int = SCHEMA_VERSION
    probe_only: bool = True
    app_launch_attempted: bool = False
    desktop_acceptance: str = "NOT_RUN"
    visual_acceptance: str = "NOT_RUN"
    qt_runtime_test: str = "NOT_RUN"

    def __post_init__(self) -> None:
        if self.status not in ("CAPABLE", "BLOCKED"):
            raise CapabilityProbeError("status must be CAPABLE or BLOCKED")
        if type(self.probe_only) is not bool or not self.probe_only:
            raise CapabilityProbeError("probe_only must be True")
        if self.app_launch_attempted is not False:
            raise CapabilityProbeError("app_launch_attempted must be False")
        if type(self.launch_tools) is not tuple or type(self.blockers) is not tuple:
            raise CapabilityProbeError("report collections must be tuples")


def _text(value: object, field: str, limit: int, *, allow_empty: bool) -> str:
    if type(value) is not str:
        raise CapabilityProbeError(field + " must be a string")
    if len(value) > limit:
        raise CapabilityProbeError(field + " exceeds its character bound")
    if not allow_empty and not value.strip():
        raise CapabilityProbeError(field + " must not be blank")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        raise CapabilityProbeError(field + " contains a control character")
    return value


def _names(values: object, field: str, limit: int) -> tuple:
    if type(values) not in (tuple, list):
        raise CapabilityProbeError(field + " must be a tuple or list of names")
    if len(values) > limit:
        raise CapabilityProbeError(field + " exceeds its entry bound")
    names = []
    for value in values:
        names.append(_text(value, field + " entry", MAX_NAME_CHARS,
                           allow_empty=False))
    return tuple(names)


def classify_session(session_type: str) -> str:
    """Return ``x11``, ``wayland`` or ``other-or-unknown`` for a raw token."""
    value = _text(session_type, "session_type", MAX_NAME_CHARS,
                  allow_empty=True).strip().lower()
    return value if value in SUPPORTED_SESSIONS else "other-or-unknown"


def classify_desktop(desktop_names: tuple) -> str:
    """Return the family for exact ``XDG_CURRENT_DESKTOP`` tokens.

    Names are case-sensitive; unknown but declared names yield
    ``other-or-unknown`` so a near-miss such as ``NotX-Cinnamon`` can never be
    promoted to ``cinnamon``.
    """
    names = _names(desktop_names, "desktop_names", MAX_DESKTOP_NAMES)
    if not names:
        return "unknown"
    for family, tokens in DESKTOP_FAMILIES:
        if any(name in tokens for name in names):
            return family
    return "other-or-unknown"


def _available_tools(values: object) -> tuple:
    names = _names(values, "available_tools", len(LAUNCH_TOOLS))
    unknown = [name for name in names if name not in LAUNCH_TOOLS]
    if unknown:
        raise CapabilityProbeError("available_tools contains an unknown tool")
    if len(set(names)) != len(names):
        raise CapabilityProbeError("available_tools contains a duplicate")
    return names


def assess(
    *,
    session_type: str,
    desktop_names: tuple = (),
    x11_display: str = "",
    wayland_display: str = "",
    runtime_dir_present: bool = False,
    available_tools: tuple = (),
) -> CapabilityReport:
    """Evaluate one host fact set without observing the host.

    ``x11_display`` and ``wayland_display`` are the raw variable values; only
    presence is used and the values never enter the report. ``available_tools``
    must be a subset of :data:`LAUNCH_TOOLS`, since resolving arbitrary names
    is the caller's job.
    """
    session = classify_session(session_type)
    family = classify_desktop(desktop_names)
    x11 = _text(x11_display, "x11_display", MAX_DISPLAY_CHARS, allow_empty=True)
    wayland = _text(wayland_display, "wayland_display", MAX_DISPLAY_CHARS,
                    allow_empty=True)
    if type(runtime_dir_present) is not bool:
        raise CapabilityProbeError("runtime_dir_present must be a bool")
    present_tools = _available_tools(available_tools)

    if session == "x11":
        has_display = bool(x11.strip())
    elif session == "wayland":
        has_display = bool(wayland.strip())
    else:
        has_display = False

    tools = tuple((name, name in present_tools) for name in LAUNCH_TOOLS)
    blockers = []
    if session == "other-or-unknown":
        blockers.append("unsupported or undeclared session type")
    elif not has_display:
        blockers.append("no graphical display for declared session")
    if not present_tools:
        blockers.append("no resolvable desktop app launch tool")
    else:
        for name in LAUNCH_TOOLS:
            if name not in present_tools:
                blockers.append("launch tool not resolvable: " + name)

    return CapabilityReport(
        status="CAPABLE" if not blockers else "BLOCKED",
        session_type=session,
        desktop_family=family,
        graphical_display_present=has_display,
        runtime_dir_present=runtime_dir_present,
        launch_tools=tools,
        blockers=tuple(blockers),
    )
