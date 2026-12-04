"""Durable, bounded store for the notification-centre dismissals.

The centre is model-driven: :class:`NotificationPanelModel` hides any row whose
identity the dismissal handle reports as dismissed. Until now that decision
lived only in memory, so a restart resurrected every cleared row and the dock
badge (#955) counted it again. This module persists the decision.

Design rules
------------

* **Keyed by identity, never by position or title.** The store remembers only
  opaque identity strings; it never sees, stores or compares a title, body,
  position or timestamp. A re-delivered notification with the same identity
  stays dismissed; a different notification that happens to share a title does
  not. The document on disk therefore contains no user-visible text at all.

* **Everything is bounded.** At most :data:`MAX_IDENTITIES` (512) identities
  are kept, an identity longer than :data:`MAX_IDENTITY_BYTES` (128 UTF-8
  bytes) is refused, and a document larger than :data:`MAX_DOCUMENT_BYTES`
  (128 KiB) is refused before it is parsed. 512 is 2.5 times the panel's
  public 200-row window: a session that clears the whole window still leaves
  room for the previous two sessions, which is what stops the restart from
  resurrecting recent dismissals, while 512 * (128 + ~16) bytes stays well
  inside the 128 KiB read bound. The bound is a hard refusal, not an eviction:
  reaching it raises :data:`CODE_STORE_FULL` instead of silently forgetting an
  older dismissal and resurrecting that row later.

* **Damage is refused and reported, never reset.** A corrupt, oversized,
  unreadable or future-schema document leaves the file untouched, reports
  ``status`` plus a named error code, and refuses every read and write. It is
  never "repaired" by writing an empty file over the user's evidence, and it
  is never quarantined behind the user's back. A path that cannot be written
  degrades to an in-memory store with :data:`CODE_PATH_UNWRITABLE`, so the
  session keeps working and the caller can say why persistence is off.

* **Prune only at construction.** ``__init__`` accepts ``known_identities``,
  the identities of the rows the live snapshot still knows. Identities outside
  that set are removed and the result is persisted once, before the store is
  handed out. There is deliberately no way to prune by identity later: the
  panel-handle ``prune(older_than)`` refuses any horizon that would change
  state with :data:`CODE_PRUNE_MIDSESSION`, so a prune cannot run between a
  render and the click that dismisses a row. ``prune(0)`` - the horizon
  :class:`NotificationPanelModel` passes at its own construction - is a
  verified no-op.

* **Every failure is a named code.** :class:`DismissalStoreError` always
  carries one of the documented ``CODE_*`` values. No mutating method returns
  a half-applied result: a write either lands atomically (temporary file,
  fsync, ``os.replace``) or the store degrades and the method reports it.

* **Badge read state.** :meth:`DismissalStore.is_read` is the exact
  ``read_state`` contract of ``badge_model.build_badge`` (#955): the store can
  be passed as ``read_state=`` unchanged, and a dismissed identity is read.

The store never imports Qt, starts a process, opens a socket or reads the
clock. Only :meth:`DismissalStore.dismiss` writes, and only the one file.

Run the contract tests with::

    python -m unittest tests.test_c100_notification_dismissal_store -v
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

__all__ = [
    "CODE_CORRUPT_DOCUMENT",
    "CODE_DOCUMENT_TOO_LARGE",
    "CODE_EMPTY_KNOWN_SET",
    "CODE_IDENTITY_TOO_LONG",
    "CODE_INVALID_ARGUMENT",
    "CODE_INVALID_HORIZON",
    "CODE_INVALID_IDENTITY",
    "CODE_INVALID_KNOWN_SET",
    "CODE_INVALID_LIMIT",
    "CODE_INVALID_PATH",
    "CODE_PATH_UNWRITABLE",
    "CODE_PRUNE_MIDSESSION",
    "CODE_STORE_DEGRADED",
    "CODE_STORE_FULL",
    "CODE_UNREADABLE",
    "CODE_UNSUPPORTED_VERSION",
    "CODE_WRITE_FAILED",
    "DEFAULT_FILE_NAME",
    "DismissalStore",
    "DismissalStoreError",
    "MAX_DOCUMENT_BYTES",
    "MAX_IDENTITIES",
    "MAX_IDENTITY_BYTES",
    "MAX_KNOWN_IDENTITIES",
    "MAX_SEQUENCE",
    "SCHEMA_VERSION",
    "STATUS_CORRUPT",
    "STATUS_MISSING",
    "STATUS_OK",
    "STATUS_OVERSIZED",
    "STATUS_UNREADABLE",
    "STATUS_UNSUPPORTED_VERSION",
    "decode_document",
    "default_store_path",
    "encode_document",
]

# The document schema this build writes and the only one it reads.
SCHEMA_VERSION = 1

# Hard bounds. See the module docstring for the 512-entry justification.
MAX_IDENTITIES = 512
MAX_IDENTITY_BYTES = 128
MAX_KNOWN_IDENTITIES = MAX_IDENTITIES
MAX_DOCUMENT_BYTES = 131_072
MAX_SEQUENCE = 2 ** 63 - 1

DEFAULT_FILE_NAME = "dismissals.json"

STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_CORRUPT = "corrupt"
STATUS_OVERSIZED = "oversized"
STATUS_UNREADABLE = "unreadable"
STATUS_UNSUPPORTED_VERSION = "unsupported_version"

# Named failure codes. One code per condition; the message never carries
# notification text, only a bound or an error class name.
CODE_INVALID_IDENTITY = "invalid_identity"
CODE_IDENTITY_TOO_LONG = "identity_too_long"
CODE_STORE_FULL = "store_full"
CODE_CORRUPT_DOCUMENT = "corrupt_document"
CODE_DOCUMENT_TOO_LARGE = "document_too_large"
CODE_UNSUPPORTED_VERSION = "unsupported_version"
CODE_UNREADABLE = "unreadable"
CODE_PATH_UNWRITABLE = "path_unwritable"
CODE_WRITE_FAILED = "write_failed"
CODE_STORE_DEGRADED = "store_degraded"
CODE_PRUNE_MIDSESSION = "prune_after_construction"
CODE_INVALID_HORIZON = "invalid_prune_horizon"
CODE_EMPTY_KNOWN_SET = "empty_known_set"
CODE_INVALID_KNOWN_SET = "invalid_known_set"
CODE_INVALID_LIMIT = "invalid_identity_limit"
CODE_INVALID_PATH = "invalid_path"
CODE_INVALID_ARGUMENT = "invalid_argument"

_DAMAGED_STATUSES = frozenset({
    STATUS_CORRUPT,
    STATUS_OVERSIZED,
    STATUS_UNREADABLE,
    STATUS_UNSUPPORTED_VERSION,
})
_HEALTHY_STATUSES = frozenset({STATUS_OK, STATUS_MISSING})
_UNSAFE_CODES = frozenset(range(0, 32)) | {127}


class DismissalStoreError(ValueError):
    """A dismissal operation failed for one named reason.

    ``code`` is always one of the module's ``CODE_*`` values. ``detail`` is a
    short ASCII note that never contains notification text.
    """

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__("%s: %s" % (code, detail) if detail else code)

    def __str__(self):
        if self.detail:
            return "%s: %s" % (self.code, self.detail)
        return self.code


def _error(code, detail=""):
    return DismissalStoreError(code, detail)


# -- identity validation -------------------------------------------------
def _validate_identity(value):
    """Return ``value`` when it is a usable identity, else raise.

    An identity is a non-empty string of at most 128 UTF-8 bytes with no
    control characters and no lone surrogates. It is compared exactly; no
    case folding, trimming or Unicode normalisation happens, because a
    different spelling is a different notification.
    """
    if type(value) is not str or not value:
        raise _error(CODE_INVALID_IDENTITY,
                     "identity must be a non-empty string")
    try:
        raw = value.encode("utf-8")
    except UnicodeError:
        raise _error(CODE_INVALID_IDENTITY,
                     "identity is not encodable") from None
    if len(raw) > MAX_IDENTITY_BYTES:
        raise _error(CODE_IDENTITY_TOO_LONG,
                     "identity exceeds %d UTF-8 bytes" % MAX_IDENTITY_BYTES)
    for char in value:
        code = ord(char)
        if code in _UNSAFE_CODES or 0xD800 <= code <= 0xDFFF:
            raise _error(CODE_INVALID_IDENTITY,
                         "identity contains an unsafe character")
    return value


def _normalise_known(known):
    """Validate the construction-time prune input into a frozenset or None."""
    if known is None:
        return None
    if isinstance(known, (str, bytes, bytearray)):
        raise _error(CODE_INVALID_KNOWN_SET,
                     "known identities must be a collection, not a string")
    try:
        values = list(known)
    except TypeError:
        raise _error(CODE_INVALID_KNOWN_SET,
                     "known identities must be a collection") from None
    if not values:
        # An empty live set is indistinguishable from a snapshot that has not
        # loaded yet; wiping every dismissal on that signal would resurrect
        # rows on the next real render, so it is refused instead.
        raise _error(CODE_EMPTY_KNOWN_SET,
                     "an empty known set cannot be told apart from an "
                     "unloaded snapshot")
    if len(values) > MAX_KNOWN_IDENTITIES:
        raise _error(CODE_INVALID_KNOWN_SET,
                     "at most %d known identities are accepted"
                     % MAX_KNOWN_IDENTITIES)
    return frozenset(_validate_identity(value) for value in values)


# -- path handling -------------------------------------------------------
def _default_state_home(env, home):
    """Return the XDG state home, honouring an absolute ``XDG_STATE_HOME``."""
    environ = os.environ if env is None else env
    try:
        state_home = environ.get("XDG_STATE_HOME")
    except AttributeError:
        state_home = None
    if type(state_home) is str and state_home and os.path.isabs(state_home):
        return Path(state_home)
    base = Path(home) if home is not None else Path.home()
    return base / ".local" / "state"


def default_store_path(*, env=None, home=None):
    """Return ``<state home>/canopy/notifications/dismissals.json``."""
    return (_default_state_home(env, home) / "canopy" / "notifications"
            / DEFAULT_FILE_NAME)


def _resolve_path(path, env, home):
    if path is None:
        return default_store_path(env=env, home=home)
    try:
        raw = os.fspath(path)
    except TypeError:
        raise _error(CODE_INVALID_PATH,
                     "path must be a string or path-like object") from None
    if type(raw) is bytes:
        raise _error(CODE_INVALID_PATH, "path must not be bytes")
    if type(raw) is not str or not raw:
        raise _error(CODE_INVALID_PATH, "path must be a non-empty string")
    if "\x00" in raw:
        raise _error(CODE_INVALID_PATH, "path must not contain NUL")
    return Path(raw)


# -- document codec ------------------------------------------------------
def _reject_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("duplicate document key")
        seen[key] = value
    return seen


def _reject_constant(_value):
    raise ValueError("non-finite number in document")


def _corrupt(reason):
    return _error(CODE_CORRUPT_DOCUMENT, reason)


def decode_document(raw):
    """Return the stored identities in order, or raise a named error.

    A document is exactly ``{"version": 1, "identities": [...]}``. Anything
    else is corrupt; a version newer than :data:`SCHEMA_VERSION` is
    ``unsupported_version`` and must never be rewritten by this build.
    """
    if type(raw) is not bytes:
        raise _corrupt("document is not bytes")
    if not raw:
        raise _corrupt("document is empty")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _corrupt("document is not UTF-8") from None
    try:
        document = json.loads(text,
                              object_pairs_hook=_reject_duplicate_keys,
                              parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise _corrupt("document is not valid JSON") from None
    if not isinstance(document, dict):
        raise _corrupt("document root is not an object")
    if set(document) != {"version", "identities"}:
        raise _corrupt("document has unexpected members")
    version = document["version"]
    if type(version) is not int:
        raise _corrupt("document version is not an integer")
    if version > SCHEMA_VERSION:
        raise _error(CODE_UNSUPPORTED_VERSION,
                     "document version %d is newer than %d"
                     % (version, SCHEMA_VERSION))
    if version != SCHEMA_VERSION:
        raise _corrupt("document version is not supported")
    identities = document["identities"]
    if not isinstance(identities, list):
        raise _corrupt("identities is not a list")
    if len(identities) > MAX_IDENTITIES:
        raise _corrupt("identities exceeds the entry bound")
    ordered = []
    seen = set()
    total = 0
    for value in identities:
        try:
            identity = _validate_identity(value)
        except DismissalStoreError:
            raise _corrupt("identities contains an invalid entry") from None
        if identity in seen:
            raise _corrupt("identities contains a duplicate")
        total += len(identity.encode("utf-8"))
        if total > MAX_DOCUMENT_BYTES:
            raise _corrupt("identities exceeds the document bound")
        seen.add(identity)
        ordered.append(identity)
    return tuple(ordered)


def encode_document(identities):
    """Return the canonical ASCII bytes for one ordered identity sequence.

    Every entry is validated exactly as the read path validates it, so this
    function can never produce a document that :func:`decode_document` would
    refuse.
    """
    values = list(identities)
    if len(values) > MAX_IDENTITIES:
        raise _error(CODE_STORE_FULL,
                     "at most %d identities fit one document"
                     % MAX_IDENTITIES)
    checked = []
    seen = set()
    for value in values:
        identity = _validate_identity(value)
        if identity in seen:
            raise _error(CODE_INVALID_ARGUMENT,
                         "duplicate identity in one document")
        seen.add(identity)
        checked.append(identity)
    payload = json.dumps({"version": SCHEMA_VERSION, "identities": checked},
                         ensure_ascii=True, separators=(",", ":"))
    return (payload + "\n").encode("ascii")


# -- store ---------------------------------------------------------------
def _probe_parent(path):
    """Create the parent and prove it accepts a file, without touching ours."""
    parent = path.parent
    temp = None
    try:
        parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(
            prefix=".dismissals-probe-", suffix=".tmp", dir=str(parent))
        os.close(handle)
        os.unlink(temp)
        return True
    except OSError:
        if temp is not None:
            try:
                os.unlink(temp)
            except OSError:
                pass
        return False


class DismissalStore:
    """One durable dismissal document plus its bounded in-memory view.

    ``known_identities`` is the construction-time prune input: the identities
    the live snapshot still knows. When it is supplied, identities outside it
    are removed and the document is rewritten once, here. When it is ``None``
    nothing is pruned. When it is empty the store refuses, because an empty
    set cannot be told apart from a snapshot that has not loaded yet.

    ``status`` is the document state (``ok``/``missing``, or a damage state
    that is never rewritten). ``writable`` says whether a dismissal would
    reach the disk; an unwritable path keeps working in memory and reports
    :data:`CODE_PATH_UNWRITABLE` in ``last_error``.
    """

    def __init__(self, path=None, *, known_identities=None,
                 max_identities=MAX_IDENTITIES, env=None, home=None):
        if (type(max_identities) is not int
                or not 1 <= max_identities <= MAX_IDENTITIES):
            raise _error(CODE_INVALID_LIMIT,
                         "identity limit must be an integer in 1..%d"
                         % MAX_IDENTITIES)
        self._path = _resolve_path(path, env, home)
        self._max = max_identities
        self._status = STATUS_MISSING
        self._writable = True
        self._error = None
        self._identities = {}
        self._pruned = 0
        known = _normalise_known(known_identities)
        self._load()
        if self._status in _DAMAGED_STATUSES:
            self._writable = False
            return
        if not _probe_parent(self._path):
            self._writable = False
            self._error = _error(
                CODE_PATH_UNWRITABLE,
                "dismissal directory is not writable; dismissals last only "
                "for this session")
            return
        if known is not None:
            self._prune_at_construction(known)

    # -- construction ----------------------------------------------------
    def _load(self):
        """Read and decode the document, recording damage, not raising."""
        try:
            info = os.stat(self._path)
        except FileNotFoundError:
            self._status = STATUS_MISSING
            return
        except NotADirectoryError:
            # An ancestor is a regular file: nothing can exist here, and the
            # writability probe names the real failure.
            self._status = STATUS_MISSING
            return
        except OSError as exc:
            self._degrade(STATUS_UNREADABLE, CODE_UNREADABLE,
                          "dismissal file could not be read (%s)"
                          % type(exc).__name__)
            return
        if info.st_size > MAX_DOCUMENT_BYTES:
            self._degrade(STATUS_OVERSIZED, CODE_DOCUMENT_TOO_LARGE,
                          "dismissal file exceeds %d bytes"
                          % MAX_DOCUMENT_BYTES)
            return
        try:
            with open(self._path, "rb") as handle:
                raw = handle.read(MAX_DOCUMENT_BYTES + 1)
        except OSError as exc:
            self._degrade(STATUS_UNREADABLE, CODE_UNREADABLE,
                          "dismissal file could not be read (%s)"
                          % type(exc).__name__)
            return
        if len(raw) > MAX_DOCUMENT_BYTES:
            self._degrade(STATUS_OVERSIZED, CODE_DOCUMENT_TOO_LARGE,
                          "dismissal file exceeds %d bytes"
                          % MAX_DOCUMENT_BYTES)
            return
        try:
            identities = decode_document(raw)
        except DismissalStoreError as exc:
            status = (STATUS_UNSUPPORTED_VERSION
                      if exc.code == CODE_UNSUPPORTED_VERSION
                      else (STATUS_OVERSIZED
                            if exc.code == CODE_DOCUMENT_TOO_LARGE
                            else STATUS_CORRUPT))
            self._degrade(status, exc.code, exc.detail)
            return
        if len(identities) > self._max:
            raise _error(
                CODE_STORE_FULL,
                "document holds %d dismissals, above the limit %d"
                % (len(identities), self._max))
        self._identities = dict.fromkeys(identities)
        self._status = STATUS_OK

    def _degrade(self, status, code, detail):
        """Record one damage state; the file is left exactly as it was."""
        self._status = status
        self._writable = False
        self._error = _error(code, detail)
        self._identities = {}

    def _prune_at_construction(self, known):
        """Drop identities no live row knows, once, and persist the result."""
        unknown = [identity for identity in self._identities
                   if identity not in known]
        if not unknown or not self._writable:
            return
        original = dict(self._identities)
        for identity in unknown:
            del self._identities[identity]
        try:
            self._write()
        except DismissalStoreError as exc:
            # Never let memory disagree with the file it could not rewrite.
            self._identities = original
            self._writable = False
            self._error = exc
            return
        self._pruned = len(unknown)

    # -- writes ----------------------------------------------------------
    def _write(self):
        """Write the document atomically, or raise ``CODE_WRITE_FAILED``."""
        payload = encode_document(self._identities)
        if len(payload) > MAX_DOCUMENT_BYTES:
            raise _error(CODE_WRITE_FAILED,
                         "document would exceed %d bytes"
                         % MAX_DOCUMENT_BYTES)
        temp = None
        handle = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            handle, temp = tempfile.mkstemp(
                prefix=".dismissals-", suffix=".tmp",
                dir=str(self._path.parent))
            with os.fdopen(handle, "wb") as stream:
                handle = None
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, self._path)
            temp = None
            self._status = STATUS_OK
        except OSError as exc:
            raise _error(CODE_WRITE_FAILED,
                         "dismissal file could not be written (%s)"
                         % type(exc).__name__) from None
        finally:
            if handle is not None:
                try:
                    os.close(handle)
                except OSError:
                    pass
            if temp is not None:
                try:
                    os.unlink(temp)
                except OSError:
                    pass

    # -- reads -----------------------------------------------------------
    @property
    def path(self):
        return self._path

    @property
    def status(self):
        """``ok``/``missing`` for a usable document, or the damage state."""
        return self._status

    @property
    def writable(self):
        """True only when a dismissal would reach the disk."""
        return self._writable

    @property
    def last_error(self):
        """The last :class:`DismissalStoreError`, or ``None``."""
        return self._error

    @property
    def last_error_code(self):
        """The last named failure code, or an empty string."""
        return "" if self._error is None else self._error.code

    @property
    def pruned_count(self):
        """Identities removed by the construction-time prune."""
        return self._pruned

    @property
    def max_identities(self):
        return self._max

    def __len__(self):
        return len(self._identities)

    def identities(self):
        """The stored identities, oldest first; never a caller-owned list."""
        return tuple(self._identities)

    def _require_healthy(self):
        if self._status in _DAMAGED_STATUSES:
            raise _error(CODE_STORE_DEGRADED,
                         "dismissal document is %s and is never rewritten"
                         % self._status)

    def is_dismissed(self, identity):
        """True only when this exact identity is remembered."""
        identity = _validate_identity(identity)
        self._require_healthy()
        return identity in self._identities

    def is_read(self, identity):
        """The ``read_state`` a dismissed row answers to the dock badge.

        ``badge_model.build_badge`` accepts a provider with ``is_read`` and
        counts a row only when it is not read, so the store can be passed as
        ``read_state=`` unchanged. A degraded store raises instead of claiming
        every row is unread.
        """
        return self.is_dismissed(identity)

    # -- mutations -------------------------------------------------------
    def dismiss(self, identity, *, sequence=None, timestamp=None):
        """Remember one identity; True only when it is remembered on disk.

        Repeating a dismissal is idempotent and writes nothing. An unwritable
        store keeps the decision for this session and returns ``False``.
        """
        identity = _validate_identity(identity)
        self._require_healthy()
        if sequence is not None or timestamp is not None:
            raise _error(
                CODE_INVALID_ARGUMENT,
                "dismissal metadata is not stored; pruning is identity-based "
                "at construction")
        if identity in self._identities:
            return self._writable
        if len(self._identities) >= self._max:
            raise _error(CODE_STORE_FULL,
                         "at most %d dismissals are remembered" % self._max)
        self._identities[identity] = None
        if not self._writable:
            return False
        try:
            self._write()
        except DismissalStoreError as exc:
            self._writable = False
            self._error = exc
            return False
        self._error = None
        return True

    def prune(self, older_than):
        """The panel handle's prune entry point; only horizon zero is a no-op.

        Identity pruning belongs to construction (``known_identities``), so
        this method refuses every horizon that would change state. That is
        what keeps a prune from running between a render and a click and
        resurrecting the row the user just dismissed.
        """
        if type(older_than) is int:
            if older_than == 0:
                return 0
            if 0 < older_than <= MAX_SEQUENCE:
                raise _error(
                    CODE_PRUNE_MIDSESSION,
                    "identity pruning is construction-only; pass "
                    "known_identities to DismissalStore")
            raise _error(CODE_INVALID_HORIZON,
                         "prune horizon must be an integer in 0..%d"
                         % MAX_SEQUENCE)
        if type(older_than) is str:
            self._check_timestamp(older_than)
            raise _error(
                CODE_PRUNE_MIDSESSION,
                "identity pruning is construction-only; pass "
                "known_identities to DismissalStore")
        if isinstance(older_than, (set, frozenset, list, tuple)):
            raise _error(
                CODE_PRUNE_MIDSESSION,
                "identity pruning is construction-only; pass "
                "known_identities to DismissalStore")
        raise _error(CODE_INVALID_HORIZON,
                     "prune horizon must be an integer or timestamp")

    @staticmethod
    def _check_timestamp(value):
        if len(value) > 64:
            raise _error(CODE_INVALID_HORIZON, "prune horizon is too long")
        for char in value:
            code = ord(char)
            if code < 32 or code == 127 or 0xD800 <= code <= 0xDFFF:
                raise _error(CODE_INVALID_HORIZON,
                             "prune horizon contains an unsafe character")
        try:
            value.encode("utf-8")
        except UnicodeError:
            raise _error(CODE_INVALID_HORIZON,
                         "prune horizon is not encodable") from None
