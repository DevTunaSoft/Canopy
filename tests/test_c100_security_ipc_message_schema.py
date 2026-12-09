"""Offline unit tests for the trusted Shell Host IPC envelope schema.

No socket, bus or dispatch is involved: each case validates one declared
envelope and asserts the frozen canonical form or the refusal.
"""
import unittest

from canopy_features.security import ipc_message_schema as ipc

TOPIC = "session.state.changed"


def envelope(**overrides):
    message = {
        "version": ipc.SCHEMA_VERSION,
        "topic": TOPIC,
        "sequence": 7,
        "payload": {"state": "ready", "count": 2},
        "targets": ["dock", "launcher"],
    }
    message.update(overrides)
    return message


class ValidationTests(unittest.TestCase):
    def test_valid_envelope_becomes_an_immutable_message(self):
        message = ipc.validate_message(envelope())
        self.assertEqual(message.version, ipc.SCHEMA_VERSION)
        self.assertEqual(message.topic, TOPIC)
        self.assertEqual(message.sequence, 7)
        self.assertEqual(message.payload, {"state": "ready", "count": 2})
        self.assertEqual(message.targets, ("dock", "launcher"))

    def test_payload_view_is_read_only_and_does_not_alias_the_input(self):
        raw = envelope()
        message = ipc.validate_message(raw)
        with self.assertRaises(TypeError):
            message.payload["state"] = "failed"
        raw["payload"]["state"] = "failed"
        self.assertEqual(message.payload["state"], "ready")

    def test_targets_are_optional_and_sorted(self):
        without = ipc.validate_message({
            "version": ipc.SCHEMA_VERSION,
            "topic": TOPIC,
            "sequence": 7,
            "payload": {"state": "ready"},
        })
        self.assertEqual(without.targets, ())
        unordered = ipc.validate_message(envelope(targets=("launcher", "dock")))
        self.assertEqual(unordered.targets, ("dock", "launcher"))

    def test_export_is_a_plain_copy(self):
        message = ipc.validate_message(envelope())
        exported = message.as_mapping()
        self.assertEqual(exported["payload"], {"state": "ready", "count": 2})
        exported["payload"]["state"] = "changed"
        self.assertEqual(message.payload["state"], "ready")


class RefusalTests(unittest.TestCase):
    def test_unknown_or_missing_envelope_keys_are_refused(self):
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message(envelope(extra=True))
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message({"version": ipc.SCHEMA_VERSION, "topic": TOPIC})
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message("envelope")

    def test_version_topic_and_sequence_are_strict(self):
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message(envelope(version=ipc.SCHEMA_VERSION + 1))
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message(envelope(version=True))
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message(envelope(topic="shell.everything"))
        for sequence in (-1, True, ipc.MAX_SEQUENCE + 1, "7"):
            with self.assertRaises(ipc.IpcSchemaError):
                ipc.validate_message(envelope(sequence=sequence))

    def test_credential_bearing_payload_fields_are_refused(self):
        for name in ("password", "api_key", "access_token", "private_key"):
            with self.assertRaises(ipc.IpcSchemaError):
                ipc.validate_message(envelope(payload={name: "x"}))

    def test_nested_or_oversized_payloads_are_refused(self):
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message(envelope(payload={"nested": {"a": 1}}))
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message(envelope(payload={"big": "x" * (ipc.MAX_VALUE_BYTES + 1)}))
        too_many = {"field%d" % index: 1 for index in range(ipc.MAX_PAYLOAD_FIELDS + 1)}
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.validate_message(envelope(payload=too_many))

    def test_bad_targets_are_refused(self):
        for targets in (["Dock"], ["dock", "dock"], "dock",
                        ["dock"] * (ipc.MAX_TARGETS + 1)):
            with self.assertRaises(ipc.IpcSchemaError):
                ipc.validate_message(envelope(targets=targets))

    def test_a_message_cannot_be_constructed_with_an_unvalidated_field(self):
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.IpcMessage(ipc.SCHEMA_VERSION, TOPIC, 1, (("a", {"b": 1}),))
        with self.assertRaises(ipc.IpcSchemaError):
            ipc.IpcMessage(ipc.SCHEMA_VERSION, TOPIC, 1, (("password", "x"),))


if __name__ == "__main__":
    unittest.main()
