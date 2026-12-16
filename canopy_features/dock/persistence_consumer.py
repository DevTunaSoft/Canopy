"""Compiled-host consumer wiring for the verified dock/taskbar persistence contract.

This is the single host-side consumer that binds the already-verified stores to
one user and one shell:

* :class:`~canopy_features.dock.dock_pin_persistence.DockPinStore` — the ordered
  per-user pin list (shared by both shells);
* :class:`~canopy_features.dock.dock_customisation_persistence.DockCustomisationStore`
  for Cupertino, or
  :class:`~canopy_features.shell_packs.taskbar_customisation_persistence.TaskbarCustomisationStore`
  for Redmond — the per-user, per-shell autohide preference;
* :class:`~canopy_features.settings.persisted_preferences.PersistedPreferences`
  — the per-user reduced-motion preference.

Every store keeps its own trusted-root jail, bounded document, atomic publish,
lazy legacy migration and quarantine of rejected raw bytes. This module adds no
second backend, no daemon, no socket, no polling and no host-state read. It does
not draw a dock or a taskbar, edit approved artwork or geometry, build control
vocabulary or claim any visual result. The compiled adapter owns presentation;
it consumes :meth:`DockPersistenceConsumer.view` and the paths from
:meth:`DockPersistenceConsumer.state_paths`.

What the consumer owns is the *wiring decision*: which store a shell reads and
writes, that a caller-supplied catalogue gates pin identifiers (so an
uninstalled app cannot be silently re-pinned), that a document from a newer
build is never rewritten, that a corrupt document falls back to safe defaults
without being overwritten, and that a fresh instance over the same root is the
restart boundary.
"""
from __future__ import annotations

import json
import re

from canopy_features.dock import dock_customisation_persistence as _dock_custom
from canopy_features.dock import dock_pin_persistence as _pins
from canopy_features.settings import persisted_preferences as _prefs
from canopy_features.shell_packs import (
    taskbar_customisation_persistence as _taskbar,
)

__all__ = [
    "CUPERTINO",
    "REDMOND",
    "SHELLS",
    "AUTOHIDE_KEY",
    "INVALID_SHELL",
    "INVALID_USER",
    "INVALID_ROOT",
    "INVALID_CATALOGUE",
    "UNKNOWN_APP_ID",
    "NO_CATALOGUE",
    "FUTURE_DOCUMENT",
    "REFUSAL_CODES",
    "PersistenceConsumerError",
    "DockPersistenceConsumer",
]

CUPERTINO = "cupertino"
REDMOND = "redmond"
SHELLS = (CUPERTINO, REDMOND)
AUTOHIDE_KEY = "autohide_enabled"

INVALID_SHELL = "invalid_shell"
INVALID_USER = "invalid_user"
INVALID_ROOT = "invalid_root"
INVALID_CATALOGUE = "invalid_catalogue"
UNKNOWN_APP_ID = "unknown_app_id"
NO_CATALOGUE = "no_catalogue"
FUTURE_DOCUMENT = "future_document"

REFUSAL_CODES = frozenset((
    INVALID_SHELL, INVALID_USER, INVALID_ROOT, INVALID_CATALOGUE,
    UNKNOWN_APP_ID, NO_CATALOGUE, FUTURE_DOCUMENT,
))

# Mirror the conservative user component every store accepts. Refusing here
# gives one stable code before any store is constructed.
_USER_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?\Z")
_MAX_CATALOGUE = _pins.MAX_KNOWN_IDS
_MAX_GUARD_BYTES = max(_pins.MAX_STATE_BYTES, _dock_custom.MAX_STATE_BYTES,
                      _taskbar.MAX_STATE_BYTES, _prefs.MAX_STATE_BYTES)


class PersistenceConsumerError(ValueError):
    """A wiring refusal with a stable machine-readable ``code``.

    A refusal never modifies any of the bound stores.
    """

    def __init__(self, code, message):
        if code not in REFUSAL_CODES:
            raise ValueError("unknown persistence consumer code: %r" % (code,))
        super().__init__(message)
        self.code = code

    def __str__(self):
        return "%s: %s" % (self.code, super().__str__())


def _refusal(code, message):
    return PersistenceConsumerError(code, message)


def _valid_id(app_id):
    """True for one bounded, stripped, encodable identifier."""
    if type(app_id) is not str or not app_id or app_id != app_id.strip():
        return False
    if len(app_id) > _pins.MAX_ID_LENGTH:
        return False
    try:
        app_id.encode("utf-8", "strict")
    except UnicodeError:
        return False
    return True


def _catalogue(value):
    """Return a bounded frozenset of known ids, or ``None`` when not supplied.

    A blank, duplicated, oversized or unencodable catalogue is refused: a
    caller that cannot name its current apps must not silently reconcile pins.
    """
    if value is None:
        return None
    if isinstance(value, (str, bytes, bytearray)):
        raise _refusal(INVALID_CATALOGUE,
                       "known app ids must be a sequence of identifiers")
    try:
        ids = tuple(value)
    except TypeError as exc:
        raise _refusal(INVALID_CATALOGUE,
                       "known app ids must be a sequence of identifiers") from exc
    if len(ids) > _MAX_CATALOGUE:
        raise _refusal(INVALID_CATALOGUE, "known app id bound exceeded")
    if len(set(ids)) != len(ids):
        raise _refusal(INVALID_CATALOGUE, "duplicate known app id")
    for app_id in ids:
        if not _valid_id(app_id):
            raise _refusal(INVALID_CATALOGUE, "invalid known app id")
    return frozenset(ids)


def _no_duplicates(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate key")
        result[name] = value
    return result


class DockPersistenceConsumer:
    """One user, one shell, four stores, one compiled-consumable view.

    ``root`` must be an existing, caller-owned directory; ``user`` must be one
    conservative profile component. A supplied ``known_app_ids`` catalogue is
    the set of apps the caller can currently launch; pins outside it are
    refused on write and can be reconciled explicitly. The constructor never
    writes and never creates directories; only a successful mutator publishes.
    """

    def __init__(self, root, user, shell=CUPERTINO, known_app_ids=None):
        if shell not in SHELLS:
            raise _refusal(INVALID_SHELL, "unknown shell")
        if type(user) is not str or not _USER_PATTERN.fullmatch(user):
            raise _refusal(INVALID_USER, "invalid user component")
        catalogue = _catalogue(known_app_ids)
        try:
            pins = _pins.DockPinStore.for_user(root, user)
            if shell == CUPERTINO:
                custom = _dock_custom.DockCustomisationStore.for_user(root, user)
                custom_version = _dock_custom.FORMAT_VERSION
            else:
                custom = _taskbar.TaskbarCustomisationStore.for_user(root, user)
                custom_version = _taskbar.FORMAT_VERSION
            preferences = _prefs.PersistedPreferences.for_user(root, user)
        except Exception as exc:
            raise _refusal(INVALID_ROOT, "invalid persistence root") from exc
        self._root = root
        self._user = user
        self._shell = shell
        self._catalogue = catalogue
        self._pins = pins
        self._custom = custom
        self._prefs = preferences
        # Label, path and the newest format version this build understands.
        # The consumer refuses to write when any document is from a newer
        # build, even one whose store would otherwise discard unreadable bytes.
        self._limits = (
            ("pins", self._pins.path, _pins.FORMAT_VERSION),
            ("customisation", self._custom.path, custom_version),
            ("preferences", self._prefs.path, _prefs.SCHEMA_VERSION),
        )
        self._paths = {
            "pins": self._pins.path,
            "customisation": self._custom.path,
            "preferences": self._prefs.path,
        }

    @classmethod
    def for_cupertino(cls, root, user, known_app_ids=None):
        """Bind the Cupertino dock consumer."""
        return cls(root, user, CUPERTINO, known_app_ids)

    @classmethod
    def for_redmond(cls, root, user, known_app_ids=None):
        """Bind the Redmond taskbar consumer."""
        return cls(root, user, REDMOND, known_app_ids)

    @property
    def shell(self):
        return self._shell

    @property
    def user(self):
        return self._user

    def state_paths(self):
        """Return the caller-owned documents this consumer binds, by role."""
        return dict(self._paths)

    def statuses(self):
        """Report each store's last read without raising on corrupt bytes."""
        return {
            "pins": self._pins.status,
            "customisation": self._custom.status,
            "preferences": self._preference_status(),
        }

    def _preference_status(self):
        try:
            raw = self._prefs.path.read_bytes()
        except FileNotFoundError:
            return "ABSENT"
        except OSError:
            return "UNREADABLE"
        if len(raw) > _prefs.MAX_STATE_BYTES:
            return "OVERSIZE"
        try:
            json.loads(raw.decode("utf-8", "strict"),
                       object_pairs_hook=_no_duplicates)
        except (UnicodeError, ValueError, TypeError):
            return "CORRUPT"
        return "OK"

    def view(self):
        """Return the bounded, JSON-serializable snapshot a host adapter uses."""
        return {
            "shell": self._shell,
            "user": self._user,
            "pins": list(self._pins.snapshot()),
            AUTOHIDE_KEY: self._custom.autohide_enabled,
            _prefs.REDUCED_MOTION_KEY: self._prefs.view(
                _prefs.REDUCED_MOTION_KEY).value,
            "status": self.statuses(),
            "revision": {
                "pins": self._pins.revision,
                "customisation": self._custom.revision,
            },
        }

    def _future_versions(self):
        """Return ``(role, version)`` for any parseable newer-build document."""
        found = []
        for role, path, limit in self._limits:
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            if len(raw) > _MAX_GUARD_BYTES:
                continue
            try:
                document = json.loads(raw.decode("utf-8", "strict"))
            except (UnicodeError, ValueError, TypeError):
                continue
            if isinstance(document, dict):
                version = document.get("version")
                if type(version) is int and version > limit:
                    found.append((role, version))
        return tuple(found)

    def _guard(self):
        future = self._future_versions()
        if future:
            role, version = future[0]
            raise _refusal(
                FUTURE_DOCUMENT,
                "a newer build wrote the %s document (version %d)"
                % (role, version))

    def _check_app(self, app_id):
        if self._catalogue is not None and app_id not in self._catalogue:
            raise _refusal(UNKNOWN_APP_ID, "app id is not in the current catalogue")

    def pin(self, app_id):
        """Append one known pin; return False when it is already pinned."""
        self._guard()
        self._check_app(app_id)
        return self._pins.pin(app_id)

    def unpin(self, app_id):
        """Remove one pin; a missing id is an idempotent no-op."""
        self._guard()
        self._check_app(app_id)
        return self._pins.unpin(app_id)

    def move(self, app_id, target_index):
        """Persist a clamped reorder of one known pin."""
        self._guard()
        self._check_app(app_id)
        return self._pins.move(app_id, target_index)

    def set_autohide(self, enabled):
        """Persist the bound shell's autohide preference."""
        self._guard()
        return self._custom.set(AUTOHIDE_KEY, enabled)

    def set_reduced_motion(self, value):
        """Persist the per-user reduced-motion preference."""
        self._guard()
        return self._prefs.set(_prefs.REDUCED_MOTION_KEY, value)

    def reconcile_removed_apps(self):
        """Drop pins absent from the supplied catalogue and return what was removed.

        The removal is a sequence of the pin store's atomic writes; every other
        pin and every preference document is untouched. Without a catalogue the
        consumer refuses rather than guessing which apps are gone.
        """
        if self._catalogue is None:
            raise _refusal(NO_CATALOGUE, "no current catalogue was supplied")
        self._guard()
        removed = tuple(item for item in self._pins.snapshot()
                        if item not in self._catalogue)
        for app_id in removed:
            self._pins.unpin(app_id)
        return removed

    def reload(self):
        """Re-read every store from disk; this is the host restart boundary."""
        self._pins.reload()
        self._custom.reload()
        self._prefs = _prefs.PersistedPreferences.for_user(
            self._root, self._user)
        self._paths["preferences"] = self._prefs.path
        self._limits = (
            ("pins", self._pins.path, _pins.FORMAT_VERSION),
            ("customisation", self._custom.path,
             _dock_custom.FORMAT_VERSION if self._shell == CUPERTINO
             else _taskbar.FORMAT_VERSION),
            ("preferences", self._prefs.path, _prefs.SCHEMA_VERSION),
        )
        return self.view()
