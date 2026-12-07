# Classic: the two hidden host panels build on first open

Date: 2026-12-06
Branch: `perf/classic-lazy-host-panels-20261206`, base `effa4029`
Worktree: `C:/tmp/canopy-lazypanels-effa4029/feat` (main repo untouched)

## What changed

`QuickControlsOverlay.qml` (1239 lines) and `SettingsPanel.qml` (1083) were
constructed in `prototype/classic/main.cpp` before `app.exec()`. Both are
`visible: opened` with `opened: false`, so neither can be seen before the first
frame; the work sat between `main_qml_loaded` and `event_loop_enter`, and the
first `frameSwapped` cannot arrive until it finished.

They are now built by a `LazyHostPanel` factory on the first open. Every entry
point resolves the panel through that holder:

| entry point | path |
| --- | --- |
| `Ctrl+Alt+Q` | `QShortcut` → `QuickControlsBridge::toggle()` → `ensureOverlay()` |
| QML pointer affordance | context property `canopyQuickControls` → `open()` → `ensureOverlay()` |
| `Ctrl+Alt+S` | `QAction` → `settingsPanel.get()` → `openPanel()` |
| dock Settings tile | `SettingsDockLaunchBridge` → provider → `openPanel()` |

No QML, asset or `Main.qml` byte changed. The panel documents are the same
bytes, created later.

The one ordering pass (`applyClassicOverlayOrder`) stays the only rank/z
authority: at startup it treats absence of exactly `quick_controls` and
`settings` as expected (a missing launcher or notification centre is still a
hard failure), and each factory re-runs the same pass when it builds, so the
created item takes its rank, z and open/close/focus logger from the same
table. The logger connect became `Qt::UniqueConnection` because the pass now
legitimately runs twice.

The startup stage marks `quick_controls_created` / `settings_created` moved
into the factories, so they date the build rather than the registration.

## Measurement

Harness: `tools/qa/classic_startup_measure.py` (`CANOPY_STARTUP_TIMING=1`),
`QT_QPA_PLATFORM=offscreen`, 520-entry XDG fixture (120 human + 400 snap),
`--qt-prefix C:/msys64/ucrt64`.

Discipline, because this host is shared and was loaded during the day (another
agent's VM):

* only same-campaign **paired** differences are quoted; absolutes are not
  comparable across campaigns (the same base binary measured 494 ms in campaign
  c1 and 314 ms in c2);
* the harness round-robins labels, and campaign c2 repeats the pair with the
  label order **reversed**, so position inside the cycle cannot look like a
  winner;
* campaign c3 is the control: **the same binary under two labels**, which
  prices the drift of this host;
* one campaign carries the cold condition as well.

Raw records: `C:/Users/X1/canopy-work/qmlengine-20261206/lazy-panels/`
(`c1.json` … `c4.json`, `campaign.sh`).

## Results

### The work that was removed (deterministic)

`event_loop_enter - main_qml_loaded` — the window in which the eager panels
were built:

| build | condition | n | median | min | max |
| --- | --- | --- | --- | --- | --- |
| base (eager) | warm | 16 | **25.0 ms** | 19 ms | 43 ms |
| feat (lazy) | warm | 16 | **1.0 ms** | 1 ms | 3 ms |
| base (eager) | cold | 6 | **25.0 ms** | 21 ms | 29 ms |
| feat (lazy) | cold | 6 | **1.0 ms** | 1 ms | 2 ms |

Paired delta: **-23.5 ms median, 16/16 warm pairs and 6/6 cold pairs** — no
overlap between the two sets. This is the panel construction, measured where it
happened.

The spike priced the pair at 19 + 21 = 40 ms on a host at 100 % CPU. On this
host, in this campaign, the same pair is 25 ms median. The source comment
quotes this measurement, not the loaded-host figure.

### First frame (what the user waits for)

Paired `frame.first` delta, feat − base (negative = feat faster):

| set | n | median | mean | min | max | pairs favouring feat |
| --- | --- | --- | --- | --- | --- | --- |
| warm (c1+c2) | 16 | **-26.0 ms** | -35.8 ms | -135 ms | +34 ms | **13/16** |
| cold (c4) | 6 | **-15.0 ms** | -17.7 ms | -45 ms | +1 ms | **5/6** |

### The control

Two labels, one binary (c3, warm, n=8 pairs): median **+3.0 ms**, mean
+1.5 ms, range -31 … +27 ms, label A faster in **3/8**. There is no systematic
winner and no drift in the direction of the change.

What this does and does not show: the removed work is measured directly and
unambiguously (25 → 1 ms, no overlap). The first-frame delta has the same sign
and the same order of magnitude, but single pairs scatter as widely as the
control does, so the honest reading is "about 20-25 ms off the median first
frame, 13/16 warm pairs", not "26 ms guaranteed".

## Runtime proof

One startup run, `CANOPY_STARTUP_TIMING=1`, offscreen, same fixture.

base (eager), back to back, single runs:

```text
CANOPY_STARTUP_STAGE main_qml_loaded 283
CANOPY_STARTUP_STAGE window_visible 283
CANOPY_STARTUP_STAGE quick_controls_created 295     +12 ms
CANOPY_STARTUP_STAGE settings_created 308           +13 ms
CANOPY_STARTUP_STAGE event_loop_enter 308
CANOPY_STARTUP_STAGE frame.first 338                +30 ms paint
```

feat (lazy), same env, same fixture:

```text
CANOPY_STARTUP_STAGE main_qml_loaded 229
CANOPY_STARTUP_STAGE window_visible 229
CANOPY_STARTUP_STAGE event_loop_enter 233           +4 ms
CANOPY_STARTUP_STAGE frame.first 250                +17 ms paint
```

There is no `quick_controls_created` / `settings_created` stage before the loop
any more. A startup run that has one is a regression the guard fails on.

## What still fails loudly

A failed build is not swallowed. `LazyHostPanel::get()` prints the panel's own
`*_FAIL` tag from the factory, then

```text
<QUICK_CONTROLS_FAIL:|SETTINGS_PANEL_FAIL:> panel could not be built on first
open; the shell cannot continue without it
```

and calls `QCoreApplication::exit(EXIT_FAILURE)`. The factory is consumed on
first use, so the failure is reported once, not retried on every keypress. The
self-test fixtures additionally treat a null as a named failure and return 1.
Shortcut registration stays at startup, so nothing about the failure mode
depends on when the user presses the key.

## Self-test rows asserted

Both host self-tests were already partly red on this Windows host before the
change; this change does not own that debt and does not claim to fix it.

* `--self-test-quick-controls-host`: asserts the panel opened through the real
  `Ctrl+Alt+Q` press and that `built()` was false before it. It then stops at
  row 3 with `QUICK_CONTROLS_HOST_FIXTURE_FAIL: row 3 Unavailable — no session
  status was observed` (expected `Unavailable — privileged host changes are not
  performed`; row 3 also accepts `Active…/Locked…/Suspended…`). Rows 0-2 pass
  (`Connected`, `Sound on · Volume 42%`, `On battery · Brightness 68%`).
* `--self-test-settings`: asserts the dock Settings tile and `Ctrl+Alt+S` both
  open the panel (`SETTINGS_DOCK_FIXTURE_PASS`,
  `SETTINGS_SHORTCUT_FIXTURE_PASS`). It then stops at
  `SETTINGS_FIXTURE_FAIL: incomplete instantiated rows 8 8 8 6 6`.

Both refusals are byte-identical to the base binary's, which is checked in
`tests/test_classic_lazy_host_panels.py`: a different refusal text is a
failure there.

## Gates

* `tests/test_classic_lazy_host_panels.py` — new guard, 9 tests, 4 in-test
  negative controls.
* Overlay/order/settings/host set (10 files): 192 passed, 2 skipped, 278
  subtests; the 2 failures are `CompiledFixtureTests`
  (`test_compiled_settings_shortcut_and_dock_paths`,
  `test_compiled_terminal_present_absent_and_unavailable`), identical on the
  base worktree with its own binary.
* `pin_refresh.py` → `pin_audit.py check`: 48/48 match.
* Suite budget: 91,981 / 95,884 lines, 10,159 / 10,630 methods, no violations.

## Negative control for the guard

Run for real, not simulated: adding

```cpp
    quickControlsPanel.get();  // negative control: build it eagerly again
```

to `main()` before the registration log makes the guard fail with

```text
main() builds a panel before the event loop at line 6838
(quickControlsPanel.get())
```

and the file then restored byte-identically passes again. Four further
in-test mutations (removed `built()` check, re-added eager instantiation,
removed fail-loud exit, pointer read moved above the shortcut press) each fail
their corresponding check.

## Reproduce

```bash
export PATH=/c/msys64/ucrt64/bin:$PATH
cmake -S prototype/classic -B build-startup -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-startup --target canopy-classic-spike -j1
bash ../lazy-panels/campaign.sh      # c1..c4, ~4 min
CANOPY_STARTUP_TIMING=1 QT_QPA_PLATFORM=offscreen \
  ./build-startup/canopy-classic-spike.exe   # stage list above
```
