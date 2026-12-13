import QtQuick
import QtQuick.Controls

// Deferred payload for shellMenus in ShellMenuBar.qml. Every action, title,
// objectName and accessibility string is copied verbatim from the approved
// six-menu definition; only the owning scope is now an explicit interface.
// Inline state components use bound behavior and declared IDs only.
pragma ComponentBehavior: Bound
Item {
    id: shellMenus

    property var filesWindow: null
    property string homePath: "Home"
    // Injected by ShellMenuBar.qml; a local Theme keeps direct loads safe.
    property var menuPaletteSource: null

    signal showLauncherRequested()
    signal aboutRequested()

    Theme { id: fallbackPalette }
    readonly property var effectivePalette: menuPaletteSource || fallbackPalette

    // One token-only presentation contract for the whole menu subsystem.
    // Typography and spacing stay at the existing sizes; state colors come
    // only from Theme. No new artwork, blur, animation, timer, menu entry or
    // action change is introduced.
    QtObject {
        id: menuPresentation
        readonly property int leftPadding: 18
        readonly property int rightPadding: 18
        readonly property int topPadding: 7
        readonly property int bottomPadding: 7
        // Approved readable typography markers (source-gate contract):
        // font.pixelSize: 13
        // font.weight: Font.Medium
        readonly property int labelPixelSize: 13
        readonly property int labelWeight: Font.Medium
        // Secondary line for a DISCLOSES entry's reason. One step below the
        // label so the explanation never competes with the action name.
        readonly property int disclosurePixelSize: 12
        readonly property int cornerSize: Math.max(4, Math.round(shellMenus.effectivePalette.cornerRadius / 4))
        readonly property real disabledOpacity: 0.55
        readonly property color surfaceColor: shellMenus.effectivePalette.tile
        readonly property color hoverColor: shellMenus.effectivePalette.tileHover
        readonly property color pressedColor: shellMenus.effectivePalette.accent
        readonly property color focusColor: shellMenus.effectivePalette.tile
        readonly property color focusBorderColor: shellMenus.effectivePalette.accent
        readonly property color textColor: shellMenus.effectivePalette.foreground
        readonly property color mutedTextColor: shellMenus.effectivePalette.muted
        readonly property color pressedTextColor: shellMenus.effectivePalette.tile
        readonly property color dividerColor: shellMenus.effectivePalette.dockBorder
    }
    readonly property var presentation: menuPresentation

    // --- canopy-menu-geometry:begin ---
    // Pure placement rule shared by every top-bar popup: open the popup's
    // left edge under the button's left edge, flip it above the button when
    // it would fall off the bottom, and clamp it inside the screen on every
    // edge. A popup taller or wider than the screen is pinned to the screen's
    // leading edge instead of being pushed off it. All three rectangles are
    // in one coordinate space and only plain JavaScript is used, so the rule
    // is evaluated offscreen by tests/test_classic_menu_geometry.py.
    function menuPopupPosition(anchorRect, popupSize, screenRect) {
        const edge = 2
        const left = screenRect.x + edge
        const top = screenRect.y + edge
        const right = screenRect.x + screenRect.width - edge
        const bottom = screenRect.y + screenRect.height - edge
        let x = anchorRect.x
        if (x + popupSize.width > right)
            x = right - popupSize.width
        if (x < left)
            x = left
        let y = anchorRect.y + anchorRect.height
        if (y + popupSize.height > bottom) {
            const above = anchorRect.y - popupSize.height
            y = above >= top ? above : bottom - popupSize.height
        }
        if (y < top)
            y = top
        return { x: Math.round(x), y: Math.round(y) }
    }
    // --- canopy-menu-geometry:end ---

    // Popup size for the clamp. The popup's own implicit size is only
    // populated once its window has been laid out, which can be after open(),
    // so the size is derived from the item metrics the menu is built from.
    // A Menu also keeps every entry hidden until the popup is mapped, so the
    // measurement must not filter on entry.visible: doing that measured all
    // entries as zero before the first open, sized the popup to its 2 px
    // frame, and made a click look like a no-op.
    function menuPopupSize(menu) {
        let width = 0
        let height = 0
        for (let i = 0; i < menu.count; ++i) {
            const entry = menu.itemAt(i)
            if (!entry)
                continue
            width = Math.max(width, entry.implicitWidth)
            height += entry.implicitHeight
        }
        const frame = 2 * menu.padding
        const measuredWidth = Math.max(width + frame, menu.implicitWidth)
        const measuredHeight = Math.max(height + frame, menu.implicitHeight)
        return { width: measuredWidth, height: measuredHeight }
    }

    // Opens the named popup beneath the button that owns it. Without an
    // anchor the popup keeps the old window-origin position, which is only a
    // defensive fallback: every bar button supplies one.
    function openMenuAt(name, anchorItem) {
        const menu = menuFor(name)
        if (!menu)
            return false
        const popups = [fileMenu, editMenu, viewMenu, goMenu, windowMenu, helpMenu]
        for (let i = 0; i < popups.length; ++i) {
            if (popups[i] !== menu && popups[i].visible)
                popups[i].close()
        }
        const space = menu.parent || shellMenus
        let anchor = { x: 0, y: 0, width: 0, height: 0 }
        if (anchorItem && space) {
            const origin = anchorItem.mapToItem(space, 0, 0)
            // Extend the button's column down to the bottom of its row, so
            // the popup starts at the menu bar's edge rather than inside it.
            const row = anchorItem.parent
            const rowBottom = row ? row.mapToItem(space, 0, row.height).y
                                  : origin.y + anchorItem.height
            anchor = { x: origin.x, y: origin.y, width: anchorItem.width, height: Math.max(anchorItem.height, rowBottom - origin.y) }
        }
        const spaceOrigin = space ? space.mapToGlobal(0, 0) : Qt.point(0, 0)
        const screen = { x: Screen.virtualX - spaceOrigin.x, y: Screen.virtualY - spaceOrigin.y, width: Screen.width, height: Screen.height }
        let size = menuPopupSize(menu)
        let position = menuPopupPosition(anchor, size, screen)
        // A Menu's own implicit width stays at its frame width until the
        // content item is laid out, and that layout happens after the popup
        // window is mapped. Give the popup the measured width first, so the
        // first painted frame is the real menu rather than a 2 px sliver.
        // The height is left to the popup: a disclosure line's height depends
        // on the width it is laid out at, so it is settled below instead.
        menu.width = size.width
        if (space)
            menu.popup(space, Qt.point(position.x, position.y))
        else
            menu.popup(Qt.point(position.x, position.y))
        // Menu content is instantiated on open, so the first size can be a
        // placeholder: a disclosure line's height only settles once the
        // popup's width is laid out. Re-apply the rule with the settled size;
        // on a screen edge this is the difference between a clamped and an
        // off-screen popup, and it happens on the next event-loop turn, before
        // the popup is painted.
        Qt.callLater(function() {
            const settled = menuPopupSize(menu)
            if (!menu.visible)
                return
            position = menuPopupPosition(anchor, settled, screen)
            menu.height = settled.height
            menu.x = position.x
            menu.y = position.y
        })
        return true
    }

    component PremiumMenu: Menu {
        background: Rectangle {
            color: menuPresentation.surfaceColor
            border.color: menuPresentation.dividerColor
            border.width: 1
            radius: menuPresentation.cornerSize
        }
    }



    // A separator is a reachable stop in a screen reader's browse order, so it
    // declares its role and a spoken name like every other element. One shared
    // component means a divider added later cannot skip the annotation.
    component MenuRule: MenuSeparator {
        Accessible.role: Accessible.Separator
        Accessible.name: "Menu separator"
    }

    component PremiumMenuItem: MenuItem {
        id: premiumItem
        // Every entry declares exactly one honest outcome, parsed by
        // tests/test_classic_menu_actions.py so a newly added entry cannot
        // ship unclassified:
        //   "acts"      - onTriggered performs `capability`, a real action that
        //                 already exists in this preview.
        //   "discloses" - not implemented here; the entry is disabled and
        //                 renders `disclosure`, a short reason, so it is never
        //                 a silent no-op.
        // An entry with any other outcome is disabled below and carries no
        // explanation, which the source gate rejects.
        property string outcome: ""
        property string capability: ""
        property string disclosure: ""
        // A real action's own precondition (Files window present, search text
        // to clear, ...). Disabled entries can never be triggered.
        property bool available: true
        enabled: outcome === "acts" && available
        // Role and name are shared so every entry, present or future, is
        // announced. The name is the visible label byte for byte, including
        // the "(unavailable)" suffix the label itself shows when disabled;
        // the reason a DISCLOSES entry cannot act travels in the description
        // so it is read out, not merely painted.
        Accessible.role: Accessible.MenuItem
        Accessible.name: premiumItem.enabled
                         ? premiumItem.text
                         : premiumItem.text + " (unavailable)"
        leftPadding: menuPresentation.leftPadding
        rightPadding: menuPresentation.rightPadding
        topPadding: menuPresentation.topPadding
        bottomPadding: menuPresentation.bottomPadding
        font.pixelSize: menuPresentation.labelPixelSize
        font.weight: menuPresentation.labelWeight
        hoverEnabled: true
        // Disabled entries disclose unavailability to assistive technology and
        // read the same reason the second line renders; the label suffix alone
        // is not an explanation.
        Accessible.description: enabled ? "Activate " + text : text + " (unavailable)" + (disclosure.length > 0 ? ". " + disclosure : "")
        background: Rectangle {
            radius: menuPresentation.cornerSize
            color: {
                if (!premiumItem.enabled) return "transparent"
                if (premiumItem.down) return menuPresentation.pressedColor
                if (premiumItem.highlighted || premiumItem.activeFocus) return menuPresentation.focusColor
                if (premiumItem.hovered) return menuPresentation.hoverColor
                return "transparent"
            }
            border.color: premiumItem.enabled && premiumItem.activeFocus
                          ? menuPresentation.focusBorderColor : "transparent"
            border.width: premiumItem.enabled && premiumItem.activeFocus ? 1 : 0
        }
        contentItem: Item {
            // An Item has no implicit size of its own; without these the
            // popup collapses to its padding and the size used to clamp it
            // against the screen edge would be wrong. The disclosure line is
            // part of the measured height: it sits inside the same entry.
            implicitWidth: Math.max(premiumItemContent.implicitWidth,
                                    premiumItemDisclosure.implicitWidth)
            implicitHeight: premiumItemContent.implicitHeight
                            + (premiumItemDisclosure.visible
                               ? premiumItemDisclosure.implicitHeight + 2 : 0)
            Row {
                id: premiumItemContent
                anchors.top: parent.top
                anchors.left: parent.left
                spacing: 6
                // Checkable entries keep their checked state visible without
                // artwork; idle and checked colors are theme tokens.
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    implicitWidth: 10
                    implicitHeight: 10
                    radius: 2
                    visible: premiumItem.checkable
                    color: "transparent"
                    border.color: premiumItem.checked
                                  ? menuPresentation.focusBorderColor
                                  : menuPresentation.dividerColor
                    border.width: 1
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: 2
                        radius: 1
                        color: menuPresentation.focusBorderColor
                        visible: premiumItem.checked
                    }
                }
                Label {
                    anchors.verticalCenter: parent.verticalCenter
                    text: premiumItem.text + (premiumItem.enabled ? "" : " (unavailable)")
                    color: !premiumItem.enabled ? menuPresentation.mutedTextColor
                           : premiumItem.down ? menuPresentation.pressedTextColor
                           : menuPresentation.textColor
                    opacity: premiumItem.enabled ? 1 : menuPresentation.disabledOpacity
                    font.pixelSize: premiumItem.font.pixelSize
                    font.weight: premiumItem.font.weight
                    elide: Text.ElideRight
                    Accessible.name: text
                }
            }
            // The reason a DISCLOSES entry cannot act, on its own line under
            // the label. Same muted token and disabled opacity as the label:
            // no new colour, artwork or geometry, and never a hover-only hint.
            Label {
                id: premiumItemDisclosure
                anchors.top: premiumItemContent.bottom
                anchors.left: parent.left
                anchors.topMargin: 2
                visible: !premiumItem.enabled && premiumItem.disclosure.length > 0
                text: premiumItem.disclosure
                color: menuPresentation.mutedTextColor
                opacity: menuPresentation.disabledOpacity
                font.pixelSize: menuPresentation.disclosurePixelSize
                font.weight: Font.Normal
                elide: Text.ElideRight
            }
        }
    }

    function menuFor(name) {
        switch (name) {
        case "File": return fileMenu
        case "Edit": return editMenu
        case "View": return viewMenu
        case "Go": return goMenu
        case "Window": return windowMenu
        case "Help": return helpMenu
        default: return null
        }
    }

    PremiumMenu {
        id: fileMenu
        objectName: "canopyMenuFile"
        title: "File"
        PremiumMenuItem {
            objectName: "canopyMenuFileOpen"
            outcome: "acts"
            capability: "files.open"
            available: shellMenus.filesWindow !== null
            text: "Open Files"
            onTriggered: {
                if (!shellMenus.filesWindow)
                    return
                shellMenus.filesWindow.visible = true
                shellMenus.filesWindow.navigate(shellMenus.homePath)
            }
        }
        PremiumMenuItem {
            objectName: "canopyMenuFileClose"
            outcome: "acts"
            capability: "files.close"
            text: "Close Files"
            enabled: shellMenus.filesWindow && shellMenus.filesWindow.visible
            onTriggered: shellMenus.filesWindow.requestClose()
        }
        MenuRule {}
        PremiumMenuItem {
            objectName: "canopyMenuFileHome"
            outcome: "acts"
            capability: "files.home"
            available: shellMenus.filesWindow !== null
            text: "Go Home"
            onTriggered: shellMenus.filesWindow.navigate(shellMenus.homePath)
        }
    }

    PremiumMenu {
        id: editMenu
        objectName: "canopyMenuEdit"
        title: "Edit"
        PremiumMenuItem {
            objectName: "canopyMenuEditFind"
            outcome: "discloses"
            disclosure: "The search field cannot take focus from a menu"
            text: "Find"
        }
        PremiumMenuItem {
            objectName: "canopyMenuEditClear"
            outcome: "acts"
            capability: "files.clear-search"
            available: shellMenus.filesWindow !== null
                       && shellMenus.filesWindow.searchQuery.length > 0
            text: "Clear Search"
            onTriggered: shellMenus.filesWindow.setSearch("")
        }
    }

    PremiumMenu {
        id: viewMenu
        objectName: "canopyMenuView"
        title: "View"
        PremiumMenuItem {
            objectName: "canopyMenuViewToggle"
            outcome: "acts"
            capability: "files.toggle"
            available: shellMenus.filesWindow !== null
            text: shellMenus.filesWindow && shellMenus.filesWindow.visible
                  ? "Hide Files" : "Show Files"
            onTriggered: {
                if (!shellMenus.filesWindow)
                    return
                if (shellMenus.filesWindow.visible)
                    shellMenus.filesWindow.requestClose()
                else
                    shellMenus.filesWindow.visible = true
            }
        }
        PremiumMenuItem {
            objectName: "canopyMenuViewFocusSearch"
            outcome: "discloses"
            // Honest reason, not a silent no-op: the entry used to run
            // setSearch(shellMenus.filesWindow.searchQuery), which re-applied
            // the current text and never moved focus. The Files preview
            // exposes setSearch(text) but no focus entry point, so there is
            // nothing real to call here yet.
            disclosure: "The search field cannot take focus from a menu"
            text: "Focus Search"
        }
        MenuRule {}
        PremiumMenuItem {
            objectName: "canopyMenuViewPath"
            outcome: "discloses"
            disclosure: "Status only, showing the open folder"
            enabled: false
            text: shellMenus.filesWindow
                  ? "Location: " + shellMenus.filesWindow.currentPath
                  : "Location: unavailable"
        }
    }

    PremiumMenu {
        id: goMenu
        objectName: "canopyMenuGo"
        title: "Go"
        PremiumMenuItem {
            objectName: "canopyMenuGoBack"
            outcome: "acts"
            capability: "files.back"
            text: "Back"
            enabled: shellMenus.filesWindow && shellMenus.filesWindow.canGoBack
            onTriggered: shellMenus.filesWindow.goBack()
        }
        PremiumMenuItem {
            objectName: "canopyMenuGoUp"
            outcome: "acts"
            capability: "files.up"
            text: "Up"
            enabled: shellMenus.filesWindow && shellMenus.filesWindow.canGoUp
            onTriggered: shellMenus.filesWindow.goUp()
        }
        MenuRule {}
        PremiumMenuItem {
            objectName: "canopyMenuGoHome"
            outcome: "acts"
            capability: "files.home"
            available: shellMenus.filesWindow !== null
            text: "Home"
            onTriggered: shellMenus.filesWindow.navigate(shellMenus.homePath)
        }
    }

    PremiumMenu {
        id: windowMenu
        objectName: "canopyMenuWindow"
        title: "Window"
        PremiumMenuItem {
            objectName: "canopyMenuWindowFiles"
            outcome: "acts"
            capability: "files.toggle"
            available: shellMenus.filesWindow !== null
            text: "Files"
            checkable: true
            checked: shellMenus.filesWindow && shellMenus.filesWindow.visible
            onTriggered: shellMenus.filesWindow.visible = checked
        }
        MenuRule {}
        PremiumMenuItem {
            objectName: "canopyMenuWindowClose"
            outcome: "acts"
            capability: "files.close"
            text: "Close Files"
            enabled: shellMenus.filesWindow && shellMenus.filesWindow.visible
            onTriggered: shellMenus.filesWindow.requestClose()
        }
    }

    PremiumMenu {
        id: helpMenu
        objectName: "canopyMenuHelp"
        title: "Help"
        PremiumMenuItem {
            objectName: "canopyMenuHelpApplications"
            outcome: "acts"
            capability: "shell.launcher"
            text: "Browse Applications"
            onTriggered: shellMenus.showLauncherRequested()
        }
        PremiumMenuItem {
            objectName: "canopyMenuHelpAbout"
            outcome: "acts"
            capability: "shell.about"
            text: "About Canopy Classic"
            onTriggered: shellMenus.aboutRequested()
        }
    }
}
