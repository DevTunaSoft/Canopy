# Quality gates

The shared gates that can fail a Canopy change, what each proves, the pins it
owns, and how to run it alone. Budgets below are limits, not measurements.

## Required checks on a PR

| Context | Workflow | What runs |
|---|---|---|
| `foundation` | `foundation.yml` | `tools/check_foundation.py`, FOSS/NOTICE/SBOM evidence, protected asset pins with negative controls, fault-injection regressions, full `unittest` suite |
| `qt-evidence` | `classic-qt.yml` | CMake build of `prototype/classic`, `tools/ci/run_qt_tests.sh` with `--require-toolchain`, staged icon pack and GIO launch checks |
| `fake-gio-launch-fixture` | `classic-launch-fixture.yml` | the real `SystemAppLauncher` against a deterministic fake GIO shim |

Status checks are strict: the head must contain the current trunk tip, and the
checks must be green at the SHA that merges. The Rust workflow is path-filtered
to `rust/**` and is not a required context for other changes.

## Gate inventory

| Gate | Owner file | Proves | Does not prove |
|---|---|---|---|
| Status a11y and visual pins | `tests/test_classic_status_a11y.py` | five status labels expose rendered text as the accessible name with `Accessible.AlertMessage` (role 8); guarded inputs byte-identical | Qt compile, screen reader, AT-SPI |
| ND-041 settings wiring | `tests/test_nd041_native_settings_controls_wiring.py` | controllers consumed through a fail-closed view gate, no polling or extra service; rendered halves byte-identical | runtime behaviour |
| Protected asset guard | `tools/protected_asset_guard.py` | 12 pinned assets byte-identical, no symlinks, no unexpected members | that any artwork is approved |
| Launch-site inventory | `tests/test_safe_uri_open_gate_matrix.py` | every URI and process launch token in production code is reviewed; the gate precedes GIO; the gate does no I/O | symlink behaviour, real desktop launch |
| Qt execution | `tools/ci/run_qt_tests.sh` | ctest binaries registered and executed with zero skips; SafeUriOpen matrix against real Qt6 | real GIO, Plasma session |
| Acceptance capture | `tools/qa/capture_classic_acceptance.sh` | eight operator-visible states captured from a guest, one PNG each plus a JSON manifest | owner visual approval |
| Rust lane | `.github/workflows/rust.yml` | `cargo test`, `fmt`, `clippy`, and no third-party dependency | desktop behaviour |

## Pins

A pin is a literal digest or count in a test or tool. It fails when the guarded
input changes and prints actual next to expected. Never edit a pin to match your
own change unless the change is intended and reviewed; the PR body names the
pin, its file, the old value and the new value.

| Pin | Owner file | Records | May move when |
|---|---|---|---|
| `BASE_VISUAL_PROJECTION_SHA256` | `tests/test_classic_status_a11y.py` | each of the five Classic QML files with every `Accessible.*` line and the A11Y-ANNOUNCE block removed | an intended, owner-approved visual change to one of those files |
| `RENDERED_VISUAL_SHA256` | `tests/test_nd041_native_settings_controls_wiring.py` | `SettingsPanel.qml` and `QuickControlsOverlay.qml` from the first `visible: opened` line to EOF | the rendered half changes deliberately, with owner approval |
| `PROTECTED_FILES` | `tools/protected_asset_guard.py` | SHA-256 and byte count of 2 wallpapers, 8 owner icon masters, `DockTile.qml`, `Theme.qml` | the owner approves replacement art; both wallpaper copies and the manifest move with it |
| git blob SHA-1 pins | `tests/test_classic_qt_source.py` | the approved manifest, 8 approved icon PNGs and 3 wallpaper copies, read from `HEAD:` | the approved set is replaced as a whole; never regenerate a PNG |
| `REVIEWED_LAUNCH_SITES` | `tests/test_safe_uri_open_gate_matrix.py` | count of each launch token per production file | a launch site is added or removed and the PR names it and why it is safe |
| `channel` | `rust/rust-toolchain.toml` | the Rust compiler version; CI fails when `rustc` differs | a dedicated toolchain bump, with `Cargo.lock` in the same PR |

## Protected assets

Owner-approved and pinned byte for byte: `DockTile.qml`, `Theme.qml`, both
wallpaper copies under `assets/approved/wallpaper/` and `assets/wallpapers/`,
and the eight icon masters in `assets/owner_icons_20261126/icons/` (the 12
`PROTECTED_FILES`). `tests/test_classic_qt_source.py` also pins the approved
manifest, the eight approved PNGs and the three wallpaper copies by git blob
SHA-1 read from `HEAD:`.

The guard never consults a mutable manifest. It compares each file against a
literal pin and rejects wrong bytes, wrong byte counts, symlinks, missing files
and unexpected extra files in the scanned directories. `selftest` mutates
synthetic copies in a temporary directory only. A passing guard says the bytes
are unchanged; it does not approve a replacement. Replacement art, added files
and edits to either manifest need owner approval before merge.

## Run the gates locally

```bash
python tools/check_foundation.py
python -m unittest tests.test_classic_status_a11y
python -m unittest tests.test_nd041_native_settings_controls_wiring
python -m unittest tests.test_safe_uri_open_gate_matrix
python -m unittest tests.test_classic_qt_source
python -m unittest tests.test_protected_asset_guard
python tools/protected_asset_guard.py verify --root .
python tools/protected_asset_guard.py selftest
tools/ci/run_qt_tests.sh --require-toolchain
```

`run_qt_tests.sh` is the same entry point the Qt workflow uses, and needs cmake
and Qt6 on PATH. With
`--no-configure --no-build` it reuses an existing build tree and still fails if a
binary is older than its sources. `--skip-matrix` drops only the SafeUriOpen
behaviour matrix. Exit status is 0 only when every gate actually executed.
Acceptance capture needs a reachable guest, not a local build:
`tools/qa/capture_classic_acceptance.sh --help`.

## Evidence and status

Use `PASS`, `FAIL`, `BLOCKED` or `NOT RUN` per check, with the exact SHA, the
commands, and what was observed. Static and synthetic gates say so; a compiled
offscreen run is not a desktop session, and no test in this tree is owner visual
acceptance. Owner visual review needs real screenshots at 1920x1080, 1200x750
and 760x500.

## Budgets

These are limits under test, not measured results.

- Shell-owned incremental idle PSS at or below 200 MiB on the reference machine,
  excluding the compositor and existing system services.
- Shell-owned average idle CPU at or below 1% of one core over five minutes.
- No continuously busy loop when idle, no mandatory blur or live wallpaper, no
  duplicate compositor or always-on helper.
- Report measurement conditions, exclusions and frame time distribution rather
  than calling an interaction smooth.

The [99-angle reliability matrix](RELIABILITY_99_GATE_AUDIT.md) lists separate
review questions for power failure, QML trust boundaries, accessibility and
packaging. It is a review aid, not a completion score. Release-only conditions
(LacOS immutability, Shell Pack acceptance) live in
[LACOS_IMMUTABLE_ARCHITECTURE.md](LACOS_IMMUTABLE_ARCHITECTURE.md) and
[SHELL_PACK_ARCHITECTURE.md](SHELL_PACK_ARCHITECTURE.md); they apply to public
releases, not to routine integration.

Open PRs, not yet in `a7b6378e`: #853 adds `rust/`, #852 adds the acceptance
script.
