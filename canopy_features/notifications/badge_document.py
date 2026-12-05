"""Publish the dock's badge document as one whole, atomically replaced file.

The compiled shell watches ``$XDG_RUNTIME_DIR/canopy-classic-notification-badges.json``
and publishes whatever valid document it finds there as the ``canopyNotificationBadges``
context property. Nothing wrote that file, so the watcher had nothing to watch and
the dock stayed at zero. This module is the writer half of that seam; it is the only
thing that writes the path.

Design rules
------------

* **One document, never a field at a time.** :func:`write_badge_document` takes the
  panel's rows and its rendered rows, builds the pure projection in
  :mod:`canopy_features.notifications.badge_model` and writes the eight keys of
  ``BadgeView.as_dict()``. There is no incremental update and no second write path.

* **Atomic by construction.** The bytes go to a temporary file in the *same*
  directory, are flushed and ``fsync``-ed whole, and only then does ``os.replace``
  swap the inode. The watcher therefore sees either the previous complete document
  or the new complete document, never a half-written one, and a crash mid-write
  leaves the last good file untouched. The temporary file is created mode ``0600``
  (the document carries per-application unread counts, which are user data) and is
  removed if the write fails.

* **Change-driven, not tick-driven.** Before writing, the new bytes are compared
  with the bytes already on disk. An identical document is not rewritten, so the
  watcher is not woken on every tick by a fresh inode with identical content.
  mtimes are never consulted: a touched file with unchanged content is still
  unchanged, and a same-second rewrite is still detected.

* **A failed build publishes absence, not the last count.** If the badge model
  rejects the rows (or raises for any reason), the writer still replaces the file
  with an ``absent`` document whose ``reason`` is ``build-failed`` and whose
  ``status_line`` names it. Leaving the previous ``ok`` document on disk is exactly
  the silently-stale dock that the producer contract exists to prevent.

* **A narrow write surface.** The target must be the watched filename inside the
  runtime directory, and must not be a symlink or any other non-regular file. Each
  refusal is a named :class:`BadgeDocumentError` code, never a silently skipped
  write. The runtime directory is ``XDG_RUNTIME_DIR`` (falling back to the system
  temporary directory, matching the shell), or an explicit ``runtime_dir`` for
  tests and unusual sessions.

* **The bytes are checked before they are published.** :func:`parse_badge_document`
  mirrors, reason token for reason token, the validator the C++ watcher runs before
  it publishes a document. The writer runs it over its own bytes, so it cannot
  write something the watcher would refuse, and the tests re-parse what landed on
  disk through it. Non-ASCII is refused there and never produced here: the
  document is serialised with ``ensure_ascii=True``, as the watcher only accepts
  ASCII.

Reading the document is the watcher's job and is not implemented here; this module
only writes it and validates bytes the same way.

Example::

    write_badge_document(rows, rendered_rows)           # default watched path
    write_badge_document(rows, rendered_rows, runtime_dir=run_dir)
    write_badge_document(rows, rendered_rows, path=run_dir / DOCUMENT_FILENAME)
"""
from __future__ import annotations

import errno
import json
import math
import os
import re
import stat
import tempfile
from dataclasses import dataclass

from canopy_features.notifications.badge_model import (
    STATUS_ABSENT,
    STATUS_OK,
    STATUS_STALE,
    build_badge,
)

__all__ = [
    "BADGE_KEYS",
    "CODE_BAD_APP_ID",
    "CODE_BAD_BREAKDOWN",
    "CODE_BAD_BREAKDOWN_ENTRY",
    "CODE_BAD_COUNT",
    "CODE_BAD_COUNTS",
    "CODE_BAD_NOTICES",
    "CODE_BAD_STATUS",
    "CODE_BAD_STATUS_TEXT",
    "CODE_BAD_TOTAL",
    "CODE_BAD_UNRENDERED",
    "CODE_BREAKDOWN_DOES_NOT_SUM",
    "CODE_COUNTS_DO_NOT_SUM",
    "CODE_COUNTS_NOT_THE_PROJECTION",
    "CODE_DEGRADED_WITHOUT_REASON",
    "CODE_DOCUMENT_TOO_LARGE",
    "CODE_DUPLICATE_APP",
    "CODE_FILE_TOO_LARGE",
    "CODE_KEY_SET",
    "CODE_MULTILINE_STATUS_LINE",
    "CODE_NOT_ASCII",
    "CODE_NOT_A_JSON_OBJECT",
    "CODE_NOT_REGULAR_FILE",
    "CODE_OK_WITH_A_REFUSAL",
    "CODE_OUTSIDE_RUNTIME_DIR",
    "CODE_RUNTIME_DIR_ABSENT",
    "CODE_RUNTIME_DIR_NOT_A_DIRECTORY",
    "CODE_RUNTIME_DIR_UNWRITABLE",
    "CODE_SYMLINK_PATH",
    "CODE_WRITE_FAILED",
    "CODE_WRONG_FILENAME",
    "DOCUMENT_FILENAME",
    "DOCUMENT_KEYS",
    "MAX_DOCUMENT_BYTES",
    "REASON_BUILD_FAILED",
    "STATUS_LINE_BUILD_FAILED",
    "BadgeDocumentError",
    "BadgeDocumentWrite",
    "absent_badge_document",
    "parse_badge_document",
    "serialize_badge_document",
    "write_badge_document",
]

# The one filename the compiled shell watches. A document under another name is
# never read, so writing one would be a silent no-op dressed as success.
DOCUMENT_FILENAME = "canopy-classic-notification-badges.json"

# The watcher's read ceiling. A larger file is refused as `file-too-large`
# before a single byte is parsed, so a writer must never produce one.
MAX_DOCUMENT_BYTES = 65536

# Exactly the keys BadgeView.as_dict() emits, and exactly the keys of one
# breakdown entry. Both are checked as a set: a missing key and an extra key are
# the same defect.
DOCUMENT_KEYS = frozenset((
    "status", "reason", "status_line", "total", "counts", "breakdown",
    "unrendered", "notices",
))
BADGE_KEYS = frozenset(("app_id", "unread", "urgent", "suppressed"))

_STATUSES = (STATUS_OK, STATUS_STALE, STATUS_ABSENT)

# A producer-level reason. The model's reasons explain why a whole view is zero;
# none of them can say "the producer never obtained a view at all", and forging
# `rendered-absent` would claim the panel listed no rows when it may have listed
# many. This matches the watcher's own refused-document shape.
REASON_BUILD_FAILED = "build-failed"
STATUS_LINE_BUILD_FAILED = (
    "Badge unavailable - the badge document could not be built")

# -- refusal codes ------------------------------------------------------------
# The first group is byte-for-byte the watcher's vocabulary, so a rejected
# document names the same reason on both sides of the seam.
CODE_FILE_TOO_LARGE = "file-too-large"
CODE_NOT_ASCII = "not-ascii"
CODE_NOT_A_JSON_OBJECT = "not-a-json-object"
CODE_KEY_SET = "key-set"
CODE_BAD_STATUS = "bad-status"
CODE_BAD_STATUS_TEXT = "bad-status-text"
CODE_MULTILINE_STATUS_LINE = "multiline-status-line"
CODE_BAD_TOTAL = "bad-total"
CODE_BAD_UNRENDERED = "bad-unrendered"
CODE_BAD_COUNTS = "bad-counts"
CODE_BAD_APP_ID = "bad-app-id"
CODE_BAD_COUNT = "bad-count"
CODE_COUNTS_DO_NOT_SUM = "counts-do-not-sum"
CODE_BAD_BREAKDOWN = "bad-breakdown"
CODE_BAD_BREAKDOWN_ENTRY = "bad-breakdown-entry"
CODE_DUPLICATE_APP = "duplicate-app"
CODE_BREAKDOWN_DOES_NOT_SUM = "breakdown-does-not-sum"
CODE_COUNTS_NOT_THE_PROJECTION = "counts-not-the-projection"
CODE_BAD_NOTICES = "bad-notices"
CODE_OK_WITH_A_REFUSAL = "ok-with-a-refusal"
CODE_DEGRADED_WITHOUT_REASON = "degraded-without-reason"

# The writer's own refusals: a path this seam will not write, or a write that
# did not land. Each is named so a caller can branch instead of parsing prose.
CODE_OUTSIDE_RUNTIME_DIR = "outside-runtime-dir"
CODE_SYMLINK_PATH = "symlink-path"
CODE_WRONG_FILENAME = "wrong-filename"
CODE_RUNTIME_DIR_ABSENT = "runtime-dir-absent"
CODE_RUNTIME_DIR_NOT_A_DIRECTORY = "runtime-dir-not-a-directory"
CODE_RUNTIME_DIR_UNWRITABLE = "runtime-dir-unwritable"
CODE_NOT_REGULAR_FILE = "not-regular-file"
CODE_WRITE_FAILED = "write-failed"
CODE_DOCUMENT_TOO_LARGE = "document-too-large"

# The dock's application-id rule, identical to the model's and the watcher's.
_APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")

# The largest integer a JSON double can carry exactly; the watcher refuses
# anything above it, so this validator does too.
_MAX_EXACT = 2 ** 53

_UNWRITABLE_ERRNOS = frozenset((
    errno.EACCES, errno.EPERM, errno.EROFS, errno.ENOTDIR, errno.EISDIR,
))


class BadgeDocumentError(Exception):
    """A document, a path or a write this seam refuses.

    ``code`` is one of the documented tokens (the ``CODE_*`` values); ``detail``
    is a short ASCII note. The message is always ``<code>: <detail>`` so a caller
    can log the whole line without splitting it.
    """

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__("%s: %s" % (code, detail) if detail else code)


@dataclass(frozen=True)
class BadgeDocumentWrite:
    """What one call to :func:`write_badge_document` actually did."""

    path: str
    written: bool
    document: dict
    byte_count: int
    failure: str | None = None


def absent_badge_document():
    """The document a failed build publishes: ``absent``, zero counts, reason named.

    Same shape the watcher publishes when it cannot read a document, so the dock
    cannot tell a failed build from an unreadable file - and in both cases shows
    no count instead of the last one.
    """
    return {
        "status": STATUS_ABSENT,
        "reason": REASON_BUILD_FAILED,
        "status_line": STATUS_LINE_BUILD_FAILED,
        "total": 0,
        "counts": {},
        "breakdown": [],
        "unrendered": 0,
        "notices": [REASON_BUILD_FAILED],
    }


def serialize_badge_document(document):
    """Return the exact ASCII bytes written for ``document``.

    Compact separators, no sorting (``BadgeView.as_dict()`` already emits a
    stable order) and ``ensure_ascii=True``: the watcher refuses any byte above
    ``0x7e``, so an application id with non-ASCII text is escaped, not rejected
    by the reader. One trailing newline makes the file a text file without
    changing the parsed value.
    """
    text = json.dumps(
        document, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    data = (text + "\n").encode("ascii")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise BadgeDocumentError(
            CODE_DOCUMENT_TOO_LARGE,
            "document is %d bytes; at most %d are accepted"
            % (len(data), MAX_DOCUMENT_BYTES))
    return data


def _exact_count(value):
    """An exact non-negative integer, or ``None``.

    Mirrors the watcher: JSON integers and integral doubles are accepted up to
    the double-exact ceiling, booleans and fractions are not. Booleans are
    excluded explicitly because ``bool`` is an ``int`` in Python.
    """
    if type(value) is bool:
        return None
    if type(value) is int:
        return value if 0 <= value <= _MAX_EXACT else None
    if type(value) is float:
        if (not math.isfinite(value) or value != math.floor(value)
                or value < 0 or value > _MAX_EXACT):
            return None
        return int(value)
    return None


def _single_line(value):
    return "\n" not in value and "\r" not in value


def _reject_constant(token):
    raise ValueError("non-finite number: %s" % token)


def parse_badge_document(data):
    """Validate one document exactly as the C++ watcher does; return it normalised.

    ``data`` is bytes (a str is encoded as UTF-8 for convenience). Every refusal
    raises :class:`BadgeDocumentError` with the watcher's own reason token, in
    the watcher's own check order, so a document accepted here is one the
    watcher will publish.
    """
    if isinstance(data, str):
        raw = data.encode("utf-8")
    elif isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
    else:
        raise BadgeDocumentError(
            CODE_NOT_ASCII, "document is not bytes or text")
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise BadgeDocumentError(
            CODE_FILE_TOO_LARGE,
            "document is %d bytes; at most %d are accepted"
            % (len(raw), MAX_DOCUMENT_BYTES))
    for byte in raw:
        if byte > 0x7E:
            raise BadgeDocumentError(
                CODE_NOT_ASCII, "document has a byte above 0x7e")
    try:
        text = raw.decode("ascii")
        parsed = json.loads(text, parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError):
        raise BadgeDocumentError(
            CODE_NOT_A_JSON_OBJECT, "document is not valid JSON") from None
    if type(parsed) is not dict:
        raise BadgeDocumentError(
            CODE_NOT_A_JSON_OBJECT, "document is not a JSON object")
    if frozenset(parsed) != DOCUMENT_KEYS:
        raise BadgeDocumentError(
            CODE_KEY_SET, "document key set is not the projection's")

    status = parsed["status"]
    if type(status) is not str or status not in _STATUSES:
        raise BadgeDocumentError(CODE_BAD_STATUS, "status is not ok/stale/absent")
    reason = parsed["reason"]
    status_line = parsed["status_line"]
    if type(reason) is not str or type(status_line) is not str:
        raise BadgeDocumentError(
            CODE_BAD_STATUS_TEXT, "reason and status_line must be text")
    if not _single_line(status_line):
        raise BadgeDocumentError(
            CODE_MULTILINE_STATUS_LINE, "status_line is not one line")

    total = _exact_count(parsed["total"])
    if total is None:
        raise BadgeDocumentError(CODE_BAD_TOTAL, "total is not an exact count")
    unrendered = _exact_count(parsed["unrendered"])
    if unrendered is None:
        raise BadgeDocumentError(
            CODE_BAD_UNRENDERED, "unrendered is not an exact count")

    counts_in = parsed["counts"]
    if type(counts_in) is not dict:
        raise BadgeDocumentError(CODE_BAD_COUNTS, "counts is not an object")
    counts = {}
    counted = 0
    for app_id, raw_count in counts_in.items():
        if _APP_ID.fullmatch(app_id) is None:
            raise BadgeDocumentError(
                CODE_BAD_APP_ID, "counts has an invalid application id")
        count = _exact_count(raw_count)
        if count is None or count < 1:
            raise BadgeDocumentError(
                CODE_BAD_COUNT, "a count is not a positive exact integer")
        counts[app_id] = count
        counted += count
    if counted != total:
        raise BadgeDocumentError(
            CODE_COUNTS_DO_NOT_SUM, "counts do not sum to total")

    breakdown_in = parsed["breakdown"]
    if type(breakdown_in) is not list:
        raise BadgeDocumentError(CODE_BAD_BREAKDOWN, "breakdown is not a list")
    breakdown = []
    projected = {}
    breakdown_unread = 0
    for entry in breakdown_in:
        if type(entry) is not dict or frozenset(entry) != BADGE_KEYS:
            raise BadgeDocumentError(
                CODE_BAD_BREAKDOWN_ENTRY, "a breakdown entry has the wrong shape")
        app_id = entry["app_id"]
        if type(app_id) is not str or _APP_ID.fullmatch(app_id) is None:
            raise BadgeDocumentError(
                CODE_BAD_APP_ID, "a breakdown application id is invalid")
        unread = _exact_count(entry["unread"])
        urgent = _exact_count(entry["urgent"])
        suppressed = _exact_count(entry["suppressed"])
        if unread is None or urgent is None or suppressed is None or urgent > unread:
            raise BadgeDocumentError(
                CODE_BAD_BREAKDOWN_ENTRY,
                "a breakdown count is invalid or urgent exceeds unread")
        if unread > 0:
            if app_id in projected:
                raise BadgeDocumentError(
                    CODE_DUPLICATE_APP, "breakdown repeats an application")
            projected[app_id] = unread
        breakdown_unread += unread
        breakdown.append({"app_id": app_id, "unread": unread,
                          "urgent": urgent, "suppressed": suppressed})
    if breakdown_unread != total:
        raise BadgeDocumentError(
            CODE_BREAKDOWN_DOES_NOT_SUM, "breakdown unread counts do not sum to total")
    if projected != counts:
        raise BadgeDocumentError(
            CODE_COUNTS_NOT_THE_PROJECTION,
            "counts are not the breakdown's per-application unread counts")

    notices_in = parsed["notices"]
    if type(notices_in) is not list:
        raise BadgeDocumentError(CODE_BAD_NOTICES, "notices is not a list")
    notices = []
    for notice in notices_in:
        if type(notice) is not str or not _single_line(notice):
            raise BadgeDocumentError(
                CODE_BAD_NOTICES, "a notice is not a single line of text")
        notices.append(notice)

    if status == STATUS_OK:
        if reason != "none" or status_line:
            raise BadgeDocumentError(
                CODE_OK_WITH_A_REFUSAL, "an ok document carries a refusal")
    else:
        if counts or total != 0 or not status_line or reason == "none":
            raise BadgeDocumentError(
                CODE_DEGRADED_WITHOUT_REASON,
                "a degraded document is not zero-with-a-reason")

    return {
        "status": status,
        "reason": reason,
        "status_line": status_line,
        "total": total,
        "counts": counts,
        "breakdown": breakdown,
        "unrendered": unrendered,
        "notices": notices,
    }


def _failure_code(exc):
    """The name to report for a build that did not produce a view."""
    code = getattr(exc, "code", None)
    if type(code) is str and code:
        return code
    name = type(exc).__name__
    return name.encode("ascii", "backslashreplace").decode("ascii")


def _build_document(rows, rendered_rows, read_state):
    """Return ``(document, failure)``; a failed build is an absent document."""
    try:
        view = build_badge(rows, rendered_rows, read_state=read_state)
        document = view.as_dict()
    except Exception as exc:  # fail closed: never leave the last good count up
        return absent_badge_document(), _failure_code(exc)
    return document, None


def _describe_oserror(exc):
    """A short ASCII errno name for a named refusal, never a caller path."""
    name = errno.errorcode.get(exc.errno) if exc.errno is not None else None
    return name or type(exc).__name__


def _resolve_runtime_dir(runtime_dir):
    """The directory the document must live in, or a named refusal."""
    if runtime_dir is None:
        value = os.environ.get("XDG_RUNTIME_DIR", "")
        if not value:
            value = tempfile.gettempdir()
    else:
        value = runtime_dir
    try:
        directory = os.fsdecode(os.fspath(value))
    except TypeError:
        raise BadgeDocumentError(
            CODE_RUNTIME_DIR_ABSENT, "runtime directory is not a path") from None
    if not directory:
        raise BadgeDocumentError(
            CODE_RUNTIME_DIR_ABSENT, "runtime directory path is empty")
    directory = os.path.abspath(directory)
    try:
        info = os.stat(directory)
    except FileNotFoundError:
        raise BadgeDocumentError(
            CODE_RUNTIME_DIR_ABSENT, "runtime directory does not exist") from None
    except OSError as exc:
        raise BadgeDocumentError(
            CODE_RUNTIME_DIR_ABSENT, _describe_oserror(exc)) from None
    if not stat.S_ISDIR(info.st_mode):
        raise BadgeDocumentError(
            CODE_RUNTIME_DIR_NOT_A_DIRECTORY,
            "runtime directory is not a directory")
    return directory


def _resolve_target(path, directory):
    """The absolute document path, proven to be the watched name in the directory."""
    if path is None:
        target = os.path.join(directory, DOCUMENT_FILENAME)
    else:
        try:
            target = os.fsdecode(os.fspath(path))
        except TypeError:
            raise BadgeDocumentError(
                CODE_OUTSIDE_RUNTIME_DIR, "document path is not a path") from None
        if not target:
            raise BadgeDocumentError(
                CODE_OUTSIDE_RUNTIME_DIR, "document path is empty")
        target = os.path.abspath(target)
    if os.path.basename(target) != DOCUMENT_FILENAME:
        raise BadgeDocumentError(
            CODE_WRONG_FILENAME,
            "document name is not %s" % DOCUMENT_FILENAME)
    parent = os.path.dirname(target)
    try:
        inside = os.path.realpath(parent) == os.path.realpath(directory)
    except (OSError, ValueError):
        inside = False
    if not inside:
        raise BadgeDocumentError(
            CODE_OUTSIDE_RUNTIME_DIR,
            "document path is not directly inside the runtime directory")
    return target


def _refuse_unsafe_target(target):
    """Refuse a symlink or any non-regular file sitting on the document path."""
    try:
        info = os.lstat(target)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise BadgeDocumentError(CODE_WRITE_FAILED, _describe_oserror(exc)) from None
    if stat.S_ISLNK(info.st_mode):
        raise BadgeDocumentError(
            CODE_SYMLINK_PATH, "document path is a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        raise BadgeDocumentError(
            CODE_NOT_REGULAR_FILE, "document path is not a regular file")


def _read_existing(target):
    """The bytes already on disk, or ``None`` when there is nothing to compare."""
    try:
        info = os.stat(target, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    if info.st_size > MAX_DOCUMENT_BYTES:
        return None  # a foreign oversize file is replaced, not trusted
    try:
        with open(target, "rb") as handle:
            return handle.read(MAX_DOCUMENT_BYTES + 1)
    except OSError:
        return None


def _fsync_directory(directory):
    """Make the rename durable. Best effort: not every filesystem allows it."""
    if os.name != "posix":
        return
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write(target, data):
    """Write ``data`` to ``target`` through a same-directory temp file and replace."""
    directory = os.path.dirname(target)
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=".canopy-badges-", suffix=".tmp", dir=directory)
    except PermissionError:
        raise BadgeDocumentError(
            CODE_RUNTIME_DIR_UNWRITABLE, "runtime directory is not writable") from None
    except OSError as exc:
        code = (CODE_RUNTIME_DIR_UNWRITABLE
                if exc.errno in _UNWRITABLE_ERRNOS else CODE_WRITE_FAILED)
        raise BadgeDocumentError(code, _describe_oserror(exc)) from None
    try:
        if hasattr(os, "fchmod"):
            try:
                os.fchmod(descriptor, 0o600)
            except OSError:
                pass
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        temporary = ""
        _fsync_directory(directory)
    except OSError as exc:
        code = (CODE_RUNTIME_DIR_UNWRITABLE
                if exc.errno in _UNWRITABLE_ERRNOS else CODE_WRITE_FAILED)
        raise BadgeDocumentError(code, _describe_oserror(exc)) from None
    finally:
        if descriptor >= 0:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def write_badge_document(rows, rendered_rows, *, path=None, runtime_dir=None,
                         read_state=None):
    """Build one badge document from the panel's rows and publish it atomically.

    ``rows`` are the notification rows and ``rendered_rows`` the panel model's
    rendered rows (the same arguments as ``badge_model.build_badge``); their join
    happens there, not here. ``read_state`` is forwarded unchanged.

    The document is written to ``path`` when given, otherwise to
    ``<runtime_dir>/canopy-classic-notification-badges.json``; ``runtime_dir``
    defaults to ``$XDG_RUNTIME_DIR`` and then the system temporary directory.

    Returns a :class:`BadgeDocumentWrite`. ``written`` is false when the bytes on
    disk already equal the new document, so a caller can tell "published" from
    "already there" without a second stat. If the model refuses the input, the
    ``absent`` document is written instead and ``failure`` carries the model's
    code; a path or write refusal raises :class:`BadgeDocumentError` and leaves
    whatever was on disk untouched.
    """
    directory = _resolve_runtime_dir(runtime_dir)
    target = _resolve_target(path, directory)
    _refuse_unsafe_target(target)

    document, failure = _build_document(rows, rendered_rows, read_state)
    try:
        data = serialize_badge_document(document)
    except BadgeDocumentError as exc:
        if exc.code != CODE_DOCUMENT_TOO_LARGE or failure is not None:
            raise
        document = absent_badge_document()
        document["notices"] = [REASON_BUILD_FAILED, CODE_DOCUMENT_TOO_LARGE]
        data = serialize_badge_document(document)
        failure = CODE_DOCUMENT_TOO_LARGE

    # Never publish bytes the watcher would refuse: the two sides must agree on
    # what a document is, and this is the cheapest place to prove it.
    parse_badge_document(data)

    if _read_existing(target) == data:
        return BadgeDocumentWrite(path=target, written=False, document=document,
                                  byte_count=len(data), failure=failure)
    _atomic_write(target, data)
    return BadgeDocumentWrite(path=target, written=True, document=document,
                              byte_count=len(data), failure=failure)
