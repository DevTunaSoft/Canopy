import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Classic notification centre. Fail closed by construction: no invented rows,
// no polling, no timer, no socket, no process and no privileged action. The
// only accepted inputs are (1) an explicit, trusted host source that reports
// itself connected and supplies bounded records tied to an ALREADY DEFINED
// canopy_core.host_events topic, and (2) the session-bus notification stream
// read by NotificationBackend (C++, Qt D-Bus only) through the bounded
// `notifications` model it exposes. QML never opens a bus, resolves a message
// field or executes anything; it reads rows and the backend's own state.
//
// The backend is honest about its reach: a session-bus client cannot see
// another application's Notify call, and a Qt build without a bus message
// filter reports notify-filter-unavailable. In both cases the panel keeps its
// visible disclosure and zero rows. Opening, refreshing and closing are real
// local actions; no row claims an action Classic cannot perform.
FocusScope {
    id: notificationCenter
    objectName: "canopyNotificationCenterOverlay"

    property bool opened: false
    // Optional trusted host adapter: connected(), source(), allowedTopics()
    // and snapshot() -> array of bounded records. Absent/disconnected by
    // default. Records are never generated inside QML.
    property var controller: null

    // Exact canopy_core.host_events v2 topic contract. No new topic is
    // invented, and no event is emitted from this component.
    readonly property var contractTopics: [
        "app.catalog.changed",
        "window.state.changed",
        "session.state.changed",
        "capabilities.report"
    ]
    readonly property string hostEventSource: "host-events"
    readonly property int maxItems: 12
    // Live session-bus stream: the bounded model exposed by NotificationBackend
    // (QML singleton). Never a network, process or shell call.
    readonly property var serviceSource: NotificationBackend
    readonly property int maxServiceItems: 50
    readonly property string noSourceDisclosure:
        "Unavailable — no host notification source"
    readonly property string invalidSourceDisclosure:
        "Unavailable — invalid host notification source"

    property var records: []
    property string reason: "no-host-notification-source"
    readonly property int itemCount: records.length
    readonly property bool sourceConnected: reason === "ok"
    readonly property bool controllerPresent:
        controller !== null && typeof controller !== "undefined"
        && typeof controller.snapshot === "function"

    signal notificationSelected(string identifier)

    function connectedFromController() {
        if (!controllerPresent)
            return false
        try {
            if (typeof controller.connected === "function")
                return controller.connected() === true
            if (typeof controller.connected === "boolean")
                return controller.connected === true
        } catch (error) {
            return false
        }
        return false
    }

    function contractMatchesController() {
        if (typeof controller.source !== "function")
            return false
        try {
            if (controller.source() !== hostEventSource)
                return false
        } catch (error) {
            return false
        }
        if (typeof controller.allowedTopics !== "function")
            return false
        var allowed
        try {
            allowed = controller.allowedTopics()
        } catch (error) {
            return false
        }
        if (!Array.isArray(allowed) || allowed.length !== contractTopics.length)
            return false
        for (var i = 0; i < allowed.length; ++i) {
            if (typeof allowed[i] !== "string"
                    || contractTopics.indexOf(allowed[i]) < 0
                    || allowed.indexOf(allowed[i]) !== i)
                return false
        }
        return true
    }

    function validRecord(record) {
        if (!record || typeof record !== "object")
            return false
        if (typeof record.id !== "string" || record.id.length < 1
                || record.id.length > 64)
            return false
        if (typeof record.topic !== "string"
                || contractTopics.indexOf(record.topic) < 0)
            return false
        if (record.source !== hostEventSource)
            return false
        if (typeof record.title !== "string" || record.title.length > 120
                || typeof record.body !== "string" || record.body.length > 280)
            return false
        // Refuse control characters before any text reaches a label.
        var text = record.id + record.title + record.body + record.topic
        for (var i = 0; i < text.length; ++i) {
            var code = text.charCodeAt(i)
            if (code < 32 || code === 127)
                return false
        }
        return true
    }

    // The backend has already bounded and stripped every field; this second
    // gate is the QML side of the same contract, so a compromised or future
    // backend still cannot push an oversized or control-bearing row through.
    function validServiceRecord(record) {
        if (!record || typeof record !== "object")
            return false
        if (typeof record.appName !== "string" || record.appName.length > 512
                || typeof record.summary !== "string" || record.summary.length > 512
                || typeof record.body !== "string" || record.body.length > 512)
            return false
        if (typeof record.urgency !== "number"
                || record.urgency < 0 || record.urgency > 2)
            return false
        if (typeof record.receivedAtMs !== "number")
            return false
        var text = record.appName + record.summary + record.body
        for (var i = 0; i < text.length; ++i) {
            var code = text.charCodeAt(i)
            if (code < 32 || (code >= 127 && code <= 159))
                return false
        }
        return true
    }

    // One bounded read; never called on a timer. Any malformed record rejects
    // the whole snapshot instead of showing a partial, plausible-looking list.
    function reload() {
        if (!connectedFromController() || !contractMatchesController()) {
            return reloadFromService()
        }
        var supplied
        try {
            supplied = controller.snapshot()
        } catch (error) {
            supplied = null
        }
        if (!Array.isArray(supplied) || supplied.length > maxItems) {
            records = []
            reason = "invalid-host-notification-source"
            return false
        }
        var accepted = []
        var seenIds = Object.create(null)
        for (var i = 0; i < supplied.length; ++i) {
            var record = supplied[i]
            if (!validRecord(record) || seenIds[record.id] === true) {
                records = []
                reason = "invalid-host-notification-source"
                return false
            }
            seenIds[record.id] = true
            accepted.push({
                id: record.id,
                title: record.title,
                body: record.body,
                source: record.source,
                topic: record.topic
            })
        }
        records = accepted
        reason = "ok"
        return true
    }

    // Session-bus path. The backend owns the 50-row cap (oldest dropped); this
    // rejects anything that breaks the same bounds rather than trimming it.
    function reloadFromService() {
        var service = serviceSource
        if (!service || typeof service.notifications === "undefined") {
            records = []
            reason = "no-host-notification-source"
            return false
        }
        var supplied
        try {
            supplied = service.notifications
        } catch (error) {
            supplied = null
        }
        if (!Array.isArray(supplied) || supplied.length > maxServiceItems) {
            records = []
            reason = "invalid-notification-service"
            return false
        }
        var accepted = []
        for (var i = 0; i < supplied.length; ++i) {
            if (!validServiceRecord(supplied[i])) {
                records = []
                reason = "invalid-notification-service"
                return false
            }
            accepted.push(supplied[i])
        }
        var state
        try {
            state = service.connected === true ? "ok" : String(service.reason)
        } catch (error) {
            state = "invalid-notification-service"
        }
        if (state !== "ok")
            accepted = []
        records = accepted
        reason = state
        return reason === "ok"
    }

    function emptyMessage() {
        if (reason === "no-host-notification-source")
            return noSourceDisclosure
        if (reason === "invalid-host-notification-source")
            return invalidSourceDisclosure
        if (reason === "invalid-notification-service")
            return "Unavailable — the notification service supplied malformed records"
        if (reason === "dbus-session-missing")
            return "Unavailable — no D-Bus session bus for notifications"
        if (reason === "notify-filter-unavailable")
            return "Unavailable — this Qt build cannot observe another application's notifications"
        // A connected source with zero rows is explained once, by the empty
        // state below, so the status line never repeats.
        return ""
    }

    function emptyStateText() {
        if (reason === "ok")
            return "No notifications received on the session bus"
        if (reason === "no-host-notification-source")
            return "No host notification source — nothing is shown"
        return "Notification service unavailable — nothing is shown"
    }

    function sourceDetail() {
        if (reason === "ok")
            return "Session-bus notifications; Canopy never owns the notification service"
        return "Host-reported events only; no local notification generation"
    }

    function openCenter() {
        opened = true
        reload()
        notificationCenter.forceActiveFocus()
    }
    function closeCenter() {
        opened = false
    }
    function toggleCenter() {
        if (opened)
            closeCenter()
        else
            openCenter()
    }

    // Live rows while the panel is open. No timer: the backend emits only when
    // it accepted or dropped a bounded call.
    Connections {
        target: notificationCenter.serviceSource
        function onNotificationsChanged() {
            if (notificationCenter.opened)
                notificationCenter.reload()
        }
        function onStateChanged() {
            if (notificationCenter.opened)
                notificationCenter.reload()
        }
    }

    visible: opened
    focus: opened
    Keys.onEscapePressed: notificationCenter.closeCenter()

    Rectangle {
        anchors.fill: parent
        color: "#690d1a2b"
        MouseArea {
            anchors.fill: parent
            onClicked: notificationCenter.closeCenter()
        }
    }

    Rectangle {
        id: panel
        objectName: "canopyNotificationCenterPanel"
        anchors.centerIn: parent
        width: Math.min(parent.width - 42, 520)
        height: Math.min(parent.height - 72, 462)
        radius: 22
        color: "#f3f8fc"
        border.width: 1
        border.color: "#b7d0dce8"
        clip: true

        Label {
            id: heading
            objectName: "canopyNotificationCenterHeading"
            anchors.top: parent.top
            anchors.topMargin: 18
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Notifications"
            color: "#2b3e52"
            font.pixelSize: 19
            font.weight: Font.DemiBold
            Accessible.name: "Notifications"
        }
        Label {
            id: subheading
            objectName: "canopyNotificationCaption"
            anchors.top: heading.bottom
            anchors.topMargin: 4
            anchors.horizontalCenter: parent.horizontalCenter
            width: panel.width - 40
            text: notificationCenter.sourceDetail()
            // The disclosure below owns the unavailable status; the caption
            // yields to it so the line renders exactly once.
            visible: notificationCenter.emptyMessage() === ""
            color: "#69798b"
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Accessible.name: text
        }
        Label {
            id: disclosure
            objectName: "canopyNotificationDisclosure"
            anchors.top: subheading.bottom
            anchors.topMargin: 8
            anchors.horizontalCenter: parent.horizontalCenter
            width: panel.width - 40
            text: notificationCenter.emptyMessage()
            visible: text !== ""
            color: "#8a4a32"
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Accessible.name: text
            Accessible.role: Accessible.AlertMessage
            Accessible.ignored: disclosure.text === ""
            // A11Y-ANNOUNCE-BEGIN
            property bool a11yAnnounceReady: false
            Component.onCompleted: a11yAnnounceReady = true
            onTextChanged: function(text) {
                if (text === "" || !a11yAnnounceReady)
                    return;
                if (canopyStatusAnnouncer.nativeAnnounceAvailable)
                    Accessible.announce(text, Accessible.Assertive);
                else
                    canopyStatusAnnouncer.announce(disclosure, text);
            }
            // A11Y-ANNOUNCE-END
        }

        Rectangle {
            id: emptyState
            objectName: "canopyNotificationEmptyState"
            anchors.top: disclosure.bottom
            anchors.topMargin: 12
            anchors.horizontalCenter: parent.horizontalCenter
            width: panel.width - 40
            height: 210
            radius: 14
            color: "#e6eef5"
            border.width: 1
            border.color: "#cbdbe8"
            visible: notificationCenter.itemCount === 0
            Label {
                anchors.centerIn: parent
                width: parent.width - 28
                text: notificationCenter.emptyStateText()
                color: "#546b80"
                font.pixelSize: 13
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                Accessible.name: text
            }
        }

        Column {
            id: rows
            anchors.top: disclosure.bottom
            anchors.topMargin: 12
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: 18
            anchors.rightMargin: 18
            spacing: 8
            visible: notificationCenter.itemCount > 0

            Repeater {
                model: notificationCenter.records
                delegate: Rectangle {
                    id: notificationRow
                    objectName: "canopyNotificationRow"
                    required property var modelData
                    width: rows.width
                    height: 52
                    radius: 12
                    color: "#ffffff"
                    border.width: 1
                    border.color: "#d6e4ee"
                    Column {
                        anchors.left: parent.left
                        anchors.leftMargin: 12
                        anchors.right: parent.right
                        anchors.rightMargin: 12
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 2
                        Label {
                            width: parent.width
                            text: notificationRow.modelData.summary !== undefined
                                  && notificationRow.modelData.summary !== ""
                                  ? notificationRow.modelData.summary
                                  : (notificationRow.modelData.title !== undefined
                                     ? notificationRow.modelData.title
                                     : notificationRow.modelData.appName)
                            color: "#2b3e52"
                            font.pixelSize: 12
                            font.weight: Font.Medium
                            elide: Text.ElideRight
                            Accessible.name: text
                        }
                        Label {
                            width: parent.width
                            text: notificationRow.modelData.body
                            color: "#69798b"
                            font.pixelSize: 11
                            elide: Text.ElideRight
                            Accessible.name: text
                        }
                    }
                }
            }
        }

        RowLayout {
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 16
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 12
            Button {
                id: refreshButton
                objectName: "canopyNotificationRefreshButton"
                text: "Refresh"
                enabled: notificationCenter.sourceConnected
                Accessible.name: "Refresh notifications"
                Accessible.description: enabled ? "Read the trusted host source once"
                                               : notificationCenter.noSourceDisclosure
                onClicked: notificationCenter.reload()
            }
            Button {
                id: closeButton
                objectName: "canopyNotificationCloseButton"
                text: "Close"
                Accessible.name: "Close notification centre"
                onClicked: notificationCenter.closeCenter()
            }
        }
    }
}
