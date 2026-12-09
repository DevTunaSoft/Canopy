"""Deterministic host-event fuzz regressions: malformed D-Bus/X11-shaped rows.

SYNTHETIC for transport: the rows below are shaped like the compiled-guest
GDBus/X11 records captured in docs/runtime_evidence_20261129, plus bounded
hostile variants. They are replayed through the real in-process HostEvents bus
and RefreshEpochController contract. No compositor, D-Bus session, X server,
Qt object, timer, thread, poll, capability grant or display change is used.

The defect regression in
``test_malformed_synthetic_catalog_events_are_rejected_atomically`` covers a
caller-constructed HostEvent: the bus validates payloads before delivery but
the frozen public record can be built directly, so the controller must recheck
the payload bound before it calls the producer or commits authoritative state.
"""
import json
import math
from pathlib import Path
import unittest

from canopy_core.host_events import (
    HostEvent,
    HostEventError,
    HostEvents,
    PROTOCOL_VERSION,
    TOPICS,
)
from canopy_features.quick_controls import HostStateController
from canopy_features.reliability import native_host_event_ceilings as ceilings

ROOT = Path(__file__).resolve().parents[1]
LOGS = (ROOT / "docs" / "runtime_evidence_20261129"
        / "agent122_runtime_artifacts" / "logs")
CATALOG, WINDOW, CAPABILITY = ceilings.REFRESH_TOPIC, "window.state.changed", "capabilities.report"
HOSTILE_FIELDS = (
    {"password": "SECRET-do-not-commit"},
    {"access_token": "SECRET-do-not-commit"},
    {"__proto__": 1},
    {"a-b": 1},
    {"nested": []},
    {"nested": {"secret": 1}},
    {"value": b"bytes"},
    {"value": float("nan")},
    {"value": float("inf")},
    {"value": 10 ** 13},
    {"value": "x" * 513},
    {"value": "\ud800"},
    {str(index): index for index in range(9)},
)


def _rows(prefix, pattern):
    rows = []
    for path in sorted(LOGS.glob(pattern)):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.startswith(prefix):
                continue
            rows.append(dict(part.split("=", 1) for part in line.split()[1:]
                             if "=" in part))
    return rows


class FuzzHarness:
    """Stable callbacks, injected clock and count-only observers."""

    def __init__(self, *, clock_ms=0.0):
        self.seen, self.clock_ms, self.clock_samples = (
            {topic: [] for topic in TOPICS},
            [clock_ms],
            [0],
        )

        def clock():
            self.clock_samples[0] += 1
            return self.clock_ms[0]

        # One stable function object per topic: a fresh bound method would
        # fail the bus's identity check and silently deliver zero callbacks.
        def make_callback(topic):
            def callback(event):
                self.seen[topic].append(event)
            return callback

        callbacks = {topic: [make_callback(topic)] for topic in TOPICS}
        self.bus = HostEvents(callbacks, clock=clock)
        for topic in TOPICS:
            self.bus.subscribe(topic, callbacks[topic][0])
        self.authoritative, self.producer_calls = ["org.example.One.desktop"], [0]

        def producer():
            self.producer_calls[0] += 1
            return tuple(self.authoritative)

        self.controller = ceilings.RefreshEpochController(producer)

    def capability_view(self):
        if not self.seen[CAPABILITY]:
            return None
        try:
            snapshot = HostStateController.from_host_event(
                self.seen[CAPABILITY][-1])
            return json.dumps(snapshot.to_dict(), sort_keys=True)
        except (ValueError, TypeError, UnicodeError):
            return None

    def bounds(self, label):
        stats = self.bus.limiter_stats
        assert 0 <= stats["tokens"] <= 16, (label, stats)
        assert len(self.bus.outcome_history) <= 16, label
        assert stats["fingerprint_count"] <= 4, (label, stats)
        assert len(self.controller.reports) <= ceilings.MAX_REPORT_HISTORY, label

    def deliver(self, topic, payload, *, valid, label, catalog=False):
        self.bounds(label)
        before_view, before_seen, before_dispatch, before_rejected, before_clock = (
            self.capability_view(),
            len(self.seen[topic]),
            self.bus.limiter_stats["dispatch_count"],
            self.bus.limiter_stats["rejected"],
            self.clock_samples[0],
        )
        try:
            result = self.bus.emit(topic, payload)
        except HostEventError:
            assert not valid, (label, payload)
            assert len(self.seen[topic]) == before_seen, label
            assert self.bus.limiter_stats["dispatch_count"] == before_dispatch, label
            assert self.bus.limiter_stats["rejected"] == before_rejected + 1, label
            assert self.clock_samples[0] == before_clock, label
            assert self.capability_view() == before_view, label
            result = None
        else:
            assert valid, (label, payload)
            assert result.event.sequence == before_dispatch + 1, label
            assert result.delivered == 1 and result.callback_failures == 0, label
            assert len(self.seen[topic]) == before_seen + 1, label
            if catalog:
                report = self.controller.observe(result.event)
                assert report.outcome in ceilings.FIXED_OUTCOMES, (label, report)
                assert self.controller.authoritative_state == tuple(
                    self.authoritative), label
        self.bounds(label)
        return result

    def close(self):
        self.bus.close()
        self.controller.close()


class HostEventFuzzTests(unittest.TestCase):
    def test_real_captured_dbus_and_x11_controls_stay_accepted(self):
        dbus, x11 = _rows("DELIVERED ", "dbus_events_*.log"), _rows("XEVENT ", "x11_events_*.log")
        # The QA run captured 24 valid GDBus deliveries and 20 X11 events;
        # three separate GDBus probe logs are tracked at this tip.
        self.assertGreaterEqual(len(dbus), 24)
        self.assertGreaterEqual(len(x11), 20)
        harness = FuzzHarness()
        try:
            for index, row in enumerate(dbus):
                seq = int(row["seq"])
                harness.deliver(WINDOW, {
                    "source": row["source"][:64], "guest_seq": seq,
                    "delivered_total": int(row["delivered_total"]),
                }, valid=True, label="dbus-window-%d" % index)
                harness.deliver(CATALOG, {
                    "source": row["source"][:64], "guest_seq": seq,
                }, valid=True, label="dbus-catalog-%d" % index, catalog=True)
            for index, row in enumerate(x11):
                harness.deliver(WINDOW, {
                    "source": "x11", "event_type": row["type"],
                    "window": int(row["window"]), "x": int(row["x"]),
                    "y": int(row["y"]), "total": int(row["total"]),
                }, valid=True, label="x11-window-%d" % index)
            harness.deliver(CAPABILITY, {
                "status": "CAPABILITY_REPORT", "network_connected": False,
            }, valid=True, label="capability-control")
            self.assertEqual(harness.controller.event_count, len(dbus))
            self.assertEqual(harness.producer_calls[0], len(dbus))
            self.assertEqual(harness.controller.rejection_count, 0)
            self.assertEqual(len(harness.seen[WINDOW]), len(dbus) + len(x11))
            self.assertIsNotNone(harness.capability_view())
        finally:
            harness.close()

    def test_malformed_synthetic_catalog_events_are_rejected_atomically(self):
        calls = []

        def producer():
            calls.append(1)
            return tuple(authoritative)

        authoritative, controller, bus = (
            ["org.example.One.desktop"],
            ceilings.RefreshEpochController(producer),
            HostEvents({CATALOG: []}),
        )
        first = bus.emit(CATALOG, {"item_count": 1})
        self.assertEqual(controller.observe(first.event).outcome,
                         ceilings.OUTCOME_REFRESHED)
        frozen = controller.authoritative_state
        # A new authoritative state is available, but a malformed envelope
        # must not be able to pull it in.
        authoritative.append("org.example.Two.desktop")

        hostile = (
            (("password", "SECRET-do-not-commit"),),
            (("guest_seq", 10 ** 13),),
            (("value", float("nan")),),
            (("nested", []),),
            (("item_count", 1), ("item_count", 2)),
            (("secret", "SECRET-do-not-commit"), ("item_count", 1)),
            (("value", "x" * 513),),
        )
        for index, fields in enumerate(hostile):
            with self.subTest(index=index):
                report = controller.observe(
                    HostEvent(PROTOCOL_VERSION, CATALOG, index + 2, fields))
                self.assertEqual(report.outcome, ceilings.OUTCOME_REJECTED)
                self.assertEqual(report.reason, "BAD_EVENT")
                self.assertEqual(report.producer_calls, 0)
                self.assertEqual(controller.authoritative_state, frozen)
                self.assertNotIn("SECRET", repr(report))
        for malformed in (None, "event", 7, [], (("value", 1, 2),)):
            with self.subTest(malformed=repr(malformed)):
                report = controller.observe(
                    HostEvent(PROTOCOL_VERSION, CATALOG, 100,
                              malformed))  # type: ignore[arg-type]
                self.assertEqual(report.outcome, ceilings.OUTCOME_REJECTED)
        self.assertEqual(len(calls), 1)
        self.assertEqual(controller.producer_calls, 1)
        self.assertEqual(controller.event_count, 1)
        self.assertEqual(controller.rejection_count, len(hostile) + 5)
        # Bounded recovery: the next real bus event still reconciles.
        second = bus.emit(CATALOG, {"item_count": 2})
        self.assertEqual(controller.observe(second.event).outcome,
                         ceilings.OUTCOME_REFRESHED)
        self.assertEqual(controller.authoritative_state,
                         tuple(authoritative))
        self.assertLessEqual(len(controller.reports),
                             ceilings.MAX_REPORT_HISTORY)
        bus.close()
        controller.close()

    def test_bus_rejects_hostile_payloads_without_clock_or_state_change(self):
        harness = FuzzHarness()
        try:
            for index, payload in enumerate(HOSTILE_FIELDS):
                for topic in (CATALOG, WINDOW, CAPABILITY):
                    with self.subTest(index=index, topic=topic):
                        harness.deliver(topic, payload, valid=False,
                                        label="hostile-%d-%s" % (index, topic))
            self.assertEqual(harness.bus.limiter_stats["dispatch_count"], 0)
            self.assertEqual(harness.bus.limiter_stats["rejected"],
                             len(HOSTILE_FIELDS) * 3)
            self.assertEqual(harness.clock_samples[0], 1)  # construction only
            self.assertEqual(harness.controller.producer_calls, 0)
            self.assertIsNone(harness.capability_view())
        finally:
            harness.close()

    def test_valid_scalar_and_empty_payloads_keep_accepted_semantics(self):
        valid = ({}, {"value": True}, {"value": None}, {"value": 1.5},
                 {"value": "café"}, {"value": "x" * 512},
                 {"value": -1_000_000_000_000})
        harness = FuzzHarness()
        try:
            for index, payload in enumerate(valid):
                for topic in (CATALOG, WINDOW, CAPABILITY):
                    result = harness.deliver(
                        topic, payload, valid=True,
                        label="valid-%d-%s" % (index, topic),
                        catalog=(topic == CATALOG))
                    self.assertEqual(result.event.version, PROTOCOL_VERSION)
                    self.assertEqual(result.event.fields,
                                     tuple(sorted(payload.items())))
            self.assertEqual(harness.bus.limiter_stats["dispatch_count"],
                             len(valid) * 3)
            self.assertEqual(harness.controller.event_count, len(valid))
            self.assertEqual(harness.controller.rejection_count, 0)
        finally:
            harness.close()

    def test_duplicate_out_of_order_and_replay_stay_bounded(self):
        harness = FuzzHarness()
        try:
            sequences = []
            for guest_seq in (7, 7, 3, 9, 9, 2, 100, 100):
                result = harness.deliver(
                    CATALOG, {"guest_seq": guest_seq, "source": "replay"},
                    valid=True, label="seq-%d" % guest_seq, catalog=True)
                sequences.append(result.event.sequence)
                replay = harness.controller.observe(result.event)
                self.assertEqual(replay.outcome, ceilings.OUTCOME_REJECTED)
                self.assertEqual(replay.reason, "REPLAYED_SEQUENCE")
            self.assertEqual(sequences, list(range(1, 9)))
            self.assertEqual(harness.controller.event_count, 8)
            self.assertEqual(harness.controller.rejection_count, 8)
            self.assertEqual(harness.controller.authoritative_state,
                             tuple(harness.authoritative))
            self.assertLessEqual(len(harness.controller.reports), 16)
        finally:
            harness.close()

    def test_malformed_storm_and_token_exhaustion_recover_bounded(self):
        harness = FuzzHarness()
        try:
            before = harness.bus.limiter_stats["tokens"]
            for index in range(40):
                result = harness.deliver(
                    CAPABILITY, {"status": "CAPABILITY_REPORT", "count": index},
                    valid=True, label="burst-%d" % index)
                self.assertEqual(result.delivered, 1)
                self.assertIn(result.outcome,
                              ("quick-controls-applied",
                               "quick-controls-applied-deferred"))
            self.assertEqual(harness.bus.limiter_stats["tokens"], 0)
            committed = harness.capability_view()
            clock_before = harness.clock_samples[0]
            stats_before = harness.bus.limiter_stats
            for index, payload in enumerate(HOSTILE_FIELDS):
                harness.deliver(CAPABILITY, payload, valid=False,
                                label="storm-%d" % index)
            self.assertEqual(harness.clock_samples[0], clock_before)
            self.assertEqual(harness.bus.limiter_stats["tokens"],
                             stats_before["tokens"])
            self.assertEqual(harness.capability_view(), committed)
            harness.clock_ms[0] += 1000.0
            result = harness.deliver(
                CAPABILITY, {"status": "CAPABILITY_REPORT", "count": 999},
                valid=True, label="recovered")
            self.assertEqual(result.delivered, 1)
            self.assertEqual(result.outcome, "quick-controls-applied")
            self.assertTrue(harness.controller.connected)
        finally:
            harness.close()


if __name__ == "__main__":
    unittest.main()
