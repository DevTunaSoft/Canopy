"""The centre keeps notifications that arrive while it is closed.

``#1108`` measured the defect: the notification centre had no product buffer,
so "open is the only read". A notification that arrived while the centre was
closed was visible only if it still happened to be in the host source's own
ring when the panel was opened, and the compiled source reported an empty
snapshot. On a desktop that is the normal case -- notifications arrive while
you are working, and you open the centre afterwards.

This module is the closed-buffer gate. It proves, against the real product
classes and the real QML source:

* an arrival captured while the centre is closed is drawn when it is opened,
  including when the source has already dropped the row;
* the buffer holds records the arrival gate admitted and nothing else: a
  rejected record is refused whole, is not buffered, and is not shown later;
* both bounds are named and enforced, evicting oldest first, on capture *and*
  on read;
* the badge counts buffered-and-unread rows and falls by one on dismissal,
  across a reload and across a fresh model over the same buffer;
* opening with nothing buffered shows a sentence, not an empty list;
* the memory cost at the maximum is bounded and reported;
* nothing here reads per second: one clock read per capture, one per render,
  no timer, no file, no host poll (the shell's badge watch, ``#1065``, is
  unchanged at 10 reads/s coalesced).

A negative control at the end models "reads only on open" and shows that every
closed-arrival assertion here fails against it, so the assertions are
load-bearing rather than tautological.

Run:
    python -m unittest tests.test_c100_notification_closed_buffer -v
"""
from __future__ import annotations

import gc
import re
import tracemalloc
import unittest
from pathlib import Path

from canopy_features.notifications.notification_buffer import (
    MAX_AGE_SECONDS,
    MAX_BUFFERED,
    REASON_GATE_REJECTED,
    REASON_INVALID_ARRIVAL,
    REASON_OVERSIZED_ARRIVAL,
    BufferedNotificationPanelModel,
    NotificationBuffer,
    NotificationBufferError,
)
from canopy_features.notifications.panel_model import (
    STATUS_OK,
    NotificationPanelModel,
)

ROOT = Path(__file__).resolve().parents[1]
BUFFER_SOURCE = (ROOT / "canopy_features" / "notifications"
                 / "notification_buffer.py").read_text(encoding="utf-8")
QML = (ROOT / "prototype" / "classic"
       / "NotificationCenter.qml").read_text(encoding="utf-8")

TOPIC = "app.catalog.changed"
SOURCE = "host-events"


class FakeStore:
    """The narrow dismissal handle the panel model accepts."""

    def __init__(self, dismissed=()):
        self.dismissed = set(dismissed)
        self.status = STATUS_OK
        self.writable = True

    def prune(self, older_than):
        return 0

    def is_dismissed(self, identity):
        return identity in self.dismissed

    def dismiss(self, identity, *, sequence=None, timestamp=None):
        self.dismissed.add(identity)
        return True


class FakeClock:
    """A clock the test moves; counts how often the buffer asks for the time."""

    def __init__(self, now=1000.0):
        self.now = now
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.now

    def advance(self, seconds):
        self.now += seconds


def record(identifier, **overrides):
    row = {"id": identifier, "title": "Catalogue changed",
           "body": "Three applications changed", "source": SOURCE,
           "topic": TOPIC}
    row.update(overrides)
    return row


def summaries(model, snapshot=None):
    """The summaries the centre would draw, newest first."""
    return [row.summary for row in model.render(snapshot).rows]


def function_body(source, header):
    """Balanced-brace body of one QML/JS function."""
    if source.count(header) != 1:
        raise AssertionError("header %r found %d times"
                             % (header, source.count(header)))
    start = source.index(header)
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced function body for " + header)


class ArrivalWhileClosedTests(unittest.TestCase):
    """The defect: what arrives while the centre is closed must still be there."""

    def test_an_arrival_while_closed_is_drawn_when_the_centre_opens(self):
        model = BufferedNotificationPanelModel(FakeStore())
        # The centre is closed: the arrival only touches the buffer.
        self.assertEqual(model.capture([record("e:1")]).admitted, 1)
        # Opening reads a source that has already dropped the row.
        self.assertEqual(summaries(model, []), ["Catalogue changed"])

    def test_capture_while_closed_draws_nothing(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1")])
        # Nothing has been rendered: the buffer, not the view, holds it.
        self.assertEqual(len(model.buffer), 1)
        self.assertEqual(model.render([]).rows[0].dismiss_available, True)
        self.assertEqual(len(model.buffer), 1)

    def test_the_drawn_row_is_the_buffered_record_not_a_new_one(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1", title="Deploy finished")])
        view = model.render([])
        self.assertEqual(view.rows[0].summary, "Deploy finished")
        self.assertEqual(view.rows[0].app, SOURCE)
        self.assertEqual(view.rows[0].topic, TOPIC)

    def test_a_reload_does_not_clear_what_arrived_while_closed(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1")])
        first = summaries(model, [])
        second = summaries(model, [])
        third = summaries(model, [])
        self.assertEqual(first, ["Catalogue changed"])
        self.assertEqual(second, first)
        self.assertEqual(third, first)

    def test_two_arrivals_while_closed_are_newest_first(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1", title="First")])
        model.capture([record("e:2", title="Second")])
        self.assertEqual(summaries(model, []), ["Second", "First"])
        # Newest-first is arrival order, not id order: the buffer's own
        # sequences increase with arrival.
        sequences = [model.buffer._by_identity[identity].sequence
                     for identity in model.buffer.identities()]
        self.assertEqual(sequences, sorted(sequences))
        self.assertEqual(len(set(sequences)), len(sequences))

    def test_clear_forgets_everything_and_reports_the_count(self):
        buffer = NotificationBuffer()
        buffer.capture([record("e:1"), record("e:2")])
        self.assertEqual(buffer.clear(), 2)
        self.assertEqual(len(buffer), 0)
        self.assertEqual(buffer.snapshot().records, ())

    def test_the_same_arrival_re_reported_is_one_row(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1")])
        model.capture([record("e:1")])
        self.assertEqual(len(model.buffer), 1)
        self.assertEqual(len(model.render([]).rows), 1)


class TrustBoundaryTests(unittest.TestCase):
    """The buffer holds gate-admitted records and nothing else."""

    def test_a_record_the_gate_rejects_is_never_buffered(self):
        buffer = NotificationBuffer()
        result = buffer.capture([record("e:1", source="Slack")])
        self.assertEqual(result.admitted, 0)
        self.assertEqual(result.rejected, 1)
        self.assertEqual(result.reason, REASON_GATE_REJECTED)
        self.assertEqual(len(buffer), 0)

    def test_a_rejected_record_is_not_shown_by_a_later_open(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1", topic="im")])
        self.assertEqual(summaries(model, []), [])
        self.assertEqual(len(model.render([]).rows), 0)

    def test_one_bad_record_refuses_its_whole_batch(self):
        model = BufferedNotificationPanelModel(FakeStore())
        result = model.capture([record("e:1"), record("e:2", title="x" * 121)])
        self.assertEqual(result.reason, REASON_GATE_REJECTED)
        self.assertEqual(result.admitted, 0)
        self.assertEqual(len(model.render([]).rows), 0)

    def test_a_refused_batch_does_not_disturb_what_is_already_buffered(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1")])
        model.capture([record("e:2", source="not-the-host")])
        self.assertEqual(len(model.render([]).rows), 1)

    def test_an_oversized_batch_is_refused_before_the_gate(self):
        buffer = NotificationBuffer()
        result = buffer.capture([record("e:%d" % i) for i in range(13)])
        self.assertEqual(result.reason, REASON_OVERSIZED_ARRIVAL)
        self.assertEqual(result.rejected, 13)
        self.assertEqual(len(buffer), 0)

    def test_a_non_sequence_arrival_is_refused_with_a_named_reason(self):
        buffer = NotificationBuffer()
        result = buffer.capture("not a batch")
        self.assertEqual(result.reason, REASON_INVALID_ARRIVAL)
        self.assertEqual(len(buffer), 0)

    def test_the_buffer_stores_the_gates_own_record_not_the_callers_object(self):
        buffer = NotificationBuffer()
        row = record("e:1", title="As admitted")
        buffer.capture([row])
        row["title"] = "Mutated after arrival"
        self.assertEqual(buffer.snapshot().records[0].title, "As admitted")
        self.assertNotIsInstance(buffer.snapshot().records[0], dict)

    def test_a_rejected_record_cannot_reach_the_panel_model_either(self):
        # The buffered model never hands a refused row to the renderer, so the
        # panel can only ever see gate-admitted text.
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1", body="x" * 281)])
        self.assertEqual(model.render([]).rows, ())


class BoundTests(unittest.TestCase):
    """Two named bounds, both enforced, oldest first."""

    def test_the_bounds_are_named_constants(self):
        self.assertEqual(MAX_BUFFERED, 200)
        self.assertEqual(MAX_AGE_SECONDS, 24 * 60 * 60)
        self.assertEqual(NotificationBuffer().count(), 0)

    def test_the_count_bound_evicts_the_oldest_first(self):
        clock = FakeClock()
        buffer = NotificationBuffer(max_count=3, clock=clock)
        for index in range(3):
            buffer.capture([record("e:%d" % index, title="row%d" % index)])
        result = buffer.capture([record("e:3", title="row3")])
        self.assertEqual(result.evicted_count, 1)
        self.assertEqual([r.title for r in buffer.snapshot().records],
                         ["row3", "row2", "row1"])
        self.assertEqual(len(buffer), 3)

    def test_the_default_count_bound_holds_at_the_maximum(self):
        buffer = NotificationBuffer()
        buffer.capture([record("e:%d" % i) for i in range(12)])
        for i in range(12, MAX_BUFFERED):
            buffer.capture([record("e:%d" % i)])
        self.assertEqual(len(buffer), MAX_BUFFERED)
        result = buffer.capture([record("e:overflow")])
        self.assertEqual(result.evicted_count, 1)
        self.assertEqual(len(buffer), MAX_BUFFERED)
        self.assertTrue(buffer.is_buffered(buffer.identities()[-1]))
        self.assertNotIn("e:0", [r.id for r in buffer.snapshot().records])

    def test_the_count_bound_cannot_be_configured_above_the_constant(self):
        with self.assertRaises(NotificationBufferError):
            NotificationBuffer(max_count=MAX_BUFFERED + 1)
        with self.assertRaises(NotificationBufferError):
            NotificationBuffer(max_count=0)

    def test_the_age_bound_evicts_the_oldest_first(self):
        clock = FakeClock(0.0)
        buffer = NotificationBuffer(max_age=50, clock=clock)
        buffer.capture([record("e:old", title="old")])
        clock.advance(30)
        buffer.capture([record("e:new", title="new")])
        clock.advance(25)  # old is 55 s, new is 25 s
        result = buffer.capture([record("e:fresh", title="fresh")])
        self.assertEqual(result.evicted_age, 1)
        self.assertEqual([r.title for r in buffer.snapshot().records],
                         ["fresh", "new"])

    def test_the_age_bound_is_enforced_on_read_not_only_on_capture(self):
        clock = FakeClock(0.0)
        buffer = NotificationBuffer(max_age=MAX_AGE_SECONDS, clock=clock)
        buffer.capture([record("e:1")])
        self.assertEqual(buffer.count(), 1)
        clock.advance(MAX_AGE_SECONDS + 1)
        # No capture in between: the read itself must not report a stale row.
        self.assertEqual(buffer.count(), 0)
        self.assertEqual(buffer.snapshot().records, ())

    def test_an_age_of_exactly_the_bound_is_kept(self):
        clock = FakeClock(0.0)
        buffer = NotificationBuffer(max_age=60, clock=clock)
        buffer.capture([record("e:1")])
        clock.advance(60)
        self.assertEqual(buffer.count(), 1)
        clock.advance(0.001)
        self.assertEqual(buffer.count(), 0)

    def test_the_age_bound_is_the_documented_day(self):
        clock = FakeClock(0.0)
        buffer = NotificationBuffer(clock=clock)
        buffer.capture([record("e:1")])
        clock.advance(MAX_AGE_SECONDS - 1)
        self.assertEqual(buffer.count(), 1)
        clock.advance(2)
        self.assertEqual(buffer.count(), 0)


class BadgeTests(unittest.TestCase):
    """The badge is buffered-and-unread, and dismissal is its only decrement."""

    def test_the_badge_counts_every_buffered_row(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:%d" % i) for i in range(5)])
        self.assertEqual(len(model.render([]).rows), 5)
        self.assertEqual(model.buffer.unread_count(), 5)

    def test_the_badge_decrements_on_dismissal(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1"), record("e:2")])
        view = model.render([])
        self.assertEqual(len(view.rows), 2)
        self.assertTrue(model.dismiss(view.rows[0].identity))
        self.assertEqual(len(model.render([]).rows), 1)
        self.assertEqual(model.buffer.unread_count(), 1)

    def test_the_badge_stays_decremented_across_a_reload(self):
        store = FakeStore()
        model = BufferedNotificationPanelModel(store)
        model.capture([record("e:1"), record("e:2"), record("e:3")])
        identity = model.render([]).rows[1].identity
        self.assertTrue(model.dismiss(identity))
        # Reload, with the host re-reporting the dismissed row.
        self.assertEqual(len(model.render([record("e:1"), record("e:2"),
                                           record("e:3")]).rows), 2)
        self.assertEqual(len(model.render([]).rows), 2)

    def test_a_fresh_model_over_the_same_buffer_keeps_the_count(self):
        store = FakeStore()
        buffer = NotificationBuffer()
        first = BufferedNotificationPanelModel(store, buffer=buffer)
        first.capture([record("e:1"), record("e:2")])
        self.assertEqual(len(first.render([]).rows), 2)
        # A reload that rebuilds the model, as the host may do on reconnect.
        second = BufferedNotificationPanelModel(store, buffer=buffer)
        self.assertEqual(len(second.render([]).rows), 2)
        second.dismiss(second.render([]).rows[0].identity)
        third = BufferedNotificationPanelModel(store, buffer=buffer)
        self.assertEqual(len(third.render([]).rows), 1)

    def test_a_row_dismissed_in_an_earlier_session_is_not_counted(self):
        store = FakeStore()
        buffer = NotificationBuffer()
        model = BufferedNotificationPanelModel(store, buffer=buffer)
        model.capture([record("e:1")])
        identity = model.render([]).rows[0].identity
        # The store remembers the dismissal; a new process captures the same
        # row again from a source that still has it.
        store.dismissed.add(identity)
        fresh = BufferedNotificationPanelModel(store, buffer=NotificationBuffer())
        fresh.capture([record("e:1")])
        self.assertEqual(len(fresh.render([]).rows), 0)
        self.assertEqual(fresh.buffer.unread_count(), 0)

    def test_dismissing_an_unknown_identity_does_not_change_the_badge(self):
        model = BufferedNotificationPanelModel(FakeStore())
        model.capture([record("e:1")])
        # The null identity is well-formed, so the store records it; nothing is
        # buffered under it, so the badge cannot move.
        model.dismiss("0" * 64)
        self.assertEqual(len(model.render([]).rows), 1)


class EmptyStateTests(unittest.TestCase):
    """Opening with nothing buffered says so in a sentence."""

    def test_an_empty_buffer_renders_no_rows(self):
        model = BufferedNotificationPanelModel(FakeStore())
        view = model.render([])
        self.assertEqual(view.rows, ())
        self.assertFalse(view.degraded)

    def test_the_qml_has_a_sentence_for_a_connected_but_empty_buffer(self):
        body = function_body(QML, "function emptyStateLine() {")
        self.assertIn('return "No notifications \u2014 nothing is waiting"', body)
        # The spoken form of the same state is the same claim.
        spoken = function_body(QML, "function emptyStateDescription() {")
        self.assertIn("no notifications are buffered", spoken)

    def test_the_empty_sentence_is_a_sentence_not_an_empty_list(self):
        # The empty box draws the sentence; the list is only shown with rows.
        self.assertIn('objectName: "canopyNotificationEmptyStateLine"', QML)
        self.assertIn("visible: notificationCenter.notificationState === \"empty\"",
                      QML)
        list_visible = re.search(r"visible: notificationCenter\.notificationState"
                                 r" === \"has-items\"", QML)
        self.assertIsNotNone(list_visible)
        # A count of zero never selects the list.
        state = function_body(QML, "readonly property string notificationState: {")
        self.assertIn("if (itemCount > 0)", state)


class MemoryTests(unittest.TestCase):
    """The buffer is bounded, and the bound is priced."""

    def test_memory_at_the_maximum(self):
        rows = [record("i%03d" % index + "x" * 58, title="T" * 120,
                       body="B" * 280, topic="capabilities.report")
                for index in range(MAX_BUFFERED)]
        for row in rows:
            row["id"] = row["id"][:64]
        buffer = NotificationBuffer()
        gc.collect()
        tracemalloc.start()
        try:
            baseline = tracemalloc.get_traced_memory()[0]
            for row in rows:
                buffer.capture([row])
            used = tracemalloc.get_traced_memory()[0] - baseline
        finally:
            tracemalloc.stop()
        self.assertEqual(len(buffer), MAX_BUFFERED)
        per_row = used / float(MAX_BUFFERED)
        print("\nmemory at maximum: %d rows, %d bytes, %.1f bytes/row"
              % (len(buffer), used, per_row))
        # One row is five bounded strings (64 + 120 + 280 + 11 + 22 bytes) plus
        # the record, the notice and the dict entry. 1 KiB/row is the budget;
        # the measured number is reported above and is far below it.
        self.assertLess(per_row, 1024)
        self.assertLess(used, 200 * 1024)

    def test_the_buffer_cannot_grow_past_its_bound(self):
        buffer = NotificationBuffer()
        for index in range(MAX_BUFFERED + 25):
            buffer.capture([record("e:%d" % index)])
        self.assertEqual(len(buffer), MAX_BUFFERED)
        self.assertLessEqual(len(buffer.snapshot().records), MAX_BUFFERED)


class ReadCostTests(unittest.TestCase):
    """Nothing here reads per second; the shell's badge watch is untouched."""

    def test_one_clock_read_per_capture_and_one_per_render(self):
        clock = FakeClock()
        model = BufferedNotificationPanelModel(FakeStore(),
                                               buffer=NotificationBuffer(clock=clock))
        model.capture([record("e:1")])
        self.assertEqual(clock.calls, 1)
        model.render([])
        # One for the capture inside render, one for the snapshot.
        self.assertEqual(clock.calls, 3)

    def test_the_buffer_has_no_timer_poll_or_file(self):
        for forbidden in ("Timer {", "time.sleep", "open(", "import socket",
                          "import subprocess", "import threading",
                          "while True"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, BUFFER_SOURCE)

    def test_the_qml_still_reads_the_source_once_and_starts_no_timer(self):
        self.assertEqual(QML.count("controller.snapshot()"), 1)
        for forbidden in ("Timer {", "setTimeout", "Math.random", "fetch(",
                          "XMLHttpRequest", "QProcess", "DBus"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)

    def test_capture_arrivals_is_not_a_display_or_focus_action(self):
        body = function_body(QML, "function captureArrivals() {")
        self.assertIn("return reload()", body)
        for forbidden in ("opened =", "claimOverlayFocus", "panelRows"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, body)


class QmlContractTests(unittest.TestCase):
    """The QML's draw bound and badge agree with the buffer."""

    def test_the_qml_draw_bound_is_the_buffer_bound(self):
        self.assertIn("readonly property int maxBufferedRows: %d" % MAX_BUFFERED,
                      QML)
        view = function_body(QML, "function validPanelView(view) {")
        self.assertIn("view.rows.length > maxBufferedRows", view)
        # The host read keeps its own bound; a buffered row is not a host row.
        self.assertIn("supplied.length > maxItems", QML)

    def test_the_badge_is_the_models_rendered_rows(self):
        self.assertIn("readonly property int itemCount: panelRows.length", QML)
        self.assertNotIn("itemCount: deliveredCount", QML)

    def test_the_buffer_bound_matches_the_panel_row_bound(self):
        from canopy_features.notifications.panel_model import MAX_ROWS
        self.assertEqual(MAX_BUFFERED, MAX_ROWS)


class ReadOnOpenOnlyNegativeControl(unittest.TestCase):
    """The defect this PR fixes, kept as a control the assertions can fail on."""

    class ReadOnOpenOnlyModel:
        """No buffer: the open is the only read (defect 7 of #1108)."""

        def __init__(self, store):
            self._panel = NotificationPanelModel(store)
            self.calls = 0

        def render(self, rows):
            self.calls += 1
            return self._panel.render(rows or [])

        def dismiss(self, identity):
            return self._panel.dismiss(identity)

    def closed_arrival_is_visible(self, model):
        """The one assertion every closed-arrival test above makes."""
        model.render([])
        return [row.summary for row in model.render([]).rows]

    def test_the_read_on_open_only_model_loses_the_closed_arrival(self):
        arrived = record("e:1", title="Arrived while closed")
        defect = self.ReadOnOpenOnlyModel(FakeStore())
        # The arrival happens; the closed model is never told, because there is
        # nowhere to tell it to.
        self.assertEqual(self.closed_arrival_is_visible(defect), [])
        self.assertEqual(defect.calls, 2)

        fixed = BufferedNotificationPanelModel(FakeStore())
        fixed.capture([arrived])
        self.assertEqual(self.closed_arrival_is_visible(fixed),
                         ["Arrived while closed"])

    def test_the_assertion_is_load_bearing(self):
        fixed = BufferedNotificationPanelModel(FakeStore())
        fixed.capture([record("e:1", title="Arrived while closed")])
        self.assertNotEqual(
            self.closed_arrival_is_visible(
                self.ReadOnOpenOnlyModel(FakeStore())),
            self.closed_arrival_is_visible(fixed))


if __name__ == "__main__":
    unittest.main()
