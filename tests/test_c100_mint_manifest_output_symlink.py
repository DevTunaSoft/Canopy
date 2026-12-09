"""Manifest output paths must fail closed when the final component is a symlink.

Synthetic files in a temporary directory only. A green unit test is not proof
of a real Mint capture or a working desktop.
"""
import os
from pathlib import Path
import tempfile
import unittest

from canopy_features.mint import screenshot_capture_manifest as manifest
from tests.fixture_files_support import png_bytes as _png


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
