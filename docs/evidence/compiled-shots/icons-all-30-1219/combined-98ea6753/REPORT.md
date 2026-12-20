# CDX-ICON-COMBINED-VERIFY-1220 — evidence report

Task id: CDX-ICON-COMBINED-VERIFY-1220
Scope: read-only verification at combined head 98ea67536910967fc25b85a55a806d6a58e8b68a
PR #1450: OPEN, unmerged (mergedAt null), reviews [] (0), headRefOid = exact head
Upstream pin: 809bc78199dfc7a7d73c1d6611d2294276592bf7
Scratch worktree (separate, clean, detached): C:/Users/X1/canopy-work/cdx-icon-verify-1220
Parent worktree (NOT edited): C:/Users/X1/canopy-work/cdx-icon-impl-1218

## Results
- Manifest files: 32 (30 genuine adaptations + 2 FALLBACK_NOT_APP_SPECIFIC)
- Originals byte-identical to pin: 32/32 (SHA-256 matches source_sha256 == preserved_original_sha256)
- Adaptation SHA-256 matches manifest: 32/32
- tools/check_icon_set.verify_icon: PASS 32/32
- Role resolution: 64/64 slots (32 roles x Cupertino/Redmond) -> APPROVED with existing asset
- Fallback reasons: Weather/Maps reason contains FALLBACK_NOT_APP_SPECIFIC in both themes
- Registry destination paths == manifest destination paths: 32/32
- COPYING SHA-256 matches manifest copying_sha256: PASS
- Pin audit `python3 tools/qa/pin_audit.py check`: rc=0
- No merge, no approval, no PR edit, no visual claim, no draft PR.

## Artifacts (all in scratch)
- verify_all.py            verifier source
- verify_result.json       full per-file + per-slot results
- role_table.tsv           64 rows (32 roles x 2 themes), full SHA-256 + paths
- contact_sheet_32.svg     1580x2550, labeled tiles, embedded icons, full SHA-256 + paths
- contact_sheet_32.png     1580x2550 rendered PNG
- contact_sheet_crop.png   visual-inspection crop

SHA-256 of artifacts:
  (see `sha256sum` section written alongside; files are in this directory)

## Documentation consistency findings (not gating the icon gate itself)
1. prototype/classic/assets/upstream/elementary-icons/MODIFIED-2026-12-18/README.md:3
   says Weather and Maps "are FLAGGED (no genuine upstream source) and remain missing WARN".
   At this head the manifest and MODIFIED-2026-12-20/README.md:7 and the registry resolve
   both as FALLBACK_NOT_APP_SPECIFIC (no longer missing). Stale statement.
2. prototype/classic/assets/upstream/elementary-icons/809bc781/README.md:3
   says "Four original SVGs under `apps/128/`, unmodified"; the pin actually contains 32
   original SVGs in total, 8 under apps/128/. Stale/inaccurate statement.
3. NOTICE has no row for the elementary/icons third-party adaptations (GPL-3.0-or-later,
   commit 809bc781, bundled COPYING), and NOTICE:81 says "Third-party license texts are
   NOT bundled" while 809bc781/COPYING is bundled. NOTICE scope is dev-artifact dependency
   evidence; report as consistency gap, not a verify_icon failure.
