# Size gates that refuse a file that is fine — sweep, 2026-12-04

Read-only audit of `integration/canopy-plasma6-20261127` at `a642f8a7`.
No production file was modified; the only additions are the sweep tool, its
tests and this note.

Two shipped defects were one mistake: a metadata number (`st_size`,
`QFileInfo::size()`, `Metadata::len()`) used as if it described content.

* `#995` — `readBounded` refused a five-byte `Full\n` because sysfs reported
  `st_size = 4096`. The Rust reader in `rust/canopy-status/src/read.rs` no
  longer consults `st_size`; that is the positive control for this sweep.
* `#997` — the owner-icon loader refused an existing, correctly hashed PNG as
  "missing or unsafe" because a pre-read `info.size()` gate said it was too
  large while the following `readAll()` was unbounded. **That shape is still
  present at `prototype/classic/main.cpp:1698` on this trunk.**

## Reproduce

```
python tools/qa/size_gate_sweep.py                     # ranked table
python tools/qa/size_gate_sweep.py --format json       # machine-readable
python tools/qa/size_gate_sweep.py --check             # exit 1 if any unbounded
python -m unittest tests.test_c100_size_gate_sweep -v  # 22 contract tests
```

Scope: `canopy_features/`, `prototype/`, `rust/`, `tools/` — `.py`, `.cpp`,
`.cc`, `.cxx`, `.h`, `.hpp`, `.rs`. Excluded: `tests/`, `scratch/`, `build/`,
`vendor/`, `third_party/`. The sweep never opens a file it finds; it reads
source text only.

## Counts at this SHA

| Class | Comparisons | Distinct sites |
|---|---|---|
| `refusal_before_unbounded_read` (the #997 shape) | 40 | 38 |
| `refusal_before_bounded_read` (milder #997) | 22 | 20 |
| `wrong_blame_message` | 3 | 3 |
| `display_decision` | 0 | 0 |
| `real_bound` (fine) | 809 | 809 |
| total | 874 | 61 non-fine |

The comparison count exceeds the site count because a chained test such as
`1 <= size <= limit` yields one finding per comparison. Language split of the
61 non-fine sites: Python 48, C++ 11, Rust 2. (`rust/canopy-status/src/read.rs`
adds one `real_bound` finding for its path-length guard; it is the only Rust
file that consults no `st_size`.)

## How the classes were assigned

* **`real_bound`** — the compared value *is* content already in hand
  (`len(raw)` after `read_bytes`, `QByteArray::size()`, a path string's length),
  or the gate bounds a read that is itself capped at or below the gate.
* **`refusal_before_unbounded_read`** — the gate is the only thing between the
  caller and `readAll()`, `read_bytes()`, `read_text()`, `fs::read`,
  `read_to_end` or a chunk loop with no running total. Overstated metadata
  refuses a working file; understated metadata is read without limit.
* **`refusal_before_bounded_read`** — milder: the read has its own byte cap, so
  memory is safe, but the metadata gate still refuses content that the read
  would have accepted. This is the bucket the brief called "a real bound on a
  read that is limited (fine)". I split it out because the false-refusal window
  is real, just narrow.
* **`display_decision`** — the number is compared only to present or clamp it,
  never to refuse. **Zero occurrences in this tree.** Every metadata size that
  is displayed (`FileModel.cpp:200`, `run_tests_sharded.py:94`,
  `classic_release_build.py:235`) is recorded without being compared to a
  limit, so it cannot refuse anything. The class exists and is covered by
  tests; it is not padding the count.
* **`wrong_blame_message`** — a size refusal whose message reports absence,
  unsafety, corruption or modification. Attached as a flag
  (`message_blames_wrong_thing`) when the site is *also* an unbounded read;
  it is the primary class only when no read follows.

Every one of the 61 sites would refuse a file whose metadata overstates its
bytes: the gate always runs before the bytes are read. The difference is what
the caller loses.

## Ranked findings

Rank 0 is worst: a refusal that hides a working feature *and* says nothing.
`msg` is the text a user or log would see; `(silent)` means the caller gets
`None`/`False`/`()`/an invalid flag with no reason.

### Rank 0 — silent, unbounded read (10 sites)

| # | Site | Gate | msg | Read |
|---|---|---|---|---|
| 1 | `canopy_features/launcher/launcher_favorites.py:145` | `self._path.stat().st_size > MAX_STATE_BYTES` | (silent — returns `()`) | `read_bytes()` |
| 2 | `prototype/classic/RoundedDockIconProvider.cpp:259` | `info.size() > 3'000'000` | (silent — `valid = false`) | `readAll()` |
| 3 | `prototype/classic/RoundedDockIconProvider.cpp:260` | `info.size() < 100` | (silent — `valid = false`) | `readAll()` |
| 4 | `canopy_features/installer/autostart_consent.py:344` | `path.stat().st_size > MAX_FILE_BYTES` | (silent — entry recorded `safe=False`) | `read_bytes()` |
| 5 | `canopy_features/installer/autostart_consent.py:317` | `manifest.stat().st_size > MAX_MANIFEST_BYTES` | (silent — ownership record treated as absent) | `read_text()` |
| 6 | `prototype/classic/main.cpp:728` | `file.size() > 65536` | (silent — activation state cleared) | `readAll()` |
| 7 | `canopy_features/settings/preferences_store.py:528` | `target.stat().st_size > MAX_DOCUMENT_BYTES` | (silent — backup not kept) | `read_bytes()` |
| 8 | `tools/register_classic_preview.py:112` | `f.stat().st_size > 4096` | (silent — marker treated as absent) | `read_text()` |
| 9 | `tools/lacos_software_center/check_center.py:160` | `pin.stat().st_size > MAX_JSON_BYTES` | (silent — pin skipped) | `read_text()` |
| 10 | `tools/lacos_sources/check_sources.py:129` | `pin.stat().st_size > MAX_JSON_BYTES` | (silent — pin skipped) | `read_text()` |

### Rank 1 — unbounded read with a message (28 sites)

| # | Site | Gate | msg | Read |
|---|---|---|---|---|
| 11 | `tools/validate_five_production_icons.py:60` | `1 <= path.stat().st_size <= limit` | `unsafe, absent, or oversized asset:` | `read_bytes()` |
| 12 | `prototype/classic/main.cpp:1698` | `info.size() > 4'000'000` | `owner icon file is missing or unsafe` **(#997)** | `readAll()` |
| 13 | `prototype/classic/main.cpp:1572` | `asset.size() > 4'000'000` | `owner icon is missing, unsafe or outside the directory:` | `readAll()` |
| 14 | `prototype/classic/main.cpp:1453` | `asset.size() > 12'000'000` | `approved image is missing, unsafe or outside approved directory:` | `readAll()` |
| 15 | `tools/register_classic_preview.py:139` | `f.stat().st_size > 8192` | `MODIFIED_OR_UNMANAGED` | `read_bytes()` |
| 16 | `tools/lacos_software_center/check_pointers.py:76` | `candidate.stat().st_size > MAX_DOC_BYTES` | `POINTER_CORRUPT` | `read_bytes()` |
| 17 | `canopy_features/settings/wallpaper_selection.py:255` | `path.stat().st_size > MAX_MANIFEST_BYTES` | `approved manifest missing or oversized` | `read_bytes()` |
| 18 | `canopy_features/atomic_updates/slot_transaction.py:355` | `size > MAX_FILE_BYTES` | `FILE_TOO_LARGE` | `read(_CHUNK)` loop, no total |
| 19 | `canopy_features/shell_packs/switch_transaction.py:473` | `size > maximum` | `FILE_TOO_LARGE` | `read(_CHUNK)` loop, no total |
| 20 | `canopy_features/source_health/executor.py:589` | `size > MAX_DOC_BYTES` | `R_CATALOG_BOUND` | `read(_CHUNK)` loop, no total |
| 21 | `canopy_features/source_health/executor.py:592` | `size > MAX_OBSERVATION_BYTES` | `R_CATALOG_BOUND` | same loop |
| 22 | `rust/canopy-evidence/src/verify.rs:443` | `metadata.len() > MAX_MANIFEST_BYTES` | `ManifestTooLarge` | `fs::read` |
| 23 | `rust/canopy-evidence/src/verify.rs:595` | `metadata.len() > MAX_IMAGE_BYTES` | `ImageTooLarge` | `fs::read` |
| 24 | `tools/check_five_dock_centering.py:253` | `1 <= size <= limit` | `has an unsafe pack file size` | `read_bytes()` |
| 25 | `tools/audit_approved_icon_optics.py:194` | `icon.stat().st_size > MAX_FILE_BYTES` | `missing, linked or oversized master:` | `read_bytes()` |
| 26 | `tools/check_classic_icon_frame_diff.py:53` | `p.stat().st_size > MAX_FILE` | `unsafe, missing or oversized screenshot:` | `read_bytes()` |
| 27 | `tools/lacos_sources/check_sources.py:79` | `path.stat().st_size > MAX_JSON_BYTES` | `fixture missing or oversized:` | `read_text()` |
| 28 | `tools/check_shell_pack.py:142` | `manifest_path.stat().st_size > MAX_MANIFEST_BYTES` | `manifest exceeds 16 KiB` | `read_text()` |
| 29 | `tools/audit_approved_icon_optics.py:167` | `manifest_path.stat().st_size > 24_000` | `manifest too large` | `read_text()` |
| 30 | `tools/lacos_software_center/check_center.py:105` | `path.stat().st_size > MAX_JSON_BYTES` | `FIXTURE_TOO_LARGE` | `read_text()` |
| 31 | `tools/mint_guest_preflight.py:129` | `path.stat().st_size > MAX_RELEASE_BYTES` | `oversized os-release` | `read_text()` |
| 32 | `tools/prepare_approved_art.py:49` | `path.stat().st_size > 12_000_000` | `Asset exceeds the safe source size limit` | `file_digest` (streams, no cap) |
| 33 | `tools/qa/acceptance_bundle.py:238` | `size > cap` | `artifact_too_large` | `read_bytes()` |
| 34 | `tools/qa/classic_build_gate.py:131` | `size > MAX_PNG_BYTES` | `screenshot outside safe size limits` | `read_bytes()` |
| 35 | `tools/qa/frame_measure.py:215` | `size > MAX_PNG_BYTES` | `{path}: {size} bytes exceeds decoder limit` | `read_bytes()` |
| 36 | `tools/qa/state_matrix.py:371` | `size > MAX_CLAIMS_BYTES` | `claims file exceeds {} bytes` | `read_text()` |
| 37 | `tools/qa/visual_gate.py:333` | `size > max_bytes` | `{path.name} is {size} bytes, limit is {max}` | `read_bytes()` |
| 38 | `tools/qa/visual_regression.py:517` | `size > limit` | `{path.name} exceeds the {limit} byte limit` | `read_bytes()` |

`main.cpp:1698/1572/1453`, `register_classic_preview.py:139`,
`check_pointers.py:76` also carry `message_blames_wrong_thing`.

### Rank 3 — wrong blame, no unbounded read (3 sites)

| # | Site | Gate | msg | What follows |
|---|---|---|---|---|
| 39 | `canopy_features/mint/install_recovery_plan.py:589` | `info.st_size > MAX_PLAN_BYTES` | `unsafe_plan_file` | `read(MAX_PLAN_BYTES + 1)` |
| 40 | `canopy_features/shell_packs/switch_transaction.py:611` | `target.stat().st_size > 1024 * 1024` | `INVALID_MANIFEST` | nothing; policy gate on the QML entrypoint |
| 41 | `prototype/classic/main.cpp:3448` | `candidate.size() > 5'000'000` | `TERMINAL_REFINEMENT_FAIL: unsafe or missing PNG` | `QImageReader` decode (bounded) |

A 2 MiB entrypoint or a 6 MiB PNG is reported as an invalid manifest or an
unsafe/missing file; the real reason (too large) never reaches the user.

### Rank 4 — metadata gate before a read that is itself capped (20 sites)

The read enforces the limit, so memory is safe. The metadata gate is redundant
and still refuses a sparse/FUSE/overlay file whose `st_size` overstates its
bytes; for regular files on a local filesystem this is theoretical.

| # | Site | Gate | Read |
|---|---|---|---|
| 42 | `canopy_features/shellpack/host.py:373` | `st.st_size > limit` | chunk loop + running `size > limit` |
| 43 | `canopy_features/shellpack/inventory.py:366` | `st.st_size > limit` | chunk loop + running total |
| 44 | `canopy_features/shellpack/installer.py:601` | `st.st_size > limit` | chunk loop + running total |
| 45 | `canopy_features/shellpack/installer.py:1599` | `st.st_size > MAX_FILE_BYTES` | chunk loop + running total |
| 46 | `canopy_features/shellpack/installer.py:868` | `st.st_size > MAX_JOURNAL_BYTES` | helper read, bounded by caller |
| 47 | `canopy_features/installer/rollback_ownership.py:105` | `path.stat().st_size > MAX_OWNED_BYTES` | chunk loop + running total |
| 48 | `canopy_features/mint/install_recovery_plan.py:140` | `info.st_size > limit` | `read(limit + 1)` + `len(data) > limit` |
| 49 | `canopy_features/settings/wallpaper_selection.py:287` | `0 < size <= MAX_ASSET_BYTES` | chunked read, **no** running total (window remains) |
| 50 | `canopy_features/performance/screenshot_limits.py:163` | `byte_size > limits.max_bytes` | 33-byte header read; cap is a policy gate |
| 51 | `canopy_features/performance/screenshot_limits.py:167` | `byte_size < MIN_PNG_BYTES` | same |
| 52 | `canopy_features/source_health/executor.py:666` | `0 < size <= MAX_DOC_BYTES` | helper read |
| 53 | `prototype/classic/LauncherBackend.cpp:153` | `size > MaxFileBytes` | `read(MaxFileBytes + 1)` |
| 54 | `prototype/classic/LauncherModel.cpp:181` | `size > MaxSnapshotBytes` | `read(MaxSnapshotBytes + 1)` |
| 55 | `prototype/classic/main.cpp:2146` | `info.size() > limit` | `read(limit + 1)` |
| 56 | `prototype/classic/main.cpp:1758` | `file.size() > 24'000'000` | `QImageReader` decode (no byte read) |
| 57 | `tools/check_shell_pack.py:126` | `target.stat().st_size > MAX_QML_ENTRYPOINT_BYTES` | none; policy gate |
| 58 | `tools/install_approved_art_zip.py:56` | `archive_path.stat().st_size > MAX_ARCHIVE_BYTES` | `ZipFile` (reads member by member) |
| 59 | `tools/mint_classic_qt_smoke.py:146` | `size > PNG_MAX_FILE_SIZE` | 8-byte header read |
| 60 | `tools/qa/acceptance_bundle.py:212` | `stat.st_size > cap` | chunk loop + running total |
| 61 | `tools/qa/stale_base_gate.py:165` | `size > MAX_SNAPSHOT_BYTES` | `read(MAX_SNAPSHOT_BYTES + 1)` |

(#49 is listed here but is the weakest of the band: the chunked read has no
running total, so the metadata gate is the only whole-file bound. Treat it as
rank 1 if the file can be slow-growing.)

## The three worst

1. **`canopy_features/launcher/launcher_favorites.py:145`.** A `st_size` over
   `MAX_STATE_BYTES` makes `_read` return `()`, which is indistinguishable from
   "the user has no favorites". The state file exists and is valid; the
   launcher silently shows an empty favorites set, then the next write may
   overwrite the good file with the empty list. Silent, unbounded read, and the
   data loss is persistent. This is the worst of the 61.
2. **`prototype/classic/RoundedDockIconProvider.cpp:259-260.`** A production
   icon above 3 MB (or below 100 bytes) sets `valid = false` for the whole
   three-density pack. The provider then falls back to non-production artwork
   with no error anywhere. A working, SHA-locked icon pack is disabled by a
   metadata number.
3. **`canopy_features/installer/autostart_consent.py:344.`** An over-limit
   `.desktop` file is recorded as `ObservedEntry(..., safe=False)` with a zero
   digest. The autostart entry works, but ownership reconciliation will treat
   it as foreign/unmanaged and may refuse to adopt or remove it. The error is
   silent and the record is wrong, not just the message.

`main.cpp:1698` (the #997 call site) is a close fourth and is the one the brief
already knows: the user sees "missing or unsafe" for a file that is present
and correct.

## Probably harmless

* The `shellpack` trio (`host.py:373`, `inventory.py:366`, `installer.py:601`,
  `installer.py:1599`) and `rollback_ownership.py:105`,
  `acceptance_bundle.py:212`: the chunk loop enforces the same limit from bytes
  actually read, so the pre-check cannot be the only guard. On a local ext4
  file the metadata is truthful; the redundant check costs nothing.
* `LauncherBackend.cpp:153`, `LauncherModel.cpp:181`, `main.cpp:2146`,
  `stale_base_gate.py:165`, `install_recovery_plan.py:140`: gate then
  `read(N + 1)`. The read is the real bound; the gate is a redundant early
  exit. A sparse file could still be refused, but nothing in this tree reads
  sparse files.
* `screenshot_limits.py:163/167` and `mint_classic_qt_smoke.py:146`: only a
  8–33 byte header is read; the size comparison is a policy cap on the whole
  image, and `st_size` is truthful for a PNG on disk.
* `main.cpp:1758` (wallpaper) and `check_shell_pack.py:126` /
  `switch_transaction.py:611` (QML entrypoint): policy caps on local files, not
  read bounds. The messages are accurate except `INVALID_MANIFEST`.
* `mint_guest_preflight.py:129` (`/etc/os-release`): a real file on a real
  filesystem; only an overlay or FUSE mount could overstate it.

## What I am unsure about

Stated plainly, because these are judgement calls rather than measured facts:

* **`installer.py:868`, `installer.py:1599`, `host.py:373`,
  `inventory.py:366`, `mint_classic_qt_smoke.py:146`** — confidence `low`: the
  read the sweep credits is 20–60 lines later, possibly in a helper. The gate
  may protect something smaller than the whole file. Needs a human read of the
  call chain before calling them defects.
* **`check_shell_pack.py:126`, `switch_transaction.py:611`,
  `install_approved_art_zip.py:56`, `main.cpp:1758`,
  `screenshot_limits.py:163`** — no read follows in the same function. I call
  them "policy caps that still refuse on metadata alone"; whether that is a
  defect depends on whether the cap is a product rule (it looks like one) and
  on whether the file can be on a filesystem that lies. I would not file these
  as bugs without the owner's view.
* **`main.cpp:3448`** — the message is wrong ("unsafe or missing" for an
  oversized PNG) but the decode is bounded by `QImageReader`, so only the
  wording is at fault. Ranked 3 on message quality, not on data risk.
* **`validate_five_production_icons.py:60`** — the lower bound `1 <=` is a
  separate refusal (empty file) that I report as a second finding on the same
  line. Whether an empty file should be refused is a product decision, not a
  size-gate defect.
* **Interprocedural cases are out of reach.** The sweep sees a comparison in
  the function that contains it. `tools/qa/vm_preflight.py:422` passes
  `key_info.st_size` into `key_problem(mode, size, ...)`, which refuses
  `size <= 0`; found by hand, not by the tool. Likewise a size stored in a dict
  and compared in another module. I did not find any such case that hides a
  working feature, but I cannot claim the sweep proves there are none.
* **The `real_bound` count (809) is mostly noise by design** — 691 are
  `len(path_or_name) > N`, which bound the value itself. They are counted so
  the total is honest, hidden from the table, and available with `--all`.

## Not a finding, but worth naming

* `rust/canopy-status/src/read.rs` is the corrected shape: no `st_size`
  anywhere, `take(limit + 1)` and a `collected.len() > limit` check. It is the
  reference implementation for any fix that follows this audit.
* `canopy_features/quick_controls/host_status_provider.py:529` explains in a
  comment why it never consults `info.st_size`. The comment-only mention is a
  false positive the sweep must not report, and does not.
* `display_decision` is empty in this tree. The comparison is what makes a
  gate; a metadata size that is only displayed cannot refuse a file.

## Ownership

I changed nothing outside `tools/qa/size_gate_sweep.py`,
`tests/test_c100_size_gate_sweep.py` and this note. Every finding above is
reported, not fixed; the two known defects (#995 fixed in Rust, #997 still
present in C++) are left to their owning workstreams.
