"""A screenshot gate must reject a frame that shows nothing.

The 20261206 probe wrote a uniformly black 1920x1080 PNG and every dimension
gate accepted it, while the evidence those gates carry (a dock focus ring of 492
changed pixels inside one 56x56 box) is far more specific than "a PNG of the
right size".  These tests pin the negative: blank frames of every palette fail,
real captures and flat dark palettes pass, and a blank dock band fails even when
the rest of the frame has content.
"""
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from tools import check_screenshot

ROOT = Path(__file__).resolve().parents[1]
REAL_760 = (ROOT / "docs" / "runtime_evidence_20261129" / "agent121_guest_evidence"
            / "evidence" / "screenshot_760x500.png")


def png_chunk(kind, payload):
    return (struct.pack(">I", len(payload)) + kind + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))


def write_png(path, width, height, pixel, channels=4, interlace=0):
    """Write a PNG whose every pixel comes from ``pixel(x, y)``."""
    mode = 6 if channels == 4 else 2
    rows = []
    for y in range(height):
        line = bytearray()
        for x in range(width):
            line.extend(pixel(x, y))
        rows.append(b"\x00" + bytes(line))
    header = struct.pack(">IIBBBBB", width, height, 8, mode, 0, 0, interlace)
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(b"".join(rows), 6))
        + png_chunk(b"IEND", b"")
    )


def flat(color):
    return lambda x, y: color


def dark_desktop(width, height, dock=True):
    """A flat-shaded dark Classic desktop: background, bar, surface, ink."""
    background = (18, 20, 24, 255)
    bar = (26, 29, 35, 255)
    surface = (30, 33, 40, 255)
    ink = (214, 220, 230, 255)
    bar_height = height // 12
    dock_top = height * 3 // 4
    dock_bottom = dock_top + height * 3 // 16
    left, right = width // 4, 3 * width // 4

    def pixel(x, y):
        if y < bar_height:
            if 4 <= y < bar_height - 4 and x % 7 < 4 and x < width // 3:
                return ink
            return bar
        if dock and left <= x < right and dock_top <= y < dock_bottom:
            if (x // 18 + y // 18) % 4 == 0:
                return ink
            return surface
        return background

    return pixel


class BlankFrameTests(unittest.TestCase):
    """Every palette of "nothing" must fail, not just black."""

    def test_uniform_frames_fail_at_every_ci_size(self):
        cases = {
            (1920, 1080): (0, 0, 0, 255),
            (1200, 750): (255, 255, 255, 255),
            (760, 500): (22, 24, 30, 255),
            (320, 200): (0, 0, 0, 255),
        }
        with tempfile.TemporaryDirectory() as directory:
            for (width, height), color in cases.items():
                with self.subTest(size=f"{width}x{height}", color=color):
                    path = Path(directory) / f"blank-{width}x{height}.png"
                    write_png(path, width, height, flat(color))
                    with self.assertRaisesRegex(ValueError, "1 distinct colours"):
                        check_screenshot.verify_png(path, width, height)

    def test_two_tone_frame_with_a_sliver_of_ink_fails(self):
        """A blank slide with one text line is still a blank slide."""
        def pixel(x, y):
            return (250, 250, 250, 255) if y < 2 else (0, 0, 0, 255)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sliver.png"
            write_png(path, 400, 300, pixel)
            with self.assertRaisesRegex(ValueError, "shows nothing"):
                check_screenshot.verify_png(path, 400, 300)

    def test_a_dimension_correct_blank_frame_is_not_accepted(self):
        """The exact 20261206 probe: correct size and structure, no content."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "probe-1920x1080.png"
            write_png(path, 1920, 1080, flat((0, 0, 0, 255)))
            with self.assertRaises(check_screenshot.ScreenshotError):
                check_screenshot.verify_png(path, 1920, 1080)


class RealFrameTests(unittest.TestCase):
    def test_a_real_capture_still_passes(self):
        self.assertTrue(REAL_760.is_file(), REAL_760)
        report = check_screenshot.verify_png(REAL_760, 760, 500)
        self.assertGreater(report["distinct_colors"], 100)
        self.assertGreater(report["non_background_percent"],
                           5 * check_screenshot.MIN_NON_BACKGROUND_PERCENT)

    def test_a_real_capture_passes_its_dock_band(self):
        report = check_screenshot.verify_png(
            REAL_760, 760, 500, region=(0, 370, 760, 500))
        self.assertGreater(report["region"]["non_background_percent"],
                           5 * check_screenshot.MIN_REGION_NON_BACKGROUND_PERCENT)

    def test_a_real_capture_with_a_blanked_dock_band_fails_only_the_band(self):
        width, height, channels, raw = check_screenshot.read_png(REAL_760)
        background = bytes((224, 224, 224))
        rows = [bytes(background * width if y >= 370 else line)
                for y, line in enumerate(
                    check_screenshot.scanlines(raw, width, height, channels))]
        mode = 6 if channels == 4 else 2
        header = struct.pack(">IIBBBBB", width, height, 8, mode, 0, 0, 0)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "band-blanked.png"
            path.write_bytes(
                b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header)
                + png_chunk(b"IDAT", zlib.compress(
                    b"".join(b"\x00" + row for row in rows), 6))
                + png_chunk(b"IEND", b""))
            check_screenshot.verify_png(path, width, height)
            with self.assertRaisesRegex(ValueError, "Region 0,370-760,500"):
                check_screenshot.verify_png(
                    path, width, height, region=(0, 370, 760, 500))


class DarkThemeTests(unittest.TestCase):
    def test_a_flat_dark_palette_passes(self):
        """Dark is a palette, not an absence of content."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dark.png"
            write_png(path, 300, 200, dark_desktop(300, 200))
            report = check_screenshot.verify_png(path, 300, 200)
            self.assertGreater(report["non_background_percent"],
                               check_screenshot.MIN_NON_BACKGROUND_PERCENT)
            self.assertLess(report["background_rgb"][0], 40,
                            "fixture must actually be dark")

    def test_a_dark_frame_with_its_dock_visible_passes_its_band(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dark-dock.png"
            write_png(path, 300, 200, dark_desktop(300, 200))
            report = check_screenshot.verify_png(
                path, 300, 200, region=(0, 150, 300, 200))
            self.assertGreater(report["region"]["non_background_percent"], 10)

    def test_a_dark_frame_whose_dock_is_missing_fails_the_band(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dark-nodock.png"
            write_png(path, 300, 200, dark_desktop(300, 200, dock=False))
            check_screenshot.verify_png(path, 300, 200)
            with self.assertRaisesRegex(ValueError, "Region 0,150-300,200"):
                check_screenshot.verify_png(
                    path, 300, 200, region=(0, 150, 300, 200))


class StructureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "frame.png"

    def test_non_png_still_rejected(self):
        self.path.write_bytes(b"not a png")
        with self.assertRaises(ValueError):
            check_screenshot.verify_png(self.path, 320, 200)

    def test_wrong_dimensions_still_rejected(self):
        write_png(self.path, 320, 200, dark_desktop(320, 200))
        with self.assertRaisesRegex(ValueError, "Expected 640x400"):
            check_screenshot.verify_png(self.path, 640, 400)

    def test_corrupt_chunk_still_rejected(self):
        write_png(self.path, 320, 200, dark_desktop(320, 200))
        blob = bytearray(self.path.read_bytes())
        blob[-20] ^= 0xFF
        self.path.write_bytes(bytes(blob))
        with self.assertRaises(ValueError):
            check_screenshot.verify_png(self.path, 320, 200)

    def test_interlaced_png_is_refused_rather_than_guessed(self):
        header = struct.pack(">IIBBBBB", 8, 8, 8, 6, 0, 0, 1)
        self.path.write_bytes(
            b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header)
            + png_chunk(b"IDAT", zlib.compress(b"\x00" + bytes(32) * 8))
            + png_chunk(b"IEND", b""))
        with self.assertRaisesRegex(ValueError, "Interlaced"):
            check_screenshot.read_png(self.path)

    def test_palette_png_is_refused_because_indices_are_not_colours(self):
        """Two palette entries for the same colour would read as two tones."""
        header = struct.pack(">IIBBBBB", 4, 4, 8, 3, 0, 0, 0)
        palette = bytes((0, 0, 0, 0, 0, 0))
        rows = b"".join(b"\x00" + bytes((0, 1, 0, 1)) for _ in range(4))
        self.path.write_bytes(
            b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header)
            + png_chunk(b"PLTE", palette)
            + png_chunk(b"IDAT", zlib.compress(rows))
            + png_chunk(b"IEND", b""))
        with self.assertRaisesRegex(ValueError, "Unsupported PNG encoding"):
            check_screenshot.read_png(self.path)

    def test_region_outside_the_frame_is_refused(self):
        write_png(self.path, 320, 200, dark_desktop(320, 200))
        with self.assertRaisesRegex(ValueError, "outside"):
            check_screenshot.verify_png(self.path, 320, 200,
                                        region=(0, 100, 320, 260))

    def test_thresholds_are_call_site_overridable(self):
        write_png(self.path, 320, 200, dark_desktop(320, 200))
        check_screenshot.verify_png(self.path, 320, 200)
        with self.assertRaisesRegex(ValueError, "differ from the background"):
            check_screenshot.verify_png(self.path, 320, 200,
                                        min_non_background_percent=100.0)


if __name__ == "__main__":
    unittest.main()
