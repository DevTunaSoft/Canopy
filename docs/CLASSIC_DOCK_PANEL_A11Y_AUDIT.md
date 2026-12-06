# Classic dock and panel accessibility audit

Scope: every dock tile and every panel entry point in `prototype/classic/`,
their `Accessible.name` / `Accessible.role` / `Accessible.description`, and
whether a keyboard-only user can reach each one with Tab and activate it with
Enter or Space. Static source audit; it compiles no Qt, runs no screen reader
and makes no AT-SPI or Mint claim.

`tests/test_classic_dock_panel_a11y.py` is the executable form of this table.
It derives each tile's name from the same model title the tile draws, checks
the role either is stated or is implicit in a Qt Quick Control base type, and
cross-checks the compiled keyboard gate's pinned `accessible_name` against the
name it derives. Every rule has an in-memory negative control, and deleting a
tab stop from the notification centre is proven to fail the gate.

## Dock tiles

The tile is a `Button` (`prototype/classic/DockTile.qml`, frozen) that draws an
icon and no text; the only word the user reads for it is the application label
plus the tooltip. `Main.qml` passes the model title as `iconName`, and
`DockTile.qml:29` builds the name from it, so the name cannot name a different
application - but it also cannot be changed at the call site without breaking
the approved dock fingerprint.

| Tile | Accessible name | Role | Tab / Enter | Verdict |
|---|---|---|---|---|
| Browser | `Browser preview` | `button` (implicit: QML `Button` root, not stated) | Tab reaches it, Enter activates (`dock_arrow_next`) | name derives from `iconName`; tooltip says `Browser — preview only`, so the qualifier wording differs and no role is declared. **Owner-gated** |
| Mail | `Mail preview` | implicit button | Tab / Enter | same as Browser. **Owner-gated** |
| Files | `Files preview` | implicit button | Tab reaches it, Enter toggles the preview (`dock_tab_focus`) | tooltip says `Toggle Files preview`; the name drops "Toggle", so a screen-reader user is not told the tile toggles. **Owner-gated** |
| Calendar | `Calendar preview` | implicit button | Tab / Enter | same as Browser. **Owner-gated** |
| Photos | `Photos preview` | implicit button | Tab / Enter | same as Browser. **Owner-gated** |
| Music | `Music preview` | implicit button | Tab / Enter | same as Browser. **Owner-gated** |
| Terminal | `Terminal preview` | implicit button | Tab / Enter | same as Browser. **Owner-gated** |
| Settings | `Settings preview` | implicit button | Tab / Enter | same as Browser. **Owner-gated** |

`DockTile.qml:74` also names the `Image` inside `contentItem`
(`… original dock artwork`), so each tile exposes a second, artwork-named node
under the button. The button itself is a tab stop and carries a 2px focus ring,
and the dock block declares no `activeFocusOnTab: false`.

### Owner-gated changes (blocked by protected bytes, not by policy preference)

`DockTile.qml` is in `PROTECTED_FILES` and carries a git-blob pin; the dock
block in `Main.qml` (line 559 to EOF) is pinned by `APPROVED_DOCK_FNV64`. Both
would have to move, so neither change is made here.

1. `DockTile.qml:29`
   `Accessible.name: iconName + " preview"`
   Proposed:
   ```
   Accessible.name: iconName
   Accessible.description: iconName === "Files"
       ? "Toggles the Files preview window. Original demonstration artwork, not a working app launcher"
       : "Preview only: this tile does not launch " + iconName
   ```
   The name then equals the label the tile is drawn for, and the qualifier
   moves to the description where it does not have to repeat the label.

2. `DockTile.qml:74`
   `Accessible.name: tile.iconName + " original dock artwork"`
   Proposed: replace with `Accessible.ignored: true`. The artwork is decorative
   and already described by the button.

3. `Main.qml:597-606` (the delegate, if the call-site route is preferred to 1)
   ```
   delegate: DockTile {
       required property var modelData
       readonly property string dockLabel: modelData.title
       iconName: dockLabel
       Accessible.name: dockLabel
       Accessible.role: Accessible.Button
       previewActive: dockLabel === "Files" && filesPreview.visible
       onActivated: function(applicationName) { … }
   }
   ```
   The API allows the override; the dock fingerprint does not.

## Panel entry points

| Entry point | Accessible name | Role | Tab / Enter | Verdict |
|---|---|---|---|---|
| `Main.qml` quick controls capsule | `Quick controls` | implicit button + `onPressAction` | tab stop; Space/Enter opens | compliant: label `Controls` is inside the name, naming pinned by `test_c100_quick_controls_affordance` |
| `LauncherOverlay.qml` search field | `Search available preview applications` | implicit `textField` | tab stop; Enter opens the selection, Escape closes | compliant; the placeholder `Find an application` is copy, not a contradiction |
| `LauncherOverlay.qml` results grid | `Application results` | **was unstated on a bare `Item`**, now `Accessible.Grouping` | tab stop, arrow keys move `currentIndex` | fixed |
| `LauncherOverlay.qml` app tile | `Select <title>` | implicit button | tab stop; Enter opens | compliant: the name is the visible title plus the action verb |
| `NotificationCenter.qml` list | `heading.text` (`Notifications`) | **was unstated**, now `Accessible.List` | container, not a stop | fixed; the name is the visible heading, not a second sentence |
| `NotificationCenter.qml` row | title, then body, each once | **was unstated on a focusable `Rectangle`**, now `Accessible.ListItem` | tab stop, focus ring | fixed |
| `NotificationCenter.qml` row dismiss | `Dismiss <summary>` | `Accessible.Button` (now explicit) | tab stop, focus ring | compliant |
| `NotificationCenter.qml` dismiss all | `Dismiss all notifications` | `Accessible.Button` (now explicit) | **was not a tab stop** - `collectFocusTargets()` skipped it and Tab wraps inside the panel, so it was pointer-only; now a tab stop with the neighbours' focus ring | fixed |
| `NotificationCenter.qml` refresh / close | `Refresh notifications` / `Close notification centre` | implicit button | tab stops with focus rings | compliant |
| `SettingsPanel.qml`, `QuickControlsOverlay.qml` close controls | `Close …` | implicit button | tab stops | compliant |
| `PreviewWindow.qml` close, back, up, filter, entries | named from their visible text | implicit button | tab stops | compliant |

## What the keyboard gate owns

`tools/qa/classic_keyboard_accessibility_gate.py` pins the compiled offscreen
sequence that reaches a dock tile: `dock_tab_focus`, `dock_arrow_next`,
`dock_return_activate`, each with the expected `accessible_name` and a
`border_width=2` focus ring. The new test requires those steps to keep their
names equal to the names derived from the QML, so a rename on either side
fails the pair instead of silently diverging.
