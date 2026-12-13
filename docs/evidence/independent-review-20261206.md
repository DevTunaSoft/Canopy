# Independent review of the eight open PRs — 2026-12-06

Reviewer: Hermes (independent of the PR authors). Trunk at review open:
`cb7ee002` (handed to me) → `45f17c87` (observed while the review ran). Every
finding below is from the diff at the head named in that PR's section, read
against the merge target, not from CI.

**`AGENTS.md` is explicit: "Green CI alone is never merge authorization."**
This document is the reading that the checkmarks could not do.

## Method

| Step | Command (reproducible) |
|---|---|
| Heads fetched | `git fetch origin refs/pull/<n>/head:refs/review/pr<n>` — each resolved to the SHA in `gh pr view <n> --json headRefOid` |
| Merge target | `origin/integration/canopy-plasma6-20261127` at `45f17c87` |
| Merge feasibility | `git merge-tree --write-tree --messages HEAD refs/review/pr<n>` in an own worktree at `45f17c87` |
| Suite budget | `collect_suite_cost` from **each head's own** `tests/test_c100_suite_duration_budget.py`, run over `tests/` extracted with `git archive <sha> tests` (AST only; no test executed). Script: `measure_budget.py` in the reviewer's scratch dir, pasted at the end of this document's method table |
| Rust | `cargo test --locked` in the head's `rust/canopy-launch-capi`, plus a mutation run with `catch_unwind` removed |

Own worktree, no lander, no `.landN.lock`, no VM, no merge, no comment on any
PR branch.

## Verdicts

| PR | Verdict | One line |
|---|---|---|
| #1193 | **MERGED — unreviewed** (merged 22:41:17Z, merge commit `45f17c87`, while this review was setting up) | Code does what the title says; the body's budget numbers do not reproduce at its own head. |
| #1195 | **HOLD** | 284 commits stale; the audit table's "3 registered / 2 executed / 1 orphan" is already false at the merge target (4 / 3 / 1), and the merge conflicts in the one file that decides which tests run. |
| #1194 | **MERGE-WITH-NOTE** | Read-only inventory, one file, merges clean; the doctor counts were not re-derived here. |
| #1196 | **MERGE-WITH-NOTE** | Content matches the claims; body cites a head (`3affaa47`) that is not the head and not the bytes (doc changed after it). |
| #1197 | **HOLD (logistics) — code signed** | The best change in the queue and the only one whose risky path I could falsify; it cannot merge as based, because its base branch already merged and all five files are add/add conflicts. |
| #1192 | **HOLD (rebase + re-pin)** | Behaviour matches the body and the budget matches exactly, but #1193 moved the same two pin lines: the merge conflicts in both pin files and neither side's digest is correct for the merged bytes. |
| #1189 | **MERGE-WITH-NOTE** | The two numbers that matter (15 merges, 95,868 / 10,524 / 596) reproduce; the 15 rows themselves were not re-derived. |
| #1198 | **HOLD** | Its own head fails the repository suite budget: `code lines: 95993 > budget 95884 (over by 109)`, reproduced with the repo's own test. The body never mentions the budget. |

## Suite budget at each head (measured, not claimed)

`collect_suite_cost` at each head with **that head's** ceiling constants
(`GROWTH_ALLOWANCE` 1.05 on current trunk; #1195 predates the 1.05 re-measure
and carries 1.10):

| head | modules | methods / max | code lines / max | line slack | violations |
|---|---|---|---|---|---|
| trunk `45f17c87` | 597 | 10,529 / 10,630 | 95,706 / 95,884 | 178 | none |
| #1193 `97523b17` | 597 | 10,529 / 10,630 | 95,706 / 95,884 | 178 | none |
| #1195 `81209aa0` | 578 | 10,047 / 10,237 | 90,619 / 91,620 | 1,001 | none (old tree, old ceiling) |
| #1194 `b4b52ea0` | 596 | 10,524 / 10,630 | 95,655 / 95,884 | 229 | none |
| #1196 `c56dc735` | 596 | 10,524 / 10,630 | 95,868 / 95,884 | 16 | none |
| #1197 `9587b469` | 597 | 10,527 / 10,630 | 95,697 / 95,884 | 187 | none |
| #1192 `db9c9c98` | 597 | 10,527 / 10,630 | 95,730 / 95,884 | 154 | none |
| #1189 `29dc335e` | 596 | 10,524 / 10,630 | 95,868 / 95,884 | 16 | none |
| **#1198 `c5c8e469`** | **600** | 10,546 / 10,630 | **95,993 / 95,884** | **−109** | **code lines (over by 109)** |

## Merge feasibility at `45f17c87`

`git merge-tree --write-tree HEAD refs/review/pr<n>` (rc 1 = conflict):

| PR | rc | conflicting paths |
|---|---|---|
| #1195 | 1 | `tools/ci/run_qt_tests.sh` (content, 3 stages) |
| #1197 | 1 | `prototype/classic/tests/RustLaunchProbe.cpp`, `rust/canopy-launch-capi/{README.md,include/canopy_launch.h,src/capi.rs,src/lib.rs}` (all add/add) |
| #1192 | 1 | `tests/test_c100_dock_intent_wiring.py`, `tests/test_native_display_response.py` (content) |
| #1194, #1196, #1189, #1198 | 0 | — |

---

## #1193 — merged before this review existed

`state=MERGED mergedAt=2026-12-06T22:41:17Z mergeCommit=45f17c87`. It landed
while I was creating the review worktree. There was no independent review of
this head before the merge; that is the defect the queue is meant to prevent,
and it is recorded here rather than argued about.

**Claim vs code.** The body's outcome table is produced by:

- `prototype/classic/main.cpp:700` — `static constexpr int kLaunchWindowObservationMs = 2000;`
  (same 2000 ms as before: the poll is not extended, as the body says);
- `main.cpp:718` — `awaitWindowForTile(name, before, kLaunchWindowObservationMs)`;
- `main.cpp:728-731` — `windows->canAttribute(name) ? "launch_window=pending poll_ms=%1" : "launch_window=unattributable"`;
- `main.cpp:2989` — `canAttribute()` scans `kClassTokens` then `kExecutableTokens`
  for `appId == token.app`. Both tables key on the **dock label** ("Music"), which
  is what `owner` in the observer refs carries (`main.cpp:2062-2127`, `windowForTile`
  at `main.cpp:2977`), so the predicate and the attribution agree by construction.
  All eight dock labels have at least one token in each table, so `unattributable`
  is unreachable from the dock today; it is a guard for a future non-tile launch,
  not a live outcome. The body presents it as the `kcalc` shape, which is honest,
  but a reader could think a dock tile produces it — none does.
- `tools/qa/guest_click_round.sh:736-741` maps the new tokens to `product_claim`,
  and both verdicts (`PASS` and `PRODUCT_NO_WINDOW`) now carry it
  (`:745`, `:749`) — the body's "one comparison apart" claim holds.

**Gate check.** No skip, no widened timeout, no deletion. `canopy_features/dock/dock_activation_outcome.py:48-54`
is the sentence table that a source-contract test reads.

**Risky part.** The branch selection is a **runtime predicate** and only
source-string tests cover it: `tests/test_c100_window_observer.py` asserts
`"launch_window=unattributable"` is in the source (`cpp` text), not that
`canAttribute("Music")` is true and `canAttribute("kcalc")` false. Nothing
compiled runs either branch. For a change whose whole point is "the line must
not lie", the honest test is one call per tile through the product. The body
also says the guest re-run is **pending**, so no live line has been produced by
this code.

**Body accuracy (the overstatement).** "Suite cost: **95,873 / 95,884** code
lines, **10,526 / 10,630** methods … Slack is 11 lines". At `97523b17` I measure
**95,706 / 95,884**, **10,529 / 10,630**, slack **178**. Her method reproduces
exactly on two neighbours (#1196 and #1189 both read 95,868 / 10,524 / 596, as
their bodies claim), so the 167-line gap is in this body's number, not in the
measurement. "Slack is 11 lines" is the sentence a merge gate would have been
reasoned from; the real slack is 178.

**Blast radius.** Log text only — dock click latency unchanged (2,019-2,029 ms
miss path, same constant). Consumers: the round harness (updated), and the
fixture `tests/fixtures/dock_round_20261205_activation_lines.tsv:9,14` which
still contains `launch_window=not_found` and is asserted at
`tests/test_c100_guest_click_round.py:616-617`. The product can no longer emit
that token; the harness branch at `guest_click_round.sh:737` is now dead. Not
wrong, but a fixture that asserts a token the product cannot produce is the
class of "test asserts its own fixture" this repo is trying to retire.

**Had it been open: MERGE-WITH-NOTE**, the note being the two corrected budget
numbers and the missing behavioural test for `canAttribute`. As merged: the code
is right, the claims around it were not measured at the head.

---

## #1195 — HOLD

**Claim vs code.** The wiring is real and correctly placed:

- `tools/ci/run_qt_tests.sh` at the head: build target list `:245-248`, `QTESTS`
  `:251-252`, staleness inputs `:268-270` (`FileManagerBackend.{cpp,h}`,
  `tests/FileManagerBackendTest.cpp`), `ctest -R` `:283-284`, `CTEST_NAMES`
  `:300-301`, the **closed registration set** `:302-309` (compares `ctest -N`
  against `CTEST_NAMES`, `die` on any difference), `Totals:` floor 2 → 3 `:390`.
- `prototype/classic/CMakeLists.txt` at the head registers all three
  (`add_test` at `:75`, `:96`, `:115`); the workflow builds the whole tree
  (`.github/workflows/classic-qt.yml:136`) and then calls the script with
  `--no-configure --no-build --require-toolchain` (`:188-192`), so wiring the
  script does wire CI. The body's claim about `.github/` is true.
- Counts verified: `test_classic_file_manager_intent` 19, `test_c100_qt_workflow_cache`
  14, `test_c100_build_lock` 38 = 71.

**Gate check.** Nothing weakened; the registration-set closure is a genuine new
ratchet and its negative control (a fourth `add_test` in the worktree) is the
right kind of proof.

**Why HOLD.** Two facts about the merge target:

1. **The audit table is already false at trunk.** The body says "Totals: **3
   registered / 2 executed / 1 orphan**". At `45f17c87`, `run_qt_tests.sh:242`
   builds `canopy-dock-refusal-text-test` and `:277`/`:287-288` run it. Trunk is
   **4 registered / 3 executed / 1 orphan**. The PR is based on `d329855d`
   (merge-base; **284 commits behind**), before that landed.
2. **The merge conflicts in the one file that decides which tests run.**
   `git merge-tree` returns rc 1 with three stages on `tools/ci/run_qt_tests.sh`.
   The PR's closed-set check would then compare trunk's four registered names
   against its three wired names — fail closed, good — but the resolution that
   makes it green can just as easily be "take the PR's side", which **silently
   drops `canopy-dock-refusal-text-test` from both `-R` and `CTEST_NAMES`** and
   un-executes a test that runs today. That is the exact defect class this PR
   exists to close, reintroduced by its own resolution.

**Required before merge:** rebase onto `45f17c87`+ and extend the audit table,
`QTESTS`, the `-R` filter and `CTEST_NAMES` to four (keeping the closure), with
the body's totals changed from "3 registered / 2 executed / 1 orphan" and "5
compiled test binaries / 4 executed / 1 orphan" to the target's numbers.

**Blast radius.** CI only in the good case; in the bad case (resolution above)
the SafeUriOpen/refusal-sentence gate narrows without any check going red.

---

## #1194 — MERGE-WITH-NOTE

One added file, `docs/evidence/orphan-gates-20261206.md` (234 lines, matches
+234/−0), no code, no workflow, no pin. Merges clean (rc 0). It does not wire,
delete or rename a gate, as it says. Spot-checked: the O1/O2 rows name real
paths, and the counts are presented with the command behind them
(`python tools/doctor.py --json`).

What I did **not** do: re-run `tools/doctor.py` and re-derive 14 / 26 / 6. The
document's own admission that the doctor counts a *reference* as enforcement is
the reason it hand-checked; I would need the same hand pass to falsify it. The
cost of a wrong count here is a wrong sentence in an evidence file, not a
broken dock.

**Note for the merge record:** the "6 executed by nothing" list is the input the
next three PRs (#1195 among them) act on; if any of the six is wired before this
lands, the count moves and the file should be re-read at merge time.

---

## #1196 — MERGE-WITH-NOTE

One file, `docs/ACCEPTANCE_RUNBOOK.md` (+252/−0), merges clean (rc 0). The four
sections the body promises are present: the per-round coordinate derivation
(with the one-pixel drift hazard stated), the `launch_window=pending` reading,
the `pass=7 refused=1` verdict and its three refusal sentences, and the
fresh-process `Ctrl+Alt+S` / `kcm_networkmanagement` rule. `grep` finds the
`pending poll_ms=2000`, `unattributable`, the eight tile centres and
`kcm_networkmanagement` text in the blob.

**The defect is in the body, and it is the exact one this document refuses.**
It says "Full head: `3affaa473da6a4e7dfd14aeaa78c2ff2b84826da`". The PR head is
`c56dc7359ecb6265884d7a130f3504dbebeb32f9`; `3affaa47` is an ancestor, and the
runbook blob **changed** after it (`git diff 3affaa47 c56dc735 -- docs/ACCEPTANCE_RUNBOOK.md`
→ 3+/2−, the fresh-process sentence reworded and bolded). So the 46-test
`test_c100_runbook_flags` result is reported against bytes the PR does not ship.
The change is emphasis, not meaning, so I do not read this as a false claim —
but #1189 lists "names a head that is not the merged head" as a correction it
had to make for #1173 and #1178, and this body repeats it.

**Required before merge (one edit):** replace the head line with
`c56dc735…` and re-run `tests.test_c100_runbook_flags` there (it audits the flag
inventory, which the reworded sentence does not touch — expected to stay 46).

Blast radius: documentation only; no code, no pin, no workflow.

---

## #1197 — HOLD for the base, code signed

This is the strongest change in the queue: it is the only one whose risky path I
could falsify, and it survived.

**Claim vs code** (`rust/canopy-launch-capi/src/capi.rs` at `9587b469`):

| body claim | code |
|---|---|
| body runs under `catch_unwind` | `:180-186` — `catch_unwind(AssertUnwindSafe(|| decide_body(...)))`, `Err(payload) => fail_closed(...)` |
| fail-closed shape `rc=-1`, `out={-1,"invalid"}`, never 0 | `:105` `fail_closed` → `:44-49` `invalid_refusal()`; returns `-1` |
| both out-parameters overwritten | `:110-124` — `*out = invalid_refusal()`, and `*id_out = 0` when `id_cap > 0` |
| payload text in `canopy_launch_last_error()`, 512 B, NUL, thread-local | `:77-100` `record_panic` (`LAST_ERROR_CAP = 512`, stops before the cap, pushes NUL), `:135-143` the accessor, `:52` the `thread_local!` |
| recorder cannot panic | `:77-100` — `try_with`, `try_borrow_mut`, no indexing except `slot.push/Mut`, no `unwrap` |
| injection is `#[cfg(test)]` only | `:298-330` — whole `mod injected` is `#[cfg(test)]` |

`canopy_launch_decide` is **not** the only export any more (`canopy_launch_last_error`
at `:135`), which the body's sentence "the only exported entry point" glosses;
the accessor cannot panic, so the guarantee is intact, but the sentence should
say "the only entry point that decides".

**The risky part, executed by me.**
1. `cargo test --locked` in `rust/canopy-launch-capi` at `9587b469` →
   `5 passed; 0 failed` (2.02 s), including
   `control_a_panic_without_the_guard_aborts_the_child`.
2. **Mutation control**: in a scratch copy of the crate with
   `catch_unwind` replaced by a direct `decide_body(...)` call, the same tests
   **abort the test process**:
   `thread caused non-unwinding panic. aborting.` and
   `exit code: 0xc0000409, STATUS_STACK_BUFFER_OVERRUN`. So the guard is what
   makes the tests pass; they are not asserting the absence of a condition they
   never create.
3. **Child process, not the runner**: `:458-459` re-executes
   `std::env::current_exe()` with `CANOPY_CAPI_UNGUARDED_CHILD=1` and the test
   name, then asserts on the child's stdout/stderr/exit (`:475-495`): before-marker
   present, after-marker absent, non-success exit, panic text on stderr. A panic
   in the runner would have killed the suite; it cannot.
4. No `panic = "abort"` anywhere in `rust/canopy-launch-capi/Cargo.toml`
   (only `overflow-checks = true`), so `catch_unwind` is effective in release.

**Why HOLD, and it is not the code.** `#1185` — this PR's base — is **MERGED**,
and `45f17c87` already carries the crate. The PR is still based on
`spike/rust-launch-cmake-optin-20261206` at `04c6bba8`, so merging it into
integration is `add/add` on all five files (`git merge-tree` rc 1). A merge here
would land a conflict resolution nobody reviewed, in the file whose whole job is
to be the last line of defence.

**Required:** retarget the base to `integration/canopy-plasma6-20261127`, rebase
(one commit), re-run `cargo test --locked`, and re-state the head. Then it is a
MERGE; I would sign "a panic in this crate can no longer abort the shell, and
the control proves the old behaviour in a child process".

**Blast radius.** None today: `CANOPY_RUST_LAUNCH` is OFF, `canopy-classic-spike`
does not link the staticlib, and `main.cpp` still drives `SystemAppLauncher`.
The user-visible failure this prevents — a dock click killing the shell — is
future. **Gate gap the body admits and I confirmed:** none of the 5 tests run in
CI; `rust/canopy-launch-capi` is its own workspace root and
`.github/workflows/rust.yml` runs the shared workspace only. Given today's theme
(#1195, #1194: tests nothing executes), the guard's regression coverage is
hand-run only.

---

## #1192 — HOLD (rebase + re-pin)

**Claim vs code** (`prototype/classic/main.cpp` at `db9c9c98`, +238 lines):

- `:6936` `class HostPanelWarmer`; `:6954-6962` `arm()` connects to
  `QQuickWindow::frameSwapped` (`:6957`) with `Qt::SingleShotConnection` and
  schedules the first step `firstDelayMs` later — so nothing is built before the
  first presented frame, as claimed.
- `:6995-7032` `step()`: `entry.panel->built()` → logs
  `CANOPY_HOST_PANEL_ALREADY_BUILT` and constructs nothing; `m_userActive &&
  !postponed` → postpone once (`CANOPY_HOST_PANEL_WARM_POSTPONED`); `m_userActive`
  on the second look → `CANOPY_HOST_PANEL_WARM_LEFT_LAZY`; otherwise
  `entry.panel->get()` (`:7014`) between two stage marks, then `schedule(m_gapMs, false)`.
- `:8102` the single `arm()` call site; `LazyHostPanel::get()` remains the only
  build site (`built()` at `:6543`), so an open that wins the race builds once.
- `:6978-6994` the event filter covers `KeyPress`, `MouseButtonPress`, `Wheel`,
  `TouchBegin` — the four the body names.

**Does the warm-up remove the cost or move it?** It moves it, and the body says
so twice: "A build does **not** fit a 16 ms idle budget: 23-31 ms of GUI thread
… it is 2 frames, not 1", and "the residual first-visible cost with a warm panel
(~20 ms settings, ~113 ms quick controls) is the first *render* of the document,
not its construction." The measurement table is same-cycle paired deltas with
the host load (91-100 % CPU) stated, and `frame.first` is declared unresolvable
rather than reported. That is the right shape for this host.

**Budget:** 95,730 / 10,527 / 597 modules — matches the body's
"95,730 / 95,884 code lines, 10,527 / 10,630 methods" **exactly**.

**Why HOLD.** #1193 merged and moved the same two pin lines. `git merge-tree`
conflicts in `tests/test_c100_dock_intent_wiring.py` (`MAIN_CPP_SHA256` +
`MAIN_CPP_GIT_BLOB`) and `tests/test_native_display_response.py`
(`MERGED_SHA256`). `main.cpp` itself auto-merges, so **neither side's digest
describes the merged bytes**: #1193's pin is `33863ca3…` for the pre-warmer
file, #1192's is its own file without the launch-line change. Either resolution
is a wrong pin, and the only correct one is a re-measure of the merged
`main.cpp`.

**Required:** rebase onto `45f17c87`+, re-pin `MAIN_CPP_SHA256` /
`MAIN_CPP_GIT_BLOB` / `MERGED_SHA256` from the merged file (`tools/qa/pin_refresh.py`
or by hand with the digest in the comment), and re-state the head. Then MERGE.
A resolution that keeps either existing digest must be rejected even if the
suite is green for one run.

**Blast radius.** Settings dock click (biggest win: build 30.5 → 4.5 ms), quick
controls open (38 ms of build saved at 800 ms, **not** at 200 ms — body states
it), and the first second of an idle window (23-31 ms GUI-thread block per panel
moved off the frame and off the keystroke). Tests at that layer:
`tests/test_classic_lazy_host_panels.py` — 9 methods, 4 compiled fixtures
(quick controls, its shortcut, the dock Settings tile, open-wins-once,
quiet-window warms both); 99.2 s locally. Nothing asserts the *render* cost the
body says remains — correctly, since it is unchanged.

---

## #1189 — MERGE-WITH-NOTE

Doc-only, one file (`docs/MERGE_LEDGER.md`), merges clean (rc 0). The two
numbers that a reader would act on reproduce exactly:

- `git log --first-parent --oneline 2793fc7f..05686fef | wc -l` → **15**;
- `collect_suite_cost` at `29dc335e` → **95,868 / 95,884** lines,
  **10,524 / 10,630** methods, **596** modules, **16** lines of slack — the same
  four numbers the body prints, including "16 lines of slack, not the ~125 in the
  hand-off".

The 15 individual rows were not re-derived against `git show --stat` by me; the
document's own history is that rows drift (it lists six corrections to earlier
rows), so a row is a claim to re-read, not a number to trust. Note that
#1193's merge (`45f17c87`) makes this ledger one merge behind the tip at the
moment it is read — expected for a ledger, worth saying in the merge record.

---

## #1198 — HOLD (budget), design otherwise sound

**The finding, with the repo's own gate.** At `c5c8e469`, in a tree extracted
from that commit:

```
python -m unittest tests.test_c100_suite_duration_budget.RepositorySuiteBudgetTests
FAILED (failures=1)
code lines: 95993 > budget 95884 (over by 109); largest modules:
test_c100_quick_controls_host_status.py (1042), test_c100_merge_train.py (1015),
test_classic_quick_controls_state.py (986), test_lacos_source_health_executor.py (820),
test_c100_dock_activation_actions.py (790)
```

600 modules (trunk 597 + the three new ones). The branch adds **287 code lines**
of tests against **178** lines of slack; the ceiling was set at 1.05× the
2026-12-05 measurement precisely "so the next increment is 10 %, not 50 %". The
body says "this branch adds one tool file and three test modules" and prints
`SHAPE PASS` — which is `--shape-only` and, per `AGENTS.md`, "never as evidence a
PR can merge". It never states a `collect_suite_cost` number. A reviewer reading
only the checkmarks would not learn that the branch is over its own ceiling.

**Required:** either reclaim ≥109 code lines (the queue already has #1200 doing
this kind of work) and state the measured `collect_suite_cost` at the new head,
or move `BASELINE_CODE_LINES` **with a measurement and a sentence saying so** —
not by widening the allowance to absorb this PR, which the constant's own
comment forbids.

**Design, for the record** (`tools/qt_smoke.py` at the head):

- `READY_MARKER = b"CANOPY_CLASSIC_WINDOW_READY"` (`:8`) is really printed by the
  product at `prototype/classic/main.cpp:7721`, and CI already runs this tool
  (`.github/workflows/classic-qt.yml:443`), so the success path has a real user.
- `observe_startup` (`:110-140`) polls with a 12 s deadline and 50 ms interval;
  `_stderr_pump` (`:64-100`) uses `os.read` on a non-blocking fd, with the
  Windows `select()`-on-a-pipe limitation named in the docstring and in the body.
- **Timeout moved 5 s → 12 s.** That is a widening of the *time* bound, but the
  assertion changed with it: before, "alive after 5 s" passed; now the product
  must print `READY` before 12 s, and `StartupTimeout` names the missing marker.
  `liveness_seconds` defaults to 0, which *removes* the 5 s liveness soak — the
  body says so ("no fixed window is waited out"). Net: a stronger readiness
  assertion and a weaker liveness one, stated rather than hidden. I would not
  call that a weakened gate; I would call it a trade a reader must know about,
  and the body tells them.
- Only the failure path is demonstrated end to end in the body (against
  `python.exe`); the success path is exercised by CI, which is where a broken
  marker would show up.

**Blast radius.** CI smoke only. A slow host now fails at 12 s instead of passing
at 5 s, and a build that never prints `READY` on an unusual backend turns the job
red where it used to go green — which is the point, but it is also the first
thing to check if the Qt job starts failing after merge.

---

## What this review did not do

- No `tools/doctor.py` re-run, so #1194's 14 / 26 / 6 counts are unverified.
- No re-derivation of #1189's 15 individual ledger rows.
- No compiled Qt build or guest run: the dock, panel and smoke behaviour was
  read, not observed. #1193's own body says the guest re-run is pending, and this
  review did not supply it.
- `tools/qa/pin_audit.py check` was not re-run per head; every pin statement
  above comes from reading which digests each diff moved, not from the audit.
- Nothing was merged, no PR was commented on, no branch was modified.

## Reproduce the budget table

```python
# measure_budget.py (reviewer scratch, not committed): extract tests/ per head,
# import that head's own tests/test_c100_suite_duration_budget.py, measure.
import importlib.util, subprocess, sys, tarfile, io
from pathlib import Path
REPO = Path(r"C:/Users/X1/Projects/Canopy")
def cost(sha, dest):
    dest.mkdir(parents=True, exist_ok=True)
    blob = subprocess.run(["git","-C",str(REPO),"archive",sha,"tests"],
                          capture_output=True, check=True).stdout
    tarfile.open(fileobj=io.BytesIO(blob)).extractall(dest)
    spec = importlib.util.spec_from_file_location(
        "b", dest/"tests"/"test_c100_suite_duration_budget.py")
    mod = importlib.util.module_from_spec(spec); sys.modules["b"] = mod
    spec.loader.exec_module(mod)
    c = mod.collect_suite_cost(dest)
    return (c.total_code_lines, mod.MAX_CODE_LINES,
            c.total_test_methods, mod.MAX_TEST_METHODS, len(c.modules),
            mod.budget_violations(c))
```
