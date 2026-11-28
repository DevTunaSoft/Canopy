"""Executable, bounded deployment-slot transaction for LacOS.

This is the first *functional* sibling of the read-only atomic-update contract.
It really stages bytes, verifies them, swaps a durable active-slot pointer and
rolls that pointer back -- but **only inside a caller-supplied root**. It never
touches a real host deployment, core file, bootloader, process, package
manager, D-Bus service or network path. On a real Kinoite guest the overall
update remains ``BLOCKED/NOT_RUN``; this module is a filesystem-backed
transaction harness for a reviewed host adapter, not an updater.

Safety model:

* every write target is resolved under ``root`` and checked with the project's
  bounded ``safe_path`` / ``contained`` primitives; symlinked components are
  refused;
* a single exclusive marker file serialises writers, and every durable state
  change is a generation-bumped atomic replace of canonical JSON;
* staging is bounded by file count, per-file bytes and total bytes; every
  staged byte is re-hashed before activation;
* a corrupt or non-canonical durable marker is never trusted or overwritten;
* interruption leaves an ``ABORTED`` marker and no active-pointer change, and
  ``recover()`` derives all decisions from durable bytes alone.

Run ``python -m canopy_features.atomic_updates.slot_transaction --help`` for
the small JSON CLI, or import :class:`SlotTransaction` directly.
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence, Tuple

from canopy_features.backup_recovery.contract import (
    BackupRecoveryError,
    canonical_bytes,
    contained,
    digest_bytes,
    parse_bounded_document,
    safe_path,
    valid_logical_path,
)

__all__ = [
    "SlotTransactionError",
    "TransactionResult",
    "SlotTransaction",
    "digest_source",
    "main",
    "SCHEMA",
    "MARKER_NAME",
    "POINTER_NAME",
    "LOCK_NAME",
    "MAX_FILES",
    "MAX_FILE_BYTES",
    "MAX_TOTAL_BYTES",
    "MAX_SLOTS",
    "MAX_GENERATION",
    "STATES",
]

SCHEMA = 1
MANIFEST_NAME = "manifest.json"
MARKER_NAME = "slot_transaction.json"
POINTER_NAME = "active_slot.json"
LOCK_NAME = ".slot_transaction.lock"
STAGING_DIR = "staging"
DEPLOYMENTS_DIR = "deployments"

STATE_STAGING = "STAGING"
STATE_STAGED = "STAGED"
STATE_ACTIVE = "ACTIVE"
STATE_ROLLED_BACK = "ROLLED_BACK"
STATE_ABORTED = "ABORTED"
STATE_NEEDS_REVIEW = "NEEDS_REVIEW"
STATES = frozenset({
    STATE_STAGING, STATE_STAGED, STATE_ACTIVE, STATE_ROLLED_BACK,
    STATE_ABORTED, STATE_NEEDS_REVIEW,
})
RESULT_STATES = STATES | frozenset({"NONE", "UNKNOWN"})

OK = "OK"
BLOCKED = "BLOCKED"

CONCURRENT_OWNER = "concurrent-transaction-owner"
UNTRUSTED_STATE = "untrusted-durable-state"
UNSAFE_ROOT = "unsafe-root"
UNSAFE_SOURCE = "unsafe-source"
INVALID_SLOT = "invalid-slot"
INVALID_DIGEST = "invalid-manifest-digest"
SLOT_EXISTS = "slot-already-exists"
SLOT_LIMIT = "deployment-slot-limit"
STALE_STAGING = "stale-staging-present"
DIGEST_MISMATCH = "manifest-digest-mismatch"
FILE_TOO_LARGE = "file-exceeds-byte-bound"
TOTAL_TOO_LARGE = "staging-exceeds-byte-bound"
UNSAFE_FILE = "unsafe-staged-file"
VERIFY_FAILED = "staged-bytes-changed"
POINTER_MISMATCH = "active-pointer-mismatch"
STATE_MISMATCH = "unexpected-transaction-state"
MISSING_STAGING = "staging-directory-missing"
MISSING_DEPLOYMENT = "deployment-slot-missing"
ACTIVATION_FAILED = "pointer-activation-failed"
STAGING_ABORTED = "staging-aborted"
ACTIVE_CONFIRMED = "active-pointer-confirmed"
RESUME = "staged-transaction-resumable"
NO_TRANSACTION = "no-transaction"

MAX_FILES = 64
MAX_FILE_BYTES = 1 * 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_SLOTS = 8
MAX_GENERATION = 1024
_CHUNK = 64 * 1024

_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_SLOT_RE = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z")
_MANIFEST_KEYS = frozenset({"relative_path", "size", "sha256"})


class SlotTransactionError(ValueError):
    """A hostile, malformed or unsafe transaction input; fail closed."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class TransactionResult:
    """Bounded, immutable outcome of one state-machine transition."""

    state: str
    status: str
    reasons: Tuple[str, ...]
    generation: int
    manifest_digest: str = ""

    @property
    def ok(self) -> bool:
        """True for a completed transition; informational reasons are allowed."""
        return self.status == OK

    def to_document(self) -> dict:
        return {
            "state": self.state,
            "status": self.status,
            "reasons": list(self.reasons),
            "generation": self.generation,
            "manifest_digest": self.manifest_digest,
        }


def _reason(value: object, allowed: frozenset[str]) -> str:
    if type(value) is not str or value not in allowed:
        raise SlotTransactionError(UNTRUSTED_STATE)
    return value


def _digest(value: object, field: str = "digest") -> str:
    if type(value) is not str or _DIGEST_RE.fullmatch(value) is None:
        raise SlotTransactionError(INVALID_DIGEST if field == "digest" else UNTRUSTED_STATE)
    return value


def _slot(value: object, field: str = "slot") -> str:
    if type(value) is not str or _SLOT_RE.fullmatch(value) is None:
        raise SlotTransactionError(INVALID_SLOT if field == "slot" else UNTRUSTED_STATE)
    return value


def _bounded_int(value: object, field: str, low: int, high: int) -> int:
    if type(value) is not int or isinstance(value, bool) or not low <= value <= high:
        raise SlotTransactionError(UNTRUSTED_STATE if field != "generation" else UNTRUSTED_STATE)
    return value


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
    """Durably replace one bounded file with a temp file in the same directory."""
    if len(payload) > 1024 * 1024:
        raise SlotTransactionError(UNTRUSTED_STATE)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".canopy-slot-", suffix=".tmp", dir=str(path.parent))
    staged = Path(temporary)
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


def _canonical(document: dict) -> bytes:
    try:
        return canonical_bytes(document)
    except BackupRecoveryError as exc:
        raise SlotTransactionError(UNTRUSTED_STATE) from exc


def _read_canonical(path: Path, reason: str) -> dict:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise SlotTransactionError(reason)
    except OSError as exc:
        raise SlotTransactionError(reason) from exc
    if len(raw) > 1024 * 1024:
        raise SlotTransactionError(reason)
    try:
        document = parse_bounded_document(raw)
    except BackupRecoveryError as exc:
        raise SlotTransactionError(reason) from exc
    if type(document) is not dict or _canonical(document) != raw:
        raise SlotTransactionError(reason)
    return document


@contextlib.contextmanager
def _exclusive(root: Path) -> Iterator[None]:
    """One writer per caller root, via an O_EXCL lock file (no polling)."""
    lock = _child(root, LOCK_NAME)
    try:
        descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise SlotTransactionError(CONCURRENT_OWNER) from exc
    except OSError as exc:
        raise SlotTransactionError(UNSAFE_ROOT) from exc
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


def _require_root(value: Any, reason: str = UNSAFE_ROOT) -> Path:
    candidate = safe_path(value)
    if candidate is None or candidate == Path(candidate.anchor):
        raise SlotTransactionError(reason)
    try:
        if not candidate.is_dir():
            raise SlotTransactionError(reason)
    except OSError as exc:
        raise SlotTransactionError(reason) from exc
    return candidate


def _child(root: Path, name: str) -> Path:
    candidate = safe_path(root / name)
    if candidate is None or not contained(candidate, root):
        raise SlotTransactionError(UNSAFE_ROOT)
    return candidate


def _manifest_document(entries: Sequence[Tuple[str, int, str]]) -> dict:
    return {
        "schema": SCHEMA,
        "entries": [
            {"relative_path": name, "size": size, "sha256": digest}
            for name, size, digest in sorted(entries)
        ],
    }


def _parse_manifest(document: Any) -> Tuple[Tuple[str, int, str], ...]:
    if type(document) is not dict or set(document) != {"schema", "entries"}:
        raise SlotTransactionError(UNTRUSTED_STATE)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        raise SlotTransactionError(UNTRUSTED_STATE)
    entries = document["entries"]
    if type(entries) is not list or not 1 <= len(entries) <= MAX_FILES:
        raise SlotTransactionError(UNTRUSTED_STATE)
    checked: list = []
    total = 0
    for item in entries:
        if type(item) is not dict or set(item) != _MANIFEST_KEYS:
            raise SlotTransactionError(UNTRUSTED_STATE)
        name = item["relative_path"]
        if not valid_logical_path(name):
            raise SlotTransactionError(UNTRUSTED_STATE)
        size = _bounded_int(item["size"], "size", 0, MAX_FILE_BYTES)
        digest = _digest(item["sha256"], "entry")
        checked.append((name, size, digest))
        total += size
    names = [entry[0] for entry in checked]
    if len(set(names)) != len(names) or total > MAX_TOTAL_BYTES:
        raise SlotTransactionError(UNTRUSTED_STATE)
    return tuple(sorted(checked))


def _manifest_digest(document: dict) -> str:
    _parse_manifest(document)
    return digest_bytes(_canonical(document))


def _read_entries(base: Path, maximum: int) -> Tuple[Tuple[str, int, str], ...]:
    """Read-only bounded inventory of regular files under ``base``."""
    collected: list = []
    for current, directories, files in os.walk(str(base), followlinks=False):
        current_path = Path(current)
        for name in directories:
            candidate = current_path / name
            try:
                if candidate.is_symlink() or not candidate.is_dir():
                    raise SlotTransactionError(UNSAFE_FILE)
            except OSError as exc:
                raise SlotTransactionError(UNSAFE_FILE) from exc
        for name in files:
            candidate = current_path / name
            if not contained(candidate, base):
                raise SlotTransactionError(UNSAFE_FILE)
            try:
                mode = candidate.lstat().st_mode
            except OSError as exc:
                raise SlotTransactionError(UNSAFE_FILE) from exc
            if not stat.S_ISREG(mode):
                raise SlotTransactionError(UNSAFE_FILE)
            relative = candidate.relative_to(base).as_posix()
            if not valid_logical_path(relative):
                raise SlotTransactionError(UNSAFE_FILE)
            size = candidate.stat().st_size
            if size > maximum or size > MAX_FILE_BYTES:
                raise SlotTransactionError(FILE_TOO_LARGE)
            sha = hashlib.sha256()
            with candidate.open("rb") as handle:
                while True:
                    chunk = handle.read(_CHUNK)
                    if not chunk:
                        break
                    sha.update(chunk)
            collected.append((relative, size, sha.hexdigest()))
    if len(collected) > MAX_FILES:
        raise SlotTransactionError(UNSAFE_FILE)
    return tuple(sorted(collected))


def _verify_entries(base: Path, expected: Sequence[Tuple[str, int, str]]) -> Tuple[str, ...]:
    """Re-hash declared bytes; any extra, changed, missing or unsafe file fails."""
    if not isinstance(base, Path) or not base.is_dir():
        return (MISSING_STAGING,)
    try:
        actual = _read_entries(base, MAX_FILE_BYTES)
    except SlotTransactionError as exc:
        return (exc.reason,)
    if actual != tuple(sorted(expected)):
        return (VERIFY_FAILED,)
    if sum(entry[1] for entry in actual) > MAX_TOTAL_BYTES:
        return (TOTAL_TOO_LARGE,)
    return ()


def _safe_rmtree(path: Path, parent: Path) -> None:
    """Remove only one bounded directory strictly below ``parent``."""
    if not contained(path, parent) or path.is_symlink():
        raise SlotTransactionError(UNSAFE_ROOT)
    if path.exists():
        if not path.is_dir():
            raise SlotTransactionError(UNSAFE_ROOT)
        shutil.rmtree(path)


def digest_source(source: Any) -> str:
    """Compute the expected bounded manifest digest of a read-only source tree."""
    root = _require_root(source, UNSAFE_SOURCE)
    entries = _read_entries(root, MAX_FILE_BYTES)
    if not entries:
        raise SlotTransactionError(UNSAFE_FILE)
    if sum(entry[1] for entry in entries) > MAX_TOTAL_BYTES:
        raise SlotTransactionError(TOTAL_TOO_LARGE)
    return _manifest_digest(_manifest_document(entries))


def _marker_document(
    generation: int,
    state: str,
    slot: str,
    target_digest: str,
    previous_slot: str,
    previous_digest: Optional[str],
    manifest: Optional[dict],
    previous_manifest: Optional[dict],
    reasons: Sequence[str],
) -> dict:
    return {
        "schema": SCHEMA,
        "generation": generation,
        "state": state,
        "target_slot": slot,
        "target_digest": target_digest,
        "previous_slot": previous_slot,
        "previous_digest": previous_digest,
        "manifest": manifest,
        "previous_manifest": previous_manifest,
        "reasons": list(reasons),
    }


class SlotTransaction:
    """A caller-rooted state machine for one deployment slot at a time."""

    def __init__(self, root: Any):
        self._root = _require_root(root)
        self._marker_path = _child(self._root, MARKER_NAME)
        self._pointer_path = _child(self._root, POINTER_NAME)
        self._staging_root = _child(self._root, STAGING_DIR)
        self._deployments_root = _child(self._root, DEPLOYMENTS_DIR)

    @property
    def root(self) -> Path:
        return self._root

    @property
    def marker_path(self) -> Path:
        return self._marker_path

    @property
    def pointer_path(self) -> Path:
        return self._pointer_path

    def _ensure_layout(self) -> None:
        for directory in (self._deployments_root, self._staging_root):
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise SlotTransactionError(UNSAFE_ROOT) from exc
            if not directory.is_dir() or directory.is_symlink():
                raise SlotTransactionError(UNSAFE_ROOT)

    def _read_marker(self) -> Optional[dict]:
        try:
            raw = self._marker_path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise SlotTransactionError(UNTRUSTED_STATE) from exc
        if len(raw) > 1024 * 1024:
            raise SlotTransactionError(UNTRUSTED_STATE)
        try:
            document = parse_bounded_document(raw)
        except BackupRecoveryError as exc:
            raise SlotTransactionError(UNTRUSTED_STATE) from exc
        if type(document) is not dict or _canonical(document) != raw:
            raise SlotTransactionError(UNTRUSTED_STATE)
        expected_keys = {
            "schema", "generation", "state", "target_slot", "target_digest",
            "previous_slot", "previous_digest", "manifest", "previous_manifest",
            "reasons",
        }
        if set(document) != expected_keys or document["schema"] != SCHEMA:
            raise SlotTransactionError(UNTRUSTED_STATE)
        generation = _bounded_int(document["generation"], "generation", 0, MAX_GENERATION)
        state = _reason(document["state"], STATES)
        slot = _slot(document["target_slot"], "marker")
        target = _digest(document["target_digest"], "marker")
        previous_slot = document["previous_slot"]
        if type(previous_slot) is not str or (
                previous_slot and _SLOT_RE.fullmatch(previous_slot) is None):
            raise SlotTransactionError(UNTRUSTED_STATE)
        previous_digest = document["previous_digest"]
        if previous_digest is not None:
            previous_digest = _digest(previous_digest, "marker")
        manifest = document["manifest"]
        if manifest is not None:
            _parse_manifest(manifest)
        previous_manifest = document["previous_manifest"]
        if previous_manifest is not None:
            _parse_manifest(previous_manifest)
        reasons = document["reasons"]
        if type(reasons) is not list or len(reasons) > 16 or any(
                type(item) is not str or len(item) > 64 for item in reasons):
            raise SlotTransactionError(UNTRUSTED_STATE)
        return {
            "schema": SCHEMA,
            "generation": generation,
            "state": state,
            "target_slot": slot,
            "target_digest": target,
            "previous_slot": previous_slot,
            "previous_digest": previous_digest,
            "manifest": manifest,
            "previous_manifest": previous_manifest,
            "reasons": tuple(reasons),
        }

    def _write_marker(self, *args: Any) -> int:
        generation = args[0]
        document = _marker_document(*args)
        _atomic_write(self._marker_path, _canonical(document))
        return generation

    def _new_marker(self, state: str, generation: int, slot: str, target: str,
                    previous_slot: str, previous_digest: Optional[str],
                    manifest: Optional[dict], previous_manifest: Optional[dict],
                    reasons: Sequence[str]) -> int:
        return self._write_marker(
            generation, state, slot, target, previous_slot, previous_digest,
            manifest, previous_manifest, reasons)

    def _read_pointer(self) -> Optional[dict]:
        try:
            raw = self._pointer_path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise SlotTransactionError(POINTER_MISMATCH) from exc
        if len(raw) > 1024 * 1024:
            raise SlotTransactionError(POINTER_MISMATCH)
        try:
            document = parse_bounded_document(raw)
        except BackupRecoveryError as exc:
            raise SlotTransactionError(POINTER_MISMATCH) from exc
        if type(document) is not dict or set(document) != {
                "schema", "slot", "manifest_digest", "generation"}:
            raise SlotTransactionError(POINTER_MISMATCH)
        if _canonical(document) != raw or document["schema"] != SCHEMA:
            raise SlotTransactionError(POINTER_MISMATCH)
        return {
            "slot": _slot(document["slot"], "pointer"),
            "manifest_digest": _digest(document["manifest_digest"], "pointer"),
            "generation": _bounded_int(
                document["generation"], "generation", 0, MAX_GENERATION),
        }

    def _write_pointer(self, slot: str, manifest_digest: str, generation: int) -> None:
        document = {
            "schema": SCHEMA,
            "slot": _slot(slot),
            "manifest_digest": _digest(manifest_digest),
            "generation": _bounded_int(generation, "generation", 0, MAX_GENERATION),
        }
        try:
            _atomic_write(self._pointer_path, _canonical(document))
        except OSError as exc:
            raise SlotTransactionError(ACTIVATION_FAILED) from exc

    @staticmethod
    def _pointer_matches(pointer: Optional[dict], slot: str,
                         manifest_digest: str, generation: int) -> bool:
        return (pointer is not None and pointer["slot"] == slot
                and pointer["manifest_digest"] == manifest_digest
                and pointer["generation"] <= generation)

    @staticmethod
    def _retained_previous(marker: dict,
                           pointer: Optional[dict]) -> Tuple[str, Optional[str], Optional[dict]]:
        """Validate the active pointer kept across a terminal state.

        A successful rollback to a retained previous slot deliberately leaves a
        pointer behind, as does an aborted later deployment: it still names the
        slot that is active. Only a pointer matching the marker's previous slot
        and digest is trusted; anything else is quarantined by the caller.
        """
        previous_slot = marker["previous_slot"]
        if not previous_slot:
            if pointer is not None:
                raise SlotTransactionError(POINTER_MISMATCH)
            return "", None, None
        previous_digest = marker["previous_digest"]
        expected = previous_digest if previous_digest is not None else marker["target_digest"]
        if not SlotTransaction._pointer_matches(
                pointer, previous_slot, expected, marker["generation"]):
            raise SlotTransactionError(POINTER_MISMATCH)
        return previous_slot, previous_digest, marker["previous_manifest"]

    def _staging_path(self, slot: str, target: str) -> Path:
        candidate = _child(self._staging_root, f"{slot}-{target[:12]}")
        return candidate

    def _deployment_path(self, slot: str) -> Path:
        return _child(self._deployments_root, slot)

    def _clear_staging(self, keep: Optional[Path] = None) -> None:
        try:
            names = sorted(self._staging_root.iterdir())
        except FileNotFoundError:
            return
        except OSError as exc:
            raise SlotTransactionError(UNSAFE_ROOT) from exc
        if len(names) > MAX_SLOTS + 2:
            raise SlotTransactionError(UNTRUSTED_STATE)
        for candidate in names:
            if keep is not None and os.path.normcase(os.path.normpath(str(candidate))) == \
                    os.path.normcase(os.path.normpath(str(keep))):
                continue
            _safe_rmtree(candidate, self._staging_root)

    def _outcome(self, marker: Optional[dict], state: str, status: str,
                 reasons: Sequence[str], digest: str = "") -> TransactionResult:
        generation = marker["generation"] if marker is not None else 0
        return TransactionResult(state, status, tuple(reasons), generation, digest)

    def stage(self, source: Any, slot: str, expected_digest: str) -> TransactionResult:
        """Copy bounded source bytes into a staging slot; never activate."""
        with _exclusive(self._root):
            source_root = _require_root(source, UNSAFE_SOURCE)
            slot = _slot(slot)
            target = _digest(expected_digest)
            marker = self._read_marker()
            pointer = self._read_pointer()
            if marker is None and pointer is not None:
                raise SlotTransactionError(POINTER_MISMATCH)
            previous_slot = ""
            previous_digest: Optional[str] = None
            previous_manifest: Optional[dict] = None
            if marker is not None:
                if marker["state"] in (STATE_STAGING, STATE_STAGED, STATE_NEEDS_REVIEW):
                    raise SlotTransactionError(STATE_MISMATCH)
                if marker["state"] == STATE_ACTIVE:
                    if not self._pointer_matches(
                            pointer, marker["target_slot"], marker["target_digest"],
                            marker["generation"]):
                        raise SlotTransactionError(POINTER_MISMATCH)
                    previous_slot = marker["target_slot"]
                    previous_digest = marker["target_digest"]
                    previous_manifest = marker["manifest"]
                else:
                    # ROLLED_BACK and ABORTED are terminal but restartable. A
                    # retained pointer must match the marker's previous slot;
                    # it is never overwritten by this new transaction here.
                    (previous_slot, previous_digest, previous_manifest) = \
                        self._retained_previous(marker, pointer)
                if marker["generation"] >= MAX_GENERATION:
                    raise SlotTransactionError(UNTRUSTED_STATE)
            elif pointer is not None:
                raise SlotTransactionError(POINTER_MISMATCH)

            self._ensure_layout()
            target_path = self._deployment_path(slot)
            try:
                deployments = list(self._deployments_root.iterdir())
            except OSError as exc:
                raise SlotTransactionError(UNSAFE_ROOT) from exc
            if target_path.exists() or target_path.is_symlink():
                raise SlotTransactionError(SLOT_EXISTS)
            if sum(1 for item in deployments if item.is_dir()) >= MAX_SLOTS:
                raise SlotTransactionError(SLOT_LIMIT)

            staged = self._staging_path(slot, target)
            if staged.exists() or staged.is_symlink():
                raise SlotTransactionError(STALE_STAGING)
            generation = (marker["generation"] if marker is not None else 0) + 1
            # Persist STAGING before the first write: an interruption is then
            # always distinguishable from an unattended or untouched root.
            self._new_marker(
                STATE_STAGING, generation, slot, target, previous_slot,
                previous_digest, None, previous_manifest, ())

            entries: list = []
            total = 0
            try:
                staged.mkdir(parents=False, exist_ok=False)
                for name, size, sha in _read_entries(source_root, MAX_FILE_BYTES):
                    relative = Path(staged).joinpath(*name.split("/"))
                    if not contained(relative, staged):
                        raise SlotTransactionError(UNSAFE_FILE)
                    relative.parent.mkdir(parents=True, exist_ok=True)
                    total += size
                    if total > MAX_TOTAL_BYTES:
                        raise SlotTransactionError(TOTAL_TOO_LARGE)
                    source_file = source_root.joinpath(*name.split("/"))
                    with source_file.open("rb") as incoming, relative.open("wb") as outgoing:
                        digest = hashlib.sha256()
                        while True:
                            chunk = incoming.read(_CHUNK)
                            if not chunk:
                                break
                            outgoing.write(chunk)
                            digest.update(chunk)
                        outgoing.flush()
                        os.fsync(outgoing.fileno())
                    if digest.hexdigest() != sha or relative.stat().st_size != size:
                        raise SlotTransactionError(VERIFY_FAILED)
                    entries.append((name, size, sha))
            except SlotTransactionError as exc:
                reason = exc.reason
            except OSError as exc:
                reason = UNSAFE_FILE
                del exc
            else:
                reason = ""

            if reason or len(entries) > MAX_FILES:
                if not reason:
                    reason = UNSAFE_FILE
                self._clear_staging()
                abort_generation = generation + 1
                self._new_marker(
                    STATE_ABORTED, abort_generation, slot, target, previous_slot,
                    previous_digest, None, previous_manifest, (reason,))
                aborted = {"generation": abort_generation}
                return self._outcome(aborted, STATE_ABORTED, BLOCKED, (reason,))

            manifest = _manifest_document(entries)
            actual = _manifest_digest(manifest)
            if actual != target:
                self._clear_staging()
                gen = generation + 1
                self._new_marker(
                    STATE_ABORTED, gen, slot, target, previous_slot,
                    previous_digest, None, previous_manifest, (DIGEST_MISMATCH,))
                aborted = {"generation": gen}
                return self._outcome(aborted, STATE_ABORTED, BLOCKED, (DIGEST_MISMATCH,), actual)

            problems = _verify_entries(staged, _parse_manifest(manifest))
            if problems:
                self._clear_staging()
                gen = generation + 1
                self._new_marker(
                    STATE_ABORTED, gen, slot, target, previous_slot,
                    previous_digest, None, previous_manifest, problems)
                aborted = {"generation": gen}
                return self._outcome(aborted, STATE_ABORTED, BLOCKED, problems, actual)

            gen = generation + 1
            self._new_marker(
                STATE_STAGED, gen, slot, target, previous_slot, previous_digest,
                manifest, previous_manifest, ())
            current = {"generation": gen}
            return self._outcome(current, STATE_STAGED, OK, (), actual)

    def verify(self) -> TransactionResult:
        """Re-hash the staged bytes against the durable manifest."""
        with _exclusive(self._root):
            marker = self._read_marker()
            if marker is None or marker["state"] != STATE_STAGED:
                raise SlotTransactionError(STATE_MISMATCH)
            manifest = marker["manifest"]
            if manifest is None:
                raise SlotTransactionError(UNTRUSTED_STATE)
            digest = _manifest_digest(manifest)
            if digest != marker["target_digest"]:
                raise SlotTransactionError(UNTRUSTED_STATE)
            problems = _verify_entries(
                self._staging_path(marker["target_slot"], marker["target_digest"]),
                _parse_manifest(manifest))
            if problems:
                self._clear_staging()
                gen = marker["generation"] + 1
                self._new_marker(
                    STATE_ABORTED, gen, marker["target_slot"], marker["target_digest"],
                    marker["previous_slot"], marker["previous_digest"], None,
                    marker["previous_manifest"], problems)
                current = {"generation": gen}
                return self._outcome(current, STATE_ABORTED, BLOCKED, problems, digest)
            return self._outcome(marker, STATE_STAGED, OK, (), digest)

    def activate(self) -> TransactionResult:
        """Swap the durable active pointer to a verified staged slot."""
        with _exclusive(self._root):
            marker = self._read_marker()
            if marker is None or marker["state"] != STATE_STAGED:
                raise SlotTransactionError(STATE_MISMATCH)
            manifest = marker["manifest"]
            if manifest is None:
                raise SlotTransactionError(UNTRUSTED_STATE)
            digest = _manifest_digest(manifest)
            if digest != marker["target_digest"]:
                raise SlotTransactionError(UNTRUSTED_STATE)
            staged = self._staging_path(marker["target_slot"], marker["target_digest"])
            problems = _verify_entries(staged, _parse_manifest(manifest))
            if problems:
                raise SlotTransactionError(VERIFY_FAILED)
            pointer = self._read_pointer()
            if marker["previous_slot"]:
                previous_digest = marker["previous_digest"] or ""
                if not self._pointer_matches(
                        pointer, marker["previous_slot"], previous_digest,
                        marker["generation"]):
                    raise SlotTransactionError(POINTER_MISMATCH)
            elif pointer is not None:
                raise SlotTransactionError(POINTER_MISMATCH)

            target = self._deployment_path(marker["target_slot"])
            if target.exists() or target.is_symlink():
                raise SlotTransactionError(SLOT_EXISTS)
            try:
                os.replace(staged, target)
                _fsync_dir(self._deployments_root)
            except OSError as exc:
                raise SlotTransactionError(UNSAFE_ROOT) from exc
            try:
                self._write_pointer(
                    marker["target_slot"], digest, marker["generation"] + 1)
            except SlotTransactionError:
                # Undo the directory move before reporting failure: no pointer
                # change means the target must not remain partially promoted.
                try:
                    os.replace(target, staged)
                    _fsync_dir(self._deployments_root)
                except OSError:
                    self._clear_staging(keep=target)
                    gen = marker["generation"] + 1
                    self._new_marker(
                        STATE_NEEDS_REVIEW, gen, marker["target_slot"],
                        marker["target_digest"], marker["previous_slot"],
                        marker["previous_digest"], manifest,
                        marker["previous_manifest"], (ACTIVATION_FAILED,))
                    current = {"generation": gen}
                    return self._outcome(
                        current, STATE_NEEDS_REVIEW, BLOCKED,
                        (ACTIVATION_FAILED,), digest)
                self._clear_staging(keep=staged)
                gen = marker["generation"] + 1
                self._new_marker(
                    STATE_ABORTED, gen, marker["target_slot"], marker["target_digest"],
                    marker["previous_slot"], marker["previous_digest"], None,
                    marker["previous_manifest"], (ACTIVATION_FAILED,))
                current = {"generation": gen}
                return self._outcome(
                    current, STATE_ABORTED, BLOCKED, (ACTIVATION_FAILED,), digest)

            gen = marker["generation"] + 2
            self._new_marker(
                STATE_ACTIVE, gen, marker["target_slot"], marker["target_digest"],
                marker["previous_slot"], marker["previous_digest"], manifest,
                marker["previous_manifest"], ())
            active = {"generation": gen}
            return self._outcome(active, STATE_ACTIVE, OK, (), digest)

    def rollback(self) -> TransactionResult:
        """Point the durable marker back at the retained previous slot."""
        with _exclusive(self._root):
            marker = self._read_marker()
            if marker is None or marker["state"] != STATE_ACTIVE:
                raise SlotTransactionError(STATE_MISMATCH)
            pointer = self._read_pointer()
            digest = ""
            if marker["manifest"] is not None:
                digest = _manifest_digest(marker["manifest"])
                if not self._pointer_matches(
                        pointer, marker["target_slot"], digest, marker["generation"]):
                    raise SlotTransactionError(POINTER_MISMATCH)
            elif pointer is not None:
                raise SlotTransactionError(POINTER_MISMATCH)

            previous_slot = marker["previous_slot"]
            if previous_slot:
                previous = self._deployment_path(previous_slot)
                if not previous.is_dir() or previous.is_symlink():
                    raise SlotTransactionError(MISSING_DEPLOYMENT)
                if marker["previous_digest"] is not None and marker["previous_manifest"]:
                    problems = _verify_entries(
                        previous, _parse_manifest(marker["previous_manifest"]))
                    if problems:
                        gen = marker["generation"] + 1
                        self._new_marker(
                            STATE_NEEDS_REVIEW, gen, marker["target_slot"],
                            marker["target_digest"], previous_slot,
                            marker["previous_digest"], marker["manifest"],
                            marker["previous_manifest"], problems)
                        current = {"generation": gen}
                        return self._outcome(
                            current, STATE_NEEDS_REVIEW, BLOCKED, problems, digest)
                self._write_pointer(
                    previous_slot, marker["previous_digest"] or digest,
                    marker["generation"] + 1)
            else:
                try:
                    self._pointer_path.unlink()
                    _fsync_dir(self._root)
                except OSError as exc:
                    raise SlotTransactionError(ACTIVATION_FAILED) from exc
            gen = marker["generation"] + 2
            self._new_marker(
                STATE_ROLLED_BACK, gen, marker["target_slot"], marker["target_digest"],
                previous_slot, marker["previous_digest"], marker["manifest"],
                marker["previous_manifest"], ())
            current = {"generation": gen}
            return self._outcome(current, STATE_ROLLED_BACK, OK, (), digest)

    def recover(self) -> TransactionResult:
        """Derive a restart decision from durable bytes; clean only staging."""
        with _exclusive(self._root):
            try:
                marker = self._read_marker()
            except SlotTransactionError as exc:
                return self._outcome(None, "UNKNOWN", BLOCKED, (exc.reason,))
            if marker is None:
                self._clear_staging()
                return self._outcome(None, "NONE", OK, (NO_TRANSACTION,))
            state = marker["state"]
            if state in (STATE_STAGING, STATE_ABORTED):
                self._clear_staging()
                if state == STATE_STAGING:
                    gen = marker["generation"] + 1
                    self._new_marker(
                        STATE_ABORTED, gen, marker["target_slot"],
                        marker["target_digest"], marker["previous_slot"],
                        marker["previous_digest"], None, marker["previous_manifest"],
                        (STAGING_ABORTED,))
                    marker = dict(marker, generation=gen)
                return self._outcome(marker, STATE_ABORTED, OK, (STAGING_ABORTED,))
            if state == STATE_STAGED:
                manifest = marker["manifest"]
                if manifest is None:
                    raise SlotTransactionError(UNTRUSTED_STATE)
                problems = _verify_entries(
                    self._staging_path(marker["target_slot"], marker["target_digest"]),
                    _parse_manifest(manifest))
                if problems:
                    self._clear_staging()
                    gen = marker["generation"] + 1
                    self._new_marker(
                        STATE_ABORTED, gen, marker["target_slot"],
                        marker["target_digest"], marker["previous_slot"],
                        marker["previous_digest"], None, marker["previous_manifest"],
                        problems)
                    marker = dict(marker, generation=gen)
                    return self._outcome(marker, STATE_ABORTED, OK, problems)
                return self._outcome(marker, STATE_STAGED, OK, (RESUME,))
            if state == STATE_ACTIVE:
                pointer = self._read_pointer()
                digest = ""
                if marker["manifest"] is not None:
                    digest = _manifest_digest(marker["manifest"])
                if not self._pointer_matches(
                        pointer, marker["target_slot"], digest, marker["generation"]):
                    gen = marker["generation"] + 1
                    self._new_marker(
                        STATE_NEEDS_REVIEW, gen, marker["target_slot"],
                        marker["target_digest"], marker["previous_slot"],
                        marker["previous_digest"], marker["manifest"],
                        marker["previous_manifest"], (POINTER_MISMATCH,))
                    marker = dict(marker, generation=gen)
                    return self._outcome(
                        marker, STATE_NEEDS_REVIEW, BLOCKED, (POINTER_MISMATCH,), digest)
                return self._outcome(marker, STATE_ACTIVE, OK, (ACTIVE_CONFIRMED,), digest)
            if state == STATE_ROLLED_BACK:
                pointer = self._read_pointer()
                try:
                    self._retained_previous(marker, pointer)
                except SlotTransactionError:
                    # A rolled-back marker with a retained previous slot must
                    # still agree with the pointer; a real mismatch quarantines.
                    gen = marker["generation"] + 1
                    self._new_marker(
                        STATE_NEEDS_REVIEW, gen, marker["target_slot"],
                        marker["target_digest"], marker["previous_slot"],
                        marker["previous_digest"], marker["manifest"],
                        marker["previous_manifest"], (POINTER_MISMATCH,))
                    marker = dict(marker, generation=gen)
                    return self._outcome(
                        marker, STATE_NEEDS_REVIEW, BLOCKED, (POINTER_MISMATCH,))
                self._clear_staging()
                return self._outcome(marker, STATE_ROLLED_BACK, OK, ())
            return self._outcome(marker, STATE_NEEDS_REVIEW, BLOCKED, (STATE_MISMATCH,))


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Small JSON CLI: all writes remain under the caller's ``--root``."""
    parser = argparse.ArgumentParser(
        prog="python -m canopy_features.atomic_updates.slot_transaction",
        description="Caller-rooted deployment-slot transaction (not a host updater).",
    )
    parser.add_argument("--root", required=True, help="existing caller-owned root directory")
    parser.add_argument("--source", help="read-only source tree for stage")
    parser.add_argument("--slot", help="bounded target slot name for stage")
    parser.add_argument("--digest", help="expected 64-hex manifest digest for stage")
    parser.add_argument("action", choices=("stage", "verify", "activate", "rollback", "recover"))
    args = parser.parse_args(argv)
    try:
        transaction = SlotTransaction(args.root)
        if args.action == "stage":
            if not args.source or not args.slot or not args.digest:
                parser.error("stage requires --source, --slot and --digest")
            result = transaction.stage(args.source, args.slot, args.digest)
        elif args.action == "verify":
            result = transaction.verify()
        elif args.action == "activate":
            result = transaction.activate()
        elif args.action == "rollback":
            result = transaction.rollback()
        else:
            result = transaction.recover()
    except SlotTransactionError as exc:
        print(json.dumps({"status": BLOCKED, "reasons": [exc.reason]}))
        return 2
    print(json.dumps(result.to_document(), sort_keys=True))
    return 0 if result.ok else 2


if __name__ == "__main__":
    sys.exit(main())
