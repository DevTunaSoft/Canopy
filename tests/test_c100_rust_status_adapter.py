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
from tests.subtest_tables_support import assert_rows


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
        assert_rows(self, (
            ('parsed.network.interface', self.assertEqual, lambda: parsed.network.interface, lambda: 'wlan0'),
            ('parsed.audio.card_name', self.assertEqual, lambda: parsed.audio.card_name, lambda: 'PCH'),
            ('parsed.power.percent', self.assertEqual, lambda: parsed.power.percent, lambda: 87),
            ('parsed.session.session_type', self.assertEqual, lambda: parsed.session.session_type, lambda: 'x11'),
        ))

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


# Non-document payloads: (case, payload, expected code).  One case per
# contract, named exactly as the test method it replaced.
REJECTED_PAYLOADS = (
    ("bad_bytes", b"\xff\xfe", adapter.BAD_BYTES),
    ("non_bytes_payload", "{}", adapter.BAD_BYTES),
    ("bad_json", b"{not json", adapter.BAD_JSON),
    ("duplicate_key", b'{"schema":"x","schema":"y"}', adapter.DUPLICATE_KEY),
    ("not_an_object", b"[]", adapter.NOT_AN_OBJECT),
)

DELETE = object()

# One mutation per contract: (case, path, value, expected code).  DELETE
# removes the last key instead of setting it.
REJECTED_MUTATIONS = (
    ("wrong_schema", ("schema",),
     "canopy.quick-controls.host-status.v1", adapter.WRONG_SCHEMA),
    ("missing_domain", ("domains", "power"), DELETE, adapter.MISSING_DOMAIN),
    ("unknown_domain", ("domains", "bogus"), {}, adapter.UNKNOWN_DOMAIN),
    ("missing_field", ("domains", "network", "signal"), DELETE,
     adapter.MISSING_FIELD),
    ("domain_mismatch", ("domains", "network", "domain"), "audio",
     adapter.DOMAIN_MISMATCH),
    ("unknown_state", ("domains", "network", "state"), "frozen",
     adapter.UNKNOWN_STATE),
    ("unknown_reason", ("domains", "network", "reason"), "mystery",
     adapter.UNKNOWN_REASON),
    ("empty_string_is_never_a_value", ("domains", "network", "interface"), "",
     adapter.EMPTY_STRING),
    ("empty_string_in_notes_is_rejected", ("domains", "power", "notes"), [""],
     adapter.EMPTY_STRING),
    ("null_state_is_a_type_error_not_a_default",
     ("domains", "network", "state"), None, adapter.WRONG_TYPE),
    ("wrong_type", ("domains", "network", "connected"), "yes",
     adapter.WRONG_TYPE),
    ("invalid_non_ascii_string", ("domains", "audio", "card_name"), "caf\u00e9",
     adapter.INVALID_STRING),
    ("out_of_range_percent", ("domains", "power", "percent"), 101,
     adapter.OUT_OF_RANGE),
    ("out_of_range_card_index", ("domains", "audio", "card_index"), 256,
     adapter.OUT_OF_RANGE),
    ("unknown_signal", ("domains", "network", "signal"), "netlink",
     adapter.UNKNOWN_SIGNAL),
    ("unknown_power_status", ("domains", "power", "status"), "overheating",
     adapter.UNKNOWN_POWER_STATUS),
    ("unknown_session_type", ("domains", "session", "session_type"),
     "XWaylandZ", adapter.UNKNOWN_SESSION_TYPE),
    ("duplicate_note", ("domains", "power", "notes"),
     ["out-of-range", "out-of-range"], adapter.DUPLICATE_NOTE),
    ("notes_over_the_bound", ("domains", "power", "notes"),
     ["out-of-range", "malformed-content", "unrecognised-status",
      "no-battery", "file-too-large"], adapter.NOTES_NOT_BOUNDED),
)


class RejectionTests(_RejectionMixin, unittest.TestCase):
    """Every rejection carries its own code; each case is a named subTest."""

    def test_non_document_payloads_are_rejected_by_code(self):
        for case, payload, code in REJECTED_PAYLOADS:
            with self.subTest(case=case):
                with self.assertRaises(adapter.RustStatusRejected) as raised:
                    adapter.parse_document(payload)  # type: ignore[arg-type]
                self.assertEqual(raised.exception.code, code)

    def test_document_mutations_are_rejected_by_code(self):
        for case, path, value, code in REJECTED_MUTATIONS:
            with self.subTest(case=case):
                document = _document()
                target = document
                for key in path[:-1]:
                    target = target[key]
                if value is DELETE:
                    del target[path[-1]]
                else:
                    target[path[-1]] = value
                self.assert_rejected(document, code)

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
        assert_rows(self, (
            ('first.power.state', self.assertEqual, lambda: first.power.state, lambda: adapter.TRUNCATED),
            ('first.power.reason', self.assertEqual, lambda: first.power.reason, lambda: 'file-too-large'),
            ('second.power.state', self.assertEqual, lambda: second.power.state, lambda: adapter.ABSENT),
            ('second.power.reason', self.assertEqual, lambda: second.power.reason, lambda: 'no-battery'),
            ('first.power.state', self.assertNotEqual, lambda: first.power.state, lambda: second.power.state),
        ))

    def test_truncated_view_is_unobserved_but_named(self):
        document = _document()
        document["domains"]["network"].update({
            "state": "truncated", "reason": "file-too-large",
            "connected": None, "interface": None, "signal": None})
        view = _parse(document).view("network")
        self.assertFalse(view["observed"])
        assert_rows(self, (
            ("view['state']", self.assertEqual, lambda: view['state'], lambda: 'truncated'),
            ("view['reason']", self.assertEqual, lambda: view['reason'], lambda: 'file-too-large'),
            ("view['source']", self.assertEqual, lambda: view['source'], lambda: 'none'),
            ("view['status']", self.assertEqual, lambda: view['status'], lambda: 'unknown'),
        ))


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
        assert_rows(self, (
            ("view['status']", self.assertEqual, lambda: view['status'], lambda: 'full'),
            ("view['status_label']", self.assertEqual, lambda: view['status_label'], lambda: 'Fully charged'),
            ("view['power_detail']", self.assertEqual, lambda: view['power_detail'], lambda: 'Full'),
            ("view['detail_kind']", self.assertEqual, lambda: view['detail_kind'], lambda: 'battery'),
            ("view['detail_value']", self.assertEqual, lambda: view['detail_value'], lambda: 100),
        ))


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
        assert_rows(self, (
            ("view['session_type']", self.assertEqual, lambda: view['session_type'], lambda: 'wayland'),
            ("view['seat']", self.assertEqual, lambda: view['seat'], lambda: 'seat0'),
            ("view['locked']", self.assertIs, lambda: view['locked'], lambda: True),
            ("view['status']", self.assertEqual, lambda: view['status'], lambda: 'locked'),
            ("view['status_label']", self.assertEqual, lambda: view['status_label'], lambda: 'Locked'),
        ))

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
