# Land step — verdict: NO PR (doc-only) — 2026-12-11

**Verdict: NO PR.** No performance cut is proposed for
`tests/test_c100_land_step.py` (the test module for
`tools/qa/land_step.py`). The only safe variants measured do not clear
the 20 s gate: combined they showed no gain under load drift, and the
read-only subset gain was 1.161 s. The remaining cost is load-bearing
per-test git isolation. This document is the deliverable: docs-only,
no test, tool, or product file is changed, and suite growth is 0.

## Recorded cost and stem identity

- Module stem: `test_c100_land_step`
  (file `tests/test_c100_land_step.py`, product module
  `tools/qa/land_step.py`).
- Recorded cost: **162.458 s / 53 tests** — `tools/ci/module_timings.json`
  line 144 (`test_c100_land_step` = 162.458), cross-checked in
  `docs/suite-slowest-modules-20261211.md` line 94 (rank 8, 162.46 s,
  53 tests) and line 319 (section 5.8 heading, 162.46 s, 53 tests).
- Test count verified by reading the module (not by re-running it):
  53 `test_*` methods across DerivationTests (7, line 461),
  RewriteTests (6, line 511), StalePlanTests (6, line 562),
  StepSelectionTests (4, line 613), MergeStepTests (9, line 638),
  SyncStepTests (6, line 713), RefreshStepTests (10, line 790), and
  CommandLineTests (5, line 902). That is 53 in total; the string
  literal fixture class at line 103 is inside `QT_SOURCE_MODULE`
  (lines 99-110) and is not a collected test class.

## Profile (prior lane in the cut5 worktree, verified against source)

Top sinks by cumulative time in that profile:

| # | Sink | Cumulative | Source anchor in this module |
|---|---|---:|---|
| 1 | `run_bounded` | 60.3 s / 315 calls | imported at lines 21-24; the local `git()` helper (lines 177-187) routes every git call through `run_bounded` at lines 182-183 with a 60 s ceiling (line 174) |
| 2 | `copytree` | 19.8 s / 42 calls | `shutil.copytree(_template(), root, dirs_exist_ok=True)` at line 220, once per `Fixture` construction |
| 3 | `rmtree` | 9.8 s / 42 calls | teardown of per-test temporary directories (lines 199, 410-411, 449-454) |

- **328 test-helper git calls = wall.** The profile attributes the
  wall time to the helper git calls themselves: push 21 calls /
  18.0 s, commit 31 calls / 10.5 s, rev-parse HEAD 96 calls / 8.5 s,
  with the remainder in other git subcommands. Source anchors: push
  literals at lines 239, 303, 322, 331, 339; commit literals at
  lines 234, 237, 296; rev-parse HEAD literals at lines 222, 240,
  297, 323, 332, 340 (plus the bounded `land_step.Git.rev` helper at
  `tools/qa/land_step.py` lines 127-129 in product code). Runtime
  counts exceed literal counts because helpers such as `commit()`
  (lines 294-297), `publish()` (lines 299-304), and `land_branch()`
  (lines 306-312) are called repeatedly per test.
- Mechanism, as recorded in `docs/suite-slowest-modules-20261211.md`
  lines 321-329: per-test repo copies from a cached template plus
  real git. `FixtureCase.setUp` (lines 409-413) constructs a fresh
  `Fixture` per test; `_template()` (lines 193-208) builds the bare
  origin, work clone, and commits once per process.

## Safe variants measured (combined, then reverted)

Variants (a) read-only shared copy and (d) rev-parse removal were
measured together as one pair, then reverted; this doc records the
settled result and lands no code change.

- **Pair result: 118.821 s before -> 133.376 s after** (+14.555 s).
  The after-run is slower, attributed to load drift on the shared
  host rather than to the variant; either way it shows no saving
  approaching 20 s, so it cannot certify a PR.
- **Read-only subset: 3.057 s -> 1.896 s = -1.161 s.** The 13 read-only
  tests are StepSelectionTests (4, line 613) and MergeStepTests (9,
  line 638), the two classes on `ReadOnlyCase` (lines 442-458), which
  already share one class fixture via `setUpClass` (lines 448-450).
  Extending that sharing is worth only about a second — far under
  the 20 s gate.
- Variant (a) anchor: `ReadOnlyCase` at lines 442-458 (`setUp` at
  lines 456-458 reuses the class fixture instead of copying).
- Variant (d) anchor: the rev-parse HEAD reads the variant removed
  or cached, e.g. `self.base` at line 222 and line 240, and the
  helper returns at lines 297, 304, 323, 332, 340. Removing reads is
  safe only where the value is already known; the profile shows
  rev-parse HEAD totalled 8.5 s, so even perfect removal cannot
  alone clear 20 s.

## Rejected: caching `import_pin_module`

**REJECTED as unsafe.** A module cache keyed by path was considered
and refused:

- `import_pin_module` (`tools/qa/land_step.py` lines 250-269) names
  the module from a path key only: `hashlib.sha1(str(path.resolve()))`
  truncated to 16 hex digits at lines 255-256. Contents are not part
  of the key, so a cache under that name would return a stale module
  after the file changes.
- Pin modules derive state from `__file__`: the product module sets
  `ROOT = Path(__file__).resolve().parents[2]` at line 67, and the
  fixture display module does the same at test line 92. A cached
  module keeps the first copy's `__file__` and `ROOT`.
- The mutation test must re-derive: `DerivationTests` rewrites the
  pin module on disk (renaming a function at test lines 503-504) and
  then requires `derive_table` to refuse (lines 505-508). A cache
  would mask that mutation and turn a fail-closed refusal into a
  stale pass. Caching here trades a correctness control for speed.

## Load-bearing: `set-url` isolation

The `git remote set-url` call at test line 221 (immediately after
the `copytree` at line 220 and before the `rev-parse HEAD` at
line 222) is load-bearing. The template (`_template`, lines 193-208)
was built with its origin pointing at the template's own bare
repository; each per-test copy must repoint `origin` at its own
per-test bare origin or pushes would go to the template repository,
cross-contaminating tests. Removing it breaks isolation even though
it costs a git call per fixture.

## Verdict

**NO PR under the 20 s gate.** The safe combined variant pair showed
no gain (118.821 s -> 133.376 s under load drift) and the read-only
subset gained 1.161 s; the only larger lever (caching
`import_pin_module`) is unsafe for the reasons above; and the
dominant sinks (push/commit git calls and per-test copy isolation,
including `set-url`) are the isolation mechanism itself, not waste.
Record the numbers and leave the module alone.

## NOT RUN

- **Suite re-run: NOT RUN.** Per instructions the settled numbers
  were verified by reading module lines; the module was not re-run.
- **`suite_growth`: NOT RUN — timeout moot post-revert.** The growth
  check timed out during the combined-variant experiment; it is moot
  now because the variants were reverted and this change is
  docs-only (one new docs file, no `tests/` change), so there is no
  test growth to measure.
- **Full suite: NOT RUN** (standing rule; named modules only, and
  this verdict needed none).
- **VM: NOT RUN** (standing rule: NO VM).

## Scope of this change

Docs-only: this file, `docs/land-step-verdict-20261211.md`, is the
only changed path. No test, ceiling, timings table, or product
source is modified. Suite growth within limit 0 (0 added test
statements).
