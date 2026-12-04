"""Offline freedesktop icon-theme resolution over a caller-declared catalog.

The launcher needs to turn an ``Icon=`` value into one of four decisions:
``RESOLVED`` (a theme icon exists), ``LOCKED`` (the name belongs to an
approved asset that a theme must never displace), ``MISSING`` (nothing in the
inheritance chain provides it) or ``REJECTED`` (the value, a theme name or a
declared path failed a safety check).

The catalog is an input, not a filesystem. The caller states which themes
exist (their ``Inherits`` and ``Directories``) and which relative icon paths
are present; resolution then walks that declaration deterministically. This
keeps the whole search order, cycle detection, containment rule and
locked-asset precedence testable without installing a theme or reading an
``index.theme``.

It does not read or write ``index.theme``, stat or symlink-resolve an icon,
consult GIO/GTK, read ``XDG_DATA_HOME`` or ``XDG_DATA_DIRS``, start a process,
poll or cache anything, and it proves nothing about how a compiled launcher
renders. An absolute ``Icon=`` value is refused outright: only a theme name or
a declared locked asset resolves here, so a desktop entry cannot point the
launcher at an arbitrary file. A directory named ``..`` is refused at
construction rather than normalised away.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Tuple

DEFAULT_THEME = "hicolor"
COLOR_THEME = "hicolor"
SUPPORTED_EXTENSIONS: Tuple[str, ...] = (".png", ".svg", ".xpm")

MAX_THEMES = 32
MAX_DIRECTORIES = 64
MAX_FILES = 4096
MAX_PATH_BYTES = 1024

# One path component. The first character is alphanumeric, so "", ".", "..",
# hidden names, separators and drive letters cannot pass as a theme, directory
# or file stem.
PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
DRIVE = re.compile(r"[A-Za-z]:[\\/]")

RESOLVED = "RESOLVED"
LOCKED = "LOCKED"
MISSING = "MISSING"
REJECTED = "REJECTED"
STATUSES: Tuple[str, ...] = (RESOLVED, LOCKED, MISSING, REJECTED)


class IconThemeError(ValueError):
    """Invalid catalog, theme record, locked asset or resolution (fail closed)."""


def _part(value: object, what: str) -> str:
    if type(value) is not str or not PART.fullmatch(value):
        raise IconThemeError(what + " must be one safe path component")
    return value


def _ordered_unique(values, limit: int, what: str) -> Tuple[str, ...]:
    if type(values) not in (tuple, list):
        raise IconThemeError(what + " must be a tuple or list")
    if len(values) > limit:
        raise IconThemeError(what + " exceeds the bound of " + str(limit))
    result = []
    seen = set()
    for value in values:
        if type(value) is not str or not value:
            raise IconThemeError(what + " must contain non-empty strings")
        if value in seen:
            raise IconThemeError("duplicate " + what + " entry")
        seen.add(value)
        result.append(value)
    return tuple(result)


@dataclass(frozen=True)
class ThemeIndex:
    """The parts of one ``index.theme`` this resolver is allowed to use."""

    name: str
    inherits: Tuple[str, ...] = ()
    directories: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _part(self.name, "theme name")
        inherits = _ordered_unique(self.inherits, MAX_THEMES, "inherits")
        for parent in inherits:
            _part(parent, "inherited theme name")
        directories = _ordered_unique(
            self.directories, MAX_DIRECTORIES, "directories")
        for directory in directories:
            parts = directory.split("/")
            if not parts or not all(PART.fullmatch(part) for part in parts):
                raise IconThemeError("theme directory must be a safe relative path")
        object.__setattr__(self, "inherits", inherits)
        object.__setattr__(self, "directories", directories)


@dataclass(frozen=True)
class LockedAsset:
    """An approved icon name and the absolute path it must keep resolving to."""

    name: str
    path: str

    def __post_init__(self) -> None:
        _part(self.name, "locked icon name")
        if type(self.path) is not str or not self.path:
            raise IconThemeError("locked asset path must be a non-empty string")
        if len(self.path.encode("utf-8")) > MAX_PATH_BYTES:
            raise IconThemeError("locked asset path exceeds the byte bound")
        if "\x00" in self.path or "\\" in self.path or DRIVE.match(self.path):
            raise IconThemeError("locked asset path must be a POSIX absolute path")
        parts = self.path.split("/")
        if not self.path.startswith("/") or ".." in parts or "." in parts:
            raise IconThemeError("locked asset path must not escape its root")


@dataclass(frozen=True)
class IconCatalog:
    """Declared themes, declared icon files and the locked-asset map.

    ``files`` holds relative paths of the form ``theme/directory/name.ext``
    (``theme/name.ext`` when the icon sits at the theme root). Declaring a
    path is the only way a file can be resolved; nothing is discovered.
    """

    themes: Tuple[ThemeIndex, ...]
    files: Tuple[str, ...]
    locked: Tuple[LockedAsset, ...] = ()
    approved_root: Optional[str] = None
    # Derived index; excluded from init, equality and repr so the dataclass
    # still compares and prints only its declared inputs.
    _file_set: frozenset = field(
        init=False, repr=False, compare=False, default=frozenset())

    def __post_init__(self) -> None:
        if type(self.themes) not in (tuple, list):
            raise IconThemeError("themes must be a tuple of ThemeIndex")
        if len(self.themes) > MAX_THEMES:
            raise IconThemeError("too many declared themes")
        names = []
        for theme in self.themes:
            if not isinstance(theme, ThemeIndex):
                raise IconThemeError("themes must contain ThemeIndex records")
            names.append(theme.name)
        if len(names) != len(set(names)):
            raise IconThemeError("duplicate declared theme")
        object.__setattr__(self, "themes", tuple(self.themes))

        if type(self.files) not in (tuple, list):
            raise IconThemeError("files must be a tuple of relative paths")
        if len(self.files) > MAX_FILES:
            raise IconThemeError("declared icon files exceed the bound")
        files = []
        seen = set()
        for entry in self.files:
            if type(entry) is not str or not entry:
                raise IconThemeError("icon file paths must be non-empty strings")
            parts = entry.split("/")
            if len(parts) < 2 or not all(PART.fullmatch(part) for part in parts):
                raise IconThemeError("icon file path must be theme/name.ext")
            if not parts[-1].endswith(SUPPORTED_EXTENSIONS):
                raise IconThemeError("unsupported declared icon extension")
            if entry in seen:
                raise IconThemeError("duplicate declared icon file")
            seen.add(entry)
            files.append(entry)
        object.__setattr__(self, "files", tuple(files))
        object.__setattr__(self, "_file_set", frozenset(files))

        if type(self.locked) not in (tuple, list):
            raise IconThemeError("locked must be a tuple of LockedAsset")
        locked = []
        locked_names = set()
        for asset in self.locked:
            if not isinstance(asset, LockedAsset):
                raise IconThemeError("locked must contain LockedAsset records")
            if asset.name in locked_names:
                raise IconThemeError("duplicate locked icon name")
            locked_names.add(asset.name)
            locked.append(asset)
        object.__setattr__(self, "locked", tuple(locked))

        root = self.approved_root
        if root is not None:
            if (type(root) is not str or not root.startswith("/")
                    or ".." in root.split("/") or "\x00" in root):
                raise IconThemeError("approved_root must be a safe absolute path")
        if self.locked and root is None:
            raise IconThemeError("locked assets require an approved_root")

    @property
    def file_set(self) -> frozenset:
        """Declared icon paths as an immutable set."""
        return self._file_set

    def theme(self, name: str) -> Optional[ThemeIndex]:
        """Return the declared theme called ``name``, or None."""
        for theme in self.themes:
            if theme.name == name:
                return theme
        return None

    def locked_asset(self, name: str) -> Optional[LockedAsset]:
        """Return the approved asset called ``name``, or None."""
        for asset in self.locked:
            if asset.name == name:
                return asset
        return None


@dataclass(frozen=True)
class Resolution:
    """One bounded decision for one ``Icon=`` value."""

    status: str
    icon: str
    path: Optional[str] = None
    theme: Optional[str] = None
    reason: str = ""
    searched: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.status) is not str or self.status not in STATUSES:
            raise IconThemeError("unknown resolution status")
        if type(self.icon) is not str:
            raise IconThemeError("icon must be a string")
        if self.status in (RESOLVED, LOCKED):
            if type(self.path) is not str or not self.path:
                raise IconThemeError(self.status + " requires a path")
        elif self.path is not None:
            raise IconThemeError("only a resolved or locked icon carries a path")
        if self.theme is not None and type(self.theme) is not str:
            raise IconThemeError("theme must be a string or None")
        object.__setattr__(self, "searched", tuple(self.searched))

    @property
    def usable(self) -> bool:
        """True when the caller may display ``path``."""
        return self.status in (RESOLVED, LOCKED)


def _reject(icon: str, reason: str) -> Resolution:
    return Resolution(REJECTED, icon, reason=reason)


def _contained(root: str, path: str) -> bool:
    """True when ``path`` sits inside ``root`` without a ``..`` escape."""
    root_parts = [part for part in root.split("/") if part]
    path_parts = [part for part in path.split("/") if part]
    return (len(path_parts) > len(root_parts)
            and path_parts[:len(root_parts)] == root_parts)


def _chain(catalog: IconCatalog, start: str) -> Tuple[Tuple[str, ...], str]:
    """Depth-first inheritance order, refusing cycles and runaway chains.

    A back-edge to an ancestor is a real cycle and is refused; a shared parent
    reached twice is visited once, which is the freedesktop reading.
    """
    order = []
    added = set()

    def visit(name: str, ancestors: Tuple[str, ...]) -> str:
        if name in ancestors:
            return "cyclic icon theme inheritance: " + name
        if name not in added and len(added) >= MAX_THEMES:
            return "too many icon themes in inheritance chain"
        if name in added:
            return ""
        added.add(name)
        order.append(name)
        theme = catalog.theme(name)
        if theme is None:
            return ""
        parents = list(theme.inherits)
        if name != DEFAULT_THEME:
            parents.append(DEFAULT_THEME)
        for parent in parents:
            error = visit(parent, ancestors + (name,))
            if error:
                return error
        return ""

    error = visit(start, ())
    return (tuple(order), "") if not error else ((), error)


def resolve_icon(
    catalog: object,
    icon_value: object,
    theme: object = None,
) -> Resolution:
    """Resolve one ``Icon=`` value against the declared catalog.

    Precedence is fixed: a locked name never consults a theme, an absolute
    path is refused, and a name is searched through the theme's inheritance
    chain in declaration order with ``.png`` first. Bad input returns
    ``REJECTED`` instead of raising, because an icon value comes from a
    desktop entry and is not trusted.
    """
    if not isinstance(catalog, IconCatalog):
        raise IconThemeError("catalog must be an IconCatalog")
    if theme is not None and (type(theme) is not str or not PART.fullmatch(theme)):
        raise IconThemeError("theme must be a safe theme name or None")
    if type(icon_value) is not str:
        return _reject("", "icon value is not a string")
    text = icon_value
    if not text or "\x00" in text:
        return _reject(text, "empty or invalid icon value")

    if text.startswith("/") or "\\" in text or DRIVE.match(text):
        return _reject(text, "absolute icon path refused: Icon= must be a name")

    if not PART.fullmatch(text):
        return _reject(
            text, "unsafe icon name: separators or traversal refused")

    asset = catalog.locked_asset(text)
    if asset is not None:
        root = catalog.approved_root
        assert root is not None  # enforced by IconCatalog
        if not _contained(root, asset.path):
            return _reject(text, "locked asset outside approved root")
        return Resolution(
            LOCKED, text, path=asset.path, reason="locked asset retained")

    start = theme or DEFAULT_THEME
    chain, error = _chain(catalog, start)
    if error:
        return _reject(text, error)

    searched = []
    for name in chain:
        record = catalog.theme(name)
        if record is None:
            continue
        searched.append(name)
        for directory in ("",) + record.directories:
            prefix = name + "/" + (directory + "/" if directory else "")
            for extension in SUPPORTED_EXTENSIONS:
                candidate = prefix + text + extension
                if candidate in catalog.file_set:
                    return Resolution(
                        RESOLVED, text, path=candidate, theme=name,
                        reason="theme icon resolved",
                        searched=tuple(searched))
    return Resolution(
        MISSING, text, reason="icon not found in the declared theme chain",
        searched=tuple(searched))


def resolve_icon_name(icon_value: object, catalog: object, theme: object = None) -> Resolution:
    """Convenience wrapper in argument order ``(value, catalog, theme)``."""
    return resolve_icon(catalog, icon_value, theme)
