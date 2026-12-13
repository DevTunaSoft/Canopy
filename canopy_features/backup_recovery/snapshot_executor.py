"""Filesystem-backed LacOS snapshot and staged-restore executor.

This module turns the read-only backup/recovery contract into a *bounded,
executable* capability. It copies declared files into a caller-supplied store
root, hashes every byte, publishes a canonical manifest atomically, records a
sealed checkpoint, and can restore verified bytes into a dedicated staging
root under that same caller-supplied store. It never writes to a live owner
path, an immutable system path or an atomic deployment.

Every path is resolved with the package's ``safe_path`` (symlinks in *any*
existing component are refused) and every durable document is re-parsed and
re-hashed before use. A missing, changed or untrusted artifact downgrades the
result to REFUSE; no partial snapshot is ever published.

Mutating APIs (``create``, ``restore``, ``prune``, ``abort_interrupted``) and
mutating CLI commands (``create``, ``restore``, ``prune``) hold one O_EXCL lock
file, ``.snapshot_executor.lock``, at the store root. While it is held they
return BLOCKED without writing a byte. Read-only entry points (``list``,
``verify``, ``in_progress``) ignore the lock. Only ``recover_lock`` clears a
stale lock, and only when it is given the exact owner nonce recorded in that
lock file.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple

from .checkpoint import CheckpointJournal
from .contract import (
    BLOCKED,
    DEPLOYMENT_CHANGED,
    INTEGRITY_FAILED,
    MAX_DOC_BYTES,
    MAX_LABEL_BYTES,
    MAX_PATH_BYTES,
    OK,
    OWNER_DATA_CONFLICT,
    PROVENANCE_MISMATCH,
    BackupPlan,
    BackupRecoveryError,
    CheckpointRecord,
    ProvenanceRecord,
    bound_reasons,
    canonical_bytes,
    contained,
    digest_bytes,
    parse_bounded_document,
    parse_plan_document,
    parse_provenance_document,
    safe_path,
    valid_deployment,
    valid_label,
)
from .integrity import (
    MAX_FILE_BYTES,
    IntegrityManifest,
    IntegrityResult,
    build_manifest,
    hash_file,
    parse_manifest_document,
    verify_manifest,
)
from .restore import (
    CHECKPOINT_NOT_SEALED,
    ROLLBACK_IN_FLIGHT,
    TARGET_NOT_CONTAINED,
    RollbackCheckpointView,
    evaluate_restore,
    rollback_gate,
    valid_restore_root,
)

SCHEMA = 1
SNAPSHOTS_DIR = "snapshots"
STAGING_DIR = "restore"
STATE_DIR = "state"
FILES_DIR = "files"
MANIFEST_NAME = "snapshot.json"
MANIFEST_DIGEST_NAME = "snapshot.json.sha256"
IN_PROGRESS_PREFIX = ".in_progress-"
LOCK_NAME = ".snapshot_executor.lock"
LOCK_OWNER = "snapshot-executor"
LOCK_KEYS = frozenset({"schema", "owner", "nonce"})

DEFAULT_MAX_SNAPSHOTS = 4
MAX_SNAPSHOTS = 16

REFUSE = "REFUSE"
FAILED = "FAILED"
SNAPSHOT_MISSING = "SNAPSHOT_MISSING"
SNAPSHOT_IN_PROGRESS = "SNAPSHOT_IN_PROGRESS"
MANIFEST_INVALID = "MANIFEST_INVALID"
COPY_FAILED = "COPY_FAILED"
WRITE_FAILED = "WRITE_FAILED"
RETENTION_BLOCKED = "RETENTION_BLOCKED"
CONCURRENT_OWNER = "concurrent-snapshot-owner"
STALE_NONCE = "stale-owner-nonce"
LOCK_UNAVAILABLE = "snapshot-lock-unavailable"

_CHUNK = 64 * 1024
_HEX = frozenset("0123456789abcdef")
_NONCE_RE = re.compile(r"nonce-[0-9a-f]{32}\Z")


def _is_digest(value: Any) -> bool:
    return (type(value) is str and len(value) == 64
            and all(char in _HEX for char in value))


def _require_directory(value: Any, label: str) -> Path:
    """Resolve a caller-supplied directory without following any symlink."""
    candidate = safe_path(value)
    if candidate is None:
        raise BackupRecoveryError(label + " must be an unsafe-free absolute path")
    try:
        mode = candidate.lstat().st_mode
    except OSError as exc:
        raise BackupRecoveryError(label + " does not exist") from exc
    if not stat.S_ISDIR(mode):
        raise BackupRecoveryError(label + " is not a directory")
    return candidate


def _bounded_children(directory: Path) -> Tuple[Path, ...]:
    """Return a bounded, sorted listing; a hostile count fails closed."""
    try:
        children = sorted(directory.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise BackupRecoveryError("snapshot directory is unreadable") from exc
    if len(children) > MAX_PATH_BYTES:
        raise BackupRecoveryError("snapshot directory is unbounded")
    return tuple(children)


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    """Write one bounded payload via fsync + atomic rename in the same dir."""
    if not isinstance(payload, bytes) or len(payload) > MAX_DOC_BYTES:
        raise BackupRecoveryError("durable payload exceeds its bound")
    descriptor, temporary = tempfile.mkstemp(
        prefix=".canopy-snapshot-", suffix=".tmp", dir=str(path.parent))
    staged = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, path)
        try:
            flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
            folder = os.open(str(path.parent), flags)
        except OSError:
            folder = None
        if folder is not None:
            try:
                os.fsync(folder)
            except OSError:
                pass
            finally:
                os.close(folder)
    finally:
        try:
            staged.unlink()
        except OSError:
            pass


def _copy_file_into(source: Path, destination: Path, entry_sha: str,
                    max_bytes: int) -> None:
    """Stream one file to a staged path and refuse any digest divergence."""
    if max_bytes <= 0:
        raise BackupRecoveryError("file byte bound must be positive")
    destination.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    try:
        with source.open("rb") as reader, destination.open("xb") as writer:
            while True:
                chunk = reader.read(min(_CHUNK, max_bytes + 1 - written))
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise BackupRecoveryError("copied file exceeds its byte bound")
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
    except OSError as exc:
        raise BackupRecoveryError("snapshot file could not be copied") from exc
    copied = hash_file(destination, max_bytes=max_bytes)
    if copied.status != OK or copied.sha256 != entry_sha:
        raise BackupRecoveryError("copied bytes do not match the manifest digest")


def _fsync_directory(directory: Path) -> None:
    """Best-effort directory fsync so a created or removed lock name is durable."""
    try:
        descriptor = os.open(
            str(directory), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _lock_nonce(raw: bytes) -> Optional[str]:
    """Return the nonce of one canonical snapshot-lock document, else None."""
    try:
        document = parse_bounded_document(raw)
        if (type(document) is not dict or set(document) != LOCK_KEYS
                or canonical_bytes(document) != raw
                or type(document["schema"]) is not int
                or document["schema"] != SCHEMA
                or document["owner"] != LOCK_OWNER
                or type(document["nonce"]) is not str
                or _NONCE_RE.fullmatch(document["nonce"]) is None):
            return None
    except (BackupRecoveryError, RecursionError, UnicodeError, ValueError,
            TypeError):
        return None
    return document["nonce"]


def _read_lock_nonce(path: Path) -> Optional[str]:
    """Read at most one bounded lock document; never follow a symlink."""
    if path.is_symlink():
        return None
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_DOC_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_DOC_BYTES:
        return None
    return _lock_nonce(raw)


@dataclass(frozen=True)
class SnapshotRecord:
    """Self-contained, canonical description of one published snapshot."""

    snapshot_id: str
    deployment_id: str
    captured_at: str
    checkpoint_digest: str
    plan: BackupPlan
    provenance: ProvenanceRecord
    manifest: IntegrityManifest

    def to_document(self) -> Dict[str, Any]:
        return {
            "schema": SCHEMA,
            "snapshot_id": self.snapshot_id,
            "deployment_id": self.deployment_id,
            "captured_at": self.captured_at,
            "checkpoint_digest": self.checkpoint_digest,
            "plan": self.plan.to_document(),
            "provenance": self.provenance.to_document(),
            "manifest": self.manifest.to_document(),
        }

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(self.to_document())


def parse_snapshot_document(document: Any) -> SnapshotRecord:
    """Rebuild a snapshot record from untrusted durable bytes, fail closed."""
    try:
        return _parse_snapshot_document(document)
    except (UnicodeError, ValueError, TypeError) as exc:
        # Identifier validators encode untrusted strings; surrogates and other
        # malformed scalars must become the package's domain error, never a
        # raw built-in exception (this path is also used by list()/prune()).
        raise BackupRecoveryError("invalid snapshot document value") from exc


def _parse_snapshot_document(document: Any) -> SnapshotRecord:
    """Validate a snapshot document after its untrusted values are gated."""
    required = {"schema", "snapshot_id", "deployment_id", "captured_at",
                "checkpoint_digest", "plan", "provenance", "manifest"}
    if type(document) is not dict or set(document) != required:
        raise BackupRecoveryError("snapshot document schema mismatch")
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise BackupRecoveryError("unsupported snapshot schema")
    if not valid_label(document["snapshot_id"]):
        raise BackupRecoveryError("invalid snapshot id")
    if not valid_deployment(document["deployment_id"]):
        raise BackupRecoveryError("invalid snapshot deployment label")
    captured = document["captured_at"]
    if (type(captured) is not str or not captured
            or len(captured.encode("utf-8")) > MAX_LABEL_BYTES):
        raise BackupRecoveryError("invalid snapshot capture label")
    if not _is_digest(document["checkpoint_digest"]):
        raise BackupRecoveryError("invalid checkpoint digest")
    plan = parse_plan_document(document["plan"])
    provenance = parse_provenance_document(document["provenance"])
    manifest = parse_manifest_document(document["manifest"])
    if (provenance.plan_id != plan.plan_id
            or provenance.deployment_id != plan.deployment_id
            or plan.deployment_id != document["deployment_id"]
            or manifest.plan_digest != plan.digest()
            or provenance.captured_at != captured):
        raise BackupRecoveryError("snapshot identities do not agree")
    return SnapshotRecord(
        document["snapshot_id"], document["deployment_id"], captured,
        document["checkpoint_digest"], plan, provenance, manifest)


@dataclass(frozen=True)
class SnapshotResult:
    status: str
    snapshot_id: Optional[str]
    reasons: Tuple[str, ...]
    pruned: Tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.status == OK and not self.reasons


@dataclass(frozen=True)
class SnapshotVerification:
    status: str
    snapshot_id: Optional[str]
    record: Optional[SnapshotRecord]
    checkpoint: Optional[CheckpointRecord]
    mismatches: Tuple[str, ...]
    reasons: Tuple[str, ...]

    @property
    def verified(self) -> bool:
        return (self.status == OK and self.record is not None
                and self.checkpoint is not None and not self.mismatches
                and not self.reasons)


@dataclass(frozen=True)
class RestoreOutcome:
    status: str
    snapshot_id: Optional[str]
    target_root: Optional[str]
    restored: Tuple[str, ...]
    steps: Tuple[str, ...]
    reasons: Tuple[str, ...]

    @property
    def applied(self) -> bool:
        return self.status == OK and not self.reasons


class SnapshotExecutor:
    """Single-owner snapshot store rooted entirely in caller-supplied paths."""

    def __init__(self, store_root: Any, source_root: Any = None, *,
                 max_snapshots: int = DEFAULT_MAX_SNAPSHOTS):
        self._store = _require_directory(store_root, "snapshot store root")
        self._lock = self._store / LOCK_NAME
        self._source = (None if source_root is None else
                        _require_directory(source_root, "snapshot source root"))
        self._limit = _valid_limit(max_snapshots)
        self._snapshots = self._store / SNAPSHOTS_DIR
        try:
            self._snapshots.mkdir(exist_ok=True)
        except OSError as exc:
            raise BackupRecoveryError("snapshot root could not be created") from exc
        if self._snapshots.is_symlink():
            raise BackupRecoveryError("snapshot root must not be a symlink")

    # -- public API ---------------------------------------------------
    def create(self, snapshot_id: str, plan: BackupPlan,
               provenance: ProvenanceRecord, current_deployment_id: str,
               *, rollback_view: Optional[RollbackCheckpointView] = None,
               max_bytes: int = MAX_FILE_BYTES) -> SnapshotResult:
        """Capture declared bytes and publish a verified, sealed snapshot."""
        if not valid_label(snapshot_id):
            raise BackupRecoveryError("invalid snapshot id")
        if not isinstance(plan, BackupPlan) or not isinstance(
                provenance, ProvenanceRecord):
            raise BackupRecoveryError("plan and provenance must be contract records")
        if not valid_deployment(current_deployment_id):
            raise BackupRecoveryError("current deployment label is invalid")
        if type(max_bytes) is not int or isinstance(max_bytes, bool) or max_bytes <= 0:
            raise BackupRecoveryError("file byte bound must be positive")
        if rollback_view is not None and not isinstance(
                rollback_view, RollbackCheckpointView):
            raise BackupRecoveryError("rollback view must be a RollbackCheckpointView")
        if self._source is None:
            raise BackupRecoveryError("snapshot store has no source root")
        owner, refusal = self._acquire_writer()
        if owner is None:
            return SnapshotResult(BLOCKED, snapshot_id, bound_reasons((refusal,)))
        try:
            return self._create_locked(snapshot_id, plan, provenance,
                                       current_deployment_id, rollback_view,
                                       max_bytes)
        finally:
            self._release_writer(owner)

    def _create_locked(self, snapshot_id: str, plan: BackupPlan,
                       provenance: ProvenanceRecord, current_deployment_id: str,
                       rollback_view: Optional[RollbackCheckpointView],
                       max_bytes: int) -> SnapshotResult:
        """Body of create(); the caller must already hold the store lock."""
        if (plan.deployment_id != current_deployment_id
                or provenance.deployment_id != current_deployment_id):
            return SnapshotResult(REFUSE, snapshot_id,
                                  (DEPLOYMENT_CHANGED,))
        if rollback_view is not None:
            gates = rollback_gate(rollback_view)
            if gates:
                return SnapshotResult(REFUSE, snapshot_id,
                                      bound_reasons(gates))

        active = self._in_progress()
        if active:
            return SnapshotResult(REFUSE, snapshot_id,
                                  bound_reasons((SNAPSHOT_IN_PROGRESS,)))
        final = self._snapshot_dir(snapshot_id)
        if final.exists() or final.is_symlink():
            return SnapshotResult(REFUSE, snapshot_id,
                                  bound_reasons(("SNAPSHOT_EXISTS",)))

        built = build_manifest(self._source, plan, max_bytes=max_bytes)
        if built.status != OK or built.manifest is None:
            reasons = tuple(dict.fromkeys((built.status, INTEGRITY_FAILED)))
            return SnapshotResult(REFUSE, snapshot_id, bound_reasons(reasons))

        staged = self._in_progress_path(snapshot_id)
        try:
            staged.mkdir()
            (staged / FILES_DIR).mkdir()
            for entry in built.manifest.entries:
                source = self._source.joinpath(*entry.relative_path.split("/"))
                destination = (staged / FILES_DIR).joinpath(
                    *entry.relative_path.split("/"))
                _copy_file_into(source, destination, entry.sha256, max_bytes)

            journal = CheckpointJournal(staged / STATE_DIR)
            journal.begin(plan, provenance, built.manifest.digest())
            sealed = journal.seal()
            checkpoint_digest = digest_bytes(
                canonical_bytes(sealed.to_document()))
            record = SnapshotRecord(
                snapshot_id, plan.deployment_id, provenance.captured_at,
                checkpoint_digest, plan, provenance, built.manifest)
            payload = record.canonical_bytes()
            _atomic_write_bytes(staged / MANIFEST_NAME, payload)
            _atomic_write_bytes(
                staged / MANIFEST_DIGEST_NAME,
                (digest_bytes(payload) + "\n").encode("ascii"))
            checked = self._verify_directory(staged, snapshot_id, max_bytes)
            if not checked.verified:
                return SnapshotResult(REFUSE, snapshot_id, checked.reasons)
            os.replace(str(staged), str(final))
        except (BackupRecoveryError, OSError) as exc:
            self._abort(snapshot_id)
            code = WRITE_FAILED if isinstance(exc, OSError) else COPY_FAILED
            return SnapshotResult(FAILED, snapshot_id,
                                  bound_reasons((code,)))

        pruned = self._prune_locked(self._limit)
        reasons = () if pruned.ok else pruned.reasons
        return SnapshotResult(OK if not reasons else pruned.status,
                              snapshot_id, reasons, pruned.pruned)

    def verify(self, snapshot_id: str, *,
               max_bytes: int = MAX_FILE_BYTES) -> SnapshotVerification:
        """Re-hash a published snapshot and its checkpoint; never write."""
        if not valid_label(snapshot_id):
            raise BackupRecoveryError("invalid snapshot id")
        if type(max_bytes) is not int or isinstance(max_bytes, bool) or max_bytes <= 0:
            raise BackupRecoveryError("file byte bound must be positive")
        directory = self._snapshot_dir(snapshot_id)
        if not directory.is_dir() or directory.is_symlink():
            return SnapshotVerification(REFUSE, snapshot_id, None, None, (),
                                        (SNAPSHOT_MISSING,))
        return self._verify_directory(directory, snapshot_id, max_bytes)

    def restore(self, snapshot_id: str, restore_name: str,
                current_deployment_id: str, *,
                existing_targets: Iterable[str] = (),
                acked_targets: Iterable[str] = (),
                rollback_view: Optional[RollbackCheckpointView] = None,
                max_bytes: int = MAX_FILE_BYTES) -> RestoreOutcome:
        """Restore verified bytes into a dedicated staging root only."""
        if not valid_label(snapshot_id):
            raise BackupRecoveryError("invalid snapshot id")
        if not valid_deployment(current_deployment_id):
            raise BackupRecoveryError("current deployment label is invalid")
        target_root = "restore/" + restore_name if type(restore_name) is str else restore_name
        if not valid_restore_root(target_root):
            return RestoreOutcome(REFUSE, snapshot_id, None, (), (),
                                  (TARGET_NOT_CONTAINED,))
        if rollback_view is not None and not isinstance(
                rollback_view, RollbackCheckpointView):
            raise BackupRecoveryError("rollback view must be a RollbackCheckpointView")

        owner, refusal = self._acquire_writer()
        if owner is None:
            return RestoreOutcome(BLOCKED, snapshot_id, None, (), (),
                                  bound_reasons((refusal,)))
        try:
            return self._restore_locked(snapshot_id, target_root,
                                        current_deployment_id, existing_targets,
                                        acked_targets, rollback_view, max_bytes)
        finally:
            self._release_writer(owner)

    def _restore_locked(self, snapshot_id: str, target_root: str,
                        current_deployment_id: str,
                        existing_targets: Iterable[str],
                        acked_targets: Iterable[str],
                        rollback_view: Optional[RollbackCheckpointView],
                        max_bytes: int) -> RestoreOutcome:
        """Body of restore(); the caller must already hold the store lock."""
        checked = self.verify(snapshot_id, max_bytes=max_bytes)
        if not checked.verified:
            reasons = tuple(dict.fromkeys(checked.reasons + (INTEGRITY_FAILED,)))
            return RestoreOutcome(REFUSE, snapshot_id, None, (), (),
                                  bound_reasons(reasons))
        if checked.checkpoint is None or checked.record is None:
            return RestoreOutcome(REFUSE, snapshot_id, None, (), (),
                                  (CHECKPOINT_NOT_SEALED,))
        if rollback_view is not None:
            gates = rollback_gate(rollback_view)
            if gates:
                return RestoreOutcome(REFUSE, snapshot_id, None, (), (),
                                      bound_reasons(gates))

        decision = evaluate_restore(
            checkpoint=checked.checkpoint, plan=checked.record.plan,
            provenance=checked.record.provenance,
            manifest=checked.record.manifest,
            integrity=IntegrityResult(OK, (), ()),
            current_deployment_id=current_deployment_id,
            target_root=target_root, existing_targets=existing_targets,
            acked_targets=acked_targets, guest_class="SYNTHETIC",
            rollback_view=rollback_view)
        if not decision.allowed:
            return RestoreOutcome(REFUSE, snapshot_id, None, (), (),
                                  decision.reasons)

        stage = self._store.joinpath(*target_root.split("/"))
        if not contained(stage, self._store) or safe_path(stage) is None:
            return RestoreOutcome(REFUSE, snapshot_id, None, (), (),
                                  (TARGET_NOT_CONTAINED,))
        if stage.exists() or stage.is_symlink():
            return RestoreOutcome(REFUSE, snapshot_id, target_root, (), (),
                                  (OWNER_DATA_CONFLICT,))
        source_dir = (self._snapshot_dir(snapshot_id) / FILES_DIR)
        restored: list = []
        try:
            parent = stage.parent
            if safe_path(parent) is None or not contained(parent, self._store):
                return RestoreOutcome(REFUSE, snapshot_id, None, (), (),
                                      (TARGET_NOT_CONTAINED,))
            parent.mkdir(parents=True, exist_ok=True)
            if parent.is_symlink():
                return RestoreOutcome(REFUSE, snapshot_id, None, (), (),
                                      (TARGET_NOT_CONTAINED,))
            stage.mkdir()
            for entry in checked.record.manifest.entries:
                source = source_dir.joinpath(*entry.relative_path.split("/"))
                destination = stage.joinpath(*entry.relative_path.split("/"))
                _copy_file_into(source, destination, entry.sha256, max_bytes)
                restored.append(entry.relative_path)
        except (BackupRecoveryError, OSError):
            if stage.is_dir() and not stage.is_symlink():
                try:
                    self._remove(stage)
                except BackupRecoveryError:
                    pass
            return RestoreOutcome(FAILED, snapshot_id, None, (), (),
                                  bound_reasons((COPY_FAILED,)))
        return RestoreOutcome(OK, snapshot_id, target_root, tuple(restored),
                              decision.steps, ())

    def list(self) -> Tuple[str, ...]:
        """List published snapshot ids whose manifest digest is intact."""
        result: list = []
        for child in self._bounded_snapshots():
            if not valid_label(child.name):
                continue
            try:
                self._read_record(child)
            except BackupRecoveryError:
                continue
            result.append(child.name)
        return tuple(sorted(result))

    def prune(self, max_snapshots: Optional[int] = None) -> SnapshotResult:
        """Delete oldest verified snapshots beyond the retention bound."""
        limit = self._limit if max_snapshots is None else _valid_limit(max_snapshots)
        owner, refusal = self._acquire_writer()
        if owner is None:
            return SnapshotResult(BLOCKED, None, bound_reasons((refusal,)))
        try:
            return self._prune_locked(limit)
        finally:
            self._release_writer(owner)

    def _prune_locked(self, limit: int) -> SnapshotResult:
        """Body of prune(); the caller must already hold the store lock."""
        candidates: list = []
        for child in self._bounded_snapshots():
            if not valid_label(child.name):
                continue
            try:
                record = self._read_record(child)
            except BackupRecoveryError:
                return SnapshotResult(REFUSE, None,
                                      bound_reasons((RETENTION_BLOCKED,)))
            if record.snapshot_id != child.name:
                return SnapshotResult(REFUSE, None,
                                      bound_reasons((RETENTION_BLOCKED,)))
            candidates.append((record.captured_at, child.name, child))
        candidates.sort(key=lambda item: (item[0], item[1]))
        removed: list = []
        while len(candidates) > limit:
            _captured, name, path = candidates.pop(0)
            try:
                self._remove(path)
            except BackupRecoveryError:
                return SnapshotResult(REFUSE, None,
                                      bound_reasons((RETENTION_BLOCKED,)),
                                      tuple(removed))
            removed.append(name)
        return SnapshotResult(OK, None, (), tuple(removed))

    def in_progress(self) -> Tuple[str, ...]:
        return self._in_progress()

    def abort_interrupted(self, snapshot_id: str) -> SnapshotResult:
        """Discard one incomplete snapshot directory; never touch a sealed one."""
        if not valid_label(snapshot_id):
            raise BackupRecoveryError("invalid snapshot id")
        owner, refusal = self._acquire_writer()
        if owner is None:
            return SnapshotResult(BLOCKED, snapshot_id, bound_reasons((refusal,)))
        try:
            staged = self._in_progress_path(snapshot_id)
            if not staged.is_dir() or staged.is_symlink():
                return SnapshotResult(REFUSE, snapshot_id,
                                      bound_reasons((SNAPSHOT_MISSING,)))
            self._abort(snapshot_id)
            return SnapshotResult(OK, snapshot_id, ())
        finally:
            self._release_writer(owner)

    def _acquire_writer(self) -> Tuple[Optional[str], str]:
        """Create the per-store lock with O_EXCL; never adopt an existing file."""
        nonce = "nonce-" + secrets.token_hex(16)
        document = {"schema": SCHEMA, "owner": LOCK_OWNER, "nonce": nonce}
        payload = canonical_bytes(document)
        descriptor: Optional[int] = None
        try:
            descriptor = os.open(
                str(self._lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                descriptor = None
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            _fsync_directory(self._store)
            return nonce, ""
        except FileExistsError:
            return None, CONCURRENT_OWNER
        except OSError:
            return None, LOCK_UNAVAILABLE
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass

    def _release_writer(self, owner_nonce: str) -> None:
        """Release only our own lock; never delete a lock another owner replaced."""
        if _read_lock_nonce(self._lock) != owner_nonce:
            return
        try:
            self._lock.unlink()
        except OSError:
            return
        _fsync_directory(self._store)

    def recover_lock(self, owner_nonce: Any) -> SnapshotResult:
        """Supervisor-only: remove a stale store lock using its exact owner nonce.

        This is the only path that clears a lock without owning its writer nonce.
        It never guesses at liveness: the caller must present the nonce recorded in
        the lock file. A missing lock is already clear, so that case returns OK.
        """
        if type(owner_nonce) is not str or _NONCE_RE.fullmatch(owner_nonce) is None:
            return SnapshotResult(BLOCKED, None, bound_reasons((STALE_NONCE,)))
        if not self._lock.exists() and not self._lock.is_symlink():
            return SnapshotResult(OK, None, ())
        if _read_lock_nonce(self._lock) != owner_nonce:
            return SnapshotResult(BLOCKED, None, bound_reasons((STALE_NONCE,)))
        try:
            self._lock.unlink()
        except OSError:
            return SnapshotResult(BLOCKED, None,
                                  bound_reasons((LOCK_UNAVAILABLE,)))
        _fsync_directory(self._store)
        return SnapshotResult(OK, None, ())

    # -- internals ----------------------------------------------------
    def _snapshot_dir(self, snapshot_id: str) -> Path:
        return self._snapshots / snapshot_id

    def _in_progress_path(self, snapshot_id: str) -> Path:
        return self._snapshots / (IN_PROGRESS_PREFIX + snapshot_id)

    def _bounded_snapshots(self) -> Tuple[Path, ...]:
        return _bounded_children(self._snapshots)

    def _in_progress(self) -> Tuple[str, ...]:
        names: list = []
        for child in self._bounded_snapshots():
            if (child.name.startswith(IN_PROGRESS_PREFIX)
                    and valid_label(child.name[len(IN_PROGRESS_PREFIX):])):
                names.append(child.name[len(IN_PROGRESS_PREFIX):])
        return tuple(sorted(names))

    def _verify_directory(self, directory: Path, snapshot_id: str,
                          max_bytes: int) -> SnapshotVerification:
        try:
            record = self._read_record(directory)
            if record.snapshot_id != snapshot_id:
                raise BackupRecoveryError("snapshot id mismatch")
            state = directory / STATE_DIR
            if not state.is_dir() or state.is_symlink():
                return SnapshotVerification(REFUSE, snapshot_id, None, None, (),
                                            (CHECKPOINT_NOT_SEALED,))
            # CheckpointJournal only ever reads an existing state directory;
            # verification itself must not create durable state.
            journal = CheckpointJournal(state)
            decision = journal.recover()
            checkpoint = decision.record
            if checkpoint is None or checkpoint.rollback_in_flight:
                return SnapshotVerification(
                    REFUSE, snapshot_id, None, None, (),
                    bound_reasons((ROLLBACK_IN_FLIGHT,)))
            if not decision.may_restore:
                return SnapshotVerification(
                    REFUSE, snapshot_id, None, checkpoint, (),
                    bound_reasons((CHECKPOINT_NOT_SEALED,)))
            reasons: list = []
            if (checkpoint.integrity_digest != record.manifest.digest()
                    or digest_bytes(canonical_bytes(checkpoint.to_document()))
                    != record.checkpoint_digest):
                reasons.append(INTEGRITY_FAILED)
            if (checkpoint.provenance_digest != record.provenance.digest()
                    or checkpoint.deployment_id != record.deployment_id
                    or checkpoint.deployment_id != record.plan.deployment_id):
                reasons.append(PROVENANCE_MISMATCH)
            if checkpoint.rollback_deployment is not None:
                reasons.append(ROLLBACK_IN_FLIGHT)
            if reasons:
                return SnapshotVerification(REFUSE, snapshot_id, record,
                                            checkpoint, (),
                                            bound_reasons(reasons))
            integrity = verify_manifest(record.manifest, directory / FILES_DIR,
                                        max_bytes=max_bytes)
            return SnapshotVerification(
                REFUSE if not integrity.verified else OK, snapshot_id, record,
                checkpoint, integrity.mismatches, integrity.reasons)
        except (BackupRecoveryError, UnicodeError, ValueError, TypeError):
            # Untrusted durable documents and identifiers can raise encode or
            # decode errors inside the merged contract validators. Those are
            # never an approval: downgrade to the same bounded REFUSE verdict.
            return SnapshotVerification(REFUSE, snapshot_id, None, None, (),
                                        bound_reasons((MANIFEST_INVALID,)))

    def _read_record(self, directory: Path) -> SnapshotRecord:
        manifest_path = directory / MANIFEST_NAME
        sidecar_path = directory / MANIFEST_DIGEST_NAME
        try:
            raw = manifest_path.read_bytes()
            sidecar = sidecar_path.read_bytes()
        except OSError as exc:
            raise BackupRecoveryError("snapshot manifest is missing") from exc
        if not raw or len(raw) > MAX_DOC_BYTES or len(sidecar) > 128:
            raise BackupRecoveryError("snapshot manifest exceeds its bound")
        try:
            expected = sidecar.decode("ascii", "strict").strip()
        except UnicodeError as exc:
            raise BackupRecoveryError(
                "snapshot manifest sidecar is not ASCII") from exc
        if not _is_digest(expected) or digest_bytes(raw) != expected:
            raise BackupRecoveryError("snapshot manifest digest mismatch")
        document = parse_bounded_document(raw)
        if canonical_bytes(document) != raw:
            raise BackupRecoveryError("snapshot manifest is not canonical")
        return parse_snapshot_document(document)

    def _abort(self, snapshot_id: str) -> None:
        staged = self._in_progress_path(snapshot_id)
        if not staged.is_dir() or staged.is_symlink():
            return
        if not contained(staged, self._snapshots):
            raise BackupRecoveryError("in-progress path escapes the snapshot root")
        try:
            shutil.rmtree(staged)
        except OSError as exc:
            raise BackupRecoveryError("in-progress snapshot could not be removed") from exc

    def _remove(self, path: Path) -> None:
        if not contained(path, self._store) or path.is_symlink():
            raise BackupRecoveryError("refusing to remove a path outside the store")
        try:
            shutil.rmtree(path)
        except OSError as exc:
            raise BackupRecoveryError("snapshot could not be removed") from exc


def _valid_limit(value: Any) -> int:
    if type(value) is not int or isinstance(value, bool):
        raise BackupRecoveryError("retention limit must be an int")
    if not 1 <= value <= MAX_SNAPSHOTS:
        raise BackupRecoveryError("retention limit is out of bound")
    return value


def _load_document(value: Any) -> Any:
    path = safe_path(value)
    if path is None:
        raise BackupRecoveryError("document path is unsafe")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise BackupRecoveryError("document could not be read") from exc
    return parse_bounded_document(raw)


def main(argv: Optional[Iterable[str]] = None) -> int:
    """CLI for snapshot operations and explicit stale-lock recovery."""
    parser = argparse.ArgumentParser(prog="lacos-snapshot")
    parser.add_argument("--store", required=True, help="caller-supplied store root")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create")
    create.add_argument("--source", required=True)
    create.add_argument("--snapshot-id", required=True)
    create.add_argument("--plan", required=True, help="JSON plan document")
    create.add_argument("--provenance", required=True, help="JSON provenance document")
    create.add_argument("--deployment", required=True)
    create.add_argument("--max-snapshots", type=int, default=DEFAULT_MAX_SNAPSHOTS)

    verify = commands.add_parser("verify")
    verify.add_argument("--snapshot-id", required=True)

    restore = commands.add_parser("restore")
    restore.add_argument("--snapshot-id", required=True)
    restore.add_argument("--restore-name", required=True)
    restore.add_argument("--deployment", required=True)
    restore.add_argument("--ack", action="append", default=[])

    commands.add_parser("list")

    prune = commands.add_parser("prune")
    prune.add_argument("--max-snapshots", type=int, default=DEFAULT_MAX_SNAPSHOTS)

    recover_lock = commands.add_parser("recover-lock")
    recover_lock.add_argument("--owner-nonce", required=True)

    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "create":
            executor = SnapshotExecutor(args.store, args.source,
                                        max_snapshots=args.max_snapshots)
            result = executor.create(
                args.snapshot_id, parse_plan_document(_load_document(args.plan)),
                parse_provenance_document(_load_document(args.provenance)),
                args.deployment)
            payload = {"status": result.status, "snapshot_id": result.snapshot_id,
                       "reasons": list(result.reasons), "pruned": list(result.pruned)}
        elif args.command == "verify":
            executor = SnapshotExecutor(args.store)
            checked = executor.verify(args.snapshot_id)
            payload = {"status": checked.status, "snapshot_id": checked.snapshot_id,
                       "reasons": list(checked.reasons),
                       "mismatches": list(checked.mismatches)}
        elif args.command == "restore":
            executor = SnapshotExecutor(args.store)
            outcome = executor.restore(
                args.snapshot_id, args.restore_name, args.deployment,
                acked_targets=tuple(args.ack))
            payload = {"status": outcome.status, "snapshot_id": outcome.snapshot_id,
                       "target_root": outcome.target_root,
                       "restored": list(outcome.restored),
                       "reasons": list(outcome.reasons)}
        elif args.command == "list":
            payload = {"status": OK, "snapshots": list(SnapshotExecutor(args.store).list())}
        elif args.command == "recover-lock":
            recovered = SnapshotExecutor(args.store).recover_lock(args.owner_nonce)
            payload = {"status": recovered.status,
                       "reasons": list(recovered.reasons)}
        else:
            pruned = SnapshotExecutor(args.store,
                                      max_snapshots=args.max_snapshots).prune()
            payload = {"status": pruned.status, "reasons": list(pruned.reasons),
                       "pruned": list(pruned.pruned)}
    except (BackupRecoveryError, UnicodeError, ValueError, TypeError):
        # Never echo an untrusted identifier or a raw decoder exception into
        # CLI output: the only bounded verdict for a corrupt artifact is REFUSE.
        print(json.dumps({"status": REFUSE, "reasons": [MANIFEST_INVALID]},
                         sort_keys=True))
        return 1
    print(json.dumps(payload, sort_keys=True))
    return 0 if payload["status"] == OK else 1


if __name__ == "__main__":
    sys.exit(main())
