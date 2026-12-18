import QtQuick 2.15
import QtTest 1.2
import Canopy.Modern 1.0

// Compiled-offscreen accessibility contract for the Modern taskbar spike.
// Asserts on the real QML object tree: declared roles/names, tab stops and a
// keyboard-only activation/disclosure path. No AT-SPI, screen reader, native
// session or visual acceptance is claimed.
TestCase {
    id: root
    name: "accessibility"
    when: windowShown

    TaskbarModel { id: bridge }

    Main {
        id: bar
        width: 1280
        height: 720
    }

    function collect(object, prefix, out) {
        var children = object.children
        for (var i = 0; i < children.length; ++i) {
            var child = children[i]
            if (typeof child.objectName === "string" &&
                    child.objectName.indexOf(prefix) === 0)
                out.push(child)
            collect(child, prefix, out)
        }
        return out
    }

    function populate(count) {
        bridge.reset()
        for (var i = 0; i < count; ++i) {
            var id = "app-" + ("000" + i).slice(-3)
            bridge.addWindow(id, "App " + i)
            bridge.pin(id)
        }
        bar.hostWindows = bridge.hostWindows
        bar.pinnedApps = bridge.pinnedApps
        bar.overflowOpen = false
        bar.activationRequest = ""
    }

    function test_root_and_containers_are_addressable_nodes() {
        populate(16)
        compare(bar.Accessible.role, Accessible.Grouping)
        verify(bar.Accessible.name.length > 0)
        var panel = collect(bar, "canopyModernTaskbarOverflowPanel", [])[0]
        verify(panel !== undefined)
        compare(panel.Accessible.role, Accessible.PopupMenu)
        verify(panel.Accessible.name.length > 0)
    }

    function test_every_interactive_control_declares_role_and_name() {
        populate(16)
        bar.overflowOpen = true
        var tiles = collect(bar, "canopyModernTaskTile_", [])
        var overflow = collect(bar, "canopyModernTaskbarOverflow", [])
        var entries = collect(bar, "canopyModernOverflowEntry_", [])
        verify(tiles.length > 0)
        verify(overflow.length > 0)
        verify(entries.length > 0)

        for (var t = 0; t < tiles.length; ++t) {
            compare(tiles[t].Accessible.role, Accessible.Button)
            verify(tiles[t].Accessible.name.length > 0)
            verify(tiles[t].Accessible.description.length > 0)
            verify(tiles[t].activeFocusOnTab)
        }
        compare(overflow[0].Accessible.role, Accessible.Button)
        verify(overflow[0].Accessible.name.length > 0)
        verify(overflow[0].activeFocusOnTab)
        for (var e = 0; e < entries.length; ++e) {
            compare(entries[e].Accessible.role, Accessible.MenuItem)
            verify(entries[e].Accessible.name.length > 0)
            verify(entries[e].activeFocusOnTab)
        }

        // Decorative visual children must stay out of the accessibility tree.
        // The MouseArea is an input-only item and has no a11y node; the two
        // visual children (border Rectangle and label Text) are explicitly
        // ignored so the tile's own role/name is the one announced.
        var tile = collect(bar, "canopyModernTaskTile_", [])[0]
        var hidden = 0
        for (var d = 0; d < tile.children.length; ++d)
            if (tile.children[d].Accessible.ignored)
                ++hidden
        verify(hidden >= 2)
    }

    function test_keyboard_only_activation_and_disclosure() {
        populate(16)
        var tiles = collect(bar, "canopyModernTaskTile_", [])
        var tile = tiles[0]
        verify(tile !== undefined)
        tile.forceActiveFocus()
        verify(tile.activeFocus)
        keyClick(Qt.Key_Return)
        compare(bar.activationRequest, "app-000")

        var overflow = collect(bar, "canopyModernTaskbarOverflow", [])[0]
        verify(overflow !== undefined)
        overflow.forceActiveFocus()
        verify(overflow.activeFocus)
        keyClick(Qt.Key_Space)
        verify(bar.overflowOpen)

        var entry = collect(bar, "canopyModernOverflowEntry_", [])[0]
        verify(entry !== undefined)
        entry.forceActiveFocus()
        keyClick(Qt.Key_Return)
        compare(bar.activationRequest, "app-012")
        verify(!bar.overflowOpen)
    }

    function test_badge_is_a_count_not_a_colour_only_cue() {
        bridge.reset()
        bridge.addWindow("alpha", "Alpha")
        bridge.setBadgeDocument('{"status":"ok","counts":{"alpha":7}}')
        bar.hostWindows = bridge.hostWindows
        bar.pinnedApps = bridge.pinnedApps
        bar.notificationBadges = bridge.badgeDocumentObject()
        compare(bar.notificationUnreadTotal, 7)
        var badge = collect(bar, "canopyModernNotificationBadge", [])[0]
        verify(badge !== undefined)
        verify(badge.Accessible.name.indexOf("7") >= 0)
        verify(!badge.activeFocusOnTab)
    }
}
