# Visual sign-off evidence — 2026-12-04

Owner-facing page: **[SIGNOFF.md](SIGNOFF.md)**. This file is the record behind it:
where every pixel came from, and which claims in the page are `unverified`.

Two visual decisions, two open pull requests against
`integration/canopy-plasma6-20261127`. The declarations quoted below were read at
trunk `e1e3046a`, the commit the two pull requests were reviewed against; this branch
is cut from the current trunk tip `3a58ea91`, which differs only by one added test
file (`tests/test_c100_badge_producer_wiring.py`) and touches none of them.

| | pull request | head commit | decision |
|---|---|---|---|
| capsule | [#1079](https://github.com/DevTunaSoft/Canopy/pull/1079) | `b9e2ee78451b32b00c6316ab43befa220f8789b6` | keep as framed / change surface / decline |
| icons | [#1085](https://github.com/DevTunaSoft/Canopy/pull/1085) | `cd639e1b25a93c4ac0e15f0bf641984264e0185a` | accept both / decline alias / decline label-only |

Nothing was compiled for this page, no guest was started, no CI run was re-triggered,
no click was driven and no assistive technology was run. The frames already existed;
they were downloaded, cropped, measured and quoted. The only thing rendered here is
the four launcher tiles, in a browser, from the repository's own SVG — and they are
named so.

## Where the frames came from

Both pull requests have a successful `Classic Qt build and runtime evidence` run on
their head commit. The three `classic-*.png` frames inside each run's
`canopy-classic-qt-evidence` artifact are the source of everything below.

| pull request | workflow run | artifact | frames taken |
|---|---|---|---|
| #1079 | [run 47405252779](https://github.com/DevTunaSoft/Canopy/actions/runs/47405252779), created 2026-12-04T19:09:04Z | [artifact 15877314910](https://github.com/DevTunaSoft/Canopy/actions/runs/47405252779/artifacts/15877314910) (`canopy-classic-qt-evidence`, 8 914 319 B) | `pill-1200x750.png`, `pill-1920x1080.png`, `pill-760x500.png`, both crops |
| #1085 | [run 47416065746](https://github.com/DevTunaSoft/Canopy/actions/runs/47416065746), created 2026-12-04T20:11:40Z | [artifact 15883598699](https://github.com/DevTunaSoft/Canopy/actions/runs/47416065746/artifacts/15883598699) (`canopy-classic-qt-evidence`, 8 911 417 B) | `launcher-1085-1200x750.png` |

How those frames are produced — `.github/workflows/classic-qt.yml`, job
`qt-evidence`, step *Capture three real screenshots from the compiled binary*:

```yaml
env:
  QT_QUICK_BACKEND: software
  LIBGL_ALWAYS_SOFTWARE: "1"
run: |
  timeout 40s xvfb-run -a ./build/classic/canopy-classic-spike --approved-art-dir prototype/classic/assets/approved --self-test-approved --self-test-size 1200x750 --self-test-screenshot test-artifacts/classic-1200x750.png
  python3 tools/check_screenshot.py test-artifacts/classic-1200x750.png 1200 750
```

So: real compiled binary, approved mode, an Xvfb framebuffer, software rendering,
no window manager, on a GitHub runner — **not** the Plasma 6 guest. The harness also
rejects any size outside 720 × 480 … 3840 × 2160 (`main.cpp`, *Self-test size outside
supported test range*), which is why 760 × 500 is the smallest frame that exists.

## Files

| file | what it is | provenance |
|---|---|---|
| `pill-1200x750.png` | whole frame, 1200 × 750 | CI artifact #1079, byte copy |
| `pill-1920x1080.png` | whole frame, 1920 × 1080 | CI artifact #1079, byte copy |
| `pill-760x500.png` | whole frame, 760 × 500 | CI artifact #1079, byte copy |
| `launcher-1085-1200x750.png` | whole frame, 1200 × 750 | CI artifact #1085, byte copy |
| `crop-1200x750-dock-capsule.png` | 690 × 120 crop of `pill-1200x750.png` at (320, 620), **1:1, no resampling** | derived |
| `crop-1920x1080-dock-capsule.png` | 690 × 120 crop of `pill-1920x1080.png` at (680, 950), **1:1, no resampling** | derived |
| `crop-1200x750-capsule-3x.png` | 95 × 50 crop of `pill-1200x750.png` at (870, 655), enlarged 3× nearest-neighbour | derived, enlargement |
| `tile-system-settings-before-reconstruction.png` | 193 × 116 launcher tile, **no artwork** | **reconstruction** |
| `tile-system-settings-after-reconstruction.png` | 193 × 116 launcher tile with `assets/icons/settings.svg` | **reconstruction** |
| `tile-startup-disk-creator-before-reconstruction.png` | 193 × 116, no artwork | **reconstruction** |
| `tile-startup-disk-creator-after-reconstruction.png` | 193 × 116, no artwork (the proposed state) | **reconstruction** |

The four `-reconstruction.png` files are not screenshots of Canopy. They are the
repository's own `settings.svg` and the tile metrics declared in
`LauncherOverlay.qml` (`launcherTileWidth: 193`, `cellWidth = Math.min(193, width /
columns)`, `cellHeight = panel.height < 410 ? 98 : 116`, icon 54 × 54, label 13 px
`#2c4055`, 7 px gap), rasterised in Chromium at 1:1 for the 1200 × 750 cell
(193 × 116) so the owner can see the real glyph at the size the launcher draws it. No
frame in either pull request contains either tile.

## Digests

```text
22ae362ac4ae9ad0a5376d51916edf660d195dc83db7cc4aa7d4cbd949190246  pill-1200x750.png
a5e4969472b06f69851d87c5a0a3a59a0f6bdfebf8bc1d8f8973db46556046f4  pill-1920x1080.png
bc443d276a87efc8bc6b640074a0308745b5d5aea59cdb61235f13372d7794a3  pill-760x500.png
4f85052331dc1bda07accfc935f1c9387f90a7b10426b2fd613b460c388c6f37  launcher-1085-1200x750.png
9bb794c1fd87c7b908f208968147d3c3e25682c78a0c87bde834c53b08ac8883  crop-1200x750-dock-capsule.png
a8608b4a9da5dd9ec6639a8fcee24c64ec772f8b5e70621410cf0348ca0a5b6f  crop-1920x1080-dock-capsule.png
a8c732fcd4d07f49d0cb2e679ab265c243f8e0dadabd2df34096cc9aabba6d29  crop-1200x750-capsule-3x.png
```

## How the measurements were made

Edge positions come from per-row and per-column luminance scans of the PNGs at 1:1
(a step of more than 4/255 is treated as an edge), then compared with the arithmetic
the QML declares. The two agree exactly:

| | arithmetic from source | measured in the frame |
|---|---|---|
| dock width | 8 × 58 + 7 × 7 + 2 × 14 = **541** | left edge 329, right edge 870 (542 span, ±1 AA) |
| dock box at 1200 × 750 | x 329.5–870.5, y 632–728 | x 329–870, y 632–728 |
| capsule box at 1200 × 750 | x 878.5–954.5, y 664–696 | x 879–954, y 665–694 (32 px with AA edges) |
| dock box at 1920 × 1080 | x 689.5–1230.5, y 962–1058 | x 689–1230, y 962–1058 |
| capsule box at 1920 × 1080 | x 1238.5–1314.5, y 994–1026 | x 1239–1314, y 995–1024 |

That the dock is 541 px and not 625 px is what proves the capsule is outside the dock
rather than a ninth tile: 541 + 8 + 76 = 625.

Surface colours are single-pixel samples from `pill-1200x750.png`: approved dock fill
`(116, 131, 144)` at (400, 638), capsule fill `(26, 40, 49)` at (900, 670). Contrast
3.87 : 1 is the WCAG relative-luminance ratio of those two sampled colours; it is a
composite over wallpaper, not a palette-to-palette figure.

## Claim ledger

Every claim on the page, and what backs it.

| claim | backed by |
|---|---|
| the capsule sits 8 px right of the dock, 76 × 32 | measured in both frames; `anchors.leftMargin: 8`, `height: canopyTheme.barHeight` |
| the capsule is outside the dock, not a tile | dock width 541 = 8 tiles + padding; 625 would be the inside case |
| the dock keeps eight tiles | both frames, and `Main.qml`'s approved model (8 titles) |
| the capsule is visible in approved mode | no `visible` binding in the diff; both frames are `--self-test-approved` and show it |
| it uses `dockSurface`, `dockBorder`, `cornerRadius`, `barHeight` | `Main.qml` background block, quoted on the page |
| the visible label is a literal `#f7f5eb` | `Main.qml` contentItem |
| no new palette entry, no deletion | `git diff e1e3046a pr1079 -- prototype/classic/Main.qml`: 56 insertions, 0 deletions |
| approved dock is light, capsule stays dark | `Main.qml` dock block (`#b0d6e8f6`, `#e1faffff` under `canopyApprovedMode`) plus the two sampled pixels |
| Tab reaches it; focus widens the border 1 → 2 px, colour unchanged; tooltip on focus | `activeFocusOnTab: true`, `border.width: … activeFocus ? 2 : 1`, `ToolTip.visible: hovered \|\| activeFocus` |
| `Accessible.name` is "Quick controls", label says "Controls" | `Accessible.name: "Quick controls"` vs `text: "Controls"` |
| at 760 × 500 neither dock nor capsule is visible | frame scan: launcher panel reaches y ≈ 470, the dock band is y 382–478 |
| at 760 × 500 the capsule would be at x 658–734 | arithmetic from the same declarations that reproduce the two measured frames |
| under 573 px window width the capsule leaves the window | `width: Math.min(root.width - 32, …)` arithmetic; harness refuses < 720 × 480 |
| the alias is one entry, `"system settings": "settings"` | `LauncherOverlay.qml`, quoted on the page |
| only six names may become a qrc URL | `bundledIconNames` array, `bundledIconUrl()` |
| both entries previously failed to load | `trunk-run-c470bccf.log` lines 61, 62 |
| 58 such lines, 58 distinct URLs | `grep -c "Cannot open"` → 58; `sort -u` of the URLs → 58 |
| no frame lists System Settings or Startup Disk Creator | all frames list the eight fixture apps only |
| the alias is not on the approved-mode path | `source: launcher.approvedMode ? image provider : launcher.bundledIconUrl(…)`; every frame is approved mode |
| tile metrics 193 × 116 / 54 × 54 / 13 px | `LauncherOverlay.qml` (`launcherTileWidth: 193`, `cellHeight: 98 \| 116`, Image 54, Label 13) |

### `unverified`

Claims that could not be checked against an artifact or a quoted line. They are on the
page as statements about the evidence, not as facts about the product.

1. **That any of this renders correctly in the Plasma 6 guest.** No guest frame exists
   for either change. Everything is CI/Xvfb.
2. **That a screen reader announces "Quick controls"**, that it is reachable in a real
   Tab chain, and that the press action fires. Source contracts only; no AT ran.
3. **That a pointer click opens the quick-controls panel.** Contracted in source
   (`onClicked → openQuickControls() → bridge.open()`); no click was driven anywhere.
4. **What the focused capsule looks like.** No frame has focus on it, and whether the
   active Qt Quick Controls style adds its own focus ring cannot be seen in any frame.
5. **That the capsule is inside the window at 760 × 500.** Arithmetic only; the frame
   hides the whole dock band.
6. **That a window narrower than 573 px clips the capsule.** Arithmetic only; the
   harness will not capture below 720 × 480.
7. **What a `System Settings` tile looks like in the running app, before or after.**
   No frame contains the tile; the page shows a labelled reconstruction.
8. **That `bundledIconUrl()` returns the settings URL at runtime.** The static gate
   (`tests/test_c100_qrc_asset_references.py`) is green on the head, but no render of
   the non-approved path exists.
9. **That the `kde system settings` title behaves as described.** It is excluded from
   the alias table by the PR body; that it resolves label-only is read from
   `bundledIconUrl()`, not observed.
10. **Why the launcher is open in frames the harness says it closes** ("leave it
    closed so the captured desktop remains the approved resting composition"). The
    frames are what they are; the cause was not investigated here.

### Corrections to the pull-request bodies

- **#1079** states the 760 × 500 placement as "dock right edge ≈ 626 px + 8 px gap +
  ~80 px capsule ≈ 714 px inside 760 px". Measured and recomputed, the dock's right
  edge is **650.5 px**, the capsule is **76 px**, so the capsule occupies
  **658.5–734.5 px**. The conclusion (it fits) holds; the numbers do not.
- **#1079** says the 760 × 500 frame shows "neither the pill nor most of the dock".
  The frame shows **neither, and no part of the dock**: the launcher panel covers the
  dock band entirely down to y ≈ 470 of a 478 px band.
- **#1079** says "eight dock tiles and a separate dark capsule" — confirmed in both
  frames — but does not note that the dark capsule is the *non-approved* surface
  token sitting beside the approved light dock. That is the visual question the page
  puts to the owner.
