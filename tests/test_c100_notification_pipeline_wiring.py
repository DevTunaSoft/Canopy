"""Contract tests for the notification pipeline: producer vs. content.

The measured breakage (#1108) was one conflation: the wire record used
``source`` for the *application name* while the trusted snapshot gate compared
``source`` to the single producer identity ``host-events``. No value satisfied
both, so a real D-Bus notification could not reach a row.

This module pins the separation:

* ``source``      the producer identity, always ``host-events`` (gate field)
* ``app``         the application name the delegate draws
* ``title``/``body`` the summary and body
* ``topic``       the freedesktop category (display content)
* ``arrival``     the epoch second the notification was received

It also pins the gate's remaining job - a record whose producer is not
``host-events`` is still rejected - and the compiled-shell ordering rule
(the model context property is registered before the panel is created).

Run with::

    python -m unittest tests.test_c100_notification_pipeline_wiring -v
"""
from __future__ import annotations

import re
import time
import unittest
from pathlib import Path

from canopy_features.notifications.dbus_source import (
    ARRIVAL_OUT_OF_RANGE,
    INVALID_ARGUMENT_TYPE,
    MAX_ARRIVAL,
    MODEL_FIELDS,
    NotifyRefusal,
    NotifyRow,
    SOURCE,
    translate_notify,
)
from canopy_features.notifications.host_snapshot_producer import (
    ALLOWED_TOPICS,
    NOTIFICATION_RECORD_KEYS,
    RECORD_KEYS,
    SnapshotProducerError,
    compose,
)
from canopy_features.notifications.panel_model import NotificationPanelModel
from tests.notification_support import FakeStore
from tests.subtest_tables_support import assert_rows

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
CENTRE = (CLASSIC / "NotificationCenter.qml").read_text(encoding="utf-8")
MAIN_QML = (CLASSIC / "Main.qml").read_text(encoding="utf-8")
MAIN_CPP = (CLASSIC / "main.cpp").read_text(encoding="utf-8")
CLOCK = (CLASSIC / "ClockLabel.qml").read_text(encoding="utf-8")

APP = "Slack"
SUMMARY = "Deploy finished"
BODY = "build 42 is live"
CATEGORY = "im"
ARRIVAL = 1_764_880_000


def translate(app=APP, summary=SUMMARY, body=BODY, *, category=CATEGORY,
              arrival: object = ARRIVAL, urgency=2, replaces_id=0,
              assigned_id=1):
    hints = {}
    if category is not None:
        hints["category"] = category
    if urgency is not None:
        hints["urgency"] = urgency
    return translate_notify(app, replaces_id, "", summary, body, [], hints,
                            5000, assigned_id=assigned_id, arrival=arrival)


def record(**overrides):
    row = translate().as_dict()
    row.update(overrides)
    return row


def render(*records):
    return NotificationPanelModel(FakeStore()).render(list(records))


def balanced_body(source, header):
    """Balanced-brace body of one QML function."""
    if source.count(header) != 1:
        raise AssertionError("%r found %d times" % (header, source.count(header)))
    start = source.index(header)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening:index + 1]
    raise AssertionError("unbalanced body for " + header)


def centre_block():
    start = MAIN_QML.index("NotificationCenter {")
    block = MAIN_QML[start:]
    return block[:block.index("\n    }")]


class ProducerIsNotContentTests(unittest.TestCase):
    def test_source_is_the_fixed_producer_not_the_app_name(self):
        row = translate()
        assert_rows(self, (
            ('row.source', self.assertEqual, lambda: row.source, lambda: SOURCE),
            ('row.source', self.assertEqual, lambda: row.source, lambda: 'host-events'),
            ('row.app', self.assertEqual, lambda: row.app, lambda: APP),
            ('row.source', self.assertNotEqual, lambda: row.source, lambda: row.app),
        ))

    def test_as_dict_carries_the_seven_record_keys(self):
        row = translate()
        self.assertEqual(set(row.as_dict()), set(MODEL_FIELDS))
        self.assertEqual(set(row.as_dict()), set(NOTIFICATION_RECORD_KEYS))

    def test_application_name_is_display_content(self):
        row = record(app="Firefox")
        self.assertEqual(row["app"], "Firefox")
        self.assertEqual(row["source"], "host-events")

    def test_arrival_is_carried_from_the_transport(self):
        row = translate(arrival=ARRIVAL)
        self.assertIsInstance(row.arrival, int)
        self.assertEqual(row.arrival, ARRIVAL)
        self.assertEqual(row.as_dict()["arrival"], ARRIVAL)

    def test_arrival_defaults_to_the_translation_moment(self):
        before = int(time.time())
        row = translate(arrival=None)
        after = int(time.time())
        self.assertTrue(before <= row.arrival <= after)

    def test_arrival_out_of_range_is_refused(self):
        refusal = translate(arrival=-1)
        self.assertIsInstance(refusal, NotifyRefusal)
        self.assertEqual(refusal.code, ARRIVAL_OUT_OF_RANGE)
        self.assertEqual(translate(arrival=MAX_ARRIVAL + 1).code,
                         ARRIVAL_OUT_OF_RANGE)

    def test_non_integer_arrival_is_refused(self):
        self.assertEqual(translate(arrival="2026-12-04").code,
                         INVALID_ARGUMENT_TYPE)


class GateAdmitsOneProducerTests(unittest.TestCase):
    def test_gate_accepts_the_translated_notification_record(self):
        snapshot = compose([translate().as_dict()])
        self.assertEqual(len(snapshot.records), 1)
        wire = snapshot.records[0].as_dict()
        assert_rows(self, (
            ("wire['source']", self.assertEqual, lambda: wire['source'], lambda: 'host-events'),
            ("wire['app']", self.assertEqual, lambda: wire['app'], lambda: APP),
            ("wire['topic']", self.assertEqual, lambda: wire['topic'], lambda: CATEGORY),
            ("wire['arrival']", self.assertEqual, lambda: wire['arrival'], lambda: ARRIVAL),
        ))

    def test_gate_rejects_a_record_whose_producer_is_not_host_events(self):
        with self.assertRaises(SnapshotProducerError) as caught:
            compose([record(source="Slack")])
        self.assertIn("source", str(caught.exception))

    def test_application_name_cannot_impersonate_the_producer(self):
        # The app name is `host-events`; the producer is still `Slack`. The
        # gate compares the producer field only, so the record is rejected.
        with self.assertRaises(SnapshotProducerError):
            compose([record(source="Slack", app="host-events")])

    def test_gate_rejects_a_notification_record_without_arrival(self):
        wire = record()
        del wire["arrival"]
        with self.assertRaises(SnapshotProducerError):
            compose([wire])

    def test_gate_rejects_a_non_integer_arrival(self):
        with self.assertRaises(SnapshotProducerError):
            compose([record(arrival="2026-12-04")])

    def test_gate_keeps_the_host_event_topic_contract(self):
        host = {"id": "host-events:app.catalog.changed:1",
                "title": "Catalogue changed", "body": "item_count=1",
                "source": "host-events", "topic": "wifi.scan.changed"}
        with self.assertRaises(SnapshotProducerError):
            compose([host])

    def test_host_event_and_notification_shapes_are_distinct(self):
        self.assertEqual(RECORD_KEYS, {"id", "title", "body", "source",
                                       "topic"})
        self.assertNotEqual(RECORD_KEYS, NOTIFICATION_RECORD_KEYS)

    def test_host_event_projection_keeps_its_five_keys(self):
        from canopy_features.notifications.host_snapshot_producer import (
            HostSnapshotProducer,
        )
        producer = HostSnapshotProducer()
        try:
            producer.publish("app.catalog.changed", {"item_count": 1})
            wire = producer.snapshot().records[0].as_dict()
        finally:
            producer.close()
        self.assertEqual(set(wire), RECORD_KEYS)
        self.assertNotIn("app", wire)
        self.assertNotIn("arrival", wire)


class PanelRowTests(unittest.TestCase):
    def test_panel_row_maps_app_not_the_producer(self):
        view = render(translate().as_dict())
        self.assertEqual(len(view.rows), 1)
        self.assertEqual(view.rows[0].app, APP)
        self.assertNotEqual(view.rows[0].app, "host-events")

    def test_panel_row_carries_the_arrival_time(self):
        view = render(translate().as_dict())
        self.assertEqual(view.rows[0].arrival, ARRIVAL)

    def test_panel_row_serialises_arrival(self):
        view = render(translate().as_dict())
        self.assertIn("arrival", view.rows[0].as_dict())
        self.assertEqual(view.rows[0].as_dict()["arrival"], ARRIVAL)

    def test_host_event_row_still_falls_back_to_source_as_app(self):
        # A host event has no `app`; the panel keeps its historical display
        # mapping so existing host-event rows are unchanged.
        host = {"id": "host-events:app.catalog.changed:1",
                "title": "Catalogue changed", "body": "item_count=1",
                "source": "host-events", "topic": "app.catalog.changed"}
        view = render(host)
        self.assertEqual(view.rows[0].app, "host-events")

    def test_host_event_row_has_no_invented_arrival(self):
        host = {"id": "host-events:app.catalog.changed:1",
                "title": "Catalogue changed", "body": "item_count=1",
                "source": "host-events", "topic": "app.catalog.changed"}
        self.assertIsNone(render(host).rows[0].arrival)

    def test_empty_app_name_does_not_fall_back_to_the_producer(self):
        # A notification record always carries `app`, even when empty; it must
        # not be replaced by the producer identity from `source`.
        self.assertEqual(render(record(app="")).rows[0].app, "")


class QmlRecordContractTests(unittest.TestCase):
    def test_valid_record_gates_on_the_producer_field(self):
        body = balanced_body(CENTRE, "function validRecord(record) {")
        self.assertIn("record.source !== hostEventSource", body)
        self.assertNotIn("record.app !== hostEventSource", body)

    def test_valid_record_accepts_app_and_arrival(self):
        body = balanced_body(CENTRE, "function validRecord(record) {")
        self.assertIn("record.app", body)
        self.assertIn("record.arrival", body)
        self.assertIn("4102444800", body)

    def test_reload_hands_app_and_arrival_to_the_model(self):
        body = balanced_body(CENTRE, "function reload() {")
        # Strengthened by the composition with #1119's buffer: the projection
        # copies the sender and the arrival ONLY when the record carries them.
        # The buffer's gate is the same `compose()` as the snapshot producer,
        # and `app: undefined` would be a seventh key the gate refuses - which
        # would refuse every five-key host-event row, and its whole batch.
        assert_rows(self, (
            ("'projected.app = record.app'", self.assertIn, lambda: 'projected.app = record.app', lambda: body),
            ("'projected.arrival = record.arrival'", self.assertIn, lambda: 'projected.arrival = record.arrival', lambda: body),
            ("'typeof record.app !== 'undefined''", self.assertIn, lambda: 'typeof record.app !== "undefined"', lambda: body),
            ("'panelModel.render(accepted)'", self.assertIn, lambda: 'panelModel.render(accepted)', lambda: body),
        ))

    def test_delegate_draws_the_sender_and_the_arrival(self):
        start = CENTRE.index('objectName: "canopyNotificationRow"')
        delegate = CENTRE[start:]
        delegate = delegate[:delegate.index("\n            }")]
        self.assertIn("modelData.app", delegate)
        self.assertIn("modelData.arrival", delegate)
        self.assertIn("Qt.formatTime(", delegate)

    def test_delegate_uses_the_trees_existing_time_pattern(self):
        # The top-bar clock already formats local time with this exact pattern.
        self.assertIn('Qt.formatTime(currentTime, "h:mm AP")', CLOCK)
        self.assertIn('"h:mm AP"', CENTRE)


class CompiledShellOrderTests(unittest.TestCase):
    def test_main_qml_binds_the_panel_model(self):
        block = centre_block()
        self.assertIn("controller:", block)
        self.assertIn("panelModel:", block)
        self.assertIn("canopyNotificationPanelModel", block)

    def test_main_cpp_registers_the_model_before_the_panel_is_created(self):
        # #1078's reachability rule: a root-context property is registered
        # before the component that reads it is created.
        registered = MAIN_CPP.index(
            'QStringLiteral("canopyNotificationPanelModel")')
        created = MAIN_CPP.index(
            'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))')
        self.assertLess(registered, created)

    def test_main_cpp_registers_the_context_property_once(self):
        self.assertEqual(
            MAIN_CPP.count('QStringLiteral("canopyNotificationPanelModel")'), 1)

    def test_bridge_reads_the_app_field_before_the_producer_fallback(self):
        start = MAIN_CPP.index("class NotificationPanelModelBridge")
        bridge = MAIN_CPP[start:MAIN_CPP.index("// Read-only QML face", start)]
        self.assertIn('QStringLiteral("app")', bridge)
        self.assertIn('QStringLiteral("source")', bridge)
        self.assertLess(bridge.index('QStringLiteral("app")'),
                        bridge.index('QStringLiteral("source")'))


class NegativeControlTests(unittest.TestCase):
    """Restore the conflated gate and show it fails; the repair is real."""

    def _conflated_gate(self, wire):
        # The pre-fix rule: exactly five keys, producer must be host-events,
        # and the *category* had to be one of the four host bus topics.
        if set(wire) != set(RECORD_KEYS):
            raise SnapshotProducerError("record has an unexpected key set")
        if wire["topic"] not in ALLOWED_TOPICS:
            raise SnapshotProducerError("unsupported host event topic")
        if wire["source"] != "host-events":
            raise SnapshotProducerError("unsupported snapshot source")
        return wire

    def test_conflated_gate_rejects_the_real_translated_record(self):
        with self.assertRaises(SnapshotProducerError):
            self._conflated_gate(translate().as_dict())

    def test_conflated_gate_rejects_the_pre_fix_app_as_source_record(self):
        old = {"id": "1", "title": SUMMARY, "body": BODY,
               "source": APP, "topic": CATEGORY}
        with self.assertRaises(SnapshotProducerError):
            self._conflated_gate(old)

    def test_old_source_to_app_mapping_shows_the_producer(self):
        wire = translate().as_dict()
        old_app = wire["source"]          # the pre-fix mapping
        self.assertEqual(old_app, "host-events")
        self.assertNotEqual(old_app, APP)
        # The repaired model maps `app`, so the sender survives.
        self.assertEqual(render(wire).rows[0].app, APP)


class EndToEndTests(unittest.TestCase):
    def test_translated_row_reaches_a_model_row_intact(self):
        row = translate()
        snapshot = compose([row.as_dict()])
        view = NotificationPanelModel(FakeStore()).render(snapshot)
        self.assertEqual(len(view.rows), 1)
        drawn = view.rows[0]
        assert_rows(self, (
            ('drawn.app', self.assertEqual, lambda: drawn.app, lambda: APP),
            ('drawn.summary', self.assertEqual, lambda: drawn.summary, lambda: SUMMARY),
            ('drawn.body', self.assertEqual, lambda: drawn.body, lambda: BODY),
            ('drawn.topic', self.assertEqual, lambda: drawn.topic, lambda: CATEGORY),
            ('drawn.arrival', self.assertEqual, lambda: drawn.arrival, lambda: ARRIVAL),
        ))
        self.assertTrue(drawn.dismiss_available)

    def test_two_senders_are_two_rows_with_their_own_names(self):
        first = translate(app="Slack", assigned_id=1)
        second = translate(app="Mail", assigned_id=2)
        view = NotificationPanelModel(FakeStore()).render(
            [first.as_dict(), second.as_dict()])
        self.assertEqual({row.app for row in view.rows}, {"Slack", "Mail"})

    def test_a_foreign_producer_never_reaches_a_row(self):
        wire = translate().as_dict()
        wire["source"] = APP
        with self.assertRaises(SnapshotProducerError):
            compose([wire])


if __name__ == "__main__":
    unittest.main(verbosity=2)
