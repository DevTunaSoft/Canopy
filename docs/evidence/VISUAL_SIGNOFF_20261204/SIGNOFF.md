# Two visual decisions, one page

**Accept or decline. Nothing here is decided, and no option is favoured.**

Both changes are open pull requests against `integration/canopy-plasma6-20261127`.
Everything below is a frame the CI job captured, or a labelled reconstruction — never
a mock-up passed off as a screenshot.

| | change | pull request | code commit |
|---|---|---|---|
| 1 | a **Controls capsule** beside the dock | [#1079](https://github.com/DevTunaSoft/Canopy/pull/1079) | `b9e2ee78` |
| 2 | **two launcher icons**: an alias, and a label-only entry | [#1085](https://github.com/DevTunaSoft/Canopy/pull/1085) | `cd639e1b` |

Read §3, *what these frames do not prove*, before you answer. It is short, and two of
its entries change how much the pictures are worth.

---

## The two questions

**Q1 — the capsule.**

> Keep the Controls capsule exactly as the frames show it — dark surface, 8 px to the
> right of the dock, visible in approved mode — or change its surface to the approved
> dock's light colour before it lands?

| answer | what happens |
|---|---|
| **A. Accept as framed** | `#1079` lands as it stands: a dark capsule beside a light approved dock, 3.87 : 1 between the two surfaces, placement as measured in §1. |
| **B. Accept placement, change surface** | The same box stays at the same coordinates and adopts the approved dock literals; that needs a token decision (it would then use the approved fill/border, not `dockSurface`/`dockBorder`), and behaviour and tests do not move. |
| **C. Decline** | No capsule. A pointer user has no way to open quick controls; only `Ctrl+Alt+Q` reaches the panel, and the panel stays undiscoverable on screen. |

**Q2 — the two icons.**

> Accept `System Settings` showing `settings.svg` and `Startup Disk Creator` staying
> label-only — or decline the alias, or decline label-only for Startup Disk Creator?

| answer | what happens |
|---|---|
| **A. Accept both** | `#1085` lands as written: System Settings draws the approved settings glyph, Startup Disk Creator draws nothing and logs nothing. |
| **B. Decline the alias** | Both entries go label-only. Smaller diff, every failed load still gone, no entry reuses `settings.svg`. |
| **C. Decline label-only for Startup Disk Creator** | That one entry needs an approved disk/USB mark that does not exist; until one is drawn it stays blank-with-an-error, and `#1085` cannot merge as written for it. |

---

## 1. The Controls capsule (#1079)

One `Button` anchored to the dock's right edge, 8 px away, carrying the word
**Controls**. It exists because a mouse user had no way to open the quick-controls
panel (network, sound, power, session) — only `Ctrl+Alt+Q` did anything.

### The two frames, side by side

| 1200 × 750 | 1920 × 1080 |
|---|---|
| ![whole frame at 1200x750](pill-1200x750.png) | ![whole frame at 1920x1080](pill-1920x1080.png) |
| `pill-1200x750.png` | `pill-1920x1080.png` |

Both at the dock, **1:1 pixels, no scaling**:

| 1200 × 750 crop | 1920 × 1080 crop |
|---|---|
| ![dock and capsule crop at 1200x750](crop-1200x750-dock-capsule.png) | ![dock and capsule crop at 1920x1080](crop-1920x1080-dock-capsule.png) |

The capsule alone at 3× (nearest-neighbour, so the pixels stay square):

![capsule at 3x](crop-1200x750-capsule-3x.png)

### Geometry, relative to the dock

Measured from the two frames, and reproduced by the declarations in `Main.qml`
(`anchors.left: dock.right`, `leftMargin: 8`, `height: canopyTheme.barHeight`,
`verticalCenter: dock.verticalCenter`) and `DockTile.qml` (`width: 58`, `height: 70`,
`spacing: 7`, `dockPadding: 14`).

| | 1200 × 750 | 1920 × 1080 |
|---|---|---|
| dock box (measured) | x 329–870, y 632–728 | x 689–1230, y 962–1058 |
| dock width | 541 px (8 × 58 + 7 × 7 + 2 × 14) | same, 541 px |
| capsule box (measured) | x 879–954, **y 665–694** | x 1239–1314, **y 995–1024** |
| capsule size | **76 × 32** px | **76 × 32** px |
| gap to the dock | **8 px** | **8 px** |
| vertical alignment | centred on the dock: 32 px above, 32 px below | same |

The capsule is **outside** the dock, not a ninth tile: the dock measures 541 px,
which is exactly the eight tiles plus padding. Had the capsule been inside, the
same dock would measure 625 px. It does not.

Three consequences of that geometry, all checked against the declarations:

- The capsule hangs off the dock's right edge, so it moves with the dock and it is
  **not centred in the window** — at 1200 px its right edge is 245 px from the
  window edge, at 1920 px it is 605 px from it.
- At **760 × 500** the capsule would sit at x 658–734, y 414–446, i.e. 25 px inside
  the window. **No captured frame shows it there** — see below.
- Below a window width of **573 px** the dock fills the window
  (`width: Math.min(root.width - 32, …)`) and the capsule would be drawn 68 px past
  the right edge. Nothing tests that: the capture harness refuses any size under
  720 × 480 (`main.cpp`, "Self-test size outside supported test range").

### What the 760 × 500 frame actually shows

![whole frame at 760x500](pill-760x500.png)

`pill-760x500.png` — the Applications launcher is open and its panel reaches down to
about y 470, which covers the dock band (y 382–478). Neither the dock nor the capsule
is visible in this frame, and nothing in it is clipped: the dock is simply behind the
launcher. **The placement at this size is arithmetic, not a picture.**

### Which theme tokens it uses

| what | value | from |
|---|---|---|
| surface | `canopyTheme.dockSurface` = `#d91f2326` | `Theme.qml` |
| border | `canopyTheme.dockBorder` = `#80f7f5eb` | `Theme.qml` |
| corner radius | `canopyTheme.cornerRadius` = `24` | `Theme.qml` |
| height | `canopyTheme.barHeight` = `32` | `Theme.qml` |
| label colour | `"#f7f5eb"` | a literal, copied from the existing chrome text |
| label | 13 px, `Font.Medium`, 12 px left/right padding, 0 top/bottom | `Main.qml` |

No new palette entry, no new artwork, no change to any existing item: the `Main.qml`
diff is **56 added lines and no deletions**.

### Is it visible in approved mode? Yes — and that is the visual question

The `Button` declares no `visible` binding, so it is always visible. The frames are
approved mode (`--self-test-approved`, eight dock tiles), and the capsule is in them.

But the two surfaces do not match. In approved mode the dock switches to light
literals — `#b0d6e8f6` fill, `#e1faffff` border — while the capsule keeps the dark
`dockSurface` / `dockBorder` tokens. The frames show it exactly that way:

| | sampled pixel | |
|---|---|---|
| approved dock fill | (116, 131, 144) | light blue-grey |
| capsule fill | (26, 40, 49) | near-black |

Those two samples are a composite contrast of **3.87 : 1** — the capsule reads as a
dark chip floating beside a light dock. It is the one thing in the change that the
approved-art vocabulary does not already name.

### What happens on keyboard focus

Read from the source, because no frame shows a focused capsule:

- It is in the Tab order (`activeFocusOnTab: true`).
- On focus the border goes from 1 px to **2 px**; the border **colour does not
  change** (it is `dockBorder` either way), and the fill does not change.
- A tooltip reading **Quick controls** appears on hover *or* focus.
- `Accessible.name` is **"Quick controls"** while the visible label says
  **"Controls"** — a screen reader and the screen would not use the same word.
- `Accessible.onPressAction` routes to the same opener as a click.

---

## 2. The two launcher icons (#1085)

Two catalogue entries asked qrc for an SVG that is not in the bundle, so both drew a
blank tile and logged a failed load. `#1085` answers them differently.

**The alias, in words.** The launcher may only build a `qrc:` URL for a name in a
closed list of six bundled icons (`browser, files, photos, settings, terminal,
trash`). On top of that sits a one-entry alias table:

```qml
readonly property var bundledIconAliases: ({
    "system settings": "settings"
})
```

So **System Settings** — a title that comes from the host's installed-application
list, not from the bundle — is folded to `settings` and draws the already-approved
`assets/icons/settings.svg`. **Startup Disk Creator** is not in either list, so it
gets an empty string, draws no artwork, and keeps its label and its geometry.

### The tiles, before and after

`System Settings`:

| before | after |
|---|---|
| ![System Settings tile, no artwork](tile-system-settings-before-reconstruction.png) | ![System Settings tile with settings.svg](tile-system-settings-after-reconstruction.png) |
| no artwork, failed load, "Cannot open" in the log | the approved `settings.svg` glyph |

`Startup Disk Creator`:

| before | after |
|---|---|
| ![Startup Disk Creator tile, no artwork](tile-startup-disk-creator-before-reconstruction.png) | ![Startup Disk Creator tile, label only](tile-startup-disk-creator-after-reconstruction.png) |
| no artwork, failed load, "Cannot open" in the log | no artwork, no failed load — **visually the same tile** |

**Both rows are reconstructions, not screenshots.** Each cell is drawn at the
launcher's cell size for 1200 × 750 — 193 wide × 116 tall (`cellWidth =
Math.min(193, width / columns)`, `cellHeight = panel.height < 410 ? 98 : 116`; at
760 × 500 the same cell is smaller) — with the icon 54 × 54 and the label 13 px
`#2c4055`, in a browser, from the repository's own `settings.svg`. No frame in either
pull request shows these two tiles at all (§3). What the "before" cells replace is a
real log line, from the trunk build in the Plasma 6 guest:

```
qrc:/Canopy/Classic/LauncherOverlay.qml:662:29: QML QQuickImage*: Cannot open: qrc:/Canopy/Classic/assets/icons/system settings.svg
qrc:/Canopy/Classic/LauncherOverlay.qml:662:29: QML QQuickImage*: Cannot open: qrc:/Canopy/Classic/assets/icons/startup disk creator.svg
```

(`docs/evidence/accept-20261204/trunk-run-c470bccf.log`, lines 61 and 62 — two of 58
such lines, 58 distinct URLs.)

### The consequence of declining each

- **Decline the System Settings alias** → System Settings also renders label-only:
  no new artwork and no failed load, but the `settings.svg` association is dropped,
  and `kde system settings` — the same surface, deliberately left out of the table —
  will inherit whatever rule is chosen here.
- **Decline Startup Disk Creator being label-only** → that entry needs an approved
  disk or USB mark, and none exists (the bundle holds six SVGs: browser, files,
  photos, settings, terminal, trash; `files.svg` is a folder and would say the wrong
  thing), so the entry either stays blank with a console error or waits for new
  artwork — and `#1085` cannot merge as written for that entry.

---

## 3. What these frames do not prove

- **None of them was taken in the Plasma 6 guest.** All three `pill-*.png` frames come
  from the CI job `qt-evidence` on a GitHub runner, captured with
  `xvfb-run` and `QT_QUICK_BACKEND: software` from `--self-test-approved`. The guest
  was not touched for this page. A CI frame is a real frame from the real compiled
  binary — but it is not Mint/KWin, not a real session, and not your screen.
- **No screen reader was exercised.** Every accessibility statement in this page
  (the name "Quick controls", the press action, the Tab stop) is read from source.
  Nothing here was spoken by a real AT, and nothing here is a claim that it works
  with one.
- **No frame shows the dock on a clean desktop.** The Applications launcher is open
  in all three, and every one carries the message *"Files could not be launched"*.
  You are seeing the capsule beside a dock in an error state, never at rest.
- **No frame shows either launcher icon.** Every frame lists the eight fixture apps
  (Browser, Mail, Files, Calendar, Photos, Music, Terminal, Settings) — no
  `System Settings`, no `Startup Disk Creator`. The 1085 frame is included below for
  exactly that: it is the frame that was offered as icon evidence, and it does not
  contain the icons.

  ![the 1085 launcher frame](launcher-1085-1200x750.png)

- **The alias is not exercised in approved mode.** `source:` takes the image-provider
  branch when `approvedMode` is true, and every captured frame is approved mode — so
  `bundledIconUrl()` is not on the path any frame took.
- **The focus state was never photographed**, and whether the active Qt Quick
  Controls style paints its own focus ring on top of the 2 px border is not
  observable in any frame.
- **The 760 × 500 placement is arithmetic**, not a picture (§1).
- **Five images on this page are not screenshots**: the four launcher tiles in §2,
  named `…-reconstruction.png`, and the 3× capsule crop, which is a nearest-neighbour
  enlargement of a real frame.
- **No pointer click was driven.** That a click opens the panel is contracted in
  source and through the bridge, not observed.

---

*Evidence record, artifact URLs, commit SHAs, frame digests and the per-claim ledger:
[README.md](README.md).*
