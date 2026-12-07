"""Contracts for strictly opt-in, non-destructive icon framing review.

These are source checks only. Actual Qt build/screenshot, SHA-pinned
private original-art replay, and owner visual review remain mandatory.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1] / "prototype" / "classic"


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


class SharedIconFramingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = (ROOT / "main.cpp").read_text(encoding="utf-8")
        cls.provider = (ROOT / "RoundedDockIconProvider.cpp").read_text(encoding="utf-8")
        cls.header = (ROOT / "RoundedDockIconProvider.h").read_text(encoding="utf-8")
        cls.tile = (ROOT / "DockTile.qml").read_text(encoding="utf-8")
        cls.launcher = (ROOT / "LauncherOverlay.qml").read_text(encoding="utf-8")

    def test_explicit_opt_in_rejects_missing_originals(self):
        require_each(self, self.cpp, (
            'args.contains(QStringLiteral("--icon-framing-review"))',
            "if (framingReviewMode && !approvedMode)", "ICON_FRAMING_REVIEW_FAIL",
            "verifyExactArtwork(requested, !landscapeMode, &error)",
            "false, &roundedError", "true, &reviewError",
        ))
        self.assertNotIn("framingReviewMode = true", self.cpp)

    def test_measured_centers_stay_within_original_source_bounds(self):
        start = self.provider.split("kLauncherOpticalCenters = {")[1].split("};")[0]
        terms = dict((name, (int(x), int(y))) for name, x, y in
                     re.findall(r'\{QStringLiteral\("([a-z]+)"\), QPointF\((\d+), (\d+)\)\}', start))
        self.assertEqual(terms, {
            "browser": (170, 170), "mail": (172, 162),
            "files": (174, 164), "calendar": (173, 165),
            "photos": (171, 166), "music": (172, 169),
            "terminal": (171, 170), "settings": (175, 165),
        })
        self.assertIn("constexpr int kOpticalSampleSize = 324", self.provider)
        self.assertTrue(all(x >= 162 and x + 162 <= 345 and
                            y >= 162 and y + 162 <= 333
                            for x, y in terms.values()))

    def test_fixed_outer_card_mask_unmodified_and_no_whole_card_shift(self):
        require_each(self, self.provider, (
            "outline.addRoundedRect(face, kRoundedRadius",
            "painter.setClipPath(outline)", "painter.fillPath(outline",
            "const QRectF originalSample(", "center.x() - kOpticalSampleSize / 2.0",
            "center.y() - kOpticalSampleSize / 2.0",
            "launcher optical sample input mismatch",
            "launcher sample exceeds original bounds",
            "painter.drawImage(face, original, originalSample)",
        ))
        forbid_each(self, self.provider, ("painter.translate(", "QFile::remove("))
        require_each(self, self.tile, ("anchors.centerIn: parent", "width: 54", "height: 54"))
        self.assertNotIn("anchors.verticalCenterOffset", self.tile)

    def test_default_renderer_unchanged_terminal_derivative_not_reframed(self):
        require_each(self, self.provider, (
            "if (framingReviewMode && !terminalDerivative)", "Qt::KeepAspectRatio",
            "painter.drawImage(placement, original)", "const bool terminalDerivative =",
            "bool framingReviewMode, QString *error",
        ))
        self.assertIn("bool framingReviewMode, QString *error", self.header)

    def test_dock_and_launcher_use_separate_providers_during_review(self):
        require_each(self, self.cpp, (
            'engine.addImageProvider(QStringLiteral("canopy-dock"), roundedIcons)',
            'engine.addImageProvider(QStringLiteral("canopy-launcher-review")',
            'false, &roundedError',
            "launcherButtonImagesAreCentered(applicationLauncher",
            "qAbs(imageMidX - item->width() / 2) > 0.75",
            "SELF_TEST_FAIL: launcher icon not centered",
            'QStringLiteral("canopyLauncherIcon")',
            "countReadyLauncherImages(applicationLauncher)",
        ))
        self.assertIn('"image://canopy-dock/" + iconName.toLowerCase()', self.tile)
        require_each(self, self.launcher, (
            '"image://canopy-launcher-review/"', '"image://canopy-dock/"',
            'objectName: "canopyLauncherAppButton"', 'objectName: "canopyLauncherIcon"',
            "readonly property bool imageReady: status === Image.Ready",
        ))
        self.assertIn('framingReviewMode: canopyIconFramingReview', (ROOT / "Main.qml").read_text())
        forbid_each(self, self.launcher, ("ShaderEffect", "Timer {"))

    def test_real_qt_mode_and_independent_image_readiness_gates_exist(self):
        require_each(self, self.cpp, (
            "SELF_TEST_PASS: launcher-only Qt frame review enabled; dock frozen",
            "SELF_TEST_FAIL: incomplete launcher image catalogue",
            "SELF_TEST_PASS: actual launcher image component count",
            "SELF_TEST_PASS: dock icons horizontally/vertically centred",
            "qAbs(iconMidX - buttonMidX) > 0.75", "qAbs(iconMidY - buttonMidY) > 0.75",
        ))


if __name__ == "__main__":
    unittest.main()
