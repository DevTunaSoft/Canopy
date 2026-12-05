"""Behaviour and source contracts for the EWMH active-window read-back.

What this proves, synthetically
-------------------------------
* a raw ``_NET_ACTIVE_WINDOW`` of ``0`` is "no active window", not window 0;
* a valid id resolves to a window id plus the approved app that owns it;
* an id whose client has disappeared is still observed, but has no owner and
  never borrows a pid or an app;
* a full 32-bit id (``0xFFFFFFFF``) stays unsigned -- it must not become ``-1``
  or wrap into a positive int32;
* the request/observation comparison uses the closed vocabulary
  ``active`` / ``other_active`` / ``not_observed`` / ``unsupported``;
* a platform without an observer yields ``unsupported`` and **no owner row**,
  never a fabricated card and never an exception;
* the dock's one line carries the requested id and the observed id together,
  so a swallowed raise is visible rather than silent.

The compiled observer in ``prototype/classic/main.cpp`` is checked at the
source level (same tokens, same tables, same bounded poll).  It is not
compiled here.

NOT PROVEN
----------
* NOT_RUN: no Qt build and no X server exist on the machine that ran the
  default tests.  ``XLiveReadTests`` is gated behind
  ``CANOPY_X11_ACTIVE_WINDOW_LIVE=1`` and skips cleanly when there is no
  ``DISPLAY`` or ``libX11``.
* SYNTHETIC: every connection below is a Python fake.  No latency or
  window-manager behaviour is measured.
"""
from __future__ import annotations

import ctypes
import os
import unittest
from pathlib import Path

from canopy_features.windows import active_window_observation as observer

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "prototype" / "classic" / "main.cpp"


class FakeConnection:
    """A scripted stand-in for Qt's xcb connection."""

    def __init__(self, active=None, clients=None, supported=True):
        self.supported = supported
        self.active = active
        self.clients = dict(clients or {})
        self.active_reads = 0
        self.client_reads = []

    def read_active_window(self):
        self.active_reads += 1
        return self.active

    def read_client(self, window_id):
        self.client_reads.append(window_id)
        return self.clients.get(window_id)


def files_client(pid=4242):
    return observer.ClientFacts(pid=pid, wm_class="Nautilus",
                                executable="/usr/bin/nemo")


class ParsingTests(unittest.TestCase):
    def test_zero_means_no_active_window_not_window_zero(self):
        connection = FakeConnection(active=0)
        result = observer.observe(connection, requested=7)
        self.assertEqual(result.state, observer.NOT_OBSERVED)
        self.assertTrue(result.observed)
        self.assertEqual(result.window_id, 0)
        self.assertEqual(result.owners, ())
        self.assertEqual(connection.client_reads, [])

    def test_valid_id_resolves_to_window_and_owning_app(self):
        connection = FakeConnection(active=7, clients={7: files_client()})
        result = observer.observe(connection, requested=7)
        self.assertEqual(result.state, observer.ACTIVE)
        self.assertEqual((result.window_id, result.pid, result.app_id),
                         (7, 4242, "Files"))
        self.assertEqual(result.owners, ({"pid": 4242, "app_id": "Files"},))

    def test_vanished_client_is_observed_but_has_no_owner(self):
        # The WM named window 9, but its client properties are gone.
        connection = FakeConnection(active=9, clients={})
        result = observer.observe(connection, requested=7)
        self.assertTrue(result.observed)
        self.assertEqual(result.state, observer.OTHER_ACTIVE)
        self.assertEqual((result.window_id, result.pid, result.app_id),
                         (9, 0, ""))
        self.assertEqual(result.owners, ())
        self.assertIn("no readable owner", result.reason)

    def test_full_32_bit_id_never_becomes_negative(self):
        full = 0xFFFF_FFFF
        connection = FakeConnection(active=full, clients={})
        result = observer.observe(connection, requested=7)
        self.assertEqual(result.window_id, full)
        self.assertGreater(result.window_id, 0)
        self.assertEqual(result.state, observer.OTHER_ACTIVE)

    def test_full_32_bit_id_can_match_its_own_request(self):
        full = 0xFFFF_FFFF
        connection = FakeConnection(active=full, clients={full: files_client()})
        result = observer.observe(connection, requested=full)
        self.assertEqual(result.state, observer.ACTIVE)
        self.assertEqual(result.owners, ({"pid": 4242, "app_id": "Files"},))

    def test_zero_request_reports_other_active_never_active(self):
        connection = FakeConnection(active=7, clients={7: files_client()})
        result = observer.observe(connection, requested=0)
        self.assertEqual(result.state, observer.OTHER_ACTIVE)

    def test_unreadable_property_is_not_observed(self):
        connection = FakeConnection(active=None)
        result = observer.observe(connection, requested=7)
        self.assertEqual(result.state, observer.NOT_OBSERVED)
        self.assertFalse(result.observed)
        self.assertEqual(result.owners, ())

    def test_out_of_range_raw_value_is_refused_not_wrapped(self):
        for bad in (-1, 2 ** 32, True):
            with self.subTest(bad=bad):
                result = observer.observe(FakeConnection(active=bad))
                self.assertEqual(result.state, observer.NOT_OBSERVED)
                self.assertEqual(result.owners, ())


class AttributionTests(unittest.TestCase):
    def test_pid_is_primary(self):
        facts = observer.ClientFacts(pid=4242, wm_class="Nautilus",
                                     executable="/usr/bin/nemo")
        self.assertEqual(observer.attribute(facts), "Files")

    def test_class_is_the_fallback_when_the_executable_is_unrecognized(self):
        facts = observer.ClientFacts(pid=4242, wm_class="thunar",
                                     executable="/usr/bin/bwrap")
        self.assertEqual(observer.attribute(facts), "Files")

    def test_disagreeing_evidence_is_unattributed(self):
        facts = observer.ClientFacts(pid=4242, wm_class="Nautilus",
                                     executable="/usr/bin/firefox")
        self.assertEqual(observer.attribute(facts), "")

    def test_ambiguous_class_token_is_never_attributed(self):
        self.assertEqual(observer.app_for_class("Evolution"), "")
        self.assertEqual(observer.normalize_wm_class("Navigator\x00Firefox\x00"),
                         "firefox")

    def test_class_alone_names_an_app_but_cannot_make_an_owner(self):
        facts = observer.ClientFacts(pid=0, wm_class="Nautilus")
        self.assertEqual(observer.attribute(facts), "Files")
        connection = FakeConnection(active=7, clients={7: facts})
        result = observer.observe(connection, requested=7)
        self.assertEqual(result.app_id, "Files")
        self.assertEqual(result.owners, ())  # no pid, no owner row


class UnsupportedTests(unittest.TestCase):
    def test_platform_without_an_observer_is_unsupported_and_ownerless(self):
        connection = FakeConnection(active=7, clients={7: files_client()},
                                    supported=False)
        result = observer.observe(connection, requested=7)
        self.assertEqual(result.state, observer.UNSUPPORTED)
        self.assertEqual(result.owners, ())
        self.assertFalse(result.observed)
        self.assertEqual(connection.active_reads, 0)

    def test_unsupported_survives_with_request(self):
        result = observer.Observation(observer.UNSUPPORTED, False)
        self.assertEqual(result.with_request(7).state, observer.UNSUPPORTED)


class DockLogTests(unittest.TestCase):
    def test_one_line_carries_requested_and_observed(self):
        result = observer.observe(
            FakeConnection(active=7, clients={7: files_client()}), requested=7)
        line = observer.dock_focus_line("Files", 7, result)
        self.assertEqual(
            line,
            'CANOPY_DOCK_ACTIVATED "Files" focused '
            "requested=7 observed=7 active=active")
        self.assertEqual(line.count("CANOPY_DOCK_ACTIVATED"), 1)

    def test_disagreement_is_explicit_in_the_same_line(self):
        result = observer.observe(
            FakeConnection(active=9, clients={}), requested=7)
        line = observer.dock_focus_line("Files", 7, result)
        self.assertIn("active=other_active", line)
        self.assertIn("requested=7 observed=9", line)

    def test_missing_observer_still_reports_the_raise_as_focused(self):
        # The observation being unsupported must not rewrite the token.
        result = observer.observe(FakeConnection(supported=False), requested=7)
        line = observer.dock_focus_line("Files", 7, result)
        self.assertIn("focused", line)
        self.assertIn("active=unsupported", line)


class CompiledSourceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN.read_text(encoding="utf-8")

    def test_observer_reads_the_root_property_through_qt_connection(self):
        for marker in (
                '"_NET_ACTIVE_WINDOW"',
                "QNativeInterface::QX11Application",
                "xcb_get_property",
                "activeWindowStateToken",
                "ActiveWindowObservation",
                "X11ActiveWindowObserver"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.cpp)

    def test_vocabulary_is_closed_in_the_compiled_source(self):
        for token in ("active", "other_active", "not_observed", "unsupported"):
            with self.subTest(token=token):
                self.assertIn('QStringLiteral("%s")' % token, self.cpp)

    def test_compiled_tables_match_the_pure_contract(self):
        for token, app in observer.APP_EXECUTABLES:
            with self.subTest(token=token):
                self.assertIn('{"%s", "%s"}' % (token, app), self.cpp)

    def test_focus_log_carries_both_values_and_names_disagreement(self):
        self.assertIn("requested=%1 observed=%2 active=%3", self.cpp)
        self.assertIn("CANOPY_DOCK_FOCUS_DISAGREEMENT", self.cpp)

    def test_poll_is_bounded_and_not_a_fixed_sleep(self):
        start = self.cpp.index("observeAfterRaise")
        body = self.cpp[start:self.cpp.index("\n}\n", start)]
        self.assertIn("QElapsedTimer", body)
        self.assertIn("elapsed()", body)
        self.assertIn("processEvents", body)
        self.assertGreaterEqual(body.count("observe()"), 1)

    def test_an_observation_never_opens_a_card_or_changes_the_token(self):
        # Everything after the accepted-raise diagnostic is observational:
        # the fold's token is written with the detail, and neither a refusal
        # nor a disclosure call may appear after it.
        focus = self.cpp.index("static bool reportDockFocus(WindowActivationState &state,")
        end = self.cpp.index("\n}\n", focus)
        start = self.cpp.rindex("logDockCompanion(decision);", focus, end)
        tail = self.cpp[start:end]
        self.assertIn("logDockDecision(decision, observedDetail)", tail)
        self.assertNotIn("refused:", tail)
        self.assertNotIn("disclosure->show", tail)


@unittest.skipUnless(
    os.environ.get("CANOPY_X11_ACTIVE_WINDOW_LIVE") == "1" and os.environ.get("DISPLAY"),
    "set CANOPY_X11_ACTIVE_WINDOW_LIVE=1 with DISPLAY to read a real X root",
)
class XLiveReadTests(unittest.TestCase):
    """Opt-in smoke read: the real root property parses without a crash."""

    def test_real_root_property_parses(self):
        lib = ctypes.CDLL("libX11.so.6")
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XInternAtom.restype = ctypes.c_ulong
        lib.XGetWindowProperty.restype = ctypes.c_int
        display = lib.XOpenDisplay(None)
        if not display:
            self.skipTest("XOpenDisplay failed")
        try:
            root = lib.XDefaultRootWindow(ctypes.c_void_p(display))
            atom = lib.XInternAtom(ctypes.c_void_p(display),
                                   b"_NET_ACTIVE_WINDOW", 0)
            actual_type = ctypes.c_ulong()
            actual_format = ctypes.c_int()
            nitems = ctypes.c_ulong()
            bytes_after = ctypes.c_ulong()
            prop = ctypes.c_void_p()
            status = lib.XGetWindowProperty(
                ctypes.c_void_p(display), ctypes.c_ulong(root),
                ctypes.c_ulong(atom), 0, 1, 0, 0,
                ctypes.byref(actual_type), ctypes.byref(actual_format),
                ctypes.byref(nitems), ctypes.byref(bytes_after),
                ctypes.byref(prop))
            if status != 0 or not prop.value:
                raw = None
            else:
                raw = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))[0]
                lib.XFree(prop)
            connection = FakeConnection(active=raw)
            result = observer.observe(connection, requested=raw or 0)
            self.assertIn(result.state, observer.STATES)
        finally:
            lib.XCloseDisplay(ctypes.c_void_p(display))


if __name__ == "__main__":
    unittest.main()
