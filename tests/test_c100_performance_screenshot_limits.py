"""Offline unit tests for the bounded PNG screenshot pre-flight.

Synthetic PNG bytes only. No real Qt build, Linux Mint guest, compositor or
compiled binary is exercised, and no image data is ever decoded.
"""
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from canopy_features.performance import screenshot_limits as limits_mod

SIGNATURE = limits_mod.PNG_SIGNATURE
ScreenshotLimitError = limits_mod.ScreenshotLimitError
ScreenshotLimits = limits_mod.ScreenshotLimits


def chunk(kind, payload):
    return (struct.pack(">I", len(payload)) + kind + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))


def make_png(width, height, *, idat=None):
    """Build a small 8-bit RGB PNG; only the header is ever inspected."""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    if idat is None:
        idat = b"\x00\x01\x02\x03"
    return (SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", idat)
            + chunk(b"IEND", b""))


class HeaderInspectionTests(unittest.TestCase):
    def test_pure_header_parse_returns_dimensions(self):
        data = make_png(1200, 750)
        info = limits_mod.inspect_header(data[:limits_mod.PNG_HEADER_BYTES],
                                         byte_size=len(data))
        self.assertEqual((info.width, info.height), (1200, 750))
        self.assertEqual(info.byte_size, len(data))

    def test_byte_size_defaults_to_the_buffer_length(self):
        buffer = make_png(64, 32)[:limits_mod.PNG_HEADER_BYTES]
        self.assertEqual(limits_mod.inspect_header(buffer).byte_size,
                         limits_mod.PNG_HEADER_BYTES)

    def test_custom_limits_are_inclusive(self):
        header = make_png(200, 100)[:limits_mod.PNG_HEADER_BYTES]
        exact = ScreenshotLimits(max_width=200, max_height=100)
        self.assertEqual(limits_mod.inspect_header(header, limits=exact).width, 200)
        with self.assertRaisesRegex(ScreenshotLimitError, "width 200 exceeds"):
            limits_mod.inspect_header(header, limits=ScreenshotLimits(max_width=199))

    def test_garbage_image_data_does_not_matter(self):
        data = make_png(60, 40, idat=b"\x00\xff\x01\x02")
        info = limits_mod.inspect_header(data[:limits_mod.PNG_HEADER_BYTES])
        self.assertEqual((info.width, info.height), (60, 40))

    def test_info_is_frozen(self):
        info = limits_mod.ScreenshotInfo(1, 1, 33)
        with self.assertRaises(Exception):
            info.width = 2


class ScreenshotLimitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_valid_screenshot_passes_and_returns_info(self):
        data = make_png(1200, 750)
        info = limits_mod.check_limits(self.write("valid.png", data))
        self.assertEqual((info.width, info.height), (1200, 750))
        self.assertEqual(info.byte_size, len(data))

    def test_oversized_file_is_rejected_on_stat_alone(self):
        path = self.write("big.png", make_png(40, 40))
        with self.assertRaisesRegex(ScreenshotLimitError, "exceeds 50 byte limit"):
            limits_mod.check_limits(path, ScreenshotLimits(max_bytes=50))

    def test_oversized_width_and_height_are_rejected(self):
        with self.assertRaisesRegex(ScreenshotLimitError, "width 5000 exceeds"):
            limits_mod.check_limits(self.write("wide.png", make_png(5000, 100)))
        with self.assertRaisesRegex(ScreenshotLimitError, "height 3000 exceeds"):
            limits_mod.check_limits(self.write("tall.png", make_png(100, 3000)))

    def test_guard_composes_with_a_caller_supplied_inspector(self):
        calls = []

        def inspector(path):
            calls.append(path)
            return "verified"

        path = self.write("compose.png", make_png(80, 40))
        result, info = limits_mod.guard(path, inspector)
        self.assertEqual(result, "verified")
        self.assertEqual((info.width, info.height), (80, 40))
        self.assertEqual(calls, [path])

    def test_guard_skips_the_inspector_on_rejected_input(self):
        calls = []

        def inspector(_path):
            calls.append(_path)
            raise AssertionError("inspector must not run for rejected input")

        path = self.write("reject.png", make_png(5000, 100))
        with self.assertRaises(ScreenshotLimitError):
            limits_mod.guard(path, inspector)
        self.assertEqual(calls, [])


class ScreenshotRefusalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def _write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_truncated_and_malformed_headers_are_refused(self):
        header = struct.pack(">IIBBBBB", 1200, 750, 8, 2, 0, 0, 0)
        cases = {
            "signature-only": SIGNATURE,
            "short-payload": (SIGNATURE + struct.pack(">I4s", 13, b"IHDR")
                              + b"\x00" * 5),
            "no-crc": SIGNATURE + struct.pack(">I4s", 13, b"IHDR") + header,
            "not-a-png": b"not a png file at all",
            "wrong-chunk": (SIGNATURE + struct.pack(">I4s", 13, b"tEXt")
                            + header + b"\x00" * 4),
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(ScreenshotLimitError):
                    limits_mod.check_limits(self._write(name + ".png", data))

    def test_zero_dimensions_are_refused(self):
        with self.assertRaisesRegex(ScreenshotLimitError, "dimensions"):
            limits_mod.inspect_header(make_png(0, 10)[:limits_mod.PNG_HEADER_BYTES])
        with self.assertRaisesRegex(ScreenshotLimitError, "dimensions"):
            limits_mod.inspect_header(make_png(10, 0)[:limits_mod.PNG_HEADER_BYTES])

    def test_relative_missing_symlink_and_non_regular_paths_are_refused(self):
        with self.assertRaisesRegex(ScreenshotLimitError, "absolute"):
            limits_mod.check_limits("relative.png")
        with self.assertRaises(ScreenshotLimitError):
            limits_mod.check_limits(self.dir / "missing.png")
        with self.assertRaises(ScreenshotLimitError):
            limits_mod.check_limits(self.dir)  # directory, not a regular file

        target = self._write("target.png", make_png(10, 10))
        link = self.dir / "link.png"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation not permitted on this host")
        with self.assertRaisesRegex(ScreenshotLimitError, "symlink"):
            limits_mod.check_limits(link)

    def test_invalid_limits_and_arguments_are_refused(self):
        path = self._write("ok.png", make_png(10, 10))
        with self.assertRaises(ScreenshotLimitError):
            limits_mod.check_limits(path, (100, 100, 100))
        with self.assertRaises(ScreenshotLimitError):
            limits_mod.check_limits(path, ScreenshotLimits(max_width=0))
        with self.assertRaises(ScreenshotLimitError):
            limits_mod.check_limits(42)
        with self.assertRaises(ScreenshotLimitError):
            limits_mod.inspect_header("not bytes")
        with self.assertRaises(ScreenshotLimitError):
            limits_mod.guard(path, "not callable")

    def test_module_reads_only_the_bounded_header(self):
        import ast
        source = (Path(__file__).resolve().parents[1] /
                  "canopy_features/performance/screenshot_limits.py").read_text()
        docstring = ast.get_docstring(ast.parse(source)) or ""
        code = source.replace(docstring, "")
        self.assertEqual(limits_mod.PNG_HEADER_BYTES, 33)
        for token in ("QTimer", "threading", "subprocess", "while True",
                      "requests", "read()"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
