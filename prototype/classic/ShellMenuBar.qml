import QtQuick
import QtQuick.Controls

// Original, macOS-familiar menus for the Classic prototype. Every item acts
// on the in-preview Files window through its explicit interface. No session
// services, global shortcuts, shell commands or copied artwork are involved.
Item {
    id: shellMenus
    objectName: "canopyShellMenuBar"

    // filesPreview is supplied by Main.qml. The interface used below is:
    // currentPath, searchQuery, canGoBack, canGoUp; navigate(string), goBack(),
    // goUp(), setSearch(string), requestClose(); closed().
    property var filesWindow: null
    property string homePath: "Home"

    signal showLauncherRequested()
    signal aboutRequested()

    // The bar owns the palette instance and hands it to the deferred popup
    // payload. All presentation values come from the existing Theme tokens:
    // no new color, artwork, geometry, timer, daemon or menu action.
    Theme { id: menuTheme }

    readonly property var menuPresentation: menusLoader.item
                                            ? menusLoader.item.presentation
                                            : null

    // Bounded nonvisual startup change: the six approved popups live in their
    // own QML document and are neither compiled into the resting scene nor
    // instantiated until a menu is actually opened. Stable proxies keep the
    // menuFor()/open()/visible contract unchanged for Main.qml and self-tests.
    Loader {
        id: menusLoader
        active: false
        source: "ShellMenuPopupSet.qml"
        onLoaded: {
            menusLoader.item.menuPaletteSource = Qt.binding(function() { return menuTheme })
            menusLoader.item.filesWindow = Qt.binding(function() { return shellMenus.filesWindow })
            menusLoader.item.homePath = Qt.binding(function() { return shellMenus.homePath })
            // Replay the click that started this load. callLater lets the
            // interface bindings above settle before the popup reads them.
            if (pendingMenuRequest !== null) {
                const pending = pendingMenuRequest
                pendingMenuRequest = null
                Qt.callLater(function() {
                    if (menusLoader.item)
                        menusLoader.item.openMenuAt(pending.name, pending.anchor)
                })
            }
        }
    }

    Connections {
        target: menusLoader.item
        function onShowLauncherRequested() { shellMenus.showLauncherRequested() }
        function onAboutRequested() { shellMenus.aboutRequested() }
    }

    // A tooltip is a separate always-on-top window. One left over from the
    // control that opened a popup keeps painting over that popup, so the bar
    // hides the window-level tooltip whenever a menu is opened.
    function dismissToolTip() {
        if (typeof ToolTip.toolTip !== "undefined" && ToolTip.toolTip)
            ToolTip.toolTip.hide()
    }

    // A menu request that arrives before the loader has produced its item is
    // queued here and replayed from onLoaded. Requesting the popup and
    // returning immediately dropped the click: the bar highlighted, no
    // popup was created, and nothing retried the request.
    property var pendingMenuRequest: null

    // Delegates to the deferred popup set, loading it on first use and
    // remembering a request that the loader cannot serve yet.
    function openOwnedMenu(name, anchor) {
        if (!menusLoader.item) {
            pendingMenuRequest = { "name": name, "anchor": anchor }
            if (!menusLoader.active)
                menusLoader.active = true
            return false
        }
        pendingMenuRequest = null
        dismissToolTip()
        return menusLoader.item.openMenuAt(name, anchor)
    }

    // Stable proxies keep the menuFor()/open()/visible contract unchanged.
    // Each proxy also remembers the top-bar button that owns its popup, so
    // the popup opens beneath that button instead of at the window origin.
    QtObject {
        id: fileMenu
        property bool visible: menusLoader.item ? menusLoader.item.menuFor("File").visible : false
        property var anchorItem: null
        function open() { return shellMenus.openOwnedMenu("File", anchorItem) }
    }
    QtObject {
        id: editMenu
        property bool visible: menusLoader.item ? menusLoader.item.menuFor("Edit").visible : false
        property var anchorItem: null
        function open() { return shellMenus.openOwnedMenu("Edit", anchorItem) }
    }
    QtObject {
        id: viewMenu
        property bool visible: menusLoader.item ? menusLoader.item.menuFor("View").visible : false
        property var anchorItem: null
        function open() { return shellMenus.openOwnedMenu("View", anchorItem) }
    }
    QtObject {
        id: goMenu
        property bool visible: menusLoader.item ? menusLoader.item.menuFor("Go").visible : false
        property var anchorItem: null
        function open() { return shellMenus.openOwnedMenu("Go", anchorItem) }
    }
    QtObject {
        id: windowMenu
        property bool visible: menusLoader.item ? menusLoader.item.menuFor("Window").visible : false
        property var anchorItem: null
        function open() { return shellMenus.openOwnedMenu("Window", anchorItem) }
    }
    QtObject {
        id: helpMenu
        property bool visible: menusLoader.item ? menusLoader.item.menuFor("Help").visible : false
        property var anchorItem: null
        function open() { return shellMenus.openOwnedMenu("Help", anchorItem) }
    }

    // Compact-width reachability (e.g. 760x500): Main.qml keeps the six
    // approved top-bar buttons but hides Window and Help when compactLayout
    // is active. These non-visual shortcuts reach the same two existing menu
    // proxies by keyboard, without editing Main.qml or changing approved
    // geometry, artwork or menu actions. Alt+W / Alt+H are not registered by
    // the Classic shell (its bindings are Ctrl+Space, Ctrl+W, Ctrl+Shift+F
    // and Ctrl+Alt+N).
    Shortcut {
        objectName: "canopyWindowMenuReachabilityShortcut"
        sequence: "Alt+W"
        context: Qt.ApplicationShortcut
        onActivated: windowMenu.open()
    }
    Shortcut {
        objectName: "canopyHelpMenuReachabilityShortcut"
        sequence: "Alt+H"
        context: Qt.ApplicationShortcut
        onActivated: helpMenu.open()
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
}
