"""Shared, theme-aware icon role registry for both Canopy shells.

One registry answers three questions for Cupertino and Redmond from
caller-declared facts only:

* which of the #1380 application roles have an approved asset in a theme;
* which installed third-party app maps to a role and where its freedesktop
  theme icon resolves; and
* what to show when neither exists (a lazy generic fallback plus a WARN).

Thirty-two roles resolve to committed MODIFIED elementary/icons adaptations for
both shells; the eight former approved PNG masters stay byte-identical but
unreferenced as historical masters. Weather and Maps have **no app-specific
source** in the byte-pinned tree: owner authorization 2026-12-20 maps them to
the closest documented symbolic glyphs (a sun+cloud weather condition and a
map-pin location marker), classified `FALLBACK_NOT_APP_SPECIFIC`. They are
adaptations of third-party symbolic artwork, never app icons and never visually
accepted. No icon, master or protected asset is created, edited or promoted
in this module (aside from mapping committed paths); this is registry/lookup/
mapping/fallback code only.

The freedesktop leg is a *consumer* of ``icon_theme_resolution.resolve_icon``:
the caller supplies an ``IconCatalog`` and installed-app observations, and the
registry walks the declared inheritance chain through that existing resolver.
Nothing here reads ``index.theme``, an XDG path, GIO/GTK, a socket, process,
timer or filesystem; nothing is resolved until it is asked for. The lazy
resolver keeps a bounded cache with explicit invalidation and starts no
service. A decision is a fact about declared inputs, never a claim about
compiled Qt rendering, a native Plasma session or owner visual acceptance.
"""
from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

from canopy_features.launcher.icon_theme_resolution import (
    LOCKED,
    MISSING,
    REJECTED,
    RESOLVED,
    IconCatalog,
    Resolution,
    resolve_icon,
)

SCHEMA_VERSION = 1

THEME_CUPERTINO = "Cupertino"
THEME_REDMOND = "Redmond"
THEMES: Tuple[str, ...] = (THEME_CUPERTINO, THEME_REDMOND)

# Canonical owner list, issue #1380 section A (backlog ART-02). Order matters:
# the first eight in the manifest are the approved assets; the rest are declared
# names only until ART-02 supplies and approves real artwork.
REQUIRED_ROLES: Tuple[str, ...] = (
    "Files", "Browser", "Mail", "Calendar", "Contacts", "Notes", "Photos",
    "Music", "Videos", "Camera", "Paint", "Documents", "Spreadsheets",
    "Presentations", "PDF Viewer", "Calculator", "Settings", "Terminal",
    "System Monitor", "App Hub", "App Launcher", "Clock", "Weather", "Maps",
    "Screenshot", "Archive Manager", "Downloads", "Trash", "Home", "Network",
    "External Drive", "Documents Folder",
)
REQUIRED_ROLE_COUNT = 32

# The eight roles with committed approved assets (approved/manifest.json).
APPROVED_ROLES = frozenset({
    "Browser", "Mail", "Files", "Calendar", "Photos", "Music", "Terminal",
    "Settings",
})

# Thirty-two meaning-matched/fallback icons imported from elementary/icons at
# the byte-pinned commit 809bc78199dfc7a7d73c1d6611d2294276592bf7
# (GPL-3.0-or-later). These are MODIFIED third-party adaptations, NOT approved
# CDX masters and not visually accepted. They supersede the eight approved PNG
# masters for role resolution; those files stay byte-identical on disk as
# unreferenced historical masters. Weather and Maps have no app-specific
# upstream source; owner authorization 2026-12-20 maps them to the closest
# documented symbolic glyphs and classifies them FALLBACK_NOT_APP_SPECIFIC.
# This registry only maps committed paths for both shells.
FALLBACK_NOT_APP_SPECIFIC = "FALLBACK_NOT_APP_SPECIFIC"
FALLBACK_ROLES = frozenset({"Weather", "Maps"})
ELEMENTARY_IMPORTED_ROLES = frozenset({
    "Files", "Browser", "Mail", "Calendar", "Contacts", "Notes", "Photos",
    "Music", "Videos", "Camera", "Paint", "Documents", "Spreadsheets",
    "Presentations", "PDF Viewer", "Calculator", "Settings", "Terminal",
    "System Monitor", "App Hub", "App Launcher", "Clock", "Weather", "Maps",
    "Screenshot", "Archive Manager", "Downloads", "Trash", "Home", "Network",
    "External Drive", "Documents Folder",
})
ELEMENTARY_ICON_ROOT = (
    "prototype/classic/assets/upstream/elementary-icons/MODIFIED-2026-12-18")
FALLBACK_ICON_ROOT = (
    "prototype/classic/assets/upstream/elementary-icons/MODIFIED-2026-12-20")
ELEMENTARY_ICON_ASSETS: Mapping[str, str] = MappingProxyType({
    "Files": ELEMENTARY_ICON_ROOT + "/system-file-manager.svg",
    "Browser": ELEMENTARY_ICON_ROOT + "/applications-internet.svg",
    "Mail": ELEMENTARY_ICON_ROOT + "/mail-inbox.svg",
    "Calendar": ELEMENTARY_ICON_ROOT + "/x-office-calendar.svg",
    "Contacts": ELEMENTARY_ICON_ROOT + "/x-office-address-book.svg",
    "Notes": ELEMENTARY_ICON_ROOT + "/accessories-text-editor.svg",
    "Photos": ELEMENTARY_ICON_ROOT + "/image-x-generic.svg",
    "Music": ELEMENTARY_ICON_ROOT + "/audio-x-generic.svg",
    "Videos": ELEMENTARY_ICON_ROOT + "/video-x-generic.svg",
    "Camera": ELEMENTARY_ICON_ROOT + "/camera-photo.svg",
    "Paint": ELEMENTARY_ICON_ROOT + "/applications-graphics.svg",
    "Documents": ELEMENTARY_ICON_ROOT + "/x-office-document.svg",
    "Spreadsheets": ELEMENTARY_ICON_ROOT + "/x-office-spreadsheet.svg",
    "Presentations": ELEMENTARY_ICON_ROOT + "/x-office-presentation.svg",
    "PDF Viewer": ELEMENTARY_ICON_ROOT + "/application-pdf.svg",
    "Calculator": ELEMENTARY_ICON_ROOT + "/accessories-calculator.svg",
    "Settings": ELEMENTARY_ICON_ROOT + "/preferences-system.svg",
    "Terminal": ELEMENTARY_ICON_ROOT + "/utilities-terminal.svg",
    "System Monitor": ELEMENTARY_ICON_ROOT + "/utilities-system-monitor.svg",
    "App Hub": ELEMENTARY_ICON_ROOT + "/system-software-install.svg",
    "App Launcher": ELEMENTARY_ICON_ROOT + "/application-default-icon.svg",
    "Clock": ELEMENTARY_ICON_ROOT + "/preferences-system-time.svg",
    "Weather": FALLBACK_ICON_ROOT + "/weather-few-clouds-symbolic.svg",
    "Maps": FALLBACK_ICON_ROOT + "/mark-location-symbolic.svg",
    "Screenshot": ELEMENTARY_ICON_ROOT + "/accessories-screenshot-tool.svg",
    "Archive Manager": ELEMENTARY_ICON_ROOT + "/package-x-generic.svg",
    "Downloads": ELEMENTARY_ICON_ROOT + "/folder-download.svg",
    "Trash": ELEMENTARY_ICON_ROOT + "/user-trash.svg",
    "Home": ELEMENTARY_ICON_ROOT + "/user-home.svg",
    "Network": ELEMENTARY_ICON_ROOT + "/preferences-system-network.svg",
    "External Drive": ELEMENTARY_ICON_ROOT + "/drive-removable-media-usb.svg",
    "Documents Folder": ELEMENTARY_ICON_ROOT + "/folder-documents.svg",
})
COVERED_ROLES = APPROVED_ROLES | ELEMENTARY_IMPORTED_ROLES
MISSING_ROLES: Tuple[str, ...] = tuple(
    role for role in REQUIRED_ROLES if role not in COVERED_ROLES)

# Generic bucket for third-party apps that map to no declared role. It is a
# fallback label only, never a fake default launcher or a pinned-app default.
GENERIC_ROLE = "Application"
ROLE_UNIVERSE = frozenset(REQUIRED_ROLES) | {GENERIC_ROLE}

APPROVED = "APPROVED"
THEME_ICON = "THEME_ICON"
GENERIC_FALLBACK = "GENERIC_FALLBACK"
DECISIONS = (APPROVED, THEME_ICON, GENERIC_FALLBACK, REJECTED)

WARN_COVERAGE = "ROLE_COVERAGE_SHORTFALL"
WARN_ASSET_MISSING = "ROLE_ASSET_MISSING"
WARN_NO_ICON = "NO_THEME_ICON"
WARN_NOT_INSTALLED = "APP_NOT_INSTALLED"
WARNING_CODES = (WARN_COVERAGE, WARN_ASSET_MISSING, WARN_NO_ICON,
                 WARN_NOT_INSTALLED)

DEFAULT_ICON_THEME = "hicolor"

MAX_ROLE_CHARS = 64
MAX_APP_ID_CHARS = 128
MAX_TITLE_CHARS = 128
MAX_PATH_BYTES = 1024
MAX_DETAIL_CHARS = 256
MAX_APPS = 512
MAX_CACHE = 128
MAX_WARNINGS = 128

ROLE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9 ]{0,63}\Z")
APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")

# Declared app-id stem -> real role. A token match is a mapping declaration,
# not evidence that the app is installed or that an asset exists.
DEFAULT_ROLE_HINTS = MappingProxyType({
    "firefox": "Browser",
    "chromium": "Browser",
    "google-chrome": "Browser",
    "thunderbird": "Mail",
    "nautilus": "Files",
    "dolphin": "Files",
    "caja": "Files",
    "gnome-calendar": "Calendar",
    "gnome-contacts": "Contacts",
    "gnome-todo": "Notes",
    "totem": "Videos",
    "rhythmbox": "Music",
    "gimp": "Paint",
    "libreoffice-writer": "Documents",
    "libreoffice-calc": "Spreadsheets",
    "libreoffice-impress": "Presentations",
    "evince": "PDF Viewer",
    "atril": "PDF Viewer",
    "gnome-calculator": "Calculator",
    "gnome-system-monitor": "System Monitor",
    "gnome-clocks": "Clock",
    "gnome-weather": "Weather",
    "gnome-maps": "Maps",
    "gnome-screenshot": "Screenshot",
    "file-roller": "Archive Manager",
})


class IconRoleError(ValueError):
    """Malformed declaration or unsafe input (fail closed)."""


def _text(value: object, what: str, limit: int) -> str:
    if type(value) is not str or not value or len(value) > limit:
        raise IconRoleError(what + " must be a bounded non-empty string")
    if any(ord(char) < 0x20 or ord(char) == 0x7f for char in value):
        raise IconRoleError(what + " contains a control character")
    return value


def _role(value: object) -> str:
    if (type(value) is not str or not ROLE_NAME.fullmatch(value)
            or value != value.strip() or "  " in value
            or value not in ROLE_UNIVERSE):
        raise IconRoleError("unknown or unsafe role name")
    return value


def _required_role(value: object) -> str:
    role = _role(value)
    if role not in REQUIRED_ROLES:
        raise IconRoleError("role is not one of the 32 required roles")
    return role


def _theme(value: object) -> str:
    if value not in THEMES:
        raise IconRoleError("theme must be Cupertino or Redmond")
    return value


def _rel_path(value: object) -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        raise IconRoleError("asset path must be a safe relative POSIX path")
    if value.startswith("/") or len(value.encode("utf-8")) > MAX_PATH_BYTES:
        raise IconRoleError("asset path must be relative and bounded")
    parts = value.split("/")
    if not all(PART.fullmatch(part) for part in parts):
        raise IconRoleError("asset path has an unsafe component")
    return value


def _any_path(value: object) -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        raise IconRoleError("resolved path must be a safe string")
    if len(value.encode("utf-8")) > MAX_PATH_BYTES:
        raise IconRoleError("resolved path exceeds the byte bound")
    if ".." in value.split("/"):
        raise IconRoleError("resolved path must not traverse")
    return value


def _icon_theme(value: object) -> str:
    if type(value) is not str or not PART.fullmatch(value):
        raise IconRoleError("icon theme must be one safe theme name")
    return value


@dataclass(frozen=True)
class ApprovedAsset:
    """An approved role and its committed relative asset path."""

    role: str
    path: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "role", _required_role(self.role))
        object.__setattr__(self, "path", _rel_path(self.path))
        if self.role not in APPROVED_ROLES:
            raise IconRoleError("approved asset role is not in the manifest")


@dataclass(frozen=True)
class InstalledApp:
    """A host-supplied observation of one installed desktop application."""

    app_id: str
    title: str
    icon: Optional[str] = None
    role_hint: Optional[str] = None

    def __post_init__(self) -> None:
        if type(self.app_id) is not str or not APP_ID.fullmatch(self.app_id):
            raise IconRoleError("app_id must be one safe desktop id")
        object.__setattr__(self, "title", _text(self.title, "title", MAX_TITLE_CHARS))
        if self.icon is not None:
            object.__setattr__(
                self, "icon", _text(self.icon, "icon value", MAX_TITLE_CHARS))
        if self.role_hint is not None:
            object.__setattr__(self, "role_hint", _required_role(self.role_hint))


@dataclass(frozen=True)
class Coverage:
    """Per-theme coverage of the 32 declared roles."""

    theme: str
    approved: int
    required: int
    missing: Tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "theme", _theme(self.theme))
        if type(self.missing) is not tuple or len(self.missing) > REQUIRED_ROLE_COUNT:
            raise IconRoleError("coverage missing list is malformed")


@dataclass(frozen=True)
class Warning:
    """A structured advisory. Never an exception or a hard CI failure."""

    code: str
    theme: str
    detail: str

    def __post_init__(self) -> None:
        if self.code not in WARNING_CODES:
            raise IconRoleError("unknown warning code")
        object.__setattr__(self, "theme", _theme(self.theme))
        object.__setattr__(
            self, "detail", _text(self.detail, "warning detail", MAX_DETAIL_CHARS))


@dataclass(frozen=True)
class RoleDecision:
    """One bounded icon decision for a role or an installed application."""

    status: str
    role: str
    theme: str
    icon_value: str
    path: Optional[str] = None
    reason: str = ""
    warning: Optional[Warning] = None

    def __post_init__(self) -> None:
        if self.status not in DECISIONS:
            raise IconRoleError("unknown decision status")
        object.__setattr__(self, "role", _role(self.role))
        object.__setattr__(self, "theme", _theme(self.theme))
        object.__setattr__(
            self, "icon_value", _text(self.icon_value, "icon value", MAX_TITLE_CHARS))
        if self.path is not None:
            object.__setattr__(self, "path", _any_path(self.path))
        if self.status in (APPROVED, THEME_ICON) and self.path is None:
            raise IconRoleError(self.status + " decision requires a path")
        if self.status in (GENERIC_FALLBACK, REJECTED) and self.path is not None:
            raise IconRoleError(self.status + " decision must not carry a path")
        if self.reason:
            object.__setattr__(
                self, "reason", _text(self.reason, "reason", MAX_DETAIL_CHARS))
        if self.warning is not None and not isinstance(self.warning, Warning):
            raise IconRoleError("warning must be a Warning or None")

    @property
    def usable(self) -> bool:
        """True only when a concrete icon path is available to display."""
        return self.path is not None


def map_installed_app(app: object) -> Optional[str]:
    """Return the declared role for one installed app, or None.

    An explicit trusted ``role_hint`` wins; otherwise the desktop-id stem is
    matched against ``DEFAULT_ROLE_HINTS`` by exact token or hyphen/dot prefix,
    so ``firefox.desktop`` maps to Browser but ``firefox-beta.desktop`` does
    not inherit an unrelated app's role.
    """
    if not isinstance(app, InstalledApp):
        raise IconRoleError("app must be an InstalledApp")
    if app.role_hint is not None:
        return app.role_hint
    stem = app.app_id[:-8] if app.app_id.endswith(".desktop") else app.app_id
    key = stem.lower()
    for token, role in DEFAULT_ROLE_HINTS.items():
        if key == token or key.startswith(token + "-") or key.startswith(token + "."):
            return role
    return None


def map_apps(apps: object) -> Mapping:
    """Map a bounded set of installed apps to their declared roles."""
    if type(apps) not in (tuple, list) or len(apps) > MAX_APPS:
        raise IconRoleError("apps must be a bounded tuple or list")
    result = {}
    for app in apps:
        if not isinstance(app, InstalledApp):
            raise IconRoleError("apps must contain InstalledApp records")
        role = map_installed_app(app)
        if role is not None:
            result[app.app_id] = role
    return MappingProxyType(result)


@dataclass(frozen=True)
class IconRoleRegistry:
    """One shared registry carrying both shells' declared facts.

    ``approved_by_theme`` maps each shell theme to its role -> relative asset
    path table; at this base both tables carry the same 32 elementary adaptive
    assets (30 meaning-matched plus 2 documented symbolic fallbacks; shared
    assets where suitable, issue #1380 section A).
    ``icon_theme_by_theme`` maps each shell theme to the freedesktop icon theme
    name used as the start of the third-party lookup chain.
    """

    approved_by_theme: Mapping[str, Mapping[str, str]]
    icon_theme_by_theme: Mapping[str, str]
    catalog: IconCatalog

    def __post_init__(self) -> None:
        if not isinstance(self.approved_by_theme, Mapping):
            raise IconRoleError("approved_by_theme must be a mapping")
        if set(self.approved_by_theme) != set(THEMES):
            raise IconRoleError("registry must declare both themes")
        approved = {}
        for theme in THEMES:
            table = self.approved_by_theme[theme]
            if not isinstance(table, Mapping):
                raise IconRoleError("per-theme approved table must be a mapping")
            entries = {}
            for role, path in table.items():
                checked = _required_role(role)
                if checked not in COVERED_ROLES:
                    raise IconRoleError("approved table may only name covered roles")
                entries[checked] = _rel_path(path)
            approved[theme] = MappingProxyType(entries)
        object.__setattr__(self, "approved_by_theme", MappingProxyType(approved))

        if not isinstance(self.icon_theme_by_theme, Mapping):
            raise IconRoleError("icon_theme_by_theme must be a mapping")
        if set(self.icon_theme_by_theme) != set(THEMES):
            raise IconRoleError("each theme needs one freedesktop icon theme")
        icon_themes = {}
        for theme in THEMES:
            icon_themes[theme] = _icon_theme(self.icon_theme_by_theme[theme])
        object.__setattr__(
            self, "icon_theme_by_theme", MappingProxyType(icon_themes))

        if not isinstance(self.catalog, IconCatalog):
            raise IconRoleError("catalog must be an IconCatalog")

    def themes(self) -> Tuple[str, ...]:
        return THEMES

    def roles(self, theme: object = None) -> Tuple[str, ...]:
        if theme is not None:
            _theme(theme)
        return REQUIRED_ROLES

    def asset(self, theme: object, role: object) -> Optional[str]:
        checked_theme = _theme(theme)
        checked_role = _required_role(role)
        return self.approved_by_theme[checked_theme].get(checked_role)

    def coverage(self, theme: object) -> Coverage:
        checked = _theme(theme)
        table = self.approved_by_theme[checked]
        missing = tuple(role for role in REQUIRED_ROLES if role not in table)
        return Coverage(checked, len(REQUIRED_ROLES) - len(missing),
                        REQUIRED_ROLE_COUNT, missing)

    def warnings(self, theme: object) -> Tuple[Warning, ...]:
        """Static per-theme coverage WARN; missing assets do not raise."""
        checked = _theme(theme)
        report = self.coverage(checked)
        if not report.missing:
            return ()
        return (Warning(
            WARN_COVERAGE, checked,
            "%d of %d roles present; %d missing (ART-02 owns assets)"
            % (report.approved, report.required, len(report.missing))),)

    def resolve_role(self, theme: object, role: object) -> RoleDecision:
        """Resolve one declared role to its approved asset or a WARN fallback."""
        checked_theme = _theme(theme)
        checked_role = _required_role(role)
        path = self.approved_by_theme[checked_theme].get(checked_role)
        if path is not None:
            reason = (FALLBACK_NOT_APP_SPECIFIC + " documented symbolic fallback"
                      if checked_role in FALLBACK_ROLES
                      else "approved asset retained")
            return RoleDecision(
                APPROVED, checked_role, checked_theme, checked_role, path=path,
                reason=reason)
        return RoleDecision(
            GENERIC_FALLBACK, checked_role, checked_theme, checked_role,
            reason="no approved asset; lazy generic fallback",
            warning=Warning(WARN_ASSET_MISSING, checked_theme,
                            checked_role + " has no approved asset at this base"))

    def resolve_app(self, theme: object, app: object) -> RoleDecision:
        """Resolve an installed app: locked approved role, theme icon, fallback."""
        checked_theme = _theme(theme)
        if not isinstance(app, InstalledApp):
            raise IconRoleError("app must be an InstalledApp")
        role = map_installed_app(app) or GENERIC_ROLE
        value = app.icon or app.app_id

        if role != GENERIC_ROLE and role not in FALLBACK_ROLES:
            # Meaning-matched committed assets are locked. A documented
            # FALLBACK_NOT_APP_SPECIFIC asset is not an app match, so a genuine
            # observed theme icon is allowed to win over it.
            path = self.approved_by_theme[checked_theme].get(role)
            if path is not None:
                return RoleDecision(
                    APPROVED, role, checked_theme, value, path=path,
                    reason="role locked to approved asset")

        if app.icon is None:
            return RoleDecision(
                GENERIC_FALLBACK, role, checked_theme, value,
                reason="no Icon value; lazy generic fallback",
                warning=Warning(WARN_NO_ICON, checked_theme,
                                app.app_id + " declares no Icon value"))

        found: Resolution = resolve_icon(
            self.catalog, app.icon, self.icon_theme_by_theme[checked_theme])
        if found.status in (RESOLVED, LOCKED):
            return RoleDecision(
                THEME_ICON, role, checked_theme, app.icon, path=found.path,
                reason="freedesktop theme lookup resolved")
        if found.status == REJECTED:
            return RoleDecision(
                REJECTED, role, checked_theme, app.icon, reason=found.reason)
        if found.status != MISSING:
            raise IconRoleError("unexpected freedesktop resolution status")
        return RoleDecision(
            GENERIC_FALLBACK, role, checked_theme, app.icon,
            reason="icon missing; lazy generic fallback",
            warning=Warning(WARN_NO_ICON, checked_theme,
                            app.icon + " not found in the declared theme chain"))


def shared_registry(
    approved_assets: object,
    catalog: object,
    icon_theme: object = DEFAULT_ICON_THEME,
) -> IconRoleRegistry:
    """Build one registry with the same approved assets for both themes."""
    if not isinstance(approved_assets, Mapping):
        raise IconRoleError("approved_assets must be a mapping of role to path")
    cleaned = {}
    for role, path in approved_assets.items():
        checked = _required_role(role)
        if checked not in APPROVED_ROLES:
            raise IconRoleError("approved_assets may only name the eight roles")
        cleaned[checked] = _rel_path(path)
    for role, path in ELEMENTARY_ICON_ASSETS.items():
        checked = _required_role(role)
        if checked not in ELEMENTARY_IMPORTED_ROLES:
            raise IconRoleError("elementary import names an unverified role")
        cleaned[checked] = _rel_path(path)
    name = _icon_theme(icon_theme)
    return IconRoleRegistry(
        {theme: dict(cleaned) for theme in THEMES},
        {theme: name for theme in THEMES},
        catalog,
    )


@dataclass(frozen=True)
class LazyIconResolver:
    """Bounded, lazy cache over one theme of a shared registry.

    Apps are indexed on the first ``resolve`` call, not at construction. Each
    app is resolved at most once until invalidated; the cache is FIFO-bounded
    and every miss/fallback is a WARN-bearing decision, never a hard failure.
    No timer, thread, socket, process, filesystem read or background service.
    """

    registry: IconRoleRegistry
    theme: str = THEME_CUPERTINO
    apps: Tuple[InstalledApp, ...] = ()
    capacity: int = MAX_CACHE

    _cache: OrderedDict = field(
        init=False, repr=False, compare=False, default_factory=OrderedDict)
    _index: Optional[Mapping] = field(
        init=False, repr=False, compare=False, default=None)
    _mapped: Optional[Mapping] = field(
        init=False, repr=False, compare=False, default=None)
    _hits: int = field(init=False, repr=False, compare=False, default=0)
    _misses: int = field(init=False, repr=False, compare=False, default=0)
    _warnings: list = field(
        init=False, repr=False, compare=False, default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.registry, IconRoleRegistry):
            raise IconRoleError("registry must be an IconRoleRegistry")
        object.__setattr__(self, "theme", _theme(self.theme))
        if type(self.capacity) is not int or not 1 <= self.capacity <= MAX_CACHE:
            raise IconRoleError("capacity outside the bound")
        if type(self.apps) not in (tuple, list) or len(self.apps) > MAX_APPS:
            raise IconRoleError("apps must be a bounded tuple or list")
        seen = set()
        for app in self.apps:
            if not isinstance(app, InstalledApp):
                raise IconRoleError("apps must contain InstalledApp records")
            if app.app_id in seen:
                raise IconRoleError("duplicate installed app_id")
            seen.add(app.app_id)
        object.__setattr__(self, "apps", tuple(self.apps))

    def _lazy_index(self) -> None:
        if self._index is None:
            object.__setattr__(
                self, "_index", MappingProxyType({a.app_id: a for a in self.apps}))
            object.__setattr__(self, "_mapped", map_apps(self.apps))

    def resolve(self, app_id: object) -> RoleDecision:
        """Return the cached decision, resolving once on first request."""
        if type(app_id) is not str or not APP_ID.fullmatch(app_id):
            raise IconRoleError("app_id must be one safe desktop id")
        self._lazy_index()
        if app_id in self._cache:
            object.__setattr__(self, "_hits", self._hits + 1)
            self._cache.move_to_end(app_id)
            return self._cache[app_id]
        object.__setattr__(self, "_misses", self._misses + 1)
        app = self._index.get(app_id)
        if app is None:
            decision = RoleDecision(
                GENERIC_FALLBACK, GENERIC_ROLE, self.theme, app_id,
                reason="unknown app; lazy generic fallback",
                warning=Warning(WARN_NOT_INSTALLED, self.theme,
                                app_id + " is not in the declared installed set"))
        else:
            decision = self.registry.resolve_app(self.theme, app)
        self._cache[app_id] = decision
        if len(self._cache) > self.capacity:
            self._cache.popitem(last=False)
        if decision.warning is not None and len(self._warnings) < MAX_WARNINGS:
            self._warnings.append((app_id, decision.warning))
        return decision

    def invalidate(self, app_id: object = None) -> None:
        """Explicitly drop one cached decision or the whole cache."""
        if app_id is None:
            self._cache.clear()
            object.__setattr__(self, "_warnings", [])
            return
        if type(app_id) is not str or not APP_ID.fullmatch(app_id):
            raise IconRoleError("app_id must be one safe desktop id")
        self._cache.pop(app_id, None)
        object.__setattr__(
            self, "_warnings",
            [(owner, warning) for owner, warning in self._warnings
             if owner != app_id])

    def stats(self) -> Tuple[int, int, int]:
        """Return (cache_size, hits, misses) measured from real calls."""
        return (len(self._cache), self._hits, self._misses)

    def warnings(self) -> Tuple[Warning, ...]:
        """WARNs accumulated from actual resolutions, in call order."""
        return tuple(warning for _, warning in self._warnings)

    def roles_for_apps(self) -> Mapping:
        """Declared role mapping, built only when a caller asks for it."""
        self._lazy_index()
        return self._mapped
