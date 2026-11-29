"""Permanent regressions for the OS-sourced host-event wire adapter.

The adapter is pure and in-process: it consumes bounded wire records produced
by the compiled Classic native source, validates them against the existing
protocol-v2 contract, and feeds the existing HostEvents bus and
RefreshEpochController. No socket, process, timer, thread, poll loop or
synthetic delivery fixture is used here.
"""
import unittest

from canopy_core.host_events import PROTOCOL_VERSION, TOPICS as HOST_TOPICS
from canopy_features.notifications.native_host_event_wire import (
    CAPABILITIES_TOPIC,
    FIXED_OUTCOMES,
    MAX_RECORDS,
    OUTCOME_ACCEPTED,
    OUTCOME_DUPLICATE,
    OUTCOME_REJECTED,
    OUTCOME_REPLAYED,
    OUTCOME_SOURCE_UNAVAILABLE,
    SOURCE_TOKENS,
    NativeHostEventBridge,
)

CATALOG = "app.catalog.changed"
WINDOW = "window.state.changed"
CAPABILITIES = CAPABILITIES_TOPIC


class SourceFailureTests(unittest.TestCase):
    def test_unavailable_source_never_enters_the_bus(self):
        bridge = NativeHostEventBridge(source_ready=False)
        try:
            outcome = bridge.deliver(WINDOW, {"window_count": 1},
                                     source="qt.xcb", sequence=1)
            self.assertEqual(outcome, OUTCOME_SOURCE_UNAVAILABLE)
            self.assertEqual(bridge.stats["bus_dispatches"], 0)
            self.assertEqual(bridge.stats["rejections"], 1)
            self.assertFalse(bridge.connected)
            self.assertEqual(bridge.snapshot(), [])
        finally:
            bridge.close()

    def test_unknown_source_token_is_refused(self):
        bridge = NativeHostEventBridge()
        try:
            outcome = bridge.deliver(WINDOW, {"window_count": 1},
                                     source="untrusted", sequence=1)
            self.assertEqual(outcome, OUTCOME_SOURCE_UNAVAILABLE)
            self.assertEqual(bridge.stats["bus_dispatches"], 0)
        finally:
            bridge.close()


class ReplayDuplicateTests(unittest.TestCase):
    def test_replay_and_duplicate_are_atomic(self):
        bridge = NativeHostEventBridge(producer=lambda: ("org.example.One.desktop",))
        try:
            first = bridge.deliver(
                WINDOW, {"window_count": 2, "state": "focused"},
                source="qt.xcb", sequence=1)
            self.assertEqual(first, OUTCOME_ACCEPTED)
            self.assertEqual(bridge.stats["bus_dispatches"], 1)
            snapshot = bridge.snapshot()
            self.assertEqual(len(snapshot), 1)
            self.assertEqual(snapshot[0]["wire_sequence"], 1)

            replay = bridge.deliver(
                WINDOW, {"window_count": 7, "state": "unfocused"},
                source="qt.xcb", sequence=1)
            self.assertEqual(replay, OUTCOME_REPLAYED)
            duplicate = bridge.deliver(
                WINDOW, {"window_count": 2, "state": "focused"},
                source="qt.wayland", sequence=2)
            self.assertEqual(duplicate, OUTCOME_DUPLICATE)
            self.assertEqual(bridge.stats["bus_dispatches"], 1)
            self.assertEqual(bridge.stats["rejections"], 2)
            self.assertEqual(len(bridge.snapshot()), 1)
            self.assertEqual(bridge.stats["catalog_producer_calls"], 0)
        finally:
            bridge.close()

    def test_catalog_event_is_observed_once_by_the_controller(self):
        bridge = NativeHostEventBridge(producer=lambda: ("org.example.One.desktop",))
        try:
            outcome = bridge.deliver(CATALOG, {"item_count": 1},
                                     source="gio.appinfo", sequence=1)
            self.assertIn(outcome, FIXED_OUTCOMES)
            self.assertEqual(bridge.stats["catalog_producer_calls"], 1)
            self.assertIsNotNone(bridge.last_report)
            self.assertEqual(bridge.authoritative_state,
                             ("org.example.One.desktop",))
            # A replay may not pull a different authoritative state in.
            replay = bridge.deliver(CATALOG, {"item_count": 2},
                                    source="gdbus.session", sequence=1)
            self.assertEqual(replay, OUTCOME_REPLAYED)
            self.assertEqual(bridge.stats["catalog_producer_calls"], 1)
        finally:
            bridge.close()


class AcceptedControlTests(unittest.TestCase):
    def test_capability_control_is_accepted_without_grants(self):
        bridge = NativeHostEventBridge()
        try:
            outcome = bridge.deliver(
                CAPABILITIES,
                {"status": "CAPABILITY_REPORT", "network_connected": False},
                source="qt.xcb", sequence=1)
            self.assertEqual(outcome, OUTCOME_ACCEPTED)
            view = bridge.capability_view()
            self.assertIsNotNone(view)
            self.assertFalse(view["network"]["control"]["allowed"])
            self.assertEqual(view["session"]["status"], "unknown")
        finally:
            bridge.close()

    def test_malformed_fields_are_rejected_before_dispatch(self):
        hostile = (
            {"password": "SECRET-do-not-commit"},
            {"access_token": "SECRET-do-not-commit"},
            {"__proto__": 1},
            {"nested": []},
            {"volume_percent": 999},
            {"network_connected": "true"},
            {"value": "x" * 513},
        )
        bridge = NativeHostEventBridge()
        try:
            for index, payload in enumerate(hostile):
                with self.subTest(index=index):
                    outcome = bridge.deliver(CAPABILITIES, payload,
                                             source="qt.xcb", sequence=index + 1)
                    self.assertEqual(outcome, OUTCOME_REJECTED)
            self.assertEqual(bridge.stats["bus_dispatches"], 0)
            self.assertEqual(bridge.stats["rejections"], len(hostile))
            self.assertEqual(bridge.snapshot(), [])
            self.assertIsNone(bridge.capability_view())
        finally:
            bridge.close()


class ContractBoundaryTests(unittest.TestCase):
    def test_existing_topic_and_source_contract_is_unchanged(self):
        self.assertEqual(HOST_TOPICS, frozenset({
            "app.catalog.changed", "window.state.changed",
            "session.state.changed", CAPABILITIES_TOPIC,
        }))
        self.assertEqual(PROTOCOL_VERSION, 2)
        self.assertIn("gio.appinfo", SOURCE_TOKENS)
        self.assertIn("gdbus.session", SOURCE_TOKENS)
        self.assertIn("qt.xcb", SOURCE_TOKENS)
        self.assertIn("qt.wayland", SOURCE_TOKENS)
        self.assertEqual(MAX_RECORDS, 12)

    def test_pure_adapter_has_no_runtime_boundary(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        source = (root / "canopy_features" / "notifications"
                  / "native_host_event_wire.py").read_text(encoding="utf-8")
        for token in ("QTimer", "Thread(", "time.sleep", "import socket",
                      "subprocess", "open(", "while True:", "asyncio"):
            with self.subTest(token=token):
                self.assertNotIn(token, source)


if __name__ == "__main__":
    unittest.main()
