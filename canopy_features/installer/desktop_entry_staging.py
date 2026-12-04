"""Stage a desktop launch entry and its ownership record as pure bytes.

The installer needs two artefacts for one launcher entry: a ``[Desktop Entry]``
payload with an escaped ``Exec`` field, and a small JSON ownership record that
pins the payload's SHA-256. This module builds both as bytes and verifies a
returned pair, so the escaping, digest and record-shape rules are reviewable
without a staging directory.

``quote_argument`` is desktop-entry quoting, not shell quoting: an argument is
double-quoted and any character that a desktop parser or a shell would treat
specially is refused rather than escaped. ``verify_staged`` classifies a
caller-supplied pair as ``OWNED``, ``MODIFIED_OR_UNMANAGED``, ``NOT_STAGED`` or
``UNSAFE``; a missing record never implies ownership.

It does not create a directory, open, write, rename, chmod or unlink a file,
resolve a path or a symlink, install or register the entry, launch anything,
poll, read a clock or use randomness. Writing the two blobs atomically, and
refusing to overwrite a user's existing files, remains the caller's job.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

SCHEMA = 1
DEFAULT_ENTRY = "org.canopy.ClassicLaunch.desktop"
RECORD_NAME = "ownership.json"

MAX_NAME_BYTES = 128
MAX_COMMENT_BYTES = 256
MAX_ICON_BYTES = 256
MAX_ARGUMENTS = 64
MAX_ARGUMENT_BYTES = 1024
MAX_PAYLOAD_BYTES = 8192
MAX_RECORD_BYTES = 4096

HEX = re.compile(r"[0-9a-f]{64}\Z")
FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.desktop\Z")

OWNED = "OWNED"
MODIFIED_OR_UNMANAGED = "MODIFIED_OR_UNMANAGED"
NOT_STAGED = "NOT_STAGED"
UNSAFE = "UNSAFE"
VERIFY_STATUSES: Tuple[str, ...] = (
    OWNED, MODIFIED_OR_UNMANAGED, NOT_STAGED, UNSAFE,
)

# Characters that are refused inside an Exec argument. A double quote or a
# backslash would need desktop-entry escaping that differs between readers,
# ``$`` and a backtick invite shell interpretation if the field is ever passed
# through a shell, ``%`` starts a field code, and control characters cannot be
# represented in a single-line value at all.
_BANNED = frozenset({'"', "\\", "$", "`", "%", "\n", "\r", "\x00"})
_FIELD_BANNED = frozenset({"\n", "\r", "\x00", "="})


class StagingError(ValueError):
    """Invalid entry field, argument or ownership record (fail closed)."""


def _text(value: object, what: str, limit: int) -> str:
    if type(value) is not str or not value:
        raise StagingError(what + " must be a non-empty string")
    if len(value.encode("utf-8")) > limit:
        raise StagingError(what + " exceeds the byte bound")
    if any(not char.isprintable() for char in value):
        raise StagingError(what + " contains a non-printable character")
    return value


def quote_argument(value: object) -> str:
    """Quote one Exec argument, refusing anything that needs escaping.

    Refusing is deliberate: the readers this entry targets disagree about
    backslash and quote escaping, so an argument that would need either is a
    bug in the caller, not something to encode optimistically.
    """
    if type(value) is not str or not value:
        raise StagingError("Exec arguments must be non-empty strings")
    if len(value.encode("utf-8")) > MAX_ARGUMENT_BYTES:
        raise StagingError("Exec argument exceeds the byte bound")
    if any(char in _BANNED for char in value):
        raise StagingError("unsupported character in desktop Exec argument")
    if any(not char.isprintable() for char in value):
        raise StagingError("Exec argument contains a non-printable character")
    return '"' + value + '"'


def build_entry(
    name: object,
    exec_args: Sequence[str],
    comment: object = None,
    icon: object = None,
) -> bytes:
    """Return UTF-8 bytes of one ``[Desktop Entry]`` with an escaped Exec.

    ``exec_args`` is the exact argv the launcher will run; nothing is added,
    expanded, split or resolved. An empty argv is refused, because an entry
    with no command would look launchable and do nothing.
    """
    label = _text(name, "name", MAX_NAME_BYTES)
    if any(char in label for char in _FIELD_BANNED):
        raise StagingError("invalid desktop entry name")
    if type(exec_args) not in (tuple, list):
        raise StagingError("exec_args must be a tuple or list of strings")
    if not exec_args:
        raise StagingError("Exec field requires at least one argument")
    if len(exec_args) > MAX_ARGUMENTS:
        raise StagingError("too many Exec arguments")
    command = " ".join(quote_argument(argument) for argument in exec_args)

    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        "Name=" + label,
    ]
    if comment is not None:
        note = _text(comment, "comment", MAX_COMMENT_BYTES)
        if any(char in note for char in _FIELD_BANNED):
            raise StagingError("invalid desktop entry comment")
        lines.append("Comment=" + note)
    lines.append("Exec=" + command)
    lines.append("Terminal=false")
    if icon is not None:
        icon_name = _text(icon, "icon", MAX_ICON_BYTES)
        if any(char in icon_name for char in _FIELD_BANNED):
            raise StagingError("invalid desktop entry icon")
        lines.append("Icon=" + icon_name)
    lines.append("Categories=Utility;")
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise StagingError("desktop entry exceeds the staged size limit")
    return payload


@dataclass(frozen=True)
class OwnershipRecord:
    """The record that pins one staged entry's exact bytes."""

    entry: str
    sha256: str
    schema: int = SCHEMA

    def __post_init__(self) -> None:
        if type(self.schema) is not int or self.schema != SCHEMA:
            raise StagingError("unsupported ownership record schema")
        if type(self.entry) is not str or not FILENAME.fullmatch(self.entry):
            raise StagingError("ownership record must name a desktop file")
        if type(self.sha256) is not str or not HEX.fullmatch(self.sha256):
            raise StagingError("ownership digest must be a lowercase SHA-256")

    def encode(self) -> bytes:
        """Return canonical, sorted-key JSON bytes for the record."""
        return json.dumps(
            {"schema": self.schema, "entry": self.entry, "sha256": self.sha256},
            sort_keys=True,
        ).encode("utf-8")

    @classmethod
    def decode(cls, raw: object) -> "OwnershipRecord":
        """Parse a record strictly; torn, foreign or oversized bytes refuse."""
        if type(raw) is str:
            data = raw
        elif isinstance(raw, (bytes, bytearray)):
            if len(raw) > MAX_RECORD_BYTES:
                raise StagingError("ownership record exceeds the byte bound")
            try:
                data = bytes(raw).decode("utf-8", "strict")
            except UnicodeError as exc:
                raise StagingError("ownership record is not UTF-8") from exc
        else:
            raise StagingError("ownership record must be bytes or str")
        if not data or len(data.encode("utf-8")) > MAX_RECORD_BYTES:
            raise StagingError("empty or oversized ownership record")
        try:
            payload = json.loads(data)
        except ValueError as exc:
            raise StagingError("ownership record is not valid JSON") from exc
        if type(payload) is not dict or set(payload) != {"schema", "entry", "sha256"}:
            raise StagingError("ownership record has unexpected fields")
        if type(payload["schema"]) is not int:
            raise StagingError("ownership record schema must be an int")
        return cls(payload["entry"], payload["sha256"], payload["schema"])


def payload_sha256(payload: object) -> str:
    """Return the lowercase SHA-256 of a bounded entry payload."""
    if not isinstance(payload, (bytes, bytearray)):
        raise StagingError("entry payload must be bytes")
    if not payload:
        raise StagingError("entry payload must not be empty")
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise StagingError("entry payload exceeds the staged size limit")
    return hashlib.sha256(bytes(payload)).hexdigest()


def make_record(payload: object, filename: object = DEFAULT_ENTRY) -> OwnershipRecord:
    """Build the ownership record for ``payload`` at ``filename``."""
    if not isinstance(filename, str) or not FILENAME.fullmatch(filename):
        raise StagingError("invalid staged entry filename")
    return OwnershipRecord(filename, payload_sha256(payload))


def verify_staged(
    payload: object,
    record: object,
    filename: object = DEFAULT_ENTRY,
) -> str:
    """Classify a staged payload/record pair without touching a directory.

    ``payload`` and ``record`` are the bytes the caller found (``None`` when
    the path was absent). A record for a different filename, a digest that
    does not match, or a payload without a record is never ``OWNED``.
    """
    if not isinstance(filename, str) or not FILENAME.fullmatch(filename):
        raise StagingError("invalid staged entry filename")
    if payload is None and record is None:
        return NOT_STAGED
    if payload is None or record is None:
        return MODIFIED_OR_UNMANAGED
    if not isinstance(payload, (bytes, bytearray)):
        return UNSAFE
    if len(payload) > MAX_PAYLOAD_BYTES:
        return UNSAFE
    try:
        marker: Optional[OwnershipRecord] = OwnershipRecord.decode(record)
    except StagingError:
        return MODIFIED_OR_UNMANAGED
    if marker is None or marker.entry != filename:
        return MODIFIED_OR_UNMANAGED
    if marker.sha256 != payload_sha256(payload):
        return MODIFIED_OR_UNMANAGED
    return OWNED
