# Corrected owner icon derivatives (2026-11-29 preview set)

Scope: eight `prototype/classic/assets/owner_icons_corrected_20261129/` PNGs derived
from the SHA-locked masters in `owner_icons_20261126/`. No master, approved-art
file, QML, C++, wallpaper, dock geometry, test or shared config is changed.

Agent140's read-only provenance pass verified the ZIP SHA, manifest, docs and git
blobs, found no transparency defect and proved no optical defect from the
heuristic edge-energy report. Its default decision is therefore **NO-OP for all
five in-scope icons**; the optional Terminal `(0,+12)` A/B candidate is not
applied, not approved and not part of this set. Calendar, Photos and Music are
byte-identical copies of their masters, as required.

All eight transforms are `{"kind":"copy","dx":0,"dy":0,"alpha_cleanup":false}`.
The verifier-compatible additive manifest records the source SHA, transform and
derivative SHA for every icon; for a copy all three digests are equal. The
original verifier fields (`schema_version=1`, `kind`, `source_zip_sha256`,
`canvas`) are unchanged, so no runtime or CMake edit is needed. This directory is
a separate preview artifact and does not replace the embedded master path.

Regenerate and verify (stdlib only, deterministic, no network or clock input):

```sh
python prototype/classic/assets/owner_icons_corrected_20261129/generate_derivatives.py generate
python prototype/classic/assets/owner_icons_corrected_20261129/generate_derivatives.py verify
python tools/audit_approved_icon_optics.py \
  --approved-art-dir prototype/classic/assets/owner_icons_corrected_20261129 \
  --manifest prototype/classic/assets/owner_icons_corrected_20261129/manifest.json
```

`verify` rebuilds every byte in memory, compares against the committed files,
proves each derivative pixel equals the declared translation of its source
(zero unexpected pixels here), re-checks the alpha invariants and runs the
existing optics auditor. Status remains `AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE`;
this is a preview artifact, not owner visual approval, a merge authorization or
a runtime identity change.
