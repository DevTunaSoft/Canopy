"""Bounded runtime reader for Redmond installed-application role resolution.

This is the runtime half of the shared icon role registry: it reads a
caller-declared freedesktop tree (XDG ``applications/*.desktop`` and
``icons/<theme>/index.theme`` plus the icon files that index declares), builds
an ``IconCatalog`` from those real files and asks the existing registry to
resolve each of the 32 canonical roles. No approved icon is created, copied or
promoted here; approved assets stay caller-declared (the committed manifest).

Every input is bounded and validated before use: roots must be absolute, no
traversal component, no symlink is followed, no directory walk is recursive,
and entry/icon/file counts and byte sizes are capped. The module performs no
process launch, GIO call, network access, timer, background service, launch of
an application or window management. GIO observations are supplied by the
caller as a callable port, so a deterministic offline fixture can exercise the
same seam a native host would feed; nothing here claims a compiled or native
Plasma outcome.
"""
from __future__ import annotations

import ntpath
import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from canopy_features.apps.icon_role_registry import (
    APPROVED,
    FALLBACK_ROLES,
    GENERIC_FALLBACK,
    REJECTED,
    REQUIRED_ROLES,
    THEME_ICON,
    THEME_REDMOND,
    WARN_ASSET_MISSING,
    WARN_NO_ICON,
    IconRoleRegistry,
    InstalledApp,
    map_installed_app,
    shared_registry,
)
from canopy_features.launcher.desktop_entry_parser import (
    DesktopEntryError,
    parse as parse_desktop_entry,
)
from canopy_features.launcher.icon_theme_resolution import (
    DEFAULT_THEME,
    PART,
    SUPPORTED_EXTENSIONS,
    IconCatalog,
    IconThemeError,
    ThemeIndex,
    resolve_icon,
)

MAX_DATA_ROOTS = 8
MAX_DESKTOP_ENTRIES = 512
MAX_GIO_APPS = 512
MAX_DESKTOP_BYTES = 64 * 1024
MAX_THEME_ENTRIES = 32
MAX_ICON_FILES = 2048
MAX_PATH_CHARS = 512
MAX_NAME_CHARS = 128

APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

SOURCE_APPROVED = "approved_asset"
SOURCE_THEME = "theme_icon"
SOURCE_FALLBACK = "fallback"
SOURCE_REJECTED = "rejected"
SOURCES = (SOURCE_APPROVED, SOURCE_THEME, SOURCE_FALLBACK, SOURCE_REJECTED)
SOURCE_XDG = "xdg"
SOURCE_GIO = "gio"

NO_NATIVE_CLAIM = "no_native_or_visual_claim"
NO_LAUNCH = "no_process_launch"
NO_SYMLINK = "no_symlink_follow"
NO_RECURSION = "no_recursive_walk"
NO_SERVICE = "no_background_service"
CLAIMS = (NO_NATIVE_CLAIM, NO_LAUNCH, NO_SYMLINK, NO_RECURSION, NO_SERVICE)


class RoleReaderError(ValueError):
    """An unsafe, unbounded or malformed runtime declaration (fail closed)."""


@dataclass(frozen=True)
class GioApp:
    """One caller-supplied GIO observation of an installed application."""

    desktop_id: str
    name: str
    icon: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "desktop_id", _app_id(self.desktop_id))
        object.__setattr__(self, "name", _name(self.name))
        if type(self.icon) is not str or len(self.icon) > MAX_NAME_CHARS:
            raise RoleReaderError("gio icon must be a bounded string")
        if CONTROL.search(self.icon):
            raise RoleReaderError("gio icon contains a control character")


@dataclass(frozen=True)
class ObservedApp:
    """One deduplicated installed app with its provenance."""

    app_id: str
    name: str
    icon: str
    sources: Tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.sources or any(
                source not in (SOURCE_XDG, SOURCE_GIO)
                for source in self.sources):
            raise RoleReaderError("unknown app provenance")

    def as_installed_app(self) -> InstalledApp:
        return InstalledApp(self.app_id, self.name, self.icon or None)


@dataclass(frozen=True)
class RoleResolution:
    """One bounded decision for a canonical role, with honest provenance."""

    role: str
    status: str
    source: str
    sources: Tuple[str, ...] = ()
    app_id: str = ""
    icon: str = ""
    path: Optional[str] = None
    warning: Optional[str] = None

    def __post_init__(self) -> None:
        if self.role not in REQUIRED_ROLES:
            raise RoleReaderError("decision role is not canonical")
        if self.status not in (APPROVED, THEME_ICON, GENERIC_FALLBACK, REJECTED):
            raise RoleReaderError("unknown decision status")
        if self.source not in SOURCES:
            raise RoleReaderError("unknown decision source")
        object.__setattr__(self, "sources", tuple(self.sources))
        if self.status in (APPROVED, THEME_ICON) and self.path is None:
            raise RoleReaderError("usable decision requires a path")
        if self.status in (GENERIC_FALLBACK, REJECTED) and self.path is not None:
            raise RoleReaderError("unusable decision must not carry a path")


@dataclass(frozen=True)
class RuntimeRoleSnapshot:
    """Immutable 32-role snapshot; diagnostics never echo a host path."""

    theme: str
    icon_theme: str
    roles: Mapping[str, RoleResolution]
    observed_apps: int
    skipped_entries: int
    warnings: Tuple[str, ...]

    def counts(self) -> Mapping[str, int]:
        result = {status: 0 for status in
                  (APPROVED, THEME_ICON, GENERIC_FALLBACK, REJECTED)}
        for decision in self.roles.values():
            result[decision.status] += 1
        return result

    def to_dict(self):
        return {
            "theme": self.theme,
            "icon_theme": self.icon_theme,
            "roles": tuple(self.roles),
            "counts": dict(self.counts()),
            "observed_apps": self.observed_apps,
            "skipped_entries": self.skipped_entries,
            "warnings": list(self.warnings),
            "claims": list(CLAIMS),
        }


def _app_id(value: object) -> str:
    if type(value) is not str or not APP_ID.fullmatch(value):
        raise RoleReaderError("desktop id must be one safe token")
    return value


def _name(value: object) -> str:
    if type(value) is not str or not value or len(value) > MAX_NAME_CHARS:
        raise RoleReaderError("name must be a bounded non-empty string")
    if CONTROL.search(value):
        raise RoleReaderError("name contains a control character")
    return value


def _root(value: object) -> str:
    if type(value) is not str or not value or len(value) > MAX_PATH_CHARS:
        raise RoleReaderError("data root must be a bounded non-empty string")
    if "\x00" in value or CONTROL.search(value):
        raise RoleReaderError("data root contains a control character")
    if not (posixpath.isabs(value) or ntpath.isabs(value)):
        raise RoleReaderError("data root must be absolute")
    if ".." in value.replace("\\", "/").split("/"):
        raise RoleReaderError("data root must not traverse")
    return value


def _files(directory: Path):
    """Yield sorted non-symlink files directly inside *directory*."""
    try:
        children = sorted(directory.iterdir(), key=lambda item: item.name)
    except OSError:
        return ()
    result = []
    for child in children:
        try:
            if child.is_symlink() or not child.is_file():
                continue
        except OSError:
            continue
        result.append(child)
    return tuple(result)


def _read_desktop_apps(roots):
    observed = {}
    skipped = 0
    for root in roots:
        for path in _files(Path(root) / "applications"):
            if path.suffix != ".desktop":
                continue
            app_id = path.name
            try:
                app_id = _app_id(app_id)
                data = path.read_bytes()
                if len(data) > MAX_DESKTOP_BYTES:
                    skipped += 1
                    continue
                entry = parse_desktop_entry(data)
                if (entry.type != "Application" or entry.no_display
                        or entry.hidden):
                    skipped += 1
                    continue
                name = _name(entry.name)
                icon = entry.icon
                if CONTROL.search(icon) or len(icon) > MAX_NAME_CHARS:
                    skipped += 1
                    continue
                if app_id in observed:
                    skipped += 1
                    continue
                observed[app_id] = ObservedApp(
                    app_id, name, icon, (SOURCE_XDG,))
            except (OSError, DesktopEntryError, RoleReaderError):
                skipped += 1
                continue
            if len(observed) > MAX_DESKTOP_ENTRIES:
                raise RoleReaderError("too many desktop entries")
    return observed, skipped


def _observe_gio(observer) -> dict:
    """Consume one bounded GIO observation batch from the caller's port."""
    if observer is None:
        return {}
    if not callable(observer):
        raise RoleReaderError("gio_observer must be callable")
    try:
        records = observer()
    except Exception:
        # Never echo a caller/provider exception's text into diagnostics.
        raise RoleReaderError("gio observation failed") from None
    if type(records) not in (tuple, list) or len(records) > MAX_GIO_APPS:
        raise RoleReaderError("gio observations must be a bounded sequence")
    result = {}
    for record in records:
        if not isinstance(record, GioApp):
            raise RoleReaderError("gio observations must be GioApp records")
        app_id = record.desktop_id
        result[app_id] = ObservedApp(
            app_id, record.name, record.icon, (SOURCE_GIO,))
    return result


def _merge_gio(observed, gio_apps):
    for app_id, gio in gio_apps.items():
        previous = observed.get(app_id)
        if previous is None:
            observed[app_id] = gio
            continue
        sources = previous.sources
        if SOURCE_GIO not in sources:
            sources = sources + (SOURCE_GIO,)
        observed[app_id] = ObservedApp(
            app_id, previous.name, previous.icon or gio.icon, sources)
    if len(observed) > MAX_DESKTOP_ENTRIES:
        raise RoleReaderError("too many installed applications")
    return observed


def _index_list(value: str) -> Tuple[str, ...]:
    """freedesktop lists use commas; accept semicolons as a tolerant alias."""
    return tuple(item.strip() for item in re.split(r"[,;]", value)
                 if item.strip())


def _split_dirs(value: str) -> Tuple[str, ...]:
    """Split XDG_DATA_DIRS on ':' without cutting a Windows drive prefix."""
    parts = []
    current = ""
    start = 0
    for index, char in enumerate(value):
        if char == ":":
            if index == start + 1 and len(current) == 1 and current.isalpha():
                current += ":"
                continue
            if current:
                parts.append(current)
            current = ""
            start = index + 1
        else:
            current += char
    if current:
        parts.append(current)
    return tuple(parts)


def _read_index(root: str, theme: str) -> Optional[ThemeIndex]:
    path = Path(root) / "icons" / theme / "index.theme"
    try:
        if path.is_symlink() or not path.is_file():
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) > MAX_DESKTOP_BYTES:
        raise RoleReaderError("index.theme exceeds its size bound")
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise RoleReaderError("malformed icon theme index") from exc
    values = {}
    for line in text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip().lower()] = value.strip()
    try:
        return ThemeIndex(
            theme,
            inherits=_index_list(values.get("inherits", "")),
            directories=_index_list(values.get("directories", "")),
        )
    except (IconThemeError, UnicodeDecodeError) as exc:
        raise RoleReaderError("malformed icon theme index") from exc


def _build_catalog(roots, theme: str) -> IconCatalog:
    themes = {}
    queue = [theme]
    while queue:
        name = queue.pop(0)
        if name in themes or not PART.fullmatch(name):
            continue
        record = None
        for root in roots:
            record = _read_index(root, name)
            if record is not None:
                break
        if record is None:
            continue
        themes[record.name] = record
        queue.extend(record.inherits)
        if len(themes) > MAX_THEME_ENTRIES:
            raise RoleReaderError("too many icon themes")
    catalog_themes = tuple(themes.values())
    if not catalog_themes:
        return IconCatalog((), ())
    probe = resolve_icon(
        IconCatalog(catalog_themes, ()), "probe", catalog_themes[0].name)
    if probe.status == REJECTED:
        raise RoleReaderError("icon theme inheritance is unsafe")
    chain = probe.searched or (DEFAULT_THEME,)
    files = []
    for theme_name in chain:
        record = themes.get(theme_name)
        if record is None:
            continue
        for root in roots:
            base = Path(root) / "icons" / theme_name
            for directory in ("",) + record.directories:
                target = base / directory if directory else base
                for path in _files(target):
                    if path.suffix not in SUPPORTED_EXTENSIONS:
                        continue
                    relative = "/".join(
                        [theme_name]
                        + ([directory] if directory else [])
                        + [path.name])
                    if not all(PART.fullmatch(part)
                               for part in relative.split("/")):
                        continue
                    if relative not in files:
                        files.append(relative)
                    if len(files) > MAX_ICON_FILES:
                        raise RoleReaderError("too many icon files")
    return IconCatalog(catalog_themes, tuple(sorted(files)))


def _decide(registry: IconRoleRegistry, theme: str, role: str, by_role) -> RoleResolution:
    static = registry.resolve_role(theme, role)
    # A meaning-matched committed asset is locked. A FALLBACK_NOT_APP_SPECIFIC
    # asset is not an app match, so a genuine observed app icon still wins;
    # that is the only runtime path the former missing Weather/Maps roles had.
    if static.status == APPROVED and role not in FALLBACK_ROLES:
        return RoleResolution(
            role, APPROVED, SOURCE_APPROVED, icon=role, path=static.path)
    rejected = None
    for observed in by_role.get(role, ()):
        app = observed.as_installed_app()
        decision = registry.resolve_app(theme, app)
        if decision.status == THEME_ICON:
            return RoleResolution(
                role, THEME_ICON, SOURCE_THEME, sources=observed.sources,
                app_id=app.app_id, icon=app.icon or "", path=decision.path)
        if decision.status == REJECTED and rejected is None:
            rejected = decision
    if rejected is not None:
        return RoleResolution(
            role, REJECTED, SOURCE_REJECTED,
            warning=WARN_NO_ICON)
    if static.status == APPROVED:
        # Documented generic fallback: no genuine app icon was observed.
        return RoleResolution(
            role, APPROVED, SOURCE_APPROVED, icon=role, path=static.path)
    warning = WARN_ASSET_MISSING if not by_role.get(role) else WARN_NO_ICON
    return RoleResolution(
        role, GENERIC_FALLBACK, SOURCE_FALLBACK, warning=warning)


class RedmondRoleReader:
    """One-shot, bounded reader over caller-declared freedesktop roots."""

    def __init__(self, data_roots, approved_assets, theme=THEME_REDMOND,
                 icon_theme=DEFAULT_THEME, gio_observer=None):
        if type(data_roots) not in (tuple, list) or not data_roots:
            raise RoleReaderError("at least one data root is required")
        if len(data_roots) > MAX_DATA_ROOTS:
            raise RoleReaderError("too many data roots")
        if not isinstance(approved_assets, Mapping):
            raise RoleReaderError("approved_assets must be a mapping")
        self.data_roots = tuple(_root(item) for item in data_roots)
        self.approved_assets = dict(approved_assets)
        self.theme = theme
        self.icon_theme = icon_theme
        self.gio_observer = gio_observer

    @classmethod
    def from_environ(cls, env, **kwargs) -> "RedmondRoleReader":
        """Bind XDG data roots from a caller-supplied environment mapping."""
        if not isinstance(env, Mapping):
            raise RoleReaderError("environment must be a mapping")
        roots = []
        home = env.get("XDG_DATA_HOME")
        if home:
            roots.append(home)
        configured = env.get("XDG_DATA_DIRS")
        if configured:
            if type(configured) is str:
                roots.extend(_split_dirs(configured))
            elif type(configured) in (tuple, list):
                roots.extend(configured)
            else:
                raise RoleReaderError("XDG_DATA_DIRS must be a bounded string")
        if not roots:
            raise RoleReaderError("no XDG data roots were declared")
        return cls(tuple(roots), **kwargs)

    def read(self) -> RuntimeRoleSnapshot:
        observed, skipped = _read_desktop_apps(self.data_roots)
        observed = _merge_gio(observed, _observe_gio(self.gio_observer))
        catalog = _build_catalog(self.data_roots, self.icon_theme)
        registry = shared_registry(self.approved_assets, catalog,
                                   self.icon_theme)
        by_role = {}
        for app in sorted(observed.values(), key=lambda item: item.app_id):
            role = map_installed_app(app.as_installed_app())
            if role is not None and role in REQUIRED_ROLES:
                by_role.setdefault(role, []).append(app)
        roles = {}
        for role in REQUIRED_ROLES:
            roles[role] = _decide(registry, self.theme, role, by_role)
        warnings = tuple(sorted({item.warning for item in roles.values()
                                 if item.warning is not None}))
        return RuntimeRoleSnapshot(
            self.theme, self.icon_theme, roles, len(observed), skipped, warnings)
