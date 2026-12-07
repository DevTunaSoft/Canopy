"""Offline tests for the inert terminal-intent preparation component.

No Qt, GIO, display, process or network is used.
"""
from dataclasses import FrozenInstanceError
from pathlib import Path
import unittest

from canopy_features.apps.terminal_intent import (
    TERMINAL_DESKTOP_IDS,
    TerminalIntent,
    TerminalIntentError,
    TerminalIntentResult,
    prepare_terminal_intent,
)

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features" / "apps"
          / "terminal_intent.py")


class TerminalIntentTests(unittest.TestCase):
    def test_valid_request_is_prepared_as_an_explicit_intent(self):
        result = prepare_terminal_intent(
            "Terminal", installed=("mate-terminal.desktop",))
        self.assertEqual(result.status, "PREPARED")
        self.assertTrue(result.success)
        intent = result.intent
        self.assertIsInstance(intent, TerminalIntent)
        self.assertEqual(intent.desktop_id, "mate-terminal.desktop")
        self.assertEqual(intent.candidates, TERMINAL_DESKTOP_IDS)
        self.assertEqual(intent.launch_surface, "gio-desktop-app-info")
        self.assertFalse(intent.elevated)
        self.assertEqual(intent.argv, ())

    def test_first_available_candidate_wins_by_priority(self):
        result = prepare_terminal_intent(
            "Terminal",
            installed=("xfce4-terminal.desktop", "org.gnome.Terminal.desktop"))
        self.assertEqual(result.intent.desktop_id, "org.gnome.Terminal.desktop")

    def test_exact_desktop_id_request_is_accepted(self):
        result = prepare_terminal_intent(
            "xfce4-terminal.desktop", installed=("xfce4-terminal.desktop",))
        self.assertEqual(result.status, "PREPARED")
        self.assertEqual(result.intent.desktop_id, "xfce4-terminal.desktop")

    def test_unknown_availability_uses_the_preferred_candidate(self):
        result = prepare_terminal_intent("Terminal")
        self.assertEqual(result.status, "PREPARED")
        self.assertEqual(result.intent.desktop_id, TERMINAL_DESKTOP_IDS[0])

    def test_missing_terminal_is_unavailable_not_fabricated(self):
        for installed in ((), ("firefox.desktop",), ("gnome-terminal",),
                          ("TERMINAL.desktop",)):
            with self.subTest(installed=installed):
                result = prepare_terminal_intent("Terminal", installed=installed)
                self.assertEqual(result.status, "UNAVAILABLE")
                self.assertFalse(result.success)
                self.assertIsNone(result.intent)
                self.assertIn("no terminal", result.reason)

    def test_injection_and_elevation_requests_are_refused(self):
        attempts = (
            "Terminal; rm -rf /",
            "Terminal && sudo",
            "Terminal | tee /tmp/pwned",
            "Terminal > /tmp/pwned",
            "$(id)",
            "`id`",
            "Terminal\necho hi",
            "Terminal\techo hi",
            "gnome-terminal.desktop\x00evil",
            "sudo gnome-terminal",
            "pkexec gnome-terminal",
            "doas xfce4-terminal",
            "gksu mate-terminal",
            "su -c evil",
            "sh -c 'evil'",
            "bash -c evil",
            "cmd /c evil",
            "/usr/bin/gnome-terminal",
            "../gnome-terminal.desktop",
            "http://evil.example/terminal",
            "file:///etc/passwd",
            "gnome-terminal.desktop -- bash",
            "gnome-terminal.desktop -e evil",
            "Exec=evil",
            "%COMSPEC%",
            "gnome-terminal.desktop &",
        )
        for raw in attempts:
            with self.subTest(request=raw):
                result = prepare_terminal_intent(
                    raw, installed=TERMINAL_DESKTOP_IDS)
                self.assertEqual(result.status, "REJECTED")
                self.assertFalse(result.success)
                self.assertIsNone(result.intent)
                self.assertTrue(result.reason)

    def test_elevated_flag_never_prepares_a_privileged_intent(self):
        result = prepare_terminal_intent(
            "Terminal", installed=TERMINAL_DESKTOP_IDS, elevated=True)
        self.assertEqual(result.status, "REJECTED")
        self.assertIsNone(result.intent)
        self.assertIn("elevated", result.reason)
        with self.assertRaises(TerminalIntentError):
            prepare_terminal_intent("Terminal", elevated="true")

    def test_mapping_stays_argument_free_and_non_elevated(self):
        result = prepare_terminal_intent(
            "Terminal", installed=("gnome-terminal.desktop",))
        data = result.intent.to_mapping()
        self.assertEqual(data["desktop_id"], "gnome-terminal.desktop")
        self.assertFalse(data["elevated"])
        self.assertEqual(data["argv"], [])
        self.assertEqual(data["candidates"], list(TERMINAL_DESKTOP_IDS))

    def test_non_string_request_is_refused(self):
        for value in (None, 123, ["Terminal"], {"app": "Terminal"}):
            with self.subTest(value=value):
                result = prepare_terminal_intent(value)
                self.assertEqual(result.status, "REJECTED")
                self.assertIsNone(result.intent)

    def test_invalid_availability_snapshot_is_refused(self):
        for installed in ("gnome-terminal.desktop", 3, {"Terminal": True},
                          (1,), ("",), tuple("id%d" % i for i in range(65))):
            with self.subTest(installed=repr(installed)[:40]):
                with self.assertRaises(TerminalIntentError):
                    prepare_terminal_intent("Terminal", installed=installed)

    def test_intent_and_result_invariants_are_enforced(self):
        with self.assertRaises(TerminalIntentError):
            TerminalIntent("gnome-terminal.desktop", elevated=True)
        with self.assertRaises(TerminalIntentError):
            TerminalIntent("gnome-terminal.desktop", argv=("--hold",))
        with self.assertRaises(TerminalIntentError):
            TerminalIntent("firefox.desktop")
        with self.assertRaises(TerminalIntentError):
            TerminalIntent("gnome-terminal.desktop", launch_surface="shell")
        with self.assertRaises(TerminalIntentError):
            TerminalIntentResult("PREPARED")
        with self.assertRaises(TerminalIntentError):
            TerminalIntentResult("REJECTED", reason="")
        with self.assertRaises(TerminalIntentError):
            TerminalIntentResult("NOPE", reason="why")
        intent = TerminalIntent("gnome-terminal.desktop")
        with self.assertRaises(FrozenInstanceError):
            intent.desktop_id = "konsole.desktop"

    def test_preparation_is_deterministic(self):
        expected = prepare_terminal_intent(
            "Terminal", installed=("xfce4-terminal.desktop",))
        for _ in range(50):
            self.assertEqual(
                prepare_terminal_intent(
                    "Terminal", installed=("xfce4-terminal.desktop",)),
                expected,
            )

    def test_source_is_inert(self):
        code = MODULE.read_text(encoding="utf-8")
        forbidden = ("import subprocess", "os.system", "import socket",
                     "Popen", "check_call", "import pty", "os.exec",
                     "QProcess", "open(")
        for text in forbidden:
            with self.subTest(text=text):
                self.assertNotIn(text, code)


if __name__ == "__main__":
    unittest.main()
