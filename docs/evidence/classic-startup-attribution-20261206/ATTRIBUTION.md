# Where the milliseconds before the first frame actually go — Canopy Classic

Base: trunk `8d44a973`. Host: this Windows box, **load 85–100 % for every run of
the headline campaign** (3 VBoxHeadless VMs resident plus sibling agents; the
paired campaigns ranged 38–100 %, and every run carries its own figure in
`raw/`). Nothing in this document is an estimate: every number is a median of
`n` runs from `startup_attribution_probe.py`, and every paired number is a
same-cycle difference of two arms that ran inside the same few seconds.

Read the load before you quote an absolute. Absolute values drifted by more than
40 % between windows on this host (§2). Ratios inside one window are stable; a
number from one window is not portable to another.

---

## 1. The short answer

**The 1004 ms is not one cost and it is not this app's scene.** On this host the
same binary, same harness, same fixture measured **731.5 ms** spawn→first frame
as a median of 8 runs at load 85–100 %, and later windows in the same session
measured 736, 928 and 1079 ms. 1004 ms sits inside that drift band.

The shape does not drift:

| bucket | ms | share | who owns it |
|---|---:|---:|---|
| process creation + image/DLL load (spawn → entry to `main`) | **121.5** | 16.6 % | the OS loader, 5.6 MB exe + Qt6Core/Gui/Qml/Quick DLLs |
| `QGuiApplication` ctor (QPA offscreen plugin, font database) | **20.0** | 2.7 % | Qt |
| argv parse + single-instance guard | **7.5** | 1.0 % | app |
| `QQmlApplicationEngine` ctor | **6.5** | 0.9 % | Qt/app |
| context properties, image providers, backends | **15.5** | 2.1 % | app |
| **`engine.load`** | **517.5** | **70.7 %** | Qt QML + the declared scene |
| ↳ compile + import/type resolution | ~99.5 | 13.6 % | Qt QML (already AOT-compiled) |
| ↳ object creation (root + 11 declared children) | ~375 | 51.3 % | the scene that is on screen |
| load return → `exec()` | **3.0** | 0.4 % | app |
| `exec()` → first presented frame | **40.0** | 5.5 % | first paint |
| **total** | **731.5** | 100 % | |

`engine.load` is 71 % of startup and **79 % of it is object creation, not
compilation** (§3). Bare `QQuickWindow` construction is **1.0 ms** (n=6), so the
window, the platform surface and the scenegraph are not the cost. The cost is
instantiating the declared tree.

The two `↳` rows are a second campaign, not a partition of the 517.5 above: that
window's own `engine.load` was 474.5 ms and its shares are 21 % compile /
79 % creation. They are placed in the table as shares, not as additive
milliseconds — the 43 ms difference between the two windows is window-to-window
drift, not an unattributed bucket.

**Nothing of measurable size is safely deferrable past the first frame** (§5,
§6). The one structurally tempting deferral — the two invisible overlays, 2154
lines of QML — is (a) worth no more than this host's noise, measured in both
cycle orders, and (b) refused at startup by the host, which treats overlay
presence as a contract. That is a priced no, and the price is ~0 ms.

---

## 2. What was run, and the one methodological fix

Harness: `startup_attribution_probe.py` in this directory, a copy of
`tools/qa/classic_startup_measure.py` with one addition — it samples
`Win32_Processor.LoadPercentage` immediately before every spawn and stores it on
that run. Discipline is unchanged: deterministic 520-entry XDG fixture
(`usr/share/applications` + `var/lib/snapd/desktop/applications`), per-user state
redirected, `QT_QPA_PLATFORM=offscreen`, labels alternated round-robin inside
every cycle, `--reverse` to break the position-inside-the-cycle effect.

`pre_main` is the one number that used to be an upper bound. The trunk harness
derives it as `wall_ms − stage_ms(frame.first)`, which silently includes however
long the *parent* took to wake up and read the pipe — on a saturated host that is
hundreds of milliseconds of someone else's latency. This run adds an epoch
companion line (`CANOPY_STARTUP_EPOCH <stage> <epoch_ms>`, opt-in via
`CANOPY_STARTUP_EPOCH`) and anchors `process_begin` against the parent's own
spawn instant:

```
pre_main (trunk formula)    120.1 ms median
pre_main (epoch-anchored)   121.5 ms median     ← the number used above
```

The two agree within 1.4 ms when the host is behaving, which is the check that
the epoch method is not measuring something different. They diverge only on runs
where the parent itself is starved (`max 366 ms` on both, same run).

Windows and their drift (all the same binary):

| campaign | n | median `frame.first` | median pre_main | load |
|---|---:|---:|---:|---|
| `raw/base-8.json` (headline) | 8 | **610.0** | 121.5 | 85–100 |
| `raw/paired-stub-A.json` base arm | 8 | 736.0 | 121.5 | 100 |
| `raw/paired-stub-B.json` base arm | 8 | 928.5 | 208.0 | 100 |
| `raw/paired-compile-8.json` base arm | 8 | 1079.0 | — | 38–100 |

Absolute medians moved 470 ms across one session on an unchanged binary. This is
why §5 quotes paired differences and reports sign counts, and why a 1004 ms
number from a different minute is not evidence of a different build.

---

## 3. The `engine.load` split, measured

`engine.load` is one opaque call in the product. A measurement-only probe
(`probe.patch`, applied to a throwaway build, reverted before any product claim)
splits it on the same monotonic clock by compiling the component *without*
instantiating it, then letting the real `engine.load` reuse the cached unit:

```
engine_context_ready   49.5                                         (base)
probe_compile_done    144.5   ← compile + import/type resolution     99.5 ms
qml_root              394.5   ← root object created                250.0 ms
main_qml_loaded       519.5   ← 11 declared children created        125.0 ms
```

Fractions inside that window's load (474.5 ms): **compile 21 %, object creation
79 %.** A bare `QQuickWindow` constructed and destroyed in the same place costs
**1.0 ms** (n=6, load 100), so this is not platform-window or scenegraph
startup — it is the QML object graph.

### What object creation is *not*

The 11 declared children each stamp `Component.onCompleted`. They all land
inside a **24 ms band**, in reverse declaration order, 143.5 ms after the root's
own completion:

| child | ms | | child | ms |
|---|---:|---|---|---:|
| `qml_root` (root's own completion) | 423.5 | | `aboutDialog` | 551.5 |
| `dock` | 542.5 | | `topBar` | 551.5 |
| `badgeLayer` | 545.5 | | `menuBar` | 563.5 |
| `notificationCenter` | 551.0 | | `preview` | 564.0 |
| `launcher` | 551.5 | | `wallpaper` | 565.0 |
| | | | `theme` | 566.5 |

No declared child owns a visible slice of the phase. **I cannot apportion the
375 ms across the eleven children**, and I am not going to pretend otherwise:
QML defers `Component.onCompleted` emission, so the marks fire after the work
they would need to bracket, all within 24 ms of one another. What the marks do
prove is negative and useful — no single child is the cost, so "the dock" and
"the shell" are not separate culprits to go hunt.

The only direct test of a slice of that 375 ms is §5, and it measured ~0.

---

## 4. Inherent, and why

| bucket | ms | why it cannot move past the first frame |
|---|---:|---|
| process + image/DLL load | 121.5 | Nothing can be drawn before the code is mapped. The exe is 5.6 MB and pulls Qt6Quick/Core/Gui/Qml. Only lever is a smaller deployment or delay-loading plugins — a packaging change, not a startup change. |
| `QGuiApplication` ctor | 20.0 | QPA plugin load and font database construction happen before any window can exist. |
| argv + instance guard | 7.5 | Single-instance lock is a correctness contract; doing it after first paint admits a second instance. |
| engine ctor + context | 22.0 | QML type registration and the context properties the declared tree reads at load. |
| compile + type resolution | ~99.5 | The QML is **already AOT-compiled** (`qmlcachegen` runs at build time: 30 build-rule references, `.rcc/qmlcache` units; verified by a bare window costing 1 ms and by the pairing below). Pre-compiling it earlier is measured to change nothing: `precompiled − base` on `frame.first` = **−79 ms median, 4/4 signs split** across two orderings. The work is real and it is the same work wherever it is scheduled. |
| object creation, ~375 | — | The declared tree is the resting desktop. It is on screen at the first frame: `PreviewWindow` has no `visible: false` (a `Rectangle`, so it defaults visible), `topBar`, `dock`, `menuBar` and `wallpaper` are visible. Content that is painted cannot be deferred past the paint. |
| first paint | 40.0 | Rasterising the 1920×1080 wallpaper, the menu and dock text, and six dock icons is what the frame *is*. |

### Deferrable in principle, worthless in practice

Three things are not on screen at first paint: `LauncherOverlay` (`opened:
false`, 881 lines), `NotificationCenter` (`opened: false`, 1273 lines) and the
About `Dialog`. They are the only candidates. §5 prices them.

---

## 5. The one change: priced, and refused

Two arms, one difference: a throwaway build in which `LauncherOverlay.qml` and
`NotificationCenter.qml` were replaced by stubs with the same `objectName`s and
the same public surface — i.e. **2154 lines of invisible QML genuinely not
constructed before the first frame**. Everything else, including the visible
scene, is byte-identical.

| campaign | metric | paired median | signs | load |
|---|---|---:|---|---|
| `raw/paired-stub-A.json` (base first) | `frame.first` | **+61.0 ms** | 4 / 4 | 100 |
| `raw/paired-stub-B.json` (`--reverse`) | `frame.first` | **−34.0 ms** | 4 / 4 | 100 |

The sign flips with cycle position and both orders split 4/4. **Removing every
line of invisible overlay from the first frame is not measurable on this host.**
Per-run spreads were ±430 ms inside a single campaign; an effect this size cannot
be resolved here at n=8, and the honest reading of two opposite-signed 4/4
splits is zero.

Two independent facts make the same point:

1. **It is not permitted.** With the overlays absent the host does not start:
   `CLASSIC_OVERLAY_ORDER_FAIL: missing overlay launcher`. Overlay presence is
   checked at startup against a closed ledger
   (`HOST_OVERLAY_VARIABLES`, `LEGACY_OVERLAY_Z` in
   `tests/test_c100_overlay_registry_gate.py`), and the host drives them by
   `objectName` (`canopyApplicationLauncher`, `canopyNotificationCenterOverlay`).
   Deferring their construction breaks a contract, not just a layout.
2. **The cheap wins are already taken.** `#1162` moved the launcher XDG scan off
   `engine.load` (it cost ~1900 ms in the pre-scan tree). `#1164` moved
   `QuickControlsOverlay`/`SettingsPanel` out of startup, measured at −105 ms
   (8/8, both orderings) with a priced +116 ms first-open cost. `ShellMenuPopupSet`
   is already behind `Loader { active: false }`. What is left eagerly before the
   first frame is exactly the visible shell plus the host-owned overlays.

**No safe deferral exists that is larger than this host's noise floor.** The
measured price of the only candidate is ~0 ms, and taking it would break the
overlay contract. That is the result; it is not a failure to find one.

---

## 6. What is not attributed, stated plainly

- **Inside the ~375 ms of object creation, per-child.** Bounded above by §3 and
  shown not to be any single child (§3 table), but not split eleven ways. The
  deferred-`Component.onCompleted` semantics destroy the per-child marks as
  attribution instruments. A per-child split needs one build per child with the
  child removed — 11 throwaway builds on a host where a build perturbs the very
  number being measured.
- **Inside the 40 ms first paint.** Bounded as a whole. Splitting rasterisation
  from glyph cache from icon upload needs renderer-level instrumentation
  (`QSG_RENDER_TIMING`), which the offscreen QPA does not report; and the
  offscreen platform is not the numbers a Plasma session would show anyway.
- **`pre_main` composition.** 121.5 ms is measured as a whole. How much is
  `CreateProcess`, how much is the image/DLL mapping, and how much is the loader's
  own relocation is not further resolved; it needs loader-level tracing, and the
  answer would not change what is deferrable (nothing).

---

## 7. Reproduce

```bash
# build (own worktree, ccache, one job; host is saturated)
cmake -S prototype/classic -B build-startup -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_MAKE_PROGRAM=C:/msys64/ucrt64/bin/ninja.exe \
  -DCMAKE_CXX_PREFIX ... -DCMAKE_CXX_COMPILER_LAUNCHER=ccache
ninja -C build-startup -j1 canopy-classic-spike

# the stage table, with the epoch anchor
CANOPY_STARTUP_EPOCH=1 python3 startup_attribution_probe.py \
  --binary base=$PWD/bin/base.exe --runs 8 \
  --state-dir $PWD/state/x --json-out raw/base-8.json

# the engine.load split (probe build only)
CANOPY_STARTUP_EPOCH=1 python3 startup_attribution_probe.py \
  --binary compile=$PWD/bin/probe.exe \
  --env-for compile:CANOPY_STARTUP_PROBE=compile --runs 8 \
  --state-dir $PWD/state/y --json-out raw/compile-8.json

# the bare-window floor
  --env-for window:CANOPY_STARTUP_PROBE=window --runs 6
```

`probe.patch` is the full measurement-only diff: `CANOPY_STARTUP_EPOCH`,
`process_begin`, `CANOPY_STARTUP_PROBE=compile|window`, and a `dock` mark. It was
applied, measured and reverted; `git status` in this worktree is clean of product
changes. Raw records: `raw/*.json`, one file per campaign, every run carrying its
own `load`, `stage_ms`, `wall_ms`, `pre_main_ms` and `pre_main_epoch_ms`.
