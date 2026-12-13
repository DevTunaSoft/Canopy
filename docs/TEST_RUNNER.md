# Local test runner

`python tools/run_tests.py` runs the complete Python suite the way
`python -m unittest discover -s tests` does — same discovery root, same loader,
same tests — but distributes the modules over `os.cpu_count()` worker
processes and prints one verdict.

`unittest discover` remains the reference implementation and CI keeps running
it. The runner exists so the *local* gate is affordable; it is not a second
definition of the suite.

```bash
python tools/run_tests.py                 # os.cpu_count() shards
python tools/run_tests.py --jobs 1        # serial reference run
python tools/run_tests.py --dry-run       # classification only, runs nothing
python tools/run_tests.py --json out.json # machine-readable per-test report
```

## What "the same suite" means

The runner is a gate only if it executes exactly what the serial command
executes. Three properties are checked, not assumed:

* **Discovery.** Modules come from the same rule `discover` uses: `test*.py`
  under `tests/`, descending only into importable packages, and imported with
  `tests/` as the top-level directory (so `test_foo`, not `tests.test_foo`).
* **Test ids.** Each worker records every executed test id and its outcome.
  `--jobs 1` therefore reproduces the serial id set, and the parallel id set is
  compared against it — the lesson is `tests/test_c100_test_runner_fidelity.py`,
  which asserts id-set equality, count agreement, and outcome agreement
  against a plain `unittest discover` of the same tree.
* **Failures.** A module that cannot import produces the same
  `unittest.loader._FailedTest.<name>` entry the serial run produces, and a
  failing test is reported by id with its traceback.

## Verdict rules

The runner fails closed. The exit status is 0 only when every shard produced a
result file, every result file parsed, no shard exceeded its timeout, and no
test failed.

* A worker that exits without writing its result file is `no verdict (...)`
  and the run fails. There is no path where a dead shard counts as a skip.
* A worker that exceeds `--timeout` (default 1800 s) is terminated, reported as
  `timed out`, and the run fails.
* Per-shard counts are printed (`modules, units, tests, failed, skipped,
  seconds`) so an incomplete shard is visible next to the complete ones.
* `Ran N tests` counts what actually executed. If a shard produced no verdict,
  the report says so explicitly instead of implying its tests passed.

## The code-line budget

`tests/test_c100_suite_duration_budget.py` measures the suite structurally —
AST test methods and code lines, never a run — against a baseline that is a
dated measurement, not a target: **97,685 code lines and 10,522 test methods**
measured on `integration/canopy-plasma6-20261127` at `91db1910` on 2026-12-10,
with a **1.02** growth allowance (ceilings 99,638 lines / 10,732 methods). The
glob is every `tests/*.py` — test modules and their `*_support.py` relatives
alike — so there is no zero-cost place left to park test-adjacent code. At
`566e8400` the tree measures the baseline exactly: 1,953 lines and 210 methods
of slack.

The allowance was tightened 1.05 → 1.02 when the scope widened, because the
wider glob under the old allowance would have bought about 1,950 lines of slack
in one move.

To revisit it:

1. Run `python -m unittest tests.test_c100_suite_duration_budget -v` on a clean
   checkout of the trunk; a violation names the measured total, the ceiling and
   the largest modules.
2. Raise `BASELINE_CODE_LINES` / `BASELINE_TEST_METHODS` only to the measured
   value, and record the trunk commit it was measured at in the comment above
   them.
3. Leave `GROWTH_ALLOWANCE` at 1.02 or lower.

Never raise the allowance to cover a single PR. The 2026-12-03 baseline carried
50% headroom and was consumed in two days (83,291 measured against an 83,335
ceiling): every test-adding PR then failed against a number nobody had chosen,
and the gate became a moratorium instead of a ratchet. An allowance that admits
one change is not a policy.

What this number does and does not measure, the per-change tool in
`tools/qa/suite_growth.py`, and the one decision still open (the duration arm,
which reports 3,946.7 s against a 2,400 s ceiling it cannot enforce) are analysed
in `docs/SUITE_BUDGET_INSTRUMENT.md`. The duration patch there is prepared and
unapplied; no constant changes until its owner decision is made.

## Balancing

Assignment is longest-processing-time-first over module costs. Costs come from
`tools/ci/module_timings.json` (module -> seconds, refreshed with
`--timings-out`); modules with no entry fall back to source size. A stale entry
can only make the balance worse, never change what runs.

Both timings outputs have one source: the run's measured per-module timings.
`--timings-out` writes that map byte-identically in the balancer format
(stem -> seconds). When the requested path is the canonical
`tools/ci/suite_timings.json` or resolves beside it in `tools/ci/`, the runner
also writes the companion `tools/ci/suite_timings.json` (filename -> seconds,
the format `tests/test_c100_suite_duration_budget.py` reads) from the same
measured map. Scratch/temp `--timings-out` paths emit the primary file only.

A module costing more than the fair share is sliced at its **top-level class**
boundaries (`children[index::parts]`), because one 11-minute module otherwise
sets the wall clock for the whole run. Slicing is refused for a module with
`setUpModule`, `tearDownModule` or `load_tests`, and it never splits a class.
Each test still runs exactly once; the fidelity tests cover that.

## What stays serial, and why

These run in a phase after the parallel shards, one process, never overlapping
anything. Measured on the host below.

| Module | Reason |
| --- | --- |
| `test_c100_installer_rollback_ownership` | fixed shared temp path (`gettempdir()` + literal) |
| `test_c100_test_runner_fidelity` | binds a port and creates a git worktree in its fixtures; it also spawns nested workers |
| `test_c100_launcher_runtime_catalog` | compiles C++ with a fixed timeout; exceeded it under 8-way load |
| `test_c100_acceptance_run_script` | runs bash steps with fixed timeouts; returned a killed-process status under 8-way load |
| `test_c100_pin_kind_contract`, `test_c100_shell_pack_registry_split`, `test_c100_test_shards`, `test_core_capability_manifest` | assign into `sys.modules`; a later module in the same shard then sees class objects that do not match the ones its dependencies imported |
| `test_core_capabilities` | evicts `canopy_features.dock.dock_pinned_items` from `sys.modules` to prove `describe()` does not import it; it restores the original object in a `finally`, and stays serial because the detector is textual |
| `test_c100_test_module_identity_isolation` | the contract scanner; it quotes `sys.modules` eviction in the synthetic sources it asserts on, so the textual detector sees it too |

The `sys.modules` row is the one that matters most: it was found by running the
suite in parallel and diffing per-test outcomes against the serial run, not by
reading source. In the first parallel run `test_pe063_missing_app_dock_launcher`
raised `PreviewInputError: expected a PinnedItems source record` for all nine
tests; the cause was another module in the same shard replacing an imported
module. Isolating the `sys.modules` writers removed it.

That defect returned in a form the detector did not see: `test_core_capabilities`
**evicted** the module with `sys.modules.pop` instead of assigning over it, and
the rule only matched `sys.modules[...] =`, so the module stayed in the parallel
shards and PE-063 failed again on CI after the sharded gate landed. The detector
now matches `sys.modules.pop(` and `del sys.modules[` too, and the evicting test
puts the same object back, so the process-wide module identity survives whether
or not the shard grouping isolates it.

`os.chdir` is deliberately **not** a serial reason: the working directory is
per-process and each shard is its own process.

## Measurements on this host

Host: Windows 11, git-bash, Python 3.14.9, Intel i5-1135G7 (**4 physical cores,
8 logical**), 16 GB. `os.cpu_count()` returns 8.

| Run | Wall clock | Tests | Result |
| --- | --- | --- | --- |
| `python -m unittest discover -s tests` | 3677 s (61.3 min) | 8181 | 1 failure, 1 error, 70 skipped |
| `python tools/run_tests.py` (8 shards, idle host) | 657 s (11.0 min) | 8200 records | the same single failure; the class fixture that needs `VBoxManage` ran instead of erroring once the compile was fast enough |
| `python tools/run_tests.py` (8 shards, host busy with other work) | 1216-1260 s (20-21 min) | 8181-8200 | same failure, same ids |

### What the numbers cover

The final 657 s run reported `Ran 8200 tests`. Discovery of the same tree holds
**8218** ids. The difference is accounted for exactly:

* 20 ids are the tests of two classes whose `setUpClass` calls `skipTest`
  (`test_classic_launcher_apps.ClassicLauncherAppsTests`,
  `test_classic_cli_argument_validation.CompiledBinaryCliTests`); the serial
  command does not run them either.
* 2 ids are the `setUpClass (...)` entries those two classes produce; the
  serial command counts them the same way.
* 8200 - 2 = 8198 executed tests; 8218 - 20 = 8198. No test id is invented and
  none is dropped.

Every test id present in both the serial run and the parallel run has the same
outcome — measured by diffing per-test results, 0 differences — apart from the
host-specific failure
`test_native_shell_packs_catalog.InitialShellPackCatalogs...test_classic_identity_binding_unchanged`
(a working-tree diff assertion) which fails identically in both.

`Ran` counts tests, not `subTest` events: a failing or skipping subtest is
attributed to its parent test, which is the id CI prints. The serial command
counts subtest events separately, so its `skipped=` total can be larger for the
same tree.

### Load sensitivity is a property of the suite

Two modules are serial for a measured reason rather than a theoretical one:
`test_c100_launcher_runtime_catalog` compiles C++ and
`test_c100_acceptance_run_script` runs bash steps, both with fixed internal
timeouts. Under eight competing shards they exceeded those timeouts; run alone
they do not. The same effect explains why the class fixture that shells out to
`VBoxManage` reported one error on the busy run and executed normally on the
idle one. A gate that reports different outcomes on a busy host is telling the
truth about the suite, not about the runner.

Ten slowest modules in the serial run (per-test durations from the `-v` log):

| Seconds | Tests | Module |
| --- | --- | --- |
| 653.0 | 21 | `tools.build.tests.test_classic_build_gate` |
| 475.9 | 8 | `test_five_dock_centering_pack` |
| 218.0 | 62 | `test_c100_acceptance_run_script` |
| 207.6 | 9 | `test_five_dock_centering_pixels` |
| 170.5 | 28 | `test_c100_build_lock` |
| 110.0 | 30 | `test_lacos_source_health_executor` |
| 76.3 | 8 | `test_classic_default_owner_icons_optin_128c973` |
| 67.1 | 22 | `test_c100_acceptance_script_contract_guest` |
| 65.7 | 10 | `test_classic_icon_frame_diff` |
| 61.8 | 48 | `test_c100_notification_dismissal_store` |

### Why the speedup is 5.6x and not 8x

8 workers on 4 physical cores cannot deliver 8x. The suite is also
subprocess-heavy (git, bash, `python`, `g++`), so part of the work is serialized
by the toolchain, the filesystem and the anti-virus scanner. When another
workstream was busy on the same host the same run took 1216-1260 s instead of
657 s: per-shard time grows faster than the work when the host is saturated,
which is the signature of a throughput-bound machine rather than a CPU-bound
one.

The 6-minute target was not reached on this host: 657 s is the best measured
wall clock, and the floor is set by 4 physical cores and roughly 2400 s of
measured single-process test time, not by the sharding rule. To go lower the
suite itself has to get cheaper — `tools.build.tests.test_classic_build_gate`
alone is 653 s of the serial run.

## Limits

* One process per shard, not one per test: a module that leaks global state
  leaks it to the modules that share its shard. The serial list above is the
  measured answer; new leaks must be added there with the failure they caused.
* A worker killed by the OS takes its whole shard with it; the run fails and
  names the shard, but the individual test is unknown.
* The timings file is a balance hint from one host. Costs differ per platform;
  refresh it (`--timings-out`) when the balance looks wrong.
