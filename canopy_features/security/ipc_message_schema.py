"""Versioned, bounded validation of trusted Shell Host IPC envelopes.

Trusted host code calls :func:`validate_message` before dispatch. The envelope
is a mapping with an exact key set: a protocol version, one of the host event
topics, a non-negative sequence number, a small scalar payload and an optional
list of target identifiers. Validation returns a frozen :class:`IpcMessage`
whose payload is a read-only mapping, so a validated message cannot be edited
after the fact.

A field name that looks credential-bearing is refused, not redacted: a payload
that carries a password has no legitimate place on this bus, and silently
dropping it would let the sender believe it was delivered. Bounds are checked
before traversal, so an oversized payload or target list costs no iteration.

This is shape validation, not authentication: it does not verify a signature,
a peer identity or a capability, does not sandbox the caller, does not open a
socket, start a service, poll, dispatch or execute anything, and it makes no
claim about a Qt or Linux Mint integration. A host that trusts a message
because it passed here would be wrong; trust comes from the caller boundary.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Tuple

from canopy_core.host_events import (
    FIELD,
    FORBIDDEN_FIELDS,
    MAX_PAYLOAD_FIELDS,
    MAX_VALUE_BYTES,
    PROTOCOL_VERSION,
    TOPICS,
    HostEventError,
)

SCHEMA_VERSION = PROTOCOL_VERSION
MAX_SEQUENCE = 1_000_000_000
MAX_TARGETS = 8
MAX_MESSAGE_KEYS = 5
TARGET = re.compile(r"[a-z][a-z0-9_.]{0,63}\Z")

MESSAGE_KEYS = frozenset({"version", "topic", "sequence", "payload", "targets"})
REQUIRED_KEYS = MESSAGE_KEYS - {"targets"}

# Mirrored from the host-event encoder on purpose: ``host_events`` keeps its
# compound-credential rule private, and importing a private name across a
# module boundary is not a contract. These words are refused inside any field
# name; the short aliases are refused only as whole underscore components so
# ordinary names such as "keyboard_layout" stay valid.
CREDENTIAL_WORDS = frozenset({
    "token", "secret", "password", "passwd", "credential", "apikey",
    "privatekey", "accesstoken", "refreshtoken", "passphrase",
})
CREDENTIAL_PARTS = frozenset({
    "pw", "pwd", "pass", "key", "api", "auth", "cookie", "bearer",
    "private", "signature", "cert", "certificate", "accesskey",
})


class IpcSchemaError(ValueError):
    """Malformed, unsupported or oversized IPC message envelope."""


def _is_credential_name(folded: str) -> bool:
    if any(word in folded for word in CREDENTIAL_WORDS):
        return True
    return any(part in CREDENTIAL_PARTS for part in folded.split("_") if part)


def _encode_payload(payload: object) -> Tuple[Tuple[str, object], ...]:
    """Validate a scalar payload and return sorted immutable field pairs."""
    if type(payload) is not dict or len(payload) > MAX_PAYLOAD_FIELDS:
        raise IpcSchemaError("invalid or oversized IPC payload")
    fields = []
    for key, value in payload.items():
        if type(key) is not str or not FIELD.fullmatch(key):
            raise IpcSchemaError("unsupported IPC payload field name")
        folded = key.casefold()
        if folded in FORBIDDEN_FIELDS or _is_credential_name(folded):
            raise IpcSchemaError("unsupported IPC payload field name")
        if type(value) is str:
            try:
                encoded = value.encode("utf-8", "strict")
            except UnicodeError as exc:
                raise IpcSchemaError("invalid UTF-8 IPC payload value") from exc
            if len(encoded) > MAX_VALUE_BYTES:
                raise IpcSchemaError("IPC payload string exceeds the bound")
        elif type(value) is int:
            if abs(value) > 1_000_000_000_000:
                raise IpcSchemaError("IPC payload integer exceeds the bound")
        elif type(value) is float:
            if not math.isfinite(value) or abs(value) > 1_000_000_000_000:
                raise IpcSchemaError("non-finite or unbounded IPC float")
        elif type(value) not in (bool, type(None)):
            raise IpcSchemaError("nested, executable or untrusted IPC value")
        fields.append((key, value))
    return tuple(sorted(fields))


@dataclass(frozen=True)
class IpcMessage:
    """Immutable canonical form of an accepted envelope."""

    version: int
    topic: str
    sequence: int
    fields: Tuple[Tuple[str, object], ...] = ()
    targets: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version != SCHEMA_VERSION:
            raise IpcSchemaError("unsupported IPC schema version")
        if type(self.topic) is not str or self.topic not in TOPICS:
            raise IpcSchemaError("unsupported IPC topic")
        if type(self.sequence) is not int or not 0 <= self.sequence <= MAX_SEQUENCE:
            raise IpcSchemaError("invalid IPC sequence number")
        if type(self.fields) is not tuple or len(self.fields) > MAX_PAYLOAD_FIELDS:
            raise IpcSchemaError("invalid or oversized IPC payload fields")
        for entry in self.fields:
            if type(entry) is not tuple or len(entry) != 2:
                raise IpcSchemaError("IPC payload fields must be (name, value) pairs")
            name, value = entry
            if type(name) is not str or type(value) not in (
                    str, int, float, bool, type(None)):
                raise IpcSchemaError("IPC payload field is not a validated pair")
            if (not FIELD.fullmatch(name)
                    or name.casefold() in FORBIDDEN_FIELDS
                    or _is_credential_name(name.casefold())):
                raise IpcSchemaError("unsupported IPC payload field name")
        if type(self.targets) is not tuple or len(self.targets) > MAX_TARGETS:
            raise IpcSchemaError("invalid or oversized IPC target list")
        for target in self.targets:
            if type(target) is not str or not TARGET.fullmatch(target):
                raise IpcSchemaError("unsupported IPC target id")
        if len(set(self.targets)) != len(self.targets):
            raise IpcSchemaError("duplicate IPC target id")

    @property
    def payload(self) -> Mapping:
        """Read-only mapping; callers cannot mutate the validated payload."""
        return MappingProxyType(dict(self.fields))

    def as_mapping(self) -> dict:
        """Plain exportable envelope (a copy, not a live view)."""
        return {
            "version": self.version,
            "topic": self.topic,
            "sequence": self.sequence,
            "payload": dict(self.fields),
            "targets": list(self.targets),
        }


def _valid_targets(raw) -> Tuple[str, ...]:
    if type(raw) not in (list, tuple):
        raise IpcSchemaError("IPC targets must be a list or tuple")
    if len(raw) > MAX_TARGETS:  # checked before iteration, so giants are cheap
        raise IpcSchemaError("IPC target collection exceeds the bound")
    targets = []
    for target in raw:
        if type(target) is not str or not TARGET.fullmatch(target):
            raise IpcSchemaError("unsupported IPC target id")
        targets.append(target)
    if len(set(targets)) != len(targets):
        raise IpcSchemaError("duplicate IPC target id")
    return tuple(sorted(targets))


def validate_message(message: object) -> IpcMessage:
    """Return an immutable :class:`IpcMessage` or raise :class:`IpcSchemaError`.

    The caller's mapping is never mutated. An envelope with unknown keys is
    refused rather than trimmed: a sender that adds a field has changed the
    protocol and must version it.
    """
    if type(message) is not dict:
        raise IpcSchemaError("IPC message must be a dict")
    if len(message) > MAX_MESSAGE_KEYS or not MESSAGE_KEYS.issuperset(message):
        raise IpcSchemaError("unsupported IPC message envelope")
    if not REQUIRED_KEYS.issubset(message):
        raise IpcSchemaError("incomplete IPC message envelope")
    version = message["version"]
    if type(version) is not int or version != SCHEMA_VERSION:
        raise IpcSchemaError("unsupported IPC schema version")
    topic = message["topic"]
    if type(topic) is not str or topic not in TOPICS:
        raise IpcSchemaError("unsupported IPC topic")
    sequence = message["sequence"]
    if type(sequence) is not int or not 0 <= sequence <= MAX_SEQUENCE:
        raise IpcSchemaError("invalid IPC sequence number")
    try:
        fields = _encode_payload(message["payload"])
    except HostEventError as exc:
        raise IpcSchemaError("invalid or oversized IPC payload") from exc
    targets = _valid_targets(message["targets"]) if "targets" in message else ()
    return IpcMessage(version, topic, sequence, fields, targets)
