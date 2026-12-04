"""Caller-rooted, bounded immutable install/rollback filesystem transaction.

This module composes the already-merged slot and snapshot primitives into one
install lifecycle under a single caller root. It does not install into a real
immutable core, run a command, verify a signature, test a guest, use a socket or
service, or grant installation permission. ``guest_acceptance`` is always
``NOT_RUN``; every health pointer is read-only caller-supplied evidence.

All durable writes go through temp-file + fsync + os.replace + directory fsync.
An ``O_CREAT|O_EXCL`` lock gives one writer per root; only the supervisor-only
``recover(owner_nonce)`` may rotate that lock.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
from typing import Any, Iterator, Optional, Sequence, Tuple

from canopy_features.atomic_updates import slot_transaction as _slots
from canopy_features.backup_recovery import contract as _contract
from canopy_features.backup_recovery.snapshot_executor import (
    SnapshotExecutor as _SnapshotExecutor,
)
from canopy_features.software_sources.capability_manifest import (
    CAPABILITIES_BY_ECOSYSTEM,
    ECOSYSTEM_IDS,
    FORBIDDEN_CAPABILITIES,
)


SCHEMA = 1
OK = "OK"
BLOCKED = "BLOCKED"
NOT_RUN = "NOT_RUN"

JOURNAL_NAME = "immutable_install.json"
POINTER_NAME = "active_install.json"
LOCK_NAME = ".immutable_install.lock"
TMP_PREFIX = ".immutable_install-"
SLOT_DIR = "slot"
SNAPSHOT_DIR = "snapshot"
INPUTS_DIR = "retained_inputs"
RETAINED_DIR = "retained_pointers"
INPUT_NAME = "input.json"

STATES = frozenset({
    "NONE", "PREPARING", "PREPARED", "CHECKPOINTING", "CHECKPOINTED",
    "ACTIVATING", "ACTIVE", "ROLLING_BACK", "ROLLED_BACK", "CLEAN",
    "ABORTED", "NEEDS_REVIEW", "UNKNOWN",
})
TERMINAL = frozenset({"ROLLED_BACK", "ABORTED", "CLEAN"})
FROZEN = frozenset({"NEEDS_REVIEW", "UNKNOWN"})

REASON_CODES = frozenset({
    "ok", "unsafe-root", "unsafe-bundle", "unsafe-data-source",
    "unsupported-ecosystem", "concurrent-install-owner",
    "untrusted-durable-state", "health-pointer-missing", "health-untrusted",
    "health-not-healthy", "capability-not-granted", "forbidden-capability",
    "bundle-digest-mismatch", "slot-digest-mismatch", "slot-state-mismatch",
    "slot-activation-failed", "slot-rollback-failed", "snapshot-failed",
    "snapshot-unverified", "staged-restore-failed", "pointer-mismatch",
    "pointer-publish-failed", "stale-token", "stale-owner-nonce",
    "generation-limit-exceeded", "retained-limit-exceeded",
    "staging-aborted", "resumable-transaction", "no-transaction",
    "recovery-required",
})

JOURNAL_KEYS = frozenset({
    "schema", "generation", "state", "owner_nonce", "token", "install_id",
    "version", "ecosystem", "slot", "bundle_digest", "health_digest",
    "snapshot_id", "snapshot_digest", "previous_pointer_digest",
    "capabilities", "reasons",
})
POINTER_KEYS = frozenset({
    "schema", "generation", "install_id", "version", "ecosystem", "slot",
    "bundle_digest", "health_digest", "snapshot_id", "snapshot_digest",
    "guest_acceptance",
})
HEALTH_KEYS = frozenset({
    "schema", "generation", "run_id", "snapshot_digest", "index_digest",
    "probe_digest", "ecosystems", "guest_acceptance",
})
HEALTH_ENTRY_KEYS = frozenset({"status", "grants", "decision_digest"})
INPUT_KEYS = frozenset({
    "schema", "deployment_id", "data_root", "bundle_root", "plan", "provenance",
})
LOCK_KEYS = frozenset({"schema", "owner", "nonce"})

MAX_GENERATION = _slots.MAX_GENERATION
MAX_DOC_BYTES = _contract.MAX_DOC_BYTES
MAX_CAPABILITIES = 8
MAX_CAPABILITY_CHARS = 64
MAX_REASONS = 16
MAX_TEMP_FILES = 16
MAX_RETAINED_POINTERS = 4

_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_INSTALL_RE = re.compile(r"inst-[a-z0-9_-]{1,32}\Z")
_VERSION_RE = re.compile(r"v[0-9]{1,6}(?:\.[0-9]{1,6}){0,2}\Z")
_TOKEN_RE = re.compile(r"install-[0-9a-f]{32}\Z")
_NONCE_RE = re.compile(r"nonce-[0-9a-f]{32}\Z")
_SLOT_RE = re.compile(r"slot-[0-9a-f]{12}\Z")
_SNAPSHOT_ID_RE = re.compile(r"snap_[0-9a-f]{16}\Z")
_RUN_RE = re.compile(r"run-[0-9a-f]{28}(?:-[0-9a-f]{12})?\Z")
_CAPABILITY_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
_HEALTH_STATUSES = frozenset({"HEALTHY", "QUARANTINED"})

_SLOT_REASONS = {
    _slots.UNSAFE_ROOT: "unsafe-root",
    _slots.UNSAFE_SOURCE: "unsafe-bundle",
    _slots.CONCURRENT_OWNER: "concurrent-install-owner",
    _slots.UNTRUSTED_STATE: "untrusted-durable-state",
    _slots.INVALID_SLOT: "unsafe-bundle",
    _slots.INVALID_DIGEST: "untrusted-durable-state",
    _slots.SLOT_EXISTS: "retained-limit-exceeded",
    _slots.SLOT_LIMIT: "retained-limit-exceeded",
    _slots.STALE_STAGING: "slot-state-mismatch",
    _slots.DIGEST_MISMATCH: "bundle-digest-mismatch",
    _slots.FILE_TOO_LARGE: "unsafe-bundle",
    _slots.TOTAL_TOO_LARGE: "unsafe-bundle",
    _slots.UNSAFE_FILE: "unsafe-bundle",
    _slots.VERIFY_FAILED: "bundle-digest-mismatch",
    _slots.POINTER_MISMATCH: "pointer-mismatch",
    _slots.STATE_MISMATCH: "slot-state-mismatch",
    _slots.MISSING_STAGING: "slot-state-mismatch",
    _slots.MISSING_DEPLOYMENT: "slot-rollback-failed",
    _slots.ACTIVATION_FAILED: "slot-activation-failed",
    _slots.STAGING_ABORTED: "staging-aborted",
    _slots.RESUME: "resumable-transaction",
    _slots.NO_TRANSACTION: "no-transaction",
}
_SNAPSHOT_REASONS = {
    "REFUSE": "snapshot-failed",
    "FAILED": "snapshot-failed",
    "SNAPSHOT_MISSING": "snapshot-unverified",
    "SNAPSHOT_IN_PROGRESS": "snapshot-failed",
    "MANIFEST_INVALID": "snapshot-unverified",
    "COPY_FAILED": "snapshot-failed",
    "WRITE_FAILED": "snapshot-failed",
    "RETENTION_BLOCKED": "retained-limit-exceeded",
    "DEPLOYMENT_CHANGED": "snapshot-failed",
    "GUEST_NOT_RUN": "snapshot-unverified",
    "INTEGRITY_FAILED": "snapshot-unverified",
    "OWNER_DATA_CONFLICT": "staged-restore-failed",
    "PROVENANCE_MISMATCH": "snapshot-unverified",
    "ROLLBACK_IN_FLIGHT": "snapshot-unverified",
    "TARGET_NOT_CONTAINED": "staged-restore-failed",
    "CHECKPOINT_NOT_SEALED": "snapshot-unverified",
    "owner-data-conflict": "staged-restore-failed",
    "checkpoint-not-sealed": "snapshot-unverified",
    "integration-failed": "snapshot-unverified",
    "snapshot-in-progress": "snapshot-failed",
    "retention-blocked": "retained-limit-exceeded",
    "copy-failed": "snapshot-failed",
    "write-failed": "snapshot-failed",
    "guest-not-run": "snapshot-unverified",
    "deployment-changed": "snapshot-failed",
    "provenance-mismatch": "snapshot-unverified",
    "rollback-in-flight": "snapshot-unverified",
    "target-not-contained": "staged-restore-failed",
}


class ImmutableInstallError(ValueError):
    """A bounded, fail-closed reason; never raw text from untrusted bytes."""

    def __init__(self, reason: str):
        bounded = reason if type(reason) is str and reason in REASON_CODES \
            else "untrusted-durable-state"
        super().__init__(bounded)
        self.reason = bounded


@dataclass(frozen=True)
class InstallBundle:
    install_id: str
    version: str
    ecosystem: str
    source_root: Path
    expected_digest: str
    capabilities: Tuple[str, ...]


@dataclass(frozen=True)
class InstallResult:
    state: str
    status: str
    reasons: Tuple[str, ...]
    generation: int
    token: str
    owner_nonce: str
    install_id: str
    bundle_digest: str
    snapshot_id: str
    guest_acceptance: str

    @property
    def ok(self) -> bool:
        return self.status == OK

    def to_document(self) -> dict:
        return {
            "state": self.state,
            "status": self.status,
            "reasons": list(self.reasons[:MAX_REASONS]),
            "generation": self.generation,
            "token": self.token,
            "owner_nonce": self.owner_nonce,
            "install_id": self.install_id,
            "bundle_digest": self.bundle_digest,
            "snapshot_id": self.snapshot_id,
            "guest_acceptance": self.guest_acceptance,
        }


@dataclass(frozen=True)
class InstallSnapshot:
    state: str
    status: str
    generation: int
    owner_nonce: str
    token: str
    install_id: str
    version: str
    ecosystem: str
    bundle_digest: str
    health_digest: str
    snapshot_id: str
    active_slot: str
    slot_state: str
    reasons: Tuple[str, ...]
    guest_acceptance: str

    @property
    def ok(self) -> bool:
        return self.status == OK

    def to_document(self) -> dict:
        return {
            "state": self.state,
            "status": self.status,
            "generation": self.generation,
            "owner_nonce": self.owner_nonce,
            "token": self.token,
            "install_id": self.install_id,
            "version": self.version,
            "ecosystem": self.ecosystem,
            "bundle_digest": self.bundle_digest,
            "health_digest": self.health_digest,
            "snapshot_id": self.snapshot_id,
            "active_slot": self.active_slot,
            "slot_state": self.slot_state,
            "reasons": list(self.reasons[:MAX_REASONS]),
            "guest_acceptance": self.guest_acceptance,
        }


def _canonical(document: dict) -> bytes:
    return _contract.canonical_bytes(document)


def _digest_bytes(payload: bytes) -> str:
    return _contract.digest_bytes(payload)


def _digest(value: Any) -> str:
    if type(value) is not str or _DIGEST_RE.fullmatch(value) is None:
        raise ImmutableInstallError("untrusted-durable-state")
    return value


def _bounded_int(value: Any, low: int, high: int) -> int:
    if type(value) is not int or isinstance(value, bool) or not low <= value <= high:
        raise ImmutableInstallError("untrusted-durable-state")
    return value


def _reasons(value: Any) -> Tuple[str, ...]:
    if type(value) is not list or len(value) > MAX_REASONS or any(
            type(item) is not str or len(item.encode("utf-8")) > 64
            or item not in REASON_CODES for item in value):
        raise ImmutableInstallError("untrusted-durable-state")
    return tuple(value)


def _map_slot(reason: str) -> str:
    return _SLOT_REASONS.get(reason, "untrusted-durable-state")


def _map_snapshot(reasons: Sequence[str]) -> str:
    for reason in reasons:
        mapped = _SNAPSHOT_REASONS.get(reason)
        if mapped:
            return mapped
    return "snapshot-failed"


def digest_install_source(source: Any) -> str:
    """Read-only bundle digest; delegates unchanged to merged slot digesting."""
    try:
        return _slots.digest_source(source)
    except _slots.SlotTransactionError as exc:
        raise ImmutableInstallError(_map_slot(exc.reason)) from exc
    except (OSError, ValueError, TypeError) as exc:
        raise ImmutableInstallError("unsafe-bundle") from exc


def install_key(install_id: Any, version: Any) -> str:
    """Pure, stable 12-hex label from validated install identity."""
    if (type(install_id) is not str or _INSTALL_RE.fullmatch(install_id) is None
            or type(version) is not str or _VERSION_RE.fullmatch(version) is None):
        raise ImmutableInstallError("unsafe-bundle")
    return hashlib.sha256(_canonical({
        "install_id": install_id, "version": version,
    })).hexdigest()[:12]


def _fsync_dir(directory: Path) -> None:
    # Windows does not permit opening a directory handle through os.open; the
    # POSIX CI path fsyncs the parent directory after every replace/unlink.
    if os.name == "nt":
        return
    fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_write(path: Path, payload: bytes) -> None:
    if len(payload) > MAX_DOC_BYTES:
        raise ImmutableInstallError("untrusted-durable-state")
    directory = path.parent
    if not directory.is_dir() or directory.is_symlink():
        raise ImmutableInstallError("unsafe-root")
    temporary = directory / (TMP_PREFIX + secrets.token_hex(12))
    try:
        fd = os.open(str(temporary), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temporary), str(path))
        _fsync_dir(directory)
    except OSError as exc:
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
        raise ImmutableInstallError("unsafe-root") from exc


def _read_canonical(path: Path, reason: str = "untrusted-durable-state") -> Optional[dict]:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise ImmutableInstallError(reason) from exc
    if len(raw) > MAX_DOC_BYTES:
        raise ImmutableInstallError(reason)
    try:
        document = _contract.parse_bounded_document(raw)
    except _contract.BackupRecoveryError as exc:
        raise ImmutableInstallError(reason) from exc
    if type(document) is not dict or _canonical(document) != raw:
        raise ImmutableInstallError(reason)
    return document


def _safe_directory(value: Any, reason: str) -> Path:
    candidate = _contract.safe_path(value)
    if candidate is None or not candidate.is_dir() or candidate.is_symlink():
        raise ImmutableInstallError(reason)
    return candidate


def _parse_journal(document: Any) -> dict:
    if type(document) is not dict or set(document) != JOURNAL_KEYS:
        raise ImmutableInstallError("untrusted-durable-state")
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise ImmutableInstallError("untrusted-durable-state")
    state = document["state"]
    if type(state) is not str or state not in STATES:
        raise ImmutableInstallError("untrusted-durable-state")
    generation = _bounded_int(document["generation"], 0, MAX_GENERATION)
    nonce = document["owner_nonce"]
    if nonce != "" and (type(nonce) is not str or _NONCE_RE.fullmatch(nonce) is None):
        raise ImmutableInstallError("untrusted-durable-state")
    token = document["token"]
    if token != "" and (type(token) is not str or _TOKEN_RE.fullmatch(token) is None):
        raise ImmutableInstallError("untrusted-durable-state")
    install_id = document["install_id"]
    if install_id != "" and (type(install_id) is not str
                             or _INSTALL_RE.fullmatch(install_id) is None):
        raise ImmutableInstallError("untrusted-durable-state")
    version = document["version"]
    if version != "" and (type(version) is not str
                          or _VERSION_RE.fullmatch(version) is None):
        raise ImmutableInstallError("untrusted-durable-state")
    ecosystem = document["ecosystem"]
    if ecosystem != "" and (type(ecosystem) is not str or ecosystem not in ECOSYSTEM_IDS):
        raise ImmutableInstallError("untrusted-durable-state")
    slot = document["slot"]
    if slot != "" and (type(slot) is not str or _SLOT_RE.fullmatch(slot) is None):
        raise ImmutableInstallError("untrusted-durable-state")
    snapshot_id = document["snapshot_id"]
    if snapshot_id != "" and (type(snapshot_id) is not str
                              or _SNAPSHOT_ID_RE.fullmatch(snapshot_id) is None):
        raise ImmutableInstallError("untrusted-durable-state")
    raw_capabilities = document["capabilities"]
    if type(raw_capabilities) is not list or len(raw_capabilities) > MAX_CAPABILITIES:
        raise ImmutableInstallError("untrusted-durable-state")
    capabilities: list = []
    for item in raw_capabilities:
        if (type(item) is not str or len(item) > MAX_CAPABILITY_CHARS
                or _CAPABILITY_RE.fullmatch(item) is None):
            raise ImmutableInstallError("untrusted-durable-state")
        capabilities.append(item)
    if len(set(capabilities)) != len(capabilities):
        raise ImmutableInstallError("untrusted-durable-state")
    previous_pointer_digest = document["previous_pointer_digest"]
    if previous_pointer_digest != "":
        _digest(previous_pointer_digest)
    return {
        "schema": SCHEMA,
        "generation": generation,
        "state": state,
        "owner_nonce": nonce,
        "token": token,
        "install_id": install_id,
        "version": version,
        "ecosystem": ecosystem,
        "slot": slot,
        "bundle_digest": _digest(document["bundle_digest"]),
        "health_digest": _digest(document["health_digest"]),
        "snapshot_id": snapshot_id,
        "snapshot_digest": ("" if document["snapshot_digest"] == ""
                            else _digest(document["snapshot_digest"])),
        "previous_pointer_digest": previous_pointer_digest,
        "capabilities": tuple(capabilities),
        "reasons": _reasons(document["reasons"]),
    }


def _parse_pointer(document: Any) -> dict:
    if type(document) is not dict or set(document) != POINTER_KEYS:
        raise ImmutableInstallError("pointer-mismatch")
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise ImmutableInstallError("pointer-mismatch")
    if document["guest_acceptance"] != NOT_RUN:
        raise ImmutableInstallError("pointer-mismatch")
    install_id = document["install_id"]
    if type(install_id) is not str or _INSTALL_RE.fullmatch(install_id) is None:
        raise ImmutableInstallError("pointer-mismatch")
    version = document["version"]
    if type(version) is not str or _VERSION_RE.fullmatch(version) is None:
        raise ImmutableInstallError("pointer-mismatch")
    ecosystem = document["ecosystem"]
    if type(ecosystem) is not str or ecosystem not in ECOSYSTEM_IDS:
        raise ImmutableInstallError("pointer-mismatch")
    slot = document["slot"]
    if type(slot) is not str or _SLOT_RE.fullmatch(slot) is None:
        raise ImmutableInstallError("pointer-mismatch")
    snapshot_id = document["snapshot_id"]
    if type(snapshot_id) is not str or _SNAPSHOT_ID_RE.fullmatch(snapshot_id) is None:
        raise ImmutableInstallError("pointer-mismatch")
    return {
        "schema": SCHEMA,
        "generation": _bounded_int(document["generation"], 1, MAX_GENERATION),
        "install_id": install_id,
        "version": version,
        "ecosystem": ecosystem,
        "slot": slot,
        "bundle_digest": _digest(document["bundle_digest"]),
        "health_digest": _digest(document["health_digest"]),
        "snapshot_id": snapshot_id,
        "snapshot_digest": _digest(document["snapshot_digest"]),
        "guest_acceptance": NOT_RUN,
    }


def _parse_health(document: Any) -> dict:
    """Read the frozen source-health pointer schema without importing its module."""
    if type(document) is not dict or set(document) != HEALTH_KEYS:
        raise ImmutableInstallError("health-untrusted")
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise ImmutableInstallError("health-untrusted")
    run_id = document["run_id"]
    if type(run_id) is not str or _RUN_RE.fullmatch(run_id) is None:
        raise ImmutableInstallError("health-untrusted")
    _bounded_int(document["generation"], 1, MAX_GENERATION)
    for key in ("snapshot_digest", "index_digest", "probe_digest"):
        _digest(document[key])
    if document["guest_acceptance"] != NOT_RUN:
        raise ImmutableInstallError("health-untrusted")
    raw = document["ecosystems"]
    if type(raw) is not dict or set(raw) != set(ECOSYSTEM_IDS):
        raise ImmutableInstallError("health-untrusted")
    ecosystems = {}
    for name in ECOSYSTEM_IDS:
        entry = raw[name]
        if type(entry) is not dict or set(entry) != HEALTH_ENTRY_KEYS:
            raise ImmutableInstallError("health-untrusted")
        if entry["status"] not in _HEALTH_STATUSES:
            raise ImmutableInstallError("health-untrusted")
        grants = entry["grants"]
        allowed = CAPABILITIES_BY_ECOSYSTEM[name]
        if type(grants) is not list or len(grants) > len(allowed):
            raise ImmutableInstallError("health-untrusted")
        for grant in grants:
            if type(grant) is not str or grant not in allowed:
                raise ImmutableInstallError("health-untrusted")
        if len(set(grants)) != len(grants):
            raise ImmutableInstallError("health-untrusted")
        ecosystems[name] = {
            "status": entry["status"],
            "grants": tuple(grants),
            "decision_digest": _digest(entry["decision_digest"]),
        }
    return {"ecosystems": ecosystems, "run_id": run_id}


class ImmutableInstallExecutor:
    """Bounded install transaction over separate caller-owned roots."""

    def __init__(self, root: Any, health_root: Any = None):
        self._root = _safe_directory(root, "unsafe-root")
        self._health_root = (None if health_root is None else
                             _safe_directory(health_root, "health-pointer-missing"))
        self._journal_path = self._root / JOURNAL_NAME
        self._pointer_path = self._root / POINTER_NAME
        self._lock_path = self._root / LOCK_NAME
        self._slot_root = self._root / SLOT_DIR
        self._snapshot_root = self._root / SNAPSHOT_DIR
        self._inputs_dir = self._root / INPUTS_DIR
        self._retained_dir = self._root / RETAINED_DIR

    # -- durable read helpers -----------------------------------------
    def _journal(self) -> Optional[dict]:
        document = _read_canonical(self._journal_path)
        return None if document is None else _parse_journal(document)

    def _pointer(self) -> Optional[dict]:
        document = _read_canonical(self._pointer_path, "pointer-mismatch")
        return None if document is None else _parse_pointer(document)

    def _health(self) -> dict:
        if self._health_root is None:
            raise ImmutableInstallError("health-pointer-missing")
        document = _read_canonical(
            self._health_root / "active_health.json", "health-untrusted")
        if document is None:
            raise ImmutableInstallError("health-pointer-missing")
        parsed = _parse_health(document)
        parsed["digest"] = _digest_bytes(_canonical(document))
        return parsed

    def _slot(self) -> _slots.SlotTransaction:
        return _slots.SlotTransaction(self._slot_root)

    def _ensure_slot_root(self) -> None:
        """Lazy, bounded layout creation inside the exclusive writer only."""
        if not self._slot_root.exists():
            self._slot_root.mkdir(parents=True, exist_ok=False)
        if not self._slot_root.is_dir() or self._slot_root.is_symlink():
            raise ImmutableInstallError("unsafe-root")

    def _slot_marker(self) -> Optional[dict]:
        if not self._slot_root.is_dir() or self._slot_root.is_symlink():
            return None
        path = self._slot().marker_path
        document = _read_canonical(path)
        if document is None:
            return None
        expected = {
            "schema", "generation", "state", "target_slot", "target_digest",
            "previous_slot", "previous_digest", "manifest", "previous_manifest",
            "reasons",
        }
        if set(document) != expected or document["schema"] != SCHEMA:
            raise ImmutableInstallError("untrusted-durable-state")
        if document["target_slot"] != "":
            if type(document["target_slot"]) is not str \
                    or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", document["target_slot"]):
                raise ImmutableInstallError("untrusted-durable-state")
        return document

    def _snapshot(self, data_root: Any) -> _SnapshotExecutor:
        if not self._snapshot_root.is_dir():
            self._snapshot_root.mkdir(parents=True, exist_ok=True)
        if self._snapshot_root.is_symlink():
            raise ImmutableInstallError("unsafe-root")
        source = _safe_directory(data_root, "unsafe-data-source")
        return _SnapshotExecutor(self._snapshot_root, source)

    def _inputs(self) -> Optional[dict]:
        document = _read_canonical(self._inputs_dir / INPUT_NAME)
        if document is None:
            return None
        if type(document) is not dict or set(document) != INPUT_KEYS:
            raise ImmutableInstallError("untrusted-durable-state")
        if type(document["schema"]) is not int or document["schema"] != SCHEMA:
            raise ImmutableInstallError("untrusted-durable-state")
        if type(document["deployment_id"]) is not str or not re.fullmatch(
                r"[A-Za-z0-9._-]{1,64}", document["deployment_id"]):
            raise ImmutableInstallError("untrusted-durable-state")
        if len(_canonical(document)) > MAX_DOC_BYTES:
            raise ImmutableInstallError("untrusted-durable-state")
        try:
            plan = _contract.parse_plan_document(document["plan"])
            provenance = _contract.parse_provenance_document(document["provenance"])
        except _contract.BackupRecoveryError as exc:
            raise ImmutableInstallError("untrusted-durable-state") from exc
        source = _contract.safe_path(document["data_root"])
        if source is None or not source.is_dir() or source.is_symlink():
            raise ImmutableInstallError("unsafe-data-source")
        bundle_root = _contract.safe_path(document["bundle_root"])
        if bundle_root is None or not bundle_root.is_dir() or bundle_root.is_symlink():
            raise ImmutableInstallError("unsafe-bundle")
        return {
            "deployment_id": document["deployment_id"],
            "data_root": source,
            "bundle_root": bundle_root,
            "plan": plan,
            "provenance": provenance,
        }

    def _write_inputs(self, bundle: Any, data_root: Any, plan: Any,
                      provenance: Any, deployment_id: str) -> None:
        if type(deployment_id) is not str or not re.fullmatch(
                r"[A-Za-z0-9._-]{1,64}", deployment_id):
            raise ImmutableInstallError("unsafe-data-source")
        source = _safe_directory(data_root, "unsafe-data-source")
        try:
            checked_plan = (
                plan if isinstance(plan, _contract.BackupPlan)
                else _contract.parse_plan_document(plan))
            checked_provenance = (
                provenance if isinstance(provenance, _contract.ProvenanceRecord)
                else _contract.parse_provenance_document(provenance))
        except _contract.BackupRecoveryError as exc:
            raise ImmutableInstallError("snapshot-failed") from exc
        if (checked_plan.deployment_id != deployment_id
                or checked_provenance.deployment_id != deployment_id):
            raise ImmutableInstallError("snapshot-failed")
        if checked_provenance.plan_id != checked_plan.plan_id:
            raise ImmutableInstallError("snapshot-failed")
        document = {
            "schema": SCHEMA,
            "deployment_id": deployment_id,
            "data_root": str(source),
            "bundle_root": str(_safe_directory(bundle.source_root, "unsafe-bundle")),
            "plan": checked_plan.to_document(),
            "provenance": checked_provenance.to_document(),
        }
        if len(_canonical(document)) > MAX_DOC_BYTES:
            raise ImmutableInstallError("untrusted-durable-state")
        self._inputs_dir.mkdir(parents=True, exist_ok=True)
        if self._inputs_dir.is_symlink():
            raise ImmutableInstallError("unsafe-root")
        _atomic_write(self._inputs_dir / INPUT_NAME, _canonical(document))

    def _retain_pointer(self, raw: bytes) -> str:
        digest = _digest_bytes(raw)
        self._retained_dir.mkdir(parents=True, exist_ok=True)
        if self._retained_dir.is_symlink():
            raise ImmutableInstallError("unsafe-root")
        name = "pointer_" + digest[:16] + ".json"
        path = self._retained_dir / name
        if not _contract.contained(path, self._retained_dir):
            raise ImmutableInstallError("unsafe-root")
        if not path.exists():
            _atomic_write(path, raw)
        try:
            candidates = sorted(
                item for item in self._retained_dir.iterdir()
                if item.is_file() and item.name.startswith("pointer_")
                and item.name.endswith(".json"))
        except OSError as exc:
            raise ImmutableInstallError("unsafe-root") from exc
        if len(candidates) > MAX_RETAINED_POINTERS:
            raise ImmutableInstallError("retained-limit-exceeded")
        return digest

    def _retained_pointer_raw(self, digest: str) -> Optional[bytes]:
        if not digest:
            return None
        path = self._retained_dir / ("pointer_" + digest[:16] + ".json")
        if not path.is_file() or path.is_symlink() or not _contract.contained(
                path, self._retained_dir):
            return None
        try:
            raw = path.read_bytes()
        except OSError:
            return None
        return raw if _digest_bytes(raw) == digest and len(raw) <= MAX_DOC_BYTES else None

    # -- single-writer lock --------------------------------------------
    @contextmanager
    def _writer(self, nonce: str = "") -> Iterator[str]:
        """Hold the exclusive lock, recording a real owner nonce in durable bytes.

        A follow-up phase reuses the journal nonce; a fresh prepare generates one
        before taking the lock. A child process that dies before its ``finally``
        can therefore leave a lock that the supervisor can rotate exactly.
        """
        if nonce:
            if type(nonce) is not str or _NONCE_RE.fullmatch(nonce) is None:
                raise ImmutableInstallError("stale-owner-nonce")
        else:
            journal = self._journal()
            nonce = (journal["owner_nonce"] if journal is not None
                     and journal["owner_nonce"] else
                     "nonce-" + secrets.token_hex(16))
        try:
            fd = os.open(str(self._lock_path),
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as exc:
            raise ImmutableInstallError("concurrent-install-owner") from exc
        except OSError as exc:
            raise ImmutableInstallError("unsafe-root") from exc
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(_canonical({
                    "schema": SCHEMA, "owner": "immutable-install", "nonce": nonce,
                }))
                handle.flush()
                os.fsync(handle.fileno())
            _fsync_dir(self._root)
            yield nonce
        finally:
            try:
                if self._lock_path.exists():
                    self._lock_path.unlink()
                    _fsync_dir(self._root)
            except OSError:
                pass

    # -- bounded results -----------------------------------------------
    def _result(self, state: str, status: str, reasons: Sequence[str],
                journal: Optional[dict] = None, token: str = "",
                nonce: str = "") -> InstallResult:
        journal = journal or {}
        return InstallResult(
            state if state in STATES else "UNKNOWN", status,
            tuple(dict.fromkeys(reasons))[:MAX_REASONS],
            _bounded_int(journal.get("generation", 0), 0, MAX_GENERATION),
            token, nonce or str(journal.get("owner_nonce", "")),
            str(journal.get("install_id", "")),
            str(journal.get("bundle_digest", "")),
            str(journal.get("snapshot_id", "")), NOT_RUN)

    def _blocked(self, state: str, reason: str,
                 journal: Optional[dict] = None) -> InstallResult:
        return self._result(state, BLOCKED, (reason,), journal)

    def _write_journal(self, journal: dict, state: str, generation: int,
                       token: str) -> dict:
        if generation > MAX_GENERATION:
            raise ImmutableInstallError("generation-limit-exceeded")
        updated = dict(journal)
        updated.update({
            "schema": SCHEMA,
            "generation": generation,
            "state": state,
            "token": token,
            "reasons": [],
        })
        _atomic_write(self._journal_path, _canonical(updated))
        return updated

    @staticmethod
    def _validate_bundle(bundle: Any) -> InstallBundle:
        if not isinstance(bundle, InstallBundle):
            raise ImmutableInstallError("unsafe-bundle")
        if (type(bundle.install_id) is not str
                or _INSTALL_RE.fullmatch(bundle.install_id) is None
                or type(bundle.version) is not str
                or _VERSION_RE.fullmatch(bundle.version) is None
                or type(bundle.ecosystem) is not str
                or bundle.ecosystem not in ECOSYSTEM_IDS
                or type(bundle.expected_digest) is not str
                or _DIGEST_RE.fullmatch(bundle.expected_digest) is None):
            raise ImmutableInstallError("unsafe-bundle")
        capabilities = bundle.capabilities
        if (type(capabilities) not in (tuple, list)
                or not 1 <= len(capabilities) <= MAX_CAPABILITIES):
            raise ImmutableInstallError("unsafe-bundle")
        for capability in capabilities:
            if (type(capability) is not str
                    or len(capability) > MAX_CAPABILITY_CHARS
                    or _CAPABILITY_RE.fullmatch(capability) is None):
                raise ImmutableInstallError("unsafe-bundle")
            if capability in FORBIDDEN_CAPABILITIES:
                raise ImmutableInstallError("forbidden-capability")
        if len(set(capabilities)) != len(capabilities):
            raise ImmutableInstallError("unsafe-bundle")
        _safe_directory(bundle.source_root, "unsafe-bundle")
        return bundle

    def _read_health_for(self, bundle: InstallBundle) -> Tuple[dict, str]:
        health = self._health()
        entry = health["ecosystems"][bundle.ecosystem]
        if entry["status"] != "HEALTHY":
            raise ImmutableInstallError("health-not-healthy")
        grants = entry["grants"]
        for capability in bundle.capabilities:
            if capability not in grants:
                raise ImmutableInstallError("capability-not-granted")
        return health, health["digest"]

    @staticmethod
    def _check_writer_nonce(journal: Optional[dict], lock_nonce: str) -> None:
        """A lock taken for an existing journal must belong to that journal."""
        if journal is not None and journal["owner_nonce"] != lock_nonce:
            raise ImmutableInstallError("stale-owner-nonce")

    @staticmethod
    def _check_token(journal: Optional[dict], token: Any) -> None:
        if journal is None or type(token) is not str or journal["token"] != token \
                or not _TOKEN_RE.fullmatch(token):
            raise ImmutableInstallError("stale-token")

    def _check_health_unchanged(self, journal: dict) -> None:
        health = self._health()
        if health["digest"] != journal["health_digest"]:
            raise ImmutableInstallError("health-untrusted")

    @staticmethod
    def _check_cross(journal: dict, pointer: Optional[dict],
                     marker: Optional[dict]) -> None:
        if marker is not None:
            if (marker.get("state") not in _slots.STATES
                    or marker.get("target_digest") != journal["bundle_digest"]):
                raise ImmutableInstallError("slot-digest-mismatch")
        if pointer is not None and journal["state"] in ("ACTIVE", "ROLLING_BACK"):
            if (pointer["bundle_digest"] != journal["bundle_digest"]
                    or pointer["health_digest"] != journal["health_digest"]
                    or pointer["snapshot_id"] != journal["snapshot_id"]
                    or pointer["snapshot_digest"] != journal["snapshot_digest"]):
                raise ImmutableInstallError("pointer-mismatch")
            if marker is not None and (
                    marker.get("state") != "ACTIVE"
                    or marker.get("target_slot") != pointer["slot"]
                    or marker.get("target_slot") != journal["slot"]):
                raise ImmutableInstallError("pointer-mismatch")

    def _check_terminal(self, journal: dict, pointer: Optional[dict]) -> None:
        expected = journal["previous_pointer_digest"]
        if expected:
            raw = self._retained_pointer_raw(expected)
            if raw is None or pointer is None:
                raise ImmutableInstallError("pointer-mismatch")
            if _digest_bytes(_canonical(pointer)) != expected:
                # A rollback deliberately re-serializes the retained prior
                # pointer at a higher generation. Accept only that one delta:
                # every other field must match the retained bytes exactly.
                prior = _read_canonical_from_bytes(raw, "pointer-mismatch")
                candidate = dict(pointer)
                prior_generation = prior["generation"]
                if candidate["generation"] <= prior_generation:
                    raise ImmutableInstallError("pointer-mismatch")
                candidate["generation"] = prior_generation
                if _canonical(candidate) != raw:
                    raise ImmutableInstallError("pointer-mismatch")
        elif pointer is not None:
            raise ImmutableInstallError("pointer-mismatch")

    # -- public state machine ------------------------------------------
    def inspect(self) -> InstallSnapshot:
        """Read-only durable view; never takes the writer lock."""
        journal: Optional[dict] = None
        try:
            journal = self._journal()
            pointer = self._pointer()
            marker = self._slot_marker()
            if journal is None:
                if pointer is not None:
                    raise ImmutableInstallError("untrusted-durable-state")
                return InstallSnapshot(
                    "NONE", OK, 0, "", "", "", "", "", "", "", "", "", "NONE",
                    ("no-transaction",), NOT_RUN)
            if journal["state"] not in FROZEN:
                self._check_cross(journal, pointer, marker)
            if journal["state"] in TERMINAL:
                self._check_terminal(journal, pointer)
            slot_state = marker["state"] if marker is not None else "UNKNOWN"
            return InstallSnapshot(
                journal["state"], OK, journal["generation"], journal["owner_nonce"],
                journal["token"], journal["install_id"], journal["version"],
                journal["ecosystem"], journal["bundle_digest"],
                journal["health_digest"], journal["snapshot_id"],
                pointer["slot"] if pointer is not None else "", slot_state,
                journal["reasons"], NOT_RUN)
        except ImmutableInstallError as exc:
            state = "UNKNOWN" if exc.reason == "untrusted-durable-state" else "NEEDS_REVIEW"
            generation = journal["generation"] if journal is not None else 0
            return InstallSnapshot(
                state, BLOCKED, generation,
                journal["owner_nonce"] if journal is not None else "", "",
                journal["install_id"] if journal is not None else "",
                journal["version"] if journal is not None else "",
                journal["ecosystem"] if journal is not None else "",
                journal["bundle_digest"] if journal is not None else "",
                journal["health_digest"] if journal is not None else "",
                journal["snapshot_id"] if journal is not None else "",
                "", "UNKNOWN", (exc.reason,), NOT_RUN)

    def prepare(self, bundle: Any, plan: Any, provenance: Any,
                data_root: Any, deployment_id: str) -> InstallResult:
        journal: Optional[dict] = None
        state = "NONE"
        try:
            checked = self._validate_bundle(bundle)
            digest = digest_install_source(checked.source_root)
            if digest != checked.expected_digest:
                raise ImmutableInstallError("bundle-digest-mismatch")
            _health, health_digest = self._read_health_for(checked)
            del _health
            nonce = "nonce-" + secrets.token_hex(16)
            with self._writer(nonce):
                journal = self._journal()
                pointer = self._pointer()
                state = journal["state"] if journal is not None else "NONE"
                if journal is not None and state not in TERMINAL:
                    raise ImmutableInstallError("recovery-required")
                self._check_terminal(journal or {
                    "previous_pointer_digest": "", "state": "NONE"}, pointer)
                self._write_inputs(checked, data_root, plan, provenance, deployment_id)
                base = journal["generation"] if journal is not None else 0
                if base + 5 > MAX_GENERATION:
                    raise ImmutableInstallError("generation-limit-exceeded")
                token = "install-" + secrets.token_hex(16)
                snapshot_id = "snap_" + digest[:16]
                slot = "slot-" + digest[:12]
                prior_raw = _canonical(pointer) if pointer is not None else b""
                prior_digest = self._retain_pointer(prior_raw) if pointer else ""
                pending = {
                    "schema": SCHEMA, "generation": base, "state": state,
                    "owner_nonce": nonce, "token": token,
                    "install_id": checked.install_id, "version": checked.version,
                    "ecosystem": checked.ecosystem, "slot": slot,
                    "bundle_digest": digest, "health_digest": health_digest,
                    "snapshot_id": snapshot_id, "snapshot_digest": "",
                    "previous_pointer_digest": prior_digest,
                    "capabilities": tuple(checked.capabilities), "reasons": [],
                }
                self._write_journal(pending, "PREPARING", base + 1, token)
                self._ensure_slot_root()
                try:
                    outcome = self._slot().stage(
                        checked.source_root, slot, digest)
                except _slots.SlotTransactionError as exc:
                    reason = _map_slot(exc.reason)
                    self._write_journal(pending, "ABORTED", base + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(pending, generation=base + 2))
                if not outcome.ok:
                    reason = _map_slot(outcome.reasons[0]) if outcome.reasons \
                        else "staging-aborted"
                    self._write_journal(pending, "ABORTED", base + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(pending, generation=base + 2))
                journal = self._write_journal(
                    pending, "PREPARED", base + 3, token)
                return self._result("PREPARED", OK, (), journal, token, nonce)
        except ImmutableInstallError as exc:
            return self._blocked(state, exc.reason, journal)

    def checkpoint(self, token: Any) -> InstallResult:
        journal: Optional[dict] = None
        state = "NEEDS_REVIEW"
        try:
            with self._writer() as lock_nonce:
                journal = self._journal()
                state = journal["state"] if journal is not None else "NONE"
                self._check_writer_nonce(journal, lock_nonce)
                self._check_token(journal, token)
                if state != "PREPARED":
                    raise ImmutableInstallError("slot-state-mismatch")
                self._check_health_unchanged(journal)
                inputs = self._inputs()
                if inputs is None:
                    raise ImmutableInstallError("recovery-required")
                marker = self._slot_marker()
                if marker is None or marker.get("state") != "STAGED" \
                        or marker.get("target_digest") != journal["bundle_digest"]:
                    raise ImmutableInstallError("slot-digest-mismatch")
                generation = journal["generation"]
                if generation + 3 > MAX_GENERATION:
                    raise ImmutableInstallError("generation-limit-exceeded")
                next_token = "install-" + secrets.token_hex(16)
                self._write_journal(journal, "CHECKPOINTING", generation + 1, token)
                try:
                    snapshot = self._snapshot(inputs["data_root"])
                    outcome = snapshot.create(
                        journal["snapshot_id"], inputs["plan"],
                        inputs["provenance"], inputs["deployment_id"])
                except (_contract.BackupRecoveryError, ImmutableInstallError) as exc:
                    reason = "snapshot-failed"
                    if isinstance(exc, ImmutableInstallError):
                        reason = exc.reason
                    self._write_journal(journal, "ABORTED", generation + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(journal, generation=generation + 2))
                if not outcome.ok:
                    reason = _map_snapshot(outcome.reasons)
                    self._write_journal(journal, "ABORTED", generation + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(journal, generation=generation + 2))
                verified = snapshot.verify(journal["snapshot_id"])
                if not verified.verified or verified.record is None:
                    reason = _map_snapshot(verified.reasons or verified.mismatches)
                    self._write_journal(journal, "ABORTED", generation + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(journal, generation=generation + 2))
                updated = dict(journal)
                updated["snapshot_digest"] = verified.record.checkpoint_digest
                journal = self._write_journal(
                    updated, "CHECKPOINTED", generation + 2, next_token)
                return self._result("CHECKPOINTED", OK, (), journal,
                                    next_token, journal["owner_nonce"])
        except ImmutableInstallError as exc:
            return self._blocked(state, exc.reason, journal)

    def _publish_pointer(self, document: dict) -> None:
        self._pointer_changed = True
        _atomic_write(self._pointer_path, _canonical(document))

    def activate(self, token: Any) -> InstallResult:
        journal: Optional[dict] = None
        state = "NEEDS_REVIEW"
        try:
            with self._writer() as lock_nonce:
                journal = self._journal()
                state = journal["state"] if journal is not None else "NONE"
                self._check_writer_nonce(journal, lock_nonce)
                self._check_token(journal, token)
                if state != "CHECKPOINTED":
                    raise ImmutableInstallError("slot-state-mismatch")
                self._check_health_unchanged(journal)
                if not journal["snapshot_digest"]:
                    raise ImmutableInstallError("snapshot-unverified")
                pointer = self._pointer()
                marker = self._slot_marker()
                if marker is None or marker.get("state") != "STAGED" \
                        or marker.get("target_digest") != journal["bundle_digest"]:
                    raise ImmutableInstallError("slot-digest-mismatch")
                generation = journal["generation"]
                if generation + 3 > MAX_GENERATION:
                    raise ImmutableInstallError("generation-limit-exceeded")
                verification_inputs = self._inputs()
                if verification_inputs is None:
                    raise ImmutableInstallError("recovery-required")
                if digest_install_source(verification_inputs["bundle_root"]) != \
                        journal["bundle_digest"]:
                    raise ImmutableInstallError("bundle-digest-mismatch")
                next_token = "install-" + secrets.token_hex(16)
                self._write_journal(journal, "ACTIVATING", generation + 1, token)
                verified = self._snapshot(verification_inputs["data_root"]).verify(
                    journal["snapshot_id"])
                if not verified.verified or verified.record is None or \
                        verified.record.checkpoint_digest != journal["snapshot_digest"]:
                    reason = _map_snapshot(verified.reasons or verified.mismatches) \
                        if verified.reasons or verified.mismatches \
                        else "snapshot-unverified"
                    self._write_journal(journal, "ABORTED", generation + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(journal, generation=generation + 2))
                slot_result = self._slot().verify()
                if not slot_result.ok:
                    reason = _map_slot(slot_result.reasons[0]) \
                        if slot_result.reasons else "bundle-digest-mismatch"
                    self._write_journal(journal, "ABORTED", generation + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(journal, generation=generation + 2))
                if pointer is not None and pointer["bundle_digest"] != \
                        marker.get("previous_digest"):
                    raise ImmutableInstallError("pointer-mismatch")
                result = self._slot().activate()
                if not result.ok:
                    reason = _map_slot(result.reasons[0]) if result.reasons \
                        else "slot-activation-failed"
                    self._write_journal(journal, "ABORTED", generation + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(journal, generation=generation + 2))
                raw_prior = pointer and _canonical(pointer) or b""
                prior_digest = journal["previous_pointer_digest"]
                if (prior_digest and _digest_bytes(raw_prior) != prior_digest) or (
                        not prior_digest and pointer is not None):
                    raise ImmutableInstallError("pointer-mismatch")
                document = {
                    "schema": SCHEMA,
                    "generation": min(MAX_GENERATION, max(generation + 2, 1)),
                    "install_id": journal["install_id"],
                    "version": journal["version"],
                    "ecosystem": journal["ecosystem"],
                    "slot": journal["slot"],
                    "bundle_digest": journal["bundle_digest"],
                    "health_digest": journal["health_digest"],
                    "snapshot_id": journal["snapshot_id"],
                    "snapshot_digest": journal["snapshot_digest"],
                    "guest_acceptance": NOT_RUN,
                }
                self._pointer_changed = False
                try:
                    self._publish_pointer(document)
                except (ImmutableInstallError, OSError):
                    try:
                        rollback = self._slot().rollback()
                    except _slots.SlotTransactionError:
                        rollback = None
                    reason = "pointer-publish-failed"
                    if rollback is None or not rollback.ok:
                        self._write_journal(journal, "NEEDS_REVIEW", generation + 2, "")
                        return self._blocked(
                            "NEEDS_REVIEW", "slot-rollback-failed",
                            dict(journal, generation=generation + 2))
                    self._write_journal(journal, "ABORTED", generation + 2, "")
                    return self._blocked("ABORTED", reason,
                                         dict(journal, generation=generation + 2))
                if self._pointer() is None:
                    raise ImmutableInstallError("pointer-publish-failed")
                updated = dict(journal)
                updated["previous_pointer_digest"] = prior_digest
                journal = self._write_journal(
                    updated, "ACTIVE", generation + 2, next_token)
                return self._result("ACTIVE", OK, (), journal,
                                    next_token, journal["owner_nonce"])
        except ImmutableInstallError as exc:
            return self._blocked(state, exc.reason, journal)

    def rollback(self, token: Any) -> InstallResult:
        journal: Optional[dict] = None
        state = "NEEDS_REVIEW"
        try:
            with self._writer() as lock_nonce:
                journal = self._journal()
                state = journal["state"] if journal is not None else "NONE"
                self._check_writer_nonce(journal, lock_nonce)
                self._check_token(journal, token)
                if state != "ACTIVE":
                    raise ImmutableInstallError("slot-state-mismatch")
                self._check_health_unchanged(journal)
                pointer = self._pointer()
                marker = self._slot_marker()
                self._check_cross(journal, pointer, marker)
                if pointer is None or marker is None:
                    raise ImmutableInstallError("pointer-mismatch")
                inputs = self._inputs()
                if inputs is None:
                    raise ImmutableInstallError("recovery-required")
                generation = journal["generation"]
                if generation + 3 > MAX_GENERATION:
                    raise ImmutableInstallError("generation-limit-exceeded")
                next_token = "install-" + secrets.token_hex(16)
                self._write_journal(journal, "ROLLING_BACK", generation + 1, token)
                try:
                    slot_result = self._slot().rollback()
                except _slots.SlotTransactionError:
                    slot_result = None
                if slot_result is None or not slot_result.ok:
                    self._write_journal(journal, "NEEDS_REVIEW", generation + 2, "")
                    return self._blocked("NEEDS_REVIEW", "slot-rollback-failed",
                                         dict(journal, generation=generation + 2))
                snapshot = self._snapshot(inputs["data_root"])
                try:
                    restore = snapshot.restore(
                        journal["snapshot_id"], "restore_" + journal["bundle_digest"][:12],
                        inputs["deployment_id"])
                except _contract.BackupRecoveryError:
                    restore = None
                if restore is None or not restore.applied:
                    self._write_journal(journal, "NEEDS_REVIEW", generation + 2, "")
                    return self._blocked("NEEDS_REVIEW", "staged-restore-failed",
                                         dict(journal, generation=generation + 2))
                checked = snapshot.verify(journal["snapshot_id"])
                if not checked.verified:
                    self._write_journal(journal, "NEEDS_REVIEW", generation + 2, "")
                    return self._blocked("NEEDS_REVIEW", "snapshot-unverified",
                                         dict(journal, generation=generation + 2))
                prior_raw = self._retained_pointer_raw(
                    journal["previous_pointer_digest"])
                if journal["previous_pointer_digest"]:
                    if prior_raw is None:
                        self._write_journal(journal, "NEEDS_REVIEW", generation + 2, "")
                        return self._blocked(
                            "NEEDS_REVIEW", "pointer-mismatch",
                            dict(journal, generation=generation + 2))
                    prior = _read_canonical_from_bytes(prior_raw, "pointer-mismatch")
                    prior["generation"] = min(
                        MAX_GENERATION, max(generation + 2, prior["generation"] + 1))
                    _atomic_write(self._pointer_path, _canonical(prior))
                else:
                    try:
                        self._pointer_path.unlink()
                        _fsync_dir(self._root)
                    except OSError as exc:
                        raise ImmutableInstallError("pointer-publish-failed") from exc
                journal = self._write_journal(
                    journal, "ROLLED_BACK", generation + 2, next_token)
                return self._result("ROLLED_BACK", OK, (), journal,
                                    next_token, journal["owner_nonce"])
        except ImmutableInstallError as exc:
            return self._blocked(state, exc.reason, journal)

    def cleanup(self, token: Any) -> InstallResult:
        journal: Optional[dict] = None
        state = "NEEDS_REVIEW"
        try:
            with self._writer() as lock_nonce:
                journal = self._journal()
                state = journal["state"] if journal is not None else "NONE"
                self._check_writer_nonce(journal, lock_nonce)
                self._check_token(journal, token)
                if state not in TERMINAL:
                    raise ImmutableInstallError("slot-state-mismatch")
                generation = journal["generation"]
                if generation + 1 > MAX_GENERATION:
                    raise ImmutableInstallError("generation-limit-exceeded")
                try:
                    names = sorted(self._root.iterdir())
                    transients = [item for item in names
                                  if item.name.startswith(TMP_PREFIX)]
                    if len(transients) > MAX_TEMP_FILES:
                        raise ImmutableInstallError("unsafe-root")
                    for item in transients:
                        if item.is_file() and not item.is_symlink() and \
                                _contract.contained(item, self._root):
                            item.unlink()
                    self._slot().recover()
                    inputs_file = self._inputs_dir / INPUT_NAME
                    if inputs_file.is_file() and not inputs_file.is_symlink():
                        inputs_file.unlink()
                    _fsync_dir(self._root)
                except (OSError, _slots.SlotTransactionError) as exc:
                    raise ImmutableInstallError("retained-limit-exceeded") from exc
                journal = self._write_journal(journal, "CLEAN", generation + 1, "")
                return self._result("CLEAN", OK, (), journal, "", journal["owner_nonce"])
        except ImmutableInstallError as exc:
            return self._blocked(state, exc.reason, journal)

    def recover(self, owner_nonce: Any) -> InstallResult:
        """Supervisor-only: reconstruct phase from durable bytes, rotating the lock."""
        journal: Optional[dict] = None
        state = "NEEDS_REVIEW"
        try:
            journal = self._journal()
            state = journal["state"] if journal is not None else "NONE"
            if type(owner_nonce) is not str \
                    or _NONCE_RE.fullmatch(owner_nonce) is None:
                raise ImmutableInstallError("stale-owner-nonce")
            lock: Optional[dict] = None
            if self._lock_path.exists() or self._lock_path.is_symlink():
                lock = _read_canonical(self._lock_path, "stale-owner-nonce")
                if (lock is None or set(lock) != LOCK_KEYS
                        or lock.get("owner") != "immutable-install"):
                    raise ImmutableInstallError("stale-owner-nonce")
                if (type(lock.get("nonce")) is not str
                        or _NONCE_RE.fullmatch(lock["nonce"]) is None):
                    raise ImmutableInstallError("stale-owner-nonce")
            if journal is None:
                # No journal was committed: the lock's validated nonce is the
                # sole durable record of the interrupted writer. A supervisor
                # may rotate it with that exact nonce; all other writers and
                # all untrusted bytes are still refused.
                if lock is None:
                    raise ImmutableInstallError("no-transaction")
                if lock["nonce"] != owner_nonce:
                    raise ImmutableInstallError("stale-owner-nonce")
                self._lock_path.unlink()
                _fsync_dir(self._root)
                return self._result("NONE", OK, ("no-transaction",), None,
                                    "", owner_nonce)
            if owner_nonce != journal["owner_nonce"]:
                # prepare() crashed after writing its lock but before the first
                # journal write over an already terminal run. Only a lock that
                # proves the supplied nonce may be rotated; the prior journal
                # and pointer stay byte-identical.
                if (state not in TERMINAL or lock is None
                        or lock["nonce"] != owner_nonce):
                    raise ImmutableInstallError("stale-owner-nonce")
                self._lock_path.unlink()
                _fsync_dir(self._root)
                return self._result(state, OK, ("no-transaction",), journal,
                                    "", owner_nonce)
            if lock is not None and lock["nonce"] != journal["owner_nonce"]:
                raise ImmutableInstallError("stale-owner-nonce")
            if lock is not None:
                self._lock_path.unlink()
                _fsync_dir(self._root)
            with self._writer(journal["owner_nonce"]):
                journal = self._journal()
                if journal is None or journal["owner_nonce"] != owner_nonce:
                    raise ImmutableInstallError("stale-owner-nonce")
                state = journal["state"]
                pointer = self._pointer()
                marker = self._slot_marker()
                generation = journal["generation"]
                if state in FROZEN:
                    return self._blocked(state, "recovery-required", journal)
                if state in ("PREPARING", "PREPARED", "CHECKPOINTING", "CHECKPOINTED"):
                    if pointer is not None:
                        raise ImmutableInstallError("pointer-mismatch")
                    try:
                        self._ensure_slot_root()
                        self._slot().recover()
                        snapshot = _SnapshotExecutor(
                            self._snapshot_root) if self._snapshot_root.is_dir() else None
                        if snapshot is not None:
                            for snapshot_id in snapshot.in_progress():
                                snapshot.abort_interrupted(snapshot_id)
                    except (_slots.SlotTransactionError,
                            _contract.BackupRecoveryError, OSError) as exc:
                        raise ImmutableInstallError("recovery-required") from exc
                    if generation + 1 > MAX_GENERATION:
                        raise ImmutableInstallError("generation-limit-exceeded")
                    journal = self._write_journal(
                        journal, "ABORTED", generation + 1, "")
                    return self._result("ABORTED", OK, ("staging-aborted",),
                                        journal, "", journal["owner_nonce"])
                if state == "ACTIVATING":
                    self._check_cross(journal, pointer, marker)
                    if pointer is None or marker is None or \
                            marker.get("state") != "ACTIVE":
                        raise ImmutableInstallError("pointer-mismatch")
                    if (pointer["bundle_digest"] != journal["bundle_digest"]
                            or pointer["health_digest"] != journal["health_digest"]
                            or pointer["snapshot_id"] != journal["snapshot_id"]):
                        raise ImmutableInstallError("pointer-mismatch")
                    journal = self._write_journal(
                        journal, "ACTIVE", generation + 1, "")
                    return self._result("ACTIVE", OK, (), journal,
                                        "", journal["owner_nonce"])
                if state == "ROLLING_BACK":
                    if marker is None or marker.get("state") not in (
                            "ACTIVE", "ROLLED_BACK"):
                        raise ImmutableInstallError("slot-rollback-failed")
                    if pointer is None:
                        raise ImmutableInstallError("pointer-mismatch")
                    prior_raw = self._retained_pointer_raw(
                        journal["previous_pointer_digest"])
                    if journal["previous_pointer_digest"] and prior_raw is None:
                        raise ImmutableInstallError("pointer-mismatch")
                    if marker["state"] == "ACTIVE":
                        try:
                            slot_result = self._slot().rollback()
                        except _slots.SlotTransactionError as exc:
                            raise ImmutableInstallError(
                                _map_slot(exc.reason)) from exc
                        if not slot_result.ok:
                            raise ImmutableInstallError("slot-rollback-failed")
                    # Complete an interrupted pointer restore from the retained
                    # prior document; never move a generation backwards.
                    if journal["previous_pointer_digest"]:
                        if _digest_bytes(_canonical(pointer)) != \
                                journal["previous_pointer_digest"]:
                            prior = _read_canonical_from_bytes(
                                prior_raw, "pointer-mismatch")
                            prior["generation"] = min(MAX_GENERATION, max(
                                generation + 1, prior["generation"] + 1))
                            _atomic_write(self._pointer_path, _canonical(prior))
                    else:
                        self._pointer_path.unlink()
                        _fsync_dir(self._root)
                    if generation + 1 > MAX_GENERATION:
                        raise ImmutableInstallError("generation-limit-exceeded")
                    journal = self._write_journal(
                        journal, "ROLLED_BACK", generation + 1, "")
                    return self._result("ROLLED_BACK", OK, (), journal,
                                        "", journal["owner_nonce"])
                if state in TERMINAL:
                    self._check_terminal(journal, pointer)
                    return self._result(state, OK, (), journal, "",
                                        journal["owner_nonce"])
                raise ImmutableInstallError("recovery-required")
        except ImmutableInstallError as exc:
            reason = exc.reason
            if reason in ("pointer-mismatch", "slot-digest-mismatch",
                          "health-untrusted", "untrusted-durable-state"):
                frozen_state = "UNKNOWN" if reason == "untrusted-durable-state" \
                    else "NEEDS_REVIEW"
            else:
                frozen_state = state if state in STATES else "NEEDS_REVIEW"
            if reason == "concurrent-install-owner":
                return self._blocked("NEEDS_REVIEW", reason, journal)
            return self._blocked(frozen_state, reason, journal)


def _read_canonical_from_bytes(raw: bytes, reason: str) -> dict:
    if len(raw) > MAX_DOC_BYTES:
        raise ImmutableInstallError(reason)
    try:
        document = _contract.parse_bounded_document(raw)
    except _contract.BackupRecoveryError as exc:
        raise ImmutableInstallError(reason) from exc
    if type(document) is not dict or _canonical(document) != raw:
        raise ImmutableInstallError(reason)
    return _parse_pointer(document)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """One bounded JSON line per command; only read-inspect and supervisor recovery."""
    parser = argparse.ArgumentParser(
        prog="python -m canopy_features.immutable_install.executor",
        description="Caller-rooted immutable install state inspection and supervisor recovery; no policy or data source is accepted from a shell.",
    )
    parser.add_argument("--root", required=True, help="existing caller-owned root directory")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("inspect", help="print read-only durable state")
    recover = commands.add_parser("recover", help="supervisor-only durable recovery")
    recover.add_argument("--owner-nonce", required=True,
                         help="exact owner nonce from the durable journal")
    args = parser.parse_args(argv)
    try:
        executor = ImmutableInstallExecutor(args.root)
        if args.command == "inspect":
            result = executor.inspect().to_document()
        else:
            outcome = executor.recover(args.owner_nonce)
            result = outcome.to_document()
    except ImmutableInstallError as exc:
        result = {
            "state": "UNKNOWN", "status": BLOCKED, "reasons": [exc.reason],
            "generation": 0, "token": "", "owner_nonce": "",
            "install_id": "", "bundle_digest": "", "snapshot_id": "",
            "guest_acceptance": NOT_RUN,
        }
    sys.stdout.write(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    return 0 if result["status"] == OK else 2


if __name__ == "__main__":
    raise SystemExit(main())
