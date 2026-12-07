"""Canopy Classic visual identity regression guards (source, not aesthetic approval).

Real Qt screenshots + exact original PNG archive are still required for sign-off.
"""
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
NS = "{http://www.w3.org/2000/svg}"


def require_each(case, container, needles):
    """Assert every needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertIn(needle, container)


def forbid_each(case, container, needles):
    """Assert no needle appears in ``container`` (one subTest row each)."""
    for needle in needles:
        with case.subTest(needle=needle):
            case.assertNotIn(needle, container)


class RoundedDockAndColorTuxTests(unittest.TestCase):
    def test_approved_icons_are_not_mutated_or_replaced(self):
        dock = (CLASSIC / "DockTile.qml").read_text()
        cpp = (CLASSIC / "main.cpp").read_text()
        provider = (CLASSIC / "RoundedDockIconProvider.cpp").read_text()
        require_each(self, dock, (
            'image://canopy-dock/', 'source: tile.iconUrl',
            'sourceSize: Qt.size(192, 192)',
        ))
        self.assertIn('engine.addImageProvider(QStringLiteral("canopy-dock"), roundedIcons)', cpp)
        self.assertLess(cpp.index('verifyExactArtwork(requested, !landscapeMode, &error)'),
                        cpp.index('new RoundedDockIconProvider('))
        self.assertIn('QImageReader reader(sourcePath)', provider)
        forbid_each(self, provider, ('QFile::remove', 'QImage::save', 'QProcess'))

    def test_rounded_alpha_clip_and_zoom_out_are_implemented_once(self):
        src = (CLASSIC / "RoundedDockIconProvider.cpp").read_text()
        require_each(self, src, (
            'constexpr int kCanvasPixels = 192;', 'constexpr int kInsetPixels = 12;',
            'outline.addRoundedRect(face, kRoundedRadius, kRoundedRadius)',
            'painter.setClipPath(outline)', 'Qt::KeepAspectRatio',
            'painter.drawImage(placement, original)', 'm_images.insert(id, rendered)',
            'image.pixelColor(kInsetPixels + 1, kInsetPixels + 1).alpha() != 0',
            'allCornersClipped()',
        ))
        forbid_each(self, src, ('ShaderEffect', 'QTimer'))

    def test_launcher_uses_full_color_tux_without_discarding_reference_shape(self):
        svg = (CLASSIC / "assets/brand/penguin-launcher.svg").read_text()
        root = ET.fromstring(svg)
        paths = list(root.iter(NS + "path"))
        self.assertGreaterEqual(len(paths), 5)
        self.assertEqual(paths[0].get("fill-rule"), "evenodd")
        self.assertEqual(len(re.findall(r"\bM\s", paths[0].get("d", ""))), 4)
        require_each(self, svg, ("#182236", "#f7f9fd", "#ffca35", "#f4b523"))
        self.assertIn('source: "qrc:/Canopy/Classic/assets/brand/penguin-launcher.svg"',
                      (CLASSIC / "Main.qml").read_text())

    def test_qt_build_includes_provider_and_unchanged_artwork_lock(self):
        cmake = (CLASSIC / "CMakeLists.txt").read_text()
        require_each(self, cmake, (
            "RoundedDockIconProvider.cpp", "RoundedDockIconProvider.h",
            "assets/approved/manifest.json", "assets/brand/penguin-launcher.svg",
        ))


if __name__ == "__main__":
    unittest.main()
