"""Unit tests for the pure ``logind_upower`` text parsers (host-runnable).

``canopy_features/session_recovery/logind_upower.py`` turns already-captured
``loginctl``/UPower/host-status text into bounded fail-closed views. Every
parser here is pure: no D-Bus, process, file or clock access, so these pins
run on any host. They complement the duplicate/hostile pins in
``test_c100_session_recovery_fault_boundaries`` with the per-parser boundary
contract: exact-type and size bounds, case sensitivity, whitespace and
quote handling, and what wins when a field repeats.
"""
from __future__ import annotations

import unittest

from canopy_features.session_recovery.contracts import SessionRecoveryError
from canopy_features.session_recovery.logind_upower import (
    DAEMON,
    MAX_LINES,
    MAX_LINE_CHARS,
    MAX_TEXT_BYTES,
    NO_NEW_SERVICE,
    POLL_INTERVAL_SECONDS,
    LogindView,
    PlasmaView,
    PowerView,
    parse_logind_show_session,
    parse_plasma_state,
    parse_upower_info,
)

EMPTY_LOGIND = {"active": None, "locked": None, "state": None,
                "session_type": None}


class LogindParserTests(unittest.TestCase):
    def test_happy_all_fields(self):
        view = parse_logind_show_session(
            "Active=yes\nLockedHint=no\nState=active\nType=wayland\n")
        self.assertEqual(view.to_dict(), {"active": True, "locked": False,
                                          "state": "active",
                                          "session_type": "wayland"})

    def test_every_allowed_token(self):
        for state in ("active", "inactive", "online", "offline"):
            with self.subTest(state=state):
                view = parse_logind_show_session(f"State={state}\n")
                self.assertEqual(view.state, state)
        for kind in ("x11", "wayland", "tty"):
            with self.subTest(kind=kind):
                view = parse_logind_show_session(f"Type={kind}\n")
                self.assertEqual(view.session_type, kind)

    def test_empty_and_blank_text(self):
        self.assertEqual(parse_logind_show_session("").to_dict(), EMPTY_LOGIND)
        self.assertEqual(parse_logind_show_session("\n\n").to_dict(), EMPTY_LOGIND)
        self.assertEqual(parse_logind_show_session("no separators\n").to_dict(),
                         EMPTY_LOGIND)

    def test_non_str_and_str_subclass_rejected(self):
        for bad in (None, b"Active=yes", 42, True, ["Active=yes"]):
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(SessionRecoveryError):
                    parse_logind_show_session(bad)
        with self.assertRaises(SessionRecoveryError):
            parse_logind_show_session(type("S", (str,), {})("Active=yes"))

    def test_keys_and_values_are_case_sensitive(self):
        view = parse_logind_show_session("active=yes\nACTIVE=no\nState=Active\n")
        self.assertEqual(view.to_dict(), EMPTY_LOGIND)

    def test_whitespace_tabs_and_quotes(self):
        view = parse_logind_show_session("\t Active \t=\t yes \nState=active \n")
        self.assertEqual(view.to_dict(), {**EMPTY_LOGIND, "active": True,
                                          "state": "active"})
        view = parse_logind_show_session('Active=""yes""\n')
        self.assertIs(view.active, True)

    def test_unknown_keys_and_unknown_values(self):
        view = parse_logind_show_session("Foo=yes\nActive=maybe\nType=mir\n")
        self.assertEqual(view.to_dict(), EMPTY_LOGIND)
        view = parse_logind_show_session("Foo=a\nFoo=b\nActive=no\n")
        self.assertEqual(view.to_dict(), {**EMPTY_LOGIND, "active": False})

    def test_duplicate_known_field_fails_closed(self):
        for text in ("Active=yes\nActive=no\n", "State=active\nState=online\n",
                     "Active=maybe\nActive=yes\n"):
            with self.subTest(text=text):
                with self.assertRaises(SessionRecoveryError):
                    parse_logind_show_session(text)

    def test_crlf_ok_lone_cr_is_not_a_separator(self):
        view = parse_logind_show_session("Active=yes\r\nState=online\r\n")
        self.assertEqual(view.to_dict(), {**EMPTY_LOGIND, "active": True,
                                          "state": "online"})
        view = parse_logind_show_session("Active=yes\rState=active\r")
        self.assertEqual(view.to_dict(), EMPTY_LOGIND)

    def test_extra_separator_in_value_is_unknown(self):
        view = parse_logind_show_session("State=active=extra\n")
        self.assertEqual(view.to_dict(), EMPTY_LOGIND)

    def test_bounds_exact_and_over(self):
        exact = "\n".join(["x" * MAX_LINE_CHARS] * 63 + ["x" * 193])
        self.assertEqual(len(exact), MAX_TEXT_BYTES)
        self.assertEqual(parse_logind_show_session(exact).to_dict(), EMPTY_LOGIND)
        with self.assertRaises(SessionRecoveryError):
            parse_logind_show_session("x" * (MAX_TEXT_BYTES + 1))
        self.assertEqual(
            parse_logind_show_session("x\n" * (MAX_LINES - 1) + "Active=yes").active,
            True)
        with self.assertRaises(SessionRecoveryError):
            parse_logind_show_session("x\n" * MAX_LINES + "Active=yes")
        self.assertEqual(parse_logind_show_session("x" * MAX_LINE_CHARS).to_dict(),
                         EMPTY_LOGIND)
        with self.assertRaises(SessionRecoveryError):
            parse_logind_show_session("x" * (MAX_LINE_CHARS + 1))


class UpowerParserTests(unittest.TestCase):
    def test_happy(self):
        view = parse_upower_info("  state: discharging\n  percentage: 42%\n")
        self.assertEqual(view.to_dict(), {"state": "discharging",
                                          "percentage": 42})

    def test_empty_non_str_and_no_colon(self):
        self.assertEqual(parse_upower_info("").to_dict(),
                         {"state": "unknown", "percentage": None})
        self.assertEqual(parse_upower_info("state charging\n").to_dict(),
                         {"state": "unknown", "percentage": None})
        for bad in (None, b"state: charging", 3.5):
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(SessionRecoveryError):
                    parse_upower_info(bad)

    def test_all_states_and_unknown_state(self):
        for state in ("charging", "discharging", "empty", "fully-charged",
                      "unknown"):
            with self.subTest(state=state):
                self.assertEqual(parse_upower_info(f"state: {state}\n").state,
                                 state)
        self.assertEqual(parse_upower_info("state: Charging\n").state, "unknown")
        self.assertEqual(parse_upower_info("state:\n").state, "unknown")
        self.assertEqual(parse_upower_info("state: charging:extra\n").state,
                         "unknown")

    def test_percentage_accepted_forms(self):
        for text, expected in (("percentage: 0%\n", 0), ("percentage: 100%\n", 100),
                               ("percentage: 42\n", 42), ("percentage: 007%\n", 7),
                               ("percentage: 00%\n", 0),
                               ("percentage: 42% \n", 42)):
            with self.subTest(text=text):
                self.assertEqual(parse_upower_info(text).percentage, expected)

    def test_percentage_hostile_forms_stay_none(self):
        for text in ("percentage: 101%\n", "percentage: 42.0%\n",
                     "percentage: +42%\n", "percentage: 42 %\n",
                     "percentage: 42%%\n", "percentage: %\n", "percentage:\n",
                     "percentage: \u0664\u0662%\n"):
            with self.subTest(text=text):
                self.assertIsNone(parse_upower_info(text).percentage)

    def test_first_valid_percentage_wins(self):
        view = parse_upower_info("percentage: bad%\npercentage: 55%\n")
        self.assertEqual(view.percentage, 55)
        view = parse_upower_info("percentage: 10%\npercentage: 99%\n")
        self.assertEqual(view.percentage, 10)

    def test_last_state_wins_even_when_invalid(self):
        view = parse_upower_info("state: charging\nstate: bogus\n")
        self.assertEqual(view.state, "unknown")
        view = parse_upower_info("STATE: charging\nState: discharging\n")
        self.assertEqual(view.state, "discharging")

    def test_key_case_and_spaces(self):
        view = parse_upower_info("  State  :  empty  \nPERCENTAGE: 3%\n")
        self.assertEqual(view.to_dict(), {"state": "empty", "percentage": 3})

    def test_bounds_shared_with_logind(self):
        with self.assertRaises(SessionRecoveryError):
            parse_upower_info("x" * (MAX_LINE_CHARS + 1))
        with self.assertRaises(SessionRecoveryError):
            parse_upower_info("x\n" * (MAX_LINES + 1))


class PlasmaParserTests(unittest.TestCase):
    def test_happy_tokens(self):
        for token in ("active", "locked", "suspended", "unknown"):
            with self.subTest(token=token):
                self.assertEqual(parse_plasma_state(f"state={token}\n").to_dict(),
                                 {"state": token})

    def test_empty_missing_and_non_str(self):
        self.assertEqual(parse_plasma_state("").to_dict(), {"state": "unknown"})
        self.assertEqual(parse_plasma_state("statelocked\n").to_dict(),
                         {"state": "unknown"})
        for bad in (None, bytearray(b"state=active"), 0):
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(SessionRecoveryError):
                    parse_plasma_state(bad)

    def test_first_state_wins_even_when_invalid(self):
        self.assertEqual(parse_plasma_state("state=BOGUS\nstate=active\n").state,
                         "unknown")
        self.assertEqual(parse_plasma_state("state=\nstate=active\n").state,
                         "unknown")
        self.assertEqual(parse_plasma_state("x=active\nstate=locked\n").state,
                         "locked")

    def test_key_case_and_whitespace_value_case(self):
        self.assertEqual(parse_plasma_state("  STATE  =  locked  \n").state,
                         "locked")
        self.assertEqual(parse_plasma_state("state=Active\n").state, "unknown")
        self.assertEqual(parse_plasma_state("state=active=extra\n").state,
                         "unknown")
        self.assertEqual(parse_plasma_state("state=locked\r\n").state, "locked")

    def test_bounds_shared_with_logind(self):
        with self.assertRaises(SessionRecoveryError):
            parse_plasma_state("x" * (MAX_LINE_CHARS + 1))
        with self.assertRaises(SessionRecoveryError):
            parse_plasma_state("x\n" * (MAX_LINES + 1))


class ViewValidationTests(unittest.TestCase):
    def test_module_constants(self):
        self.assertEqual((MAX_TEXT_BYTES, MAX_LINES, MAX_LINE_CHARS),
                         (16384, 128, 256))
        self.assertIs(NO_NEW_SERVICE, True)
        self.assertIs(DAEMON, False)
        self.assertIsNone(POLL_INTERVAL_SECONDS)

    def test_logind_view_types(self):
        self.assertEqual(LogindView().to_dict(), EMPTY_LOGIND)
        self.assertEqual(LogindView(state="bogus").state, "bogus")
        for kwargs in ({"active": "yes"}, {"locked": 0}, {"state": 1},
                       {"session_type": b"x11"}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(SessionRecoveryError):
                    LogindView(**kwargs)

    def test_power_view_ranges(self):
        self.assertEqual(PowerView().to_dict(),
                         {"state": "unknown", "percentage": None})
        self.assertEqual(PowerView(state="empty", percentage=100).percentage, 100)
        for kwargs in ({"state": 1}, {"state": "full"}, {"percentage": False},
                       {"percentage": 42.0}, {"percentage": -1},
                       {"percentage": 101}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(SessionRecoveryError):
                    PowerView(**kwargs)

    def test_plasma_view_tokens(self):
        self.assertEqual(PlasmaView().to_dict(), {"state": "unknown"})
        for bad in ("", "active ", "ACTIVE", 1, None):
            with self.subTest(bad=bad):
                with self.assertRaises(SessionRecoveryError):
                    PlasmaView(state=bad)


if __name__ == "__main__":
    unittest.main()
