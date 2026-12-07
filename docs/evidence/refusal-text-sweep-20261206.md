# Refusal-text sweep — 2026-12-06

Base: `cb7ee002` (trunk). Branch: `fix/refusal-text-sweep-20261206`.
Worktree: `C:/tmp/refusal-sweep-20261206`.

Question for every user-visible refusal: **does the sentence name a reason the
code actually checked?** A sentence fails if it names no reason ("unavailable"),
or names a cause the code never tested ("not installed" when the lookup only
failed, or when the launcher was merely switched off).

Line numbers are at this branch's head when the sweep was measured
(`c47a7296`, before the refusal-text sweep merged integration `375aa505`).
They are evidence of where each sentence sat on that date, not a live index:
after that merge every `main.cpp` number in this file is a few dozen lines
early, and the sentence and its checking path are unchanged.

## Changed in this sweep

| Path | Sentence | Names reason | Derivable | Tested |
|---|---|---|---|---|
| `prototype/classic/main.cpp:3859` | `<tile> preview only; launching is off in this session` | yes — the launcher opt-in the resolver reads | yes (`WindowActivationState::launcherEnabled()`) | `tests/test_classic_window_activation_host.py::test_a_stopped_tile_names_the_cause_the_gate_holds` |
| `prototype/classic/main.cpp:3861` | `<tile> preview only; not installed in this session` | yes — no allowlisted entry | yes, **guarded** behind the opt-in branch | same test (order assertion) |
| `prototype/classic/QuickControlsOverlay.qml:309` | `canopy-status could not be started — these rows come from the built-in reader` | yes — the child never began executing | yes (`!QProcess::waitForStarted`) | `tests/test_c100_probe_consumption.py::test_a_probe_that_did_not_start_names_itself_and_not_the_host` |
| `prototype/classic/main.cpp:1639` | `Settings could not be opened: the panel and the system Settings app both failed` | yes — both tried targets named | yes (panel `openPanel` and fallback `activate` both returned false) | `tests/test_c100_dock_activation_actions.py:927` |
| `prototype/classic/main.cpp:1691` | `Files preview was not created in this session` | yes — the missing surface | yes (`m_preview == nullptr`) | `tests/test_c100_dock_activation_actions.py:1167` |
| `prototype/classic/main.cpp:1747` | `Trash — the files view was not created in this session` | yes — the missing surface | yes (`m_view == nullptr`) | `tests/test_c100_dock_activation_actions.py:927` |
| `canopy_features/dock/dock_activation_outcome.py:415` | `<tile> could not be opened: no usable panel target` | yes — names the missing target | yes (`surface_available=False`) | `tests/test_c100_dock_focus_outcome.py:545` |
| `canopy_features/dock/dock_activation_outcome.py:431` | `<tile> preview was not created in this session` | yes — names the missing surface | yes (`surface_available=False`) | `tests/test_c100_dock_focus_outcome.py:535` |

Before/after for the three vague ones: `"Settings unavailable"`,
`"Files preview is unavailable"`, `"Trash — the files view is unavailable"` →
the sentences above. The tests that pinned the vague strings were rewritten to
pin the specific ones and to reject the substring `unavailable`.

## Ledger entry — reported, deliberately not patched

**D. `Refusal::NotInstalled` conflates "no entry" with "entry hidden from
menus".** `prototype/classic/SystemAppLauncher.cpp:121-131` returns
`Refusal::NotInstalled` when no allowlisted `.desktop` id resolves **and** when
an id resolves but `g_app_info_should_show()` is false (NoDisplay, Hidden, or
an `OnlyShowIn` that does not match this session). The sentence

| Path | Sentence | Names reason | Derivable | Tested |
|---|---|---|---|---|
| `prototype/classic/DockRefusalText.cpp:12` | `<tile> is not installed on this system` | yes for the absent-entry arm; **overclaims** for the hidden-entry arm | no — the enum carries only "no showable entry" | `prototype/classic/tests/DockRefusalTextTest.cpp:19`, `tests/test_refusal_truth_audit.py` |

Not patched for two reasons, both recorded: separating the two arms needs a new
enum value (a behaviour change, outside "fix the sentence"), and this exact
sentence is the owner-endorsed exemplar from the guest run (Calendar,
`tiles=8 pass=7 refused=1`). The mirror in `dock_activation_outcome.py:477` is
not affected: its `installed` fact is caller-supplied and checked by the caller.

Related vocabulary drift, observed and left alone: `no_files_view`,
`files_view_rejected` and `no_terminal` are emitted by `main.cpp` but are not in
`dock_activation_outcome.REASONS`. That is a token-vocabulary gap, not a
sentence defect; it belongs with a contract change.

## Cleared — honest, derivable, tested

| Path | Sentence(s) | Names reason | Derivable | Tested |
|---|---|---|---|---|
| `prototype/classic/DockRefusalText.cpp:12,16,21,26` | not installed / launching is off in this session / no desktop entry support / could not be launched | yes (see D for the not-installed caveat) | yes — `SystemAppLauncher::Refusal` | `prototype/classic/tests/DockRefusalTextTest.cpp` |
| `prototype/classic/DockRefusalText.cpp:37,43,50` | activation state unavailable / activation ignored: launcher disabled / is running; focus is unavailable | yes — each is a checked input | yes (stateReady, intent, disabled) | same test |
| `prototype/classic/main.cpp:3843-3861` | activation state unavailable / active window / running; focus requires an explicit grant / available to launch / activation ignored | yes | yes (`available`, `active`, `running`, `intent`) | `tests/test_classic_window_activation_host.py` |
| `prototype/classic/LauncherOverlay.qml:257-269` | four launcher-derived sentences + "is not connected in this preview" | yes | yes (`refusal()` probe; empty token = no bridge) | `tests/test_refusal_truth_audit.py:155` |
| `prototype/classic/PreviewWindow.qml:92-103` | No file manager is installed / File launching is off in this session / No desktop entry support in this build / No usable file manager backend / No file manager probe from the host | yes | yes (`refusal()` token, then probe readiness) | `tests/test_refusal_truth_audit.py`, `tests/test_classic_files_file_manager_launch.py` |
| `prototype/classic/SettingsPanel.qml:155-166` | no Settings program is installed / launching off / no entry support / could not be started / no bridge connected | yes | yes (`refusal()` token) | `tests/test_refusal_truth_audit.py` |
| `prototype/classic/SettingsPanel.qml:286,360,369,392,452-479` | Unavailable — <the store/target condition>; System Settings — could not open <page> | yes | yes | `tests/test_c100_settings_target_binding.py` |
| `prototype/classic/TerminalBackend.cpp:160-188` | Terminal launching is disabled; restart with --enable-system-apps / No terminal program found; probed <names> on PATH; <name> is present but not executable | yes — names the probe set and the permission fact | yes (probe result) | `tests/test_c100_status_probe_contract.py` family, fixture at `main.cpp:3694` |
| `prototype/classic/FileManagerBackend.cpp:158-182` | same shape for file managers | yes | yes (probe result) | `tests/test_classic_error_feedback_consistency.py` |
| `prototype/classic/main.cpp:1833` | Terminal unavailable — <backend reason> | yes — reason is the probe sentence above | yes | `main.cpp:3707` fixture `TERMINAL_DOCK_STATUS_FIXTURE_PASS` |
| `prototype/classic/main.cpp:3845` | `<tile> window activation state unavailable` | yes | yes (`indicatorsAvailable`) | `tests/test_classic_window_activation_host.py:132` |
| `prototype/classic/QuickControlsOverlay.qml:302-329` | one sentence per probe token (exit / timeout / oversized / unparsable / contract / schema absent-older-newer) | yes | yes (token producer at `main.cpp:4777-4791`) | `tests/test_c100_probe_consumption.py::ThePanelNamesTheReaderThatAnswered` |
| `canopy_features/notifications/panel_model.py:178-193` | seven distinct "Dismissals unavailable - <store condition>" lines | yes | yes (`STATUS_*` enum) | `tests/test_c100_*` panel-model suites |
| `canopy_features/system/quick_controls_state.py:125-159` | PASS/NOT_RUN/BLOCKED + eleven `Unavailable — <reason>` disclosures | yes (DISCLOSURES is per reason) | yes (`REASON_*`) | quick-controls suites |
| `canopy_features/apps/file_browse_feedback.py:62-78` | handler could not be found / permission denied / no default app / open failed | yes — already repaired from "not installed" | yes (host reason code) | `tests/test_c100_apps_safe_uri_open.py` |
| `canopy_features/apps/native_file_open.py:61-85` | same vocabulary, host side | yes | yes | same suite |
| `canopy_features/windows/x11_client_list.py:113-115` | activation unsupported on this platform / no X11 client list on this platform | yes | yes (`backend`) | `tests/test_c100_window_activation_producer.py` |
| `prototype/classic/ShellMenuPopupSet.qml:357-406` | per-entry disclosure ("The search field cannot take focus from a menu", "Status only, showing the open folder") | yes | yes (declared per entry; source gate rejects an unclassified entry) | `tests/test_classic_menu_actions.py` |

## Test evidence

Run in this worktree, host saturated, each with a 300 s cap:

- `python -m unittest tests.test_classic_window_activation_host` — 10 tests, OK
- `python -m unittest tests.test_c100_dock_activation_actions tests.test_c100_dock_focus_outcome tests.test_refusal_truth_audit` — 155 tests, OK (3 skipped: compiled fixtures not present)
- `python -m unittest tests.test_c100_probe_consumption.ProbeRunTests tests.test_c100_probe_consumption.ThePanelNamesTheReaderThatAnswered` — 15 tests, OK
- Full `tests.test_c100_probe_consumption` — 69 tests, **1 error**, not caused by this sweep:
  `TheRealProbeSpeaksTheReadersContract` requires
  `rust/canopy-status/target/debug/canopy-status.exe`, which is not built in
  this worktree ("cargo is installed ... but the binary was never built").
  No Rust surface was surveyed or built.

## Not surveyed (left for a follow-up)

Rust refusal surfaces (`rust/canopy-contracts/*`, `canopy-evidence/src/verify.rs`),
`canopy_features/installer/{upgrade_ownership,uninstall_integrity,autostart_consent}.py`,
`shellpack/installer.py`, `mint/install_recovery_plan.py`,
`catalog/missing_app_availability.py`, and the guest-script assertions in
`tools/qa/guest_click_*.sh`.

## Pins

`python tools/qa/pin_refresh.py check` at `cb7ee002`: **48 pins, 48 match**.
The pin refresh for this branch is its own commit; see `docs/PIN_WORKFLOW.md`.
`WindowActivationState.h/.cpp` are additionally digest-pinned by
`tests/test_classic_window_activation_host.py` (PR573_HEADER_SHA /
PR573_SOURCE_SHA); those two constants were resynced in the fix commit that
added the read-only `launcherEnabled()` accessor, with the reason recorded
beside them, per the existing resync protocol.
