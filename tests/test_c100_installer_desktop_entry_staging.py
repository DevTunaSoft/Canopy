"""Offline unit tests for desktop-entry staging bytes and ownership records.

No staging directory is created: the entry and record are byte values, and the
cases assert their exact shape, escaping refusals and verification outcome.
"""
import json
import unittest

from canopy_features.installer import desktop_entry_staging as staging

ARGS = ["/usr/bin/canopy-classic", "--preview"]


class EntryTests(unittest.TestCase):
    def test_entry_has_the_required_fields_and_quoted_exec(self):
        payload = staging.build_entry("Canopy Classic", ARGS)
        text = payload.decode("utf-8")
        self.assertTrue(text.startswith("[Desktop Entry]\nType=Application\n"))
        self.assertIn('Exec="/usr/bin/canopy-classic" "--preview"\n', text)
        self.assertIn("Terminal=false\n", text)
        self.assertTrue(text.endswith("Categories=Utility;\n"))

    def test_comment_and_icon_are_optional_and_ordered(self):
        payload = staging.build_entry(
            "Canopy", ARGS, comment="Preview only", icon="computer")
        lines = payload.decode("utf-8").splitlines()
        self.assertIn("Comment=Preview only", lines)
        self.assertIn("Icon=computer", lines)
        self.assertLess(lines.index("Comment=Preview only"), lines.index("Exec=" + '"' + ARGS[0] + '" "' + ARGS[1] + '"'))
        plain = staging.build_entry("Canopy", ARGS).decode("utf-8")
        self.assertNotIn("Comment=", plain)
        self.assertNotIn("Icon=", plain)

    def test_each_argument_is_quoted_individually(self):
        self.assertEqual(staging.quote_argument("a b"), '"a b"')
        payload = staging.build_entry("X", ["/bin/sh", "-c", "echo hi"])
        self.assertIn('"/bin/sh" "-c" "echo hi"', payload.decode("utf-8"))


class RecordTests(unittest.TestCase):
    def test_record_round_trips_and_pins_the_payload(self):
        payload = staging.build_entry("Canopy", ARGS)
        record = staging.make_record(payload)
        self.assertEqual(record.entry, staging.DEFAULT_ENTRY)
        decoded = staging.OwnershipRecord.decode(record.encode())
        self.assertEqual(decoded, record)
        self.assertEqual(json.loads(record.encode())["schema"], staging.SCHEMA)

    def test_untouched_pair_is_owned(self):
        payload = staging.build_entry("Canopy", ARGS)
        record = staging.make_record(payload).encode()
        self.assertEqual(staging.verify_staged(payload, record), staging.OWNED)

    def test_absent_pair_is_not_staged_and_a_lone_file_is_unmanaged(self):
        self.assertEqual(
            staging.verify_staged(None, None), staging.NOT_STAGED)
        payload = staging.build_entry("Canopy", ARGS)
        self.assertEqual(
            staging.verify_staged(payload, None), staging.MODIFIED_OR_UNMANAGED)
        self.assertEqual(
            staging.verify_staged(None, staging.make_record(payload).encode()),
            staging.MODIFIED_OR_UNMANAGED,
        )

    def test_changed_payload_or_foreign_record_is_unmanaged(self):
        payload = staging.build_entry("Canopy", ARGS)
        record = staging.make_record(payload).encode()
        edited = staging.build_entry("Canopy", ARGS + ["--extra"])
        self.assertEqual(
            staging.verify_staged(edited, record), staging.MODIFIED_OR_UNMANAGED)
        other = staging.OwnershipRecord("other.desktop", staging.payload_sha256(payload))
        self.assertEqual(
            staging.verify_staged(payload, other.encode()),
            staging.MODIFIED_OR_UNMANAGED,
        )


class RefusalTests(unittest.TestCase):
    def test_exec_arguments_that_would_need_escaping_are_refused(self):
        for argument in ("", 'a"b', "a\\b", "a$b", "a`b", "50%", "a\nb", 7):
            with self.assertRaises(staging.StagingError):
                staging.quote_argument(argument)

    def test_bad_entry_fields_and_empty_argv_are_refused(self):
        with self.assertRaises(staging.StagingError):
            staging.build_entry("Bad=Name", ARGS)
        with self.assertRaises(staging.StagingError):
            staging.build_entry("Canopy", [])
        with self.assertRaises(staging.StagingError):
            staging.build_entry("Canopy", ARGS, comment="line\nbreak")
        with self.assertRaises(staging.StagingError):
            staging.build_entry("Canopy", ARGS * 64)

    def test_malformed_records_are_refused(self):
        with self.assertRaises(staging.StagingError):
            staging.OwnershipRecord.decode(b"")
        with self.assertRaises(staging.StagingError):
            staging.OwnershipRecord.decode(b"{}")
        with self.assertRaises(staging.StagingError):
            staging.OwnershipRecord.decode(b'{"schema": 1, "entry": "a.desktop"}')
        with self.assertRaises(staging.StagingError):
            staging.OwnershipRecord("../../etc/passwd", "a" * 64)

    def test_payload_bounds_and_filename_rules_are_enforced(self):
        with self.assertRaises(staging.StagingError):
            staging.payload_sha256("not bytes")
        with self.assertRaises(staging.StagingError):
            staging.payload_sha256(b"")
        with self.assertRaises(staging.StagingError):
            staging.make_record(b"x" * (staging.MAX_PAYLOAD_BYTES + 1))
        with self.assertRaises(staging.StagingError):
            staging.make_record(b"payload", "../evil.desktop")


if __name__ == "__main__":
    unittest.main()
