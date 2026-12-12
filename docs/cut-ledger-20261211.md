# Cut ledger — suite-duration cuts toward #1322 option 3 — 2026-12-11

## Purpose and owner question

PR #1322 makes the c100 suite-duration arm tell the truth: it now reads
`tools/ci/module_timings.json` by module stem and reports a **measured**
serial cost instead of an estimate. Its verdict is RED by design, and it
waits on an owner pick among three options:

1. Re-baseline `MAX_SERIAL_SECONDS` on a fresh full measurement, including
   the modules with no timing row.
2. Demote the serial arm to report-only by explicit owner decision.
3. Cut at least the measured excess of suite cost to get under the
   unchanged 2400 s ceiling.

This ledger is the honest cumulative account **toward option 3 only**. It
records what has actually landed with measured numbers, what was examined
and closed with no PR, and what remains. It moves no ceiling, demotes no
gate, and claims no number that was not measured. Docs cost 0.

## The baseline being cut (measured, #1322)

- Measured serial-equivalent cost: **3946.651 s** for 590 of 641 collected
  test modules with committed timings (`module_timings.json`).
- Ceiling: **2400 s**. Excess: **1546.651 s** (64.4% over).
- Before #1322 the arm reported coverage 0 and an ESTIMATE; after it, the
  measured figure above and one by-design failure,
  `test_repository_suite_is_within_budget`. #1322 is OPEN and awaits the
  owner pick; this ledger does not pick for the owner.

The audit `docs/suite-slowest-modules-20261211.md` (merged as #1328)
established that the recorded seconds are dominated by per-test fixture
rebuilds and by sleeping on purpose, and that only a minority of the excess
is addressable by assertion-preserving cuts. This ledger updates that
account with what has since landed or been closed.

## Landed measured cuts

### #1334 — train_stacked: build once, copy per test

- Module: `tests/test_c100_train_stacked_admission.py`, **30 tests**.
- Change: build one `StackFixture` template repo once per process
  (`TempRepoTest.setUpClass`) and `shutil.copytree` it per test, instead of
  rebuilding the fixture (git init/write/commit sequence) in every test.
  No test bodies or assertions changed.
- Measured: **374.49 s -> 86.549 s**, **-287.94 s** (374.49 - 86.549 =
  287.941 s). Test count identical: 30 before and after.
- Caveat carried in the #1334 body: the "before" 374.49 s is the recorded
  value for this module, reused and not re-verified live on that branch;
  the "after" 86.549 s is live. The saving is therefore recorded-to-live,
  the same provenance class as the rest of this ledger.

### #1338 — source-health live: defer fsync in test setup only

- Module: `tests/test_lacos_source_health_executor.py`, **30 tests**.
- Change: `os.fsync` is saved and replaced with a no-op for the duration of
  each test (restored via `addCleanup`), and the same no-op is installed in
  the crash-child process. Production code untouched; no assertion touches
  fsync (zero `fsync` hits in the module before the cut).
- Measured live, same worktree, before/after pair: **90.957 s -> 62.155 s**
  on re-run (66.731 s first run), i.e. **about -25 s** (-24.2 s to -28.8 s).
  Single-test profile: 1.930 s -> 0.802 s, fsync cumtime 0.093 s -> 0.
- **Live-pair flagged**: this is a live before/after pair on one loaded box,
  not a recorded-to-live comparison, and the two runs differ by 4.6 s, so
  the saving is stated as a range (about -24 s to -29 s), never a point
  claim. Recorded module cost was 50.032 s.

### #1337 — centering: bytes.translate core, module delta pending

- Tool: `tools/check_five_dock_centering.py`, `normalized_pack_digest`.
  The per-channel Python loop is replaced by a module-level 256-entry
  `bytes.translate` table built once at import from the unchanged
  `normalize_rgb_channel`, applied per RGB channel with alpha passed
  through. No test file changed.
- Equivalence (proven, re-verified live): **256/256** channel values map
  identically, **0 differing bytes**; on a 576x576 RGBA buffer the outputs
  are byte-identical.
- Core speed (micro-benchmark, one 576x576 RGBA buffer, 5 reps each, same
  process/buffer both ways, machine under load): old loop min 0.8181 s /
  median 1.2872 s; translate min 0.0107 s / median 0.0170 s — **about 75x**
  on min, about 76x on median.
- **Module delta re-measure pending**: no pre-patch live module timing was
  taken (patch-first dispatch; the prior lane died establishing the
  baseline), and the post-patch live module timing under concurrent load
  (232.202 s for 9 tests) cannot be differenced against the 257.85 s
  recorded value. The core is proven ~75x; the whole-module saving is
  **not yet measured** and is claimed as **0 s** in the cumulative account
  below until the next timings run supplies a module-level delta. This is
  the honest position: a proven core speedup with an unmeasured module
  consequence.

## NO-PR verdicts (examined, closed, 0 s claimed)

Each item below was examined and closed without a landed cut. Claiming
seconds for any of them would be fabrication; each contributes **0 s** to
the cumulative account.

- **land_step — max safe ~8-11 s.** `test_c100_land_step` recorded 162.46 s.
  328 git calls sit in test bodies; the wall is the step execution itself,
  not the fixture copy (already templated: `copytree` + `remote set-url` +
  `rev-parse` per test). The maximum safe, assertion-preserving saving is
  about **8-11 s**. NO PR: below the threshold worth the risk to a module
  whose tests mutate copied refs.
- **guest_click_round — test-side 3.5 s controlled (#1342 closed).** The
  bash-function export cut (#1342) measured 65.974 s live against 183.645 s
  recorded / 152.7 s live baselines on its own branch, but the PR was
  **closed without merging**. The only controlled test-side figure that
  survives is **3.5 s**; the balance is harness/contract behaviour
  (script-under-test runs, ~17 `Harness.run()` invocations), not test-side
  overhead. NO landed saving claimed.
- **guest_click_sequence — caches save 0.** 7 simulations totalling 46.2 s
  are already cached. A cache-on-cache cut saves **0 s** by construction.
  NO PR.
- **worktree_reclaim — PlanTest 1.459 s reverted.** `test_worktree_reclaim`
  recorded 180.53 s. The PlanTest-side cut (avoiding repoint rewrites for
  read-only rows) measured **1.459 s** and was **reverted**: `_repoint`
  correctness is load-bearing (a stale link makes a later test operate on
  the template), and 1.459 s does not justify the risk. NO PR, 0 s.
- **dock_activation — 3.040 s total, no sink.** `test_c100_dock_activation_actions`
  entire recorded cost is **3.040 s** (761 code lines, 101 methods — the
  largest-by-lines module is nearly free by seconds). Top profiled sinks
  are 0.55 s file I/O, 0.57 s `main.cpp` walk, 0.43 s `balanced_body`. No
  sink exceeds 20 s; no cut can, by construction. Verdict recorded in
  `docs/dock-activation-verdict-20261211.md` (#1341). NO PR beyond that
  record, 0 s.
- **quick-status — numbers were code_lines, not seconds.** The budget
  message's "slowest modules" list ranks by `code_lines`, not by seconds:
  `test_c100_quick_controls_host_status` is #1 by lines (870) at **8.27 s**
  recorded. Its large-looking numbers are statement counts mislabelled as
  a speed ranking. There is no seconds sink here to cut. NO PR, 0 s.
- **rust_status_install — build-once +0.38 s pair; 22 real installs are
  the wall.** `test_c100_rust_status_install` recorded 158.62 s. The
  build-once variant measured **+0.38 s** (a wash, slightly negative) on a
  before/after pair. The remaining wall is **design-invariant**: 22 real
  installs are the phenomenon under test. NO PR, 0 s.

## Cumulative account toward option 3

Only landed, measured savings are summed. The centering core speedup and
every NO-PR verdict above contribute 0 s until a timings run measures a
module-level delta.

| Cut | Source | Saving counted |
|---|---|---:|
| train_stacked template copy (#1334) | recorded->live, 374.49-86.549 | 287.941 s |
| source-health fsync defer (#1338) | live pair, 90.957->62.155/66.731 | 24.226-28.802 s |
| centering translate (#1337) | core ~75x proven; module delta pending | 0 s claimed |
| land_step / guest_click_round / guest_click_sequence / worktree_reclaim / dock_activation / quick-status / rust_status_install | NO-PR verdicts | 0 s |
| **Total counted** | | **312.167-316.743 s** |

Counted total is **312.167 s to 316.743 s**, i.e. **20.2-20.5% of the
1546.651 s excess**. Subtracting from the excess:

- Remaining excess with both landed cuts credited: **1229.908-1234.484 s**
  (1546.651 - 316.743 to 1546.651 - 312.167).
- Remaining excess if only the train_stacked cut is credited:
  **1258.710 s**.

## Remaining excess — a range, with load caveat (not a point claim)

The remaining excess after landed cuts is a **range, roughly
1230-1259 s** (lower bound credits both landed cuts at their most
favourable measured ends; upper bound credits only the train_stacked cut),
and could be wider still. Reasons it must stay a range:

- The train_stacked saving is recorded-to-live; the source-health saving
  is a live pair on a loaded box whose two runs already differ by 4.6 s.
- The committed timings table is itself a loaded-host, minimum-of-passes
  instrument (2026-12-06 measurement): the same module spots measured
  2-3x apart on different host states (e.g. centering pack 257.85 s
  recorded vs 87.636 s local spot check in the #1328 audit). Host load
  moves every figure in this ledger by more than the small cuts are worth.
- No fresh full measurement has been taken since these cuts landed; the
  centering module delta in particular is pending the next timings run.

So: measured 3946.651 s vs 2400 s ceiling, excess 1546.651 s; landed cuts
account for about 312-317 s of that excess; **remaining excess is roughly
1230-1259 s, subject to load, and option 3 would still need to find more
than twelve hundred further measured seconds** — against an audit estimate
that only about 585 s (38%) of the original excess was addressable by safe,
assertion-preserving changes at all. That arithmetic is why #1322 awaits
the owner pick among re-baseline (option 1), report-only (option 2), and
cut (option 3): on measured evidence, option 3 alone does not reach the
unchanged ceiling.

## NOT RUN

- Full suite / fresh `module_timings` measurement: NOT RUN. This ledger
  changes no test, tool, or timings file; re-measuring is the timings
  cadence's job, and the centering module delta is explicitly pending it.
- VM: NOT RUN (standing rule; NO VM).

## Verification for this document

- Landed figures each verified against their PR body (#1334, #1338, #1337)
  before use; #1342 verified CLOSED-unmerged; #1322 verified OPEN.
- Docs-only change: no test, tool, or product file modified; suite growth
  within limit 0 (+0 statements, +0 methods).
- Base: `integration/canopy-plasma6-20261127`. No ceiling moved, no gate
  demoted by this document.
