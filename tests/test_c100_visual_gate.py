"""Tests for the measured visual gate (tools/qa/visual_gate.py).

Every fixture is a generated PNG written to a temporary directory.  No display,
network, VM, third-party package or repository write is used.
"""
from contextlib import redirect_stdout
import io
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from tools.qa import visual_gate
from tools.qa.visual_regression import decode_png, encode_png


def solid(width, height, colour, mode="RGB"):
    channels = 3 if mode == "RGB" else 4
    return bytes(colour) * (width * height)


def paint(width, height, changes, background=(0, 0, 0), mode="RGB"):
    """RGB/RGBA canvas with ``changes`` as (x, y, colour) points."""
    channels = 3 if mode == "RGB" else 4
    canvas = bytearray(solid(width, height, background, mode))
    for x, y, colour in changes:
        index = (y * width + x) * channels
        canvas[index:index + channels] = bytes(colour)
    return bytes(canvas)


def gradient(width, height):
    """A deterministic grayscale gradient whose values stay inside 0..179."""
    canvas = bytearray(width * height * 3)
    index = 0
    for y in range(height):
        for x in range(width):
            value = (x * 5 + y * 3) % 180
            canvas[index:index + 3] = bytes((value, value, value))
            index += 3
    return bytes(canvas)


def mutate_ihdr(data, *, byte_offset, value):
    """Rewrite one IHDR field and recompute the IHDR CRC."""
    raw = bytearray(data)
    raw[16 + byte_offset] = value
    ihdr = bytes(raw[12:29])  # type + 13-byte payload
    struct.pack_into(">I", raw, 29, zlib.crc32(ihdr) & 0xFFFFFFFF)
    return bytes(raw)


class VisualGateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._counter = 0

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return path

    def png(self, width, height, pixels, mode="RGB", name=None):
        self._counter += 1
        name = name or f"image-{self._counter}.png"
        return self.write(name, encode_png(width, height, mode, pixels))

    # ------------------------------------------------------------------
    # MATCH
    # ------------------------------------------------------------------

    def test_identical_images_match(self):
        pixels = solid(64, 36, (20, 40, 60))
        result = visual_gate.compare_files(
            self.png(64, 36, pixels, name="a.png"),
            self.png(64, 36, pixels, name="b.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertEqual(result["metrics"]["mean_delta"], 0.0)
        self.assertEqual(result["metrics"]["changed_cells"], 0)
        self.assertEqual(result["failed_thresholds"], [])

    def test_identical_rgba_images_match(self):
        pixels = solid(32, 18, (1, 2, 3, 4), mode="RGBA")
        result = visual_gate.compare_files(
            self.png(32, 18, pixels, mode="RGBA", name="a.png"),
            self.png(32, 18, pixels, mode="RGBA", name="b.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertEqual(result["metrics"]["whole_image_mean_delta"], 0.0)

    def test_sub_threshold_row_shift_matches(self):
        base = solid(64, 36, (100, 100, 100))
        shifted = bytearray(base)
        for y in range(1, 36, 2):  # half the rows move by one luminance unit
            start = y * 64 * 3
            shifted[start:start + 64 * 3] = bytes((101, 101, 101)) * 64
        result = visual_gate.compare_files(
            self.png(64, 36, base, name="before.png"),
            self.png(64, 36, bytes(shifted), name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertAlmostEqual(result["metrics"]["mean_delta"], 0.5)
        self.assertAlmostEqual(result["metrics"]["whole_image_mean_delta"], 0.5)
        self.assertLessEqual(
            result["metrics"]["mean_delta"], result["thresholds"]["max_mean_delta"]
        )

    def test_gradient_shift_under_mean_threshold_matches(self):
        before = gradient(64, 36)
        after = bytearray(before)
        for pixel in range(64 * 36):
            if pixel % 17:  # leave one pixel in seventeen untouched
                start = pixel * 3
                after[start] += 1
                after[start + 1] += 1
                after[start + 2] += 1
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, bytes(after), name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertAlmostEqual(result["metrics"]["mean_delta"], 2168 / 2304)
        self.assertLess(result["metrics"]["mean_delta"], 1.0)
        self.assertAlmostEqual(result["metrics"]["max_cell_delta"], 1.0)

    def test_gradient_shift_over_mean_threshold_differs(self):
        before = gradient(64, 36)
        after = bytearray(before)
        for index in range(0, len(after)):
            after[index] += 2
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, bytes(after), name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.DIFFERENT)
        self.assertAlmostEqual(result["metrics"]["mean_delta"], 2.0)
        self.assertEqual(result["primary_failure"], "max_mean_delta")

    # ------------------------------------------------------------------
    # DIFFERENT
    # ------------------------------------------------------------------

    def test_one_pixel_change_fails_hard_cell(self):
        before = solid(64, 36, (0, 0, 0))
        after = paint(64, 36, [(7, 9, (255, 255, 255))])
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, after, name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.DIFFERENT)
        self.assertEqual(result["primary_failure"], "hard_cell_delta")
        self.assertEqual(result["failed_thresholds"], ["hard_cell_delta"])
        self.assertAlmostEqual(result["metrics"]["max_cell_delta"], 255.0)
        self.assertAlmostEqual(result["metrics"]["mean_delta"], 255 / 2304)
        self.assertAlmostEqual(result["metrics"]["changed_ratio"], 1 / 2304)

    def test_one_pixel_change_stays_under_every_ratio_limit(self):
        before = solid(64, 36, (0, 0, 0))
        after = paint(64, 36, [(0, 0, (255, 255, 255))])
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, after, name="after.png"),
        )
        metrics = result["metrics"]
        self.assertLess(metrics["changed_ratio"], result["thresholds"]["max_changed_ratio"])
        self.assertLess(metrics["mean_delta"], result["thresholds"]["max_mean_delta"])
        # Only the single-cell hard rule can catch this defect.
        self.assertEqual(result["failed_thresholds"], ["hard_cell_delta"])

    def test_uniform_shift_over_mean_threshold_differs(self):
        before = solid(64, 36, (100, 100, 100))
        after = solid(64, 36, (102, 102, 102))
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, after, name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.DIFFERENT)
        self.assertEqual(result["primary_failure"], "max_mean_delta")
        self.assertEqual(result["failed_thresholds"], ["max_mean_delta"])
        self.assertAlmostEqual(result["metrics"]["mean_delta"], 2.0)
        self.assertEqual(result["metrics"]["changed_cells"], 0)

    def test_changed_ratio_over_limit_is_named(self):
        before = solid(64, 36, (0, 0, 0))
        changes = [(index, 0, (40, 40, 40)) for index in range(10)]
        after = paint(64, 36, changes)
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, after, name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.DIFFERENT)
        self.assertEqual(result["metrics"]["changed_cells"], 10)
        self.assertAlmostEqual(result["metrics"]["changed_ratio"], 10 / 2304)
        self.assertGreater(
            result["metrics"]["changed_ratio"], result["thresholds"]["max_changed_ratio"]
        )
        self.assertAlmostEqual(result["metrics"]["mean_delta"], 400 / 2304)

    def test_ratio_below_limit_still_fails_the_hard_cell(self):
        before = solid(64, 36, (0, 0, 0))
        changes = [(index, 0, (40, 40, 40)) for index in range(9)]
        after = paint(64, 36, changes)
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, after, name="after.png"),
        )
        self.assertEqual(result["metrics"]["changed_cells"], 9)
        self.assertLess(
            result["metrics"]["changed_ratio"], result["thresholds"]["max_changed_ratio"]
        )
        self.assertEqual(result["verdict"], visual_gate.DIFFERENT)
        self.assertEqual(result["primary_failure"], "hard_cell_delta")

    def test_one_by_one_different_differs(self):
        result = visual_gate.compare_files(
            self.png(1, 1, solid(1, 1, (0, 0, 0)), name="before.png"),
            self.png(1, 1, solid(1, 1, (255, 255, 255)), name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.DIFFERENT)
        self.assertAlmostEqual(result["metrics"]["max_cell_delta"], 255.0)

    def test_transparent_alpha_difference_differs(self):
        result = visual_gate.compare_files(
            self.png(8, 8, solid(8, 8, (10, 20, 30)), name="before.png"),
            self.png(8, 8, solid(8, 8, (10, 20, 30, 0), mode="RGBA"), mode="RGBA", name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.DIFFERENT)
        self.assertAlmostEqual(result["metrics"]["max_cell_delta"], 255.0)

    # ------------------------------------------------------------------
    # Verdict text
    # ------------------------------------------------------------------

    def test_failing_text_names_threshold_and_measured_value(self):
        before = solid(64, 36, (100, 100, 100))
        after = solid(64, 36, (102, 102, 102))
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, after, name="after.png"),
        )
        self.assertEqual(
            result["verdict_text"],
            "DIFFERENT: mean_delta 2.000000 > max_mean_delta 1.000000; "
            "changed_ratio 0.000000 (0/2304 cells over hard_cell_delta 32.000000) "
            "<= max_changed_ratio 0.004000; "
            "max_cell_delta 2.000000 <= hard_cell_delta 32.000000",
        )

    def test_ratio_failure_text_names_both_thresholds(self):
        before = solid(64, 36, (0, 0, 0))
        after = paint(64, 36, [(index, 0, (40, 40, 40)) for index in range(10)])
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, after, name="after.png"),
        )
        text = result["verdict_text"]
        self.assertIn("changed_ratio 0.004340", text)
        self.assertIn("max_changed_ratio 0.004000", text)
        self.assertIn("max_cell_delta 40.000000", text)
        self.assertIn("hard_cell_delta 32.000000", text)
        self.assertIn("10/2304 cells", text)

    def test_match_text_names_both_thresholds_and_values(self):
        pixels = solid(64, 36, (5, 6, 7))
        result = visual_gate.compare_files(
            self.png(64, 36, pixels, name="a.png"),
            self.png(64, 36, pixels, name="b.png"),
        )
        text = result["verdict_text"]
        self.assertTrue(text.startswith("MATCH: "))
        self.assertIn("mean_delta 0.000000 <= max_mean_delta 1.000000", text)
        self.assertIn("changed_ratio 0.000000", text)
        self.assertIn("max_changed_ratio 0.004000", text)
        self.assertIn("hard_cell_delta 32.000000", text)

    # ------------------------------------------------------------------
    # UNMEASURABLE
    # ------------------------------------------------------------------

    def test_absent_before_file_is_unmeasurable(self):
        result = visual_gate.compare_files(
            self.root / "missing-before.png",
            self.png(4, 4, solid(4, 4, (0, 0, 0))),
        )
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.FILE_ABSENT)
        self.assertIn("missing-before.png", result["detail"])
        self.assertIsNone(result["metrics"])

    def test_absent_after_file_is_unmeasurable(self):
        result = visual_gate.compare_files(
            self.png(4, 4, solid(4, 4, (0, 0, 0))),
            self.root / "missing-after.png",
        )
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.FILE_ABSENT)

    def test_non_png_is_unmeasurable(self):
        path = self.write("notes.png", b"this is not a PNG\n")
        result = visual_gate.compare_files(path, self.png(4, 4, solid(4, 4, (0, 0, 0))))
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.NOT_PNG)

    def test_truncated_file_is_unmeasurable(self):
        data = encode_png(16, 16, "RGB", solid(16, 16, (1, 2, 3)))
        path = self.write("truncated.png", data[:-12])
        result = visual_gate.compare_files(path, self.png(16, 16, solid(16, 16, (1, 2, 3))))
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.TRUNCATED)

    def test_different_sizes_are_unmeasurable(self):
        result = visual_gate.compare_files(
            self.png(8, 8, solid(8, 8, (0, 0, 0)), name="before.png"),
            self.png(8, 9, solid(8, 9, (0, 0, 0)), name="after.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.DIMENSIONS_DIFFER)
        self.assertIn("before is 8x8", result["detail"])
        self.assertIn("after is 8x9", result["detail"])

    def test_bad_crc_is_unmeasurable(self):
        data = bytearray(encode_png(8, 8, "RGB", solid(8, 8, (0, 0, 0))))
        index = bytes(data).index(b"IDAT") + 8
        data[index] ^= 0xFF  # payload byte with a now-stale CRC
        path = self.write("bad-crc.png", bytes(data))
        result = visual_gate.compare_files(path, self.png(8, 8, solid(8, 8, (0, 0, 0))))
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.INVALID_PNG)

    def test_interlaced_png_is_unmeasurable(self):
        data = mutate_ihdr(
            encode_png(8, 8, "RGB", solid(8, 8, (0, 0, 0))),
            byte_offset=12,
            value=1,
        )
        result = visual_gate.compare_files(
            self.write("interlaced.png", data),
            self.png(8, 8, solid(8, 8, (0, 0, 0))),
        )
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.UNSUPPORTED_PNG)
        self.assertIn("interlaced", result["detail"].lower())

    def test_palette_png_is_unmeasurable(self):
        data = mutate_ihdr(
            encode_png(8, 8, "RGB", solid(8, 8, (0, 0, 0))),
            byte_offset=9,  # colour type
            value=3,
        )
        result = visual_gate.compare_files(
            self.write("palette.png", data),
            self.png(8, 8, solid(8, 8, (0, 0, 0))),
        )
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.UNSUPPORTED_PNG)

    # ------------------------------------------------------------------
    # Bounds and dimensions
    # ------------------------------------------------------------------

    def test_one_by_one_identical_matches(self):
        result = visual_gate.compare_files(
            self.png(1, 1, solid(1, 1, (9, 9, 9)), name="a.png"),
            self.png(1, 1, solid(1, 1, (9, 9, 9)), name="b.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertEqual(result["metrics"]["total_cells"], 64 * 36)

    def test_maximum_size_matches(self):
        pixels = solid(4096, 4096, (0, 0, 0))
        result = visual_gate.compare_files(
            self.png(4096, 4096, pixels, name="max-a.png"),
            self.png(4096, 4096, pixels, name="max-b.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertEqual(result["before"]["width"], 4096)
        self.assertEqual(result["before"]["height"], 4096)

    def test_oversized_width_is_unmeasurable(self):
        result = visual_gate.compare_files(
            self.png(4097, 1, solid(4097, 1, (0, 0, 0))),
            self.png(1, 1, solid(1, 1, (0, 0, 0))),
        )
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.TOO_LARGE)
        self.assertIn("4096x4096", result["detail"])

    def test_oversized_height_is_unmeasurable(self):
        result = visual_gate.compare_files(
            self.png(1, 1, solid(1, 1, (0, 0, 0))),
            self.png(1, 4097, solid(1, 4097, (0, 0, 0))),
        )
        self.assertEqual(result["verdict"], visual_gate.UNMEASURABLE)
        self.assertEqual(result["reason"], visual_gate.TOO_LARGE)

    def test_grid_is_the_ledger_64_by_36(self):
        pixels = solid(64, 36, (12, 13, 14))
        result = visual_gate.compare_files(
            self.png(64, 36, pixels, name="a.png"),
            self.png(64, 36, pixels, name="b.png"),
        )
        self.assertEqual(result["metrics"]["grid"]["cols"], 64)
        self.assertEqual(result["metrics"]["grid"]["rows"], 36)
        self.assertEqual(result["metrics"]["total_cells"], 2304)
        self.assertEqual(len(result["cell_deltas"]["values"]), 2304)

    # ------------------------------------------------------------------
    # RGB / RGBA normalisation and whole-image mean
    # ------------------------------------------------------------------

    def test_rgb_and_opaque_rgba_match(self):
        result = visual_gate.compare_files(
            self.png(8, 8, solid(8, 8, (10, 20, 30)), name="rgb.png"),
            self.png(8, 8, solid(8, 8, (10, 20, 30, 255), mode="RGBA"), mode="RGBA", name="rgba.png"),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertAlmostEqual(result["metrics"]["whole_image_mean_delta"], 0.0)

    def test_whole_image_mean_is_reported_separately_from_cell_mean(self):
        before = solid(64, 36, (100, 100, 100))
        after = bytearray(before)
        for y in range(1, 36, 2):
            start = y * 64 * 3
            after[start:start + 64 * 3] = bytes((101, 101, 101)) * 64
        result = visual_gate.compare_files(
            self.png(64, 36, before, name="before.png"),
            self.png(64, 36, bytes(after), name="after.png"),
        )
        self.assertAlmostEqual(result["metrics"]["whole_image_mean_delta"], 0.5)
        self.assertAlmostEqual(result["metrics"]["mean_delta"], 0.5)

    # ------------------------------------------------------------------
    # Arguments, validation, CLI
    # ------------------------------------------------------------------

    def test_custom_mean_threshold_is_applied_and_named(self):
        result = visual_gate.compare_files(
            self.png(64, 36, solid(64, 36, (100, 100, 100)), name="before.png"),
            self.png(64, 36, solid(64, 36, (102, 102, 102)), name="after.png"),
            thresholds=visual_gate.Thresholds(max_mean_delta=3.0),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertIn("max_mean_delta 3.000000", result["verdict_text"])
        self.assertIn("mean_delta 2.000000", result["verdict_text"])

    def test_custom_hard_cell_threshold_is_applied_and_named(self):
        result = visual_gate.compare_files(
            self.png(64, 36, solid(64, 36, (0, 0, 0)), name="before.png"),
            self.png(
                64,
                36,
                paint(64, 36, [(0, 0, (255, 255, 255))]),
                name="after.png",
            ),
            thresholds=visual_gate.Thresholds(hard_cell_delta=300.0),
        )
        self.assertEqual(result["verdict"], visual_gate.MATCH)
        self.assertIn("hard_cell_delta 300.000000", result["verdict_text"])

    def test_negative_threshold_is_rejected(self):
        with self.assertRaises(ValueError):
            visual_gate.compare_files(
                self.png(4, 4, solid(4, 4, (0, 0, 0))),
                self.png(4, 4, solid(4, 4, (0, 0, 0))),
                thresholds=visual_gate.Thresholds(max_mean_delta=-1.0),
            )

    def test_zero_grid_rows_is_rejected(self):
        with self.assertRaises(ValueError):
            visual_gate.Thresholds(grid_rows=0).validate()

    def test_cli_exit_codes_and_output(self):
        before = self.png(64, 36, solid(64, 36, (0, 0, 0)), name="before.png")
        same = self.png(64, 36, solid(64, 36, (0, 0, 0)), name="same.png")
        different = self.png(64, 36, solid(64, 36, (2, 2, 2)), name="different.png")
        missing = self.root / "missing.png"

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(visual_gate.main([str(before), str(same)]), 0)
        self.assertTrue(buffer.getvalue().startswith("MATCH: "))

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(visual_gate.main([str(before), str(different)]), 1)
        self.assertTrue(buffer.getvalue().startswith("DIFFERENT: "))

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(visual_gate.main([str(before), str(missing)]), 2)
        self.assertTrue(buffer.getvalue().startswith("UNMEASURABLE: "))

    def test_cli_json_document_is_serialisable(self):
        import json

        before = self.png(64, 36, solid(64, 36, (0, 0, 0)), name="before.png")
        different = self.png(64, 36, solid(64, 36, (2, 2, 2)), name="different.png")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(
                visual_gate.main(["--json", str(before), str(different)]), 1
            )
        document = json.loads(buffer.getvalue())
        self.assertEqual(document["verdict"], "DIFFERENT")
        self.assertEqual(document["metrics"]["grid"]["cols"], 64)

    # ------------------------------------------------------------------
    # Reuse of the existing tree decoder
    # ------------------------------------------------------------------

    def test_reuses_the_repository_png_decoder(self):
        self.assertIs(visual_gate.decode_png, decode_png)

    def test_decodes_a_generated_png(self):
        image = decode_png(encode_png(3, 2, "RGBA", solid(3, 2, (1, 2, 3, 4), mode="RGBA")))
        self.assertEqual((image.width, image.height, image.mode), (3, 2, "RGBA"))


if __name__ == "__main__":
    unittest.main()
