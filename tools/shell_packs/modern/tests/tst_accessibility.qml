// QML TestCase for the spike's OWN Accessible control group (main.cpp-hosted).
// It asserts real QML object properties and keyboard behaviour, not text.
// The root must be an Item: qmltestrunner hosts it in a QQuickView, which
// rejects a Window as its root object.
import QtQuick
import QtQuick.Controls
import QtTest

TestCase {
    id: accessibilityTest
    name: "accessibility"
    when: windowShown
    width: 800
    height: 600

    property Component groupComponent: Qt.createComponent(Qt.resolvedUrl("../ui/SpikeControls.qml"))
    property Item controls: null

    function initTestCase() {
            compare(groupComponent.status, Component.Ready,
                    "SpikeControls.qml component: " + groupComponent.errorString())
            controls = groupComponent.createObject(accessibilityTest)
            verify(controls !== null, "Accessible control group object created")
            compare(controls.objectName, "canopyModernSpikeAccessibleControls")
            controls.x = 12
            controls.y = 12
        }

        function cleanupTestCase() {
            if (controls)
                controls.destroy()
        }

        function test_every_interactive_control_has_name_and_role() {
            compare(controls.interactiveControls.length, 4)
            for (var i = 0; i < controls.interactiveControls.length; ++i) {
                var control = controls.interactiveControls[i]
                verify(control.Accessible.name !== "", "non-empty Accessible.name")
                compare(control.Accessible.role, Accessible.Button)
                verify(control.activeFocusOnTab, "control is tab-focusable")
            }
        }

        function test_tab_reaches_controls_and_enter_activates() {
            controls.lastActivation = ""
            controls.interactiveControls[0].forceActiveFocus()
            verify(controls.interactiveControls[0].activeFocus)
            keyClick(Qt.Key_Tab)
            verify(controls.interactiveControls[1].activeFocus,
                   "Tab reaches the second control")
            keyClick(Qt.Key_Return)
            compare(controls.lastActivation, "files")
        }

        function test_space_activates_a_focused_control() {
            controls.lastActivation = ""
            controls.interactiveControls[2].forceActiveFocus()
            keyClick(Qt.Key_Space)
            compare(controls.lastActivation, "browser")
        }

        function test_overflow_disclosure_is_keyboard_reachable() {
            var disclosure = controls.interactiveControls[3]
            controls.overflowOpen = false
            disclosure.forceActiveFocus()
            verify(disclosure.activeFocus)
            keyClick(Qt.Key_Return)
            verify(controls.overflowOpen)
            compare(disclosure.text, "Close overflow")
            keyClick(Qt.Key_Space)
            verify(!controls.overflowOpen)
            compare(disclosure.text, "Open overflow")
        }
}
