# CI dependency manifest (agent196, 2026-11-29)

## Scope and decision

Base: `f1186683a0bc35d12870fcf87555841ec031e96b` (`integration/canopy-plasma6-20261127` at historical audit time), `SUPERSEDED_POINT_IN_TIME` (retracted=false, erased=false). PR #790's exact base was `17b8c16d6e8abeb3ed7a32896d5668135d18b5ee` from head `2a50cad21130f22e4bc69107be32bc49e3f25921`; it merged at `e5cfe366bbcaffb48b88f9c1c2d3ae4c7ac9cc79` (2026-11-29T13:43:49Z), the verified integration tip at this audit. Only CI/tooling metadata is in scope: the five workflow files and this manifest. No application source, visual asset, VM, release or branch-protection state was changed.

- **PINNED — immutable action SHAs**: every `actions/checkout`, `actions/setup-python` and `actions/upload-artifact` reference is now a 40-character commit SHA resolved from the upstream major tag at capture time, with the tag kept as a trailing comment.
- **NOT PINNED — exact apt versions are documented, not applied**: the Ubuntu 24.04 candidates observed on a live GitHub-hosted runner are recorded below. Applying `pkg=<version>` would freeze the workflow to a mutable Ubuntu mirror snapshot and would fail once the candidate is superseded; the historical Qt/CMake/g++ pins from local evidence are not available as apt candidates at all.
- **UNRESOLVED — KF6/Plasma 6 package/version/license list**: no such inventory exists in the repository, no CI job installs or compiles against KF6/Plasma 6, and the available Plasma/KWin versions in guest evidence are runtime observations, not a package manifest. No speculative version or license list is asserted here.

## Pinned GitHub Actions

| Workflow action | Immutable SHA | Tag equivalence at capture | Upstream evidence |
|---|---|---|---|
| `actions/checkout` | `11d5960a326750d5838078e36cf38b85af677262` | `v4` → commit (lightweight tag), 2026-07-16 | `repos/actions/checkout/git/ref/tags/v4` |
| `actions/setup-python` | `a26af69be951a213d495a4c3e4e4022e16d87065` | `v5` → commit (lightweight tag), 2025-04-24 | `repos/actions/setup-python/git/ref/tags/v5` |
| `actions/upload-artifact` | `ea165f8d65b6e75b540449e92b4886f43607fa02` | `v4` → commit (lightweight tag), 2025-03-19 | `repos/actions/upload-artifact/git/ref/tags/v4` |

Resolution method: `gh api repos/<owner>/<repo>/git/ref/tags/<tag>` (all three tags point directly at commits; no annotated-tag peel was needed), followed by `gh api repos/<owner>/<repo>/commits/<sha>` to confirm the commit exists. Raw capture: `C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_ci_pin_fix_20261129/action_tag_shas_196.json` (SHA-256 `bb9d91801a003c80cc5275f95044fe55f66351ec707db23cd2f08dd49b124a99`). These are the commit objects the mutable tags resolved to at capture time; pinning preserves that exact behavior and prevents future tag movement from changing CI inputs.

## Ubuntu 24.04 apt candidates observed on a live runner (documentation only)

Source: GitHub Actions run `46251307107` (`https://github.com/DevTunaSoft/Canopy/actions/runs/46251307107`), head `d0c48db925378d9903b648fddf8709399ab8bd74`, `runs-on: ubuntu-24.04`, temporary read-only probe workflow (removed before review). Raw log: `C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_ci_pin_fix_20261129/probe_run_46251307107.log` (SHA-256 `98bf3a0237bab11b7495c16141a1353435a0e134a2f06779362cd30ed9351543`). `apt-get update` used the standard runner mirrors; the observed candidate is the version `apt-get install -y --no-install-recommends` would select at that time.

| Package | Observed apt candidate | Origin in probe |
|---|---|---|
| `build-essential` | `12.10ubuntu1` | noble/main |
| `cmake` | `3.28.3-1build7` | noble/main (image also has preinstalled `cmake version 3.31.6`, not an apt install) |
| `ninja-build` | `1.11.1-2` | noble/universe (image also has preinstalled Ninja `1.13.2`) |
| `xvfb` | `2:21.1.12-1ubuntu1.9` | noble-updates/universe (older `1.5` in noble-security and `1.10.2` in noble/base also listed) |
| `qt6-base-dev` | `6.4.2+dfsg-21.1build5` | noble/universe |
| `qt6-declarative-dev` | `6.4.2+dfsg-4build3` | noble/universe |
| `qt6-declarative-dev-tools` | `6.4.2+dfsg-4build3` | noble/universe |
| `libqt6svg6` | `6.4.2-4ubuntu3` | noble/universe |
| `libglib2.0-dev` | `2.80.0-6ubuntu3.10` | noble-updates/main (older `.9` and `2.80.0-6ubuntu1` also listed) |
| `qml6-module-qtquick` | `6.4.2+dfsg-4build3` | noble/universe |
| `qml6-module-qtquick-controls` | `6.4.2+dfsg-4build3` | noble/universe |
| `qml6-module-qtquick-layouts` | `6.4.2+dfsg-4build3` | noble/universe |
| `qml6-module-qtquick-window` | `6.4.2+dfsg-4build3` | noble/universe |
| `qml6-module-qtquick-templates` | `6.4.2+dfsg-4build3` | noble/universe |
| `qml6-module-qtqml` | `6.4.2+dfsg-4build3` | noble/universe |
| `qml6-module-qtqml-workerscript` | `6.4.2+dfsg-4build3` | noble/universe |
| `desktop-file-utils` | `0.27-2build1` | noble/main |

Also observed on the runner: `g++ (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0` and `Python 3.12.3`. `actions/setup-python` is pinned by SHA but its input `python-version: '3.12'` is intentionally left as the existing minor-version selector; no exact patch pin was proven necessary for the stdlib-only checks.

Why these are not applied as `pkg=version` pins:

1. The historical pinned toolchain is not installable from the CI apt sources. Qt `6.12.0`/`6.10.2`, CMake `4.5.1`/`4.2.3`, g++ `16.2.0`/`15.2.0` and `msys2-runtime 3.6.10-5` come from local MSYS2 UCRT64 and Ubuntu 26.04 guest evidence; the Ubuntu 24.04 runner offers Qt `6.4.2`, CMake `3.28.3` and g++ `13.3.0`. Installing the historical versions here would change the build target and is not proven by any CI check.
2. Pinning a currently observed candidate would hard-code a moving Ubuntu mirror state. `xvfb` and `libglib2.0-dev` already show superseded versions in the same `apt-cache policy` output; once a candidate is removed from the index, `apt-get install pkg=<old>` fails before any test runs. An immutable apt pin would require a dated Ubuntu snapshot repository and its keyring, which is a larger CI change than this task authorizes and was not validated.

## Historical pins (scoped, not CI claims)

| Evidence pin | Recorded versions | Scope |
|---|---|---|
| `9cf39ebeaf0bc5f6a25279ec81d12b29cdeda3c2` | CMake `4.5.1`, Ninja `1.13.2`, Qt `6.12.0`, g++ `16.2.0`, `msys2-runtime 3.6.10-5`, prefix `C:/msys64/ucrt64` | `docs/CLASSIC_BUILD_EVIDENCE.md` Windows UCRT64 release build; historical `PASS_PIN_VERIFIED_NOT_LIVE` evidence, not the Ubuntu CI toolchain. |
| `3980d279bc8225fb310b28c18b8a50dbb6acfbe0` | CMake `4.2.3`, Ninja `1.13.2`, g++ `15.2.0`, `QT_QUICK=6.10.2`, `GIO_UNIX=2.88.0` | `docs/runtime_evidence_20261129/agent121_guest_evidence/evidence/toolchain.txt` Linux guest evidence; historical, not the Ubuntu CI toolchain. |

## Unresolved: KF6/Plasma 6 inventory

`README.md`, `docs/MASTER_OWNER_DIRECTIVE.md` and `docs/PLASMA6_PIVOT.md` declare the KF6/Plasma 6 stack, but the exact tip has no KF6 package list, version or license record. CI neither installs nor compiles KF6/Plasma 6; guest documents record runtime observations such as Plasma/KWin `6.6.4`/`6.6.7`, which are not package/version/license provenance. The first-party package template declares `GPL-2.0-or-later` for `org.kde.plasma.canopyclassic`, but that is a first-party metadata string, not a third-party license inventory and not accompanied by a license text in this change. Status: **BLOCKED — requires authoritative package/version/license evidence from the target distribution; no values invented here.**

## Verification and resource/evidence note

- Local, historical audit base `f1186683`: `git diff --check` and workflow
  text/action-reference checks were run before commit (scoped historical pin,
  `SUPERSEDED_POINT_IN_TIME`). At PR #790 head
  `2a50cad21130f22e4bc69107be32bc49e3f25921`, the three branch-protection
  **required** contexts — `foundation`, `qt-evidence`,
  `fake-gio-launch-fixture` — were terminal `success`. The additional
  `desktop-menu` check at that head is **pull_request-only**
  (`.github/workflows/classic-user-menu.yml` triggers `pull_request` and
  `workflow_dispatch`, not `push`) and is not a required context; it must not
  be counted as one. Structural YAML validation was run locally; exact-head
  check-run evidence was re-queried at this audit (see final report).
- `SYNTHETIC` / `NOT_RUN`: no application runtime, VM, the superseded desktop environment guest or visual test was run by this change; the apt probe was `CI_SCOPED` on an ephemeral `ubuntu-24.04` runner, not a release or acceptance result. Screen reader: `NOT_APPLICABLE` (no accessibility or announcement code is modified).
- Resource impact: this change edits CI metadata and documentation only; it removes no code, adds no runtime service, allocation, wakeup or rendering path, and does not trade stability, security, accessibility or approved visuals for a gain. No host PSS/CPU benchmark is claimed; real-runtime resource measurement is `NOT_RUN` and is not needed for a YAML/doc-only change.
