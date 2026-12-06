# QML dead sweep — 2026-12-06

Scope: `prototype/classic/*.qml` (14 files, 6,965 lines) on trunk
`integration/canopy-plasma6-20261127` at the base named in the PR. C++ dead
code had its own sweep; this is the QML equivalent, held to the same rule: an
item leaves only when a graph plus a `git grep` over QML **and** C++ proves no
edge reaches it.

## Method

1. Parse every `prototype/classic/*.qml` for declarations: `property`
   (including `alias` and `readonly`), `signal`, `function`, `id`. 593
   declarations in 14 files.
2. Count word-boundary occurrences of each declared name in the same tree with
   comments stripped, excluding the declaration line. A name with zero other
   occurrences is a candidate; a name whose only occurrences are writes is a
   candidate too.
3. Eliminate each candidate against dynamic access: `main.cpp` for
   `setProperty`, `QMetaObject::invokeMethod`, `findChild`, `objectName`
   literals and `property("…")` reads; the test tree for QML evaluated by
   string; the pin tables for a literal that names the item.

The graph has 24 candidates: 23 declarations with no other occurrence and one
write-only property. Step 3 keeps 16 of them and removes eight. Six of the
eight came from the graph; the two adapter projections `running` and `active`
came from the step-3 grep instead, because those common names collide with
unrelated `running:`/`active:` properties in other files and so never showed as
zero-reference in the graph.

## Removed, with the edge that proved each one dead

| # | Item | Evidence |
|---|---|---|
| 1 | `WindowActivationIndicators.qml` — `function running(appId)` | `git grep -n 'canopyWindowActivation\.'` over all QML: no hit. `git grep -n '"running"' prototype/classic/*.cpp`: no hit. Host reads only `indicatorsAvailable` and `sequence` (`main.cpp:3800-3801`, `8338`, `8404`) and calls `WindowActivationState::isRunning` directly. |
| 2 | same file — `function active(appId)` | Same edge; the host calls `state.isActive(name)` at `main.cpp:3813`, never the adapter. |
| 3 | same file — `function activation(appId, originApp)` | Same edge; the host calls `state.resolveActivation(...)` at `main.cpp:3815`. The adapter's remaining `activationForWindow` is the variant the pins name and is kept. |
| 4 | `NotificationCenter.qml` — `property string panelStatus` plus its two assignments | Write-only: the three occurrences are the declaration, `clearPanel()` and `readFromModel()`. No read in QML, no `property("panelStatus")` in C++, no pin. Its sibling `panelStatusLine` is read at line 465 and stays. |
| 5 | `LauncherOverlay.qml` — `id: gridSurface` | `git grep -nw gridSurface` in the whole tree: the declaration and nothing else. The element keeps `objectName: "canopyLauncherGridSurface"`, which the host does use. |
| 6 | `PreviewWindow.qml` — `id: closePreviewButton` | Same grep: declaration only. The element keeps `objectName: "canopyPreviewClose"` (`main.cpp` and the compiled runtime self-test resolve that name). |
| 7 | `PreviewWindow.qml` — `id: contentArea` | Declaration only. Its anchors are relative to `parent`/`toolbar`/`statusBar`, not to itself. |
| 8 | `QuickControlsOverlay.qml` — `id: controlRow` | Declaration only. The delegate keeps `objectName: "canopyQuickControlRow"`, which the host looks up. |

Removing an `id` is safe against C++ by construction: ids are QML-local and not
addressable through `findChild`, which matches `objectName` only. Each of the
four elements was left with its `objectName`, and
`tests/test_c100_qml_dead_sweep.py` asserts that.

## Rejected: candidates the graph flagged and the sweep kept

| Item | Why it stays |
|---|---|
| `ClockLabel.qml` `refreshScheduled` | Read from C++ by string: `main.cpp:9460` `clock->property("refreshScheduled")`. |
| `ClockLabel.qml` `function onStateChanged()` | Not a callable: it is the handler for `Connections { target: Qt.application }`. The engine calls it. |
| `DockTile.qml` `roundedArtActive` | `DockTile.qml` is owner-gated frozen bytes. Untouched, dead or not. |
| `DockTile.qml` `iconReady` | Read at `main.cpp:3774` and pinned as a literal by `tests/test_classic_source.py:42`. |
| `LauncherOverlay.qml` `moveSelection(delta)` | Called by QML evaluated from `tests/test_classic_launcher_search.py:157`. No source edge; a live test edge. |
| `Main.qml` `ownerIconsPreviewActive` | Read at `main.cpp:7700` and pinned by `tests/test_classic_default_owner_icons_optin_128c973.py:240`. Outside the frozen dock block, but reachable. |
| `NotificationCenter.qml` `captureArrivals()` | `QMetaObject::invokeMethod(centre, "captureArrivals")` from the notification tests. |
| `NotificationCenter.qml` `id: emptyState`, `id: allDismissedState` | `tests/test_c100_notification_state_probe.py` slices the file between these id names. Deleting an id a test uses as a text anchor is a pin change, not dead code. |
| `QuickControlsOverlay.qml` `toggleControls()` | `main.cpp:6577` invokes it; the overlay-registry tests name it as the quick-controls handler. |
| `SettingsPanel.qml` `rowCount` | Read from C++ by string at `main.cpp:6734` and asserted at `main.cpp:8890` (`!= 8`). |
| `SettingsPanel.qml` `togglePanel()` | In the overlay registry map (`tests/test_c100_overlay_arbitration.py`, `test_c100_overlay_registry_gate.py`); `main.cpp:1545` documents why the host calls `openPanel()` instead. |
| `Theme.qml` `backgroundTop`, `backgroundBottom`, `indicator`, `tileSize` | No QML reads them, but `Theme.qml` is in `PROTECTED_FILES` (`tools/qa/pin_audit.py`, `tests/test_c100_pin_audit.py:60`) and every one of these literals is asserted by a pin: `tests/test_classic_preview_scrollbar_theme.py:51`, `tests/test_classic_source.py:29`, `tests/test_classic_qt_source.py:51`, `tests/test_agent55_visual_defect_regression.py:125`. See the ghost notes below. |
| `Wallpaper.qml` `landscapeActive` | Wallpaper is owner-gated; the literal is also pinned by `tests/test_classic_quick_controls_state.py:647`. |
| `WindowActivationIndicators.qml` `activationForWindow(...)` | No caller, but `tests/test_nd037_window_reference_compiled_wiring.py:106` pins the signature. Kept; reported below. |

## Traps this sweep hit and how they were cleared

- **`FolderTile` is not dead.** A type-declaration scan sees no `FolderTile {`
  at the start of a line; the instantiation is `delegate: FolderTile {` inside
  `PreviewWindow.qml:533`. Counting only top-level type uses would have deleted
  a live component and its eight rendered tiles. The instantiation check was
  widened to `delegate:`/`source:`/`Loader` forms before anything was removed.
- **The lazy factories of #1164** (`QuickControlsOverlay.qml`,
  `SettingsPanel.qml`) are loaded by URL from `main.cpp:7752` and `7864` and are
  not referenced at QML level. They were never candidates.
- **`WindowActivationIndicators.qml`** is instantiated by `QQmlComponent` at
  `main.cpp:7389-7396` and exposed as the context property
  `canopyWindowActivation`. The file stays; only the three projection functions
  with no caller left.
- **`ShellMenuPopupSet.qml`** is reached through `Loader { source:
  "ShellMenuPopupSet.qml" }` in `ShellMenuBar.qml:33-36`, pinned by
  `tests/test_classic_preview_scrollbar_theme.py:66`.

## Ghosts: pins that describe things nothing reaches

Reported, not re-pinned, as the task requires. Each is a pin over a name that
the tree no longer (or never) calls.

1. `WindowActivationIndicators.qml` — `readonly property int liveWindowCount`,
   `function referenceStatus(...)`, `function activationForWindow(...)` are all
   pinned by `tests/test_nd037_window_reference_compiled_wiring.py:104-106`.
   None has a QML or C++ caller; the host reads `indicatorsAvailable` and
   `sequence` and calls `WindowActivationState` directly. They are the QML face
   of a contract that only the pin still observes.
2. `Theme.qml` — `backgroundTop`, `backgroundBottom` and `indicator` are not
   read by any QML file. `tileSize` is read only by Python pins that recompute
   dock geometry. Every one of these literals is pinned.
3. Signals emitted with no in-tree handler, each pinned as a surface:
   `LauncherOverlay.qml` `applicationSelected` (emitted at line 525, pinned by
   `tests/test_classic_desktop_integration.py:84` and
   `tests/test_c100_dock_intent_coverage.py:330`), `SettingsPanel.qml`
   `preferenceChanged` and `preferenceSaveFailed` (emitted at lines 391/396,
   pinned by `tests/test_c100_dock_intent_coverage.py:976` and
   `tests/test_c100_preferences_store.py:942`). The host connects to
   `SettingsPreferencesBridge::preferenceChanged`, not to the QML signal.

Deleting any of these would leave its pin asserting a line that no longer
exists, which is a pin decision for the owner, not a dead-code sweep.

> Follow-up (2026-12-06): `docs/evidence/qml-ghost-pins-removal-20261206.md`
> decided these. Item 1 and the `preferenceSaveFailed` half of item 3 are
> removed with their pins. `applicationSelected` in item 3 does have a handler
> (`Main.qml:314`, `onApplicationSelected`), so this list mis-reported it, and
> the item 2 Theme constants are an owner-approved protected byte lock; both
> stay.

## Out of scope, reported

`tools/shell_packs/{cloud,flow,heritage,lite,modern,studio,touch}/ui/Main.qml`
each declare one root id (`…PresentationRoot`) that no file references, and
`tools/native/templates/main.qml` has a `packageId` property and five unused
ids. These are pack templates under their own catalog pins
(`tests/test_native_shell_packs_catalog.py`); nothing in this tree proves no
external consumer loads them, so they stay and are reported here.

## Guard

`tests/test_c100_qml_dead_sweep.py` is the liveness pin for this sweep. It
fails if a removed id is declared again or dotted, if `panelStatus` reappears
anywhere in `prototype/classic` QML or C++, if a removed adapter function is
declared again or called as `canopyWindowActivation.<name>(`, or if the host
starts invoking the adapter instead of reading its data. It also asserts the
four elements kept their `objectName` and that the three pinned adapter
survivors are still declared, so a later sweep cannot quietly over-delete.

Proven RED on the base bytes (8 failures: three functions, four ids,
`panelStatus`) and GREEN with the removals applied.

## Verification

- `python3 -m unittest tests.test_c100_qml_dead_sweep` — green after the
  removals, red on the base bytes.
- `python3 -m unittest tests.test_c100_qml_tree_integrity
  tests.test_nd037_window_reference_compiled_wiring
  tests.test_classic_window_activation_host` — no undeclared id, no dangling
  adapter surface.
- Notification, settings, overlay, dock-interaction and QML source modules:
  no new failure. `tests.test_c100_notification_state_probe` has one
  pre-existing link error in its compiled probe (`_gnu_exception_handler`
  undefined from the MSYS2 UCRT64 toolchain); it reproduces on the unmodified
  base bytes and is unrelated to this sweep.
- Pins: five digests move (four `BASE_VISUAL_PROJECTION_SHA256` entries and one
  `RENDERED_VISUAL_SHA256` entry) and are refreshed in their own commit, after
  which `python3 tools/qa/pin_audit.py check` is 48/48.
- Suite budget: measured with `collect_suite_cost`; within the ceilings.

## Not done here

No merge, no lander, no VM, no change to `.github/`, `DockTile.qml`, the dock
block in `Main.qml`, the wallpaper or the approved art.
