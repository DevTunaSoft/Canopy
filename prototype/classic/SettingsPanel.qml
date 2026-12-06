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
    signal preferenceSaveFailed(string key, string value)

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

    // ---- The page surface ------------------------------------------------
    // A page target is shown as a page, not described by a button. The keys
    // array above is an index of preference domains, not a page: every row
    // carries one title, one badge and one sentence and none of them has
    // per-target content. The smallest surface that can hold one target page
    // is the Loader below, occupying the index's own rectangle while
    // pageShown is true. It is driven by the target (module, title) and by the
    // one read-only host-status source the shell already publishes.
    //
    // Nothing here writes a setting and nothing here is a second panel: the
    // component is declared in this document and created by a Loader, so the
    // lazy factory in main.cpp still builds exactly one panel.
    property bool pageShown: false
    // Built once, then kept: back and close only hide the page, so a reopen
    // of this panel does not rebuild it. The latch is what makes the first
    // open the only open that pays for the surface.
    property bool pageBuilt: false
    readonly property bool pageTargetExists: settingsTargetState() === "page"

    // The page a module names, in the vocabulary the status probe publishes.
    // An unmapped module has no data source and must not borrow another
    // domain's facts; its page shows the note below instead.
    function pageDomain(module) {
        switch (module) {
        case "kcm_networkmanagement": return "network"
        default: return ""
        }
    }

    function pageModule() {
        return pageTargetExists ? settingsTarget.argv[1] : ""
    }

    // The facts one page can show today. Only an observed reading is quoted,
    // both fields are bounded, and an absent reading yields no row at all
    // rather than an invented one.
    function pageFacts() {
        if (!pageTargetExists)
            return []
        var domain = pageDomain(pageModule())
        if (domain === "")
            return []
        var adapter = hostStatusAdapter()
        if (adapter === null)
            return []
        var view = null
        try {
            view = adapter.view(domain)
        } catch (error) {
            return []
        }
        if (!view || view.domain !== domain || view.observed !== true)
            return []
        var facts = []
        if (typeof view.status_label === "string"
                && view.status_label.length > 0
                && view.status_label.length <= 64)
            facts.push({ label: "Status", value: view.status_label })
        if (typeof view.source === "string" && view.source.length > 0
                && view.source.length <= 64)
            facts.push({ label: "Read from", value: view.source })
        return facts
    }

    // What this page honestly is: a read-only summary. The page's own settings
    // live in the system Settings app, which remains this shell's one
    // executor for them.
    function pageNote() {
        if (pageFacts().length === 0)
            return "This build has no read-only reading for this page."
        return "Read-only summary. Changes are made in System Settings."
    }

    function showPage() {
        pageShown = pageTargetExists
    }

    function hidePage() {
        pageShown = false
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

    // The same read-only host-status probe Quick Controls reads. It is the
    // compiled mirror of canopy_features/quick_controls/host_status_provider.py,
    // registered on the engine root context before this panel is created (see
    // main.cpp), so no second probe, timer or injected property is needed.
    // Absent is absent: the row keeps its honest "no information" line.
    function hostStatusAdapter() {
        if (typeof canopyHostStatus === "undefined" || canopyHostStatus === null)
            return null
        return typeof canopyHostStatus.view === "function"
                ? canopyHostStatus : null
    }

    // One bounded power sentence, or "" when the host reported nothing (or
    // when the key is not the Power row). The token and the label it published
    // must agree with the shared vocabulary, so a hostile probe cannot rename
    // a state. The percentage is quoted only when it is an exact integer in
    // 0..100; no zero is ever synthesised.
    function hostStateSentence(key) {
        if (key !== "power")
            return ""
        var adapter = hostStatusAdapter()
        if (adapter === null)
            return ""
        var view = null
        try {
            view = adapter.view("power")
        } catch (error) {
            return ""
        }
        if (!view || typeof view !== "object" || view.domain !== "power")
            return ""
        var label = powerStatusLabel(view.status)
        if (label === "" || view.status_label !== label)
            return ""
        var value = view.detail_value
        if (view.detail_kind === "battery" && typeof value === "number"
                && value >= 0 && value <= 100 && Math.floor(value) === value)
            return label + " · " + value + "%"
        return label
    }

    // The badge names what the row is, not what the panel failed to do. A row
    // carrying a real host observation is read-only; every other word comes
    // from rowBadgeText(), the one vocabulary the row's announcement also
    // quotes, so the badge beside the row and the word a screen reader hears
    // can never disagree. readonlyMarker is that vocabulary's spelling of the
    // read-only word.
    readonly property string readonlyMarker: "Read-only"
    function rowBadgeFor(key) {
        if (viewFor(key).readOnly === true)
            return readonlyMarker
        return rowBadgeText(key)
    }

    function allowedValues(key) {
        if (key === "reduced_motion")
            return ["unset", "full", "reduce"]
        if (key === "theme")
            return ["system", "light", "dark"]
        return []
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
        // durable value rather than the last click.
        if (storeRevision < 0)
            return fallbackView(key)
        // Power is an observation, not a preference: the host-status probe has
        // the battery fact, and the vocabulary names it. A row that shows a
        // real state carries readOnly, so its badge says "Read-only" instead
        // of "Unavailable" — the row has no control to be unavailable for.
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
        refreshStore()
        // The target is the panel's subject: a published page opens as the
        // page, not as an index plus a button. A panel with no page target
        // never activates the Loader, so it pays nothing for this surface.
        pageShown = pageTargetExists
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
    // "Network, Read-only, Connected · eth0" from the row itself instead of
    // having to visit the title, the badge and the disclosure separately.
    // The badge and the sentence are read from the row's own bounded view, so
    // this adds no second state source and no second preference store.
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
        return parts.join(", ")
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
            // The page speaks its own name at the top of the card, so the
            // surface is identifiable as the target and not as a generic
            // settings sheet.
            text: settingsPanel.pageShown ? settingsPanel.settingsPageLabel()
                                          : "Settings"
            color: "#2b3e52"
            font.pixelSize: 19
            font.weight: Font.DemiBold
            Accessible.name: text
        }
        Label {
            id: subheading
            anchors.top: heading.bottom
            anchors.topMargin: 3
            anchors.horizontalCenter: parent.horizontalCenter
            width: panel.width - 36
            text: settingsPanel.pageShown
                  ? "Read-only page from the system Settings target"
                  : "Preferences are saved locally; unavailable settings stay disabled"
            color: "#69798b"
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }

        Flickable {
            id: rowsViewport
            // The index and the page share one rectangle: only one of them is
            // on screen, so a hidden page costs no focus stops and a shown
            // page does not shrink the rows.
            visible: !settingsPanel.pageShown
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

                // Return path: the index can go back to the page it was
                // opened on. Invisible (and therefore skipped by this Column)
                // when the host published no page, so a target-less panel
                // keeps its exact row layout.
                Button {
                    id: pageChip
                    objectName: "canopySettingsPageChip"
                    visible: settingsPanel.pageTargetExists
                    width: rowsColumn.width
                    height: 26
                    text: "Show " + settingsPanel.settingsPageLabel() + " page"
                    hoverEnabled: true
                    activeFocusOnTab: true
                    Accessible.name: text
                    Accessible.description: settingsPanel.pageNote()
                    onClicked: settingsPanel.showPage()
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
                        color: pageChip.hovered || pageChip.activeFocus
                               ? "#d7e7f7" : "#eef2f8"
                        border.width: pageChip.activeFocus ? 2 : 1
                        border.color: pageChip.activeFocus
                                      ? focusTheme.accent : "#b7d0dce8"
                    }
                    contentItem: Label {
                        text: pageChip.text
                        color: "#273345"
                        font.pixelSize: 10
                        verticalAlignment: Text.AlignVCenter
                        horizontalAlignment: Text.AlignHCenter
                    }
                }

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
                                        + settingsPanel.rowBadgeFor(
                                              modelData).toLowerCase()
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

        // One target page, in the index's rectangle. A Loader (not a second
        // document and not a second panel): the component lives in this file,
        // is active only while this panel is open and the host published a
        // page, and is hidden — not destroyed — when the user steps back to
        // the index, so returning costs no second build.
        Loader {
            id: pageSurface
            objectName: "canopySettingsPageSurface"
            active: settingsPanel.pageTargetExists
                    && (settingsPanel.opened || settingsPanel.pageBuilt)
            visible: active && settingsPanel.pageShown
            onLoaded: settingsPanel.pageBuilt = true
            anchors.top: subheading.bottom
            anchors.topMargin: 10
            anchors.left: panel.left
            anchors.right: panel.right
            anchors.bottom: message.top
            anchors.bottomMargin: 6
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            sourceComponent: pageComponent
        }

        Component {
            id: pageComponent
            ColumnLayout {
                id: pageColumn
                width: pageSurface.width
                height: pageSurface.height
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Button {
                        id: backButton
                        objectName: "canopySettingsPageBack"
                        Layout.preferredHeight: 24
                        text: "‹ Settings"
                        hoverEnabled: true
                        activeFocusOnTab: true
                        Accessible.name: text
                        Accessible.description: "Returns to the settings index"
                        onClicked: settingsPanel.hidePage()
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
                            color: backButton.hovered || backButton.activeFocus
                                   ? "#d7e7f7" : "#eef2f8"
                            border.width: backButton.activeFocus ? 2 : 1
                            border.color: backButton.activeFocus
                                          ? focusTheme.accent : "#b7d0dce8"
                        }
                        contentItem: Label {
                            text: backButton.text
                            color: "#273345"
                            font.pixelSize: 10
                            verticalAlignment: Text.AlignVCenter
                            horizontalAlignment: Text.AlignHCenter
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Label {
                            objectName: "canopySettingsPageTitle"
                            Layout.fillWidth: true
                            text: settingsPanel.settingsPageLabel()
                            color: "#273345"
                            font.pixelSize: 14
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                            Accessible.name: text + " page"
                        }
                        Label {
                            objectName: "canopySettingsPageModule"
                            Layout.fillWidth: true
                            text: settingsPanel.pageModule()
                            color: "#69798b"
                            font.pixelSize: 10
                            elide: Text.ElideRight
                            Accessible.name: text
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    color: "#d5e1ec"
                }

                // One row per fact this build can honestly quote. A page with
                // no reading draws no rows and says so in the note below.
                Repeater {
                    model: settingsPanel.pageFacts()
                    delegate: RowLayout {
                        id: factRow
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 8
                        Accessible.name: factRow.modelData.label + ", "
                                         + factRow.modelData.value
                        Label {
                            Layout.preferredWidth: 90
                            text: factRow.modelData.label
                            color: "#69798b"
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                        Label {
                            objectName: "canopySettingsPageFact"
                            Layout.fillWidth: true
                            text: factRow.modelData.value
                            color: "#273345"
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                    }
                }

                Label {
                    objectName: "canopySettingsPageNote"
                    Layout.fillWidth: true
                    text: settingsPanel.pageNote()
                    color: "#69798b"
                    font.pixelSize: 10
                    wrapMode: Text.WordWrap
                    Accessible.name: text
                }

                Item { Layout.fillHeight: true }

                Button {
                    id: pageAction
                    objectName: "canopySettingsPageAction"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 26
                    text: "Open " + settingsPanel.settingsPageLabel()
                          + " in System Settings"
                    enabled: settingsPanel.bridgeReady()
                    hoverEnabled: true
                    activeFocusOnTab: true
                    Accessible.name: text
                    Accessible.description: enabled
                            ? "Starts the system Settings app on this page"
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
                        color: pageAction.enabled
                               && (pageAction.hovered || pageAction.activeFocus)
                               ? "#d7e7f7" : "#eef2f8"
                        border.width: pageAction.activeFocus ? 2 : 1
                        border.color: pageAction.activeFocus
                                      ? focusTheme.accent : "#b7d0dce8"
                    }
                    contentItem: Label {
                        text: pageAction.text
                        color: pageAction.enabled ? "#273345" : "#69798b"
                        font.pixelSize: 11
                        verticalAlignment: Text.AlignVCenter
                        horizontalAlignment: Text.AlignHCenter
                        elide: Text.ElideRight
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
            // The page carries its own, target-named action; two buttons that
            // start the same process on the same page would be a second route
            // to one fact.
            visible: !settingsPanel.pageShown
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
