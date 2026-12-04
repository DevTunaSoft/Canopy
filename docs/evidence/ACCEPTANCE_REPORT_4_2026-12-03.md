# Acceptance report 4 — live Plasma 6 results at f1fa1785

Engineering evidence from the 2026-12-03 acceptance run of Canopy Classic in the
Plasma 6 guest. This is not owner visual approval and not a release verdict.

- **Build SHA:** `f1fa178567baee718ca8105b4cb1e7f703223e3f` — "Merge PR #857: quick controls show read-only host status" (2026-12-03 17:04:20 +0000)
- **Binary:** `/home/canopy/canopy-build-src/build/canopy-classic-spike`, SHA-256 `719ef2d829a062692fbe139415bf16abfb0d1897fffceda2be5d2b755efa0200`; `cmake --build build -j 2` on one vCPU, 39 targets, exit 0
- **Decision record:** [ADR-0003](../decisions/ADR-0003-live-claims-versus-self-tests.md); screenshots sit under `C:/Users/X1/hermes-first-task/recovery/acceptance4/`

## Verdicts

| # | Claim | Trigger | Screenshot | Verdict |
|---|---|---|---|---|
| 1 | Quick controls show real host values; disabled controls say why | Ctrl+Alt+Q | `harness-run-dispatchfix/06-quick-controls.png` | **FAILED (partial)** — Network and Session report real values; Power reports nothing although `BAT0` exists; Sound has no ALSA card. |
| 2 | Menu items behave per classification (ACTS / DISCLOSES) | click File at window +89,+16 | `manual/14-file-menu-click-no-popup.png`, `manual/15-penguin-menu-works.png` | **FAILED** — no top-bar menu opens, so no entry is reachable. |
| 3 | One overlay at a time: launcher → settings → quick controls | Ctrl+Space, Ctrl+Alt+S, Ctrl+Alt+Q | `manual/05-launcher-open.png`, `manual/06-settings-over-launcher.png`, `manual/07-quickcontrols-under-settings.png` | **FAILED** — settings opens over the launcher; quick controls open behind settings. |
| 4 | Escape closes the topmost overlay only, never the window | Escape ×3 from that stack | `manual/08-escape-once.png`, `manual/09-escape-twice.png`, `manual/10-escape-three.png` | **FAILED (partial)** — the first Escape closes only the focused overlay; the second and third do nothing. The window never closes. |
| 5 | Wallpaper loads with cwd `/home/canopy` | launch from `/home/canopy`, Files card closed | `manual/03-wallpaper-no-files.png` | **VERIFIED** — the window's drawable matches the approved 1920×1080 master at the corresponding screen offsets. |
| 6 | Files window opens and the footer does not claim unavailability | Ctrl+Space, Enter | `manual/13-files-opened.png` | **VERIFIED** — footer reads `Home · 8 places` and `Open in file manager`. |

## Failing evidence

**Menus (claim 2).** All six top-bar menus (`File`, `Edit`, `View`, `Go`,
`Window`, `Help`) do nothing on click: the button highlights, no popup appears,
three clicks one second apart produce byte-identical frames, and no QML warning
reaches the run log. The click lands on the measured centre of the File label
(glyphs span window x 79–97); `manual/14-file-menu-click-no-popup.png` shows the
highlighted button with no popup, and `manual/probes/probe-c1.png`, `probe-c2.png`
and `probe-c3.png` are identical. The inline penguin menu opens on the same mouse
path (`manual/15-penguin-menu-works.png`), which isolates the fault to the
`menusLoader` popup set. In `prototype/classic/ShellMenuBar.qml`, `openOwnedMenu()`
sets `menusLoader.active` and returns `false` while `menusLoader.item` is null;
nothing retries, so `openMenuAt()` is never reached.

**Overlay exclusivity (claim 3).** Settings opens over the still-open launcher:
`manual/05-launcher-open.png` shows the grid and `manual/06-settings-over-launcher.png`
shows the settings scrim with the `Files` and `Photos` tiles readable at its
edges. Quick controls then open underneath settings:
`manual/07-quickcontrols-under-settings.png` shows the settings card on top of
the quick-controls card. Settings is created at z=101 and quick controls at z=100
in `prototype/classic/main.cpp`; the centre-card area (760–1160 × 300–700)
measures 0.846 light in every state, so opening and closing quick controls
changes no pixel.

**Escape (claim 4).** The first Escape removes only the focused quick controls, an
invisible change; the second and third Escape change nothing.
`manual/08-escape-once.png`, `manual/09-escape-twice.png` and
`manual/10-escape-three.png` stay at 0.846 light. A click inside the settings card
followed by Escape also does nothing (`manual/11-focus-then-escape.png`), while a
click on the scrim closes the overlay (`manual/12-cleared.png`). Each overlay
handles `Keys.onEscapePressed` only while it holds `activeFocus`, and nothing
re-forces focus on the survivor. The Canopy process stays alive through every
round (`pgrep` confirms after each).

**Power row (claim 1).** `/sys/class/power_supply/BAT0` exists with
`capacity=100`, `status=Full`, `type=Battery`. Every sysfs attribute reports
`st_size=4096`, and the compiled probe's `readBounded()` rejects
`info.size() > limit` before reading (limit 16 for capacity, 32 for status), so
the reading is dropped as `file-too-large`; `harness-run-dispatchfix/06-quick-controls.png`
shows Power with no observation. Network (`Connected · enp0s3`) and Session
(`Active · tty`) do report; Sound reports nothing because `/proc/asound/cards`
holds `--- no soundcards ---`.

## Harness defect H1

The harness does not run as merged. The guest helper it writes defines
`cmd_inspect`, `cmd_click`, `cmd_key` and the other `cmd_*` functions and never
dispatches on `$1`, so every `guest <verb>` exits 0 with empty output and the run
stops at `guest inspect failed:` before any capture. `harness-run/manifest.json`
records `complete: false`, `exit_code: 2`, `state_count: 0`; run by hand the
helper returns rc=0 with no output, while calling `cmd_inspect` explicitly prints
`WORKDIR/BIN/BIN_SHA256/GIT_SHA`. A local 6-line dispatcher, kept outside the
repository, produces `harness-run-dispatchfix/` with 8/8 states and
`complete: true`; the defect is in `tools/qa/capture_classic_acceptance.sh` at
f1fa1785.

## How the run is invoked

```
capture_classic_acceptance.sh --ssh-host 127.0.0.1 --ssh-port 2223 \
  --ssh-key ~/.ssh/canopy_plasma6_ed25519 --vboxmanage \
  'C:/Program Files/Oracle/VirtualBox/VBoxManage.exe' --vm-name Canopy-Test-Plasma6 \
  --out-dir C:/Users/X1/hermes-first-task/recovery/acceptance4/harness-run \
  --workdir /home/canopy/canopy-build-src --enable-system-apps --settle 3
```

The eight harness states are `harness-run-dispatchfix/01-default-desktop.png` …
`08-after-escape.png`; manual states come from `VBoxManage controlvm …
screenshotpng` with `xdotool` at window `0x340000e` (1200×750 at 360,152).
