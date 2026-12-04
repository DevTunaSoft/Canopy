import QtQuick
import QtQuick.Window

// Static authored vector art, converted to pixels by the Qt SVG image plugin.
// The shared asset is source-controlled, requires no network or background work,
// and is drawn once per resolution/theme change rather than in an animation loop.
//
// The artwork belongs to the screen, not to this window. Drawing it from the
// window origin made the image restart at every window position, so a moved
// window showed a seam against the desktop wallpaper behind it. The image is
// now screen-sized and placed at the window's global position, which makes the
// client area a viewport into the same continuous picture; moving the window
// translates the image and resizing only changes how much of it is visible.
Item {
    id: wallpaper
    objectName: "canopyWallpaper"
    clip: true
    Accessible.name: canopyLandscapeWallpaperUrl.length > 0
                     ? "Canopy mountain and lake landscape wallpaper"
                     : "Canopy Blue Current wallpaper"

    // Top-level window this item lives in. x/y are screen coordinates in
    // device-independent pixels; the property is null before the item is in a
    // window, which degrades to the (0, 0) viewport instead of guessing.
    readonly property var hostWindow: Window.window
    readonly property int windowGlobalX: hostWindow ? Math.round(hostWindow.x) : 0
    readonly property int windowGlobalY: hostWindow ? Math.round(hostWindow.y) : 0
    // The artwork covers the screen exactly as the desktop wallpaper does.
    readonly property int screenWidth: Math.max(1, Math.round(Screen.width))
    readonly property int screenHeight: Math.max(1, Math.round(Screen.height))

    // Pure, total geometry in device-independent pixels. Inputs: the window's
    // global position and size, plus the screen-sized artwork. Output: where
    // the whole artwork is drawn in window coordinates, which slice of it the
    // window actually reveals, and whether any part is visible.
    //
    // A negative window origin clamps the revealed slice at the artwork edge
    // and shifts the artwork right/down, so a window hanging off the left or
    // top screen edge still lines up with the desktop. A window larger than
    // the artwork reveals the whole artwork once and leaves the remainder to
    // the base colour: the image is never stretched, mirrored or wrapped, so
    // no second seam is introduced.
    function artworkGeometry(windowX, windowY, windowWidth, windowHeight,
                             artworkWidth, artworkHeight) {
        var originX = Math.max(0, Math.min(windowX, artworkWidth))
        var originY = Math.max(0, Math.min(windowY, artworkHeight))
        var endX = Math.min(windowX + Math.max(0, windowWidth), artworkWidth)
        var endY = Math.min(windowY + Math.max(0, windowHeight), artworkHeight)
        var revealedWidth = Math.max(0, endX - originX)
        var revealedHeight = Math.max(0, endY - originY)
        return {
            x: -windowX,
            y: -windowY,
            width: artworkWidth,
            height: artworkHeight,
            sourceX: originX,
            sourceY: originY,
            revealedWidth: revealedWidth,
            revealedHeight: revealedHeight,
            visible: revealedWidth > 0 && revealedHeight > 0
        }
    }

    // Frame the artwork to the window when the window is larger than the
    // screen (an offscreen capture, or a window on a smaller secondary
    // screen). Beyond the screen there is no desktop picture left to stay
    // continuous with, and leaving the overflow unpainted produced blank
    // bands; a real window that fits its screen always takes the screen-fixed
    // path above, including a maximised window that is exactly screen-sized.
    readonly property bool screenFramed: width <= screenWidth
                                         && height <= screenHeight
    readonly property int artworkWidth: screenFramed
                                         ? screenWidth
                                         : Math.max(1, Math.round(width))
    readonly property int artworkHeight: screenFramed
                                          ? screenHeight
                                          : Math.max(1, Math.round(height))
    readonly property int artworkOriginX: screenFramed ? 0 : windowGlobalX
    readonly property int artworkOriginY: screenFramed ? 0 : windowGlobalY

    readonly property var artwork: artworkGeometry(
        windowGlobalX - artworkOriginX, windowGlobalY - artworkOriginY,
        width, height, artworkWidth, artworkHeight)

    Rectangle {
        anchors.fill: parent
        color: "#92c7d9"
    }
    Image {
        id: blueCurrent
        objectName: "canopyWallpaperImage"
        // Screen-aligned placement: the artwork moves with the window, it does
        // not restart at the window origin.
        x: wallpaper.artwork.x
        y: wallpaper.artwork.y
        width: wallpaper.artwork.width
        height: wallpaper.artwork.height
        visible: wallpaper.artwork.visible
        // A validated landscape photo takes precedence over the historical
        // blue-wave reference. Eight user-chosen icon hashes are unchanged.
        source: canopyLandscapeWallpaperUrl.length > 0
                ? canopyLandscapeWallpaperUrl
                : (canopyApprovedMode ? canopyApprovedWallpaperUrl
                                      : "qrc:/Canopy/Classic/assets/wallpapers/blue-current.svg")
        fillMode: Image.PreserveAspectCrop
        asynchronous: false
        cache: true
        smooth: true
        // The native photo stays cached at a bounded resolution for HiDPI.
        // The bound now follows the screen-sized artwork rather than the
        // window, so a resized window does not re-decode a new texture, and a
        // 1x screen no longer pays for a 2x decode it cannot show.
        // No shaders, per-frame blur, pollers, or wallpaper animation.
        sourceSize: canopyLandscapeWallpaperUrl.length > 0
                    ? Qt.size(Math.min(3840, Math.ceil(wallpaper.artworkWidth
                                                       * (Screen.devicePixelRatio > 1 ? 2 : 1))),
                              Math.min(2160, Math.ceil(wallpaper.artworkHeight
                                                       * (Screen.devicePixelRatio > 1 ? 2 : 1))))
                    : (canopyApprovedMode ? Qt.size(1280, 720) : Qt.size(1920, 1080))
        Accessible.name: "Static desktop wallpaper artwork"
    }
    readonly property bool landscapeActive: canopyLandscapeWallpaperUrl.length > 0
    readonly property bool imageReady: blueCurrent.status === Image.Ready
}
