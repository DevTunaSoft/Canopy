"""Plan a reversible uninstall without touching unrelated paths.

Offline, side-effect-free planning from an installer ownership manifest. The
planner verifies every owned file by SHA-256 (same trust model as
``tools/register_classic_preview.py``) and fails closed: if any owned file is
missing, changed, a symlink, or reached through an unsafe path, it proposes
no deletion at all. Directories are proposed for removal only when they would
be empty once the verified owned files are gone.

The manifest is trusted input::

    {"schema": 1, "files": {"relative/path": "<64 hex sha256>", ...}}

Paths use forward slashes and stay relative to the install root. This module
never deletes, never mounts, and never escalates privilege; it only computes
a plan for a separate executor to review and carry out. The install root and
manifest path must be real paths: a symlink in any existing path component is
unsafe and fails closed, not just a symlink at the final component.

Diagnostics (exceptions, blockers and preserved reasons) use fixed tokens plus
a component-capped, printable-safe projection of a path. They are never a
verbatim copy of manifest input, so a hostile path cannot inflate a message or
inject control characters. Only the reporting is projected; every planning
decision uses the original validated path.

Filesystem probes are fail-closed as well: an ``OSError`` from a symlink,
existence, type or directory probe (for example ``ENAMETOOLONG`` from a hostile
long path component on Linux) becomes a bounded blocker rather than a raw OS
error. The exception's text is never echoed because it can contain the full
caller-controlled path; only its bounded class name is reported.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from canopy_features.reliability import bounded_config_recovery as _recovery

SCHEMA = 1
MAX_MANIFEST_BYTES = 1 << 20  # Keep manifest parsing bounded (1 MiB).
_CHUNK = 64 * 1024  # Stream file digests; never read a whole file into RAM.
_HEX = frozenset("0123456789abcdef")

# Diagnostics are fixed tokens plus a bounded projection of a path. A hostile
# manifest must not be able to grow an exception or a blocker to arbitrary
# size, or inject control characters into a log through a reflected path.
_MAX_DIAGNOSTIC_COMPONENTS = 4
_MAX_DIAGNOSTIC_COMPONENT_CHARS = 64
_NON_STRING_TOKEN = "<non-string>"
_TRUNCATION_TOKEN = "..."
_UNPRINTABLE_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"))


class UninstallIntegrityError(ValueError):
    """Raised for a malformed or unsafe ownership manifest."""


@dataclass(frozen=True)
class UninstallPlan:
    """Result of planning. ``remove_*`` are populated only when ``safe``.

    Paths are relative, POSIX-style strings under the install root. An
    executor must refuse to act unless ``safe`` is True; when it is False,
    ``blockers`` explains why and ``remove_files`` is empty.
    """

    safe: bool
    remove_files: tuple[str, ...]
    remove_dirs: tuple[str, ...]
    preserved: tuple[str, ...]
    blockers: tuple[str, ...]


@dataclass(frozen=True)
class ManifestRecovery:
    """Outcome of an explicit ownership-manifest recovery attempt."""

    status: str
    manifest: dict
    snapshots: tuple[str, ...]


def _digest_hex(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _display_component(part):
    """Render one path component as bounded, printable diagnostic text."""
    chars = []
    for char in part[:_MAX_DIAGNOSTIC_COMPONENT_CHARS]:
        # Replace controls, formats, surrogates, private-use and separators
        # before they can reach a log or an exception string.
        if unicodedata.category(char) in _UNPRINTABLE_CATEGORIES:
            chars.append("?")
        else:
            chars.append(char)
    return "".join(chars)


def _display_path(rel):
    """Bounded, safe projection of a path used only in diagnostics.

    The projection is deliberately one-way: planning decisions still use the
    original validated path, so install/uninstall semantics are unchanged.
    Non-string values get a fixed token and are never ``repr``-ed, and both
    component count and component length are capped.
    """
    if not isinstance(rel, str):
        return _NON_STRING_TOKEN
    parts = rel.split("/")
    shown = [_display_component(part)
             for part in parts[:_MAX_DIAGNOSTIC_COMPONENTS]]
    text = "/".join(shown)
    if len(parts) > _MAX_DIAGNOSTIC_COMPONENTS:
        text += "/" + _TRUNCATION_TOKEN
    return text


def _safe_parts(rel):
    """Validate an owned path and return its components as a tuple."""
    if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel:
        raise UninstallIntegrityError(
            "invalid owned path: " + _display_path(rel))
    if rel.startswith("/"):
        raise UninstallIntegrityError(
            "absolute owned path refused: " + _display_path(rel))
    parts = tuple(rel.split("/"))
    for part in parts:
        if part in ("", ".", ".."):
            raise UninstallIntegrityError(
                "unsafe component in owned path: " + _display_path(rel))
        if len(part) >= 2 and part[1] == ":" and part[0].isalpha():
            raise UninstallIntegrityError(
                "drive-qualified owned path refused: " + _display_path(rel))
    return parts


def _path_from(value, message):
    """Coerce a caller path to ``Path`` or fail closed with the domain error.

    ``pathlib.Path`` raises a raw ``TypeError`` for wrong-type inputs (None,
    numbers, containers, bytes). Path-taking entry points must translate that
    into this module's integrity refusal, never leak a built-in exception.
    """
    try:
        raw = os.fspath(value)
    except TypeError as exc:
        raise UninstallIntegrityError(message) from exc
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise UninstallIntegrityError(message)
    return Path(raw)


def normalize_manifest(data):
    """Validate a parsed manifest and return a normalized copy."""
    if not isinstance(data, dict):
        raise UninstallIntegrityError("manifest must be a JSON object")
    schema = data.get("schema")
    if type(schema) is not int or schema != SCHEMA:
        raise UninstallIntegrityError("unsupported manifest schema")
    files = data.get("files")
    if not isinstance(files, dict):
        raise UninstallIntegrityError("manifest files must be an object")
    normalized = {}
    for rel, digest in files.items():
        _safe_parts(rel)
        if (not isinstance(digest, str) or len(digest) != 64
                or any(char not in _HEX for char in digest)):
            raise UninstallIntegrityError(
                "invalid digest for " + _display_path(rel))
        normalized[rel] = digest
    return {"schema": SCHEMA, "files": normalized}


def _require_real_path_components(path, message):
    """Raise ``UninstallIntegrityError`` if any existing component is a link.

    A leaf-only ``is_symlink()`` check is defeated by an aliased parent: the
    install root (or manifest) resolves outside the declared tree while the
    plan still records the declared path. Walk every component with ``lstat``
    (never ``resolve``) so ordinary multi-component Windows temp paths behave
    as before. ``..`` is refused rather than collapsed lexically, which could
    conceal the alias. The walk stops at the first missing component; no link
    can exist beneath a component that does not exist.
    """
    try:
        raw = os.fspath(path)
    except TypeError as exc:
        raise UninstallIntegrityError(message) from exc
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise UninstallIntegrityError(message)
    if os.pardir in Path(raw).parts:
        raise UninstallIntegrityError(message)
    try:
        parts = Path(os.path.abspath(raw)).parts
    except (OSError, ValueError) as exc:
        raise UninstallIntegrityError(message) from exc
    if not parts:
        raise UninstallIntegrityError(message)
    current = Path(parts[0])
    for part in parts[1:]:
        current = current / part
        try:
            mode = os.lstat(current).st_mode
        except FileNotFoundError:
            break
        except OSError as exc:
            raise UninstallIntegrityError(message) from exc
        if stat.S_ISLNK(mode):
            raise UninstallIntegrityError(message)


def read_manifest(path):
    """Read and validate an ownership manifest from disk; never writes.

    The read is bounded even if the file changes size during the read, and a
    duplicate JSON key is treated as corruption rather than silently taking
    the last value.
    """
    source = _path_from(path, "manifest path must be a real path")
    _require_real_path_components(
        source, "manifest path contains a symlinked or unsafe ancestor")
    loaded = _recovery.read_bounded_config(source, max_bytes=MAX_MANIFEST_BYTES)
    if loaded.status == _recovery.MISSING:
        raise UninstallIntegrityError("manifest does not exist")
    if loaded.status == _recovery.UNSAFE_PATH:
        raise UninstallIntegrityError("manifest path contains a symlink or unsafe component")
    if loaded.status == _recovery.OVERSIZE:
        raise UninstallIntegrityError("manifest too large")
    if loaded.status == _recovery.UNREADABLE:
        raise UninstallIntegrityError("manifest is unreadable")
    if loaded.status == _recovery.CORRUPT:
        raise UninstallIntegrityError("manifest is not valid JSON")
    return normalize_manifest(loaded.document)


def recover_manifest(path):
    """Recover a corrupt ownership manifest without losing its raw bytes.

    A valid manifest is left byte-identical. A corrupt manifest is copied into
    at most three bounded ``.corrupt`` snapshots before the active file is
    replaced by a fail-closed empty manifest, which makes any uninstall plan
    remove nothing. Oversized, unreadable and symlinked files are refused
    without a write because their bytes cannot be preserved safely.
    """
    try:
        manifest = read_manifest(path)
    except UninstallIntegrityError:
        source = _path_from(path, "manifest path must be a real path")
        loaded = _recovery.read_bounded_config(
            source, max_bytes=MAX_MANIFEST_BYTES)
        if loaded.status not in (_recovery.CORRUPT, _recovery.OK):
            raise UninstallIntegrityError(
                "manifest cannot be recovered safely") from None
        try:
            snapshots = _recovery.quarantine_config(
                source, loaded.raw, max_bytes=MAX_MANIFEST_BYTES)
            defaults = {"schema": SCHEMA, "files": {}}
            _recovery.write_bounded_config(
                source, defaults, max_bytes=MAX_MANIFEST_BYTES)
        except _recovery.ConfigRecoveryError as exc:
            raise UninstallIntegrityError(
                "manifest recovery could not preserve state") from exc
        return ManifestRecovery(
            "DEFAULTS_APPLIED", defaults,
            tuple(str(snapshot) for snapshot in snapshots))
    return ManifestRecovery("UNCHANGED", manifest, ())


def _symlinked_ancestor(root, parts):
    current = root
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _owned_directories(owned):
    """Return owned directory paths, deepest first, as POSIX strings."""
    dirs = set()
    for rel in owned:
        parts = _safe_parts(rel)
        for depth in range(1, len(parts)):
            dirs.add("/".join(parts[:depth]))
    return sorted(dirs, key=lambda value: (-value.count("/") - 1, value))


def plan_uninstall(root, manifest):
    """Compute an uninstall plan for ``root`` using a validated manifest.

    ``manifest`` is a dict (see :func:`normalize_manifest`). No filesystem
    entry is modified. Fails closed on any integrity problem.
    """
    manifest = normalize_manifest(manifest)
    try:
        root = _path_from(root, "install root must be a real path")
    except UninstallIntegrityError as exc:
        return UninstallPlan(False, (), (), (), (str(exc),))
    owned = manifest["files"]
    blockers = []
    verified = []

    try:
        if root.is_symlink():
            blockers.append("install root is a symlink")
            return UninstallPlan(False, (), (), (), tuple(blockers))
    except OSError as exc:
        # A hostile root path can make lstat raise ENAMETOOLONG (Linux errno
        # 36). Fail closed with a bounded, fixed-token diagnostic; never echo
        # str(exc), which contains the caller-controlled path.
        blockers.append("install root unprobeable (" + type(exc).__name__ + ")")
        return UninstallPlan(False, (), (), (), tuple(blockers))
    try:
        _require_real_path_components(
            root, "install root contains a symlinked or unsafe ancestor")
    except UninstallIntegrityError as exc:
        blockers.append(str(exc))
        return UninstallPlan(False, (), (), (), tuple(blockers))

    for rel in sorted(owned):
        parts = _safe_parts(rel)
        candidate = root.joinpath(*parts)
        try:
            if _symlinked_ancestor(root, parts):
                blockers.append("symlinked parent directory for " + _display_path(rel))
                continue
            # ``is_symlink``/``exists``/``is_file`` all answer False when the
            # probe itself fails, so an unreadable parent would be reported as
            # an absent file. ``lstat`` keeps "absent" (ENOENT) distinct from
            # "could not be probed", which the handler below names.
            try:
                mode = os.lstat(candidate).st_mode
            except FileNotFoundError:
                blockers.append("MISSING owned file: " + _display_path(rel))
                continue
            if stat.S_ISLNK(mode):
                blockers.append("owned path is a symlink: " + _display_path(rel))
                continue
            if not stat.S_ISREG(mode):
                blockers.append("owned path is not a regular file: " + _display_path(rel))
                continue
        except OSError as exc:
            # Hostile long components make lstat/stat raise ENAMETOOLONG.
            # Fail closed: a bounded blocker, no removal, no raw OS error and
            # no caller path echoed through str(exc).
            blockers.append("unprobeable owned file: " + _display_path(rel)
                            + " (" + type(exc).__name__ + ")")
            continue
        try:
            actual = _sha256_file(candidate)
        except OSError as exc:
            # str(exc) can echo the full caller-controlled path; keep only the
            # bounded exception class name.
            blockers.append("unreadable owned file: " + _display_path(rel)
                            + " (" + type(exc).__name__ + ")")
            continue
        if actual != owned[rel]:
            blockers.append("OWNERSHIP MISMATCH: " + _display_path(rel))
            continue
        verified.append(rel)

    if blockers:
        return UninstallPlan(False, (), (), (), tuple(blockers))

    preserved = []
    removable = set()
    for directory in _owned_directories(owned):
        path = root.joinpath(*directory.split("/"))
        try:
            if path.is_symlink() or not path.is_dir():
                continue
        except OSError as exc:
            preserved.append("directory unprobeable: " + _display_path(directory)
                             + " (" + type(exc).__name__ + ")")
            continue
        can_remove = True
        try:
            entries = list(path.iterdir())
        except OSError:
            continue
        for entry in entries:
            rel_entry = directory + "/" + entry.name
            try:
                if entry.is_symlink():
                    preserved.append("unrelated symlink preserved: " + _display_path(rel_entry))
                    can_remove = False
                elif entry.is_file():
                    if rel_entry in owned and rel_entry in verified:
                        continue
                    preserved.append("unrelated file preserved: " + _display_path(rel_entry))
                    can_remove = False
                elif entry.is_dir():
                    if rel_entry in removable:
                        continue
                    preserved.append("directory kept: " + _display_path(rel_entry))
                    can_remove = False
                else:
                    preserved.append("non-regular entry preserved: " + _display_path(rel_entry))
                    can_remove = False
            except OSError as exc:
                preserved.append("entry unprobeable: " + _display_path(rel_entry)
                                 + " (" + type(exc).__name__ + ")")
                can_remove = False
        if can_remove:
            removable.add(directory)

    remove_dirs = tuple(
        directory for directory in _owned_directories(owned)
        if directory in removable
    )
    return UninstallPlan(
        True,
        tuple(verified),
        remove_dirs,
        tuple(dict.fromkeys(preserved)),
        (),
    )


def plan_uninstall_file(root, manifest_path):
    """Convenience wrapper: read a manifest from disk, then plan."""
    return plan_uninstall(root, read_manifest(manifest_path))
