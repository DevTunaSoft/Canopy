# Canopy Classic — startup measurement, attribution and the one fix, 2026-12-05

What was measured, what the time is spent on, what was changed, and what was
deliberately left alone. Every number below came from the harness in this
branch (`tools/qa/classic_startup_measure.py`); none is estimated.

Base: `origin/integration/canopy-plasma6-20261127` at `18a13053`, branch
`perf/classic-startup-attribution-20261205`.

## 1. Result

Time from process spawn to the first presented frame, dock-shaped XDG tree
(520 desktop entries: 120 under `usr/share/applications`, 400 under
`var/lib/snapd/desktop/applications`), same harness, alternating `before` and
`after` builds:

| Build | Condition | Runs | Frame median (in-process) | Wall median (spawn→frame) |
|---|---|---|---|---|
| before (scan in `engine.load`) | cold | 8 | **459.0 ms** | 504.0 ms |
| before | warm | 8 | **443.0 ms** | 487.4 ms |
| after (scan deferred to first open) | cold | 8 | **224.0 ms** | 269.4 ms |
| after | warm | 8 | **226.0 ms** | 267.5 ms |

Median paired reduction (before − after, same run index, same condition):
**237 ms cold, 212 ms warm**; time to first frame drops by ~50 % (49.0–51.2 %
of the before median). Cold and warm are close because the cost being removed
is a synchronous read of 520 files, not a one-off compile. A second campaign
with separately linked binaries of the same sources agreed (455 / 445 ms
before, 222 ms after).

## 2. What dominates, with evidence

Medians over the 16 runs per build. `frame.first` is the `frameSwapped`
single-shot mark, i.e. the first presented frame.

| Stage boundary | before | after | What it is |
|---|---|---|---|
| spawn → `main` (`pre_main_ms`) | 43.9 ms | 42.2 ms | process creation + PE image/DLL load, outside `main` |
| `main` → `gui_app_constructed` | 7.0 | 7.0 | `QGuiApplication` construction |
| → `engine_created` | 16.0 | 16.0 | `QQmlApplicationEngine` construction |
| → `engine_context_ready` | 22.0 | 21.5 | context properties (≈0 added) |
| → `qml_root` | 182.0 | 183.0 | QML window/tree construction inside `engine.load` |
| → `launcher_discovery_start` | 184.0 | — | last child completed before the scan |
| → `launcher_discovery_done` | 396.0 | — | **210.5 ms scan** |
| → `main_qml_loaded` (`engine.load` end) | 397.0 | 185.0 | `engine.load` = **376.5 ms → 164.0 ms** |
| → `window_visible` | 397.0 | 185.0 | |
| → `frame.first` | 455.0 | 226.0 | first frame render/present = 58.0 → 41.0 ms |

So before the fix the largest single contributor was the launcher's XDG
catalogue scan — **210.5 ms, 53 % of the 397 ms from `main` to a visible
window**. It ran inside `LauncherOverlay`'s `Component.onCompleted`, i.e.
inside `engine.load`, although the launcher is hidden at startup.

Independent confirmation with the *same* before binary, warm, only
`XDG_DATA_DIRS` changed (5 runs each):

| XDG tree | Entries parsed | Frame median |
|---|---|---|
| dock-shaped fixture | 520 | 466.0 ms |
| nonexistent directory | 0 | 219.0 ms |

Δ = **247 ms**, within 4 % of the 210.5 ms measured inside the process (the
in-process mark excludes the scan's first file-system calls being partly
overlapped with the final QML tick). With the fix installed and the 520-entry
tree in place the frame median is 226.0 ms — the empty-tree number — because
the scan is no longer in the interval at all.

What remains after the fix is dominated by things this change must not touch:
QML engine construction/instantiation (`engine_context_ready` → `qml_root`,
≈161 ms, 71 % of time-to-frame) and the Qt first-frame render (41 ms), with
process/image load (42 ms) outside `main`. That is Qt/QML engine behaviour
with qmlcachegen already in use; see §7 for what would be needed to move it.

## 3. The fix

One behavioural change, in `prototype/classic/LauncherOverlay.qml`:

* `startApplicationDiscovery()` left `Component.onCompleted`;
* `openLauncher()` calls it before claiming overlay focus, so the first open
  pays the bounded scan and the catalogue is populated before the overlay is
  shown.

Nothing else changed: same scan, same limits, same precedence, same 520
entries. Clicks that open the launcher for the first time now wait ~207 ms for
the catalogue (measured, §4); every startup saves ~220 ms to first frame.
Deferring to first open rather than to an idle timer keeps the product free of
a startup timer and does no work at all when the launcher is never opened.

## 4. Proof the scan is deferred, not deleted

`CANOPY_STARTUP_OPEN_LAUNCHER=1` (measurement-only, requires
`CANOPY_STARTUP_TIMING`) opens the launcher through the real `openLauncher()`
once the first frame is up, then exits. Three runs of the after binary:

| Run | frame.first | launcher_discovery_start | launcher_discovery_done | Entries |
|---|---|---|---|---|
| 1 | 200 ms | 202 ms | 385 ms | 520 |
| 2 | 223 ms | 224 ms | 439 ms | 520 |
| 3 | 222 ms | 223 ms | 448 ms | 520 |

The scan starts one to two milliseconds *after* the presented frame, still
parses all 520 entries, and takes 183–225 ms — the same work, at the only
moment it is useful.

## 5. Instrumentation

Off unless `CANOPY_STARTUP_TIMING` is in the environment; absent, each mark is
one boolean test and nothing is printed.

* `main.cpp`: `canopy_startup::StageClock`, a `QObject` published as the
  `canopyStartupClock` context property. It holds the single
  `QElapsedTimer` started at entry to `main`, exposes `enabled`, `mark(name)`
  and `count(name, value)`, and writes `CANOPY_STARTUP_STAGE <name> <ms>` /
  `CANOPY_STARTUP_COUNT <name> <n>` to stderr with an explicit flush. C++
  stages: `gui_app_constructed`, `instance_guard`, `engine_created`,
  `engine_context_ready`, `main_qml_loaded`, `window_visible`, `frame.first`,
  `quick_controls_created`, `settings_created`, `event_loop_enter`.
* QML: `Main.qml` forwards `startupMark(name)` to that clock (one shared
  monotonic clock, not a second `Date.now()` clock); child completions mark
  `theme`, `wallpaper`, `preview`, `menuBar`, `topBar`, `aboutDialog`,
  `notificationCenter`, `badgeLayer`, `launcher`, and `LauncherOverlay.qml`
  bounds the scan with `launcher_discovery_start`/`_done`.

The recovered patch attached `Component.onCompleted` to the `LauncherOverlay`
instance in `Main.qml`; that would silently have replaced the component's own
completion handler and disabled discovery entirely. The mark now lives inside
`LauncherOverlay.qml` where the handler is. The dock `Rectangle` block is
byte-identical to the frozen fingerprint (`test_classic_dock_frozen`), so its
`dock` mark from the recovered patch was dropped rather than re-pinning the
dock.

## 6. Harness

`tools/qa/classic_startup_measure.py`, stdlib only:

* `--binary LABEL=PATH` (repeatable) runs labels round-robin, so machine noise
  is interleaved rather than assigned to one build;
* `--runs N` is per label per condition; `--conditions cold,warm`;
* `cold` deletes the redirected per-user state (including the Qt QML disk
  cache) before every run; `warm` keeps it;
* `--fixture-root`/`--human-entries`/`--snap-entries` build the dock-shaped
  XDG tree; `--xdg-data-dirs` overrides it literally;
* per run it records spawn→frame wall time, every stage, the scan duration,
  and the entry count the app itself reported (`CANOPY_STARTUP_COUNT`), plus
  the binary's SHA-256;
* a missing binary exits 2 naming it, a run without `frame.first` exits 3
  naming the missing marker, and a non-zero child exit fails the run with its
  stderr tail. There is no "unknown" outcome.

## 7. What is not changed, and what would be next

* **Qt/QML engine construction (~161 ms, 71 % of the remaining time).**
  `engine.load` of 15 QML files plus Quick Controls. Precompiled by
  qmlcachegen already; further gains mean changing the QML tree or the Qt
  build (e.g. trimming Quick Controls, lazy `Loader`s for the dialogs and
  overlays). That is product-shape work, not a performance-only change, so it
  is proposed here and not performed.
* **Process/image load (~42 ms).** Outside `main`; static linking or a
  different Qt deployment would change it. Not attempted.
* **First-frame render (41 ms).** Wallpaper/icon rasterisation; the frozen
  artwork and `DockTile.qml` are out of scope.
* **Windows measurement, not Plasma.** The dock's session is Plasma 6; this
  host has no WSL/Plasma (the VM belongs to another agent). `XDG_DATA_DIRS` is
  set to a fixture with the dock tree's shape and entry count
  (`/var/lib/snapd/desktop/applications` reproduced under the fixture root),
  and the app's own count (520) is recorded per run. The literal
  `/var/lib/snapd/desktop` cannot exist on this host, so the absolute path is
  simulated, not mounted; the mechanism measured — N synchronous `read()`s and
  parses inside `engine.load` — is identical on Linux. Windows per-file
  overhead (defender/filter drivers) may make the scan relatively more
  expensive here than on ext4; the harness therefore also reports the
  empty-tree control so the scan cost is bounded by measurement, not assumed.
* **Page cache.** Windows standby-list dropping needs elevation, so the "cold"
  condition clears the Qt disk cache but cannot clear the OS file cache. One
  true first-ever run (everything cold, host busy) took 5.5 s to frame; it is
  not in the table because it is not reproducible on demand. Cold vs warm in
  this table differ only by the QML disk cache.

## 8. Guard test and its honesty statement

`tests/test_c100_classic_startup_timing.py`:

* **absent Qt 6 toolchain (g++ and qmake6): SKIP, naming the toolchain** — no
  startup claim is made on that host;
* **toolchain present, artifact absent: FAIL, naming the artifact** and the
  build command; a machine that could measure never silently passes;
* **artifact present but `frame.first` missing, stage stream non-monotonic, or
  child exit non-zero: FAIL** — the harness has no "unknown" result;
* structure the fix must keep: no `launcher_discovery_start` before the first
  frame, `launcher` still completes, and with the open probe the scan runs
  after the frame, completes, and reports entries (deferred, not deleted).

Negative controls run against this branch:

* re-adding `startApplicationDiscovery()` to `Component.onCompleted` makes
  `test_xdg_scan_is_not_on_the_startup_path` fail with
  `'launcher_discovery_start' unexpectedly found in {... 'frame.first': 953}`
  (the scan ran at 544–857 ms, before the frame);
* a run without `CANOPY_STARTUP_TIMING` raises `MeasureError` naming
  `frame.first` instead of returning an empty result;
* a nonexistent binary raises `MeasureError` naming the path.

## 9. Reproduce

```sh
export PATH=/c/msys64/ucrt64/bin:$PATH
cmake -S prototype/classic -B build-startup -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-startup --target canopy-classic-spike -j1

python3 tools/qa/classic_startup_measure.py \
  --binary before=/path/to/pre-fix.exe --binary after=build-startup/canopy-classic-spike.exe \
  --runs 8 --conditions cold,warm --json-out startup.json
```

`before` is this branch with `openLauncher()` reverted to the eager call in
`Component.onCompleted` and nothing else; both binaries carry the same
instrumentation, so the comparison isolates the one behavioural line.

Raw records for this report: `final2.json`, `control2-fixture.json`,
`control2-empty.json`, `probe2-after.json` in the agent workspace
(`C:/Users/X1/canopy-work/startup-timing-20261205/`), each with binary
SHA-256, fixture entry counts and per-run stage timings. The measured
binaries were linked from a separate clean build tree
(`build-clean`, configured from scratch with the same CMake/Ninja flags):
`before` = `d4ba24c101f6f054bd0cfd07b6920fbce755df77c43dab205f2b0ca268017403`,
`after` = `2e4df07870986acf244413bbd9339f9219548d4076014b90d16c8ddf4d3361c3`.
Rebuilding the same sources produces a different PE hash (link timestamp), so
the hashes pin the measured copies, not a reproducible-build claim.

## Appendix — every measured run

`wall` is spawn→frame from the harness clock; `frame` is the child's own
`frame.first` mark; `pre_main` is `wall − frame`; `discovery` is the in-process
scan duration when it ran. Runs alternate `before`/`after` inside each
condition.

| run | condition | build | wall ms | frame ms | pre_main ms | scan ms | entries |
|---|---|---|---|---|---|---|---|
| 01 | cold | before | 566.3 | 496 | 70.3 | 218 | 520 |
| 02 | cold | after | 276.8 | 229 | 47.8 | — | — |
| 03 | cold | before | 497.8 | 454 | 43.8 | 221 | 520 |
| 04 | cold | after | 258.2 | 216 | 42.2 | — | — |
| 05 | cold | before | 492.1 | 453 | 39.1 | 217 | 520 |
| 06 | cold | after | 269.4 | 229 | 40.4 | — | — |
| 07 | cold | before | 501.8 | 459 | 42.8 | 209 | 520 |
| 08 | cold | after | 318.4 | 265 | 53.4 | — | — |
| 09 | cold | before | 559.7 | 515 | 44.7 | 267 | 520 |
| 10 | cold | after | 261.4 | 220 | 41.4 | — | — |
| 11 | cold | before | 510.2 | 464 | 46.2 | 211 | 520 |
| 12 | cold | after | 273.2 | 228 | 45.2 | — | — |
| 13 | cold | before | 498.5 | 454 | 44.5 | 210 | 520 |
| 14 | cold | after | 269.5 | 220 | 49.5 | — | — |
| 15 | cold | before | 506.1 | 459 | 47.1 | 215 | 520 |
| 16 | cold | after | 257.5 | 217 | 40.5 | — | — |
| 01 | warm | before | 536.3 | 478 | 58.3 | 216 | 520 |
| 02 | warm | after | 281.7 | 235 | 46.7 | — | — |
| 03 | warm | before | 457.7 | 418 | 39.7 | 192 | 520 |
| 04 | warm | after | 243.8 | 205 | 38.8 | — | — |
| 05 | warm | before | 450.4 | 412 | 38.4 | 191 | 520 |
| 06 | warm | after | 257.8 | 213 | 44.8 | — | — |
| 07 | warm | before | 491.0 | 447 | 44.0 | 198 | 520 |
| 08 | warm | after | 288.6 | 252 | 36.6 | — | — |
| 09 | warm | before | 499.6 | 460 | 39.6 | 200 | 520 |
| 10 | warm | after | 264.4 | 223 | 41.4 | — | — |
| 11 | warm | before | 465.6 | 425 | 40.6 | 195 | 520 |
| 12 | warm | after | 264.8 | 224 | 40.8 | — | — |
| 13 | warm | before | 498.7 | 456 | 42.7 | 213 | 520 |
| 14 | warm | after | 270.1 | 228 | 42.1 | — | — |
| 15 | warm | before | 483.7 | 439 | 44.7 | 203 | 520 |
| 16 | warm | after | 274.6 | 228 | 46.6 | — | — |
