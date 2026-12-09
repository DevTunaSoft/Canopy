# Approved-master icon successor to PR #778 (2026-11-29, draft preview only)

This directory is a **provenance correction** of the unmerged draft PR #778
(`effe9e822e27c14581a9fe34494a3ff6aeea35e3`). Agent191 proved that #778's eight
"corrected" PNGs were byte-identical to the unapproved #632 pack
(`owner_icons_20261126/`), with zero digest overlap against the eight verified
approved masters. The owner forbids treating #632 as approved.

## What this set is

* The only source art is `prototype/classic/assets/approved/manifest.json`
  (git blob `b120dc891a614ddbc5ef863514424112c02efee6`, SHA-256
  `5aa040ddbfeddbd38dcbd1808710676982efbc4146987c42e93eaa57ad0d4737`), whose
  eight master SHA-256 pins were independently re-verified against git blob
  bytes at base tip `f1186683a0bc35d12870fcf87555841ec031e96b`.
* All eight outputs are **exact byte copies** of those masters. Every transform
  is `{"kind":"copy","dx":0,"dy":0,"alpha_cleanup":false}`; there is no
  re-encode, translation, alpha cleanup, redraw, recolor or regenerate.
* `Calendar`, `Photos` and `Music` are explicitly marked
  `preserved_unchanged` and remain byte-identical to their approved masters.
* No wallpaper, dock geometry, QML, C++, CMake, CI, packaging, runtime wiring
  or global configuration is changed. This is a standalone preview artifact;
  the embedded master path is unchanged.

## Provenance gate

`generate_approved_successor.py` runs a fail-closed gate in both `generate` and
`verify` modes:

1. the approved manifest file-byte SHA-256 must equal the pinned digest;
2. each of the eight approved-master paths and SHA-256 pins must match the
   manifest, and the master bytes must hash to that pin;
3. every derivative must equal its source byte-for-byte (`dx=dy=0`, no alpha
   cleanup);
4. **any** claim digest equal to any of the eight unapproved #632 pack digests
   is a hard failure, and the two approved/#632 digest sets must be disjoint;
5. Calendar/Photos/Music preserved markers and the copy transform vocabulary
   are checked; extra files or visual-scope paths in this directory fail closed.

The gate's negative control is executed by
`tests/test_owner_icons_approved_successor.py`, which mutates a manifest digest
to a #632 value and requires rejection.

## Reproduction (stdlib only; deterministic)

```sh
python prototype/classic/assets/owner_icons_approved_successor_20261129/generate_approved_successor.py generate
python prototype/classic/assets/owner_icons_approved_successor_20261129/generate_approved_successor.py verify
python tools/audit_approved_icon_optics.py \
  --approved-art-dir prototype/classic/assets/owner_icons_approved_successor_20261129 \
  --manifest prototype/classic/assets/owner_icons_approved_successor_20261129/manifest.json
python -m unittest -v tests.test_owner_icons_approved_successor
```

The optics auditor is a heuristic review, not visual approval. Status remains
`AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE`; this is a draft preview artifact, not
owner visual approval, a merge authorization, or a runtime identity change.
