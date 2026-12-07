"""Bounded, redacted, structured shell fault records as an immutable ledger.

A shell that hits a QML binding error, a failed session call or a crashed
helper needs to record what happened without growing memory, leaking a token
into a log, or acquiring a background worker. The ledger here is a tuple of
frozen :class:`FaultRecord` values: :func:`record_fault` returns a new ledger,
and :func:`append_fault` drops the oldest record once the capacity is reached.
Sequence numbers are supplied by the caller, so replaying the same inputs
produces exactly the same ledger.

Message text is redacted (bearer credentials and secret-shaped assignments)
and cut to a byte bound with a visible ellipsis. Context values must be
scalars; a nested dict, list or executable object is refused rather than
stringified, and a credential-bearing field name is refused rather than
silently emptied.

It does not poll, sleep, run a thread or service, launch or attach to Qt, keep
a file, socket or ring buffer outside the returned tuple, read a clock, or
generate identifiers. It also cannot prove that a diagnostic line it matched
came from Canopy: the caller owns stderr and the process lifecycle.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

from canopy_core.host_events import FIELD, FORBIDDEN_FIELDS

SCHEMA_VERSION = 1
MAX_RECORDS = 256
MAX_MESSAGE_BYTES = 512
MAX_COMPONENT_BYTES = 64
MAX_CODE_BYTES = 64
MAX_CONTEXT_FIELDS = 8
MAX_CONTEXT_VALUE_BYTES = 256
MAX_STDERR_BYTES = 65_536
MAX_DIAGNOSTIC_LINES = 32

SEVERITIES: Tuple[str, ...] = ("debug", "info", "warning", "error", "critical")

LABEL = re.compile(r"[A-Za-z][A-Za-z0-9_.:/-]{0,63}\Z")
REDACTED = "[REDACTED]"
ELLIPSIS = "\u2026"

# Actionable QML runtime diagnostics, mirrored from the smoke harness so this
# module does not depend on a CLI helper. Benign Qt notices are not matched.
QML_MARKERS: Tuple[str, ...] = (
    "Unable to assign",
    "ReferenceError:",
    "TypeError:",
    "Binding loop detected",
    "QQmlApplicationEngine failed to load component",
)

_SECRET_PAIR = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|apikey|authorization|"
    r"credential|credentials|cookie|private[_-]?key|access[_-]?key)\b"
    r"(\s*[:=]\s*)(?!\[REDACTED\])(?!bearer\b)([^\s,;]+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
# ``host_events`` covers the common names; these extend the fault-context set.
EXTRA_FORBIDDEN = frozenset({
    "api_key", "apikey", "access_key", "passwd", "credentials", "privatekey",
})
SCALAR_TYPES = (str, int, float, bool, type(None))


class FaultRecordError(ValueError):
    """Invalid fault input: bad type, bound, severity or context key."""


def _bound(text: str, limit: int) -> str:
    """Return ``text`` cut to at most ``limit`` UTF-8 bytes."""
    try:
        data = text.encode("utf-8", "strict")
    except UnicodeError as exc:
        raise FaultRecordError("fault text is not valid UTF-8") from exc
    if len(data) <= limit:
        return text
    keep = max(0, limit - len(ELLIPSIS.encode("utf-8")))
    return data[:keep].decode("utf-8", "ignore") + ELLIPSIS


def redact(text: object) -> str:
    """Replace bearer credentials and secret-shaped assignments in ``text``.

    Bearer credentials are stripped first: otherwise an ``Authorization:``
    rule could consume the word "Bearer" and leave the token itself intact.
    """
    if type(text) is not str:
        raise FaultRecordError("redact expects a str")
    if "\x00" in text:
        raise FaultRecordError("fault text contains NUL")
    text = _BEARER.sub("Bearer " + REDACTED, text)
    return _SECRET_PAIR.sub(
        lambda match: match.group(1) + match.group(2) + REDACTED, text)


def _label(value: object, limit: int, what: str) -> str:
    if type(value) is not str or not LABEL.fullmatch(value):
        raise FaultRecordError("invalid " + what)
    return _bound(value, limit)


def _context_value(key: str, value: object) -> object:
    if type(value) is str:
        return _bound(redact(value), MAX_CONTEXT_VALUE_BYTES)
    if type(value) is bool or value is None:
        return value
    if type(value) is int:
        if abs(value) > 1_000_000_000_000:
            raise FaultRecordError("context integer exceeds the bound")
        return value
    if type(value) is float:
        if not math.isfinite(value) or abs(value) > 1_000_000_000_000:
            raise FaultRecordError("context float is non-finite or unbounded")
        return value
    raise FaultRecordError("nested or untrusted context value for " + key)


def encode_context(context: object) -> Tuple[Tuple[str, object], ...]:
    """Validate a fault context mapping into sorted immutable pairs."""
    if context is None:
        return ()
    if type(context) is not dict or len(context) > MAX_CONTEXT_FIELDS:
        raise FaultRecordError("invalid or oversized fault context")
    encoded = []
    for key, value in context.items():
        if (type(key) is not str or not FIELD.fullmatch(key)
                or key.casefold() in FORBIDDEN_FIELDS
                or key.casefold() in EXTRA_FORBIDDEN):
            raise FaultRecordError("unsupported fault context field name")
        encoded.append((key, _context_value(key, value)))
    return tuple(sorted(encoded))


@dataclass(frozen=True)
class FaultRecord:
    """One immutable, redacted, structured fault record."""

    sequence: int
    severity: str
    component: str
    code: str
    message: str
    context: Tuple[Tuple[str, object], ...] = ()
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if type(self.schema_version) is not int or self.schema_version != SCHEMA_VERSION:
            raise FaultRecordError("unsupported fault schema version")
        if type(self.sequence) is not int or not 1 <= self.sequence <= 2 ** 63 - 1:
            raise FaultRecordError("fault sequence must be a positive int")
        if type(self.severity) is not str or self.severity not in SEVERITIES:
            raise FaultRecordError("unsupported fault severity")
        _label(self.component, MAX_COMPONENT_BYTES, "component")
        _label(self.code, MAX_CODE_BYTES, "code")
        if type(self.message) is not str or not self.message:
            raise FaultRecordError("fault message must be a non-empty string")
        if len(self.message.encode("utf-8")) > MAX_MESSAGE_BYTES:
            raise FaultRecordError("fault message exceeds the byte bound")
        if type(self.context) is not tuple or len(self.context) > MAX_CONTEXT_FIELDS:
            raise FaultRecordError("invalid or oversized fault context")
        for entry in self.context:
            if type(entry) is not tuple or len(entry) != 2:
                raise FaultRecordError("fault context must be (name, value) pairs")
            name, value = entry
            if (type(name) is not str or not FIELD.fullmatch(name)
                    or name.casefold() in FORBIDDEN_FIELDS
                    or name.casefold() in EXTRA_FORBIDDEN):
                raise FaultRecordError("unsupported fault context field name")
            if type(value) is not str and type(value) not in (
                    int, float, bool, type(None)):
                raise FaultRecordError("fault context value must be a scalar")

    @property
    def fields(self) -> Mapping:
        """Read-only view of the fault context."""
        return MappingProxyType(dict(self.context))

    def to_dict(self) -> dict:
        """Plain, exportable snapshot (no live references)."""
        return {
            "schema_version": self.schema_version,
            "sequence": self.sequence,
            "severity": self.severity,
            "component": self.component,
            "code": self.code,
            "message": self.message,
            "context": dict(self.context),
        }


def new_fault(
    sequence: int,
    component: object,
    code: object,
    message: object,
    severity: object = "error",
    context: object = None,
) -> FaultRecord:
    """Build one validated record without touching any ledger."""
    if type(severity) is not str or severity not in SEVERITIES:
        raise FaultRecordError("unsupported fault severity")
    if type(message) is not str or not message:
        raise FaultRecordError("fault message must be a non-empty string")
    safe_message = _bound(redact(message), MAX_MESSAGE_BYTES)
    return FaultRecord(
        sequence,
        severity,
        _label(component, MAX_COMPONENT_BYTES, "component"),
        _label(code, MAX_CODE_BYTES, "code"),
        safe_message,
        encode_context(context),
    )


def _capacity(value: object) -> int:
    if type(value) is not int or not 1 <= value <= MAX_RECORDS:
        raise FaultRecordError("invalid ledger capacity")
    return value


def _existing(records) -> Tuple[FaultRecord, ...]:
    if type(records) not in (tuple, list):
        raise FaultRecordError("ledger must be a tuple of FaultRecord")
    ledger = tuple(records)
    for record in ledger:
        if not isinstance(record, FaultRecord):
            raise FaultRecordError("ledger must contain FaultRecord values")
    return ledger


def append_fault(
    records: object,
    fault: object,
    capacity: object = MAX_RECORDS,
) -> Tuple[FaultRecord, ...]:
    """Return a new ledger with ``fault`` appended, oldest dropped at capacity."""
    ledger = _existing(records)
    limit = _capacity(capacity)
    if not isinstance(fault, FaultRecord):
        raise FaultRecordError("fault must be a FaultRecord")
    if ledger and fault.sequence <= ledger[-1].sequence:
        raise FaultRecordError("fault sequence must increase")
    return (ledger + (fault,))[-limit:]


def record_fault(
    records: object,
    sequence: object,
    component: object,
    code: object,
    message: object,
    severity: object = "error",
    context: object = None,
    capacity: object = MAX_RECORDS,
) -> Tuple[FaultRecord, ...]:
    """Build one record and append it in a single call."""
    fault = new_fault(sequence, component, code, message, severity, context)
    return append_fault(records, fault, capacity)


def snapshot(records: object) -> Tuple[dict, ...]:
    """Return exportable record dicts, oldest first."""
    return tuple(record.to_dict() for record in _existing(records))


def qml_diagnostics(stderr: object) -> Tuple[str, ...]:
    """Return actionable QML diagnostics found in bounded stderr bytes.

    The raw stream is never stored; only matched lines are returned, at most
    :data:`MAX_DIAGNOSTIC_LINES`. Non-bytes input is refused instead of
    coerced, so a caller cannot accidentally hand over a str it expects to be
    decoded twice.
    """
    if not isinstance(stderr, (bytes, bytearray)):
        raise FaultRecordError("stderr must be bytes")
    if len(stderr) > MAX_STDERR_BYTES:
        raise FaultRecordError("stderr exceeds the diagnostic byte bound")
    lines = bytes(stderr).decode("utf-8", "replace").splitlines()
    found = []
    for line in lines:
        if any(marker in line for marker in QML_MARKERS):
            found.append(_bound(line, MAX_MESSAGE_BYTES))
            if len(found) >= MAX_DIAGNOSTIC_LINES:
                break
    return tuple(found)


def record_diagnostics(
    records,
    stderr: object,
    next_sequence: int,
    capacity: object = MAX_RECORDS,
) -> Tuple[Tuple[FaultRecord, ...], Tuple[FaultRecord, ...]]:
    """Append one critical record per matched QML diagnostic line.

    Returns ``(ledger, added)``. Sequence numbers start at ``next_sequence``
    and increase per added record; the caller owns the counter so the ledger
    stays deterministic across process restarts.
    """
    ledger = _existing(records)
    limit = _capacity(capacity)
    if type(next_sequence) is not int or next_sequence < 1:
        raise FaultRecordError("next_sequence must be a positive int")
    added = []
    sequence = next_sequence
    for line in qml_diagnostics(stderr):
        fault = new_fault(
            sequence, "classic-qt", "qml.diagnostic", line, "critical")
        ledger = append_fault(ledger, fault, limit)
        added.append(fault)
        sequence += 1
    return ledger, tuple(added)
