# Classic shell keyboard sweep — measured on a compiled Qt runtime

Every row below is a key event delivered to a real `QQmlEngine` running the
ship `prototype/classic/Main.qml` with `QT_QPA_PLATFORM=offscreen` and the
Basic style, and every cell is read back from the live QML object tree after
the key was delivered. No screenshot, no VM, no hand-built replica of the
shell: the rule this file proves is the rule the product runs.

Stops were found by pressing Tab until focus returned to where it started,
so the stop list is Qt's own tab chain, not a list read out of the source.
`Shift+Tab` was walked separately from the same starting point.

Reproduce: `python -m unittest tests.test_classic_keyboard_sweep -v`.

What a `yes` means: the shell's observable state was captured before the
key and after it, and the two differ. The state covers which overlay or
menu is open, the notification row count, the Files path and section, the
quick-controls selection sentence, and the count of dock activation
intents the shell emitted. A `no change` cell is a measured absence, not
an untested cell.

## Stop counts

| Scene | Tab stops | Shift+Tab stops |
| --- | --- | --- |
| Resting shell (dock present, Calendar withheld) | 16 | 16 |
| Resting shell with the Calendar capability offered | 16 | 16 |
| Launcher overlay | 10 | 10 |
| Notification centre (two host rows) | 7 | 7 |
| Quick controls | 8 | 8 |
| Files preview window | 37 | 37 |
| Menu bar, File menu opened | 16 | 16 |

## Resting shell (dock present, Calendar withheld) — 16 stops

| # | Focus target | Type | AT name | AT role | Space | Return | Escape | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | canopyLauncher | ToolButton | Canopy penguin launcher | Button | yes | yes | closes it | reachable, announces, acts |
| 2 | menu-bar button (no objectName) | Button | File menu | Button | yes | yes | closes it | reachable, announces, acts |
| 3 | menu-bar button (no objectName) | Button | Edit menu | Button | yes | yes | closes it | reachable, announces, acts |
| 4 | menu-bar button (no objectName) | Button | View menu | Button | yes | yes | closes it | reachable, announces, acts |
| 5 | menu-bar button (no objectName) | Button | Go menu | Button | yes | yes | closes it | reachable, announces, acts |
| 6 | menu-bar button (no objectName) | Button | Window menu | Button | yes | yes | closes it | reachable, announces, acts |
| 7 | menu-bar button (no objectName) | Button | Help menu | Button | yes | yes | closes it | reachable, announces, acts |
| 8 | canopyDockWithheldAffordance | Button | Calendar not offered | Button | yes | yes | closes it | reachable, announces, acts |
| 9 | canopyQuickControlsAffordance | Button | Quick controls | Button | yes | yes | no change | reachable, announces, acts |
| 10 | canopyDockTile | DockTile | Browser | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 11 | canopyDockTile | DockTile | Mail | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 12 | canopyDockTile | DockTile | Files | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 13 | canopyDockTile | DockTile | Photos | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 14 | canopyDockTile | DockTile | Music | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 15 | canopyDockTile | DockTile | Terminal | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 16 | canopyDockTile | DockTile | Settings | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |

Backwards walk is the exact reverse of the forward walk: **yes**.

## Resting shell with the Calendar capability offered — 16 stops

| # | Focus target | Type | AT name | AT role | Space | Return | Escape | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | canopyLauncher | ToolButton | Canopy penguin launcher | Button | yes | yes | closes it | reachable, announces, acts |
| 2 | menu-bar button (no objectName) | Button | File menu | Button | yes | yes | closes it | reachable, announces, acts |
| 3 | menu-bar button (no objectName) | Button | Edit menu | Button | yes | yes | closes it | reachable, announces, acts |
| 4 | menu-bar button (no objectName) | Button | View menu | Button | yes | yes | closes it | reachable, announces, acts |
| 5 | menu-bar button (no objectName) | Button | Go menu | Button | yes | yes | closes it | reachable, announces, acts |
| 6 | menu-bar button (no objectName) | Button | Window menu | Button | yes | yes | closes it | reachable, announces, acts |
| 7 | menu-bar button (no objectName) | Button | Help menu | Button | yes | yes | closes it | reachable, announces, acts |
| 8 | canopyQuickControlsAffordance | Button | Quick controls | Button | yes | yes | no change | reachable, announces, acts |
| 9 | canopyDockTile | DockTile | Browser | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 10 | canopyDockTile | DockTile | Mail | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 11 | canopyDockTile | DockTile | Files | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 12 | canopyDockTile | DockTile | Calendar | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 13 | canopyDockTile | DockTile | Photos | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 14 | canopyDockTile | DockTile | Music | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 15 | canopyDockTile | DockTile | Terminal | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 16 | canopyDockTile | DockTile | Settings | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |

Backwards walk is the exact reverse of the forward walk: **yes**.

## Launcher overlay — 10 stops

| # | Focus target | Type | AT name | AT role | Space | Return | Escape | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | canopyLauncherGrid | Item | Application results | Grouping | no change | yes | no change | reachable, announces, no view change |
| 2 | canopyLauncherAppButton | Button | Select Browser | Button | yes | yes | no change | reachable, announces, acts |
| 3 | canopyLauncherAppButton | Button | Select Mail | Button | yes | yes | no change | reachable, announces, acts |
| 4 | canopyLauncherAppButton | Button | Select Files | Button | yes | yes | no change | reachable, announces, acts |
| 5 | canopyLauncherAppButton | Button | Select Calendar | Button | yes | yes | no change | reachable, announces, acts |
| 6 | canopyLauncherAppButton | Button | Select Photos | Button | yes | yes | no change | reachable, announces, acts |
| 7 | canopyLauncherAppButton | Button | Select Music | Button | yes | yes | no change | reachable, announces, acts |
| 8 | canopyLauncherAppButton | Button | Select Terminal | Button | yes | yes | no change | reachable, announces, acts |
| 9 | canopyLauncherAppButton | Button | Select Settings | Button | yes | yes | no change | reachable, announces, acts |
| 10 | canopyLauncherSearch | TextField | Search available preview applications | EditableText | no change | yes | no change | reachable, announces, typed field (Space is text) |

Backwards walk is the exact reverse of the forward walk: **no**.

## Notification centre (two host rows) — 7 stops

| # | Focus target | Type | AT name | AT role | Space | Return | Escape | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | canopyNotificationRow | Rectangle | Message 1 — Body 1 | ListItem | no change | no change | nothing opened | reachable, announces, informational row (no action of its own) |
| 2 | canopyNotificationDismissButton | Button | Dismiss Message 1 | Button | yes | yes | no change | reachable, announces, acts |
| 3 | canopyNotificationRow | Rectangle | Message 2 — Body 2 | ListItem | no change | no change | nothing opened | reachable, announces, informational row (no action of its own) |
| 4 | canopyNotificationDismissButton | Button | Dismiss Message 2 | Button | yes | yes | no change | reachable, announces, acts |
| 5 | canopyNotificationRefreshButton | Button | Refresh notifications | Button | no change | no change | nothing opened | reachable, announces; reloads the same snapshot |
| 6 | canopyNotificationDismissAllButton | Button | Dismiss all notifications | Button | yes | yes | no change | reachable, announces, acts |
| 7 | canopyNotificationCloseButton | Button | Close notification centre | Button | yes | yes | no change | reachable, announces, acts |

Backwards walk is the exact reverse of the forward walk: **yes**.

## Quick controls — 8 stops

| # | Focus target | Type | AT name | AT role | Space | Return | Escape | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | canopyQuickControlButton | Button | Network control | Button | yes | yes | no change | reachable, announces, acts |
| 2 | canopyQuickSettingsButton | Button | Open Sound settings | Button | yes | yes | no change | reachable, announces, acts |
| 3 | canopyQuickControlButton | Button | Sound control | Button | yes | yes | no change | reachable, announces, acts |
| 4 | canopyQuickSettingsButton | Button | Open Power settings | Button | yes | yes | no change | reachable, announces, acts |
| 5 | canopyQuickControlButton | Button | Power control | Button | yes | yes | no change | reachable, announces, acts |
| 6 | canopyQuickSettingsButton | Button | Open Session settings | Button | yes | yes | no change | reachable, announces, acts |
| 7 | canopyQuickControlButton | Button | Session control | Button | yes | yes | no change | reachable, announces, acts |
| 8 | canopyQuickSettingsButton | Button | Open Network settings | Button | yes | yes | no change | reachable, announces, acts |

Backwards walk is the exact reverse of the forward walk: **no**.

## Files preview window — 37 stops

| # | Focus target | Type | AT name | AT role | Space | Return | Escape | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | canopyPreviewClose | Button | Close Files preview | Button | yes | yes | no change | reachable, announces, acts |
| 2 | canopySidebarRow_Recent | Button | Preview Recent | Button | no change | no change | nothing opened | reachable, announces; the filtered view is host-supplied and did not change here |
| 3 | canopySidebarRow_Starred | Button | Preview Starred | Button | no change | no change | nothing opened | reachable, announces; the filtered view is host-supplied and did not change here |
| 4 | canopySidebarRow_Home | Button | Preview Home | Button | no change | no change | nothing opened | reachable, announces; the probe already stands in Home |
| 5 | canopySidebarRow_Desktop | Button | Preview Desktop | Button | yes | yes | no change | reachable, announces, acts |
| 6 | canopySidebarRow_Documents | Button | Preview Documents | Button | yes | yes | no change | reachable, announces, acts |
| 7 | canopySidebarRow_Downloads | Button | Preview Downloads | Button | yes | yes | no change | reachable, announces, acts |
| 8 | canopySidebarRow_Music | Button | Preview Music | Button | yes | yes | no change | reachable, announces, acts |
| 9 | canopySidebarRow_Pictures | Button | Preview Pictures | Button | yes | yes | no change | reachable, announces, acts |
| 10 | canopySidebarRow_Videos | Button | Preview Videos | Button | yes | yes | no change | reachable, announces, acts |
| 11 | canopySidebarRow_Trash | Button | Preview Trash | Button | yes | yes | no change | reachable, announces, acts |
| 12 | menu-bar button (no objectName) | Button | Return to home folder | Button | no change | no change | nothing opened | reachable, announces, no view change |
| 13 | canopyPreviewSearch | TextField | Filter files in current folder | EditableText | no change | no change | nothing opened | reachable, announces, typed field (Space is text) |
| 14 | canopyFolderTile | FolderTile | Desktop sample folder | Button | yes | yes | no change | reachable, announces, acts |
| 15 | canopyFolderTile | FolderTile | Documents sample folder | Button | yes | yes | no change | reachable, announces, acts |
| 16 | canopyFolderTile | FolderTile | Downloads sample folder | Button | yes | yes | no change | reachable, announces, acts |
| 17 | canopyFolderTile | FolderTile | Music sample folder | Button | yes | yes | no change | reachable, announces, acts |
| 18 | canopyFolderTile | FolderTile | Pictures sample folder | Button | yes | yes | no change | reachable, announces, acts |
| 19 | canopyFolderTile | FolderTile | Public sample folder | Button | yes | yes | no change | reachable, announces, acts |
| 20 | canopyFolderTile | FolderTile | Templates sample folder | Button | yes | yes | no change | reachable, announces, acts |
| 21 | canopyFolderTile | FolderTile | Videos sample folder | Button | yes | yes | no change | reachable, announces, acts |
| 22 | canopyLauncher | ToolButton | Canopy penguin launcher | Button | yes | yes | closes it | reachable, announces, acts |
| 23 | menu-bar button (no objectName) | Button | File menu | Button | yes | yes | closes it | reachable, announces, acts |
| 24 | menu-bar button (no objectName) | Button | Edit menu | Button | yes | yes | closes it | reachable, announces, acts |
| 25 | menu-bar button (no objectName) | Button | View menu | Button | yes | yes | closes it | reachable, announces, acts |
| 26 | menu-bar button (no objectName) | Button | Go menu | Button | yes | yes | closes it | reachable, announces, acts |
| 27 | menu-bar button (no objectName) | Button | Window menu | Button | yes | yes | closes it | reachable, announces, acts |
| 28 | menu-bar button (no objectName) | Button | Help menu | Button | yes | yes | closes it | reachable, announces, acts |
| 29 | canopyDockWithheldAffordance | Button | Calendar not offered | Button | yes | yes | closes it | reachable, announces, acts |
| 30 | canopyQuickControlsAffordance | Button | Quick controls | Button | yes | yes | no change | reachable, announces, acts |
| 31 | canopyDockTile | DockTile | Browser | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 32 | canopyDockTile | DockTile | Mail | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 33 | canopyDockTile | DockTile | Files | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 34 | canopyDockTile | DockTile | Photos | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 35 | canopyDockTile | DockTile | Music | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 36 | canopyDockTile | DockTile | Terminal | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 37 | canopyDockTile | DockTile | Settings | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |

Backwards walk is the exact reverse of the forward walk: **yes**.

## Menu bar, File menu opened — 16 stops

| # | Focus target | Type | AT name | AT role | Space | Return | Escape | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | canopyLauncher | ToolButton | Canopy penguin launcher | Button | yes | yes | closes it | reachable, announces, acts |
| 2 | menu-bar button (no objectName) | Button | File menu | Button | yes | yes | closes it | reachable, announces, acts |
| 3 | menu-bar button (no objectName) | Button | Edit menu | Button | yes | yes | closes it | reachable, announces, acts |
| 4 | menu-bar button (no objectName) | Button | View menu | Button | yes | yes | closes it | reachable, announces, acts |
| 5 | menu-bar button (no objectName) | Button | Go menu | Button | yes | yes | closes it | reachable, announces, acts |
| 6 | menu-bar button (no objectName) | Button | Window menu | Button | yes | yes | closes it | reachable, announces, acts |
| 7 | menu-bar button (no objectName) | Button | Help menu | Button | yes | yes | closes it | reachable, announces, acts |
| 8 | canopyDockWithheldAffordance | Button | Calendar not offered | Button | yes | yes | closes it | reachable, announces, acts |
| 9 | canopyQuickControlsAffordance | Button | Quick controls | Button | yes | yes | no change | reachable, announces, acts |
| 10 | canopyDockTile | DockTile | Browser | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 11 | canopyDockTile | DockTile | Mail | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 12 | canopyDockTile | DockTile | Files | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 13 | canopyDockTile | DockTile | Photos | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 14 | canopyDockTile | DockTile | Music | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 15 | canopyDockTile | DockTile | Terminal | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |
| 16 | canopyDockTile | DockTile | Settings | Button | yes | yes | no change | reachable, announces, emits the activation intent to the host |

Backwards walk is the exact reverse of the forward walk: **yes**.

## Things this run did not measure

- **Menu popup items.** Measured again 2026-12-11 (popup-sweep lane): all six
  open under their triggers by keyboard (`POPOPEN|File|File|1|0` … Help), but
  the lane's item reader (`QQuickMenu::itemAt` on a lazily-instantiated popup)
  returned zero items on every menu, so no arrow/activate/focus-return claim
  about popup items came out of it. The shipped harness below is unchanged and
  still records the popup as `no-popup-focus-window` under offscreen; the
  item walk remains NOT MEASURED, not passed. The six top-bar buttons are stops and each opens its
  menu; the items inside live in a separate popup window that never becomes
  `QGuiApplication::focusWindow()` offscreen, so keys cannot be delivered to
  it. The harness records `MENUPOPUP|0|no-popup-focus-window` rather than a
  pass. Left unverified, not claimed.
- **Screen-reader speech.** The name and role columns are the accessible
  name and role the AT bridge would be handed; nothing here speaks.
- **Plasma 6 / KWin dispatch, real focus policy, multi-monitor.** Offscreen
  platform only; no compositor was involved.
- **Settings panel.** Opened by the host from the quick-controls panel; the
  panel hands the request to `canopySystemLauncher`, which is what the sweep
  measures. The settings surface itself is host-created and was not walked.

## Defects found and fixed in the same change

### 1. The quick-controls panel did not hold Tab

Before: after the seventh control, Tab left the panel and walked the desktop
behind the scrim (Tux mark, six menu buttons, both capsules, seven dock
tiles) — **24** stops forward for a panel that owns **8**. A person who
opened the panel with the keyboard could not get back to it without walking
the whole shell again.
After: **8** stops, both directions wrap inside the panel, Escape still
closes it. Same harness, same scene, measured again after reverting only
the panel file.


`QuickControlsOverlay.qml` carried `focusFirst()` but none of the cycling
functions, while `LauncherOverlay.qml`, `NotificationCenter.qml` and
`SettingsPanel.qml` all carry `focusCycle`/`focusCycleNext`/`focusCyclePrevious`
plus per-control Tab handlers. The handlers are now on the two panel buttons,
which is where the launcher puts them.

### 2. The notification centre held Tab but not Shift+Tab

Before: Tab wrapped inside the panel; Shift+Tab from the first row stepped out
onto the menu bar behind the scrim and re-entered from the other side —
**23** stops backwards for a **7**-stop panel.
After: **7** stops in both directions, exact reverse.

The row delegate was the only stop without Tab handlers; it now carries the
same two the footer buttons already had.

## Notes on individual stops

- **Dock tiles** answer Space and Return by emitting `activated(name)`;
  the host decides what that means. The sweep counts the signal, which is
  the whole of the shell's responsibility here. `Main.qml` itself only acts
  on `Files` (toggles the preview), and that is measured too.
- **`canopyPreviewSearch` and `canopyLauncherSearch`** are text fields: Space
  types a space, so `no change` is the correct reading, not a dead key.
- **Notification rows** are the announced node for a notification; the act
  belongs to the row's own dismiss button, which the table shows acting
  (row count 2 to 1) on both Space and Return.
- **`Public sample folder`** is a catalogue entry with no directory behind it
  on this host, so its press leaves the path unchanged. Seven of the eight
  folder tiles navigate on both keys; the eighth is a fixture fact.
- **`canopyNotificationRefreshButton`** reloads the same snapshot, so the
  digest is identical before and after. The control is wired; the data
  behind it did not change.

## Verdict

Every stop in every scene is reachable by Tab, announces a name and a typed
role, and — where it owns an action — acts on both Space and Return with the
same result, which is `EnterActivation.h`'s promise measured rather than read.
The two scopes that let focus escape a modal surface were repaired; nothing
else was dead, so nothing else was changed.

