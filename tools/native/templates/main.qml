/*
 * Canopy Classic - panel launcher applet (development baseline).
 *
 * WHAT THIS IS
 *   A launcher applet: a panel item that shows the Canopy mark and the short
 *   label "Canopy", and, when clicked, starts the packaged binary
 *   contents/bin/canopy-classic-spike once. It paints only its own item.
 *
 * WHAT THIS IS NOT
 *   It is not a shell and it is not a desktop containment. It does not own the
 *   desktop, does not draw a wallpaper, does not host other applets and does
 *   not replace plasmashell. The one compositor (KWin) and one shell
 *   (plasmashell) are untouched by this package.
 *
 * WHY THE ROOT IS PlasmoidItem AND NOT ContainmentItem
 *   plasmashell loads a containment's contents/ui/main.qml as the containment
 *   root and rejects every other type with the exact message:
 *     "The root item of .../contents/ui/main.qml must be of type ContainmentItem"
 *   A PlasmoidItem root therefore cannot be loaded as a containment - it can
 *   only ever be an applet. That is the intended role here, and the reason the
 *   package must not be pointed at a desktop containment ([Containments][1]).
 *
 * LAUNCH CONTRACT
 *   - one fixed program token: <package>/contents/bin/canopy-classic-spike,
 *     resolved from this file's own location, never from configuration, a
 *     caller-supplied string or a data source;
 *   - zero arguments (argv is the program itself);
 *   - the resolved path must match /^\/[A-Za-z0-9._\/-]+$/; anything carrying
 *     whitespace, quotes, '$', ';', '&', '|', backticks, globs or newlines is
 *     refused before it reaches the launcher and is reported in the tooltip;
 *   - at most one launch while a launch is in flight; the flag is cleared by
 *     the launcher's exit status, and a non-zero exit is reported in the
 *     tooltip instead of failing silently.
 *
 * KNOWN LIMITATION (stated, not hidden)
 *   Plasma 6.6 exposes no shell-free process API to applet QML. The only stock
 *   launcher is Plasma5Support's "executable" engine, and that engine runs its
 *   command with KProcess::setShellCommand (i.e. "/bin/sh -c"). The command it
 *   receives here is a single pre-validated path token with no arguments and
 *   no substitutions, so no caller-controlled shell text is ever evaluated -
 *   but the exec itself does pass through /bin/sh. This applet therefore does
 *   not claim "no shell"; it claims "no caller string, one fixed token".
 *   The child is a direct child of the process hosting the applet: it is not
 *   waited on and does not block the applet, but it is not reparented either.
 */
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasma5support as P5Support

PlasmoidItem {
    id: canopyLauncher

    readonly property string packageId: "org.kde.plasma.canopyclassic"
    readonly property string labelText: "Canopy"

    // Both paths come from this file's own location inside the installed
    // package; neither is configurable and neither comes from a caller.
    readonly property url markSource: Qt.resolvedUrl("../approved/brand/penguin-launcher.svg")
    readonly property string programPath: Qt.resolvedUrl("../bin/canopy-classic-spike").toString().replace(/^file:\/\//, "")

    // A single token: absolute, no whitespace, no shell metacharacters.
    readonly property var safeProgram: /^\/[A-Za-z0-9._\/-]+$/

    property bool launchInFlight: false
    property string launchFailure: ""
    property int launchCount: 0

    switchWidth: -1
    switchHeight: -1

    toolTipMainText: "Canopy Classic"
    toolTipSubText: {
        if (launchFailure.length > 0)
            return "Launch failed: " + launchFailure
        if (launchInFlight)
            return "Canopy Classic is starting or already running."
        return "Click to start Canopy Classic. Launcher applet only - not a desktop containment."
    }

    Component.onCompleted: {
        if (!safeProgram.test(programPath))
            launchFailure = "packaged binary path rejected: " + programPath
    }

    function launchOnce() {
        if (launchInFlight)
            return
        if (!safeProgram.test(programPath)) {
            launchFailure = "packaged binary path rejected"
            return
        }
        launchFailure = ""
        launchInFlight = true
        launchCount += 1
        // One journal line per launch attempt: the applet must never fail
        // silently, and plasmashell's journal is the only place a panel item
        // can report what it did.
        console.log("canopy-launcher: start " + programPath)
        launcher.connectSource(programPath)
    }

    P5Support.DataSource {
        id: launcher
        engine: "executable"
        connectedSources: []

        onNewData: function (sourceName, data) {
            const code = Number(data["exit code"])
            const stderrText = String(data["stderr"] || "").trim()
            const firstStderrLine = stderrText.length > 0 ? stderrText.split("\n")[0] : ""
            if (code !== 0) {
                const detail = firstStderrLine.length > 0 ? ": " + firstStderrLine : ""
                canopyLauncher.launchFailure = "exit " + code + detail
            }
            console.log("canopy-launcher: exit " + code
                        + (firstStderrLine.length > 0 ? " stderr=" + firstStderrLine : ""))
            canopyLauncher.launchInFlight = false
            disconnectSource(sourceName)
        }
    }

    component CanopyPanelItem: Item {
        id: face

        // At least 24 px tall and at least as wide as mark + label.
        // The 80 px floor is 18 px mark + 5 px spacing + 47 px label + 10 px
        // padding. The Layout.* lines are the panel sizing contract: without
        // them plasmashell gives the applet a square slot of the panel's inner
        // height and the label is clipped at the right screen edge.
        implicitHeight: Math.max(24, faceRow.implicitHeight + 6)
        implicitWidth: Math.max(80, faceRow.implicitWidth + 10)
        Layout.minimumWidth: 80
        Layout.preferredWidth: Math.max(80, faceRow.implicitWidth + 10)
        Layout.minimumHeight: 24
        Layout.fillHeight: true
        Layout.alignment: Qt.AlignVCenter

        Accessible.role: Accessible.Button
        Accessible.name: "Canopy Classic launcher"
        Accessible.description: "Starts Canopy Classic. Launcher applet, not a desktop containment."
        Accessible.onPressAction: canopyLauncher.launchOnce()

        Rectangle {
            anchors.fill: parent
            radius: 4
            color: Kirigami.Theme.highlightColor
            opacity: mouse.containsMouse ? 0.25 : 0.0
            Behavior on opacity { NumberAnimation { duration: 90 } }
        }

        Row {
            id: faceRow
            anchors.centerIn: parent
            spacing: 5

            Image {
                id: canopyMark
                anchors.verticalCenter: parent.verticalCenter
                source: canopyLauncher.markSource
                sourceSize.width: 18
                sourceSize.height: 18
                width: 18
                height: 18
                smooth: true
                fillMode: Image.PreserveAspectFit
                Accessible.ignored: true
            }

            Text {
                id: canopyLabel
                anchors.verticalCenter: parent.verticalCenter
                text: canopyLauncher.labelText
                color: Kirigami.Theme.textColor
                font: Kirigami.Theme.defaultFont
                Accessible.ignored: true
            }
        }

        MouseArea {
            id: mouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: canopyLauncher.launchOnce()
        }
    }

    compactRepresentation: CanopyPanelItem {}

    fullRepresentation: CanopyPanelItem {}
}
