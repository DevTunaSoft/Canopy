import QtQuick 2.15
import QtQuick.Controls 2.15
import Canopy.Modern 1.0

// Minimal window host for the standalone compiled spike. The Modern pack
// itself stays an Item descriptor; this is the only QQuickWindow and it starts
// no service, compositor, timer or poller.
ApplicationWindow {
    id: modernShellWindow
    objectName: "canopyModernShellWindow"
    visible: true
    width: 1280
    height: 720
    title: qsTr("Canopy Modern taskbar spike")
    color: "#101010"

    Main {
        id: modernTaskbar
        objectName: "canopyModernTaskbarCompiled"
        anchors.fill: parent
    }
}
