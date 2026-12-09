"""Byte-judged autostart gate: the size metadata never decides a file's fate.

Regression coverage for the defect ranked third in #1037: a healthy
``.desktop`` entry whose reported ``st_size`` overstates its content was
recorded ``safe=False`` with a zero digest, so ownership reconciliation saw a
file the user actually has as unmanaged.

Contract proved here:

* an entry is judged by the bytes read under a fixed bound, never by
  ``st_size``;
* content that was really read is hashed, so the digest describes the file;
* a file whose bytes cannot be read is ``unreadable`` with a reason and no
  digest -- a zero digest claims content nobody saw;
* ``unreadable`` is adopted with caution and reported, ``unsafe`` is refused;
* the on-disk ownership record format is unchanged, so old records parse.

Every case uses a throwaway directory; no real user configuration is touched.
"""
import hashlib
import json
import os
import stat
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from canopy_features.installer import autostart_consent as autostart

ENTRY = autostart.AutostartEntry("nemo", "/usr/bin/nemo %U")


def open_root(testcase):
    directory = tempfile.TemporaryDirectory()
    testcase.addCleanup(directory.cleanup)
    return Path(directory.name)


def folder_for(root):
    folder = root / "autostart"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def write_entry(root, name, data):
    path = folder_for(root) / name
    path.write_bytes(data)
    return path


def entry_bytes(app_id="nemo", command="/usr/bin/nemo %U"):
    return autostart.desktop_payload(autostart.AutostartEntry(app_id, command))


def lying_size(size):
    """Patch ``Path.stat`` so ``*.desktop`` files report an overstated size."""
    real_stat = Path.stat

    def inflated(self, *, follow_symlinks=True):
        if self.name.endswith(".desktop") or self.name == ".canopy-ownership.json":
            return SimpleNamespace(st_mode=stat.S_IFREG, st_size=size)
        return real_stat(self, follow_symlinks=follow_symlinks)

    return mock.patch.object(Path, "stat", new=inflated)


def denying_read(blocked_name, error=None):
    """Patch ``Path.open`` so one entry raises when it is read."""
    real_open = Path.open
    failure = error or PermissionError(13, "Permission denied")

    def denied(self, *args, **kwargs):
        if self.name == blocked_name:
            raise failure
        return real_open(self, *args, **kwargs)

    return mock.patch.object(Path, "open", new=denied)


class ByteJudgedReadTests(unittest.TestCase):
    def test_overstated_size_with_valid_content_is_adopted(self):
        root = open_root(self)
        raw = entry_bytes()
        write_entry(root, "nemo.desktop", raw)

        with lying_size(autostart.MAX_FILE_BYTES * 8):
            observed = autostart.observe(root)

        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0].state, autostart.FILE_OK)
        self.assertEqual(observed[0].digest, hashlib.sha256(raw).hexdigest())
        self.assertTrue(observed[0].safe)

    def test_overstated_size_is_not_reported_as_unsafe(self):
        # The #1037 symptom: a healthy but "too large" entry must not turn the
        # directory UNSAFE and poison every other application.
        root = open_root(self)
        write_entry(root, "nemo.desktop", entry_bytes())

        with lying_size(autostart.MAX_FILE_BYTES * 8):
            self.assertEqual(autostart.status(root, "nemo"),
                             autostart.MODIFIED_OR_UNOWNED)
            self.assertNotEqual(autostart.status(root, "nemo"),
                                autostart.UNSAFE)

    def test_overstated_size_entry_reconciles_as_owned(self):
        root = open_root(self)
        raw = entry_bytes()
        write_entry(root, "nemo.desktop", raw)
        folder_for(root).joinpath(".canopy-ownership.json").write_text(
            json.dumps({"nemo": hashlib.sha256(raw).hexdigest()}),
            encoding="utf-8")

        with lying_size(autostart.MAX_FILE_BYTES * 4):
            self.assertEqual(autostart.status(root, "nemo"),
                             autostart.REGISTERED)

    def test_entry_of_exactly_the_byte_bound_is_accepted(self):
        header = entry_bytes()
        padding = b"#" * (autostart.MAX_FILE_BYTES - len(header))
        root = open_root(self)
        raw = write_entry(root, "nemo.desktop", header + padding).read_bytes()
        self.assertEqual(len(raw), autostart.MAX_FILE_BYTES)

        observed = autostart.observe(root)

        self.assertEqual(observed[0].state, autostart.FILE_OK)
        self.assertEqual(observed[0].digest, hashlib.sha256(raw).hexdigest())

    def test_genuinely_oversized_entry_is_refused(self):
        root = open_root(self)
        raw = write_entry(
            root, "nemo.desktop",
            entry_bytes() + b"#" * autostart.MAX_FILE_BYTES).read_bytes()
        self.assertGreater(len(raw), autostart.MAX_FILE_BYTES)

        observed = autostart.observe(root)

        self.assertEqual(observed[0].state, autostart.FILE_UNSAFE)
        reason = observed[0].reason
        self.assertIsInstance(reason, str)
        self.assertIn("exceeds", reason)
        self.assertFalse(observed[0].complete)
        self.assertEqual(observed[0].digest,
                         hashlib.sha256(raw[:autostart.MAX_FILE_BYTES]).hexdigest())
        self.assertNotEqual(observed[0].digest, hashlib.sha256(raw).hexdigest())
        self.assertEqual(autostart.status(root, "nemo"), autostart.UNSAFE)

    def test_genuinely_oversized_entry_blocks_registration(self):
        root = open_root(self)
        write_entry(root, "other.desktop",
                    b"x" * (autostart.MAX_FILE_BYTES + 1))

        with self.assertRaises(autostart.ConsentError):
            autostart.register(root, ENTRY, autostart.GRANTED)
        self.assertFalse(
            (root / "autostart" / ".canopy-ownership.json").exists())
        self.assertFalse((root / "autostart" / "nemo.desktop").exists())

    def test_empty_entry_is_refused_as_invalid(self):
        root = open_root(self)
        write_entry(root, "empty.desktop", b"")

        observed = autostart.observe(root)

        self.assertEqual(observed[0].state, autostart.FILE_UNSAFE)
        reason = observed[0].reason
        self.assertIsInstance(reason, str)
        self.assertIn("non-empty", reason)

    def test_undecodable_content_is_refused_after_it_was_read(self):
        root = open_root(self)
        write_entry(root, "broken.desktop", b"[Desktop Entry]\nExec=\xff\n")

        observed = autostart.observe(root)

        self.assertEqual(observed[0].state, autostart.FILE_UNSAFE)
        reason = observed[0].reason
        self.assertIsInstance(reason, str)
        self.assertIn("UnicodeDecodeError", reason)

    def test_directory_named_desktop_is_unsafe_not_unreadable(self):
        root = open_root(self)
        (folder_for(root) / "trap.desktop").mkdir()

        observed = autostart.observe(root)

        self.assertEqual(observed[0].state, autostart.FILE_UNSAFE)
        self.assertEqual(observed[0].reason, "not a regular file")

    def test_digest_tracks_the_real_bytes_not_a_refusal(self):
        root = open_root(self)
        path = write_entry(root, "nemo.desktop", entry_bytes())
        first = autostart.observe(root)[0]
        path.write_bytes(entry_bytes() + b"# edited\n")
        second = autostart.observe(root)[0]

        self.assertNotEqual(first.digest, second.digest)
        self.assertEqual(second.digest, hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(autostart.status(root, "nemo"),
                         autostart.MODIFIED_OR_UNOWNED)


class UnreadableTests(unittest.TestCase):
    def test_unreadable_records_state_and_reason(self):
        root = open_root(self)
        write_entry(root, "blocked.desktop", entry_bytes())

        with denying_read("blocked.desktop"):
            observed = autostart.observe(root)

        self.assertEqual(observed[0].state, autostart.FILE_UNREADABLE)
        self.assertIsNone(observed[0].digest)
        reason = observed[0].reason
        self.assertIsInstance(reason, str)
        self.assertIn("PermissionError", reason)
        self.assertFalse(observed[0].safe)

    def test_unreadable_never_records_a_zero_digest(self):
        root = open_root(self)
        write_entry(root, "blocked.desktop", entry_bytes())

        with denying_read("blocked.desktop"):
            observed = autostart.observe(root)

        self.assertIsNone(observed[0].digest)
        self.assertNotIn("0" * 64, [item.digest for item in observed])

    def test_unreadable_status_is_distinct_from_unsafe(self):
        unreadable_root = open_root(self)
        write_entry(unreadable_root, "blocked.desktop", entry_bytes())
        unsafe_root = open_root(self)
        write_entry(unsafe_root, "big.desktop", b"x" * (autostart.MAX_FILE_BYTES + 1))

        with denying_read("blocked.desktop"):
            self.assertEqual(autostart.status(unreadable_root, "blocked"),
                             autostart.UNREADABLE)
        self.assertEqual(autostart.status(unsafe_root, "big"),
                         autostart.UNSAFE)
        self.assertNotEqual(autostart.UNREADABLE, autostart.UNSAFE)

    def test_unreadable_entry_does_not_block_another_application(self):
        root = open_root(self)
        blocked = write_entry(root, "other.desktop", entry_bytes("other"))
        original = blocked.read_bytes()

        with denying_read("other.desktop"):
            action = autostart.register(root, ENTRY, autostart.GRANTED)

        self.assertEqual(action, autostart.WRITE)
        self.assertTrue((root / "autostart" / "nemo.desktop").exists())
        manifest = json.loads(
            (root / "autostart" / ".canopy-ownership.json").read_text("utf-8"))
        self.assertEqual(list(manifest), ["nemo"])
        self.assertEqual(blocked.read_bytes(), original)

    def test_unreadable_target_path_is_not_overwritten(self):
        root = open_root(self)
        blocked = write_entry(root, "nemo.desktop", entry_bytes())
        original = blocked.read_bytes()

        with denying_read("nemo.desktop"):
            with self.assertRaises(autostart.ConsentError):
                autostart.register(root, ENTRY, autostart.GRANTED)

        self.assertEqual(blocked.read_bytes(), original)
        self.assertFalse(
            (root / "autostart" / ".canopy-ownership.json").exists())

    def test_unreadable_entry_is_never_claimed_as_owned(self):
        root = open_root(self)
        blocked = write_entry(root, "other.desktop", entry_bytes("other"))

        with denying_read("other.desktop"):
            autostart.register(root, ENTRY, autostart.GRANTED)
            self.assertEqual(autostart.status(root, "other"),
                             autostart.UNREADABLE)
            with self.assertRaises(autostart.ConsentError):
                autostart.unregister(root, "other")

        self.assertTrue(blocked.exists())
        self.assertEqual(autostart.status(root, "nemo"), autostart.REGISTERED)

    def test_reason_is_one_bounded_control_free_sentence(self):
        root = open_root(self)
        write_entry(root, "blocked.desktop", entry_bytes())
        failure = OSError("line one\nline two\t" + "x" * 400)

        with denying_read("blocked.desktop", failure):
            reason = autostart.observe(root)[0].reason

        self.assertIsInstance(reason, str)
        self.assertNotIn("\n", reason)
        self.assertNotIn("\t", reason)
        self.assertLessEqual(len(reason), autostart.MAX_REASON_CHARS)
        self.assertTrue(reason.startswith("OSError:"))

    def test_unreadable_elsewhere_does_not_change_a_healthy_status(self):
        root = open_root(self)
        raw = entry_bytes()
        write_entry(root, "nemo.desktop", raw)
        write_entry(root, "blocked.desktop", entry_bytes("blocked"))
        folder_for(root).joinpath(".canopy-ownership.json").write_text(
            json.dumps({"nemo": hashlib.sha256(raw).hexdigest()}),
            encoding="utf-8")

        with denying_read("blocked.desktop"):
            self.assertEqual(autostart.status(root, "nemo"),
                             autostart.REGISTERED)
            self.assertEqual(autostart.status(root, "blocked"),
                             autostart.UNREADABLE)


class ReconciliationDispositionTests(unittest.TestCase):
    def test_unsafe_anywhere_still_refuses_the_directory(self):
        unreadable = autostart.ObservedEntry.unreadable("blocked", "denied")
        unsafe = autostart.ObservedEntry.unsafe("trap", "symbolic link")

        self.assertEqual(
            autostart.assess_status(
                "blocked", (unreadable, unsafe), None),
            autostart.UNSAFE)

    def test_unreadable_is_reported_while_unsafe_is_refused(self):
        unreadable = autostart.ObservedEntry.unreadable("blocked", "denied")
        unsafe = autostart.ObservedEntry.unsafe("trap", "symbolic link")

        self.assertEqual(
            autostart.assess_status("blocked", (unreadable,), None),
            autostart.UNREADABLE)
        self.assertEqual(
            autostart.assess_status("blocked", (unsafe,), None),
            autostart.UNSAFE)

    def test_unreadable_and_unsafe_both_remove_nothing(self):
        root = open_root(self)
        blocked = write_entry(root, "blocked.desktop", entry_bytes("blocked"))
        big = write_entry(root, "big.desktop",
                          b"x" * (autostart.MAX_FILE_BYTES + 1))

        with denying_read("blocked.desktop"):
            with self.assertRaises(autostart.ConsentError):
                autostart.unregister(root, "blocked")
        with self.assertRaises(autostart.ConsentError):
            autostart.unregister(root, "big")
        self.assertTrue(blocked.exists())
        self.assertTrue(big.exists())

    def test_legacy_safe_false_observation_is_still_unsafe(self):
        legacy = autostart.ObservedEntry("trap", "", "a" * 64, False, False)
        self.assertEqual(legacy.state, autostart.FILE_UNSAFE)
        self.assertEqual(autostart.assess_status("trap", (legacy,), None),
                         autostart.UNSAFE)


class RecordCompatibilityTests(unittest.TestCase):
    def test_old_ownership_record_still_parses_and_reconciles(self):
        root = open_root(self)
        raw = entry_bytes()
        write_entry(root, "nemo.desktop", raw)
        digest = hashlib.sha256(raw).hexdigest()
        manifest = folder_for(root) / ".canopy-ownership.json"
        # Exactly the pre-fix format: one flat id -> sha256 object.
        manifest.write_text(json.dumps({"nemo": digest}), encoding="utf-8")

        self.assertEqual(autostart.parse_ownership({"nemo": digest}),
                         autostart.OwnershipRecord((("nemo", digest),)))
        self.assertEqual(autostart.status(root, "nemo"), autostart.REGISTERED)
        self.assertEqual(autostart.unregister(root, "nemo"),
                         autostart.UNREGISTERED)

    def test_ownership_payload_bytes_are_unchanged(self):
        record = autostart.parse_ownership({"nemo": "a" * 64,
                                            "files": "b" * 64})

        self.assertEqual(
            autostart.ownership_payload(record),
            json.dumps({"nemo": "a" * 64, "files": "b" * 64},
                       sort_keys=True).encode("utf-8"))
        self.assertEqual(json.loads(autostart.ownership_payload(record)),
                         {"nemo": "a" * 64, "files": "b" * 64})

    def test_old_record_with_an_unreadable_entry_reports_unreadable(self):
        root = open_root(self)
        raw = entry_bytes()
        blocked = write_entry(root, "nemo.desktop", raw)
        manifest = folder_for(root) / ".canopy-ownership.json"
        original = json.dumps({"nemo": hashlib.sha256(raw).hexdigest()})
        manifest.write_text(original, encoding="utf-8")

        with denying_read("nemo.desktop"):
            self.assertEqual(autostart.status(root, "nemo"),
                             autostart.UNREADABLE)

        self.assertEqual(manifest.read_text("utf-8"), original)
        self.assertEqual(blocked.read_bytes(), raw)

    def test_overstated_manifest_size_still_parses_ownership(self):
        root = open_root(self)
        raw = entry_bytes()
        write_entry(root, "nemo.desktop", raw)
        manifest = folder_for(root) / ".canopy-ownership.json"
        manifest.write_text(
            json.dumps({"nemo": hashlib.sha256(raw).hexdigest()}),
            encoding="utf-8")

        with lying_size(autostart.MAX_MANIFEST_BYTES * 8):
            self.assertEqual(autostart.status(root, "nemo"), autostart.REGISTERED)

    def test_status_tokens_cover_every_reported_state(self):
        for token in (autostart.REGISTERED, autostart.UNSAFE,
                      autostart.UNREADABLE, autostart.MODIFIED_OR_UNOWNED,
                      autostart.DUPLICATE, autostart.NOT_REGISTERED):
            self.assertIn(token, autostart.STATUSES)


class ObservationRecordGuardTests(unittest.TestCase):
    def test_unreadable_record_cannot_carry_a_digest(self):
        record = autostart.ObservedEntry.unreadable("nemo", "denied")
        self.assertIsNone(record.digest)
        with self.assertRaises(autostart.ConsentError):
            autostart.ObservedEntry("nemo", "", "0" * 64, False, False,
                                    autostart.FILE_UNREADABLE, "denied", False)

    def test_unknown_state_and_inconsistent_flags_are_refused(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.ObservedEntry("nemo", "", "a" * 64, True, True, "maybe")
        with self.assertRaises(autostart.ConsentError):
            autostart.ObservedEntry("nemo", "", None, True, True,
                                    autostart.FILE_UNREADABLE, "denied", False)
        with self.assertRaises(autostart.ConsentError):
            autostart.ObservedEntry("nemo", "", "a" * 64, True, False,
                                    autostart.FILE_OK)

    def test_reason_must_be_bounded_text(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.ObservedEntry.unsafe("nemo", "bad\nreason")
        with self.assertRaises(autostart.ConsentError):
            autostart.ObservedEntry.unsafe(
                "nemo", "x" * (autostart.MAX_REASON_CHARS + 1))
        with self.assertRaises(autostart.ConsentError):
            autostart.ObservedEntry.unsafe("nemo", "")


if __name__ == "__main__":
    unittest.main()
