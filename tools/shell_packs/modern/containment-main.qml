/*
 * Canopy Redmond (Modern) - Plasma/Containment source-contract slice (inert).
 *
 * WHAT THIS IS
 *   A type-correct Plasma/Containment root: a staged contents/ui/main.qml
 *   instantiates ContainmentItem, the root type a containment requires. This
 *   is a bounded, inert SYNTHETIC / source-contract-only slice for the Redmond
 *   presentation. It mirrors tools/native/templates/containment-main.qml.
 *
 * WHAT THIS IS NOT
 *   It is not a shell, not a session, not a compositor and not a desktop. It
 *   draws no wallpaper, hosts no applets or taskbar, starts no process, owns
 *   no window stack and does not replace the stock shell. It makes no native
 *   and no final visual claim: loading this package in a Plasma 6 guest at the
 *   exact head is NOT_RUN, not PASS. Owner visual acceptance stays BLOCKED.
 *
 * WHY THE ROOT IS ContainmentItem
 *   A containment's contents/ui/main.qml must instantiate ContainmentItem;
 *   every other root type is rejected with the exact message:
 *     "The root item of .../contents/ui/main.qml must be of type ContainmentItem"
 *   The historical PlasmoidItem attempt was rejected. This file keeps the
 *   org.kde.plasma.plasmoid import and uses the required root type as a SOURCE
 *   fact only. No package is installed or loaded by this file.
 *
 * STOCK-PLASMA FALLBACK
 *   If a containment is ever refused, the stock Plasma containment is restored
 *   by setting [Containments][1] plugin=org.kde.plasma.folder and restarting
 *   the shell service. That is a documented, reversible operator action; this
 *   slice never edits that config and never starts or stops a service.
 *
 * SCOPE
 *   SYNTHETIC / source-contract only. Staged and byte-checked by
 *   tools/shell_packs/modern/containment_slice.py and tested by
 *   tests/test_c100_native_containment_slice.py. No VM, no build, no install,
 *   no native acceptance and no visual acceptance were performed for it.
 *
 * CONSUMER CONTRACT
 *   The existing tools/shell_packs/modern/ui/Main.qml taskbar descriptor is
 *   named below as an inert NOT_RUN consumer token only. This root does not
 *   load, instantiate or change that descriptor and claims no native or visual
 *   result from it.
 */
import QtQuick
import org.kde.plasma.plasmoid

ContainmentItem {
    id: canopyModernContainmentSlice

    readonly property string packageId: "org.kde.plasma.canopymoderncontainment"
    readonly property string fallbackPlugin: "org.kde.plasma.folder"

    // SOURCE CONTRACTS ONLY. Inert strings naming what a later, owner-gated
    // build would wire. Nothing here hosts wallpaper, applets, a taskbar or
    // notifications, and no process is started; a Plasma 6 guest load is
    // NOT_RUN and the stock shell remains the shell.
    readonly property string wallpaperConsumer: "PLASMA_WALLPAPER_HOST;NOT_RUN"
    readonly property string appletHostConsumer: "PLASMA_APPLET_HOST;NOT_RUN"
    readonly property string launcherConsumer: "PANEL_LAUNCHER_APPLET;NOT_RUN"
    readonly property string notificationConsumer: "PLASMA_NOTIFICATION_CONSUMER;NOT_RUN"
    readonly property string taskbarDescriptor: "ui/Main.qml;REDMOND_TASKBAR_DESCRIPTOR;NOT_RUN"
}
