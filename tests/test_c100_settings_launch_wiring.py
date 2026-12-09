"""The settings resolver's target reaches the one entry that can carry it.

The chain had three finished ends and no wire between them::

    settings_targets.resolve_settings_target()   #1021  decides the page
        -> ("systemsettings", "kcm_pulseaudio")
    SettingsPanel.qml openSystemSettings()       #1029  still called
        canopySystemLauncher.launch("Settings")        -> control centre home
    main.cpp SettingsTargetLaunch                #1051  launchProgram(),
        published as canopySettingsTargetLauncher      launchControlCentre()

So the product resolved a page and opened the home. This file proves the wire:

* the panel's one Open Settings action calls ``launchProgram(program, [module])``
  for a page target and ``launchControlCentre()`` for the home, never both;
* a page the entry refuses is refused visibly in ``selectionMessage`` and is
  **never** retried on the home slot (that is the original defect, not a fix);
  ADR-0007 deleted the unemitted ``settingsLaunchFailed`` signal, so the
  harness's stub is a tripwire, not a contract: a recorded entry fails;
* a build without the entry (``canopySettingsTargetLauncher`` undefined, i.e.
  before #1051) refuses visibly instead of a dead click, and does not fall back
  to the dock-label launcher;
* ``launcher_capability()`` reports capability per entry: the dock-label entry
  still says ``accepts_argv=False`` because that is still true, and the two
  settings entries say True because ``g_spawn_async`` delivers the module token.

How the behaviour is tested
---------------------------

The real QML functions are extracted from ``SettingsPanel.qml`` by name and
executed in Node with stub host entries that count calls. Nothing is
re-implemented in Python: the assertions are about what the shipped handler
does, not about a model of it. If ``node`` is absent the behavioural class skips
and says so; the source contracts still run.

SYNTHETIC / NOT_RUN: no Qt runtime, no ``systemsettings`` process, no desktop
session. A green run here means the request is routed, not that a window opened.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from tests.test_c100_subprocess_bounds import run_bounded
    from tests.qml_source_support import (
        ROOT,
        function_block,
        normalized,
        rendered_visual_half)
except ImportError:  # discovery with tests/ itself on the path
    from test_c100_subprocess_bounds import run_bounded
    from qml_source_support import (
        ROOT,
        function_block,
        normalized,
        rendered_visual_half)

from canopy_features.quick_controls import launcher_capability as capability
from canopy_features.system import app_launcher

PANEL = ROOT / "prototype" / "classic" / "SettingsPanel.qml"
CAPABILITY_SOURCE = Path(capability.__file__)
NODE = shutil.which("node")

#: The QML functions that make the routing decision, in dependency order.
PANEL_FUNCTIONS = (
    "settingsEntryAvailable",
    "settingsTargetState",
    "settingsPageLabel",
    "openSystemSettings",
)

#: The rendered half of the panel (everything from `visible: opened`) is art.
#: The routing change adds no pixel above that boundary. The merged tree's
#: rendered half is neither side's bytes: trunk's #1165 row-shape fix (the
#: Appearance row draws its placeholder badge instead of three unsettable
#: choices) and this branch's derived refusal description on the Settings
#: button are both below the boundary. Trunk pin was
#: fdaca09c3ed3422363edf1ad86ac89481338ab3c92fc42e3dd048095f3fcd795 and the
#: branch's pre-merge values were
#: 5cbc1d1e07044a5a66132f40ae3fa1e147b31d04a4d0e6d84e8b0bf31eace162 (#1114's
#: badge word alone) and
#: 213f35d2638fe52b03baaa435c5f1f78cbf069af4f12378e5011aaa6a2e8607b (base).
#: Re-pinned by hand after the merge: tools/qa/pin_audit.py records
#: rendered-half-sha256 as a kind it does not recompute, so no audit catches
#: this value and the merge commit is the proof. Refreshed again for the
#: cross-panel sentence reconciliation: the status line drops the repeated
#: read-only prefix and the sound row appends its bounded volume detail. Text
#: only; geometry, colours, fonts and component order are unchanged. The
#: digest matches tests/test_nd041_native_settings_controls_wiring.py, which
#: hashes the same half from the other end.
RENDERED_VISUAL_SHA256 = (
    "d64a3f89a32fe448787d2e048d9f017f973ff3a06864275b2fdaa9d2b4e7c47b"
)


def panel_functions() -> str:
    return "\n\n".join(function_block(PANEL.read_text(encoding="utf-8"), name)
                       for name in PANEL_FUNCTIONS)


_RESULTS = {}


def _case(target, entry_present, page_ok, home_ok):
    return (json.dumps(target, sort_keys=True), entry_present, page_ok,
            home_ok)


def _scenario(target_json, entry_present, page_ok, home_ok):
    """One case's JS, built from the case's already-encoded target JSON."""
    entry = ""
    if entry_present:
        entry = """
    var canopySettingsTargetLauncher = {
        launchProgram: function (program, args) {
            calls.push({slot: "launchProgram", program: program,
                        arguments: args});
            return %s;
        },
        launchControlCentre: function () {
            calls.push({slot: "launchControlCentre"});
            return %s;
        }
    };
""" % ("true" if page_ok else "false", "true" if home_ok else "false")
    return """
out.push((function () {
    var settingsProgram = "systemsettings";
    var settingsModuleMaxChars = 60;
    var settingsTarget = %s;
    var selectionMessage = "";
    var calls = [];
    var failures = [];
    // Tripwire: ADR-0007 deleted settingsLaunchFailed because it had no
    // consumer. The handler must refuse visibly in selectionMessage instead,
    // so any recorded entry here is a signal that came back.
    function settingsLaunchFailed(key) { failures.push(key); }
    var canopySystemLaunchEnabled = true;
    var canopySystemLauncher = {
        canLaunch: function (name) { return true; },
        launch: function (name) {
            calls.push({slot: "legacy-dock-label", name: name});
            return true;
        }
    };
%s

%s

    openSystemSettings();
    return {calls: calls, failures: failures, message: selectionMessage};
})());
""" % (target_json, entry, panel_functions())


def run_panels(cases):
    """Execute the shipped handler once per case, in one Node process.

    The two host entries and the legacy dock-label launcher are the only things
    stubbed, and every stub records its call: "never both" and "never a
    fallback" are counted, not asserted from prose.

    The script goes to a temporary file rather than ``node -e``: a batch of
    cases exceeds the Windows command-line length limit.
    """
    if NODE is None:
        raise unittest.SkipTest("node is not installed")
    missing = [case for case in cases if case not in _RESULTS]
    if missing:
        script = ('"use strict";\nvar out = [];\n'
                  + "".join(_scenario(*case) for case in missing)
                  + "process.stdout.write(JSON.stringify(out));\n")
        scratch = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
        handle = tempfile.NamedTemporaryFile(
            mode="w", suffix=".js", prefix="canopy_settings_wiring_",
            dir=str(scratch), delete=False, encoding="utf-8")
        try:
            handle.write(script)
            handle.close()
            completed = run_bounded([NODE, handle.name], timeout=120,
                                    cwd=str(ROOT), label="settings wiring")
        finally:
            Path(handle.name).unlink(missing_ok=True)
        if completed.returncode != 0:
            raise AssertionError("panel harness failed: %s" % completed.stderr)
        for case, result in zip(missing, json.loads(completed.stdout)):
            _RESULTS[case] = result
    return [_RESULTS[case] for case in cases]


def run_panel(target, entry_present=True, page_ok=True, home_ok=True):
    """One case: (calls, failures, message) from the real QML handler."""
    return run_panels([_case(target, entry_present, page_ok, home_ok)])[0]


PAGE_TARGET = {
    "status": "module",
    "argv": ["systemsettings", "kcm_pulseaudio"],
    "module": "kcm_pulseaudio",
    "title": "Sound",
    "reason": "module-targeted",
}
HOME_TARGET = {
    "status": "control-centre",
    "argv": ["systemsettings"],
    "module": None,
    "title": "Sound",
    "reason": "module-not-installed",
}


class CapabilityPerEntryTests(unittest.TestCase):
    """`launcher_capability()` reports the truth per entry, not one boolean."""

    def test_dock_label_entry_still_refuses_an_argv(self):
        entry = capability.entry_capability(capability.DOCK_LABEL_ENTRY)
        self.assertEqual(entry.accepts, "dock-label")
        self.assertFalse(entry.accepts_argv)
        self.assertFalse(entry.arguments_delivered)
        self.assertFalse(entry.can_carry_module)

    def test_settings_argv_entry_carries_the_module(self):
        entry = capability.entry_capability(capability.SETTINGS_ARGV_ENTRY)
        self.assertEqual(entry.accepts, "argv")
        self.assertTrue(entry.accepts_argv)
        self.assertTrue(entry.arguments_delivered)
        self.assertTrue(entry.can_carry_module)

    def test_settings_home_entry_attaches_no_argument(self):
        entry = capability.entry_capability(capability.SETTINGS_HOME_ENTRY)
        self.assertTrue(entry.accepts_argv)
        self.assertFalse(entry.can_carry_module)

    def test_every_entry_names_its_slot_and_its_caller(self):
        for name, entry in capability.ENTRY_CAPABILITIES.items():
            with self.subTest(entry=name):
                self.assertEqual(entry.entry, name)
                self.assertTrue(entry.slot)
                self.assertTrue(entry.caller)
                self.assertRegex(entry.slot, r"canopy[A-Za-z]+\.launch\w*\(")

    def test_every_field_names_the_caller_that_depends_on_it(self):
        for name, entry in capability.ENTRY_CAPABILITIES.items():
            with self.subTest(entry=name):
                self.assertEqual(set(entry.field_callers),
                                 set(capability.CAPABILITY_FIELDS))
                for field, note in entry.field_callers.items():
                    with self.subTest(entry=name, field=field):
                        self.assertGreater(len(note), 20)
                        self.assertRegex(note, r"\.qml|\.cpp")

    def test_aggregate_is_the_union_not_the_dock_label(self):
        reported = app_launcher.launcher_capability()
        self.assertTrue(reported.accepts_argv)
        self.assertTrue(reported.arguments_delivered)
        self.assertTrue(reported.can_carry_module)
        self.assertFalse(reported.entry("dock-label").accepts_argv)
        self.assertTrue(reported.entry("settings-argv").accepts_argv)

    def test_capability_constants_follow_the_entry_table(self):
        self.assertIs(app_launcher.LAUNCHER_ARGV_CAPABLE,
                      bool(capability.argv_capable_entries()))
        self.assertIs(app_launcher.LAUNCHER_ARGUMENTS_DELIVERED,
                      bool(capability.can_carry_module_entries()))
        self.assertEqual(
            set(app_launcher.launcher_capability().entries),
            set(capability.ENTRY_CAPABILITIES),
        )

    def test_only_the_two_settings_slots_accept_an_argv(self):
        self.assertEqual(capability.argv_capable_entries(),
                         ("settings-argv", "settings-home"))
        self.assertEqual(capability.can_carry_module_entries(),
                         ("settings-argv",))

    def test_unknown_entry_is_a_refusal_not_a_default(self):
        with self.assertRaises(KeyError):
            capability.entry_capability("dock-label-and-argv")
        with self.assertRaises(KeyError):
            app_launcher.launcher_capability().entry("settings")

    def test_capability_is_plain_data(self):
        payload = json.loads(json.dumps(app_launcher.launcher_capability()
                                        .to_dict()))
        self.assertEqual(set(payload["entries"]),
                         {"dock-label", "settings-argv", "settings-home"})
        self.assertFalse(payload["entries"]["dock-label"]["accepts_argv"])
        self.assertTrue(payload["entries"]["settings-argv"]["can_carry_module"])
        self.assertIs(payload["can_carry_module"], True)

    def test_capability_module_reads_no_host_state(self):
        tree = ast.parse(CAPABILITY_SOURCE.read_text(encoding="utf-8"))
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0]
                               for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.add((node.module or "").split(".")[0])
        self.assertLessEqual(imports, {"__future__", "dataclasses", "types",
                                       "typing"})
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id,
                                 {"open", "eval", "exec", "compile", "__import__"})


class PanelSourceContractTests(unittest.TestCase):
    """Shape of the panel handler, without executing it."""

    @classmethod
    def setUpClass(cls):
        cls.source = normalized(PANEL.read_text(encoding="utf-8"))
        cls.handler = function_block(cls.source, "openSystemSettings")

    def test_target_property_is_declared_above_the_visual_boundary(self):
        boundary = self.source.index("visible: opened")
        self.assertLess(self.source.index("property var settingsTarget: null"),
                        boundary)
        self.assertIn("readonly property string settingsProgram", self.source)

    def test_handler_calls_each_slot_exactly_once(self):
        self.assertEqual(self.handler.count("launchProgram("), 1)
        self.assertEqual(self.handler.count("launchControlCentre()"), 1)
        self.assertEqual(self.handler.count(
            "canopySettingsTargetLauncher.launchControlCentre()"), 1)

    def test_handler_has_no_dock_label_fallback(self):
        self.assertNotIn("canopySystemLauncher", self.handler)
        self.assertNotIn('launch("Settings")', self.handler)

    def test_handler_distinguishes_three_visible_states(self):
        # ADR-0007 deleted the unemitted settingsLaunchFailed signal; the
        # refusals are distinct visible sentences in selectionMessage now.
        self.assertIn("no settings-page launch entry", self.handler)
        self.assertIn("could not be read; nothing was opened", self.handler)
        self.assertIn("Settings bridge could not open system Settings",
                      self.handler)
        self.assertIn("nothing was opened", self.handler)
        self.assertNotIn("settingsLaunchFailed", self.handler)

    def test_page_branch_returns_before_the_home_branch(self):
        page_at = self.handler.index('if (state === "page")')
        home_at = self.handler.index("launchControlCentre()")
        self.assertLess(page_at, home_at)

    def test_rendered_visual_half_is_unchanged(self):
        digest = hashlib.sha256(
            rendered_visual_half(self.source).encode("utf-8")).hexdigest()
        self.assertEqual(digest, RENDERED_VISUAL_SHA256)

    def test_capability_slots_are_the_slots_the_panel_calls(self):
        for name, entry in capability.ENTRY_CAPABILITIES.items():
            if not entry.accepts_argv:
                continue
            with self.subTest(entry=name):
                method = re.search(r"\.(launch\w+)\(", entry.slot).group(1)
                self.assertIn(method + "(", self.handler)


@unittest.skipIf(NODE is None, "node is not installed: behaviour not run")
class PanelBehaviourTests(unittest.TestCase):
    """The extracted handler, executed with counting stubs."""

    def test_page_target_routes_to_the_argv_entry(self):
        result = run_panel(PAGE_TARGET)
        self.assertEqual(len(result["calls"]), 1)
        call = result["calls"][0]
        self.assertEqual(call["slot"], "launchProgram")
        self.assertEqual(call["program"], "systemsettings")
        self.assertEqual(call["arguments"], ["kcm_pulseaudio"])

    def test_page_target_never_calls_the_control_centre(self):
        result = run_panel(PAGE_TARGET)
        self.assertEqual([call["slot"] for call in result["calls"]],
                         ["launchProgram"])
        self.assertEqual(result["failures"], [])

    def test_home_target_routes_to_the_control_centre_slot(self):
        result = run_panel(HOME_TARGET)
        self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])
        self.assertEqual(result["failures"], [])

    def test_home_target_never_calls_the_argv_entry(self):
        result = run_panel(HOME_TARGET)
        self.assertNotIn("launchProgram",
                         [call["slot"] for call in result["calls"]])

    def test_no_target_means_the_control_centre(self):
        result = run_panel(None)
        self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])

    def test_undefined_entry_refuses_visibly_and_starts_nothing(self):
        result = run_panel(PAGE_TARGET, entry_present=False)
        self.assertEqual(result["calls"], [])
        self.assertEqual(result["failures"], [])
        self.assertIn("no settings-page launch entry", result["message"])

    def test_undefined_entry_does_not_fall_back_to_the_dock_label(self):
        for target in (PAGE_TARGET, HOME_TARGET, None):
            with self.subTest(target=target):
                result = run_panel(target, entry_present=False)
                self.assertEqual(result["calls"], [])

    def test_refused_page_never_degrades_to_the_home(self):
        result = run_panel(PAGE_TARGET, page_ok=False)
        self.assertEqual([call["slot"] for call in result["calls"]],
                         ["launchProgram"])
        self.assertEqual(result["failures"], [])
        self.assertIn("Sound", result["message"])
        self.assertIn("nothing was opened", result["message"])

    def test_refused_home_reports_one_visible_refusal(self):
        result = run_panel(HOME_TARGET, home_ok=False)
        self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["message"],
                         "Settings bridge could not open system Settings")

    def test_page_success_and_home_success_read_differently(self):
        page = run_panel(PAGE_TARGET)["message"]
        home = run_panel(HOME_TARGET)["message"]
        self.assertNotEqual(page, home)
        self.assertIn("Sound", page)
        self.assertNotIn("Sound", home)

    def test_missing_entry_text_differs_from_both_successes(self):
        missing = run_panel(None, entry_present=False)["message"]
        self.assertNotEqual(missing, run_panel(PAGE_TARGET)["message"])
        self.assertNotEqual(missing, run_panel(HOME_TARGET)["message"])
        self.assertIn("Unavailable", missing)

    def test_malformed_targets_are_refused_without_a_call(self):
        malformed = (
            {"argv": ["systemsettings", "kcm_audio", "extra"]},
            {"argv": ["systemsettings", "kcm_"]},
            {"argv": ["systemsettings", "not_a_module"]},
            {"argv": ["systemsettings", "kcm_PulseAudio"]},
            {"argv": ["systemsettings", "kcm_pulse audio"]},
            {"argv": ["/usr/bin/systemsettings", "kcm_pulseaudio"]},
            {"argv": ["sh", "kcm_pulseaudio"]},
            {"argv": "systemsettings"},
            {},
        )
        results = run_panels([_case(target, True, True, True)
                              for target in malformed])
        for target, result in zip(malformed, results):
            with self.subTest(target=target):
                self.assertEqual(result["calls"], [])
                self.assertEqual(result["failures"], [])
                self.assertIn("nothing was opened", result["message"])

    def test_overlong_module_is_refused(self):
        result = run_panel({"argv": ["systemsettings",
                                     "kcm_" + "a" * 61]})
        self.assertEqual(result["calls"], [])
        self.assertEqual(result["failures"], [])
        self.assertIn("nothing was opened", result["message"])

    def test_longest_accepted_module_is_routed(self):
        module = "kcm_" + "a" * 60
        result = run_panel({"argv": ["systemsettings", module]})
        self.assertEqual(result["calls"][0]["arguments"], [module])

    def test_one_action_never_makes_two_launch_calls(self):
        for target, page_ok, home_ok in (
            (PAGE_TARGET, True, True),
            (PAGE_TARGET, False, True),
            (HOME_TARGET, True, True),
            (HOME_TARGET, True, False),
            (None, True, True),
            (None, True, False),
        ):
            with self.subTest(target=target, page_ok=page_ok,
                              home_ok=home_ok):
                result = run_panel(target, page_ok=page_ok, home_ok=home_ok)
                self.assertLessEqual(len(result["calls"]), 1)

    def test_page_failure_message_names_the_page_not_a_generic_error(self):
        result = run_panel(PAGE_TARGET, page_ok=False)
        self.assertIn("could not open the Sound page", result["message"])


if __name__ == "__main__":
    unittest.main()
