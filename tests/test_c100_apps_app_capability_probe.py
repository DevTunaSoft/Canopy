"""Offline tests for the pure app-capability assessment.

No binary is resolved or executed and no real session is required; every case
supplies its own facts.
"""
from dataclasses import FrozenInstanceError
from pathlib import Path
import unittest

from canopy_features.apps.app_capability_probe import (
    LAUNCH_TOOLS,
    CapabilityProbeError,
    assess,
    classify_desktop,
    classify_session,
)

MODULE = (Path(__file__).resolve().parents[1] / "canopy_features" / "apps"
          / "app_capability_probe.py")


class AppCapabilityProbeTests(unittest.TestCase):
    def report(self, **overrides):
        facts = dict(
            session_type="x11",
            desktop_names=("X-Cinnamon",),
            x11_display=":99",
            runtime_dir_present=True,
            available_tools=LAUNCH_TOOLS,
        )
        facts.update(overrides)
        return assess(**facts)

    def test_capable_session_stays_probe_only(self):
        report = self.report()
        self.assertEqual(report.status, "CAPABLE")
        self.assertEqual(report.session_type, "x11")
        self.assertEqual(report.desktop_family, "cinnamon")
        self.assertTrue(report.graphical_display_present)
        self.assertTrue(report.probe_only)
        self.assertFalse(report.app_launch_attempted)
        self.assertEqual(report.desktop_acceptance, "NOT_RUN")
        self.assertEqual(report.visual_acceptance, "NOT_RUN")
        self.assertEqual(report.qt_runtime_test, "NOT_RUN")
        self.assertEqual(report.blockers, ())

    def test_each_missing_tool_is_reported(self):
        for tool in LAUNCH_TOOLS:
            with self.subTest(tool=tool):
                available = tuple(name for name in LAUNCH_TOOLS if name != tool)
                report = self.report(available_tools=available)
                self.assertEqual(report.status, "BLOCKED")
                self.assertIn((tool, False), report.launch_tools)
                self.assertIn(tool, " ".join(report.blockers))

    def test_no_tools_blocks_with_the_aggregate_reason(self):
        report = self.report(available_tools=())
        self.assertEqual(report.status, "BLOCKED")
        self.assertIn("no resolvable desktop app launch tool",
                      " ".join(report.blockers))
        self.assertEqual(report.desktop_acceptance, "NOT_RUN")

    def test_unsupported_or_missing_session_blocks(self):
        for value in ("tty", "unspecified", "", "X11-session", "gnome"):
            with self.subTest(session=repr(value)):
                report = self.report(session_type=value)
                self.assertEqual(report.status, "BLOCKED")
                self.assertEqual(report.session_type, "other-or-unknown")
                self.assertFalse(report.graphical_display_present)

    def test_display_is_not_borrowed_across_session_types(self):
        wayland = self.report(session_type="wayland", x11_display=":99")
        self.assertEqual(wayland.status, "BLOCKED")
        self.assertFalse(wayland.graphical_display_present)
        x11 = self.report(x11_display="", wayland_display="wayland-0")
        self.assertEqual(x11.status, "BLOCKED")
        self.assertFalse(x11.graphical_display_present)

    def test_wayland_session_with_its_own_display_is_capable(self):
        report = self.report(
            session_type="WAYLAND",
            desktop_names=("X-Cinnamon", "GNOME"),
            x11_display="",
            wayland_display="wayland-0",
            runtime_dir_present=False,
        )
        self.assertEqual(report.status, "CAPABLE")
        self.assertEqual(report.session_type, "wayland")
        self.assertEqual(report.desktop_family, "cinnamon")
        self.assertFalse(report.runtime_dir_present)

    def test_desktop_family_requires_exact_tokens(self):
        cases = {
            "X-Cinnamon": "cinnamon",
            "X-Cinnamon:GNOME": "other-or-unknown",
            "NotX-Cinnamon": "other-or-unknown",
            "X-Cinnamon-Fake": "other-or-unknown",
        }
        for desktop, expected in cases.items():
            with self.subTest(desktop=desktop):
                self.assertEqual(classify_desktop((desktop,)), expected)
        self.assertEqual(classify_desktop(()), "unknown")
        self.assertEqual(classify_desktop(("GNOME", "X-Cinnamon")), "cinnamon")

    def test_raw_display_values_never_enter_the_report(self):
        report = self.report(x11_display=":77-private-token",
                             desktop_names=("GNOME", "hidden-value"),
                             runtime_dir_present=True)
        rendered = repr(report)
        for token in (":77-private-token", "hidden-value", "CANOPY_SECRET"):
            self.assertNotIn(token, rendered)

    def test_unknown_or_duplicate_tool_names_are_refused(self):
        for available in (("unexpected-tool",), ("gio", "gio")):
            with self.subTest(available=available):
                with self.assertRaises(CapabilityProbeError):
                    self.report(available_tools=available)

    def test_wrong_fact_types_are_refused(self):
        bad_calls = (
            dict(session_type=None),
            dict(desktop_names="X-Cinnamon"),
            dict(desktop_names=tuple("name%d" % i for i in range(9))),
            dict(x11_display=123),
            dict(x11_display=":0\x00hidden"),
            dict(runtime_dir_present=1),
            dict(available_tools={"gio"}),
        )
        for bad in bad_calls:
            with self.subTest(bad=bad):
                with self.assertRaises(CapabilityProbeError):
                    self.report(**bad)

    def test_report_is_immutable(self):
        report = self.report()
        with self.assertRaises(FrozenInstanceError):
            report.status = "BLOCKED"

    def test_classify_session_normalizes_only_known_values(self):
        self.assertEqual(classify_session("  Wayland  "), "wayland")
        self.assertEqual(classify_session("X11"), "x11")
        self.assertEqual(classify_session("tty"), "other-or-unknown")

    def test_source_has_no_host_observation(self):
        code = MODULE.read_text(encoding="utf-8")
        for token in ("import os", "shutil", "subprocess", "Popen",
                      "os.system", "QProcess", "socket"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
