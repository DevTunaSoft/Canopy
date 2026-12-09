"""Offline tests for the frame measurement tool.

Every fixture is a tiny PNG generated in memory with the visual regression
gate's own writer, so no display, VM, network or third-party package is used.
The cases pin the two things a reviewer needs from a count: the rectangle it
was measured over, and the delta rule that produced it.
"""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 1.66 s, the median child
# 1.22 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

from tools.qa import frame_measure as fm
from tools.qa.visual_regression import encode_png


def rgb(width, height, colour=(0, 0, 0)):
    return bytes(colour) * (width * height)


def rgba(width, height, colour=(0, 0, 0, 255)):
    return bytes(colour) * (width * height)


def with_block(width, height, block, colour=(255, 255, 255), background=(0, 0, 0)):
    """RGB frame with a filled rectangle ``(x, y, w, h)`` in ``colour``."""
    buffer = bytearray(rgb(width, height, background))
    x, y, w, h = block
    for row in range(y, y + h):
        for column in range(x, x + w):
            index = (row * width + column) * 3
            buffer[index:index + 3] = bytes(colour)
    return bytes(buffer)


def with_ring(width, height, block, colour=(255, 255, 255), ring_colour=(5, 5, 5)):
    """Block in ``colour`` with a one-pixel ``ring_colour`` halo around it."""
    buffer = bytearray(rgb(width, height, (0, 0, 0)))
    x, y, w, h = block
    for row in range(y - 1, y + h + 1):
        for column in range(x - 1, x + w + 1):
            index = (row * width + column) * 3
            buffer[index:index + 3] = bytes(ring_colour)
    for row in range(y, y + h):
        for column in range(x, x + w):
            index = (row * width + column) * 3
            buffer[index:index + 3] = bytes(colour)
    return bytes(buffer)


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


def require_values(case, view, rows):
    """Assert ``view[key]`` equals each table value (one subTest row each)."""
    for key, value in rows:
        with case.subTest(key=key):
            case.assertEqual(view[key], value)


class FrameTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, name, width, height, pixels, mode="RGB"):
        path = self.root / name
        path.write_bytes(encode_png(width, height, mode, pixels))
        return path

    def write_bytes(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return path

    def report(self, before, after, **kwargs):
        return fm.measure(before, after, **kwargs)

    def refused(self, before, after, reason, **options):
        """Measure one pair and require the refusal named by ``reason``.

        A refusal is two facts -- the measurement raises, and the raised
        exception carries the reason this case is about -- so they are written
        once. Each test still builds its own pair and names its own reason.
        """
        with self.assertRaises(fm.MeasurementRefused) as caught:
            self.report(before, after, **options)
        self.assertEqual(caught.exception.reason, reason)


class IdenticalFrames(FrameTestCase):
    def test_identical_frames_report_zero_differences(self):
        pixels = with_block(40, 20, (5, 5, 4, 4))
        before = self.write("before.png", 40, 20, pixels)
        after = self.write("after.png", 40, 20, pixels)
        report = self.report(before, after, region=(0, 0, 40, 20))
        metrics = report["metrics"]
        require_values(self, metrics, (
            ("pixels_differing", 0),
            ("pixels_over_threshold", 0),
            ("mean_delta", 0.0),
            ("mean_delta_differing", 0.0),
            ("max_delta", 0),
            ("pixels_in_region", 800),
        ))

    def test_identical_frames_auto_region_is_null(self):
        pixels = rgb(12, 8, (10, 20, 30))
        before = self.write("before.png", 12, 8, pixels)
        after = self.write("after.png", 12, 8, pixels)
        report = self.report(before, after, auto_region=True)
        self.assertIsNone(report["region"])
        self.assertIsNone(report["auto"]["bounding_box"])
        require_values(self, report["auto"], (("pixels_differing_inside", 0), ("pixels_differing_outside", 0)))
        self.assertEqual(report["metrics"]["pixels_over_threshold"], 0)


class SinglePixel(FrameTestCase):
    def test_single_pixel_change_counts_one(self):
        before = self.write("before.png", 20, 20, rgb(20, 20, (20, 20, 20)))
        after_pixels = bytearray(rgb(20, 20, (20, 20, 20)))
        after_pixels[(7 * 20 + 3) * 3:(7 * 20 + 3) * 3 + 3] = bytes((80, 80, 80))
        after = self.write("after.png", 20, 20, bytes(after_pixels))
        metrics = self.report(before, after, region=(0, 0, 20, 20))["metrics"]
        require_values(self, metrics, (
            ("pixels_differing", 1),
            ("pixels_over_threshold", 1),
            ("max_delta", 60),
        ))
        self.assertEqual(metrics["mean_delta"], round(60 / 400, 4))

    def test_auto_region_of_single_pixel_is_one_by_one(self):
        before = self.write("before.png", 30, 30, rgb(30, 30, (40, 40, 40)))
        after_pixels = bytearray(rgb(30, 30, (40, 40, 40)))
        after_pixels[(11 * 30 + 19) * 3:(11 * 30 + 19) * 3 + 3] = bytes((0, 0, 0))
        after = self.write("after.png", 30, 30, bytes(after_pixels))
        report = self.report(before, after, auto_region=True)
        self.assertEqual(
            report["auto"]["bounding_box"],
            {"x": 19, "y": 11, "width": 1, "height": 1},
        )
        require_values(self, report["region"], (("width", 1), ("height", 1)))


class ThresholdRule(FrameTestCase):
    def test_change_below_threshold_differs_but_does_not_count(self):
        before = self.write("before.png", 10, 10, rgb(10, 10, (10, 10, 10)))
        after_pixels = bytearray(rgb(10, 10, (10, 10, 10)))
        after_pixels[0:3] = bytes((13, 13, 13))  # delta 3
        after = self.write("after.png", 10, 10, bytes(after_pixels))
        metrics = self.report(before, after, region=(0, 0, 10, 10))["metrics"]
        require_values(self, metrics, (("pixels_differing", 1), ("pixels_over_threshold", 0), ("max_delta", 3)))

    def test_threshold_is_strictly_greater(self):
        before = self.write("before.png", 4, 1, rgb(4, 1, (0, 0, 0)))
        after_pixels = bytearray(rgb(4, 1, (0, 0, 0)))
        after_pixels[0:3] = bytes((6, 6, 6))    # delta 6 == threshold
        after_pixels[3:6] = bytes((7, 7, 7))    # delta 7 > threshold
        after = self.write("after.png", 4, 1, bytes(after_pixels))
        metrics = self.report(before, after, region=(0, 0, 4, 1), threshold=6)["metrics"]
        require_values(self, metrics, (("pixels_differing", 2), ("pixels_over_threshold", 1)))

    def test_negative_threshold_is_refused(self):
        before = self.write("before.png", 4, 4, rgb(4, 4))
        after = self.write("after.png", 4, 4, rgb(4, 4))
        with self.assertRaises(fm.MeasurementRefused) as caught:
            self.report(before, after, region=(0, 0, 4, 4), threshold=-1)
        self.assertEqual(caught.exception.reason, fm.INVALID_THRESHOLD)


class AutoRegionBox(FrameTestCase):
    def test_auto_region_is_the_exact_known_block(self):
        before = self.write("before.png", 400, 400, rgb(400, 400, (0, 0, 0)))
        after = self.write(
            "after.png", 400, 400, with_block(400, 400, (100, 200, 40, 20))
        )
        report = self.report(before, after, auto_region=True)
        self.assertEqual(
            report["auto"]["bounding_box"],
            {"x": 100, "y": 200, "width": 40, "height": 20},
        )
        require_values(self, report["region"], (
            ("source", "auto_bounding_box"),
            ("x", 100),
            ("y", 200),
            ("width", 40),
            ("height", 20),
        ))
        require_values(self, report["metrics"], (("pixels_over_threshold", 800), ("pixels_differing", 800)))

    def test_auto_region_block_at_bottom_right_corner(self):
        before = self.write("before.png", 64, 48, rgb(64, 48))
        after = self.write("after.png", 64, 48, with_block(64, 48, (54, 38, 10, 10)))
        report = self.report(before, after, auto_region=True)
        self.assertEqual(
            report["auto"]["bounding_box"],
            {"x": 54, "y": 38, "width": 10, "height": 10},
        )

    def test_auto_region_halo_is_reported_outside_the_box(self):
        before = self.write("before.png", 60, 60, rgb(60, 60))
        after = self.write("after.png", 60, 60, with_ring(60, 60, (20, 20, 10, 10)))
        report = self.report(before, after, auto_region=True)
        self.assertEqual(
            report["auto"]["bounding_box"],
            {"x": 20, "y": 20, "width": 10, "height": 10},
        )
        # 100 pixels over threshold inside; the 44-pixel ring differs but not enough.
        require_values(self, report["auto"], (
            ("pixels_over_threshold_inside", 100),
            ("pixels_over_threshold_outside", 0),
            ("pixels_differing_inside", 100),
            ("pixels_differing_outside", 44),
        ))
        self.assertEqual(report["metrics"]["pixels_over_threshold"], 100)

    def test_auto_counts_partition_the_differing_pixels(self):
        before = self.write("before.png", 80, 80, rgb(80, 80))
        after = self.write("after.png", 80, 80, with_ring(80, 80, (30, 30, 8, 8)))
        auto = self.report(before, after, auto_region=True)["auto"]
        require_values(self, auto, (
            ("pixels_over_threshold_inside", 64),
            ("pixels_differing_inside", 64),
            ("pixels_differing_outside", 36),
        ))
        self.assertEqual(
            auto["pixels_differing_inside"] + auto["pixels_differing_outside"],
            auto["pixels_over_threshold_inside"] + 36,
        )
        self.assertGreater(auto["pixels_differing_outside"], 0)


class ExplicitRegion(FrameTestCase):
    def test_change_outside_supplied_region_counts_zero(self):
        before = self.write("before.png", 100, 100, rgb(100, 100))
        after = self.write("after.png", 100, 100, with_block(100, 100, (50, 50, 10, 10)))
        metrics = self.report(before, after, region=(0, 0, 40, 40))["metrics"]
        require_values(self, metrics, (("pixels_differing", 0), ("pixels_over_threshold", 0), ("max_delta", 0)))

    def test_change_inside_supplied_region_counts_exactly(self):
        before = self.write("before.png", 100, 100, rgb(100, 100))
        after = self.write("after.png", 100, 100, with_block(100, 100, (10, 10, 5, 5)))
        metrics = self.report(before, after, region=(10, 10, 5, 5))["metrics"]
        require_values(self, metrics, (("pixels_over_threshold", 25), ("pixels_in_region", 25)))

    def test_supplied_bounds_are_reported_as_measured(self):
        before = self.write("before.png", 50, 50, rgb(50, 50))
        after = self.write("after.png", 50, 50, rgb(50, 50))
        region = self.report(before, after, region=(7, 9, 11, 13))["region"]
        self.assertEqual(
            region,
            {"source": "explicit", "x": 7, "y": 9, "width": 11, "height": 13},
        )

    def test_region_beyond_frame_is_refused(self):
        before = self.write("before.png", 20, 20, rgb(20, 20))
        after = self.write("after.png", 20, 20, rgb(20, 20))
        self.refused(before, after, fm.REGION_OUT_OF_BOUNDS, region=(15, 15, 10, 10))

    def test_zero_width_region_is_refused(self):
        before = self.write("before.png", 20, 20, rgb(20, 20))
        after = self.write("after.png", 20, 20, rgb(20, 20))
        self.refused(before, after, fm.INVALID_REGION, region=(0, 0, 0, 5))

    def test_negative_origin_is_refused(self):
        before = self.write("before.png", 20, 20, rgb(20, 20))
        after = self.write("after.png", 20, 20, rgb(20, 20))
        self.refused(before, after, fm.INVALID_REGION, region=(-1, 0, 5, 5))

    def test_region_is_required(self):
        before = self.write("before.png", 8, 8, rgb(8, 8))
        after = self.write("after.png", 8, 8, rgb(8, 8))
        self.refused(before, after, fm.REGION_REQUIRED)

    def test_region_and_auto_region_conflict(self):
        before = self.write("before.png", 8, 8, rgb(8, 8))
        after = self.write("after.png", 8, 8, rgb(8, 8))
        self.refused(before, after, fm.REGION_CONFLICT,
                     region=(0, 0, 4, 4), auto_region=True)


class MeanMath(FrameTestCase):
    def test_mean_and_max_are_exact_on_known_deltas(self):
        before = self.write("before.png", 2, 2, rgb(2, 2))
        after_pixels = bytearray(rgb(2, 2))
        after_pixels[0:3] = bytes((9, 9, 9))    # delta 9
        after_pixels[3:6] = bytes((3, 3, 3))    # delta 3
        after = self.write("after.png", 2, 2, bytes(after_pixels))
        metrics = self.report(before, after, region=(0, 0, 2, 2))["metrics"]
        require_values(self, metrics, (
            ("pixels_in_region", 4),
            ("pixels_differing", 2),
            ("pixels_over_threshold", 1),
            ("max_delta", 9),
            ("mean_delta", 3.0),
            ("mean_delta_differing", 6.0),
        ))

    def test_max_channel_delta_not_sum(self):
        before = self.write("before.png", 1, 1, rgb(1, 1, (10, 10, 10)))
        after = self.write("after.png", 1, 1, rgb(1, 1, (40, 0, 10)))
        metrics = self.report(before, after, region=(0, 0, 1, 1))["metrics"]
        self.assertEqual(metrics["max_delta"], 30)


class SizeAndFormatRefusals(FrameTestCase):
    def test_differing_sizes_are_refused(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 11, rgb(10, 11))
        self.refused(before, after, fm.SIZE_MISMATCH, region=(0, 0, 5, 5))

    TRUNCATED_ROWS = (
        (
            'test_truncated_png_is_refused',
            10,
            10,
            'RGB',
            10,
            10,
            'before.png',
            10,
            10,
            10,
            10,
            'after.png',
            12,
            0,
            0,
            5,
            5,
        ),
        (
            'test_truncated_idat_is_refused',
            16,
            16,
            'RGB',
            16,
            16,
            'before.png',
            16,
            16,
            16,
            16,
            'after.png',
            40,
            0,
            0,
            5,
            5,
        ),
    )

    def test_truncated_rows(self):
        for label, *row in self.TRUNCATED_ROWS:
            with self.subTest(label):
                self.setUp()
                data = encode_png(row[0], row[1], row[2], rgb(row[3], row[4]))
                before = self.write(row[5], row[6], row[7], rgb(row[8], row[9]))
                after = self.write_bytes(row[10], data[:-row[11]])
                self.refused(before, after, fm.TRUNCATED, region=(row[12], row[13], row[14], row[15]))

    def test_non_png_is_refused(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write_bytes("after.png", b"GIF89a not a png, honestly")
        self.refused(before, after, fm.NOT_PNG, region=(0, 0, 5, 5))

    def test_missing_file_is_refused(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        self.refused(before, self.root / "absent.png", fm.MISSING_FILE,
                     region=(0, 0, 5, 5))

    OVERSIZE_ROWS = (
        (
            'test_oversize_width_is_refused',
            'before.png',
            4,
            4,
            4,
            4,
            'after.png',
            4097,
            1,
            4097,
            1,
            0,
            0,
            1,
            1,
        ),
        (
            'test_oversize_height_is_refused',
            'before.png',
            4,
            4,
            4,
            4,
            'after.png',
            1,
            4097,
            1,
            4097,
            0,
            0,
            1,
            1,
        ),
    )

    def test_oversize_rows(self):
        for label, *row in self.OVERSIZE_ROWS:
            with self.subTest(label):
                self.setUp()
                before = self.write(row[0], row[1], row[2], rgb(row[3], row[4]))
                after = self.write(row[5], row[6], row[7], rgb(row[8], row[9]))
                self.refused(before, after, fm.OVERSIZE, region=(row[10], row[11], row[12], row[13]))

    def test_max_dimension_itself_is_accepted(self):
        before = self.write("before.png", 4096, 1, rgb(4096, 1))
        after = self.write("after.png", 4096, 1, rgb(4096, 1))
        report = self.report(before, after, region=(0, 0, 4096, 1))
        self.assertEqual(report["frames"]["width"], 4096)

    def test_unsupported_png_variant_is_named(self):
        data = bytearray(encode_png(8, 8, "RGB", rgb(8, 8)))
        data[25] = 3  # colour type 3 (indexed), not decoded by the gate
        struct.pack_into(">I", data, 29, zlib.crc32(bytes(data[12:29])) & 0xFFFFFFFF)
        before = self.write("before.png", 8, 8, rgb(8, 8))
        after = self.write_bytes("after.png", bytes(data))
        self.refused(before, after, fm.UNSUPPORTED_PNG, region=(0, 0, 2, 2))


class ColourModes(FrameTestCase):
    RGB_ROWS = (
        (
            'test_rgb_and_rgba_compare_with_opaque_alpha',
            'before.png',
            4,
            4,
            4,
            4,
            200,
            100,
            50,
            'after.png',
            4,
            4,
            4,
            4,
            200,
            100,
            50,
            255,
            'RGBA',
            0,
            0,
            4,
            4,
            'metrics',
            'pixels_differing',
            0,
        ),
        (
            'test_rgb_frame_against_transparent_rgba_is_a_difference',
            'before.png',
            2,
            2,
            2,
            2,
            0,
            0,
            0,
            'after.png',
            2,
            2,
            2,
            2,
            0,
            0,
            0,
            0,
            'RGBA',
            0,
            0,
            2,
            2,
            'metrics',
            'max_delta',
            255,
        ),
    )

    def test_rgb_rows(self):
        for label, *row in self.RGB_ROWS:
            with self.subTest(label):
                self.setUp()
                before = self.write(row[0], row[1], row[2], rgb(row[3], row[4], (row[5], row[6], row[7])))
                after = self.write(row[8], row[9], row[10], rgba(row[11], row[12], (row[13], row[14], row[15], row[16])), mode=row[17])
                metrics = self.report(before, after, region=(row[18], row[19], row[20], row[21]))[row[22]]
                self.assertEqual(metrics[row[23]], row[24])

    def test_rgba_alpha_change_is_measured(self):
        before = self.write("before.png", 2, 2, rgba(2, 2, (0, 0, 0, 255)), mode="RGBA")
        after = self.write("after.png", 2, 2, rgba(2, 2, (0, 0, 0, 128)), mode="RGBA")
        metrics = self.report(before, after, region=(0, 0, 2, 2))["metrics"]
        require_values(self, metrics, (("max_delta", 127), ("pixels_differing", 4)))


class JsonSchema(FrameTestCase):
    def test_top_level_fields_are_exact(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, with_block(10, 10, (2, 2, 3, 3)))
        report = self.report(before, after, region=(2, 2, 3, 3))
        self.assertEqual(
            set(report),
            {"schema", "tool", "frames", "threshold", "mode", "region", "metrics", "auto"},
        )
        require_values(self, report, (("schema", "canopy.frame-measure.report/1"), ("mode", "region")))
        self.assertEqual(report["tool"], {"name": "frame-measure", "version": "1.0.0"})

    def test_frames_fields_are_exact(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, rgb(10, 10))
        frames = self.report(before, after, region=(0, 0, 10, 10))["frames"]
        self.assertEqual(set(frames), {"width", "height", "before", "after"})
        for side in ("before", "after"):
            self.assertEqual(
                set(frames[side]), {"path", "width", "height", "mode", "sha256"}
            )
            self.assertEqual(len(frames[side]["sha256"]), 64)

    def test_metrics_fields_are_exact(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, rgb(10, 10))
        metrics = self.report(before, after, region=(0, 0, 10, 10))["metrics"]
        self.assertEqual(
            set(metrics),
            {
                "pixels_in_region",
                "pixels_differing",
                "pixels_over_threshold",
                "mean_delta",
                "mean_delta_differing",
                "max_delta",
            },
        )

    def test_auto_fields_are_exact(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, with_block(10, 10, (4, 4, 2, 2)))
        auto = self.report(before, after, auto_region=True)["auto"]
        self.assertEqual(
            set(auto),
            {
                "bounding_box",
                "pixels_over_threshold_inside",
                "pixels_over_threshold_outside",
                "pixels_differing_inside",
                "pixels_differing_outside",
            },
        )
        self.assertEqual(set(auto["bounding_box"]), {"x", "y", "width", "height"})

    def test_auto_is_null_in_explicit_mode(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, rgb(10, 10))
        self.assertIsNone(self.report(before, after, region=(0, 0, 5, 5))["auto"])

    def test_sha256_matches_the_file_bytes(self):
        import hashlib

        before = self.write("before.png", 6, 6, rgb(6, 6))
        after = self.write("after.png", 6, 6, rgb(6, 6))
        report = self.report(before, after, region=(0, 0, 6, 6))
        self.assertEqual(
            report["frames"]["before"]["sha256"],
            hashlib.sha256(before.read_bytes()).hexdigest(),
        )


class CommandLine(FrameTestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = fm.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_json_mode_prints_one_parseable_object(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, with_block(10, 10, (1, 1, 2, 2)))
        code, out, _ = self.run_cli(str(before), str(after), "--region", "0,0,10,10", "--json")
        self.assertEqual(code, fm.EXIT_OK)
        parsed = json.loads(out)
        self.assertEqual(parsed["schema"], "canopy.frame-measure.report/1")
        self.assertEqual(parsed["metrics"]["pixels_over_threshold"], 4)

    def test_json_out_writes_the_embedded_record(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, rgb(10, 10))
        target = self.root / "record.json"
        code, _, _ = self.run_cli(
            str(before), str(after), "--region", "0,0,10,10", "--json-out", str(target)
        )
        self.assertEqual(code, fm.EXIT_OK)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["schema"], fm.SCHEMA)

    def test_text_mode_prints_version_and_one_line_per_number(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, with_block(10, 10, (2, 2, 4, 4)))
        code, out, _ = self.run_cli(str(before), str(after), "--region", "2,2,4,4")
        self.assertEqual(code, fm.EXIT_OK)
        lines = out.strip().splitlines()
        self.assertEqual(lines[0], "frame-measure 1.0.0")
        for key in (
            "frame_width: 10",
            "frame_height: 10",
            "threshold: 6",
            "region_x: 2",
            "region_y: 2",
            "region_width: 4",
            "region_height: 4",
            "pixels_in_region: 16",
            "pixels_differing: 16",
            "pixels_over_threshold: 16",
            "max_delta: 255",
        ):
            self.assertIn(key, lines)
        self.assertTrue(any(line.startswith("mean_delta: ") for line in lines))
        self.assertTrue(any(line.startswith("mean_delta_differing: ") for line in lines))

    def test_text_mode_auto_reports_the_box_and_halo(self):
        before = self.write("before.png", 200, 200, rgb(200, 200))
        after = self.write("after.png", 200, 200, with_ring(200, 200, (100, 100, 40, 20)))
        code, out, _ = self.run_cli(str(before), str(after), "--auto-region")
        self.assertEqual(code, fm.EXIT_OK)
        require_each(self, out, (
            "auto_bounding_box: x=100 y=100 width=40 height=20",
            "pixels_over_threshold_outside: 0",
        ))

    def test_refusal_exits_three_with_named_reason(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        code, _, err = self.run_cli(
            str(before), str(self.root / "nope.png"), "--region", "0,0,2,2"
        )
        self.assertEqual(code, fm.EXIT_REFUSED)
        self.assertIn("REFUSED missing_file", err)

    def test_usage_error_exits_two(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, rgb(10, 10))
        code, _, _ = self.run_cli(str(before), str(after))  # no region mode
        self.assertEqual(code, fm.EXIT_USAGE)

    def test_malformed_region_exits_two(self):
        before = self.write("before.png", 10, 10, rgb(10, 10))
        after = self.write("after.png", 10, 10, rgb(10, 10))
        code, _, _ = self.run_cli(str(before), str(after), "--region", "1,2,3")
        self.assertEqual(code, fm.EXIT_USAGE)

    def test_same_command_twice_returns_identical_output(self):
        before = self.write("before.png", 20, 20, rgb(20, 20))
        after = self.write("after.png", 20, 20, with_block(20, 20, (5, 5, 3, 3)))
        first = self.run_cli(str(before), str(after), "--auto-region", "--json")[1]
        second = self.run_cli(str(before), str(after), "--auto-region", "--json")[1]
        self.assertEqual(first, second)


class DirectInvocation(unittest.TestCase):
    def test_script_runs_as_a_file(self):
        repo = Path(__file__).resolve().parents[1]
        script = repo / "tools" / "qa" / "frame_measure.py"
        result = run_required(
            [sys.executable, str(script), "--help"],
            CHILD_TIMEOUT_SECONDS, label="frame_measure.py --help",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--auto-region", result.stdout)


if __name__ == "__main__":
    unittest.main()
