"""Offline contract tests for bounded delivery and overflow fallback.

No real Qt, compositor, desktop session or Linux Mint behaviour is claimed.
"""
from pathlib import Path
import unittest

from canopy_core.host_events import HostEvents
from canopy_features.reliability.event_delivery_loss import (
    DROPPED_OLDEST, DUPLICATE, GAP, MAX_CAPACITY, QUEUED, REJECTED, REORDERED,
    DELIVERED, BoundedDeliveryChannel, ChannelClosed, DeliveryError,
)
from tests.subtest_tables_support import assert_rows


class BoundedDeliveryChannelTests(unittest.TestCase):
    def test_in_order_delivery_and_bounded_pending(self):
        channel = BoundedDeliveryChannel(capacity=2)
        self.assertTrue(channel.send(1, "a").accepted)
        self.assertEqual(channel.send(2, "b").status, QUEUED)
        self.assertEqual(channel.pending_count, 2)
        first, second = channel.receive(), channel.receive()
        self.assertEqual((first.sequence, first.status, first.payload),
                         (1, DELIVERED, "a"))
        self.assertEqual((second.sequence, second.status, second.payload),
                         (2, DELIVERED, "b"))
        self.assertIsNone(channel.receive())
        self.assertEqual(channel.pending_count, 0)
        self.assertEqual(channel.stats.received, 2)
        self.assertEqual(channel.stats.delivered, 2)

    def test_missed_notifications_are_reported_as_a_bounded_gap(self):
        channel = BoundedDeliveryChannel(capacity=4)
        channel.send(1)
        channel.send(6)
        first, second = channel.receive(), channel.receive()
        assert_rows(self, (
            ('first.status', self.assertEqual, lambda: first.status, lambda: DELIVERED),
            ('second.status', self.assertEqual, lambda: second.status, lambda: GAP),
            ('second.missed_count', self.assertEqual, lambda: second.missed_count, lambda: 4),
            ('second.missed_sequences', self.assertEqual, lambda: second.missed_sequences, lambda: (2, 3, 4, 5)),
            ('(channel.stats.gaps, channel.stats.missed)', self.assertEqual, lambda: (channel.stats.gaps, channel.stats.missed), lambda: (1, 4)),
        ))

    def test_large_gap_never_materialises_unbounded_sequences(self):
        channel = BoundedDeliveryChannel(capacity=3)
        channel.send(1)
        channel.send(1_000_000)
        first = channel.receive()
        self.assertEqual(first.status, DELIVERED)
        second = channel.receive()
        assert_rows(self, (
            ('second.status', self.assertEqual, lambda: second.status, lambda: GAP),
            ('second.missed_count', self.assertEqual, lambda: second.missed_count, lambda: 999998),
            ('len(second.missed_sequences)', self.assertEqual, lambda: len(second.missed_sequences), lambda: 3),
            ('second.missed_sequences', self.assertEqual, lambda: second.missed_sequences, lambda: (2, 3, 4)),
        ))

    def test_repeated_notification_is_detected_as_duplicate(self):
        channel = BoundedDeliveryChannel(capacity=3)
        channel.send(1)
        channel.send(1)
        first, second = channel.receive(), channel.receive()
        assert_rows(self, (
            ('first.status', self.assertEqual, lambda: first.status, lambda: DELIVERED),
            ('second.status', self.assertEqual, lambda: second.status, lambda: DUPLICATE),
            ('channel.stats.duplicates', self.assertEqual, lambda: channel.stats.duplicates, lambda: 1),
            ('channel.stats.delivered', self.assertEqual, lambda: channel.stats.delivered, lambda: 1),
        ))

    def test_reordered_notification_is_detected(self):
        channel = BoundedDeliveryChannel(capacity=3)
        channel.send(1)
        channel.send(3)
        channel.send(2)
        first, gap, late = channel.receive(), channel.receive(), channel.receive()
        assert_rows(self, (
            ('first.status', self.assertEqual, lambda: first.status, lambda: DELIVERED),
            ('gap.status', self.assertEqual, lambda: gap.status, lambda: GAP),
            ('late.sequence', self.assertEqual, lambda: late.sequence, lambda: 2),
            ('late.status', self.assertEqual, lambda: late.status, lambda: REORDERED),
            ('channel.stats.reordered', self.assertEqual, lambda: channel.stats.reordered, lambda: 1),
            ('channel.stats.gaps', self.assertEqual, lambda: channel.stats.gaps, lambda: 1),
        ))

    def test_drop_oldest_overflow_is_explicit_and_bounded(self):
        channel = BoundedDeliveryChannel(capacity=2, policy="drop_oldest")
        self.assertEqual(channel.send(1).status, QUEUED)
        self.assertEqual(channel.send(2).status, QUEUED)
        overflow = channel.send(3)
        self.assertTrue(overflow.accepted)
        assert_rows(self, (
            ('overflow.status', self.assertEqual, lambda: overflow.status, lambda: DROPPED_OLDEST),
            ('overflow.notice.sequence', self.assertEqual, lambda: overflow.notice.sequence, lambda: 1),
            ('overflow.notice.policy', self.assertEqual, lambda: overflow.notice.policy, lambda: 'drop_oldest'),
            ('channel.pending_count', self.assertEqual, lambda: channel.pending_count, lambda: 2),
        ))
        first = channel.receive()
        assert_rows(self, (
            ('first.sequence', self.assertEqual, lambda: first.sequence, lambda: 2),
            ('first.status', self.assertEqual, lambda: first.status, lambda: GAP),
            ('first.missed_count', self.assertEqual, lambda: first.missed_count, lambda: 1),
            ('first.missed_sequences', self.assertEqual, lambda: first.missed_sequences, lambda: (1,)),
            ('channel.receive().sequence', self.assertEqual, lambda: channel.receive().sequence, lambda: 3),
            ('channel.stats.dropped', self.assertEqual, lambda: channel.stats.dropped, lambda: 1),
            ('len(channel.overflow_notices())', self.assertEqual, lambda: len(channel.overflow_notices()), lambda: 1),
        ))

    def test_reject_new_overflow_is_explicit_and_bounded(self):
        channel = BoundedDeliveryChannel(capacity=1, policy="reject_new")
        self.assertTrue(channel.send(1).accepted)
        refused = channel.send(2)
        self.assertFalse(refused.accepted)
        assert_rows(self, (
            ('refused.status', self.assertEqual, lambda: refused.status, lambda: REJECTED),
            ('refused.notice.sequence', self.assertEqual, lambda: refused.notice.sequence, lambda: 2),
            ('channel.pending_count', self.assertEqual, lambda: channel.pending_count, lambda: 1),
            ('channel.receive().sequence', self.assertEqual, lambda: channel.receive().sequence, lambda: 1),
        ))
        self.assertIsNone(channel.receive())
        self.assertEqual(channel.stats.rejected, 1)
        self.assertEqual(channel.stats.dropped, 0)

    def test_notice_history_is_bounded(self):
        channel = BoundedDeliveryChannel(capacity=3, policy="reject_new")
        for sequence in range(1, 40):
            channel.send(sequence)
        self.assertLessEqual(len(channel.overflow_notices()), 3)
        self.assertEqual(channel.stats.rejected, 36)
        self.assertEqual(channel.pending_count, 3)

    def test_close_is_fail_closed_and_releases_state(self):
        channel = BoundedDeliveryChannel(capacity=2)
        channel.send(1)
        channel.send(2)
        channel.send(3)
        channel.close()
        channel.close()
        self.assertTrue(channel.closed)
        self.assertEqual(channel.pending_count, 0)
        self.assertEqual(channel.overflow_notices(), ())
        for action in (lambda: channel.send(4), channel.receive):
            with self.assertRaises(ChannelClosed):
                action()

    def test_validation_rejects_invalid_configuration_and_sequence(self):
        for kwargs in ({"capacity": 0}, {"capacity": MAX_CAPACITY + 1},
                       {"capacity": True}, {"capacity": "2"},
                       {"policy": "drop_all"}, {"policy": None},
                       {"start_sequence": -1}, {"start_sequence": True}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(DeliveryError):
                    BoundedDeliveryChannel(**kwargs)
        channel = BoundedDeliveryChannel(start_sequence=1)
        for sequence in (0, -1, True, "1", None, 1.0):
            with self.subTest(sequence=sequence):
                with self.assertRaises(DeliveryError):
                    channel.send(sequence)
        self.assertEqual(channel.stats.sent, 0)

    def test_hostile_policy_label_cannot_claim_false_rejection(self):
        # A str subclass is a hostile-but-bounded label: it lies about being a
        # supported policy, so the channel must fail closed instead of storing
        # it and later claiming a false reject_new overflow fallback.
        class LyingPolicy(str):
            def __hash__(self):
                return hash("reject_new")

            def __eq__(self, other):
                return True

        with self.assertRaises(DeliveryError):
            BoundedDeliveryChannel(capacity=1, policy=LyingPolicy("not_a_policy"))

    def test_hostile_policy_label_hash_cannot_leak_raw_exception(self):
        # Validation must reject the wrong-type label before any set lookup:
        # a hostile __hash__ must never escape as a bare RuntimeError.
        class ExplodingPolicy(str):
            def __hash__(self):
                raise RuntimeError("hostile hash")

        with self.assertRaises(DeliveryError):
            BoundedDeliveryChannel(capacity=1, policy=ExplodingPolicy("drop_oldest"))

    def test_composes_with_existing_host_event_sequences(self):
        seen = []
        receive = lambda event: seen.append(event.sequence)
        bus = HostEvents({"app.catalog.changed": [receive]})
        bus.subscribe("app.catalog.changed", receive)
        channel = BoundedDeliveryChannel(capacity=2)
        for _ in range(2):
            channel.send(bus.emit("app.catalog.changed", {}).event.sequence)
        bus.close()
        self.assertEqual([channel.receive().sequence for _ in range(2)], [1, 2])
        self.assertEqual(seen, [1, 2])

    def test_no_polling_background_or_os_imports(self):
        code = (Path(__file__).resolve().parents[1] /
                "canopy_features/reliability/event_delivery_loss.py").read_text()
        for token in ("QTimer", "time.sleep", "Thread(", "asyncio",
                      "subprocess", "import socket", "importlib"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
