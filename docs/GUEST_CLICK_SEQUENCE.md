# The dock click acceptance check

`tools/qa/guest_click_sequence.sh` clicks every Classic dock tile once, at the
centre computed from the QML layout, and requires the guest log to answer for
that tile. It exists because of one sentence from the owner: **you click an
icon, it has to lead where it is supposed to.**

Measured on the guest at trunk `7a4e143e`, one click per tile, log delta per
click:

| Tile | Measured line | Category |
|---|---|---|
| Files | `CANOPY_FILES_DOCK_INTENT_REFUSED "REJECT"` | `refused:dock_intent` |
| Browser | `CANOPY_BROWSER_DOCK_INTENT_REFUSED "REJECT"` | `refused:dock_intent` |
| Settings | `CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4` + `CANOPY_SETTINGS_DOCK_PANEL_OPENED` | `panel` |
| Photos | `CANOPY_APP_LAUNCH_UNAVAILABLE: "Photos"` + `CANOPY_REMAINING_DOCK_LAUNCH_REFUSED "Photos"` | `refused:launch_unavailable` |
| Terminal | `CANOPY_APP_LAUNCH_REQUESTED: "Terminal"` + `CANOPY_TERMINAL_DOCK_LAUNCH_REQUESTED` | `launch` |
| Trash | `CANOPY_APP_LAUNCH_REJECTED: unknown dock action` | `refused:unknown_action` |

Those six lines are the `expected` column today. They are the current truth,
not the desired product: three tiles refuse, one opens a panel, one launches,
and one is rejected as an unknown action. A tile that produces **nothing** is
`SILENT`, and `SILENT` fails the run. That is the whole point — the product is
silent or wrong on most of the dock, and this script says so out loud instead
of turning a no-op into a green.

## The command

```bash
bash tools/qa/guest_click_sequence.sh \
  --ssh-host 127.0.0.1 --ssh-port 2223 \
  --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519" \
  --out-dir "$HOME/canopy-evidence/dock-clicks-20261204"
```

`--ssh-host`, `--ssh-key` and `--out-dir` are required (or `CANOPY_SSH_HOST`,
`CANOPY_SSH_KEY`, `CANOPY_OUT_DIR`). The host, port and key are used in this
process only; they are never echoed, logged or written to the evidence
directory.

Exit codes: `0` every tile answered with its expected category, `1` at least
one tile was `SILENT`, `MISATTRIBUTED` or `WRONG`, `2` refusal before any click
(unreachable guest, no window, wrong geometry), `3` the guest stopped answering
mid-run.

## What the parent must provide

- A reachable guest over SSH, unlocked, on X11, with the Classic binary running
  at `1200x750` on a `1920x1080` display. The script **verifies** both and
  refuses; it never resizes the display or the window.
- The app started the documented way, which is what puts the log where the
  script expects it:

  ```bash
  bash tools/qa/guest_launch.sh \
    --ssh-host 127.0.0.1 --ssh-port 2223 \
    --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519"
  ```

  `guest_launch.sh` exports `DISPLAY=:0`, `QT_QPA_PLATFORM=xcb`, unsets
  `WAYLAND_DISPLAY`, and redirects the binary's stdout **and** stderr into
  `/home/canopy/canopy-launch.log`. The script reads that file; a different
  `--guest-log` must also carry both streams.
- `xdotool` and `pgrep` in the guest. No ImageMagick, no `python3`, no
  accessibility bus: the click target is arithmetic, and the evidence is the
  log.
- A new output directory. The script refuses one that already holds a
  `VERDICT`, so a second run needs a second directory.

The DISPLAY setup can be checked by hand before a run:

```bash
ssh -i "$HOME/.ssh/canopy_plasma6_ed25519" -p 2223 canopy@127.0.0.1 \
  'DISPLAY=:0 xdotool getdisplaygeometry'      # must print: 1920 1080
ssh -i "$HOME/.ssh/canopy_plasma6_ed25519" -p 2223 canopy@127.0.0.1 \
  'DISPLAY=:0 xdotool search --onlyvisible --name "Canopy Classic"'
```

If either prints nothing, the script refuses with `REFUSED: ... no click was
made`; it does not guess a window or a coordinate.

## Where the coordinates come from

Nothing is hardcoded. The constants are read from the product's own QML, and
`tests/test_c100_guest_click_sequence.py` re-reads those files and fails if the
script drifts:

| Constant | Value | Source |
|---|---|---|
| `DOCK_SIZE` | 96 | `Theme.qml` `dockSize` |
| `DOCK_PADDING` | 14 | `Theme.qml` `dockPadding` |
| `DOCK_SPACING` | 7 | `Theme.qml` `dockSpacing` |
| `DOCK_TILE_WIDTH` | 58 | `DockTile.qml` `width` |
| `DOCK_TILE_HEIGHT` | 70 | `DockTile.qml` `height` |
| `DOCK_BOTTOM_MARGIN` | 22 | `Main.qml` `anchors.bottomMargin` |
| `DOCK_EDGE_INSET` | 32 | `Main.qml` `Math.min(root.width - 32, …)` |

`Main.qml` centres the dock horizontally and the tile `Row` inside the dock, so

```
row width     = 6*58 + 5*7                    = 383
tile centre x = (windowWidth - 383)/2 + 29 + index*(58+7)
tile centre y = windowHeight - 22 - 96/2      = windowHeight - 70
```

At `1200x750` the six centres are:

| Index | Tile | Centre (window pixels) | Screen (window at 360,165) |
|---|---|---|---|
| 0 | Files | 438,680 | 798,845 |
| 1 | Browser | 503,680 | 863,845 |
| 2 | Settings | 568,680 | 928,845 |
| 3 | Photos | 633,680 | 993,845 |
| 4 | Terminal | 698,680 | 1058,845 |
| 5 | Trash | 763,680 | 1123,845 |

The window origin is only an illustration: the helper clicks in screen pixels
and the script prints the window origin it read (`PREFLIGHT … at=X,Y`), so a
moved window is a number in the transcript, not a mystery.

Every run prints each centre before it clicks (`CLICKTARGET <tile> index=…
centre=x,y`), so a wrong x is visible in the output. Before pressing, the guest
helper also reads the window under the pointer and refuses with
`pointer_over_other_window` if the pixel belongs to the wallpaper or another
window. A stale coordinate cannot become a silent no-op.

## The pass condition

A tile passes when, within the wait window (default 30 polls × 0.1 s), the log
grew with at least one line that belongs to **that** tile and its category
equals the `expected` column. Categories come from a closed vocabulary:

- `panel` — a panel or overlay opened for this tile;
- `launch` — a launch was requested for this tile;
- `focus` — a focus handoff for this tile;
- `preview` — a preview was toggled for this tile;
- `refused:<reason>` — the tile refused with a stable reason token
  (`dock_intent`, `launch`, `launch_unavailable`, `unknown_action`,
  `unavailable`).

`focus` and `preview` are named but unproven today: no tile emits either, and
the vocabulary is closed so a future line has a name rather than a guess.

A line that belongs to another tile is `MISATTRIBUTED`. A line of the wrong
category is `WRONG` — a valid but unexpected answer, e.g. Files suddenly
launching. No attributable line is `SILENT`. All three fail the run, and the
table shows the difference:

```
VERDICT: FAIL tiles=6 pass=5 silent=1 misattributed=0 wrong=0 other=0 reason=not_every_tile_answered
TABLE tile | centre | expected | actual | evidence | status
TABLE Files | 438,680 | refused:dock_intent | refused:dock_intent | CANOPY_FILES_DOCK_INTENT_REFUSED "REJECT" | PASS
TABLE Photos | 633,680 | refused:launch_unavailable | - | - | SILENT
```

Attribution is unique: a test feeds each measured line back through every
tile's markers and requires exactly one match. Trash's line carries no tile
name; it is attributable because `Trash` is the only dock label with no GIO
candidate, so `CANOPY_APP_LAUNCH_REJECTED: unknown dock action` can only come
from that click. If a second such label ever appears, that marker must gain a
name in the product.

## Evidence directory

```
console.log            the harness transcript, including every computed centre
geometry.txt           verified display, window size, window id and origin
REFUSAL                present only when the run refused before clicking
<index>-<tile>.events.txt   the exact log line that answered that tile
guest.log              the guest log from the run start, copied whole
table.tsv              one row per tile: centre, expected, actual, reason, status, line
VERDICT                the verdict line and the table, in one file
```

Evidence is scoped to the click. The helper takes the log's byte offset
immediately before `xdotool click`, waits for the log to grow and then go quiet
for two polls, and returns only the bytes after that offset. A line left in the
log by an earlier run — or by the overlay dismissal at the start of the same
click — cannot satisfy a later tile. If the log shrank (the app restarted), the
tile fails with `reason=log_rotated`.

## Re-runnable, and what it never does

- The guest helper is written to `$HOME/.cache/canopy/dock-clicks.$$/`, removed
  by the `EXIT` trap, and its directory removed with `rmdir` (never `rm -rf`).
- The guest keeps running. Nothing is started, stopped, restarted or killed.
- Exactly one instance is required, counted with `pgrep -x -- canopy-classic-`
  — the exact 15-character `comm`, because Linux truncates longer names.
  `pgrep -f` would match this script's own SSH command line, which carries the
  binary name and the log path, so it is never used.
- It never builds, installs, resizes the display or the window, or opens the
  VM console.

## What a green would not prove

`PASS` means each of the six tiles answered with the category recorded today.
It does not mean the tile leads where a user expects: Files still refuses
instead of opening a file manager, and Photos and Trash still refuse. Changing
the product turns the `expected` column into a diff, not a paragraph, and the
table must be updated with the new measured truth in the same change.

It also does not prove that the binary under test is a CI artifact or that the
guest build equals trunk. That stays with `capture_classic_acceptance.sh` and
the runbook's bundle step, which record the binary SHA-256.

## Dry run and tests

`--dry-run` prints the constants, the dock rectangle and all six computed
centres, then exits `0` without a connection or a file. It needs no guest, no
key and no output directory:

```
DOCK x=394 y=632 w=411 h=96 row=383
CLICKTARGET Files index=0 centre=438,680 expected=refused:dock_intent
…
```

`tests/test_c100_guest_click_sequence.py` pins all of it without a display:
the SSH shape, the no-kill/no-VM rules, the tile table, the closed vocabulary,
the constants against the QML files, the centres against an independent model
of the layout, every classification outcome, the verdict aggregation, and an
end-to-end run against a stub `ssh` that records each click and grows a log per
click. A tile made silent, or made to answer with another tile's line, fails
there exactly as it fails on the guest.
