"""Read-only Software Center consumption of published LacOS health/install pointers.

This module consumes the canonical dense JSON pointers published by the merged
source-health executor (PR #779) and immutable-install executor (PR #785). It is
a pure presentation gate: it never opens a pointer, never writes a journal,
lock, slot, snapshot or protected asset, and never grants an install capability.

The caller must supply exact pins for both pointer documents (SHA-256 of their
canonical bytes), the exact health run/install ids and exact generations. Any
mismatch, malformed value, guest-execution claim or cross-pointer disagreement
fails closed with :class:`PointerConsumerError`. A successful
:class:`PublishedPointerView` is a declaration-only view labelled
``STATIC SOURCE ONLY`` / ``SYNTHETIC`` with ``guest_acceptance = NOT_RUN``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
import re
from typing import Any, Dict, Tuple

from canopy_features.backup_recovery.contract import (
    BackupRecoveryError,
    canonical_bytes,
    digest_bytes,
)
from canopy_features.software_sources.capability_manifest import (
    CAPABILITIES_BY_ECOSYSTEM,
    ECOSYSTEM_IDS,
    FORBIDDEN_CAPABILITIES,
)


class PointerConsumerError(ValueError):
    """Stable, fail-closed reason; no untrusted text or host path is carried."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


SCHEMA = 1
NOT_RUN = "NOT_RUN"
ZERO = "0" * 64
MAX_GENERATION = 1024
MAX_CAPABILITIES = 8
EVIDENCE_LABELS: Tuple[str, ...] = ("STATIC SOURCE ONLY", "SYNTHETIC")

HEALTH_KEYS = frozenset((
    "schema", "generation", "run_id", "snapshot_digest", "index_digest",
    "probe_digest", "ecosystems", "guest_acceptance",
))
INSTALL_KEYS = frozenset((
    "schema", "generation", "install_id", "version", "ecosystem", "slot",
    "bundle_digest", "health_digest", "snapshot_id", "snapshot_digest",
    "guest_acceptance",
))
ENTRY_KEYS = frozenset(("status", "grants", "decision_digest"))

PIN_INVALID = "PIN_INVALID"
POINTER_CORRUPT = "POINTER_CORRUPT"
POINTER_STALE = "POINTER_STALE"
HEALTH_NOT_HEALTHY = "HEALTH_NOT_HEALTHY"
CAPABILITY_NOT_GRANTED = "CAPABILITY_NOT_GRANTED"
FORBIDDEN_CAPABILITY = "FORBIDDEN_CAPABILITY"
NOT_CONSUMABLE = "NOT_CONSUMABLE"

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_RUN = re.compile(r"run-[0-9a-f]{28}(?:-[0-9a-f]{12})?\Z")
_INSTALL = re.compile(r"inst-[a-z0-9_-]{1,32}\Z")
_VERSION = re.compile(r"v[0-9]{1,6}(?:\.[0-9]{1,6}){0,2}\Z")
_SLOT = re.compile(r"slot-[0-9a-f]{12}\Z")
_SNAPSHOT_ID = re.compile(r"snap_[0-9a-f]{16}\Z")
_CAPABILITY = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")


@dataclass(frozen=True)
class PublishedPointerPins:
    """Exact, caller-owned identity of one accepted pointer publication."""

    health_sha256: str
    install_sha256: str
    run_id: str
    install_id: str
    health_generation: int
    install_generation: int


@dataclass(frozen=True)
class PublishedPointerView:
    """Immutable declaration-only projection; no operational capability."""

    health_sha256: str
    install_sha256: str
    health_snapshot_digest: str
    run_id: str
    health_generation: int
    install_id: str
    version: str
    ecosystem: str
    install_generation: int
    slot: str
    bundle_digest: str
    snapshot_id: str
    snapshot_digest: str
    grants: Tuple[str, ...]
    guest_acceptance: str = NOT_RUN
    status: str = "CONSUMED_READ_ONLY"
    evidence_labels: Tuple[str, ...] = EVIDENCE_LABELS

    def to_document(self) -> Dict[str, Any]:
        """Return a fresh bounded document; the view itself cannot be changed."""
        return {
            "health_sha256": self.health_sha256,
            "install_sha256": self.install_sha256,
            "health_snapshot_digest": self.health_snapshot_digest,
            "run_id": self.run_id,
            "health_generation": self.health_generation,
            "install_id": self.install_id,
            "version": self.version,
            "ecosystem": self.ecosystem,
            "install_generation": self.install_generation,
            "slot": self.slot,
            "bundle_digest": self.bundle_digest,
            "snapshot_id": self.snapshot_id,
            "snapshot_digest": self.snapshot_digest,
            "grants": list(self.grants),
            "guest_acceptance": self.guest_acceptance,
            "status": self.status,
            "evidence_labels": list(self.evidence_labels),
        }


def _fail(code: str) -> None:
    raise PointerConsumerError(code)


def _mapping(value: Any, code: str = POINTER_CORRUPT) -> Mapping:
    if not isinstance(value, Mapping):
        _fail(code)
    return value


def _fields(value: Mapping, expected: frozenset) -> None:
    if set(value) != expected:
        _fail(POINTER_CORRUPT)


def _text(value: Any, pattern: re.Pattern, code: str = POINTER_CORRUPT) -> str:
    if type(value) is not str or pattern.fullmatch(value) is None:
        _fail(code)
    return value


def _digest(value: Any) -> str:
    if type(value) is not str or _HEX64.fullmatch(value) is None or value == ZERO:
        _fail(POINTER_CORRUPT)
    return value


def _generation(value: Any, code: str = POINTER_CORRUPT) -> int:
    if type(value) is not int or not 1 <= value <= MAX_GENERATION:
        _fail(code)
    return value


def _canonical_digest(document: Mapping) -> str:
    try:
        return digest_bytes(canonical_bytes(document))
    except (BackupRecoveryError, TypeError, ValueError, OverflowError):
        _fail(POINTER_CORRUPT)
    raise AssertionError("unreachable")


def _validate_pins(value: Any) -> PublishedPointerPins:
    if type(value) is not PublishedPointerPins:
        _fail(PIN_INVALID)
    _text(value.health_sha256, _HEX64, PIN_INVALID)
    _text(value.install_sha256, _HEX64, PIN_INVALID)
    _text(value.run_id, _RUN, PIN_INVALID)
    _text(value.install_id, _INSTALL, PIN_INVALID)
    _generation(value.health_generation, PIN_INVALID)
    _generation(value.install_generation, PIN_INVALID)
    return value


def _validate_health(document: Any, pins: PublishedPointerPins) -> Tuple[str, str]:
    _mapping(document)
    _fields(document, HEALTH_KEYS)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        _fail(POINTER_CORRUPT)
    health_generation = _generation(document["generation"])
    if health_generation != pins.health_generation:
        _fail(POINTER_STALE)
    run_id = _text(document["run_id"], _RUN)
    if run_id != pins.run_id:
        _fail(POINTER_STALE)
    for key in ("snapshot_digest", "index_digest", "probe_digest"):
        _digest(document[key])
    raw = _mapping(document["ecosystems"])
    if set(raw) != set(ECOSYSTEM_IDS):
        _fail(POINTER_CORRUPT)
    for name in ECOSYSTEM_IDS:
        entry = _mapping(raw[name])
        _fields(entry, ENTRY_KEYS)
        if entry["status"] not in ("HEALTHY", "QUARANTINED"):
            _fail(POINTER_CORRUPT)
        grants = entry["grants"]
        if type(grants) is not list or len(grants) > MAX_CAPABILITIES:
            _fail(POINTER_CORRUPT)
        for grant in grants:
            _text(grant, _CAPABILITY)
            if grant in FORBIDDEN_CAPABILITIES:
                _fail(FORBIDDEN_CAPABILITY)
            if grant not in CAPABILITIES_BY_ECOSYSTEM[name]:
                _fail(POINTER_CORRUPT)
        if len(set(grants)) != len(grants):
            _fail(POINTER_CORRUPT)
        _digest(entry["decision_digest"])
    if document["guest_acceptance"] != NOT_RUN:
        _fail(POINTER_CORRUPT)
    digest = _canonical_digest(document)
    if digest != pins.health_sha256:
        _fail(POINTER_STALE)
    return digest, run_id


def _validate_install(document: Any, pins: PublishedPointerPins,
                      health_digest: str) -> Tuple[str, str, str, str, str, str,
                                                   str, str]:
    _mapping(document)
    _fields(document, INSTALL_KEYS)
    if type(document["schema"]) is not int or document["schema"] != SCHEMA:
        _fail(POINTER_CORRUPT)
    install_generation = _generation(document["generation"])
    if install_generation != pins.install_generation:
        _fail(POINTER_STALE)
    install_id = _text(document["install_id"], _INSTALL)
    if install_id != pins.install_id:
        _fail(POINTER_STALE)
    version = _text(document["version"], _VERSION)
    ecosystem = _text(document["ecosystem"], re.compile(
        "(?:" + "|".join(ECOSYSTEM_IDS) + r")\Z"))
    slot = _text(document["slot"], _SLOT)
    bundle_digest = _digest(document["bundle_digest"])
    # The immutable-install executor pins the exact canonical health pointer
    # digest here. A different value means the install publication belongs to
    # an older (or forged) health publication: fail closed as stale.
    if document["health_digest"] != health_digest:
        _fail(POINTER_STALE)
    _digest(document["health_digest"])
    snapshot_id = _text(document["snapshot_id"], _SNAPSHOT_ID)
    snapshot_digest = _digest(document["snapshot_digest"])
    if document["guest_acceptance"] != NOT_RUN:
        _fail(POINTER_CORRUPT)
    digest = _canonical_digest(document)
    if digest != pins.install_sha256:
        _fail(POINTER_STALE)
    if snapshot_id != "snap_" + bundle_digest[:16]:
        _fail(NOT_CONSUMABLE)
    if slot != "slot-" + bundle_digest[:12]:
        _fail(NOT_CONSUMABLE)
    return (digest, install_id, version, ecosystem, slot, bundle_digest,
            snapshot_id, snapshot_digest)


def consume_published_pointers(health: Any, install: Any,
                               pins: Any) -> PublishedPointerView:
    """Validate and project two published pointers, or fail closed.

    ``health`` and ``install`` are already-parsed mappings. Raw-byte reading,
    canonical-byte verification and duplicate-key rejection are the caller's
    reader responsibility (see ``tools/lacos_software_center/check_pointers.py``).
    This function performs no I/O of any kind.
    """
    exact = _validate_pins(pins)
    health_digest, run_id = _validate_health(health, exact)
    result = _validate_install(install, exact, health_digest)
    (install_digest, install_id, version, ecosystem, slot, bundle_digest,
     snapshot_id, snapshot_digest) = result
    entry = _mapping(health["ecosystems"][ecosystem])
    if entry["status"] != "HEALTHY":
        _fail(HEALTH_NOT_HEALTHY)
    grants = tuple(entry["grants"])
    if not grants:
        _fail(CAPABILITY_NOT_GRANTED)
    return PublishedPointerView(
        health_sha256=health_digest,
        install_sha256=install_digest,
        health_snapshot_digest=health["snapshot_digest"],
        run_id=run_id,
        health_generation=health["generation"],
        install_id=install_id,
        version=version,
        ecosystem=ecosystem,
        install_generation=install["generation"],
        slot=slot,
        bundle_digest=bundle_digest,
        snapshot_id=snapshot_id,
        snapshot_digest=snapshot_digest,
        grants=grants,
    )
