import QtQuick

// One catalogue tile's icon reference, resolved in a stated order so a tile
// always has something real to draw. The order -- and the *name* a row means --
// is the same in both rendering modes. What a mode may change is where the
// artwork for that name comes from.
//
// The catalogue is not closed. With the opt-in discovery/apps bridge the
// launcher rows are whatever desktop entries the host installed, and each row
// carries the entry's own ``Icon=`` value (LauncherBackend.h:
// ``[{"appId": id, "title": name, "icon": icon}, ...]``). Building a qrc URL
// from the row title therefore asked the bundle for files it never shipped:
// one guest session logged 58 distinct failing
// ``qrc:/Canopy/Classic/assets/icons/<title>.svg`` URLs.
//
// This component answers for catalogue rows only. The dock's eight tiles are
// rendered by DockTile.qml from the approved pack and never call it, so their
// artwork is not reachable from anything here.
//
// Resolution order, first hit wins, in both modes:
//
//   1. ``bundled`` -- the row names a shipped artwork id: one of the six SVGs
//      the pack bundles (prototype/classic/CMakeLists.txt) or one of the eight
//      ids the approved pack ships (assets/approved/manifest.json). Only these
//      names may become a qrc URL or an image-provider id; neither is ever
//      built from an arbitrary title. The row's own ``Icon=`` value is tried
//      before the title, and the single alias below is applied to both, so
//      "System Settings" resolves to the same artwork as "Settings".
//      A mode that supplies an approved artwork source (the product default)
//      draws a packed id from the approved pack and every other shipped stem
//      from the bundled SVGs; a mode without one draws all of them from the
//      bundled SVGs. The name is the same name in both modes.
//   2. ``theme``   -- the row's ``Icon=`` value is a safe freedesktop icon
//      name, so the desktop icon theme is asked for it by name. Both modes ask
//      it. The name grammar mirrors
//      canopy_features/launcher/icon_theme_resolution.py (PART): one
//      alphanumeric first character, then alphanumerics, dot, underscore and
//      hyphen, at most 128 characters. An absolute path, a drive-qualified
//      path, a backslash, a separator or any control character is refused
//      there and here, so a desktop entry can never make the launcher read an
//      arbitrary file.
//      A theme icon is the *host's* art. In an approved frame it is therefore
//      deliberately not digest-pinned, and ``approvedThemeReason`` says so in
//      the record instead of leaving it implied -- the pinned-art guarantee
//      still holds for everything branch 1 supplies.
//   3. ``label``   -- otherwise: the tile renders its label only. No
//      broken-image placeholder and no empty square is drawn, and the button's
//      accessible name stays the application title. A theme name the host
//      theme does not provide lands here with its own reason
//      (``themeMissReason``) when the caller can answer, and collapses to the
//      label at load time when it cannot.
//
// ``resolve()`` is pure: it reads only its arguments and the fixed tables
// below, so a test can pin every branch without a window. It does not read
// index.theme, stat a file, launch a process, poll or cache.
QtObject {
    // Exactly the SVG stems the resource bundle ships under assets/icons/.
    // tests/test_c100_qrc_asset_references.py reads this list and proves every
    // member resolves to a bundled file.
    readonly property var bundledIconNames: [
        "browser", "files", "photos", "settings", "terminal", "trash"
    ]
    // Exactly the ids the approved pack ships; RoundedDockIconProvider keys
    // its map by the manifest's lower-cased ``name``. tests/
    // test_c100_icon_resolution_modes.py reads this list and compares it with
    // assets/approved/manifest.json, so the two cannot drift.
    readonly property var approvedIconNames: [
        "browser", "calendar", "files", "mail",
        "music", "photos", "settings", "terminal"
    ]
    // Titles that deliberately reuse a bundled glyph. "System Settings" is the
    // same surface as the dock's Settings tile, so it keeps the already
    // approved settings artwork -- in both modes. No artwork is invented here:
    // every value must also appear in bundledIconNames.
    readonly property var bundledIconAliases: ({
        "system settings": "settings"
    })
    // The one place a bundled icon URL is built. Only a stem that is in
    // bundledIconNames (directly or through an alias) may become a qrc URL;
    // anything else returns "", which routes the row onward.
    function bundledIconUrl(title, iconName) {
        var key = artworkKey(title, iconName)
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
    readonly property string approvedArtworkReason: "approved icon pack"
    // An approved frame drawing a host theme icon is drawing art this
    // repository does not contain: no digest can pin it, and the same frame
    // may look different on two hosts. That is the deliberate trade for a
    // launcher that shows the applications a person actually installed, and
    // this string is what the decision reports rather than leaving the
    // exception implied. Everything branch 1 supplies stays pinned.
    readonly property string approvedThemeReason: "host icon theme, not digest-pinned"
    // A theme name the host theme does not provide. Distinct from the reasons
    // above so a reviewer can tell "the pack has no art for this name" from
    // "the host theme was asked and had nothing". The tile draws its label.
    readonly property string themeMissReason: "theme has no such icon"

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

    // The shipped artwork id this row can name, or "". One function for both
    // modes, so an approved frame and a legacy frame can never disagree about
    // which name a row means. The row's own Icon= value is tried before the
    // title so an entry that already names an approved glyph keeps it; the
    // title is the #1085 contract and still decides the fixed approved
    // eight-item and legacy six-item catalogues, which carry no Icon= at all.
    function artworkKey(title, iconName) {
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
            if (bundledIconNames.indexOf(key) >= 0
                    || approvedIconNames.indexOf(key) >= 0)
                return key
        }
        return ""
    }

    // { kind: "bundled" | "theme" | "label", source, name, reason }.
    // ``source`` is a URL only for a bundled hit, ``name`` is a theme name
    // only for a theme hit, and both are "" for a label-only tile.
    // ``approvedArtworkSource`` is the image-provider prefix the mode renders
    // approved artwork from, "" when the mode has none. It selects *artwork
    // for a name both modes already agree on*: it never changes the name and
    // never widens the set of names that may reach a URL.
    // ``themeHasIcon`` is the host theme's answer for the row's Icon= value:
    // true when it provides the name, false when it does not, and null or
    // omitted when the caller cannot ask before drawing (the QML tile has no
    // synchronous theme query, so its loader decides at load time and the
    // icon slot collapses to the label on a miss).
    function resolve(title, iconName, approvedArtworkSource, themeHasIcon) {
        var approved = typeof approvedArtworkSource === "string"
                && approvedArtworkSource.length > 0
        var key = artworkKey(title, iconName)
        if (approved && key !== "" && approvedIconNames.indexOf(key) >= 0) {
            return {
                kind: bundledKind,
                source: approvedArtworkSource + key,
                name: "",
                reason: approvedArtworkReason
            }
        }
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
            // This branch is the launcher's whole point: an installed
            // application is named by its own Icon= value, and no pack this
            // repository ships can hold art for 57 catalogue rows. Approved
            // mode used to refuse the theme here so a frame could be
            // reproduced from pinned bytes; it now accepts the host's art for
            // catalogue rows and records that the art is unpinned. The dock
            // tiles are unaffected -- they never reach this function.
            if (themeHasIcon === false) {
                return {
                    kind: labelKind,
                    source: "",
                    name: "",
                    reason: themeMissReason
                }
            }
            // Approved frames draw the host's art for catalogue rows. The
            // reason says the bytes are the host's and are not digest-pinned;
            // it is a different string from the legacy one so a record from
            // either mode can be read for what it is.
            if (approved) {
                return {
                    kind: themeKind,
                    source: "",
                    name: theme,
                    reason: approvedThemeReason
                }
            }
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
