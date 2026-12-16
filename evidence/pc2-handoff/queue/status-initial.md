## CDX / Canopy Classic — dedicated build, QA and beta status (PC 2)

**Integration SHA (verified):** `6cd4f264cd82fce4232f619fb40d2d73a3d504da`
`git ls-remote` and local `rev-parse` both confirm this is the current tip of `integration/canopy-plasma6-20261127`. Every campaign below is pinned to it.

### Infrastructure readiness — IN PROGRESS
- Host: Windows 11 Pro (10.0.22631), 16 GiB RAM, 8 logical CPUs, ~106 GiB free on C:.
- Elevation: verified silent admin elevation (`Start-Process -Verb RunAs`, High integrity token; UAC `ConsentPromptBehaviorAdmin=0`). No owner interaction needed for local admin work.
- No pre-existing Linux distro or VM. VirtualBox 7.2.22 install is running; official Kubuntu 26.04.1 desktop ISO (4.72 GiB) is downloading.
- Official ISO SHA-256 recorded: `831e4d4bb85098339ba43d3502cd6619b27e76daf37246a084cd68a6413090b8` (verification pending download completion).
- Dedicated SSH ed25519 key generated locally; private key stays on this host.

### Active assignments
- Worker 1: VM provisioning plan (VBoxManage unattended Kubuntu install, SSH, snapshot).
- Worker 2: build campaign script for the pinned SHA (CMake `--parallel 2`, evidence manifest, gates).
- Worker 3: QA/evidence checklist and status-report template.
- Local checkout: `C:/Users/X2/CDX-src`; ops/evidence: `C:/Users/X2/CDX-ops`.

### Build status
`NOT RUN` — no native Linux build at this SHA yet. No binary SHA-256 to report.

### Test results / failures
- `python -m py_compile tools/build/beta_package_recipe.py`: PASS (host).
- `python tools/protected_asset_guard.py verify --root .`: PASS (12 checked, 0 problems) **after** setting `core.autocrlf=false` in this Windows checkout. The initial FAIL on `DockTile.qml`/`Theme.qml` was a CRLF checkout artifact: git blob bytes match the guard's pinned digests exactly. No source change made.
- Full foundation gate, Rust tests, Qt tests: `NOT RUN`.

### Resource measurements
`NOT MEASURED` — no guest session, no baseline, no samples. No numbers claimed.

### Outstanding defects
None confirmed at this SHA. No synthetic/offscreen result is being counted as acceptance.

### Package readiness
`NOT READY`. Packaging recipe is a host-side dry run only and is explicitly not installable per `docs/BETA_READINESS_20261214.md`.

### Genuine blockers
None at present. Download/install are in progress, not blockers. No UAC, credential, hardware or physical-interaction blocker has been hit.

### Evidence links
Evidence is staged locally under `C:/Users/X2/CDX-ops/evidence/` and `logs/`. Non-sensitive summaries and exact-digest records will be published here as campaigns complete. Nothing in this issue is a release, visual approval, merge or `main` promotion.
