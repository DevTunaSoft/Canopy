"""One end-to-end sentence for the notification chain, with real objects.

The chain landed in pieces, each proven alone: the panel model (#915), the
badge projection (#955), the durable dismissal store, the tick (#1014), the
service (#1027) and the staleness repair (#1032). Nothing drove the sentence a
user actually sees:

    a notification arrives -> it is in the centre and in the dock badge ->
    the user dismisses it -> the centre loses the row, the badge decrements,
    the dismissal document on disk names it, and a restart does not bring it
    back.

This module walks that sentence once, in five stages, over real temp
directories:

1. two deliveries: centre 2, badge 2, document 2;
2. dismiss one: centre 1, badge 1, document 1, store names exactly that one;
3. restart (new store, new panel, new service, same paths): the row stays
   gone, the badge stays 1, and the identical document is not rewritten;
4. dismiss the last one: centre empty, badge 0, a valid zero-count document
   (not an absent file);
5. the failure mode: an unwritable store must leave the row visible and must
   not decrement the badge, because the dismissal never persisted.

No store and no writer is mocked. ``DismissalStore`` is the real class over a
real path. ``BadgeService`` and ``tick`` are the real classes. The only
substitution is the path: the host's ``(document, path)`` writer writes into
this test's temp runtime directory instead of ``$XDG_RUNTIME_DIR``, using the
tick's own ``document_bytes`` serialisation and the document writer's
identical-bytes rule. The #1006 document module is not on this branch (it is
not in this stack); the service only ever calls an injected writer, so this is
the seam the host owns.

Run:

    python -m unittest tests.test_c100_badge_dismissal_integration -v
"""
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from canopy_features.notifications.badge_service import (
    REASON_UNCHANGED,
    BadgeService,
)
from canopy_features.notifications.badge_tick import document_bytes
from canopy_features.notifications.dismissal_store import (
    DismissalStore,
    decode_document,
    notification_identity,
)
from canopy_features.notifications.panel_model import (
    STATUS_OK,
    NotificationPanelModel,
    panel_identity,
)

# The eight keys one badge document carries, and exactly what the watcher reads.
DOCUMENT_KEYS = frozenset((
    "status", "reason", "status_line", "total", "counts", "breakdown",
    "unrendered", "notices",
))

HEX64 = re.compile(r"[0-9a-f]{64}\Z")

APP_A = "org.kde.dolphin"
APP_B = "org.kde.kate"
ID_A = "host-events:app.catalog.changed:7"
ID_B = "host-events:app.catalog.changed:8"
TITLE_A = "Application catalogue updated"
TITLE_B = "Archive ready"
BODY_A = "Three applications changed"
BODY_B = "The archive finished"
TOPIC = "app.catalog.changed"
DOCUMENT_FILENAME = "canopy-classic-notification-badges.json"


def _rows():
    """Two host deliveries, newest first, exactly as the snapshot carries them."""
    return [
        {"id": ID_A, "title": TITLE_A, "body": BODY_A,
         "source": APP_A, "topic": TOPIC},
        {"id": ID_B, "title": TITLE_B, "body": BODY_B,
         "source": APP_B, "topic": TOPIC},
    ]


def _snapshot(rows):
    return {"source": "host-events", "records": list(rows)}


def _badge_rows(rows):
    """The dock's input rows: the panel's own identity plus the app id."""
    return [
        {"app_id": row["source"],
         "identity": panel_identity(row["id"]),
         "urgency": "normal"}
        for row in rows
    ]


class _DocumentWriter:
    """The host's real ``(document, path)`` writer over a temp runtime dir.

    It serialises with the tick's production ``document_bytes`` and applies the
    document writer's rule: identical bytes on disk are adopted, not rewritten.
    It is real file I/O with a real atomic replace, not a mock; only the path
    differs from production.
    """

    def __init__(self):
        self.calls = 0
        self.replaced = 0
        self.documents = []

    def __call__(self, document, path):
        self.calls += 1
        self.documents.append(document)
        data = document_bytes(document)
        target = Path(path)
        try:
            existing = target.read_bytes()
        except FileNotFoundError:
            existing = None
        if existing == data:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=".badges-", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, str(target))
            temporary = ""
            self.replaced += 1
        finally:
            if temporary:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass


class BadgeDismissalIntegrationTest(unittest.TestCase):
    """The whole sentence, once, with the real classes."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="canopy-badge-e2e-"))
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        self.store_path = (self.root / "state" / "canopy"
                           / "notifications" / "dismissals.json")
        self.badge_path = self.run_dir / DOCUMENT_FILENAME

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    # -- helpers ---------------------------------------------------------
    def _new_store(self, path=None):
        return DismissalStore(self.store_path if path is None else path)

    def _new_panel(self, store):
        return NotificationPanelModel(store)

    def _new_service(self, writer, path=None):
        return BadgeService(
            clock=lambda: "2026-12-04T00:00:00Z",
            writer=writer,
            path=self.badge_path if path is None else path)

    def _refresh(self, service, store, rows=None):
        return service.refresh(_badge_rows(_rows() if rows is None else rows),
                               store)

    def _badge_document(self, path=None):
        target = self.badge_path if path is None else path
        return json.loads(target.read_text(encoding="ascii"))

    def _store_document(self, path=None):
        target = self.store_path if path is None else path
        return json.loads(target.read_bytes().decode("utf-8"))

    def _summaries(self, view):
        return [row.summary for row in view.rows]

    def _identities(self, view):
        return {row.identity for row in view.rows}

    # -- the sentence ----------------------------------------------------
    def test_notification_arrives_is_dismissed_and_survives_restart(self):
        rows = _rows()
        identity_a = panel_identity(ID_A)
        identity_b = panel_identity(ID_B)

        # Stage 1: two rows arrive; the centre and the badge say two.
        store = self._new_store()
        panel = self._new_panel(store)
        writer = _DocumentWriter()
        service = self._new_service(writer)

        view = panel.render(_snapshot(rows))
        self.assertEqual(len(view.rows), 2, "the centre must show both rows")
        self.assertEqual(view.status, STATUS_OK)
        self.assertFalse(view.degraded)
        self.assertEqual(set(self._identities(view)),
                         {identity_a, identity_b})
        self.assertEqual(self._summaries(view), [TITLE_A, TITLE_B])

        result = self._refresh(service, store, rows)
        self.assertEqual(result.outcome, "written")
        self.assertEqual(result.written, 1)
        self.assertIsNone(result.failure)
        self.assertTrue(self.badge_path.is_file(),
                        "the first refresh must publish a document")

        document = self._badge_document()
        self.assertEqual(set(document), DOCUMENT_KEYS)
        self.assertEqual(document["status"], "ok")
        self.assertEqual(document["total"], 2)
        self.assertEqual(document["counts"], {APP_A: 1, APP_B: 1})
        self.assertEqual(
            {entry["app_id"] for entry in document["breakdown"]},
            {APP_A, APP_B})
        self.assertEqual(document["unrendered"], 0)
        self.assertEqual(document["total"], len(view.rows),
                         "the badge and the centre must agree on two")

        # Stage 2: dismiss one. Centre 1, badge 1, disk 1, store names one.
        self.assertTrue(panel.dismiss(identity_a),
                        "dismissing a healthy store must persist")
        self.assertTrue(store.is_dismissed(identity_a))
        self.assertFalse(store.is_dismissed(identity_b),
                         "the other row must not be dismissed")
        self.assertEqual([entry.identity for entry in store.entries()],
                         [identity_a])
        self.assertEqual(len(store), 1)

        dismissal_bytes = self.store_path.read_bytes()
        decoded = decode_document(dismissal_bytes)
        self.assertEqual(decoded.status, "ok")
        self.assertEqual([entry.identity for entry in decoded.entries],
                         [identity_a])
        stored = self._store_document()
        self.assertEqual(stored["version"], 1)
        self.assertEqual([entry["id"] for entry in stored["entries"]],
                         [identity_a])
        self.assertNotIn(identity_b,
                         [entry["id"] for entry in stored["entries"]])

        view = panel.render(_snapshot(rows))
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(self._identities(view), {identity_b})
        self.assertEqual(self._summaries(view), [TITLE_B])
        self.assertNotIn(TITLE_A, self._summaries(view))

        result = self._refresh(service, store, rows)
        self.assertEqual(result.outcome, "written")
        self.assertEqual(result.reason, "dismissal")
        self.assertEqual(result.written, 1)
        document = self._badge_document()
        self.assertEqual(document["total"], 1)
        self.assertEqual(document["counts"], {APP_B: 1})
        self.assertEqual([entry["app_id"] for entry in document["breakdown"]],
                         [APP_B])
        self.assertNotIn(APP_A, document["counts"])
        self.assertEqual(document["total"], len(view.rows))

        # Stage 3: a restart. New store, panel and service over the same paths.
        restarted_store = self._new_store()
        self.assertEqual(restarted_store.status, "ok")
        self.assertTrue(restarted_store.writable)
        self.assertEqual(len(restarted_store), 1)
        restarted_panel = self._new_panel(restarted_store)
        self.assertTrue(restarted_store.is_dismissed(identity_a))

        view = restarted_panel.render(_snapshot(rows))
        self.assertEqual(len(view.rows), 1,
                         "a dismissed row must not return after a restart")
        self.assertEqual(self._identities(view), {identity_b})
        self.assertNotIn(TITLE_A, self._summaries(view))

        before = self.badge_path.read_bytes()
        before_stat = self.badge_path.stat()
        restarted_writer = _DocumentWriter()
        restarted_service = self._new_service(restarted_writer)

        result = self._refresh(restarted_service, restarted_store, rows)
        self.assertEqual(result.written, 1,
                         "the fresh service offers the document again")
        self.assertEqual(restarted_writer.calls, 1)
        self.assertEqual(restarted_writer.replaced, 0,
                         "an identical document must not be rewritten")
        self.assertEqual(self.badge_path.read_bytes(), before)
        after_stat = self.badge_path.stat()
        self.assertEqual(after_stat.st_size, before_stat.st_size)
        self.assertEqual(after_stat.st_mtime_ns, before_stat.st_mtime_ns)
        if before_stat.st_ino and after_stat.st_ino:
            self.assertEqual(after_stat.st_ino, before_stat.st_ino)

        document = self._badge_document()
        self.assertEqual(document["total"], 1)
        self.assertEqual(document["counts"], {APP_B: 1})
        self.assertEqual(document["total"], len(view.rows))

        result = self._refresh(restarted_service, restarted_store, rows)
        self.assertEqual(result.outcome, "skipped")
        self.assertEqual(result.reason, REASON_UNCHANGED)
        self.assertEqual(result.attempted, 0)
        self.assertEqual(restarted_writer.calls, 1,
                         "a second identical refresh must not call the writer")
        self.assertEqual(self._badge_document()["total"], 1)

        # Stage 4: dismiss the last row. Empty centre, zero badge, zero document.
        self.assertTrue(restarted_panel.dismiss(identity_b))
        view = restarted_panel.render(_snapshot(rows))
        self.assertEqual(view.rows, ())
        self.assertEqual(view.status, STATUS_OK)
        self.assertFalse(view.degraded)
        self.assertEqual(view.status_line, "")

        result = self._refresh(restarted_service, restarted_store, rows)
        self.assertEqual(result.outcome, "written")
        self.assertEqual(result.reason, "dismissal")
        document = self._badge_document()
        self.assertEqual(set(document), DOCUMENT_KEYS)
        self.assertEqual(document["status"], "ok",
                         "zero rows is a normal state, not an absent document")
        self.assertEqual(document["reason"], "none")
        self.assertEqual(document["total"], 0)
        self.assertEqual(document["counts"], {})
        self.assertEqual(document["breakdown"], [])
        self.assertEqual(document["status_line"], "")
        self.assertTrue(self.badge_path.is_file(),
                        "a zero count is a document, not a deleted file")
        self.assertEqual(document["total"], len(view.rows))
        self.assertEqual(len(restarted_store), 2)

        # Stage 5: the store cannot save. The row must stay visible, and the
        # badge must not decrement for a dismissal that never persisted.
        blocked_store_path = (self.root / "blocked" / "canopy"
                              / "notifications" / "dismissals.json")
        blocked_store_path.parent.mkdir(parents=True)
        blocked_store = self._new_store(blocked_store_path)
        self.assertEqual(blocked_store.status, "missing")
        self.assertTrue(blocked_store.writable)
        blocked_panel = self._new_panel(blocked_store)

        view = blocked_panel.render(_snapshot(rows))
        self.assertEqual(len(view.rows), 2)
        self.assertFalse(view.degraded)

        # Occupy the document path with a directory: the real store's atomic
        # replace cannot land, so the save fails without any injected writer.
        os.mkdir(str(blocked_store_path))
        refused = blocked_panel.dismiss(identity_a)
        self.assertFalse(refused,
                         "a dismissal that did not persist must report False")
        self.assertFalse(blocked_store.is_dismissed(identity_a))
        self.assertEqual(len(blocked_store), 0)
        self.assertNotEqual(blocked_store.last_error, "")

        view = blocked_panel.render(_snapshot(rows))
        self.assertEqual(len(view.rows), 2,
                         "a failed dismissal must not hide the row")
        self.assertIn(TITLE_A, self._summaries(view))
        self.assertFalse(view.degraded,
                         "a healthy store whose save failed is not read-only")

        blocked_writer = _DocumentWriter()
        blocked_badge_path = self.root / "run-blocked" / DOCUMENT_FILENAME
        blocked_service = self._new_service(blocked_writer, blocked_badge_path)
        result = self._refresh(blocked_service, blocked_store, rows)
        self.assertEqual(result.outcome, "written")
        blocked_document = self._badge_document(blocked_badge_path)
        self.assertEqual(blocked_document["total"], 2,
                         "the badge must not decrement without a dismissal")
        self.assertEqual(blocked_document["counts"], {APP_A: 1, APP_B: 1})
        self.assertEqual(blocked_document["total"], len(view.rows))

    # -- the seam that was closed ----------------------------------------
    def test_store_identity_helper_matches_the_panel(self):
        """Pin that the store and the panel now share one identity.

        This test used to assert the opposite: the panel remembered
        ``panel_identity(host id)`` while the durable store published a digest
        of ``(app, summary, body, timestamp, sequence)``. A host that dismissed
        with the store's own helper wrote a perfectly valid decision the panel
        never honoured, so the dismissed row returned.

        The split is gone — ``notification_identity(host_id)`` now delegates
        straight to ``panel_identity`` and refuses an unidentifiable id instead
        of inventing a fallback digest. What matters is no longer that the two
        agree by accident, but that the *outcome* is one: a dismissal written
        with the store's helper hides the row in the panel.
        """
        panel_id = panel_identity(ID_A)
        store_id = notification_identity(ID_A)
        self.assertRegex(panel_id, HEX64)
        self.assertEqual(
            panel_id, store_id,
            "the panel and the store must share one dismissal identity")
        self.assertIsNone(notification_identity(""),
                          "an id that cannot identify a notification is refused, "
                          "never replaced by a fallback digest")

        store = self._new_store()
        self.assertTrue(store.dismiss(store_id))
        self.assertTrue(store.is_dismissed(store_id))

        panel = self._new_panel(store)
        view = panel.render(_snapshot(_rows()))
        self.assertEqual(
            len(view.rows), 1,
            "a dismissal keyed by the store's helper must hide the row")
        self.assertEqual(self._identities(view), {panel_identity(ID_B)})

        self.assertTrue(panel.dismiss(panel_identity(ID_B)))
        view = panel.render(_snapshot(_rows()))
        self.assertEqual(len(view.rows), 0,
                         "a panel dismissal and a store dismissal are one act")


if __name__ == "__main__":
    unittest.main()
