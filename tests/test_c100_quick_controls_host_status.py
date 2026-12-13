"""SYNTHETIC fail-closed tests for the trusted quick-controls status producer.

These are pure-Python contract checks. They never probe a live host, read
desktop state, compile Qt, inject a file into the compiled shell or claim
Mint/screen-reader/visual acceptance. Compiled wiring and real host readings
are NOT_RUN. Every fixture value below is an explicitly supplied, bounded fact.
The host-status provider section at the end reads only a temporary fixture tree
created by the test itself, never ``/proc``, ``/sys`` or the real environment.
"""
import ast
from dataclasses import FrozenInstanceError
import json
import os
from pathlib import Path
import tempfile
import unittest
from types import MappingProxyType
from unittest.mock import patch

from canopy_core.host_events import CAPABILITIES_TOPIC, TOPICS, HostEvents
from canopy_features.quick_controls import host_status_producer as producer
from canopy_features.quick_controls import host_status_provider as provider
from canopy_features.quick_controls.host_state import HostStateController
from tests.subtest_tables_support import assert_rows, assert_one_rows
from tools.qa.import_surface import assert_no_forbidden_imports

SOURCE = Path(producer.__file__)

# The compiled controller's accepted keys, mirrored literally (no new topic or
# field is introduced by the producer). ``topic`` selects the existing bus
# topic; ``source`` is provenance required by the producer, not a new event key.
WIRE_KEYS = frozenset({
    "topic", "source", "network_connected", "volume_percent",
    "battery_charging",
})


def _compose(**overrides):
    kwargs = dict(source="host-status-file", network_connected=True,
                  volume_percent=42, battery_charging=False)
    kwargs.update(overrides)
    return producer.compose(**kwargs)


class TrustedWireTests(unittest.TestCase):
    def test_emits_exact_bounded_wire_keys_and_types(self):
        record = _compose()
        payload = json.loads(record.to_json_bytes().decode("utf-8"))
        assert_rows(self, (
            ('frozenset(payload)', self.assertEqual, lambda: frozenset(payload), lambda: WIRE_KEYS),
            ("payload['topic']", self.assertEqual, lambda: payload['topic'], lambda: CAPABILITIES_TOPIC),
            ("payload['topic'] (assertIn)", self.assertIn, lambda: payload['topic'], lambda: TOPICS),
            ("type(payload['topic'])", self.assertIs, lambda: type(payload['topic']), lambda: str),
            ("type(payload['source'])", self.assertIs, lambda: type(payload['source']), lambda: str),
            ("payload['source']", self.assertEqual, lambda: payload['source'], lambda: 'host-status-file'),
            ("type(payload['network_connected'])", self.assertIs,
             lambda: type(payload['network_connected']),
             lambda: bool),
            ("payload['network_connected']", self.assertIs, lambda: payload['network_connected'], lambda: True),
            ("type(payload['volume_percent'])", self.assertIs, lambda: type(payload['volume_percent']), lambda: int),
            ("payload['volume_percent']", self.assertEqual, lambda: payload['volume_percent'], lambda: 42),
            ("type(payload['battery_charging'])", self.assertIs,
             lambda: type(payload['battery_charging']),
             lambda: bool),
            ("payload['battery_charging']", self.assertIs, lambda: payload['battery_charging'], lambda: False),
        ))

    def test_omitted_facts_are_absent_not_null_or_fabricated(self):
        payload = json.loads(
            _compose(network_connected=None, battery_charging=None,
                     volume_percent=0).to_json_bytes().decode("utf-8"))
        assert_rows(self, (
            ('frozenset(payload)', self.assertEqual,
             lambda: frozenset(payload),
             lambda: {'topic', 'source', 'volume_percent'}),
            ("payload['volume_percent']", self.assertEqual, lambda: payload['volume_percent'], lambda: 0),
            ('None', self.assertNotIn, lambda: None, lambda: payload.values()),
        ))

    def test_bytes_are_deterministic_bounded_and_ascii(self):
        first = _compose().to_json_bytes()
        assert_rows(self, (
            ('type(first)', self.assertIs, lambda: type(first), lambda: bytes),
            ('first', self.assertEqual, lambda: first, lambda: _compose().to_json_bytes()),
            ('len(first)', self.assertLessEqual, lambda: len(first), lambda: 16 * 1024),
        ))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: first.isascii()),
        ))
        assert_rows(self, (
            ('assertIn#1', self.assertIn, lambda: b'"capabilities.report"', lambda: first),
        ))

    def test_record_is_frozen_and_view_is_fresh_read_only(self):
        record = _compose()
        with self.assertRaises(FrozenInstanceError):
            record.volume_percent = 7
        view = record.to_dict()
        again = record.to_dict()
        self.assertIsInstance(view, MappingProxyType)
        self.assertIsNot(view, again)
        with self.assertRaises(TypeError):
            view["source"] = "other"
        self.assertEqual(tuple(view), tuple(sorted(WIRE_KEYS)))

    def test_existing_controller_renders_only_supplied_facts(self):
        payload = dict(_compose().to_dict())
        payload.pop("topic")
        views = HostStateController.from_payload(payload).to_dict()
        # audio_muted is deliberately not emitted (out of scope), so the muted
        # status stays unknown; only the supplied volume detail is published.
        assert_rows(self, (
            ("network.status_label", self.assertEqual,
             lambda: views["network"]["status_label"], lambda: "Connected"),
            ("audio.status", self.assertEqual,
             lambda: views["audio"]["status"], lambda: "unknown"),
            ("audio.detail_kind", self.assertEqual,
             lambda: views["audio"]["detail_kind"], lambda: "volume"),
            ("audio.detail_value", self.assertEqual,
             lambda: views["audio"]["detail_value"], lambda: 42),
            ("power.status_label", self.assertEqual,
             lambda: views["power"]["status_label"], lambda: "On battery"),
            ("session.status", self.assertEqual,
             lambda: views["session"]["status"], lambda: "unknown"),
        ))

    def test_from_payload_projects_trusted_mapping_without_echo(self):
        record = producer.from_payload({
            "network_connected": True,
            "volume_percent": 100,
            "other_consumer_field": "not-echoed",
        }, source="host-status-file")
        payload = json.loads(record.to_json_bytes().decode("utf-8"))
        assert_rows(self, (
            ('frozenset(payload)', self.assertEqual,
             lambda: frozenset(payload),
             lambda: WIRE_KEYS - {'battery_charging'}),
            ("payload['volume_percent']", self.assertEqual, lambda: payload['volume_percent'], lambda: 100),
            ("'other_consumer_field'", self.assertNotIn, lambda: 'other_consumer_field', lambda: payload),
            ("'not-echoed'", self.assertNotIn, lambda: 'not-echoed', lambda: json.dumps(payload)),
        ))


class FailClosedTests(unittest.TestCase):
    def test_wrong_field_types_are_refused(self):
        bad_values = (1, 0, "true", 1.0, [], {}, (), b"true", bytearray(b"x"))
        for field in ("network_connected", "battery_charging"):
            for value in bad_values:
                with self.subTest(field=field, value=repr(value)):
                    with self.assertRaises(producer.ProducerError):
                        _compose(**{field: value})
        for value in (True, False, "42", 42.0, [], {}, (), b"42", 2**64):
            with self.subTest(field="volume_percent", value=repr(value)):
                with self.assertRaises(producer.ProducerError):
                    _compose(volume_percent=value)

    def test_volume_bounds_are_refused(self):
        for value in (-1, 101, -2**31, 2**31):
            with self.subTest(value=value):
                with self.assertRaises(producer.ProducerError):
                    _compose(volume_percent=value)
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: _compose(volume_percent=0).volume_percent, lambda: 0),
            ('assertEqual#2', self.assertEqual, lambda: _compose(volume_percent=100).volume_percent, lambda: 100),
        ))

    def test_unknown_or_hostile_sources_are_refused(self):
        for source in ("", "untrusted", "wifi.scan.changed", "Host-Events",
                       "host-events ", " host-events", "hôst-events",
                       "host\nstatus", "a" * 65, None, 7, True, [],
                       {}, b"host-events", "host-event\ud800"):
            with self.subTest(source=repr(source)):
                with self.assertRaises(producer.ProducerError):
                    _compose(source=source)

    def test_no_facts_is_refused(self):
        with self.assertRaises(producer.ProducerError):
            producer.compose(source="host-status-file")

    def test_direct_construction_validates_too(self):
        with self.assertRaises(producer.ProducerError):
            producer.HostStatusSnapshot(source="host-status-file",
                                        volume_percent=999)
        with self.assertRaises(producer.ProducerError):
            producer.HostStatusSnapshot(source="untrusted",
                                        network_connected=False)

    def test_byte_cap_is_enforced_before_emission(self):
        record = _compose()
        with patch.object(producer, "MAX_FILE_BYTES", 16):
            with self.assertRaises(producer.ProducerError):
                record.to_json_bytes()

    def test_unsupported_topic_and_contradictory_source_are_refused(self):
        for payload, source in (
            ({"topic": "wifi.scan.changed"}, "host-status-file"),
            ({"source": "untrusted"}, "host-status-file"),
            ({"source": "host-events"}, "host-status-file"),
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(producer.ProducerError):
                    producer.from_payload(payload, source=source)


class ExpandedNegativeControlTests(unittest.TestCase):
    """Second-job expansion: hostile containers, provenance and boundaries."""

    def test_non_mapping_payloads_fail_closed(self):
        for bad in (None, [], (), "source", 7, {"a"}, (name for name in ("a",)),
                    b"payload", bytearray(b"payload")):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(producer.ProducerError):
                    producer.from_payload(bad, source="host-status-file")

    def test_inconsistent_custom_mapping_fails_closed(self):
        class Inconsistent(dict):
            def __contains__(self, key):
                return True

            def __getitem__(self, key):
                raise KeyError(key)

        class RaisingValues(dict):
            def __getitem__(self, key):
                if key == "volume_percent":
                    raise KeyError(key)
                return super().__getitem__(key)

        for bad in (Inconsistent(), RaisingValues(network_connected=True,
                                                  volume_percent=42)):
            with self.subTest(mapping=type(bad).__name__):
                with self.assertRaises(producer.ProducerError):
                    producer.from_payload(bad, source="host-status-file")

    def test_mixed_valid_and_hostile_facts_are_atomic(self):
        cases = (
            {"network_connected": True, "volume_percent": 999},
            {"battery_charging": False, "network_connected": "true"},
            {"volume_percent": 42, "battery_charging": []},
        )
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(producer.ProducerError):
                    producer.from_payload(payload, source="host-status-file")

    def test_numeric_and_string_subclasses_fail_closed(self):
        class IntSubclass(int):
            pass

        class StrSubclass(str):
            pass

        with self.assertRaises(producer.ProducerError):
            _compose(volume_percent=IntSubclass(42))
        with self.assertRaises(producer.ProducerError):
            _compose(network_connected=IntSubclass(1))
        with self.assertRaises(producer.ProducerError):
            _compose(source=StrSubclass("host-status-file"))
        with self.assertRaises(producer.ProducerError):
            _compose(volume_percent=float("nan"))
        with self.assertRaises(producer.ProducerError):
            _compose(volume_percent=float("inf"))

    def test_provenance_lookalikes_fail_closed(self):
        for source in ("Host-Status-File", "HOST-STATUS-FILE",
                       "host—status-file", "host-status-file\u200b",
                       "host-status-file\n", "host-status-file\t",
                       "host-status-file/", "host-status-file%00",
                       "host_status_file", "host-events:extra"):
            with self.subTest(source=repr(source)):
                with self.assertRaises(producer.ProducerError):
                    _compose(source=source)

    def test_topic_and_provenance_conflicts_fail_closed(self):
        for payload in (
            {"topic": None},
            {"topic": ["capabilities.report"]},
            {"topic": "session.state.changed"},
            {"source": ["host-status-file"]},
            {"source": "host-events", "network_connected": True},
            {"topic": CAPABILITIES_TOPIC, "source": "untrusted"},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(producer.ProducerError):
                    producer.from_payload(payload, source="host-status-file")

    def test_source_mapping_is_snapshotted_not_aliased(self):
        facts = {"network_connected": True, "volume_percent": 42}
        record = producer.from_payload(facts, source="host-status-file")
        before = record.to_json_bytes()
        facts["volume_percent"] = 999
        facts["battery_charging"] = True
        assert_rows(self, (
            ('record.to_json_bytes()', self.assertEqual, lambda: record.to_json_bytes(), lambda: before),
            ("record.to_dict()['volume_percent']", self.assertEqual,
             lambda: record.to_dict()['volume_percent'],
             lambda: 42),
            ("'battery_charging'", self.assertNotIn, lambda: 'battery_charging', lambda: record.to_dict()),
        ))

    def test_byte_cap_boundary_is_strict(self):
        size = len(_compose().to_json_bytes())
        with patch.object(producer, "MAX_FILE_BYTES", size):
            self.assertEqual(len(_compose().to_json_bytes()), size)
        with patch.object(producer, "MAX_FILE_BYTES", size - 1):
            with self.assertRaises(producer.ProducerError):
                _compose().to_json_bytes()

    def test_no_privileged_or_transport_text_in_source(self):
        code_only = "\n".join(
            line for line in SOURCE.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#"))
        for forbidden in ("open(", "os.environ", "subprocess", "pkexec",
                          "sudo ", "systemctl", "gdbus", "dbus-send",
                          "Popen", "QProcess", "socket.", "Timer(", "poll("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code_only)

    def test_emitted_payload_travels_existing_host_event_topic(self):
        payload = dict(_compose().to_dict())
        payload.pop("topic")
        callback = lambda event: None
        bus = HostEvents({CAPABILITIES_TOPIC: [callback]})
        try:
            bus.subscribe(CAPABILITIES_TOPIC, callback)
            result = bus.emit(CAPABILITIES_TOPIC, payload)
            assert_rows(self, (
                ('assertEqual#1', self.assertEqual, lambda: result.delivered, lambda: 1),
                ('assertEqual#2', self.assertEqual, lambda: result.callback_failures, lambda: 0),
            ))
            views = HostStateController.from_host_event(result.event).to_dict()
            assert_rows(self, (
                ('assertEqual#1', self.assertEqual, lambda: views['network']['status_label'], lambda: 'Connected'),
                ('assertEqual#2', self.assertEqual, lambda: views['power']['status_label'], lambda: 'On battery'),
                ('assertEqual#3', self.assertEqual, lambda: views['audio']['detail_value'], lambda: 42),
            ))
        finally:
            bus.close()


class PurityTests(unittest.TestCase):
    def test_no_io_process_clock_or_transport_imports(self):
        assert_no_forbidden_imports(self, SOURCE, {
            "os", "sys", "subprocess", "socket", "pathlib", "time", "datetime",
            "random", "threading", "multiprocessing", "signal", "ctypes", "dbus",
            "gi", "PyQt5", "PySide6"})

    def test_compose_and_serialize_open_no_files(self):
        with patch("builtins.open", side_effect=AssertionError("file I/O")):
            record = _compose()
            payload = record.to_dict()
            record.to_json_bytes()
        self.assertEqual(payload["volume_percent"], 42)


PROVIDER_SOURCE = Path(provider.__file__)

ROUTE_HEADER = ("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask"
                "\tMTU\tWindow\tIRTT\n")
ROUTE_CONNECTED = ROUTE_HEADER + (
    "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n")
ROUTE_NO_DEFAULT = ROUTE_HEADER + (
    "eth0\t0000A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
CARDS_PRESENT = (
    " 0 [PCH              ]: HDA-Intel - HDA Intel PCH\n"
    "                      HDA Intel PCH at 0xf7f10000 irq 32\n")
SINK_NAME = "alsa_output.pci-0000_00_1f.3.analog-stereo"


class _ProviderFixture(unittest.TestCase):
    """Temporary fixture tree; the provider only ever reads these paths."""

    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)

    def write(self, name, data, binary=False):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("ascii") if not binary else data)
        return str(path)

    def battery(self, capacity: str | None = "87\n",
                status: str | None = "Discharging\n",
                kind="Battery\n", device="BAT0"):
        self.write("sys/power_supply/%s/type" % device, kind)
        if capacity is not None:
            self.write("sys/power_supply/%s/capacity" % device, capacity)
        if status is not None:
            self.write("sys/power_supply/%s/status" % device, status)

    def symlink(self, target, link):
        try:
            os.symlink(str(target), str(link),
                       target_is_directory=Path(target).is_dir())
        except (OSError, NotImplementedError):
            self.skipTest("this host cannot create a symlink fixture")

    def probe_power(self, **paths):
        """The power reading over a declared fixture tree."""
        return provider.probe(environ={}, paths=self.paths(**paths)).power

    def power_row(self, capacity: str | None = "87\n",
                  status: str = "Discharging\n", **battery):
        """One sysfs battery cell plus the reading it produces."""
        self.battery(capacity=capacity, status=status, **battery)
        return self.probe_power()

    def snapshot(self, environ=None, **paths):
        """The whole probe snapshot over a declared fixture tree."""
        return provider.probe(
            environ={} if environ is None else environ, paths=self.paths(**paths))

    def paths(self, **overrides):
        defaults = dict(
            proc_route=self.write("proc/net/route", ROUTE_CONNECTED),
            sys_class_net=str(self.root / "sys" / "class" / "net"),
            proc_asound_cards=self.write("proc/asound/cards", CARDS_PRESENT),
            sys_power_supply=str(self.root / "sys" / "power_supply"),
            default_sink=None,
            lock_signal=None,
        )
        defaults.update(overrides)
        return provider.HostPaths(**defaults)

    def assertUnavailable(self, reading, reason):
        self.assertFalse(reading.available)
        assert_rows(self, (
            ("reading.reason", self.assertEqual,
             lambda: reading.reason, lambda: reason),
            ("reading.reason (assertIn)", self.assertIn,
             lambda: reading.reason, lambda: provider.REASONS),
            ("len(reading.reason)", self.assertLessEqual,
             lambda: len(reading.reason.encode("ascii")), lambda: 24),
        ))
        self.assertIsNone(reading.value)


class HostStatusProviderHappyPathTests(_ProviderFixture):
    def test_all_four_domains_are_available_from_declared_inputs(self):
        self.battery()
        status = provider.probe(
            environ={"XDG_SESSION_TYPE": "wayland",
                     "XDG_CURRENT_DESKTOP": "KDE"},
            paths=self.paths(default_sink=self.write("pulse/sink", SINK_NAME + "\n"),
                             lock_signal=self.write("lock", "unlocked\n")))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.network.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: dict(status.network.value.to_dict()), lambda: {'connected': True, 'interface': 'wlan0', 'signal': 'route'}),
        ))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.audio.available),
        ))
        assert_rows(self, (
            ('status.audio.value.card_index', self.assertEqual, lambda: status.audio.value.card_index, lambda: 0),
            ('status.audio.value.card_name', self.assertEqual, lambda: status.audio.value.card_name, lambda: 'PCH'),
            ('status.audio.value.default_sink', self.assertEqual,
             lambda: status.audio.value.default_sink,
             lambda: SINK_NAME),
        ))
        self.assertTrue(status.power.available)
        assert_rows(self, (
            ('status.power.value.percent', self.assertEqual, lambda: status.power.value.percent, lambda: 87),
            ('status.power.value.status', self.assertEqual, lambda: status.power.value.status, lambda: 'discharging'),
            ('status.power.value.device', self.assertEqual, lambda: status.power.value.device, lambda: 'BAT0'),
        ))
        self.assertTrue(status.session.available)
        assert_rows(self, (
            ('status.session.value.session_type', self.assertEqual,
             lambda: status.session.value.session_type,
             lambda: 'wayland'),
            ('status.session.value.desktop', self.assertEqual, lambda: status.session.value.desktop, lambda: 'KDE'),
            ('status.session.value.locked', self.assertIs, lambda: status.session.value.locked, lambda: False),
            ('status.session.notes', self.assertEqual, lambda: status.session.notes, lambda: ('seat-unset', 'scope-unset')),
        ))

    def test_network_falls_back_to_operstate_without_a_route_table(self):
        self.write("sys/class/net/lo/operstate", "unknown\n")
        self.write("sys/class/net/wlp2s0/operstate", "up\n")
        status = self.snapshot(
            proc_route=str(self.root / "proc" / "net" / "missing"))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.network.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: status.network.value.interface, lambda: 'wlp2s0'),
            ('assertEqual#2', self.assertEqual, lambda: status.network.value.signal, lambda: 'operstate'),
        ))

    def test_operstate_all_down_is_an_available_disconnected_fact(self):
        self.write("sys/class/net/eth0/operstate", "down\n")
        status = self.snapshot(proc_route=str(self.root / "missing-route"))
        self.assertTrue(status.network.available)
        assert_rows(self, (
            ('status.network.value.connected', self.assertIs, lambda: status.network.value.connected, lambda: False),
            ('status.network.value.interface', self.assertEqual, lambda: status.network.value.interface, lambda: ''),
            ('status.network.value.signal', self.assertEqual,
             lambda: status.network.value.signal,
             lambda: 'operstate'),
        ))

    def test_route_without_a_default_is_disconnected_not_unavailable(self):
        status = self.snapshot(proc_route=self.write("proc/net/no-default",
                                                     ROUTE_NO_DEFAULT))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.network.available),
        ))
        assert_rows(self, (
            ('assertIs#1', self.assertIs, lambda: status.network.value.connected, lambda: False),
            ('assertEqual#2', self.assertEqual, lambda: status.network.value.signal, lambda: 'route'),
        ))

    def test_default_sink_is_read_only_when_the_caller_declares_it(self):
        sink = self.write("pulse/default-sink", SINK_NAME + "\n")
        status = provider.probe(environ={}, paths=self.paths(default_sink=sink))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: status.audio.value.default_sink, lambda: SINK_NAME),
            ('assertEqual#2', self.assertEqual, lambda: status.audio.notes, lambda: ()),
        ))

    def test_missing_battery_status_still_reports_capacity_as_unknown(self):
        self.battery()
        self.write("sys/power_supply/BAT0/status", "garbled\n")
        status = provider.probe(environ={}, paths=self.paths())
        self.assertTrue(status.power.available)
        assert_rows(self, (
            ('status.power.value.percent', self.assertEqual, lambda: status.power.value.percent, lambda: 87),
            ('status.power.value.status', self.assertEqual, lambda: status.power.value.status, lambda: 'unknown'),
            ('status.power.value.detail', self.assertEqual, lambda: status.power.value.detail, lambda: 'garbled'),
        ))


class HostStatusProviderUnavailableTests(_ProviderFixture):
    def test_absent_route_and_absent_net_directory_do_not_hide_other_domains(self):
        self.battery()
        status = self.snapshot(proc_route=str(self.root / "no-route"),
                               sys_class_net=str(self.root / "no-net"))
        self.assertUnavailable(status.network, "file-absent")
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.audio.available),
            ('assertTrue#2', self.assertTrue, lambda: status.power.available),
        ))

    def test_absent_audio_cards_is_unavailable_with_a_reason(self):
        status = self.snapshot(proc_asound_cards=str(self.root / "no-cards"))
        self.assertUnavailable(status.audio, "no-audio-cards")

    def test_declared_but_absent_default_sink_is_a_note_not_a_failure(self):
        status = self.snapshot(default_sink=str(self.root / "no-sink"))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.audio.available),
            ('assertIsNone#2', self.assertIsNone, lambda: status.audio.value.default_sink),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: status.audio.notes, lambda: ('no-default-sink',)),
        ))

    def test_absent_power_supply_is_no_battery(self):
        status = self.snapshot(sys_power_supply=str(self.root / "no-power"))
        self.assertUnavailable(status.power, "no-battery")

    def test_non_battery_devices_are_not_mistaken_for_a_battery(self):
        self.write("sys/power_supply/AC/type", "Mains\n")
        self.write("sys/power_supply/AC/capacity", "100\n")
        status = provider.probe(environ={}, paths=self.paths())
        self.assertUnavailable(status.power, "no-battery")

    def test_session_environment_absent_is_unavailable(self):
        status = provider.probe(environ={}, paths=self.paths())
        self.assertUnavailable(status.session, "session-unset")

    def test_all_domains_unavailable_still_returns_one_snapshot(self):
        empty = self.root / "empty"
        status = provider.probe(environ={}, paths=provider.HostPaths(
                                              proc_route=str(empty / "route"),
                                              sys_class_net=str(empty / "net"),
                                              proc_asound_cards=str(empty / "cards"),
                                              sys_power_supply=str(empty / "power")))
        assert_rows(self, (
            ("status.network", self.assertUnavailable,
             lambda: status.network, lambda: "file-absent"),
            ("status.audio", self.assertUnavailable,
             lambda: status.audio, lambda: "no-audio-cards"),
            ("status.power", self.assertUnavailable,
             lambda: status.power, lambda: "no-battery"),
            ("status.session", self.assertUnavailable,
             lambda: status.session, lambda: "session-unset"),
        ))
        payload = json.loads(status.to_json_bytes().decode("ascii"))
        self.assertEqual(frozenset(payload["domains"]),
                         frozenset(provider.DOMAINS))


class HostStatusProviderMalformedTests(_ProviderFixture):
    def test_malformed_route_table_is_malformed_not_disconnected(self):
        status = self.snapshot(proc_route=self.write("proc/net/garbage",
                                                     b"\x00\x01garbage\n", binary=True))
        self.assertUnavailable(status.network, "malformed-content")

    def test_truncated_route_row_is_malformed(self):
        truncated = ROUTE_HEADER + "eth0\t00000000\t0101A8C0\t0003"
        status = self.snapshot(proc_route=self.write("proc/net/truncated",
                                                     truncated))
        self.assertUnavailable(status.network, "malformed-content")

    def test_oversized_route_table_is_refused_at_the_byte_cap(self):
        status = self.snapshot(proc_route=self.write("proc/net/huge",
                                                     "0 " * 6000))
        self.assertUnavailable(status.network, "file-too-large")

    def test_battery_capacity_above_one_hundred_keeps_the_battery_present(self):
        self.battery(capacity="150\n")
        status = provider.probe(environ={}, paths=self.paths())
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.power.available),
            ('assertIsNone#2', self.assertIsNone, lambda: status.power.value.percent),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: status.power.notes, lambda: ('out-of-range',)),
            ('assertEqual#2', self.assertEqual, lambda: status.power.value.device, lambda: 'BAT0'),
        ))

    def test_non_numeric_battery_capacity_keeps_the_battery_present(self):
        self.battery(capacity="eighty\n")
        status = provider.probe(environ={}, paths=self.paths())
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.power.available),
            ('assertIsNone#2', self.assertIsNone, lambda: status.power.value.percent),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: status.power.notes, lambda: ('malformed-content',)),
        ))

    def test_a_directory_where_a_file_is_declared_is_not_read_as_a_value(self):
        directory = self.root / "cards-dir"
        directory.mkdir()
        status = self.snapshot(proc_asound_cards=str(directory))
        self.assertUnavailable(status.audio, "not-regular-file")

    def test_truncated_card_list_without_a_valid_card_is_malformed(self):
        # Bytes were supplied but no card line was understood: this is an
        # unrecognised answer, not the kernel's "no cards" answer.
        status = self.snapshot(proc_asound_cards=self.write("proc/asound/broken",
                                                            " 0 [PCH"))
        self.assertUnavailable(status.audio, "malformed-content")

    def test_non_ascii_card_bytes_are_not_echoed(self):
        status = self.snapshot(proc_asound_cards=self.write(
                "proc/asound/latin1", b" 0 [PCH]: caf\xe9 card\n", binary=True))
        self.assertUnavailable(status.audio, "malformed-content")


class HostStatusProviderSessionTests(_ProviderFixture):
    def test_lock_signal_tokens_are_the_only_lock_fact(self):
        for token, expected in (("locked\n", True), ("unlocked\n", False)):
            with self.subTest(token=token):
                paths = self.paths(lock_signal=self.write("lock-" + token.strip(),
                                                          token))
                status = provider.probe(
                    environ={"XDG_SESSION_TYPE": "x11"}, paths=paths)
                self.assertIs(status.session.value.locked, expected)
                self.assertEqual(status.session.notes,
                                 ("seat-unset", "scope-unset"))

    def test_no_lock_signal_is_reported_as_a_note(self):
        status = provider.probe(
            environ={"XDG_SESSION_TYPE": "x11"}, paths=self.paths())
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: status.session.value.locked),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: status.session.notes, lambda: ('seat-unset', 'scope-unset', 'no-lock-signal')),
        ))

    def test_hostile_session_value_degrades_to_a_note(self):
        status = provider.probe(
            environ={"XDG_SESSION_TYPE": "wayland\n", "XDG_CURRENT_DESKTOP":
                     "KDE"}, paths=self.paths())
        self.assertTrue(status.session.available)
        # An unrecognised value never becomes an empty type: the row says the
        # type is unspecified instead of letting a consumer fall back to tty.
        assert_rows(self, (
            ('status.session.value.session_type', self.assertEqual,
             lambda: status.session.value.session_type,
             lambda: 'unspecified'),
            ('status.session.value.desktop', self.assertEqual, lambda: status.session.value.desktop, lambda: 'KDE'),
            ('status.session.notes', self.assertEqual,
             lambda: status.session.notes,
             lambda: ('control-characters', 'seat-unset', 'scope-unset',
                      'no-lock-signal')),
        ))

    def test_non_string_session_value_cannot_claim_a_session(self):
        status = provider.probe(
            environ={"XDG_SESSION_TYPE": 7}, paths=self.paths())
        self.assertUnavailable(status.session, "malformed-content")

    def test_desktop_colon_suffix_is_dropped_before_validation(self):
        status = provider.probe(
            environ={"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}, paths=self.paths())
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.session.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: status.session.value.desktop, lambda: 'ubuntu'),
        ))


class HostStatusProviderPathTests(_ProviderFixture):
    def test_hostile_path_shapes_are_refused_before_any_read(self):
        hostile = (
            "proc/net/route",              # relative
            "/proc/net/../etc/shadow",     # traversal
            "/proc/./net/route",           # dot component
            "/proc//net/route",            # empty component
            "/proc/net/route/",            # trailing separator
            "/proc/net/route\x00",         # NUL
            "/proc/net/ro\tute",           # control character
            "",                            # empty
            "/" + "a" * 5000,              # overlong
            None, 7, b"/proc/net/route", Path("/proc/net/route"),
        )
        for value in hostile:
            with self.subTest(value=repr(value)):
                with self.assertRaises(provider.HostStatusError):
                    provider.HostPaths(proc_route=value)

    def test_paths_and_environment_containers_are_type_checked(self):
        with self.assertRaises(provider.HostStatusError):
            provider.probe(environ={}, paths="/proc")
        with self.assertRaises(provider.HostStatusError):
            provider.probe(environ=("XDG_SESSION_TYPE", "x11"),
                           paths=self.paths())


class HostStatusProviderContractTests(_ProviderFixture):
    def test_domains_match_the_existing_quick_controls_vocabulary(self):
        from canopy_features.system.quick_controls_state import (
            DOMAINS as state_domains)
        self.assertEqual(provider.DOMAINS, state_domains)

    def test_direct_construction_is_as_strict_as_the_probe(self):
        cases = (
            lambda: provider.PowerValue(150, "discharging", "BAT0"),
            lambda: provider.PowerValue(50, "melting", "BAT0"),
            lambda: provider.NetworkValue(True, "wlan 0", "route"),
            lambda: provider.NetworkValue(False, "wlan0", "route"),
            lambda: provider.AudioValue(0, "PCH", "bad sink/name"),
            lambda: provider.SessionValue("plasma", "KDE"),
            lambda: provider.DomainReading("audio", reason="free text reason"),
            lambda: provider.DomainReading("network"),
            lambda: provider.DomainReading("audio",
                                          value=provider.AudioValue(0, "PCH"),
                                          notes=("no-default-sink",) * 5),
        )
        for index, build in enumerate(cases):
            with self.subTest(case=index):
                with self.assertRaises(provider.HostStatusError):
                    build()

    def test_snapshot_is_frozen_bounded_and_deterministic(self):
        self.battery()
        first = provider.probe(environ={"XDG_SESSION_TYPE": "wayland"},
                               paths=self.paths())
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: first.to_json_bytes(), lambda: first.to_json_bytes()),
            ('assertLessEqual#2', self.assertLessEqual, lambda: len(first.to_json_bytes()), lambda: provider.MAX_JSON_BYTES),
        ))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: first.to_json_bytes().isascii()),
        ))
        with self.assertRaises(FrozenInstanceError):
            first.network = None
        view = first.to_dict()
        self.assertIsInstance(view, MappingProxyType)
        self.assertIsNot(view, first.to_dict())
        with self.assertRaises(TypeError):
            view["schema"] = "other"
        self.assertEqual(tuple(view["domains"]), provider.DOMAINS)

    def test_json_byte_cap_is_enforced_before_return(self):
        record = provider.probe(environ={}, paths=self.paths())
        with patch.object(provider, "MAX_JSON_BYTES", 32):
            with self.assertRaises(provider.HostStatusError):
                record.to_json_bytes()

    def test_source_is_read_only_bounded_and_clockless(self):
        source = PROVIDER_SOURCE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        # ``subprocess`` is exempt for exactly one reason: ``MixerClient``, the
        # bounded client that gives the audio row a volume. The spawn shape is
        # pinned below -- argv vector, ``shell=False``, one deadline, one byte
        # cap -- so the exemption cannot widen into a licence to run commands.
        forbidden_imports = {"socket", "time", "datetime", "random",
                             "threading", "multiprocessing", "select", "signal",
                             "ctypes", "urllib", "http", "asyncio"}
        self.assertFalse(imported & forbidden_imports,
                         "unexpected imports: %r" % (imported & forbidden_imports))
        for forbidden in ("O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC",
                          "O_APPEND", "os.remove", "os.rename", "os.unlink",
                          "os.mkdir", "os.chmod", "socket.", "shell=True",
                          "os.system", "os.popen", "os.spawn", "os.exec"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
        # The single spawn path is bounded in the source, not only in review.
        assert_rows(self, (
            ('assertIn#1', self.assertIn, lambda: 'shell=False', lambda: source),
            ('assertIn#2', self.assertIn, lambda: 'communicate(timeout=', lambda: source),
        ))

    def test_a_hostile_card_name_is_never_promoted_into_a_value(self):
        status = self.snapshot(proc_asound_cards=self.write(
                "proc/asound/evil",
                ' 0 [PCH            ]: HDA-Intel - HDA Intel PCH"\n'))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: status.audio.available),
        ))
        assert_rows(self, (
            ('assertNotIn#1', self.assertNotIn, lambda: '"', lambda: status.audio.value.card_name),
        ))


# The row sentence a user sees for the power domain, mirroring
# ``observedSentence``/``disclosureFor`` in QuickControlsOverlay.qml: a fixed
# label per published token, the presence phrase for an unknown battery, and
# the fixed control disclosure when no battery exists. Nothing here invents a
# label: ``POWER_LABELS`` is the shipped vocabulary.
POWER_LABELS = {
    "charging": "Charging",
    "discharging": "On battery",
    "full": "Fully charged",
    "not_charging": "Plugged in, not charging",
    "unknown": "Unknown — no host status",
}
POWER_UNAVAILABLE_SENTENCE = (
    "Unavailable — privileged host changes are not performed")


def power_sentence(reading):
    if not reading.available:
        return POWER_UNAVAILABLE_SENTENCE
    value = reading.value
    label = POWER_LABELS[value.status]
    if value.percent is None:
        return "Battery present" if value.status == "unknown" else label
    if value.status == "unknown":
        return "Battery present · %d%%" % value.percent
    return "%s · %d%%" % (label, value.percent)


# A table row keeps only the assertions its method made before it was folded.
# ``_NOT_ASSERTED`` means "this row never claimed that field", so folding can
# never silently add a claim to a row that did not make one.
_NOT_ASSERTED = object()


class PowerStatusMatrixTests(_ProviderFixture):
    """One sysfs fixture per kernel status plus every hostile shape the probe
    must survive. Assertions are on the user-visible row sentence, not only on
    the internal token, because the measured defect was an invisible row."""

    def assert_status(self, reading, token, detail, percent):
        self.assertTrue(reading.available)
        assert_rows(self, (
            ("reading.value.status", self.assertEqual,
             lambda: reading.value.status, lambda: token),
            ("reading.value.detail", self.assertEqual,
             lambda: reading.value.detail, lambda: detail),
            ("reading.value.percent", self.assertEqual,
             lambda: reading.value.percent, lambda: percent),
            ("reading.value.status (assertIn)", self.assertIn,
             lambda: reading.value.status, lambda: provider.POWER_STATUSES),
        ))
        return reading

    def assert_power_row(self, capacity, status, token, detail, percent, **battery):
        row = self.power_row(capacity, status, **battery)
        self.assert_status(row, token, detail, percent)
        return row

    # One row per kernel status value. The label is the method name this row
    # used to be, so a row that fails names itself and leaves its siblings
    # green; the assertions are the ones that method made, no more, no fewer.
    def test_every_kernel_status_value_maps_to_its_published_row(self):
        rows = (
            ("test_charging_maps_to_the_published_charging_token",
             "58\n", "Charging\n", "charging", "Charging", 58,
             "Charging · 58%", ()),
            ("test_discharging_maps_to_the_published_discharging_token",
             "87\n", "Discharging\n", "discharging", "Discharging", 87,
             "On battery · 87%", ()),
            ("test_full_battery_is_fully_charged_not_unknown",
             "100\n", "Full\n", "full", "Full", 100,
             "Fully charged · 100%", _NOT_ASSERTED),
            ("test_not_charging_battery_is_plugged_in_not_charging",
             "60\n", "Not charging\n", "not_charging", "Not charging", 60,
             "Plugged in, not charging · 60%", _NOT_ASSERTED),
            ("test_kernel_unknown_is_reported_as_the_published_unknown_token",
             "50\n", "Unknown\n", "unknown", "Unknown", 50,
             "Battery present · 50%", _NOT_ASSERTED),
            ("test_empty_status_file_is_unknown_without_invented_detail",
             "42\n", "", "unknown", None, 42,
             "Battery present · 42%", _NOT_ASSERTED),
            ("test_unrecognised_ascii_status_keeps_the_raw_value_in_detail",
             "42\n", "Melting\n", "unknown", "Melting", 42,
             "Battery present · 42%", _NOT_ASSERTED),
            ("test_status_whitespace_and_case_are_normalised_for_the_token",
             "31\n", "  DISCHARGING \n", "discharging", "DISCHARGING", 31,
             "On battery · 31%", _NOT_ASSERTED),
            ("test_lowercase_full_is_the_same_state_as_capitalised_full",
             "100\n", "full\n", "full", "full", 100,
             _NOT_ASSERTED, _NOT_ASSERTED),
        )
        for (label, capacity, status, token, detail, percent, sentence,
             notes) in rows:
            with self.subTest(case=label):
                row = self.assert_power_row(capacity, status, token, detail,
                                            percent)
                if sentence is not _NOT_ASSERTED:
                    self.assertEqual(power_sentence(row), sentence)
                if notes is not _NOT_ASSERTED:
                    self.assertEqual(row.notes, notes)

    def test_non_ascii_status_is_not_guessed_or_echoed(self):
        self.battery(capacity="42\n")
        self.write("sys/power_supply/BAT0/status", b"Voll\xff\n", binary=True)
        power = self.assert_status(self.probe_power(), "unknown", None, 42)
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: power_sentence(power), lambda: 'Battery present · 42%'),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: power.value.detail),
        ))

    def test_absent_status_value_still_reports_the_battery_as_unknown(self):
        rows = (
            ("test_missing_status_file_still_reports_the_battery", "absent"),
            ("test_status_file_that_is_a_directory_is_not_a_status",
             "directory"),
        )
        for label, kind in rows:
            with self.subTest(case=label):
                if kind == "absent":
                    self.assert_power_row("87\n", None, "unknown", None, 87)
                    continue
                self.battery()
                status_path = (self.root / "sys" / "power_supply" / "BAT0" /
                               "status")
                status_path.unlink()
                status_path.mkdir()
                self.assert_status(self.probe_power(), "unknown", None, 87)

    def test_ac_only_host_has_no_battery(self):
        self.write("sys/power_supply/AC/type", "Mains\n")
        self.write("sys/power_supply/AC/capacity", "100\n")
        self.write("sys/power_supply/AC/status", "Unknown\n")
        power = self.probe_power()
        self.assertUnavailable(power, "no-battery")
        self.assertEqual(power_sentence(power), POWER_UNAVAILABLE_SENTENCE)

    def test_battery_plus_ac_prefers_the_battery(self):
        self.write("sys/power_supply/AC/type", "Mains\n")
        self.write("sys/power_supply/AC/capacity", "100\n")
        power = self.assert_status(self.power_row("77\n", "Discharging\n"),
                                   "discharging", "Discharging", 77)
        self.assertEqual(power.value.device, "BAT0")

    def test_battery_sorted_after_mains_is_still_found(self):
        self.write("sys/power_supply/AC0/type", "Mains\n")
        power = self.assert_status(self.power_row("64\n", "Charging\n"),
                                   "charging", "Charging", 64)
        self.assertEqual(power.value.device, "BAT0")

    def test_unreadable_capacity_reports_presence_without_a_percentage(self):
        self.battery(capacity=None, status="Charging\n")
        (self.root / "sys" / "power_supply" / "BAT0" / "capacity").mkdir()
        power = self.assert_status(self.probe_power(), "charging", "Charging", None)
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: power.notes, lambda: ('not-regular-file',)),
            ('assertEqual#2', self.assertEqual, lambda: power_sentence(power), lambda: 'Charging'),
        ))

    def test_missing_capacity_file_reports_presence_without_a_percentage(self):
        row = self.assert_power_row(None, "Discharging\n", "discharging",
                                    "Discharging", None)
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: row.notes, lambda: ('file-absent',)),
            ('assertEqual#2', self.assertEqual, lambda: power_sentence(row), lambda: 'On battery'),
        ))

    def test_every_capacity_value_keeps_its_presence_and_its_note(self):
        rows = (
            ("test_capacity_above_one_hundred_is_out_of_range_not_absent",
             "150\n", "Full\n", "full", "Full", None, "out-of-range",
             "Fully charged"),
            ("test_negative_capacity_is_out_of_range_not_absent",
             "-5\n", "Discharging\n", "discharging", "Discharging", None,
             "out-of-range", _NOT_ASSERTED),
            ("test_non_numeric_capacity_is_malformed_not_absent",
             "eighty\n", "Discharging\n", "discharging", "Discharging", None,
             "malformed-content", _NOT_ASSERTED),
            ("test_zero_capacity_is_a_real_zero",
             "0\n", "Discharging\n", "discharging", "Discharging", 0,
             _NOT_ASSERTED, "On battery · 0%"),
            ("test_one_hundred_capacity_is_a_real_hundred",
             "100\n", "Charging\n", "charging", "Charging", 100,
             _NOT_ASSERTED, "Charging · 100%"),
        )
        for (label, capacity, status, token, detail, percent, note,
             sentence) in rows:
            with self.subTest(case=label):
                row = self.assert_power_row(capacity, status, token, detail,
                                            percent)
                if note is not _NOT_ASSERTED:
                    self.assertEqual(row.notes, (note,))
                if sentence is not _NOT_ASSERTED:
                    self.assertEqual(power_sentence(row), sentence)

    def test_type_file_spelling_does_not_hide_the_battery(self):
        rows = (
            ("test_type_file_with_trailing_whitespace_is_a_battery",
             "Battery \t\n", "55\n", "Charging\n", "charging", "Charging", 55),
            ("test_type_file_case_does_not_hide_the_battery",
             "BATTERY\n", "55\n", "Full\n", "full", "Full", 55),
        )
        for label, kind, capacity, status, token, detail, percent in rows:
            with self.subTest(case=label):
                self.assert_power_row(capacity, status, token, detail, percent,
                                      kind=kind)

    def test_mains_device_with_capacity_is_still_not_a_battery(self):
        self.battery(kind="Mains\n", capacity="100\n", status="Unknown\n")
        power = self.probe_power()
        self.assertUnavailable(power, "no-battery")

    def test_symlinked_battery_directory_is_not_followed(self):
        outside = self.root / "outside-battery"
        outside.mkdir()
        (outside / "type").write_text("Battery\n", encoding="ascii")
        (outside / "capacity").write_text("99\n", encoding="ascii")
        (outside / "status").write_text("Charging\n", encoding="ascii")
        supply = self.root / "sys" / "power_supply"
        supply.mkdir(parents=True)
        self.symlink(outside, supply / "BAT0")
        power = self.probe_power()
        self.assertUnavailable(power, "no-battery")
        self.assertNotIn(b"99", provider.probe(
            environ={}, paths=self.paths()).to_json_bytes())

    def test_symlinked_status_file_is_not_followed(self):
        self.battery(capacity="66\n", status="Charging\n")
        outside = self.root / "outside-status"
        outside.write_text("Discharging\n", encoding="ascii")
        status_path = self.root / "sys" / "power_supply" / "BAT0" / "status"
        status_path.unlink()
        self.symlink(outside, status_path)
        power = self.probe_power()
        self.assert_status(power, "unknown", None, 66)
        self.assertIsNone(power.value.detail)

    def test_symlinked_capacity_file_is_not_followed(self):
        self.battery(capacity="66\n", status="Charging\n")
        outside = self.root / "outside-capacity"
        outside.write_text("1\n", encoding="ascii")
        capacity_path = self.root / "sys" / "power_supply" / "BAT0" / "capacity"
        capacity_path.unlink()
        self.symlink(outside, capacity_path)
        power = self.assert_status(self.probe_power(), "charging", "Charging", None)
        self.assertEqual(power.notes, ("file-unreadable",))

    def test_a_file_where_the_supply_directory_is_declared_is_unreadable(self):
        path = self.root / "power-not-a-directory"
        path.write_text("x", encoding="ascii")
        power = self.probe_power(sys_power_supply=str(path))
        self.assertUnavailable(power, "file-unreadable")

    def test_a_directory_that_cannot_be_listed_is_bounded(self):
        with patch.object(provider.os, "scandir",
                          side_effect=PermissionError("denied")):
            power = self.probe_power()
        self.assertUnavailable(power, "file-unreadable")
        self.assertEqual(power_sentence(power), POWER_UNAVAILABLE_SENTENCE)

    def test_overfull_directory_still_finds_a_battery_within_the_bound(self):
        self.battery(capacity="73\n", status="Charging\n")
        for index in range(70):
            self.write("sys/power_supply/z%03d/type" % index, "Mains\n")
        power = self.probe_power()
        self.assert_status(power, "charging", "Charging", 73)
        self.assertEqual(power.value.device, "BAT0")

    def test_overfull_directory_without_a_battery_is_not_called_absent(self):
        for index in range(70):
            self.write("sys/power_supply/z%03d/type" % index, "Mains\n")
        power = self.probe_power()
        self.assertUnavailable(power, "file-too-large")

    def test_battery_past_the_candidate_bound_is_not_called_absent(self):
        for index in range(9):
            self.write("sys/power_supply/Aaa%d/type" % index, "Mains\n")
        power = self.power_row("80\n", "Charging\n")
        self.assertUnavailable(power, "file-too-large")

    def test_battery_at_the_candidate_bound_is_still_found(self):
        for index in range(7):
            self.write("sys/power_supply/Aaa%d/type" % index, "Mains\n")
        power = self.assert_power_row("80\n", "Charging\n", "charging",
                                      "Charging", 80)
        self.assertEqual(power.value.device, "BAT0")

    def test_status_longer_than_its_byte_cap_degrades_to_unknown(self):
        self.battery(capacity="44\n")
        self.write("sys/power_supply/BAT0/status", "A" * 40)
        power = self.probe_power()
        self.assert_status(power, "unknown", None, 44)

    def test_every_kernel_status_stays_inside_the_published_vocabulary(self):
        cases = ("Charging", "Discharging", "Full", "Not charging",
                 "Unknown", "", "Melting", "FULL")
        for status in cases:
            with self.subTest(status=status):
                self.battery(capacity="100\n", status=status + "\n")
                power = self.probe_power()
                assert_one_rows(self, (
                    ('assertTrue#1', self.assertTrue, lambda: power.available),
                ))
                assert_rows(self, (
                    ('assertIn#1', self.assertIn, lambda: power.value.status, lambda: {'charging', 'discharging', 'full', 'not_charging', 'unknown'}),
                    ('assertNotIn#2', self.assertNotIn, lambda: power.value.status, lambda: {'not-charging'}),
                ))
                assert_one_rows(self, (
                    ('assertTrue#1', self.assertTrue, lambda: power_sentence(power).startswith(('Charging', 'On battery', 'Fully charged', 'Plugged in, not charging', 'Battery present'))),
                ))

    def test_power_json_is_ascii_and_carries_the_raw_detail(self):
        self.battery(capacity="100\n", status="Full\n")
        payload = provider.probe(environ={}, paths=self.paths())
        encoded = payload.to_json_bytes()
        self.assertTrue(encoded.isascii())
        power = json.loads(encoded.decode("ascii"))["domains"]["power"]
        assert_rows(self, (
            ("power['value']['detail']", self.assertEqual, lambda: power['value']['detail'], lambda: 'Full'),
            ("power['value']['status']", self.assertEqual, lambda: power['value']['status'], lambda: 'full'),
            ("power['value']['percent']", self.assertEqual, lambda: power['value']['percent'], lambda: 100),
        ))
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: power['available']),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: power['notes'], lambda: []),
        ))

    def test_detail_is_bounded_at_construction(self):
        for detail in ("F\u00fcll", "x" * 33, "tab\there", ""):
            with self.subTest(detail=repr(detail)):
                with self.assertRaises(provider.HostStatusError):
                    provider.PowerValue(50, "unknown", "BAT0", detail)
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: provider.PowerValue(50, 'unknown', 'BAT0', 'Full').detail, lambda: 'Full'),
        ))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: provider.PowerValue(50, 'unknown', 'BAT0').detail),
        ))


class _ProviderRowFixture(_ProviderFixture):
    """Fixture helpers that lie about ``st_size`` or deny one open only.

    The stat-size lie is the exact shape of the power-row incident: a /sys
    attribute that reports one page (4096) while returning five bytes. A read
    bound taken from that number rejects the value as ``file-too-large``.
    """

    def session_of(self, environ, **paths):
        """The session reading for one environment and fixture overrides."""
        return provider.probe(environ=environ, paths=self.paths(**paths)).session

    def session_row(self, **environ):
        """The session reading one declared environment produces."""
        return provider.probe(environ=environ, paths=self.paths()).session

    def stat_size(self, path, size=4096):
        real = provider.os.stat
        wanted = os.path.normcase(str(path))

        def lying(candidate, *args, **kwargs):
            result = real(candidate, *args, **kwargs)
            if os.path.normcase(str(candidate)) != wanted:
                return result
            return os.stat_result((
                result.st_mode, result.st_ino, result.st_dev,
                result.st_nlink, result.st_uid, result.st_gid, size,
                result.st_atime, result.st_mtime, result.st_ctime))

        return patch.object(provider.os, "stat", side_effect=lying)

    def deny_open(self, path):
        real = provider.os.open
        wanted = os.path.normcase(str(path))

        def denied(candidate, *args, **kwargs):
            if os.path.normcase(str(candidate)) == wanted:
                raise PermissionError(13, "denied")
            return real(candidate, *args, **kwargs)

        return patch.object(provider.os, "open", side_effect=denied)


class ReadBoundAuditTests(_ProviderRowFixture):
    """The bound must count bytes read, never the size reported by stat."""

    def test_read_ignores_a_page_sized_stat_and_returns_five_bytes(self):
        path = Path(self.write("sys/class/net/eth0/operstate", "up\n"))
        with self.stat_size(path, 4096):
            self.assertEqual(provider._read(str(path), 32), "up\n")

    def test_page_sized_stat_does_not_hide_any_power_fact(self):
        rows = (
            ("test_power_capacity_with_page_sized_stat_still_reports_the_percent",
             "capacity", "87\n", "Charging\n",
             {"available": True, "percent": 87, "status": "charging",
              "notes": ()}),
            ("test_power_status_with_page_sized_stat_still_reports_charging",
             "status", "87\n", "Charging\n",
             {"available": True, "status": "charging", "detail": "Charging"}),
            ("test_power_type_with_page_sized_stat_still_finds_the_battery",
             "type", "42\n", "Discharging\n",
             {"available": True, "device": "BAT0"}),
        )
        for label, name, capacity, status, expected in rows:
            with self.subTest(case=label):
                self.battery(capacity=capacity, status=status)
                path = self.root / "sys" / "power_supply" / "BAT0" / name
                with self.stat_size(path, 4096):
                    power = provider.probe(environ={}, paths=self.paths()).power
                self.assertEqual(power.available,
                                 expected.get("available", True))
                for field in ("percent", "status", "detail", "device", "notes"):
                    if field in expected:
                        owner = power if field == "notes" else power.value
                        self.assertEqual(getattr(owner, field), expected[field])

    def test_network_operstate_with_page_sized_stat_still_reports_up(self):
        self.write("sys/class/net/wlan0/operstate", "up\n")
        operstate = self.root / "sys" / "class" / "net" / "wlan0" / "operstate"
        paths = self.paths(proc_route=str(self.root / "no-route"))
        with self.stat_size(operstate, 4096):
            network = provider.probe(environ={}, paths=paths).network
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: network.available),
        ))
        assert_rows(self, (
            ('assertIs#1', self.assertIs, lambda: network.value.connected, lambda: True),
            ('assertEqual#2', self.assertEqual, lambda: network.value.interface, lambda: 'wlan0'),
        ))

    def test_audio_cards_with_page_sized_stat_still_reports_the_card(self):
        cards = self.root / "proc" / "asound" / "cards"
        with self.stat_size(cards, 4096):
            audio = provider.probe(environ={}, paths=self.paths()).audio
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: audio.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: audio.value.card_name, lambda: 'PCH'),
        ))


class NetworkRowTotalityTests(_ProviderRowFixture):
    def test_present_route_reports_connected_with_its_interface(self):
        status = provider.probe(environ={}, paths=self.paths())
        self.assertTrue(status.network.available)
        assert_rows(self, (
            ('status.network.value.connected', self.assertIs, lambda: status.network.value.connected, lambda: True),
            ('status.network.value.interface', self.assertEqual,
             lambda: status.network.value.interface,
             lambda: 'wlan0'),
            ('status.network.notes', self.assertEqual, lambda: status.network.notes, lambda: ()),
        ))

    def test_operstate_reasons_name_what_went_wrong(self):
        rows = (
            ("test_absent_route_and_absent_net_directory_is_a_named_reason",
             None, True, "file-absent"),
            ("test_unrecognised_operstate_is_not_reported_as_disconnected",
             "dormant\n", False, "malformed-content"),
            ("test_truncated_operstate_reports_the_byte_bound",
             "u" * 40, False, "file-too-large"),
        )
        for label, operstate, net_absent, reason in rows:
            with self.subTest(case=label):
                overrides = {"proc_route": str(self.root / "missing-route")}
                if net_absent:
                    overrides["sys_class_net"] = str(self.root / "missing-net")
                if operstate is not None:
                    # "dormant" never means "not connected"; the module did not
                    # understand the bytes, so it must say so instead of
                    # inventing a negative fact.
                    self.write("sys/class/net/eth0/operstate", operstate)
                network = provider.probe(environ={},
                                         paths=self.paths(**overrides)).network
                self.assertUnavailable(network, reason)

    def test_a_directory_where_the_route_belongs_falls_back_to_operstate(self):
        directory = self.root / "route-is-a-directory"
        directory.mkdir()
        self.write("sys/class/net/eth0/operstate", "up\n")
        network = self.snapshot(proc_route=str(directory)).network
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: network.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: network.value.signal, lambda: 'operstate'),
            ('assertEqual#2', self.assertEqual, lambda: network.value.interface, lambda: 'eth0'),
        ))

    def test_unreadable_route_falls_back_to_operstate(self):
        route = self.write("proc/net/route", ROUTE_CONNECTED)
        self.write("sys/class/net/eth0/operstate", "down\n")
        paths = self.paths(proc_route=route)
        with self.deny_open(route):
            network = provider.probe(environ={}, paths=paths).network
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: network.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: network.value.signal, lambda: 'operstate'),
            ('assertIs#2', self.assertIs, lambda: network.value.connected, lambda: False),
        ))

    def test_operstate_trailing_newline_and_case_are_understood(self):
        self.write("sys/class/net/eth0/operstate", " Up \n")
        network = self.snapshot(
            proc_route=str(self.root / "missing-route")).network
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: network.available),
        ))
        assert_rows(self, (
            ('assertIs#1', self.assertIs, lambda: network.value.connected, lambda: True),
        ))

    def test_a_down_interface_plus_an_unrecognised_one_carries_a_note(self):
        self.write("sys/class/net/eth0/operstate", "down\n")
        self.write("sys/class/net/eth1/operstate", "dormant\n")
        network = self.snapshot(
            proc_route=str(self.root / "missing-route")).network
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: network.available),
        ))
        assert_rows(self, (
            ('assertIs#1', self.assertIs, lambda: network.value.connected, lambda: False),
            ('assertEqual#2', self.assertEqual, lambda: network.notes, lambda: ('malformed-content',)),
        ))


class AudioRowTotalityTests(_ProviderRowFixture):
    def test_present_card_list_with_trailing_newline_is_available(self):
        audio = provider.probe(environ={}, paths=self.paths()).audio
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: audio.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: audio.value.card_index, lambda: 0),
            ('assertEqual#2', self.assertEqual, lambda: audio.value.card_name, lambda: 'PCH'),
        ))

    def test_every_card_list_shape_gets_its_named_answer(self):
        rows = (
            ("test_absent_card_list_is_no_audio_cards",
             "absent", None, "no-audio-cards"),
            ("test_empty_card_list_is_no_audio_cards",
             "file", "", "no-audio-cards"),
            # The kernel prints this exact marker when a card list exists but
            # no card does; it is an answer, not malformed content.
            ("test_kernel_no_soundcards_marker_is_no_audio_cards",
             "file", "--- no soundcards ---\n", "no-audio-cards"),
            ("test_unrecognised_card_bytes_are_malformed_not_absent",
             "file", "nothing resembling a card\n", "malformed-content"),
            ("test_truncated_card_list_reports_the_byte_bound",
             "file", "x" * (provider.MAX_CARDS_BYTES + 1), "file-too-large"),
            ("test_a_directory_where_the_card_list_belongs_is_not_a_value",
             "directory", None, "not-regular-file"),
        )
        for index, (label, kind, payload, reason) in enumerate(rows):
            with self.subTest(case=label):
                if kind == "absent":
                    cards = str(self.root / "no-cards")
                elif kind == "directory":
                    directory = self.root / "cards-directory"
                    directory.mkdir(exist_ok=True)
                    cards = str(directory)
                else:
                    cards = self.write("proc/asound/row-%d" % index, payload)
                audio = provider.probe(environ={},
                                       paths=self.paths(proc_asound_cards=cards)).audio
                self.assertUnavailable(audio, reason)

    def test_unreadable_card_list_is_a_named_reason(self):
        cards = self.write("proc/asound/cards", CARDS_PRESENT)
        paths = self.paths(proc_asound_cards=cards)
        with self.deny_open(cards):
            audio = provider.probe(environ={}, paths=paths).audio
        self.assertUnavailable(audio, "file-unreadable")

    def test_sink_value_with_trailing_newline_is_the_sink(self):
        sink = self.write("pulse/sink", SINK_NAME + "\n")
        audio = provider.probe(environ={},
                               paths=self.paths(default_sink=sink)).audio
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: audio.value.default_sink, lambda: SINK_NAME),
            ('assertEqual#2', self.assertEqual, lambda: audio.notes, lambda: ()),
        ))

    def test_unreadable_sink_is_a_note_and_keeps_the_card(self):
        sink = self.write("pulse/sink", SINK_NAME + "\n")
        paths = self.paths(default_sink=sink)
        with self.deny_open(sink):
            audio = provider.probe(environ={}, paths=paths).audio
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: audio.available),
            ('assertIsNone#2', self.assertIsNone, lambda: audio.value.default_sink),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: audio.notes, lambda: ('file-unreadable',)),
        ))


class PowerRowTotalityTests(_ProviderRowFixture):
    def test_unusable_capacity_keeps_its_named_note(self):
        rows = (
            ("test_missing_capacity_is_present_without_a_percentage",
             None, "file-absent"),
            ("test_truncated_capacity_reports_the_byte_bound",
             "1" * (provider.MAX_CAPACITY_BYTES + 1), "file-too-large"),
            ("test_unrecognised_capacity_is_malformed_not_absent",
             "eighty\n", "malformed-content"),
        )
        for label, capacity, note in rows:
            with self.subTest(case=label):
                power = self.power_row(capacity, "Charging\n")
                assert_one_rows(self, (
                    ('assertTrue#1', self.assertTrue, lambda: power.available),
                    ('assertIsNone#2', self.assertIsNone, lambda: power.value.percent),
                ))
                self.assertEqual(power.notes, (note,))

    def test_capacity_directory_is_present_without_a_percentage(self):
        self.battery(capacity=None, status="Charging\n")
        (self.root / "sys" / "power_supply" / "BAT0" / "capacity").mkdir()
        power = provider.probe(environ={}, paths=self.paths()).power
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: power.value.percent),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: power.notes, lambda: ('not-regular-file',)),
        ))

    def test_unreadable_capacity_is_present_without_a_percentage(self):
        self.battery(capacity="55\n", status="Charging\n")
        capacity = self.write("sys/power_supply/BAT0/capacity", "55\n")
        paths = self.paths()
        with self.deny_open(capacity):
            power = provider.probe(environ={}, paths=paths).power
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: power.available),
            ('assertIsNone#2', self.assertIsNone, lambda: power.value.percent),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: power.notes, lambda: ('file-unreadable',)),
        ))

    def test_status_value_and_raw_detail_are_both_kept(self):
        rows = (
            ("test_status_value_with_trailing_newline_is_understood",
             "Charging\n", "charging", "Charging"),
            ("test_unrecognised_status_keeps_the_battery_and_the_raw_detail",
             "Melting\n", "unknown", "Melting"),
        )
        for label, status, token, detail in rows:
            with self.subTest(case=label):
                power = self.power_row("60\n", status)
                self.assertTrue(power.available)
                self.assertEqual(power.value.status, token)
                self.assertEqual(power.value.detail, detail)

    def test_broken_type_is_not_called_no_battery(self):
        rows = (
            ("test_unreadable_type_is_not_reported_as_no_battery",
             "unreadable", "file-unreadable"),
            ("test_type_directory_is_not_reported_as_no_battery",
             "directory", "not-regular-file"),
        )
        for label, kind, reason in rows:
            with self.subTest(case=label):
                self.battery()
                path = self.root / "sys" / "power_supply" / "BAT0" / "type"
                if kind == "unreadable":
                    kind_path = self.write("sys/power_supply/BAT0/type",
                                          "Battery\n")
                    with self.deny_open(kind_path):
                        power = provider.probe(environ={},
                                               paths=self.paths()).power
                else:
                    path.unlink()
                    path.mkdir()
                    power = provider.probe(environ={},
                                           paths=self.paths()).power
                self.assertUnavailable(power, reason)


class SessionRowTotalityTests(_ProviderRowFixture):
    def test_each_declared_session_type_maps_to_its_own_token(self):
        rows = (
            ("test_x11_is_reported_as_x11_never_tty",
             "x11", "x11", "", None),
            ("test_wayland_is_reported_as_wayland",
             "wayland", "wayland", _NOT_ASSERTED, _NOT_ASSERTED),
            ("test_tty_is_reported_only_when_the_environment_says_tty",
             "TTY", "tty", _NOT_ASSERTED, _NOT_ASSERTED),
        )
        for label, raw, expected, seat, locked in rows:
            with self.subTest(case=label):
                session = self.session_row(XDG_SESSION_TYPE=raw)
                self.assertTrue(session.available)
                self.assertEqual(session.value.session_type, expected)
                if expected != "tty":
                    # A desktop session is never mistaken for a text console.
                    self.assertNotEqual(session.value.session_type, "tty")
                if seat is not _NOT_ASSERTED:
                    self.assertEqual(session.value.seat, seat)
                if locked is not _NOT_ASSERTED:
                    self.assertIsNone(session.value.locked)

    def test_type_seat_and_lock_are_three_separate_facts(self):
        session = self.session_of(
            {"XDG_SESSION_TYPE": "x11", "XDG_SEAT": "seat0"},
            lock_signal=self.write("lock", "locked\n"))
        # No display or SSH variable was supplied, so the scope is not known
        # and says so instead of claiming local.
        assert_rows(self, (
            ('session.value.session_type', self.assertEqual, lambda: session.value.session_type, lambda: 'x11'),
            ('session.value.seat', self.assertEqual, lambda: session.value.seat, lambda: 'seat0'),
            ('session.value.locked', self.assertIs, lambda: session.value.locked, lambda: True),
            ('session.notes', self.assertEqual, lambda: session.notes, lambda: ('scope-unset',)),
        ))

    def test_unknown_or_absent_type_says_unspecified_with_a_note(self):
        rows = (
            ("test_missing_type_with_a_desktop_says_unspecified_not_tty",
             {"XDG_CURRENT_DESKTOP": "GNOME"}, "session-unset", "GNOME"),
            ("test_unrecognised_type_says_unspecified_with_a_note",
             {"XDG_SESSION_TYPE": "plasma"}, "malformed-content",
             _NOT_ASSERTED),
        )
        for label, environ, note, desktop in rows:
            with self.subTest(case=label):
                session = self.session_row(**environ)
                assert_one_rows(self, (
                    ('assertTrue#1', self.assertTrue, lambda: session.available),
                ))
                assert_rows(self, (
                    ('assertEqual#1', self.assertEqual, lambda: session.value.session_type, lambda: 'unspecified'),
                    ('assertNotEqual#2', self.assertNotEqual, lambda: session.value.session_type, lambda: 'tty'),
                ))
                self.assertIn(note, session.notes)
                if desktop is not _NOT_ASSERTED:
                    self.assertEqual(session.value.desktop, desktop)

    def test_unusable_type_is_a_named_unavailable_row(self):
        rows = (
            ("test_overlong_type_is_value_too_long_not_truncated",
             {"XDG_SESSION_TYPE": "x" * 65}, "value-too-long"),
            ("test_no_session_inputs_at_all_is_a_named_unavailable_row",
             {}, "session-unset"),
            ("test_non_string_type_cannot_claim_a_session",
             {"XDG_SESSION_TYPE": 7}, "malformed-content"),
        )
        for label, environ, reason in rows:
            with self.subTest(case=label):
                # A truncated value is never cut down and presented as a token.
                self.assertUnavailable(self.session_row(**environ), reason)

    def test_seat_alone_still_produces_a_typed_row(self):
        session = self.session_row(XDG_SEAT="seat0")
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: session.available),
        ))
        assert_rows(self, (
            ('assertEqual#1', self.assertEqual, lambda: session.value.session_type, lambda: 'unspecified'),
            ('assertEqual#2', self.assertEqual, lambda: session.value.seat, lambda: 'seat0'),
        ))

    def test_invalid_seat_degrades_to_a_note_and_keeps_the_type(self):
        session = self.session_row(XDG_SESSION_TYPE="x11", XDG_SEAT="bad seat")
        self.assertTrue(session.available)
        assert_rows(self, (
            ('session.value.session_type', self.assertEqual, lambda: session.value.session_type, lambda: 'x11'),
            ('session.value.seat', self.assertEqual, lambda: session.value.seat, lambda: ''),
            ("'malformed-content'", self.assertIn, lambda: 'malformed-content', lambda: session.notes),
        ))

    def test_lock_file_trailing_newline_is_the_lock_fact(self):
        session = self.session_of({"XDG_SESSION_TYPE": "wayland"},
                                  lock_signal=self.write("lock-state",
                                                         "unlocked\n"))
        self.assertIs(session.value.locked, False)

    def test_unreadable_lock_file_is_a_note_not_a_guess(self):
        lock = self.write("lock-state", "locked\n")
        paths = self.paths(lock_signal=lock)
        with self.deny_open(lock):
            session = provider.probe(
                environ={"XDG_SESSION_TYPE": "x11"}, paths=paths).session
        assert_one_rows(self, (
            ('assertTrue#1', self.assertTrue, lambda: session.available),
            ('assertIsNone#2', self.assertIsNone, lambda: session.value.locked),
        ))
        assert_rows(self, (
            ('assertIn#1', self.assertIn, lambda: 'file-unreadable', lambda: session.notes),
        ))

    def test_lock_directory_is_not_a_lock_state(self):
        lock = self.root / "lock-dir"
        lock.mkdir()
        session = self.session_of({"XDG_SESSION_TYPE": "x11"},
                                  lock_signal=str(lock))
        assert_one_rows(self, (
            ('assertIsNone#1', self.assertIsNone, lambda: session.value.locked),
        ))
        assert_rows(self, (
            ('assertIn#1', self.assertIn, lambda: 'not-regular-file', lambda: session.notes),
        ))

    def test_session_json_carries_type_seat_and_lock_separately(self):
        record = self.snapshot(
            {"XDG_SESSION_TYPE": "x11", "XDG_SEAT": "seat0"},
            lock_signal=self.write("lock", "locked\n"))
        value = json.loads(record.to_json_bytes().decode("ascii"))[
            "domains"]["session"]["value"]
        assert_rows(self, (
            ("value['session_type']", self.assertEqual, lambda: value['session_type'], lambda: 'x11'),
            ("value['seat']", self.assertEqual, lambda: value['seat'], lambda: 'seat0'),
            ("value['locked']", self.assertIs, lambda: value['locked'], lambda: True),
        ))


if __name__ == "__main__":
    unittest.main()
