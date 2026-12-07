"""Offline tests for read-only X11/Wayland hint classification.

No display socket is opened and no real session is required.
"""
from dataclasses import FrozenInstanceError
from pathlib import Path
import unittest

from canopy_features.windows.session_backend_detect import (
    BACKEND_HEADLESS,
    BACKEND_WAYLAND,
    BACKEND_X11,
    BackendReport,
    SessionBackendError,
    detect,
    valid_wayland_display,
    valid_x11_display,
)

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features" / "windows"
          / "session_backend_detect.py")


class SessionBackendDetectTests(unittest.TestCase):
    def test_x11_session_uses_a_valid_display(self):
        report = detect("x11", ":0")
        self.assertEqual(report.backend, BACKEND_X11)
        self.assertTrue(report.x11_hint)
        self.assertFalse(report.wayland_hint)
        self.assertEqual(report.x11_display, ":0")
        self.assertFalse(report.headless)
        self.assertTrue(report.probe_only)

    def test_wayland_session_ignores_xwayland_display(self):
        report = detect("wayland", x11_display=":0",
                        wayland_display="wayland-0")
        self.assertEqual(report.backend, BACKEND_WAYLAND)
        self.assertTrue(report.wayland_hint)
        self.assertEqual(report.wayland_display, "wayland-0")

    def test_session_type_is_trimmed_and_case_folded(self):
        report = detect("  Wayland  ", wayland_display="wayland-1")
        self.assertEqual(report.session_type, "wayland")
        self.assertEqual(report.backend, BACKEND_WAYLAND)

    def test_tty_and_missing_environment_are_headless(self):
        tty = detect("tty")
        self.assertEqual(tty.backend, BACKEND_HEADLESS)
        self.assertTrue(tty.headless)
        self.assertIsNone(tty.x11_display)
        self.assertIsNone(tty.wayland_display)
        missing = detect(None)
        self.assertEqual(missing.session_type, "unknown")
        self.assertEqual(missing.invalid_display_vars, ())
        self.assertIn("no graphical display variables present",
                      " ".join(missing.notes))

    def test_invalid_displays_never_produce_a_graphical_backend(self):
        bad_values = ("", "   ", "not-a-display", ":abc", "::", ":999999",
                      "localhost:", "space here", ":0;echo hacked", ":0\n:1")
        for value in bad_values:
            with self.subTest(x11=value):
                report = detect("x11", x11_display=value)
                self.assertEqual(report.backend, BACKEND_HEADLESS)
                self.assertFalse(report.x11_hint)
                self.assertIn("DISPLAY", report.invalid_display_vars)
        for value in bad_values + ("../etc/passwd", "/run/../etc/passwd",
                                   "wayland 0"):
            with self.subTest(wayland=value):
                report = detect("wayland", wayland_display=value)
                self.assertEqual(report.backend, BACKEND_HEADLESS)
                self.assertFalse(report.wayland_hint)
                self.assertIn("WAYLAND_DISPLAY", report.invalid_display_vars)

    def test_valid_display_syntax(self):
        for value in (":0", ":0.0", "localhost:10.0", "unix/:0", "[::1]:0"):
            with self.subTest(x11=value):
                self.assertTrue(valid_x11_display(value))
        for value in ("wayland-0", "wayland-1", "/run/user/1000/wayland-0"):
            with self.subTest(wayland=value):
                self.assertTrue(valid_wayland_display(value))
        self.assertFalse(valid_x11_display(None))
        self.assertFalse(valid_wayland_display(None))
        self.assertFalse(valid_x11_display(":0 extra"))

    def test_declared_session_requires_its_matching_display(self):
        report = detect("x11", wayland_display="wayland-0")
        self.assertEqual(report.backend, BACKEND_HEADLESS)
        self.assertTrue(report.wayland_hint)
        self.assertIn("lacks a valid DISPLAY", " ".join(report.notes))

    def test_backend_is_inferred_without_a_session_type(self):
        wayland = detect(None, wayland_display="wayland-0")
        self.assertEqual(wayland.backend, BACKEND_WAYLAND)
        self.assertIn("inferred", " ".join(wayland.notes))
        x11 = detect(None, x11_display=":0")
        self.assertEqual(x11.backend, BACKEND_X11)
        both = detect(None, ":0", "wayland-0")
        self.assertEqual(both.backend, BACKEND_WAYLAND)
        self.assertIn("both display variables", " ".join(both.notes))

    def test_non_string_and_oversized_values_are_refused(self):
        for kwargs in ({"session_type": 3}, {"session_type": True},
                       {"session_type": "x" * 300},
                       {"session_type": "x11", "x11_display": 1234},
                       {"session_type": "x11", "wayland_display": []},
                       {"session_type": "x11", "wayland_display": "w" * 300}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(SessionBackendError):
                    detect(**kwargs)

    def test_report_is_bounded_and_immutable(self):
        report = detect("other" * 40, x11_display=":0")
        self.assertEqual(len(report.session_type), 32)
        self.assertLessEqual(len(report.notes), 8)
        with self.assertRaises(FrozenInstanceError):
            report.backend = BACKEND_X11
        with self.assertRaises(SessionBackendError):
            BackendReport(BACKEND_X11, "x11", True, False, None, None, [], (),
                          probe_only=False)

    def test_source_has_no_host_observation(self):
        code = MODULE.read_text(encoding="utf-8")
        imports = [line.strip() for line in code.splitlines()
                   if line.startswith(("import ", "from "))]
        self.assertEqual(imports, [
            "from __future__ import annotations",
            "import re",
            "from dataclasses import dataclass",
        ])


if __name__ == "__main__":
    unittest.main()
