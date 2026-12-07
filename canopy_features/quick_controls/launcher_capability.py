"""What each Classic launch path can actually carry, per entry, as data.

Two launch paths exist and they are not interchangeable:

``dock-label``
    ``SystemAppLauncher::launch(const QString &dockName)`` -- one exact dock
    label, resolved to a fixed desktop-id list, then
    ``g_app_info_launch(info, nullptr, ...)``. The second argument is the file
    list and it is ``nullptr``, so no argument of any kind can ride along. This
    entry is still exactly that: :data:`EntryCapability.accepts_argv` is
    ``False`` and stays ``False``.

``settings-argv`` / ``settings-home``
    ``SettingsTargetLaunch`` in ``prototype/classic/main.cpp``, published to QML
    as ``canopySettingsTargetLauncher``. ``launchProgram(program, arguments)``
    takes one allowlisted program and at most one KCM module;
    ``launchControlCentre()`` is the same program with zero arguments, kept as
    its own slot so an argument cannot be attached to the home request. Both
    spawn through ``g_spawn_async`` over an explicit NULL-terminated argv
    vector, so the module token is delivered verbatim.

This module publishes that difference per entry instead of as one boolean. A
single ``accepts_argv=False`` for "the launcher" was true while the dock-label
entry was the only entry; after the argv entry landed it described the wrong
thing, and a caller that trusted it would keep routing pages to a path that
drops them.

Every entry names its caller, and every field names the caller that depends on
it, so a later change has to argue with a specific reader rather than with an
abstraction. The facts are constants read from the two source files during
review; nothing here probes, launches, reads a file or imports Qt.

Bounds: no I/O, no subprocess, no ``exec``/``eval``, no clock, no environment.
Pure tables and one lookup.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Tuple

__all__ = [
    "CAPABILITY_FIELDS",
    "DOCK_LABEL_ENTRY",
    "ENTRY_CAPABILITIES",
    "SETTINGS_ARGV_ENTRY",
    "SETTINGS_HOME_ENTRY",
    "EntryCapability",
    "argv_capable_entries",
    "can_carry_module_entries",
    "entry_capability",
    "entry_names",
]

#: The compiled dock-label path. ``SystemAppLauncher.cpp`` is unmodified.
DOCK_LABEL_ENTRY = "dock-label"

#: ``canopySettingsTargetLauncher.launchProgram(program, arguments)``.
SETTINGS_ARGV_ENTRY = "settings-argv"

#: ``canopySettingsTargetLauncher.launchControlCentre()``.
SETTINGS_HOME_ENTRY = "settings-home"


@dataclass(frozen=True)
class EntryCapability:
    """One launch entry's real boundary. Constant, never a probe.

    ``slot`` is the exact host symbol a QML caller reaches, ``caller`` is who
    reaches it today, and ``field_callers`` names, per field, the caller whose
    behaviour depends on that field's value.
    """

    entry: str
    slot: str
    accepts: str
    accepts_argv: bool
    arguments_delivered: bool
    can_carry_module: bool
    caller: str
    field_callers: Mapping[str, str]

    def to_dict(self):
        return {
            "entry": self.entry,
            "slot": self.slot,
            "accepts": self.accepts,
            "accepts_argv": self.accepts_argv,
            "arguments_delivered": self.arguments_delivered,
            "can_carry_module": self.can_carry_module,
            "caller": self.caller,
            "field_callers": dict(self.field_callers),
        }


_DOCK_LABEL = EntryCapability(
    entry=DOCK_LABEL_ENTRY,
    slot='canopySystemLauncher.launch("Settings")',
    accepts="dock-label",
    accepts_argv=False,
    arguments_delivered=False,
    can_carry_module=False,
    caller=(
        "QuickControlsOverlay.qml openSettings(domain) and the dock Settings "
        "tile through SettingsDockLaunchBridge; SettingsPanel.qml no longer "
        "calls this entry"
    ),
    field_callers=MappingProxyType({
        "accepts": (
            "QuickControlsOverlay.qml openSettings(domain) passes a dock "
            "label, never an argv"
        ),
        "accepts_argv": (
            "SettingsPanel.qml settingsTargetState(): a page must not be "
            "routed here, so this False is why the panel needs the argv entry"
        ),
        "arguments_delivered": (
            "app_launcher.settings_launch_for_domain() callers and "
            "SettingsPanel.qml settingsTargetState(): a module cannot ride on "
            "g_app_info_launch's null file list"
        ),
        "can_carry_module": (
            "SettingsPanel.qml settingsTargetState() and "
            "QuickControlsOverlay.qml openSettings(domain): this entry opens "
            "the control centre and drops the resolved page"
        ),
    }),
)

_SETTINGS_ARGV = EntryCapability(
    entry=SETTINGS_ARGV_ENTRY,
    slot="canopySettingsTargetLauncher.launchProgram(program, arguments)",
    accepts="argv",
    accepts_argv=True,
    arguments_delivered=True,
    can_carry_module=True,
    caller=(
        "SettingsPanel.qml openSystemSettings() when the resolver target is a "
        "page; the panel passes the resolver's program and one module"
    ),
    field_callers=MappingProxyType({
        "accepts": (
            "SettingsPanel.qml openSystemSettings(): the page branch calls "
            "this slot and nothing else"
        ),
        "accepts_argv": (
            "SettingsPanel.qml settingsTargetState(): True is what makes a "
            "page target routable at all"
        ),
        "arguments_delivered": (
            "SettingsPanel.qml openSystemSettings(): the module is passed as "
            "the argv element the guard validates"
        ),
        "can_carry_module": (
            "SettingsPanel.qml openSystemSettings(): a page request is only "
            "made because this is True"
        ),
    }),
)

_SETTINGS_HOME = EntryCapability(
    entry=SETTINGS_HOME_ENTRY,
    slot="canopySettingsTargetLauncher.launchControlCentre()",
    accepts="argv",
    accepts_argv=True,
    arguments_delivered=True,
    can_carry_module=False,
    caller=(
        "SettingsPanel.qml openSystemSettings() when the target is the "
        "control centre home or no target was resolved"
    ),
    field_callers=MappingProxyType({
        "accepts": (
            "SettingsPanel.qml openSystemSettings(): the home branch calls "
            "this slot and nothing else"
        ),
        "accepts_argv": (
            "SettingsPanel.qml settingsTargetState(): the home slot is an "
            "argv entry with exactly zero arguments"
        ),
        "arguments_delivered": (
            "main.cpp SettingsTargetLaunch::launchControlCentre(): the empty "
            "argument list is delivered as an empty vector, not dropped"
        ),
        "can_carry_module": (
            "SettingsPanel.qml openSystemSettings(): False by design -- this "
            "slot attaches no argument, so a page never resolves to it"
        ),
    }),
)

#: Every entry, in the order a reviewer should read them.
ENTRY_CAPABILITIES: Mapping[str, EntryCapability] = MappingProxyType({
    DOCK_LABEL_ENTRY: _DOCK_LABEL,
    SETTINGS_ARGV_ENTRY: _SETTINGS_ARGV,
    SETTINGS_HOME_ENTRY: _SETTINGS_HOME,
})

#: The fields every entry publishes. Used by tests so a new field cannot be
#: added without naming the caller that depends on it.
CAPABILITY_FIELDS: Tuple[str, ...] = (
    "accepts",
    "accepts_argv",
    "arguments_delivered",
    "can_carry_module",
)


def entry_names() -> Tuple[str, ...]:
    """Entry names in table order."""
    return tuple(ENTRY_CAPABILITIES)


def entry_capability(entry: str) -> EntryCapability:
    """The named entry, or ``KeyError``. No default, no silent fallback."""
    try:
        return ENTRY_CAPABILITIES[entry]
    except KeyError:
        raise KeyError("unknown launch entry: %r" % (entry,)) from None


def argv_capable_entries() -> Tuple[str, ...]:
    """Entries that accept an argv at all (page and home)."""
    return tuple(name for name, capability in ENTRY_CAPABILITIES.items()
                 if capability.accepts_argv)


def can_carry_module_entries() -> Tuple[str, ...]:
    """Entries that can deliver a module argument."""
    return tuple(name for name, capability in ENTRY_CAPABILITIES.items()
                 if capability.can_carry_module)
