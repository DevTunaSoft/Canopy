"""Offline unit tests for interrupted dock pin-order recovery.

No filesystem, journal file or dock is touched: the module returns bytes and a
plan, and these cases assert the pure decision.
"""
import json
import unittest

from canopy_features.dock import pin_order_rollback as pin

BEFORE = ("browser", "files", "terminal")
AFTER = ("files", "browser", "terminal")


def transaction(phase="prepared"):
    return pin.Transaction("tx-0001", phase, BEFORE, AFTER)


class JournalTests(unittest.TestCase):
    def test_encode_decode_round_trip_is_deterministic(self):
        original = transaction("committed")
        first = pin.encode(original)
        second = pin.encode(original)
        self.assertEqual(first, second)
        self.assertIsInstance(first, bytes)
        # Literal journal from the format contract: sorted-key compact ASCII
        # JSON of the five fields plus "sha256:" over their canonical bytes.
        self.assertEqual(
            first,
            b'{"after":["files","browser","terminal"],'
            b'"before":["browser","files","terminal"],'
            b'"checksum":"sha256:31c929602f2817c37fdc249286323543'
            b'fefa1bc310d3b4dc740fe0f9ecc19d5a","phase":"committed",'
            b'"transaction_id":"tx-0001","version":1}',
        )
        decoded = pin.decode(first)
        self.assertEqual(decoded, original)
        self.assertEqual(decoded.before, BEFORE)
        self.assertEqual(decoded.after, AFTER)

    def test_decode_accepts_str_and_bytes_alike(self):
        raw = pin.encode(transaction())
        self.assertEqual(pin.decode(raw), pin.decode(raw.decode("ascii")))

    def test_checksum_mismatch_is_refused(self):
        payload = json.loads(pin.encode(transaction()))
        payload["after"] = ["terminal", "files", "browser"]
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        with self.assertRaises(pin.PinOrderError):
            pin.decode(raw)

    def test_extra_or_missing_journal_field_is_refused(self):
        payload = json.loads(pin.encode(transaction()))
        payload["extra"] = "claim"
        with self.assertRaises(pin.PinOrderError):
            pin.decode(json.dumps(payload).encode())
        payload.pop("extra")
        payload.pop("checksum")
        with self.assertRaises(pin.PinOrderError):
            pin.decode(json.dumps(payload).encode())

    def test_torn_and_oversized_journals_are_refused(self):
        with self.assertRaises(pin.PinOrderError):
            pin.decode(b"")
        with self.assertRaises(pin.PinOrderError):
            pin.decode(b'{"version": 1, "phase": ')
        with self.assertRaises(pin.PinOrderError):
            pin.decode(b"x" * (pin.MAX_JOURNAL_BYTES + 1))

    def test_transaction_refuses_a_changed_pin_set(self):
        with self.assertRaises(pin.PinOrderError):
            pin.Transaction("tx-0001", "prepared", BEFORE, ("files",))
        with self.assertRaises(pin.PinOrderError):
            pin.Transaction("tx-0001", "prepared", ("a", "a"), ("a",))

    def test_transaction_refuses_an_unknown_phase_or_id(self):
        with self.assertRaises(pin.PinOrderError):
            pin.Transaction("tx-0001", "half-done", BEFORE, AFTER)
        with self.assertRaises(pin.PinOrderError):
            pin.Transaction("TX 1", "prepared", BEFORE, AFTER)


class RecoveryPlanTests(unittest.TestCase):
    def test_prepared_but_unapplied_is_discarded(self):
        plan = pin.plan_recovery(pin.encode(transaction("prepared")),
                                 BEFORE, BEFORE)
        self.assertEqual(plan.status, pin.DISCARD)
        self.assertFalse(plan.should_write_order)
        self.assertTrue(plan.should_clear_journal)

    def test_prepared_but_already_applied_is_reverted(self):
        plan = pin.plan_recovery(pin.encode(transaction("prepared")),
                                 AFTER, BEFORE)
        self.assertEqual(plan.status, pin.REVERT)
        self.assertEqual(plan.order, BEFORE)
        self.assertTrue(plan.should_write_order)
        self.assertTrue(plan.should_clear_journal)

    def test_committed_but_not_applied_is_reapplied(self):
        plan = pin.plan_recovery(pin.encode(transaction("committed")),
                                 BEFORE, BEFORE)
        self.assertEqual(plan.status, pin.APPLY)
        self.assertEqual(plan.order, AFTER)

    def test_reverted_but_not_applied_is_reverted_again(self):
        plan = pin.plan_recovery(pin.encode(transaction("reverted")),
                                 AFTER, BEFORE)
        self.assertEqual(plan.status, pin.REVERT)
        self.assertEqual(plan.order, BEFORE)

    def test_complete_states_are_discarded(self):
        self.assertEqual(
            pin.plan_recovery(pin.encode(transaction("committed")), AFTER, AFTER).status,
            pin.DISCARD)
        self.assertEqual(
            pin.plan_recovery(pin.encode(transaction("reverted")), BEFORE, BEFORE).status,
            pin.DISCARD)
        self.assertEqual(pin.plan_recovery(None, BEFORE, BEFORE).status, pin.CLEAN)

    def test_divergent_state_is_a_conflict_not_a_guess(self):
        plan = pin.plan_recovery(pin.encode(transaction("prepared")),
                                 ("terminal", "browser", "files"), BEFORE)
        self.assertEqual(plan.status, pin.CONFLICT)
        self.assertEqual(plan.order, ())
        self.assertFalse(plan.should_write_order)

    def test_torn_journal_never_writes(self):
        torn = b'{"version": 1'
        at_baseline = pin.plan_recovery(torn, BEFORE, BEFORE)
        self.assertEqual(at_baseline.status, pin.DISCARD)
        diverged = pin.plan_recovery(torn, AFTER, BEFORE)
        self.assertEqual(diverged.status, pin.INVALID)
        self.assertEqual(diverged.order, ())
        self.assertFalse(diverged.should_write_order)

    def test_plan_refuses_an_order_on_a_non_write_status(self):
        with self.assertRaises(pin.PinOrderError):
            pin.RecoveryPlan(pin.DISCARD, BEFORE, "should not carry an order")
        with self.assertRaises(pin.PinOrderError):
            pin.RecoveryPlan("NOT_A_STATUS", (), "")

    def test_plan_recovery_refuses_an_invalid_live_order(self):
        with self.assertRaises(pin.PinOrderError):
            pin.plan_recovery(None, ("a", "a"), BEFORE)
        with self.assertRaises(pin.PinOrderError):
            pin.plan_recovery(None, BEFORE, "not-a-sequence")

    def test_phase_transition_keeps_the_orders(self):
        committed = pin.with_phase(transaction("prepared"), "committed")
        self.assertEqual(committed.phase, "committed")
        self.assertEqual(committed.before, BEFORE)
        with self.assertRaises(pin.PinOrderError):
            pin.with_phase(transaction(), "unknown")


if __name__ == "__main__":
    unittest.main()
