# LacOS filesystem snapshot / staged restore executor

**Status: REAL, BOUNDED FILESYSTEM CAPABILITY — host-local synthetic fixtures
only. NOT A RELEASED GUEST FEATURE.** This module executes snapshot creation,
content verification, retention and staged restore inside a caller-supplied
store root. It never writes a live owner-data path, an immutable system path,
an atomic deployment or any path outside that root. Real Kinoite/the superseded desktop environment guest
application and promotion remain `BLOCKED` / `NOT_RUN`.

## What was audited and why this is a distinct capability

At exact tip `d423b49571d2e8b6efa998c92f6199d309fbeb79` the merged LacOS
modules are read-only-first *contracts*: `software_center/center.py` describes
capabilities, `software_sources` probes/proves source metadata,
`app_isolation` describes policy, and `backup_recovery` provides bounded
`contract.py`, `integrity.py`, `checkpoint.py` and `restore.py` value types and
decisions. None of them copies bytes. `canopy_features/atomic_updates` is a
sibling worker's ownership and is untouched; this change only mirrors the
already-merged `RollbackCheckpointView` gate.

This document adds the missing *executor*: actual bounded file copies, content
digests, an atomically published manifest, a durable sealed checkpoint,
retention pruning, fail-closed re-verification, and a staged restore that uses
the existing `evaluate_restore` decision function before any write.

## Owned paths

- `canopy_features/backup_recovery/snapshot_executor.py` (new)
- `canopy_features/backup_recovery/__init__.py` (re-export only)
- `tests/test_lacos_filesystem_snapshot.py` (new, visible to Foundation CI)
- `docs/LACOS_FILESYSTEM_SNAPSHOT.md` (new)
- `docs/LACOS_BACKUP_RECOVERY.md` (status/scope correction only)

Nothing in `canopy_core`, QML, compiled assets, CI workflows or
`canopy_features/atomic_updates` is modified.

## Importable API

```python
from canopy_features.backup_recovery import (
    SnapshotExecutor, SourceSpec, ProvenanceRecord, build_plan,
    RollbackCheckpointView,
)

executor = SnapshotExecutor(store_root, source_root, max_snapshots=4)
plan = build_plan("daily_set", "deploy_one", (
    SourceSpec("notes", "notes.txt", "owner_data"),
))
provenance = ProvenanceRecord(
    "daily_set", "deploy_one", "SYNTHETIC", "2026-11-28T00:00:00Z", "")
created = executor.create("snap001", plan, provenance, "deploy_one")
checked = executor.verify("snap001")     # status, record, checkpoint, reasons
outcome = executor.restore("snap001", "stage_one", "deploy_one")
```

`store_root` and `source_root` are always caller-supplied. `safe_path`
resolves them absolutely and refuses NUL, `..`, non-strings, and a symlink at
*any* existing component. The only durable paths created are
`<store>/snapshots/<id>/...` and `<store>/restore/<name>/...`, both proven
contained under the store by `contained()` before every write or deletion.

## CLI

```sh
python -m canopy_features.backup_recovery.snapshot_executor \
  --store <store_root> create --source <source_root> --snapshot-id snap001 \
  --plan plan.json --provenance provenance.json --deployment deploy_one

python -m canopy_features.backup_recovery.snapshot_executor \
  --store <store_root> verify --snapshot-id snap001

python -m canopy_features.backup_recovery.snapshot_executor \
  --store <store_root> restore --snapshot-id snap001 \
  --restore-name stage_one --deployment deploy_one [--ack notes]

python -m canopy_features.backup_recovery.snapshot_executor --store <store_root> list
python -m canopy_features.backup_recovery.snapshot_executor --store <store_root> prune
```

Each command emits one bounded JSON object with `status` and reason codes and
returns non-zero unless `status == OK`. The plan and provenance JSON documents
are the canonical documents produced by the merged contract module; duplicate
JSON keys, non-finite constants, oversize documents and wrong schema are
refused by `parse_bounded_document` / `parse_plan_document`.

## On-disk layout and durability

```
<store>/snapshots/<id>/
  files/<declared relative path>     # bounded byte-for-byte copies
  state/backup_checkpoint.json       # CheckpointJournal, begin() then seal()
  snapshot.json                      # canonical record (plan/prov/manifest/docs)
  snapshot.json.sha256               # digest of the exact manifest bytes
<store>/snapshots/.in_progress-<id>/ # incomplete; refused until aborted
<store>/restore/<name>/               # staged output only; review required
```

Publication order is: stage directory → bounded copy with per-file digest
check → `CheckpointJournal.begin()`/`seal()` → fsync + atomic manifest and
sidecar writes → full re-verification of the staged tree → `os.replace()` of
the directory into its final name → retention pruning. A crash before the
rename leaves only an `.in_progress-` directory; `in_progress()` reports it,
every `create()` refuses while one exists, and `abort_interrupted(id)` removes
only that directory. A crash inside an atomic write leaves no partial manifest
at the final name.

## Fail-closed verification

`verify()` performs all of the following before any restore is allowed:

1. Manifest sidecar digest equals the SHA-256 of the exact canonical bytes;
   duplicate keys, non-canonical JSON and wrong types are refused.
2. Snapshot id, plan id, deployment label and `captured_at` agree across the
   embedded plan, provenance and manifest documents.
3. The sealed checkpoint's `integrity_digest`, `provenance_digest`,
   deployment label and recomputed checkpoint digest match the manifest.
   A rolled-back or unsealed checkpoint is refused.
4. Every staged file is re-hashed in bounded chunks: size **and** SHA-256 must
   match its manifest entry. `MISSING`, `MISMATCH`, `UNSAFE_PATH` and
   `OVERSIZE` all downgrade the result to `REFUSE`.

`restore()` additionally calls the merged `evaluate_restore()` with the
verified checkpoint, plan, provenance and manifest. A deployment change,
owner-data conflict without explicit acknowledgement, denied root segment,
unpinned rollback view, invalid `restore/<name>` target, or any failed verify
gate prevents file creation. Restore writes only into a fresh dedicated
staging directory, re-hashes every copied byte, and deletes that directory if
any copy diverges. It always ends with the contract's
`REVIEW_REQUIRED before any promotion` step; no code here promotes a file.

## Retention and rollback

Retention is a caller-supplied bound (default 4, maximum 16). Pruning sorts
verified snapshots by `(captured_at, snapshot_id)` and removes only the oldest
directories beyond the limit. If any candidate directory is untrusted, pruning
returns `RETENTION_BLOCKED` and deletes nothing. Pre-existing staged restore
directories are not pruned.

A pinned rollback checkpoint is required by `RollbackCheckpointView`. An
unpinned view refuses both create and restore with `ROLLBACK_NOT_PINNED`.
A rollback marker written by `CheckpointJournal.mark_rollback()` makes verify
and restore refuse with `ROLLBACK_IN_FLIGHT` until a reviewed host settles it.
No code imports or mutates the sibling atomic-updates module.

## Tests and verification

`tests/test_lacos_filesystem_snapshot.py` has 14 unittest cases: success
round-trip, corrupt payload digest, missing file, corrupt manifest sidecar,
tampered checkpoint digest, interrupted snapshot plus abort and refusal,
interrupted atomic manifest write, rollback view refusal, retention pruning,
deployment change, owner-data conflict/acknowledgement, hostile paths and
types, in-flight rollback checkpoint, and a full CLI round-trip.

```sh
python -m unittest -v tests.test_lacos_filesystem_snapshot
python tools/check_foundation.py
```

Result on this host at the PR head: 14/14 `OK`; foundation check `PASS`.

## Resource / evidence note

- **SYNTHETIC:** 14 host-local unittest cases in 2.741 s on the final head
  with temporary directories and two small text fixtures. Bounded work only: 64 KiB copy
  chunks, 8 MiB per file, 64 sources, 1 MiB documents, at most 16 retained
  snapshots. No guest, deployment, package database or mount was contacted.
- **NOT_RUN:** real Kinoite/the superseded desktop environment guest backup/restore, live owner-data
  throughput, real device I/O, real runtime RSS/CPU profile, and screen-reader
  announcements (this change has no UI and emits no announcements).
- No stability, security, accessibility or approved visual behavior is traded
  for a minor gain: this is pure Python with no service, polling, threads or
  compiled/visual input. Fail-closed checks add bounded I/O, not unbounded
  background work.

## Limitations

Not a real-guest restore tool and not a promotion mechanism: no encryption,
deduplication, cross-process locking, guest probe, real deployment inspection
or Qt/host wiring. Promotion from `restore/<name>` to any live path stays an
owner-reviewed, out-of-scope action.
