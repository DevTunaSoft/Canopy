import QtQuick
import QtCore
import Qt.labs.settings

// Single instance: shared visual constants without timers, services or effects.
//
// Theme is the one indirection every component reads. The palette is a plain
// data object selected by the stored appearance preference; tokens below are
// colour bindings onto that palette. Switching appearance therefore swaps
// values, it never rewrites a component and never touches geometry, artwork or
// wallpaper. Both palettes declare the same complete token set; the dark
// values are the already-approved Classic colours (the dark chrome/dock base,
// light bar text and the existing accent) rather than new artwork colours.
//
// Root is a zero-sized, invisible Item only because QtObject has no default
// property for the Settings and SystemPalette children. It draws nothing and
// owns no geometry.
Item {
    id: themeRoot
    visible: false
    width: 0
    height: 0

    readonly property var palettes: ({
        light: {
            backgroundTop: "#cbdff2",
            backgroundBottom: "#eef2f8",
            foreground: "#273345",
            muted: "#69798b",
            accent: "#537da4",
            chrome: "#ed1f2326",
            dockSurface: "#d91f2326",
            dockBorder: "#80f7f5eb",
            tile: "#e8eff8",
            tileHover: "#d7e7f7",
            indicator: "#d8b87a",
            modalScrim: "#690d1a2b",
            panelSurface: "#f3f8fc",
            panelBorder: "#b7d0dce8",
            rowSurface: "#ffffff",
            rowBorder: "#d5e1ec",
            headingText: "#2b3e52",
            messageText: "#31475e",
            controlSurface: "#eef2f8",
            controlHover: "#d7e7f7",
            disabledText: "#69798b"
        },
        dark: {
            backgroundTop: "#1f2326",
            backgroundBottom: "#2b3e52",
            foreground: "#f7f5eb",
            muted: "#b9c7d4",
            accent: "#76a2ca",
            chrome: "#ed1f2326",
            dockSurface: "#d91f2326",
            dockBorder: "#80f7f5eb",
            tile: "#34465c",
            tileHover: "#344b62",
            indicator: "#d8b87a",
            modalScrim: "#690d1a2b",
            panelSurface: "#1f2326",
            panelBorder: "#80f7f5eb",
            rowSurface: "#2b3e52",
            rowBorder: "#537da4",
            headingText: "#f7f5eb",
            messageText: "#d5e0e9",
            controlSurface: "#34465c",
            controlHover: "#344b62",
            disabledText: "#b9c7d4"
        }
    })

    // Owner-approved geometry. Never changes with appearance or motion.
    readonly property int barHeight: 32
    readonly property int dockSize: 96
    readonly property int dockPadding: 14
    readonly property int dockSpacing: 7
    readonly property int tileSize: 52
    readonly property int cornerRadius: 24

    // Durable appearance and reduced-motion values live in the host's QSettings
    // file. On Linux that is the exact INI path QSettings("DevTunaSoft",
    // "Canopy Classic") uses, under the same [appearance]/[accessibility]
    // groups, so a future host adapter reads the same keys. The location is
    // explicit because QML has no organization/application setter, and the
    // file:// URL is converted to a native path for QSettings.
    readonly property string preferenceFile: {
        const url = StandardPaths.writableLocation(
                    StandardPaths.GenericConfigLocation).toString()
        const prefix = "file:///"
        let root = url
        if (url.indexOf(prefix) === 0) {
            const tail = url.substring(prefix.length)
            root = Qt.platform.os === "windows" ? tail : "/" + tail
        }
        return root + "/DevTunaSoft/Canopy Classic.conf"
    }

    Settings {
        id: storedTheme
        category: "appearance"
        fileName: themeRoot.preferenceFile
        property string theme: "system"
    }
    Settings {
        id: storedMotion
        category: "accessibility"
        fileName: themeRoot.preferenceFile
        property string reduced_motion: "unset"
    }

    // System means the platform hint, not a hard-coded light screen. Qt's
    // platform palette is readable on every supported backend; if it reports a
    // light window the resolved mode is light, otherwise dark.
    SystemPalette {
        id: systemPalette
        colorGroup: SystemPalette.Active
    }
    readonly property string systemTheme: systemPalette.window.hslLightness < 0.5
                                          ? "dark" : "light"

    property string themePreference: {
        const host = hostPreference("theme")
        return normalizeTheme(host !== "" ? host : storedTheme.theme)
    }
    readonly property string effectiveTheme: themePreference === "system"
                                             ? systemTheme : themePreference
    readonly property var activePalette: palettes[effectiveTheme]

    // Colour tokens: the only colour surface the interface reads.
    readonly property color backgroundTop: activePalette.backgroundTop
    readonly property color backgroundBottom: activePalette.backgroundBottom
    readonly property color foreground: activePalette.foreground
    readonly property color muted: activePalette.muted
    readonly property color accent: activePalette.accent
    readonly property color chrome: activePalette.chrome
    readonly property color dockSurface: activePalette.dockSurface
    readonly property color dockBorder: activePalette.dockBorder
    readonly property color tile: activePalette.tile
    readonly property color tileHover: activePalette.tileHover
    readonly property color indicator: activePalette.indicator
    readonly property color modalScrim: activePalette.modalScrim
    readonly property color panelSurface: activePalette.panelSurface
    readonly property color panelBorder: activePalette.panelBorder
    readonly property color rowSurface: activePalette.rowSurface
    readonly property color rowBorder: activePalette.rowBorder
    readonly property color headingText: activePalette.headingText
    readonly property color messageText: activePalette.messageText
    readonly property color controlSurface: activePalette.controlSurface
    readonly property color controlHover: activePalette.controlHover
    readonly property color disabledText: activePalette.disabledText

    // ---- reduced motion ---------------------------------------------------
    // unset follows a readable native hint; no hint is full motion. An explicit
    // full always permits motion and an explicit reduce always suppresses it.
    readonly property string motionPreference: {
        if (typeof canopyReducedMotion !== "undefined"
                && canopyReducedMotion !== null
                && canopyReducedMotion.userPreference !== undefined)
            return normalizeMotion(canopyReducedMotion.userPreference)
        return normalizeMotion(storedMotion.reduced_motion)
    }
    readonly property string nativeMotionPreference: {
        if (typeof canopyReducedMotion !== "undefined"
                && canopyReducedMotion !== null
                && canopyReducedMotion.nativePreference !== undefined)
            return normalizeMotion(canopyReducedMotion.nativePreference)
        return "unset"
    }
    readonly property bool reducedMotion: resolveReducedMotion(
                                              motionPreference,
                                              nativeMotionPreference)

    function normalizeTheme(value) {
        return value === "light" || value === "dark" ? value : "system"
    }

    function normalizeMotion(value) {
        return value === "reduce" || value === "full" ? value : "unset"
    }

    function resolveReducedMotion(user, native) {
        const u = normalizeMotion(user)
        const n = normalizeMotion(native)
        if (u === "reduce")
            return true
        if (u === "full")
            return false
        return n === "reduce"
    }

    // The single duration entry point for every animation or transition that
    // is ever declared. Zero is an instant state change, never a redesigned
    // visual state; no declaration is deleted.
    function duration(nominalMs) {
        const ms = Number(nominalMs)
        if (!isFinite(ms) || ms <= 0)
            return 0
        return reducedMotion ? 0 : Math.round(ms)
    }

    function motionAllowed() {
        return !reducedMotion
    }

    function applyThemePreference(value) {
        const normalized = normalizeTheme(value)
        themePreference = normalized
        storedTheme.theme = normalized
        return themePreference === normalized
    }

    function hostPreference(key) {
        const adapters = []
        if (typeof canopyPreferencesStore !== "undefined"
                && canopyPreferencesStore !== null)
            adapters.push(canopyPreferencesStore)
        if (typeof canopySettingsPreferences !== "undefined"
                && canopySettingsPreferences !== null)
            adapters.push(canopySettingsPreferences)
        for (let i = 0; i < adapters.length; ++i) {
            const adapter = adapters[i]
            if (typeof adapter.view !== "function")
                continue
            try {
                const supplied = adapter.view(key)
                if (supplied && supplied.available === true
                        && typeof supplied.value === "string"
                        && supplied.value.length > 0)
                    return supplied.value
            } catch (error) {
                // A refused adapter is not consent to invent a preference.
            }
        }
        return ""
    }

    function reloadPreferences() {
        const host = hostPreference("theme")
        themePreference = normalizeTheme(host !== "" ? host : storedTheme.theme)
        const hostMotion = hostPreference("reduced_motion")
        if (hostMotion !== "")
            storedMotion.reduced_motion = normalizeMotion(hostMotion)
    }

    function consumePreference(key, value) {
        if (key === "theme") {
            themePreference = normalizeTheme(value)
        } else if (key === "reduced_motion") {
            storedMotion.reduced_motion = normalizeMotion(value)
        }
    }

    Component.onCompleted: reloadPreferences()

    // Both registered adapters may carry the preference notification. The
    // theme token bindings above re-evaluate in the same frame, so the visible
    // interface changes immediately without restarting or re-laying out.
    Connections {
        target: typeof canopyPreferencesStore !== "undefined"
                ? canopyPreferencesStore : null
        ignoreUnknownSignals: true
        function onPreferenceChanged(key, value) {
            themeRoot.consumePreference(key, value)
        }
    }
    Connections {
        target: typeof canopySettingsPreferences !== "undefined"
                ? canopySettingsPreferences : null
        ignoreUnknownSignals: true
        function onPreferenceChanged(key, value) {
            themeRoot.consumePreference(key, value)
        }
    }
}
