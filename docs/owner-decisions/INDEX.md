# Owner decision packages — index

Published here so every owner decision package is reachable from one GitHub folder.
Base: `integration/canopy-plasma6-20261127` at `a6239d2dfe54af15d5f3c78e2f7bca5dd682c68a`.
These are verbatim copies of scratch files, with SHA-256 sidecars; each package **records**
decisions for the owner and **makes none of them**. Publication grants no approval, merge,
visual sign-off, release or security-gate authorization.

| Package | Date | Pin / scope | Original scratch path | SHA-256 |
|---|---|---|---|---|
| [Final owner decision sheet — `4db8fbe`](final_owner_decisions_4db8fbe.md) | 2026-11-26 | Integration tip `4db8fbed96833b5899f6a58fba0fc37fa611c0e0`; four owner-only decisions, NO-GO / no main merge | `scratch/final_owner_decisions_4db8fbe.md` | sidecar: `final_owner_decisions_4db8fbe.md.sha256` |
| [Final owner decision packet — `90dd463`](final_owner_decision_packet_90dd463.md) | 2026-11-26 | Integration tip `90dd463dc96d70bae00cfe4b2391784a86fb0b12`; four owner-only decisions, NO-GO / no main merge | `scratch/final_owner_decision_packet_90dd463.md` | sidecar: `final_owner_decision_packet_90dd463.md.sha256` |
| [Owner decision package — 2026-12-13](owner_decision_package_20261213.md) | 2026-12-13 | Six pending decisions (#876, #1137, #871, #1252, #900 and one retarget); five patch apply-checks; trunk `e7c59dc5` → `a6239d2d` | `scratch/owner_decision_package_20261213.md` | sidecar: `owner_decision_package_20261213.md.sha256` |

Verify any package with `sha256sum -c <name>.md.sha256` from this folder. The sidecars were
verified `OK` against the published bytes before commit.

Related decision pages already on this branch:

- [One decision page for the eight owner-decision PRs](../OWNER_DECISIONS_EIGHT_PRS_20261210.md)
  (`#24 #100 #118 #133 #134 #208 #636 #797`, PR #1302).

Supporting evidence for the 2026-12-13 package (`final_evidence_index_20261213.md`,
`final_honest_reds_20261213.md`, `final_owner_scope_map_20261213.md`, `TE1`/`TF1` slice reports)
remains in the local `C:/Users/X1/Projects/Canopy/scratch/` directory and is not copied here.
