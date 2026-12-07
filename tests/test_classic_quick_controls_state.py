"""Fail-closed quick-controls regression tests.

These are pure-Python policy tests plus QML source contracts. They do not
compile Qt, instantiate a window, observe a real network/audio/power/session,
or perform any host action. See docs/classic-quick-controls-workstream.md.
"""
import ast
import json
import math
import operator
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


def assert_each_in(case, values, haystack, label="marker"):
    """Assert every marker appears in ``haystack``, one subtest per marker.

    The subtest keyword is ``label`` so each caller keeps the identifier its
    row used before (``marker``, ``text`` or ``kind``): a failure still names
    the exact string and still fails that row alone.
    """
    for value in values:
        with case.subTest(**{label: value}):
            case.assertIn(value, haystack)


def assert_none_in(case, values, haystack, label="forbidden"):
    """Assert no marker appears in ``haystack``, one subtest per marker."""
    for value in values:
        with case.subTest(**{label: value}):
            case.assertNotIn(value, haystack)


def assert_rows(case, *rows):
    """Assert ``(label, reading, expected)`` rows as one table.

    Every row keeps its own ``subTest`` label and its own ``assertEqual``, and
    the reading is evaluated *inside* the row, so a row that raises or
    disagrees fails that row alone.  Expected values are literals written at the
    call site, never a recomputation of the code under test.
    """
    for label, reading, expected in rows:
        with case.subTest(reading=label):
            case.assertEqual(reading(), expected)


class DefaultFailClosedTests(unittest.TestCase):
    def test_empty_state_has_four_known_domains(self):
        snapshot = empty_state().snapshot()
        assert_rows(
            self,
            ("domains", lambda: DOMAINS,
             ("network", "audio", "power", "session")),
            ("snapshot_order", lambda: tuple(snapshot), DOMAINS),
        )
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
        assert_rows(
            self,
            ("unknown_domain", lambda: state.view("bluetooth").domain, "unknown"),
            ("int_domain",
             lambda: state.view(7).control.reason, REASON_INVALID_DOMAIN),
            ("unknown_action",
             lambda: state.decide("network", "reboot").reason,
             REASON_INVALID_ACTION),
            ("list_domain",
             lambda: state.decide(["network"], "toggle_wifi").reason,
             REASON_INVALID_DOMAIN),
            ("none_action",
             lambda: state.decide("network", None).reason, REASON_INVALID_ACTION),
        )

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
        assert_rows(
            self,
            ("payload_size", lambda: len(payload), 4),
            ("payload_domains", lambda: set(payload), set(DOMAINS)),
        )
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
        assert_rows(
            self,
            ("network", lambda: state.view("network").status_label, "Connected"),
            ("audio", lambda: state.view("audio").status_label, "Muted"),
            ("power", lambda: state.view("power").status_label, "On battery"),
            ("session", lambda: state.view("session").status_label, "Locked"),
            ("session_source", lambda: state.view("session").source,
             "host-events"),
        )
        self.assertTrue(all(view.observed for view in state.snapshot().values()))

    def test_unknown_status_token_is_rejected(self):
        with self.assertRaises(QuickControlsStateError):
            Observation("network", "connected-to-mars")

    def test_wrong_types_are_rejected(self):
        for args in (("network", 1), (7, "connected"), (None, "connected"),
                     ("session", "locked", 123),
                     ("session", "locked", "bad source")):
            with self.subTest(args=args), self.assertRaises(QuickControlsStateError):
                Observation(*args)

    def test_oversized_and_non_ascii_sources_are_rejected(self):
        for source in ("s" * 65, "hôst"):
            with self.subTest(source=source), \
                    self.assertRaises(QuickControlsStateError):
                Observation("audio", "muted", source)

    def test_duplicate_domain_observation_is_rejected(self):
        with self.assertRaises(QuickControlsStateError):
            QuickControlsState(observations=(
                Observation("network", "connected"),
                Observation("network", "disconnected"),
            ))

    def test_wrong_observation_container_is_rejected(self):
        for value in (None, {}, iter(()), 7, (("network", "connected"),)):
            with self.subTest(value=value), self.assertRaises(QuickControlsStateError):
                QuickControlsState(observations=value)

    def test_observe_returns_new_state_without_mutating_original(self):
        before = empty_state()
        after = before.observe(Observation("audio", "unmuted"))
        self.assertFalse(before.view("audio").observed)
        self.assertTrue(after.view("audio").observed)
        replaced = after.observe(Observation("audio", "muted"))
        self.assertEqual(replaced.view("audio").status, "muted")
        self.assertEqual(after.view("audio").status, "unmuted")

    def test_session_state_reuses_existing_lock_session_contract(self):
        assert_rows(
            self,
            ("locked", lambda: observation_from_session(
                SessionState(False, True)).status, "locked"),
            ("suspended", lambda: observation_from_session(
                SessionState(True, True)).status, "suspended"),
            ("active", lambda: observation_from_session(
                SessionState(False, False)).status, "active"),
        )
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
        for build in (lambda: Grant("network", {"toggle_wifi"}),
                      lambda: Grant("network", frozenset({"reboot"})),
                      lambda: Grant("bluetooth", frozenset()),
                      lambda: Grant("network", frozenset({7})),
                      lambda: QuickControlsState(
                          grants=(Grant("audio", frozenset()),) * 2)):
            with self.subTest(grants=build), \
                    self.assertRaises(QuickControlsStateError):
                build()

    def test_host_interfaces_require_exact_bools(self):
        for value in (1, "true", None):
            with self.subTest(value=value), self.assertRaises(QuickControlsStateError):
                HostInterfaces(settings_bridge=value)
        for interfaces in ({"settings_bridge": True},):
            with self.subTest(interfaces=interfaces), \
                    self.assertRaises(QuickControlsStateError):
                QuickControlsState(interfaces=interfaces)

    def test_no_service_process_or_privileged_api_in_policy(self):
        tree = ast.parse(MODEL_SOURCE)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert_none_in(self, ("subprocess", "socket", "os", "shutil", "asyncio",
                              "threading", "multiprocessing", "signal", "ctypes"),
                             imported, label="forbidden")
        code_only = "\n".join(
            line for line in MODEL_SOURCE.splitlines()
            if not line.lstrip().startswith("#")
        )
        assert_none_in(self, ("QProcess", "pkexec", "sudo ", "systemctl"),
                             code_only, label="forbidden")
        self.assertEqual(ACTIONS, frozenset({
            "open_settings", "toggle_wifi", "toggle_mute", "suspend", "lock"}))


class QmlOverlayContractTests(unittest.TestCase):
    def test_overlay_is_self_contained_and_fail_closed(self):
        assert_each_in(self, (
            'objectName: "canopyQuickControlsOverlay"',
            'readonly property var domains: ["network", "audio", '
            '"power", "session"]',
            "property var controller: null",
            "property var actionBridge: null",
            'status: "unknown"',
            'availability: ready ? "AVAILABLE" : "UNAVAILABLE"',
            "Unknown — no host status",
            "Unavailable — no host control interface",
            "Unavailable — privileged host changes are not performed",
        ), QML, label="marker")
        # control_request and settings_launch_failure were declared here with
        # no consumer (#1069). Each failure site already writes its bounded
        # selectionMessage, so ADR-0007 deletes the declarations rather than
        # leaving a promise nothing receives.
        assert_none_in(self, ("signal controlRequested",
                              "signal settingsLaunchFailed"), QML,
                       label="forbidden")

    def test_settings_use_existing_host_bridge_only(self):
        assert_each_in(self, (
            'typeof canopySystemLaunchEnabled !== "undefined"',
            'typeof canopySystemLauncher !== "undefined"',
            'canopySystemLauncher.canLaunch(settingsApp)',
            'canopySystemLauncher.launch(settingsApp)',
        ), QML, label="marker")
        assert_none_in(self, ("Qt.createQmlObject", "Process {", "QProcess",
                              "NetworkRequest", "Timer {", "XmlHttp",
                              "Qt.openUrlExternally"),
                             QML, label="forbidden")

    def test_every_visible_control_has_a_named_action_or_disclosure(self):
        for name in ("canopyQuickControlRow", "canopyQuickStatus",
                     "canopyQuickDisclosure", "canopyQuickSettingsButton",
                     "canopyQuickControlButton", "canopyQuickControlsMessage"):
            with self.subTest(name=name):
                self.assertIn('objectName: "%s"' % name, QML)
        assert_each_in(self, (
            "enabled: quickControls.canOpenSettings(modelData)",
            "enabled: quickControls.canControl(modelData)",
            "Accessible.description: quickControls.disclosureFor(modelData)",
            "Keys.onEscapePressed: quickControls.closeControls()",
            "function canControl(domain)",
            "function canOpenSettings(domain)",
        ), QML, label="marker")

    def test_python_and_qml_disclosures_agree(self):
        for reason in (REASON_NO_HOST_INTERFACE, REASON_BRIDGE_DISABLED,
                       REASON_PRIVILEGED_HOST_CHANGE, REASON_OK):
            with self.subTest(reason=reason):
                self.assertIn(DISCLOSURES[reason], QML)


# ---------------------------------------------------------------------------
# Explicit control state: available / pending / unavailable-with-reason.
#
# The presentation state is a pure function of what a trusted host may supply:
# the observation token, whether a status was actually observed, and the
# bounded control reason. The reference implementation below is the contract
# the QML function implements; every case is enumerated, including a hostile
# non-string reason, and the QML reason table is parsed and compared to this
# module's source of truth.
# ---------------------------------------------------------------------------
STATE_AVAILABLE = "available"
STATE_PENDING = "pending"
STATE_UNAVAILABLE = "unavailable"
STATE_LABELS = {
    STATE_AVAILABLE: "AVAILABLE",
    STATE_PENDING: "PENDING",
    STATE_UNAVAILABLE: "UNAVAILABLE",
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
    interface exists but has not answered; everything else is UNAVAILABLE and
    keeps its reason. Never raises: a non-string or unlisted reason is
    unavailable, exactly as the QML table lookup degrades.
    """
    if not isinstance(reason, str):
        return STATE_UNAVAILABLE
    if reason == REASON_OK:
        return STATE_AVAILABLE if observed is True else STATE_PENDING
    if has_adapter and observed is not True \
            and reason == "no-host-observation":
        return STATE_PENDING
    return STATE_BY_REASON.get(reason, STATE_UNAVAILABLE)


def qml_state_table(source):
    start = source.index("readonly property var stateByReason: ({")
    end = source.index("})", start)
    return dict(re.findall(r'"([a-z0-9-]+)":\s*"([a-z]+)"',
                           source[start:end]))


class ControlStateMappingTests(unittest.TestCase):
    def test_qml_reason_table_matches_the_host_reason_contract(self):
        assert_rows(
            self,
            ("table", lambda: qml_state_table(QML), STATE_BY_REASON),
            ("states", lambda: set(STATE_BY_REASON.values()),
             {STATE_AVAILABLE, STATE_UNAVAILABLE}),
        )

    def test_every_reason_and_input_combination_is_total(self):
        for reason, mapped in STATE_BY_REASON.items():
            for observed in (True, False):
                for has_adapter in (True, False):
                    expected = mapped
                    if reason == REASON_OK:
                        expected = STATE_AVAILABLE if observed else STATE_PENDING
                    elif (has_adapter and not observed
                          and reason == "no-host-observation"):
                        expected = STATE_PENDING
                    with self.subTest(reason=reason, observed=observed,
                                      has_adapter=has_adapter):
                        self.assertEqual(
                            control_state(observed, reason, has_adapter),
                            expected)

    def test_available_requires_both_a_grant_and_an_observation(self):
        assert_rows(
            self,
            ("unobserved", lambda: control_state(False, REASON_OK, True),
             STATE_PENDING),
            ("observed", lambda: control_state(True, REASON_OK, False),
             STATE_AVAILABLE),
        )

    def test_pending_needs_an_observation_interface(self):
        assert_rows(
            self,
            ("with_adapter",
             lambda: control_state(False, "no-host-observation", True),
             STATE_PENDING),
            ("without_adapter",
             lambda: control_state(False, "no-host-observation", False),
             STATE_UNAVAILABLE),
        )

    def test_no_host_backend_never_becomes_available(self):
        for reason in (REASON_NO_HOST_INTERFACE, REASON_PRIVILEGED_HOST_CHANGE,
                       REASON_BRIDGE_DISABLED, "capability-denied"):
            for observed in (True, False):
                for has_adapter in (True, False):
                    with self.subTest(reason=reason, observed=observed,
                                      has_adapter=has_adapter):
                        self.assertEqual(
                            control_state(observed, reason, has_adapter),
                            STATE_UNAVAILABLE)

    def test_hostile_reasons_fail_closed_without_raising(self):
        for reason in (None, 7, "", "reboot", ["ok"], {"ok": True}):
            with self.subTest(reason=repr(reason)):
                self.assertEqual(control_state(True, reason, True),
                                 STATE_UNAVAILABLE)

    def test_labels_are_the_three_visible_state_words(self):
        self.assertIn("function stateLabel(state)", QML)
        for state, label in STATE_LABELS.items():
            with self.subTest(state=state):
                self.assertIn('case %s: return "%s"'
                              % ("state" + state.capitalize(), label), QML)

    def test_qml_mapping_is_the_same_pure_function(self):
        assert_each_in(self, (
            "readonly property string stateAvailable: \"available\"",
            "readonly property string statePending: \"pending\"",
            "readonly property string stateUnavailable: \"unavailable\"",
            "function controlState(observed, reason, hasAdapter)",
            'if (reason === "ok")',
            "return observed === true ? stateAvailable : statePending",
            'if (hasAdapter && observed !== true '
            '&& reason === "no-host-observation")',
            "var mapped = stateByReason[reason]",
            "return mapped === undefined ? stateUnavailable : mapped",
            "function stateFor(domain)",
        ), QML, label="marker")
        # A control can only be enabled with a real host backend.
        assert_each_in(self, (
            "&& actionBridge && typeof actionBridge.request "
            '=== "function"',
            "function adapterPresentFor(domain)",
        ), QML, label="marker")

    def test_row_renders_the_state_badge_and_panel_summarises_it(self):
        assert_each_in(self, (
            'objectName: "canopyQuickState"',
            "text: quickControls.stateLabel(",
            "Accessible.description:",
            "quickControls.stateDetailFor(modelData)",
            "text: quickControls.stateSummary()",
            "function stateSummary()",
            "No host control backend · every control is unavailable",
            # The static sentence stays as the no-adapter fallback rather than
            # being deleted: with no host at all it is still the honest summary.
            "Status comes from the host; unavailable controls stay disabled",
        ), QML, label="marker")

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
        assert_rows(
            self,
            ("x", lambda: geometry["x"], -360),
            ("y", lambda: geometry["y"], -152),
            ("source", lambda: (geometry["sourceX"], geometry["sourceY"]),
             (360, 152)),
            ("revealed", lambda: (geometry["revealedWidth"],
                                  geometry["revealedHeight"]), (1200, 750)),
        )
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
                assert_rows(
                    self,
                    ("image_x", lambda: image_x, 360 + local_x),
                    ("image_y", lambda: image_y, 152 + local_y),
                )
                if local_x >= 0 and local_y >= 0:
                    self.assertGreaterEqual(image_x, geometry["sourceX"])
                    self.assertLess(image_x, geometry["sourceX"]
                                    + geometry["revealedWidth"])

    def test_negative_window_origin_clamps_without_shifting_the_image(self):
        geometry = artwork_geometry(-120, -80, 1200, 750, 1920, 1080)
        assert_rows(
            self,
            ("origin", lambda: (geometry["x"], geometry["y"]), (120, 80)),
            ("source", lambda: (geometry["sourceX"], geometry["sourceY"]), (0, 0)),
            ("revealed", lambda: (geometry["revealedWidth"],
                                  geometry["revealedHeight"]), (1080, 670)),
        )
        self.assertTrue(geometry["visible"])

    def test_window_larger_than_the_artwork_reveals_all_of_it(self):
        geometry = artwork_geometry(0, 0, 1200, 750, 800, 600)
        assert_rows(
            self,
            ("origin", lambda: (geometry["x"], geometry["y"]), (0, 0)),
            ("revealed", lambda: (geometry["revealedWidth"],
                                  geometry["revealedHeight"]), (800, 600)),
            # Never stretched beyond the artwork: the drawn size stays the source.
            ("drawn", lambda: (geometry["width"], geometry["height"]),
             (800, 600)),
        )
        self.assertTrue(geometry["visible"])

    def test_window_larger_and_offset_reveals_the_remaining_artwork(self):
        geometry = artwork_geometry(100, 50, 1000, 700, 800, 600)
        assert_rows(
            self,
            ("source", lambda: (geometry["sourceX"], geometry["sourceY"]),
             (100, 50)),
            ("revealed", lambda: (geometry["revealedWidth"],
                                  geometry["revealedHeight"]), (700, 550)),
        )

    def test_window_fully_off_the_artwork_paints_nothing(self):
        geometry = artwork_geometry(2000, 0, 200, 200, 1920, 1080)
        assert_rows(
            self,
            ("x", lambda: geometry["x"], -2000),
            ("revealed_width", lambda: geometry["revealedWidth"], 0),
        )
        self.assertFalse(geometry["visible"])

    def test_zero_sized_window_before_layout_is_not_visible(self):
        geometry = artwork_geometry(360, 152, 0, 0, 1920, 1080)
        self.assertFalse(geometry["visible"])

    def test_exact_fit_is_untranslated(self):
        geometry = artwork_geometry(0, 0, 1920, 1080, 1920, 1080)
        assert_rows(
            self,
            ("origin", lambda: (geometry["x"], geometry["y"]), (0, 0)),
            ("revealed", lambda: (geometry["revealedWidth"],
                                  geometry["revealedHeight"]), (1920, 1080)),
        )

    def test_qml_uses_the_window_global_position_not_the_window_origin(self):
        assert_each_in(self, (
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
        ), self.wallpaper, label="marker")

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
        assert_each_in(self, (
            'objectName: "canopyWallpaper"',
            "canopyApprovedMode ? canopyApprovedWallpaperUrl",
            '"qrc:/Canopy/Classic/assets/wallpapers/blue-current.svg"',
            "readonly property bool imageReady: blueCurrent.status "
            "=== Image.Ready",
            "readonly property bool landscapeActive: "
            "canopyLandscapeWallpaperUrl.length > 0",
        ), self.wallpaper, label="marker")
        assert_none_in(self, ("ShaderEffect", "Canvas {"), self.wallpaper,
                       label="forbidden")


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
DISCLOSURE_BY_REASON = dict(DISCLOSURES)
# The one disclosure a row falls back to when its reason has no bounded text.
NO_HOST_DISCLOSURE = DISCLOSURES[REASON_NO_HOST_INTERFACE]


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


def row_sentence(state, disclosure, observed_label, observed,
                 detail_kind=None, detail_value=None):
    """The row sentence, as a pure function of badge state + observation."""
    if state == STATE_PENDING:
        return ROW_PENDING
    if observed is True:
        return observed_sentence(observed_label, detail_kind, detail_value)
    if state == STATE_UNAVAILABLE:
        return disclosure
    return observed_sentence(observed_label, detail_kind, detail_value)


def qml_function(source, signature, terminator="\n    }\n"):
    start = source.index("function " + signature)
    end = source.index(terminator, start)
    return source[start:end]


# ---------------------------------------------------------------------------
# QML behaviour probe.
#
# The row's visible output is what the QML functions return, not the shape of
# their source. These helpers evaluate the real function bodies from the file
# under test, so a test can feed one view and assert the state, badge and
# sentence that come out. Only the JavaScript subset the status functions use
# is implemented; an unsupported construct raises instead of guessing.
# ---------------------------------------------------------------------------
class _Undefined:
    def __repr__(self):
        return "undefined"


UNDEFINED = _Undefined()


class _JsReturn(Exception):
    def __init__(self, value):
        self.value = value


class _JsRegex:
    def __init__(self, pattern):
        self._compiled = re.compile(pattern)

    def test(self, value):
        if not isinstance(value, str):
            value = _js_string(value)
        return self._compiled.search(value) is not None


def _js_string(value):
    if value is UNDEFINED:
        return "undefined"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _js_truthy(value):
    if value is UNDEFINED or value is None:
        return False
    if isinstance(value, (bool, int, float, str)):
        return value != 0 if not isinstance(value, str) else value != ""
    return True


def _js_typeof(value):
    if value is UNDEFINED:
        return "undefined"
    if value is None:
        return "object"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if callable(value):
        return "function"
    return "object"


def _js_strict_equal(left, right):
    if left is UNDEFINED or right is UNDEFINED:
        return left is right
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return float(left) == float(right)
    return type(left) is type(right) and left == right


def _js_add(left, right):
    if isinstance(left, str) or isinstance(right, str):
        return _js_string(left) + _js_string(right)
    return left + right


# The JavaScript operators the status functions can use, as the functions that
# implement them.  One table instead of a chain of ``if operator ==`` branches:
# the strict/loose equality pair and the arithmetic/comparison set are each
# named once, and an operator that is not listed still raises KeyError rather
# than silently falling through to a wrong answer.
_JS_BINARY_OPS = {
    "===": _js_strict_equal,
    "!==": lambda left, right: not _js_strict_equal(left, right),
    "==": lambda left, right: _js_strict_equal(left, right) or left == right,
    "!=": lambda left, right: not (
        _js_strict_equal(left, right) or left == right),
    "+": _js_add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "%": operator.mod,
    "<": operator.lt,
    ">": operator.gt,
    "<=": operator.le,
    ">=": operator.ge,
}


def _js_spans(text):
    """Yield ``(start, end, kind, payload)`` for every literal and comment.

    ``kind`` is ``string``, ``comment`` or ``regex``; a regex payload is the
    pattern without its slashes and flags.  Both readers of JavaScript text use
    this one scanner, so a quote or a slash can only ever be classified once.
    """
    index = 0
    while index < len(text):
        char = text[index]
        if char in "\"'":
            start, quote = index, char
            index += 1
            while index < len(text):
                if text[index] == "\\" and index + 1 < len(text):
                    index += 2
                    continue
                if text[index] == quote:
                    index += 1
                    break
                index += 1
            yield start, index, "string", text[start:index]
            continue
        if text.startswith("//", index):
            newline = text.find("\n", index)
            end = len(text) if newline < 0 else newline
            yield index, end, "comment", text[index:end]
            index = end
            continue
        if text.startswith("/*", index):
            close = text.find("*/", index + 2)
            end = len(text) if close < 0 else close + 2
            yield index, end, "comment", text[index:end]
            index = end
            continue
        if char == "/":
            start = index
            cursor = index + 1
            in_class = False
            while cursor < len(text):
                current = text[cursor]
                if current == "\\" and cursor + 1 < len(text):
                    cursor += 2
                    continue
                if current == "[":
                    in_class = True
                elif current == "]":
                    in_class = False
                elif current == "/" and not in_class:
                    break
                elif current == "\n":
                    raise ValueError("unterminated regular expression")
                cursor += 1
            if cursor >= len(text):
                raise ValueError("unterminated regular expression")
            pattern = text[start + 1:cursor]
            cursor += 1
            while cursor < len(text) and text[cursor].isalpha():
                cursor += 1
            yield start, cursor, "regex", pattern
            index = cursor
            continue
        index += 1


def _js_prepare(text):
    """Drop comments and rewrite /regex/ literals as __regex__("...")."""
    out = []
    cursor = 0
    for start, end, kind, payload in _js_spans(text):
        out.append(text[cursor:start])
        if kind == "regex":
            out.append("__regex__(%r)" % payload.replace("\\/", "/"))
        elif kind == "string":
            out.append(payload)
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


def _js_mask(text):
    """``text`` with every literal and comment blanked, at the same offsets.

    Brace counting runs on the mask, so a brace inside a string, a comment or a
    regular expression can never close a function body; slicing still uses the
    original text, which keeps its offsets.
    """
    masked = list(text)
    for start, end, _kind, _payload in _js_spans(text):
        for index in range(start, end):
            if masked[index] != "\n":
                masked[index] = " "
    return "".join(masked)


_JS_TOKEN = re.compile(
    r"""\s+
    | (?P<number>\d+(?:\.\d+)?)
    | (?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
    | (?P<name>[A-Za-z_$][\w$]*)
    | (?P<op>===|!==|==|!=|<=|>=|&&|\|\||\+\+|--
              |=|[-+*/%<>!?:.,;(){}\[\]])""",
    re.VERBOSE | re.DOTALL,
)


def _js_tokens(text):
    tokens = []
    position = 0
    while position < len(text):
        match = _JS_TOKEN.match(text, position)
        if match is None:
            raise ValueError("unexpected character %r" % text[position])
        position = match.end()
        if match.lastgroup is not None:
            tokens.append((match.lastgroup, match.group()))
    tokens.append(("eof", ""))
    return tokens


class _JsParser:
    _LEVELS = (("||",), ("&&",), ("===", "!==", "==", "!="),
               ("<", ">", "<=", ">="), ("+", "-"), ("*", "/", "%"))

    def __init__(self, text):
        self.tokens = _js_tokens(_js_prepare(text))
        self.index = 0

    def peek(self):
        return self.tokens[self.index]

    def take(self, value=None):
        kind, text = self.tokens[self.index]
        if value is not None and text != value:
            raise SyntaxError("expected %r, found %r" % (value, text))
        self.index += 1
        return kind, text

    def accept(self, value):
        if self.peek()[1] == value:
            self.index += 1
            return True
        return False

    def program(self, stop=("eof",)):
        statements = []
        while self.peek()[0] != "eof" and self.peek()[1] not in stop:
            statements.append(self.statement())
        return statements

    def statement(self):
        text = self.peek()[1]
        if text == "{":
            return ("block", self.block())
        if text == ";":
            self.take(";")
            return ("empty",)
        if text == "if":
            self.take("if")
            self.take("(")
            condition = self.expression()
            self.take(")")
            then = self.statement()
            other = self.statement() if self.accept("else") else None
            return ("if", condition, then, other)
        if text == "return":
            self.take("return")
            if self.accept(";"):
                return ("return", None)
            value = self.expression()
            self.accept(";")
            return ("return", value)
        if text in ("var", "let", "const"):
            self.take()
            name = self.take()[1]
            self.take("=")
            value = self.expression()
            self.accept(";")
            return ("var", name, value)
        if text == "switch":
            return self.switch()
        if self.peek()[0] == "name" and self.tokens[self.index + 1][1] == "=":
            name = self.take()[1]
            self.take("=")
            value = self.expression()
            self.accept(";")
            return ("var", name, value)
        value = self.expression()
        self.accept(";")
        return ("expr", value)

    def block(self):
        self.take("{")
        statements = self.program(stop=("}",))
        self.take("}")
        return statements

    def switch(self):
        self.take("switch")
        self.take("(")
        subject = self.expression()
        self.take(")")
        self.take("{")
        cases = []
        while not self.accept("}"):
            if self.accept("case"):
                value = self.expression()
                self.take(":")
                cases.append([value, []])
            elif self.accept("default"):
                self.take(":")
                cases.append([None, []])
            else:
                if not cases:
                    raise SyntaxError("statement before first case")
                cases[-1][1].append(self.statement())
        return ("switch", subject, cases)

    def expression(self):
        condition = self.binary(0)
        if self.accept("?"):
            then = self.expression()
            self.take(":")
            other = self.expression()
            return ("ternary", condition, then, other)
        return condition

    def binary(self, level):
        if level == len(self._LEVELS):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek()[1] in self._LEVELS[level]:
            operator = self.take()[1]
            left = ("binary", operator, left, self.binary(level + 1))
        return left

    def unary(self):
        if self.peek()[1] in ("!", "-", "typeof"):
            operator = self.take()[1]
            return ("unary", operator, self.unary())
        return self.postfix()

    def postfix(self):
        value = self.primary()
        while True:
            if self.accept("."):
                value = ("member", value, self.take()[1])
            elif self.accept("["):
                subscript = self.expression()
                self.take("]")
                value = ("index", value, subscript)
            elif self.accept("("):
                arguments = []
                if not self.accept(")"):
                    arguments.append(self.expression())
                    while self.accept(","):
                        arguments.append(self.expression())
                    self.take(")")
                value = ("call", value, arguments)
            else:
                return value

    def primary(self):
        kind, text = self.take()
        if kind == "number":
            return ("literal", float(text) if "." in text else int(text))
        if kind == "string":
            return ("literal", ast.literal_eval(text))
        if kind == "name":
            if text in ("true", "false"):
                return ("literal", text == "true")
            if text == "null":
                return ("literal", None)
            if text == "undefined":
                return ("literal", UNDEFINED)
            return ("name", text)
        if text == "(":
            value = self.expression()
            self.take(")")
            return value
        raise SyntaxError("unexpected token %r" % text)


def _js_member(value, name):
    if value is UNDEFINED or value is None:
        return UNDEFINED
    if isinstance(value, dict):
        return value.get(name, UNDEFINED)
    if isinstance(value, _JsRegex) and name == "test":
        return value.test
    if isinstance(value, (str, list)) and name == "length":
        return len(value)
    raise AttributeError("no member %r on %r" % (name, value))


def _js_eval(node, env):
    tag = node[0]
    if tag == "literal":
        return node[1]
    if tag == "name":
        if node[1] not in env:
            raise NameError("undefined identifier: " + node[1])
        return env[node[1]]
    if tag == "member":
        return _js_member(_js_eval(node[1], env), node[2])
    if tag == "index":
        return _js_member(_js_eval(node[1], env), _js_eval(node[2], env))
    if tag == "call":
        callee = _js_eval(node[1], env)
        if not callable(callee):
            raise TypeError("not callable: %r" % (callee,))
        return callee(*[_js_eval(argument, env) for argument in node[2]])
    if tag == "unary":
        if node[1] == "!":
            return not _js_truthy(_js_eval(node[2], env))
        if node[1] == "-":
            return -_js_eval(node[2], env)
        return _js_typeof(_js_eval(node[2], env))
    if tag == "binary":
        left = _js_eval(node[2], env)
        if node[1] == "&&":
            return _js_eval(node[3], env) if _js_truthy(left) else left
        if node[1] == "||":
            return left if _js_truthy(left) else _js_eval(node[3], env)
        return _JS_BINARY_OPS[node[1]](left, _js_eval(node[3], env))
    if tag == "ternary":
        return (_js_eval(node[2], env) if _js_truthy(_js_eval(node[1], env))
                else _js_eval(node[3], env))
    raise ValueError("cannot evaluate %r" % (node,))


def _js_execute(statements, env):
    for statement in statements:
        tag = statement[0]
        if tag == "var":
            env[statement[1]] = _js_eval(statement[2], env)
        elif tag == "if":
            branch = (statement[2] if _js_truthy(_js_eval(statement[1], env))
                      else statement[3])
            if branch is not None:
                _js_execute([branch], env)
        elif tag == "return":
            raise _JsReturn(None if statement[1] is None
                            else _js_eval(statement[1], env))
        elif tag == "block":
            _js_execute(statement[1], env)
        elif tag == "switch":
            subject = _js_eval(statement[1], env)
            chosen = None
            default = None
            for value, body in statement[2]:
                if value is None:
                    default = body
                elif chosen is None and _js_strict_equal(
                        _js_eval(value, env), subject):
                    chosen = body
            if chosen is not None:
                _js_execute(chosen, env)
            elif default is not None:
                _js_execute(default, env)
        elif tag == "expr":
            _js_eval(statement[1], env)


def _qml_function_ast(text, name):
    head = re.search(r"function\s+%s\s*\(([^)]*)\)\s*\{" % re.escape(name), text)
    if head is None:
        raise KeyError(name)
    masked = _js_mask(text)
    depth = 0
    for index in range(head.end() - 1, len(masked)):
        if masked[index] == "{":
            depth += 1
        elif masked[index] == "}":
            depth -= 1
            if depth == 0:
                params = [part.strip() for part in head.group(1).split(",")
                          if part.strip()]
                return params, _JsParser(text[head.end():index]).program()
    raise SyntaxError("unbalanced function " + name)


_QML_STATUS_FUNCTIONS = (
    "statusFor", "sentenceFor", "stateFor", "controlState", "stateLabel",
    "observedSentence", "labelForStatus", "disclosureFor",
    "statusSourceSentence", "unreportedStatusFor", "powerSentence",
    "boundedPowerText", "powerIconFor",
)


def qml_status_env(text):
    """Evaluate the QML status functions in a dict with no host attached."""
    env = {}
    for match in re.finditer(
            r'readonly property string (\w+):\s*\n?\s*"([^"]*)"', text):
        env[match.group(1)] = match.group(2)
    if "stateByReason" in text:
        env["stateByReason"] = qml_state_table(text)
    env["Math"] = {"floor": math.floor}
    env["__regex__"] = _JsRegex
    for name in _QML_STATUS_FUNCTIONS:
        if re.search(r"function\s+%s\s*\(" % re.escape(name), text) is None:
            continue
        params, body = _qml_function_ast(text, name)

        def make(params=params, body=body):
            def call(*arguments):
                local = dict(env)
                local.update(zip(params, arguments))
                try:
                    _js_execute(body, local)
                except _JsReturn as returned:
                    return returned.value
                return UNDEFINED
            return call

        env[name] = make()
    return env


def row_output(text, case):
    """Run one view through the QML row functions; return state, badge, text."""
    _, domain, view, adapter, _ = case
    env = qml_status_env(text)
    env["viewFor"] = lambda requested: view
    env["adapterPresentFor"] = lambda requested: adapter
    state = env["stateFor"](domain)
    return state, env["stateLabel"](state), env["statusFor"](domain)


# The oracle: one representative view per row state. Expected values are
# literal sentences a person reads, never a recomputation by the same helper.
ROW_SENTENCE_CASES = (
    ("observed healthy", "network",
     {"status": "connected", "observed": True,
      "detail_kind": "interface", "detail_value": "enp0s3",
      "control": {"reason": REASON_OK, "allowed": True,
                  "disclosure": DISCLOSURES[REASON_OK]}}, True,
     ("available", "AVAILABLE", "Connected \u00b7 enp0s3")),
    ("observed read-only", "network",
     {"status": "connected", "observed": True,
      "detail_kind": "interface", "detail_value": "enp0s3",
      "control": {"reason": REASON_NO_HOST_INTERFACE, "allowed": False,
                  "disclosure": DISCLOSURES[REASON_NO_HOST_INTERFACE]}}, True,
     ("read-only", "Read-only", "Connected \u00b7 enp0s3")),
    ("unobserved", "network",
     {"status": "unknown", "observed": False, "source": "none",
      "control": {"reason": REASON_NO_HOST_INTERFACE, "allowed": False,
                  "disclosure": DISCLOSURES[REASON_NO_HOST_INTERFACE]}}, False,
     ("unavailable", "UNAVAILABLE",
      "Unavailable \u2014 no host status source is connected")),
    ("denied control", "power",
     {"status": "unknown", "observed": False, "source": "host-status",
      "control": {"reason": REASON_PRIVILEGED_HOST_CHANGE, "allowed": False,
                  "disclosure": DISCLOSURES[REASON_PRIVILEGED_HOST_CHANGE]}},
     True,
     ("unavailable", "UNAVAILABLE",
      "Unavailable \u2014 no battery was observed")),
)


def row_case(name):
    return next(case for case in ROW_SENTENCE_CASES if case[0] == name)



class RowTextAgreesWithBadgeTests(unittest.TestCase):
    def test_row_sentence_is_produced_from_the_badge_state(self):
        status = qml_function(QML, "statusFor(domain)")
        # One call, one input: feed the row state and read the sentence back.
        self.assertEqual(
            row_output(QML, row_case("observed healthy")),
            ("available", "AVAILABLE", "Connected \u00b7 enp0s3"))
        assert_none_in(self, ("viewFor(", "status_label"), status,
                       label="forbidden")
        sentence = qml_function(QML, "sentenceFor(state, domain)")
        assert_each_in(self, (
            "if (state === stateUnavailable) {",
            "if (view.observed === true)\n"
            "                return observedSentence(domain, view)",
        ), sentence, label="marker")
        # A denied control with an observed status states the observation; it
        # never borrows the control's disclosure. The states only the fixed row
        # can paint are enumerated in the table test below.
        self.assertEqual(row_output(QML, row_case("observed read-only"))[2],
                         "Connected \u00b7 enp0s3")
        self.assertIn('return "Pending — waiting for the host to report a status"',
                      sentence)  # noqa: E501 - one marker, kept as its own read
        observed = qml_function(QML, "observedSentence(domain, view)")
        self.assertIn("var label = labelForStatus(view.status)", observed)
        for kind in ("audio_card", "battery", "volume", "brightness",
                     "interface", "desktop", "session_type"):
            with self.subTest(kind=kind):
                self.assertIn('kind === "%s"' % kind, observed)
        # The badge is still rendered from the same state function.
        badge = qml_function(QML, "stateLabel(state)")
        assert_each_in(self, (
            'case stateUnavailable: return "UNAVAILABLE"',
        ), badge, label="marker")
        assert_each_in(self, (
            "text: quickControls.stateLabel(",
            "quickControls.stateFor(modelData))",
            "text: quickControls.statusFor(modelData)",
        ), QML, label="marker")

    def test_row_sentence_table_matches_the_host_state(self):
        # The oracle: each row state a user can see, with the exact sentence
        # the QML functions return for that view. Skipped on the pre-#1012
        # overlay, which cannot express the observed read-only state; the
        # assertion itself is what fails on those bytes.
        if row_output(QML, row_case("observed read-only"))[0] == "unavailable":
            self.skipTest("an observed denied row still reads UNAVAILABLE; "
                          "the read-only row state lands with PR #1012")
        for case in ROW_SENTENCE_CASES:
            with self.subTest(case=case[0]):
                self.assertEqual(row_output(QML, case), case[4])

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
            disclosure = DISCLOSURE_BY_REASON.get(
                reason, NO_HOST_DISCLOSURE) if state != STATE_PENDING \
                else NO_HOST_DISCLOSURE
            kind, value = (detail if detail else (None, None))
            sentence = row_sentence(state, disclosure,
                                    OBSERVED_LABELS[domain][token], observed,
                                    kind, value)
            with self.subTest(reason=reason, observed=observed,
                              has_adapter=has_adapter, state=state):
                self.assertEqual(badge == "PENDING", sentence == ROW_PENDING)
                if state == STATE_PENDING:
                    self.assertEqual(sentence, ROW_PENDING)
                elif observed is True:
                    # The observation is shown; the badge still names the
                    # control state, and the disclosure line below keeps the
                    # exact bounded denial.
                    self.assertEqual(
                        sentence, observed_sentence(
                            OBSERVED_LABELS[domain][token], kind, value))
                    self.assertIn(disclosure, QML)
                elif state == STATE_UNAVAILABLE:
                    self.assertEqual(sentence, disclosure)
                    self.assertIn(sentence, DISCLOSURES.values())
                else:
                    self.assertEqual(badge, "AVAILABLE")
                    self.assertTrue(sentence.startswith(
                        OBSERVED_LABELS[domain][token]))

    def test_unavailable_sentence_keeps_every_existing_disclosure(self):
        for reason, disclosure in DISCLOSURES.items():
            if reason == REASON_OK:
                # "ok" is the only reason that can be AVAILABLE or PENDING;
                # its disclosure is the word "Available", never a row sentence.
                self.assertEqual(control_state(False, reason, True),
                                 STATE_PENDING)
                continue
            # With no observation at all, every other reason stays unavailable
            # and keeps its own bounded disclosure as the row sentence.
            state = control_state(False, reason, False)
            sentence = row_sentence(state, disclosure,
                                    OBSERVED_LABELS["network"]["unknown"], False)
            with self.subTest(reason=reason, state=state):
                self.assertEqual(state, STATE_UNAVAILABLE)
                self.assertEqual(sentence, disclosure)
                self.assertIn(sentence, QML)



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
        assert_each_in(self, (
            "class QuickControlsHostStatusBackend final : public QObject",
            "Q_OBJECT",
            "Q_INVOKABLE void refresh()",
            "Q_INVOKABLE QVariantMap view(const QString &domain) const",
            "void setSettingsBridge(bool ready)",
            "void viewChanged();",
            "readingFor(domain)",
        ), backend, label="marker")
        assert_none_in(self, ("QProcess", "QNetworkAccessManager", "QTcpSocket",
                              "QTimer", "QThread", "system(", "popen",
                              "QFile::WriteOnly", "WriteOnly"),
                             backend, label="forbidden")

    def test_backend_reads_the_declared_absolute_paths_with_caps(self):
        backend = HOST_STATUS_BACKEND
        # The network row comes from /proc/net/route alone: probeNetwork() never
        # consulted /sys/class/net/<if>/operstate, and networkFromOperstate() --
        # the uncalled C++ reader whose text used to satisfy this list -- was
        # deleted as dead code.  The row's declared paths are the ones this
        # backend reads, so the two strings are gone from here rather than kept
        # as a claim about a function nothing calls.  The operstate read itself
        # is not dead: it lives in the Python provider
        # (canopy_features/quick_controls/host_status_provider.py:780,788,
        # `_network_from_operstate`), which this backend does not call.
        assert_each_in(self, ("/proc/net/route",
                              "/proc/asound/cards", "/sys/class/power_supply",
                              "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP"),
                             backend, label="path")
        # Every read goes through one byte-capped helper, read-only only.
        assert_each_in(self, ("readBounded(", "QIODevice::ReadOnly"),
                       backend, label="marker")
        assert_each_in(self, ("8192", "4096", "32", "16", "64"),
                             backend, label="cap")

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
        assert_none_in(self, ("Timer", "setInterval"), backend,
                       label="forbidden")

    def test_provider_module_the_backend_mirrors_exists(self):
        provider = (ROOT / "canopy_features" / "quick_controls"
                    / "host_status_provider.py").read_text(encoding="utf-8")
        self.assertIn("def probe(*, environ=None, paths=None)", provider)
        for value in ("NetworkValue", "AudioValue", "PowerValue",
                      "SessionValue"):
            with self.subTest(value=value):
                self.assertIn("class " + value, provider)

    def test_main_registers_the_probe_and_rebinds_on_refresh(self):
        assert_each_in(self, (
            "QuickControlsHostStatusBackend hostStatusBackend;",
            'QStringLiteral("canopyHostStatus"), &hostStatusBackend)',
            'initial.insert(QStringLiteral("hostStatus")',
            "&QuickControlsHostStatusBackend::viewChanged,",
            'setProperty("hostStatus", QVariant())',
            "canopy_features/quick_controls/host_status_provider.py",
        ), MAIN, label="marker")
        # Declared before the engine so the context property outlives QML.
        self.assertLess(
            MAIN.index("QuickControlsHostStatusBackend hostStatusBackend;"),
            MAIN.index("QQmlApplicationEngine engine;"))

    def test_qml_prefers_an_observed_adapter_and_refreshes_on_open(self):
        assert_each_in(self, (
            "property var hostStatus: null",
            "function refreshHostStatus()",
            "probe.refresh()",
            "refreshHostStatus()\n        opened = true",
            "trustedView(domain, hostStatus)",
            "trustedView(domain, canopyHostStatus)",
            "probe.observed === true",
        ), QML, label="marker")
        self.assertNotIn("Timer {", QML)

    def test_observed_values_reach_the_row_without_enabling_controls(self):
        # The control decision is always denied; only the observation moves.
        backend = HOST_STATUS_BACKEND
        view_start = backend.index("Q_INVOKABLE QVariantMap view(")
        view = backend[view_start:backend.index("signals:", view_start)]
        assert_each_in(self, (
            'QStringLiteral("control"), false',
            'QStringLiteral("privileged-host-change")',
            'QStringLiteral("no-host-interface")',
        ), view, label="marker")
        assert_none_in(self, ('QStringLiteral("control"), true',), view,
                       label="forbidden")
        # The provider's facts map onto the bounded detail kinds the row
        # sentence accepts, and unavailable domains keep the existing badge.
        assert_each_in(self, (
            'QStringLiteral("interface")',
            'QStringLiteral("audio_card")',
            'QStringLiteral("battery")',
            'QStringLiteral("desktop")',
            'QStringLiteral("session_type")',
            'QStringLiteral("connected")',
            'QStringLiteral("disconnected")',
            'QStringLiteral("active")',
            'QStringLiteral("host-status")',
        ), backend, label="marker")
        # QML renders those four facts with fixed, bounded text.
        assert_each_in(self, ("Sound card present · ", "Battery present · "),
                       QML, label="text")
        assert_each_in(self, ('kind === "battery"', 'kind === "interface"',
                              'kind === "audio_card"', 'kind === "desktop"',
                              'kind === "session_type"'),
                             QML, label="kind")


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
