"""Contract tests for the pure EWMH window-management boundary.

The module decides whether an EWMH property read or client message would be
allowed and with what arguments.  It never executes anything tested here: no
X server, no D-Bus, no compositor and no subprocess is part of the module.

Every refusal is asserted by its named code.  ``BASELINE_JSON`` is the decision
trace captured from the module *before* this hardening change; the differential
test replays those exact vectors so no accepted decision can move silently.
"""
from pathlib import Path
import ast
import json
import subprocess
import sys
import types
import unittest
from dataclasses import FrozenInstanceError

from canopy_features.windows import native_window_management as contract
from canopy_features.windows.native_window_management import (
    CLIENT_MESSAGE_POLICIES, EWMH_ACTIVE_WINDOW, EWMH_CLIENT_LIST,
    EWMH_CURRENT_DESKTOP, EWMH_DESKTOP_NAMES, EWMH_SUPPORTED,
    FACILITY_EWMH, FACILITY_KWIN, ContractError, ManagerClosed,
    NativeCommand, NativeWindowManager, PropertyPolicy, RecoveryPlan,
    SnapshotError, parse_snapshot,
)

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

MODULE_PATH = Path(__file__).resolve().parents[1] / "canopy_features" / "windows" / "native_window_management.py"
REPO_ROOT = Path(__file__).resolve().parents[1]

# Captured from the pre-change module.  Do not regenerate from the module under
# test: this is the independent reference side of the differential.
BASELINE_JSON = r"""{"closed_rejects":{"dict":{"after":{"message":"native window manager is closed","raised":"ManagerClosed"},"before":{"message":"no authoritative snapshot has been supplied","raised":"SnapshotError"},"closed":true}},"command_bad_ewmh_property":{"message":"EWMH property is not allowlisted","raised":"SnapshotError"},"command_bad_facility":{"message":"unapproved command facility","raised":"SnapshotError"},"command_bad_intent":{"message":"invalid command intent","raised":"SnapshotError"},"command_bad_kwin_operation":{"message":"KWin operation is not allowlisted","raised":"SnapshotError"},"history_bounded":{"dict":{"arguments":[["0x11"],["0x11"]],"count":2}},"observe_rejections":{"dict":{"results":["read-back workspace is not in the snapshot","read-back window is off the current workspace","read-back window must be a string","read-back workspace must be a string"],"state":"{'schema': 1, 'source': 'kwin-dbus+ewmh', 'current_workspace': 'code', 'active_window': '0x10', 'workspace_count': 2, 'window_count': 3, 'history_count': 0, 'rejections': 4, 'observation': 'NOT_PERFORMED', 'runtime': 'NOT_RUN', 'screen_reader': 'NOT_RUN', 'duplicate_compositors': 0}"}},"observe_switch":{"value":"{'schema': 1, 'source': 'kwin-dbus+ewmh', 'current_workspace': 'docs', 'active_window': '0x20', 'workspace_count': 2, 'window_count': 3, 'history_count': 0, 'rejections': 0, 'observation': 'NOT_PERFORMED', 'runtime': 'NOT_RUN', 'screen_reader': 'NOT_RUN', 'duplicate_compositors': 0}"},"plan_activate_nonstring":{"message":"activation requires a string window id","raised":"SnapshotError"},"plan_activate_offworkspace":{"plan":{"command":null,"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"no_command","reason":"off_workspace_window","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"plan_activate_unknown":{"plan":{"command":null,"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"no_command","reason":"unknown_window","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"plan_activate_visible":{"plan":{"command":{"arguments":["0x11"],"executed":false,"facility":"ewmh-x11","intent":"activate","operation":"_NET_ACTIVE_WINDOW","verify_property":"_NET_ACTIVE_WINDOW"},"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"planned","reason":"window_visible","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"plan_outcome_command_disagree":{"message":"plan outcome and command disagree","raised":"SnapshotError"},"plan_recover_10":{"plan":{"command":{"arguments":["0x11"],"executed":false,"facility":"ewmh-x11","intent":"recover_focus","operation":"_NET_ACTIVE_WINDOW","verify_property":"_NET_ACTIVE_WINDOW"},"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"planned","reason":"fallback_from_snapshot","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"plan_recover_11":{"plan":{"command":{"arguments":["0x10"],"executed":false,"facility":"ewmh-x11","intent":"recover_focus","operation":"_NET_ACTIVE_WINDOW","verify_property":"_NET_ACTIVE_WINDOW"},"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"planned","reason":"fallback_from_snapshot","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"plan_recover_no_fallback":{"plan":{"command":null,"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"no_command","reason":"no_eligible_fallback","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"plan_switch_current":{"plan":{"command":null,"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"no_command","reason":"already_on_workspace","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"plan_switch_docs":{"plan":{"command":{"arguments":[2],"executed":false,"facility":"kwin-dbus","intent":"switch_workspace","operation":"setCurrentDesktop","verify_property":"currentDesktop"},"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"planned","reason":"capability_granted","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"plan_switch_unknown":{"plan":{"command":null,"duplicate_compositors":0,"observation":"NOT_PERFORMED","outcome":"no_command","reason":"unknown_workspace","runtime":"NOT_RUN","schema":1,"screen_reader":"NOT_RUN"}},"snapshot_lookup_type_safe":{"message":"window lookup requires a string","raised":"SnapshotError"},"snapshot_reject_absent_active":{"message":"active window is not in the snapshot","raised":"SnapshotError"},"snapshot_reject_absent_current":{"message":"current workspace is not in the inventory","raised":"SnapshotError"},"snapshot_reject_bool_ordinal":{"message":"invalid workspace ordinal","raised":"SnapshotError"},"snapshot_reject_control_identifier":{"message":"unsafe workspace identifier","raised":"SnapshotError"},"snapshot_reject_duplicate_window":{"message":"duplicate window id","raised":"SnapshotError"},"snapshot_reject_duplicate_workspace":{"message":"duplicate workspace identifier","raised":"SnapshotError"},"snapshot_reject_offworkspace_active":{"message":"active window is not on the current workspace","raised":"SnapshotError"},"snapshot_reject_scalar_collections":{"value":["workspaces must be an ordered sequence","workspaces must be an ordered sequence","workspaces must be an ordered sequence","workspaces must be an ordered sequence","workspaces must be an ordered sequence"]},"snapshot_state":{"value":"{'schema': 1, 'source': 'kwin-dbus+ewmh', 'current_workspace': 'code', 'active_window': '0x10', 'workspace_count': 2, 'window_count': 3, 'history_count': 0, 'rejections': 0, 'observation': 'NOT_PERFORMED', 'runtime': 'NOT_RUN', 'screen_reader': 'NOT_RUN', 'duplicate_compositors': 0}"},"snapshot_valid_inventory":{"tuple":[["code",1,"Code"],["docs",2,"Docs"]]}}"""


def snapshot(*, current="code", active="0x10", windows=None, workspaces=None):
    return parse_snapshot({
        "source": "kwin-dbus+ewmh",
        "workspaces": [
            {"identifier": "code", "ordinal": 1, "name": "Code"},
            {"identifier": "docs", "ordinal": 2, "name": "Docs"},
        ] if workspaces is None else workspaces,
        "windows": [
            {"window_id": "0x10", "workspace": "code", "title": "Editor"},
            {"window_id": "0x11", "workspace": "code", "title": "Terminal"},
            {"window_id": "0x20", "workspace": "docs", "title": "Reader"},
        ] if windows is None else windows,
        "current_workspace": current,
        "active_window": active,
    })


def capture(fn):
    """Serialize one decision the same way the frozen baseline did."""
    try:
        value = fn()
    except SnapshotError as exc:
        # ContractError is a SnapshotError: the decision is still a refusal.
        return {"raised": "SnapshotError", "message": str(exc)}
    except ManagerClosed as exc:
        return {"raised": "ManagerClosed", "message": str(exc)}
    if isinstance(value, RecoveryPlan):
        return {"plan": {
            "outcome": value.outcome,
            "reason": value.reason,
            "command": None if value.command is None else {
                "intent": value.command.intent,
                "facility": value.command.facility,
                "operation": value.command.operation,
                "arguments": list(value.command.arguments),
                "verify_property": value.command.verify_property,
                "executed": value.command.to_dict()["executed"],
            },
            "schema": value.schema,
            "observation": value.observation,
            "runtime": value.runtime,
            "screen_reader": value.screen_reader,
            "duplicate_compositors": value.duplicate_compositors,
        }}
    if isinstance(value, tuple):
        return {"tuple": list(value)}
    if isinstance(value, list):
        return {"value": value}
    if isinstance(value, dict):
        return {"dict": {key: value[key] for key in value}}
    return {"value": value if isinstance(value, (str, int, float, bool, type(None))) else str(value)}


def decision_cases():
    """The 30 pre-existing vectors, reconstructed with the same inputs."""
    cases = {}

    def case(name):
        def register(fn):
            cases[name] = fn
            return fn
        return register

    @case("snapshot_valid_inventory")
    def _():
        return NativeWindowManager(snapshot()).workspace_inventory()

    @case("snapshot_state")
    def _():
        return NativeWindowManager(snapshot()).snapshot_state()

    @case("snapshot_reject_scalar_collections")
    def _():
        results = []
        for bad in ("code", b"code", {"identifier": "code"}, {1, 2}, 7):
            try:
                parse_snapshot({
                    "source": "kwin-dbus+ewmh", "workspaces": bad, "windows": (),
                    "current_workspace": "code", "active_window": "",
                })
            except SnapshotError as exc:
                results.append(str(exc))
            else:
                results.append("accepted")
        return results

    @case("snapshot_reject_duplicate_workspace")
    def _():
        return parse_snapshot({
            "source": "kwin-dbus+ewmh",
            "workspaces": [{"identifier": "a", "ordinal": 1, "name": "A"},
                           {"identifier": "a", "ordinal": 2, "name": "B"}],
            "windows": (), "current_workspace": "a", "active_window": "",
        })

    @case("snapshot_reject_duplicate_window")
    def _():
        return snapshot(windows=[
            {"window_id": "0x10", "workspace": "code", "title": "A"},
            {"window_id": "0x10", "workspace": "code", "title": "B"},
        ])

    @case("snapshot_reject_absent_current")
    def _():
        return snapshot(current="absent")

    @case("snapshot_reject_absent_active")
    def _():
        return snapshot(active="0x999")

    @case("snapshot_reject_offworkspace_active")
    def _():
        return snapshot(active="0x20")

    @case("snapshot_reject_control_identifier")
    def _():
        return parse_snapshot({
            "source": "kwin-dbus+ewmh", "workspaces": [], "windows": [],
            "current_workspace": "co\u200bde", "active_window": "",
        })

    @case("snapshot_reject_bool_ordinal")
    def _():
        return parse_snapshot({
            "source": "kwin-dbus+ewmh",
            "workspaces": [{"identifier": "a", "ordinal": True, "name": "A"}],
            "windows": (), "current_workspace": "a", "active_window": "",
        })

    @case("snapshot_lookup_type_safe")
    def _():
        manager = NativeWindowManager(snapshot())
        return [manager.snapshot.window(["0x10"]), manager.snapshot.workspace(None)]

    @case("plan_switch_docs")
    def _():
        return NativeWindowManager(snapshot()).plan_workspace_switch("docs")

    @case("plan_switch_current")
    def _():
        return NativeWindowManager(snapshot()).plan_workspace_switch("code")

    @case("plan_switch_unknown")
    def _():
        return NativeWindowManager(snapshot()).plan_workspace_switch("missing")

    @case("plan_activate_visible")
    def _():
        return NativeWindowManager(snapshot()).plan_activation("0x11")

    @case("plan_activate_offworkspace")
    def _():
        return NativeWindowManager(snapshot()).plan_activation("0x20")

    @case("plan_activate_unknown")
    def _():
        return NativeWindowManager(snapshot()).plan_activation("0x99")

    @case("plan_activate_nonstring")
    def _():
        return NativeWindowManager(snapshot()).plan_activation(16)

    @case("plan_recover_10")
    def _():
        return NativeWindowManager(snapshot()).plan_focus_recovery("0x10")

    @case("plan_recover_11")
    def _():
        return NativeWindowManager(snapshot()).plan_focus_recovery("0x11")

    @case("plan_recover_no_fallback")
    def _():
        return NativeWindowManager(snapshot(windows=[
            {"window_id": "0x10", "workspace": "code", "title": "Editor"},
            {"window_id": "0x20", "workspace": "docs", "title": "Reader"},
        ])).plan_focus_recovery("0x10")

    @case("command_bad_facility")
    def _():
        return NativeCommand("activate", "shell-exec", "rm", (), "x")

    @case("command_bad_kwin_operation")
    def _():
        return NativeCommand("activate", FACILITY_KWIN, "killWindow", (),
                             "currentDesktop")

    @case("command_bad_ewmh_property")
    def _():
        return NativeCommand("activate", FACILITY_EWMH, "_NET_WM_NAME", (),
                             EWMH_ACTIVE_WINDOW)

    @case("command_bad_intent")
    def _():
        return NativeCommand("planned", FACILITY_EWMH, EWMH_ACTIVE_WINDOW, (),
                             EWMH_ACTIVE_WINDOW)

    @case("plan_outcome_command_disagree")
    def _():
        return RecoveryPlan("planned", "x", None)

    @case("observe_switch")
    def _():
        manager = NativeWindowManager(snapshot())
        manager.observe(current_workspace="docs", active_window="0x20")
        return manager.snapshot_state()

    @case("observe_rejections")
    def _():
        manager = NativeWindowManager(snapshot())
        results = []
        for kwargs in ({"current_workspace": "other"}, {"active_window": "0x20"},
                       {"active_window": ["0x10"]}, {"current_workspace": 2}):
            try:
                manager.observe(**kwargs)
            except SnapshotError as exc:
                results.append(str(exc))
            else:
                results.append("accepted")
        return {"results": results, "state": manager.snapshot_state()}

    @case("history_bounded")
    def _():
        manager = NativeWindowManager(snapshot(), history_limit=2)
        manager.plan_workspace_switch("docs")
        manager.plan_activation("0x11")
        manager.plan_focus_recovery("0x10")
        return {"count": len(manager.history),
                "arguments": [command.arguments for command in manager.history]}

    @case("closed_rejects")
    def _():
        manager = NativeWindowManager()
        first = capture(manager.workspace_inventory)
        manager.ingest(snapshot())
        manager.close()
        second = capture(manager.workspace_inventory)
        return {"before": first, "after": second, "closed": manager.closed}

    return cases


class DifferentialTests(unittest.TestCase):
    def test_every_pre_existing_decision_is_unchanged(self):
        baseline = json.loads(BASELINE_JSON)
        cases = decision_cases()
        self.assertEqual(set(baseline), set(cases))
        moved = []
        for name in sorted(cases):
            with self.subTest(vector=name):
                actual = json.loads(json.dumps(capture(cases[name]), default=str))
                if actual != baseline[name]:
                    moved.append((name, baseline[name], actual))
        self.assertEqual(moved, [], "pre-existing decisions moved")
        self.assertEqual(len(cases), 30)


class EnumerationTests(unittest.TestCase):
    def test_every_ewmh_property_has_an_explicit_treatment(self):
        expected = {
            EWMH_ACTIVE_WINDOW: (
                "activation-target-and-readback", "window-id", 8, True, True),
            EWMH_CLIENT_LIST: (
                "inventory-read-only", "window-id-list", 2048, False, False),
            EWMH_CURRENT_DESKTOP: (
                "workspace-readback-and-switch-target", "desktop-index", 4, True, False),
            EWMH_DESKTOP_NAMES: (
                "inventory-read-only", "utf8-name-list", 8192, False, False),
            EWMH_SUPPORTED: (
                "capability-read-only", "atom-list", 2048, False, False),
        }
        self.assertEqual(set(contract.PROPERTY_POLICIES), set(expected))
        self.assertEqual(contract.EWMH_PROPERTIES, frozenset(expected))
        for name, fields in expected.items():
            with self.subTest(property=name):
                policy = contract.property_policy(name)
                self.assertIsInstance(policy, PropertyPolicy)
                self.assertEqual(policy.name, name)
                self.assertEqual(
                    (policy.treatment, policy.payload_kind, policy.payload_bound,
                     policy.readback, policy.activation_target), fields)

    def test_every_ewmh_client_message_has_an_explicit_treatment(self):
        expected = {
            EWMH_ACTIVE_WINDOW: ("activate", "window", "window_id"),
            EWMH_CURRENT_DESKTOP: ("switch_workspace", "root", "desktop_index"),
        }
        self.assertEqual(set(contract.CLIENT_MESSAGE_POLICIES), set(expected))
        self.assertEqual(contract.EWMH_CLIENT_MESSAGES, frozenset(expected))
        for name, fields in expected.items():
            with self.subTest(message=name):
                policy = contract.client_message_policy(name)
                self.assertEqual(policy.name, name)
                self.assertEqual((policy.intent, policy.target, policy.argument), fields)

    def test_rejection_codes_are_exhaustively_declared(self):
        self.assertEqual(set(contract.REJECTION_CODES), {
            "unknown_property", "unknown_client_message", "invalid_window_id",
            "invalid_desktop_count", "desktop_index_out_of_range",
            "invalid_property_payload", "property_payload_over_bound",
            "invalid_string", "string_contains_control", "string_over_bound",
            "invalid_sequence_number", "sequence_regression",
            "invalid_command_intent", "unapproved_facility",
            "invalid_command_operation", "unknown_capability_method",
            "unknown_verification_property",
        })
        self.assertTrue(all(contract.REJECTION_CODES.values()))

    def test_policy_tables_are_immutable(self):
        for table in (contract.PROPERTY_POLICIES, contract.CLIENT_MESSAGE_POLICIES):
            with self.assertRaises(TypeError):
                table[EWMH_ACTIVE_WINDOW] = None
        with self.assertRaises(FrozenInstanceError):
            contract.property_policy(EWMH_ACTIVE_WINDOW).payload_bound = 1


class RejectionCodeTests(unittest.TestCase):
    def assert_code(self, expected, fn):
        with self.assertRaises(ContractError) as caught:
            fn()
        self.assertEqual(caught.exception.code, expected)
        self.assertIn(caught.exception.code, contract.REJECTION_CODES)

    def test_unknown_property(self):
        for name in ("_NET_WM_NAME", "_NET_ACTIVE_WINDOWS", "", None, 7, b"_NET_SUPPORTED"):
            with self.subTest(name=name):
                self.assert_code("unknown_property",
                                 lambda name=name: contract.property_policy(name))

    def test_unknown_property_through_native_command(self):
        self.assert_code(
            "unknown_property",
            lambda: NativeCommand("activate", FACILITY_EWMH, "_NET_WM_NAME", (),
                                  EWMH_ACTIVE_WINDOW))

    def test_unknown_client_message(self):
        for name in ("_NET_WM_STATE", "_NET_ACTIVE_WINDOWS", "", None, 1):
            with self.subTest(name=name):
                self.assert_code("unknown_client_message",
                                 lambda name=name: contract.client_message_policy(name))

    def test_zero_window_id(self):
        self.assert_code("invalid_window_id", lambda: contract.validate_window_id(0))

    def test_negative_window_id(self):
        for value in (-1, -0x10, -(2 ** 32)):
            with self.subTest(value=value):
                self.assert_code("invalid_window_id",
                                 lambda value=value: contract.validate_window_id(value))

    def test_non_integer_window_id(self):
        for value in (1.0, "0x10", b"0x10", None, True, False, [16], object()):
            with self.subTest(value=value):
                self.assert_code("invalid_window_id",
                                 lambda value=value: contract.validate_window_id(value))

    def test_positive_window_id_is_accepted(self):
        for value in (1, 0x10, 2 ** 32 - 1):
            with self.subTest(value=value):
                self.assertEqual(contract.validate_window_id(value), value)

    def test_desktop_index_below_declared_range(self):
        self.assert_code(
            "desktop_index_out_of_range",
            lambda: contract.validate_desktop_index(-1, 4))

    def test_desktop_index_at_or_above_declared_range(self):
        for value in (4, 5, 2 ** 31):
            with self.subTest(value=value):
                self.assert_code(
                    "desktop_index_out_of_range",
                    lambda value=value: contract.validate_desktop_index(value, 4))

    def test_desktop_index_wrong_type(self):
        for value in (0.0, "0", None, True, [0]):
            with self.subTest(value=value):
                self.assert_code(
                    "desktop_index_out_of_range",
                    lambda value=value: contract.validate_desktop_index(value, 4))

    def test_declared_desktop_count_is_bounded(self):
        for count in (0, -1, contract.MAX_WORKSPACES + 1, 2.0, True, None):
            with self.subTest(count=count):
                self.assert_code(
                    "invalid_desktop_count",
                    lambda count=count: contract.validate_desktop_index(0, count))

    def test_desktop_index_inside_range_is_accepted(self):
        for count in (1, 4, contract.MAX_WORKSPACES):
            for value in (0, count - 1):
                with self.subTest(count=count, value=value):
                    self.assertEqual(
                        contract.validate_desktop_index(value, count), value)

    def test_property_payload_over_its_declared_bound(self):
        cases = {
            EWMH_ACTIVE_WINDOW: 9,
            EWMH_CURRENT_DESKTOP: 5,
            EWMH_CLIENT_LIST: 2049,
            EWMH_DESKTOP_NAMES: 8193,
            EWMH_SUPPORTED: 2049,
        }
        for name, size in cases.items():
            with self.subTest(property=name):
                self.assert_code(
                    "property_payload_over_bound",
                    lambda name=name, size=size: contract.validate_property_payload(
                        name, b"\x00" * size))

    def test_property_payload_at_declared_bound_is_accepted(self):
        for name, policy in contract.PROPERTY_POLICIES.items():
            with self.subTest(property=name):
                payload = b"\x00" * policy.payload_bound
                self.assertEqual(
                    contract.validate_property_payload(name, payload), len(payload))

    def test_property_payload_wrong_type(self):
        for payload in ("text", bytearray(b"x"), [0], 1, None):
            with self.subTest(payload=payload):
                self.assert_code(
                    "invalid_property_payload",
                    lambda payload=payload: contract.validate_property_payload(
                        EWMH_ACTIVE_WINDOW, payload))

    def test_payload_of_unknown_property_is_refused_first(self):
        self.assert_code(
            "unknown_property",
            lambda: contract.validate_property_payload("_NET_WM_NAME", b""))

    def test_string_with_control_character(self):
        for value in ("\x00", "title\n", "\x1b[31m", "tab\there", "\x7f", "\ud800"):
            with self.subTest(value=value):
                self.assert_code("string_contains_control",
                                 lambda value=value: contract.validate_text(value))

    def test_string_over_256_bytes(self):
        self.assert_code("string_over_bound",
                         lambda: contract.validate_text("a" * 257))
        # 129 two-byte characters are 258 bytes even though len() is 129.
        self.assert_code("string_over_bound",
                         lambda: contract.validate_text("\u00e9" * 129))

    def test_string_at_256_bytes_is_accepted(self):
        for value in ("a" * 256, "\u00e9" * 128):
            with self.subTest(value=value[:8]):
                self.assertEqual(contract.validate_text(value), value)

    def test_non_string_text(self):
        for value in (b"title", 7, None, ["title"], object()):
            with self.subTest(value=value):
                self.assert_code("invalid_string",
                                 lambda value=value: contract.validate_text(value))

    def test_sequence_number_going_backwards(self):
        self.assert_code("sequence_regression",
                         lambda: contract.validate_sequence(4, 5))
        self.assert_code("sequence_regression",
                         lambda: contract.validate_sequence(0, 1))

    def test_sequence_number_advancing_or_equal(self):
        self.assertEqual(contract.validate_sequence(0), 0)
        self.assertEqual(contract.validate_sequence(5, 4), 5)
        self.assertEqual(contract.validate_sequence(5, 5), 5)

    def test_invalid_sequence_number(self):
        for value in (-1, 1.0, "1", None, True):
            with self.subTest(value=value):
                self.assert_code("invalid_sequence_number",
                                 lambda value=value: contract.validate_sequence(value))

    def test_invalid_previous_sequence_number(self):
        for previous in (-1, 1.0, "1", True):
            with self.subTest(previous=previous):
                self.assert_code(
                    "invalid_sequence_number",
                    lambda previous=previous: contract.validate_sequence(2, previous))

    def test_unknown_capability_method(self):
        self.assert_code(
            "unknown_capability_method",
            lambda: NativeCommand("activate", FACILITY_KWIN, "killWindow", (),
                                  "currentDesktop"))

    def test_unapproved_facility(self):
        self.assert_code(
            "unapproved_facility",
            lambda: NativeCommand("activate", "shell-exec", "rm", (), "x"))

    def test_invalid_command_intent(self):
        self.assert_code(
            "invalid_command_intent",
            lambda: NativeCommand("planned", FACILITY_EWMH, EWMH_ACTIVE_WINDOW, (),
                                  EWMH_ACTIVE_WINDOW))

    def test_invalid_command_operation(self):
        self.assert_code(
            "invalid_command_operation",
            lambda: NativeCommand("activate", FACILITY_KWIN, "", (), "currentDesktop"))

    def test_unknown_verification_property(self):
        self.assert_code(
            "unknown_verification_property",
            lambda: NativeCommand("activate", FACILITY_EWMH, EWMH_ACTIVE_WINDOW, (),
                                  EWMH_CURRENT_DESKTOP))

    def test_plan_activation_numeric_window_id(self):
        manager = NativeWindowManager(snapshot())
        for value in (0, -1, 16, 1.0, True, None):
            with self.subTest(value=value):
                self.assert_code("invalid_window_id",
                                 lambda value=value: manager.plan_activation(value))


class PurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MODULE_PATH.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_source_imports_only_pure_standard_library(self):
        allowed = {"collections", "dataclasses", "types", "re", "unicodedata"}
        imported = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertEqual(imported, allowed)

    def test_source_has_no_execution_or_io_calls(self):
        forbidden_calls = {"open", "eval", "exec", "compile", "__import__", "input"}
        forbidden_roots = {
            "subprocess", "dbus", "dbus_next", "Xlib", "socket", "io", "os",
            "pathlib", "shutil", "tempfile", "asyncio", "multiprocessing",
            "ctypes", "runpy", "importlib",
        }
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, forbidden_calls)
                if isinstance(node.func, ast.Attribute):
                    root = node.func
                    while isinstance(root, ast.Attribute):
                        root = root.value
                    if isinstance(root, ast.Name):
                        self.assertNotIn(root.id, forbidden_roots)
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                self.fail("module uses a global/nonlocal statement")

    def test_import_graph_loads_no_forbidden_module(self):
        forbidden = {
            "subprocess", "dbus", "dbus_next", "Xlib", "socket", "io", "os",
            "pathlib", "shutil", "tempfile", "asyncio", "multiprocessing",
            "ctypes", "runpy",
        }
        script = (
            "import json, sys; before = set(sys.modules); "
            "import canopy_features.windows.native_window_management; "
            "print(json.dumps(sorted(set(sys.modules) - before)))"
        )
        completed = run_required(
            [sys.executable, "-c", script], 60, cwd=REPO_ROOT,
            label="python -c import canopy_features.windows.native_window_management")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        loaded = json.loads(completed.stdout.strip().splitlines()[-1])
        roots = {name.split(".")[0] for name in loaded}
        self.assertEqual(roots & forbidden, set())

    def test_module_holds_no_mutable_global_state(self):
        for name, value in vars(contract).items():
            if name.startswith("__") or isinstance(
                    value, (types.ModuleType, type, types.FunctionType)):
                continue
            with self.subTest(name=name):
                self.assertNotIsInstance(value, (list, dict, set, bytearray))
        # Assignment targets at module scope must be names, never subscripts.
        for node in self.tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    self.assertIsInstance(target, ast.Name)
            elif isinstance(node, ast.AnnAssign):
                self.assertIsInstance(node.target, ast.Name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
