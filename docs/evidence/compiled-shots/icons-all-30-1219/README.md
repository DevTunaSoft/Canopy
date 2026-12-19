# All-30 elementary icon evidence — PR #1450, 2026-12-19

Exact head `984e8be69fbd55a714054f2c2605ccc0c7cf0413`; base `641c8f2ffc5abcffe88aab6cd3392803daee4c2e`. Source pin `https://github.com/elementary/icons` @ `809bc78199dfc7a7d73c1d6611d2294276592bf7`, GPL-3.0-or-later.

Build: Release, `-j1`, Ubuntu guest. Captures are compiled **offscreen/Xvfb (`CI-SCOPED`)**, not native desktop and not owner visual acceptance. PR #1450 is OPEN, unmerged, reviews=0.

| Shell | Resolution | Image SHA-256 | Content gate |
|---|---|---|---|
| Cupertino/classic | 1920×1080 | `4a1b98cb2f178dd34c8fa29305712236cf432f004bcf483b0377548ecadb81dc` | PASS (`check_screenshot` rc=0) |
| Cupertino/classic | 1200×750 | `1d6ee0dd6e26cc950f30e8d48481a0dfb8a9abda723bd55f9249708bd2a79160` | PASS |
| Cupertino/classic | 760×500 | `591cea6644d7727d47170c6ee0ce236a13c9381b3008d81bc6aae2e724a206cd` | PASS |
| Redmond/modern | 1920×1080 | `88a51ced7772d0d9a09ba74829fddc3e27a4ba5b91027051a86d7353e4e8ed93` | **FAIL** — synthetic descriptor draws no visible chrome (`check_screenshot` rc=1) |
| Redmond/modern | 1200×750 | `5989c8d3a7241e9581d89340a5050c46e0fe879719e61db0e727139f9edb1c2f` | **FAIL** — same |
| Redmond/modern | 760×500 | `d6931593074a47a859c61be4aaa81ed5358884b676b0abbed6537545a024f89c` | **FAIL** — same |

All six PNGs parse structurally at the exact requested dimensions. Classic non-background content: 70.246% / 67.194% / 51.018%. Modern images are honest FAILs for content, not visual acceptance.

Binaries: Cupertino `3fabcc0027…ea6d3dd`; Redmond `445cd58ef…af8903`; Qt SVG rasterizer `b076c4d49a4bf03c0cecbc3cd20368ea18ae1e86896097d22a7d5961c2ef6dd0`.

Contact sheet `contact/cdx_icon_contact_sheet_mapped30_1218.png` (6x5, 30 mapped tiles), SHA-256 `4e42329f1612570a591363276a9ffc389d1a35cf6965fe87a49c95f1c32d37d3`. Role checks at 128/80/51 px: 30 PASS, Weather and Maps `FLAGGED_NO_GENUINE_MATCH` (lookup PASS/fallback WARN, rendering/scaling NOT_RUN), 0 FAIL, 0 BLOCKED. Integrity: 30/30 originals byte-preserved, 30/30 adaptations match manifest and pass `verify_icon`, 8/8 old masters byte-identical/unreferenced.

Local full suite at this head is RED under shared-lock load (2 failures, 4 errors); CI foundation/fake-gio/pin-audit/qt-evidence all PASS. Owner visual acceptance NOT_RUN; GPLv3 combined-work/source-offer conclusion BLOCKED/AWAITING_OWNER.
