"""Hand a resolved settings page to a launcher that can carry an argv.

``settings_targets`` decides *which* page a Settings row means and returns it as
an argv, ``("systemsettings", "kcm_networkmanagement")`` or
``("systemsettings",)`` for the control centre home. This module is the other
half of that pair: it takes that argv, proves it is still exactly the shape the
resolver is allowed to emit, and returns the request together with the
resolver's reason code, so a row can say ``module-not-installed`` instead of a
generic failure.

Honest limit, stated first
--------------------------

The compiled Classic launcher (``prototype/classic/SystemAppLauncher.cpp``)
does **not** take an argv. Its boundary is one exact dock label --
``"Settings"`` -- which :func:`SystemAppLauncher::candidatesFor` maps to a fixed
list of desktop ids, and its launch path is::

    g_app_info_launch(G_APP_INFO(info), nullptr, nullptr, &error)

The second argument is the file list and it is ``nullptr``: no files, no
arguments, no URI. So the compiled launcher cannot express
``systemsettings <module>`` even in principle, and the Settings candidate list
holds no ``systemsettings.desktop`` at all, so it cannot reach the control
centre either.

Faking a desktop file would not close that gap and would be a lie: GIO would
read ``Exec=systemsettings`` and start the control centre **at its home page**,
discarding the module the row resolved. That is why the candidate list here is
byte-identical to the compiled one and why ``systemsettings.desktop`` is
deliberately absent from it.

The argv entry
--------------

``prototype/classic/main.cpp`` now carries the one executor that can take this
argv, ``SettingsTargetLaunch``, published to QML as
``canopySettingsTargetLauncher``: ``launchProgram(program, arguments)`` for a
page and ``launchControlCentre()`` for the home, both over the resolver's single
program. So the capability is no longer one boolean about "the launcher".
:func:`launcher_capability` reports it **per entry**
(:mod:`canopy_features.quick_controls.launcher_capability`): the dock-label
entry still refuses an argv, and the two settings entries accept one. A caller
that reads only the aggregate fields gets the union; a caller deciding whether a
module can be delivered should read the entry it actually calls.

What remains true and unchanged: no new program, no new desktop id for the
dock-label path, no shell, and this module still composes a request rather than
starting anything.


Bounds
------

No subprocess, no shell, no ``exec``/``eval``, no filesystem read at call time,
no Qt, no network, no clock. The only inputs are a resolver decision (or a
domain token and the already-collected module ids) and this module's fixed
tables. The desktop-id table is a mirror for comparison only: nothing here
opens one. It is parsed once at import from the compiled table
(:mod:`canopy_features.system.launch_allowlist`), so it cannot drift from
``SystemAppLauncher.cpp``; that read is the module's only filesystem access.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Optional, Tuple

from canopy_features.apps.launch_argv import LaunchArgvError, build_launch_argv
from canopy_features.quick_controls.launcher_capability import (
    ENTRY_CAPABILITIES,
    EntryCapability,
    entry_capability,
)
from canopy_features.system.launch_allowlist import ids_for
from canopy_features.system.settings_targets import (
    MODULE_ID_PATTERN,
    SETTINGS_PROGRAM,
    STATUS_CONTROL_CENTRE,
    STATUS_MODULE,
    STATUS_REFUSED,
    SettingsTarget,
    resolve_settings_target,
)

__all__ = [
    "ALLOWED_EXECUTABLES",
    "CLAIM_NO_ARGUMENT_SMUGGLING",
    "CLAIM_NO_DESKTOP_FILE_FABRICATED",
    "CLAIM_NO_NEW_EXEC_SURFACE",
    "CLAIM_NO_PROCESS_LAUNCHED",
    "FIXED_CLAIMS",
    "GIO_BRIDGE",
    "LAUNCHER_ACCEPTS",
    "LAUNCHER_ARGV_CAPABLE",
    "LAUNCHER_ARGUMENTS_DELIVERED",
    "MAX_SETTINGS_ARGV",
    "REASON_INVALID_ARGV",
    "REASON_INVALID_DECISION",
    "SETTINGS_CANDIDATES",
    "SETTINGS_DOCK_LABEL",
    "LauncherCapability",
    "SettingsLaunch",
    "launcher_capability",
    "request_settings_launch",
    "settings_launch_for_domain",
    "validate_settings_argv",
]

#: Every input the shell's launch entries take, as one string: the dock-label
#: entry takes one exact label, the settings entries take an argv.
LAUNCHER_ACCEPTS = "argv+dock-label"

#: True: ``SettingsTargetLaunch::launchProgram`` takes ``(program, arguments)``
#: and spawns an explicit argv vector. The dock-label entry is still incapable
#: -- see :data:`canopy_features.quick_controls.launcher_capability.ENTRY_CAPABILITIES`,
#: where ``dock-label`` keeps ``accepts_argv=False`` because that is still true.
LAUNCHER_ARGV_CAPABLE = True

#: True for the same reason: the module token is the argv element. It is still
#: False for the dock-label entry (``g_app_info_launch`` with a null file list).
LAUNCHER_ARGUMENTS_DELIVERED = True

#: The bridge the compiled launcher already uses. This module adds no other.
GIO_BRIDGE = "gio"

#: The dock label whose row this module serves.
SETTINGS_DOCK_LABEL = "Settings"

#: :func:`SystemAppLauncher::candidatesFor` for ``"Settings"``, in source order,
#: read from the compiled table instead of restated. A mirror for comparison,
#: never a launch input. ``systemsettings.desktop`` is deliberately absent:
#: adding it would start the control centre home and silently drop the resolved
#: module.
SETTINGS_CANDIDATES: Tuple[str, ...] = ids_for(SETTINGS_DOCK_LABEL)

#: The resolver's one program, and the only executable this boundary accepts.
ALLOWED_EXECUTABLES = frozenset({SETTINGS_PROGRAM})

#: A settings page is ``<program> <module>`` or the bare control centre.
MAX_SETTINGS_ARGV = 2

#: Local refusals. Resolver reasons are propagated verbatim, never renamed.
REASON_INVALID_ARGV = "invalid-argv"
REASON_INVALID_DECISION = "invalid-decision"

CLAIM_NO_PROCESS_LAUNCHED = "no_process_launched"
CLAIM_NO_NEW_EXEC_SURFACE = "no_new_exec_surface"
CLAIM_NO_ARGUMENT_SMUGGLING = "no_argument_smuggling"
CLAIM_NO_DESKTOP_FILE_FABRICATED = "no_desktop_file_fabricated"

#: Fixed negative claims carried by every well-formed request.
FIXED_CLAIMS = (
    CLAIM_NO_ARGUMENT_SMUGGLING,
    CLAIM_NO_DESKTOP_FILE_FABRICATED,
    CLAIM_NO_NEW_EXEC_SURFACE,
    CLAIM_NO_PROCESS_LAUNCHED,
)

_MODULE_ID = re.compile(MODULE_ID_PATTERN)
_STATUSES = frozenset((STATUS_MODULE, STATUS_CONTROL_CENTRE, STATUS_REFUSED))


@dataclass(frozen=True)
class LauncherCapability:
    """What each launch entry can actually take. Constant, not a probe.

    The top-level fields are the union over :attr:`entries`; a caller that
    routes a real request should read the entry it calls instead, because the
    dock-label entry still refuses an argv while the settings entries accept
    one. ``can_carry_module`` is a property (it follows ``accepts_argv`` and
    ``arguments_delivered``), not a stored claim.
    """

    accepts: str
    accepts_argv: bool
    arguments_delivered: bool
    bridge: str
    settings_label: str
    settings_candidates: Tuple[str, ...]
    entries: Mapping[str, EntryCapability]

    @property
    def can_carry_module(self) -> bool:
        """True when any entry can deliver a module argument."""
        return self.accepts_argv and self.arguments_delivered

    def entry(self, name: str) -> EntryCapability:
        """The named entry's capability. KeyError, never a fallback."""
        return entry_capability(name)

    @property
    def argv_capable_entries(self) -> Tuple[str, ...]:
        return tuple(name for name, entry in self.entries.items()
                     if entry.accepts_argv)

    def to_dict(self):
        return {
            "accepts": self.accepts,
            "accepts_argv": self.accepts_argv,
            "arguments_delivered": self.arguments_delivered,
            "bridge": self.bridge,
            "settings_label": self.settings_label,
            "settings_candidates": list(self.settings_candidates),
            "can_carry_module": self.can_carry_module,
            "entries": {name: entry.to_dict()
                        for name, entry in self.entries.items()},
        }


@dataclass(frozen=True)
class SettingsLaunch:
    """One settings launch request. Compose only; nothing is started here.

    ``reason`` is the resolver's stable code, copied unchanged, so a row can
    render ``module-not-installed`` rather than collapse every miss into one
    generic failure. ``argv`` is the validated request: empty on any refusal.
    """

    domain: Optional[str]
    status: str
    argv: Tuple[str, ...]
    reason: str
    disclosure: str
    module: Optional[str] = None
    desktop_id: Optional[str] = None
    provenance: Optional[str] = None
    claims: Tuple[str, ...] = ()

    @property
    def targets_page(self) -> bool:
        return self.status == STATUS_MODULE

    @property
    def requestable(self) -> bool:
        """True only for a well-formed, non-refused request.

        It means "this argv may be handed to a host that starts a process";
        it never means this module started anything.
        """
        return bool(self.argv) and self.status != STATUS_REFUSED

    @property
    def refused(self) -> bool:
        return self.status == STATUS_REFUSED

    @property
    def row_reason(self) -> str:
        """The stable code a settings row prints verbatim."""
        return self.reason

    def to_dict(self):
        """Bounded mapping for a host bridge or evidence log."""
        return {
            "domain": self.domain,
            "status": self.status,
            "argv": list(self.argv),
            "reason": self.reason,
            "row_reason": self.row_reason,
            "disclosure": self.disclosure,
            "module": self.module,
            "targets_page": self.targets_page,
            "claims": list(self.claims),
        }


def launcher_capability() -> LauncherCapability:
    """Every launch entry's real boundary, as data.

    Per entry rather than per launcher: the dock-label entry still cannot carry
    an argument, and the two settings entries can. The top-level fields are the
    union, kept because :func:`settings_launch_for_domain` callers already read
    them; the entry table is what a router should use.
    """
    entries = ENTRY_CAPABILITIES
    return LauncherCapability(
        accepts=LAUNCHER_ACCEPTS,
        accepts_argv=LAUNCHER_ARGV_CAPABLE,
        arguments_delivered=LAUNCHER_ARGUMENTS_DELIVERED,
        bridge=GIO_BRIDGE,
        settings_label=SETTINGS_DOCK_LABEL,
        settings_candidates=SETTINGS_CANDIDATES,
        entries=entries,
    )


def _refused(reason, disclosure, module=None, desktop_id=None,
             provenance=None):
    return SettingsLaunch(
        domain=None,
        status=STATUS_REFUSED,
        argv=(),
        reason=reason,
        disclosure=disclosure,
        module=module,
        desktop_id=desktop_id,
        provenance=provenance,
    )


def validate_settings_argv(argv):
    """The exact shape this boundary will hand on, or ``None``.

    One element is the control centre home; two are ``<program> <module>``.
    Nothing else. Every element must be a plain string with no space, the
    program must be allowlisted, the module must match the resolver's own module
    id pattern, and the existing tested argv builder must reproduce the tuple
    byte for byte (it refuses shell syntax, control characters and oversize
    tokens).

    A space is refused even though the shared builder permits one: a single
    element such as ``"systemsettings kcm_powerdevilprofilesconfig"`` would let
    a caller smuggle two arguments through a one-element tuple. No allowlisted
    settings path contains a space, so the strict rule costs nothing.
    """
    if type(argv) is not tuple:
        return None
    if not 1 <= len(argv) <= MAX_SETTINGS_ARGV:
        return None
    if any(type(token) is not str or not token for token in argv):
        return None
    if any(" " in token for token in argv):
        return None
    if argv[0] not in ALLOWED_EXECUTABLES:
        return None
    if len(argv) == MAX_SETTINGS_ARGV and not _MODULE_ID.fullmatch(argv[1]):
        return None
    try:
        rebuilt = build_launch_argv(
            argv[0], argv[1:], allowed_executables=ALLOWED_EXECUTABLES
        )
    except (LaunchArgvError, TypeError, ValueError):
        return None
    if rebuilt != argv:
        return None
    return argv


def request_settings_launch(decision) -> SettingsLaunch:
    """Turn one resolver decision into a validated settings launch request.

    The argv is taken from the decision -- not re-derived from a domain and not
    rebuilt from a desktop-file name -- so the thing validated here is exactly
    the thing the resolver emitted.
    """
    if not isinstance(decision, SettingsTarget):
        return _refused(
            REASON_INVALID_DECISION,
            "No settings decision was supplied; nothing was opened.",
        )

    reason = decision.reason if type(decision.reason) is str else ""
    if not reason or decision.status not in _STATUSES:
        return _refused(
            REASON_INVALID_DECISION,
            "This settings decision is malformed; nothing was opened.",
        )

    if decision.status == STATUS_REFUSED:
        # Unknown or malformed row: the resolver launched nothing and neither
        # does this boundary. Nothing is borrowed from the decision but its
        # named reason.
        return _refused(
            reason,
            decision.disclosure or "This row has no settings page; nothing was opened.",
        )

    argv = validate_settings_argv(decision.argv)
    if argv is None:
        return _refused(
            REASON_INVALID_ARGV,
            "This settings target had an invalid launch shape; nothing was opened.",
            module=decision.module,
            provenance=decision.provenance,
        )

    # The validated argv must still agree with the decision it came from.
    if decision.status == STATUS_MODULE and (
        len(argv) != MAX_SETTINGS_ARGV or argv[1] != decision.module
    ):
        return _refused(
            REASON_INVALID_ARGV,
            "This settings target disagreed with its own page; nothing was opened.",
            module=decision.module,
            provenance=decision.provenance,
        )

    return SettingsLaunch(
        domain=decision.domain,
        status=decision.status,
        argv=argv,
        reason=reason,
        disclosure=decision.disclosure,
        module=decision.module,
        desktop_id=decision.desktop_id,
        provenance=decision.provenance,
        claims=FIXED_CLAIMS,
    )


def settings_launch_for_domain(domain, available_modules=None) -> SettingsLaunch:
    """Resolve one row, then validate its argv. Still launches nothing.

    ``available_modules`` is the list the desktop reported once (the ids from
    ``systemsettings --list``); it is passed straight through to the resolver.
    """
    return request_settings_launch(
        resolve_settings_target(domain, available_modules)
    )
