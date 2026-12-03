import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Classic settings panel. Fail closed by construction: no setting is guessed,
// no privileged host change is performed, no new event topic or daemon is
// created, and none of the approved artwork/geometry is modified. Availability
// and disclosure text come only from trusted host contracts. The single
// persisted preference uses the reduced-motion value domain from
// canopy_features/accessibility/reduced_motion_contract.py; everything else is
// visibly disclosed as unavailable until a real host adapter exists.
FocusScope {
    id: settingsPanel
    objectName: "canopySettingsPanel"

    property bool opened: false
    // Optional trusted host adapter exposing view(key) -> QVariantMap and
    // setPreference(key, value) -> bool. Absent by default: no fake settings.
    property var controller: null
    property string settingsApp: "Settings"
    property string selectionMessage: ""
    // Bumped after a save so every row binding re-reads viewFor(); the
    // deliberate read below is what makes a saved value appear immediately.
    property int storeRevision: 0
    readonly property var keys: [
        "reduced_motion", "network", "audio", "power",
        "session", "shell_pack", "notifications", "theme"
    ]
    readonly property int rowCount: keys.length

    signal preferenceChanged(string key, string value)
    signal settingsLaunchFailed(string key)

    // ND-041 state binding only. The compiled shell registers the same
    // read-only preference bridge as `canopySettingsPreferences` and injects it
    // as `controller`. Prefer an explicitly injected controller; fall back to
    // the registered context source only when it satisfies the trusted view
    // shape. No timer, file, socket, process or second preference store.
    function trustedController(candidate) {
        return candidate !== null
                && typeof candidate === "object"
                && typeof candidate.view === "function"
                && typeof candidate.setPreference === "function"
                ? candidate : null
    }

    function preferencesController() {
        var injected = trustedController(controller)
        if (injected)
            return injected
        if (typeof canopySettingsPreferences !== "undefined")
            return trustedController(canopySettingsPreferences)
        return null
    }

    function bridgeReady() {
        return typeof canopySystemLaunchEnabled !== "undefined"
                && canopySystemLaunchEnabled === true
                && typeof canopySystemLauncher !== "undefined"
                && canopySystemLauncher !== null
                && typeof canopySystemLauncher.canLaunch === "function"
                && canopySystemLauncher.canLaunch(settingsApp)
    }

    function titleFor(key) {
        switch (key) {
        case "reduced_motion": return "Reduced motion"
        case "network": return "Network"
        case "audio": return "Sound"
        case "power": return "Power"
        case "session": return "Session"
        case "shell_pack": return "Shell pack"
        case "notifications": return "Notifications"
        case "theme": return "Appearance"
        default: return "Unknown"
        }
    }

    function allowedValues(key) {
        if (key === "reduced_motion")
            return ["unset", "full", "reduce"]
        if (key === "theme")
            return ["system", "light", "dark"]
        return []
    }

    // The compiled host store owns reduced motion. Appearance is persisted by
    // the Theme token owner through the same QSettings store until a host
    // adapter exposes a durable theme key; a host that does expose one always
    // wins, so this fallback never shadows a real store.
    function controllerThemeAvailable() {
        var adapter = preferencesController()
        if (!adapter || typeof adapter.view !== "function")
            return false
        try {
            var supplied = adapter.view("theme")
            return supplied !== null && typeof supplied === "object"
                    && supplied.available === true
                    && allowedValues("theme").indexOf(supplied.value) >= 0
        } catch (error) {
            return false
        }
    }

    function localThemeView() {
        return {
            key: "theme",
            title: titleFor("theme"),
            value: focusTheme.themePreference,
            available: true,
            disclosure: "Applied immediately; saved in the Classic preference store",
            source: "theme_tokens"
        }
    }

    function notifyThemeChanged(value) {
        var targets = []
        if (typeof canopyPreferencesStore !== "undefined"
                && canopyPreferencesStore !== null)
            targets.push(canopyPreferencesStore)
        if (typeof canopySettingsPreferences !== "undefined"
                && canopySettingsPreferences !== null)
            targets.push(canopySettingsPreferences)
        for (var i = 0; i < targets.length; ++i) {
            try {
                targets[i].preferenceChanged("theme", value)
            } catch (error) {
                // The durable value is already applied; a store without the
                // notification signal simply updates on its next read.
            }
        }
    }

    // Stable fallback used when no trusted model is registered. It describes
    // absence instead of inventing state or writing any durable value.
    function fallbackView(key) {
        var closed = "Unavailable — no persisted preference store"
        return {
            key: key,
            title: titleFor(key),
            value: "",
            available: false,
            disclosure: closed,
            source: "none"
        }
    }

    function viewFor(key) {
        if (storeRevision < 0)
            return fallbackView(key)
        var adapter = preferencesController()
        if (adapter) {
            let supplied = null
            try {
                supplied = adapter.view(key)
            } catch (error) {
                supplied = null
            }
            if (supplied && typeof supplied === "object"
                    && supplied.key === key
                    && typeof supplied.title === "string"
                    && supplied.title.length <= 64
                    && typeof supplied.value === "string"
                    && supplied.value.length <= 16
                    && typeof supplied.available === "boolean"
                    && typeof supplied.disclosure === "string"
                    && supplied.disclosure.length <= 128
                    && typeof supplied.source === "string"
                    && supplied.source.length <= 64
                    && /^[\x20-\x7e]*$/.test(supplied.source)) {
                const allowed = allowedValues(key)
                // Unavailable rows must carry no value at all; a stored value
                // is accepted only for the one contract-backed key.
                const valueFits = allowed.length === 0
                        ? supplied.value === ""
                        : (supplied.available
                           && allowed.indexOf(supplied.value) >= 0)
                if (valueFits)
                    return supplied
            }
        }
        if (key === "theme")
            return localThemeView()
        return fallbackView(key)
    }

    function canSet(key, value) {
        var allowed = allowedValues(key)
        var view = viewFor(key)
        return allowed.length > 0 && allowed.indexOf(value) >= 0
                && view.available === true
    }

    function setValue(key, value) {
        if (!canSet(key, value)) {
            selectionMessage = titleFor(key) + " — " + viewFor(key).disclosure
            return false
        }
        if (key === "theme" && !controllerThemeAvailable()) {
            var applied = focusTheme.applyThemePreference(value)
            storeRevision = storeRevision + 1
            if (applied && focusTheme.themePreference === value) {
                selectionMessage = "Applied " + titleFor(key).toLowerCase()
                        + "; theme updates immediately"
                preferenceChanged(key, value)
                notifyThemeChanged(value)
                return true
            }
            selectionMessage = titleFor(key)
                    + " — Unavailable — could not persist preference"
            return false
        }
        var accepted = preferencesController().setPreference(key, value)
        if (accepted === true) {
            selectionMessage = "Applied " + titleFor(key).toLowerCase()
                    + "; visual state updates immediately"
            storeRevision = storeRevision + 1
            preferenceChanged(key, value)
        } else {
            selectionMessage = titleFor(key)
                    + " — Unavailable — could not persist preference"
        }
        return accepted === true
    }

    function openSystemSettings() {
        if (!bridgeReady()) {
            selectionMessage = "System Settings — "
                    + "Unavailable — host control bridge disabled"
            settingsLaunchFailed("system_settings")
            return
        }
        // Existing opt-in host bridge only: no process API or shell command.
        if (canopySystemLauncher.launch(settingsApp))
            selectionMessage = "Opened system Settings through the host bridge"
        else {
            selectionMessage = "Settings bridge could not open system Settings"
            settingsLaunchFailed("system_settings")
        }
    }

    function openPanel() {
        selectionMessage = ""
        focusTheme.reloadPreferences()
        storeRevision = storeRevision + 1
        settingsPanel.claimOverlayFocus()
    }
    function closePanel() {
        return settingsPanel.closeTopmostOverlay()
    }
    function dismissPanel() {
        opened = false
        selectionMessage = ""
        settingsPanel.releaseOverlayFocus()
    }
    function togglePanel() {
        if (opened) closePanel()
        else openPanel()
    }

    // ---- Explicit overlay focus stack ------------------------------------
    // Escape precedence, topmost first: menu, launcher, quick controls,
    // settings, notifications. One owner is held by one shared stack
    // object, so focus is decided by this state, never by z-order.
    readonly property string overlayId: "settings"
    readonly property int escapePrecedence: 4
    property Item previousFocusItem: null
    property bool siblingWatchConnected: false

    Theme { id: focusTheme }

    // One explicit stack object is shared by every Classic overlay. Any
    // overlay may be the first to open; the carrier is discovered by
    // objectName, never by z-order.
    QtObject {
        id: localOverlayFocusStack
        property string owner: ""
        property int priority: 99
        property var handlers: ({})
        property var meta: ({})
    }
    readonly property QtObject focusStackCarrier: localOverlayFocusStack

    function overlayHost() {
        return Window.window ? Window.window.contentItem : null
    }

    function overlayStack() {
        var host = overlayHost()
        var names = ["canopyApplicationLauncher", "canopySettingsPanel",
                     "canopyNotificationCenterOverlay", "canopyQuickControlsOverlay"]
        for (var i = 0; i < names.length; ++i) {
            var item = findOverlayItem(host, names[i])
            if (item && item.focusStackCarrier)
                return item.focusStackCarrier
        }
        return localOverlayFocusStack
    }

    function findOverlayItem(item, name) {
        if (!item)
            return null
        if (item.objectName === name)
            return item
        var children = item.children || []
        for (var i = 0; i < children.length; ++i) {
            var found = findOverlayItem(children[i], name)
            if (found)
                return found
        }
        return null
    }

    function menusOwner(item) {
        if (!item)
            return null
        if (typeof item.menuFor === "function")
            return item
        var children = item.children || []
        for (var i = 0; i < children.length; ++i) {
            var found = menusOwner(children[i])
            if (found)
                return found
        }
        return null
    }

    function closeShellMenus() {
        var bar = findOverlayItem(overlayHost(), "canopyShellMenuBar")
        var owner = menusOwner(bar)
        if (!owner)
            return false
        var names = ["File", "Edit", "View", "Go", "Window", "Help"]
        var closed = false
        for (var i = 0; i < names.length; ++i) {
            var menu = owner.menuFor(names[i])
            if (menu && menu.visible) {
                menu.close()
                closed = true
            }
        }
        return closed
    }

    function closeUnownedOverlays() {
        var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
        if (quick && quick !== settingsPanel && quick.opened === true
                && typeof quick.closeControls === "function")
            quick.closeControls()
        closeShellMenus()
    }

    function watchSiblingOverlays() {
        var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
        if (!quick || siblingWatchConnected)
            return
        siblingWatchConnected = true
        quick.openedChanged.connect(function() {
            if (quick.opened && settingsPanel.opened)
                settingsPanel.dismissPanel()
        })
    }

    function collectFocusTargets(item, out) {
        if (!item)
            return out
        if (item !== settingsPanel && item.visible === true
                && item.enabled === true && item.activeFocusOnTab === true)
            out.push(item)
        var children = item.children || []
        for (var i = 0; i < children.length; ++i)
            collectFocusTargets(children[i], out)
        return out
    }

    function focusTargets() {
        return collectFocusTargets(settingsPanel, [])
    }

    function focusFirst() {
        var targets = focusTargets()
        if (targets.length > 0)
            targets[0].forceActiveFocus()
        else
            settingsPanel.forceActiveFocus()
    }

    function focusCycle(step) {
        var targets = focusTargets()
        if (targets.length === 0)
            return false
        var current = Window.window ? Window.window.activeFocusItem : null
        var index = targets.indexOf(current)
        if (index < 0)
            index = step > 0 ? -1 : 0
        var next = (index + step + targets.length) % targets.length
        targets[next].forceActiveFocus()
        return true
    }

    function focusCycleNext() {
        return focusCycle(1)
    }

    function focusCyclePrevious() {
        return focusCycle(-1)
    }

    function claimOverlayFocus() {
        var stack = overlayStack()
        if (stack) {
            var keys = []
            for (var key in stack.handlers)
                keys.push(key)
            for (var i = 0; i < keys.length; ++i) {
                if (keys[i] !== overlayId
                        && typeof stack.handlers[keys[i]] === "function")
                    stack.handlers[keys[i]]()
            }
            delete stack.meta[overlayId]
            stack.handlers[overlayId] = function() {
                settingsPanel.dismissPanel()
            }
            stack.meta[overlayId] = { priority: escapePrecedence, open: true }
            stack.owner = overlayId
            stack.priority = escapePrecedence
        }
        closeUnownedOverlays()
        previousFocusItem = Window.window ? Window.window.activeFocusItem : null
        opened = true
        focusFirst()
        watchSiblingOverlays()
    }

    function releaseOverlayFocus() {
        var stack = overlayStack()
        if (stack) {
            delete stack.handlers[overlayId]
            delete stack.meta[overlayId]
            if (stack.owner === overlayId) {
                stack.owner = ""
                stack.priority = 99
            }
        }
        if (previousFocusItem && previousFocusItem.visible === true
                && previousFocusItem.enabled === true)
            previousFocusItem.forceActiveFocus()
        previousFocusItem = null
    }

    function topmostOverlay() {
        var best = ""
        var bestPriority = 1000
        var stack = overlayStack()
        if (stack) {
            for (var key in stack.meta) {
                var meta = stack.meta[key]
                if (meta.open === true && meta.priority < bestPriority) {
                    best = key
                    bestPriority = meta.priority
                }
            }
        }
        var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
        if (quick && quick.opened === true && 3 < bestPriority) {
            best = "quick_controls"
            bestPriority = 3
        }
        return best
    }

    function closeTopmostOverlay() {
        if (closeShellMenus())
            return true
        var top = topmostOverlay()
        if (top === overlayId) {
            settingsPanel.dismissPanel()
            return true
        }
        if (top === "quick_controls") {
            var quick = findOverlayItem(overlayHost(), "canopyQuickControlsOverlay")
            if (quick && typeof quick.closeControls === "function") {
                quick.closeControls()
                return true
            }
        }
        var stack = overlayStack()
        if (stack && typeof stack.handlers[top] === "function") {
            stack.handlers[top]()
            return true
        }
        if (settingsPanel.opened) {
            settingsPanel.dismissPanel()
            return true
        }
        return false
    }

    visible: opened
    focus: opened
    Keys.onEscapePressed: settingsPanel.closePanel()
    Keys.onTabPressed: function(event) {
        settingsPanel.focusCycleNext()
        event.accepted = true
    }
    Keys.onBacktabPressed: function(event) {
        settingsPanel.focusCyclePrevious()
        event.accepted = true
    }

    Rectangle {
        anchors.fill: parent
        color: focusTheme.modalScrim
        MouseArea {
            anchors.fill: parent
            onClicked: settingsPanel.closePanel()
        }
    }

    Rectangle {
        id: panel
        objectName: "canopySettingsPanelCard"
        anchors.centerIn: parent
        width: Math.min(parent.width - 42, 540)
        height: Math.min(parent.height - 50, 468)
        radius: 22
        color: focusTheme.panelSurface
        border.width: 1
        border.color: focusTheme.panelBorder
        clip: true

        Label {
            id: heading
            anchors.top: parent.top
            anchors.topMargin: 14
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Settings"
            color: focusTheme.headingText
            font.pixelSize: 19
            font.weight: Font.DemiBold
            Accessible.name: "Settings"
        }
        Label {
            id: subheading
            anchors.top: heading.bottom
            anchors.topMargin: 3
            anchors.horizontalCenter: parent.horizontalCenter
            width: panel.width - 36
            text: "Preferences are saved locally; unavailable settings stay disabled"
            color: focusTheme.muted
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }

        Flickable {
            id: rowsViewport
            anchors.top: subheading.bottom
            anchors.topMargin: 10
            anchors.left: panel.left
            anchors.right: panel.right
            anchors.bottom: message.top
            anchors.bottomMargin: 6
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            contentWidth: width
            contentHeight: rowsColumn.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            Column {
                id: rowsColumn
                width: rowsViewport.width
                spacing: 4

                Repeater {
                    model: settingsPanel.keys
                    delegate: Rectangle {
                        id: settingRow
                        required property string modelData
                        objectName: "canopySettingsRow"
                        width: rowsColumn.width
                        height: 40
                        radius: 12
                        color: focusTheme.rowSurface
                        border.width: 1
                        border.color: focusTheme.rowBorder
                        Accessible.name: settingsPanel.titleFor(modelData)
                                + " setting"

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 8
                            anchors.rightMargin: 8
                            anchors.topMargin: 4
                            anchors.bottomMargin: 4
                            spacing: 8

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Label {
                                    objectName: "canopySettingsTitle"
                                    Layout.fillWidth: true
                                    text: settingsPanel.viewFor(modelData).title
                                    color: focusTheme.foreground
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                }
                                Label {
                                    id: disclosureLabel
                                    objectName: "canopySettingsDisclosure"
                                    Layout.fillWidth: true
                                    text: settingsPanel.viewFor(modelData).disclosure
                                    color: focusTheme.muted
                                    font.pixelSize: 10
                                    elide: Text.ElideRight
                                    Accessible.name: text
                                }
                            }

                            Repeater {
                                id: optionButtons
                                model: settingsPanel.allowedValues(modelData)
                                delegate: Button {
                                    id: optionButton
                                    required property string modelData
                                    objectName: "canopySettingsOptionButton"
                                    Layout.preferredHeight: 24
                                    checkable: true
                                    text: {
                                        switch (modelData) {
                                        case "unset": return "Default"
                                        case "full": return "Full"
                                        case "reduce": return "Reduce"
                                        case "system": return "System"
                                        case "light": return "Light"
                                        case "dark": return "Dark"
                                        default: return modelData
                                        }
                                    }
                                    enabled: settingsPanel.canSet(settingRow.modelData,
                                                                  modelData)
                                    checked: enabled && settingsPanel.viewFor(
                                                   settingRow.modelData).value === modelData
                                    hoverEnabled: true
                                    activeFocusOnTab: true
                                    Accessible.name: settingsPanel.titleFor(
                                                          settingRow.modelData)
                                                      + " " + text
                                    Accessible.description: disclosureLabel.text
                                    onClicked: settingsPanel.setValue(
                                                   settingRow.modelData, modelData)
                                    Keys.onTabPressed: function(event) {
                                        settingsPanel.focusCycleNext()
                                        event.accepted = true
                                    }
                                    Keys.onBacktabPressed: function(event) {
                                        settingsPanel.focusCyclePrevious()
                                        event.accepted = true
                                    }
                                    background: Rectangle {
                                        radius: 8
                                        color: optionButton.enabled
                                               && (optionButton.hovered
                                                   || optionButton.checked)
                                               ? focusTheme.controlHover : focusTheme.controlSurface
                                        border.width: optionButton.activeFocus ? 2 : 1
                                        border.color: optionButton.activeFocus
                                                      ? focusTheme.accent
                                                      : focusTheme.panelBorder
                                    }
                                    contentItem: Label {
                                        text: optionButton.text
                                        color: optionButton.enabled
                                               ? focusTheme.foreground : focusTheme.muted
                                        font.pixelSize: 10
                                        verticalAlignment: Text.AlignVCenter
                                        horizontalAlignment: Text.AlignHCenter
                                    }
                                }
                            }

                            Button {
                                id: unavailableButton
                                objectName: "canopySettingsUnavailableButton"
                                visible: optionButtons.count === 0
                                Layout.preferredHeight: 24
                                text: "Unavailable"
                                enabled: false
                                Accessible.name: settingsPanel.titleFor(modelData)
                                        + " unavailable"
                                Accessible.description: disclosureLabel.text
                                background: Rectangle {
                                    radius: 8
                                    color: focusTheme.controlSurface
                                    border.width: 1
                                    border.color: focusTheme.panelBorder
                                }
                                contentItem: Label {
                                    text: unavailableButton.text
                                    color: focusTheme.muted
                                    font.pixelSize: 10
                                    verticalAlignment: Text.AlignVCenter
                                    horizontalAlignment: Text.AlignHCenter
                                }
                            }
                        }
                    }
                }
            }
        }

        Label {
            id: message
            objectName: "canopySettingsMessage"
            anchors.left: panel.left
            anchors.right: panel.right
            anchors.bottom: systemButton.top
            anchors.bottomMargin: 4
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            text: settingsPanel.selectionMessage
            color: focusTheme.messageText
            font.pixelSize: 10
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            Accessible.name: text
            Accessible.role: Accessible.AlertMessage
            Accessible.ignored: message.text === ""
            // A11Y-ANNOUNCE-BEGIN
            property bool a11yAnnounceReady: false
            Component.onCompleted: a11yAnnounceReady = true
            onTextChanged: {
                if (text === "" || !a11yAnnounceReady)
                    return;
                if (typeof canopyStatusAnnouncer === "undefined") {
                    Accessible.announce(text, Accessible.Assertive);
                    return;
                }
                if (canopyStatusAnnouncer.nativeAnnounceAvailable)
                    Accessible.announce(text, Accessible.Assertive);
                else
                    canopyStatusAnnouncer.announce(message, text);
            }
            // A11Y-ANNOUNCE-END
        }

        Button {
            id: systemButton
            objectName: "canopySettingsOpenSystem"
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 12
            Layout.preferredHeight: 26
            text: "Open system Settings"
            enabled: settingsPanel.bridgeReady()
            hoverEnabled: true
            activeFocusOnTab: true
            Accessible.name: text
            Accessible.description: enabled
                    ? "Opens the system Settings app through the host bridge"
                    : "Unavailable — host control bridge disabled"
            onClicked: settingsPanel.openSystemSettings()
            Keys.onTabPressed: function(event) {
                settingsPanel.focusCycleNext()
                event.accepted = true
            }
            Keys.onBacktabPressed: function(event) {
                settingsPanel.focusCyclePrevious()
                event.accepted = true
            }
            background: Rectangle {
                radius: 8
                color: systemButton.enabled
                       && (systemButton.hovered || systemButton.activeFocus)
                       ? focusTheme.controlHover : focusTheme.controlSurface
                border.width: systemButton.activeFocus ? 2 : 1
                border.color: systemButton.activeFocus ? focusTheme.accent
                                                       : focusTheme.panelBorder
            }
            contentItem: Label {
                text: systemButton.text
                color: systemButton.enabled ? focusTheme.foreground : focusTheme.muted
                font.pixelSize: 11
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: Text.AlignHCenter
            }
        }
    }
}
