"""Offline tests for the dependency-free visual regression gate.

All fixtures are tiny PNGs generated in memory with the gate's own writer; no
display, network, VM or third-party package is used.  Real acceptance captures
remain outside the repository and are referenced only by hash in
``tools/qa/visual_baselines/manifest.json``.
"""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from tools.qa import visual_regression as gate


def rgb_pixels(width, height, colour=(0, 0, 0)):
    return bytes((*colour,)) * (width * height)


def paint(width, height, points, background=(0, 0, 0)):
    """RGB buffer of ``background`` with the given (x, y, colour) points set."""
    buffer = bytearray(rgb_pixels(width, height, background))
    for x, y, colour in points:
        index = (y * width + x) * 3
        buffer[index:index + 3] = bytes(colour)
    return bytes(buffer)


def fill_rect(width, height, x0, y0, x1, y1, colour, background=(0, 0, 0)):
    buffer = bytearray(rgb_pixels(width, height, background))
    for y in range(y0, y1):
        for x in range(x0, x1):
            index = (y * width + x) * 3
            buffer[index:index + 3] = bytes(colour)
    return bytes(buffer)


def shift_right(width, height, pixels, distance=1, channels=3):
    """Translate the image right, filling the exposed column with black."""
    out = bytearray(width * height * channels)
    for y in range(height):
        for x in range(distance, width):
            source = (y * width + x - distance) * channels
            target = (y * width + x) * channels
            out[target:target + channels] = pixels[source:source + channels]
    return bytes(out)


def _encoded_png():
    """The canonical fixture PNG the decoder refusal rows corrupt."""
    return gate.encode_png(8, 8, "RGB", rgb_pixels(8, 8))


def _crc_mismatch_png():
    """A valid PNG with one IDAT payload byte flipped."""
    raw = bytearray(_encoded_png())
    raw[45] ^= 0xFF  # inside the IDAT payload
    return bytes(raw)


def mutate_ihdr(data, *, depth=None, colour_type=None, interlace=None):
    """Rewrite IHDR fields and its CRC, leaving the rest of the PNG intact."""
    raw = bytearray(data)
    width, height, current_depth, current_type, compression, filter_method, current_interlace = (
        struct.unpack_from(">IIBBBBB", raw, 16)
    )
    struct.pack_into(
        ">IIBBBBB",
        raw,
        16,
        width,
        height,
        current_depth if depth is None else depth,
        current_type if colour_type is None else colour_type,
        compression,
        filter_method,
        current_interlace if interlace is None else interlace,
    )
    struct.pack_into(">I", raw, 29, zlib.crc32(bytes(raw[12:29])) & 0xFFFFFFFF)
    return bytes(raw)


class Fixture(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.shots = self.root / "shots"
        self.baselines = self.root / "baselines"
        self.shots.mkdir()

    def tearDown(self):
        self._temporary.cleanup()

    def write(self, name, data, directory=None):
        path = (directory or self.shots) / name
        path.write_bytes(data)
        return path

    def record(self, filename="shot.png", state="state", grid_cols=8):
        return gate.record(
            self.shots, self.baselines, {state: filename}, grid_cols=grid_cols
        )

    def status_for(self, filename, pixels, width=64, height=64, grid_cols=8,
                   state="state"):
        self.write(filename, gate.encode_png(width, height, "RGB", pixels))
        self.record(filename=filename, state=state, grid_cols=grid_cols)
        self.write(filename, gate.encode_png(width, height, "RGB", pixels))
        return gate.verify(self.shots, self.baselines)


class DecoderTests(Fixture):
    # One row per former sibling method; the label is that method's name and the
    # row body is that method's own call with the differing bytes bound.
    REJECTED_PNG_ROWS = (
        # label, expected error class, call that must be refused
        ('test_decode_rejects_missing_signature', gate.PNGFormatError,
         lambda: gate.decode_png(b"not a png at all")),
        ('test_decode_rejects_truncated_file', gate.PNGFormatError,
         lambda: gate.decode_png(
             (lambda data: data[: len(data) // 2])(_encoded_png()))),
        ('test_decode_rejects_truncated_idat_without_iend', gate.PNGFormatError,
         lambda: gate.decode_png(_encoded_png()[:-12])),
        ('test_decode_rejects_crc_mismatch', gate.PNGFormatError,
         lambda: gate.decode_png(_crc_mismatch_png())),
        ('test_decode_rejects_sixteen_bit_depth_with_named_error',
         gate.UnsupportedPNGError,
         lambda: gate.decode_png(mutate_ihdr(_encoded_png(), depth=16))),
        ('test_decode_rejects_palette_image_with_named_error',
         gate.UnsupportedPNGError,
         lambda: gate.decode_png(mutate_ihdr(_encoded_png(), colour_type=3))),
        ('test_decode_rejects_interlaced_image_with_named_error',
         gate.UnsupportedPNGError,
         lambda: gate.decode_png(mutate_ihdr(_encoded_png(), interlace=1))),
    )

    def test_rejected_png_rows(self):
        for label, error, decode in self.REJECTED_PNG_ROWS:
            with self.subTest(label):
                with self.assertRaises(error):
                    decode()

    def test_writer_decoder_roundtrip_rgb(self):
        pixels = paint(4, 3, [(0, 0, (255, 0, 0)), (3, 2, (0, 128, 255))])
        image = gate.decode_png(gate.encode_png(4, 3, "RGB", pixels))
        self.assertEqual((image.width, image.height, image.mode), (4, 3, "RGB"))
        self.assertEqual(image.data, pixels)

    def test_writer_decoder_roundtrip_rgba_keeps_alpha(self):
        pixels = bytes((10, 20, 30, 40)) * (3 * 2)
        image = gate.decode_png(gate.encode_png(3, 2, "RGBA", pixels))
        self.assertEqual((image.mode, image.channels), ("RGBA", 4))
        self.assertEqual(image.data, pixels)

    def test_record_fails_closed_on_unsupported_capture(self):
        data = mutate_ihdr(gate.encode_png(8, 8, "RGB", rgb_pixels(8, 8)), depth=16)
        self.write("shot.png", data)
        with self.assertRaises(gate.UnsupportedPNGError):
            self.record()
        self.assertFalse((self.baselines / gate.MANIFEST_NAME).exists())

    def test_grid_rows_follow_aspect_ratio(self):
        self.assertEqual(gate.grid_rows_for(64, 1920, 1080), 36)
        self.assertEqual(gate.grid_rows_for(64, 100, 100), 64)


class RecordVerifyTests(Fixture):
    def test_record_then_verify_identical_and_hash_is_exact(self):
        self.write("shot.png", gate.encode_png(64, 64, "RGB", rgb_pixels(64, 64, (7, 9, 11))))
        summary = self.record()
        manifest = json.loads((self.baselines / gate.MANIFEST_NAME).read_text("utf-8"))
        digest = summary["sha256"]["state"]
        self.assertEqual(manifest["baselines"][0]["sha256"], digest)
        self.assertEqual(digest, gate.hashlib.sha256(self.shots.joinpath("shot.png").read_bytes()).hexdigest())
        results = gate.verify(self.shots, self.baselines)
        self.assertEqual([result.status for result in results], [gate.IDENTICAL])

    def test_record_writes_manifest_only_not_png_copies(self):
        self.write("shot.png", gate.encode_png(16, 16, "RGB", rgb_pixels(16, 16)))
        self.record()
        self.assertEqual(
            sorted(path.name for path in self.baselines.iterdir()), [gate.MANIFEST_NAME]
        )

    def test_one_pixel_shift_is_reported_with_worst_region(self):
        width = height = 64
        base = fill_rect(width, height, 24, 0, 40, 64, (255, 255, 255))
        shifted = shift_right(width, height, base, distance=1)
        self.write("shot.png", gate.encode_png(width, height, "RGB", base))
        self.record()
        self.write("shot.png", gate.encode_png(width, height, "RGB", shifted))
        result = gate.verify(self.shots, self.baselines)[0]
        self.assertEqual(result.status, gate.REGRESSED)
        self.assertEqual(result.worst_region, (24, 0, 8, 8))

    def test_single_pixel_change_stays_within_tolerance(self):
        width = height = 64
        base = rgb_pixels(width, height)
        noisy = paint(width, height, [(17, 23, (255, 255, 255))])
        self.write("shot.png", gate.encode_png(width, height, "RGB", base))
        self.record()
        self.write("shot.png", gate.encode_png(width, height, "RGB", noisy))
        result = gate.verify(self.shots, self.baselines)[0]
        self.assertEqual(result.status, gate.WITHIN_TOLERANCE)
        self.assertEqual(result.changed_cells, 0)

    def test_brightness_drift_beyond_tolerance_regresses(self):
        width = height = 64
        base = rgb_pixels(width, height, (100, 100, 100))
        drifted = rgb_pixels(width, height, (108, 108, 108))
        self.write("shot.png", gate.encode_png(width, height, "RGB", base))
        self.record()
        self.write("shot.png", gate.encode_png(width, height, "RGB", drifted))
        result = gate.verify(self.shots, self.baselines)[0]
        self.assertEqual(result.status, gate.REGRESSED)
        self.assertGreater(result.mean_delta, gate.MAX_MEAN_DELTA)

    def test_alpha_change_with_identical_rgb_regresses(self):
        width = height = 64
        opaque = bytes((255, 255, 255, 255)) * (width * height)
        translucent = bytearray(opaque)
        for y in range(0, 32):
            for x in range(0, 32):
                translucent[(y * width + x) * 4 + 3] = 128
        self.write("shot.png", gate.encode_png(width, height, "RGBA", opaque))
        self.record()
        self.write("shot.png", gate.encode_png(width, height, "RGBA", bytes(translucent)))
        result = gate.verify(self.shots, self.baselines)[0]
        self.assertEqual(result.status, gate.REGRESSED)
        self.assertGreater(result.max_delta, gate.HARD_CELL_DELTA)

    def test_dimension_change_regresses(self):
        self.write("shot.png", gate.encode_png(64, 64, "RGB", rgb_pixels(64, 64)))
        self.record()
        self.write("shot.png", gate.encode_png(64, 48, "RGB", rgb_pixels(64, 48)))
        result = gate.verify(self.shots, self.baselines)[0]
        self.assertEqual(result.status, gate.REGRESSED)
        self.assertIn("size changed", result.detail)

    def test_missing_capture_regresses(self):
        self.write("shot.png", gate.encode_png(8, 8, "RGB", rgb_pixels(8, 8)))
        self.record()
        self.shots.joinpath("shot.png").unlink()
        result = gate.verify(self.shots, self.baselines)[0]
        self.assertEqual(result.status, gate.REGRESSED)
        self.assertIn("missing capture", result.detail)

    def test_record_rejects_state_name_escaping_baselines(self):
        self.write("shot.png", gate.encode_png(8, 8, "RGB", rgb_pixels(8, 8)))
        with self.assertRaises(gate.PathEscapeError):
            gate.record(self.shots, self.baselines, {"../escape": "shot.png"})
        self.assertFalse(self.root.joinpath("escape.json").exists())
        self.assertFalse(self.baselines.exists())

    def test_record_rejects_filename_with_separator(self):
        with self.assertRaises(gate.PathEscapeError):
            gate.record(self.shots, self.baselines, {"state": "../shot.png"})

    def test_manifest_filename_escape_is_rejected(self):
        self.write("shot.png", gate.encode_png(8, 8, "RGB", rgb_pixels(8, 8)))
        self.record()
        path = self.baselines / gate.MANIFEST_NAME
        document = json.loads(path.read_text("utf-8"))
        document["baselines"][0]["filename"] = "../shot.png"
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(gate.PathEscapeError):
            gate.verify(self.shots, self.baselines)

    def test_manifest_schema_mismatch_fails_closed(self):
        self.baselines.mkdir()
        (self.baselines / gate.MANIFEST_NAME).write_text(
            json.dumps({"schema": "other/1", "baselines": []}), encoding="utf-8"
        )
        with self.assertRaises(gate.ManifestError):
            gate.verify(self.shots, self.baselines)


class CliTests(Fixture):
    def run_main(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = gate.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_cli_record_then_verify_succeeds(self):
        self.write("shot.png", gate.encode_png(32, 32, "RGB", rgb_pixels(32, 32)))
        code, _, _ = self.run_main([
            "record", "--shots", str(self.shots), "--baselines", str(self.baselines),
            "--state", "state=shot.png", "--grid-width", "8",
        ])
        self.assertEqual(code, 0)
        code, output, _ = self.run_main([
            "verify", "--shots", str(self.shots), "--baselines", str(self.baselines),
        ])
        self.assertEqual(code, 0)
        self.assertIn("PASS:", output)

    def test_cli_verify_exits_nonzero_and_prints_region(self):
        width = height = 64
        base = fill_rect(width, height, 24, 0, 40, 64, (255, 255, 255))
        self.write("shot.png", gate.encode_png(width, height, "RGB", base))
        self.run_main([
            "record", "--shots", str(self.shots), "--baselines", str(self.baselines),
            "--state", "state=shot.png", "--grid-width", "8",
        ])
        self.write("shot.png", gate.encode_png(width, height, "RGB", shift_right(width, height, base)))
        code, output, _ = self.run_main([
            "verify", "--shots", str(self.shots), "--baselines", str(self.baselines),
        ])
        self.assertEqual(code, 1)
        self.assertIn("REGRESSED", output)
        self.assertIn("worst x=24,y=0,width=8,height=8", output)

    def test_negative_threshold_is_rejected(self):
        with self.assertRaises(gate.VisualGateError):
            gate.Thresholds(cell_delta=-1.0).validate()

    def test_encode_rejects_wrong_buffer_length(self):
        with self.assertRaises(gate.VisualGateError):
            gate.encode_png(2, 2, "RGB", b"\x00" * 5)


if __name__ == "__main__":
    unittest.main()
