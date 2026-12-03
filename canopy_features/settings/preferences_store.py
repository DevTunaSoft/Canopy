"""Atomic, schema-checked Classic preferences in the user's XDG config tree.

The store is deliberately small and boring: one bounded JSON document at
``$XDG_CONFIG_HOME/canopy/preferences.json`` (falling back to
``~/.config/canopy/preferences.json``), replaced atomically with a temp file
and :func:`os.replace` so a crash can never leave a half-written document.

Design rules:

* Every persisted key is declared in :data:`SCHEMA` with an exact value type,
  an optional set of accepted values and a default. Values of the wrong type
  read back as the declared default instead of crashing the panel.
* The document is versioned (``SCHEMA_VERSION``). A document from a future or
  unknown schema is never rewritten: the store degrades to defaults plus an
  "unsupported schema version" disclosure and refuses writes, so an older
  build cannot silently discard a newer build's settings.
* Unknown preference keys are preserved verbatim across a read-modify-write,
  but the store never invents one: a fresh file contains only the keys that
  were actually set.
* A corrupt or oversized document is moved aside to a bounded quarantine
  (``preferences.json.corrupt``, ``.corrupt.1`` ... at most
  :data:`MAX_QUARANTINE_COPIES`) before defaults are used. Failures are
  reported as short fixed reasons; no path or file content is exposed.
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
    "FILE_NAME",
    "MAX_DOCUMENT_BYTES",
    "MAX_EXTRA_KEYS",
    "MAX_QUARANTINE_COPIES",
    "QUARANTINE_SUFFIX",
    "SCHEMA",
    "SCHEMA_VERSION",
    "STATUS_CORRUPT",
    "STATUS_MISSING",
    "STATUS_OK",
    "STATUS_OVERSIZED",
    "STATUS_UNREADABLE",
    "STATUS_UNSUPPORTED_VERSION",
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
# damaged file from being materialized in memory and bounds the quarantine.
MAX_DOCUMENT_BYTES = 8192
MAX_EXTRA_KEYS = 32
MAX_QUARANTINE_COPIES = 3
QUARANTINE_SUFFIX = ".corrupt"
TEMP_PREFIX = ".preferences-"
TEMP_SUFFIX = ".tmp"

STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_CORRUPT = "corrupt"
STATUS_OVERSIZED = "oversized"
STATUS_UNREADABLE = "unreadable"
STATUS_UNSUPPORTED_VERSION = "unsupported_version"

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
class LoadResult:
    """Pure outcome of decoding one document.

    ``values`` always contains exactly the schema keys (invalid entries are
    replaced by their declared default). ``present`` records which declared
    keys the file actually carried, so a later write never invents a key the
    user never set. ``extras`` holds unknown keys found in the file, preserved
    for the next write. ``writable`` is False whenever rewriting the file would
    destroy information the store cannot understand.
    """

    values: Mapping
    extras: Mapping
    status: str
    writable: bool
    repaired: bool
    present: frozenset = frozenset()


def _no_duplicates(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise PreferenceError("duplicate key in preference document")
        seen[key] = value
    return seen


def _reject_constant(value):
    raise PreferenceError("invalid JSON constant in preference document")


def decode_document(raw):
    """Decode bounded bytes into a :class:`LoadResult`; never raise on content.

    Structural damage (not JSON, duplicate keys, non-object root, unknown
    wrapper fields) yields ``STATUS_CORRUPT``. A well-formed document carrying
    another integer schema version yields ``STATUS_UNSUPPORTED_VERSION`` with
    ``writable=False``. A single wrong-typed value only repairs that key.
    """
    if isinstance(raw, (bytearray, memoryview)):
        raw = bytes(raw)
    if not isinstance(raw, bytes):
        raise PreferenceError("preference document must be bytes")
    try:
        text = raw.decode("utf-8", "strict")
        document = json.loads(
            text,
            object_pairs_hook=_no_duplicates,
            parse_constant=_reject_constant,
        )
    except (UnicodeError, ValueError, TypeError):
        return _result(STATUS_CORRUPT, writable=True)

    if not isinstance(document, dict):
        return _result(STATUS_CORRUPT, writable=True)
    if set(document) - {"version", "values"}:
        return _result(STATUS_CORRUPT, writable=True)
    version = document.get("version")
    if type(version) is not int:
        return _result(STATUS_CORRUPT, writable=True)
    if version != SCHEMA_VERSION:
        return _result(STATUS_UNSUPPORTED_VERSION, writable=False)

    stored = document.get("values", {})
    if not isinstance(stored, dict):
        return _result(STATUS_CORRUPT, writable=True)

    values = defaults()
    extras = {}
    repaired = False
    present = set()
    for key, value in stored.items():
        if type(key) is not str:
            return _result(STATUS_CORRUPT, writable=True)
        field = SCHEMA.get(key)
        if field is None:
            if len(extras) >= MAX_EXTRA_KEYS:
                return _result(STATUS_CORRUPT, writable=True)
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
        status=STATUS_OK,
        writable=True,
        repaired=repaired,
        present=frozenset(present),
    )


def _result(status, *, writable):
    return LoadResult(
        values=MappingProxyType(defaults()),
        extras=MappingProxyType({}),
        status=status,
        writable=writable,
        repaired=False,
    )


def encode_document(values, extras=None, keys=None):
    """Encode selected schema values plus preserved unknown keys.

    ``values`` must be an exact mapping of schema keys to accepted values.
    ``keys`` selects which declared keys are written (default: all); the store
    passes only the keys the file already carried plus the one just changed, so
    a default is never invented on disk. ``extras`` may only contain keys
    outside the schema. The result is deterministic UTF-8 JSON with non-ASCII
    text kept readable.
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
        self._status = STATUS_MISSING
        self._writable = True
        self._last_error = ""
        self._load()

    # -- read side -------------------------------------------------------
    def _load(self):
        self._values = defaults()
        self._extras = {}
        self._persisted_keys = set()
        self._last_error = ""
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
            return
        if len(raw) > MAX_DOCUMENT_BYTES:
            self._status = STATUS_OVERSIZED
            self._last_error = DISCLOSURE_OVERSIZED
            self._writable = self._quarantine()
            return
        result = decode_document(raw)
        self._status = result.status
        self._values = dict(result.values)
        self._extras = dict(result.extras)
        self._persisted_keys = set(result.present)
        self._writable = result.writable
        if result.status == STATUS_CORRUPT:
            self._last_error = "Unavailable — corrupt preferences file quarantined"
            self._writable = self._quarantine()
        elif result.status == STATUS_UNSUPPORTED_VERSION:
            self._last_error = DISCLOSURE_UNSUPPORTED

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
            self._save()
        except OSError:
            self._values = previous
            self._persisted_keys = previous_keys
            self._last_error = DISCLOSURE_WRITE_FAILED
            return False
        except PreferenceError as exc:
            self._values = previous
            self._persisted_keys = previous_keys
            self._last_error = str(exc) or DISCLOSURE_WRITE_FAILED
            return False
        self._last_error = ""
        self._status = STATUS_OK
        return True

    def _save(self):
        payload = encode_document(self._values, self._extras,
                                  self._persisted_keys)
        self._writer(payload, self.path)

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
