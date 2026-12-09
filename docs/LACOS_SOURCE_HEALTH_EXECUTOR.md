# LacOS software-source health executor

**STATUS: REAL, BOUNDED FILESYSTEM TRANSACTION over digest-verified source evidence; policy evaluation is delegated unchanged to merged modules. NOT a package manager, signature verifier, guest test or grant of installation rights.**

Real guest: `BLOCKED/NOT_RUN`. Every published record carries the literal
`guest_acceptance = "NOT_RUN"`. A `READY` decision means only that the bounded,
digest-verified evidence snapshot satisfied the merged policy contract.

See also: [LACOS_SOFTWARE_SOURCES.md](LACOS_SOFTWARE_SOURCES.md),
[LACOS_SOFTWARE_CENTER.md](LACOS_SOFTWARE_CENTER.md),
[LACOS_VISION.md](LACOS_VISION.md),
[LACOS_IMMUTABLE_ARCHITECTURE.md](LACOS_IMMUTABLE_ARCHITECTURE.md),
[LACOS_ATOMIC_DEPLOYMENT_TRANSACTION.md](LACOS_ATOMIC_DEPLOYMENT_TRANSACTION.md),
[LACOS_FILESYSTEM_SNAPSHOT.md](LACOS_FILESYSTEM_SNAPSHOT.md),
[LACOS_SHELL_PACK_SWITCH_TRANSACTION.md](LACOS_SHELL_PACK_SWITCH_TRANSACTION.md),
[ROADMAP.md](ROADMAP.md).

## 1. Owned paths and non-overlap

This capability owns exactly four paths:

1. `canopy_features/source_health/__init__.py` — re-export only, no logic.
2. `canopy_features/source_health/executor.py` — implementation, frozen types,
   bounds, canonical durable documents, single-writer lock, read-only CLI.
3. `tests/test_lacos_source_health_executor.py` — CI-visible unittest module.
4. `docs/LACOS_SOURCE_HEALTH_EXECUTOR.md` — this document.

No existing file is modified. Imported and used unchanged:

- `canopy_features.backup_recovery.contract`: `safe_path`, `contained`,
  `valid_logical_path`, `parse_bounded_document`, `canonical_bytes`,
  `digest_bytes`, `BackupRecoveryError`, `MAX_DOC_BYTES` (1 MiB),
  `MAX_PATH_BYTES` (256).
- `canopy_features.software_sources.capability_manifest`: `evaluate_manifest`,
  `ECOSYSTEMS`, `ECOSYSTEM_IDS`, `CAPABILITIES_BY_ECOSYSTEM`,
  `FORBIDDEN_CAPABILITIES`, `ecosystem_decision` and the manifest bounds.
- `canopy_features.software_sources.source_probe`: `evaluate_probe`,
  `REQUIRED_FACT_KEYS`, `FACT_RULES`.

Explicitly **not modified**: `canopy_features/atomic_updates/**`,
`canopy_features/backup_recovery/**`, `canopy_features/shell_packs/**`,
`canopy_features/software_sources/**`, `canopy_features/software_center/**`,
`canopy_core/**`, `canopy_features/settings/shell_pack_selection.py`,
`canopy_features/security/pack_manifest_metadata.py`, `tools/check_shell_pack.py`,
`tools/shell_packs/**`, any `scratch/**` fixture, QML/C++/assets,
`.github/workflows/**`, `AGENTS.md`, `docs/ROADMAP.md`, branch protection and
PRs #151/#278/#279. No new required CI context is added.

## 2. Caller root layout

All paths are built from validated literals or exact `ECOSYSTEM_IDS`, then
checked with `safe_path()` and `contained()` before every create, read, copy,
rename or delete. Symlinked components, traversal names, absolute names,
non-strings and NUL are refused. No host path participates.

Read-only, caller-supplied evidence catalog (never written by the executor):

```
<catalog_root>/catalog_index.json
<catalog_root>/<ecosystem>/source.json
<catalog_root>/<ecosystem>/attestation.json
<catalog_root>/<ecosystem>/observations/   # 1..4 regular files, <=64 KiB each
```

`catalog_index.json` has exact keys `schema` (=1), `ecosystems` (the five IDs,
sorted) and `entries` (sorted `[logical_path, size, digest]` triples). The
caller pins the SHA-256 of the canonical index bytes with
`expected_index_digest`.

Durable root (every write stays inside it):

```
<root>/source_health.json                 # canonical generation-bumped journal
<root>/active_health.json                 # canonical pointer, publication boundary
<root>/.source_health.lock                # O_CREAT|O_EXCL, mode 0600
<root>/.source_health-*.tmp               # bounded temp files, fsync + os.replace
<root>/staging/<run>-<digest12>/          # bounded verified copy, removed on abort
<root>/health/<run>-<digest12>/           # retained prior pointer + verified copy
```

Journal keys (exact set, canonical bytes, schema 1): `schema`, `generation`,
`state`, `owner_nonce`, `token`, `run_id`, `index_digest`, `manifest_digest`,
`probe_digest`, `previous_pointer_digest`, `quarantined`, `reasons`.

Pointer keys (exact set, canonical bytes, schema 1): `schema`, `generation`,
`run_id`, `snapshot_digest`, `index_digest`, `probe_digest`, `ecosystems`,
`guest_acceptance`. `ecosystems` is keyed by the five exact IDs; each nested
entry has exactly `status` (`HEALTHY`|`QUARANTINED`), `grants` (allowed
capability strings) and `decision_digest` (64 hex). `guest_acceptance` is the
literal `NOT_RUN`.

Duplicate JSON keys, non-canonical bytes, oversize documents, wrong types,
unknown reason codes, bad digests/tokens/nonces and generation anomalies are
refused as `untrusted-durable-state`; untrusted bytes are never overwritten.
Every state write is temp-file + `fsync` + `os.replace` + parent-directory
`fsync`. Generation increases on every durable change (capped at 1024). A
restored pointer is re-serialized with a higher generation, never moved
backwards.

## 3. Public API

```python
from canopy_features.source_health.executor import (
    SourceHealthExecutor, SourceHealthError, HealthResult, HealthSnapshot,
    HealthEvidence, SCHEMA, STATES, REASON_CODES, digest_catalog, source_key, main,
)

digest = digest_catalog(catalog_root)
ex = SourceHealthExecutor(root, catalog_root, expected_index_digest=digest)
snap = ex.inspect()                              # read-only, no lock
r1 = ex.prepare()                                # token + owner_nonce
r2 = ex.evaluate(r1.token)                       # HEALTHY or DEGRADED pointer
r3 = ex.quarantine(r1.token, ("pacman",))        # revoke one ecosystem
r4 = ex.rollback(r1.token)                       # restore last known-good pointer
r5 = ex.cleanup(r1.token)                        # terminal -> CLEAN
r6 = ex.recover(owner_nonce=r1.owner_nonce)      # supervisor-only
```

Frozen dataclasses: `HealthEvidence` (ecosystem, provenance, signature,
`observations_digest`, exact eight boolean facts, observer), `HealthResult`
(state, status, reasons, generation, token, owner_nonce, snapshot_digest,
grants, `guest_acceptance="NOT_RUN"`, `.ok`, `.to_document()`), and
`HealthSnapshot` (read-only durable view with per-ecosystem status).

The CLI is deliberately narrow:

```text
python -m canopy_features.source_health.executor --root <root> inspect
python -m canopy_features.source_health.executor --root <root> recover --owner-nonce <nonce>
```

No CLI subcommand calls `prepare`, `evaluate`, `quarantine`, `rollback` or
`cleanup`: no trusted policy adapter can be injected from a shell. Each command
emits one bounded JSON line; `BLOCKED` exits 2. `recover` requires the exact
journal nonce and is supervisor-only (no force flag, PID guessing or polling).

## 4. State machine

States: `NONE`, `COLLECTING`, `COLLECTED`, `EVALUATING`, `HEALTHY`, `DEGRADED`,
`QUARANTINING`, `QUARANTINED`, `ROLLING_BACK`, `ROLLED_BACK`, `CLEAN`,
`ABORTED`, `NEEDS_REVIEW`, `UNKNOWN`. Terminal and restartable from:
`ROLLED_BACK`, `ABORTED`, `CLEAN`. `NEEDS_REVIEW` / `UNKNOWN` are frozen: only
`inspect()` and `recover()` are allowed.

| Current | Call | Preconditions / checks | Durable effect on success | Failure path |
|---|---|---|---|---|
| `NONE`, `ROLLED_BACK`, `ABORTED`, `CLEAN` | `prepare()` | safe/contained roots; canonical catalog index with caller-pinned digest; every entry size/digest matches; exactly five ecosystem dirs; no stale staging; retained-pointer consistency; token + owner nonce; write `COLLECTING` before first copy | bounded copy into `staging/`; rehash every file; write `COLLECTED`; pointer untouched | `ABORTED`, staging removed, pointer untouched |
| `COLLECTED` | `evaluate(token)` | exact token; rehash staged bytes; assemble bounded manifest; call merged `evaluate_manifest`; build digest-verified facts; call merged `evaluate_probe`; assert `NOT_RUN`; write `EVALUATING` before publish | promote staging to `health/`; atomic pointer replace (**only commit point**): all five `READY` gives `HEALTHY` grants, any blocked gives `DEGRADED` with those ecosystems `QUARANTINED` | policy failure: `ABORTED`; pointer/rename failure: undo promote, `ABORTED`, or `NEEDS_REVIEW` if undo incomplete |
| `HEALTHY`, `DEGRADED` | `quarantine(token, ecosystems)` | exact token; subset of exact IDs; pointer matches journal run/snapshot; write `QUARANTINING` | pointer re-published with named ecosystems `QUARANTINED` and empty grants, higher generation; retained bytes unchanged | pointer failure: restore prior pointer with higher generation, `ABORTED` or `NEEDS_REVIEW` |
| `HEALTHY`, `DEGRADED`, `QUARANTINED` | `rollback(token)` | exact token; pointer run/digest match journal; retained prior `pointer.json` digest matches `previous_pointer_digest` | pointer restored from retained prior document with **bumped** generation (or removed for first publication); journal `ROLLED_BACK`; no retained snapshot deleted | prior missing/mismatch: `NEEDS_REVIEW`, pointer unchanged |
| `ROLLED_BACK`, `ABORTED`, `CLEAN` | `cleanup(token)` | exact token; terminal state; bounded temp/staging list | remove `.tmp` files and staging; retained `health/` snapshots not deleted; journal `CLEAN` | required cleanup failure: `NEEDS_REVIEW` |
| any nonterminal | `recover(owner_nonce)` | supervisor-only nonce equality; lock rotation; durable bytes only | `COLLECTING`/`COLLECTED`/`EVALUATING` without matching pointer: `ABORTED`, staging removed. `EVALUATING` with pointer + retained snapshot digest: `HEALTHY`/`DEGRADED`; a pointer generation ahead of the interrupted journal is accepted only when run/digests, retained bytes and decision digests match, and the rebuilt journal generation is raised to at least the pointer generation. `ROLLING_BACK` with pointer on previous snapshot: `ROLLED_BACK`; the retained snapshot is located by the journal's previous-pointer digest (or the neutral snapshot for a first publication), because a restored pointer already belongs to the prior snapshot. `QUARANTINING` with pointer quarantined: `QUARANTINED`. A stale lock with no journal is rotated when the pointer is also absent and the recorded writer PID is known to be dead; a live-owner lock stays `BLOCKED/concurrent-source-health-owner` | disagreement, untrusted bytes, stale nonce, live lock owner or unknown lock owner: `NEEDS_REVIEW` / `UNKNOWN` / `BLOCKED`, no journal or pointer writes |

The `active_health.json` replace is the only publication commit. The directory
promote before it is undoable; the journal after it is reconstructible from the
pointer plus retained bytes during `recover()`. One `O_CREAT|O_EXCL` lock
serialises writers; a competing writer receives
`concurrent-source-health-owner` and changes no byte. Tokens are one-use per
phase; stale, wrong or spent tokens are refused.

## 5. Fail-closed rules and bounds

- **Catalog:** exact five-ecosystem set, canonical index, caller-pinned digest,
  every regular file rehashed (size + SHA-256) before copy and again before
  evaluation. A symlink, duplicate name, traversal, absolute path, empty
  observation set, extra file or bound overrun fails before any policy call or
  pointer write.
- **Manifest:** assembled only from digest-verified `source.json` documents;
  merged `evaluate_manifest()` decides. Forbidden capabilities
  (`core_mutation`, `host_repo_mixing`, `foreign_repo_mix`, `partial_upgrade`,
  `privileged`, `telemetry`, `paid_tier`, `always_on`) can never appear. A
  `ManifestReport` that is not `ok` blocks with zero pointer writes.
- **Attestation:** observer is `guest-probe-readonly` or `synthetic`;
  provenance and signature are in the exact allowed set for that ecosystem;
  `observations_digest` equals the recomputed canonical inventory;
  `guest_executed=True`, unknown `evidence_class`, non-boolean facts, a missing
  fact key or an observer/evidence mismatch is refused.
- **Probe:** merged `evaluate_probe()` is called unchanged with
  `context="guest"`, `guest_executed=False`,
  `evidence_class="guest-readonly"` or `"synthetic"`, and the exact eight
  booleans plus provenance. The result's `guest_acceptance` must be `NOT_RUN`;
  otherwise the executor freezes into `NEEDS_REVIEW`.
- **Publication:** grants are advisory "declared-ready" tuples only; blocked
  ecosystems are `QUARANTINED` with empty grants. Nothing installs, launches or
  contacts a package manager, repository, network path or process.
- **Durable trust:** duplicate key, non-canonical bytes, wrong schema, bad
  digest/token/nonce, oversize document or pointer/journal mismatch is never
  trusted or overwritten.
- **Bounds:** 5 ecosystems exactly; <=4 observations/ecosystem; <=64 KiB per
  observation; <=256 KiB/ecosystem; <=1 MiB per canonical document and catalog
  index; <=4 retained snapshots; <=16 transient files; <=1024 generations;
  <=16 reasons per result (<=64 bytes each); <=64 KiB copy chunks; <=8 MiB
  journal; <=16 fact keys. Oversize input fails before policy calls or pointer
  writes.
- **Stable reason codes:** `ok`, `unsafe-root`, `unsafe-catalog`,
  `concurrent-source-health-owner`, `untrusted-durable-state`,
  `invalid-catalog-index`, `index-digest-mismatch`,
  `catalog-digest-mismatch`, `invalid-source-manifest`, `invalid-attestation`,
  `observations-digest-mismatch`, `observer-not-allowed`,
  `provenance-unknown`, `signature-scheme-unknown`, `facts-not-guest`,
  `guest-execution-claimed`, `stale-token`, `stale-owner-nonce`,
  `pointer-mismatch`, `pointer-publish-failed`, `promote-failed`,
  `restore-failed`, `missing-retained-snapshot`, `quarantine-failed`,
  `generation-limit-exceeded`, `catalog-bound-exceeded`,
  `retained-limit-exceeded`, `staging-aborted`, `no-transaction`,
  `resumable-transaction`.

## 6. Evidence labels and exclusions

- `SYNTHETIC`: all 18 planned/current unit tests use tiny canonical files in
  `TemporaryDirectory` roots and an in-test fake observer.
- `NOT_RUN`: real signature/provenance verification, guest acceptance,
  package-manager execution, compiled Qt, screen-reader announcements and
  visual acceptance.
- `BLOCKED`: real installation grants and immutable-core deployment.

No UI, announcement, service, timer, poll loop, socket, network client, VM or
host/guest probe is added. This is a bounded, caller-rooted filesystem
capability following the same pattern as the merged #769/#771/#773 executors.

## 7. Next milestones (not performed here)

1. Reviewed in-guest read-only evidence collector with real guest-bounded
   observation bytes.
2. Real signature/provenance verification under a signed trust policy.
3. Software Center search/install/rollback runtime consuming the pointer.
4. Repeated crash-injection evidence with an independent reviewer.
5. Owner visual/acceptance sign-off.

No merge, approval, release or operational installation permission is claimed
by this document or its tests.
