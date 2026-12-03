"""Offline validator and reverter for interrupted dock pin-order transactions.

Models one pin reorder as a checksummed journal record with three phases
(``prepared``, ``committed``, ``reverted``) and derives a :class:`RecoveryPlan`
by comparing that record with the live order and a trusted baseline. Every
decision is a pure function of its arguments: no Qt, no filesystem access, no
polling, no clock, no randomness, no background service and no privileged or
networked call. Encoding the journal to canonical bytes is pure; the caller
owns durable storage and applies the returned plan.

It does not prove a working dock or a completed reorder. A compiled host must
persist the journal atomically before applying an order, and must treat
``INVALID``/``CONFLICT`` as a refusal rather than guessing a new order. Torn,
truncated, oversized or checksum-mismatched journals never produce a write.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from typing import Optional, Tuple

FORMAT_VERSION = 1
PHASES: Tuple[str, ...] = ("prepared", "committed", "reverted")

MAX_PINS = 64
MAX_PIN_ID_BYTES = 128
MAX_JOURNAL_BYTES = 16_384
MAX_TRANSACTION_ID_BYTES = 64

TRANSACTION_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")
PIN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,127}\Z")
CHECKSUM = re.compile(r"sha256:[0-9a-f]{64}\Z")

_KEYS = frozenset(("version", "transaction_id", "phase", "before",
                   "after", "checksum"))
_FIELDS = frozenset(("version", "transaction_id", "phase", "before", "after"))

CLEAN = "CLEAN"
DISCARD = "DISCARD"
REVERT = "REVERT"
APPLY = "APPLY"
CONFLICT = "CONFLICT"
INVALID = "INVALID"
STATUSES: Tuple[str, ...] = (CLEAN, DISCARD, REVERT, APPLY, CONFLICT, INVALID)


class PinOrderError(ValueError):
    """Invalid journal, pin order, transaction ID or phase."""


def _valid_order(value: object, label: str) -> Tuple[str, ...]:
    if type(value) not in (list, tuple):
        raise PinOrderError(label + " must be an ordered sequence")
    if len(value) > MAX_PINS:
        raise PinOrderError(label + " exceeds the pin bound")
    seen = set()
    order = []
    for pin in value:
        if type(pin) is not str or not PIN_ID.fullmatch(pin):
            raise PinOrderError("invalid pin id in " + label)
        if len(pin.encode("ascii")) > MAX_PIN_ID_BYTES:
            raise PinOrderError("pin id exceeds byte bound in " + label)
        if pin in seen:
            raise PinOrderError("duplicate pin in " + label)
        seen.add(pin)
        order.append(pin)
    return tuple(order)


@dataclass(frozen=True)
class Transaction:
    """Checksummed journal record for one pin reorder attempt."""

    transaction_id: str
    phase: str
    before: Tuple[str, ...]
    after: Tuple[str, ...]

    def __post_init__(self) -> None:
        if (type(self.transaction_id) is not str
                or not TRANSACTION_ID.fullmatch(self.transaction_id)
                or len(self.transaction_id) > MAX_TRANSACTION_ID_BYTES):
            raise PinOrderError("invalid transaction id")
        if type(self.phase) is not str or self.phase not in PHASES:
            raise PinOrderError("invalid transaction phase")
        before = _valid_order(self.before, "before")
        after = _valid_order(self.after, "after")
        if set(before) != set(after):
            raise PinOrderError("reorder must preserve the pin set")
        object.__setattr__(self, "before", before)
        object.__setattr__(self, "after", after)


@dataclass(frozen=True)
class RecoveryPlan:
    """Decision for the host: what to write and whether to clear the journal.

    ``order`` is empty unless the status asks for a write, so a caller cannot
    accidentally apply a stale list on ``CLEAN``, ``DISCARD`` or ``CONFLICT``.
    """

    status: str
    order: Tuple[str, ...] = ()
    note: str = ""

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise PinOrderError("unknown recovery status")
        if self.status in (REVERT, APPLY):
            _valid_order(self.order, "plan order")
        elif self.order:
            raise PinOrderError("only a write plan may carry an order")

    @property
    def should_write_order(self) -> bool:
        return self.status in (REVERT, APPLY)

    @property
    def should_clear_journal(self) -> bool:
        return self.status in (CLEAN, DISCARD, REVERT, APPLY)


def new_transaction(
    transaction_id: object, before: object, after: object,
) -> Transaction:
    """Start a ``prepared`` reorder; the caller persists ``encode()`` atomically."""
    return Transaction(transaction_id, "prepared", before, after)


def with_phase(transaction: object, phase: object) -> Transaction:
    """Return an equivalent record at another lifecycle phase."""
    if not isinstance(transaction, Transaction):
        raise PinOrderError("transaction must be a Transaction")
    return Transaction(transaction.transaction_id, phase,
                       transaction.before, transaction.after)


def _fields(transaction: Transaction) -> dict:
    return {
        "version": FORMAT_VERSION,
        "transaction_id": transaction.transaction_id,
        "phase": transaction.phase,
        "before": list(transaction.before),
        "after": list(transaction.after),
    }


def _checksum(fields: dict) -> str:
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True).encode("ascii")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def encode(transaction: object) -> bytes:
    """Serialize a transaction to canonical, checksummed ASCII bytes.

    Pure: the bytes are returned, never written. A host must write them
    atomically (temporary file plus rename) to make the journal meaningful.
    """
    if not isinstance(transaction, Transaction):
        raise PinOrderError("transaction must be a Transaction")
    fields = _fields(transaction)
    payload = dict(fields)
    payload["checksum"] = _checksum(fields)
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def decode(raw: object) -> Transaction:
    """Parse a journal strictly. Torn, truncated or corrupt input fails closed."""
    if type(raw) is str:
        try:
            data = raw.encode("utf-8", "strict")
        except UnicodeError as exc:
            raise PinOrderError("journal is not valid UTF-8") from exc
    elif type(raw) in (bytes, bytearray):
        data = bytes(raw)
    else:
        raise PinOrderError("journal must be bytes or str")
    if not data:
        raise PinOrderError("empty journal")
    if len(data) > MAX_JOURNAL_BYTES:
        raise PinOrderError("journal exceeds size bound")
    try:
        payload = json.loads(data.decode("utf-8", "strict"))
    except (UnicodeError, ValueError) as exc:
        raise PinOrderError("journal is truncated or corrupt") from exc
    if type(payload) is not dict:
        raise PinOrderError("journal root must be an object")
    if set(payload) != _KEYS:
        raise PinOrderError("journal has missing or extra fields")
    if type(payload["version"]) is not int or payload["version"] != FORMAT_VERSION:
        raise PinOrderError("unsupported journal version")
    checksum = payload["checksum"]
    if type(checksum) is not str or not CHECKSUM.fullmatch(checksum):
        raise PinOrderError("malformed journal checksum")
    fields = {key: payload[key] for key in _FIELDS}
    if not hmac.compare_digest(checksum, _checksum(fields)):
        raise PinOrderError("journal checksum mismatch")
    return Transaction(fields["transaction_id"], fields["phase"],
                       fields["before"], fields["after"])


def plan_recovery(
    raw_journal: Optional[object],
    current_order: object,
    baseline: object,
) -> RecoveryPlan:
    """Compare journal, live order and last known-good baseline.

    Never overwrites state on an unknown or torn journal: when the live order
    still equals the trusted baseline the journal is merely discarded, and when
    it has diverged the plan is ``INVALID`` so the host stops instead of
    writing a guessed order.
    """
    current = _valid_order(current_order, "current order")
    base = _valid_order(baseline, "baseline order")
    if raw_journal is None:
        return RecoveryPlan(CLEAN, (), "no journal")

    try:
        transaction = decode(raw_journal)
    except PinOrderError:
        if current == base:
            return RecoveryPlan(DISCARD, (), "torn journal; state at baseline")
        return RecoveryPlan(INVALID, (), "torn journal; state diverged")

    before, after = transaction.before, transaction.after
    if transaction.phase == "prepared":
        if current == before:
            return RecoveryPlan(DISCARD, (), "prepared, never applied")
        if current == after:
            return RecoveryPlan(REVERT, before, "applied before commit")
    elif transaction.phase == "committed":
        if current == after:
            return RecoveryPlan(DISCARD, (), "commit complete")
        if current == before:
            return RecoveryPlan(APPLY, after, "commit recorded, order not applied")
    else:
        if current == before:
            return RecoveryPlan(DISCARD, (), "revert complete")
        if current == after:
            return RecoveryPlan(REVERT, before, "revert recorded, not applied")
    return RecoveryPlan(CONFLICT, (), "state matches neither journal side")
