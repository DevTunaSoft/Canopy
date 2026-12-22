import QtQuick
import QtQuick.Controls

// Classic's opt-in application catalogue. Native launch goes through the
// host-owned GIO bridge; no copied launch code, network or added art assets.
FocusScope {
    id: launcher
    objectName: "canopyApplicationLauncher"
    property bool approvedMode: false
    // Experimental optical corrections belong ONLY to this overlay.
    // The established dock uses image://canopy-dock/ and is never reframed.
    property bool framingReviewMode: false
    property bool opened: false
    property alias searchQuery: searchField.text
    property string selectionMessage: ""
    // One user-facing action hint for every refused launch: dock bridges,
    // launcher choices and the Files footer compose their text through this
    // same QML boundary. No colour, icon, geometry or dock behaviour changes.
    readonly property string retryHint: "Check availability, then try again"
    // Fixed launcher grid arithmetic. Pure function: item count, available
    // width and tile size in; rows, columns and the last-row offset out. It
    // reads no live object, so the same inputs always produce the same layout
    // and a test can pin every branch. The column count stays the frozen
    // responsive contract (3 under 470 px, otherwise 4); every tile keeps one
    // size, rows span the full width and a short last row is centred under
    // them instead of being left-aligned.
    readonly property int launcherTileWidth: 193
    function gridMetrics(itemCount, containerWidth, tileWidth) {
        var count = Math.floor(itemCount)
        if (!isFinite(count) || count < 0)
            count = 0
        var width = Math.floor(containerWidth)
        if (!isFinite(width) || width < 0)
            width = 0
        var tile = Math.floor(tileWidth)
        if (!isFinite(tile) || tile < 1)
            tile = 1
        var columns = width < 470 ? 3 : 4
        // Tiles never grow past the approved size; they only shrink to fit.
        var cellWidth = Math.min(tile, width / columns)
        var rows = count === 0 ? 0 : Math.ceil(count / columns)
        var lastRowCount = count === 0 ? 0 : count - (rows - 1) * columns
        var lastRowOffset = count === 0 ? 0
                : (columns - lastRowCount) * cellWidth / 2
        return {
            columns: columns,
            rows: rows,
            lastRowCount: lastRowCount,
            lastRowOffset: lastRowOffset,
            cellWidth: cellWidth
        }
    }

    function feedback(message) {
        if (typeof message !== "string" || message.length === 0)
            return ""
        // Success notices are not failures and keep their wording.
        if (message.indexOf("Opened ") === 0)
            return message
        return message + " · " + launcher.retryHint
    }
    // Real XDG catalogue. The compiled host always registers
    // canopyLauncherCatalog, so its presence marks a host process; standalone
    // QML probes load this file without it and keep the fixed fixture the
    // grid-rule tests pin. The compiled self-test paths (--self-test*) also
    // stay on the fixture so their counts never depend on installed apps.
    // The backend is created from a string because a probe without the
    // Canopy.Classic module must still compile this file.
    property var launcherDiscovery: null
    readonly property bool discoveryActive: launcherDiscovery !== null
        && launcherDiscovery.active
    // The host's own launch permission, the same gate the dock bridges use.
    // Read through typeof so a standalone QML probe without the context
    // property still loads this file.
    readonly property bool systemLaunchApproved:
        typeof canopySystemLaunchEnabled !== "undefined"
        && canopySystemLaunchEnabled === true
    // The dock bridge is host-owned; a probe may load this file without it.
    readonly property bool nativeLauncherPresent:
        typeof canopySystemLauncher !== "undefined"
    readonly property bool launchInProgress: launcher.launcherDiscovery !== null
        && launcher.launcherDiscovery.launching
    // Opt-in startup attribution. canopyStartupClock exists only when the
    // compiled host is run with CANOPY_STARTUP_TIMING; otherwise this is one
    // boolean test and nothing is printed.
    function startupMark(name) {
        if (typeof canopyStartupClock !== "undefined" && canopyStartupClock.enabled)
            canopyStartupClock.mark(name)
    }
    function startApplicationDiscovery() {
        if (typeof canopyLauncherCatalog === "undefined"
                || canopyLauncherCatalog.active)
            return
        var args = Qt.application.arguments
        for (var i = 0; i < args.length; ++i) {
            if (args[i].indexOf("--self-test") === 0)
                return
        }
        try {
            launcherDiscovery = Qt.createQmlObject(
                "import Canopy.Classic 1.0; LauncherBackend {}",
                launcher, "canopyLauncherDiscovery")
            launcherDiscovery.launchEnabled = launcher.systemLaunchApproved
            // The XDG scan is synchronous. These two marks bound it exactly so
            // the startup log can say how much of engine.load it accounts for.
            startupMark("launcher_discovery_start")
            launcherDiscovery.refresh([])
            startupMark("launcher_discovery_done")
            if (typeof canopyStartupClock !== "undefined"
                    && canopyStartupClock.enabled)
                canopyStartupClock.count("launcher_entries",
                                         launcherDiscovery.count)
        } catch (error) {
            console.warn("CANOPY_LAUNCHER_DISCOVERY_UNAVAILABLE: " + error)
            launcherDiscovery = null
        }
    }
    Component.onCompleted: {
        launcher.startupMark("launcher")
    }
    readonly property string visibleStatus: {
        const hinted = launcher.feedback(launcher.selectionMessage)
        if (hinted.length > 0)
            return hinted
        if (launcher.catalogueEmpty)
            return launcher.launcherDiscovery.emptyMessage
        if (launcher.filteredCount === 0)
            return "No matching applications"
        return canopySystemLaunchEnabled
            ? "Select an installed application to launch"
            : "Files opens the in-preview window · native launch is opt-in"
    }
    // Bounded, case-insensitive search. Empty input is explicit catalogue
    // browsing; oversized or malformed input fails closed with no matches.
    // LauncherModel.h applies the same bounds and selection rules to host
    // callers. No colour, icon, geometry or dock behaviour changes here.
    property int maxQueryChars: 128
    property int maxNameChars: 256
    readonly property string queryState: {
        if (typeof searchField.text !== "string" ||
            searchField.text.length > maxQueryChars ||
            /[\x00-\x1f\x7f]/.test(searchField.text))
            return "rejected"
        if (searchField.text.trim().length === 0)
            return "browse"
        return "search"
    }
    readonly property string searchKey: queryState === "search"
        ? searchField.text.trim().toLowerCase() : ""
    // Opt-in desktop-entry catalogue from the compiled host. Without the
    // explicit CLI flag, or when the host rejected the snapshot, the approved
    // eight-item order below is used unchanged: no visual or geometry change.
    readonly property var applications: {
        if (typeof canopyLauncherCatalog !== "undefined" && canopyLauncherCatalog
                && canopyLauncherCatalog.active)
            return canopyLauncherCatalog.applications()
        if (launcher.discoveryActive)
            return launcher.launcherDiscovery.applications
        return approvedMode
            ? [
                { title: "Browser" }, { title: "Mail" },
                { title: "Files" }, { title: "Calendar" },
                { title: "Photos" }, { title: "Music" },
                { title: "Terminal" }, { title: "Settings" }
              ]
            : [
                { title: "Files" }, { title: "Browser" },
                { title: "Settings" }, { title: "Photos" },
                { title: "Terminal" }, { title: "Trash" }
              ]
    }
    // Bundled icon names. The resource bundle ships exactly these six SVGs
    // under assets/icons/ (prototype/classic/CMakeLists.txt), and the
    // catalogue is not closed: with the system-apps bridge it holds whatever
    // desktop entries the host installed ("System Settings", "Startup Disk
    // Creator", ...). A URL built from a title alone therefore asks qrc for a
    // file that was never bundled, and Qt draws a blank tile with a "Cannot
    // open" warning. Only a name in this list may become a qrc URL; every
    // other title renders without artwork, which is what a failed load drew
    // anyway, minus the failed load. tests/test_c100_qrc_asset_references.py
    // gates this list against the bundle, and every reference built from it.
    readonly property var bundledIconNames: [
        "browser", "files", "photos", "settings", "terminal", "trash"
    ]
    // Titles that deliberately reuse a bundled glyph. "System Settings" is
    // the same surface as the dock's Settings tile, so it shows the already
    // approved settings.svg instead of a second, unapproved mark. No artwork
    // is invented here: every value must also appear in bundledIconNames.
    readonly property var bundledIconAliases: ({
        "system settings": "settings"
    })
    function bundledIconUrl(title) {
        var key = String(title).toLowerCase()
        if (bundledIconAliases[key] !== undefined)
            key = bundledIconAliases[key]
        if (bundledIconNames.indexOf(key) < 0)
            return ""
        // Browser deliberately uses the installed Firefox icon, not a custom
        // or Elementary stand-in. The byte is copied verbatim from the guest's
        // firefox package; provenance is in assets/upstream/installed-browser.
        if (key === "browser")
            return "qrc:/Canopy/Classic/assets/icons/browser-installed.png"
        return "qrc:/Canopy/Classic/assets/icons/" + key + ".svg"
    }
    // Match tiers. These are the three tiers LauncherModel::filter() uses in
    // LauncherModel.h: 3 the title is the query, 2 the title starts with it,
    // 1 the title merely contains it. 0 means "not a match".
    //
    // The overlay used to keep every match in catalogue order, so typing an
    // application's exact name and pressing Enter launched whichever earlier
    // entry happened to contain that name as a substring: with
    // "Terminal Emulator" ahead of "Term", the query "term" selected
    // "Terminal Emulator". Enter launches filteredApps[0] (through
    // selectedName()), so the order is the launch decision - it has to be the
    // ranked order the model already computes, not the catalogue's.
    readonly property int matchExact: 3
    readonly property int matchPrefix: 2
    readonly property int matchSubstring: 1
    function matchScore(title, key) {
        if (typeof title !== "string" || title.length === 0
                || title.length > maxNameChars || key.length === 0)
            return 0
        var folded = title.toLowerCase()
        if (folded === key)
            return matchExact
        if (folded.indexOf(key) === 0)
            return matchPrefix
        if (folded.indexOf(key) >= 0)
            return matchSubstring
        return 0
    }
    // Same tiers, same tie-break: within a tier the catalogue order is kept
    // (stable, index ascending), which is what LauncherModel::filter()'s
    // stable_sort on score alone does. buckets[i] holds tier i+1 in catalogue
    // order, and the three are concatenated best tier first.
    // tests/test_classic_launcher_search_ranking_parity.py pins this order and
    // LauncherModel::filter()'s to each other over one shared query table, so
    // the two cannot drift apart again.
    readonly property var filteredApps: {
        if (queryState === "browse") return applications.slice()
        if (queryState !== "search") return []
        // The compiled host exposes the Rust kernel as a bridge call. The
        // typeof guard keeps standalone/probe loading working; the tier
        // arithmetic below stays for OFF builds and fail-closed answers until
        // all four fold conditions are met.
        if (typeof canopyLauncherCatalog !== "undefined" && canopyLauncherCatalog
                && typeof canopyLauncherCatalog.rank === "function") {
            var names = []
            for (var r = 0; r < applications.length; ++r) {
                var candidate = applications[r]
                if (!candidate || typeof candidate.title !== "string")
                    continue
                names.push(candidate.title)
            }
            var ranked = canopyLauncherCatalog.rank(searchKey, names)
            if (ranked && ranked.length > 0) {
                var rows = []
                for (var k = 0; k < ranked.length; ++k) {
                    var at = names.indexOf(ranked[k])
                    if (at >= 0) rows.push(applications[at])
                }
                if (rows.length > 0)
                    return rows
            }
        }
        var buckets = [[], [], []]
        for (var i = 0; i < applications.length; ++i) {
            var app = applications[i]
            if (!app)
                continue
            var score = launcher.matchScore(app.title, searchKey)
            if (score > 0)
                buckets[matchExact - score].push(app)
        }
        return buckets[0].concat(buckets[1], buckets[2])
    }
    readonly property int catalogCount: applications.length
    readonly property int filteredCount: filteredApps.length
    // Discovery succeeded but the machine has no usable application: one
    // status line replaces the grid rather than an empty grid.
    readonly property bool catalogueEmpty: queryState === "browse"
        && catalogCount === 0 && launcher.discoveryActive
    readonly property string resultCountText: queryState === "rejected"
        ? "Search input rejected · no results"
        : queryState === "browse"
        ? (filteredCount === 1 ? "1 application" : filteredCount + " applications")
        : filteredCount === 0 ? "No matching applications"
        : filteredCount === 1 ? "1 matching application"
        : filteredCount + " matching applications"
    // Keyboard focus always names the result at selectedIndex. A query change
    // resets it to the first result; invalid indices fail closed to -1.
    property int selectedIndex: -1
    onSearchKeyChanged: launcher.resetSelection()
    onQueryStateChanged: launcher.resetSelection()
    function resetSelection() {
        selectedIndex = filteredCount > 0 ? 0 : -1
        if (grid && filteredCount > 0) grid.currentIndex = 0
    }
    function selectIndex(index) {
        if (index < 0 || index >= filteredCount) {
            selectedIndex = -1
            return false
        }
        selectedIndex = index
        return true
    }
    function selectedName() {
        return selectedIndex >= 0 && selectedIndex < filteredCount
            ? filteredApps[selectedIndex].title : ""
    }
    function moveSelection(delta) {
        if (filteredCount === 0) return false
        var next = Math.max(0, Math.min(selectedIndex + delta, filteredCount - 1))
        grid.currentIndex = next
        return selectIndex(next)
    }
    // Availability comes from the host bridge, never from a local guess.
    signal applicationSelected(string applicationName)

    // The launcher's own answer for this label. Nothing here is inferred from
    // a boolean: canLaunch() is false for "not installed", "launching is off"
    // and "no desktop-entry support", and a sentence composed from it cannot
    // tell those apart - which is how a tile once said "not installed" for an
    // installed program and "could not be launched" for one never handed to
    // GIO. An older host without the refusal() probe answers "" and the panel
    // falls back to the one true statement it can make: no bridge is connected.
    function refusalToken(name) {
        if (typeof canopySystemLauncher === "undefined" || !canopySystemLauncher
                || typeof canopySystemLauncher.refusal !== "function")
            return ""
        var token = canopySystemLauncher.refusal(name)
        return typeof token === "string" ? token : ""
    }

    // One visible sentence per refusal, each naming the condition the launcher
    // actually reported.
    function launchRefusalLine(name) {
        switch (refusalToken(name)) {
        case "not-installed":
            return name + " is not installed on this system"
        case "hidden":
            // The entry exists; the session excludes it. Claiming absence here
            // would be false about the machine.
            return name + " is present but hidden from this session"
        case "disabled":
            return name + " cannot be launched: system app launching is off in this session"
        case "unsupported":
            return name + " cannot be launched: this build has no desktop entry support"
        case "available":
            // A candidate exists and the start attempt is what failed.
            return name + " could not be launched"
        }
        return name + " is not connected in this preview"
    }

    // Spoken form of the same answer, for the tile's own announcement.
    function launchRefusalDescription(name) {
        switch (refusalToken(name)) {
        case "available":
            return "Launches with the system application bridge"
        case "not-installed":
            return "Not installed on this system"
        case "hidden":
            return "Present but hidden from this session"
        case "disabled":
            return "Cannot launch: system app launching is off in this session"
        case "unsupported":
            return "Cannot launch: this build has no desktop entry support"
        }
        return "No system application bridge in this preview"
    }

    // ---- Explicit overlay focus stack ------------------------------------
    // Escape precedence, topmost first: menu, launcher, quick controls,
    // settings, notifications. One owner is held by one shared stack
    // object, so focus is decided by this state, never by z-order.
    readonly property string overlayId: "launcher"
    readonly property int escapePrecedence: 2
    property Item previousFocusItem: null
    property bool siblingWatchConnected: false

    // Observable handoff: one line per state change, so the acceptance log can
    // tell "closed because a peer opened" from "never opened". The host
    // connects this signal for every overlay that declares it and appends the
    // rank from classicOverlayOrder(); a panel never passes a rank itself.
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

    function closeUnownedOverlays() {
        var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
        if (quick && quick !== launcher && quick.opened === true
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
            if (quick.opened && launcher.opened)
                launcher.dismissLauncher()
        })
    }

    function collectFocusTargets(item, out) {
        if (!item)
            return out
        if (item !== launcher && item.visible === true && item.enabled === true
                && item.activeFocusOnTab === true)
            out.push(item)
        var children = item.children || []
        for (var i = 0; i < children.length; ++i)
            collectFocusTargets(children[i], out)
        return out
    }

    function focusTargets() {
        return collectFocusTargets(launcher, [])
    }

    function focusFirst() {
        var targets = focusTargets()
        if (targets.length > 0)
            targets[0].forceActiveFocus()
        else
            launcher.forceActiveFocus()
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
                launcher.dismissLauncher()
            }
            stack.meta[overlayId] = { open: true }
            stack.owner = overlayId
        }
        closeUnownedOverlays()
        previousFocusItem = Window.window ? Window.window.activeFocusItem : null
        opened = true
        focusFirst()
        overlayStackEvent("open", overlayId, "")
        watchSiblingOverlays()
    }

    function releaseOverlayFocus() {
        var stack = overlayStack()
        if (stack) {
            delete stack.handlers[overlayId]
            delete stack.meta[overlayId]
            if (stack.owner === overlayId)
                stack.owner = ""
        }
        if (previousFocusItem && previousFocusItem.visible === true
                && previousFocusItem.enabled === true)
            previousFocusItem.forceActiveFocus()
        previousFocusItem = null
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
            launcher.dismissLauncher("topmost")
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
        if (launcher.opened) {
            launcher.dismissLauncher("topmost")
            return true
        }
        return false
    }

    visible: opened
    focus: opened
    Keys.onEscapePressed: launcher.closeLauncher()
    Keys.onTabPressed: function(event) {
        launcher.focusCycleNext()
        event.accepted = true
    }
    Keys.onBacktabPressed: function(event) {
        launcher.focusCyclePrevious()
        event.accepted = true
    }

    function openLauncher() {
        searchField.text = ""
        selectionMessage = ""
        // First open pays the one bounded XDG scan. It used to run in
        // Component.onCompleted, inside engine.load, so every desktop entry
        // delayed the first frame although the launcher starts hidden. The
        // scan itself is unchanged; only its moment moved.
        launcher.startApplicationDiscovery()
        launcher.claimOverlayFocus()
    }
    function closeLauncher() {
        return launcher.closeTopmostOverlay()
    }
    // One close, one event. The reason names the trigger: "topmost" when
    // Escape reached this overlay, "peer" when an overlay opened above it.
    function dismissLauncher(reason) {
        if (!opened)
            return
        if (reason === undefined)
            reason = "peer"
        opened = false
        searchField.text = ""
        overlayStackEvent("close", overlayId, reason)
        launcher.releaseOverlayFocus()
    }
    function toggleLauncher() {
        if (opened) closeLauncher()
        else openLauncher()
    }
    // One discovered tile: the compiled backend owns the gate and the single
    // spawn. A refusal publishes a bounded reason in the footer; a success
    // closes the launcher. Never a silent nothing.
    function launchDiscovered(app) {
        if (!launcher.discoveryActive || launcher.launchInProgress)
            return false
        if (launcher.launcherDiscovery.launch(app.appId)) {
            launcher.closeLauncher()
            return true
        }
        var reason = launcher.launcherDiscovery.launchMessage
        launcher.selectionMessage = reason.length > 0
                ? reason : app.title + " could not be launched"
        return false
    }
    function chooseAt(index) {
        if (index < 0 || index >= launcher.filteredCount)
            return false
        return launcher.choose(launcher.filteredApps[index])
    }
    // `target` is either one discovered catalogue row or a fixed fixture title.
    function choose(target) {
        if (typeof target === "object" && target !== null
                && typeof target.appId === "string") {
            if (launcher.launchDiscovered(target))
                return true
            if (launcher.discoveryActive)
                return false
        }
        var name = typeof target === "string" ? target
                : target !== null && typeof target === "object"
                  ? target.title : ""
        if (typeof name !== "string" || name.length === 0)
            return false
        // Opt-in native launch runs first. A failed launch never claims success.
        if (launcher.nativeLauncherPresent
                && canopySystemLaunchEnabled && canopySystemLauncher.launch(name)) {
            closeLauncher()
            return true
        }
        applicationSelected(name)
        if (name === "Files") {
            closeLauncher()
            return true
        }
        // Distinguish an installed app that failed from one not present, and
        // both from a launcher that never ran: the host answers which it is.
        selectionMessage = launchRefusalLine(name)
        return false
    }

    Rectangle {
        anchors.fill: parent
        color: "#690d1a2b"
        MouseArea {
            anchors.fill: parent
            onClicked: launcher.closeLauncher()
        }
    }

    Rectangle {
        id: panel
        objectName: "canopyLauncherPanel"
        width: Math.min(parent.width - 42, 814)
        height: Math.min(parent.height - 106, 465)
        anchors.centerIn: parent
        radius: 22
        color: "#f3f8fc"
        border.width: 1
        border.color: "#b7d0dce8"
        clip: true

        Label {
            id: heading
            anchors.top: parent.top
            anchors.topMargin: 20
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Applications"
            color: "#2b3e52"
            font.pixelSize: 19
            font.weight: Font.DemiBold
        }
        TextField {
            id: searchField
            objectName: "canopyLauncherSearch"
            anchors.top: heading.bottom
            anchors.topMargin: 16
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(parent.width - 42, 590)
            height: 42
            placeholderText: "Find an application"
            font.pixelSize: 15
            color: "#263a4f"
            selectByMouse: true
            activeFocusOnTab: true
            Accessible.name: "Search available preview applications"
            Accessible.description: launcher.resultCountText +
                ". Use Up and Down to select, Enter to open"
            background: Rectangle {
                radius: 12
                color: "#ffffff"
                border.width: searchField.activeFocus ? 2 : 1
                border.color: searchField.activeFocus ? focusTheme.accent : "#cad7e2"
            }
            Keys.onEscapePressed: launcher.closeLauncher()
            Keys.onTabPressed: function(event) {
                launcher.focusCycleNext()
                event.accepted = true
            }
            Keys.onBacktabPressed: function(event) {
                launcher.focusCyclePrevious()
                event.accepted = true
            }
            Keys.onDownPressed: {
                if (grid.count > 0) {
                    grid.currentIndex = 0
                    launcher.selectIndex(0)
                    grid.forceActiveFocus()
                }
            }
            Keys.onReturnPressed: {
                var name = launcher.selectedName()
                if (name.length > 0)
                    launcher.chooseAt(launcher.selectedIndex)
            }
        }
        // Real grid: one fixed column count from the available width, one tile
        // size, and an explicitly offset last row. Tiles stay top-aligned in
        // the grid area so their positions are deterministic.
        Item {
            id: grid
            objectName: "canopyLauncherGrid"
            anchors.top: searchField.bottom
            anchors.topMargin: 16
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: keyHints.top
            anchors.leftMargin: 21
            anchors.rightMargin: 21
            anchors.bottomMargin: 6
            clip: true
            activeFocusOnTab: true
            Rectangle {
                objectName: "canopyLauncherGridFocusRing"
                anchors.fill: parent
                color: "transparent"
                radius: 10
                border.width: grid.activeFocus ? 2 : 0
                border.color: focusTheme.accent
            }
            // A focus stop on a bare Item has no implicit role. This grid is
            // the container the arrow keys move through, so it states that it
            // groups the results instead of being announced as an untyped
            // client. The name is the visible caption the panel shows.
            Accessible.role: Accessible.Grouping
            Accessible.name: "Application results"
            Accessible.description: launcher.resultCountText
            readonly property var metrics: launcher.gridMetrics(
                launcher.filteredCount, width, launcher.launcherTileWidth)
            readonly property int columns: metrics.columns
            readonly property int cellWidth: metrics.cellWidth
            readonly property int cellHeight: panel.height < 410 ? 98 : 116
            readonly property int count: launcher.filteredCount
            // Same keyboard contract the previous view exposed: arrows stop
            // at the ends unless wrapping is on.
            readonly property bool keyNavigationWraps: true
            property int currentIndex: -1
            onCurrentIndexChanged: launcher.selectIndex(currentIndex)
            // A model change clamps the selection exactly like the previous
            // view did: no selection when empty, otherwise the first result.
            onCountChanged: {
                if (count === 0)
                    currentIndex = -1
                else if (currentIndex < 0 || currentIndex >= count)
                    currentIndex = 0
            }
            Item {
                objectName: "canopyLauncherGridSurface"
                visible: !launcher.catalogueEmpty
                width: grid.columns * grid.cellWidth
                height: grid.metrics.rows * grid.cellHeight
                anchors.horizontalCenter: parent.horizontalCenter
                Repeater {
                    model: launcher.filteredApps
                    delegate: Button {
                        id: appButton
                        objectName: "canopyLauncherAppButton"
                        required property var modelData
                        required property int index
                        readonly property int column: index % grid.columns
                        readonly property int row: Math.floor(index / grid.columns)
                        width: grid.cellWidth
                        height: grid.cellHeight
                        // The last row is shifted by exactly half of its empty
                        // trailing columns, so a short row is centred under
                        // the full rows instead of hanging from the left.
                        x: column * grid.cellWidth + (row === grid.metrics.rows - 1
                                                      ? grid.metrics.lastRowOffset : 0)
                        y: row * grid.cellHeight
                        padding: 0
                        hoverEnabled: true
                        activeFocusOnTab: true
                        Accessible.name: "Select " + modelData.title
                        Accessible.description: launcher.launchRefusalDescription(modelData.title)
                        ToolTip.visible: hovered
                        ToolTip.text: modelData.title
                        onClicked: launcher.choose(modelData)
                        Keys.onTabPressed: function(event) {
                            launcher.focusCycleNext()
                            event.accepted = true
                        }
                        Keys.onBacktabPressed: function(event) {
                            launcher.focusCyclePrevious()
                            event.accepted = true
                        }
                        background: Rectangle {
                            anchors.margins: 4
                            radius: 15
                            // Hover previews; keyboard focus and grid selection share
                            // the already-approved focus accent so the active tile is
                            // unmistakable without introducing a new colour.
                            color: appButton.hovered || appButton.activeFocus ||
                                   (grid.activeFocus && grid.currentIndex === appButton.index)
                                   ? "#dceaf5" : "transparent"
                            border.width: appButton.activeFocus ||
                                          (grid.activeFocus && grid.currentIndex === appButton.index)
                                          ? 2 : 0
                            border.color: focusTheme.accent
                        }
                        contentItem: Column {
                            anchors.centerIn: parent
                            spacing: 7
                            Image {
                                objectName: "canopyLauncherIcon"
                                readonly property bool imageReady: status === Image.Ready
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: 54
                                height: 54
                                source: launcher.approvedMode
                                        ? (launcher.framingReviewMode
                                           ? "image://canopy-launcher-review/"
                                           : "image://canopy-dock/") + appButton.modelData.title.toLowerCase()
                                        : launcher.bundledIconUrl(
                                              appButton.modelData.title)
                                sourceSize: Qt.size(192, 192)
                                fillMode: Image.PreserveAspectFit
                                asynchronous: false
                                smooth: true
                                cache: true
                            }
                            Label {
                                width: appButton.width - 8
                                text: appButton.modelData.title
                                color: "#2c4055"
                                font.pixelSize: 13
                                font.weight: Font.Medium
                                horizontalAlignment: Text.AlignHCenter
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
            Keys.onLeftPressed: {
                if (currentIndex > 0)
                    currentIndex = currentIndex - 1
                else if (keyNavigationWraps && count > 0)
                    currentIndex = count - 1
            }
            Keys.onRightPressed: {
                if (currentIndex >= 0 && currentIndex < count - 1)
                    currentIndex = currentIndex + 1
                else if (keyNavigationWraps && count > 0)
                    currentIndex = 0
            }
            Keys.onDownPressed: {
                if (count === 0)
                    return
                var below = currentIndex + columns
                currentIndex = currentIndex < 0 ? 0
                        : below < count ? below
                        : keyNavigationWraps ? 0 : count - 1
            }
            Keys.onEscapePressed: launcher.closeLauncher()
            Keys.onReturnPressed: {
                if (launcher.selectIndex(currentIndex)) {
                    var name = launcher.selectedName()
                    if (name.length > 0)
                        launcher.chooseAt(launcher.selectedIndex)
                }
            }
            Keys.onUpPressed: {
                if (currentIndex < grid.columns)
                    searchField.forceActiveFocus()
                else
                    currentIndex = Math.max(0, currentIndex - grid.columns)
            }
            Keys.onTabPressed: function(event) {
                launcher.focusCycleNext()
                event.accepted = true
            }
            Keys.onBacktabPressed: function(event) {
                launcher.focusCyclePrevious()
                event.accepted = true
            }
        }
        // Static, single-line discoverability strip. Reuses the status colour
        // and the existing middle-dot separator; no timer, effect or artwork.
        Label {
            id: keyHints
            objectName: "canopyLauncherKeyHints"
            anchors.bottom: footer.top
            anchors.bottomMargin: 3
            anchors.horizontalCenter: parent.horizontalCenter
            width: parent.width - 36
            height: 16
            text: "Up/Down select · Enter open · Esc close"
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            color: "#657b90"
            font.pixelSize: 11
            Accessible.name: "Launcher keyboard shortcuts: " + text
        }
        Label {
            id: footer
            objectName: "canopyLauncherStatus"
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 16
            anchors.horizontalCenter: parent.horizontalCenter
            width: parent.width - 36
            height: 20
            text: launcher.visibleStatus
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            color: "#657b90"
            font.pixelSize: 11
            Accessible.name: text
            Accessible.description: launcher.resultCountText
            Accessible.role: Accessible.AlertMessage
            Accessible.ignored: footer.text === ""
            // A11Y-ANNOUNCE-BEGIN
            property bool a11yAnnounceReady: false
            Component.onCompleted: a11yAnnounceReady = true
            onTextChanged: function(text) {
                if (text === "" || !a11yAnnounceReady)
                    return;
                if (canopyStatusAnnouncer.nativeAnnounceAvailable)
                    Accessible.announce(text, Accessible.Assertive);
                else
                    canopyStatusAnnouncer.announce(footer, text);
            }
            // A11Y-ANNOUNCE-END
        }
    }
}
