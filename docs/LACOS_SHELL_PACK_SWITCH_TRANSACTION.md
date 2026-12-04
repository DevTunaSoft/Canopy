# Caller-rooted Shell Pack switching transaction

**STATUS: REAL, BOUNDED FILESYSTEM TRANSACTION; host lifecycle is injected and inert in tests. NOT a compiled switcher, NOT a release/guest feature.**

`Real guest: BLOCKED/NOT_RUN`. Native live switching stays `AWAITING_WIRING`; signed provenance and third-party execution stay `BLOCKED`.

This capability is the executable filesystem half of the sequencing step described in [LACOS_VISION.md](LACOS_VISION.md). It stages real bytes, publishes a durable pointer and rolls it back under a caller-supplied root only. It never loads QML, starts a process, writes a real config or deployment path, contacts a compositor, or signs code. The [immutable-host boundary](LACOS_IMMUTABLE_ARCHITECTURE.md) is unchanged; see also [SHELL_PACK_ARCHITECTURE.md](SHELL_PACK_ARCHITECTURE.md), [LACOS_ATOMIC_DEPLOYMENT_TRANSACTION.md](LACOS_ATOMIC_DEPLOYMENT_TRANSACTION.md) and [LACOS_FILESYSTEM_SNAPSHOT.md](LACOS_FILESYSTEM_SNAPSHOT.md).

## Owned paths and non-overlap

Owned by this change (new files only):

- `canopy_features/shell_packs/__init__.py` — re-export only.
- `canopy_features/shell_packs/switch_transaction.py` — implementation and read-only CLI.
- `tests/test_lacos_shell_pack_switch_transaction.py` — CI-visible unittest module.
- `docs/LACOS_SHELL_PACK_SWITCH_TRANSACTION.md` — this document.

Not touched: `canopy_features/atomic_updates/*`, `docs/LACOS_ATOMIC_UPDATES.md`, `docs/LACOS_ATOMIC_DEPLOYMENT_TRANSACTION.md`, `tests/test_lacos_slot_transaction.py`, `canopy_features/backup_recovery/*`, `docs/LACOS_BACKUP_RECOVERY.md`, `docs/LACOS_FILESYSTEM_SNAPSHOT.md`, `tests/test_lacos_filesystem_snapshot.py`, `canopy_core/**`, `canopy_features/settings/shell_pack_selection.py`, `canopy_features/security/pack_manifest_metadata.py`, `tools/check_shell_pack.py`, `tools/shell_packs/**`, `.github/workflows/**`, QML/artwork, branch protection and named holds.

## Caller root layout

All paths are built with `safe_path()` and checked with `contained(path, root)` before every create, write, rename or delete. Symlinked components and traversal names are refused.

```text
<root>/pack_switch.json                  canonical generation-bumped journal (phase authority)
<root>/active_pack.json                  canonical pointer = activation boundary
<root>/.pack_switch.lock                 O_CREAT|O_EXCL single writer, 0600
<root>/.pack_switch-*.tmp                bounded temp files, fsync + os.replace
<root>/staging/<pack-key>-<digest12>/    bounded copy, removed on abort/cleanup
<root>/packs/<pack-key>-<digest12>/      retained verified pack bytes; never pack-written
```

`<pack-key>` is `pack-` plus the first 16 hex characters of `SHA-256(pack_id)`; reserved dots, case tricks and separators cannot influence a directory name. Human ids live only in canonical documents.

Journal keys (schema `1`, exact set): `schema`, `generation`, `state`, `owner_nonce`, `token`, `target_pack`, `target_digest`, `previous_pack`, `previous_digest`, `manifest`, `previous_manifest`, `retired_packs`, `reasons`. Pointer keys (schema `1`, exact set): `schema`, `pack_id`, `manifest_digest`, `generation`.

## API

```python
from canopy_features.shell_packs.switch_transaction import (
    PackSwitchTransaction, PackSwitchError, SwitchTxnResult,
    PackSource, PackLifecycleHost, SwitchSnapshot,
    digest_pack_source, pack_key, SCHEMA, STATES, main,
)

source = PackSource(
    pack_id="org.example.canopy.beta",
    source_root=catalog_root / "beta-pack",
    expected_manifest_digest=digest_pack_source(catalog_root / "beta-pack"),
    builtin=False,
)
txn = PackSwitchTransaction(root, catalog_root, {source.pack_id: source},
                            host=trusted_shell_host)

snapshot = txn.inspect()                       # read-only durable view, no lock
token = txn.prepare("org.example.canopy.beta").token
result = txn.activate(token)
result = txn.rollback(token)                   # only while ACTIVE
result = txn.cleanup(token)                    # from terminal states
result = txn.recover(owner_nonce=journal_owner_nonce)  # supervisor only
```

`PackSource`, `SwitchTxnResult` and `SwitchSnapshot` are frozen dataclasses; `SwitchTxnResult` carries `state`, `status` (`OK`/`BLOCKED`), `reasons`, `generation`, `token` and `manifest_digest`. `ok` is true only for `OK`. `PackSwitchError(ValueError)` carries a bounded `.reason`; no raw exception from untrusted input escapes. `PackLifecycleHost` is a small protocol: required `switch(pack_id) -> SwitchResult` (the frozen result from `canopy_core.shell_host`) and optional `stop()` / `release_inactive(pack_id)`. The host must already be validated; the transaction never constructs or imports a UI adapter. `catalog_root` is runtime-checked, each `source_root` must be contained under it, and the catalog is copied (16-entry cap).

Read-only CLI (no host adapter can be injected safely from a shell, so no mutating command exists):

```text
python -m canopy_features.shell_packs.switch_transaction --root <root> inspect
python -m canopy_features.shell_packs.switch_transaction --root <root> recover --owner-nonce <nonce>
```

Each command emits one bounded JSON line; `BLOCKED` exits 2.

## State machine

States: `NONE`, `PREPARING`, `PREPARED`, `ACTIVATING`, `ACTIVE`, `ROLLING_BACK`, `ROLLED_BACK`, `CLEAN`, `ABORTED`, `NEEDS_REVIEW`, `UNKNOWN`. `ABORTED`, `ROLLED_BACK` and `CLEAN` are stable terminal states from which a new `prepare()` may start after the retained pointer is validated. `NEEDS_REVIEW` is frozen: only `inspect()` and `recover()` are allowed; repair happens out of band or in a new caller root.

| Current | Call | Preconditions / checks | Durable effect on success | Failure path |
|---|---|---|---|---|
| `NONE`, `ACTIVE`, `ROLLED_BACK`, `ABORTED`, `CLEAN` | `prepare(target)` | exact `PackSource`; id validation; reserved-id rule; containment; manifest + digest; no stale staging; pointer validated; one-use ledger token; `PREPARING` journal before the first copy | bounded copy into `staging/`; rehash; `PREPARED` journal with manifest and target digest; pointer untouched | `ABORTED`, staging removed, ledger rolled back, pointer untouched |
| `PREPARED` | `activate(token)` | exact token; rehash every staged byte; identity from validated manifest; `ACTIVATING` journal before host call; host `switch(target)` and verified `active_id` | atomic directory rename into `packs/`; atomic pointer replace (commit point); ledger commit; `ACTIVE` journal | host failure → host attempted restore + `ABORTED`; rename/pointer failure → undo rename and host restore + `ABORTED`, or `NEEDS_REVIEW` if undo/restore incomplete |
| `ACTIVE` | `rollback(token)` | exact token; `ROLLING_BACK` journal; pointer matches target pack, digest and generation; retained previous pack root verified | host `switch(previous)` or `stop()`; pointer restored with bumped generation **or removed** for first activation; ledger rollback; `ROLLED_BACK` journal | host restore failure → `NEEDS_REVIEW`, pointer stays on target; pointer write failure → host restore to target then `ABORTED` or `NEEDS_REVIEW` |
| `ROLLED_BACK`, `ABORTED`, `CLEAN` | `cleanup(token)` | exact token; terminal state; bounded retired list | remove `.tmp` files and staging directories not named by the journal; call optional `host.release_inactive(pack_id)` once per retired pack; write `CLEAN`. Retained pack roots are **not** deleted | `NEEDS_REVIEW` if a required release fails; no silent green |
| any nonterminal | `recover(owner_nonce)` | supervisor-only; nonce must equal journal nonce; stale lock record rotated atomically; decisions from durable bytes only | `PREPARING`/`PREPARED`/`ACTIVATING` with no matching pointer → `ABORTED` + staging removal; `ACTIVATING` with pointer + final pack bytes matching target → `ACTIVE`; `ROLLING_BACK` with pointer already on previous → `ROLLED_BACK`; `ACTIVE` with matching pointer → `ACTIVE` | pointer/journal/manifest disagreement, untrusted bytes, stale nonce or unknown lock owner → `NEEDS_REVIEW`/`UNKNOWN`; no writes |

The pointer replace is the only activation commit. The directory rename before it is undoable; the journal after it is reconstructible from pointer plus bytes during `recover()`. No path outside the caller root participates in either operation.

## Fail-closed validation and bounds

- **Manifest:** `validate_pack()` and `safe_metadata_from_pack()` check non-reserved packs. Built-ins use a local bounded reader over the same checker constants (`REQUIRED_FIELDS`, `MANIFEST_VERSION`, `HOST_API_MAJOR`, `CAPABILITIES`, `ENTRY_COMPONENT`, `ENTRY_FILE`, `safe_path`, `valid_logical_path`, `parse_bounded_document`) with the single narrow change that `id` must equal an exact `BUILTIN_IDS` entry. No checker is weakened for third-party packs.
- **Digest:** staged bytes must equal the caller's expected canonical digest before activation; every byte is rehashed before host switch and pointer publish.
- **Paths:** `safe_path()` refuses bytes, NUL, `..` and a symlink at any existing component; `contained()` is checked for source, staged files, retained roots, journal, pointer, lock and temp files.
- **Capabilities:** requested capabilities must be known (`CAPABILITIES`) and a subset of the injected host allowlist; the host remains the authority and may still reject.
- **Identity:** reserved `org.canopy.*` ids are accepted only for exact built-ins with caller-owned source; a future pack may not impersonate them. Unknown ids and mismatched manifest ids are refused.
- **Bounds:** 16 catalog entries, 8 retained pack roots, 24 files per pack, 512 KiB per file, 4 MiB per staged pack, 256-byte logical paths, 1 MiB canonical documents (8 MiB read bound), 1024 generations, 16 bounded reason codes (≤64 bytes each), 64 KiB copy chunks.
- **Host failure:** any result with a recovery indication, unexpected `active_id`, or an exception is reported as `RECOVERY_REQUIRED`/`NEEDS_REVIEW`, never as a successful switch.
- **Concurrency:** one `O_CREAT|O_EXCL` lock per root; a competing writer gets `concurrent-pack-switch-owner` and changes no byte. `recover()` is the only lock-rotation path, requires the journal nonce and is supervisor-only (no polling, PID liveness guessing or force flags).

## Evidence labels and resource impact

- `SYNTHETIC`: 17 temp-directory unittest cases with an inert fake host; no real pack, guest, compositor or QML loader. Full `unittest discover -s tests` and Foundation checks are CI-scoped Python regressions on this host.
- `NOT_RUN`: compiled Qt/host adapter, compositor and window preservation, real guest, screen-reader announcements and visual acceptance. No UI or announcement is added.
- `BLOCKED`: real immutable-core deployment and third-party signed-code execution.
- Resource impact: only bounded file copies (≤4 MiB per staged pack, 64 KiB chunks), canonical documents and one lock file; no new service, timer, thread, poll loop, dependency or long-lived process. Real runtime PSS/CPU was deliberately not measured (`NOT_RUN`); no stability, security, accessibility or approved-visual trade was made for performance.

## Next milestones (not performed here)

Reviewed compiled Qt/host adapter, signed provenance and trust policy, compositor compatibility matrix, real repeated A→B→A and crash-injection evidence, and owner visual acceptance.
