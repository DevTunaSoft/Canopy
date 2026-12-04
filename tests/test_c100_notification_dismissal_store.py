"""Contract tests for the durable notification dismissal store.

Every test uses a real temporary directory and real files; none touches the
user's state directory, a daemon, Qt or QML. Run::

    python -m unittest tests.test_c100_notification_dismissal_store -v
"""
import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from canopy_features.notifications.dismissal_store import (
    CODE_CORRUPT_DOCUMENT,
    CODE_DOCUMENT_TOO_LARGE,
    CODE_EMPTY_KNOWN_SET,
    CODE_IDENTITY_TOO_LONG,
    CODE_INVALID_ARGUMENT,
    CODE_INVALID_HORIZON,
    CODE_INVALID_IDENTITY,
    CODE_INVALID_KNOWN_SET,
    CODE_INVALID_LIMIT,
    CODE_INVALID_PATH,
    CODE_PATH_UNWRITABLE,
    CODE_PRUNE_MIDSESSION,
    CODE_STORE_DEGRADED,
    CODE_STORE_FULL,
    CODE_UNREADABLE,
    CODE_UNSUPPORTED_VERSION,
    CODE_WRITE_FAILED,
    MAX_DOCUMENT_BYTES,
    MAX_IDENTITIES,
    MAX_IDENTITY_BYTES,
    SCHEMA_VERSION,
    STATUS_CORRUPT,
    STATUS_MISSING,
    STATUS_OK,
    STATUS_OVERSIZED,
    STATUS_UNREADABLE,
    STATUS_UNSUPPORTED_VERSION,
    DismissalStore,
    DismissalStoreError,
    decode_document,
    default_store_path,
    encode_document,
)
from canopy_features.notifications.panel_model import (
    NotificationPanelModel,
    panel_identity,
)

HEX64 = re.compile(r"[0-9a-f]{64}\Z")

APP = "org.canopy.mail"
TITLE = "Application catalogue updated"
BODY = "Three applications changed"

# A positive sequence far below MAX_SEQUENCE, used as a plausible horizon.
MAX_ENTRIES_OK = 10 ** 6


def hex_id(tag):
    """A representative identity: the panel emits lowercase SHA-256 hex."""
    return hashlib.sha256(("canopy-dismissal-test:" + tag).encode("ascii")
                          ).hexdigest()


def make_row(host_id, *, title=TITLE):
    return {"id": host_id, "title": title, "body": BODY, "source": APP,
            "topic": "app.catalog.changed"}


def snapshot(*rows):
    return {"source": APP, "records": list(rows)}


def badge_unread_total(rows, rendered_rows, read_state):
    """The exact ``read_state`` consumption ``build_badge`` performs (#955).

    ``badge_model._read_index`` accepts a provider with ``is_read``, treats
    only a literal ``True`` as read, and counts the rest. This helper is that
    contract, so it proves the store can be passed as ``read_state=`` without
    an adapter.
    """
    probe = getattr(read_state, "is_read", None)
    if not callable(probe):
        raise TypeError("read_state must expose is_read()")
    rendered = {row["identity"] for row in rendered_rows}
    candidates = {row["identity"] for row in rows} & rendered
    read = {identity for identity in candidates if probe(identity) is True}
    return len(candidates - read)


class StoreTestCase(unittest.TestCase):
    """One disposable directory and one store path per test."""

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="canopy-dismiss-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.path = self.root / "state" / "canopy" / "dismissals.json"

    def write_raw(self, data, path=None):
        target = path or self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def write_document(self, identities, *, version=SCHEMA_VERSION):
        payload = json.dumps({"version": version,
                              "identities": list(identities)})
        return self.write_raw(payload.encode("utf-8"))

    def assert_code(self, code, call, *args, **kwargs):
        with self.assertRaises(DismissalStoreError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class IdentityValidationTests(StoreTestCase):
    def test_identity_bound_is_128_utf8_bytes(self):
        store = DismissalStore(self.path)
        self.assertEqual(MAX_IDENTITY_BYTES, 128)
        # 64 two-byte characters are exactly 128 bytes and must be accepted.
        boundary = "\u00e9" * 64
        self.assertEqual(len(boundary.encode("utf-8")), 128)
        self.assertTrue(store.dismiss(boundary))
        self.assertTrue(store.is_dismissed(boundary))
        # One more byte is refused, not truncated or hashed.
        over = "\u00e9" * 64 + "x"
        self.assert_code(CODE_IDENTITY_TOO_LONG, store.dismiss, over)
        self.assertEqual(len(store), 1)

    def test_over_length_ascii_identity_is_refused_and_not_stored(self):
        store = DismissalStore(self.path)
        self.assert_code(CODE_IDENTITY_TOO_LONG, store.dismiss, "a" * 129)
        self.assertEqual(len(store), 0)
        self.assertFalse(self.path.exists())

    def test_invalid_identities_are_refused(self):
        store = DismissalStore(self.path)
        for bad in (None, "", 5, True, 1.5, b"abc", ["a"], {"a": 1},
                    "nul\x00byte", "line\nbreak", "bell\x07",
                    "\ud800lone"):
            with self.subTest(bad=repr(bad)):
                self.assert_code(CODE_INVALID_IDENTITY, store.dismiss, bad)
                self.assert_code(CODE_INVALID_IDENTITY,
                                 store.is_dismissed, bad)
        self.assertEqual(len(store), 0)

    def test_identity_is_compared_exactly(self):
        store = DismissalStore(self.path)
        identity = hex_id("exact")
        store.dismiss(identity)
        for other in (identity.upper(), identity + " ", " " + identity):
            with self.subTest(other=other):
                self.assertFalse(store.is_dismissed(other))
                self.assertFalse(store.is_read(other))


class RoundTripTests(StoreTestCase):
    def test_round_trip_writes_one_identity(self):
        store = DismissalStore(self.path)
        identity = hex_id("one")
        self.assertTrue(HEX64.fullmatch(identity))
        self.assertTrue(store.dismiss(identity))
        self.assertTrue(store.is_dismissed(identity))
        self.assertEqual(len(store), 1)
        document = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(document, {"version": SCHEMA_VERSION,
                                    "identities": [identity]})
        self.assertEqual(store.status, STATUS_OK)

    def test_dismissal_survives_a_restart(self):
        identity = hex_id("restart")
        first = DismissalStore(self.path)
        self.assertTrue(first.dismiss(identity))
        del first
        second = DismissalStore(self.path)
        self.assertEqual(second.status, STATUS_OK)
        self.assertTrue(second.is_dismissed(identity))
        self.assertEqual(second.identities(), (identity,))

    def test_repeated_dismissal_is_idempotent_and_not_rewritten(self):
        identity = hex_id("repeat")
        store = DismissalStore(self.path)
        self.assertTrue(store.dismiss(identity))
        before = self.path.read_bytes()
        self.assertTrue(store.dismiss(identity))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(store), 1)

    def test_missing_file_is_a_healthy_empty_store(self):
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_MISSING)
        self.assertTrue(store.writable)
        self.assertIsNone(store.last_error)
        self.assertEqual(store.last_error_code, "")
        self.assertEqual(len(store), 0)
        self.assertFalse(self.path.exists())

    def test_document_stores_no_title_or_body_text(self):
        store = DismissalStore(self.path)
        store.dismiss(hex_id("private"))
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn(TITLE, raw)
        self.assertNotIn(BODY, raw)
        self.assertNotIn(APP, raw)
        self.assertEqual(set(json.loads(raw)), {"version", "identities"})

    def test_atomic_write_leaves_no_temporary_file(self):
        store = DismissalStore(self.path)
        store.dismiss(hex_id("atomic"))
        leftovers = [entry.name for entry in self.path.parent.iterdir()
                     if entry.name != self.path.name]
        self.assertEqual(leftovers, [])

    def test_insertion_order_is_preserved_on_disk(self):
        identities = [hex_id("order-%d" % index) for index in range(5)]
        store = DismissalStore(self.path)
        for identity in identities:
            self.assertTrue(store.dismiss(identity))
        reopened = DismissalStore(self.path)
        self.assertEqual(reopened.identities(), tuple(identities))


class BoundTests(StoreTestCase):
    def test_bounds_are_the_documented_values(self):
        self.assertEqual(MAX_IDENTITIES, 512)
        self.assertEqual(MAX_IDENTITY_BYTES, 128)
        self.assertEqual(MAX_DOCUMENT_BYTES, 131_072)
        # A full store of maximum-length identities still fits one read.
        full = [("id-%04d" % index).ljust(128, "x")
                for index in range(MAX_IDENTITIES)]
        worst = len(encode_document(full))
        self.assertLess(worst, MAX_DOCUMENT_BYTES)

    def test_too_many_identities_are_refused(self):
        store = DismissalStore(self.path, max_identities=3)
        for index in range(3):
            self.assertTrue(store.dismiss(hex_id("bound-%d" % index)))
        self.assert_code(CODE_STORE_FULL, store.dismiss, hex_id("fourth"))
        self.assertEqual(len(store), 3)

    def test_full_store_keeps_existing_dismissals(self):
        store = DismissalStore(self.path, max_identities=2)
        first, second = hex_id("keep-1"), hex_id("keep-2")
        self.assertTrue(store.dismiss(first))
        self.assertTrue(store.dismiss(second))
        self.assert_code(CODE_STORE_FULL, store.dismiss, hex_id("keep-3"))
        reopened = DismissalStore(self.path)
        self.assertEqual(reopened.identities(), (first, second))
        self.assertTrue(reopened.is_dismissed(first))
        self.assertTrue(reopened.is_dismissed(second))

    def test_a_lowered_limit_below_the_document_is_refused(self):
        identities = [hex_id("lower-%d" % index) for index in range(4)]
        self.write_document(identities)
        self.assert_code(CODE_STORE_FULL, DismissalStore, self.path,
                         max_identities=3)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),
                         {"version": SCHEMA_VERSION,
                          "identities": identities})

    def test_invalid_limits_are_rejected(self):
        for bad in (0, -1, MAX_IDENTITIES + 1, True, 1.5, "8", None):
            with self.subTest(bad=repr(bad)):
                self.assert_code(CODE_INVALID_LIMIT, DismissalStore,
                                 self.path, max_identities=bad)


class DamageTests(StoreTestCase):
    def test_corrupt_file_is_refused_and_preserved(self):
        raw = b"{not json at all"
        self.write_raw(raw)
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertFalse(store.writable)
        self.assertEqual(store.last_error_code, CODE_CORRUPT_DOCUMENT)
        self.assertEqual(len(store), 0)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_corrupt_file_after_a_valid_document_is_preserved(self):
        store = DismissalStore(self.path)
        store.dismiss(hex_id("before-damage"))
        damaged = self.path.read_bytes() + b"trailing"
        self.path.write_bytes(damaged)
        reopened = DismissalStore(self.path)
        self.assertEqual(reopened.status, STATUS_CORRUPT)
        self.assertEqual(self.path.read_bytes(), damaged)

    def test_unsupported_version_is_never_rewritten(self):
        payload = json.dumps({"version": SCHEMA_VERSION + 1,
                              "identities": [hex_id("future")]})
        self.write_raw(payload.encode("utf-8"))
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_UNSUPPORTED_VERSION)
        self.assertFalse(store.writable)
        self.assertEqual(store.last_error_code, CODE_UNSUPPORTED_VERSION)
        self.assertEqual(self.path.read_text(encoding="utf-8"), payload)

    def test_wrong_version_types_are_corrupt(self):
        for payload in ('{"version": "1", "identities": []}',
                        '{"version": 0, "identities": []}',
                        '{"identities": []}',
                        '{"version": 1}'):
            with self.subTest(payload=payload):
                self.write_raw(payload.encode("utf-8"))
                store = DismissalStore(self.path)
                self.assertEqual(store.status, STATUS_CORRUPT)
                self.assertEqual(self.path.read_text(encoding="utf-8"),
                                 payload)

    def test_unexpected_members_are_corrupt(self):
        payload = '{"version": 1, "identities": [], "extra": 1}'
        self.write_raw(payload.encode("utf-8"))
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(store.last_error_code, CODE_CORRUPT_DOCUMENT)

    def test_duplicate_identities_in_the_document_are_corrupt(self):
        identity = hex_id("duplicate")
        payload = json.dumps({"version": SCHEMA_VERSION,
                              "identities": [identity, identity]})
        self.write_raw(payload.encode("utf-8"))
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        self.assertEqual(self.path.read_text(encoding="utf-8"), payload)

    def test_duplicate_json_keys_are_corrupt(self):
        payload = '{"version": 1, "version": 1, "identities": []}'
        self.write_raw(payload.encode("utf-8"))
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)

    def test_oversized_document_is_refused(self):
        raw = b"x" * (MAX_DOCUMENT_BYTES + 1)
        self.write_raw(raw)
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_OVERSIZED)
        self.assertFalse(store.writable)
        self.assertEqual(store.last_error_code, CODE_DOCUMENT_TOO_LARGE)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_unreadable_path_is_reported(self):
        directory = self.root / "a-directory"
        directory.mkdir()
        store = DismissalStore(directory)
        self.assertEqual(store.status, STATUS_UNREADABLE)
        self.assertFalse(store.writable)
        self.assertEqual(store.last_error_code, CODE_UNREADABLE)

    def test_damaged_store_refuses_reads_and_writes(self):
        raw = b"[]"
        self.write_raw(raw)
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        identity = hex_id("after-damage")
        self.assert_code(CODE_STORE_DEGRADED, store.is_dismissed, identity)
        self.assert_code(CODE_STORE_DEGRADED, store.is_read, identity)
        self.assert_code(CODE_STORE_DEGRADED, store.dismiss, identity)
        self.assertEqual(len(store), 0)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_damaged_document_is_not_silently_reset(self):
        raw = b'{"version":1,"identities":["not-an-identity!",5]}'
        self.write_raw(raw)
        store = DismissalStore(self.path)
        self.assertEqual(store.status, STATUS_CORRUPT)
        # Nothing on disk changed and no empty document was written over it.
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(store.last_error_code, CODE_CORRUPT_DOCUMENT)


class UnwritablePathTests(StoreTestCase):
    def test_unwritable_path_degrades_to_memory_with_a_reason(self):
        blocker = self.root / "not-a-directory"
        blocker.write_bytes(b"x")
        target = blocker / "dismissals.json"
        store = DismissalStore(target)
        self.assertEqual(store.status, STATUS_MISSING)
        self.assertFalse(store.writable)
        self.assertEqual(store.last_error_code, CODE_PATH_UNWRITABLE)
        identity = hex_id("memory-only")
        # The session keeps working; only persistence is unavailable.
        self.assertFalse(store.dismiss(identity))
        self.assertTrue(store.is_dismissed(identity))
        self.assertFalse(target.exists())

    def test_write_failure_mid_session_degrades_to_memory(self):
        first, identity = hex_id("first"), hex_id("second")
        store = DismissalStore(self.path)
        self.assertTrue(store.dismiss(first))
        with mock.patch("os.replace",
                        side_effect=PermissionError("denied")):
            self.assertFalse(store.dismiss(identity))
        self.assertFalse(store.writable)
        self.assertEqual(store.last_error_code, CODE_WRITE_FAILED)
        self.assertTrue(store.is_dismissed(identity))
        # The old document is intact, not half-written.
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["identities"], [first])

    def test_construction_prune_is_skipped_when_nothing_can_be_persisted(self):
        blocker = self.root / "file-in-the-way"
        blocker.write_bytes(b"x")
        store = DismissalStore(blocker / "dismissals.json",
                               known_identities=[hex_id("known")])
        self.assertEqual(store.pruned_count, 0)
        self.assertEqual(store.last_error_code, CODE_PATH_UNWRITABLE)

    def test_failed_prune_write_rolls_memory_back(self):
        known, stale = hex_id("live"), hex_id("stale")
        seeded = DismissalStore(self.path)
        seeded.dismiss(known)
        seeded.dismiss(stale)
        before = self.path.read_bytes()
        with mock.patch("os.replace",
                        side_effect=PermissionError("denied")):
            store = DismissalStore(self.path, known_identities=[known])
        self.assertEqual(store.last_error_code, CODE_WRITE_FAILED)
        self.assertEqual(store.pruned_count, 0)
        self.assertEqual(store.identities(), (known, stale))
        self.assertEqual(self.path.read_bytes(), before)


class PruneAtConstructionTests(StoreTestCase):
    def test_prune_removes_identities_no_live_row_knows(self):
        known, stale = hex_id("live"), hex_id("stale")
        seeded = DismissalStore(self.path)
        seeded.dismiss(known)
        seeded.dismiss(stale)
        store = DismissalStore(self.path, known_identities=[known])
        self.assertEqual(store.pruned_count, 1)
        self.assertEqual(store.identities(), (known,))
        self.assertFalse(store.is_dismissed(stale))
        document = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(document["identities"], [known])

    def test_prune_keeps_every_identity_a_live_row_knows(self):
        known = [hex_id("live-%d" % index) for index in range(3)]
        seeded = DismissalStore(self.path)
        for identity in known:
            seeded.dismiss(identity)
        store = DismissalStore(self.path, known_identities=known * 2)
        self.assertEqual(store.pruned_count, 0)
        self.assertEqual(store.identities(), tuple(known))

    def test_prune_at_construction_survives_a_restart(self):
        known, stale = hex_id("kept"), hex_id("forgotten")
        seeded = DismissalStore(self.path)
        seeded.dismiss(known)
        seeded.dismiss(stale)
        DismissalStore(self.path, known_identities=[known])
        reopened = DismissalStore(self.path)
        self.assertEqual(reopened.identities(), (known,))
        self.assertFalse(reopened.is_dismissed(stale))

    def test_no_known_set_never_prunes(self):
        identity = hex_id("untouched")
        seeded = DismissalStore(self.path)
        seeded.dismiss(identity)
        store = DismissalStore(self.path)
        self.assertEqual(store.pruned_count, 0)
        self.assertTrue(store.is_dismissed(identity))

    def test_empty_known_set_is_refused_rather_than_wiping(self):
        identity = hex_id("survives-empty-set")
        seeded = DismissalStore(self.path)
        seeded.dismiss(identity)
        before = self.path.read_bytes()
        self.assert_code(CODE_EMPTY_KNOWN_SET, DismissalStore, self.path,
                         known_identities=())
        self.assert_code(CODE_EMPTY_KNOWN_SET, DismissalStore, self.path,
                         known_identities=frozenset())
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_known_sets_are_refused(self):
        for bad in ("a-single-string", b"bytes", 7,
                    [hex_id("x")] * (MAX_IDENTITIES + 1)):
            with self.subTest(bad=repr(bad)[:40]):
                self.assert_code(CODE_INVALID_KNOWN_SET, DismissalStore,
                                 self.path, known_identities=bad)
        for bad in ([None], [b"bytes"], [""]):
            with self.subTest(bad=repr(bad)):
                self.assert_code(CODE_INVALID_IDENTITY, DismissalStore,
                                 self.path, known_identities=bad)
        self.assert_code(CODE_IDENTITY_TOO_LONG, DismissalStore, self.path,
                         known_identities=["z" * 129])

    def test_prune_zero_is_a_no_op(self):
        identity = hex_id("panel-construction")
        seeded = DismissalStore(self.path)
        seeded.dismiss(identity)
        before = self.path.read_bytes()
        store = DismissalStore(self.path)
        self.assertEqual(store.prune(0), 0)
        self.assertTrue(store.is_dismissed(identity))
        self.assertEqual(self.path.read_bytes(), before)


class PruneNeverMidSessionTests(StoreTestCase):
    def test_prune_refuses_every_mutating_horizon(self):
        identity = hex_id("mid-session")
        store = DismissalStore(self.path)
        self.assertTrue(store.dismiss(identity))
        before = self.path.read_bytes()
        for horizon in (1, MAX_ENTRIES_OK, "2026-12-04T00:00:00Z",
                        frozenset({identity}), [identity]):
            with self.subTest(horizon=repr(horizon)[:40]):
                self.assert_code(CODE_PRUNE_MIDSESSION, store.prune, horizon)
        self.assertTrue(store.is_dismissed(identity))
        self.assertEqual(self.path.read_bytes(), before)

    def test_prune_rejects_a_non_horizon_argument(self):
        store = DismissalStore(self.path)
        for bad in (None, True, 1.5, -1, {"a": 1}):
            with self.subTest(bad=repr(bad)):
                self.assert_code(CODE_INVALID_HORIZON, store.prune, bad)

    def test_prune_rejects_an_unsafe_timestamp(self):
        store = DismissalStore(self.path)
        for bad in ("t" * 65, "2026\x00-12-04", "\ud800"):
            with self.subTest(bad=repr(bad)[:30]):
                self.assert_code(CODE_INVALID_HORIZON, store.prune, bad)

    def test_a_row_cannot_be_resurrected_between_render_and_click(self):
        identity = panel_identity("host:1")
        store = DismissalStore(self.path)
        panel = NotificationPanelModel(store)
        rows = snapshot(make_row("host:1"), make_row("host:2"))
        self.assertEqual(len(panel.render(rows).rows), 2)
        self.assertTrue(store.dismiss(identity))
        self.assertEqual([row.identity for row in panel.render(rows).rows],
                         [panel_identity("host:2")])
        # Every mid-session prune shape is refused, so the click's row stays
        # dismissed and the next render still hides it.
        for horizon in (1, "2026-12-04T00:00:00Z", frozenset({identity})):
            with self.assertRaises(DismissalStoreError):
                store.prune(horizon)
        self.assertEqual([row.identity for row in panel.render(rows).rows],
                         [panel_identity("host:2")])


class PanelIntegrationTests(StoreTestCase):
    def test_panel_model_consumes_the_store_and_hides_a_dismissed_row(self):
        store = DismissalStore(self.path)
        panel = NotificationPanelModel(store)
        rows = snapshot(make_row("host:1"), make_row("host:2"))
        self.assertEqual([row.identity for row in panel.render(rows).rows],
                         [panel_identity("host:1"), panel_identity("host:2")])
        self.assertTrue(panel.dismiss(panel_identity("host:1")))
        self.assertEqual([row.identity for row in panel.render(rows).rows],
                         [panel_identity("host:2")])

    def test_identity_not_title_keeps_a_same_title_row_visible(self):
        store = DismissalStore(self.path)
        panel = NotificationPanelModel(store)
        first = make_row("host:1", title="Same title")
        second = make_row("host:2", title="Same title")
        self.assertTrue(store.dismiss(panel_identity("host:1")))
        rendered = panel.render(snapshot(first, second)).rows
        self.assertEqual([row.identity for row in rendered],
                         [panel_identity("host:2")])

    def test_redelivered_notification_stays_dismissed_across_a_restart(self):
        identity = panel_identity("host:delivered")
        store = DismissalStore(self.path)
        self.assertTrue(store.dismiss(identity))
        reopened = DismissalStore(self.path)
        panel = NotificationPanelModel(reopened)
        rendered = panel.render(snapshot(make_row("host:delivered"))).rows
        self.assertEqual(rendered, ())

    def test_panel_construction_does_not_prune_mid_session_dismissals(self):
        store = DismissalStore(self.path)
        identity = panel_identity("host:kept")
        self.assertTrue(store.dismiss(identity))
        NotificationPanelModel(store)
        self.assertTrue(store.is_dismissed(identity))
        self.assertEqual(len(store), 1)


class BadgeReadStateTests(StoreTestCase):
    def test_badge_read_state_consumes_the_store_unchanged(self):
        dismissed = hex_id("badge-dismissed")
        visible = hex_id("badge-visible")
        store = DismissalStore(self.path)
        self.assertTrue(store.dismiss(dismissed))
        rows = [{"app_id": APP, "identity": dismissed},
                {"app_id": APP, "identity": visible}]
        rendered = [dict(row) for row in rows]
        self.assertIs(store.is_read(dismissed), True)
        self.assertIs(store.is_read(visible), False)
        # Passed as read_state with no adapter, the badge drops the read row.
        self.assertEqual(badge_unread_total(rows, rendered, store), 1)
        self.assertEqual(len(store), 1)

    def test_badge_read_state_does_not_mutate_the_store(self):
        dismissed = hex_id("badge-stable")
        store = DismissalStore(self.path)
        store.dismiss(dismissed)
        identities = store.identities()
        status, writable = store.status, store.writable
        before = self.path.read_bytes()
        rows = [{"app_id": APP, "identity": dismissed}]
        badge_unread_total(rows, rows, store)
        self.assertEqual(store.identities(), identities)
        self.assertEqual((store.status, store.writable), (status, writable))
        self.assertEqual(self.path.read_bytes(), before)

    def test_an_unknown_identity_is_not_read(self):
        store = DismissalStore(self.path)
        self.assertIs(store.is_read(hex_id("never-dismissed")), False)

    def test_a_damaged_store_never_claims_rows_are_read(self):
        self.write_raw(b"broken")
        store = DismissalStore(self.path)
        self.assert_code(CODE_STORE_DEGRADED, store.is_read, hex_id("x"))

    def test_badge_model_imports_the_store_when_it_is_present(self):
        try:
            from canopy_features.notifications.badge_model import (
                build_badge,
            )
        except ImportError:
            self.skipTest("badge_model (#955) is not on this trunk")
        dismissed = hex_id("real-badge-dismissed")
        visible = hex_id("real-badge-visible")
        store = DismissalStore(self.path)
        store.dismiss(dismissed)
        rows = ({"app_id": APP, "identity": dismissed},
                {"app_id": APP, "identity": visible})
        view = build_badge(rows, rows, read_state=store)
        self.assertEqual(view.total, 1)


class CodecAndPathTests(StoreTestCase):
    def test_encode_decode_round_trip(self):
        identities = [hex_id("codec-%d" % index) for index in range(4)]
        raw = encode_document(identities)
        self.assertEqual(decode_document(raw), tuple(identities))
        self.assertTrue(raw.endswith(b"\n"))

    def test_encode_refuses_more_than_the_bound(self):
        self.assert_code(CODE_STORE_FULL, encode_document,
                         ["x" * 64] * (MAX_IDENTITIES + 1))

    def test_encode_refuses_entries_decode_would_reject(self):
        self.assert_code(CODE_INVALID_IDENTITY, encode_document, ["", "ok"])
        self.assert_code(CODE_INVALID_IDENTITY, encode_document, [5])
        self.assert_code(CODE_IDENTITY_TOO_LONG, encode_document,
                         ["z" * 129])
        self.assert_code(CODE_INVALID_ARGUMENT, encode_document,
                         ["same", "same"])

    def test_decode_rejects_non_bytes_and_empty_documents(self):
        for bad in (None, "text", b"", b" ", bytearray(b"{}")):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(DismissalStoreError) as caught:
                    decode_document(bad)
                self.assertEqual(caught.exception.code, CODE_CORRUPT_DOCUMENT)

    def test_default_store_path_honours_an_absolute_xdg_state_home(self):
        base = str(self.root / "xdg")
        self.assertEqual(default_store_path(env={"XDG_STATE_HOME": base},
                                            home=str(self.root)),
                         Path(base) / "canopy" / "notifications"
                         / "dismissals.json")

    def test_default_store_path_falls_back_to_the_home_directory(self):
        home = str(self.root / "home")
        self.assertEqual(default_store_path(env={"XDG_STATE_HOME": "rel"},
                                            home=home),
                         Path(home) / ".local" / "state" / "canopy"
                         / "notifications" / "dismissals.json")

    def test_invalid_paths_are_refused(self):
        for bad in ("", b"bytes-path", "nul\x00path", 5, object()):
            with self.subTest(bad=repr(bad)[:30]):
                self.assert_code(CODE_INVALID_PATH, DismissalStore, bad)

    def test_dismiss_metadata_is_refused_rather_than_ignored(self):
        store = DismissalStore(self.path)
        identity = hex_id("metadata")
        self.assert_code(CODE_INVALID_ARGUMENT, store.dismiss, identity,
                         sequence=1)
        self.assert_code(CODE_INVALID_ARGUMENT, store.dismiss, identity,
                         timestamp="2026-12-04T00:00:00Z")
        self.assertEqual(len(store), 0)


if __name__ == "__main__":
    unittest.main()
