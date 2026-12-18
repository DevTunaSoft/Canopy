import QtQuick

// Canopy Modern (the "Redmond" presentation) taskbar wiring contract.
//
// The single host owns the compositor/session, window and workspace model,
// app catalogue and launch, notifications, status, settings and accessibility.
// This descriptor reuses those host facilities: hostWindows is populated by
// the host's own TasksModel adapter, and pin order is read from the existing
// host-side taskbar_customisation_persistence document. It starts no second
// compositor, task service, daemon, timer, poller or network task and owns no
// parallel durable pin store.
//
// This is the compiled-UI wiring contract for pin/unpin/reorder/grouping and
// bounded overflow. Visual acceptance stays owner-gated (#1380, AGENTS.md);
// these bindings are not a final visual claim.

Item {
    id: modernPresentationRoot
    objectName: "canopyModernTaskbarDescriptor"
    // Declarative accessibility metadata only. This is a STATIC source
    // contract: no AT-SPI tree, screen-reader announcement or visual result
    // is claimed by these bindings.
    Accessible.role: Accessible.Grouping
    Accessible.name: "Canopy Modern taskbar"
    Accessible.description: "Redmond presentation of the shared taskbar; each interactive delegate declares its own role and name."
    implicitWidth: 1280
    implicitHeight: 720

    // Compiled host bridge. The spike registers its C++ TaskbarModel as
    // canopyModernTaskbar before loading this component. Pull the shared host
    // inputs and the three watched setting descriptors in once; this is a
    // read of the single host seam, never a second store and never a new
    // runtime hook. The declaration tokens above remain the source contract.
    Component.onCompleted: {
        if (typeof canopyModernTaskbar !== "undefined" && canopyModernTaskbar !== null) {
            if (canopyModernTaskbar.hostWindows.length > 0)
                hostWindows = canopyModernTaskbar.hostWindows
            if (canopyModernTaskbar.pinnedApps.length > 0)
                pinnedApps = canopyModernTaskbar.pinnedApps
            setDensity(canopyModernTaskbar.density)
            setPosition(canopyModernTaskbar.position)
            setAppearance(canopyModernTaskbar.appearance)
            notificationBadges = canopyModernTaskbar.badgeDocument
        }
    }

    // Contract bounds. Capacity is a visibility bound, not measured geometry;
    // pinned entries past it are disclosed through overflow, never dropped.
    readonly property int maxPins: 64
    readonly property int visibleCapacity: 12
    readonly property int groupBadgeThreshold: 2

    // Host-owned inputs. The host sets hostWindows from its shared window
    // model; this file neither queries nor duplicates that model.
    property var hostWindows: []
    property var pinnedApps: []
    property bool overflowOpen: false
    property string activationRequest: ""

    // The host's watched unread-badge document: one `status` plus `counts`
    // keyed by application id, exactly what canopyNotificationBadges carries in
    // the Classic shell and canopy_features.notifications.badge_model produces.
    // This pack keeps no second count and joins no notification rows.
    property var notificationBadges: null
    property int notificationUnreadTotal: 0
    onNotificationBadgesChanged: {
        const total = notificationUnread()
        // A malformed document returns the previous total, so assigning it
        // changes nothing; a valid one replaces it.
        if (total !== notificationUnreadTotal) notificationUnreadTotal = total
    }

    // Project the watched document onto one unread total, fail-closed.
    // `absent` and `stale` mean the document says nothing about the current
    // rows, so they read as zero with their reason already in the document. A
    // malformed document - wrong shape, bad status, non-integer or negative
    // count, invalid app id - is NOT zero: it keeps the last valid total, so a
    // corrupt payload can never clear a badge. Counts above 99 still total
    // exactly; only the drawn label clamps.
    function notificationUnread() {
        const document = notificationBadges
        if (document === null || document === undefined) return 0
        if (typeof document !== "object" || Array.isArray(document)) return notificationUnreadTotal
        if (document.status === "absent" || document.status === "stale") return 0
        if (document.status !== "ok") return notificationUnreadTotal
        const counts = document.counts
        if (counts === null || typeof counts !== "object" || Array.isArray(counts)) return notificationUnreadTotal
        let total = 0
        for (const appId of Object.keys(counts)) {
            if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(appId)) return notificationUnreadTotal
            const count = counts[appId]
            if (typeof count !== "number" || !isFinite(count) || count !== Math.floor(count) || count < 0)
                return notificationUnreadTotal
            total += count
        }
        return total
    }

    // User-configurable, bounded settings. These are host-side persistence
    // descriptors: no approved control mapping or visual result is claimed.
    property string density: "comfortable"
    property string position: "bottom"
    property string appearance: "system"
    readonly property var densityValues: ["compact", "comfortable", "roomy"]
    readonly property var positionValues: ["bottom", "top", "left", "right"]
    readonly property var appearanceValues: ["system", "light", "dark"]

    // Tile geometry derives from density; no size or spacing is fixed here.
    readonly property int tileSpacing: density === "compact" ? 2 : density === "roomy" ? 6 : 4
    readonly property int tileWidth: density === "compact" ? 40 : density === "roomy" ? 56 : 48
    readonly property int tileHeight: density === "compact" ? 32 : density === "roomy" ? 48 : 40

    // One grouped entry per app id: running windows of the same app collapse
    // into a single entry, and a pinned app with no window still gets an entry.
    function taskbarEntries() {
        let entries = []
        let byApp = {}
        for (const win of hostWindows) {
            const appId = win.appId
            if (!byApp[appId])
                byApp[appId] = { appId: appId, label: win.label || appId, running: 0, pinned: false }
            byApp[appId].running += 1
        }
        for (const appId of pinnedApps) {
            if (!byApp[appId])
                byApp[appId] = { appId: appId, label: appId, running: 0, pinned: true }
            else
                byApp[appId].pinned = true
        }
        for (const appId of pinnedApps)
            entries.push(byApp[appId])
        for (const appId in byApp)
            if (pinnedApps.indexOf(appId) < 0)
                entries.push(byApp[appId])
        return entries
    }

    // Pin once, in order, bounded to maxPins. A duplicate or a full bar is a
    // no-op; the durable write is the host's document, not a pack-owned store.
    function pin(appId) {
        if (!appId) return false
        if (pinnedApps.indexOf(appId) >= 0) return false
        if (pinnedApps.length >= maxPins) return false
        let next = pinnedApps.slice()
        next.push(appId)
        pinnedApps = next
        return true
    }

    // Unpin removes one ordered entry; any running window of that app stays
    // in the model through taskbarEntries().
    function unpin(appId) {
        const at = pinnedApps.indexOf(appId)
        if (at < 0) return false
        let next = pinnedApps.slice()
        next.splice(at, 1)
        pinnedApps = next
        return true
    }

    // Reorder within the pinned list; preserves the exact multiset of ids.
    function reorder(from, to) {
        if (from < 0 || to < 0) return false
        if (from >= pinnedApps.length || to >= pinnedApps.length) return false
        let next = pinnedApps.slice()
        const moved = next.splice(from, 1)[0]
        next.splice(to, 0, moved)
        pinnedApps = next
        return true
    }

    // Overflow: the visible slice is capacity-bound; the remainder is reachable
    // through the disclosure control below, never clipped or discarded.
    function visibleEntries() { return taskbarEntries().slice(0, visibleCapacity) }
    function hiddenEntries() { return taskbarEntries().slice(visibleCapacity) }
    function overflowNeeded() { return taskbarEntries().length > visibleCapacity }
    function overflowCount() { return Math.max(0, taskbarEntries().length - visibleCapacity) }
    function overflowEntries() { return overflowOpen ? hiddenEntries() : [] }
    function groupBadge(appId) {
        for (const entry of taskbarEntries())
            if (entry.appId === appId)
                return entry.running >= groupBadgeThreshold ? entry.running : 0
        return 0
    }

    // Activation stays host-owned: the descriptor records a request only.
    function activate(appId) { if (appId) activationRequest = appId }

    // Bounded setters: an unsupported value is a no-op, never a new state.
    function setDensity(value) {
        if (densityValues.indexOf(value) < 0) return false
        density = value
        return true
    }
    function setPosition(value) {
        if (positionValues.indexOf(value) < 0) return false
        position = value
        return true
    }
    function setAppearance(value) {
        if (appearanceValues.indexOf(value) < 0) return false
        appearance = value
        return true
    }
    function restoreDefaults() {
        density = "comfortable"
        position = "bottom"
        appearance = "system"
        return true
    }

    // Keyboard controls are descriptor requests only; the host persists them
    // through its taskbar_customisation_persistence document.
    Keys.onPressed: function(event) {
        if (event.modifiers & Qt.ControlModifier) {
            if (event.key === Qt.Key_1) event.accepted = setDensity("compact")
            else if (event.key === Qt.Key_2) event.accepted = setDensity("comfortable")
            else if (event.key === Qt.Key_3) event.accepted = setDensity("roomy")
            else if (event.key === Qt.Key_ArrowDown) event.accepted = setPosition("bottom")
            else if (event.key === Qt.Key_ArrowUp) event.accepted = setPosition("top")
            else if (event.key === Qt.Key_ArrowLeft) event.accepted = setPosition("left")
            else if (event.key === Qt.Key_ArrowRight) event.accepted = setPosition("right")
            else if (event.key === Qt.Key_L) event.accepted = setAppearance("light")
            else if (event.key === Qt.Key_D) event.accepted = setAppearance("dark")
            else if (event.key === Qt.Key_S) event.accepted = setAppearance("system")
            else if (event.key === Qt.Key_0) { restoreDefaults(); event.accepted = true }
        }
    }

    Row {
        id: taskbarRow
        spacing: modernPresentationRoot.tileSpacing
        Repeater {
            model: modernPresentationRoot.visibleEntries()
            delegate: Item {
                objectName: "canopyModernTaskTile_" + modelData.appId
                width: modernPresentationRoot.tileWidth
                height: modernPresentationRoot.tileHeight

                // The control the user operates carries the semantics. Name
                // and description are bound to the same model value the
                // visible label uses, so the announced name cannot drift
                // from what is drawn. The press action and the Return/Space
                // handlers make the tile operable without a pointer.
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: modelData.label
                Accessible.description: modernPresentationRoot.groupBadge(modelData.appId) > 0 ? "Running application with " + modernPresentationRoot.groupBadge(modelData.appId) + " windows. Press to activate." : "Pinned application. Press to activate."
                Accessible.focusable: true
                Accessible.onPressAction: modernPresentationRoot.activate(modelData.appId)
                Keys.onReturnPressed: modernPresentationRoot.activate(modelData.appId)
                Keys.onSpacePressed: modernPresentationRoot.activate(modelData.appId)

                Rectangle { anchors.fill: parent; color: "transparent"; border.width: 1; Accessible.ignored: true }
                Text {
                    anchors.centerIn: parent
                    text: modelData.label + (modernPresentationRoot.groupBadge(modelData.appId) ? " x" + modernPresentationRoot.groupBadge(modelData.appId) : "")
                    Accessible.ignored: true
                }
                MouseArea {
                    anchors.fill: parent
                    onClicked: modernPresentationRoot.activate(modelData.appId)
                }
            }
        }
        Item {
            objectName: "canopyModernTaskbarOverflow"
            visible: modernPresentationRoot.overflowNeeded()
            width: modernPresentationRoot.tileWidth
            height: modernPresentationRoot.tileHeight

            // Disclosure control: its name states both the action and the
            // number of hidden entries, and tracks the open state.
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: modernPresentationRoot.overflowOpen ? "Close taskbar overflow menu" : "Open taskbar overflow menu, " + modernPresentationRoot.overflowCount() + " hidden items"
            Accessible.description: "Discloses taskbar entries beyond the visible capacity without clipping or discarding them."
            Accessible.focusable: true
            Accessible.onPressAction: modernPresentationRoot.overflowOpen = !modernPresentationRoot.overflowOpen
            Keys.onReturnPressed: modernPresentationRoot.overflowOpen = !modernPresentationRoot.overflowOpen
            Keys.onSpacePressed: modernPresentationRoot.overflowOpen = !modernPresentationRoot.overflowOpen

            Rectangle { anchors.fill: parent; color: "transparent"; border.width: 1; Accessible.ignored: true }
            Text { anchors.centerIn: parent; text: "+" + modernPresentationRoot.overflowCount(); Accessible.ignored: true }
            MouseArea {
                anchors.fill: parent
                onClicked: modernPresentationRoot.overflowOpen = !modernPresentationRoot.overflowOpen
            }
        }
    }

    Column {
        id: overflowPanel
        objectName: "canopyModernTaskbarOverflowPanel"
        visible: modernPresentationRoot.overflowOpen
        Accessible.role: Accessible.PopupMenu
        Accessible.name: "Taskbar overflow menu"
        Accessible.description: "Lists taskbar entries beyond the visible capacity; each item is a named button."
        Repeater {
            model: modernPresentationRoot.overflowEntries()
            delegate: Text {
                objectName: "canopyModernOverflowEntry_" + modelData.appId
                text: modelData.label

                // Each overflow entry is a real control: named from the same
                // label it draws, tabbable, and activatable by pointer, press
                // action or Return/Space. Activating also closes the menu.
                activeFocusOnTab: true
                Accessible.role: Accessible.MenuItem
                Accessible.name: modelData.label
                Accessible.description: "Overflow menu entry. Press to activate " + modelData.label + " and close this menu."
                Accessible.focusable: true
                Accessible.onPressAction: {
                    modernPresentationRoot.activate(modelData.appId)
                    modernPresentationRoot.overflowOpen = false
                }
                Keys.onReturnPressed: {
                    modernPresentationRoot.activate(modelData.appId)
                    modernPresentationRoot.overflowOpen = false
                }
                Keys.onSpacePressed: {
                    modernPresentationRoot.activate(modelData.appId)
                    modernPresentationRoot.overflowOpen = false
                }
                MouseArea {
                    anchors.fill: parent
                    onClicked: {
                        modernPresentationRoot.activate(modelData.appId)
                        modernPresentationRoot.overflowOpen = false
                    }
                }
            }
        }
    }

    // Unread notification badge. One host-fed total, no second count and no
    // notification rows: the affordance announces what the host's watched
    // document already says. It is deliberately NOT a tab stop and has no
    // input handler - a passive announcement must never take focus from the
    // task tile or the disclosure control it sits beside. Unread is a count,
    // not a colour-only cue: the label spells it out for a screen reader.
    Rectangle {
        id: notificationBadge
        objectName: "canopyModernNotificationBadge"
        visible: modernPresentationRoot.notificationUnreadTotal > 0
        width: badgeLabel.implicitWidth + 10
        height: 16
        radius: height / 2
        color: "#c8323c"
        border.color: "#fff6f6"
        border.width: 1
        activeFocusOnTab: false
        Accessible.role: Accessible.Notification
        Accessible.name: "Notifications: " + modernPresentationRoot.notificationUnread() + " unread"
        Accessible.description: modernPresentationRoot.notificationUnread() > 99
                              ? "More than 99 unread notifications" : "Unread notification count"
        Text {
            id: badgeLabel
            anchors.centerIn: parent
            text: modernPresentationRoot.notificationUnread() > 99 ? "99+" : String(modernPresentationRoot.notificationUnread())
            Accessible.ignored: true
        }
    }
}
