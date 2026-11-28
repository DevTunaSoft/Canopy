# #756 consumed-display successor — scratch-only reconciliation note

Status: `PREPARED_NOT_PUSHED`. This patch depends on unmerged #756, whose tree
contains #746's `DisplayEvent.changes` semantics byte-identically. It is a
scratch patch for review only; no PR, push, merge or approval was performed.

## Contract delta proven here

- Base + #754: 13 frozen vectors replay with 0 mismatches using the project's
  `scratch/native_host_wiring/generate_vectors.py::evaluate` and frozen vectors
  from `scratch/native_host_wiring/canonical_vectors.json` at PR #754 head.
- Base + #754 + #746's `display_change_response.py` (blob
  `d7ba806cfb9469c2905e896693c42b1592833c3b`, identical at #756 head):
  1 mismatch — `recovery_secondary_connect` frozen `no_op/unchanged`, observed
  `relayout/connect` at 1200x750.
- Cause: `handle_recovery_result` builds `changes` and `_plan` adds an
  `EVENT_DISCONNECT` priority when a secondary disappears but a primary
  survives; `handle()` includes `changes` in its dedupe signature.

## Adapter contents

- Python: `generate_vectors.py` now captures `DisplayEvent.changes` through the
  trusted `handle_recovery_result` seam, regenerates the frozen vectors at that
  contract, and adds `recovery_secondary_disconnect` and
  `recovery_secondary_toggle`. `native_display_contract.apply_recovery` still
  delegates to `handle_recovery_result`; no wire version change is made.
- Compiled: `prototype/classic/main.cpp` computes bounded topology changes,
  selects `disconnect` for a secondary removal with surviving primary, includes
  the sorted change set in the dedupe signature, exposes `changes` only in the
  opt-in native snapshot, and refreshes the embedded fixture table (15 cases /
  24 steps). `--native-display-host` remains the only gate; no QML, asset,
  visual or default-run path is touched.
- CI visibility: `tests/test_native_display_contract.py` mirrors the authored
  scratch tests so `unittest discover -s tests` sees them.

## Evidence labels

- `SYNTHETIC`: vector replay, Python tests, static fixture/generator
  consistency and source-boundary checks.
- `COMPILE_NOT_RUN` / `NOT_RUN`: compiled Qt self-test, real Plasma screen
  signals, real monitor/DPI changes, screenshots and screen-reader behavior.
- `SCOPED_OLD_HEAD_HISTORICAL`: #754's `compiled_self_test.log`,
  `parity_report.json`, `parity_stdout.log` and `SHA256SUMS.txt` were generated
  at the old head and must be regenerated at the successor head. No stale
  digest is carried forward as a current claim.
