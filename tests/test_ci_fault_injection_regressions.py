"""Permanent, deterministic CI regressions for the 2026-11-28 failure class.

These tests convert the observed full-suite failure (Windows child-process
startup status 0xC0000142 under host contention) and the fault-injection
scenarios around it into small in-process contracts. No VM, Qt build, spawned
child, clock sleep, timer, thread, poll loop or network is used: every vector
is finite and every assertion is on in-memory records or on bytes copied into
a temporary directory.

SYNTHETIC classification: these are host-side protocol/policy regressions,
not Mint runtime, compiled-UI or visual-acceptance evidence.
"""
from __future__ import annotations

import ast
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import ci_fault_signature as sig
from canopy_core.host_events import HostEventError, HostEvents
from canopy_features.quick_controls.native_display_contract import (
    KIND_HOLD, KIND_NO_OP, NativeDisplayContractError, NativeDisplayProducer,
    ScreenObservation, plan_from_wire, plan_to_wire,
)
from canopy_features.reliability import native_host_event_ceilings as ceilings
from canopy_features.system.quick_controls_state import (
    DOMAINS, Grant, HostInterfaces, Observation, QuickControlsState,
    QuickControlsStateError, empty_state,
)
from tools.check_visual_lock import verify_approved_assets
from tests.subtest_tables_support import assert_rows

ROOT = Path(__file__).resolve().parents[1]
APPROVED = Path("prototype/classic/assets/approved")
MANIFEST = APPROVED / "manifest.json"


def _stable_callback(seen):
    """One stable object identity, as required by the trusted allowlist."""
    return seen.append


class Agent35LogSignatureTests(unittest.TestCase):
    """The observed failure class stays triageable without a Windows host."""

    @staticmethod
    def _agent35_shape():
        sections = []
        for index in range(32):
            sections.append(
                "ERROR: test_%d\nsubprocess.CalledProcessError: Command ... "
                "returned non-zero exit status 3221225794.\n" % index)
        sections.append("Ran 4712 tests in 950.523s")
        sections.append("FAILED (failures=22, errors=18, skipped=48)")
        return "\n".join(sections)

    def test_child_start_failures_are_classified_without_a_pass_claim(self):
        report = sig.classify(self._agent35_shape())
        assert_rows(self, (
            ("report['verdict']", self.assertEqual, lambda: report['verdict'], lambda: sig.HOST_CONTENTION),
            ("report['child_start_failures']", self.assertEqual, lambda: report['child_start_failures'], lambda: 32),
            ("report['content_mismatch_markers']", self.assertEqual, lambda: report['content_mismatch_markers'], lambda: 0),
            ("report['tests_run']", self.assertEqual, lambda: report['tests_run'], lambda: 4712),
        ))
        self.assertTrue(report["terminal_summary"])
        self.assertNotIn("PASS", report["verdict"])

    def test_byte_mismatch_is_never_laundered_into_host_contention(self):
        text = self._agent35_shape() + (
            "\nFAIL: test_existing_dock_source_bytes_locked\n"
            "AssertionError: approved asset modified: DockTile.qml\n")
        report = sig.classify(text)
        self.assertEqual(report["verdict"], sig.MIXED)
        self.assertEqual(report["content_mismatch_markers"], 1)
        self.assertEqual(report["child_start_failures"], 32)

    def test_clean_terminal_log_is_unclassified_not_a_product_pass(self):
        report = sig.classify("Ran 4712 tests in 520.070s\nOK (skipped=49)\n")
        self.assertEqual(report["verdict"], sig.UNCLASSIFIED)
        self.assertEqual(report["tests_run"], 4712)
        self.assertTrue(report["terminal_summary"])
        self.assertNotIn("PASS", report["verdict"])

    def test_oversized_and_non_text_logs_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "byte bound"):
            sig.classify("x" * (sig.MAX_LOG_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "must be text"):
            sig.classify(b"3221225794")
        report = sig.classify("3221225794", max_bytes=16)
        self.assertEqual(report["bytes_scanned"], 10)

    def test_classifier_has_no_process_or_file_boundary(self):
        source = Path(sig.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        boundary_calls = set()
        has_unbounded_loop = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                boundary_calls.add(node.func.id)
            elif isinstance(node, ast.While):
                has_unbounded_loop = True
        self.assertTrue(imported.issubset({"re", "__future__"}), imported)
        self.assertFalse(boundary_calls.intersection({"open", "exec", "eval"}))
        self.assertFalse(has_unbounded_loop)


class HostEventBoundTests(unittest.TestCase):
    """Sequence, token and replay bounds hold under deterministic injection."""

    def test_spaced_and_burst_events_keep_monotonic_sequence(self):
        clock_ms = [1000.0]
        seen = []

        def clock():
            return clock_ms[0]

        callback = _stable_callback(seen)
        bus = HostEvents({"window.state.changed": [callback]}, clock=clock)
        bus.subscribe("window.state.changed", callback)
        sequences = []
        for index in range(200):
            if index == 100:
                clock_ms[0] += 1000.0  # lazy refill, no sleep or timer
            result = bus.emit("window.state.changed", {"index": index})
            self.assertEqual(result.delivered, 1)
            self.assertEqual(result.callback_failures, 0)
            sequences.append(result.event.sequence)
        assert_rows(self, (
            ('sequences', self.assertEqual, lambda: sequences, lambda: list(range(1, 201))),
            ('len(seen)', self.assertEqual, lambda: len(seen), lambda: 200),
            ('len(bus.outcome_history)', self.assertLessEqual, lambda: len(bus.outcome_history), lambda: 16),
            ("bus.limiter_stats['fingerprint_count']", self.assertLessEqual, lambda: bus.limiter_stats['fingerprint_count'], lambda: 4),
        ))
        bus.close()
        self.assertEqual(bus.outcome_history, ())

    def test_malformed_event_spends_no_token_and_advances_no_sequence(self):
        seen = []
        callback = _stable_callback(seen)
        bus = HostEvents({"capabilities.report": [callback]})
        bus.subscribe("capabilities.report", callback)
        before = dict(bus.limiter_stats)
        with self.assertRaises(HostEventError):
            bus.emit("capabilities.report", {"password": "sensitive"})
        after = bus.limiter_stats
        for key in ("tokens", "dispatch_count", "accepted",
                    "refresh_requests", "refresh_pending"):
            with self.subTest(key=key):
                self.assertEqual(after[key], before[key])
        self.assertEqual(after["rejected"], 1)
        self.assertEqual(after["outcome_count"], 1)
        self.assertEqual(seen, [])
        result = bus.emit("capabilities.report", {"network": True})
        self.assertEqual(result.event.sequence, 1)
        self.assertEqual(bus.last_outcome, "quick-controls-applied")
        bus.close()

    def test_replay_is_rejected_atomically_without_leaking_producer_text(self):
        state = ["org.example.One.desktop"]
        calls = []

        def producer():
            calls.append(len(calls))
            if len(calls) == 2:
                raise RuntimeError("SECRET producer detail")
            return tuple(state)

        controller = ceilings.RefreshEpochController(producer)
        bus = HostEvents({ceilings.REFRESH_TOPIC: []})
        first = bus.emit(ceilings.REFRESH_TOPIC, {"count": 1})
        self.assertEqual(controller.observe(first.event).outcome,
                         ceilings.OUTCOME_REFRESHED)
        frozen = controller.authoritative_state
        second = bus.emit(ceilings.REFRESH_TOPIC, {"count": 2})
        self.assertEqual(controller.observe(second.event).outcome,
                         ceilings.OUTCOME_REFUSED)
        self.assertEqual(controller.authoritative_state, frozen)
        replay = controller.observe(first.event)
        assert_rows(self, (
            ('replay.outcome', self.assertEqual, lambda: replay.outcome, lambda: ceilings.OUTCOME_REJECTED),
            ('replay.reason', self.assertEqual, lambda: replay.reason, lambda: 'REPLAYED_SEQUENCE'),
            ('controller.authoritative_state', self.assertEqual, lambda: controller.authoritative_state, lambda: frozen),
            ('controller.producer_calls', self.assertEqual, lambda: controller.producer_calls, lambda: 2),
            ('len(controller.reports)', self.assertLessEqual, lambda: len(controller.reports), lambda: 16),
            ("'SECRET'", self.assertNotIn, lambda: 'SECRET', lambda: repr(controller.reports)),
        ))
        bus.close()
        controller.close()


class NativeDisplayFaultTests(unittest.TestCase):
    """The display seam is bounded, deduplicated and fail-closed in-process."""

    def test_wire_plan_roundtrip_and_bounded_hostile_variants(self):
        plan = type("P", (), {
            "sequence": 7, "kind": KIND_NO_OP, "size": (1200, 750),
            "reason": "unchanged",
        })()
        wire = plan_to_wire(plan)
        self.assertEqual(wire, plan_from_wire(wire))
        self.assertEqual(wire["sequence"], 7)
        for hostile in (
            dict(wire, version=99),
            dict(wire, sequence=True),
            dict(wire, sequence=0),
            dict(wire, height=4321),
            dict(wire, kind="resize-everything"),
        ):
            with self.subTest(hostile=hostile):
                with self.assertRaises(NativeDisplayContractError):
                    plan_from_wire(hostile)

    def test_sorted_connector_dedupe_and_bounds(self):
        obs = ScreenObservation(("HDMI-1", "DP-1"), "DP-1", 1920, 1080)
        self.assertEqual(obs.connectors, ("DP-1", "HDMI-1"))
        with self.assertRaises(NativeDisplayContractError):
            ScreenObservation(("HDMI-1", "HDMI-1"), "HDMI-1", 1920, 1080)
        with self.assertRaises(NativeDisplayContractError):
            ScreenObservation(tuple("DP-%d" % i for i in range(65)),
                              "DP-0", 1920, 1080)
        with self.assertRaises(NativeDisplayContractError):
            ScreenObservation(("HDMI-1",), "HDMI-1", True, 1080)

    def test_producer_fault_and_duplicate_are_deterministic(self):
        producer = NativeDisplayProducer()
        hostile = producer.apply_recovery({
            "connectors": ["bad|connector"], "primary": "bad|connector",
            "width": 1920, "height": 1080, "source": "qt.screen",
        })
        self.assertEqual((hostile["kind"], hostile["reason"]),
                         (KIND_HOLD, "invalid_event"))
        self.assertEqual((hostile["width"], hostile["height"]), (1200, 750))
        for index in range(80):
            producer.apply_logical_dpi(1920 + index, 1080, 1.5, "HDMI-1")
        self.assertLessEqual(len(producer.history), 64)


class QuickControlsFailClosedTests(unittest.TestCase):
    """Unknown, duplicate and privileged inputs never gain a write."""

    def test_empty_snapshot_never_claims_status_or_permission(self):
        state = empty_state()
        snapshot = state.snapshot()
        self.assertEqual(tuple(snapshot), DOMAINS)
        for domain, view in snapshot.items():
            with self.subTest(domain=domain):
                self.assertEqual(view.status, "unknown")
                self.assertFalse(view.observed)
                self.assertFalse(view.control.allowed)
                self.assertFalse(view.settings.allowed)
                self.assertEqual(view.availability, "UNAVAILABLE")

    def test_duplicate_observations_rejected_and_observe_replaces(self):
        first = Observation("network", "connected")
        second = Observation("network", "disconnected")
        with self.assertRaises(QuickControlsStateError):
            QuickControlsState(observations=(first, second))
        state = empty_state().observe(first).observe(second)
        self.assertEqual(state.view("network").status, "disconnected")
        self.assertEqual(len(state.to_dict()), 4)
        self.assertEqual(empty_state().view("network").status, "unknown")

    def test_privileged_and_unknown_actions_never_allowed(self):
        state = QuickControlsState(
            interfaces=HostInterfaces(settings_bridge=True,
                                      network_control_bridge=True,
                                      audio_control_bridge=True),
            grants=(Grant("power", frozenset({"suspend"})),))
        for domain, action in (("power", "suspend"), ("session", "lock"),
                               ("bogus", "toggle_wifi"), ("network", "rm -rf")):
            with self.subTest(domain=domain, action=action):
                self.assertFalse(state.decide(domain, action).allowed)
        self.assertTrue(state.decide("network", "open_settings").allowed)
        source = Path(QuickControlsState.__module__.replace(".", "/") + ".py")
        module_source = (ROOT / source).read_text(encoding="utf-8")
        for token in ("subprocess", "QProcess", "socket.socket", "os.system",
                      "while True:"):
            with self.subTest(token=token):
                self.assertNotIn(token, module_source)


class ApprovedAssetPinTests(unittest.TestCase):
    """Byte pins are checked from plain files, never from a git child."""

    def test_committed_manifest_pins_every_approved_asset(self):
        manifest = json.loads((ROOT / MANIFEST).read_text(encoding="utf-8"))
        entries = list(manifest["icons"]) + [manifest["wallpaper"]]
        self.assertEqual(len(entries), 9)
        self.assertEqual(verify_approved_assets(ROOT), [])

    def test_single_byte_mutation_is_detected_in_a_temp_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_manifest_assets(root)
            victim = root / MANIFEST.parent / "icons/Browser_Option_3.png"
            raw = bytearray(victim.read_bytes())
            raw[0] ^= 0x01
            victim.write_bytes(bytes(raw))
            problems = verify_approved_assets(root)
        self.assertEqual(len(problems), 1)
        self.assertIn("approved asset modified", problems[0])

    def test_missing_manifest_and_escape_path_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(verify_approved_assets(root),
                             ["approved asset manifest missing"])
            self._copy_manifest_assets(root)
            path = root / MANIFEST
            data = json.loads(path.read_text(encoding="utf-8"))
            data["icons"][0]["path"] = "../../escape.png"
            path.write_text(json.dumps(data), encoding="utf-8")
            problems = verify_approved_assets(root)
        self.assertTrue(any("unsafe approved asset path" in p
                            for p in problems))

    @staticmethod
    def _copy_manifest_assets(root: Path):
        target = root / MANIFEST.parent
        target.mkdir(parents=True)
        shutil.copy2(ROOT / MANIFEST, target / "manifest.json")
        for folder in ("icons", "wallpaper"):
            shutil.copytree(ROOT / MANIFEST.parent / folder, target / folder)


class WorkflowTriggerRegressionTests(unittest.TestCase):
    """Post-merge push must attach the three required contexts at merge SHA."""

    @staticmethod
    def _workflow(name: str) -> str:
        return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")

    def test_foundation_and_qt_push_cover_both_integration_branches(self):
        expected = ("    branches: [main, integration/canopy-plasma6-20261127, "
                    "integration/canopy-classic-20261123]")
        for name in ("foundation.yml", "classic-qt.yml"):
            with self.subTest(workflow=name):
                text = self._workflow(name)
                self.assertIn("  push:\n", text)
                self.assertIn(expected, text)
                self.assertIn("  pull_request:\n", text)
                self.assertIn("  workflow_dispatch:\n", text)

    def test_fixture_push_is_integration_only_and_keeps_pr_trigger(self):
        text = self._workflow("classic-launch-fixture.yml")
        self.assertIn("  pull_request:\n", text)
        self.assertIn("  push:\n    branches:\n"
                      "      - integration/canopy-plasma6-20261127\n"
                      "      - integration/canopy-classic-20261123\n", text)
        self.assertNotIn("branches: [main]", text)

    def test_required_contexts_are_unchanged(self):
        pairs = (("foundation.yml", "  foundation:\n"),
                 ("classic-qt.yml", "  qt-evidence:\n"),
                 ("classic-launch-fixture.yml", "  fake-gio-launch-fixture:\n"))
        for name, job in pairs:
            with self.subTest(workflow=name):
                self.assertIn(job, self._workflow(name))
        self.assertNotIn("  ci-regressions:\n", self._workflow("foundation.yml"))

    def test_deterministic_gate_is_wired_into_the_foundation_job(self):
        text = self._workflow("foundation.yml")
        # The job runs one command; that command must run the deterministic
        # fault-injection regressions and the full suite, from the repo root.
        self.assertIn("python tools/check_foundation.py\n", text)
        from tools import check_foundation as foundation

        step_names = {step.name: step for step in foundation.foundation_steps(ROOT)}
        self.assertIn(
            "test_ci_fault_injection_regressions.py",
            step_names["fault-injection"].argv,
            "the deterministic gate must stay wired into the foundation verdict",
        )
        # The suite step is the sharded runner (#1125): same tests, one verdict.
        # It consumes the runner's own discovery root and pattern, which are
        # pinned here so a change to one without the other fails this test.
        suite = step_names["suite"]
        self.assertEqual(suite.kind, "sharded", "the suite step must be sharded")
        assert_rows(self, (
            ('suite.argv[-1]', self.assertEqual, lambda: suite.argv[-1], lambda: str(ROOT / 'tools' / 'run_tests.py')),
            ('foundation.SUITE_DIR', self.assertEqual, lambda: foundation.SUITE_DIR, lambda: 'tests'),
            ('foundation.SUITE_PATTERN', self.assertEqual, lambda: foundation.SUITE_PATTERN, lambda: 'test*.py'),
            ("'DEFAULT_START_DIR = ROOT / 'tests''", self.assertIn, lambda: 'DEFAULT_START_DIR = ROOT / "tests"', lambda: self._runner_source()),
            ("'DEFAULT_PATTERN = 'test*.py''", self.assertIn, lambda: 'DEFAULT_PATTERN = "test*.py"', lambda: self._runner_source()),
        ))

    @staticmethod
    def _runner_source() -> str:
        from tools import check_foundation as foundation

        runner = Path(foundation.__file__).resolve().parent / "run_tests.py"
        return runner.read_text(encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
