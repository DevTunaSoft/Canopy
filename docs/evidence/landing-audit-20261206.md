# Landing audit — the nine PRs merged onto `18a13053`

**Trunk audited:** `integration/canopy-plasma6-20261127` at `d0decb8f` (`Merge
pull request #1161`), 2026-12-06.
**Worktree:** `C:/Users/X1/scratch/wt-landing-audit-20261206` (detached at
`d0decb8f`); the product tree was not modified and nothing was merged.
**Method:** every claim was checked against the tree above, not against the
PR's base. Mechanical claims were decided by a command whose output is quoted;
measurements that need the Plasma guest or a Qt build were not re-run and are
marked as such rather than counted as held.

**Corrected after this document landed (2026-12-06).** One verdict moved because
a PR merged after the audit was written: #1162 landed as `c62f3b49`, so the
"not on this trunk" finding is true of `d0decb8f` and false of the trunk that
now carries this file. The spots are marked inline and the finding is kept as
the record of the trunk it measured.

Merge order on the trunk (first-parent), oldest first:
`95a32777` #1159 → `047fce18` #1157 → `3c6317e5` #1152 → `61431a66` #1150 →
`34590540` #1155 → `d82897d2` #1148 → `0277e1fa` #1163 → `02eb9e85` #1149 →
`fb5ba718` #1156 → `1a77fb96` #1158 → `d0decb8f` #1161.

## Roll-up

| PR | What it said | Verdict | Deciding artifact |
|---|---|---|---|
| #1159 | baseline 91,319 / 10,124, allowance 1.05, ceilings 95,884 / 10,630 | **held** | `tests/test_c100_suite_duration_budget.py:84-86`; budget passes with 3,399 lines / 418 methods of slack |
| #1157 | four panics become named failures, exit 2; 164 Rust tests | **held** | `rust/canopy-status/src/{main,lib,volume}.rs`; `cargo test` 164 passed; `cargo clippy -D warnings` clean |
| #1152 | full detail line parsed, Settings clicked last, 180 s/120 s waits, contradiction check | **held** | `tools/qa/guest_click_round.sh:93-94,149-152,274-291,607-679,645-650`; 54 tests OK |
| #1150 | `pin_merge_resolve.py` resolves a pin conflict from merged bytes, refuses conflicted pins | **held for the value shape; false for the comment-block shape** | tool present and 16 tests OK; refuses the real #1154 shape with a syntax-error message; no file written; fix is open as **#1166** |
| #1155 | ledger + four traps + budget revisit procedure | **held as documentation; Trap 3 numbers false on arrival** | `docs/MERGE_LEDGER.md`, `docs/QUALITY.md:51-53`, `docs/TEST_RUNNER.md:51-59`, `CONTRIBUTING.md:29`; constants disagree (see D1) |
| #1148 | cut the shipped QML functions out and run them under node; four mutation controls | **held** | `tests/test_c100_notification_center_containment.py:619-641,765-790`; 33 tests OK, node v26.12.1 present so nothing skipped |
| #1163 | Music allowlist, `preview opened|closed` derived from the view, corroboration rule | **held** | `SystemAppLauncher.cpp:63-80`, `main.cpp:1036-1070`, `dock_activation_outcome.py:185,419-434`, `guest_click_round.sh:398-430,645-650`; 54/60/64 tests OK |
| #1149 | wait for the pid write with a hang ceiling; re-run with the same bound | **held** | `tests/test_c100_subprocess_tree_bound.py:889-918,935-943`; 32 tests OK in 85.6 s |
| #1156 | guard the MSYS forward-slash-into-cmd.exe boundary; 14 tests; owner-gated `type nul` site | **held as a guard; test count drifted (15 collected)** | `tests/test_msys_cmd_path_boundary.py:52-63,442-480`; 15 tests, 1 skipped (the negative control); sweep tests OK |
| #1158 | roles Grouping/List/ListItem, names from visible headings, Dismiss all a tab stop, 15 tests, pins 48/48 | **held** | `LauncherOverlay.qml:617-618`, `NotificationCenter.qml:1072-1073,1095-1096,1226-1235`; 15 tests OK; pin audit 48/48 |
| #1161 | fifteen dead symbols, the `notificationSelected` ledger entry, refreshed guard list, net −83 | **held for deletion, the ledger entry and the C++ guard list; net line count drifted** | all 15 absent; `test_c100_dock_intent_coverage.py` drops `notification_select`; production −84 exact; net −67 not −83 (D4) |
| #1162 | XDG scan off the load path, first frame 459 → 224 ms | **false at `d0decb8f` — landed afterwards as `c62f3b49`** | at `d0decb8f`: no `CANOPY_STARTUP_TIMING`, no startup test; `Main.qml:292` still instantiates `LauncherOverlay`, which calls `LauncherBackend::refresh()` → `discover()` during `engine.load` (D7). On trunk now: `main.cpp:6214`, `tests/test_c100_classic_startup_timing.py`, scan moved to `LauncherOverlay.qml:497` |

**52 claims held, 2 drifted, 3 false on the trunk it landed in, 1 false for the
shape it must handle, 7 not re-run here, 1 host-dependent skip.** The three
false are measured at `d0decb8f`; one of them (#1162) landed afterwards and is
marked corrected below.

---

## #1159 — suite budget re-measured at `18a13053`

Merge `95a32777`. Landed first of the nine, so its constants are the ones the
other eight had to live under.

| Claim | Verdict | Artifact |
|---|---|---|
| Baseline re-measured at `18a13053`: 91,319 code lines / 10,124 methods | held | `tests/test_c100_suite_duration_budget.py:84-86` → `BASELINE_TEST_METHODS = 10_124`, `BASELINE_CODE_LINES = 91_319` |
| Allowance tightened 1.10 → 1.05 | held | the same lines: `GROWTH_ALLOWANCE = 1.05` |
| Ceiling rises 91,620 → 95,884 only because the baseline rose | held | `int(91_319 * 1.05) = 95_884`, `int(10_124 * 1.05) = 10_630`; both computed at import, not typed in |
| Large-module cap stays zero, serial-seconds ceiling untouched | held | `MAX_LARGE_MODULES = 0`, `MAX_SERIAL_SECONDS = 2_400.0` (unchanged) |
| "16 budget tests OK" | held | `python -m unittest tests.test_c100_suite_duration_budget` → Ran 16, OK |

Today's measured tree (after the other eight landed): **92,485 code lines /
10,212 methods against 95,884 / 10,630** — no violations, 3,399 lines and 418
methods of slack. The 5 % allowance absorbed the nine PRs, which is the test of
whether the tighten was a policy or a stall.

## #1157 — four panics on the status-contract path

Merge `047fce18`.

| Claim | Verdict | Artifact |
|---|---|---|
| Non-UTF-8 argv is a named failure, not an abort | held | `main.rs:98` returns `an argument is not valid UTF-8; canopy-status cannot read it`; `decode_arguments` at `main.rs:300`; test `main.rs:383-390` |
| `env::vars()` panic on any non-Unicode variable removed | held | `lib.rs:189-196` walks `vars_os()` via `absorb_pairs`; undecodable `XDG_*` becomes the `malformed-content` note (`model.rs:85`) |
| Closed pipe on `println!`/`eprintln!` becomes a named failure | held | `write_line` at `main.rs:66` → `could not write to stdout: {error}`; test `main.rs:400-404` |
| Refused reader thread reuses `mixer-error` rather than a new sentence | held | `volume.rs:128` `VolumeState::MixerError => "mixer-error"`, note at `volume.rs:310` |
| `cargo test` 164 passed (+9), clippy `-D warnings` clean, fmt clean | held | ran `cargo test`: 54 + 3 + 14 + 45 + 35 + 13 = **164 passed, 0 failed**; `cargo clippy --all-targets -- -D warnings` Finished with no diagnostics |
| Happy-path JSON byte-identical to the base-commit binary | not re-run | needs the binary built at the PR's base; no artifact contradicts it |

## #1152 — the guest click round can reach a verdict

Merge `3c6317e5`.

| Claim | Verdict | Artifact |
|---|---|---|
| Parses the full detail line instead of one token | held | `guest_click_round.sh:481-500` keeps everything after the quoted tile verbatim; fixture `tests/fixtures/dock_round_20261205_activation_lines.tsv` drives the parser |
| Settings is clicked last, with the invariant asserted before any click | held | `panel_tile_is_last()` `:274-277`, asserted in `validate_settings()` `:289-291`; `DOCK_TILES` ends `"Settings|923"` `:183` |
| Canopy is re-activated before each click | held | `activate_canopy()` `:607-613`, called at `:679` |
| 180 s activation wait plus a separate 120 s window wait | held | `:93-94` (360 × 0.5 s, 240 × 0.5 s) and `:149-152` |
| Refusal contradiction / `check=unverified` | held | `:645-650` `PRODUCT_REFUSAL_CONTRADICTION`, `:752`; reason `declares_intent` / `no_handler_declares_intent` |
| The `XDG_DATA_DIRS` refusal is unchanged | held | `:341-364` still `env_invalid "handler_unresolvable=… searched=$XDG_DATA_DIRS"` |
| 54 tests | held | Ran 54, OK |

#1163 later narrowed the refusal rule this PR introduced (registration alone is
not evidence of kind). Both rules are present in the script as one rule —
registration **and** category — so the later PR supersedes rather than
contradicts it. Note the one thing #1152 could not do: its live Plasma re-run is
still owed by the harness itself; #1163's round is the record that replaced it.

## #1150 — `pin_merge_resolve.py`

Merge `61431a66`.

| Claim | Verdict | Artifact |
|---|---|---|
| On trunk and used by the pin workflow | held | `tools/qa/pin_merge_resolve.py` (869 lines), documented at `docs/PIN_WORKFLOW.md:82,260`; `python -m unittest tests.test_c100_pin_merge_resolve` → 16 OK |
| Refuses when the pinned file still carries markers | held | `RefusalTests` in `tests/test_c100_pin_merge_resolve.py:203-233`; writes nothing |
| Resolves a pin-table conflict from the merged bytes | **false for the comment-block shape** | see below |
| "Proven on a reconstruction of the #1145 conflict" | not re-run | the #1145 bytes are not in this tree |

**The state I found it in.** The tool parses every conflict inside a pin table as
a *value* block. A block whose two sides are only comments — the shape a merge
produces when both branches appended notes above the next entry's key, which is
exactly what the local `#1154` merge produced — is attributed to the nearest key
above and a digest is appended after a value that already exists. On the real
module and the real pinned files:

```
injected a comment-only block above MERGED_SHA256["prototype/classic/main.cpp"]
in tests/test_native_display_response.py, then:
  REFUSED: tests/test_native_display_response.py does not parse after the rewrite:
           ':' expected after dictionary key (<unknown>, line 64)
  file byte-identical after refusal: True
```

The same shape on a synthetic two-entry table refuses identically, so this is
the tool's ordinary behaviour, not one module's quirk. **It does not corrupt the
file**: `_plan_module` verifies before anything is written and `resolve()` plans
every module before writing any, so the observed failure mode is a hard refusal
with a misleading message (a Python syntax error instead of "this block holds no
value"). The one corruption-capable path left is a write that fails *between*
modules, since `resolve()` writes each planned module in a loop; the open fix
says so and makes the write all-or-nothing.

**Is the lander's PIN-RESOLVE path safe on trunk right now?** No, in the sense
that matters: the next pin-bearing merge that appends a comment above an entry
will be refused, and the operator will be told the module "does not parse"
rather than why. It is not dangerous (it writes nothing), but it is not usable
as the mechanical step `docs/PIN_WORKFLOW.md` advertises. `land_step.py`'s SYNC
does **not** call this tool — it resolves a pin-table conflict itself by keeping
the trunk's digest and leaves the recompute to REFRESH — so a train is not
exposed to the bug; a hand resolution is. The fix is **#1166**, open at the time
of this audit (`fix/pin-merge-resolve-comment-blocks-20261206`, `c9dd9ac0`), not
on the trunk.

## #1155 — merge ledger

Merge `34590540`, which landed *after* #1159 and *after* #1150.

| Claim | Verdict | Artifact |
|---|---|---|
| `docs/MERGE_LEDGER.md` records the rules and four traps, each naming its owner | held | the file; Trap 1 `pr-claim-check`, Trap 2 `pin_merge_resolve.py`/`MERGE_PLAN.md`, Trap 3 the budget test, Trap 4 `tools/ci/status_probe.py` |
| The lander guard is a pid-bearing train lock, not `.landN.lock` | held | `MERGE_LEDGER.md:20-23`; `merge_train.py:1758 train_lock()` writes `os.getpid()` and reclaims a dead holder |
| Budget revisit procedure in `TEST_RUNNER.md`, three shapes of absence in `QUALITY.md`, linked from `CONTRIBUTING.md` | held | `TEST_RUNNER.md:51-59` (numbered procedure), `QUALITY.md:51-53` ("three shapes and no fourth"), `CONTRIBUTING.md:29` |
| Trap 3's numbers: 83,291 lines / 9,307 methods, allowance 1.10, ceilings 91,620 / 10,237 | **false on the tree it landed in** | `tests/test_c100_suite_duration_budget.py:84` says 91,319 / 10,124 / 1.05 / 95,884 / 10,630 — #1159 landed four PRs earlier (D1) |
| Trap 2: "`tools/qa/pin_merge_resolve.py` (PR #1150, not in this trunk at `862ca6e5`)" | **false on the tree it landed in** | the tool is at `tools/qa/pin_merge_resolve.py` on this trunk, landed one merge earlier (D2) |

The two facts the PR body says it corrected against its brief (train lock;
`AGENTS.md` protected, so the link went into `CONTRIBUTING.md`) are both right.

## #1148 — the dismissal handback executed, not described

Merge `d82897d2`. Test-only: the merge touches one file,
`tests/test_c100_notification_center_containment.py`.

| Claim | Verdict | Artifact |
|---|---|---|
| Cuts the shipped functions out of `NotificationCenter.qml` and runs them under node against a modelled scene | held | `QML_PATH` `:80`, `_program()` `:619-641` cuts the block and invokes node; `run_required(...)` with a 60 s label |
| Four mutation controls, each breaking one step | held | `:765` dropping the opener step, `:773` accepting a dead opener, `:784` dropping the beneath step, `:790` dropping the shell step |
| No QML changed | held | merge stat: 1 file, 500 insertions, all under `tests/` |
| The suite actually ran rather than skipped | held | node v26.12.1 on PATH; `python -m unittest tests.test_c100_notification_center_containment` → Ran 33, OK, no skips |

## #1163 — three dock defects from the click round

Merge `0277e1fa`.

| Claim | Verdict | Artifact |
|---|---|---|
| Music allowlist adds `org.kde.elisa.desktop` and the legacy bare id, last | held | `SystemAppLauncher.cpp:63-80`: Rhythmbox, Rhythmbox3, Lollypop, then the two Elisa ids with the measurement in the comment; the list is still a closed per-label map |
| Files reports the observed `preview opened` / `preview closed` | held | `main.cpp:1036-1070` `FilesPreviewDockRelay::activate()` reads `m_preview->property("visible")` after the delegate's toggle and passes `opened`/`closed`; `dock_activation_outcome.py:185 preview_state()`, and `:419-434` makes `preview_visible is None` a refusal instead of a guess |
| The compiled self-test clicks twice and fails unless each line matches the view | held | `main.cpp:2639 runFilesPreviewStateFixture`, invoked at `:2835`, pass line `:7847` `FILES_DOCK_PREVIEW_FIXTURE_PASS` |
| The corroboration rule asks for registration **and** category, and names the rejected ids | held | `guest_click_round.sh:398-430 intent_handler()` (MIME registration + `Categories`), evidence `:645-650` with `rejected=${INTENT_REJECTED:-none}` |
| `--approved-dock` for the shipped eight-tile composition | held | `:263`, approved table `:200` (`Settings|1186`, y=832) |
| 54 / 60 / 64 tests OK | held | `test_c100_guest_click_round` 54 OK; `test_c100_dock_focus_outcome` 60 OK; `test_c100_dock_activation_actions` 64 OK (2 compiled cases skipped locally, as the body says) |
| Pin audit 48/48 | held | `pin_audit.py check` → 6 kinds, 48 pins, 48 MATCH |
| `DockTile.qml` and the pinned `Main.qml` dock block untouched | held | the merge touches neither file |
| Live re-proof `VERDICT: REFUSED tiles=8 pass=7 product=0 refused=1` | not re-run | needs the Plasma guest (another agent holds it); nothing in the tree contradicts the table |

## #1149 — wait for the leak instead of asserting a schedule

Merge `02eb9e85`.

| Claim | Verdict | Artifact |
|---|---|---|
| Waits for the pid write with a hang ceiling instead of reading the next line | held | `wait_for_beat_change()` `:935-943` (deadline loop), used by both leak tests `:1024,1033` |
| Re-runs the same experiment with the same bound when the fork never happened | held | `run_old_bound_until_a_leak_exists(attempts=3)` `:889-918`: same `TREE_BOUND_SECONDS`, same assertions, per-attempt beat/pid files, each reaped |
| No timeout raised, no assertion removed | held (one assertion strengthened) | the diff leaves `TREE_BOUND_SECONDS`/`KILL_SLACK` unchanged and replaces `assertNotEqual(before, read_beat(...))` with `assertIsNotNone(self.wait_for_beat_change(...))` |
| "8/64 failures under load before, 0/64 after" | not re-run | needs a saturated host; today the module is 32/32 OK in 85.6 s |

## #1156 — the MSYS forward-slash boundary

Merge `fb5ba718`.

| Claim | Verdict | Artifact |
|---|---|---|
| A Path-derived env value resolves through a batch builtin; the raw spelling does not | held | `CmdBuiltinResolutionTests` `:442-480`; generates a real `.bat` (`type "%CANOPY_PROBE%"`) and asserts the resolved value on stdout |
| The hazard's negative control | skipped on this interpreter | `test_the_posix_rendering_is_the_hazard_this_guard_exists_for` skips with "this interpreter already renders native separators" (`os.sep == "/"` is false here), so the raw-spelling failure is asserted by construction, not observed in this run |
| Sweeps every tracked module that writes a batch body or builds a `cmd /c` string, pinned by synthetic cases | held | `RepositorySweepTests` + `ScannerContractTests` (9 synthetic accept/reject cases); `SOURCE_ROOTS` excludes archived evidence on purpose |
| The `.bat` child-spawn case is bounded, not left to `subprocess.run(timeout=)` | held | `run_wrapper()` `:460-468` calls `run_bounded(...)` from `tests/test_c100_subprocess_bounds.py`; on Windows `run_bounded` kills with `taskkill /F /T /PID` (`:100-105`) and returns rc `-9` plus a `<run_bounded: killed after Ns>` marker |
| 14 tests | **drifted: 15 collected** (14 run + 1 skip) | `python -m unittest tests.test_msys_cmd_path_boundary -v` → Ran 15, OK (skipped=1) |
| `main.cpp`'s `type nul > QDir path` recorded as owner-gated with a ratchet | held | `main.cpp:3101` still has the site; the exemption is asserted live by `test_every_exemption_still_names_a_live_site` |
| The rule goes in `CONTRIBUTING.md` | held | `CONTRIBUTING.md:126-140` |

On the "before" evidence: this host's `subprocess.run([wrapper], timeout=5)`
returned in 0.05 s with rc 0, so the hang the docstring describes (cmd exits,
the inherited pipe stays open behind the grandchild) did not reproduce here.
That is a reason to keep the bounded wrapper, not evidence against it.

## #1158 — accessible names, roles, and Dismiss all as a tab stop

Merge `1a77fb96`.

| Claim | Verdict | Artifact |
|---|---|---|
| Launcher results grid states `Grouping` and takes its name from the visible heading | held | `LauncherOverlay.qml:617-618` |
| The notification list states `List` and each row `ListItem`, named from the row | held | `NotificationCenter.qml:1072-1073`, `:1095-1096` (`rowAccessibleName(modelData)`) |
| Dismiss all is a tab stop with its neighbours' focus ring | held | `:1226` `objectName: "canopyNotificationDismissAllButton"`, `:1233` `activeFocusOnTab: true` next to the same focus ring as `:1152`/`:1202` |
| Dock tile names fixed? — no, owner-gated twice over and documented instead | held | `docs/CLASSIC_DOCK_PANEL_A11Y_AUDIT.md` exists; `DockTile.qml` is not in the merge |
| 15 tests, negative control proved | held | Ran 15, OK; `tests/test_classic_dock_panel_a11y.py:398-400` removes `activeFocusOnTab: true` and asserts the gate fails with `"%s is not a tab stop"` (`:277-278`) |
| Pins 48/48 in their own commit | held | `pin_audit.py check` → 48 pins, 6 kinds, 48 MATCH on this trunk |

## #1161 — fifteen dead symbols

Merge `d0decb8f`, the tip.

| Claim | Verdict | Artifact |
|---|---|---|
| Fifteen symbols nothing reads are gone | held | list below; `git grep -w` finds none in `prototype/ tests/ tools/ canopy_features/ rust/` |
| `notificationSelected`'s contract change is visible in the test, not dropped | held | `tests/test_c100_dock_intent_coverage.py:374-384` removes the `notification_select` `Intent(...)` entry in the same commit; `tests/test_classic_status_a11y.py:140-144` records why in the pin comment; the signal is gone from `NotificationCenter.qml` |
| The `/sys/class/net` guard list now names what live code reads | **held for the C++ backend; the prose around it is false** | the list is now `/proc/net/route`, `/proc/asound/cards`, `/sys/class/power_supply`, `XDG_SESSION_TYPE`, `XDG_CURRENT_DESKTOP` (`tests/test_classic_quick_controls_state.py:1453-1466`) and `main.cpp:4865,4955,4968` reads exactly those; 56 tests OK. But the comment claims "the two strings that no path reads any more" — `canopy_features/quick_controls/host_status_provider.py:780,788` still reads `/sys/class/net/*/operstate`, and `main.cpp:4637` still advertises "an operstate fallback" (D3) |
| Production change −84 lines | held exactly | `git diff --numstat d0decb8f^1 d0decb8f -- prototype/` → add 1, del 85 |
| Net −83 across 14 files | **drifted: −67 across 15 files** | the merge stat is 34 insertions / 101 deletions over 15 files; the test files net +17 because the pin conflict was resolved by keeping both sides' comments (D4) |
| Pins 48/48 | held | 48 MATCH |
| Fresh MSYS2 build 77/77, ctest 3/3 | not re-run | no Qt build in this audit; nothing contradicts it |

The fifteen, each absent now: `ShellMenuBar.menuPalette`, `Main.qml`'s `topBar`
id, `NotificationCenter.notificationSelected`, `showActivationStatus()`'s forward
declaration, `ReducedMotionBridge::motionAllowed()`,
`QuickControlsHostStatusBackend::networkFromOperstate()`,
`NativeDisplayHostBridge::isWired()`, `Gate::setSourceReady()`,
`Gate::signatureCount()`, `LauncherCatalogModel::rawCount()` (+`m_rawCount`),
`duplicateIdCount()` (+member), `LauncherCatalogRefresh::rejectionCount()`
(+`m_rejections` and three increments), `WindowActivationState::runningPidCount()`,
and `<QDir>`/`<QFileInfo>` in `FileModel.h`. The only surviving occurrences are
three comments, one `assertNotIn` list entry in
`tests/test_classic_settings_reachability.py:299`, and the local `int rawCount`
in `LauncherModel.cpp:130` (a different symbol the accessor happened to name).

## #1162 — first frame 459 → 224 ms

**Corrected 2026-12-06, after this document landed.** #1162 merged as
`c62f3b49` after the audit was written. The trunk now carries
`CANOPY_STARTUP_TIMING` (read at `prototype/classic/main.cpp:6214`, mirrored by
`Main.qml:26`), `tests/test_c100_classic_startup_timing.py`, and the scan in
`openLauncher()` (`LauncherOverlay.qml:497`, bounded by the marks at `:94,96`)
instead of `Component.onCompleted`. The verdicts below were true at `d0decb8f`
and are kept as the record of that trunk.

**At `d0decb8f` this PR was OPEN, not merged.** `gh pr view 1162` → `OPEN`,
`mergeCommit: NONE`; no commit from
`perf/classic-startup-attribution-20261205` is an ancestor of `d0decb8f`.

| Claim | Verdict | Artifact |
|---|---|---|
| The XDG scan moved off the load path | **false on this trunk** | no `CANOPY_STARTUP_TIMING`, no `tests/test_c100_classic_startup_timing.py`, no `tools/qa/classic_startup_measure.py` |
| The scan still runs on first open | not applicable — the scan never moved | `Main.qml:292` instantiates `LauncherOverlay`; `LauncherOverlay.qml:81-84` creates `LauncherBackend {}` and calls `refresh([])`, which reaches `LauncherBackend::refresh()` → `discover()` (`LauncherBackend.cpp:291-303`) during `engine.load` |
| 459 → 224 ms, paired reduction 237/212 ms, 8 alternating runs per condition | not verifiable as a landed claim | the measuring harness `tools/qa/classic_startup_measure.py` (399 lines) is **introduced by this same PR** — there is no pre-existing harness whose 459 ms could be compared against, so the pair is self-measured; the PR does report a control run (nonexistent tree, 466 vs 219 ms) and a second linked pair |

The brief's premise — that #1162 landed and moved startup — was wrong on
`d0decb8f`; it became true at `c62f3b49`. The number to check is still not 459
but the same harness's "eager" arm rebuilt from the trunk at that time.

---

## Drifted

What it was, what it is now, and the PR I would open if I were allowed to (I am
not).

**Corrected 2026-12-06 (same PR as the D7 note).** D1, D2, D4, D5 and D6 are
restated in `docs/MERGE_LEDGER.md` and `docs/TEST_RUNNER.md` with the measured
numbers and the command that produced them; D3 is answered in `main.cpp` (the
Python provider is the live operstate reader, not the C++ backend); D7 needed
its own correction because #1162 landed after this audit. D6 needed no prose
fix beyond naming the merged #1166.

### D1 — `MERGE_LEDGER` Trap 3 and `TEST_RUNNER` quote a budget that no longer exists
- **Was:** 83,291 code lines / 9,307 methods at `1c65d3db`, allowance 1.10,
  ceilings 91,620 / 10,237 (`docs/MERGE_LEDGER.md:85-90`,
  `docs/TEST_RUNNER.md:51-59`).
- **Is now:** 91,319 / 10,124 at `18a13053`, allowance **1.05**, ceilings
  95,884 / 10,630 (`tests/test_c100_suite_duration_budget.py:84-86`).
- **Why it is a drift and not a typo:** #1159 landed *before* #1155, so the
  ledger arrived already describing the number it replaced. A reader following
  `TEST_RUNNER.md` step 2 would record 83,291 as the baseline and fail the next
  run against a ceiling of 91,620 — which the tree already exceeds.
- **PR to open:** `docs(budget): restate the 2026-12-05 baseline at 91,319 /
  10,124 with the 1.05 allowance` — both files, one commit, no constant moved.

### D2 — the ledger says the pin tool is not on the trunk
- **Was:** "`tools/qa/pin_merge_resolve.py` (PR #1150, not in this trunk at
  `862ca6e5`)" (`docs/MERGE_LEDGER.md:75`).
- **Is now:** the tool is on the trunk, one merge before the ledger.
- **PR to open:** the same docs PR as D1 (delete the parenthetical, keep the
  `862ca6e5` measurement it is attached to).

### D3 — "no path reads operstate" is false, and the C++ comment still promises the fallback
- **Was (#1161, `7ce1484b`):** "the two strings that no path reads any more are
  gone from here".
- **Is now:** `canopy_features/quick_controls/host_status_provider.py:780,788`
  still reads `/sys/class/net/*/operstate` (`_network_from_operstate`), and
  `main.cpp:4637` still says the backend reads "the kernel default route (or an
  operstate fallback)" although that reader was deleted. The test's scoped claim
  (the *C++* backend's declared paths) is true; the sentence around it is not,
  and a reader now has two owners of the same fact disagreeing.
- **PR to open:** `chore(quick-controls): retire the operstate-fallback sentence,
  or say it lives in the Python provider` — one comment in `main.cpp`, one in
  the test, and a decision on whether the Python fallback is still wanted.

### D4 — #1161's net line count
- **Was:** "Net −83 lines across 14 files, of which the production change is
  −84".
- **Is now:** −67 across 15 files. Production is exactly −84; the difference is
  the pin conflict at `acdaae51`, resolved by keeping both sides' comments, so
  the test files net +17 rather than +1.
- **PR to open:** none for the code. Recorded here; if the dead-code sweep gets a
  follow-up, its body should quote the merged diff, not the branch.

### D5 — #1156's test count
- **Was:** 14 tests.
- **Is now:** 15 collected; 14 run, and the raw-spelling negative control skips
  whenever the interpreter's `str(Path)` already renders native separators (as
  it does here).
- **PR to open:** the same docs PR as D1 could carry a one-line note in
  `CONTRIBUTING.md` that the hazard control is host-dependent; no code change.

### D6 — the pin resolver cannot resolve the shape the next merge produces
- **Was (#1150):** a mechanical resolution for "any PR that touches a pinned
  file".
- **Is now:** it refuses a comment-only conflict block with
  `does not parse after the rewrite: ':' expected after dictionary key`, which is
  the exact shape `#1154`'s merge produced on this trunk. It fails closed — no
  bytes written — so the cost is a blocked merge plus a misleading message, not
  a corrupted file.
- **PR to open:** **#1166** is already open for this and is the right fix; it
  should land before the next pin-bearing PR is landed by hand.

### D7 — #1162 was not on the audited trunk; it landed afterwards
- **Corrected 2026-12-06:** it merged as `c62f3b49`. `CANOPY_STARTUP_TIMING` is
  read at `prototype/classic/main.cpp:6214`, the startup test
  `tests/test_c100_classic_startup_timing.py` is present, and the scan runs from
  `openLauncher()` (`LauncherOverlay.qml:497`), not `Component.onCompleted`.
  The entry below describes `d0decb8f`.
- **Was:** "cut first-frame time in half" as if landed.
- **Is now:** at `d0decb8f` the XDG scan was still inside `engine.load` and the
  PR was open with no merge commit. Anyone reading the session summary as
  "startup is fixed" was reading a branch.
- **PR to open:** none — #1162 was the PR, and its before/after pair should
  still be re-taken with the harness it adds rather than quoted from the PR.

---

## What this audit could not decide

- The Qt build (`77/77`, `ctest 3/3` in #1161's body) was not re-run: no Qt
  toolchain work in this unit, and a build says nothing the source checks do not.
- #1163's live guest table and #1152's owed re-run need the Plasma VM, which
  another agent holds.
- #1157's "byte-identical JSON" and #1149's "8/64 before, 0/64 after" need the
  base binary and a saturated host respectively.
- The full suite was not run end to end; the modules each PR claims to own were
  run individually, plus the pin audit and the budget test.
