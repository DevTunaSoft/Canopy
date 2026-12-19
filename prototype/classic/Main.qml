import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    width: 1200
    height: 750
    minimumWidth: 720
    minimumHeight: 480
    visible: true
    title: "Canopy Classic — Technology Spike"
    color: "#eef2f8"

    Theme { id: canopyTheme; Component.onCompleted: root.startupMark("theme") }
    readonly property bool compactLayout: width < 900
    // One gutter value for every top-bar menu button. Width and height are
    // derived from the rendered label plus this gutter on both sides, so the
    // bar cannot drift into uneven gaps between differently sized words.
    readonly property int menuButtonGutter: 6
    readonly property bool approvedAssetsActive: canopyApprovedMode
    // Trusted host flag for the explicit owner-icons preview. It is false at
    // every default startup; approved QML geometry and colours stay frozen.
    readonly property bool ownerIconsPreviewActive: typeof canopyOwnerIconsPreview !== "undefined" && canopyOwnerIconsPreview
    // Opt-in startup attribution. The compiled host publishes
    // canopyStartupClock only when CANOPY_STARTUP_TIMING is in the
    // environment; every mark below is then stamped on that one monotonic
    // clock. Absent, startupTiming is false and each mark is one boolean test,
    // so the resting composition is byte-for-byte the one that shipped.
    readonly property bool startupTiming: typeof canopyStartupClock !== "undefined"
        && canopyStartupClock.enabled
    function startupMark(name) {
        if (startupTiming)
            canopyStartupClock.mark(name)
    }
    // Keep the resting desktop composition unchanged until explicitly opened.
    Shortcut {
        sequence: "Ctrl+Space"
        onActivated: appLauncher.toggleLauncher()
    }

    // Original static artwork; no rotating placeholder rectangles.
    Wallpaper { anchors.fill: parent; Component.onCompleted: root.startupMark("wallpaper") }

    // Default desktop image is the SHA-locked approved alpine master.
    // The exact PNG is compiled into the binary by qt_add_resources, so an
    // installed executable needs no CWD path or separate asset install rule.
    // The host may still override it with a separately validated
    // --landscape-wallpaper; only one Image is ever decoded.
    // tools/check_wallpaper.py enforces the exact approved bytes.
    // The host resolves this path from the executable's own location, so the
    // wallpaper does not depend on the caller's working directory; the
    // historical repo-root-relative path stays only as the final fallback
    // for an uncompiled source-tree preview.
    readonly property string approvedMasterWallpaperQrcUrl:
        "qrc:/Canopy/Classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png"
    readonly property string approvedMasterWallpaperUrl: {
        if (typeof canopyApprovedMasterWallpaperUrl !== "undefined"
                && canopyApprovedMasterWallpaperUrl.length > 0)
            return canopyApprovedMasterWallpaperUrl
        const waveUrl = canopyApprovedWallpaperUrl.toString()
        const separator = waveUrl.lastIndexOf('/')
        if (canopyApprovedMode && separator >= 0)
            return waveUrl.substring(0, separator + 1) + "Canopy_Classic_Master_Wallpaper_1920x1080.png"
        // Compiled Main.qml resolves against qrc:; an uncompiled source
        // preview uses the CWD-relative file URL naming the same master.
        const compiled = Qt.resolvedUrl("Main.qml").toString().startsWith("qrc:")
        return compiled
            ? approvedMasterWallpaperQrcUrl
            : "file:prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png"
    }
    Component.onCompleted: {
        root.startupMark("qml_root")
        let wallpaperItem = null
        for (let i = 0; i < contentItem.children.length; ++i) {
            if (contentItem.children[i].objectName === "canopyWallpaper") {
                wallpaperItem = contentItem.children[i]
                break
            }
        }
        if (!wallpaperItem) {
            console.error("CANOPY_WALLPAPER_FAIL: wallpaper component missing")
            return
        }
        for (let i = 0; i < wallpaperItem.children.length; ++i) {
            const child = wallpaperItem.children[i]
            if (child.objectName === "canopyWallpaperImage") {
                child.source = Qt.binding(function() {
                    return canopyLandscapeWallpaperUrl.length > 0
                        ? canopyLandscapeWallpaperUrl
                        : approvedMasterWallpaperUrl
                })
                return
            }
        }
        console.error("CANOPY_WALLPAPER_FAIL: wallpaper image missing")
    }

    // The Files window owns navigation state. Main only shows it and forwards
    // menu requests through its explicit interface. Geometry stays unchanged.
    PreviewWindow {
        id: filesPreview
        Component.onCompleted: root.startupMark("preview")
        width: Math.min(root.width - 72, Math.max(780, root.width * 0.56))
        height: Math.min(root.height - canopyTheme.barHeight - 166, Math.max(420, root.height * 0.56))
        x: Math.max(24, (root.width - width) / 2)
        y: canopyTheme.barHeight + Math.max(30, (root.height - canopyTheme.barHeight - canopyTheme.dockSize - height) / 2 - 10)
        onClosed: filesPreview.visible = false
    }

    ShellMenuBar {
        id: shellMenus
        Component.onCompleted: root.startupMark("menuBar")
        filesWindow: filesPreview
        onShowLauncherRequested: appLauncher.openLauncher()
        onAboutRequested: aboutPopup.open()
    }

    // Tooltips are separate always-on-top windows and outlive the hover that
    // showed them. Hide the window-level tooltip as an overlay opens so it
    // cannot keep painting over the surface the click just produced.
    Connections {
        target: appLauncher
        function onVisibleChanged() {
            if (appLauncher.visible)
                shellMenus.dismissToolTip()
        }
    }
    Connections {
        target: notificationCenter
        function onVisibleChanged() {
            if (notificationCenter.visible)
                shellMenus.dismissToolTip()
        }
    }

    Rectangle {
        objectName: "canopyTopBar"
        Component.onCompleted: root.startupMark("topBar")
        anchors.top: parent.top
        width: parent.width
        height: canopyTheme.barHeight
        color: canopyApprovedMode ? "#995e89a9" : canopyTheme.chrome

        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: "#c9d1da"
            opacity: 0.65
        }

        RowLayout {
            anchors.fill: parent
            // Slightly wider inset and calmer rhythm keep the approved bar
            // height and item ordering while giving small labels room to read.
            anchors.leftMargin: root.compactLayout ? 16 : 24
            anchors.rightMargin: root.compactLayout ? 16 : 24
            spacing: root.compactLayout ? 10 : 18

            // User-requested full-color Tux: charcoal, white, amber and gold.
            // Retains the reference silhouette, never an Apple-owned logo.
            ToolButton {
                id: tuxMark
                objectName: "canopyLauncher"
                Layout.preferredWidth: 30
                Layout.preferredHeight: 29
                Layout.minimumWidth: 30
                Layout.minimumHeight: 29
                padding: 0
                // The bar's control typography is one contract; the mark has
                // no text, so this only keeps the declared font uniform.
                font.pixelSize: 13
                font.weight: Font.Medium
                Accessible.name: "Canopy penguin launcher"
                Accessible.description: "Open the Canopy applications menu"
                ToolTip.text: "Canopy menu"
                ToolTip.visible: tuxMark.hovered || tuxMark.activeFocus
                onClicked: launcherMenu.open()
                background: Rectangle {
                    radius: 5
                    color: tuxMark.hovered || tuxMark.activeFocus || launcherMenu.visible
                           ? "#44565d5a" : "transparent"
                    border.color: "#f7f5eb"
                    border.width: tuxMark.activeFocus ? 1 : 0
                }
                contentItem: Image {
                    id: penguinArt
                    source: "qrc:/Canopy/Classic/assets/brand/penguin-launcher.svg"
                    sourceSize: Qt.size(128, 128)
                    fillMode: Image.PreserveAspectFit
                    cache: true
                    smooth: true
                }
                readonly property bool imageReady: penguinArt.status === Image.Ready
                Menu {
                    id: launcherMenu
                    // The menu's parent is this button, so the bar's bottom
                    // edge is one row height down: it opens under the mark
                    // instead of covering it.
                    x: 0
                    y: tuxMark.parent ? tuxMark.parent.height : tuxMark.height
                    MenuItem {
                        text: "Browse applications"
                        onTriggered: appLauncher.openLauncher()
                    }
                    MenuItem {
                        text: "About Canopy Classic"
                        onTriggered: aboutPopup.open()
                    }
                    MenuItem {
                        text: "Show Files"
                        onTriggered: filesPreview.visible = true
                    }
                }
            }
            // The old static "Files" word sat in the same row as the menu
            // buttons but opened nothing. It is removed rather than restyled:
            // every remaining affordance in this row is a real menu.
            Repeater {
                model: ["File", "Edit", "View", "Go", "Window", "Help"]
                delegate: Button {
                    id: topMenuButton
                    required property string modelData
                    readonly property var actionMenu: shellMenus.menuFor(modelData)
                    // Keep every approved menu button in the AT tree at every
                    // width. At 760x500 the former compact-layout rule left
                    // Window/Help named but with null extents (unreachable).
                    // The existing spacer absorbs the two buttons; no geometry,
                    // colour, font, art or menu action is changed.
                    visible: true
                    text: modelData
                    hoverEnabled: true
                    // Button box = rendered label + the same gutter on every
                    // side. The label never stretches to a shared fixed width.
                    Layout.preferredWidth: menuLabel.implicitWidth + 2 * root.menuButtonGutter
                    Layout.preferredHeight: menuLabel.implicitHeight + 2 * root.menuButtonGutter
                    leftPadding: root.menuButtonGutter
                    rightPadding: root.menuButtonGutter
                    topPadding: 0
                    bottomPadding: 0
                    font.pixelSize: 13
                    font.weight: Font.Medium
                    Accessible.name: modelData + " menu"
                    Accessible.description: "Open the " + modelData + " menu"
                    // The popup opens beneath this exact button.
                    Binding {
                        target: actionMenu
                        property: "anchorItem"
                        value: topMenuButton
                    }
                    onClicked: actionMenu.open()
                    background: Rectangle {
                        radius: 5
                        color: topMenuButton.hovered || topMenuButton.activeFocus
                               || actionMenu.visible
                               ? "#38ffffff" : "transparent"
                        border.color: "#f7f5eb"
                        border.width: topMenuButton.activeFocus ? 1 : 0
                    }
                    contentItem: Label {
                        id: menuLabel
                        text: topMenuButton.text
                        color: "#f7f5eb"
                        font.pixelSize: 13
                        font.weight: Font.Medium
                        verticalAlignment: Text.AlignVCenter
                        horizontalAlignment: Text.AlignHCenter
                    }
                }
            }
            Item { Layout.fillWidth: true }
            ClockLabel {
                Layout.alignment: Qt.AlignVCenter
                Accessible.description: "Local date and time; refreshes once per minute"
            }
        }
    }

    Dialog {
        id: aboutPopup
        Component.onCompleted: root.startupMark("aboutDialog")
        title: "Canopy Classic Preview"
        modal: false
        anchors.centerIn: parent
        width: 360
        height: 185
        standardButtons: Dialog.Ok
        contentItem: Item {
            implicitWidth: 290
            implicitHeight: 68
            Label {
                anchors.fill: parent
                text: "A familiar desktop design preview. Files navigation and application launching run only inside this window."
                wrapMode: Text.WordWrap
                font.pixelSize: 12
                color: "#31475e"
            }
        }
    }

    // Keyboard controls for this preview window; no global shortcuts or daemon.
    Shortcut {
        objectName: "canopyFilesCloseShortcut"
        sequence: "Ctrl+W"
        enabled: filesPreview.visible
        onActivated: filesPreview.requestClose()
    }
    Shortcut {
        objectName: "canopyFilesOpenShortcut"
        sequence: "Ctrl+Shift+F"
        enabled: !filesPreview.visible
        onActivated: filesPreview.visible = true
    }

    // Original-art application catalogue opens only on request. Native launch
    // stays opt-in through the host bridge; fallback keeps the local preview.
    LauncherOverlay {
        id: appLauncher
        anchors.fill: parent
        z: 20
        approvedMode: root.approvedAssetsActive
        framingReviewMode: canopyIconFramingReview
        onApplicationSelected: function(applicationName) {
            if (applicationName === "Files")
                filesPreview.visible = true
        }
    }

    // Notification centre is registered in the compiled shell but starts
    // hidden, so the approved resting desktop is byte-for-byte unchanged.
    // The controller is a trusted host boundary; the preview host reports
    // itself disconnected, so every opening shows a disclosure and no rows.
    NotificationCenter {
        id: notificationCenter
        Component.onCompleted: root.startupMark("notificationCenter")
        anchors.fill: parent
        z: 101
        controller: typeof canopyNotificationSource !== "undefined"
                    ? canopyNotificationSource : null
        // The model is the row authority. It is registered on the engine root
        // context before this component is created (main.cpp), so the panel
        // always has a render()/dismiss() object rather than failing with
        // "no-notification-panel-model" once a source is connected.
        panelModel: typeof canopyNotificationPanelModel !== "undefined"
                    ? canopyNotificationPanelModel : null
    }

    // Local preview-window shortcut only: no global binding, no daemon.
    Shortcut {
        objectName: "canopyNotificationCenterShortcut"
        sequence: "Ctrl+Alt+N"
        onActivated: notificationCenter.toggleCenter()
    }

    // Dock unread badges.
    //
    // One badge per application with a non-zero unread count, drawn above the
    // icon. The dock block below and DockTile.qml are frozen assets, so this
    // layer is a sibling declared before them and raised with `z`: neither of
    // those two files changes by a byte, and the dock's five-icon composition
    // keeps its pinned fingerprint.
    //
    // The only input is the watched badge document the host publishes as
    // `canopyNotificationBadges` - one `status` plus `counts` keyed by dock
    // application id, the shape `canopy_features.notifications.badge_model`
    // already produces. Nothing here counts notification rows, joins the
    // panel model or keeps a second count; a document that says nothing means
    // no badge, never zero. An application the dock does not draw has no
    // geometry to sit on, so it gets no badge rather than a floating one.
    //
    // CANOPY_DOCK_BADGE_JS_BEGIN
    // Label for one count: "" at zero, digits up to 99, "99+" above that.
    function dockBadgeLabel(count) {
        if (typeof count !== "number" || !isFinite(count)
                || count !== Math.floor(count) || count <= 0)
            return ""
        return count > 99 ? "99+" : String(count)
    }

    // Project one watched document onto paint entries.
    // `valid` false means "malformed: keep what is already painted". `state`
    // is "ok", "stale", "absent" or "malformed" so the caller can log why a
    // badge is missing without inventing a count.
    function dockBadgeProjection(document) {
        if (document === null || document === undefined)
            return { state: "absent", valid: true, entries: [] }
        if (typeof document !== "object" || Array.isArray(document))
            return { state: "malformed", valid: false, entries: [] }
        if (document.status === "absent")
            return { state: "absent", valid: true, entries: [] }
        if (document.status !== "ok" && document.status !== "stale")
            return { state: "malformed", valid: false, entries: [] }
        var counts = document.counts
        if (counts === null || typeof counts !== "object"
                || Array.isArray(counts))
            return { state: "malformed", valid: false, entries: [] }
        // A stale view is the centre's own "these rows describe another
        // snapshot": zero, with the reason already in the document.
        if (document.status === "stale")
            return { state: "stale", valid: true, entries: [] }
        var entries = []
        var apps = Object.keys(counts).sort()
        for (var i = 0; i < apps.length; ++i) {
            var appId = apps[i]
            if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(appId))
                return { state: "malformed", valid: false, entries: [] }
            var count = counts[appId]
            if (typeof count !== "number" || !isFinite(count)
                    || count !== Math.floor(count) || count < 0)
                return { state: "malformed", valid: false, entries: [] }
            var label = dockBadgeLabel(count)
            if (label === "")
                continue
            entries.push({ appId: appId, count: count, label: label })
        }
        return { state: "ok", valid: true, entries: entries }
    }

    // Fold one document into the painted entries. A malformed document is not
    // a zero: it keeps the last valid count on screen. Only a valid document -
    // including one whose status is `absent` - takes a badge away, and a valid
    // document whose count is zero drops that application's entry.
    function dockBadgeReduce(previous, document) {
        var projection = dockBadgeProjection(document)
        if (!projection.valid)
            return previous === undefined || previous === null ? [] : previous
        return projection.entries
    }
    // CANOPY_DOCK_BADGE_JS_END

    readonly property var badgeDocument: typeof canopyNotificationBadges !== "undefined"
                                          ? canopyNotificationBadges : null
    // Last valid projection; a malformed document leaves it untouched.
    property var badgeEntries: []

    function refreshDockBadges() {
        badgeEntries = dockBadgeReduce(badgeEntries, badgeDocument)
    }
    onBadgeDocumentChanged: refreshDockBadges()

    Item {
        id: dockBadgeLayer
        objectName: "dockBadgeLayer"
        anchors.fill: parent
        // Above the dock surface, below the launcher (20) and the notification
        // centre (101). No input handler here, so clicks reach the tiles.
        z: 10
        Component.onCompleted: {
            root.refreshDockBadges()
            root.startupMark("badgeLayer")
        }

        // The tile the dock already draws for an application. The dock's own
        // delegate list is the only authority for position and label: no
        // second application list is kept here.
        function tileForApp(appId) {
            for (var i = 0; i < dockRow.children.length; ++i) {
                var tile = dockRow.children[i]
                if (tile && typeof tile.iconName === "string"
                        && tile.iconName.toLowerCase() === appId)
                    return tile
            }
            return null
        }

        Repeater {
            model: root.badgeEntries
            delegate: Rectangle {
                id: badgePill
                required property var modelData
                // Reading dockRow.children.length keeps this binding alive
                // when the dock builds its delegates after this layer.
                readonly property var tile: {
                    var tiles = dockRow.children.length
                    return tiles > 0 ? dockBadgeLayer.tileForApp(
                                           badgePill.modelData.appId) : null
                }
                readonly property string appName: badgePill.tile
                                                 && badgePill.tile.iconName
                                                 ? badgePill.tile.iconName
                                                 : badgePill.modelData.appId
                // Geometry is the dock's own: dock origin + row offset + tile
                // offset. No literal screen position is stored here.
                readonly property real tileLeft: dock.x + dockRow.x
                                                 + (badgePill.tile ? badgePill.tile.x : 0)
                readonly property real tileTop: dock.y + dockRow.y
                                                + (badgePill.tile ? badgePill.tile.y : 0)
                readonly property real tileWidth: badgePill.tile ? badgePill.tile.width : 0
                visible: badgePill.tile !== null && badgePill.modelData.label !== ""
                width: badgeText.implicitWidth + 10
                height: 16
                x: badgePill.tileLeft + badgePill.tileWidth - width + 4
                y: badgePill.tileTop - height + 2
                radius: height / 2
                color: "#c8323c"
                border.color: "#fff6f6"
                border.width: 1
                // Announced with its application and count, never a tab stop.
                activeFocusOnTab: false
                Accessible.role: Accessible.Notification
                Accessible.name: badgePill.appName + ", "
                                 + badgePill.modelData.label + " unread"
                Accessible.description: badgePill.modelData.count > 99
                                      ? "More than 99 unread notifications"
                                      : "Unread notification count"
                Text {
                    id: badgeText
                    anchors.centerIn: parent
                    text: badgePill.modelData.label
                    color: "#ffffff"
                    font.pixelSize: 10
                    font.bold: true
                    Accessible.ignored: true
                }
            }
        }
    }

    // ---- Dock population ----------------------------------------------------
    // The approved composition's candidate labels, in dock order. This is the
    // list the owner approved; which candidates are actually drawn is decided
    // at population time by dockTileOffered().
    readonly property var approvedDockCandidates: [
        { title: "Browser" },
        { title: "Mail" },
        { title: "Files" },
        { title: "Calendar" },
        { title: "Photos" },
        { title: "Music" },
        { title: "Terminal" },
        { title: "Settings" }
    ]
    readonly property var previewDockCandidates: [
        { title: "Files" },
        { title: "Browser" },
        { title: "Settings" },
        { title: "Photos" },
        { title: "Terminal" },
        { title: "Trash" }
    ]
    // Labels Classic draws itself (Files preview, Settings panel, Trash
    // location) are in-window surfaces, not programs: the host bridge answers
    // offered for them without asking the desktop registry.

    // A tile with nothing to lead to is not offered. The dock asks its own
    // host bridge, never the launcher surface, whether this machine has an
    // approved id or a capability candidate for the label; a host without the
    // bridge keeps the approved composition, because "I cannot tell" is not
    // absence. The in-window surfaces answer offered from the bridge itself.
    function dockTileOffered(title) {
        if (typeof canopyDockPopulation === "undefined" || !canopyDockPopulation
                || typeof canopyDockPopulation.offered !== "function")
            return true
        return canopyDockPopulation.offered(title) === true
    }

    function offeredDockTiles(candidates) {
        return candidates.filter(function(tile) {
            return dockTileOffered(tile.title)
        })
    }

    function withheldDockTiles(candidates) {
        return candidates.filter(function(tile) {
            return !dockTileOffered(tile.title)
        })
    }

    readonly property var approvedDockTiles: dockPinnedIds.length > 0
        ? dockComposeTiles(dockPinnedIds, [], dockMaxPins,
                           root.width, dockMinTileWidth, canopyTheme.dockSpacing)
        : offeredDockTiles(approvedDockCandidates)
    readonly property var previewDockTiles:
        offeredDockTiles(previewDockCandidates)
    // The candidates this composition does not draw. A person who had a tile
    // yesterday and does not today can read the launcher's reason for each.
    readonly property var withheldTiles:
        withheldDockTiles(canopyApprovedMode ? approvedDockCandidates
                                             : previewDockCandidates)

    // ---- Native dock pin model (CDX-IMPL-ART07) ---------------------------
    // The verified pin store is an ordered, duplicate-free list capped at 64.
    // A compiled host publishes it as canopyDockPopulation.pinnedIds; a host
    // without that bridge keeps the approved composition byte-for-byte. The
    // list is authoritative only while non-empty, so an empty pin store never
    // clips or blanks the dock.
    readonly property int dockMaxPins: 64
    readonly property real dockMinTileWidth: 56
    readonly property var dockPinnedIds: (typeof canopyDockPopulation !== "undefined"
        && canopyDockPopulation && canopyDockPopulation.pinnedIds
        && typeof canopyDockPopulation.pinnedIds.length === "number")
        ? canopyDockPopulation.pinnedIds : []

    // dock-pin-composer:begin (pure JS; mirrored and executed by the tests)
    function dockPinCandidates(ids, maxPins) {
        var seen = {}
        var out = []
        for (var i = 0; i < ids.length && out.length < maxPins; ++i) {
            var id = ids[i]
            if (typeof id !== "string" || id.length === 0 || seen[id]) continue
            seen[id] = true
            out.push({ title: id })
        }
        return out
    }
    function dockVisibleCapacity(viewWidth, minTileWidth, spacing) {
        var step = minTileWidth + spacing
        return step > 0 ? Math.max(0, Math.floor(Math.max(0, viewWidth - 32) / step)) : 0
    }
    function dockComposeTiles(ids, fallback, maxPins, viewWidth, minTileWidth, spacing) {
        var pins = dockPinCandidates(ids, maxPins)
        if (pins.length === 0) return fallback.slice(0)
        var cap = dockVisibleCapacity(viewWidth, minTileWidth, spacing)
        if (cap <= 0 || pins.length <= cap) return pins
        var visible = pins.slice(0, Math.max(1, cap - 1))
        visible.push({ title: "+" + (pins.length - visible.length), overflow: true })
        return visible
    }
    function dockNextPinIndex(index, count) {
        if (count <= 0) return -1
        var i = index % count
        return i < 0 ? i + count : i
    }
    // dock-pin-composer:end

    // The launcher's own sentence for a withheld label, from the one truth
    // table in DockRefusalText.cpp: the dock does not compose a wording of its
    // own, so "not installed" and "launching is off" cannot be confused here.
    function tileRefusalSentence(name) {
        if (typeof canopyDockPopulation !== "undefined" && canopyDockPopulation
                && typeof canopyDockPopulation.withheldSentence === "function")
            return canopyDockPopulation.withheldSentence(name)
        return ""
    }

    // A tile that cannot resolve is not drawn, and its absence is not silent.
    // This capsule sits beside the dock whenever a candidate was withheld and
    // names each one with the launcher's sentence. It is a dock affordance
    // rather than a quick-controls row because the person who misses a tile is
    // looking at the dock, and the quick-controls panel reports network, sound,
    // power and session - a missing application is none of those.
    //
    // Declared before the pinned dock block and anchored to it, so neither the
    // dock's geometry nor its byte-frozen block changes because of this.
    Button {
        id: dockWithheldAffordance
        objectName: "canopyDockWithheldAffordance"
        visible: root.withheldTiles.length > 0
        anchors.right: dock.left
        anchors.rightMargin: 8
        anchors.verticalCenter: dock.verticalCenter
        height: canopyTheme.barHeight
        // The capsule is laid out from the dock's left edge and the dock sits
        // at the centre of a window that is allowed to be 720px wide. At that
        // minimum the pill's implicit width runs past the window's left edge
        // (measured x=-26 at 720x480), so the leading characters of the label
        // were cut off. It now takes only the room that exists - 8px inside
        // the window, 8px from the dock - and the label elides its tail, so
        // the leading text is never the part that is lost.
        width: Math.min(implicitWidth, Math.max(0, dock.x - 16))
        leftPadding: 12
        rightPadding: 12
        topPadding: 0
        bottomPadding: 0
        hoverEnabled: true
        activeFocusOnTab: true
        // An empty withheld set is not a count: the capsule is invisible then,
        // and it must not read "0 apps not offered".
        text: root.withheldTiles.length === 0
              ? ""
              : root.withheldTiles.length === 1
                ? root.withheldTiles[0].title + " not offered"
                : root.withheldTiles.length + " apps not offered"
        Accessible.name: text
        Accessible.description: root.withheldTiles.map(function(tile) {
            return root.tileRefusalSentence(tile.title)
        }).join("; ")
        // No Accessible.onPressAction here. QQuickAbstractButton already
        // publishes exactly one Press action through its own accessible
        // interface (QQuickAbstractButton::accessiblePressAction), so a second
        // handler made AT read "Press, Set Focus, Press". This handler is the
        // one activation every path lands in - pointer, Space, Enter and the
        // single Press action - and it refuses while the control is not
        // visible, so an empty withheld set cannot be opened into a popup.
        ToolTip.text: Accessible.description
        ToolTip.visible: hovered || activeFocus
        onClicked: if (visible) dockWithheldPopup.open()
        // Escape while the trigger holds focus. The popup itself never takes
        // focus, so its own CloseOnEscape never sees the key; this is the
        // handler that makes the audit's "Escape must dismiss it" true in the
        // state the popup is actually open in.
        Keys.onEscapePressed: dockWithheldPopup.close()
        // Deliberate, documented choice: this is a popover, not a dialog. The
        // popup never takes focus (so it can never become a keyboard trap),
        // which leaves it outliving the control it describes when Tab moves
        // on. It closes when its trigger loses focus instead; Escape, its own
        // closePolicy, then has nothing left to close.
        onActiveFocusChanged: if (!activeFocus) dockWithheldPopup.close()
        background: Rectangle {
            radius: canopyTheme.cornerRadius
            // The dock's own approved values, as the Controls capsule uses.
            color: canopyApprovedMode ? "#b0d6e8f6" : canopyTheme.dockSurface
            border.width: dockWithheldAffordance.activeFocus ? 2 : 1
            // A control a keyboard user can land on has to show that it is
            // focused. The surface's own edge token (#e1faffff, 1.30:1 against
            // this fill) is an edge highlight, not a focus cue: widened from
            // 1px to 2px it changed the border and nothing a person could see.
            // Focused, the border takes the token DockTile.qml already uses for
            // the same job on the same surface (#496b82, 4.03:1 here). One
            // existing token, no new colour, no geometry change.
            border.color: dockWithheldAffordance.activeFocus
                          ? (canopyApprovedMode ? "#496b82" : "#aac9f2ff")
                          : (canopyApprovedMode ? "#e1faffff" : canopyTheme.dockBorder)
        }
        contentItem: Label {
            text: dockWithheldAffordance.text
            // At the 720px minimum the capsule is narrower than its label; the
            // tail is elided rather than the leading edge being clipped.
            elide: Text.ElideRight
            color: canopyApprovedMode ? "#2f4f69" : "#f7f5eb"
            font.pixelSize: 13
            font.weight: Font.Medium
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignHCenter
        }
    }

    Popup {
        id: dockWithheldPopup
        objectName: "canopyDockWithheldPopup"
        width: Math.min(440, root.width - 32)
        x: Math.max(16, dock.x + dock.width / 2 - width / 2)
        y: dock.y - implicitHeight - 10
        padding: 12
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        contentWidth: width - leftPadding - rightPadding
        contentHeight: contentItem.implicitHeight
        background: Rectangle {
            radius: 10
            color: canopyApprovedMode ? "#f2f6fb" : canopyTheme.chrome
            border.width: 1
            border.color: canopyApprovedMode ? "#9fb3c8" : canopyTheme.dockBorder
        }
        contentItem: Column {
            spacing: 6
            width: dockWithheldPopup.availableWidth
            Label {
                width: parent.width
                text: root.withheldTiles.length === 1
                      ? "One approved tile is not offered on this machine"
                      : root.withheldTiles.length + " approved tiles are not offered on this machine"
                wrapMode: Text.WordWrap
                font.pixelSize: 13
                font.weight: Font.DemiBold
                color: canopyApprovedMode ? "#273345" : "#f7f5eb"
            }
            Repeater {
                model: root.withheldTiles
                delegate: Label {
                    required property var modelData
                    width: parent.width
                    text: root.tileRefusalSentence(modelData.title)
                    wrapMode: Text.WordWrap
                    font.pixelSize: 12
                    color: canopyApprovedMode ? "#31475e" : "#e8eef5"
                }
            }
        }
    }

    // ---- Quick controls: the pointer entry point ---------------------------
    // The panel that reports network, sound, power and session is created by
    // the host (main.cpp) and parented to the window's content item, which is a
    // sibling of the item this window reaches as contentItem. A tree walk from
    // QML therefore cannot find it; the host publishes one narrow bridge and
    // that bridge is the only opening path from this control. It calls
    // openControls(), which is the same entry point Ctrl+Alt+Q ends in.
    function openQuickControls() {
        if (typeof canopyQuickControls !== "undefined" && canopyQuickControls
                && typeof canopyQuickControls.open === "function"
                && canopyQuickControls.open())
            return true
        console.warn("CANOPY_QUICK_CONTROLS_UNAVAILABLE: host bridge not registered")
        return false
    }

    // Declared beside the dock, before the pinned dock block: it anchors to the
    // dock but is not a child of it, so dockRow.implicitWidth and every tile's
    // implicit size are untouched and the frozen dock fingerprint does not move.
    // Colour, radius, border and type are the dock's own approved theme values;
    // no new palette entry and no new art is introduced here.
    Button {
        id: quickControlsAffordance
        objectName: "canopyQuickControlsAffordance"
        anchors.left: dock.right
        anchors.leftMargin: 8
        anchors.verticalCenter: dock.verticalCenter
        height: canopyTheme.barHeight
        leftPadding: 12
        rightPadding: 12
        topPadding: 0
        bottomPadding: 0
        hoverEnabled: true
        activeFocusOnTab: true
        Accessible.name: "Quick controls"
        Accessible.description: "Open network, sound, power and session controls"
        // No Accessible.onPressAction: the button's own accessible interface
        // already publishes the one Press action, and a second handler made AT
        // read "Press, Set Focus, Press" here too. The click handler is the
        // single activation and it refuses while the control is not visible,
        // so a hidden capsule cannot be pressed into the panel.
        ToolTip.text: "Quick controls"
        ToolTip.visible: hovered || activeFocus
        onClicked: if (visible) root.openQuickControls()
        background: Rectangle {
            radius: canopyTheme.cornerRadius
            // The capsule sits beside the dock, so it must take the same
            // surface the dock takes in the same mode. It previously used
            // canopyTheme.dockSurface unconditionally, which is the dark
            // non-approved token: in approved mode that put a near-black
            // pill (26,40,49) next to the approved light dock (116,131,144),
            // a 3.87:1 composite contrast that reads as a foreign element.
            // These are the dock's own approved values, not new ones.
            color: canopyApprovedMode ? "#b0d6e8f6" : canopyTheme.dockSurface
            border.width: quickControlsAffordance.activeFocus ? 2 : 1
            // Focused, this takes the same focus token the withheld capsule and
            // the dock tiles take. The edge highlight it used in both states
            // measured 1.30:1 against the fill, so the widened border was the
            // only focus cue and it was invisible.
            border.color: quickControlsAffordance.activeFocus
                          ? (canopyApprovedMode ? "#496b82" : "#aac9f2ff")
                          : (canopyApprovedMode ? "#e1faffff" : canopyTheme.dockBorder)
        }
        contentItem: Label {
            text: "Controls"
            // DockTile paints #2f4f69 on the approved light surface and the
            // near-white tone on the dark one; the capsule follows it so the
            // label is legible in both modes rather than only one.
            color: canopyApprovedMode ? "#2f4f69" : "#f7f5eb"
            font.pixelSize: 13
            font.weight: Font.Medium
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignHCenter
        }
    }

    // The Files dock tile toggles the preview; other tiles keep the approved
    // visual composition without claiming session-level actions.
    Rectangle {
        id: dock
        objectName: "canopyDock"
        width: Math.min(root.width - 32, dockRow.implicitWidth + 2 * canopyTheme.dockPadding)
        height: canopyTheme.dockSize
        radius: canopyTheme.cornerRadius
        color: canopyApprovedMode ? "#b0d6e8f6" : canopyTheme.dockSurface
        border.color: canopyApprovedMode ? "#e1faffff" : canopyTheme.dockBorder
        border.width: 1
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 22
        clip: true

        Row {
            id: dockRow
            anchors.centerIn: parent
            spacing: canopyTheme.dockSpacing
            Repeater {
                // The approved composition's ordered candidates, filtered at
                // population time: a candidate this machine cannot resolve is
                // not drawn at all (root.approvedDockTiles). The unfiltered
                // candidate list is the declared contract the click harness
                // and the compiled allowlist are checked against.
                model: canopyApprovedMode
                    ? root.approvedDockTiles
                    : root.previewDockTiles
                delegate: DockTile {
                    required property var modelData
                    iconName: modelData.title
                    previewActive: modelData.title === "Files" && filesPreview.visible
                    onActivated: function(applicationName) {
                        if (applicationName === "Files") {
                            filesPreview.visible = !filesPreview.visible
                        }
                    }
                }
            }
        }
    }

}
