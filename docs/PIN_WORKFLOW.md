# Pin workflow

Read this before changing a QML file, an approved asset, or any file named in
a pin table. A pin is a literal digest recorded in a test or guard: a record
of an approved state, not a cache to update until CI is green.

## The five pin kinds

| Kind | Where it lives | What it records and computes | A wrong value means |
|---|---|---|---|
| Projection | `BASE_VISUAL_PROJECTION_SHA256`, `tests/test_classic_status_a11y.py:45` | The five Classic QML panels with every `Accessible.*` line and the A11Y-ANNOUNCE block removed; `visual_projection()` line 82 sha256s the UTF-8 text. | A rendered byte moved, or a raw digest was pasted in. It is line based, so removing a continuation line of an `Accessible` binding also moves it. |
| Rendered half | `RENDERED_VISUAL_SHA256`, `tests/test_nd041_native_settings_controls_wiring.py:29` | `SettingsPanel.qml` and `QuickControlsOverlay.qml` from the first `visible: opened` line to EOF; `rendered_visual_half()` line 52 sha256s that half. | Geometry, colour, font, label or order moved below the boundary, or the boundary line moved. Above it is state wiring only. |
| Raw sha256 | `MERGED_SHA256`, `tests/test_native_display_response.py:26` | Whole-file bytes of 8 paths: four display modules, `main.cpp`, its test, a vectors JSON and the doc; `test_merged_display_modules_byte_identical_at_tip` line 202. | Any byte changed, comments and whitespace included. It cannot tell visual from nonvisual. |
| Git blob | `pinned`, `tests/test_classic_qt_source.py:59` | SHA-1 of `HEAD:<path>` for 12 approved art and manifest paths; `committed_blob_sha1` line 91 reads `git show`, not the working tree. | The commit's bytes differ, by content or line endings. A working-tree digest is the wrong value. `DockTile.qml` and `manifest.json` also carry scalar git-blob pins in `tests/test_classic_dock_frozen.py`. |
| Protected asset | `PROTECTED_FILES`, `tools/protected_asset_guard.py:37` | SHA-256 plus exact byte count for 12 owner-approved files; `sha256_file()` line 117, `check()` line 128. | Approved artwork or theme bytes moved, or a substitute, symlink, missing or extra file appeared. The guard fails closed. |

## A change does not refresh its own pin

The commit that edits a pinned file must not edit its pin. Refresh it in a separate commit. The reasons:

- A pin records an approved state, not a convenience for a green build. If the same commit writes it, the check proves only that the file equals itself.
- Review needs the byte delta. A pin-only diff hides what moved; the old value, the new value and the reason are the evidence.
- The approved baseline is the comparison. `PIN_TIP_COMMIT` and the recorded values are what was approved; overwriting them in the change erases it.
- It invites the wrong function. Pasting any 64-hex value to get green is how a raw digest lands in a projection table; that happened once this cycle and had to be corrected.
- Protected assets need a separate owner decision, which a self-refresh bypasses.

Who may move an ordinary pin: the contributor may prepare the refresh commit
after independent review accepts the visual delta; the reviewer and integrator
authorize it, not the author alone. Who may move a protected pin: only the
repository owner, after an explicit decision recorded in the PR. An agent may
prepare that patch and may not move the pin on its own authority.

## Protected assets

`tools/protected_asset_guard.py` pins 12 files by sha256 and exact byte count:

| File | Bytes |
|---|---:|
| `prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png` | 3,107,170 |
| `prototype/classic/assets/wallpapers/Canopy_Classic_Master_Wallpaper_1920x1080.png` | 3,107,170 |
| `prototype/classic/assets/owner_icons_20261126/icons/Browser.png` | 1,486,089 |
| `prototype/classic/assets/owner_icons_20261126/icons/Calendar.png` | 1,335,224 |
| `prototype/classic/assets/owner_icons_20261126/icons/Files.png` | 1,361,122 |
| `prototype/classic/assets/owner_icons_20261126/icons/Mail.png` | 1,349,678 |
| `prototype/classic/assets/owner_icons_20261126/icons/Music.png` | 1,376,747 |
| `prototype/classic/assets/owner_icons_20261126/icons/Photos.png` | 1,753,021 |
| `prototype/classic/assets/owner_icons_20261126/icons/Settings.png` | 1,399,959 |
| `prototype/classic/assets/owner_icons_20261126/icons/Terminal.png` | 1,349,088 |
| `prototype/classic/DockTile.qml` | 3,043 |
| `prototype/classic/Theme.qml` | 899 |

`python tools/protected_asset_guard.py verify --root .` checks every file is
regular, not a symlink, with the exact sha256 and byte count, and scans the
three asset directories for unexpected members. `selftest` proves the negative
controls on synthetic copies only. The pins were taken at `PIN_TIP_COMMIT`
`3980d279bc8225fb310b28c18b8a50dbb6acfbe0`. A green guard is not permission to drift.

Any value here, or `PIN_TIP_COMMIT`, moves only after the owner decides and the decision is recorded in the PR.

## Tools

```
python tools/qa/pin_audit.py report
python tools/qa/pin_audit.py check
```

`report` prints every pin with its recorded and computed value plus a
copy-paste replacement; it exits 0 even when stale. `check` exits 1 on stale
and 2 when the audit cannot complete, so it is the CI form. On `07943b25` it
reports 48 pins in 6 kinds, all MATCH; the sixth kind is the approved-art manifest.

```
python -m unittest tests.test_c100_pin_kind_contract
```

This recomputes every entry with its own table's function. A raw digest for
`QuickControlsOverlay.qml` in a projection table fails as:

```
PIN_KIND_CONTRACT_FAILURE
  kind:   projection:visual_projection
  table:  BASE_VISUAL_PROJECTION_SHA256 (tests/test_classic_status_a11y.py)
  pin:    'c0a3961d6afa28e449e4f975d13ce6319081da57494cbd05372b8286e522cba0'
  actual: '543c699ea13f2bf7978f6b42581c422e955fb215c86de5811a0478beb56c7fdf'
  reason: this table pins sha256(visual_projection(text)); a raw-bytes hash or a different projection is the wrong kind here
```

If either tool path is absent on your checkout, it has not reached your branch; run the owning test modules instead of hand-computing.

None of the commands above is the foundation verdict. After a pin refresh run
`python tools/check_foundation.py`: it runs the shape checks and then the same
`python -m unittest discover -s tests -v` suite the `foundation` job runs,
prints `PASS` only when both pass, and exits non-zero naming the failing test
otherwise. `python tools/check_foundation.py --shape-only` prints
`SHAPE PASS (suite not run)`; it is a fast shape check and is not a green
verdict for a pin change.

## Worked example

`c867b0ae` changed `prototype/classic/QuickControlsOverlay.qml` (badge,
subheading, 70% scrim) and touched no pin. `7709d9ba` refreshed two pins:

| Table | Old | New |
|---|---|---|
| Projection | `7754bd824a6dda993609b264be16dfc8b884cc211f68f9bdb4cc262ff4d92cef` | `330fcf2875597cd66a83c8f5ba8e085e63036d8deb32f716bccd180025583405` |
| Rendered half | `257e00bb5f337495bcd46ba97c34cbdb33d68ac99566802e7bd92f0e4d4fd02b` | `0beb7ecada80299c0cbafbacf2d9e99cfaf7b4e3640af3e7bad89243c2dd0a46` |

A refresh commit message must record both moves, with abbreviated values:

```
test(classic): refresh the two QuickControlsOverlay visual pins

The quick-controls panel gained a per-row state badge, a summary
subheading and a 70% scrim, so both recorded digests moved.
projection 7754bd82 -> 330fcf28 (tests/test_classic_status_a11y.py)
rendered   257e00bb -> 0beb7eca (tests/test_nd041_native_settings_controls_wiring.py)
```
