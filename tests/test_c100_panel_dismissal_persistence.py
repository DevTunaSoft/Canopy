"""Restart acceptance for a dismissed notification row.

The panel model joins one host snapshot with one dismissal store handle.
These tests drive the real :class:`DismissalStore` over a real temporary
directory, so "restart" means exactly what it says: the first model is dropped
and a second model is constructed over a store opened on the same file.

The badge is not described as sharing the store; it is asked. Every count
assertion goes through ``badge_model.build_badge`` with the model's own store
as ``read_state=``.

Run::

    python -m unittest tests.test_c100_panel_dismissal_persistence -v
"""
import tempfile
import unittest
from pathlib import Path

from canopy_features.notifications.badge_model import build_badge
from canopy_features.notifications.dismissal_store import (
    CODE_CORRUPT_DOCUMENT,
    CODE_PATH_UNWRITABLE,
    CODE_STORE_FULL,
    STATUS_CORRUPT,
    STATUS_MISSING,
    DismissalStore,
)
from canopy_features.notifications.panel_model import (
    STATUS_OK,
    STATUS_READ_ONLY,
    STATUS_UNAVAILABLE,
    NotificationPanelModel,
    PanelDismissalRefused,
    panel_identity,
)

APP = "host-events"
TOPIC = "app.catalog.changed"
TITLE = "Application catalogue updated"
BODY = "Three applications changed"


def make_row(row_id, **overrides):
    row = {"id": row_id, "title": TITLE, "body": BODY, "source": APP,
           "topic": TOPIC}
    row.update(overrides)
    return row


def snapshot(*rows):
    return {"source": APP, "records": list(rows)}


def identity_of(row_id):
    return panel_identity(row_id)


def badge_rows(*row_ids):
    return tuple({"app_id": APP, "identity": identity_of(row_id),
                  "urgency": "normal"} for row_id in row_ids)


class MemoryStore:
    """The narrow handle, with a way for a test to forget a decision."""

    def __init__(self, dismissed=(), *, status="ok", writable=True,
                 last_error_code=""):
        self._dismissed = set(dismissed)
        self.status = status
        self.writable = writable
        self.last_error_code = last_error_code

    def prune(self, older_than):
        return 0

    def is_dismissed(self, identity):
        return identity in self._dismissed

    def dismiss(self, identity, *, sequence=None, timestamp=None):
        self._dismissed.add(identity)
        return True

    def forget(self, identity):
        self._dismissed.discard(identity)


class StoreTestCase(unittest.TestCase):
    """A fresh temporary directory and one store path per test."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "dismissals.json"

    def open_store(self, **kwargs):
        return DismissalStore(self.path, **kwargs)

    def open_model(self, store=None, **kwargs):
        return NotificationPanelModel(
            self.open_store() if store is None else store, **kwargs)


class RestartPersistenceTests(StoreTestCase):
    def test_a_dismissed_row_stays_hidden_after_a_restart(self):
        first = self.open_model()
        self.assertTrue(first.dismiss(identity_of("a")))

        restarted = self.open_model()
        view = restarted.render(snapshot(make_row("a")))
        self.assertEqual(view.rows, ())
        self.assertEqual(view.status, STATUS_OK)

    def test_only_the_dismissed_rows_stay_hidden_after_a_restart(self):
        first = self.open_model()
        first.dismiss(identity_of("b"))

        restarted = self.open_model()
        view = restarted.render(snapshot(make_row("a"), make_row("b"),
                                         make_row("c")))
        self.assertEqual([row.identity for row in view.rows],
                         [identity_of("a"), identity_of("c")])

    def test_dismissing_everything_survives_a_restart(self):
        first = self.open_model()
        rows = snapshot(make_row("a"), make_row("b"), make_row("c"))
        for row_id in ("a", "b", "c"):
            self.assertTrue(first.dismiss(identity_of(row_id)))

        restarted = self.open_model()
        view = restarted.render(rows)
        self.assertEqual(view.rows, ())
        self.assertEqual(view.status, STATUS_OK)
        self.assertEqual(view.status_line, "")

    def test_a_restart_without_a_dismissal_returns_every_row(self):
        self.open_model()

        restarted = self.open_model()
        view = restarted.render(snapshot(make_row("a"), make_row("b")))
        self.assertEqual(len(view.rows), 2)

    def test_a_restart_does_not_write_a_document_for_nothing(self):
        model = self.open_model()
        model.render(snapshot(make_row("a")))
        self.assertFalse(self.path.exists())

    def test_the_store_reports_the_same_decision_after_a_restart(self):
        first = self.open_model()
        first.dismiss(identity_of("a"))

        restarted = self.open_model()
        self.assertTrue(restarted.store.is_dismissed(identity_of("a")))
        self.assertFalse(restarted.store.is_dismissed(identity_of("b")))


class UndoReturnsTheRowTests(StoreTestCase):
    def test_a_forgotten_dismissal_returns_the_row_on_the_next_render(self):
        store = MemoryStore()
        model = NotificationPanelModel(store)
        rows = snapshot(make_row("a"), make_row("b"))
        self.assertTrue(model.dismiss(identity_of("a")))
        self.assertEqual([row.identity for row in model.visible_rows(rows)],
                         [identity_of("b")])

        store.forget(identity_of("a"))
        self.assertEqual([row.identity for row in model.visible_rows(rows)],
                         [identity_of("a"), identity_of("b")])

    def test_a_construction_prune_returns_an_undone_row(self):
        first = self.open_model()
        first.dismiss(identity_of("a"))
        first.dismiss(identity_of("b"))

        # The live snapshot still knows only ``b``; ``a`` was undone.
        pruned = self.open_store(known_identities=[identity_of("b")])
        model = NotificationPanelModel(pruned)
        view = model.render(snapshot(make_row("a"), make_row("b")))
        self.assertEqual([row.identity for row in view.rows],
                         [identity_of("a")])

    def test_the_model_keeps_no_cache_of_its_own_refusal(self):
        store = MemoryStore()
        model = NotificationPanelModel(store)
        rows = snapshot(make_row("a"))
        self.assertTrue(model.dismiss(identity_of("a")))
        self.assertEqual(model.visible_rows(rows), ())

        # Only the handle's answer matters: a second model over the same
        # instance sees the same decision, with no cache in between.
        self.assertEqual(NotificationPanelModel(store).visible_rows(rows), ())


class StoreAbsentTests(StoreTestCase):
    def test_a_model_without_a_store_renders_every_row(self):
        view = NotificationPanelModel().render(
            snapshot(make_row("a"), make_row("b")))
        self.assertEqual([row.identity for row in view.rows],
                         [identity_of("a"), identity_of("b")])

    def test_a_model_without_a_store_offers_no_dismissal(self):
        view = NotificationPanelModel().render(snapshot(make_row("a")))
        self.assertFalse(view.rows[0].dismiss_available)
        self.assertEqual(view.status, STATUS_UNAVAILABLE)
        self.assertTrue(view.status_line)

    def test_a_model_without_a_store_refuses_a_dismissal_quietly(self):
        model = NotificationPanelModel()
        self.assertFalse(model.dismiss(identity_of("a")))
        self.assertEqual(len(model.visible_rows(snapshot(make_row("a")))), 1)

    def test_the_store_property_is_none_without_a_store(self):
        self.assertIsNone(NotificationPanelModel().store)

    def test_no_store_means_no_file_is_ever_created(self):
        NotificationPanelModel().render(snapshot(make_row("a")))
        self.assertFalse(self.path.exists())


class StoreFailureTests(StoreTestCase):
    def _corrupt_store(self):
        self.path.write_bytes(b"{not json at all")
        return self.open_store()

    def test_a_corrupt_store_keeps_every_row_visible(self):
        store = self._corrupt_store()
        self.assertEqual(store.status, STATUS_CORRUPT)
        view = NotificationPanelModel(store).render(
            snapshot(make_row("a"), make_row("b")))
        self.assertEqual(len(view.rows), 2)
        self.assertTrue(view.degraded)

    def test_a_corrupt_store_refuses_loudly_and_keeps_the_row(self):
        store = self._corrupt_store()
        model = NotificationPanelModel(store)
        rows = snapshot(make_row("a"))
        with self.assertRaises(PanelDismissalRefused) as caught:
            model.dismiss(identity_of("a"))
        self.assertEqual(caught.exception.code, CODE_CORRUPT_DOCUMENT)
        self.assertEqual(len(model.visible_rows(rows)), 1)

    def test_a_full_store_refuses_loudly_and_keeps_the_new_row(self):
        store = self.open_store(max_identities=1)
        model = NotificationPanelModel(store)
        self.assertTrue(model.dismiss(identity_of("a")))

        with self.assertRaises(PanelDismissalRefused) as caught:
            model.dismiss(identity_of("b"))
        self.assertEqual(caught.exception.code, CODE_STORE_FULL)
        view = model.render(snapshot(make_row("a"), make_row("b")))
        self.assertEqual([row.identity for row in view.rows],
                         [identity_of("b")])

    def test_an_unwritable_store_refuses_loudly_and_keeps_the_row(self):
        blocker = Path(self._tmp.name) / "blocker"
        blocker.write_bytes(b"not a directory")
        store = DismissalStore(blocker / "dismissals.json")
        self.assertFalse(store.writable)
        model = NotificationPanelModel(store)
        rows = snapshot(make_row("a"))

        with self.assertRaises(PanelDismissalRefused) as caught:
            model.dismiss(identity_of("a"))
        self.assertEqual(caught.exception.code, CODE_PATH_UNWRITABLE)
        view = model.render(rows)
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(view.status, STATUS_READ_ONLY)

    def test_a_named_refusal_is_not_hidden_by_the_next_render(self):
        store = self._corrupt_store()
        model = NotificationPanelModel(store)
        rows = snapshot(make_row("a"))
        with self.assertRaises(PanelDismissalRefused):
            model.dismiss(identity_of("a"))
        self.assertEqual([row.identity for row in model.visible_rows(rows)],
                         [identity_of("a")])

    def test_an_unnamed_store_failure_returns_false_and_keeps_the_row(self):
        class ExplodingStore(MemoryStore):
            def dismiss(self, identity, *, sequence=None, timestamp=None):
                raise OSError("disk on fire")

        model = NotificationPanelModel(ExplodingStore())
        rows = snapshot(make_row("a"))
        self.assertFalse(model.dismiss(identity_of("a")))
        self.assertEqual(len(model.visible_rows(rows)), 1)

    def test_a_raising_read_shows_every_row(self):
        class UnreadableStore(MemoryStore):
            def is_dismissed(self, identity):
                raise OSError("read exploded")

        model = NotificationPanelModel(UnreadableStore())
        view = model.render(snapshot(make_row("a"), make_row("b")))
        self.assertEqual(len(view.rows), 2)


class BadgeParityTests(StoreTestCase):
    def test_the_badge_takes_the_model_store_instance(self):
        store = self.open_store()
        model = NotificationPanelModel(store)
        self.assertIs(model.store, store)
        self.assertIsInstance(model.store, DismissalStore)

    def test_the_badge_total_matches_the_panel_after_a_dismissal(self):
        model = self.open_model()
        rows = snapshot(make_row("a"), make_row("b"), make_row("c"))
        self.assertTrue(model.dismiss(identity_of("b")))

        visible = model.visible_rows(rows)
        badge = build_badge(badge_rows("a", "b", "c"), visible,
                            read_state=model.store)
        self.assertEqual(badge.total, len(visible))
        self.assertEqual(badge.total, 2)

    def test_the_badge_and_the_panel_agree_when_everything_is_dismissed(self):
        model = self.open_model()
        for row_id in ("a", "b"):
            model.dismiss(identity_of(row_id))

        visible = model.visible_rows(snapshot(make_row("a"), make_row("b")))
        badge = build_badge(badge_rows("a", "b"), visible,
                            read_state=model.store)
        self.assertEqual(visible, ())
        self.assertEqual(badge.total, 0)
        self.assertEqual(badge.status, "ok")

    def test_a_different_store_instance_disagrees_with_the_panel(self):
        model = self.open_model()
        model.dismiss(identity_of("a"))
        rows = snapshot(make_row("a"), make_row("b"))
        visible = model.visible_rows(rows)

        same = build_badge(badge_rows("a", "b"), visible,
                           read_state=model.store)
        # A store opened elsewhere knows nothing about the panel's decision;
        # it marks the one visible row read, and the badge follows it.
        other_store = DismissalStore(Path(self._tmp.name) / "other.json")
        other_store.dismiss(identity_of("b"))
        other = build_badge(badge_rows("a", "b"), visible,
                            read_state=other_store)
        self.assertEqual(same.total, 1)
        self.assertEqual(other.total, 0)

    def test_the_badge_agrees_with_the_panel_after_a_restart(self):
        first = self.open_model()
        first.dismiss(identity_of("a"))

        restarted = self.open_model()
        visible = restarted.visible_rows(snapshot(make_row("a"),
                                                  make_row("b")))
        badge = build_badge(badge_rows("a", "b"), visible,
                            read_state=restarted.store)
        self.assertEqual(badge.total, 1)


class RedeliveryTests(StoreTestCase):
    def test_a_redelivered_identity_stays_dismissed(self):
        model = self.open_model()
        model.dismiss(identity_of("a"))

        redelivered = make_row("a", title="Updated title", body="New body")
        self.assertEqual(model.visible_rows(snapshot(redelivered)), ())

    def test_a_redelivered_identity_stays_dismissed_after_a_restart(self):
        self.open_model().dismiss(identity_of("a"))

        restarted = self.open_model()
        self.assertEqual(
            restarted.visible_rows(snapshot(make_row("a"))), ())

    def test_the_same_title_under_a_new_identity_returns(self):
        model = self.open_model()
        model.dismiss(identity_of("a"))

        view = model.render(snapshot(make_row("a"), make_row("a2")))
        self.assertEqual([row.identity for row in view.rows],
                         [identity_of("a2")])


class PersistenceContractTests(StoreTestCase):
    def test_construction_does_not_create_the_document(self):
        store = self.open_store()
        self.assertEqual(store.status, STATUS_MISSING)
        self.assertFalse(self.path.exists())

    def test_the_default_prune_horizon_forgets_nothing(self):
        first = self.open_model()
        first.dismiss(identity_of("a"))

        second = self.open_model()
        self.assertEqual(second.store.pruned_count, 0)
        self.assertEqual(second.visible_rows(snapshot(make_row("a"))), ())

    def test_the_document_holds_no_notification_text(self):
        model = self.open_model()
        model.dismiss(identity_of("a"))
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn(TITLE, raw)
        self.assertNotIn(BODY, raw)
        self.assertIn(identity_of("a"), raw)


if __name__ == "__main__":
    unittest.main()
