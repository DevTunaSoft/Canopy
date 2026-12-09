# Classic: the hidden host panels build while the window is idle

Date: 2026-12-06
Branch: `fix/classic-idle-prebuild-20261206`, base `ada10e57`
Worktree: `C:/tmp/canopy-idle-prebuild` (main repo untouched)

## What changed

`LazyHostPanel` moved the two host panels out of startup and into the first
open. That kept the first frame's budget and put the bill on the keystroke: a
live build repeats QML work the startup path used to share with the rest of the
document. `HostPanelWarmer` keeps the lazy first frame and pays the build after
the first presented frame instead:

| | when | cost |
| --- | --- | --- |
| eager (before #1164) | between `main_qml_loaded` and `event_loop_enter` | on the first frame |
| lazy (trunk) | inside the first open | on the keystroke |
| **this change** | after `frameSwapped`, while the window is idle | neither |

`LazyHostPanel::get()` remains the **only** build site. The warmer calls it; it
constructs nothing, asks `built()` first, and therefore an open that arrives
first wins and nothing is ever built twice. No QML, asset or `Main.qml` byte
changed, so the ordering pass, the settings-target invariant and the pins are
untouched.

Schedule: settings first, `frameSwapped` + 120 ms; quick controls after one
quiet gap of 180 ms. Any key, click, wheel or touch after the first frame
postpones the next build once, and a second check that still sees an active
user leaves that panel lazy. Order is by cost, so a click in the first second
meets the cheaper panel already built.

## Measurement

Arms: **one binary** under two labels - `warm` (this change) and `lazy`
(`CANOPY_STARTUP_WARM_OFF=1`, honoured only when `CANOPY_STARTUP_TIMING` is
set, i.e. never in a normal launch). The only difference between arms is the
schedule, so a delta cannot be a rebuild artifact.

Harness: `measure.py` in this directory - deterministic 520-entry XDG fixture
(120 human + 400 snap), redirected per-user state, `QT_QPA_PLATFORM=offscreen`,
labels alternate round-robin inside every cycle, one discarded warm-up run per
label, `--reverse` repeats a phase with the label order swapped.
Aggregates and per-run paired values: `results.json` in this directory.

**Host load during the run: 91-100 % on the Windows side for every phase, with
three `VBoxHeadless` VMs resident and sibling agents compiling on this box.** A
sibling measured ~4x inflated absolutes under the same conditions. The
absolutes below are therefore inflated and are quoted only to show scale; every
conclusion is a same-cycle paired delta.

### Startup: the lazy win is not given back

`event_loop_enter - main_qml_loaded` - the window the eager panels used to sit
in (25 ms on this host, `docs/evidence/classic-lazy-host-panels-20261206.md`):

| label order | lazy | warm | paired |
| --- | --- | --- | --- |
| lazy,warm | 2.0 ms | 2.5 ms | **0.0 ms** |
| warm,lazy | 3.5 ms | 3.5 ms | **0.0 ms** |

`frame.first`, same runs (medians, and the paired delta of the *second* label
minus the first):

| label order | lazy | warm | paired median | range |
| --- | --- | --- | --- | --- |
| lazy,warm | 668 ms | 633.5 ms | -50.5 ms | -128 … +452 |
| warm,lazy | 780.5 ms | 848.5 ms | -56.0 ms | -669 … +462 |

The sign follows the position in the cycle, not the arm: whichever label runs
second in a cycle is ~50 ms faster, and reversing the order reverses the sign.
At 91-100 % load a single `frame.first` scatters ±400-700 ms, so this host
cannot resolve a 25 ms difference on that metric. What it can resolve, and
what the change is actually about, is the 2-3 ms between `main_qml_loaded` and
`event_loop_enter`: the panels are still not built there.

### First open: the bill is recovered

`first_open` = `panel_open_end - panel_open_begin` (the build plus the attach),
`visible` = the first presented frame after the open minus `panel_open_begin`
(what the user waits for). n = 8 per arm, paired per cycle.

| click | metric | lazy | warm | paired median | pairs for warm |
| --- | --- | --- | --- | --- | --- |
| Settings dock, 200 ms | first_open | 30.5 ms | **4.5 ms** | **+25.5 ms** | 8/8 |
| Settings dock, 200 ms | visible | 46.5 ms | **19.5 ms** | **+25.0 ms** | 7/8 |
| Settings dock, 800 ms | first_open | 34.5 ms | **6.5 ms** | **+27.0 ms** | 8/8 |
| Settings dock, 800 ms | visible | 65.5 ms | **20.5 ms** | **+39.5 ms** | 7/8 |
| Quick controls, 800 ms | first_open | 76.5 ms | **44.5 ms** | **+38.0 ms** | 6/8 |
| Quick controls, 800 ms | visible | 157.5 ms | **113.5 ms** | **+82.5 ms** | 6/8 |
| Quick controls, 200 ms | first_open | 77.5 ms | 65.0 ms | +14.0 ms | 5/8 |
| Settings shortcut, 0 ms | first_open | 49.0 ms | 50.0 ms | +6.5 ms | 6/8 |

The last two rows are the honest limits of the schedule, not measurements that
went wrong:

* **Quick controls at 200 ms is not warm yet.** Its build is queued behind the
  settings build plus the quiet gap (~330 ms), so a click that early still pays
  the live build in both arms. That is the trade for not putting a 25 ms block
  on the back of the first frame.
* **An open at 0 ms wins.** Both arms build inside the click. The warmer then
  finds the item built and logs `CANOPY_HOST_PANEL_ALREADY_BUILT`, and each
  factory's `*_created` stage appears exactly once - the compiled test asserts
  both.

### Control: one binary, two labels, identical environment

n = 6, `settings_dock` at 200 ms: `first_open` paired median **-0.5 ms**,
`visible` **+2.5 ms**, settings warm interval **-2.5 ms**, quick-controls warm
interval **0.0 ms**. Host drift on this box is a few ms on these metrics, an
order of magnitude below the 25-40 ms effects above.

### Build block sizes (the 16 ms question)

`settings_warm` and `qc_warm` (first open, warm arm, medians over all phases):
settings **26.5-31 ms** [20-77], quick controls **23-26.5 ms** [19-41].

**A build does not fit a 16 ms idle budget.** It is 23-31 ms of GUI thread, so
it is 2 frames, not 1, and it cannot be split: a `QQmlEngine` is not
thread-safe, so the work cannot move off the GUI thread, and
`createWithInitialProperties()` cannot be interrupted half-way.

What was landed instead is the bounded version of the same idea:

* only the cheaper panel is built on a fixed short deadline (120 ms after the
  first frame), which is what makes a click at 200 ms instant;
* the heavier panel waits for a quiet window and is cancelled, not deferred
  forever, by any input - a user who is already typing or clicking keeps the
  lazy path instead of meeting a 25 ms freeze;
* both builds sit after the presented frame, so neither can move `frame.first`.

### What this does **not** fix

The residual `visible` cost with a warm panel - ~20 ms settings, ~113 ms quick
controls - is the first *render* of the document, not its construction. It
happens on the frame that first shows the panel and no amount of pre-building
in `main.cpp` removes it; only rendering the panel once (which means showing
it, and would change what the panel does at startup) would. That is a separate
change with a QML-side decision in it, and it is not claimed here.

## Invariants kept

* one factory, one construction site (`LazyHostPanel::get()`), no second path;
* nothing built before `app.exec()`: `arm()` only connects `frameSwapped`, and
  the existing guard (`tests/test_classic_lazy_host_panels.py`) still passes
  with its four negative controls;
* the startup marks `quick_controls_created` / `settings_created` still appear
  exactly once per process;
* a failed build still ends the process non-zero through the same tag.

## Measurement-only plumbing added

All of it is inert without `CANOPY_STARTUP_TIMING`, which no normal launch sets:

| variable | effect |
| --- | --- |
| `CANOPY_STARTUP_WARM_OFF` | the `lazy` arm: do not schedule the warm-up |
| `CANOPY_STARTUP_OPEN_PANEL` | open one panel once after the first frame (`settings`, `settings_dock`, `quick_controls`) |
| `CANOPY_STARTUP_OPEN_DELAY_MS` | how many ms after the first frame that open happens |
| `CANOPY_STARTUP_PROBE_KEYS` | post harmless Shift key presses at those ms, to observe the yield-to-input path |

Yield, observed rather than asserted: `CANOPY_STARTUP_PROBE_KEYS=50,220`
produces `CANOPY_HOST_PANEL_WARM_POSTPONED: settings` then
`CANOPY_HOST_PANEL_WARM_LEFT_LAZY: settings` and no `settings_created` stage at
all - the panel stays lazy and the next open builds it.

## Gates

* `tests/test_classic_lazy_host_panels.py` - 9 tests: the pre-existing lazy
  contract and the deferred warm-up contract, each with its mutation table
  (5 lazy mutations, 3 warm-up mutations), plus 4 compiled fixtures (quick
  controls, its shortcut, the dock Settings tile, and the two warm-up runs:
  open-wins-once and quiet-window warms both). The warm-up guard lives here
  rather than in a second module so the two halves share one source reader.
* `tools/qa/pin_audit.py check` - 48/48 match (no QML byte changed).
* `tests/test_c100_suite_duration_budget.py` - within ceiling.

## Reproduce

```bash
export PATH=/c/msys64/ucrt64/bin:$PATH
cmake -S prototype/classic -B build-startup -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-startup --target canopy-classic-spike -j1   # never -jN here
bash docs/evidence/classic-idle-prebuild-20261206/campaign.sh      # startup half
bash docs/evidence/classic-idle-prebuild-20261206/campaign_open.sh # first-open half
```
