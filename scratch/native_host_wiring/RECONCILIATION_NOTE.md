# #767 consumed-display successor — evidence correction at integrated tip

Status: `MERGED_EVIDENCE_CORRECTION_PREPARED`. The successor (#767) merged at
`2ad44ad76e3428072b0d61a1d213a9097f6a5fda`; this note now documents the
evidence correction at the integrated Plasma tip
`4db606c161dadb7d77f192d99f3e2c6f29bdafe4`. The compiled binary was rebuilt
from that exact source and the self-test log regenerated from the real run.
Final visual acceptance and real Plasma runtime remain owner-gated / NOT_RUN.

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
- `SYNTHETIC_WINDOWS_PE_OFFSCREEN`: compiled Qt self-test, rebuilt at the
  integrated head and executed with `QT_FORCE_STDERR_LOGGING=1` under the
  offscreen platform; it emits 15 vector rows and the PASS marker.
- `NOT_RUN`: real Plasma screen signals, real monitor/DPI changes, screenshots
  and screen-reader behavior. No runtime claim is made from the offscreen test.
- `CORRECTED_AT_INTEGRATED_TIP`: `compiled_self_test.log`, `parity_report.json`,
  `parity_stdout.log`, `evidence.json` and `SHA256SUMS.txt` were regenerated
  from real bytes at `4db606c1…` after #767 merged. The parity gate is PASS
  with 15/15 vectors and the manifest verifies with zero failures.
