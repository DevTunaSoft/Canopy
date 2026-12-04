# Acceptance record 5: menu click path and overlay stacking

Build under test: trunk `integration/canopy-plasma6-20261127` at `ef4c3b3d` plus PR #889 (`2aee2ed7`), no other source change. Guest: Ubuntu 26.04, Plasma 6.6.7, X11, 1920x1080, one vCPU. Canopy Classic window at (360,152), 1200x750; menu bar row spans y 153-183, so popups start at y=184. Material: `C:/Users/X1/hermes-first-task/recovery/menu-fix/`.

## 1. Before

Three clicks on File at (449,168), one second apart, return three identical frames and no QML warning: `before/f00_baseline_click_File_no_popup.png`, against `before/baseline_before_click.png`. The button takes its pressed tint and no popup appears.

Instrumented `openMenuAt()` on the first click:

```
preOpen count=4 iw=2 ih=101 vis=false
entry 0 text=Open Files iw=180.828125 ih=32 vis=false
popup File anchor=72,1 32.75x31 pos=72,32 size=2x101
afterPopup visible=true x=72 y=32 w=2 h=101
```

## 2. Cause

A `Menu` reports every entry with `visible: false` until its popup is mapped, and `menuPopupSize()` skips invisible entries, so all entries measure zero and the popup collapses to the Menu's 2 px frame. The popup then opens at the correct coordinates 2 px wide, which reads as an inert click with no warning.

## 3. Fix

- `ShellMenuPopupSet.qml`: `menuPopupSize()` measures every entry, not only visible ones; `openMenuAt()` sets the measured width before `popup()` and re-applies `menuPopupPosition()` with the settled height in `Qt.callLater`. Height is settled late because a disclosure row's elided label has `implicitHeight` 0 until the popup width is laid out.
- `ShellMenuBar.qml`: `openOwnedMenu()` stores a request that arrives before the deferred loader has an item in `pendingMenuRequest`, and `onLoaded` replays it, so no click is dropped.
- `tests/test_classic_menu_click_path.py` evaluates the shipped size rule against the pre-open metrics above and pins the load-then-open ordering.

Anchoring is unchanged (#842): each proxy passes its own `anchorItem`, bound to the clicked button.

## 4. After, one click per menu

Popup rectangles measured from the before/after pixel diff below the bar (y >= 184):

| Menu | Popup rect (x,y,w,h) | Verdict | Frame |
|---|---|---|---|
| File | 432,184,200x101 | opens under File | `after/menu_File.png` |
| Edit | 483,184,305x85 | opens under Edit | `after/menu_Edit.png` |
| View | 537,184,305x139 | opens under View | `after/menu_View.png` |
| Go | 597,184,200x91 | opens under Go | `after/menu_Go.png` |
| Window | 645,184,200x69 | opens under Window | `after/menu_Window.png` |
| Help | 726,184,168x66 | opens under Help | `after/menu_Help.png` |

Every left edge equals the clicked button's left edge (432, 483, 537, 597, 645, 726) and every top edge is the bar bottom at 184. Rows read from the frames: File has Open Files, Close Files, Go Home (disabled); Edit has Find (unavailable) with its reason and Clear Search (unavailable); View has Hide Files, Focus Search (unavailable), Location: /home/canopy (unavailable) with reasons; Go has Back, Up (both unavailable), Home; Window has Files (checked), Close Files (disabled); Help has Browse Applications and About Canopy Classic.

Acting item: `Help > About Canopy Classic` clicked at (780,232) opens the "Canopy Classic Preview" dialog and closes the popup (`after/menu_Help_About_clicked.png`; `after/menu_Help_open_before_click.png` shows the same popup before the click). Visible enabled actions are File > Open Files and View > Hide Files.

## 5. Overlay stacking, first live measurement

One session, keyboard shortcuts only: `Ctrl+Space` launcher, `Ctrl+Alt+S` settings, `Ctrl+Alt+Q` quick controls.

| Step | Frame | Verdict |
|---|---|---|
| Resting | `overlay/00_resting.png` | Files window only, no overlay |
| Launcher open | `overlay/01_launcher.png` | Applications launcher fills the window |
| Settings opened | `overlay/02_settings_after_launcher.png` | Settings in front, launcher closed |
| Quick controls opened | `overlay/03_quickcontrols_after_settings.png` | Quick controls open under Settings, dimmed behind the front panel |
| Escape x1 | `overlay/04_after_escape.png` | Quick controls gone, Settings still visible |
| Escape x2 | `overlay/05_after_second_escape.png` | Byte-identical to 04, Settings stays |
| Escape x3 | `overlay/06_after_third_escape.png` | Byte-identical to 04, Settings stays |
| Control, Settings alone | `overlay/07_settings_escape_control.png` | One Escape closes Settings and restores the resting frame |

Frames 04, 05 and 06 share sha256 `aeb43a7c7b47c0e3f1ab47eddd01399c38eddaf41b9c07280e68daa97e9b387e`.

`prototype/classic/main.cpp` raises quick controls with `setZ(100)` (line 3762) and settings with `setZ(101)` (line 3834), so settings always paints above quick controls. The Escape order in the comments of `LauncherOverlay.qml` (line 162), `NotificationCenter.qml` (line 454) and `SettingsPanel.qml` (line 251) is menu 1, launcher 2, quick controls 3, settings 4, notifications 5; the property exists as 2 for the launcher, 4 for settings and 5 for notifications, and `QuickControlsOverlay.qml` declares no precedence of its own. The two orders are written separately and disagree: quick controls takes the first Escape while painted under Settings, and Settings does not regain focus, so its `Keys.onEscapePressed` never fires even when it is the only overlay left.

## 6. What this does not prove

- No screen reader was run; nothing here observes accessible names, roles or announcements for the menus or the overlays.
- No keyboard-only navigation of the menus was exercised: the six popups were opened with pointer clicks at measured button centres.
- No menu whose item list is longer than the window was tested; all six popups are 184 px or less tall at 750 px window height.
- The offscreen tests evaluate QML contracts with no window manager, so they cannot observe stacking, mapping order or focus transfer; the stacking result above comes only from the guest frames.

## 7. Verification

- `python tools/check_foundation.py`: PASS.
- `tests_after_fix.log`: 126 tests, OK, 13.280 s.
