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
    implicitWidth: 1280
    implicitHeight: 720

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
                Rectangle { anchors.fill: parent; color: "transparent"; border.width: 1 }
                Text {
                    anchors.centerIn: parent
                    text: modelData.label + (modernPresentationRoot.groupBadge(modelData.appId) ? " x" + modernPresentationRoot.groupBadge(modelData.appId) : "")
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
            Rectangle { anchors.fill: parent; color: "transparent"; border.width: 1 }
            Text { anchors.centerIn: parent; text: "+" + modernPresentationRoot.overflowCount() }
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
        Repeater {
            model: modernPresentationRoot.overflowEntries()
            delegate: Text {
                objectName: "canopyModernOverflowEntry_" + modelData.appId
                text: modelData.label
            }
        }
    }
}
