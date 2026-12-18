/*
 * Canopy Classic - Plasma/Containment vertical slice (development only).
 *
 * WHAT THIS IS
 *   A type-correct Plasma/Containment root: contents/ui/main.qml instantiates
 *   ContainmentItem, the root type plasmashell requires for a containment.
 *   It is a bounded, inert vertical slice prepared at source-contract scope.
 *
 * WHAT THIS IS NOT
 *   It is not a shell, not a session, not a compositor and not a desktop. It
 *   draws no wallpaper, hosts no applets, starts no process, owns no window
 *   stack and does not replace plasmashell. Stock Plasma remains the shell.
 *   It makes no native and no final visual claim: loading this package in a
 *   Plasma 6 guest at the exact head is NOT_RUN, not PASS.
 *
 * WHY THE ROOT IS ContainmentItem
 *   plasmashell loads a containment's contents/ui/main.qml as the containment
 *   root and rejects every other type with the exact message:
 *     "The root item of .../contents/ui/main.qml must be of type ContainmentItem"
 *   The 2026-12-03 attempt used a PlasmoidItem root and was rejected. This
 *   template keeps the org.kde.plasma.plasmoid import and uses the required
 *   root type, moving the fact from "rejected as containment" to "type-correct
 *   root" at SOURCE scope only. The historical failure is recorded in
 *   docs/evidence/CANOPY_SHELL_GAP_2026-12-03.md, not rewritten here.
 *
 * STOCK-PLASMA FALLBACK
 *   If plasmashell refuses this containment, the stock Plasma containment is
 *   restored by setting [Containments][1] plugin=org.kde.plasma.folder and
 *   restarting plasma-plasmashell.service. That is the exact recovery that
 *   cleared the 2026-12-03 failure. This template never edits that config and
 *   never starts or stops a service; the fallback is a documented, reversible
 *   operator action, not a runtime behaviour claimed by this QML.
 *
 * SCOPE
 *   SYNTHETIC / source-contract only. This file is staged and byte-checked by
 *   tools/native/containment_slice.py and tested by
 *   tests/test_c100_native_containment_slice.py. No VM, no build, no install,
 *   no native acceptance and no visual acceptance were performed for it.
 */
import QtQuick
import org.kde.plasma.plasmoid

ContainmentItem {
    id: canopyContainmentSlice

    readonly property string packageId: "org.kde.plasma.canopycontainment"
    readonly property string fallbackPlugin: "org.kde.plasma.folder"

    // SOURCE CONTRACTS ONLY. These inert strings name the consumers a later,
    // owner-gated containment build would wire. This slice hosts no wallpaper,
    // no applets, no launcher and no notifications and starts no process; a
    // Plasma 6 guest load is NOT_RUN and stock Plasma remains the shell.
    readonly property string wallpaperConsumer: "PLASMA_WALLPAPER_HOST;NOT_RUN"
    readonly property string appletHostConsumer: "PLASMA_APPLET_HOST;NOT_RUN"
    readonly property string launcherConsumer: "PANEL_LAUNCHER_APPLET;NOT_RUN"
    readonly property string notificationConsumer: "PLASMA_NOTIFICATION_CONSUMER;NOT_RUN"

    // The bounded slice is intentionally inert. Wallpaper, applet hosting and
    // real KWin/KWin session control are later, owner-gated steps; nothing in
    // this root spawns a process or reads the process table.
}
