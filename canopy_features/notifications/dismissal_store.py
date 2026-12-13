"""Durable, bounded notification dismissals keyed by a stable identity.

The Classic notification centre can dismiss a row, but until now that decision
lived only in the QML model: a restart brought every dismissed notification
back. This module persists the decision in the user's XDG *state* tree
(``$XDG_STATE_HOME/canopy/notifications/dismissals.json``, falling back to
``~/.local/state/...``) so a restart no longer forgets.

Design rules
------------

* **One identity, not two.** :func:`notification_identity` is a thin adapter
  over :func:`canopy_features.notifications.panel_model.panel_identity`, which
  is the single canonical derivation: a domain-tagged, length-framed SHA-256
  hex digest of the host row's ``id``. This module keeps the historical name
  for callers but derives nothing itself.

  The earlier scheme here hashed ``app``, ``summary``, ``body``, ``timestamp``
  and ``sequence``. It was retired because it could not be reconciled with the
  panel: the panel holds a snapshot row and no producer ordinal, so it can
  only key on the row id; and a content digest changes on a re-delivery with
  a fresh timestamp or on any sender text edit, which returns a row the user
  had dismissed. The id names the event, so it survives both.

  Because the digest is opaque, a caller that passes any other 64-hex value
  records an entry no row will ever claim. :meth:`DismissalStore.unmatched`
  reports exactly those entries against the live identities, so a foreign
  identity surfaces as a count instead of silent resurrection.

* **Bound.** At most :data:`MAX_ENTRIES` (500) decisions are kept, oldest
  first-in first-out. A re-delivery never inflates the file, and a hostile
  stream simply evicts the oldest decision. The document itself is capped at
  :data:`MAX_DOCUMENT_BYTES`.

* **One atomic document.** Every change writes a temp file beside the target
  and :func:`os.replace` swaps it in, with the file fsynced first. A crash
  leaves the previous complete document, never a half-written one.

* **Schema versioned.** The document carries
  ``{"version": 1, "entries": [...]}``. An unsupported (newer or unknown)
  version is never rewritten: the store
  degrades to "no remembered dismissals", reports the reason and refuses writes
  so an older build cannot silently discard a newer one's data.

* **Damage is contained.** A corrupt or oversized file is moved aside to a
  bounded quarantine (``dismissals.json.corrupt``, ``.corrupt.1`` ... at most
  :data:`MAX_QUARANTINE_COPIES`) and the store starts empty. Quarantine failure
  makes the store read-only instead of overwriting bytes it could not preserve.

* **Pure decisions, thin I/O.** :func:`decode_document`,
  :func:`encode_document`, :func:`apply_dismiss`, :func:`apply_prune`,
  :func:`is_remembered` and :func:`resolve_state_home` are pure and touch no
  disk; the whole decision set is testable without I/O. Only
  :class:`DismissalStore` reads and writes, and its ``writer`` argument is
  injectable so a read-only directory can be simulated without weakening the
  production temp-file-and-rename path.

* **No clock, process or network.** These decisions never call ``time``,
  ``datetime``, ``subprocess``, a shell, a socket or the network. The caller
  supplies every ordering value.

``prune(older_than)`` accepts either ordering value the caller controls:

* an integer ``sequence`` horizon forgets entries whose recorded sequence is
  strictly below it;
* a ``timestamp`` string forgets entries whose recorded timestamp sorts
  strictly before it, using the same lexicographic rule the notification
  centre already uses for its newest-first order.

Timestamps are opaque and never parsed. An entry stored without the relevant
value is kept, because forgetting a dismissal makes a notification reappear.

This is a pure Python store. It draws no pixels, starts no daemon and does not
connect the notification centre: wiring the panel to it remains a separate,
host-owned step.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from canopy_features.notifications.panel_model import panel_identity

__all__ = [
    "APP_DIR",
    "FILE_NAME",
    "MAX_BODY_CHARS",
    "MAX_DOCUMENT_BYTES",
    "MAX_ENTRIES",
    "MAX_QUARANTINE_COPIES",
    "MAX_SEQUENCE",
    "MAX_SUMMARY_CHARS",
    "MAX_TIMESTAMP_CHARS",
    "MAX_APP_CHARS",
    "QUARANTINE_SUFFIX",
    "SCHEMA_VERSION",
    "STATUS_CORRUPT",
    "STATUS_MISSING",
    "STATUS_OK",
    "STATUS_OVERSIZED",
    "STATUS_UNREADABLE",
    "STATUS_UNSUPPORTED_VERSION",
    "SUBDIR",
    "DismissalDocument",
    "DismissalEntry",
    "DismissalIdentityError",
    "DismissalStore",
    "DismissalStoreError",
    "apply_dismiss",
    "apply_prune",
    "apply_rekey",
    "decode_document",
    "default_store_path",
    "encode_document",
    "is_remembered",
    "notification_identity",
    "resolve_state_home",
    "unmatched_entries",
]

SCHEMA_VERSION = 1
_IDENTITY_RE = re.compile(r"[0-9a-f]{64}\Z")

APP_DIR = "canopy"
SUBDIR = "notifications"
FILE_NAME = "dismissals.json"

# 500 entries at the worst-case id/timestamp/sequence size stay well under the
# document cap; the cap stops a hostile file from being materialized at all.
MAX_ENTRIES = 500
MAX_DOCUMENT_BYTES = 131_072
MAX_QUARANTINE_COPIES = 3
QUARANTINE_SUFFIX = ".corrupt"
TEMP_PREFIX = ".dismissals-"
TEMP_SUFFIX = ".tmp"

# Mirrors the Classic notification-centre model's accepted field bounds.
MAX_APP_CHARS = 64
MAX_SUMMARY_CHARS = 120
MAX_BODY_CHARS = 280
MAX_TIMESTAMP_CHARS = 64
MAX_SEQUENCE = 2**63 - 1

STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_CORRUPT = "corrupt"
STATUS_OVERSIZED = "oversized"
STATUS_UNREADABLE = "unreadable"
STATUS_UNSUPPORTED_VERSION = "unsupported_version"

ERROR_READ = "Unavailable - dismissal file could not be read"
ERROR_OVERSIZED = "Unavailable - dismissal file exceeds the size limit"
ERROR_CORRUPT = "Unavailable - corrupt dismissal file quarantined"
ERROR_CORRUPT_UNMOVED = (
    "Unavailable - corrupt dismissal file could not be quarantined")
ERROR_UNSUPPORTED = (
    "Unavailable - dismissal file has an unsupported schema version")
ERROR_WRITE = "Unavailable - dismissals cannot be saved"
ERROR_READ_ONLY = "Unavailable - dismissal store is read-only"


class DismissalIdentityError(ValueError):
    """A notification field or sequence does not fit the identity contract."""


class DismissalStoreError(ValueError):
    """A store argument or document violates the dismissal contract."""


def _bounded_text(value, limit, label, *, nonempty):
    """Validate one panel-compatible text field without encoding surprises."""
    if type(value) is not str:
        raise DismissalIdentityError("%s must be a string" % label)
    if nonempty and not value:
        raise DismissalIdentityError("%s must not be empty" % label)
    if len(value) > limit:
        raise DismissalIdentityError("%s is too long" % label)
    for char in value:
        code = ord(char)
        if code < 32 or code == 127:
            raise DismissalIdentityError("%s contains a control character"
                                         % label)
        if 0xD800 <= code <= 0xDFFF:
            raise DismissalIdentityError("%s contains a surrogate" % label)
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise DismissalIdentityError("%s is not encodable" % label) from None
    return value


def _validate_sequence(sequence):
    if type(sequence) is not int or not 0 <= sequence <= MAX_SEQUENCE:
        raise DismissalIdentityError(
            "sequence must be an integer in 0..%d" % MAX_SEQUENCE)
    return sequence


def _valid_stored_timestamp(value):
    """True for ``None`` or one bounded timestamp string."""
    if value is None:
        return True
    if type(value) is not str or len(value) > MAX_TIMESTAMP_CHARS:
        return False
    for char in value:
        code = ord(char)
        if code < 32 or code == 127 or 0xD800 <= code <= 0xDFFF:
            return False
    return True


def notification_identity(host_id):
    """Return the one canonical identity for a notification host id.

    This is an adapter, not a second scheme: it delegates straight to
    :func:`canopy_features.notifications.panel_model.panel_identity` and adds
    no hashing of its own. ``None`` is the canonical refusal for an id that
    cannot identify a notification; it is never replaced by a fallback digest,
    because a fallback would be an identity the panel cannot reproduce.

    The retired signature took ``(app, summary, body, timestamp, sequence)``
    and hashed them. Those fields are presentation and ordering data: they
    change on a sender edit or a re-delivery and they are not derivable by a
    panel that only holds a snapshot row, so that digest could never be
    honoured. Callers should pass the round's ``id``.
    """
    return panel_identity(host_id)


def is_identity(value):
    """True when ``value`` is exactly one lowercase SHA-256 hex digest."""
    return type(value) is str and _IDENTITY_RE.fullmatch(value) is not None


def _validate_identity(identity):
    if not is_identity(identity):
        raise DismissalIdentityError("identity must be 64 lowercase hex")
    return identity


@dataclass(frozen=True)
class DismissalEntry:
    """One remembered decision: identity plus optional prune watermarks."""

    identity: str
    sequence: object = None
    timestamp: object = None

    def as_dict(self):
        return {"id": self.identity, "sequence": self.sequence,
                "timestamp": self.timestamp}


@dataclass(frozen=True)
class DismissalDocument:
    """Pure outcome of decoding one bounded document."""

    entries: tuple
    status: str
    writable: bool
    repaired: bool


def _no_duplicates(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise DismissalStoreError("duplicate key in dismissal document")
        seen[key] = value
    return seen


def _reject_constant(value):
    raise DismissalStoreError("invalid JSON constant in dismissal document")


def _corrupt():
    return DismissalDocument((), STATUS_CORRUPT, True, False)


def _unsupported():
    return DismissalDocument((), STATUS_UNSUPPORTED_VERSION, False, False)


def decode_document(raw):
    """Decode bounded bytes into a :class:`DismissalDocument`; no I/O.

    Structural damage (not JSON, duplicate keys, non-object root, unknown
    wrapper keys, a malformed entry, an invalid identity) is ``corrupt`` and
    the caller quarantines the bytes. Another integer schema version is
    ``unsupported_version`` with ``writable=False``. A well-formed file over
    :data:`MAX_ENTRIES` is trimmed to its newest entries and marked repaired;
    duplicate identities are collapsed to their first (oldest) occurrence.
    """
    if isinstance(raw, (bytearray, memoryview)):
        raw = bytes(raw)
    if not isinstance(raw, bytes):
        raise DismissalStoreError("dismissal document must be bytes")
    try:
        document = json.loads(
            raw.decode("utf-8", "strict"),
            object_pairs_hook=_no_duplicates,
            parse_constant=_reject_constant,
        )
    except DismissalStoreError:
        return _corrupt()
    except (UnicodeError, ValueError, TypeError, RecursionError):
        return _corrupt()

    if not isinstance(document, dict):
        return _corrupt()
    if set(document) - {"version", "entries"}:
        return _corrupt()
    version = document.get("version")
    if type(version) is not int:
        return _corrupt()
    if version != SCHEMA_VERSION:
        return _unsupported()
    stored = document.get("entries")
    if not isinstance(stored, list):
        return _corrupt()

    entries = []
    seen = set()
    repaired = False
    for record in stored:
        if (not isinstance(record, dict)
                or set(record) != {"id", "sequence", "timestamp"}):
            return _corrupt()
        identity = record["id"]
        sequence = record["sequence"]
        timestamp = record["timestamp"]
        if not is_identity(identity):
            return _corrupt()
        if sequence is not None:
            if type(sequence) is not int or not 0 <= sequence <= MAX_SEQUENCE:
                return _corrupt()
        if not _valid_stored_timestamp(timestamp):
            return _corrupt()
        if identity in seen:
            repaired = True
            continue
        seen.add(identity)
        entries.append(DismissalEntry(identity, sequence, timestamp))

    if len(entries) > MAX_ENTRIES:
        entries = entries[-MAX_ENTRIES:]
        repaired = True
    return DismissalDocument(
        tuple(entries), STATUS_OK, True, repaired)


def _validate_entries(entries):
    if isinstance(entries, (str, bytes)) or entries is None:
        raise DismissalStoreError("entries must be an iterable of entries")
    checked = []
    seen = set()
    try:
        iterator = iter(entries)
    except TypeError:
        raise DismissalStoreError(
            "entries must be an iterable of entries") from None
    for entry in iterator:
        if not isinstance(entry, DismissalEntry):
            raise DismissalStoreError("entries must contain DismissalEntry")
        if not is_identity(entry.identity):
            raise DismissalStoreError(
                "entry identity must be 64 lowercase hex")
        if entry.sequence is not None:
            _validate_sequence(entry.sequence)
        if not _valid_stored_timestamp(entry.timestamp):
            raise DismissalStoreError("entry timestamp is invalid")
        if entry.identity not in seen:
            seen.add(entry.identity)
            checked.append(entry)
    return checked


def _encode_checked(checked):
    """Encode validated, unique, bounded entries (internal fast path)."""
    document = {
        "version": SCHEMA_VERSION,
        "entries": [entry.as_dict() for entry in checked],
    }
    try:
        payload = json.dumps(
            document, sort_keys=True, ensure_ascii=True,
            separators=(",", ":"),
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise DismissalStoreError(
            "dismissal document is not encodable") from exc
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise DismissalStoreError("dismissal document exceeds the size bound")
    return payload + b"\n"


def encode_document(entries):
    """Encode decisions as bounded, deterministic UTF-8 JSON; no I/O.

    The newest :data:`MAX_ENTRIES` unique decisions are written, oldest first.
    Never emits more than the bound, even if a caller hands over more.
    """
    checked = _validate_entries(entries)
    if len(checked) > MAX_ENTRIES:
        checked = checked[-MAX_ENTRIES:]
    return _encode_checked(checked)


def is_remembered(entries, identity):
    """Purely test whether ``identity`` is present in ``entries``."""
    _validate_identity(identity)
    return any(entry.identity == identity for entry in entries)


def apply_dismiss(entries, identity, sequence=None, timestamp=None,
                  max_entries=MAX_ENTRIES):
    """Return a new bounded tuple with one decision remembered; no I/O.

    A duplicate identity is a no-op (a retransmission must not inflate the
    file or refresh its position). Beyond the bound the oldest decisions are
    evicted first.
    """
    _validate_identity(identity)
    if sequence is not None:
        _validate_sequence(sequence)
    if timestamp is not None:
        _bounded_text(
            timestamp, MAX_TIMESTAMP_CHARS, "timestamp", nonempty=False)
    if type(max_entries) is not int or not 1 <= max_entries <= MAX_ENTRIES:
        raise DismissalStoreError("invalid entry bound")
    current = _validate_entries(entries)
    if any(entry.identity == identity for entry in current):
        return tuple(current)
    current.append(DismissalEntry(identity, sequence, timestamp))
    return tuple(current[-max_entries:])


def _prune_keeps(entry, older_than):
    """Pure predicate shared by :func:`apply_prune` and the store."""
    if type(older_than) is int:
        return entry.sequence is None or entry.sequence >= older_than
    # Lexicographic, exactly like the panel's newest-first ordering. An empty
    # timestamp means "the caller did not report one" and is never pruned.
    return (entry.timestamp is None or entry.timestamp == ""
            or entry.timestamp >= older_than)


def apply_prune(entries, older_than):
    """Return a new tuple without decisions older than ``older_than``.

    ``older_than`` is an integer sequence horizon or a timestamp string
    supplied by the caller. A decision is forgotten only when its recorded
    value exists and sorts strictly below the horizon; undated entries are
    kept.
    """
    if type(older_than) is int:
        if not 0 <= older_than <= MAX_SEQUENCE:
            raise DismissalStoreError(
                "older_than must be an integer in 0..%d" % MAX_SEQUENCE)
    elif type(older_than) is str:
        try:
            _bounded_text(
                older_than, MAX_TIMESTAMP_CHARS, "older_than",
                nonempty=False)
        except DismissalIdentityError as exc:
            raise DismissalStoreError(str(exc)) from None
    else:
        raise DismissalStoreError(
            "older_than must be an integer or timestamp string")
    return tuple(
        entry for entry in _validate_entries(entries)
        if _prune_keeps(entry, older_than))


def _validate_live_identities(live_identities):
    """Validate the set of identities the caller says are live right now.

    Accepts any iterable of identities; each must be one 64-hex digest. A
    string or bytes object is rejected as a container so one digest is not
    read as sixty-four single-character identities.
    """
    if isinstance(live_identities, (str, bytes, bytearray)) \
            or live_identities is None:
        raise DismissalStoreError(
            "live identities must be an iterable of identities")
    try:
        iterator = iter(live_identities)
    except TypeError:
        raise DismissalStoreError(
            "live identities must be an iterable of identities") from None
    checked = set()
    for identity in iterator:
        if not is_identity(identity):
            raise DismissalStoreError(
                "live identity must be 64 lowercase hex")
        checked.add(identity)
    return checked


def unmatched_entries(entries, live_identities):
    """Return decisions no live row claims, oldest first; no I/O.

    "Live" is the set of canonical identities the caller can currently derive
    from its rows. Anything else in the store was written under an identity
    that no row will present again - a foreign or retired digest - so counting
    it is how a mismatch surfaces instead of a row quietly reappearing.
    """
    checked = _validate_entries(entries)
    live = _validate_live_identities(live_identities)
    return tuple(entry for entry in checked if entry.identity not in live)


def apply_rekey(entries, old_identity, new_identity):
    """Return entries with ``old_identity`` re-keyed to ``new_identity``.

    The decision, its eviction position and its prune watermarks are kept;
    only the digest changes. This is the migration path for a store written
    under the retired content digest: a caller that still holds the old and
    the new identity rewrites the entry in place. Re-keying onto an identity
    already present collapses the two to one entry (the first occurrence
    wins), matching the loader's duplicate rule.
    """
    _validate_identity(old_identity)
    _validate_identity(new_identity)
    checked = _validate_entries(entries)
    if old_identity == new_identity:
        return tuple(checked)
    updated = []
    for entry in checked:
        if entry.identity == old_identity:
            if any(other.identity == new_identity for other in checked):
                continue
            updated.append(DismissalEntry(
                new_identity, entry.sequence, entry.timestamp))
        else:
            updated.append(entry)
    return tuple(updated)


def resolve_state_home(env=None, home=None):
    """Return the XDG state home without creating or inspecting anything.

    ``XDG_STATE_HOME`` is honoured only when it is an absolute path, as the XDG
    base-directory spec requires; a relative or non-text value is ignored and
    ``~/.local/state`` is used. Both inputs are injectable for tests.
    """
    environ = os.environ if env is None else env
    home_path = Path.home() if home is None else Path(home)
    chosen = environ.get("XDG_STATE_HOME") if isinstance(
        environ, Mapping) else None
    if isinstance(chosen, str) and chosen and "\x00" not in chosen:
        candidate = Path(chosen)
        if candidate.is_absolute():
            return Path(os.path.normpath(str(candidate)))
    return Path(os.path.normpath(str(home_path / ".local" / "state")))


def default_store_path(env=None, home=None):
    """Return ``<state home>/canopy/notifications/dismissals.json``."""
    return (resolve_state_home(env=env, home=home) / APP_DIR / SUBDIR
            / FILE_NAME)


def _fsync_directory(path):
    """Best-effort directory fsync so the rename is durable (POSIX only)."""
    if os.name == "nt":
        return
    try:
        descriptor = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _write_and_replace(payload, target):
    """Write ``payload`` beside ``target`` and atomically replace it."""
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=TEMP_PREFIX, suffix=TEMP_SUFFIX, dir=str(target.parent))
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.chmod(temp_path, 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temp_path), str(target))
        temp_path = None
        _fsync_directory(target.parent)
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


class DismissalStore:
    """One bounded dismissal document with an atomic, verified save path.

    ``writer`` is injectable solely so tests can simulate an unwritable
    directory or an interrupted replace without weakening the production
    temp-file-and-rename path. All decisions are validated before any I/O and
    rolled back in memory when a save fails, so the store never reports a
    dismissal it did not persist.
    """

    def __init__(self, path=None, *, env=None, home=None, writer=None):
        if path is None:
            path = default_store_path(env=env, home=home)
        self.path = Path(path)
        self._writer = _write_and_replace if writer is None else writer
        self._entries = ()
        self._identities = set()
        self._status = STATUS_MISSING
        self._writable = True
        self._last_error = ""
        self._load()

    # -- read side -------------------------------------------------------
    def _load(self):
        self._entries = ()
        self._identities = set()
        self._status = STATUS_MISSING
        self._writable = True
        self._last_error = ""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return
        except OSError:
            self._status = STATUS_UNREADABLE
            self._writable = False
            self._last_error = ERROR_READ
            return
        if len(raw) > MAX_DOCUMENT_BYTES:
            self._status = STATUS_OVERSIZED
            self._last_error = ERROR_OVERSIZED
            self._writable = self._quarantine()
            return
        result = decode_document(raw)
        self._status = result.status
        self._entries = result.entries
        self._identities = {entry.identity for entry in result.entries}
        self._writable = result.writable
        if result.status == STATUS_CORRUPT:
            self._last_error = ERROR_CORRUPT
            self._writable = self._quarantine()
        elif result.status == STATUS_UNSUPPORTED_VERSION:
            self._last_error = ERROR_UNSUPPORTED

    def _quarantine_path(self, index):
        suffix = QUARANTINE_SUFFIX if index == 0 else "%s.%d" % (
            QUARANTINE_SUFFIX, index)
        return Path(str(self.path) + suffix)

    def _quarantine(self):
        """Move a rejected document aside, keeping at most three snapshots.

        Returns False when the file cannot be moved, so the caller refuses to
        overwrite bytes it could not preserve.
        """
        try:
            newest = self._quarantine_path(MAX_QUARANTINE_COPIES - 1)
            if newest.exists():
                os.unlink(str(newest))
            for index in range(MAX_QUARANTINE_COPIES - 1, 0, -1):
                older = self._quarantine_path(index - 1)
                if older.exists():
                    os.replace(str(older), str(self._quarantine_path(index)))
            os.replace(str(self.path), str(self._quarantine_path(0)))
        except OSError:
            self._last_error = ERROR_CORRUPT_UNMOVED
            return False
        return True

    @property
    def status(self):
        return self._status

    @property
    def writable(self):
        return self._writable

    @property
    def last_error(self):
        """Most recent failure reason, or an empty string."""
        return self._last_error

    def __len__(self):
        return len(self._entries)

    def entries(self):
        """Immutable decisions in eviction order (oldest first)."""
        return tuple(self._entries)

    def is_dismissed(self, identity):
        """True when this exact identity is remembered."""
        _validate_identity(identity)
        return identity in self._identities

    def unmatched(self, live_identities):
        """Return remembered decisions no live row claims; oldest first.

        ``live_identities`` is the set of canonical identities the caller can
        derive from the rows it is about to draw. Every returned entry was
        recorded under a digest that no current row presents, so it can never
        hide anything; a non-empty result is the signal that a dismissal was
        written under a foreign identity. ``status`` is not consulted: a
        damaged store already reports itself.
        """
        return unmatched_entries(self._entries, live_identities)

    def unmatched_count(self, live_identities):
        """Return how many remembered decisions no live row claims."""
        return len(self.unmatched(live_identities))

    # -- write side ------------------------------------------------------
    def dismiss(self, identity, *, sequence=None, timestamp=None):
        """Remember one decision; return False (never raise) on I/O failure.

        An invalid identity, sequence or timestamp raises
        :class:`DismissalIdentityError` because it is a caller bug, not a
        storage failure. A duplicate identity returns True without rewriting
        the file.
        """
        _validate_identity(identity)
        if sequence is not None:
            _validate_sequence(sequence)
        if timestamp is not None:
            _bounded_text(
                timestamp, MAX_TIMESTAMP_CHARS, "timestamp", nonempty=False)
        if identity in self._identities:
            return True
        if not self._writable:
            self._last_error = self._status_error()
            return False
        previous = self._entries
        previous_identities = self._identities
        entries = previous + (DismissalEntry(identity, sequence, timestamp),)
        if len(entries) > MAX_ENTRIES:
            entries = entries[-MAX_ENTRIES:]
        self._entries = entries
        self._identities = {entry.identity for entry in entries}
        try:
            self._save()
        except (OSError, DismissalStoreError):
            self._entries = previous
            self._identities = previous_identities
            self._last_error = ERROR_WRITE
            return False
        self._status = STATUS_OK
        self._last_error = ""
        return True

    def rekey(self, old_identity, new_identity):
        """Migrate one remembered decision from an old digest to the new one.

        Returns True when the document now remembers ``new_identity`` (whether
        or not it had to change), and False only when ``old_identity`` is not
        remembered or the save failed. An invalid identity raises
        :class:`DismissalIdentityError`; a read-only store returns False and
        sets :attr:`last_error`. The entry keeps its position and prune
        watermarks, so migrating a store written under the retired content
        digest does not reorder or refresh any decision.
        """
        _validate_identity(old_identity)
        _validate_identity(new_identity)
        if old_identity not in self._identities:
            return new_identity in self._identities
        updated = apply_rekey(self._entries, old_identity, new_identity)
        if len(updated) == len(self._entries) \
                and all(a.identity == b.identity
                        for a, b in zip(updated, self._entries)):
            return True
        if not self._writable:
            self._last_error = self._status_error()
            return False
        previous = self._entries
        previous_identities = self._identities
        self._entries = updated
        self._identities = {entry.identity for entry in updated}
        try:
            self._save()
        except (OSError, DismissalStoreError):
            self._entries = previous
            self._identities = previous_identities
            self._last_error = ERROR_WRITE
            return False
        self._status = STATUS_OK
        self._last_error = ""
        return True

    def prune(self, older_than):
        """Forget decisions older than the caller's sequence or timestamp.

        Returns the number of decisions actually forgotten; 0 also means "none
        matched" or "the write failed", so callers that care read
        :attr:`last_error`.
        """
        if type(older_than) is int:
            if not 0 <= older_than <= MAX_SEQUENCE:
                raise DismissalStoreError(
                    "older_than must be an integer in 0..%d" % MAX_SEQUENCE)
        elif type(older_than) is str:
            try:
                _bounded_text(
                    older_than, MAX_TIMESTAMP_CHARS, "older_than",
                    nonempty=False)
            except DismissalIdentityError as exc:
                raise DismissalStoreError(str(exc)) from None
        else:
            raise DismissalStoreError(
                "older_than must be an integer or timestamp string")
        updated = tuple(
            entry for entry in self._entries
            if _prune_keeps(entry, older_than))
        removed = len(self._entries) - len(updated)
        if removed == 0:
            return 0
        if not self._writable:
            self._last_error = self._status_error()
            return 0
        previous = self._entries
        previous_identities = self._identities
        self._entries = updated
        self._identities = {entry.identity for entry in updated}
        try:
            self._save()
        except (OSError, DismissalStoreError):
            self._entries = previous
            self._identities = previous_identities
            self._last_error = ERROR_WRITE
            return 0
        self._status = STATUS_OK
        self._last_error = ""
        return removed

    def reload(self):
        """Re-read the document from disk (when the panel opens)."""
        self._load()

    def _save(self):
        # Entries are validated on the way in and on load, so the store takes
        # the internal fast path instead of re-validating 500 identities on
        # every save in a hostile stream.
        self._writer(_encode_checked(self._entries), self.path)

    def _status_error(self):
        if self._status == STATUS_UNREADABLE:
            return ERROR_READ
        if self._status == STATUS_UNSUPPORTED_VERSION:
            return ERROR_UNSUPPORTED
        if self._status == STATUS_OVERSIZED:
            return ERROR_OVERSIZED
        if self._status == STATUS_CORRUPT:
            return self._last_error or ERROR_CORRUPT
        return ERROR_READ_ONLY
