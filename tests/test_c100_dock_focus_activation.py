"""Source contracts for dock focus actuation in the compiled Classic shell.

Defect (#1084): clicking a dock tile for an app that is already running
resolved the intent FOCUS and then dropped it, because Classic had no focus
backend. The common desktop gesture -- click the app you already have open and
have it come forward -- did nothing.

This branch contributed the actuation. It is now carried by the merged surface
#1114 landed: the FOCUS intent goes through ``reportDockFocus()``, which either
logs ``focused`` and sends one ``_NET_ACTIVE_WINDOW`` request, or names its
refusal on ``DockDisclosure`` -- the ONE card every dock tile answers on. There
is no launcher footer in any dock bridge and no second refusal surface.

What this module proves, and what it does not
---------------------------------------------
PROVEN (source contracts over the exact bytes the Qt build compiles):

* one intent gate still decides FOCUS / LAUNCH / REJECT / IGNORE, unchanged;
* liveness is tested first and absolutely: a running tile is raised by every
  application bridge, never launched a second time, and a stopped tile never
  reaches the raise path;
* a FOCUS click asks the window system to raise the one live window id the
  trusted snapshot publishes for that app;
* an uninstalled app, an untrusted snapshot and a hostile id never reach the
  raiser at all;
* a request that cannot be sent is a named refusal on the dock card, and the
  pre-existing disclosure sentence is still shown;
* the compiled self-test fixture carries a recording raiser that exercises all
  of the above without a display.

NOT PROVEN, and deliberately not claimed:

* NOT_RUN: no Qt build and no X11/Wayland display exist on the machine that
  ran these tests, so ``raise()``/``requestActivate()`` were never executed and
  no window was observed coming forward. ``_NET_ACTIVE_WINDOW`` read-back is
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

# The bridges whose intent comes from WindowActivationState and can answer
# FOCUS. Files, Browser and Mail keep their own adapter; Music shares the
# intent gate.
FOCUS_BRIDGES = (
    "FilesDockLaunchBridge",
    "BrowserDockLaunchBridge",
    "MailDockLaunchBridge",
    "IntentDockBridge",
)

# The application adapters #1114 landed without an intent gate. Liveness still
# has to be tested first here, so a running Calendar/Photos/Terminal is raised
# instead of started twice.
LIVENESS_BRIDGES = (
    "RemainingDockLaunchBridge",
    "TerminalDockLaunchBridge",
)

ALL_APP_BRIDGES = FOCUS_BRIDGES + LIVENESS_BRIDGES

# A dock bridge reaches its launch through the launcher's outcome (the bool
# could not tell an accepted request from a started process) or, for the
# Terminal tile, through the probe that spawns the child itself.
LAUNCH_ATTEMPT_ANCHORS = (
    "m_launcher.launchOutcome(name)",
    "m_launcher.launch(name)",
    "m_backend.open()",
)


from tests.subtest_tables_support import assert_rows
def first_launch_attempt(body: str) -> int:
    """Offset of the first launch attempt in a bridge body; fails closed."""
    found = [body.index(anchor) for anchor in LAUNCH_ATTEMPT_ANCHORS
             if anchor in body]
    if not found:
        raise AssertionError("bridge has no launch attempt at all")
    return min(found)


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
        cls.base_raiser = class_body(cls.cpp, "ForeignWindowRaiser")
        cls.report = function_body(
            cls.cpp, "static bool reportDockFocus(WindowActivationState &state,")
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
        # Wayland has no client-addressable foreign surface; refusing is the
        # honest answer rather than a silent no-op.
        # The gate is a capability the caller can ask about, so the refusal is
        # named "unsupported" instead of being reported as a failed raise.
        assert_rows(self, (
            ("line 156", self.assertIn, lambda: 'QStringLiteral("xcb")', lambda: self.raiser),
            ("line 157", self.assertIn, lambda: 'QGuiApplication::platformName()', lambda: self.raiser),
            ("line 160", self.assertIn, lambda: 'org.freedesktop.portal.Activation', lambda: self.raiser),
            ("line 163", self.assertIn, lambda: 'bool supported() const override', lambda: self.raiser),
            ("line 164", self.assertIn, lambda: 'bool supported() const', lambda: self.base_raiser),
        ))

    def test_raise_never_invents_a_window_id(self):
        gate = self.raiser.index("if (windowId < 1")
        call = self.raiser.index("QWindow::fromWinId")
        self.assertLess(gate, call)

    def test_source_contract_rows_are_preserved(self):
        # Folded from 3 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_raise_reports_a_refused_wrapper_as_failure"):
            # fromWinId returns null with no display; that must be a failure, not
            # a success path that claims the window was raised.
            assert_rows(self, (
                ("line 174", self.assertIn, lambda: 'if (!foreign)', lambda: self.raiser),
                ("line 175", self.assertIn, lambda: 'return false;  // no display', lambda: self.raiser),
            ))
        with self.subTest(case="test_ownership_evidence_is_the_gio_launch"):
            # The app is a separate process, which is why its window is foreign.
            assert_rows(self, (
                ("line 383", self.assertIn, lambda: 'g_app_info_launch(', lambda: self.launcher),
                ("line 384", self.assertIn, lambda: 'g_app_info_launch_uris(', lambda: self.launcher),
            ))
        with self.subTest(case="test_old_focus_disclosure_assertion_is_preserved"):
            # The pre-existing fixture case (running, active, no registry) still
            # demands the disclosure; it was not silently deleted to make the new
            # path pass.
            assert_rows(self, (
                ("line 462", self.assertIn, lambda: 'WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: focus disclosed', lambda: self.cpp),
                ("line 464", self.assertIn, lambda: 'focus=raised no_window=disclosed', lambda: self.cpp),
            ))

    def test_the_activation_request_is_pager_sourced(self):
        # Qt's requestActivate() sends _NET_ACTIVE_WINDOW with source
        # indication 1 (application), which KWin's focus-stealing prevention
        # may decline for a window the requestor does not own. The click is a
        # user action, so the message is sent with source 2 (pager).
        self.assertIn("canopyActivateWindowPaged(quint32(windowId))",
                      self.raiser)
        start = self.cpp.index(
            "static bool canopyActivateWindowPaged(quint32 windowId)\n{",
            self.cpp.index("}  // namespace canopy_x11"))
        body = self.cpp[start:self.cpp.index("\n}\n", start)]
        # The send is a request on Qt's own connection: no second X
        # connection and no helper process is opened for it.
        assert_rows(self, (
            ("line 188", self.assertIn, lambda: '"_NET_ACTIVE_WINDOW"', lambda: body),
            ("line 189", self.assertIn, lambda: 'event.data32[0] = 2;', lambda: body),
            ("line 190", self.assertIn, lambda: 'canopy_x11::kClientMessage', lambda: body),
            ("line 191", self.assertIn, lambda: 'xcb_send_event', lambda: body),
            ("line 194", self.assertIn, lambda: 'QX11Application', lambda: body),
            ("line 195", self.assertNotIn, lambda: 'QProcess', lambda: body),
        ))

    def test_success_is_logged_as_requested_never_observed(self):
        # The companion line is the fold's, and the bridge only gives it a
        # severity. `requested`, never `focused now`; the probe pins its text.
        self.assertIn("logDockCompanion(decision)", self.report)
        for overclaim in ("focus granted", "window raised:", "FOCUS_CONFIRMED"):
            with self.subTest(overclaim=overclaim):
                self.assertNotIn(overclaim, self.cpp)

    # -- the four #1084 decisions -----------------------------------------

    def test_focus_click_calls_the_raiser_for_the_running_app(self):
        focus = self.report.index('if (intent != QStringLiteral("FOCUS"))')
        backend = self.report.index("raiser->supported()")
        lookup = self.report.index("state.liveWindowFor(name)")
        raise_call = self.report.index("raiser->requestRaise(windowId)")
        assert_rows(self, (
            ("line 212", self.assertLess, lambda: focus, lambda: backend),
            ("line 213", self.assertLess, lambda: backend, lambda: lookup),
            ("line 214", self.assertLess, lambda: lookup, lambda: raise_call),
        ))

    def test_focused_is_logged_only_after_an_accepted_raise(self):
        raise_call = self.report.index("raiser->requestRaise(windowId)")
        # The read-back is taken after the accepted raise and rides beside the
        # focused decision on the same line (detail passed to logDockDecision).
        focused = self.report.index("logDockDecision(decision, observedDetail)")
        # The raise path never produces the launch token; the two are exclusive.
        assert_rows(self, (
            ("line 219", self.assertLess, lambda: raise_call, lambda: focused),
            ("line 221", self.assertNotIn, lambda: 'QStringLiteral("launched")', lambda: self.report),
        ))

    def test_the_order_of_the_gates_is_the_documented_one(self):
        # backend -> address -> request result, in the fold the bridge asks. A
        # missing address must not be reported as a failed request, and neither
        # as a launch.
        owner = function_body(
            (CLASSIC / "DockActivationMirror.cpp").read_text(encoding="utf-8"),
            "bool focusOutcome(")
        self.assertEqual(
            [owner.index(gate) for gate in ("UnsupportedBackend", "addressableWindow(", "Facts::Raise::Refused")],
            sorted(owner.index(gate) for gate in ("UnsupportedBackend", "addressableWindow(", "Facts::Raise::Refused")))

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
        assert_rows(self, (
            ("line 244", self.assertLess, lambda: running_guard, lambda: focus_return),
            ("line 245", self.assertLess, lambda: focus_return, lambda: launch_guard),
        ))

    def test_no_raise_for_an_untrusted_snapshot(self):
        resolve = method_body(
            self.state_cpp,
            "QString WindowActivationState::resolveActivation(")
        assert_rows(self, (
            ("line 251", self.assertIn, lambda: 'if (!m_trusted || !isApprovedDockName(appId)', lambda: resolve),
            ("line 252", self.assertIn, lambda: 'return QStringLiteral("REJECT");', lambda: resolve),
        ))
        # And the raise lives behind the FOCUS check inside reportDockFocus:
        # no caller can reach requestRaise with another intent.
        focus = self.report.index('if (intent != QStringLiteral("FOCUS"))')
        raise_call = self.report.index("requestRaise")
        self.assertLess(focus, raise_call)

    def test_intent_table_is_unchanged(self):
        resolve = method_body(
            self.state_cpp,
            "QString WindowActivationState::resolveActivation(")
        for intent in ("FOCUS", "LAUNCH", "REJECT", "IGNORE"):
            with self.subTest(intent=intent):
                self.assertIn('QStringLiteral("%s")' % intent, resolve)
        for bridge in FOCUS_BRIDGES:
            with self.subTest(bridge=bridge):
                body = class_body(self.cpp, bridge)
                self.assertIn('name, QStringLiteral("Canopy"))', body)

    def test_every_focus_capable_tile_shares_the_same_tail(self):
        for bridge in FOCUS_BRIDGES:
            with self.subTest(bridge=bridge):
                body = class_body(self.cpp, bridge)
                # reportDockFocus now also carries the launcher, so the card can
                # name the launcher's own answer instead of a boolean guess.
                self.assertIn(
                    "reportDockFocus(m_state, m_launcher, m_raiser, "
                    "m_activeObserver, m_disclosure, name, intent)",
                    body)
        for tag in ("CANOPY_FILES_DOCK_INTENT_REFUSED",
                    "CANOPY_BROWSER_DOCK_INTENT_REFUSED",
                    "CANOPY_MAIL_DOCK_INTENT_REFUSED",
                    "CANOPY_INTENT_DOCK_REFUSED"):
            with self.subTest(tag=tag):
                self.assertIn(tag, self.cpp)

    # -- liveness before launch, absolutely --------------------------------

    def test_a_running_app_is_never_launched_by_any_application_bridge(self):
        for bridge in LIVENESS_BRIDGES:
            with self.subTest(bridge=bridge):
                body = class_body(self.cpp, bridge)
                running = body.index("if (m_state.isRunning(name))")
                focus = body.index("reportDockFocus(")
                launch = first_launch_attempt(body)
                # The liveness block comes first, it returns, and the launch
                # path is after it -- so a running tile can never reach it.
                self.assertLess(running, focus)
                self.assertLess(focus, launch)
                self.assertIn("return;", body[running:launch])

    def test_the_intent_gate_is_asked_before_any_launch(self):
        for bridge in FOCUS_BRIDGES:
            with self.subTest(bridge=bridge):
                body = class_body(self.cpp, bridge)
                self.assertLess(body.index("resolveActivation("),
                                first_launch_attempt(body))

    def test_a_stopped_app_can_never_reach_the_raise_path(self):
        # reportDockFocus() returns before sending anything unless the intent
        # is exactly FOCUS, and FOCUS is only produced from live evidence.
        self.assertIn('if (intent != QStringLiteral("FOCUS"))\n        return false;',
                      self.report)

    # -- disclosure --------------------------------------------------------

    def test_original_disclosure_sentence_is_retained(self):
        # The sentence is still shown; it now lives in the one pure table the
        # shell delegates to, so the compiled arms and the offline truth table
        # cannot drift.
        refusal = function_body(
            self.cpp, "static QString activationRefusal(const WindowActivationState &state,")
        self.assertIn("DockRefusalText::activationRefusal", refusal)
        composer = (CLASSIC / "DockRefusalText.cpp").read_text(encoding="utf-8")
        self.assertIn("is running; focus is unavailable", composer)

    def test_unactuated_focus_still_discloses_on_the_one_card(self):
        # The three causes a raise can fail with are the fold's; the bridge shows
        # the sentence the fold earned on the one card, in one place.
        for cause in ("unsupported-backend", "no-live-window", "request-refused"):
            with self.subTest(cause=cause):
                self.assertIn('return "%s";' % cause,
                              (CLASSIC / "DockActivationMirror.cpp").read_text(
                                  encoding="utf-8"))
        assert_rows(self, (
            ("line 335", self.assertIn, lambda: 'disclosure->show(QString::fromStdString(decision.sentence))', lambda: self.report),
            ("line 338", self.assertEqual, lambda: self.report.count('disclosure->show('), lambda: 1),
        ))

    def test_a_sent_request_opens_no_card(self):
        # The one branch that does not disclose is the accepted raise.
        sent = self.report.rindex("logDockCompanion(decision);")
        self.assertNotIn("disclosure->show(", self.report[sent:])

    def test_no_dock_bridge_uses_the_launcher_footer(self):
        for bridge in ALL_APP_BRIDGES:
            with self.subTest(bridge=bridge):
                body = class_body(self.cpp, bridge)
                self.assertNotIn('setProperty("selectionMessage"', body)
                self.assertNotIn('"openLauncher"', body)
                self.assertIn("m_disclosure->show(", body)
        # Exactly one selectionMessage write is left: the launcher's own.
        self.assertEqual(self.cpp.count('setProperty("selectionMessage"'), 1)

    # -- addressing --------------------------------------------------------

    def test_live_window_requires_a_trusted_registry(self):
        body = method_body(
            self.state_cpp, "int WindowActivationState::liveWindowFor(")
        assert_rows(self, (
            ("line 360", self.assertIn, lambda: 'if (!m_trusted || !m_hasRegistry || !isApprovedDockName(appId))', lambda: body),
            ("line 362", self.assertIn, lambda: 'return 0;', lambda: body),
        ))

    def test_live_window_source_contracts(self):
        body = method_body(
            self.state_cpp, "int WindowActivationState::liveWindowFor(")
        # The two original scenarios keep their own labels; the shared source
        # read is performed once because both assert against the same body.
        with self.subTest(case="test_live_window_requires_the_owner_to_match"):
            self.assertIn("if (it->owner != appId)", body)
        with self.subTest(case="test_live_window_selection_is_deterministic"):
            self.assertIn("if (lowest == 0 || it->windowId < lowest)", body)

    def test_state_still_never_actuates(self):
        # The decision class must not grow a window handler.
        for forbidden in ("QWindow", "requestActivate", "raise()", "QProcess"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.state_cpp)
                self.assertNotIn(forbidden, self.state_h)

    def test_shell_owns_only_its_own_root_window(self):
        assert_rows(self, (
            ("line 387", self.assertIn, lambda: 'QQmlApplicationEngine engine;', lambda: self.cpp),
            ("line 388", self.assertEqual, lambda: self.cpp.count('qobject_cast<QQuickWindow *>(engine.rootObjects()'), lambda: 1),
            ("line 390", self.assertNotIn, lambda: 'QQuickWindow(', lambda: self.cpp),
        ))

    # -- no new helper process, no new dependency --------------------------

    def test_no_helper_binary_is_spawned(self):
        # The activation path starts no process. `main.cpp` has held one child
        # since #1104 -- the read-only `canopy-status probe` -- so the file-wide
        # claim is stated exactly: every `QProcess` token belongs to that one
        # reader, and no spawn primitive appears anywhere in the file.
        for forbidden in ("xdotool", "wmctrl", "system(", "popen(",
                          "startDetached", "startCommand"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.cpp)
        start = self.cpp.index("static CanopyProbeOutcome readCanopyStatusDocument")
        end = self.cpp.index("// Read-only host status backend", start)
        outside = (self.cpp[:start] + self.cpp[end:]).replace(
            "#include <QProcess>", "", 1)
        self.assertNotIn("QProcess", outside,
                         "the status probe child is the only QProcess in main.cpp")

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

    def test_compiled_fixture_markers(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_compiled_fixture_proves_an_unsupported_backend_refuses"):
            fixture = self.fixture
            for marker in ("recording.available = false;",
                           "recording.calls != callsBeforeUnsupported",
                           "SELF_TEST_PASS: unsupported backend refuses by name"):
                with self.subTest(marker=marker):
                    self.assertIn(marker, fixture)
        with self.subTest(case="test_compiled_fixture_reports_an_activation_failure"):
            fixture = self.fixture
            for marker in ("recording.succeed = false;",
                           "DOCK_FOCUS_FIXTURE_FAIL: raise failure not reported",
                           '"is running; focus is unavailable"'):
                with self.subTest(marker=marker):
                    self.assertIn(marker, fixture)

    def test_compiled_fixture_keeps_the_disclosure_for_an_unaddressable_window(self):
        fixture = self.fixture
        # A successful raise must NOT open the card (the window moving forward
        # is the feedback), and the card is read through DockDisclosure.
        assert_rows(self, (
            ("line 449", self.assertIn, lambda: 'SELF_TEST_PASS: no live window keeps the focus disclosure', lambda: fixture),
            ("line 453", self.assertIn, lambda: 'DOCK_FOCUS_FIXTURE_FAIL: successful raise disclosed', lambda: fixture),
            ("line 455", self.assertIn, lambda: 'dockDisclosure.isOpen()', lambda: fixture),
            ("line 456", self.assertNotIn, lambda: 'status->property("text")', lambda: fixture),
        ))

if __name__ == "__main__":
    unittest.main()
