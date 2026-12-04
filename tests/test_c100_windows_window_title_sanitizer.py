"""Offline tests for the bounded external-window-title label sanitizer.

No Qt, display server or real window is touched; every case is a pure call
over frozen strings.
"""
from pathlib import Path
import unittest

from canopy_features.windows.window_title_sanitizer import (
    FALLBACK_LABEL,
    MAX_LABEL_CHARS,
    MAX_TITLE_CHARS,
    WindowTitleError,
    sanitize_window_title_label as sanitize,
)

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features" / "windows"
          / "window_title_sanitizer.py")


class WindowTitleSanitizerTests(unittest.TestCase):
    def test_plain_titles_are_preserved(self):
        self.assertEqual(sanitize("Terminal - Files"), "Terminal - Files")
        self.assertEqual(sanitize("Cafe 日本語"), "Cafe 日本語")

    def test_control_characters_are_dropped_or_become_spaces(self):
        self.assertEqual(sanitize("A\x00B\x01\x02C"), "ABC")
        self.assertEqual(sanitize("A\n\t\rB"), "A B")
        self.assertEqual(sanitize("A\x7fB\x85C"), "ABC")
        self.assertEqual(sanitize("A\x1b[31mRed"), "A[31mRed")

    def test_bidi_overrides_and_surrogates_are_dropped(self):
        self.assertEqual(sanitize("safe\u202eexe.moc"), "safeexe.moc")
        self.assertEqual(sanitize("a\u2066b\u2069c"), "abc")
        self.assertEqual(sanitize("A\ud800B\udfffC"), "ABC")

    def test_whitespace_collapses_and_trims(self):
        self.assertEqual(sanitize("  lots   of \n space  "), "lots of space")

    def test_empty_or_fully_stripped_input_gets_the_fallback(self):
        for bad in ("", "   ", "\x00\x01", "\u202e"):
            with self.subTest(bad=repr(bad)):
                self.assertEqual(sanitize(bad), FALLBACK_LABEL)

    def test_non_string_input_is_refused(self):
        for bad in (None, 123, b"bytes", ["x"], True):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(WindowTitleError):
                    sanitize(bad)

    def test_oversized_input_is_refused_before_scanning(self):
        with self.assertRaises(WindowTitleError):
            sanitize("A" * (MAX_TITLE_CHARS + 1))

    def test_output_is_bounded_and_never_empty(self):
        raw = "A" * (MAX_LABEL_CHARS * 50)
        self.assertEqual(sanitize(raw), "A" * MAX_LABEL_CHARS)
        mixed = "\x00".join("🦊" * 200)
        self.assertEqual(sanitize(mixed), "🦊" * MAX_LABEL_CHARS)
        for char in sanitize("A\x00B\nC\u202eD\ud800E\x7f" + "Z" * 200):
            point = ord(char)
            self.assertFalse(
                point < 0x20 or 0x7f <= point <= 0x9f
                or 0xd800 <= point <= 0xdfff
                or 0x202a <= point <= 0x202e
                or 0x2066 <= point <= 0x2069,
                msg="unsafe codepoint in output: %r" % char,
            )

    def test_sanitizing_twice_is_stable(self):
        once = sanitize("  A\x00B\n" + "C" * 100)
        self.assertEqual(sanitize(once), once)

    def test_source_has_no_io_clock_or_background_hooks(self):
        code = MODULE.read_text(encoding="utf-8")
        for token in ("QTimer", "Thread", "subprocess", "import socket",
                      "time.sleep", "asyncio", "importlib", "import os",
                      "open("):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
