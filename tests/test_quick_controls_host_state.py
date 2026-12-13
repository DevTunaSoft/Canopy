"""Regression tests for read-only quick-controls host-state wiring.

Pure-Python contract tests plus QML source contracts. No Qt is instantiated,
no host is probed and no action is executed. Compiled/visual evidence is
recorded in docs/classic-quick-controls-host-state.md.
"""
import ast
import json
import unittest
from pathlib import Path

from canopy_core.host_events import CAPABILITIES_TOPIC, TOPICS, HostEvents
from canopy_features.quick_controls import (
    ALLOWED_FIELDS,
    DEFAULT_SOURCE,
    HostStateController,
    HostStateError,
    HostStateSnapshot,
    empty_snapshot,
)
from canopy_features.reliability.lock_session_events import SessionState
from canopy_features.system.quick_controls_state import DOMAINS
from tests.subtest_tables_support import assert_rows

ROOT = Path(__file__).resolve().parents[1]
QML = (ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml").read_text(
    encoding="utf-8")
MODULE_SOURCE = (ROOT / "canopy_features" / "quick_controls"
                 / "host_state.py").read_text(encoding="utf-8")


class EmptySnapshotTests(unittest.TestCase):
    def test_empty_snapshot_is_honest_and_bounded(self):
        snapshot = empty_snapshot()
        self.assertEqual(snapshot.source, DEFAULT_SOURCE)
        self.assertEqual(snapshot.observations(), ())
        payload = snapshot.to_dict()
        self.assertEqual(set(payload), set(DOMAINS))
        self.assertLess(len(json.dumps(payload, ensure_ascii=True)), 8192)
        for domain, view in payload.items():
            with self.subTest(domain=domain):
                self.assertEqual(view["status"], "unknown")
                self.assertEqual(view["status_label"], "Unknown — no host status")
                self.assertFalse(view["observed"])
                self.assertEqual(view["source"], "none")
                self.assertEqual(view["availability"], "UNAVAILABLE")
                self.assertFalse(view["control"]["allowed"])
                self.assertFalse(view["settings"]["allowed"])
                self.assertIn("Unavailable — ", view["control"]["disclosure"])
                self.assertEqual(view["detail_kind"], "")
                self.assertEqual(view["detail_value"], -1)

    def test_unknown_domain_view_is_fail_closed_without_details(self):
        view = empty_snapshot().view("bluetooth")
        self.assertEqual(view["domain"], "unknown")
        self.assertNotIn("detail_kind", view)
        self.assertNotIn("detail_value", view)

    def test_controller_exposes_only_the_view_contract(self):
        controller = HostStateController.empty()
        self.assertEqual(controller.domains, DOMAINS)
        self.assertEqual(controller.view("audio"), controller.to_dict()["audio"])
        self.assertTrue(callable(controller.view))
        self.assertFalse(hasattr(controller, "request"))
        for method in ("launch", "exec", "write", "subscribe", "emit"):
            self.assertFalse(hasattr(controller, method))
        with self.assertRaises(HostStateError):
            HostStateController("not-a-snapshot")


class HostStateMappingTests(unittest.TestCase):
    def test_payload_maps_real_network_volume_brightness_and_session(self):
        snapshot = HostStateSnapshot.from_payload({
            "network_connected": True,
            "audio_muted": False,
            "volume_percent": 42,
            "brightness_percent": 68,
            "battery_charging": False,
            "settings_bridge": True,
        })
        payload = snapshot.to_dict()
        assert_rows(self, (
            ("payload['network']['status_label']", self.assertEqual, lambda: payload['network']['status_label'], lambda: 'Connected'),
            ("payload['audio']['status_label']", self.assertEqual, lambda: payload['audio']['status_label'], lambda: 'Sound on'),
            ("payload['power']['status_label']", self.assertEqual, lambda: payload['power']['status_label'], lambda: 'On battery'),
            ("payload['audio']['detail_kind']", self.assertEqual, lambda: payload['audio']['detail_kind'], lambda: 'volume'),
            ("payload['audio']['detail_value']", self.assertEqual, lambda: payload['audio']['detail_value'], lambda: 42),
            ("payload['power']['detail_kind']", self.assertEqual, lambda: payload['power']['detail_kind'], lambda: 'brightness'),
            ("payload['power']['detail_value']", self.assertEqual, lambda: payload['power']['detail_value'], lambda: 68),
        ))
        self.assertTrue(payload["network"]["observed"])
        self.assertTrue(payload["network"]["settings"]["allowed"])
        self.assertFalse(payload["network"]["control"]["allowed"])

    def test_session_uses_existing_reconciled_contract(self):
        snapshot = HostStateSnapshot(
            session=SessionState(False, True), source="host-reconciler")
        view = snapshot.view("session")
        self.assertEqual(view["status"], "locked")
        self.assertEqual(view["status_label"], "Locked")
        self.assertEqual(view["source"], "host-reconciler")
        self.assertTrue(view["observed"])

    def test_suspended_session_cannot_report_unlocked(self):
        view = HostStateSnapshot(
            session=SessionState(True, True)).view("session")
        self.assertEqual(view["status"], "suspended")

    def test_delivered_host_event_is_accepted(self):
        delivered = []
        callback = delivered.append
        bus = HostEvents({CAPABILITIES_TOPIC: [callback]})
        bus.subscribe(CAPABILITIES_TOPIC, callback)
        result = bus.emit(CAPABILITIES_TOPIC, {
            "network_connected": False,
            "audio_muted": True,
            "volume_percent": 0,
            "brightness_percent": 100,
        })
        self.assertEqual(result.delivered, 1)
        self.assertEqual(len(delivered), 1)
        controller = HostStateController.from_host_event(result.event)
        payload = controller.to_dict()
        assert_rows(self, (
            ("payload['network']['status_label']", self.assertEqual, lambda: payload['network']['status_label'], lambda: 'Not connected'),
            ("payload['audio']['status_label']", self.assertEqual, lambda: payload['audio']['status_label'], lambda: 'Muted'),
            ("payload['audio']['detail_value']", self.assertEqual, lambda: payload['audio']['detail_value'], lambda: 0),
            ("payload['power']['detail_value']", self.assertEqual, lambda: payload['power']['detail_value'], lambda: 100),
        ))
        bus.close()

    def test_host_event_on_any_allowlisted_topic_is_read_only(self):
        for topic in TOPICS:
            with self.subTest(topic=topic):
                bus = HostEvents({topic: [lambda event: None]})
                result = bus.emit(topic, {"network_connected": True})
                self.assertTrue(
                    HostStateController.from_host_event(result.event)
                    .view("network")["observed"])
                bus.close()

    def test_unknown_payload_keys_are_ignored_not_echoed(self):
        snapshot = HostStateSnapshot.from_payload({
            "network_connected": True,
            "unrelated_consumer_field": "sensitive-value",
            "source": "host-events",
        })
        text = json.dumps(snapshot.to_dict(), ensure_ascii=True)
        self.assertNotIn("sensitive-value", text)
        self.assertNotIn("unrelated_consumer_field", text)
        self.assertEqual(set(ALLOWED_FIELDS), {
            "network_connected", "audio_muted", "battery_charging",
            "volume_percent", "brightness_percent", "settings_bridge"})


class FailClosedValidationTests(unittest.TestCase):
    def test_missing_fields_never_become_false_or_zero(self):
        views = HostStateSnapshot(volume_percent=0).to_dict()
        assert_rows(self, (
            ("views['network']['status']", self.assertEqual, lambda: views['network']['status'], lambda: 'unknown'),
            ("views['audio']['status']", self.assertEqual, lambda: views['audio']['status'], lambda: 'unknown'),
            ("views['power']['status']", self.assertEqual, lambda: views['power']['status'], lambda: 'unknown'),
            ("views['audio']['detail_kind']", self.assertEqual, lambda: views['audio']['detail_kind'], lambda: 'volume'),
            ("views['network']['detail_kind']", self.assertEqual, lambda: views['network']['detail_kind'], lambda: ''),
        ))

    def test_bool_fields_require_exact_bool_or_none(self):
        for name in ("network_connected", "audio_muted", "battery_charging"):
            for value in (1, 0, "true", None):
                with self.subTest(name=name, value=value):
                    if value is None:
                        HostStateSnapshot(**{name: None})
                    else:
                        with self.assertRaises(HostStateError):
                            HostStateSnapshot(**{name: value})

    def test_percent_fields_are_bounded_ints_not_bools(self):
        for value in (-1, 101, True, False, 1.0, "40", None):
            with self.subTest(value=value):
                if value is None:
                    HostStateSnapshot(volume_percent=None,
                                      brightness_percent=None)
                else:
                    with self.assertRaises(HostStateError):
                        HostStateSnapshot(volume_percent=value)
                    with self.assertRaises(HostStateError):
                        HostStateSnapshot(brightness_percent=value)
        self.assertEqual(
            HostStateSnapshot(volume_percent=0, brightness_percent=100)
            .view("audio")["detail_value"], 0)

    def test_settings_bridge_requires_exact_bool(self):
        for value in (1, "true", None):
            with self.subTest(value=value):
                with self.assertRaises(HostStateError):
                    HostStateSnapshot(settings_bridge=value)

    def test_session_field_rejects_lookalike_objects(self):
        for value in ({"suspended": False, "locked": False}, 7, "locked"):
            with self.subTest(value=value):
                with self.assertRaises(HostStateError):
                    HostStateSnapshot(session=value)

    def test_source_is_bounded_and_ascii(self):
        for value in ("a" * 65, "host with space", "hôst", 7, "\ud800"):
            with self.subTest(value=value):
                with self.assertRaises(HostStateError):
                    HostStateSnapshot(source=value)

    def test_non_mapping_payload_and_non_event_are_refused(self):
        for payload in (None, [], (), "payload", 7):
            with self.subTest(payload=payload):
                with self.assertRaises(HostStateError):
                    HostStateSnapshot.from_payload(payload)
        with self.assertRaises(HostStateError):
            HostStateSnapshot.from_host_event({"topic": "capabilities.report"})
        with self.assertRaises(HostStateError):
            HostStateSnapshot.from_host_event("event")

    def test_observations_are_bounded_and_unique(self):
        snapshot = HostStateSnapshot(
            network_connected=True, audio_muted=True, battery_charging=True,
            session=SessionState(False, False))
        observations = snapshot.observations()
        self.assertEqual(len(observations), 4)
        self.assertEqual(len({item.domain for item in observations}), 4)


class NoPrivilegedWriteTests(unittest.TestCase):
    def test_module_imports_no_io_or_process_api(self):
        tree = ast.parse(MODULE_SOURCE)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0]
                                for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for forbidden in ("subprocess", "socket", "os", "shutil", "asyncio",
                          "threading", "multiprocessing", "signal", "ctypes",
                          "dbus", "gi"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, imported)

    def test_no_process_socket_dbus_or_daemon_calls_in_source(self):
        code_only = "\n".join(
            line for line in MODULE_SOURCE.splitlines()
            if not line.lstrip().startswith("#"))
        for forbidden in ("QProcess", "subprocess", "socket", "pkexec",
                          "sudo ", "systemctl", "gdbus", "dbus-send",
                          "Popen", "os.system"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code_only)

    def test_docstring_states_read_only_boundary(self):
        self.assertIn("no I/O", MODULE_SOURCE)


class QmlContractTests(unittest.TestCase):
    def test_overlay_consumes_host_state_adapter(self):
        assert_rows(self, (
            ("'property var hostState: null'", self.assertIn, lambda: 'property var hostState: null', lambda: QML),
            ("'function trustedView(domain, adapter)'", self.assertIn, lambda: 'function trustedView(domain, adapter)', lambda: QML),
            ("'var supplied = trustedView(domain, hostSta...", self.assertIn, lambda: 'var supplied = trustedView(domain, hostState)', lambda: QML),
            ("'kind !== 'volume''", self.assertIn, lambda: 'kind !== "volume"', lambda: QML),
            ("'kind !== 'brightness''", self.assertIn, lambda: 'kind !== "brightness"', lambda: QML),
        ))

    def test_detail_label_is_composed_from_fixed_tokens_only(self):
        assert_rows(self, (
            ("'kind === 'volume' ? ' · Volume ' : ' · Bri...", self.assertIn, lambda: 'kind === "volume" ? " · Volume " : " · Brightness "', lambda: QML),
            ("'Math.floor(value) === value'", self.assertIn, lambda: 'Math.floor(value) === value', lambda: QML),
            ("'label.length > 64'", self.assertIn, lambda: 'label.length > 64', lambda: QML),
            ("'return label + prefix + value + '%''", self.assertIn, lambda: 'return label + prefix + value + "%"', lambda: QML),
        ))

    def test_no_new_io_or_process_path_in_qml(self):
        for forbidden in ("Qt.createQmlObject", "Process {", "QProcess",
                          "NetworkRequest", "Timer {", "XmlHttp",
                          "Qt.openUrlExternally", "LocalStorage"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)

    def test_previous_fail_closed_contract_is_preserved(self):
        assert_rows(self, (
            ("'readonly property var domains: ['network',...", self.assertIn, lambda: 'readonly property var domains: ["network", "audio", "power", "session"]', lambda: QML),
            ("'property var controller: null'", self.assertIn, lambda: 'property var controller: null', lambda: QML),
            ("'property var actionBridge: null'", self.assertIn, lambda: 'property var actionBridge: null', lambda: QML),
            ("'objectName: 'canopyQuickControlsOverlay''", self.assertIn, lambda: 'objectName: "canopyQuickControlsOverlay"', lambda: QML),
            ("'Unknown — no host status'", self.assertIn, lambda: 'Unknown — no host status', lambda: QML),
            ("'Unavailable — no host control interface'", self.assertIn, lambda: 'Unavailable — no host control interface', lambda: QML),
            ("'Keys.onEscapePressed: quickControls.closeC...", self.assertIn, lambda: 'Keys.onEscapePressed: quickControls.closeControls()', lambda: QML),
        ))


if __name__ == "__main__":
    unittest.main()
