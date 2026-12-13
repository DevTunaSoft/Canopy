"""Pure contract for the Classic shell's EWMH window observer.

The compiled shell owns one concrete reader (``prototype/classic/main.cpp``)
that speaks the X11 client list over the connection Qt's own xcb platform
plugin already owns. This module is the *specification* of that reader: the
same bounds, the same application table, the same attribution rule and the
same snapshot shape, expressed as a pure fold so the decisions can be tested
without a display.

What the reader supplies per window, and nothing else:

* the window id from ``_NET_CLIENT_LIST`` on the root window;
* ``_NET_WM_PID`` (a CARDINAL, may be absent);
* ``WM_CLASS`` (two NUL-separated strings, instance then class);
* the executable basename for that pid, read from ``/proc/<pid>/exe``.

Attribution rule (the part that must never guess):

1. PID is primary. A pid whose executable basename is in exactly one approved
   app's executable set names that app.
2. ``WM_CLASS`` is the fallback, used only when the pid is present but its
   executable is unknown, or when class is the only recognized evidence.
3. When pid and class both resolve and disagree, the window is *unattributed*.
   Neither wins: raising the wrong application is worse than raising nothing.
   The window earns no reference and no serial, but its pid still proves the
   executable's app is running, so FOCUS refuses (``no_window``) instead of
   launching a second instance.
4. A window without ``_NET_WM_PID`` cannot produce a real owner, because an
   owner is a pid. Class alone is not enough to claim an app is running; such
   a window is counted and dropped, never published with a borrowed pid.
5. A class or executable name that maps to more than one approved app
   (``evolution`` is both Mail and Calendar) is ambiguous and never attributed.

Nothing here opens an X connection, reads a file at call time, starts a
process, polls or keeps history. ``build_observation`` is a one-shot fold over a
caller-supplied list; serial minting is carried explicitly in the returned
observation. The one import-time read is the compiled allowlist (see below).

Where the application table comes from
--------------------------------------

:data:`APP_CLASSES` and :data:`APP_EXECUTABLES` are derived from the compiled
allowlist (:mod:`canopy_features.system.launch_allowlist`), not restated: each
desktop id yields its reverse-DNS stem and trailing component as ``WM_CLASS``
candidates and its trailing component as an executable. Two additions are
explicit and bounded -- :data:`EXECUTABLE_ALIASES` and :data:`CLASS_ALIASES`
for packaging names no id can imply, each in the one table it can appear in
(Firefox's ``Navigator`` is a class word; Debian's ``chromium-browser`` is an
executable basename), and :data:`GENERIC_TOKENS` for words that name a category
rather than a program. All three are described where they are declared.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from types import MappingProxyType
from typing import Callable, Mapping, Optional, Sequence, Tuple

from canopy_features.system.launch_allowlist import (
    LABELS,
    capability_programs_for,
    class_tokens,
    executable_tokens,
    ids_for,
)

__all__ = [
    "MAX_OBSERVED_WINDOWS",
    "MAX_OWNERS",
    "MAX_PIDS_PER_APP",
    "MAX_PID",
    "MAX_SERIAL",
    "MAX_CLASS_CHARS",
    "SHELL_ORIGIN",
    "STATUS_OK",
    "STATUS_UNSUPPORTED",
    "UNSUPPORTED_REASON",
    "APPROVED_APPS",
    "APP_EXECUTABLES",
    "APP_CLASSES",
    "GENERIC_TOKENS",
    "EXECUTABLE_ALIASES",
    "CLASS_ALIASES",
    "PACKAGING_ALIASES",
    "packaging_alias_tokens",
    "ClientWindow",
    "Attribution",
    "Owner",
    "WindowRef",
    "Observation",
    "normalize_wm_class",
    "executable_basename",
    "app_for_executable",
    "app_for_class",
    "attribute",
    "build_observation",
    "focus_reachable",
    "addressable_window",
    "snapshot_fields",
]

# Mirrors the compiled consumer's bounds: WindowActivationState::kMaxApps (64),
# kMaxPidsPerApp (8), kMaxPid / kMaxSerial (INT_MAX), kMaxIdLength (128).
MAX_OBSERVED_WINDOWS = 64
MAX_OWNERS = 64
MAX_PIDS_PER_APP = 8
MAX_PID = 2_147_483_647
MAX_SERIAL = 2_147_483_647
MAX_CLASS_CHARS = 128
MAX_WINDOW_ID = 0xFFFF_FFFF

SHELL_ORIGIN = "Canopy"

STATUS_OK = "OK"
STATUS_UNSUPPORTED = "UNSUPPORTED"

# The exact sentence the shell logs and reports when it refuses.
UNSUPPORTED_REASON = "activation unsupported on this platform"
HEADLESS_REASON = "no X11 client list on this platform"

# The approved dock set (mirrors approvedDockNames()) and the desktop entries
# SystemAppLauncher.cpp already resolves for each name. Only these families can
# ever be attributed: an unapproved app must never become a focus target.
#
# Both token tables are DERIVED from the compiled allowlist
# (canopy_features.system.launch_allowlist), never restated. They used to be a
# hand copy, and the copy went stale: #1163 added org.kde.elisa.desktop and
# #1110 the Thunderbird snap id, so the dock could launch a window whose class
# this module had never heard of. The window was visibly running and the tile
# stayed dark -- `refused:no_window` for an app the user could see.
APPROVED_APPS = LABELS

# Names a desktop id cannot imply, each anchored to the id it belongs with and
# split by the table it can actually appear in. This is the *named gap*: the
# table carries a desktop id, this module needs an executable or a WM_CLASS, and
# the desktop stack does not agree on the spelling. Every entry is an existing
# measured token the derivation cannot reach -- a Firefox window whose class is
# `Navigator`, Debian's `chromium-browser`, GNOME's `gnome-calendar` binary
# behind `org.gnome.Calendar.desktop`. None is invented here, and the parity
# test fails if one becomes derivable (that would mean the table moved and the
# alias is now a stale duplicate).
#
# The split is the fix for a kind drift: an alias used to be added to BOTH
# tables, so `navigator` was looked for as an executable basename and
# `chromium-browser`, `firefox-bin`, `firefox-esr`, `google-chrome-stable` and
# `thunderbird-bin` were looked for as WM_CLASS class words. Those are program
# names, not class words; the compiled kClassTokens/kExecutableTokens tables
# never carried them that way, so a build that set WM_CLASS to one of them would
# have been attributed by this module and refused by the shipping shell. The
# parity test now compares both tables against the compiled ones in both
# directions, so the two cannot drift apart again.
EXECUTABLE_ALIASES = MappingProxyType({
    "firefox.desktop": ("firefox-esr", "firefox-bin"),
    "chromium.desktop": ("chromium-browser",),
    "google-chrome.desktop": ("google-chrome-stable",),
    "org.gnome.Epiphany.desktop": ("epiphany-browser",),
    "thunderbird.desktop": ("thunderbird-bin",),
    "org.gnome.Calendar.desktop": ("gnome-calendar",),
    "org.gnome.Settings.desktop": ("gnome-control-center",),
})

# `navigator` is Firefox's WM_CLASS *class half* (Mozilla's internal application
# name). Nothing is executed as `navigator`, so it is a class word only.
CLASS_ALIASES = MappingProxyType({
    "firefox.desktop": ("navigator",),
    # Carried by both compiled tables, so both here: the Debian binary name and
    # the class the same launcher reports. Keeping them is deliberate -- a token
    # is not deleted to make a table match.
    "org.gnome.Epiphany.desktop": ("epiphany-browser",),
    "org.gnome.Calendar.desktop": ("gnome-calendar",),
    "org.gnome.Settings.desktop": ("gnome-control-center",),
})

# The named-gap view: every alias anchored to its id, in one table, so a reader
# (and the mirror-parity gate) can see the whole gap at once. The build uses the
# two kind-specific tables above, never this one.
PACKAGING_ALIASES = MappingProxyType({
    desktop_id: tuple(dict.fromkeys(
        EXECUTABLE_ALIASES.get(desktop_id, ())
        + CLASS_ALIASES.get(desktop_id, ())))
    for desktop_id in dict.fromkeys(tuple(EXECUTABLE_ALIASES) + tuple(CLASS_ALIASES))
})

# Tokens that name a category, not a program. A window whose WM_CLASS is
# literally `terminal`, or a pid whose executable is `/usr/bin/settings`, is
# some program this allowlist never named -- possibly one the tile may not
# start -- so it is not attributed at all. Raising the wrong application is
# worse than raising nothing. The full reverse-DNS names (org.gnome.terminal,
# org.gnome.settings, org.gnome.calendar) and the hyphenated ids
# (gnome-terminal, cinnamon-settings) stay: those identify one program.
GENERIC_TOKENS = frozenset(("calendar", "settings", "terminal"))


def packaging_alias_tokens() -> frozenset:
    """Every alias token, whatever kind and whatever id it is anchored to."""
    return frozenset(token for tokens in PACKAGING_ALIASES.values()
                     for token in tokens)


def _row(label: str, derive, aliases, drop=frozenset()) -> Tuple[str, ...]:
    """One label's tokens: derived from its ids, plus that id's aliases."""
    tokens = []
    for desktop_id in ids_for(label):
        tokens.extend(derive(desktop_id))
        tokens.extend(aliases.get(desktop_id, ()))
    return tuple(token for token in dict.fromkeys(tokens) if token not in drop)


def _capability_tokens(label: str) -> Tuple[str, ...]:
    """Tokens for programs the tile's capability backend can start.

    These launches have no desktop id, so nothing in the allowlist derives
    them; the backend's own ``candidates()`` table is the source. Both the
    executable basename and the WM_CLASS class half are the program name for
    these programs (``dolphin``, ``xterm``, ``alacritty``), so the same token
    serves both tables.
    """
    return tuple(token for token in capability_programs_for(label)
                 if token not in GENERIC_TOKENS)


# Capability-backend programs join both tables: the same program name is the
# executable basename and, for these, the WM_CLASS class half. The alias split
# above stays intact -- capability tokens are appended after the per-kind row.
APP_EXECUTABLES = MappingProxyType({
    label: tuple(dict.fromkeys(
        _row(label, executable_tokens, EXECUTABLE_ALIASES, GENERIC_TOKENS)
        + _capability_tokens(label)))
    for label in APPROVED_APPS})

APP_CLASSES = MappingProxyType({
    label: tuple(dict.fromkeys(
        _row(label, class_tokens, CLASS_ALIASES, GENERIC_TOKENS)
        + _capability_tokens(label)))
    for label in APPROVED_APPS})

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _index(table: Mapping[str, Sequence[str]]) -> Mapping[str, Optional[str]]:
    """token -> app, or None when more than one approved app claims it."""
    seen = {}
    ambiguous = set()
    for app in APPROVED_APPS:
        for token in table.get(app, ()):
            key = token.lower()
            if key in seen and seen[key] != app:
                ambiguous.add(key)
            else:
                seen[key] = app
    for key in ambiguous:
        seen[key] = None
    return MappingProxyType(seen)


_EXECUTABLE_INDEX = _index(APP_EXECUTABLES)
_CLASS_INDEX = _index(APP_CLASSES)


def _bounded_text(value: str, limit: int) -> str:
    return _CONTROL.sub(" ", value).strip()[:limit]


def executable_basename(value: object) -> str:
    """Basename of a /proc/<pid>/exe target, lowercased, or "" when unusable."""
    if type(value) is not str:
        return ""
    text = value.strip()
    if not text:
        return ""
    text = text.split("\x00", 1)[0]
    # A deleted executable is reported as "/path/name (deleted)".
    if text.endswith(" (deleted)"):
        text = text[: -len(" (deleted)")]
    text = text.rsplit("/", 1)[-1]
    return _bounded_text(text, MAX_CLASS_CHARS).lower()


def normalize_wm_class(value: object) -> str:
    """Class half of WM_CLASS (instance\\0class\\0), lowercased and bounded.

    Accepts raw bytes straight from the property or an already-decoded string.
    The second string wins, which is the class ICCCM reserves for window
    managers; the instance name is only a fallback when class is empty.
    """
    if isinstance(value, (bytes, bytearray)):
        try:
            text = bytes(value).decode("utf-8", "replace")
        except Exception:  # pragma: no cover - decode above never raises
            return ""
    elif type(value) is str:
        text = value
    else:
        return ""
    parts = text.split("\x00")
    class_part = parts[1] if len(parts) > 1 and parts[1] else parts[0]
    return _bounded_text(class_part, MAX_CLASS_CHARS).lower()


def app_for_executable(value: object) -> str:
    return _EXECUTABLE_INDEX.get(executable_basename(value)) or ""


def app_for_class(value: object) -> str:
    return _CLASS_INDEX.get(normalize_wm_class(value)) or ""


def _check_int(value: object, low: int, high: int, name: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid %s" % name)
    return value


@dataclass(frozen=True)
class ClientWindow:
    """One raw client-list row. ``pid == 0`` means ``_NET_WM_PID`` was absent."""

    window_id: int
    pid: int = 0
    wm_class: str = ""

    def __post_init__(self):
        _check_int(self.window_id, 1, MAX_WINDOW_ID, "window id")
        _check_int(self.pid, 0, MAX_PID, "pid")
        if type(self.wm_class) is not str:
            raise TypeError("wm_class must be a string")


@dataclass(frozen=True)
class Attribution:
    app_id: str
    via: str  # "pid" or "class"


@dataclass(frozen=True)
class Owner:
    pid: int
    app_id: str


@dataclass(frozen=True)
class WindowRef:
    window_id: int
    serial: int
    owner: str


@dataclass(frozen=True)
class Observation:
    """One folded read: exactly what the shell may publish, plus counters."""

    status: str
    reason: str
    owners: Tuple[Owner, ...]
    refs: Tuple[WindowRef, ...]
    grants: Tuple[Tuple[str, str], ...]
    next_serial: int
    observed: int = 0
    attributed: int = 0
    missing_pid: int = 0
    conflicts: int = 0
    unknown: int = 0
    duplicates: int = 0
    over_limit: int = 0
    unpublishable: int = 0

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK


def _refusal(backend: str) -> Observation:
    reason = UNSUPPORTED_REASON if backend == "wayland" else HEADLESS_REASON
    return Observation(STATUS_UNSUPPORTED, reason, (), (), (), 1)


def _attribute_with_reason(
    window: ClientWindow, executable: str
) -> Tuple[str, str, str]:
    """Return (app, via, reason); reason is pid, class, conflict or unknown."""
    pid_app = app_for_executable(executable)
    class_app = app_for_class(window.wm_class)
    if pid_app and class_app:
        if pid_app != class_app:
            return "", "", "conflict"
        return pid_app, "pid", "pid"
    if pid_app:
        return pid_app, "pid", "pid"
    if class_app:
        return class_app, "class", "class"
    return "", "", "unknown"


def attribute(window: ClientWindow, executable: object = "") -> Optional[Attribution]:
    """Pure single-window attribution; see the module rule list."""
    if not isinstance(window, ClientWindow):
        raise TypeError("window must be a ClientWindow")
    app, via, _ = _attribute_with_reason(window, executable)
    return Attribution(app, via) if app else None


def _check_windows(windows: object) -> Sequence[ClientWindow]:
    if not isinstance(windows, (list, tuple)):
        raise TypeError("windows must be a list or tuple")
    for window in windows:
        if not isinstance(window, ClientWindow):
            raise TypeError("windows must contain ClientWindow values")
    return windows


def build_observation(
    windows: Sequence[ClientWindow],
    *,
    backend: str = "x11",
    executable_for_pid: Optional[Callable[[int], Optional[str]]] = None,
    previous: Optional[Observation] = None,
) -> Observation:
    """Fold one client-list read into publishable owners, refs and grants.

    ``previous`` carries the serial high-water mark and the serials still in
    use; a window that left the list and later returns gets a *new* serial, so
    a recycled X id can never revive an old reference.
    """
    if type(backend) is not str:
        raise TypeError("backend must be a string")
    if backend not in ("x11", "xcb"):
        return _refusal(backend)
    windows = _check_windows(windows)
    if executable_for_pid is not None and not callable(executable_for_pid):
        raise TypeError("executable_for_pid must be callable or None")
    if previous is not None and not isinstance(previous, Observation):
        raise TypeError("previous must be an Observation or None")

    serials = {ref.window_id: ref.serial for ref in previous.refs} if previous else {}
    next_serial = previous.next_serial if previous else 1

    ordered = sorted(windows, key=lambda window: window.window_id)
    seen_ids = set()
    unique = []
    duplicates = 0
    for window in ordered:
        if window.window_id in seen_ids:
            duplicates += 1
            continue
        if window.window_id > MAX_PID:
            # The compiled state component reads window ids as 32-bit signed.
            unique.append(("unpublishable", window))
            continue
        seen_ids.add(window.window_id)
        unique.append(("window", window))

    candidates = []  # (window, app, via)
    live_only = []  # Owner rows for a conflicted window's pid
    missing_pid = conflicts = unknown = unpublishable = 0
    for tag, window in unique:
        if tag == "unpublishable":
            unpublishable += 1
            continue
        if window.pid < 1:
            missing_pid += 1
            continue
        executable = ""
        if executable_for_pid is not None:
            try:
                resolved = executable_for_pid(window.pid)
            except Exception:
                resolved = None
            if type(resolved) is str:
                executable = resolved
        app, via, reason = _attribute_with_reason(window, executable)
        if reason == "conflict":
            # The window is never attributed: no ref, no serial, nothing the
            # shell may raise. The pid is still proof that the executable's
            # app is running, so FOCUS must refuse instead of launching a
            # second instance -- liveness only.
            conflicts += 1
            live_only.append(Owner(
                window.pid,
                app_for_executable(executable) or app_for_class(window.wm_class)))
            continue
        if not app:
            unknown += 1
            continue
        candidates.append((window, app, via))

    # One pid must name one app. Windows of a pid that produced two different
    # app verdicts are all dropped: the pid itself is contradictory evidence.
    by_pid = {}
    for window, app, via in candidates:
        by_pid.setdefault(window.pid, set()).add(app)
    contradicted = {pid for pid, apps in by_pid.items() if len(apps) > 1}

    by_app_pids = {app: set() for app in APPROVED_APPS}
    pairs = []  # (WindowRef, pid)
    over_limit = 0
    for window, app, via in candidates:
        if window.pid in contradicted:
            conflicts += 1
            continue
        pids = by_app_pids[app]
        if window.pid not in pids and len(pids) >= MAX_PIDS_PER_APP:
            over_limit += 1
            continue
        window_serial = serials.get(window.window_id)
        if window_serial is None:
            if next_serial > MAX_SERIAL:
                over_limit += 1
                continue
            serials[window.window_id] = next_serial
            window_serial = next_serial
            next_serial += 1
        pids.add(window.pid)
        pairs.append((WindowRef(window.window_id, window_serial, app), window.pid))

    # One owner row per pid: a pid can own several windows, and the compiled
    # parser refuses a duplicate pid outright.
    unique_owners = {}
    for ref, pid in pairs:
        unique_owners.setdefault(pid, Owner(pid, ref.owner))
    # A conflicted pid adds liveness, never a window. It obeys the same bounds
    # as a referenced pid: the compiled parser refuses a snapshot with a ninth
    # pid for one app or more than MAX_OWNERS rows.
    for owner in live_only:
        if owner.pid in unique_owners:
            continue
        pids = by_app_pids[owner.app_id]
        if len(unique_owners) >= MAX_OWNERS or len(pids) >= MAX_PIDS_PER_APP:
            over_limit += 1
            continue
        pids.add(owner.pid)
        unique_owners[owner.pid] = owner
    owners = sorted(unique_owners.values(), key=lambda owner: (owner.app_id, owner.pid))
    if len(owners) > MAX_OWNERS:
        kept_pids = {owner.pid for owner in owners[:MAX_OWNERS]}
        owners = owners[:MAX_OWNERS]
        pairs = [pair for pair in pairs if pair[1] in kept_pids]
    refs = sorted((ref for ref, _ in pairs), key=lambda ref: ref.window_id)

    live_ids = {ref.window_id for ref in refs}
    serials = {wid: serial for wid, serial in serials.items() if wid in live_ids}
    apps = sorted({owner.app_id for owner in owners})
    grants = tuple((SHELL_ORIGIN, app) for app in apps)

    return Observation(
        STATUS_OK, "", tuple(owners), tuple(refs), grants, next_serial,
        observed=len(windows), attributed=len(refs), missing_pid=missing_pid,
        conflicts=conflicts, unknown=unknown, duplicates=duplicates,
        over_limit=over_limit, unpublishable=unpublishable,
    )


def focus_reachable(observation: Observation, app_id: str,
                    *, launcher_enabled: bool = True) -> bool:
    """Mirror the FOCUS branch of WindowActivationState::resolveActivation.

    FOCUS needs all three: the app has a real owner (so ``isRunning``), the
    launcher is enabled, and the shell's own origin is authorized to focus it.
    """
    if not isinstance(observation, Observation) or not observation.ok:
        return False
    if type(launcher_enabled) is not bool:
        raise TypeError("launcher_enabled must be a bool")
    running = any(owner.app_id == app_id for owner in observation.owners)
    granted = (SHELL_ORIGIN, app_id) in observation.grants
    return bool(running and granted and launcher_enabled)


def addressable_window(observation: Observation, app_id: str) -> int:
    """Lowest live window id owned by the app, or 0 -- liveWindowFor()'s rule."""
    if not isinstance(observation, Observation) or not observation.ok:
        return 0
    owned = [ref.window_id for ref in observation.refs if ref.owner == app_id]
    return min(owned) if owned else 0


def snapshot_fields(observation: Observation) -> dict:
    """The three host-snapshot lists, exactly as the compiled parser reads them."""
    if not isinstance(observation, Observation):
        raise TypeError("observation must be an Observation")
    if not observation.ok:
        return {"owners": [], "grants": [], "windowRefs": []}
    return {
        "owners": [{"pid": owner.pid, "app_id": owner.app_id}
                   for owner in observation.owners],
        "grants": [[origin, app] for origin, app in observation.grants],
        "windowRefs": [{"window_id": ref.window_id, "serial": ref.serial,
                        "owner": ref.owner} for ref in observation.refs],
    }
