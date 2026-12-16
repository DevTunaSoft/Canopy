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
from tests.pr876_assert_support import eqs, eqs3, ins, ins3, trues, trues2

import ast; import hashlib; import json; import os; import re; import shutil; import tempfile; import unittest; from pathlib import Path; from tests.subtest_tables_support import assert_one_rows, assert_rows

try:
    from tests.test_c100_subprocess_bounds import run_bounded; from tests.qml_source_support import ROOT, function_block, normalized, rendered_visual_half
except ImportError:  # discovery with tests/ itself on the path
    from test_c100_subprocess_bounds import run_bounded; from qml_source_support import ROOT, function_block, normalized, rendered_visual_half

from canopy_features.quick_controls import launcher_capability as capability; from canopy_features.system import app_launcher, settings_targets

PANEL = ROOT / "prototype" / "classic" / "SettingsPanel.qml"; CAPABILITY_SOURCE = Path(capability.__file__); NODE = shutil.which("node")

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
#: this value and the merge commit is the proof. Refreshed for the cross-panel
#: sentence reconciliation (#1044) merged with #752's secondary-label names:
#: the status line drops the repeated read-only prefix, the sound row appends
#: its bounded volume detail, and the row title stays `Accessible.ignored`
#: because the row already announces the composed domain+badge+sentence name.
#: Text only; geometry, colours, fonts and component order are unchanged. The
#: digest below is computed over the merged bytes and equals the
#: `SettingsPanel.qml` entry in tests/test_nd041_native_settings_controls_wiring.py,
#: which hashes the same half from the other end.
RENDERED_VISUAL_SHA256 = (
    # Moved once for the theme-apply rebase: the panel carries the Appearance
    # row's System/Light/Dark vocabulary and Theme tokens in place of literals.
    # Old: 4ca07a759f29a151ef4ad7061d240832ef6936fa00f8b49005f1fd5df9624010
    # Merged with trunk host-status rows, session sentences and the restored
    # settableValues definition; digest recomputed from merged bytes by
    # tools/qa/pin_merge_resolve.py and equals the nd041 entry.
    # Old (trunk): 13db6f0f08021e0de7c90f869fe48a667598490d7b9d77316afd805e3c57239f
    # Old (branch): b4990c524f8de56917c64acbdbe8e9c9513bb641152af5e21d533f4144e26ba1
    # RC32 repair: the carried small-window guards changed rendered
    # scroll-affordance source; digest recomputed with rendered_visual_half
    # over the repaired blob and equals the nd041 entry. No row art, copy,
    # geometry or font moved; the ScrollBar track binds controlSurface.
    # Old: ea4d17accb710e2e0abc95a50f4838d42999662ee9c4454367f942dd3c09467a
    "9e913d42913da362f6b06629e651f2098d3f430d913b3d61a1cb4faaa46cdb8d"
)


def panel_functions() -> str:
    return "\n\n".join(function_block(PANEL.read_text(encoding="utf-8"), name)
                       for name in PANEL_FUNCTIONS)


_RESULTS = {}


def _case(target, entry_present, page_ok, home_ok):
    return (json.dumps(target, sort_keys=True), entry_present, page_ok,
            home_ok)


def _scenario(target_json, entry_present, page_ok, home_ok):
    """One case's JS, built from the case's already-encoded target JSON."""; entry = ""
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
        script = '"use strict";\nvar out = [];\n' + ''.join((_scenario(*case) for case in missing)) + 'process.stdout.write(JSON.stringify(out));\n'; scratch = Path(os.environ.get('TMPDIR') or tempfile.gettempdir()); handle = tempfile.NamedTemporaryFile(mode='w', suffix='.js', prefix='canopy_settings_wiring_', dir=str(scratch), delete=False, encoding='utf-8')
        try:
            handle.write(script); handle.close()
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


PAGE_TARGET = {'status': 'module', 'argv': ['systemsettings', 'kcm_pulseaudio'], 'module': 'kcm_pulseaudio', 'title': 'Sound', 'reason': 'module-targeted'}; HOME_TARGET = {'status': 'control-centre', 'argv': ['systemsettings'], 'module': None, 'title': 'Sound', 'reason': 'module-not-installed'}


class CapabilityPerEntryTests(unittest.TestCase):
    """`launcher_capability()` reports the truth per entry, not one boolean."""

    def _folded_check_dock_label_entry_still_refuses_an_argv(self, label):
        with self.subTest(case=label):
            entry = capability.entry_capability(capability.DOCK_LABEL_ENTRY); self.assertEqual(entry.accepts, "dock-label")
            assert_one_rows(self, (
                ('entry.accepts_argv', self.assertFalse, lambda: entry.accepts_argv),
                ('entry.arguments_delivered', self.assertFalse, lambda: entry.arguments_delivered),
                ('entry.can_carry_module', self.assertFalse, lambda: entry.can_carry_module),
            ))

    def _folded_check_settings_argv_entry_carries_the_module(self, label):
        with self.subTest(case=label):
            entry = capability.entry_capability(capability.SETTINGS_ARGV_ENTRY); self.assertEqual(entry.accepts, "argv")
            assert_one_rows(self, (
                ('entry.accepts_argv', self.assertTrue, lambda: entry.accepts_argv),
                ('entry.arguments_delivered', self.assertTrue, lambda: entry.arguments_delivered),
                ('entry.can_carry_module', self.assertTrue, lambda: entry.can_carry_module),
            ))

    def _folded_check_settings_home_entry_attaches_no_argument(self, label):
        with self.subTest(case=label):
            entry = capability.entry_capability(capability.SETTINGS_HOME_ENTRY); self.assertTrue(entry.accepts_argv); self.assertFalse(entry.can_carry_module)

    def _folded_check_every_entry_names_its_slot_and_its_caller(self, label):
        with self.subTest(case=label):
            for name, entry in capability.ENTRY_CAPABILITIES.items():
                with self.subTest(entry=name):
                    self.assertEqual(entry.entry, name); self.assertTrue(entry.slot); self.assertTrue(entry.caller); self.assertRegex(entry.slot, r"canopy[A-Za-z]+\.launch\w*\(")

    def _folded_check_every_field_names_the_caller_that_depends_on_it(self, label):
        with self.subTest(case=label):
            for name, entry in capability.ENTRY_CAPABILITIES.items():
                with self.subTest(entry=name):
                    self.assertEqual(set(entry.field_callers),
                                     set(capability.CAPABILITY_FIELDS))
                    for field, note in entry.field_callers.items():
                        with self.subTest(entry=name, field=field):
                            self.assertGreater(len(note), 20); self.assertRegex(note, r"\.qml|\.cpp")

    def _folded_check_aggregate_is_the_union_not_the_dock_label(self, label):
        with self.subTest(case=label):
            reported = app_launcher.launcher_capability(); assert_one_rows(self, (('reported.accepts_argv', self.assertTrue, lambda: reported.accepts_argv), ('reported.arguments_delivered', self.assertTrue, lambda: reported.arguments_delivered), ('reported.can_carry_module', self.assertTrue, lambda: reported.can_carry_module), ('reported.entry("dock-label").accepts_argv', self.assertFalse, lambda: reported.entry('dock-label').accepts_argv), ('reported.entry("settings-argv").accepts_argv', self.assertTrue, lambda: reported.entry('settings-argv').accepts_argv)))

    def _folded_check_capability_constants_follow_the_entry_table(self, label):
        with self.subTest(case=label):
            assert_rows(self, (
                ('app_launcher.LAUNCHER_ARGV_CAPABLE', self.assertIs, lambda: app_launcher.LAUNCHER_ARGV_CAPABLE, lambda: bool(capability.argv_capable_entries())),
                ('app_launcher.LAUNCHER_ARGUMENTS_DELIVERED', self.assertIs, lambda: app_launcher.LAUNCHER_ARGUMENTS_DELIVERED, lambda: bool(capability.can_carry_module_entries())),
                ('set(app_launcher.launcher_capability().entries)', self.assertEqual, lambda: set(app_launcher.launcher_capability().entries), lambda: set(capability.ENTRY_CAPABILITIES)),
            ))

    def _folded_check_only_the_two_settings_slots_accept_an_argv(self, label):
        with self.subTest(case=label):
            eqs(self, (lambda: capability.argv_capable_entries(), lambda: ('settings-argv', 'settings-home'))); eqs(self, (lambda: capability.can_carry_module_entries(), lambda: ('settings-argv',)))

    def _folded_check_unknown_entry_is_a_refusal_not_a_default(self, label):
        with self.subTest(case=label):
            with self.assertRaises(KeyError):
                capability.entry_capability("dock-label-and-argv")
            with self.assertRaises(KeyError):
                app_launcher.launcher_capability().entry("settings")

    def _folded_check_capability_is_plain_data(self, label):
        with self.subTest(case=label):
            payload = json.loads(json.dumps(app_launcher.launcher_capability().to_dict())); eqs(self, (lambda: set(payload['entries']), lambda: {'dock-label', 'settings-argv', 'settings-home'}))
            self.assertFalse(payload["entries"]["dock-label"]["accepts_argv"]); self.assertTrue(payload["entries"]["settings-argv"]["can_carry_module"]); self.assertIs(payload["can_carry_module"], True)

    def _folded_check_capability_module_reads_no_host_state(self, label):
        with self.subTest(case=label):
            tree = ast.parse(CAPABILITY_SOURCE.read_text(encoding="utf-8")); imports = set()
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

    # PR-scope assertion-preserving fold: one labelled subTest row
    # per former test method; labels are the exact before ids.
    _FOLDED_CHECKS = (
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_dock_label_entry_still_refuses_an_argv", _folded_check_dock_label_entry_still_refuses_an_argv),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_settings_argv_entry_carries_the_module", _folded_check_settings_argv_entry_carries_the_module),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_settings_home_entry_attaches_no_argument", _folded_check_settings_home_entry_attaches_no_argument),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_every_entry_names_its_slot_and_its_caller", _folded_check_every_entry_names_its_slot_and_its_caller),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_every_field_names_the_caller_that_depends_on_it", _folded_check_every_field_names_the_caller_that_depends_on_it),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_aggregate_is_the_union_not_the_dock_label", _folded_check_aggregate_is_the_union_not_the_dock_label),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_capability_constants_follow_the_entry_table", _folded_check_capability_constants_follow_the_entry_table),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_only_the_two_settings_slots_accept_an_argv", _folded_check_only_the_two_settings_slots_accept_an_argv),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_unknown_entry_is_a_refusal_not_a_default", _folded_check_unknown_entry_is_a_refusal_not_a_default),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_capability_is_plain_data", _folded_check_capability_is_plain_data),
        ("test_c100_settings_launch_wiring.py::CapabilityPerEntryTests::test_capability_module_reads_no_host_state", _folded_check_capability_module_reads_no_host_state),
    )

    def test_folded_checks(self):
        for label, check in self._FOLDED_CHECKS:
            check(self, label)


class PanelSourceContractTests(unittest.TestCase):
    """Shape of the panel handler, without executing it."""

    @classmethod
    def setUpClass(cls):
        cls.source = normalized(PANEL.read_text(encoding="utf-8")); cls.handler = function_block(cls.source, "openSystemSettings")

    def test_target_property_is_declared_above_the_visual_boundary(self):
        boundary = self.source.index('visible: opened'); self.assertLess(self.source.index('property var settingsTarget: null'), boundary); ins(self, (lambda: 'readonly property string settingsProgram', lambda: self.source))

    def test_handler_calls_each_slot_exactly_once(self):
        assert_rows(self, (
            ('self.handler.count("launchProgram(")', self.assertEqual, lambda: self.handler.count("launchProgram("), lambda: 1),
            ('self.handler.count("launchControlCentre()")', self.assertEqual, lambda: self.handler.count("launchControlCentre()"), lambda: 1),
            ('self.handler.count(\n            "canopySettingsTargetLauncher.launchControlCentre()")', self.assertEqual, lambda: self.handler.count(
            "canopySettingsTargetLauncher.launchControlCentre()"), lambda: 1),
        ))

    def test_handler_has_no_dock_label_fallback(self):
        self.assertNotIn("canopySystemLauncher", self.handler); self.assertNotIn('launch("Settings")', self.handler)

    def test_handler_distinguishes_three_visible_states(self):
        # ADR-0007 deleted the unemitted settingsLaunchFailed signal; the
        # refusals are distinct visible sentences in selectionMessage now.
        assert_rows(self, (
            ('"no settings-page launch entry"', self.assertIn, lambda: "no settings-page launch entry", lambda: self.handler),
            ('"could not be read; nothing was opened"', self.assertIn, lambda: "could not be read; nothing was opened", lambda: self.handler),
            ('"Settings bridge could not open system Settings"', self.assertIn, lambda: "Settings bridge could not open system Settings", lambda: self.handler),
            ('"nothing was opened"', self.assertIn, lambda: "nothing was opened", lambda: self.handler),
            ('"settingsLaunchFailed"', self.assertNotIn, lambda: "settingsLaunchFailed", lambda: self.handler),
        ))

    def test_page_branch_returns_before_the_home_branch(self):
        page_at = self.handler.index('if (state === "page")'); home_at = self.handler.index("launchControlCentre()"); self.assertLess(page_at, home_at)

    def test_rendered_visual_half_is_unchanged(self):
        digest = hashlib.sha256(rendered_visual_half(self.source).encode('utf-8')).hexdigest(); eqs(self, (lambda: digest, lambda: RENDERED_VISUAL_SHA256))

    def test_capability_slots_are_the_slots_the_panel_calls(self):
        for name, entry in capability.ENTRY_CAPABILITIES.items():
            if not entry.accepts_argv:
                continue
            with self.subTest(entry=name):
                method = re.search(r"\.(launch\w+)\(", entry.slot).group(1); self.assertIn(method + "(", self.handler)


@unittest.skipIf(NODE is None, "node is not installed: behaviour not run")
class PanelBehaviourTests(unittest.TestCase):
    """The extracted handler, executed with counting stubs."""

    def _folded_check_page_target_routes_to_the_argv_entry(self, label):
        with self.subTest(case=label):
            result = run_panel(PAGE_TARGET); self.assertEqual(len(result["calls"]), 1); call = result["calls"][0]
            assert_rows(self, (
                ('call["slot"]', self.assertEqual, lambda: call["slot"], lambda: "launchProgram"),
                ('call["program"]', self.assertEqual, lambda: call["program"], lambda: "systemsettings"),
                ('call["arguments"]', self.assertEqual, lambda: call["arguments"], lambda: ["kcm_pulseaudio"]),
            ))

    def _folded_check_page_target_never_calls_the_control_centre(self, label):
        with self.subTest(case=label):
            result = run_panel(PAGE_TARGET); eqs(self, (lambda: [call['slot'] for call in result['calls']], lambda: ['launchProgram'])); eqs(self, (lambda: result['failures'], lambda: []))

    def _folded_check_home_target_routes_to_the_control_centre_slot(self, label):
        with self.subTest(case=label):
            result = run_panel(HOME_TARGET); self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}]); self.assertEqual(result["failures"], [])

    def _folded_check_home_target_never_calls_the_argv_entry(self, label):
        with self.subTest(case=label):
            result = run_panel(HOME_TARGET); self.assertNotIn('launchProgram', [call['slot'] for call in result['calls']])

    def _folded_check_no_target_means_the_control_centre(self, label):
        with self.subTest(case=label):
            result = run_panel(None); self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}])

    def _folded_check_undefined_entry_refuses_visibly_and_starts_nothing(self, label):
        with self.subTest(case=label):
            result = run_panel(PAGE_TARGET, entry_present=False); assert_rows(self, (('result["calls"]', self.assertEqual, lambda: result['calls'], lambda: []), ('result["failures"]', self.assertEqual, lambda: result['failures'], lambda: []), ('"no settings-page launch entry"', self.assertIn, lambda: 'no settings-page launch entry', lambda: result['message'])))

    def _folded_check_undefined_entry_does_not_fall_back_to_the_dock_label(self, label):
        with self.subTest(case=label):
            for target in (PAGE_TARGET, HOME_TARGET, None):
                with self.subTest(target=target):
                    result = run_panel(target, entry_present=False); self.assertEqual(result["calls"], [])

    def _folded_check_refused_page_never_degrades_to_the_home(self, label):
        with self.subTest(case=label):
            result = run_panel(PAGE_TARGET, page_ok=False); assert_rows(self, (('[call["slot"] for call in result["calls"]]', self.assertEqual, lambda: [call['slot'] for call in result['calls']], lambda: ['launchProgram']), ('result["failures"]', self.assertEqual, lambda: result['failures'], lambda: []), ('"Sound"', self.assertIn, lambda: 'Sound', lambda: result['message']), ('"nothing was opened"', self.assertIn, lambda: 'nothing was opened', lambda: result['message'])))

    def _folded_check_refused_home_reports_one_visible_refusal(self, label):
        with self.subTest(case=label):
            result = run_panel(HOME_TARGET, home_ok=False); assert_rows(self, (('result["calls"]', self.assertEqual, lambda: result['calls'], lambda: [{'slot': 'launchControlCentre'}]), ('result["failures"]', self.assertEqual, lambda: result['failures'], lambda: []), ('result["message"]', self.assertEqual, lambda: result['message'], lambda: 'Settings bridge could not open system Settings')))

    def _folded_check_page_success_and_home_success_read_differently(self, label):
        with self.subTest(case=label):
            page = run_panel(PAGE_TARGET)["message"]; home = run_panel(HOME_TARGET)["message"]
            assert_rows(self, (
                ('page', self.assertNotEqual, lambda: page, lambda: home),
                ('"Sound"', self.assertIn, lambda: "Sound", lambda: page),
                ('"Sound" #2', self.assertNotIn, lambda: "Sound", lambda: home),
            ))

    def _folded_check_missing_entry_text_differs_from_both_successes(self, label):
        with self.subTest(case=label):
            missing = run_panel(None, entry_present=False)["message"]
            assert_rows(self, (
                ('missing', self.assertNotEqual, lambda: missing, lambda: run_panel(PAGE_TARGET)["message"]),
                ('missing #2', self.assertNotEqual, lambda: missing, lambda: run_panel(HOME_TARGET)["message"]),
                ('"Unavailable"', self.assertIn, lambda: "Unavailable", lambda: missing),
            ))

    def _folded_check_malformed_targets_are_refused_without_a_call(self, label):
        with self.subTest(case=label):
            malformed = ({'argv': ['systemsettings', 'kcm_audio', 'extra']}, {'argv': ['systemsettings', 'kcm_']}, {'argv': ['systemsettings', 'not_a_module']}, {'argv': ['systemsettings', 'kcm_PulseAudio']}, {'argv': ['systemsettings', 'kcm_pulse audio']}, {'argv': ['/usr/bin/systemsettings', 'kcm_pulseaudio']}, {'argv': ['sh', 'kcm_pulseaudio']}, {'argv': 'systemsettings'}, {}); results = run_panels([_case(target, True, True, True) for target in malformed])
            for target, result in zip(malformed, results):
                with self.subTest(target=target):
                    self.assertEqual(result["calls"], []); self.assertEqual(result["failures"], []); self.assertIn("nothing was opened", result["message"])

    def _folded_check_overlong_module_is_refused(self, label):
        with self.subTest(case=label):
            result = run_panel({'argv': ['systemsettings', 'kcm_' + 'a' * 61]}); assert_rows(self, (('result["calls"]', self.assertEqual, lambda: result['calls'], lambda: []), ('result["failures"]', self.assertEqual, lambda: result['failures'], lambda: []), ('"nothing was opened"', self.assertIn, lambda: 'nothing was opened', lambda: result['message'])))

    def _folded_check_longest_accepted_module_is_routed(self, label):
        with self.subTest(case=label):
            module = "kcm_" + "a" * 60; result = run_panel({"argv": ["systemsettings", module]}); self.assertEqual(result["calls"][0]["arguments"], [module])

    def _folded_check_one_action_never_makes_two_launch_calls(self, label):
        with self.subTest(case=label):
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
                    result = run_panel(target, page_ok=page_ok, home_ok=home_ok); self.assertLessEqual(len(result["calls"]), 1)

    def _folded_check_page_failure_message_names_the_page_not_a_generic_error(self, label):
        with self.subTest(case=label):
            result = run_panel(PAGE_TARGET, page_ok=False); self.assertIn("could not open the Sound page", result["message"])

    # PR-scope assertion-preserving fold: one labelled subTest row
    # per former test method; labels are the exact before ids.
    _FOLDED_CHECKS = (
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_page_target_routes_to_the_argv_entry", _folded_check_page_target_routes_to_the_argv_entry),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_page_target_never_calls_the_control_centre", _folded_check_page_target_never_calls_the_control_centre),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_home_target_routes_to_the_control_centre_slot", _folded_check_home_target_routes_to_the_control_centre_slot),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_home_target_never_calls_the_argv_entry", _folded_check_home_target_never_calls_the_argv_entry),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_no_target_means_the_control_centre", _folded_check_no_target_means_the_control_centre),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_undefined_entry_refuses_visibly_and_starts_nothing", _folded_check_undefined_entry_refuses_visibly_and_starts_nothing),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_undefined_entry_does_not_fall_back_to_the_dock_label", _folded_check_undefined_entry_does_not_fall_back_to_the_dock_label),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_refused_page_never_degrades_to_the_home", _folded_check_refused_page_never_degrades_to_the_home),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_refused_home_reports_one_visible_refusal", _folded_check_refused_home_reports_one_visible_refusal),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_page_success_and_home_success_read_differently", _folded_check_page_success_and_home_success_read_differently),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_missing_entry_text_differs_from_both_successes", _folded_check_missing_entry_text_differs_from_both_successes),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_malformed_targets_are_refused_without_a_call", _folded_check_malformed_targets_are_refused_without_a_call),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_overlong_module_is_refused", _folded_check_overlong_module_is_refused),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_longest_accepted_module_is_routed", _folded_check_longest_accepted_module_is_routed),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_one_action_never_makes_two_launch_calls", _folded_check_one_action_never_makes_two_launch_calls),
        ("test_c100_settings_launch_wiring.py::PanelBehaviourTests::test_page_failure_message_names_the_page_not_a_generic_error", _folded_check_page_failure_message_names_the_page_not_a_generic_error),
    )

    def test_folded_checks(self):
        for label, check in self._FOLDED_CHECKS:
            check(self, label)


# ---------------------------------------------------------------------------
# Quick controls: the same rule, on four rows instead of one button.
#
# Measured defect: every row's ``Open Settings`` called
# ``canopySystemLauncher.launch("Settings")``, i.e. the *dock-label* entry. That
# entry resolves a desktop file from a fixed candidate list
# (``cinnamon-settings.desktop``, ``org.gnome.Settings.desktop``,
# ``xfce4-settings-manager.desktop``) and ``systemsettings.desktop`` is absent
# from it on purpose, so on a Plasma desktop ``canLaunch("Settings")`` is false
# and the row's button was disabled -- the panel's button opened the resolved
# page while the row next to Network could open nothing. The row now asks the
# resolver for its own page and launches through the argv entry, refusing in
# the resolver's words when there is no page.
# ---------------------------------------------------------------------------
QC_OVERLAY = ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml"

#: The row's routing decision, in dependency order. `viewFor` and `bridgeReady`
#: are the state model, which other modules own; they are stubbed here so that
#: the execution measures routing, not status.
QC_FUNCTIONS = (
    "settingsEntryAvailable",
    "settingsTargetFor",
    "settingsTargetState",
    "settingsPageLabel",
    "targetDisclosure",
    "systemAppsEnabled",
    "canOpenSettings",
    "openSettings",
    "openResolvedSettings",
    "titleFor",
)

QC_TARGETS = {
    "network": {
        "status": "module",
        "argv": ["systemsettings", "kcm_networkmanagement"],
        "module": "kcm_networkmanagement",
        "title": "Network",
        "reason": "module-targeted",
        "disclosure": "System Settings opened on the Network page.",
    },
    "refused": {
        "status": "refused",
        "argv": [],
        "module": None,
        "title": None,
        "reason": "unknown-domain",
        "disclosure": "This row has no settings page; nothing was opened.",
    },
    "home": {
        "status": "control-centre",
        "argv": ["systemsettings"],
        "module": None,
        "title": "Network",
        "reason": "module-not-installed",
        "disclosure": "This desktop does not provide the Network settings page; "
                      "System Settings opened at its home page.",
    },
    "wrong_program": {
        "status": "module",
        "argv": ["gnome-control-center", "kcm_networkmanagement"],
        "module": "kcm_networkmanagement",
        "title": "Network",
        "reason": "module-targeted",
        "disclosure": "System Settings opened on the Network page.",
    },
    "bad_module": {
        "status": "module",
        "argv": ["systemsettings", "kcm_Bad Module"],
        "module": "kcm_Bad Module",
        "title": "Network",
        "reason": "module-targeted",
        "disclosure": "System Settings opened on the Network page.",
    },
}

_QC_RESULTS = {}


def _qc_scenario(domain, target_json, entry_present, page_ok, home_ok,
                 system_apps, view_allowed):
    if entry_present:
        entry = """
    var canopySettingsTargetLauncher = {
        resolveTarget: function (row) {
            resolutions.push({domain: row});
            return %s;
        },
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
""" % (target_json, "true" if page_ok else "false",
       "true" if home_ok else "false")
    else:
        entry = "\n    var canopySettingsTargetLauncher;\n"
    source = QC_OVERLAY.read_text(encoding='utf-8'); functions = '\n\n'.join((function_block(source, name) for name in QC_FUNCTIONS))
    return """
out.push((function () {
    var settingsProgram = "systemsettings";
    var settingsModuleMaxChars = 60;
    var settingsApp = "Settings";
    var selectionMessage = "";
    var calls = [];
    var resolutions = [];
    var canopySystemLaunchEnabled = %s;
    var viewAllowed = %s;
    // The state model, stubbed: routing is what this case measures.
    function viewFor(domain) {
        return {settings: {allowed: viewAllowed,
                           disclosure: "Unavailable — no host interface"}};
    }
    function bridgeReady() { return viewAllowed; }
    var canopySystemLauncher = {
        launch: function (name) {
            calls.push({slot: "legacy-dock-label", name: name});
            return true;
        }
    };
%s

%s

    var enabled = canOpenSettings(%s);
    openSettings(%s);
    return {calls: calls, resolutions: resolutions,
            message: selectionMessage, enabled: enabled};
})());
""" % ("true" if system_apps else "false",
       "true" if view_allowed else "false",
       entry, functions, json.dumps(domain), json.dumps(domain))


def run_row(domain, target=QC_TARGETS["network"], entry_present=True,
            page_ok=True, home_ok=True, system_apps=True, view_allowed=True):
    """One row's click, executed by the shipped QML handler."""
    if NODE is None:
        raise unittest.SkipTest("node is not installed")
    target_json = 'null' if target is None else json.dumps(target, sort_keys=True); case = (domain, target_json, entry_present, page_ok, home_ok, system_apps, view_allowed)
    if case not in _QC_RESULTS:
        script = '"use strict";\nvar out = [];\n' + _qc_scenario(*case) + 'process.stdout.write(JSON.stringify(out));\n'; scratch = Path(os.environ.get('TMPDIR') or tempfile.gettempdir()); handle = tempfile.NamedTemporaryFile(mode='w', suffix='.js', prefix='canopy_qc_settings_', dir=str(scratch), delete=False, encoding='utf-8')
        try:
            handle.write(script); handle.close()
            completed = run_bounded([NODE, handle.name], timeout=120,
                                    cwd=str(ROOT), label="quick controls")
        finally:
            Path(handle.name).unlink(missing_ok=True)
        if completed.returncode != 0:
            raise AssertionError("row harness failed: %s" % completed.stderr)
        _QC_RESULTS[case] = json.loads(completed.stdout)[0]
    return _QC_RESULTS[case]


def launch_slots(result):
    return [call["slot"] for call in result["calls"]]


class QuickControlsSettingsSourceTests(unittest.TestCase):
    """The row handler's shape, before it is executed."""

    @classmethod
    def setUpClass(cls):
        cls.source = normalized(QC_OVERLAY.read_text(encoding="utf-8")); cls.handler = function_block(cls.source, "openSettings"); cls.route = function_block(cls.source, "openResolvedSettings")

    def test_the_row_handler_asks_the_entry_before_the_dock_label(self):
        ins(self, (lambda: 'systemAppsEnabled() && settingsEntryAvailable()', lambda: self.handler)); self.assertLess(self.handler.index('settingsEntryAvailable()'), self.handler.index('canopySystemLauncher.launch('))

    def test_the_dock_label_launcher_is_called_in_one_place_only(self):
        # One legacy branch, never a fallback for a failed page.
        self.assertEqual(self.source.count("canopySystemLauncher.launch("), 1); self.assertNotIn("canopySystemLauncher", self.route)

    def test_each_argv_slot_is_called_once_in_the_route(self):
        eqs(self, (lambda: self.route.count('launchProgram('), lambda: 1)); eqs(self, (lambda: self.route.count('canopySettingsTargetLauncher.launchControlCentre()'), lambda: 1))

    def test_the_page_branch_returns_before_the_home_branch(self):
        self.assertLess(self.route.index('if (state === "page")'),
                        self.route.index("launchControlCentre()"))

    def test_a_refused_or_unreadable_target_launches_nothing(self):
        tail = self.route[self.route.index('// Refused, unreadable or absent'):]; assert_rows(self, (('"nothing was opened"', self.assertIn, lambda: 'nothing was opened', lambda: tail), ('"launchProgram("', self.assertNotIn, lambda: 'launchProgram(', lambda: tail), ('"launchControlCentre("', self.assertNotIn, lambda: 'launchControlCentre(', lambda: tail)))

    def test_the_program_is_the_resolver_s_program(self):
        self.assertIn('readonly property string settingsProgram: '
                      '"%s"' % settings_targets.SETTINGS_PROGRAM, self.source)

    def test_the_module_rule_accepts_every_table_module(self):
        pattern = re.compile(settings_targets.MODULE_ID_PATTERN)
        for domain, entry in settings_targets.DOMAIN_TARGETS.items():
            with self.subTest(domain=domain):
                self.assertRegex(entry.module, pattern)

    def test_the_one_argv_call_carries_the_resolver_s_program(self):
        match = re.search(r"launchProgram\(([^,]+),", self.route)
        if match is None:
            self.fail("the route has no launchProgram() call")
        self.assertEqual(match.group(1).strip(), "settingsProgram")


@unittest.skipIf(NODE is None, "node is not installed: behaviour not run")
class QuickControlsSettingsBehaviourTests(unittest.TestCase):
    """One click per row, executed against counting stubs."""

    def _folded_check_a_resolvable_row_opens_its_own_page(self, label):
        with self.subTest(case=label):
            result = run_row('network'); assert_rows(self, (('result["resolutions"]', self.assertEqual, lambda: result['resolutions'], lambda: [{'domain': 'network'}]), ('result["calls"]', self.assertEqual, lambda: result['calls'], lambda: [{'slot': 'launchProgram', 'program': 'systemsettings', 'arguments': ['kcm_networkmanagement']}]), ('result["message"]', self.assertEqual, lambda: result['message'], lambda: 'Opened the Network settings page through the host bridge')))

    def _folded_check_a_resolvable_row_never_calls_the_dock_label_launcher(self, label):
        with self.subTest(case=label):
            result = run_row("network"); self.assertNotIn("legacy-dock-label", launch_slots(result))

    def _folded_check_the_row_is_enabled_even_when_the_state_model_denies_settings(self, label):
        with self.subTest(case=label):
            # The measured gate: settings.allowed came from the dock-label entry's
            # own canLaunch(), which is false on Plasma, so the button was disabled.
            result = run_row("network", view_allowed=False); self.assertTrue(result["enabled"]); self.assertEqual(launch_slots(result), ["launchProgram"])

    def _folded_check_a_refused_target_opens_nothing_and_says_why(self, label):
        with self.subTest(case=label):
            result = run_row("network", target=QC_TARGETS["refused"]); self.assertEqual(result["calls"], [])
            self.assertEqual(result["message"],
                             "This row has no settings page; nothing was opened.")

    def _folded_check_a_refused_target_is_still_offered_so_it_can_refuse(self, label):
        with self.subTest(case=label):
            result = run_row("network", target=QC_TARGETS["refused"]); self.assertTrue(result["enabled"])

    def _folded_check_a_home_target_opens_the_control_centre_only(self, label):
        with self.subTest(case=label):
            result = run_row("network", target=QC_TARGETS["home"]); self.assertEqual(result["calls"], [{"slot": "launchControlCentre"}]); self.assertEqual(result["message"], QC_TARGETS["home"]["disclosure"])

    def _folded_check_a_failed_page_never_degrades_to_the_home(self, label):
        with self.subTest(case=label):
            result = run_row('network', page_ok=False); assert_rows(self, (('launch_slots(result)', self.assertEqual, lambda: launch_slots(result), lambda: ['launchProgram']), ('"could not open the Network page"', self.assertIn, lambda: 'could not open the Network page', lambda: result['message']), ('"nothing was opened"', self.assertIn, lambda: 'nothing was opened', lambda: result['message'])))

    def _folded_check_a_refused_home_never_degrades_to_the_page(self, label):
        with self.subTest(case=label):
            result = run_row("network", target=QC_TARGETS["home"], home_ok=False); self.assertEqual(launch_slots(result), ["launchControlCentre"])
            self.assertEqual(result["message"],
                             "Settings bridge could not open system Settings")

    def _folded_check_another_program_in_the_target_is_unreadable(self, label):
        with self.subTest(case=label):
            result = run_row("network", target=QC_TARGETS["wrong_program"]); self.assertEqual(result["calls"], [])

    def _folded_check_a_malformed_module_is_unreadable(self, label):
        with self.subTest(case=label):
            result = run_row("network", target=QC_TARGETS["bad_module"]); self.assertEqual(result["calls"], [])

    def _folded_check_a_non_map_answer_is_unreadable(self, label):
        with self.subTest(case=label):
            result = run_row("network", target=None, entry_present=True); self.assertEqual(result["calls"], []); self.assertIn("could not be resolved", result["message"])

    def _folded_check_every_table_domain_is_asked_for_its_own_target(self, label):
        with self.subTest(case=label):
            for domain in settings_targets.DOMAINS:
                with self.subTest(domain=domain):
                    result = run_row(domain); self.assertEqual(result["resolutions"], [{"domain": domain}])

    def _folded_check_a_build_without_the_entry_keeps_the_old_route(self, label):
        with self.subTest(case=label):
            result = run_row('network', entry_present=False); eqs(self, (lambda: result['calls'], lambda: [{'slot': 'legacy-dock-label', 'name': 'Settings'}]))

    def _folded_check_no_route_starts_more_than_one_thing(self, label):
        with self.subTest(case=label):
            for target in (QC_TARGETS["network"], QC_TARGETS["refused"],
                           QC_TARGETS["home"], QC_TARGETS["wrong_program"], None):
                for entry_present in (True, False):
                    with self.subTest(target=target, entry=entry_present):
                        result = run_row('network', target=target, entry_present=entry_present); self.assertLessEqual(len(result['calls']), 1)

    # PR-scope assertion-preserving fold: one labelled subTest row
    # per former test method; labels are the exact before ids.
    _FOLDED_CHECKS = (
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_resolvable_row_opens_its_own_page", _folded_check_a_resolvable_row_opens_its_own_page),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_resolvable_row_never_calls_the_dock_label_launcher", _folded_check_a_resolvable_row_never_calls_the_dock_label_launcher),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_the_row_is_enabled_even_when_the_state_model_denies_settings", _folded_check_the_row_is_enabled_even_when_the_state_model_denies_settings),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_refused_target_opens_nothing_and_says_why", _folded_check_a_refused_target_opens_nothing_and_says_why),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_refused_target_is_still_offered_so_it_can_refuse", _folded_check_a_refused_target_is_still_offered_so_it_can_refuse),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_home_target_opens_the_control_centre_only", _folded_check_a_home_target_opens_the_control_centre_only),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_failed_page_never_degrades_to_the_home", _folded_check_a_failed_page_never_degrades_to_the_home),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_refused_home_never_degrades_to_the_page", _folded_check_a_refused_home_never_degrades_to_the_page),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_another_program_in_the_target_is_unreadable", _folded_check_another_program_in_the_target_is_unreadable),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_malformed_module_is_unreadable", _folded_check_a_malformed_module_is_unreadable),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_non_map_answer_is_unreadable", _folded_check_a_non_map_answer_is_unreadable),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_every_table_domain_is_asked_for_its_own_target", _folded_check_every_table_domain_is_asked_for_its_own_target),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_a_build_without_the_entry_keeps_the_old_route", _folded_check_a_build_without_the_entry_keeps_the_old_route),
        ("test_c100_settings_launch_wiring.py::QuickControlsSettingsBehaviourTests::test_no_route_starts_more_than_one_thing", _folded_check_no_route_starts_more_than_one_thing),
    )

    def test_folded_checks(self):
        for label, check in self._FOLDED_CHECKS:
            check(self, label)


if __name__ == "__main__":
    unittest.main()
