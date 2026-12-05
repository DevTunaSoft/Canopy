"""Contract tests for the pure notification panel model.

The model joins one host snapshot with one dismissal store handle. Every test
uses an in-memory fake handle, so no test reads the real state file, opens a
file, starts a daemon or touches QML. Run:

    python -m unittest tests.test_c100_notification_panel_model -v
"""
import hashlib
import json
import re
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

from canopy_features.notifications.panel_model import (
    MAX_APP_CHARS,
    MAX_BODY_CHARS,
    MAX_ROWS,
    MAX_SUMMARY_CHARS,
    MAX_TOPIC_CHARS,
    REASON_IDENTITY_UNAVAILABLE,
    REASON_MALFORMED_ROW,
    REASON_NONE,
    REASON_STORE_DEGRADED,
    STATUS_CORRUPT,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_OVERSIZED,
    STATUS_READ_ONLY,
    STATUS_UNAVAILABLE,
    STATUS_UNREADABLE,
    STATUS_UNSUPPORTED_VERSION,
    STATUS_LINES,
    NotificationPanelModel,
    PanelModelError,
    panel_identity,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "canopy_features" / "notifications"
          / "panel_model.py").read_text(encoding="utf-8")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")

TOPIC = "app.catalog.changed"
SOURCE_NAME = "host-events"
TITLE = "Application catalogue updated"
BODY = "Three applications changed"


def make_row(**overrides):
    row = {"id": "host-events:app.catalog.changed:7", "title": TITLE,
           "body": BODY, "source": SOURCE_NAME, "topic": TOPIC}
    row.update(overrides)
    return row


def snapshot(*rows):
    return {"source": SOURCE_NAME, "records": list(rows)}


class FakeStore:
    """The narrow handle: five members, no I/O, every call recorded."""

    def __init__(self, dismissed=(), *, status=STATUS_OK, writable=True,
                 fail_on=()):
        self._dismissed = set(dismissed)
        self.status = status
        self.writable = writable
        self._fail_on = set(fail_on)
        self.prune_calls = []
        self.dismiss_calls = []
        self.is_dismissed_calls = []

    def prune(self, older_than):
        self.prune_calls.append(older_than)
        if "prune" in self._fail_on:
            raise OSError("prune exploded")
        return 0

    def is_dismissed(self, identity):
        self.is_dismissed_calls.append(identity)
        if "is_dismissed" in self._fail_on:
            raise OSError("read exploded")
        return identity in self._dismissed

    def dismiss(self, identity, *, sequence=None, timestamp=None):
        self.dismiss_calls.append((identity, sequence, timestamp))
        if "dismiss" in self._fail_on:
            raise OSError("write exploded")
        self._dismissed.add(identity)
        return True


# The identity contract, restated here so the tests never ask the module what
# to expect: sha256 over the UTF-8 domain tag, the byte length of the id in
# ASCII decimal, a ":" separator and the id bytes.
IDENTITY_DOMAIN = b"canopy.notification.panel.v1\x00"


def expected_identity(row_id):
    """Return the 64-hex identity the contract specifies for ``row_id``.

    Derived with :mod:`hashlib` from the documented framing, not by calling
    :func:`panel_identity`: a change to the domain tag, the separator or the
    length prefix changes this literal and fails the assertion.
    """
    raw = row_id.encode("utf-8")
    return hashlib.sha256(
        IDENTITY_DOMAIN + str(len(raw)).encode("ascii") + b":" + raw
    ).hexdigest()


class HealthyStoreTests(unittest.TestCase):
    def test_all_rows_visible_with_a_healthy_store(self):
        rows = [make_row(id="a"), make_row(id="b"), make_row(id="c")]
        view = NotificationPanelModel(FakeStore()).render(snapshot(*rows))
        self.assertEqual([row.identity for row in view.rows],
                         [expected_identity("a"), expected_identity("b"),
                          expected_identity("c")])
        self.assertEqual(view.status, STATUS_OK)
        self.assertEqual(view.status_line, "")
        self.assertFalse(view.degraded)
        self.assertFalse(view.truncated)

    def test_display_fields_map_from_the_host_row(self):
        view = NotificationPanelModel(FakeStore()).render(
            snapshot(make_row(id="a")))
        row = view.rows[0]
        self.assertEqual(row.app, SOURCE_NAME)
        self.assertEqual(row.summary, TITLE)
        self.assertEqual(row.body, BODY)
        self.assertEqual(row.topic, TOPIC)
        self.assertTrue(row.dismiss_available)
        self.assertEqual(row.reason, REASON_NONE)

    def test_every_visible_row_can_be_dismissed(self):
        view = NotificationPanelModel(FakeStore()).render(
            snapshot(make_row(id="a"), make_row(id="b")))
        self.assertTrue(all(row.dismiss_available for row in view.rows))
        self.assertTrue(all(HEX64.fullmatch(row.identity)
                            for row in view.rows))

    def test_missing_store_status_is_the_healthy_empty_document(self):
        store = FakeStore(status="missing")
        view = NotificationPanelModel(store).render(
            snapshot(make_row(id="a")))
        self.assertEqual(view.status, STATUS_OK)
        self.assertTrue(view.rows[0].dismiss_available)

    def test_identity_is_stable_across_instances_and_calls(self):
        row = make_row(id="stable-id")
        first = NotificationPanelModel(FakeStore()).render(snapshot(row))
        second = NotificationPanelModel(FakeStore()).render(snapshot(row))
        self.assertEqual(first.rows[0].identity, second.rows[0].identity)
        # Pin the contract value: sha256(b"canopy.notification.panel.v1\0"
        # + b"9:stable-id"). Both instances must reproduce it, and the
        # determinism check above no longer stands alone.
        self.assertEqual(first.rows[0].identity, expected_identity("stable-id"))
        self.assertEqual(second.rows[0].identity, expected_identity("stable-id"))

    def test_different_ids_have_different_identities(self):
        self.assertNotEqual(panel_identity("a"), panel_identity("b"))
        self.assertNotEqual(panel_identity("ab"), panel_identity("a"))

    def test_empty_snapshot_renders_zero_rows(self):
        view = NotificationPanelModel(FakeStore()).render(snapshot())
        self.assertEqual(view.rows, ())
        self.assertEqual(view.status, STATUS_OK)


class DismissalTests(unittest.TestCase):
    def test_some_dismissed_are_excluded_in_order(self):
        rows = [make_row(id="a"), make_row(id="b"), make_row(id="c")]
        store = FakeStore(dismissed={expected_identity("b")})
        view = NotificationPanelModel(store).render(snapshot(*rows))
        self.assertEqual([row.summary for row in view.rows],
                         [TITLE, TITLE])
        self.assertEqual([row.identity for row in view.rows],
                         [expected_identity("a"), expected_identity("c")])

    def test_all_dismissed_yields_no_rows_but_a_healthy_view(self):
        rows = [make_row(id="a"), make_row(id="b")]
        store = FakeStore(dismissed={expected_identity("a"), expected_identity("b")})
        view = NotificationPanelModel(store).render(snapshot(*rows))
        self.assertEqual(view.rows, ())
        self.assertEqual(view.status, STATUS_OK)
        self.assertFalse(view.degraded)

    def test_dismissed_row_disappears_on_the_next_render(self):
        row = make_row(id="a")
        store = FakeStore()
        model = NotificationPanelModel(store)
        self.assertEqual(len(model.render(snapshot(row)).rows), 1)
        self.assertTrue(model.dismiss(expected_identity("a")))
        self.assertEqual(model.render(snapshot(row)).rows, ())

    def test_duplicate_identity_renders_once_and_keeps_the_first(self):
        rows = [make_row(id="same", title="first"),
                make_row(id="same", title="second")]
        view = NotificationPanelModel(FakeStore()).render(snapshot(*rows))
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(view.rows[0].summary, "first")

    def test_duplicate_identity_is_queried_once(self):
        rows = [make_row(id="same"), make_row(id="same")]
        store = FakeStore()
        NotificationPanelModel(store).render(snapshot(*rows))
        self.assertEqual(store.is_dismissed_calls, [expected_identity("same")])

    def test_duplicate_identity_dismissed_hides_every_copy(self):
        rows = [make_row(id="same"), make_row(id="same")]
        store = FakeStore(dismissed={expected_identity("same")})
        view = NotificationPanelModel(store).render(snapshot(*rows))
        self.assertEqual(view.rows, ())

    def test_ordering_is_preserved_with_mixed_duplicates_and_dismissals(self):
        rows = [make_row(id="a"), make_row(id="b"), make_row(id="a"),
                make_row(id="c"), make_row(id="d")]
        store = FakeStore(dismissed={expected_identity("b")})
        view = NotificationPanelModel(store).render(snapshot(*rows))
        self.assertEqual([row.identity for row in view.rows],
                         [expected_identity("a"), expected_identity("c"),
                          expected_identity("d")])


class IdentityFailureTests(unittest.TestCase):
    def test_malformed_rows_are_rendered_with_a_named_reason(self):
        view = NotificationPanelModel(FakeStore()).render(
            snapshot(None, 42, "not a row"))
        self.assertEqual(len(view.rows), 3)
        for row in view.rows:
            self.assertEqual(row.app, "")
            self.assertEqual(row.summary, "")
            self.assertEqual(row.body, "")
            self.assertEqual(row.topic, "")
            self.assertIsNone(row.identity)
            self.assertFalse(row.dismiss_available)
            self.assertEqual(row.reason, REASON_MALFORMED_ROW)

    def test_row_without_id_is_rendered_but_not_dismissable(self):
        view = NotificationPanelModel(FakeStore()).render(
            snapshot({"title": TITLE, "body": BODY,
                      "source": SOURCE_NAME, "topic": TOPIC}))
        row = view.rows[0]
        self.assertEqual(row.summary, TITLE)
        self.assertIsNone(row.identity)
        self.assertFalse(row.dismiss_available)
        self.assertEqual(row.reason, REASON_IDENTITY_UNAVAILABLE)

    def test_blank_id_cannot_identify(self):
        self.assertIsNone(panel_identity(""))

    def test_oversized_id_cannot_identify(self):
        self.assertIsNone(panel_identity("x" * 65))

    def test_control_character_id_cannot_identify(self):
        self.assertIsNone(panel_identity("a\x00b"))
        self.assertIsNone(panel_identity("a\nb"))

    def test_non_text_id_cannot_identify(self):
        self.assertIsNone(panel_identity(None))
        self.assertIsNone(panel_identity(7))
        self.assertIsNone(panel_identity(b"bytes"))

    def test_identity_none_rows_are_not_deduplicated(self):
        view = NotificationPanelModel(FakeStore()).render(
            snapshot({"title": "one"}, {"title": "two"}))
        self.assertEqual([row.summary for row in view.rows],
                         ["one", "two"])

    def test_row_with_unusable_id_still_shows_its_text(self):
        view = NotificationPanelModel(FakeStore()).render(
            snapshot(make_row(id=7, title="kept")))
        self.assertEqual(view.rows[0].summary, "kept")
        self.assertFalse(view.rows[0].dismiss_available)


class DegradedStoreTests(unittest.TestCase):
    def _assert_all_rendered_without_dismissal(self, store, rows,
                                               *, query_expected=False):
        view = NotificationPanelModel(store).render(snapshot(*rows))
        self.assertEqual(len(view.rows), len(rows))
        for row in view.rows:
            self.assertFalse(row.dismiss_available)
            self.assertEqual(row.reason, REASON_STORE_DEGRADED)
        self.assertTrue(view.degraded)
        if not query_expected:
            self.assertEqual(getattr(store, "is_dismissed_calls", []), [])
        self.assertEqual(view.status_line.count("\n"), 0)
        return view

    def test_corrupt_store_renders_every_row_and_names_the_state(self):
        rows = [make_row(id="a"), make_row(id="b")]
        store = FakeStore(dismissed={expected_identity("a")},
                          status=STATUS_CORRUPT)
        view = self._assert_all_rendered_without_dismissal(store, rows)
        self.assertEqual(view.status, STATUS_CORRUPT)
        self.assertIn("corrupt", view.status_line)

    def test_oversized_store_renders_every_row_and_names_the_state(self):
        view = self._assert_all_rendered_without_dismissal(
            FakeStore(status=STATUS_OVERSIZED), [make_row(id="a")])
        self.assertEqual(view.status, STATUS_OVERSIZED)
        self.assertIn("too large", view.status_line)

    def test_unreadable_store_renders_every_row_and_names_the_state(self):
        view = self._assert_all_rendered_without_dismissal(
            FakeStore(status=STATUS_UNREADABLE), [make_row(id="a")])
        self.assertEqual(view.status, STATUS_UNREADABLE)
        self.assertIn("could not be read", view.status_line)

    def test_read_only_store_renders_every_row_and_names_the_state(self):
        store = FakeStore(writable=False)
        view = self._assert_all_rendered_without_dismissal(
            store, [make_row(id="a"), make_row(id="b")])
        self.assertEqual(view.status, STATUS_READ_ONLY)
        self.assertIn("read-only", view.status_line)

    def test_newer_schema_store_renders_every_row_and_names_the_state(self):
        store = FakeStore(status=STATUS_UNSUPPORTED_VERSION, writable=False)
        view = self._assert_all_rendered_without_dismissal(
            store, [make_row(id="a")])
        self.assertEqual(view.status, STATUS_UNSUPPORTED_VERSION)
        self.assertIn("newer schema", view.status_line)

    def test_each_degraded_state_has_exactly_one_status_line(self):
        cases = [
            (FakeStore(status=STATUS_CORRUPT), STATUS_CORRUPT),
            (FakeStore(status=STATUS_OVERSIZED), STATUS_OVERSIZED),
            (FakeStore(status=STATUS_UNREADABLE), STATUS_UNREADABLE),
            (FakeStore(status=STATUS_UNSUPPORTED_VERSION, writable=False),
             STATUS_UNSUPPORTED_VERSION),
            (FakeStore(writable=False), STATUS_READ_ONLY),
        ]
        for store, state in cases:
            with self.subTest(state=state):
                view = NotificationPanelModel(store).render(
                    snapshot(make_row(id="a")))
                self.assertEqual(view.status_line, STATUS_LINES[state])
                self.assertNotIn("\n", view.status_line)

    def test_unknown_store_state_degrades_loudly(self):
        store = FakeStore(status="exploded")
        view = self._assert_all_rendered_without_dismissal(
            store, [make_row(id="a")])
        self.assertEqual(view.status, STATUS_ERROR)
        self.assertIn("unusable", view.status_line)

    def test_store_without_a_status_member_degrades(self):
        class BareStore:
            def __init__(self):
                self.prune_calls = []

            def prune(self, older_than):
                self.prune_calls.append(older_than)
                return 0

            def is_dismissed(self, identity):
                raise AssertionError("must not be called")

            def dismiss(self, identity, **kwargs):
                return True

        store = BareStore()
        view = self._assert_all_rendered_without_dismissal(
            store, [make_row(id="a")])
        self.assertEqual(view.status, STATUS_ERROR)

    def test_store_without_is_dismissed_degrades(self):
        class HalfStore:
            status = STATUS_OK
            writable = True
            prune_calls = []

            def prune(self, older_than):
                self.prune_calls.append(older_than)
                return 0

            def dismiss(self, identity, **kwargs):
                return True

        view = NotificationPanelModel(HalfStore()).render(
            snapshot(make_row(id="a")))
        self.assertEqual(view.status, STATUS_ERROR)
        self.assertFalse(view.rows[0].dismiss_available)

    def test_a_raising_store_renders_every_row(self):
        rows = [make_row(id="a"), make_row(id="b")]
        store = FakeStore(fail_on={"is_dismissed"})
        view = self._assert_all_rendered_without_dismissal(
            store, rows, query_expected=True)
        self.assertEqual(view.status, STATUS_ERROR)

    def test_a_raising_prune_does_not_break_construction(self):
        store = FakeStore(fail_on={"prune"})
        view = NotificationPanelModel(store).render(
            snapshot(make_row(id="a")))
        self.assertEqual(store.prune_calls, [0])
        self.assertEqual(view.status, STATUS_ERROR)
        self.assertEqual(len(view.rows), 1)
        self.assertFalse(view.rows[0].dismiss_available)

    def test_no_store_renders_rows_without_dismissal(self):
        view = NotificationPanelModel(None).render(
            snapshot(make_row(id="a")))
        self.assertEqual(view.status, STATUS_UNAVAILABLE)
        self.assertEqual(len(view.rows), 1)
        self.assertFalse(view.rows[0].dismiss_available)


class PruneTests(unittest.TestCase):
    def test_prune_is_called_exactly_once_at_construction(self):
        store = FakeStore()
        model = NotificationPanelModel(store, prune_horizon=37)
        self.assertEqual(store.prune_calls, [37])
        model.render(snapshot(make_row(id="a")))
        model.render(snapshot(make_row(id="b")))
        self.assertEqual(store.prune_calls, [37])

    def test_default_horizon_forgets_nothing(self):
        store = FakeStore()
        NotificationPanelModel(store)
        self.assertEqual(store.prune_calls, [0])

    def test_invalid_horizons_are_rejected(self):
        for horizon in (-1, 1.5, None, "a\nb", "x" * 65, 2 ** 63):
            with self.subTest(horizon=repr(horizon)):
                with self.assertRaises(PanelModelError):
                    NotificationPanelModel(FakeStore(), prune_horizon=horizon)

    def test_timestamp_horizon_is_forwarded(self):
        store = FakeStore()
        NotificationPanelModel(store, prune_horizon="2026-12-03T00:00:00Z")
        self.assertEqual(store.prune_calls, ["2026-12-03T00:00:00Z"])


class BoundTests(unittest.TestCase):
    def test_input_is_truncated_to_the_row_bound(self):
        rows = [make_row(id="id-%03d" % index) for index in range(250)]
        view = NotificationPanelModel(FakeStore()).render(snapshot(*rows))
        self.assertEqual(len(view.rows), MAX_ROWS)
        self.assertTrue(view.truncated)
        self.assertEqual([row.identity for row in view.rows],
                         [expected_identity("id-%03d" % index)
                          for index in range(MAX_ROWS)])

    def test_exactly_the_bound_is_not_truncated(self):
        rows = [make_row(id="id-%03d" % index) for index in range(MAX_ROWS)]
        view = NotificationPanelModel(FakeStore()).render(snapshot(*rows))
        self.assertEqual(len(view.rows), MAX_ROWS)
        self.assertFalse(view.truncated)

    def test_display_strings_are_clamped_to_the_model_bounds(self):
        row = make_row(id="a", title="T" * 500, body="B" * 900,
                       source="S" * 200, topic="P" * 200)
        rendered = NotificationPanelModel(FakeStore()).render(
            snapshot(row)).rows[0]
        self.assertEqual(len(rendered.summary), MAX_SUMMARY_CHARS)
        self.assertEqual(len(rendered.body), MAX_BODY_CHARS)
        self.assertEqual(len(rendered.app), MAX_APP_CHARS)
        self.assertEqual(len(rendered.topic), MAX_TOPIC_CHARS)
        self.assertTrue(rendered.dismiss_available)

    def test_control_characters_are_removed_from_display_text(self):
        row = make_row(id="a", title="a\x00b\nc", body="x\x7fy")
        rendered = NotificationPanelModel(FakeStore()).render(
            snapshot(row)).rows[0]
        self.assertEqual(rendered.summary, "abc")
        self.assertEqual(rendered.body, "xy")

    def test_non_text_display_fields_render_empty(self):
        row = make_row(id="a", title=None, body=7, source=[], topic={})
        rendered = NotificationPanelModel(FakeStore()).render(
            snapshot(row)).rows[0]
        self.assertEqual((rendered.app, rendered.summary, rendered.body,
                          rendered.topic), ("", "", "", ""))
        self.assertTrue(rendered.dismiss_available)

    def test_more_than_the_bound_of_duplicates_still_renders_once(self):
        rows = [make_row(id="same") for _ in range(250)]
        view = NotificationPanelModel(FakeStore()).render(snapshot(*rows))
        self.assertEqual(len(view.rows), 1)


class SnapshotShapeTests(unittest.TestCase):
    def test_plain_list_of_rows_is_accepted(self):
        view = NotificationPanelModel(FakeStore()).render(
            [make_row(id="a")])
        self.assertEqual(len(view.rows), 1)

    def test_object_with_records_is_accepted(self):
        view = NotificationPanelModel(FakeStore()).render(
            SimpleNamespace(records=[make_row(id="a")]))
        self.assertEqual(len(view.rows), 1)

    def test_mapping_and_plain_list_agree(self):
        row = make_row(id="a")
        mapped = NotificationPanelModel(FakeStore()).render(snapshot(row))
        plain = NotificationPanelModel(FakeStore()).render([row])
        self.assertEqual(mapped.as_dict(), plain.as_dict())

    def test_missing_or_garbage_snapshot_renders_nothing(self):
        for candidate in (None, {}, {"records": None}, {"records": "x"}, 42,
                          object()):
            with self.subTest(candidate=repr(candidate)):
                view = NotificationPanelModel(FakeStore()).render(candidate)
                self.assertEqual(view.rows, ())
                self.assertEqual(view.status, STATUS_OK)


class DismissActionTests(unittest.TestCase):
    def test_dismiss_forwards_the_identity(self):
        store = FakeStore()
        model = NotificationPanelModel(store)
        self.assertTrue(model.dismiss(expected_identity("a")))
        self.assertEqual(store.dismiss_calls,
                         [(expected_identity("a"), None, None)])

    def test_dismiss_rejects_an_invalid_identity(self):
        store = FakeStore()
        model = NotificationPanelModel(store)
        for value in ("abc", None, 7, "A" * 64):
            with self.subTest(value=repr(value)):
                self.assertFalse(model.dismiss(value))
        self.assertEqual(store.dismiss_calls, [])

    def test_dismiss_is_unavailable_on_a_degraded_store(self):
        store = FakeStore(status=STATUS_CORRUPT)
        model = NotificationPanelModel(store)
        self.assertFalse(model.dismiss(expected_identity("a")))
        self.assertEqual(store.dismiss_calls, [])

    def test_dismiss_returns_false_when_the_store_raises(self):
        store = FakeStore(fail_on={"dismiss"})
        model = NotificationPanelModel(store)
        self.assertFalse(model.dismiss(expected_identity("a")))

    def test_dismiss_returns_false_when_the_store_refuses(self):
        class RefusingStore(FakeStore):
            def dismiss(self, identity, *, sequence=None, timestamp=None):
                return False

        model = NotificationPanelModel(RefusingStore())
        self.assertFalse(model.dismiss(expected_identity("a")))


class ValueObjectTests(unittest.TestCase):
    def test_rows_and_view_are_frozen(self):
        view = NotificationPanelModel(FakeStore()).render(
            snapshot(make_row(id="a")))
        with self.assertRaises(FrozenInstanceError):
            view.rows[0].summary = "changed"
        with self.assertRaises(FrozenInstanceError):
            view.status = "changed"

    def test_view_serialises_to_json(self):
        view = NotificationPanelModel(FakeStore()).render(
            snapshot(make_row(id="a")))
        encoded = json.dumps(view.as_dict(), sort_keys=True)
        decoded = json.loads(encoded)
        self.assertEqual(decoded["status"], STATUS_OK)
        self.assertEqual(decoded["rows"][0]["identity"], expected_identity("a"))
        self.assertTrue(decoded["rows"][0]["dismiss_available"])

    def test_model_has_no_io_or_ui_dependencies(self):
        forbidden = ("import os", "import time", "import socket",
                     "import subprocess", "import pathlib", "from pathlib",
                     "PySide", "PyQt", "open(", "Path(")
        for token in forbidden:
            with self.subTest(token=token):
                self.assertNotIn(token, SOURCE)


if __name__ == "__main__":
    unittest.main()
