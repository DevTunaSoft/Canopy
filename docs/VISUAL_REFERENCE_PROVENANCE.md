# Canopy Classic — visual reference provenance (restored evidence record)

**Status:** `EVIDENCE_RECONCILED`, `VISUAL_REVIEW_PENDING`,
`AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE`. This is a provenance record, **not**
owner visual approval, a redistribution license, or permission to change art.

This file restores the link cited by [prototype/classic/README.md](../prototype/classic/README.md)
and [prototype/classic/assets/ARTWORK_REGISTER.md](../prototype/classic/assets/ARTWORK_REGISTER.md),
which was absent at integration tip `f1186683a0bc35d12870fcf87555841ec031e96b`.
It is **reconstructed from verified repository and scratch evidence**; it is not
a byte-for-byte recovery of the older document (last seen in local history at
`e161754`). Historical statements below are labelled as such and do not override
the SHA-locked eight-master record.

## 1. Current source of truth: eight owner-supplied masters

- Source ZIP: `C:/Users/X1/Downloads/Canopy_Tux_Transparent_Icons.zip`
- Source ZIP SHA-256:
  `d84916fbe66f05821167c73b3fa5bde1a039547fb6f5d7969c666b1f2457415d`
- Byte-for-byte master copies:
  `prototype/classic/assets/owner_icons_20261126/icons/*.png`
- Authoritative digest table and canvas/alpha gate:
  [owner_icons_20261126/manifest.json](../prototype/classic/assets/owner_icons_20261126/manifest.json)
  (manifest SHA-256 `98890a2e13dd2b8a349effd93118f5d3e67a839a38c3d2a7766b88ca54d4642b`)
- Opt-in semantics and the same eight digests:
  [CLASSIC_OWNER_ICONS_OPTIN.md](CLASSIC_OWNER_ICONS_OPTIN.md). That opt-in is
  explicitly **not** owner visual approval and does not change the default
  approved-art path.
- The manifest is embedded into the binary by the existing Classic CMake rule,
  so a caller cannot substitute a different manifest. Eight of eight master
  digests agree across the ZIP/manifest/docs/git-blob chain; no master has
  changed since the set was introduced (verified in the agent140 provenance
  report, scratch SHA-256 `d4d9f4756ae21c58a5952f921bfd56587fdb3a78c8e4ddb676e12887d120aa76`).

## 2. Normalization record and its evidence boundary

The documented transform is: crop the ZIP member's alpha bounding box at
threshold 8, resize to an exact 1120×1120 square, then center it on a
1254×1254 transparent canvas (offset 67). The tracked, machine-readable record
is [normalization_square.json](normalization_square.json).

**The originally cited scratch `normalization_square.json` is `ABSENT`.** The
tracked file is a `RECONSTRUCTED_NOT_ORIGINAL` record built only from verified
evidence; it does not recover the missing file and does not fabricate its hash.
A Pillow reproduction (scratch `normalization_reproduction.json`, SHA-256
`824f6f4f92ff7da374f1ff5c1ebcb0a234df101d5cfcbd2f469222779d888971`) matched
Terminal's alpha plane but did **not** reproduce all eight masters byte-for-byte.
ZIP → master **byte-level re-derivation is `NOT_PROVEN`**; the authoritative
links remain the pinned ZIP SHA, the eight master SHAs, the docs, and the git
blobs. This is an evidence gap, not a contradiction. See
[ICON_OPTICAL_REVIEW.md](ICON_OPTICAL_REVIEW.md) for why heuristic optics output
must not be turned into artwork edits.

## 3. Corrected-icon evidence (preview only, no runtime substitution)

Agent141's draft `visual/owner-icon-corrected-derivatives-20261129-agent141`
(head `effe9e822e27c14581a9fe34494a3ff6aeea35e3`, base
`3980d279bc8225fb310b28c18b8a50dbb6acfbe0`) added a **separate preview
directory** only. Every one of its eight transforms is
`{"kind":"copy","dx":0,"dy":0,"alpha_cleanup":false}`; its additive manifest
SHA-256 is `c6059813cd182a36cc1498ab302c1b51654f0b1b689938582e5beedc13c88396`.
That pass recorded deterministic regeneration, 54/54 targeted tests, 21/21 CI
fault-injection regressions, a full `Ran 4801 tests ... OK` suite, and 3/3 green
PR checks. It did not alter any master, QML, dock geometry, wallpaper, or the
default approved-art path; the Terminal `(0,+12)` candidate was **not applied**.
This is cited as provenance of a bounded preview set only, never as visual
approval or authorization to substitute artwork.

## 4. Wallpaper, dock and frozen-icon pins (unchanged by this record)

- Approved static wallpaper remains `prototype/classic/assets/wallpapers/blue-current.svg`;
  it is not the recovered forest moodboard imagery. See
  [WALLPAPER_CHANGE_PATH_CONTRACT.md](WALLPAPER_CHANGE_PATH_CONTRACT.md).
- Dock geometry and `prototype/classic/DockTile.qml` (54px art slot, 58x70 tile,
  88px dock) stay frozen; no QML bytes are changed here.
- [CLASSIC_FIVE_DOCK_PRODUCTION_ACCEPTANCE.md](CLASSIC_FIVE_DOCK_PRODUCTION_ACCEPTANCE.md)
  pins the five-icon production pack, the eight unchanged source masters, and
  the **frozen three** (Calendar, Photos, Music). CI-only hashes there are
  explicitly labelled `CI_ONLY_NOT_ON_DISK` and are not re-declared as tracked
  blobs.
- No PNG, QML, wallpaper, dock pin, VM, visual asset, or global config is
  modified by this documentation fix.

## 5. Historical record (superseded, retained for honesty)

- PR #72's combined tree+penguin emblem and colored penguin were rejected as a
  false claim of supplied artwork; the invented `icons/canopy.svg` is retired.
- A recovered `Minimalist White Penguin Silhouette.png` (1254×1254, source
  SHA-256 `6bc6fbf22a8da5f20af4b6f35ec6647dbb80923d96480d831190d6159282724f`)
  was the historical white-on-black launcher reference. The owner later
  explicitly required a **full-color Tux** launcher; the white-only instruction
  is historical, not active.
- The recovered `Canopy Desktop Shell Brand Moodboard.png` documents six dock
  *categories* only. Its exact icon artwork is **not proven to be a
  user-approved redistributable icon set**. No Apple-owned Finder, Safari,
  Photos, Settings or Trash graphic may be extracted or redistributed. The
  register's `NOT DESIGN-APPROVED` status is preserved verbatim.

## 6. Hard gates and verification

Never claim "exact icons you sent" from the moodboard alone; never infer
licensing, screenshot acceptance, high-DPI behavior, the superseded desktop environment acceptance, or
owner approval from CI. Real compiled-Qt review, the superseded desktop environment validation and explicit
human acceptance remain outstanding.

Run the permanent link/hash gate from the repository root:

```sh
python tools/check_provenance_links.py
python -m unittest tests.test_provenance_links -v
```

The gate checks every local Markdown link in the in-scope docs, the ZIP SHA
across manifest/docs/record, all eight master SHA-256 values and alpha boxes,
the explicit `ABSENT`/`NOT_PROVEN` labels, and any on-disk scratch evidence by
rehashing it. Scratch evidence that is not on disk is reported as an advisory,
never as a pass.
