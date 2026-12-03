import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Classic notification centre. Fail closed by construction: no notification
// daemon, no D-Bus/notification-daemon call, no socket, no process, no OS
// polling and no invented rows. The only accepted input is an explicit,
// trusted host source that reports itself connected and supplies bounded
// records tied to an ALREADY DEFINED canopy_core.host_events topic. The
// preview host source is disconnected, so the panel always opens to a visible
// disclosure and zero rows. A real host may inject a trusted
// canopy_features.notifications.host_event_source.TrustedHostEventSource as
// controller: every row then comes from a HostEvent delivered by the existing
// canopy_core.host_events bus. Opening, refreshing and closing are real local
// actions; no row claims an action Classic cannot perform.
//
// The centre is an explicit three-state machine over one bounded model:
//   empty         no entries at all; the panel states that no notification
//                 service is connected yet and names that missing piece
//   has-items     at least one entry is not dismissed; the count and the
//                 newest-first list are shown
//   all-dismissed entries remain in the model but every one is dismissed;
//                 the panel says so and offers to clear them
// Only add, dismiss, dismissAll and clearDismissed mutate the model. Every
// field, including timestamp, is supplied by the caller; the model never
// reads a time source, formats one or invents data of its own. Reload is
// snapshot ingestion: it constructs a fresh model from the trusted source's
// truth.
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
    readonly property string noSourceDisclosure:
        "Unavailable — no host notification source"
    readonly property string invalidSourceDisclosure:
        "Unavailable — invalid host notification source"

    // The empty state has to say why it is empty. With no host notification
    // service connected yet, that is the missing piece, stated once, without
    // an apology and without claiming a service exists.
    readonly property string emptyStateMessage:
        "No notifications — Classic has no notification service connected yet"

    // All entries ever accepted from a caller, dismissed ones included. The
    // visible list is derived below; a dismissed entry leaves it at once.
    property var notificationModel: []

    // NOTIFICATION-MODEL-BEGIN
    // Pure JS module. It owns no state: every function takes the current
    // array and returns either a new array or the same array when it refuses.
    // Four mutations only: add, dismiss, dismissAll, clearDismissed.
    // fromRecords is a snapshot constructor, not a mutation.
    readonly property var notificationStore: ({
        stateEmpty: "empty",
        stateHasItems: "has-items",
        stateAllDismissed: "all-dismissed",

        emptyModel: function () {
            return []
        },

        stateOf: function (items) {
            var shown = 0
            for (var i = 0; i < items.length; ++i) {
                if (items[i] && items[i].dismissed !== true)
                    ++shown
            }
            if (shown > 0)
                return "has-items"
            if (items.length > 0)
                return "all-dismissed"
            return "empty"
        },

        visibleItems: function (items) {
            var shown = []
            for (var i = 0; i < items.length; ++i) {
                if (items[i] && items[i].dismissed !== true)
                    shown.push(items[i])
            }
            return shown
        },

        // Every model field is checked here. timestamp is an opaque string
        // supplied by the caller (for example an ISO-8601 instant); empty
        // means the caller did not report one, and the model never fills it.
        accepts: function (notification) {
            if (!notification || typeof notification !== "object")
                return false
            if (typeof notification.id !== "string"
                    || notification.id.length < 1
                    || notification.id.length > 64)
                return false
            if (typeof notification.app !== "string"
                    || notification.app.length < 1
                    || notification.app.length > 64)
                return false
            if (typeof notification.summary !== "string"
                    || notification.summary.length < 1
                    || notification.summary.length > 120)
                return false
            if (typeof notification.body !== "string"
                    || notification.body.length > 280)
                return false
            if (typeof notification.timestamp !== "string"
                    || notification.timestamp.length > 64)
                return false
            var text = notification.id + notification.app
                    + notification.summary + notification.body
                    + notification.timestamp
            for (var i = 0; i < text.length; ++i) {
                var code = text.charCodeAt(i)
                if (code < 32 || code === 127)
                    return false
            }
            return true
        },

        add: function (items, notification) {
            if (!notificationStore.accepts(notification))
                return items
            for (var i = 0; i < items.length; ++i) {
                if (items[i] && items[i].id === notification.id)
                    return items
            }
            var entry = {
                id: notification.id,
                app: notification.app,
                summary: notification.summary,
                body: notification.body,
                timestamp: notification.timestamp,
                dismissed: false
            }
            var next = items.slice(0)
            var at = 0
            // Newest first: the caller's timestamp decides the position, and
            // an equal timestamp puts the newly added entry on top.
            while (at < next.length && next[at].timestamp > entry.timestamp)
                ++at
            next.splice(at, 0, entry)
            return next
        },

        dismiss: function (items, identifier) {
            if (typeof identifier !== "string")
                return items
            var next = []
            var changed = false
            for (var i = 0; i < items.length; ++i) {
                var item = items[i]
                if (!item)
                    continue
                if (item.id === identifier && item.dismissed !== true) {
                    next.push({
                        id: item.id,
                        app: item.app,
                        summary: item.summary,
                        body: item.body,
                        timestamp: item.timestamp,
                        dismissed: true
                    })
                    changed = true
                } else {
                    next.push(item)
                }
            }
            return changed ? next : items
        },

        dismissAll: function (items) {
            var next = []
            var changed = false
            for (var i = 0; i < items.length; ++i) {
                var item = items[i]
                if (!item)
                    continue
                if (item.dismissed !== true) {
                    next.push({
                        id: item.id,
                        app: item.app,
                        summary: item.summary,
                        body: item.body,
                        timestamp: item.timestamp,
                        dismissed: true
                    })
                    changed = true
                } else {
                    next.push(item)
                }
            }
            return changed ? next : items
        },

        clearDismissed: function (items) {
            var next = []
            for (var i = 0; i < items.length; ++i) {
                var item = items[i]
                if (item && item.dismissed !== true)
                    next.push(item)
            }
            return next.length === items.length ? items : next
        },

        // Snapshot constructor. The source reports newest first, so the
        // entries are folded in reverse to keep that order for equal
        // timestamps while the insertion rule above stays newest-first.
        fromRecords: function (entries, dismissedIds) {
            var out = notificationStore.emptyModel()
            for (var i = entries.length - 1; i >= 0; --i) {
                var next = notificationStore.add(out, entries[i])
                if (next !== out)
                    out = next
            }
            if (dismissedIds) {
                for (var key in dismissedIds) {
                    if (dismissedIds[key] === true)
                        out = notificationStore.dismiss(out, key)
                }
            }
            return out
        }
    })
    // NOTIFICATION-MODEL-END

    // NOTIFICATION-MUTATIONS-BEGIN
    function addNotification(notification) {
        var next = notificationStore.add(notificationModel, notification)
        if (next === notificationModel)
            return false
        notificationModel = next
        return true
    }
    function dismissNotification(identifier) {
        var next = notificationStore.dismiss(notificationModel, identifier)
        if (next === notificationModel)
            return false
        notificationModel = next
        return true
    }
    function dismissAllNotifications() {
        var next = notificationStore.dismissAll(notificationModel)
        if (next === notificationModel)
            return false
        notificationModel = next
        return true
    }
    function clearDismissedNotifications() {
        var next = notificationStore.clearDismissed(notificationModel)
        if (next === notificationModel)
            return false
        notificationModel = next
        return true
    }
    // NOTIFICATION-MUTATIONS-END

    readonly property var visibleNotifications:
        notificationStore.visibleItems(notificationModel)
    readonly property string notificationState:
        notificationStore.stateOf(notificationModel)
    readonly property int itemCount: visibleNotifications.length
    readonly property int dismissedCount: notificationModel.length - itemCount
    readonly property bool sourceConnected: reason === "ok"
    readonly property bool controllerPresent:
        controller !== null && typeof controller !== "undefined"
        && typeof controller.snapshot === "function"

    property string reason: "no-host-notification-source"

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

    function emptyStateLine() {
        if (reason === "invalid-host-notification-source")
            return "No notifications — the notification service rejected its last report"
        if (reason === "ok")
            return "No notifications — the connected notification service reports none"
        return emptyStateMessage
    }

    // One honest line per state. The count is part of the line whenever the
    // model holds anything, so the overlay never shows a bare list.
    function composeStateLine() {
        if (notificationState === "has-items") {
            if (itemCount === 1)
                return "1 notification — newest first"
            return itemCount + " notifications — newest first"
        }
        if (notificationState === "all-dismissed")
            return "No current notifications — " + dismissedCount + " dismissed"
        return emptyStateLine()
    }
    readonly property string stateText: composeStateLine()

    // One bounded read; never called on a timer. Any malformed record rejects
    // the whole snapshot instead of showing a partial, plausible-looking list.
    // Snapshot ingestion constructs a fresh model, so a disconnected source
    // leaves nothing stale on screen.
    function reload() {
        if (!connectedFromController() || !contractMatchesController()) {
            notificationModel = notificationStore.emptyModel()
            reason = "no-host-notification-source"
            return false
        }
        var supplied
        try {
            supplied = controller.snapshot()
        } catch (error) {
            supplied = null
        }
        if (!Array.isArray(supplied) || supplied.length > maxItems) {
            notificationModel = notificationStore.emptyModel()
            reason = "invalid-host-notification-source"
            return false
        }
        var accepted = []
        var seenIds = Object.create(null)
        for (var i = 0; i < supplied.length; ++i) {
            var record = supplied[i]
            if (!validRecord(record) || seenIds[record.id] === true) {
                notificationModel = notificationStore.emptyModel()
                reason = "invalid-host-notification-source"
                return false
            }
            seenIds[record.id] = true
            accepted.push({
                id: record.id,
                app: typeof record.app === "string" ? record.app : hostEventSource,
                summary: record.title,
                body: record.body,
                timestamp: typeof record.timestamp === "string"
                           ? record.timestamp : ""
            })
        }
        var dismissedIds = Object.create(null)
        for (var j = 0; j < notificationModel.length; ++j) {
            if (notificationModel[j].dismissed === true)
                dismissedIds[notificationModel[j].id] = true
        }
        notificationModel = notificationStore.fromRecords(accepted, dismissedIds)
        reason = "ok"
        return true
    }

    function emptyMessage() {
        if (reason === "no-host-notification-source")
            return noSourceDisclosure
        if (reason === "invalid-host-notification-source")
            return invalidSourceDisclosure
        // A connected source with zero rows is explained once, by the empty
        // state below, so the status line never repeats.
        return ""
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
            text: notificationCenter.stateText
            // The empty state below owns the empty sentence and the
            // disclosure owns the unavailable status, so the caption only
            // speaks for filled and all-dismissed states.
            visible: notificationCenter.notificationState !== "empty"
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
            visible: notificationCenter.notificationState === "empty"
            Label {
                objectName: "canopyNotificationEmptyStateLine"
                anchors.centerIn: parent
                width: parent.width - 28
                text: notificationCenter.stateText
                color: "#546b80"
                font.pixelSize: 13
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                Accessible.name: text
                // The exact fail-closed source reason, for assistive tech,
                // without repeating it as a second visible sentence.
                Accessible.description:
                    notificationCenter.reason === "ok"
                    ? "No host notification source — nothing is shown"
                    : notificationCenter.noSourceDisclosure
            }
        }

        Rectangle {
            id: allDismissedState
            objectName: "canopyNotificationAllDismissedState"
            anchors.top: disclosure.bottom
            anchors.topMargin: 12
            anchors.horizontalCenter: parent.horizontalCenter
            width: panel.width - 40
            height: 180
            radius: 14
            color: "#e6eef5"
            border.width: 1
            border.color: "#cbdbe8"
            visible: notificationCenter.notificationState === "all-dismissed"
            Column {
                anchors.centerIn: parent
                width: parent.width - 28
                spacing: 10
                Label {
                    objectName: "canopyNotificationAllDismissedLine"
                    width: parent.width
                    text: notificationCenter.stateText
                    color: "#546b80"
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                    Accessible.name: text
                }
                Button {
                    objectName: "canopyNotificationClearDismissedButton"
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "Clear dismissed"
                    Accessible.name: "Clear dismissed notifications"
                    onClicked: notificationCenter.clearDismissedNotifications()
                }
            }
        }

        ListView {
            id: rows
            objectName: "canopyNotificationRows"
            anchors.top: disclosure.bottom
            anchors.topMargin: 12
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: 18
            anchors.rightMargin: 18
            anchors.bottom: footerRow.top
            anchors.bottomMargin: 8
            clip: true
            spacing: 8
            visible: notificationCenter.notificationState === "has-items"
            model: notificationCenter.visibleNotifications
            ScrollBar.vertical: ScrollBar { }

            delegate: Rectangle {
                id: notificationRow
                objectName: "canopyNotificationRow"
                required property var modelData
                width: rows.width - 6
                height: 66
                radius: 12
                color: "#ffffff"
                border.width: 1
                border.color: "#d6e4ee"

                Column {
                    anchors.left: parent.left
                    anchors.leftMargin: 12
                    anchors.right: dismissButton.left
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 2
                    Label {
                        width: parent.width
                        text: notificationRow.modelData.timestamp !== ""
                              ? notificationRow.modelData.app + " · "
                                + notificationRow.modelData.timestamp
                              : notificationRow.modelData.app
                        color: "#5687b3"
                        font.pixelSize: 10
                        elide: Text.ElideRight
                        Accessible.name: text
                    }
                    Label {
                        width: parent.width
                        text: notificationRow.modelData.summary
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
                Button {
                    id: dismissButton
                    objectName: "canopyNotificationDismissButton"
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Dismiss"
                    Accessible.name: "Dismiss "
                        + notificationRow.modelData.summary
                    onClicked: notificationCenter.dismissNotification(
                        notificationRow.modelData.id)
                }
            }
        }

        RowLayout {
            id: footerRow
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
                id: dismissAllButton
                objectName: "canopyNotificationDismissAllButton"
                text: "Dismiss all"
                enabled: notificationCenter.notificationState === "has-items"
                Accessible.name: "Dismiss all notifications"
                onClicked: notificationCenter.dismissAllNotifications()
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
