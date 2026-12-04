"""Model opt-in-only session autostart registration (offline, per-user).

Policy/model component, not a system installer. The decision logic is pure:
consent, duplicate detection, the generated ``.desktop`` payload and the
ownership digest are all functions of their arguments, so tests and a future
installer share one rule set without touching real user configuration, the
Windows registry, a login session or a background service.

Modeled rules:
  * Opt-in only. Consent must be explicit ``granted``. ``denied`` and
    ``unset`` never activate autostart and write nothing.
  * No duplicates. More than one entry for an application id, or a conflicting
    command, is refused instead of silently doubling autostart.
  * Reversible and owned. Each entry has a SHA-256 ownership record; removal
    deletes only an exact file this component created.

Two thin, documented filesystem boundaries (``register``, ``status``,
``unregister``) sit at the bottom of the module and operate only inside a
caller-supplied root directory. They are the only functions that touch disk;
everything above them is pure. The module does not install a system package,
start a login session, edit a real ``~/.config`` or prove that autostart works
on a live Mint desktop.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Tuple

GRANTED = "granted"
DENIED = "denied"
UNSET = "unset"
CONSENT_STATES = frozenset((GRANTED, DENIED, UNSET))

SKIP_NO_CONSENT = "SKIP_NO_CONSENT"
WRITE = "WRITE"
NOOP = "NOOP"
ACTIONS = frozenset((SKIP_NO_CONSENT, WRITE, NOOP))

NOT_REGISTERED = "NOT_REGISTERED"
REGISTERED = "REGISTERED"
DUPLICATE = "DUPLICATE"
MODIFIED_OR_UNOWNED = "MODIFIED_OR_UNOWNED"
UNSAFE = "UNSAFE"
UNREGISTERED = "UNREGISTERED"
STATUSES = frozenset((NOT_REGISTERED, REGISTERED, DUPLICATE,
                      MODIFIED_OR_UNOWNED, UNSAFE, UNREGISTERED))

MAX_APP_ID_CHARS = 128
MAX_COMMAND_BYTES = 1024
MAX_OWNED_ENTRIES = 256
MAX_FILE_BYTES = 8192
MAX_MANIFEST_BYTES = 8192

_HASH = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


class ConsentError(ValueError):
    """Invalid consent, unsafe path, duplicate or unowned removal."""


class DuplicateEntryError(ConsentError):
    """Autostart entry present more than once or with a conflicting command."""


def content_digest(data: object) -> str:
    """Return the lowercase SHA-256 hex digest of bounded entry bytes."""
    if type(data) is not bytes or not 0 < len(data) <= MAX_FILE_BYTES:
        raise ConsentError("entry payload must be bounded bytes")
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class AutostartEntry:
    """One requested autostart registration: application id plus Exec line."""

    app_id: str
    command: str

    def __post_init__(self) -> None:
        if type(self.app_id) is not str or not _ID.fullmatch(self.app_id):
            raise ConsentError("invalid application id")
        if type(self.command) is not str or not self.command:
            raise ConsentError("invalid Exec command")
        if any(char in self.command for char in "\n\r\x00"):
            raise ConsentError("invalid Exec command")
        if len(self.command.encode("utf-8", "strict")) > MAX_COMMAND_BYTES:
            raise ConsentError("Exec command exceeds bound")


@dataclass(frozen=True)
class OwnershipRecord:
    """Digest per owned application id; the caller's only removal authority."""

    entries: Tuple[Tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.entries, (tuple, list)):
            raise ConsentError("ownership record must be a tuple of pairs")
        if len(self.entries) > MAX_OWNED_ENTRIES:
            raise ConsentError("ownership record exceeds bound")
        seen = set()
        validated = []
        for entry in self.entries:
            if type(entry) is not tuple or len(entry) != 2:
                raise ConsentError("ownership entries must be (id, digest) pairs")
            app_id, digest = entry
            if type(app_id) is not str or not _ID.fullmatch(app_id):
                raise ConsentError("invalid application id in ownership record")
            if type(digest) is not str or not _HASH.fullmatch(digest):
                raise ConsentError("invalid digest in ownership record")
            if app_id in seen:
                raise ConsentError("duplicate application id in ownership record")
            seen.add(app_id)
            validated.append((app_id, digest))
        object.__setattr__(self, "entries", tuple(validated))

    def digest_for(self, app_id: str) -> Optional[str]:
        for candidate, digest in self.entries:
            if candidate == app_id:
                return digest
        return None

    def without(self, app_id: str) -> "OwnershipRecord":
        return OwnershipRecord(tuple(
            (candidate, digest) for candidate, digest in self.entries
            if candidate != app_id))

    def with_entry(self, app_id: str, digest: str) -> "OwnershipRecord":
        return OwnershipRecord(self.without(app_id).entries + ((app_id, digest),))


@dataclass(frozen=True)
class ObservedEntry:
    """One autostart file as a pure observation of the caller's directory."""

    app_id: str
    command: str
    digest: str
    enabled: bool
    safe: bool = True

    def __post_init__(self) -> None:
        if type(self.app_id) is not str or not self.app_id:
            raise ConsentError("observed entry needs an application id")
        if type(self.command) is not str:
            raise ConsentError("observed entry command must be a string")
        if type(self.digest) is not str or not _HASH.fullmatch(self.digest):
            raise ConsentError("observed entry digest must be sha256 hex")
        if type(self.enabled) is not bool or type(self.safe) is not bool:
            raise ConsentError("observed entry flags must be bools")


def decide(
    consent: object,
    desired: object,
    existing: Iterable[object] = (),
) -> str:
    """Pure opt-in and duplicate policy.

    Returns ``SKIP_NO_CONSENT``, ``WRITE`` or ``NOOP``. ``existing`` holds the
    already registered :class:`AutostartEntry` values. Raises
    :class:`DuplicateEntryError` for multiple entries or a conflicting command,
    and ``ConsentError`` for an unknown consent state.
    """
    if type(consent) is not str or consent not in CONSENT_STATES:
        raise ConsentError("unknown consent state")
    if not isinstance(desired, AutostartEntry):
        raise ConsentError("desired must be an AutostartEntry")
    if not isinstance(existing, (tuple, list)):
        raise ConsentError("existing entries must be a tuple")
    for entry in existing:
        if not isinstance(entry, AutostartEntry):
            raise ConsentError("existing entries must be AutostartEntry")
    if consent != GRANTED:
        return SKIP_NO_CONSENT
    matches = [entry for entry in existing
               if entry.app_id == desired.app_id
               or entry.command == desired.command]
    if len(matches) > 1:
        raise DuplicateEntryError(
            "multiple autostart entries for this application")
    if matches:
        if (matches[0].app_id != desired.app_id
                or matches[0].command != desired.command):
            raise DuplicateEntryError("conflicting autostart entry")
        return NOOP
    return WRITE


def desktop_payload(entry: object) -> bytes:
    """Return the bounded freedesktop autostart payload for one entry.

    Pure: the bytes are returned, never written. Keys follow what Linux Mint
    honours (``Hidden``, ``X-GNOME-Autostart-enabled``) plus an ownership id.
    """
    if not isinstance(entry, AutostartEntry):
        raise ConsentError("desired must be an AutostartEntry")
    return (
        "[Desktop Entry]\nType=Application\nVersion=1.0\n"
        "Name=Canopy\n"
        "Exec=" + entry.command + "\n"
        "Hidden=false\n"
        "X-GNOME-Autostart-enabled=true\n"
        "X-Canopy-App-Id=" + entry.app_id + "\n"
    ).encode("utf-8")


def _field(text: str, key: str) -> Optional[str]:
    prefix = key + "="
    for line in text.splitlines():
        if line.startswith(prefix):
            return line[len(prefix):]
    return None


def parse_entry(text: object) -> AutostartEntry:
    """Parse one ``.desktop`` text into an entry, refusing missing fields.

    Absent ``Exec`` or ``X-Canopy-App-Id`` is refused rather than defaulting to
    a guessed command or a filename-derived identity.
    """
    if type(text) is not str or not text:
        raise ConsentError("entry text must be a non-empty string")
    if len(text.encode("utf-8", "strict")) > MAX_FILE_BYTES:
        raise ConsentError("entry text exceeds bound")
    command = _field(text, "Exec")
    app_id = _field(text, "X-Canopy-App-Id")
    if command is None:
        raise ConsentError("entry has no Exec field")
    if app_id is None:
        raise ConsentError("entry has no X-Canopy-App-Id field")
    return AutostartEntry(app_id, command)


def parse_ownership(mapping: object) -> OwnershipRecord:
    """Validate an ownership manifest mapping; unknown shapes are refused."""
    if type(mapping) is not dict:
        raise ConsentError("ownership manifest must be an object")
    if len(mapping) > MAX_OWNED_ENTRIES:
        raise ConsentError("ownership manifest exceeds bound")
    return OwnershipRecord(tuple(sorted(mapping.items())))


def ownership_payload(record: object) -> bytes:
    """Return canonical ownership JSON, bounded before encoding."""
    if not isinstance(record, OwnershipRecord):
        raise ConsentError("ownership record required")
    return json.dumps(dict(record.entries), sort_keys=True).encode("utf-8")


def assess_status(
    app_id: object,
    observed: object,
    ownership: object,
) -> str:
    """Classify one application from pure directory observations.

    ``observed`` is the bounded tuple of :class:`ObservedEntry` files found,
    ``ownership`` the parsed :class:`OwnershipRecord` or None when the manifest
    is missing or unreadable. Any unsafe observation makes the whole directory
    ``UNSAFE``, because a symlinked or oversized file cannot be verified.
    """
    if type(app_id) is not str or not _ID.fullmatch(app_id):
        raise ConsentError("invalid application id")
    if not isinstance(observed, (tuple, list)):
        raise ConsentError("observations must be a tuple")
    for entry in observed:
        if not isinstance(entry, ObservedEntry):
            raise ConsentError("observations must be ObservedEntry")
    if ownership is not None and not isinstance(ownership, OwnershipRecord):
        raise ConsentError("ownership record required")
    if any(not entry.safe for entry in observed):
        return UNSAFE
    matches = [entry for entry in observed if entry.app_id == app_id]
    if not matches:
        return NOT_REGISTERED
    if len(matches) > 1:
        return DUPLICATE
    entry = matches[0]
    if ownership is None or ownership.digest_for(app_id) != entry.digest:
        return MODIFIED_OR_UNOWNED
    if not entry.enabled:
        return MODIFIED_OR_UNOWNED
    return REGISTERED


# --- documented filesystem boundary ---------------------------------------
# Everything below reads or writes only inside the caller-supplied root and is
# the sole place in this module where I/O happens.

def _paths(root: object) -> dict:
    base = Path(root)
    return {
        "root": base,
        "autostart": base / "autostart",
        "manifest": base / "autostart" / ".canopy-ownership.json",
    }


def _check_folders(paths: dict) -> None:
    for key in ("root", "autostart"):
        path = paths[key]
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ConsentError("unsafe registration directory")


def _read_ownership(paths: dict) -> Optional[OwnershipRecord]:
    manifest = paths["manifest"]
    if manifest.is_symlink() or not manifest.exists():
        return None
    if not manifest.is_file() or manifest.stat().st_size > MAX_MANIFEST_BYTES:
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    try:
        return parse_ownership(data)
    except ConsentError:
        return None


def _write_ownership(paths: dict, record: OwnershipRecord) -> None:
    manifest = paths["manifest"]
    temporary = manifest.with_name(manifest.name + ".tmp")
    with temporary.open("wb") as handle:
        handle.write(ownership_payload(record))
    os.replace(temporary, manifest)
    manifest.chmod(0o600)


def _read_observed(paths: dict) -> Tuple[ObservedEntry, ...]:
    folder = paths["autostart"]
    if not folder.exists():
        return ()
    entries = []
    for path in sorted(folder.glob("*.desktop")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            entries.append(ObservedEntry(path.stem or "invalid", "", "0" * 64,
                                         False, safe=False))
            continue
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8", "strict")
            parsed = parse_entry(text)
        except (OSError, UnicodeError, ConsentError):
            entries.append(ObservedEntry(path.stem or "invalid", "", "0" * 64,
                                         False, safe=False))
            continue
        entries.append(ObservedEntry(
            parsed.app_id,
            parsed.command,
            content_digest(raw),
            _field(text, "Hidden") == "false",
            safe=True,
        ))
    return tuple(entries)


def register(root: object, entry: object, consent: object) -> str:
    """Register ``entry`` only when consent is ``granted``; refuse duplicates.

    Bounded I/O boundary: creates the autostart directory inside ``root`` when
    needed, writes one ``<app_id>.desktop`` and updates the ownership manifest.
    An existing file, an unsafe directory or an unreadable manifest is refused
    before anything is written.
    """
    if not isinstance(entry, AutostartEntry):
        raise ConsentError("desired must be an AutostartEntry")
    paths = _paths(root)
    _check_folders(paths)
    observed = _read_observed(paths)
    if any(not item.safe for item in observed):
        raise ConsentError("unsafe or unreadable autostart directory")
    action = decide(consent, entry,
                    tuple(AutostartEntry(item.app_id, item.command)
                          for item in observed))
    if action != WRITE:
        return action

    folder = paths["autostart"]
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = folder / (entry.app_id + ".desktop")
    if target.exists() or target.is_symlink():
        raise ConsentError("autostart path already exists; refusing overwrite")
    ownership = _read_ownership(paths)
    if ownership is None and paths["manifest"].exists():
        raise ConsentError("unsafe or unreadable ownership record")
    ownership = ownership or OwnershipRecord()

    payload = desktop_payload(entry)
    created = False
    try:
        with target.open("xb") as handle:
            created = True
            handle.write(payload)
        target.chmod(0o600)
        _write_ownership(paths, ownership.with_entry(
            entry.app_id, content_digest(payload)))
    except (OSError, ValueError):
        if created:
            target.unlink(missing_ok=True)
        raise
    return WRITE


def status(root: object, app_id: object) -> str:
    """Return the registration state for ``app_id`` inside ``root``."""
    if type(app_id) is not str or not _ID.fullmatch(app_id):
        raise ConsentError("invalid application id")
    paths = _paths(root)
    try:
        _check_folders(paths)
    except ConsentError:
        return UNSAFE
    folder = paths["autostart"]
    if folder.exists() and (folder.is_symlink() or not folder.is_dir()):
        return UNSAFE
    return assess_status(app_id, _read_observed(paths), _read_ownership(paths))


def unregister(root: object, app_id: object) -> str:
    """Remove only an exact, owned entry; refuse duplicate or modified files."""
    state = status(root, app_id)
    if state == DUPLICATE:
        raise DuplicateEntryError("duplicate entries; removed nothing")
    if state != REGISTERED:
        raise ConsentError("not exact-byte owned; removed nothing")
    paths = _paths(root)
    target = paths["autostart"] / (app_id + ".desktop")
    ownership = _read_ownership(paths)
    if ownership is None:
        raise ConsentError("ownership changed during removal")
    try:
        digest = content_digest(target.read_bytes())
    except OSError as exc:
        raise ConsentError("entry vanished during removal") from exc
    if ownership.digest_for(app_id) != digest:
        raise ConsentError("ownership changed during removal")
    target.unlink()
    _write_ownership(paths, ownership.without(app_id))
    return UNREGISTERED
