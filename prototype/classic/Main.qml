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

    Theme { id: canopyTheme }
    readonly property bool compactLayout: width < 900
    // One gutter value for every top-bar menu button. Width and height are
    // derived from the rendered label plus this gutter on both sides, so the
    // bar cannot drift into uneven gaps between differently sized words.
    readonly property int menuButtonGutter: 6
    readonly property bool approvedAssetsActive: canopyApprovedMode
    // Trusted host flag for the explicit owner-icons preview. It is false at
    // every default startup; approved QML geometry and colours stay frozen.
    readonly property bool ownerIconsPreviewActive: typeof canopyOwnerIconsPreview !== "undefined" && canopyOwnerIconsPreview
    // Keep the resting desktop composition unchanged until explicitly opened.
    Shortcut {
        sequence: "Ctrl+Space"
        onActivated: appLauncher.toggleLauncher()
    }

    // Original static artwork; no rotating placeholder rectangles.
    Wallpaper { anchors.fill: parent }

    // Default desktop image is the SHA-locked approved alpine master.
    // The host may still override it with a separately validated
    // --landscape-wallpaper; only one Image is ever decoded.
    // tools/check_wallpaper.py enforces the exact approved bytes.
    // The host resolves this path from the executable's own location, so the
    // wallpaper does not depend on the caller's working directory; the
    // historical repo-root-relative path stays only as the final fallback.
    readonly property string approvedMasterWallpaperUrl: {
        if (typeof canopyApprovedMasterWallpaperUrl !== "undefined"
                && canopyApprovedMasterWallpaperUrl.length > 0)
            return canopyApprovedMasterWallpaperUrl
        const waveUrl = canopyApprovedWallpaperUrl.toString()
        const separator = waveUrl.lastIndexOf('/')
        if (canopyApprovedMode && separator >= 0)
            return waveUrl.substring(0, separator + 1) + "Canopy_Classic_Master_Wallpaper_1920x1080.png"
        return "file:prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png"
    }
    Component.onCompleted: {
        // The dock's Settings tile is attached here, outside the frozen dock
        // block, before the wallpaper probe below can return early.
        root.attachSettingsTile()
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
        width: Math.min(root.width - 72, Math.max(780, root.width * 0.56))
        height: Math.min(root.height - canopyTheme.barHeight - 166, Math.max(420, root.height * 0.56))
        x: Math.max(24, (root.width - width) / 2)
        y: canopyTheme.barHeight + Math.max(30, (root.height - canopyTheme.barHeight - canopyTheme.dockSize - height) / 2 - 10)
        onClosed: filesPreview.visible = false
    }

    ShellMenuBar {
        id: shellMenus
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
        id: topBar
        objectName: "canopyTopBar"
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

    // ---- Settings: the page target, and the tile that opens the panel ------
    // The supervisor resolves the page for the row the user asked for
    // (canopy_features.system.settings_targets) and publishes that decision as
    // `canopySettingsTarget` before this window is built, the same way
    // canopyNotificationSource and canopyApprovedMode are published. The value
    // is handed to SettingsPanel unchanged. An absent property means "no
    // target", and the panel's one action then means the control centre home.
    // A supplied but unreadable target is refused by the panel itself; it is
    // never retargeted to the home slot, which would open a different page
    // than the row resolved (#1063's rule).
    readonly property var settingsTarget: typeof canopySettingsTarget !== "undefined"
                                          && canopySettingsTarget !== null
                                          ? canopySettingsTarget : null

    // The settings panel is created by the host and parented to the window's
    // content item, like every other overlay, so it is found through the same
    // root each panel already uses (QuickControlsOverlay.overlayHost(), and
    // SettingsPanel's own overlayHost): Window.window.contentItem. The
    // ApplicationWindow's root.contentItem is a different subtree and never
    // contains it.
    function findSettingsPanel(item) {
        if (!item)
            return null
        if (item.objectName === "canopySettingsPanel")
            return item
        var children = item.children || []
        for (var i = 0; i < children.length; ++i) {
            var found = findSettingsPanel(children[i])
            if (found)
                return found
        }
        return null
    }

    // The Settings dock tile's handler. It opens the in-process panel and never
    // the systemsettings application: the resolved target is assigned first, so
    // the panel's one action routes to that page, and the panel is opened
    // second. The host's SettingsDockLaunchBridge still calls openPanel() for
    // the --enable-system-apps path; openPanel() returns immediately when the
    // panel is already open, so the two routes cannot open it twice.
    function openSettingsPanel() {
        var panel = findSettingsPanel(Window.window ? Window.window.contentItem : null)
        if (!panel || typeof panel.openPanel !== "function") {
            console.warn("CANOPY_SETTINGS_PANEL_UNAVAILABLE: no in-process panel")
            return false
        }
        panel.settingsTarget = root.settingsTarget
        panel.openPanel()
        return true
    }

    // The dock block below is frozen byte for byte: tests/test_classic_dock_frozen.py
    // pins its FNV1a64. The Settings tile is therefore attached from outside
    // that block - one scan for the tile that names Settings, one connection -
    // and nothing inside the dock changes.
    function attachSettingsTile() {
        var tiles = typeof dockRow !== "undefined" && dockRow ? dockRow.children : []
        for (var i = 0; i < tiles.length; ++i) {
            var tile = tiles[i]
            if (tile.objectName === "canopyDockTile" && tile.iconName === "Settings") {
                tile.activated.connect(root.openSettingsPanel)
                return true
            }
        }
        console.warn("CANOPY_SETTINGS_TILE_MISSING: dock has no Settings tile")
        return false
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
        Component.onCompleted: root.refreshDockBadges()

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
        Accessible.onPressAction: root.openQuickControls()
        ToolTip.text: "Quick controls"
        ToolTip.visible: hovered || activeFocus
        onClicked: root.openQuickControls()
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
            border.color: canopyApprovedMode ? "#e1faffff" : canopyTheme.dockBorder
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
                model: canopyApprovedMode
                    ? [
                        { title: "Browser" },
                        { title: "Mail" },
                        { title: "Files" },
                        { title: "Calendar" },
                        { title: "Photos" },
                        { title: "Music" },
                        { title: "Terminal" },
                        { title: "Settings" }
                    ]
                    : [
                        { title: "Files" },
                        { title: "Browser" },
                        { title: "Settings" },
                        { title: "Photos" },
                        { title: "Terminal" },
                        { title: "Trash" }
                    ]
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
