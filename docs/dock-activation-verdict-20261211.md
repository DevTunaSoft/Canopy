# Dock activation — verdict: NO PR (doc-only) — 2026-12-11

**Verdict: NO PR.** No performance cut is proposed for
`tests/test_c100_dock_activation_actions.py`. The module's whole recorded
cost is 3.040 s, so any cut is <20 s by construction (3.040 s < 20 s); there
is no >20 s sink to remove. This document is the deliverable: docs-only,
no test, tool, or product file is changed, and suite growth is 0.

## Recorded cost and stem identity

- Module stem: `test_c100_dock_activation_actions`
  (file `tests/test_c100_dock_activation_actions.py`).
- Recorded cost: **3.040 s** — `tools/ci/module_timings.json`, stem key
  `test_c100_dock_activation_actions` = 3.04, the same 3.040 recorded in
  the per-module table at `docs/evidence/module-timings-20261206.md`
  (`test_c100_dock_activation_actions`, run 1 = 3.040, recorded = 3.040).
- Cross-check: `docs/suite-slowest-modules-20261211.md` ranks this stem
  #2 by code lines (761 lines, 101 test methods) with recorded cost
  3.04 s — big by lines, almost free by seconds. That is the class of
  module this verdict closes: optimizing the code-lines list buys ~0 s.

## Reconciliation: 101 collected = 79 run + 3 skip units

Settled count from the prior lane, verified here by reading the module
(not by re-running the suite):

- **101 collected**: 101 `test_*` methods in
  `tests/test_c100_dock_activation_actions.py` (counted from source).
- **79 run**: the methods that execute when no real binary is present.
- **3 skip units**: the binary-gated units that skip instead of running.
  They are not `skipUnless` decorators — this module has none. The gate
  is a helper, `require_binary()` at
  `tests/test_c100_dock_activation_actions.py:110-114`
  (`BINARY = os.environ.get("CANOPY_CLASSIC_BINARY", "")` at line 107;
  `raise unittest.SkipTest(...)` at lines 113-114 when the env var is
  unset or does not point at a file). Its three call sites are the
  three skip units:
  1. `CompiledDockActivationTests.setUpClass` — call at line 364
     (class at line 359).
  2. `DockCardQueueTests.test_two_refusals_in_a_row_are_both_shown_and_attributable`
     — call at line 1221, inside the method starting at line 1206.
  3. `ApprovedDockActivationTests.setUpClass` — call at line 1508
     (class at line 1497).
- **Stub inert when the real binary is absent**: with
  `CANOPY_CLASSIC_BINARY` unset, `require_binary()` raises before any
  fixture runs, so the compiled-evidence classes prove nothing and cost
  nothing — the module docstring says so at lines 14-18: "without it they
  skip and prove nothing." The remaining source-contract classes read
  shipped source only. No compiled fixture is exercised on this host.

So the 3.040 s is almost entirely source-reading and source-walking
contract checks; the expensive path (driving the real
`--self-test-dock-activation` binary) is gated off here.

## Profile: top three sinks (prior lane, verified against source)

No sink exceeds 20 s — none comes close to 1 s:

| # | Sink | Cumulative | Source anchor in this module |
|---|---|---:|---|
| 1 | file I/O (reading shipped sources) | 0.55 s | `main_qml()` / `main_cpp()` / `composer_cpp()` at lines 129-139 (`read_text`), plus the repeated `read_text` calls in `setUpClass` bodies |
| 2 | `main.cpp` walk | 0.57 s | `MAIN_CPP_PATH` at line 76, read via `main_cpp()` at lines 133-134, walked by the class-body contracts |
| 3 | `balanced_body` | 0.43 s | definition at lines 142-149; called throughout (e.g. lines 191-196 at import time) |

These are the profiled top three from the prior lane; the anchors above
were verified by reading this module at the merged trunk. Their sum
(1.55 s) is about half the 3.040 s recorded total, consistent with the
rest being interpreter/import and test-bookkeeping overhead. There is
no >20 s sink to cut — by construction, no cut in this module can save
20 s, because the module only costs 3.040 s in total.

## Verdict

**NO PR.** A cut here could at best reclaim a fraction of 3.040 s, which
is <20 s by construction and below any threshold that justifies touching
a contract module that pins the dock's activation behaviour. The correct
action is to record the numbers and leave the module alone.

## NOT RUN

- **`onlyone` (single-module gated run): NOT RUN — lock contention.**
  The sanctioned single-module runner was not used; a gated run would
  have contended for the shared build/test lock. Per instructions the
  settled numbers above were verified by reading the module, not by
  re-running it, and no timing claim in this document depends on a fresh
  local run.
- **Full suite: NOT RUN.** No full-suite run was made (standing rule:
  named modules only, and this verdict needed none). Settled numbers are
  cited from `tools/ci/module_timings.json` and the prior lane's profile.
- **VM: NOT RUN** (standing rule: NO VM).
- **Suite re-run for this module: NOT RUN** — explicitly out of scope
  for this doc-only verdict ("verify by reading module — do NOT re-run
  suite").

## Scope of this change

Docs-only: this file, `docs/dock-activation-verdict-20261211.md`, is the
only changed path. No test, ceiling, timings table, or product source is
modified. Suite growth within limit 0 (0 added test statements).
