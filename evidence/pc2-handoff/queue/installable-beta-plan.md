# Concrete plan: compiled ELF at `6cd4f264` → REAL installable internal beta

**Status: PLAN ONLY.** Nothing here was installed, no VM was touched, no repo file was
changed, nothing was posted to GitHub. This document is written from the *actual*
contents of `C:/Users/X2/CDX-src` at HEAD `6cd4f264cd82fce4232f619fb40d2d73a3d504da`.

**Golden rule for this plan:** an "installable beta" is proved only by a real
Linux compile at the exact pin, a real KPackage containing that ELF, and a real
guest install / launch / uninstall / rollback on a clean Kubuntu 26.04 Plasma 6
X11 session. `docs/BETA_READINESS_20261214.md` and `beta_package_recipe.py`
explicitly record `COMPILE_NOT_RUN`, `installable=false`, `payload.path=null` —
they are **dry-run evidence only** and are not accepted by the mission criteria.

---

## 0. Verified facts (this host, this pin)

| Check | Result |
|---|---|
| `git -C C:/Users/X2/CDX-src rev-parse HEAD` | `6cd4f264cd82fce4232f619fb40d2d73a3d504da` ✅ |
| `git rev-parse <pin>^{tree}` | `4798a08778e7b1ef32b781ce77ff747614eb5bc3` |
| Commit subject | `Merge pull request #1371 from DevTunaSoft/fix/1137-parity-owner-apply-20261213` (2026-12-14) |
| Worktree state | **DIRTY** — `M prototype/classic/CMakeLists.txt`, `M scratch/lacos_app_isolation/evidence/evidence_synthetic.json`, `M .../evidence_synthetic.json.sha256` |
| Build inputs at pin | `prototype/classic/CMakeLists.txt`, `prototype/classic/assets/approved/manifest.json`, `prototype/classic/assets/brand/penguin-launcher.svg`, `LICENSE`, `NOTICE`, `SBOM.json`, `tools/native/templates/*` — all present in the pinned tree |
| Beta-recipe staged inputs at pin | all six `SOURCE_FILES` present |
| Serializer `C:/Users/X1/canopy-work/onlyone.sh` | **NOT PRESENT** on this host; no `onlyone.sh` found under `C:/Users/X2` |
| Compiled ELF on this host | **none found** (no `canopy-classic-spike` file located) — the parent must supply the ELF or fund a clean compile |
| Reference guest | `Canopy-Test-Plasma6`, Ubuntu/Kubuntu 26.04 LTS, Plasma 6.6.x, **X11** (`plasmax11`, `kwin_x11`, `DISPLAY=:0`), SSH `canopy@127.0.0.1:2223` — per `docs/NATIVE_*` and `docs/runtime_evidence_20261129/*` |

The dirty worktree and the missing wrapper are operational blockers for both
repo tools: `beta_package_recipe.py::_source_pin` refuses tracked/staged
changes (`git diff --quiet` + `git diff --cached --quiet`), and
`build_baseline.py::verify_checkout` refuses a dirty checkout. **Do not build in
`C:/Users/X2/CDX-src` as it stands.**

---

## 1. Which existing repo tool does what (and why neither is sufficient alone)

| Repo tool | What it really does | Why it cannot by itself deliver the mission beta |
|---|---|---|
| `tools/build/beta_package_recipe.py` (+ `BETA_PACKAGE_RECIPE.md`) | Stages **six pinned docs/tool blobs** into a `SOURCE_FILES` set, writes `MANIFEST.json` (`build.status=COMPILE_NOT_RUN`, `payload.path=null`, `installable=false`, `release_ready=false`), `CHECKSUMS.sha256`, `TARBALL_SHA256.txt`, deterministic USTAR/gzip tarball; `verify` re-derives bytes from git blobs. | No binary, no install/verify/uninstall scripts, no KPackage, no guest action. Schema is hard-coded to `COMPILE_NOT_RUN`; making it installable is a source change. Its own doc pins trunk `4a5720677bb80e71366f092b44889d280263ea37` / tree `a6464a0edbb3689fac760ebd3d8ffbb191c18a83`, **not our `6cd4f264` / `4798a087`** — so even the dry run stages a doc that describes a different tree. Wrapper path `C:/Users/X1/...` is absent. |
| `tools/native/build_baseline.py` (+ `baseline_common.py`, `templates/*`) | The **real packaging tool**: proves checkout, compiles Classic C++ with CMake/Ninja (or stages `--binary`), stages a **Plasma/Applet user-scope KPackage** (`metadata.json`, `main.qml`, compiled ELF at `contents/bin/canopy-classic-spike`, approved icons/wallpaper/brand mark, `install.sh`/`verify.sh`/`uninstall.sh`, four byte-exact FOSS docs, `SHA256SUMS`), writes a fully populated `MANIFEST.json` and a twice-built byte-identical tarball, and can `--verify` an existing package. | Defaults are stale: `DEFAULT_SOURCE_PIN.commit = 8eb66b2ed2b957116f243ed044b006905658a1c1`; `--source-sha` also defaults to that. `--binary` records `binary.origin=prebuilt` and writes `compile.log = "skipped: prebuilt binary ..."`, i.e. **no compile evidence**. Manifest schema v2 has **no `compile_evidence_sha256` field**. `PACKAGE_VERSION = 0.1.0-dev-baseline` labels it a dev baseline, not a beta. It does not install or launch anything. |
| `tools/native/smoke_test.py` + `tools/native/guest_smoke.sh` | Real guest driver: `git archive` the pinned source, overlay owned native tooling, SSH to the VM, emit `SOURCE_ID.json`, compile/install via `build_baseline.py`, copy back manifest+archive, require an active X11 Plasma session, run `install.sh`/`verify.sh`, launch the ELF and check a live X11 window + markers + `scrot` captures, then `uninstall.sh` and check the package is absent. | Requires an **owner-provided SSH key and VM lease** (`NO_SSH_KEY`, `NO_VM_LEASE` in readiness doc). Its `--source-sha` default is `SOURCE_COMMIT = ec910d7a7275296ecbc8b5e5c459d356205165d1` (**older**) — must be overridden explicitly. Requires `xdotool`, `wmctrl`, `scrot`, `kpackagetool6`, `plasma-apply-wallpaperimage` in guest. |
| `scratch/native_rollback/run_native_rollback_proof.py` (+ `guest_session_setup.py`) | Real rollback proof on the dedicated guest: 67 PASS steps, config hash pairs before/after refusals, stock byte/mode-exact fallback, personal-file preservation, two framebuffer captures. | Pinned to base `ec910d7a` and old binaries (`SHA256SUMS 32000906…`, binary `4089251c…`). **Cannot be reused unmodified** for our artifact; needs a re-pinned scratch copy. |
| `tools/native/templates/{install,verify,uninstall}.sh` | User-scope `kpackagetool6` install, `sha256sum -c SHA256SUMS`, hard-coded approved-wallpaper pin `8c6cab50…`, Plasma config snapshot/restore, no `sudo`. | Reusable **byte-for-byte only if** the approved assets at `6cd4f264` are identical to those pins; verify before reuse. They are emitted by `build_baseline.py`, so no need to edit the repo. |

**Stale-pin summary (explicit flag):** every default that could select a source
commit in this repo points at an older commit than the mission pin:
`build_baseline.py DEFAULT_SOURCE_PIN = 8eb66b2…`, `baseline_common.SOURCE_COMMIT
= ec910d7a…`, `smoke_test.py --source-sha` default `ec910d7a…`,
`docs/BETA_READINESS_20261214.md` pin `4a572067…` / tree `a6464a0e…`,
`docs/NATIVE_BUILD_BASELINE.md` and `docs/NATIVE_ROLLBACK.md` base `ec910d7a…`.
**Only explicit `--source-sha 6cd4f264… --tree-sha 4798a087…` packages our pin**,
and the emitted `MANIFEST.json`'s `source.pin` block will still read
`8eb66b2…` with `matches_default=false` unless new authoring corrects it.

---

## 2. Top 3 blockers to a genuinely installable package

1. **Compile evidence is not tied to the packaged ELF at this pin.** No ELF was
   found on this host; `--binary` gives `origin=prebuilt` and "compile skipped";
   the tool has no `compile_evidence_sha256`; all pin defaults are older commits.
   A real beta needs a terminal-success compile at `6cd4f264` with a captured
   log whose SHA is recorded next to the binary SHA.
2. **No owner-authorized guest lease / SSH key / clean X11 environment.**
   Without them, install, launch, uninstall and rollback are `NOT_RUN`; all
   guest evidence in the repo is historical at `ec910d7a` and is **not** evidence
   for `6cd4f264`.
3. **No authoritative dependency/license manifest and stale beta labels.**
   `docs/CI_DEPENDENCY_MANIFEST.md` marks KF6/Plasma 6 inventory
   `UNRESOLVED / BLOCKED`; the readiness doc describes a different tree; the
   package version is `0.1.0-dev-baseline`. Producing an honestly labelled
   "internal beta" requires new authoring plus owner sign-off.

Operational blockers (not top-3 but must be handled): dirty worktree, missing
`onlyone.sh` wrapper, no supplied ELF.

---

## 3. Exact executable path (every step labelled REAL or DRY RUN)

Paths use forward slashes. `$SCRATCH` = fresh scratch outside the repo, e.g.
`C:/Users/X2/AppData/Local/hermes/cache/scratch/cdx-beta-6cd4f`.
`$PIN=6cd4f264cd82fce4232f619fb40d2d73a3d504da`,
`$TREE=4798a08778e7b1ef32b781ce77ff747614eb5bc3`.

### Step 0 — clean source at the exact pin (precondition, repo untouched)
```sh
git clone --no-hardlinks C:/Users/X2/CDX-src "$SCRATCH/wt"
git -C "$SCRATCH/wt" checkout --detach $PIN
git -C "$SCRATCH/wt" rev-parse HEAD          # must print $PIN
git -C "$SCRATCH/wt" rev-parse 'HEAD^{tree}' # must print $TREE
git -C "$SCRATCH/wt" status --porcelain      # must be empty
```
Cloning reads committed objects only, so the dirty files in `CDX-src` are
excluded and the source repo is not modified.

### Step 1 — author SOURCE_ID.json for the pin (REAL byte proof)
```sh
python "$SCRATCH/wt/tools/native/build_baseline.py" \
  --source "$SCRATCH/wt" --source-sha $PIN --tree-sha $TREE \
  --emit-source-id "$SCRATCH/wt/SOURCE_ID.json"
```
Expect `SOURCE_ID_EMITTED`. This is the content identity the build tool
verifies before compiling/staging.

### Step 2 — compile and package (REAL) **or** stage a supplied ELF (partial)

**2a. Preferred — compile at the pin (REAL evidence):**
```sh
python "$SCRATCH/wt/tools/native/build_baseline.py" \
  --source "$SCRATCH/wt" --out "$SCRATCH/out" \
  --source-sha $PIN --tree-sha $TREE \
  --cmake cmake --ninja ninja
```
Expect rc 0, `configure.log`/`compile.log` with real command records,
`binary.origin=compiled`, `GATE|…|PASS` lines, `BUILD_PASS`, and
`$SCRATCH/out/dist/org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz`.
This is the only path that yields tool-generated compile evidence at our pin.

**2b. If the parent supplies a pre-compiled ELF already built at `$PIN`:**
```sh
python "$SCRATCH/wt/tools/native/build_baseline.py" \
  --source "$SCRATCH/wt" --out "$SCRATCH/out" \
  --source-sha $PIN --tree-sha $TREE \
  --binary "$SCRATCH/input/canopy-classic-spike"
```
Expect `binary.origin=prebuilt` and `compile.log = "skipped: prebuilt binary …"`.
**Honesty requirement:** this alone does *not* satisfy "terminal-success compile
evidence at this pin". The external compile console log and its SHA-256 must be
authored as a sidecar and proved to be from `$PIN` (see §4).

### Step 3 — host verify the packaged artifact (REAL byte proof, still host-side)
```sh
python "$SCRATCH/wt/tools/native/build_baseline.py" \
  --verify "$SCRATCH/out" \
  --expect-source-commit $PIN --expect-tree $TREE
```
Expect `CHECK|…|PASS` lines (manifest completeness, source commit, archive
digest/bytes, members, inner `SHA256SUMS`, binary, wallpaper, icons, mark) and
`VERIFY_PASS`. This proves bytes, **not** install or launch.

### Step 4 — guest install / verify / launch / uninstall (REAL, needs owner gates)
```sh
python "$SCRATCH/wt/tools/native/smoke_test.py" \
  --worktree "$SCRATCH/wt" --evidence "$SCRATCH/evidence" \
  --ssh-key <OWNER_PROVIDED_KEY> \
  --source-sha $PIN --tree-sha $TREE \
  --vm Canopy-Test-Plasma6 --ssh-host 127.0.0.1 --ssh-port 2223 \
  --ssh-user canopy --guest-root /home/canopy/native_build_baseline
```
The explicit `--source-sha` is mandatory (default is `ec910d7a…`). Expect
`SMOKE_PASS` with checks: `archive_sha256`, `real_plasma_user_session`,
`single_compositor_and_shell`, `no_second_compositor`, `package_layout`,
`package_sha256sums`, `binary_sha256`, `approved_wallpaper_sha256`, `install`,
`installed_package_verify`, `plasma_wallpaper_config`, `classic_window_live`,
`runtime_approved_art_and_wallpaper`, `real_desktop_classic_screenshot`,
`classic_process_terminated`, `plasma_session_screenshot`, `uninstall`,
`baseline_absent_after_uninstall`. `SMOKE_RESULT.json`, `HOST_COMMANDS.json`,
logs and PNG captures are copied back to `$SCRATCH/evidence` with UTC timestamps.

### Step 5 — rollback on a clean guest (REAL, needs re-pinned harness)
Author a scratch copy of the repo harness with the new artifact pins (§4), then:
```sh
python "$SCRATCH/rollback/guest_session_setup.py" enable   # real X11 Plasma session
python "$SCRATCH/rollback/run_native_rollback_proof.py"    # re-pinned copy
```
Expect a ledger of PASS steps, before/after config hash+mode pairs for N01–N04,
byte/mode-exact stock fallback (R07/R15), personal-file preservation, framebuffer
captures, and no orphaned package. The repo's existing harness at base `ec910d7a`
with binary `4089251c…` must **not** be cited as evidence for our artifact.

### Step 6 — dry-run companion (EXPLICITLY NOT installable evidence)
Only after substituting/omitting the absent wrapper honestly:
```sh
python "$SCRATCH/wt/tools/build/beta_package_recipe.py" recipe --jobs 1
python "$SCRATCH/wt/tools/build/beta_package_recipe.py" plan \
  --source "$SCRATCH/wt" --source-sha $PIN \
  --staging "$SCRATCH/beta-stage" --tarball "$SCRATCH/beta-stage.tgz" \
  --package-id cdx-beta-6cd4f --jobs 1
python "$SCRATCH/wt/tools/build/beta_package_recipe.py" verify \
  --source "$SCRATCH/wt" --source-sha $PIN \
  --staging "$SCRATCH/beta-stage" --tarball "$SCRATCH/beta-stage.tgz" --jobs 1
```
Expected output is literally `BUILD_STATUS COMPILE_NOT_RUN installable=false`
and `VERIFY_STATUS … release_ready=false`. This stages six text blobs, no ELF.
Record it in the final report under **DRY RUN / not mission evidence**. If run
without the documented `onlyone.sh` wrapper, record that deviation rather than
claiming the gated recipe was executed.

---

## 4. What must be authored new (and why)

1. **Compile-evidence sidecar + beta manifest extension.** Neither repo tool
   emits a manifest with `installable=true`, a real binary SHA, a
   `compile_evidence_sha256`, and a corrected `source.pin`. Author in scratch
   (outside the repo, so no repo modification) a small assembler that consumes
   `build_baseline.py`'s `MANIFEST.json`/`BUILD_RESULT.json` plus the compile
   console log, computes the compile-log SHA-256, pins `source.pin.commit =
   6cd4f264…` / `chosen_utc` for this beta, sets a beta version label (e.g.
   `0.1.0-beta-6cd4f`) and emits `BETA_MANIFEST.json` + a fresh `SHA256SUMS`.
   *Why:* the mission requires an actual installable beta, not a
   `COMPILE_NOT_RUN` staging doc.
2. **Authoritative dependency / license manifest.** Produce, from the Kubuntu
   26.04 guest (`dpkg-query`, `apt-cache show`, installed license files) and from
   the real build host, the exact package/version/license inventory for
   KF6/Plasma 6, Qt 6, CMake, Ninja, g++ and required QML modules. *Why:*
   `docs/CI_DEPENDENCY_MANIFEST.md` marks this `UNRESOLVED/BLOCKED` and forbids
   inventing versions; the four FOSS docs already byte-pinned by
   `build_baseline.py` cover first-party legal text, not third-party inventory.
3. **Beta install instructions.** New doc in `CDX-ops/queue` (not the repo),
   derived from `docs/NATIVE_BUILD_BASELINE.md` §"Install / verify / uninstall",
   with the beta archive name, its SHA-256, package id, and the exact
   `kpackagetool6`/`verify.sh`/`uninstall.sh` commands. *Why:* the shipped doc
   is scoped to `0.1.0-dev-baseline`.
4. **Re-pinned rollback harness copy in scratch.** Copy
   `scratch/native_rollback/*` into `$SCRATCH/rollback` and replace base/binaries/
   `SHA256SUMS` pins with `$PIN`, `$TREE`, and the new archive/binary SHAs;
   keep the guest clean-state normalisation (C03) and framebuffer captures.
   *Why:* the repo harness proves `ec910d7a`, not our pin.
5. **Serializer substitute (if strict gating is required).** Provide an
   equivalent single-slot wrapper outside the repo, since
   `C:/Users/X1/canopy-work/onlyone.sh` does not exist here; record its path and
   `--wait 2400` semantics. *Why:* the documented gating cannot be reproduced
   verbatim on this host.

No repo file is modified by this plan; items 1–5 live in scratch/CDX-ops and
would need a separate, owner-reviewed change to become permanent repo tooling.

---

## 5. Clean-environment verification protocol (guest)

The mission says "verified on a clean environment with launch and rollback".
Enforce all of the following in one recorded run:

- **Pre-install baseline:** freshly restored/scratch guest at stock Plasma;
  capture SHA-256 + mode of `~/.config/plasma-org.kde.plasma.desktop-appletsrc`
  and `plasmashellrc`; confirm `kpackagetool6 --type Plasma/Applet --list` does
  **not** contain `org.kde.plasma.canopyclassic`; hash the ten personal files
  listed in `docs/NATIVE_ROLLBACK.md` (S00 baseline).
- **Session gate:** active `canopy` `loginctl` session with `Type=x11`,
  `Class=user`, `Active=yes`; exactly one `kwin_x11`, ≥1 `plasmashell`, no second
  compositor (`kwin_wayland`, `gnome-shell`, `mutter`, …). If the VM boots to
  Wayland, force `plasmax11` before the test — the harness assumes `DISPLAY=:0`
  and derives `XAUTHORITY` from the `kwin_x11` process.
- **Install:** run the exact archive through `install.sh`; check
  `installed_metadata.json` identity, `sha256sum -c SHA256SUMS` (SHA256SUMS
  covers the compiled ELF), and the approved-wallpaper path in Plasma config.
- **Launch:** start `$ROOT/contents/bin/canopy-classic-spike --approved-art-dir
  … --landscape-wallpaper …`, require a live X11 window via `xdotool`/`wmctrl`
  and both runtime markers `CANOPY_APPROVED_ART_VERIFIED` /
  `CANOPY_LANDSCAPE_WALLPAPER_VERIFIED`, plus a real `scrot` capture >10 KB with
  dimensions recorded. This is the real launch evidence — the applet's QML
  launch path (Plasma5Support executable engine) is documented in the manifest
  but the smoke harness launches the ELF directly.
- **Uninstall:** `uninstall.sh`, then `baseline_absent_after_uninstall=PASS`;
  config must be byte-identical to the pre-install baseline (or, if the user
  changed it, preserved under `<state>/user-preserved/` with the change
  reported, not silently overwritten).
- **Rollback:** run the re-pinned harness; require the N01–N04 before/after hash
  pairs to be EQUAL, stock fallback byte/mode/size exact, personal files
  unchanged after both cycles, and no orphan binary without a manifest.
- **Report labels:** `PASS` only for this run at this pin; every artifact SHA,
  command record, UTC window and capture stored in `$SCRATCH/evidence` with its
  own `SHA256SUMS`. No inference from historical `ec910d7a` evidence.

---

## 6. Owner gates left untouched (explicit non-claims / do-not-do list)

- `OWNER_VISUAL_ACCEPTANCE_NOT_RUN` — no screenshot is visual approval.
- `RELEASE_NOT_PUBLISHED` — no tag, release, installer publication, `main`
  promotion, PR approval or merge; **do not post to GitHub**.
- Green CI is never merge authorization; the required contexts
  (`foundation`, `qt-evidence`, `fake-gio-launch-fixture`) remain owner gates.
- `NO_SSH_KEY` / `NO_VM_LEASE` — key and lease must be owner-provided; the
  existing VM must not be started/stopped/snapshotted without authorization.
- KF6/Plasma 6 package/version/license inventory and its sign-off remain an
  owner/research gate (per `docs/CI_DEPENDENCY_MANIFEST.md`).
- Protected-branch review and the four-eyes release decision are untouched;
  this plan neither self-approves nor edits the repo.

---

## 7. Evidence classification (do not mix these in the final report)

| Evidence | Class |
|---|---|
| `beta_package_recipe.py plan/verify` output, `BETA_READINESS_20261214.md`, any manifest with `COMPILE_NOT_RUN` / `installable=false` / `payload.path=null` | **DRY RUN** — not mission evidence |
| Host `sha256sum -c` of the six staged text blobs / tarball digest | **DRY RUN** byte proof only |
| Historical `ec910d7a` / `4ff33d01…` / `ec9e44cf…` build, smoke and rollback evidence in the repo | **REAL but scoped to older pins** — not evidence for `6cd4f264` |
| `build_baseline.py` compile logs + `binary.sha256` + `binary.origin=compiled` at `$PIN` | **REAL** compile evidence |
| `build_baseline.py --verify` archive/member/binary/wallpaper/icon digests | **REAL** host artifact proof |
| `smoke_test.py` `SMOKE_PASS`, `guest_smoke.sh` `SMOKE_GUEST_PASS`, install/verify/launch/window/screenshot/uninstall checks | **REAL** guest install+launch+uninstall evidence |
| Re-pinned rollback harness ledger, config hash pairs, stock fallback, personal-file hashes, framebuffer captures | **REAL** rollback evidence |
| New beta manifest with `installable=true`, compile-log SHA, authoritative dependency manifest | **REAL** only once authored from the above; currently **TO AUTHOR** |

Bottom line: the repo already contains the *packaging and guest-verification
machinery* (`tools/native/*`), but every path that selects a source commit pins
an older SHA, the dry-run recipe cannot be promoted by argument changes alone,
and the compile/lease/dependency gates are owner-controlled. Run §3 steps 0–5
with explicit pins, author §4 items, and keep §6 gates closed.
