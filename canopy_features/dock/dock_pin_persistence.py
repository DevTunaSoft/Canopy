"""Durable, fail-closed pin-order state for the Canopy dock.

This is a pure host-side contract. It orders identifiers, reads and writes one
caller-supplied state file, and never draws a dock, edits approved artwork or
geometry, starts a service, opens a network endpoint or probes host state.
The host owns the trusted root and any presentation of the result.

Durability and concurrency:

* A write stages the complete document in the same directory, flushes and
  ``fsync``s it, then replaces the target with one atomic rename and syncs the
  directory. A crash before the rename leaves the previous file byte-identical;
  a partial document is never published.
* The document carries the format ``version`` (absent means version 1) and a
  monotonic ``revision``. A document written by a newer build (a future format
  version) is reported and preserved, never rewritten by this build.
* Every write is a compare-and-swap on ``revision``: the caller passes the
  revision it read, and a write against any other on-disk revision is refused
  with ``stale_version`` instead of silently reordering someone's dock. The
  caller may re-read and retry.

Refusals carry a stable named ``code`` (see :data:`REFUSAL_CODES`) and never
modify the stored bytes. Only an explicit request to replace a corrupt
document (``replace_corrupt=True``) rewrites bytes that could not be read.

A fresh instance over the same path is the restart boundary: it re-reads the
one state file. :class:`DockPinStore` keeps the historical lenient behaviour of
starting empty on corrupt bytes and raising on a future version; the module
functions :func:`read_order`, :func:`write_order` and :func:`inspect_state`
expose the strict, coded contract.
"""
from __future__ import annotations

import json
import os
from pathlib import Path, PurePath
import re
import tempfile
from dataclasses import dataclass
from typing import Optional, Tuple

from canopy_features.dock import dock_pinned_items as _pins
from canopy_features.security import path_jail_checks as _jail

__all__ = [
    "FORMAT_VERSION",
    "STATE_BASENAME",
    "USER_SEGMENT",
    "MAX_STATE_BYTES",
    "MAX_PINS",
    "MAX_ID_LENGTH",
    "MAX_KNOWN_IDS",
    "MAX_REVISION",
    "STATUS_ABSENT",
    "STATUS_OK",
    "STATUS_CORRUPT",
    "STATUS_FUTURE",
    "ORDER_NOT_LIST",
    "DUPLICATE_PIN_ID",
    "UNKNOWN_PIN_ID",
    "ORDER_TOO_LONG",
    "PIN_ID_TOO_LONG",
    "INVALID_PIN_ID",
    "CORRUPT_DOCUMENT",
    "STATE_TOO_LARGE",
    "FUTURE_VERSION",
    "STALE_VERSION",
    "INVALID_EXPECTED_REVISION",
    "INVALID_KNOWN_IDS",
    "REVISION_EXHAUSTED",
    "WRITE_FAILED",
    "REFUSAL_CODES",
    "DockPinPersistenceError",
    "DockPinStateError",
    "PinOrder",
    "StateReport",
    "state_path_for_user",
    "read_order",
    "write_order",
    "inspect_state",
    "DockPinStore",
]

FORMAT_VERSION = 1
STATE_BASENAME = "dock_pins.json"
USER_SEGMENT = "users"
MAX_STATE_BYTES = 16_384
MAX_PINS = _pins.MAX_PINS
MAX_ID_LENGTH = _pins.MAX_ID_LENGTH
MAX_KNOWN_IDS = 4096
MAX_REVISION = 2**31 - 1

STATUS_ABSENT = "ABSENT"
STATUS_OK = "OK"
STATUS_CORRUPT = "CORRUPT"
STATUS_FUTURE = "FUTURE"

ORDER_NOT_LIST = "order_not_list"
DUPLICATE_PIN_ID = "duplicate_pin_id"
UNKNOWN_PIN_ID = "unknown_pin_id"
ORDER_TOO_LONG = "order_too_long"
PIN_ID_TOO_LONG = "pin_id_too_long"
INVALID_PIN_ID = "invalid_pin_id"
CORRUPT_DOCUMENT = "corrupt_document"
STATE_TOO_LARGE = "state_too_large"
FUTURE_VERSION = "future_version"
STALE_VERSION = "stale_version"
INVALID_EXPECTED_REVISION = "invalid_expected_revision"
INVALID_KNOWN_IDS = "invalid_known_ids"
REVISION_EXHAUSTED = "revision_exhausted"
WRITE_FAILED = "write_failed"

REFUSAL_CODES = frozenset((
    ORDER_NOT_LIST,
    DUPLICATE_PIN_ID,
    UNKNOWN_PIN_ID,
    ORDER_TOO_LONG,
    PIN_ID_TOO_LONG,
    INVALID_PIN_ID,
    CORRUPT_DOCUMENT,
    STATE_TOO_LARGE,
    FUTURE_VERSION,
    STALE_VERSION,
    INVALID_EXPECTED_REVISION,
    INVALID_KNOWN_IDS,
    REVISION_EXHAUSTED,
    WRITE_FAILED,
))

# One conservative lowercase profile component: no separator, no leading
# dot, no case alias and no surrogate can become a second profile's path.
_USER_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?\Z")
_TEMP_PREFIX = ".canopy-dock-pins-"
_DOCUMENT_KEYS = frozenset(("version", "revision", "items"))


class DockPinPersistenceError(ValueError):
    """Invalid path, identifier, order or durable state document."""


class DockPinStateError(DockPinPersistenceError):
    """A refusal with a stable machine-readable ``code``.

    ``version`` is set when the refusal concerns a document version this build
    does not understand (``future_version``), so a caller can report what it
    found without rewriting it.
    """

    def __init__(self, code, message, *, version=None):
        if code not in REFUSAL_CODES:
            raise ValueError("unknown dock pin refusal code: %r" % (code,))
        super().__init__(message)
        self.code = code
        self.version = version

    def __str__(self):
        return "%s: %s" % (self.code, super().__str__())


def _refusal(code, message, *, version=None):
    return DockPinStateError(code, message, version=version)


@dataclass(frozen=True)
class PinOrder:
    """One immutable order plus its document version and write revision.

    ``version`` is the document format version. ``revision`` is the optimistic
    concurrency token a writer must pass back to :func:`write_order`.
    """

    items: Tuple[str, ...] = ()
    version: int = FORMAT_VERSION
    revision: int = 0

    def __post_init__(self):
        if type(self.items) is not tuple:
            raise DockPinPersistenceError("pin order items must be a tuple")
        if type(self.version) is not int or self.version < 1:
            raise DockPinPersistenceError("invalid dock pin document version")
        if type(self.revision) is not int or self.revision < 0:
            raise DockPinPersistenceError("invalid dock pin revision")


@dataclass(frozen=True)
class StateReport:
    """Non-raising summary of the stored document, for reporting only.

    ``items`` is empty whenever the bytes could not be trusted. ``code`` names
    why the document was rejected; ``version`` carries the future format
    version that was preserved.
    """

    status: str
    order: PinOrder = PinOrder()
    code: Optional[str] = None
    version: Optional[int] = None


def _path_text(value):
    """Return a str path or raise the domain error, never a built-in error."""
    if isinstance(value, (bytes, bytearray)) or not isinstance(
            value, (str, os.PathLike)):
        raise DockPinPersistenceError("dock pin state path must be a path")
    try:
        text = os.fspath(value)
    except Exception as exc:
        raise DockPinPersistenceError("invalid dock pin state path") from exc
    if not isinstance(text, str) or "\x00" in text:
        raise DockPinPersistenceError("invalid dock pin state path")
    return text


def _reject_linked_components(root, candidate):
    """Refuse a symlink at any existing component below ``root``."""
    try:
        relative = candidate.relative_to(root)
    except ValueError as exc:
        raise DockPinPersistenceError("dock pin state escapes its root") from exc
    current = root
    for part in relative.parts:
        current = current / part
        try:
            if current.is_symlink():
                raise DockPinPersistenceError(
                    "symlink in dock pin state path")
            if not current.exists():
                break
        except OSError as exc:
            raise DockPinPersistenceError(
                "cannot inspect dock pin state path") from exc


def _resolve(root, path):
    """Return an absolute state path contained in the canonical ``root``."""
    try:
        root_real = _jail.canonicalize(root, must_exist=True)
    except _jail.PathJailError as exc:
        raise DockPinPersistenceError("invalid dock pin state root") from exc
    if not root_real.is_dir():
        raise DockPinPersistenceError("dock pin state root is not a directory")
    text = _path_text(path)
    if ".." in PurePath(text).parts:
        raise DockPinPersistenceError("dock pin state path must not contain '..'")
    try:
        candidate = _jail.resolve_within(root_real, text, must_exist=False)
    except _jail.PathJailError as exc:
        raise DockPinPersistenceError("dock pin state escapes its root") from exc
    _reject_linked_components(root_real, candidate)
    if not _jail.is_contained(candidate, root_real):
        raise DockPinPersistenceError("dock pin state escapes its root")
    return candidate, root_real


def state_path_for_user(root, user):
    """Return the isolated state path of one user under a trusted ``root``."""
    try:
        root_real = _jail.canonicalize(root, must_exist=True)
    except _jail.PathJailError as exc:
        raise DockPinPersistenceError("invalid dock pin state root") from exc
    if not root_real.is_dir():
        raise DockPinPersistenceError("dock pin state root is not a directory")
    if type(user) is not str or not _USER_PATTERN.fullmatch(user):
        raise DockPinPersistenceError("invalid dock pin user component")
    requested = root_real / USER_SEGMENT / user / STATE_BASENAME
    resolved, _ = _resolve(root_real, requested)
    return resolved


def _no_duplicates(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise _refusal(CORRUPT_DOCUMENT,
                           "duplicate key in dock pin state document")
        result[name] = value
    return result


def _reject_constant(value):
    raise _refusal(CORRUPT_DOCUMENT,
                   "invalid JSON constant in dock pin state document")


def _valid_id(app_id):
    """True when ``app_id`` is a bounded, stripped, encodable identifier."""
    if type(app_id) is not str or not app_id or app_id != app_id.strip():
        return False
    if len(app_id) > MAX_ID_LENGTH:
        return False
    try:
        app_id.encode("utf-8", "strict")
    except UnicodeError:
        return False
    return True


def _checked_id(app_id):
    """Return an identifier that is valid and encodable as UTF-8."""
    if type(app_id) is not str:
        raise DockPinPersistenceError("invalid dock pin identifier")
    try:
        app_id.encode("utf-8", "strict")
    except UnicodeError as exc:
        raise DockPinPersistenceError(
            "unencodable dock pin identifier") from exc
    return app_id


def _known_set(known_ids):
    """Return a bounded frozenset of known ids, or None when not supplied."""
    if known_ids is None:
        return None
    if isinstance(known_ids, (str, bytes, bytearray)):
        raise _refusal(INVALID_KNOWN_IDS,
                       "known pin ids must be a sequence of identifiers")
    try:
        values = list(known_ids)
    except TypeError as exc:
        raise _refusal(INVALID_KNOWN_IDS,
                       "known pin ids must be a sequence of identifiers") from exc
    if len(values) > MAX_KNOWN_IDS:
        raise _refusal(INVALID_KNOWN_IDS, "known pin id bound exceeded")
    for value in values:
        if not _valid_id(value):
            raise _refusal(INVALID_KNOWN_IDS, "invalid known pin identifier")
    return frozenset(values)


def _validate_items(items, known_ids):
    """Validate one ordered pin list; every failure carries a named code."""
    if type(items) not in (list, tuple):
        raise _refusal(ORDER_NOT_LIST,
                       "dock pin order must be a list of identifiers")
    if len(items) > MAX_PINS:
        raise _refusal(ORDER_TOO_LONG, "dock pin order exceeds the pin bound")
    seen = set()
    for item in items:
        if type(item) is not str or not item or item != item.strip():
            raise _refusal(INVALID_PIN_ID, "invalid dock pin identifier")
        if len(item) > MAX_ID_LENGTH:
            raise _refusal(PIN_ID_TOO_LONG,
                           "dock pin identifier exceeds the length bound")
        try:
            item.encode("utf-8", "strict")
        except UnicodeError as exc:
            raise _refusal(INVALID_PIN_ID,
                           "unencodable dock pin identifier") from exc
        if item in seen:
            raise _refusal(DUPLICATE_PIN_ID,
                           "duplicate dock pin identifier %r" % (item,))
        seen.add(item)
    if known_ids is not None:
        for item in items:
            if item not in known_ids:
                raise _refusal(UNKNOWN_PIN_ID,
                               "unknown dock pin identifier %r" % (item,))
    return tuple(items)


def _decode(raw, known_ids=None):
    """Return the stored :class:`PinOrder` or raise a coded refusal."""
    if len(raw) > MAX_STATE_BYTES:
        raise _refusal(STATE_TOO_LARGE,
                       "dock pin state exceeds the byte bound")
    try:
        text = raw.decode("utf-8", "strict")
    except UnicodeError as exc:
        raise _refusal(CORRUPT_DOCUMENT,
                       "dock pin state is not valid UTF-8") from exc
    try:
        document = json.loads(
            text,
            object_pairs_hook=_no_duplicates,
            parse_constant=_reject_constant,
        )
    except DockPinStateError:
        raise
    except (ValueError, TypeError, RecursionError) as exc:
        raise _refusal(CORRUPT_DOCUMENT,
                       "dock pin state is not valid JSON") from exc
    if type(document) is not dict:
        raise _refusal(CORRUPT_DOCUMENT,
                       "dock pin state root must be an object")
    version = document.get("version", FORMAT_VERSION)
    if type(version) is not int or version < 1:
        raise _refusal(CORRUPT_DOCUMENT, "invalid dock pin document version")
    if version > FORMAT_VERSION:
        raise _refusal(FUTURE_VERSION,
                       "dock pin document version is newer than this build",
                       version=version)
    if "items" not in document or not set(document) <= _DOCUMENT_KEYS:
        raise _refusal(CORRUPT_DOCUMENT,
                       "unexpected dock pin state document")
    revision = document.get("revision", 0)
    if type(revision) is not int or revision < 0:
        raise _refusal(CORRUPT_DOCUMENT, "invalid dock pin revision")
    items = _validate_items(document["items"], known_ids)
    return PinOrder(items=items, version=version, revision=revision)


def _encode(items, revision):
    """Canonical bytes for one order at ``revision``."""
    document = {
        "version": FORMAT_VERSION,
        "revision": revision,
        "items": list(items),
    }
    payload = json.dumps(
        document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_STATE_BYTES:
        raise _refusal(STATE_TOO_LARGE,
                       "dock pin state exceeds the byte bound")
    return payload


def _load_resolved(path, known_ids):
    """Read an already-resolved path. Absent is an empty revision-0 order."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return PinOrder(), STATUS_ABSENT
    except OSError as exc:
        raise DockPinPersistenceError(
            "could not read dock pin state") from exc
    return _decode(raw, known_ids), STATUS_OK


def _load(path, root, known_ids, replace_corrupt=False):
    resolved, _ = _resolve(root, path)
    if replace_corrupt:
        try:
            return _load_resolved(resolved, known_ids)
        except DockPinStateError as exc:
            if exc.code == FUTURE_VERSION:
                # A document from a newer build is never recoverable state:
                # this build cannot know what its fields mean.
                raise
            # An explicit recovery write may replace bytes that cannot be read;
            # there is no order in a corrupt document to preserve.
            return PinOrder(revision=0), STATUS_CORRUPT
    return _load_resolved(resolved, known_ids)


def read_order(path, *, root, known_ids=None):
    """Strictly read one order.

    An absent file is an empty order at revision 0; a document without a
    ``version`` field is read as format version 1. Corrupt, oversized,
    duplicated, unknown or future documents raise :class:`DockPinStateError`
    and are never modified.
    """
    known = _known_set(known_ids)
    order, _ = _load(path, root, known)
    return order


def inspect_state(path, *, root, known_ids=None):
    """Report the stored document without raising on content refusals."""
    known = _known_set(known_ids)
    try:
        order, status = _load(path, root, known)
    except DockPinStateError as exc:
        status = STATUS_FUTURE if exc.code == FUTURE_VERSION else STATUS_CORRUPT
        return StateReport(status=status, order=PinOrder(), code=exc.code,
                           version=exc.version)
    return StateReport(status=status, order=order)


def _fsync_dir(directory):
    """Best-effort directory fsync so a rename itself is durable."""
    try:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        descriptor = os.open(str(directory), flags)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write(path, root, payload, *, expected_revision, known_ids):
    """Publish ``payload`` atomically; ``expected_revision`` is re-checked.

    The complete document is staged and fsynced before the single rename, so an
    interruption anywhere before the rename leaves the previous file intact.
    The revision is read again immediately before the rename, which narrows the
    window in which a second writer could replace the document; the revision
    token itself can only be made fully atomic by the host serializing writers.
    """
    resolved, _ = _resolve(root, path)
    directory = resolved.parent
    temporary = None
    try:
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise _refusal(WRITE_FAILED,
                           "could not create dock pin state directory") from exc
        descriptor, name = tempfile.mkstemp(
            prefix=_TEMP_PREFIX, dir=str(directory))
        temporary = Path(name)
        with os.fdopen(descriptor, "wb") as stream:
            os.chmod(temporary, 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if expected_revision is None:
            # A recovery write replaces unreadable bytes, but never a document
            # from a newer build: this build cannot know what it means.
            try:
                _load_resolved(resolved, known_ids)
            except DockPinStateError as exc:
                if exc.code == FUTURE_VERSION:
                    raise
        else:
            current, _ = _load_resolved(resolved, known_ids)
            if current.revision != expected_revision:
                raise _refusal(
                    STALE_VERSION,
                    "dock pin state was written by another caller")
        os.replace(str(temporary), str(resolved))
        temporary = None
        _fsync_dir(directory)
    except DockPinStateError:
        raise
    except OSError as exc:
        raise _refusal(WRITE_FAILED,
                       "could not persist dock pin state") from exc
    finally:
        if temporary is not None:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:  # pragma: no cover - best-effort cleanup
                pass


def write_order(path, items, *, root, expected_revision, known_ids=None,
                replace_corrupt=False):
    """Atomically replace one order if the caller still holds the latest write.

    ``expected_revision`` is the ``revision`` of the order the caller read (0
    for an absent file). If the stored document has moved on, the write is
    refused with ``stale_version`` and nothing is modified; the caller may
    re-read and retry. Every other refusal leaves the stored bytes identical.
    """
    if (type(expected_revision) is not int
            or not 0 <= expected_revision <= MAX_REVISION):
        raise _refusal(INVALID_EXPECTED_REVISION,
                       "expected revision must be a non-negative int")
    known = _known_set(known_ids)
    validated = _validate_items(items, known)
    current, _ = _load(path, root, known, replace_corrupt=replace_corrupt)
    if expected_revision != current.revision:
        raise _refusal(STALE_VERSION,
                       "dock pin state was written by another caller")
    if current.revision >= MAX_REVISION:
        raise _refusal(REVISION_EXHAUSTED, "dock pin revision is exhausted")
    revision = current.revision + 1
    payload = _encode(validated, revision)
    _atomic_write(
        path,
        root,
        payload,
        expected_revision=None if replace_corrupt else expected_revision,
        known_ids=known,
    )
    return PinOrder(items=validated, version=FORMAT_VERSION, revision=revision)


class DockPinStore:
    """One atomic, per-profile store for the ordered pinned applications.

    ``root`` is mandatory: a trusted, existing caller-owned directory. The
    constructor never creates directories and never writes; only a successful
    pin, unpin or move saves. Read failures and corrupt state start empty, and
    a document from a newer build is reported as ``FUTURE`` and is never
    rewritten by this instance.
    """

    def __init__(self, path, root=None):
        if root is None:
            raise DockPinPersistenceError("dock pin state root is mandatory")
        self._path, self._root = _resolve(root, path)
        self._document_version = None
        self._order = PinOrder()
        self._status = STATUS_ABSENT
        self._reload()

    @classmethod
    def for_user(cls, root, user):
        """Bind one isolated store to ``user`` under a trusted ``root``."""
        return cls(state_path_for_user(root, user), root=root)

    @property
    def path(self):
        return self._path

    @property
    def status(self):
        """``OK``, ``ABSENT``, ``CORRUPT`` or ``FUTURE`` for the last read."""
        return self._status

    @property
    def document_version(self):
        """Format version reported by a preserved future document, else None."""
        return self._document_version

    @property
    def revision(self):
        """The write revision this instance last read or wrote."""
        return self._order.revision

    @property
    def state(self):
        return _pins.PinnedItems(items=self._order.items)

    def snapshot(self):
        """Immutable tuple of pinned identifiers in display order."""
        return self._order.items

    def reload(self):
        """Re-read from disk, modelling a host restart."""
        self._reload()
        return self.state

    def _reload(self):
        self._document_version = None
        try:
            order, status = _load(self._path, self._root, None)
        except DockPinStateError as exc:
            self._order = PinOrder()
            if exc.code == FUTURE_VERSION:
                self._status = STATUS_FUTURE
                self._document_version = exc.version
            else:
                self._status = STATUS_CORRUPT
            return
        except (DockPinPersistenceError, OSError, ValueError):
            self._order = PinOrder()
            self._status = STATUS_CORRUPT
            return
        self._order = order
        self._status = status

    def _commit(self, items):
        if self._status == STATUS_FUTURE:
            raise _refusal(
                FUTURE_VERSION,
                "dock pin state was written by a newer build",
                version=self._document_version)
        previous = self._order
        try:
            self._order = write_order(
                self._path,
                list(items),
                root=self._root,
                expected_revision=previous.revision,
                replace_corrupt=self._status == STATUS_CORRUPT,
            )
        except Exception:
            self._order = previous
            raise
        self._status = STATUS_OK
        self._document_version = None
        return True

    def pin(self, app_id):
        """Append one pin. Duplicates and over-cap adds are no-ops."""
        _checked_id(app_id)
        current = self._order.items
        try:
            updated = _pins.add(_pins.PinnedItems(items=current), app_id)
        except ValueError as exc:
            raise DockPinPersistenceError("invalid dock pin identifier") from exc
        if updated.items == current:
            return False
        return self._commit(updated.items)

    def unpin(self, app_id):
        """Remove one pin. A missing identifier is an idempotent no-op."""
        _checked_id(app_id)
        current = self._order.items
        try:
            updated = _pins.remove(_pins.PinnedItems(items=current), app_id)
        except ValueError as exc:
            raise DockPinPersistenceError("invalid dock pin identifier") from exc
        if updated.items == current:
            return False
        return self._commit(updated.items)

    def move(self, app_id, target_index):
        """Persist a clamped reorder of one existing pin."""
        _checked_id(app_id)
        current = self._order.items
        try:
            updated = _pins.move(_pins.PinnedItems(items=current),
                                 app_id, target_index)
        except ValueError as exc:
            raise DockPinPersistenceError("invalid dock pin move") from exc
        if updated.items == current:
            return False
        return self._commit(updated.items)
