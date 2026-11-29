"""Executable, caller-rooted software-source health transaction for LacOS.

This module really reads, hashes and stages digest-verified source evidence,
calls the merged read-only policy evaluators unchanged, publishes a canonical
per-ecosystem health pointer with an atomic replace, revokes/restores grants,
rolls back to a retained prior pointer and reconstructs interrupted state from
durable bytes under a single-writer lock and a supervisor nonce.

It never installs software, verifies a cryptographic signature, starts a
process, opens a socket, writes outside the caller root or claims real guest
acceptance. Every grant is advisory; ``guest_acceptance`` is always NOT_RUN.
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

from canopy_features.backup_recovery.contract import (
    BackupRecoveryError,
    MAX_DOC_BYTES,
    canonical_bytes,
    contained,
    digest_bytes,
    parse_bounded_document,
    safe_path,
    valid_logical_path,
)
from canopy_features.software_sources.capability_manifest import (
    CAPABILITIES_BY_ECOSYSTEM,
    ECOSYSTEMS,
    ECOSYSTEM_IDS,
    FORBIDDEN_CAPABILITIES,
    evaluate_manifest,
)
from canopy_features.software_sources.source_probe import (
    FACT_RULES,
    REQUIRED_FACT_KEYS,
    evaluate_probe,
)

__all__ = [
    "SourceHealthExecutor", "SourceHealthError", "HealthResult", "HealthSnapshot",
    "HealthEvidence", "SCHEMA", "STATES", "REASON_CODES", "digest_catalog",
    "source_key", "main", "JOURNAL_NAME", "POINTER_NAME", "LOCK_NAME",
    "INDEX_NAME", "STAGING_DIR", "HEALTH_DIR", "MAX_GENERATION",
]

SCHEMA = 1
JOURNAL_NAME = "source_health.json"
POINTER_NAME = "active_health.json"
LOCK_NAME = ".source_health.lock"
INDEX_NAME = "catalog_index.json"
STAGING_DIR = "staging"
HEALTH_DIR = "health"
_TEMP_PREFIX = ".source_health-"
_CHUNK = 64 * 1024
ZERO = "0" * 64

STATE_NONE = "NONE"
STATE_COLLECTING = "COLLECTING"
STATE_COLLECTED = "COLLECTED"
STATE_EVALUATING = "EVALUATING"
STATE_HEALTHY = "HEALTHY"
STATE_DEGRADED = "DEGRADED"
STATE_QUARANTINING = "QUARANTINING"
STATE_QUARANTINED = "QUARANTINED"
STATE_ROLLING_BACK = "ROLLING_BACK"
STATE_ROLLED_BACK = "ROLLED_BACK"
STATE_CLEAN = "CLEAN"
STATE_ABORTED = "ABORTED"
STATE_NEEDS_REVIEW = "NEEDS_REVIEW"
STATE_UNKNOWN = "UNKNOWN"
STATES = frozenset({
    STATE_NONE, STATE_COLLECTING, STATE_COLLECTED, STATE_EVALUATING,
    STATE_HEALTHY, STATE_DEGRADED, STATE_QUARANTINING, STATE_QUARANTINED,
    STATE_ROLLING_BACK, STATE_ROLLED_BACK, STATE_CLEAN, STATE_ABORTED,
    STATE_NEEDS_REVIEW, STATE_UNKNOWN,
})
TERMINAL = frozenset({STATE_ROLLED_BACK, STATE_ABORTED, STATE_CLEAN})
FROZEN = frozenset({STATE_NEEDS_REVIEW, STATE_UNKNOWN})
PUBLISHED = frozenset({STATE_HEALTHY, STATE_DEGRADED, STATE_QUARANTINED})

OK = "OK"
BLOCKED = "BLOCKED"
NOT_RUN = "NOT_RUN"

R_OK = "ok"
R_UNSAFE_ROOT = "unsafe-root"
R_UNSAFE_CATALOG = "unsafe-catalog"
R_CONCURRENT = "concurrent-source-health-owner"
R_UNTRUSTED = "untrusted-durable-state"
R_INVALID_INDEX = "invalid-catalog-index"
R_INDEX_DIGEST = "index-digest-mismatch"
R_CATALOG_DIGEST = "catalog-digest-mismatch"
R_INVALID_SOURCE = "invalid-source-manifest"
R_INVALID_ATTESTATION = "invalid-attestation"
R_OBS_DIGEST = "observations-digest-mismatch"
R_OBSERVER = "observer-not-allowed"
R_PROVENANCE = "provenance-unknown"
R_SIGNATURE = "signature-scheme-unknown"
R_FACTS = "facts-not-guest"
R_GUEST_CLAIM = "guest-execution-claimed"
R_STALE_TOKEN = "stale-token"
R_STALE_NONCE = "stale-owner-nonce"
R_POINTER_MISMATCH = "pointer-mismatch"
R_POINTER_FAILED = "pointer-publish-failed"
R_PROMOTE_FAILED = "promote-failed"
R_RESTORE_FAILED = "restore-failed"
R_MISSING_RETAINED = "missing-retained-snapshot"
R_QUARANTINE_FAILED = "quarantine-failed"
R_GENERATION_LIMIT = "generation-limit-exceeded"
R_CATALOG_BOUND = "catalog-bound-exceeded"
R_RETAINED_LIMIT = "retained-limit-exceeded"
R_STAGING_ABORTED = "staging-aborted"
R_NO_TRANSACTION = "no-transaction"
R_RESUMABLE = "resumable-transaction"

REASON_CODES = frozenset({
    R_OK, R_UNSAFE_ROOT, R_UNSAFE_CATALOG, R_CONCURRENT, R_UNTRUSTED,
    R_INVALID_INDEX, R_INDEX_DIGEST, R_CATALOG_DIGEST, R_INVALID_SOURCE,
    R_INVALID_ATTESTATION, R_OBS_DIGEST, R_OBSERVER, R_PROVENANCE,
    R_SIGNATURE, R_FACTS, R_GUEST_CLAIM, R_STALE_TOKEN, R_STALE_NONCE,
    R_POINTER_MISMATCH, R_POINTER_FAILED, R_PROMOTE_FAILED, R_RESTORE_FAILED,
    R_MISSING_RETAINED, R_QUARANTINE_FAILED, R_GENERATION_LIMIT,
    R_CATALOG_BOUND, R_RETAINED_LIMIT, R_STAGING_ABORTED, R_NO_TRANSACTION,
    R_RESUMABLE,
})

MAX_OBSERVATIONS = 4
MAX_OBSERVATION_BYTES = 64 * 1024
MAX_ECOSYSTEM_BYTES = 256 * 1024
MAX_CATALOG_TOTAL = 2 * 1024 * 1024
MAX_CATALOG_FILES = 40
MAX_RETAINED = 4
MAX_TEMP_FILES = 16
MAX_GENERATION = 1024
MAX_JOURNAL_BYTES = 8 * 1024 * 1024
MAX_REASONS = 16
MAX_REASON_BYTES = 64
MAX_FACT_KEYS = 16

_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_NONCE_RE = re.compile(r"nonce-[0-9a-f]{32}\Z")
_TOKEN_RE = re.compile(r"health-[0-9]{1,6}\Z")
_RUN_RE = re.compile(r"run-[0-9a-f]{28}(?:-[0-9a-f]{12})?\Z")
_OBSERVERS = frozenset(("guest-probe-readonly", "synthetic"))
_EVIDENCE = frozenset(("guest-readonly", "synthetic"))
_ENTRY_KEYS = frozenset({"status", "grants", "decision_digest"})
_JOURNAL_KEYS = frozenset({
    "schema", "generation", "state", "owner_nonce", "token", "run_id",
    "index_digest", "manifest_digest", "probe_digest",
    "previous_pointer_digest", "quarantined", "reasons",
})
_POINTER_KEYS = frozenset({
    "schema", "generation", "run_id", "snapshot_digest", "index_digest",
    "probe_digest", "ecosystems", "guest_acceptance",
})


class SourceHealthError(ValueError):
    """A bounded, fail-closed reason; no raw untrusted exception escapes."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class HealthEvidence:
    """One digest-verified ecosystem evidence snapshot (never a real grant)."""

    ecosystem: str
    provenance: str
    signature: str
    observations_digest: str
    facts: Mapping[str, bool]
    observer: str

    def to_document(self) -> dict:
        return {
            "ecosystem": self.ecosystem, "provenance": self.provenance,
            "signature": self.signature,
            "observations_digest": self.observations_digest,
            "facts": dict(self.facts), "observer": self.observer,
        }


@dataclass(frozen=True)
class HealthResult:
    state: str
    status: str
    reasons: Tuple[str, ...] = ()
    generation: int = 0
    token: str = ""
    owner_nonce: str = ""
    snapshot_digest: str = ""
    grants: Mapping[str, Tuple[str, ...]] = None  # type: ignore[assignment]
    guest_acceptance: str = NOT_RUN

    @property
    def ok(self) -> bool:
        return self.status == OK

    def to_document(self) -> dict:
        return {
            "state": self.state, "status": self.status,
            "reasons": list(self.reasons), "generation": self.generation,
            "token": self.token, "owner_nonce": self.owner_nonce,
            "snapshot_digest": self.snapshot_digest,
            "grants": {name: list(values)
                       for name, values in (self.grants or {}).items()},
            "guest_acceptance": self.guest_acceptance,
        }


@dataclass(frozen=True)
class HealthSnapshot:
    state: str
    status: str
    reasons: Tuple[str, ...] = ()
    generation: int = 0
    owner_nonce: str = ""
    index_digest: str = ""
    snapshot_digest: str = ""
    probe_digest: str = ""
    ecosystems: Mapping[str, str] = None  # type: ignore[assignment]
    guest_acceptance: str = NOT_RUN

    def to_document(self) -> dict:
        return {
            "state": self.state, "status": self.status,
            "reasons": list(self.reasons), "generation": self.generation,
            "owner_nonce": self.owner_nonce, "index_digest": self.index_digest,
            "snapshot_digest": self.snapshot_digest,
            "probe_digest": self.probe_digest,
            "ecosystems": dict(self.ecosystems or {}),
            "guest_acceptance": self.guest_acceptance,
        }


# Fault-injection seams. Tests patch these; production never needs a host
# adapter and no CLI command can reach a mutating operation through them.
def _pointer_publish_gate() -> None:
    """Called after the retained snapshot is ready and before the commit."""


def _restore_gate() -> None:
    """Called before a rollback restore; kept as a named, bounded seam."""


# --------------------------------------------------------------------------
# Bounded value helpers. Every untrusted value is projected or refused here.
# --------------------------------------------------------------------------

def _canonical(document: Any) -> bytes:
    try:
        return canonical_bytes(document)
    except BackupRecoveryError as exc:
        raise SourceHealthError(R_UNTRUSTED) from exc


def _digest(value: Any, reason: str = R_UNTRUSTED) -> str:
    if type(value) is not str or _DIGEST_RE.fullmatch(value) is None:
        raise SourceHealthError(reason)
    return value


def _bounded_int(value: Any, low: int, high: int) -> int:
    if type(value) is not int or isinstance(value, bool) or not low <= value <= high:
        raise SourceHealthError(R_UNTRUSTED)
    return value


def _bounded_string(value: Any, maximum: int) -> str:
    if type(value) is not str or len(value.encode("utf-8")) > maximum:
        raise SourceHealthError(R_UNTRUSTED)
    return value


def _reasons(values: Any) -> Tuple[str, ...]:
    if type(values) is not list or len(values) > MAX_REASONS:
        raise SourceHealthError(R_UNTRUSTED)
    result = []
    for value in values:
        if (type(value) is not str or value not in REASON_CODES
                or len(value.encode("utf-8")) > MAX_REASON_BYTES):
            raise SourceHealthError(R_UNTRUSTED)
        if value not in result:
            result.append(value)
    return tuple(result)


def _ecosystems(values: Any) -> Tuple[str, ...]:
    if type(values) is not list or len(values) > len(ECOSYSTEM_IDS):
        raise SourceHealthError(R_UNTRUSTED)
    result = []
    for value in values:
        if type(value) is not str or value not in ECOSYSTEM_IDS:
            raise SourceHealthError(R_UNTRUSTED)
        if value not in result:
            result.append(value)
    return tuple(result)


def _require_root(value: Any, reason: str = R_UNSAFE_ROOT) -> Path:
    candidate = safe_path(value)
    if candidate is None or candidate == Path(candidate.anchor):
        raise SourceHealthError(reason)
    try:
        if not candidate.is_dir():
            raise SourceHealthError(reason)
    except OSError as exc:
        raise SourceHealthError(reason) from exc
    return candidate


def _child(root: Path, name: str) -> Path:
    if type(name) is not str or not name or "\x00" in name:
        raise SourceHealthError(R_UNSAFE_ROOT)
    candidate = safe_path(root / name)
    if candidate is None or not contained(candidate, root):
        raise SourceHealthError(R_UNSAFE_ROOT)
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
        raise SourceHealthError(R_UNTRUSTED)
    descriptor, temporary = tempfile.mkstemp(
        prefix=_TEMP_PREFIX, suffix=".tmp", dir=str(path.parent))
    staged = Path(temporary)
    if not contained(staged, path.parent):
        os.close(descriptor)
        with contextlib.suppress(OSError):
            staged.unlink()
        raise SourceHealthError(R_UNSAFE_ROOT)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, path)
        _fsync_dir(path.parent)
    finally:
        with contextlib.suppress(OSError):
            staged.unlink()


def _parse_canonical(raw: bytes, reason: str) -> dict:
    if len(raw) > MAX_JOURNAL_BYTES:
        raise SourceHealthError(reason)
    try:
        document = parse_bounded_document(raw)
    except BackupRecoveryError as exc:
        raise SourceHealthError(reason) from exc
    if type(document) is not dict or _canonical(document) != raw:
        raise SourceHealthError(reason)
    return document


def _read_optional_canonical(path: Path, reason: str) -> Optional[dict]:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise SourceHealthError(reason) from exc
    return _parse_canonical(raw, reason)


@contextlib.contextmanager
def _exclusive(root: Path, owner_nonce: Optional[str] = None) -> Iterator[None]:
    """One writer per root via O_EXCL; recovery alone rotates a stale lock."""
    lock = _child(root, LOCK_NAME)
    rotated: Optional[Path] = None
    try:
        descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        if owner_nonce is None:
            raise SourceHealthError(R_CONCURRENT) from exc
        if type(owner_nonce) is not str or _NONCE_RE.fullmatch(owner_nonce) is None:
            raise SourceHealthError(R_STALE_NONCE) from exc
        rotated = _child(root, "%s.rotated-%s" % (LOCK_NAME, owner_nonce[6:14]))
        try:
            os.replace(lock, rotated)
            descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except OSError as rotate_error:
            with contextlib.suppress(OSError):
                rotated.unlink()
            raise SourceHealthError(R_CONCURRENT) from rotate_error
    except OSError as exc:
        raise SourceHealthError(R_UNSAFE_ROOT) from exc
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(str(os.getpid()).encode("ascii"))
            handle.flush()
            os.fsync(handle.fileno())
        yield
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()
        if rotated is not None:
            with contextlib.suppress(OSError):
                rotated.unlink()


# Win32 PROCESS_QUERY_LIMITED_INFORMATION / STILL_ACTIVE / ERROR_INVALID_PARAMETER
_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_NO_SUCH_PROCESS = 87


def _is_win32() -> bool:
    """Executor-local platform predicate.

    Tests patch this rather than ``os.name``: replacing ``os.name`` process-wide
    also changes pathlib's ``Path`` flavour, so ``safe_path`` starts
    instantiating ``WindowsPath`` and fails on Linux.  Keeping the predicate
    here confines the Windows branch to this module.
    """
    return os.name == "nt"


def _win32_kernel():
    """Return a configured kernel32 binding; the Win32 injection seam.

    Synthetic tests replace this function with a kernel stub, so no global
    ``ctypes.WinDLL`` patch and no host-platform mutation are needed.
    """
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (
        wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    # A Win32 HANDLE is pointer-sized; a c_int restype truncates it on
    # 64-bit hosts and falsely reports live owners as dead.
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = (
        wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    return kernel


def _win32_last_error() -> int:
    """Read the calling thread's Win32 last-error value.

    Separate seam because ``ctypes.get_last_error`` is absent on POSIX hosts;
    tests supply a deterministic value without touching ``os.name``.
    """
    import ctypes

    return ctypes.get_last_error()


def _pid_is_live(pid: int) -> bool:
    """Read-only process liveness; never signals or terminates the owner.

    ``os.kill(pid, 0)`` is destructive on Windows: it terminates the process
    with exit code 0 instead of merely probing it.  Query the kernel handle and
    exit code instead.  A failed query other than "no such process" is unknown,
    and unknown is reported live so a lock is never rotated out from under an
    owner we cannot prove is gone.
    """
    if _is_win32():
        # ctypes silently masks oversized integers into the DWORD PID argument;
        # reject them before a wrapped value can be mistaken for a dead owner.
        if type(pid) is not int or not 0 < pid <= 0xFFFFFFFF:
            return True
        import ctypes
        from ctypes import wintypes

        kernel = _win32_kernel()
        process = kernel.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return _win32_last_error() != _NO_SUCH_PROCESS
        try:
            code = wintypes.DWORD()
            ok = kernel.GetExitCodeProcess(process, ctypes.byref(code))
        finally:
            kernel.CloseHandle(process)
        # A failed query yields no trustworthy exit code.  The owner is then
        # unknown, which is never proof of death: fail closed and forbid the
        # supervisor from rotating this lock out from under it.
        if not ok:
            return True
        return code.value == _STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _lock_pid_is_dead(root: Path) -> bool:
    """True only for a lock whose recorded writer is proven gone by a probe."""
    lock = _child(root, LOCK_NAME)
    try:
        raw = lock.read_bytes()
    except OSError:
        return False
    if not raw or len(raw) > 32:
        return False
    try:
        pid = int(raw.decode("ascii").strip())
    except (UnicodeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        return not _pid_is_live(pid)
    except (OSError, ValueError, TypeError, OverflowError):
        return False


def _safe_rmtree(path: Path, parent: Path) -> None:
    if not contained(path, parent) or path.is_symlink():
        raise SourceHealthError(R_UNSAFE_ROOT)
    if path.exists():
        if not path.is_dir():
            raise SourceHealthError(R_UNSAFE_ROOT)
        shutil.rmtree(path)


def _walk_regular(base: Path, reason: str) -> Tuple[Tuple[str, int, str], ...]:
    collected = []
    total = 0
    per_ecosystem = {name: 0 for name in ECOSYSTEM_IDS}
    counts = {name: 0 for name in ECOSYSTEM_IDS}
    for current, directories, files in os.walk(str(base), followlinks=False):
        current_path = Path(current)
        if current_path != base and not contained(current_path, base):
            raise SourceHealthError(reason)
        for name in directories:
            candidate = current_path / name
            try:
                if candidate.is_symlink() or not candidate.is_dir():
                    raise SourceHealthError(reason)
            except OSError as exc:
                raise SourceHealthError(reason) from exc
        for name in files:
            candidate = current_path / name
            if not contained(candidate, base):
                raise SourceHealthError(reason)
            try:
                mode = candidate.lstat().st_mode
            except OSError as exc:
                raise SourceHealthError(reason) from exc
            if not stat.S_ISREG(mode):
                raise SourceHealthError(reason)
            relative = candidate.relative_to(base).as_posix()
            if relative == INDEX_NAME:
                continue
            if not valid_logical_path(relative):
                raise SourceHealthError(reason)
            parts = relative.split("/")
            if parts[0] not in ECOSYSTEM_IDS:
                raise SourceHealthError(reason)
            size = candidate.stat().st_size
            if size > MAX_DOC_BYTES:
                raise SourceHealthError(R_CATALOG_BOUND)
            if (len(parts) == 3 and parts[1] == "observations"
                    and size > MAX_OBSERVATION_BYTES):
                raise SourceHealthError(R_CATALOG_BOUND)
            total += size
            per_ecosystem[parts[0]] += size
            if total > MAX_CATALOG_TOTAL or per_ecosystem[parts[0]] > MAX_ECOSYSTEM_BYTES:
                raise SourceHealthError(R_CATALOG_BOUND)
            if len(parts) == 3 and parts[1] == "observations":
                counts[parts[0]] += 1
                if counts[parts[0]] > MAX_OBSERVATIONS:
                    raise SourceHealthError(R_CATALOG_BOUND)
            sha = hashlib.sha256()
            with candidate.open("rb") as handle:
                while True:
                    chunk = handle.read(_CHUNK)
                    if not chunk:
                        break
                    sha.update(chunk)
            collected.append((relative, size, sha.hexdigest()))
    if not collected or len(collected) > MAX_CATALOG_FILES:
        raise SourceHealthError(R_CATALOG_BOUND)
    return tuple(sorted(collected))


def _document_at(base: Path, relative: str, reason: str) -> dict:
    target = base
    for part in relative.split("/"):
        if not valid_logical_path(part):
            raise SourceHealthError(reason)
        target = _child(target, part)
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise SourceHealthError(reason) from exc
    if len(raw) > MAX_DOC_BYTES:
        raise SourceHealthError(R_CATALOG_BOUND)
    return _parse_canonical(raw, reason)


def _read_catalog(root: Any) -> Tuple[dict, bytes, str, Tuple[Tuple[str, int, str], ...]]:
    base = _require_root(root, R_UNSAFE_CATALOG)
    index_path = _child(base, INDEX_NAME)
    try:
        raw = index_path.read_bytes()
    except OSError as exc:
        raise SourceHealthError(R_INVALID_INDEX) from exc
    if len(raw) > MAX_DOC_BYTES:
        raise SourceHealthError(R_CATALOG_BOUND)
    document = _parse_canonical(raw, R_INVALID_INDEX)
    if set(document) != {"schema", "ecosystems", "entries"}:
        raise SourceHealthError(R_INVALID_INDEX)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise SourceHealthError(R_INVALID_INDEX)
    if (type(document["ecosystems"]) is not list
            or tuple(document["ecosystems"]) != ECOSYSTEM_IDS):
        raise SourceHealthError(R_INVALID_INDEX)
    raw_entries = document["entries"]
    if type(raw_entries) is not list or len(raw_entries) > MAX_CATALOG_FILES:
        raise SourceHealthError(R_CATALOG_BOUND)
    names = set()
    entries = []
    for item in raw_entries:
        if (type(item) is not list or len(item) != 3
                or not valid_logical_path(item[0])):
            raise SourceHealthError(R_INVALID_INDEX)
        name, size, sha = item
        parts = name.split("/")
        if parts[0] not in ECOSYSTEM_IDS or len(parts) not in (2, 3):
            raise SourceHealthError(R_INVALID_INDEX)
        if len(parts) == 2 and parts[1] not in ("source.json", "attestation.json"):
            raise SourceHealthError(R_INVALID_INDEX)
        if (len(parts) == 3 and (parts[1] != "observations"
                                 or not valid_logical_path(parts[2]))):
            raise SourceHealthError(R_INVALID_INDEX)
        if (type(size) is not int or isinstance(size, bool)
                or not 0 <= size <= MAX_DOC_BYTES):
            raise SourceHealthError(R_CATALOG_BOUND)
        _digest(sha, R_INVALID_INDEX)
        if name in names:
            raise SourceHealthError(R_INVALID_INDEX)
        names.add(name)
        entries.append((name, size, sha))
    entries = tuple(sorted(entries))
    if entries != tuple(sorted(tuple(item) for item in raw_entries)):
        raise SourceHealthError(R_INVALID_INDEX)
    for name in entries:
        if name[0].endswith("/source.json") or name[0].endswith("/attestation.json"):
            _document_at(base, name[0], R_INVALID_INDEX)
    actual = _walk_regular(base, R_UNSAFE_CATALOG)
    if actual != entries:
        raise SourceHealthError(R_CATALOG_DIGEST)
    for name in ECOSYSTEM_IDS:
        files = [item for item in entries if item[0].startswith(name + "/")]
        if (len([item for item in files if item[0].endswith("/source.json")]) != 1
                or len([item for item in files
                        if item[0].endswith("/attestation.json")]) != 1
                or not 1 <= len([item for item in files
                                 if "/observations/" in item[0]]) <= MAX_OBSERVATIONS):
            raise SourceHealthError(R_INVALID_INDEX)
    return document, raw, hashlib.sha256(raw).hexdigest(), entries


def digest_catalog(catalog_root: Any) -> str:
    """Canonical SHA-256 digest of a read-only, bounded evidence catalog."""
    return _read_catalog(catalog_root)[2]


def source_key(name: Any) -> str:
    """Stable path label derived only from an exact ecosystem id."""
    if type(name) is not str or name not in ECOSYSTEM_IDS:
        raise SourceHealthError(R_UNSAFE_CATALOG)
    return "source-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]


def _neutral_pointer() -> dict:
    return {
        "schema": SCHEMA, "generation": 0, "run_id": "",
        "snapshot_digest": ZERO, "index_digest": ZERO, "probe_digest": ZERO,
        "ecosystems": {
            name: {"status": "QUARANTINED", "grants": [], "decision_digest": ZERO}
            for name in ECOSYSTEM_IDS},
        "guest_acceptance": NOT_RUN,
    }


def _parse_pointer(document: Any, allow_zero: bool = False) -> dict:
    if type(document) is not dict or set(document) != _POINTER_KEYS:
        raise SourceHealthError(R_UNTRUSTED)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise SourceHealthError(R_UNTRUSTED)
    run_id = document["run_id"]
    if run_id != "" and (type(run_id) is not str
                         or _RUN_RE.fullmatch(run_id) is None):
        raise SourceHealthError(R_UNTRUSTED)
    generation = _bounded_int(document["generation"], 0 if allow_zero else 1,
                              MAX_GENERATION)
    _digest(document["snapshot_digest"])
    _digest(document["index_digest"])
    _digest(document["probe_digest"])
    raw = document["ecosystems"]
    if type(raw) is not dict or set(raw) != set(ECOSYSTEM_IDS):
        raise SourceHealthError(R_UNTRUSTED)
    ecosystems = {}
    for name in ECOSYSTEM_IDS:
        item = raw[name]
        if type(item) is not dict or set(item) != _ENTRY_KEYS:
            raise SourceHealthError(R_UNTRUSTED)
        if item["status"] not in ("HEALTHY", "QUARANTINED"):
            raise SourceHealthError(R_UNTRUSTED)
        grants = item["grants"]
        if (type(grants) is not list
                or len(grants) > len(CAPABILITIES_BY_ECOSYSTEM[name])):
            raise SourceHealthError(R_UNTRUSTED)
        allowed = CAPABILITIES_BY_ECOSYSTEM[name]
        for grant in grants:
            if type(grant) is not str or grant not in allowed:
                raise SourceHealthError(R_UNTRUSTED)
        if len(set(grants)) != len(grants):
            raise SourceHealthError(R_UNTRUSTED)
        ecosystems[name] = {
            "status": item["status"], "grants": tuple(grants),
            "decision_digest": _digest(item["decision_digest"]),
        }
    if document["guest_acceptance"] != NOT_RUN:
        raise SourceHealthError(R_UNTRUSTED)
    return {
        "schema": SCHEMA, "generation": generation, "run_id": run_id,
        "snapshot_digest": document["snapshot_digest"],
        "index_digest": document["index_digest"],
        "probe_digest": document["probe_digest"],
        "ecosystems": ecosystems, "guest_acceptance": NOT_RUN,
    }


def _read_pointer(path: Path, allow_zero: bool = False) -> Optional[dict]:
    document = _read_optional_canonical(path, R_UNTRUSTED)
    return _parse_pointer(document, allow_zero) if document is not None else None


def _parse_journal(document: Any) -> dict:
    if type(document) is not dict or set(document) != _JOURNAL_KEYS:
        raise SourceHealthError(R_UNTRUSTED)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise SourceHealthError(R_UNTRUSTED)
    generation = _bounded_int(document["generation"], 0, MAX_GENERATION)
    state = document["state"]
    if type(state) is not str or state not in STATES:
        raise SourceHealthError(R_UNTRUSTED)
    nonce = document["owner_nonce"]
    if type(nonce) is not str or _NONCE_RE.fullmatch(nonce) is None:
        raise SourceHealthError(R_UNTRUSTED)
    token = document["token"]
    if token is not None and (type(token) is not str
                              or _TOKEN_RE.fullmatch(token) is None):
        raise SourceHealthError(R_UNTRUSTED)
    run_id = document["run_id"]
    if run_id != "" and (type(run_id) is not str
                         or _RUN_RE.fullmatch(run_id) is None):
        raise SourceHealthError(R_UNTRUSTED)
    for field in ("index_digest", "manifest_digest", "probe_digest"):
        value = document[field]
        if value != "":
            _digest(value)
    previous = document["previous_pointer_digest"]
    if previous is not None:
        _digest(previous)
    return {
        "schema": SCHEMA, "generation": generation, "state": state,
        "owner_nonce": nonce, "token": token, "run_id": run_id,
        "index_digest": document["index_digest"],
        "manifest_digest": document["manifest_digest"],
        "probe_digest": document["probe_digest"],
        "previous_pointer_digest": previous,
        "quarantined": _ecosystems(document["quarantined"]),
        "reasons": _reasons(document["reasons"]),
    }


def _read_journal(path: Path) -> Optional[dict]:
    document = _read_optional_canonical(path, R_UNTRUSTED)
    return _parse_journal(document) if document is not None else None


def _observation_digest(entries: Sequence[Tuple[str, int, str]], name: str) -> str:
    selected = [[path, size, sha] for path, size, sha in entries
                if path.startswith(name + "/observations/")]
    return digest_bytes(canonical_bytes({"schema": SCHEMA, "entries": selected}))


def _parse_source(document: Any, name: str) -> dict:
    if (type(document) is not dict
            or set(document) != {"schema", "ecosystem", "declaration"}):
        raise SourceHealthError(R_INVALID_SOURCE)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise SourceHealthError(R_INVALID_SOURCE)
    if document["ecosystem"] != name:
        raise SourceHealthError(R_INVALID_SOURCE)
    declaration = document["declaration"]
    if (not isinstance(declaration, Mapping)
            or set(declaration) != {
                "enabled", "on_demand", "runtime_installed_by_default",
                "capabilities", "sources"}):
        raise SourceHealthError(R_INVALID_SOURCE)
    if type(declaration.get("enabled")) is not bool:
        raise SourceHealthError(R_INVALID_SOURCE)
    return dict(declaration)


def _parse_attestation(document: Any, name: str, expected_digest: str) -> HealthEvidence:
    if "guest_executed" in document:
        raise SourceHealthError(
            R_GUEST_CLAIM if document["guest_executed"] is True else R_INVALID_ATTESTATION)
    if (type(document) is not dict
            or set(document) != {
                "schema", "observer", "evidence_class", "provenance",
                "signature", "observations_digest", "facts"}):
        raise SourceHealthError(R_INVALID_ATTESTATION)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise SourceHealthError(R_INVALID_ATTESTATION)
    observer = document["observer"]
    if type(observer) is not str or observer not in _OBSERVERS:
        raise SourceHealthError(R_OBSERVER)
    evidence = document["evidence_class"]
    expected_evidence = "synthetic" if observer == "synthetic" else "guest-readonly"
    if (type(evidence) is not str or evidence not in _EVIDENCE
            or evidence != expected_evidence):
        raise SourceHealthError(R_INVALID_ATTESTATION)
    provenance = document["provenance"]
    if (type(provenance) is not str
            or provenance not in ECOSYSTEMS[name]["provenance"]):
        raise SourceHealthError(R_PROVENANCE)
    signature = document["signature"]
    if (type(signature) is not str
            or signature not in ECOSYSTEMS[name]["signatures"]):
        raise SourceHealthError(R_SIGNATURE)
    if document["observations_digest"] != expected_digest:
        raise SourceHealthError(R_OBS_DIGEST)
    facts = document["facts"]
    if (not isinstance(facts, Mapping) or len(facts) != len(REQUIRED_FACT_KEYS)
            or len(facts) > MAX_FACT_KEYS or set(facts) != REQUIRED_FACT_KEYS):
        raise SourceHealthError(R_INVALID_ATTESTATION)
    if any(type(value) is not bool for value in facts.values()):
        raise SourceHealthError(R_FACTS)
    return HealthEvidence(name, provenance, signature, expected_digest,
                          dict(facts), observer)


def _assemble_manifest(declarations: Mapping[str, Any]) -> dict:
    return {
        "schema_version": SCHEMA, "target": "lacos-guest",
        "no_core_mutation": True, "foreign_host_repo_mixing": False,
        "paid_tiers": False, "telemetry": False,
        "duplicate_always_on_services": False,
        "ecosystems": {name: declarations[name] for name in ECOSYSTEM_IDS},
    }


def _assemble_facts(evidence: Mapping[str, HealthEvidence]) -> dict:
    return {
        "schema_version": SCHEMA, "context": "guest",
        "evidence_class": (
            "synthetic" if next(iter(evidence.values())).observer == "synthetic"
            else "guest-readonly") if evidence else "synthetic",
        "guest_executed": False,
        "ecosystems": {
            name: dict(evidence[name].facts, provenance=evidence[name].provenance)
            for name in ECOSYSTEM_IDS},
    }


def _decision_digest(run_id: str, name: str, status: str, grants: Sequence[str],
                     reasons: Sequence[str], manifest_digest: str,
                     probe_digest: str) -> str:
    return digest_bytes(canonical_bytes({
        "schema": SCHEMA, "run_id": run_id, "ecosystem": name,
        "status": status, "grants": list(grants), "reasons": list(reasons),
        "manifest_digest": manifest_digest, "probe_digest": probe_digest,
    }))


def _pointer_document(run_id: str, generation: int, snapshot_digest: str,
                      index_digest: str, probe_digest: str,
                      decisions: Mapping[str, Tuple[str, Tuple[str, ...], str, Tuple[str, ...]]]) -> dict:
    ecosystems = {}
    for name in ECOSYSTEM_IDS:
        status, grants, decision, reasons = decisions[name]
        ecosystems[name] = {
            "status": status, "grants": list(grants),
            "decision_digest": decision,
        }
    return {
        "schema": SCHEMA, "generation": generation, "run_id": run_id,
        "snapshot_digest": snapshot_digest, "index_digest": index_digest,
        "probe_digest": probe_digest, "ecosystems": ecosystems,
        "guest_acceptance": NOT_RUN,
    }


class SourceHealthExecutor:
    """One bounded software-source health transaction at a time, in caller bytes."""

    def __init__(self, root: Any, catalog_root: Any, expected_index_digest: str):
        self._root = _require_root(root)
        self._catalog_root = _require_root(catalog_root, R_UNSAFE_CATALOG)
        _digest(expected_index_digest, R_INVALID_INDEX)
        self._expected = expected_index_digest
        self._journal_path = _child(self._root, JOURNAL_NAME)
        self._pointer_path = _child(self._root, POINTER_NAME)
        self._staging_root = _child(self._root, STAGING_DIR)
        self._health_root = _child(self._root, HEALTH_DIR)

    @property
    def root(self) -> Path:
        return self._root

    # -- bounded journal helpers -------------------------------------------

    def _ensure_layout(self) -> None:
        for directory in (self._health_root, self._staging_root):
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise SourceHealthError(R_UNSAFE_ROOT) from exc
            if directory.is_symlink() or not directory.is_dir():
                raise SourceHealthError(R_UNSAFE_ROOT)

    def _write_journal(self, document: dict) -> None:
        _atomic_write(self._journal_path, _canonical(document))

    @staticmethod
    def _next(journal: Optional[dict], steps: int) -> int:
        base = journal["generation"] if isinstance(journal, dict) else int(journal or 0)
        generation = base + steps
        if generation > MAX_GENERATION:
            raise SourceHealthError(R_GENERATION_LIMIT)
        return generation

    @staticmethod
    def _fields(base: Optional[dict], generation: int, state: str, *,
                nonce: str, token: Optional[str], run_id: str,
                index_digest: str, manifest_digest: str = "",
                probe_digest: str = "", previous: Optional[str] = None,
                quarantined: Sequence[str] = (),
                reasons: Sequence[str] = ()) -> dict:
        return {
            "schema": SCHEMA, "generation": generation, "state": state,
            "owner_nonce": nonce, "token": token, "run_id": run_id,
            "index_digest": index_digest,
            "manifest_digest": manifest_digest,
            "probe_digest": probe_digest,
            "previous_pointer_digest": previous,
            "quarantined": list(quarantined), "reasons": list(reasons),
        }

    def _quiet_state(self) -> str:
        try:
            journal = _read_journal(self._journal_path)
        except (SourceHealthError, OSError):
            return STATE_UNKNOWN
        return journal["state"] if journal is not None else STATE_NONE

    def _quiet_generation(self) -> int:
        try:
            journal = _read_journal(self._journal_path)
        except (SourceHealthError, OSError):
            return 0
        return journal["generation"] if journal is not None else 0

    @staticmethod
    def _result(state: str, status: str, reasons: Sequence[str] = (),
                generation: int = 0, token: str = "", nonce: str = "",
                snapshot: str = "", grants: Optional[Mapping] = None) -> HealthResult:
        bounded = tuple(dict.fromkeys(reasons))[:MAX_REASONS]
        return HealthResult(state, status, bounded, generation, token, nonce,
                            snapshot, dict(grants or {}), NOT_RUN)

    def _blocked(self, exc: SourceHealthError) -> HealthResult:
        return self._result(self._quiet_state(), BLOCKED, (exc.reason,),
                            self._quiet_generation())

    def _safe(self, method, *args, **kwargs) -> HealthResult:
        try:
            return method(*args, **kwargs)
        except SourceHealthError as exc:
            return self._blocked(exc)
        except OSError:
            return self._blocked(SourceHealthError(R_UNSAFE_ROOT))
        except (TypeError, ValueError, KeyError, UnicodeError):
            return self._blocked(SourceHealthError(R_UNTRUSTED))

    def _abort(self, journal: Optional[dict], reasons: Sequence[str], *,
               nonce: str = "", token: Optional[str] = None,
               run_id: str = "", index_digest: str = "",
               manifest_digest: str = "", probe_digest: str = "",
               previous: Optional[str] = None) -> HealthResult:
        with contextlib.suppress(OSError, SourceHealthError):
            self._clear_staging()
        generation = self._next(journal, 1)
        document = self._fields(
            journal, generation, STATE_ABORTED,
            nonce=nonce or (journal["owner_nonce"] if journal else
                            "nonce-" + "0" * 32),
            token=token if token is not None else (
                journal["token"] if journal else None),
            run_id=run_id or (journal["run_id"] if journal else ""),
            index_digest=index_digest or (
                journal["index_digest"] if journal else ""),
            manifest_digest=manifest_digest, probe_digest=probe_digest,
            previous=previous,
            quarantined=journal["quarantined"] if journal else (),
            reasons=reasons)
        try:
            self._write_journal(document)
        except SourceHealthError as exc:
            return self._result(STATE_UNKNOWN, BLOCKED, (exc.reason,), generation)
        return self._result(STATE_ABORTED, BLOCKED, reasons, generation)

    def _needs_review(self, journal: dict, reasons: Sequence[str]) -> HealthResult:
        generation = self._next(journal, 1)
        document = self._fields(
            journal, generation, STATE_NEEDS_REVIEW,
            nonce=journal["owner_nonce"], token=journal["token"],
            run_id=journal["run_id"], index_digest=journal["index_digest"],
            manifest_digest=journal["manifest_digest"],
            probe_digest=journal["probe_digest"],
            previous=journal["previous_pointer_digest"],
            quarantined=journal["quarantined"], reasons=reasons)
        self._write_journal(document)
        return self._result(STATE_NEEDS_REVIEW, BLOCKED, reasons, generation,
                            journal["token"] or "")

    # -- retained snapshot helpers -----------------------------------------

    def _retained_dir(self, run_id: str, snapshot_digest: str) -> Path:
        label = run_id + "-" + snapshot_digest[:12]
        return _child(self._health_root, label)

    def _clear_staging(self, keep: Optional[Path] = None) -> None:
        try:
            names = sorted(self._staging_root.iterdir())
        except FileNotFoundError:
            return
        except OSError as exc:
            raise SourceHealthError(R_UNSAFE_ROOT) from exc
        if len(names) > MAX_TEMP_FILES:
            raise SourceHealthError(R_STAGING_ABORTED)
        for candidate in names:
            if keep is not None and self._same_path(candidate, keep):
                continue
            _safe_rmtree(candidate, self._staging_root)

    @staticmethod
    def _same_path(left: Path, right: Path) -> bool:
        return (os.path.normcase(os.path.normpath(str(left)))
                == os.path.normcase(os.path.normpath(str(right))))

    def _snapshot_for(self, pointer: Optional[dict]) -> Tuple[bytes, str]:
        raw = (_canonical(pointer) if pointer is not None
               else _canonical(_neutral_pointer()))
        return raw, digest_bytes(raw)

    def _verify_retained(self, journal: dict, snapshot_digest: str) -> Path:
        retained = self._retained_dir(journal["run_id"], snapshot_digest)
        pointer_path = _child(retained, POINTER_NAME)
        try:
            raw = pointer_path.read_bytes()
        except OSError as exc:
            raise SourceHealthError(R_MISSING_RETAINED) from exc
        if digest_bytes(raw) != snapshot_digest:
            raise SourceHealthError(R_MISSING_RETAINED)
        expected = (journal["previous_pointer_digest"]
                    if journal["previous_pointer_digest"] is not None
                    else digest_bytes(_canonical(_neutral_pointer())))
        if digest_bytes(raw) != expected:
            raise SourceHealthError(R_MISSING_RETAINED)
        return retained

    def _pointer_matches_journal(self, pointer: Optional[dict], journal: dict,
                                 snapshot_digest: Optional[str] = None) -> bool:
        if pointer is None or pointer["run_id"] != journal["run_id"]:
            return False
        if pointer["generation"] > journal["generation"]:
            return False
        if snapshot_digest is not None and pointer["snapshot_digest"] != snapshot_digest:
            return False
        return True

    def _committed_pointer_matches(self, pointer: Optional[dict],
                                   journal: dict) -> bool:
        """Validate a pointer published by this run before the final journal write.

        A real interruption after the pointer replace leaves a pointer generation
        ahead of the journal. Generation ordering is therefore not a validity
        signal here: identity, digests, retained bytes and decision gates are.
        """
        if pointer is None or pointer["run_id"] != journal["run_id"]:
            return False
        if (pointer["index_digest"] != journal["index_digest"]
                or pointer["probe_digest"] != journal["probe_digest"]):
            return False
        if pointer["guest_acceptance"] != NOT_RUN:
            return False
        try:
            self._verify_retained(journal, pointer["snapshot_digest"])
        except SourceHealthError:
            return False
        for name in ECOSYSTEM_IDS:
            item = pointer["ecosystems"][name]
            if item["status"] == "HEALTHY":
                if item["decision_digest"] != _decision_digest(
                        journal["run_id"], name, "HEALTHY", item["grants"], (),
                        journal["manifest_digest"], journal["probe_digest"]):
                    return False
            elif item["status"] == "QUARANTINED":
                if item["grants"]:
                    return False
            else:
                return False
        if journal["state"] == STATE_QUARANTINING and not set(
                journal["quarantined"]).issubset({
                    name for name in ECOSYSTEM_IDS
                    if pointer["ecosystems"][name]["status"] == "QUARANTINED"}):
            return False
        return True

    def _recovery_generation(self, journal: dict, pointer: Optional[dict]) -> int:
        """The reconstructed journal must never trail a committed pointer."""
        if pointer is not None and pointer["generation"] >= journal["generation"]:
            return self._next(pointer, 1)
        return self._next(journal, 1)

    # -- public transitions -------------------------------------------------

    def prepare(self) -> HealthResult:
        return self._safe(self._prepare)

    def evaluate(self, token: str) -> HealthResult:
        return self._safe(self._evaluate, token)

    def quarantine(self, token: str, ecosystems: Sequence[str]) -> HealthResult:
        return self._safe(self._quarantine, token, ecosystems)

    def rollback(self, token: str) -> HealthResult:
        return self._safe(self._rollback, token)

    def cleanup(self, token: str) -> HealthResult:
        return self._safe(self._cleanup, token)

    def recover(self, owner_nonce: str) -> HealthResult:
        return self._safe(self._recover, owner_nonce)

    def inspect(self) -> HealthSnapshot:
        try:
            journal = _read_journal(self._journal_path)
            pointer = _read_pointer(self._pointer_path)
        except (SourceHealthError, OSError) as exc:
            reason = exc.reason if isinstance(exc, SourceHealthError) else R_UNSAFE_ROOT
            return HealthSnapshot(STATE_UNKNOWN, BLOCKED, (reason,))
        if journal is None:
            if pointer is not None:
                return HealthSnapshot(STATE_NONE, BLOCKED, (R_POINTER_MISMATCH,))
            return HealthSnapshot(STATE_NONE, OK)
        reasons: Tuple[str, ...] = ()
        if journal["state"] in PUBLISHED:
            if (pointer is None or pointer["run_id"] != journal["run_id"]
                    or pointer["generation"] > journal["generation"]):
                reasons = (R_POINTER_MISMATCH,)
            else:
                expected = {
                    name: ("QUARANTINED" if name in journal["quarantined"]
                           else "HEALTHY") for name in ECOSYSTEM_IDS}
                if journal["state"] == STATE_HEALTHY:
                    expected = {name: "HEALTHY" for name in ECOSYSTEM_IDS}
                actual = {name: pointer["ecosystems"][name]["status"]
                          for name in ECOSYSTEM_IDS}
                if actual != expected:
                    reasons = (R_POINTER_MISMATCH,)
        ecosystems = ({name: pointer["ecosystems"][name]["status"]
                       for name in ECOSYSTEM_IDS} if pointer is not None
                      else {name: "NOT_EVALUATED" for name in ECOSYSTEM_IDS})
        return HealthSnapshot(
            journal["state"], BLOCKED if reasons else OK, reasons,
            journal["generation"], journal["owner_nonce"],
            journal["index_digest"],
            pointer["snapshot_digest"] if pointer else "",
            pointer["probe_digest"] if pointer else "",
            ecosystems,
        )

    # -- prepare ------------------------------------------------------------

    def _prepare(self) -> HealthResult:
        with _exclusive(self._root):
            journal = _read_journal(self._journal_path)
            pointer = _read_pointer(self._pointer_path)
            if journal is None:
                if pointer is not None:
                    raise SourceHealthError(R_POINTER_MISMATCH)
            else:
                state = journal["state"]
                if state in FROZEN:
                    raise SourceHealthError(R_UNTRUSTED)
                if state not in TERMINAL:
                    raise SourceHealthError(R_RESUMABLE)
                if pointer is not None and pointer["generation"] > journal["generation"]:
                    raise SourceHealthError(R_POINTER_MISMATCH)
            _, _, index_digest, entries = _read_catalog(self._catalog_root)
            if index_digest != self._expected:
                raise SourceHealthError(R_INDEX_DIGEST)
            self._ensure_layout()
            if any(self._staging_root.iterdir()):
                raise SourceHealthError(R_RESUMABLE)
            if sum(1 for item in self._health_root.iterdir() if item.is_dir()) >= MAX_RETAINED:
                raise SourceHealthError(R_RETAINED_LIMIT)
            source_docs = {}
            attestation_docs = {}
            for name in ECOSYSTEM_IDS:
                source_docs[name] = _document_at(
                    self._catalog_root, name + "/source.json", R_INVALID_SOURCE)
                attestation_docs[name] = _document_at(
                    self._catalog_root, name + "/attestation.json",
                    R_INVALID_ATTESTATION)
            manifest_digest = digest_bytes(canonical_bytes({
                "schema": SCHEMA, "documents": source_docs}))
            probe_digest = digest_bytes(canonical_bytes({
                "schema": SCHEMA, "documents": attestation_docs}))

            _, prior_digest = self._snapshot_for(pointer)
            run_id = "run-" + index_digest[:28]
            nonce = "nonce-" + os.urandom(16).hex()
            token = "health-" + str((os.urandom(2)[0] * 257) % 1000000 + 1)
            opening = self._fields(
                journal, self._next(journal, 1), STATE_COLLECTING,
                nonce=nonce, token=token, run_id=run_id,
                index_digest=index_digest, manifest_digest=manifest_digest,
                probe_digest=probe_digest, previous=prior_digest if pointer else None)
            self._write_journal(opening)  # durable before the first copy
            staging = _child(self._staging_root, run_id)
            if staging.exists() or staging.is_symlink():
                return self._abort(opening, (R_RESUMABLE,), nonce=nonce, token=token,
                                   run_id=run_id, index_digest=index_digest,
                                   manifest_digest=manifest_digest,
                                   probe_digest=probe_digest,
                                   previous=opening["previous_pointer_digest"])
            try:
                staging.mkdir(parents=False, exist_ok=False)
                for relative, size, expected in entries:
                    source_path = self._catalog_root.joinpath(*relative.split("/"))
                    if not contained(source_path, self._catalog_root):
                        raise SourceHealthError(R_UNSAFE_CATALOG)
                    target = staging.joinpath(*relative.split("/"))
                    if not contained(target, staging):
                        raise SourceHealthError(R_UNSAFE_ROOT)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    sha = hashlib.sha256()
                    written = 0
                    with source_path.open("rb") as incoming, target.open("wb") as outgoing:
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
                        raise SourceHealthError(R_CATALOG_DIGEST)
            except (SourceHealthError, OSError) as exc:
                reason = exc.reason if isinstance(exc, SourceHealthError) else R_UNSAFE_ROOT
                return self._abort(opening, (reason,), nonce=nonce, token=token,
                                   run_id=run_id, index_digest=index_digest,
                                   manifest_digest=manifest_digest,
                                   probe_digest=probe_digest,
                                   previous=opening["previous_pointer_digest"])
            try:
                staged = _walk_regular(staging, R_UNSAFE_ROOT)
            except SourceHealthError as exc:
                return self._abort(opening, (exc.reason,), nonce=nonce, token=token,
                                   run_id=run_id, index_digest=index_digest,
                                   manifest_digest=manifest_digest,
                                   probe_digest=probe_digest,
                                   previous=opening["previous_pointer_digest"])
            if staged != entries:
                return self._abort(opening, (R_CATALOG_DIGEST,), nonce=nonce,
                                   token=token, run_id=run_id,
                                   index_digest=index_digest,
                                   manifest_digest=manifest_digest,
                                   probe_digest=probe_digest,
                                   previous=opening["previous_pointer_digest"])
            collected = self._fields(
                opening, self._next(opening, 1), STATE_COLLECTED,
                nonce=nonce, token=token, run_id=run_id,
                index_digest=index_digest, manifest_digest=manifest_digest,
                probe_digest=probe_digest,
                previous=opening["previous_pointer_digest"])
            self._write_journal(collected)
            return self._result(STATE_COLLECTED, OK, (), collected["generation"],
                                token, nonce)

    # -- evaluate -----------------------------------------------------------

    def _evaluate(self, token: str) -> HealthResult:
        with _exclusive(self._root):
            journal = _read_journal(self._journal_path)
            if (journal is None or type(token) is not str
                    or token != journal["token"]):
                raise SourceHealthError(R_STALE_TOKEN)
            if journal["state"] in FROZEN:
                raise SourceHealthError(R_UNTRUSTED)
            if journal["state"] != STATE_COLLECTED:
                raise SourceHealthError(R_STALE_TOKEN)
            _, _, index_digest, entries = _read_catalog(self._catalog_root)
            if index_digest != journal["index_digest"]:
                return self._abort(journal, (R_INDEX_DIGEST,))
            staging = _child(self._staging_root, journal["run_id"])
            try:
                staged = _walk_regular(staging, R_UNSAFE_ROOT)
            except SourceHealthError as exc:
                return self._abort(journal, (exc.reason,))
            if staged != tuple(entries):
                return self._abort(journal, (R_CATALOG_DIGEST,))

            try:
                declarations = {}
                evidence = {}
                for name in ECOSYSTEM_IDS:
                    source = _document_at(staging, name + "/source.json",
                                          R_INVALID_SOURCE)
                    declarations[name] = _parse_source(source, name)
                    attestation = _document_at(
                        staging, name + "/attestation.json", R_INVALID_ATTESTATION)
                    evidence[name] = _parse_attestation(
                        attestation, name, _observation_digest(staged, name))
                manifest = _assemble_manifest(declarations)
                report = evaluate_manifest(manifest)
                if not report.ok:
                    return self._abort(journal, (R_INVALID_SOURCE,))
                probe = evaluate_probe(report, _assemble_facts(evidence))
                if probe.guest_acceptance != NOT_RUN:
                    return self._needs_review(journal, (R_FACTS,))
            except SourceHealthError as exc:
                return self._abort(journal, (exc.reason,))

            decisions = {}
            blocked = []
            for decision in probe.decisions:
                name = decision.ecosystem
                ready = decision.status == "READY"
                status = "HEALTHY" if ready else "QUARANTINED"
                if not ready:
                    blocked.append(name)
                grants = tuple(sorted(decision.capabilities)) if ready else ()
                reasons = () if ready else tuple(decision.reasons)[:MAX_REASONS]
                decisions[name] = (status, grants, _decision_digest(
                    journal["run_id"], name, status, grants, reasons,
                    journal["manifest_digest"], journal["probe_digest"]), reasons)
            state = STATE_DEGRADED if blocked else STATE_HEALTHY

            pointer = _read_pointer(self._pointer_path)
            prior_raw, prior_digest = self._snapshot_for(pointer)
            evaluating = self._fields(
                journal, self._next(journal, 1), STATE_EVALUATING,
                nonce=journal["owner_nonce"], token=token,
                run_id=journal["run_id"], index_digest=journal["index_digest"],
                manifest_digest=journal["manifest_digest"],
                probe_digest=journal["probe_digest"],
                previous=journal["previous_pointer_digest"],
                quarantined=journal["quarantined"])
            self._write_journal(evaluating)  # durable before any publish
            retained = self._retained_dir(journal["run_id"], prior_digest)
            if retained.exists() or retained.is_symlink():
                self._verify_retained(journal, prior_digest)
            else:
                try:
                    retained.mkdir(parents=False, exist_ok=False)
                    _atomic_write(_child(retained, POINTER_NAME), prior_raw)
                    for relative, size, expected in staged:
                        target = retained.joinpath(*relative.split("/"))
                        if not contained(target, retained):
                            raise SourceHealthError(R_UNSAFE_ROOT)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        source = staging.joinpath(*relative.split("/"))
                        shutil.copyfile(source, target)
                        if target.stat().st_size != size:
                            raise SourceHealthError(R_CATALOG_DIGEST)
                        sha = hashlib.sha256(target.read_bytes()).hexdigest()
                        if sha != expected:
                            raise SourceHealthError(R_CATALOG_DIGEST)
                except (OSError, SourceHealthError) as exc:
                    reason = exc.reason if isinstance(exc, SourceHealthError) else R_PROMOTE_FAILED
                    with contextlib.suppress(OSError):
                        _safe_rmtree(retained, self._health_root)
                    return self._abort(evaluating, (reason,))
            try:
                _pointer_publish_gate()
                pointer_doc = _pointer_document(
                    journal["run_id"], self._next(evaluating, 2), prior_digest,
                    journal["index_digest"], journal["probe_digest"], decisions)
                _atomic_write(self._pointer_path, _canonical(pointer_doc))
            except (OSError, SourceHealthError) as exc:
                reason = (R_POINTER_FAILED if isinstance(exc, OSError)
                          else exc.reason)
                with contextlib.suppress(OSError):
                    _safe_rmtree(retained, self._health_root)
                return self._abort(evaluating, (reason,))
            try:
                final = self._fields(
                    evaluating, self._next(evaluating, 3), state,
                    nonce=journal["owner_nonce"], token=token,
                    run_id=journal["run_id"], index_digest=journal["index_digest"],
                    manifest_digest=journal["manifest_digest"],
                    probe_digest=journal["probe_digest"],
                    previous=journal["previous_pointer_digest"],
                    quarantined=tuple(blocked))
                self._write_journal(final)
            except SourceHealthError as exc:
                # The pointer is already durable; recover() rebuilds the journal.
                return self._result(STATE_EVALUATING, BLOCKED, (exc.reason,),
                                    evaluating["generation"], token,
                                    journal["owner_nonce"], prior_digest)
            grants = {name: values[1] for name, values in decisions.items()}
            return self._result(state, OK, (), final["generation"], token,
                                journal["owner_nonce"], prior_digest, grants)

    # -- quarantine ---------------------------------------------------------

    def _quarantine(self, token: str, ecosystems: Sequence[str]) -> HealthResult:
        with _exclusive(self._root):
            journal = _read_journal(self._journal_path)
            if (journal is None or type(token) is not str
                    or token != journal["token"]):
                raise SourceHealthError(R_STALE_TOKEN)
            if journal["state"] in FROZEN or journal["state"] not in PUBLISHED:
                raise SourceHealthError(R_UNTRUSTED)
            if type(ecosystems) not in (tuple, list):
                raise SourceHealthError(R_UNSAFE_CATALOG)
            names = tuple(ecosystems)
            if not names or any(type(name) is not str or name not in ECOSYSTEM_IDS
                                for name in names) or len(set(names)) != len(names):
                raise SourceHealthError(R_UNSAFE_CATALOG)
            pointer = _read_pointer(self._pointer_path)
            if pointer is None:
                raise SourceHealthError(R_POINTER_MISMATCH)
            self._verify_retained(journal, pointer["snapshot_digest"])
            if not self._pointer_matches_journal(pointer, journal,
                                                 pointer["snapshot_digest"]):
                raise SourceHealthError(R_POINTER_MISMATCH)
            old_pointer = _canonical(pointer)
            opening = self._fields(
                journal, self._next(journal, 1), STATE_QUARANTINING,
                nonce=journal["owner_nonce"], token=token,
                run_id=journal["run_id"], index_digest=journal["index_digest"],
                manifest_digest=journal["manifest_digest"],
                probe_digest=journal["probe_digest"],
                previous=journal["previous_pointer_digest"],
                quarantined=tuple(sorted(set(journal["quarantined"]) | set(names))))
            self._write_journal(opening)
            decisions = {}
            for name in ECOSYSTEM_IDS:
                item = pointer["ecosystems"][name]
                status = "QUARANTINED" if name in names else item["status"]
                grants = () if name in names else item["grants"]
                digest = (item["decision_digest"] if name not in names
                          else _decision_digest(
                              journal["run_id"], name, status, (),
                              (R_QUARANTINE_FAILED,), journal["manifest_digest"],
                              journal["probe_digest"]))
                decisions[name] = (status, grants, digest, ())
            try:
                new_pointer = _pointer_document(
                    journal["run_id"], self._next(opening, 1),
                    pointer["snapshot_digest"], pointer["index_digest"],
                    pointer["probe_digest"], decisions)
                _atomic_write(self._pointer_path, _canonical(new_pointer))
            except (OSError, SourceHealthError):
                try:
                    restored = _parse_pointer(json.loads(old_pointer.decode("utf-8")))
                    restored["generation"] = self._next(opening, 1)
                    _atomic_write(self._pointer_path, _canonical(restored))
                except (OSError, SourceHealthError, ValueError, UnicodeError):
                    return self._needs_review(opening, (R_RESTORE_FAILED,))
                return self._abort(opening, (R_QUARANTINE_FAILED,))
            final = self._fields(
                opening, self._next(opening, 2), STATE_QUARANTINED,
                nonce=journal["owner_nonce"], token=token,
                run_id=journal["run_id"], index_digest=journal["index_digest"],
                manifest_digest=journal["manifest_digest"],
                probe_digest=journal["probe_digest"],
                previous=journal["previous_pointer_digest"],
                quarantined=opening["quarantined"])
            try:
                self._write_journal(final)
            except SourceHealthError as exc:
                # The pointer is already durable; recover() rebuilds the journal
                # with a generation above it and no grants are returned here.
                return self._result(STATE_QUARANTINING, BLOCKED, (exc.reason,),
                                    opening["generation"], token,
                                    journal["owner_nonce"],
                                    pointer["snapshot_digest"])
            grants = {name: values[1] for name, values in decisions.items()}
            return self._result(STATE_QUARANTINED, OK, (), final["generation"],
                                token, journal["owner_nonce"],
                                pointer["snapshot_digest"], grants)

    # -- rollback -----------------------------------------------------------

    def _rollback(self, token: str) -> HealthResult:
        with _exclusive(self._root):
            journal = _read_journal(self._journal_path)
            if (journal is None or type(token) is not str
                    or token != journal["token"]):
                raise SourceHealthError(R_STALE_TOKEN)
            if journal["state"] in FROZEN or journal["state"] not in PUBLISHED:
                raise SourceHealthError(R_UNTRUSTED)
            pointer = _read_pointer(self._pointer_path)
            if pointer is None:
                raise SourceHealthError(R_POINTER_MISMATCH)
            retained = self._verify_retained(journal, pointer["snapshot_digest"])
            if not self._pointer_matches_journal(pointer, journal,
                                                 pointer["snapshot_digest"]):
                raise SourceHealthError(R_POINTER_MISMATCH)
            prior_path = _child(retained, POINTER_NAME)
            prior_doc = _read_optional_canonical(prior_path, R_MISSING_RETAINED)
            if prior_doc is None:
                raise SourceHealthError(R_MISSING_RETAINED)
            prior = _parse_pointer(prior_doc, allow_zero=True)
            rolling = self._fields(
                journal, self._next(journal, 1), STATE_ROLLING_BACK,
                nonce=journal["owner_nonce"], token=token,
                run_id=journal["run_id"], index_digest=journal["index_digest"],
                manifest_digest=journal["manifest_digest"],
                probe_digest=journal["probe_digest"],
                previous=journal["previous_pointer_digest"],
                quarantined=journal["quarantined"])
            self._write_journal(rolling)
            try:
                _restore_gate()
                _pointer_publish_gate()
                if prior["generation"] == 0:
                    self._pointer_path.unlink()
                    _fsync_dir(self._root)
                else:
                    restored = dict(prior)
                    restored["generation"] = self._next(rolling, 2)
                    _atomic_write(self._pointer_path, _canonical(restored))
            except (OSError, SourceHealthError) as exc:
                reason = R_RESTORE_FAILED if isinstance(exc, OSError) else exc.reason
                return self._needs_review(rolling, (reason,))
            with contextlib.suppress(OSError, SourceHealthError):
                self._clear_staging()
            final = self._fields(
                rolling, self._next(rolling, 3), STATE_ROLLED_BACK,
                nonce=journal["owner_nonce"], token=token,
                run_id=journal["run_id"], index_digest=journal["index_digest"],
                manifest_digest=journal["manifest_digest"],
                probe_digest=journal["probe_digest"],
                previous=journal["previous_pointer_digest"],
                quarantined=journal["quarantined"])
            self._write_journal(final)
            grants = {name: item["grants"] for name, item in prior["ecosystems"].items()}
            return self._result(STATE_ROLLED_BACK, OK, (), final["generation"],
                                token, journal["owner_nonce"],
                                prior["snapshot_digest"], grants)

    # -- cleanup ------------------------------------------------------------

    def _cleanup(self, token: str) -> HealthResult:
        with _exclusive(self._root):
            journal = _read_journal(self._journal_path)
            if (journal is None or type(token) is not str
                    or token != journal["token"]):
                raise SourceHealthError(R_STALE_TOKEN)
            if journal["state"] in FROZEN or journal["state"] not in TERMINAL:
                raise SourceHealthError(R_UNTRUSTED)
            self._ensure_layout()
            try:
                for candidate in self._root.iterdir():
                    if (candidate.name.startswith(_TEMP_PREFIX)
                            and candidate.suffix == ".tmp"):
                        if candidate.is_dir():
                            _safe_rmtree(candidate, self._root)
                        else:
                            candidate.unlink()
                self._clear_staging()
            except (OSError, SourceHealthError) as exc:
                reason = exc.reason if isinstance(exc, SourceHealthError) else R_UNSAFE_ROOT
                return self._needs_review(journal, (reason,))
            final = self._fields(
                journal, self._next(journal, 1), STATE_CLEAN,
                nonce=journal["owner_nonce"], token=None,
                run_id=journal["run_id"], index_digest=journal["index_digest"],
                manifest_digest=journal["manifest_digest"],
                probe_digest=journal["probe_digest"],
                previous=journal["previous_pointer_digest"])
            self._write_journal(final)
            return self._result(STATE_CLEAN, OK, (), final["generation"])

    # -- recovery -----------------------------------------------------------

    def _recover(self, owner_nonce: str) -> HealthResult:
        journal = _read_journal(self._journal_path)
        if journal is None:
            pointer = _read_pointer(self._pointer_path)
            if pointer is not None:
                return self._result(STATE_NONE, BLOCKED, (R_POINTER_MISMATCH,))
            if (type(owner_nonce) is not str
                    or _NONCE_RE.fullmatch(owner_nonce) is None):
                return self._result(STATE_NONE, BLOCKED, (R_STALE_NONCE,))
            # A crash between lock creation and the first journal write leaves a
            # lock with no persisted nonce. Supervisor rotation is the only way
            # back to a writable root; no journal or pointer byte is changed.
            lock_path = _child(self._root, LOCK_NAME)
            if lock_path.exists():
                if not _lock_pid_is_dead(self._root):
                    return self._result(STATE_NONE, BLOCKED, (R_CONCURRENT,))
                with _exclusive(self._root, owner_nonce=owner_nonce):
                    pass
            return self._result(STATE_NONE, OK, (R_NO_TRANSACTION,))
        if type(owner_nonce) is not str or owner_nonce != journal["owner_nonce"]:
            return self._result(journal["state"], BLOCKED, (R_STALE_NONCE,),
                                journal["generation"])
        if journal["state"] in FROZEN:
            return self._result(journal["state"], BLOCKED, (R_UNTRUSTED,),
                                journal["generation"])
        with _exclusive(self._root, owner_nonce=owner_nonce):
            try:
                pointer = _read_pointer(self._pointer_path)
            except SourceHealthError as exc:
                return self._result(STATE_UNKNOWN, BLOCKED, (exc.reason,),
                                    journal["generation"])
            state = journal["state"]
            if state in (STATE_COLLECTING, STATE_COLLECTED, STATE_EVALUATING):
                if pointer is None:
                    aborted = self._abort(
                        journal, (R_STAGING_ABORTED,), nonce=owner_nonce,
                        token=journal["token"])
                    return self._result(STATE_ABORTED, OK, (R_STAGING_ABORTED,),
                                        aborted.generation)
                if state == STATE_EVALUATING and self._committed_pointer_matches(
                        pointer, journal):
                    try:
                        self._verify_retained(journal, pointer["snapshot_digest"])
                    except SourceHealthError as exc:
                        return self._result(STATE_NEEDS_REVIEW, BLOCKED,
                                            (exc.reason,), journal["generation"])
                    quarantined = tuple(
                        name for name in ECOSYSTEM_IDS
                        if pointer["ecosystems"][name]["status"] == "QUARANTINED")
                    final_state = STATE_DEGRADED if quarantined else STATE_HEALTHY
                    generation = self._recovery_generation(journal, pointer)
                    recovered = self._fields(
                        journal, generation, final_state,
                        nonce=owner_nonce, token=journal["token"],
                        run_id=journal["run_id"],
                        index_digest=journal["index_digest"],
                        manifest_digest=journal["manifest_digest"],
                        probe_digest=journal["probe_digest"],
                        previous=journal["previous_pointer_digest"],
                        quarantined=quarantined)
                    self._write_journal(recovered)
                    with contextlib.suppress(OSError, SourceHealthError):
                        self._clear_staging()
                    return self._result(final_state, OK, (), generation,
                                        journal["token"] or "", owner_nonce,
                                        pointer["snapshot_digest"])
                return self._result(STATE_NEEDS_REVIEW, BLOCKED,
                                    (R_POINTER_MISMATCH,), journal["generation"])
            if state == STATE_ROLLING_BACK:
                # The retained snapshot for this run is identified by the
                # journal's previous-pointer digest, not by the pointer's own
                # snapshot digest: after the restore write the pointer already
                # belongs to the *prior* snapshot.
                snapshot = (journal["previous_pointer_digest"]
                            if journal["previous_pointer_digest"] is not None
                            else digest_bytes(_canonical(_neutral_pointer())))
                try:
                    retained = self._verify_retained(journal, snapshot)
                    prior_doc = _read_optional_canonical(
                        _child(retained, POINTER_NAME), R_MISSING_RETAINED)
                except SourceHealthError as exc:
                    return self._result(STATE_NEEDS_REVIEW, BLOCKED,
                                        (exc.reason,), journal["generation"])
                if prior_doc is None:
                    return self._result(STATE_NEEDS_REVIEW, BLOCKED,
                                        (R_MISSING_RETAINED,), journal["generation"])
                prior = _parse_pointer(prior_doc, allow_zero=True)
                if prior["generation"] == 0:
                    matches = pointer is None
                else:
                    matches = (pointer is not None
                               and {key: value for key, value in pointer.items()
                                    if key != "generation"}
                               == {key: value for key, value in prior.items()
                                   if key != "generation"})
                if not matches:
                    return self._result(STATE_NEEDS_REVIEW, BLOCKED,
                                        (R_POINTER_MISMATCH,), journal["generation"])
                generation = self._recovery_generation(journal, pointer)
                self._write_journal(self._fields(
                    journal, generation, STATE_ROLLED_BACK,
                    nonce=owner_nonce, token=journal["token"],
                    run_id=journal["run_id"], index_digest=journal["index_digest"],
                    manifest_digest=journal["manifest_digest"],
                    probe_digest=journal["probe_digest"],
                    previous=journal["previous_pointer_digest"],
                    quarantined=journal["quarantined"]))
                with contextlib.suppress(OSError, SourceHealthError):
                    self._clear_staging()
                return self._result(STATE_ROLLED_BACK, OK, (), generation,
                                    journal["token"] or "", owner_nonce)
            if state == STATE_QUARANTINING:
                if (pointer is None
                        or not self._committed_pointer_matches(pointer, journal)):
                    return self._result(STATE_NEEDS_REVIEW, BLOCKED,
                                        (R_POINTER_MISMATCH,), journal["generation"])
                generation = self._recovery_generation(journal, pointer)
                self._write_journal(self._fields(
                    journal, generation, STATE_QUARANTINED,
                    nonce=owner_nonce, token=journal["token"],
                    run_id=journal["run_id"], index_digest=journal["index_digest"],
                    manifest_digest=journal["manifest_digest"],
                    probe_digest=journal["probe_digest"],
                    previous=journal["previous_pointer_digest"],
                    quarantined=journal["quarantined"]))
                return self._result(STATE_QUARANTINED, OK, (), generation,
                                    journal["token"] or "", owner_nonce)
            if state in TERMINAL:
                if state != STATE_CLEAN:
                    with contextlib.suppress(OSError, SourceHealthError):
                        self._clear_staging()
                return self._result(state, OK, (), journal["generation"],
                                    journal["token"] or "", owner_nonce)
            return self._result(STATE_UNKNOWN, BLOCKED, (R_UNTRUSTED,),
                                journal["generation"])


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Read-only CLI: ``inspect`` and supervisor-only ``recover`` only."""
    parser = argparse.ArgumentParser(
        prog="python -m canopy_features.source_health.executor",
        description="Caller-rooted source health; no policy adapter is injectable.",
    )
    parser.add_argument("--root", required=True, help="existing caller-owned root")
    parser.add_argument("action", choices=("inspect", "recover"))
    parser.add_argument("--owner-nonce", help="journal nonce for supervisor recover")
    args = parser.parse_args(argv)
    try:
        transaction = SourceHealthExecutor(args.root, args.root, ZERO)
        if args.action == "inspect":
            document = transaction.inspect().to_document()
            ok = document["status"] == OK
        elif not args.owner_nonce:
            document = {"state": STATE_UNKNOWN, "status": BLOCKED,
                        "reasons": [R_STALE_NONCE],
                        "guest_acceptance": NOT_RUN}
            ok = False
        else:
            result = transaction.recover(args.owner_nonce)
            document = result.to_document()
            ok = result.ok
    except SourceHealthError as exc:
        document = {"state": STATE_UNKNOWN, "status": BLOCKED,
                    "reasons": [exc.reason], "guest_acceptance": NOT_RUN}
        ok = False
    print(json.dumps(document, sort_keys=True, separators=(",", ":")))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
