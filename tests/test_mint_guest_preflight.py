"""Read-only Mint preflight tests: readiness is never acceptance."""
import json
import sys
import unittest
from pathlib import Path

from tools.mint_guest_preflight import NEEDED, assess, parse_release

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 1.77 s, the median child
# 1.32 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

ROOT = Path(__file__).resolve().parents[1]


class MintGuestPreflightTests(unittest.TestCase):
    def setUp(self):
        self.mint = {"ID": "linuxmint", "VERSION_ID": "22.3"}
        self.env = {
            "DISPLAY": ":0", "XDG_CURRENT_DESKTOP": "X-Cinnamon",
            "XDG_SESSION_TYPE": "x11",
        }
        self.available = {name: True for name in NEEDED}

    def probe(self, **kwargs):
        return assess(
            kwargs.get("release", self.mint),
            kwargs.get("env", self.env),
            kwargs.get("available", self.available),
            kwargs.get("qt_version", "6.4.2"),
        )

    def test_ready_is_not_mint_acceptance(self):
        report = self.probe()
        self.assertEqual(report["status"], "READY_FOR_TESTS")
        self.assertEqual(report["mint_guest_acceptance"], "NOT_RUN")
        self.assertEqual(report["runtime_functional_test"], "NOT_RUN")
        self.assertEqual(report["visual_acceptance"], "NOT_RUN")

    def test_ubuntu_is_not_passed_as_mint(self):
        r = self.probe(release={"ID": "ubuntu", "VERSION_ID": "24.04"})
        self.assertEqual(r["status"], "BLOCKED")
        self.assertFalse(r["mint_identified"])
        self.assertIn("not verified as Linux Mint", " ".join(r["blockers"]))

    MISSING_ROWS = (
        (
            'test_missing_gui_fails',
            'DISPLAY',
            'status',
            'BLOCKED',
        ),
        (
            'test_missing_desktop_session_identification_is_blocker',
            'XDG_CURRENT_DESKTOP',
            'status',
            'BLOCKED',
        ),
        (
            'test_missing_session_type_is_blocker',
            'XDG_SESSION_TYPE',
            'status',
            'BLOCKED',
        ),
    )

    def test_missing_rows(self):
        for label, *row in self.MISSING_ROWS:
            with self.subTest(label):
                self.setUp()
                env = dict(self.env)
                env.pop(row[0])
                self.assertEqual(self.probe(env=env)[row[1]], row[2])

    def test_wayland_guest_can_be_ready(self):
        env = {
            "WAYLAND_DISPLAY": "wayland-0",
            "XDG_CURRENT_DESKTOP": "X-Cinnamon",
            "XDG_SESSION_TYPE": "wayland",
        }
        self.assertEqual(self.probe(env=env)["status"], "READY_FOR_TESTS")

    def test_session_display_consistency_negative_controls(self):
        x11 = dict(self.env)
        wayland = {
            "XDG_CURRENT_DESKTOP": "X-Cinnamon",
            "XDG_SESSION_TYPE": "wayland",
            "WAYLAND_DISPLAY": "wayland-0",
        }
        invalid = [
            dict(x11, DISPLAY="", WAYLAND_DISPLAY="wayland-0"),
            dict(wayland, WAYLAND_DISPLAY="", DISPLAY=":0"),
            dict(x11, XDG_SESSION_TYPE="tty"),
            dict(x11, XDG_SESSION_TYPE="unspecified"),
            dict(x11, XDG_CURRENT_DESKTOP="GNOME"),
            dict(x11, XDG_CURRENT_DESKTOP="XFCE"),
            dict(x11, XDG_CURRENT_DESKTOP="NotX-Cinnamon"),
            dict(x11, XDG_CURRENT_DESKTOP="X-Cinnamon-Fake"),
        ]
        for env in invalid:
            with self.subTest(session=env.get("XDG_SESSION_TYPE"),
                              desktop=env.get("XDG_CURRENT_DESKTOP")):
                report = self.probe(env=env)
                self.assertEqual(report["status"], "BLOCKED")
                self.assertEqual(report["mint_guest_acceptance"], "NOT_RUN")

    def test_supported_cinnamon_session_variants(self):
        cases = [
            dict(self.env, XDG_CURRENT_DESKTOP="Cinnamon"),
            dict(self.env, XDG_CURRENT_DESKTOP="X-Cinnamon:GNOME"),
            {
                "XDG_CURRENT_DESKTOP": "GNOME:X-Cinnamon",
                "XDG_SESSION_TYPE": "wayland",
                "WAYLAND_DISPLAY": "wayland-0",
            },
        ]
        for env in cases:
            with self.subTest(env_session=env["XDG_SESSION_TYPE"]):
                report = self.probe(env=env)
                self.assertTrue(report["cinnamon_identified"])
                self.assertTrue(report["graphical_display_present"])
                self.assertEqual(report["status"], "READY_FOR_TESTS")
                self.assertEqual(report["visual_acceptance"], "NOT_RUN")

    def test_missing_or_unrecognized_session_does_not_borrow_other_display(self):
        env = dict(self.env)
        env["XDG_SESSION_TYPE"] = ""
        self.assertEqual(self.probe(env=env)["status"], "BLOCKED")
        env["XDG_SESSION_TYPE"] = "wayland"
        self.assertEqual(self.probe(env=env)["status"], "BLOCKED")
        self.assertFalse(self.probe(env=env)["graphical_display_present"])

    def test_report_does_not_leak_raw_display_or_desktop_values(self):
        env = dict(self.env)
        env["DISPLAY"] = ":77-private-token"
        env["XDG_CURRENT_DESKTOP"] = "GNOME:hidden-value"
        report = self.probe(env=env)
        serialized = json.dumps(report)
        self.assertEqual(report["status"], "BLOCKED")
        self.assertFalse(report["cinnamon_identified"])
        self.assertNotIn(":77-private-token", serialized)
        self.assertNotIn("hidden-value", serialized)

    def test_missing_each_tool_is_reported(self):
        for tool in NEEDED:
            with self.subTest(tool=tool):
                available = dict(self.available)
                available[tool] = False
                result = self.probe(available=available)
                self.assertEqual(result["status"], "BLOCKED")
                self.assertIn(tool, " ".join(result["blockers"]))

    def test_missing_qt_is_blocker(self):
        result = self.probe(qt_version=None)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("Qt6Core", " ".join(result["blockers"]))

    def test_no_host_private_data_dumped(self):
        env = dict(self.env)
        env.update({"HOME": "/home/secret", "SSH_AUTH_SOCK": "secret",
                    "CANOPY_SECRET": "very secret"})
        report = self.probe(env=env)
        serial = json.dumps(report)
        self.assertNotIn("/home/secret", serial)
        self.assertNotIn("very secret", serial)
        self.assertNotIn("SSH_AUTH_SOCK", serial)
        self.assertNotIn(":0", serial)

    def test_release_parser_only_allows_three_known_fields(self):
        parsed = parse_release(
            'NAME="Ubuntu"\nID=linuxmint\nVERSION_ID="22.3"\n'
            'PRETTY_NAME="Linux Mint 22.3"\nTOKEN=secret\n'
        )
        self.assertEqual(parsed["ID"], "linuxmint")
        self.assertEqual(parsed["VERSION_ID"], "22.3")
        self.assertNotIn("TOKEN", parsed)

    def test_bad_release_values_ignored(self):
        self.assertEqual(parse_release("ID=\"linuxmint\nVERSION_ID=22.3"),
                         {"VERSION_ID": "22.3"})
        self.assertEqual(parse_release("ID=" + chr(0)), {})
        self.assertNotIn("PRETTY_NAME",
                         parse_release("PRETTY_NAME=" + "x" * 121))

    def test_non_mint_local_cli_never_claims_acceptance(self):
        proc = run_required(
            [sys.executable, str(ROOT / "tools" / "mint_guest_preflight.py"),
             "--json"], CHILD_TIMEOUT_SECONDS, label="mint_guest_preflight --json",
            cwd=ROOT,
        )
        report = json.loads(proc.stdout)
        self.assertIn(proc.returncode, (0, 1))
        self.assertTrue(report["probe_only"])
        self.assertEqual(report["mint_guest_acceptance"], "NOT_RUN")


if __name__ == "__main__":
    unittest.main()
