# Canopy architecture

Canopy is a Linux desktop shell built on KDE Plasma 6 and KWin. This document describes the tree at `a7b6378e` on `integration/canopy-plasma6-20261127`. Pure policy modules, in-process host primitives, a Classic Qt application and a Plasma package builder exist. The Classic experience is not a shell yet: it runs as a standalone window, and the Plasma package does not present it. Direction is in [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md); evidence rules are in [QUALITY.md](QUALITY.md).

## What exists

| Part | Location | State |
|---|---|---|
| Host primitives | `canopy_core/` | In-process, metadata and lifecycle only: bounded event queue (protocol v1), host event bus (protocol v2), ingress trust gate, static capability catalog with an import-free AST audit, metadata-only Shell Pack registry, in-process presentation lifecycle (`ShellHost`) and a read-only focus adapter. No Qt, no process launch, no network and no desktop observation. Filesystem access is limited to bounded metadata reads and local starter creation. |
| Feature modules | `canopy_features/` | 195 Python modules in 24 domain packages, plus package and test support. Domains cover the shell (launcher, dock, windows, apps, notifications, quick_controls, settings, accessibility, performance, reliability, security, shell_packs), installation and LacOS policy (installer, atomic_updates, backup_recovery, immutable_install, app_isolation, software_center, software_sources, source_health), and a legacy `mint` domain. Four port batches landed 37 modules: 36 feature modules and the bounded event queue (#834, #835, #838, #846). Most are pure policy; the installer modules in those batches perform bounded, caller-rooted filesystem work. |
| Classic Qt app | `prototype/classic/` | Qt 6 QML `ApplicationWindow` with C++ backends: launcher model, window activation state, GIO app launching behind `--enable-system-apps`, safe URI open, file manager and terminal probes, single-instance guard, and a native host event source behind `--native-host-events`. Builds with CMake and Ninja; three QTest binaries. |
| Plasma package | `tools/native/build_baseline.py` | Compiles the Classic target and stages a user-scope Plasma/Applet KPackage `org.kde.plasma.canopyclassic` with the binary, approved assets, FOSS documents and `SHA256SUMS`. Verifies a pinned source identity and a byte-identical rebuild. It builds only the pinned classic baseline commit `ec910d7a`; the pin must advance before it can package this trunk. It does not install or launch. |
| Tests | `tests/` | 445 test modules using the Python standard library `unittest`. |

## Layers and limits

| Layer | May | May not |
|---|---|---|
| Pure policy modules | Compute deterministic decisions from caller-supplied values; return frozen values; raise typed errors; accept explicit callbacks. | Import Qt, KF6 or QML; read files, environment, clock or network; start processes, threads, timers or polling; observe the desktop; keep unbounded state. |
| Executor modules (installer and LacOS domains) | Perform bounded, atomic filesystem transactions under an explicit caller-supplied root; verify bytes before activation; roll back a durable pointer. | Install into a real core; run a command, package manager, service or network client; load UI; observe a session; grant installation permission. |
| Host primitives (`canopy_core/`) | Hold bounded in-process state; version events; gate ingress by source identity; expose a static capability allowlist; orchestrate a trusted presentation lifecycle in-process; issue host authority. | Import feature modules at startup (they load lazily); import QML, C++ or artwork; observe real desktop events; load pack code; authenticate, sandbox or claim a running shell. |
| Qt host (`prototype/classic/`) | Own the `QGuiApplication` and `QQmlApplicationEngine`; render the Classic composition; launch through GIO only behind explicit flags; activate windows; capture self-test screenshots. | Start or replace a compositor; run a second shell or plasmashell; install system-wide; claim visual, guest or release acceptance. |
| Plasma package (`tools/native/`) | Install a user-scope applet; pin binary and asset identity; apply the approved wallpaper through Plasma tools; back up `plasma-org.kde.plasma.desktop-appletsrc`. | Replace the session or login manager; launch a second shell; present the Classic UI, because the applet representation is empty today; claim native acceptance. |

Not every file under `canopy_features/` is a pure policy module. The executor row is the main exception; a few launcher and catalog modules also read caller-supplied paths while remaining offline. The capability catalog is a fixed allowlist, and `capability_manifest.verify` rejects any entry that resolves to a visual target.

## The contract boundary

The boundary is one-directional. A pure module never learns where its inputs came from: it receives values and returns immutable decisions. Host code owns authority.

- `canopy_core.window_focus_adapter.issue_host_authority()` mints an opaque `HostAuthority`; only host code can construct an adapter. Each request is single-use, bookkeeping is bounded, and a decision is advisory. The policy module is imported on first use, not at startup.
- `canopy_core.event_trust.EventTrustBoundary` admits only pre-granted source identities, refuses oversized or malformed events with fixed tokens, and releases frozen records only on an explicit `drain()`.
- `canopy_core.shell_host.ShellHost` switches trusted `Presentation` adapters through prepare, activate, deactivate and dispose with a bounded audit record. It never imports pack metadata.
- `canopy_core.capabilities` is a static allowlist of tested callables. `canopy_core.capability_manifest.verify` parses target files with `ast`, rejects visual targets and unsafe paths, and never imports or executes feature code.

Data flow: host source, trust gate, bounded queue, adapter, pure decision, host applies or refuses. No pure module reaches the OS, and no adapter reports a decision it did not receive.

## Pins and protected assets

The owner-approved visual identity is byte-frozen, and a build names exact source and asset bytes.

- `tools/protected_asset_guard.py` holds literal SHA-256 pins for both copies of the approved alpine-lake wallpaper, the eight owner icon masters, `DockTile.qml` and `Theme.qml`. Missing files, symlinks, wrong bytes and unexpected extra files fail closed. `selftest` mutates synthetic copies in a temporary directory only.
- `prototype/classic/assets/approved/manifest.json` pins the eight icons and the wave reference.
- `tools/native/build_baseline.py` re-checks the approved wallpaper, the eight icon pins, the legacy wave and four FOSS documents; verifies `SOURCE_ID.json` commit, tree and per-file hashes against git; and confirms a second packaging is byte-identical.
- `docs/authority/MANIFEST.sha256` pins the controlling Rev3 directive and is checked by `tools/check_authority_manifest.py`.

The system exists so that no agent can silently redesign, recolor, recompress or substitute artwork to satisfy a gate; so that a build names exact source and asset content; and so that content identity stays separate from approval.

## Gates that run in CI

| Workflow | Runs | Does not establish |
|---|---|---|
| `foundation.yml` | `check_foundation.py` (required files, tagline, local links), `check_foss_evidence.py` plus its test, `protected_asset_guard.py verify` and `selftest`, fault-injection regressions, full `unittest` discovery. | Runtime, visual or guest acceptance. |
| `classic-qt.yml` | CMake configure and compile on Ubuntu 24.04 with Qt 6; `tools/ci/run_qt_tests.sh --require-toolchain`, whose ctest run executes `canopy-safe-uri-open-test` and `canopy_single_instance_guard` and whose SafeUriOpen matrix runs 24 compiled cases with zero skips; v3 five-icon pack staging and five-dock gates; headless smoke; three screenshots at fixed sizes; frozen-icon identity; 300-second synthetic idle sample. | Native Plasma 6 guest acceptance or owner visual approval. |
| `classic-launch-fixture.yml` | Fake-GIO synthetic fixture: six launch mappings and five refusal paths, labelled synthetic. | Real GIO, a desktop session or an application launch. |
| `classic-user-menu.yml` | Desktop-entry install, validation and uninstall, plus modified-file preservation; path-filtered. | Any running application. |
| `review-supervisor.yml` | Read-only PR health report on a schedule. | Writes, approvals or merges. |

## Not implemented

- Classic is a standalone `ApplicationWindow`. The Plasma package installs an applet whose `compactRepresentation` and `fullRepresentation` are empty, and no script launches `contents/bin/canopy-classic-spike`. The experience is not a shell, which is issue #107.
- No third-party Shell Pack code is loaded. The registry is metadata-only and the switch coordinator is an in-process prototype.
- No Rust code exists. The Rust core crate is the first step of the roadmap's Rust lane.
- No automated Plasma 6 guest acceptance runs in CI.
