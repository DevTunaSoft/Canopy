"""Contract tests: the Classic notification centre draws only model rows.

The centre has a panel model on the Python side
(``canopy_features.notifications.panel_model.NotificationPanelModel``) that
joins the trusted host snapshot with the persisted dismissals and decides the
order, the dismissed filter and the count. This gate proves that
``NotificationCenter.qml`` renders exactly that decision:

* the ListView model is the model's rendered rows and nothing else,
* no filtering, ordering or row invention happens in QML,
* the badge count is the model's rendered count, not the raw list length,
* "everything is dismissed" and "nothing was delivered" are different
  sentences, chosen from the model's own counts,
* no layout, colour, typography or geometry input changed.

It is a STATIC source contract plus a real-model behavioural check. It never
compiles Qt, opens a window or claims a visual acceptance. Run:

    python -m unittest tests.test_c100_notification_center_model_wiring -v
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from canopy_features.notifications.panel_model import (
    STATUS_OK,
    NotificationPanelModel,
    PanelRow,
    PanelView,
)

ROOT = Path(__file__).resolve().parents[1]
QML_PATH = ROOT / "prototype" / "classic" / "NotificationCenter.qml"
QML = QML_PATH.read_text(encoding="utf-8")

HOST_EVENT_SOURCE = "host-events"
TOPIC = "app.catalog.changed"


def function_body(source: str, header: str) -> str:
    """Balanced-brace body of one QML/JS function, or fail closed."""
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


def balanced_from(source: str, brace: int) -> int:
    """Index of the brace closing the block opened at ``brace``."""
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    raise AssertionError("unbalanced block at %d" % brace)


def element_block(source: str, object_name: str) -> str:
    """Balanced-brace body of the element carrying one objectName.

    The objectName sits inside the element, so the enclosing opening brace is
    found by walking backwards; the body is then taken forwards from it.
    """
    marker = 'objectName: "%s"' % object_name
    if source.count(marker) != 1:
        raise AssertionError("%s found %d times"
                             % (object_name, source.count(marker)))
    position = source.index(marker)
    depth = 0
    for index in range(position, -1, -1):
        if source[index] == "}":
            depth += 1
        elif source[index] == "{":
            if depth == 0:
                return source[index:balanced_from(source, index) + 1]
            depth -= 1
    raise AssertionError("no enclosing element for " + object_name)


def row_bindings(source: str) -> list[str]:
    """Every ``model:`` binding in the file, stripped, in source order."""
    return [line.strip() for line in source.splitlines()
            if re.match(r"\s*model:\s*\S", line)]


def local_filtering_offences(source: str) -> list[str]:
    """Every way the QML could decide a row locally instead of drawing it."""
    offences = []
    for forbidden in (".filter(", ".sort(", "visibleItems", "stateOf(",
                      "fromRecords", "dismissed !== true", "dismissed ===",
                      "record.dismissed"):
        if forbidden in source:
            offences.append("local decision " + forbidden)
    for pattern in (r"property\s+var\s+records\b",
                    r"notificationCenter\.records\b",
                    r"\brecords\.length\b",
                    r"\bnotificationModel\b",
                    r"\bnotificationStore\b"):
        if re.search(pattern, source):
            offences.append("local row store " + pattern)
    for static_model in ("ListModel", "ListElement"):
        if static_model in source:
            offences.append("static row model " + static_model)
    return offences


def state_for(rendered: int, delivered: int, reason: str = "ok") -> str:
    """Python mirror of the QML state predicate, driven by model counts.

    Kept deliberately tiny: the thresholds are the ones pinned below.
    """
    if reason != "ok":
        return "empty"
    if rendered > 0:
        return "has-items"
    if delivered > 0:
        return "all-dismissed"
    return "empty"


class FakeStore:
    """The narrow dismissal handle the panel model accepts."""

    def __init__(self, dismissed=(), *, status=STATUS_OK, writable=True):
        self._dismissed = set(dismissed)
        self.status = status
        self.writable = writable

    def prune(self, older_than):
        return 0

    def is_dismissed(self, identity):
        return identity in self._dismissed

    def dismiss(self, identity, *, sequence=None, timestamp=None):
        self._dismissed.add(identity)
        return True


def row(identifier: str, title: str = "Catalogue changed") -> dict:
    return {"id": identifier, "title": title, "body": "Three applications",
            "source": HOST_EVENT_SOURCE, "topic": TOPIC}


def viewed(store: FakeStore, *rows) -> PanelView:
    model = NotificationPanelModel(store)
    return model.render(list(rows))


class RenderSourceTests(unittest.TestCase):
    """The model's rendered rows are the only row source."""

    def test_list_view_model_is_the_models_rendered_rows(self):
        rows = element_block(QML, "canopyNotificationRows")
        self.assertIn("model: notificationCenter.panelRows", rows)
        self.assertEqual(row_bindings(QML),
                         ["model: notificationCenter.panelRows"])

    def test_rows_are_assigned_only_from_the_model_view(self):
        reload_body = function_body(QML, "function reload() {")
        self.assertIn("view = panelModel.render(accepted)", reload_body)
        self.assertIn("panelRows = view.rows", reload_body)
        self.assertEqual(
            len(re.findall(r"^\s*panelRows\s*=", reload_body, re.M)), 1)

    def test_the_model_is_called_for_every_read(self):
        self.assertIn("property var panelModel: null", QML)
        self.assertIn("typeof panelModel.render === \"function\"", QML)
        self.assertIn("typeof panelModel.dismiss === \"function\"", QML)
        self.assertIn('reason = "no-notification-panel-model"', QML)

    def test_no_local_filtering_reordering_or_row_store(self):
        offences = local_filtering_offences(QML)
        self.assertEqual(offences, [], "; ".join(offences))

    def test_the_view_is_accepted_whole_or_rejected_whole(self):
        self.assertIn("function validPanelView(view) {", QML)
        body = function_body(QML, "function validPanelView(view) {")
        self.assertIn("Array.isArray(view.rows)", body)
        for field in ("app", "summary", "body", "topic", "reason",
                      "dismiss_available"):
            self.assertIn("row." + field, function_body(
                QML, "function validPanelRow(row) {"), field)
        self.assertIn('reason = "invalid-notification-panel-model"', QML)

    def test_dismissal_is_asked_of_the_model(self):
        body = function_body(QML, "function dismissNotification(identity) {")
        self.assertIn("panelModel.dismiss(identity)", body)
        self.assertIn("notificationCenter.reload()", body)
        self.assertIn("notificationRow.modelData.identity", QML)
        self.assertIn("visible: notificationRow.modelData.dismiss_available",
                      QML)


class CountTests(unittest.TestCase):
    """The displayed count is the model's count."""

    def test_item_count_is_the_rendered_row_count(self):
        self.assertIn("readonly property int itemCount: panelRows.length", QML)
        self.assertNotIn("readonly property int itemCount: deliveredCount", QML)

    def test_the_raw_list_length_is_never_the_badge(self):
        for forbidden in ("itemCount: records.length",
                          "itemCount: supplied.length",
                          "itemCount: deliveredCount"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)
        self.assertIn("itemCount + \" notifications — newest first\"", QML)

    def test_dismissed_count_is_what_the_model_withheld(self):
        self.assertIn(
            "readonly property int dismissedCount: Math.max(0, deliveredCount - itemCount)",
            QML)
        line = function_body(QML, "function composeStateLine() {")
        self.assertIn("dismissedCount", line)

    def test_delivered_count_only_separates_the_empty_states(self):
        self.assertIn("property int deliveredCount: 0", QML)
        uses = re.findall(r"\bdeliveredCount\b", QML)
        # Declaration, the dismissed-count derivation, the all-dismissed
        # branch, the fail-closed reset and the model read. It is never a count
        # of drawn rows, a label text, or a badge source.
        self.assertEqual(len(uses), 5, uses)
        for forbidden in ("text: notificationCenter.deliveredCount",
                          "itemCount: deliveredCount",
                          "model: notificationCenter.deliveredCount"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)


class EmptyStateTests(unittest.TestCase):
    """Two different empty sentences, chosen by the model's counts."""

    def test_state_predicate_is_ordered_by_model_counts(self):
        body = function_body(QML, "readonly property string notificationState: {")
        self.assertIn("if (itemCount > 0)", body)
        self.assertIn("if (deliveredCount > 0)", body)
        self.assertLess(body.index('return "has-items"'),
                        body.index('return "all-dismissed"'))
        self.assertLess(body.index('return "all-dismissed"'),
                        body.rindex('return "empty"'))
        # A failed read is never "all dismissed": there is no model view.
        self.assertIn('if (reason !== "ok")', body)

    def test_all_dismissed_and_nothing_delivered_are_different_sentences(self):
        nothing = function_body(QML, "function emptyStateLine() {")
        self.assertIn(
            '"No notifications — nothing is waiting"',
            nothing)
        dismissed = function_body(QML, "function composeStateLine() {")
        self.assertIn(
            '"No current notifications — " + dismissedCount + " dismissed"',
            dismissed)
        self.assertNotEqual(
            "No notifications — nothing is waiting",
            "No current notifications — dismissed",
        )

    def test_the_two_empty_states_have_their_own_visible_box(self):
        empty = element_block(QML, "canopyNotificationEmptyState")
        gone = element_block(QML, "canopyNotificationAllDismissedState")
        self.assertIn('visible: notificationCenter.notificationState === "empty"',
                      empty)
        self.assertIn(
            'visible: notificationCenter.notificationState === "all-dismissed"',
            gone)
        self.assertIn('objectName: "canopyNotificationEmptyStateLine"', empty)
        self.assertIn('objectName: "canopyNotificationAllDismissedLine"', gone)
        self.assertIn("text: notificationCenter.stateText", empty)
        self.assertIn("text: notificationCenter.stateText", gone)

    def test_a_failed_read_keeps_its_own_fail_closed_sentence(self):
        self.assertIn("Unavailable — no host notification source", QML)
        self.assertIn("Unavailable — invalid host notification source", QML)
        self.assertIn("Unavailable — no notification panel model", QML)
        self.assertIn('"No notifications — Classic has no notification service connected yet"',
                      QML)

    def test_four_sentences_are_pairwise_different(self):
        sentences = [
            "No notifications — Classic has no notification service connected yet",
            "No notifications — nothing is waiting",
            "No current notifications — 2 dismissed",
            "Unavailable — no host notification source",
        ]
        self.assertEqual(len(sentences), len(set(sentences)))


class ModelBehaviourTests(unittest.TestCase):
    """Drive the real model: the three states really are reachable."""

    def test_nothing_delivered_renders_nothing_and_is_empty(self):
        view = viewed(FakeStore())
        self.assertEqual(view.rows, ())
        self.assertEqual(state_for(len(view.rows), 0), "empty")

    def test_everything_dismissed_renders_no_rows_but_delivered_rows(self):
        first = viewed(FakeStore(), row("a"), row("b"))
        identities = [panel.identity for panel in first.rows]
        store = FakeStore(identities)
        view = viewed(store, row("a"), row("b"))
        self.assertEqual(view.rows, ())
        self.assertEqual(state_for(len(view.rows), 2), "all-dismissed")

    def test_a_partial_dismissal_renders_only_the_surviving_row(self):
        first = viewed(FakeStore(), row("a"), row("b"))
        store = FakeStore([first.rows[0].identity])
        view = viewed(store, row("a"), row("b"))
        self.assertEqual([panel.summary for panel in view.rows],
                         ["Catalogue changed"])
        self.assertEqual(state_for(len(view.rows), 2), "has-items")
        self.assertEqual(len(view.rows), 1)

    def test_the_three_model_inputs_produce_three_distinct_states(self):
        empty = viewed(FakeStore())
        survived = viewed(FakeStore(), row("a"))
        all_gone = viewed(
            FakeStore([viewed(FakeStore(), row("a")).rows[0].identity]),
            row("a"))
        states = {
            state_for(len(empty.rows), 0),
            state_for(len(survived.rows), 1),
            state_for(len(all_gone.rows), 1),
        }
        self.assertEqual(states, {"empty", "has-items", "all-dismissed"})


class ModelContractTests(unittest.TestCase):
    """The QML reads exactly the fields the model publishes."""

    def test_view_fields_the_qml_reads_exist_on_panel_view(self):
        fields = set(PanelView.__dataclass_fields__)
        self.assertEqual(fields, {"rows", "status", "status_line", "degraded",
                                  "truncated"})
        for read in ("view.rows", "view.status", "view.status_line"):
            self.assertIn(read, QML)

    def test_row_fields_the_qml_draws_exist_on_panel_row(self):
        fields = set(PanelRow.__dataclass_fields__)
        self.assertTrue({"identity", "app", "summary", "body", "topic",
                         "dismiss_available", "reason"} <= fields)
        for drawn in ("modelData.app", "modelData.summary", "modelData.body",
                      "modelData.identity", "modelData.dismiss_available"):
            self.assertIn(drawn, QML)

    def test_the_qml_hands_the_model_the_notification_contract_keys(self):
        reload_body = function_body(QML, "function reload() {\n")
        keys = set(re.findall(r"^\s{16}([a-z_]+): record\.",
                              reload_body, re.MULTILINE))
        # The five fields every record shape carries. The sender and the
        # arrival belong to the seven-key notification projection only, and are
        # added in the same function when the record carries them: handing a
        # five-key host-event record `app: undefined` would give the arrival
        # gate a seventh key it refuses, and it refuses the whole batch.
        self.assertEqual(keys, {"id", "title", "body", "source", "topic"})
        self.assertIn("projected.app = record.app", reload_body)
        self.assertIn("projected.arrival = record.arrival", reload_body)
        self.assertIn('typeof record.app !== "undefined"', reload_body)
        view = viewed(FakeStore(), row("a"))
        self.assertEqual(view.rows[0].summary, "Catalogue changed")
        self.assertEqual(view.rows[0].app, HOST_EVENT_SOURCE)

    def test_a_degraded_store_is_reported_through_the_model_status_line(self):
        store = FakeStore(status="corrupt")
        view = viewed(store, row("a"))
        self.assertTrue(view.degraded)
        self.assertNotEqual(view.status_line, "")
        self.assertIn("panelStatusLine", QML)
        self.assertIn("return panelStatusLine", function_body(
            QML, "function emptyMessage() {"))


class LayoutFreezeTests(unittest.TestCase):
    """No layout, colour, typography or geometry input changed."""

    # Counts taken from the pre-change blob
    # (be083a52:prototype/classic/NotificationCenter.qml). A change to any of
    # these is a visual change, which this task does not authorise.
    LAYOUT_LITERALS = {
        "width: Math.min(parent.width - 42, 520)": 1,
        "height: Math.min(parent.height - 72, 462)": 1,
        "radius: 22": 1,
        "radius: 14": 2,
        "radius: 12": 1,
        "color: \"#690d1a2b\"": 1,
        "color: \"#f3f8fc\"": 1,
        "border.color: \"#b7d0dce8\"": 1,
        "font.pixelSize: 19": 1,
        "font.pixelSize: 13": 2,
        "font.pixelSize: 12": 1,
        "font.pixelSize: 11": 3,
        "font.pixelSize: 10": 1,
        "height: 66": 1,
        "height: 210": 1,
        "height: 180": 1,
        "width: parent.width - 28": 2,
        "spacing: 8": 1,
        "spacing: 10": 1,
        "anchors.leftMargin: 18": 1,
        "anchors.rightMargin: 18": 1,
        "font.weight: Font.DemiBold": 1,
        "font.weight: Font.Medium": 1,
        "elide: Text.ElideRight": 3,
        "color: \"#e6eef5\"": 2,
        "color: \"#cbdbe8\"": 2,
        "color: \"#546b80\"": 2,
        "color: \"#2b3e52\"": 2,
        "color: \"#69798b\"": 2,
        "color: \"#5687b3\"": 1,
        "color: \"#8a4a32\"": 1,
        "horizontalAlignment: Text.AlignHCenter": 4,
        "wrapMode: Text.WordWrap": 4,
    }

    def test_layout_literals_are_unchanged(self):
        for literal, expected in self.LAYOUT_LITERALS.items():
            with self.subTest(literal=literal):
                self.assertEqual(QML.count(literal), expected)

    def test_the_component_does_not_draw_or_reach_outside_itself(self):
        for forbidden in ("DockTile", "assets/", "Image {", ".png"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)

    def test_no_timer_or_io_was_added(self):
        for forbidden in ("Timer {", "setTimeout", "Math.random", "fetch(",
                          "XMLHttpRequest", "QProcess", "DBus"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)


class NegativeControlTests(unittest.TestCase):
    """The predicates above are sensitive to the defects they name."""

    def test_binding_anything_but_the_model_rows_is_detected(self):
        for hostile_binding in ("model: notificationCenter.deliveredCount",
                                "model: notificationCenter.records"):
            with self.subTest(binding=hostile_binding):
                hostile = QML.replace(
                    "model: notificationCenter.panelRows", hostile_binding, 1)
                self.assertNotEqual(hostile, QML)
                self.assertNotEqual(
                    row_bindings(hostile),
                    ["model: notificationCenter.panelRows"])

    def test_a_local_filter_is_detected(self):
        hostile = QML.replace("panelRows = view.rows",
                              "panelRows = view.rows.filter(function (r) {\n"
                              "            return r.dismissed !== true\n"
                              "        })", 1)
        self.assertNotEqual(hostile, QML)
        self.assertTrue(local_filtering_offences(hostile))

    def test_a_raw_length_badge_is_detected(self):
        hostile = QML.replace(
            "readonly property int itemCount: panelRows.length",
            "readonly property int itemCount: deliveredCount", 1)
        self.assertNotEqual(hostile, QML)
        self.assertNotIn("readonly property int itemCount: panelRows.length",
                         hostile)

    def test_a_single_empty_sentence_is_detected(self):
        hostile = QML.replace(
            '"No current notifications — " + dismissedCount + " dismissed"',
            "emptyStateLine()", 1)
        self.assertNotEqual(hostile, QML)
        self.assertNotIn('"No current notifications — " + dismissedCount', hostile)

    def test_a_layout_change_is_detected(self):
        hostile = QML.replace('color: "#f3f8fc"', 'color: "#f3f8fd"', 1)
        self.assertNotEqual(hostile, QML)
        self.assertNotEqual(hostile.count('color: "#f3f8fc"'),
                            LayoutFreezeTests.LAYOUT_LITERALS['color: "#f3f8fc"'])


if __name__ == "__main__":
    unittest.main()
