"""Contract tests for the one canonical notification identity.

Before this suite there were two derivations. ``panel_model.panel_identity``
hashed the host row id; ``dismissal_store.notification_identity`` hashed
``app``/``summary``/``body``/``timestamp``/``sequence``. Both produced 64-hex
digests, the store accepted either, and a dismissal written through the store
helper could never be honoured by the panel because the panel derives the
other digest. The row came back with no error anywhere.

The unified contract is: ``panel_identity(host_id)`` is canonical, the store's
helper is a one-line adapter over it, and a stored identity no live row claims
is *reported* by the store instead of being silently ignored.

Run::

    python -m unittest tests.test_c100_identity_unification -v
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

from canopy_features.notifications.dismissal_store import (
    SCHEMA_VERSION,
    STATUS_OK,
    DismissalIdentityError,
    DismissalEntry,
    DismissalStore,
    DismissalStoreError,
    apply_rekey,
    decode_document,
    encode_document,
    notification_identity,
    unmatched_entries,
)
from canopy_features.notifications.panel_model import (
    NotificationPanelModel,
    panel_identity,
)

ROOT = Path(__file__).resolve().parents[1]
STORE_SOURCE = (ROOT / "canopy_features" / "notifications"
                / "dismissal_store.py").read_text(encoding="utf-8")

HEX64 = re.compile(r"[0-9a-f]{64}\Z")
SOURCE = "host-events"
TOPIC = "app.catalog.changed"
ROW_ID = "host-events:app.catalog.changed:7"
TITLE = "Application catalogue updated"
BODY = "Three applications changed"


def row(row_id=ROW_ID, title=TITLE, body=BODY, source=SOURCE, topic=TOPIC):
    return {"id": row_id, "title": title, "body": body,
            "source": source, "topic": topic}


def snapshot(*rows):
    return {"source": SOURCE, "records": list(rows)}


def foreign_identity(seed=0):
    """A plausible 64-hex identity that no row in these tests derives."""
    return ("%064x" % (seed + 1))[-64:]


class CanonicalIdentityTests(unittest.TestCase):
    """One derivation, one refusal, and no second hashing implementation."""

    def test_store_helper_delegates_to_the_panel_identity(self):
        for host_id in (ROW_ID, "a", "stable-id", "x" * 64, "é:ü:9"):
            with self.subTest(host_id=host_id):
                self.assertEqual(notification_identity(host_id),
                                 panel_identity(host_id))

    def test_both_helpers_agree_on_a_real_snapshot_row(self):
        live = row()
        self.assertEqual(notification_identity(live["id"]),
                         panel_identity(live["id"]))
        model = NotificationPanelModel(_store(self))
        rendered = model.render(snapshot(live)).rows[0]
        self.assertEqual(rendered.identity,
                         notification_identity(live["id"]))

    def test_both_helpers_refuse_unusable_ids_identically(self):
        for value in (None, "", 7, b"bytes", "x" * 65, "a\x00b", "a\nb",
                      "\ud800"):
            with self.subTest(value=repr(value)):
                self.assertIsNone(panel_identity(value))
                self.assertIsNone(notification_identity(value))

    def test_refusal_is_none_and_not_a_fallback_digest(self):
        # A fallback digest would be an identity the panel cannot reproduce.
        self.assertIsNone(notification_identity(""))
        self.assertNotIsInstance(notification_identity(""), str)

    def test_identity_ignores_display_text(self):
        # The id names the event; the wording is presentation.
        edited = row(title="Catalogue changed again", body="One application")
        self.assertEqual(panel_identity(row()["id"]),
                         panel_identity(edited["id"]))
        self.assertEqual(notification_identity(row()["id"]),
                         notification_identity(edited["id"]))

    def test_identity_ignores_a_re_delivery_timestamp(self):
        # Neither helper accepts a timestamp at all; the same id is the same
        # notification however many times the sender re-stamps it.
        with_timestamp = row()
        with_timestamp["timestamp"] = "2026-12-04T12:00:00Z"
        self.assertEqual(panel_identity(row()["id"]),
                         notification_identity(with_timestamp["id"]))

    def test_identity_is_stable_and_hex(self):
        for helper in (panel_identity, notification_identity):
            with self.subTest(helper=helper.__name__):
                value = helper(ROW_ID)
                self.assertTrue(HEX64.fullmatch(value))
                self.assertEqual(value, helper(ROW_ID))

    def test_distinct_ids_stay_distinct(self):
        seen = {panel_identity("host-events:app.catalog.changed:%d" % index)
                for index in range(500)}
        self.assertEqual(len(seen), 500)
        self.assertEqual(notification_identity("a"),
                         panel_identity("a"))
        self.assertNotEqual(panel_identity("a"), panel_identity("b"))

    def test_the_store_module_keeps_no_second_hash_implementation(self):
        # Exactly one hashing implementation exists in the codebase. The store
        # must delegate; these tokens would mean it re-derived its own digest.
        for token in ("hashlib", "sha256", "_frame", "IDENTITY_DOMAIN",
                      "canopy.notification.dismissal.v1"):
            with self.subTest(token=token):
                self.assertNotIn(token, STORE_SOURCE)

    def test_store_helper_takes_only_a_host_id(self):
        with self.assertRaises(TypeError):
            notification_identity("Mail", "New message", "body", "t", 1)


class _StoreInTemp:
    """Context manager returning a real store rooted in a temp directory."""

    def __init__(self, test):
        self._temp = tempfile.TemporaryDirectory()
        test.addCleanup(self._temp.cleanup)
        self.path = (Path(self._temp.name) / "state" / "canopy"
                     / "notifications" / "dismissals.json")

    def __enter__(self):
        return DismissalStore(self.path)

    def __exit__(self, *exc):
        return False


def _store(test):
    handle = _StoreInTemp(test)
    return handle.__enter__()


class DismissalAgreementTests(unittest.TestCase):
    """A dismissal through either helper hides the row, once, across restarts."""

    def test_dismiss_through_the_panel_identity_hides_the_row(self):
        store = _store(self)
        model = NotificationPanelModel(store)
        live = row()
        identity = model.render(snapshot(live)).rows[0].identity
        self.assertTrue(model.dismiss(identity))
        self.assertEqual(model.render(snapshot(live)).rows, ())
        self.assertTrue(store.is_dismissed(identity))

    def test_dismiss_through_the_store_helper_hides_the_row(self):
        store = _store(self)
        model = NotificationPanelModel(store)
        live = row()
        identity = notification_identity(live["id"])
        self.assertTrue(store.dismiss(identity, sequence=7))
        self.assertEqual(model.render(snapshot(live)).rows, ())

    def test_the_two_helpers_record_one_entry_not_two(self):
        store = _store(self)
        live = row()
        self.assertTrue(store.dismiss(panel_identity(live["id"])))
        self.assertTrue(store.dismiss(notification_identity(live["id"])))
        self.assertEqual(len(store), 1)
        self.assertEqual(store.unmatched_count([panel_identity(live["id"])]),
                         0)

    def test_redelivered_notification_stays_dismissed(self):
        store = _store(self)
        model = NotificationPanelModel(store)
        live = row()
        self.assertTrue(model.dismiss(panel_identity(live["id"])))
        for _ in range(3):
            self.assertEqual(model.render(snapshot(dict(live))).rows, ())

    def test_text_edited_redelivery_stays_dismissed(self):
        store = _store(self)
        model = NotificationPanelModel(store)
        self.assertTrue(model.dismiss(panel_identity(ROW_ID)))
        edited = row(title="Catalogue changed again", body="One application")
        self.assertEqual(model.render(snapshot(edited)).rows, ())

    def test_dismissal_survives_a_restart_under_the_canonical_identity(self):
        first = _store(self)
        live = row()
        self.assertTrue(first.dismiss(panel_identity(live["id"]), sequence=7))
        reopened = DismissalStore(first.path)
        self.assertEqual(reopened.status, STATUS_OK)
        self.assertTrue(reopened.is_dismissed(panel_identity(live["id"])))
        self.assertEqual(reopened.unmatched_count([panel_identity(live["id"])]),
                         0)
        self.assertEqual(
            NotificationPanelModel(reopened).render(snapshot(live)).rows, ())


class ForeignIdentityTests(unittest.TestCase):
    """An identity no live row claims is a count, never silence."""

    def test_foreign_dismissal_is_counted_and_the_row_stays_visible(self):
        store = _store(self)
        model = NotificationPanelModel(store)
        live = row()
        foreign = foreign_identity()
        self.assertTrue(store.dismiss(foreign))
        self.assertEqual(store.unmatched_count([panel_identity(live["id"])]),
                         1)
        self.assertEqual(store.unmatched([panel_identity(live["id"])]),
                         (DismissalEntry(foreign, None, None),))
        # The foreign decision must not hide anything.
        self.assertEqual(len(model.render(snapshot(live)).rows), 1)

    def test_unmatched_is_empty_when_every_entry_is_live(self):
        store = _store(self)
        ids = ["host-events:app.catalog.changed:%d" % index
               for index in range(5)]
        for host_id in ids:
            self.assertTrue(store.dismiss(panel_identity(host_id)))
        live = [panel_identity(host_id) for host_id in ids]
        self.assertEqual(store.unmatched(live), ())
        self.assertEqual(store.unmatched_count(live), 0)

    def test_unmatched_reports_in_eviction_order(self):
        store = _store(self)
        first, second, third = (foreign_identity(1), foreign_identity(2),
                                foreign_identity(3))
        for identity in (first, second, third):
            self.assertTrue(store.dismiss(identity))
        self.assertEqual([entry.identity
                          for entry in store.unmatched([third])],
                         [first, second])

    def test_unmatched_rejects_invalid_live_identities(self):
        store = _store(self)
        for value in ("a", foreign_identity(), None, 7,
                      [foreign_identity(), "not-hex"]):
            with self.subTest(value=repr(value)):
                with self.assertRaises(DismissalStoreError):
                    store.unmatched(value)

    def test_unmatched_entries_is_pure(self):
        live = panel_identity(ROW_ID)
        entries = (DismissalEntry(live, 1),
                   DismissalEntry(foreign_identity(), 2))
        self.assertEqual(unmatched_entries(entries, [live]),
                         (DismissalEntry(foreign_identity(), 2),))
        self.assertEqual(unmatched_entries(entries, [live, foreign_identity()]),
                         ())

    def test_foreign_entries_survive_a_restart_and_are_still_counted(self):
        first = _store(self)
        foreign = foreign_identity()
        self.assertTrue(first.dismiss(foreign, sequence=3))
        reopened = DismissalStore(first.path)
        self.assertTrue(reopened.is_dismissed(foreign))
        self.assertEqual(reopened.unmatched_count([panel_identity(ROW_ID)]), 1)


class MigrationTests(unittest.TestCase):
    """A store written under the retired digest is migratable, not lost."""

    def test_rekey_migrates_a_foreign_entry_and_hides_the_row(self):
        store = _store(self)
        model = NotificationPanelModel(store)
        legacy = foreign_identity()          # stands in for the retired digest
        live = panel_identity(ROW_ID)
        self.assertTrue(store.dismiss(legacy, sequence=7))
        self.assertEqual(len(model.render(snapshot(row())).rows), 1)
        self.assertTrue(store.rekey(legacy, live))
        self.assertTrue(store.is_dismissed(live))
        self.assertFalse(store.is_dismissed(legacy))
        self.assertEqual(store.unmatched_count([live]), 0)
        self.assertEqual(model.render(snapshot(row())).rows, ())

    def test_rekey_preserves_position_and_prune_watermarks(self):
        store = _store(self)
        legacy = foreign_identity(1)
        other = foreign_identity(2)
        self.assertTrue(store.dismiss(legacy, sequence=4, timestamp="T4"))
        self.assertTrue(store.dismiss(other, sequence=9, timestamp="T9"))
        self.assertTrue(store.rekey(legacy, panel_identity(ROW_ID)))
        entries = store.entries()
        self.assertEqual(entries[0],
                         DismissalEntry(panel_identity(ROW_ID), 4, "T4"))
        self.assertEqual(entries[1], DismissalEntry(other, 9, "T9"))

    def test_rekey_onto_an_existing_identity_collapses_to_one(self):
        store = _store(self)
        live = panel_identity(ROW_ID)
        legacy = foreign_identity()
        self.assertTrue(store.dismiss(legacy, sequence=2))
        self.assertTrue(store.dismiss(live, sequence=5))
        self.assertTrue(store.rekey(legacy, live))
        self.assertEqual(store.entries(), (DismissalEntry(live, 5),))

    def test_rekey_of_an_unknown_entry_is_not_a_success(self):
        store = _store(self)
        self.assertFalse(store.rekey(foreign_identity(), panel_identity(ROW_ID)))
        self.assertEqual(len(store), 0)

    def test_rekey_survives_a_restart(self):
        store = _store(self)
        legacy = foreign_identity()
        self.assertTrue(store.dismiss(legacy))
        self.assertTrue(store.rekey(legacy, panel_identity(ROW_ID)))
        reopened = DismissalStore(store.path)
        self.assertTrue(reopened.is_dismissed(panel_identity(ROW_ID)))
        self.assertEqual(reopened.unmatched_count([panel_identity(ROW_ID)]), 0)

    def test_apply_rekey_is_pure_and_refuses_bad_identities(self):
        entries = (DismissalEntry(foreign_identity(), 1),)
        with self.assertRaises(DismissalIdentityError):
            apply_rekey(entries, "not-hex", panel_identity(ROW_ID))
        with self.assertRaises(DismissalIdentityError):
            apply_rekey(entries, foreign_identity(), "not-hex")

    def test_stored_document_keeps_the_same_schema_and_value_bounds(self):
        # Nothing about the on-disk document changed: same version, same keys,
        # same 64-hex identity field. A store written before this change is
        # still a valid store after it.
        store = _store(self)
        self.assertTrue(store.dismiss(panel_identity(ROW_ID), sequence=7))
        document = json.loads(store.path.read_text(encoding="utf-8"))
        self.assertEqual(document["version"], SCHEMA_VERSION)
        self.assertEqual(set(document["entries"][0]),
                         {"id", "sequence", "timestamp"})
        self.assertTrue(HEX64.fullmatch(document["entries"][0]["id"]))
        decoded = decode_document(store.path.read_bytes())
        self.assertEqual(decoded.status, STATUS_OK)
        self.assertEqual(decoded.entries,
                         (DismissalEntry(panel_identity(ROW_ID), 7),))

    def test_a_document_written_before_the_change_still_loads_intact(self):
        # Simulate an existing on-disk store holding digests from the retired
        # scheme. The bytes decode exactly as before; no entry is dropped,
        # rewritten or quarantined, and each one is reported as foreign.
        legacy_ids = [foreign_identity(index) for index in range(3)]
        path = (Path(self._temp_path()) / "dismissals.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(encode_document(
            [DismissalEntry(identity, index) for index, identity in
             enumerate(legacy_ids)]))
        store = DismissalStore(path)
        self.assertEqual(store.status, STATUS_OK)
        self.assertTrue(store.writable)
        self.assertEqual([entry.identity for entry in store.entries()],
                         legacy_ids)
        self.assertEqual(
            store.unmatched_count([panel_identity(ROW_ID)]), len(legacy_ids))

    def _temp_path(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name) / "state" / "canopy" / "notifications"


if __name__ == "__main__":
    unittest.main()
