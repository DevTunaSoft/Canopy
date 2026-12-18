# Canopy architecture

Canopy is a Linux desktop shell built on KDE Plasma 6 and KWin. This describes the tree merged from trunk at `b111d422` (2026-12-12) on `integration/canopy-plasma6-20261127`. Where this text and the tree disagree, the tree and its gates win. Direction is in [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md); gate rules and the pin table are in [QUALITY.md](QUALITY.md).

## What the tree contains

Every count below is the output of the command next to it, run on the merged tree. Re-run the command before trusting the number; inside the table, drop the backslash before each `|` — it is Markdown escaping, not shell syntax.

| Package | Contents at this commit | Command and output |
|---|---|---|
| `canopy_features/` | 225 policy modules in 28 domain directories; one domain, `atomic_updates`, also carries two test modules that the count excludes | `find canopy_features -name '*.py' ! -name '__init__.py' ! -path '*/tests/*' \| wc -l` → `225`; `find canopy_features -mindepth 1 -maxdepth 1 -type d \| wc -l` → `28` |
| `canopy_core/` | 13 Python files: 12 host modules plus `__init__.py` | `ls canopy_core/*.py \| wc -l` → `13` |
| `prototype/classic/` | 14 QML files and 40 C++ sources and headers — the compiled Classic host | `ls prototype/classic/*.qml \| wc -l` → `14`; `ls prototype/classic/*.cpp prototype/classic/*.h \| wc -l` → `40` |
| `rust/` | 4 workspace members — `canopy-core`, `canopy-contracts`, `canopy-evidence`, `canopy-shellpack` — plus three crates outside the workspace: `canopy-launch`, its C face `canopy-launch-capi`, and `canopy-status` | `grep '^members' rust/Cargo.toml` → `members = ["canopy-contracts", "canopy-core", "canopy-evidence", "canopy-shellpack"]` |
| `tests/` | 656 test modules among 675 files, plus the `fixtures/` directory | `ls tests/test_*.py \| wc -l` → `656` |
| `tools/` | 135 tool scripts: 28 at the top level, 107 in subdirectories | `find tools -type f \( -name '*.py' -o -name '*.sh' \) ! -name '__init__.py' ! -name 'test_*.py' ! -path '*/templates/*' \| wc -l` → `135` |
| `tools/qa/` | 62 gate and measurement modules, two of them the wrong-type regression modules named `*_type_tests.py` | `ls tools/qa/*.py \| grep -v '/test_' \| wc -l` → `62` |

The suite count comes from CI, not from arithmetic here. `foundation.yml` runs the suite through `tools/run_tests.py`'s shards, which print an executed-id total rather than `Ran N tests`, so the module count above is a local measurement, not a suite count. Two earlier steps of the same job run the FOSS-evidence tests and the fault-injection tests separately. Recount modules with `ls tests/test_*.py | wc -l`, and the executed ids with `python tools/run_tests.py`.

## The Rust workspace

`rust/` is a four-member Cargo workspace — `canopy-core`, `canopy-contracts`, `canopy-evidence` and `canopy-shellpack` — plus three crates that are not members: `canopy-launch` with its C face `canopy-launch-capi`, and `canopy-status`, which declares its own `[workspace]` root so it builds and installs on its own. `rust.yml` runs `cargo test --locked --all-targets` and `cargo test --doc` over the workspace, and its dependency assertion admits only those four package names.

| Crate | Kernels | Tests |
|---|---|---|
| `canopy-core` | `uri_gate`, `path_jail` | not re-measured at this tip: the host that wrote this page has no `cargo` |
| `canopy-contracts` | `focus_order`, `pinned_items`, `running_indicators` | not re-measured at this tip |
| `canopy-evidence` | `json`, `manifest`, `png`, `sha256`, `verify` | not re-measured at this tip |
| `canopy-shellpack` | `differential`, `json`, `manifest`, `phase` | not re-measured at this tip |

Recount per binary with `cargo test --locked --all-targets` in `rust/`, or read the `running N tests` and `test result:` lines in the `Rust` job's log.

Everything else in the shell is Python or C++/QML: host coordination and the capability catalog (`canopy_core/`), pack discovery (`canopy_core/registry.py`), the pack policy engine and switch transaction (`canopy_features/shellpack/`, `canopy_features/shell_packs/`), the notification contracts, the preference store, the dock pin persistence layer, the launcher and catalog modules, and the whole compiled Classic presentation (`prototype/classic/`). `tools/native/build_baseline.py` references no Rust. `prototype/classic/CMakeLists.txt` has exactly one Rust hook: `option(CANOPY_RUST_LAUNCH … ON)` at `:209`, whose `ON` branch (the default) builds `rust/canopy-launch-capi` as a staticlib, defines `CANOPY_RUST_LAUNCH=1` and links it into `canopy-classic-spike`, and registers four ctest probes (`canopy-rust-launch-probe`, `canopy-rust-launch-refusal-probe`, `canopy-rust-launch-activation-probe`, `canopy-rust-launch-table-probe`) plus the two crates' own `cargo test` ctest entries. A default configure therefore emits cargo, the define and the archive; `-DCANOPY_RUST_LAUNCH=OFF` configures exactly the tree that predates the block.

## Layers and limits

| Layer | May | May not | Enforced by |
|---|---|---|---|
| Feature policy modules (`canopy_features/`, 225 modules in 28 domains) | Compute deterministic decisions from caller-supplied values; return frozen values; raise typed errors; accept explicit callbacks. | Import Qt, KF6 or QML; start processes, threads, timers or polling; observe the desktop; contact the network; keep unbounded state. | Each module's contract test asserts its forbidden imports (for example `tests/test_c100_accessibility_reduced_motion_contract.py`), and `canopy_core.capability_manifest.verify` parses catalog targets with `ast` without importing them. There is no single global purity gate, and a minority of modules do bounded file I/O at a caller-supplied path — see the two rows below and the note after this table. |
| Executor modules (`canopy_features/installer/`, `canopy_features/shell_packs/switch_transaction.py`, the LacOS domains `immutable_install/`, `atomic_updates/`, `backup_recovery/`, `source_health/`) | Perform bounded, atomic filesystem transactions under an explicit caller-supplied root; verify bytes before activation; roll back a durable pointer. | Install into a real core; run a command, package manager, service or network client; load UI; observe a session; grant installation permission. | Module contract tests under `tests/`; CI never points them at a real root. |
| Host primitives (`canopy_core/`, 13 files) | Hold bounded in-process state; version events (protocol 2, which keeps the three v1 topics and adds one host-request topic); gate ingress by source identity; expose a static capability allowlist; orchestrate a presentation lifecycle in-process; own a bounded app-process lifecycle driven by injected adapters; issue host authority. | Import feature modules at startup (they load lazily); import QML, C++ or artwork; observe real desktop events; load pack code; spawn a process by itself; authenticate, sandbox or claim a running shell. | `tests/test_core_*.py`, `canopy_core.capability_manifest.verify`, and the `foundation.yml` unit discovery. |
| Classic Qt host (`prototype/classic/`) | Own the `QGuiApplication` and `QQmlApplicationEngine`; render the Classic composition; launch through GIO behind `--enable-system-apps`; start the file manager and terminal with an argv list via `QProcess::startDetached`; model window activation; capture self-test screenshots. | Start or replace a compositor; run a second shell or plasmashell; install system-wide; claim visual, guest or release acceptance. | `classic-qt.yml` compiles and runs four ctest binaries (`canopy_single_instance_guard`, `canopy-safe-uri-open-test`, `canopy-file-manager-backend-test`, `canopy-dock-refusal-text-test`), checks three screenshot sizes (1920x1080, 1200x750, 760x500) and a 300-second idle sample; `classic-launch-fixture.yml` runs the labelled fake-GIO fixture. |
| Plasma package (`tools/native/build_baseline.py`) | Build a user-scope Plasma/Applet KPackage from source at the pinned commit `ec910d7a` (`git rev-list --count ec910d7a..0be47962` → `3073` measured on trunk; `ec910d7a..HEAD` on this branch adds the merge, `3096`), with the compiled binary, a `PlasmoidItem` panel launcher whose compact and full representations paint the Canopy mark and label and launch that binary once per click, the approved mark, FOSS documents and `SHA256SUMS`; its `install.sh` installs at user scope, applies the approved wallpaper and backs up `plasma-org.kde.plasma.desktop-appletsrc`; it never uses `sudo`. | Change system files; replace the session or login manager; run a second shell; install a containment; claim native or visual acceptance. | `build_baseline.verify_applet_launcher` requires the binary token, the mark token and `engine: "executable"`, requires role `PANEL_LAUNCHER_APPLET`, and refuses a containment type; `tests/test_c100_plasmoid_launcher_contract.py` fails if the applet becomes a placeholder again. No CI job installs the package. |
| Rust crates (`rust/`) | Provide pure decision kernels ported from Python contracts: `uri_gate` and `path_jail` in `canopy-core`; `focus_order`, `pinned_items` and `running_indicators` in `canopy-contracts`; `json`, `manifest`, `png`, `sha256` and `verify` in `canopy-evidence`; `differential`, `json`, `manifest` and `phase` in `canopy-shellpack`; build from `std` alone; forbid `unsafe` (every crate's `lib.rs` declares `#![forbid(unsafe_code)]`). | Perform I/O; take a third-party dependency; link a workspace crate into the Classic build or into the package; observe a session. | `rust.yml` reads the channel from `rust/rust-toolchain.toml`, fails if `rustc` differs, asserts the dependency tree contains only `canopy-core`, `canopy-contracts`, `canopy-evidence` and `canopy-shellpack`, then runs `fmt --check`, `clippy -D warnings`, `test --all-targets` and `test --doc`; it triggers only on `rust/**`. |
| QA tools (`tools/`, `tools/qa/`) | Read bounded evidence records; recompute digests; emit fixed tokens; refuse on the first failure. | Build, launch, contact the network, approve or merge, or trust a self-reported `release_ready`. | 23 of the 135 tool scripts are run by a workflow or the foundation job, 86 more are imported or run by a `tests/` module that `foundation.yml` runs (including tools reached only through another tool a test runs), and 26 are run by hand only. The full set is tabulated below. |

Not every file under `canopy_features/` is pure policy. Besides the executor row, `settings/preferences_store.py` replaces one JSON document in the user's config tree, `settings/persisted_preferences.py` reads and writes one caller-supplied state file, and `dock/dock_pin_persistence.py` reads and writes one caller-supplied state file. The capability catalog is a fixed allowlist, and `capability_manifest.verify` rejects any entry that resolves to a visual target.

## The contract boundary

The boundary is one-directional. A pure module never learns where its inputs came from: it receives values and returns immutable decisions. Host code owns authority.

- `canopy_core.window_focus_adapter.issue_host_authority()` mints an opaque `HostAuthority`; only host code can construct an adapter. Each request is single-use, bookkeeping is bounded, and a decision is advisory. The policy module loads on first use, not at startup.
- `canopy_core.event_trust.EventTrustBoundary` admits only pre-granted source identities, refuses oversized or malformed events with fixed tokens, and releases frozen records only on an explicit `drain()`.
- `canopy_core.shell_host.ShellHost` switches trusted `Presentation` adapters through prepare, activate, deactivate and dispose with a bounded audit record, owns at most one bounded app-process lifecycle (clock, pause, runner, lock store and liveness probe are all injected), and composes a capability report on explicit request. It never imports pack metadata and spawns nothing by itself.
- `canopy_core.registry` discovers pack metadata from a caller-supplied root and delegates manifest validation to `tools.check_shell_pack`; it never imports, executes or installs pack code.
- `canopy_core.capabilities` is a static allowlist of tested callables. `capability_manifest.verify` parses target files, rejects visual targets and unsafe paths, and never imports or executes feature code. `canopy_core.capability_cli` prints one frozen capability report as a read-only CLI and starts nothing.

Data flow: host source, trust gate, bounded queue, adapter, pure decision, host applies or refuses.

## House rules

- **No shell.** No Python policy module and no Rust kernel starts a process. The Qt host starts programs without a shell: GIO for applications, `QProcess::startDetached` with an argv list for the file manager and terminal. The single shell-mediated path is the applet: Plasma5Support's executable engine execs through `/bin/sh -c`. It receives one absolute path, no arguments and no substitutions, so no caller text reaches the shell. The template header states this exception rather than claiming a rule it does not keep.
- **No caller string.** The applet resolves its program from its own file location and validates it against `/^\/[A-Za-z0-9._\/-]+$/`. The capability catalog is a fixed allowlist. QML that loses the fixed binary token fails the package gate.
- **Bounded reads.** An event payload carries at most 8 keys, each value at most 512 bytes and the encoded event at most 2048 bytes (`canopy_core/host_events.py`, `canopy_core/event_trust.py`). A Shell Pack manifest is capped at 16 KiB with a 1 MiB entrypoint under the v1 checker (`tools/check_shell_pack.py`), and at 64 KiB per manifest, 1 MiB per file and 8 MiB per pack under the newer loader contract (`canopy_features/shellpack/loader.py`). A URI is capped at 4096 bytes (`canopy_features/apps/safe_uri_open.py`). Protected files carry pinned byte counts. Oversize input is a refusal, not a truncation.
- **Fail closed.** An unknown source, malformed event, wrong byte or missing file is a refusal, never a default allow. Refusals use stable tokens instead of echoing caller text.

## Pins

A pin is a literal digest or count in a test or tool. It fails when the guarded input changes and prints actual next to expected. No agent edits a pin to match its own change; a pin moves only under the approval named below, and the move records the old and the new value.

| Pin | Owner file | Records | May move when |
|---|---|---|---|
| `BASE_VISUAL_PROJECTION_SHA256` | `tests/test_classic_status_a11y.py` | Each of the five Classic QML files (`PreviewWindow`, `LauncherOverlay`, `QuickControlsOverlay`, `SettingsPanel`, `NotificationCenter`) with every `Accessible.*` line and the A11Y-ANNOUNCE block removed | An intended, owner-approved visual change to one of those files |
| `RENDERED_VISUAL_SHA256` | `tests/test_nd041_native_settings_controls_wiring.py` | `SettingsPanel.qml` and `QuickControlsOverlay.qml` from the first `visible: opened` line to EOF | The rendered half changes deliberately, with owner approval |
| `PROTECTED_FILES` | `tools/protected_asset_guard.py` | SHA-256 and byte count of 12 files: both wallpaper copies, the eight owner icon masters, `DockTile.qml`, `Theme.qml` | The owner approves replacement art; both wallpaper copies and the manifest move with it |
| git blob SHA-1 pins | `tests/test_classic_qt_source.py` | The approved manifest, eight approved icon PNGs and three wallpaper copies, read from `HEAD:` (12 forty-character blobs) | The approved set is replaced as a whole; never regenerate a PNG |

The two visual pins measure different halves. The projection strips accessibility lines so a nonvisual a11y edit does not move it. The rendered pin starts at `visible: opened`, so hidden scaffolding is outside it. Protected assets pin bytes on disk; blob pins pin committed git identity.

## The tool set

All 133 runnable scripts under `tools/` (the retired kinoite row and the two retired Mint CLI rows below keep their dispositions without files on disk, and the templates row is counted by doctor but excluded from the disk count above, so the table carries four more rows than the disk count: 133 disk scripts + 3 retired rows + 1 templates row = 137 rows). The Caller column reads: **foundation** when `tools/check_foundation.py` runs the file as one of its own steps, **job** when a workflow step runs it (the job is named), **tool** when only another script under `tools/` runs it, **test** when only a module under `tests/` does, and **none** when nothing runs it. A tool marked **none** proves nothing to anyone who is not running it by hand. The Doctor column is `python tools/doctor.py --json`'s own verdict for the files it counts as gates: `PASS` when `check_foundation.py` or a workflow reaches the gate, `WARN` when only a test, or a tool that nothing else runs, does, `FAIL` when no caller exists at all, and `—` for a script that is not a gate. Re-run that command before trusting a cell: a row that disagrees with it is the defect this table exists to prevent. A retired gate keeps its row, marked `retired (#PR)`, so the disposition survives the deletion of the file.

| Tool | What it proves | Caller | Doctor |
|---|---|---|---|
| `tools/audit_approved_icon_optics.py` | Approved PNG masters inspected without touching source pixels | tool: tools/check_classic_icon_frame_diff.py | PASS |
| `tools/build/classic_release_build.py` | One deterministic Classic build/verification entry point (MSYS2 UCRT64) | **none** | — |
| `tools/build/repro_build_helper.py` | Offline reproducibility helper for the Classic UCRT64 build | test | — |
| `tools/check_art_asset.py` | Redistributable Canopy SVG artwork is valid, stdlib only | test | WARN |
| `tools/check_authority_manifest.py` | In-repo Rev3 directive copy matches `docs/authority/MANIFEST.sha256` | test | WARN |
| `tools/check_classic_icon_frame_diff.py` | Frozen dock is pixel-identical; only launcher icons change | tool: tools/check_five_dock_centering.py | PASS |
| `tools/check_five_dock_centering.py` | Real-Qt five-dock gate: bounded frozen jitter, verified v3 pack activation | job: classic-qt | PASS |
| `tools/check_foss_evidence.py` | FOSS license, NOTICE and SBOM evidence present and consistent | foundation | PASS |
| `tools/check_foundation.py` | Required files, tagline and local Markdown links resolve, then the rest of the `foundation` job: FOSS evidence, asset pins, fault-injection regressions and the full unittest suite, sharded through `tools/run_tests.py` under the merge-train lock | job: foundation | PASS |
| `tools/check_icon_set.py` | Original Canopy Classic SVG icons and the color Tux launcher | test | WARN |
| `tools/check_provenance_links.py` | Provenance links and hashes in the restored records | test | WARN |
| `tools/check_screenshot.py` | A captured PNG is structurally valid at the expected pixel size *and shows something*: distinct tones, non-background coverage, and an optional dock band that must carry content | job: classic-qt | PASS |
| `tools/check_shell_pack.py` | Shell Pack v1 manifest shape and safety, without executing pack code | test | WARN |
| `tools/check_visual_lock.py` | Visual-lock state of the Classic composition | test | WARN |
| `tools/check_visual_region_identity.py` | Two 8-bit PNG captures are byte-identical in a region | test | WARN |
| `tools/check_wallpaper.py` | The exact approved alpine wallpaper, fail closed | tool: tools/qa/pin_audit.py | PASS |
| `tools/ci/build_locked.sh` | A command holds the shared build lock for its whole run | test | — |
| `tools/ci/build_status_probe.py` | Builds `rust/canopy-status` before the suite so the wire-contract modules measure a binary this tree produced | job: `foundation` | — |
| `tools/ci/measure_module_timings.py` | Measures test modules that `module_timings.json` has no cost for | **none** | — |
| `tools/ci/run_qt_tests.sh` | Classic Qt test binaries compile, are newer than sources, and ctest passes with no skips | job: `classic-qt` | — |
| `tools/ci/run_status_probe_contract.py` | Builds the status probe, then runs the two modules that pin its wire format, as one verdict | **none** | — |
| `tools/ci/run_tests_sharded.py` | The unittest suite partitions into deterministic shards | test | — |
| `tools/ci/status_probe.py` | One authority for resolving the `canopy-status` binary the contract measures | test | — |
| `tools/display_response/run_fixtures.py` | Synthetic display-response fixtures (synthetic only) | **none** | — |
| `tools/doctor.py` | Read-only host preflight: python, git, tree, gates, cmake, ninja, compiler, qt, rust, disk, lock, vm key, vm, elevation | test | — |
| `tools/install_approved_art_zip.py` | Exact Classic PNGs staged from the owner ZIP, nothing extra | test | — |
| `tools/kinoite/fetch_sources.py` | Upstream Kinoite/ostree/Flatpak/systemd/KDE sources fetched to scratch | **none** | — |
| `tools/kinoite/validate_evidence.py` | Retired in #1086. It asserted upstream quote fidelity for an archived `DO_NOT_USE_HISTORICAL_ONLY` document, and all 20 `sources.json` `text_path` values in its manifest were absolute paths into a deleted worktree; with those repaired by hand it ran 33.7 s and still failed E09. Its one user-visible claim - the install plan is a dry run that performs no change and needs no privilege - is asserted by `tests/test_mint_install_recovery_plan.py`. | retired (#1086) | retired |
| `tools/lacos_app_isolation/generate_fixtures.py` | Deterministic synthetic app-isolation fixtures under scratch | **none** | — |
| `tools/lacos_app_isolation/run_contract_checks.py` | Bounded synthetic app-isolation checks emit deterministic evidence | foundation | PASS |
| `tools/lacos_app_isolation/synthetic_fixtures.py` | Bounded synthetic fixture reader, no guest I/O | **none** | — |
| `tools/lacos_atomic_updates/fixture_gate.py` | Synthetic atomic-update fixtures pass the read-only contract | foundation | PASS |
| `tools/lacos_backup_recovery/run_contract_checks.py` | Bounded synthetic backup/recovery checks emit deterministic evidence | foundation | PASS |
| `tools/lacos_backup_recovery/synthetic_fixtures.py` | Deterministic synthetic backup/recovery fixtures | **none** | — |
| `tools/lacos_multi_ecosystem/check_multi_ecosystem.py` | Bounded verifier and read-only capability map for the LacOS multi-ecosystem contract | **none** | FAIL |
| `tools/lacos_multi_ecosystem/generate_fixtures.py` | Deterministic synthetic multi-ecosystem fixtures regenerated under scratch | **none** | — |
| `tools/lacos_software_center/check_center.py` | Software Center wiring verified and presented read-only | foundation | PASS |
| `tools/lacos_software_center/check_pointers.py` | Published pointer pairs are consumed read-only | test | WARN |
| `tools/lacos_sources/check_sources.py` | LacOS P0 sources verified statically and presented read-only | foundation | PASS |
| `tools/measure-memory.sh` | Per-PID VmRSS samples as a timestamped CSV | **none** | — |
| `tools/measure_qt.py` | Qt host memory/CPU over an idle window, as a JSON sample compared with a recorded CI baseline (gross-regression verdict, else `NO_BASELINE`) | job: `classic-qt` | — |
| `tools/mint_acceptance_report_gate.py` | SUPERSEDED_POINT_IN_TIME: retired in CDX-IMPL-CORE10B; archived evidence preserved | retired (#CDX-IMPL-CORE10B) | retired |
| `tools/mint_classic_qt_smoke.py` | SUPERSEDED_POINT_IN_TIME: retired in CDX-IMPL-CORE10-D; archived evidence preserved | retired (#CDX-IMPL-CORE10-D) | retired |
| `tools/mint_guest_preflight.py` | SUPERSEDED_POINT_IN_TIME: retired in CDX-IMPL-CORE10-D; archived evidence preserved | retired (#CDX-IMPL-CORE10-D) | retired |
| `tools/native/artifact/build_dev_artifact.py` | One reproducible source+binary development artifact | test | — |
| `tools/native/baseline_common.py` | Pure fail-closed helpers shared by the baseline build and smoke tools | test | — |
| `tools/native/build_baseline.py` | The KPackage builds and packages deterministically | test | — |
| `tools/native/guest_smoke.sh` | Guest-side smoke of the installed baseline (run over SSH) | **none** | — |
| `tools/native/repack_baseline_archive.py` | The shipped KPackage rebuilds with the FOSS documents | test | — |
| `tools/native/smoke_test.py` | Host driver: build, install, smoke, restore on the reference VM | **none** | — |
| `tools/native/templates/verify.sh` | An installed Classic KPackage verifies its checksums, plugin id, path and metadata | tool: tools/native/build_baseline.py | WARN |
| `tools/perf/native_env_probe.sh` | Guest environment and background services, read-only | **none** | — |
| `tools/perf/native_idle_report.py` | Raw idle TSV summarised to measured JSON, no estimation | **none** | — |
| `tools/perf/native_idle_sampler.sh` | Five-minute guest-side idle sampling from `/proc` | **none** | — |
| `tools/perf/native_wakeup_probe.py` | Wakeup cadence as a frame-pacing proxy, not frame timestamps | **none** | — |
| `tools/prepare_approved_art.py` | Approved artwork installed unchanged and hash-verified | test | — |
| `tools/protected_asset_guard.py` | Owner-approved asset bytes match their SHA-256 and size pins | foundation | PASS |
| `tools/qa/acceptance_bundle.py` | One acceptance run assembled into one record that refuses to overstate | tool: tools/qa/acceptance_run.sh | WARN |
| `tools/qa/acceptance_record.py` | One guest acceptance run written as one JSON record that refuses to overstate its five gates | test | — |
| `tools/qa/acceptance_run.sh` | One guest acceptance run in one fixed order that refuses to skip a step | test | — |
| `tools/qa/bounded_json_io.py` | Bounded symlink-safe JSON readers shared by the offline perf gates | tool: tools/qa/perf_artifact_bundle_gate.py | — |
| `tools/qa/bug_pinning_tests.py` | Classifies assertions that pin a defect; contract-tested, no caller over `tests/` | test | — |
| `tools/qa/canopy_release_gate.py` | Offline release readiness; grants no approval | test | WARN |
| `tools/qa/capture_classic_acceptance.sh` | Acceptance states captured from an already-reachable guest | test | — |
| `tools/qa/click_acceptance.sh` | Every dock tile clicked on a live guest, answering what opened | test | — |
| `tools/qa/ci_cancellation.py` | Attributes a cancelled Actions run to a cause and prices the loss | **none** | — |
| `tools/qa/ci_capacity.py` | Measures what the required-check lanes can absorb, from real run history | **none** | — |
| `tools/qa/claim_matrix.py` | Every registered doc claim still appears at the line it names, bound to an existing test | test | — |
| `tools/qa/claim_refresh.py` | Rewrites a PR body's tested-commit claim to its current head | test | — |
| `tools/qa/classic_build_gate.py` | Classic UCRT64 build evidence bundle is reproducible and complete | tool: tools/build/classic_release_build.py | WARN |
| `tools/qa/classic_ime_facility_probe.py` | Classic input-method states measured through a scripted QPA IME | test | WARN |
| `tools/qa/classic_keyboard_accessibility_gate.py` | Keyboard-only/accessibility gate on compiled Classic Qt offscreen | test | WARN |
| `tools/qa/classic_state_gap_probe.py` | Three Classic shell states the matrix calls missing, measured | test | WARN |
| `tools/qa/classic_startup_measure.py` | Classic startup from process spawn to first presented frame, two clocks | test | — |
| `tools/qa/disk_pressure_fault.py` | Disk-pressure faults reproduce, with a synthetic replay mode | test | — |
| `tools/qa/doctor_preflight.py` | Merge-train preflight: the host doctor plus the read-bound, pin and suite gates | **none** | — |
| `tools/qa/import_surface.py` | Import-surface contracts shared by the module-purity test modules | test | — |
| `tools/qa/fake_gio_evidence_gate.py` | The fake-GIO fixture's evidence is deterministic and honestly labelled | job: classic-launch-fixture | PASS |
| `tools/qa/fake_gio_launch_fixture/run_fixture.sh` | The synthetic fake-GIO launch path, from production sources only | job: `classic-launch-fixture` | — |
| `tools/qa/frame_measure.py` | Two PNG frames measured over one rectangle, repeatably | test | WARN |
| `tools/qa/guest_click_round.sh` | One guest click round that refuses evidence from a shell the desktop gave no browser | test | — |
| `tools/qa/guest_click_sequence.sh` | Every dock tile clicked once at the `Theme.qml`-computed centre, answered in the guest log | test | — |
| `tools/qa/guest_launch.sh` | The built Classic binary launched in the Mint guest one fixed way | test | — |
| `tools/qa/integrator_lock.py` | A stale-safe atomic process lock for long-running tools | test | — |
| `tools/qa/integrator_recovery.py` | A bounded, safe restart of the integrator daemon | test | — |
| `tools/qa/land_step.py` | Exactly one `merge_plan` step executed, or a stale one refused | test | — |
| `tools/qa/launcher_state_probe.py` | The Classic launcher opened, or the claim refused | test | WARN |
| `tools/qa/launcher_rank_probe.py` | Launcher-ranking divergence probe over generated name sets (throwaway spike harness) | **none** | — |
| `tools/qa/linux_resource_probe.py` | Linux `/proc` resource measurement helpers, read-only | test | — |
| `tools/qa/merge_plan.py` | The order a set of pull requests can merge, and why | test | — |
| `tools/qa/merge_train.py` | Parallel-CI, serial-merge train over PR heads | **none** | — |
| `tools/qa/mint_acceptance_gate_type_tests.py` | SUPERSEDED_POINT_IN_TIME: retired in CDX-IMPL-CORE10B; archived evidence preserved | retired (#CDX-IMPL-CORE10B) | retired |
| `tools/qa/mint_guest_preflight_type_tests.py` | SUPERSEDED_POINT_IN_TIME: retired in CDX-IMPL-CORE10B; archived evidence preserved | retired (#CDX-IMPL-CORE10B) | retired |
| `tools/qa/mint_smoke_direct_invocation_tests.py` | SUPERSEDED_POINT_IN_TIME: retired in CDX-IMPL-CORE10B; archived evidence preserved | retired (#CDX-IMPL-CORE10B) | retired |
| `tools/qa/mint_smoke_type_guard_tests.py` | SUPERSEDED_POINT_IN_TIME: retired in CDX-IMPL-CORE10B; archived evidence preserved | retired (#CDX-IMPL-CORE10B) | retired |
| `tools/qa/notification_source.py` | Private fake `org.freedesktop.Notifications` service for QA measurement | test | — |
| `tools/qa/perf_artifact_bundle_gate.py` | A bundle of performance artifacts is complete and consistent | test | WARN |
| `tools/qa/perf_evidence_gate.py` | Qt memory/CPU evidence is well-formed; it never benchmarks | tool: tools/qa/perf_artifact_bundle_gate.py | WARN |
| `tools/qa/perf_snapshot_artifact_validator.py` | A performance snapshot JSON is schema-valid | test | — |
| `tools/qa/perf_snapshot_compare_gate.py` | Two validated snapshots compare within declared bounds | test | WARN |
| `tools/qa/perf_snapshot_digest.py` | A validated snapshot has a content address | test | — |
| `tools/qa/perf_snapshot_digest_verify.py` | A snapshot matches its pinned digest | test | WARN |
| `tools/qa/preview_contracts.py` | Refusal-shape contracts shared by the launch and dock preview test modules | test | — |
| `tools/qa/pin_audit.py` | Every visual and asset pin recomputed with its owning function; 6 kinds, 50 pins | job: pins | PASS |
| `tools/qa/pin_kind.py` | Names each pin's kind and ratchets the bad kinds down one file at a time | test | — |
| `tools/qa/pin_merge_resolve.py` | A pin-table merge conflict resolved by recomputing from the merged bytes | test | — |
| `tools/qa/pin_refresh.py` | A stale pin refreshed as an explicit step, through `pin_audit` rather than a second implementation | test | — |
| `tools/qa/pr_claim_check.py` | A PR body's claims compared with GitHub's view of the same head | foundation | PASS |
| `tools/qa/pr_dependency_gate.py` | Merge order matches a stacked PR snapshot | test | WARN |
| `tools/qa/qml_js_lexer.py` | Small QML/JS reader whose parsed panels the gates execute rather than pattern-match | test | — |
| `tools/qa/read_bounded_callers.py` | Every `readBounded` caller audited against the truncation contract | test | — |
| `tools/qa/reap_notify_buses.py` | Orphaned private `dbus-daemon`s from an interrupted notification-harness run | **none** | — |
| `tools/qa/rust_status_install.sh` | `canopy-status` installed at a documented prefix with an ownership manifest | test | — |
| `tools/qa/size_gate_sweep.py` | Size gates ranked by what they actually protect; contract-tested, no caller over the tree | test | WARN |
| `tools/qa/snapshot_views.py` | View contracts shared by the immutable-snapshot test modules | test | — |
| `tools/qa/stale_base_gate.py` | A PR head is not stale and siblings are covered | test | WARN |
| `tools/qa/startup_report.py` | A captured Classic startup log turned into one bounded gate verdict | test | — |
| `tools/qa/state_matrix.py` | The shell's interactive states enumerated; a covered state names its claimant | tool: tools/qa/state_matrix_verify.py | PASS |
| `tools/qa/state_matrix_verify.py` | The matrix recounted and every claim in `state_claims.json` audited | foundation | PASS |
| `tools/qa/state_triage.py` | Every missing state bucketed as OVER, GAP or FAC, with the rule proved | test | — |
| `tools/qa/structural_balance.py` | Brace and structure balance in QML and C++ source text, in milliseconds | test | — |
| `tools/qa/suite_growth.py` | How many counted statements one change adds, against the suite budget | **none** | — |
| `tools/qa/unfalsifiable_helpers.py` | Equality assertions that cannot fail; contract-tested, no caller over `tests/` | test | — |
| `tools/qa/visual_gate.py` | Two PNG captures compare to one JSON verdict | tool: tools/qa/acceptance_bundle.py | WARN |
| `tools/qa/visual_regression.py` | Screenshots match the visual baseline set | test | — |
| `tools/qa/vm_preflight.py` | VirtualBox guest acceptance preconditions, read-only | test | — |
| `tools/qa/worktree_reclaim.py` | Provably stale worktree registrations reclaimed, one decision per line | test | — |
| `tools/qt_smoke.py` | The compiled host starts offscreen and self-tests | job: `classic-qt` | — |
| `tools/register_classic_preview.py` | A reversible per-user Classic menu entry, including uninstall residual states | job: `classic-user-menu` | — |
| `tools/review_supervisor.py` | Read-only PR/CI supervision; never merges or executes PR code | job: `review-supervisor` | — |
| `tools/run_tests.py` | The complete suite in parallel shards, with one verdict | job: `foundation` | — |
| `tools/session_recovery/probe_readonly.py` | One-shot read-only host-status reader for suspend/resume evidence | **none** | — |
| `tools/shell_packs/roundtrip_harness.py` | A→B→A switching over eight built-in packs with inert presenters | **none** | — |
| `tools/stability/native_soak_report.py` | A native-soak TSV summarised to JSON facts | test | — |
| `tools/stability/native_soak_sampler.py` | A bounded guest-side stability sample set | test | — |
| `tools/stability/run_native_soak.sh` | A bounded host-side native soak run | **none** | — |
| `tools/validate_five_production_icons.py` | Immutable approved sources and the Qt-generated five-icon pack agree | job: classic-qt | PASS |

The 27 rows marked **none** are the honest gap: they are maintained, documented and reviewed, but no job and no test executes them, so nothing in CI would notice if they rotted.

## What is absent

- **No runtime shell host.** `canopy_core.shell_host.ShellHost` is an in-process library exercised by tests, inert presenters and one manual harness (`tools/shell_packs/roundtrip_harness.py`). No compiled entry point calls it, and it does not host QML, own windows or switch a live shell.
- **No notification daemon bridge.** Notification modules compute contracts from host-supplied observations; the compiled shell's `NotificationHostSource` reports `connected()` as false and an empty snapshot, and draws that in `NotificationCenter.qml`. Nothing connects to `org.freedesktop.Notifications`, and Canopy delivers no notification.
- **No installed desktop containment.** No shipped package has a `ContainmentItem` root; the applet metadata declares `PANEL_LAUNCHER_APPLET` and refuses a containment type. An inert, unpinned source-contract slice at `tools/native/templates/containment-main.qml` declares a type-correct `ContainmentItem` root with wallpaper, applet-host, launcher and notification consumer contracts, all source-only and NOT_RUN. No containment is installed, loaded or visually accepted.
- **No session integration with KWin.** Classic calls no KWin API, KWin script or KWin D-Bus interface; its display bridge consumes Qt screen signals only. Window activation is a modelled state, not control of the real window stack.
- **No Shell Pack QML loading.** `canopy_core.registry` is metadata-only discovery. `canopy_features.shellpack` computes parse/prepare/apply/verify/rollback plans but performs no I/O, `canopy_features.shell_packs.switch_transaction` stages bytes and moves one active-pack pointer inside a caller-supplied root, and no caller authenticates a third-party `trust` claim. No pack QML is ever loaded or executed.
- **No automated Plasma 6 guest acceptance in CI.** The native smoke driver exists and is run manually against a guest.
- **No Rust workspace crate in a default product build.** The four workspace crates are tested in CI and linked into no shipped target. `canopy-launch-capi` (outside the workspace) links into `canopy-classic-spike` when `CANOPY_RUST_LAUNCH=ON`, which is ON by default at `prototype/classic/CMakeLists.txt:209`, and `canopy-status` is a separate binary that no target links: `tools/ci/build_status_probe.py` builds it for the wire-contract tests, and `canopy_features/quick_controls/host_status_provider.read_document()` prefers its v2 document when an installed binary answers, falling back to the in-process read when it does not. The host, the registry, the shell-pack modules, the notification contracts, the preference store, the dock persistence layer and the entire Qt/QML presentation remain Python or C++.

## Where to read more

- [QUALITY.md](QUALITY.md): every gate, the pin table, negative controls.
- [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md): Plasma 6 direction and its boundaries.
- [SHELL_PACK_ARCHITECTURE.md](SHELL_PACK_ARCHITECTURE.md): pack contract and the offline checker.
- [HOST_EVENT_CONTRACT.md](HOST_EVENT_CONTRACT.md): event protocols v1 and v2, payload bounds.
- [decisions/ADR-0001-divergent-module-apis.md](decisions/ADR-0001-divergent-module-apis.md): why module APIs diverge.
- [decisions/ADR-0002-shellpack-trust.md](decisions/ADR-0002-shellpack-trust.md): what a pack's `trust` declaration does and does not prove.
- [rust/README.md](../rust/README.md): crate layout and named divergences from Python.
- [tools/native/templates/main.qml](../tools/native/templates/main.qml): the applet and its launch contract.
- [ROADMAP.md](ROADMAP.md): milestone order.
