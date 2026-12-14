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
    // The resolver's decision for the Open Settings action, if a caller has
    // one: the shape settings_targets.resolve_settings_target() returns, i.e.
    // { status: "module" | "control-centre" | "refused",
    //   argv: ["systemsettings"] | ["systemsettings", "kcm_..."],
    //   module: "kcm_...", title: "Network", reason: "module-targeted" }.
    // Null means "no target": this panel's single button then means the
    // control centre home, which is what its label has always said. A supplied
    // but unreadable target is refused, never retargeted to the home.
    property var settingsTarget: null
    readonly property string settingsProgram: "systemsettings"
    readonly property int settingsModuleMaxChars: 60
    // Bumped after every read or save attempt. Every row binds through
    // viewFor(), which reads this property, so a rejected write re-evaluates
    // the row against the durable value instead of leaving a stale check mark.
    property int storeRevision: 0
    readonly property var keys: [
        "reduced_motion", "network", "audio", "power",
        "session", "shell_pack", "notifications", "theme"
    ]
    readonly property int rowCount: keys.length

    // UNHANDLED-INTENT: preference_change — no consumer in this tree. The
    // save itself is performed above by setValue(); which component owns
    // propagating a QML-originated save to dependent policies is an open
    // owner decision, recorded in
    // docs/decisions/ADR-0007-unhandled-intents.md#preference_change.
    // Do not add a handler here without that decision.
    signal preferenceChanged(string key, string value)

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

    // The argv-shaped settings entry (`SettingsTargetLaunch` in main.cpp,
    // published as `canopySettingsTargetLauncher`). Both slots are required:
    // a build that publishes only one of them cannot route a page or the home
    // without guessing, so it counts as no entry at all.
    function settingsEntryAvailable() {
        return typeof canopySettingsTargetLauncher !== "undefined"
                && canopySettingsTargetLauncher !== null
                && typeof canopySettingsTargetLauncher.launchProgram === "function"
                && typeof canopySettingsTargetLauncher.launchControlCentre === "function"
    }

    // Four readings of settingsTarget, three of them visible states:
    //   "page"    a resolver page target: <program> <module>, module well formed
    //   "home"    the resolver's control centre target: <program> and no module
    //   "absent"  no target supplied: the button means the control centre home
    //   "invalid" a target was supplied and cannot be read: refuse, never
    //             retarget to the home. A page request never degrades.
    function settingsTargetState() {
        var target = settingsTarget
        if (target === null || target === undefined)
            return "absent"
        if (typeof target !== "object")
            return "invalid"
        var argv = target.argv
        if (!argv || typeof argv.length !== "number")
            return "invalid"
        if (argv.length < 1 || argv.length > 2 || argv[0] !== settingsProgram)
            return "invalid"
        if (argv.length === 1)
            return "home"
        var module = argv[1]
        if (typeof module !== "string"
                || module.length < 5
                || module.length > 4 + settingsModuleMaxChars)
            return "invalid"
        if (!/^kcm_[a-z0-9_]+$/.test(module))
            return "invalid"
        return "page"
    }

    // The page's name for the status line: the resolver's bounded title when it
    // supplied one, otherwise the module id. Never a fabricated page name.
    function settingsPageLabel() {
        var target = settingsTarget
        var module = settingsTargetState() === "page" ? target.argv[1] : ""
        var title = (target && typeof target === "object"
                && typeof target.title === "string") ? target.title : ""
        if (title.length > 0 && title.length <= 64)
            return title
        return module
    }

    function bridgeReady() {
        if (typeof canopySystemLaunchEnabled === "undefined"
                || canopySystemLaunchEnabled !== true)
            return false
        if (settingsEntryAvailable())
            return true
        // A build without the argv entry can still offer the dock-label
        // launcher. The button stays clickable so the refusal is shown and
        // spoken instead of being a dead, disabled control.
        return typeof canopySystemLauncher !== "undefined"
                && canopySystemLauncher !== null
                && typeof canopySystemLauncher.canLaunch === "function"
                && canopySystemLauncher.canLaunch(settingsApp)
    }

    // Why the system Settings app cannot be opened, from the launcher's own
    // answer. "host control bridge disabled" used to be printed whenever
    // bridgeReady() was false - including when no Settings entry exists or the
    // build has no entry support, where the bridge is not the cause at all.
    function settingsRefusalToken() {
        if (typeof canopySystemLauncher === "undefined" || !canopySystemLauncher
                || typeof canopySystemLauncher.refusal !== "function")
            return ""
        var token = canopySystemLauncher.refusal(settingsApp)
        return typeof token === "string" ? token : ""
    }

    function settingsUnavailableLine() {
        switch (settingsRefusalToken()) {
        case "disabled":
            return "system app launching is off in this session"
        case "not-installed":
            return "no Settings program is installed"
        case "hidden":
            return "the Settings program is hidden from this session"
        case "unsupported":
            return "this build has no desktop entry support"
        case "available":
            return "the Settings program could not be started"
        }
        return "no system application bridge is connected"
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

    // ---- The one power vocabulary both panels quote ----------------------
    // Power is the only settings row whose state is an observation rather than
    // a preference. Its words come from STATUS_LABELS in
    // canopy_features/system/quick_controls_state.py, which QuickControlsOverlay
    // mirrors in labelForStatus(); this panel maps the same five tokens through
    // one function instead of inventing a battery word in the row code. A
    // token the vocabulary does not name yields "" (no information), never a
    // guessed label.
    function powerStatusLabel(status) {
        switch (status) {
        case "charging": return "Charging"
        case "discharging": return "On battery"
        case "full": return "Fully charged"
        case "not_charging": return "Plugged in, not charging"
        default: return ""
        }
    }

    function allowedValues(key) {
        if (key === "reduced_motion")
            return ["unset", "full", "reduce"]
        if (key === "theme")
            return ["system", "light", "dark"]
        return []
    }

    // The compiled host store owns reduced motion. Appearance is persisted by
    // the Theme token owner through the same QSettings store until a host
    // adapter exposes a durable theme key; a host that does expose one always
    // wins, so this fallback never shadows a real store.
    function controllerThemeAvailable() {
        var adapter = preferencesController()
        if (!adapter || typeof adapter.view !== "function")
            return false
        try {
            var supplied = adapter.view("theme")
            return supplied !== null && typeof supplied === "object"
                    && supplied.available === true
                    && allowedValues("theme").indexOf(supplied.value) >= 0
        } catch (error) {
            return false
        }
    }

    function localThemeView() {
        return {
            key: "theme",
            title: titleFor("theme"),
            value: focusTheme.themePreference,
            available: true,
            disclosure: "Applied immediately; saved in the Classic preference store",
            source: "theme_tokens"
        }
    }

    function notifyThemeChanged(value) {
        var targets = []
        if (typeof canopyPreferencesStore !== "undefined"
                && canopyPreferencesStore !== null)
            targets.push(canopyPreferencesStore)
        if (typeof canopySettingsPreferences !== "undefined"
                && canopySettingsPreferences !== null)
            targets.push(canopySettingsPreferences)
        for (var i = 0; i < targets.length; ++i) {
            try {
                targets[i].preferenceChanged("theme", value)
            } catch (error) {
                // The durable value is already applied; a store without the
                // notification signal simply updates on its next read.
            }
        }
    }

    // The choices a row may actually draw. The vocabulary above is the
    // contract's value domain; whether a button can be set is the adapter's
    // answer, and a row must not draw a control it can never enable. When no
    // value is settable the row is a disclosed placeholder and renders its
    // badge instead (the delegate already hides the badge only when it draws
    // choices, so this is the one predicate that decides the row's shape).
    function settableValues(key) {
        var allowed = allowedValues(key)
        var settable = []
        for (var i = 0; i < allowed.length; ++i) {
            if (canSet(key, allowed[i]))
                settable.push(allowed[i])
        }
        return settable
    }

    // ---- Read-only host status -------------------------------------------
    // The compiled shell registers the bounded host-status probe as
    // `canopyHostStatus`. It answers one read-only view() per domain and is
    // shared with the quick-controls overlay. This panel reads it only to
    // describe the host: no row gains a control, and a view that offers one is
    // refused outright, so a read-only row can never become an action.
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

    function hostStatusAdapter() {
        if (typeof canopyHostStatus === "undefined" || canopyHostStatus === null)
            return null
        return typeof canopyHostStatus.view === "function"
                ? canopyHostStatus : null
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

    // The session row states its three facts as three separate statements, in
    // the same words and the same order as QuickControlsOverlay.qml. A legacy
    // "label · value" sentence is what let an X11 session display "Active ·
    // tty" — one fact read as another — so a desktop name is no longer accepted
    // as a session type and no statement borrows another field's value. Only
    // fixed labels and bounded tokens contribute; an unlisted token is the
    // honest "unspecified" and a field the view does not carry stays "unknown".
    function sessionTypeStatementFor(token) {
        switch (token) {
        case "x11": return "X11 session"
        case "wayland": return "Wayland session"
        case "tty": return "tty session"
        case "mir": return "Mir session"
        case "unspecified": return "Session type unspecified"
        default: return ""
        }
    }

    function sessionTypeToken(view) {
        if (typeof view.session_type === "string"
                && sessionTypeStatementFor(view.session_type) !== "")
            return view.session_type
        if (view.detail_kind === "session_type"
                && typeof view.detail_value === "string"
                && sessionTypeStatementFor(view.detail_value) !== "")
            return view.detail_value
        return ""
    }

    function sessionTypeStatement(view) {
        var statement = sessionTypeStatementFor(sessionTypeToken(view))
        return statement === "" ? "Session type unknown" : statement
    }

    function sessionSeatStatement(view) {
        if (typeof view.seat === "string"
                && /^[A-Za-z0-9_.:-]{1,64}$/.test(view.seat))
            return "Seat " + view.seat
        return "Seat unknown"
    }

    function sessionLockStatement(view) {
        if (view.locked === true)
            return "Locked"
        if (view.locked === false)
            return "Unlocked"
        return "Lock state unknown"
    }

    function sessionStatement(view) {
        return sessionTypeStatement(view) + " · " + sessionSeatStatement(view)
                + " · " + sessionLockStatement(view)
    }

    function sessionStatusLabel(view) {
        // Same split the quick controls shipped: the two legacy session detail
        // kinds describe the session, not a merged status line.
        if (view.detail_kind === "desktop" || view.detail_kind === "session_type")
            return sessionStatement(view)
        return hostStatusLabel(view.status)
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
        if (key === "power") {
            // The Power row is the one row whose words are a closed vocabulary:
            // the token and the label the probe published must agree, so a
            // hostile or stale probe cannot rename a state. An observed row
            // never borrows another word, and an unknown battery stays unknown.
            var adapter = hostStatusAdapter()
            if (adapter !== null) {
                var view = null
                try {
                    view = adapter.view("power")
                } catch (error) {
                    return ""
                }
                if (view && typeof view === "object"
                        && view.domain === "power") {
                    // The probe answered that it carries no power observation
                    // (a desktop, a VM, a container -- any host without a
                    // battery). Say which fact is missing, exactly as the
                    // other three domains do, instead of rendering a row with
                    // no sentence at all.
                    if (view.observed === false)
                        return hostUnreportedSentence("power")
                    var label = powerStatusLabel(view.status)
                    if (label === "" || view.status_label !== label)
                        return ""
                    var value = view.detail_value
                    if (view.detail_kind === "battery"
                            && typeof value === "number"
                            && value >= 0 && value <= 100
                            && Math.floor(value) === value)
                        return label + " · " + value + "%"
                    return label
                }
            }
        }
        var reading = hostReading(key)
        if (reading.state === hostStateAbsent)
            return hostStatusAbsent
        // A registered probe that answered with nothing usable is not reported
        // as a different state here: the row names the observation that is
        // missing, which is the same sentence quick controls builds for the
        // same reading. hostStatusUnreadable stays the vocabulary's name for
        // the no-usable-reading case (and the unreported fallback).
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
            state = hostStatusLabel(view.status)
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
    // absence instead of inventing state or writing any durable value. The
    // caller passes the condition it actually observed: "no store" and "a
    // store answered with a row this panel cannot read" are different facts
    // and used to share one sentence.
    function fallbackView(key, reason) {
        var closed = typeof reason === "string" && reason.length > 0
                ? reason : "Unavailable — no persisted preference store"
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
        if (key === "power") {
            var power = hostStateSentence("power")
            if (power !== "")
                return {
                    key: "power",
                    title: titleFor("power"),
                    value: "",
                    available: false,
                    readOnly: true,
                    disclosure: power,
                    source: "host-status"
                }
        }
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
        var badge = viewFor(key).readOnly === true ? readonlyMarker
                : rowBadgeText(key)
        return badge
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
                // An unavailable row must carry no value at all; a stored
                // value is accepted only for a key the adapter reports
                // available and whose vocabulary owns the value. Absence is
                // the same shape for every key: a row with a value vocabulary
                // that the adapter reports unavailable is still absent, so its
                // own bounded sentence is accepted instead of being replaced
                // by the no-store fallback below (which would claim a store
                // the panel is in fact reading).
                const valueFits = supplied.available
                        ? (allowed.length === 0
                           || allowed.indexOf(supplied.value) >= 0)
                        : supplied.value === ""
                if (valueFits)
                    return supplied
            }
            // The store exists and answered, but not with a row this panel can
            // read. Saying "no persisted preference store" here would name a
            // condition that is false.
            return fallbackView(key,
                "Unavailable — the preferences store returned an unreadable row")
        }
        if (key === "theme")
            return localThemeView()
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
    }

    function setValue(key, value) {
        if (!canSet(key, value)) {
            selectionMessage = titleFor(key) + " — " + viewFor(key).disclosure
            return false
        }
        if (key === "theme" && !controllerThemeAvailable()) {
            var applied = focusTheme.applyThemePreference(value)
            storeRevision = storeRevision + 1
            if (applied && focusTheme.themePreference === value) {
                selectionMessage = "Applied " + titleFor(key).toLowerCase()
                        + "; theme updates immediately"
                preferenceChanged(key, value)
                notifyThemeChanged(value)
                return true
            }
            selectionMessage = titleFor(key)
                    + " — Unavailable — could not persist preference"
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
        return false
    }

    // Open Settings. One action, one executor, exactly one call:
    //   * a resolver page target -> launchProgram(program, [module])
    //   * the control centre home (or no target) -> launchControlCentre()
    //   * no host entry at all -> a visible refusal, and nothing is started
    // A page that the entry refuses is reported as a failed page. It is never
    // retried on the home slot: that would open a different page than the one
    // the row resolved, which is the defect this routing exists to remove.
    function openSystemSettings() {
        // #1110's route wins this hunk. The entry guard is the precondition
        // for dereferencing the published target below, and its sentence names
        // exactly the fact it checked: settingsEntryAvailable() is false only
        // when this build published no argv settings entry, so the string
        // cannot appear while its stated cause is false. The branch's guard
        // cannot sit here: it fell through to the dock-label launch path
        // ADR-0007 removed and emitted a signal the merged panel no longer
        // declares. This branch's derived refusal line still answers the one
        // surface left in this panel -- the Settings button's spoken
        // description -- and QuickControlsOverlay's disclosure reads its own.
        if (!settingsEntryAvailable()) {
            selectionMessage = "System Settings — Unavailable — this build has "
                    + "no settings-page launch entry"
            return
        }
        var state = settingsTargetState()
        if (state === "invalid") {
            selectionMessage = "System Settings — Unavailable — the resolved "
                    + "settings target could not be read; nothing was opened"
            return
        }
        if (state === "page") {
            var module = settingsTarget.argv[1]
            var page = settingsPageLabel()
            if (canopySettingsTargetLauncher.launchProgram(settingsProgram,
                                                           [module])) {
                selectionMessage = "Opened the " + page
                        + " settings page through the host bridge"
                return
            }
            selectionMessage = "System Settings — could not open the " + page
                    + " page; nothing was opened"
            return
        }
        if (canopySettingsTargetLauncher.launchControlCentre()) {
            selectionMessage = "Opened system Settings through the host bridge"
            return
        }
        selectionMessage = "Settings bridge could not open system Settings"
    }

    function openPanel() {
        if (opened)
            return
        selectionMessage = ""
        // Re-read the durable theme on every open. The guard keeps the
        // function runnable in the publish contract's node harness, which
        // loads openPanel() outside a QML scene and has no Theme instance.
        if (typeof focusTheme !== "undefined")
            focusTheme.reloadPreferences()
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
            stack.meta[overlayId] = { open: true }
            stack.owner = overlayId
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
        color: focusTheme.modalScrim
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
        color: focusTheme.panelSurface
        border.width: 1
        border.color: focusTheme.panelBorder
        clip: true

        Label {
            id: heading
            anchors.top: parent.top
            anchors.topMargin: 14
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Settings"
            color: focusTheme.headingText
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
            color: focusTheme.muted
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Accessible.name: text
            Accessible.description: "Only contract-backed preferences can be saved"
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
                        color: focusTheme.rowSurface
                        border.width: 1
                        border.color: focusTheme.rowBorder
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
                                    color: focusTheme.foreground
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
                                    color: focusTheme.muted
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
                                model: settingsPanel.settableValues(modelData)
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
                                        case "system": return "System"
                                        case "light": return "Light"
                                        case "dark": return "Dark"
                                        default: return modelData
                                        }
                                    }
                                    enabled: settingsPanel.canSet(settingRow.modelData,
                                                                  modelData)
                                    checked: enabled && settingsPanel.viewFor(
                                                   settingRow.modelData).value === modelData
                                    hoverEnabled: true
                                    activeFocusOnTab: true
                                    // The choice names itself and the row it
                                    // belongs to. Deriving the row's title
                                    // here keeps the announcement true for any
                                    // row that gains a vocabulary; a fixed
                                    // setting name would describe reduced
                                    // motion on the Appearance row too.
                                    Accessible.name: text + " "
                                            + settingsPanel.titleFor(
                                                  settingRow.modelData)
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
                                               ? focusTheme.controlHover : focusTheme.controlSurface
                                        border.width: optionButton.activeFocus ? 2 : 1
                                        border.color: optionButton.activeFocus
                                                      ? focusTheme.accent
                                                      : focusTheme.panelBorder
                                    }
                                    contentItem: Label {
                                        text: optionButton.text
                                        color: optionButton.enabled
                                               ? focusTheme.foreground : focusTheme.muted
                                        font.pixelSize: 10
                                        verticalAlignment: Text.AlignVCenter
                                        horizontalAlignment: Text.AlignHCenter
                                        Accessible.name: text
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
                                        + settingsPanel.rowBadgeFor(
                                              modelData).toLowerCase()
                                Accessible.description: disclosureLabel.text
                                background: Rectangle {
                                    radius: 8
                                    color: focusTheme.controlSurface
                                    border.width: 1
                                    border.color: focusTheme.panelBorder
                                }
                                contentItem: Label {
                                    text: unavailableButton.text
                                    color: focusTheme.muted
                                    font.pixelSize: 10
                                    verticalAlignment: Text.AlignVCenter
                                    horizontalAlignment: Text.AlignHCenter
                                    Accessible.name: text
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
            color: focusTheme.messageText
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
                if (typeof canopyStatusAnnouncer === "undefined") {
                    Accessible.announce(text, Accessible.Assertive);
                    return;
                }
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
                    : "Unavailable — " + settingsPanel.settingsUnavailableLine()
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
                       ? focusTheme.controlHover : focusTheme.controlSurface
                border.width: systemButton.activeFocus ? 2 : 1
                border.color: systemButton.activeFocus ? focusTheme.accent
                                                       : focusTheme.panelBorder
            }
            contentItem: Label {
                text: systemButton.text
                color: systemButton.enabled ? focusTheme.foreground : focusTheme.muted
                font.pixelSize: 11
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: Text.AlignHCenter
                Accessible.name: text
            }
        }
    }
}
