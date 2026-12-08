# Canopy

**The Familiar Feel. The Freedom of Linux.**

Canopy is a desktop shell prototype for KDE Plasma 6. A Qt 6/QML application
draws a Classic, macOS-familiar desktop: dock, top bar, launcher, Files window,
quick controls, notification centre and settings. A user-scope Plasma applet
package installs into a panel. Inside a Plasma 6 session, plasmashell and KWin
keep ownership of the desktop; Canopy runs as a normal client window.

This tree is trunk `integration/canopy-plasma6-20261127` at `ace56191`. It is a
prototype: no release, visual approval or guest acceptance is claimed.

## What runs today

Classic Qt application (`prototype/classic`):

- A dock of app tiles, a top bar with a live minute-accurate clock, a
  searchable launcher (`Ctrl+Space`), a Files preview window, quick controls,
  a notification centre and a settings panel.
- Real host work behind explicit flags: GIO launch of a fixed desktop-entry
  allowlist (`--enable-system-apps`), file-manager and terminal probes over
  `PATH` with no process while probing, a single-instance guard, and an opt-in
  native host-event source (`--native-host-events`).
- A launcher catalogue read from one bounded snapshot (`--launcher-catalog`).
  `canopy_features/launcher/native_catalog_producer.py` builds it from one
  explicit `XDG_DATA_HOME/applications` directory; the app never walks XDG.
- Menus where every entry acts or says why it cannot (#848), one focus owner
  per overlay with explicit Escape precedence (#856), and quick-control rows
  backed by read-only host status (#857).

Plasma applet (`tools/native/build_baseline.py`) packages
`org.kde.plasma.canopyclassic` with the compiled binary. Its compact and full
representations paint the Canopy mark and label and start the packaged binary
once per click, through one absolute path token with no arguments (#864). It is
a panel launcher, not a containment: the package declares
`PANEL_LAUNCHER_APPLET` and `build_baseline.py:284` refuses a metadata key that
claims a containment type.

Python: `canopy_core/` holds in-process host primitives (bounded event queue,
trust boundary, capability allowlist, ShellHost lifecycle, focus adapter);
`canopy_features/` holds 222 feature modules in 27 packages. Rust: `rust/` is a
four-member workspace — `canopy-core` (`uri_gate`, `path_jail`),
`canopy-contracts` (focus order, pinned items, running indicators),
`canopy-evidence` and `canopy-shellpack` — plus `canopy-launch` with its C face,
and `canopy-status`, a standalone host-status binary. Nothing links Rust into a
default build: `-DCANOPY_RUST_LAUNCH=ON` is what links the launch table into the
Classic host.

## Build and run

Prerequisites: Linux, CMake 3.21+, a C++17 compiler, Qt 6.4+ with Quick and
Quick Controls 2. GIO is optional, only for `--enable-system-apps`.

```sh
cmake -S prototype/classic -B build/classic -DCMAKE_BUILD_TYPE=Release
cmake --build build/classic --parallel 2
./build/classic/canopy-classic-spike
```

Approved-art mode validates eight pinned PNG hashes before rendering:

```sh
./build/classic/canopy-classic-spike \
  --approved-art-dir /absolute/path/to/approved-art \
  --self-test-approved --self-test-size 1200x750 \
  --self-test-screenshot /absolute/path/classic.png
```

The applet package is built on a Linux guest from a pinned source tree. The
builder pins `ec910d7a`, packages that commit, and does not install or launch.

```sh
python3 tools/native/build_baseline.py \
  --source /home/canopy/native_build_baseline/source \
  --out /home/canopy/native_build_baseline/out
```

## Tests and gates

One command is the whole `foundation` verdict: shape checks, FOSS evidence,
asset pins and the full unittest suite, run through `tools/run_tests.py`'s
shards. It prints `PASS` only when every one of those passed, and prints the
suite's wall time and the shard count it used. `--shape-only` prints
`SHAPE PASS (suite not run)` and is not a green verdict, never a merge
argument.

```sh
python tools/check_foundation.py                    # ~11 min: the whole verdict
python tools/check_foundation.py --shape-only       # seconds: shape only, not a verdict
python tools/run_tests.py                           # the suite alone, sharded
python tools/protected_asset_guard.py verify --root .
python tools/protected_asset_guard.py selftest
tools/ci/run_qt_tests.sh --require-toolchain

cd rust
cargo test
cargo fmt --all --check
cargo clippy --all-targets -- -D warnings
```

`python tools/run_tests.py` runs the complete Python suite — the same
discovery, modules and test ids as `python -m unittest discover -s tests`,
which stays the reference implementation — in parallel shards with a single
verdict. It fails closed on a shard that dies or times out. Use
`--jobs 1` for a serial rerun and see
[docs/TEST_RUNNER.md](docs/TEST_RUNNER.md) for the shard rules and the
modules that must stay serial.

The gate is fast, not weaker. `PASS` still requires the suite to have run and
every discovered test id to be accounted for; a shard with no verdict, a
timed-out shard and a count shortfall each fail it by name. Because the serial
modules use machine-wide resources (a fixed temp path, a bound port, the git
state), the gate holds the merge train's lock
(`tools/qa/integrator_lock.py`) and refuses to start beside another gate,
naming the holder. The gate still names any unit on its load-sensitive list and
reports a `LOAD_SENSITIVE` result as neither a pass nor a product failure; that
list is empty, because the two modules and one class fixture that used to change
outcome with host load now wait for a child's exit or output under a stated
deadline instead of a fixed timeout.

CI contexts: `foundation.yml` (contract, FOSS evidence, asset pins, full
unittest suite), `classic-qt.yml` (CMake build, compiled Qt tests, screenshots),
`classic-launch-fixture.yml`, `classic-user-menu.yml`, and `rust.yml`.

Acceptance capture needs an SSH-reachable guest; see
[the acceptance how-to](docs/evidence/ACCEPTANCE_HOWTO.md).

```sh
tools/qa/capture_classic_acceptance.sh --workdir /home/canopy/canopy-native
tools/qa/visual_regression.py verify --shots DIR --baselines tools/qa/visual_baselines
```

## Honest limits

- Classic is a standalone `ApplicationWindow`, not a containment. It is not a
  shell, which is issue #107.
- The applet is a panel launcher, not a containment: it starts the packaged
  binary as a separate window whose parent is plasmashell. It does not draw the
  dock, and plasmashell rejects any non-`PlasmoidItem` root as a containment.
- Notifications have no daemon bridge. There is no D-Bus or
  `org.freedesktop.Notifications` call and no socket; the centre opens to an
  explicit unavailable state. Only a trusted host source can supply rows.
- Quick controls are read-only: they show host status and change nothing.
- The Shell Pack loader (#861) is a pure decision engine. No pack runtime is
  wired, no third-party QML runs, and no in-session switch exists.
- No native guest acceptance runs in CI; Ubuntu/Xvfb plus unit tests are not visual approval.
- Resource targets (under 100 MiB idle PSS, 0.1% idle CPU) are targets, not measurements.
- LacOS is a planned immutable distribution, not an available OS release.

Read next: [architecture](docs/ARCHITECTURE.md), [roadmap](docs/ROADMAP.md),
[quality gates](docs/QUALITY.md), [Plasma 6 pivot](docs/PLASMA6_PIVOT.md),
[Rust lane](rust/README.md), [contributing](CONTRIBUTING.md).
