# State-matrix triage: the 523 untested shell states — 2026-12-06

Triage of every state `tools/qa/state_matrix.py` reports as `MISSING` for the
classic shell. The matrix enumerates 1,280 states and the change that added it
left 523 of them unreviewed: states with no test, no evidence file and no reason
they cannot happen.

Base: `cb7ee002` (trunk). The worktree sits at `d329855d`, whose
`tools/qa/state_matrix.py` and `tools/qa/state_claims.json` are byte-identical to
trunk — `git diff d329855d cb7ee002 -- tools/qa/state_matrix.py tools/qa/state_claims.json`
is empty — so the 523 is the trunk number, not a branch artefact.

This is a **static** result (`STATIC_SOURCE_ONLY`): every verdict comes from
reading QML and C++ constructors, not from running the shell. No runtime, VM or
screen-reader evidence is claimed (`NOT_RUN`). No test, matrix annotation or
claims-ledger entry was added: the 523 is unchanged by this document.

## The headline

**484 of 523 missing states (92.5%) are probably over-modelling, and the step reports `ok` on all 523 of them.**

Both halves are verified below. The step that owns this number is the foundation
recount, which prints and passes on the count it just measured:

```
$ python -c "from tools.qa import state_matrix_verify as v; \
             print(v.foundation_report())"
errors: ()
summary: 1280 total, 524 reachable, 756 impossible, 1 covered, 523 missing
```

and in the job itself (`tools/check_foundation.py:911-913`):

```
STEP state-matrix: ok — 1280 total, 524 reachable, 756 impossible, 1 covered, 523 missing
```

`ok` here means *honest and self-consistent*, not *complete*: the recount checks
that the ledger does not lie and that `docs/QUALITY.md` agrees with the tool. It
never asks how many states are `MISSING`, because nothing wires
`state_matrix.py --fail-on missing` into a job — `tools/doctor.py:64-65` records
exactly that gap ("no job runs `python tools/qa/state_matrix.py --fail-on
missing`; only a unit test does"). So the gate is green while 523 states have no
coverage, and that is the defect this document measures.

## Method

Three steps, each mechanical enough to re-run:

1. **Enumerate.** `sm.build_matrix(claims)` over the committed ledger gives
   1280 total / 524 reachable / 756 impossible / 1 covered / 523 missing.
   The 523 ids are the input to everything below; `triage_matrix.py:15` asserts
   the count before using it.
2. **Classify by constructor, not by intuition.** Ten ordered rules, first match
   wins, each naming the code that would have to exist for the state to be
   reachable. A state is `OVER` when a dimension value has *no* constructor in
   the compiled shell, `FAC` when the constructor exists but needs a facility
   this host lacks, `GAP` when nothing excludes it. Rules are disjoint and total
   (`triage_matrix.py:97-120`).
3. **Sample and audit.** 14 random states per panel stratum (5 × 14 = 70, seeded
   `20261206`) plus 13 deliberately hot states — dock, activation, refusal and
   the `OVER`/`IME` probes — for 83 audited rows. Each row was read against the
   cited code path by hand; the rule ids in the table are the audit.

The sample is **enriched on purpose**: the 13 hot states over-represent `GAP`,
so 10/83 (12.0%) is *not* an estimate of the missing-state mix. The projection
below uses only the 70 core draws, which are unbiased within each stratum.

### The rules

| rule | verdict | states | the constructor that is missing (or the facility) |
| --- | --- | ---: | --- |
| `NO-DRAG` | OVER | 130 | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| `MENU-IS-A-SCOPE` | OVER | 90 | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| `NO-SUBMENU` | OVER | 90 | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| `PANEL-OWNS-FOCUS` | OVER | 72 | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| `MENU-OWNS-FOCUS` | OVER | 60 | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| `PANEL-CLOSES-MENUS` | OVER | 24 | `closeUnownedOverlays()` calls `closeShellMenus()` on every panel open (`LauncherOverlay.qml:294,311`; `SettingsPanel.qml:420,484`; `NotificationCenter.qml:628,645`; `QuickControlsOverlay.qml:788`) |
| `GAP` | GAP | 21 | nothing excludes it — default verdict, not a positive proof |
| `IME` | FAC | 18 | needs an input-method engine + text-input protocol; `which ibus-daemon fcitx5 fcitx` is empty on this host and the fixture is `QT_QPA_PLATFORM=offscreen` |
| `NO-PANEL-SURFACE` | OVER | 10 | `hover-panel` with `panel=closed`: no flyout exists to hover; the bar is chrome (`Main.qml:113` `canopyTopBar`) — low confidence, may mean bar hover |
| `NO-TEXT-TARGET` | OVER | 4 | `input-method=active` needs a focused `TextField`; the shell has two (`LauncherOverlay.qml:542`, `PreviewWindow.qml:448`) and neither is reachable from this focus owner |
| `NO-LOCK-SURFACE` | OVER | 4 | the shell has no lock surface; the only `Locked` token is a host session label (`QuickControlsOverlay.qml:390`) |
| **total** | | **523** | |

The rows sum to 523: 484 OVER + 21 GAP + 18 FAC = 523, which is the missing count.
All QML paths are relative to `prototype/classic/`.

## The three-way split

| verdict | meaning | census (523) | census share | audited sample (83) |
| --- | --- | ---: | ---: | ---: |
| **OVER** | over-modelled (unreachable in the product) | 484 | 92.5% | 70 |
| **GAP** | reachable but untested | 21 | 4.0% | 10 |
| **FAC** | needs a facility this host lacks | 18 | 3.4% | 3 |
| **total** | | **523** | 100.0% | **83** |

The same split by panel, which is the shape of the problem:

| panel | missing | OVER | GAP | FAC |
| --- | ---: | ---: | ---: | ---: |
| closed | 108 | 92 | 10 | 6 |
| launcher | 104 | 98 | 3 | 3 |
| notifications | 104 | 98 | 3 | 3 |
| quick-controls | 104 | 98 | 3 | 3 |
| settings | 103 | 98 | 2 | 3 |

`OVER` is flat at 92-98 per panel while `GAP` moves in single digits. That is the
signature of a whole *dimension value* being unreachable, not a panel being
under-tested: `dragging` alone accounts for 130 states, `submenu` for 90 and
`open-unfocused` for 90 — 310 of the 523 between them.

### Why "probably"

Eight of the nine `OVER` rules rest on an absence that is checkable in one grep,
and each was checked: no `DragHandler`, no nested `Menu`, no lock surface, two
`TextField`s, five `MouseArea`s. The ninth is a judgement call:

`NO-PANEL-SURFACE` covers 10 states where `pointer=hover-panel` while
`panel=closed`. Read literally, the flyout does not exist, so the state cannot
occur. But an author may have meant "the pointer is over the bar or a panel
button", which is reachable. Those 10 are `OVER` at **low** confidence; the other
474 are high confidence. That is the whole of the hedge in the headline.

## Stratified extrapolation

The census above applies the rules to all 523. The independent estimate comes
from the 70 unbiased core draws: sample `GAP` per panel, scale to the stratum,
sum. Arithmetic, not a percentage of the whole:

| stratum | N (missing) | n (sampled) | GAP | rate = GAP/n | N × rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| closed | 108 | 14 | 0 | 0/14 = 0.000 | 108 × 0.000 = 0.00 |
| launcher | 104 | 14 | 0 | 0/14 = 0.000 | 104 × 0.000 = 0.00 |
| notifications | 104 | 14 | 1 | 1/14 = 0.071 | 104 × 0.071 = 7.43 |
| quick-controls | 104 | 14 | 1 | 1/14 = 0.071 | 104 × 0.071 = 7.43 |
| settings | 103 | 14 | 0 | 0/14 = 0.000 | 103 × 0.000 = 0.00 |
| **projected total** | **523** | **70** | **2** | | **14.86** |

`104 × 1/14 = 7.43` for each of the two strata that drew a `GAP`, so
`104 × 2/14 = 14.86` of 523, i.e. 2.8%, binomial sd
`sqrt(2 × 104² × (1/14)(13/14)/14) = 10.1`.

Cross-check: the rules applied to all 523 give **21** `GAP`, which is 0.6 sd
above the sample projection and inside its 68% interval. Sample and census
agree, so the 484 `OVER` is not an artefact of which states were audited.

The projection also says where the `GAP`s live: two panels hold all of them in
the sample (`notifications` and `quick-controls`, 1/14 each), while `closed`,
`launcher` and `settings` drew none. A per-panel estimate with n=14 is coarse —
hence the 10.1 sd on a 14.9 estimate — which is why the census, not the sample,
carries the headline.

## The sample: 83 states, 70 over-modelled, 10 reachable, 3 facility-bound

Each `OVER` and `GAP` row carries the code path that decides it. `FAC` rows carry
the facility instead, because the constructor exists and only the host is missing.
All QML paths are relative to `prototype/classic/`.

### reachable but untested — GAP (10 of 83)

| # | state | rule | theme | code path / evidence |
| ---: | --- | --- | --- | --- |
| 1 | `closed/none/hover-dock/dock-tile/unlocked/none` | — | dock | dock hover is live (`DockTile.qml:27` `hoverEnabled`, delegate `Main.qml:597`); a dock tile is a focusable `Button` that paints `activeFocus` (`DockTile.qml:42-45`) |
| 2 | `closed/none/hover-dock/window-content/unlocked/none` | — | dock, activation | dock hover is live (`DockTile.qml:27` `hoverEnabled`, delegate `Main.qml:597`); focus is handed to `Window.window.contentItem` (`QuickControlsOverlay.qml:941,980`) |
| 3 | `closed/none/idle/dock-tile/unlocked/none` | — | dock | a dock tile is a focusable `Button` that paints `activeFocus` (`DockTile.qml:42-45`) |
| 4 | `closed/none/idle/window-content/unlocked/none` | — | activation | focus is handed to `Window.window.contentItem` (`QuickControlsOverlay.qml:941,980`) |
| 5 | `closed/open-focused/hover-dock/overlays/unlocked/none` | — | dock, keyboard | `openMenuAt()` from a bar click (`ShellMenuPopupSet.qml:111`); dock hover is live (`DockTile.qml:27` `hoverEnabled`, delegate `Main.qml:597`) |
| 6 | `notifications/none/hover-panel/overlays/unlocked/none` | — | keyboard | open surface exists (`NotificationCenter.qml:911` `visible: opened`) |
| 7 | `quick-controls/none/hover-panel/overlays/unlocked/none` | — | keyboard, refusal | open surface exists (`QuickControlsOverlay.qml:1004` `visible: opened`) |
| 8 | `quick-controls/none/idle/overlays/unlocked/none` | — | keyboard, refusal | open panel root is `visible/focus: opened` (`QuickControlsOverlay.qml:1004`) |
| 9 | `settings/none/hover-dock/overlays/unlocked/none` | — | dock, keyboard, refusal | open panel root is `visible/focus: opened` (`SettingsPanel.qml:766`); dock hover is live (`DockTile.qml:27` `hoverEnabled`, delegate `Main.qml:597`) |
| 10 | `settings/none/hover-panel/overlays/unlocked/none` | — | keyboard, refusal | open surface exists (`SettingsPanel.qml:766` `visible: opened`) |

### needs a facility this host lacks — FAC (3 of 83)

| # | state | rule | theme | code path / evidence |
| ---: | --- | --- | --- | --- |
| 1 | `closed/none/idle/window-content/unlocked/active` | IME | keyboard, activation | needs an input-method engine + text-input protocol; `which ibus-daemon fcitx5 fcitx` is empty on this host and the fixture is `QT_QPA_PLATFORM=offscreen` |
| 2 | `closed/open-focused/hover-dock/overlays/unlocked/active` | IME | dock, keyboard | needs an input-method engine + text-input protocol; `which ibus-daemon fcitx5 fcitx` is empty on this host and the fixture is `QT_QPA_PLATFORM=offscreen` |
| 3 | `launcher/none/idle/overlays/unlocked/active` | IME | keyboard | needs an input-method engine + text-input protocol; `which ibus-daemon fcitx5 fcitx` is empty on this host and the fixture is `QT_QPA_PLATFORM=offscreen` |

### over-modelled (unreachable in the product) — OVER (70 of 83)

| # | state | rule | theme | code path / evidence |
| ---: | --- | --- | --- | --- |
| 1 | `closed/none/dragging/none/unlocked/active` | NO-DRAG | keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 2 | `closed/none/hover-dock/dock-tile/unlocked/active` | NO-TEXT-TARGET | dock, keyboard | `input-method=active` needs a focused `TextField`; the shell has two (`LauncherOverlay.qml:542`, `PreviewWindow.qml:448`) and neither is reachable from this focus owner |
| 3 | `closed/none/hover-panel/none/unlocked/none` | NO-PANEL-SURFACE | — | `hover-panel` with `panel=closed`: no flyout exists to hover; the bar is chrome (`Main.qml:113` `canopyTopBar`) — low confidence, may mean bar hover |
| 4 | `closed/none/idle/overlays/locked/none` | NO-LOCK-SURFACE | keyboard, session-lock | the shell has no lock surface; the only `Locked` token is a host session label (`QuickControlsOverlay.qml:390`) |
| 5 | `closed/open-focused/dragging/window-content/unlocked/active` | NO-DRAG | keyboard, activation | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 6 | `closed/open-focused/hover-panel/dock-tile/unlocked/none` | MENU-OWNS-FOCUS | dock, keyboard | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| 7 | `closed/open-unfocused/hover-dock/overlays/unlocked/none` | MENU-IS-A-SCOPE | dock, keyboard | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 8 | `closed/open-unfocused/hover-panel/window-content/unlocked/active` | MENU-IS-A-SCOPE | keyboard, activation | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 9 | `closed/open-unfocused/idle/window-content/unlocked/none` | MENU-IS-A-SCOPE | keyboard, activation | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 10 | `closed/submenu/hover-dock/window-content/unlocked/active` | NO-SUBMENU | dock, keyboard, activation | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 11 | `closed/submenu/hover-panel/dock-tile/unlocked/active` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 12 | `closed/submenu/idle/dock-tile/unlocked/none` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 13 | `closed/submenu/idle/window-content/unlocked/active` | NO-SUBMENU | keyboard, activation | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 14 | `launcher/none/dragging/window-content/unlocked/none` | NO-DRAG | activation | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 15 | `launcher/none/hover-panel/none/unlocked/none` | PANEL-OWNS-FOCUS | — | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 16 | `launcher/open-focused/hover-dock/dock-tile/unlocked/none` | MENU-OWNS-FOCUS | dock, keyboard | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| 17 | `launcher/open-focused/hover-dock/overlays/unlocked/none` | PANEL-CLOSES-MENUS | dock, keyboard | `closeUnownedOverlays()` calls `closeShellMenus()` on every panel open (`LauncherOverlay.qml:294,311`; `SettingsPanel.qml:420,484`; `NotificationCenter.qml:628,645`; `QuickControlsOverlay.qml:788`) |
| 18 | `launcher/open-focused/idle/dock-tile/unlocked/none` | MENU-OWNS-FOCUS | dock, keyboard | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| 19 | `launcher/open-unfocused/dragging/overlays/unlocked/active` | NO-DRAG | keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 20 | `launcher/open-unfocused/dragging/overlays/unlocked/none` | NO-DRAG | keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 21 | `launcher/open-unfocused/hover-dock/dock-tile/unlocked/none` | MENU-IS-A-SCOPE | dock, keyboard | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 22 | `launcher/submenu/dragging/dock-tile/unlocked/active` | NO-DRAG | dock, keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 23 | `launcher/submenu/dragging/dock-tile/unlocked/none` | NO-DRAG | dock, keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 24 | `launcher/submenu/dragging/overlays/unlocked/active` | NO-DRAG | keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 25 | `launcher/submenu/hover-dock/window-content/unlocked/none` | NO-SUBMENU | dock, keyboard, activation | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 26 | `launcher/submenu/hover-panel/dock-tile/unlocked/none` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 27 | `launcher/submenu/idle/overlays/unlocked/active` | NO-SUBMENU | keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 28 | `launcher/submenu/idle/overlays/unlocked/none` | NO-SUBMENU | keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 29 | `notifications/none/dragging/overlays/unlocked/none` | NO-DRAG | keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 30 | `notifications/none/hover-dock/dock-tile/unlocked/none` | PANEL-OWNS-FOCUS | dock | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 31 | `notifications/none/hover-panel/dock-tile/unlocked/none` | PANEL-OWNS-FOCUS | dock | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 32 | `notifications/none/idle/none/unlocked/active` | PANEL-OWNS-FOCUS | keyboard | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 33 | `notifications/open-focused/dragging/overlays/unlocked/active` | NO-DRAG | keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 34 | `notifications/open-focused/hover-dock/dock-tile/unlocked/none` | MENU-OWNS-FOCUS | dock, keyboard | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| 35 | `notifications/open-focused/hover-panel/window-content/unlocked/none` | MENU-OWNS-FOCUS | keyboard, activation | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| 36 | `notifications/open-focused/idle/dock-tile/unlocked/active` | MENU-OWNS-FOCUS | dock, keyboard | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| 37 | `notifications/open-unfocused/hover-dock/overlays/unlocked/active` | MENU-IS-A-SCOPE | dock, keyboard | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 38 | `notifications/submenu/dragging/overlays/unlocked/none` | NO-DRAG | keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 39 | `notifications/submenu/hover-dock/dock-tile/unlocked/active` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 40 | `notifications/submenu/hover-dock/dock-tile/unlocked/none` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 41 | `notifications/submenu/hover-dock/overlays/unlocked/active` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 42 | `notifications/submenu/hover-dock/window-content/unlocked/none` | NO-SUBMENU | dock, keyboard, activation | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 43 | `quick-controls/none/dragging/dock-tile/unlocked/active` | NO-DRAG | dock, keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 44 | `quick-controls/none/dragging/none/unlocked/active` | NO-DRAG | keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 45 | `quick-controls/none/hover-panel/window-content/unlocked/none` | PANEL-OWNS-FOCUS | activation | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 46 | `quick-controls/open-focused/dragging/overlays/unlocked/active` | NO-DRAG | keyboard, refusal | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 47 | `quick-controls/open-focused/hover-panel/dock-tile/unlocked/none` | MENU-OWNS-FOCUS | dock, keyboard | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| 48 | `quick-controls/open-unfocused/dragging/window-content/unlocked/none` | NO-DRAG | keyboard, activation | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 49 | `quick-controls/open-unfocused/hover-dock/overlays/unlocked/none` | MENU-IS-A-SCOPE | dock, keyboard, refusal | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 50 | `quick-controls/open-unfocused/hover-dock/window-content/unlocked/none` | MENU-IS-A-SCOPE | dock, keyboard, activation | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 51 | `quick-controls/open-unfocused/hover-panel/dock-tile/unlocked/none` | MENU-IS-A-SCOPE | dock, keyboard | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 52 | `quick-controls/open-unfocused/idle/dock-tile/unlocked/none` | MENU-IS-A-SCOPE | dock, keyboard | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 53 | `quick-controls/submenu/dragging/dock-tile/unlocked/none` | NO-DRAG | dock, keyboard | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 54 | `quick-controls/submenu/hover-panel/dock-tile/unlocked/none` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 55 | `quick-controls/submenu/hover-panel/window-content/unlocked/active` | NO-SUBMENU | keyboard, activation | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 56 | `settings/none/hover-dock/dock-tile/unlocked/active` | PANEL-OWNS-FOCUS | dock, keyboard | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 57 | `settings/none/hover-dock/dock-tile/unlocked/none` | PANEL-OWNS-FOCUS | dock | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 58 | `settings/none/hover-dock/none/unlocked/none` | PANEL-OWNS-FOCUS | dock | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 59 | `settings/none/idle/dock-tile/unlocked/none` | PANEL-OWNS-FOCUS | dock | `claimOverlayFocus()` -> `focusFirst()` -> `targets[0].forceActiveFocus()` (`LauncherOverlay.qml:375,349`) and `onTabPressed` is consumed (`LauncherOverlay.qml:468-475`); mirrored at `SettingsPanel.qml:580`, `NotificationCenter.qml:746`, `QuickControlsOverlay.qml:876` |
| 60 | `settings/open-focused/hover-dock/dock-tile/unlocked/active` | MENU-OWNS-FOCUS | dock, keyboard | `component PremiumMenu: Menu` (`ShellMenuPopupSet.qml:164`), opened only through `openMenuAt()` (`ShellMenuPopupSet.qml:111`); a visible popup owns the scope |
| 61 | `settings/open-focused/hover-panel/overlays/unlocked/none` | PANEL-CLOSES-MENUS | keyboard, refusal | `closeUnownedOverlays()` calls `closeShellMenus()` on every panel open (`LauncherOverlay.qml:294,311`; `SettingsPanel.qml:420,484`; `NotificationCenter.qml:628,645`; `QuickControlsOverlay.qml:788`) |
| 62 | `settings/open-unfocused/hover-dock/dock-tile/unlocked/active` | MENU-IS-A-SCOPE | dock, keyboard | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 63 | `settings/open-unfocused/hover-panel/dock-tile/unlocked/active` | MENU-IS-A-SCOPE | dock, keyboard | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 64 | `settings/open-unfocused/hover-panel/overlays/unlocked/none` | MENU-IS-A-SCOPE | keyboard, refusal | the matrix's own `MENU_FOCUS` rule (`tools/qa/state_matrix.py:118-122`): a `Menu` popup is its own focus scope, so `open` + `unfocused` has no constructor |
| 65 | `settings/submenu/dragging/overlays/unlocked/none` | NO-DRAG | keyboard, refusal | no `DragHandler` or `drag.target` under `prototype/classic/`; the only five `MouseArea`s are dismiss scrims (`LauncherOverlay.qml:514`, `NotificationCenter.qml:926`, `PreviewWindow.qml:610`, `QuickControlsOverlay.qml:1015`, `SettingsPanel.qml:781`) |
| 66 | `settings/submenu/hover-dock/dock-tile/unlocked/active` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 67 | `settings/submenu/hover-panel/dock-tile/unlocked/active` | NO-SUBMENU | dock, keyboard | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 68 | `settings/submenu/hover-panel/overlays/unlocked/none` | NO-SUBMENU | keyboard, refusal | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 69 | `settings/submenu/hover-panel/window-content/unlocked/active` | NO-SUBMENU | keyboard, activation | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |
| 70 | `settings/submenu/idle/overlays/unlocked/active` | NO-SUBMENU | keyboard, refusal | six flat `PremiumMenu`s (`ShellMenuPopupSet.qml:314,350,371,414,445,470`); no nested `Menu` and no `submenu` token anywhere in the shell |

## The three states worth testing first

Ranked by blast radius per test written, not by how odd they look. All three are
`GAP`. The first is from the census survivors rather than the 83-row sample (the
sample drew 14 of the 108 `closed` states and missed it); the other two are GAP
rows 1 and 10 in the table above.

**1. `closed/none/idle/none/unlocked/none` — the shell at rest.**

Nothing open, nothing focused, no hover. It looks trivial and is the state every
other test silently assumes: the 756 `IMPOSSIBLE` verdicts rest on the premise that
panels and menus are *presentations* a resting shell can return from. If a close
path leaves an overlay `visible: opened` (`LauncherOverlay.qml:465`,
`SettingsPanel.qml:766`) or leaves `activeFocusItem` inside an overlay, every
later assertion inherits it and the impossibility proofs are unsound. One test:
start the fixture, assert no overlay root is visible and focus is the shell root.
It gate-keeps the other 522.

**2. `settings/none/hover-panel/overlays/unlocked/none` — the refusal path.**

Settings open, pointer over the panel's own surface. This is where a panel
mistakes a hover inside itself for an outside click: the dismiss scrim is a
separate `MouseArea` (`SettingsPanel.qml:781`) under a `visible: opened` root
(`SettingsPanel.qml:766`), and no matrix claim covers hovering a control
(`SettingsPanel.qml:1056`) without closing the panel — this state is `MISSING`. It
is also the panel with the least coverage: its only covered state is
`settings/none/idle/overlays/unlocked/none`, the one with no pointer at all.

**3. `closed/none/hover-dock/dock-tile/unlocked/none` — two halos, one tile.**

A dock tile is hovered *and* focused at once. `DockTile.qml:42-45` paints two
different things from the same rectangle: fill from `hovered`, a 2px border from
`activeFocus`. This is the only state where both are true, so it is the only one
that can show a hover halo masking a focus ring — the exact defect a keyboard user
sees as "the dock has no focus". It needs no new fixture: hover with the pointer,
Tab to the tile, assert `activeFocus` and that the border is drawn.

Runner-up: `quick-controls/none/idle/overlays/unlocked/none` — quick controls open
with the pointer parked, the state where Escape precedence between the panel and
its own dismiss handler is decided (`QuickControlsOverlay.qml:876,1004`).

## Caveats

- `GAP` means **not excluded**, not **proven reachable**. The default branch of
  the rule set is `GAP` (`triage_matrix.py:119-120`), so a state falls there by
  surviving every rule. The 21 census rows were read by hand; the 10 sampled rows
  are the audited subset. Treat the other 11 as the next block to read, not as
  settled.
- `FAC` is not a defect in the product: 18 states are reachable on a host with an
  input method. They are unreachable *here*, which is why they are not `GAP`.
- Percentages are of the 523 missing states, not of the 1,280-cell matrix. As a
  share of all reachable states the same 484 `OVER` is 92.4% of 524.
- The verdicts are line-based. If the QML moves, the paths move; they were
  verified at `d329855d` and the pin audit reports 48 pins, 48 `MATCH`, 0
  `MISMATCH` at that commit, so the shell under review is the pinned one.

## Reproduce

```sh
cd C:/Users/X1/scratch/wt-statematrix-triage-20261206
python C:/Users/X1/AppData/Local/hermes/cache/scratch/triage_matrix.py   # rules, census, extrapolation
python C:/Users/X1/AppData/Local/hermes/cache/scratch/make_table.py      # the sample table
python -c "from tools.qa import state_matrix_verify as v; print(v.foundation_report())"
python tools/qa/pin_audit.py                                             # 48/48
```

`triage_matrix.py` asserts `matrix.missing == 523` before it prints anything, so
it fails loudly rather than reporting a different matrix.
