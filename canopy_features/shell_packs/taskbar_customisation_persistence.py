"""Durable, fail-closed taskbar customisation wiring for the Modern shell.

T-CDX05 established at 812e720f that the Redmond-equivalent Modern taskbar
has no runtime, no customisation preference key and no durable surface; the
autohide option exists only as a pure state machine with a safe default. This
module wires owner-neutral density, position and appearance settings alongside
that preference into one versioned per-user, per-shell document. Every setting
is bounded to a fixed vocabulary with a safe default, and restore-defaults
resets the document in one atomic publish. It reuses the pin store's trusted-root jail,
byte bound, atomic publish, future-version preservation and
refusal-without-overwrite rules; it adds no second backend, no service, no
polling and no host-state read.

"Redmond" is the issue's friendly description of the Windows-familiar Modern
shell pack. No owner-confirmed mapping, approved control vocabulary or visual
acceptance is claimed here. This is host-side persistence only: it never
draws a taskbar, edits approved artwork or geometry, builds UI vocabulary or
claims a visual result. Compiled-UI wiring remains owner-gated (issue #1380,
AGENTS.md).
"""
from __future__ import annotations

import json
import os
from pathlib import Path, PurePath
import re
import tempfile
from dataclasses import dataclass, field

from canopy_features.dock import autohide_state as _autohide
from canopy_features.security import path_jail_checks as _jail

__all__ = [
    "FORMAT_VERSION", "SHELL", "STATE_BASENAME", "USER_SEGMENT",
    "MAX_STATE_BYTES", "MAX_REVISION", "SOURCE", "KEYS", "defaults",
    "DENSITY_VALUES", "POSITION_VALUES", "APPEARANCE_VALUES", "ENUMS",
    "DEFAULT_DENSITY", "DEFAULT_POSITION", "DEFAULT_APPEARANCE",
    "STATUS_ABSENT", "STATUS_OK", "STATUS_CORRUPT", "STATUS_FUTURE",
    "CORRUPT_DOCUMENT", "STATE_TOO_LARGE", "FUTURE_VERSION", "STALE_VERSION",
    "INVALID_EXPECTED_REVISION", "REVISION_EXHAUSTED", "UNKNOWN_KEY",
    "INVALID_VALUE", "INVALID_USER", "INVALID_ROOT", "READ_FAILED",
    "WRITE_FAILED", "TaskbarCustomisationError", "CustomisationState",
    "StateReport", "state_path_for_user", "read_state", "inspect_state",
    "write_state", "TaskbarCustomisationStore",
]

FORMAT_VERSION = 1
SHELL = "modern"
STATE_BASENAME = "taskbar_customisation.json"
USER_SEGMENT = "users"
MAX_STATE_BYTES = 4096
MAX_REVISION = 2**31 - 1
SOURCE = "taskbar_customisation_store"

# Owner-neutral, bounded vocabularies. These are persistence descriptors, not
# an approved control vocabulary or a visual mapping; a value outside its
# tuple is refused. No opacity field exists: the contract refuses it as an
# unknown key.
DENSITY_VALUES = ("compact", "comfortable", "roomy")
POSITION_VALUES = ("bottom", "top", "left", "right")
APPEARANCE_VALUES = ("system", "light", "dark")
DEFAULT_DENSITY = "comfortable"
DEFAULT_POSITION = "bottom"
DEFAULT_APPEARANCE = "system"
ENUMS = {
    "density": (DENSITY_VALUES, DEFAULT_DENSITY),
    "position": (POSITION_VALUES, DEFAULT_POSITION),
    "appearance": (APPEARANCE_VALUES, DEFAULT_APPEARANCE),
}

STATUS_ABSENT = "ABSENT"
STATUS_OK = "OK"
STATUS_CORRUPT = "CORRUPT"
STATUS_FUTURE = "FUTURE"

CORRUPT_DOCUMENT = "corrupt_document"
STATE_TOO_LARGE = "state_too_large"
FUTURE_VERSION = "future_version"
STALE_VERSION = "stale_version"
INVALID_EXPECTED_REVISION = "invalid_expected_revision"
REVISION_EXHAUSTED = "revision_exhausted"
UNKNOWN_KEY = "unknown_key"
INVALID_VALUE = "invalid_value"
INVALID_USER = "invalid_user"
INVALID_ROOT = "invalid_root"
READ_FAILED = "read_failed"
WRITE_FAILED = "write_failed"

# One conservative lowercase profile component: no separator, no leading
# dot, no case alias and no surrogate can become a second profile's path.
_USER_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?\Z")
_TEMP_PREFIX = ".canopy-taskbar-customisation-"
_DOCUMENT_KEYS = frozenset(
    ("version", "revision", "autohide_enabled", "density", "position",
     "appearance"))


def defaults():
    """Return the safe owner-neutral defaults for every persisted key.

    The autohide default is derived from the existing model; the three new
    settings default to their documented conservative descriptors.
    """
    return {
        "autohide_enabled": _autohide.AutohideState().autohide_enabled,
        "density": DEFAULT_DENSITY,
        "position": DEFAULT_POSITION,
        "appearance": DEFAULT_APPEARANCE,
    }


KEYS = tuple(defaults())
_DEFAULT_AUTOHIDE = defaults()["autohide_enabled"]


def _valid_value(key, value):
    """True when one value is accepted for a persisted preference key."""
    if key not in KEYS:
        return False
    if key == "autohide_enabled":
        return type(value) is bool
    allowed, _ = ENUMS[key]
    return type(value) is str and value in allowed


class TaskbarCustomisationError(ValueError):
    """An invalid path, key, value or durable document, with a stable code."""

    def __init__(self, code, message, *, version=None):
        super().__init__(message)
        self.code = code
        self.version = version

    def __str__(self):
        return "%s: %s" % (self.code, super().__str__())


def _refusal(code, message, *, version=None):
    return TaskbarCustomisationError(code, message, version=version)


@dataclass(frozen=True)
class CustomisationState:
    """One immutable preference snapshot plus its format/write revision."""

    autohide_enabled: bool = _DEFAULT_AUTOHIDE
    version: int = FORMAT_VERSION
    revision: int = 0
    density: str = DEFAULT_DENSITY
    position: str = DEFAULT_POSITION
    appearance: str = DEFAULT_APPEARANCE

    def __post_init__(self):
        for key in KEYS:
            if not _valid_value(key, getattr(self, key)):
                raise _refusal(
                    INVALID_VALUE, "%s has an unsupported value" % key)
        if type(self.version) is not int or self.version < 1:
            raise _refusal(CORRUPT_DOCUMENT, "invalid document version")
        if type(self.revision) is not int or self.revision < 0:
            raise _refusal(CORRUPT_DOCUMENT, "invalid document revision")

    def values(self):
        return {key: getattr(self, key) for key in KEYS}


@dataclass(frozen=True)
class StateReport:
    """Non-raising summary of the stored document, for reporting only."""

    status: str
    state: CustomisationState = field(default_factory=CustomisationState)
    code: str | None = None
    version: int | None = None


def _path_text(value):
    if isinstance(value, (bytes, bytearray)) or not isinstance(
            value, (str, os.PathLike)):
        raise _refusal(INVALID_ROOT, "state path must be a path")
    try:
        text = os.fspath(value)
    except Exception as exc:
        raise _refusal(INVALID_ROOT, "invalid state path") from exc
    if not isinstance(text, str) or "\x00" in text:
        raise _refusal(INVALID_ROOT, "invalid state path")
    return text


def _reject_linked_components(root, candidate):
    try:
        relative = candidate.relative_to(root)
    except ValueError as exc:
        raise _refusal(INVALID_ROOT, "state escapes its root") from exc
    current = root
    for part in relative.parts:
        current = current / part
        try:
            if current.is_symlink():
                raise _refusal(INVALID_ROOT, "symlink in state path")
            if not current.exists():
                break
        except OSError as exc:
            raise _refusal(INVALID_ROOT, "cannot inspect state path") from exc


def _resolve(root, path):
    try:
        root_real = _jail.canonicalize(root, must_exist=True)
    except (Exception,) as exc:
        if isinstance(exc, TaskbarCustomisationError):
            raise
        raise _refusal(INVALID_ROOT, "invalid state root") from exc
    if not root_real.is_dir():
        raise _refusal(INVALID_ROOT, "state root is not a directory")
    text = _path_text(path)
    if ".." in PurePath(text).parts:
        raise _refusal(INVALID_ROOT, "state path must not contain '..'")
    try:
        candidate = _jail.resolve_within(root_real, text, must_exist=False)
    except Exception as exc:
        raise _refusal(INVALID_ROOT, "state escapes its root") from exc
    _reject_linked_components(root_real, candidate)
    if not _jail.is_contained(candidate, root_real):
        raise _refusal(INVALID_ROOT, "state escapes its root")
    return candidate, root_real


def state_path_for_user(root, user):
    """Return the isolated Modern path of one user under a trusted root."""
    try:
        root_real = _jail.canonicalize(root, must_exist=True)
    except Exception as exc:
        raise _refusal(INVALID_ROOT, "invalid state root") from exc
    if not root_real.is_dir():
        raise _refusal(INVALID_ROOT, "state root is not a directory")
    if type(user) is not str or not _USER_PATTERN.fullmatch(user):
        raise _refusal(INVALID_USER, "invalid state user component")
    requested = root_real / USER_SEGMENT / user / SHELL / STATE_BASENAME
    resolved, _ = _resolve(root_real, requested)
    return resolved


def _no_duplicates(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise _refusal(CORRUPT_DOCUMENT, "duplicate key in state document")
        result[name] = value
    return result


def _reject_constant(value):
    raise _refusal(CORRUPT_DOCUMENT, "invalid JSON constant in state document")


def _decode(raw):
    if len(raw) > MAX_STATE_BYTES:
        raise _refusal(STATE_TOO_LARGE, "state document exceeds the byte bound")
    try:
        text = raw.decode("utf-8", "strict")
    except UnicodeError as exc:
        raise _refusal(CORRUPT_DOCUMENT, "state document is not UTF-8") from exc
    try:
        document = json.loads(text, object_pairs_hook=_no_duplicates,
                              parse_constant=_reject_constant)
    except TaskbarCustomisationError:
        raise
    except (ValueError, TypeError) as exc:
        raise _refusal(CORRUPT_DOCUMENT, "state document is not JSON") from exc
    if not isinstance(document, dict):
        raise _refusal(CORRUPT_DOCUMENT, "state document must be an object")
    unknown = set(document) - _DOCUMENT_KEYS
    if unknown:
        raise _refusal(UNKNOWN_KEY, "unknown field in state document")
    version = document.get("version", FORMAT_VERSION)
    if type(version) is not int or version < 1:
        raise _refusal(CORRUPT_DOCUMENT, "invalid document version")
    if version > FORMAT_VERSION:
        raise _refusal(FUTURE_VERSION,
                       "state document was written by a newer build",
                       version=version)
    revision = document.get("revision", 0)
    if type(revision) is not int or revision < 0:
        raise _refusal(CORRUPT_DOCUMENT, "invalid document revision")
    supplied = {}
    for key in KEYS:
        if key in document:
            if not _valid_value(key, document[key]):
                raise _refusal(
                    INVALID_VALUE, "%s has an unsupported value" % key)
            supplied[key] = document[key]
    values = defaults()
    values.update(supplied)
    return CustomisationState(
        autohide_enabled=values["autohide_enabled"],
        version=version, revision=revision,
        density=values["density"], position=values["position"],
        appearance=values["appearance"])


def _encode(state):
    document = {
        "version": state.version,
        "revision": state.revision,
    }
    document.update(state.values())
    payload = json.dumps(document, sort_keys=True, separators=(",", ":")
                         ).encode("utf-8")
    if len(payload) > MAX_STATE_BYTES:
        raise _refusal(STATE_TOO_LARGE, "state document exceeds the byte bound")
    return payload


def _load_resolved(path):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return CustomisationState(), STATUS_ABSENT
    except OSError as exc:
        raise _refusal(READ_FAILED, "could not read state") from exc
    return _decode(raw), STATUS_OK


def _load(path, root):
    resolved, _ = _resolve(root, path)
    return _load_resolved(resolved)


def read_state(path, *, root):
    """Strictly read one preference snapshot; a missing file is the default."""
    state, _ = _load(path, root)
    return state


def inspect_state(path, *, root):
    """Report stored state without raising on a content refusal."""
    try:
        state, status = _load(path, root)
    except TaskbarCustomisationError as exc:
        status = STATUS_FUTURE if exc.code == FUTURE_VERSION else STATUS_CORRUPT
        return StateReport(status=status, code=exc.code, version=exc.version)
    return StateReport(status=status, state=state)


def _fsync_dir(directory):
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


def _atomic_write(path, root, payload, expected_revision):
    resolved, _ = _resolve(root, path)
    directory = resolved.parent
    temporary = None
    try:
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise _refusal(WRITE_FAILED, "could not create state directory") from exc
        descriptor, name = tempfile.mkstemp(prefix=_TEMP_PREFIX,
                                            dir=str(directory))
        temporary = Path(name)
        with os.fdopen(descriptor, "wb") as stream:
            os.chmod(temporary, 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if expected_revision is not None:
            current, _ = _load_resolved(resolved)
            if current.revision != expected_revision:
                raise _refusal(STALE_VERSION, "state was written by another caller")
        os.replace(str(temporary), str(resolved))
        temporary = None
        _fsync_dir(directory)
    except TaskbarCustomisationError:
        raise
    except OSError as exc:
        raise _refusal(WRITE_FAILED, "could not persist state") from exc
    finally:
        if temporary is not None:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:  # pragma: no cover - best-effort cleanup
                pass


def write_state(path, values, *, root, expected_revision):
    """Atomically publish one set of preferences if the caller is current.

    ``autohide_enabled`` plus the bounded ``density``, ``position`` and
    ``appearance`` enums are accepted; every other key (including ``opacity``)
    is refused. A future-version document is never rewritten. Every refusal
    leaves the stored bytes identical.
    """
    if (type(expected_revision) is not int
            or not 0 <= expected_revision <= MAX_REVISION):
        raise _refusal(INVALID_EXPECTED_REVISION,
                       "expected revision must be a non-negative int")
    if not isinstance(values, dict):
        raise _refusal(INVALID_VALUE, "preferences must be an object")
    unknown = set(values) - set(KEYS)
    if unknown:
        raise _refusal(UNKNOWN_KEY, "unknown preference key")
    for key, value in values.items():
        if not _valid_value(key, value):
            raise _refusal(INVALID_VALUE, "%s has an unsupported value" % key)
    current, _ = _load(path, root)
    if expected_revision != current.revision:
        raise _refusal(STALE_VERSION, "state was written by another caller")
    if current.revision >= MAX_REVISION:
        raise _refusal(REVISION_EXHAUSTED, "state revision is exhausted")
    merged = current.values()
    merged.update(values)
    state = CustomisationState(
        autohide_enabled=merged["autohide_enabled"],
        density=merged["density"], position=merged["position"],
        appearance=merged["appearance"],
        version=FORMAT_VERSION, revision=current.revision + 1)
    _atomic_write(path, root, _encode(state), expected_revision)
    return state


class TaskbarCustomisationStore:
    """One atomic, per-user, per-shell store for Modern taskbar state.

    ``root`` is mandatory: a trusted, existing caller-owned directory. The
    constructor never creates directories and never writes; only a successful
    :meth:`set` publishes. Corrupt and future documents are reported and
    preserved, never silently rewritten.
    """

    def __init__(self, path, root=None):
        if root is None:
            raise _refusal(INVALID_ROOT, "state root is mandatory")
        self._path, self._root = _resolve(root, path)
        self._state = CustomisationState()
        self._status = STATUS_ABSENT
        self._version = None
        self._reload()

    @classmethod
    def for_user(cls, root, user):
        """Bind one isolated Modern store to ``user`` under ``root``."""
        return cls(state_path_for_user(root, user), root=root)

    def _reload(self):
        try:
            state, status = _load_resolved(self._path)
        except TaskbarCustomisationError as exc:
            self._state = CustomisationState()
            self._status = (STATUS_FUTURE if exc.code == FUTURE_VERSION
                            else STATUS_CORRUPT)
            self._version = exc.version
        else:
            self._state = state
            self._status = status
            self._version = None
        return self._state

    @property
    def path(self):
        return self._path

    @property
    def status(self):
        return self._status

    @property
    def document_version(self):
        return self._version

    @property
    def version(self):
        return self._state.version

    @property
    def revision(self):
        return self._state.revision

    @property
    def autohide_enabled(self):
        return self._state.autohide_enabled

    @property
    def density(self):
        return self._state.density

    @property
    def position(self):
        return self._state.position

    @property
    def appearance(self):
        return self._state.appearance

    def snapshot(self):
        return self._state.values()

    def view(self):
        """Return the bounded, fail-closed view a host adapter can consume."""
        values = self._state.values()
        return {key: {"value": values[key], "available": True,
                      "source": SOURCE} for key in KEYS}

    def reload(self):
        self._reload()
        return self.snapshot()

    def set(self, key, value):
        """Persist one allowed preference; refuse everything else."""
        if key not in KEYS:
            raise _refusal(UNKNOWN_KEY, "unknown preference key")
        if not _valid_value(key, value):
            raise _refusal(INVALID_VALUE, "%s has an unsupported value" % key)
        state = write_state(self._path, {key: value}, root=self._root,
                            expected_revision=self._state.revision)
        self._state = state
        self._status = STATUS_OK
        self._version = None
        return True

    def restore_defaults(self):
        """Atomically reset every persisted preference to its safe default."""
        state = write_state(self._path, defaults(), root=self._root,
                            expected_revision=self._state.revision)
        self._state = state
        self._status = STATUS_OK
        self._version = None
        return True
