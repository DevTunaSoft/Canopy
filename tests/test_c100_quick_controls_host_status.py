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
from pathlib import Path
import tempfile
import unittest
from types import MappingProxyType
from unittest.mock import patch

from canopy_core.host_events import CAPABILITIES_TOPIC, TOPICS, HostEvents
from canopy_features.quick_controls import host_status_producer as producer
from canopy_features.quick_controls import host_status_provider as provider
from canopy_features.quick_controls.host_state import HostStateController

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
        self.assertEqual(frozenset(payload), WIRE_KEYS)
        self.assertEqual(payload["topic"], CAPABILITIES_TOPIC)
        self.assertIn(payload["topic"], TOPICS)
        self.assertIs(type(payload["topic"]), str)
        self.assertIs(type(payload["source"]), str)
        self.assertEqual(payload["source"], "host-status-file")
        self.assertIs(type(payload["network_connected"]), bool)
        self.assertIs(payload["network_connected"], True)
        self.assertIs(type(payload["volume_percent"]), int)
        self.assertEqual(payload["volume_percent"], 42)
        self.assertIs(type(payload["battery_charging"]), bool)
        self.assertIs(payload["battery_charging"], False)

    def test_omitted_facts_are_absent_not_null_or_fabricated(self):
        payload = json.loads(
            _compose(network_connected=None, battery_charging=None,
                     volume_percent=0).to_json_bytes().decode("utf-8"))
        self.assertEqual(frozenset(payload),
                         {"topic", "source", "volume_percent"})
        self.assertEqual(payload["volume_percent"], 0)
        self.assertNotIn(None, payload.values())

    def test_bytes_are_deterministic_bounded_and_ascii(self):
        first = _compose().to_json_bytes()
        self.assertIs(type(first), bytes)
        self.assertEqual(first, _compose().to_json_bytes())
        self.assertLessEqual(len(first), 16 * 1024)
        self.assertTrue(first.isascii())
        self.assertIn(b'"capabilities.report"', first)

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
        self.assertEqual(views["network"]["status_label"], "Connected")
        # audio_muted is deliberately not emitted (out of scope), so the muted
        # status stays unknown; only the supplied volume detail is published.
        self.assertEqual(views["audio"]["status"], "unknown")
        self.assertEqual(views["audio"]["detail_kind"], "volume")
        self.assertEqual(views["audio"]["detail_value"], 42)
        self.assertEqual(views["power"]["status_label"], "On battery")
        self.assertEqual(views["session"]["status"], "unknown")

    def test_from_payload_projects_trusted_mapping_without_echo(self):
        record = producer.from_payload({
            "network_connected": True,
            "volume_percent": 100,
            "other_consumer_field": "not-echoed",
        }, source="host-status-file")
        payload = json.loads(record.to_json_bytes().decode("utf-8"))
        self.assertEqual(frozenset(payload), WIRE_KEYS - {"battery_charging"})
        self.assertEqual(payload["volume_percent"], 100)
        self.assertNotIn("other_consumer_field", payload)
        self.assertNotIn("not-echoed", json.dumps(payload))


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
        self.assertEqual(_compose(volume_percent=0).volume_percent, 0)
        self.assertEqual(_compose(volume_percent=100).volume_percent, 100)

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
        self.assertEqual(record.to_json_bytes(), before)
        self.assertEqual(record.to_dict()["volume_percent"], 42)
        self.assertNotIn("battery_charging", record.to_dict())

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
            self.assertEqual(result.delivered, 1)
            self.assertEqual(result.callback_failures, 0)
            views = HostStateController.from_host_event(result.event).to_dict()
            self.assertEqual(views["network"]["status_label"], "Connected")
            self.assertEqual(views["power"]["status_label"], "On battery")
            self.assertEqual(views["audio"]["detail_value"], 42)
        finally:
            bus.close()


class PurityTests(unittest.TestCase):
    def test_no_io_process_clock_or_transport_imports(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        forbidden = {"os", "sys", "subprocess", "socket", "pathlib", "time",
                     "datetime", "random", "threading", "multiprocessing",
                     "signal", "ctypes", "dbus", "gi", "PyQt5", "PySide6"}
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module.split(".")[0])
        self.assertFalse(found & forbidden,
                         "unexpected imports: %r" % (found & forbidden))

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

    def battery(self, capacity="87\n", status="Discharging\n",
                kind="Battery\n", device="BAT0"):
        self.write("sys/power_supply/%s/type" % device, kind)
        self.write("sys/power_supply/%s/capacity" % device, capacity)
        self.write("sys/power_supply/%s/status" % device, status)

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
        self.assertEqual(reading.reason, reason)
        self.assertIn(reading.reason, provider.REASONS)
        self.assertLessEqual(len(reading.reason.encode("ascii")), 24)
        self.assertIsNone(reading.value)


class HostStatusProviderHappyPathTests(_ProviderFixture):
    def test_all_four_domains_are_available_from_declared_inputs(self):
        self.battery()
        paths = self.paths(default_sink=self.write("pulse/sink", SINK_NAME + "\n"),
                           lock_signal=self.write("lock", "unlocked\n"))
        status = provider.probe(
            environ={"XDG_SESSION_TYPE": "wayland",
                     "XDG_CURRENT_DESKTOP": "KDE"},
            paths=paths)
        self.assertTrue(status.network.available)
        self.assertEqual(dict(status.network.value.to_dict()),
                         {"connected": True, "interface": "wlan0",
                          "signal": "route"})
        self.assertTrue(status.audio.available)
        self.assertEqual(status.audio.value.card_index, 0)
        self.assertEqual(status.audio.value.card_name, "PCH")
        self.assertEqual(status.audio.value.default_sink, SINK_NAME)
        self.assertTrue(status.power.available)
        self.assertEqual(status.power.value.percent, 87)
        self.assertEqual(status.power.value.status, "discharging")
        self.assertEqual(status.power.value.device, "BAT0")
        self.assertTrue(status.session.available)
        self.assertEqual(status.session.value.session_type, "wayland")
        self.assertEqual(status.session.value.desktop, "KDE")
        self.assertIs(status.session.value.locked, False)
        self.assertEqual(status.session.notes, ("seat-unset", "scope-unset"))

    def test_network_falls_back_to_operstate_without_a_route_table(self):
        self.write("sys/class/net/lo/operstate", "unknown\n")
        self.write("sys/class/net/wlp2s0/operstate", "up\n")
        paths = self.paths(proc_route=str(self.root / "proc" / "net" / "missing"))
        status = provider.probe(environ={}, paths=paths)
        self.assertTrue(status.network.available)
        self.assertEqual(status.network.value.interface, "wlp2s0")
        self.assertEqual(status.network.value.signal, "operstate")

    def test_operstate_all_down_is_an_available_disconnected_fact(self):
        self.write("sys/class/net/eth0/operstate", "down\n")
        paths = self.paths(proc_route=str(self.root / "missing-route"))
        status = provider.probe(environ={}, paths=paths)
        self.assertTrue(status.network.available)
        self.assertIs(status.network.value.connected, False)
        self.assertEqual(status.network.value.interface, "")
        self.assertEqual(status.network.value.signal, "operstate")

    def test_route_without_a_default_is_disconnected_not_unavailable(self):
        paths = self.paths(proc_route=self.write("proc/net/no-default",
                                                 ROUTE_NO_DEFAULT))
        status = provider.probe(environ={}, paths=paths)
        self.assertTrue(status.network.available)
        self.assertIs(status.network.value.connected, False)
        self.assertEqual(status.network.value.signal, "route")

    def test_default_sink_is_read_only_when_the_caller_declares_it(self):
        sink = self.write("pulse/default-sink", SINK_NAME + "\n")
        status = provider.probe(environ={}, paths=self.paths(default_sink=sink))
        self.assertEqual(status.audio.value.default_sink, SINK_NAME)
        self.assertEqual(status.audio.notes, ())

    def test_missing_battery_status_still_reports_capacity_as_unknown(self):
        self.battery()
        self.write("sys/power_supply/BAT0/status", "garbled\n")
        status = provider.probe(environ={}, paths=self.paths())
        self.assertTrue(status.power.available)
        self.assertEqual(status.power.value.percent, 87)
        self.assertEqual(status.power.value.status, "unknown")


class HostStatusProviderUnavailableTests(_ProviderFixture):
    def test_absent_route_and_absent_net_directory_do_not_hide_other_domains(self):
        self.battery()
        paths = self.paths(proc_route=str(self.root / "no-route"),
                           sys_class_net=str(self.root / "no-net"))
        status = provider.probe(environ={}, paths=paths)
        self.assertUnavailable(status.network, "file-absent")
        self.assertTrue(status.audio.available)
        self.assertTrue(status.power.available)

    def test_absent_audio_cards_is_unavailable_with_a_reason(self):
        paths = self.paths(proc_asound_cards=str(self.root / "no-cards"))
        status = provider.probe(environ={}, paths=paths)
        self.assertUnavailable(status.audio, "no-audio-cards")

    def test_declared_but_absent_default_sink_is_a_note_not_a_failure(self):
        paths = self.paths(default_sink=str(self.root / "no-sink"))
        status = provider.probe(environ={}, paths=paths)
        self.assertTrue(status.audio.available)
        self.assertIsNone(status.audio.value.default_sink)
        self.assertEqual(status.audio.notes, ("no-default-sink",))

    def test_absent_power_supply_is_no_battery(self):
        paths = self.paths(sys_power_supply=str(self.root / "no-power"))
        status = provider.probe(environ={}, paths=paths)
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
        paths = provider.HostPaths(
            proc_route=str(empty / "route"),
            sys_class_net=str(empty / "net"),
            proc_asound_cards=str(empty / "cards"),
            sys_power_supply=str(empty / "power"))
        status = provider.probe(environ={}, paths=paths)
        self.assertUnavailable(status.network, "file-absent")
        self.assertUnavailable(status.audio, "no-audio-cards")
        self.assertUnavailable(status.power, "no-battery")
        self.assertUnavailable(status.session, "session-unset")
        payload = json.loads(status.to_json_bytes().decode("ascii"))
        self.assertEqual(frozenset(payload["domains"]),
                         frozenset(provider.DOMAINS))


class HostStatusProviderMalformedTests(_ProviderFixture):
    def test_malformed_route_table_is_malformed_not_disconnected(self):
        paths = self.paths(proc_route=self.write("proc/net/garbage",
                                                 b"\x00\x01garbage\n", binary=True))
        status = provider.probe(environ={}, paths=paths)
        self.assertUnavailable(status.network, "malformed-content")

    def test_truncated_route_row_is_malformed(self):
        truncated = ROUTE_HEADER + "eth0\t00000000\t0101A8C0\t0003"
        paths = self.paths(proc_route=self.write("proc/net/truncated",
                                                 truncated))
        status = provider.probe(environ={}, paths=paths)
        self.assertUnavailable(status.network, "malformed-content")

    def test_oversized_route_table_is_refused_at_the_byte_cap(self):
        paths = self.paths(proc_route=self.write("proc/net/huge",
                                                 "0 " * 6000))
        status = provider.probe(environ={}, paths=paths)
        self.assertUnavailable(status.network, "file-too-large")

    def test_battery_capacity_above_one_hundred_is_out_of_range(self):
        self.battery(capacity="150\n")
        status = provider.probe(environ={}, paths=self.paths())
        self.assertUnavailable(status.power, "out-of-range")

    def test_non_numeric_battery_capacity_is_malformed(self):
        self.battery(capacity="eighty\n")
        status = provider.probe(environ={}, paths=self.paths())
        self.assertUnavailable(status.power, "malformed-content")

    def test_a_directory_where_a_file_is_declared_is_not_read_as_a_value(self):
        directory = self.root / "cards-dir"
        directory.mkdir()
        paths = self.paths(proc_asound_cards=str(directory))
        status = provider.probe(environ={}, paths=paths)
        self.assertUnavailable(status.audio, "not-regular-file")

    def test_truncated_card_list_without_a_valid_card_is_unavailable(self):
        paths = self.paths(proc_asound_cards=self.write("proc/asound/broken",
                                                        " 0 [PCH"))
        status = provider.probe(environ={}, paths=paths)
        self.assertUnavailable(status.audio, "no-audio-cards")

    def test_non_ascii_card_bytes_are_not_echoed(self):
        paths = self.paths(proc_asound_cards=self.write(
            "proc/asound/latin1", b" 0 [PCH]: caf\xe9 card\n", binary=True))
        status = provider.probe(environ={}, paths=paths)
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
        self.assertIsNone(status.session.value.locked)
        self.assertEqual(status.session.notes,
                         ("seat-unset", "scope-unset", "no-lock-signal"))

    def test_hostile_session_value_degrades_to_a_note(self):
        status = provider.probe(
            environ={"XDG_SESSION_TYPE": "wayland\n", "XDG_CURRENT_DESKTOP":
                     "KDE"}, paths=self.paths())
        self.assertTrue(status.session.available)
        self.assertEqual(status.session.value.session_type, "")
        self.assertEqual(status.session.value.desktop, "KDE")
        self.assertEqual(status.session.notes, ("control-characters",
                                                "seat-unset", "scope-unset",
                                                "no-lock-signal"))

    def test_non_string_session_value_cannot_claim_a_session(self):
        status = provider.probe(
            environ={"XDG_SESSION_TYPE": 7}, paths=self.paths())
        self.assertUnavailable(status.session, "malformed-content")

    def test_desktop_colon_suffix_is_dropped_before_validation(self):
        status = provider.probe(
            environ={"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}, paths=self.paths())
        self.assertTrue(status.session.available)
        self.assertEqual(status.session.value.desktop, "ubuntu")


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
        self.assertEqual(first.to_json_bytes(), first.to_json_bytes())
        self.assertLessEqual(len(first.to_json_bytes()),
                             provider.MAX_JSON_BYTES)
        self.assertTrue(first.to_json_bytes().isascii())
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
        forbidden_imports = {"subprocess", "socket", "time", "datetime",
                             "random", "threading", "multiprocessing", "select",
                             "signal", "ctypes", "urllib", "http", "asyncio"}
        self.assertFalse(imported & forbidden_imports,
                         "unexpected imports: %r" % (imported & forbidden_imports))
        for forbidden in ("O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC",
                          "O_APPEND", "os.remove", "os.rename", "os.unlink",
                          "os.mkdir", "os.chmod", "subprocess", "socket."):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)

    def test_a_hostile_card_name_is_never_promoted_into_a_value(self):
        paths = self.paths(proc_asound_cards=self.write(
            "proc/asound/evil",
            ' 0 [PCH            ]: HDA-Intel - HDA Intel PCH"\n'))
        status = provider.probe(environ={}, paths=paths)
        self.assertTrue(status.audio.available)
        self.assertNotIn('"', status.audio.value.card_name)


if __name__ == "__main__":
    unittest.main()
