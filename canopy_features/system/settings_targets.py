"""Which KDE settings page a quick-controls or settings row means.

Every row in the quick controls and in the Classic settings panel offers
``Open Settings``. The shell already hands that request to the host-owned GIO
bridge, which starts the control centre; what was missing is the page. Tapping
``Network`` opened the control centre home, so the user had to find Network
again. This module supplies the missing half: a fixed table from the shell's
domain token to the KDE configuration module (KCM) for that domain, plus the
rules for answering when the page is not there.

Provenance
----------

A module name here is not a guess. Each one is the module id reported by the
desktop's own module list, the list the control centre builds from the KCM
plugins it can see::

    systemsettings --list
    kcmshell6 --list          # same list, documented by KDE

The quoted line for each entry is preserved in ``SettingsModule.provenance``
together with the package that ships the plugin, so a reviewer can re-run the
query on the guest and compare. Only the module **id** is matched; the
description after the dash is translated and drifts between Plasma releases,
so it is recorded as observed text and never used as a key.

The table is a snapshot taken at authoring time. Reading the live list means
running a program, which this module never does (see Bounds), so the caller
passes the ids it has already collected once. Nothing here scans
``/usr/lib*/qt6/plugins/plasma/kcms``, globs a directory or reads a desktop
file per row.

Resolution rules
----------------

* Module id present in the caller-supplied list -> the page target:
  ``systemsettings <module>``, the documented way to open one module inside
  the control centre rather than a standalone window.
* Module id absent, or no list supplied at all -> the control centre home,
  with a stable reason code and a user-visible disclosure. Never a fabricated
  module id, and never a silent success: the decision status says
  ``control-centre``, not ``module``. An empty or wholly malformed report is
  treated as "no list" rather than as evidence that the module is absent.
* Domain token not in the table -> refused, nothing launched, reason
  ``unknown-domain``.

A desktop that does not ship, say, ``plasma-nm`` therefore lands on the
control centre home and is told so; it does not get a made-up page name.

Bounds
------

Fixed table, set membership, no filesystem access, no shell, no subprocess, no
network, no clock, no user configuration (no ``kdeglobals``, no
``~/.config``), no Qt import. The only inputs are the domain token, the
already-collected module ids and the table. A fifth domain is one table
entry; there is no per-domain branch anywhere in the resolver.
"""
from __future__ import annotations

import collections.abc
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

__all__ = [
    "ALIASED_DOMAINS",
    "DOMAINS",
    "DOMAIN_TARGETS",
    "MODULE_ID_PATTERN",
    "MODULE_LIST_SOURCE",
    "REASON_INVALID_ENTRY",
    "REASON_INVALID_MODULE_ID",
    "REASON_MODULE_LIST_UNAVAILABLE",
    "REASON_MODULE_NOT_INSTALLED",
    "REASON_MODULE_TARGETED",
    "REASON_UNKNOWN_DOMAIN",
    "SETTINGS_DESKTOP_ID",
    "SETTINGS_PROGRAM",
    "STATUS_CONTROL_CENTRE",
    "STATUS_MODULE",
    "STATUS_REFUSED",
    "SettingsModule",
    "SettingsTarget",
    "resolve_settings_target",
]

#: The control centre program, as named by ``Exec=`` in ``systemsettings.desktop``.
SETTINGS_PROGRAM = "systemsettings"

#: Desktop entry the host-owned GIO bridge resolves before anything is launched.
SETTINGS_DESKTOP_ID = "systemsettings.desktop"

#: Where every module id below was read from (documented KDE query).
MODULE_LIST_SOURCE = "systemsettings --list"

#: A KCM plugin id: lowercase, underscore-separated, one ``kcm_`` prefix.
MODULE_ID_PATTERN = r"^kcm_[a-z0-9_]{1,60}$"
_MODULE_ID = re.compile(MODULE_ID_PATTERN)

STATUS_MODULE = "module"
STATUS_CONTROL_CENTRE = "control-centre"
STATUS_REFUSED = "refused"

REASON_MODULE_TARGETED = "module-targeted"
REASON_MODULE_NOT_INSTALLED = "module-not-installed"
REASON_MODULE_LIST_UNAVAILABLE = "module-list-unavailable"
REASON_UNKNOWN_DOMAIN = "unknown-domain"
REASON_INVALID_MODULE_ID = "invalid-module-id"
REASON_INVALID_ENTRY = "invalid-table-entry"


@dataclass(frozen=True)
class SettingsModule:
    """One row of the fixed table: domain token -> KDE configuration module."""

    domain: str
    title: str
    module: str
    listed_as: str
    package: str
    source: str = MODULE_LIST_SOURCE

    @property
    def provenance(self) -> str:
        """The quoted module-list line this name came from, plus its package."""
        return "%s: %s - %s (%s)" % (
            self.source,
            self.module,
            self.listed_as,
            self.package,
        )


@dataclass(frozen=True)
class SettingsTarget:
    """A resolved decision. Deciding is not launching; the host does that."""

    requested: Optional[str]
    domain: Optional[str]
    title: Optional[str]
    status: str
    module: Optional[str]
    desktop_id: Optional[str]
    argv: Tuple[str, ...]
    reason: str
    disclosure: str
    provenance: Optional[str]

    @property
    def targets_page(self) -> bool:
        """True only when a specific settings page was resolved."""
        return self.status == STATUS_MODULE


#: Canonical shell domain tokens, in row order. ``audio`` is the shell's word
#: for the row the user calls Sound (``QuickControlsOverlay.titleFor``).
DOMAIN_TARGETS: Mapping[str, SettingsModule] = MappingProxyType(
    {
        "network": SettingsModule(
            domain="network",
            title="Network",
            module="kcm_networkmanagement",
            listed_as="Edit network connections",
            package="plasma-nm",
        ),
        "audio": SettingsModule(
            domain="audio",
            title="Sound",
            module="kcm_pulseaudio",
            listed_as="Configure audio devices and volume",
            package="plasma-pa",
        ),
        "power": SettingsModule(
            domain="power",
            title="Power",
            module="kcm_powerdevilprofilesconfig",
            listed_as="Power Management",
            package="powerdevil",
        ),
        "session": SettingsModule(
            domain="session",
            title="Session",
            module="kcm_smserver",
            listed_as="Desktop Session Login and Logout",
            package="plasma-desktop",
        ),
    }
)

#: Accepted synonyms, as data. The shell's token stays authoritative.
ALIASED_DOMAINS: Mapping[str, str] = MappingProxyType({"sound": "audio"})

#: The four canonical tokens, in row order.
DOMAINS: Tuple[str, ...] = tuple(DOMAIN_TARGETS)

_HOME_ARGV: Tuple[str, ...] = (SETTINGS_PROGRAM,)


def _canonical(domain: object,
               registry: Mapping[str, SettingsModule]) -> Optional[str]:
    if not isinstance(domain, str) or not domain or domain != domain.strip():
        return None
    if domain in registry:
        return domain
    alias = ALIASED_DOMAINS.get(domain)
    if alias is not None and alias in registry:
        return alias
    return None


def _reported_modules(available_modules: object) -> Optional[frozenset]:
    """The module ids the desktop reported, filtered to well-formed KCM ids.

    ``None`` means "not supplied / not usable": a single string is not a module
    list (iterating it would yield characters), and a non-iterable is refused
    the same way. Either way the caller gets the home target, never a claim
    that a page exists.
    """
    if available_modules is None or isinstance(available_modules, (str, bytes)):
        return None
    if not isinstance(available_modules, collections.abc.Iterable):
        return None
    try:
        reported = {
            entry
            for entry in available_modules
            if isinstance(entry, str) and _MODULE_ID.match(entry)
        }
    except TypeError:
        return None
    # An empty or wholly malformed report is not evidence that a module is
    # absent; it is evidence that no usable list reached us.
    return frozenset(reported) or None


def _refused(requested: Optional[str], title: Optional[str], reason: str,
             disclosure: str) -> SettingsTarget:
    return SettingsTarget(
        requested=requested,
        domain=None,
        title=title,
        status=STATUS_REFUSED,
        module=None,
        desktop_id=None,
        argv=(),
        reason=reason,
        disclosure=disclosure,
        provenance=None,
    )


def _home(requested: Optional[str], domain: Optional[str], title: Optional[str],
          reason: str, disclosure: str,
          provenance: Optional[str]) -> SettingsTarget:
    return SettingsTarget(
        requested=requested,
        domain=domain,
        title=title,
        status=STATUS_CONTROL_CENTRE,
        module=None,
        desktop_id=SETTINGS_DESKTOP_ID,
        argv=_HOME_ARGV,
        reason=reason,
        disclosure=disclosure,
        provenance=provenance,
    )


def resolve_settings_target(
    domain: object,
    available_modules: object = None,
    *,
    registry: Mapping[str, SettingsModule] = DOMAIN_TARGETS,
) -> SettingsTarget:
    """Resolve one row's ``Open Settings`` into a control-centre target.

    ``available_modules`` is what the desktop reported once (the ids from
    ``systemsettings --list``). It is read, never re-derived here: no scan, no
    shell, no desktop-file lookup per row.

    ``registry`` exists so a table extension is provably data-only: adding a
    domain to a copy of :data:`DOMAIN_TARGETS` resolves it with no code change.
    """
    requested = domain if isinstance(domain, str) else None
    key = _canonical(domain, registry)
    if key is None:
        return _refused(
            requested,
            None,
            REASON_UNKNOWN_DOMAIN,
            "This row has no settings page; nothing was opened.",
        )

    entry = registry.get(key)
    if not isinstance(entry, SettingsModule):
        return _home(
            requested,
            key,
            None,
            REASON_INVALID_ENTRY,
            "This row's settings page is not defined; System Settings opened "
            "at its home page.",
            None,
        )

    title = entry.title
    provenance = entry.provenance
    module = entry.module

    if not isinstance(module, str) or not _MODULE_ID.match(module):
        return _home(
            requested,
            key,
            title,
            REASON_INVALID_MODULE_ID,
            "%s settings could not be resolved; System Settings opened at its "
            "home page." % title,
            provenance,
        )

    reported = _reported_modules(available_modules)
    if reported is None:
        return _home(
            requested,
            key,
            title,
            REASON_MODULE_LIST_UNAVAILABLE,
            "This desktop did not report its settings pages; System Settings "
            "opened at its home page.",
            provenance,
        )

    if module not in reported:
        return _home(
            requested,
            key,
            title,
            REASON_MODULE_NOT_INSTALLED,
            "This desktop does not provide the %s settings page; System "
            "Settings opened at its home page." % title,
            provenance,
        )

    return SettingsTarget(
        requested=requested,
        domain=key,
        title=title,
        status=STATUS_MODULE,
        module=module,
        desktop_id=SETTINGS_DESKTOP_ID,
        argv=(SETTINGS_PROGRAM, module),
        reason=REASON_MODULE_TARGETED,
        disclosure="System Settings opened on the %s page." % title,
        provenance=provenance,
    )
