# CDX-ICON-VERIFY-FINAL-1218 — #1380-ready icons-only compiled verification at PR #1444 exact head

**Task id:** `CDX-ICON-VERIFY-FINAL-1218`
**Date:** 2026-12-19 UTC (2026-12-18 CST session)
**Subject:** PR #1444 (`feat/cdx-icon-impl-1218`) exact head `5a4e029b54d6e22c7de3d030c49fdfbc99900e24`
**Report type:** read-only / evidence-producing. No merge, approval, PR edit, visual acceptance, or change to approved assets, layout, behaviour, wallpaper, settings, workflows or pins.
**Authority:** PC 1 sole CDX owner (2026-12-15 takeover); active authority PR #1405 commit `47fb48d4181970fd94034e4681bfdc19d0697c38`. #1380 remains open and owner-gated.

---

## 1. Identity, lease and exact head

| Item | Value |
|---|---|
| PR | #1444, OPEN, non-draft, `https://github.com/DevTunaSoft/Canopy/pull/1444` |
| Exact head verified | `gh pr view 1444 --json headRefOid` → `5a4e029b54d6e22c7de3d030c49fdfbc99900e24`; guest worktree `git rev-parse HEAD` → same |
| Base | Brief stated `1d9a2353`; live `baseRefOid` at verification = `62ec4b56ad7c884b28deda85d56c089b862606c1` on `integration/canopy-plasma6-20261127`. `1d9a2353` is not an ancestor of the head. Recorded as a brief/base drift, not a head ambiguity; the exact head is unambiguous. |
| Build lock | Acquired `set -o noclobber`, first field `HERMES-ICON-VERIFY-FINAL-1218`, line `HERMES-ICON-VERIFY-FINAL-1218 2026-12-19T05:57:51Z`. Released under first-field guard (`awk '{print $1}'` == tag) after all captures; `build.lock` absent at finish. |
| Guest / SSH | `Canopy-Test-Plasma6` {3aecd840-4dd6-4481-913f-64a289da406d}, running; key `C:/Users/X1/.ssh/canopy_plasma6_ed25519`; `ssh -p 2223 canopy@127.0.0.1` → `SSH_OK`, uid 1000; Ubuntu 26.04 LTS. |
| Toolchain | Qt 6.10.2 (Core/Quick/Svg), CMake 4.2.3, Ninja 1.13.2, GCC 15.2.0, cargo/rustc 1.100.1, ImageMagick 7.1.2-18. |

**CI at this head (latest attempt per name; a superseded earlier failure/cancelled attempt also exists at the same head):** foundation `155665387761` SUCCESS; fake-gio-launch-fixture `155665388468` SUCCESS; Pin audit and pin-kind contract `155665388323` SUCCESS; qt-evidence `155665438252` SUCCESS. Green CI is build/runtime evidence only, not visual acceptance or merge authorization.

## 2. Exact-head source verification

Guest `git -c credential.helper= fetch --depth=1 origin 5a4e029…` → rc=0; detached worktree `/home/canopy/cdx-icon-verify-1218-src`, `git status --short` empty. Key file SHA-256 recomputed on the guest and independently from host `git cat-file blob <head>:<path>` — all identical:

| Path | SHA-256 (guest == host) |
|---|---|
| `prototype/classic/CMakeLists.txt` | `35a28ce08910c8bc145298b7d9c169ed3d5f3492797f6986d4276fee47fddcda` |
| `prototype/classic/main.cpp` | `e0acd4fc487f338e3d1ad5cc4ea8140225ed808d7c40aef66ce75c07fa16011f` |
| `tools/check_icon_set.py` | `507056b3616981cb0b39d78433102f9dff6f07b97f66211058befd471880bc1e` |
| `canopy_features/apps/icon_role_registry.py` | `d9ddadeb909d58446a51f857fd6e1d0cb425791e862308a561610550c02c060a` |
| `tools/shell_packs/modern/CMakeLists.txt` | `78a2934fcc482880493b1e94ec756d89847654004e13cbe5bea51ee9ef0b13ef` |

## 3. Builds — both CDX shells, Release, `-j1`, no source edits

| Shell | Producer | Configure | Build | Binary | Binary SHA-256 |
|---|---|---|---|---|---|
| Cupertino (Classic) | `prototype/classic` → `canopy-classic-spike` | CMake/Ninja Release, cargo on PATH; `CLASSIC_CONFIGURE2_RC=0` | `cmake --build … -j1` → `CLASSIC_BUILD2_RC=0` (136/136) | `/home/canopy/cdx-icon-verify-1218-build-classic/canopy-classic-spike` | `4742f285b24a838c855c68a73a5a9aec15d647faf662549565853ffbc84be24d` |
| Redmond (Modern) | `tools/shell_packs/modern` → `canopy-modern-spike` | CMake/Ninja Release, `CANOPY_QMLTESTRUNNER=/usr/lib/qt6/bin/qmltestrunner`; `MODERN_CONFIGURE_RC=0` | `cmake --build … --target canopy-modern-spike -j1` → `MODERN_BUILD_RC=0` | `/home/canopy/cdx-icon-verify-1218-build-modern/canopy-modern-spike` | `ea39c73b761ffcfe16200051b7615376e0446a8a5c6ab44399434e054901c1dd` |

First Classic configure failed only because non-login SSH omits `~/.cargo/bin` from PATH (`Could not find CANOPY_CARGO_EXECUTABLE`); no source change was made — reconfigure with `export PATH=/home/canopy/.cargo/bin:$PATH` succeeded. Qt SVG raster helper for contact-sheet tiles: `/home/canopy/cdx-icon-verify-1218-qtsvg-raster`, SHA-256 `365e72929fd052e5fdcceaa965d1765a3b20ad80cc1efee255e18f53e449b573`.

## 4. Compiled captures — supported resolutions

Supported sizes (CI `classic-qt.yml` / `tools/mint_classic_qt_smoke.py`): **1920x1080, 1200x750, 760x500**. Cupertino ran offscreen with the exact-head staged v3 five-icon production pack (`production-icons/manifest.json` SHA-256 `8879e5272bad316f5dcc25e4a42666c9da89ab4472ebfbee7eeac3cf46a704d7`); `QT_QUICK_BACKEND=software`, `LIBGL_ALWAYS_SOFTWARE=1`, `QT_QPA_PLATFORM=offscreen`. Redmond ran under `xvfb-run -a -s "-screen 0 WxHx24"`, `QT_QPA_PLATFORM=xcb`. All PNGs were validated on the guest and SHA-256 recomputed independently on the host; IHDR dimensions are exact.

| Shell | Resolution | Runtime label | Bytes | IHDR | SHA-256 | Evidence |
|---|---|---|---|---|---|---|
| Cupertino | 1920x1080 | compiled / offscreen (CI-SCOPED) | 1,826,832 | 1920x1080 | `a00c042ba21f3c9c4173918b59aaeec1595a43c85e3d3d7a95f71ca2b25176f7` | rc=0, 26 `SELF_TEST_PASS`, `check_screenshot.py` rc=0 |
| Cupertino | 1200x750 | compiled / offscreen (CI-SCOPED) | 846,460 | 1200x750 | `94edc73368b396c14af34c8f168b4de4c1010484879a09ff7f5aa2b44be74c55` | rc=0, 26 markers, check rc=0 |
| Cupertino | 760x500 | compiled / offscreen (CI-SCOPED) | 243,592 | 760x500 | `a5132ae0e947fc7194ae5738b3a7fc7c19886e9c28ba26e02d7c780e95e6cb0d` | rc=0, 26 markers, check rc=0 |
| Redmond | 1920x1080 | compiled / Xvfb offscreen (CI-SCOPED) | 12,562 | 1920x1080 | `88a51ced7772d0d9a09ba74829fddc3e27a4ba5b91027051a86d7353e4e8ed93` | rc=0, `MODERN_SURFACE_READY`, `MODERN_SURFACE_SELF_TEST_PASS`, `MODERN_SCREENSHOT_OK` |
| Redmond | 1200x750 | compiled / Xvfb offscreen (CI-SCOPED) | 7,320 | 1200x750 | `5989c8d3a7241e9581d89340a5050c46e0fe879719e61db0e727139f9edb1c2f` | rc=0, three markers |
| Redmond | 760x500 | compiled / Xvfb offscreen (CI-SCOPED) | 4,584 | 760x500 | `d6931593074a47a859c61be4aaa81ed5358884b676b0abbed6537545a024f89c` | rc=0, three markers |

Functional-only inspection (no visual approval): the Cupertino 1200x750 frame shows top bar, menu bar, a Files window and the eight-icon dock — a populated frame, not blank. The Redmond 1200x750 frame shows the documented minimal standalone Modern spike strip (top-left bordered tiles), not an installed Redmond desktop. **No design judgment, no final visual acceptance.**

**Label discipline.** `compiled` = produced by the exact-head binaries above; `offscreen`/Xvfb = virtual framebuffer captures, not a physical 1920x1080 screen; `CI-SCOPED` = capability evidence, not native Plasma acceptance; `historical` = prior-head captures (e.g. `24ca7f58`, `6f4c5e37`, `b57c1e46`) which are **not** relabeled to this head; `native` = no native interactive-desktop capture was produced in this task and none is claimed.

## 5. Contact sheet — 4 mapped + 8 approved masters

Path: `C:/Users/X1/scratch/CDX-ICON-VERIFY-FINAL-1218/contact/cdx_icon_contact_sheet_1218.png` (guest: `/home/canopy/cdx-icon-verify-1218-evidence/contact/cdx_icon_contact_sheet_1218.png`), 648x516 PNG, **SHA-256 `70c10d4e0914c623eeac5258df190e9b2732a3f7e81c66ad6a548bcebdb302a0`**. Four columns x three rows, 12 labeled tiles in #1380 `REQUIRED_ROLES` order. The 4 mapped SVGs were rasterized with Qt `QSvgRenderer` (the renderer family the app uses) because ImageMagick's MSVG renderer dropped gradient detail; no source asset bytes were modified. All 8 approved masters were re-hashed and match the committed manifest byte-for-byte (`manifest_match=true` for all eight).

| # | Role | Class | Source asset SHA-256 |
|---|---|---|---|
| 1 | Files | approved | `aa659307d1a5273fdaa61a9df6f8f70546882d6e89b1380b23ff0f9eb59bf57b` |
| 2 | Browser | approved | `28283672dec0621172f3cf793dc6f00174fdce944d986ff144a1d2d1a881469a` |
| 3 | Mail | approved | `7baad00f0ddd507b1def24dc067e949e32991e3db06d246bf3a61ec9eaf98b79` |
| 4 | Calendar | approved | `c99c3356a178f8d0a28c809fada712c8df571c12db8d0f3472521f732fa559b2` |
| 5 | Photos | approved | `8ed643b8f67e676ae1ffddfd997cc1156fbc859acfd1e9c935c2b9085e11fc5f` |
| 6 | Music | approved | `57ca966467597ad0ea8485b51701d8856b2584dd3b28bd194010ffeed149c43f` |
| 7 | Calculator | mapped | `46781124973832c98f08e9167f593127f910b9b9a13e95189acf77bc08b835af` |
| 8 | Settings | approved | `7ee4434d0acf34c676a3d3d908ee363b2553228debd5f7157b3693f7faee6a79` |
| 9 | Terminal | approved | `40473e715b42037d2619c87e37fa1757419b6a1cdf99cb9ce5236d6bbfd929a5` |
| 10 | System Monitor | mapped | `62c99dcec692d71eafb3801166e0ad36c08fa29bd54b5da163eeb7265a08265a` |
| 11 | App Hub | mapped | `80076d72f27f41ed0b3e3c947688a0583925317a4cf76049b0b403900f172e3f` |
| 12 | Screenshot | mapped | `5b7856be53f94a27d7bd15a832fe2e67d7f9ac6cb657dd580f2bd6ea52befa58` |

The four mapped icons are MODIFIED third-party adaptations from elementary/icons at `809bc78199dfc7a7d73c1d6611d2294276592bf7` (GPL-3.0-or-later), **not approved CDX masters and not visually accepted**; the approved manifest is untouched.

## 6. 32-role icon checks at all supported sizes

Method: exact-head `icon_role_registry.shared_registry` (approved manifest + caller-declared freedesktop catalog) on the guest worktree, each role evaluated at 1920x1080, 1200x750 and 760x500 for four checks: **theme_lookup** (`resolve_role` for both Cupertino and Redmond), **icon_rendering** (approved PNG structural/CRC decode; mapped SVG via exact-head `tools.check_icon_set.verify_icon`), **scaling** (rasterize to 128/80/51 px derived from the supported widths, exact-size non-blank PNG), **missing_icon** (structured `ROLE_ASSET_MISSING` WARN + generic fallback only for the 20 uncovered roles). Machine record: `icon_32role_checks.json`. Aggregates: 8 approved all-PASS; 4 mapped all-PASS; 20 missing PASS on lookup + missing-icon and NOT_RUN on rendering/scaling (no asset at head). **0 FAIL, 0 BLOCKED.** Exact-head registry unit module ran OK (`Ran 16 tests … OK`).

| Role | Class | theme_lookup | icon_rendering | scaling | missing_icon | Overall |
|---|---|---|---|---|---|---|
| Files | approved | PASS | PASS | PASS | PASS | PASS |
| Browser | approved | PASS | PASS | PASS | PASS | PASS |
| Mail | approved | PASS | PASS | PASS | PASS | PASS |
| Calendar | approved | PASS | PASS | PASS | PASS | PASS |
| Contacts | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Notes | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Photos | approved | PASS | PASS | PASS | PASS | PASS |
| Music | approved | PASS | PASS | PASS | PASS | PASS |
| Videos | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Camera | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Paint | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Documents | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Spreadsheets | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Presentations | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| PDF Viewer | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Calculator | mapped | PASS | PASS | PASS | PASS | PASS |
| Settings | approved | PASS | PASS | PASS | PASS | PASS |
| Terminal | approved | PASS | PASS | PASS | PASS | PASS |
| System Monitor | mapped | PASS | PASS | PASS | PASS | PASS |
| App Hub | mapped | PASS | PASS | PASS | PASS | PASS |
| App Launcher | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Clock | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Weather | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Maps | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Screenshot | mapped | PASS | PASS | PASS | PASS | PASS |
| Archive Manager | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Downloads | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Trash | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Home | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Network | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| External Drive | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |
| Documents Folder | missing | PASS | NOT_RUN | NOT_RUN | PASS | PASS_WITH_NOT_RUN |

## 7. Claim gate and PR comment

- `tools/qa/pr_claim_check.py 1444` before and after the comment: `status=CLAIMS_REPORTED claims=1 match=1 contradicted=0 unverifiable=0` (read-only).
- ONE ordinary comment posted with `gh pr comment` (no `gh pr review --approve`): `https://github.com/DevTunaSoft/Canopy/pull/1444#issuecomment-7862317925` (comment id `7862317925`).
- `gh api repos/DevTunaSoft/Canopy/pulls/1444/reviews` → `length=0` before and after; no approval of any kind was cast.

## 8. Blockers / gaps / NOT_RUN

1. **Owner final visual acceptance: NOT_RUN / AWAITING_OWNER.** Capture hashes, green CI and checker PASS do not grant visual approval. #1380 remains open and owner-gated.
2. **Native interactive-desktop captures: NOT_RUN.** All six captures are compiled offscreen/Xvfb (CI-SCOPED); the guest physical display is 1024x768. The Redmond artifact is a standalone Modern spike surface, not an installed Redmond desktop. No native claim is made.
3. **Fractional DPI, multi-monitor, pin matrix 0/4/8/12/16/24/32/64, overflow, crops and visual contact-sheet acceptance: NOT_RUN** (out of scope for this icons-only task).
4. **20 missing roles remain uncovered at this head** — correctly reported as structured WARN + generic fallback, not substituted with invented art. Rendering/scaling NOT_RUN for them because no asset exists.
5. **Base drift:** brief said `1d9a2353`, live base is `62ec4b56…`; recorded, not resolved by any edit.
6. No release, public package, `main` merge, security gate, layout/behaviour/wallpaper/settings/workflow/pin change or PR edit was performed.

## 9. Final state

PR #1444 still OPEN at the exact head, no approval, no merge. Build lock absent (released under first-field guard). Guest source worktree remains detached at `5a4e029b54d6e22c7de3d030c49fdfbc99900e24` with no edits; no source, asset, workflow or pin was changed. This report is final.

## 10. Artifact inventory (host)

Root `C:/Users/X1/scratch/CDX-ICON-VERIFY-FINAL-1218/`:

- `CDX-ICON-VERIFY-FINAL-1218_report.md` — this report.
- `pr_comment.md` — exact body posted as the single ordinary comment.
- `icon_32role_checks.json` — machine-readable 32-role results and asset hashes.
- `contact/cdx_icon_contact_sheet_1218.png` (SHA `70c10d4e…302a0`), `contact/legend.txt`, `contact/tile_sources.json`, `contact/tiles/`.
- `captures/classic/{1920x1080,1200x750,760x500}.png`, `captures/modern/{1920x1080,1200x750,760x500}.png`.
- `logs/` — `build-meta.txt`, `classic-configure2.log`, `classic-build2.log`, `modern-configure.log`, `modern-build.log`, `capture-meta.txt`, `iconcheck.out`, `registry_unittest.log`, `contact.log`, per-size capture logs.
- Scripts: `build_both.sh`, `build_classic.sh`, `capture_both.sh`, `contact_sheet.sh`, `icon_32role_check.py`, `qtsvg_raster.cpp`.

Guest counterparts under `/home/canopy/cdx-icon-verify-1218-evidence/`; binaries at `/home/canopy/cdx-icon-verify-1218-build-classic/canopy-classic-spike` and `/home/canopy/cdx-icon-verify-1218-build-modern/canopy-modern-spike`; source worktree `/home/canopy/cdx-icon-verify-1218-src`.
