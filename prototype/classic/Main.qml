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
                    visible: !root.compactLayout
                             || (modelData !== "Window" && modelData !== "Help")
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

    // Per-application unread badges for the dock. The view is the notification
    // badge model's own frozen projection
    // (canopy_features.notifications.badge_model.build_badge -> BadgeView):
    // a `status` plus `counts` keyed by dock app id. The host injects it, the
    // same way it injects canopyNotificationSource; this file never counts
    // rows itself. No host, `stale` or `absent` all yield zero - and zero
    // renders no badge at all - so the dock can never show a count that the
    // notification centre does not actually render.
    readonly property var notificationBadgeView:
        typeof canopyNotificationBadges !== "undefined" && canopyNotificationBadges !== null
        ? canopyNotificationBadges : null

    // Only the model's own `ok` status may produce a badge. `stale` (the two
    // views describe different snapshots) and `absent` (no rendered list) are
    // deliberately not distinguished: both mean "show nothing", never a raw
    // count of the whole inbox.
    readonly property string notificationBadgeStatus:
        notificationBadgeView !== null && typeof notificationBadgeView.status === "string"
        ? notificationBadgeView.status : "absent"

    // Unread count for one dock app id, read from the model's `counts` map.
    // Anything that is not a positive finite number is zero, so a malformed or
    // hostile value cannot paint a badge.
    function badgeCountForApp(appId) {
        if (notificationBadgeStatus !== "ok")
            return 0
        if (typeof appId !== "string" || appId === "")
            return 0
        const counts = notificationBadgeView.counts
        if (!counts || typeof counts !== "object")
            return 0
        const value = counts[appId]
        if (typeof value !== "number" || !isFinite(value) || value < 1)
            return 0
        return Math.floor(value)
    }

    // The badge label: empty means "no badge item at all". Above 99 the label
    // saturates at "99+", so the badge keeps a fixed three-character width.
    function badgeLabelForApp(appId) {
        const count = badgeCountForApp(appId)
        if (count < 1)
            return ""
        return count > 99 ? "99+" : String(count)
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
    }

    // Local preview-window shortcut only: no global binding, no daemon.
    Shortcut {
        objectName: "canopyNotificationCenterShortcut"
        sequence: "Ctrl+Alt+N"
        onActivated: notificationCenter.toggleCenter()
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
                        { title: "Browser", appId: "browser" },
                        { title: "Mail", appId: "mail" },
                        { title: "Files", appId: "files" },
                        { title: "Calendar", appId: "calendar" },
                        { title: "Photos", appId: "photos" },
                        { title: "Music", appId: "music" },
                        { title: "Terminal", appId: "terminal" },
                        { title: "Settings", appId: "settings" }
                    ]
                    : [
                        { title: "Files", appId: "files" },
                        { title: "Browser", appId: "browser" },
                        { title: "Settings", appId: "settings" },
                        { title: "Photos", appId: "photos" },
                        { title: "Terminal", appId: "terminal" },
                        { title: "Trash", appId: "trash" }
                    ]
                delegate: DockTile {
                    id: dockTile
                    required property var modelData
                    // The dock app id is declared by the pinned row, so the
                    // badge lookup can never be guessed from a display title
                    // and an app without a row here can never get a badge.
                    readonly property string appId: modelData.appId
                    readonly property string unreadLabel: root.badgeLabelForApp(appId)
                    iconName: modelData.title
                    previewActive: modelData.title === "Files" && filesPreview.visible
                    onActivated: function(applicationName) {
                        if (applicationName === "Files") {
                            filesPreview.visible = !filesPreview.visible
                        }
                    }
                    // Unread badge. It is a child of the frozen tile, drawn
                    // inside the tile's own 58x70 box: the delegate keeps its
                    // implicit size, so neither the Row nor the dock widens,
                    // and an empty label hides the item completely.
                    Rectangle {
                        objectName: "canopyDockBadge"
                        anchors.top: parent.top
                        anchors.right: parent.right
                        anchors.topMargin: 3
                        anchors.rightMargin: 3
                        width: Math.min(24, badgeText.implicitWidth + 8)
                        height: 14
                        radius: 7
                        color: "#c0392b"
                        border.color: "#f7f5eb"
                        border.width: 1
                        visible: dockTile.unreadLabel !== ""
                        Text {
                            id: badgeText
                            anchors.centerIn: parent
                            text: dockTile.unreadLabel
                            color: "#f7f5eb"
                            font.pixelSize: 9
                            font.bold: true
                            font.family: "Sans Serif"
                            maximumLineCount: 1
                        }
                    }
                }
            }
        }
    }

}
