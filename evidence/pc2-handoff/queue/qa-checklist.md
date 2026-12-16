# Canopy beta — QA / evidence checklist (DRAFT; no command in this file has been run)

Pin: `6cd4f264cd82fce4232f619fb40d2d73a3d504da` on `integration/canopy-plasma6-20261127`
Repo: `C:/Users/X2/CDX-src` · Ops root: `C:/Users/X2/CDX-ops` · Checklist authored 2026-12-15.

**Execution status: every row is `UNEXECUTED`.** This checklist was produced by reading the
repository only. No doctor, preflight, VM, build, test, package or measurement command was
invoked to produce it. Fill the status column from real tool output; never promote a row by
editing this document.

Coverage legend:
- `TOOL-BOUND` — a real repo tool/command exists for this requirement and is named below.
- `PARTIAL` — a tool exists but covers only a slice, is offline/synthetic, or needs a manual guest step.
- `NOT COVERED` — **no repo tooling exists**; no procedure is invented here. Record it as a gap.
- Run status values: `UNEXECUTED` (default), `RUN`, `PASS`, `FAIL`, `INCOMPLETE`, `BLOCKED`.

## 0. Honest limits carried into every report (do not claim around these)

From `README.md` "Honest limits" and `docs/BETA_READINESS_20261214.md`:

- Classic is a standalone `ApplicationWindow`, **not a containment** (issue #107). The applet is a
  **panel launcher**, not a containment; plasmashell rejects a non-`PlasmoidItem` root.
- **Notifications have no daemon bridge**: no D-Bus / `org.freedesktop.Notifications` call and no
  socket; the centre opens to an explicit unavailable state. Only a trusted host source can supply
  rows. (`tools/qa/notification_source.py` is a *test-only* private-bus fake, never product code.)
- **Quick controls are read-only**: they show host status and change nothing.
- **No native guest acceptance runs in CI**; Ubuntu/Xvfb plus unit tests are not visual approval.
- Resource figures under 100 MiB idle PSS / 0.1 % idle CPU are **targets, not measurements**.
- **LacOS is planned only**, not an available OS release; the `tools/lacos_*` trees are contract work.
- No release, visual approval, guest acceptance, merge or `main` promotion is claimed by the repo.

Note on tool currency: `docs/ACCEPTANCE_RUNBOOK.md` §0 still marks doctor / guest launch /
bundle as "No — PR #…", but at this SHA `tools/doctor.py`, `tools/qa/guest_launch.sh`,
`tools/qa/acceptance_bundle.py`, `tools/qa/startup_report.py`, `tools/qa/visual_gate.py` and
`tools/qa/acceptance_run.sh` are **present**. The runbook's *gate semantics* still apply; its
availability table is stale at this pin.

## 1. Infra readiness and the five acceptance gates

Single orchestrator (steps in fixed order; a skipped step makes the verdict `incomplete`, never
`clean`): `bash tools/qa/acceptance_run.sh --build-sha 6cd4f264cd82fce4232f619fb40d2d73a3d504da --out-dir <out> ...`
Dry-run first — prints commands, executes nothing, writes nothing: `--dry-run`.

| # | Gate / real tool at this SHA | Command shape (from runbook/howto) | Evidence artefact | Status |
|---|---|---|---|---|
| 0 | `tools/doctor.py` | `python tools/doctor.py --json > <out>/doctor.json` | `doctor.json` (13 checks) | UNEXECUTED |
| 1 | `tools/qa/vm_preflight.py` | `python tools/qa/vm_preflight.py --vm-name Canopy-Test-Plasma6 --ssh-port 2223 --key "$HOME/.ssh/canopy_plasma6_ed25519"` — Pass A with VM off, then start VM, then Pass B with `--json > <out>/preflight.json` | `preflight.json` | UNEXECUTED |
| 2 | `tools/qa/guest_launch.sh` | `bash tools/qa/guest_launch.sh --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519" --binary <guest-binary> --lock-path <guest-lock> --log-path <guest-log> --screenshot-path <guest-frame>` | `READY marker=… window=mapped pid=…`, `LAUNCH_OK`, launch log | UNEXECUTED |
| 3 | `tools/qa/capture_classic_acceptance.sh` | `bash tools/qa/capture_classic_acceptance.sh --ssh-host 127.0.0.1 --ssh-port 2223 --ssh-key … --vboxmanage … --vm-name Canopy-Test-Plasma6 --out-dir <out> --workdir /home/canopy/canopy-build-src --enable-system-apps --settle 3` | 8 PNGs, `run.log`, `manifest.json` (schema `canopy.classic.acceptance/1`) | UNEXECUTED |
| 4 | `tools/qa/acceptance_bundle.py` | `python tools/qa/acceptance_bundle.py --manifest-dir <out> --startup-log <guest-log> --before <png> --after <png> --build-sha 6cd4f264… --json <out>/bundle.json` | `bundle.json` (verdict `clean`/`incomplete`/`failed`) | UNEXECUTED |

Gate checks that must be read, not assumed:

- Doctor: a FAIL row stops the run; non-tolerable WARNs also stop it (dirty tree, missing `vm-key`,
  missing/unregistered `vm`; `disk` under 10 GiB is a WARN, under 2 GiB a FAIL). Record SHAs from the
  checkout actually built (runbook §1).
- Preflight Pass B rows that must be PASS: `vboxmanage`, `vm`, `nat`, `key`, `ssh`, `session`,
  `screen` (unlocked/active), `session_type` (`x11`), `disk_guest` ≥ 3 GiB, `disk_host` ≥ 10 GiB.
  Only the single "stale lock … remove before launch" `lock` WARN is tolerable. `WARNINGS` ≠ ready.
- Wayland renders black under VirtualBox NEM: the guest must be `plasmax11`, `XDG_SESSION_TYPE=x11`,
  kwin `Backend=XRender`, `Compositing Enabled=false`. Do not add vCPUs to chase GL.
- Launch: ready gate needs **both** the marker and `xdotool search --onlyvisible --pid <pid>` finding a
  mapped window. `CAPTURE_REFUSED reason=ready_marker_absent|window_not_mapped` is a refusal, not a pass.
- Capture: eight states `01-default-desktop` … `08-after-escape`; `--enable-system-apps` is required for
  real Files-footer/dock intents (without it the run is opt-out evidence only). Output dir must be fresh
  (`manifest.json` must not pre-exist).
- Frame admissibility (runbook §36): exactly one `CANOPY_CLASSIC_WINDOW_READY` in the log, the state's own
  `CLASSIC_OVERLAY_EVENT open overlay=<name>` marker after its trigger and before the frame with no
  `close … target=peer` in between, `manifest.complete: true` with `state_count: 8`, and
  `--verify` printing `verify: OK … states=8`. Run `--self-check` before trusting the harness.
- Bundle: `exit 0` = clean, `1` = failed, `3` = incomplete, `2` = usage/IO. A missing part is `missing`,
  not passing. The `cannot_prove` list is mandatory in the report: bytes unchanged after hashing,
  frame shows the claimed state, guest provenance, a human looked at it.
- Separate guest-side rounds (not gates): `tools/qa/guest_click_round.sh` (dock), and the pixel tools
  `tools/check_screenshot.py`, `tools/qa/frame_measure.py`, `tools/qa/visual_regression.py`.

## 2. Real Plasma 6 desktop QA requirement → tooling map

| Directive requirement | Real repo tool / command at this SHA | Coverage | Status |
|---|---|---|---|
| Startup (window maps in Plasma) | `tools/qa/guest_launch.sh` marker+window ready gate; `acceptance_run.sh` step `launch` | TOOL-BOUND | UNEXECUTED |
| Startup timing | `python tools/qa/classic_startup_measure.py …` (`wall_ms`/`stage_ms`/`pre_main_ms`; cold/warm; needs binary built with `CANOPY_STARTUP_TIMING`) | PARTIAL — host harness, not the guest acceptance path | UNEXECUTED |
| Shutdown | No dedicated repo tool; capture only kills its own app on exit and asserts no shutdown contract | **NOT COVERED** | UNEXECUTED |
| Wallpaper asset identity | `python tools/check_wallpaper.py verify --root C:/Users/X2/CDX-src --json` (pinned 1920×1080 PNG hash) | TOOL-BOUND (asset identity, not a render) | UNEXECUTED |
| Wallpaper rendering on desktop | No tool; runbook §35b gives a manual PIL pixel-sample + source-read rule (window is an opaque viewport into the same wallpaper) | PARTIAL — manual only | UNEXECUTED |
| Dock tiles lead where named | Guest-side `bash tools/qa/guest_click_round.sh --approved-dock --out-dir <dir>`; per-tile `CANOPY_DOCK_ACTIVATED` marker; `VERDICT: … offered=N pass=N fail=0 withheld=M`. A withheld tile is not a pass; `check=unverified` is not a pass | TOOL-BOUND | UNEXECUTED |
| Dock tile centre derivation | `tools/qa/guest_derive_tiles.py` **absent** at this SHA; runbook §35e requires deriving centres from the running app's AT-SPI extents by hand in the round that clicks | **NOT COVERED** (no generator) | UNEXECUTED |
| Launcher / search overlay | Capture state `04-launcher` (Ctrl+Space) + marker rule; `python tools/qa/launcher_state_probe.py` is an offline probe; `launcher_rank_probe.py` is a self-described throwaway spike harness | PARTIAL — no real guest search-typing drive | UNEXECUTED |
| Browser / Mail / Files / Terminal / Settings tiles | `guest_click_round.sh` per-tile rows; `launch_window=` suffix must be read per §35g (slow cold start ≠ failed launch); round's own `window=<id>` decides | TOOL-BOUND | UNEXECUTED |
| Settings keyboard path (fresh process) | Runbook §35i: fresh binary, `Ctrl+Alt+S`, then `pgrep -a systemsettings` must show `kcm_networkmanagement`; offline `build/canopy-classic-spike --self-test-settings-entrypoint keyboard` | PARTIAL — argv read is a manual guest step | UNEXECUTED |
| Calendar / Photos / Music tiles | Same dock round. On this guest Calendar is `CANOPY_DOCK_TILE_WITHHELD Calendar not-installed` with `check=consistent`; an honest `offered=7 pass=7 withheld=1` is the expected result, not a defect to "fix" by re-running. Music cold start 4.85–5.22 s → `product_claim=late` is valid | TOOL-BOUND | UNEXECUTED |
| Themes (real Plasma switch) | `tools/display_response/run_fixtures.py` is explicitly **SYNTHETIC**; theme behaviour otherwise appears only in unit tests | **NOT COVERED** for real desktop QA | UNEXECUTED |
| Persistence across restart | No dedicated desktop tool; only unit-level state tests | **NOT COVERED** | UNEXECUTED |
| Reduced motion | Only unit tests (`test_c100_accessibility_reduced_motion_*`); no real Plasma QA tool | **NOT COVERED** for desktop QA | UNEXECUTED |
| Quick Controls | Capture state `06-quick-controls` with `CLASSIC_OVERLAY_EVENT open overlay=quick_controls` marker (§35a); design is read-only per honest limits, so no functional toggling assertion is valid | PARTIAL — overlay event only | UNEXECUTED |
| Notifications centre | Capture states `07-notification-centre` / `08-after-escape` + markers; product has no daemon bridge (see §0) | PARTIAL — panel only | UNEXECUTED |
| Notification daemon integration / badges | `tools/qa/notification_source.py` is a test-only private D-Bus fake; badges exist as unit tests (`test_c100_dock_notification_badges`) | **NOT COVERED** for real daemon/badge QA | UNEXECUTED |
| Focus / minimize / maximize / restore | `tools/qa/frame_measure.py` measures a stated rectangle between two PNGs (post-hoc focus-ring counts); manifest records `wmctrl -lG`. No tool drives minimize/maximize/restore | **NOT COVERED** as a driven desktop gate; PARTIAL for focus-ring measurement | UNEXECUTED |
| Keyboard / accessibility | `python tools/qa/classic_keyboard_accessibility_gate.py` is offscreen and states PASS is NOT OS-level key dispatch and NOT screen-reader; `classic_ime_facility_probe.py` is a facility probe | **NOT COVERED** for real Plasma keyboard/a11y | UNEXECUTED |
| Scaling / resolutions 1920×1080, 1200×750, 760×500 | `python tools/check_screenshot.py <png> <w> <h> --json` (PNG integrity/dimension/content census); `tools/qa/visual_regression.py record|verify`; `classic_release_build.py` captures three resolution screenshots. No tool drives the guest at these sizes | PARTIAL — frame validation, not a resolution/scaling driver | UNEXECUTED |
| Session recovery (suspend/resume) | `python tools/session_recovery/probe_readonly.py` — explicit `STATIC SOURCE ONLY`; can never be a native runtime PASS | **NOT COVERED** for real suspend/resume | UNEXECUTED |
| Repeated launches | Capture refuses a reused out dir (runbook §30); no automated repeat-launch harness | PARTIAL — manual separate out dirs | UNEXECUTED |
| Stability / leaks (soak) | `bash tools/stability/run_native_soak.sh`, `native_soak_sampler.py`, `python tools/stability/native_soak_report.py RAW.tsv REPORT.json` (RSS/PSS/CPU, context switches, process & service-count drift, gap classification; NA stays null, NOT_RUN explicit) | TOOL-BOUND for soak counters; leak claim limited to count drift | UNEXECUTED |
| Install / uninstall | `bash tools/native/guest_smoke.sh` exercises `install.sh` / `verify.sh` / `uninstall.sh` and "baseline absent after uninstall"; `python tools/native/build_baseline.py --verify <pkg>` verifies package bytes | PARTIAL — built for the older baseline pin `8eb66b2…`, not for `6cd4f26…` | UNEXECUTED |
| Rollback | Only unit tests and synthetic fixtures (`lacos_backup_recovery`, shell-pack roundtrip harness) | **NOT COVERED** for a real beta install | UNEXECUTED |
| Native guest acceptance in CI | None — stated honest limit | **NOT COVERED** | UNEXECUTED |
| Owner visual acceptance | Human, owner-only gate; frames are engineering evidence | **NOT COVERED** by tooling | UNEXECUTED |

## 3. Resource measurement requirement → tooling map

| Requirement | Real repo tool / command | Coverage | Status |
|---|---|---|---|
| Idle RAM | `ssh … canopy@127.0.0.1 'bash -s STOCK 300 5' < tools/perf/native_idle_sampler.sh` then `python tools/perf/native_idle_report.py RAW.tsv OUT.json` → per-process RSS/PSS min/mean/max | TOOL-BOUND | UNEXECUTED |
| Incremental over Plasma baseline | Same sampler+report: labels `STOCK` vs `CANOPY`, separates `stock_shell_processes` from `canopy_processes` and emits both aggregates | TOOL-BOUND | UNEXECUTED |
| RSS / PSS | `tools/perf/native_idle_sampler.sh` (`smaps_rollup` Pss), `python tools/measure-memory.sh <pid> [duration] [interval] [out.csv]` (VmRSS only; syntax-checked on Windows, **not executed**), `python tools/qa/linux_resource_probe.py` (read-only /proc; non-Linux fixture results labelled `SYNTHETIC`) | TOOL-BOUND | UNEXECUTED |
| CPU | `native_idle_report.py` (`cpu_percent_one_core` / `_two_cores`, `system_idle`), `tools/perf/native_wakeup_probe.py` | TOOL-BOUND | UNEXECUTED |
| Startup time | `tools/qa/classic_startup_measure.py` (`wall_ms`, `stage_ms`, `pre_main_ms`) | TOOL-BOUND (host harness) | UNEXECUTED |
| App launch latency | Dock round's `CANOPY_DOCK_ACTIVATED … launch_window=` plus the round's own `window=<id>` / `product_claim=late` and its 60 s derived observation bound (§35g) | PARTIAL — attribution bound, not a latency distribution | UNEXECUTED |
| Peak memory | `native_idle_report.py` per-process PSS/RSS `max`; `tools/stability/native_soak_report.py` soak maxima | TOOL-BOUND | UNEXECUTED |
| Wakeups | `tools/perf/native_wakeup_probe.py` (labelled `PROXY_NOT_FRAME_TIMESTAMPS`); sampler `nr_wakeups` column | TOOL-BOUND (proxy) | UNEXECUTED |
| Reclamation (memory released after workload) | No repo tool defines an allocation→release trigger and reclamation assertion; time series exist but are not a reclamation gate | **NOT COVERED** | UNEXECUTED |
| Soak | `tools/stability/run_native_soak.sh` + `native_soak_report.py` | TOOL-BOUND | UNEXECUTED |
| Resource targets (<100 MiB idle PSS, 0.1 % idle CPU) | No tool turns a target into a PASS; compare measured values manually and label the comparison as a target, not a measurement | **NOT COVERED** as a gate | UNEXECUTED |

## 4. Installable beta package requirement → tooling map

| Requirement | Real repo tool / command | What it actually produces | Status |
|---|---|---|---|
| Deterministic beta staging recipe | `python tools/build/beta_package_recipe.py recipe --jobs 1`; `plan` / `verify` through `bash C:/Users/X1/canopy-work/onlyone.sh --wait 2400 …` | Stages pinned git blobs, `MANIFEST.json`, `CHECKSUMS.sha256`, `TARBALL_SHA256.txt`, deterministic `.gz`. Manifest states `build.status=COMPILE_NOT_RUN`, `installable=false`, `release_ready=false`, `payload.path=null` — **readiness only, not an installable beta** | UNEXECUTED |
| Real native package from pinned source | `python3 tools/native/build_baseline.py --source <exact-clean-checkout> --out <scratch>` and `--verify <package>` | Compiles Classic, stages a Plasma user-scope KPackage, verifies byte-identical rebuild. Scope: `DEVELOPMENT_BASELINE_ONLY`; its `DEFAULT_SOURCE_PIN` is `8eb66b2…` (**not** `6cd4f26…`) | UNEXECUTED |
| Windows host build at exact pin | `python tools/build/classic_release_build.py --source C:/Users/X2/CDX-src 6cd4f264… --out <scratch>` | Twice-built pinned tree, Qt self-tests, 3 resolution screenshots, fail-closed `classic_build_gate.py`. This is MSYS2 UCRT64 evidence, **not** a Linux Plasma installable package | UNEXECUTED |
| Linux-built binary with terminal-success compile evidence at `6cd4f26…` | No tool at this pin supplies it (the beta recipe explicitly does not compile) | — | **NOT COVERED** — blocker |
| KF6/Plasma 6 package/version/license inventory | No authoritative inventory tool; `docs/CI_DEPENDENCY_MANIFEST.md` records none | — | **NOT COVERED** — blocker |
| Guest install / launch / focus of the beta, install→uninstall→rollback | No tooling for the beta at this pin (older baseline `guest_smoke.sh` covers a different pin) | — | **NOT COVERED** |
| Release/tag/publication, `main` promotion | No repo command; owner-gated | — | **NOT COVERED** by design |

## 5. Blocker inventory to carry into the status report

From `docs/BETA_READINESS_20261214.md` (stated at its own earlier tree pins `4a572067…` / `a6464a0e…`;
re-verify each against `6cd4f26…` rather than assuming it still holds):

`GUEST_ACCEPTANCE_NOT_RUN` · `NOT_MEASURED_AT_PIN` · `NO_SOAK_AT_PIN` · `NO_LINUX_BINARY` ·
`KF6_INVENTORY_UNRESOLVED` · `NO_SSH_KEY` · `NO_VM_LEASE` · `OWNER_VISUAL_ACCEPTANCE_NOT_RUN` ·
`RELEASE_NOT_PUBLISHED`.

Traps that invalidate otherwise-green evidence (runbook §8): `pkill -f` over SSH kills the session
(use `pkill -x canopy-classic-`, 15-char `comm`); launch without `setsid` dies with the shell; wrong VT
shows the SDDM greeter; shaded window looks like a title-bar strip; helper with no dispatch returns
empty success (run `--self-check`); reused screenshot coordinate opens the wrong menu; pin names a
blob the commit lacks; invalid workflow YAML fails before any job; document changes between reads;
`record.id` vs `row.identity` dismissal mismatch; tests with no negative control.

## 6. Most important gaps at a glance

1. No Linux-built binary / terminal-success compile evidence at `6cd4f26…` → no installable beta package.
2. No SSH key, VM lease or owner-authorized guest campaign → all five acceptance gates UNEXECUTED.
3. No resource sample (idle/peak/RSS/PSS/CPU/wakeups/soak) at this pin; targets are not measurements.
4. `guest_derive_tiles.py` genuinely absent; dock-centre derivation is a manual step, not a tool.
5. Real desktop themes, reduced motion, keyboard/a11y, session recovery, persistence, shutdown,
   minimize/maximize/restore, badges and rollback have **no** repo QA tool — only offline tests or
   synthetic fixtures. Do not present those as covered.
6. Owner visual acceptance and release publication remain owner-gated and unexecuted.
