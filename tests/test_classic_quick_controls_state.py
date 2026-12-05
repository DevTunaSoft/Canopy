"""Fail-closed quick-controls regression tests.

These are pure-Python policy tests plus QML source contracts. They do not
compile Qt, instantiate a window, observe a real network/audio/power/session,
or perform any host action. See docs/classic-quick-controls-workstream.md.
"""
import ast
import json
import re
import unittest
from pathlib import Path

from canopy_features.reliability.lock_session_events import SessionState
from canopy_features.system.quick_controls_state import (
    ACTIONS,
    AVAILABLE,
    DISCLOSURES,
    DOMAINS,
    REASON_BRIDGE_DISABLED,
    REASON_INVALID_ACTION,
    REASON_INVALID_DOMAIN,
    REASON_NO_HOST_INTERFACE,
    REASON_OK,
    REASON_PRIVILEGED_HOST_CHANGE,
    Grant,
    HostInterfaces,
    Observation,
    QuickControlsState,
    QuickControlsStateError,
    empty_state,
    observation_from_session,
)

ROOT = Path(__file__).resolve().parents[1]
QML = (ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml").read_text(
    encoding="utf-8")
MAIN = (ROOT / "prototype" / "classic" / "main.cpp").read_text(
    encoding="utf-8")
MODEL_SOURCE = (ROOT / "canopy_features" / "system"
                / "quick_controls_state.py").read_text(encoding="utf-8")


def _backend_class(cpp):
    start = cpp.index("class QuickControlsHostStatusBackend final : public QObject")
    end = cpp.index("\n};\n", start)
    return cpp[start:end]


HOST_STATUS_BACKEND = _backend_class(MAIN)


class DefaultFailClosedTests(unittest.TestCase):
    def test_empty_state_has_four_known_domains(self):
        self.assertEqual(DOMAINS, ("network", "audio", "power", "session"))
        snapshot = empty_state().snapshot()
        self.assertEqual(tuple(snapshot), DOMAINS)
        for domain, view in snapshot.items():
            with self.subTest(domain=domain):
                self.assertEqual(view.status, "unknown")
                self.assertFalse(view.observed)
                self.assertEqual(view.source, "none")
                self.assertEqual(view.availability, "UNAVAILABLE")
                self.assertFalse(view.control.allowed)
                self.assertFalse(view.settings.allowed)

    def test_empty_state_control_reasons_are_stable(self):
        state = empty_state()
        self.assertEqual(state.view("network").control.reason,
                         REASON_NO_HOST_INTERFACE)
        for domain in ("power", "session"):
            with self.subTest(domain=domain):
                self.assertEqual(state.view(domain).control.reason,
                                 REASON_PRIVILEGED_HOST_CHANGE)

    def test_unknown_domain_and_action_fail_closed_without_raising(self):
        state = empty_state()
        self.assertEqual(state.view("bluetooth").domain, "unknown")
        self.assertEqual(state.view(7).control.reason, REASON_INVALID_DOMAIN)
        self.assertEqual(state.decide("network", "reboot").reason,
                         REASON_INVALID_ACTION)
        self.assertEqual(state.decide(["network"], "toggle_wifi").reason,
                         REASON_INVALID_DOMAIN)
        self.assertEqual(state.decide("network", None).reason,
                         REASON_INVALID_ACTION)

    def test_disclosures_are_fixed_and_never_echo_caller_text(self):
        for reason, text in DISCLOSURES.items():
            with self.subTest(reason=reason):
                self.assertIsInstance(text, str)
                if reason == REASON_OK:
                    self.assertEqual(text, "Available")
                else:
                    self.assertIn("Unavailable", text)
                state = empty_state()
                self.assertEqual(state.decide("network", "bogus").disclosure,
                                 DISCLOSURES[REASON_INVALID_ACTION])
        self.assertNotIn("<script>", json.dumps(
            empty_state().to_dict(), ensure_ascii=True))

    def test_to_dict_is_json_serializable_bounded_and_frozen_at_source(self):
        payload = empty_state().to_dict()
        self.assertEqual(len(payload), 4)
        self.assertEqual(set(payload), set(DOMAINS))
        self.assertLess(len(json.dumps(payload, ensure_ascii=True)), 8192)
        self.assertIsInstance(payload["network"]["control"]["allowed"], bool)
        with self.assertRaises(TypeError):
            empty_state().snapshot()["network"] = None


class ObservationTests(unittest.TestCase):
    def test_valid_status_tokens_for_each_domain(self):
        state = QuickControlsState(observations=(
            Observation("network", "connected"),
            Observation("audio", "muted"),
            Observation("power", "discharging"),
            Observation("session", "locked", "host-events"),
        ))
        self.assertEqual(state.view("network").status_label, "Connected")
        self.assertEqual(state.view("audio").status_label, "Muted")
        self.assertEqual(state.view("power").status_label, "On battery")
        self.assertEqual(state.view("session").status_label, "Locked")
        self.assertEqual(state.view("session").source, "host-events")
        self.assertTrue(all(view.observed for view in state.snapshot().values()))

    def test_unknown_status_token_is_rejected(self):
        with self.assertRaises(QuickControlsStateError):
            Observation("network", "connected-to-mars")

    def test_wrong_types_are_rejected(self):
        for args in (("network", 1), (7, "connected"), (None, "connected")):
            with self.subTest(args=args), self.assertRaises(QuickControlsStateError):
                Observation(*args)
        with self.assertRaises(QuickControlsStateError):
            Observation("session", "locked", 123)
        with self.assertRaises(QuickControlsStateError):
            Observation("session", "locked", "bad source")

    def test_oversized_and_non_ascii_sources_are_rejected(self):
        with self.assertRaises(QuickControlsStateError):
            Observation("audio", "muted", "s" * 65)
        with self.assertRaises(QuickControlsStateError):
            Observation("audio", "muted", "hôst")

    def test_duplicate_domain_observation_is_rejected(self):
        with self.assertRaises(QuickControlsStateError):
            QuickControlsState(observations=(
                Observation("network", "connected"),
                Observation("network", "disconnected"),
            ))

    def test_wrong_observation_container_is_rejected(self):
        for value in (None, {}, iter(()), 7):
            with self.subTest(value=value), self.assertRaises(QuickControlsStateError):
                QuickControlsState(observations=value)
        with self.assertRaises(QuickControlsStateError):
            QuickControlsState(observations=(("network", "connected"),))

    def test_observe_returns_new_state_without_mutating_original(self):
        before = empty_state()
        after = before.observe(Observation("audio", "unmuted"))
        self.assertFalse(before.view("audio").observed)
        self.assertTrue(after.view("audio").observed)
        replaced = after.observe(Observation("audio", "muted"))
        self.assertEqual(replaced.view("audio").status, "muted")
        self.assertEqual(after.view("audio").status, "unmuted")

    def test_session_state_reuses_existing_lock_session_contract(self):
        self.assertEqual(observation_from_session(
            SessionState(False, True)).status, "locked")
        self.assertEqual(observation_from_session(
            SessionState(True, True)).status, "suspended")
        self.assertEqual(observation_from_session(
            SessionState(False, False)).status, "active")
        with self.assertRaises(QuickControlsStateError):
            observation_from_session({"suspended": False, "locked": False})
        with self.assertRaises(ValueError):
            SessionState(True, False)


class GrantAndBridgeTests(unittest.TestCase):
    def test_settings_bridge_is_the_only_action_available_by_default(self):
        state = QuickControlsState(
            interfaces=HostInterfaces(settings_bridge=True))
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                self.assertEqual(state.decide(domain, "open_settings").reason,
                                 REASON_OK)
                self.assertFalse(state.view(domain).control.allowed)

    def test_direct_control_needs_grant_and_matching_bridge(self):
        grant = Grant("network", frozenset({"toggle_wifi"}))
        denied = QuickControlsState(grants=(grant,))
        self.assertEqual(denied.view("network").control.reason,
                         REASON_BRIDGE_DISABLED)
        allowed = QuickControlsState(
            interfaces=HostInterfaces(network_control_bridge=True),
            grants=(grant,))
        self.assertTrue(allowed.view("network").control.allowed)
        self.assertFalse(allowed.view("audio").control.allowed)
        audio = QuickControlsState(
            interfaces=HostInterfaces(audio_control_bridge=True),
            grants=(Grant("audio", frozenset({"toggle_mute"})),))
        self.assertTrue(audio.view("audio").control.allowed)

    def test_privileged_actions_are_never_allowed(self):
        for domain, action in (("power", "suspend"), ("session", "lock")):
            with self.subTest(domain=domain):
                state = QuickControlsState(
                    interfaces=HostInterfaces(
                        settings_bridge=True,
                        network_control_bridge=True,
                        audio_control_bridge=True),
                    grants=(Grant(domain, frozenset({action})),))
                decision = state.decide(domain, action)
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.reason,
                                 REASON_PRIVILEGED_HOST_CHANGE)
                self.assertIn("privileged", decision.disclosure)

    def test_grant_validation_is_strict(self):
        with self.assertRaises(QuickControlsStateError):
            Grant("network", {"toggle_wifi"})
        with self.assertRaises(QuickControlsStateError):
            Grant("network", frozenset({"reboot"}))
        with self.assertRaises(QuickControlsStateError):
            Grant("bluetooth", frozenset())
        with self.assertRaises(QuickControlsStateError):
            Grant("network", frozenset({7}))
        with self.assertRaises(QuickControlsStateError):
            QuickControlsState(grants=(Grant("audio", frozenset()),) * 2)

    def test_host_interfaces_require_exact_bools(self):
        for value in (1, "true", None):
            with self.subTest(value=value), self.assertRaises(QuickControlsStateError):
                HostInterfaces(settings_bridge=value)
        with self.assertRaises(QuickControlsStateError):
            QuickControlsState(interfaces={"settings_bridge": True})

    def test_no_service_process_or_privileged_api_in_policy(self):
        tree = ast.parse(MODEL_SOURCE)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for forbidden in ("subprocess", "socket", "os", "shutil", "asyncio",
                          "threading", "multiprocessing", "signal", "ctypes"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, imported)
        code_only = "\n".join(
            line for line in MODEL_SOURCE.splitlines()
            if not line.lstrip().startswith("#")
        )
        for forbidden in ("QProcess", "pkexec", "sudo ", "systemctl"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code_only)
        self.assertEqual(ACTIONS, frozenset({
            "open_settings", "toggle_wifi", "toggle_mute", "suspend", "lock"}))


class QmlOverlayContractTests(unittest.TestCase):
    def test_overlay_is_self_contained_and_fail_closed(self):
        self.assertIn('objectName: "canopyQuickControlsOverlay"', QML)
        self.assertIn('readonly property var domains: ["network", "audio", '
                      '"power", "session"]', QML)
        self.assertIn("property var controller: null", QML)
        self.assertIn("property var actionBridge: null", QML)
        self.assertIn('status: "unknown"', QML)
        self.assertIn('availability: ready ? "AVAILABLE" : "UNAVAILABLE"', QML)
        self.assertIn("Unknown — no host status", QML)
        self.assertIn("Unavailable — no host control interface", QML)
        self.assertIn("Unavailable — privileged host changes are not performed",
                      QML)
        self.assertIn("signal controlRequested(string domain, string action)", QML)
        self.assertIn("signal settingsLaunchFailed(string domain)", QML)

    def test_settings_use_existing_host_bridge_only(self):
        self.assertIn('typeof canopySystemLaunchEnabled !== "undefined"', QML)
        self.assertIn('typeof canopySystemLauncher !== "undefined"', QML)
        self.assertIn('canopySystemLauncher.canLaunch(settingsApp)', QML)
        self.assertIn('canopySystemLauncher.launch(settingsApp)', QML)
        for forbidden in ("Qt.createQmlObject", "Process {", "QProcess",
                          "NetworkRequest", "Timer {", "XmlHttp",
                          "Qt.openUrlExternally"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)

    def test_every_visible_control_has_a_named_action_or_disclosure(self):
        for name in ("canopyQuickControlRow", "canopyQuickStatus",
                     "canopyQuickDisclosure", "canopyQuickSettingsButton",
                     "canopyQuickControlButton", "canopyQuickControlsMessage"):
            with self.subTest(name=name):
                self.assertIn('objectName: "%s"' % name, QML)
        self.assertIn("enabled: quickControls.canOpenSettings(modelData)", QML)
        self.assertIn("enabled: quickControls.canControl(modelData)", QML)
        self.assertIn("Accessible.description: quickControls.disclosureFor(modelData)",
                      QML)
        self.assertIn("Keys.onEscapePressed: quickControls.closeControls()", QML)
        self.assertIn("function canControl(domain)", QML)
        self.assertIn("function canOpenSettings(domain)", QML)

    def test_python_and_qml_disclosures_agree(self):
        for reason in (REASON_NO_HOST_INTERFACE, REASON_BRIDGE_DISABLED,
                       REASON_PRIVILEGED_HOST_CHANGE, REASON_OK):
            with self.subTest(reason=reason):
                self.assertIn(DISCLOSURES[reason], QML)


# ---------------------------------------------------------------------------
# Explicit control state: available / pending / read-only / unavailable.
#
# The presentation state is a pure function of what a trusted host may supply:
# the observation token, whether a status was actually observed, and the
# bounded control reason. The reference implementation below is the contract
# the QML function implements; every case is enumerated, including a hostile
# non-string reason, and the QML reason table is parsed and compared to this
# module's source of truth.
#
# READ_ONLY is what a row paints when the host reported a status Classic may
# not change. It is not a fifth kind of denial: the badge reports the host's
# state and the denial stays on the control, so a live status can never be
# labelled UNAVAILABLE (PR #1012).
# ---------------------------------------------------------------------------
STATE_AVAILABLE = "available"
STATE_PENDING = "pending"
STATE_READ_ONLY = "read-only"
STATE_UNAVAILABLE = "unavailable"
STATE_LABELS = {
    STATE_AVAILABLE: "AVAILABLE",
    STATE_PENDING: "PENDING",
    STATE_READ_ONLY: "Read-only",
    STATE_UNAVAILABLE: "UNAVAILABLE",
}
# The exact QML expression each badge word is painted from. READ_ONLY paints
# the SettingsPanel marker property rather than a fresh literal: both panels
# must name the same host state with one word.
STATE_LABEL_EXPRESSIONS = {
    STATE_AVAILABLE: '"AVAILABLE"',
    STATE_PENDING: '"PENDING"',
    STATE_READ_ONLY: "readonlyMarker",
    STATE_UNAVAILABLE: '"UNAVAILABLE"',
}
STATE_BY_REASON = {
    REASON_OK: STATE_AVAILABLE,
    "no-host-observation": STATE_UNAVAILABLE,
    REASON_NO_HOST_INTERFACE: STATE_UNAVAILABLE,
    "capability-absent": STATE_UNAVAILABLE,
    "capability-denied": STATE_UNAVAILABLE,
    "no-capability-probe": STATE_UNAVAILABLE,
    "no-bounded-change": STATE_UNAVAILABLE,
    REASON_BRIDGE_DISABLED: STATE_UNAVAILABLE,
    REASON_PRIVILEGED_HOST_CHANGE: STATE_UNAVAILABLE,
    REASON_INVALID_DOMAIN: STATE_UNAVAILABLE,
    REASON_INVALID_ACTION: STATE_UNAVAILABLE,
    "invalid-grant": STATE_UNAVAILABLE,
}


def control_state(observed, reason, has_adapter):
    """Pure state mapping mirrored by QuickControlsOverlay.qml.

    AVAILABLE needs a host grant *and* an observation; PENDING means a status
    interface exists but has not answered; an observation the host actually
    made is READ_ONLY whatever the control's reason, because the row is
    describing the host and not the denial; everything else is UNAVAILABLE and
    keeps its reason. Never raises: a non-string or unlisted reason is never
    AVAILABLE, exactly as the QML table lookup degrades.
    """
    if isinstance(reason, str):
        if reason == REASON_OK:
            return STATE_AVAILABLE if observed is True else STATE_PENDING
        if has_adapter and observed is not True \
                and reason == "no-host-observation":
            return STATE_PENDING
    # The observation wins the badge before the reason table is read, so no
    # observed row can fall through to UNAVAILABLE.
    if observed is True:
        return STATE_READ_ONLY
    if not isinstance(reason, str):
        return STATE_UNAVAILABLE
    return STATE_BY_REASON.get(reason, STATE_UNAVAILABLE)


def qml_state_table(source):
    start = source.index("readonly property var stateByReason: ({")
    end = source.index("})", start)
    return dict(re.findall(r'"([a-z0-9-]+)":\s*"([a-z]+)"',
                           source[start:end]))


class ControlStateMappingTests(unittest.TestCase):
    def test_qml_reason_table_matches_the_host_reason_contract(self):
        self.assertEqual(qml_state_table(QML), STATE_BY_REASON)
        self.assertEqual(
            set(STATE_BY_REASON.values()),
            {STATE_AVAILABLE, STATE_UNAVAILABLE})

    def test_every_reason_and_input_combination_is_total(self):
        for reason, mapped in STATE_BY_REASON.items():
            for observed in (True, False):
                for has_adapter in (True, False):
                    if reason == REASON_OK:
                        expected = STATE_AVAILABLE if observed else STATE_PENDING
                    elif (has_adapter and not observed
                          and reason == "no-host-observation"):
                        expected = STATE_PENDING
                    elif observed:
                        # An observed status wins the badge over every denial.
                        expected = STATE_READ_ONLY
                    else:
                        expected = mapped
                    with self.subTest(reason=reason, observed=observed,
                                      has_adapter=has_adapter):
                        self.assertEqual(
                            control_state(observed, reason, has_adapter),
                            expected)

    def test_available_requires_both_a_grant_and_an_observation(self):
        self.assertEqual(control_state(False, REASON_OK, True), STATE_PENDING)
        self.assertEqual(control_state(True, REASON_OK, False),
                         STATE_AVAILABLE)

    def test_pending_needs_an_observation_interface(self):
        self.assertEqual(
            control_state(False, "no-host-observation", True), STATE_PENDING)
        self.assertEqual(
            control_state(False, "no-host-observation", False),
            STATE_UNAVAILABLE)

    def test_a_denied_control_never_becomes_available(self):
        for reason in (REASON_NO_HOST_INTERFACE, REASON_PRIVILEGED_HOST_CHANGE,
                       REASON_BRIDGE_DISABLED, "capability-denied"):
            for observed in (True, False):
                for has_adapter in (True, False):
                    state = control_state(observed, reason, has_adapter)
                    with self.subTest(reason=reason, observed=observed,
                                      has_adapter=has_adapter):
                        self.assertNotEqual(state, STATE_AVAILABLE)
                        # An observation only ever earns READ_ONLY: the badge
                        # reports what the host said, never a granted control.
                        self.assertEqual(
                            state,
                            STATE_READ_ONLY if observed else STATE_UNAVAILABLE)

    def test_hostile_reasons_fail_closed_without_raising(self):
        for reason in (None, 7, "", "reboot", ["ok"], {"ok": True}):
            for observed in (True, False):
                with self.subTest(reason=repr(reason), observed=observed):
                    state = control_state(observed, reason, True)
                    self.assertNotEqual(state, STATE_AVAILABLE)
                    self.assertEqual(
                        state,
                        STATE_READ_ONLY if observed else STATE_UNAVAILABLE)

    def test_labels_are_the_four_visible_state_words(self):
        self.assertIn("function stateLabel(state)", QML)
        for state, label in STATE_LABELS.items():
            expression = STATE_LABEL_EXPRESSIONS[state]
            qml_state = "state" + "".join(
                part.capitalize() for part in state.split("-"))
            with self.subTest(state=state):
                self.assertIn('case %s: return %s' % (qml_state, expression),
                              QML)
        # READ_ONLY and UNAVAILABLE are different words: an observed row must
        # never paint the badge that says nothing was observed.
        self.assertNotEqual(STATE_LABELS[STATE_READ_ONLY],
                            STATE_LABELS[STATE_UNAVAILABLE])

    def test_qml_mapping_is_the_same_pure_function(self):
        for marker in (
                "readonly property string stateAvailable: \"available\"",
                "readonly property string statePending: \"pending\"",
                "readonly property string stateReadOnly: \"read-only\"",
                "readonly property string stateUnavailable: \"unavailable\"",
                "function controlState(observed, reason, hasAdapter)",
                'if (reason === "ok")',
                "return observed === true ? stateAvailable : statePending",
                'if (hasAdapter && observed !== true '
                '&& reason === "no-host-observation")',
                "if (observed === true)\n            return stateReadOnly",
                "var mapped = stateByReason[reason]",
                "return mapped === undefined ? stateUnavailable : mapped",
                "function stateFor(domain)",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, QML)
        # The observation is decided before the reason table is consulted, so
        # no observed row can fall through to UNAVAILABLE.
        control = qml_function(
            QML, "controlState(observed, reason, hasAdapter)")
        self.assertLess(control.index("return stateReadOnly"),
                        control.index("var mapped = stateByReason[reason]"))
        # A control can only be enabled with a real host backend.
        self.assertIn("&& actionBridge && typeof actionBridge.request "
                      '=== "function"', QML)
        self.assertIn("function adapterPresentFor(domain)", QML)

    def test_row_renders_the_state_badge_and_panel_summarises_it(self):
        self.assertIn('objectName: "canopyQuickState"', QML)
        self.assertIn("text: quickControls.stateLabel(", QML)
        self.assertIn("Accessible.description:", QML)
        self.assertIn("quickControls.stateDetailFor(modelData)", QML)
        self.assertIn("text: quickControls.stateSummary()", QML)
        self.assertIn("function stateSummary()", QML)
        self.assertIn("No host control backend · every control is unavailable",
                      QML)
        # The static sentence stays as the no-adapter fallback rather than
        # being deleted: with no host at all it is still the honest summary.
        self.assertIn("Status comes from the host; unavailable controls stay "
                      "disabled", QML)

    def test_scrim_covers_the_panel_and_stays_legible(self):
        self.assertIn('objectName: "canopyQuickControlsScrim"', QML)
        scrim = QML[QML.index('objectName: "canopyQuickControlsScrim"'):]
        scrim = scrim[:scrim.index("}")]
        self.assertIn("anchors.fill: parent", scrim)
        match = re.search(r'color: "#([0-9a-fA-F]{8})"', scrim)
        self.assertIsNotNone(match)
        alpha = int(match.group(1)[:2], 16)
        # A tint of a few percent is what made the panel read as floating
        # over live UI; require a real scrim and an opaque-enough one.
        self.assertGreaterEqual(alpha, 0x90)
        self.assertLessEqual(alpha, 0xE6)


# ---------------------------------------------------------------------------
# Wallpaper continuity.
#
# The artwork is screen-fixed and this window is a viewport into it. The
# reference arithmetic below is what Wallpaper.qml implements: the artwork is
# drawn at the negative global window origin, the revealed slice is clamped to
# the artwork, and a window larger than the artwork reveals all of it instead
# of stretching, wrapping or restarting the image.
# ---------------------------------------------------------------------------
def artwork_geometry(window_x, window_y, window_width, window_height,
                     artwork_width, artwork_height):
    origin_x = max(0, min(window_x, artwork_width))
    origin_y = max(0, min(window_y, artwork_height))
    end_x = min(window_x + max(0, window_width), artwork_width)
    end_y = min(window_y + max(0, window_height), artwork_height)
    revealed_width = max(0, end_x - origin_x)
    revealed_height = max(0, end_y - origin_y)
    return {
        "x": -window_x,
        "y": -window_y,
        "width": artwork_width,
        "height": artwork_height,
        "sourceX": origin_x,
        "sourceY": origin_y,
        "revealedWidth": revealed_width,
        "revealedHeight": revealed_height,
        "visible": revealed_width > 0 and revealed_height > 0,
    }


class WallpaperGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wallpaper = (ROOT / "prototype" / "classic"
                         / "Wallpaper.qml").read_text(encoding="utf-8")
        cls.main = (ROOT / "prototype" / "classic"
                    / "Main.qml").read_text(encoding="utf-8")

    def test_window_on_screen_is_a_translated_viewport(self):
        geometry = artwork_geometry(360, 152, 1200, 750, 1920, 1080)
        self.assertEqual(geometry["x"], -360)
        self.assertEqual(geometry["y"], -152)
        self.assertEqual((geometry["sourceX"], geometry["sourceY"]), (360, 152))
        self.assertEqual((geometry["revealedWidth"],
                          geometry["revealedHeight"]), (1200, 750))
        self.assertTrue(geometry["visible"])

    def test_offset_is_continuous_across_the_window_edge(self):
        # The image pixel under a window-local point is (local - artwork.x) and
        # must equal the desktop's screen pixel (windowX + local). Two pixels
        # either side of the window's left/top edge therefore stay continuous
        # instead of restarting at the window origin.
        geometry = artwork_geometry(360, 152, 1200, 750, 1920, 1080)
        for local_x, local_y in ((-1, -1), (0, 0), (1, 0), (359, 0),
                                 (1199, 749)):
            with self.subTest(local=(local_x, local_y)):
                image_x = local_x - geometry["x"]
                image_y = local_y - geometry["y"]
                self.assertEqual(image_x, 360 + local_x)
                self.assertEqual(image_y, 152 + local_y)
                if local_x >= 0 and local_y >= 0:
                    self.assertGreaterEqual(image_x, geometry["sourceX"])
                    self.assertLess(image_x, geometry["sourceX"]
                                    + geometry["revealedWidth"])

    def test_negative_window_origin_clamps_without_shifting_the_image(self):
        geometry = artwork_geometry(-120, -80, 1200, 750, 1920, 1080)
        self.assertEqual((geometry["x"], geometry["y"]), (120, 80))
        self.assertEqual((geometry["sourceX"], geometry["sourceY"]), (0, 0))
        self.assertEqual((geometry["revealedWidth"],
                          geometry["revealedHeight"]), (1080, 670))
        self.assertTrue(geometry["visible"])

    def test_window_larger_than_the_artwork_reveals_all_of_it(self):
        geometry = artwork_geometry(0, 0, 1200, 750, 800, 600)
        self.assertEqual((geometry["x"], geometry["y"]), (0, 0))
        self.assertEqual((geometry["revealedWidth"],
                          geometry["revealedHeight"]), (800, 600))
        self.assertTrue(geometry["visible"])
        # Never stretched beyond the artwork: the drawn size stays the source.
        self.assertEqual((geometry["width"], geometry["height"]), (800, 600))

    def test_window_larger_and_offset_reveals_the_remaining_artwork(self):
        geometry = artwork_geometry(100, 50, 1000, 700, 800, 600)
        self.assertEqual((geometry["sourceX"], geometry["sourceY"]), (100, 50))
        self.assertEqual((geometry["revealedWidth"],
                          geometry["revealedHeight"]), (700, 550))

    def test_window_fully_off_the_artwork_paints_nothing(self):
        geometry = artwork_geometry(2000, 0, 200, 200, 1920, 1080)
        self.assertEqual(geometry["x"], -2000)
        self.assertEqual(geometry["revealedWidth"], 0)
        self.assertFalse(geometry["visible"])

    def test_zero_sized_window_before_layout_is_not_visible(self):
        geometry = artwork_geometry(360, 152, 0, 0, 1920, 1080)
        self.assertFalse(geometry["visible"])

    def test_exact_fit_is_untranslated(self):
        geometry = artwork_geometry(0, 0, 1920, 1080, 1920, 1080)
        self.assertEqual((geometry["x"], geometry["y"]), (0, 0))
        self.assertEqual((geometry["revealedWidth"],
                          geometry["revealedHeight"]), (1920, 1080))

    def test_qml_uses_the_window_global_position_not_the_window_origin(self):
        for marker in (
                "import QtQuick.Window",
                "readonly property var hostWindow: Window.window",
                "readonly property int windowGlobalX: hostWindow "
                "? Math.round(hostWindow.x) : 0",
                "readonly property int windowGlobalY: hostWindow "
                "? Math.round(hostWindow.y) : 0",
                "readonly property int screenWidth: Math.max(1, "
                "Math.round(Screen.width))",
                "function artworkGeometry(windowX, windowY, windowWidth, "
                "windowHeight,",
                "var originX = Math.max(0, Math.min(windowX, artworkWidth))",
                "var endX = Math.min(windowX + Math.max(0, windowWidth), "
                "artworkWidth)",
                "x: -windowX,",
                "y: -windowY,",
                "x: wallpaper.artwork.x",
                "y: wallpaper.artwork.y",
                "clip: true",
                "readonly property bool screenFramed: width <= screenWidth",
                "readonly property int artworkOriginX: screenFramed ? 0 "
                ": windowGlobalX",
                "windowGlobalX - artworkOriginX, windowGlobalY - "
                "artworkOriginY,",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.wallpaper)

    def test_image_is_a_direct_child_so_the_host_binding_still_finds_it(self):
        # Main.qml rebinds the source on a *direct* child named
        # canopyWallpaperImage; an intermediate wrapper would silently fall
        # back to the legacy wallpaper.
        self.assertIn('child.objectName === "canopyWallpaperImage"', self.main)
        lines = self.wallpaper.splitlines()
        starts = [index for index, line in enumerate(lines)
                  if 'objectName: "canopyWallpaperImage"' in line]
        self.assertEqual(len(starts), 1)
        image_start = None
        for index in range(starts[0], -1, -1):
            if lines[index].strip() == "Image {":
                image_start = index
                break
        self.assertIsNotNone(image_start)
        self.assertEqual(lines[image_start],
                         "    Image {", "image must stay a direct child")
        self.assertEqual(self.wallpaper.count("\n    Image {"), 1)

    def test_image_no_longer_fills_the_window(self):
        start = self.wallpaper.index('objectName: "canopyWallpaperImage"')
        block = self.wallpaper[start:self.wallpaper.index("\n    }", start)]
        self.assertNotIn("anchors.fill: parent", block)
        self.assertIn("fillMode: Image.PreserveAspectCrop", block)

    def test_qrc_and_approved_fallbacks_are_unchanged(self):
        for marker in (
                'objectName: "canopyWallpaper"',
                "canopyApprovedMode ? canopyApprovedWallpaperUrl",
                '"qrc:/Canopy/Classic/assets/wallpapers/blue-current.svg"',
                "readonly property bool imageReady: blueCurrent.status "
                "=== Image.Ready",
                "readonly property bool landscapeActive: "
                "canopyLandscapeWallpaperUrl.length > 0",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.wallpaper)
        self.assertNotIn("ShaderEffect", self.wallpaper)
        self.assertNotIn("Canvas {", self.wallpaper)


# ---------------------------------------------------------------------------
# Row text agrees with the row badge.
#
# The visible sentence next to each badge is produced by the same state the
# badge renders, so a row can no longer read "Unknown — no host status" while
# its badge reads UNAVAILABLE. The reference mapping below is what
# QuickControlsOverlay.qml implements: UNAVAILABLE keeps the bounded host
# disclosure for the reason unless a trusted observation exists, PENDING says
# the host has not answered, and AVAILABLE reports the bounded observation.
# A row whose control is denied but whose status was observed shows that
# observed sentence; the disclosure line below it still carries the exact
# bounded denial, so the button never pretends to work.
# ---------------------------------------------------------------------------
ROW_PENDING = "Pending — waiting for the host to report a status"
OBSERVED_LABELS = {
    "network": {"connected": "Connected", "disconnected": "Not connected",
                "unknown": "Unknown — no host status"},
    "audio": {"muted": "Muted", "unmuted": "Sound on",
              "unknown": "Unknown — no host status"},
    "power": {"charging": "Charging", "discharging": "On battery",
              "unknown": "Unknown — no host status"},
    "session": {"active": "Active", "locked": "Locked",
                "suspended": "Suspended", "unknown": "Unknown — no host status"},
}
SETTINGS_PANEL = (ROOT / "prototype" / "classic"
                  / "SettingsPanel.qml").read_text(encoding="utf-8")

# One representative host observation per domain, shaped like the provider's
# `view(domain)` map. Every bounded detail kind the row accepts appears once so
# the observation sentence is exercised by value, not assumed.
OBSERVED_VIEWS = {
    "network": {"status": "connected", "detail_kind": "interface",
                "detail_value": "enp0s3"},
    "audio": {"status": "muted"},
    "power": {"status": "discharging", "detail_kind": "battery",
              "detail_value": 80},
    "session": {"status": "active"},
}

# The no-status vocabulary, quoted from SettingsPanel.qml's read-only
# vocabulary. Three facts, three sentences: no probe is connected, the probe
# could not be read, or the probe answered "nothing" for its domain. None of
# them describes a control, and none of them is a control disclosure.
READONLY_MARKER = "Read-only"
STATUS_SOURCE_ABSENT = "Unavailable — no host status source is connected"
STATUS_SOURCE_UNREADABLE = "Unavailable — host status could not be read"
STATUS_UNREPORTED = {
    "network": "Unavailable — no network status was observed",
    "audio": "Unavailable — no sound device was observed",
    "power": "Unavailable — no battery was observed",
    "session": "Unavailable — no session status was observed",
}
STATUS_SOURCE_SENTENCES = (STATUS_SOURCE_ABSENT, STATUS_SOURCE_UNREADABLE,
                           *STATUS_UNREPORTED.values())
# The bounded control disclosure. It is the control's sentence, never a row's.
CONTROL_DISCLOSURE = "Unavailable — no host control interface"


def qml_property(name):
    """One `readonly property string <name>: "<literal>"` from the overlay."""
    match = re.search(r'readonly property string %s:\s*\n?\s*"([^"]*)"'
                      % re.escape(name), QML)
    if match is None:
        raise AssertionError(
            "QuickControlsOverlay.qml publishes no string property " + name)
    return match.group(1)


def qml_switch_table(signature):
    """The `case "x": return "y"` mapping of one QML switch function."""
    return dict(re.findall(r'case "([^"]+)": return "([^"]*)"',
                           qml_function(QML, signature)))


def observed_sentence(observed_label, detail_kind=None, detail_value=None):
    """The bounded observation sentence, mirroring observedSentence()."""
    if detail_kind == "audio_card" and isinstance(detail_value, str):
        return "Sound card present · " + detail_value
    if detail_kind == "battery" and isinstance(detail_value, int) \
            and not isinstance(detail_value, bool) \
            and 0 <= detail_value <= 100:
        if observed_label == "Unknown — no host status":
            return "Battery present · " + str(detail_value) + "%"
        return observed_label + " · " + str(detail_value) + "%"
    if detail_kind in ("volume", "brightness") \
            and isinstance(detail_value, int) \
            and not isinstance(detail_value, bool) \
            and 0 <= detail_value <= 100:
        suffix = " · Volume " if detail_kind == "volume" else " · Brightness "
        return observed_label + suffix + str(detail_value) + "%"
    if detail_kind in ("interface", "desktop", "session_type") \
            and isinstance(detail_value, str):
        return observed_label + " · " + detail_value
    return observed_label


def status_source_sentence(domain, has_adapter=True,
                           view_source="host-status"):
    """Mirror of statusSourceSentence(): which status is missing, and why."""
    if not has_adapter:
        # No probe is registered at all.
        return STATUS_SOURCE_ABSENT
    if view_source == "none":
        # A probe exists but produced no readable view (the fallback view).
        return STATUS_SOURCE_UNREADABLE
    return STATUS_UNREPORTED[domain]


def row_sentence(state, domain, view, observed, has_adapter=True,
                 view_source="host-status"):
    """The row's status line, as a pure function of the badge state.

    Mirrors sentenceFor() for the observation fixtures below: PENDING says the
    host has not answered, READ_ONLY and AVAILABLE report what the host said,
    and UNAVAILABLE says which status is missing. No branch takes a control
    disclosure, so a denial can never be rendered as a host state.
    """
    observation = observed_sentence(OBSERVED_LABELS[domain][view["status"]],
                                    view.get("detail_kind"),
                                    view.get("detail_value"))
    if state == STATE_PENDING:
        return ROW_PENDING
    if state == STATE_READ_ONLY:
        return observation
    if state == STATE_UNAVAILABLE:
        # A row may not claim there is no status while it is holding one.
        return observation if observed is True else status_source_sentence(
            domain, has_adapter, view_source)
    return observation


def qml_function(source, signature, terminator="\n    }\n"):
    start = source.index("function " + signature)
    end = source.index(terminator, start)
    return source[start:end]


class RowTextAgreesWithBadgeTests(unittest.TestCase):
    def test_row_sentence_is_produced_from_the_badge_state(self):
        status = qml_function(QML, "statusFor(domain)")
        # One call, one input: no second model is read to build the sentence.
        self.assertIn("return sentenceFor(stateFor(domain), domain)", status)
        self.assertNotIn("viewFor(", status)
        self.assertNotIn("status_label", status)
        sentence = qml_function(QML, "sentenceFor(state, domain)")
        # The row's two visible halves are status facts, and the control's
        # disclosure is a statement about what Classic may change. No branch
        # here may reach it, or a live status can be labelled with a denial.
        self.assertNotIn("disclosureFor(", sentence)
        self.assertIn("if (state === stateUnavailable) {", sentence)
        self.assertIn("return statusSourceSentence(domain)", sentence)
        self.assertIn('return "Pending — waiting for the host to report a status"',
                      sentence)
        # UNAVAILABLE still refuses to contradict itself: if a caller ever
        # pairs the state with an observation, the observation wins.
        self.assertIn("if (view.observed === true)\n"
                      "                return observedSentence(domain, view)",
                      sentence)
        observed = qml_function(QML, "observedSentence(domain, view)")
        self.assertIn("var label = labelForStatus(view.status)", observed)
        for kind in ("audio_card", "battery", "volume", "brightness",
                     "interface", "desktop", "session_type"):
            with self.subTest(kind=kind):
                self.assertIn('kind === "%s"' % kind, observed)
        # The badge is still rendered from the same state function.
        badge = qml_function(QML, "stateLabel(state)")
        self.assertIn('case stateUnavailable: return "UNAVAILABLE"', badge)
        self.assertIn("text: quickControls.stateLabel(", QML)
        self.assertIn("quickControls.stateFor(modelData))", QML)
        self.assertIn("text: quickControls.statusFor(modelData)", QML)

    def test_every_state_maps_to_one_sentence_in_every_domain(self):
        """The state -> sentence mapping, by value, for every row state.

        This replaces an assertion that named `return disclosureFor(domain)`
        inside sentenceFor(). Naming a call proved nothing about the words and
        the call it named was the defect: the UNAVAILABLE branch swallowed the
        control's disclosure, so a row with a live status read "Unavailable —
        no host control interface". What the old assertion was reaching for is
        asserted here instead — one badge state, one sentence, chosen by the
        panel and not by a free-floating string.
        """
        # The vocabulary is the panel's own, published as string properties,
        # and READ_ONLY is a distinct word from UNAVAILABLE.
        self.assertEqual(qml_property("readonlyMarker"), READONLY_MARKER)
        self.assertEqual(qml_property("statusSourceAbsent"),
                         STATUS_SOURCE_ABSENT)
        self.assertEqual(qml_property("statusSourceUnreadable"),
                         STATUS_SOURCE_UNREADABLE)
        self.assertEqual(qml_switch_table("unreportedStatusFor(domain)"),
                         STATUS_UNREPORTED)
        self.assertEqual(set(STATUS_UNREPORTED), set(DOMAINS))
        self.assertEqual(len(set(STATUS_UNREPORTED.values())), len(DOMAINS))
        # The observation half is the panel's too: every status token buys one
        # fixed word, and no domain invents its own.
        published_words = qml_switch_table("labelForStatus(status)")
        for domain in DOMAINS:
            for token, word in OBSERVED_LABELS[domain].items():
                if token == "unknown":
                    continue
                with self.subTest(domain=domain, token=token):
                    self.assertEqual(published_words.get(token), word)
        for domain in DOMAINS:
            view = OBSERVED_VIEWS[domain]
            observation = observed_sentence(
                OBSERVED_LABELS[domain][view["status"]],
                view.get("detail_kind"), view.get("detail_value"))
            with self.subTest(domain=domain, state=STATE_AVAILABLE):
                self.assertEqual(
                    row_sentence(STATE_AVAILABLE, domain, view, True),
                    observation)
                self.assertNotIn(observation, STATUS_SOURCE_SENTENCES)
            with self.subTest(domain=domain, state=STATE_READ_ONLY):
                self.assertEqual(
                    row_sentence(STATE_READ_ONLY, domain, view, True),
                    observation)
            with self.subTest(domain=domain, state=STATE_PENDING):
                self.assertEqual(
                    row_sentence(STATE_PENDING, domain, view, False),
                    ROW_PENDING)
            with self.subTest(domain=domain, state=STATE_UNAVAILABLE):
                sentence = row_sentence(STATE_UNAVAILABLE, domain, view, False)
                # A registered probe that reported nothing names the missing
                # status of this domain, not a generic absence.
                self.assertEqual(sentence, STATUS_UNREPORTED[domain])
                self.assertIn(sentence, STATUS_SOURCE_SENTENCES)
                self.assertNotEqual(sentence, CONTROL_DISCLOSURE)
                self.assertNotIn("control interface", sentence)

    def test_a_no_status_row_says_one_of_the_settings_panel_sentences(self):
        """Every no-status row picks one of three status sentences, per domain.

        The sentence is chosen by statusSourceSentence()/unreportedStatusFor(),
        so the switch's mapping is asserted for each domain rather than the
        presence of a call. A row that observed nothing may only say which
        status is missing — never what a control may change.
        """
        for domain in DOMAINS:
            cases = (
                # (probe registered, view source, sentence)
                (False, "none", STATUS_SOURCE_ABSENT),
                (False, "host-status", STATUS_SOURCE_ABSENT),
                (True, "host-status", STATUS_UNREPORTED[domain]),
                (True, "none", STATUS_SOURCE_UNREADABLE),
            )
            for has_adapter, source, sentence in cases:
                with self.subTest(domain=domain, has_adapter=has_adapter,
                                  source=source):
                    self.assertEqual(
                        row_sentence(STATE_UNAVAILABLE, domain,
                                     OBSERVED_VIEWS[domain], False,
                                     has_adapter, source),
                        sentence)
                    self.assertIn(sentence, STATUS_SOURCE_SENTENCES)
                    self.assertNotEqual(sentence, CONTROL_DISCLOSURE)
                    # A status sentence is about the host, so it never
                    # mentions a control interface.
                    self.assertNotIn("control interface", sentence)

    def test_the_no_status_words_are_the_settings_panels_words(self):
        """The quoted literals above are SettingsPanel.qml's, when it is here.

        The settings panel's read-only vocabulary lands on its own branch; on a
        base that predates it these literals are that panel's own sentences,
        quoted, and the shared status words are still pinned above.
        """
        # Six distinct sentences — two generic, four per-domain — and the two
        # generic ones are not reused as a domain's "nothing was reported"
        # sentence.
        self.assertEqual(len(set(STATUS_SOURCE_SENTENCES)),
                         len(STATUS_SOURCE_SENTENCES))
        self.assertNotIn(STATUS_SOURCE_ABSENT, STATUS_UNREPORTED.values())
        self.assertNotIn(STATUS_SOURCE_UNREADABLE, STATUS_UNREPORTED.values())
        if "readonlyMarker" not in SETTINGS_PANEL:
            return
        for sentence in (READONLY_MARKER, *STATUS_SOURCE_SENTENCES):
            with self.subTest(panel_literal=sentence):
                self.assertIn('"%s"' % sentence, SETTINGS_PANEL)

    def test_an_observed_but_denied_row_is_read_only_with_the_status_as_detail(
            self):
        for domain in DOMAINS:
            view = OBSERVED_VIEWS[domain]
            observation = observed_sentence(
                OBSERVED_LABELS[domain][view["status"]],
                view.get("detail_kind"), view.get("detail_value"))
            with self.subTest(domain=domain):
                state = control_state(True, REASON_NO_HOST_INTERFACE, True)
                self.assertEqual(state, STATE_READ_ONLY)
                self.assertEqual(STATE_LABELS[state], READONLY_MARKER)
                self.assertEqual(STATE_LABEL_EXPRESSIONS[state],
                                 "readonlyMarker")
                # The status is the row's detail: the sentence is the host's
                # observation, not the control's denial.
                self.assertEqual(
                    row_sentence(state, domain, view, True), observation)
                self.assertNotEqual(row_sentence(state, domain, view, True),
                                    CONTROL_DISCLOSURE)
                self.assertNotIn("Unavailable", observation)

    def test_the_control_disclosure_appears_only_on_the_control_line(self):
        # Nothing on the row side reads a disclosure.
        for function in ("statusFor(domain)", "sentenceFor(state, domain)",
                         "statusSourceSentence(domain)",
                         "unreportedStatusFor(domain)"):
            with self.subTest(function=function):
                self.assertNotIn("disclosure", qml_function(QML, function))
        # It lives on the control: the default disclosure and the row's
        # accessible description.
        self.assertIn('return "%s"' % CONTROL_DISCLOSURE,
                      qml_function(QML, "defaultControlDisclosure(domain)"))
        self.assertIn("Accessible.description: quickControls.disclosureFor("
                      "modelData)", QML)
        self.assertIn("text: quickControls.disclosureFor(modelData)", QML)
        # And no state, in no domain, can put it on the status line.
        for domain in DOMAINS:
            for state in (STATE_AVAILABLE, STATE_READ_ONLY, STATE_PENDING,
                          STATE_UNAVAILABLE):
                observed = state in (STATE_AVAILABLE, STATE_READ_ONLY)
                with self.subTest(domain=domain, state=state):
                    self.assertNotEqual(
                        row_sentence(state, domain, OBSERVED_VIEWS[domain],
                                     observed),
                        CONTROL_DISCLOSURE)

    def test_every_row_sentence_is_chosen_by_the_row_state(self):
        """No row sentence is a free-floating string.

        Each state's sentence is one the panel publishes for that state: an
        observation for AVAILABLE/READ_ONLY, the pending sentence for PENDING,
        and a status-source sentence for UNAVAILABLE. A sentence outside those
        three families would be the "second model" the badge cannot vouch for.
        """
        self.assertIn(ROW_PENDING, QML)
        for state in (STATE_AVAILABLE, STATE_READ_ONLY, STATE_PENDING,
                      STATE_UNAVAILABLE):
            for domain in DOMAINS:
                observed = state in (STATE_AVAILABLE, STATE_READ_ONLY)
                sentence = row_sentence(state, domain, OBSERVED_VIEWS[domain],
                                        observed)
                with self.subTest(state=state, domain=domain):
                    if state == STATE_PENDING:
                        self.assertEqual(sentence, ROW_PENDING)
                    elif state == STATE_UNAVAILABLE:
                        self.assertIn(sentence, STATUS_SOURCE_SENTENCES)
                    else:
                        self.assertEqual(
                            sentence,
                            observed_sentence(
                                OBSERVED_LABELS[domain][OBSERVED_VIEWS[domain]
                                                        ["status"]],
                                OBSERVED_VIEWS[domain].get("detail_kind"),
                                OBSERVED_VIEWS[domain].get("detail_value")))
                        self.assertNotIn(sentence, STATUS_SOURCE_SENTENCES)

    def test_available_pending_and_unavailable_rows_read_one_state(self):
        cases = (
            # (reason, observed, has_adapter, domain, status token, detail)
            (REASON_NO_HOST_INTERFACE, False, False, "network", "unknown", None),
            (REASON_NO_HOST_INTERFACE, False, True, "network", "unknown", None),
            (REASON_PRIVILEGED_HOST_CHANGE, False, False, "power", "unknown", None),
            (REASON_PRIVILEGED_HOST_CHANGE, True, True, "session", "locked", None),
            (REASON_BRIDGE_DISABLED, False, False, "audio", "unknown", None),
            ("no-host-observation", False, True, "network", "unknown", None),
            ("no-host-observation", False, False, "network", "unknown", None),
            (REASON_OK, False, True, "audio", "unmuted", None),
            (REASON_OK, True, True, "network", "connected", None),
            (REASON_OK, True, True, "audio", "unmuted", ("volume", 40)),
            (REASON_OK, True, True, "audio", "unmuted", ("brightness", 0)),
            (None, True, True, "network", "connected", None),
            ("reboot", True, True, "network", "connected", None),
        )
        for reason, observed, has_adapter, domain, token, detail in cases:
            state = control_state(observed, reason, has_adapter)
            badge = STATE_LABELS[state]
            kind, value = (detail if detail else (None, None))
            view = dict(OBSERVED_VIEWS[domain], status=token)
            if kind is None:
                view.pop("detail_kind", None)
                view.pop("detail_value", None)
            else:
                view["detail_kind"], view["detail_value"] = kind, value
            sentence = row_sentence(state, domain, view, observed,
                                    has_adapter)
            with self.subTest(reason=reason, observed=observed,
                              has_adapter=has_adapter, state=state):
                # The badge and the sentence are two outputs of one state.
                self.assertEqual(badge == "PENDING", sentence == ROW_PENDING)
                self.assertNotEqual(sentence, CONTROL_DISCLOSURE)
                if state == STATE_PENDING:
                    self.assertEqual(sentence, ROW_PENDING)
                elif observed is True:
                    self.assertEqual(
                        sentence, observed_sentence(
                            OBSERVED_LABELS[domain][token], kind, value))
                elif state == STATE_UNAVAILABLE:
                    self.assertIn(sentence, STATUS_SOURCE_SENTENCES)
                else:
                    self.assertEqual(badge, "AVAILABLE")
                    self.assertTrue(sentence.startswith(
                        OBSERVED_LABELS[domain][token]))

    def test_a_no_status_row_keeps_every_disclosure_on_the_control(self):
        for reason, disclosure in DISCLOSURES.items():
            if reason == REASON_OK:
                # "ok" is the only reason that can be AVAILABLE or PENDING;
                # its disclosure is the word "Available", never a row sentence.
                self.assertEqual(control_state(False, reason, True),
                                 STATE_PENDING)
                continue
            # With no observation at all, every other reason stays unavailable
            # and says which status is missing; the bounded disclosure is
            # unchanged and still published for the control line.
            state = control_state(False, reason, False)
            sentence = row_sentence(
                state, "network", dict(OBSERVED_VIEWS["network"],
                                       status="unknown"), False, False)
            with self.subTest(reason=reason, state=state):
                self.assertEqual(state, STATE_UNAVAILABLE)
                self.assertIn(sentence, STATUS_SOURCE_SENTENCES)
                self.assertNotEqual(sentence, disclosure)
                self.assertIn(disclosure, QML)


# ---------------------------------------------------------------------------
# Read-only host status wiring (PR #850 provider).
#
# The compiled shell reads the same four facts the Python provider declares and
# exposes them through one view() contract. These are source/contract gates:
# they do not claim a Linux guest reading. They prove the probe is read-only,
# bounded, manual (open/explicit refresh only), that its values reach the
# existing row sentence without enabling any control, and that every
# unavailable case keeps the existing badge, scrim and disclosure.
# ---------------------------------------------------------------------------
class HostStatusWiringTests(unittest.TestCase):
    def test_backend_is_a_bounded_read_only_probe(self):
        backend = HOST_STATUS_BACKEND
        for marker in (
                "class QuickControlsHostStatusBackend final : public QObject",
                "Q_OBJECT",
                "Q_INVOKABLE void refresh()",
                "Q_INVOKABLE QVariantMap view(const QString &domain) const",
                "void setSettingsBridge(bool ready)",
                "void viewChanged();",
                "readingFor(domain)",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, backend)
        for forbidden in ("QProcess", "QNetworkAccessManager", "QTcpSocket",
                          "QTimer", "QThread", "system(", "popen",
                          "QFile::WriteOnly", "WriteOnly"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, backend)

    def test_backend_reads_the_declared_absolute_paths_with_caps(self):
        backend = HOST_STATUS_BACKEND
        for path in ("/proc/net/route", "/sys/class/net",
                     "/proc/asound/cards", "/sys/class/power_supply",
                     "operstate", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP"):
            with self.subTest(path=path):
                self.assertIn(path, backend)
        # Every read goes through one byte-capped helper.
        self.assertIn("readBounded(", backend)
        for cap in ("8192", "4096", "32", "16", "64"):
            with self.subTest(cap=cap):
                self.assertIn(cap, backend)
        self.assertIn("QIODevice::ReadOnly", backend)

    def test_refresh_is_manual_and_single_pass(self):
        backend = HOST_STATUS_BACKEND
        refresh = backend[backend.index("Q_INVOKABLE void refresh()"):
                          backend.index("Q_INVOKABLE QVariantMap view(")]
        for domain in ("probeNetwork()", "probeAudio()", "probePower()",
                       "probeSession()"):
            with self.subTest(domain=domain):
                self.assertEqual(refresh.count(domain), 1)
        self.assertIn("emit viewChanged();", refresh)
        # No timer, loop or frame-driven probe exists in the backend.
        self.assertNotIn("Timer", backend)
        self.assertNotIn("setInterval", backend)

    def test_provider_module_the_backend_mirrors_exists(self):
        provider = (ROOT / "canopy_features" / "quick_controls"
                    / "host_status_provider.py").read_text(encoding="utf-8")
        self.assertIn("def probe(*, environ=None, paths=None)", provider)
        for value in ("NetworkValue", "AudioValue", "PowerValue",
                      "SessionValue"):
            with self.subTest(value=value):
                self.assertIn("class " + value, provider)

    def test_main_registers_the_probe_and_rebinds_on_refresh(self):
        for marker in (
                "QuickControlsHostStatusBackend hostStatusBackend;",
                'QStringLiteral("canopyHostStatus"), &hostStatusBackend)',
                'initial.insert(QStringLiteral("hostStatus")',
                "&QuickControlsHostStatusBackend::viewChanged,",
                'setProperty("hostStatus", QVariant())',
                "canopy_features/quick_controls/host_status_provider.py",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, MAIN)
        # Declared before the engine so the context property outlives QML.
        self.assertLess(
            MAIN.index("QuickControlsHostStatusBackend hostStatusBackend;"),
            MAIN.index("QQmlApplicationEngine engine;"))

    def test_qml_prefers_an_observed_adapter_and_refreshes_on_open(self):
        for marker in (
                "property var hostStatus: null",
                "function refreshHostStatus()",
                "probe.refresh()",
                "refreshHostStatus()\n        opened = true",
                "trustedView(domain, hostStatus)",
                "trustedView(domain, canopyHostStatus)",
                "probe.observed === true",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, QML)
        self.assertNotIn("Timer {", QML)

    def test_observed_values_reach_the_row_without_enabling_controls(self):
        # The control decision is always denied; only the observation moves.
        backend = HOST_STATUS_BACKEND
        view_start = backend.index("Q_INVOKABLE QVariantMap view(")
        view = backend[view_start:backend.index("signals:", view_start)]
        self.assertIn('QStringLiteral("control"), false', view)
        self.assertIn('QStringLiteral("privileged-host-change")', view)
        self.assertIn('QStringLiteral("no-host-interface")', view)
        self.assertNotIn('QStringLiteral("control"), true', view)
        # The provider's facts map onto the bounded detail kinds the row
        # sentence accepts, and unavailable domains keep the existing badge.
        for marker in (
                'QStringLiteral("interface")',
                'QStringLiteral("audio_card")',
                'QStringLiteral("battery")',
                'QStringLiteral("desktop")',
                'QStringLiteral("session_type")',
                'QStringLiteral("connected")',
                'QStringLiteral("disconnected")',
                'QStringLiteral("active")',
                'QStringLiteral("host-status")',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, backend)
        # QML renders those four facts with fixed, bounded text.
        for text in ("Sound card present · ", "Battery present · "):
            with self.subTest(text=text):
                self.assertIn(text, QML)
        for kind in ('kind === "battery"', 'kind === "interface"',
                     'kind === "audio_card"', 'kind === "desktop"',
                     'kind === "session_type"'):
            with self.subTest(kind=kind):
                self.assertIn(kind, QML)


# ---------------------------------------------------------------------------
# Dock tooltip must not paint over an overlay that opens while it is visible.
#
# A tooltip is a separate always-on-top window, so hiding it once when a
# surface opens is not enough: the visibility has to be a function of the
# overlay state. DockTile.qml reads the same overlay-open state the menu bar
# dismisses its tooltip for (ShellMenuBar.dismissToolTip, #842).
# ---------------------------------------------------------------------------
DOCK_TILE = (ROOT / "prototype" / "classic" / "DockTile.qml").read_text(
    encoding="utf-8")
OVERLAY_SURFACES = (
    "canopyApplicationLauncher",
    "canopyNotificationCenterOverlay",
    "canopyQuickControlsOverlay",
    "canopySettingsPanel",
)


if __name__ == "__main__":
    unittest.main()
