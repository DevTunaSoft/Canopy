# Notification render-join hash dependency decision — 2026-12-11

> **DECISION NEEDED FROM OWNER.** This document recommends **(c): the
> host-side join stays — do not fold the notification render join into
> Rust in this wave, and do not add a `sha2` crate dependency.** The
> owner is asked to confirm (c), or to direct the alternative below:
> when a compiled product caller for the join actually exists, fold it
> behind the in-tree SHA-256 (`rust/canopy-evidence/src/sha256.rs`,
> included by path, zero dependencies) with a byte-parity probe — never
> a new crate as the first step, and never a non-crypto hash.
> No code changes in this change; suite growth +0 (docs only).

Base: trunk `integration/canopy-plasma6-20261127` tip at lane start.
Scope: `docs/rust-fold-candidates-20261211.md` §2 (audit candidate 3,
rank 3 of 6) reported the candidate "blocked on a SHA-256 dependency
decision". This document inventories where the hash is actually needed,
what breaks without a byte-identical SHA-256, which options exist
in-tree today, and the OFF-arm cost of each. Every file/function
citation was verified by grep in the lane worktree.

## Recommendation at a glance

| Option | Identity source | Verdict |
| --- | --- | --- |
| (a) Approve `sha2` crate | New third-party Rust dep in a lane that is zero-dependency by assertion | **Reject as the first step** — unnecessary: a std-only SHA-256 already ships in-tree (`canopy-evidence`) |
| (b) Non-crypto hash (fxhash/xxhash-class) | Different digest bytes, shorter or padded | **Reject** — orphans every persisted dismissal; breaks the 64-hex contract; still needs a crate or a second hand implementation |
| (c) Host-side join stays C++/Python; do not fold now | Python `hashlib` today; `QCryptographicHash` in C++ when the bridge is wired | **Recommended** — zero dependencies, zero migration, zero OFF-arm surface; revisit via in-tree reuse when a compiled caller exists |

## 1. The join today: copies and roles

| Copy | Where | Role |
| --- | --- | --- |
| Python decision (authoritative) | `canopy_features/notifications/panel_model.py` — `panel_identity()` (:304), `NotificationPanelModel.render()` (:468), `.dismiss()` (:550) | Identity derivation, dedupe, dismissed exclusion, degraded-store behaviour |
| Python persistence | `canopy_features/notifications/dismissal_store.py` — `notification_identity()` (:217) delegates to `panel_identity` (:232); document `{version, entries}` with FIFO cap `MAX_ENTRIES` 500 (:135), one atomic write | The persisted dismissal set; survives restarts |
| Python closed buffer | `canopy_features/notifications/notification_buffer.py` — `_by_identity` keyed by panel identity (:203, :220) | Dedupe of re-reported rows while the centre is closed |
| Python DBus source | `canopy_features/notifications/dbus_source.py` — `panel_identity(id_text)` (:415) into `NotifyRow` (:419-421) | The 64-hex identity every row carries from arrival |
| Python badge consumer | `canopy_features/notifications/badge_model.py` — `_check_identity()` (:276) | Treats identity as an opaque token fed by the panel pipeline |
| C++ shipped bridge (inert) | `prototype/classic/main.cpp` — `NotificationPanelModelBridge` (:5524): `render()` emits a null identity (:5535), `dismiss_available=false` (:5548), reason `store-degraded` (:5550); `dismiss()` always false (:5564) | Deliberately inert; the comment (:5518-5523) states the Python model is authoritative and no store is connected in the compiled preview |
| QML surface | `prototype/classic/NotificationCenter.qml` — `dismissNotification()` (:620); row validator requires identity length 64 when present (:425-428); `dismissedCount` derived arithmetically (:140) | Asks the model, reloads, announces; computes no hash |

Two facts from this inventory drive everything below:

- **There is exactly one identity derivation.** The module docstring
  (`panel_model.py`:33-40) states the store adapter, the badge model
  and any host wiring all key on the one digest. A second derivation
  in another language is not a copy of a helper — it is a fork of the
  dismissal identity itself.
- **The compiled ship has no live join to fold.** The C++ bridge is
  inert by design and the QML computes no hash. Folding the render
  join into Rust today would create an owner with no product caller —
  precisely the state the export-callers gate
  (`rust/canopy-launch/tests/export_callers.rs`, described in
  `rust/canopy-launch/src/lib.rs`:23-27) exists to refuse.

## 2. Where a hash is needed

`panel_identity` (`panel_model.py`:304-336) hashes one input — the
host row `id`, at most 64 chars / 64 UTF-8 bytes (`MAX_ID_CHARS`,
`MAX_ID_BYTES`, :138-139) — as
`SHA-256(IDENTITY_DOMAIN || decimal-length || ":" || utf8-id)`,
rendered as 64 lowercase hex chars. `IDENTITY_DOMAIN` is
`b"canopy.notification.panel.v1\x00"` (:155), frozen as a literal in
the tests so a change to domain, framing or digest fails loudly
(`tests/test_c100_notification_panel_model.py`:48-66).

That one digest serves four distinct jobs:

1. **Dismissal identity (persistent).** The dismissal store keys
   every remembered decision by it (`dismissal_store.py`:127 rejects
   anything but 64 lowercase hex; entries are `{id, sequence,
   timestamp}` dicts). `render()` probes `is_dismissed(identity)`
   per row (`panel_model.py`:513) and `dismiss(identity)` round-trips
   QML → model → store (`panel_model.py`:550-567;
   `NotificationCenter.qml`:620-632).
2. **Dedupe key (render).** First occurrence of an identity wins;
   later duplicates are dropped so Dismiss is never offered twice
   (`panel_model.py`:476-484), pinned by
   `test_ordering_is_preserved_with_mixed_duplicates_and_dismissals`
   (`test_c100_notification_panel_model.py`:219).
3. **Dedupe key (buffer).** The closed-centre buffer keys held rows
   by the same identity (`notification_buffer.py`:203, :220-224);
   a re-report is recognised, not re-admitted.
4. **Transport identity (DBus row, badge, QML).** `NotifyRow`
   always carries it from arrival (`dbus_source.py`:415-421 — the
   id text is the service-assigned notification id as decimal,
   `_resolve_identity()` :290-307); the badge model validates it as
   an opaque token (`badge_model.py`:276-295); QML accepts a row
   only if the identity, when present, is a 64-char string
   (`NotificationCenter.qml`:425-428).

Why SHA-256 of the id only, and not a content digest: the id is the
one field guaranteed stable and unique per event. Re-delivery repeats
the id (dismissal must hold); a sender text edit keeps the id
(dismissal must still hold); the panel holds no producer sequence
number (`panel_model.py`:42-55). Redelivery-stays-dismissed is pinned
by `test_redelivered_notification_stays_dismissed`
(`tests/test_c100_identity_unification.py`:191).

## 3. What breaks without a byte-identical SHA-256

- **Restart stability (the hard requirement).** Dismissals persist in
  the store document across restarts (`test_dismissal_survives_a_restart`,
  `tests/test_c100_notification_dismissal_store.py`:303;
  `test_dismissal_survives_a_restart_under_the_canonical_identity`,
  `tests/test_c100_identity_unification.py`:205). Any digest change —
  different domain, different framing, different algorithm, per-process
  seed — orphans all up-to-500 stored entries at upgrade: every
  dismissed row resurrects, silently, until the FIFO forgets them.
  A byte-different Rust hash has exactly this effect (audit §2 risk).
- **The 64-hex contract.** Store validation (`dismissal_store.py`:127),
  the panel model (`panel_model.py`:156), and the QML row validator
  (`NotificationCenter.qml`:425-428) all pin 64 lowercase hex.
  A 64-bit-class hash is 16 hex chars: adopting it means a schema
  version bump, a dual-read migration for saved documents, padded or
  widened validators in three places, and re-freezing every oracle
  literal — a format change, not a dependency swap.
- **Collision tolerance is not the binding constraint; determinism
  is.** Inputs are tiny (server-assigned decimal ids, or producer
  ids ≤64 bytes) and length-framed, so the encoding is injective by
  construction (`panel_model.py`:334-336). What must hold is that
  every implementation, on every platform, after every restart,
  derives the same bytes — the property a length-framed SHA-256 hex
  digest gives for free and a word-size-dependent or keyed hash does
  not (fxhash finalises through `usize`; std's `RandomState`-keyed
  SipHash varies per process; xxhash would be a new crate anyway).
- **Nothing breaks today by having no Rust hash.** The join is not
  folded; Python uses stdlib `hashlib` (`panel_model.py`:95, :336)
  and the C++ bridge emits no identity at all. The dependency
  question exists only relative to a future fold.

## 4. Options in-tree today (grep-verified)

| Source | SHA-256 available? | Evidence |
| --- | --- | --- |
| `sha2` crate in any lockfile | **No** | `rust/Cargo.lock` carries 4 packages, all first-party `canopy-*`; `rust/canopy-launch-capi/Cargo.lock` carries 1; no `sha`/`digest`/`ring`/`openssl` entries in either |
| In-tree Rust SHA-256 | **Yes** | `rust/canopy-evidence/src/sha256.rs` — 307 lines, std-only, FIPS 180-4, vector-tested (`:270-307` incl. the million-`a` vector); `digest()` :219, `hex_digest()` :227. Its crate declares `[dependencies]` intentionally empty *because* SHA-256 is implemented in-tree (`rust/canopy-evidence/Cargo.toml`) |
| C++ (shipped binary) | **Yes** | `QCryptographicHash::hash(..., Sha256)` already linked and used (`prototype/classic/main.cpp`:351 include, :5534-5535, :5696-5697, :5816-5817; `RoundedDockIconProvider.cpp`:109-111) |
| QML | **No** | No hash/crypto API used anywhere in `prototype/classic/*.qml`; QML only validates identity length (`NotificationCenter.qml`:425-428). Identity must be computed host-side |
| Python | **Yes** | stdlib `hashlib.sha256` (`panel_model.py`:95, :336) |
| Vendored crates | **No** | No `vendor/` tree in the repo; a new crate must be fetched at build time |

Reusability note: the C face already includes launch modules by path
(`#[path = "../../canopy-launch/src/..."]`,
`rust/canopy-launch-capi/src/lib.rs`:15-28), so path-including the
evidence SHA-256 module follows the existing pattern with no lockfile
change. One adapter detail: the evidence module's `is_hex_digest`
accepts uppercase hex (`sha256.rs`:245-247) while the panel/store
require lowercase — its `hex()` emits lowercase (:233-242), so only a
validation wrapper needs stating, not a fork.

## 5. Option analysis

### (a) Approve the `sha2` crate — reject as first step

- **Supply chain is the cost, not size.** The Rust lane is
  zero-dependency by construction and by CI assertion:
  `.github/workflows/rust.yml`:63 fails the shared workspace on any
  third-party package; `rust/canopy-launch/Cargo.toml`:17-19 states a
  dependency there "would be a supply-chain decision"; the capi crate
  keeps its own workspace root expressly so the CI allowlist stays
  untouched (`rust/canopy-launch-capi/Cargo.toml`). `canopy-launch`
  sits outside the shared workspace, so a crate there would not trip
  that one assertion — but it would still be the lane's first external
  dependency, plus transitives, in two lockfiles, with no vendored
  tree to build offline from.
- **License:** the RustCrypto `sha2` crate is dual MIT / Apache-2.0.
  The MIT term is GPL-2.0-compatible; the Apache-2.0 term alone is
  not GPLv2-compatible (one-way compatible with GPLv3 only), so
  adoption would need the MIT term recorded in the FOSS notice.
  License is manageable; it is simply not free of paperwork.
- **Size:** compiled cost is small. Irrelevant against the above:
  the same digest is already implemented, tested and shipped in-tree
  at 307 source lines with no notice, lockfile or fetch change.
- **Verdict:** never needed. If a fold is ever scheduled, reuse is
  strictly cheaper than the crate on every axis above.

### (b) Non-crypto hash — reject

- Breaks restart persistence (§3): stored dismissals orphan at
  upgrade; needs a store schema v2 and dual-read, forever.
- Breaks the 64-hex validators in store, panel and QML.
- fxhash-class hashes are not platform-stable (word-size dependent);
  std keyed hashing is per-process; xxhash-class means a crate —
  the supply-chain cost of (a) without the byte-compatibility.
- An OFF-arm mirror would have to reimplement the same non-crypto
  hash in C++ — a third implementation of a format that exists only
  to be migrated away from.
- **Verdict:** strictly dominated. The collision resistance of
  SHA-256 is not the requirement being bought; byte-stability across
  implementations and restarts is, and only the existing digest has it.

### (c) Host-side join stays — recommended

- Python keeps the authoritative join (`hashlib`, today's code,
  today's tests). The C++ bridge stays inert until a real host wires
  rows — at which point `QCryptographicHash::Sha256` (already in the
  shipped binary) computes the identical digest with zero new
  dependencies, pinned by a parity probe against the Python oracle
  values (`tests/test_c100_notification_panel_model.py`:48-66).
- No migration, no validator changes, no lockfile or CI-allowlist
  changes, no crate fetch at build time.
- Cost accepted: the join remains a Python-owned decision with an
  inert compiled stub — the already-documented state (audit §2),
  not a new divergence. No user-visible behaviour changes.

## 6. OFF-arm mirror impact

The two completed folds compile their C++ mirrors into the shipped
binary only under `if(NOT CANOPY_RUST_LAUNCH)`
(`prototype/classic/CMakeLists.txt`:379-392). For a notification fold
the same shape would apply:

| | ON (`CANOPY_RUST_LAUNCH=ON`) | OFF |
| --- | --- | --- |
| (a) crate fold | Rust `sha2` crate | C++ mirror via `QCryptographicHash` — byte-identical, but a second implementation to pin by probe |
| (b) non-crypto fold | Rust fx/xx implementation | C++ reimplementation of the same hash — a third copy of a digest nothing else uses |
| (c) no fold (recommended) | Inert bridge | Identical inert bridge; no mirror, no probe surface, no OFF/ON divergence possible |

Under (c) the OFF question is vacuous, which is part of the
recommendation: when the fold eventually happens via in-tree reuse,
the OFF mirror is the proven pattern (Qt SHA-256 on the C++ side,
path-included in-tree SHA-256 on the Rust side, one probe over the
frozen oracle ids proving they agree).

## 7. Revisit conditions (when (c) should be revisited)

Fold the render join only when all of the following hold in one
change set — the retirement shape the completed folds already use:

1. A compiled product caller exists on the shipped path (the bridge
   replaced by a wiring that renders real rows), classified `PRODUCT`
   at the C face per the export-callers gate.
2. The Rust identity is the path-included in-tree SHA-256
   (`rust/canopy-evidence/src/sha256.rs`) — no crate, no new
   dependency in any `Cargo.toml` or lockfile.
3. A parity probe over the frozen oracle ids
   (`tests/test_c100_notification_panel_model.py`:48-66) plus the
   restart/redelivery cases (identities above) is green on both the
   Rust and OFF-mirror arms.
4. The fold states its answer to the known QML derivation wart:
   `dismissedCount` as delivered-minus-rendered
   (`NotificationCenter.qml`:140) conflates dedupe and truncation
   with dismissal — reproduce it or replace it with a model-supplied
   count, by name, not by accident.

Until then: no `sha2` crate, no non-crypto hash, no fold. The store
stays host-side in all futures — persistence (atomic document, FIFO
cap, prune) is I/O the sheet never owns (audit §2).

## Evidence index

- Identity scheme: `panel_model.py`:33-40 (one derivation), :95
  (`hashlib`), :138-139 (id bounds), :155-156 (domain, hex regex),
  :304-336 (`panel_identity`), :468-547 (`render`), :550-567
  (`dismiss`).
- Persistence: `dismissal_store.py`:127 (hex gate), :135 (FIFO cap),
  :217-232 (adapter over `panel_identity`).
- Other Python consumers: `dbus_source.py`:290-307, :413-421;
  `notification_buffer.py`:203, :220-224; `badge_model.py`:276-295.
- Compiled ship: `main.cpp`:351 (QCryptographicHash include), :5518-5565
  (inert bridge), :7618-7619, :7780-7781, :7900-7901 (Qt SHA-256 in use),
  :11485-11488 (registration); `RoundedDockIconProvider.cpp`:109-111.
  The `main.cpp` anchors were re-derived from the exact integration-head blob
  (`7a777aa3`); every Python and QML anchor in this document is unchanged.
- QML: `NotificationCenter.qml`:140 (`dismissedCount`), :425-428
  (length-64 validation), :620-632 (dismissal asked of the model);
  no hash API in any `prototype/classic/*.qml`.
- Rust options: `rust/canopy-evidence/src/sha256.rs`:1-9, :94,
  :219-257, :270-307; `rust/canopy-evidence/Cargo.toml` (empty-deps
  rationale); `rust/canopy-launch/Cargo.toml`:17-19 (supply-chain
  comment); `rust/canopy-launch-capi/Cargo.toml` (empty deps, own
  workspace root); `rust/canopy-launch-capi/src/lib.rs`:15-28
  (path-inclusion pattern); `.github/workflows/rust.yml`:63
  (zero-third-party assertion); lockfiles carry first-party packages
  only (§4).
- OFF wiring pattern: `prototype/classic/CMakeLists.txt`:379-392.
- Audit origin: `docs/rust-fold-candidates-20261211.md` §2
  (:114-167), hash note :140-142.
