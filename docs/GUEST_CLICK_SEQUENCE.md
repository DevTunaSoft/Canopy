# The dock click acceptance check

`tools/qa/guest_click_sequence.sh` clicks every tile of a Classic dock once, at
the centre computed from the QML layout, and requires the guest log to answer
for that tile. It exists because of one sentence from the owner: **you click an
icon, it has to lead where it is supposed to.**

## Two docks, two claims

The product draws two docks from one Repeater in `Main.qml`:

| Mode | Tiles, left to right |
|---|---|
| `--mode approved` (shipping) | Browser, Mail, Files, Calendar, Photos, Music, Terminal, Settings |
| `--mode six` (default, older branch) | Files, Browser, Settings, Photos, Terminal, Trash |

The list, its order, the row width and therefore every centre are read from
`Main.qml` at run time. The script also keeps its own copy of both orders; if
the derived list disagrees with that copy the run **refuses before any click**
(`tile_table_mismatch`). That is the same discipline the dock constants already
apply to `Theme.qml`: neither side is allowed to drift silently.

Every evidence row carries two separate claims:

- **`expected`** — what this table says the tile must do. It is the contract,
  not a measurement. A refusal is the contract only where it is the honest
  answer: Mail, Calendar, Photos and Music have no installed app on the
  shipping guest, and Trash is the six-tile demo's backendless tile.
- **`measured`** — the category the product actually logged for that click,
  plus the surface it was drawn on.

`PASS` means `measured == expected`. `DIFF` means they disagree, and both
values stay in the row. A run against a fixed product therefore reads as a
diff, not as a rewrite of the table.

## The two tables

Measured column: what the product logged on the guest at this trunk
(`CANOPY_*_DOCK_*` bridges in `prototype/classic/main.cpp`); the harness fills
it in again on every run. Expected column: the contract above.

### `--mode approved` — the shipping eight-tile dock

| Tile | Centre | Expected | Measured today | Verdict |
|---|---|---|---|---|
| Browser | 373,680 | `launch` | `refused:no_app` (footer) | DIFF |
| Mail | 438,680 | `refused:no_app` | `refused:no_app` (footer) | PASS |
| Files | 503,680 | `preview` | `refused:no_app` (footer) | DIFF |
| Calendar | 568,680 | `refused:no_app` | `refused:no_app` (footer) | PASS |
| Photos | 633,680 | `refused:no_app` | `refused:no_app` (footer) | PASS |
| Music | 698,680 | `refused:no_app` | `refused:no_app` (footer) | PASS |
| Terminal | 763,680 | `launch` | `launch` (gio) | PASS |
| Settings | 828,680 | `panel` | `panel` (overlay) | PASS |

Six PASS, two DIFF. Browser has no browser to launch, and Files still goes
through the intent gate although its documented action is the Files preview
toggle (`Main.qml`, the dock delegate). Those two are product gaps the table
reports instead of absorbing: when #1114 lands, the same run is 8/8 with no
edit to this table.

### `--mode six` — the older branch

| Tile | Centre | Expected | Measured today | Verdict |
|---|---|---|---|---|
| Files | 438,680 | `preview` | `refused:no_app` (footer) | DIFF |
| Browser | 503,680 | `launch` | `refused:no_app` (footer) | DIFF |
| Settings | 568,680 | `panel` | `panel` (overlay) | PASS |
| Photos | 633,680 | `refused:no_app` | `refused:no_app` (footer) | PASS |
| Terminal | 698,680 | `launch` | `launch` (gio) | PASS |
| Trash | 763,680 | `refused:unknown_action` | `refused:unknown_action` (dock) | PASS |

Four PASS, two DIFF — the same two tiles. Everything else a deployment can get
wrong is a refusal, not a green: no window, the wrong display, the wrong window
size, a dock the window clips, a pointer that does not land on the pixel, a
tile list that disagrees with `Main.qml`, a silent tile.

## The commands

Approved mode is what ships and is what an acceptance run should use:

```bash
bash tools/qa/guest_click_sequence.sh \
  --mode approved \
  --ssh-host 127.0.0.1 --ssh-port 2223 \
  --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519" \
  --out-dir "$HOME/canopy-evidence/dock-clicks-approved-20261204"
```

The legacy six-tile dock:

```bash
bash tools/qa/guest_click_sequence.sh \
  --mode six \
  --ssh-host 127.0.0.1 --ssh-port 2223 \
  --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519" \
  --out-dir "$HOME/canopy-evidence/dock-clicks-six-20261204"
```

`--mode` defaults to `six`, so an existing command keeps its meaning.
`--ssh-host`, `--ssh-key` and `--out-dir` are required (or `CANOPY_SSH_HOST`,
`CANOPY_SSH_KEY`, `CANOPY_OUT_DIR`). The host, port and key are used in this
process only; they are never echoed, logged or written to the evidence
directory.

Exit codes: `0` every tile measured its expected category, `1` at least one
tile was `DIFF`, `SILENT`, `MISATTRIBUTED` or `AMBIGUOUS`, `2` refusal before
any click (unreachable guest, no window, wrong geometry, an unreadable or
disagreeing tile list), `3` the guest stopped answering mid-run.

## What the parent must provide

- A reachable guest over SSH, unlocked, on X11, with the Classic binary running
  at `1200x750` on a `1920x1080` display. The script **verifies** both and
  refuses; it never resizes the display or the window.
- For `--mode approved`, the binary started with `--approved-art-dir`: that
  flag is what selects the eight-tile Repeater branch. The harness cannot see
  the dock itself, so a six-tile dock driven in approved mode shows up as
  `SILENT`/`MISATTRIBUTED` rows (the centres no longer match the drawn tiles),
  which fails the run rather than passing it.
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

Nothing is hardcoded per mode. The constants are read from the product's own
QML, and `tests/test_c100_guest_click_sequence.py` re-reads those files and
fails if the script drifts:

| Constant | Value | Source |
|---|---|---|
| `DOCK_SIZE` | 96 | `Theme.qml` `dockSize` |
| `DOCK_PADDING` | 14 | `Theme.qml` `dockPadding` |
| `DOCK_SPACING` | 7 | `Theme.qml` `dockSpacing` |
| `DOCK_TILE_WIDTH` | 58 | `DockTile.qml` `width` |
| `DOCK_TILE_HEIGHT` | 70 | `DockTile.qml` `height` |
| `DOCK_BOTTOM_MARGIN` | 22 | `Main.qml` `anchors.bottomMargin` |
| `DOCK_EDGE_INSET` | 32 | `Main.qml` `Math.min(root.width - 32, …)` |

`Main.qml` centres the dock horizontally and the tile `Row` inside it, so with
`n` tiles

```
row width     = n*58 + (n-1)*7
dock width    = min(windowWidth - 32, row + 2*14)
tile centre x = (windowWidth - row)/2 + 29 + index*(58+7)     (rounded)
tile centre y = windowHeight - 22 - 96/2 = windowHeight - 70
```

At `1200x750` that is a `383x96` row in a `411x96` dock for six tiles, and a
`513x96` row in a `541x96` dock for eight. The eight-tile dock is 130px wider
and every centre moves 65px left. The script prints the dock rectangle it used
(`DOCK x=… y=… w=… h=… row=…`) before clicking.

The window origin is only an illustration: the helper clicks in screen pixels
and the script prints the window origin it read (`PREFLIGHT … at=X,Y`), so a
moved window is a number in the transcript, not a mystery screenshot.

## The pass condition

A tile passes when, within the wait window (default 30 polls × 0.1 s), the log
grew with at least one line that belongs to **that** tile and its category
equals the `expected` column. Categories come from a closed vocabulary:

- `panel` — a panel or overlay opened for this tile;
- `launch` — a launch was requested for this tile;
- `focus` — a focus handoff for this tile (named, no producer today);
- `preview` — a preview was toggled for this tile;
- `refused:<reason>` — the tile refused with a stable reason token:
  `no_app` (nothing installed to launch), `launch`, `unknown_action`.

Each marker also names the **surface** its line is drawn on (`footer`,
`dock_card`, `dock`, `overlay`, `preview`, `gio`). The same class of outcome
does not always come from the same place — Mail and Music refuse in the
launcher footer, Calendar and Photos on their own path, Terminal on the dock
card — so the row records where the evidence came from instead of assuming one
surface for all refusals.

Statuses, all but the first failing the run:

| Status | Meaning |
|---|---|
| `PASS` | `measured == expected` |
| `DIFF` | a valid line whose category is not the table's claim |
| `SILENT` | no line attributable to that tile at all |
| `MISATTRIBUTED` | the only line belongs to another tile |
| `AMBIGUOUS` | the only line is claimed by more than one tile (never guessed) |

```
VERDICT: FAIL tiles=8 pass=7 diff=1 silent=0 misattributed=0 ambiguous=0 other=0 mode=approved reason=not_every_tile_matched
DIFF tile=Files expected=preview measured=refused:no_app surface=footer
TABLE tile | centre | expected | measured | surface | verdict | evidence
TABLE Files | 503,680 | preview | refused:no_app | footer | DIFF | CANOPY_FILES_DOCK_INTENT_REFUSED "REJECT"
TABLE Mail | 438,680 | refused:no_app | refused:no_app | footer | PASS | CANOPY_MAIL_DOCK_INTENT_REFUSED "REJECT"
```

Attribution is per tile and unique: a test feeds each measured line back
through every tile's markers and requires exactly one match, including the pair
that prompted this rule — a Mail footer line must attribute to Mail and not to
Music, and vice versa. A line two tiles both claim (the product's
`CANOPY_REMAINING_DOCK_REJECTED`, which carries no tile name) is `AMBIGUOUS`
rather than attributed to whichever tile happened to be scanned first.

## Evidence directory

```
console.log            the harness transcript, including every computed centre
geometry.txt           mode, verified display, window size, window id and origin
REFUSAL                present only when the run refused before clicking
<index>-<tile>.events.txt   the exact log line that answered that tile
guest.log              the guest log from the run start, copied whole
table.tsv              one row per tile: centre, expected, measured, surface, reason, status, line
VERDICT                the verdict line, the DIFF lines and the table, in one file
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

`PASS` means each tile answered with the category the table claims. It does not
mean the dock looks right, that the right app came to the foreground, or that a
launch finished — only that the click reached a handler that said so on a named
surface. The harness cannot see the dock, so an approved-mode run on a
six-tile binary is caught by the centres disagreeing, not by counting tiles.
