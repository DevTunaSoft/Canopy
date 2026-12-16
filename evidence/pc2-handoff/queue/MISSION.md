# CDX / Canopy Classic — dedicated build, QA and beta mission

- Repository: https://github.com/DevTunaSoft/Canopy
- Integration branch: `integration/canopy-plasma6-20261127`
- Pinned integration SHA (verified 2026-12-15): `6cd4f264cd82fce4232f619fb40d2d73a3d504da`
- Local checkout: `C:\Users\X2\CDX-src` (independent of TunerOS checkout)
- Ops root: `C:\Users\X2\CDX-ops` (evidence/, logs/, backups/, queue/)
- Host: Windows 11 Pro, 16 GiB RAM, 8 logical CPUs, ~106 GiB free on C:
- Elevation: user X2 is a local administrator; `ConsentPromptBehaviorAdmin=0` permits silent `Start-Process -Verb RunAs` elevation (verified High integrity probe).

## Ground rules carried from the directive
- One exact SHA per build and acceptance campaign; record it for every campaign.
- Heavy builds/VM work serialized with a host-local lock; max 3 workers.
- No fabricated/synthetic/offscreen evidence; no weakening gates; no skipped test reported as passing.
- No merges to main, no release publication, no visual approval — owner-gated.
- TunerOS processes/workdirs/locks are out of scope and untouched.
