"""Cwd-independent resolution of the approved Classic wallpaper.

Source-contract test only: it proves the host resolves the approved alpine
master from the executable's own directory (with the old relative path kept as
the last resort) and that the artwork bytes and the screen-fixed drawing
geometry are untouched. It does not launch Qt, decode an image or claim visual
approval; the runtime behaviour is exercised by running the built binary from
two different working directories.
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP, MAIN_QML, WALLPAPER_QML, WALLPAPER_NAME = (
    ROOT / "prototype" / "classic" / "main.cpp",
    ROOT / "prototype" / "classic" / "Main.qml",
    ROOT / "prototype" / "classic" / "Wallpaper.qml",
    "Canopy_Classic_Master_Wallpaper_1920x1080.png",
)
APPROVED_SHA256 = "8c6cab50a0977fc129c0d2a20523d9361646f36da66f2f3f2b2436a0d9001381"
APPROVED_BYTES, RELATIVE_FALLBACK, RELATIVE_FALLBACK_DIR = (
    3_107_170,
    "file:prototype/classic/assets/approved/wallpaper/" + WALLPAPER_NAME,
    "file:prototype/classic/assets/approved/wallpaper/",
)


def resolver_block() -> str:
    """Return the host resolution block, bounded by the unchanged context setup."""
    source = MAIN_CPP.read_text(encoding="utf-8")
    start = source.index("// The default wallpaper must resolve independently")
    end = source.index(
        'engine.rootContext()->setContextProperty(QStringLiteral("canopyApprovedMode")',
        start,
    )
    return source[start:end]


class WallpaperPathResolutionTests(unittest.TestCase):
    def test_host_registers_resolved_master_url(self):
        source = MAIN_CPP.read_text(encoding="utf-8")
        self.assertIn('"canopyApprovedMasterWallpaperUrl"', source)
        registration, qml_load = (
            source.index('"canopyApprovedMasterWallpaperUrl"'),
            source.index('engine.load(QUrl(QStringLiteral("qrc:/Canopy/Classic/Main.qml")))'),
        )
        self.assertLess(registration, qml_load,
                        "the resolved URL must exist before QML loads")

    def test_resolution_order_is_qrc_then_verified_dir_then_executable(self):
        block = resolver_block()
        qrc, verified_dir, executable, relative = (
            block.index(":/Canopy/Classic/assets/approved/wallpaper/"),
            block.index("!approvedRoot.isEmpty()"),
            block.index("QCoreApplication::applicationDirPath()"),
            block.rindex(RELATIVE_FALLBACK_DIR),
        )
        self.assertLess(qrc, verified_dir,
                        "the co-located qrc copy must be tried first")
        self.assertLess(verified_dir, executable,
                        "the verified --approved-art-dir must precede exe-derived paths")
        self.assertLess(executable, relative,
                        "the historical relative path must stay the last resort")

    def test_each_resolution_step_is_existence_checked(self):
        block = resolver_block()
        self.assertIn("QFile::exists(qrcApprovedWallpaper)", block)
        self.assertIn("QFileInfo::exists(approvedCandidate)", block)
        self.assertIn("QFileInfo::exists(candidate)", block)
        # The exe-derived loop must stop at the first existing candidate so the
        # order above is the order that actually wins.
        self.assertIn("break;", block)

    def test_executable_derived_roots_cover_in_tree_build(self):
        block = resolver_block()
        self.assertIn('"/../prototype/classic/assets/approved/wallpaper/"', block)
        self.assertIn('"/../../prototype/classic/assets/approved/wallpaper/"', block)
        self.assertIn('"/../../../prototype/classic/assets/approved/wallpaper/"', block)

    def test_no_network_or_per_user_cache_location(self):
        block = resolver_block()
        for forbidden in ("http://", "https://", "QStandardPaths",
                          "AppData", "XDG_", "~/"):
            self.assertNotIn(forbidden, block)

    def test_main_qml_prefers_host_resolved_url(self):
        qml = MAIN_QML.read_text(encoding="utf-8")
        body = qml.index("readonly property string approvedMasterWallpaperUrl")
        prefers, legacy, relative = (
            qml.index("canopyApprovedMasterWallpaperUrl", body),
            qml.index("const waveUrl = canopyApprovedWallpaperUrl.toString()", body),
            qml.index(RELATIVE_FALLBACK, body),
        )
        self.assertLess(prefers, legacy)
        self.assertLess(legacy, relative,
                        "the repo-root-relative path must remain the final fallback")

    def test_qrc_svg_fallback_is_still_wired(self):
        wallpaper = WALLPAPER_QML.read_text(encoding="utf-8")
        self.assertIn("canopyApprovedMode ? canopyApprovedWallpaperUrl", wallpaper)
        self.assertIn('"qrc:/Canopy/Classic/assets/wallpapers/blue-current.svg"', wallpaper)
        self.assertIn("Image.PreserveAspectCrop", wallpaper)

    def test_screen_fixed_artwork_geometry_unchanged(self):
        wallpaper = WALLPAPER_QML.read_text(encoding="utf-8")
        for token in ("function artworkGeometry(", "readonly property bool screenFramed",
                      "x: wallpaper.artwork.x", "y: wallpaper.artwork.y",
                      "readonly property int artworkOriginX"):
            self.assertIn(token, wallpaper)

    def test_approved_artwork_bytes_unchanged(self):
        for relative in ("prototype/classic/assets/approved/wallpaper/",
                         "prototype/classic/assets/wallpapers/"):
            asset = ROOT / relative / WALLPAPER_NAME
            with self.subTest(path=relative):
                self.assertTrue(asset.is_file(), asset)
                self.assertFalse(asset.is_symlink(), asset)
                raw = asset.read_bytes()
                self.assertEqual(len(raw), APPROVED_BYTES)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), APPROVED_SHA256)


if __name__ == "__main__":
    unittest.main()
