"""Offline deterministic focus-navigation contract for Canopy Classic.

Pure model of the keyboard-focus declarations in
``prototype/classic/{Main,ShellMenuBar,LauncherOverlay}.qml``: focus rings per
view, modal focus traps, escape-to-close, and the "no matching applications"
empty launcher. Every transition takes a frozen :class:`FocusSession` and
returns a new one, so a test can assert focus order without a display.
Inputs are bounded and unknown commands or views fail closed.

It does not import Qt, open a window, read QML, poll, spawn threads, read a
clock or use randomness, and it proves nothing about a running desktop; the
compiled application must wire the same contract for runtime use. This module
also does not map key events to commands - the host decides which command a
key press means.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

CONTRACT_VERSION = 1

MENU_NAMES: Tuple[str, ...] = ("File", "Edit", "View", "Go", "Window", "Help")
APPROVED_APPS: Tuple[str, ...] = (
    "Browser", "Mail", "Files", "Calendar",
    "Photos", "Music", "Terminal", "Settings",
)

MAX_NAME_LENGTH = 128
MAX_VIEWS = 32
MAX_TARGETS = 64
MAX_STACK_DEPTH = 16
MAX_COMMANDS = 256

# A focus state is (view name, target name) or None when nothing has focus.
FocusState = Optional[Tuple[str, str]]


class FocusContractError(ValueError):
    """Invalid contract, invalid session or violated modal trap (fail closed)."""


def _require_name(field: str, value: object, limit: int = MAX_NAME_LENGTH) -> str:
    if type(value) is not str or not value.strip():
        raise FocusContractError(field + " must be a non-empty string")
    if len(value) > limit:
        raise FocusContractError(field + " exceeds " + str(limit) + " characters")
    if any(not char.isprintable() for char in value):
        raise FocusContractError(field + " contains a non-printable character")
    return value


def _require_flag(field: str, value: object) -> bool:
    if type(value) is not bool:
        raise FocusContractError(field + " must be a bool")
    return value


@dataclass(frozen=True)
class FocusTarget:
    """One focusable element. ``name`` is unique inside its view."""

    name: str
    accessible_name: str = ""
    enabled: bool = True

    def __post_init__(self) -> None:
        _require_name("name", self.name)
        if type(self.accessible_name) is not str:
            raise FocusContractError("accessible_name must be a string")
        if len(self.accessible_name) > MAX_NAME_LENGTH:
            raise FocusContractError("accessible_name exceeds length limit")
        _require_flag("enabled", self.enabled)


@dataclass(frozen=True)
class FocusView:
    """An ordered focus ring: menu bar, open menu, launcher overlay or grid.

    ``wraps`` is the tab-ring behaviour at either end; ``modal`` marks an
    overlay that traps focus so the base view is neither navigable nor
    replaceable while it is open.
    """

    name: str
    targets: Tuple[FocusTarget, ...] = ()
    initial: Optional[str] = None
    wraps: bool = True
    modal: bool = False

    def __post_init__(self) -> None:
        _require_name("view name", self.name)
        if type(self.targets) is not tuple:
            raise FocusContractError("targets must be a tuple of FocusTarget")
        if len(self.targets) > MAX_TARGETS:
            raise FocusContractError("too many focus targets")
        for target in self.targets:
            if not isinstance(target, FocusTarget):
                raise FocusContractError("targets must contain FocusTarget")
        names = [target.name for target in self.targets]
        if len(names) != len(set(names)):
            raise FocusContractError(
                "duplicate focus target in view %r" % (self.name,))
        if self.initial is not None:
            _require_name("initial", self.initial)
        _require_flag("wraps", self.wraps)
        _require_flag("modal", self.modal)

    def enabled_targets(self) -> Tuple[FocusTarget, ...]:
        """Return the focusable targets in declared order."""
        return tuple(target for target in self.targets if target.enabled)


@dataclass(frozen=True)
class FocusSession:
    """Immutable traversal state: the view stack plus one cursor per view."""

    views: Tuple[FocusView, ...]
    stack: Tuple[str, ...] = ()
    cursors: Tuple[Tuple[str, Optional[int]], ...] = ()

    def __post_init__(self) -> None:
        if type(self.views) is not tuple:
            raise FocusContractError("views must be a tuple of FocusView")
        if len(self.views) > MAX_VIEWS:
            raise FocusContractError("too many focus views")
        names = []
        for view in self.views:
            if not isinstance(view, FocusView):
                raise FocusContractError("views must contain FocusView")
            names.append(view.name)
        if len(names) != len(set(names)):
            raise FocusContractError("duplicate focus view name")
        if type(self.stack) is not tuple:
            raise FocusContractError("stack must be a tuple of view names")
        if len(self.stack) > MAX_STACK_DEPTH:
            raise FocusContractError("focus stack is too deep")
        for name in self.stack:
            if name not in names:
                raise FocusContractError("unknown focus view %r" % (name,))
        if type(self.cursors) is not tuple:
            raise FocusContractError("cursors must be a tuple of pairs")
        seen = set()
        for entry in self.cursors:
            if type(entry) is not tuple or len(entry) != 2:
                raise FocusContractError("cursor must be a (view, index) pair")
            name, index = entry
            if name not in names or name in seen:
                raise FocusContractError("cursor names must be known views")
            seen.add(name)
            if index is not None and (type(index) is not int or index < 0):
                raise FocusContractError("cursor index must be a non-negative int")

    def view(self, name: str) -> FocusView:
        """Return the named view, raising FocusContractError when unknown."""
        for view in self.views:
            if view.name == name:
                return view
        raise FocusContractError("unknown focus view %r" % (name,))

    def cursor(self, name: str) -> Optional[int]:
        """Return the stored cursor for ``name``, or None when unset."""
        for view_name, index in self.cursors:
            if view_name == name:
                return index
        return None

    def with_cursor(self, name: str, index: Optional[int]) -> "FocusSession":
        """Return a copy with one cursor replaced."""
        entries = tuple(
            (view_name, index if view_name == name else current)
            for view_name, current in self.cursors
        )
        if all(view_name != name for view_name, _ in self.cursors):
            entries = entries + ((name, index),)
        return FocusSession(self.views, self.stack, entries)


def active_view(session: FocusSession) -> Optional[FocusView]:
    """Return the top of the stack, or None when no view is open."""
    _require_session(session)
    return session.view(session.stack[-1]) if session.stack else None


def current_target(session: FocusSession) -> FocusState:
    """Return ``(view, target)`` for the active cursor, or None."""
    view = active_view(session)
    if view is None:
        return None
    enabled = view.enabled_targets()
    index = session.cursor(view.name)
    if index is None or not 0 <= index < len(enabled):
        return None
    return (view.name, enabled[index].name)


def new_session(views: Sequence[FocusView]) -> FocusSession:
    """Validate ``views`` and return an empty session (nothing focused).

    Duplicate view names or duplicate target names inside a view are refused
    here rather than resolved silently, so a broken ring cannot look navigable.
    """
    if isinstance(views, (str, bytes)) or isinstance(views, FocusView):
        raise FocusContractError("views must be a sequence of FocusView")
    if not isinstance(views, (tuple, list)):
        raise FocusContractError("views must be a tuple or list of FocusView")
    if len(views) > MAX_VIEWS:
        raise FocusContractError("too many focus views")
    return FocusSession(tuple(views))


def set_base(session: FocusSession, name: str) -> FocusSession:
    """Replace the root view with ``name`` and focus its initial target.

    Refused while any open view is modal: replacing the base underneath a
    focus trap would move focus out of the overlay.
    """
    _require_session(session)
    _require_name("view name", name)
    if any(session.view(open_name).modal for open_name in session.stack):
        raise FocusContractError("cannot replace base while a modal is open")
    session.view(name)
    rebased = FocusSession(session.views, (name,), session.cursors)
    return focus_initial(rebased)


def open_view(session: FocusSession, name: str) -> FocusSession:
    """Push ``name`` onto the stack and focus its initial target."""
    _require_session(session)
    _require_name("view name", name)
    session.view(name)
    if len(session.stack) >= MAX_STACK_DEPTH:
        raise FocusContractError("focus stack is too deep")
    pushed = FocusSession(session.views, session.stack + (name,), session.cursors)
    return focus_initial(pushed)


def close_view(session: FocusSession) -> FocusSession:
    """Pop the top view. The view below keeps the cursor it had when covered."""
    _require_session(session)
    if not session.stack:
        return session
    return FocusSession(session.views, session.stack[:-1], session.cursors)


def escape(session: FocusSession) -> FocusSession:
    """Escape closes the top overlay (``Keys.onEscapePressed`` in the QML)."""
    return close_view(session)


def focus_initial(session: FocusSession) -> FocusSession:
    """Move the active view's cursor to its declared initial target."""
    view = active_view(session)
    if view is None:
        return session
    enabled = view.enabled_targets()
    if not enabled:
        return session.with_cursor(view.name, None)
    names = [target.name for target in enabled]
    index = names.index(view.initial) if view.initial in names else 0
    return session.with_cursor(view.name, index)


def step_focus(session: FocusSession, delta: int) -> FocusSession:
    """Move the active cursor by ``delta`` slots inside the active view only.

    ``wraps`` views rotate at either end; non-wrapping views clamp to the first
    or last enabled target instead of leaving the ring. A disabled target is
    never focused, and a view with no enabled target keeps no focus.
    """
    _require_session(session)
    if type(delta) is not int or delta == 0:
        raise FocusContractError("delta must be a non-zero int")
    view = active_view(session)
    if view is None:
        return session
    enabled = view.enabled_targets()
    if not enabled:
        return session.with_cursor(view.name, None)
    index = session.cursor(view.name)
    if index is None or not 0 <= index < len(enabled):
        index = 0 if delta > 0 else len(enabled) - 1
    else:
        index += delta
        if index < 0 or index >= len(enabled):
            if view.wraps:
                index %= len(enabled)
            else:
                # A non-wrapping ring holds at the end it ran into; resetting
                # to index 0 would silently wrap, which is the behaviour
                # ``wraps=False`` exists to prevent.
                index = len(enabled) - 1 if index >= len(enabled) else 0
    return session.with_cursor(view.name, index)


def focus_next(session: FocusSession) -> FocusSession:
    """Advance one slot in the active ring (Tab / Down)."""
    return step_focus(session, 1)


def focus_previous(session: FocusSession) -> FocusSession:
    """Retreat one slot in the active ring (Shift-Tab / Up)."""
    return step_focus(session, -1)


def verify_focus_order(view: FocusView) -> Tuple[str, ...]:
    """Return sorted contract problems for one ring. Empty means valid.

    Construction already refuses duplicate targets and duplicate views, so the
    only remaining way to declare a broken ring is an ``initial`` that names a
    missing or disabled target - the common QML mistake this check exists for.
    """
    if not isinstance(view, FocusView):
        raise FocusContractError("view must be a FocusView")
    problems = []
    if view.initial is not None:
        names = [target.name for target in view.targets]
        enabled = [target.name for target in view.enabled_targets()]
        if view.initial not in names:
            problems.append("initial target missing")
        elif view.initial not in enabled:
            problems.append("initial target disabled")
    return tuple(sorted(problems))


def classic_focus_views(
    filtered_apps: Sequence[str] = APPROVED_APPS,
) -> Tuple[FocusView, ...]:
    """Declared focus rings matched to the Classic QML object/accessible names.

    ``filtered_apps`` is the launcher's visible catalogue; pass an empty
    sequence to model the "No matching applications" view. Unknown labels are
    dropped rather than trusted, and the catalogue is bounded.
    """
    if isinstance(filtered_apps, (str, bytes)):
        raise FocusContractError("filtered_apps must be a sequence of labels")
    if not isinstance(filtered_apps, (tuple, list)):
        raise FocusContractError("filtered_apps must be a tuple or list")
    if len(filtered_apps) > MAX_TARGETS:
        raise FocusContractError("too many filtered applications")
    apps = []
    for label in filtered_apps:
        _require_name("application label", label)
        apps.append(label)

    views = [
        FocusView(
            "menu_bar",
            tuple(FocusTarget("%s menu" % name) for name in MENU_NAMES),
            initial="File menu",
            wraps=True,
        ),
        FocusView(
            "launcher",
            (FocusTarget("canopyLauncherSearch",
                         "Search available preview applications"),
             FocusTarget("canopyLauncherGrid", "Application grid")),
            initial="canopyLauncherSearch",
            wraps=True,
            modal=True,
        ),
        FocusView(
            "launcher_grid",
            tuple(FocusTarget("Select " + app, "Select " + app) for app in apps),
            wraps=True,
        ),
    ]
    # Each open menu is its own modal ring of enabled items; separators and the
    # disabled "Current Files location" item are not focus targets.
    menu_items = {
        "File": ("canopyMenuFileOpen", "canopyMenuFileClose", "canopyMenuFileHome"),
        "Edit": ("canopyMenuEditFind", "canopyMenuEditClear"),
        "View": ("canopyMenuViewToggle", "canopyMenuViewFocusSearch"),
        "Go": ("canopyMenuGoBack", "canopyMenuGoUp", "canopyMenuGoHome"),
        "Window": ("canopyMenuWindowFiles", "canopyMenuWindowClose"),
        "Help": ("canopyMenuHelpApplications", "canopyMenuHelpAbout"),
    }
    for name in MENU_NAMES:
        items = menu_items[name]
        views.append(FocusView(
            "menu_" + name.lower(),
            tuple(FocusTarget(item) for item in items),
            initial=items[0],
            wraps=True,
            modal=True,
        ))
    return tuple(views)


def _apply(session: FocusSession, command: object) -> FocusSession:
    if command == "next":
        return focus_next(session)
    if command == "previous":
        return focus_previous(session)
    if command == "initial":
        return focus_initial(session)
    if command == "pop":
        return close_view(session)
    if type(command) is tuple and len(command) == 2:
        verb, name = command
        if verb == "set_base":
            return set_base(session, name)
        if verb == "push":
            return open_view(session, name)
    raise FocusContractError("unknown command %r" % (command,))


def deterministic_trace(
    views: Sequence[FocusView],
    commands: Sequence[object],
) -> Tuple[FocusState, ...]:
    """Replay commands on a fresh session and return the focus after each one.

    Commands: ``'next'``, ``'previous'``, ``'initial'``, ``'pop'``,
    ``('set_base', name)`` or ``('push', name)``. Identical commands always
    produce an identical trace; an unknown command raises.
    """
    if isinstance(commands, (str, bytes)) or not isinstance(commands, (tuple, list)):
        raise FocusContractError("commands must be a sequence")
    if len(commands) > MAX_COMMANDS:
        raise FocusContractError("too many commands")
    session = new_session(views)
    trace = []
    for command in commands:
        session = _apply(session, command)
        trace.append(current_target(session))
    return tuple(trace)


def _require_session(session: object) -> FocusSession:
    if not isinstance(session, FocusSession):
        raise FocusContractError("session must be a FocusSession")
    return session
