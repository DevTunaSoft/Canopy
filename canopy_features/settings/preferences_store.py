"""Atomic, schema-versioned Classic preferences in the user's XDG config tree.

The store is deliberately small and boring: one bounded JSON document at
``$XDG_CONFIG_HOME/canopy/preferences.json`` (falling back to
``~/.config/canopy/preferences.json``), replaced with a temp file in the same
directory, an fsync and :func:`os.replace`. A crash can therefore never leave a
half-written document, and a save interrupted between the write and the
replace leaves the previous document intact.

Design rules:

* Every persisted key is declared in :data:`SCHEMA` with an exact value type,
  an optional set of accepted values and a default. Values of the wrong type
  read back as the declared default instead of crashing the panel.
* The document is versioned (``SCHEMA_VERSION``) and the version is written on
  every save. A document written before the version field existed carries no
  ``version``: it is read as version 1 and migrated in memory, without
  rewriting the file until the next successful save.
* A document from a future schema is never rewritten. The store degrades to
  defaults plus an "unsupported schema version" disclosure and refuses writes,
  so an older build cannot silently discard a newer build's settings.
* Unknown preference keys are preserved verbatim across a read-modify-write
  and reported through :meth:`PreferencesStore.preserved_keys` and a status
  record, but the store never invents one: a fresh file contains only the keys
  that were actually set, and an absent key reads back as its documented
  default.
* Bounds are enforced on read and on write: document bytes, key count and
  UTF-8 key length, plus exact value types, so a hostile or damaged file is
  neither materialized nor silently reinterpreted.
* A corrupt or oversized document is moved aside to a bounded quarantine
  (``preferences.json.corrupt``, ``.corrupt.1`` ... at most
  :data:`MAX_QUARANTINE_COPIES`) before defaults are used. The last document
  that decoded successfully is kept as one backup (``preferences.json.bak``)
  and rejected bytes never overwrite it. Every failure is reported as one
  :class:`StatusRecord` naming the failure and the exact path, so a broken
  file is never lost or reset without a record.
* Decisions are pure functions (:func:`decode_document`,
  :func:`encode_document`, :func:`apply_change`, :func:`resolve_config_home`)
  so the interesting behaviour is testable without touching a disk. Only
  :class:`PreferencesStore` performs I/O.

:class:`PreferencesStore` also exposes the adapter shape consumed by
``prototype/classic/SettingsPanel.qml``: ``view(key)``, ``setPreference(key,
value)``, ``lastError()`` and ``reload()``. A host registers it once; the panel
never opens files itself.
"""
from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

__all__ = [
    "APP_DIR",
    "BACKUP_SUFFIX",
    "FILE_NAME",
    "MAX_DOCUMENT_BYTES",
    "MAX_EXTRA_KEYS",
    "MAX_KEY_BYTES",
    "MAX_QUARANTINE_COPIES",
    "MAX_RECORDS",
    "QUARANTINE_SUFFIX",
    "RECORD_BACKUP_FAILED",
    "RECORD_UNKNOWN_KEYS",
    "RECORD_WRITE_FAILED",
    "SCHEMA",
    "SCHEMA_VERSION",
    "STATUS_CORRUPT",
    "STATUS_MIGRATED",
    "STATUS_MISSING",
    "STATUS_OK",
    "STATUS_OVERSIZED",
    "STATUS_UNREADABLE",
    "STATUS_UNSUPPORTED_VERSION",
    "StatusRecord",
    "TEMP_PREFIX",
    "TEMP_SUFFIX",
    "Field",
    "LoadResult",
    "PreferenceError",
    "PreferencesStore",
    "apply_change",
    "decode_document",
    "default_store_path",
    "encode_document",
    "resolve_config_home",
]

SCHEMA_VERSION = 1
APP_DIR = "canopy"
FILE_NAME = "preferences.json"
# A complete document is a few hundred bytes. The cap keeps a hostile or
# damaged file from being materialized in memory and bounds the backup.
MAX_DOCUMENT_BYTES = 8192
# At most this many unknown keys survive a round trip, and no key (declared or
# unknown) may be longer than this many UTF-8 bytes.
MAX_EXTRA_KEYS = 32
MAX_KEY_BYTES = 64
MAX_QUARANTINE_COPIES = 3
# Status records describe one load or write; the list never grows unchecked.
MAX_RECORDS = 4
QUARANTINE_SUFFIX = ".corrupt"
BACKUP_SUFFIX = ".bak"
TEMP_PREFIX = ".preferences-"
TEMP_SUFFIX = ".tmp"

STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_MIGRATED = "migrated"
STATUS_CORRUPT = "corrupt"
STATUS_OVERSIZED = "oversized"
STATUS_UNREADABLE = "unreadable"
STATUS_UNSUPPORTED_VERSION = "unsupported_version"

RECORD_UNKNOWN_KEYS = "unknown_keys"
RECORD_WRITE_FAILED = "write_failed"
RECORD_BACKUP_FAILED = "backup_failed"

DISCLOSURE_SAVED = (
    "Saved in the XDG config directory; approved preview visuals do not change"
)
DISCLOSURE_NO_CONTRACT = "Unavailable — no persisted preference contract"
DISCLOSURE_READ_ONLY = "Unavailable — preferences file is read-only"
DISCLOSURE_UNSUPPORTED = (
    "Unavailable — preferences file has an unsupported schema version"
)
DISCLOSURE_UNREADABLE = "Unavailable — preferences file could not be read"
DISCLOSURE_WRITE_FAILED = "Unavailable — could not save preference"
DISCLOSURE_OVERSIZED = "Unavailable — preferences file exceeds the size limit"
DISCLOSURE_MIGRATED = "Read an unversioned preferences file as schema 1"

# Titles mirror the Classic panel so a host adapter can render a row without
# inventing label text. Keys outside the schema are known panel rows but have
# no durable contract yet.
_TITLES = MappingProxyType({
    "reduced_motion": "Reduced motion",
    "theme": "Appearance",
    "launcher_grid_density": "Launcher density",
    "network": "Network",
    "audio": "Sound",
    "power": "Power",
    "session": "Session",
    "shell_pack": "Shell pack",
    "notifications": "Notifications",
})


class PreferenceError(ValueError):
    """Invalid key, invalid value or invalid preference document."""


@dataclass(frozen=True)
class Field:
    """One declared preference: exact type, optional choices and a default."""

    default: object
    choices: tuple = ()
    kind: type = str

    def accepts(self, value):
        if type(value) is not self.kind:
            return False
        return not self.choices or value in self.choices


SCHEMA = MappingProxyType({
    "reduced_motion": Field("unset", ("unset", "full", "reduce"), str),
    "theme": Field("system", ("system", "light", "dark"), str),
})


def defaults():
    """Return a fresh, mutable mapping of every declared default."""
    return {key: field.default for key, field in SCHEMA.items()}


def resolve_config_home(env=None, home=None):
    """Return the XDG config home without creating or inspecting anything.

    ``XDG_CONFIG_HOME`` is honoured only when it is an absolute path, as the
    XDG base-directory spec requires; a relative or non-text value is ignored
    and ``~/.config`` is used. Both inputs are injectable for tests.
    """
    environ = os.environ if env is None else env
    home_path = Path.home() if home is None else Path(home)
    chosen = environ.get("XDG_CONFIG_HOME") if isinstance(
        environ, Mapping) else None
    if isinstance(chosen, str) and chosen and "\x00" not in chosen:
        candidate = Path(chosen)
        if candidate.is_absolute():
            return Path(os.path.normpath(str(candidate)))
    return Path(os.path.normpath(str(home_path / ".config")))


def default_store_path(env=None, home=None):
    """Return the per-user store path: ``<config home>/canopy/preferences.json``."""
    return resolve_config_home(env=env, home=home) / APP_DIR / FILE_NAME


@dataclass(frozen=True)
class StatusRecord:
    """One bounded account of a load or write outcome.

    ``code`` is a fixed ASCII token (a status constant or a ``RECORD_*``
    token), ``detail`` is printable ASCII, ``path`` is the exact file the
    record is about, and ``keys`` names the preserved unknown keys an
    ``unknown_keys`` record reports. No file content ever reaches a record.
    """

    code: str
    detail: str
    path: str
    keys: tuple = ()


@dataclass(frozen=True)
class LoadResult:
    """Pure outcome of decoding one document.

    ``values`` always contains exactly the schema keys (invalid entries are
    replaced by their declared default). ``present`` records which declared
    keys the file actually carried, so a later write never invents a key the
    user never set. ``extras`` holds unknown keys found in the file, preserved
    for the next write. ``migrated`` is True when the document carried no
    schema version and was read as the current version in memory; ``reason``
    is the fixed token naming why a rejected document was rejected.
    ``writable`` is False whenever rewriting the file would destroy
    information the store cannot understand.
    """

    values: Mapping
    extras: Mapping
    status: str
    writable: bool
    repaired: bool
    present: frozenset = frozenset()
    migrated: bool = False
    reason: str = ""


def _no_duplicates(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise PreferenceError("duplicate key in preference document")
        seen[key] = value
    return seen


def _reject_constant(value):
    raise PreferenceError("invalid JSON constant in preference document")


def _key_bytes(key):
    """UTF-8 byte length of a string key, or None when it is not encodable.

    A lone surrogate decodes from an escaped JSON key but cannot be encoded as
    UTF-8, so the caller must treat it as invalid instead of raising.
    """
    try:
        return len(key.encode("utf-8", "strict"))
    except UnicodeError:
        return None


def _key_problem(key):
    """Return a fixed rejection token for an unusable key, else ''."""
    if type(key) is not str:
        return "invalid_key"
    size = _key_bytes(key)
    if size is None:
        return "invalid_key"
    if size > MAX_KEY_BYTES:
        return "key_too_long"
    return ""


def _result(status, *, writable, reason=""):
    return LoadResult(
        values=MappingProxyType(defaults()),
        extras=MappingProxyType({}),
        status=status,
        writable=writable,
        repaired=False,
        reason=reason,
    )


def _corrupt(reason):
    return _result(STATUS_CORRUPT, writable=True, reason=reason)


def _shape(document):
    """Return ``(reason, status, stored, migrated)`` for a decoded document.

    A document carrying ``version`` must use the current wrapper exactly. A
    document without ``version`` is a pre-versioning document: either a bare
    mapping of preference keys, or a wrapper whose version was omitted. Both
    are read as the current schema in memory; the file itself is not touched
    until the next successful save writes the version.
    """
    if "version" in document:
        if set(document) - {"version", "values"}:
            return "unknown_wrapper_key", None, None, False
        version = document["version"]
        if type(version) is not int:
            return "invalid_version", None, None, False
        if version > SCHEMA_VERSION:
            return "", STATUS_UNSUPPORTED_VERSION, None, False
        if version != SCHEMA_VERSION:
            return "invalid_version", None, None, False
        stored = document.get("values", {})
        if not isinstance(stored, dict):
            return "invalid_values", None, None, False
        return "", None, stored, False
    if "values" in document:
        # A wrapper whose version was dropped by an older writer. Any other
        # field makes the intended shape ambiguous.
        if set(document) - {"values"}:
            return "unknown_wrapper_key", None, None, False
        stored = document["values"]
        if not isinstance(stored, dict):
            return "invalid_values", None, None, False
        return "", None, stored, True
    return "", None, document, True


def decode_document(raw):
    """Decode bounded bytes into a :class:`LoadResult`; never raise on content.

    Structural damage (not UTF-8, not JSON, duplicate keys, non-object root,
    unknown wrapper fields, an unusable key) yields ``STATUS_CORRUPT`` with a
    fixed ``reason``. A well-formed document carrying a future integer schema
    version yields ``STATUS_UNSUPPORTED_VERSION`` with ``writable=False``. A
    document with no version yields ``STATUS_MIGRATED`` and is read as the
    current version in memory. A single wrong-typed value only repairs that
    key.
    """
    if isinstance(raw, (bytearray, memoryview)):
        raw = bytes(raw)
    if not isinstance(raw, bytes):
        raise PreferenceError("preference document must be bytes")
    try:
        text = raw.decode("utf-8", "strict")
    except UnicodeError:
        return _corrupt("invalid_utf8")
    try:
        document = json.loads(
            text,
            object_pairs_hook=_no_duplicates,
            parse_constant=_reject_constant,
        )
    except PreferenceError:
        return _corrupt("duplicate_key")
    except (ValueError, TypeError):
        return _corrupt("invalid_json")

    if not isinstance(document, dict):
        return _corrupt("not_an_object")

    reason, status, stored, migrated = _shape(document)
    if reason:
        return _corrupt(reason)
    if status is not None:
        return _result(status, writable=False, reason="future_version")

    values = defaults()
    extras = {}
    repaired = False
    present = set()
    for key, value in stored.items():
        problem = _key_problem(key)
        if problem:
            return _corrupt(problem)
        field = SCHEMA.get(key)
        if field is None:
            if len(extras) >= MAX_EXTRA_KEYS:
                return _corrupt("too_many_keys")
            extras[key] = value
            continue
        if field.accepts(value):
            values[key] = value
            present.add(key)
        else:
            repaired = True
    return LoadResult(
        values=MappingProxyType(values),
        extras=MappingProxyType(extras),
        status=STATUS_MIGRATED if migrated else STATUS_OK,
        writable=True,
        repaired=repaired,
        present=frozenset(present),
        migrated=migrated,
    )


def encode_document(values, extras=None, keys=None):
    """Encode selected schema values plus preserved unknown keys.

    ``values`` must be an exact mapping of schema keys to accepted values.
    ``keys`` selects which declared keys are written (default: all); the store
    passes only the keys the file already carried plus the one just changed, so
    a default is never invented on disk. ``extras`` may only contain keys
    outside the schema, each within :data:`MAX_KEY_BYTES`. The result is
    deterministic UTF-8 JSON with non-ASCII text kept readable and always
    carries ``SCHEMA_VERSION``.
    """
    if not isinstance(values, Mapping):
        raise PreferenceError("preference values must be a mapping")
    extras = {} if extras is None else extras
    if not isinstance(extras, Mapping):
        raise PreferenceError("preserved keys must be a mapping")
    if set(values) - set(SCHEMA):
        raise PreferenceError("unexpected preference key")
    if keys is None:
        keys = tuple(SCHEMA)
    else:
        if isinstance(keys, (str, bytes)) or not hasattr(keys, "__iter__"):
            raise PreferenceError("selected keys must be an iterable")
        keys = tuple(keys)
        if any(type(key) is not str or key not in SCHEMA for key in keys):
            raise PreferenceError("selected keys must be declared keys")
        if len(set(keys)) != len(keys):
            raise PreferenceError("duplicate selected key")
    merged = {}
    for key, value in extras.items():
        if type(key) is not str or key in SCHEMA:
            raise PreferenceError("preserved key is not an unknown string key")
        size = _key_bytes(key)
        if size is None:
            raise PreferenceError("preserved key is not encodable")
        if size > MAX_KEY_BYTES:
            raise PreferenceError("preserved key is too long")
        merged[key] = value
    if len(merged) > MAX_EXTRA_KEYS:
        raise PreferenceError("too many preserved keys")
    for key in keys:
        if key not in values:
            raise PreferenceError("missing schema key")
        if not SCHEMA[key].accepts(values[key]):
            raise PreferenceError("schema value has the wrong type or choice")
        merged[key] = values[key]
    document = {"version": SCHEMA_VERSION, "values": merged}
    try:
        payload = json.dumps(
            document, sort_keys=True, ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PreferenceError("preference document is not encodable") from exc
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise PreferenceError("preference document exceeds the size bound")
    return payload + b"\n"


def apply_change(values, key, value):
    """Return a new values mapping with one validated change applied."""
    if type(key) is not str or key not in SCHEMA:
        raise PreferenceError("unknown preference key")
    if not SCHEMA[key].accepts(value):
        raise PreferenceError("unsupported preference value")
    if not isinstance(values, Mapping):
        raise PreferenceError("preference values must be a mapping")
    updated = defaults()
    for name in SCHEMA:
        if name in values:
            if not SCHEMA[name].accepts(values[name]):
                raise PreferenceError("current preference value is invalid")
            updated[name] = values[name]
    updated[key] = value
    return updated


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


def _atomic_replace(source, target):
    """One indirection over :func:`os.replace` so a test can interrupt it."""
    os.replace(source, target)


def _write_temp(payload, directory):
    """Write ``payload`` to a fresh, fsynced temp file in ``directory``."""
    descriptor, temp_name = tempfile.mkstemp(
        prefix=TEMP_PREFIX, suffix=TEMP_SUFFIX, dir=str(directory))
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.chmod(temp_path, 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            os.unlink(str(temp_path))
        except OSError:
            pass
        raise
    return temp_path


def _write_backup(target):
    """Keep one copy of the current good document beside it, atomically.

    Returns False when a copy could not be kept. The copy is produced through
    the same temp-file-plus-replace path, so an interruption can never leave a
    truncated backup: the previous backup stays valid.
    """
    backup = Path(str(target) + BACKUP_SUFFIX)
    try:
        if target.stat().st_size > MAX_DOCUMENT_BYTES:
            return False
        data = target.read_bytes()
    except OSError:
        return False
    try:
        temp_path = _write_temp(data, target.parent)
    except OSError:
        return False
    replaced = False
    try:
        _atomic_replace(str(temp_path), str(backup))
        replaced = True
    except OSError:
        return False
    finally:
        if not replaced:
            try:
                os.unlink(str(temp_path))
            except OSError:
                pass
    return True


def _write_and_replace(payload, target):
    """Write ``payload`` beside ``target`` and atomically replace it.

    Returns True when the previous document is safe (it was backed up, or
    there was none), False when a backup was expected but could not be kept.
    """
    target = Path(target)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    existed = target.is_file()
    temp_path = _write_temp(payload, target.parent)
    try:
        backed_up = _write_backup(target) if existed else True
        _atomic_replace(str(temp_path), str(target))
        temp_path = None
        _fsync_directory(target.parent)
    finally:
        if temp_path is not None:
            try:
                os.unlink(str(temp_path))
            except OSError:
                pass
    return backed_up


class PreferencesStore:
    """One bounded preference document with an atomic, verified save path.

    ``writer`` is injectable solely so tests can simulate an unwritable
    directory or an interrupted replace without weakening the production
    temp-file-and-rename path. ``reload()`` re-reads the file so a panel opened
    after an external change displays the current value.
    """

    def __init__(self, path=None, *, env=None, home=None, writer=None):
        if path is None:
            path = default_store_path(env=env, home=home)
        self.path = Path(path)
        self._writer = _write_and_replace if writer is None else writer
        self._values = defaults()
        self._extras = {}
        self._persisted_keys = set()
        self._status = STATUS_MISSING
        self._writable = True
        self._last_error = ""
        self._reason = ""
        self._records = ()
        self._load()

    # -- read side -------------------------------------------------------
    def _load(self):
        self._values = defaults()
        self._extras = {}
        self._persisted_keys = set()
        self._last_error = ""
        self._reason = ""
        self._records = ()
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            self._status = STATUS_MISSING
            self._writable = True
            return
        except OSError:
            self._status = STATUS_UNREADABLE
            self._writable = False
            self._last_error = DISCLOSURE_UNREADABLE
            self._records = (self._record(
                STATUS_UNREADABLE, "preferences file could not be read"),)
            return
        if len(raw) > MAX_DOCUMENT_BYTES:
            self._status = STATUS_OVERSIZED
            self._last_error = DISCLOSURE_OVERSIZED
            quarantined = self._quarantine()
            self._writable = quarantined
            self._records = (self._record(
                STATUS_OVERSIZED,
                "preferences file exceeds the size limit"
                if quarantined else
                "preferences file exceeds the size limit and was kept"),)
            return
        result = decode_document(raw)
        self._status = result.status
        self._values = dict(result.values)
        self._extras = dict(result.extras)
        self._persisted_keys = set(result.present)
        self._writable = result.writable
        self._reason = result.reason
        records = []
        if result.status == STATUS_CORRUPT:
            self._last_error = "Unavailable — corrupt preferences file quarantined"
            self._writable = self._quarantine()
            records.append(self._record(
                STATUS_CORRUPT,
                "corrupt preferences document (%s)" % (
                    result.reason or "invalid_content")))
        elif result.status == STATUS_UNSUPPORTED_VERSION:
            self._last_error = DISCLOSURE_UNSUPPORTED
            records.append(self._record(
                STATUS_UNSUPPORTED_VERSION,
                "preferences file has a future schema version"))
        elif result.status == STATUS_MIGRATED:
            records.append(self._record(STATUS_MIGRATED, DISCLOSURE_MIGRATED))
        unknown = self._unknown_keys_record()
        if unknown is not None:
            records.append(unknown)
        self._records = tuple(records[:MAX_RECORDS])

    def _record(self, code, detail, keys=()):
        return StatusRecord(code, detail, str(self.path), tuple(keys))

    def _unknown_keys_record(self):
        if not self._extras:
            return None
        keys = tuple(sorted(self._extras))
        return self._record(
            RECORD_UNKNOWN_KEYS,
            "preserved %d unknown preference key(s)" % len(keys),
            keys,
        )

    def _quarantine_path(self, index):
        suffix = QUARANTINE_SUFFIX if index == 0 else "%s.%d" % (
            QUARANTINE_SUFFIX, index)
        return Path(str(self.path) + suffix)

    def _quarantine(self):
        """Move a rejected document aside, keeping at most three snapshots.

        The successful-save backup (``.bak``) is deliberately not touched: it
        keeps the last document that decoded, never the rejected bytes.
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
            self._last_error = (
                "Unavailable — corrupt preferences file could not be quarantined")
            return False
        return True

    def get(self, key):
        """Return the stored value of a declared key (default if unset)."""
        if type(key) is not str or key not in SCHEMA:
            raise PreferenceError("unknown preference key")
        return self._values.get(key, SCHEMA[key].default)

    def values(self):
        """Immutable snapshot of all declared values."""
        return MappingProxyType(dict(self._values))

    def extras(self):
        """Immutable snapshot of preserved unknown keys."""
        return MappingProxyType(dict(self._extras))

    def preserved_keys(self):
        """Sorted names of the unknown keys this document keeps across saves."""
        return tuple(sorted(self._extras))

    def status_records(self):
        """Tuple of :class:`StatusRecord` describing the last load or write."""
        return self._records

    def report(self):
        """Immutable summary: status, reason, path, records, preserved keys."""
        return MappingProxyType({
            "status": self._status,
            "reason": self._reason,
            "path": str(self.path),
            "records": self._records,
            "preserved_keys": self.preserved_keys(),
            "backup_path": str(self.backup_path),
            "has_backup": self.has_backup(),
        })

    @property
    def backup_path(self):
        """Path of the single backup of the last successfully decoded file."""
        return Path(str(self.path) + BACKUP_SUFFIX)

    def has_backup(self):
        try:
            return self.backup_path.is_file()
        except OSError:
            return False

    @property
    def status(self):
        return self._status

    @property
    def last_error(self):
        """Most recent failure reason, or an empty string."""
        return self._last_error

    # -- write side ------------------------------------------------------
    def set(self, key, value):
        """Persist one accepted value; return False (never raise) on I/O.

        Invalid keys and values raise :class:`PreferenceError` because they are
        caller bugs, not storage failures.
        """
        updated = apply_change(self._values, key, value)
        if self._values.get(key) == value:
            return True
        if not self._writable:
            self._last_error = self._status_disclosure()
            return False
        previous = dict(self._values)
        previous_keys = set(self._persisted_keys)
        self._values = updated
        self._persisted_keys.add(key)
        try:
            backup_ok = self._save()
        except OSError:
            self._values = previous
            self._persisted_keys = previous_keys
            self._last_error = DISCLOSURE_WRITE_FAILED
            self._records = (self._record(
                RECORD_WRITE_FAILED,
                "preferences file could not be written"),)
            return False
        except PreferenceError as exc:
            self._values = previous
            self._persisted_keys = previous_keys
            self._last_error = str(exc) or DISCLOSURE_WRITE_FAILED
            self._records = (self._record(
                RECORD_WRITE_FAILED,
                "preferences file was refused by the document bounds"),)
            return False
        self._last_error = ""
        self._status = STATUS_OK
        self._reason = ""
        records = []
        if backup_ok is False:
            records.append(self._record(
                RECORD_BACKUP_FAILED,
                "previous preferences file could not be backed up"))
        unknown = self._unknown_keys_record()
        if unknown is not None:
            records.append(unknown)
        self._records = tuple(records[:MAX_RECORDS])
        return True

    def _save(self):
        payload = encode_document(self._values, self._extras,
                                  self._persisted_keys)
        return self._writer(payload, self.path)

    def reload(self):
        """Re-read the document from disk (used when the panel opens)."""
        self._load()

    # -- panel adapter ---------------------------------------------------
    def view(self, key):
        """Renderable row for the Classic settings panel."""
        if type(key) is not str:
            raise PreferenceError("preference key must be a string")
        title = _TITLES.get(key, "Unknown")
        if key not in SCHEMA:
            return {
                "key": key,
                "title": title,
                "value": "",
                "available": False,
                "disclosure": DISCLOSURE_NO_CONTRACT,
                "source": "preferences_store",
            }
        available = self._writable
        return {
            "key": key,
            "title": title,
            "value": self._values[key] if available else "",
            "available": available,
            "disclosure": (DISCLOSURE_SAVED if available
                           else (self._last_error or self._status_disclosure())),
            "source": "preferences_store",
        }

    def snapshot(self):
        """Immutable mapping of every declared key to its panel view."""
        return MappingProxyType({key: self.view(key) for key in SCHEMA})

    def setPreference(self, key, value):
        """QML-friendly set: False plus a bounded reason, never an exception."""
        try:
            return self.set(key, value)
        except PreferenceError as exc:
            message = str(exc)
            self._last_error = (
                message if message.startswith("Unavailable — ") else
                "Unavailable — " + message)
            return False

    def lastError(self):
        """Bounded, printable-ASCII reason for the last refused or failed save."""
        reason = self._last_error
        if isinstance(reason, str):
            reason = reason.replace("\u2014", "-")
        if (not isinstance(reason, str) or not reason
                or len(reason) > 96
                or any(ord(char) < 0x20 or ord(char) > 0x7e
                       for char in reason)):
            return DISCLOSURE_WRITE_FAILED.replace("\u2014", "-")
        return reason

    def _status_disclosure(self):
        if self._status == STATUS_UNSUPPORTED_VERSION:
            return DISCLOSURE_UNSUPPORTED
        if self._status == STATUS_UNREADABLE:
            return DISCLOSURE_UNREADABLE
        if self._status == STATUS_OVERSIZED:
            return DISCLOSURE_OVERSIZED
        if not self._writable:
            return DISCLOSURE_READ_ONLY
        return DISCLOSURE_SAVED
