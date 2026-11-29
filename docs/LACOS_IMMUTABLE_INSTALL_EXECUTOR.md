# LACOS immutable install/rollback executor

**STATUS: REAL, BOUNDED FILESYSTEM INSTALL/ROLLBACK TRANSACTION over caller
roots; slot and snapshot semantics are delegated unchanged to merged executors.
NOT a host installer, package manager, signature verifier, guest test or grant
of installation rights.** Real guest: `BLOCKED`/`NOT_RUN`.

This document describes `canopy_features/immutable_install/executor.py`, added
together with its package export and CI-visible test module. It consumes the
frozen source-health pointer document by path and schema; it does **not**
import or depend on a source-health module, and no health PR is merged by this
change. A `HEALTHY` pointer only means the bounded, digest-verified health
snapshot satisfies the merged policy contract.

## Owned paths and non-overlap

Exactly four paths are owned by this change; no existing file is edited:

1. `canopy_features/immutable_install/__init__.py` — re-export only.
2. `canopy_features/immutable_install/executor.py` — implementation.
3. `tests/test_lacos_immutable_install_executor.py` — 22 unittest cases,
   including four real child-process interruption probes.
4. `docs/LACOS_IMMUTABLE_INSTALL_EXECUTOR.md` — this document.

Imported or referenced but **not modified**: `canopy_features/atomic_updates/**`,
`canopy_features/backup_recovery/**`, `canopy_features/shell_packs/**`,
`canopy_features/software_sources/**`, `canopy_features/source_health/**`,
`canopy_core/**`, `tools/check_foundation.py`, `.github/workflows/**`,
`AGENTS.md`, `docs/ROADMAP.md`, all QML/C++/assets, any `scratch/**` fixture
owned by another worker, and named PR holds #151/#278/#279. No PR #774 or #775
path is touched.

Local links that resolve at the implementing tip:
[LACOS immutable architecture](LACOS_IMMUTABLE_ARCHITECTURE.md),
[atomic deployment transaction](LACOS_ATOMIC_DEPLOYMENT_TRANSACTION.md),
[filesystem snapshot](LACOS_FILESYSTEM_SNAPSHOT.md),
[backup and recovery](LACOS_BACKUP_RECOVERY.md),
[atomic updates](LACOS_ATOMIC_UPDATES.md),
[shell pack switch transaction](LACOS_SHELL_PACK_SWITCH_TRANSACTION.md),
[software sources](LACOS_SOFTWARE_SOURCES.md),
[roadmap](ROADMAP.md). The source-health executor document is deliberately not
linked because it is not present at the implementing tip.

## Caller inputs (read-only)

```
<health_root>/active_health.json   # canonical frozen source-health pointer, schema 1
<bundle_root>/...                  # 1..64 regular files, SlotTransaction-compatible
<data_root>/...                    # caller data named by the merged BackupPlan
```

`health_root`, `bundle_root` and `data_root` are separate caller-owned paths.
The health pointer's exact key set is `schema`, `generation`, `run_id`,
`snapshot_digest`, `index_digest`, `probe_digest`, `ecosystems`,
`guest_acceptance`; each of the five exact ecosystem entries has `status`,
`grants`, `decision_digest`. `guest_acceptance` must be the literal `NOT_RUN`.
The pointer is parsed and re-hashed, never written. The selected ecosystem must
be `HEALTHY`; every declared capability must be in that entry's grants and
absent from the merged `FORBIDDEN_CAPABILITIES`. Grants are advisory for this
filesystem transaction only and are never installation permission.

## Caller-root layout (all writes stay inside)

```
<root>/immutable_install.json      # canonical generation-bumped journal
<root>/active_install.json         # canonical pointer = sole install commit point
<root>/.immutable_install.lock     # O_CREAT|O_EXCL, mode 0600, one writer
<root>/.immutable_install-*.tmp    # bounded temp files, fsync + replace
<root>/slot/                       # dedicated SlotTransaction root
<root>/snapshot/                   # dedicated SnapshotExecutor store root
<root>/retained_inputs/input.json  # bounded plan/provenance/source retention
<root>/retained_pointers/*.json    # bounded prior install pointer retention (<=4)
```

The last two directories are implementation retention needed to reconstruct a
cross-process transaction and to restore the exact prior pointer; they stay
inside the root and are bounded. Journal keys (schema 1, exact set, canonical
bytes): `schema`, `generation`, `state`, `owner_nonce`, `token`, `install_id`,
`version`, `ecosystem`, `slot`, `bundle_digest`, `health_digest`, `snapshot_id`,
`snapshot_digest`, `previous_pointer_digest`, `capabilities`, `reasons`.
Pointer keys (schema 1, exact set): `schema`, `generation`, `install_id`,
`version`, `ecosystem`, `slot`, `bundle_digest`, `health_digest`, `snapshot_id`,
`snapshot_digest`, `guest_acceptance` (`NOT_RUN`). Derived names use only
digests: `slot = "slot-" + bundle_digest[:12]`,
`snapshot_id = "snap_" + bundle_digest[:16]`,
`restore_name = "restore_" + bundle_digest[:12]`.

Duplicate JSON keys, non-canonical bytes, non-finite constants, oversize
documents, wrong types, unknown reason codes, bad digests/tokens/nonces and
generation anomalies are refused as `untrusted-durable-state`; untrusted bytes
are never overwritten. Every write is temp-file + `fsync` + `os.replace` +
parent-directory fsync (directory fsync is a no-op on Windows, where the OS
does not expose directory handles). Generation increases on every durable
change (capped at 1024); a restored pointer is re-serialized at a higher
generation. A terminal journal's `previous_pointer_digest` still names the
retained prior bytes; terminal validation accepts one deliberate difference —
a strictly higher generation on an otherwise byte-identical restored pointer —
and refuses every other field change, so post-rollback `inspect`, `recover` and
a follow-up `prepare` remain consistent.

## Public API

```python
from canopy_features.immutable_install.executor import (
    ImmutableInstallExecutor, ImmutableInstallError, InstallBundle,
    InstallResult, InstallSnapshot, digest_install_source, install_key,
    SCHEMA, STATES, REASON_CODES, main,
)

digest = digest_install_source(bundle_root)
ex = ImmutableInstallExecutor(root, health_root)
bundle = InstallBundle("inst-calc-001", "v1.2.0", "flatpak_flathub",
                       bundle_root, digest, ("install", "permissions"))
snap = ex.inspect()
r1 = ex.prepare(bundle, plan, provenance, data_root, "dep-001")
r2 = ex.checkpoint(r1.token)
r3 = ex.activate(r2.token)
r4 = ex.rollback(r3.token)
r5 = ex.cleanup(r4.token)
r6 = ex.recover(owner_nonce=r1.owner_nonce)
```

`plan` and `provenance` are merged `BackupPlan` / `ProvenanceRecord` records (or
their canonical documents); no new schema is introduced. CLI is read-only and
supervisor-only: `python -m canopy_features.immutable_install.executor --root
<root> inspect` and `... recover --owner-nonce <nonce>`. No mutating subcommand
exists, no policy or data source can be injected from a shell, each command
prints one bounded JSON line, and `BLOCKED` exits 2.

## State machine

States: `NONE`, `PREPARING`, `PREPARED`, `CHECKPOINTING`, `CHECKPOINTED`,
`ACTIVATING`, `ACTIVE`, `ROLLING_BACK`, `ROLLED_BACK`, `CLEAN`, `ABORTED`,
`NEEDS_REVIEW`, `UNKNOWN`. `ROLLED_BACK`, `ABORTED`, `CLEAN` are terminal and
restartable; `NEEDS_REVIEW` and `UNKNOWN` are frozen (only `inspect`/`recover`).

| Current | Call | Durable effect on success | Failure path |
|---|---|---|---|
| `NONE`/`ROLLED_BACK`/`ABORTED`/`CLEAN` | `prepare` | health + capability + digest gates; `SlotTransaction.stage()` into `<root>/slot/`; journal `PREPARED`, token/nonce; pointer untouched | slot staging recovered, journal `ABORTED`, pointer untouched |
| `PREPARED` | `checkpoint` | health digest re-pinned; `SnapshotExecutor.create()` + `.verify()`; journal `CHECKPOINTED` with snapshot digest | slot recovered, journal `ABORTED`, no pointer |
| `CHECKPOINTED` | `activate` | bundle and snapshot re-verified; `SlotTransaction.verify()`/`.activate()`; atomic replace of `active_install.json` (**only commit point**); journal `ACTIVE` | pointer failure → slot rollback + `ABORTED`; slot rollback failure → `NEEDS_REVIEW` |
| `ACTIVE` | `rollback` | `SlotTransaction.rollback()`; `SnapshotExecutor.restore()` into `<root>/snapshot/restore/<restore_name>/` and re-verify; prior pointer re-serialized at higher generation or removed; journal `ROLLED_BACK` | missing/mismatched bytes → `NEEDS_REVIEW`, pointer unchanged |
| terminal | `cleanup` | delete own temp files, stale slot staging, retained transaction inputs; journal `CLEAN` | required failure → `NEEDS_REVIEW` |
| any nonterminal | `recover(owner_nonce)` | exact nonce, lock rotation; abort uncommitted runs, prove committed `ACTIVE`, or finish `ROLLING_BACK` from retained pointer bytes | disagreement/untrusted bytes → `NEEDS_REVIEW`/`UNKNOWN`, no writes |

One `O_CREAT|O_EXCL` lock per root; a competing writer receives
`concurrent-install-owner` and changes no byte. Every writer records a valid
owner nonce in the lock before its first journal write: follow-up phases reuse
the journal nonce and `prepare` generates a fresh one. A real child-process
crash therefore leaves a lock whose nonce is the owner identity, not an empty
string. `recover` alone may rotate a stale lock and never guesses a live PID:
it requires the exact journal nonce; if the journal was not yet committed, it
requires the exact nonce persisted in the lock and leaves the prior terminal
journal and pointer byte-identical. An empty or malformed lock nonce is never
rotated. Tokens are one-use per phase; stale, wrong and spent tokens are
refused. Health, digest, capability and cross-artifact gates are unchanged.
Cross-artifact invariants require journal `bundle_digest` == slot marker target
digest == install pointer `bundle_digest`, journal/pointer health and snapshot
digests to agree, and active slot/pointer agreement. Any disagreement freezes
into `NEEDS_REVIEW` without writes.

## Fail-closed rules and bounds

- **Health:** exact canonical pointer schema, guest `NOT_RUN` literal, pinned
  digest re-checked on every phase; forged guest claims, missing fields and
  non-`HEALTHY` selections block before any pointer write.
- **Bundle:** exact five-ecosystem set; caller-pinned digest re-derived with
  `digest_install_source()` before stage and re-derived before activation;
  duplicate/traversal/symlink/absolute names and bound overruns fail closed.
- **Capabilities:** bounded ASCII tokens (≤8 items, ≤64 chars), each in the
  selected ecosystem's grants and absent from `FORBIDDEN_CAPABILITIES`.
- **Snapshot:** merged create/verify/restore decide; sealed checkpoints only;
  restores are staged products and never written to a live data path.
- **Durable trust:** duplicate keys, non-canonical bytes, wrong schema, bad
  digests/tokens/nonces and oversize documents are never trusted or overwritten.
- **Bounds:** one transaction per root; ≤8 retained slots (merged `MAX_SLOTS`);
  ≤4 retained snapshots (merged default); ≤64 bundle files, ≤1 MiB per file,
  ≤8 MiB total (merged slot bounds); ≤64 snapshot sources, 1 MiB documents,
  256-byte logical paths (merged contract bounds); ≤8 capabilities;
  ≤16 reasons (≤64 bytes each); ≤1024 generations; ≤64 KiB copy chunks
  (delegated); no service, thread, poll loop, timer or long-lived process.
- **Stable reason codes** (closed set): `ok`, `unsafe-root`, `unsafe-bundle`,
  `unsafe-data-source`, `unsupported-ecosystem`, `concurrent-install-owner`,
  `untrusted-durable-state`, `health-pointer-missing`, `health-untrusted`,
  `health-not-healthy`, `capability-not-granted`, `forbidden-capability`,
  `bundle-digest-mismatch`, `slot-digest-mismatch`, `slot-state-mismatch`,
  `slot-activation-failed`, `slot-rollback-failed`, `snapshot-failed`,
  `snapshot-unverified`, `staged-restore-failed`, `pointer-mismatch`,
  `pointer-publish-failed`, `stale-token`, `stale-owner-nonce`,
  `generation-limit-exceeded`, `retained-limit-exceeded`, `staging-aborted`,
  `resumable-transaction`, `no-transaction`, `recovery-required`.
  Underlying merged reasons are mapped into this set; no raw untrusted string
  is emitted or persisted.

## Resource / evidence labels

`SYNTHETIC`: all 22 temp-directory unit tests (including four real child
processes that exit at pinned durable writes via `os._exit(97)`), injected
failure doubles and the full-suite delta. `NOT_RUN`: real signature/provenance verification, guest
acceptance, package-manager execution, compiled Qt, screen-reader announcements,
visual acceptance, reboot activation, stock-Plasma fallback and real-runtime
resource measurement. `BLOCKED`: real core/immutable deployment and release
approval. No UI, announcement, daemon, service or workflow is added. Stdlib
only; bounded I/O delegated to merged executors; no new dependency, status
check or required CI context. No performance win is claimed.

Next milestones (not performed here): reviewed signed host adapter, real
Kinoite reboot and rollback evidence, Software Center runtime consuming staged
installs, signed provenance and owner release approval. No merge, approval or
release is claimed by this change.
