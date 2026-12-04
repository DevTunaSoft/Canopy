import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Classic notification centre. Fail closed by construction: no notification
// daemon, no D-Bus/notification-daemon call, no socket, no process, no OS
// polling and no invented rows. Two bounded sources can supply records, and
// only these two:
//
//   host     an explicit, trusted host source that reports itself connected
//            and supplies records tied to an ALREADY DEFINED
//            canopy_core.host_events topic. The preview host source is
//            disconnected, so a real host must inject
//            canopy_features.notifications.host_event_source.TrustedHostEventSource
//            as controller; every row then comes from a HostEvent delivered
//            by the existing canopy_core.host_events bus.
//   service  the session-bus notification stream read by NotificationBackend
//            (C++, Qt D-Bus only) and exposed as one bounded list. QML opens
//            no bus, resolves no message field and runs nothing; it copies
//            rows the backend already bounded and reports the state the
//            backend already knows.
//
// The centre is an explicit three-state machine over ONE bounded model:
//   empty         no entries at all; the panel states that no notification
//                 service is connected yet and names that missing piece
//   has-items     at least one entry is not dismissed; the count and the
//                 newest-first list are shown
//   all-dismissed entries remain in the model but every one is dismissed;
//                 the panel says so and offers to clear them
// Only add, dismiss, dismissAll and clearDismissed mutate the model. Every
// field, including timestamp, is supplied by the caller; the model never
// reads a time source, formats one or invents data of its own. Reload is
// snapshot ingestion: it constructs a fresh model from whichever source is
// live, through the same checks and into the same three states. Opening,
// refreshing and closing are real local actions; no row claims an action
// Classic cannot perform.
//
// The service source is honest about its reach, and that gap is data rather
// than a second empty state: a session-bus client cannot see another
// application's Notify call, and a Qt build without a bus message filter
// reports notify-filter-unavailable. Either reason travels as `reason` into
// the empty state above, which says why the panel is empty instead of
// pretending it can observe the bus or filling itself with invented rows.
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

    // Which source produced the current model: "host", "service" or "none".
    // Only the row ids and the empty-state wording depend on it; both sources
    // feed the same three-state model below.
    property string lastSource: "none"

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
        if (typeof record.id !== "number" || !isFinite(record.id)
                || record.id <= 0)
            return false
        if (typeof record.receivedAtMs !== "number"
                || !isFinite(record.receivedAtMs) || record.receivedAtMs < 0)
            return false
        var text = record.appName + record.summary + record.body
        for (var i = 0; i < text.length; ++i) {
            var code = text.charCodeAt(i)
            if (code < 32 || (code >= 127 && code <= 159))
                return false
        }
        return true
    }

    // A host record is copied field by field into the model's six fields;
    // nothing is added that the host did not report.
    function hostEntry(record) {
        return {
            id: record.id,
            app: typeof record.app === "string" ? record.app : hostEventSource,
            summary: record.title,
            body: record.body,
            timestamp: typeof record.timestamp === "string"
                       ? record.timestamp : ""
        }
    }

    // The same copy for a bus row. The backend reports the receipt instant as
    // epoch milliseconds, so the panel pins it to one ISO-8601 string: the
    // model still receives a caller-supplied literal and reads no time source
    // of its own. A summary-less notification keeps its text visible by
    // promoting the body to the headline, so no accepted row is silently
    // dropped.
    function serviceTimestamp(receivedAtMs) {
        try {
            return new Date(receivedAtMs).toISOString()
        } catch (error) {
            return ""
        }
    }

    function serviceEntry(record) {
        return {
            id: String(record.id),
            app: typeof record.appName === "string" && record.appName !== ""
                 ? record.appName : "Unnamed application",
            summary: record.summary !== "" ? record.summary : record.body,
            body: record.summary !== "" ? record.body : "",
            timestamp: serviceTimestamp(record.receivedAtMs)
        }
    }

    // The empty state has to say why it is empty, and the reason is data: the
    // same three-state line explains a missing host, a rejected report, a
    // missing session bus and a build that cannot observe another
    // application's notifications. No second empty path is grown for the bus.
    function emptyStateLine() {
        if (reason === "invalid-host-notification-source"
                || reason === "invalid-notification-service")
            return "No notifications — the notification service rejected its last report"
        if (reason === "dbus-session-missing")
            return "No notifications — no session bus is available to read"
        if (reason === "notify-filter-unavailable")
            return "No notifications — Classic cannot see notifications sent to another application"
        if (reason === "ok")
            return lastSource === "service"
                   ? "No notifications — the session bus reports none"
                   : "No notifications — the connected notification service reports none"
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

    // A connected trusted host is preferred. It reports its own contract, so
    // a host that cannot honour it is simply absent, never half-read.
    function readHostSource() {
        if (!connectedFromController() || !contractMatchesController())
            return null
        var supplied
        try {
            supplied = controller.snapshot()
        } catch (error) {
            supplied = null
        }
        return { source: "host", state: "ok", supplied: supplied }
    }

    // With no host, the backend's own bounded list is the source. Its
    // connected flag and reason are copied unchanged: the panel never guesses
    // a service name, asks who owns it, or reports a state the backend did not
    // report. A Qt that did not register the singleton has no source at all.
    function readServiceSource() {
        var service = serviceSource
        if (!service || typeof service.notifications === "undefined")
            return { source: "none", state: "no-host-notification-source",
                     supplied: null }
        var supplied
        try {
            supplied = service.notifications
        } catch (error) {
            supplied = null
        }
        var state
        try {
            state = service.connected === true ? "ok" : String(service.reason)
        } catch (error) {
            state = "invalid-notification-service"
        }
        return { source: "service", state: state, supplied: supplied }
    }

    function readLiveSource() {
        var host = readHostSource()
        return host !== null ? host : readServiceSource()
    }

    // One bounded read; never called on a timer. Whichever source is live, the
    // rows pass the same bounds check, the same record gate and the same
    // snapshot constructor, so there is exactly one ingestion path and one
    // empty state. A malformed reading rejects the whole snapshot instead of
    // showing a partial, plausible-looking list.
    function reload() {
        var reading = readLiveSource()
        lastSource = reading.source
        if (reading.state !== "ok") {
            notificationModel = notificationStore.emptyModel()
            reason = reading.state
            return false
        }
        var supplied = reading.supplied
        if (!Array.isArray(supplied)
                || (reading.source === "service"
                    && supplied.length > maxServiceItems)
                || (reading.source === "host"
                    && supplied.length > maxItems)) {
            notificationModel = notificationStore.emptyModel()
            // One refusal, named for whichever source produced the reading:
            // the host contract owns the base token, the bus its own.
            reason = "invalid-host-notification-source"
            if (reading.source === "service")
                reason = "invalid-notification-service"
            return false
        }
        var accepted = []
        var seenIds = Object.create(null)
        for (var i = 0; i < supplied.length; ++i) {
            var record = supplied[i]
            var valid = reading.source === "service"
                        ? validServiceRecord(record)
                        : validRecord(record)
            if (!valid || seenIds[record.id] === true) {
                notificationModel = notificationStore.emptyModel()
                reason = "invalid-host-notification-source"
                if (reading.source === "service")
                    reason = "invalid-notification-service"
                return false
            }
            seenIds[record.id] = true
            accepted.push(reading.source === "service"
                          ? serviceEntry(record)
                          : hostEntry(record))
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
    // it accepted or dropped a bounded call, and the same reload() reads it.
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
                    ? (notificationCenter.lastSource === "service"
                       ? "No session-bus notifications — nothing is shown"
                       : "No host notification source — nothing is shown")
                    : notificationCenter.emptyMessage()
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
