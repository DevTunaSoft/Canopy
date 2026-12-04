import QtQuick

// One launcher tile's icon reference, resolved in a stated order so a tile
// always has something real to draw.
//
// The catalogue is not closed. With the opt-in discovery/apps bridge the
// launcher rows are whatever desktop entries the host installed, and each row
// carries the entry's own ``Icon=`` value (LauncherBackend.h:
// ``[{"appId": id, "title": name, "icon": icon}, ...]``). Building a qrc URL
// from the row title therefore asked the bundle for files it never shipped:
// one guest session logged 58 distinct failing
// ``qrc:/Canopy/Classic/assets/icons/<title>.svg`` URLs.
//
// Resolution order, first hit wins:
//
//   1. ``bundled`` -- the name is one of the six SVGs the pack actually
//      bundles (prototype/classic/CMakeLists.txt). Only these names may become
//      a qrc URL; the qrc path is never built from an arbitrary title.
//   2. ``theme``   -- the row's ``Icon=`` value is a safe freedesktop icon
//      name, so the desktop icon theme is asked for it by name. The name
//      grammar mirrors canopy_features/launcher/icon_theme_resolution.py
//      (PART): one alphanumeric first character, then alphanumerics, dot,
//      underscore and hyphen, at most 128 characters. An absolute path, a
//      drive-qualified path, a backslash, a separator or any control
//      character is refused there and here, so a desktop entry can never make
//      the launcher read an arbitrary file.
//   3. ``label``   -- neither: the tile renders its label only. No broken-image
//      placeholder and no empty square is drawn, and the button's accessible
//      name stays the application title.
//
// ``resolve()`` is pure: it reads only its two arguments and the fixed tables
// below, so a test can pin every branch without a window. It does not read
// index.theme, stat a file, launch a process, poll or cache.
QtObject {
    // Exactly the SVG stems the resource bundle ships under assets/icons/.
    // tests/test_c100_qrc_asset_references.py reads this list and proves every
    // member resolves to a bundled file.
    readonly property var bundledIconNames: [
        "browser", "files", "photos", "settings", "terminal", "trash"
    ]
    // Titles that deliberately reuse a bundled glyph. "System Settings" is the
    // same surface as the dock's Settings tile, so it keeps the already
    // approved settings.svg. No artwork is invented here: every value must
    // also appear in bundledIconNames.
    readonly property var bundledIconAliases: ({
        "system settings": "settings"
    })
    // The one place a bundled icon URL is built. Only a stem that is in
    // bundledIconNames (directly or through an alias) may become a qrc URL;
    // anything else returns "", which routes the row to the theme lookup.
    function bundledIconUrl(title, iconName) {
        var key = bundledKey(title, iconName)
        if (key === "")
            return ""
        if (bundledIconNames.indexOf(key) < 0)
            return ""
        return "qrc:/Canopy/Classic/assets/icons/" + key + ".svg"
    }
    // Freedesktop icon-name grammar, identical to PART in
    // canopy_features/launcher/icon_theme_resolution.py.
    readonly property int maxIconNameChars: 128
    readonly property var iconNamePattern: /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/
    readonly property int maxTitleChars: 256

    readonly property string bundledKind: "bundled"
    readonly property string themeKind: "theme"
    readonly property string labelKind: "label"
    // Human-readable name of the recorded fallback for a name the bundle does
    // not ship. tests/test_c100_qrc_asset_references.py requires a guarded qrc
    // builder to declare this, and records it instead of exempting the line.
    readonly property string themeFallback: "desktop icon theme"

    // The Icon= value when it is a theme name the lookup may safely receive,
    // otherwise "". An absent, empty, oversized or path-shaped value is "".
    function usableThemeName(iconName) {
        if (typeof iconName !== "string")
            return ""
        if (iconName.length < 1 || iconName.length > maxIconNameChars)
            return ""
        if (!iconNamePattern.test(iconName))
            return ""
        return iconName
    }

    // The bundled stem this row can name, or "". The row's own Icon= value is
    // tried before the title so an entry that already names an approved glyph
    // keeps it; the title is the #1085 contract and still decides the approved
    // eight/legacy six-item catalogues, which carry no Icon= at all.
    function bundledKey(title, iconName) {
        var candidates = []
        var theme = usableThemeName(iconName)
        if (theme !== "")
            candidates.push(theme.toLowerCase())
        if (typeof title === "string" && title.length > 0
                && title.length <= maxTitleChars)
            candidates.push(title.toLowerCase())
        for (var index = 0; index < candidates.length; ++index) {
            var key = candidates[index]
            if (bundledIconAliases[key] !== undefined)
                key = bundledIconAliases[key]
            if (bundledIconNames.indexOf(key) >= 0)
                return key
        }
        return ""
    }

    // { kind: "bundled" | "theme" | "label", source, name, reason }.
    // ``source`` is a qrc URL only for a bundled hit, ``name`` is a theme name
    // only for a theme hit, and both are "" for a label-only tile.
    function resolve(title, iconName) {
        var packaged = bundledIconUrl(title, iconName)
        if (packaged !== "") {
            return {
                kind: bundledKind,
                source: packaged,
                name: "",
                reason: "bundled asset"
            }
        }
        var theme = usableThemeName(iconName)
        if (theme !== "") {
            return {
                kind: themeKind,
                source: "",
                name: theme,
                reason: themeFallback
            }
        }
        return {
            kind: labelKind,
            source: "",
            name: "",
            reason: (typeof iconName === "string" && iconName.length > 0)
                    ? "unusable Icon= value" : "no Icon= value"
        }
    }
}
