# Quick Controls first open: where the milliseconds go, and what cannot be cut

Measured 2026-12-06 on this host (Windows 11, MSYS2 UCRT64, Qt 6, Release,
`-j1`), against trunk `45f17c87cf56beb8c04aeaa968d55e3537c7ba7a`, in worktree
`C:/tmp/wt-qc-firstopen-20261206`. Host load is reported per run because this
host is saturated: every phase below ran at **100 % CPU** except where stated.
Numbers are milliseconds; the driver is `measure.py` in this directory, the
same one the idle-prebuild campaign used, extended only with the extra stage
marks and a per-run load sample.

## Answer in one paragraph

At 200 ms after the first frame the Quick Controls panel opens in **77 ms
median** (53-111 across 8 runs, load 100 %) and is first on screen **80 ms
after that**. Inside the open, **20 ms is building the panel** - and of that,
**only 3 ms is QML compilation**, because `QuickControlsOverlay.qml` is already
compiled to bytecode by `qmlcachegen` at build time - **55 ms is the host-status
refresh** (32 ms of it a failed child-process start, 14 ms the four row reads
and their rebind), and 1 ms is dispatch. The panel's own first paint is **five
times Settings'**: 80.5 ms against 14.0 ms in the same minute on the same host,
because the Quick Controls overlay is a full-window scrim plus a 1269-line card.
Nothing in that list is deferrable past first paint without showing an empty
panel, and the one change that looked free - not asking the OS to create a
child that is not installed - measured as no win and was reverted. **This is a
priced no: 77 ms at 100 % load, 59 ms at 800 ms after the first frame, with the
build 20 ms, the status refresh 55 ms and the first paint 80 ms.**

## The 118 ms figure

It is a tail of this host's variance, not a median. Across 46 first-open runs in
this campaign the median moved between **59 and 90.5 ms** with the open delay,
and the spread inside one phase reached 53-237 ms at a constant 100 % load. The
honest statement of today's baseline is:

| open delay after `frame.first` | first_open median | min-max | n | load |
|---|---|---|---|---|
| 0 ms (the open races the first frame) | 90.5 | 73-237 | 8 | 100 % |
| 200 ms | 77.0 | 53-111 | 8 | 100 % |
| 800 ms | 59.0 | 46-107 | 6 | 100 % |

and the panel first *visible* (the first frame that can contain it):

| open delay | visible median | min-max | n |
|---|---|---|---|
| 0 ms | 166.5 | 121-307 | 8 |
| 200 ms | 153.5 | 111-191 | 8 |
| 800 ms | 135.5 | 92-183 | 6 |

Settings, in the same run at the same load, is 29.0 ms to open and 43.0 ms to be
visible. That is the negative control: it shares the engine, the first frame and
the host, and none of the Quick Controls path.

## Where the 77 ms goes (200 ms phase, 8 runs, load 100 %)

| stage | what it is | median | min-max |
|---|---|---|---|
| `qc.component` | `QQmlComponent` load of `qrc:/…/QuickControlsOverlay.qml` | **3.0** | 2-4 |
| `qc.instantiate` | `createWithInitialProperties`: object tree + binding evaluation | **17.0** | 16-18 |
| `qc.order` | `applyClassicOverlayOrder` for the new item | **1.0** | 0-1 |
| `qc.enter` | keypress -> `openControls` entry = the build plus dispatch | **21.0** | 20-23 |
| `qc.status_probe` | `readCanopyStatusDocument`: one child, one deadline, one cap | **32.0** | 14-81 |
| `qc.status_rows` | four in-process readers + `viewChanged` rebind | **14.0** | 10-35 |
| `qc.paint` | open returns -> first frame that can contain the panel | **80.5** | 52-100 |

`first_open` = `qc.enter` (21) + status (55) + 1 ms of dispatch, which is the
77 ms in the table above.

**QML compile is not the problem, and that is measurable.** `qt_add_qml_module`
already lists `QuickControlsOverlay.qml` in `QML_FILES`, `qmlcachegen` emits
`canopy-classic-spike_QuickControlsOverlay_qml.cpp` at build time, and the
component loads in 3 ms. Any plan that starts from "compile the QML ahead of
time" is answered already.

**Instantiation is inherent to showing the panel.** 17 ms of object creation and
first binding evaluation for a 1269-line document. Deferring it is exactly what
PR #1192's `HostPanelWarmer` does, and it is not in trunk (`git merge-base
--is-ancestor db9c9c98 45f17c87` is false). Building it later without an empty
panel means building it before the open, which is that PR.

**The status refresh is the part that looks deferrable and is not.** 55 ms,
of which 32 ms is `QProcess` asking the OS for `canopy-status probe`. On this
host the program is not installed, so the answer is `probe-absent` and the rows
fall back to the four in-process readers - but the failed `CreateProcess`
against a 50-entry `PATH` still costs that 32 ms on every open. The rows then
cost 14 ms: four capped reads and the deliberate double `setProperty` that
forces the QML bindings to re-evaluate. The panel cannot paint before either
finishes, because `openControls()` calls `refreshHostStatus()` before it sets
`opened = true`.

## The one change that was tried, measured and refused

Hypothesis: the 32 ms is a start that cannot succeed, so do not start it. The
change resolved the program once per call and returned `probe-absent` without a
`QProcess` when the program was not there. Same outcome token, same fallback
rows, no visible difference.

Paired, alternating arms, one binary per arm, 8 cycles each, host at 100 % CPU:

| interval | base median (min-max) | fix median (min-max) | paired fix-base |
|---|---|---|---|
| first_open | 65.5 (51-142) | 61.0 (52-90) | -2.0 median, +3/-5 |
| **probe** | **24.0 (10-113)** | **28.5 (23-36)** | **+6.0 median, +6/-2** |
| visible | 133.0 (93-236) | 150.0 (108-296) | +21.0 median, +5/-3 |
| paint | 68.5 (42-108) | 89.5 (45-206) | +18.0 median, +6/-2 |

The check is not cheaper than the start: `QStandardPaths::findExecutable` walks
the same `PATH` that `CreateProcess` walks, and it measured slightly *worse*.
At the 0 ms delay, where the open competes with the first frame, it was clearly
worse (base 116.5 median, fix 204.5, n=8 each). The change was reverted; the
branch carries the measurement harness and this file, and no product change.

The alternative - resolving `PATH` once per process and retaining the answer -
moves cost to the first open instead of removing it (the scan measured 100 ms
cold in the very first run of this campaign), and the alternative after that -
probing before the open - is a prefetch, which is PR #1192's mechanism applied
to a second object.

## When the helper is installed, the probe is not cheaper, it is a real start

The 32 ms above is a start that fails. `raw/final-qc-200-probe-present.json`
is the same phase with `CANOPY_STATUS_BIN` pointing at a locally built
`canopy-status`: the probe becomes **282.5 ms median** (130-382, n=6, load
100 %) and the open becomes 293 ms. That binary is a *debug* build of the
helper, so the number is an upper bound and not the shipped cost - but its
shape is the point: the row tracks process startup, not the document parse
(rows stay at 11 ms either way, and the document's own content does not move
the mean). The probe cannot be removed from the open; it can only be moved
before it, which is a prefetch.

## What is deferrable, stated plainly

| part | goes past first paint? | why |
|---|---|---|
| QML compile | already gone (AOT, 3 ms) | `qmlcachegen`, build time |
| object tree + bindings | yes, at the price of an empty panel | that is #1192's warmer |
| child status probe | no, unless the panel opens with `Unknown` rows | 32 ms of `PATH` search, not cheaper by any local check |
| row reads + rebind | no | it is the content the panel shows |
| first paint | no | 80.5 ms of scrim + card vs Settings' 14.0 ms; it is the approved visual |

## Regression guards

- Settings first open, 200 ms, same host and minute: **29.0 ms median** (29-33,
  n=6, load 100 %) - unchanged by this branch, which touches no Settings path.
- `frame.first` startup, 8 paired runs per arm: paired median -120 ms with a
  range of -588..+222 and 3 up / 5 down - noise at 100 % load, and the branch
  adds no work before the first frame (the new marks are one `bool` test each
  when `CANOPY_STARTUP_TIMING` is unset).
- #1178 cold keyboard path, cold process, no prior click:
  `--self-test-quick-controls` prints
  `QUICK_CONTROLS_FIXTURE_PASS: opener wired, four domains fail closed, approved
  visuals unchanged`, and `--self-test-quick-controls-host` prints
  `QUICK_CONTROLS_HOST_SELF_TEST_PASS: wired=ok details=ok privileged=denied
  hostile=rejected visuals=unchanged`. Both exit 0 on the built binary. The
  host fixture asserts `quickControlsPanel.built()` is false *before* the press,
  so the panel's content comes from the keyboard entry point and not from an
  earlier build.

## How to repeat it

```
bash campaign_final.sh      # one binary, 0/200/800 ms + Settings + startup
bash campaign_paired.sh     # two arms, alternating, reversed-order control
python3 summarise.py raw/final-qc-200.json
```

`measure.py` is unchanged except for the extra stage marks it prints and a
`host_load_percent` sample after every run. Stage marks are off unless
`CANOPY_STARTUP_TIMING` is set; the open probe is off unless
`CANOPY_STARTUP_OPEN_PANEL` names a panel.
