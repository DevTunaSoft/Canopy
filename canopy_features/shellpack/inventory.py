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

Why the probe is reimplemented here
-----------------------------------
``canopy_features.shellpack.host`` is not present on this branch's base
commit; it is a separate change. Importing it would make this module depend on
unmerged work, so the same read-only checks are implemented here with the
same bounds, the same closed refusal vocabularies and the same fail-closed
order. When ``host`` lands, the two contracts are expected to be reconciled;
this module deliberately reports the same field values either way.

Bounds (all fail closed before unbounded work)
----------------------------------------------
* caller roots: ``MAX_ROOTS`` (16),
* pack records: ``MAX_PACKS`` (64),
* install journal: ``MAX_JOURNAL_BYTES`` (256 KiB),
* manifest document: ``MAX_MANIFEST_BYTES`` (64 KiB, enforced by the loader),
* regular files in one tree: ``MAX_FILES`` (256),
* observed entries in one tree: ``MAX_INVENTORY_ENTRIES`` (4096),
* directory depth: ``MAX_TREE_DEPTH`` (32),
* one file read: ``MAX_FILE_BYTES`` (1 MiB),
* all regular files in one pack: ``MAX_TOTAL_BYTES`` (8 MiB).

No symlink is opened, hashed or followed. The root itself is refused if it is
a symlink; a link inside the tree is reported as an observed
``EntryKind.SYMLINK`` so the loader refuses it. Nothing is written, chmodded,
renamed or removed. No subprocess, shell, network, clock or randomness is
used.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import os
import re
import stat
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from .loader import (
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_INVENTORY_ENTRIES,
    MAX_MANIFEST_BYTES,
    MAX_MESSAGE_CHARS,
    MAX_TOTAL_BYTES,
    EntryFact,
    EntryKind,
    Manifest,
    PreparedPack,
    RefusalReason,
    parse_manifest,
    verify,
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

#: Format version of the installer journal this module understands.
JOURNAL_VERSION = 1
#: Largest install journal document read; mirrors the installer's own bound.
MAX_JOURNAL_BYTES = 262_144
#: Largest accepted directory depth in one installed tree.
MAX_TREE_DEPTH = 32
#: Largest number of install roots one call will probe.
MAX_ROOTS = 16
#: Largest number of pack records one call will return.
MAX_PACKS = 64

_CHUNK = 65_536
_MAX_ROOT_CHARS = 4_096
_MAX_RELATIVE_CHARS = 240
_DRIVE_ROOT = re.compile(r"[A-Za-z]:/\Z", re.ASCII)
_PATH_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}\Z", re.ASCII)
_O_BINARY = getattr(os, "O_BINARY", 0)
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
#: ``True`` where POSIX permission bits survive a chmod. Windows keeps only a
#: read-only flag, so the installer's declared-mode substitution is mirrored
#: here. Detecting that by writing a probe file would violate the no-write
#: contract, hence the platform test.
_MODE_ENFORCED = os.name == "posix"


class PackStatus(str, Enum):
    """The four states one install root can report."""

    ABSENT = "absent"
    PRESENT_VERIFIED = "present-verified"
    PRESENT_UNVERIFIED = "present-unverified"
    PRESENT_BUT_UNREADABLE = "present-but-unreadable"


class ProbeReason(str, Enum):
    """Closed set of probe-side refusal codes.

    Loader refusals are reported verbatim as their :class:`RefusalReason`
    value; these cover cases the loader never sees because the probe could not
    produce a trustworthy input for it.
    """

    ROOT_NOT_DIRECTORY = "ROOT_NOT_DIRECTORY"
    ROOT_SYMLINK = "ROOT_SYMLINK"
    MANIFEST_UNAVAILABLE = "MANIFEST_UNAVAILABLE"
    MANIFEST_UNSAFE = "MANIFEST_UNSAFE"
    MANIFEST_FOREIGN_ROOT = "MANIFEST_FOREIGN_ROOT"
    MANIFEST_TOO_LARGE = "MANIFEST_TOO_LARGE"
    JOURNAL_TOO_LARGE = "JOURNAL_TOO_LARGE"
    JOURNAL_MALFORMED = "JOURNAL_MALFORMED"
    PATH_UNSUPPORTED = "PATH_UNSUPPORTED"
    ENTRY_COUNT_EXCEEDED = "ENTRY_COUNT_EXCEEDED"
    TREE_TOO_DEEP = "TREE_TOO_DEEP"
    FILE_COUNT_EXCEEDED = "FILE_COUNT_EXCEEDED"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    PACK_TOO_LARGE = "PACK_TOO_LARGE"
    IO_ERROR = "IO_ERROR"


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


@dataclass(frozen=True)
class _Failure:
    """Internal: a bounded reason, relative path and printable sentence."""

    reason: ProbeReason
    path: Optional[str]
    message: str


@dataclass(frozen=True)
class _Observed:
    """Internal: one lstat observation before optional hashing."""

    path: str
    kind: EntryKind
    size: int
    mode: int
    ino: int = 0
    dev: int = 0
    sha256: Optional[str] = None


class _TooLarge(Exception):
    """Internal: a read crossed ``MAX_FILE_BYTES``."""


def _bounded(message: str) -> str:
    """Fold to one printable line and enforce the loader's refusal bound."""

    text = "".join(ch if ch.isprintable() else " " for ch in str(message))
    text = " ".join(text.split())
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[: MAX_MESSAGE_CHARS - 3].rstrip() + "..."
    return text


def _normalise_root(value: Any) -> Optional[str]:
    """Validate an absolute root path and return forward slashes.

    Mirrors the loader's root rule: absolute, printable, no ``..``, no empty
    or ``.`` component, and no UNC prefix.
    """

    if not isinstance(value, str) or not value or len(value) > _MAX_ROOT_CHARS:
        return None
    if any(not ch.isprintable() for ch in value):
        return None
    text = value.replace("\\", "/")
    if text.startswith("//"):
        return None
    drive = re.match(r"[A-Za-z]:/", text) is not None
    if not (text.startswith("/") or drive):
        return None
    if _DRIVE_ROOT.fullmatch(text) or text == "/":
        return text
    if text.endswith("/"):
        text = text[:-1]
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts[1:]):
        return None
    return text


def _child(root: str, relative: str) -> str:
    if not relative:
        return root
    if root.endswith("/"):
        return root + relative
    return root + "/" + relative


def _lstat(path: str) -> Optional[os.stat_result]:
    try:
        return os.lstat(path)
    except OSError:
        return None


def _counts(observed: List[_Observed]) -> Tuple[int, int]:
    files = [item for item in observed if item.kind is EntryKind.FILE]
    return len(files), sum(item.size for item in files)


# ---------------------------------------------------------------------------
# Journal and manifest acquisition
# ---------------------------------------------------------------------------


class _DuplicateField(ValueError):
    pass


class _BadConstant(ValueError):
    pass


def _unique_object(pairs: Any) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateField(key)
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise _BadConstant(value)


def _read_bounded(path: str, limit: int) -> Tuple[Optional[bytes], Optional[_Failure]]:
    """Read at most ``limit`` bytes from a regular file without following links."""

    st = _lstat(path)
    if st is None:
        return None, _Failure(
            ProbeReason.MANIFEST_UNAVAILABLE,
            None,
            "no install journal attests a manifest for this root",
        )
    if stat.S_ISLNK(st.st_mode):
        return None, _Failure(
            ProbeReason.MANIFEST_UNSAFE,
            None,
            "install journal is a symlink and was not followed",
        )
    if not stat.S_ISREG(st.st_mode):
        return None, _Failure(
            ProbeReason.MANIFEST_UNSAFE,
            None,
            "install journal is not a regular file",
        )
    if st.st_size > limit:
        return None, _Failure(
            ProbeReason.JOURNAL_TOO_LARGE,
            None,
            "install journal exceeds %d bytes" % limit,
        )
    try:
        fd = os.open(path, os.O_RDONLY | _O_BINARY | _O_NOFOLLOW)
    except OSError:
        return None, _Failure(
            ProbeReason.MANIFEST_UNAVAILABLE,
            None,
            "install journal could not be opened",
        )
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            return None, _Failure(
                ProbeReason.MANIFEST_UNSAFE,
                None,
                "install journal changed kind while being opened",
            )
        if (opened.st_ino, opened.st_dev) != (st.st_ino, st.st_dev):
            return None, _Failure(
                ProbeReason.MANIFEST_UNSAFE,
                None,
                "install journal changed identity while being opened",
            )
        chunks: List[bytes] = []
        size = 0
        while True:
            try:
                chunk = os.read(fd, _CHUNK)
            except OSError:
                return None, _Failure(
                    ProbeReason.MANIFEST_UNAVAILABLE,
                    None,
                    "install journal could not be read",
                )
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                return None, _Failure(
                    ProbeReason.JOURNAL_TOO_LARGE,
                    None,
                    "install journal exceeds %d bytes" % limit,
                )
            chunks.append(chunk)
        return b"".join(chunks), None
    finally:
        os.close(fd)


def _manifest_from_journal(
    journal_path: str, install_root: str
) -> Tuple[Optional[bytes], Optional[_Failure]]:
    raw, failure = _read_bounded(journal_path, MAX_JOURNAL_BYTES)
    if failure is not None:
        return None, failure
    assert raw is not None
    try:
        document = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, ValueError, UnicodeError, RecursionError):
        return None, _Failure(
            ProbeReason.JOURNAL_MALFORMED,
            None,
            "install journal is not a valid journal document",
        )
    if not isinstance(document, dict):
        return None, _Failure(
            ProbeReason.JOURNAL_MALFORMED,
            None,
            "install journal must be one JSON object",
        )
    if type(document.get("journal_version")) is not int or (
        document.get("journal_version") != JOURNAL_VERSION
    ):
        return None, _Failure(
            ProbeReason.JOURNAL_MALFORMED,
            None,
            "install journal has an unsupported journal version",
        )
    recorded_root = document.get("install_root")
    if recorded_root is not None:
        normalised = _normalise_root(recorded_root)
        if normalised is None or normalised != install_root:
            return None, _Failure(
                ProbeReason.MANIFEST_FOREIGN_ROOT,
                None,
                "install journal belongs to another install root",
            )
    manifest_document = document.get("manifest")
    if not isinstance(manifest_document, dict):
        return None, _Failure(
            ProbeReason.JOURNAL_MALFORMED,
            None,
            "install journal has no attested manifest",
        )
    try:
        data = json.dumps(
            manifest_document,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        return None, _Failure(
            ProbeReason.JOURNAL_MALFORMED,
            None,
            "install journal manifest cannot be re-encoded",
        )
    return data, None


# ---------------------------------------------------------------------------
# Bounded tree walk and hashing
# ---------------------------------------------------------------------------


def _scan(root: str) -> Tuple[List[_Observed], Optional[_Failure]]:
    """lstat every entry, bounded; never follows a symlink."""

    observed: List[_Observed] = []
    stack: List[Tuple[str, int]] = [("", 0)]
    entries = 0
    while stack:
        relative, depth = stack.pop()
        if depth > MAX_TREE_DEPTH:
            return observed, _Failure(
                ProbeReason.TREE_TOO_DEEP,
                relative or None,
                "installed tree is deeper than %d levels" % MAX_TREE_DEPTH,
            )
        directory = _child(root, relative)
        try:
            with os.scandir(directory) as iterator:
                names = sorted(item.name for item in iterator)
        except OSError:
            return observed, _Failure(
                ProbeReason.IO_ERROR,
                relative or None,
                "a directory in the installed tree could not be read",
            )
        for name in names:
            if not name or name in (".", ".."):
                continue
            path = name if not relative else relative + "/" + name
            if (
                len(path) > _MAX_RELATIVE_CHARS
                or not all(
                    _PATH_PART.fullmatch(part) for part in path.split("/")
                )
            ):
                return observed, _Failure(
                    ProbeReason.PATH_UNSUPPORTED,
                    path[:_MAX_RELATIVE_CHARS],
                    "installed path is not a supported pack-relative path",
                )
            try:
                st = os.lstat(_child(root, path))
            except OSError:
                return observed, _Failure(
                    ProbeReason.IO_ERROR,
                    path,
                    "an installed entry could not be inspected",
                )
            entries += 1
            if entries > MAX_INVENTORY_ENTRIES:
                return observed, _Failure(
                    ProbeReason.ENTRY_COUNT_EXCEEDED,
                    path,
                    "installed tree exceeds %d entries" % MAX_INVENTORY_ENTRIES,
                )
            mode = st.st_mode & 0o7777
            if stat.S_ISLNK(st.st_mode):
                observed.append(_Observed(path, EntryKind.SYMLINK, 0, mode))
            elif stat.S_ISDIR(st.st_mode):
                observed.append(_Observed(path, EntryKind.DIRECTORY, 0, mode))
                stack.append((path, depth + 1))
            elif stat.S_ISREG(st.st_mode):
                observed.append(_Observed(
                    path,
                    EntryKind.FILE,
                    st.st_size,
                    mode,
                    ino=st.st_ino,
                    dev=st.st_dev,
                ))
            else:
                observed.append(_Observed(path, EntryKind.OTHER, 0, mode))

    observed.sort(key=lambda item: item.path)
    files = [item for item in observed if item.kind is EntryKind.FILE]
    if len(files) > MAX_FILES:
        return observed, _Failure(
            ProbeReason.FILE_COUNT_EXCEEDED,
            files[MAX_FILES].path,
            "installed tree has more than %d files" % MAX_FILES,
        )
    for item in files:
        if item.size > MAX_FILE_BYTES:
            return observed, _Failure(
                ProbeReason.FILE_TOO_LARGE,
                item.path,
                "installed file exceeds %d bytes" % MAX_FILE_BYTES,
            )
    total = 0
    for item in files:
        total += item.size
        if total > MAX_TOTAL_BYTES:
            return observed, _Failure(
                ProbeReason.PACK_TOO_LARGE,
                item.path,
                "installed files exceed %d bytes in total" % MAX_TOTAL_BYTES,
            )
    return observed, None


def _digest_file(path: str, expected: _Observed) -> Tuple[str, int]:
    """Hash one regular file, refusing a symlink or a swapped identity."""

    fd = os.open(path, os.O_RDONLY | _O_BINARY | _O_NOFOLLOW)
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            raise OSError("entry is no longer a regular file")
        if (opened.st_ino, opened.st_dev) != (expected.ino, expected.dev):
            raise OSError("entry changed identity after inspection")
        digest = hashlib.sha256()
        size = 0
        while True:
            chunk = os.read(fd, _CHUNK)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                raise _TooLarge
            digest.update(chunk)
        return digest.hexdigest(), size
    finally:
        os.close(fd)


def _hash_tree(
    root: str, observed: List[_Observed]
) -> Tuple[Optional[List[EntryFact]], Optional[_Failure]]:
    facts: List[EntryFact] = []
    for item in observed:
        if item.kind is not EntryKind.FILE:
            facts.append(EntryFact(
                path=item.path,
                kind=item.kind,
                size=item.size,
                mode=item.mode,
            ))
            continue
        try:
            sha256, size = _digest_file(_child(root, item.path), item)
        except _TooLarge:
            return None, _Failure(
                ProbeReason.FILE_TOO_LARGE,
                item.path,
                "installed file exceeds %d bytes" % MAX_FILE_BYTES,
            )
        except OSError:
            return None, _Failure(
                ProbeReason.IO_ERROR,
                item.path,
                "an installed file could not be read",
            )
        facts.append(EntryFact(
            path=item.path,
            kind=EntryKind.FILE,
            size=size,
            sha256=sha256,
            mode=item.mode,
        ))
    return facts, None


# ---------------------------------------------------------------------------
# Verify refusal attribution
# ---------------------------------------------------------------------------

_ATTRIBUTABLE = frozenset({
    RefusalReason.INSTALL_VERIFY_EXTRA,
    RefusalReason.INSTALL_VERIFY_MISSING,
    RefusalReason.INSTALL_VERIFY_DIGEST,
    RefusalReason.INSTALL_VERIFY_MODE,
    RefusalReason.INSTALL_VERIFY_SYMLINK,
    RefusalReason.INSTALL_VERIFY_KIND,
})


def _first_offending_path(
    manifest: Manifest, facts: List[EntryFact]
) -> Optional[str]:
    """Name the path the loader refused first.

    The decision is always the loader's; this repeats its documented check
    order over the same facts so the record can name a path instead of
    parsing it back out of a sentence.
    """

    by_path = {fact.path: fact for fact in facts}
    owned = {item.path: item for item in manifest.files}
    for path in sorted(by_path):
        fact = by_path[path]
        if path in owned or fact.kind is EntryKind.DIRECTORY:
            continue
        return path
    for path in sorted(owned):
        declared = owned[path]
        fact = by_path.get(path)
        if fact is None:
            return path
        if fact.kind is EntryKind.SYMLINK:
            return path
        if fact.kind is not EntryKind.FILE:
            return path
        if fact.sha256 != declared.sha256:
            return path
        if fact.mode is None or (fact.mode & 0o7777) != declared.mode:
            return path
    return None


# ---------------------------------------------------------------------------
# Record construction
# ---------------------------------------------------------------------------


def _absent(root: str) -> PackRecord:
    return PackRecord(
        root=root,
        status=PackStatus.ABSENT,
        message="no shell pack is installed at this root",
    )


def _unreadable(
    root: str,
    failure: _Failure,
    *,
    manifest: Optional[Manifest] = None,
    observed: Optional[List[_Observed]] = None,
) -> PackRecord:
    count, total = _counts(observed or [])
    return PackRecord(
        root=root,
        status=PackStatus.PRESENT_BUT_UNREADABLE,
        pack_id=manifest.pack_id if manifest is not None else None,
        version=manifest.version if manifest is not None else None,
        trust=manifest.trust if manifest is not None else None,
        file_count=count,
        total_bytes=total,
        refusal_code=failure.reason.value,
        offending_path=failure.path,
        message=_bounded(failure.message),
    )


def _probe(root: str, host_api_max: int) -> PackRecord:
    try:
        st = os.lstat(root)
    except FileNotFoundError:
        return _absent(root)
    except OSError:
        return _unreadable(root, _Failure(
            ProbeReason.IO_ERROR,
            None,
            "install root could not be inspected",
        ))
    if stat.S_ISLNK(st.st_mode):
        return _unreadable(root, _Failure(
            ProbeReason.ROOT_SYMLINK,
            None,
            "install root is a symlink and was not followed",
        ))
    if not stat.S_ISDIR(st.st_mode):
        return _unreadable(root, _Failure(
            ProbeReason.ROOT_NOT_DIRECTORY,
            None,
            "install root is not a directory",
        ))

    raw, failure = _manifest_from_journal(root + ".journal", root)
    if failure is not None:
        return _unreadable(root, failure)
    assert raw is not None

    parsed = parse_manifest(raw)
    if not parsed.ok:
        assert parsed.reason is not None
        if parsed.reason is RefusalReason.MANIFEST_TOO_LARGE:
            return _unreadable(root, _Failure(
                ProbeReason.MANIFEST_TOO_LARGE,
                None,
                parsed.message,
            ))
        return PackRecord(
            root=root,
            status=PackStatus.PRESENT_UNVERIFIED,
            refusal_code=parsed.reason.value,
            message=parsed.message,
        )
    manifest = parsed.manifest
    assert manifest is not None

    observed, failure = _scan(root)
    if failure is not None:
        return _unreadable(root, failure, manifest=manifest, observed=observed)

    facts, failure = _hash_tree(root, observed)
    if failure is not None:
        return _unreadable(root, failure, manifest=manifest, observed=observed)
    assert facts is not None

    if not _MODE_ENFORCED:
        # Match the installer: where the host cannot express POSIX bits, the
        # declared mode is reported for the manifest's own files. Extra files
        # keep whatever the host reports.
        declared = {item.path: item.mode for item in manifest.files}
        facts = [
            EntryFact(
                path=fact.path,
                kind=fact.kind,
                size=fact.size,
                sha256=fact.sha256,
                mode=declared.get(fact.path, fact.mode),
            )
            if fact.kind is EntryKind.FILE and fact.path in declared
            else fact
            for fact in facts
        ]

    prepared = PreparedPack(
        manifest=manifest,
        pack_root=root + ".source",
        install_root=root,
        host_api_max=host_api_max,
    )
    result = verify(prepared, installed_entries=facts)
    count, total = _counts(observed)

    if result.ok:
        return PackRecord(
            root=root,
            status=PackStatus.PRESENT_VERIFIED,
            pack_id=manifest.pack_id,
            version=manifest.version,
            trust=manifest.trust,
            file_count=count,
            total_bytes=total,
            message=_bounded(
                "%s %s verified: %d file(s), %d bytes"
                % (manifest.pack_id, manifest.version, count, total)
            ),
        )

    reason = result.reason
    path = (
        _first_offending_path(manifest, facts)
        if reason in _ATTRIBUTABLE
        else None
    )
    return PackRecord(
        root=root,
        status=PackStatus.PRESENT_UNVERIFIED,
        pack_id=manifest.pack_id,
        version=manifest.version,
        trust=manifest.trust,
        file_count=count,
        total_bytes=total,
        refusal_code=reason.value if reason is not None else None,
        offending_path=path,
        message=result.message,
    )


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------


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
        root = _normalise_root(value)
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

    records = [_probe(root, host_api_max) for root in roots]
    records.sort(key=lambda record: (record.root, record.pack_id or ""))
    if len(records) > MAX_PACKS:
        raise ValueError("at most %d pack records are allowed" % MAX_PACKS)
    return PackInventory(records=tuple(records), duplicates=_duplicates(records))
