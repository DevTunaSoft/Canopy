"""Source contracts for dock focus actuation in the compiled Classic shell.

Defect (#1084): clicking a dock tile for an app that is already running
resolved the intent FOCUS and then dropped it, because Classic had no focus
backend. The common desktop gesture -- click the app you already have open and
have it come forward -- did nothing.

What this module proves, and what it does not
---------------------------------------------
PROVEN (source contracts over the exact bytes the Qt build compiles):

* one intent gate still decides FOCUS / LAUNCH / REJECT / IGNORE, unchanged;
* a FOCUS click asks the window system to raise the one live window id the
  trusted snapshot publishes for that app;
* an uninstalled app, an untrusted snapshot and a hostile id never reach the
  raiser at all;
* a request that cannot be sent is reported, and the pre-existing disclosure
  sentence is still shown;
* the compiled self-test fixture carries a recording raiser that exercises all
  of the above without a display.

NOT PROVEN, and deliberately not claimed:

* NOT_RUN: no Qt build and no X11/Wayland display exist on the machine that
  ran these tests, so `raise()`/`requestActivate()` were never executed and no
  window was observed coming forward. `_NET_ACTIVE_WINDOW` read-back is
  described in the source comment as the verification a host adapter still
  owes; it is not asserted here.
* SYNTHETIC: every assertion below reads source text. Nothing here measures
  latency, pixels, screen-reader output or window-manager behaviour.
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"
STATE_H = CLASSIC / "WindowActivationState.h"
STATE_CPP = CLASSIC / "WindowActivationState.cpp"
LAUNCHER = CLASSIC / "SystemAppLauncher.cpp"

BRIDGES = (
    "FilesDockLaunchBridge",
    "BrowserDockLaunchBridge",
    "MailDockLaunchBridge",
    "IntentDockBridge",
)


def _block(text: str, start: int) -> str:
    """Return the brace-balanced block that starts at or after `start`."""
    open_at = text.index("{", start)
    depth = 0
    for index in range(open_at, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_at:index + 1]
    raise AssertionError("unbalanced block")


def class_body(text: str, name: str) -> str:
    marker = "class " + name
    return _block(text, text.index(marker))


def function_body(text: str, signature: str) -> str:
    """Block of the first *definition* of `signature` (declarations skipped)."""
    pos = 0
    while True:
        start = text.find(signature, pos)
        if start < 0:
            raise AssertionError("signature not found: " + signature)
        brace = text.find("{", start)
        semi = text.find(";", start)
        if brace != -1 and (semi == -1 or brace < semi):
            return _block(text, start)
        pos = (semi + 1) if semi != -1 else (start + 1)


def method_body(text: str, signature: str) -> str:
    return _block(text, text.index(signature))


class DockFocusActuationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN.read_text(encoding="utf-8")
        cls.state_h = STATE_H.read_text(encoding="utf-8")
        cls.state_cpp = STATE_CPP.read_text(encoding="utf-8")
        cls.launcher = LAUNCHER.read_text(encoding="utf-8")
        cls.raiser = class_body(cls.cpp, "X11ForeignWindowRaiser")
        cls.report = function_body(
            cls.cpp, "static void reportDockIntent(WindowActivationState &state,")
        cls.fixture = _block(cls.cpp, cls.cpp.index("if (activationFixture)"))

    # -- the mechanism -----------------------------------------------------

    def test_raise_uses_a_foreign_window_wrapper_not_a_shell_window(self):
        # The app window belongs to another process, so the only Qt handle is
        # QWindow::fromWinId on the published id.
        for marker in ("QWindow::fromWinId(static_cast<WId>(windowId))",
                       "foreign->raise();",
                       "foreign->requestActivate();",
                       "delete foreign;"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.raiser)

    def test_raise_is_gated_on_the_x11_backend(self):
        self.assertIn('QStringLiteral("xcb")', self.raiser)
        self.assertIn("QGuiApplication::platformName()", self.raiser)
        # Wayland has no client-addressable foreign surface; refusing is the
        # honest answer rather than a silent no-op.
        self.assertIn("org.freedesktop.portal.Activation", self.raiser)

    def test_raise_never_invents_a_window_id(self):
        gate = self.raiser.index("if (windowId < 1)")
        call = self.raiser.index("QWindow::fromWinId")
        self.assertLess(gate, call)

    def test_raise_reports_a_refused_wrapper_as_failure(self):
        # fromWinId returns null with no display; that must be a failure, not
        # a success path that claims the window was raised.
        self.assertIn("if (!foreign)", self.raiser)
        self.assertIn("return false;  // no display", self.raiser)

    def test_success_is_logged_as_requested_never_observed(self):
        self.assertIn('"CANOPY_DOCK_FOCUS_RAISE_REQUESTED"', self.report)
        for overclaim in ("focus granted", "window raised:", "FOCUS_CONFIRMED"):
            with self.subTest(overclaim=overclaim):
                self.assertNotIn(overclaim, self.cpp)

    # -- the four #1084 decisions -----------------------------------------

    def test_focus_click_calls_the_raiser_for_the_running_app(self):
        focus = self.report.index('if (intent == QStringLiteral("FOCUS"))')
        lookup = self.report.index("state.liveWindowFor(name)")
        raise_call = self.report.index("raiser->requestRaise(windowId)")
        self.assertLess(focus, lookup)
        self.assertLess(lookup, raise_call)

    def test_no_raise_for_an_uninstalled_app(self):
        # FOCUS is reachable only when the app is running; an uninstalled app
        # resolves REJECT (or LAUNCH when installed), so the raiser is never
        # reached. This is enforced in the decision layer, not the bridge.
        resolve = method_body(
            self.state_cpp,
            "QString WindowActivationState::resolveActivation(")
        running_guard = resolve.index("if (isRunning(appId))")
        focus_return = resolve.index('return authorized(originApp, appId) ? QStringLiteral("FOCUS")')
        launch_guard = resolve.index("if (m_installed.contains(appId) && m_launcherEnabled)")
        self.assertLess(running_guard, focus_return)
        self.assertLess(focus_return, launch_guard)

    def test_no_raise_for_an_untrusted_snapshot(self):
        resolve = method_body(
            self.state_cpp,
            "QString WindowActivationState::resolveActivation(")
        self.assertIn("if (!m_trusted || !isApprovedDockName(appId)", resolve)
        self.assertIn('return QStringLiteral("REJECT");', resolve)
        # And the bridge raises only inside the FOCUS branch.
        focus = self.report.index('if (intent == QStringLiteral("FOCUS"))')
        raise_call = self.report.index("requestRaise")
        reject_tail = self.report.index("showActivationStatus(status, activationRefusal(")
        self.assertLess(focus, raise_call)
        self.assertLess(raise_call, reject_tail)

    def test_intent_table_is_unchanged(self):
        resolve = method_body(
            self.state_cpp,
            "QString WindowActivationState::resolveActivation(")
        for intent in ("FOCUS", "LAUNCH", "REJECT", "IGNORE"):
            with self.subTest(intent=intent):
                self.assertIn('QStringLiteral("%s")' % intent, resolve)
        for bridge in BRIDGES:
            with self.subTest(bridge=bridge):
                body = class_body(self.cpp, bridge)
                self.assertIn('name, QStringLiteral("Canopy"))', body)

    def test_every_focus_capable_tile_shares_the_same_tail(self):
        for tag in ("CANOPY_FILES_DOCK_INTENT_REFUSED",
                    "CANOPY_BROWSER_DOCK_INTENT_REFUSED",
                    "CANOPY_MAIL_DOCK_INTENT_REFUSED",
                    "CANOPY_INTENT_DOCK_REFUSED"):
            with self.subTest(tag=tag):
                self.assertIn("reportDockIntent(m_state, m_raiser, m_status, name, intent,",
                              self.cpp)
                self.assertIn(tag, self.cpp)
        self.assertEqual(self.cpp.count("reportDockIntent(m_state, m_raiser, m_status, name, intent,"),
                         4)

    # -- disclosure --------------------------------------------------------

    def test_original_disclosure_sentence_is_retained(self):
        refusal = function_body(
            self.cpp, "static QString activationRefusal(const WindowActivationState &state,")
        self.assertIn("is running; focus is unavailable", refusal)

    def test_unactuated_focus_still_discloses_and_never_goes_silent(self):
        failure = self.report.index('"CANOPY_DOCK_FOCUS_RAISE_FAILED"')
        disclosure = self.report.index(
            "showActivationStatus(status, activationRefusal(state, name, intent));")
        self.assertLess(failure, disclosure)
        # Both the success path and every failure path return explicitly.
        self.assertEqual(self.report.count("return;"), 2)

    def test_failure_reason_names_the_cause(self):
        self.assertIn('QStringLiteral("no-live-window")', self.report)
        self.assertIn('QStringLiteral("request-refused")', self.report)

    # -- addressing --------------------------------------------------------

    def test_live_window_requires_a_trusted_registry(self):
        body = method_body(
            self.state_cpp, "int WindowActivationState::liveWindowFor(")
        self.assertIn("if (!m_trusted || !m_hasRegistry || !isApprovedDockName(appId))",
                      body)
        self.assertIn("return 0;", body)

    def test_live_window_requires_the_owner_to_match(self):
        body = method_body(
            self.state_cpp, "int WindowActivationState::liveWindowFor(")
        self.assertIn("if (it->owner != appId)", body)

    def test_live_window_selection_is_deterministic(self):
        body = method_body(
            self.state_cpp, "int WindowActivationState::liveWindowFor(")
        self.assertIn("if (lowest == 0 || it->windowId < lowest)", body)

    def test_state_still_never_actuates(self):
        # The decision class must not grow a window handler.
        for forbidden in ("QWindow", "requestActivate", "raise()", "QProcess"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.state_cpp)
                self.assertNotIn(forbidden, self.state_h)

    def test_ownership_evidence_is_the_gio_launch(self):
        # The app is a separate process, which is why its window is foreign.
        self.assertIn("g_app_info_launch(", self.launcher)
        self.assertIn("g_app_info_launch_uris(", self.launcher)

    def test_shell_owns_only_its_own_root_window(self):
        self.assertIn("QQmlApplicationEngine engine;", self.cpp)
        self.assertEqual(self.cpp.count("qobject_cast<QQuickWindow *>(engine.rootObjects()"),
                         1)
        self.assertNotIn("QQuickWindow(", self.cpp)

    # -- no new helper process, no new dependency --------------------------

    def test_no_helper_binary_is_spawned(self):
        for forbidden in ("QProcess", "xdotool", "wmctrl", "system(", "popen("):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.cpp)

    # -- compiled fixture (runs where Qt and a display exist) --------------

    def test_compiled_fixture_records_the_raise_for_a_running_app(self):
        fixture = self.fixture
        for marker in ("class RecordingRaiser final : public ForeignWindowRaiser",
                       "bool requestRaise(int windowId) override",
                       "recording.calls != 1 || recording.lastWindowId != 7",
                       '"windowRefs": [{"window_id": 7, "serial": 1, "owner": "Files"}]',
                       "SELF_TEST_PASS: running dock app raises its live window id"):
            with self.subTest(marker=marker):
                self.assertIn(marker, fixture)

    def test_compiled_fixture_proves_no_raise_for_uninstalled_and_untrusted(self):
        fixture = self.fixture
        for marker in ("recording.calls != callsBeforeUninstalled",
                       "SELF_TEST_PASS: uninstalled app never raises",
                       "recording.calls != callsBeforeUntrusted",
                       "SELF_TEST_PASS: untrusted id never raises"):
            with self.subTest(marker=marker):
                self.assertIn(marker, fixture)

    def test_compiled_fixture_reports_an_activation_failure(self):
        fixture = self.fixture
        for marker in ("recording.succeed = false;",
                       "DOCK_FOCUS_FIXTURE_FAIL: raise failure not reported",
                       '"is running; focus is unavailable"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, fixture)

    def test_compiled_fixture_keeps_the_disclosure_for_an_unaddressable_window(self):
        fixture = self.fixture
        self.assertIn("SELF_TEST_PASS: no live window keeps the focus disclosure",
                      fixture)
        # A successful raise must NOT open the footer (the window moving
        # forward is the feedback).
        self.assertIn('DOCK_FOCUS_FIXTURE_FAIL: successful raise disclosed',
                      fixture)

    def test_old_focus_disclosure_assertion_is_preserved(self):
        # The pre-existing fixture case (running, active, no registry) still
        # demands the disclosure; it was not silently deleted to make the new
        # path pass.
        self.assertIn('WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: focus disclosed',
                      self.cpp)
        self.assertIn("focus=raised no_window=disclosed", self.cpp)


if __name__ == "__main__":
    unittest.main()
