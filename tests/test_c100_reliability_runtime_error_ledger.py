"""Offline unit tests for the bounded fault-record ledger.

No Qt process, stderr pipe or file is involved: records are built from declared
values and the ledger is a tuple, so every case is a pure replay.
"""
import unittest

from canopy_features.reliability import runtime_error_ledger as ledger

STDERR = (
    b"qt.qpa.xcb: loaded\n"
    b"file:///Main.qml:42:5: Unable to assign [undefined] to int\n"
    b"file:///Main.qml:51:9: ReferenceError: canopyModel is not defined\n"
    b"QStandardPaths: XDG_RUNTIME_DIR not set\n"
)


def fault(sequence=1, severity="error", context=None):
    return ledger.new_fault(
        sequence, "classic-qt", "qml.diagnostic", "Authorization: Bearer abc123",
        severity, context)


class RecordTests(unittest.TestCase):
    def test_new_record_is_frozen_and_redacts_its_message(self):
        record = fault()
        self.assertEqual(record.message, "Authorization: Bearer [REDACTED]")
        self.assertNotIn("abc123", record.message)
        self.assertEqual(record.schema_version, ledger.SCHEMA_VERSION)
        with self.assertRaises(Exception):
            record.message = "edited"

    def test_context_is_sorted_and_scalar_only(self):
        record = fault(context={"zone": "b", "attempt": 2, "ok": False})
        self.assertEqual(tuple(name for name, _ in record.context),
                         ("attempt", "ok", "zone"))
        self.assertEqual(record.fields["attempt"], 2)

    def test_context_strings_are_redacted_and_bounded(self):
        record = fault(context={"detail": "token=abc " + "x" * 400})
        value = record.fields["detail"]
        self.assertIn("[REDACTED]", value)
        self.assertTrue(value.endswith(ledger.ELLIPSIS))

    def test_export_is_a_plain_snapshot(self):
        record = fault(context={"attempt": 1})
        exported = record.to_dict()
        self.assertEqual(exported["severity"], "error")
        self.assertEqual(exported["context"], {"attempt": 1})
        exported["context"]["attempt"] = 9
        self.assertEqual(record.fields["attempt"], 1)


class LedgerTests(unittest.TestCase):
    def test_appending_returns_a_new_tuple_and_keeps_order(self):
        first = ledger.record_fault((), 1, "classic", "startup", "started")
        second = ledger.record_fault(first, 2, "classic", "startup", "ready")
        self.assertEqual(len(first), 1)
        self.assertEqual([record.sequence for record in second], [1, 2])
        self.assertEqual(
            ledger.snapshot(second)[1]["message"], "ready")

    def test_capacity_drops_the_oldest_record(self):
        current = ()
        for sequence in range(1, 5):
            current = ledger.record_fault(
                current, sequence, "classic", "tick", "message", capacity=2)
        self.assertEqual([record.sequence for record in current], [3, 4])

    def test_diagnostics_become_critical_records_with_owned_sequences(self):
        current, added = ledger.record_diagnostics((), STDERR, 5)
        self.assertEqual(len(added), 2)
        self.assertEqual([record.sequence for record in added], [5, 6])
        self.assertTrue(all(record.severity == "critical" for record in added))
        self.assertEqual(current, added)
        self.assertIn("ReferenceError", added[1].message)


class RefusalTests(unittest.TestCase):
    def test_bad_severity_and_forbidden_context_names_are_refused(self):
        with self.assertRaises(ledger.FaultRecordError):
            fault(severity="fatal")
        for name in ("password", "api_key", "__proto__"):
            with self.assertRaises(ledger.FaultRecordError):
                fault(context={name: "x"})

    def test_nested_unbounded_or_oversized_context_is_refused(self):
        with self.assertRaises(ledger.FaultRecordError):
            fault(context={"nested": {"a": 1}})
        with self.assertRaises(ledger.FaultRecordError):
            fault(context={"huge": 10 ** 13})
        with self.assertRaises(ledger.FaultRecordError):
            fault(context={"nan": float("nan")})
        with self.assertRaises(ledger.FaultRecordError):
            fault(context={"f%d" % index: 1 for index in range(
                ledger.MAX_CONTEXT_FIELDS + 1)})

    def test_sequence_must_increase_and_stay_positive(self):
        current = ledger.record_fault((), 2, "classic", "tick", "m")
        with self.assertRaises(ledger.FaultRecordError):
            ledger.record_fault(current, 2, "classic", "tick", "m")
        with self.assertRaises(ledger.FaultRecordError):
            ledger.new_fault(0, "classic", "tick", "m")

    def test_non_bytes_or_oversized_stderr_is_refused(self):
        with self.assertRaises(ledger.FaultRecordError):
            ledger.qml_diagnostics("ReferenceError: x")
        with self.assertRaises(ledger.FaultRecordError):
            ledger.qml_diagnostics(b"x" * (ledger.MAX_STDERR_BYTES + 1))

    def test_ledger_and_capacity_inputs_are_checked(self):
        with self.assertRaises(ledger.FaultRecordError):
            ledger.append_fault((), fault(2), capacity=0)
        with self.assertRaises(ledger.FaultRecordError):
            ledger.append_fault(("not a record",), fault(2))
        with self.assertRaises(ledger.FaultRecordError):
            ledger.append_fault((), "not a record")


if __name__ == "__main__":
    unittest.main()
