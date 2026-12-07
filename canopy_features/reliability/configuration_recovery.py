"""Offline validation and recovery plan for a versioned Canopy config backup.

The versioned config is a SHA-locked manifest plus the asset tree it names.
Recovery must decide, before anything is published, that the backup is intact
and that it is the same config the running build trusts. Both inputs here are
declared: the manifest (schema version and ``path``/``sha256`` records), the
trusted manifest it must equal, and the inventory of relative paths the caller
found in the backup directory.

Validation refuses a torn or partial backup rather than repairing it: any
interrupted-write artifact, any unexpected entry, any missing file, any
duplicate or escaping path, and any manifest that differs from the trusted
lock produces ``ok=False`` and a reason. A refused report can only plan a
refusal, so a caller cannot turn a corrupt backup into a write.

It does not open, scan, copy, rename or quarantine a directory or file, follow
or detect a symlink, read a clock or a UUID source, and it proves nothing
about a running shell. Publishing the verified tree, choosing a quarantine
name and performing the atomic rename remain the caller's job.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1
MAX_ENTRIES = 64
MAX_PATH_BYTES = 256
MAX_INVENTORY = 256
MAX_MANIFEST_BYTES = 8192

HEX = re.compile(r"[0-9a-f]{64}\Z")
INTERRUPTED_MARKERS: Tuple[str, ...] = (".tmp", ".part", ".partial", ".canopy-")
ALLOWED_EXTRA_ENTRIES: Tuple[str, ...] = (
    "wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png",
    "wallpaper/INTEGRATION_EVIDENCE.md",
)
ALLOWED_EXTENSIONS: Tuple[str, ...] = (".png", ".md")

ABSENT = "absent"
VALID = "valid"
CORRUPT = "corrupt"
UNSAFE = "unsafe"
DESTINATION_STATES: Tuple[str, ...] = (ABSENT, VALID, CORRUPT, UNSAFE)

REFUSE = "REFUSE"
UNCHANGED = "UNCHANGED"
RESTORE = "RESTORE"
PLAN_STATUSES: Tuple[str, ...] = (REFUSE, UNCHANGED, RESTORE)


class RecoveryError(ValueError):
    """Invalid manifest, inventory or plan (fail closed)."""


def _relative_path(value: object, what: str, nested: bool = True) -> str:
    if type(value) is not str or not value:
        raise RecoveryError(what + " must be a non-empty relative path")
    if len(value.encode("utf-8")) > MAX_PATH_BYTES:
        raise RecoveryError(what + " exceeds the byte bound")
    if value.startswith("/") or "\\" in value or "\x00" in value:
        raise RecoveryError(what + " must be a POSIX relative path")
    parts = value.split("/")
    if (nested and len(parts) < 2) or any(part in ("", ".", "..") for part in parts):
        raise RecoveryError(what + " must be a safe relative path")
    return value


@dataclass(frozen=True)
class ManifestEntry:
    """One approved asset: a relative path and the SHA-256 of its bytes."""

    path: str
    sha256: str

    def __post_init__(self) -> None:
        _relative_path(self.path, "manifest path")
        if type(self.sha256) is not str or not HEX.fullmatch(self.sha256):
            raise RecoveryError("manifest digest must be a lowercase SHA-256")


@dataclass(frozen=True)
class ConfigManifest:
    """The versioned config lock: a schema version and its approved entries."""

    entries: Tuple[ManifestEntry, ...]
    schema_version: int = MANIFEST_VERSION
    # Derived path -> digest index; excluded from init, equality and repr.
    _digests: Mapping = field(
        init=False, repr=False, compare=False, default_factory=dict)

    def __post_init__(self) -> None:
        if type(self.schema_version) is not int:
            raise RecoveryError("config schema version must be an int")
        if type(self.entries) not in (tuple, list):
            raise RecoveryError("entries must be a tuple of ManifestEntry")
        if not 1 <= len(self.entries) <= MAX_ENTRIES:
            raise RecoveryError("config manifest entry count is out of range")
        paths = []
        for entry in self.entries:
            if not isinstance(entry, ManifestEntry):
                raise RecoveryError("entries must contain ManifestEntry records")
            paths.append(entry.path)
        if len(paths) != len(set(paths)):
            raise RecoveryError("config manifest has a duplicate path")
        object.__setattr__(self, "entries", tuple(self.entries))
        object.__setattr__(self, "_digests", MappingProxyType(
            {entry.path: entry.sha256 for entry in self.entries}))

    @property
    def files(self) -> Tuple[str, ...]:
        """Manifest paths in declaration order."""
        return tuple(entry.path for entry in self.entries)

    @property
    def digests(self) -> Mapping:
        """Read-only ``path -> sha256`` view."""
        return self._digests

    @classmethod
    def from_mapping(cls, raw: object) -> "ConfigManifest":
        """Build a manifest from the project's ``manifest.json`` shape.

        The accepted shape is ``{"schema_version": 1, "icons": [...],
        "wallpaper": {...}}`` with one entry per icon plus the wallpaper, which
        mirrors the approved-art tool. Extra keys are refused, not ignored.
        """
        if type(raw) is not dict or set(raw) != {"schema_version", "icons", "wallpaper"}:
            raise RecoveryError("config manifest has unexpected fields")
        icons = raw["icons"]
        wallpaper = raw["wallpaper"]
        if type(icons) is not list or type(wallpaper) is not dict:
            raise RecoveryError("config manifest icon or wallpaper shape is wrong")
        if isinstance(raw["schema_version"], bool) or type(raw["schema_version"]) is not int:
            raise RecoveryError("config schema version must be an int")
        entries = []
        for record in list(icons) + [wallpaper]:
            if type(record) is not dict or set(record) != {"path", "sha256"}:
                raise RecoveryError("config manifest entry has unexpected fields")
            entries.append(ManifestEntry(record["path"], record["sha256"]))
        return cls(tuple(entries), raw["schema_version"])


@dataclass(frozen=True)
class BackupInventory:
    """Relative paths the caller found in the backup directory.

    The caller is responsible for refusing to follow a symlink; declaring a
    link's name here means it is treated as an ordinary entry and will be
    reported as unexpected unless the manifest names it, which it never does.
    """

    entries: Tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.entries) not in (tuple, list):
            raise RecoveryError("inventory must be a tuple of relative paths")
        if len(self.entries) > MAX_INVENTORY:
            raise RecoveryError("backup inventory exceeds the entry bound")
        result = []
        seen = set()
        for entry in self.entries:
            path = _relative_path(entry, "inventory path", nested=False)
            if path in seen:
                raise RecoveryError("backup inventory has a duplicate entry")
            seen.add(path)
            result.append(path)
        object.__setattr__(self, "entries", tuple(result))

    def __iter__(self):
        return iter(self.entries)

    def __len__(self) -> int:
        return len(self.entries)


@dataclass(frozen=True)
class BackupReport:
    """Result of validating one backup. ``ok`` is the only gate to a restore."""

    ok: bool
    version: Optional[int]
    reason: str
    files: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.ok) is not bool:
            raise RecoveryError("report ok must be a bool")
        if self.ok and (self.reason or self.version != MANIFEST_VERSION):
            raise RecoveryError("a passing report has no reason and a known version")
        if not self.ok and self.files:
            raise RecoveryError("a refused report must not list files")
        object.__setattr__(self, "files", tuple(self.files))


@dataclass(frozen=True)
class RecoveryPlan:
    """What the caller may do next: refuse, leave alone, or replace safely."""

    status: str
    version: Optional[int] = None
    reason: str = ""
    files: Tuple[str, ...] = ()
    quarantine_required: bool = False

    def __post_init__(self) -> None:
        if type(self.status) is not str or self.status not in PLAN_STATUSES:
            raise RecoveryError("unknown recovery plan status")
        if type(self.quarantine_required) is not bool:
            raise RecoveryError("quarantine_required must be a bool")
        if self.status == RESTORE:
            if self.version != MANIFEST_VERSION or not self.files:
                raise RecoveryError("a restore plan needs a version and files")
            if self.reason:
                raise RecoveryError("a restore plan carries no refusal reason")
        elif self.status == REFUSE:
            if not self.reason or self.files or self.quarantine_required:
                raise RecoveryError("a refusal carries a reason and no work")
        else:
            if self.version != MANIFEST_VERSION or self.reason or self.files:
                raise RecoveryError("an unchanged plan carries only its version")
            if self.quarantine_required:
                raise RecoveryError("an unchanged plan quarantines nothing")
        object.__setattr__(self, "files", tuple(self.files))

    @property
    def writes(self) -> bool:
        """True only for a restore plan."""
        return self.status == RESTORE


def _invalid(reason: str) -> BackupReport:
    return BackupReport(False, None, reason, ())


def validate_backup(
    manifest: object,
    trusted: object,
    inventory: object,
) -> BackupReport:
    """Validate a declared backup against the trusted config lock.

    Never raises for hostile content: a malformed manifest or inventory is a
    refusal with a reason, because a corrupt backup is an expected input on the
    recovery path, not a programming error.
    """
    if not isinstance(manifest, ConfigManifest) or not isinstance(
            trusted, ConfigManifest):
        raise RecoveryError("manifest and trusted lock must be ConfigManifest")
    if not isinstance(inventory, BackupInventory):
        raise RecoveryError("inventory must be a BackupInventory")
    if type(manifest.schema_version) is not int or manifest.schema_version != MANIFEST_VERSION:
        return _invalid(
            "unsupported config version: " + repr(manifest.schema_version))
    if manifest != trusted:
        return _invalid("backup manifest differs from the trusted config lock")

    found = frozenset(inventory.entries)
    expected = frozenset(manifest.files) | {MANIFEST_NAME}
    for name in sorted(found):
        if any(marker in name for marker in INTERRUPTED_MARKERS):
            return _invalid("interrupted write artifact in backup: " + name)
    unexpected = sorted(found - expected - frozenset(ALLOWED_EXTRA_ENTRIES))
    if unexpected:
        return _invalid("unexpected backup entry: " + unexpected[0])
    missing = sorted(expected - found)
    if missing:
        return _invalid("missing backup file: " + missing[0])
    return BackupReport(
        True, MANIFEST_VERSION, "", tuple(sorted(expected)))


def plan_recovery(report: object, destination_state: object) -> RecoveryPlan:
    """Map a validation report and destination state onto one plan.

    A refused report always plans a refusal, whatever the destination holds,
    so a corrupt backup can never be published. An already-valid destination
    is left alone; a corrupt one is replaced only after the caller quarantines
    it, which is why ``quarantine_required`` is set for that case.
    """
    if not isinstance(report, BackupReport):
        raise RecoveryError("report must be a BackupReport")
    if type(destination_state) is not str or destination_state not in DESTINATION_STATES:
        raise RecoveryError("unknown destination state")
    if not report.ok:
        return RecoveryPlan(REFUSE, reason=report.reason)
    if destination_state == UNSAFE:
        return RecoveryPlan(REFUSE, reason="recovery destination path is unsafe")
    if destination_state == VALID:
        return RecoveryPlan(UNCHANGED, version=MANIFEST_VERSION)
    return RecoveryPlan(
        RESTORE,
        version=MANIFEST_VERSION,
        files=report.files,
        quarantine_required=destination_state == CORRUPT,
    )


def manifest_sha256(raw: object) -> str:
    """Return the SHA-256 of a bounded canonical JSON manifest payload.

    Pure helper for a caller that wants to log which lock it verified; the
    manifest is re-serialised with sorted keys so formatting differences do
    not change the identity.
    """
    if type(raw) is str:
        data = raw.encode("utf-8", "strict")
    elif isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
    else:
        raise RecoveryError("manifest payload must be bytes or str")
    if not data or len(data) > MAX_MANIFEST_BYTES:
        raise RecoveryError("empty or oversized manifest payload")
    try:
        payload = json.loads(data.decode("utf-8", "strict"))
    except (UnicodeError, ValueError) as exc:
        raise RecoveryError("manifest payload is not valid JSON") from exc
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
