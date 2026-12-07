"""Offline unit tests for the optional-effects budget policy.

Pure decision logic only: no Qt, compositor, Linux Mint guest or compiled
binary is run, and no plan here grants release approval.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_features.performance import effects_budget as budget


class EffectsBudgetTests(unittest.TestCase):
    def test_defaults_are_hard_low_resource(self):
        plan = budget.resolve()
        self.assertEqual(plan.profile, budget.DEFAULT_PROFILE)
        self.assertEqual(plan.budget, 0)
        self.assertTrue(all(value is False for _, value in plan.decisions))
        self.assertEqual(plan.enabled, ())
        self.assertFalse(plan.release_approved)
        self.assertFalse(plan.desktop_proven)

    def test_minimal_profile_ignores_a_requested_budget(self):
        toggles = {name: True for name in budget.known_effects()}
        plan = budget.resolve(toggles, profile="minimal", budget=budget.MAX_BUDGET)
        self.assertEqual(plan.budget, 0)
        self.assertEqual(plan.enabled, ())
        self.assertTrue(all(value is False for _, value in plan.decisions))

    def test_perpetual_effects_never_enable(self):
        toggles = {
            "infinite_animation": True,
            "live_wallpaper": True,
            "always_on_blur": True,
        }
        plan = budget.resolve(toggles, profile="high", budget=budget.MAX_BUDGET)
        for name in toggles:
            with self.subTest(effect=name):
                self.assertFalse(plan.is_enabled(name))
                self.assertEqual(plan.denial(name), budget.PERPETUAL_FORBIDDEN)
        self.assertNotIn("infinite_animation", plan.enabled)
        for rule in ("perpetual_animation_disabled", "always_on_blur_disabled",
                     "live_wallpaper_disabled"):
            self.assertIn(rule, plan.hard_rules)

    def test_finite_effects_respect_the_deterministic_ceiling(self):
        toggles = {
            "ui_transitions": True, "dock_hover_scale": True,
            "menu_fade": True, "window_shadow": True, "translucency": True,
        }
        plan = budget.resolve(toggles, profile="high")
        self.assertEqual(plan.budget, dict(budget.PROFILES)["high"])
        self.assertEqual(
            plan.enabled,
            ("ui_transitions", "dock_hover_scale", "menu_fade", "window_shadow"))
        self.assertEqual(plan.used_budget, 5)
        self.assertEqual(plan.remaining_budget, 0)
        self.assertEqual(plan.denial("translucency"), budget.OVER_BUDGET)
        self.assertLessEqual(plan.used_budget, plan.budget)

    def test_not_requested_effects_are_denied_with_a_reason(self):
        plan = budget.resolve(profile="high", budget=budget.MAX_BUDGET)
        self.assertEqual(plan.enabled, ())
        self.assertEqual(plan.denial("ui_transitions"), budget.NOT_REQUESTED)
        self.assertEqual(len(plan.decisions), len(budget.EFFECTS))

    def test_lower_budget_override_and_profile_ceiling(self):
        plan = budget.resolve({"translucency": True}, profile="high", budget=1)
        self.assertEqual(plan.budget, 1)
        self.assertEqual(plan.enabled, ())
        self.assertEqual(plan.denial("translucency"), budget.OVER_BUDGET)
        clamped = budget.resolve({}, profile="balanced", budget=budget.MAX_BUDGET)
        self.assertEqual(clamped.budget, dict(budget.PROFILES)["balanced"])

    def test_plan_is_frozen_deterministic_and_input_is_not_mutated(self):
        toggles = {name: True for name in budget.known_effects()}
        first = budget.resolve(toggles, profile="high")
        self.assertEqual(first, budget.resolve(toggles, profile="high"))
        self.assertTrue(toggles["infinite_animation"])
        with self.assertRaises(FrozenInstanceError):
            first.budget = 9
        with self.assertRaises(FrozenInstanceError):
            first.enabled = ("ui_transitions",)


class EffectsRefusalTests(unittest.TestCase):
    def test_invalid_effect_toggles_are_refused(self):
        too_many = {name: True for name in budget.known_effects()}
        too_many["extra_effect"] = True
        for toggles in (
            [("ui_transitions", True)],
            {"not_an_effect": True},
            {"ui_transitions": 1},
            {"ui_transitions": "yes"},
            {"ui_transitions": None},
            {"ui_transitions": 1.0},
            too_many,
        ):
            with self.subTest(toggles=toggles):
                with self.assertRaises(budget.PolicyError):
                    budget.resolve(toggles)

    def test_invalid_profile_and_budget_are_refused(self):
        for profile in ("ultra", "", None, 5):
            with self.subTest(profile=profile):
                with self.assertRaises(budget.PolicyError):
                    budget.resolve({}, profile=profile)
        for value in (-1, budget.MAX_BUDGET + 1, True, 1.5, "3"):
            with self.subTest(budget=value):
                with self.assertRaises(budget.PolicyError):
                    budget.resolve({}, profile="high", budget=value)

    def test_unknown_effect_lookup_is_refused(self):
        plan = budget.resolve(profile="high")
        with self.assertRaisesRegex(budget.PolicyError, "unknown effect"):
            plan.is_enabled("not_an_effect")
        with self.assertRaisesRegex(budget.PolicyError, "unknown effect"):
            plan.denial("not_an_effect")

    def test_declared_effects_cannot_exceed_the_hard_budget(self):
        with self.assertRaises(budget.PolicyError):
            budget.Effect("huge", budget.MAX_BUDGET + 1, False, "")
        with self.assertRaises(budget.PolicyError):
            budget.Effect("", 1, False, "")

    def test_module_has_no_polling_or_service_primitives(self):
        import ast
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] /
                  "canopy_features/performance/effects_budget.py").read_text()
        docstring = ast.get_docstring(ast.parse(source)) or ""
        code = source.replace(docstring, "")
        for token in ("PyQt", "PySide", "QtCore", "subprocess", "threading",
                      "asyncio", "socket", "while True", "time.sleep",
                      "import os", "random"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
