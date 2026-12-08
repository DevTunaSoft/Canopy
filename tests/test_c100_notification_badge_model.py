"""Offline unit tests for the pure per-application notification badge model.

No real notification centre, dismissal store, Qt object or QML is exercised;
the panel's rendered rows are plain mappings or the frozen value objects the
panel model documents.
"""
import hashlib
import unittest
from dataclasses import dataclass

from canopy_features.notifications.badge_model import (
    CODE_APP_ID_TOO_LONG,
    CODE_BAD_READ_STATE,
    CODE_BAD_ROWS,
    CODE_EMPTY_APP_ID,
    CODE_INVALID_APP_ID,
    CODE_INVALID_IDENTITY,
    CODE_MISSING_IDENTITY,
    CODE_RENDERED_EXCEEDS_ROWS,
    CODE_TOO_MANY_APPS,
    CODE_TOO_MANY_ROWS,
    MAX_APPS,
    MAX_ROWS,
    REASON_NONE,
    REASON_RENDERED_ABSENT,
    REASON_RENDERED_STALE,
    STATUS_ABSENT,
    STATUS_OK,
    STATUS_STALE,
    URGENCY_LEVELS,
    AppBadge,
    BadgeModelError,
    BadgeView,
    build_badge,
)
from tests.subtest_tables_support import assert_rows

UNSET = object()


def ident(label):
    """A stable 64-hex identity, the shape the panel model emits."""
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def row(app, label, urgency=UNSET):
    value = {"app_id": app, "identity": ident(label) if label else label}
    if urgency is not UNSET:
        value["urgency"] = urgency
    return value


def render_all(rows):
    """The panel-style rendered rows for every row in ``rows``."""
    return [{"identity": r["identity"], "app": r["app_id"]} for r in rows]


@dataclass(frozen=True)
class FakePanelRow:
    """Stand-in for the panel model's frozen PanelRow."""

    identity: object
    app: str
    summary: str = ""
    body: str = ""
    topic: str = ""
    dismiss_available: bool = True
    reason: str = ""


class CountTests(unittest.TestCase):
    def test_one_count_per_application(self):
        rows = [row("org.canopy.mail", "m1"), row("org.canopy.mail", "m2"),
                row("org.canopy.chat", "c1")]
        view = build_badge(rows, render_all(rows))
        assert_rows(self, (
            ('view.status', self.assertEqual, lambda: view.status, lambda: STATUS_OK),
            ('view.counts', self.assertEqual, lambda: view.counts, lambda: {'org.canopy.mail': 2, 'org.canopy.chat': 1}),
            ('view.total', self.assertEqual, lambda: view.total, lambda: 3),
            ("view.count('org.canopy.mail')", self.assertEqual, lambda: view.count('org.canopy.mail'), lambda: 2),
            ("view.count('org.canopy.chat')", self.assertEqual, lambda: view.count('org.canopy.chat'), lambda: 1),
            ("view.count('org.canopy.absent')", self.assertEqual, lambda: view.count('org.canopy.absent'), lambda: 0),
        ))

    def test_total_is_the_sum_of_per_application_counts(self):
        rows = [row("a", "a1"), row("a", "a2"), row("b", "b1"),
                row("c", "c1"), row("c", "c2"), row("c", "c3")]
        view = build_badge(rows, render_all(rows))
        self.assertEqual(view.total, sum(view.counts.values()))
        self.assertEqual(view.total, len(rows))

    def test_breakdown_reports_unread_urgent_and_suppressed(self):
        rows = [row("mail", "m1", "urgent"), row("mail", "m2", "normal"),
                row("mail", "m2", "urgent")]
        view = build_badge(rows, [{"identity": ident("m1"), "app": "mail"},
                                  {"identity": ident("m2"), "app": "mail"},
                                  {"identity": ident("m2"), "app": "mail"}])
        self.assertEqual(view.badges, (AppBadge("mail", 2, 1, 1),))
        self.assertEqual(view.as_dict()["breakdown"], [
            {"app_id": "mail", "unread": 2, "urgent": 1, "suppressed": 1}])

    def test_applications_without_a_count_are_absent_from_the_map(self):
        rows = [row("mail", "m1"), row("chat", "c1")]
        view = build_badge(rows, [{"identity": ident("m1"), "app": "mail"}])
        self.assertEqual(view.counts, {"mail": 1})
        self.assertNotIn("chat", view.counts)
        self.assertEqual(view.total, 1)

    def test_empty_rows_report_an_empty_ok_view(self):
        view = build_badge([], [])
        self.assertEqual((view.status, view.total, view.badges),
                         (STATUS_OK, 0, ()))
        self.assertEqual(view.as_dict()["counts"], {})


class DismissalFilteringTests(unittest.TestCase):
    def test_dismissed_row_is_not_counted(self):
        rows = [row("mail", "m1"), row("mail", "m2"), row("chat", "c1")]
        # m2 was dismissed, so the centre no longer renders it.
        view = build_badge(rows, [{"identity": ident("m1"), "app": "mail"},
                                  {"identity": ident("c1"), "app": "chat"}])
        self.assertEqual(view.counts, {"mail": 1, "chat": 1})
        self.assertEqual(view.total, 2)
        self.assertEqual(view.unrendered, 1)

    def test_all_dismissed_reports_zero_not_the_inbox(self):
        rows = [row("mail", "m1", "urgent"), row("chat", "c1", "urgent")]
        view = build_badge(rows, [])
        assert_rows(self, (
            ('(view.status, view.reason)', self.assertEqual, lambda: (view.status, view.reason), lambda: (STATUS_OK, REASON_NONE)),
            ('(view.total, view.badges)', self.assertEqual, lambda: (view.total, view.badges), lambda: (0, ())),
            ('view.unrendered', self.assertEqual, lambda: view.unrendered, lambda: 2),
            ('view.status_line', self.assertEqual, lambda: view.status_line, lambda: ''),
        ))

    def test_unrendered_urgent_row_never_counts(self):
        rows = [row("mail", "m1", "urgent"), row("mail", "m2", "urgent")]
        view = build_badge(rows, [{"identity": ident("m1"), "app": "mail"}])
        self.assertEqual(view.total, 1)
        self.assertEqual(view.badges[0].urgent, 1)

    def test_duplicate_rendered_row_is_suppressed_once(self):
        rows = [row("mail", "m1"), row("mail", "m1")]
        view = build_badge(rows, [{"identity": ident("m1"), "app": "mail"},
                                  {"identity": ident("m1"), "app": "mail"}])
        self.assertEqual(view.total, 1)
        self.assertEqual(view.badges[0].suppressed, 1)

    def test_suppressed_duplicate_survives_without_a_count(self):
        rows = [row("mail", "m1"), row("mail", "m1")]
        rendered_rows = [{"identity": ident("m1"), "app": "mail"},
                         {"identity": ident("m1"), "app": "mail"}]
        view = build_badge(rows, rendered_rows,
                           read_state={ident("m1"): "read"})
        self.assertEqual(view.total, 0)
        self.assertEqual(view.badges, (AppBadge("mail", 0, 0, 1),))

    def test_identity_rendered_under_another_application_is_not_counted(self):
        rows = [row("mail", "m1")]
        view = build_badge(rows, [{"identity": ident("m1"), "app": "chat"}])
        assert_rows(self, (
            ('view.total', self.assertEqual, lambda: view.total, lambda: 0),
            ('view.unrendered', self.assertEqual, lambda: view.unrendered, lambda: 1),
            ('len(view.notices)', self.assertEqual, lambda: len(view.notices), lambda: 1),
            ("'different application id'", self.assertIn, lambda: 'different application id', lambda: view.notices[0]),
        ))

    def test_frozen_panel_row_objects_are_accepted_as_rendered_rows(self):
        rows = [row("mail", "m1"), row("chat", "c1")]
        view = build_badge(rows, [FakePanelRow(identity=ident("m1"),
                                               app="mail")])
        self.assertEqual(view.counts, {"mail": 1})

    def test_rendered_row_without_identity_never_matches(self):
        rows = [row("mail", "m1")]
        view = build_badge(rows, [FakePanelRow(identity=None, app="mail")])
        self.assertEqual(view.status, STATUS_STALE)
        self.assertEqual(view.total, 0)


class UrgencyTests(unittest.TestCase):
    def test_urgency_split(self):
        rows = [row("mail", "m1", "urgent"), row("mail", "m2", "low"),
                row("mail", "m3", "normal"), row("chat", "c1", "urgent")]
        view = build_badge(rows, render_all(rows))
        self.assertEqual(view.counts, {"mail": 3, "chat": 1})
        breakdown = {badge.app_id: badge for badge in view.badges}
        self.assertEqual(breakdown["mail"], AppBadge("mail", 3, 1, 0))
        self.assertEqual(breakdown["chat"], AppBadge("chat", 1, 1, 0))

    def test_unknown_urgency_counts_as_normal_and_is_reported_once(self):
        rows = [row("mail", "m1", "critical"), row("mail", "m2", "critical"),
                row("chat", "c1", "URGENT")]
        view = build_badge(rows, render_all(rows))
        assert_rows(self, (
            ('view.total', self.assertEqual, lambda: view.total, lambda: 3),
            ('sum((badge.urgent for badge in view.badges))', self.assertEqual, lambda: sum((badge.urgent for badge in view.badges)), lambda: 0),
            ('len(view.notices)', self.assertEqual, lambda: len(view.notices), lambda: 1),
            ("'unknown urgency'", self.assertIn, lambda: 'unknown urgency', lambda: view.notices[0]),
            ("'counted as normal'", self.assertIn, lambda: 'counted as normal', lambda: view.notices[0]),
        ))

    def test_missing_urgency_is_normal_without_a_notice(self):
        rows = [row("mail", "m1")]
        view = build_badge(rows, [{"identity": ident("m1"), "app": "mail"}])
        self.assertEqual(view.badges[0].urgent, 0)
        self.assertEqual(view.notices, ())

    def test_there_are_exactly_three_urgency_levels(self):
        self.assertEqual(URGENCY_LEVELS, ("low", "normal", "urgent"))


class StaleAndAbsentRenderedTests(unittest.TestCase):
    def test_stale_rendered_list_reports_zero_with_a_reason(self):
        rows = [row("mail", "m1", "urgent"), row("mail", "m2"),
                row("chat", "c1")]
        view = build_badge(rows, [
            {"identity": ident("other1"), "app": "mail"},
            {"identity": ident("other2"), "app": "chat"}])
        assert_rows(self, (
            ('(view.status, view.reason)', self.assertEqual, lambda: (view.status, view.reason), lambda: (STATUS_STALE, REASON_RENDERED_STALE)),
            ('(view.total, view.badges)', self.assertEqual, lambda: (view.total, view.badges), lambda: (0, ())),
            ('view.unrendered', self.assertEqual, lambda: view.unrendered, lambda: 3),
            ('view.status_line', self.assertEqual, lambda: view.status_line, lambda: 'Badge unavailable - the notification centre rendered rows are stale'),
        ))

    def test_stale_list_never_counts_everything(self):
        rows = [row("mail", "m%d" % i, "urgent") for i in range(10)]
        view = build_badge(rows, [{"identity": ident("stale"), "app": "mail"}])
        self.assertEqual(view.total, 0)
        self.assertEqual(view.as_dict()["counts"], {})

    def test_absent_rendered_list_reports_zero_with_a_reason(self):
        rows = [row("mail", "m1", "urgent")]
        for absent in (None, "rows", 7, {"records": []}):
            with self.subTest(absent=repr(absent)):
                view = build_badge(rows, absent)
                self.assertEqual((view.status, view.reason),
                                 (STATUS_ABSENT, REASON_RENDERED_ABSENT))
                self.assertEqual((view.total, view.badges), (0, ()))
                self.assertEqual(view.status_line,
                                 "Badge unavailable - the notification centre "
                                 "has no rendered rows")

    def test_partial_rendered_list_counts_only_the_overlap(self):
        rows = [row("mail", "m1"), row("mail", "m2"), row("chat", "c1")]
        view = build_badge(rows, [{"identity": ident("m2"), "app": "mail"},
                                  {"identity": ident("ghost"), "app": "chat"}])
        self.assertEqual(view.status, STATUS_OK)
        self.assertEqual(view.counts, {"mail": 1})
        self.assertEqual(view.unrendered, 2)


class ReadStateTests(unittest.TestCase):
    def test_read_identity_does_not_raise_the_badge(self):
        rows = [row("mail", "m1"), row("mail", "m2")]
        rendered_rows = [{"identity": r["identity"], "app": "mail"}
                         for r in rows]
        view = build_badge(rows, rendered_rows,
                           read_state={ident("m1"): "read"})
        self.assertEqual(view.counts, {"mail": 1})

    def test_unread_and_boolean_read_states(self):
        rows = [row("mail", "m1"), row("mail", "m2"), row("mail", "m3")]
        rendered_rows = [{"identity": r["identity"], "app": "mail"}
                         for r in rows]
        view = build_badge(rows, rendered_rows,
                           read_state={ident("m1"): False,
                                       ident("m2"): "unread",
                                       ident("m3"): True})
        self.assertEqual(view.counts, {"mail": 2})

    def test_identity_absent_from_the_read_state_is_unread(self):
        rows = [row("mail", "m1")]
        view = build_badge(rows, [{"identity": ident("m1"), "app": "mail"}],
                           read_state={})
        self.assertEqual(view.counts, {"mail": 1})

    def test_is_read_provider_is_used(self):
        class Provider:
            def is_read(self, identity):
                return identity == ident("m1")

        rows = [row("mail", "m1"), row("mail", "m2")]
        view = build_badge(rows, [{"identity": r["identity"], "app": "mail"}
                                  for r in rows], read_state=Provider())
        self.assertEqual(view.counts, {"mail": 1})
        self.assertEqual(view.notices, ())

    def test_unknown_read_state_counts_as_unread_once(self):
        rows = [row("mail", "m1"), row("mail", "m2")]
        view = build_badge(rows, [{"identity": r["identity"], "app": "mail"}
                                  for r in rows],
                           read_state={ident("m1"): "seen",
                                       ident("m2"): "seen"})
        self.assertEqual(view.counts, {"mail": 2})
        self.assertEqual(len(view.notices), 1)
        self.assertIn("unknown read state", view.notices[0])

    def test_raising_read_source_counts_as_unread_once(self):
        class Broken:
            def is_read(self, identity):
                raise RuntimeError("store gone")

        rows = [row("mail", "m1"), row("mail", "m2")]
        view = build_badge(rows, [{"identity": r["identity"], "app": "mail"}
                                  for r in rows], read_state=Broken())
        self.assertEqual(view.counts, {"mail": 2})
        self.assertEqual(len(view.notices), 1)
        self.assertIn("raised", view.notices[0])

    def test_bad_read_state_shape_is_rejected(self):
        rows = [row("mail", "m1")]
        for bad in ("read", 7, True, object()):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(BadgeModelError) as caught:
                    build_badge(rows, [], read_state=bad)
                self.assertEqual(caught.exception.code, CODE_BAD_READ_STATE)

    def test_bad_read_state_is_rejected_even_without_rendered_rows(self):
        with self.assertRaises(BadgeModelError) as caught:
            build_badge([row("mail", "m1")], None, read_state="read")
        self.assertEqual(caught.exception.code, CODE_BAD_READ_STATE)


class RejectionTests(unittest.TestCase):
    def assertCode(self, code, *args, **kwargs):
        with self.assertRaises(BadgeModelError) as caught:
            build_badge(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_empty_application_id(self):
        self.assertCode(CODE_EMPTY_APP_ID,
                        [{"identity": ident("m1"), "app_id": ""}], [])

    def test_invalid_application_id(self):
        for bad in (None, 7, True, b"mail", "with space", ".leading",
                    "slash/app", "é"):
            with self.subTest(bad=repr(bad)):
                self.assertCode(CODE_INVALID_APP_ID,
                                [{"identity": ident("m1"), "app_id": bad}], [])

    def test_application_id_over_64_bytes(self):
        self.assertCode(CODE_APP_ID_TOO_LONG,
                        [{"identity": ident("m1"), "app_id": "a" * 65}], [])
        # 63 ASCII characters are fine; 64 fit exactly.
        view = build_badge([{"identity": ident("m1"), "app_id": "a" * 64}],
                           [{"identity": ident("m1"), "app_id": "a" * 64}])
        self.assertEqual(view.total, 1)

    def test_missing_identity(self):
        for bad in (None, "", 7, b"bytes"):
            with self.subTest(bad=repr(bad)):
                self.assertCode(CODE_MISSING_IDENTITY,
                                [{"app_id": "mail", "identity": bad}], [])

    def test_invalid_identity(self):
        for bad in ("with space\x00nul", "a" * 65, "ident\nnewline"):
            with self.subTest(bad=repr(bad)):
                self.assertCode(CODE_INVALID_IDENTITY,
                                [{"app_id": "mail", "identity": bad}], [])

    def test_too_many_rows(self):
        rows = [row("mail", "m%d" % i) for i in range(MAX_ROWS + 1)]
        self.assertCode(CODE_TOO_MANY_ROWS, rows, [])
        rows = [row("mail", "m%d" % i) for i in range(MAX_ROWS)]
        view = build_badge(rows, [{"identity": r["identity"], "app": "mail"}
                                  for r in rows])
        self.assertEqual(view.total, MAX_ROWS)
        self.assertEqual(len(rows), 500)

    def test_too_many_applications(self):
        rows = [row("app%d" % i, "m%d" % i) for i in range(MAX_APPS + 1)]
        self.assertCode(CODE_TOO_MANY_APPS, rows, [])
        rows = [row("app%d" % i, "m%d" % i) for i in range(MAX_APPS)]
        view = build_badge(rows, [{"identity": r["identity"],
                                   "app": r["app_id"]} for r in rows])
        self.assertEqual(len(view.counts), 64)

    def test_rendered_longer_than_the_rows_it_filters(self):
        rows = [row("mail", "m1")]
        self.assertCode(CODE_RENDERED_EXCEEDS_ROWS, rows,
                        [{"identity": ident("m1"), "app": "mail"},
                         {"identity": ident("m1"), "app": "mail"}])

    def test_rows_must_be_a_sequence(self):
        for bad in (None, "row", 7, {"identity": ident("m1")}):
            with self.subTest(bad=repr(bad)):
                self.assertCode(CODE_BAD_ROWS, bad, [])

    def test_error_exposes_a_stable_code_and_message(self):
        with self.assertRaises(BadgeModelError) as caught:
            build_badge([], [], read_state=object())
        error = caught.exception
        self.assertTrue(str(error).startswith(error.code))
        self.assertIsInstance(error, ValueError)


class InvariantTests(unittest.TestCase):
    def assertReconciles(self, view, expected):
        self.assertEqual(view.total, expected)
        self.assertEqual(view.total, sum(view.counts.values()))
        self.assertEqual(view.total, sum(b.unread for b in view.badges))
        self.assertEqual(view.as_dict()["total"], expected)

    def test_total_reconciles_across_five_shapes(self):
        shapes = (
            [],
            [row("mail", "m1")],
            [row("mail", "m1"), row("mail", "m2"), row("chat", "c1")],
            [row("a", "a1", "urgent"), row("b", "b1", "low"),
             row("c", "c1", "critical"), row("c", "c2")],
            [row("mail", "m%d" % i, "urgent" if i % 2 else "normal")
             for i in range(20)]
            + [row("chat", "c%d" % i) for i in range(5)],
        )
        for index, rows in enumerate(shapes):
            with self.subTest(shape=index):
                rendered_rows = [{"identity": r["identity"],
                                  "app": r["app_id"]} for r in rows]
                view = build_badge(rows, rendered_rows)
                self.assertReconciles(view, len(rows))

    def test_total_reconciles_with_dismissals_reads_and_duplicates(self):
        rows = [row("mail", "m1"), row("mail", "m2"), row("mail", "m1"),
                row("chat", "c1")]
        rendered_rows = [{"identity": ident("m1"), "app": "mail"},
                         {"identity": ident("m2"), "app": "mail"},
                         {"identity": ident("m1"), "app": "mail"}]
        view = build_badge(rows, rendered_rows,
                           read_state={ident("m2"): "read"})
        self.assertReconciles(view, 1)
        self.assertEqual(view.counts, {"mail": 1})

    def test_view_is_frozen_and_has_no_shared_mutable_state(self):
        view = build_badge([row("mail", "m1")],
                           [{"identity": ident("m1"), "app": "mail"}])
        with self.assertRaises(Exception):
            view.total = 99
        first = view.as_dict()
        first["counts"]["mail"] = 99
        self.assertEqual(view.count("mail"), 1)
        self.assertIsInstance(view, BadgeView)

    def test_output_shape(self):
        view = build_badge([row("mail", "m1", "urgent")],
                           [{"identity": ident("m1"), "app": "mail"}],
                           read_state={})
        self.assertEqual(view.as_dict(), {
            "status": "ok", "reason": "none", "status_line": "", "total": 1,
            "counts": {"mail": 1},
            "breakdown": [{"app_id": "mail", "unread": 1, "urgent": 1,
                           "suppressed": 0}],
            "unrendered": 0, "notices": []})

    def test_badges_are_sorted_by_application_id(self):
        rows = [row("zeta", "z1"), row("alpha", "a1"), row("mid", "m1")]
        view = build_badge(rows, render_all(rows))
        self.assertEqual([b.app_id for b in view.badges],
                         ["alpha", "mid", "zeta"])


if __name__ == "__main__":
    unittest.main()
