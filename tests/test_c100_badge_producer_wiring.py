"""Contract tests for whatever produces the dock's badge document.

``prototype/classic/main.cpp`` publishes ``canopyNotificationBadges`` as one
snapshot QVariantMap (``status: "absent"``, empty ``counts``) and ``Main.qml``
renders no badge unless ``status == "ok"``.  ``badge_model.build_badge``
already computes exactly that document from the panel's rendered rows, and
nothing joins the two.  This file is the missing contract, as tests: what a
producer must publish, how it must publish it, and what it must never count.

Why this file exists
--------------------
The obvious first producer registers its document once.  It looks correct in a
test and is permanently stale in the shell, because a QVariantMap context
property holds a *value*: Qt copies the map at ``setContextProperty()`` time
and the QML binding never sees a Python or Rust mutation.  The tests below
reproduce that copy so the staleness is asserted rather than described.

The four rules
--------------
1. **Shape.**  One update publishes one complete document: the eight keys of
   ``BadgeView.as_dict()`` - ``status``, ``reason``, ``status_line``,
   ``total``, ``counts``, ``breakdown``, ``unrendered``, ``notices``.  QML
   reads ``status`` and ``counts``; the rest is carried untouched for a later
   consumer.  Never a field at a time.
2. **Update mechanism.**  The only write surface is re-registration, so the
   contract is *re-register one fresh document per change*.  See
   :data:`UPDATE_OPTIONS` for the alternative and both costs.
3. **Degradation.**  ``absent`` and ``stale`` publish zero counts; a producer
   that cannot build a document publishes ``absent`` (reason
   ``build-failed``), never an empty ``ok`` - and it must publish that, not
   skip the update, because skipping leaves the last count on the dock.
4. **Authority.**  Counts come from the model's projection over the rendered
   rows.  The producer may not tally the raw snapshot: rows the panel did not
   render are counted in ``unrendered`` and nowhere else.

What this file cannot prove
---------------------------
Nothing here compiles C++, starts a QML engine, or opens a window.  It cannot
prove that Qt converts the document into the JS object the dock reads; that
needs a compiled run.  ``DockBadgeProducer`` is a reference specification, not
shipped code: it is the normative example a real producer (Python or Rust
behind the same host boundary) must match, and the assertions are what such a
producer has to satisfy.

Run::

    python -m unittest tests.test_c100_badge_producer_wiring -v
"""
import json
import re
import unittest
from collections.abc import Mapping
from types import MappingProxyType

from canopy_features.notifications.badge_model import (
    CODE_BAD_ROWS,
    REASON_NONE,
    REASON_RENDERED_ABSENT,
    REASON_RENDERED_STALE,
    STATUS_ABSENT,
    STATUS_OK,
    STATUS_STALE,
    BadgeModelError,
    build_badge,
)
from tests.notification_support import ident, row
from tests.subtest_tables_support import assert_one_rows, assert_rows

# The context property the compiled shell publishes and the dock reads.
PROPERTY = "canopyNotificationBadges"

# The only keys Main.qml touches.  Everything else is for a later consumer.
QML_READ_KEYS = ("status", "counts")

# What main.cpp seeds before any producer exists: absent, no counts.  A producer
# with nothing to say must publish the same two values, so the dock looks the
# same before and after it appears.
SEEDED_DOCUMENT = {"status": STATUS_ABSENT, "counts": {}}

# One published document, in the order BadgeView.as_dict() emits it.
PUBLISHED_KEYS = ("status", "reason", "status_line", "total", "counts",
                  "breakdown", "unrendered", "notices")

# A producer-level reason.  badge_model's three reasons say why a *whole view*
# is zero; none of them can say "the producer never obtained a view at all",
# and forging rendered-absent would claim the panel listed no rows when it may
# have listed many.  QML keys only on status, so this is free for QML and
# honest for the next consumer.
REASON_BUILD_FAILED = "build-failed"
STATUS_LINE_BUILD_FAILED = (
    "Badge unavailable - the badge document could not be built")

# The two honest ways to update a context property, with what each costs.  The
# decision is recorded here, next to the tests that enforce it, because the
# cost is the reason for the choice.
UPDATE_OPTIONS = {
    "reregister-per-update": (
        "status/absent seed plus one setContextProperty() call per update: the "
        "whole document is rebuilt (the model has no incremental API), every "
        "QML expression that reads the property re-evaluates, and a missed "
        "call is silently stale because the document carries no freshness "
        "marker"),
    "qobject-notify": (
        "a QObject exposing counts through a Q_PROPERTY with a NOTIFY signal: "
        "cheap incremental writes, but the pure model needs a Qt-aware "
        "adapter, every mutation must emit or the dock freezes anyway, the "
        "object must outlive the QML engine, and thread affinity becomes part "
        "of the contract"),
}
CHOSEN_UPDATE_MECHANISM = "reregister-per-update"

APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


# -- fixtures ---------------------------------------------------------------
def render(rows):
    """The panel-style rendered rows for every row in ``rows``."""
    return [{"identity": r["identity"], "app": r["app_id"]} for r in rows]


def freeze(value):
    """Deep-freeze one document: a document is a value, never a handle."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(freeze(v) for v in value)
    return value


def to_plain(value):
    """Thaw one document into plain JSON-shaped Python."""
    if isinstance(value, Mapping):
        return {key: to_plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_plain(item) for item in value]
    return value


def as_qvariant(document):
    """What Qt keeps after the QVariantMap conversion: a detached copy.

    JSON is used deliberately: it also proves the document holds only values a
    QVariantMap can carry (strings, exact ints, lists and maps).
    """
    return json.loads(json.dumps(to_plain(document)))


class ContextProperty:
    """A QVariantMap context property, with Qt's copy-at-registration rule.

    Qt converts the map into the engine's own value when
    ``setContextProperty()`` runs.  The binding reads that copy forever.
    Nothing the producer does to a later document reaches it, and there is no
    signal: re-registration is the only write path this mechanism has.
    """

    def __init__(self, document=SEEDED_DOCUMENT):
        self._document = as_qvariant(document)
        self.registrations = 1

    def value(self):
        """The copy the QML binding currently reads."""
        return self._document

    def reregister(self, document):
        """``setContextProperty(PROPERTY, QVariant::fromValue(document))``."""
        self._document = as_qvariant(document)
        self.registrations += 1


def absent_document():
    """The document a producer publishes when it cannot build one."""
    return freeze({
        "status": STATUS_ABSENT,
        "reason": REASON_BUILD_FAILED,
        "status_line": STATUS_LINE_BUILD_FAILED,
        "total": 0,
        "counts": {},
        "breakdown": [],
        "unrendered": 0,
        "notices": [],
    })


class DockBadgeProducer:
    """Reference producer: one complete immutable document per update.

    Not shipped code.  It is the normative example: it owns the join between
    the rows and the panel's rendered rows, never counts a row itself, never
    publishes a partial document, and turns any build failure into ``absent``.
    """

    def __init__(self, publish):
        self._publish = publish
        self.updates = 0
        self.publications = 0
        self.last = None

    def update(self, rows, rendered_rows, *, read_state=None):
        document = self.build(rows, rendered_rows, read_state=read_state)
        self._emit(document)
        self.updates += 1
        self.last = document
        return document

    def _emit(self, document):
        self._publish(document)
        self.publications += 1

    def build(self, rows, rendered_rows, *, read_state=None):
        """Return the document to publish; never raises."""
        try:
            view = build_badge(rows, rendered_rows, read_state=read_state)
        except Exception:
            # A producer crash would leave the previous document on the dock,
            # which is a wrong count.  Absent is the only honest answer.
            return absent_document()
        return freeze(view.as_dict())


class RegisterOnceProducer(DockBadgeProducer):
    """The defect this contract exists to stop: publish the first one only.

    This is what a producer that treats the property as a set-once
    registration looks like.  The tests use it as a negative control.
    """

    def _emit(self, document):
        if self.publications == 0:
            super()._emit(document)


class SwallowingProducer(DockBadgeProducer):
    """Publishes only successful documents; a failed build keeps the old one."""

    def _emit(self, document):
        if document["status"] != STATUS_OK:
            return
        super()._emit(document)


def qml_badge_label(document, app_id):
    """The dock's own rule, restated: only ``ok`` may paint a badge.

    ``Main.qml`` returns zero for any status other than ``ok``, then reads
    ``counts[appId]`` and rejects anything that is not a positive number.
    """
    if not isinstance(document, Mapping):
        return ""
    if document.get("status") != STATUS_OK:
        return ""
    counts = document.get("counts")
    if not isinstance(counts, Mapping):
        return ""
    value = counts.get(app_id)
    if isinstance(value, bool) or not isinstance(value, int):
        return ""
    if value < 1:
        return ""
    return "99+" if value > 99 else str(value)


def check_document(case, document):
    """Every invariant rule 1 promises, asserted on one published document."""
    case.assertEqual(tuple(document), PUBLISHED_KEYS)
    case.assertTrue(set(QML_READ_KEYS) <= set(document))
    case.assertEqual(set(document), set(PUBLISHED_KEYS))
    case.assertIn(document["status"],
                  (STATUS_OK, STATUS_STALE, STATUS_ABSENT))
    case.assertIsInstance(document["counts"], Mapping)
    case.assertIs(type(document["total"]), int)
    case.assertGreaterEqual(document["total"], 0)
    case.assertIs(type(document["unrendered"]), int)
    case.assertGreaterEqual(document["unrendered"], 0)
    case.assertIsInstance(document["reason"], str)
    case.assertIsInstance(document["status_line"], str)
    case.assertNotIn("\n", document["status_line"])
    case.assertIsInstance(document["notices"], (list, tuple))
    case.assertIsInstance(document["breakdown"], (list, tuple))

    counted = 0
    for app_id, count in document["counts"].items():
        case.assertRegex(app_id, APP_ID)
        case.assertIs(type(count), int)
        case.assertGreaterEqual(count, 1)
        counted += count
    case.assertEqual(document["total"], counted)

    breakdown_total = 0
    for badge in document["breakdown"]:
        case.assertEqual(set(badge),
                         {"app_id", "unread", "urgent", "suppressed"})
        case.assertRegex(badge["app_id"], APP_ID)
        case.assertIs(type(badge["unread"]), int)
        breakdown_total += badge["unread"]
    case.assertEqual(document["total"], breakdown_total)

    if document["status"] == STATUS_OK:
        case.assertEqual(document["reason"], REASON_NONE)
        case.assertEqual(document["status_line"], "")
    else:
        # Zero is the whole point: a degraded status never carries a count.
        case.assertEqual(document["counts"], {})
        case.assertEqual(document["total"], 0)
        case.assertNotEqual(document["status_line"], "")
        case.assertIn(document["reason"],
                      (REASON_RENDERED_ABSENT, REASON_RENDERED_STALE,
                       REASON_BUILD_FAILED))


class HostileList(list):
    """A row sequence whose length attribute raises, like a hostile source."""

    def __len__(self):
        raise RuntimeError("hostile length")


# -- rule 1: shape ----------------------------------------------------------
class PublishedDocumentTests(unittest.TestCase):
    def setUp(self):
        self.rows = [row("mail", "m1"), row("mail", "m2", "urgent"),
                     row("chat", "c1")]
        self.panel = render(self.rows)
        self.holder = ContextProperty()
        self.producer = DockBadgeProducer(self.holder.reregister)

    def test_document_is_the_badge_view_verbatim(self):
        view = build_badge(self.rows, self.panel)
        document = self.producer.build(self.rows, self.panel)
        self.assertEqual(to_plain(document), view.as_dict())
        self.assertEqual(set(document), set(view.as_dict()))
        check_document(self, document)

    def test_document_keys_are_exactly_the_eight_published_keys(self):
        document = self.producer.build(self.rows, self.panel)
        # QML reads two of them; the other six are for a later consumer.
        assert_rows(self, (
            ("len(document)", self.assertEqual, lambda: len(document), lambda: 8),
            ("set(document)", self.assertEqual, lambda: set(document), lambda: set(PUBLISHED_KEYS)),
            ("tuple(document)", self.assertEqual, lambda: tuple(document), lambda: PUBLISHED_KEYS),
            ("len(set(PUBLISHED_KEYS) - set(QML_READ_KEYS))", self.assertEqual, lambda: len(set(PUBLISHED_KEYS) - set(QML_READ_KEYS)), lambda: 6),
        ))

    def test_counts_is_the_frozen_views_own_mapping(self):
        view = build_badge(self.rows, self.panel)
        document = self.producer.build(self.rows, self.panel)
        self.assertEqual(to_plain(document["counts"]), view.counts)
        self.assertEqual(to_plain(document["breakdown"]),
                         [badge.as_dict() for badge in view.badges])
        assert_rows(self, (
            ("total", self.assertEqual, lambda: document["total"], lambda: view.total),
            ("unrendered", self.assertEqual, lambda: document["unrendered"], lambda: view.unrendered),
            ("list(document[\"notices\"])", self.assertEqual, lambda: list(document["notices"]), lambda: list(view.notices)),
        ))

    def test_counts_are_exact_ints_keyed_by_a_dock_app_id(self):
        document = self.producer.build(self.rows, self.panel)
        self.assertEqual(sorted(document["counts"]), ["chat", "mail"])
        for app_id, count in document["counts"].items():
            with self.subTest(app=app_id):
                assert_rows(self, (
                    ("app_id", self.assertRegex, lambda: app_id, lambda: APP_ID),
                    ("type(count)", self.assertIs, lambda: type(count), lambda: int),
                    ("count", self.assertNotIsInstance, lambda: count, lambda: bool),
                    ("count #2", self.assertGreater, lambda: count, lambda: 0),
                ))

    def test_document_survives_the_qvariantmap_conversion(self):
        document = self.producer.build(self.rows, self.panel)
        converted = as_qvariant(document)
        # Round-tripping must not lose or invent a count.
        assert_rows(self, (
            ("converted", self.assertEqual, lambda: converted, lambda: to_plain(document)),
            ("set(converted)", self.assertEqual, lambda: set(converted), lambda: set(PUBLISHED_KEYS)),
            ("counts", self.assertEqual, lambda: converted["counts"], lambda: to_plain(document["counts"])),
            ("total", self.assertEqual, lambda: converted["total"], lambda: document["total"]),
        ))

    def test_document_is_immutable_in_both_depths(self):
        document = self.producer.build(self.rows, self.panel)
        with self.assertRaises(TypeError):
            document["status"] = STATUS_ABSENT
        with self.assertRaises(TypeError):
            document["counts"]["mail"] = 99
        self.assertEqual(document["counts"]["mail"], 2)

    def test_one_update_publishes_one_complete_document(self):
        self.assertEqual(self.holder.registrations, 1)  # the C++ seed
        self.producer.update(self.rows, self.panel)
        self.assertEqual(self.producer.updates, 1)
        self.assertEqual(self.producer.publications, 1)
        self.assertEqual(self.holder.registrations, 2)
        self.assertEqual(tuple(self.holder.value()), PUBLISHED_KEYS)
        # No field-at-a-time API: the producer has no separate setter surface.
        for forbidden in ("set_status", "set_counts", "set_field",
                          "update_count", "publish_field", "clear"):
            with self.subTest(forbidden=forbidden):
                self.assertFalse(hasattr(self.producer, forbidden))

    def test_a_document_carries_no_freshness_marker(self):
        document = self.producer.build(self.rows, self.panel)
        for key in document:
            with self.subTest(key=key):
                self.assertIsNone(
                    re.search(r"rev|seq|generation|stamp|updated|epoch", key),
                    "the document must not pretend to carry its own age")
        self.assertEqual(document["total"], 3)


# -- rule 2: the update mechanism ------------------------------------------
class UpdateMechanismTests(unittest.TestCase):
    def setUp(self):
        self.rows = [row("mail", "m1"), row("mail", "m2"), row("mail", "m3")]
        self.panel = render(self.rows)
        self.holder = ContextProperty()
        self.producer = DockBadgeProducer(self.holder.reregister)

    def test_the_two_honest_options_and_their_costs_are_recorded(self):
        self.assertEqual(set(UPDATE_OPTIONS),
                         {"reregister-per-update", "qobject-notify"})
        self.assertIn(CHOSEN_UPDATE_MECHANISM, UPDATE_OPTIONS)
        self.assertIn("setContextProperty",
                      UPDATE_OPTIONS[CHOSEN_UPDATE_MECHANISM])
        self.assertIn("NOTIFY", UPDATE_OPTIONS["qobject-notify"])
        self.assertIn("silently stale",
                      UPDATE_OPTIONS["reregister-per-update"])

    def test_the_chosen_mechanism_is_reregistration_per_update(self):
        self.assertEqual(CHOSEN_UPDATE_MECHANISM, "reregister-per-update")
        document = self.producer.build(self.rows, self.panel)
        # A value, not an object: nothing in it can notify anyone.
        assert_one_rows(self, (
            ("any(callable(value) for value in document.values())", self.assertFalse, lambda: any(callable(value) for value in document.values())),
            ("hasattr(document, \"changed\")", self.assertFalse, lambda: hasattr(document, "changed")),
            ("hasattr(document, \"connect\")", self.assertFalse, lambda: hasattr(document, "connect")),
        ))

    def test_a_registered_snapshot_does_not_follow_the_model(self):
        self.producer.update(self.rows, self.panel)
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "3")

        # The user reads all three; the panel still renders them; the model
        # counts zero.  The dock, however, reads the copy it was given.
        read = {ident("m1"): True, ident("m2"): True, ident("m3"): True}
        fresh = self.producer.build(self.rows, self.panel, read_state=read)
        self.assertEqual(fresh["status"], STATUS_OK)
        self.assertEqual(qml_badge_label(fresh, "mail"), "")
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "3")
        self.assertEqual(self.holder.registrations, 2)

        # Re-registration is the fix, and the only one this mechanism has.
        self.holder.reregister(fresh)
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "")
        self.assertEqual(self.holder.registrations, 3)

    def test_reregistration_is_the_only_way_to_change_the_value(self):
        self.producer.update(self.rows, self.panel)
        before = self.holder.value()
        for _ in range(5):
            self.assertEqual(qml_badge_label(self.producer.build([], []),
                                             "mail"), "")
        self.assertIs(self.holder.value(), before)
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "3")
        for forbidden in ("set", "set_status", "set_counts", "update", "emit",
                          "notify"):
            with self.subTest(forbidden=forbidden):
                self.assertFalse(hasattr(self.holder, forbidden))

    def test_each_update_reregisters_exactly_once(self):
        for _ in range(3):
            self.producer.update(self.rows, self.panel)
        assert_rows(self, (
            ("self.producer.updates", self.assertEqual, lambda: self.producer.updates, lambda: 3),
            ("self.producer.publications", self.assertEqual, lambda: self.producer.publications, lambda: 3),
            ("self.holder.registrations", self.assertEqual, lambda: self.holder.registrations, lambda: 1 + self.producer.updates),
        ))

    def test_a_register_once_producer_is_permanently_stale(self):
        producer = RegisterOnceProducer(self.holder.reregister)
        producer.update(self.rows, self.panel)
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "3")
        for _ in range(5):
            producer.update([], [])
        self.assertEqual(producer.updates, 6)
        self.assertEqual(producer.publications, 1)
        self.assertEqual(self.holder.registrations, 2)
        # The fresh document says nothing is unread; the shell still says 3.
        self.assertEqual(qml_badge_label(producer.last, "mail"), "")
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "3")
        self.assertNotEqual(qml_badge_label(producer.last, "mail"),
                            qml_badge_label(self.holder.value(), "mail"))

    def test_a_later_document_never_mutates_an_earlier_one(self):
        first = self.producer.update(self.rows, self.panel)
        first_copy = as_qvariant(first)
        second = self.producer.update([], [])
        self.assertIsNot(first, second)
        self.assertEqual(as_qvariant(first), first_copy)
        self.assertEqual(qml_badge_label(first, "mail"), "3")
        self.assertEqual(qml_badge_label(second, "mail"), "")
        self.holder.reregister(second)
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "")


# -- rule 3: degradation ---------------------------------------------------
class DegradationTests(unittest.TestCase):
    def setUp(self):
        self.rows = [row("mail", "m1"), row("mail", "m2")]
        self.holder = ContextProperty()
        self.producer = DockBadgeProducer(self.holder.reregister)

    def test_absent_rendered_rows_publish_zero_like_the_shell_seed(self):
        document = self.producer.build(self.rows, None)
        check_document(self, document)
        self.assertEqual(document["status"], STATUS_ABSENT)
        self.assertEqual(document["reason"], REASON_RENDERED_ABSENT)
        self.assertEqual(document["counts"], {})
        self.assertEqual(document["total"], 0)
        self.assertEqual(document["unrendered"], len(self.rows))
        # The two keys QML reads equal what main.cpp already seeds.
        for key, value in SEEDED_DOCUMENT.items():
            with self.subTest(key=key):
                self.assertEqual(document[key], value)

    def test_stale_rendered_rows_publish_zero(self):
        stale = [{"identity": ident("elsewhere"), "app": "chat"}]
        document = self.producer.build(self.rows, stale)
        check_document(self, document)
        assert_rows(self, (
            ("status", self.assertEqual, lambda: document["status"], lambda: STATUS_STALE),
            ("reason", self.assertEqual, lambda: document["reason"], lambda: REASON_RENDERED_STALE),
            ("counts", self.assertEqual, lambda: document["counts"], lambda: {}),
            ("total", self.assertEqual, lambda: document["total"], lambda: 0),
        ))

    def test_absent_and_stale_render_no_badge(self):
        documents = (self.producer.build(self.rows, None),
                     self.producer.build(
                         self.rows, [{"identity": ident("elsewhere"),
                                      "app": "chat"}]))
        for document in documents:
            with self.subTest(status=document["status"]):
                assert_rows(self, (
                    ("status", self.assertNotEqual, lambda: document["status"], lambda: STATUS_OK),
                    ("qml_badge_label(document, \"mail\")", self.assertEqual, lambda: qml_badge_label(document, "mail"), lambda: ""),
                    ("qml_badge_label(document, \"\")", self.assertEqual, lambda: qml_badge_label(document, ""), lambda: ""),
                    ("sum(document[\"counts\"].values())", self.assertEqual, lambda: sum(document["counts"].values()), lambda: 0),
                ))

    def test_a_failed_build_publishes_absent_not_an_empty_ok(self):
        with self.assertRaises(BadgeModelError) as caught:
            build_badge("not a list", [])
        self.assertEqual(caught.exception.code, CODE_BAD_ROWS)

        document = self.producer.build("not a list", [])
        check_document(self, document)
        assert_rows(self, (
            ("status", self.assertEqual, lambda: document["status"], lambda: STATUS_ABSENT),
            ("status #2", self.assertNotEqual, lambda: document["status"], lambda: STATUS_OK),
            ("reason", self.assertEqual, lambda: document["reason"], lambda: REASON_BUILD_FAILED),
            ("counts", self.assertEqual, lambda: document["counts"], lambda: {}),
            ("total", self.assertEqual, lambda: document["total"], lambda: 0),
            ("qml_badge_label(document, \"mail\")", self.assertEqual, lambda: qml_badge_label(document, "mail"), lambda: ""),
            ("status_line", self.assertEqual, lambda: document["status_line"], lambda: STATUS_LINE_BUILD_FAILED),
        ))

    def test_a_hostile_row_sequence_publishes_absent_instead_of_raising(self):
        hostile = HostileList([row("mail", "m1")])
        with self.assertRaises(RuntimeError):
            build_badge(hostile, [])
        document = self.producer.build(hostile, [])
        check_document(self, document)
        assert_rows(self, (
            ("status", self.assertEqual, lambda: document["status"], lambda: STATUS_ABSENT),
            ("reason", self.assertEqual, lambda: document["reason"], lambda: REASON_BUILD_FAILED),
            ("counts", self.assertEqual, lambda: document["counts"], lambda: {}),
        ))

    def test_publishing_absent_clears_a_previous_count(self):
        panel = render(self.rows)
        self.producer.update(self.rows, panel)
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "2")
        self.producer.update("not a list", [])
        assert_rows(self, (
            ("status", self.assertEqual, lambda: self.holder.value()["status"], lambda: STATUS_ABSENT),
            ("counts", self.assertEqual, lambda: self.holder.value()["counts"], lambda: {}),
            ("qml_badge_label(self.holder.value(), \"mail\")", self.assertEqual, lambda: qml_badge_label(self.holder.value(), "mail"), lambda: ""),
        ))

    def test_swallowing_a_failed_build_leaves_the_old_count(self):
        producer = SwallowingProducer(self.holder.reregister)
        producer.update(self.rows, render(self.rows))
        producer.update("not a list", [])
        # The defect: the dock still advertises two unread notifications.
        assert_rows(self, (
            ("producer.publications", self.assertEqual, lambda: producer.publications, lambda: 1),
            ("self.holder.registrations", self.assertEqual, lambda: self.holder.registrations, lambda: 2),
            ("status", self.assertEqual, lambda: producer.last["status"], lambda: STATUS_ABSENT),
            ("qml_badge_label(self.holder.value(), \"mail\")", self.assertEqual, lambda: qml_badge_label(self.holder.value(), "mail"), lambda: "2"),
        ))

    def test_empty_rendered_list_is_a_legitimate_ok_with_no_badge(self):
        document = self.producer.build(self.rows, [])
        check_document(self, document)
        # And it must not be confused with a producer failure.
        assert_rows(self, (
            ("status", self.assertEqual, lambda: document["status"], lambda: STATUS_OK),
            ("reason", self.assertEqual, lambda: document["reason"], lambda: REASON_NONE),
            ("counts", self.assertEqual, lambda: document["counts"], lambda: {}),
            ("unrendered", self.assertEqual, lambda: document["unrendered"], lambda: len(self.rows)),
            ("qml_badge_label(document, \"mail\")", self.assertEqual, lambda: qml_badge_label(document, "mail"), lambda: ""),
            ("status #2", self.assertNotEqual, lambda: document["status"], lambda: STATUS_ABSENT),
        ))

    def test_the_build_failed_reason_is_not_a_model_reason(self):
        self.assertNotIn(REASON_BUILD_FAILED,
                         (REASON_NONE, REASON_RENDERED_ABSENT,
                          REASON_RENDERED_STALE))
        document = self.producer.build(object(), [])
        check_document(self, document)
        self.assertEqual(document["reason"], REASON_BUILD_FAILED)


class ShellGateTests(unittest.TestCase):
    """The dock's own guard, asserted: a status other than ok paints nothing.

    A producer is supposed to publish zero for a degraded status, but the shell
    does not trust that: the status gate runs first, so a hostile or buggy
    document that carries counts under ``stale`` or ``absent`` still paints no
    badge.
    """

    def setUp(self):
        self.holder = ContextProperty()

    def test_the_status_gate_wins_over_a_count(self):
        for status in (STATUS_STALE, STATUS_ABSENT, "", "unknown"):
            document = {"status": status, "counts": {"mail": 5}}
            with self.subTest(status=status):
                self.assertEqual(qml_badge_label(document, "mail"), "")

    def test_a_missing_status_or_counts_map_paints_nothing(self):
        self.assertEqual(qml_badge_label({"counts": {"mail": 5}}, "mail"), "")
        self.assertEqual(qml_badge_label({"status": STATUS_OK}, "mail"), "")
        self.assertEqual(qml_badge_label(None, "mail"), "")
        self.assertEqual(qml_badge_label({"status": STATUS_OK,
                                          "counts": {"mail": True}}, "mail"),
                         "")
        self.assertEqual(qml_badge_label({"status": STATUS_OK,
                                          "counts": {"mail": 0}}, "mail"),
                         "")
        self.assertEqual(qml_badge_label({"status": STATUS_OK,
                                          "counts": {"mail": -3}}, "mail"),
                         "")

    def test_a_later_mutation_of_the_producers_map_cannot_reach_the_shell(self):
        document = {"status": STATUS_OK, "reason": REASON_NONE,
                    "status_line": "", "total": 1, "counts": {"mail": 1},
                    "breakdown": [], "unrendered": 0, "notices": []}
        self.holder.reregister(document)
        self.assertEqual(qml_badge_label(self.holder.value(), "mail"), "1")
        # A producer that edits the map it already registered changes nothing
        # the dock can see: this is why one fresh document per update is the
        # contract, and why an in-place update is a silent freeze.
        document["counts"]["mail"] = 42
        document["status"] = STATUS_STALE
        assert_rows(self, (
            ("self.holder.value()", self.assertIsNot, lambda: self.holder.value(), lambda: document),
            ("qml_badge_label(self.holder.value(), \"mail\")", self.assertEqual, lambda: qml_badge_label(self.holder.value(), "mail"), lambda: "1"),
            ("counts", self.assertEqual, lambda: self.holder.value()["counts"], lambda: {"mail": 1}),
        ))


# -- rule 4: the projection is the only counter ----------------------------
class ProjectionAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.rows = [row("mail", "m1"), row("mail", "m2"),
                     row("mail", "m3"), row("chat", "c1")]
        self.holder = ContextProperty()
        self.producer = DockBadgeProducer(self.holder.reregister)

    def test_counts_exclude_rows_the_panel_did_not_render(self):
        # The panel rendered the first mail row and the chat row only: the
        # other two mail rows are dismissed and absent from the rendered list.
        panel = render([self.rows[0], self.rows[3]])
        document = self.producer.build(self.rows, panel)
        check_document(self, document)
        self.assertEqual(to_plain(document["counts"]),
                         {"chat": 1, "mail": 1})
        self.assertEqual(document["total"], 2)
        self.assertEqual(document["unrendered"], 2)

    def test_the_raw_snapshot_tally_is_not_the_published_count(self):
        panel = render([self.rows[0], self.rows[3]])
        raw = {}
        for item in self.rows:
            raw[item["app_id"]] = raw.get(item["app_id"], 0) + 1
        self.assertEqual(raw, {"mail": 3, "chat": 1})
        document = self.producer.build(self.rows, panel)
        assert_rows(self, (
            ("to_plain(document[\"counts\"])", self.assertNotEqual, lambda: to_plain(document["counts"]), lambda: raw),
            ("total", self.assertEqual, lambda: document["total"], lambda: 2),
            ("total #2", self.assertLess, lambda: document["total"], lambda: sum(raw.values())),
        ))

    def test_a_rendered_identity_under_another_app_is_not_counted(self):
        panel = [{"identity": ident("m1"), "app": "chat"}]
        document = self.producer.build([self.rows[0]], panel)
        check_document(self, document)
        self.assertEqual(document["counts"], {})
        self.assertEqual(document["unrendered"], 1)
        self.assertTrue(any("different application" in notice
                            for notice in document["notices"]))
        self.assertEqual(qml_badge_label(document, "mail"), "")

    def test_a_duplicate_identity_counts_once(self):
        duplicated = [row("mail", "m1"), row("mail", "m1")]
        document = self.producer.build(duplicated, render(duplicated))
        check_document(self, document)
        assert_rows(self, (
            ("to_plain(document[\"counts\"])", self.assertEqual, lambda: to_plain(document["counts"]), lambda: {"mail": 1}),
            ("len(document[\"breakdown\"])", self.assertEqual, lambda: len(document["breakdown"]), lambda: 1),
            ("suppressed", self.assertEqual, lambda: document["breakdown"][0]["suppressed"], lambda: 1),
            ("total", self.assertEqual, lambda: document["total"], lambda: 1),
        ))

    def test_read_rows_are_not_counted(self):
        panel = render(self.rows)
        read = {item["identity"]: True for item in self.rows}
        document = self.producer.build(self.rows, panel, read_state=read)
        check_document(self, document)
        assert_rows(self, (
            ("status", self.assertEqual, lambda: document["status"], lambda: STATUS_OK),
            ("counts", self.assertEqual, lambda: document["counts"], lambda: {}),
            ("total", self.assertEqual, lambda: document["total"], lambda: 0),
            ("qml_badge_label(document, \"mail\")", self.assertEqual, lambda: qml_badge_label(document, "mail"), lambda: ""),
        ))

    def test_the_producer_takes_no_counts_of_its_own(self):
        panel = render(self.rows)
        with self.assertRaises(TypeError):
            self.producer.build(self.rows, panel, counts={"mail": 9})
        with self.assertRaises(TypeError):
            self.producer.build(self.rows, panel, total=9)
        document = self.producer.build(self.rows, panel)
        self.assertEqual(document["total"], 4)


if __name__ == "__main__":
    unittest.main()
