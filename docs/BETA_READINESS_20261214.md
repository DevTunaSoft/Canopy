# Beta packaging readiness — 2026-12-14

**Scope: installable-beta preparation only.** This document records what can be
proved on the host without a Linux build, a guest lease, an SSH key or owner
acceptance. It is **not** a release note, not a visual acceptance, not a
`main` promotion and not a merge authorization. No package is published and no
release artifact is claimed here.

## Exact pins and scope

| Item | Identity |
|---|---|
| Integration trunk (never `main`) | `integration/canopy-plasma6-20261127` |
| Trunk tip rebased onto | `4a5720677bb80e71366f092b44889d280263ea37` |
| Trunk tree at that tip | `a6464a0edbb3689fac760ebd3d8ffbb191c18a83` |
| Work branch | `work/beta-packaging-readiness-20261214` |
| Touched paths | `tools/build/**`, `docs/BETA_READINESS_20261214.md` only |
| Recipe | `tools/build/beta_package_recipe.py`, schema 1 |
| Serializer | `C:/Users/X1/canopy-work/onlyone.sh --wait 2400`, `--jobs 1` |

The controlling directive remains Rev3. Green CI is never merge authorization,
and no owner gate is cleared by this change. This branch is left open for the
parent to land; no merge is performed here.

## What is actually executed

The recipe is host-side and deterministic. Under the shared `onlyone.sh` slot,
with a clean worktree pinned to the branch head and `--jobs 1`:

1. `python -m py_compile tools/build/beta_package_recipe.py` — syntax gate.
2. `python tools/build/beta_package_recipe.py recipe --jobs 1` — prints the
   gated command shape; runs no build.
3. `beta_package_recipe.py plan` into a fresh scratch staging directory and a
   fresh scratch `.gz` path — stages pinned git blobs, writes `MANIFEST.json`,
   `CHECKSUMS.sha256`, `TARBALL_SHA256.txt` and the deterministic tarball.
4. `beta_package_recipe.py verify` against the same pin — re-derives every
   byte from git blobs and re-opens the tarball member by member.

This is a **dry run of the packaging recipe**, not a product build. `COMPILE_NOT_RUN`
is recorded in the manifest, `installable` and `release_ready` are `false`, and
`payload.path` is `null`. Exact digests from the executed run are carried in
the PR body and final report rather than hard-coded into this staged document
(the document is itself one of the staged inputs).

## Blockers

| Area | Status | Evidence / reason |
|---|---|---|
| Runtime | `GUEST_ACCEPTANCE_NOT_RUN` | No real installed-application launch, window activation or focus check at the current pin. Historical native baseline evidence (`ec910d7a…`) is scoped to that older tree and is not evidence for this one. |
| Memory | `NOT_MEASURED_AT_PIN` | No RSS / private / peak-WSET sample and no control run for the beta candidate. No five-minute idle figure exists; the five-minute idle measurement in `DEVELOPMENT_STATUS.md` is `NOT RUN`. |
| Stability | `NO_SOAK_AT_PIN` | No long-run session, no crash-contract exercise and no process-leak count at this pin. No stability claim is made from the host packaging dry run. |
| Native desktop | `NO_LINUX_BINARY`, `KF6_INVENTORY_UNRESOLVED` | No Linux-built binary with terminal-success compile evidence at this pin. `docs/CI_DEPENDENCY_MANIFEST.md` records that no CI job installs or compiles KF6/Plasma 6 and that no authoritative package/version/license inventory exists. |
| Guest access | `NO_SSH_KEY`, `NO_VM_LEASE` | No SSH key and no VM lease are available to this workstream. The existing VM was not started, stopped, saved, reverted or snapshotted. |
| Visual | `OWNER_VISUAL_ACCEPTANCE_NOT_RUN` | Owner visual approval is an owner-only gate and has not been granted. No screenshot or visual pin is claimed. |
| Release | `RELEASE_NOT_PUBLISHED` | No tag, release, installer publication or `main` promotion. No draft release is created. |

Build-toolchain versions in `docs/CLASSIC_BUILD_EVIDENCE.md` and
`docs/CI_DEPENDENCY_MANIFEST.md` are historical observations, not a proven
toolchain for this pin; the Ubuntu 24.04 runner's Qt 6.4.2 / CMake 3.28.3 / g++ 13.3.0
does not match the historical local toolchain. Nothing here selects or invents
a version.

## What would unblock an installable beta

All of the following are owner-authorized follow-ups and were **not** performed
by this change:

1. Compile the pinned source on Linux with terminal-success evidence and record
   the resulting binary SHA-256 and compile-evidence SHA-256 in the manifest.
2. Supply an owner-authorized SSH key and guest lease, then run guest install /
   launch / focus checks and an idle soak with sampled memory counters and a
   control process.
3. Resolve the KF6/Plasma 6 package, version and license inventory from an
   authoritative distribution source.
4. Obtain owner visual acceptance. Only after those gates is release packaging
   or promotion even a candidate decision.

## Explicit non-claims

No compile, no download, no install, no VM, no SSH, no guest acceptance, no
visual acceptance, no release, no tag, no merge and no `main` change. No
resource-optimization trade is made: this change adds a host-side packaging
helper and documentation only, with no runtime service, allocation, wakeup or
rendering path.
