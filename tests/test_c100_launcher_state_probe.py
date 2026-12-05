"""Prove the Classic launcher's open state, or refuse to claim it.

The claim was demoted because its evidence -- ``canopyLauncherGridSurface
.visible`` -- is a catalogue predicate: true whenever the catalogue is not
empty and the surface is on screen, with no relation to ``opened`` and no
entry on the shared overlay stack.  A visible grid, a non-empty catalogue and
a mapped window are three false positives, and each one alone is refused here.

The accepted evidence is one transition measured at once: ``opened`` false ->
true, effective visibility false -> true, and the shared stack recording an
open event under this overlay's own name and rank.  The compiled probe takes
those measurements; ``tools/qa/launcher_state_probe.py`` classifies them.  The
two negative controls are real runs: the same scene with the open call removed
and the same overlay with no window at all.  A third reproduces the demoted
evidence exactly -- the surface shown, the launcher closed.
"""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from tools.qa import launcher_state_probe as probe

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
LAUNCHER = CLASSIC / "LauncherOverlay.qml"
MAIN_QML = CLASSIC / "Main.qml"


def complete_facts(**overrides):
    """A measurement that satisfies every leg of the claim."""
    facts = {
        "mode": "open",
        "window_attached": True,
        "window_mapped": True,
        "catalog_count": 6,
        "surface_raw_visible_after": True,
        "surface_effective_visible_before": False,
        "surface_effective_visible_after": True,
        "opened_before": False,
        "opened_after": True,
        "effective_visible_before": False,
        "effective_visible_after": True,
        "invoked": True,
        "overlay_id": "launcher",
        "overlay_rank": 2,
        "stack_owner": "launcher",
        "stack_topmost": "launcher",
        "stack_handler": True,
        "stack_meta_open": True,
        "toggle_opened": True,
        "toggle_effective_visible": True,
        "toggle_stack_open": True,
    }
    facts.update(overrides)
    return facts


def bare_facts(**overrides):
    """No leg of the claim; only the three demoted signals can be added."""
    facts = {
        "mode": "no-open",
        "window_attached": True,
        "window_mapped": False,
        "catalog_count": 0,
        "surface_raw_visible_after": False,
        "surface_effective_visible_before": False,
        "surface_effective_visible_after": False,
        "opened_before": False,
        "opened_after": False,
        "effective_visible_before": False,
        "effective_visible_after": False,
        "invoked": False,
        "overlay_id": "launcher",
        "overlay_rank": 2,
        "stack_owner": "",
        "stack_topmost": "",
        "stack_handler": False,
        "stack_meta_open": False,
    }
    facts.update(overrides)
    return facts


class LauncherEntryPointTests(unittest.TestCase):
    """The probe must drive the shell's own call, not a fourth mechanism."""

    @classmethod
    def setUpClass(cls):
        cls.entry = probe.find_entry_points(ROOT)
        cls.source = LAUNCHER.read_text(encoding="utf-8")

    def test_open_entry_point_is_one_named_qml_method(self):
        self.assertEqual(self.entry.method, "openLauncher")
        self.assertEqual(self.entry.object_name, "canopyApplicationLauncher")
        self.assertEqual(self.entry.overlay_id, "launcher")
        self.assertEqual(self.entry.rank, 2)
        self.assertEqual(self.entry.definition_count, 1)
        self.assertEqual(probe.source_contract(ROOT), ())

    def test_shortcut_and_both_menus_reach_the_same_method(self):
        mechanisms = self.entry.mechanisms()
        self.assertIn("shortcut:Ctrl+Space", mechanisms)
        self.assertIn("menu:tux-browse-applications", mechanisms)
        self.assertIn("menu:help-browse-applications", mechanisms)
        by_mechanism = {caller.mechanism: caller for caller in self.entry.callers}
        # The shortcut wraps the same method; the menus call it directly.
        self.assertEqual(by_mechanism["shortcut:Ctrl+Space"].method,
                         "toggleLauncher")
        self.assertEqual(by_mechanism["menu:tux-browse-applications"].method,
                         "openLauncher")
        self.assertEqual(by_mechanism["menu:help-browse-applications"].method,
                         "openLauncher")
        main = MAIN_QML.read_text(encoding="utf-8")
        self.assertIn("onActivated: appLauncher.toggleLauncher()", main)
        self.assertIn("onShowLauncherRequested: appLauncher.openLauncher()",
                      main)

    def test_host_paths_call_the_same_method_by_name(self):
        host = [call for call in self.entry.callers
                if call.mechanism.startswith("host:")]
        self.assertGreaterEqual(len(host), 2)
        mechanisms = {call.mechanism for call in host}
        self.assertIn("host:self-test", mechanisms)
        # The dock has no launcher button, and it no longer borrows the overlay
        # as its refusal surface either: a tile that cannot do what it says
        # names its refusal on the dock card instead of opening a different
        # destination.  The card is what the CI fixture
        # ``--self-test-browser-dock-status`` asserts, and what
        # ``test_c100_dock_activation_actions`` asserts for every tile.
        self.assertNotIn("host:dock-refusal-status", mechanisms)
        self.assertTrue(all(call.method == "openLauncher" for call in host))

    def test_no_other_component_can_open_the_launcher(self):
        mentions = sorted(
            path.relative_to(ROOT).as_posix()
            for path in CLASSIC.rglob("*")
            if path.suffix.lower() in (".qml", ".cpp", ".h")
            and "openLauncher" in path.read_text(encoding="utf-8"))
        self.assertEqual(mentions, [
            "prototype/classic/LauncherOverlay.qml",
            "prototype/classic/Main.qml",
            "prototype/classic/main.cpp",
        ])
        self.assertNotIn("prototype/classic/DockTile.qml", mentions)

    def test_open_is_the_only_writer_of_opened_and_visibility(self):
        self.assertEqual(self.source.count("opened = true"), 1)
        self.assertEqual(self.source.count("opened = false"), 1)
        self.assertIn("visible: opened", self.source)
        self.assertIn("focus: opened", self.source)
        # The grid surface is layout, not state: its visibility is driven by
        # the catalogue and never by `opened`.
        start = self.source.index('objectName: "canopyLauncherGridSurface"')
        block = self.source[start:self.source.index("Repeater {", start)]
        self.assertIn("visible: !launcher.catalogueEmpty", block)
        self.assertNotIn("opened", block)

    def test_open_event_is_recorded_on_the_shared_stack(self):
        body = probe.function_body(self.source,
                                    "function claimOverlayFocus()")
        self.assertIn("stack.meta[overlayId] = { open: true }", body)
        self.assertIn("stack.owner = overlayId", body)
        self.assertIn("stack.handlers[overlayId] = function()", body)
        self.assertIn("opened = true", body)
        release = probe.function_body(self.source,
                                       "function releaseOverlayFocus()")
        self.assertIn("delete stack.handlers[overlayId]", release)
        self.assertIn("delete stack.meta[overlayId]", release)


class LauncherVerdictTests(unittest.TestCase):
    """The classifier accepts one thing and refuses the demoted signals."""

    def test_classifier_accepts_a_complete_transition(self):
        verdict = probe.classify(complete_facts())
        self.assertTrue(verdict.is_open)
        self.assertEqual(verdict.reasons, ())

    def test_classifier_refuses_a_visible_grid_with_the_launcher_closed(self):
        # The demoted claim's exact shape: grid, catalogue and window all
        # agree, and the launcher was never opened.
        verdict = probe.classify(bare_facts(
            mode="shown-closed", catalog_count=6,
            surface_raw_visible_after=True,
            surface_effective_visible_before=True,
            surface_effective_visible_after=True,
            effective_visible_before=True, effective_visible_after=True,
            window_mapped=True))
        self.assertEqual(verdict.state, probe.CLOSED_STATE)
        self.assertIn("open-call-did-not-change-state", verdict.reasons)
        self.assertEqual(verdict.refused_signals,
                         probe.FALSE_POSITIVE_SIGNALS)

    def test_classifier_refuses_a_non_empty_catalogue_alone(self):
        verdict = probe.classify(bare_facts(catalog_count=6))
        self.assertFalse(verdict.is_open)
        self.assertEqual(verdict.state, probe.CLOSED_STATE)
        self.assertEqual(verdict.refused_signals, ("catalogue-non-empty",))

    def test_classifier_refuses_a_mapped_window_alone(self):
        verdict = probe.classify(bare_facts(window_mapped=True))
        self.assertFalse(verdict.is_open)
        self.assertEqual(verdict.state, probe.CLOSED_STATE)
        self.assertEqual(verdict.refused_signals, ("window-mapped",))

    def test_classifier_refuses_a_visible_surface_alone(self):
        verdict = probe.classify(bare_facts(surface_raw_visible_after=True))
        self.assertFalse(verdict.is_open)
        self.assertEqual(verdict.refused_signals, ("grid-surface-visible",))

    def test_classifier_refuses_an_open_flag_without_the_stack_event(self):
        verdict = probe.classify(bare_facts(
            opened_after=True, effective_visible_after=True,
            surface_effective_visible_after=True))
        self.assertEqual(verdict.state, probe.REJECTED_STATE)
        self.assertIn("open-event-missing", verdict.reasons)
        self.assertIn("open-event-owner-mismatch", verdict.reasons)
        self.assertIn("open-event-topmost-mismatch", verdict.reasons)
        self.assertIn("open-event-handler-missing", verdict.reasons)

    def test_classifier_refuses_the_stack_event_without_effective_visibility(self):
        verdict = probe.classify(bare_facts(
            opened_after=True, stack_owner="launcher", stack_topmost="launcher",
            stack_handler=True, stack_meta_open=True))
        self.assertEqual(verdict.state, probe.REJECTED_STATE)
        self.assertIn("opened-but-not-effectively-visible", verdict.reasons)
        self.assertIn("grid-surface-not-effectively-visible",
                      verdict.reasons)

    def test_classifier_refuses_an_unattached_overlay(self):
        # The detached run: `opened` and the stack event are both real, and
        # nothing is on screen.
        verdict = probe.classify(complete_facts(
            mode="detached", window_attached=False, window_mapped=False,
            effective_visible_after=False,
            surface_effective_visible_after=False))
        self.assertEqual(verdict.state, probe.REJECTED_STATE)
        self.assertIn("overlay-not-attached", verdict.reasons)

    def test_classifier_refuses_a_foreign_name_or_a_second_top(self):
        foreign_name = probe.classify(complete_facts(
            stack_owner="quick_controls", stack_topmost="quick_controls"))
        self.assertEqual(foreign_name.state, probe.REJECTED_STATE)
        self.assertIn("open-event-owner-mismatch", foreign_name.reasons)

        # #1067: the stack must not answer "who is on top" with anything but
        # the owner. A second answer is the defect this gate now catches.
        second_top = probe.classify(complete_facts(
            stack_owner="launcher", stack_topmost="settings"))
        self.assertEqual(second_top.state, probe.REJECTED_STATE)
        self.assertIn("open-event-topmost-mismatch", second_top.reasons)

    def test_open_verdict_never_reads_the_three_demoted_signals(self):
        demoted = {"surface_raw_visible_after", "catalog_count",
                   "window_mapped"}
        self.assertEqual(set(probe.OPEN_EVIDENCE_KEYS) & demoted, set())
        # Every subset of them, with no state leg, stays not opened.
        for mask in range(8):
            overrides = {}
            if mask & 1:
                overrides["surface_raw_visible_after"] = True
            if mask & 2:
                overrides["catalog_count"] = 6
            if mask & 4:
                overrides["window_mapped"] = True
            with self.subTest(mask=mask):
                self.assertFalse(probe.classify(bare_facts(**overrides)).is_open)

    def test_facts_are_parsed_with_types_and_hostile_values_dropped(self):
        facts = probe.parse_facts(
            "MODE open\nOPENED_AFTER 1\nOPENED_BEFORE 0\n"
            "CATALOG_COUNT 6\nSTACK_OWNER launcher\nOVERLAY_ID launcher\n"
            "EXPR_ERROR boom\nNOT_A_FACT 1\nOPENED_AFTER maybe\n")
        self.assertEqual(facts["mode"], "open")
        self.assertIs(facts["opened_after"], True)
        self.assertIs(facts["opened_before"], False)
        self.assertEqual(facts["catalog_count"], 6)
        self.assertEqual(facts["stack_owner"], "launcher")
        self.assertNotIn("not_a_fact", facts)
        self.assertNotIn("expr_error", facts)
        # A malformed boolean is dropped, never coerced to True.
        self.assertNotIn("opened_after",
                         probe.parse_facts("OPENED_AFTER maybe\n"))


@unittest.skipUnless(probe.toolchain(), "Qt 6 C++ toolchain not available")
class LauncherProbeCompiledTests(unittest.TestCase):
    """Real compile/run checks; skipped only for an absent toolchain."""

    @classmethod
    def setUpClass(cls):
        cls.workspace = tempfile.TemporaryDirectory(
            prefix="canopy-launcher-state-")
        try:
            cls.built = probe.build(Path(cls.workspace.name))
        except probe.ProbeUnavailable as error:
            cls.workspace.cleanup()
            raise unittest.SkipTest(str(error))
        cls.runs = {mode: probe.run(cls.built, mode) for mode in
                    ("open", "no-open", "shown-closed", "detached")}

    @classmethod
    def tearDownClass(cls):
        cls.workspace.cleanup()

    def test_compiled_probe_proves_the_open_transition(self):
        run = self.runs["open"]
        self.assertEqual(run.returncode, 0, run.output[-2000:])
        self.assertTrue(run.verdict.is_open,
                        (run.verdict.to_dict(), run.output[-2000:]))
        facts = run.facts
        self.assertIs(facts["window_attached"], True)
        self.assertIs(facts["window_mapped"], True)
        self.assertEqual(facts["catalog_count"], 6)
        self.assertIs(facts["opened_before"], False)
        self.assertIs(facts["opened_after"], True)
        self.assertIs(facts["effective_visible_before"], False)
        self.assertIs(facts["effective_visible_after"], True)
        self.assertIs(facts["surface_effective_visible_after"], True)
        self.assertEqual(facts["overlay_id"], "launcher")
        self.assertEqual(facts["overlay_rank"], 2)
        self.assertEqual(facts["stack_owner"], "launcher")
        # #1067's invariant, measured on a running Qt scene: the stack's own
        # answer to "who is on top" is the owner, not a rank scan.
        self.assertEqual(facts["stack_topmost"], "launcher")
        self.assertIs(facts["stack_handler"], True)
        self.assertIs(facts["stack_meta_open"], True)
        # The shortcut path (toggleLauncher) opens the same state.
        self.assertIs(facts["toggle_opened"], True)
        self.assertIs(facts["toggle_effective_visible"], True)
        self.assertIs(facts["toggle_stack_open"], True)

    def test_negative_control_without_the_open_call_fails(self):
        run = self.runs["no-open"]
        self.assertEqual(run.returncode, 0, run.output[-2000:])
        self.assertEqual(run.verdict.state, probe.CLOSED_STATE)
        self.assertIn("open-call-did-not-change-state", run.verdict.reasons)
        self.assertIs(run.facts["invoked"], False)
        self.assertIs(run.facts["opened_after"], False)
        self.assertIs(run.facts["effective_visible_after"], False)
        self.assertIs(run.facts["stack_meta_open"], False)
        # The catalogue and the mapped window were real, and changed nothing.
        self.assertEqual(run.facts["catalog_count"], 6)
        self.assertIs(run.facts["window_mapped"], True)
        self.assertIn("catalogue-non-empty", run.verdict.refused_signals)
        self.assertIn("window-mapped", run.verdict.refused_signals)

    def test_negative_control_with_a_visible_grid_and_closed_launcher(self):
        # This is the demoted claim's error reproduced: everything the old
        # assertion read is true and the launcher is still closed.
        run = self.runs["shown-closed"]
        self.assertEqual(run.returncode, 0, run.output[-2000:])
        self.assertEqual(run.verdict.state, probe.CLOSED_STATE)
        self.assertIs(run.facts["opened_before"], False)
        self.assertIs(run.facts["opened_after"], False)
        self.assertIs(run.facts["surface_raw_visible_after"], True)
        self.assertIs(run.facts["surface_effective_visible_before"], True)
        self.assertEqual(run.facts["catalog_count"], 6)
        self.assertIs(run.facts["window_mapped"], True)
        self.assertIs(run.facts["stack_meta_open"], False)
        self.assertEqual(run.verdict.refused_signals,
                         probe.FALSE_POSITIVE_SIGNALS)

    def test_negative_control_with_an_unattached_overlay_fails(self):
        run = self.runs["detached"]
        self.assertEqual(run.returncode, 0, run.output[-2000:])
        self.assertEqual(run.verdict.state, probe.REJECTED_STATE)
        self.assertIn("overlay-not-attached", run.verdict.reasons)
        # It did open, and the stack did record it: only a window is missing.
        self.assertIs(run.facts["invoked"], True)
        self.assertIs(run.facts["opened_after"], True)
        self.assertIs(run.facts["stack_meta_open"], True)
        self.assertIs(run.facts["window_attached"], False)
        self.assertIs(run.facts["effective_visible_after"], False)

    def test_cli_reports_the_entry_point_without_compiling(self):
        self.assertEqual(probe.main(["--root", str(ROOT),
                                     "--print-entry-points"]), 0)


if __name__ == "__main__":
    unittest.main()
