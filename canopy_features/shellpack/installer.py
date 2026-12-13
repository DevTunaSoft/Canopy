"""Filesystem half of a Canopy Shell Pack install: stage, journal, commit.

:mod:`canopy_features.shellpack.loader` decides *what* an install means and
refuses to touch the disk. This module is the caller it expects: it reads the
pack bytes, stages them next to the target, asks the loader again about the
staged tree, and only then makes the pack appear with one rename.

Invariants
----------
* **No partial install is ever visible.** Files are written into a private
  staging directory and then moved into place with a single ``rename``. Every
  staged file is written as ``<path>.partial`` and renamed per file, so a
  crashed copy leaves a scratch file, never a truncated manifest path.
* **The journal is written before every mutation.** It is a bounded, atomic,
  canonical JSON document. It records the pack identity, the manifest it was
  validated against and the pack-relative files actually written. A journal
  written by another pack id, version, manifest or install root is refused
  instead of reused.
* **Rollback is the loader's plan, executed.** ``rollback`` calls
  ``loader.rollback`` with the journal's applied paths and freshly observed
  entries; it refuses unowned paths and refuses to delete a file that changed
  after install, reporting it rather than forcing it. Directories that still
  hold foreign files are kept and reported.
* **Trust is never decided here.** The caller supplies a
  :class:`ProvenanceDecision`. A pack that ships executable QML is refused
  unless that decision is ``FIRST_PARTY``, and a manifest that *declares*
  ``first-party`` while the caller does not say so is refused as a
  contradiction.
* No shell, no subprocess, no network, no clock and no randomness. Every
  filesystem read is bounded; symlinks are refused with ``lstat`` and never
  followed; every path is derived from a declared input.

The publish record
------------------
The journal and the install root are two different filesystem objects, so no
single atomic step can cover both. The ``COMMIT`` record is therefore written
*and fsynced* before the rename, and it names the exact tree the rename is
about to publish (``tree_digest``: a canonical digest of every manifest-owned
path, its kind, permission bits, size and content digest). A crash at any
point then leaves an unambiguous state, and the next run resolves it by
comparing the tree on disk with the recorded digest:

* tree at ``install_root`` matches the record: the rename happened; the
  journal is advanced to ``COMMITTED`` and the install stands (``RECOVERED``);
* staged tree at ``staging_root`` matches the record: the rename never
  happened; the tree is published and the journal advanced (``RESUMED``);
* neither matches: the tree changed between the record and the publish, and
  the run refuses with ``TREE_CHANGED_BEFORE_PUBLISH`` instead of guessing.

Durability ordering
-------------------
``_record_publish`` writes the ``COMMIT`` record, fsyncs the journal file,
fsyncs the journal's directory and the staging root's directory, and only then
does the caller rename. On POSIX that makes the record on disk before the tree
can be visible; on Windows a directory has no handle to fsync and the
directory step is a documented no-op (the file fsync still happens).

Remaining window
----------------
A writer with the same privileges as the installer can still change a staged
byte after the last verification and before the rename. That window is not
prevented, but it is no longer ambiguous: the post-rename verification and any
later run both compare against the recorded digest and refuse with
``TREE_CHANGED_BEFORE_PUBLISH`` (or ``POST_INSTALL_VERIFY_FAILED`` at the
moment of publication).

Recovery
--------
``recover(journal_path)`` (command line: ``python -m
canopy_features.shellpack.installer --recover <journal>``) reports the state
it found and either advances a publish record, publishes a verified staged
tree, discards an unstarted staging tree, or completes a removal. It refuses
to act on a journal whose roots are not siblings of the journal itself, and
it is safe to run twice: a settled journal reports ``NOTHING_TO_DO``.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from .loader import (
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_INVENTORY_ENTRIES,
    MAX_MANIFEST_BYTES,
    MAX_MESSAGE_CHARS,
    EntryFact,
    EntryKind,
    Manifest,
    Operation,
    OperationKind,
    PreparedPack,
    RefusalReason,
    apply as plan_apply,
    parse_manifest,
    prepare,
    rollback as plan_rollback,
    verify,
)

__all__ = [
    "InstallFailure",
    "InstallRequest",
    "InstallResult",
    "Journal",
    "JournalState",
    "Outcome",
    "ProvenanceDecision",
    "RecoveryReport",
    "install",
    "main",
    "read_journal",
    "recover",
    "rollback",
    "JOURNAL_VERSION",
    "MAX_JOURNAL_BYTES",
    "MAX_STAGED_ENTRIES",
]

#: Format version of the journal document. A different value is refused.
#: Version 2 adds ``tree_digest``: the exact tree the publish record describes.
JOURNAL_VERSION = 2
#: Largest accepted journal document. 256 manifest files plus their applied
#: paths stay well inside this bound; anything larger is refused unread.
MAX_JOURNAL_BYTES = 262_144
#: Largest accepted entry count in one walking inventory.
MAX_STAGED_ENTRIES = MAX_INVENTORY_ENTRIES
#: Largest accepted directory depth in one walking inventory.
MAX_TREE_DEPTH = 32

_CHUNK = 65_536
_MAX_ROOT_CHARS = 4_096
_O_BINARY = getattr(os, "O_BINARY", 0)
_DRIVE_ROOT = re.compile(r"[A-Za-z]:/\Z", re.ASCII)
_HEX64 = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_JOURNAL_SUFFIX = ".journal"
_STAGING_SUFFIX = ".staging"
_PARTIAL_SUFFIX = ".partial"

_JOURNAL_KEYS = frozenset({
    "journal_version",
    "pack_id",
    "version",
    "install_root",
    "staging_root",
    "pack_root",
    "journal_path",
    "state",
    "seq",
    "mode_enforced",
    "applied",
    "pending",
    "pending_kind",
    "tree_digest",
    "manifest",
})


# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------


class InstallFailure(str, Enum):
    """Closed set of reasons the *installer* refuses or aborts a run.

    Loader refusals are not repeated here: when a phase refuses, the result
    carries the loader's own :class:`RefusalReason` verbatim in
    :attr:`InstallResult.reason` together with ``LOADER_REFUSED``.
    """

    REQUEST_INVALID = "REQUEST_INVALID"
    LOADER_REFUSED = "LOADER_REFUSED"
    PROVENANCE_INVALID = "PROVENANCE_INVALID"
    PROVENANCE_CONTRADICTS_DECLARATION = "PROVENANCE_CONTRADICTS_DECLARATION"
    EXECUTABLE_QML_UNVERIFIED = "EXECUTABLE_QML_UNVERIFIED"
    TARGET_EXISTS = "TARGET_EXISTS"
    TARGET_IS_ROOT = "TARGET_IS_ROOT"
    TARGET_NOT_WRITABLE = "TARGET_NOT_WRITABLE"
    TARGET_NOT_DIRECTORY = "TARGET_NOT_DIRECTORY"
    SYMLINK_REFUSED = "SYMLINK_REFUSED"
    STAGING_UNAVAILABLE = "STAGING_UNAVAILABLE"
    STAGING_FOREIGN_FILESYSTEM = "STAGING_FOREIGN_FILESYSTEM"
    STAGED_DIGEST_MISMATCH = "STAGED_DIGEST_MISMATCH"
    STAGED_VERIFY_FAILED = "STAGED_VERIFY_FAILED"
    PACK_CHANGED_DURING_INSTALL = "PACK_CHANGED_DURING_INSTALL"
    RENAME_CROSS_FILESYSTEM = "RENAME_CROSS_FILESYSTEM"
    RENAME_FAILED = "RENAME_FAILED"
    POST_INSTALL_VERIFY_FAILED = "POST_INSTALL_VERIFY_FAILED"
    TREE_CHANGED_BEFORE_PUBLISH = "TREE_CHANGED_BEFORE_PUBLISH"
    PUBLISH_STATE_AMBIGUOUS = "PUBLISH_STATE_AMBIGUOUS"
    INSTALLED_TREE_MODIFIED = "INSTALLED_TREE_MODIFIED"
    RECOVER_LAYOUT_UNSUPPORTED = "RECOVER_LAYOUT_UNSUPPORTED"
    JOURNAL_MISSING = "JOURNAL_MISSING"
    JOURNAL_UNREADABLE = "JOURNAL_UNREADABLE"
    JOURNAL_TOO_LARGE = "JOURNAL_TOO_LARGE"
    JOURNAL_MALFORMED = "JOURNAL_MALFORMED"
    JOURNAL_FOREIGN_PACK = "JOURNAL_FOREIGN_PACK"
    JOURNAL_FOREIGN_TARGET = "JOURNAL_FOREIGN_TARGET"
    JOURNAL_MANIFEST_MISMATCH = "JOURNAL_MANIFEST_MISMATCH"
    TREE_TOO_LARGE = "TREE_TOO_LARGE"
    PLAN_OUTSIDE_ROOT = "PLAN_OUTSIDE_ROOT"
    IO_ERROR = "IO_ERROR"


class Outcome(str, Enum):
    """What a run actually did. ``REFUSED`` always pairs with ``ok=False``."""

    INSTALLED = "INSTALLED"
    RESUMED = "RESUMED"
    RECOVERED = "RECOVERED"
    ALREADY_INSTALLED = "ALREADY_INSTALLED"
    ROLLED_BACK = "ROLLED_BACK"
    STAGING_DISCARDED = "STAGING_DISCARDED"
    NOTHING_TO_DO = "NOTHING_TO_DO"
    REFUSED = "REFUSED"


class ProvenanceDecision(str, Enum):
    """The caller's authenticated verdict about where a pack came from.

    The loader enforces policy over the ``trust`` a manifest *declares*. Only
    the caller can authenticate that declaration, so the installer requires
    this value and never infers it.
    """

    FIRST_PARTY = "first-party"
    THIRD_PARTY = "third-party"
    UNVERIFIED = "unverified"


class JournalState(str, Enum):
    """Lifecycle of one journal."""

    STAGING = "staging"
    COMMIT = "commit"
    COMMITTED = "committed"
    REMOVING = "removing"
    REMOVED = "removed"


class _Refusal(Exception):
    """Internal control flow: a bounded refusal, never a bare exception."""

    def __init__(
        self,
        failure: InstallFailure,
        message: str,
        reason: Optional[RefusalReason] = None,
    ) -> None:
        super().__init__(message)
        self.failure = failure
        self.message = _sentence(message)
        self.reason = reason


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InstallRequest:
    """Declared inputs. Nothing is read from anywhere else.

    ``manifest_bytes`` is the exact manifest document; ``pack_root`` holds the
    declared files; ``install_root`` is the directory the pack becomes. The
    staging and journal locations default to siblings of ``install_root`` and
    may be overridden only with absolute, clean paths.
    """

    manifest_bytes: Union[bytes, str]
    pack_root: str
    install_root: str
    host_api_max: int
    provenance: ProvenanceDecision
    staging_root: Optional[str] = None
    journal_path: Optional[str] = None


@dataclass(frozen=True)
class InstallResult:
    """Outcome of one installer call. ``ok`` never means "probably"."""

    ok: bool
    outcome: Outcome
    message: str
    failure: Optional[InstallFailure] = None
    reason: Optional[RefusalReason] = None
    pack_id: str = ""
    version: str = ""
    applied: Tuple[str, ...] = ()
    kept: Tuple[str, ...] = ()
    journal_path: str = ""
    mode_enforced: bool = True


@dataclass(frozen=True)
class Journal:
    """The bounded, atomic record of one install attempt.

    ``tree_digest`` is the canonical digest of the tree the ``COMMIT`` record
    describes. It is set before the rename and retained afterwards, so a run
    that finds a published or staged tree can decide "is this the tree the
    record is about" from bytes instead of from ordering assumptions.
    """

    pack_id: str
    version: str
    install_root: str
    staging_root: str
    pack_root: str
    journal_path: str
    state: JournalState
    seq: int
    mode_enforced: bool
    applied: Tuple[str, ...]
    pending: Optional[str]
    pending_kind: Optional[str]
    tree_digest: Optional[str]
    manifest: Manifest

    @property
    def applied_files(self) -> Tuple[str, ...]:
        """Files to invert, including the one a crash left pending."""

        paths = list(self.applied)
        if self.pending is not None and self.pending_kind == "file":
            if self.pending not in paths:
                paths.append(self.pending)
        return tuple(paths)


@dataclass(frozen=True)
class RecoveryReport:
    """What ``recover`` found and what it did, bounded and printable."""

    ok: bool
    outcome: Outcome
    message: str
    journal_path: str
    state_found: Optional[JournalState] = None
    failure: Optional[InstallFailure] = None
    reason: Optional[RefusalReason] = None
    pack_id: str = ""
    version: str = ""
    install_root: str = ""
    applied: Tuple[str, ...] = ()
    kept: Tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Bounded primitives
# ---------------------------------------------------------------------------


def _sentence(message: str) -> str:
    text = "".join(ch if ch.isprintable() else " " for ch in str(message))
    text = " ".join(text.split())
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[: MAX_MESSAGE_CHARS - 3].rstrip() + "..."
    return text


def _os_refusal(exc: OSError, path: str) -> _Refusal:
    """Map an OS error to a closed-set refusal without leaking its message."""

    winerror = getattr(exc, "winerror", None)
    if exc.errno in (errno.EACCES, errno.EPERM) or winerror == 5:
        return _Refusal(
            InstallFailure.TARGET_NOT_WRITABLE,
            "permission denied at %s" % path,
        )
    if exc.errno in (errno.ELOOP,) or winerror == 4390:
        return _Refusal(
            InstallFailure.SYMLINK_REFUSED,
            "path is a symlink and is refused: %s" % path,
        )
    return _Refusal(
        InstallFailure.IO_ERROR,
        "filesystem error %s at %s" % (errno.errorcode.get(exc.errno or 0, "?"), path),
    )


def _declared_root(value: Any, label: str) -> str:
    """Validate one declared absolute root without re-deciding loader policy."""

    if not isinstance(value, str) or not value or len(value) > _MAX_ROOT_CHARS:
        raise _Refusal(
            InstallFailure.REQUEST_INVALID,
            "%s must be a non-empty absolute path" % label,
        )
    if any(not ch.isprintable() for ch in value):
        raise _Refusal(
            InstallFailure.REQUEST_INVALID,
            "%s contains a non-printable character" % label,
        )
    text = value.replace("\\", "/")
    if text.startswith("//"):
        raise _Refusal(
            InstallFailure.REQUEST_INVALID,
            "%s may not be a UNC path" % label,
        )
    if not (text == "/" or text.startswith("/") or _DRIVE_ROOT.match(text)
            or re.match(r"[A-Za-z]:/", text)):
        raise _Refusal(
            InstallFailure.REQUEST_INVALID,
            "%s must be absolute" % label,
        )
    if len(text) > 1 and text.endswith("/") and not _DRIVE_ROOT.fullmatch(text):
        text = text.rstrip("/")
    if text in ("", "/"):
        raise _Refusal(
            InstallFailure.TARGET_IS_ROOT,
            "%s must not be a filesystem root" % label,
        )
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts[1:]):
        raise _Refusal(
            InstallFailure.REQUEST_INVALID,
            "%s must be a clean path without dot segments" % label,
        )
    return text


def _parent_of(path: str) -> str:
    """Parent of an absolute clean path, keeping a drive root well formed."""

    head = path.rsplit("/", 1)[0]
    if not head:
        return "/"
    if re.fullmatch(r"[A-Za-z]:", head):
        return head + "/"
    return head


def _child(root: str, relative: str) -> str:
    return root + "/" + relative if not root.endswith("/") else root + relative


def _relative_under(root: str, path: str) -> str:
    prefix = root if root.endswith("/") else root + "/"
    if not path.startswith(prefix) or len(path) <= len(prefix):
        raise _Refusal(
            InstallFailure.PLAN_OUTSIDE_ROOT,
            "loader operation is outside the declared root",
        )
    return path[len(prefix):]


def _contained_relative(value: Any) -> bool:
    """Shape check for our own journal entries (loader decides the rest)."""

    if not isinstance(value, str) or not value or len(value) > 240:
        return False
    if "\\" in value or ":" in value or value.startswith("/") or value.endswith("/"):
        return False
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return all("!" <= ch <= "~" for ch in value)


def _iter_ancestors(text: str) -> List[str]:
    parts = text.split("/")
    ancestors: List[str] = []
    accumulated = parts[0]
    for part in parts[1:-1]:
        accumulated = accumulated + "/" + part if accumulated else "/" + part
        ancestors.append(accumulated)
    return ancestors


def _lstat(path: str) -> Optional[os.stat_result]:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None
    except NotADirectoryError:
        return None
    except OSError as exc:
        raise _os_refusal(exc, path)


def _ensure_parent_chain(path: str, label: str) -> None:
    """Create missing ancestors of a declared path, refusing every symlink."""

    for ancestor in _iter_ancestors(path):
        st = _lstat(ancestor)
        if st is None:
            try:
                os.mkdir(ancestor, 0o755)
            except OSError as exc:
                raise _os_refusal(exc, ancestor)
            continue
        if stat.S_ISLNK(st.st_mode):
            raise _Refusal(
                InstallFailure.SYMLINK_REFUSED,
                "%s crosses symlink %s" % (label, ancestor),
            )
        if not stat.S_ISDIR(st.st_mode):
            raise _Refusal(
                InstallFailure.TARGET_NOT_DIRECTORY,
                "%s crosses non-directory %s" % (label, ancestor),
            )


def _make_directory(path: str, mode: int) -> None:
    st = _lstat(path)
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            raise _Refusal(
                InstallFailure.SYMLINK_REFUSED,
                "refusing symlinked directory %s" % path,
            )
        if not stat.S_ISDIR(st.st_mode):
            raise _Refusal(
                InstallFailure.TARGET_NOT_DIRECTORY,
                "%s is not a directory" % path,
            )
        return
    try:
        os.mkdir(path, mode)
    except FileExistsError:
        return
    except OSError as exc:
        raise _os_refusal(exc, path)


def _open_read(path: str) -> int:
    return os.open(path, os.O_RDONLY | _O_BINARY)


def _open_write(path: str, *, create: bool) -> int:
    flags = os.O_WRONLY | os.O_CREAT
    flags |= os.O_EXCL if create else os.O_TRUNC
    return os.open(path, flags | _O_BINARY, 0o600)


def _replace_path(source: str, destination: str) -> None:
    os.replace(source, destination)


def _rename_path(source: str, destination: str) -> None:
    os.rename(source, destination)


def _device_of(path: str) -> int:
    st = _lstat(path)
    if st is None:
        raise _Refusal(
            InstallFailure.IO_ERROR,
            "cannot observe device of missing path %s" % path,
        )
    return st.st_dev


def _fsync_directory(path: str, *, strict: bool = False) -> None:
    """Flush a directory entry; a no-op where the host has no directory handle.

    ``strict`` makes a POSIX host treat an unflushable directory as an error,
    because the durability claim in :func:`_record_publish` depends on it. On
    Windows there is no portable directory handle, so the step stays a
    documented no-op there even when strict.
    """

    if os.name == "nt":
        return
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError as exc:
        if strict:
            raise _os_refusal(exc, path)
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        if strict:
            raise _os_refusal(exc, path)
    finally:
        os.close(fd)


def _fsync_file(path: str) -> None:
    """Flush an already written file by name; a failure refuses the publish.

    Opened for writing because Windows cannot flush a read-only handle.
    """

    try:
        fd = os.open(path, os.O_WRONLY | _O_BINARY)
    except OSError as exc:
        raise _os_refusal(exc, path)
    try:
        os.fsync(fd)
    except OSError as exc:
        raise _os_refusal(exc, path)
    finally:
        os.close(fd)


def _write_all(fd: int, data: bytes, path: str) -> None:
    written = 0
    while written < len(data):
        try:
            written += os.write(fd, data[written:])
        except OSError as exc:
            raise _os_refusal(exc, path)


def _read_bounded(path: str, limit: int) -> Optional[bytes]:
    """Read at most ``limit`` bytes plus one, refusing a symlinked file."""

    st = _lstat(path)
    if st is None:
        return None
    if stat.S_ISLNK(st.st_mode):
        raise _Refusal(
            InstallFailure.SYMLINK_REFUSED,
            "refusing to follow symlink %s" % path,
        )
    if not stat.S_ISREG(st.st_mode):
        raise _Refusal(
            InstallFailure.IO_ERROR,
            "%s is not a regular file" % path,
        )
    try:
        fd = os.open(
            path,
            os.O_RDONLY | _O_BINARY | getattr(os, "O_NOFOLLOW", 0),
        )
    except OSError as exc:
        raise _os_refusal(exc, path)
    chunks: List[bytes] = []
    total = 0
    try:
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino) != (st.st_dev, st.st_ino):
            raise _Refusal(
                InstallFailure.IO_ERROR,
                "%s was replaced while it was opened" % path,
            )
        while total <= limit:
            try:
                chunk = os.read(fd, min(_CHUNK, limit + 1 - total))
            except OSError as exc:
                raise _os_refusal(exc, path)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if len(data) > limit:
        raise _Refusal(
            InstallFailure.JOURNAL_TOO_LARGE,
            "%s exceeds %d bytes" % (path, limit),
        )
    return data


def _digest_file(path: str, limit: int = MAX_FILE_BYTES) -> Tuple[str, int]:
    """Hash one regular file with a hard size cap; never follow a symlink."""

    st = _lstat(path)
    if st is None:
        raise _Refusal(InstallFailure.IO_ERROR, "missing file %s" % path)
    if stat.S_ISLNK(st.st_mode):
        raise _Refusal(
            InstallFailure.SYMLINK_REFUSED,
            "refusing to read symlink %s" % path,
        )
    if not stat.S_ISREG(st.st_mode):
        raise _Refusal(
            InstallFailure.IO_ERROR,
            "%s is not a regular file" % path,
        )
    if st.st_size > limit:
        raise _Refusal(
            InstallFailure.TREE_TOO_LARGE,
            "%s exceeds %d bytes" % (path, limit),
        )
    try:
        fd = _open_read(path)
    except OSError as exc:
        raise _os_refusal(exc, path)
    digest = hashlib.sha256()
    size = 0
    try:
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino) != (st.st_dev, st.st_ino):
            raise _Refusal(
                InstallFailure.PACK_CHANGED_DURING_INSTALL,
                "file was replaced while it was opened: %s" % path,
            )
        while True:
            try:
                chunk = os.read(fd, _CHUNK)
            except OSError as exc:
                raise _os_refusal(exc, path)
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                raise _Refusal(
                    InstallFailure.TREE_TOO_LARGE,
                    "%s grew past %d bytes" % (path, limit),
                )
            digest.update(chunk)
    finally:
        os.close(fd)
    return digest.hexdigest(), size


def _walk(root: str, *, limit: int = MAX_STAGED_ENTRIES) -> List[EntryFact]:
    """Bounded, symlink-refusing inventory of a tree rooted at ``root``."""

    st = _lstat(root)
    if st is None:
        raise _Refusal(InstallFailure.IO_ERROR, "missing root %s" % root)
    if stat.S_ISLNK(st.st_mode):
        raise _Refusal(
            InstallFailure.SYMLINK_REFUSED,
            "refusing symlinked root %s" % root,
        )
    if not stat.S_ISDIR(st.st_mode):
        raise _Refusal(
            InstallFailure.TARGET_NOT_DIRECTORY,
            "%s is not a directory" % root,
        )
    entries: List[EntryFact] = []
    stack: List[Tuple[str, int]] = [("", 0)]
    while stack:
        relative, depth = stack.pop()
        if depth > MAX_TREE_DEPTH:
            raise _Refusal(
                InstallFailure.TREE_TOO_LARGE,
                "tree at %s is deeper than %d levels" % (root, MAX_TREE_DEPTH),
            )
        directory = _child(root, relative) if relative else root
        try:
            with os.scandir(directory) as iterator:
                names = sorted(item.name for item in iterator)
        except OSError as exc:
            raise _os_refusal(exc, directory)
        for name in names:
            if not name or name in (".", ".."):
                continue
            entry_relative = name if not relative else relative + "/" + name
            if len(entry_relative) > 240:
                raise _Refusal(
                    InstallFailure.TREE_TOO_LARGE,
                    "tree path exceeds 240 characters under %s" % root,
                )
            entry_path = _child(root, entry_relative)
            entry_stat = _lstat(entry_path)
            if entry_stat is None:
                continue
            if stat.S_ISLNK(entry_stat.st_mode):
                entries.append(EntryFact(
                    path=entry_relative,
                    kind=EntryKind.SYMLINK,
                    mode=entry_stat.st_mode & 0o7777,
                ))
            elif stat.S_ISDIR(entry_stat.st_mode):
                entries.append(EntryFact(
                    path=entry_relative,
                    kind=EntryKind.DIRECTORY,
                    mode=entry_stat.st_mode & 0o7777,
                ))
                stack.append((entry_relative, depth + 1))
            elif stat.S_ISREG(entry_stat.st_mode):
                digest, size = _digest_file(entry_path)
                entries.append(EntryFact(
                    path=entry_relative,
                    kind=EntryKind.FILE,
                    size=size,
                    sha256=digest,
                    mode=entry_stat.st_mode & 0o7777,
                ))
            else:
                entries.append(EntryFact(
                    path=entry_relative,
                    kind=EntryKind.OTHER,
                    mode=entry_stat.st_mode & 0o7777,
                ))
            if len(entries) > limit:
                raise _Refusal(
                    InstallFailure.TREE_TOO_LARGE,
                    "tree at %s exceeds %d entries" % (root, limit),
                )
    entries.sort(key=lambda fact: fact.path)
    return entries


def _tree_facts(
    root: str,
    manifest: Manifest,
    *,
    mode_enforced: bool,
) -> List[EntryFact]:
    """Observed entries, with readable modes where the host can express them.

    On a host that cannot represent POSIX permission bits (Windows keeps only
    a read-only flag) the manifest's declared mode is reported for its own
    files. That substitution cannot hide a permission change on such a host
    because permission bits do not exist there; ``mode_enforced`` records it.
    """

    if mode_enforced:
        return _walk(root)
    declared = {item.path: item.mode for item in manifest.files}
    facts: List[EntryFact] = []
    for fact in _walk(root):
        if fact.kind is EntryKind.FILE and fact.path in declared:
            facts.append(replace(fact, mode=declared[fact.path]))
        else:
            facts.append(fact)
    return facts


def _published_paths(manifest: Manifest) -> frozenset:
    """Every path the publish creates: manifest files and their ancestors."""

    owned = set()
    for item in manifest.files:
        owned.add(item.path)
        parts = item.path.split("/")
        for index in range(1, len(parts)):
            owned.add("/".join(parts[:index]))
    return frozenset(owned)


def _tree_digest(facts: Sequence[EntryFact], manifest: Manifest) -> str:
    """Canonical digest of the tree the manifest publishes.

    One NUL-delimited line per entry, sorted by path: path, kind, permission
    bits, size and content digest. A directory the manifest does not own is
    excluded because the loader tolerates one (it may hold foreign files), but
    every *file* is included: an unowned file was refused by verification and
    must keep changing the digest, so a tree with one can never match a record
    that was taken before it appeared.
    """

    owned = _published_paths(manifest)
    digest = hashlib.sha256()
    for fact in sorted(facts, key=lambda item: item.path):
        if fact.kind is EntryKind.DIRECTORY and fact.path not in owned:
            continue
        digest.update(
            ("%s\0%s\0%04o\0%d\0%s\n" % (
                fact.path,
                fact.kind.value,
                (fact.mode or 0) & 0o7777,
                fact.size or 0,
                fact.sha256 or "",
            )).encode("utf-8")
        )
    return digest.hexdigest()


def _observed_digest(root: str, manifest: Manifest, *, mode_enforced: bool) -> str:
    """Digest one tree exactly the way the publish record will name it."""

    return _tree_digest(
        _tree_facts(root, manifest, mode_enforced=mode_enforced), manifest
    )


def _probe_modes(directory: str, name: str) -> bool:
    """Ask the host whether an explicit 0o600 survives as 0o600."""

    probe = _child(directory, name)
    st = _lstat(probe)
    if st is not None:
        raise _Refusal(
            InstallFailure.STAGING_UNAVAILABLE,
            "mode probe path is already taken: %s" % probe,
        )
    try:
        fd = _open_write(probe, create=True)
    except OSError as exc:
        raise _os_refusal(exc, probe)
    try:
        _write_all(fd, b"probe\n", probe)
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        os.chmod(probe, 0o600)
        return (os.lstat(probe).st_mode & 0o777) == 0o600
    except OSError:
        return False
    finally:
        try:
            os.unlink(probe)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Journal
# ---------------------------------------------------------------------------


def _manifest_document(manifest: Manifest) -> Dict[str, Any]:
    return {
        "id": manifest.pack_id,
        "version": manifest.version,
        "api_minimum": manifest.api_minimum,
        "trust": manifest.trust,
        "files": [
            {
                "path": item.path,
                "sha256": item.sha256,
                "mode": "0%03o" % item.mode,
            }
            for item in manifest.files
        ],
    }


def _journal_document(journal: Journal) -> Dict[str, Any]:
    return {
        "journal_version": JOURNAL_VERSION,
        "pack_id": journal.pack_id,
        "version": journal.version,
        "install_root": journal.install_root,
        "staging_root": journal.staging_root,
        "pack_root": journal.pack_root,
        "journal_path": journal.journal_path,
        "state": journal.state.value,
        "seq": journal.seq,
        "mode_enforced": journal.mode_enforced,
        "applied": list(journal.applied),
        "pending": journal.pending,
        "pending_kind": journal.pending_kind,
        "tree_digest": journal.tree_digest,
        "manifest": _manifest_document(journal.manifest),
    }


def _journal_bytes(journal: Journal) -> bytes:
    """Canonical encoding: same state always serialises to the same bytes."""

    text = json.dumps(
        _journal_document(journal),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    data = text.encode("utf-8") + b"\n"
    if len(data) > MAX_JOURNAL_BYTES:
        raise _Refusal(
            InstallFailure.JOURNAL_TOO_LARGE,
            "journal would exceed %d bytes" % MAX_JOURNAL_BYTES,
        )
    return data


def _write_journal(path: str, journal: Journal) -> None:
    """Write the whole journal, atomically, before the next mutation."""

    data = _journal_bytes(journal)
    temporary = path + ".tmp"
    st = _lstat(path)
    if st is not None and stat.S_ISLNK(st.st_mode):
        raise _Refusal(
            InstallFailure.SYMLINK_REFUSED,
            "refusing to write through symlink %s" % path,
        )
    try:
        fd = _open_write(temporary, create=False)
    except OSError as exc:
        raise _os_refusal(exc, temporary)
    try:
        _write_all(fd, data, temporary)
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        raise
    os.close(fd)
    _replace_path(temporary, path)
    _fsync_directory(_parent_of(path))


def _record_publish(journal_path: str, journal: Journal, staging_root: str) -> None:
    """Make the publish record durable *before* the tree can become visible.

    The record names the exact tree the next rename publishes. The order is
    the guarantee: journal bytes, journal file fsync, journal directory fsync,
    staging directory fsync, and only then (in the caller) the rename. A crash
    after any of these leaves a record whose digest resolves the next run.
    """

    _write_journal(journal_path, journal)
    _fsync_file(journal_path)
    _fsync_directory(_parent_of(journal_path), strict=True)
    _fsync_directory(_parent_of(staging_root), strict=True)


def _read_journal(path: str) -> Optional[Journal]:
    """Read and validate a journal, bounded and without following symlinks."""

    st = _lstat(path)
    if st is None:
        return None
    if st.st_size > MAX_JOURNAL_BYTES:
        raise _Refusal(
            InstallFailure.JOURNAL_TOO_LARGE,
            "journal at %s exceeds %d bytes" % (path, MAX_JOURNAL_BYTES),
        )
    raw = _read_bounded(path, MAX_JOURNAL_BYTES)
    if raw is None:
        return None
    return _parse_journal(raw, path)


def read_journal(path: str) -> Optional[Journal]:
    """Public, read-only view of one journal; ``None`` when it does not exist."""

    return _read_journal(path)


def _parse_journal(raw: bytes, path: str) -> Journal:
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s is not valid JSON" % path,
        )
    if not isinstance(document, dict) or set(document) != _JOURNAL_KEYS:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has an unexpected shape" % path,
        )
    if document["journal_version"] != JOURNAL_VERSION:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has an unknown version" % path,
        )
    if not isinstance(document["pack_id"], str) or not isinstance(
        document["version"], str
    ):
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has a non-string identity" % path,
        )
    try:
        state = JournalState(document["state"])
    except (TypeError, ValueError):
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has an unknown state" % path,
        )
    seq = document["seq"]
    if type(seq) is not int or not 0 <= seq <= 10_000_000:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has an invalid sequence" % path,
        )
    if type(document["mode_enforced"]) is not bool:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has an invalid mode flag" % path,
        )
    applied = document["applied"]
    if not isinstance(applied, list) or len(applied) > MAX_FILES:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has an invalid applied list" % path,
        )
    if any(not _contained_relative(item) for item in applied):
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s records an uncontained applied path" % path,
        )
    if len(set(applied)) != len(applied):
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s repeats an applied path" % path,
        )
    pending = document["pending"]
    pending_kind = document["pending_kind"]
    if pending is not None:
        if not _contained_relative(pending):
            raise _Refusal(
                InstallFailure.JOURNAL_MALFORMED,
                "journal at %s records an uncontained pending path" % path,
            )
        if pending_kind not in ("file", "directory"):
            raise _Refusal(
                InstallFailure.JOURNAL_MALFORMED,
                "journal at %s records an unknown pending kind" % path,
            )
    elif pending_kind is not None:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s records a pending kind without a path" % path,
        )

    tree_digest = document["tree_digest"]
    if tree_digest is not None:
        if not isinstance(tree_digest, str) or not _HEX64.fullmatch(tree_digest):
            raise _Refusal(
                InstallFailure.JOURNAL_MALFORMED,
                "journal at %s has an invalid tree digest" % path,
            )
    if state in (JournalState.COMMIT, JournalState.COMMITTED) and tree_digest is None:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s records a publish without a tree digest" % path,
        )

    manifest_document = document["manifest"]
    if not isinstance(manifest_document, dict):
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has no manifest document" % path,
        )
    parsed = parse_manifest(json.dumps(manifest_document))
    if not parsed.ok or parsed.manifest is None:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s embeds a manifest the loader refuses" % path,
            parsed.reason,
        )
    manifest = parsed.manifest
    if (manifest.pack_id != document["pack_id"]
            or manifest.version != document["version"]):
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s disagrees with its own manifest" % path,
        )

    install_root = _journal_root(document["install_root"], path)
    staging_root = _journal_root(document["staging_root"], path)
    pack_root = _journal_root(document["pack_root"], path)
    journal_path = _journal_root(document["journal_path"], path)
    if journal_path != path.replace("\\", "/"):
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s claims to live somewhere else" % path,
        )
    return Journal(
        pack_id=document["pack_id"],
        version=document["version"],
        install_root=install_root,
        staging_root=staging_root,
        pack_root=pack_root,
        journal_path=journal_path,
        state=state,
        seq=seq,
        mode_enforced=document["mode_enforced"],
        applied=tuple(applied),
        pending=pending,
        pending_kind=pending_kind,
        tree_digest=tree_digest,
        manifest=manifest,
    )


def _journal_root(value: Any, path: str) -> str:
    try:
        return _declared_root(value, "journal root")
    except _Refusal:
        raise _Refusal(
            InstallFailure.JOURNAL_MALFORMED,
            "journal at %s has an invalid root" % path,
        )


def _advance(journal: Journal, **changes: Any) -> Journal:
    return replace(journal, seq=journal.seq + 1, **changes)


# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------


def install(request: InstallRequest) -> InstallResult:
    """Stage, verify, journal and publish a pack in one atomic rename."""

    try:
        return _install(request)
    except _Refusal as refusal:
        return _refused(refusal, request)
    except OSError as exc:
        return _refused(_os_refusal(exc, request.install_root), request)


def rollback(request: InstallRequest) -> InstallResult:
    """Invert the journal through the loader's rollback decisions."""

    try:
        return _rollback(request)
    except _Refusal as refusal:
        return _refused(refusal, request)
    except OSError as exc:
        return _refused(_os_refusal(exc, request.install_root), request)


def _refused(refusal: _Refusal, request: InstallRequest) -> InstallResult:
    return InstallResult(
        ok=False,
        outcome=Outcome.REFUSED,
        message=refusal.message,
        failure=refusal.failure,
        reason=refusal.reason,
        journal_path=_journal_hint(request),
    )


def _journal_hint(request: InstallRequest) -> str:
    if not isinstance(request, InstallRequest):
        return ""
    if isinstance(request.journal_path, str) and request.journal_path:
        return request.journal_path
    try:
        return _declared_root(request.install_root, "install root") + _JOURNAL_SUFFIX
    except _Refusal:
        return ""


def _request_manifest_bytes(request: Any) -> bytes:
    if not isinstance(request, InstallRequest):
        raise _Refusal(
            InstallFailure.REQUEST_INVALID,
            "install needs an InstallRequest",
        )
    raw = request.manifest_bytes
    if isinstance(raw, str):
        try:
            data = raw.encode("utf-8")
        except UnicodeEncodeError:
            raise _Refusal(
                InstallFailure.REQUEST_INVALID,
                "manifest text is not encodable as UTF-8",
            )
    elif isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
    else:
        raise _Refusal(
            InstallFailure.REQUEST_INVALID,
            "manifest must be bytes or text",
        )
    if len(data) > MAX_MANIFEST_BYTES:
        raise _Refusal(
            InstallFailure.LOADER_REFUSED,
            "manifest exceeds %d bytes" % MAX_MANIFEST_BYTES,
            RefusalReason.MANIFEST_TOO_LARGE,
        )
    return data


def _check_provenance(
    decision: Any,
    manifest: Manifest,
) -> ProvenanceDecision:
    if not isinstance(decision, ProvenanceDecision):
        raise _Refusal(
            InstallFailure.PROVENANCE_INVALID,
            "provenance must be a ProvenanceDecision",
        )
    first_party = decision is ProvenanceDecision.FIRST_PARTY
    executable_qml = any(
        item.path.lower().endswith(".qml") and item.mode & 0o111
        for item in manifest.files
    )
    if executable_qml and not first_party:
        raise _Refusal(
            InstallFailure.EXECUTABLE_QML_UNVERIFIED,
            "pack ships executable QML but provenance is %s" % decision.value,
        )
    if manifest.is_first_party and not first_party:
        raise _Refusal(
            InstallFailure.PROVENANCE_CONTRADICTS_DECLARATION,
            "manifest claims first-party but provenance is %s" % decision.value,
        )
    return decision


def _layout(
    request: InstallRequest,
) -> Tuple[str, str, str, str]:
    pack_root = _declared_root(request.pack_root, "pack root")
    install_root = _declared_root(request.install_root, "install root")
    staging_root = _declared_root(
        request.staging_root if request.staging_root is not None
        else install_root + _STAGING_SUFFIX,
        "staging root",
    )
    journal_path = _declared_root(
        request.journal_path if request.journal_path is not None
        else install_root + _JOURNAL_SUFFIX,
        "journal path",
    )
    for label, candidate in (
        ("staging root", staging_root),
        ("journal path", journal_path),
    ):
        if candidate == install_root or candidate.startswith(install_root + "/"):
            raise _Refusal(
                InstallFailure.REQUEST_INVALID,
                "%s must not be inside the install root" % label,
            )
        if candidate == pack_root or candidate.startswith(pack_root + "/"):
            raise _Refusal(
                InstallFailure.REQUEST_INVALID,
                "%s must not be inside the pack root" % label,
            )
    if staging_root == journal_path:
        raise _Refusal(
            InstallFailure.REQUEST_INVALID,
            "staging root and journal path must differ",
        )
    return pack_root, install_root, staging_root, journal_path


def _require_same_pack(
    journal: Journal,
    manifest: Manifest,
    install_root: str,
) -> None:
    if journal.pack_id != manifest.pack_id or journal.version != manifest.version:
        raise _Refusal(
            InstallFailure.JOURNAL_FOREIGN_PACK,
            "journal belongs to %s %s, not %s %s"
            % (journal.pack_id, journal.version, manifest.pack_id, manifest.version),
        )
    if journal.install_root != install_root:
        raise _Refusal(
            InstallFailure.JOURNAL_FOREIGN_TARGET,
            "journal belongs to install root %s" % journal.install_root,
        )
    if journal.manifest != manifest:
        raise _Refusal(
            InstallFailure.JOURNAL_MANIFEST_MISMATCH,
            "journal was written against a different manifest",
        )


def _install(request: InstallRequest) -> InstallResult:
    manifest_bytes = _request_manifest_bytes(request)
    parsed = parse_manifest(manifest_bytes)
    if not parsed.ok or parsed.manifest is None:
        raise _Refusal(
            InstallFailure.LOADER_REFUSED, parsed.message, parsed.reason
        )
    manifest = parsed.manifest
    _check_provenance(request.provenance, manifest)

    pack_root, install_root, staging_root, journal_path = _layout(request)
    pack_stat = _lstat(pack_root)
    if pack_stat is None:
        raise _Refusal(
            InstallFailure.IO_ERROR, "pack root %s does not exist" % pack_root
        )
    if stat.S_ISLNK(pack_stat.st_mode):
        raise _Refusal(
            InstallFailure.SYMLINK_REFUSED, "pack root is a symlink"
        )
    if not stat.S_ISDIR(pack_stat.st_mode):
        raise _Refusal(
            InstallFailure.TARGET_NOT_DIRECTORY, "pack root is not a directory"
        )

    existing = _read_journal(journal_path)
    if existing is not None:
        _require_same_pack(existing, manifest, install_root)
        settled = _settle(existing, request, manifest)
        if settled is not None:
            return settled
        # ``_settle`` discarded the earlier attempt; install from scratch.

    if _lstat(install_root) is not None:
        raise _Refusal(
            InstallFailure.TARGET_EXISTS,
            "install root already exists: %s" % install_root,
        )

    pack_facts = _walk(pack_root)
    prepared = prepare(
        manifest_bytes,
        host_api_max=request.host_api_max,
        pack_root=pack_root,
        install_root=install_root,
        pack_entries=pack_facts,
    )
    if not prepared.ok or prepared.prepared is None:
        raise _Refusal(
            InstallFailure.LOADER_REFUSED, prepared.message, prepared.reason
        )

    _ensure_parent_chain(install_root, "install root")
    _ensure_parent_chain(staging_root, "staging root")
    _ensure_parent_chain(journal_path, "journal path")
    if _lstat(staging_root) is not None:
        raise _Refusal(
            InstallFailure.STAGING_UNAVAILABLE,
            "staging root already exists without a journal: %s" % staging_root,
        )
    _require_same_filesystem(staging_root, install_root)

    mode_enforced = _probe_modes(
        _parent_of(staging_root),
        staging_root.rsplit("/", 1)[-1] + ".mode-probe",
    )
    journal = Journal(
        pack_id=manifest.pack_id,
        version=manifest.version,
        install_root=install_root,
        staging_root=staging_root,
        pack_root=pack_root,
        journal_path=journal_path,
        state=JournalState.STAGING,
        seq=1,
        mode_enforced=mode_enforced,
        applied=(),
        pending=None,
        pending_kind=None,
        tree_digest=None,
        manifest=manifest,
    )
    _write_journal(journal_path, journal)
    _make_directory(staging_root, 0o700)

    plan = plan_apply(prepared.prepared)
    if not plan.ok:
        _abandon(journal, manifest)
        raise _Refusal(
            InstallFailure.LOADER_REFUSED, plan.message, plan.reason
        )

    try:
        journal = _stage(journal, prepared.prepared, plan.operations)
    except (KeyboardInterrupt, SystemExit):
        # The process is going down: leave the journal and the staging tree
        # exactly as they are so the next run can resume or discard them.
        raise
    except BaseException:
        _abandon(journal, manifest)
        raise

    staged = PreparedPack(
        manifest=manifest,
        pack_root=pack_root,
        install_root=staging_root,
        host_api_max=request.host_api_max,
    )
    staged_facts = _tree_facts(staging_root, manifest, mode_enforced=mode_enforced)
    staged_plan = verify(staged, installed_entries=staged_facts)
    if not staged_plan.ok:
        _abandon(journal, manifest)
        raise _Refusal(
            InstallFailure.STAGED_VERIFY_FAILED,
            staged_plan.message,
            staged_plan.reason,
        )

    # Journal the outcome and the exact tree the next rename publishes, and
    # make that record durable, *before* the tree can become visible. This is
    # the record a crash-after-rename run resolves against.
    tree_digest = _tree_digest(staged_facts, manifest)
    journal = _advance(
        journal,
        state=JournalState.COMMIT,
        pending=None,
        pending_kind=None,
        tree_digest=tree_digest,
    )
    _record_publish(journal_path, journal, staging_root)

    # Verify once more immediately before the rename so the window between
    # "the bytes were checked" and "the tree is visible" is one syscall wide,
    # and prove the staged tree is still the tree the record names.
    confirm_facts = _tree_facts(staging_root, manifest, mode_enforced=mode_enforced)
    if _tree_digest(confirm_facts, manifest) != tree_digest:
        _abandon(journal, manifest)
        raise _Refusal(
            InstallFailure.TREE_CHANGED_BEFORE_PUBLISH,
            "the verified tree changed after the journal recorded it",
        )
    confirm = verify(staged, installed_entries=confirm_facts)
    if not confirm.ok:
        _abandon(journal, manifest)
        raise _Refusal(
            InstallFailure.STAGED_VERIFY_FAILED,
            confirm.message,
            confirm.reason,
        )
    try:
        _rename_path(staging_root, install_root)
    except OSError as exc:
        cross_device = _is_cross_device(exc)
        _abandon(journal, manifest)
        if cross_device:
            raise _Refusal(
                InstallFailure.RENAME_CROSS_FILESYSTEM,
                "staging and install root are on different filesystems",
            )
        raise _Refusal(
            InstallFailure.RENAME_FAILED, "atomic publish failed"
        )

    journal = _advance(journal, state=JournalState.COMMITTED)
    _write_journal(journal_path, journal)

    installed = verify(
        prepared.prepared,
        installed_entries=_tree_facts(
            install_root, manifest, mode_enforced=mode_enforced
        ),
    )
    if not installed.ok:
        raise _Refusal(
            InstallFailure.POST_INSTALL_VERIFY_FAILED,
            installed.message,
            installed.reason,
        )
    return InstallResult(
        ok=True,
        outcome=Outcome.INSTALLED,
        message=_sentence(
            "installed %s %s (%d file(s))"
            % (manifest.pack_id, manifest.version, len(manifest.files))
        ),
        pack_id=manifest.pack_id,
        version=manifest.version,
        applied=journal.applied,
        journal_path=journal_path,
        mode_enforced=mode_enforced,
    )


def _is_cross_device(exc: OSError) -> bool:
    return exc.errno == errno.EXDEV or getattr(exc, "winerror", None) == 17


def _require_same_filesystem(staging_root: str, install_root: str) -> None:
    staging_parent = _parent_of(staging_root)
    install_parent = _parent_of(install_root)
    if _device_of(staging_parent) != _device_of(install_parent):
        raise _Refusal(
            InstallFailure.STAGING_FOREIGN_FILESYSTEM,
            "staging root is on a different filesystem than the install root",
        )


def _settle(
    journal: Journal,
    request: InstallRequest,
    manifest: Manifest,
) -> Optional[InstallResult]:
    """Finish or discard an earlier attempt; ``None`` means "start fresh"."""

    if journal.state is JournalState.REMOVED:
        return None
    if journal.state is JournalState.STAGING:
        _discard_staging(journal, manifest)
        _remove_journal(journal)
        return None
    if journal.state is JournalState.REMOVING:
        finished = _rollback(request)
        if not finished.ok:
            raise _Refusal(
                finished.failure or InstallFailure.IO_ERROR, finished.message
            )
        return None
    if journal.state in (JournalState.COMMIT, JournalState.COMMITTED):
        present = _lstat(journal.install_root) is not None
        staged_present = _lstat(journal.staging_root) is not None
        if not present and not staged_present:
            # Nothing was staged and nothing was published: the attempt left
            # only its journal. Drop it and start over.
            _remove_journal(journal)
            return None
        if present and staged_present:
            raise _Refusal(
                InstallFailure.PUBLISH_STATE_AMBIGUOUS,
                "both the install root and the staging root exist for %s"
                % journal.pack_id,
            )
        if not present:
            # The rename never ran: the verified tree is still staged. Publish
            # it only if it is still exactly the tree the record names.
            if _observed_digest(
                journal.staging_root,
                manifest,
                mode_enforced=journal.mode_enforced,
            ) != journal.tree_digest:
                raise _Refusal(
                    InstallFailure.TREE_CHANGED_BEFORE_PUBLISH,
                    "the staged tree is not the tree the journal recorded",
                )
            return _commit_staged(journal, manifest)
        # The rename ran. The recorded digest decides what happened next: it
        # is the whole difference between "our publish completed" and "someone
        # changed the tree inside the publish window".
        if _observed_digest(
            journal.install_root,
            manifest,
            mode_enforced=journal.mode_enforced,
        ) != journal.tree_digest:
            if journal.state is JournalState.COMMIT:
                raise _Refusal(
                    InstallFailure.TREE_CHANGED_BEFORE_PUBLISH,
                    "the published tree is not the tree the journal recorded",
                )
            raise _Refusal(
                InstallFailure.INSTALLED_TREE_MODIFIED,
                "installed tree no longer matches its journal",
            )
        if journal.state is JournalState.COMMIT:
            settled = _advance(journal, state=JournalState.COMMITTED)
            _write_journal(journal.journal_path, settled)
            journal = settled
            outcome = Outcome.RECOVERED
            message = "recovered %s %s from journal"
        else:
            outcome = Outcome.ALREADY_INSTALLED
            message = "%s %s is already installed and verifies"
        return InstallResult(
            ok=True,
            outcome=outcome,
            message=_sentence(message % (journal.pack_id, journal.version)),
            pack_id=journal.pack_id,
            version=journal.version,
            applied=journal.applied,
            journal_path=journal.journal_path,
            mode_enforced=journal.mode_enforced,
        )
    return None


def _prepared(
    journal: Journal,
    request: Optional[InstallRequest] = None,
) -> PreparedPack:
    """Prepared view for a *removal*: the host API gate only guards installs.

    A pack written for a newer API is still ours to remove, so the synthetic
    maximum keeps the loader's re-validation (paths, trust, modes) while not
    letting the version gate block a rollback. ``request`` is optional because
    ``recover`` has only the journal to go on.
    """

    requested = request.host_api_max if isinstance(request, InstallRequest) else 1
    return PreparedPack(
        manifest=journal.manifest,
        pack_root=journal.pack_root,
        install_root=journal.install_root,
        host_api_max=max(requested, journal.manifest.api_minimum),
    )


def _commit_staged(
    journal: Journal,
    manifest: Manifest,
) -> InstallResult:
    """Publish a ``COMMIT`` journal whose staging tree still matches it."""

    if _observed_digest(
        journal.staging_root, manifest, mode_enforced=journal.mode_enforced
    ) != journal.tree_digest:
        raise _Refusal(
            InstallFailure.TREE_CHANGED_BEFORE_PUBLISH,
            "the staged tree is not the tree the journal recorded",
        )
    _record_publish(journal.journal_path, journal, journal.staging_root)
    try:
        _rename_path(journal.staging_root, journal.install_root)
    except OSError as exc:
        if _is_cross_device(exc):
            _abandon(journal, manifest)
            raise _Refusal(
                InstallFailure.RENAME_CROSS_FILESYSTEM,
                "staging and install root are on different filesystems",
            )
        raise _Refusal(InstallFailure.RENAME_FAILED, "atomic publish failed")
    committed = _advance(journal, state=JournalState.COMMITTED)
    _write_journal(journal.journal_path, committed)
    return InstallResult(
        ok=True,
        outcome=Outcome.RESUMED,
        message=_sentence(
            "resumed %s %s from a verified staging tree"
            % (manifest.pack_id, manifest.version)
        ),
        pack_id=manifest.pack_id,
        version=manifest.version,
        applied=committed.applied,
        journal_path=journal.journal_path,
        mode_enforced=journal.mode_enforced,
    )


def _stage(
    journal: Journal,
    prepared: PreparedPack,
    operations: Sequence[Operation],
) -> Journal:
    """Execute the loader's apply plan inside the staging directory."""

    applied: List[str] = []
    staging_root = journal.staging_root
    journal_path = journal.journal_path
    for operation in operations:
        relative = _relative_under(prepared.install_root, operation.path)
        if operation.kind is OperationKind.CREATE_DIRECTORY:
            journal = _advance(journal, pending=relative, pending_kind="directory")
            _write_journal(journal_path, journal)
            _make_directory(_child(staging_root, relative), 0o700)
            journal = _advance(journal, pending=None, pending_kind=None)
            continue
        if operation.kind is not OperationKind.WRITE_FILE:
            raise _Refusal(
                InstallFailure.PLAN_OUTSIDE_ROOT,
                "loader produced an operation this installer does not run",
            )
        if (operation.source is None
                or operation.sha256 is None
                or operation.mode is None):
            raise _Refusal(
                InstallFailure.PLAN_OUTSIDE_ROOT,
                "write operation is missing its declared inputs",
            )
        journal = _advance(journal, pending=relative, pending_kind="file")
        _write_journal(journal_path, journal)
        _copy_to_staging(
            operation.source,
            _child(staging_root, relative),
            operation.sha256,
            operation.mode,
        )
        applied.append(relative)
        journal = _advance(
            journal,
            applied=tuple(applied),
            pending=None,
            pending_kind=None,
        )
    _write_journal(journal_path, journal)
    return journal


def _copy_to_staging(
    source: str,
    destination: str,
    expected_sha256: str,
    mode: int,
) -> None:
    """Copy one declared file, hashing what is written, then rename it in."""

    st = _lstat(source)
    if st is None:
        raise _Refusal(
            InstallFailure.LOADER_REFUSED,
            "declared pack file disappeared: %s" % source,
            RefusalReason.PACK_FILE_MISSING,
        )
    if stat.S_ISLNK(st.st_mode):
        raise _Refusal(
            InstallFailure.SYMLINK_REFUSED, "pack file is a symlink: %s" % source
        )
    if not stat.S_ISREG(st.st_mode):
        raise _Refusal(
            InstallFailure.LOADER_REFUSED,
            "pack entry is not a regular file: %s" % source,
            RefusalReason.PACK_ENTRY_NOT_REGULAR,
        )
    if st.st_size > MAX_FILE_BYTES:
        raise _Refusal(
            InstallFailure.LOADER_REFUSED,
            "pack file exceeds %d bytes: %s" % (MAX_FILE_BYTES, source),
            RefusalReason.PACK_FILE_TOO_LARGE,
        )
    try:
        reader = _open_read(source)
    except OSError as exc:
        raise _os_refusal(exc, source)
    partial = destination + _PARTIAL_SUFFIX
    digest = hashlib.sha256()
    size = 0
    writer = -1
    try:
        opened = os.fstat(reader)
        if (opened.st_dev, opened.st_ino) != (st.st_dev, st.st_ino):
            raise _Refusal(
                InstallFailure.PACK_CHANGED_DURING_INSTALL,
                "pack file was replaced before it was read: %s" % source,
            )
        try:
            os.unlink(partial)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise _os_refusal(exc, partial)
        try:
            writer = _open_write(partial, create=True)
        except OSError as exc:
            raise _os_refusal(exc, partial)
        while True:
            try:
                chunk = os.read(reader, _CHUNK)
            except OSError as exc:
                raise _os_refusal(exc, source)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                raise _Refusal(
                    InstallFailure.LOADER_REFUSED,
                    "pack file grew past %d bytes: %s" % (MAX_FILE_BYTES, source),
                    RefusalReason.PACK_FILE_TOO_LARGE,
                )
            digest.update(chunk)
            _write_all(writer, chunk, partial)
        os.fsync(writer)
    except BaseException:
        if writer >= 0:
            try:
                os.close(writer)
            except OSError:
                pass
            writer = -1
        os.close(reader)
        try:
            os.unlink(partial)
        except OSError:
            pass
        raise
    os.close(writer)
    writer = -1
    os.close(reader)
    if digest.hexdigest() != expected_sha256:
        try:
            os.unlink(partial)
        except OSError:
            pass
        raise _Refusal(
            InstallFailure.STAGED_DIGEST_MISMATCH,
            "staged bytes for %s do not match the manifest" % destination,
        )
    try:
        os.chmod(partial, mode)
        _replace_path(partial, destination)
    except OSError as exc:
        try:
            os.unlink(partial)
        except OSError:
            pass
        raise _os_refusal(exc, destination)
    _fsync_directory(_parent_of(destination))


def _abandon(journal: Journal, manifest: Manifest) -> None:
    """Best-effort teardown after a handled failure; never masks the cause."""

    current = journal
    try:
        reread = _read_journal(journal.journal_path)
        if reread is not None:
            current = reread
    except (_Refusal, OSError):
        pass
    try:
        if _lstat(current.staging_root) is not None:
            _discard_staging(current, manifest)
    except (_Refusal, OSError):
        pass
    try:
        _remove_journal(current)
    except (_Refusal, OSError):
        pass


def _remove_journal(journal: Journal) -> None:
    path = journal.journal_path
    try:
        os.unlink(path)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise _os_refusal(exc, path)
    try:
        os.unlink(path + ".tmp")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Rollback
# ---------------------------------------------------------------------------


def _rollback(request: InstallRequest) -> InstallResult:
    manifest_bytes = _request_manifest_bytes(request)
    parsed = parse_manifest(manifest_bytes)
    if not parsed.ok or parsed.manifest is None:
        raise _Refusal(
            InstallFailure.LOADER_REFUSED, parsed.message, parsed.reason
        )
    manifest = parsed.manifest
    _pack_root, install_root, _staging, journal_path = _layout(request)

    journal = _read_journal(journal_path)
    if journal is None:
        raise _Refusal(
            InstallFailure.JOURNAL_MISSING,
            "no journal at %s; refusing to guess what was installed" % journal_path,
        )
    _require_same_pack(journal, manifest, install_root)

    if journal.state is JournalState.REMOVED:
        return InstallResult(
            ok=True,
            outcome=Outcome.NOTHING_TO_DO,
            message=_sentence("journal already records a completed removal"),
            pack_id=journal.pack_id,
            version=journal.version,
            journal_path=journal_path,
            mode_enforced=journal.mode_enforced,
        )
    if journal.state is JournalState.STAGING or (
        journal.state is JournalState.COMMIT
        and _lstat(journal.install_root) is None
    ):
        kept = _discard_staging(journal, manifest)
        removed = _advance(
            journal,
            state=JournalState.REMOVED,
            applied=(),
            pending=None,
            pending_kind=None,
            tree_digest=None,
        )
        _write_journal(journal_path, removed)
        return InstallResult(
            ok=True,
            outcome=Outcome.STAGING_DISCARDED,
            message=_sentence(
                "discarded an interrupted staging tree; nothing was installed"
            ),
            pack_id=journal.pack_id,
            version=journal.version,
            kept=kept,
            journal_path=journal_path,
            mode_enforced=journal.mode_enforced,
        )

    prepared = _prepared(journal, request)
    facts = _tree_facts(
        journal.install_root, manifest, mode_enforced=journal.mode_enforced
    )
    plan = plan_rollback(
        prepared,
        applied_paths=journal.applied_files,
        installed_entries=facts,
    )
    if not plan.ok:
        raise _Refusal(
            InstallFailure.LOADER_REFUSED, plan.message, plan.reason
        )

    journal = _advance(journal, state=JournalState.REMOVING)
    _write_journal(journal_path, journal)
    kept = list(_execute_removals(plan.operations, manifest, journal))
    try:
        os.rmdir(journal.install_root)
    except FileNotFoundError:
        pass
    except OSError as exc:
        if _is_directory_busy(exc):
            kept.append(journal.install_root)
        else:
            raise _os_refusal(exc, journal.install_root)
    kept_tuple = tuple(kept)

    removed = _advance(
        journal,
        state=JournalState.REMOVED,
        applied=(),
        pending=None,
        pending_kind=None,
        tree_digest=None,
    )
    _write_journal(journal_path, removed)
    return InstallResult(
        ok=True,
        outcome=Outcome.ROLLED_BACK,
        message=_sentence(
            "removed %s %s" % (journal.pack_id, journal.version)
        ),
        pack_id=journal.pack_id,
        version=journal.version,
        kept=kept_tuple,
        journal_path=journal_path,
        mode_enforced=journal.mode_enforced,
    )


def _execute_removals(
    operations: Sequence[Operation],
    manifest: Manifest,
    journal: Journal,
) -> Tuple[str, ...]:
    """Delete exactly what the loader planned, re-checking each file first.

    The digest of every file is re-read before *anything* is removed, so a
    file that changed between the loader's inventory and this call stops the
    whole removal instead of leaving a half-removed tree.
    """

    declared = {item.path: item for item in manifest.files}
    kept: List[str] = []
    root = journal.install_root
    removals: List[Tuple[str, str]] = []
    missing: List[Tuple[str, str]] = []
    for operation in operations:
        relative = _relative_under(root, operation.path)
        target = _child(root, relative)
        if operation.kind is OperationKind.REMOVE_FILE:
            item = declared.get(relative)
            if item is None:
                kept.append(relative)
                continue
            st = _lstat(target)
            if st is None:
                continue
            if not stat.S_ISREG(st.st_mode):
                kept.append(relative)
                continue
            observed, _size = _digest_file(target)
            if observed != item.sha256:
                raise _Refusal(
                    InstallFailure.LOADER_REFUSED,
                    "file changed after install, not deleting it: %s" % relative,
                    RefusalReason.ROLLBACK_MODIFIED_FILE,
                )
            removals.append((relative, target))
            continue
        if operation.kind is OperationKind.REMOVE_DIRECTORY:
            missing.append((relative, target))
            continue
        raise _Refusal(
            InstallFailure.PLAN_OUTSIDE_ROOT,
            "loader produced an operation this installer does not run",
        )

    for _relative, target in removals:
        try:
            os.unlink(target)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise _os_refusal(exc, target)
    for relative, target in missing:
        try:
            os.rmdir(target)
        except FileNotFoundError:
            continue
        except OSError as exc:
            if _is_directory_busy(exc):
                kept.append(relative)
                continue
            raise _os_refusal(exc, target)
    return tuple(kept)


def _is_directory_busy(exc: OSError) -> bool:
    return exc.errno in (errno.ENOTEMPTY, errno.EEXIST) or getattr(
        exc, "winerror", None
    ) in (145, 183)


def _discard_staging(
    journal: Journal,
    manifest: Manifest,
) -> Tuple[str, ...]:
    """Remove a staged tree through the loader's rollback decisions."""

    staging_root = journal.staging_root
    if _lstat(staging_root) is None:
        _sweep_partials(staging_root, manifest)
        return ()
    prepared = PreparedPack(
        manifest=manifest,
        pack_root=journal.pack_root,
        install_root=staging_root,
        host_api_max=max(1, manifest.api_minimum),
    )
    facts = _tree_facts(
        staging_root, manifest, mode_enforced=journal.mode_enforced
    )
    plan = plan_rollback(
        prepared,
        applied_paths=journal.applied_files,
        installed_entries=facts,
    )
    if not plan.ok:
        if plan.reason is RefusalReason.ROLLBACK_MODIFIED_FILE:
            # A staged byte changed after this run wrote it. Nothing is
            # installed, so the digest rule that protects the install root
            # does not apply: clear the manifest-owned paths we created and
            # report anything that is not ours.
            return _clear_staging_paths(staging_root, manifest)
        raise _Refusal(
            InstallFailure.LOADER_REFUSED, plan.message, plan.reason
        )
    _sweep_partials(staging_root, manifest)
    kept = _execute_removals(
        plan.operations, manifest, replace(journal, install_root=staging_root)
    )
    try:
        os.rmdir(staging_root)
    except FileNotFoundError:
        pass
    except OSError as exc:
        if _is_directory_busy(exc):
            kept = kept + (staging_root,)
        else:
            raise _os_refusal(exc, staging_root)
    return kept


def _clear_staging_paths(
    staging_root: str,
    manifest: Manifest,
) -> Tuple[str, ...]:
    """Remove only the declared paths this run staged, reporting the rest."""

    kept: List[str] = []
    for item in manifest.files:
        target = _child(staging_root, item.path)
        st = _lstat(target)
        if st is None:
            continue
        if not stat.S_ISREG(st.st_mode):
            kept.append(item.path)
            continue
        try:
            os.unlink(target)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise _os_refusal(exc, target)
    _sweep_partials(staging_root, manifest)

    directories = set()
    for item in manifest.files:
        parts = item.path.split("/")[:-1]
        for index in range(1, len(parts) + 1):
            directories.add("/".join(parts[:index]))
    for relative in sorted(
        directories, key=lambda value: (value.count("/"), value), reverse=True
    ):
        target = _child(staging_root, relative)
        try:
            os.rmdir(target)
        except FileNotFoundError:
            continue
        except OSError as exc:
            if _is_directory_busy(exc):
                kept.append(relative)
                continue
            raise _os_refusal(exc, target)
    try:
        os.rmdir(staging_root)
    except FileNotFoundError:
        pass
    except OSError as exc:
        if _is_directory_busy(exc):
            kept.append(staging_root)
        else:
            raise _os_refusal(exc, staging_root)
    return tuple(kept)


def _sweep_partials(staging_root: str, manifest: Manifest) -> None:
    """Remove our own ``.partial`` scratch files; a crash can leave one."""

    for item in manifest.files:
        scratch = _child(staging_root, item.path) + _PARTIAL_SUFFIX
        st = _lstat(scratch)
        if st is None:
            continue
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            continue
        try:
            os.unlink(scratch)
        except OSError as exc:
            raise _os_refusal(exc, scratch)


# ---------------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------------


def recover(journal_path: str) -> RecoveryReport:
    """Report one journal's state and complete or discard what it describes.

    Safe to run twice: a journal that is already settled reports
    ``NOTHING_TO_DO`` and nothing on disk changes. It never acts on a journal
    that does not live next to the roots it names, and it never publishes or
    deletes a tree whose digest differs from the publish record.
    """

    try:
        return _recover(journal_path)
    except _Refusal as refusal:
        return _recovery_refused(refusal, journal_path)
    except OSError as exc:
        return _recovery_refused(
            _os_refusal(exc, str(journal_path) if journal_path else "journal"),
            journal_path,
        )


def _recover(journal_path: str) -> RecoveryReport:
    path = _declared_root(journal_path, "journal path")
    journal = _read_journal(path)
    if journal is None:
        raise _Refusal(
            InstallFailure.JOURNAL_MISSING,
            "no journal at %s; nothing to recover" % path,
        )
    _require_recoverable_layout(journal)
    state = journal.state
    if state is JournalState.REMOVED:
        return _recovery_report(
            journal,
            Outcome.NOTHING_TO_DO,
            "journal already records a completed removal",
        )
    if state is JournalState.STAGING:
        kept = _discard_staging(journal, journal.manifest)
        _write_journal(
            journal.journal_path,
            _advance(
                journal,
                state=JournalState.REMOVED,
                applied=(),
                pending=None,
                pending_kind=None,
                tree_digest=None,
            ),
        )
        return _recovery_report(
            journal,
            Outcome.STAGING_DISCARDED,
            "discarded an interrupted staging tree; nothing was installed",
            kept=kept,
        )
    if state is JournalState.REMOVING:
        kept = _complete_removal(journal)
        return _recovery_report(
            journal,
            Outcome.ROLLED_BACK,
            "completed an interrupted removal",
            kept=kept,
        )

    # COMMIT or COMMITTED: one publish record, at most one tree to match it.
    present = _lstat(journal.install_root) is not None
    staged_present = _lstat(journal.staging_root) is not None
    if present and staged_present:
        raise _Refusal(
            InstallFailure.PUBLISH_STATE_AMBIGUOUS,
            "both the install root and the staging root exist",
        )
    if not present and not staged_present:
        raise _Refusal(
            InstallFailure.PUBLISH_STATE_AMBIGUOUS,
            "journal records a publish but neither root exists",
        )
    if not present:
        if _observed_digest(
            journal.staging_root,
            journal.manifest,
            mode_enforced=journal.mode_enforced,
        ) != journal.tree_digest:
            raise _Refusal(
                InstallFailure.TREE_CHANGED_BEFORE_PUBLISH,
                "the staged tree is not the tree the journal recorded",
            )
        published = _commit_staged(journal, journal.manifest)
        return _recovery_report(journal, published.outcome, published.message)
    if _observed_digest(
        journal.install_root,
        journal.manifest,
        mode_enforced=journal.mode_enforced,
    ) != journal.tree_digest:
        if state is JournalState.COMMIT:
            raise _Refusal(
                InstallFailure.TREE_CHANGED_BEFORE_PUBLISH,
                "the published tree is not the tree the journal recorded",
            )
        raise _Refusal(
            InstallFailure.INSTALLED_TREE_MODIFIED,
            "installed tree no longer matches its journal",
        )
    if state is JournalState.COMMIT:
        _write_journal(
            journal.journal_path, _advance(journal, state=JournalState.COMMITTED)
        )
        return _recovery_report(
            journal,
            Outcome.RECOVERED,
            "advanced a completed publish to committed: %s %s"
            % (journal.pack_id, journal.version),
        )
    return _recovery_report(
        journal,
        Outcome.NOTHING_TO_DO,
        "%s %s is committed and its tree matches the record"
        % (journal.pack_id, journal.version),
    )


def _require_recoverable_layout(journal: Journal) -> None:
    """Recovery needs the three objects in one directory to be unambiguous."""

    install_parent = _parent_of(journal.install_root)
    if _parent_of(journal.journal_path) != install_parent:
        raise _Refusal(
            InstallFailure.JOURNAL_FOREIGN_TARGET,
            "journal names install root %s but lives at %s"
            % (journal.install_root, journal.journal_path),
        )
    if _parent_of(journal.staging_root) != install_parent:
        raise _Refusal(
            InstallFailure.RECOVER_LAYOUT_UNSUPPORTED,
            "staging root is not a sibling of the install root; recover needs "
            "the original request",
        )


def _complete_removal(journal: Journal) -> Tuple[str, ...]:
    """Finish a removal that was interrupted part way through."""

    manifest = journal.manifest
    facts = _tree_facts(
        journal.install_root, manifest, mode_enforced=journal.mode_enforced
    )
    plan = plan_rollback(
        _prepared(journal),
        applied_paths=journal.applied_files,
        installed_entries=facts,
    )
    if not plan.ok:
        raise _Refusal(
            InstallFailure.LOADER_REFUSED, plan.message, plan.reason
        )
    kept = list(_execute_removals(plan.operations, manifest, journal))
    try:
        os.rmdir(journal.install_root)
    except FileNotFoundError:
        pass
    except OSError as exc:
        if _is_directory_busy(exc):
            kept.append(journal.install_root)
        else:
            raise _os_refusal(exc, journal.install_root)
    _write_journal(
        journal.journal_path,
        _advance(
            journal,
            state=JournalState.REMOVED,
            applied=(),
            pending=None,
            pending_kind=None,
            tree_digest=None,
        ),
    )
    return tuple(kept)


def _recovery_report(
    journal: Journal,
    outcome: Outcome,
    message: str,
    *,
    kept: Sequence[str] = (),
) -> RecoveryReport:
    return RecoveryReport(
        ok=True,
        outcome=outcome,
        message=_sentence(message),
        journal_path=journal.journal_path,
        state_found=journal.state,
        pack_id=journal.pack_id,
        version=journal.version,
        install_root=journal.install_root,
        applied=journal.applied,
        kept=tuple(kept),
    )


def _recovery_refused(refusal: _Refusal, journal_path: Any) -> RecoveryReport:
    return RecoveryReport(
        ok=False,
        outcome=Outcome.REFUSED,
        message=refusal.message,
        journal_path=_journal_hint_text(journal_path),
        failure=refusal.failure,
        reason=refusal.reason,
    )


def _journal_hint_text(value: Any) -> str:
    """The journal path as this module spells paths, even in a refusal."""

    if not isinstance(value, str) or not value:
        return ""
    try:
        return _declared_root(value, "journal path")
    except _Refusal:
        return value.replace("\\", "/")


_RECOVERY_USAGE = "python -m canopy_features.shellpack.installer --recover JOURNAL"




def main(argv: Optional[Sequence[str]] = None) -> int:
    """``--recover JOURNAL``: print one bounded report; 0 ok, 1 refused, 2 usage."""

    import argparse
    import sys

    parser = argparse.ArgumentParser(
        prog="canopy-shellpack-installer",
        description="Recover a Shell Pack install from its journal.",
        epilog=_RECOVERY_USAGE,
    )
    parser.add_argument(
        "--recover",
        metavar="JOURNAL",
        required=True,
        help="journal to inspect and settle; safe to run twice",
    )
    arguments = parser.parse_args(
        list(sys.argv[1:] if argv is None else argv)
    )
    report = recover(arguments.recover)
    print("state=%s" % (report.state_found.value if report.state_found else "unknown"))
    print("outcome=%s" % report.outcome.value)
    print("journal=%s" % report.journal_path)
    if report.pack_id:
        print("pack=%s %s" % (report.pack_id, report.version))
    if report.install_root:
        print("install_root=%s" % report.install_root)
    print("applied=%d" % len(report.applied))
    print("kept=%d" % len(report.kept))
    if report.failure is not None:
        print("failure=%s" % report.failure.value)
    if report.reason is not None:
        print("reason=%s" % report.reason.value)
    print("message=%s" % report.message)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

