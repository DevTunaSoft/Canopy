"""Executable geometry for the Classic Controls capsule (#1079, measured in #1095).

Why this gate exists
--------------------
#1079 put a "Controls" capsule 8 px to the right of the dock and described its
760 x 500 placement in prose: "dock right edge ~ 626 px + 8 px gap + ~80 px
capsule ~ 714 px inside 760 px". Every number in that sentence is wrong, and
nothing executed it, so nothing failed. The real declarations give a dock of
541 px, a right edge of 650.5 px, and a capsule of 76 px occupying
658.5-734.5 px.

The capsule's box is therefore not a comment: it is a function of five
declarations, and this module computes it from the committed QML rather than
restating it.

  dock width   = min(window - 32, tiles * tileWidth
                                 + (tiles - 1) * dockSpacing
                                 + 2 * dockPadding)          -- Main.qml L385
  dock right   = dockX + dock width                          (dock is centred)
  capsule left = dock right + anchors.leftMargin              -- Main.qml L348-349
  capsule top  = dock top + (dockSize - barHeight) / 2        -- verticalCenter
  capsule size = 76 x barHeight
                 (76 = label 52 + leftPadding 12 + rightPadding 12; only the
                  24 px of padding is arithmetic, the 52 px is a text metric
                  and is taken from the frames)

Measured frames (#1095)
-----------------------
Run 47405252779, artifact 15877314910, head b9e2ee78:

* 1200 x 750  capsule dark box x 879-954, fill y 665-694
* 1920 x 1080 capsule dark box x 1239-1314, fill y 995-1024
* 760 x 500   the launcher panel covers the whole dock band; no pixel of the
              dock or the capsule is visible, so placement at that size is
              arithmetic only and is labelled as such below.

No PNG is read here: the frames live in the evidence branch (#1095) and are not
committed to this one. The measured integers are transcribed with their
provenance, and every test that uses one says which frame it came from.

What this gate cannot prove
---------------------------
It computes where the capsule is *declared* to be; it cannot show that Qt drew
it there, that it is not clipped by the window, or that it is legible over the
wallpaper. A frame smaller than the dock's own minimum would show clipping: at a
window narrower than 573 px the dock fills the width and the capsule is drawn
68 px past the right edge. The 760 x 500 frame cannot show that, because the
launcher hides the band; it needs a frame under 573 px wide with the launcher
closed, and none exists.
"""
from fractions import Fraction
import math
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"

THEME_QML = CLASSIC / "Theme.qml"
MAIN_QML = CLASSIC / "Main.qml"
DOCK_TILE_QML = CLASSIC / "DockTile.qml"

AFFORDANCE_START = "    Button {\n        id: quickControlsAffordance"
DOCK_START = "    Rectangle {\n        id: dock"

# --- measured from the frames, #1095 (run 47405252779 / artifact 15877314910) --
# Fully covered pixel columns of the capsule's dark box, and the rows of its
# fill (the top and bottom rows are the 1 px light border, because
# cornerRadius 24 clamps to half the 32 px height and the edge is border
# across the full width).
FRAMES = {
    (1200, 750): {"x": (879, 954), "fill_y": (665, 694)},
    (1920, 1080): {"x": (1239, 1314), "fill_y": (995, 1024)},
}
# No frame measurement exists for 760 x 500: the launcher covers the band.
ARITHMETIC_ONLY_SIZES = ((760, 500),)

# The capsule's measured width, constant across both frames. 76 - 2 * 12 px of
# padding leaves 52 px for the "Controls" label at 13 px Medium: that 52 is a
# font metric, not a Theme.qml integer, which is why it is measured and pinned
# here instead of derived.
CAPSULE_WIDTH = 76

EXPECTED_THEME = {"barHeight": 32, "dockSize": 96,
                  "dockPadding": 14, "dockSpacing": 7}


def _text(path):
    return path.read_text(encoding="utf-8")


def _block(source, start, end_marker="\n    }\n"):
    start_at = source.index(start)
    end_at = source.index(end_marker, start_at) + len(end_marker)
    return source[start_at:end_at]


def theme_int(source, name):
    match = re.search(r"readonly property int " + name + r":\s*(\d+)", source)
    if match is None:
        raise AssertionError("Theme.qml declares no int " + name)
    return int(match.group(1))


def declarations(theme=None, main=None, tile=None):
    """Everything the capsule's box depends on, read from the committed QML."""
    theme = _text(THEME_QML) if theme is None else theme
    main = _text(MAIN_QML) if main is None else main
    tile = _text(DOCK_TILE_QML) if tile is None else tile

    dock = main[main.index(DOCK_START):]
    pill = _block(main, AFFORDANCE_START)

    clamp = re.search(r"width:\s*Math\.min\(root\.width - (\d+),", dock)
    bottom = re.search(r"anchors\.bottomMargin:\s*(\d+)", dock)
    spacing = re.search(r"^\s*spacing:\s*canopyTheme\.dockSpacing\s*$",
                        dock, re.M)
    model = dock[dock.index("model: canopyApprovedMode"):]
    approved, fallback = re.findall(
        r"\[\s*((?:\{ title: \"[^\"]+\" \},?\s*)+)\]", model)[:2]

    gap = re.search(r"anchors\.leftMargin:\s*(\d+)", pill)
    left_pad = re.search(r"leftPadding:\s*(\d+)", pill)
    right_pad = re.search(r"rightPadding:\s*(\d+)", pill)
    pill_height = re.search(r"height:\s*canopyTheme\.barHeight", pill)
    border = re.search(r"border\.width:", pill)
    label = re.search(r'text:\s*"([^"]+)"', pill[pill.index("contentItem:"):])
    pixel_size = re.search(r"font\.pixelSize:\s*(\d+)", pill)

    for name, match in (("root.width - N clamp", clamp),
                        ("dock bottomMargin", bottom),
                        ("dockRow spacing", spacing),
                        ("affordance leftMargin", gap),
                        ("affordance leftPadding", left_pad),
                        ("affordance rightPadding", right_pad),
                        ("affordance height", pill_height),
                        ("affordance border width", border),
                        ("affordance label", label),
                        ("affordance font size", pixel_size)):
        if match is None:
            raise AssertionError("Main.qml no longer declares " + name)

    tile_width = re.search(r"^\s*implicitWidth:\s*(\d+)\s*$", tile, re.M)
    if tile_width is None:
        raise AssertionError("DockTile.qml declares no implicitWidth")

    return {
        "barHeight": theme_int(theme, "barHeight"),
        "dockSize": theme_int(theme, "dockSize"),
        "dockPadding": theme_int(theme, "dockPadding"),
        "dockSpacing": theme_int(theme, "dockSpacing"),
        "tileWidth": int(tile_width.group(1)),
        "clamp": int(clamp.group(1)),
        "bottomMargin": int(bottom.group(1)),
        "gap": int(gap.group(1)),
        "leftPadding": int(left_pad.group(1)),
        "rightPadding": int(right_pad.group(1)),
        "tiles": len(re.findall(r"\{ title:", approved)),
        "fallbackTiles": len(re.findall(r"\{ title:", fallback)),
        "label": label.group(1),
        "fontPixelSize": int(pixel_size.group(1)),
    }


def geometry(width, height, capsule_width=CAPSULE_WIDTH, spec=None, **overrides):
    """The capsule's box and the dock's right edge, as exact fractions."""
    spec = declarations() if spec is None else dict(spec)
    spec.update(overrides)
    span = spec["tiles"] * spec["tileWidth"] + (spec["tiles"] - 1) * spec["dockSpacing"]
    dock_width = min(width - spec["clamp"], span + 2 * spec["dockPadding"])
    dock_x = Fraction(width - dock_width, 2)
    dock_right = dock_x + dock_width
    dock_y = Fraction(height - spec["bottomMargin"] - spec["dockSize"], 1)
    capsule_left = dock_right + spec["gap"]
    capsule_top = dock_y + Fraction(spec["dockSize"] - spec["barHeight"], 2)
    return {
        "dock_width": Fraction(dock_width),
        "dock_x": dock_x,
        "dock_right": dock_right,
        "dock_y": dock_y,
        "capsule_x0": capsule_left,
        "capsule_x1": capsule_left + capsule_width,
        "capsule_y0": capsule_top,
        "capsule_y1": capsule_top + spec["barHeight"],
        "capsule_width": Fraction(capsule_width),
        "capsule_height": Fraction(spec["barHeight"]),
        "dock_size": Fraction(spec["dockSize"]),
        "bottom_margin": Fraction(spec["bottomMargin"]),
        "gap": Fraction(spec["gap"]),
    }


def covered(box, key_x="capsule_x0", key_x1="capsule_x1",
            key_y="capsule_y0", key_y1="capsule_y1"):
    """Pixels the half-open box fully covers: [ceil(lo), ceil(hi) - 1]."""
    return (math.ceil(box[key_x]), math.ceil(box[key_y]),
            math.ceil(box[key_x1]) - 1, math.ceil(box[key_y1]) - 1)


class DeclarationTests(unittest.TestCase):
    def setUp(self):
        self.spec = declarations()

    def test_theme_geometry_is_the_approved_32_96_14_7(self):
        self.assertEqual({k: self.spec[k] for k in EXPECTED_THEME}, EXPECTED_THEME)

    def test_tiles_gap_clamp_and_bottom_margin(self):
        self.assertEqual(self.spec["tileWidth"], 58)
        self.assertEqual(self.spec["tiles"], 8)
        self.assertEqual(self.spec["fallbackTiles"], 6)
        self.assertEqual(self.spec["gap"], 8)
        self.assertEqual(self.spec["clamp"], 32)
        self.assertEqual(self.spec["bottomMargin"], 22)

    def test_dock_width_still_derives_from_the_tile_row(self):
        # 8 * 58 + 7 * 7 + 2 * 14 = 541. The 49 px of inter-tile spacing is the
        # term #1079's prose dropped to reach 492 and a 626 px right edge.
        span = 8 * 58 + 7 * 7
        self.assertEqual(span, 513)
        self.assertEqual(span - 8 * 58, 49)
        self.assertEqual(geometry(760, 500)["dock_width"], 541)

    def test_capsule_width_is_padding_plus_a_measured_label(self):
        self.assertEqual(CAPSULE_WIDTH - self.spec["leftPadding"]
                         - self.spec["rightPadding"], 52)
        self.assertEqual(self.spec["label"], "Controls")
        self.assertEqual(self.spec["fontPixelSize"], 13)


class MeasuredFrameTests(unittest.TestCase):
    """One test per frame; the numbers are #1095's, the box is computed."""

    def test_1200x750_matches_the_frame(self):
        box = geometry(1200, 750)
        pixels = covered(box)
        frame = FRAMES[(1200, 750)]
        self.assertEqual((pixels[0], pixels[2]), frame["x"])
        # y is inset by the 1 px border on both rows.
        self.assertEqual((pixels[1] + 1, pixels[3] - 1), frame["fill_y"])
        self.assertEqual(box["capsule_x0"], Fraction(878.5))
        self.assertEqual(box["capsule_x1"], Fraction(954.5))
        self.assertEqual((box["capsule_y0"], box["capsule_y1"]),
                         (Fraction(664), Fraction(696)))
        # the measured centre and the computed centre are the same number
        self.assertEqual((frame["x"][0] + frame["x"][1]) / 2,
                         (box["capsule_x0"] + box["capsule_x1"]) / 2)

    def test_1920x1080_matches_the_frame(self):
        box = geometry(1920, 1080)
        pixels = covered(box)
        frame = FRAMES[(1920, 1080)]
        self.assertEqual((pixels[0], pixels[2]), frame["x"])
        self.assertEqual((pixels[1] + 1, pixels[3] - 1), frame["fill_y"])
        self.assertEqual(box["capsule_x0"], Fraction(1238.5))

    def test_the_capsule_is_32_tall_and_centred_on_the_dock(self):
        for width, height in list(FRAMES) + list(ARITHMETIC_ONLY_SIZES):
            box = geometry(width, height)
            self.assertEqual(box["capsule_height"], 32)
            # verticalCenter on the dock: both centres are dock_y + dockSize/2.
            self.assertEqual((box["capsule_y0"] + box["capsule_y1"]) / 2,
                             box["dock_y"] + box["dock_size"] / 2)
            self.assertEqual(box["dock_y"],
                             Fraction(height) - box["bottom_margin"]
                             - box["dock_size"])

    def test_gap_is_8_px_and_the_capsule_clears_the_dock(self):
        for width, height in list(FRAMES) + list(ARITHMETIC_ONLY_SIZES):
            box = geometry(width, height)
            self.assertEqual(box["capsule_x0"] - box["dock_right"], box["gap"])
            self.assertEqual(box["gap"], 8)
            self.assertEqual(box["dock_width"], 541)
            # the dock is centred in the window, so its edges mirror
            self.assertEqual(box["dock_x"] + box["dock_right"], width)

    def test_the_dock_right_edge_is_not_626_at_760(self):
        box = geometry(760, 500)
        self.assertEqual(box["dock_right"], Fraction(650.5))
        self.assertNotEqual(box["dock_right"], 626)
        self.assertEqual(box["dock_width"], 541)


class ArithmeticOnlyTests(unittest.TestCase):
    def test_760x500_has_no_frame_measurement(self):
        # The launcher panel covers the whole band in that frame, so any number
        # for this size is arithmetic, not measurement. Recorded, not hidden.
        self.assertNotIn((760, 500), FRAMES)
        self.assertIn((760, 500), ARITHMETIC_ONLY_SIZES)

    def test_760x500_box_is_658_5_to_734_5(self):
        box = geometry(760, 500)
        self.assertEqual(box["capsule_x0"], Fraction(1317, 2))
        self.assertEqual(box["capsule_x1"], Fraction(1469, 2))
        self.assertLess(box["capsule_x1"], 760)

    def test_the_dock_fills_the_window_below_573_and_the_capsule_escapes(self):
        # dock = width - 32 once width - 32 < 541, i.e. below 573 px.
        self.assertEqual(geometry(573, 500)["dock_width"], 541)
        self.assertEqual(geometry(572, 500)["dock_width"], 540)
        box = geometry(500, 400)
        self.assertEqual(box["capsule_x1"] - 500, 68)


class WrongPairTests(unittest.TestCase):
    """Where #1079's 626 / 714 came from, executably."""

    def test_dropping_the_inter_tile_spacing_reproduces_626(self):
        # 8 * 58 + 2 * 14 = 492, centred in 760 -> right edge 626 exactly.
        spacing_zero = geometry(760, 500, dockSpacing=0)
        self.assertEqual(spacing_zero["dock_width"], 492)
        self.assertEqual(spacing_zero["dock_right"], 626)
        # and a rounded-up 80 px capsule puts its right edge at 714.
        self.assertEqual(spacing_zero["capsule_x0"] + 80, 714)

    def test_the_declared_gap_and_width_are_not_that_pair(self):
        box = geometry(760, 500)
        self.assertNotEqual(box["dock_width"], 492)
        self.assertNotEqual(box["capsule_x0"] + CAPSULE_WIDTH, 714)


class NegativeControlTests(unittest.TestCase):
    """Perturb one declaration and the frame comparison must fail."""

    def _mismatch(self, **overrides):
        box = geometry(1200, 750, **overrides)
        pixels = covered(box)
        return (pixels[0], pixels[2]) != FRAMES[(1200, 750)]["x"]

    def test_negative_control_wider_tile_fails_the_1200_frame(self):
        # A stale 60 px tile widens the dock by 16 px and moves the capsule
        # 8 px right: the frame check must catch it.
        self.assertTrue(self._mismatch(tileWidth=60))
        self.assertEqual(geometry(1200, 750, tileWidth=60)["dock_width"], 557)

    def test_negative_control_dropped_spacing_fails_the_1200_frame(self):
        self.assertTrue(self._mismatch(dockSpacing=0))

    def test_negative_control_wider_dock_padding_fails_the_1920_frame(self):
        box = geometry(1920, 1080, dockPadding=16)
        self.assertNotEqual(covered(box)[0:3:2], FRAMES[(1920, 1080)]["x"])

    def test_negative_control_taller_capsule_fails_the_fill_check(self):
        box = geometry(1200, 750, barHeight=36)
        pixels = covered(box)
        self.assertNotEqual((pixels[1] + 1, pixels[3] - 1),
                            FRAMES[(1200, 750)]["fill_y"])

    def test_negative_control_stale_theme_text_fails_the_frame(self):
        # Mutate the committed Theme.qml text, re-parse it, recompute: the
        # frame check must fail, so the gate is tied to the real declaration
        # and not to a copy of its numbers.
        stale = _text(THEME_QML).replace("dockSpacing: 7", "dockSpacing: 0")
        self.assertNotEqual(stale, _text(THEME_QML))
        spec = declarations(theme=stale)
        self.assertEqual(spec["dockSpacing"], 0)
        box = geometry(1200, 750, spec=spec)
        self.assertNotEqual((covered(box)[0], covered(box)[2]),
                            FRAMES[(1200, 750)]["x"])

    def test_the_unperturbed_computation_still_matches(self):
        self.assertFalse(self._mismatch())


if __name__ == "__main__":
    unittest.main()
