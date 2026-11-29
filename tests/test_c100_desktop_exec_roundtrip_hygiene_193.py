"""Regression: generated Desktop Entry Exec values must round-trip exactly.

The writer in ``tools/register_classic_preview`` and the reader in
``canopy_features/launcher/desktop_entry_parser`` share a quoting contract:
the writer quotes every token and escapes each backslash as ``\\\\`` so the
reader's Desktop Entry tokenizer restores the original path. The writer must
also refuse every scalar the reader's non-printable guard refuses, including
tabs, C0 separators, NEL, Unicode line/paragraph separators and bidi formats.

All cases are offline and bounded. No shell, session, VM or Qt is involved.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from canopy_features.launcher import desktop_entry_parser as reader  # noqa: E402
from canopy_features.launcher.desktop_entry_parser import parse  # noqa: E402
from tools import register_classic_preview as menu  # noqa: E402


NT_BINARY = "C:\\Program Files\\Canopy\\canopy.exe"
NT_ART = "C:\\Program Files\\Canopy\\share\\art"
NT_WALLPAPER = "C:\\Program Files\\Canopy\\share\\wallpaper.png"
NT_TERMINAL = "C:\\Program Files\\Canopy\\Terminal\\term.exe"

REJECTED_SCALARS = (
    "\t",                 # Cc: tab, folded by strip()
    "\u0085",             # Cc: NEL, a splitlines() boundary
    "\x1c",               # Cc: file separator, consumed by strip()
    "\u2028",             # Zl: Unicode line separator
    "\u202e",             # Cf: right-to-left override
    "\x00",               # Cc: NUL
    "\n",                 # Cc: LF would inject a second entry line
    "\r",                 # Cc: CR would inject a CRLF entry line
    "\x0b",               # Cc: vertical tab
    "\x1f",               # Cc: unit separator
    "\u200b",             # Cf: zero-width space
)
SHELL_METACHARACTERS = ('"', "$", chr(96), "%")


def entry_from_args(args):
    """Build a minimal application entry using the production writer."""
    command = " ".join(menu._quote(arg) for arg in args)
    text = "[Desktop Entry]\nType=Application\nName=App\nExec=" + command + "\n"
    return text.encode("utf-8")


class DesktopExecRoundTripTests(unittest.TestCase):
    def test_nt_exec_tokens_round_trip_exactly(self):
        args = [NT_BINARY, "--approved-art-dir", NT_ART,
                "--landscape-wallpaper", NT_WALLPAPER,
                "--enable-system-apps"]
        with patch.object(menu.os, "name", "nt"):
            payload = entry_from_args(args)
        self.assertEqual(parse(payload).exec_argv(), args)

    def test_nt_desktop_entry_payload_round_trip(self):
        expected = [NT_BINARY, "--approved-art-dir", NT_ART,
                    "--landscape-wallpaper", NT_WALLPAPER,
                    "--terminal-refinement", NT_TERMINAL,
                    "--enable-system-apps"]
        with patch.object(menu.os, "name", "nt"), \
                patch.object(menu, "_resource",
                             side_effect=lambda value, name, directory=False: value), \
                patch.object(menu.os, "access", return_value=True):
            payload = menu.desktop_entry(
                NT_BINARY, art=NT_ART, wallpaper=NT_WALLPAPER,
                terminal=NT_TERMINAL, native_apps=True)
        self.assertEqual(parse(payload).exec_argv(), expected)

    def test_posix_exec_tokens_round_trip_exactly(self):
        args = ["/usr/bin/canopy classic", "--approved-art-dir",
                "/home/user/Canopy Art", "--landscape-wallpaper",
                "/home/user/wall paper.png"]
        with patch.object(menu.os, "name", "posix"):
            payload = entry_from_args(args)
        self.assertEqual(parse(payload).exec_argv(), args)

    def test_unicode_spaces_and_nbsp_round_trip(self):
        args = ["/home/user/Café — Canopy/canopy app",
                "--approved-art-dir", "/home/user/Caf\u00a0Canopy/Art"]
        payload = entry_from_args(args)
        self.assertEqual(parse(payload).exec_argv(), args)

    def test_nt_writer_doubles_backslashes_not_shell_quotes(self):
        with patch.object(menu.os, "name", "nt"):
            quoted = menu._quote(NT_BINARY)
        self.assertEqual(quoted, '"' + NT_BINARY.replace("\\", "\\\\") + '"')
        self.assertNotIn("sh -c", quoted)
        self.assertNotIn("$", quoted)


class DesktopExecHygieneTests(unittest.TestCase):
    def test_writer_hygiene_categories_mirror_the_reader(self):
        # A future reader hardening must not leave the writer emitting values
        # that the launcher refuses to parse.
        self.assertEqual(menu._UNSAFE_CATEGORIES, reader._UNSAFE_CATEGORIES)

    def test_nonprintable_scalars_are_refused_by_the_writer(self):
        for char in REJECTED_SCALARS:
            with self.subTest(char=repr(char)):
                with self.assertRaisesRegex(menu.RegistrationError,
                                            "unsupported character"):
                    menu._quote("/tmp/canopy" + char + "app")

    def test_shell_metacharacters_remain_refused(self):
        for char in SHELL_METACHARACTERS:
            with self.subTest(char=repr(char)):
                with self.assertRaisesRegex(menu.RegistrationError,
                                            "unsupported character"):
                    menu._quote("/tmp/canopy" + char + "app")

    def test_posix_still_refuses_any_backslash(self):
        with patch.object(menu.os, "name", "posix"):
            with self.assertRaisesRegex(menu.RegistrationError,
                                        "unsupported character"):
                menu._quote("C:\\Canopy\\canopy.exe")

    def test_nt_still_refuses_unc_doubled_and_trailing_separators(self):
        bad_values = ("\\\\server\\share\\app.exe",
                      "C:\\Canopy\\\\app.exe",
                      "C:\\Canopy\\app.exe\\")
        with patch.object(menu.os, "name", "nt"):
            for value in bad_values:
                with self.subTest(value=value):
                    with self.assertRaisesRegex(menu.RegistrationError,
                                                "unsupported character"):
                        menu._quote(value)


if __name__ == "__main__":
    unittest.main()
