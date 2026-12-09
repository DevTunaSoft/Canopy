"""Read-only inventory of installed Shell Packs across several install roots.

The startup probe in :mod:`canopy_features.shellpack.host` answers *what is
installed at one root*. A person can have several roots -- a per-user pack
root, a system pack root and an experimental one -- and nothing listed them
together. This module probes a bounded list of roots and returns one record
per root plus the duplicate groups a caller needs to decide which copy is
authoritative. It never decides that itself.

Contract
--------
``inventory(install_roots, host_api_max=...)`` returns a
:class:`PackInventory` containing:

* ``records`` -- one :class:`PackRecord` per distinct install root, ordered by
  root and then by declared pack id. A record carries the root path, status,
  pack id, version, trust, file count, byte count, refusal code and the first
  offending pack-relative path.
* ``duplicates`` -- one :class:`DuplicatePack` for every ``(pack id, version)``
  declared by more than one root, with those roots named. A duplicate is
  information, not an error: this module does not pick a winner.

Status vocabulary (identical to the startup probe)
--------------------------------------------------
``absent``
    Nothing exists at the install root.
``present-verified``
    A manifest was read within bounds and ``loader.verify`` accepted the
    observed tree.
``present-unverified``
    A manifest was read, but the loader refused the pack or its tree. The
    record names the exact ``RefusalReason`` value and, for tree refusals, the
    first offending pack-relative path.
``present-but-unreadable``
    The root exists but the probe could not produce a trustworthy input: the
    root is a file or symlink, the journal/manifest is missing, unreadable,
    oversized or foreign, an entry could not be read, or a bound was exceeded.

One read implementation, two contracts
--------------------------------------
The per-root read, its bounds, its refusal vocabulary and its messages belong
to :func:`canopy_features.shellpack.host.probe`; this module imports them
rather than carrying a second copy. A :class:`PackRecord` is that probe's
:class:`ShellPackState` with the probed root attached, minus the two fields
the inventory contract does not carry (``api_minimum`` and
``declares_executable_qml``). Nothing here reads a tree, so the two contracts
cannot drift apart again.

Bounds
------
* caller roots: ``MAX_ROOTS`` (16),
* pack records: ``MAX_PACKS`` (64),
* per root, the probe's own bounds: install journal ``MAX_JOURNAL_BYTES``
  (256 KiB), manifest 64 KiB, 256 regular files, 4096 observed entries,
  depth ``MAX_TREE_DEPTH`` (32), 1 MiB per file, 8 MiB total.

No symlink is opened, hashed or followed. The root itself is refused if it is
a symlink; a link inside the tree is reported as an observed
``EntryKind.SYMLINK`` so the loader refuses it. Nothing is written, chmodded,
renamed or removed. No subprocess, shell, network, clock or randomness is
used.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .host import (
    MAX_JOURNAL_BYTES,
    MAX_TREE_DEPTH,
    PackStatus,
    ProbeReason,
    ShellPackState,
    normalise_root,
    probe,
)

__all__ = [
    "MAX_JOURNAL_BYTES",
    "MAX_PACKS",
    "MAX_ROOTS",
    "MAX_TREE_DEPTH",
    "DuplicatePack",
    "PackInventory",
    "PackRecord",
    "PackStatus",
    "ProbeReason",
    "inventory",
]

#: Largest number of install roots one call will probe.
MAX_ROOTS = 16
#: Largest number of pack records one call will return.
MAX_PACKS = 64


@dataclass(frozen=True)
class PackRecord:
    """One install root's read-only state.

    ``root`` is the normalised absolute install root the caller supplied.
    ``pack_id``, ``version`` and ``trust`` describe the manifest that was read
    (or ``None`` when none could be read). ``file_count`` and ``total_bytes``
    describe regular files actually observed on disk. ``refusal_code`` is a
    :class:`RefusalReason` value or a :class:`ProbeReason` value, never free
    text. ``offending_path`` is always pack-relative, never absolute.
    """

    root: str
    status: PackStatus
    pack_id: Optional[str] = None
    version: Optional[str] = None
    trust: Optional[str] = None
    file_count: int = 0
    total_bytes: int = 0
    refusal_code: Optional[str] = None
    offending_path: Optional[str] = None
    message: str = ""

    def as_dict(self) -> Dict[str, Any]:
        """Plain JSON-safe mapping for a shell model or a diagnostics log."""

        return {
            "root": self.root,
            "status": self.status.value,
            "pack_id": self.pack_id,
            "version": self.version,
            "trust": self.trust,
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "refusal_code": self.refusal_code,
            "offending_path": self.offending_path,
            "message": self.message,
        }


@dataclass(frozen=True)
class DuplicatePack:
    """A pack id and version declared by more than one install root."""

    pack_id: str
    version: str
    roots: Tuple[str, ...]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "pack_id": self.pack_id,
            "version": self.version,
            "roots": list(self.roots),
        }


@dataclass(frozen=True)
class PackInventory:
    """One bounded, deterministically ordered view of several roots."""

    records: Tuple[PackRecord, ...]
    duplicates: Tuple[DuplicatePack, ...]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "records": [record.as_dict() for record in self.records],
            "duplicates": [group.as_dict() for group in self.duplicates],
        }


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------


def _record(root: str, state: ShellPackState) -> PackRecord:
    """Attach the probed root to the probe's own record.

    ``status`` is carried by identity, so ``record.status is PackStatus.X``
    keeps working exactly as it did when this module built the state itself.
    ``api_minimum`` and ``declares_executable_qml`` stay on ``ShellPackState``;
    the inventory contract does not expose them.
    """

    return PackRecord(
        root=root,
        status=state.status,
        pack_id=state.pack_id,
        version=state.version,
        trust=state.trust,
        file_count=state.file_count,
        total_bytes=state.total_bytes,
        refusal_code=state.refusal_code,
        offending_path=state.offending_path,
        message=state.message,
    )


def _normalise_roots(install_roots: Any) -> List[str]:
    """Validate, bound and de-duplicate the caller's install roots."""

    if isinstance(install_roots, (str, bytes, bytearray)) or not isinstance(
        install_roots, Iterable
    ):
        raise ValueError("install_roots must be an iterable of absolute paths")
    roots: Dict[str, None] = {}
    count = 0
    for value in install_roots:
        count += 1
        if count > MAX_ROOTS:
            raise ValueError("at most %d install roots are allowed" % MAX_ROOTS)
        root = normalise_root(value)
        if root is None:
            raise ValueError("each install root must be an absolute clean path")
        roots[root] = None
    return sorted(roots)


def _duplicates(records: Sequence[PackRecord]) -> Tuple[DuplicatePack, ...]:
    groups: Dict[Tuple[str, str], List[str]] = {}
    for record in records:
        if record.pack_id is None or record.version is None:
            continue
        groups.setdefault((record.pack_id, record.version), []).append(record.root)
    duplicates = [
        DuplicatePack(
            pack_id=pack_id,
            version=version,
            roots=tuple(sorted(roots)),
        )
        for (pack_id, version), roots in groups.items()
        if len(roots) > 1
    ]
    duplicates.sort(key=lambda item: (item.pack_id, item.version))
    return tuple(duplicates)


def inventory(
    install_roots: Sequence[str],
    *,
    host_api_max: int,
) -> PackInventory:
    """Probe each install root once and report what is installed there.

    Reads the install tree and the manifest attested by ``<root>.journal``;
    writes nothing. Invalid roots, more than :data:`MAX_ROOTS` roots or an
    invalid ``host_api_max`` raise :class:`ValueError` because they are caller
    bugs, not pack states. An empty list is a valid empty inventory.

    Records are ordered by root and then by declared pack id, so two runs over
    the same filesystem return the same order. Duplicate groups are ordered by
    pack id and version, with their roots sorted.
    """

    if type(host_api_max) is not int or not 1 <= host_api_max <= 10_000:
        raise ValueError("host_api_max must be an integer from 1 to 10000")
    roots = _normalise_roots(install_roots)
    if len(roots) > MAX_PACKS:
        raise ValueError("at most %d pack records are allowed" % MAX_PACKS)

    records = [
        _record(root, probe(root, host_api_max=host_api_max)) for root in roots
    ]
    records.sort(key=lambda record: (record.root, record.pack_id or ""))
    if len(records) > MAX_PACKS:
        raise ValueError("at most %d pack records are allowed" % MAX_PACKS)
    return PackInventory(records=tuple(records), duplicates=_duplicates(records))
