"""Executable, caller-rooted Shell Pack switching transaction for LacOS.

This module really stages validated pack bytes, publishes an atomic active-pack
pointer, rolls that pointer back and cleans transient resources -- but only
inside a caller-supplied root. It never loads QML, starts a process, writes a
real config/deployment path, contacts a compositor or signs code. Pack
lifecycle is delegated to an already-validated, injected host adapter.

Fail-closed rules: every durable document must be canonical and schema-exact;
one O_EXCL lock serialises writers; the pointer replace is the only commit
point; ``recover()`` uses durable bytes alone and a supervisor nonce.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence, Tuple

from canopy_core.shell_host import SwitchResult
from canopy_features.backup_recovery.contract import (
    BackupRecoveryError,
    canonical_bytes,
    contained,
    digest_bytes,
    parse_bounded_document,
    safe_path,
    valid_logical_path,
)
from canopy_features.security.pack_manifest_metadata import safe_metadata_from_pack
from canopy_features.settings.shell_pack_selection import (
    BUILTIN_IDS,
    PackSwitchLedger,
    ShellPackSelectionError,
    validate_pack_id,
)
from tools.check_shell_pack import (
    CAPABILITIES,
    ENTRY_COMPONENT,
    ENTRY_FILE,
    HOST_API_MAJOR,
    MANIFEST_VERSION,
    PACK_ID,
    REQUIRED_FIELDS,
    PackValidationError,
    _nonempty_string,
    validate_pack,
)

__all__ = [
    "PackSwitchTransaction", "PackSwitchError", "SwitchTxnResult",
    "PackSource", "PackLifecycleHost", "SwitchSnapshot",
    "digest_pack_source", "pack_key", "SCHEMA", "STATES", "main",
    "JOURNAL_NAME", "POINTER_NAME", "LOCK_NAME", "STAGING_DIR", "PACKS_DIR",
    "MAX_CATALOG", "MAX_PACKS", "MAX_FILES", "MAX_FILE_BYTES",
    "MAX_TOTAL_BYTES", "MAX_GENERATION", "MAX_DOC_BYTES",
]

SCHEMA = 1
JOURNAL_NAME = "pack_switch.json"
POINTER_NAME = "active_pack.json"
LOCK_NAME = ".pack_switch.lock"
STAGING_DIR = "staging"
PACKS_DIR = "packs"
_TEMP_PREFIX = ".pack_switch-"

STATE_NONE = "NONE"
STATE_PREPARING = "PREPARING"
STATE_PREPARED = "PREPARED"
STATE_ACTIVATING = "ACTIVATING"
STATE_ACTIVE = "ACTIVE"
STATE_ROLLING_BACK = "ROLLING_BACK"
STATE_ROLLED_BACK = "ROLLED_BACK"
STATE_CLEAN = "CLEAN"
STATE_ABORTED = "ABORTED"
STATE_NEEDS_REVIEW = "NEEDS_REVIEW"
STATE_UNKNOWN = "UNKNOWN"
STATES = frozenset({
    STATE_PREPARING, STATE_PREPARED, STATE_ACTIVATING, STATE_ACTIVE,
    STATE_ROLLING_BACK, STATE_ROLLED_BACK, STATE_CLEAN, STATE_ABORTED,
    STATE_NEEDS_REVIEW,
})
TERMINAL = frozenset({STATE_ROLLED_BACK, STATE_ABORTED, STATE_CLEAN})

OK = "OK"
BLOCKED = "BLOCKED"

CONCURRENT_OWNER = "concurrent-pack-switch-owner"
UNTRUSTED_STATE = "untrusted-durable-state"
UNSAFE_ROOT = "unsafe-root"
UNSAFE_SOURCE = "unsafe-source"
UNSAFE_STAGED_FILE = "unsafe-staged-file"
INVALID_MANIFEST = "invalid-pack-manifest"
DIGEST_MISMATCH = "manifest-digest-mismatch"
MANIFEST_ID_MISMATCH = "manifest-id-mismatch"
RESERVED_IMPERSONATION = "reserved-pack-impersonation"
CAPABILITY_DENIED = "capability-not-allowed"
FILE_TOO_LARGE = "file-exceeds-byte-bound"
TOTAL_TOO_LARGE = "staging-exceeds-byte-bound"
STAGED_BYTES_CHANGED = "staged-bytes-changed"
STALE_STAGING = "stale-staging-present"
STALE_TOKEN = "stale-token"
STALE_NONCE = "stale-owner-nonce"
POINTER_MISMATCH = "pointer-mismatch"
POINTER_FAILED = "pointer-activation-failed"
HOST_ACTIVATION_FAILED = "host-activation-failed"
HOST_RESTORE_FAILED = "host-restore-failed"
HOST_UNAVAILABLE = "host-unavailable"
RECOVERY_REQUIRED = "recovery-required"
RELEASE_FAILED = "release-failed"
MISSING_RETAINED = "missing-retained-pack"
PACK_LIMIT = "retained-pack-limit"
CATALOG_LIMIT = "catalog-limit-exceeded"
GENERATION_LIMIT = "generation-limit-exceeded"
STAGING_ABORTED = "staging-aborted"
ACTIVE_CONFIRMED = "active-pointer-confirmed"
RESUMABLE = "resumable-transaction"
NO_TRANSACTION = "no-transaction"

# Every reason this module can emit is a bounded ASCII code; an unknown code
# in a durable journal is refused as untrusted rather than rendered or acted on.
REASON_CODES = frozenset({
    CONCURRENT_OWNER, UNTRUSTED_STATE, UNSAFE_ROOT, UNSAFE_SOURCE,
    UNSAFE_STAGED_FILE, INVALID_MANIFEST, DIGEST_MISMATCH,
    MANIFEST_ID_MISMATCH, RESERVED_IMPERSONATION, CAPABILITY_DENIED,
    FILE_TOO_LARGE, TOTAL_TOO_LARGE, STAGED_BYTES_CHANGED, STALE_STAGING,
    STALE_TOKEN, STALE_NONCE, POINTER_MISMATCH, POINTER_FAILED,
    HOST_ACTIVATION_FAILED, HOST_RESTORE_FAILED, HOST_UNAVAILABLE,
    RECOVERY_REQUIRED, RELEASE_FAILED, MISSING_RETAINED, PACK_LIMIT,
    CATALOG_LIMIT, GENERATION_LIMIT, STAGING_ABORTED, ACTIVE_CONFIRMED,
    RESUMABLE, NO_TRANSACTION,
})

MAX_CATALOG = 16
MAX_PACKS = 8
MAX_FILES = 24
MAX_FILE_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_PATH_BYTES = 256
MAX_DOC_BYTES = 1024 * 1024
MAX_JOURNAL_BYTES = 8 * 1024 * 1024
MAX_GENERATION = 1024
MAX_REASONS = 16
MAX_REASON_BYTES = 64
_CHUNK = 64 * 1024

_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_NONCE_RE = re.compile(r"nonce-[0-9a-f]{32}\Z")
_TOKEN_RE = re.compile(r"selection-[0-9]{1,6}\Z")
_KEY_RE = re.compile(r"pack-[0-9a-f]{16}\Z")
_ENTRY_KEYS = frozenset({"relative_path", "size", "sha256"})
_JOURNAL_KEYS = frozenset({
    "schema", "generation", "state", "owner_nonce", "token", "target_pack",
    "target_digest", "previous_pack", "previous_digest", "manifest",
    "previous_manifest", "retired_packs", "reasons",
})
_POINTER_KEYS = frozenset({"schema", "pack_id", "manifest_digest", "generation"})


class PackSwitchError(ValueError):
    """A bounded, fail-closed reason; no raw untrusted exception escapes."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class PackSource:
    """One caller-owned, read-only pack and its expected canonical digest."""

    pack_id: str
    source_root: Path
    expected_manifest_digest: str
    builtin: bool

    def __post_init__(self) -> None:
        if type(self.builtin) is not bool:
            raise PackSwitchError(UNSAFE_SOURCE)
        if type(self.pack_id) is not str:
            raise PackSwitchError(UNSAFE_SOURCE)
        try:
            validate_pack_id(self.pack_id)
            validated = self.pack_id
        except ShellPackSelectionError as exc:
            raise PackSwitchError(
                RESERVED_IMPERSONATION
                if self.pack_id.startswith("org.canopy.") else UNSAFE_SOURCE) from exc
        if validated != self.pack_id:
            raise PackSwitchError(UNSAFE_SOURCE)
        if (type(self.expected_manifest_digest) is not str
                or _DIGEST_RE.fullmatch(self.expected_manifest_digest) is None):
            raise PackSwitchError(DIGEST_MISMATCH)
        if isinstance(self.source_root, (bytes, bytearray)) or not isinstance(
                self.source_root, (str, os.PathLike)):
            raise PackSwitchError(UNSAFE_SOURCE)
        object.__setattr__(self, "source_root", Path(self.source_root))


@dataclass(frozen=True)
class SwitchTxnResult:
    """Immutable outcome of one state-machine transition."""

    state: str
    status: str
    reasons: Tuple[str, ...]
    generation: int
    token: str = ""
    manifest_digest: str = ""

    @property
    def ok(self) -> bool:
        return self.status == OK

    def to_document(self) -> dict:
        return {
            "state": self.state, "status": self.status,
            "reasons": list(self.reasons), "generation": self.generation,
            "token": self.token, "manifest_digest": self.manifest_digest,
        }


@dataclass(frozen=True)
class SwitchSnapshot:
    """Read-only view of durable bytes; never acquires the writer lock."""

    state: str
    status: str
    reasons: Tuple[str, ...]
    generation: int = 0
    token: Optional[str] = None
    target_pack: str = ""
    target_digest: str = ""
    pointer_pack: Optional[str] = None
    pointer_digest: Optional[str] = None
    pointer_generation: Optional[int] = None

    @property
    def ok(self) -> bool:
        return self.status == OK

    def to_document(self) -> dict:
        return {
            "state": self.state, "status": self.status,
            "reasons": list(self.reasons), "generation": self.generation,
            "token": self.token, "target_pack": self.target_pack,
            "target_digest": self.target_digest, "pointer_pack": self.pointer_pack,
            "pointer_digest": self.pointer_digest,
            "pointer_generation": self.pointer_generation,
        }


class PackLifecycleHost:
    """Structural description of the trusted, injected host adapter.

    ``switch`` is required; ``stop`` and ``release_inactive`` are optional.
    The transaction never constructs a host or imports a UI adapter.
    """

    def switch(self, pack_id: str) -> SwitchResult: ...
    def stop(self) -> SwitchResult: ...
    def release_inactive(self, pack_id: str) -> bool: ...


def _canonical(document: Any) -> bytes:
    try:
        return canonical_bytes(document)
    except BackupRecoveryError as exc:
        raise PackSwitchError(UNTRUSTED_STATE) from exc


def _digest(value: Any, reason: str = UNTRUSTED_STATE) -> str:
    if type(value) is not str or _DIGEST_RE.fullmatch(value) is None:
        raise PackSwitchError(reason)
    return value


def _bounded_int(value: Any, low: int, high: int) -> int:
    if type(value) is not int or isinstance(value, bool) or not low <= value <= high:
        raise PackSwitchError(UNTRUSTED_STATE)
    return value


def _bounded_string(value: Any, maximum: int) -> str:
    if type(value) is not str or len(value.encode("utf-8")) > maximum:
        raise PackSwitchError(UNTRUSTED_STATE)
    return value


def _reasons(values: Any) -> Tuple[str, ...]:
    if type(values) is not list or len(values) > MAX_REASONS:
        raise PackSwitchError(UNTRUSTED_STATE)
    result = []
    for value in values:
        if (type(value) is not str or value not in REASON_CODES
                or len(value.encode("utf-8")) > MAX_REASON_BYTES):
            raise PackSwitchError(UNTRUSTED_STATE)
        if value not in result:
            result.append(value)
    return tuple(result)


def _require_root(value: Any, reason: str = UNSAFE_ROOT) -> Path:
    candidate = safe_path(value)
    if candidate is None or candidate == Path(candidate.anchor):
        raise PackSwitchError(reason)
    try:
        if not candidate.is_dir():
            raise PackSwitchError(reason)
    except OSError as exc:
        raise PackSwitchError(reason) from exc
    return candidate


def _child(root: Path, name: str) -> Path:
    candidate = safe_path(root / name)
    if candidate is None or not contained(candidate, root):
        raise PackSwitchError(UNSAFE_ROOT)
    return candidate


def _fsync_dir(directory: Path) -> None:
    try:
        descriptor = os.open(str(directory), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write(path: Path, payload: bytes) -> None:
    if len(payload) > MAX_DOC_BYTES:
        raise PackSwitchError(UNTRUSTED_STATE)
    descriptor, temporary = tempfile.mkstemp(
        prefix=_TEMP_PREFIX, suffix=".tmp", dir=str(path.parent))
    staged = Path(temporary)
    if not contained(staged, path.parent):
        os.close(descriptor)
        staged.unlink(missing_ok=True)
        raise PackSwitchError(UNSAFE_ROOT)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, path)
        _fsync_dir(path.parent)
    finally:
        try:
            staged.unlink()
        except OSError:
            pass


def _read_canonical(path: Path, reason: str) -> dict:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise PackSwitchError(reason) from exc
    return _parse_canonical(raw, reason)


def _read_optional_canonical(path: Path, reason: str) -> Optional[dict]:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PackSwitchError(reason) from exc
    return _parse_canonical(raw, reason)


def _parse_canonical(raw: bytes, reason: str) -> dict:
    if len(raw) > MAX_JOURNAL_BYTES:
        raise PackSwitchError(reason)
    try:
        document = parse_bounded_document(raw)
    except BackupRecoveryError as exc:
        raise PackSwitchError(reason) from exc
    if type(document) is not dict or _canonical(document) != raw:
        raise PackSwitchError(reason)
    return document


@contextlib.contextmanager
def _exclusive(root: Path, owner_nonce: Optional[str] = None) -> Iterator[None]:
    """One writer per root via O_EXCL; recovery may rotate a stale lock."""
    lock = _child(root, LOCK_NAME)
    rotated: Optional[Path] = None
    try:
        descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        if owner_nonce is None:
            raise PackSwitchError(CONCURRENT_OWNER) from exc
        rotated = _child(root, "%s.rotated-%s" % (LOCK_NAME, owner_nonce[6:14]))
        try:
            os.replace(lock, rotated)
            descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except OSError as rotate_error:
            raise PackSwitchError(CONCURRENT_OWNER) from rotate_error
    except OSError as exc:
        raise PackSwitchError(UNSAFE_ROOT) from exc
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(str(os.getpid()).encode("ascii"))
            handle.flush()
            os.fsync(handle.fileno())
        yield
    finally:
        try:
            lock.unlink()
        except OSError:
            pass
        if rotated is not None:
            try:
                rotated.unlink()
            except OSError:
                pass


def _safe_rmtree(path: Path, parent: Path) -> None:
    if not contained(path, parent) or path.is_symlink():
        raise PackSwitchError(UNSAFE_ROOT)
    if path.exists():
        if not path.is_dir():
            raise PackSwitchError(UNSAFE_ROOT)
        shutil.rmtree(path)


def _read_entries(base: Path, maximum: int) -> Tuple[Tuple[str, int, str], ...]:
    """Bounded read-only inventory of regular files below ``base``."""
    collected: list = []
    total = 0
    for current, directories, files in os.walk(str(base), followlinks=False):
        current_path = Path(current)
        if not contained(current_path, base) and current_path != base:
            raise PackSwitchError(UNSAFE_SOURCE)
        for name in directories:
            candidate = current_path / name
            try:
                if candidate.is_symlink() or not candidate.is_dir():
                    raise PackSwitchError(UNSAFE_SOURCE)
            except OSError as exc:
                raise PackSwitchError(UNSAFE_SOURCE) from exc
        for name in files:
            candidate = current_path / name
            if not contained(candidate, base):
                raise PackSwitchError(UNSAFE_SOURCE)
            try:
                mode = candidate.lstat().st_mode
            except OSError as exc:
                raise PackSwitchError(UNSAFE_SOURCE) from exc
            if not stat.S_ISREG(mode):
                raise PackSwitchError(UNSAFE_SOURCE)
            relative = candidate.relative_to(base).as_posix()
            if not valid_logical_path(relative):
                raise PackSwitchError(UNSAFE_SOURCE)
            size = candidate.stat().st_size
            if size > maximum:
                raise PackSwitchError(FILE_TOO_LARGE)
            total += size
            if total > MAX_TOTAL_BYTES:
                raise PackSwitchError(TOTAL_TOO_LARGE)
            sha = hashlib.sha256()
            with candidate.open("rb") as handle:
                while True:
                    chunk = handle.read(_CHUNK)
                    if not chunk:
                        break
                    sha.update(chunk)
            collected.append((relative, size, sha.hexdigest()))
    if not collected or len(collected) > MAX_FILES:
        raise PackSwitchError(UNSAFE_STAGED_FILE)
    return tuple(sorted(collected))


def _entries_document(entries: Sequence[Tuple[str, int, str]]) -> dict:
    return {
        "schema": SCHEMA,
        "entries": [
            {"relative_path": name, "size": size, "sha256": digest}
            for name, size, digest in sorted(entries)
        ],
    }


def _parse_entries(document: Any) -> Tuple[Tuple[str, int, str], ...]:
    if type(document) is not dict or set(document) != {"schema", "entries"}:
        raise PackSwitchError(INVALID_MANIFEST)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise PackSwitchError(INVALID_MANIFEST)
    entries = document["entries"]
    if type(entries) is not list or not 1 <= len(entries) <= MAX_FILES:
        raise PackSwitchError(INVALID_MANIFEST)
    checked: list = []
    total = 0
    for item in entries:
        if type(item) is not dict or set(item) != _ENTRY_KEYS:
            raise PackSwitchError(INVALID_MANIFEST)
        name = item["relative_path"]
        if not valid_logical_path(name):
            raise PackSwitchError(INVALID_MANIFEST)
        size = _bounded_int(item["size"], 0, MAX_FILE_BYTES)
        sha = _digest(item["sha256"], INVALID_MANIFEST)
        total += size
        checked.append((name, size, sha))
    names = [entry[0] for entry in checked]
    if len(set(names)) != len(names) or total > MAX_TOTAL_BYTES:
        raise PackSwitchError(INVALID_MANIFEST)
    return tuple(sorted(checked))


def _manifest_digest(document: Any) -> str:
    _parse_entries(document)
    return digest_bytes(_canonical(document))


def _verify_entries(base: Path, expected: Any) -> Tuple[str, ...]:
    entries = _parse_entries(expected)
    if not isinstance(base, Path) or not base.is_dir():
        return (MISSING_RETAINED,)
    try:
        actual = _read_entries(base, MAX_FILE_BYTES)
    except PackSwitchError as exc:
        return (exc.reason,)
    if actual != entries:
        return (STAGED_BYTES_CHANGED,)
    return ()


def digest_pack_source(source: Any) -> str:
    """Canonical SHA-256 digest of a read-only pack tree's file inventory."""
    root = _require_root(source, UNSAFE_SOURCE)
    return _manifest_digest(_entries_document(_read_entries(root, MAX_FILE_BYTES)))


def pack_key(pack_id: str) -> str:
    """Stable directory label: the human id never becomes a path component."""
    if type(pack_id) is not str:
        raise PackSwitchError(UNSAFE_SOURCE)
    validate_pack_id(pack_id)
    return "pack-" + hashlib.sha256(pack_id.encode("utf-8")).hexdigest()[:16]


def _validate_builtin_manifest(root: Path, pack_id: str) -> dict:
    """Same v1 checks as the offline checker, narrowed only to reserved ids."""
    manifest_path = _child(root, "manifest.json")
    try:
        raw = manifest_path.read_bytes()
    except OSError as exc:
        raise PackSwitchError(INVALID_MANIFEST) from exc
    if len(raw) > 16 * 1024:
        raise PackSwitchError(INVALID_MANIFEST)
    try:
        document = parse_bounded_document(raw)
    except BackupRecoveryError as exc:
        raise PackSwitchError(INVALID_MANIFEST) from exc
    if type(document) is not dict or _canonical(document) != raw:
        raise PackSwitchError(INVALID_MANIFEST)
    if set(document) != REQUIRED_FIELDS:
        raise PackSwitchError(INVALID_MANIFEST)
    for field, expected in (("manifest_version", MANIFEST_VERSION),
                            ("shell_api", HOST_API_MAJOR)):
        if type(document[field]) is not int or document[field] != expected:
            raise PackSwitchError(INVALID_MANIFEST)
    if document["id"] != pack_id or document["id"] not in BUILTIN_IDS:
        raise PackSwitchError(MANIFEST_ID_MISMATCH)
    try:
        _nonempty_string(document["name"], "name", 80)
        _nonempty_string(document["description"], "description", 240)
    except PackValidationError as exc:
        raise PackSwitchError(INVALID_MANIFEST) from exc
    if (document["kind"] != "presentation" or document["ui_engine"] != "qt-qml"
            or document["switch_strategy"] != "same-session"):
        raise PackSwitchError(INVALID_MANIFEST)
    if (type(document["permissions"]) is not list or document["permissions"]):
        raise PackSwitchError(INVALID_MANIFEST)
    capabilities = document["capabilities"]
    if (type(capabilities) is not list or not capabilities
            or any(type(cap) is not str or cap not in CAPABILITIES
                   for cap in capabilities)
            or len(set(capabilities)) != len(capabilities)):
        raise PackSwitchError(INVALID_MANIFEST)
    entrypoint = document["entrypoint"]
    if type(entrypoint) is not str:
        raise PackSwitchError(INVALID_MANIFEST)
    parts = entrypoint.split("/")
    if (len(parts) < 2 or parts[0] != "ui"
            or any(part in ("", ".", "..") for part in parts)
            or any(not ENTRY_COMPONENT.fullmatch(part) for part in parts[1:-1])
            or not ENTRY_FILE.fullmatch(parts[-1])):
        raise PackSwitchError(INVALID_MANIFEST)
    target = root
    for part in parts:
        target = _child(target, part)
    try:
        if not target.is_file():
            raise PackSwitchError(INVALID_MANIFEST)
        if target.stat().st_size > 1024 * 1024:
            raise PackSwitchError(FILE_TOO_LARGE)
    except OSError as exc:
        raise PackSwitchError(INVALID_MANIFEST) from exc
    return document


def _check_switch(result: Any, expected_id: Optional[str]) -> Tuple[str, ...]:
    if result is None or not getattr(result, "success", False):
        return (HOST_UNAVAILABLE if result is None else RECOVERY_REQUIRED,)
    if getattr(result, "active_id", None) != expected_id:
        return (RECOVERY_REQUIRED,)
    if getattr(result, "needs_recovery", False) or getattr(result, "recovered", False):
        return (RECOVERY_REQUIRED,)
    return ()


class PackSwitchTransaction:
    """One durable Shell Pack transition at a time, rooted in caller bytes."""

    def __init__(self, root: Any, catalog_root: Any, catalog: Any, host: Any = None):
        self._root = _require_root(root)
        self._catalog_root = _require_root(catalog_root)
        if not isinstance(catalog, Mapping):
            raise PackSwitchError(UNSAFE_SOURCE)
        if len(catalog) > MAX_CATALOG:
            raise PackSwitchError(CATALOG_LIMIT)
        copied = {}
        for pack_id, source in catalog.items():
            if type(pack_id) is not str or not isinstance(source, PackSource):
                raise PackSwitchError(UNSAFE_SOURCE)
            copied[pack_id] = source
        self._catalog = copied
        if host is not None and not callable(getattr(host, "switch", None)):
            raise PackSwitchError(HOST_UNAVAILABLE)
        self._host = host
        self._journal_path = _child(self._root, JOURNAL_NAME)
        self._pointer_path = _child(self._root, POINTER_NAME)
        self._staging_root = _child(self._root, STAGING_DIR)
        self._packs_root = _child(self._root, PACKS_DIR)

    @property
    def root(self) -> Path:
        return self._root

    def _ensure_layout(self) -> None:
        for directory in (self._packs_root, self._staging_root):
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise PackSwitchError(UNSAFE_ROOT) from exc
            if directory.is_symlink() or not directory.is_dir():
                raise PackSwitchError(UNSAFE_ROOT)

    def _read_journal(self) -> Optional[dict]:
        raw = _read_optional_canonical(self._journal_path, UNTRUSTED_STATE)
        if raw is None:
            return None
        if set(raw) != _JOURNAL_KEYS:
            raise PackSwitchError(UNTRUSTED_STATE)
        if type(raw["schema"]) is not int or raw["schema"] != SCHEMA:
            raise PackSwitchError(UNTRUSTED_STATE)
        generation = _bounded_int(raw["generation"], 0, MAX_GENERATION)
        if raw["state"] not in STATES:
            raise PackSwitchError(UNTRUSTED_STATE)
        nonce = raw["owner_nonce"]
        if type(nonce) is not str or _NONCE_RE.fullmatch(nonce) is None:
            raise PackSwitchError(UNTRUSTED_STATE)
        token = raw["token"]
        if token is not None and (type(token) is not str
                                  or _TOKEN_RE.fullmatch(token) is None):
            raise PackSwitchError(UNTRUSTED_STATE)
        _bounded_string(raw["target_pack"], 128)
        if raw["target_pack"]:
            validate_pack_id(raw["target_pack"])
        _digest(raw["target_digest"])
        previous = raw["previous_pack"]
        if type(previous) is not str:
            raise PackSwitchError(UNTRUSTED_STATE)
        if previous:
            validate_pack_id(previous)
        if raw["previous_digest"] is not None:
            _digest(raw["previous_digest"])
        for field in ("manifest", "previous_manifest"):
            if raw[field] is not None:
                _parse_entries(raw[field])
        retired = raw["retired_packs"]
        if type(retired) is not list or len(retired) > MAX_PACKS:
            raise PackSwitchError(UNTRUSTED_STATE)
        for entry in retired:
            _bounded_string(entry, 128)
            validate_pack_id(entry)
        return {
            "schema": SCHEMA, "generation": generation, "state": raw["state"],
            "owner_nonce": nonce, "token": token,
            "target_pack": raw["target_pack"], "target_digest": raw["target_digest"],
            "previous_pack": previous, "previous_digest": raw["previous_digest"],
            "manifest": raw["manifest"], "previous_manifest": raw["previous_manifest"],
            "retired_packs": tuple(retired), "reasons": _reasons(raw["reasons"]),
        }

    def _read_pointer(self) -> Optional[dict]:
        raw = _read_optional_canonical(self._pointer_path, POINTER_MISMATCH)
        if raw is None:
            return None
        if set(raw) != _POINTER_KEYS:
            raise PackSwitchError(UNTRUSTED_STATE)
        if type(raw["schema"]) is not int or raw["schema"] != SCHEMA:
            raise PackSwitchError(UNTRUSTED_STATE)
        validate_pack_id(_bounded_string(raw["pack_id"], 128))
        return {
            "pack_id": raw["pack_id"],
            "manifest_digest": _digest(raw["manifest_digest"]),
            "generation": _bounded_int(raw["generation"], 1, MAX_GENERATION),
        }

    def _quiet_state(self) -> str:
        try:
            journal = self._read_journal()
        except PackSwitchError:
            return STATE_UNKNOWN
        return journal["state"] if journal is not None else STATE_NONE

    def _quiet_generation(self) -> int:
        try:
            journal = self._read_journal()
        except PackSwitchError:
            return 0
        return journal["generation"] if journal is not None else 0

    def _result(self, state: str, status: str, reasons: Sequence[str] = (),
                generation: int = 0, token: str = "", digest: str = "") -> SwitchTxnResult:
        bounded = tuple(reasons)[:MAX_REASONS]
        return SwitchTxnResult(state, status, bounded, generation, token, digest)

    def _blocked(self, exc: PackSwitchError) -> SwitchTxnResult:
        return self._result(self._quiet_state(), BLOCKED, (exc.reason,),
                            self._quiet_generation())

    def _safe(self, method, *args, **kwargs) -> SwitchTxnResult:
        try:
            return method(*args, **kwargs)
        except PackSwitchError as exc:
            return self._blocked(exc)
        except OSError:
            return self._blocked(PackSwitchError(UNSAFE_ROOT))

    def prepare(self, target: str) -> SwitchTxnResult:
        return self._safe(self._prepare, target)

    def activate(self, token: str) -> SwitchTxnResult:
        return self._safe(self._activate, token)

    def rollback(self, token: str) -> SwitchTxnResult:
        return self._safe(self._rollback, token)

    def cleanup(self, token: str) -> SwitchTxnResult:
        return self._safe(self._cleanup, token)

    def inspect(self) -> SwitchSnapshot:
        try:
            journal = self._read_journal()
            pointer = self._read_pointer()
        except PackSwitchError as exc:
            return SwitchSnapshot(STATE_UNKNOWN, BLOCKED, (exc.reason,))
        if journal is None:
            status = OK if pointer is None else BLOCKED
            reasons = () if pointer is None else (POINTER_MISMATCH,)
            return SwitchSnapshot(STATE_NONE, status, reasons)
        reasons: Tuple[str, ...] = ()
        if journal["state"] == STATE_ACTIVE:
            if pointer is None or pointer["pack_id"] != journal["target_pack"]:
                reasons = (POINTER_MISMATCH,)
            else:
                digest = (_manifest_digest(journal["manifest"])
                          if journal["manifest"] is not None else "")
                if pointer["manifest_digest"] != digest:
                    reasons = (POINTER_MISMATCH,)
        return SwitchSnapshot(
            journal["state"], OK if not reasons else BLOCKED, reasons,
            journal["generation"], journal["token"], journal["target_pack"],
            journal["target_digest"], pointer["pack_id"] if pointer else None,
            pointer["manifest_digest"] if pointer else None,
            pointer["generation"] if pointer else None,
        )

    def _journal_fields(self, base: Optional[dict], generation: int, state: str,
                        *, target_pack: str, target_digest: str, previous_pack: str,
                        previous_digest: Optional[str], manifest: Optional[dict],
                        previous_manifest: Optional[dict], nonce: str,
                        token: Optional[str], retired: Sequence[str],
                        reasons: Sequence[str]) -> dict:
        return {
            "schema": SCHEMA, "generation": generation, "state": state,
            "owner_nonce": nonce, "token": token, "target_pack": target_pack,
            "target_digest": target_digest, "previous_pack": previous_pack,
            "previous_digest": previous_digest, "manifest": manifest,
            "previous_manifest": previous_manifest,
            "retired_packs": list(retired), "reasons": list(reasons),
        }

    def _write_journal(self, document: dict) -> None:
        _atomic_write(self._journal_path, _canonical(document))

    def _next(self, journal, steps: int) -> int:
        base = journal["generation"] if isinstance(journal, dict) else journal
        generation = (base or 0) + steps
        if generation > MAX_GENERATION:
            raise PackSwitchError(GENERATION_LIMIT)
        return generation

    def _path_for(self, pack_id: str, digest: str, retained: bool) -> Path:
        parent = self._packs_root if retained else self._staging_root
        candidate = _child(parent, "%s-%s" % (pack_key(pack_id), digest[:12]))
        return candidate

    def _clear_staging(self, keep: Optional[Path] = None) -> None:
        try:
            names = sorted(self._staging_root.iterdir())
        except FileNotFoundError:
            return
        except OSError as exc:
            raise PackSwitchError(UNSAFE_ROOT) from exc
        if len(names) > MAX_PACKS + 2:
            raise PackSwitchError(STALE_STAGING)
        for candidate in names:
            if keep is not None and os.path.normcase(os.path.normpath(str(candidate))) == \
                    os.path.normcase(os.path.normpath(str(keep))):
                continue
            _safe_rmtree(candidate, self._staging_root)

    def _retained(self, journal: Optional[dict],
                  pointer: Optional[dict]) -> Tuple[str, Optional[str], Optional[dict]]:
        if journal is None:
            if pointer is not None:
                raise PackSwitchError(POINTER_MISMATCH)
            return "", None, None
        state = journal["state"]
        if state == STATE_NEEDS_REVIEW:
            raise PackSwitchError(RECOVERY_REQUIRED)
        if state not in TERMINAL and state != STATE_ACTIVE:
            raise PackSwitchError(RECOVERY_REQUIRED)
        if state == STATE_ACTIVE:
            digest = (_manifest_digest(journal["manifest"])
                      if journal["manifest"] is not None else "")
            if not self._pointer_matches(pointer, journal["target_pack"], digest,
                                         journal["generation"]):
                raise PackSwitchError(POINTER_MISMATCH)
            return journal["target_pack"], digest, journal["manifest"]
        if not journal["previous_pack"]:
            if pointer is not None:
                raise PackSwitchError(POINTER_MISMATCH)
            return "", None, None
        expected = journal["previous_digest"] or journal["target_digest"]
        if (pointer is None or pointer["pack_id"] != journal["previous_pack"]
                or pointer["manifest_digest"] != expected
                or pointer["generation"] > journal["generation"]):
            raise PackSwitchError(POINTER_MISMATCH)
        return journal["previous_pack"], expected, journal["previous_manifest"]

    def _source_entries(self, source: PackSource) -> Tuple[dict, str, frozenset]:
        root = _require_root(source.source_root, UNSAFE_SOURCE)
        try:
            root.relative_to(self._catalog_root)
        except ValueError as exc:
            raise PackSwitchError(UNSAFE_SOURCE) from exc
        if root == self._catalog_root:
            raise PackSwitchError(UNSAFE_SOURCE)
        manifest_path = _child(root, "manifest.json")
        try:
            raw = manifest_path.read_bytes()
        except OSError as exc:
            raise PackSwitchError(INVALID_MANIFEST) from exc
        if len(raw) > 16 * 1024:
            raise PackSwitchError(INVALID_MANIFEST)
        try:
            document = parse_bounded_document(raw)
        except BackupRecoveryError as exc:
            raise PackSwitchError(INVALID_MANIFEST) from exc
        if type(document) is not dict or _canonical(document) != raw:
            raise PackSwitchError(INVALID_MANIFEST)
        if source.builtin:
            validated = _validate_builtin_manifest(root, source.pack_id)
            if validated["id"] != source.pack_id:
                raise PackSwitchError(MANIFEST_ID_MISMATCH)
        else:
            try:
                validated = validate_pack(root)
                metadata = safe_metadata_from_pack(root)
            except (PackValidationError, OSError) as exc:
                raise PackSwitchError(INVALID_MANIFEST) from exc
            if validated["id"] != source.pack_id or metadata.pack_id != source.pack_id:
                raise PackSwitchError(MANIFEST_ID_MISMATCH)
        capabilities = validated.get("capabilities")
        if (type(capabilities) is not list or not capabilities
                or any(type(value) is not str or value not in CAPABILITIES
                       for value in capabilities)):
            raise PackSwitchError(INVALID_MANIFEST)
        entries = _entries_document(_read_entries(root, MAX_FILE_BYTES))
        return entries, _manifest_digest(entries), frozenset(capabilities)

    def _require_host(self) -> None:
        if self._host is None or not callable(getattr(self._host, "switch", None)):
            raise PackSwitchError(HOST_UNAVAILABLE)

    def _host_capabilities(self) -> frozenset:
        self._require_host()
        allowed = getattr(self._host, "host_capabilities", None)
        if allowed is None:
            allowed = getattr(self._host, "capabilities", None)
        if not isinstance(allowed, frozenset):
            raise PackSwitchError(HOST_UNAVAILABLE)
        return allowed

    def _abort(self, journal: Optional[dict], reasons: Sequence[str],
               *, target: str = "", digest: str = "",
               previous_pack: str = "", previous_digest: Optional[str] = None,
               manifest: Optional[dict] = None,
               previous_manifest: Optional[dict] = None,
               nonce: str = "", token: Optional[str] = None) -> SwitchTxnResult:
        self._clear_staging()
        generation = self._next(journal, 1)
        document = self._journal_fields(
            journal, generation, STATE_ABORTED, target_pack=target or (
                journal["target_pack"] if journal else ""),
            target_digest=digest or (journal["target_digest"] if journal else "0" * 64),
            previous_pack=previous_pack, previous_digest=previous_digest,
            manifest=None, previous_manifest=previous_manifest,
            nonce=nonce or (journal["owner_nonce"] if journal else "nonce-" + "0" * 32),
            token=token, retired=journal["retired_packs"] if journal else (),
            reasons=reasons)
        self._write_journal(document)
        return self._result(STATE_ABORTED, BLOCKED, reasons, generation, "", digest)

    def _needs_review(self, journal: dict, reasons: Sequence[str]) -> SwitchTxnResult:
        generation = self._next(journal, 1)
        document = self._journal_fields(
            journal, generation, STATE_NEEDS_REVIEW,
            target_pack=journal["target_pack"], target_digest=journal["target_digest"],
            previous_pack=journal["previous_pack"],
            previous_digest=journal["previous_digest"],
            manifest=journal["manifest"], previous_manifest=journal["previous_manifest"],
            nonce=journal["owner_nonce"], token=journal["token"],
            retired=journal["retired_packs"], reasons=reasons)
        self._write_journal(document)
        return self._result(STATE_NEEDS_REVIEW, BLOCKED, reasons, generation,
                            journal["token"] or "", "")

    def _prepare(self, target: str) -> SwitchTxnResult:
        with _exclusive(self._root):
            journal = self._read_journal()
            pointer = self._read_pointer()
            previous_pack, previous_digest, previous_manifest = self._retained(
                journal, pointer)
            if type(target) is not str:
                raise PackSwitchError(UNSAFE_SOURCE)
            source = self._catalog.get(target)
            if source is None:
                raise PackSwitchError(UNSAFE_SOURCE)
            try:
                validate_pack_id(target, allow_builtin=source.builtin)
            except ShellPackSelectionError as exc:
                raise PackSwitchError(RESERVED_IMPERSONATION) from exc
            try:
                manifest, digest, caps = self._source_entries(source)
            except PackSwitchError as exc:
                return self._abort(
                    journal, (exc.reason,), target=target,
                    previous_pack=previous_pack, previous_digest=previous_digest,
                    previous_manifest=previous_manifest)
            if digest != source.expected_manifest_digest:
                return self._abort(
                    journal, (DIGEST_MISMATCH,), target=target, digest=digest,
                    previous_pack=previous_pack, previous_digest=previous_digest,
                    previous_manifest=previous_manifest)
            allowed = self._host_capabilities()
            # Capability approval is derived from the validated source manifest;
            # the pack never supplies its own host allowlist.
            if not caps or not caps.issubset(allowed):
                return self._abort(
                    journal, (CAPABILITY_DENIED,), target=target, digest=digest,
                    previous_pack=previous_pack, previous_digest=previous_digest,
                    previous_manifest=previous_manifest)

            self._ensure_layout()
            retained_count = sum(1 for item in self._packs_root.iterdir()
                                 if item.is_dir())
            if retained_count >= MAX_PACKS:
                raise PackSwitchError(PACK_LIMIT)
            staging = self._path_for(target, digest, False)
            if staging.exists() or staging.is_symlink():
                raise PackSwitchError(STALE_STAGING)
            nonce = "nonce-" + os.urandom(16).hex()
            ledger = PackSwitchLedger(previous_pack or None)
            token = ledger.prepare(target)
            generation = self._next(journal, 1)
            opening = self._journal_fields(
                journal, generation, STATE_PREPARING, target_pack=target,
                target_digest=digest, previous_pack=previous_pack,
                previous_digest=previous_digest, manifest=None,
                previous_manifest=previous_manifest, nonce=nonce, token=token,
                retired=journal["retired_packs"] if journal else (), reasons=())
            self._write_journal(opening)  # durable before the first copy

            entries = _parse_entries(manifest)
            problems = self._copy_staged(source.source_root, staging, entries)
            if problems:
                return self._abort(
                    opening, problems, target=target, digest=digest,
                    previous_pack=previous_pack, previous_digest=previous_digest,
                    previous_manifest=previous_manifest, nonce=nonce, token=token)
            if _verify_entries(staging, manifest):
                return self._abort(
                    opening, (STAGED_BYTES_CHANGED,), target=target, digest=digest,
                    previous_pack=previous_pack, previous_digest=previous_digest,
                    previous_manifest=previous_manifest, nonce=nonce, token=token)
            prepared = self._next(opening, 1)
            document = self._journal_fields(
                opening, prepared, STATE_PREPARED, target_pack=target,
                target_digest=digest, previous_pack=previous_pack,
                previous_digest=previous_digest, manifest=manifest,
                previous_manifest=previous_manifest, nonce=nonce, token=token,
                retired=opening["retired_packs"], reasons=())
            self._write_journal(document)
            return self._result(STATE_PREPARED, OK, (), prepared, token, digest)

    def _copy_staged(self, source_root: Path, staging: Path,
                     entries: Sequence[Tuple[str, int, str]]) -> Tuple[str, ...]:
        try:
            staging.mkdir(parents=False, exist_ok=False)
            for name, size, expected in entries:
                relative = staging.joinpath(*name.split("/"))
                if not contained(relative, staging):
                    raise PackSwitchError(UNSAFE_STAGED_FILE)
                relative.parent.mkdir(parents=True, exist_ok=True)
                incoming_path = source_root.joinpath(*name.split("/"))
                if not contained(incoming_path, source_root):
                    raise PackSwitchError(UNSAFE_SOURCE)
                sha = hashlib.sha256()
                written = 0
                with incoming_path.open("rb") as incoming, relative.open("wb") as outgoing:
                    while True:
                        chunk = incoming.read(_CHUNK)
                        if not chunk:
                            break
                        outgoing.write(chunk)
                        sha.update(chunk)
                        written += len(chunk)
                    outgoing.flush()
                    os.fsync(outgoing.fileno())
                if written != size or sha.hexdigest() != expected:
                    raise PackSwitchError(STAGED_BYTES_CHANGED)
            return ()
        except PackSwitchError as exc:
            return (exc.reason,)
        except OSError:
            return (UNSAFE_STAGED_FILE,)

    def _pointer_matches(self, pointer: Optional[dict], pack_id: str,
                         digest: str, generation: int) -> bool:
        return (pointer is not None and pointer["pack_id"] == pack_id
                and pointer["manifest_digest"] == digest
                and pointer["generation"] <= generation)

    def _write_pointer(self, pack_id: str, digest: str, generation: int) -> None:
        current = self._read_pointer()
        if current is not None and generation <= current["generation"]:
            raise PackSwitchError(POINTER_MISMATCH)
        document = {
            "schema": SCHEMA, "pack_id": validate_pack_id(pack_id),
            "manifest_digest": _digest(digest),
            "generation": _bounded_int(generation, 1, MAX_GENERATION),
        }
        _atomic_write(self._pointer_path, _canonical(document))

    def _remove_pointer(self) -> None:
        try:
            self._pointer_path.unlink()
            _fsync_dir(self._root)
        except OSError as exc:
            raise PackSwitchError(POINTER_FAILED) from exc

    def _promote(self, staging: Path, retained: Path, manifest: dict) -> bool:
        """Move staged bytes into packs; reuse an already retained pack."""
        if retained.exists() or retained.is_symlink():
            if _verify_entries(retained, manifest):
                raise PackSwitchError(STAGED_BYTES_CHANGED)
            self._clear_staging(keep=None)
            return False
        os.replace(staging, retained)
        _fsync_dir(self._packs_root)
        return True

    def _undo_promote(self, staging: Path, retained: Path) -> None:
        if retained.is_dir() and not retained.is_symlink():
            os.replace(retained, staging)
            _fsync_dir(self._packs_root)
            _fsync_dir(self._staging_root)

    def _restore_host(self, previous_pack: str) -> Tuple[str, ...]:
        if self._host is None:
            return (HOST_UNAVAILABLE,)
        try:
            if previous_pack:
                result = self._host.switch(previous_pack)
                expected: Optional[str] = previous_pack
            else:
                result = self._host.stop()
                expected = None
        except Exception:
            return (HOST_ACTIVATION_FAILED,)
        problems = _check_switch(result, expected)
        return (HOST_RESTORE_FAILED,) if problems else ()

    def _activate(self, token: str) -> SwitchTxnResult:
        with _exclusive(self._root):
            journal = self._read_journal()
            if journal is None or journal["state"] != STATE_PREPARED:
                raise PackSwitchError(RECOVERY_REQUIRED)
            if type(token) is not str or token != journal["token"]:
                raise PackSwitchError(STALE_TOKEN)
            manifest = journal["manifest"]
            if manifest is None or _manifest_digest(manifest) != journal["target_digest"]:
                raise PackSwitchError(UNTRUSTED_STATE)
            staging = self._path_for(journal["target_pack"], journal["target_digest"], False)
            problems = _verify_entries(staging, manifest)
            if problems:
                return self._abort(
                    journal, problems, nonce=journal["owner_nonce"], token=token)
            digest = journal["target_digest"]
            pointer = self._read_pointer()
            previous = journal["previous_pack"]
            expected_previous_digest = journal["previous_digest"] or ""
            if previous:
                if not self._pointer_matches(
                        pointer, previous, expected_previous_digest,
                        journal["generation"] + 1):
                    raise PackSwitchError(POINTER_MISMATCH)
            elif pointer is not None:
                raise PackSwitchError(POINTER_MISMATCH)

            self._require_host()
            activating = self._next(journal, 1)
            opening = self._journal_fields(
                journal, activating, STATE_ACTIVATING,
                target_pack=journal["target_pack"], target_digest=digest,
                previous_pack=previous, previous_digest=journal["previous_digest"],
                manifest=manifest, previous_manifest=journal["previous_manifest"],
                nonce=journal["owner_nonce"], token=token,
                retired=journal["retired_packs"], reasons=())
            self._write_journal(opening)  # durable before the host call
            try:
                result = self._host.switch(journal["target_pack"])
            except Exception:
                result = None
            problems = _check_switch(result, journal["target_pack"])
            if problems:
                if result is not None and getattr(result, "needs_recovery", False):
                    return self._needs_review(opening, (RECOVERY_REQUIRED,))
                restore_problems = self._restore_host(previous)
                if restore_problems:
                    return self._needs_review(opening, restore_problems)
                return self._abort(
                    opening, (HOST_ACTIVATION_FAILED,), nonce=journal["owner_nonce"],
                    token=token)

            retained = self._path_for(journal["target_pack"], digest, True)
            moved = False
            try:
                moved = self._promote(staging, retained, manifest)
            except (OSError, PackSwitchError) as exc:
                reason = exc.reason if isinstance(exc, PackSwitchError) else UNSAFE_ROOT
                restore_problems = self._restore_host(previous)
                if restore_problems:
                    return self._needs_review(opening, restore_problems)
                return self._abort(opening, (reason,), nonce=journal["owner_nonce"],
                                   token=token)
            try:
                self._write_pointer(journal["target_pack"], digest,
                                    self._next(opening, 1))
            except (PackSwitchError, OSError) as exc:
                reason = exc.reason if isinstance(exc, PackSwitchError) else POINTER_FAILED
                try:
                    if moved:
                        self._undo_promote(staging, retained)
                except OSError:
                    return self._needs_review(opening, (reason,))
                restore_problems = self._restore_host(previous)
                if restore_problems:
                    return self._needs_review(opening, restore_problems)
                return self._abort(opening, (reason,), nonce=journal["owner_nonce"],
                                   token=token)

            ledger = PackSwitchLedger(previous or None)
            if ledger.prepare(journal["target_pack"]) != token:
                raise PackSwitchError(STALE_TOKEN)
            ledger.commit(token)
            active = self._next(opening, 2)
            retired = list(journal["retired_packs"])
            if previous and previous not in retired and len(retired) < MAX_PACKS:
                retired.append(previous)
            final = self._journal_fields(
                opening, active, STATE_ACTIVE,
                target_pack=journal["target_pack"], target_digest=digest,
                previous_pack=previous, previous_digest=journal["previous_digest"],
                manifest=manifest, previous_manifest=journal["previous_manifest"],
                nonce=journal["owner_nonce"], token=token,
                retired=retired, reasons=())
            self._write_journal(final)
            return self._result(STATE_ACTIVE, OK, (), active, token, digest)

    def _rollback(self, token: str) -> SwitchTxnResult:
        with _exclusive(self._root):
            journal = self._read_journal()
            if journal is None or journal["state"] != STATE_ACTIVE:
                raise PackSwitchError(RECOVERY_REQUIRED)
            if type(token) is not str or token != journal["token"]:
                raise PackSwitchError(STALE_TOKEN)
            manifest = journal["manifest"]
            if manifest is None:
                raise PackSwitchError(UNTRUSTED_STATE)
            digest = _manifest_digest(manifest)
            pointer = self._read_pointer()
            if not self._pointer_matches(pointer, journal["target_pack"], digest,
                                         journal["generation"]):
                raise PackSwitchError(POINTER_MISMATCH)
            previous = journal["previous_pack"]
            previous_digest = journal["previous_digest"]
            if previous:
                retained = self._path_for(
                    previous, previous_digest or digest, True)
                if not retained.is_dir() or retained.is_symlink():
                    raise PackSwitchError(MISSING_RETAINED)
                if journal["previous_manifest"] is not None:
                    problems = _verify_entries(retained, journal["previous_manifest"])
                    if problems:
                        return self._needs_review(journal, problems)

            self._require_host()
            rolling = self._next(journal, 1)
            self._write_journal(self._journal_fields(
                journal, rolling, STATE_ROLLING_BACK,
                target_pack=journal["target_pack"], target_digest=digest,
                previous_pack=previous, previous_digest=previous_digest,
                manifest=manifest, previous_manifest=journal["previous_manifest"],
                nonce=journal["owner_nonce"], token=token,
                retired=journal["retired_packs"], reasons=()))
            try:
                result = (self._host.switch(previous) if previous else self._host.stop())
                expected: Optional[str] = previous if previous else None
            except Exception:
                result = None
                expected = previous if previous else None
            problems = _check_switch(result, expected)
            if problems:
                return self._needs_review(journal, (RECOVERY_REQUIRED,))

            try:
                if previous:
                    self._write_pointer(previous, previous_digest or digest,
                                        self._next(rolling, 1))
                else:
                    self._remove_pointer()
            except (PackSwitchError, OSError):
                restore_problems = self._restore_host(journal["target_pack"])
                if restore_problems:
                    return self._needs_review(journal, restore_problems)
                return self._abort(journal, (POINTER_FAILED,),
                                   nonce=journal["owner_nonce"], token=token)

            ledger = PackSwitchLedger(previous or None)
            if ledger.prepare(journal["target_pack"]) != token:
                raise PackSwitchError(STALE_TOKEN)
            ledger.rollback(token)
            self._clear_staging()
            final_generation = self._next(rolling, 2)
            self._write_journal(self._journal_fields(
                journal, final_generation, STATE_ROLLED_BACK,
                target_pack=journal["target_pack"], target_digest=digest,
                previous_pack=previous, previous_digest=previous_digest,
                manifest=manifest, previous_manifest=journal["previous_manifest"],
                nonce=journal["owner_nonce"], token=token,
                retired=journal["retired_packs"], reasons=()))
            return self._result(STATE_ROLLED_BACK, OK, (), final_generation,
                                token, previous_digest or digest)

    def _cleanup(self, token: str) -> SwitchTxnResult:
        with _exclusive(self._root):
            journal = self._read_journal()
            if journal is None or journal["state"] not in TERMINAL:
                raise PackSwitchError(RECOVERY_REQUIRED)
            if journal["token"] is None or type(token) is not str or token != journal["token"]:
                raise PackSwitchError(STALE_TOKEN)
            self._ensure_layout()
            for candidate in self._root.iterdir():
                if candidate.name.startswith(_TEMP_PREFIX) and candidate.suffix == ".tmp":
                    if candidate.is_dir():
                        _safe_rmtree(candidate, self._root)
                    else:
                        candidate.unlink()
            keep = (self._path_for(journal["target_pack"], journal["target_digest"],
                                   False)
                    if journal["target_pack"] else None)
            self._clear_staging(keep=keep)
            for pack_id in journal["retired_packs"]:
                release = getattr(self._host, "release_inactive", None)
                if release is not None:
                    try:
                        released = release(pack_id)
                    except Exception:
                        released = False
                    if released is not False:
                        continue
                    return self._needs_review(journal, (RELEASE_FAILED,))
            generation = self._next(journal, 1)
            self._write_journal(self._journal_fields(
                journal, generation, STATE_CLEAN,
                target_pack=journal["target_pack"], target_digest=journal["target_digest"],
                previous_pack=journal["previous_pack"],
                previous_digest=journal["previous_digest"],
                manifest=journal["manifest"],
                previous_manifest=journal["previous_manifest"],
                nonce=journal["owner_nonce"], token=None, retired=(), reasons=()))
            return self._result(STATE_CLEAN, OK, (), generation)

    def recover(self, owner_nonce: str) -> SwitchTxnResult:
        """Supervisor-only decision from durable bytes; rotates a stale lock."""
        try:
            journal = self._read_journal()
        except PackSwitchError as exc:
            return self._result(STATE_UNKNOWN, BLOCKED, (exc.reason,))
        if journal is None:
            return self._result(STATE_NONE, OK, (NO_TRANSACTION,))
        if type(owner_nonce) is not str or owner_nonce != journal["owner_nonce"]:
            return self._result(journal["state"], BLOCKED, (STALE_NONCE,),
                                journal["generation"])
        if journal["state"] == STATE_NEEDS_REVIEW:
            return self._result(STATE_NEEDS_REVIEW, BLOCKED, (RECOVERY_REQUIRED,),
                                journal["generation"], journal["token"] or "")
        with _exclusive(self._root, owner_nonce=owner_nonce):
            try:
                pointer = self._read_pointer()
            except PackSwitchError as exc:
                return self._result(STATE_UNKNOWN, BLOCKED, (exc.reason,),
                                    journal["generation"])
            state = journal["state"]
            digest = (_manifest_digest(journal["manifest"])
                      if journal["manifest"] is not None else journal["target_digest"])
            if state in (STATE_PREPARING, STATE_PREPARED, STATE_ACTIVATING):
                if pointer is None:
                    aborted = self._abort(
                        journal, (STAGING_ABORTED,), nonce=owner_nonce,
                        token=journal["token"])
                    return self._result(STATE_ABORTED, OK, (STAGING_ABORTED,),
                                        aborted.generation)
                if (state == STATE_ACTIVATING and journal["manifest"] is not None
                        and self._pointer_matches(
                            pointer, journal["target_pack"], digest,
                            journal["generation"] + 1)):
                    retained = self._path_for(
                        journal["target_pack"], digest, True)
                    if not _verify_entries(retained, journal["manifest"]):
                        self._clear_staging()
                        generation = self._next(journal, 1)
                        self._write_journal(self._journal_fields(
                            journal, generation, STATE_ACTIVE,
                            target_pack=journal["target_pack"], target_digest=digest,
                            previous_pack=journal["previous_pack"],
                            previous_digest=journal["previous_digest"],
                            manifest=journal["manifest"],
                            previous_manifest=journal["previous_manifest"],
                            nonce=owner_nonce, token=journal["token"],
                            retired=journal["retired_packs"], reasons=()))
                        return self._result(STATE_ACTIVE, OK, (ACTIVE_CONFIRMED,),
                                            generation, journal["token"] or "", digest)
                return self._result(STATE_NEEDS_REVIEW, BLOCKED, (POINTER_MISMATCH,),
                                    journal["generation"])
            if state == STATE_ROLLING_BACK:
                previous = journal["previous_pack"]
                if previous:
                    expected = journal["previous_digest"] or ""
                    matches = self._pointer_matches(
                        pointer, previous, expected, journal["generation"] + 1)
                else:
                    matches = pointer is None
                if not matches:
                    return self._result(STATE_NEEDS_REVIEW, BLOCKED,
                                        (POINTER_MISMATCH,), journal["generation"])
                self._clear_staging()
                generation = self._next(journal, 1)
                self._write_journal(self._journal_fields(
                    journal, generation, STATE_ROLLED_BACK,
                    target_pack=journal["target_pack"], target_digest=digest,
                    previous_pack=previous, previous_digest=journal["previous_digest"],
                    manifest=journal["manifest"],
                    previous_manifest=journal["previous_manifest"],
                    nonce=owner_nonce, token=journal["token"],
                    retired=journal["retired_packs"], reasons=()))
                return self._result(STATE_ROLLED_BACK, OK, (), generation,
                                    journal["token"] or "")
            if state == STATE_ACTIVE:
                if not self._pointer_matches(pointer, journal["target_pack"], digest,
                                             journal["generation"]):
                    return self._result(STATE_NEEDS_REVIEW, BLOCKED,
                                        (POINTER_MISMATCH,), journal["generation"])
                return self._result(STATE_ACTIVE, OK, (ACTIVE_CONFIRMED,),
                                    journal["generation"], journal["token"] or "", digest)
            if state in (STATE_ABORTED, STATE_ROLLED_BACK, STATE_CLEAN):
                if state != STATE_CLEAN:
                    self._clear_staging()
                return self._result(state, OK, (), journal["generation"],
                                    journal["token"] or "")
            return self._result(STATE_UNKNOWN, BLOCKED, (UNTRUSTED_STATE,),
                                journal["generation"])


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Read-only CLI: ``inspect`` and supervisor-only ``recover`` only."""
    parser = argparse.ArgumentParser(
        prog="python -m canopy_features.shell_packs.switch_transaction",
        description="Caller-rooted Shell Pack transaction; no host adapter is loaded.",
    )
    parser.add_argument("--root", required=True, help="existing caller-owned root")
    parser.add_argument("action", choices=("inspect", "recover"))
    parser.add_argument("--owner-nonce", help="journal nonce for supervisor recover")
    args = parser.parse_args(argv)
    try:
        transaction = PackSwitchTransaction(args.root, args.root, {}, host=None)
        if args.action == "inspect":
            document = transaction.inspect().to_document()
            ok = document["status"] == OK
        else:
            result = transaction.recover(args.owner_nonce)
            document = result.to_document()
            ok = result.ok
    except PackSwitchError as exc:
        document = {"state": STATE_UNKNOWN, "status": BLOCKED,
                    "reasons": [exc.reason]}
        ok = False
    print(json.dumps(document, sort_keys=True, separators=(",", ":")))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
