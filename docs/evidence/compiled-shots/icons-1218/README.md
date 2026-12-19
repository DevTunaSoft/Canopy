# Compiled icon evidence — 2026-12-18

Source PR: DevTunaSoft/Canopy#1444, exact head `5a4e029b54d6e22c7de3d030c49fdfbc99900e24`. Base at PR creation: `1d9a23532e367c2f6844a70ce7afdc2874fee959`. Live integration advanced to `62ec4b56ad7c884b28deda85d56c089b862606c1` via unrelated PR #1441; this evidence branch is not merged and does not change that head.

Build: Release, `-j1`, Ubuntu guest. Captures are compiled offscreen/Xvfb (`CI-SCOPED`), **not native desktop** and **not owner visual acceptance**. Redmond is the documented standalone spike surface.

Binaries: Cupertino `canopy-classic-spike` SHA-256 `4742f285b24a838c855c68a73a5a9aec15d647faf662549565853ffbc84be24d`; Redmond `canopy-modern-spike` SHA-256 `ea39c73b761ffcfe16200051b7615376e0446a8a5c6ab44399434e054901c1dd`.

| Shell | 1920x1080 | 1200x750 | 760x500 |
|---|---|---|---|
| Cupertino | `a00c042ba21f3c9c4173918b59aaeec1595a43c85e3d3d7a95f71ca2b25176f7` | `94edc73368b396c14af34c8f168b4de4c1010484879a09ff7f5aa2b44be74c55` | `a5132ae0e947fc7194ae5738b3a7fc7c19886e9c28ba26e02d7c780e95e6cb0d` |
| Redmond | `88a51ced7772d0d9a09ba74829fddc3e27a4ba5b91027051a86d7353e4e8ed93` | `5989c8d3a7241e9581d89340a5050c46e0fe879719e61db0e727139f9edb1c2f` | `d6931593074a47a859c61be4aaa81ed5358884b676b0abbed6537545a024f89c` |

Contact sheet `contact/cdx_icon_contact_sheet_1218.png` SHA-256 `70c10d4e0914c623eeac5258df190e9b2732a3f7e81c66ad6a548bcebdb302a0` (648x516, 12 tiles: 4 mapped rasterized from the marked adaptations, 8 approved masters byte-identical to manifest).

Role checks at all three sizes: 8 approved PASS, 4 mapped PASS, 20 missing `PASS_WITH_NOT_RUN` (lookup/missing-icon PASS, rendering/scaling NOT_RUN), 0 FAIL, 0 BLOCKED. Owner final visual acceptance: NOT_RUN / AWAITING_OWNER. Fractional DPI, multi-monitor, pin matrix, overflow/crops: NOT_RUN. Full table in `icon_32role_checks.json` and `REPORT.md`.
