"""Offline unit tests for the single-instance lock decision policy.

No lock file, process table or second instance is touched: every case feeds
one declared lock state and one liveness answer to the pure decision.
"""
import unittest

from canopy_features.reliability import single_instance_guard as guard

OWN = 4242
OTHER = 5151


def state_with(pid, owner="canopy-shell"):
    return guard.LockState(
        guard.VALID, guard.LockRecord(pid, owner))


class ObserveTests(unittest.TestCase):
    def test_absent_and_valid_and_invalid_are_distinguished(self):
        self.assertEqual(guard.observe_lock(None), guard.LockState(guard.ABSENT))
        record = guard.LockRecord(OWN)
        observed = guard.observe_lock(record.to_text())
        self.assertEqual(observed.status, guard.VALID)
        self.assertEqual(observed.record, record)
        for raw in (b"", b"{", b"[]", b'{"version": 1}'):
            self.assertEqual(guard.observe_lock(raw).status, guard.INVALID)

    def test_record_text_is_canonical_and_round_trips(self):
        record = guard.LockRecord(OWN, "canopy-shell")
        self.assertEqual(record.to_text(), guard.LockRecord.parse(record.to_text()).to_text())
        self.assertTrue(record.to_text().endswith("\n"))

    def test_oversized_or_foreign_record_is_invalid_not_raised(self):
        huge = b"x" * (guard.MAX_LOCK_BYTES + 1)
        self.assertEqual(guard.observe_lock(huge).status, guard.INVALID)
        extra = b'{"version": 1, "pid": 5, "owner": "a", "extra": true}'
        self.assertEqual(guard.observe_lock(extra).status, guard.INVALID)


class AcquireTests(unittest.TestCase):
    def test_absent_lock_is_granted(self):
        decision = guard.decide_acquire(guard.LockState(guard.ABSENT), OWN)
        self.assertEqual(decision.status, guard.ACQUIRED)
        self.assertTrue(decision.granted)
        self.assertIsNone(decision.previous_pid)

    def test_own_record_is_already_owned_not_a_competing_instance(self):
        decision = guard.decide_acquire(state_with(OWN), OWN, owner_alive=True)
        self.assertEqual(decision.status, guard.ALREADY_OWNED)
        self.assertTrue(decision.granted)

    def test_live_owner_blocks_by_default(self):
        decision = guard.decide_acquire(state_with(OTHER), OWN, owner_alive=True)
        self.assertEqual(decision.status, guard.COMPETING_INSTANCE)
        self.assertFalse(decision.granted)
        self.assertEqual(decision.previous_pid, OTHER)

    def test_dead_owner_is_reclaimed_under_the_default_policy(self):
        decision = guard.decide_acquire(state_with(OTHER), OWN, owner_alive=False)
        self.assertEqual(decision.status, guard.STALE_TAKEN_OVER)
        self.assertTrue(decision.granted)

    def test_never_policy_keeps_a_stale_lock(self):
        decision = guard.decide_acquire(
            state_with(OTHER), OWN, policy=guard.NEVER, owner_alive=False)
        self.assertEqual(decision.status, guard.STALE_LOCK_BLOCKED)
        self.assertFalse(decision.granted)

    def test_always_policy_is_an_explicit_live_takeover(self):
        decision = guard.decide_acquire(
            state_with(OTHER), OWN, policy=guard.ALWAYS, owner_alive=True)
        self.assertEqual(decision.status, guard.LIVE_TAKEN_OVER)
        self.assertTrue(decision.granted)

    def test_invalid_lock_is_refused_unless_explicitly_replaced(self):
        broken = guard.LockState(guard.INVALID)
        self.assertEqual(
            guard.decide_acquire(broken, OWN).status, guard.INVALID_LOCK)
        self.assertEqual(
            guard.decide_acquire(broken, OWN, policy=guard.ALWAYS).status,
            guard.STALE_TAKEN_OVER)


class ReleaseTests(unittest.TestCase):
    def test_release_only_when_the_lock_still_names_this_pid(self):
        self.assertTrue(guard.may_release(state_with(OWN), OWN))
        self.assertFalse(guard.may_release(state_with(OTHER), OWN))
        self.assertFalse(guard.may_release(guard.LockState(guard.ABSENT), OWN))


class RefusalTests(unittest.TestCase):
    def test_unknown_policy_and_bad_probe_result_are_refused(self):
        with self.assertRaises(guard.SingleInstanceError):
            guard.decide_acquire(guard.LockState(guard.ABSENT), OWN, policy="maybe")
        with self.assertRaises(guard.SingleInstanceError):
            guard.decide_acquire(
                state_with(OTHER), OWN, owner_alive="yes")

    def test_bad_pid_owner_and_state_types_are_refused(self):
        for pid in (True, 0, -1, "42", None):
            with self.assertRaises(guard.SingleInstanceError):
                guard.LockRecord(pid)
        with self.assertRaises(guard.SingleInstanceError):
            guard.LockRecord(OWN, "")
        with self.assertRaises(guard.SingleInstanceError):
            guard.decide_acquire("ABSENT", OWN)
        with self.assertRaises(guard.SingleInstanceError):
            guard.may_release(state_with(OWN), False)

    def test_a_state_cannot_carry_a_record_unless_valid(self):
        with self.assertRaises(guard.SingleInstanceError):
            guard.LockState(guard.ABSENT, guard.LockRecord(OWN))
        with self.assertRaises(guard.SingleInstanceError):
            guard.LockState(guard.VALID)

    def test_malformed_record_and_backwards_decision_are_refused(self):
        with self.assertRaises(guard.SingleInstanceError):
            guard.LockRecord.parse(b"not json")
        with self.assertRaises(guard.SingleInstanceError):
            guard.LockDecision(guard.ACQUIRED, OWN, previous_pid=OTHER)
        with self.assertRaises(guard.SingleInstanceError):
            guard.LockDecision(guard.COMPETING_INSTANCE, OWN)


if __name__ == "__main__":
    unittest.main()
