"""Targeted checks for the #758-successor display seam (SYNTHETIC only).

No Qt, no compositor, no monitor, no service, no native runtime claim. This
file lives beside the tool because Foundation CI discovers only ``tests/``;
the CI-visible mirror is ``tests/test_native_display_response.py`` in the same
change. Run with PYTHONPATH pinned to the worktree root.
"""
import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from canopy_features.dock.display_change_response import (
    KIND_HOLD, KIND_NO_OP, DisplayChangeResponse,
)
from canopy_features.dock.native_display_geometry_mirror import (
    APPROVED, APPROVED_DOCK_GEOMETRY, GeometryContractError,
    assert_approved, geometry_status, parse_theme_geometry,
)
from canopy_features.dock.native_display_response import NativeDisplayResponse

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "scratch/native_multimonitor/fixtures.json"
THEME = REPO_ROOT / "prototype/classic/Theme.qml"
TOOL = Path(__file__).with_name("run_fixtures.py")
spec = importlib.util.spec_from_file_location("agent105_run_fixtures", TOOL)
assert spec is not None and spec.loader is not None
run_fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_fixtures)

APPROVED_QML = """\
import QtQuick
Item {
    readonly property int barHeight: 32
    readonly property int dockSize: 96
    readonly property int dockPadding: 14
    readonly property int dockSpacing: 7
}
"""


class ApprovedGeometryTests(unittest.TestCase):
    def test_approved_tuple_and_fingerprint_are_stable(self):
        self.assertEqual(APPROVED_DOCK_GEOMETRY, (32, 96, 14, 7))
        self.assertEqual(APPROVED.as_tuple(), APPROVED_DOCK_GEOMETRY)
        self.assertEqual(APPROVED.fingerprint(),
                         hashlib.sha256(b"32/96/14/7").hexdigest())
        self.assertIs(assert_approved(APPROVED), APPROVED)

    def test_parse_and_status_never_edit_supplied_text(self):
        status = geometry_status(APPROVED_QML)
        self.assertTrue(status.matches_approved)
        self.assertEqual(status.observed, (32, 96, 14, 7))
        self.assertEqual(status.source_chars, len(APPROVED_QML))
        changed = APPROVED_QML.replace("dockSize: 96", "dockSize: 88")
        self.assertFalse(geometry_status(changed).matches_approved)
        self.assertEqual(APPROVED_QML.count("dockSize: 96"), 1)

    def test_hostile_geometry_text_fails_closed(self):
        hostile = (None, True, 42,
                   APPROVED_QML + "\nreadonly property int dockSize: 96\n",
                   APPROVED_QML.replace("dockSize: 96", "dockSize: 100000"),
                   APPROVED_QML.replace("dockSpacing: 7", "dockSpacing: -1"),
                   "x" * 2_000_001)
        for value in hostile:
            with self.subTest(value=repr(value)[:50]):
                with self.assertRaises(GeometryContractError):
                    parse_theme_geometry(value)
        with self.assertRaises(GeometryContractError):
            assert_approved(None)


class NativePayloadTests(unittest.TestCase):
    def test_wrong_container_types_are_held_not_raised(self):
        adapter = NativeDisplayResponse()
        hostile = (
            None, True, 42, "kscreen.configChanged", object(),
            {"source": frozenset({"kscreen.configChanged"})},
            {"source": ["kscreen.configChanged"]},
            {"source": "kscreen.configChanged", "outputs": "eDP-1"},
            {"source": "kscreen.configChanged", "outputs": iter(())},
            {"source": "kscreen.configChanged", "outputs": [
                {"connector": "eDP-1", "width": True, "height": 1080,
                 "scale": 1.0, "primary": True}]},
            {"source": "qt.logicalDpiChanged", "connector": "eDP-1",
             "width": 1920, "height": 1080, "scale": float("nan")},
            {"source": "kscreen.configChanged", "outputs": [], "extra": 1},
        )
        for value in hostile:
            with self.subTest(value=repr(value)[:60]):
                plan = adapter.handle_native_change(value)
                self.assertEqual((plan.kind, plan.reason),
                                 (KIND_HOLD, "invalid_event"))
                self.assertEqual(plan.size, (1200, 750))
                self.assertEqual(adapter.last_changes, ())

    def test_secondary_detach_uses_merged_changes(self):
        adapter = NativeDisplayResponse()
        base = {"connector": "eDP-1", "width": 1920, "height": 1080,
                "scale": 1.0, "primary": True}
        secondary = {"connector": "HDMI-1", "width": 1920, "height": 1080,
                     "scale": 1.0, "primary": False}
        first = adapter.handle_native_change(
            {"source": "kscreen.configChanged", "outputs": [base]})
        self.assertEqual(first.reason, "resolution_changed")
        self.assertEqual(adapter.last_changes, (("connect", "eDP-1"),))
        adapter.handle_native_change(
            {"source": "kscreen.configChanged", "outputs": [base, secondary]})
        self.assertEqual(adapter.last_changes, (("connect", "HDMI-1"),))
        plan = adapter.handle_native_change(
            {"source": "kscreen.configChanged", "outputs": [base]})
        self.assertEqual((plan.kind, plan.reason), ("relayout", "disconnect"))
        self.assertEqual(adapter.last_changes, (("disconnect", "HDMI-1"),))
        final = adapter.handle_native_change(
            {"source": "kscreen.configChanged", "outputs": []})
        self.assertEqual((final.kind, final.reason), ("suspend", "no_display"))
        self.assertEqual(adapter.last_changes, (("disconnect", "eDP-1"),))
        self.assertIsInstance(adapter.response, DisplayChangeResponse)


class FixtureGateTests(unittest.TestCase):
    def test_gate_accepts_successor_and_rejects_changes_less_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            accepted = root / "evidence.json"
            rc = run_fixtures.run(FIXTURES, THEME, accepted)
            evidence = json.loads(accepted.read_text(encoding="utf-8"))
            self.assertEqual(rc, 0)
            self.assertEqual(evidence["verdict"], "PASS_SYNTHETIC")
            self.assertEqual(evidence["counts"]["scenarios"], 15)
            self.assertEqual(evidence["counts"]["steps"], 27)
            self.assertEqual(evidence["counts"]["passed_steps"], 27)

            stale = json.loads(FIXTURES.read_text(encoding="utf-8"))
            stale["scenarios"][0]["steps"][0]["expect"].pop("changes")
            old = root / "old_fixtures.json"
            old.write_text(json.dumps(stale), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changes token"):
                run_fixtures.run(old, THEME, root / "rejected.json")
            self.assertFalse((root / "rejected.json").exists())


if __name__ == "__main__":
    unittest.main()
