import QtQuick
import QtQuick.Controls
import QtQuick.Window

// Artist-authored, original SVG per application. Icons are pre-rendered/cached
// by Qt's SVG image plugin; no Canvas paint loops, effects or animation timers.
// These tiles remain visual demos until app launching is really implemented.
Button {
    id: tile
    objectName: "canopyDockTile"
    required property string iconName
    property bool previewActive: false
    signal activated(string applicationName)
    // Approved icon bytes are verified first, then drawn into a single
    // cached rounded-alpha image with a consistent inset and full-image fit.
    // This avoids square corners and keeps all imagery within the card.
    readonly property string iconUrl: canopyApprovedMode
        ? "image://canopy-dock/" + iconName.toLowerCase()
        : "qrc:/Canopy/Classic/assets/icons/"
          + iconName.toLowerCase() + ".svg"
    readonly property bool roundedArtActive: canopyApprovedMode
    readonly property bool iconReady: iconArt.status === Image.Ready
    width: 58
    height: 70
    implicitWidth: 58
    implicitHeight: 70
    padding: 0
    hoverEnabled: true
    onClicked: tile.activated(tile.iconName)
    Accessible.name: iconName + " preview"
    Accessible.description: "Original demonstration artwork, not a working app launcher"
    ToolTip.text: iconName === "Files" ? "Toggle Files preview" : iconName + " — preview only"
    // A tooltip is a separate always-on-top window and outlives the hover that
    // showed it, so it can keep painting over an overlay opened by keyboard.
    // Visibility is therefore a function of (hover, overlay open), not a
    // one-shot hide: reading each sibling overlay's visible property registers
    // it as a binding dependency, so an overlay that opens under an existing
    // tooltip takes the tooltip down without a pointer move. This is the same
    // dismissal contract the menu bar applies to its popups
    // (ShellMenuBar.dismissToolTip); the dock owns it here because the dock
    // tooltip is not the menu bar's.
    readonly property var overlaySurfaceNames: [
        "canopyApplicationLauncher",
        "canopyNotificationCenterOverlay",
        "canopyQuickControlsOverlay",
        "canopySettingsPanel"
    ]

    // Overlay surfaces are siblings under the window content item and are
    // visible only while open. A new overlay surface must be named here; the
    // dock-tooltip test fails when one is missing.
    function overlayOpen() {
        const host = tile.Window.window
        if (!host)
            return false
        const items = host.contentItem.children
        for (let i = 0; i < items.length; ++i) {
            const item = items[i]
            if (item && item !== tile && item.visible
                    && overlaySurfaceNames.indexOf(item.objectName) >= 0)
                return true
        }
        return false
    }

    ToolTip.visible: hovered && !tile.overlayOpen()
    background: Item {
        Rectangle {
            // Align the hover/focus halo with the icon, not the top of
            // the tall (70px) button. Keep an equal visual gap on both
            // sides of the 88px dock, at every tested resolution.
            anchors.centerIn: parent
            width: 56
            height: 56
            radius: 16
            visible: tile.hovered || tile.activeFocus
            color: tile.hovered ? "#30ffffff" : "#18ffffff"
            border.color: tile.activeFocus ? "#aac9f2ff" : "transparent"
            border.width: tile.activeFocus ? 2 : 0
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 2
            width: 5
            height: 5
            radius: 2.5
            color: "#2f4f69"
            visible: tile.previewActive
        }
    }
    contentItem: Item {
        Image {
            id: iconArt
            objectName: "canopyDockIcon"
            anchors.centerIn: parent
            // A centered 54px image inside a 70px dock tile leaves 8px
            // on top and bottom. The old topMargin: 2 pushed every icon
            // visually high, despite having correct rounded corners.
            width: 54
            height: 54
            source: tile.iconUrl
            sourceSize: Qt.size(192, 192)
            fillMode: Image.PreserveAspectFit
            asynchronous: false
            cache: true
            smooth: true
            Accessible.name: tile.iconName + " original dock artwork"
        }
    }
}
