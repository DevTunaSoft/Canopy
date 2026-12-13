# Keyboard entry points — 2026-12-06

Scope: the shipped Classic shell at trunk `cb7ee002`
(`prototype/classic/Main.qml`, `main.cpp`, `PreviewWindow.qml`,
`LauncherOverlay.qml`, `SettingsPanel.qml`, `QuickControlsOverlay.qml`,
`NotificationCenter.qml`, `DockTile.qml`, `ShellMenuBar.qml`,
`ShellMenuPopupSet.qml`). This is a source inventory plus the existing test
map, taken before any of it changed. One live defect was found in the
inventory and is fixed in the same pull request: the Files window's close key
was reachable only after a folder had been entered. See "Fix landed" below;
the inventory keeps the state it recorded, with the defect's row marked.

The question is narrow. The `Ctrl+Alt+S` defect was a keyboard opener that
worked only after a dock click had warmed state in the same process. For every
keyboard entry point the shell registers: does it work in a **cold process** —
fresh process, no prior click, no prior panel — and what would go red if it
stopped working?

## Fix landed

`PreviewWindow.qml:133-140` now declares `focus: visible` and
`Keys.onEscapePressed: preview.requestClose()` on the window root, with the
Backspace guard (`canGoUp`) beside it. The handler that used to sit on
`fileList` (visible only when `currentPath !== homePath`) is gone, so the keys
are handled once, at any path, and still arrive by bubbling when the list or
the search field has focus. `--self-test-files-escape-at-home` opens a process
whose Files window is at home, asserts the root owns the focus claim, and
delivers a real `QKeyEvent`; `tests/test_classic_files_escape_at_home.py`
runs it and pins the source shape. The accessibility gate's `files_escape`
step is no longer backed by the `Ctrl+W` marker: it requires
`FILES_ESCAPE_AT_HOME_PASS` from that third, separate process, and its source
contract is the two-line root block, indentation included, so re-nesting the
handler turns the gate red.

## Inventory — registered sequences

"Ctx" is the Qt shortcut context; every one here is window-scoped, so nothing
grabs keys outside the Classic window.

| # | Sequence | Registered at | Handler / effect | Ctx | Cold process? | Test that covers it |
|---|---|---|---|---|---|---|
| 1 | `Ctrl+Space` | `Main.qml:37-40` | `appLauncher.toggleLauncher()` → `LauncherOverlay.qml:558-561` → `openLauncher()` `:533-542` | Window (QML default) | **Yes.** Overlay is eager (`Main.qml:309`); `openLauncher()` runs the first XDG scan itself (`LauncherOverlay.qml:540`), nothing is pre-warmed | No compiled test presses it. `test_c100_dock_intent_coverage.py:310-316` records the sequence as a token with `known_gap="#1018 … no test drives it"`. The keyboard a11y gate step `overlay_open` (`tools/qa/classic_keyboard_accessibility_gate.py:85-88`) is a contract on an **external** driver, not a repo test |
| 2 | `Ctrl+W` | `Main.qml:293-298` | `filesPreview.requestClose()` (`PreviewWindow.qml:155`) | Window | **Yes.** The Files window is part of the resting composition (`visible` defaults true; `docs/evidence/ACCEPTANCE_REPORT_5_2026-12-03.md` "Resting … Files window only"), so `enabled: filesPreview.visible` (`Main.qml:296`) is already true in a fresh process | `main.cpp:10032-10052` inside `--self-test-screenshot`: checks `enabled` and meta-invokes `activated` |
| 3 | `Ctrl+Shift+F` | `Main.qml:299-304` | `filesPreview.visible = true` | Window | **Disabled at startup** — `enabled: !filesPreview.visible` (`Main.qml:302`), and Files starts visible. Arms once Files is closed; the pair is exclusive by design | Same fixture, `main.cpp:10044-10052`, where it is asserted *after* a close; token gate `test_c100_dock_intent_coverage.py:183-184` |
| 4 | `Ctrl+Alt+Q` | `main.cpp:7843-7850` | `quickControlsBridge.toggle()` (`main.cpp:6583-6590`) → provider `:7840-7842` → `LazyHostPanel::get()` `:6520-6536` | `Qt::WindowShortcut` | **Yes, and it builds the target.** The panel does not exist at startup; `ensureOverlay()` calls the provider, the provider runs the factory | `--self-test-quick-controls-host` `main.cpp:8801-8818`: asserts `quickControlsPanel.built() == false`, then presses the shortcut, then reads `:8814` |
| 5 | `Ctrl+Alt+S` | `main.cpp:7936` (QAction) + `:7953-7956` (QShortcut dispatcher) | `QAction::trigger` `:7938-7952` → `settingsPanel.get()` → `openPanel` | `Qt::WindowShortcut` (both, `:7937`, `:7954`) | **Yes, and it builds the target**, with the published target map as a construction input (`:7498-7501`, `:7875`) | `--self-test-settings-entrypoint keyboard` `main.cpp:8208-8216`, run one-process-per-mode by `tests/test_classic_settings_target_entrypoints.py:1-14,40`; plus `--self-test-settings` `:9052-9074`; `tests/test_classic_settings_reachability.py:9-11` |
| 6 | `Ctrl+Alt+N` | `Main.qml:340-344` | `notificationCenter.toggleCenter()` | Window | **Yes.** Centre is eager (`Main.qml:324-337`), takes focus on open (`NotificationCenter.qml:895-896`) | `--self-test-notification-center` `main.cpp:8947-8970` (meta-invokes `activated`, then checks `opened`) |

### Inventory — internal `Keys` handlers

These are not shortcuts; they only exist while the owning item has focus, so
"cold" means "reachable in the state a cold open leaves the panel in".

| # | Keys | Site | Effect | Cold process? | Test |
|---|---|---|---|---|---|
| 7 | `Escape`, `Tab`, `Backtab` | `LauncherOverlay.qml:523-531` (root) | close / focus cycle | **Yes** — root has `focus: opened` (`:522`) | gate steps `overlay_escape`, `overlay_tab_grid` (`…gate.py:89-96`); `test_classic_launcher_search.py:198` |
| 8 | `Escape`, `Tab`, `Backtab`, `Down`, `Return` | `LauncherOverlay.qml:631-649` (search field) | close / cycle / move into grid / open selection | **Yes**, search field is the first focus target (`:621`) | gate steps `grid_arrow_first`, `grid_enter_files` (`…gate.py:92-99`) |
| 9 | `Left/Right/Down/Up`, `Escape`, `Return`, `Tab/Backtab` | `LauncherOverlay.qml:790-831` (grid) | move / close / open / cycle | **Yes** | `test_classic_launcher_search.py`; gate needles `…gate.py:128-134` |
| 10 | `Escape`, `Backspace` | `PreviewWindow.qml:133-140` (root; was `:590-598` on `fileList`) | close Files / up one folder | **Yes, after this PR.** The handler was on the list, which is hidden at home, so it was unreachable until a folder had been entered — fixed, see "Fix landed" | `--self-test-files-escape-at-home` (`main.cpp:8997-9048`) via `tests/test_classic_files_escape_at_home.py`; gate step `files_escape` now requires the `FILES_ESCAPE_AT_HOME_PASS` marker (`…gate.py:199`) |
| 11 | `Escape`, `Tab`, `Backtab` (+ row handlers `:1204`, `:1254`) | `NotificationCenter.qml:897-906` | close / cycle rows | **Yes**, `focus: opened` (`:896`) | `test_c100_notification_center_keyboard.py:188-193`; `--self-test-notification-center` |
| 12 | `Escape`, `Tab`, `Backtab` (+ rows `:1101`, `:1227`) | `SettingsPanel.qml:924-929` | close / cycle rows | **Yes after the panel exists** — the handlers are created with the lazily built panel, so there is no state in which the panel is open and they are missing | `test_c100_settings_panel_keyboard.py:178-183`; `--self-test-settings` |
| 13 | `Escape` only (no Tab/Backtab trap) | `QuickControlsOverlay.qml:1031` | close | **Yes after first open** (same lazy-build argument) | `test_classic_quick_controls_a11y.py:384,587`; `test_quick_controls_host_state.py:282` |

### Not registered, but keyboard-reachable

- **Dock tiles.** `DockTile.qml:7` is a `Button`, `onClicked: tile.activated(...)`
  (`:28`). There is no `Keys` handler and **no `activeFocusOnTab`**; Space/Return
  activation is whatever Qt Quick Controls gives a `Button`. Contrast the
  quick-controls affordance, which sets `activeFocusOnTab: true` explicitly
  (`Main.qml:543`). The only statement that Tab reaches a tile is the external
  driver's `dock_tab_focus` step (`…gate.py:105-108`).
- **Menu bar.** No `Shortcut`, no `Keys`, no Alt mnemonic anywhere in
  `ShellMenuBar.qml` / `ShellMenuPopupSet.qml`. Opening a menu by keyboard is
  not possible at all, and the popup set is loaded lazily behind a
  `pendingMenuRequest` queue (`ShellMenuBar.qml:36,76-86`).

## Ranked risk

Ranked by the class that broke: target does not exist at startup, so the opener
must *construct* it rather than assume it.

1. **`Ctrl+Alt+Q` — quick controls (`main.cpp:7843`).** Highest-risk shape in
   the shell: a `QShortcut` → bridge → provider → factory chain, where the
   panel does not exist until the key is pressed. The path **constructs**: the
   connected handler calls `toggle()`, which calls `ensureOverlay()`, which
   calls the provider (`:6593-6597`). It does not assume. The one fixture that
   proves it deliberately asserts `panel.built()` is false first (`:8805`) —
   the best cold proof in the tree. Residual risk is test-side, not code-side:
   the fixture meta-invokes `activated` (`:8809`), so it proves the handler
   builds the panel, not that a key press reaches the handler.
2. **`Ctrl+Alt+S` — settings (`main.cpp:7936/7953`).** Same lazy shape plus two
   extras: two host objects hold one sequence, and this is the panel whose
   *target* used to be warmed by the dock click (#1110). Both are addressed by
   construction: the target is an initial property (`:7875`), and one process
   per entry point (`:8184-8216`) makes order-dependence unobservable. Code
   path **constructs** correctly. Residual risk: the dispatcher indirection
   (QShortcut → `trigger()`) is one link more than #1, and the duplicate holder
   is invisible to the token gate (see inverse #1).
3. **`Escape` in Files (`PreviewWindow.qml:590` before this PR; fixed at
   `:133-140`).** Was the live instance of the class. The only
   `Escape`/`Backspace` handler in the Files window hung on `fileList`, which
   is `visible: fileModel.currentPath !== homePath` with `focus: visible`
   (`:584-586`). A cold Files window sits at home with the folder flow
   (`:538`) visible and the list hidden, so the handler could not be reached:
   Escape did nothing, Backspace did nothing. It started working only after
   the user had opened a folder (or the dock routed Files to Trash) — state
   warmed by a pointer action, which is exactly the defect class. `Ctrl+W`
   (`Main.qml:293`) was the only keyboard close at home. The pinned keyboard
   gate nevertheless listed `files_escape` as a step, after opening Files from
   the launcher grid (`…gate.py:97-104`), i.e. in precisely the state where
   the handler was unreachable; its evidence was the `Ctrl+W` marker, not an
   Escape observation. Both halves are fixed: the handler is on the root and
   the step is backed by a real key press in its own process.
4. **`Ctrl+Space` — launcher (`Main.qml:37`).** Eager and self-sufficient, so
   low code risk, but it has the weakest evidence of any registered sequence:
   no compiled fixture presses it (`main.cpp` only opens the launcher from
   startup `:7647` and from fixture bodies `:9685`, `:10114`), and the token
   gate itself records `#1018 … no test drives it`.
5. **`Ctrl+Alt+N` (`Main.qml:340`).** Eager overlay, handler exists, fixture
   passes. Risk is low; the fixture again meta-invokes rather than sends a key.
6. **`Ctrl+W` / `Ctrl+Shift+F` (`Main.qml:293,299`).** Eager, mutually
   exclusive by `enabled`, covered by the screenshot fixture. The `enabled`
   pair means a regression that leaves both armed would show as two live
   shortcuts on one action; nothing asserts the exclusivity.

## Inverse findings

1. **One sequence, two holders.** `Ctrl+Alt+S` is set on `settingsOpener`
   (`main.cpp:7936`) *and* on `settingsShortcut` (`:7953`). That is deliberate
   — a `QAction` in a `QQuickWindow` is never dispatched, which is the original
   defect — but it is a second registration of the same sequence in the same
   window. `merge_shortcuts`-style detection cannot see it because
   `test_c100_dock_intent_coverage.py:531-534` collects sequences into a
   **`set()`**, so duplicates collapse silently. If the action is ever added to
   an action list, the key fires twice.
2. **No dead handlers.** Every registered sequence has a connected handler, and
   every `Keys` handler calls a function that exists. No orphan shortcut.
3. **Menu actions have no keyboard path at all.** `ShellMenuPopupSet.qml`
   items are `text:` only (`:323-485`) and `ShellMenuBar.qml` declares no
   mnemonics. `Ctrl+Shift+F` opens Files, but `File > Close Files`, `Go > Back`,
   `View > Focus Search` etc. are pointer-only. This is not a regression, but
   it is the largest uncovered keyboard surface in the shell.
4. **Four dock tiles are pointer-only unless the preview was launched with the
   opt-in flag.** `Settings`, `Calendar`, `Photos`, `Terminal` are connected
   only inside `if (enableSystemApps)` (`main.cpp:8030,8149-8170`);
   `enableSystemApps` is `--enable-system-apps` (`:6960`), which the menu entry
   only carries when asked (`tools/register_classic_preview.py:242-243`). On a
   launch without the flag those `activated` signals (`DockTile.qml:12,28`)
   have no receiver — by pointer or by Space. `test_c100_dock_intent_coverage.py`
   records Settings as `connected=True` without that qualifier.
5. **Almost no fixture sends a key.** Every compiled keyboard check calls
   `QMetaObject::invokeMethod(x, "activated"/"triggered"/"clicked")`
   (`main.cpp:8763`, `:8962`, `:9063`, `:10038`). That proves the handler is
   connected; it cannot prove the window matched the sequence — the half that
   was broken. This is why a registration regression would pass today. The one
   exception is `--self-test-files-escape-at-home` (`main.cpp:8997-9048`),
   added here, which posts a real `QKeyEvent` to the window; `Ctrl+Space` has
   no fixture at all, meta-invoked or otherwise.

## Regression tests for the top three risks

**T1 — `Ctrl+Alt+Q` from a cold process, with a real key event.** *Described,
not implemented.* A compiled fixture mode `--self-test-keyboard-cold
quick-controls` that runs in a fresh process and (a) asserts
`quickControlsPanel.built() == false` and that no dock tile or affordance was
touched, (b) delivers the sequence through the window's shortcut map
(`QTest::keyClick(window, Qt::Key_Q, Qt::ControlModifier | Qt::AltModifier)`,
or `QWindowSystemInterface::handleShortcutEvent` with
`QKeySequence("Ctrl+Alt+Q")`), (c) asserts `opened` and that the panel object
now exists, (d) proves the check bites by reparenting the `QShortcut` to a
throwaway `QObject` or setting `Qt::WidgetShortcut` and requiring the fixture to
go red. (d) is what separates this from the current fixture, which would still
pass with a shortcut that can never fire.

**T2 — `Ctrl+Alt+S` from a cold process, single owner, target intact.**
*Described, not implemented.* Extend
`tests/test_classic_settings_target_entrypoints.py` with a fourth mode,
`cold-keyboard`, that never touches the dock tile: start a process, confirm
`settingsPanel.built() == false`, send `QKeySequence("Ctrl+Alt+S")` as a key
event to the window, then assert (i) the panel was built by that press,
(ii) `settingsTarget` equals the map published before `engine.load()` field for
field (the existing comparison at `main.cpp:8240-8261`), and (iii) exactly one
object in the window carries that sequence — count the `QAction` and
`QShortcut` holders and require the count the code intends, so a second
registration cannot be added silently. A regression that restores the
dock-warms-the-target ordering fails (ii); one that drops the dispatcher fails
(i); one that adds a third holder fails (iii).

**T3 — `Escape` closes Files at home, not only inside a folder.** *Implemented
here*, because this one was a live defect rather than a hypothetical.
`--self-test-files-escape-at-home` (`main.cpp:8997-9048`) runs in its own
process, finds `canopyPreviewWindow` visible, asserts
`currentPath == homePath` (no folder entered, no dock click), asserts the root
carries the focus claim, sends `Backspace` and requires nothing to change, then
sends a real `Escape` `QKeyEvent` to the window and requires the window closed.
`tests/test_classic_files_escape_at_home.py` runs the fixture when a binary is
present and, host-side, pins the source shape and the gate's marker binding.
The gate's `files_escape` step now draws its evidence from this process only
(`…gate.py:199`, `COMPILED_ESCAPE_MARKERS`); re-nesting the handler under the
list fails the gate's source contract (`…gate.py:141-151`). The in-folder
behaviour stays pinned by the launcher fixture's Files open/close steps.

## Still uninventoried

This inventory covered the shipped Classic shell only. These surfaces were not
opened, and nothing above should be read as a claim about them:

1. Shell-pack templates: `tools/shell_packs/*/ui/Main.qml`,
   `tools/native/templates/main.qml`,
   `examples/shell-pack-starter/ui/Main.qml`.
2. Implicit Qt Quick Controls keys beyond dock tiles/menu bar — list
   arrow-navigation inside popups, `Dialog` default-button/Escape handling
   (`Main.qml:270`), `ComboBox` keys in settings rows.
3. Session/compositor-level bindings and the desktop-entry launch command
   (`tools/register_classic_preview.py`) — no shortcuts declared there, but not
   audited as a surface.
4. Stale copies under `scratch/`, `postmerge-*/` and the other worktrees —
   deliberately excluded as non-shipped.

## What this document does not claim

No guest was touched and the compiled binary was not run on this host (host
saturated; no Qt 6 build here). Every verdict above is source-level: which
object holds the sequence, what its handler calls, and whether the object it
needs exists at that moment. The compiled claims are quoted from the fixtures'
own assertions, not reproduced here. The one runtime claim added by this PR —
Escape closing Files at home — is exercised by
`--self-test-files-escape-at-home`, which is skipped, with a named reason, when
no binary is present.
