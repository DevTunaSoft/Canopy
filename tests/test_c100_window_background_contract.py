"""C100: the Classic shell window's declared background is opaque and painted.

STATIC / SYNTHETIC. Reads checked-in QML, C++ and the shipped wallpaper asset
bytes only. No Qt compile, no guest, no screenshot and no compositor claim is
made here.

Why this contract exists (see docs/evidence/WINDOW_BACKGROUND_20261204.md):
the window body is a viewport into a screen-sized wallpaper whose placement is
the window's own global position. A screenshot of that body is therefore
pixel-continuous with the desktop behind it, and reads as "the window is
transparent" even though it is opaque and painting. A pixel sample of the body
reads as "the declared colour does not paint" even though
`ApplicationWindow.color` sits behind the wallpaper and is never meant to be
seen. Neither reading is evidence of a defect; both are what the correct source
predicts. These assertions keep the source in the state that makes them
correct:

* the root stays an ``ApplicationWindow`` with a 6-digit (opaque) colour;
* the first full-size child still fills the parent and is the wallpaper;
* the wallpaper artwork stays screen-sized and offset by the window's global
  position, so the body is a viewport and not an origin-anchored image;
* an opaque base colour sits under the image, so a missing image never yields
  alpha;
* nothing in ``prototype/classic/`` sets an alpha-bearing window attribute or a
  graphics-backend override;
* every other top-level surface that must be opaque declares its colour, and
  the modal scrims declare their own alpha explicitly.

A change that makes the window transparent without saying so fails here. A
change that anchors the wallpaper to the window origin (the seam the
``Wallpaper.qml`` header comment says was fixed) also fails here.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_QML = CLASSIC / "Main.qml"
WALLPAPER_QML = CLASSIC / "Wallpaper.qml"
MAIN_CPP = CLASSIC / "main.cpp"
EVIDENCE = ROOT / "docs" / "evidence" / "WINDOW_BACKGROUND_20261204.md"

_lines_cache: dict[str, list[str]] = {}


def lines_of(path: Path) -> list[str]:
    """Return the file's lines, cached; the file must be UTF-8 text."""
    key = str(path)
    if key not in _lines_cache:
        _lines_cache[key] = path.read_text(encoding="utf-8").splitlines()
    return _lines_cache[key]


def line_numbers(path: Path, literal: str) -> list[int]:
    """1-based line numbers whose text contains ``literal`` exactly."""
    return [index + 1 for index, row in enumerate(lines_of(path)) if literal in row]


def cited(path: Path, lineno: int, literal: str) -> str:
    """Assert ``path:lineno`` still contains ``literal`` and return that line.

    The failure message says where the text moved, so a genuine refactor is a
    one-line citation update rather than a hunt.
    """
    rows = lines_of(path)
    if lineno < 1 or lineno > len(rows):
        raise AssertionError(
            f"{path.name} has {len(rows)} lines; the citation :{lineno} is gone")
    actual = rows[lineno - 1]
    if literal in actual:
        return actual
    moved = line_numbers(path, literal)
    where = ("now at line(s) " + ", ".join(map(str, moved))) if moved else "absent"
    raise AssertionError(
        f"{path.name}:{lineno} no longer reads {literal!r} (found: {actual!r}); "
        f"the text is {where}. Update this citation only if the change is intended.")


def opaque_hex(value: str, where: str) -> str:
    """A declared colour that cannot carry alpha: exactly #RRGGBB."""
    match = re.fullmatch(r"\s*\"?(#[0-9a-fA-F]{8}|#[0-9a-fA-F]{6}|transparent)\"?\s*", value)
    if match is None:
        raise AssertionError(
            f"{where} declares {value!r}; expected an opaque 6-digit #RRGGBB "
            "colour. 8-digit #AARRGGBB or \"transparent\" means the surface is "
            "no longer opaque, and that must be a deliberate, recorded change.")
    colour = match.group(1)
    if len(colour) != 7:
        raise AssertionError(
            f"{where} declares {colour!r}; that carries explicit alpha, so the "
            "surface is no longer opaque. Make that a deliberate, recorded change.")
    return colour


def colour_value(path: Path, lineno: int) -> str:
    """The quoted value of a cited ``color:`` / ``border.color:`` line."""
    match = re.search(r'"(#[0-9a-fA-F]{6,8}|transparent)"', lines_of(path)[lineno - 1])
    if match is None:
        raise AssertionError(f"{path.name}:{lineno} is not a colour declaration")
    return match.group(1)


class RootWindowTests(unittest.TestCase):
    """The root object is an opaque, visible, correctly sized window."""

    def test_root_is_an_application_window(self):
        # Main.qml:5 - the only root; QQmlApplicationEngine requires it.
        self.assertEqual(cited(MAIN_QML, 5, "ApplicationWindow {").strip(),
                         "ApplicationWindow {")

    def test_declared_window_colour_is_opaque(self):
        row = cited(MAIN_QML, 13, 'color: "#eef2f8"')
        self.assertEqual(opaque_hex(row.split("color:", 1)[1], "Main.qml:13"),
                         "#eef2f8")

    def test_root_is_visible_without_host_show_call(self):
        # Main.qml:11 - visible: true is what makes the loaded root map; there
        # is no window->show() in main.cpp, so this line is load-bearing.
        self.assertEqual(cited(MAIN_QML, 11, "visible: true").strip(),
                         "visible: true")

    def test_root_size_matches_the_measured_window(self):
        # Main.qml:7-8 - 1200x750 is what xwininfo reported in the guest.
        self.assertEqual(cited(MAIN_QML, 7, "width: 1200").strip(), "width: 1200")
        self.assertEqual(cited(MAIN_QML, 8, "height: 750").strip(), "height: 750")

    def test_root_declares_no_background_override_or_root_alpha(self):
        # A root-level `background:` (including `background: null`) or a
        # root-level `opacity:` would let the window body become transparent
        # while the children still render. Both are absent by construction.
        rows = lines_of(MAIN_QML)
        offenders = [
            f"Main.qml:{index + 1}: {row.strip()}"
            for index, row in enumerate(rows)
            if re.match(r"^ {4}(background|opacity)\s*:", row)
        ]
        self.assertEqual(offenders, [], "root-level alpha surface introduced")
        self.assertEqual(line_numbers(MAIN_QML, "background: null"), [])
        self.assertEqual(line_numbers(MAIN_QML, "flags:"), [])


class WallpaperViewportTests(unittest.TestCase):
    """The body is a viewport into a screen-sized, position-offset artwork."""

    def test_first_full_size_child_is_the_wallpaper(self):
        # Main.qml:43 - the only child covering the whole client area, declared
        # before the top bar, the preview window, the overlays and the dock.
        # Trunk added the startup mark on the same line; the anchors are the
        # contract, the trailing completion handler is not.
        self.assertEqual(
            cited(MAIN_QML, 43, "Wallpaper { anchors.fill: parent;").strip(),
            'Wallpaper { anchors.fill: parent; Component.onCompleted: root.startupMark("wallpaper") }')

    def test_wallpaper_identity_matches_the_runtime_lookup(self):
        # Wallpaper.qml:16 names the item; Main.qml:66 finds it by that name to
        # bind the source. Two sides of one contract.
        self.assertEqual(cited(WALLPAPER_QML, 16, 'objectName: "canopyWallpaper"').strip(),
                         'objectName: "canopyWallpaper"')
        self.assertTrue(cited(MAIN_QML, 66, '=== "canopyWallpaper"').strip())

    def test_wallpaper_clips_its_artwork_to_the_window(self):
        # Wallpaper.qml:17 - without clip the oversized artwork would paint
        # outside the client area.
        self.assertEqual(cited(WALLPAPER_QML, 17, "clip: true").strip(), "clip: true")

    def test_artwork_is_sized_to_the_screen_not_the_window(self):
        # Wallpaper.qml:29-30 - screen size, so the picture is continuous with
        # the desktop rather than restarting at the window.
        self.assertEqual(
            cited(WALLPAPER_QML, 29,
                  "screenWidth: Math.max(1, Math.round(Screen.width))").strip(),
            "readonly property int screenWidth: Math.max(1, Math.round(Screen.width))")
        self.assertEqual(
            cited(WALLPAPER_QML, 30,
                  "screenHeight: Math.max(1, Math.round(Screen.height))").strip(),
            "readonly property int screenHeight: Math.max(1, Math.round(Screen.height))")

    def test_placement_is_offset_by_the_window_global_position(self):
        # Wallpaper.qml:25-27 read the host window; :52-53 place the artwork at
        # -windowX/-windowY. This pair is the viewport behaviour the header
        # comment describes: same screen pixel, same colour, window or not.
        self.assertEqual(cited(WALLPAPER_QML, 25,
                               "hostWindow: Window.window").strip(),
                         "readonly property var hostWindow: Window.window")
        self.assertTrue(cited(WALLPAPER_QML, 26, "windowGlobalX: hostWindow"))
        self.assertTrue(cited(WALLPAPER_QML, 27, "windowGlobalY: hostWindow"))
        self.assertEqual(cited(WALLPAPER_QML, 52, "x: -windowX,").strip(), "x: -windowX,")
        self.assertEqual(cited(WALLPAPER_QML, 53, "y: -windowY,").strip(), "y: -windowY,")

    def test_screen_framed_windows_keep_a_zero_artwork_origin(self):
        # Wallpaper.qml:70-71 decide the screen-fixed path (true for the
        # measured 1200x750 window on a 1920x1080 screen); :78-79 then keep the
        # origin at 0, which is what makes :52 read exactly -windowX.
        self.assertTrue(cited(WALLPAPER_QML, 70, "screenFramed: width <= screenWidth"))
        self.assertEqual(
            cited(WALLPAPER_QML, 78,
                  "artworkOriginX: screenFramed ? 0 : windowGlobalX").strip(),
            "readonly property int artworkOriginX: screenFramed ? 0 : windowGlobalX")
        self.assertEqual(
            cited(WALLPAPER_QML, 79,
                  "artworkOriginY: screenFramed ? 0 : windowGlobalY").strip(),
            "readonly property int artworkOriginY: screenFramed ? 0 : windowGlobalY")

    def test_image_is_placed_by_the_artwork_binding_not_the_window_origin(self):
        # Wallpaper.qml:94-95 bind x/y to the computed artwork placement. An
        # `anchors.fill: parent` here (the pre-fix shape) would restart the
        # picture at the window origin and reintroduce the seam.
        self.assertEqual(cited(WALLPAPER_QML, 94, "x: wallpaper.artwork.x").strip(),
                         "x: wallpaper.artwork.x")
        self.assertEqual(cited(WALLPAPER_QML, 95, "y: wallpaper.artwork.y").strip(),
                         "y: wallpaper.artwork.y")
        # The single filler in this file is the base colour rectangle.
        self.assertEqual(len(line_numbers(WALLPAPER_QML, "anchors.fill: parent")), 1)

    def test_image_never_stretches_the_artwork(self):
        # Wallpaper.qml:105 - crop, never fill/stretch, so the screen-aligned
        # pixel mapping stays 1:1 at the measured screen size.
        self.assertEqual(cited(WALLPAPER_QML, 105,
                               "fillMode: Image.PreserveAspectCrop").strip(),
                         "fillMode: Image.PreserveAspectCrop")

    def test_opaque_base_colour_sits_under_the_image(self):
        # Wallpaper.qml:87 - if the image fails or is still loading the body
        # shows this opaque blue, never the desktop.
        self.assertEqual(opaque_hex(colour_value(WALLPAPER_QML, 87), "Wallpaper.qml:87"),
                         "#92c7d9")


class NoAlphaWindowAttributeTests(unittest.TestCase):
    """Nothing in prototype/classic/ can make the top-level window translucent."""

    ALPHA_OR_BACKEND_TOKENS = (
        "WA_TranslucentBackground",
        "WA_NoSystemBackground",
        "WA_OpaquePaintEvent",
        "setAttribute(",
        "setFlags(",
        "setOpacity(",
        "setColor(",
        "setGraphicsApi",
        "setSceneGraphBackend",
        "QSurfaceFormat",
    )

    def _native_sources(self) -> list[Path]:
        return sorted(CLASSIC.glob("*.cpp")) + sorted(CLASSIC.glob("*.h"))

    def test_native_sources_set_no_alpha_bearing_window_attribute(self):
        hits: list[str] = []
        for path in self._native_sources():
            for token in self.ALPHA_OR_BACKEND_TOKENS:
                hits.extend(f"{path.name}:{n}: {t}"
                            for n in line_numbers(path, token) for t in (token,))
        self.assertEqual(
            hits, [],
            "a window attribute, opacity setter or graphics-backend override "
            "appeared in native source; the window's opacity must stay declared "
            "by Main.qml:13 alone")

    def test_only_transparent_pixels_are_image_canvases(self):
        # Qt::transparent is legitimate only as a QImage fill for icon artwork;
        # it must never reach a window or a widget.
        hits: list[str] = []
        for path in self._native_sources():
            for n in line_numbers(path, "Qt::transparent"):
                row = lines_of(path)[n - 1].strip()
                if ".fill(Qt::transparent)" not in row:
                    hits.append(f"{path.name}:{n}: {row}")
        self.assertEqual(hits, [])
        self.assertEqual(
            [(path.name, n) for path in self._native_sources()
             for n in line_numbers(path, "Qt::transparent")],
            [("RoundedDockIconProvider.cpp", 281),
             ("RoundedDockIconProvider.cpp", 469)])

    def test_qml_sets_no_window_flags_or_transparent_root_colour(self):
        for path in sorted(CLASSIC.glob("*.qml")):
            self.assertEqual(line_numbers(path, "flags:"), [],
                             f"{path.name} sets window flags")
            for n in line_numbers(path, 'color: "transparent"'):
                self.assertGreater(
                    len(lines_of(path)[n - 1]) - len(lines_of(path)[n - 1].lstrip()), 4,
                    f"{path.name}:{n} makes a top-level surface transparent; "
                    "only nested control backgrounds may be transparent")


class StartupPathTests(unittest.TestCase):
    """Startup flags cannot change what the window body paints."""

    def test_engine_loads_main_qml_and_requires_a_visible_root(self):
        # main.cpp:8152 loads the single QML root; :8156-8157 refuse to run if
        # it is not a visible QQuickWindow. No host code calls show().
        self.assertEqual(
            cited(MAIN_CPP, 8152,
                  'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")));').strip(),
            'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")));')
        self.assertTrue(cited(MAIN_CPP, 8156,
                              "qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst())"))
        self.assertTrue(cited(MAIN_CPP, 8157, "if (!window || !window->isVisible())"))

    def test_enable_system_apps_cannot_touch_the_window(self):
        # main.cpp:7487 reads the opt-in flag once. Every use of it is a
        # launcher/probe/context-property decision; none is a window or colour
        # decision, so the flag cannot explain a transparent body.
        self.assertEqual(
            cited(MAIN_CPP, 7487,
                  'const bool enableSystemApps = args.contains(QStringLiteral("--enable-system-apps"));').strip(),
            'const bool enableSystemApps = args.contains(QStringLiteral("--enable-system-apps"));')
        self.assertEqual(len(line_numbers(MAIN_CPP, '"--enable-system-apps"')), 1)
        offenders = [
            f"main.cpp:{n}: {lines_of(MAIN_CPP)[n - 1].strip()}"
            for n in line_numbers(MAIN_CPP, "enableSystemApps")
            if re.search(r"window->|color|Color|opacity|Opacity", lines_of(MAIN_CPP)[n - 1])
        ]
        self.assertEqual(offenders, [])

    def test_self_tests_return_before_the_engine_exists(self):
        # main.cpp:7837 creates the engine; the launch/catalogue self-tests
        # return earlier, so no self-test flag reaches the scene.
        engine_line = line_numbers(MAIN_CPP, "QQmlApplicationEngine engine;")[0]
        for flag in ("--self-test-native-host-events",
                     "--self-test-launcher-catalog-model",
                     "--self-test-system-apps"):
            flag_lines = line_numbers(MAIN_CPP, f'"{flag}"')
            self.assertEqual(len(flag_lines), 1, f"{flag} must be read once")
            self.assertLess(flag_lines[0], engine_line,
                            f"{flag} must return before the QML engine is created")

    def test_self_test_capture_reads_the_window_not_the_screen(self):
        # main.cpp:10837 grabs the window's own framebuffer. A capture taken this
        # way cannot contain desktop pixels, which is why it is the frame that
        # settles "transparent or painting" (see the evidence record, section 3).
        self.assertEqual(
            cited(MAIN_CPP, 10837, "const QImage frame = window->grabWindow();").strip(),
            "const QImage frame = window->grabWindow();")


class OpaqueSurfaceTests(unittest.TestCase):
    """Every other top-level surface declares its own opaque colour."""

    def test_files_preview_panel_is_an_opaque_rectangle(self):
        # PreviewWindow.qml:9 is a Rectangle (not a window) and :294 declares
        # its opaque face.
        self.assertEqual(cited(CLASSIC / "PreviewWindow.qml", 9, "Rectangle {").strip(),
                         "Rectangle {")
        self.assertEqual(
            opaque_hex(colour_value(CLASSIC / "PreviewWindow.qml", 294),
                       "PreviewWindow.qml:294"),
            "#f9fbff")

    def test_overlay_surfaces_declare_an_opaque_panel_and_an_explicit_scrim(self):
        # The four overlays are FocusScope containers (transparent by nature);
        # each paints an opaque panel card and a scrim whose alpha is written
        # down, so "transparent" is never the surface's own colour.
        overlays = (
            ("LauncherOverlay.qml", 6, 586, 600),
            ("NotificationCenter.qml", 45, 909, 923),
            ("SettingsPanel.qml", 12, 938, 952),
            ("QuickControlsOverlay.qml", 11, 1043, 1072),
        )
        for name, root_line, scrim_line, panel_line in overlays:
            path = CLASSIC / name
            self.assertEqual(cited(path, root_line, "FocusScope {").strip(),
                             "FocusScope {", f"{name} root changed type")
            scrim = colour_value(path, scrim_line)
            self.assertRegex(scrim, r"^#[0-9a-fA-F]{8}$",
                             f"{name}:{scrim_line} must state its scrim alpha")
            self.assertEqual(
                opaque_hex('"' + colour_value(path, panel_line) + '"',
                           f"{name}:{panel_line}"),
                "#f3f8fc")

    def test_evidence_record_cites_the_same_anchors(self):
        # The record and this contract must not drift apart.
        record = EVIDENCE.read_text(encoding="utf-8")
        for anchor in ("Main.qml:43", "Wallpaper.qml:26", "Wallpaper.qml:52",
                       "Main.qml:13"):
            self.assertIn(anchor, record, f"evidence record lost the {anchor} citation")


if __name__ == "__main__":
    unittest.main()
