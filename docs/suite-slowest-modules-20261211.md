# Slowest test modules by seconds — audit 2026-12-11

**Question.** Which test modules actually consume the suite's wall-clock
seconds, why, and how many of those seconds are addressable without touching
any ceiling or deleting any assertion?

**Answer in one line.** The two lists everyone optimizes by size are nearly
disjoint from the list that costs time: the top 8 modules by recorded seconds
sum to **2,012.10 s — 51.0% of the 3,946.65 s recorded total and 132% of the
entire 1,546.65 s excess over the 2,400 s serial ceiling** — while the largest
modules by code lines cost almost nothing. The top-8 cost is dominated by
per-test fixture rebuilds (git repo / worktree / bash-harness / PNG-pack
constructions) and by sleeping on purpose; only about **585 s (38%) of the
excess is addressable by safe, assertion-preserving changes**, and the rest
buys up budget that no test-local cut can pay for.

This is an audit-only change: no test, ceiling, or timings file is modified.
One safe trivial cut was considered and rejected (Section 6).

## 1. Method and sources

* Recorded seconds: `tools/ci/module_timings.json` — 590 stem entries,
  sum **3,946.65 s** (verified by summing the file in this worktree).
  Per `docs/SUITE_BUDGET_INSTRUMENT.md` and `tools/ci/measure_module_timings.py`
  the values are import + `loadTestsFromModule` + run, minimum of passing
  runs, measured on a loaded Windows host (2026-12-06, see
  `docs/evidence/module-timings-20261206.md`). They are a ranking instrument,
  not a per-module assertion.
* Code lines / test methods: `collect_suite_cost()` from
  `tests/test_c100_suite_duration_budget.py` over `tests/*.py` (659 files at
  this tip: 98,706 code lines, 10,595 test methods; ceilings 99,638 / 10,732,
  so the structural budget passes with 932 lines / 137 methods of headroom —
  ceilings are **not** touched anywhere in this audit).
* Serial ceiling: `MAX_SERIAL_SECONDS = 2,400.0`
  (`tests/test_c100_suite_duration_budget.py:117`). Excess =
  3,946.65 − 2,400 = **1,546.65 s**.
* Single-module spot timing (Section 4): one named module only, run singly in
  this worktree. No full suite, no VM (per standing rules).
* Local environment note: `onlyone.sh` was **not found** on this host
  (`command -v onlyone.sh` empty; absent from the repo). Per the agent
  workflow rule, the single-module run below is therefore recorded as a
  *local spot check*, not a gated measurement, and no production test edit
  depends on it.

## 2. The trap: "slowest modules" that ranks by code lines

`budget_violations()` in `tests/test_c100_suite_duration_budget.py:357-362`
reports, when the measured serial cost exceeds the ceiling:

```
measured suite cost: {measured:.0f}s serial-equivalent > budget {budget:.0f}s; slowest modules: {_top(cost.modules, 'code_lines')}
```

`_top()` (line 322) sorts by the named attribute — here `code_lines` — so the
message labelled "slowest modules" actually names the five **largest** modules
by AST statement count. Verified prior finding: **true**.

Two further wiring facts make the seconds list invisible to everyone who
reads the gate output:

1. The budget module reads `tools/ci/suite_timings.json`
   (`TIMINGS_RELPATH`, line 51). That file **does not exist** in the tree, so
   at this tip `collect_suite_cost()` reports `timing_coverage = 0`,
   `measured_serial_seconds = None`, and only an estimate
   (10,595 methods × 0.26 s = 2,754.7 s). The file that does exist and is
   committed is `tools/ci/module_timings.json`, keyed by module **stem**
   (`test_c100_land_step`), which the budget reader also would not match
   (it looks up `test_c100_land_step.py`). `docs/SUITE_BUDGET_INSTRUMENT.md`
   (§"Two writers") and the prepared-but-unapplied patch
   `docs/evidence/suite-budget-duration-arm-20261210.patch` describe exactly
   this gap and the owner decision it waits on (re-baseline the ceiling vs
   report-only). This audit does not apply that patch — it is explicitly
   gated on an owner ceiling decision, and "NEVER touch ceilings" binds here.
2. The actual seconds consumer that *is* wired up is the shard balancer:
   `tools/check_foundation.py:1505` (`estimated_timings`) reads
   `module_timings.json` and balances shards by it. So the runner knows the
   seconds ranking; the budget message mislabels it. Anyone acting on the
   "slowest modules" line optimizes the wrong modules.

## 3. Ranking by seconds (top 12) vs ranking by code lines

All seconds below are the recorded values from `tools/ci/module_timings.json`.
Lines/methods are this tip's AST counts. "% of total" is of 3,946.65 s.

| # by seconds | Module (stem) | Recorded s | % of total | Code lines | Test methods | Rank by code lines |
|---|---|---|---|---|---|---|
| 1 | test_c100_train_stacked_admission | 374.49 | 9.5% | 478 | 30 | 17 |
| 2 | test_c100_acceptance_script_contract_capture | 357.83 | 9.1% | 157 | 18 | 235 |
| 3 | test_five_dock_centering_pack | 257.85 | 6.5% | 103 | 9 | 353 |
| 4 | test_c100_subprocess_tree_bound | 250.66 | 6.4% | 564 | 27 | 8 |
| 5 | test_classic_build_gate | 244.63 | 6.2% | 2 | 0 | 655 |
| 6 | test_c100_guest_click_round | 183.65 | 4.7% | 571 | 55 | 7 |
| 7 | test_worktree_reclaim | 180.53 | 4.6% | 323 | 28 | 67 |
| 8 | test_c100_land_step | 162.46 | 4.1% | 559 | 53 | 9 |
| 9 | test_c100_rust_status_install | 158.62 | 4.0% | 339 | 35 | 61 |
| 10 | test_c100_guest_click_sequence | 76.73 | 2.0% | 448 | 55 | 21 |
| 11 | test_c100_acceptance_bundle | 75.04 | 2.0% | 382 | 52 | 40 |
| 12 | test_c100_dock_icon_size_gate | 74.11 | 1.9% | 296 | 21 | 76 |

Top 8 sum to **2,012.10 s**; top 12 sum to **2,396.59 s** (60.7%).

### Reconciliation with the code-lines list

**Small-but-slow** (seconds rank ≫ lines rank — the real problem):

* `test_classic_build_gate` — 2 counted lines, 0 methods, **244.63 s**.
  It is a 13-line re-export shim:
  `tests/test_classic_build_gate.py` imports `PinContractTests` once from
  `tools/build/tests/test_classic_build_gate.py`. The AST counter prices the
  shim; the recorded seconds price the imported suite. Note the siblings
  `test_classic_build_gate_green` / `_negative` / `_split` have **no entry**
  in `module_timings.json` at all (only the shim is listed), so the suite was
  split into three discovery modules (commit a5e83218) but the timings table
  was never re-measured after the split. This row is therefore **stale in
  both directions**: it overstates the shim and understates the siblings'
  true combined cost, none of which the balancer can see. NOT RUN reason for
  re-measuring any of the three: the gate's timing refresh is a separate
  cadence (`tools/ci/measure_module_timings.py`); claiming fresh numbers here
  without running them would be fabrication.
* `test_five_dock_centering_pack` — 103 lines, 9 methods, #353 by lines,
  **257.85 s** (250 s per 100 lines — the worst real rate in the table).
* `test_c100_acceptance_script_contract_capture` — 157 lines, 18 methods,
  #235 by lines, **357.83 s** (228 s per 100 lines).

**Big-but-fast** (lines rank ≪ seconds rank — folding these saves ~0 s):

| Module | Code lines (rank) | Methods | Recorded s |
|---|---|---|---|
| test_c100_quick_controls_host_status | 870 (#1) | 113 | 8.27 |
| test_c100_dock_activation_actions | 761 (#2) | 101 | 3.04 |
| test_c100_merge_train | 687 (#4) | 75 | 0.87 |
| test_c100_preferences_store | 611 (#6) | 74 | 1.93 |
| test_c100_runbook_flags | 550 (#10) | 46 | 1.67 |
| test_c100_shellpack_installer | 532 (#12) | 50 | 5.73 |
| test_c100_shell_host_lifecycle | 500 (#14) | 50 | 0.20 |
| test_c100_overlay_arbitration | 486 (#15) | 32 | 0.60 |

These are the modules the budget's "slowest modules" line names. Their
combined recorded cost is ~21 s. The two genuine overlaps — modules that are
both large and slow — are `test_c100_subprocess_tree_bound` (#8 lines,
250.66 s), `test_c100_guest_click_round` (#7, 183.65 s) and
`test_c100_land_step` (#9, 162.46 s); even there, the seconds come from
process behaviour, not line count (Section 5).

**Conclusion of the reconciliation:** code lines predict seconds almost not
at all in this suite (Spearman-style eyeball: the #1-by-lines module ranks
hundreds of places down by seconds; the #5-by-seconds module is #655 by
lines). Any reclaim plan aimed at the code-lines list is aiming at ~21 s of
a 3,946.65 s problem.

## 4. Spot timing (one representative module, singly)

`test_five_dock_centering_pack` was chosen because it is #3 by seconds, has
only 9 test methods (cheapest possible full-module confirmation), and its
cost mechanism is fully visible in source (Section 5.3).

* Command: `time python -m unittest tests.test_five_dock_centering_pack`
  in this worktree (never the full suite; no VM).
* Result: **Ran 9 tests in 87.636 s — OK** (wall 87.9 s), against a recorded
  257.85 s.
* Interpretation: same order of magnitude (tens-to-hundreds of seconds for a
  9-test, 103-line module), ~3× faster than the recorded value on this host
  state. The recorded table is a loaded-host minimum-of-passes, so a 2–3×
  local/host difference is expected and does not change the ranking: even at
  87.6 s this module alone would still sit inside the top ~10. Per standing
  rules this is reported as a local spot check (`onlyone.sh` absent, see
  Section 1), not a gated measurement; no other top-8 module was timed, to
  keep total local run time bounded — the remaining seven are profiled from
  source (Section 5) and their NOT RUN reason is stated there.

## 5. Why the top 8 are slow (call-site evidence)

### 5.1 test_c100_train_stacked_admission — 374.49 s, 30 tests

Mechanism: **per-test git fixture rebuilds.** `TempRepoTest.setUp`
(line 332) creates a fresh temp dir, and 21 tests construct
`StackFixture(self.tmp)` (line 303) — each one runs `FixtureRepo.__init__`
(`git init`, config, two writes, `commit` = `add -A` + `commit`, i.e. 3+
`git` subprocesses) and then three branch/commit cycles (parent, child,
independent: each `checkout -q -B` + writes + `commit` = 3 more subprocesses,
plus `head()` rev-parse calls). That is roughly a dozen `git` process
spawns per test before the probe under test (`GitStackProbe`) issues its own
`rev-list`/`diff` calls through the same `subprocess.run` wrapper
(line 91-98, `timeout=120`). One test additionally does a real
`git clone --depth 1` (line 406). No sleeps.

Addressable: high. The fixture repos are write-once/read-many within a test;
a once-per-class template (the pattern already used by #7 and #8 below) with
per-test copy would remove most reinitialisation. Estimated saving
**~220 s**. Risk: medium — copies must not share `.git` state across tests
that merge/move refs (the FixtureClient really merges, line ~150); needs the
row-independence mutation proof the workflow requires for folds.

### 5.2 test_c100_acceptance_script_contract_capture — 357.83 s, 18 tests

Mechanism: **repeated full bash harness executions.** `setUpClass`
(line 29) runs one real capture (`CaptureFixture.run()` →
`tests/acceptance_script_contract_support.py:365`, a guarded
`bash capture_classic_acceptance.sh` against stub binaries; its own docstring
notes "several hundred process spawns"). Every mutation test then
`_copy_out()` (line 48, full `shutil.copytree` of the capture tree) and runs
`bash --verify` all over again (`_run_verify`, support line 381) — 8 verify
invocations plus 8 mutation-refusal runs across the class. Each verify
re-hashes eight screenshots and re-checks the manifest in bash. No sleeps;
the cost is bash process-spawn count on the Windows host.

Addressable: medium. The verify step is the product logic under test and
cannot be stubbed out without weakening the contract; but the copytree per
mutation and the double-verify in `test_verify_accepts_an_explicit_manifest_path`
are pure overhead. Estimated saving **~90 s**. Risk: medium-high — `--verify`
is the contract; any caching must preserve "verify reached no ssh/VBoxManage"
assertions.

### 5.3 test_five_dock_centering_pack — 257.85 s recorded, 87.6 s local, 9 tests

Mechanism: **per-test PNG-pack rebuilds and full-pack pixel digests.**
`V3PackNormalizedIdentityTests.setUp` (line 25) rebuilds **three complete
15-file v3 packs per test** (reference, candidate, approved-art copy):
`make_v3_pack` (`tests/five_dock_centering_support.py:44`) renders 5 icons ×
3 densities (192/384/576 px) of raw RGBA + `zlib.compress` per file, and
`lf_approved_art` copies the real approved-art tree. Then
`normalized_pack_digest` (`tools/check_five_dock_centering.py:281`) decodes
all 15 PNGs and rounds **every pixel channel in a Python loop**
(lines 289-293) — measured locally at **3.95 s per digest call**; the class
calls it ~6 times, plus `compare_pack_pixels` (line 302, up to 10 calls;
fast when blobs are byte-identical, a full decode+compare loop otherwise)
and `verify_v3_pack_identity` (line 354, which itself runs two digests + a
compare). Local micro-check: building two packs took 0.16 s and one compare
0.04 s — the digest's per-pixel Python loop is the cost, multiplied by
per-test setUp rebuilds. No sleeps, no subprocesses.

Addressable: high, and the cleanest win in the table. (a) Cache the
reference/approved packs at class level (they never change within a test);
(b) vectorize or early-exit `normalized_pack_digest` (e.g. hash identical
blobs directly; the loop only needs to run when bytes differ). Estimated
saving **~150 s** at recorded scale (~55 s at local scale, keeping the
~3× host ratio). Risk: low-medium — (a) is fixture plumbing only; (b) touches
a gate tool's digest, so it needs byte-identical-output proofs (same digest
for all packs in the suite) before landing.

### 5.4 test_c100_subprocess_tree_bound — 250.66 s, 27 tests

Mechanism: **deliberate sleeps and timed-out process trees — by design.**
This module proves that the stdlib's `subprocess.run(timeout=)` leaks/hangs
on process trees. Nearly every `ProcessTreeControlTests` test waits out a
real bound: `TREE_BOUND_SECONDS = 2` (line 102) per killed-tree run, with
retry loops (`run_old_bound_until_a_leak_exists`, up to several attempts ×
2 s + 10 s pid-poll deadlines at 0.05 s sleeps, lines ~965-990),
`wait_for_beat_change` with a 60 s hang ceiling (line ~998), fixed
`time.sleep(0.4)` / `time.sleep(0.6)` heartbeat checks (lines 1028, 1110),
and one test that intentionally runs the old bound to its
`DRIVER_BOUND_SECONDS = 25` outer timeout (line 106) to prove the hang.
The AST-scanning half (`TreeSpawningContractTests`, line 598) is cheap.

Addressable: low. The 2 s bound is the phenomenon under test; shortening it
risks flaky "grandchild never started" failures on loaded hosts (the retry
logic exists precisely because the 2 s bound can expire before bash forks).
Estimated saving **~20 s** (trimming retry ceilings / the 25 s driver bound
only with loaded-host evidence). Risk: high — flakiness directly attacks the
module's purpose. **Recommendation: leave alone; classify as inherent.**

### 5.5 test_classic_build_gate — 244.63 s recorded (stale), 7 tests via shim

Mechanism: **misattributed.** The shim's 7 `PinContractTests` each call
`gate.make_bundle()` (`tools/qa/classic_build_gate.py:384`), which renders
three full screenshots (1920×1080, 1200×750, 760×500) via a per-row Python
`make_png` loop (line 372) plus manifest hashing, and two tests spawn real
`sys.executable` subprocesses (`classic_build_gate.py verify`, ~90 s timeouts).
But the recorded 244.63 s predates the three-way split (a5e83218): the
expensive groups (`GreenTests`, `NegativeControlTests`) now live in
`tests/test_classic_build_gate_green.py` / `_negative.py`, which have **no
timings rows**, while the whole pre-split cost still sits on the shim's row.
True current cost: NOT MEASURED (only the shim was spot-listed; timing the
siblings singly was out of scope for this audit — see NOT RUN below).

Addressable: unknown until re-measured. The §3 fix is bookkeeping, not speed:
re-time all four rows and move the seconds to the modules that run them.
Estimated saving **0 s claimed** (any number would be invented). Risk: none
to tests; the risk is to shard balance, which currently under-prices two
modules and over-prices one.

### 5.6 test_c100_guest_click_round — 183.65 s, 55 tests

Mechanism: **bash harness executions per test.** `Harness.run()`
(line ~388) invokes `run_bounded([BASH, SCRIPT, ...], 120)` — 17 call sites,
each spinning up a fresh stub-guest PATH environment (`Harness.__init__`
writes 6 stub executables + state files per test) and running the real
guest-click bash script end-to-end (6 tiles × xdotool/wmctrl/import/pkill
stubs), with `--poll-sleep 0` already set by the tests (lines 964-1065) so
the polls themselves don't sleep. The remaining cost is bash + stub process
spawns × ~17 runs, on the Windows host where each spawn is dear. The 46
pure-parsing tests (ScriptShape/Geometry/SliceClassification…) are cheap.

Addressable: medium. The `RoundTests` (5 runs) and `DryRunTests` (4 runs)
each rebuild the full stub environment; a class-level harness template
(read-only stubs + per-test state dir) would cut fixture-build time, but the
script-under-test runs themselves (~9 full rounds) are the contract.
Estimated saving **~60 s**. Risk: medium — stub state (windows/clicks/log
files) is per-test mutable by design; sharing it would corrupt rows.

### 5.7 test_worktree_reclaim — 180.53 s, 28 tests

Mechanism: **git worktree fixture builds, already templated once — now
copying.** `_template()` (line 48) builds the fixture repo once per process
(~60 git invocations, per its docstring), and `_materialise()` (line 159)
`copytree`s it per test and `_repoint`s every absolute worktree link.
`PlanTest.setUpClass` (line 261) pays this once; `ApplyTest` (line 370)
pays `setUp` per test × 9 tests, each followed by real
`git worktree add/remove/lock` operations (`Fixture.git`, line 173, via
`run_required` with 120 s bounds). On Windows, `copytree` + repoint + git
worktree surgery is the cost; there are no sleeps.

Addressable: medium. The template already exists; the remaining cost is
per-test copy+repoint and the apply operations themselves (the behaviour
under test). Estimated saving **~45 s** (e.g. avoiding repoint rewrites for
read-only PlanTest rows). Risk: medium — `_repoint` correctness is
load-bearing (a stale link makes a later test operate on the template).

### 5.8 test_c100_land_step — 162.46 s, 53 tests

Mechanism: **per-test repo copies from a cached template, plus real git.**
`FixtureCase.setUp` (line 409) constructs `Fixture(self.dir)` per test:
`shutil.copytree(_template(), ...)` (line 220) + `git remote set-url`
(line 221) + `rev-parse`, where `_template()` (line 193) is built once per
process (bare origin + work clone + two commits + push). `ReadOnlyCase`
(line 448) shares one class fixture, but the writing classes
(`RewriteTests`, `StalePlanTests`, `SyncStepTests`, `RefreshStepTests`,
`CommandLineTests`) each copy per test, and then run real branch/commit/push
sequences through the bounded `git()` helper (line 177). No sleeps.

Addressable: medium-low. Copytree of a small repo is already the fast path
(this module was presumably templated for exactly this reason); the residue
is git subprocess count in the step execution itself. Estimated saving
**~35 s**. Risk: medium — same template-sharing hazards as #7, plus
`FixtureCase` tests mutate the copied repo's refs.

## 6. The one-safe-trivial-cut decision: NONE taken

Rule: at most one safe trivial cut, separate commit, before/after timing.
Candidates examined:

1. **Wire `module_timings.json` into the budget reader + fix the
   "slowest modules" label** (the prepared patch in
   `docs/evidence/suite-budget-duration-arm-20261210.patch`). Rejected as a
   "trivial cut": (a) it saves **0 wall seconds** — it is reporting wiring;
   (b) the patch's own comments mark enforcement as an **owner decision**
   (the measured 3,946.7 s is 64% over the 2,400 s ceiling, so flipping
   enforcement reds every tree, including this PR's CI) and the standing
   rule here is NEVER touch ceilings; (c) it is a multi-hunk change to a
   gate module with new tests, not a trivial cut. It remains in
   `docs/evidence/` ready for the owner.
2. **`test_classic_build_gate` timings bookkeeping** (move the stale row to
   the split siblings). Rejected: the true sibling costs are NOT MEASURED;
   writing numbers without running the modules would violate the
   proof-not-claims rule. Needs a `measure_module_timings.py` pass first.
3. **Class-level pack caching in `test_five_dock_centering_pack`** (§5.3a).
   Genuinely safe-looking (reference/approved packs are read-only), and the
   local module timing above gives a usable before-number (87.636 s). But
   "before/after timing" on this host (no `onlyone.sh`, shared loaded host)
   cannot certify the delta to audit standard, and the change touches a
   gate-fixture `setUp` whose per-test isolation is part of the RED/GREEN
   control design (each test proves identity from a fresh build). Without a
   second confirming run, landing it on one noisy timing would be exactly
   the unmeasured-claim failure mode this audit exists to correct.
   **Deferred to a follow-up PR with a proper before/after pair.**

Therefore: **audit only, no cut.** NOT RUN reasons, consolidated:

* `test_classic_build_gate_green` / `_negative` / `_split` timings — NOT RUN:
  no `module_timings.json` rows exist post-split; measuring them requires a
  sanctioned `measure_module_timings.py` pass, not a spot `time` (the gate
  owns that cadence).
* Top-8 modules other than `test_five_dock_centering_pack` — NOT RUN singly:
  `onlyone.sh` absent on this host, so additional single runs could not be
  serialized/attested; source profiling (§5) substitutes. The one run made
  is recorded in §4 with its caveat.
* Full suite — NOT RUN (standing rule; named modules only).
* VM — NOT RUN (standing rule; NO VM).

## 7. Addressable seconds vs the 1,546.65 s excess

| Module | Recorded s | Est. saveable s | Mechanism of saving | Risk |
|---|---|---|---|---|
| test_c100_train_stacked_admission | 374.49 | ~220 | once-per-class repo template + per-test copy (§5.1) | medium |
| test_c100_acceptance_script_contract_capture | 357.83 | ~90 | drop redundant verify/copytree overhead (§5.2) | medium-high |
| test_five_dock_centering_pack | 257.85 | ~150 | class-cached packs; digest early-exit/vectorize (§5.3) | low-medium |
| test_c100_subprocess_tree_bound | 250.66 | ~20 | trim retry/driver ceilings only (§5.4) | high — leave alone |
| test_classic_build_gate | 244.63 (stale) | 0 claimed | re-measure post-split rows (§5.5) | none to tests |
| test_c100_guest_click_round | 183.65 | ~60 | harness template for read-only stubs (§5.6) | medium |
| test_worktree_reclaim | 180.53 | ~45 | skip repoint for read-only rows (§5.7) | medium |
| test_c100_land_step | 162.46 | ~35 | reduce per-test copy/git churn (§5.8) | medium |
| **Top-8 total** | **2,012.10** | **~620** | | |

620 s is **40% of the 1,546.65 s excess** (38% excluding the high-risk §5.4
trim: ~600 s). Even executing every cut above — the large, risky ones
included — leaves the suite at ~3,327 s against a 2,400 s ceiling. The
remaining ~927 s of excess would require either (a) an owner re-baseline of
`MAX_SERIAL_SECONDS` against measured reality (the decision the prepared
patch waits on), (b) shard-level parallelism already provided by the
4-worker runner (serial-equivalent seconds are a balance metric, not wall
clock), or (c) deeper restructuring of the bash-harness modules (§5.2, §5.6)
that trades contract fidelity for speed — not recommended without owner
direction.

Ranked by (saving × safety), the follow-up order is:

1. **§5.3 pack caching + digest fast path** (~150 s, low-medium risk) —
   do first, with a byte-identical-digest proof and a gated before/after.
2. **§5.1 stacked-admission template** (~220 s, medium risk) — biggest
   saving; needs row-independence mutations like prior folds.
3. **§5.5 timings re-measure** (0 s, no test risk) — bookkeeping that makes
   (1) and (2) measurable in CI balance.
4. §5.7 / §5.8 / §5.6 / §5.2 (~200 s combined, medium to medium-high risk).
5. §5.4 — **do not touch** without a flakiness-specific investigation.

## 8. What this audit did not do

* No ceiling, baseline, or `module_timings.json` value was changed.
* No assertion was deleted, folded, or weakened; no test file was modified.
* No full-suite run, no VM run.
* The budget-message mislabel (§2) and the `suite_timings.json` gap are
  documented, not fixed — both wait on the owner ceiling decision recorded
  in `docs/evidence/suite-budget-duration-arm-20261210.patch` and
  `docs/SUITE_BUDGET_INSTRUMENT.md`.
* Standing-order executions recorded for this task: `collect_suite_cost()`
  over the merged-trunk tree (98,706 lines / 10,595 methods; timings note:
  no committed `suite_timings.json`, ESTIMATE only — the `module_timings.json`
  sums in §3 were computed directly from the committed file); growth check
  NOT RUN (audit adds one docs file; no `tests/` change, so headroom is
  unchanged: 932 code lines / 137 methods).
