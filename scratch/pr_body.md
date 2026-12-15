## Why

The suite was load-sensitive: `test_c100_launcher_runtime_catalog`,
`test_c100_acceptance_run_script` and the acceptance-script contract family
(the `VBoxManage`/`ssh` stub fixture) bounded real children by wall-clock time.
A verdict that changes with what else the host is doing teaches people to
re-run until green, which is how a real failure ships.

**Reproduced before changing anything**, on this host, with eight CPU-bound
children (no VM, no SSH):

| run | outcome |
|---|---|
| capture module, idle | `Ran 15 tests`, `OK`; the eight-state stub replay alone takes 121.0 s |
| capture module, load 1 | `Ran 0 tests in 180.3 s`, `FAILED (errors=1)`, `ERROR: setUpClass ... subprocess.TimeoutExpired: ... timed out after 180 seconds` |
| capture module, load 2 | identical `TimeoutExpired` after 180.6 s |

One class-fixture timeout turns 15 tests into a single error; that is the
reported 1-error serial run.

Honest limits of the reproduction: I could not make the catalogue module or
`acceptance_run_script` flip in the same window. The catalogue compile went
from 23.4 s (idle module) to 51.9 s while the load rig was active - 2.2x against
a 180 s bound, so it needs a slower host than eight children produced. The
`acceptance_run_script` harness never came near its 180 s per-replay bound
(module 46-100 s across all six runs). For those two the cause below is
structural, and I am not claiming a fix for a failure I did not see.

## Cause, per module

- **`tests/test_c100_launcher_runtime_catalog.py`** - `RuntimeCatalogCompiledTests`
  compiles `LauncherModel.cpp` plus a probe with `g++` under `timeout=180`, and
  on a failure with empty output sleeps 2 s and compiles again. A 9x margin over
  an idle 20 s compile is a schedule, and the retry masks the load effect until
  the host is slow enough to beat both attempts. `_toolchain()` also bounded two
  `qmake6 -query` spawns (30 s) and the compiled probe (60 s). No shared path or
  port; the temp dir is per call.
- **`tests/test_c100_acceptance_run_script.py`** - `Harness.run()` runs the real
  `acceptance_run.sh` plus five stub steps under `timeout=180`. The script has no
  internal sleeps and every step announces itself with an exit status, so the
  bound adds only risk: bash plus five interpreter starts is ~2 s idle, and each
  spawn multiplies on a busy host. Sandboxes are already per class; only the
  wait was a schedule.
- **`tests/test_c100_acceptance_script_contract.py` (+ `_capture`/`_guest`
  splits and `acceptance_script_contract_support.py`)** - the 180 s bound lives
  in `_run_capture`: `StubCaptureTests.setUpClass` replays the full eight-state
  capture against stub `ssh`/`VBoxManage`. That replay is ~600 external
  commands; one MSYS spawn costs 0.8-2.2 s on this host, so the replay alone is
  121 s of the 180 s. A 1.5x margin is a schedule, and under load it lost.
  Smaller schedules in the same family: `_run_verify` 60 s, the exit-status
  probes 120 s, the fail-closed probes 30 s, guest `--self-check` 120 s,
  `proc.wait(timeout=60)` on the kill probe.
- **The `VBoxManage` class fixture** - the stub environment was built by
  module-level `_prepare()`/`_run_capture()` helpers that wrote into whatever
  root the caller passed, and tests reached into the class fixture's
  `STUB_CALL_LOG` and unlinked it. Each class did get its own root, so I could not
  reproduce cross-class interference; the problem was that ownership was
  implicit and unenforced. It is now `CaptureFixture`: one class creates one,
  owns its root/stub/out/log, resets only its own log, and `close()` removes
  only its own root - with tests that prove two fixtures are disjoint and that
  closing one leaves the other usable.

## What changed

- **`tests/load_safety.py` (new)** - `run_guarded()` waits for the child's exit
  and bounds only *silence* (`HANG_GUARD_SECONDS = 600`). A host that is slow but
  printing finishes (proved: a 3.6 s child printing every 0.3 s survives a 2 s
  silence window); a child that prints and stops is killed and reported with its
  partial output. Ten silent minutes is a wedge detector, not "the work takes N";
  it is not derived from any measured duration.
- **The family** now uses it; every `timeout=` and the `sleep(2)` retry are gone
  from the owned modules, and `stdout`/`stderr` stay separate.
- **`tests/test_c100_load_sensitivity.py` (new)** - the contract: converted
  modules carry no wall-clock bound and no sleep-as-wait; no test module may
  bound an interpreter or compiler child by wall clock; exceptions are a fixed,
  justified list (9 pre-existing modules outside this change, each naming its
  follow-up) that fails if an entry goes stale or the list grows past 12; plus
  behavioural proof of the guard.

## Verification

Six outcomes per module: three idle, three with eight CPU-bound children spawned
by the harness and killed afterwards, measured at `d6aed5f3`. The harness and
its raw per-run JSON are host-local artifacts, `NOT_IN_REPO`:
`C:/Users/X1/AppData/Local/hermes/cache/scratch/load_sensitivity_20261204/`
(`load_matrix.py`, `load_matrix_results.jsonl`, `load_matrix_baseline.jsonl`,
`SHA256SUMS.txt`; results jsonl sha256
`d605409dd411e224b8cd1a7a6bc38b53cd83fa8b0c66f630961563ecc47d0b1e`).
The follow-up commit `240057a` only moves the four fixture-ownership
tests out of the split module that freezes its inventory; it touches no wait path,
and the capture module re-ran 15/15 `OK` in 115 s afterwards.

| module | idle 1 | idle 2 | idle 3 | load 1 | load 2 | load 3 |
|---|---|---|---|---|---|---|
| `test_c100_launcher_runtime_catalog` | OK, 23 s | OK, 28 s | OK, 23 s | OK, 29 s | OK, 30 s | OK, 29 s |
| `test_c100_acceptance_script_contract` | OK (skip 1), 4 s | OK (skip 1), 4 s | OK (skip 1), 3 s | OK (skip 1), 6 s | OK (skip 1), 6 s | OK (skip 1), 5 s |
| `test_c100_acceptance_script_contract_guest` | OK, 41 s | OK, 46 s | OK, 50 s | OK, 42 s | OK, 42 s | OK, 46 s |
| `test_c100_acceptance_run_script` | OK, 68 s | OK, 57 s | OK, 46 s | OK, 92 s | OK, 90 s | OK, 100 s |
| `test_c100_acceptance_script_contract_capture` | OK, 209 s | OK, 196 s | OK, 199 s | OK, 391 s | OK, 429 s | OK, 488 s |

The capture module now takes 391-488 s under load and still passes: the same
replay that used to be killed at 180 s is allowed to finish, because the only
bound is silence. All 30 outcomes are `OK`.

`python tools/check_foundation.py` -> `PASS: foundation files, tagline, and local Markdown links`.
`python -m unittest discover -s tests -p 'test_c100_load_sensitivity.py'` ->
`Ran 17 tests ... OK` (the module is discovered by the CI command).

New tests: 23 (21 in the contract module - 17 contract checks and 4
fixture-ownership checks - plus 2 harness stream tests). No assertion was weakened; the only changed assertions are the two that
now go through the owning fixture (`reset_call_log` / `call_log`).

## Scope

`tests/load_safety.py` is new shared infrastructure required by the owned
modules. The `_capture` and `_guest` splits are the other halves of the same
`test_c100_acceptance_script_contract` family (split in `24127173`) and carry the
same defect; their changes are limited to the wait mechanism. The nine modules in
the contract's exception list keep their pre-existing bounds and are named
follow-ups, not converted here.

## Resource impact

`SYNTHETIC`: the timings are wall-clock from this Windows host and are evidence of
variance, not a performance claim. `NOT_RUN`: no Mint guest run, no screen-reader
work, no runtime RSS measurement. The change removes waiting, not work: the same
children run, they are simply no longer killed by a clock, and the guard polls the
child's state every 50 ms while it runs.
