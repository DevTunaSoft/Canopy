"""Contract tests for the Classic fail-closed notification centre.

These are source-contract checks only. They do not compile Qt, open a window,
read OS notifications, or claim a host notification bridge exists. The real
compiled-shell proof is the C++ ``--self-test-notification-center`` fixture and
the screenshot self-test, which inspect the live QML scene.
"""
import json
import re
import unittest
from pathlib import Path

from canopy_core.host_events import TOPICS as HOST_EVENT_TOPICS

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
QML = (CLASSIC / "NotificationCenter.qml").read_text(encoding="utf-8")
MAIN_QML = (CLASSIC / "Main.qml").read_text(encoding="utf-8")
CMAKE = (CLASSIC / "CMakeLists.txt").read_text(encoding="utf-8")
MAIN_CPP = (CLASSIC / "main.cpp").read_text(encoding="utf-8")


from tests.qml_source_support import strip_comments
from tests.subtest_tables_support import require_each

# The forbidden-token guards below are about what the QML *does*.  A comment
# may name the Qt API the code must never call -- the live-update wiring has to
# say why the session bus cannot deliver on Qt 6, and that sentence names
# QDBusConnection::installEventFilter.  Scanning the comment-free source keeps
# the guard honest (a real call still trips it) without forbidding an
# explanation of the limitation.
QML_CODE = strip_comments(QML)


class EventContractTests(unittest.TestCase):
    def test_topic_allowlist_is_exactly_the_existing_host_contract(self):
        match = re.search(r"contractTopics:\s*\[(.*?)\]", QML, re.DOTALL)
        self.assertIsNotNone(match, "QML must declare its accepted topic list")
        topics = json.loads("[" + match.group(1) + "]")
        self.assertEqual(len(topics), len(set(topics)))
        self.assertEqual(set(topics), set(HOST_EVENT_TOPICS))
        self.assertIn("capabilities.report", topics)

    def test_no_new_topic_or_event_emission(self):
        for forbidden in ("signal notificationArrived", "emit(",
                          "notification.received", "notification.changed",
                          "Qt.createComponent", "WebSockets", "DBus"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML_CODE)

    def test_host_bridge_must_match_the_contract_before_any_read(self):
        require_each(self, QML, (
            "function contractMatchesController()",
            "function connectedFromController()",
            "typeof controller.allowedTopics !== \"function\"",
            "contractTopics.indexOf(allowed[i]) < 0",
            "if (!connectedFromController() || !contractMatchesController())",
        ))

    def test_records_are_bounded_and_wholly_rejected_on_bad_input(self):
        require_each(self, QML, (
            "readonly property int maxItems: 12", "supplied.length > maxItems",
            "function validRecord(record)", "contractTopics.indexOf(record.topic) < 0",
            "record.source !== hostEventSource", "code < 32 || code === 127",
        ))
        # A malformed entry must clear the entire snapshot, not skip one row.
        self.assertGreaterEqual(QML.count("reason = \"invalid-host-notification-source\""), 2)

    def test_no_fake_notifications_are_generated(self):
        for forbidden in ("Math.random", "Demo notification", "Sample notification",
                          "title: \"", "body: \"", "setTimeout", "Timer {"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)
        require_each(self, QML, (
            "No host notification source — nothing is shown",
            "Unavailable — no host notification source",
        ))


class FailClosedPresentationTests(unittest.TestCase):
    REFRESH_IS_DISABLED_WITHOUT_A_CONNECTED_SOURCE_ROWS = (
        (
            'test_refresh_is_disabled_without_a_connected_source',
            'enabled: notificationCenter.sourceConnected',
            'objectName: "canopyNotificationRefreshButton"',
            'notificationCenter.noSourceDisclosure',
            'onClicked: notificationCenter.reload()',
        ),
        (
            'test_close_and_escape_are_real_actions',
            'function closeCenter()',
            'objectName: "canopyNotificationCloseButton"',
            'onClicked: notificationCenter.closeCenter()',
            'Keys.onEscapePressed: notificationCenter.closeCenter()',
        ),
        (
            'test_panel_is_hidden_until_opened_and_has_empty_state',
            'visible: opened',
            'objectName: "canopyNotificationEmptyState"',
            'objectName: "canopyNotificationDisclosure"',
            'objectName: "canopyNotificationRow"',
        ),
    )

    def test_refresh_is_disabled_without_a_connected_source_rows(self):
        for label, *row in self.REFRESH_IS_DISABLED_WITHOUT_A_CONNECTED_SOURCE_ROWS:
            with self.subTest(label):
                require_each(self, QML, (row[0], row[1], row[2], row[3]))

    def test_no_privileged_host_action_in_the_panel(self):
        for forbidden in ("suspend", "lock", "toggle_wifi", "toggle_mute",
                          "QProcess", "launch("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML_CODE)


class CompiledShellWiringTests(unittest.TestCase):
    def test_qml_module_registers_the_component(self):
        self.assertIn("NotificationCenter.qml", CMAKE)
        self.assertRegex(CMAKE, r"QML_FILES[^\n]*NotificationCenter\.qml")

    def test_main_qml_instantiates_hidden_overlay_and_local_shortcut(self):
        require_each(self, MAIN_QML, (
            "NotificationCenter {", "controller: typeof canopyNotificationSource",
            "sequence: \"Ctrl+Alt+N\"",
            "onActivated: notificationCenter.toggleCenter()",
        ))

    def test_host_boundary_is_registered_but_disconnected_and_empty(self):
        require_each(self, MAIN_CPP, (
            "class NotificationHostSource final : public QObject",
            "Q_INVOKABLE bool connected() const { return false; }",
        ))
        self.assertIn("Q_INVOKABLE QVariantList snapshot() const { return QVariantList(); }",
                      MAIN_CPP)
        self.assertIn("setContextProperty(\n        QStringLiteral(\"canopyNotificationSource\")",
                      MAIN_CPP)

    def test_compiled_scene_self_test_exists(self):
        require_each(self, MAIN_CPP, (
            "static bool verifyNotificationCenterScene(",
            "--self-test-notification-center", "NOTIFICATION_CENTER_FIXTURE_PASS",
            "notification rows were fabricated without a host source",
            "refresh control enabled without a connected host source",
        ))
        self.assertIn("SELF_TEST_PASS: notification centre registered and fail closed",
                      MAIN_CPP)

    def test_existing_visual_contract_is_not_redefined(self):
        self.assertEqual(MAIN_CPP.count("Ctrl+Alt+N"), 0)
        self.assertNotIn("notificationCenter.visible = true", MAIN_CPP)


class TrustedHostSourceAlignmentTests(unittest.TestCase):
    """The panel accepts only records a trusted host adapter can really emit."""

    def test_source_identity_is_checked_before_any_snapshot_read(self):
        require_each(self, QML, (
            "typeof controller.source !== \"function\"",
            "controller.source() !== hostEventSource",
        ))
        self.assertIn("!connectedFromController() || !contractMatchesController()",
                      QML)

    def test_duplicate_allowed_topics_are_rejected(self):
        self.assertIn("allowed.indexOf(allowed[i]) !== i", QML)

    def test_duplicate_notice_ids_are_rejected(self):
        require_each(self, QML, ("var seenIds", "seenIds[record.id] === true", "seenIds[record.id] = true"))

    def test_panel_bounds_match_the_trusted_adapter(self):
        from canopy_features.notifications.host_event_source import (
            MAX_ITEMS, SOURCE,
        )

        self.assertIn("readonly property int maxItems: %d" % MAX_ITEMS, QML)
        self.assertIn("readonly property string hostEventSource: \"%s\"" % SOURCE,
                      QML)
        require_each(self, QML, ("record.title.length > 120", "record.body.length > 280"))

    def test_panel_never_creates_or_emits_an_event(self):
        for forbidden in ("HostEvent(", "HostEvents(", "emit(", "Math.random",
                          "setTimeout", "Timer {"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)


if __name__ == "__main__":
    unittest.main()
