# The 18 facility-bound states: one facility, five closed, thirteen mis-ruled — 2026-12-06

Follow-up to `docs/evidence/state-matrix-triage-20261206.md`, which classified
523 `MISSING` states as 484 over-modelled, 21 reachable-but-untested and 18
"needing a facility this host lacks". This note is about the 18.

**Headline: the 18 need one facility, not eighteen — a QPA input context — and
that facility is buildable on this host. Five of the states are now measured by
real tests. The other thirteen are not facility-bound at all: they are
over-modelled, and the triage's `IME` rule is why.**

Base: `3508fa40` (trunk). Pins 48/48 `MATCH`, 0 `MISMATCH` before and after
this change; `prototype/classic` is untouched.

## The 18

Every one of them is `input-method=active`. The dimension order is
`panel/menu/pointer/focus/session/input-method`:

| # | state | classification | why |
| ---: | --- | --- | --- |
| 1 | `closed/none/idle/window-content/unlocked/active` | **closed here** | Files window search field composing, no shell panel open |
| 2 | `closed/none/hover-dock/window-content/unlocked/active` | **closed here** | same, pointer on a dock tile |
| 3 | `launcher/none/idle/overlays/unlocked/active` | **closed here** | launcher search field composing |
| 4 | `launcher/none/hover-dock/overlays/unlocked/active` | **closed here** | same, pointer on a dock tile |
| 5 | `launcher/none/hover-panel/overlays/unlocked/active` | **closed here** | same, pointer inside the launcher card |
| 6 | `closed/none/idle/overlays/unlocked/active` | unobtainable as stated | every panel is closed, so no overlay owns focus — see (a) |
| 7 | `closed/none/hover-dock/overlays/unlocked/active` | unobtainable as stated | same contradiction, pointer on the dock — (a) |
| 8 | `closed/open-focused/hover-dock/overlays/unlocked/active` | unobtainable as stated | an open menu is its own focus scope — (b) |
| 9 | `closed/open-focused/idle/overlays/unlocked/active` | unobtainable as stated | same, no pointer — (b) |
| 10 | `notifications/none/idle/overlays/unlocked/active` | unobtainable as stated | no text input in the panel — (c) |
| 11 | `notifications/none/hover-dock/overlays/unlocked/active` | unobtainable as stated | (c) |
| 12 | `notifications/none/hover-panel/overlays/unlocked/active` | unobtainable as stated | (c) |
| 13 | `quick-controls/none/idle/overlays/unlocked/active` | unobtainable as stated | (c) |
| 14 | `quick-controls/none/hover-dock/overlays/unlocked/active` | unobtainable as stated | (c) |
| 15 | `quick-controls/none/hover-panel/overlays/unlocked/active` | unobtainable as stated | (c) |
| 16 | `settings/none/idle/overlays/unlocked/active` | unobtainable as stated | (c) |
| 17 | `settings/none/hover-dock/overlays/unlocked/active` | unobtainable as stated | (c) |
| 18 | `settings/none/hover-panel/overlays/unlocked/active` | unobtainable as stated | (c) |

Nothing lands in the "obtainable in CI but not here" column: the mechanism that
makes 1-5 work is the same one a CI box needs, so a state is either testable in
both places or in neither. (The probe needs Qt's private Gui headers and `moc`;
where an image lacks them the tests **skip**, they never pass.)

### (a) `closed/…/overlays/…` — a closed overlay that holds focus

`focus=overlays` means the overlay layer owns the keyboard. With `panel=closed`
and `menu=none` there is no open surface to own it. The close path is measured,
not assumed: the rest test added in `#1208`
(`tests/test_c100_classic_state_gaps.py`) opens and closes all four overlays and
asserts focus returns to the window root every time. For the state
to exist, a hidden overlay would have to stay in the focus chain — which is the
residue defect that test exists to catch.

### (b) `closed/open-focused/…/overlays/…` — a menu that reports overlay focus

An open `Menu` popup is its own focus scope (the matrix's own `MENU_FOCUS`
rule, `tools/qa/state_matrix.py:118-122`; `ShellMenuPopupSet.qml:164`
`component PremiumMenu: Menu`). `menu=open-focused` with `focus=overlays` is a
self-contradiction. The triage's `MENU-OWNS-FOCUS` rule only fires when
`focus` is `dock-tile` or `window-content`, so these two slipped past it.

### (c) the nine panel states — `input-method=active` with no text input

`NO-TEXT-TARGET` in the triage says `input-method=active` needs a focused text
input, but the rule only inspects the `focus` dimension: `focus=overlays`
passes, and the overlay's *contents* are never asked. The shell has exactly two
`TextField`s — `LauncherOverlay.qml:545` and `PreviewWindow.qml:448` — and
neither lives in `NotificationCenter.qml`, `SettingsPanel.qml` or
`QuickControlsOverlay.qml`. With focus in one of those panels no input context
can attach, so the state is byte-for-byte its `input-method=none` twin: a test
that "passed" it would be asserting that nothing happens, which is the
tautology the matrix exists to prevent.

Read as a *session-level* flag ("the user has an IME switched on") the nine are
reachable, but the product has no branch that reads it; the dimension is only
observable where a text input can take an input context. Either the matrix
splits `input-method` into `engine` and `composing`, or these nine move to
`NO-TEXT-TARGET`. That is a matrix change, not a test, and is left open here.

## What the facility actually is

An input method reaches a Qt application through exactly one seam:
`QPlatformInputContext`. IBus and fcitx both implement it; the platform plugin
constructs it from `QT_IM_MODULE`. So the facility is a shared object and a
key, not a daemon, a D-Bus session or a display server.

`tools/qa/classic_ime_facility_probe.py` builds that shared object
(`tools/qa/classic_ime_facility_probe.py:PLUGIN_SOURCE`) and loads it the same
way a real engine is loaded. The context speaks `QInputMethodEvent`
(preedit/commit) to whatever `QGuiApplication::focusObject()` is, and
`filterEvent` intercepts keys while composing. The shell cannot tell it from
fcitx: no QML is mocked, the components are imported by directory and rendered
in an offscreen `QQuickView` with `QT_QUICK_BACKEND=software`, and the pixels
are grabbed from the window.

The probe also compiles the product's real `FileModel` and registers it as
`Canopy.Classic` so `PreviewWindow.qml` loads as it does in the product. It is
not a double.

## The five closed

| state | test | what is measured |
| --- | --- | --- |
| `launcher/none/idle/overlays/unlocked/active` | `LauncherSearchComposing` | preedit in the field, `searchQuery` still empty, grid count unchanged, preedit painted (711 px), commit `Fi` filters the grid 6 → 1 |
| `launcher/none/hover-dock/overlays/unlocked/active` | `LauncherHoverDockComposing` | the dock tile really is hovered under the open panel (`hovered=1`), focus stays in the search field, composition survives, the grid still does not filter |
| `launcher/none/hover-panel/overlays/unlocked/active` | `LauncherHoverPanelComposing` | pointer inside the launcher card: panel stays open, no dock hover is reported, composition and focus survive |
| `closed/none/idle/window-content/unlocked/active` | `PreviewSearchComposing` | Files search composing: `preview.searchQuery` (the string handed to `setSearch`) unchanged, commit reaches it, focus retained |
| `closed/none/hover-dock/window-content/unlocked/active` | `PreviewHoverDockComposing` | same with the pointer on the dock: hover does not take focus from the field |

Each test is one `assert_passes` against the probe's classifier (the pattern
`#1208` proved): one function per state family carries the per-leg assertions,
the test module only names the legs it wants to fail loudly on.

### Mutation proofs (RED)

Each mutation is applied to a scratch copy of `prototype/classic` and measured
through `--classic`; the pinned tree is never edited.

| mutation | applied to | state | RED result |
| --- | --- | --- | --- |
| M1 `searchQuery` aliases `searchField.displayText` | `LauncherOverlay.qml` | launcher idle | `query_during='にほ'` — the grid filters on candidate text |
| M2 `onHoveredChanged: if (hovered) tile.forceActiveFocus()` | `DockTile.qml` | launcher hover-dock | `focus_after_hover_is_search=False`, composition and commit lost |
| M3 `onTextChanged: preview.setSearch(text)` → `onDisplayTextChanged: preview.setSearch(displayText)` | `PreviewWindow.qml` | preview idle | `query_during='にほ'`, `text_after_commit='にほふa'` — the preedit reaches the file model and is written back into the field |
| M4 scrim gains `hoverEnabled: true; onEntered: launcher.closeLauncher()` | `LauncherOverlay.qml` | launcher hover-panel | `opened=False`, `opened_after_hover=False` |

M3 is the interesting one: the first draft kept `onTextChanged:
preview.setSearch(displayText)` and the test **passed**, because `onTextChanged`
does not fire while the preedit is composed — the *signal*, not the argument,
is what protects the file list. The mutation above moves the preedit onto the
trigger and is caught. A test that only asserted the argument would have been
satisfied by an inert change; this one is not.

## What remains

* 13 states: 9 reclassify to `NO-TEXT-TARGET` (c), and 4 are focus-scope
  contradictions — 2 need a closed overlay to own focus (a), 2 need an open
  menu to report overlay focus (b). No test can close them without changing the
  shell so that the state becomes real.
* The claims-ledger entry is a separate change on this branch
  (`test/classic-ime-claims-20261206`): it registers these five against
  `tests/test_c100_classic_ime_facility.py`, so the matrix reports 6 `COVERED` /
  518 `MISSING` instead of 1 / 523. This note did not flip them itself because
  the counted total lives in modules and documents this evidence change does
  not own.

## Budget

* `tests/test_c100_classic_ime_facility.py`: 5 test methods, **42 counted code
  lines** (`collect_suite_cost`, AST statements in `tests/test_*.py`).
* Before this branch: 10,139 methods / 91,563 code lines — 57 lines of headroom
  under the 91,620 ceiling.
* After: 10,144 methods / **91,605 code lines** — 15 lines of headroom, no
  violation, **no reclaim needed**. The probe lives in `tools/qa/`, which the
  budget does not count.
* Runtime: 139 s for the module in one process (one probe build, five scenes).
  That is the honest price of compiling the probe, the real `FileModel` and the
  input-method plugin; it is not hidden by the per-test timing estimate.
* The ledger registration adds 3 counted lines (the preview case now asserts
  the probe reported facts, plus one guard assertion): 44 lines in the module,
  10,150 methods / **91,640 code lines**, 18 lines of headroom under the moved
  91,658 ceiling. `BASELINE_CODE_LINES` moves by the measured +35 so the 10%
  allowance is unchanged and no allowance was raised.

## Reproduce

```sh
python -m unittest tests.test_c100_classic_ime_facility -v   # 5 tests, ~88 s
python tools/qa/classic_ime_facility_probe.py --mode launcher-idle
python tools/qa/classic_ime_facility_probe.py --mode preview-hover-dock --json
python tools/qa/pin_audit.py                                  # 48/48
```

The probe exits 3 when no Qt 6 C++ toolchain is present, and the tests skip on
that code — they cannot pass without the measurement.
