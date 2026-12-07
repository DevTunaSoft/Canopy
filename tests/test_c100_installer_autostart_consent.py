"""Offline unit tests for opt-in session autostart registration.

The policy cases are pure. The two round-trip cases use a throwaway directory
under the platform temp dir; no real user configuration, registry or login
session is touched.
"""
from dataclasses import FrozenInstanceError
import hashlib
import tempfile
import unittest
from pathlib import Path

from canopy_features.installer import autostart_consent as autostart

ENTRY = autostart.AutostartEntry("nemo", "/usr/bin/nemo %U")
DIGEST = "a" * 64


def observed(app_id="nemo", digest=DIGEST, enabled=True, safe=True,
             command="/usr/bin/nemo %U"):
    return autostart.ObservedEntry(app_id, command, digest, enabled, safe)


class DecideTests(unittest.TestCase):
    def test_granted_consent_writes_when_nothing_is_registered(self):
        self.assertEqual(autostart.decide(autostart.GRANTED, ENTRY),
                         autostart.WRITE)

    def test_denied_and_unset_consent_write_nothing(self):
        for consent in (autostart.DENIED, autostart.UNSET):
            self.assertEqual(autostart.decide(consent, ENTRY),
                             autostart.SKIP_NO_CONSENT)

    def test_an_exact_existing_entry_is_a_noop(self):
        self.assertEqual(
            autostart.decide(autostart.GRANTED, ENTRY, (ENTRY,)),
            autostart.NOOP)

    def test_multiple_existing_entries_are_refused(self):
        with self.assertRaises(autostart.DuplicateEntryError):
            autostart.decide(autostart.GRANTED, ENTRY, (ENTRY, ENTRY))

    def test_a_conflicting_command_is_refused(self):
        conflict = autostart.AutostartEntry("nemo", "/opt/nemo")
        with self.assertRaises(autostart.DuplicateEntryError):
            autostart.decide(autostart.GRANTED, ENTRY, (conflict,))

    def test_same_command_for_another_app_id_is_conflict(self):
        conflict = autostart.AutostartEntry("files", ENTRY.command)
        with self.assertRaises(autostart.DuplicateEntryError):
            autostart.decide(autostart.GRANTED, ENTRY, (conflict,))

    def test_unknown_consent_state_is_refused(self):
        for consent in ("maybe", None, 1):
            with self.assertRaises(autostart.ConsentError):
                autostart.decide(consent, ENTRY)

    def test_non_entry_inputs_are_refused(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.decide(autostart.GRANTED, {"app_id": "nemo"})
        with self.assertRaises(autostart.ConsentError):
            autostart.decide(autostart.GRANTED, ENTRY, ("nemo",))


class PayloadTests(unittest.TestCase):
    def test_payload_round_trips_through_the_parser(self):
        payload = autostart.desktop_payload(ENTRY)
        self.assertIsInstance(payload, bytes)
        self.assertIn(b"Hidden=false", payload)
        self.assertIn(b"X-GNOME-Autostart-enabled=true", payload)
        self.assertEqual(autostart.parse_entry(payload.decode("utf-8")), ENTRY)

    def test_parser_refuses_a_missing_exec_or_identity(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.parse_entry("[Desktop Entry]\nX-Canopy-App-Id=nemo\n")
        with self.assertRaises(autostart.ConsentError):
            autostart.parse_entry("[Desktop Entry]\nExec=/usr/bin/nemo\n")
        with self.assertRaises(autostart.ConsentError):
            autostart.parse_entry("")

    def test_entry_refuses_control_characters_and_oversized_commands(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.AutostartEntry("nemo", "/usr/bin/nemo\nrm -rf /")
        with self.assertRaises(autostart.ConsentError):
            autostart.AutostartEntry("nemo", "x" * (autostart.MAX_COMMAND_BYTES + 1))

    def test_entry_refuses_an_invalid_application_id(self):
        for app_id in ("", "../nemo", "nemo/evil", None):
            with self.assertRaises(autostart.ConsentError):
                autostart.AutostartEntry(app_id, "/usr/bin/nemo")

    def test_content_digest_is_sha256_of_bounded_bytes(self):
        payload = autostart.desktop_payload(ENTRY)
        self.assertEqual(autostart.content_digest(payload),
                         hashlib.sha256(payload).hexdigest())
        with self.assertRaises(autostart.ConsentError):
            autostart.content_digest("text")


class OwnershipTests(unittest.TestCase):
    def test_record_parses_strictly_and_supports_replacement(self):
        record = autostart.parse_ownership({"nemo": DIGEST})
        self.assertEqual(record.digest_for("nemo"), DIGEST)
        self.assertIsNone(record.digest_for("files"))
        trimmed = record.without("nemo")
        self.assertEqual(trimmed.entries, ())
        added = trimmed.with_entry("files", "b" * 64)
        self.assertEqual(added.digest_for("files"), "b" * 64)

    def test_record_refuses_unknown_shapes(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.parse_ownership(["nemo"])
        with self.assertRaises(autostart.ConsentError):
            autostart.parse_ownership({"nemo": "not-a-digest"})
        with self.assertRaises(autostart.ConsentError):
            autostart.parse_ownership({"../nemo": DIGEST})

    def test_record_is_frozen(self):
        record = autostart.OwnershipRecord()
        with self.assertRaises(FrozenInstanceError):
            record.entries = (("nemo", DIGEST),)


class StatusTests(unittest.TestCase):
    def test_owned_enabled_entry_is_registered(self):
        ownership = autostart.OwnershipRecord((("nemo", DIGEST),))
        self.assertEqual(
            autostart.assess_status("nemo", (observed(),), ownership),
            autostart.REGISTERED)

    def test_missing_digest_match_is_modified_or_unowned(self):
        ownership = autostart.OwnershipRecord((("nemo", "b" * 64),))
        self.assertEqual(
            autostart.assess_status("nemo", (observed(),), ownership),
            autostart.MODIFIED_OR_UNOWNED)
        self.assertEqual(
            autostart.assess_status("nemo", (observed(),), None),
            autostart.MODIFIED_OR_UNOWNED)

    def test_hidden_entry_is_modified_or_unowned(self):
        ownership = autostart.OwnershipRecord((("nemo", DIGEST),))
        self.assertEqual(
            autostart.assess_status("nemo", (observed(enabled=False),), ownership),
            autostart.MODIFIED_OR_UNOWNED)

    def test_duplicate_entries_are_reported(self):
        self.assertEqual(
            autostart.assess_status("nemo", (observed(), observed()), None),
            autostart.DUPLICATE)

    def test_any_unsafe_file_makes_the_directory_unsafe(self):
        ownership = autostart.OwnershipRecord((("nemo", DIGEST),))
        self.assertEqual(
            autostart.assess_status(
                "nemo", (observed(), observed("other", safe=False)), ownership),
            autostart.UNSAFE)

    def test_absent_entry_is_not_registered(self):
        self.assertEqual(
            autostart.assess_status("nemo", (), None),
            autostart.NOT_REGISTERED)

    def test_assess_status_refuses_foreign_inputs(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.assess_status("../nemo", (), None)
        with self.assertRaises(autostart.ConsentError):
            autostart.assess_status("nemo", ({"app_id": "nemo"},), None)


class RoundTripTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def test_register_status_and_unregister_round_trip(self):
        self.assertEqual(autostart.register(self.root, ENTRY, autostart.GRANTED),
                         autostart.WRITE)
        self.assertEqual(autostart.status(self.root, "nemo"),
                         autostart.REGISTERED)
        self.assertEqual(autostart.register(self.root, ENTRY, autostart.GRANTED),
                         autostart.NOOP)
        self.assertEqual(autostart.unregister(self.root, "nemo"),
                         autostart.UNREGISTERED)
        self.assertEqual(autostart.status(self.root, "nemo"),
                         autostart.NOT_REGISTERED)

    def test_denied_consent_writes_no_file(self):
        self.assertEqual(
            autostart.register(self.root, ENTRY, autostart.DENIED),
            autostart.SKIP_NO_CONSENT)
        self.assertFalse((self.root / "autostart" / "nemo.desktop").exists())

    def test_unregister_refuses_an_unowned_or_modified_file(self):
        folder = self.root / "autostart"
        folder.mkdir(parents=True)
        (folder / "nemo.desktop").write_bytes(
            autostart.desktop_payload(ENTRY))
        self.assertEqual(autostart.status(self.root, "nemo"),
                         autostart.MODIFIED_OR_UNOWNED)
        with self.assertRaises(autostart.ConsentError):
            autostart.unregister(self.root, "nemo")
        self.assertTrue((folder / "nemo.desktop").exists())

    def test_unregister_refuses_an_unknown_application(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.unregister(self.root, "nemo")


if __name__ == "__main__":
    unittest.main()
