# The shell window's background: opaque, and a viewport into the wallpaper

Record for trunk `c470bccfdc31b7d9d9938b652d9d63cae6abdfd4` (`integration/canopy-plasma6-20261127`), guest measurements of 2026-12-04. Contract: `tests/test_c100_window_background_contract.py`.

This replaces an earlier draft diagnosis. The premise of that draft — that the declared background "does not paint" because the window is transparent — was wrong. The window is opaque and painting. The source below is the whole explanation, and the shipped asset bytes confirm it.

## 1. What the window actually does

`prototype/classic/Main.qml:5` is the single root, an `ApplicationWindow`; `:11` sets `visible: true` (there is no host `show()` call), `:6-7` size it 1200x750 — exactly what `xwininfo` reported at `+360+152` — and `:13` declares `color: "#eef2f8"`.

`Main.qml:43` then places `Wallpaper { anchors.fill: parent; Component.onCompleted: root.startupMark("wallpaper") }` as the first full-size child. That child paints the entire client area, so the declared colour is behind it and is never visible in a normal frame.

`prototype/classic/Wallpaper.qml` does not paint a window-sized picture. Its header (`:8-13`) states the intent:

> The artwork belongs to the screen, not to this window. Drawing it from the window origin made the image restart at every window position, so a moved window showed a seam against the desktop wallpaper behind it. The image is now screen-sized and placed at the window's global position, which makes the client area a viewport into the same continuous picture.

The mechanism, line by line:

| Fact | Citation |
|---|---|
| item is clipped to the window | `Wallpaper.qml:17` `clip: true` |
| reads its host window | `Wallpaper.qml:25` `hostWindow: Window.window` |
| window global origin | `Wallpaper.qml:26-27` `windowGlobalX/Y` |
| artwork is screen-sized, not window-sized | `Wallpaper.qml:29-30` `Screen.width/height` |
| placement is `-windowX`, `-windowY` | `Wallpaper.qml:52-53` |
| screen-fixed path keeps a zero origin | `Wallpaper.qml:70-71`, `:78-79` |
| placement is computed from that origin | `Wallpaper.qml:81-83` |
| image uses the computed placement, not `anchors.fill` | `Wallpaper.qml:94-95` |
| artwork is cropped, never stretched | `Wallpaper.qml:105` |
| an opaque base colour sits under the image | `Wallpaper.qml:87` `color: "#92c7d9"` |

So for any window smaller than the screen (`screenFramed` true at `:70-71`), the body is the screen picture evaluated at the window's own screen coordinates. Same screen pixel, same colour — inside the window or outside it.

The host adds nothing that could change this. `main.cpp:7837` creates the engine, `:8152` loads `Main.qml`, `:8156-8157` refuse to continue unless the root is a visible `QQuickWindow`. Across `prototype/classic/*.cpp` and `*.h` there is no `WA_TranslucentBackground`, `WA_NoSystemBackground`, `WA_OpaquePaintEvent`, `setAttribute(`, `setFlags(`, `setOpacity(`, `setColor(`, `QSurfaceFormat`, `setGraphicsApi` or `setSceneGraphBackend` — zero occurrences in the tree. The only `Qt::transparent` in the directory is a `QImage` fill for dock icon canvases (`RoundedDockIconProvider.cpp:281,469`), not a window or widget attribute.

Startup flags do not reach the scene either. `--enable-system-apps` is read once at `main.cpp:7487` and every use of it is a launcher/probe/context-property decision (`:7488-7501`, `:7590`, `:7615`, `:8010`); no use touches a window, colour or opacity. The catalogue and system-app self-tests return before the engine exists (`:7455`, `:7558`, `:7598`, all before `:7837`), so no fixture run creates a window at all.

## 2. Two readings this defeats

**A screenshot alone reads as "the window is transparent."** The body is pixel-continuous with the desktop behind it by design, so the frame has no internal edge to see: whatever the desktop shows at the window's coordinates is what the window shows there too. The capture cannot tell "the window paints this" from "this shows through the window".

**A pixel sample alone reads as "the declared background does not paint."** `#eef2f8` at `Main.qml:13` is real and opaque, but `Main.qml:43` covers it. It is visible only if the image is absent or not yet loaded, and then the fallback is `#92c7d9` at `Wallpaper.qml:87`, not `#eef2f8` either. Sampling the body can never observe the declared colour; that is the design, not a failure.

## 3. What settles it

The measured pixels are the shipped artwork, byte for byte. The window is 1200x750 at `+360+152`; that width implies a 1920x1080 screen (the window is centred, and `x = 360` is exactly `(1920-1200)/2`), where `screenFramed` is true and the artwork sits at `x = -360, y = -152`. A screenshot point therefore maps 1:1 onto the same point of `prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png`:

| Screenshot point | Measured | Asset pixel | Match |
|---|---|---|---|
| 400,400 | (254,202,139) | (254,202,139) | exact |
| 1500,700 | (40,100,94) | (40,100,94) | exact |
| 960,300 | (229,223,193) | (238,209,195) | no — sample falls inside the Files preview window (`Main.qml:91-98`, `Theme.qml:17-18`), a child of the shell, not the desktop |

A window with an alpha surface would have shown the desktop's pixels here instead, and the desktop's wallpaper is not this asset. Two exact matches, plus a third sample that lands on another child of the window, describe a window that paints.

Independent confirmation available in the guest without guessing:

- `--self-test-screenshot <png>` captures through `window->grabWindow()` (`main.cpp:10837`), which reads the window's own framebuffer and cannot contain desktop pixels. Its frame showing wallpaper proves the window painted it.
- `xprop -id <window>` showing no `_NET_WM_WINDOW_OPACITY` rules out a compositor-side alpha on the window.
- Moving the window and recapturing: the artwork must translate with the window (`Wallpaper.qml:52-53`), never restart at the window origin.

## 4. The observation that would now be a symptom

If the client area ever stops being continuous with the desktop behind it at a known window position — a visible seam or rectangular edge where the body meets the desktop, or wallpaper that restarts at the window's top-left corner — that is the defect the `Wallpaper.qml:8-13` header describes coming back. Its cause would be the image anchored to the window origin (`anchors.fill: parent`, `x: 0`) or the screen-sized placement at `:29-30`/`:52-53` being lost. The contract test fails on exactly those edits.

A different symptom must not be read as the same one: a body uniformly `#eef2f8` (238,242,248) means the wallpaper image failed to load and the base colour is showing; a body uniformly `#92c7d9` means the image is missing and `Wallpaper.qml:87` is showing. Neither is a transparency defect.

## 5. Not determined here

- No guest run was performed for this record and no `xprop` or `QSG_INFO` output is included; the conclusion rests on source plus the shipped asset bytes. That is sufficient to say the window is opaque and painting, but it is not a compositor measurement.
- Which exact child pixel the `960,300` sample hit is inferred from geometry (`Main.qml:91-98`), not read off the capture; the capture itself was not available.
- This record does not claim any other window in the session is opaque, and it does not re-verify the earlier screenshot's stated window geometry beyond the arithmetic in section 3.
