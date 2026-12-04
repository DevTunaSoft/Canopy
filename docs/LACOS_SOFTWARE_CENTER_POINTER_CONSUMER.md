# LacOS Software Center — read-only published-pointer consumer

Status: **MERGED into `integration/canopy-plasma6-20261127`**, declaration-only.
PR #795 merged head `942ce5896b51c53b8366a13953dc57c60a989874` at merge commit
`17b8c16d6e8abeb3ed7a32896d5668135d18b5ee` (2026-11-29T13:34:20Z) from exact PR
base `868d4e81237ac000d5de50746eeec95559c240b9`. Verified integration tip at
this audit: `e5cfe366bbcaffb48b88f9c1c2d3ae4c7ac9cc79`. The former
`f1186683a0bc35d12870fcf87555841ec031e96b` "Base" pin is
`SUPERSEDED_POINT_IN_TIME` (retracted=false, erased=false). No approval,
promotion, `main` merge, release or final visual acceptance is claimed here;
owner visual acceptance remains external. This change adds no UI, QML, artwork,
wallpaper, dock, config or installer-state mutation.

This change connects the existing Software Center presentation family to the
**published pointer pair** produced by merged PR #779
(`fix(lacos): reconstruct source-health recovery state after committed pointer`,
head `a9455fe2bd5008eb118c381b4e54e9856bfbb423`, merge
`78aee31302fa4cefcae791f560ff8053e5139ee1`) and merged PR #785
(`fix(immutable_install): durable crash recovery`, head
`8cdc34eb8ac43cc1625002d0d4d0ea4fee7c9723`, merge
`a6dfc9bdc07c0f0574d1cf7692ce0c01ee2f5b66`). It is a consumer only: the
producer modules are imported nowhere, their journals/locks/slots/snapshots are
never opened for writing, and no protected asset is touched.

## What is consumed

Two canonical dense-JSON publication documents (schema 1), read from caller
paths:

| Pointer | Canonical file | Required keys |
| --- | --- | --- |
| Source health | `active_health.json` | `schema`, `generation`, `run_id`, `snapshot_digest`, `index_digest`, `probe_digest`, `ecosystems`, `guest_acceptance` |
| Immutable install | `active_install.json` | `schema`, `generation`, `install_id`, `version`, `ecosystem`, `slot`, `bundle_digest`, `health_digest`, `snapshot_id`, `snapshot_digest`, `guest_acceptance` |

The health `ecosystems` map has exactly the five P0 ids; each entry has exactly
`status` (`HEALTHY` or `QUARANTINED`), `grants` and `decision_digest`. Both
pointers must carry the literal `guest_acceptance = "NOT_RUN"`.

## Fail-closed exact-SHA gate

`PublishedPointerPins` requires six caller-owned values: SHA-256 of the exact
canonical bytes of each pointer, the exact health `run_id` and install
`install_id`, and the exact health/install generations. There are no defaults:
an absent, wrongly typed or malformed pin cannot silently degrade to a
permissive view.

1. The reader (`check_pointers.py`) rejects non-`Path`/`str` paths, NUL and
   overlong paths, symlinked path components, non-regular or absent files,
   documents above 1 MiB, non-canonical bytes and duplicate JSON keys. It
   opens files **read-only** and hashes the bytes it read.
2. The reader compares that digest with the pinned SHA-256; any mismatch is
   `POINTER_STALE`.
3. The pure consumer re-derives both digests from `canonical_bytes(document)`
   and requires them to equal the pins; a mismatch is `POINTER_STALE`.
4. The install pointer's `health_digest` must equal the exact digest of the
   current health pointer — this is the producer's own cross-artifact pin. A
   pointer pair from an older health publication fails closed as `POINTER_STALE`.
5. Every internal digest field must be a non-zero 64-hex SHA-256; ids, version,
   slot, snapshot id and capability tokens are regex-bounded. Generated
   `slot`/`snapshot_id` must match the bundle digest's prefixes
   (`NOT_CONSUMABLE` otherwise).
6. The install's ecosystem must be `HEALTHY` in the health pointer; its grants
   must be non-empty, allowed for that ecosystem and free of the merged
   forbidden set (`HEALTH_NOT_HEALTHY`, `CAPABILITY_NOT_GRANTED`,
   `FORBIDDEN_CAPABILITY`). A `QUARANTINED` ecosystem is never presentable.
7. Any `READY`/`GUEST_ACCEPTED`/other guest claim, untrusted duplicate key,
   wrong type, unordered container, bool masquerading as generation, zero
   digest or malformed document fails closed with the module's domain error.

A successful `PublishedPointerView` is immutable, reports
`status = "CONSUMED_READ_ONLY"`, `guest_acceptance = "NOT_RUN"` and evidence
labels `STATIC SOURCE ONLY` / `SYNTHETIC`. It grants no install capability and
does not change the existing five-ecosystem `check_center.py` presentation:
that verifier still reports `SUMMARY checks=43 pass=43 fail=0 verdict=PASS`.

## Owned paths (new files only)

- `canopy_features/software_center/pointer_consumer.py` — pure, no I/O, no
  write surface, imports only `collections`, `dataclasses`, `re`, `typing` and
  merged pure `canopy_features` contracts.
- `tools/lacos_software_center/check_pointers.py` — read-only `pins`, `view`
  and `verify` CLI. No mutating subcommand exists.
- `tests/test_software_center_pointer_consumer.py` — 22 permanent unit tests.
- `docs/LACOS_SOFTWARE_CENTER_POINTER_CONSUMER.md` — this document.

No existing file is edited. No path under `prototype/**`, QML, C++, approved
art, `AGENTS.md`, workflows or named holds #151/#278/#279 is touched. No new CI
context or dependency is added.

## Verification evidence

| Gate | Result |
| --- | --- |
| RED at exact base (test copied into untouched detached worktree) | `Ran 1 test`, `FAILED (errors=1)`, import of `pointer_consumer` absent, rc=1 |
| Targeted new module | `Ran 22 tests`, `OK`, rc=0 |
| 21 CI fault-injection regressions | `Ran 21 tests`, `OK`, rc=0 |
| Producer regressions (#779/#785) | `Ran 47 tests`, `OK`, rc=0 |
| Existing `check_center.py verify` | `checks=43 pass=43 fail=0 verdict=PASS` |
| `python tools/check_foundation.py` | `PASS: foundation files, tagline, and local Markdown links` |
| `python tools/protected_asset_guard.py verify --root .` | `PROTECTED ASSET GUARD PASS checked=12 problems=0` |
| `python -m py_compile` on owned modules/tests | rc=0 |
| Full `unittest discover -s tests` | see `full_suite.log` / `FULL_SUITE` note below |

Negative controls include missing health pointer, missing install pointer,
duplicate JSON key, non-canonical bytes, guest-execution claims in both
pointers, zero/malformed digests, forbidden/duplicate/empty grants, quarantined
ecosystem, symlinked pointer, stale SHA pin, stale health generation, stale
install generation, stale install id and an install pointer naming an older
health publication. Valid controls prove read-only consumption, byte-identical
pointer files, no extra journal/lock/slot/snapshot files, an immutable view and
a passing CLI `verify`.

## Reproduction

```sh
python -m py_compile canopy_features/software_center/*.py \
  tools/lacos_software_center/*.py tests/test_software_center_pointer_consumer.py
PYTHONPATH=. python -m unittest tests.test_software_center_pointer_consumer -v
PYTHONPATH=. python -m unittest discover -s tests \
  -p 'test_ci_fault_injection_regressions.py' -v
PYTHONPATH=. python -m unittest tests.test_lacos_source_health_executor \
  tests.test_lacos_immutable_install_executor -v
PYTHONPATH=. python tools/lacos_software_center/check_center.py verify
python tools/check_foundation.py
python tools/protected_asset_guard.py verify --root .
```

The CLI requires the caller to supply exact pins:

```sh
python tools/lacos_software_center/check_pointers.py \
  --help   # see pins/view/verify argument sets
```

## Resource / evidence note

Measured: **SYNTHETIC** — 22 tiny `TemporaryDirectory` canonical JSON fixtures,
one short-lived read-only CLI, an AST purity scan and bounded integer/string
checks; at most five ecosystem entries and 1 MiB per pointer. No continuous
rendering, service, poll loop, thread, socket, process or long-lived cache is
added. Deliberately not measured: real guest RSS/CPU, package-manager I/O, UI
frame times and Software Center runtime — **NOT_RUN**. Screen-reader
announcements: **NOT_RUN** (no UI or accessibility surface is added). No real
installation, signature verification, provenance check, rollback or immutable
core deployment is performed. No stability, security, accessibility or
approved-visual tradeoff is made for a resource gain.

## Residual blockers

1. Real guest evidence collection, signature/provenance verification, guest
   acceptance and operational install grants remain `BLOCKED`/`NOT_RUN`.
2. No runtime Software Center search/install/update/launch/remove UI is added;
   this is a declaration-only pointer consumer.
3. `main` merges, release and final visual acceptance remain owner-gated and
   are `NOT_RUN` here. PR #795 was merged into the integration branch
   (`17b8c16d6e8abeb3ed7a32896d5668135d18b5ee`) without self-approval; that
   integration merge is not a `main` merge, release or visual acceptance.
