# CDX-ICON-ALL-VERIFY-1218 — #1380-ready verification report

- **Task / PR:** `CDX-ICON-ALL-VERIFY-1218` — PR #1450 (OPEN, unmerged), branch `feat/cdx-icon-all-impl-1218`.
- **Exact head:** `984e8be69fbd55a714054f2c2605ccc0c7cf0413` (verified via `gh pr view 1450` and `git rev-parse HEAD` in the VM worktree).
- **Scope:** ICONS-ONLY verification. **CI-SCOPED / offscreen (classic) + Xvfb (modern).** No native session, no final visual acceptance, no release/main/security approval.
- **Actions not taken:** no merge, no approval, no PR/asset/layout/behaviour edit. One ordinary PR comment only.

## Build environment and exact-head build

| Item | Value |
|---|---|
| Worktree (VM) | `/home/canopy/cdx-icon-all-verify-1218-src` @ `984e8be...` |
| Build type | `Release`, `-j1` |
| Qt / CMake / Ninja / GCC | 6.10.2 / cmake version 4.2.3 / 1.13.2 / 15.2.0 |
| Rust | cargo 1.100.1 (3acc79c0c 2026-11-05), rustc 1.100.1 (20ddd0171 2026-11-25) |
| Classic configure/build RC | 0 / 0 |
| Modern configure/build RC | 0 / 0 |

| Shell (label) | Binary | SHA-256 |
|---|---|---|
| Cupertino/classic canopy-classic-spike | `/home/canopy/cdx-icon-all-verify-1218-build-classic/canopy-classic-spike` | `3fabcc0027bbd7a5a95c2a1cd649c46333ac1bd8c27988ae45843c885ea6d3dd` |
| Redmond/modern canopy-modern-spike | `/home/canopy/cdx-icon-all-verify-1218-build-modern/canopy-modern-spike` | `445cd58ef9dc9870e7876ba3dcc8a86d6ad73e82b06cd48fabfebd4afcaf8903` |
| compiled Qt SVG rasterizer | `/home/canopy/cdx-icon-all-verify-1218-qtsvg-raster` | `b076c4d49a4bf03c0cecbc3cd20368ea18ae1e86896097d22a7d5961c2ef6dd0` |

Compiled Qt SVG rasterizer used for icon scaling/contact rendering: `/home/canopy/cdx-icon-all-verify-1218-qtsvg-raster` (SHA-256 `b076c4d49a4bf03c0cecbc3cd20368ea18ae1e86896097d22a7d5961c2ef6dd0`).

## Compiled captures (3 supported resolutions, both shells)

| Shell | Resolution | Backend | Image SHA-256 | Structural/content gate |
|---|---|---|---|---|
| Cupertino/classic | 1920x1080 | offscreen | `4a1b98cb2f178dd34c8fa29305712236cf432f004bcf483b0377548ecadb81dc` | PASS — check_screenshot rc=0 |
| Cupertino/classic | 1200x750 | offscreen | `1d6ee0dd6e26cc950f30e8d48481a0dfb8a9abda723bd55f9249708bd2a79160` | PASS — check_screenshot rc=0 |
| Cupertino/classic | 760x500 | offscreen | `591cea6644d7727d47170c6ee0ce236a13c9381b3008d81bc6aae2e724a206cd` | PASS — check_screenshot rc=0 |
| Redmond/modern | 1920x1080 | Xvfb/xcb (software) | `88a51ced7772d0d9a09ba74829fddc3e27a4ba5b91027051a86d7353e4e8ed93` | FAIL — check_screenshot rc=1: synthetic surface draws no visible content (see Limits) |
| Redmond/modern | 1200x750 | Xvfb/xcb (software) | `5989c8d3a7241e9581d89340a5050c46e0fe879719e61db0e727139f9edb1c2f` | FAIL — check_screenshot rc=1: synthetic surface draws no visible content (see Limits) |
| Redmond/modern | 760x500 | Xvfb/xcb (software) | `d6931593074a47a859c61be4aaa81ed5358884b676b0abbed6537545a024f89c` | FAIL — check_screenshot rc=1: synthetic surface draws no visible content (see Limits) |

All six PNGs were parsed structurally (signature + IHDR) at the exact requested dimensions. Classic captures also passed `tools/check_screenshot.py` content check (non-background 70.246% / 67.194% / 51.018%).

## Contact sheet — all 30 mapped elementary adaptations

| Artifact | Detail |
|---|---|
| Path | `/home/canopy/cdx-icon-all-verify-1218-evidence/contact/cdx_icon_contact_sheet_mapped30_1218.png` |
| SHA-256 | `4e42329f1612570a591363276a9ffc389d1a35cf6965fe87a49c95f1c32d37d3` |
| Dimensions | 972x900 |
| Tiles | 30 mapped roles (6x5 grid), legend `/home/canopy/cdx-icon-all-verify-1218-evidence/contact/legend.txt` |
| Flagged (absent, not filled) | Weather, Maps — `FLAGGED_NO_GENUINE_MATCH` |

Functional inspection only: 30 distinct labeled tiles, no blank/duplicate tiles; icons from the MODIFIED-2026-12-18 adaptations. No visual-design judgment or approval.

## 32-role checks (4 checks x 3 supported sizes)

Supported icon raster sizes derived from capture resolution: 1920x1080=128px, 1200x750=80px, 760x500=51px.
Checks: `theme_lookup` (both shells), `icon_rendering`, `scaling`, `missing_icon`. Cells below are identical across all three sizes; full per-size evidence is in `icon_32role_checks.json`.

| # | Role | Class | theme_lookup | icon_rendering | scaling | missing_icon | Overall |
|---|---|---|---|---|---|---|---|
| 1 | Files | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 2 | Browser | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 3 | Mail | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 4 | Calendar | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 5 | Contacts | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 6 | Notes | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 7 | Photos | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 8 | Music | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 9 | Videos | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 10 | Camera | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 11 | Paint | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 12 | Documents | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 13 | Spreadsheets | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 14 | Presentations | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 15 | PDF Viewer | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 16 | Calculator | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 17 | Settings | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 18 | Terminal | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 19 | System Monitor | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 20 | App Hub | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 21 | App Launcher | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 22 | Clock | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 23 | Weather | missing | PASS | NOT_RUN | NOT_RUN | FLAGGED_NO_GENUINE_MATCH | **FLAGGED_NO_GENUINE_MATCH** |
| 24 | Maps | missing | PASS | NOT_RUN | NOT_RUN | FLAGGED_NO_GENUINE_MATCH | **FLAGGED_NO_GENUINE_MATCH** |
| 25 | Screenshot | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 26 | Archive Manager | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 27 | Downloads | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 28 | Trash | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 29 | Home | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 30 | Network | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 31 | External Drive | mapped | PASS | PASS | PASS | PASS | **PASS** |
| 32 | Documents Folder | mapped | PASS | PASS | PASS | PASS | **PASS** |

**Counts:** PASS=30, FLAGGED_NO_GENUINE_MATCH=2. No `FAIL`, no `BLOCKED`.
Weather and Maps are `FLAGGED_NO_GENUINE_MATCH`: both shells correctly return a fallback plus `ROLE_ASSET_MISSING` WARN; rendering/scaling are `NOT_RUN` because there is no genuine asset. No substitute was fabricated.

## Manifest / asset integrity

- Originals byte-preserved: 30/30
- Adaptation SHA-256 matches ATTRIBUTION_MANIFEST: 30/30
- `verify_icon` PASS on adaptations: 30/30
- Mismatches: none
- Eight former approved PNG masters: byte-identical on disk, manifest match 8/8, unreferenced as historical masters.

## CI check runs at the exact head (latest attempt per check, by `started_at`)

| Check | Run ID | Conclusion |
|---|---|---|
| foundation | 155881013841 | SUCCESS |
| fake-gio-launch-fixture | 155881043887 | SUCCESS |
| Pin audit and pin-kind contract | 155881013820 | SUCCESS |
| qt-evidence | 155881103877 | SUCCESS |

Superseded attempts at the same SHA (not counted as current): foundation 155880677468 FAILURE and qt-evidence 155880677769 / fake-gio 155880677916 CANCELLED, all started ~17:46:19-22Z before the green reruns at ~17:47Z. CI green is not merge authorization.

## Limits, blockers, honest reds

- **Modern (Redmond) captures:** binary self-test markers `MODERN_SURFACE_READY`, `MODERN_SURFACE_SELF_TEST_PASS`, `MODERN_SCREENSHOT_OK` and RC=0 for all three sizes, but `tools/check_screenshot.py` content gate FAILs (0.011% / 0.025% / 0.058% non-background vs 1.0% minimum). Cause: at this head the Modern spike loads `ui/Main.qml`, a static, synthetic taskbar *wiring descriptor* (`Item`, no drawables / no visible chrome). This is a CI-SCOPED synthetic-surface content FAIL, not an icon regression and not a visual-acceptance result. Behaviour was not edited.
- **Weather / Maps:** `FLAGGED_NO_GENUINE_MATCH` (no genuine upstream source); deliberately not filled.
- **Native session / owner final visual acceptance:** `NOT_RUN` / `AWAITING_OWNER`. `release_ready=false`.
- **Local full suite at this head:** RED under shared load — **2 failures / 4 errors**. Retained as RED verbatim; not relabeled as a pass and not attributed to this icons-only diff.
- No approval, no merge, no main/release/security claim.

## Lock / lease

- Shared `C:/Users/X1/canopy-work/.onlyone.lock`: never killed/disabled; all heavy work wrapped in `onlyone.sh --wait 2400`. Acquired with `waited=1s` at 12:22:09-06:00 and auto-released by the wrapper EXIT trap at completion (host wrapper RC=0).
- `C:/Users/X1/scratch/build.lock`: acquired with `noclobber`, first field `HERMES-ICON-ALL-VERIFY-1218`; release pending under the first-field guard at task end.

## Artifacts (all SHAs recomputed from disk)

- Consolidated manifest: `/home/canopy/cdx-icon-all-verify-1218-evidence/evidence_manifest.json` — SHA-256 `366c8ea433020407770c72e7a3cd5cf8566fc08fc43715eb57870f169d610893`.
- 32-role checks: `/home/canopy/cdx-icon-all-verify-1218-evidence/icon_32role_checks.json` — recomputed SHA-256 `4ec507f8a00f9c222373346fe537343b5a64553ce48b9b54d4e1cb77b4d40144`.
- Logs: `build-meta.txt`, `capture-meta.txt`, `contact-meta.txt`, per-size classic/modern self-test logs under `.../evidence/logs/`.
