"""Contract tests for the Python reader of the Rust v2 status document.

Every fixture is an in-memory document; no test builds or runs the Rust binary,
reads ``/sys`` or ``/proc``, or claims a live host reading. The binary-absent
path is exercised against a path that does not exist.
"""
import copy
import json
import sys
import unittest

from canopy_features.quick_controls import rust_status_adapter as adapter


def _document():
    return {
        "schema": adapter.SCHEMA,
        "domains": {
            "network": {
                "domain": "network", "state": "present", "reason": "ok",
                "connected": True, "interface": "wlan0", "signal": "route",
                "notes": [],
            },
            "audio": {
                "domain": "audio", "state": "present", "reason": "ok",
                "card_index": 0, "card_name": "PCH",
                "default_sink": "sink0", "notes": [],
            },
            "power": {
                "domain": "power", "state": "present", "reason": "ok",
                "status": "discharging", "detail": "Discharging",
                "percent": 87, "device": "BAT0", "notes": [],
            },
            "session": {
                "domain": "session", "state": "present", "reason": "ok",
                "session_type": "x11", "seat": "seat0",
                "desktop": "X-Cinnamon", "locked": False, "notes": [],
            },
        },
    }


def _wire(document):
    return json.dumps(document, separators=(",", ":")).encode("utf-8")


def _parse(document):
    return adapter.parse_document(_wire(document))


class _RejectionMixin:
    def assert_rejected(self, document, code):
        with self.assertRaises(adapter.RustStatusRejected) as raised:
            _parse(document)
        self.assertEqual(raised.exception.code, code)


class ValidDocumentTests(unittest.TestCase):
    def test_valid_document_parses_all_four_domains(self):
        parsed = _parse(_document())
        self.assertIsInstance(parsed, adapter.RustStatusDocument)
        self.assertEqual(parsed.schema, adapter.SCHEMA)
        self.assertTrue(parsed.available)
        self.assertEqual(parsed.network.interface, "wlan0")
        self.assertEqual(parsed.audio.card_name, "PCH")
        self.assertEqual(parsed.power.percent, 87)
        self.assertEqual(parsed.session.session_type, "x11")

    def test_consumer_view_has_the_shell_keys_and_labels(self):
        mapping = _parse(_document()).as_consumer_mapping()
        required = {
            "domain", "status", "status_label", "source", "observed",
            "availability", "control", "settings", "detail_kind",
            "detail_value",
        }
        for domain, view in mapping.items():
            self.assertEqual(view["domain"], domain)
            self.assertTrue(required.issubset(view))
            self.assertEqual(
                view["status_label"],
                adapter.LABELS.get(view["status"], adapter.LABELS["unknown"]))
            self.assertEqual(view["control"]["allowed"], False)
            self.assertEqual(view["settings"]["allowed"], False)
            self.assertIs(type(view["observed"]), bool)
            self.assertIn(view["availability"], ("AVAILABLE", "UNAVAILABLE"))

    def test_consumer_mapping_is_a_mapping_not_label_value_pairs(self):
        mapping = _parse(_document()).as_consumer_mapping()
        self.assertIs(type(mapping), dict)
        self.assertEqual(tuple(mapping), adapter.DOMAINS)
        self.assertNotIsInstance(mapping["network"], (list, tuple))

    def test_notes_are_preserved_on_a_present_domain(self):
        document = _document()
        document["domains"]["audio"]["notes"] = ["no-default-sink"]
        parsed = _parse(document)
        self.assertEqual(parsed.audio.notes, ("no-default-sink",))
        self.assertEqual(parsed.view("audio")["notes"], ["no-default-sink"])


class RejectionTests(_RejectionMixin, unittest.TestCase):
    def test_bad_bytes(self):
        with self.assertRaises(adapter.RustStatusRejected) as raised:
            adapter.parse_document(b"\xff\xfe")
        self.assertEqual(raised.exception.code, adapter.BAD_BYTES)

    def test_non_bytes_payload(self):
        with self.assertRaises(adapter.RustStatusRejected) as raised:
            adapter.parse_document("{}")
        self.assertEqual(raised.exception.code, adapter.BAD_BYTES)

    def test_bad_json(self):
        with self.assertRaises(adapter.RustStatusRejected) as raised:
            adapter.parse_document(b"{not json")
        self.assertEqual(raised.exception.code, adapter.BAD_JSON)

    def test_duplicate_key(self):
        with self.assertRaises(adapter.RustStatusRejected) as raised:
            adapter.parse_document(b'{"schema":"x","schema":"y"}')
        self.assertEqual(raised.exception.code, adapter.DUPLICATE_KEY)

    def test_not_an_object(self):
        with self.assertRaises(adapter.RustStatusRejected) as raised:
            adapter.parse_document(b"[]")
        self.assertEqual(raised.exception.code, adapter.NOT_AN_OBJECT)

    def test_wrong_schema(self):
        document = _document()
        document["schema"] = "canopy.quick-controls.host-status.v1"
        self.assert_rejected(document, adapter.WRONG_SCHEMA)

    def test_missing_domain(self):
        document = _document()
        del document["domains"]["power"]
        self.assert_rejected(document, adapter.MISSING_DOMAIN)

    def test_unknown_domain(self):
        document = _document()
        document["domains"]["bogus"] = {}
        self.assert_rejected(document, adapter.UNKNOWN_DOMAIN)

    def test_missing_field(self):
        document = _document()
        del document["domains"]["network"]["signal"]
        self.assert_rejected(document, adapter.MISSING_FIELD)

    def test_domain_mismatch(self):
        document = _document()
        document["domains"]["network"]["domain"] = "audio"
        self.assert_rejected(document, adapter.DOMAIN_MISMATCH)

    def test_unknown_state(self):
        document = _document()
        document["domains"]["network"]["state"] = "frozen"
        self.assert_rejected(document, adapter.UNKNOWN_STATE)

    def test_unknown_reason(self):
        document = _document()
        document["domains"]["network"]["reason"] = "mystery"
        self.assert_rejected(document, adapter.UNKNOWN_REASON)

    def test_empty_string_is_never_a_value(self):
        document = _document()
        document["domains"]["network"]["interface"] = ""
        self.assert_rejected(document, adapter.EMPTY_STRING)

    def test_empty_string_in_notes_is_rejected(self):
        document = _document()
        document["domains"]["power"]["notes"] = [""]
        self.assert_rejected(document, adapter.EMPTY_STRING)

    def test_null_state_is_a_type_error_not_a_default(self):
        document = _document()
        document["domains"]["network"]["state"] = None
        self.assert_rejected(document, adapter.WRONG_TYPE)

    def test_wrong_type(self):
        document = _document()
        document["domains"]["network"]["connected"] = "yes"
        self.assert_rejected(document, adapter.WRONG_TYPE)

    def test_invalid_non_ascii_string(self):
        document = _document()
        document["domains"]["audio"]["card_name"] = "caf\u00e9"
        self.assert_rejected(document, adapter.INVALID_STRING)

    def test_out_of_range_percent(self):
        document = _document()
        document["domains"]["power"]["percent"] = 101
        self.assert_rejected(document, adapter.OUT_OF_RANGE)

    def test_out_of_range_card_index(self):
        document = _document()
        document["domains"]["audio"]["card_index"] = 256
        self.assert_rejected(document, adapter.OUT_OF_RANGE)

    def test_unknown_signal(self):
        document = _document()
        document["domains"]["network"]["signal"] = "netlink"
        self.assert_rejected(document, adapter.UNKNOWN_SIGNAL)

    def test_unknown_power_status(self):
        document = _document()
        document["domains"]["power"]["status"] = "overheating"
        self.assert_rejected(document, adapter.UNKNOWN_POWER_STATUS)

    def test_unknown_session_type(self):
        document = _document()
        document["domains"]["session"]["session_type"] = "XWaylandZ"
        self.assert_rejected(document, adapter.UNKNOWN_SESSION_TYPE)

    def test_duplicate_note(self):
        document = _document()
        document["domains"]["power"]["notes"] = [
            "out-of-range", "out-of-range"]
        self.assert_rejected(document, adapter.DUPLICATE_NOTE)

    def test_notes_over_the_bound(self):
        document = _document()
        document["domains"]["power"]["notes"] = [
            "out-of-range", "malformed-content", "unrecognised-status",
            "no-battery", "file-too-large"]
        self.assert_rejected(document, adapter.NOTES_NOT_BOUNDED)

    def test_state_reason_pair_must_agree(self):
        document = _document()
        document["domains"]["power"]["state"] = "truncated"
        document["domains"]["power"]["reason"] = "no-battery"
        self.assert_rejected(document, adapter.STATE_REASON_MISMATCH)


class TruncationTests(unittest.TestCase):
    def test_truncated_is_not_collapsed_into_absent(self):
        truncated = _document()
        truncated["domains"]["power"].update({
            "state": "truncated", "reason": "file-too-large",
            "status": None, "detail": None, "percent": None,
            "device": None,
        })
        absent = copy.deepcopy(truncated)
        absent["domains"]["power"].update({
            "state": "absent", "reason": "no-battery"})
        first = _parse(truncated)
        second = _parse(absent)
        self.assertEqual(first.power.state, adapter.TRUNCATED)
        self.assertEqual(first.power.reason, "file-too-large")
        self.assertEqual(second.power.state, adapter.ABSENT)
        self.assertEqual(second.power.reason, "no-battery")
        self.assertNotEqual(first.power.state, second.power.state)

    def test_truncated_view_is_unobserved_but_named(self):
        document = _document()
        document["domains"]["network"].update({
            "state": "truncated", "reason": "file-too-large",
            "connected": None, "interface": None, "signal": None})
        view = _parse(document).view("network")
        self.assertFalse(view["observed"])
        self.assertEqual(view["state"], "truncated")
        self.assertEqual(view["reason"], "file-too-large")
        self.assertEqual(view["source"], "none")
        self.assertEqual(view["status"], "unknown")


class PowerTests(unittest.TestCase):
    def test_all_five_power_statuses_are_preserved(self):
        for token in adapter.POWER_STATUSES:
            document = _document()
            document["domains"]["power"]["status"] = token
            parsed = _parse(document)
            self.assertEqual(parsed.power.status, token, token)
            self.assertEqual(parsed.view("power")["power_status"], token)

    def test_power_consumer_status_uses_the_shell_vocabulary(self):
        expected = {
            "charging": "charging", "discharging": "discharging",
            "full": "full", "not-charging": "not_charging",
            "unknown": "unknown",
        }
        for token, consumer in expected.items():
            document = _document()
            document["domains"]["power"]["status"] = token
            view = _parse(document).view("power")
            self.assertEqual(view["status"], consumer, token)

    def test_full_keeps_the_raw_detail_separate(self):
        document = _document()
        document["domains"]["power"].update({
            "status": "full", "detail": "Full", "percent": 100})
        parsed = _parse(document)
        self.assertEqual(parsed.power.status, "full")
        self.assertEqual(parsed.power.detail, "Full")
        view = parsed.view("power")
        self.assertEqual(view["status"], "full")
        self.assertEqual(view["status_label"], "Fully charged")
        self.assertEqual(view["power_detail"], "Full")
        self.assertEqual(view["detail_kind"], "battery")
        self.assertEqual(view["detail_value"], 100)


class NullTests(unittest.TestCase):
    def test_null_is_accepted_and_stays_null(self):
        document = _document()
        document["domains"]["audio"]["default_sink"] = None
        document["domains"]["session"]["session_type"] = None
        parsed = _parse(document)
        self.assertIsNone(parsed.audio.default_sink)
        self.assertIsNone(parsed.session.session_type)

    def test_null_is_not_the_same_as_an_empty_string(self):
        null_document = _document()
        null_document["domains"]["session"]["seat"] = None
        self.assertIsNone(_parse(null_document).session.seat)
        empty_document = _document()
        empty_document["domains"]["session"]["seat"] = ""
        with self.assertRaises(adapter.RustStatusRejected) as raised:
            _parse(empty_document)
        self.assertEqual(raised.exception.code, adapter.EMPTY_STRING)


class SessionTests(unittest.TestCase):
    def test_type_seat_and_lock_stay_separate_fields(self):
        document = _document()
        document["domains"]["session"].update({
            "session_type": "wayland", "seat": "seat0",
            "desktop": "KDE", "locked": True})
        parsed = _parse(document)
        self.assertEqual(parsed.session.session_type, "wayland")
        self.assertEqual(parsed.session.seat, "seat0")
        self.assertIs(parsed.session.locked, True)
        view = parsed.view("session")
        self.assertEqual(view["session_type"], "wayland")
        self.assertEqual(view["seat"], "seat0")
        self.assertIs(view["locked"], True)
        self.assertEqual(view["status"], "locked")
        self.assertEqual(view["status_label"], "Locked")

    def test_an_unset_type_never_becomes_tty(self):
        document = _document()
        document["domains"]["session"].update({
            "session_type": None, "seat": None, "desktop": "KDE",
            "locked": None, "notes": ["session-unset"]})
        parsed = _parse(document)
        self.assertIsNone(parsed.session.session_type)
        self.assertNotEqual(parsed.session.session_type, "tty")
        view = parsed.view("session")
        self.assertIsNone(view["session_type"])
        self.assertEqual(view["status"], "active")
        self.assertEqual(view["notes"], ["session-unset"])

    def test_absent_session_stays_absent(self):
        document = _document()
        document["domains"]["session"].update({
            "state": "absent", "reason": "session-unset",
            "session_type": None, "seat": None, "desktop": None,
            "locked": None})
        parsed = _parse(document)
        self.assertEqual(parsed.session.state, "absent")
        self.assertFalse(parsed.view("session")["observed"])
        self.assertEqual(parsed.view("session")["state"], "absent")


class BinaryTests(unittest.TestCase):
    def test_binary_absent_reports_a_named_code(self):
        result = adapter.load_status(
            binary="C:/definitely/missing/canopy-status")
        self.assertIsInstance(result, adapter.StatusUnavailable)
        self.assertEqual(result.code, adapter.BINARY_ABSENT)
        self.assertFalse(result.available)

    def test_binary_absent_never_fabricates_a_status(self):
        result = adapter.load_status(binary="C:/definitely/missing/x")
        self.assertFalse(hasattr(result, "view"))
        self.assertFalse(hasattr(result, "as_consumer_mapping"))
        self.assertFalse(hasattr(result, "network"))

    def test_runner_output_is_parsed(self):
        result = adapter.load_status(
            binary=sys.executable,
            runner=lambda argv, timeout: _wire(_document()))
        self.assertIsInstance(result, adapter.RustStatusDocument)
        self.assertEqual(result.session.seat, "seat0")

    def test_a_rejected_document_is_unavailable_with_the_rejection_code(self):
        document = _document()
        document["schema"] = "v1"
        result = adapter.load_status(
            binary=sys.executable,
            runner=lambda argv, timeout: _wire(document))
        self.assertIsInstance(result, adapter.StatusUnavailable)
        self.assertEqual(result.code, adapter.WRONG_SCHEMA)

    def test_oversized_output_is_unavailable(self):
        result = adapter.load_status(
            binary=sys.executable,
            runner=lambda argv, timeout: b"x" * 10,
            max_output_bytes=4)
        self.assertEqual(result.code, adapter.OUTPUT_TOO_LARGE)


if __name__ == "__main__":
    unittest.main()
