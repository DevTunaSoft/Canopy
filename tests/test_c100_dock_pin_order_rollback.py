"""Offline regression tests for pin reordering transaction rollback."""
from __future__ import annotations

import dataclasses
import inspect
import unittest

from canopy_features.dock import dock_pin_order_rollback as rollback


class PinOrderRollbackTests(unittest.TestCase):
    def test_empty_transaction(self):
        tx = rollback.empty()
        self.assertEqual(tx.base, ())
        self.assertEqual(tx.current, ())
        self.assertEqual(tx.status, "idle")

    def test_begin_captures_base(self):
        tx = rollback.begin(("a", "b", "c"))
        self.assertEqual(tx.base, ("a", "b", "c"))
        self.assertEqual(tx.current, ("a", "b", "c"))
        self.assertEqual(tx.status, "pending")

    def test_stage_moves_and_records_operation(self):
        tx = rollback.begin(("a", "b", "c"))
        tx = rollback.stage(tx, "a", 2)
        self.assertEqual(tx.current, ("b", "c", "a"))
        self.assertEqual(tx.operations, (("move", "a", 2),))

    def test_commit_returns_current(self):
        tx = rollback.begin(("a", "b", "c"))
        tx = rollback.stage(tx, "a", 2)
        self.assertEqual(rollback.commit(tx), ("b", "c", "a"))

    def test_rollback_returns_base(self):
        tx = rollback.begin(("a", "b", "c"))
        tx = rollback.stage(tx, "a", 2)
        self.assertEqual(rollback.rollback(tx), ("a", "b", "c"))

    def test_rollback_to_base_resets(self):
        tx = rollback.begin(("a", "b", "c"))
        tx = rollback.stage(tx, "a", 2)
        reverted = rollback.rollback_to_base(tx)
        self.assertEqual(reverted.current, ("a", "b", "c"))
        self.assertEqual(reverted.status, "rolled_back")

    def test_validate_rejects_conflict(self):
        tx = rollback.begin(("a", "b"))
        conflict = rollback.recover(tx, ("x", "y"))
        self.assertFalse(rollback.validate(conflict))
        self.assertEqual(conflict.status, "conflict")

    def test_recover_same_base_keeps_transaction(self):
        tx = rollback.begin(("a", "b"))
        same = rollback.recover(tx, ("a", "b"))
        self.assertEqual(same, tx)

    def test_apply_operations_rolls_back_on_invalid(self):
        result = rollback.apply_operations(("a", "b"), [("move", "missing", 0)])
        self.assertEqual(result, ("a", "b"))

    def test_apply_operations_success(self):
        result = rollback.apply_operations(("a", "b", "c"), [("move", "a", 2)])
        self.assertEqual(result, ("b", "c", "a"))

    def test_invalid_base_rejected(self):
        with self.assertRaises(ValueError):
            rollback.begin(("a", "a"))

    def test_invalid_status_rejected(self):
        with self.assertRaises(ValueError):
            rollback.PinReorderTransaction(base=(), current=(), operations=(), status="bogus")

    def test_non_transaction_inputs_rejected(self):
        for call in (lambda: rollback.validate({}),
                     lambda: rollback.commit({}),
                     lambda: rollback.rollback({}),
                     lambda: rollback.stage({}, "a", 0)):
            with self.assertRaises(ValueError):
                call()

    def test_immutable(self):
        tx = rollback.begin(("a",))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            tx.status = "committed"

    def test_purity_imports(self):
        source = inspect.getsource(rollback)
        imports = [line.strip() for line in source.splitlines()
                   if line.startswith(("import ", "from "))]
        self.assertEqual(imports, [
            "from __future__ import annotations",
            "from dataclasses import dataclass",
        ])


if __name__ == "__main__":
    unittest.main()