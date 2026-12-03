# Canopy architecture

Canopy is a Linux desktop shell built on KDE Plasma 6 and KWin. This describes the tree at `ef4c3b3d` on `integration/canopy-plasma6-20261127`. Where this text and the tree disagree, the tree and its gates win. Direction is in [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md); gate rules and the pin table are in [QUALITY.md](QUALITY.md).

## Layers and limits

| Layer | May | May not | Enforced by |
|---|---|---|---|
| Pure feature modules (`canopy_features/`, most of 199 modules in 25 domain directories) | Compute deterministic decisions from caller-supplied values; return frozen values; raise typed errors; accept explicit callbacks. | Import Qt, KF6 or QML; read files, environment, clock or network; start processes, threads, timers or polling; observe the desktop; keep unbounded state. | Each module's contract test asserts forbidden imports (for example `tests/test_c100_accessibility_reduced_motion_contract.py`), and `canopy_core.capability_manifest.verify` parses catalog targets with `ast` without importing them. There is no single global purity gate. |
| Executor modules (`canopy_features/installer/`, LacOS domains) | Perform bounded, atomic filesystem transactions under an explicit caller-supplied root; verify bytes before activation; roll back a durable pointer. | Install into a real core; run a command, package manager, service or network client; load UI; observe a session; grant installation permission. | Module contract tests under `tests/`; CI never points them at a real root. |
| Host primitives (`canopy_core/`, 12 modules) | Hold bounded in-process state; version events (protocols v1 and v2); gate ingress by source identity; expose a static capability allowlist; orchestrate a presentation lifecycle in-process; issue host authority. | Import feature modules at startup (they load lazily); import QML, C++ or artwork; observe real desktop events; load pack code; authenticate, sandbox or claim a running shell. | `tests/test_core_*.py`, `canopy_core.capability_manifest.verify`, and the `foundation.yml` unit discovery. |
| Classic Qt host (`prototype/classic/`) | Own the `QGuiApplication` and `QQmlApplicationEngine`; render the Classic composition; launch through GIO behind `--enable-system-apps`; start the file manager and terminal with an argv list; model window activation; capture self-test screenshots. | Start or replace a compositor; run a second shell or plasmashell; install system-wide; claim visual, guest or release acceptance. | `classic-qt.yml` compiles and runs three ctest binaries, checks three screenshot sizes and a 300-second idle sample; `classic-launch-fixture.yml` runs the labelled fake-GIO fixture. |
| Plasma package (`tools/native/build_baseline.py`) | Build a user-scope Plasma/Applet KPackage from source at the pinned commit `ec910d7a` (482 commits behind this snapshot), with the compiled binary, a `PlasmoidItem` panel launcher whose compact and full representations paint the Canopy mark and label and launch that binary once per click, the approved mark, FOSS documents and `SHA256SUMS`; its `install.sh` installs at user scope, applies the approved wallpaper and backs up `plasma-org.kde.plasma.desktop-appletsrc`; it never uses `sudo`. | Change system files; replace the session or login manager; run a second shell; install a containment; claim native or visual acceptance. | `build_baseline.verify_applet_launcher` requires the binary token, the mark token and `engine: "executable"`, requires role `PANEL_LAUNCHER_APPLET`, and refuses a containment type; `tests/test_c100_plasmoid_launcher_contract.py` fails if the applet becomes a placeholder again. No CI job installs the package. |
| Rust crates (`rust/canopy-core`) | Provide pure decision kernels, `uri_gate` and `path_jail`, that port Python contracts; build from `std` alone; forbid `unsafe`. | Perform I/O; take a third-party dependency; link into the Classic build or the package; observe a session. | `rust.yml` pins the toolchain, asserts an empty dependency tree, then runs `fmt`, `clippy -D warnings`, `test` and doc tests; it triggers on `rust/**`. |
| QA tools (`tools/qa/`) | Read bounded evidence records; recompute digests; emit fixed tokens; refuse on the first failure. | Build, launch, contact the network, approve or merge, or trust a self-reported `release_ready`. | Their contract tests (`tests/test_*gate*.py`) run in `foundation.yml`; `classic-launch-fixture.yml` invokes the fake-GIO gate. |

Not every file under `canopy_features/` is pure policy. The executor row is the main exception, and a few launcher and catalog modules read caller-supplied paths while remaining offline. The capability catalog is a fixed allowlist, and `capability_manifest.verify` rejects any entry that resolves to a visual target.

## The contract boundary

The boundary is one-directional. A pure module never learns where its inputs came from: it receives values and returns immutable decisions. Host code owns authority.

- `canopy_core.window_focus_adapter.issue_host_authority()` mints an opaque `HostAuthority`; only host code can construct an adapter. Each request is single-use, bookkeeping is bounded, and a decision is advisory. The policy module loads on first use, not at startup.
- `canopy_core.event_trust.EventTrustBoundary` admits only pre-granted source identities, refuses oversized or malformed events with fixed tokens, and releases frozen records only on an explicit `drain()`.
- `canopy_core.shell_host.ShellHost` switches trusted `Presentation` adapters through prepare, activate, deactivate and dispose with a bounded audit record. It never imports pack metadata.
- `canopy_core.capabilities` is a static allowlist of tested callables. `capability_manifest.verify` parses target files, rejects visual targets and unsafe paths, and never imports or executes feature code.

Data flow: host source, trust gate, bounded queue, adapter, pure decision, host applies or refuses.

## House rules

- **No shell.** No Python policy module and no Rust kernel starts a process. The Qt host starts programs without a shell: GIO for applications, `QProcess::startDetached` with an argv list for the file manager and terminal. The single shell-mediated path is the applet: Plasma5Support's executable engine execs through `/bin/sh -c`. It receives one absolute path, no arguments and no substitutions, so no caller text reaches the shell. The template header states this exception rather than claiming a rule it does not keep.
- **No caller string.** The applet resolves its program from its own file location and validates it against `/^\/[A-Za-z0-9._\/-]+$/`. The capability catalog is a fixed allowlist. QML that loses the fixed binary token fails the package gate.
- **Bounded reads.** Event payloads carry at most 8 keys with values of 512 bytes or less; a Shell Pack manifest is capped at 16 KiB and an entrypoint at 1 MiB; a URI is capped at 4096 bytes; protected files carry pinned byte counts. Oversize input is a refusal, not a truncation.
- **Fail closed.** An unknown source, malformed event, wrong byte or missing file is a refusal, never a default allow. Refusals use stable tokens instead of echoing caller text.

## Pins

A pin is a literal digest or count in a test or tool. It fails when the guarded input changes and prints actual next to expected. No agent edits a pin to match its own change; a pin moves only under the approval named below, and the move records the old and the new value.

| Pin | Owner file | Records | May move when |
|---|---|---|---|
| `BASE_VISUAL_PROJECTION_SHA256` | `tests/test_classic_status_a11y.py` | Each of the five Classic QML files with every `Accessible.*` line and the A11Y-ANNOUNCE block removed | An intended, owner-approved visual change to one of those files |
| `RENDERED_VISUAL_SHA256` | `tests/test_nd041_native_settings_controls_wiring.py` | `SettingsPanel.qml` and `QuickControlsOverlay.qml` from the first `visible: opened` line to EOF | The rendered half changes deliberately, with owner approval |
| `PROTECTED_FILES` | `tools/protected_asset_guard.py` | SHA-256 and byte count of 12 files: both wallpaper copies, the eight owner icon masters, `DockTile.qml`, `Theme.qml` | The owner approves replacement art; both wallpaper copies and the manifest move with it |
| git blob SHA-1 pins | `tests/test_classic_qt_source.py` | The approved manifest, eight approved icon PNGs and three wallpaper copies, read from `HEAD:` | The approved set is replaced as a whole; never regenerate a PNG |

The two visual pins measure different halves. The projection strips accessibility lines so a nonvisual a11y edit does not move it. The rendered pin starts at `visible: opened`, so hidden scaffolding is outside it. Protected assets pin bytes on disk; blob pins pin committed git identity.

## What is absent

- **No runtime shell host.** `canopy_core.shell_host.ShellHost` is an in-process library exercised by tests and inert presenters. No compiled entry point calls it, and it does not host QML, own windows or switch a live shell.
- **No notification daemon bridge.** Notification modules compute contracts from host-supplied observations. Nothing connects to `org.freedesktop.Notifications`, and Canopy delivers no notification.
- **No desktop containment.** No package has a `ContainmentItem` root. The applet metadata declares `PANEL_LAUNCHER_APPLET` and refuses a containment type.
- **No session integration with KWin.** Classic calls no KWin API, KWin script or KWin D-Bus interface. Window activation is a modelled state, not control of the real window stack.
- **No third-party Shell Pack loading.** The registry is metadata-only and `tools/check_shell_pack.py` validates manifests without executing pack code.
- **No automated Plasma 6 guest acceptance in CI.** The native smoke driver exists and is run manually against a guest.
- **No Rust in the product.** The crate is tested in CI and linked into no target.

## Where to read more

- [QUALITY.md](QUALITY.md): every gate, the pin table, negative controls.
- [PLASMA6_PIVOT.md](PLASMA6_PIVOT.md): Plasma 6 direction and its boundaries.
- [SHELL_PACK_ARCHITECTURE.md](SHELL_PACK_ARCHITECTURE.md): pack contract and the offline checker.
- [HOST_EVENT_CONTRACT.md](HOST_EVENT_CONTRACT.md): event protocols v1 and v2, payload bounds.
- [decisions/ADR-0001-divergent-module-apis.md](decisions/ADR-0001-divergent-module-apis.md): why module APIs diverge.
- [rust/README.md](../rust/README.md): crate layout and named divergences from Python.
- [tools/native/templates/main.qml](../tools/native/templates/main.qml): the applet and its launch contract.
- [ROADMAP.md](ROADMAP.md): milestone order.

README and roadmap corrections are in PR #873, open at this branch point, not merged. `ROADMAP.md` and `PLASMA6_PIVOT.md` still say the applet representation is empty; the applet, its template and its gate say otherwise.
