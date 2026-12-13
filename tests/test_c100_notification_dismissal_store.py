"""Contract tests for the durable notification dismissal store.

The interesting decisions are pure: identity, decode, encode, apply_dismiss
and apply_prune are exercised in memory. The store tests use a temporary
directory, and the read-only path is simulated with the documented ``writer``
seam so the behaviour is deterministic on every host. Run:

    python -m unittest tests.test_c100_notification_dismissal_store -v
"""
import json
import os
import re
import stat
import tempfile
import unittest
from pathlib import Path

from canopy_features.notifications import dismissal_store as store_module
from canopy_features.notifications.dismissal_store import (
    FILE_NAME,
    MAX_DOCUMENT_BYTES,
    MAX_ENTRIES,
    MAX_QUARANTINE_COPIES,
    SCHEMA_VERSION,
    STATUS_CORRUPT,
    STATUS_MISSING,
    STATUS_OK,
    STATUS_OVERSIZED,
    STATUS_UNSUPPORTED_VERSION,
    DismissalEntry,
    DismissalIdentityError,
    DismissalStore,
    DismissalStoreError,
    apply_dismiss,
    apply_prune,
    decode_document,
    default_store_path,
    encode_document,
    is_remembered,
    notification_identity,
    resolve_state_home,
)

APP, SUMMARY, BODY, TIMESTAMP = "Mail", "New message", "The build finished", "2026-12-03T10:00:00Z"


def host_id(app=APP, summary=SUMMARY, sequence=1):
    """A host row id in the shape the snapshot producer emits."""
    return "host-events:%s:%s:%d" % (app, summary, sequence)


def make_identity(app=APP, summary=SUMMARY, body=BODY,
                  timestamp=TIMESTAMP, sequence=1):
    """Return the canonical identity of the notification these fields name.

    ``body`` and ``timestamp`` are accepted so the existing call sites keep
    reading as "one notification" but they deliberately do **not** enter the
    digest: text and delivery stamps are not identity. Only the host row id
    identifies the event.
    """
    return notification_identity(host_id(app, summary, sequence))


def write_document(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode_document(entries))


class IdentityAdapterTests(unittest.TestCase):
    """The store module derives nothing itself; it delegates to the panel.

    The canonical contract (re-delivery, text edits, refusal, migration) is
    exercised end to end in ``tests.test_c100_identity_unification``. These
    tests only pin that this module's helper is an adapter over it.
    """

    def test_identity_is_deterministic_and_hex(self):
        first, second = make_identity(), make_identity()
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", first))

    def test_identity_is_the_canonical_panel_digest(self):
        from canopy_features.notifications.panel_model import panel_identity
        self.assertEqual(make_identity(), panel_identity(host_id()))
        self.assertEqual(notification_identity(host_id()),
                         panel_identity(host_id()))

    def test_identity_does_not_depend_on_body_or_timestamp(self):
        # This is the fix: text and delivery stamps used to split one event
        # into two identities, so a dismissal stopped matching after an edit.
        self.assertEqual(make_identity(body="first body"),
                         make_identity(body="second body"))
        self.assertEqual(make_identity(timestamp="2026-12-03T10:00:00Z"),
                         make_identity(timestamp="2026-12-03T10:00:01Z"))

    def test_identity_differs_for_distinct_events(self):
        self.assertNotEqual(make_identity(sequence=7),
                            make_identity(sequence=8))
        base = make_identity()
        self.assertNotEqual(base, make_identity(app="Chat"))
        self.assertNotEqual(base, make_identity(summary="Old message"))

    def test_identity_refuses_an_unusable_id(self):
        for value in (None, "", 7, b"bytes", "a" * 65, "a\x00b"):
            with self.subTest(value=repr(value)):
                self.assertIsNone(notification_identity(value))

    def test_identity_is_not_a_second_hashing_implementation(self):
        source = (Path(__file__).resolve().parents[1] / "canopy_features"
                  / "notifications" / "dismissal_store.py"
                  ).read_text(encoding="utf-8")
        for token in ("hashlib", "sha256", "_frame", "IDENTITY_DOMAIN"):
            with self.subTest(token=token):
                self.assertNotIn(token, source)


class PureDecisionTests(unittest.TestCase):
    def test_apply_dismiss_adds_one_entry(self):
        identity = make_identity()
        entries = apply_dismiss((), identity, 3)
        self.assertEqual(entries, (DismissalEntry(identity, 3),))
        self.assertTrue(is_remembered(entries, identity))

    def test_duplicate_identity_is_a_no_op(self):
        identity = make_identity()
        once = apply_dismiss((), identity, 3)
        twice = apply_dismiss(once, identity, 3)
        self.assertEqual(len(twice), 1)
        self.assertEqual(once, twice)

    def test_apply_dismiss_evicts_oldest_first_at_the_bound(self):
        identities, entries = [make_identity(sequence=index) for index in range(4)], ()
        for identity in identities:
            entries = apply_dismiss(entries, identity, max_entries=3)
        self.assertEqual([entry.identity for entry in entries], identities[1:])
        self.assertFalse(is_remembered(entries, identities[0]))

    def test_apply_prune_forgets_strictly_older_entries(self):
        old, edge, new, undated = (
            DismissalEntry(make_identity(sequence=10), 10),
            DismissalEntry(make_identity(sequence=20), 20),
            DismissalEntry(make_identity(sequence=30), 30),
            DismissalEntry(make_identity(sequence=40), None),
        )
        pruned = apply_prune((old, edge, new, undated), 20)
        self.assertEqual(pruned, (edge, new, undated))

    def test_apply_prune_rejects_invalid_sequence_horizons(self):
        for value in (-1, True, None, 2**63):
            with self.subTest(value=value):
                with self.assertRaises(DismissalStoreError):
                    apply_prune((), value)

    def test_apply_prune_by_timestamp_keeps_unknown_times(self):
        older = DismissalEntry(
            make_identity(sequence=1), None, "2026-12-01T00:00:00Z")
        newer = DismissalEntry(
            make_identity(sequence=2), None, "2026-12-03T00:00:00Z")
        empty, undated = (
            DismissalEntry(make_identity(sequence=3), None, ""),
            DismissalEntry(make_identity(sequence=4), None, None),
        )
        pruned = apply_prune(
            (older, newer, empty, undated), "2026-12-02T00:00:00Z")
        self.assertEqual(pruned, (newer, empty, undated))

    def test_prune_rejects_malformed_horizons(self):
        cases = (b"", 1.5, [], {}, "t" * 65, "bad\x01horizon")
        for value in cases:
            with self.subTest(value=value):
                with self.assertRaises(DismissalStoreError):
                    apply_prune((), value)

    def test_max_size_entries_still_fit_the_document_bound(self):
        entries = tuple(
            DismissalEntry(make_identity(sequence=index), index, "T" * 64)
            for index in range(MAX_ENTRIES))
        payload = encode_document(entries)
        self.assertLessEqual(len(payload), MAX_DOCUMENT_BYTES)
        self.assertEqual(len(decode_document(payload).entries), MAX_ENTRIES)

    def test_encode_decode_round_trip_keeps_order_and_sequence(self):
        entries = (DismissalEntry(make_identity(sequence=1), 1),
                   DismissalEntry(make_identity(sequence=2), None))
        decoded = decode_document(encode_document(entries))
        self.assertEqual(decoded.status, STATUS_OK)
        self.assertTrue(decoded.writable)
        self.assertFalse(decoded.repaired)
        self.assertEqual(decoded.entries, entries)

    def test_decode_corrupt_documents(self):
        good = make_identity()
        cases = {
            "not json": b"{broken",
            "not object": b"[]",
            "unknown key": json.dumps(
                {"version": 1, "entries": [], "extra": 1}).encode(),
            "entries not list": json.dumps(
                {"version": 1, "entries": {}}).encode(),
            "entry not object": json.dumps(
                {"version": 1, "entries": ["x"]}).encode(),
            "entry extra key": json.dumps(
                {"version": 1, "entries": [
                    {"id": good, "sequence": 1, "x": 2}]}).encode(),
            "bad identity": json.dumps(
                {"version": 1, "entries": [
                    {"id": "zz" * 32, "sequence": 1}]}).encode(),
            "bool sequence": json.dumps(
                {"version": 1, "entries": [
                    {"id": good, "sequence": True, "timestamp": None}]}
            ).encode(),
            "negative sequence": json.dumps(
                {"version": 1, "entries": [
                    {"id": good, "sequence": -1, "timestamp": None}]}
            ).encode(),
            "bad timestamp": json.dumps(
                {"version": 1, "entries": [
                    {"id": good, "sequence": 1, "timestamp": 7}]}
            ).encode(),
            "duplicate json key": (
                b'{"version":1,"version":1,"entries":[]}'),
            "nan constant": b'{"version":1,"entries":NaN}',
        }
        for label, raw in cases.items():
            with self.subTest(label=label):
                decoded = decode_document(raw)
                self.assertEqual(decoded.status, STATUS_CORRUPT)
                self.assertEqual(decoded.entries, ())

    def test_decode_wrong_schema_version_is_not_writable(self):
        raw = json.dumps({"version": SCHEMA_VERSION + 1,
                          "entries": []}).encode()
        decoded = decode_document(raw)
        self.assertEqual(decoded.status, STATUS_UNSUPPORTED_VERSION)
        self.assertFalse(decoded.writable)

    def test_decode_non_integer_version_is_corrupt(self):
        raw = json.dumps({"version": "1", "entries": []}).encode()
        self.assertEqual(decode_document(raw).status, STATUS_CORRUPT)

    def test_decode_over_bound_keeps_newest_entries(self):
        entries = [{"id": make_identity(sequence=index), "sequence": index,
                    "timestamp": None}
                   for index in range(MAX_ENTRIES + 25)]
        raw = json.dumps(
            {"version": 1, "entries": entries}).encode()
        decoded = decode_document(raw)
        self.assertEqual(decoded.status, STATUS_OK)
        self.assertTrue(decoded.repaired)
        self.assertEqual(len(decoded.entries), MAX_ENTRIES)
        self.assertEqual(decoded.entries[0].sequence, 25)
        self.assertEqual(decoded.entries[-1].sequence, MAX_ENTRIES + 24)

    def test_decode_duplicate_entries_collapse_to_first(self):
        identity = make_identity(sequence=1)
        raw = json.dumps({"version": 1, "entries": [
            {"id": identity, "sequence": 1, "timestamp": TIMESTAMP},
            {"id": identity, "sequence": 9, "timestamp": TIMESTAMP},
        ]}).encode()
        decoded = decode_document(raw)
        self.assertEqual(decoded.status, STATUS_OK)
        self.assertTrue(decoded.repaired)
        self.assertEqual(decoded.entries,
                         (DismissalEntry(identity, 1, TIMESTAMP),))

    def test_decode_rejects_non_bytes(self):
        with self.assertRaises(DismissalStoreError):
            decode_document("not bytes")

    def test_resolve_state_home_honours_only_absolute_xdg(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            absolute = str(root / "state")
            self.assertEqual(
                resolve_state_home({"XDG_STATE_HOME": absolute}, root),
                Path(os.path.normpath(absolute)))
            self.assertEqual(
                resolve_state_home({"XDG_STATE_HOME": "relative/state"}, root),
                Path(os.path.normpath(str(root / ".local" / "state"))))
            self.assertEqual(
                resolve_state_home({"XDG_STATE_HOME": absolute + "\x00x"},
                                   root),
                Path(os.path.normpath(str(root / ".local" / "state"))))

    def test_default_store_path_is_in_the_xdg_state_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            path = default_store_path(
                {"XDG_STATE_HOME": str(state)}, root)
            self.assertEqual(
                path, state / "canopy" / "notifications" / FILE_NAME)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.path = Path(self._temp.name) / "state" / "canopy" / \
            "notifications" / FILE_NAME

    def test_dismissal_survives_a_restart(self):
        identity, first = make_identity(), DismissalStore(self.path)
        self.assertFalse(first.is_dismissed(identity))
        self.assertTrue(first.dismiss(identity, sequence=4))
        self.assertEqual(first.status, STATUS_OK)
        second = DismissalStore(self.path)
        self.assertTrue(second.is_dismissed(identity))
        self.assertEqual(second.entries(),
                         (DismissalEntry(identity, 4),))

    def test_duplicate_dismissal_is_remembered_once(self):
        identity, store = make_identity(), DismissalStore(self.path)
        self.assertTrue(store.dismiss(identity, sequence=1))
        self.assertTrue(store.dismiss(identity, sequence=1))
        self.assertEqual(len(store), 1)
        self.assertEqual(len(DismissalStore(self.path)), 1)

    def test_dismissal_is_written_atomically_and_leaves_no_temp_file(self):
        store = DismissalStore(self.path)
        self.assertTrue(store.dismiss(make_identity(), sequence=1))
        leftovers = list(self.path.parent.glob(".dismissals-*"))
        self.assertEqual(leftovers, [])
        document = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(document["version"], SCHEMA_VERSION)
        self.assertEqual(len(document["entries"]), 1)

    def test_missing_file_is_an_empty_writable_store(self):
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_MISSING)
        self.assertTrue(store.writable)
        self.assertEqual(len(store), 0)
        self.assertEqual(store.last_error, "")

    def test_invalid_identity_is_rejected_not_ignored(self):
        store = DismissalStore(self.path)
        for value in ("", "A" * 64, 7, None, "g" * 64):
            with self.subTest(value=value):
                with self.assertRaises(DismissalIdentityError):
                    store.is_dismissed(value)
                with self.assertRaises(DismissalIdentityError):
                    store.dismiss(value)

    def test_hostile_ten_thousand_stream_stays_bounded(self):
        payloads = []

        def record(payload, target):
            payloads.append(len(payload))

        store = DismissalStore(self.path, writer=record)
        for sequence in range(10000):
            identity = make_identity(sequence=sequence)
            self.assertTrue(store.dismiss(identity, sequence=sequence))
        self.assertEqual(len(store), MAX_ENTRIES)
        sequences = [entry.sequence for entry in store.entries()]
        self.assertEqual(sequences, list(range(9500, 10000)))
        self.assertTrue(payloads)
        self.assertLessEqual(max(payloads), MAX_DOCUMENT_BYTES)
        self.assertLessEqual(len(encode_document(store.entries())),
                             MAX_DOCUMENT_BYTES)

    def test_ten_thousand_duplicates_of_one_identity_stay_one_entry(self):
        payloads = []

        def record(payload, target):
            payloads.append(len(payload))

        identity, store = make_identity(), DismissalStore(self.path, writer=record)
        for _ in range(10000):
            self.assertTrue(store.dismiss(identity, sequence=1))
        self.assertEqual(len(store), 1)
        # One write for the first decision; every retransmission is a no-op.
        self.assertEqual(len(payloads), 1)

    def test_disk_bound_holds_across_a_restart(self):
        store = DismissalStore(self.path)
        for sequence in range(MAX_ENTRIES + 5):
            self.assertTrue(store.dismiss(make_identity(sequence=sequence),
                                          sequence=sequence))
        reloaded = DismissalStore(self.path)
        self.assertEqual(len(reloaded), MAX_ENTRIES)
        self.assertEqual(reloaded.entries()[0].sequence, 5)
        self.assertEqual(reloaded.entries()[-1].sequence, MAX_ENTRIES + 4)

    def test_corrupt_file_is_quarantined_not_fatal(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        damaged = b'{"version":1,"entries":['
        self.path.write_bytes(damaged)
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(len(store), 0)
        self.assertTrue(store.last_error)
        quarantine = Path(str(self.path) + ".corrupt")
        self.assertEqual(quarantine.read_bytes(), damaged)
        identity = make_identity()
        self.assertTrue(store.dismiss(identity, sequence=1))
        self.assertTrue(DismissalStore(self.path).is_dismissed(identity))

    def test_quarantine_keeps_at_most_three_copies(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for index in range(MAX_QUARANTINE_COPIES + 2):
            self.path.write_bytes(b"damaged-%d" % index)
            DismissalStore(self.path)
        copies = sorted(self.path.parent.glob(FILE_NAME + ".corrupt*"))
        self.assertEqual(len(copies), MAX_QUARANTINE_COPIES)
        self.assertFalse(
            Path(str(self.path) + ".corrupt.%d" % MAX_QUARANTINE_COPIES)
            .exists())
        self.assertEqual(Path(str(self.path) + ".corrupt").read_bytes(),
                         b"damaged-%d" % (MAX_QUARANTINE_COPIES + 1))

    def test_wrong_schema_version_is_never_rewritten(self):
        raw = json.dumps({"version": SCHEMA_VERSION + 1,
                          "entries": []}).encode() + b"\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(raw)
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_UNSUPPORTED_VERSION)
        self.assertFalse(store.writable)
        self.assertEqual(len(store), 0)
        self.assertFalse(store.dismiss(make_identity(), sequence=1))
        self.assertEqual(store.last_error,
                         "Unavailable - dismissal file has an unsupported "
                         "schema version")
        self.assertEqual(self.path.read_bytes(), raw)

    def test_oversized_file_is_quarantined_and_bounded(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(b"x" * (MAX_DOCUMENT_BYTES + 1))
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_OVERSIZED)
        self.assertEqual(len(store), 0)
        self.assertTrue(store.writable)
        self.assertTrue(Path(str(self.path) + ".corrupt").exists())

    def test_prune_forgets_only_older_sequences_and_persists(self):
        store = DismissalStore(self.path)
        for sequence in (10, 20, 30):
            self.assertTrue(store.dismiss(make_identity(sequence=sequence),
                                          sequence=sequence))
        undated = make_identity(sequence=99)
        self.assertTrue(store.dismiss(undated))
        self.assertEqual(store.prune(20), 1)
        reloaded = DismissalStore(self.path)
        self.assertEqual([entry.sequence for entry in reloaded.entries()],
                         [20, 30, None])
        self.assertTrue(reloaded.is_dismissed(undated))
        self.assertEqual(reloaded.prune(100), 2)
        self.assertEqual([entry.sequence for entry in reloaded.entries()],
                         [None])

    def test_timestamp_survives_restart_and_drives_prune(self):
        old, new, empty, undated, store = (
            make_identity(sequence=1),
            make_identity(sequence=2),
            make_identity(sequence=3),
            make_identity(sequence=4),
            DismissalStore(self.path),
        )
        self.assertTrue(store.dismiss(
            old, sequence=1, timestamp="2026-12-01T00:00:00Z"))
        self.assertTrue(store.dismiss(
            new, sequence=2, timestamp="2026-12-03T00:00:00Z"))
        self.assertTrue(store.dismiss(empty, sequence=3, timestamp=""))
        self.assertTrue(store.dismiss(undated, sequence=4))
        reloaded = DismissalStore(self.path)
        self.assertEqual(
            [entry.timestamp for entry in reloaded.entries()],
            ["2026-12-01T00:00:00Z", "2026-12-03T00:00:00Z", "", None])
        self.assertEqual(reloaded.prune("2026-12-02T00:00:00Z"), 1)
        self.assertFalse(reloaded.is_dismissed(old))
        self.assertTrue(reloaded.is_dismissed(new))
        self.assertTrue(reloaded.is_dismissed(empty))
        self.assertTrue(reloaded.is_dismissed(undated))

    def test_dismiss_rejects_an_invalid_timestamp(self):
        store = DismissalStore(self.path)
        for value in (7, "t" * 65, "bad\x01timestamp"):
            with self.subTest(value=value):
                with self.assertRaises(DismissalIdentityError):
                    store.dismiss(make_identity(), timestamp=value)

    def test_prune_with_nothing_to_do_does_not_write(self):
        writes = []

        def record(payload, target):
            writes.append(payload)

        store = DismissalStore(self.path, writer=record)
        store.dismiss(make_identity(sequence=5), sequence=5)
        before = len(writes)
        self.assertEqual(store.prune(5), 0)
        self.assertEqual(len(writes), before)

    def test_read_only_directory_refuses_without_pretending(self):
        def deny(payload, target):
            raise PermissionError("read-only directory")

        identity, store = make_identity(), DismissalStore(self.path, writer=deny)
        self.assertFalse(store.dismiss(identity, sequence=1))
        self.assertFalse(store.is_dismissed(identity))
        self.assertEqual(len(store), 0)
        self.assertFalse(self.path.exists())
        self.assertIn("cannot be saved", store.last_error)

    def test_real_read_only_directory_when_the_os_enforces_it(self):
        store = DismissalStore(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        probe = self.path.parent / "probe"
        try:
            os.chmod(self.path.parent, stat.S_IRUSR | stat.S_IXUSR)
            try:
                probe.write_bytes(b"x")
            except (PermissionError, OSError):
                enforced = True
            else:
                enforced = False
                probe.unlink()
            if not enforced:
                self.skipTest("this OS does not enforce directory write bits")
            self.assertFalse(store.dismiss(make_identity(), sequence=1))
            self.assertFalse(store.is_dismissed(make_identity()))
            self.assertIn("cannot be saved", store.last_error)
        finally:
            os.chmod(self.path.parent, stat.S_IRWXU)

    def test_failed_save_rolls_back_memory_and_keeps_old_document(self):
        identity, store = make_identity(sequence=1), DismissalStore(self.path)
        self.assertTrue(store.dismiss(identity, sequence=1))
        before = self.path.read_bytes()

        def break_replace(payload, target):
            raise OSError("interrupted replace")

        failing, newcomer = (
            DismissalStore(self.path, writer=break_replace),
            make_identity(sequence=2),
        )
        self.assertFalse(failing.dismiss(newcomer, sequence=2))
        self.assertFalse(failing.is_dismissed(newcomer))
        self.assertTrue(failing.is_dismissed(identity))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(DismissalStore(self.path)), 1)

    def test_prune_write_failure_keeps_entries(self):
        entries = (DismissalEntry(make_identity(sequence=1), 1),
                   DismissalEntry(make_identity(sequence=2), 2))
        write_document(self.path, entries)

        def break_save(payload, target):
            raise OSError("read-only")

        store = DismissalStore(self.path, writer=break_save)
        self.assertEqual(store.prune(2), 0)
        self.assertEqual(len(store), 2)
        self.assertTrue(store.last_error)
        self.assertEqual(len(DismissalStore(self.path)), 2)

    def test_store_exposes_decisions_in_eviction_order(self):
        store, identities = (
            DismissalStore(self.path),
            [make_identity(sequence=index) for index in range(3)],
        )
        for sequence, identity in enumerate(identities):
            store.dismiss(identity, sequence=sequence)
        self.assertEqual([entry.identity for entry in store.entries()],
                         identities)
        self.assertEqual(len(store), 3)


class StaticContractTests(unittest.TestCase):
    def test_module_has_no_clock_process_or_network_use(self):
        source = Path(store_module.__file__).read_text(encoding="utf-8")
        forbidden = (
            r"(?m)^\s*import\s+(time|datetime|subprocess|socket)\b",
            r"(?m)^\s*from\s+(time|datetime|subprocess|socket)\s+import\b",
            r"\bos\.system\s*\(",
            r"\bos\.popen\s*\(",
            r"\burlopen\s*\(",
            r"\brequests\s*\.",
            r"\bsubprocess\.(run|Popen|call|check_output)\s*\(",
        )
        for pattern in forbidden:
            with self.subTest(pattern=pattern):
                self.assertIsNone(re.search(pattern, source))

    def test_pure_decisions_do_not_touch_the_filesystem(self):
        # encode/decode/apply_* are exercised with no path and no store.
        identity = make_identity()
        entries = apply_dismiss((), identity, 1)
        payload = encode_document(entries)
        decoded = decode_document(payload)
        self.assertEqual(decoded.entries, entries)
        self.assertEqual(apply_prune(entries, 2), ())


if __name__ == "__main__":
    unittest.main()
