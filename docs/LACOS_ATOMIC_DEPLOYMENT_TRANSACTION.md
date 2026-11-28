# LacOS deployment-slot transaction — functional, caller-rooted (P1)

**Status: REAL FILESYSTEM TRANSACTION, not a host updater. Real guest: `BLOCKED/NOT_RUN`.**
**No merge or approval is requested or performed by this change.**

Base: `d423b49571d2e8b6efa998c92f6199d309fbeb79` on
`integration/canopy-plasma6-20261127`. This is the executable successor to the
read-only [atomic-update contract](LACOS_ATOMIC_UPDATES.md): it actually stages
bytes, verifies them, swaps a durable active-slot pointer and rolls that pointer
back. It writes **only inside a caller-supplied root** (a `tempfile` directory in
tests). It never touches a real host deployment, immutable core, bootloader,
package manager, process, D-Bus service, network path or visual asset.

## Owned paths

- `canopy_features/atomic_updates/slot_transaction.py` (new functional module + JSON CLI)
- `canopy_features/atomic_updates/__init__.py` (scope clarification only)
- `tests/test_lacos_slot_transaction.py` (CI-visible tests under `tests/`)
- `docs/LACOS_ATOMIC_DEPLOYMENT_TRANSACTION.md` (this document)
- `docs/LACOS_ATOMIC_UPDATES.md` (scope clarification + link only)

## What the capability actually does

Given a read-only source directory and a caller root, the state machine runs:

| Phase | Method | Durable effect inside `root` |
|---|---|---|
| stage | `stage(source, slot, expected_digest)` | bounded copy into `staging/<slot>-<digest12>/`; writes `STAGING`, then `STAGED` or `ABORTED` marker |
| verify | `verify()` | re-hashes every staged byte against the durable manifest; no file change on success |
| activate | `activate()` | atomic directory rename into `deployments/<slot>/` plus an atomic replace of `active_slot.json`; writes `ACTIVE` |
| rollback | `rollback()` | atomic pointer replace back to the retained slot (or pointer removal for the first deployment); writes `ROLLED_BACK` |
| recover | `recover()` | derives a decision from durable bytes only; aborts interrupted staging, quarantines pointer mismatches as `NEEDS_REVIEW` |

Layout under the caller root: `slot_transaction.json` (canonical generation-
bumped marker), `active_slot.json` (canonical pointer),
`.slot_transaction.lock` (exclusive writer), `staging/`, `deployments/`.
All paths are checked with the merged `safe_path`/`contained` primitives;
symlinked components and traversal names are refused.

Fail-closed rules:

- **Manifest digest**: the staged tree's canonical SHA-256 must equal the
  caller's expected digest. A mismatch aborts staging, cleans the staging
  directory and leaves no active pointer.
- **Reverification**: `verify()` and `activate()` re-hash every declared byte
  and reject extra, missing or changed files; no activation from a stale or
  tampered staged tree.
- **Interruption**: persistence of `STAGING` before the first write means a
  crash is distinguishable from an untouched root; `recover()` marks it
  `ABORTED` and removes only staging directories.
- **Concurrency**: one `O_CREAT|O_EXCL` lock per root; a competing writer gets
  `concurrent-transaction-owner` and changes no marker. Every state change is
  generation-bumped and written by temp-file + `fsync` + `os.replace`.
- **Durable trust**: a non-canonical, duplicate-key, oversize or schema-invalid
  marker/pointer is never trusted or overwritten; `recover()` returns `UNKNOWN`
  with `untrusted-durable-state`. Pointer mismatches are quarantined as
  `NEEDS_REVIEW`; `stage`, `activate`, `verify` and `rollback` then refuse.
- **Bounds**: at most 64 files, 1 MiB per file, 8 MiB total, 8 retained slots,
  1024 generations, 256-byte relative paths, 1 MiB marker documents. Writes
  are chunked at 64 KiB; oversize input fails before activation.
- **Terminal restart**: `ROLLED_BACK` and `ABORTED` are stable terminal states,
  not dead ends. `recover()` validates a retained pointer against the marker's
  previous slot, digest and generation, and quarantines a genuine mismatch as
  `NEEDS_REVIEW`; a consistent terminal marker lets a new `stage()` begin the
  next transaction without touching the retained active pointer.
- **Activation failure**: if the pointer write fails after the directory
  rename, the rename is undone, the staged copy is retained and the marker is
  `ABORTED` (or `NEEDS_REVIEW` if even the undo fails).

Slots are retained rather than deleted on rollback; the pointer is the
activation boundary. This is a filesystem analogue of a deployment switch,
**not** a boot-time activation and not a claim about rpm-ostree/OSTree
behavior. The existing read-only contract supplies the abstract host handoff
descriptions for a future reviewed adapter; this module supplies the real,
bounded local transaction and never invokes that adapter.

## Importable API and CLI

```python
from canopy_features.atomic_updates.slot_transaction import (
    SlotTransaction, digest_source)

digest = digest_source(source_dir)          # read-only source inventory
txn = SlotTransaction(caller_root)          # root must already exist
stage = txn.stage(source_dir, "slot-a", digest)
if stage.ok:
    txn.verify()
    txn.activate()
    txn.rollback()                          # pointer back to retained slot
```

```bash
python -m canopy_features.atomic_updates.slot_transaction \
  --root <caller-root> --source <source-dir> --slot slot-a --digest <64-hex> stage
python -m canopy_features.atomic_updates.slot_transaction --root <caller-root> verify
python -m canopy_features.atomic_updates.slot_transaction --root <caller-root> activate
python -m canopy_features.atomic_updates.slot_transaction --root <caller-root> rollback
python -m canopy_features.atomic_updates.slot_transaction --root <caller-root> recover
```

Every CLI result is one JSON line; `status=BLOCKED` exits 2. `stage` without
`--source`, `--slot` and `--digest` is an argparse error. Nothing outside
`--root` is written in any action.

## Verification actually run at the exact branch head (branch-time pin)

- `python3 -m unittest tests.test_lacos_slot_transaction -v` — **16 tests, OK**
  (the original 14 plus post-rollback restart and failed-stage restart
  regressions; 1.467–1.954 s across two synthetic local runs).
  The original 14 cover success path, corrupt digest, staged-byte corruption,
  interrupted staging, rollback with and without a previous slot, concurrent
  owner, tampered marker, pointer mismatch, pointer-write failure, unsafe
  source/root/slot, file-count bound, duplicate stage and full CLI lifecycle.
- `python3 -m unittest discover -s canopy_features/atomic_updates/tests -v` —
  **32 tests, OK** (merged read-only contract unchanged).
- `python3 -m unittest tests.test_c100_reliability_checkpoint_path_type_guard -v`
  — **5 tests, OK**.
- `python3 tools/check_foundation.py` — **PASS** (required files, tagline and
  local Markdown links).

Tests are under `tests/`, so Foundation CI's `unittest discover -s tests`
collects them; no new CI context, workflow, dependency or required tool is
added. Real host and guest paths were never named as write targets.

## Resource impact and evidence labels

- `SYNTHETIC`: 16 in-process tests staged at most a few KiB in Windows
  `TemporaryDirectory` roots; 1.467–1.954 s across two runs of the targeted
  module. Bounds
  are structural (64 files / 1 MiB per file / 8 MiB total); no RSS, CPU,
  wakeup, boot or guest timing was measured.
- `NOT_RUN`: real Kinoite guest update, rpm-ostree/OSTree operation, reboot
  activation, stock-Plasma fallback, screen-reader behavior and visual
  acceptance are `NOT_RUN` (this change adds no UI or announcement).
- `BLOCKED`: real-guest execution remains blocked by the contract boundary and
  by the absence of a disposable Kinoite guest; no credentials or guest state
  were used.
- No background service, timer, poll loop, long-lived process or visual asset
  is added. The change does not trade stability, security, accessibility or
  approved visuals for a resource gain.

## Next milestones (not performed here)

1. Reviewed host adapter that maps the read-only handoff descriptions to a
   capable immutable deployment backend with explicit capability grants.
2. Real-guest validation on a disposable Kinoite system: signed commit,
   staged digest, retained checkpoint, reboot activation, stock Plasma
   fallback and post-reboot confirmation.
