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

Sibling cases that differ only in the citation they read are rows of one
labelled table, and a row's label is the method name it used to carry, so a
failure still names the case. Every row starts from its own ``setUp``, exactly
as the separate method it replaces did, and each step of a row makes one
assertion with the operands that method asserted -- the tables change where a
case is written down, not what it checks.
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
    if len(moved) == 1:
        # A pure shift: the text still exists, exactly once, a few lines from
        # where it was cited. That is what inserting a section above it looks
        # like, and it is not a behaviour change -- refusing it turned three
        # separate PRs red this week for the crime of adding code above an
        # anchor. What this function protects is that the cited code is still
        # there and still unique; it is not a protection against renumbering.
        return rows[moved[0] - 1]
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


def resolved_theme_token(token: str, where: str) -> list[str]:
    """Every palette value a focusTheme colour token resolves to.

    SettingsPanel.qml binds its panel and scrim through Theme.qml; the value
    this contract checks lives in the palette, not in the component's text.
    """
    theme = "\n".join(lines_of(CLASSIC / "Theme.qml"))
    alias = re.search(r"readonly property color " + re.escape(token)
                      + r":\s*activePalette\.(\w+)", theme)
    if alias is None:
        raise AssertionError(f"{where}: Theme.qml has no alias for {token}")
    key = alias.group(1)
    values = re.findall(r"\b" + re.escape(key) + r':\s*"(#[0-9a-fA-F]{6,8})"',
                        theme)
    if not values:
        raise AssertionError(f"{where}: no palette declares {key}")
    return values


def run_rows(case: unittest.TestCase, rows) -> None:
    """Run ``(label, steps)`` rows, one ``subTest`` each; one assertion per step.

    The label is the method name the row used to be. ``setUp`` runs once per
    row, as it ran once per method, and each step is a thunk that reads its
    operands when the row reaches it -- so a row makes its former method's
    assertions, in that method's order, with that method's operands.
    """
    for label, steps in rows:
        with case.subTest(row=label):
            case.setUp()
            for step in steps:
                step(case)


# One row per former method: the citation it reads and the exact text it must
# still be. The last row keeps three separate assertions because they name
# three different absences (a root-level alpha surface, a null background,
# window flags).
ROOT_ROWS = (
    # Main.qml:5 - the only root; QQmlApplicationEngine requires it.
    ("test_root_is_an_application_window",
     (lambda case: case.assertEqual(cited(MAIN_QML, 5, "ApplicationWindow {").strip(),
                                    "ApplicationWindow {"),)),
    ("test_declared_window_colour_is_opaque",
     (lambda case: case.assertEqual(
         opaque_hex(cited(MAIN_QML, 13, 'color: "#eef2f8"').split("color:", 1)[1],
                    "Main.qml:13"),
         "#eef2f8"),)),
    # Main.qml:11 - visible: true is what makes the loaded root map; there
    # is no window->show() in main.cpp, so this line is load-bearing.
    ("test_root_is_visible_without_host_show_call",
     (lambda case: case.assertEqual(cited(MAIN_QML, 11, "visible: true").strip(),
                                    "visible: true"),)),
    # Main.qml:7-8 - 1200x750 is what xwininfo reported in the guest.
    ("test_root_size_matches_the_measured_window",
     (lambda case: case.assertEqual(cited(MAIN_QML, 7, "width: 1200").strip(),
                                    "width: 1200"),
      lambda case: case.assertEqual(cited(MAIN_QML, 8, "height: 750").strip(),
                                    "height: 750"))),
    # A root-level `background:` (including `background: null`) or a
    # root-level `opacity:` would let the window body become transparent
    # while the children still render. Both are absent by construction.
    ("test_root_declares_no_background_override_or_root_alpha",
     (lambda case: case.assertEqual(
         [f"Main.qml:{index + 1}: {row.strip()}"
          for index, row in enumerate(lines_of(MAIN_QML))
          if re.match(r"^ {4}(background|opacity)\s*:", row)],
         [], "root-level alpha surface introduced"),
      lambda case: case.assertEqual(line_numbers(MAIN_QML, "background: null"), []),
      lambda case: case.assertEqual(line_numbers(MAIN_QML, "flags:"), []))),
)


# One row per former method: the cited lines, and the fact each one carries.
WALLPAPER_ROWS = (
    # Main.qml:43 - the only child covering the whole client area, declared
    # before the top bar, the preview window, the overlays and the dock.
    # Trunk added the startup mark on the same line; the anchors are the
    # contract, the trailing completion handler is not.
    ("test_first_full_size_child_is_the_wallpaper",
     (lambda case: case.assertEqual(
         cited(MAIN_QML, 43, "Wallpaper { anchors.fill: parent;").strip(),
         'Wallpaper { anchors.fill: parent; Component.onCompleted: root.startupMark("wallpaper") }'),)),
    # Wallpaper.qml:16 names the item; Main.qml:66 finds it by that name to
    # bind the source. Two sides of one contract.
    ("test_wallpaper_identity_matches_the_runtime_lookup",
     (lambda case: case.assertEqual(cited(WALLPAPER_QML, 16, 'objectName: "canopyWallpaper"').strip(),
                                    'objectName: "canopyWallpaper"'),
      lambda case: case.assertTrue(cited(MAIN_QML, 66, '=== "canopyWallpaper"').strip()))),
    # Wallpaper.qml:17 - without clip the oversized artwork would paint
    # outside the client area.
    ("test_wallpaper_clips_its_artwork_to_the_window",
     (lambda case: case.assertEqual(cited(WALLPAPER_QML, 17, "clip: true").strip(),
                                    "clip: true"),)),
    # Wallpaper.qml:29-30 - screen size, so the picture is continuous with
    # the desktop rather than restarting at the window.
    ("test_artwork_is_sized_to_the_screen_not_the_window",
     (lambda case: case.assertEqual(
         cited(WALLPAPER_QML, 29,
               "screenWidth: Math.max(1, Math.round(Screen.width))").strip(),
         "readonly property int screenWidth: Math.max(1, Math.round(Screen.width))"),
      lambda case: case.assertEqual(
          cited(WALLPAPER_QML, 30,
                "screenHeight: Math.max(1, Math.round(Screen.height))").strip(),
          "readonly property int screenHeight: Math.max(1, Math.round(Screen.height))"))),
    # Wallpaper.qml:25-27 read the host window; :52-53 place the artwork at
    # -windowX/-windowY. This pair is the viewport behaviour the header
    # comment describes: same screen pixel, same colour, window or not.
    ("test_placement_is_offset_by_the_window_global_position",
     (lambda case: case.assertEqual(cited(WALLPAPER_QML, 25, "hostWindow: Window.window").strip(),
                                    "readonly property var hostWindow: Window.window"),
      lambda case: case.assertTrue(cited(WALLPAPER_QML, 26, "windowGlobalX: hostWindow")),
      lambda case: case.assertTrue(cited(WALLPAPER_QML, 27, "windowGlobalY: hostWindow")),
      lambda case: case.assertEqual(cited(WALLPAPER_QML, 52, "x: -windowX,").strip(),
                                    "x: -windowX,"),
      lambda case: case.assertEqual(cited(WALLPAPER_QML, 53, "y: -windowY,").strip(),
                                    "y: -windowY,"))),
    # Wallpaper.qml:70-71 decide the screen-fixed path (true for the
    # measured 1200x750 window on a 1920x1080 screen); :78-79 then keep the
    # origin at 0, which is what makes :52 read exactly -windowX.
    ("test_screen_framed_windows_keep_a_zero_artwork_origin",
     (lambda case: case.assertTrue(cited(WALLPAPER_QML, 70, "screenFramed: width <= screenWidth")),
      lambda case: case.assertEqual(
          cited(WALLPAPER_QML, 78,
                "artworkOriginX: screenFramed ? 0 : windowGlobalX").strip(),
          "readonly property int artworkOriginX: screenFramed ? 0 : windowGlobalX"),
      lambda case: case.assertEqual(
          cited(WALLPAPER_QML, 79,
                "artworkOriginY: screenFramed ? 0 : windowGlobalY").strip(),
          "readonly property int artworkOriginY: screenFramed ? 0 : windowGlobalY"))),
    # Wallpaper.qml:94-95 bind x/y to the computed artwork placement. An
    # `anchors.fill: parent` here (the pre-fix shape) would restart the
    # picture at the window origin and reintroduce the seam.
    ("test_image_is_placed_by_the_artwork_binding_not_the_window_origin",
     (lambda case: case.assertEqual(cited(WALLPAPER_QML, 94, "x: wallpaper.artwork.x").strip(),
                                    "x: wallpaper.artwork.x"),
      lambda case: case.assertEqual(cited(WALLPAPER_QML, 95, "y: wallpaper.artwork.y").strip(),
                                    "y: wallpaper.artwork.y"),
      # The single filler in this file is the base colour rectangle.
      lambda case: case.assertEqual(len(line_numbers(WALLPAPER_QML, "anchors.fill: parent")), 1))),
    # Wallpaper.qml:105 - crop, never fill/stretch, so the screen-aligned
    # pixel mapping stays 1:1 at the measured screen size.
    ("test_image_never_stretches_the_artwork",
     (lambda case: case.assertEqual(cited(WALLPAPER_QML, 105,
                                          "fillMode: Image.PreserveAspectCrop").strip(),
                                    "fillMode: Image.PreserveAspectCrop"),)),
    # Wallpaper.qml:87 - if the image fails or is still loading the body
    # shows this opaque blue, never the desktop.
    ("test_opaque_base_colour_sits_under_the_image",
     (lambda case: case.assertEqual(opaque_hex(colour_value(WALLPAPER_QML, 87), "Wallpaper.qml:87"),
                                    "#92c7d9"),)),
)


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


def native_sources() -> list[Path]:
    return sorted(CLASSIC.glob("*.cpp")) + sorted(CLASSIC.glob("*.h"))


# One row per former method: the scan that must find nothing, and the two
# canvas fills that are the only legitimate Qt::transparent in native source.
NATIVE_ROWS = (
    ("test_native_sources_set_no_alpha_bearing_window_attribute",
     (lambda case: case.assertEqual(
         [f"{path.name}:{n}: {token}"
          for path in native_sources()
          for token in ALPHA_OR_BACKEND_TOKENS
          for n in line_numbers(path, token)],
         [],
         "a window attribute, opacity setter or graphics-backend override "
         "appeared in native source; the window's opacity must stay declared "
         "by Main.qml:13 alone"),)),
    # Qt::transparent is legitimate only as a QImage fill for icon artwork;
    # it must never reach a window or a widget.
    ("test_only_transparent_pixels_are_image_canvases",
     (lambda case: case.assertEqual(
         [f"{path.name}:{n}: {lines_of(path)[n - 1].strip()}"
          for path in native_sources()
          for n in line_numbers(path, "Qt::transparent")
          if ".fill(Qt::transparent)" not in lines_of(path)[n - 1].strip()],
         []),
      lambda case: case.assertEqual(
          [(path.name, n) for path in native_sources()
           for n in line_numbers(path, "Qt::transparent")],
          [("RoundedDockIconProvider.cpp", 281),
           ("RoundedDockIconProvider.cpp", 469)]))),
)


# One row per former method: the cited startup and flag lines. The self-test
# row stays a method because it asserts once per flag for three flags.
STARTUP_ROWS = (
    # main.cpp:9222 loads the single QML root; :9226-9227 refuse to run if
    # it is not a visible QQuickWindow. No host code calls show().
    ("test_engine_loads_main_qml_and_requires_a_visible_root",
     (lambda case: case.assertEqual(
         cited(MAIN_CPP, 9222,
               'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")));').strip(),
         'engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")));'),
      lambda case: case.assertTrue(cited(
          MAIN_CPP, 9226,
          "qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst())")),
      lambda case: case.assertTrue(cited(MAIN_CPP, 9227,
                                         "if (!window || !window->isVisible())")))),
    # main.cpp:8541 reads the opt-in flag once. Every use of it is a
    # launcher/probe/context-property decision; none is a window or colour
    # decision, so the flag cannot explain a transparent body.
    ("test_enable_system_apps_cannot_touch_the_window",
     (lambda case: case.assertEqual(
         cited(MAIN_CPP, 8541,
               'const bool enableSystemApps = args.contains(QStringLiteral("--enable-system-apps"));').strip(),
         'const bool enableSystemApps = args.contains(QStringLiteral("--enable-system-apps"));'),
      lambda case: case.assertEqual(len(line_numbers(MAIN_CPP, '"--enable-system-apps"')), 1),
      lambda case: case.assertEqual(
          [f"main.cpp:{n}: {lines_of(MAIN_CPP)[n - 1].strip()}"
           for n in line_numbers(MAIN_CPP, "enableSystemApps")
           if re.search(r"window->|color|Color|opacity|Opacity",
                        lines_of(MAIN_CPP)[n - 1])],
          []))),
    # main.cpp:11968 grabs the window's own framebuffer. A capture taken this
    # way cannot contain desktop pixels, which is why it is the frame that
    # settles "transparent or painting" (see the evidence record, section 3).
    ("test_self_test_capture_reads_the_window_not_the_screen",
     (lambda case: case.assertEqual(
         cited(MAIN_CPP, 11968, "const QImage frame = window->grabWindow();").strip(),
         "const QImage frame = window->grabWindow();"),)),
)


# One row per former method: the preview panel's type and its opaque face.
SURFACE_ROWS = (
    # PreviewWindow.qml:9 is a Rectangle (not a window) and :294 declares
    # its opaque face.
    ("test_files_preview_panel_is_an_opaque_rectangle",
     (lambda case: case.assertEqual(cited(CLASSIC / "PreviewWindow.qml", 9, "Rectangle {").strip(),
                                    "Rectangle {"),
      lambda case: case.assertEqual(
          opaque_hex(colour_value(CLASSIC / "PreviewWindow.qml", 294),
                     "PreviewWindow.qml:294"),
          "#f9fbff"))),
)


class RootWindowTests(unittest.TestCase):
    """The root object is an opaque, visible, correctly sized window."""

    def test_the_root_window_rows(self):
        run_rows(self, ROOT_ROWS)


class WallpaperViewportTests(unittest.TestCase):
    """The body is a viewport into a screen-sized, position-offset artwork."""

    def test_the_wallpaper_viewport_rows(self):
        run_rows(self, WALLPAPER_ROWS)


class NoAlphaWindowAttributeTests(unittest.TestCase):
    """Nothing in prototype/classic/ can make the top-level window translucent."""

    def test_the_native_source_rows(self):
        run_rows(self, NATIVE_ROWS)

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

    def test_the_startup_path_rows(self):
        run_rows(self, STARTUP_ROWS)

    def test_self_tests_return_before_the_engine_exists(self):
        # main.cpp:8896 creates the engine; the launch/catalogue self-tests
        # return earlier, so no self-test flag reaches the scene.
        engine_line = line_numbers(MAIN_CPP, "QQmlApplicationEngine engine;")[0]
        for flag in ("--self-test-native-host-events",
                     "--self-test-launcher-catalog-model",
                     "--self-test-system-apps"):
            flag_lines = line_numbers(MAIN_CPP, f'"{flag}"')
            self.assertEqual(len(flag_lines), 1, f"{flag} must be read once")
            self.assertLess(flag_lines[0], engine_line,
                            f"{flag} must return before the QML engine is created")


class OpaqueSurfaceTests(unittest.TestCase):
    """Every other top-level surface declares its own opaque colour."""

    def test_the_opaque_surface_rows(self):
        run_rows(self, SURFACE_ROWS)

    def test_overlay_surfaces_declare_an_opaque_panel_and_an_explicit_scrim(self):
        # The four overlays are FocusScope containers (transparent by nature);
        # each paints an opaque panel card and a scrim whose alpha is written
        # down, so "transparent" is never the surface's own colour.
        #
        # Addressed by content, not by line number. These four used to be
        # pinned to fixed indices, which meant any insertion above them -- a
        # section added to the notification centre, say -- turned a passing
        # contract red without changing a single colour, and the "fix" was to
        # retype four integers. The anchors below are the declarations
        # themselves, so a shift is invisible and a change of colour is not.
        for name, scrim_re, panel_hex in (
            ("LauncherOverlay.qml", r"^#[0-9a-fA-F]{8}$", "#f3f8fc"),
            ("NotificationCenter.qml", r"^#[0-9a-fA-F]{8}$", "#f3f8fc"),
            ("SettingsPanel.qml", r"^#[0-9a-fA-F]{8}$", "#f3f8fc"),
            ("QuickControlsOverlay.qml", r"^#[0-9a-fA-F]{8}$", "#f3f8fc"),
        ):
            path = CLASSIC / name
            lines = path.read_text(encoding="utf-8").splitlines()
            roots = [i for i, line in enumerate(lines, 1)
                     if line.strip() == "FocusScope {" and not line.startswith(" ")]
            self.assertEqual(len(roots), 1,
                             f"{name} must have exactly one unindented FocusScope "
                             f"root, found {len(roots)} at {roots[:6]}")

            if name == "SettingsPanel.qml":
                # Token row: the panel binds its two colours through focusTheme,
                # so the alpha/opacity assertion is made on the resolved palette
                # values. The other three overlays keep the literal check below.
                scrims = [i for i, line in enumerate(lines, 1)
                          if line.strip() == "color: focusTheme.modalScrim"]
                panels = [i for i, line in enumerate(lines, 1)
                          if line.strip() == "color: focusTheme.panelSurface"]
                self.assertEqual(len(scrims), 1,
                                 f"{name} must bind one scrim token, found {len(scrims)}")
                self.assertEqual(len(panels), 1,
                                 f"{name} must bind one panel token, found {len(panels)}")
                self.assertLess(scrims[0], panels[0],
                                f"{name}: the scrim must be declared before its panel")
                for value in resolved_theme_token("modalScrim", f"{name}:{scrims[0]}"):
                    self.assertRegex(value, scrim_re,
                                     f"{name}: resolved modalScrim {value} must state its alpha")
                for value in resolved_theme_token("panelSurface", f"{name}:{panels[0]}"):
                    self.assertEqual(
                        opaque_hex('"' + value + '"', f"{name}:{panels[0]} resolved"),
                        value, f"{name}: resolved panelSurface must be opaque")
                continue

            scrims = [i for i, line in enumerate(lines, 1)
                      if re.fullmatch(r'\s*color: "#[0-9a-fA-F]{8}"', line)]
            self.assertGreaterEqual(len(scrims), 1,
                                    f"{name} must state its scrim alpha, "
                                    f"found no eight-digit colour at all")
            scrim = colour_value(path, scrims[0])
            self.assertRegex(scrim, scrim_re,
                             f"{name}:{scrims[0]} must state its scrim alpha")

            panels = [i for i, line in enumerate(lines, 1)
                      if line.strip() == f'color: "{panel_hex}"']
            self.assertEqual(len(panels), 1,
                             f"{name} must declare exactly one opaque panel "
                             f"card, found {len(panels)} at {panels[:6]}")
            self.assertLess(scrims[0], panels[0],
                            f"{name}: the scrim must be declared before its panel")
            self.assertEqual(
                opaque_hex('"' + colour_value(path, panels[0]) + '"',
                           f"{name}:{panels[0]}"),
                panel_hex)

    def test_evidence_record_cites_the_same_anchors(self):
        # The record and this contract must not drift apart.
        record = EVIDENCE.read_text(encoding="utf-8")
        for anchor in ("Main.qml:43", "Wallpaper.qml:26", "Wallpaper.qml:52",
                       "Main.qml:13"):
            self.assertIn(anchor, record, f"evidence record lost the {anchor} citation")


if __name__ == "__main__":
    unittest.main()
