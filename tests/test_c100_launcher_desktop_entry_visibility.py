"""Offline tests for the pure Desktop Entry visibility policy.

No file is read, no environment variable is consulted and no app is launched.
"""
from pathlib import Path
import unittest

from canopy_features.launcher import desktop_entry_visibility as visibility

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features" / "launcher"
          / "desktop_entry_visibility.py")


class DesktopEntryVisibilityTests(unittest.TestCase):
    def test_visible_by_default_for_known_unknown_and_absent_desktop(self):
        self.assertTrue(visibility.should_show({"Name": "Browser"}, "X-Cinnamon"))
        self.assertTrue(visibility.should_show({"Name": "Browser"}, ""))
        self.assertTrue(visibility.should_show({"Name": "Browser"}))
        self.assertTrue(visibility.should_show({"Name": "Browser"}, ("KDE",)))

    def test_hidden_wins_over_only_show_in(self):
        entry = {"Hidden": "true", "OnlyShowIn": "X-Cinnamon;"}
        self.assertFalse(visibility.should_show(entry, "X-Cinnamon"))

    def test_nodisplay_wins_over_only_show_in(self):
        entry = {"NoDisplay": "true", "OnlyShowIn": "GNOME;"}
        self.assertFalse(visibility.should_show(entry, "GNOME"))

    def test_false_booleans_do_not_hide(self):
        entry = {"Hidden": "false", "NoDisplay": "false"}
        self.assertTrue(visibility.should_show(entry, "GNOME"))

    def test_true_tokens_are_case_insensitive(self):
        for token in ("true", "True", "TRUE", "1", "yes", "on"):
            with self.subTest(token=token):
                self.assertFalse(
                    visibility.should_show({"Hidden": token}, "GNOME"))
                self.assertFalse(
                    visibility.should_show({"NoDisplay": token}, "GNOME"))

    def test_only_show_in_match_shows_and_mismatch_hides(self):
        entry = {"OnlyShowIn": "GNOME;X-Cinnamon;"}
        self.assertTrue(visibility.should_show(entry, "X-Cinnamon"))
        self.assertFalse(visibility.should_show(entry, "KDE"))

    def test_only_show_in_present_hides_an_unknown_desktop(self):
        entry = {"OnlyShowIn": "GNOME;"}
        self.assertFalse(visibility.should_show(entry))
        self.assertFalse(visibility.should_show(entry, ""))
        self.assertFalse(visibility.should_show(entry, "UNKNOWN-DESKTOP"))

    def test_empty_only_show_in_hides_everywhere(self):
        self.assertFalse(visibility.should_show({"OnlyShowIn": ""}, "GNOME"))

    def test_not_show_in_match_hides_and_mismatch_shows(self):
        entry = {"NotShowIn": "X-Cinnamon;"}
        self.assertFalse(visibility.should_show(entry, "X-Cinnamon"))
        self.assertTrue(visibility.should_show(entry, "GNOME"))
        self.assertTrue(visibility.should_show(entry))

    def test_only_show_in_beats_not_show_in_for_the_same_name(self):
        entry = {"OnlyShowIn": "GNOME;", "NotShowIn": "GNOME;"}
        self.assertTrue(visibility.should_show(entry, "GNOME"))

    def test_first_desktop_match_decides(self):
        entry = {"OnlyShowIn": "X-Cinnamon;", "NotShowIn": "GNOME;"}
        self.assertFalse(visibility.should_show(entry, "GNOME:X-Cinnamon"))
        self.assertTrue(visibility.should_show(entry, "X-Cinnamon:GNOME"))

    def test_desktop_names_are_case_sensitive(self):
        entry = {"OnlyShowIn": "GNOME;"}
        self.assertTrue(visibility.should_show(entry, "GNOME"))
        self.assertFalse(visibility.should_show(entry, "gnome"))

    def test_entry_mapping_is_not_mutated(self):
        entry = {"Hidden": "false", "OnlyShowIn": "GNOME;"}
        before = dict(entry)
        visibility.should_show(entry, "GNOME")
        self.assertEqual(entry, before)

    def test_non_mapping_fields_are_refused(self):
        for fields in (None, "Hidden=true", ["Hidden", "true"], 3):
            with self.subTest(fields=repr(fields)):
                with self.assertRaises(visibility.DesktopEntryVisibilityError):
                    visibility.should_show(fields, "GNOME")

    def test_malformed_values_are_refused(self):
        cases = (
            {"Hidden": "maybe"},
            {"NoDisplay": True},
            {"Hidden": None},
            {"OnlyShowIn": 5},
            {"NotShowIn": ["GNOME"]},
            {"Name": "x" * (visibility.MAX_VALUE_CHARS + 1)},
        )
        for entry in cases:
            with self.subTest(entry=repr(entry)):
                with self.assertRaises(visibility.DesktopEntryVisibilityError):
                    visibility.should_show(entry, "GNOME")

    def test_oversized_containers_are_refused(self):
        too_many = {"Key%d" % index: "x" for index in range(visibility.MAX_FIELDS + 1)}
        with self.assertRaises(visibility.DesktopEntryVisibilityError):
            visibility.should_show(too_many, "GNOME")
        with self.assertRaises(visibility.DesktopEntryVisibilityError):
            visibility.should_show({}, tuple("D%d" % i
                                             for i in range(visibility.MAX_DESKTOPS + 1)))

    def test_bad_desktop_container_is_refused(self):
        with self.assertRaises(visibility.DesktopEntryVisibilityError):
            visibility.should_show({}, 7)
        with self.assertRaises(visibility.DesktopEntryVisibilityError):
            visibility.should_show({}, ("GNOME", 2))

    def test_source_has_no_io(self):
        code = MODULE.read_text(encoding="utf-8")
        for token in ("import os", "open(", "read_text", "os.environ",
                      "subprocess", "Path("):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
