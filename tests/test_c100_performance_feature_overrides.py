"""Offline tests for resource-profile feature-override precedence.

No Qt, config file, compositor or desktop session is exercised.
"""
from dataclasses import FrozenInstanceError
from pathlib import Path
import unittest

from canopy_features.performance.feature_overrides import (
    FEATURES,
    MAX_OVERRIDES,
    PROFILES,
    SCOPES,
    FeatureOverride,
    OverrideError,
    effective_features,
    resolve_feature,
    validate_overrides,
)

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features"
          / "performance" / "feature_overrides.py")


def overrides(*entries):
    return [FeatureOverride(*entry) for entry in entries]


class FeatureOverrideTests(unittest.TestCase):
    def test_profiles_features_and_scopes_are_bounded_and_unique(self):
        self.assertEqual(len(PROFILES), 6)
        self.assertEqual(PROFILES[-1], "auto")
        self.assertEqual(SCOPES, ("baseline", "profile", "user"))
        self.assertEqual(len(FEATURES), len(set(FEATURES)))

    def test_defaults_are_off_for_every_profile(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                values = dict(effective_features((), profile))
                self.assertEqual(values, {feature: False for feature in FEATURES})

    def test_precedence_is_baseline_then_profile_then_user(self):
        entries = overrides(
            ("baseline", "blur_effects", False),
            ("profile", "blur_effects", False, "balanced"),
            ("user", "blur_effects", True),
        )
        self.assertTrue(resolve_feature(entries, "balanced", "blur_effects"))
        self.assertTrue(resolve_feature(entries, "powersaver", "blur_effects"))
        no_user = overrides(
            ("baseline", "blur_effects", True),
            ("profile", "blur_effects", False, "balanced"),
        )
        self.assertFalse(resolve_feature(no_user, "balanced", "blur_effects"))
        self.assertTrue(resolve_feature(no_user, "powersaver", "blur_effects"))

    def test_profile_override_applies_only_to_its_profile(self):
        entries = overrides(
            ("profile", "wallpaper_animation", True, "performance"))
        self.assertTrue(resolve_feature(entries, "performance", "wallpaper_animation"))
        self.assertFalse(resolve_feature(entries, "balanced", "wallpaper_animation"))
        self.assertFalse(resolve_feature(entries, "auto", "wallpaper_animation"))

    def test_auto_is_a_real_profile_with_its_own_layer(self):
        entries = overrides(
            ("baseline", "search_indexing", True),
            ("profile", "search_indexing", False, "auto"),
            ("user", "live_wallpaper", True),
        )
        self.assertFalse(resolve_feature(entries, "auto", "search_indexing"))
        self.assertTrue(resolve_feature(entries, "balanced", "search_indexing"))
        self.assertTrue(resolve_feature(entries, "auto", "live_wallpaper"))

    def test_conflicting_same_scope_override_is_refused(self):
        with self.assertRaisesRegex(OverrideError, "conflict"):
            validate_overrides(overrides(
                ("profile", "dock_animation", True, "balanced"),
                ("profile", "dock_animation", False, "balanced"),
            ))

    def test_identical_duplicate_override_is_idempotent(self):
        entries = overrides(
            ("user", "blur_effects", True),
            ("user", "blur_effects", True),
        )
        self.assertEqual(len(validate_overrides(entries)), 1)
        self.assertTrue(resolve_feature(entries, "maximum", "blur_effects"))

    def test_baseline_and_user_are_distinct_scopes(self):
        entries = overrides(
            ("baseline", "blur_effects", False),
            ("user", "blur_effects", True),
        )
        self.assertTrue(resolve_feature(entries, "balanced", "blur_effects"))

    def test_same_feature_in_different_profiles_is_not_a_conflict(self):
        entries = overrides(
            ("profile", "blur_effects", True, "powersaver"),
            ("profile", "blur_effects", False, "performance"),
        )
        self.assertTrue(resolve_feature(entries, "powersaver", "blur_effects"))
        self.assertFalse(resolve_feature(entries, "performance", "blur_effects"))

    def test_invalid_profile_values_are_refused(self):
        for profile in ("ultra", "", "Balanced", True, None, 1, [], {}):
            with self.subTest(profile=repr(profile)):
                with self.assertRaises(OverrideError):
                    resolve_feature((), profile, "blur_effects")
                with self.assertRaises(OverrideError):
                    effective_features((), profile)
                with self.assertRaises(OverrideError):
                    FeatureOverride("profile", "blur_effects", True, profile)

    def test_invalid_feature_scope_and_value_are_refused(self):
        for feature in ("gravity", "", True, None, 5):
            with self.subTest(feature=repr(feature)):
                with self.assertRaises(OverrideError):
                    resolve_feature((), "balanced", feature)
        bad_entries = (
            ("profile", "gravity", True, "balanced"),
            ("turbo", "blur_effects", True, "balanced"),
            ("baseline", "blur_effects", 1),
            ("baseline", "blur_effects", 0),
            ("baseline", "blur_effects", "yes"),
            ("baseline", "blur_effects", None),
            ("baseline", "blur_effects", True, "balanced"),
        )
        for entry in bad_entries:
            with self.subTest(entry=repr(entry)):
                with self.assertRaises(OverrideError):
                    FeatureOverride(*entry)

    def test_wrong_container_shapes_are_refused(self):
        for bad in ({"scope": "baseline"}, "overrides", 3,
                    [("baseline", "blur_effects", True)]):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(OverrideError):
                    validate_overrides(bad)
        with self.assertRaises(OverrideError):
            validate_overrides([FeatureOverride("baseline", "blur_effects", True)]
                               * (MAX_OVERRIDES + 1))

    def test_resolution_is_independent_of_declaration_order(self):
        entries = overrides(
            ("baseline", "blur_effects", False),
            ("profile", "blur_effects", True, "performance"),
            ("user", "dock_animation", True),
        )
        self.assertEqual(validate_overrides(entries),
                         validate_overrides(list(reversed(entries))))
        self.assertEqual(effective_features(entries, "performance"),
                         effective_features(list(reversed(entries)), "performance"))

    def test_effective_result_is_a_fresh_immutable_tuple(self):
        snapshot = effective_features((), "balanced")
        self.assertIsInstance(snapshot, tuple)
        self.assertEqual(len(snapshot), len(FEATURES))
        with self.assertRaises(TypeError):
            snapshot["blur_effects"] = True

    def test_override_is_immutable(self):
        override = FeatureOverride("baseline", "blur_effects", False)
        with self.assertRaises(FrozenInstanceError):
            override.value = True

    def test_source_has_no_io_clock_or_background_hooks(self):
        code = MODULE.read_text(encoding="utf-8")
        for token in ("import socket", "subprocess", "QTimer", "time.sleep",
                      "Thread(", "asyncio", "requests", "open(", "import os"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


class AutoProfileSelectionTests(unittest.TestCase):
    """Regression guards for authority §9's five profiles plus Auto Mode."""

    def test_authoritative_profile_set_is_five_plus_auto(self):
        from canopy_features.performance import feature_overrides as fo
        self.assertEqual(
            fo.USER_PROFILES,
            ("powersaver", "battery", "balanced", "performance", "maximum"))
        self.assertEqual(fo.AUTO_PROFILE, "auto")
        self.assertEqual(fo.PROFILES, fo.USER_PROFILES + (fo.AUTO_PROFILE,))
        self.assertEqual(len(fo.USER_PROFILES), 5)

    def test_auto_selection_maps_signals_to_concrete_profiles(self):
        from canopy_features.performance import feature_overrides as fo
        cases = (
            ({"on_battery": True, "battery_percent": 8}, "powersaver"),
            ({"on_battery": True, "battery_percent": 60}, "battery"),
            ({"performance_requested": True}, "performance"),
            ({}, "balanced"),
        )
        for signals, expected in cases:
            with self.subTest(signals=signals):
                chosen = fo.select_auto_profile(signals)
                self.assertEqual(chosen, expected)
                self.assertIn(chosen, fo.USER_PROFILES)
                self.assertNotEqual(chosen, fo.AUTO_PROFILE)

    def test_auto_selection_refuses_invalid_signals(self):
        from canopy_features.performance import feature_overrides as fo
        for bad in (
            {"thermal": "hot"},
            {"on_battery": 1},
            {"battery_percent": -1},
            {"battery_percent": 101},
            {"battery_percent": True},
            {"performance_requested": "yes"},
            {"on_battery": True, "battery_percent": 50,
             "performance_requested": False, "extra": 1},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(OverrideError):
                    fo.select_auto_profile(bad)
        with self.assertRaises(OverrideError):
            fo.select_auto_profile("battery")

    def test_auto_selection_wires_into_per_feature_overrides(self):
        from canopy_features.performance import feature_overrides as fo
        entries = overrides(
            ("profile", "blur_effects", True, "battery"),
            ("user", "dock_animation", True),
        )
        signals = {"on_battery": True, "battery_percent": 60}
        chosen = fo.select_auto_profile(signals)
        self.assertEqual(chosen, "battery")
        effective = dict(fo.effective_features_for(entries, fo.AUTO_PROFILE, signals))
        self.assertTrue(effective["blur_effects"])
        self.assertTrue(effective["dock_animation"])
        self.assertFalse(effective["live_wallpaper"])
        # The selected profile's layer is used, not Auto's own layer.
        wrong = dict(fo.effective_features(entries, fo.AUTO_PROFILE))
        self.assertFalse(wrong["blur_effects"])


if __name__ == "__main__":
    unittest.main()
