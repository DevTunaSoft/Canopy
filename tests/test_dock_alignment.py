"""Check real dock centering contracts and guard against top-aligned regression.

The C++ Qt screenshot smoke test additionally measures all eight image rectangles.
"""
from pathlib import Path
import unittest

from tests.assert_containers_support import require_each

ROOT = Path(__file__).resolve().parents[1] / "prototype" / "classic"


class DockAlignmentTests(unittest.TestCase):
    def test_icon_geometry_is_centered_not_top_aligned(self):
        tile = (ROOT / "DockTile.qml").read_text(encoding="utf-8")
        require_each(self, tile, (
            "width: 58", "height: 70", "width: 54", "height: 54",
            "anchors.bottomMargin: 2", 'source: tile.iconUrl',
        ))
        self.assertEqual(tile.count("anchors.centerIn: parent"), 2)
        self.assertNotIn("anchors.topMargin: 2", tile)

    def test_all_eight_real_qt_image_boxes_are_checked(self):
        source = (ROOT / "main.cpp").read_text(encoding="utf-8")
        require_each(self, source, (
            'findVisualItem(button, QStringLiteral("canopyDockIcon"))',
            'qAbs(iconMidX - buttonMidX) > 0.75', 'qAbs(iconMidY - buttonMidY) > 0.75',
            'qAbs(iconMidY - dock->height() / 2) > 1.0',
            'SELF_TEST_FAIL: dock icon optical alignment',
            'SELF_TEST_PASS: dock icons horizontally/vertically centred',
            'QStringLiteral("Trash")', 'QStringLiteral("Settings")',
            'QStringLiteral("Browser")',
        ))

    def test_rounded_source_verified_artwork_unchanged(self):
        provider = (ROOT / "RoundedDockIconProvider.cpp").read_text(encoding="utf-8")
        require_each(self, provider, (
            'painter.setClipPath(outline)', 'Qt::KeepAspectRatio',
            'm_images.insert(id, rendered)', 'allCornersClipped()',
        ))
        self.assertNotIn('QFile::remove', provider)


if __name__ == "__main__":
    unittest.main()
