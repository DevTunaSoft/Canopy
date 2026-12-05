import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Classic quick controls. Fail closed by construction: no status is guessed,
// no hardware is probed, no service/socket/process is created, and no
// privileged host change is performed. Status and grants come only from a
// trusted host adapter; missing adapters leave every control visibly
// unavailable. The only action Classic can actually take today is opening the
// existing system Settings app through the host-owned GIO launch bridge.
FocusScope {
    id: quickControls
    objectName: "canopyQuickControlsOverlay"

    property bool opened: false
    // Optional trusted host adapter exposing view(domain) -> QVariantMap.
    // The Python contract lives in canopy_features/system/quick_controls_state.py.
    property var controller: null
    // Optional read-only host-state controller from
    // canopy_features/quick_controls/host_state.py. It uses the same view()
    // contract and adds bounded detail_kind/detail_value fields for real
    // volume and brightness observations. Absent by default: fail closed.
    property var hostState: null
    // Optional read-only host status probe, the compiled mirror of
    // canopy_features/quick_controls/host_status_provider.py. It uses the same
    // view() contract and adds bounded detail kinds for the interface, audio
    // card, battery percentage and session desktop. Absent by default: fail
    // closed. Reading it never enables a control and never writes to the host.
    property var hostStatus: null
    // Optional trusted host adapter exposing request(domain, action) -> bool.
    // Absent by default: direct controls must not pretend to work.
    property var actionBridge: null
    property string settingsApp: "Settings"
    property string selectionMessage: ""
    readonly property var domains: ["network", "audio", "power", "session"]
    readonly property int domainCount: domains.length

    // ---- Explicit control state -----------------------------------------
    // Every row resolves to exactly one of three states. They are not
    // cosmetic: AVAILABLE requires a host grant *and* a host observation,
    // PENDING means a status interface is registered but has not answered yet
    // (so the control cannot be judged), and UNAVAILABLE keeps the bounded
    // reason the host model supplied. A missing backend never becomes
    // AVAILABLE and never enables a button.
    readonly property string stateAvailable: "available"
    readonly property string statePending: "pending"
    readonly property string stateUnavailable: "unavailable"

    // Total reason -> state table. It mirrors the reason codes of
    // canopy_features/system/quick_controls_state.py; an unlisted reason
    // degrades to UNAVAILABLE, never to AVAILABLE.
    readonly property var stateByReason: ({
        "ok": "available",
        "no-host-observation": "unavailable",
        "no-host-interface": "unavailable",
        "capability-absent": "unavailable",
        "capability-denied": "unavailable",
        "no-capability-probe": "unavailable",
        "no-bounded-change": "unavailable",
        "bridge-disabled": "unavailable",
        "privileged-host-change": "unavailable",
        "invalid-domain": "unavailable",
        "invalid-action": "unavailable",
        "invalid-grant": "unavailable"
    })

    // Pure mapping: (observed status, bounded control reason, observation
    // interface registered) -> control state. No host, no guess.
    function controlState(observed, reason, hasAdapter) {
        if (reason === "ok")
            return observed === true ? stateAvailable : statePending
        if (hasAdapter && observed !== true && reason === "no-host-observation")
            return statePending
        var mapped = stateByReason[reason]
        return mapped === undefined ? stateUnavailable : mapped
    }

    function stateLabel(state) {
        switch (state) {
        case stateAvailable: return "AVAILABLE"
        case statePending: return "PENDING"
        case stateUnavailable: return "UNAVAILABLE"
        default: return "UNAVAILABLE"
        }
    }

    function stateColor(state) {
        switch (state) {
        case stateAvailable: return "#2f6b47"
        case statePending: return "#8a5a00"
        default: return "#8a3b3b"
        }
    }

    function stateFor(domain) {
        var view = viewFor(domain)
        return controlState(view.observed === true,
                            view.control ? view.control.reason : "",
                            adapterPresentFor(domain))
    }

    // Total power row. The model exposes `power_state` (its total eight-state
    // vocabulary) and the already-formatted `power_row`; the row text is the
    // primary text and this mapping only chooses a bounded glyph for it. No
    // percentage is built here: a state the model marks unobserved renders the
    // model's presence/absence text and never a synthetic 0%.
    function powerIconFor(state) {
        switch (state) {
        case "charging": return "↑"
        case "discharging": return "↓"
        case "full": return "■"
        case "not-charging": return "‖"
        case "unknown": return "?"
        case "unrecognised": return "!"
        case "absent": return "—"
        case "unreadable": return "…"
        default: return "?"
        }
    }

    // The model's row is shown only when it is bounded printable text; the
    // middle dot is the model's own separator. Anything else falls back to
    // the previous token/label sentence below.
    function boundedPowerText(value) {
        return typeof value === "string"
                && value.length > 0 && value.length <= 96
                && /^[\x20-\x7e·]+$/.test(value)
                ? value : ""
    }

    function powerSentence(view) {
        var state = typeof view.power_state === "string" ? view.power_state : ""
        var row = boundedPowerText(view.power_row)
        // A missing battery is its own row, not a zero percentage and not the
        // generic unavailable disclosure. It is shown even though the model
        // correctly reports observed=false for it.
        if (state === "absent")
            return powerIconFor("absent") + " "
                    + (row !== "" ? row : "No battery present")
        // Every other state must be an observation. An unobserved state keeps
        // the previous disclosure sentence, so no percentage is ever invented.
        if (view.observed !== true)
            return ""
        if (row === "" && state === "unrecognised") {
            var raw = boundedPowerText(view.power_raw_status)
            if (raw !== "")
                row = "Unknown battery status \"" + raw + "\""
        }
        if (row === "")
            return ""
        return powerIconFor(state) + " " + row
    }

    // The row sentence and the badge are two outputs of one control state.
    // UNAVAILABLE keeps the bounded host disclosure for the reason, PENDING
    // says the host has not answered yet, and AVAILABLE reports the bounded
    // observation. Nothing here reads a second model, so a row can never say
    // "unknown" while its badge says UNAVAILABLE.
    function sentenceFor(state, domain) {
        var view = viewFor(domain)
        if (domain === "power") {
            // The total power row wins over the legacy token sentence,
            // including the absent case which is unobserved by definition.
            var power = powerSentence(view)
            if (power !== "")
                return power
        }
        if (state === stateUnavailable) {
            // A trusted observation is still shown when the row's control is
            // denied: the badge names what the control may do, and the
            // disclosure line below names the exact bounded reason. With no
            // observation the sentence stays that disclosure, never a guess.
            if (view.observed === true)
                return observedSentence(domain, view)
            return disclosureFor(domain)
        }
        if (state === statePending)
            return "Pending — waiting for the host to report a status"
        return observedSentence(domain, view)
    }

    // Bounded observation sentence. Only fixed labels and enumerated detail
    // kinds contribute; a detail value outside its own bound is dropped
    // instead of being rendered.
    function observedSentence(domain, view) {
        var label = labelForStatus(view.status)
        if (typeof label !== "string" || label.length > 64)
            label = "Unknown — no host status"
        var kind = view.detail_kind
        var value = view.detail_value
        if (kind === "audio_card" && typeof value === "string"
                && /^[\x20-\x7e]{1,64}$/.test(value))
            return "Sound card present · " + value
        if (kind === "battery" && typeof value === "number"
                && value >= 0 && value <= 100 && Math.floor(value) === value) {
            if (view.status === "unknown")
                return "Battery present · " + value + "%"
            return label + " · " + value + "%"
        }
        if ((kind === "volume" || kind === "brightness")
                && typeof value === "number" && value >= 0 && value <= 100
                && Math.floor(value) === value) {
            const prefix = kind === "volume" ? " · Volume " : " · Brightness "
            return label + prefix + value + "%"
        }
        if (kind === "interface" && typeof value === "string"
                && /^[A-Za-z0-9_.:-]{1,15}$/.test(value))
            return label + " · " + value
        if (kind === "desktop" && typeof value === "string"
                && /^[A-Za-z0-9_.-]{1,32}$/.test(value))
            return label + " · " + value
        if (kind === "session_type" && typeof value === "string"
                && /^[A-Za-z0-9_.:-]{1,16}$/.test(value))
            return label + " · " + value
        return label
    }

    function stateDetailFor(domain) {
        var state = stateFor(domain)
        if (state === stateAvailable)
            return "Available — the host reports a status and allows this control"
        return sentenceFor(state, domain)
    }

    // Panel-level summary of the same mapping: one sentence that explains
    // what the whole panel currently means instead of leaving four identical
    // "unknown" rows to look broken.
    function stateSummary() {
        var available = 0
        var pending = 0
        var observed = 0
        for (var i = 0; i < domains.length; ++i) {
            var state = stateFor(domains[i])
            if (state === stateAvailable)
                ++available
            else if (state === statePending)
                ++pending
            if (viewFor(domains[i]).observed === true)
                ++observed
        }
        if (available === domainCount)
            return "All controls are available from the host"
        if (pending > 0)
            return "Waiting for the host · " + pending + " pending · "
                    + available + " available"
        if (observed > 0)
            return "Read-only host status · controls stay disabled"
        if (!adapterPresentFor(domains[0]) && !adapterPresentFor(domains[1])
                && !adapterPresentFor(domains[2]) && !adapterPresentFor(domains[3]))
            return "Status comes from the host; unavailable controls stay disabled"
        return "No host control backend · every control is unavailable"
    }

    signal controlRequested(string domain, string action)
    signal settingsLaunchFailed(string domain)

    // ND-041 state binding only. The compiled shell registers the read-only
    // host controller as `canopyHostState` and injects the same object as
    // `hostState`. Prefer the explicit injection, then the registered context
    // source, then the older fail-closed controller. Every candidate must pass
    // the same bounded view gate below; no timer, socket, file, process or
    // second status service is introduced.
    function trustedAdapter(candidate) {
        return candidate !== null
                && typeof candidate === "object"
                && typeof candidate.view === "function"
                ? candidate : null
    }

    // Mirrors STATUS_LABELS in canopy_features/system/quick_controls_state.py.
    // One state, one word, in both panels: "Full" is not "Charging" and it is
    // certainly not "unknown".
    function labelForStatus(status) {
        switch (status) {
        case "connected": return "Connected"
        case "disconnected": return "Not connected"
        case "muted": return "Muted"
        case "unmuted": return "Sound on"
        case "charging": return "Charging"
        case "discharging": return "On battery"
        case "full": return "Fully charged"
        case "not_charging": return "Plugged in, not charging"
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
        if (labelForStatus(status) === "Unknown — no host status")
            return false
        switch (domain) {
        case "network":
            return status === "connected" || status === "disconnected"
        case "audio":
            return status === "muted" || status === "unmuted"
        case "power":
            return status === "charging" || status === "discharging"
                    || status === "full" || status === "not_charging"
        case "session":
            return status === "active" || status === "locked"
                    || status === "suspended"
        default:
            return false
        }
    }

    function disclosureForReason(reason) {
        switch (reason) {
        case "ok": return "Available"
        case "no-host-observation":
            return "Unavailable — no host status observation"
        case "no-host-interface":
            return "Unavailable — no host control interface"
        case "capability-absent":
            return "Unavailable — host capability is absent"
        case "capability-denied":
            return "Unavailable — host capability denied by policy"
        case "no-capability-probe":
            return "Unavailable — no trusted capability probe"
        case "no-bounded-change":
            return "Unavailable — adjustment is outside the bounded range"
        case "bridge-disabled":
            return "Unavailable — host control bridge disabled"
        case "privileged-host-change":
            return "Unavailable — privileged host changes are not performed"
        case "invalid-domain":
            return "Unavailable — unknown control domain"
        case "invalid-action":
            return "Unavailable — unknown control action"
        case "invalid-grant":
            return "Unavailable — invalid capability grant"
        default: return ""
        }
    }

    function trustedDecision(decision) {
        return !!decision && typeof decision === "object"
                && typeof decision.allowed === "boolean"
                && typeof decision.reason === "string"
                && typeof decision.disclosure === "string"
                && decision.allowed === (decision.reason === "ok")
                && disclosureForReason(decision.reason) === decision.disclosure
    }

    function defaultControlDisclosure(domain) {
        if (domain === "power" || domain === "session")
            return "Unavailable — privileged host changes are not performed"
        return "Unavailable — no host control interface"
    }

    function bridgeReady() {
        return typeof canopySystemLaunchEnabled !== "undefined"
                && canopySystemLaunchEnabled === true
                && typeof canopySystemLauncher !== "undefined"
                && canopySystemLauncher !== null
                && typeof canopySystemLauncher.canLaunch === "function"
                && canopySystemLauncher.canLaunch(settingsApp)
    }

    // Stable fallback used when no trusted model is registered. It describes
    // absence instead of inventing state.
    function fallbackView(domain) {
        var ready = bridgeReady()
        return {
            domain: domain,
            status: "unknown",
            status_label: "Unknown — no host status",
            source: "none",
            observed: false,
            availability: ready ? "AVAILABLE" : "UNAVAILABLE",
            control: {
                allowed: false,
                reason: "no-host-interface",
                disclosure: defaultControlDisclosure(domain)
            },
            settings: {
                allowed: ready,
                reason: ready ? "ok" : "bridge-disabled",
                disclosure: ready ? "Available"
                                  : "Unavailable — host control bridge disabled"
            }
        }
    }

    // Accept only bounded, enumerated host observations. A broken adapter can
    // never inject unbounded text, an unenumerated status/decision or an
    // untrusted provenance into the UI. Every fixed label/disclosure mirrors
    // canopy_features/system/quick_controls_state.py.
    function trustedView(domain, adapter) {
        if (!trustedAdapter(adapter))
            return null
        var supplied
        try {
            supplied = adapter.view(domain)
        } catch (error) {
            return null
        }
        if (!supplied || typeof supplied !== "object"
                || supplied.domain !== domain
                || !knownStatus(domain, supplied.status)
                || typeof supplied.status_label !== "string"
                || supplied.status_label.length > 64
                || supplied.status_label !== labelForStatus(supplied.status)
                || typeof supplied.source !== "string"
                || supplied.source.length > 64
                || !/^[a-z0-9_.:-]*$/.test(supplied.source)
                || typeof supplied.observed !== "boolean"
                || (supplied.availability !== "AVAILABLE"
                    && supplied.availability !== "UNAVAILABLE")
                || !trustedDecision(supplied.control)
                || !trustedDecision(supplied.settings))
            return null
        var kind = supplied.detail_kind
        var value = supplied.detail_value
        if (kind !== undefined && kind !== "" && kind !== "volume"
                && kind !== "brightness" && kind !== "battery"
                && kind !== "interface" && kind !== "audio_card"
                && kind !== "desktop" && kind !== "session_type")
            return null
        if (kind === "volume" || kind === "brightness" || kind === "battery") {
            if (typeof value !== "number" || value < 0 || value > 100
                    || Math.floor(value) !== value)
                return null
        } else if (kind === "interface") {
            if (typeof value !== "string"
                    || !/^[A-Za-z0-9_.:-]{1,15}$/.test(value))
                return null
        } else if (kind === "audio_card") {
            if (typeof value !== "string"
                    || !/^[\x20-\x7e]{1,64}$/.test(value))
                return null
        } else if (kind === "desktop") {
            if (typeof value !== "string"
                    || !/^[A-Za-z0-9_.-]{1,32}$/.test(value))
                return null
        } else if (kind === "session_type") {
            if (typeof value !== "string"
                    || !/^[A-Za-z0-9_.:-]{1,16}$/.test(value))
                return null
        }
        return supplied
    }

    function viewFor(domain) {
        var supplied = trustedView(domain, hostState)
        if (!supplied && typeof canopyHostState !== "undefined")
            supplied = trustedView(domain, canopyHostState)
        if (!supplied)
            supplied = trustedView(domain, controller)
        // A registered probe that observed this domain is preferred over an
        // adapter that has not answered. A delivered event observation still
        // wins, and an unobserved probe never replaces a fallback view.
        if (!supplied || supplied.observed !== true) {
            var probe = trustedView(domain, hostStatus)
            if (!probe && typeof canopyHostStatus !== "undefined")
                probe = trustedView(domain, canopyHostStatus)
            if (probe && (probe.observed === true || !supplied))
                supplied = probe
        }
        if (supplied)
            return supplied
        return fallbackView(domain)
    }

    // Same bounded view gate, used only to tell "nothing is registered" apart
    // from "registered but has not answered yet". Injection order is
    // unchanged: the explicit host state wins, then the registered context
    // object, then the older fail-closed controller.
    function adapterPresentFor(domain) {
        return trustedView(domain, hostStatus) !== null
                || (typeof canopyHostStatus !== "undefined"
                    && trustedView(domain, canopyHostStatus) !== null)
                || trustedView(domain, hostState) !== null
                || (typeof canopyHostState !== "undefined"
                    && trustedView(domain, canopyHostState) !== null)
                || trustedView(domain, controller) !== null
    }

    function titleFor(domain) {
        switch (domain) {
        case "network": return "Network"
        case "audio": return "Sound"
        case "power": return "Power"
        case "session": return "Session"
        default: return "Unknown"
        }
    }

    function actionFor(domain) {
        switch (domain) {
        case "network": return "toggle_wifi"
        case "audio": return "toggle_mute"
        case "power": return "suspend"
        case "session": return "lock"
        default: return ""
        }
    }

    // The visible row sentence. Its only input is the state the badge paints,
    // so the two cannot describe different models.
    function statusFor(domain) {
        return sentenceFor(stateFor(domain), domain)
    }

    function disclosureFor(domain) {
        var view = viewFor(domain)
        return view.control && view.control.disclosure
                ? view.control.disclosure
                : "Unavailable — no host control interface"
    }

    function canControl(domain) {
        var view = viewFor(domain)
        return !!(view.control && view.control.allowed
                  && actionBridge && typeof actionBridge.request === "function")
    }

    function canOpenSettings(domain) {
        var view = viewFor(domain)
        return !!(view.settings && view.settings.allowed && bridgeReady())
    }

    function openSettings(domain) {
        if (!canOpenSettings(domain)) {
            selectionMessage = titleFor(domain) + " settings "
                    + viewFor(domain).settings.disclosure
            settingsLaunchFailed(domain)
            return
        }
        // Existing host bridge only. No process API, shell command or privilege.
        if (canopySystemLauncher.launch(settingsApp)) {
            selectionMessage = "Opened system Settings for "
                    + titleFor(domain).toLowerCase()
        } else {
            selectionMessage = "Settings bridge could not open "
                    + titleFor(domain).toLowerCase()
            settingsLaunchFailed(domain)
        }
    }

    function requestControl(domain) {
        if (!canControl(domain)) {
            selectionMessage = titleFor(domain) + " " + disclosureFor(domain)
            return
        }
        var action = actionFor(domain)
        var accepted = actionBridge.request(domain, action)
        controlRequested(domain, action)
        selectionMessage = accepted
                ? titleFor(domain) + " request accepted by host"
                : titleFor(domain) + " request refused by host"
    }

    // Exactly one bounded probe per open, plus an explicit call to this
    // function. There is no timer, no polling loop and no per-frame read.
    function refreshHostStatus() {
        var probe = hostStatus
        if ((!probe || typeof probe.refresh !== "function")
                && typeof canopyHostStatus !== "undefined")
            probe = canopyHostStatus
        if (probe && typeof probe.refresh === "function")
            probe.refresh()
    }

    function openControls() {
        if (opened)
            return
        refreshHostStatus()
        opened = true
        selectionMessage = ""
        quickControls.claimOverlayFocus()
    }
    function closeControls() {
        // Escape arrives only on the focused overlay, so a topmost this overlay
        // takes the shared walk (menu first, then exactly one close). When a
        // peer is closing this overlay it is not topmost: dismiss directly and
        // never re-enter the walk, or the peer would close itself.
        if (quickControls.topmostOverlay() === quickControls.overlayId)
            return quickControls.closeTopmostOverlay()
        return quickControls.dismissControls()
    }
    // One close, one event. The reason names the trigger: "topmost" when
    // Escape reached this overlay, "peer" when an overlay opened above it.
    function dismissControls(reason) {
        if (!opened)
            return
        if (reason === undefined)
            reason = "peer"
        opened = false
        selectionMessage = ""
        overlayStackEvent("close", overlayId, reason)
        quickControls.releaseOverlayFocus()
    }
    function toggleControls() {
        if (opened) closeControls()
        else openControls()
    }

    // ---- One overlay order, one focus owner ------------------------------
    // Same rule as SettingsPanel.qml: the order is declared once, in
    // main.cpp (classicOverlayOrder()). This overlay derives its rank from the
    // number the host injects as overlayPriority and declares no z value and
    // no second rank. 1000 fails closed: an unregistered copy is never
    // topmost, so it can never swallow Escape.
    readonly property string overlayId: "quick_controls"
    property Item previousFocusItem: null
    property int overlayPriority: 1000
    readonly property int escapePrecedence: overlayPriority

    // Observable handoff: "open"/"close"/"focus" plus overlay and target.
    signal overlayStackEvent(string action, string overlay, string target)

    // One explicit stack object is shared by every Classic overlay. Any
    // overlay may be the first to open; the carrier is discovered by
    // objectName, never by z-order.
    QtObject {
        id: localOverlayFocusStack
        property string owner: ""
        property int priority: 1000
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

    // The dock tile that receives focus after an overlay closes. A tile is a
    // Button, so the handoff is visible as its focus ring, not only as a log
    // line. Returns null when the dock is absent (fail closed to the window).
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

    function collectFocusTargets(item, out) {
        if (!item)
            return out
        if (item !== quickControls && item.visible === true
                && item.enabled === true && item.activeFocusOnTab === true)
            out.push(item)
        var children = item.children || []
        for (var i = 0; i < children.length; ++i)
            collectFocusTargets(children[i], out)
        return out
    }

    function focusTargets() {
        return collectFocusTargets(quickControls, [])
    }

    // Focus enters only through the first tab stop of an already-open panel.
    // `opened` is true before this runs and the root is `focus: opened`, so a
    // closed panel can neither hold nor take focus: no hidden surface grabs
    // it, and there is no Component.onCompleted or timer that could.
    function focusFirst() {
        if (!quickControls.opened)
            return false
        var targets = focusTargets()
        if (targets.length > 0)
            targets[0].forceActiveFocus()
        else
            quickControls.forceActiveFocus()
        return true
    }

    // Tab walks this panel's own stops in reading order — the row, its
    // disclosure, then the row's controls — and wraps, exactly like the other
    // Classic overlays. Wrapping is not a trap: Escape is handled by this same
    // focus scope, so the panel is always dismissable without a pointer.
    function focusCycle(step) {
        if (!quickControls.opened)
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
                quickControls.dismissControls()
            }
            stack.meta[overlayId] = { priority: escapePrecedence, open: true }
            stack.owner = overlayId
            stack.priority = escapePrecedence
        }
        closeShellMenus()
        // Capture the opener before taking focus, so the handoff has a target.
        previousFocusItem = Window.window ? Window.window.activeFocusItem : null
        opened = true
        focusFirst()
        overlayStackEvent("open", overlayId, "")
    }

    // A handback target must be a live, enabled, visible item outside this
    // panel. The opener may be a dock tile or the affordance that opened the
    // panel; either way it is a real focusable element the user can see, never
    // the window root and never the panel that is closing.
    function validHandbackTarget(item) {
        if (!item || item === quickControls || item.visible !== true
                || item.enabled !== true)
            return false
        // The window's content item is the root, not an element a keyboard
        // user can act from: handing focus to it looks like losing focus.
        if (Window.window && item === Window.window.contentItem)
            return false
        var node = item
        while (node) {
            if (node === quickControls)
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
        var opener = previousFocusItem
        previousFocusItem = null
        if (validHandbackTarget(opener)) {
            opener.forceActiveFocus()
            overlayStackEvent("focus", overlayId,
                              dockContains(opener) ? "dock" : "opener")
            return
        }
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
            quickControls.dismissControls("topmost")
            return true
        }
        var stack = overlayStack()
        if (stack && typeof stack.handlers[top] === "function") {
            stack.handlers[top]()
            return true
        }
        // Last resort when the shared handler is missing: close this overlay
        // rather than strand the focus stack.
        if (quickControls.opened) {
            quickControls.dismissControls("topmost")
            return true
        }
        return false
    }

    // Focus rings reuse the one shared Theme object; the keyboard work adds no
    // new colour and no new visual identity.
    Theme { id: focusTheme }

    visible: opened
    focus: opened
    Keys.onEscapePressed: quickControls.closeControls()
    // Tab and Shift+Tab walk the panel's own stops in reading order and wrap.
    // The handlers are on the focus scope, so they see every row's focus and
    // Escape above is never swallowed by a child.
    Keys.onTabPressed: function(event) {
        quickControls.focusCycleNext()
        event.accepted = true
    }
    Keys.onBacktabPressed: function(event) {
        quickControls.focusCyclePrevious()
        event.accepted = true
    }

    Rectangle {
        objectName: "canopyQuickControlsScrim"
        anchors.fill: parent
        // A real scrim, not a tint: the panel has to read as a modal surface
        // over the live desktop and the bright wallpaper behind it. 70% is
        // strong enough to separate the card without hiding the desktop.
        color: "#b30b1626"
        MouseArea {
            anchors.fill: parent
            onClicked: quickControls.closeControls()
        }
    }

    // Soft edge under the card so it stays legible where the desktop behind it
    // is still bright. Two concentric translucent rects: no shader, no blur.
    Rectangle {
        anchors.fill: panel
        anchors.margins: -6
        radius: panel.radius + 6
        color: "#1f000000"
    }
    Rectangle {
        anchors.fill: panel
        anchors.margins: -11
        radius: panel.radius + 11
        color: "#10000000"
    }

    Rectangle {
        id: panel
        objectName: "canopyQuickControlsPanel"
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
            anchors.top: parent.top
            anchors.topMargin: 18
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Quick controls"
            color: "#2b3e52"
            font.pixelSize: 19
            font.weight: Font.DemiBold
            Accessible.name: "Quick controls"
        }
        Label {
            id: subheading
            anchors.top: heading.bottom
            anchors.topMargin: 4
            anchors.horizontalCenter: parent.horizontalCenter
            text: quickControls.stateSummary()
            color: "#69798b"
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            width: panel.width - 40
        }

        Column {
            id: rows
            anchors.top: subheading.bottom
            anchors.topMargin: 14
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: 18
            anchors.rightMargin: 18
            spacing: 8

            Repeater {
                model: quickControls.domains
                delegate: Rectangle {
                    id: controlRow
                    required property string modelData
                    objectName: "canopyQuickControlRow"
                    width: rows.width
                    height: 82
                    radius: 14
                    color: "#ffffff"
                    border.width: 1
                    border.color: "#d5e1ec"
                    // Keyboard: the row itself is a tab stop, first in the
                    // reading order of its own contents, so Tab lands on the
                    // row before its disclosure and its controls.
                    activeFocusOnTab: true
                    Accessible.name: quickControls.titleFor(modelData)
                            + " quick control"

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 3
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 7
                            Label {
                                text: quickControls.titleFor(modelData)
                                color: "#273345"
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Label {
                                objectName: "canopyQuickState"
                                text: quickControls.stateLabel(
                                          quickControls.stateFor(modelData))
                                color: quickControls.stateColor(
                                           quickControls.stateFor(modelData))
                                font.pixelSize: 9
                                font.weight: Font.DemiBold
                                font.letterSpacing: 0.8
                                Accessible.name: text + " — "
                                        + quickControls.titleFor(modelData)
                                Accessible.description:
                                    quickControls.stateDetailFor(modelData)
                            }
                            // The sentence shares the row's free width and stays
                            // right-aligned as it was. Eliding is only a guard
                            // for a wide system font: the same bounded reason
                            // is repeated in full on the disclosure line below.
                            Label {
                                objectName: "canopyQuickStatus"
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignRight
                                elide: Text.ElideRight
                                text: quickControls.statusFor(modelData)
                                color: "#537da4"
                                font.pixelSize: 12
                            }
                        }
                        Label {
                            id: disclosure
                            objectName: "canopyQuickDisclosure"
                            Layout.fillWidth: true
                            text: quickControls.disclosureFor(modelData)
                            color: "#69798b"
                            font.pixelSize: 11
                            wrapMode: Text.WordWrap
                            // The disclosure is the row's second tab stop: the
                            // keyboard reaches the bounded reason before the
                            // controls, and its ring is bound to activeFocus.
                            activeFocusOnTab: true
                            Rectangle {
                                objectName: "canopyQuickDisclosureFocusRing"
                                anchors.fill: parent
                                anchors.margins: -3
                                radius: 4
                                color: "transparent"
                                border.width: 1
                                border.color: focusTheme.accent
                                visible: disclosure.activeFocus
                            }
                            Accessible.name: text
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Button {
                                id: settingsButton
                                objectName: "canopyQuickSettingsButton"
                                Layout.preferredHeight: 24
                                text: "Open Settings"
                                enabled: quickControls.canOpenSettings(modelData)
                                hoverEnabled: true
                                Accessible.name: "Open "
                                        + quickControls.titleFor(modelData)
                                        + " settings"
                                onClicked: quickControls.openSettings(modelData)
                                background: Rectangle {
                                    radius: 8
                                    color: settingsButton.enabled
                                           && (settingsButton.hovered
                                               || settingsButton.activeFocus)
                                           ? "#d7e7f7" : "#eef2f8"
                                    border.width: 1
                                    border.color: "#b7d0dce8"
                                }
                                contentItem: Label {
                                    text: settingsButton.text
                                    color: settingsButton.enabled
                                           ? "#273345" : "#69798b"
                                    font.pixelSize: 11
                                    verticalAlignment: Text.AlignVCenter
                                    horizontalAlignment: Text.AlignHCenter
                                }
                            }
                            Button {
                                id: controlButton
                                objectName: "canopyQuickControlButton"
                                Layout.preferredHeight: 24
                                text: quickControls.titleFor(modelData)
                                      + " control"
                                enabled: quickControls.canControl(modelData)
                                hoverEnabled: true
                                Accessible.name: text
                                Accessible.description: quickControls.disclosureFor(modelData)
                                onClicked: quickControls.requestControl(modelData)
                                background: Rectangle {
                                    radius: 8
                                    color: controlButton.enabled
                                           && (controlButton.hovered
                                               || controlButton.activeFocus)
                                           ? "#d7e7f7" : "#eef2f8"
                                    border.width: 1
                                    border.color: "#b7d0dce8"
                                }
                                contentItem: Label {
                                    text: controlButton.text
                                    color: controlButton.enabled
                                           ? "#273345" : "#69798b"
                                    font.pixelSize: 11
                                    verticalAlignment: Text.AlignVCenter
                                    horizontalAlignment: Text.AlignHCenter
                                }
                            }
                        }
                    }

                    // Visible focus ring, bound to activeFocus. It is the last
                    // child so it paints over the row's content, and it is an
                    // outline (margins -2, transparent fill) so the row's
                    // geometry, spacing and fill stay exactly as they are. It
                    // declares no accessible name or role, like the launcher's
                    // grid ring: the row itself is the one announced node, and
                    // the a11y projection counts that annotation set exactly.
                    Rectangle {
                        objectName: "canopyQuickControlRowFocusRing"
                        anchors.fill: parent
                        anchors.margins: -2
                        radius: controlRow.radius + 2
                        color: "transparent"
                        border.width: 2
                        border.color: focusTheme.accent
                        visible: controlRow.activeFocus
                    }
                }
            }
        }

        Label {
            id: message
            objectName: "canopyQuickControlsMessage"
            anchors.left: panel.left
            anchors.right: panel.right
            anchors.bottom: panel.bottom
            anchors.bottomMargin: 14
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            text: quickControls.selectionMessage
            color: "#31475e"
            font.pixelSize: 11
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
    }
}
