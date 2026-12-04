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

The refresh flow is three commands, in this order:

```sh
python tools/qa/pin_refresh.py check
python tools/qa/pin_refresh.py explain prototype/classic/QuickControlsOverlay.qml
python tools/qa/pin_refresh.py refresh --reason "what moved and why it is acceptable"
python tools/qa/pin_refresh.py check          # expect 0
```

`check` names every stale pin with its recorded and computed digest and exits 1
(2 when the audit cannot complete). It calls `pin_audit.audit()`, the same
function `.github/workflows/pins.yml` runs, so it cannot disagree with CI about
what is stale. `explain <file>` says which pin covers a file, which modules read
that table, and what a change to the file means for each reader; it exits 1 when
no pin covers the file.

`refresh --reason "<sentence>"` moves exactly the stale entries of the three
plain sha256 tables (`MERGED_SHA256`, `BASE_VISUAL_PROJECTION_SHA256`,
`RENDERED_VISUAL_SHA256`), prints the pin-table diff and a suggested commit
message, then re-reads the tables it wrote. It refuses an empty or
whitespace-only reason, an unknown table, a pin whose file is missing, a
recorded value that moved since `check`, an edit larger than the file it
describes, and - this is the rule, enforced - a pinned source file that is
dirty in the worktree. **A pin moves in its own commit**: commit the change
first, then refresh, then commit only the pin table the tool touched. The tool
refuses because the two commits are the record of what moved; squashing them
destroys the only evidence a reviewer can check. It also never touches a
matching pin, so a second `refresh` is a no-op.

`refresh` and `explain` do not decide whether a change was approved. They make
the recorded value equal the bytes on disk and cannot tell a changed file from a
mistyped pin. The reviewer still needs the diff of the pinned file, a rendering
or projection diff for a visual change, and the owner's recorded decision for
approved art.

The read-only audit stays available for a whole-tree view:

```
python tools/qa/pin_audit.py report
python tools/qa/pin_audit.py check
```

`report` prints every pin with its recorded and computed value plus a
copy-paste replacement; it exits 0 even when stale. `check` exits 1 on stale
and 2 when the audit cannot complete, so it is the CI form. On `07943b25` it
reports 48 pins in 6 kinds, all MATCH; the sixth kind is the approved-art manifest.

```sh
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

If `tools/qa/pin_refresh.py` or `tools/qa/pin_audit.py` is absent on your
checkout, it has not reached your branch; run the owning test modules instead
of hand-computing.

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
