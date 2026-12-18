import QtQuick 2.15
import QtTest 1.2
import Canopy.Modern 1.0

// Compiled-offscreen contract for the Modern taskbar spike. This drives the
// real QML component from the Canopy.Modern module and its C++ TaskbarModel
// bridge; it is a synthetic harness, not a native-session or visual result.
TestCase {
    id: root
    name: "taskbar"
    when: windowShown

    TaskbarModel { id: bridge }

    Main {
        id: bar
        width: 1280
        height: 720
    }

    function populate(count) {
        bridge.reset()
        for (var i = 0; i < count; ++i) {
            var id = "app-" + ("000" + i).slice(-3)
            bridge.addWindow(id, "App " + i)
            verify(bridge.pin(id), "pin " + id)
        }
        bar.hostWindows = bridge.hostWindows
        bar.pinnedApps = bridge.pinnedApps
        bar.overflowOpen = false
        bar.activationRequest = ""
    }

    function test_bridge_is_a_live_compiled_object() {
        compare(typeof bridge.activate, "function")
        compare(typeof bridge.restoreDefaults, "function")
        compare(bridge.maxPins, 64)
        compare(bridge.visibleCapacity, 12)
        compare(bridge.groupBadgeThreshold, 2)
        compare(bridge.density, "comfortable")
        compare(bridge.position, "bottom")
        compare(bridge.appearance, "system")
    }

    function test_counts_data() {
        return [
            {tag: "0", count: 0}, {tag: "4", count: 4},
            {tag: "8", count: 8}, {tag: "12", count: 12},
            {tag: "16", count: 16}, {tag: "24", count: 24},
            {tag: "32", count: 32}, {tag: "64", count: 64}
        ]
    }

    function test_counts(data) {
        populate(data.count)
        var entries = bar.taskbarEntries()
        compare(entries.length, data.count)
        compare(entries.length, Math.min(data.count, bridge.maxPins))
        compare(bar.visibleEntries().length, Math.min(data.count, 12))
        compare(bar.hiddenEntries().length, Math.max(0, data.count - 12))
        compare(bar.overflowNeeded(), data.count > 12)
        compare(bar.overflowCount(), Math.max(0, data.count - 12))
        compare(bar.visibleEntries().length + bar.hiddenEntries().length, data.count)

        // Partition: no id is both visible and hidden.
        for (var i = 0; i < bar.visibleEntries().length; ++i) {
            var visibleId = bar.visibleEntries()[i].appId
            for (var j = 0; j < bar.hiddenEntries().length; ++j)
                verify(visibleId !== bar.hiddenEntries()[j].appId)
        }

        // Disclosure reveals exactly the hidden slice, never drops it.
        bar.overflowOpen = true
        compare(bar.overflowEntries().length, Math.max(0, data.count - 12))
        bar.overflowOpen = false
        compare(bar.overflowEntries().length, 0)
    }

    function test_pin_cap_refuses_beyond_max() {
        populate(64)
        verify(!bridge.pin("one-too-many"))
        verify(!bar.pin("one-too-many"))
        compare(bar.pinnedApps.length, 64)
        compare(bar.overflowCount(), 52)
    }

    function test_pin_unpin_reorder_preserve_the_multiset() {
        populate(8)
        var before = bar.pinnedApps.slice().sort()
        verify(bar.reorder(0, 7))
        compare(bar.pinnedApps.slice().sort(), before)
        verify(!bar.reorder(-1, 0))
        verify(!bar.reorder(8, 0))
        verify(!bar.pin("app-000"))
        verify(bar.pin("extra"))
        verify(bar.unpin("extra"))
        compare(bar.pinnedApps.length, 8)
        verify(bar.unpin("app-000"))
        compare(bar.pinnedApps.length, 7)
        // A running window of an unpinned app stays in the model.
        var ids = bar.taskbarEntries().map(function (e) { return e.appId })
        verify(ids.indexOf("app-000") >= 0)
    }

    function test_grouping_and_badge_threshold() {
        bridge.reset()
        bridge.addWindow("alpha", "Alpha")
        bridge.addWindow("alpha", "Alpha")
        bridge.addWindow("beta", "Beta")
        bridge.pin("alpha")
        bar.hostWindows = bridge.hostWindows
        bar.pinnedApps = bridge.pinnedApps
        var entries = bar.taskbarEntries()
        compare(entries.length, 2)
        compare(entries[0].appId, "alpha")
        compare(entries[0].running, 2)
        compare(bar.groupBadge("alpha"), 2)
        compare(bar.groupBadge("beta"), 0)
    }

    function test_bounded_settings_and_restore_defaults() {
        verify(bridge.setDensity("compact"))
        verify(bridge.setPosition("top"))
        verify(bridge.setAppearance("dark"))
        compare(bridge.density, "compact")
        compare(bridge.position, "top")
        compare(bridge.appearance, "dark")
        verify(!bridge.setDensity("bogus"))
        verify(!bridge.setPosition("bogus"))
        verify(!bridge.setAppearance("bogus"))
        compare(bridge.density, "compact")
        verify(bridge.restoreDefaults())
        compare(bridge.density, "comfortable")
        compare(bridge.position, "bottom")
        compare(bridge.appearance, "system")
    }

    function test_activation_is_recorded_not_dispatched() {
        populate(4)
        verify(bridge.activate("app-002"))
        compare(bridge.activationRequest, "app-002")
        bar.activate("app-001")
        compare(bar.activationRequest, "app-001")
    }
}
