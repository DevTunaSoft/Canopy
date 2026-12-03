"""Offline unit tests for screen-independent keyboard action intents.

No QML view, key event, window or global hook is exercised; the catalog is
pure frozen data.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_features.accessibility import keyboard_action_map as keys


def intent(action_id="files.open", label="Open Files", shortcut=None,
           available=True):
    return keys.KeyboardActionIntent(action_id, label, shortcut, available)


class ShortcutNormalizationTests(unittest.TestCase):
    def test_modifier_order_and_letter_case_are_canonical(self):
        self.assertEqual(keys.normalize_shortcut("shift+ctrl+f"), "Ctrl+Shift+F")
        self.assertEqual(keys.normalize_shortcut(" CTRL + space "), "Ctrl+Space")
        self.assertEqual(keys.normalize_shortcut("escape"), "Escape")
        self.assertEqual(keys.normalize_shortcut("alt+F4"), "Alt+F4")

    def test_repeated_or_unknown_modifier_is_refused(self):
        for sequence in ("Ctrl+Ctrl+F", "Hyper+F", "Ctrl+", "", "Ctrl+Alt+Shift+Meta+F"):
            with self.assertRaises(keys.KeyboardActionError):
                keys.normalize_shortcut(sequence)

    def test_modifier_without_a_key_is_refused(self):
        with self.assertRaises(keys.KeyboardActionError):
            keys.normalize_shortcut("Ctrl+Shift")

    def test_non_string_shortcut_is_refused(self):
        with self.assertRaises(keys.KeyboardActionError):
            keys.normalize_shortcut(None)


class CatalogTests(unittest.TestCase):
    def test_default_catalog_is_bounded_and_marked_correctly(self):
        catalog = keys.KeyboardActionMap()
        self.assertEqual(len(catalog), len(keys.DEFAULT_ACTIONS))
        self.assertTrue(keys.is_accessible(catalog, "files.open"))
        self.assertFalse(keys.is_accessible(catalog, "files.location"))
        self.assertIsNone(keys.intent_for(catalog, "missing.action"))

    def test_shortcut_resolution_ignores_unavailable_intents(self):
        catalog = keys.KeyboardActionMap()
        resolved = keys.resolve_shortcut(catalog, "ctrl+shift+f")
        self.assertEqual(resolved.action_id, "files.open")
        unavailable = keys.KeyboardActionMap((
            keys.KeyboardActionIntent("files.open", "Open Files", "Ctrl+F",
                                      available=False),
        ))
        self.assertIsNone(keys.resolve_shortcut(unavailable, "Ctrl+F"))

    def test_accessible_shortcuts_carry_available_intents_only(self):
        catalog = keys.KeyboardActionMap((
            intent("files.open", shortcut="Ctrl+F"),
            intent("files.close", shortcut="Ctrl+W", available=False),
        ))
        self.assertEqual(keys.accessible_shortcuts(catalog),
                         (("Ctrl+F", "files.open"),))

    def test_duplicate_shortcut_is_refused(self):
        with self.assertRaises(keys.DuplicateShortcutError) as caught:
            keys.KeyboardActionMap((
                intent("files.open", shortcut="Ctrl+F"),
                intent("files.close", shortcut="ctrl+f"),
            ))
        self.assertEqual(caught.exception.shortcut, "Ctrl+F")
        self.assertEqual(caught.exception.first_id, "files.open")
        self.assertEqual(caught.exception.second_id, "files.close")

    def test_duplicate_action_id_is_refused(self):
        with self.assertRaises(keys.KeyboardActionError):
            keys.KeyboardActionMap((intent(), intent()))

    def test_non_intent_member_is_refused(self):
        with self.assertRaises(keys.KeyboardActionError):
            keys.KeyboardActionMap(("files.open",))

    def test_catalog_bound_is_enforced(self):
        with self.assertRaises(keys.KeyboardActionError):
            keys.KeyboardActionMap(
                tuple(intent("files.a%d" % index) for index in range(3)),
                max_actions=2)


class IntentValidationTests(unittest.TestCase):
    def test_intent_needs_an_accessible_name(self):
        for label in ("", "   ", None):
            with self.assertRaises(keys.InaccessibleActionError):
                intent(label=label)

    def test_intent_refuses_a_control_character_in_the_label(self):
        with self.assertRaises(keys.InaccessibleActionError):
            intent(label="Open\x07Files")

    def test_intent_refuses_an_unbounded_accessible_name(self):
        with self.assertRaises(keys.InaccessibleActionError):
            intent(label="x" * (keys.MAX_LABEL_BYTES + 1))

    def test_invalid_action_id_is_refused(self):
        for action_id in ("Files.Open", "1files", "", "a." + "b" * 40):
            with self.assertRaises(keys.KeyboardActionError):
                intent(action_id=action_id)


class AvailabilityTests(unittest.TestCase):
    def test_with_availability_rebuilds_without_mutating_the_original(self):
        original = keys.KeyboardActionMap((
            intent("files.open", shortcut="Ctrl+F"),
        ))
        updated = keys.with_availability(original, "files.open", False)
        self.assertTrue(keys.is_accessible(original, "files.open"))
        self.assertFalse(keys.is_accessible(updated, "files.open"))
        self.assertIsNone(keys.resolve_shortcut(updated, "Ctrl+F"))
        self.assertIsNot(original, updated)

    def test_with_availability_refuses_unknown_ids_and_non_bools(self):
        catalog = keys.KeyboardActionMap()
        with self.assertRaises(keys.KeyboardActionError):
            keys.with_availability(catalog, "missing.action", False)
        with self.assertRaises(keys.KeyboardActionError):
            keys.with_availability(catalog, "files.open", "no")

    def test_intent_and_catalog_are_frozen(self):
        frozen = intent()
        with self.assertRaises(FrozenInstanceError):
            frozen.label = "changed"
        catalog = keys.KeyboardActionMap((frozen,))
        with self.assertRaises(FrozenInstanceError):
            catalog.intents = ()


if __name__ == "__main__":
    unittest.main()
