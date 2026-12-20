# Combined 32-role icon verification — head `98ea67536910967fc25b85a55a806d6a58e8b68a`

Read-only verification at exact PR #1450 head. PR remains OPEN, unmerged, reviews=0; no visual acceptance claimed.

- 32/32 roles resolve for both Cupertino and Redmond: 64/64 slots `APPROVED` with existing assets; registry paths match manifest paths 32/32.
- `tools/check_icon_set.verify_icon`: PASS 32/32 (30 genuine mappings plus 2 `FALLBACK_NOT_APP_SPECIFIC`: Weather ← `weather-few-clouds-symbolic.svg`, Maps ← `mark-location-symbolic.svg`).
- Byte-preserved originals: 32/32 identical to upstream pin `809bc78199dfc7a7d73c1d6611d2294276592bf7`; adaptation SHA-256 matches manifest 32/32; `COPYING` SHA matches; pin audit `50/50 match, 0 stale, 0 source-missing`, rc=0.

| Artifact | SHA-256 |
|---|---|
| `contact_sheet_32.png` (1580×2550, labeled 4×8 grid, #01/32–#32/32) | `b46fa7a96f2b8c5809b7a3a4045aa8e54d9b2662d20129d6dac0f03443f27e30` |
| `contact_sheet_32.svg` | `eeb64e4587d4d483e19944d3f975e171fa475c31946a4f115a5500a9e27716d5` |
| `REPORT.md` | `dfd00d9ffeded4086b3eefd3368873432ef397a7e6f1fb07f7d8a03840518acd` |
| `verify_result.json` | `4b75528813f0a40c2c58d86f9d668514345f1299f6e272e39f1302afdcd13cb2` |
| `role_table.tsv` | `8e99bd6e776f017edd9e18c5f6f3e717c01dedf30545f2d236e3c05e609ab951` |

Visual inspection of the sheet confirms all 32 numbered tiles and orange `FALLBACK_NOT_APP_SPECIFIC` marks on Weather (#23) and Maps (#24). This is evidence of labeling and mapping, not visual acceptance.

Documentation consistency: two stale README statements were corrected on local branch `docs/icons-readme-sync-1220` commit `94ef04b8f86431bb188758f59e1f7588311326b6` (pin audit still rc=0) and will be integrated after the running full suite finishes. `NOTICE` has no elementary GPL adaptation row and says third-party licence texts are not bundled while `COPYING` is bundled; that remains an owner/packaging-review gap, not an icon gate failure.
