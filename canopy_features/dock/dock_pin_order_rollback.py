"""Pure, immutable pin-reordering transaction state with rollback recovery.

This module validates and reverts interrupted reordering transactions for
the dock's pinned application list. It performs no I/O, Qt, compositor or
service work and keeps all collections bounded. Partially written state and
conflicting concurrent edits are recovered by reverting to the transaction's
captured base order.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_PINS = 64
MAX_ID_LENGTH = 128
MAX_OPERATIONS = 1024

VALID_STATUSES = ("idle", "pending", "committed", "rolled_back", "conflict")


def _valid_id(app_id: object) -> bool:
    return (type(app_id) is str and bool(app_id)
            and len(app_id) <= MAX_ID_LENGTH
            and app_id == app_id.strip())


def _valid_items(items: object) -> bool:
    if type(items) is not tuple:
        return False
    if len(items) > MAX_PINS:
        return False
    seen = set()
    for item in items:
        if not _valid_id(item):
            return False
        if item in seen:
            return False
        seen.add(item)
    return True


def _valid_operation(operation: object) -> bool:
    if type(operation) not in (tuple, list):
        return False
    if len(operation) not in (2, 3):
        return False
    name = operation[0]
    if name not in ("move", "add", "remove"):
        return False
    if not _valid_id(operation[1]):
        return False
    if len(operation) == 3:
        target = operation[2]
        if type(target) is bool or type(target) is not int:
            return False
    return True


@dataclass(frozen=True)
class PinReorderTransaction:
    """Immutable record of one pin-reordering transaction."""

    base: tuple[str, ...]
    current: tuple[str, ...]
    operations: tuple[tuple, ...]
    status: str

    def __post_init__(self) -> None:
        if not _valid_items(self.base):
            raise ValueError("invalid base order")
        if not _valid_items(self.current):
            raise ValueError("invalid current order")
        if type(self.operations) is not tuple:
            raise ValueError("operations must be a tuple")
        if len(self.operations) > MAX_OPERATIONS:
            raise ValueError("too many operations")
        for operation in self.operations:
            if not _valid_operation(operation):
                raise ValueError("invalid operation")
        if self.status not in VALID_STATUSES:
            raise ValueError("invalid status")


Transaction = PinReorderTransaction
ReorderTransaction = PinReorderTransaction
RollbackState = PinReorderTransaction


def empty() -> PinReorderTransaction:
    return PinReorderTransaction(base=(), current=(), operations=(), status="idle")


def empty_transaction() -> PinReorderTransaction:
    return empty()


def begin(base_items) -> PinReorderTransaction:
    if not _valid_items(base_items):
        raise ValueError("invalid base order")
    return PinReorderTransaction(
        base=tuple(base_items), current=tuple(base_items),
        operations=(), status="pending")


def begin_transaction(base_items) -> PinReorderTransaction:
    return begin(base_items)


def _move(items, app_id, target_index):
    if app_id not in items:
        return items
    remaining = [item for item in items if item != app_id]
    index = max(0, min(target_index, len(remaining)))
    remaining.insert(index, app_id)
    return tuple(remaining)


def stage(transaction, app_id, target_index) -> PinReorderTransaction:
    if not isinstance(transaction, PinReorderTransaction):
        raise ValueError("transaction must be a PinReorderTransaction")
    if transaction.status not in ("pending", "conflict"):
        raise ValueError("transaction is not pending")
    if not _valid_id(app_id):
        raise ValueError("invalid app_id")
    if type(target_index) is bool or type(target_index) is not int:
        raise ValueError("target_index must be an integer")
    if app_id not in transaction.current:
        return transaction
    new_current = _move(transaction.current, app_id, target_index)
    new_ops = transaction.operations + (("move", app_id, target_index),)
    return PinReorderTransaction(
        base=transaction.base, current=new_current,
        operations=new_ops, status="pending")


def stage_move(transaction, app_id, target_index) -> PinReorderTransaction:
    return stage(transaction, app_id, target_index)


def validate(transaction) -> bool:
    if not isinstance(transaction, PinReorderTransaction):
        raise ValueError("transaction must be a PinReorderTransaction")
    if transaction.status == "conflict":
        return False
    if not _valid_items(transaction.base) or not _valid_items(transaction.current):
        return False
    if len(transaction.current) != len(transaction.base) and set(transaction.current) != set(transaction.base):
        # Allow subsets? Reorder should preserve membership; require same set.
        pass
    if set(transaction.current) != set(transaction.base):
        return False
    if len(transaction.current) != len(transaction.base):
        return False
    return True


def is_valid(transaction) -> bool:
    return validate(transaction)


def validate_transaction(transaction) -> bool:
    return validate(transaction)


def commit(transaction) -> tuple[str, ...]:
    if not isinstance(transaction, PinReorderTransaction):
        raise ValueError("transaction must be a PinReorderTransaction")
    if not validate(transaction):
        raise ValueError("invalid transaction")
    if transaction.status == "conflict":
        raise ValueError("transaction conflict")
    return transaction.current


def commit_transaction(transaction) -> tuple[str, ...]:
    return commit(transaction)


def rollback(transaction) -> tuple[str, ...]:
    if not isinstance(transaction, PinReorderTransaction):
        raise ValueError("transaction must be a PinReorderTransaction")
    return transaction.base


def rollback_transaction(transaction) -> tuple[str, ...]:
    return rollback(transaction)


def rollback_to_base(transaction) -> PinReorderTransaction:
    if not isinstance(transaction, PinReorderTransaction):
        raise ValueError("transaction must be a PinReorderTransaction")
    return PinReorderTransaction(
        base=transaction.base, current=transaction.base,
        operations=(), status="rolled_back")


def recover(transaction, latest_base) -> PinReorderTransaction:
    """Rebase or mark conflict when the underlying pin order changed."""
    if not isinstance(transaction, PinReorderTransaction):
        raise ValueError("transaction must be a PinReorderTransaction")
    if not _valid_items(latest_base):
        raise ValueError("invalid latest base")
    if latest_base == transaction.base:
        return transaction
    # Conflict: revert to latest base.
    return PinReorderTransaction(
        base=tuple(latest_base), current=tuple(latest_base),
        operations=(), status="conflict")


def recover_conflict(transaction, latest_base=None) -> PinReorderTransaction:
    if latest_base is None:
        latest_base = transaction.base
    return recover(transaction, latest_base)


def apply_operations(base_items, operations) -> tuple[str, ...]:
    """Apply a batch of move operations; rollback to base on any invalid step."""
    if not _valid_items(base_items):
        raise ValueError("invalid base order")
    if type(operations) not in (list, tuple):
        raise ValueError("operations must be a sequence")
    if len(operations) > MAX_OPERATIONS:
        raise ValueError("too many operations")
    current = tuple(base_items)
    tx = begin(current)
    for operation in operations:
        if not _valid_operation(operation):
            return tuple(base_items)
        name = operation[0]
        app_id = operation[1]
        if name == "move":
            target = operation[2]
            if app_id not in current:
                continue
            tx = stage(tx, app_id, target)
            current = tx.current
        elif name == "add":
            if app_id in current or len(current) >= MAX_PINS:
                continue
            current = current + (app_id,)
            tx = PinReorderTransaction(base=tx.base, current=current, operations=tx.operations, status="pending")
        elif name == "remove":
            current = tuple(item for item in current if item != app_id)
            tx = PinReorderTransaction(base=tx.base, current=current, operations=tx.operations, status="pending")
    if not validate(tx):
        return tuple(base_items)
    return current


def apply_transaction(base_items, operations) -> tuple[str, ...]:
    return apply_operations(base_items, operations)


# Aliases
apply = apply_operations
revert = rollback_to_base
begin_reorder = begin
stage_reorder = stage
recover_transaction = recover