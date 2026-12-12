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
// RENDERING IS THE MODEL'S DECISION. The host also injects
// canopy_features.notifications.panel_model.NotificationPanelModel as
// `panelModel`. Its render() joins the trusted snapshot with the persisted
// dismissals and returns the only rows this file will draw, in the model's
// order. QML never filters, reorders or invents a row: a row the model did not
// return is not drawn, and the count in the caption is the model's rendered
// count, not the raw host list length. The two empty states are distinct and
// the model's own counts choose between them:
//   empty          nothing was delivered at all; the panel says there is
//                  nothing to show
//   all-dismissed  rows were delivered but the model rendered none of them
//                  because every one is dismissed; the panel says so
// Dismissal is asked of the model (dismiss(identity)) and the centre is then
// re-rendered from it; QML never removes a row from a list by itself. A
// completed dismissal is announced once through the same guarded announcer the
// rest of the shell uses, naming the row and what the panel holds afterwards; a
// dismissal the model refused announces nothing, because nothing happened. A
// degraded dismissal store is reported through the model's own status line,
// never hidden.
//
// ARRIVAL IS NOT A DISPLAY EVENT. The model injected as `panelModel` is the
// row authority and MAY buffer: the product model is
// canopy_features.notifications.notification_buffer.BufferedNotificationPanelModel,
// which keeps what the arrival gate admitted while this centre was closed, so
// opening later shows what happened. `captureArrivals()` is the entry point the
// shell calls from the arrival path; it never sets `opened` or claims focus,
// and `visible: opened` is the only thing that puts a row on screen. It renders
// as it captures, so the badge is current before the panel is looked at. This
// file makes no claim that every injected model retains anything: the compiled
// preview registers a read-only bridge that holds no rows, and the centre
// reports exactly the rows that model rendered - no more and no fewer.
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
    // Live session-bus stream: the bounded list NotificationBackend already
    // parsed and capped, exposed as the QML singleton. QML opens no bus and
    // resolves no message field; it copies rows the backend bounded and
    // reports the state the backend already knows. A Qt that does not register
    // the singleton leaves this null, and the panel keeps its host disclosure
    // instead of failing to load.
    readonly property var serviceSource:
        typeof NotificationBackend !== "undefined" ? NotificationBackend : null
    readonly property int maxServiceItems: 50
    // Which source the last read came from: "host" or "service". Both feed the
    // same panel model, so this only chooses the empty-state wording.
    property string lastSource: "none"
    // The buffer keeps at most this many rows
    // (notification_buffer.MAX_BUFFERED). It is the panel's draw bound too: a
    // buffered row the model returned is never rejected for being old, so the
    // badge and the list can never disagree about what is buffered.
    readonly property int maxBufferedRows: 200
    readonly property string noSourceDisclosure:
        "Unavailable — no host notification source"
    readonly property string invalidSourceDisclosure:
        "Unavailable — invalid host notification source"
    readonly property string noPanelModelDisclosure:
        "Unavailable — no notification panel model"
    readonly property string invalidPanelModelDisclosure:
        "Unavailable — invalid notification panel model"

    readonly property bool controllerPresent:
        controller !== null && typeof controller !== "undefined"
        && typeof controller.snapshot === "function"
    // The model is the row authority, so its absence fails closed before the
    // host snapshot is even read.
    readonly property bool panelModelPresent:
        panelModel !== null && typeof panelModel !== "undefined"
        && typeof panelModel.render === "function"
        && typeof panelModel.dismiss === "function"
    // Only an "ok" read means a connected source; every refusal keeps the
    // refresh control disabled.
    readonly property bool sourceConnected: reason === "ok"

    // The empty state has to say why it is empty. With no host notification
    // service connected yet, that is the missing piece, stated once, without
    // an apology and without claiming a service exists.
    readonly property string emptyStateMessage:
        "No notifications — Classic has no notification service connected yet"

    // Optional notification panel-model adapter. The ONLY source of the rows
    // this centre draws is
    // canopy_features.notifications.panel_model.NotificationPanelModel: it
    // decides the order, which rows are dismissed and how many are rendered.
    // Its contract is exactly the rendered view it returns:
    //   render(rows) -> { rows, status, status_line, degraded, truncated }
    //   dismiss(identity) -> bool
    // QML never filters, reorders or invents a row. A row the model does not
    // return is never drawn, whatever the host snapshot contained.
    property var panelModel: null

    // Rows exactly as the model rendered them, in the model's order. This is
    // the ListView model and the only row source in this file.
    property var panelRows: []
    // Host rows handed to the model on the last read. This is not a render
    // decision: it exists only to tell the two empty states apart.
    property int deliveredCount: 0
    property string panelStatusLine: ""

    // The badge count the centre displays is the model's rendered count, never
    // the length of the raw host list. The model renders the buffer, so this is
    // what is buffered and unread: a dismissed row is not counted, because the
    // model did not render it, and a row that arrived while the centre was
    // closed is counted, because the buffer kept it.
    readonly property int itemCount: panelRows.length
    // Dismissals are the model's, so the only count derivable here is what
    // the model withheld.
    readonly property int dismissedCount: Math.max(0, deliveredCount - itemCount)

    // The model's view decides the state; no local predicate does:
    //   rows rendered                     -> has-items
    //   nothing rendered, something delivered -> all-dismissed
    //   nothing delivered at all          -> empty
    readonly property string notificationState: {
        if (reason !== "ok")
            return "empty"
        if (itemCount > 0)
            return "has-items"
        if (deliveredCount > 0)
            return "all-dismissed"
        return "empty"
    }

    property string reason: "no-host-notification-source"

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
            allowed = boundedList(controller.allowedTopics())
        } catch (error) {
            return false
        }
        if (allowed === null || allowed.length !== contractTopics.length)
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
        // The producer identity is fixed and is the only gate field. The
        // application name rides in `app`, never in `source`, so a sender
        // cannot impersonate the trusted producer.
        if (record.source !== hostEventSource)
            return false
        var isNotification = typeof record.app !== "undefined"
        if (isNotification) {
            if (typeof record.app !== "string" || record.app.length > 64)
                return false
            if (typeof record.arrival !== "number"
                    || record.arrival < 0 || record.arrival > 4102444800)
                return false
            if (typeof record.topic !== "string" || record.topic.length > 64)
                return false
        } else {
            if (typeof record.topic !== "string"
                    || contractTopics.indexOf(record.topic) < 0)
                return false
        }
        if (typeof record.title !== "string" || record.title.length > 120
                || typeof record.body !== "string" || record.body.length > 280)
            return false
        // Refuse control characters before any text reaches a label.
        var text = record.id + record.title + record.body + record.topic
        if (isNotification)
            text += record.app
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

    // A bus row is projected into the same five keys a host row carries, plus
    // its sender and arrival, so the panel model renders both through one join.
    // The backend reports the receipt instant in epoch milliseconds and the
    // delegate draws epoch seconds: that conversion is the only arithmetic
    // here, and no message field is resolved beyond the bounded copy. The id
    // is the service-assigned notification id, which is the only stable name
    // the bus offers. A summary-less notification keeps its text visible by
    // promoting the body to the headline, so no accepted row is silently
    // dropped.
    function serviceRow(record) {
        return {
            id: String(record.id),
            title: record.summary !== "" ? record.summary : record.body,
            body: record.summary !== "" ? record.body : "",
            source: "service",
            topic: "",
            app: typeof record.appName === "string" && record.appName !== ""
                 ? record.appName : "Unnamed application",
            arrival: Math.floor(record.receivedAtMs / 1000)
        }
    }

    // Two empty states, two different sentences. Which one is shown is the
    // model's call: it renders no rows either way, and only the delivered
    // count separates "everything is dismissed" from "nothing was delivered".
    function emptyStateLine() {
        if (reason === "invalid-host-notification-source"
                || reason === "invalid-notification-service")
            return "No notifications — the notification service rejected its last report"
        if (reason === "invalid-notification-panel-model")
            return "No notifications — the notification panel model rejected its last view"
        if (reason === "dbus-session-missing")
            return "No notifications — no session bus is available to read"
        if (reason === "notify-filter-unavailable")
            return "No notifications — Classic cannot see notifications sent to another application"
        if (reason === "ok") {
            if (lastSource === "service")
                return "No notifications — the session bus reports none"
            return "No notifications — nothing is waiting"
        }
        return emptyStateMessage
    }

    // Spoken form of the empty state; it names the same one reason the
    // visible line names, never a second, different claim.
    function emptyStateDescription() {
        if (reason === "ok")
            return lastSource === "service"
                   ? "No session-bus notifications — nothing is shown"
                   : "Nothing is waiting — no notifications are buffered"
        if (reason === "no-host-notification-source")
            return "No host notification source — nothing is shown"
        return emptyMessage()
    }

    // One honest line per state. The count is the model's rendered count, so
    // the caption and the list can never disagree.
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

    // Spoken form of the dismissal: it names the row that went and what the
    // panel holds afterwards, so the announcement is a confirmation of the
    // dismissal rather than a second reading of the caption.
    // The remainder is the model's rendered count AFTER the re-render, so the
    // sentence cannot claim the panel is empty when a row is still drawn.
    function dismissAnnouncement(summary, remaining) {
        var named = (typeof summary === "string" && summary !== "")
                    ? summary : "notification"
        if (remaining <= 0)
            return "Dismissed " + named + " — no notifications left"
        if (remaining === 1)
            return "Dismissed " + named + " — 1 notification left"
        return "Dismissed " + named + " — " + remaining + " notifications left"
    }

    // The state line the panel is showing: the caption while rows are drawn, the
    // card sentence once everything is dismissed. It is the live node the Qt
    // < 6.8 fallback raises its Alert on, so it is also the node whose name that
    // path announces.
    function stateLine() {
        if (notificationState === "all-dismissed")
            return allDismissedLine
        if (notificationState === "has-items")
            return subheading
        return null
    }

    // One announcement per completed dismissal, through the guarded pair every
    // Classic status label uses. Qt 6.8+ carries the sentence above verbatim;
    // the fallback raises an Alert on the state line the panel has just landed
    // on. Empty text announces nothing, exactly as the bridge refuses it.
    function announceDismissal(summary, remaining) {
        var text = notificationCenter.dismissAnnouncement(summary, remaining)
        if (text === "")
            return false
        if (canopyStatusAnnouncer.nativeAnnounceAvailable) {
            Accessible.announce(text, Accessible.Assertive)
            return true
        }
        var carrier = notificationCenter.stateLine()
        if (!carrier)
            return false
        canopyStatusAnnouncer.announce(carrier, text)
        return true
    }

    // One announced node per notification row: the title and the body, each
    // stated once. The visible app label stays ignored so a screen reader does
    // not hear the same row as three separate stops, and the dismiss action
    // names the title it removes.
    function rowAccessibleName(row) {
        if (!row || typeof row.summary !== "string"
                || typeof row.body !== "string")
            return ""
        if (row.body === "")
            return row.summary
        return row.summary + " — " + row.body
    }

    // Qt hands a C++ QVariantList to QML as a sequence wrapper, not as a JS
    // Array: `Array.isArray()` is false for it even though it has a length and
    // indexed members. Every list this panel reads arrives that way - the
    // backend's `notifications`, a controller's `allowedTopics()`, the panel
    // model's `view.rows` - so the array test alone would refuse the shipped
    // sources and name a malformed input that was well formed. Accept either
    // shape and copy a sequence into a real array; anything without a bounded
    // integer length still returns null and fails closed.
    function boundedList(value) {
        if (value === null || typeof value !== "object")
            return null
        var length = value.length
        if (typeof length !== "number" || !isFinite(length) || length < 0
                || length !== Math.floor(length))
            return null
        if (Array.isArray(value))
            return value
        var rows = []
        for (var i = 0; i < length; ++i)
            rows.push(value[i])
        return rows
    }

    // The model's rendered view is accepted whole or rejected whole. A row the
    // model did not return is never added back, and a malformed row rejects
    // the view instead of being dropped here.
    function validPanelRow(row) {
        if (!row || typeof row !== "object")
            return false
        if (row.identity !== null && typeof row.identity !== "undefined"
                && (typeof row.identity !== "string"
                    || row.identity.length !== 64))
            return false
        if (typeof row.app !== "string" || typeof row.summary !== "string"
                || typeof row.body !== "string" || typeof row.topic !== "string"
                || typeof row.reason !== "string")
            return false
        if (typeof row.dismiss_available !== "boolean")
            return false
        // Arrival is optional (host-event rows predate it). When the model
        // supplies one it must be a non-negative epoch second.
        if (row.arrival !== null && typeof row.arrival !== "undefined"
                && (typeof row.arrival !== "number" || row.arrival < 0))
            return false
        var text = row.app + row.summary + row.body + row.topic
        for (var i = 0; i < text.length; ++i) {
            var code = text.charCodeAt(i)
            if (code < 32 || code === 127)
                return false
        }
        return true
    }

    function validPanelView(view) {
        if (!view || typeof view !== "object" || !Array.isArray(view.rows))
            return false
        if (view.rows.length > maxBufferedRows)
            return false
        for (var i = 0; i < view.rows.length; ++i) {
            if (!validPanelRow(view.rows[i]))
                return false
        }
        return true
    }

    // Fail closed: no source, no panel model, bad input or a bad view leaves
    // zero rows on screen and names the one reason once.
    function clearPanel() {
        panelRows = []
        deliveredCount = 0
        panelStatusLine = ""
        return false
    }

    // A connected trusted host is preferred. It reports its own contract, so
    // a host that cannot honour it is simply absent, never half-read.
    function readHostReading() {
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

    // With no host, the backend's own bounded list is the reading. Its
    // connected flag and reason are copied unchanged: the panel never guesses
    // a service name, asks who owns it, or reports a state the backend did not
    // report. A Qt that did not register the singleton has no source at all.
    function readServiceReading() {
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
        var host = readHostReading()
        return host !== null ? host : readServiceReading()
    }

    // One bounded read; never called on a timer. Whichever source is live, the
    // rows pass the same bounds check, the same record gate and the same panel
    // model render. Any malformed record rejects the whole snapshot instead of
    // showing a partial, plausible-looking list. Snapshot ingestion re-renders
    // the model, so a disconnected source leaves nothing stale on screen.
    function reload() {
        var reading = readLiveSource()
        lastSource = reading.source
        if (reading.source === "none") {
            reason = "no-host-notification-source"
            return clearPanel()
        }
        if (!panelModelPresent) {
            reason = "no-notification-panel-model"
            return clearPanel()
        }
        if (reading.state !== "ok") {
            reason = reading.state
            return clearPanel()
        }
        var supplied = boundedList(reading.supplied)
        if (supplied === null
                || (reading.source === "service" && supplied.length > maxServiceItems)
                || (reading.source === "host" && supplied.length > maxItems)) {
            reason = "invalid-host-notification-source"
            if (reading.source === "service")
                reason = "invalid-notification-service"
            return clearPanel()
        }
        var accepted = []
        var seenIds = Object.create(null)
        for (var i = 0; i < supplied.length; ++i) {
            var record = supplied[i]
            var wellFormed = reading.source === "service"
                             ? validServiceRecord(record)
                             : validRecord(record)
            if (!wellFormed || seenIds[record.id] === true) {
                reason = "invalid-host-notification-source"
                if (reading.source === "service")
                    reason = "invalid-notification-service"
                return clearPanel()
            }
            seenIds[record.id] = true
            if (reading.source === "service") {
                accepted.push(serviceRow(record))
                continue
            }
            var projected = {
                id: record.id,
                title: record.title,
                body: record.body,
                source: record.source,
                topic: record.topic
            }
            // A host-event record keeps its exact five-key shape. Copying the
            // sender and the arrival unconditionally would hand the arrival
            // gate `app: undefined` - an undefined value is still a key - and a
            // seven-key record whose `app` is not text refuses the WHOLE batch.
            // A notification record carries both, so it is projected with both.
            if (typeof record.app !== "undefined") {
                projected.app = record.app
                projected.arrival = record.arrival
            }
            accepted.push(projected)
        }
        var view = null
        try {
            view = panelModel.render(accepted)
        } catch (error) {
            view = null
        }
        // The shipped bridge is a C++ object, so the rows of its view arrive as
        // a Qt list - a sequence QML cannot index as an array. Normalise the
        // view's own row list once, here, before it is validated or bound: the
        // ListView model and the accepted view then hold the same JS array.
        if (view && typeof view === "object" && !Array.isArray(view.rows)) {
            var viewRows = boundedList(view.rows)
            if (viewRows !== null)
                view.rows = viewRows
        }
        if (!validPanelView(view)) {
            reason = "invalid-notification-panel-model"
            return clearPanel()
        }
        // The model's rows are bound as-is; the model's count is the count.
        panelRows = view.rows
        deliveredCount = accepted.length
        panelStatusLine = typeof view.status_line === "string"
                         ? view.status_line : ""
        reason = "ok"
        return true
    }

    // Arrival is not a display event. The shell calls this from the host's
    // arrival path, whether the centre is open or closed: the model admits what
    // the arrival gate accepted into its buffer, so a later open shows it. It
    // never sets `opened`, never claims focus, never draws -- `visible: opened`
    // is the only thing that puts a row on screen -- and it reads the source
    // once, through the same bounded read the open path uses. No timer, no
    // poll: this is called on an arrival, not per frame.
    function captureArrivals() {
        return reload()
    }

    // Dismissal is the model's decision. QML asks the model once and re-reads
    // it; it never removes a row from a list by itself. The row is read before
    // the re-render drops it, because the announcement names what went.
    function dismissNotification(identity) {
        if (!panelModelPresent || typeof identity !== "string")
            return false
        var summary = ""
        for (var i = 0; i < panelRows.length; ++i) {
            if (panelRows[i].identity === identity) {
                summary = panelRows[i].summary
                break
            }
        }
        var dismissed = false
        try {
            dismissed = panelModel.dismiss(identity) === true
        } catch (error) {
            return false
        }
        // A refusal is not a dismissal: nothing moved, so nothing is announced.
        if (!dismissed)
            return false
        notificationCenter.reload()
        notificationCenter.announceDismissal(summary, notificationCenter.itemCount)
        notificationCenter.focusAfterDismiss(dismissFocusIndex)
        return true
    }

    // Keyboard dismissal enters here: the delegate records its row index
    // immediately before asking for the model's decision, so focusAfterDismiss
    // can put focus on that row's replacement instead of losing it with the
    // removed delegate. The public dismissNotification(identity) signature and
    // the model contract are unchanged.
    function dismissRow(identity, rowIndex) {
        dismissFocusIndex = (typeof rowIndex === "number" && rowIndex >= 0)
                            ? Math.floor(rowIndex) : 0
        return notificationCenter.dismissNotification(identity)
    }

    function dismissAllNotifications() {
        if (!panelModelPresent)
            return false
        var removed = 0
        for (var i = 0; i < panelRows.length; ++i) {
            if (typeof panelRows[i].identity !== "string")
                continue
            try {
                if (panelModel.dismiss(panelRows[i].identity) === true)
                    ++removed
            } catch (error) {
                return false
            }
        }
        notificationCenter.reload()
        // The same announcement, naming the control's own outcome. Nothing was
        // dismissed when there was nothing to dismiss, and then nothing is said.
        if (removed > 0)
            notificationCenter.announceDismissal("all notifications",
                                                 notificationCenter.itemCount)
        return true
    }

    function emptyMessage() {
        if (reason === "no-host-notification-source")
            return noSourceDisclosure
        if (reason === "invalid-host-notification-source")
            return invalidSourceDisclosure
        if (reason === "no-notification-panel-model")
            return noPanelModelDisclosure
        if (reason === "invalid-notification-panel-model")
            return invalidPanelModelDisclosure
        if (reason === "invalid-notification-service")
            return "Unavailable — the notification service supplied malformed records"
        if (reason === "dbus-session-missing")
            return "Unavailable — no D-Bus session bus for notifications"
        if (reason === "notify-filter-unavailable")
            return "Unavailable — this Qt build cannot observe another application's notifications"
        // A degraded dismissal store is the model's own status line, shown
        // verbatim rather than paraphrased.
        if (reason === "ok" && panelStatusLine !== "")
            return panelStatusLine
        return ""
    }

    function openCenter() {
        if (opened)
            return
        notificationCenter.claimOverlayFocus()
        notificationCenter.reload()
    }
    function closeCenter() {
        return notificationCenter.closeTopmostOverlay()
    }
    // One close, one event. The reason names the trigger: "topmost" when
    // Escape reached this overlay, "peer" when an overlay opened above it.
    function dismissCenter(reason) {
        if (!opened)
            return
        if (reason === undefined)
            reason = "peer"
        opened = false
        overlayStackEvent("close", overlayId, reason)
        notificationCenter.releaseOverlayFocus()
    }
    function toggleCenter() {
        if (opened)
            closeCenter()
        else
            openCenter()
    }

    // ---- Explicit overlay focus stack ------------------------------------
    // Escape precedence, topmost first: menu, launcher, quick controls,
    // settings, notifications. One owner is held by one shared stack
    // object, so focus is decided by this state, never by z-order.
    readonly property string overlayId: "notifications"
    readonly property int escapePrecedence: 5
    property Item previousFocusItem: null
    // Row index for the keyboard dismissal currently re-rendering; set by
    // dismissRow() immediately before the model decision.
    property int dismissFocusIndex: 0
    // Optional host handoff: the dock tile focus falls back to when the centre
    // was not opened from a dock tile. The host knows the dock; when it injects
    // this, the handback never looks inside the dock for a tile.
    property Item dockFocusTarget: null
    property bool siblingWatchConnected: false

    // Observable handoff: "open"/"close"/"focus" plus overlay and target.
    signal overlayStackEvent(string action, string overlay, string target)

    // ---- Live update -----------------------------------------------------
    // The panel re-reads when the source it drew from announces a change; it
    // never polls, never re-reads per frame and never re-reads a closed panel.
    // Both live sources carry the same signal contract, so whichever one
    // `readLiveSource()` prefers is also the one watched here:
    //   * NotificationBackend.notifications (NOTIFY notificationsChanged),
    //     with stateChanged for the connection state it reports;
    //   * an injected host controller that emits notificationsChanged when its
    //     snapshot moves.
    // A `Connections` on a null target is inert, and `ignoreUnknownSignals`
    // covers a host object that carries no change signal at all, which is
    // exactly the compiled preview: its controller is a disconnected,
    // signal-less host source and its bus has no filter.
    //
    // MEASURED Qt 6 LIMITATION. Qt 6 removed
    // QDBusConnection::installEventFilter(), the only entry point Qt 5 offered
    // for observing another peer's method calls. NotificationBackend detects
    // that at compile time and, on a Qt 6 build, reports
    // `notify-filter-unavailable` before a row can be parsed - so on the
    // shipping toolchain the session-bus side of this block cannot fire, and
    // the panel shows that sentence rather than an empty panel that looks
    // healthy. The block stays because the signal is part of the backend's
    // declared property contract: a build whose platform provides the filter
    // delivers rows, and this is what puts them on screen. The host-controller
    // connection is exercised on Qt 6 by tests/test_c100_notification_live_update.py.
    Connections {
        target: notificationCenter.serviceSource
        ignoreUnknownSignals: true
        function onNotificationsChanged() {
            if (notificationCenter.opened)
                notificationCenter.reload()
        }
        function onStateChanged() {
            if (notificationCenter.opened)
                notificationCenter.reload()
        }
    }

    Connections {
        target: notificationCenter.controller
        ignoreUnknownSignals: true
        function onNotificationsChanged() {
            if (notificationCenter.opened)
                notificationCenter.reload()
        }
    }

    Theme { id: focusTheme }

    // One explicit stack object is shared by every Classic overlay. Any
    // overlay may be the first to open; the carrier is discovered by
    // objectName, never by z-order.
    QtObject {
        id: localOverlayFocusStack
        property string owner: ""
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

    function overlayItem(id) {
        if (id === "launcher")
            return findOverlayItem(overlayHost(), "canopyApplicationLauncher")
        if (id === "quick_controls")
            return findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
        if (id === "settings")
            return findOverlayItem(overlayHost(), "canopySettingsPanel")
        if (id === "notifications")
            return findOverlayItem(overlayHost(), "canopyNotificationCenterOverlay")
        return null
    }

    // True when the item is somewhere inside the dock, so the handback can
    // name that move "dock" rather than "opener". This asks the dock's own
    // parent chain; it never names a tile.
    function dockContains(item) {
        var dock = findOverlayItem(overlayHost(), "canopyDock")
        while (item && dock) {
            if (item === dock)
                return true
            item = item.parent
        }
        return false
    }

    // The first tile of the dock, decided by the dock's own content order.
    // The dock repeats its tiles from one delegate, so its first entry is the
    // first tile: this file names no tile type and compares no objectName to
    // find it. A host that injects dockFocusTarget supplies the tile directly
    // and the dock is never entered at all.
    function dockTile() {
        if (dockFocusTarget)
            return dockFocusTarget
        var dock = findOverlayItem(overlayHost(), "canopyDock")
        if (!dock)
            return null
        function firstRepeated(item) {
            if (!item)
                return null
            if (typeof item.itemAt === "function" && item.count > 0)
                return item.itemAt(0)
            var children = item.children || []
            for (var i = 0; i < children.length; ++i) {
                var found = firstRepeated(children[i])
                if (found)
                    return found
            }
            return null
        }
        return firstRepeated(dock)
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

    // Focus enters only through the first tab stop of an already-open panel.
    // `opened` is true before this runs and the root is `focus: opened`, so a
    // hidden panel can neither hold nor take focus: no closed surface grabs
    // it, and there is no Component.onCompleted or timer that could.
    function focusFirst() {
        if (!notificationCenter.opened)
            return false
        var targets = focusTargets()
        if (targets.length > 0)
            targets[0].forceActiveFocus()
        else
            notificationCenter.forceActiveFocus()
        return true
    }

    // Tab walks this panel's own stops in reading order — each notification
    // row, then its dismiss action — and wraps, like the other Classic
    // overlays. Wrapping is not a trap: Escape is handled by this same focus
    // scope, so the panel is always dismissable without a pointer.
    function focusCycle(step) {
        if (!notificationCenter.opened)
            return false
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

    // Keyboard dismissal removes the delegate that had focus when the model
    // re-renders. Move focus deliberately instead of letting it fall to
    // nowhere: the row that took the dismissed row's place (its next
    // neighbour), otherwise the new last row, otherwise the Close control.
    // The panel stays open; dismissing a row is not a close.
    function focusAfterDismiss(rowIndex) {
        if (!notificationCenter.opened)
            return false
        if (panelRows.length === 0) {
            closeButton.forceActiveFocus()
            return true
        }
        var target = Math.max(0, Math.min(rowIndex, panelRows.length - 1))
        // forceLayout creates the delegates the model reset just invalidated,
        // so itemAtIndex below names a real, focusable row.
        rows.forceLayout()
        var item = rows.itemAtIndex(target)
        if (item)
            item.forceActiveFocus()
        else
            closeButton.forceActiveFocus()
        return true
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
            stack.meta[overlayId] = { open: true }
            stack.owner = overlayId
        }
        closeUnownedOverlays()
        // Capture the opener before taking focus, so the handoff has a target.
        previousFocusItem = Window.window ? Window.window.activeFocusItem : null
        opened = true
        focusFirst()
        overlayStackEvent("open", overlayId, "")
        watchSiblingOverlays()
    }

    // A handback target must be a live, enabled, visible item outside this
    // panel. The opener may be a dock tile or the affordance that opened the
    // panel; either way it is a real focusable element the user can see, never
    // the window root and never the panel that is closing.
    function validHandbackTarget(item) {
        if (!item || item === notificationCenter || item.visible !== true
                || item.enabled !== true)
            return false
        // The window's content item is the root, not an element a keyboard
        // user can act from: handing focus to it looks like losing focus.
        if (Window.window && item === Window.window.contentItem)
            return false
        var node = item
        while (node) {
            if (node === notificationCenter)
                return false
            node = node.parent
        }
        return true
    }

    // Last resort: the first shell tab stop outside this panel (a menu bar
    // button, a dock tile, a window control). Returns null when the shell
    // exposes none, and the caller then moves no focus at all.
    function shellFocusFallback() {
        var host = overlayHost()
        if (!host)
            return null
        var targets = collectFocusTargets(host, [])
        for (var i = 0; i < targets.length; ++i) {
            if (validHandbackTarget(targets[i]))
                return targets[i]
        }
        return null
    }

    function releaseOverlayFocus() {
        var stack = overlayStack()
        if (stack) {
            delete stack.handlers[overlayId]
            delete stack.meta[overlayId]
            if (stack.owner === overlayId)
                stack.owner = ""
        }
        // Documented handback order, one observable event per step: the
        // overlay beneath, then the element that opened this panel — the dock
        // tile or the affordance, reported as "dock" or "opener" — then the
        // dock's first tile, then the first shell tab stop. Focus is never
        // handed to the window root and never left on this hidden overlay.
        var beneath = topmostOverlay()
        if (beneath !== "") {
            var item = overlayItem(beneath)
            if (item) {
                item.forceActiveFocus()
                overlayStackEvent("focus", overlayId, beneath)
                return
            }
        }
        // The opener the user came from: the dock tile when the dock opened
        // the panel, otherwise the affordance that did.
        if (previousFocusItem && validHandbackTarget(previousFocusItem)) {
            previousFocusItem.forceActiveFocus()
            overlayStackEvent("focus", overlayId,
                              dockContains(previousFocusItem) ? "dock"
                                                             : "opener")
            previousFocusItem = null
            return
        }
        previousFocusItem = null
        var dock = dockTile()
        if (dock) {
            dock.forceActiveFocus()
            overlayStackEvent("focus", overlayId, "dock")
            return
        }
        var shell = shellFocusFallback()
        if (shell) {
            shell.forceActiveFocus()
            overlayStackEvent("focus", overlayId, "shell")
            return
        }
        // Nothing outside this panel can take focus. Moving it to the window
        // root would strand a keyboard user, so leave the last decision to the
        // shell and report it honestly.
        overlayStackEvent("focus", overlayId, "none")
    }

    // The one answer to "which overlay is on top" is the owner the claim
    // wrote. The rank scan this replaces was a second authority: it could
    // agree with the owner only while exactly one overlay was open, and the
    // launcher and the notification centre additionally forced quick controls
    // to a literal rank 3 whenever it was visible, including a copy the host
    // never ranked. Reading the owner cannot disagree with itself.
    function topmostOverlay() {
        var stack = overlayStack()
        if (!stack || stack.owner === "")
            return ""
        var entry = stack.meta[stack.owner]
        return (entry && entry.open === true) ? stack.owner : ""
    }

    function closeTopmostOverlay() {
        if (closeShellMenus())
            return true
        var top = topmostOverlay()
        if (top === overlayId) {
            notificationCenter.dismissCenter("topmost")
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
            notificationCenter.dismissCenter("topmost")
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
            // One state sentence per state, drawn once. The two empty boxes
            // below own their own sentence and the disclosure owns the
            // unavailable status, so the caption speaks only for a filled list;
            // while it was also drawn for all-dismissed, the same sentence
            // appeared in the caption and again in the card.
            visible: notificationCenter.notificationState === "has-items"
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
                // The exact fail-closed reason, for assistive tech, without
                // repeating it as a second visible sentence.
                Accessible.description:
                    notificationCenter.emptyStateDescription()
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
                    id: allDismissedLine
                    objectName: "canopyNotificationAllDismissedLine"
                    width: parent.width
                    text: notificationCenter.stateText
                    color: "#546b80"
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                    Accessible.name: text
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
            // The model's rendered rows are the model's order. Nothing here
            // filters, reorders or adds a row.
            model: notificationCenter.panelRows
            ScrollBar.vertical: ScrollBar { }
            // The list is one announced grouping. Its name is the heading the
            // user reads, so the spoken name and the visible title cannot
            // drift into two different sentences.
            Accessible.role: Accessible.List
            Accessible.name: heading.text

            delegate: Rectangle {
                id: notificationRow
                objectName: "canopyNotificationRow"
                required property var modelData
                // The row's position, declared as a required property on
                // purpose: a delegate that declares ANY required property
                // stops receiving the implicit `index` context property, so
                // the dismiss handler below read an undefined index and threw
                // ReferenceError on every click - the control was focusable,
                // announced, and inert. Declaring it keeps dismissRow() able
                // to name the row it is about to remove.
                required property int index
                width: rows.width - 6
                height: 66
                radius: 12
                color: "#ffffff"
                border.width: 1
                border.color: "#d6e4ee"
                // Keyboard: the row itself is a tab stop, first in the
                // reading order of its own contents, so Tab lands on the row
                // before its dismiss action.
                activeFocusOnTab: true
                // One announced node per row: title and body, each stated
                // once. The three visible labels below stay ignored so the
                // same fields are not announced again as separate stops.
                // A focusable Rectangle has no implicit role, so the row names
                // its own: without this the one node a screen reader lands on
                // is announced as an untyped client.
                Accessible.role: Accessible.ListItem
                Accessible.name: notificationCenter.rowAccessibleName(modelData)
                // Tab is trapped inside this panel in both directions. Without
                // these two the forward walk wrapped but Shift+Tab from the
                // first row stepped out onto the menu bar behind the scrim.
                Keys.onTabPressed: function(event) {
                    notificationCenter.focusCycleNext()
                    event.accepted = true
                }
                Keys.onBacktabPressed: function(event) {
                    notificationCenter.focusCyclePrevious()
                    event.accepted = true
                }

                Column {
                    anchors.left: parent.left
                    anchors.leftMargin: 12
                    anchors.right: dismissButton.left
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 2
                    Label {
                        width: parent.width
                        // The sender and the arrival time share one line, using
                        // the same separator and time pattern as the top bar
                        // (Qt.formatTime(currentTime, "h:mm AP")).
                        text: notificationRow.modelData.app
                              + (notificationRow.modelData.arrival !== null
                                 && typeof notificationRow.modelData.arrival !== "undefined"
                                 ? " · " + Qt.formatTime(
                                       new Date(notificationRow.modelData.arrival * 1000),
                                       "h:mm AP")
                                 : "")
                        color: "#5687b3"
                        font.pixelSize: 10
                        elide: Text.ElideRight
                        Accessible.ignored: true
                    }
                    Label {
                        width: parent.width
                        text: notificationRow.modelData.summary
                        color: "#2b3e52"
                        font.pixelSize: 12
                        font.weight: Font.Medium
                        elide: Text.ElideRight
                        Accessible.ignored: true
                    }
                    Label {
                        width: parent.width
                        text: notificationRow.modelData.body
                        color: "#69798b"
                        font.pixelSize: 11
                        elide: Text.ElideRight
                        Accessible.ignored: true
                    }
                }
                Button {
                    id: dismissButton
                    objectName: "canopyNotificationDismissButton"
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Dismiss"
                    // The model decides whether a row can be dismissed at all.
                    visible: notificationRow.modelData.dismiss_available
                    // Second stop in the row's reading order, and it says
                    // which notification it removes rather than only
                    // "Dismiss".
                    activeFocusOnTab: true
                    // The dismissal is a real button, and its role is stated
                    // here instead of inferred from the QML base type, so the
                    // role cannot disappear with a restyle of the delegate.
                    Accessible.role: Accessible.Button
                    Accessible.name: "Dismiss "
                        + notificationRow.modelData.summary
                    onClicked: notificationCenter.dismissRow(
                        notificationRow.modelData.identity, index)
                    // Visible ring bound to activeFocus; the fill and the
                    // button's own geometry are unchanged.
                    Rectangle {
                        objectName: "canopyNotificationDismissFocusRing"
                        anchors.fill: parent
                        anchors.margins: -2
                        radius: 8
                        color: "transparent"
                        border.width: 2
                        border.color: focusTheme.accent
                        visible: dismissButton.activeFocus
                    }
                }

                // Visible row ring, bound to activeFocus. It is the last child
                // so it paints over the row's content, and it is an outline
                // (transparent fill) so geometry, spacing and fill stay.
                Rectangle {
                    objectName: "canopyNotificationRowFocusRing"
                    anchors.fill: parent
                    anchors.margins: -2
                    radius: notificationRow.radius + 2
                    color: "transparent"
                    border.width: 2
                    border.color: focusTheme.accent
                    visible: notificationRow.activeFocus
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
                // A dismissal is a keyboard action, not a pointer-only one.
                // Without this the button is filtered out of
                // collectFocusTargets(), and because Tab wraps inside the
                // panel's own cycle there is no other way to reach it.
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: "Dismiss all notifications"
                Accessible.description: enabled ? "Remove every notification in this list" : ""
                onClicked: notificationCenter.dismissAllNotifications()
                // The same visible focus ring the two neighbouring footer
                // buttons use, from the same tokens: no new colour, no new
                // geometry, no size change.
                background: Rectangle {
                    radius: 8
                    color: dismissAllButton.activeFocus ? focusTheme.tileHover
                                                        : focusTheme.tile
                    border.width: dismissAllButton.activeFocus ? 2 : 1
                    border.color: dismissAllButton.activeFocus ? focusTheme.accent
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
