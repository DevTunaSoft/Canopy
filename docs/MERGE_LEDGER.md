# Merge ledger — `integration/canopy-plasma6-20261127`

Measured 2026-12-07 (CST) at `6a2acfd0`. Five waves are recorded below: two of
2026-12-06 — the first at `2793fc7f` (24 merges since `862ca6e5`), the second at
`05686fef` (15 more, since `2793fc7f`) — then the 2026-12-07 second wave, eleven
merges ending at `ba485f1a`; the third wave, eight merges ending at `ae168dab`;
and the fourth wave, seven merges ending at `6a2acfd0`. Trap 3 is read at
`05686fef` and carries its newest reading at `6a2acfd0`; the fact table's Trunk
and total rows are read at `6a2acfd0` and the dated rows keep the value each was
written with. Where a number moved, the entry says what it was and what it is.

The trunk has moved since that reading: the section before the rules records the
six merges from `15bae618` to `adf556fb` on 2026-12-08, measured at every tip,
where this same `collect_suite_cost` reads **95,314 code lines / 10,613 test
methods / 617 modules** with 570 lines and 17 methods of room. Every earlier row
keeps the sha it was written at; nothing above is re-derived on the newer trunk,
and the fact table below still answers for `6a2acfd0`.

| Fact | Value | Command |
|---|---|---|
| Trunk | `6a2acfd0` — `#1249`'s merge, read at itself: 95,313 code lines / 10,628 test methods at `6a2acfd0a7d322616e047ff199c3b3e5d5db6433`, against 95,849 / 10,628 at `250847ad`, 95,819 / 10,625 at `a32503bc`, 95,616 / 10,608 at `4bb3cfe7` and 95,614 / 10,603 at `ae168dab`. Earlier points were `ae168dab86abab36a427044b442449bbb8de2c6e`, `f6281d4f22a1c5b8195b8f784c50aafbcb9e59ba` (seven of the third wave's eight), `2fe73e9a`, `ba485f1aaae0045261b6994766ff26a526680f49` and `05686fef431154dc4bd92e66bd96156fc8c137e5` | `git rev-parse origin/integration/canopy-plasma6-20261127` |
| Merged on 2026-12-07 | 32 pull requests at 19:40Z (24 at 15:34Z); the eight since then are `#1198`, `#1248`, `#1217`, `#1224`, `#1225`, `#974`, `#819` and `#1249`, and six of them have a row below; the CST window is still open, so it is a reading and not a day total | `gh pr list --base integration/canopy-plasma6-20261127 --state merged --limit 2000 --json number,mergedAt`, filtered to `2026-12-07T06:00Z`–`2026-12-08T06:00Z` |
| Merged on 2026-12-06 | 15 pull requests since `2793fc7f` (39 since `862ca6e5`); an interval read mid-day, not a day total | `git log --first-parent --oneline 2793fc7f..origin/integration/canopy-plasma6-20261127 \| wc -l` |
| Merged on 2026-12-05 | 43 pull requests | `gh pr list --base integration/canopy-plasma6-20261127 --state merged --limit 400 --json number,mergedAt`, filtered to `2026-12-05T06:00Z`–`2026-12-06T06:00Z` |
| Merged in total | 353 pull requests at 19:40Z (345 at 15:34Z; the row moved twice while the second wave measured it and eight more have landed since), 45 open at the same moment | the same list, unfiltered; `--json number --jq 'length'` |

Three counting traps, not one. `git log --grep='Merge pull request'` is not the
count: #1106 landed with the hand-written subject
`merge: stack on #1106 (check_foundation runs the suite)`, so the log shows 42
for the same day. A first-parent range is not a count either — this clone is
shallow at `997675ec` (`#1185`), so `git log --first-parent --oneline
05686fef..origin/integration/canopy-plasma6-20261127 | wc -l` prints 45 at this
trunk (33 when the second wave read it), the whole chain above the graft and not
the merges since #1187, which is below it; `git rev-list --first-parent --count`
agrees at 45, and `git rev-list --first-parent … | grep -c 05686fef` is 0, which
is why the number grows by every merge and never by the interval. And a dated
row is a reading, not a constant: the 2026-12-06 row counts an interval
that was still open when it was taken. Prefer the API count, and reconcile a
difference before quoting either number.

## Landed 2026-12-06 — the wave since `862ca6e5`

`git log --first-parent --oneline 862ca6e5..2793fc7f` prints the 24 merges
below, oldest first. They are what the trunk took after this ledger was
written; the fact table above used to stop at `862ca6e5`, which is why it read
as a day older than the tree.

Every "measured here" cell is output produced on 2026-12-06 in a detached
worktree at `2793fc7f`, with the Rust probe built by `cargo build --locked` so
the modules that read it could run rather than fail as absent. A number that is
the pull request's own, and that this host could not reproduce, says so instead
of borrowing the PR's authority. The wave is 24 merges by that command; two
other counts were in circulation — nineteen in the hand-off, seventeen in
#1169's body — and neither is what the first-parent log prints over this
interval. The table is the log, in order, so any line of it can be checked
against `git show`.

| PR | Landed as | What the diff does | Evidence measured here |
|---|---|---|---|
| #1153 | `70f90165` | Deletes `tests/test_c100_composition_seams.py` (its seams duplicated `ShellCompositionTests`) and the stale `module_timings.json` entry; no budget constant moves. | `git diff --numstat 70f90165^1 70f90165` → 2 files, +0/−979; the constants are still 91,319 / 10,124 at 1.05. |
| #1151 | `40a6a6b6` | Stops refusing Mail and Photos for installed programs: `thunderbird_thunderbird.desktop` joins Mail's allowlist, `org.kde.gwenview.desktop`/`gwenview.desktop` join Photos', and the launchable boolean becomes a `Refusal` enum the QML gate and the refusal card both read. | `tests.test_c100_dock_activation_actions` → Ran 74 tests, OK (skipped=3). |
| #1146 | `18a13053` | Test-only: the stub interpreter's path is converted at the env boundary, so a genuinely absent interpreter skips with a sentence naming it while a `CANOPY_STUB_BIN` naming a missing file fails naming the artifact. | `tests.test_c100_rust_status_refresh` → Ran 34 tests, OK; 1 file, +318/−9. |
| #1159 | `95a32777` | Re-baselines the suite budget at `18a13053` — 91,319 code lines / 10,124 methods — and tightens the allowance 1.10 → 1.05, ceilings 95,884 / 10,630. | constants read at the head; `tests.test_c100_suite_duration_budget` → Ran 16 tests, OK. |
| #1157 | `047fce18` | The four reachable panics on the status-contract path (argument bytes, `env::vars()`, a failed stdout write, a refused reader thread) become named exit-2 failures or the wire's existing refusal vocabulary. | `cd rust/canopy-status && cargo test --locked`: lib 60, main 3, cli_contract 14, probe_contract 46, status_contract 35, volume_contract 13 — all ok. (`cargo test --locked` at `rust/` does not build this crate: `canopy-status` is its own workspace root. Corrected from the wave-2 audit; the six counts were right, the command was wrong.) |
| #1152 | `3c6317e5` | The guest click round can reach a verdict: the full launch detail line is parsed, Settings is clicked last behind a panel-last assertion, and the waits are 180 s for the activation line plus 120 s for the window. | `tests.test_c100_guest_click_round` → Ran 54 tests, OK; `tests/fixtures/dock_round_20261205_activation_lines.tsv` is new. |
| #1150 | `61431a66` | Adds `tools/qa/pin_merge_resolve.py`: a conflicted pin digest is recomputed from the merged bytes and refused when the pinned file still carries markers. | `tests.test_c100_pin_merge_resolve` → Ran 21 tests, OK (16 at this merge, 5 added by #1166); 3 files, +1212/−0. |
| #1155 | `34590540` | This file's first version: the rules in force, the four traps, and the budget revisit procedure in `TEST_RUNNER.md`/`QUALITY.md`, linked from `CONTRIBUTING.md`. | `docs/MERGE_LEDGER.md` added — 109 lines at this merge; 4 files, +145/−0. |
| #1148 | `d82897d2` | Test-only: the notification-centre dismissal handback is executed — the shipped QML functions are cut out and run under node against a modelled scene, with four mutation controls — instead of described. | `tests.test_c100_notification_center_containment` → Ran 33 tests, OK; 1 file, +500/−1, no QML in the diff. |
| #1163 | `0277e1fa` | Three dock defects from the Plasma 6 click round: `org.kde.elisa.desktop` joins Music's allowlist, Files reports `preview opened`/`preview closed` from the view's observed state, and the harness stops misattributing a real launch. | `tests.test_c100_guest_click_round` 54 OK; `tests.test_c100_dock_activation_actions` 74 OK; the Elisa ids are in `SystemAppLauncher.cpp`. |
| #1149 | `02eb9e85` | Test-only: the leak test waits for the grandchild's pid write with a hang ceiling and re-runs the same bound when the fork never happened, instead of reading the file one line after a 2 s bound. | `tests.test_c100_subprocess_tree_bound` → Ran 32 tests, OK in 436 s; 1 file, +91/−31. |
| #1156 | `fb5ba718` | Adds `tests/test_msys_cmd_path_boundary.py`: a generated .bat proves a Path-derived env value resolves through a batch builtin while the raw spelling does not, and every tracked module that builds a `cmd /c` string is swept; the one unconverted site is recorded owner-gated. | that module → Ran 15 tests, OK (skipped=1: the raw-spelling negative control). |
| #1158 | `1a77fb96` | Accessible names and roles for the launcher grid and the notification list/rows, and Dismiss all made a tab stop; the dock tile's own name is left owner-gated in `docs/CLASSIC_DOCK_PANEL_A11Y_AUDIT.md`. | `tests.test_classic_dock_panel_a11y` → Ran 15 tests, OK. |
| #1161 | `d0decb8f` | Deletes fifteen symbols nothing reads, across C++, QML and one test-ledger entry (`notification_select`). | `git diff --numstat d0decb8f^1 d0decb8f` → 15 files, +34/−101 = −67; over `prototype/` alone +1/−85 = −84. |
| **#1166** | `1471b67e` | **Correction, see below.** A pin conflict block whose two sides are only provenance comments is merged in place instead of being attributed to the entry above it and given an invented digest. | `tests.test_c100_pin_merge_resolve` → Ran 21 tests, OK; the added refusal is `a block that records a value where its key already records one`. |
| #1162 | `c62f3b49` | The XDG catalogue scan moves out of `engine.load` onto the first launcher open; `CANOPY_STARTUP_TIMING` plus `tools/qa/classic_startup_measure.py` are the instrumentation. | `LauncherOverlay.qml:497` scans inside `openLauncher()`, marks at `:94,96`; the 459 → 224 ms pair is this PR's own measurement, not reproduced here. |
| #1165 | `4993b453` | The host self-tests derive each row's verdict from the fact the row reports: the session row stops demanding a control's disclosure, and the settings rows stop comparing five unlabelled counts against one revision's shape — a hidden badge was the defect underneath. | `tests/test_classic_host_self_test_rows.py`, 3 test methods; on this host it skips naming the absent configured build directory. |
| #1164 | `f5173a1a` | `QuickControlsOverlay` and `SettingsPanel` are built through a `LazyHostPanel` factory on first open, and all four entry points go through it; zero QML, asset or `Main.qml` edits. | `class LazyHostPanel` in `main.cpp`; `tests.test_classic_lazy_host_panels` — 5 source tests pass, the compiled class errors naming the missing artifact. |
| #1167 | `ce214502` | The landing audit: every claim of the PRs merged onto `18a13053` is decided against that tree, with the deciding command quoted. The title says nine; the document carries twelve sections. | `docs/evidence/landing-audit-20261206.md`, 352 lines, 12 `## #NNNN` sections; roll-up 52 held, 2 drifted, 3 false, 1 false-shape, 7 not re-run, 1 host-dependent skip. |
| #1154 | `c6136123` | Gates the status document on a top-level `schema` integer read before any row, with absent/older/newer as three named refusals; carries #1147's emitter so trunk stays green. | `tests.test_c100_status_schema_version` → Ran 4 tests, OK (probe built); `tests.test_c100_probe_consumption` → Ran 77 tests, OK. |
| **#1168** | `1187b995` | **Correction, see below.** Trap 3's numbers become #1159's, Trap 2 learns the pin tool landed, and `main.cpp`'s operstate sentence stops claiming the provider's fallback for `probeNetwork()`. | `git diff 1187b995^1 1187b995 -- docs/MERGE_LEDGER.md`; `main.cpp:4723-4734` now names `_network_from_operstate()` as the provider's reader. |
| #1110 | `dbae33e4` | One published settings target: `main.cpp` publishes `canopySettingsTarget` before `engine.load`, and the single Settings-tile connection hands that exact map to `SettingsDockLaunchBridge::activate` before opening; the QML handler is gone. | `tests.test_c100_settings_target_binding` 17 OK, `tests.test_c100_launcher_argv` 29 OK, `tests.test_c100_settings_launch_targets` 52 OK, `tests.test_c100_dock_intent_wiring` 36 OK; pins 48/48. |
| #1169 | `6b34b8d3` | Triage of the pre-session open PR queue against trunk `1187b995`: 4 contained, 5 superseded, 77 stale but unlanded, 0 landable. | `docs/evidence/old-pr-triage-20261206.md`, 346 lines; those four counts are its own table rows. |
| #1170 | `2793fc7f` | Adds `tools/qa/worktree_reclaim.py` (dry-run by default, one line per decision, refusal rules in order) and its guard. Its own registry counts: 852 of 1,443 registered worktrees removed, 598 left, 0 pruned. | `tests.test_worktree_reclaim` → Ran 30 tests, **12 pass, 2 fail, 16 error here at that pin** (see below); **green since #1176** — 33 tests, OK at `6a1a957f`; `docs/evidence/worktree-registry-20261206.md`. |

**One merge in this wave did not pass on this host at its pin, and it is not
hidden here.** `tests.test_worktree_reclaim` collects 30 tests. On this host 12 pass, 2 fail
and 16 error, all with `KeyError` on a fixture worktree path: `git worktree
list --porcelain` prints `C:/Users/...` while the test looks the decision up by
`str(Path(...))`, which is `C:\Users\...`. Confirmed with a scratch repository
— `git worktree list --porcelain` emits forward slashes here, so the two
spellings never meet. That is a Windows-spelling defect in the new guard, not a
measurement in doubt; CI remains the authority for the merge itself.

### Corrections in this wave

Two of the twenty-four correct earlier claims rather than adding a feature.
They are called out because a ledger that hides its corrections is not a ledger.

**#1166 (`1471b67e`) corrects #1150 (`61431a66`).** #1150's tool treated every
conflict block inside a pin table as a value block. When both branches appended
provenance comments above the *next* entry's key, the block had no key and no
digest, so the tool attributed it to the entry above, wrote a freshly computed
digest at that position — a bare string literal inside the dict — and failed
its own parse check with `does not parse after the rewrite`. It failed closed,
so the lander was blocked rather than corrupted. Since this merge a
comment-only block is merged in place and no digest is invented for it; a block
that does carry two values is still refused. The two tests added here are the
comment-only shape and the value-where-a-value-already-exists shape.

**#1168 (`1187b995`) corrects #1155 (`34590540`) and this file.** #1155 was
written from the morning's state, so its Trap 3 quoted 83,291 code lines /
9,307 methods at allowance 1.10 although #1159 had already re-baselined to
91,319 / 10,124 at 1.05 four merges earlier — a reader following the
documented revisit procedure would have recorded a baseline the test rejects.
#1168 replaced those numbers, added the tree measurement at `f5173a1a`
(93,145 / 10,234), corrected Trap 2's parenthetical that said the pin tool was
not on the trunk, and fixed `main.cpp`'s claim that `probeNetwork()` had an
operstate fallback: the fallback is `host_status_provider._network_from_operstate()`,
and `probeNetwork()` reads `/proc/net/route` alone.

### What this host could not measure

No Qt 6 toolchain here (`g++` present, `qmake6` absent), so no compiled Classic
binary exists. Each compiled-half module says so by name rather than passing
quietly: `tests.test_c100_classic_startup_timing` errors naming the missing
artifact (its contract makes an absent artifact a failure, not a skip),
`tests.test_classic_lazy_host_panels.CompiledLazyPanelTests` errors the same
way, and `tests.test_classic_host_self_test_rows` skips naming the absent
configured build directory. No Plasma guest and no VM were used, so the dock
re-click, the 459 → 224 ms pair and the eager/lazy millisecond pairs are the
pull requests' own measurements, marked as such above; #1167 counts them among
the claims it did not re-run for the same reason.

## Landed 2026-12-06, second wave — the 15 merges since `2793fc7f`

`git log --first-parent --oneline 2793fc7f..05686fef` prints the 15 merges
below, oldest first. Each "what the diff does" cell is read from
`git show --stat` and the diff itself, never from the pull request's own
summary. Each "measured here" cell is a command run on this host at
`05686fef`, in a worktree of its own holding that sha and nothing else. Where a
number belongs to the pull request and this host could not reproduce it — no Qt
6 toolchain and no Plasma guest live here — the cell says so instead of
borrowing the PR's authority.

| PR | Landed as | What the diff does | Evidence measured here |
|---|---|---|---|
| #1174 | `27e37277` | Removes the eight declared QML names the reference graph plus a `git grep` over QML and C++ could not reach, from five `prototype/classic/*.qml` files — `panelStatus` (NotificationCenter), `running`/`active`/`activation` (WindowActivationIndicators) among them — and adds `tests/test_c100_qml_dead_sweep.py`, which re-derives the graph over every `property`/`signal`/`function`/`id` in 14 files and fails on a name with no other occurrence and no dynamic access. | `tests.test_c100_qml_dead_sweep` → Ran 7 tests, OK; `git diff --numstat 27e37277^1 27e37277` → 9 files, +280/−27, of which the QML side is 5 files, +0/−22. |
| #1171 | `f9bb4085` | Documentation only: `docs/evidence/ci-gate-integrity-20261206.md` (417 lines) reviews 64 steps across the seven workflow files, finds 10 ways a gate can pass while proving nothing or fail while saying nothing, and judges 49 steps sound; `ci-gate-integrity.patch` (244 lines) is the proposal. Nothing under `.github/` changes — the report says so in its own first paragraph. | `git diff --name-only f9bb4085^1 f9bb4085` lists 2 paths, both under `docs/evidence/`; 2 files, +661/−0. |
| #1172 | `f1bc61d7` | Documentation: this file, one path — the 24-row wave table, its corrections section, and the fact table that then read `2793fc7f`. | 1 file, +105/−7; `git show f1bc61d7:docs/MERGE_LEDGER.md \| wc -l` → 260 (162 at its parent). |
| #1173 | `20c31dec` | Documentation: `docs/evidence/draft-pr-triage-20261206.md`, 482 lines — the 241 open **draft** PRs classified at `6b34b8d3` against a four-part supersession test (only added paths; all present at trunk; every class/def present; ≥90% of non-blank lines verbatim), then the 50 superseded ones closed after a read-back. Its merged head is `83f5a373cd3f` (second parent of the merge), not the `f808777b` its body names. | 1 file, +482/−0; its summary table: 0 contained / 50 superseded / 191 unique-but-stale = 241, and the wave-2 audit's spot checks of the closures (`state=closed, merged=false` via the API) held. |
| **#1175** | `606dcc54` | **Cannot change guest attribution — see below.** Adds `canopy_features/system/launch_allowlist.py`, which parses the `candidatesFor()` literal table out of `SystemAppLauncher.cpp` once at import, and rewrites five Python mirrors to derive from it (`terminal_intent.TERMINAL_DESKTOP_IDS`, `active_window_mapping.DEFAULT_OWNER_TILES`/`TRUSTED_TILES`, `click_intents`' label set, `x11_client_list.APP_CLASSES`/`APP_EXECUTABLES`). A failed parse raises instead of falling back to a literal; an ambiguous id is excluded so ambiguity fails closed; packaging names no id can imply stay explicit aliases. Every module it touches has **no production importer** outside `canopy_features` — `grep -rn "active_window_mapping\|x11_client_list" --include=*.py` returns only the modules and their tests. | At `6a1a957f`: 8 labels, 34 distinct ids (35 table entries — `org.gnome.Evolution.desktop` twice), 33 unambiguous pairs; `APP_EXECUTABLES` 36 tokens over 8 rows, `APP_CLASSES` 51 over 8. `tests.test_c100_launch_allowlist_mirror_parity` → Ran 25 tests, OK; 8 files, +730/−125, `prototype/` untouched. |
| **#1176** | `b182da01` | **Correction, see below.** Keys the reclaim suite on one path spelling (`os.path.normcase` plus forward slashes) so the dict that `git worktree list --porcelain` fills is the dict the decision is looked up in, adds three tests for the two spellings meeting, and gives `tools/qa/worktree_reclaim.py` a closing line that counts keeps by rule plus `reclaimable`. | `tests.test_worktree_reclaim` → Ran 33 tests, OK in 181 s on this Windows host, where #1170's merge collected 30 and reported 12 pass / 2 fail / 16 error; 4 files, +178/−28. |
| #1177 | `abb33f3d` | Adds `docs/evidence/classic-startup-postmerge-20261206.md` (374 lines) and the instruments that produced it beside it — `instrument_cost.py`, `paired_medians.py`, `panel_open_probe.py`, `panel_open_probe_snippet.cpp`, `apply_panel_probe.py`, `stage_table.py`, eight raw JSON captures. No product file is touched. Its panel prices hold; its two `frame.first` claims do not (see the wave-2 audit corrections below). | 15 files, +13,554/−0, with `prototype/` absent from the diff. Its numbers are its own and are not reproduced here: panel leg −105.0 ms, 8/8 in both cycle orders; Quick Controls first open 49.0 → 118.0 ms, Settings 8.0 → 67.5 ms — the wave-2 audit recomputed every one of those from `raw/probeQC2.json`/`probeST2.json` and they hold. |
| #1160 | `3755eb49` | Every user-visible dock refusal sentence is chosen from the cause that was actually checked: `SystemAppLauncher::Refusal { None, NotInstalled, Disabled, Unsupported }` travels into the new `DockRefusalText::{activation,launch}Refusal` (93 lines) and four QML files stop assembling sentences from a boolean or an intent name. Adds `prototype/classic/tests/DockRefusalTextTest.cpp` (259 lines) and `tests/test_refusal_truth_audit.py`. The **behaviour** is real and reproduces (audit: 22 module counts, `Files could not be launched` gone); the headline sentence about registered-but-never-run tests is **false** — see the wave-2 audit corrections below. | `tests.test_refusal_truth_audit` → Ran 21 tests, OK; `main.cpp:3037` and `:3051` are the only callers; 36 files, +2,111/−912. The compiled `DockRefusalTextTest` is not built here (no `qmake6`), so its 64-combination shim run is `NOT_RUN`, not passed. |
| **#1178** | `ada10e57` | **Correction, see below.** The published Settings target becomes a construction input of the panel document — `settingsTarget` joins `width`/`height`/`controller`/`overlayPriority` in the `LazyHostPanel` initial map (`main.cpp:7875`) — and `SettingsDockLaunchBridge` loses `m_target`, its open-time `setProperty` and the `indexOfProperty` guard; `setProperty("settingsTarget"` no longer appears in `prototype/`. Adds `--self-test-settings-entrypoint <dock\|keyboard\|qml>`, one route per fresh process. Its proof head is `bcfce979e3189fdbe36daa84ba59781a153d8b64`, the merge's second parent — not the `936f13bc` the body names. | `tests.test_c100_settings_target_binding` → Ran 18, OK; `tests.test_classic_settings_target_entrypoints` → `Ran 2 tests … OK (skipped=1)`: 2 source tests, the compiled class skipped for the absent build (its body claimed "4 passed, 2 compiled" — false); `tests.test_c100_dock_intent_wiring` → Ran 36, OK; 12 files, +980/−695. |
| **#1179** | `0f1827ca` | **Correction, see below.** `pr_claim_check` may now read a test-count claim only in a shape a body uses for a *run* — `N tests`, `N test cases`, `cases=N`, the number matched whole with its thousands separator and required to sit on one line — so a tree measurement such as `10,455 test methods` yields no claim instead of a manufactured `455 tests`. | `tests.test_c100_pr_claim_check` → Ran 58 tests, OK; its negative controls print `[]` for `` `collect_suite_cost` measures 10,455 test methods `` and for the same number wrapped across two lines; 2 files, +113/−15. |
| **#1181** | `88ef6674` | **Correction, see below.** `pin_merge_resolve` attempts every module in the conflict set on its own: one it owns is rewritten and proved as before, anything else is left byte-for-byte as git left it and named, and the run exits 3 with `PIN-RESOLVE RESULT: partial resolved=N remaining=M` instead of aborting a merge it could mostly finish. Its shipped `lander-partial-resolve.patch` carries **4** hunks (3 in `resolve_pin_conflict`, 1 in the caller) although its preamble says two, and the dry-run it claims against `landN4.sh` is not reproducible here — that file is not in this repository. | `tests.test_c100_pin_merge_resolve` → Ran 28 tests, OK (21 at #1166); `EXIT_PARTIAL=3` at `tools/qa/pin_merge_resolve.py:105-110`; 4 files, +489/−54. |
| #1182 | `0cea58ff` | Makes the two compiled `AppToken` tables the full derivation of `SystemAppLauncher.cpp`: 22 tokens added inside their own label's block at `main.cpp:2032` (`kExecutableTokens`, e.g. `elisa` → Music at `:2046`) and `:2055` (`kClassTokens`, e.g. `org.kde.elisa` → Music at `:2075`), and the compiled `--self-test-window-observer-fixture` folds a measured Elisa window (pid 8000, `/usr/bin/elisa`, `WM_CLASS` `elisa\0elisa\0`, id 12) and asserts Music by both pid and class. Adds `tests/test_c100_window_token_table_parity.py`, which derives the tokens from the C++ with its own parser and checks both directions. | `tests.test_c100_window_token_table_parity` → Ran 3, OK; `tests.test_c100_dock_intent_wiring` 36 OK; 5 files, +209/−22. The compiled fixture is not built here. |
| #1183 | `6a1a957f` | The Qt probe's compiler is the `g++` installed beside the `qmake` that answered (`_driver_beside`), `CANOPY_QT_GPP` still the override; adds `toolchain_env()` (the driver's own `bin` first on `PATH`, so a loader failure is no longer silence on both streams) and `build_failure_report()` (the argv, the compiler and every undefined symbol, with a mingw CRT-archive diagnosis when `-L` carries a foreign `libmingw32.a`). | 5 files, +279/−29. On this host `qmake6` is absent, so `qt_toolchain()` still returns None and the seven modules sharing it skip naming the missing toolchain; the budget moved +31 code lines (§ below). |
| **#1186** | `5b81429b` | **Correction, see below.** Re-derives the six pins #1174 reported and removes the four that are dead: `liveWindowCount`, `referenceStatus` and `activationForWindow` leave `WindowActivationIndicators.qml` (the compiled host reads only `indicatorsAvailable` and `sequence` off that adapter, `main.cpp:3799-3800`, and derives the rest from `WindowActivationState`), `preferenceSaveFailed` leaves `SettingsPanel.qml` with its emitter, and the pin lines that named them go with them. `preferenceChanged` stays (ADR-0007 records that decision) and `applicationSelected` stays — it is handled at `Main.qml:314`. Adds `docs/evidence/qml-ghost-pins-removal-20261206.md`. | `tests.test_c100_qml_dead_sweep` → Ran 7 tests, OK; `tests.test_c100_dock_intent_coverage` and `tests.test_c100_preferences_store` now record the deletion instead of the survivor; 10 files, +210/−41, of which QML is 2 files, +0/−22; pins 48/48 after the three pin-line edits. |
| #1187 | `05686fef` | The wave-2 landing audit: `docs/evidence/landing-audit-wave2-20261206.md`, 313 lines, 47 claims of the ten merges up to `88ef6674` decided against that tree with the command or the raw record beside each. Documentation only — no product file, no test, no pin. It is the source of the *Corrections from the wave-2 audit* section below, and its verdict tally is the number to check a claim against before repeating it. | 1 file, +313/−0; `git diff 2bcdad96 05686fef -- docs/evidence/landing-audit-wave2-20261206.md` empty, so the merged bytes are the audited bytes. Its own table's rows: 17 false, 4 drifted, 25 held, 1 NOT_RUN. |

Three merges of the first wave are worth re-reading here because their
follow-ups landed in this one: #1176 is the fix for the red test #1170 merged,
#1178 takes apart the dock-only write #1110 introduced, and #1186 decides the
six pins #1174 only reported. All three are in the corrections below.

### Corrections in this wave (the second wave's six)

Six of the fifteen correct an earlier claim instead of adding a feature (a seventh, #1175, is bolded for a different reason — it cannot change what the guest sees — and is handled in *What #1175 cannot do* below). The
first wave's rule holds: a ledger that hides its corrections is not a ledger.

**#1176 (`b182da01`) corrects #1170 (`2793fc7f`) and this file's note about it.**
The first wave recorded, rightly, that `tests.test_worktree_reclaim` was red on
the machine that wrote it: 30 collected, 12 pass / 2 fail / 16 error, every one
a `KeyError` on a fixture path, because `git worktree list --porcelain` prints
`C:/Users/...` while the test looked its decision up by `str(Path(...))`, which
renders `C:\Users\...`. What that note could not say is that the suite is now
green: #1176 folds both sides through `os.path.normcase` and forward slashes,
pins the two spellings to one key with three new tests, and the module runs 33
tests, OK, in 181 s here. The tool itself still needed only its summary line —
its `norm()` already normalised every path it compares — so "the tool was
already correct" stands, and the 852-removal / −829-registry reconciliation
recorded in *The Windows gate* below is unchanged.

**#1178 (`ada10e57`) corrects #1110 (`dbae33e4`).** #1110 published
`canopySettingsTarget` before `engine.load` and then had the dock bridge write
that map onto the panel at open time; the first wave's row for #1110 described
exactly that and it was true for the dock. It was not true for the keyboard:
`Ctrl+Alt+S` opened the same panel in a process that had never clicked the
tile, so the panel's one action ran plain `systemsettings` — the control-centre
home — where the dock path ran a module page. The page depended on entry-point
order within a process. #1110's claim is the thing that was wrong, not its
implementation: the target is now an initial property of the document, applied
once by the factory every opener goes through (`main.cpp:7875`, the
`initial` map beside `width`/`height`/`controller`/`overlayPriority`; `SettingsPanel.qml:31` declares the property), and the
bridge no longer holds one. `--self-test-settings-entrypoint` proves each of
the three routes in a fresh process, and RED is the same binary with that one
line removed.

**#1179 (`0f1827ca`) corrects a defect in the gate that reads these bodies.**
`tools/qa/pr_claim_check.py` extracted `N tests` wherever it saw a number
beside the word, so a body measuring the tree — `collect_suite_cost measures
10,455 test methods` — produced a claim of `455` (the last three digits, the
thousands separator splitting the number) and the gate reported
`CONTRADICTED` against a body that had claimed nothing. A gate that manufactures
claims teaches reviewers to ignore it. The parser now requires the shape, takes
the number whole, refuses to join a number at a line end to a noun at the start
of the next line, and keeps `UNVERIFIABLE` for real claims GitHub cannot resolve
rather than for numbers it invented.

**#1181 (`88ef6674`) corrects #1150/#1166's scope.** #1166 fixed the *value*
half of the pin resolver's all-or-nothing promise: a comment-only conflict block
merges in place, and a rewritten table must parse or nothing is written. This is
the same defect one level up — scope. One non-pin file in the conflict set
(`tests/test_c100_dock_intent_wiring.py`) aborted a whole merge whose pin
modules were resolvable, the lander skipped the PR and a human did by hand what
the tool could have done. Since this merge each module is attempted on its own
and the rest is named, so the honest outcome is "these two files need a human",
not "the tool broke".

**#1186 (`5b81429b`) corrects #1174's report.** #1174's sweep (`27e37277`) said it
had "reported six pins that described things nothing reaches". Two of the six
reach things: `preferenceChanged` is kept by an explicit ADR-0007 decision, and
`applicationSelected` is handled at `Main.qml:314` — which a `Connections {`-only
search cannot see, and the report's search was that. #1186 re-derived all six
against four sources (QML graph, C++ string reads, evaluated QML, pin tables),
removed the four that are dead, and deleted the pins that named them. The
lesson is the sweep's own rule applied to itself: a report is a starting list,
not a verdict, and a pin removed because a report called it a ghost is how a
ghost becomes a fact.

### The code budget at `05686fef`: 16 lines of room

`collect_suite_cost()` at `05686fef` reads **95,868 code lines and 10,524 test
methods over 596 modules**, against ceilings of **95,884 / 10,630** — that is
**16 lines and 106 methods of slack**. Sixteen lines is not headroom; it is the
margin between the tree and a gate that refuses the next test-adding PR of any
size worth having. Nothing in this wave is free: #1183 moved the line
count by +31 and #1186 by another +4, and a single 17-line test method is enough
to fail it.

**The ~125-line figure in the hand-off does not exist at any merge in this
wave.** Measured with the same call: `88ef6674` reads 95,745 / 10,518 over 595
modules, `0cea58ff` reads 95,833 / 10,521 over 596, `6a1a957f` reads 95,864 /
10,524, `5b81429b` reads 95,868 / 10,524, and `05686fef` reads the same (it adds
a document, not a test). 95,759 is reproducible only as a
tree that carried #1182's edits to three existing test modules (+14 code
lines) without #1182's new 88-line parity module — a rebase candidate, not a merged sha. The difference
between 125 and 16 lines of slack is the difference between "watch it" and "the
next PR needs an owner decision", so it is stated here as measured.

**The two owner-gated PRs each move it if merged.** Both are open at this
reading (`gh pr view <n> --json state,mergeCommit` → `OPEN`, `null`):

- **#1180** (accessible names) adds **14 code lines and 1 test method** across
  its nine test modules, measured as `module_cost(head) − module_cost(0f1827ca)`
  over exactly the files it touches. Merged against this tip it would leave
  **2 lines** of slack — the margin, with nothing behind it.
- **#1184** (focus ring) adds **0 code lines and 0 methods**: its test edits
  move a git-blob pin, a comment and an assertion's text, and the AST is
  unchanged. It costs the budget nothing and is still owner-gated.

Neither is in the 296. A ledger that counted them would be wrong by two, and one
that ignored their cost would be wrong about the next refusal.

**Every budget count quoted by a pull request in this wave is low, and the
wave-2 audit measured by how much.** The audit ran `collect_suite_cost` over a
`git archive <sha> tests` export of each commit: #1176 said 95,114 / 10,455 at
its head and the tree is 95,302 / 10,480; #1178 said 95,102 / 10,450, the tree is
95,642 / 10,506; #1179 said 95,298 / 10,482, the tree is 95,671 / 10,511; #1181
said 95,710 / 10,512, the tree is 95,745 / 10,518. Low by **33 to 540 lines and
1 to 56 methods**, every one in the same direction — and `0 violations` survived
every one of them, because a claim 540 lines under the tree is still 200 under
the ceiling. That is the failure mode this trap exists for: the number is a
measurement of a tree, and a tree quoted loosely is not a measurement.

The audit's table, which this ledger's own numbers agree with where they overlap
(`2793fc7f` and `88ef6674` were re-measured independently here):

| commit | role | modules | code lines | test methods |
|---|---|---:|---:|---:|
| `2793fc7f` | #1172's pin, and the first wave's tip | 591 | 95,026 | 10,445 |
| `27e37277` | #1176 base | 592 | 95,081 | 10,452 |
| `222554cf` | #1176 head | 593 | 95,302 | 10,480 |
| `3755eb49` | #1178 base | 594 | 95,566 | 10,501 |
| `bcfce979` | #1178 head | 595 | 95,642 | 10,506 |
| `ada10e57` | #1179 base | 595 | 95,642 | 10,506 |
| `ab775f2d` | #1179 head | 595 | 95,671 | 10,511 |
| `0f1827ca` | #1181 base | 595 | 95,671 | 10,511 |
| `e09b3482` | #1181 head (the tree of `88ef6674`) | 595 | 95,745 | 10,518 |
| `0cea58ff` | #1182 | 596 | 95,833 | 10,521 |
| `6a1a957f` | #1183 | 596 | 95,864 | 10,524 |
| `5b81429b` | #1186 | 596 | 95,868 | 10,524 |
| `05686fef` | #1187, and this ledger's tip (doc-only: no test file changed) | 596 | **95,868** | **10,524** |

The last row is the only one that matters for "can the next PR land": 16 lines.
Measure with the same call at the sha you name, and quote the sha beside it.

### The guest verdicts that moved

This host has no Plasma guest and this unit was granted no VM, so nothing in
this subsection was run here. It is the guest's own measurement, reported by the
units that re-clicked the guest after #1182 and #1178 merged, and it is recorded
because it is exactly what the wave changed and what is easiest to lose:

- **The dock round reports `tiles=8 pass=7 refused=1 fail=0`.** Eight tiles
  clicked, seven answered, one refused, nothing failed. (This tip's harness
  spells the same line `VERDICT: REFUSED tiles=8 pass=7 harness=0 product=0
  refused=1` — `harness=0 product=0` is what the `fail=0` in that summary
  counts.) The clicks are now aimed at **coordinates derived from the AT-SPI
  rectangles** rather than the hard-coded dock x centres the script carries in
  `tools/qa/guest_click_round.sh`, which is what `docs/ACCEPTANCE_RUNBOOK.md`
  item 52 requires: a coordinate measured in one frame is not evidence for the
  next.
- **`Ctrl+Alt+S` reaches `systemsettings kcm_networkmanagement`.** A fresh guest
  process, no dock click before it, opens the module page the host resolved —
  not the control-centre home — which is the runtime half of #1178. The same
  process's dock path reaches the same page, which is the point: one published
  target, every entry point.

The first wave's guest line was `VERDICT: REFUSED tiles=8 pass=7` with the
refused tile being the Elisa window. The counts are the same shape; what changed
is which tile is refused, and #1182 is the reason the Elisa row moved at all.

### What #1175 cannot do — the shell never calls Python

**Measured on the guest, not inferred: the activation lines are byte-identical
with and without #1175.** #1175 derives every Python-side mirror from the
compiled table; it cannot change guest attribution, and the tree says why at
`prototype/classic/main.cpp:1137` — ``C++ cannot execute it (the tree has no
Python runtime in the shell)``. The shell attributes a window with its own
tables, `kExecutableTokens` at `main.cpp:2032` and `kClassTokens` at
`main.cpp:2055` (`:2052` in the audit's tree, before #1182 inserted three lines
above it), and #1175 did not touch either.

The wave-2 audit's replacement sentence is the accurate one, and this ledger
adopts it rather than paraphrasing:

> The Python attribution mirror did not know 9 ids. It has no production
> consumer: the shell does not execute Python (`main.cpp:1137`) and attributes
> focus with its own tables (`main.cpp:2032`, `:2052`), which this PR did not
> touch and which still contain no `elisa`/`gwenview` entry. Whatever produced
> the guest's `refused:no_window` was not this module, and this change cannot
> alter it; it aligns five offline mirrors with the compiled table for their
> Python-side and test consumers.

and for the "source of truth" claim:

> The five Python mirrors are now derived instead of restated, so their drift
> from the compiled table is structurally impossible. The compiled mirror in
> `main.cpp` is **not** covered by that test and is already behind the
> derivation it claims to mirror (`main.cpp:2029`: 28 executable tokens vs the
> module's 36; class table 29 vs 49) — it is the one that runs on the guest and
> it is untouched.

So the honest reading of the wave is two merges, one runtime each:

- #1175 aligns five Python mirrors (dock intent, X11 client list, terminal ids,
  owner tiles) with the compiled table, in both directions, for their Python
  and test consumers. That is testable, and
  `tests.test_c100_launch_allowlist_mirror_parity` tests it: 25 cases, OK.
- #1182 makes the compiled tables the full derivation of the same source — the
  only place the guest reads. Its parity test is what would have caught the
  Elisa refusal: `tests.test_c100_window_token_table_parity` derives each id's
  class and executable tokens from `SystemAppLauncher.cpp` with its own parser
  and requires them present in `main.cpp`, in its own label's block.

Attributing the guest's changed verdict to #1175 would be wrong by one merge and
one runtime. A reader who took #1175 for the Elisa fix would believe a symptom
was cured while the table that produces it still had no `elisa` in it.

### What this host could not measure

`qmake6` is absent (the `g++` present is the WinGet mingw-w64 driver), so no
compiled Classic binary exists and every compiled assertion in this wave is
unbuilt here: #1160's `DockRefusalTextTest.cpp`, #1178's
`--self-test-settings-entrypoint`, #1182's window-observer fixture, #1177's
probe builds. The Python sides say so by name rather than passing quietly — the
single skip in this wave's runs is
`tests.test_classic_settings_target_entrypoints`, naming the absent configured
build. Aggregate of the eight modules this ledger's rows rest on, at
`05686fef`: **Ran 162 tests, OK (skipped=1)**, plus
`tests.test_worktree_reclaim` separately at 33, OK. Pins: `tools/qa/pin_audit.py
check` exits 0 with `6 pin kind(s), 48 pin(s)` — 48/48, unchanged, as a
doc-only change must leave them.

## Landed 2026-12-07 — the merges after `05686fef`, and the entry that never arrived

`git log --first-parent --oneline 05686fef..539711ea` prints **19** merges.
This file records none of them. The entry that would have started the wave was
written and pushed but **not merged**: #1189's merged head is
`cc69f36ab39edf9fbd77ee86943b6430693337ce`, the branch
`docs/merge-ledger-tip-20261206` is five commits further at
`890c20e8` ("record #1191 as the sixteenth merge"), and `890c20e8` is not an
ancestor of this trunk. The merged bytes are the 57,560-byte version ending at
#1187; the 58,921-byte version with #1191 and the corrections beside it never
reached the trunk.

The nine rows below are the merges at and after `4778368f` plus #1193, decided
against the merge commits by `docs/evidence/merges-verification-20261207.md`.
Each "claim as written" is the PR body's sentence (or, for #1203, the sentence
of the review it adds), not this file's summary. The nine rows are **5 VERIFIED
and 4 CONTRADICTED**; the three **UNVERIFIABLE** entries follow the table. The
other ten merges of the nineteen
(`#1185`, `#1188`, `#1189`, `#1190`, `#1194`, `#1196`, `#1199`–`#1202`) remain
unrecorded here.

| PR | Landed as | Claim as written | Measured at the merge | Verdict |
|---|---|---|---|---|
| #1203 | `4778368f` | One document, "no product code, no workflow, no pin, no gate touched"; reviews eight open PRs and prints #1193 at 95,706 / 178 slack, #1192 at 95,730 / 10,527, #1198 at 95,993 (over by 109) | 1 file, +447/−0; every quoted number reproduces at the sha it names (`45f17c87`, `db9c9c98`, `c5c8e469`) | VERIFIED |
| #1206 | `8d44a973` | 58 claims over 30 PRs: 21 MATCH / 12 CONTRADICTED / 25 UNVERIFIABLE; 9 fabricated in 6 PRs; 6 true claims refuted; 10 missed; gate mode 16 PASS / 14 SKIP / 0 FAIL | 1 file, +394/−0; the 30-row table sums to 21/12/25 = 58; fabricated rows = 6 PRs / 9 claims; refuted-true = 6; missed = 10 | VERIFIED |
| #1195 | `06b0880a` | "3 registered / 2 executed / 1 orphan"; "5 compiled test binaries / 4 executed / 1 orphan"; `add_test` at `:67,75,95,96,115` | Five `add_test` calls (`81, 102, 121, 188, 204`); four configured by default; **4 registered / 3 executed / 1 orphan** before its wiring, 4/4/0 after — its own *Resolution* section says 4/3/1 | CONTRADICTED (3/2/1 vs 4/3/1) |
| #1197 | `5d2ffeba` | `cargo test --locked` 5 passed; `tests.test_c100_rust_launch_optin` 3/3; five files | `cargo test --locked` → 5 passed, 0 failed; opt-in 3/3 OK; 5 files, +448/−26 | VERIFIED |
| #1192 | `0b1b0fc5` | "Suite budget at this head … 95,730 / 95,884 code lines, 10,527 / 10,630 methods, 597 modules; 103 methods and 154 lines of slack"; no QML or `Main.qml` byte changed | 95,730 / 10,527 at head `db9c9c98`; **95,802 / 10,544 at the merge** — 82 lines / 86 methods of slack. `main.cpp` +238, no QML | CONTRADICTED (95,730 vs 95,802; 10,527 vs 10,544) |
| #1216 | `a165fa83` | Trunk `5d2ffeba` 95,769 / 10,544 (115 room); head `7baf991b` 95,609 / 10,544 (−160, 275 room); methods unchanged; support modules +77/+38/+23 | 95,769 and 95,609 / 10,544 both exact; the merged tree is **95,642 / 10,544** (242 room) because #1192's +33 landed in between; support modules exact | VERIFIED |
| #1211 | `12d7bfc9` | 62 modules attempted, 55 measured, 7 estimated; `module_timings.json` 537 → 592; gate total 2374 s → 3951 s | Entries 537 → 592; `estimated_timings` 62 → 7 unmeasured, **2373.7 s → 3950.9 s** | VERIFIED |
| #1214 | `539711ea` | "54 step-level checks across the seven workflows" (10 + 44); pins 48/48; `.github/` read only | 10 foundation rows ✓; the seven workflow headings enumerate 3+7+25+2+4+2 = **43**, so **53** total; pins 48/48 ✓; 1 file, +323/−0, nothing under `.github/` | CONTRADICTED (54 vs 53) |
| #1193 | `45f17c87` | "Suite cost: **95,873 / 95,884** code lines, **10,526 / 10,630** methods … Slack is 11 lines" | **95,706 / 10,529**, 597 modules, slack **178** | CONTRADICTED (95,873 vs 95,706; 10,526 vs 10,529; 11 vs 178) |

Three entries cannot be decided as merges because **they are not merges**:
#1198 (`1da491c7`), #1205 (`5f7f4f59`) and #1220 (`1149a564`) are OPEN at
2026-12-07T04:18Z and none of their heads is an ancestor of `539711ea`. Their
claims are true at the heads they name — #1198's 95,877 / 10,548 / 600 is the
*fixed* number after the old head `c5c8e469` read 95,993 (over by 109); #1220's
95,783 / 10,545 is exact at `7768f863` and 95,656 at its later head — and each
is **UNVERIFIABLE** as a merge. A ledger that calls them merged would invent
one.

### The three `main.cpp` byte pins: no test failed because of a pin

#1192, #1205 and #1220 each moved `MAIN_CPP_SHA256` (and, for #1192 and #1220,
`MERGED_SHA256`). None of the three produced a failure for any reason other than
the digest:

* **#1192.** Nothing was refreshed in the merge — `git diff 0b1b0fc5^2
  0b1b0fc5` is empty and the merge tree is the PR head `bcfd9051`. The refresh
  is two branch commits, `9a79006e` and `a4b66250`. At `0f5b465d`, before the
  second, `tests.test_c100_dock_intent_wiring` collects 36 and fails exactly
  `test_main_cpp_bytes_are_the_base_bytes` (`c390ed87… != 33863ca3…`); after it,
  36/36 OK.
* **#1205.** `fb5997e6` is an integration merge *inside the branch*, not a merge
  to the trunk. It leaves the pin at `33863ca3…` against `main.cpp`
  `289f78c3…`; `5f7f4f59` rewrites the literal. The PR is open.
* **#1220.** `1149a564` rewrites both digests to `d632cf77…` after `dda28a3a`'s
  integration merge. The PR is open.

The pin asserts `sha256(main.cpp) == <literal>`, and the literal is recomputed
from the same bytes that failed the assertion, so the refresh proves the file
changed, never that the change is right: **the pin merely needed a new value.**
Worse, `tests/test_c100_pin_audit_live.py:132` rosters `MAIN_CPP_SHA256` as a
`GAP` that `pin_audit.py` "does not recompute", so the 48/48 the ledger quotes
elsewhere is a count of consistent literals, not an independent check of this
pin.

### The budget at `539711ea`

`collect_suite_cost` reads **95,642 code lines / 10,544 test methods / 597
modules** against 95,884 / 10,630 — **242 lines and 86 methods of slack**. The
last recorded point, `05686fef`, reads 95,868 / 10,524 / 596, so the unrecorded
merges moved the tree −226 lines and +20 methods net: #1216 took out 127 lines
at its merge (160 at its head) and #1192 put 33 back; #1200's own effect was not
measured here. The constants are still the
`#1159` baseline; nothing in this wave raises the allowance.

### What this wave could not measure

No Qt 6 (`qmake6` absent), so #1192's 9/9 lazy-panel run, #1195's 10-case
file-manager binary and every Qt smoke assertion are `NOT_RUN`, not passed. No
guest and no VM, so every frame-time and guest number is the PR's own. Rust was
runnable here (`cargo test --locked`, 5/5), which is why #1197 is verified
rather than borrowed.

## Landed 2026-12-07, second wave — the eleven merges to `ba485f1a`

`git log --first-parent --oneline 539711ea..ba485f1a` prints **14** merges. The
eleven below are the eleven this file was asked to record; the other three of
that interval (`#1210`, `#1219`, `#1221`) still have no row, and neither do the
ten the previous section names, so **thirteen first-parent merges on this trunk
remain unrecorded**.

Every "evidence measured here" cell is output produced on 2026-12-07 in a
worktree holding `ba485f1aaae0045261b6994766ff26a526680f49` and nothing else.
Suite cost is that tree's own `collect_suite_cost`, imported from the budget
module at the sha being measured, over `git archive <sha> tests`; its control is
this file's own last point, `05686fef`, which reads **95,868 / 10,524 / 596** and
matches the 16-lines-of-room entry above. The pin audit, the state triage, the
matrix audit and every `unittest` run went one at a time through
`bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400`.

| PR | Landed as | What the diff does | Evidence measured here | Verdict |
|---|---|---|---|---|
| #1233 | `27cc9813` | Documentation, and it is the predecessor of this section: folds the 2026-12-07 verification into `docs/MERGE_LEDGER.md` (+86, the nine-row table at and after `#1203` plus the pin and budget notes above) and adds `docs/evidence/merges-verification-20261207.md` (+198). No product file, test, pin or workflow. | `git log --first-parent --oneline 05686fef..539711ea \| wc -l` → **19**; `git merge-base --is-ancestor 890c20e8 539711ea` → false, so the "entry that never arrived" is an absence and not a merge; its two contradicted numbers reproduce at the shas it names — `collect_suite_cost` at `45f17c87` → **95,706 / 10,529** and at `0b1b0fc5` → **95,802 / 10,544**, and its verified `#1216` at `a165fa83` → **95,642 / 10,544**. 2 files, +284/−0. | VERIFIED |
| #1215 | `b29ae132` | Documentation: `docs/evidence/acceptance-runbook-dry-run-20261206.md` executes `docs/ACCEPTANCE_RUNBOOK.md` literally at `8d44a973` — 68 step rows, 17 run against real tool output including deliberate breaks in scratch copies, 13 guest rows marked not-run, 11 rows whose assertion is false and 8 partly true, 3 gates that pass with their subject broken, 15 ranked rewrites. The runbook itself is not edited. | The doc's table has **68** step rows (`^\|\s*\d+[a-z]?\s*\|` over the file → 68); the runbook it read is **849 lines**, blob `82ed8291`, at `8d44a973` (`git show 8d44a973:docs/ACCEPTANCE_RUNBOOK.md \| wc -l` → 849; `git rev-parse …` → `82ed8291010d…`); its step-35g finding — `launch_window=pending` documented, no longer produced — is the exact paragraph `#1238` rewrites later in this same wave. 1 file, +244/−0. | VERIFIED |
| #1239 | `211e4166` | Seven `tests/` modules lose 171 counted lines to shared helpers (`power_row`/`assert_power_row`, `_Fixture.clean`, `launched`/`switched`, `assert_scalars`, `assert_clean`, `reject_field`, `assert_mutation_refused`) with no test, subTest or threshold removed, and no product, pin or workflow file touched. | At the merge and at its own head `2022dc87`: **95,705 / 10,573 / 599** against **95,876 / 10,573 / 599** at its base `b29ae132` — **−171 lines, 0 methods, 0 modules**, which is the claim to the line and the method count to zero. 7 files, +278/−373. | VERIFIED |
| #1237 | `e7adb2a2` | Adds `tools/qa/claim_refresh.py` (438 lines), which rewrites only the tested-commit span of a body whose claim is stale-but-honest, exposes the cue vocabulary with each value's span from `pr_claim_check.py`, calls the refresh from `merge_train.py` after any sync that moved the head, and pins the three outcomes — rewritten, `UNREACHABLE` with no edit, `AMBIGUOUS` refused before the merge — in a new 209-line module. | `python -m unittest tests.test_c100_claim_refresh` → **Ran 12 tests, OK**; `grep -n claim_refresh tools/qa/merge_train.py` → the import at `:1764` and `RefreshError` → `CLAIM_REFRESH_FAILED` at `:1136`; the merge costs **+137 lines / +12 methods** (95,705 → 95,842). The body's "foundation is expected to be RED by 129 code lines" **did not happen**: `#1239`'s reclaim landed first, so the merged tree has 42 lines of room. 4 files, +817/−12. | VERIFIED |
| #1241 | `58f3786a` | Six `tests/` modules (`land_step`, `preferences_store`, `probe_consumption`, `runbook_flags`, `shellpack_installer`, `lacos_immutable_install_executor`) lose 121 counted lines to shared helpers; no test, subTest or threshold removed. | **95,842 → 95,721** at the merge and at its own head `0e109331` — **−121 lines, 10,585 methods unchanged**. Its body carries no number at all (eleven lines, mostly a merge subject), so the figure in this row's title is the diff's and not the author's. 6 files, +211/−356. | VERIFIED (nothing in the body to contradict) |
| #1240 | `a845d402` | Five `tests/` modules lose 109 counted lines; `test_shell_host.py` and `test_c100_qml_structure.py` appear in the merge only as rebase resolution onto the helpers `#1239` had already landed, which is why the branch's own per-file "before" table no longer describes the tree it merged into. | **95,721 → 95,612** at the merge, and the same at its own head `d6ecad5a` — **−109 lines, 10,585 methods unchanged**. The body's absolute "95,842 → 95,733" was measured on `e7adb2a2` before `#1241`'s 121 landed, so the *delta* is the number that reproduces and the merged tree reads 95,612. 5 files, +145/−230. | VERIFIED (delta); the absolute is 121 lines stale |
| **#1238** | `5e246524` | `prototype/classic/main.cpp` keeps the 2000 ms click bound (`kLaunchWindowObservationMs`) and adds a 60 000 ms resolve bound (`kLaunchWindowResolveMs = 60000`) that the observer's existing 2 s tick resolves, so a cold launch reports `launch_window=found window=<id> raise=<a\|f> latency_ms=<n>` inside the click bound, `launch_window=late … latency_ms=<n>` afterwards, or `launch_window=not_found waited_ms=<n>` only when the whole bound expires; `launch_window=pending` leaves the producer and the runbook paragraph `#1215` flagged is rewritten. | `grep -n kLaunchWindowResolveMs\|kLaunchWindowObservationMs prototype/classic/main.cpp` → `:709` `2000`, `:720` `60000`, `:738` the `>=` comparison; `grep -n pending prototype/classic/main.cpp` → no `launch_window=pending` (only an `m_queue.size()` helper and a comment); `tests.test_c100_window_observer tests.test_c100_dock_intent_wiring` → **92 tests, OK**. The token does survive in the round harness (`tools/qa/guest_click_round.sh:742`) beside the new `late` branch, so "gone" is true of the product and not of the parser. **Budget claim CONTRADICTED:** it states 95,849 / 35 lines of room "at the merged head"; the tree reads **95,619 / 10,587**, 265 lines of room. 9 files, +386/−100. | VERIFIED (product); CONTRADICTED (budget 95,849 vs 95,619) |
| **#1234** | `3e28d391` | Commits the state-triage classifier (`tools/qa/state_triage.py`, 515 lines) with an explicit `reads` declaration per rule and `text_target()` resolving `panel`/`menu`/`focus`, so a state whose focused text target is not a text field is reported `OVER` instead of `FAC`; adds a 203-line module pinning the census and the 13 states that moved. | `python tools/qa/state_triage.py` → `523 missing states` / **`OVER 497  GAP 21  FAC 5`**, `NO-TEXT-TARGET 17`, `IME 5`, `source check: the text targets match prototype/classic`; the per-panel FAC row is closed 2 / notifications 0 / quick-controls 0 / settings 0 / launcher 3, as written; `tests.test_c100_state_triage` → **15 tests, OK**. **Budget claim CONTRADICTED:** "10,600 / 95,843" against **10,602 / 95,741** measured; the delta it also states, +15 methods / +122 lines, is exact. 3 files, +782/−33. | VERIFIED (triage); CONTRADICTED (budget absolute 95,843 vs 95,741) |
| **#1226** | `22b812ab` | The whole-file `main.cpp` pin stops being a rostered `GAP` and becomes a keyed table `pin_audit.py` discovers and recomputes; `MAIN_CPP_GIT_BLOB` — a name that matched neither discovery regex, so the audit never saw it at all — becomes `MAIN_CPP_GIT_BLOB_SHA1` and is discovered, which is why the roster grows 48 → 50. | `python tools/qa/pin_audit.py check` → `6 pin kind(s), 50 pin(s)` / **`50 pin(s): 50 match, 0 stale, 0 source-missing`** / `Inventory: 74 pin(s) - 50 recomputed by this audit, 24 not recomputed`, with `[7/8] MAIN_CPP_SHA256` and `[8/8] MAIN_CPP_GIT_BLOB_SHA1` both `MATCH prototype/classic/main.cpp` and no `MAIN_CPP_SHA256` left in the gap roster. **Budget claim CONTRADICTED:** "95,629 / 10,586" against **10,603 / 95,758**; its delta (+17 lines / +1 method over `a845d402`) is exact. 7 files, +213/−77. | VERIFIED (pin audit); CONTRADICTED (budget absolute 95,629 vs 95,758) |
| **#1223** | `b67dce97` | `tools/check_screenshot.py` inflates the IDAT, unfilters the scanlines and reports `distinct_colors` (5-bit tones), `non_background_percent` and an optional `region`, refusing a frame under 3 tones / 1 % / 2 % and refusing a palette PNG rather than counting its indices; the five `--region` workflow arguments ship as an unapplied owner-gated patch. | `python tools/check_screenshot.py docs/runtime_evidence_20261129/agent121_guest_evidence/evidence/screenshot_1920x1080.png 1920 1080` → `PASS … (distinct=243 non-background=70.364%)`, both figures exactly as written; a 32×32 flat black PNG generated with `zlib` → **`FAIL: Frame shows nothing: 1 distinct colours (minimum 3)`**, rc 1, and a 96-tone PNG → PASS; `tests.test_check_screenshot_content` → **16 tests, OK**. **Budget claim CONTRADICTED:** "10,601 / 95,738 … 146 lines of headroom" against **10,619 / 95,884** — **zero** lines of room at the merge; the +126 / +16 delta it states is exact, and the 146 lines it promised are spent by the merges in between. 7 files, +750/−109. | VERIFIED (gate); CONTRADICTED (budget: no slack left) |
| #1055 | `ba485f1a` | Replaces `docs/QUALITY.md` with a 37-row gate inventory re-derived at `b67dce97`: each row says what edit the gate stops, where it lives, what evidence it reads and how the row itself was checked; the four gates nothing runs over the repository are labelled `unverified` in the row instead of being listed as protection. | Counting the three inventory tables → **37 rows, 26 `tree` / 3 `tree+run` / 4 `wiring` / 4 `unverified`**, the mix the body claims; `len(collect_suite_cost(...).modules)` → **602** `tests/test_*.py` modules; `pin_audit.py check` → `6 pin kind(s), 50 pin(s)`; `python tools/qa/state_matrix_verify.py --claims tools/qa/state_claims.json` → `docs: agree with the tool`, rc 0, for `1280 / 524 / 756 / 1 / 523`; `CHECKS` in `tools/doctor.py` holds **14** callables. 1 file, +347/−196. | VERIFIED |

All eleven headline claims hold, so this wave records **eleven VERIFIED rows and
no contradicted headline**; four rows are marked CONTRADICTED on a secondary
number — the suite-cost absolute each pull request quoted — and the verdict cell
says which half failed rather than condemning the whole row.

### The budget ends this wave at exactly zero

`collect_suite_cost`, that sha's own module, `tests/` only. Ceiling
`95,884 / 10,630` from `BASELINE_CODE_LINES` 91,319 × 1.05 and
`BASELINE_TEST_METHODS` 10,124 × 1.05, untouched by all eleven:

| Sha | What landed | Code lines | Methods | Modules | Room |
|---|---|---:|---:|---:|---:|
| `05686fef` | control (this file's last point) | 95,868 | 10,524 | 596 | 16 |
| `539711ea` | the previous section's tip | 95,642 | 10,544 | 597 | 242 |
| `27cc9813` | `#1233` | 95,876 | 10,573 | 599 | 8 |
| `b29ae132` | `#1215` | 95,876 | 10,573 | 599 | 8 |
| `211e4166` | `#1239` | 95,705 | 10,573 | 599 | 179 |
| `e7adb2a2` | `#1237` | 95,842 | 10,585 | 600 | 42 |
| `58f3786a` | `#1241` | 95,721 | 10,585 | 600 | 163 |
| `a845d402` | `#1240` | 95,612 | 10,585 | 600 | 272 |
| `5e246524` | `#1238` | 95,619 | 10,587 | 600 | 265 |
| `3e28d391` | `#1234` | 95,741 | 10,602 | 601 | 143 |
| `22b812ab` | `#1226` | 95,758 | 10,603 | 601 | 126 |
| `b67dce97` | `#1223` | 95,884 | 10,619 | 602 | **0** |
| `ba485f1a` | `#1055` | 95,884 | 10,619 | 602 | **0** |
| `2fe73e9a` | `#1242`, after this wave | 95,759 | 10,619 | 602 | 125 |

Two readings of that table matter more than any single row.

**The jump before the wave is not the wave.** `539711ea` → `27cc9813` is +234
lines / +29 methods / +2 modules, and none of it is `#1233`, which is
documentation: it is `#1210`, `#1219` and `#1221`, the three merges of this
interval that still have no row. A ledger written from the interval rather than
from the merges would attribute 234 lines to a docs change.

**The eight lines of room this interval started with are gone, and the arithmetic
is exact.** After the reclaims the tree stood at `95,612 / 10,585`; the four
test-adding merges cost +7/+2, +122/+15, +17/+1 and +126/+16, and
95,612 + 7 + 122 + 17 + 126 = **95,884** with 10,585 + 2 + 15 + 1 + 16 = **10,619**.
The suite is therefore *at* its ceiling, not over it: `budget_violations()` is
`[]`, `foundation` passes, and the next test-adding pull request has to reclaim
lines rather than raise an allowance. This is the first point in this file where
the room is zero, and it arrived from four test-adding merges landed inside
ninety minutes, each of which measured its own delta correctly and none of which
looked at what the other three had left. The next merge released it again:
`#1242`, after this wave, reclaims 125 lines in four modules and the trunk reads
`95,759 / 10,619 / 602` — the zero is a dated measurement, which is Trap 3's
point, and it lasted one merge.

### Four bodies that forecast from a trunk that had already moved

Each of the four quoted an absolute suite cost measured on the trunk as it stood
when its branch was cut, plus its own delta; every delta reproduces and no
absolute does.

| PR | Absolute in the body | Measured at its merge | Delta the body claims | Delta measured |
|---|---|---|---|---|
| `#1238` `5e246524` | 95,849, "35 lines of headroom", 10,587 methods | **95,619**, 265 room, 10,587 | — (none stated) | +7 lines / +2 methods over `a845d402`; its 95,849 is `e7adb2a2` + 7, before the two reclaims landed |
| `#1234` `3e28d391` | 10,600 / 95,843, 41 lines | **10,602 / 95,741**, 143 lines | +15 methods / +122 lines | +15 / +122, exact |
| `#1226` `22b812ab` | 95,629 / 10,586, 255 lines | **95,758 / 10,603**, 126 lines | +17 lines / +1 method | +17 / +1, exact |
| `#1223` `b67dce97` | 10,601 / 95,738, 146 lines | **10,619 / 95,884**, 0 lines | +16 methods / +126 lines | +16 / +126, exact |

The size of each error is the merges that landed between the measurement and the
merge: 230 lines for `#1238` (both reclaims), 102 for `#1234`, 129 for `#1226`,
146 for `#1223`. A pull request that states a delta is making a claim a later
reader can still check; one that states only an absolute is making a claim that
expires. `#1238` states only an absolute, and it is the one that is 230 lines
wrong — the failure mode is the sentence's shape, not the author's arithmetic.

### What this wave could not measure

No Qt 6 on this host — `which qmake6` returns nothing — so `#1238`'s compiled
`--self-test-launch-window-fixture`, its boundary-flip proof and every compiled
assertion in the wave are **NOT_RUN**, not passed. No guest and no VM: the
6.9–55.9 s cold-start range, the guest click round and `#1223`'s band-flattened
1080p capture are the pull requests' own measurements. The full suite was not
run; the modules run here are the five named above (12 + 15 + 16 + 92 tests) plus
the pin audit, the state triage and the matrix audit. The three reclaims prove
that no test or assertion moved with `scratch/_w6_ast.py` and
`scratch/_w6_mutate.py`, and **neither script is in the tree** — `git ls-tree -r
a845d402 | grep _w6_` is empty — so that half of their proof is not reproducible
from the trunk; the line and method counts in this section are.

### A note on counting merges in this clone

`git rev-list --first-parent --count ba485f1a` prints **33** and
`C:/Users/X1/Projects/Canopy/.git/shallow` names `997675ec` (`#1185`), so the
first-parent walk stops at that graft. `git log --first-parent --oneline
05686fef..ba485f1a | wc -l` therefore prints 33 as well — the whole chain, not a
difference — because `#1187` is below the graft and not on the chain at all
(`git rev-list --first-parent ba485f1a | grep -c 05686fef` → 0). The two
intervals this file measures are still sound and still add up (19 + 14 = 33);
what is unavailable here is a first-parent count from any sha below `#1185`.
Totals come from the API instead: **345** merged pull requests on this base at
the latest reading (333 when the second wave read it; 58 open).

## Landed 2026-12-07, third wave — the eight merges to `ae168dab`

`git log --first-parent --oneline ba485f1a..ae168dab` prints **12** merges, and
eight of them are the eight below, in the order that log prints them. The order
this batch was handed over in was not the merge order (`#1204`, `#1220`,
`#1205`, `#1246`, `#1247`, `#1245`, `#1232`, `#1235`); the log is the authority,
so the table follows the log. The other four of the interval — `#1242` `2fe73e9a`,
`#1243` `28b5af74`, `#1244` `7586de30`, `#1207` `a5a4af25` — still have no row,
and with the thirteen the two previous sections left open, **seventeen of the 45
first-parent merges at `ae168dab` remain unrecorded** (25 before this section;
`#1228` then lands after the wave, so today's trunk reads eighteen of 46).

The batch was handed over pinned at `f6281d4f`, and that pin was one merge
short: `#1247` merged at 15:15Z, eleven minutes after `#1246` (15:04Z), so
`git merge-base --is-ancestor ae168dab f6281d4f` is false while
`git merge-base --is-ancestor f6281d4f ae168dab` is true. Seven of the eight are
on trunk at `f6281d4f` and all eight at `ae168dab`; both shas are named here so a
reader holding either can tell which rows it has.

Every "evidence measured here" cell is output produced on 2026-12-07 in a
worktree holding `ae168dab86abab36a427044b442449bbb8de2c6e` and nothing else.
Suite cost is that tree's own `collect_suite_cost` — the module imported from
`git archive <sha> tests` for each sha measured, never the tip's copy — and the
control is the previous section's tip, `ba485f1a`, which reads **95,884 /
10,619 / 602**, matching the zero-lines-of-room entry above. Every `unittest`
run, the pin audit and the two counting probes went one at a time through
`bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400`; the greps did not need it.

| PR | Landed as | What the diff does | Evidence measured here | Verdict |
|---|---|---|---|---|
| #1235 | `e1f0813e` | Test-only: `tests/test_c100_orphan_contract_bridge.py` discovers `tools/lacos_app_isolation`, `tools/session_recovery` and `canopy_features/atomic_updates/tests` from `load_tests`, so the one tree `discover -s tests` walks runs the 85 methods no workflow named, and adds the two assertions those suites prove only vacuously — a *valid* document that names a field twice; a suite directory that loses its `test_*.py` raises at discovery rather than shrinking coverage to nothing. | `python -m unittest tests.test_c100_orphan_contract_bridge` → **Ran 87 tests, OK**; the three suites on their own → **20 + 33 + 32 = 85**, so 87 = 85 + the 2 in the bridge; removing `tools/session_recovery` from `ORPHAN_SUITES` on the imported module (no file edited, tree clean afterwards) → **54**, and deleting the `load_tests` hook → **2** — both exactly the body's arithmetic; no orphan suite appears in the diff (2 files, +178/−0). | VERIFIED (reachability); CONTRADICTED (budget: body 95,791 / 10,605 with 93 lines and 25 methods of room; trunk at the merge 95,716 / 10,624, 168 and 6) |
| #1245 | `99df743a` | The most method-dense test module trades 45 sibling methods for 13 `subTest` tables labelled with the old method names — one row per former fixture value, each row an independent failure — for 145 → 113 methods and 988 → 946 counted lines, with no test, subTest or assertion removed and no baseline constant touched. | `module_cost` at the merge and at its parent `e1f0813e` → **946 lines / 113 methods** against **988 / 145**; whole suite **95,716 → 95,674** lines and **10,624 → 10,592** methods, i.e. **−42 / −32**, which is the body's own delta to the line and the method; `tests.test_c100_quick_controls_host_status` → **113 tests, OK**; 1 file, +1464/−1423 physical. | VERIFIED (delta); CONTRADICTED (absolute: body 95,596 / 10,587 and "43 slots"; trunk 95,674 / 10,592 and 38) |
| #1204 | `cc591f4c` | `CANOPY_RUST_LAUNCH=ON` stops building only a probe: the define reaches `canopy-classic-spike`, `SystemAppLauncher::candidatesFor()` takes an `#ifdef` branch that reads the crate's `canopy_launch_candidates()` C face and fails closed on `-1` or on a count mismatch, the C++ literal becomes the `#else` and is not compiled, and `canopy_launch_candidates_reads()` makes "the ON build asked Rust" observable; the option stays `OFF` by default, so a default configure emits no cargo, no define, no link and no archive. | `grep -n 'option(CANOPY_RUST_LAUNCH' prototype/classic/CMakeLists.txt` → `:132 … OFF`; `target_compile_definitions(canopy-classic-spike PRIVATE CANOPY_RUST_LAUNCH=1)` at `:194` and the new `canopy-rust-launch-table-probe` target at `:198-216` are both inside the `if(CANOPY_RUST_LAUNCH)` block opened at `:134`; `#ifdef CANOPY_RUST_LAUNCH` at `SystemAppLauncher.cpp:12` and `:27`; the parity module's own regexes parse **8 labels / 35 ids** on each side and `CPP == RUST` is `True`; `tests.test_rust_launch_table_parity tests.test_c100_rust_launch_optin` → **8 tests, OK**; 13 files, +894/−55. | VERIFIED (source and parity); compiled probe and `cargo test --locked` **NOT_RUN** — no Qt (`qmake6` absent) and no `cargo`/`rustc` here, so the `rust table reads: N (wanted N)` line is not quoted |
| #1220 | `375aa505` | Deletes the unreachable `DockWindowSource::canAttribute()` and its `launch_window=unattributable` arm instead of leaving a branch no click can reach — every dock label carries a token in both compiled tables — and records the case that remains, a launch no tile performed, as silence in `docs/decisions/ADR-0009-unmanaged-launch-silence.md`. | `grep -rn canAttribute prototype/classic/` → **no product hit** (only `assertNotIn("canAttribute", …)` at `tests/test_c100_window_observer.py:586`); the producer's whole vocabulary is `unsupported` (`main.cpp:802`), `found`/`late` (`:752`) and `not_found` (`:760`) over `kLaunchWindowObservationMs = 2000` (`:711`) and `kLaunchWindowResolveMs = 60000` (`:722`), neither bound moved by this merge; `grep -rn 'launch_window=pending' prototype/ canopy_features/` → nothing; `unattributable` survives once, in a comment at `main.cpp:8968` that is at the parent too (`cc591f4c:main.cpp:8964`), exactly as the body says; `tests.test_c100_window_observer` **57 OK**, `tests.test_c100_dock_intent_wiring` **36 OK**, `tests.test_c100_window_token_table_parity` **3 OK**; 8 files, +230/−71. | VERIFIED |
| #1232 | `920c5f5f` | One contract table for every clickable surface in Classic: 72 rows, each resolved to the shipped handler and the binding that gates it and executed under `node`, 12 marked `edge` where only the QML half runs; `EXPECTED_FAIL` is empty because `#1221` closed the three red sidebar rows with no exemption, and the one gap left — the approved dock has no Trash tile — is asserted *as a gap* naming `#1229`, so the check fails if the tile appears without the row being dropped. | `grep -c '^    Row(' tests/test_classic_click_target_contract.py` → **72** (15 `menu.`, 10 `sidebar.`, 9 `key.`, 9 `dock.`, 8 `folder.`, 6 `preview.`, 6 `menubar.`, 3 `tux.`, 3 `settings.`, 3 `launcher.`); `grep -c '"edge"' …` → **12**; `EXPECTED_FAIL: dict[str, str] = {}` at `:158`; `python -m unittest tests.test_classic_click_target_contract` → **Ran 3 tests, OK** in 1.04 s — the rows are `subTest`s inside one method, so 3 is the method count and 72 rows passed inside them; the presence check is deliberately inverted (`assertNotEqual(got, want)` then `assertEqual(got + ["Trash"], want)`), which is why a green run still records the product gap; 2 files, +923/−0. | VERIFIED (table); CONTRADICTED (budget: body 95,672 / 10,588, 212 lines and 42 methods of room; trunk at the merge 95,862 / 10,601, 22 and 29) |
| #1205 | `2c64d79e` | A sweep of every user-visible refusal sentence so each names a cause the code checked: "Settings unavailable" becomes the two targets that both failed, "Files preview is unavailable" becomes "was not created in this session", `canopy-status is not installed` becomes `could not be started`, and a stopped `REJECT` splits into "launching is off in this session" and "not installed in this session" behind a new read-only `WindowActivationState::launcherEnabled()`. | `grep -n launcherEnabled prototype/classic/WindowActivationState.h` → `:74` (`Q_INVOKABLE`) and `:139` (the member), read from the `launcherEnabled` snapshot key at `WindowActivationState.cpp:355`; the sentences are at `main.cpp:1756` (Settings — "the panel and the system Settings app both failed"), `:1808` (Files preview), `:1864` (Trash), `:4220` ("launching is off in this session") and `QuickControlsOverlay.qml:309` ("could not be started"); `grep -rn canAttribute prototype/classic/` → nothing, so the sweep did not reintroduce the vocabulary `#1220` deleted; `tests.test_c100_dock_activation_actions` **74 OK (skipped=3)**, `tests.test_classic_window_activation_host` **10 OK**, `tests.test_c100_dock_intent_wiring` **36 OK**; `pin_audit.py check` → **50 pin(s): 50 match, 0 stale, 0 source-missing**; 13 files, +244/−28. | VERIFIED |
| #1246 | `f6281d4f` | `MERGE_ASSERTION`'s PR branch stops being a forty-character window around "this PR" and requires the PR to be the *subject* of the merge — a copula (`is\|was\|got merged`, `has\|had (been) merged`) or the merge verb with an adjunct (`merged into\|in\|to\|at\|on\|with`) — so an attributive `merged` in a heading or a table name is prose, not a claim. | the module's own `MERGE_ASSERTION` replayed over the body's eighteen rows: **7** non-claims (the `#1205` heading, "the merged vocabulary", "the merged-at column", "merges the two tables", "merged the two tables", …) give **no match** and **11** claim texts all match — **0 mismatches**; the old `this\s+pr[^.\n]{0,40}merged` still fires on the `#1205` heading, so the defect and the fix are both reproducible from the file; the three false positives the body retires (`this PR must not be merged`, `this PR owns, so the new base was merged`, "reports this PR as `MERGED`") are all no-claims now; `tests.test_c100_pr_claim_check` → **74 tests, OK**; module cost 444 → **448** lines, 73 → **74** methods; 2 files, +77/−2. | VERIFIED — and it lands exactly on the ceiling (95,884 / 10,603, **0** lines of room), which is what its body claims to the line |
| #1247 | `ae168dab` | Three test modules trade vertical length for statement count — one `run_over`/`run_one` arrange call, one `assert_rows` table with a labelled `subTest` per reading, the trailing singleton cases absorbed into their tuples, one `_JS_BINARY_OPS` table replacing the operator chain, and `FakeGitHub.pull_with_lag` deleted because `pull()` already models the lag — for **−270 counted lines with every test id and every test's assertion multiset unchanged**. | measured at the merge **95,614 / 10,603 / 606**, **270 lines and 27 methods of room**, `budget_violations()` empty, `BASELINE_CODE_LINES` still 91,319 at 1.05; per module against `2c64d79e`, `module_cost` → `test_c100_merge_train.py` **875 → 728** (−147) with methods **75 → 75**, `test_classic_quick_controls_state.py` **966 → 852** (−114) with **56 → 56**, `test_c100_dock_activation_actions.py` **703 → 694** (−9) with **97 → 97** — all three rows of the body's per-file table to the line; `tests.test_c100_merge_train` **75 OK**, `tests.test_classic_quick_controls_state` **56 OK**, `tests.test_c100_dock_activation_actions` **74 OK (skipped=3)**; 3 files, +810/−522 physical. The body names the deleted method `GitHubPull.pull_with_lag()`; it is `FakeGitHub.pull_with_lag` in `tests/test_c100_merge_train.py`, and `tools/qa/merge_train.py` only ever had `pull()`. | VERIFIED (delta and per-file); the absolute 95,610 / 10,602 is 4 lines and 1 method stale — `#1246` landed between the measurement and the merge |

Seven headline claims hold and one is marked CONTRADICTED on a secondary number,
so the verdict column says which half failed rather than condemning the row: four
of the eight quote a `collect_suite_cost` absolute that their own trunk had
already moved past (below), and every one of those four states its delta
correctly. Nothing in this wave is a claim this host could not reproduce except
what the next-but-one section names.

### The budget this wave ends at 95,614 — 95,616 at the trunk — and it touched zero twice

`collect_suite_cost`, each sha's own module, `tests/` only. The ceiling is
`95,884 / 10,630` at every row — `BASELINE_CODE_LINES` 91,319 and
`BASELINE_TEST_METHODS` 10,124 at `GROWTH_ALLOWANCE` 1.05, untouched by all
twelve merges of the interval — and `budget_violations()` is `[]` at every sha:

| Sha | What landed | Code lines | Methods | Modules | Room |
|---|---|---:|---:|---:|---:|
| `ba485f1a` | control (previous section's tip) | 95,884 | 10,619 | 602 | **0** |
| `2fe73e9a` | `#1242` reclaim wave 5 (no row) | 95,759 | 10,619 | 602 | 125 |
| `28b5af74` | `#1243` reclaim wave 6 (no row) | 95,638 | 10,619 | 602 | 246 |
| `7586de30` | `#1244` ledger wave eleven (no row) | 95,638 | 10,619 | 602 | 246 |
| `a5a4af25` | `#1207` Files escape home (no row) | 95,683 | 10,622 | 603 | 201 |
| `e1f0813e` | `#1235` | 95,716 | 10,624 | 604 | 168 |
| `99df743a` | `#1245` | 95,674 | 10,592 | 604 | 210 |
| `cc591f4c` | `#1204` | 95,788 | 10,597 | 605 | 96 |
| `375aa505` | `#1220` | 95,802 | 10,598 | 605 | 82 |
| `920c5f5f` | `#1232` | 95,862 | 10,601 | 606 | 22 |
| `2c64d79e` | `#1205` | 95,880 | 10,602 | 606 | 4 |
| `f6281d4f` | `#1246` | 95,884 | 10,603 | 606 | **0** |
| `ae168dab` | `#1247` | 95,614 | 10,603 | 606 | 270 |
| `4bb3cfe7` | `#1228`, after this wave (no row) | 95,616 | 10,608 | 606 | 268 |

**The eight rows add up, and so does what the four unrecorded merges did.**
95,638 at `28b5af74` + 45 (`#1207`) + 33 (`#1235`) − 42 (`#1245`) + 114
(`#1204`) + 14 (`#1220`) + 60 (`#1232`) + 18 (`#1205`) + 4 (`#1246`) − 270
(`#1247`) = **95,614**, and 10,619 + 3 + 2 − 32 + 5 + 1 + 3 + 1 + 1 + 0 =
**10,603**.

**Zero arrived twice and the second time it was one merge wide.** `#1205` left 4
lines and `#1246` — a fix to a regex, four counted lines and one method — spent
exactly those four, so `f6281d4f` sits on the ceiling with 0 lines of room, the
second time this file records that number. `#1247` released it 270 lines later,
fifteen minutes after, which is why a zero here is a sha and not a state.

**The trunk moved again after the wave closed.** `#1228` merged at 15:26Z, so the
last row is `ae168dab` and the trunk is `4bb3cfe7`, which measures **95,616 /
10,608** — +2 lines and +5 methods, 268 and 22 of room. Its figure is here so the
fact table's Trunk row and this table cannot disagree about which sha reads what;
its body's own suite-cost sentence is not this section's to judge.

### Four bodies whose absolute is a property of their head, not of the merge

Each of these four quoted `collect_suite_cost` on the base it could see, plus its
own delta. Every delta reproduces; no absolute does, and each error is exactly
the merges that landed between the measurement and the merge — which is the
number in the last column.

| PR | Absolute in the body | Measured at its merge | Delta the body claims | Delta measured | The gap is |
|---|---|---|---|---|---|
| `#1235` `e1f0813e` | 95,791 / 10,605, "93 code lines / 25 methods spare" | **95,716 / 10,624**, 168 / 6 | +33 lines / +2 methods | +33 / +2, exact | `#1223` +126/+16, `#1242` −125, `#1243` −121, `#1207` +45/+3 = **−75 / +19** |
| `#1245` `99df743a` | 95,596 / 10,587, "43 slots" | **95,674 / 10,592**, 210 / 38 | −42 lines / −32 methods | −42 / −32, exact | `#1207` +45/+3 and `#1235` +33/+2 = **+78 / +5** |
| `#1232` `920c5f5f` | 95,672 / 10,588, "212 lines / 42 spare" | **95,862 / 10,601**, 22 / 29 | +60 lines (methods not stated) | +60 / **+3** | the thirteen merges between `a845d402` and this one = **+190 / +13** |
| `#1247` `ae168dab` | 95,610 / 10,602, "274 lines" | **95,614 / 10,603**, 270 / 27 | −270 lines / 0 methods | −270 / 0, exact | `#1246` +4/+1 = **+4 / +1** |

`#1245` is the one that also carries a forecast: it promised 43 method slots
against a queue it costed at 35, and the queue's first arrival, `#1232`, took 3
methods rather than the 16 that forecast assumed. The reclaim was still the right
size for the wave that followed; the estimate of the demand was not.

### What this wave could not measure

No Qt 6 on this host — `which qmake6` returns nothing — so `#1204`'s
`canopy-rust-launch-table-probe`, its counter-bracketed `rust table reads:`
line, the OFF-vs-ON binary identity and every compiled assertion in the wave are
**NOT_RUN**, not passed. No `cargo` and no `rustc` either, so `#1204`'s
`rust/canopy-launch` and `rust/canopy-launch-capi` test counts are the pull
request's own. `#1220`'s silence for an unmanaged launch is a decision record
plus a source pin — there is nothing on this host to launch a program outside the
shell and watch it stay quiet. `#1232`'s 12 `edge` rows execute the QML edge and
record the call; the C++ tail is guest-only. No guest and no VM were used for any
row here.

The sixteen runs behind these rows total **697 tests, all OK** (87 + 20 + 33 +
32 + 3 + 113 + 74 + 8 + 57 + 36 + 3 + 74 + 10 + 75 + 56 + 16), plus
`pin_audit.py check` at 50/50. The full `discover -s tests` was not run: as
`#1235`'s body says, a whole-tree run on this Windows host is dominated by
fixtures that `git init`, and it says nothing this wave's rows need. No merge, no
lander and no VM were used, and none of the eight diffs touches `.github/` or
`DockTile.qml`.

## Landed 2026-12-07, fourth wave — the seven merges to `6a2acfd0`

`git log --first-parent --oneline ae168dab..6a2acfd0` prints **nine** merges.
Seven have a row below; the other two are `#1198` (`c9166c55`, the Qt smoke real
pump) and `#1248` (`80cb71d4`, the merge that added the third-wave section
above), and they still have no row. With the seventeen the earlier sections left
open, **nineteen of the 54 first-parent merges at `6a2acfd0` remain unrecorded**
(`git rev-list --first-parent --count 6a2acfd0` → 54; of the nine merges since
`ae168dab` this section records seven and those two are the rest).

The batch named five — `#1224`, `#1225`, `#974`, `#819`, `#1249` — and the
ledger had carried `#1228` and `#1217` without rows since the previous wave; the
third-wave budget table calls `#1228` "after this wave (no row)", which was true
when it was written and is what this section supersedes, not the numbers in it.
The table follows the log, not the hand-over: `#1228`, then `#1217` (with
`#1198` and `#1248` in between and unrecorded), then the five.

The PR heads are the merges' second parents, and each is one command away
(`git rev-parse <merge>^2`): `#1228` `ae1d598670a4c57e09b0cc58103d39088200411d`,
`#1217` `719ed742b43a85ee445bf5c1a3b8dd89fcc5eefd`, `#1224`
`09caaaee9be03153b34999884aaf3880968be8cf`, `#1225`
`480f9f26bc8adaf9a35d42abb4ef3d3f60a9361b`, `#974`
`a83256baf3bb539f3f6bf34afcb3600d5ac79095`, `#819`
`f21c86d3108368a6acb8200631084c466d1f81a0`, `#1249`
`6980fe54740c505457f1fbadcf85d9d167bae210` — the last of which is itself an
integration merge inside its branch, not a branch tip, so a body naming it is
naming a tree and not a single change.

Every "evidence measured here" cell is output produced on 2026-12-07 in a
worktree holding `6a2acfd0a7d322616e047ff199c3b3e5d5db6433` and nothing else.
Suite cost is that tree's own `collect_suite_cost`, imported from
`git archive <sha> tests` for each sha measured, never the tip's copy; the
control is the previous section's tip, `ae168dab`, which reads **95,614 /
10,603 / 606** and matches the row above. Every `unittest` run, the pin audits
and the counting probes went one at a time through
`bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400`; the greps did not need it.

| PR | Landed as | What the diff does | Evidence measured here | Verdict |
|---|---|---|---|---|
| **#1228** | `4bb3cfe7` | Closes the three gates that were green without proving anything: a claim-free PR body becomes a `FAIL` on a gate host instead of `_skip(NO_CLAIMS)`, `foss-evidence` compares the SBOM with `git rev-parse HEAD` and accepts a dated record in `SBOM.accepted-bases.json` instead of the `EXPECTED_BASE_COMMIT` constant, and the keyboard self-test map must be injective — one marker per step — so a repointed marker is refused instead of covering two steps. | `grep -n NO_CLAIMS tools/check_foundation.py` → the status branch at `:687` and `_input_fail(... if required)` at `:692`, with the fix sentence at `:252`; `SBOM.accepted-bases.json` at `tools/check_foss_evidence.py:36`, the gate's contract at `tools/check_foundation.py:12`; `_assert_injective_step_markers` at `tools/qa/classic_keyboard_accessibility_gate.py:542`, called at `:584`, refusing with `compiled step markers are not injective` at `:555`. All three body counts exact: `tests.test_c100_pr_claim_gate_wired` **44 OK**, `tests.test_foss_evidence` **9 OK**, `tests.test_c100_classic_keyboard_accessibility` **24 OK**. **Budget CONTRADICTED:** the body's "10,602 → 10,607 … 2 under the 95,884 ceiling" describes its branch before `#1247`'s 270-line reclaim landed; its head `ae1d5986` and the merge both read **95,616 / 10,608 / 606**, 268 lines and 22 methods of room, and the +2 lines / +5 methods over `ae168dab` are exact. 11 files, +628/−161. | VERIFIED (three gates); CONTRADICTED (budget absolute: 10,607 vs 10,608, 2 vs 268 lines of room) |
| **#1217** | `a32503bc` | A `.desktop` entry that exists but is `Hidden`/`NoDisplay` stops being reported as an absent program: `SystemAppLauncher::Refusal` gains `HiddenEntry` (token `hidden`, sentence "is present but hidden from this session"), Rust's `decide()` takes `Presence { Absent, Hidden, Visible }`, the C face reserves `CANOPY_LAUNCH_HIDDEN = 4`, four QML surfaces gain the arm, and `dock_activation_outcome` rejects `installed=false, hidden=true` as a contradiction. | `git grep -c Refusal::HiddenEntry` → `DockRefusalText.cpp:1`, `SystemAppLauncher.cpp:2`, `main.cpp:2`, `tests/DockRefusalTextTest.cpp:7`; the enum at `SystemAppLauncher.h:25` reads `{ None, NotInstalled, HiddenEntry, Disabled, Unsupported }`; `CANOPY_LAUNCH_HIDDEN = 4` at `rust/canopy-launch-capi/include/canopy_launch.h:34`; `Presence` at `rust/canopy-launch/src/decide.rs:72` with `Refusal::HiddenEntry` at `:136` and `=> "hidden"` at `refusal.rs:62`; `refused:hidden` at `main.cpp:969` and `:1069`; the contradiction at `canopy_features/dock/dock_activation_outcome.py:302-306`. Five body counts exact: `test_c100_dock_activation_actions` **74 OK (skipped=3)**, `test_c100_dock_focus_outcome` **62 OK**, `test_refusal_truth_audit` **25 OK**, `test_classic_status_a11y` **14 OK**, `test_c100_dock_intent_wiring` **36 OK**; pins 50/50; suite **95,819 / 10,625 / 609**, 65 lines of room. NOT_RUN: both `cargo test` runs and the 26-row C++ truth table — no `cargo`, `rustc` or `qmake6` on this host. 25 files, +405/−51. | VERIFIED (source and Python); Rust and the compiled truth table NOT_RUN |
| **#1224** | `b6fb7bb4` | Audits the quarantine rather than trusting it: the `BANNED <module> ['#1044']` line is emitted by the caller's budget unit keyed on an open PR and has no register in the tree, so `test_c100_settings_panel_keyboard` is not a hole; the two real skips are justified in place, three mutation probes each fail the named test, and the `LOAD_SENSITIVE` remnants are gone. | `git ls-files` filtered for `banned` → only `docs/evidence/banned-tests-audit-20261206.md`; `git grep -n BANNED` at the trunk → that document's own line, `desktop_entry_staging._BANNED` (a character blacklist) and two manifest-token tuples — no test module is named. `tests.test_c100_settings_panel_keyboard` **33 OK**; `tests.test_c100_overlay_arbitration` **32 OK (skipped=2)**; suite at the merge **95,819 / 10,625 / 609** — the body's (5 methods, 65 lines) to the method. **Pin sentence CONTRADICTED:** the body pairs "48 of 48 … 25-entry not-recomputed roster" with "the same base", but `a32503bc` prints **`50 pin(s): 50 match, 0 stale`** with a **24**-entry roster — which is what the document itself says at its line 37 — and 48/25 reproduces only at `06b0880a`, the first draft's base, which is before `#1226`. 3 files, +363/−0: a 352-line document and eleven comment lines. | VERIFIED (audit); CONTRADICTED (base pin count: 48 belongs to `06b0880a`, the base prints 50) |
| **#1225** | `a77c4979` | Closes the three shipped modules nothing referenced — `native_launcher_search`, `daemon_owner`, `tray_interaction` — one contract method each after a reachability pass that keeps "named in a test", "reachable" and "nothing at all" apart; the document carries its own corrections, including rows 4–6 now marked closed by discovery because the orphan bridge already ships. | `tests.test_c100_untested_surface_contracts` **3 OK**, and it imports exactly those three modules (`:15`, `:17`, `:20`); `ORPHAN_SUITES` at `tests/test_c100_orphan_contract_bridge.py:31` is `tools/lacos_app_isolation`, `tools/session_recovery`, `canopy_features/atomic_updates/tests`, so "the gate already shipped" is a fact about this tree — the bridge runs **87 OK** here. Suite **95,849 / 10,628 / 610** at the merge; the body's "95,819 → 95,849, 65 → 35" and "10,625 → 10,628" are exact, and so is its +30 lines / +3 methods / +1 module delta from `b6fb7bb4`; pins 50/50. 2 files, +283/−0: a 229-line document and a 54-line module. | VERIFIED |
| **#974** | `04c201a3` | Adds `## Test integrity` to `docs/QUALITY.md` — three rules, each with the failure it prevents: a test that cannot run must say so, a test asserts behaviour rather than an implementation's shape, and a test asserts intent across platforms — and rewrites the surrounding sections so their claims match this trunk. | 1 file, +83/−7; `## Test integrity` at `docs/QUALITY.md:317`; `python tools/check_foundation.py --shape-only` → `SHAPE PASS (suite not run)`; suite **95,849 / 10,628** at both `a77c4979` and the merge, delta **0**, as a documentation-only change must be; pins 50/50. Its three-line correction holds at its base: `main.cpp:7768` is the metadata refusal (`TERMINAL_REFINEMENT_FAIL: unsafe or missing PNG`), `:7777` the square-PNG refusal and `:7787` the transparent-corner refusal. | VERIFIED |
| **#819** | `250847ad` | Consolidates the Canopy/LacOS operating directive into `CANOPY_HERMES_AUTHORITY.md` — product direction, Plasma 6 architecture, an evidence-gated and not-locked LacOS foundation, Shell Pack lifecycle, visual/accessibility protections and release gates — and points `AGENTS.md`, `docs/AGENTS_WORKFORCE.md` and `docs/ROADMAP.md` at it; nothing selects a LacOS base. | 4 files, +211/−0; the document is **204 lines**; the three notices are the first block of `AGENTS.md:3`, `docs/AGENTS_WORKFORCE.md:3` and `docs/ROADMAP.md:3`; §4 is titled `LacOS foundation — evidence-gated, not locked`, and the only occurrence of "candidate" is the rule forbidding its promotion to a decision. `tests.test_authority_manifest` **4 OK**; suite **95,849 / 10,628** on both sides, delta 0; pins 50/50; nothing under `.github/`, no test, no pin, no product file. | VERIFIED |
| **#1249** | `6a2acfd0` | Reclaims 536 counted statement lines from 29 `tests/` modules that no queued PR edits, by folding same-subject assertion runs into one call over a table with a `subTest` label per row — no test, `subTest` row, threshold or assertion removed, and no module added, split or emptied. | 29 files, all under `tests/`, +3,483/−3,153 physical; `module_cost` over the 29 at `250847ad` and `6a2acfd0` → **7,128 → 6,592 statements**, **−536**, methods **762 → 762**, and every row of the body's 29-row table reproduces (`test_classic_source` 221→119, `files_browser` 106→64, `shared_icon_framing` 76→49, `c100_frame_measure` 391→368, `c100_build_lock` 515→492, …); the same files' `subTest` occurrences rise **75 → 181** while their method count holds, which is the shape the reclaim claims. Whole suite at the merge **95,313 / 10,628 / 610** — **571 lines and 2 methods of room**, `budget_violations()` `[]`. **Absolute CONTRADICTED:** the body reads 95,283 / 10,625 / 609 at its base `a32503bc`; the −536 is exact and the other 30 lines / 3 methods / 1 module are `#1225`, which merged after that base. | VERIFIED (delta and every table row); CONTRADICTED (absolute: 95,283/10,625/609 vs 95,313/10,628/610) |

Two rows carry a contradicted secondary number and one a contradicted base
figure; the headline claim is verified in all seven, and the verdict cell says
which half failed rather than condemning the row. Nothing in this wave had to be
retracted — only corrected in the cells where a body quoted a tree that had
already moved.

### The budget ends at 95,313 and the method slot is the scarce one

`collect_suite_cost`, each sha's own module, `tests/` only. The ceiling is
`95,884 / 10,630` at every row — `BASELINE_CODE_LINES` 91,319 and
`BASELINE_TEST_METHODS` 10,124 at `GROWTH_ALLOWANCE` 1.05, untouched by all nine
merges of the interval — and `budget_violations()` is `[]` at every sha:

| Sha | What landed | Code lines | Methods | Modules | Room |
|---|---|---:|---:|---:|---:|
| `ae168dab` | control (previous section's tip) | 95,614 | 10,603 | 606 | 270 |
| `4bb3cfe7` | `#1228` | 95,616 | 10,608 | 606 | 268 |
| `c9166c55` | `#1198` (no row) | 95,785 | 10,619 | 609 | 99 |
| `80cb71d4` | `#1248` (no row) | 95,785 | 10,619 | 609 | 99 |
| `a32503bc` | `#1217` | 95,819 | 10,625 | 609 | 65 |
| `b6fb7bb4` | `#1224` | 95,819 | 10,625 | 609 | 65 |
| `a77c4979` | `#1225` | 95,849 | 10,628 | 610 | 35 |
| `04c201a3` | `#974` | 95,849 | 10,628 | 610 | 35 |
| `250847ad` | `#819` | 95,849 | 10,628 | 610 | 35 |
| `6a2acfd0` | `#1249` | 95,313 | 10,628 | 610 | 571 |

**The rows add up over the nine merges.** 95,614 + 2 (`#1228`) + 169 (`#1198`) +
0 (`#1248`) + 34 (`#1217`) + 0 + 30 (`#1225`) + 0 + 0 − 536 (`#1249`) =
**95,313**; 10,603 + 5 + 11 + 0 + 6 + 0 + 3 + 0 + 0 + 0 = **10,628**.

**The jump before the wave is not the wave.** `#1228` → `#1217` is +203 lines /
+17 methods, and only 34 and 6 of that is `#1217`: `#1198`, which has no row,
adds three test modules and 169 counted lines, and `#1248`, also without a row,
is the zero. A ledger written from the interval would credit a dock-refusal
change with two merges' worth of tests — the same error the third wave recorded
one section up.

**Lines are cheap again; method slots are not.** `#1249` reclaimed 536
statements and zero methods, while `#1225` took three of the five method slots
that were left at `a32503bc`. The tree ends with **571 lines and 2 method
slots**, so the next test-adding PR of more than two methods still cannot land
without a reclaim or an owner decision — the sentence the last three sections
end with, and the number that has not moved.

### Two bodies their own documents correct

**#1225 corrected its own rows 4–6 from "orphan gates" to "closed by
discovery".** The 2026-12-06 draft recommended fixing three `tools/` contract
suites nothing discovered; by the time the document merged, the wave-2 orphan
bridge was already on the trunk and runs all three by path. The merged
document says so at its lines 110–114 and 193, and the claim is checkable here:
`ORPHAN_SUITES` names exactly `tools/lacos_app_isolation`,
`tools/session_recovery` and `canopy_features/atomic_updates/tests`, and
`python -m unittest tests.test_c100_orphan_contract_bridge` → **Ran 87 tests,
OK**. The correction is not editorial; it is the difference between a
recommendation and a shipped gate, and the document chose the second.

**#1224's own base is 50 pins, not 48.** The merged document opens with
`Base: a32503bc` and says at its line 37 that `a32503bc` carries **24**
not-recomputed entries — a 50-pin roster. The body's closing paragraph instead
pairs 48 pins and a 25-entry roster with "the same base", and 48/25 is what
`06b0880a`, the first draft's base, prints: there `pin_audit.py check` says
`6 pin kind(s), 48 pin(s)` and `48 pin(s): 48 match, 0 stale` with `25 not
recomputed`, while at `a32503bc` and at the trunk it says `6 pin kind(s), 50
pin(s)` and `50 pin(s): 50 match, 0 stale` with `24 not recomputed`. Both
figures are real; only one is the base the paragraph names. This is the
moving-trunk trap in its cheapest form: a document that re-derives every table
on a new base can still carry one sentence from the old one, and the sentence is
the part a reader quotes.

### What this wave could not measure

No Qt 6 on this host — `which qmake6` returns nothing — so `#1217`'s 26-row
`DockRefusalTextTest` truth table, its `hidden` rows and negative control, and
`#1228`'s compiled marker print (`steps=11 distinct_markers=11`, `injective:
OK`) are **NOT_RUN**, not passed; the Python map test runs (24 OK), the compiled
print it guards does not. No `cargo` and no `rustc` either, so `#1217`'s
`rust/canopy-launch` (16) and `canopy-launch-capi` (15) counts are the pull
request's own. No guest and no VM: the refusal surface's runtime behaviour and
`#1225`'s QML half are source claims here.

The thirteen runs behind these rows total **376 tests, all OK** (44 + 9 + 24 +
25 + 62 + 33 + 32 + 3 + 4 + 16 + 74 + 14 + 36, with 2 skips inside
`test_c100_overlay_arbitration` and 3 inside `test_c100_dock_activation_actions`),
plus the orphan bridge's 87 for the `#1225` correction and `pin_audit.py check`
at **50/50** in three worktrees (`a32503bc`, `06b0880a`, `6a2acfd0`). No merge,
no lander and no VM were used; none of the seven diffs touches `.github/` or
`DockTile.qml`, and only `#1217` and `#1228` move pin literals (the launcher
bytes and `main.cpp` respectively), both re-audited 50/50 here.

## Landed 2026-12-08 — the six merges to `adf556fb`

`git log --first-parent --oneline 15bae618^1..adf556fb` prints exactly the six
merges below, oldest first, and `git rev-list --first-parent --count` over the
same range agrees at **6** — no other first-parent merge sits in the interval:

```
adf556fb Merge pull request #896 from DevTunaSoft/feat/claim-matrix-20261203
412fd6df Merge pull request #1254 from DevTunaSoft/chore/suite-budget-reclaim-wave10-20261207
6397b5ce Merge pull request #872 from DevTunaSoft/feat/selftest-overlays-menus-20261203
fdcc9cd8 Merge pull request #1253 from DevTunaSoft/chore/suite-reclaim-896-20261207
16fe6854 Merge pull request #1209 from DevTunaSoft/fix/claim-gate-ci-observables-20261206
15bae618 Merge pull request #888 from DevTunaSoft/feat/rust-shellpack-20261203
```

The hand-off named those six numbers, but the log is the authority and it is what
confirmed them. The parent, `15bae618^1` = `1b65718c` (`#991`), reads **95,656 /
10,555 / 615** and is the control for the first row. The trunk the fourth wave
left — 95,313 / 10,628 / 610 at `6a2acfd0` — is six merges behind this interval
(`#1250`, `#1251`'s wave-9 method fold, `#1227`, `#958`, `#1005`, `#991`), which
is worth 343 lines and 73 methods: `6a2acfd0` → `1b65718c` is **+343 / −73**.

Every "evidence measured here" cell was produced on 2026-12-08 (CST) on this
host, at the tree each merge produced. Suite cost is each merge's **own**
module: the `tests/` tree at that sha was materialised with `git ls-tree` +
`git cat-file --batch` and `collect_suite_cost` imported from it, never the
tip's copy, with `budget_violations()` evaluated at every sha. The same module
was read a second time at each pull request's head (`git rev-parse <merge>^2`),
so a body's absolute can be told apart from the trunk's later movement. The
ceiling is `95,884 / 10,630` — `BASELINE_CODE_LINES` 91,319,
`BASELINE_TEST_METHODS` 10,124 at `GROWTH_ALLOWANCE` 1.05 — at every row, and
none of the six merges touches a `BASELINE_*` constant or the allowance.

**Six rows, and five of the six state a trunk their own head had already left.**
Every delta in every body reproduces; the absolutes do not, and the one that
does is `#1253`'s, whose base is its own merge parent. This is the rule the wave
pays for: a body measures the tree it could see, a branch that merges the trunk
one more time moves the tree without moving the prose, and a head that says
"this head" is only checkable by reading it.

| PR | Landed as | What the diff does | Evidence measured here | Verdict |
|---|---|---|---|---|
| **#888** | `15bae618` | New workspace member `rust/canopy-shellpack`: a std-only port of the Python Shell Pack loader's decision engine — the same schema, 36 `RefusalReason` codes as stable strings, `parse_manifest`/`prepare`/`apply`/`verify`/`rollback` as pure functions returning ordered operations, a trust policy revalidated on every phase, `#![forbid(unsafe_code)]`, no dependencies. The diff also carries `.github/workflows/rust.yml`: the dependency allowlist gains one token, `canopy-(core\|contracts\|evidence\|shellpack)`, inside an LF→CRLF rewrite of the whole file. | `git diff --name-only 15bae618^1 15bae618` → 16 files, all `rust/` plus that one workflow, **no `tests/` path**, and the suite reads **95,656 / 10,555 / 615 on both sides** (Δ **0 / 0 / 0**), which is what a Rust-only merge must cost; `git diff --numstat` → 16 files, +8,836/−395, of which `rust.yml` is **82/82** (every line, because the file changed its line ending); the enum at `lib.rs:84` holds **36** variants; the two committed fixtures carry `case_count` **42** and **92** = **134**, the body's total. **Budget CONTRADICTED at its own head:** the body says "Suite budget on the merged tree: 10,628 / 10,630 test methods and 95,313 / 95,884 code lines … the two free method slots are unchanged", and its head `23d59c54` — the "commit tested" — reads **95,656 / 10,555 / 615**: 343 lines and 73 methods from its own number, **228 / 75** of room, not two method slots. | VERIFIED (crate, 36 codes, 134 vectors, zero Python cost); CONTRADICTED (budget absolute at its own head); Rust tests **NOT_RUN** |
| **#1209** | `16fe6854` | The claim gate reads the head's check runs where CI can lend it a credential and prints the reason where it cannot; `observations_for_pull` becomes the one builder behind both `run()` and the gate, the sharded `N tests run` dialect is read beside `Ran N tests`, an observation taken inside the run is `provisional` so an unfinished check is `UNVERIFIABLE` and never `CONTRADICTED`, and `--claims-only` runs the claim check alone. The workflow change is a patch in `docs/evidence/`, not applied. | `python tools/check_foundation.py --shape-only` → `STEP state-matrix: ok — 1280 total, 524 reachable, 756 impossible, 1 covered, 523 missing`, then `SHAPE PASS (suite not run)` — the body's line to the count; `tests.test_c100_pr_claim_check` → **74 tests, OK**, `tests.test_c100_pr_claim_gate_wired` → **53 tests, OK**, both the claimed counts; `suite_counts`, `provisional` and the `CLAIMS-ONLY:` sentence are at the lines cited; 6 files, +822/−87, no `.github/` path. **Budget CONTRADICTED at its own head, twice:** the body's "95,428 / 10,637 / 610" and its quoted `budget_violations()` line — `test methods: 10637 > budget 10630 (over by 7)` — do not hold at `1d91d5c1`, which reads **95,771 / 10,564 / 615**, `budget_violations()` `[]`, **113 / 66** of room; the merge is the same tree. The 343 lines and 73 methods are the fold the body says it is waiting for (`#1251`) and the other five merges its head had already merged. | VERIFIED (gate and its two test counts); CONTRADICTED (budget: no violation at its head; "over by 7" was its pre-merge base) |
| **#1253** | `fdcc9cd8` | Two test modules trade longhand for folded statements with no test, `subTest` row or assertion removed: `test_c100_probe_consumption` 714 → 685 counted lines, `test_lacos_source_health_executor` 797 → 762, and one `_rewrite_journal(**fields)` helper replaces five read-modify-write sequences. | The body is exact at its base and at its head: `module_cost` over the two files `16fe6854` → **714 / 685** and **797 / 762**, methods **77** and **30** on both sides; whole suite `16fe6854` → **95,771 / 10,564**, `fdcc9cd8` → **95,707 / 10,564**, i.e. **−64** lines, 0 methods, 0 modules, room 113 → **177**; `grep -c subTest` → **23** and **8**, the table's "identical" counts; 2 files, +116/−149 physical, its −33. `tests.test_lacos_source_health_executor` → **30 tests, OK**. `tests.test_c100_probe_consumption` → **69 tests ran with one `setUpClass` error**: `the probe this module measures is not evidence: … canopy-status.exe is older than … probe_contract.rs … rebuild with cargo build --locked`, so that class is **NOT_RUN** here — the fail-closed the body describes, not a skip. | VERIFIED (delta, both files, both counts); probe class **NOT_RUN** (stale binary, no `cargo`) |
| **#872** | `6397b5ce` | Two compiled, offscreen interaction contracts — `--self-test-overlays` (29 checks across launcher, notification centre, Settings, menu-before-Settings and Escape order) and `--self-test-menus` (22 checks over `ACTS`/`DISCLOSES`, disabled state and reason) — plus the two dispatch paths in `main.cpp` and the flag union grown to **47**. | The flag union is one literal: `cli_argument_validation.h:36` `std::array<std::string_view, 47> kFlagOptions`, the two flags at `:63`/`:64`, and `tests/test_classic_selftest_contract.py:93` asserts that same `47` by regex; dispatch at `main.cpp:7918-7919`, `:8619` and `:10082`; `tests.test_classic_selftest_contract tests.test_classic_cli_argument_validation` → **30 tests, OK (skipped=1)**; 7 files, +739/−10, and the one new module is the +1 module (615 → 616). **Budget CONTRADICTED at its own head:** the body's table says its head `241324d5` reads 10,569 / 95,774 with +61 / +110 of slack; that head reads **95,825 / 10,578 / 616**, **59 / 52** of room, and the gap is exactly the two merges it took after measuring — `#1209` +115/+9 and `#1253` −64/0 = **+51 / +9**. The delta over `fdcc9cd8` — **+118 / +14 / +1 module** — is exact, and the merge's tree is the head's tree (`git diff --stat 241324d5 6397b5ce` prints nothing). | VERIFIED (source and 30 Python tests); CONTRADICTED (budget absolute: 95,774/10,569 vs 95,825/10,578 at its own head); compiled offscreen runs **NOT_RUN** |
| **#1254** | `412fd6df` | 43 `tests/` modules fold runs of same-arity assertions into `assert_rows(...)` tables with a `subTest(row=...)` per row, backed by a new 31-line `tests/subtest_tables_support.py`; no test, row, threshold or assertion removed, and each file keeps its own line ending. | 44 files = the 43 modules + that helper, +1,421/−1,103 physical; `module_cost` over the 43 at the merge's parent `fdcc9cd8` and at the merge → **12,210 → 11,470 = −740** counted lines, methods **0**, modules **0**, and every one of the body's 43 row deltas reproduces (`startup_report` 324→293, `preferences_store` 639→611, `shell_host_lifecycle` 528→500, `window_observer` 384→360, `pin_merge_resolve` 341→320, …); `tests.test_c100_startup_report` → **48 tests, OK** and `tests.test_c100_suite_duration_budget` → **16 tests, OK** on the folded tree. **Absolute CONTRADICTED at its own head:** "95,771 → 95,031" is the base less 740 with no later trunk in it; `301e6f4e` reads **95,085 / 10,578 / 616** (799 / 52 of room) because it merged `#1253` −64/0 and `#872` +118/+14 after that table. One per-file row is stale the same way: `test_lacos_source_health_executor` is printed 797 → 784, and at `fdcc9cd8` it is **762 → 749** — the −13 is exact, the two absolutes are not. | VERIFIED (all 43 deltas, 0 methods, 0 modules); CONTRADICTED (absolute, and one row's before/after) |
| **#896** | `adf556fb` | `tools/qa/claim_matrix.py`, a dependency-free register checker: every claim-surface line must be registered, every registered sentence must still sit at its declared lines, every bound test must exist, ids must be unique, and a `"test": null` entry is reported as unproven with its reason rather than passed silently. The seed register carries 22 claims over `docs/QUALITY.md`, `docs/ARCHITECTURE.md` and `docs/ROADMAP.md`. | `python tools/qa/claim_matrix.py` at the tip → `SUMMARY claims=22 proven=19 unproven=3 violations=0 documents=3` and `PASS: every registered claim is present, bound and uniquely identified`, the body's three counts exactly; `tests.test_c100_claim_matrix` → **35 tests, OK**, and that module's own `module_cost` is **229 lines / 35 methods** — the "229 added" and "35 methods in one new module" the body quotes; 2 files, +1,181/−0; modules 616 → 617. **Budget CONTRADICTED at its own head:** "10,663 > 10,630 (over by 33)" and "95,542 … 342 of the 571 free lines remain" describe a 10,628 / 95,313 trunk; `787bfbc5` — the head the body names — reads **95,314 / 10,613 / 617**, `budget_violations()` `[]`, **17** methods and 570 lines of room, and the merge is that tree. The +229 / +35 / +1 module delta is exact. | VERIFIED (register, checker, 35 tests, delta); CONTRADICTED (budget: inside the ceiling at its head, not over by 33) |

### The budget this wave ends at 95,314, with 17 method slots of room

`collect_suite_cost`, each sha's own module, `tests/` only. Ceiling
`95,884 / 10,630` at every row; `budget_violations()` is `[]` at every sha:

| Sha | What landed | Code lines | Methods | Modules | Room (lines / methods) |
|---|---|---:|---:|---:|---:|
| `1b65718c` | `#991`, the parent (control) | 95,656 | 10,555 | 615 | 228 / 75 |
| `15bae618` | `#888` | 95,656 | 10,555 | 615 | 228 / 75 |
| `16fe6854` | `#1209` | 95,771 | 10,564 | 615 | 113 / 66 |
| `fdcc9cd8` | `#1253` | 95,707 | 10,564 | 615 | 177 / 66 |
| `6397b5ce` | `#872` | 95,825 | 10,578 | 616 | 59 / 52 |
| `412fd6df` | `#1254` | 95,085 | 10,578 | 616 | 799 / 52 |
| `adf556fb` | `#896` | 95,314 | 10,613 | 617 | 570 / 17 |

**The rows add up, in all three counters.** 95,656 + 0 + 115 − 64 + 118 − 740 +
229 = **95,314**; 10,555 + 0 + 9 + 0 + 14 + 0 + 35 = **10,613**; and the module
count goes 615 + 0 + 0 + 0 + 1 + 0 + 1 = **617**. The largest single move is a
reclaim (−740); the second is `#872`'s +118, which landed on a trunk 54 lines
away from the one its body measured.

**The method ceiling is the one this wave nearly spends.** `#896` arrives with
35 new methods, the largest method move in the interval, and the 73
methods `#1251` reclaimed before it are the whole of the room it lands
in: at `412fd6df` there are 52 methods of room, at `adf556fb` 17. The pull
requests that queued behind #896 costed themselves against a trunk with 10,628
methods; the trunk they will actually land on has 10,613, so a forecast that
assumed the older count is the one to distrust, not the queue.

### Five bodies whose absolute is not even their own head's

Each of these five quotes a `collect_suite_cost` reading its named head does not
produce. The delta is right in all five; the tree is between one and six merges
behind the prose.

| PR | Absolute in the body | Its own head reads | The merge reads | What the gap is |
|---|---|---|---|---|
| `#888` `23d59c54` | 95,313 / 10,628, "two free method slots" | **95,656 / 10,555** | 95,656 / 10,555 | the six merges before its last merge-up: **+343 / −73** |
| `#1209` `1d91d5c1` | 95,428 / 10,637, "over by 7" | **95,771 / 10,564** | 95,771 / 10,564 | the same six: **+343 / −73** |
| `#872` `241324d5` | 95,774 / 10,569, "+110 / +61" | **95,825 / 10,578** | 95,825 / 10,578 | `#1209` +115/+9 and `#1253` −64/0 = **+51 / +9** |
| `#1254` `301e6f4e` | 95,031 / 10,564, "853" of room | **95,085 / 10,578** | 95,085 / 10,578 | `#1253` −64/0 then `#872` +118/+14 = **+54 / +14** |
| `#896` `787bfbc5` | 95,542 / 10,663, "over by 33" | **95,314 / 10,613** | 95,314 / 10,613 | `6a2acfd0` +343/−73, `#1209`, `#1253`, `#872`, `#1254` = **−228 / −50** |

`#1253` is the sixth, and it is the counter-example: its base `16fe6854` is its
merge parent, nothing landed between, and its 95,771 → 95,707 reproduces at both
the head and the merge. A body is not wrong because it is old; it is wrong when
the head it names does not read what it says, and the difference between the two
rows is one merge of drift.

### What this wave could not measure

No `cargo` and no `rustc` on this host, so `#888`'s 26 `canopy-shellpack` tests
(16 lib, 6 known-divergence, 4 no-panic), its 221-test workspace run, its 5 doc
tests, `cargo fmt`/`clippy`, and the differential replay of the 134 vectors are
the pull request's own numbers, not this host's — the fixtures' `case_count`
fields are what could be checked here. The same absence is why `#1253`'s
`TheRealProbeSpeaksTheReadersContract` errors instead of passing: the
`canopy-status` binary in this tree is older than `probe_contract.rs` and there
is no compiler to rebuild it. No Qt 6 either — `qmake6` is absent — so `#872`'s
compiled `SELFTEST_OVERLAYS_DONE: checks=29 failures=0` and
`SELFTEST_MENUS_DONE: checks=22 failures=0` are **NOT_RUN**; the source, the 47
flags and the Python contract tests behind them are what is verified. No guest,
no VM, no merge, and no lander were used for any row.

The seven runs behind these rows total **286 tests, all OK** (35 + 74 + 53 + 30 +
30 + 48 + 16), plus `tools/qa/claim_matrix.py` (`claims=22 proven=19 unproven=3
violations=0`) and `check_foundation.py --shape-only`. The machine-wide
`onlyone.sh` lock was held throughout by another unit's full-suite run (holder
since 22:59), so these ran one at a time beside it rather than through it, at
1.1–65 s each; nothing here builds, so no build was racing. Only `#888` touches
`.github/` — one allowlist token carried by a whole-file line-ending change —
and none of the six diffs touches `DockTile.qml`, a pin literal or a
`BASELINE_*` constant.

## Rules in force

**One landing train per trunk.** `train_lock()`
(`tools/qa/merge_train.py:1758`) takes a pid-bearing lock file named for the
trunk before the first API call; a second train exits 3 and prints the holder's
pid. The `foundation` gate holds the same slot through
`tools/qa/integrator_lock.py` for its whole run.
→ Two interleaved trains produced eleven `HEAD_CHANGED` refusals and one merge
neither run could claim (ADR-0006).

**Never `main`.** `integration/canopy-plasma6-20261127` is the only merge
target.
→ `main` is protected and release-gated; nothing integrates there.

**No drafts.** Unfinished work stays on its branch; `_admit` refuses a draft
before any CI state is read.
→ A draft is a hidden queue position, not a holding pen.

**`prototype/classic/DockTile.qml` is frozen.**
`tests/test_classic_dock_frozen.py` pins its git blob
`07dbf4f447eb0a67f8df5e15948d40559539cc6e` and the dock block's FNV-1a hash;
`tools/protected_asset_guard.py` pins its SHA-256 and byte count.
→ A dock change needs an owner decision and a new snapshot, not a green guard.

**`.github/workflows/` is owner-gated.** A workflow edit changes the checks that
authorize its own merge, so it needs an owner decision before merge. Nothing
mechanical enforces this today — there is no `CODEOWNERS` file and protection
has `require_code_owner_reviews: false` — so the lander is the gate.
→ A self-edited gate proves nothing about the change it admits.

**Green CI is not merge authorization.** The required checks (`foundation`,
`qt-evidence`, `fake-gio-launch-fixture`, all enforced with `strict: true`) are
necessary, not sufficient.
→ They answer a question about the branch, never about the trunk, the pins or
the product (ADR-0006, rule 7).

**Trunk protection is checked, not assumed:** zero approving reviews required,
`enforce_admins` on, force-pushes and deletions off
(`gh api repos/DevTunaSoft/Canopy/branches/integration%2Fcanopy-plasma6-20261127/protection`).

## Trap 1 — the claim gate reads the head, and a rerun replays the old payload

**Rule.** A PR body that names a commit must name the head that will merge. A
lander's own sync moves the head and contradicts the claim; repairing the body
is not enough. Emit a fresh `pull_request` event — close and reopen the PR —
and the repaired body is read without a code change.

**Why.** `foundation` runs `pr-claim-check` from `tools/check_foundation.py`,
which reads the body out of `GITHUB_EVENT_PATH` and compares `Commit tested:`
with `headRefOid`. `gh run rerun` reuses that same event payload, and the
default `pull_request` trigger does not include `edited`, so neither a rerun
nor a body edit can change the answer. Two cycles were spent learning that a
rerun is not a re-read.

## Trap 2 — the pin tax

**Rule.** Any PR that touches one of the five projection-pinned Classic QML
files conflicts in `tests/test_classic_status_a11y.py`, and the only correct
resolution is to recompute `BASE_VISUAL_PROJECTION_SHA256` from the merged
bytes — never to pick a side. `tools/qa/pin_merge_resolve.py` (PR #1150) does
the recompute from the file's current bytes and refuses when the pinned file
still carries conflict markers. It landed one merge before this ledger, so the
`862ca6e5` trunk in the table above predates it: absent there, present now.

**Why.** The pin hashes the whole projection, so every content change moves it;
a digest over a file that still contains `<<<<<<<` describes nothing, and a
chosen side records bytes that never merged. A train resolves the pin-table
conflict on `SYNC` and recomputes on `REFRESH` (`docs/MERGE_PLAN.md`); a hand
merge has only the tool.

Since #1166 (merged `1471b67e`) the tool also merges a comment-only conflict
block in place. A block whose two sides are only notes above the next entry's
key is no longer attributed to that key as if it carried a value, so the shape
the #1154 merge produced resolves mechanically instead of failing with
`does not parse after the rewrite`. A block that does carry two values is still
refused.

Since #1181 (merged `88ef6674`) the tool's *scope* is per module, not per
merge: it attempts every path in the conflict set on its own, resolves the pin
modules it owns, leaves the rest byte-for-byte as git left them, and exits 3
with `PIN-RESOLVE RESULT: partial resolved=N remaining=M` and a
`PIN-RESOLVE REMAINING:` list. Only those named paths need a human; the resolved
half is written clean and left unstaged. Exit 1 still means nothing was written
anywhere, and exit 2 still means the tool itself failed. A lander that treats 3
as a tool failure throws away the half that worked.

## Trap 3 — the code-line budget is a dated measurement

**Rule.** `tests/test_c100_suite_duration_budget.py` holds 91,319 code lines and
10,124 test methods measured at `18a13053` on 2026-12-05, with a 1.05 allowance
(ceilings 95,884 lines / 10,630 methods, both computed from the baseline rather
rather than typed in). At `f5173a1a` on 2026-12-06 the tree measures 93,145 code lines
and 10,234 test methods, leaving 2,739 lines and 396 methods of slack. At
`05686fef`, after both waves of 2026-12-06, `collect_suite_cost` reads **95,868
code lines and 10,524 test methods over 596 modules — 16 lines and 106 methods
of slack** — so the `f5173a1a` pair is +2,723 / +290 behind the tree and
`2793fc7f`'s 95,026 / 10,445 over 591 modules (+842 / +79) is history too, not
the current size. Re-measure before changing either constant, and never raise
the allowance to absorb a single PR.

**Why.** An allowance that admits one PR is not a policy: the 2026-12-03
baseline carried 50% headroom and was consumed in two days (83,291 measured
against an 83,335 ceiling), which turned the gate into a moratorium on every
test-adding PR. The revisit procedure is in
[docs/TEST_RUNNER.md](TEST_RUNNER.md#the-code-line-budget).

**Corrected 2026-12-06 (landing audit).** This trap arrived quoting 83,291
lines / 9,307 methods at allowance 1.10 as if current, but #1159 had
re-baselined four merges earlier: the constants are 91,319 / 10,124 at 1.05.
83,291 is the morning measurement at `1c65d3db`; it is history, not the gate.
Measured with `python -m unittest tests.test_c100_suite_duration_budget -v`,
which calls `collect_suite_cost` (`tests/test_c100_suite_duration_budget.py:282`).

**Corrected again 2026-12-06 (second wave).** The ~125 lines of slack in the
hand-off were not measured on a merged sha: a tree carrying #1182's edits to
three test modules without its new 88-line parity module reads 95,759, and no
merge in the wave does. At `05686fef` the same call leaves **16 lines and 106
methods**. The gate is not close to comfortable, and the next test-adding PR
needs an owner decision about the baseline, not a raised allowance. The three
tip measurements and the reproduction are in *The code budget at `05686fef`*
above.

**Read again 2026-12-07 (fourth wave).** At `6a2acfd0` the same call reads
**95,313 code lines and 10,628 test methods over 610 modules — 571 lines and 2
methods of slack** against the unchanged 95,884 / 10,630. That is the lowest
line count this file records under the `#1159` baseline, and the method count is
now the binding one: `#1225` spent three of the five slots that were left at
`a32503bc`, `#1249` reclaimed 536 statements and zero methods, and a
test-adding PR of more than two methods still needs a reclaim or an owner
decision. The constants are still 91,319 / 10,124 at 1.05.

## Trap 4 — absence is stated, never silent

**Rule.** An absent toolchain skips with a sentence naming what is missing; a
missing artifact fails naming the artifact; a skip is never a pass, and no path
may skip silently.

**Why.** A bare skip and a pass look the same in a log, so the gate would
certify a suite that never exercised the thing. The three shapes are enforced
in `tools/ci/status_probe.py` (no cargo: skip naming every path searched),
`tests/test_c100_status_probe_contract.py` (cargo present, binary absent: fail
naming the build command), and `rust_status_adapter.refresh()` (a degraded read
is named in the result, never swallowed); #1104 made the shell consume the
probe and fall back in the open.

## Corrections from the 2026-12-06 landing audit

The post-landing audit of the PRs merged onto `18a13053`
(`docs/evidence/landing-audit-20261206.md`, PR #1167) found sentences in this
tree that disagreed with the tree. Each entry names the PR whose number moved,
states the measured value, and quotes the command that produced it. No budget
constant moved; the constants are measurements, the prose follows them.

**#1161 — production is −84; the merge is −67 over 15 files.** The entry said
"net −83 lines across 14 files, of which the production change is −84". The
production figure was exact and the total was not.
`git diff --numstat d0decb8f^1 d0decb8f -- prototype/` sums to +1/−85, so the
production change is −84. `git diff --numstat d0decb8f^1 d0decb8f` sums to 15
files, +34/−101 = **−67**. The gap is the pin conflict: it was resolved by
keeping both sides' comments, so the test files net +17, not +1.

**#1156 — the module collects 15 tests, not 14.** `python -m unittest
tests.test_msys_cmd_path_boundary -v` → `Ran 15 tests ... OK`. The fifteenth is
`test_the_posix_rendering_is_the_hazard_this_guard_exists_for`, the raw-spelling
negative control; on an interpreter whose `str(Path)` already renders native
separators it skips, so a run can report 14 run + 1 skip, but the collected
count is 15.

**#1162 — it landed, and the XDG scan is off the load path.** The audit recorded
#1162 as open; it merged as `c62f3b49` on
`perf/classic-startup-attribution-20261205` after the audit was written. This
trunk has `CANOPY_STARTUP_TIMING` (read at `prototype/classic/main.cpp:6214`,
mirrored by `prototype/classic/Main.qml:26`), the startup test
`tests/test_c100_classic_startup_timing.py`, and the scan in `openLauncher()`
(`prototype/classic/LauncherOverlay.qml:497`, bounded by the start/done marks at
`:94,96`) rather than in `Component.onCompleted` inside `engine.load`. The
459 → 224 ms pair is #1162's own measurement from the harness it introduces, so
this ledger does not restate it as an independent fact.

## Corrections from the wave-2 audit

The second wave's PRs were audited the way the first wave's were:
`docs/evidence/landing-audit-wave2-20261206.md` (313 lines, PR #1187, merged as
`05686fef` after this file was first written; its head was `2bcdad96`, and the
merged blob is byte-identical to it). It checks 47 claims of the ten merges up to
`88ef6674` against that tree: **17 false, 4 drifted, 25 held, 1 NOT_RUN**. The entries below are the ones that touch this file; the replacement
sentences are quoted rather than paraphrased, because a paraphrase of a
correction is the next thing to drift.

**#1175 — no production consumer, and the compiled table it is said to fix is
untouched.** Recorded in full above (*What #1175 cannot do*): the Python mirror
did not know 9 ids, the shell never runs it, and `main.cpp`'s compiled tables
still had no `elisa`/`gwenview` entry when #1175 merged. A row that let #1175
read as the fix for the guest's `refused:no_window` would be the exact falsehood
the audit names.

**#1160 — the registered-test sentence is false, twice.** The behaviour is real
and every count reproduces, but the headline framing was wrong about the tree it
was written in and is still wrong about this one:

> `tools/ci/run_qt_tests.sh` now builds, staleness-checks and runs
> `canopy-dock-refusal-text-test` in `qt-evidence`. It ran **2 of 3** registered
> tests before (`canopy-file-manager-backend-test`, `CMakeLists.txt:115`, was
> already registered and executed by nothing), and at the merge it runs **3 of
> 4**: `canopy-file-manager-backend-test` (`CMakeLists.txt:121`) is still
> registered and still never executed — so the sentence after the parenthesis is
> still false of this tree.

The audit's own principle turned against it: a test that is registered and never
executed is still not evidence, and #1160 added a fourth one without retiring
the third.

**#1177 — the panel prices hold; both `frame.first` claims are false.** The
`frame.first` conclusion rested on a sign flip its own data does not contain:

> So `frame.first` differences below ~100 ms mean nothing here. The
> merged-vs-pre-#1164 `frame.first` delta does **not** flip sign with order:
> paired by cycle it is −96.0 ms (5/8) in campaign 1 and −96.5 ms (5/8) in
> campaign 2, i.e. the same direction twice, with the second campaign running
> merged in the disadvantaged first slot. It is still not quotable as a win at
> this sample size, but the sign-flip argument for that is wrong.

and the table cell that printed the wrong direction:

> | merged − pre-#1164 | `frame.first` | −96.0 ms, 5/8 | −96.5 ms, 5/8 (the column
> is computed merged−pre in both campaigns; `campA2` medians are merged 1056.0,
> pre1164 1302.0) |

Every other number in that document — the startup medians, the panel leg, first
open and reopen — was recomputed from its committed raw JSON and held.

**#1178 and #1173 each name a head that is not the merged head.** For #1178 the
proof was produced at `bcfce979e3189fdbe36daa84ba59781a153d8b64` (the merge's
second parent), not the `936f13bc` its body prints; for #1173 it is
`83f5a373cd3f8eb27c3de520e998aec734feca79`, not `f808777b`. Both rows above
carry the right sha. This is Trap 1 wearing the other hat: a proof names the
commit it ran at, and a body that names a different one cannot be checked.

**#1178's test evidence table claimed a build that does not exist on this
host.** Three rows reported as passing, none of which can pass without a compiled
artifact — and this ledger's own `#1178` evidence cell now states the shape it
actually prints (`Ran 2 … OK (skipped=1)`, 2 source tests). The audit's
replacements, for anyone reading the PR:

> **`Ran 6 tests … FAILED (errors=1)` — `setUpClass`: built
> `canopy-classic-spike(.exe)` not found; no compiled test runs** (for
> `tests.test_classic_lazy_host_panels`) and **`Ran 0 tests … OK (skipped=1)` —
> class skipped, no build directory** (for `tests.test_classic_host_self_test_rows`).

**Budget counts, in four PRs.** #1176, #1178, #1179 and #1181 each quote a
`collect_suite_cost` figure 33–540 lines and 1–56 methods under the tree they
name, and `0 violations` survives every one. The corrected pairs are in *The
code budget at `05686fef`* above, with the audit's per-commit table; the rule to
carry is that the tool measures a tree, so the sha and the number travel
together.

**#1172's `cargo test --locked` does not run the tests it cites.** The six counts
are exact and reproduce — but in `rust/canopy-status`, which is its own workspace
root, so the command in that row ran zero of them. The `#1157` row above now
carries `cd rust/canopy-status && cargo test --locked`. #1172's other two
findings are drift, not error: the reclaim suite it recorded as red (`30
collected, 12 pass / 2 fail / 16 error`) is green since #1176, and #1173's
"trunk's copy is 10009 lines" was true at its pin and is 10,119 at the tip, so
its 5,767–9,896 loss figures understate by 110 lines.

**What the audit did not find.** #1171 is clean — 7 files, 49 of 64 steps sound,
13 hunks in 5 files (+97/−28), the patch applies to `dbae33e4`, and `.github/` is
byte-identical to that commit at the tip. #1172's own measurements are exact at
its pin (24 merges, 591 modules / 95,026 lines / 10,445 methods). #1173's 50
closures answer `state=closed, merged=false`. #1175's parity module and its 25
listed module counts all reproduce. A row that says one of these is broken would
be as wrong as one that repeats a falsehood.

## The Windows gate, 2026-12-06 (after #1174)

**#1170's test was red on the machine that wrote it.** On trunk `27e37277`,
`python -m unittest tests.test_worktree_reclaim -v` reported `Ran 30 tests` and
`FAILED (failures=2, errors=16)`: the 16 errors were
`KeyError: 'C:\\Users\\...'` and the two failures were `assertIn` misses of the
same paths. `git worktree list --porcelain` prints `C:/Users/...`, while the
test keyed its dict on `str(Path(...))`, which renders `C:\Users\...`; on Linux
both spellings are the same string, so CI was green exactly where the fault is
invisible. The test now folds both sides (`os.path.normcase` plus forward
slashes) and pins the two spellings to one key. `tools/qa/worktree_reclaim.py`
was already correct — its `norm()` normalises every path it compares and its
nesting test appends the separator — so nothing in the tool changed for this.

**#1170's "reclaimed 852" is a removal count, not a registry delta.** Measured
2026-12-06T15:53Z on the primary worktree: `git worktree list | wc -l` → 615
and `git worktree list --porcelain | grep -c '^worktree '` → 615 (614 before
the worktree this correction was written in). The pass planned 1448, removed
852, kept 596 and left 598 registered; 16 registrations have arrived since, so
the registry change from the owner's pre-tool 1443 is **−829**, not −852.
The census is dated, not current: the wave-2 audit re-measured 641 at
`88ef6674` and this unit reads **650 / 650** while writing this at `05686fef`, so
the registry has grown ~35 since the pass (and by a handful more every hour) — which is why the arithmetic is quoted against 1443
and 598 rather than against today's `git worktree list`.
`docs/evidence/worktree-registry-20261206.md` §1 now states this beside both
commands, and its apply excerpt no longer quotes the closing line as
`(+850 during this run)`, which read as 850 arrivals.

**The reclaim dry run now states what it leaves alone.** Its summary adds
`kept-dirty`, `kept-locked`, `kept-local-branch`, `kept-busy`, `kept-unmerged`,
`kept-nested`, `kept-primary`, `kept-unreadable` and `reclaimable` counts; a
report that names only its deletions is silent about the trees it protects.

**The gate is green at the tip.** #1176's fix is in this tree, so the red
paragraphs above describe `27e37277`, not `05686fef`:
`python -m unittest tests.test_worktree_reclaim` → `Ran 33 tests ... OK` in
181 s on this host. The 596 kept / 598 registered reconciliation stands
unchanged — the fix was to the test's path key, not to the tool's counts — and
three tests now pin the two spellings to one key so a regression fails on the
platform that produced it rather than only on the one where it is invisible.
