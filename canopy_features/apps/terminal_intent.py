"""Prepare an explicit, non-elevated terminal launch intent.

Resolves one untrusted terminal request (the dock label ``Terminal`` or one
exact terminal desktop ID) into a frozen :class:`TerminalIntent`. Arguments,
paths, shell text, URLs, extra desktop IDs and elevation words are refused;
an availability mismatch yields UNAVAILABLE rather than a fabricated choice.

It does not start a process, invoke GIO, interpret a shell command, read the
desktop database, check that a ``.desktop`` file exists or grant privileges.
Execution remains a separate host-owned bridge; a PREPARED result is only
data that bridge may consume and proves nothing about a running terminal.

The terminal ids are the ``Terminal`` row of the compiled allowlist, parsed once
at import from ``prototype/classic/SystemAppLauncher.cpp`` -- one file read, and
the only one this module performs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from canopy_features.system.launch_allowlist import ids_for

#: The Terminal row of the compiled allowlist, in its own order. Derived, not
#: copied: this list and `SystemAppLauncher.cpp` cannot disagree.
TERMINAL_DESKTOP_IDS = ids_for("Terminal")

MAX_INSTALLED = 64
MAX_DESKTOP_ID_CHARS = 128
LAUNCH_SURFACE = "gio-desktop-app-info"
_DOCK_LABEL = "Terminal"

# Anything outside [A-Za-z0-9.-] is refused at this boundary. Includes shell
# operators, quotes, paths, URLs, newlines, NUL and Windows expansion tokens.
_UNSAFE_CHARS = frozenset(";&|$`\\\n\r\t\0(){}[]<>!*?#!/='\":%^~")

# Explicit elevation or shell-wrapper words, even without shell operators.
_ELEVATION_TOKENS = re.compile(
    r"(?i)\b(sudo|pkexec|doas|gksu|gksudo|runuser|su|"
    r"sh|bash|zsh|fish|cmd|powershell|pwsh|eval|exec)\b"
)


class TerminalIntentError(ValueError):
    """The availability snapshot or a result invariant is invalid."""


@dataclass(frozen=True)
class TerminalIntent:
    """Explicit instruction to open a terminal by desktop ID; never elevated."""

    desktop_id: str
    candidates: tuple = TERMINAL_DESKTOP_IDS
    launch_surface: str = LAUNCH_SURFACE
    elevated: bool = False
    argv: tuple = ()

    def __post_init__(self) -> None:
        if type(self.desktop_id) is not str or not self.desktop_id:
            raise TerminalIntentError("desktop_id must be a non-empty string")
        if len(self.desktop_id) > MAX_DESKTOP_ID_CHARS:
            raise TerminalIntentError("desktop_id exceeds its bound")
        if type(self.candidates) is not tuple:
            raise TerminalIntentError("candidates must be a tuple")
        if not self.candidates or len(self.candidates) > MAX_INSTALLED:
            raise TerminalIntentError("candidates must be a bounded non-empty tuple")
        for candidate in self.candidates:
            if type(candidate) is not str or candidate not in TERMINAL_DESKTOP_IDS:
                raise TerminalIntentError("candidate is not a known terminal ID")
        if self.desktop_id not in self.candidates:
            raise TerminalIntentError("desktop_id must be one of the candidates")
        if self.launch_surface != LAUNCH_SURFACE:
            raise TerminalIntentError("launch_surface is not supported")
        if self.elevated is not False:
            raise TerminalIntentError("terminal intents are never elevated")
        if type(self.argv) is not tuple or self.argv:
            raise TerminalIntentError("terminal intents carry no arguments")

    def to_mapping(self) -> dict:
        """Plain-data form for a host bridge; no handles or callables."""
        return {
            "desktop_id": self.desktop_id,
            "candidates": list(self.candidates),
            "launch_surface": self.launch_surface,
            "elevated": self.elevated,
            "argv": list(self.argv),
        }


@dataclass(frozen=True)
class TerminalIntentResult:
    """Outcome: PREPARED, UNAVAILABLE (no terminal) or REJECTED (unsafe)."""

    status: str
    reason: str = ""
    intent: object = None

    def __post_init__(self) -> None:
        if self.status not in ("PREPARED", "UNAVAILABLE", "REJECTED"):
            raise TerminalIntentError("unknown result status")
        if type(self.reason) is not str or len(self.reason) > 128:
            raise TerminalIntentError("reason must be a bounded string")
        if self.status == "PREPARED":
            if not isinstance(self.intent, TerminalIntent):
                raise TerminalIntentError("a prepared result needs a TerminalIntent")
            if self.reason:
                raise TerminalIntentError("a prepared result has no reason")
        else:
            if self.intent is not None:
                raise TerminalIntentError("a refused result carries no intent")
            if not self.reason:
                raise TerminalIntentError("a refused result needs a reason")

    @property
    def success(self) -> bool:
        return self.status == "PREPARED"


def _reject(reason: str) -> TerminalIntentResult:
    return TerminalIntentResult(status="REJECTED", reason=reason)


def _installed_set(installed: object) -> object:
    """Validate the availability snapshot, or return None when unknown."""
    if installed is None:
        return None
    if type(installed) not in (tuple, list, frozenset, set):
        raise TerminalIntentError("installed must be a collection of desktop IDs")
    if len(installed) > MAX_INSTALLED:
        raise TerminalIntentError("installed exceeds its entry bound")
    for item in installed:
        if type(item) is not str or not item or len(item) > MAX_DESKTOP_ID_CHARS:
            raise TerminalIntentError("installed entries must be bounded strings")
    return frozenset(installed)


def prepare_terminal_intent(
    request: object,
    *,
    installed: object = None,
    elevated: object = False,
) -> TerminalIntentResult:
    """Resolve an untrusted terminal request into an explicit inert intent.

    ``installed`` is ``None`` when availability is unknown, otherwise a
    bounded collection of desktop IDs reported by the host. When it is known
    and holds no allowlisted terminal, the result is UNAVAILABLE; a terminal
    is never invented. ``elevated`` must be an exact bool and any True value
    is refused.
    """
    if type(elevated) is not bool:
        raise TerminalIntentError("elevated must be a bool")
    if elevated:
        return _reject("elevated execution is never prepared")
    if type(request) is not str:
        return _reject("request must be a string")
    if not request or request != request.strip():
        return _reject("request must be an exact token")
    if any(char in request for char in _UNSAFE_CHARS):
        return _reject("request contains unsafe characters")
    if _ELEVATION_TOKENS.search(request):
        return _reject("elevation or shell wrapper not permitted")
    if any(char.isspace() for char in request):
        return _reject("arguments are not accepted")
    if request != _DOCK_LABEL and request not in TERMINAL_DESKTOP_IDS:
        return _reject("unknown terminal application")

    available = _installed_set(installed)
    if available is None:
        chosen = TERMINAL_DESKTOP_IDS[0]
    else:
        chosen = next((item for item in TERMINAL_DESKTOP_IDS
                       if item in available), None)
        if chosen is None:
            return TerminalIntentResult(
                status="UNAVAILABLE",
                reason="no terminal application available",
            )

    return TerminalIntentResult(
        status="PREPARED",
        intent=TerminalIntent(desktop_id=chosen),
    )
