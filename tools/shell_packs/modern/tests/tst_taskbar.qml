// QML TestCase for the compiled Modern descriptor contract: pin/unpin/reorder,
// grouping, bounded overflow at the required pin counts and bounded settings.
import QtQuick
import QtTest

TestCase {
    id: taskbarTest
    name: "taskbar"
    when: true

    property Component descriptorComponent: Qt.createComponent(Qt.resolvedUrl("../ui/Main.qml"))
    property Item surface: null

    function ids(entries) {
        var result = []
        for (var i = 0; i < entries.length; ++i)
            result.push(entries[i].appId)
        return result.join(",")
    }

    function seed(count) {
        var apps = []
        var windows = []
        for (var i = 0; i < count; ++i) {
            var appId = "app-" + i
            apps.push(appId)
            windows.push({ appId: appId, label: "App " + i })
        }
        surface.hostWindows = windows
        surface.pinnedApps = apps
        surface.overflowOpen = false
        return apps
    }

    function initTestCase() {
        compare(descriptorComponent.status, Component.Ready,
                "Main.qml component: " + descriptorComponent.errorString())
        surface = descriptorComponent.createObject(null)
        verify(surface !== null, "descriptor object created")
        compare(surface.objectName, "canopyModernTaskbarDescriptor")
    }

    function cleanupTestCase() {
        if (surface)
            surface.destroy()
    }

    function test_required_pin_counts_data() {
        return [
            { tag: "0", count: 0 },
            { tag: "4", count: 4 },
            { tag: "8", count: 8 },
            { tag: "12", count: 12 },
            { tag: "16", count: 16 },
            { tag: "24", count: 24 },
            { tag: "32", count: 32 },
            { tag: "64", count: 64 }
        ]
    }

    function test_required_pin_counts(row) {
        var apps = seed(row.count)
        compare(surface.taskbarEntries().length, row.count)
        compare(ids(surface.taskbarEntries()), apps.join(","))
        verify(surface.visibleEntries().length <= surface.visibleCapacity)
        compare(surface.overflowCount(), Math.max(0, row.count - surface.visibleCapacity))
        compare(surface.hiddenEntries().length, surface.overflowCount())
        compare(ids(surface.visibleEntries()), apps.slice(0, surface.visibleCapacity).join(","))
    }

    function test_overflow_disclosure_data() {
        return [
            { tag: "0", count: 0 },
            { tag: "4", count: 4 },
            { tag: "8", count: 8 },
            { tag: "12", count: 12 },
            { tag: "16", count: 16 },
            { tag: "24", count: 24 },
            { tag: "32", count: 32 },
            { tag: "64", count: 64 }
        ]
    }

    function test_overflow_disclosure(row) {
        var apps = seed(row.count)
        compare(surface.overflowNeeded(), row.count > surface.visibleCapacity)
        compare(surface.overflowEntries().length, 0)
        surface.overflowOpen = true
        compare(surface.overflowEntries().length, surface.overflowCount())
        compare(ids(surface.overflowEntries()),
                apps.slice(surface.visibleCapacity).join(","))
        surface.overflowOpen = false
        compare(surface.overflowEntries().length, 0)
    }

    function test_pin_unpin_reorder_bounds() {
        surface.hostWindows = []
        surface.pinnedApps = ["a", "b", "c"]
        verify(!surface.pin("b"))
        verify(surface.pin("d"))
        compare(surface.pinnedApps.join(","), "a,b,c,d")
        verify(surface.reorder(0, 3))
        compare(surface.pinnedApps.join(","), "b,c,d,a")
        verify(!surface.reorder(-1, 0))
        verify(!surface.reorder(4, 0))
        verify(surface.unpin("c"))
        compare(surface.pinnedApps.join(","), "b,d,a")
        verify(!surface.unpin("missing"))
    }

    function test_grouping_and_badges() {
        surface.hostWindows = [
            { appId: "alpha", label: "Alpha" },
            { appId: "alpha", label: "Alpha" },
            { appId: "beta", label: "Beta" }
        ]
        surface.pinnedApps = ["alpha"]
        compare(surface.taskbarEntries().length, 2)
        compare(surface.taskbarEntries()[0].running, 2)
        verify(surface.taskbarEntries()[0].pinned)
        verify(!surface.taskbarEntries()[1].pinned)
        compare(surface.groupBadge("alpha"), 2)
        compare(surface.groupBadge("beta"), 0)
    }

    function test_bounded_settings_and_restore_defaults() {
        verify(surface.setDensity("compact"))
        verify(surface.setPosition("top"))
        verify(surface.setAppearance("dark"))
        compare(surface.density, "compact")
        compare(surface.position, "top")
        compare(surface.appearance, "dark")
        verify(!surface.setDensity("bogus"))
        verify(!surface.setPosition("bogus"))
        verify(!surface.setAppearance("bogus"))
        compare(surface.density, "compact")
        surface.restoreDefaults()
        compare(surface.density, "comfortable")
        compare(surface.position, "bottom")
        compare(surface.appearance, "system")
    }

    function test_activation_request_is_host_owned() {
        surface.activationRequest = ""
        surface.activate("files")
        compare(surface.activationRequest, "files")
    }
}
