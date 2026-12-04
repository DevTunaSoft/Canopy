import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Classic settings panel. Fail closed by construction: no setting is guessed,
// no privileged host change is performed, no new event topic or daemon is
// created, and none of the approved artwork/geometry is modified. Availability
// and disclosure text come only from the trusted preferences store adapter
// (canopy_features/settings/preferences_store.py) or the registered host
// bridge. A save is immediate; a refused save reverts the control and shows the
// adapter's bounded reason. Rows without a durable contract stay disabled.
FocusScope {
    id: settingsPanel
    objectName: "canopySettingsPanel"

    property bool opened: false
    // Optional trusted host adapter exposing view(key) -> QVariantMap,
    // setPreference(key, value) -> bool and (optionally) lastError()/reload().
    // Absent by default: no fake settings.
    property var controller: null
    property string settingsApp: "Settings"
    property string selectionMessage: ""
    // Bumped after every read or save attempt. Every row binds through
    // viewFor(), which reads this property, so a rejected write re-evaluates
    // the row against the durable value instead of leaving a stale check mark.
    property int storeRevision: 0
    readonly property var keys: [
        "reduced_motion", "network", "audio", "power",
        "session", "shell_pack", "notifications", "theme"
    ]
    readonly property int rowCount: keys.length

    signal preferenceChanged(string key, string value)
    signal preferenceSaveFailed(string key, string value)
    signal settingsLaunchFailed(string key)

    // ND-041 state binding only. The compiled shell registers the same
    // read-only preference bridge as `canopySettingsPreferences` and injects it
    // as `controller`. Prefer an explicitly injected controller; fall back to
    // the registered context source only when it satisfies the trusted view
    // shape. No timer, file, socket, process or second preference store.
    function trustedController(candidate) {
        return candidate !== null
                && typeof candidate === "object"
                && typeof candidate.view === "function"
                && typeof candidate.setPreference === "function"
                ? candidate : null
    }

    function preferencesController() {
        var injected = trustedController(controller)
        if (injected)
            return injected
        if (typeof canopyPreferencesStore !== "undefined")
            return trustedController(canopyPreferencesStore)
        if (typeof canopySettingsPreferences !== "undefined")
            return trustedController(canopySettingsPreferences)
        return null
    }

    function bridgeReady() {
        return typeof canopySystemLaunchEnabled !== "undefined"
                && canopySystemLaunchEnabled === true
                && typeof canopySystemLauncher !== "undefined"
                && canopySystemLauncher !== null
                && typeof canopySystemLauncher.canLaunch === "function"
                && canopySystemLauncher.canLaunch(settingsApp)
    }

    function titleFor(key) {
        switch (key) {
        case "reduced_motion": return "Reduced motion"
        case "network": return "Network"
        case "audio": return "Sound"
        case "power": return "Power"
        case "session": return "Session"
        case "shell_pack": return "Shell pack"
        case "notifications": return "Notifications"
        case "theme": return "Appearance"
        default: return "Unknown"
        }
    }

    function allowedValues(key) {
        if (key === "reduced_motion")
            return ["unset", "full", "reduce"]
        if (key === "theme")
            return ["system", "light", "dark"]
        return []
    }

    // ---- Read-only host status -------------------------------------------
    // The compiled shell registers the bounded host-status probe as
    // `canopyHostStatus`. It answers one read-only view() per domain and is
    // shared with the quick-controls overlay. This panel reads it only to
    // describe the host: no row gains a control, and a view that offers one is
    // refused outright, so a read-only row can never become an action.
    property var hostStatus: null
    readonly property var statusDomains: [
        "network", "audio", "power", "session"
    ]
    readonly property string readonlyMarker: "Read-only"
    // Two different failures, two different sentences: nothing is registered
    // (absent) versus a registered probe that threw or answered out of bounds
    // (unreadable). Neither is ever dressed up as a state.
    readonly property string hostStatusAbsent:
        "Unavailable — no host status source is connected"
    readonly property string hostStatusUnreadable:
        "Unavailable — host status could not be read"

    readonly property string hostStateObserved: "observed"
    readonly property string hostStateAbsent: "absent"
    readonly property string hostStateUnreadable: "unreadable"
    readonly property string hostStateUnreported: "unreported"

    function isStatusDomain(key) {
        return statusDomains.indexOf(key) >= 0
    }

    function trustedHostStatus(candidate) {
        return candidate !== null
                && typeof candidate === "object"
                && typeof candidate.view === "function"
                ? candidate : null
    }

    function hostStatusAdapter() {
        var injected = trustedHostStatus(hostStatus)
        if (injected)
            return injected
        if (typeof canopyHostStatus !== "undefined")
            return trustedHostStatus(canopyHostStatus)
        return null
    }

    function hostStatusLabel(status) {
        switch (status) {
        case "connected": return "Connected"
        case "disconnected": return "Not connected"
        case "muted": return "Muted"
        case "unmuted": return "Sound on"
        case "charging": return "Charging"
        case "discharging": return "On battery"
        case "active": return "Active"
        case "locked": return "Locked"
        case "suspended": return "Suspended"
        default: return "Unknown — no host status"
        }
    }

    function knownStatus(domain, status) {
        if (typeof status !== "string")
            return false
        if (status === "unknown")
            return true
        if (hostStatusLabel(status) === "Unknown — no host status")
            return false
        switch (domain) {
        case "network":
            return status === "connected" || status === "disconnected"
        case "audio":
            return status === "muted" || status === "unmuted"
        case "power":
            return status === "charging" || status === "discharging"
        case "session":
            return status === "active" || status === "locked"
                    || status === "suspended"
        default:
            return false
        }
    }

    // Optional fields are accepted only inside the bound the compiled probe
    // and canopy_features/quick_controls/host_status_provider.py publish. A
    // value outside its own bound drops the whole view rather than rendering
    // text the host did not bound.
    function boundedDetail(kind, value) {
        if (kind === undefined || kind === null || kind === "")
            return value === undefined || value === null || value === ""
        if (kind === "interface")
            return typeof value === "string"
                    && /^[A-Za-z0-9_.:-]{1,15}$/.test(value)
        if (kind === "audio_card")
            return typeof value === "string"
                    && /^[\x20-\x7e]{1,64}$/.test(value)
        if (kind === "battery")
            return typeof value === "number" && value >= 0 && value <= 100
                    && Math.floor(value) === value
        if (kind === "desktop")
            return typeof value === "string"
                    && /^[A-Za-z0-9_.-]{1,32}$/.test(value)
        if (kind === "session_type")
            return typeof value === "string"
                    && /^[A-Za-z0-9_.:-]{1,16}$/.test(value)
        if (kind === "volume" || kind === "brightness")
            return typeof value === "number" && value >= 0 && value <= 100
                    && Math.floor(value) === value
        return false
    }

    function boundedDecision(decision) {
        return !!decision && typeof decision === "object"
                && typeof decision.allowed === "boolean"
                && typeof decision.reason === "string"
                && decision.reason.length <= 32
                && typeof decision.disclosure === "string"
                && decision.disclosure.length <= 128
    }

    // Reading is not changing. A host view is accepted only when its control
    // decision is present and explicitly denies every action; the settings
    // decision is shape-checked but never rendered, because this panel owns no
    // per-domain settings action either.
    function trustedHostView(key, adapter) {
        var supplied = null
        try {
            supplied = adapter.view(key)
        } catch (error) {
            return null
        }
        if (!supplied || typeof supplied !== "object"
                || supplied.domain !== key
                || !knownStatus(key, supplied.status)
                || typeof supplied.status_label !== "string"
                || supplied.status_label !== hostStatusLabel(supplied.status)
                || typeof supplied.source !== "string"
                || supplied.source.length > 64
                || !/^[a-z0-9_.:-]*$/.test(supplied.source)
                || typeof supplied.observed !== "boolean"
                || (supplied.availability !== "AVAILABLE"
                    && supplied.availability !== "UNAVAILABLE")
                || !boundedDecision(supplied.control)
                || supplied.control.allowed !== false
                || !boundedDecision(supplied.settings)
                || !boundedDetail(supplied.detail_kind, supplied.detail_value)
                || (supplied.detail !== undefined
                    && (typeof supplied.detail !== "string"
                        || supplied.detail.length > 32
                        || !/^[\x20-\x7e]*$/.test(supplied.detail))))
            return null
        return supplied
    }

    function hostReading(key) {
        var adapter = hostStatusAdapter()
        if (adapter === null)
            return { state: hostStateAbsent }
        var supplied = trustedHostView(key, adapter)
        if (supplied === null)
            return { state: hostStateUnreadable }
        if (supplied.observed !== true)
            return { state: hostStateUnreported }
        return { state: hostStateObserved, view: supplied }
    }

    function boundedPercent(value) {
        return typeof value === "number" && value >= 0 && value <= 100
                && Math.floor(value) === value
    }

    // The five kernel battery states get five distinct sentences. Charging
    // and discharging arrive as tokens; "Full" and "Not charging" arrive as
    // the bounded raw kernel detail, because neither is charging and neither
    // is on battery. Anything else keeps the honest "Battery present" plus the
    // percentage the probe actually read.
    function powerStatusLabel(view) {
        var detail = typeof view.detail === "string"
                ? view.detail.trim().toLowerCase() : ""
        if (detail === "full")
            return "Full"
        if (detail === "not charging")
            return "Not charging"
        if (view.status === "charging")
            return "Charging"
        if (view.status === "discharging")
            return "On battery"
        return "Battery present"
    }

    // The probe publishes volume as ``detail_kind``/``detail_value`` for the
    // audio domain exactly as it does for battery and interface. Quick
    // controls already reads it; this panel must quote the same detail or the
    // two rows disagree about one muted device ("Muted · Volume 42%" against
    // "Muted"). The value is bounded here, never rendered raw.
    function audioStatusLabel(view) {
        var volume = ""
        if (view.detail_kind === "volume" && boundedPercent(view.detail_value))
            volume = " · Volume " + view.detail_value + "%"
        if (view.status === "muted")
            return "Muted" + volume
        if (view.status === "unmuted")
            return "Sound on" + volume
        if (view.detail_kind === "audio_card"
                && typeof view.detail_value === "string")
            return "Sound card present · " + view.detail_value
        return "Sound card present"
    }

    function sessionStatusLabel(view) {
        var label = hostStatusLabel(view.status)
        if (view.detail_kind === "desktop"
                && typeof view.detail_value === "string")
            return label + " · " + view.detail_value
        if (view.detail_kind === "session_type"
                && typeof view.detail_value === "string")
            return label + " · " + view.detail_value
        return label
    }

    // The probe answered, but it observed nothing for this domain. Naming the
    // domain is the honest sentence: "could not be read" would blame the read,
    // and "not connected" would invent a state from an empty reading.
    function hostUnreportedSentence(key) {
        switch (key) {
        case "network":
            return "Unavailable — no network status was observed"
        case "audio":
            return "Unavailable — no sound device was observed"
        case "power":
            return "Unavailable — no battery was observed"
        case "session":
            return "Unavailable — no session status was observed"
        default:
            return hostStatusUnreadable
        }
    }

    // The row's status line is the observation, not the badge: a read-only row
    // already prints "Read-only" in its own badge, so repeating it here would
    // say it twice. Quick controls keeps the badge and the sentence apart and
    // this panel now quotes the same sentence verbatim.
    function hostStateSentence(key) {
        var reading = hostReading(key)
        if (reading.state === hostStateAbsent)
            return hostStatusAbsent
        if (reading.state === hostStateUnreadable)
            return hostStatusUnreadable
        if (reading.state !== hostStateObserved)
            return hostUnreportedSentence(key)
        var view = reading.view
        var state = ""
        if (key === "network") {
            state = hostStatusLabel(view.status)
            if (view.status === "connected"
                    && view.detail_kind === "interface")
                state += " · " + view.detail_value
        } else if (key === "audio") {
            state = audioStatusLabel(view)
        } else if (key === "power") {
            state = powerStatusLabel(view)
            if (boundedPercent(view.detail_value))
                state += " · " + view.detail_value + "%"
        } else if (key === "session") {
            state = sessionStatusLabel(view)
        }
        return state
    }

    // One bounded read-only pass per open, exactly like the quick-controls
    // overlay: no timer, no poll, no socket, no privileged call. refresh()
    // re-reads the declared kernel files and never changes host state.
    function refreshHostStatus() {
        var adapter = hostStatusAdapter()
        if (adapter && typeof adapter.refresh === "function") {
            try {
                adapter.refresh()
            } catch (error) {
                selectionMessage = hostStatusUnreadable
            }
        }
    }

    // Stable fallback used when no trusted model is registered. It describes
    // absence instead of inventing state or writing any durable value.
    function fallbackView(key) {
        var closed = "Unavailable — no persisted preference store"
        return {
            key: key,
            title: titleFor(key),
            value: "",
            available: false,
            disclosure: closed,
            source: "none"
        }
    }

    function viewFor(key) {
        // Deliberate dependency on storeRevision: after a save (or a refused
        // save) every row re-reads the adapter, so the check mark reflects the
        // durable value rather than the last click. refreshStore() bumps it
        // after refreshHostStatus(), so the four read-only rows re-read the
        // one bounded probe pass too.
        if (storeRevision < 0)
            return fallbackView(key)
        if (isStatusDomain(key))
            return hostStatusRow(key)
        return preferenceViewFor(key)
    }

    // A read-only row. The host's observation replaces the preferences
    // disclosure, and the row still carries no value and offers no control.
    // `readOnly` is this panel's own marker: the badge reads it, so a row that
    // shows a real host state can never be painted "Unavailable".
    function hostStatusRow(key) {
        var reading = hostReading(key)
        return {
            key: key,
            title: titleFor(key),
            value: "",
            available: false,
            disclosure: hostStateSentence(key),
            readOnly: reading.state === hostStateObserved,
            source: reading.state === hostStateObserved
                    ? "host-status" : "none"
        }
    }

    function rowBadgeFor(key) {
        return viewFor(key).readOnly === true ? readonlyMarker : "Unavailable"
    }

    function preferenceViewFor(key) {
        var adapter = preferencesController()
        if (adapter) {
            let supplied = null
            try {
                supplied = adapter.view(key)
            } catch (error) {
                supplied = null
            }
            if (supplied && typeof supplied === "object"
                    && supplied.key === key
                    && typeof supplied.title === "string"
                    && supplied.title.length <= 64
                    && typeof supplied.value === "string"
                    && supplied.value.length <= 16
                    && typeof supplied.available === "boolean"
                    && typeof supplied.disclosure === "string"
                    && supplied.disclosure.length <= 128
                    && typeof supplied.source === "string"
                    && supplied.source.length <= 64
                    && /^[\x20-\x7e]*$/.test(supplied.source)) {
                const allowed = allowedValues(key)
                // Unavailable rows must carry no value at all; a stored value
                // is accepted only for the one contract-backed key.
                const valueFits = allowed.length === 0
                        ? supplied.value === ""
                        : (supplied.available
                           && allowed.indexOf(supplied.value) >= 0)
                if (valueFits)
                    return supplied
            }
        }
        return fallbackView(key)
    }

    // Fixed, bounded text for a refused save. Adapter text is accepted only
    // when it is printable ASCII within the row's disclosure budget; anything
    // else falls back to a constant the panel owns.
    function failureReason(adapter) {
        var fallback = "Unavailable — could not save preference"
        if (!adapter || typeof adapter.lastError !== "function")
            return fallback
        var reason = ""
        try {
            reason = adapter.lastError()
        } catch (error) {
            return fallback
        }
        if (typeof reason !== "string" || reason.length === 0
                || reason.length > 96 || !/^[\x20-\x7e]+$/.test(reason))
            return fallback
        return reason
    }

    // Read the durable values whenever the panel opens. reload() re-reads the
    // JSON document; storeRevision forces every row binding to re-evaluate.
    function refreshStore() {
        var adapter = preferencesController()
        if (adapter && typeof adapter.reload === "function") {
            try {
                adapter.reload()
            } catch (error) {
                selectionMessage = "Unavailable — could not read preferences"
            }
        }
        storeRevision = storeRevision + 1
    }

    function canSet(key, value) {
        var allowed = allowedValues(key)
        var view = viewFor(key)
        return allowed.length > 0 && allowed.indexOf(value) >= 0
                && view.available === true
                && preferencesController() !== null
                && typeof preferencesController().setPreference === "function"
    }

    function setValue(key, value) {
        if (!canSet(key, value)) {
            selectionMessage = titleFor(key) + " — " + viewFor(key).disclosure
            return false
        }
        var accepted = false
        try {
            accepted = preferencesController().setPreference(key, value) === true
        } catch (error) {
            accepted = false
        }
        // Re-read before deciding: a true return that did not change the
        // durable value is not a save. Bumping the revision in both branches
        // makes a refused or unconfirmed write visibly revert the control.
        storeRevision = storeRevision + 1
        if (accepted && viewFor(key).value === value) {
            selectionMessage = "Saved " + titleFor(key).toLowerCase()
                    + "; approved preview visuals do not change"
            preferenceChanged(key, value)
            return true
        }
        selectionMessage = titleFor(key) + " — "
                + failureReason(preferencesController())
        preferenceSaveFailed(key, value)
        return false
    }

    function openSystemSettings() {
        if (!bridgeReady()) {
            selectionMessage = "System Settings — "
                    + "Unavailable — host control bridge disabled"
            settingsLaunchFailed("system_settings")
            return
        }
        // Existing opt-in host bridge only: no process API or shell command.
        if (canopySystemLauncher.launch(settingsApp))
            selectionMessage = "Opened system Settings through the host bridge"
        else {
            selectionMessage = "Settings bridge could not open system Settings"
            settingsLaunchFailed("system_settings")
        }
    }

    function openPanel() {
        if (opened)
            return
        selectionMessage = ""
        // Read first, then bump the revision: one bounded probe pass, no timer.
        refreshHostStatus()
        refreshStore()
        settingsPanel.claimOverlayFocus()
    }
    function closePanel() {
        return settingsPanel.closeTopmostOverlay()
    }
    // One close, one event. The reason names the trigger: "topmost" when
    // Escape reached this overlay, "peer" when an overlay opened above it.
    function dismissPanel(reason) {
        if (!opened)
            return
        if (reason === undefined)
            reason = "peer"
        opened = false
        selectionMessage = ""
        overlayStackEvent("close", overlayId, reason)
        settingsPanel.releaseOverlayFocus()
    }
    function togglePanel() {
        if (opened) closePanel()
        else openPanel()
    }

    // ---- One overlay order, one focus owner ------------------------------
    // Escape precedence, topmost first: menu, launcher, quick controls,
    // settings, notifications. The order is declared exactly once, in
    // main.cpp (classicOverlayOrder()); this file derives its rank from the
    // number the host injects as overlayPriority and never declares a z value
    // or a second rank of its own. 1000 is the fail-closed sentinel: an
    // overlay the host did not register in the order can never be topmost.
    readonly property string overlayId: "settings"
    property Item previousFocusItem: null
    property int overlayPriority: 1000
    readonly property int escapePrecedence: overlayPriority

    // Observable handoff: "open"/"close"/"focus" plus overlay and target.
    signal overlayStackEvent(string action, string overlay, string target)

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

    // True when item lives inside the dock, so the handoff can focus the tile
    // the user came from instead of an arbitrary one.
    function dockContains(item) {
        var dock = findOverlayItem(overlayHost(), "canopyDock")
        while (item && dock) {
            if (item === dock)
                return true
            item = item.parent
        }
        return false
    }

    // The dock tile that receives focus after an overlay closes. A tile is a
    // Button, so the handoff is visible as its focus ring, not only as a log
    // line. Returns null when the dock is absent (fail closed to the window).
    function dockTile() {
        var dock = findOverlayItem(overlayHost(), "canopyDock")
        if (!dock)
            return null
        function firstTile(item) {
            if (!item)
                return null
            if (item.objectName === "canopyDockTile")
                return item
            var children = item.children || []
            for (var i = 0; i < children.length; ++i) {
                var found = firstTile(children[i])
                if (found)
                    return found
            }
            return null
        }
        return firstTile(dock)
    }

    function closeUnownedOverlays() {
        // Registered panels close through the shared handlers; only the shell
        // menu popup does not register itself.
        closeShellMenus()
    }

    function collectFocusTargets(item, out) {
        if (!item)
            return out
        if (item !== settingsPanel && item.visible === true
                && item.enabled === true && item.activeFocusOnTab === true)
            out.push(item)
        var children = item.children || []
        for (var i = 0; i < children.length; ++i)
            collectFocusTargets(children[i], out)
        return out
    }

    function focusTargets() {
        return collectFocusTargets(settingsPanel, [])
    }

    // Focus enters only through the first tab stop of an already-open panel.
    // `opened` is true before this runs and the root is `focus: opened`, so a
    // hidden panel can neither hold nor take focus: no closed surface grabs
    // it, and there is no Component.onCompleted or timer that could.
    function focusFirst() {
        if (!settingsPanel.opened)
            return false
        var targets = focusTargets()
        if (targets.length > 0)
            targets[0].forceActiveFocus()
        else
            settingsPanel.forceActiveFocus()
        return true
    }

    // Tab walks this panel's own stops in reading order — each domain row, its
    // disclosure, then that row's control — and wraps, like the other Classic
    // overlays. Wrapping is not a trap: Escape is handled by this same focus
    // scope, so the panel is always dismissable without a pointer.
    function focusCycle(step) {
        if (!settingsPanel.opened)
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

    // ---- One announcement per row ----------------------------------------
    // A row is one announced node, not three: the domain, the badge and the
    // status sentence are composed here so a screen reader hears
    // "Network — Read-only — Connected · eth0" from the row itself instead of
    // having to visit the title, the badge and the disclosure separately.
    // The badge and the sentence are read from the row's own bounded view, so
    // this adds no second state source and no second preference store. The
    // ordering (title, badge, sentence) and the single em-dash separator are
    // the shape QuickControlsOverlay.qml also uses, so one row is announced
    // one way in both panels.
    function rowBadgeText(key) {
        var view = viewFor(key)
        // A read-only host-status row says so; a row the adapter may write is
        // reported as editable; everything else is the existing unavailable
        // state, unchanged. No new vocabulary beyond these three words.
        if (view.readOnly === true)
            return "Read-only"
        if (view.available === true)
            return "Editable"
        return "Unavailable"
    }

    function rowSentence(key) {
        var view = viewFor(key)
        return typeof view.disclosure === "string" ? view.disclosure : ""
    }

    function rowAccessibleName(key) {
        var parts = [titleFor(key), rowBadgeText(key)]
        var sentence = rowSentence(key)
        if (sentence.length > 0)
            parts.push(sentence)
        return parts.join(" — ")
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
                settingsPanel.dismissPanel()
            }
            stack.meta[overlayId] = { priority: escapePrecedence, open: true }
            stack.owner = overlayId
            stack.priority = escapePrecedence
        }
        closeUnownedOverlays()
        // Capture the opener before this panel takes focus: after
        // forceActiveFocus() the "previous" item would be this FocusScope.
        previousFocusItem = Window.window ? Window.window.activeFocusItem : null
        opened = true
        focusFirst()
        overlayStackEvent("open", overlayId, "")
    }

    // A handback target must be a live, enabled, visible item outside this
    // panel. The opener may be a dock tile or the affordance that opened the
    // panel; either way it is a real focusable element the user can see, never
    // the window root and never the panel that is closing.
    //
    // Same shape as QuickControlsOverlay.qml, deliberately: the two overlays
    // are separate QML focus scopes, so neither can call the other's JS
    // helpers without a shared singleton this panel does not own. The logic is
    // kept identical line for line so it can be lifted into one helper later
    // without changing behaviour.
    function validHandbackTarget(item) {
        if (!item || item === settingsPanel || item.visible !== true
                || item.enabled !== true)
            return false
        // The window's content item is the root, not an element a keyboard
        // user can act from: handing focus to it looks like losing focus.
        if (Window.window && item === Window.window.contentItem)
            return false
        var node = item
        while (node) {
            if (node === settingsPanel)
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
            if (stack.owner === overlayId) {
                stack.owner = ""
                stack.priority = 1000
            }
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
        if (validHandbackTarget(previousFocusItem)) {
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
        return best
    }

    function closeTopmostOverlay() {
        // A shell menu is the topmost popup: it consumes Escape first.
        if (closeShellMenus()) {
            overlayStackEvent("close", "menu", "")
            return true
        }
        var top = topmostOverlay()
        if (top === "") {
            // Nothing open: the first Escape returns focus to the dock, the
            // next one clears it. Escape never closes the window.
            var dock = dockTile()
            if (dock && Window.window
                    && Window.window.activeFocusItem !== dock) {
                dock.forceActiveFocus()
                overlayStackEvent("focus", overlayId, "dock")
                return true
            }
            if (dock && Window.window) {
                var shell = shellFocusFallback()
                if (shell) {
                    shell.forceActiveFocus()
                    overlayStackEvent("focus", overlayId, "shell")
                } else {
                    overlayStackEvent("focus", overlayId, "none")
                }
                return true
            }
            return false
        }
        if (top === overlayId) {
            settingsPanel.dismissPanel("topmost")
            return true
        }
        var stack = overlayStack()
        if (stack && typeof stack.handlers[top] === "function") {
            stack.handlers[top]()
            return true
        }
        // Last resort when the shared handler is missing: close this overlay
        // rather than strand the focus stack.
        if (settingsPanel.opened) {
            settingsPanel.dismissPanel("topmost")
            return true
        }
        return false
    }

    visible: opened
    focus: opened
    Keys.onEscapePressed: settingsPanel.closePanel()
    Keys.onTabPressed: function(event) {
        settingsPanel.focusCycleNext()
        event.accepted = true
    }
    Keys.onBacktabPressed: function(event) {
        settingsPanel.focusCyclePrevious()
        event.accepted = true
    }

    Rectangle {
        anchors.fill: parent
        color: "#690d1a2b"
        MouseArea {
            anchors.fill: parent
            onClicked: settingsPanel.closePanel()
        }
    }

    Rectangle {
        id: panel
        objectName: "canopySettingsPanelCard"
        anchors.centerIn: parent
        width: Math.min(parent.width - 42, 540)
        height: Math.min(parent.height - 50, 468)
        radius: 22
        color: "#f3f8fc"
        border.width: 1
        border.color: "#b7d0dce8"
        clip: true

        Label {
            id: heading
            anchors.top: parent.top
            anchors.topMargin: 14
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Settings"
            color: "#2b3e52"
            font.pixelSize: 19
            font.weight: Font.DemiBold
            Accessible.name: "Settings"
        }
        Label {
            id: subheading
            anchors.top: heading.bottom
            anchors.topMargin: 3
            anchors.horizontalCenter: parent.horizontalCenter
            width: panel.width - 36
            text: "Preferences are saved locally; unavailable settings stay disabled"
            color: "#69798b"
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }

        Flickable {
            id: rowsViewport
            anchors.top: subheading.bottom
            anchors.topMargin: 10
            anchors.left: panel.left
            anchors.right: panel.right
            anchors.bottom: message.top
            anchors.bottomMargin: 6
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            contentWidth: width
            contentHeight: rowsColumn.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            Column {
                id: rowsColumn
                width: rowsViewport.width
                spacing: 4

                Repeater {
                    model: settingsPanel.keys
                    delegate: Rectangle {
                        id: settingRow
                        required property string modelData
                        objectName: "canopySettingsRow"
                        width: rowsColumn.width
                        height: 40
                        radius: 12
                        color: "#ffffff"
                        border.width: 1
                        border.color: "#d5e1ec"
                        // Keyboard: the row itself is a tab stop, first in the
                        // reading order of its own contents, so Tab lands on the
                        // row before its disclosure and its control.
                        activeFocusOnTab: true
                        // One announced node per row: the domain, the badge and
                        // the status sentence, composed by the panel.
                        Accessible.name: settingsPanel.rowAccessibleName(modelData)

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 8
                            anchors.rightMargin: 8
                            anchors.topMargin: 4
                            anchors.bottomMargin: 4
                            spacing: 8

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Label {
                                    objectName: "canopySettingsTitle"
                                    Layout.fillWidth: true
                                    text: settingsPanel.viewFor(modelData).title
                                    color: "#273345"
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                    // The row already announces the domain in
                                    // its composed name.
                                    Accessible.ignored: true
                                }
                                Label {
                                    id: disclosureLabel
                                    objectName: "canopySettingsDisclosure"
                                    Layout.fillWidth: true
                                    text: settingsPanel.viewFor(modelData).disclosure
                                    color: "#69798b"
                                    font.pixelSize: 10
                                    elide: Text.ElideRight
                                    // The disclosure is the row's second tab
                                    // stop: the keyboard reaches the status
                                    // sentence before the row's control, and
                                    // its ring is bound to activeFocus.
                                    activeFocusOnTab: true
                                    Rectangle {
                                        objectName: "canopySettingsDisclosureFocusRing"
                                        anchors.fill: parent
                                        anchors.margins: -3
                                        radius: 4
                                        color: "transparent"
                                        border.width: 1
                                        border.color: focusTheme.accent
                                        visible: disclosureLabel.activeFocus
                                    }
                                    Accessible.name: text
                                }
                            }

                            Repeater {
                                id: optionButtons
                                model: settingsPanel.allowedValues(modelData)
                                delegate: Button {
                                    id: optionButton
                                    required property string modelData
                                    objectName: "canopySettingsOptionButton"
                                    Layout.preferredHeight: 24
                                    checkable: true
                                    text: {
                                        switch (modelData) {
                                        case "unset": return "Default"
                                        case "full": return "Full"
                                        case "reduce": return "Reduce"
                                        default: return modelData
                                        }
                                    }
                                    enabled: settingsPanel.canSet(settingRow.modelData,
                                                                  modelData)
                                    checked: enabled && settingsPanel.viewFor(
                                                   settingRow.modelData).value === modelData
                                    hoverEnabled: true
                                    activeFocusOnTab: true
                                    Accessible.name: text + " reduced motion"
                                    Accessible.description: disclosureLabel.text
                                    onClicked: settingsPanel.setValue(
                                                   settingRow.modelData, modelData)
                                    Keys.onTabPressed: function(event) {
                                        settingsPanel.focusCycleNext()
                                        event.accepted = true
                                    }
                                    Keys.onBacktabPressed: function(event) {
                                        settingsPanel.focusCyclePrevious()
                                        event.accepted = true
                                    }
                                    background: Rectangle {
                                        radius: 8
                                        color: optionButton.enabled
                                               && (optionButton.hovered
                                                   || optionButton.checked)
                                               ? "#d7e7f7" : "#eef2f8"
                                        border.width: optionButton.activeFocus ? 2 : 1
                                        border.color: optionButton.activeFocus
                                                      ? focusTheme.accent
                                                      : "#b7d0dce8"
                                    }
                                    contentItem: Label {
                                        text: optionButton.text
                                        color: optionButton.enabled
                                               ? "#273345" : "#69798b"
                                        font.pixelSize: 10
                                        verticalAlignment: Text.AlignVCenter
                                        horizontalAlignment: Text.AlignHCenter
                                    }
                                }
                            }

                            Button {
                                id: unavailableButton
                                objectName: "canopySettingsUnavailableButton"
                                visible: optionButtons.count === 0
                                Layout.preferredHeight: 24
                                text: settingsPanel.rowBadgeFor(modelData)
                                enabled: false
                                Accessible.name: settingsPanel.titleFor(modelData)
                                        + " "
                                        + settingsPanel.rowBadgeFor(modelData)
                                Accessible.description: disclosureLabel.text
                                background: Rectangle {
                                    radius: 8
                                    color: "#eef2f8"
                                    border.width: 1
                                    border.color: "#b7d0dce8"
                                }
                                contentItem: Label {
                                    text: unavailableButton.text
                                    color: "#69798b"
                                    font.pixelSize: 10
                                    verticalAlignment: Text.AlignVCenter
                                    horizontalAlignment: Text.AlignHCenter
                                }
                            }
                        }

                        // Visible focus ring, bound to activeFocus. It is the
                        // last child so it paints over the row's content, and
                        // it is an outline (margins -2, transparent fill) so
                        // the row's geometry, spacing and fill stay as they
                        // are. It declares no accessible name or role: the row
                        // itself is the one announced node.
                        Rectangle {
                            objectName: "canopySettingsRowFocusRing"
                            anchors.fill: parent
                            anchors.margins: -2
                            radius: settingRow.radius + 2
                            color: "transparent"
                            border.width: 2
                            border.color: focusTheme.accent
                            visible: settingRow.activeFocus
                        }
                    }
                }
            }
        }

        Label {
            id: message
            objectName: "canopySettingsMessage"
            anchors.left: panel.left
            anchors.right: panel.right
            anchors.bottom: systemButton.top
            anchors.bottomMargin: 4
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            text: settingsPanel.selectionMessage
            color: "#31475e"
            font.pixelSize: 10
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Accessible.name: text
            Accessible.role: Accessible.AlertMessage
            Accessible.ignored: message.text === ""
            // A11Y-ANNOUNCE-BEGIN
            property bool a11yAnnounceReady: false
            Component.onCompleted: a11yAnnounceReady = true
            onTextChanged: {
                if (text === "" || !a11yAnnounceReady)
                    return;
                if (canopyStatusAnnouncer.nativeAnnounceAvailable)
                    Accessible.announce(text, Accessible.Assertive);
                else
                    canopyStatusAnnouncer.announce(message, text);
            }
            // A11Y-ANNOUNCE-END
        }

        Button {
            id: systemButton
            objectName: "canopySettingsOpenSystem"
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 12
            Layout.preferredHeight: 26
            text: "Open system Settings"
            enabled: settingsPanel.bridgeReady()
            hoverEnabled: true
            activeFocusOnTab: true
            Accessible.name: text
            Accessible.description: enabled
                    ? "Opens the system Settings app through the host bridge"
                    : "Unavailable — host control bridge disabled"
            onClicked: settingsPanel.openSystemSettings()
            Keys.onTabPressed: function(event) {
                settingsPanel.focusCycleNext()
                event.accepted = true
            }
            Keys.onBacktabPressed: function(event) {
                settingsPanel.focusCyclePrevious()
                event.accepted = true
            }
            background: Rectangle {
                radius: 8
                color: systemButton.enabled
                       && (systemButton.hovered || systemButton.activeFocus)
                       ? "#d7e7f7" : "#eef2f8"
                border.width: systemButton.activeFocus ? 2 : 1
                border.color: systemButton.activeFocus ? focusTheme.accent
                                                       : "#b7d0dce8"
            }
            contentItem: Label {
                text: systemButton.text
                color: systemButton.enabled ? "#273345" : "#69798b"
                font.pixelSize: 11
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: Text.AlignHCenter
            }
        }
    }
}
