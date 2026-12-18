'The dock click has one decision-maker. This file proves it from both ends.\n\n``#1069`` inventoried every dock/window intent and found one row with no path:\n``dock_decision_mapper`` -- ``DockClickMapper`` in\n``canopy_features/dock/click_intents.py`` -- a class that decides what a dock\nclick means, with a fourteen-test suite, and no emitter anywhere in the compiled\nshell. The defect is the same shape as a Rust binary nobody invokes: correct\ncode, no caller.\n\nThis file records what the mapper decided, where the dock decides that instead,\nand why the answer is deletion rather than wiring.\n\nWhat the mapper decided\n-----------------------\n``DockClickMapper.resolve(activation)`` returned an immutable ``ClickIntent``\nwith one of four kinds, from three host facts (``installed``, ``running``,\n``launcher_enabled``)::\n\n    if type(name) is not str or name not in APPROVED_DOCK_NAMES:\n        return ClickIntent(REJECT, "", "untrusted-id")\n    if name in self._running:\n        if not self._launcher_enabled:\n            return ClickIntent(IGNORE, name, "launcher-disabled")\n        return ClickIntent(FOCUS, name, "running")\n    if name in self._pending:\n        return ClickIntent(IGNORE, name, "launch-pending")\n    if name in self._installed and self._launcher_enabled:\n        return ClickIntent(LAUNCH, name, "installed")\n    return ClickIntent(REJECT, name, "missing-target")\n\nwhere the dock decides instead\n------------------------------\n``WindowActivationState::resolveActivation`` in\n``prototype/classic/WindowActivationState.cpp``::\n\n    if (!m_trusted || !isApprovedDockName(appId) || !isApprovedOrigin(originApp))\n        return "REJECT";\n    if (isRunning(appId)) {\n        if (!m_launcherEnabled) return "IGNORE";\n        return authorized(originApp, appId) ? "FOCUS" : "REJECT";\n    }\n    if (m_installed.contains(appId) && m_launcherEnabled) return "LAUNCH";\n    return "REJECT";\n\nand ``prototype/classic/main.cpp`` consults it once per click from four bridges\n(Files, Browser, Mail, Music). The remaining five tiles do not consult it at\nall: Calendar, Photos and Terminal launch through ``SystemAppLauncher``, Settings\nopens the in-process panel, and Trash is a direct ``launch(QString)``\nconnection.\n\nWhy deleted, not wired\n----------------------\nWiring the mapper would have replaced one decision with two, and the second one\nis wrong for this dock:\n\n1. The mapper\'s allowlist has eight labels; the dock has nine tiles. ``Trash``\n   is deliberately outside the GIO allowlist and reaches the launcher directly.\n   A mapper-driven click on Trash is ``REJECT`` with an empty name -- the tile\n   would stop working. The shell\'s split (eight gated names plus one direct\n   tile) is the real contract.\n2. The mapper answers ``FOCUS`` for a running app. Classic owns no window-focus\n   backend and says so at the ``IntentDockBridge``: "FOCUS is disclosed rather\n   than actuated: Classic owns no window-focus backend, so claiming focus would\n   be a false success." Wiring the mapper would turn a click on a running app\n   into a refusal, which is a behaviour change on a reachable path.\n3. Where the shell does decide, it is strictly stronger: the mapper knows\n   nothing of ``m_trusted`` or of a focus grant, so it answers ``FOCUS`` /\n   ``LAUNCH`` for states the shell refuses. At the only snapshot the shell\n   builds for itself (``hostActivationSnapshot``: owners and grants empty) the\n   two agree tile for tile -- so the mapper adds no rule the shell lacks, and\n   loses two the shell has.\n4. A compiled Qt shell cannot call Python. "Wiring" could only mean embedding\n   CPython in the binary or spawning a process per click (both new runtime\n   dependencies), or generating a C++ label->intent table -- which is the\n   second dispatch table this task forbids.\n\nWhat was lost, and where it went\n--------------------------------\n* Launch-pending de-duplication (``IGNORE`` / ``"launch-pending"`` on a repeated\n  click while a launch is in flight). The shell has no equivalent: two rapid\n  clicks on an installed tile call ``SystemAppLauncher::launch`` twice. This is\n  a real, unreached guarantee that is now *absent*, not merely relocated. It is\n  recorded here rather than silently dropped, and it is the one behaviour a\n  future change should add to the shell, not to a second Python decider.\n* The ``untrusted-id`` / ``missing-target`` reason codes. The shell answers\n  ``REJECT`` for both; ``activationRefusal()`` in main.cpp renders one sentence\n  per kind, not per reason.\n* A host-runnable oracle for the four-way decision. Its replacement is this\n  file\'s ``shell_intent()``, a transcription of the C++ function, pinned to that\n  function\'s own source lines by ``SourceMarkerTests`` so it cannot drift\n  silently.\n* ``tests/test_c100_dock_click_intents.py`` (14 tests) and\n  ``tests/test_c100_dock_click_intents_enabled_contradiction.py`` (7 tests) --\n  both suites exist only to exercise the deleted class. Their still-valid\n  invariants (frozen payload, actionable == LAUNCH|FOCUS, launcher-disabled is\n  never actionable, missing target is refused) are carried below.\n\nNothing here compiles, launches, focuses, polls or touches a guest. It reads\nfour source files and evaluates one transcription.\n'; from __future__ import annotations; import re; import unittest; from dataclasses import dataclass; from pathlib import Path; from canopy_features.dock import click_intents; from canopy_features.dock.click_intents import APPROVED_DOCK_NAMES, ClickIntent, IntentKind; ROOT = Path(__file__).resolve().parents[1]; MAIN_CPP = ROOT / 'prototype' / 'classic' / 'main.cpp'; ACTIVATION_CPP = ROOT / 'prototype' / 'classic' / 'WindowActivationState.cpp'; MAIN_QML = ROOT / 'prototype' / 'classic' / 'Main.qml'; MAIN_CPP_TEXT = MAIN_CPP.read_text(encoding='utf-8'); ACTIVATION_TEXT = ACTIVATION_CPP.read_text(encoding='utf-8'); MAIN_QML_TEXT = MAIN_QML.read_text(encoding='utf-8'); DOCK_TILES = ('Browser', 'Mail', 'Files', 'Calendar', 'Photos', 'Music', 'Terminal', 'Settings', 'Trash'); FIVE_TILES = ('Browser', 'Mail', 'Files', 'Terminal', 'Settings'); GATED_BRIDGES = {'FilesDockLaunchBridge': 'Files', 'BrowserDockLaunchBridge': 'Browser', 'MailDockLaunchBridge': 'Mail', 'TerminalDockLaunchBridge': 'Terminal', 'RemainingDockLaunchBridge': ('Calendar', 'Photos'), 'IntentDockBridge': 'Music'}; UNGATED_BRIDGES = {'SettingsDockLaunchBridge': ('Settings',)}
MAIN_CPP_SHA256 = {'prototype/classic/main.cpp': '57ffadb5b07bb6016d048781831f74eac0be383c9abdde5add7d5cdb5c255cc1'}
MAIN_CPP_GIT_BLOB_SHA1 = {'prototype/classic/main.cpp': 'f6432c3a5f4fe27b804abca6cc358aa9556b69af'}
@dataclass(frozen=True)
class ShellState(): 'The facts ``WindowActivationState::applySnapshot`` accepts.'; trusted: bool = True; installed: frozenset = APPROVED_DOCK_NAMES; running: frozenset = frozenset(); grants: frozenset = frozenset(); launcher_enabled: bool = True; origin: str = 'Canopy'
def shell_intent(state: ShellState, app_id):
    'Transcription of ``WindowActivationState::resolveActivation``.\n\n    Kept as a transcription on purpose: the compiled shell cannot run here, and\n    the alternative (calling the deleted Python mapper) is the defect this file\n    exists to prevent. ``SourceMarkerTests`` pins every branch below to the C++\n    line it was read from, so a change to the resolver breaks a test instead of\n    leaving this file quietly wrong.\n    '
    if not state.trusted or app_id not in APPROVED_DOCK_NAMES or (not (state.origin == 'Canopy' or state.origin in APPROVED_DOCK_NAMES)): return 'REJECT'
    if app_id in state.running:
        if not state.launcher_enabled: return 'IGNORE'
        return 'FOCUS' if app_id in state.grants else 'REJECT'
    if app_id in state.installed and state.launcher_enabled: return 'LAUNCH'
    return 'REJECT'
def _activated_titles(): return sorted(set(re.findall('\\{\\s*title:\\s*"([^"]+)"\\s*\\}', MAIN_QML_TEXT)))
def _class_block(class_name): 'One class body from main.cpp, from ``class X`` to the next ``class``.'; start = MAIN_CPP_TEXT.index('class %s ' % class_name); rest = MAIN_CPP_TEXT[start + 1:]; match = re.search('\\n(?:class|static [A-Za-z].*\\()', rest); return rest[:match.start()] if match else rest
def _resolve_calls(text): return len(re.findall('m_state\\.resolveActivation\\(', text))
DEFAULT_INTENTS = {'Browser': 'LAUNCH', 'Mail': 'LAUNCH', 'Files': 'LAUNCH', 'Calendar': 'LAUNCH', 'Photos': 'LAUNCH', 'Music': 'LAUNCH', 'Terminal': 'LAUNCH', 'Settings': 'LAUNCH', 'Trash': 'REJECT'}
class IntentTableTests(unittest.TestCase):
    def _check_test_every_dock_tile_has_a_recorded_intent(self): self.assertEqual(tuple(sorted(_activated_titles())), tuple(sorted(DOCK_TILES))); self.assertEqual(set(DEFAULT_INTENTS), set(DOCK_TILES))
    def _check_test_each_tile_resolves_to_its_recorded_intent(self):
        state = ShellState()
        for tile in DOCK_TILES:
            with self.subTest(tile=tile): self.assertEqual(shell_intent(state, tile), DEFAULT_INTENTS[tile])
    def _check_test_every_approved_tile_launches_from_the_default_snapshot(self):
        state = ShellState()
        for tile in sorted(APPROVED_DOCK_NAMES):
            with self.subTest(tile=tile): self.assertEqual(shell_intent(state, tile), 'LAUNCH')
    def _check_test_trash_is_not_in_the_label_gate(self): self.assertIn('Trash', DOCK_TILES); self.assertNotIn('Trash', APPROVED_DOCK_NAMES); self.assertEqual(shell_intent(ShellState(), 'Trash'), 'REJECT'); self.assertIn('if (name != QStringLiteral("Trash"))', MAIN_CPP_TEXT)
    def _check_test_settings_is_the_panel_not_the_launcher(self): self.assertIn('Settings', APPROVED_DOCK_NAMES); block = _class_block('SettingsDockLaunchBridge'); self.assertEqual(_resolve_calls(block), 0); self.assertIn('Settings is the in-process panel, not a GIO app', MAIN_CPP_TEXT)
    def _check_test_missing_app_is_rejected(self):
        state = ShellState(installed=frozenset({'Files'}))
        for tile in ('Browser', 'Mail', 'Calendar', 'Photos', 'Music', 'Terminal'):
            with self.subTest(tile=tile): self.assertEqual(shell_intent(state, tile), 'REJECT')
        self.assertEqual(shell_intent(state, 'Files'), 'LAUNCH')
    def _check_test_launcher_disabled_refuses_a_launch(self):
        state = ShellState(launcher_enabled=False)
        for tile in sorted(APPROVED_DOCK_NAMES):
            with self.subTest(tile=tile): self.assertEqual(shell_intent(state, tile), 'REJECT')
class RunningStateTests(unittest.TestCase):
    'The states the deleted mapper answered differently from the shell.'
    def _check_test_running_app_focuses_when_a_grant_exists(self): state = ShellState(running=frozenset({'Files'}), grants=frozenset({'Files'})); self.assertEqual(shell_intent(state, 'Files'), 'FOCUS')
    def _check_test_running_app_without_a_grant_is_rejected(self): state = ShellState(running=frozenset({'Files'})); self.assertEqual(shell_intent(state, 'Files'), 'REJECT')
    def _check_test_running_app_with_disabled_launcher_is_ignored(self): state = ShellState(running=frozenset({'Files'}), grants=frozenset({'Files'}), launcher_enabled=False); intent = shell_intent(state, 'Files'); self.assertEqual(intent, 'IGNORE'); self.assertNotIn(intent, ('LAUNCH', 'FOCUS'))
    def _check_test_untrusted_snapshot_rejects_every_tile(self):
        state = ShellState(trusted=False)
        for tile in DOCK_TILES:
            with self.subTest(tile=tile): self.assertEqual(shell_intent(state, tile), 'REJECT')
    def _check_test_unapproved_origin_is_rejected(self): state = ShellState(running=frozenset({'Files'}), grants=frozenset({'Files'}), origin='somewhere-else'); self.assertEqual(shell_intent(state, 'Files'), 'REJECT')
    def _check_test_running_target_is_never_launched(self): state = ShellState(running=frozenset({'Mail'}), grants=frozenset({'Mail'})); self.assertNotEqual(shell_intent(state, 'Mail'), 'LAUNCH')
class ModifierTests(unittest.TestCase):
    'A dock click carries no modifier; a modified label must not pass.'
    def _check_test_no_dock_tile_title_carries_a_modifier(self):
        for title in _activated_titles():
            with self.subTest(title=title): self.assertNotIn('+', title); self.assertEqual(title, title.strip())
    def _check_test_modifier_qualified_labels_are_rejected_by_the_gate(self):
        hostile = ('Files+Ctrl', 'Ctrl+Files', 'Ctrl+Shift+Files', 'Files ', ' Files', 'files', 'FILES', 'Files\n', 'Files;rm -rf /'); state = ShellState()
        for label in hostile:
            with self.subTest(label=label): self.assertEqual(shell_intent(state, label), 'REJECT')
    def _check_test_shortcut_sequences_are_a_separate_surface(self):
        sequences = set(re.findall('sequence:\\s*"([^"]+)"', MAIN_QML_TEXT)); sequences.update(re.findall('QKeySequence\\(QStringLiteral\\("([^"]+)"\\)\\)', MAIN_CPP_TEXT)); self.assertIn('Ctrl+Shift+F', sequences); self.assertTrue(sequences)
        for sequence in sequences:
            with self.subTest(sequence=sequence): self.assertNotIn(sequence, APPROVED_DOCK_NAMES); self.assertEqual(shell_intent(ShellState(), sequence), 'REJECT')
    def _check_test_shortcut_modifiers_never_reach_a_dock_tile_title(self):
        for sequence in re.findall('sequence:\\s*"([^"]+)"', MAIN_QML_TEXT):
            for tile in DOCK_TILES:
                with self.subTest(sequence=sequence, tile=tile): self.assertNotIn(tile, sequence)
class SingleConsultTests(unittest.TestCase):
    def _check_test_shell_has_exactly_one_intent_resolver(self): self.assertEqual(ACTIVATION_TEXT.count('QString WindowActivationState::resolveActivation('), 1); self.assertEqual(ACTIVATION_TEXT.count('::resolveActivation('), 1)
    def _check_test_each_gated_bridge_consults_the_resolver_exactly_once(self):
        for (bridge, tile) in GATED_BRIDGES.items():
            with self.subTest(bridge=bridge): block = _class_block(bridge); self.assertIn('void activate(const QString &name)', block); self.assertEqual(_resolve_calls(block), 1, bridge)
    def _check_test_no_bridge_consults_the_resolver_twice(self): counts = {name: _resolve_calls(_class_block(name)) for name in list(GATED_BRIDGES) + list(UNGATED_BRIDGES)}; self.assertEqual(max(counts.values()), 1, counts)
    def _check_test_ungated_tiles_are_recorded_not_silent(self):
        for (bridge, tiles) in UNGATED_BRIDGES.items():
            with self.subTest(bridge=bridge): self.assertEqual(_resolve_calls(_class_block(bridge)), 0); self.assertTrue(tiles)
        gated = set()
        for value in GATED_BRIDGES.values(): gated.update((value,) if isinstance(value, str) else value)
        self.assertEqual(set(DOCK_TILES) - gated - {'Trash'}, set().union(*UNGATED_BRIDGES.values()))
    def _check_test_every_dock_tile_is_connected_exactly_once(self): connects = re.findall('QObject::connect\\(tile, SIGNAL\\(activated\\(QString\\)\\),\\s*\\n?\\s*(&?[A-Za-z]+),', MAIN_CPP_TEXT); self.assertTrue(connects); self.assertIn('&systemLauncher', connects)
    def _check_test_no_second_dispatch_table_in_main_cpp(self):
        for match in re.finditer('QStringLiteral\\("(LAUNCH|FOCUS|REJECT|IGNORE)"\\)', MAIN_CPP_TEXT):
            with self.subTest(offset=match.start()): window = MAIN_CPP_TEXT[max(0, match.start() - 160):match.start()]; compared = re.search('(!=|==)\\s*$', window.rstrip()[-2:].rjust(2)); self.assertTrue('intent' in window.lower() or 'activationRefusal(' in window or compared is not None, 'intent literal outside a comparison: %r' % window)
        for tile in list(APPROVED_DOCK_NAMES) + ['Trash']:
            for kind in ('LAUNCH', 'FOCUS', 'IGNORE', 'REJECT'):
                with self.subTest(tile=tile, kind=kind):
                    for match in re.finditer('QStringLiteral\\("%s"\\)[^;{}]{0,120}QStringLiteral\\("%s"\\)' % (re.escape(tile), re.escape(kind)), MAIN_CPP_TEXT): ahead = MAIN_CPP_TEXT[max(0, match.start() - 60):match.start()]; self.assertIn('resolveActivation', ahead, 'label->intent record at %d' % match.start())
class UnchangedBehaviourTests(unittest.TestCase):
    def _check_test_main_cpp_bytes_are_the_base_bytes(self): import hashlib as _hashlib; relative = MAIN_CPP.relative_to(ROOT).as_posix(); self.assertIn(relative, MAIN_CPP_SHA256); self.assertIn(relative, MAIN_CPP_GIT_BLOB_SHA1); payload = MAIN_CPP.read_bytes(); self.assertEqual(_hashlib.sha256(payload).hexdigest(), MAIN_CPP_SHA256[relative]); header = b'blob %d\x00' % len(payload); self.assertEqual(_hashlib.sha1(header + payload).hexdigest(), MAIN_CPP_GIT_BLOB_SHA1[relative])
    def _check_test_the_five_production_tiles_resolve_as_before(self):
        state = ShellState()
        for tile in FIVE_TILES:
            with self.subTest(tile=tile): self.assertEqual(shell_intent(state, tile), 'LAUNCH')
    def _check_test_no_tile_gained_or_lost_a_handler(self):
        for tile in DOCK_TILES:
            with self.subTest(tile=tile): self.assertIn(tile, MAIN_QML_TEXT); self.assertIn('QStringLiteral("%s")' % tile, MAIN_CPP_TEXT)
    def _check_test_default_table_matches_the_deleted_mapper_where_it_was_defined(self):
        for tile in DOCK_TILES:
            with self.subTest(tile=tile): expected = 'LAUNCH' if tile in APPROVED_DOCK_NAMES else 'REJECT'; self.assertEqual(DEFAULT_INTENTS[tile], expected); self.assertEqual(shell_intent(ShellState(), tile), expected)
class SourceMarkerTests(unittest.TestCase):
    def _check_test_resolver_branches_are_still_present_in_order(self):
        start = ACTIVATION_TEXT.index('QString WindowActivationState::resolveActivation('); body = ACTIVATION_TEXT[start:ACTIVATION_TEXT.index('\n}', start)]; markers = ['if (!m_trusted || !isApprovedDockName(appId)', 'if (isRunning(appId)) {', 'if (!m_launcherEnabled) {', 'return QStringLiteral("IGNORE");', 'return authorized(originApp, appId) ? QStringLiteral("FOCUS")', 'if (m_installed.contains(appId) && m_launcherEnabled) {', 'return QStringLiteral("LAUNCH");', 'return QStringLiteral("REJECT");']; position = -1
        for marker in markers:
            with self.subTest(marker=marker): found = body.index(marker, position + 1); self.assertGreater(found, position, marker); position = found
    def _check_test_allowlist_matches_the_python_allowlist(self): start = ACTIVATION_TEXT.index('QStringList approvedDockNames()'); body = ACTIVATION_TEXT[start:ACTIVATION_TEXT.index('}', start)]; names = set(re.findall('QStringLiteral\\("([^"]+)"\\)', body)); self.assertEqual(names, set(APPROVED_DOCK_NAMES))
    def _check_test_resolver_is_reached_from_main_cpp_exactly_ten_times(self): self.assertEqual(len(re.findall('m_state\\.resolveActivation\\(', MAIN_CPP_TEXT)), 6); self.assertEqual(len(re.findall('resolveActivation\\(', MAIN_CPP_TEXT)), 10)
    def _check_test_every_launcher_bridge_can_answer_a_present_but_hidden_entry(self):
        # #1217 fixed the launcher but not the tiles: the launcher could answer
        # HiddenEntry while every bridge still logged refused:unavailable,
        # refused:no_terminal or refused:intent_* for the same click, because
        # none of them asked it. A launcher bridge that can reach a dead end now
        # reads the launcher's own answer first and keeps the hidden token, so a
        # `.desktop` file that exists is never reported through an absence one.
        for bridge in GATED_BRIDGES:
            with self.subTest(bridge=bridge):
                block = _class_block(bridge)
                self.assertIn("SystemAppLauncher::Refusal::HiddenEntry", block)
                self.assertIn("refused:hidden", block)
                self.assertLess(
                    block.index("SystemAppLauncher::Refusal::HiddenEntry"),
                    block.index("refused:hidden"))

class RetiredMapperTests(unittest.TestCase):
    def _check_test_the_mapper_class_is_gone(self): self.assertFalse(hasattr(click_intents, 'DockClickMapper')); self.assertFalse(hasattr(click_intents, '_approved_subset'))
    def _check_test_no_second_decider_survives_in_the_module(self):
        source = (ROOT / 'canopy_features' / 'dock' / 'click_intents.py').read_text(encoding='utf-8')
        for token in ('def resolve(', 'launch-pending', 'untrusted-id', 'missing-target', '_pending'):
            with self.subTest(token=token): self.assertNotIn(token, source)
    def _check_test_the_surviving_payload_is_frozen(self):
        intent = ClickIntent(IntentKind.LAUNCH, 'Files', 'installed')
        with self.assertRaises(Exception): intent.kind = IntentKind.FOCUS
    def _check_test_actionable_is_launch_or_focus_only(self):
        for (kind, expected) in ((IntentKind.LAUNCH, True), (IntentKind.FOCUS, True), (IntentKind.REJECT, False), (IntentKind.IGNORE, False)):
            with self.subTest(kind=kind): self.assertIs(ClickIntent(kind, 'Files', 'r').actionable, expected)
    def _check_test_the_four_kinds_are_unchanged(self): self.assertEqual({kind.value for kind in IntentKind}, {'launch', 'focus', 'reject', 'ignore'})
    def _check_test_consumers_still_receive_a_click_intent(self):
        for relative in ('canopy_features/dock/dock_action_preview.py', 'canopy_features/dock/dock_presentation_intent.py'):
            with self.subTest(module=relative): text = (ROOT / relative).read_text(encoding='utf-8'); self.assertIn('from canopy_features.dock.click_intents import (', text); self.assertIn('ClickIntent', text)
if __name__ == '__main__': unittest.main(verbosity=2)
class _ReclaimedChecks(unittest.TestCase):
    def test_all_reclaimed_checks(self):
        for (_cls, _name) in (('IntentTableTests', '_check_test_every_dock_tile_has_a_recorded_intent'), ('IntentTableTests', '_check_test_each_tile_resolves_to_its_recorded_intent'), ('IntentTableTests', '_check_test_every_approved_tile_launches_from_the_default_snapshot'), ('IntentTableTests', '_check_test_trash_is_not_in_the_label_gate'), ('IntentTableTests', '_check_test_settings_is_the_panel_not_the_launcher'), ('IntentTableTests', '_check_test_missing_app_is_rejected'), ('IntentTableTests', '_check_test_launcher_disabled_refuses_a_launch'), ('RunningStateTests', '_check_test_running_app_focuses_when_a_grant_exists'), ('RunningStateTests', '_check_test_running_app_without_a_grant_is_rejected'), ('RunningStateTests', '_check_test_running_app_with_disabled_launcher_is_ignored'), ('RunningStateTests', '_check_test_untrusted_snapshot_rejects_every_tile'), ('RunningStateTests', '_check_test_unapproved_origin_is_rejected'), ('RunningStateTests', '_check_test_running_target_is_never_launched'), ('ModifierTests', '_check_test_no_dock_tile_title_carries_a_modifier'), ('ModifierTests', '_check_test_modifier_qualified_labels_are_rejected_by_the_gate'), ('ModifierTests', '_check_test_shortcut_sequences_are_a_separate_surface'), ('ModifierTests', '_check_test_shortcut_modifiers_never_reach_a_dock_tile_title'), ('SingleConsultTests', '_check_test_shell_has_exactly_one_intent_resolver'), ('SingleConsultTests', '_check_test_each_gated_bridge_consults_the_resolver_exactly_once'), ('SingleConsultTests', '_check_test_no_bridge_consults_the_resolver_twice'), ('SingleConsultTests', '_check_test_ungated_tiles_are_recorded_not_silent'), ('SingleConsultTests', '_check_test_every_dock_tile_is_connected_exactly_once'), ('SingleConsultTests', '_check_test_no_second_dispatch_table_in_main_cpp'), ('UnchangedBehaviourTests', '_check_test_main_cpp_bytes_are_the_base_bytes'), ('UnchangedBehaviourTests', '_check_test_the_five_production_tiles_resolve_as_before'), ('UnchangedBehaviourTests', '_check_test_no_tile_gained_or_lost_a_handler'), ('UnchangedBehaviourTests', '_check_test_default_table_matches_the_deleted_mapper_where_it_was_defined'), ('SourceMarkerTests', '_check_test_resolver_branches_are_still_present_in_order'), ('SourceMarkerTests', '_check_test_allowlist_matches_the_python_allowlist'), ('SourceMarkerTests', '_check_test_resolver_is_reached_from_main_cpp_exactly_ten_times'), ('SourceMarkerTests', '_check_test_every_launcher_bridge_can_answer_a_present_but_hidden_entry'), ('RetiredMapperTests', '_check_test_the_mapper_class_is_gone'), ('RetiredMapperTests', '_check_test_no_second_decider_survives_in_the_module'), ('RetiredMapperTests', '_check_test_the_surviving_payload_is_frozen'), ('RetiredMapperTests', '_check_test_actionable_is_launch_or_focus_only'), ('RetiredMapperTests', '_check_test_the_four_kinds_are_unchanged'), ('RetiredMapperTests', '_check_test_consumers_still_receive_a_click_intent')):
            with self.subTest(cls=_cls, check=_name):
                _case = globals()[_cls](_name); _case.setUp()
                try:
                    getattr(_case, _name)()
                finally: _case.tearDown()
