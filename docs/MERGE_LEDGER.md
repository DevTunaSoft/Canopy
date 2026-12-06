# Merge ledger — `integration/canopy-plasma6-20261127`

Measured 2026-12-05 (CST). The 2026-12-06 wave is recorded below, measured at
`2793fc7f`.

| Fact | Value | Command |
|---|---|---|
| Trunk | `2793fc7f74c12736d27d19b10f45dc8fafa55699` — moved here by the 2026-12-06 wave; was `862ca6e5ac77711a19caf14bf61f633551093528` when this table was written | `git rev-parse origin/integration/canopy-plasma6-20261127` |
| Merged on 2026-12-06 | 24 pull requests since `862ca6e5` | `git log --first-parent --oneline 862ca6e5..origin/integration/canopy-plasma6-20261127 \| wc -l` |
| Merged on 2026-12-05 | 43 pull requests | `gh pr list --base integration/canopy-plasma6-20261127 --state merged --limit 400 --json number,mergedAt`, filtered to `2026-12-05T06:00Z`–`2026-12-06T06:00Z` |
| Merged in total | 283 pull requests (259 recorded on 2026-12-05 + the 24 below) | the same list, unfiltered; `--json number --jq 'length'` |

`git log --grep='Merge pull request'` is not the count: #1106 landed with the
hand-written subject `merge: stack on #1106 (check_foundation runs the suite)`,
so the log shows 42 for the same day. Prefer the API count, and reconcile a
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
| #1157 | `047fce18` | The four reachable panics on the status-contract path (argument bytes, `env::vars()`, a failed stdout write, a refused reader thread) become named exit-2 failures or the wire's existing refusal vocabulary. | `cargo test --locked`: lib 60, main 3, cli_contract 14, probe_contract 46, status_contract 35, volume_contract 13 — all ok. |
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
| #1170 | `2793fc7f` | Adds `tools/qa/worktree_reclaim.py` (dry-run by default, one line per decision, refusal rules in order) and its guard. Its own registry counts: 852 of 1,443 registered worktrees removed, 598 left, 0 pruned. | `tests.test_worktree_reclaim` → Ran 30 tests, **12 pass, 2 fail, 16 error here** (see below); `docs/evidence/worktree-registry-20261206.md`. |

**One merge in this wave does not pass on this host, and it is not hidden here.**
`tests.test_worktree_reclaim` collects 30 tests. On this host 12 pass, 2 fail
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

## Trap 3 — the code-line budget is a dated measurement

**Rule.** `tests/test_c100_suite_duration_budget.py` holds 91,319 code lines and
10,124 test methods measured at `18a13053` on 2026-12-05, with a 1.05 allowance
(ceilings 95,884 lines / 10,630 methods, both computed from the baseline rather
rather than typed in). At `f5173a1a` on 2026-12-06 the tree measures 93,145 code lines
and 10,234 test methods, leaving 2,739 lines and 396 methods of slack. At
`2793fc7f`, after the 24 merges recorded above, `collect_suite_cost` reads
95,026 code lines and 10,445 test methods over 591 modules — 858 lines and 185
methods of slack — so the `f5173a1a` pair is +1,881 / +211 behind the tree and
is history, not the current size. Re-measure before changing either constant,
and never raise the allowance to absorb a single PR.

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
`docs/evidence/worktree-registry-20261206.md` §1 now states this beside both
commands, and its apply excerpt no longer quotes the closing line as
`(+850 during this run)`, which read as 850 arrivals.

**The reclaim dry run now states what it leaves alone.** Its summary adds
`kept-dirty`, `kept-locked`, `kept-local-branch`, `kept-busy`, `kept-unmerged`,
`kept-nested`, `kept-primary`, `kept-unreadable` and `reclaimable` counts; a
report that names only its deletions is silent about the trees it protects.
