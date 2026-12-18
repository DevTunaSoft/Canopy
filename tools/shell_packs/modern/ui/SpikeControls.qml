// The standalone spike's OWN single keyboard-operable control group.
// main.cpp instantiates this beside the read-only ui/Main.qml descriptor;
// tst_accessibility.qml creates the same qrc resource as a compiled object.
// No approved artwork, visual identity, pin store or host service is involved.

import QtQuick
import QtQuick.Controls

Item {
    id: root
    objectName: "canopyModernSpikeAccessibleControls"
    width: Math.max(controlsRow.width + 16, 720)
    height: controlsRow.height + 96

    property string lastActivation: ""
    property bool overflowOpen: false
    property var interactiveControls: [tileTerminal, tileFiles, tileBrowser, disclosureButton]

    function focusNext(from) {
        var at = interactiveControls.indexOf(from)
        if (at < 0)
            return
        interactiveControls[(at + 1) % interactiveControls.length].forceActiveFocus()
    }

    Rectangle {
        anchors.fill: parent
        color: "#1d2b3a"
        border.color: "#7a94ad"
        border.width: 1
    }

    Rectangle {
        width: parent.width
        height: 28
        color: "#2a4a68"
        Text {
            anchors.centerIn: parent
            color: "#e8f0f8"
            text: "Canopy Modern Spike - SYNTHETIC evidence"
        }
    }

    Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 16
        color: "#3a7d5a"
    }

    Row {
        id: controlsRow
        y: 40
        spacing: 6

        Button {
            id: tileTerminal
            objectName: "canopyModernSpikeControl_terminal"
            text: "Terminal"
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: "Activate Terminal"
            Accessible.description: "Synthetic compiled Modern spike task control"
            Keys.onReturnPressed: root.lastActivation = "terminal"
            Keys.onSpacePressed: root.lastActivation = "terminal"
            Keys.onTabPressed: (event) => { root.focusNext(tileTerminal); event.accepted = true }
            onClicked: root.lastActivation = "terminal"
        }

        Button {
            id: tileFiles
            objectName: "canopyModernSpikeControl_files"
            text: "Files"
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: "Activate Files"
            Accessible.description: "Synthetic compiled Modern spike task control"
            Keys.onReturnPressed: root.lastActivation = "files"
            Keys.onSpacePressed: root.lastActivation = "files"
            Keys.onTabPressed: (event) => { root.focusNext(tileFiles); event.accepted = true }
            onClicked: root.lastActivation = "files"
        }

        Button {
            id: tileBrowser
            objectName: "canopyModernSpikeControl_browser"
            text: "Browser"
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: "Activate Browser"
            Accessible.description: "Synthetic compiled Modern spike task control"
            Keys.onReturnPressed: root.lastActivation = "browser"
            Keys.onSpacePressed: root.lastActivation = "browser"
            Keys.onTabPressed: (event) => { root.focusNext(tileBrowser); event.accepted = true }
            onClicked: root.lastActivation = "browser"
        }

        Button {
            id: disclosureButton
            objectName: "canopyModernSpikeControl_overflow"
            text: root.overflowOpen ? "Close overflow" : "Open overflow"
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: "Toggle overflow disclosure"
            Accessible.description: "Synthetic compiled Modern spike overflow disclosure"
            Keys.onReturnPressed: root.overflowOpen = !root.overflowOpen
            Keys.onSpacePressed: root.overflowOpen = !root.overflowOpen
            Keys.onTabPressed: (event) => { root.focusNext(disclosureButton); event.accepted = true }
            onClicked: root.overflowOpen = !root.overflowOpen
        }
    }
}
