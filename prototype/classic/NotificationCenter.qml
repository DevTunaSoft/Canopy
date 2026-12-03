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
    // (QML singleton). Never a network, process or shell call. A Qt that does
    // not register the singleton leaves this null, and the panel keeps the host
    // disclosure instead of failing to load.
    readonly property var serviceSource:
        typeof NotificationBackend !== "undefined" ? NotificationBackend : null
    readonly property int maxServiceItems: 50
    readonly property string noSourceDisclosure:
        "Unavailable — no host notification source"
    readonly property string invalidSourceDisclosure:
        "Unavailable — invalid host notification source"

    // Which source produced the current rows: "host", "service" or "none".
    // Only the caption and the empty-state wording depend on it.
    property string lastSource: "none"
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
            lastSource = "service"
            return reloadFromService()
        }
        lastSource = "host"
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
            return lastSource === "service"
                   ? "No notifications received on the session bus"
                   : "No notifications reported by the host"
        if (reason === "no-host-notification-source")
            return "No host notification source — nothing is shown"
        if (reason === "dbus-session-missing")
            return "Unavailable — no D-Bus session bus for notifications"
        if (reason === "notify-filter-unavailable")
            return "Unavailable — this Qt build cannot observe another application's notifications"
        return "Notification service unavailable — nothing is shown"
    }

    function openCenter() {
        notificationCenter.claimOverlayFocus()
        notificationCenter.reload()
    }
    function closeCenter() {
        return notificationCenter.closeTopmostOverlay()
    }
    function dismissCenter() {
        opened = false
        notificationCenter.releaseOverlayFocus()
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

    // ---- Explicit overlay focus stack ------------------------------------
    // Escape precedence, topmost first: menu, launcher, quick controls,
    // settings, notifications. One owner is held by one shared stack
    // object, so focus is decided by this state, never by z-order.
    readonly property string overlayId: "notifications"
    readonly property int escapePrecedence: 5
    property Item previousFocusItem: null
    property bool siblingWatchConnected: false

    Theme { id: focusTheme }

    // One explicit stack object is shared by every Classic overlay. Any
    // overlay may be the first to open; the carrier is discovered by
    // objectName, never by z-order.
    QtObject {
        id: localOverlayFocusStack
        property string owner: ""
        property int priority: 99
        property var handlers: ({})
        property var meta: ({})
    }
    readonly property QtObject focusStackCarrier: localOverlayFocusStack

    function overlayHost() {
        return Window.window ? Window.window.contentItem : null
    }

    function overlayStack() {
        var host = overlayHost()
        var names = ["canopyApplicationLauncher", "canopySettingsPanel",
                     "canopyNotificationCenterOverlay", "canopyQuickControlsOverlay"]
        for (var i = 0; i < names.length; ++i) {
            var item = findOverlayItem(host, names[i])
            if (item && item.focusStackCarrier)
                return item.focusStackCarrier
        }
        return localOverlayFocusStack
    }

    function findOverlayItem(item, name) {
        if (!item)
            return null
        if (item.objectName === name)
            return item
        var children = item.children || []
        for (var i = 0; i < children.length; ++i) {
            var found = findOverlayItem(children[i], name)
            if (found)
                return found
        }
        return null
    }

    function menusOwner(item) {
        if (!item)
            return null
        if (typeof item.menuFor === "function")
            return item
        var children = item.children || []
        for (var i = 0; i < children.length; ++i) {
            var found = menusOwner(children[i])
            if (found)
                return found
        }
        return null
    }

    function closeShellMenus() {
        var bar = findOverlayItem(overlayHost(), "canopyShellMenuBar")
        var owner = menusOwner(bar)
        if (!owner)
            return false
        var names = ["File", "Edit", "View", "Go", "Window", "Help"]
        var closed = false
        for (var i = 0; i < names.length; ++i) {
            var menu = owner.menuFor(names[i])
            if (menu && menu.visible) {
                menu.close()
                closed = true
            }
        }
        return closed
    }

    function closeUnownedOverlays() {
        var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
        if (quick && quick !== notificationCenter && quick.opened === true
                && typeof quick.closeControls === "function")
            quick.closeControls()
        closeShellMenus()
    }

    function watchSiblingOverlays() {
        var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
        if (!quick || siblingWatchConnected)
            return
        siblingWatchConnected = true
        quick.openedChanged.connect(function() {
            if (quick.opened && notificationCenter.opened)
                notificationCenter.dismissCenter()
        })
    }

    function collectFocusTargets(item, out) {
        if (!item)
            return out
        if (item !== notificationCenter && item.visible === true
                && item.enabled === true && item.activeFocusOnTab === true)
            out.push(item)
        var children = item.children || []
        for (var i = 0; i < children.length; ++i)
            collectFocusTargets(children[i], out)
        return out
    }

    function focusTargets() {
        return collectFocusTargets(notificationCenter, [])
    }

    function focusFirst() {
        var targets = focusTargets()
        if (targets.length > 0)
            targets[0].forceActiveFocus()
        else
            notificationCenter.forceActiveFocus()
    }

    function focusCycle(step) {
        var targets = focusTargets()
        if (targets.length === 0)
            return false
        var current = Window.window ? Window.window.activeFocusItem : null
        var index = targets.indexOf(current)
        if (index < 0)
            index = step > 0 ? -1 : 0
        var next = (index + step + targets.length) % targets.length
        targets[next].forceActiveFocus()
        return true
    }

    function focusCycleNext() {
        return focusCycle(1)
    }

    function focusCyclePrevious() {
        return focusCycle(-1)
    }

    function claimOverlayFocus() {
        var stack = overlayStack()
        if (stack) {
            var keys = []
            for (var key in stack.handlers)
                keys.push(key)
            for (var i = 0; i < keys.length; ++i) {
                if (keys[i] !== overlayId
                        && typeof stack.handlers[keys[i]] === "function")
                    stack.handlers[keys[i]]()
            }
            delete stack.meta[overlayId]
            stack.handlers[overlayId] = function() {
                notificationCenter.dismissCenter()
            }
            stack.meta[overlayId] = { priority: escapePrecedence, open: true }
            stack.owner = overlayId
            stack.priority = escapePrecedence
        }
        closeUnownedOverlays()
        previousFocusItem = Window.window ? Window.window.activeFocusItem : null
        opened = true
        focusFirst()
        watchSiblingOverlays()
    }

    function releaseOverlayFocus() {
        var stack = overlayStack()
        if (stack) {
            delete stack.handlers[overlayId]
            delete stack.meta[overlayId]
            if (stack.owner === overlayId) {
                stack.owner = ""
                stack.priority = 99
            }
        }
        if (previousFocusItem && previousFocusItem.visible === true
                && previousFocusItem.enabled === true)
            previousFocusItem.forceActiveFocus()
        previousFocusItem = null
    }

    function topmostOverlay() {
        var best = ""
        var bestPriority = 1000
        var stack = overlayStack()
        if (stack) {
            for (var key in stack.meta) {
                var meta = stack.meta[key]
                if (meta.open === true && meta.priority < bestPriority) {
                    best = key
                    bestPriority = meta.priority
                }
            }
        }
        var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
        if (quick && quick.opened === true && 3 < bestPriority) {
            best = "quick_controls"
            bestPriority = 3
        }
        return best
    }

    function closeTopmostOverlay() {
        if (closeShellMenus())
            return true
        var top = topmostOverlay()
        if (top === overlayId) {
            notificationCenter.dismissCenter()
            return true
        }
        if (top === "quick_controls") {
            var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
            if (quick && typeof quick.closeControls === "function") {
                quick.closeControls()
                return true
            }
        }
        var stack = overlayStack()
        if (stack && typeof stack.handlers[top] === "function") {
            stack.handlers[top]()
            return true
        }
        if (notificationCenter.opened) {
            notificationCenter.dismissCenter()
            return true
        }
        return false
    }

    visible: opened
    focus: opened
    Keys.onEscapePressed: notificationCenter.closeCenter()
    Keys.onTabPressed: function(event) {
        notificationCenter.focusCycleNext()
        event.accepted = true
    }
    Keys.onBacktabPressed: function(event) {
        notificationCenter.focusCyclePrevious()
        event.accepted = true
    }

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
            text: "Host-reported events only; no local notification generation"
            // The disclosure below owns the unavailable status; the caption
            // yields to it so the line renders exactly once, and yields to the
            // session-bus caption when the bus is the live source.
            visible: notificationCenter.emptyMessage() === ""
                     && notificationCenter.lastSource !== "service"
            color: "#69798b"
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Accessible.name: text
        }
        // Same slot, different source: shown only when session-bus rows are the
        // live source, so the host wording is never applied to bus data.
        Label {
            id: serviceSubheading
            objectName: "canopyNotificationServiceCaption"
            anchors.top: heading.bottom
            anchors.topMargin: 4
            anchors.horizontalCenter: parent.horizontalCenter
            width: panel.width - 40
            text: "Session-bus notifications; Canopy never owns the notification service"
            visible: notificationCenter.emptyMessage() === ""
                     && notificationCenter.lastSource === "service"
            color: "#69798b"
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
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
                activeFocusOnTab: true
                Accessible.name: "Refresh notifications"
                Accessible.description: enabled ? "Read the trusted host source once"
                                               : notificationCenter.noSourceDisclosure
                onClicked: notificationCenter.reload()
                Keys.onTabPressed: function(event) {
                    notificationCenter.focusCycleNext()
                    event.accepted = true
                }
                Keys.onBacktabPressed: function(event) {
                    notificationCenter.focusCyclePrevious()
                    event.accepted = true
                }
                background: Rectangle {
                    radius: 8
                    color: refreshButton.activeFocus ? focusTheme.tileHover
                                                     : focusTheme.tile
                    border.width: refreshButton.activeFocus ? 2 : 1
                    border.color: refreshButton.activeFocus ? focusTheme.accent
                                                            : "#b7d0dce8"
                }
            }
            Button {
                id: closeButton
                objectName: "canopyNotificationCloseButton"
                text: "Close"
                activeFocusOnTab: true
                Accessible.name: "Close notification centre"
                onClicked: notificationCenter.closeCenter()
                Keys.onTabPressed: function(event) {
                    notificationCenter.focusCycleNext()
                    event.accepted = true
                }
                Keys.onBacktabPressed: function(event) {
                    notificationCenter.focusCyclePrevious()
                    event.accepted = true
                }
                background: Rectangle {
                    radius: 8
                    color: closeButton.activeFocus ? focusTheme.tileHover
                                                   : focusTheme.tile
                    border.width: closeButton.activeFocus ? 2 : 1
                    border.color: closeButton.activeFocus ? focusTheme.accent
                                                          : "#b7d0dce8"
                }
            }
        }
    }
}
