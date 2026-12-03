"""Contract tests for the Classic notification centre state machine.

These are STATIC source gates. They parse ``NotificationCenter.qml`` and pin
the three states, the four model mutations, the caller-supplied timestamp and
the honest empty state. They never compile Qt, open a window, read OS
notifications or claim a live notification service exists.

The compiled shell proof stays where it was: the C++
``--self-test-notification-center`` fixture and the launcher-grid probe inspect
the live QML scene.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QML_PATH = ROOT / "prototype" / "classic" / "NotificationCenter.qml"
QML = QML_PATH.read_text(encoding="utf-8")

MODEL_BEGIN = "// NOTIFICATION-MODEL-BEGIN"
MODEL_END = "// NOTIFICATION-MODEL-END"
MUTATIONS_BEGIN = "// NOTIFICATION-MUTATIONS-BEGIN"
MUTATIONS_END = "// NOTIFICATION-MUTATIONS-END"

STATE_EMPTY = "empty"
STATE_HAS_ITEMS = "has-items"
STATE_ALL_DISMISSED = "all-dismissed"
STATE_NAMES = (STATE_EMPTY, STATE_HAS_ITEMS, STATE_ALL_DISMISSED)

MUTATION_NAMES = ("add", "dismiss", "dismissAll", "clearDismissed")
WRAPPER_NAMES = ("addNotification", "dismissNotification",
                 "dismissAllNotifications", "clearDismissedNotifications")


def between(source: str, begin: str, end: str) -> str:
    """Return the exact text between two markers, or fail closed."""
    if source.count(begin) != 1 or source.count(end) != 1:
        raise AssertionError("marker %r or %r is not unique" % (begin, end))
    start = source.index(begin) + len(begin)
    stop = source.index(end, start)
    if stop <= start:
        raise AssertionError("empty block between %r and %r" % (begin, end))
    return source[start:stop]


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


def module_text() -> str:
    return between(QML, MODEL_BEGIN, MODEL_END)


def model_entry_keys() -> set[str]:
    body = function_body(module_text(), "add: function (items, notification) {")
    match = re.search(r"var entry = \{(.*?)\n            \}", body, re.DOTALL)
    if match is None:
        raise AssertionError("add() no longer builds one explicit entry")
    return set(re.findall(r"^\s{16}(\w+):", match.group(1), re.MULTILINE))


def label_blocks(source: str) -> list[str]:
    """Balanced-brace bodies of every Label in a source slice."""
    blocks = []
    for match in re.finditer(r"\bLabel\s*\{", source):
        brace = source.index("{", match.start())
        depth = 0
        for index in range(brace, len(source)):
            if source[index] == "{":
                depth += 1
            elif source[index] == "}":
                depth -= 1
                if depth == 0:
                    blocks.append(source[brace + 1:index])
                    break
    return blocks


def literal_fake_row_offences(source: str) -> list[str]:
    """Every way a hard-coded notification row could sneak into the panel."""
    offences = []
    for forbidden in ("ListModel", "ListElement"):
        if forbidden in source:
            offences.append("static model type " + forbidden)
    # A literal object carrying a model id together with a summary is a row.
    for match in re.finditer(r"\{[^{}]*\}", source, re.DOTALL):
        block = match.group(0)
        if re.search(r'\bid:\s*"', block) \
                and re.search(r'\bsummary:\s*"', block):
            offences.append("literal row " + " ".join(block.split())[:80])
    # Inside the row delegate every rendered label must come from modelData.
    delegate = between(source, "delegate: Rectangle {",
                       "\n        }\n\n        RowLayout")
    for block in label_blocks(delegate):
        if not re.search(r"\btext:\s*notificationRow\.modelData\.",
                         block):
            offences.append("literal row text " + " ".join(block.split())[:80])
    return offences


class StateMachineTests(unittest.TestCase):
    def test_three_named_states_are_declared(self):
        store = module_text()
        declared = dict(re.findall(
            r'state(Empty|HasItems|AllDismissed):\s*"([^"]+)"', store))
        self.assertEqual(declared, {"Empty": STATE_EMPTY,
                                    "HasItems": STATE_HAS_ITEMS,
                                    "AllDismissed": STATE_ALL_DISMISSED})

    def test_state_of_returns_exactly_the_three_declared_names(self):
        body = function_body(module_text(), "stateOf: function (items) {")
        returned = re.findall(r'return "([^"]+)"', body)
        self.assertEqual(set(returned), set(STATE_NAMES))
        self.assertEqual(len(returned), 3)
        self.assertEqual(returned[-1], STATE_EMPTY)

    def test_has_items_wins_over_all_dismissed_and_empty_is_last(self):
        body = function_body(module_text(), "stateOf: function (items) {")
        self.assertIn("if (items[i] && items[i].dismissed !== true)", body)
        self.assertIn("++shown", body)
        self.assertLess(body.index('return "has-items"'),
                        body.index('return "all-dismissed"'))
        self.assertLess(body.index('return "all-dismissed"'),
                        body.index('return "empty"'))
        self.assertIn("if (shown > 0)", body)
        self.assertIn("if (items.length > 0)", body)

    def test_every_state_renders_one_bound_line(self):
        for object_name in ("canopyNotificationEmptyState",
                            "canopyNotificationAllDismissedState",
                            "canopyNotificationCaption",
                            "canopyNotificationRows"):
            with self.subTest(object_name=object_name):
                self.assertEqual(
                    QML.count('objectName: "%s"' % object_name), 1)
        self.assertIn(
            'visible: notificationCenter.notificationState === "empty"', QML)
        self.assertIn(
            'visible: notificationCenter.notificationState === "all-dismissed"',
            QML)
        self.assertIn(
            'visible: notificationCenter.notificationState === "has-items"', QML)
        self.assertIn(
            'visible: notificationCenter.notificationState !== "empty"', QML)
        self.assertEqual(QML.count("text: notificationCenter.stateText"), 3)
        self.assertIn('objectName: "canopyNotificationEmptyStateLine"', QML)
        self.assertIn('objectName: "canopyNotificationAllDismissedLine"', QML)

    def test_state_line_carries_the_count_and_the_order(self):
        body = function_body(QML, "function composeStateLine() {")
        self.assertIn('"1 notification — newest first"', body)
        self.assertIn('itemCount + " notifications — newest first"', body)
        self.assertIn('dismissedCount + " dismissed"', body)
        self.assertIn("if (notificationState === \"has-items\")", body)
        self.assertIn("if (notificationState === \"all-dismissed\")", body)
        self.assertIn("return emptyStateLine()", body)

    def test_state_ordering_pin_is_sensitive(self):
        # Negative control: a hostile ordering that answers all-dismissed
        # before counting visible entries must trip the same predicate.
        body = function_body(module_text(), "stateOf: function (items) {")
        self.assertLess(body.index('return "has-items"'),
                        body.index('return "all-dismissed"'))
        hostile = body.replace(
            'if (shown > 0)\n                return "has-items"\n'
            '            if (items.length > 0)\n'
            '                return "all-dismissed"',
            'if (items.length > 0)\n                return "all-dismissed"\n'
            '            if (shown > 0)\n                return "has-items"')
        self.assertNotEqual(hostile, body)
        self.assertGreater(hostile.index('return "has-items"'),
                           hostile.index('return "all-dismissed"'))


class MutationSurfaceTests(unittest.TestCase):
    def test_exactly_four_mutations_are_exported(self):
        store = module_text()
        keys = set(re.findall(r"^ {8}([A-Za-z_]\w*):", store, re.MULTILINE))
        self.assertEqual(keys, {"stateEmpty", "stateHasItems",
                                "stateAllDismissed", "emptyModel", "stateOf",
                                "visibleItems", "accepts", *MUTATION_NAMES,
                                "fromRecords"})
        mutators = {name for name in keys if name in MUTATION_NAMES}
        self.assertEqual(mutators, set(MUTATION_NAMES))

    def test_mutations_are_pure_array_rewrites_that_refuse_by_identity(self):
        store = module_text()
        add = function_body(store, "add: function (items, notification) {")
        self.assertIn("return items", add)
        dismiss = function_body(store, "dismiss: function (items, identifier) {")
        self.assertIn("return changed ? next : items", dismiss)
        dismiss_all = function_body(store, "dismissAll: function (items) {")
        self.assertIn("return changed ? next : items", dismiss_all)
        clear = function_body(store, "clearDismissed: function (items) {")
        self.assertIn("return next.length === items.length ? items : next",
                      clear)

    def test_duplicate_and_invalid_additions_are_refused(self):
        add = function_body(module_text(), "add: function (items, notification) {")
        self.assertIn("if (!notificationStore.accepts(notification))", add)
        self.assertIn("if (items[i] && items[i].id === notification.id)", add)
        self.assertIn("return items", add)

    def test_qml_wrappers_are_the_only_model_writers(self):
        wrappers = between(QML, MUTATIONS_BEGIN, MUTATIONS_END)
        self.assertEqual(wrappers.count("notificationModel = next"), 4)
        for name in WRAPPER_NAMES:
            with self.subTest(wrapper=name):
                self.assertEqual(wrappers.count("function %s(" % name), 1)
        self.assertEqual(QML.count("notificationModel ="), 8)

    def test_snapshot_ingestion_is_a_constructor_not_a_mutation(self):
        reload = function_body(QML, "function reload() {")
        assignments = [line.strip() for line in reload.splitlines()
                       if "notificationModel =" in line]
        self.assertEqual(len(assignments), 4)
        for line in assignments:
            self.assertRegex(
                line,
                r"^notificationModel = notificationStore\."
                r"(emptyModel|fromRecords)\(")

    def test_adding_keeps_newest_first_by_caller_timestamp(self):
        add = function_body(module_text(), "add: function (items, notification) {")
        self.assertIn("while (at < next.length "
                      "&& next[at].timestamp > entry.timestamp)", add)
        self.assertIn("next.splice(at, 0, entry)", add)


class DismissedVisibilityTests(unittest.TestCase):
    def test_visible_list_drops_dismissed_entries_immediately(self):
        store = module_text()
        visible = function_body(store, "visibleItems: function (items) {")
        self.assertIn("items[i].dismissed !== true", visible)
        self.assertIn(
            "notificationStore.visibleItems(notificationModel)", QML)
        self.assertIn("model: notificationCenter.visibleNotifications", QML)
        # The binding is re-evaluated only because each mutation replaces the
        # array; a same-array refusal never reaches the property.
        for name, header in (("dismissNotification", "function dismissNotification(identifier) {"),
                             ("dismissAllNotifications",
                              "function dismissAllNotifications() {")):
            body = function_body(QML, header)
            self.assertIn("if (next === notificationModel)", body)
            self.assertIn("notificationModel = next", body)

    def test_dismiss_marks_the_flag_and_keeps_the_entry(self):
        body = function_body(module_text(), "dismiss: function (items, identifier) {")
        self.assertIn("item.id === identifier && item.dismissed !== true", body)
        self.assertIn("dismissed: true", body)
        self.assertIn("summary: item.summary", body)

    def test_dismiss_all_marks_every_remaining_entry(self):
        body = function_body(module_text(), "dismissAll: function (items) {")
        self.assertIn("if (item.dismissed !== true)", body)
        self.assertIn("dismissed: true", body)
        self.assertIn("return changed ? next : items", body)

    def test_clear_dismissed_removes_only_dismissed_entries(self):
        body = function_body(module_text(), "clearDismissed: function (items) {")
        self.assertIn("if (item && item.dismissed !== true)", body)
        self.assertIn("next.push(item)", body)
        self.assertNotIn("dismissed: false", body)

    def test_all_dismissed_appears_when_the_last_entry_goes(self):
        # With every entry dismissed the visible count is zero and the model
        # is not, which is exactly the all-dismissed branch.
        body = function_body(module_text(), "stateOf: function (items) {")
        self.assertIn("if (shown > 0)", body)
        self.assertIn("if (items.length > 0)", body)
        overlay = function_body(QML, "function composeStateLine() {")
        self.assertIn("dismissedCount", overlay)
        self.assertIn("notificationCenter.clearDismissedNotifications()", QML)


class ModelPurityTests(unittest.TestCase):
    def test_model_carries_exactly_the_six_caller_fields(self):
        self.assertEqual(model_entry_keys(),
                         {"id", "app", "summary", "body", "timestamp",
                          "dismissed"})

    def test_timestamp_is_copied_from_the_caller_never_generated(self):
        store = module_text()
        self.assertIn("timestamp: notification.timestamp", store)
        for forbidden in ("Date", "new Date", "Date.now", "getTime",
                          "currentTime", "QDateTime", "toISOString",
                          "time.now"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, store)

    def test_model_has_no_timer_io_or_random_source(self):
        store = module_text()
        for forbidden in ("Timer {", "setTimeout", "Math.random",
                          "XMLHttpRequest", "fetch(", "QProcess"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, store)

    def test_model_validates_every_bounded_field(self):
        accepts = function_body(module_text(),
                                "accepts: function (notification) {")
        for required in ("notification.id.length > 64",
                         "notification.app.length > 64",
                         "notification.summary.length > 120",
                         "notification.body.length > 280",
                         "notification.timestamp.length > 64",
                         "return false",
                         "code < 32 || code === 127"):
            with self.subTest(required=required):
                self.assertIn(required, accepts)

    def test_clock_absence_pin_is_sensitive(self):
        store = module_text()
        hostile = store.replace("timestamp: notification.timestamp",
                                "timestamp: Date.now()", 1)
        self.assertNotEqual(hostile, store)
        self.assertIn("Date.now", hostile)


class EmptyStateHonestyTests(unittest.TestCase):
    def empty_message(self) -> str:
        match = re.search(r'emptyStateMessage:\s*\n\s*"([^"]+)"', QML)
        if match is None:
            raise AssertionError("empty state message is not one literal line")
        return match.group(1)

    def test_empty_state_names_the_missing_notification_service(self):
        message = self.empty_message()
        self.assertTrue(message.startswith("No notifications"), message)
        self.assertIn("notification service", message)
        self.assertIn("connected", message)
        self.assertNotIn("host notification source", message)

    def test_empty_state_does_not_apologise(self):
        texts = [self.empty_message()]
        line = function_body(QML, "function emptyStateLine() {")
        texts.extend(re.findall(r'"([^"]+)"', line))
        for text in texts:
            for apology in ("sorry", "apolog", "regret", "unfortunately",
                            "oops"):
                with self.subTest(text=text, apology=apology):
                    self.assertNotIn(apology, text.lower())

    def test_empty_state_is_the_rendered_line_not_a_blank_panel(self):
        self.assertIn("return emptyStateMessage", QML)
        self.assertIn('text: notificationCenter.stateText', QML)
        empty_box = between(QML, 'objectName: "canopyNotificationEmptyState"',
                            "\n        Rectangle {\n            id: allDismissedState")
        self.assertIn('objectName: "canopyNotificationEmptyStateLine"',
                      empty_box)
        self.assertIn("text: notificationCenter.stateText", empty_box)

    def test_first_launch_model_starts_empty(self):
        self.assertIn("property var notificationModel: []", QML)
        self.assertNotIn("notificationModel: [{\n", QML)
        self.assertNotIn("notificationModel: ([", QML)

    def test_empty_state_keeps_the_fail_closed_source_disclosure(self):
        self.assertIn("Unavailable — no host notification source", QML)
        self.assertIn("text: notificationCenter.emptyMessage()", QML)
        self.assertIn("visible: text !== \"\"", QML)
        # The caption yields to the disclosure so the reason renders once.
        self.assertIn("notificationState !== \"empty\"", QML)


class NoFabricatedRowTests(unittest.TestCase):
    def test_no_literal_fake_notification_row_exists(self):
        offences = literal_fake_row_offences(QML)
        self.assertEqual(offences, [], "\n".join(offences))

    def test_row_delegate_only_renders_model_fields(self):
        delegate = between(QML, "delegate: Rectangle {",
                           "\n        }\n\n        RowLayout")
        for field in ("app", "summary", "body", "timestamp"):
            with self.subTest(field=field):
                self.assertIn("notificationRow.modelData." + field, delegate)
        self.assertIn('objectName: "canopyNotificationRow"', delegate)

    def test_literal_row_detector_is_sensitive(self):
        hostile_text = QML.replace(
            "text: notificationRow.modelData.summary",
            'text: "Sample notification"', 1)
        self.assertNotEqual(hostile_text, QML)
        self.assertTrue(literal_fake_row_offences(hostile_text))

        hostile_object = QML.replace(
            "var entry = {",
            'var decoy = { id: "fake-1", app: "Mail", summary: "Hi",'
            ' body: "x", timestamp: "2026-01-01T00:00:00Z" }\n'
            "            var entry = {", 1)
        self.assertNotEqual(hostile_object, QML)
        self.assertTrue(any("literal row" in offence
                            for offence in literal_fake_row_offences(
                                hostile_object)))

    def test_no_static_model_or_generated_row_data(self):
        for forbidden in ("ListModel {", "ListElement {", "Math.random",
                          "Qt.createComponent", "Demo notification",
                          "Sample notification"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)


class ControlWiringTests(unittest.TestCase):
    def test_each_control_calls_its_mutation(self):
        for object_name, call in (
                ("canopyNotificationDismissButton",
                 "notificationCenter.dismissNotification("),
                ("canopyNotificationDismissAllButton",
                 "notificationCenter.dismissAllNotifications()"),
                ("canopyNotificationClearDismissedButton",
                 "notificationCenter.clearDismissedNotifications()")):
            with self.subTest(object_name=object_name):
                self.assertIn('objectName: "%s"' % object_name, QML)
                self.assertIn(call, QML)

    def test_counts_are_exposed_for_the_overlay(self):
        self.assertIn("readonly property int itemCount: "
                      "visibleNotifications.length", QML)
        self.assertIn("readonly property int dismissedCount: "
                      "notificationModel.length - itemCount", QML)
        self.assertIn("readonly property string stateText: "
                      "composeStateLine()", QML)


if __name__ == "__main__":
    unittest.main()
