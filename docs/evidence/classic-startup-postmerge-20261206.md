# Canopy Classic — what the merged startup path costs, 2026-12-06

Two changes landed on the same 226 ms: #1162 moved the launcher's XDG
catalogue scan off `engine.load`, #1164 moved the two host panels
(`QuickControlsOverlay.qml`, `SettingsPanel.qml`) out of startup and onto their
first open. Each was measured on its own branch. Nobody measured the merge, and
nobody priced what the lazy panels now charge when they are first opened.

This document measures the merged tree against both of its parts, on one host,
in one session, with alternating runs. Base: `integration/canopy-plasma6-20261127`
at `6b34b8d3` (product files byte-identical to `dbae33e4`; the only delta between
them is a triage document). No product source was changed by this work.

**The short answer.** The merged startup path is faster than either part alone
and the parts do add — but not for the reason the arithmetic suggests, and the
lazy panels did not just move work. They moved ~96 ms of construction and now
charge ~116 ms for it at first open, because a panel built while the window is
live costs more than the same panel built hidden before the loop. Quick
Controls' first open went from 49 ms to 118 ms, Settings' from 8 ms to 67.5 ms.
Startup saved 105 ms; the two first opens cost 142.5 ms more than they used to.
Nobody had priced that.

---

## 1. The four questions, with numbers

All values are medians of 8 alternating runs per build, `warm`, 520-entry
dock-shaped XDG fixture, in-process `QElapsedTimer` from entry to `main`
(unless marked wall). Two campaigns, same three binaries, opposite cycle order.
Host condition in §2; read it before quoting an absolute.

| Question | Merged (`6b34b8d3`) | Pre-#1164 (`4993b453`) | Scan still in load (`0495cf68` + revert) |
|---|---|---|---|
| `engine.load` (`engine_context_ready` → `main_qml_loaded`) | **837.5** ms (889.5 reversed) | 1015.0 ms (923.5) | 2656.5 ms (2470.5) |
| `main_qml_loaded` → `event_loop_enter` (the lazy win) | **6.0** ms (3.5) | 113.5 ms (109.0) | 256.0 ms (227.0) |
| `frame.first` | **1004.0** ms (1056.0) | 1333.0 ms (1302.0) | 3320.5 ms (2968.0) |
| `pre_main` (spawn → entry to `main`) | 144.2 ms (193.1) | 195.8 ms (199.9) | 169.9 ms (183.3) |

Paired, same cycle, same condition:

| comparison | quantity | campaign 1 | campaign 2 (order reversed) |
|---|---|---|---|
| merged − pre-#1164 | panel leg | **−105.0 ms, 8/8** | pre−merged **+105.0 ms, 8/8** |
| merged − pre-#1164 | `engine.load` | +81.0 ms, 5/3 | −50.5 ms, 3/5 |
| merged − pre-#1164 | `frame.first` | −96.0 ms, 5/8 | +96.5 ms, 5/8 |
| pre-#1164 − scan-in-load | `frame.first` | **+1754.5 ms, 8/8** | **+1724.0 ms, 8/8** |
| merged − scan-in-load | `frame.first` | **+1840.0 ms, 8/8** | **+1928.0 ms, 8/8** |

`engine.load` is unchanged by #1164 — the paired sign flips with cycle order in
both campaigns, which is what "no effect" looks like here. The leg #1164
actually targeted is unambiguous: **105 ms, 8/8, both orderings.**

### 1.1 The fourth question: first open, with the panel built late

Two probe builds (merged and pre-#1164 sources, plus a 37-line measurement-only
block that presses the real `Ctrl+Alt+Q` / `Ctrl+Alt+S` shortcut once after the
first frame, closes it, and presses it again). The second press is the control:
it shows an *existing* panel, so first-open minus reopen is the construction
that #1164 moved. 8 alternating cycles per panel.

| | eager (pre-#1164) | lazy (merged) | paired lazy − eager |
|---|---|---|---|
| Quick Controls, first open | 49.0 ms | **118.0 ms** | **+80.0 ms, 8/8** |
| Quick Controls, reopen (existing panel) | 62.5 ms | 68.0 ms | +4.5 ms, 4/8 |
| Settings, first open | 8.0 ms | **67.5 ms** | **+62.5 ms, 8/8** |
| Settings, reopen (existing panel) | 0.0 ms | 1.5 ms | +1.5 ms, 5/8 |

- **`frame.first` stays flat.** In 16/16 merged runs there is no
  `quick_controls_created` or `settings_created` mark before the loop, and the
  panel leg is 6.0 / 3.5 ms. Opening a panel later does not touch the first
  frame; that part of #1164 is exactly as claimed.
- **The first open pays.** Quick Controls goes from 49 ms to 118 ms: the
  interactive cost of `Ctrl+Alt+Q` for the first time roughly doubles.
- **Shown work is unchanged; construction is not.** Reopening an existing panel
  costs the same in both trees (+4.5 ms Quick Controls, +1.5 ms Settings,
  signs split). So the +142.5 ms total is construction, not a slower overlay.
- **Construction at first open costs more than construction at startup.**
  First open minus reopen: 50.0 ms (Quick Controls) + 66.0 ms (Settings) =
  **116.0 ms**. The same two builds measured between `main_qml_loaded` and the
  loop in the eager tree: 39.5 ms + 56.0 ms = **95.5 ms**. Building the same
  documents with the window live costs ~20.5 ms (+21 %) more than building them
  hidden before the loop — polish and scene-graph work that startup deferred to
  a first paint that never came, because the panels were invisible.

---

## 2. Host condition, and what it does to absolutes

This host spent the whole session at 99–100 % total CPU: another agent's
`VBoxHeadless` VM was running throughout, and it is not mine to stop. Every
absolute in this document is inflated ~3.7–4× against the numbers the two PRs
quoted from a quiet host (`engine.load` 837.5 here vs 224 in #1162's campaign;
panel leg 105 here vs 23.5 in #1164's). The inflation is **not uniform**: the
XDG scan is I/O bound and inflated ~7×, the QML work is CPU bound and inflated
~4×. That is why the two PRs' milliseconds cannot be added to a merged
prediction (§7) — but it is also why the *ratios* and every paired difference in
this document survive: both arms of every pair ran inside the same few seconds.

Two consequences were measured rather than assumed:

- **Cycle position has a price.** Same binary under two labels, 8 pairs, both
  orderings (§6): whichever label runs **second** is 70–83 ms faster on
  `frame.first`. So `frame.first` differences below ~100 ms mean nothing here,
  and the merged-vs-pre-#1164 `frame.first` delta (5/8, sign flips with order)
  is reported as unresolved rather than as a win.
- **The panel leg does not care about position** (−1.0 ms and −3.5 ms median,
  signs split), which is why the 105 ms result is quoted from that leg and not
  from `frame.first`.

Scaling the first-open bill to a quiet host: at the ~4× CPU factor measured on
the same leg, 50 ms of Quick Controls construction is ~12 ms and 66 ms of
Settings is ~16 ms. That is an estimate, not a measurement, and it is only
offered because it lands where #1164's own `−23.5 ms` leg claim would put it.

---

## 3. Method

**Arms.** All three built here, MSYS2 UCRT64, `cmake --build … -j1`,
`Release`, same `CMakeLists.txt`:

| arm | commit | what it is |
|---|---|---|
| `before` | `0495cf68` with the two behaviour lines of #1162 reverted in `LauncherOverlay.qml` | scan back in `Component.onCompleted`, **instrument present** |
| `pre1164` | `4993b453` | #1162 only: scan deferred, both panels eager |
| `merged` | `6b34b8d3` | trunk: #1162 + #1164 |

The `before` arm cannot be the literal parent of #1162 (`1471b67e`) because
that tree has no stage clock at all — #1162 is the commit that added it. It is
built the way #1162 built its own before arm: the tip with the scan put back,
which is the only construction that can carry the instrument on both sides of
the comparison. Verified by the stage log: `launcher_discovery_start/done`
appear *before* `main_qml_loaded` in every `before` run and never in a
`pre1164` or `merged` run.

**Harness.** `tools/qa/classic_startup_measure.py` from trunk, unmodified:
`CANOPY_STARTUP_TIMING`, `--runs 8 --conditions warm`, three `--binary` labels
alternated round-robin, its own 520-entry XDG fixture (`usr/share/applications`
plus `var/lib/snapd/desktop/applications`), per-user state redirected per run.
Campaign 1 order: `before, pre1164, merged`. Campaign 2 order: `merged,
pre1164, before`. Same session, same state directory roots, about half an hour
apart (the probe work in §5 ran between them).

**First-open probe.** `panel_open_probe_snippet.cpp` is inserted immediately
before `startupStage.mark("event_loop_enter")` by `apply_panel_probe.py`; it
runs only when `CANOPY_STARTUP_TIMING` and `CANOPY_STARTUP_OPEN_PANEL` are both
set, dispatches the existing `QShortcut` objects (no new entry point, no new
signal), and exits by itself. It was applied to *both* arms, rebuilt, measured,
then removed and both binaries rebuilt; `git status` in both trees is clean and
the restored binaries emit no `panel_open_*` mark even when the variable is set.
No probe number is used for a startup claim and no startup number comes from a
probe build.

**Raw records** are in `raw/`: `campA.json` / `campA2.json` (three arms, both
orders), `campB.json` / `campB2.json` (label-order control), `probeQC2.json` /
`probeST2.json` (first open), `instrc12.json` (instrument cost), `campR.json`
(post-revert rebuild check). Scripts: `paired_medians.py`, `stage_table.py`,
`panel_open_probe.py`, `instrument_cost.py`, `apply_panel_probe.py`,
`panel_open_probe_snippet.cpp`.

After the probe was removed, both probe trees were rebuilt from their commits
(`git status` clean) and the rebuilt merged binary was re-run for 4 cycles as a
round-trip check: panel leg **3.0 ms**, no `quick_controls_created` /
`settings_created` before the loop, `engine.load` 1015.5 ms in a window whose
`pre_main` was 257 ms (vs 144–193 ms in §4) — i.e. the same tree, a noisier
minute. The probe left nothing behind.

---

## 4. The stage table, both orderings

Medians, ms since entry to `main`, n=8 per label.

Campaign 1 (`before`, `pre1164`, `merged`):

| stage | before | pre1164 | merged |
|---|---|---|---|
| `gui_app_constructed` | 28.0 | 30.5 | 30.5 |
| `instance_guard` | 42.0 | 44.0 | 42.5 |
| `engine_created` | 53.0 | 54.5 | 52.5 |
| `engine_context_ready` | 84.0 | 84.0 | 82.5 |
| `qml_root` | 764.5 | 867.5 | 763.5 |
| `launcher` | — (reverted) | 1099.5 | 920.5 |
| `main_qml_loaded` | 2740.5 | 1107.5 | 923.0 |
| `window_visible` | 2742.5 | 1107.5 | 923.0 |
| `quick_controls_created` | 2842.5 | 1167.0 | — |
| `settings_created` | 2947.5 | 1240.0 | — |
| `event_loop_enter` | 3013.0 | 1242.5 | 929.0 |
| `frame.first` | 3320.5 | 1333.0 | 1004.0 |
| **`engine.load`** | **2656.5** | **1015.0** | **837.5** |
| **panel leg** | **256.0** | **113.5** | **6.0** |
| **frame leg** | **230.0** | **89.0** | **66.5** |

Campaign 2 (`merged`, `pre1164`, `before`):

| stage | merged | pre1164 | before |
|---|---|---|---|
| `engine.load` | 889.5 | 923.5 | 2470.5 |
| panel leg | 3.5 | 109.0 | 227.0 |
| frame leg | 72.0 | 108.0 | 165.0 |
| `frame.first` | 1056.0 | 1302.0 | 2968.0 |

Three things the table says that the headline numbers do not:

1. **#1162 also made the still-eager panels cheaper.** The panel leg fell
   256.0 → 113.5 (campaign 1) and 227.0 → 109.0 (campaign 2), 8/8 both ways,
   although #1162 did not touch panel code. With the scan gone, the same two
   panels instantiate twice as fast on this host. That is a real cross-effect
   and it is the reason §7's decomposition is not the obvious one.
2. **The frame leg shrank with #1162 too** (230.0 → 89.0, 8/8). The first
   present used to wait behind a process that had just read 520 files.
3. **`qml_root` is unchanged** (764.5 / 867.5 / 763.5 — and 798.0 for `before`
   in campaign 2): the QML tree build is the same work in all three arms, as it
   must be. `engine.load` minus `qml_root` is the scan, and that is the whole of
   #1162's win.

---

## 5. What the shell costs on the first keystroke

The bill #1164 moved, per panel, in the same session as §4:

| | eager | lazy | paired lazy − eager |
|---|---|---|---|
| Quick Controls construction at startup (hidden) | 39.5 ms | none | — |
| Quick Controls construction at first open | none | 50.0 ms | — |
| Settings construction at startup (hidden) | 56.0 ms | none | — |
| Settings construction at first open | none | 66.0 ms | — |
| **startup, before the first frame** | **95.5 ms** | **0** | **−95.5** |
| **first open, both panels** | **57.0 ms** (show only) | **185.5 ms** (build + show) | **+142.5** (8/8 + 8/8) |

The two arm medians differ by 128.5 ms; the number quoted everywhere in this
document is the sum of the two paired differences, +142.5 ms, because the pairs
are what survive the host. The two extra panels are not neutral when built
late: +20.5 ms of the total is the difference between building them hidden
before the loop and building them with a live window, and ~26.5 ms is the
overlay-order/attach work that also used to run at startup.

Judged as the user experiences it:

- every launch is 105 ms faster before the first frame (measured on the leg,
  8/8 twice);
- the first `Ctrl+Alt+Q` costs 118 ms instead of 49 ms;
- the first `Ctrl+Alt+S` costs 67.5 ms instead of 8 ms;
- every later press costs the same as before.

That is a defensible trade for a shell whose panels are opened rarely. It is
not the trade the PR described, because the PR priced only the startup half.

---

## 6. Controls

**Label order cannot fake a winner.** Same binary, two labels, 8 pairs, both
orderings:

| campaign | order | label A median `frame.first` | label B median | paired |
|---|---|---|---|---|
| `campB` | A then B | 1094.0 ms | 1110.0 ms | B − A = **−83.0 ms**, 5/8 favouring B |
| `campB2` | B then A | 970.5 ms | 1056.5 ms | A − B = **−70.5 ms**, 5/8 favouring A |

Whichever label runs second wins by 70–83 ms on `frame.first`, so cycle
position produces a ~75 ms "winner" out of nothing. On the panel leg the same
control reads −1.0 ms and −3.5 ms with split signs. This is why §1 quotes the
105 ms lazy win from the panel leg and refuses to quote `frame.first`.

**The instrument does not cost a visible millisecond.** Trunk binary,
`--self-test-quick-controls` (runs the full startup path, then exits),
`CANOPY_STARTUP_TIMING` present vs absent, alternating, identical arguments:
8 pairs → **+12.4 ms** median (4/8 favouring "present"); 12 pairs → **+53.9 ms**
median (8/4), range −218…+783 ms. The control cannot resolve anything below
~200 ms on this host, so it is quoted as what it is: **no detectable tax**, with
a structural bound — absent, each mark is one boolean test and nothing is
printed; present, one flushed line per stage, ~11 lines, tens of microseconds
each. More importantly, every arm of every campaign ran with the instrument
**on**, so its cost is common-mode in every paired difference in this document.

**Failure stays loud.** Every run in every campaign was required to print
`frame.first` before its timeout; a run that did not was an error, not a
sample. No run was dropped from any table: 8/8 and 8/8 in both orderings, 8/8
per panel per arm in the probe, 12/12 per arm in the instrument control.

---

## 7. Do the merged parts add?

**Yes on `frame.first`, with one caveat, and no on the mechanism.**

Arithmetic on the trunk pair (campaign 2, medians): #1162's part 1724.0 ms
(`before` − `pre1164`) plus #1164's part 96.5 ms (`pre1164` − `merged`) =
1820.5 ms; the direct pair (`before` − `merged`) is 1928.0 ms. Campaign 1:
1754.5 + 96.0 = 1850.5 against a direct 1840.0. The residual is smaller than the
±83 ms order bias measured in §6, so the two changes do not fight each other
and neither swallows the other: **on this host the merged result is the sum of
its parts within the noise.**

The caveat is that this additivity is partly a bookkeeping identity — the parts
were *measured* as three arms in one campaign, so their medians must nearly add.
What is not identity is where the milliseconds sit:

- **#1162 pre-paid part of #1164's bill.** It halved the eager panel leg
  (227 → 109 ms) by removing the scan that was inflating it. #1164 therefore
  removed 105 ms of panel leg on trunk, not the ~220 ms it would have removed
  had it landed before #1162. If #1164 had shipped first, its measured win would
  have been twice as large and its merged win would look half as good. Neither
  PR's number survives as "the" number for the other's tree.
- **#1164 did not just move work; it added work.** Startup lost 95.5 ms of
  construction; first open gained 116.0 ms of it, plus 26.5 ms of overlay-order
  and show work that used to happen at startup. Net across "launch + first open
  of both panels": **+37.5 ms of work**, not zero, and every millisecond of the
  increase lands on a keystroke instead of a launch.
- **The two PRs' absolute sums do not transfer.** 459 − 235 − 26 = 198 ms is
  arithmetically fine and empirically wrong here: on a contended host the same
  two changes are worth ~1.7 s + ~0.1 s, because the scan is I/O bound and the
  QML work is CPU bound, and contention does not inflate them equally. Anyone
  quoting a merged absolute must quote the host with it.

---

## 8. Claims that do not survive the merge

1. **#1164, "−26 ms median on `frame.first`".** Not reproducible as a
   `frame.first` result: paired sign 5/8 in one ordering and 3/8 in the other,
   both inside the 70–83 ms position bias of §6. The reproducible result is the
   leg it targeted: **−105 ms, 8/8, both orderings**. The PR's own leg number
   (−23.5 ms) is directionally right and quiet-host-sized.
2. **#1164, "~40 ms of a 226 ms first frame … removed".** On trunk the removed
   construction is 95.5 ms by its own stage marks (39.5 + 56.0), and the startup
   saving is 105 ms on the leg. The PR understates its own startup win and
   omits the bill: **+142.5 ms on the two first opens, +80.0 ms on Quick
   Controls alone**, 8/8.
3. **#1164, "frame.first −26 ms" as evidence the panels were the last cheap
   millisecond.** The measurement here says the panels were not merely moved:
   built while the window is live they cost 116.0 ms against 95.5 ms hidden.
   The cheap-millisecond framing was right about *where* the time was and wrong
   about it being free to relocate.
4. **#1162, "459 → 224 ms".** Holds as a ratio (2.33×), not as absolutes: 3320.5
   → 1004.0 ms here for both changes, 3320.5 → 1333.0 for #1162 alone. The scan
   is still the single largest item in the path when it is present, and its
   removal is still ~90 % of the merged win.
5. **Neither PR, and now on the record.** The first open of Quick Controls is
   ~2.4× slower than it was (`Ctrl+Alt+Q` 49 → 118 ms), Settings ~8× slower
   (8 → 67.5 ms), on the first press only. That is the risk #1164 introduced.

---

## 9. Limits

- One host, one session, saturated by another agent's VM. Every absolute is
  inflated and the first-open bill is quoted with a ×4 caveat. The paired
  results (105 ms leg, 8/8 true twice; +142.5 ms first open, 8/8) are the parts
  that transfer.
- `warm` only. `cold` would add the Qt per-user cache rebuild on both sides and
  does not change which side of the loop the panels are built on.
- The first-open probe opens the panel ~9 ms after `frame.first` inside one
  `singleShot`, i.e. the earliest moment a user could press the key. A human
  pressing it 30 s later, with the shell idle, may see a smaller number; the
  work is the same work, and the comparison eager vs lazy was made at the same
  instant in both trees.
- The probe dispatch is `QMetaObject::invokeMethod(shortcut, "activated")`, the
  same path the existing host self-tests use to press those shortcuts, and
  `DirectConnection`, so the build is inside the measured interval.

---

## 10. Pins and tree state

No product source, no QML, no asset and no test was changed by this work; the
diff is one document, one probe snippet, five scripts and the raw records. The
visual and asset pins are therefore untouched: `pin_audit.py check` reports
**48/48**. The two probe builds and the `before` arm are scratch worktrees under
the measuring agent's scratch directory and are not part of this branch; both
were reverted to their commits before the final rebuild, and `git status` in
each is clean.
