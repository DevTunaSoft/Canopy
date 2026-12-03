"""Offline unit tests for the bounded shell event queue.

No timer, thread, socket or real desktop event is involved; every case is a
pure transition over an immutable queue state.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_core import event_queue as queue

TOPIC = "app.catalog.changed"


def publish(state, value=1, topic=TOPIC):
    return queue.publish(state, topic, {"count": value})


class PublishTests(unittest.TestCase):
    def test_publish_stamps_sequences_and_drains_in_fifo_order(self):
        state = queue.new_queue(capacity=4)
        state, first = publish(state, 1)
        state, second = publish(state, 2)
        self.assertEqual(first.event.sequence, 1)
        self.assertEqual(second.event.sequence, 2)
        self.assertEqual(state.size, 2)
        state, drained = queue.drain(state)
        self.assertEqual([event.payload["count"] for event in drained], [1, 2])
        self.assertTrue(state.is_empty)

    def test_reject_policy_raises_when_full(self):
        state = queue.new_queue(capacity=1)
        state, _ = publish(state)
        with self.assertRaises(queue.QueueOverflow):
            publish(state, 2)
        self.assertEqual(state.size, 1)

    def test_drop_oldest_evicts_one_and_counts_it(self):
        state = queue.new_queue(capacity=2, overflow=queue.DROP_OLDEST)
        state, _ = publish(state, 1)
        state, _ = publish(state, 2)
        state, result = publish(state, 3)
        self.assertTrue(result.queued)
        self.assertEqual(result.evicted, 1)
        self.assertEqual(state.dropped, 1)
        self.assertEqual(state.size, 2)
        self.assertEqual([event.payload["count"] for event in state.events],
                         [2, 3])

    def test_drop_newest_keeps_the_queue_and_reports_not_queued(self):
        state = queue.new_queue(capacity=1, overflow=queue.DROP_NEWEST)
        state, _ = publish(state, 1)
        state, result = publish(state, 2)
        self.assertFalse(result.queued)
        self.assertEqual(result.evicted, 0)
        self.assertEqual(result.event.sequence, 0)
        self.assertEqual(state.dropped, 1)
        self.assertEqual(state.size, 1)
        self.assertEqual(state.sequence, 1)

    def test_publish_event_revalidates_and_restamps(self):
        state = queue.new_queue()
        event = queue.ShellEvent(1, TOPIC, 99, (("count", 5),))
        state, result = queue.publish_event(state, event)
        self.assertEqual(result.event.sequence, 1)
        self.assertEqual(result.event.topic, TOPIC)

    def test_publish_event_refuses_an_unsupported_version(self):
        state = queue.new_queue()
        with self.assertRaises(queue.QueueError):
            queue.ShellEvent(2, TOPIC, 1, (("count", 1),))
        with self.assertRaises(queue.QueueError):
            queue.publish_event(state, {"topic": TOPIC})


class AccessTests(unittest.TestCase):
    def test_peek_pop_and_clear(self):
        state = queue.new_queue(capacity=4)
        state, _ = publish(state, 1)
        state, _ = publish(state, 2)
        self.assertEqual(queue.peek(state).payload["count"], 1)
        state, popped = queue.pop(state)
        self.assertEqual(popped.payload["count"], 1)
        self.assertEqual(state.size, 1)
        cleared = queue.clear(state)
        self.assertTrue(cleared.is_empty)
        self.assertEqual(cleared.sequence, state.sequence)
        empty, nothing = queue.pop(cleared)
        self.assertIsNone(nothing)
        self.assertIsNone(queue.peek(empty))

    def test_drain_limit_is_respected_and_validated(self):
        state = queue.new_queue(capacity=4)
        for value in range(3):
            state, _ = publish(state, value)
        state, first_two = queue.drain(state, 2)
        self.assertEqual(len(first_two), 2)
        self.assertEqual(state.size, 1)
        with self.assertRaises(queue.QueueError):
            queue.drain(state, -1)
        with self.assertRaises(queue.QueueError):
            queue.drain(state, "1")

    def test_clear_keeps_the_dropped_counter(self):
        state = queue.new_queue(capacity=1, overflow=queue.DROP_OLDEST)
        state, _ = publish(state, 1)
        state, _ = publish(state, 2)
        cleared = queue.clear(state)
        self.assertEqual(cleared.dropped, 1)
        self.assertTrue(cleared.is_empty)


class CloseTests(unittest.TestCase):
    def test_close_releases_events_and_refuses_further_use(self):
        state, _ = publish(queue.new_queue())
        closed = queue.close(state)
        self.assertTrue(closed.closed)
        self.assertTrue(closed.is_empty)
        self.assertEqual(queue.close(closed), closed)
        with self.assertRaises(queue.QueueClosed):
            publish(closed)
        with self.assertRaises(queue.QueueClosed):
            queue.drain(closed)

    def test_transitions_refuse_a_foreign_state(self):
        with self.assertRaises(queue.QueueError):
            queue.publish({"events": ()}, TOPIC, {"count": 1})


class PayloadRefusalTests(unittest.TestCase):
    def test_forbidden_or_malformed_field_names_are_refused(self):
        state = queue.new_queue()
        for payload in ({"password": "x"}, {"token": "x"}, {"__proto__": 1},
                        {"Count": 1}, {"count": {"nested": 1}}):
            with self.assertRaises(queue.QueueError):
                queue.publish(state, TOPIC, payload)

    def test_oversized_and_too_many_fields_are_refused(self):
        state = queue.new_queue()
        with self.assertRaises(queue.QueueError):
            queue.publish(state, TOPIC, {"text": "x" * (queue.MAX_VALUE_BYTES + 1)})
        too_many = {"field%d" % index: 1
                    for index in range(queue.MAX_PAYLOAD_FIELDS + 1)}
        with self.assertRaises(queue.QueueError):
            queue.publish(state, TOPIC, too_many)

    def test_non_finite_and_unbounded_numbers_are_refused(self):
        state = queue.new_queue()
        for value in (float("nan"), float("inf"), queue.MAX_SEQUENCE + 1):
            with self.assertRaises(queue.QueueError):
                queue.publish(state, TOPIC, {"count": value})

    def test_non_mapping_payload_is_refused(self):
        state = queue.new_queue()
        for payload in (None, "count=1", [("count", 1)]):
            with self.assertRaises(queue.QueueError):
                queue.publish(state, TOPIC, payload)


class ConfigurationTests(unittest.TestCase):
    def test_unknown_topic_is_refused(self):
        state = queue.new_queue()
        with self.assertRaises(queue.QueueError):
            queue.publish(state, "window.title.changed", {"count": 1})
        with self.assertRaises(queue.QueueError):
            queue.publish(state, None, {"count": 1})

    def test_capacity_and_overflow_bounds_are_enforced(self):
        for capacity in (0, queue.MAX_CAPACITY + 1, "8", True):
            with self.assertRaises(queue.QueueError):
                queue.new_queue(capacity=capacity)
        with self.assertRaises(queue.QueueError):
            queue.new_queue(overflow="keep_all")
        with self.assertRaises(queue.QueueError):
            queue.new_queue(version=2)

    def test_a_full_state_cannot_be_built_directly(self):
        event = queue.ShellEvent(1, TOPIC, 1, (("count", 1),))
        with self.assertRaises(queue.QueueError):
            queue.QueueState(capacity=1, events=(event, event))

    def test_transitions_do_not_mutate_the_previous_state(self):
        state = queue.new_queue(capacity=2)
        before = state
        state, _ = publish(state, 1)
        self.assertEqual(before.size, 0)
        self.assertEqual(state.size, 1)
        self.assertIsNot(before, state)
        with self.assertRaises(FrozenInstanceError):
            state.sequence = 99


if __name__ == "__main__":
    unittest.main()
