"""Five-icon dock pixel-lock comparisons against synthetic captures."""
import tempfile
import unittest
from pathlib import Path

from tests.five_dock_centering_support import (
    APPS,
    CENTERS,
    ComparisonError,
    FROZEN,
    FROZEN_JITTER_MAX,
    TARGET,
    compare_five,
    make_exact_rgba_png,
    make_rgba_png,
)


class FiveIconPixelLockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.centers = CENTERS["760x500"]["desktop"]
        cls.five = [pt for name, pt in zip(APPS, cls.centers) if name in TARGET]

    def pair(self, changed):
        with tempfile.TemporaryDirectory() as d:
            a = Path(d) / "a.png"
            b = Path(d) / "b.png"
            a.write_bytes(make_rgba_png(760, 500))
            b.write_bytes(make_rgba_png(760, 500, changed))
            return compare_five(a, b, "760x500")

    def exact_pair(self, after, before=None, size="760x500"):
        width, height = [int(n) for n in size.split("x")]
        with tempfile.TemporaryDirectory() as d:
            a = Path(d) / "a.png"
            b = Path(d) / "b.png"
            a.write_bytes(make_exact_rgba_png(width, height, before or {}))
            b.write_bytes(make_exact_rgba_png(width, height, after))
            return compare_five(a, b, size)

    def target_changes(self, centers=None):
        return {pt: (155, 35, 45, 255)
                for pt in (centers if centers is not None else self.five)}

    def frozen_noise(self, app, count, size="760x500"):
        cx, cy = CENTERS[size]["desktop"][APPS.index(app)]
        before, after = {}, {}
        for i in range(count):
            pt = (cx + 8 + 2 * i, cy + 4)
            before[pt] = (156, 175, 183, 255)
            after[pt] = (155, 175, 183, 255)
        return before, after

    def test_frozen_identity_mode_accepts_identical_v3_captures(self):
        with tempfile.TemporaryDirectory() as d:
            a = Path(d) / "default.png"
            b = Path(d) / "explicit.png"
            a.write_bytes(make_exact_rgba_png(760, 500, {}))
            b.write_bytes(make_exact_rgba_png(760, 500, {}))
            result = compare_five(a, b, "760x500", frozen_identity=True)
            self.assertTrue(result["frozen_identity_mode"])
            self.assertFalse(result["target_change_required"])
            self.assertIsNone(result["five_targets_genuinely_changed"])
            self.assertTrue(result["calendar_photos_music_pixel_perfect"])

    def test_frozen_identity_still_rejects_artwork_and_non_icon_changes(self):
        with tempfile.TemporaryDirectory() as d:
            a = Path(d) / "default.png"
            b = Path(d) / "explicit.png"
            a.write_bytes(make_exact_rgba_png(760, 500, {}))
            frozen = CENTERS["760x500"]["desktop"][APPS.index("Photos")]
            with self.subTest(case="frozen"):
                b.write_bytes(make_exact_rgba_png(
                    760, 500, {frozen: (155, 35, 45, 255)}))
                with self.assertRaisesRegex(ComparisonError, "frozen Photos"):
                    compare_five(a, b, "760x500", frozen_identity=True)
            with self.subTest(case="non-icon"):
                b.write_bytes(make_exact_rgba_png(
                    760, 500, {(20, 200): (155, 35, 45, 255)}))
                with self.assertRaisesRegex(ComparisonError, "unexpected non-icon"):
                    compare_five(a, b, "760x500", frozen_identity=True)

    def test_five_changes_and_clock_allowed(self):
        result = self.pair(self.five + [(750, 10)])
        self.assertTrue(result["calendar_photos_music_pixel_perfect"])
        self.assertTrue(result["five_targets_genuinely_changed"])
        self.assertEqual(result["clock_exception_pixels"], 1)
        self.assertEqual(result["non_icon_changes"], 0)

    def test_calendar_photos_music_change_rejected(self):
        for name in FROZEN:
            index = APPS.index(name)
            with self.subTest(name=name), self.assertRaisesRegex(
                    ComparisonError, "frozen"):
                self.pair(self.five + [self.centers[index]])

    def test_missing_target_or_unexpected_pixel_fails(self):
        for k in range(5):
            with self.subTest(k=k), self.assertRaisesRegex(
                    ComparisonError, "did not change"):
                self.pair(self.five[:k] + self.five[k + 1:])
        with self.assertRaisesRegex(ComparisonError, "unexpected non-icon"):
            self.pair(self.five + [(20, 200)])
        with self.assertRaisesRegex(ComparisonError, "unsupported"):
            compare_five(Path("missing"), Path("missing"), "640x480")

    def test_one_level_frozen_noise_within_bound_is_recorded_not_rejected(self):
        before, noise = self.frozen_noise("Photos", FROZEN_JITTER_MAX)
        after = self.target_changes()
        after.update(noise)
        result = self.exact_pair(after, before)
        self.assertEqual(result["frozen_one_level_compositing_jitter"]["Photos"],
                         FROZEN_JITTER_MAX)
        self.assertEqual(result["one_level_dock_plate_aa_pixels"],
                         FROZEN_JITTER_MAX)
        self.assertTrue(result["calendar_photos_music_pixel_perfect"])
        self.assertTrue(result["five_targets_genuinely_changed"])

    def test_ci_sized_one_level_frozen_noise_is_not_artwork_change(self):
        # Bounded compositing noise near the Photos and Calendar slot centers
        # of the authoritative 1200x750 Xvfb capture, with all five targets
        # genuinely changed. This is a negative control for the false
        # FIVE_DOCK_ICON_PIXEL_LOCK_FAIL that motivated the exception.
        size = "1200x750"
        centers = [pt for name, pt in zip(APPS, CENTERS[size]["desktop"])
                   if name in TARGET]
        after = self.target_changes(centers)
        before = {}
        for app, dx, dy, red in (("Photos", 20, 4, 156),
                                 ("Photos", 20, 9, 162),
                                 ("Calendar", 14, 4, 157)):
            cx, cy = CENTERS[size]["desktop"][APPS.index(app)]
            pt = (cx + dx, cy + dy)
            before[pt] = (red, 175, 183, 255)
            after[pt] = (red - 1, 175, 183, 255)
        result = self.exact_pair(after, before, size)
        self.assertEqual(result["frozen_one_level_compositing_jitter"],
                         {"Calendar": 1, "Photos": 2, "Music": 0})
        self.assertEqual(result["one_level_dock_plate_aa_pixels"], 3)
        self.assertTrue(result["calendar_photos_music_pixel_perfect"])
        self.assertTrue(result["five_targets_genuinely_changed"])

    def test_frozen_slot_larger_delta_alpha_and_excess_noise_still_fail(self):
        cx, cy = CENTERS["760x500"]["desktop"][APPS.index("Photos")]
        for label, rgba in (("two levels", (157, 35, 45, 255)),
                            ("alpha shift", (25, 35, 45, 254))):
            after = self.target_changes()
            after[(cx + 10, cy + 5)] = rgba
            with self.subTest(case=label), self.assertRaisesRegex(
                    ComparisonError, "frozen Photos"):
                self.exact_pair(after)
        before, noise = self.frozen_noise("Photos", FROZEN_JITTER_MAX + 1)
        after = self.target_changes()
        after.update(noise)
        with self.assertRaisesRegex(ComparisonError, "frozen Photos"):
            self.exact_pair(after, before)

    def test_noise_exception_does_not_excuse_missing_target_or_other_changes(self):
        before, noise = self.frozen_noise("Photos", 2)
        after = self.target_changes()
        del after[self.five[0]]
        after.update(noise)
        with self.assertRaisesRegex(ComparisonError, "did not change"):
            self.exact_pair(after, before)
        after = self.target_changes()
        after.update(noise)
        after[(20, 200)] = (155, 35, 45, 255)
        with self.assertRaisesRegex(ComparisonError, "unexpected non-icon"):
            self.exact_pair(after, before)


if __name__ == "__main__":
    unittest.main()
