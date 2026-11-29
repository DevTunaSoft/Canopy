"""Manifest output paths must fail closed when the final component is a symlink.

Synthetic files in a temporary directory only. A green unit test is not proof
of a real Mint capture or a working desktop.
"""
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from canopy_features.mint import screenshot_capture_manifest as manifest


def _chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff))


def _png(width=8, height=8):
    """Build a valid nonuniform RGBA PNG accepted by mint_classic_qt_smoke."""
    rows = []
    for y in range(height):
        row = bytearray([0])  # filter type 0
        for x in range(width):
            row.extend((32 + x % 2 + y % 2, 40, 52, 255))
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", zlib.compress(b"".join(rows)))
            + _chunk(b"IEND", b""))


class ManifestOutputSymlinkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.capture = self.root / "capture.png"
        self.capture.write_bytes(_png())
        self.payload = manifest.build_manifest([self.capture])
        self.canonical = manifest.serialize(self.payload)

    def _make_link(self, link, target):
        try:
            os.symlink(target, link)
        except OSError as exc:
            self.skipTest("symlinks unavailable on this host: " + str(exc))

    def test_dangling_output_symlink_fails_closed(self):
        link = self.root / "dangling.json"
        target = self.root / "never-created.json"
        self._make_link(link, target)
        with self.assertRaises(OSError):
            manifest.write_manifest(link, self.payload)
        self.assertTrue(os.path.islink(link))
        self.assertFalse(target.exists(), "write followed a dangling symlink")
        self.assertFalse(link.exists())

    def test_output_symlink_to_existing_file_fails_closed(self):
        target = self.root / "victim.txt"
        target.write_bytes(b"approved bytes must not change")
        link = self.root / "existing.json"
        self._make_link(link, target)
        with self.assertRaises(OSError):
            manifest.write_manifest(link, self.payload)
        self.assertTrue(os.path.islink(link))
        self.assertEqual(target.read_bytes(), b"approved bytes must not change")
        self.assertNotEqual(target.read_bytes(), self.canonical)

    def test_normal_output_path_still_writes_canonical_bytes(self):
        target = self.root / "normal.json"
        returned = manifest.write_manifest(target, self.payload)
        self.assertEqual(returned, target)
        self.assertFalse(os.path.islink(target))
        self.assertEqual(target.read_bytes(), self.canonical)


if __name__ == "__main__":
    unittest.main()
