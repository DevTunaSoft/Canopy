# Dock click acceptance — one command, one row per tile

The owner's rule is one sentence: **you click an icon, it has to lead where it
is supposed to.** On 2026-12-08 that sentence was checked by hand: a unit
clicked all eight dock tiles in the Plasma 6 guest, read the product log after
each click, and wrote down the window that opened
(`C:/Users/X1/canopy-work/vm-acceptance-20261208/`). The result was good
evidence and a session nobody wants to repeat.

`tools/qa/click_acceptance.sh` is that session as a command. It takes a tree
ref, builds or accepts a binary, clicks every tile the shell declares, and
writes one line per tile:

```
tile -> what the product reported -> the window that opened -> PASS/FAIL
```

It is guest-side evidence driven from the host and reads no PR, no GitHub and
no CI state. A run is one command:

```bash
tools/qa/click_acceptance.sh \
  --tree-ref adf556fb \
  --out-dir "$HOME/canopy-evidence/click-$(date +%Y%m%d-%H%M)"
```

Defaults are the acceptance guest: `canopy@127.0.0.1`, port `2223`, key
`~/.ssh/canopy_plasma6_ed25519`. `--ssh-target`, `--ssh-port` and `--ssh-key`
replace them; every value has a `CANOPY_*` environment equivalent.

## What the command does

1. **Resolves the ref.** `--tree-ref` is resolved on the host to a full commit
   (`HEAD` by default). Every file read after this point is read at that
   commit, not from the checked-out tree.
2. **Reads the tile list from the two declarations that must agree.** The names
   come from `prototype/classic/Main.qml` (the `canopyApprovedMode` branch of
   the dock `Repeater`) and from `approvedDockNames()` in
   `prototype/classic/WindowActivationState.cpp` (the compiled allowlist a tile
   must pass to be actionable). If the two lists differ the run stops before
   any SSH, naming both.
3. **Builds or accepts a binary.** By default the ref is synced with
   `git archive` and built in the guest with
   `cmake -S prototype/classic -B …/build -G Ninja -DCMAKE_BUILD_TYPE=Release`
   and `cmake --build … -j1 --target canopy-classic-spike`. `--build-path`
   uses an artifact already in the guest; `--guest-src` builds an existing
   guest tree in place. A missing artifact is a failure that names the path,
   never a skip.
4. **Starts the shell from that artifact** and waits for its window
   (`--approved-art-dir …/assets/approved --dock-clean-edges-review
   --enable-system-apps`, 1200x750 at 360,152). The previous instance is
   stopped by exact comm (`pgrep -x canopy-classic-`, one pid at a time); no
   `pkill -f`, no `pkill` at all.
5. **Clicks every tile.** The tile *centres* are read from the live AT-SPI
   tree at click time (`DockTile`'s `Accessible.name`, which is the tile's
   `iconName`, e.g. `Calendar`), never from a constant.
   Before each click the shell is re-activated and raised, the pointer is moved
   and checked to be over the shell window, and the log byte offset is taken.
   A tile the ref declares that the live tree does not render stops the run
   naming that tile - unless the shell's own log explains it as withheld
   (`CANOPY_DOCK_TILE_WITHHELD <Tile> <reason>`). That one exception is
   reconciled, not assumed: the withheld name must be one the ref declares, it
   must be absent from the accessibility tree, and it becomes its own
   `WITHHELD` row with the launcher's reason. A stale shell is a refusal, not a
   silent skip.
6. **Checks the destination, not the claim.** For each tile it records the
   activation line, the window id the product reported, the window title and
   `WM_CLASS` from `xprop`, one full-screen frame, and the log bytes that click
   produced.

## The pass rule

| What the product reported | What must be true | Status |
|---|---|---|
| `launched … window=N` | window `N` answers `xprop` with a title | PASS, or FAIL naming the tile if there is no window / no title |
| `focused` + `CANOPY_DOCK_FOCUS_RAISE_REQUESTED "<tile>" N` | window `N` exists and has a title | PASS, or FAIL naming the tile |
| `preview` | the in-window file view toggled (screenshot kept) | PASS as an in-window destination |
| `panel` | the in-window Settings panel opened (screenshot kept) | PASS as an in-window destination |
| `refused:<reason>` | — | FAIL, naming the desktop entries that are absent or broken |
| `CANOPY_DOCK_TILE_WITHHELD <Tile> <reason>` and no tile in the tree | the name is declared by the ref, the tile is not drawn, and the reason is one the launcher can state (`not-installed`, `hidden`) | WITHHELD - its own row, never a pass; the verdict reports `offered=N ... withheld=M` |
| no line within the bound | — | FAIL, named, log slice kept |

`preview` and `panel` pass as themselves because their destination *is* the
window they live in; the screenshot is the evidence. Everything that claims a
window is held to a window. A refusal is never softened: it is the tile failing
to lead anywhere, and the failure names the artifact — the candidate desktop
entries are resolved on the guest under `XDG_DATA_DIRS`, and each one is
reported `present`, `absent` or `broken:<binary>`. A withheld tile is likewise
never scored as a pass: it is a candidate the dock declined to offer, reported
with the launcher's own reason, and the verdict counts offered tiles and
withheld tiles separately so seven offered cannot read as eight declared.

## Measured run — the rule in the positive direction, 2026-12-10

Same guest, same harness, trunk `dc536bfa`, artifact
`/home/canopy/canopy-click-accept-dc536bfae371/prototype/classic/build/canopy-classic-spike`
(sha256 `cf22568b9cfb594146eef91ea90c3310ddaf3ef886dea878980c49ab8b28ff59`),
built `-j1` with `-DCANOPY_RUST_LAUNCH=OFF`. The withheld run below shows the
rule refusing. This run shows it **succeeding**: a calendar application appears
on the image, the tile returns, the click lands in a real window; the
application is then removed and the tile withdraws again with its sentence still
on the capsule. Four states, one binary. Evidence in
`docs/evidence/dock-calendar-capability-20261210/`.

```
state                   app                 offered pass fail withheld  Calendar
installed               gnome-calendar 50.0  8       8    0    0         launched window=60817413 "Calendar" [gnome-calendar]
capability-korganizer   korganizer 25.12.3   8       8    0    0         launched window=60817421 "Calendar  — KOrganizer" [korganizer]
removed                 none                 7       7    0    1         withheld not-installed
baseline-restored       none                 7       -    -    1         withheld not-installed
```

`org.gnome.Calendar.desktop` (`Categories=GNOME;GTK;Office;Calendar;Core;`,
`MimeType=text/calendar;`) is an id the closed table already names.
`org.kde.korganizer.desktop` (`Categories=Qt;KDE;Office;Calendar;`,
`MimeType=text/calendar;`) appears nowhere in that table: it was offered and
launched through the capability row (`{"Calendar", "text/calendar", "Calendar"}`
in `SystemAppLauncher.cpp`), which is the rule the withheld run exercised only
in its refusing direction.

```
CANOPY_APP_LAUNCH_REQUESTED: "Calendar"
CANOPY_DOCK_ACTIVATED "Calendar" launched launch_window=late window=60817413 raise=accepted latency_ms=18215
CANOPY_DOCK_TILES_OFFERED offered=8 declared=8
```

and after removal:

```
CANOPY_DOCK_TILE_WITHHELD Calendar not-installed
CANOPY_DOCK_TILES_OFFERED offered=7 declared=8
```

The capsule still says `Calendar not offered`, and opening it still reads
`Calendar is not installed on this system`.

## Measured run — `fix/dock-hide-unresolvable-tiles-20261210`, 2026-12-10

Guest `Canopy-Test-Plasma6`, 1920 x 1080 X11, shell restarted from
`/home/canopy/canopy-click-accept-fb5ea66084a0/prototype/classic/build/canopy-classic-spike`
(sha256 `39c6c25b93e00bb0a4428e2f7dd9bf19a2038d413357bf07d812c78bea7ab4a9`),
approved art directory `prototype/classic/assets/approved`, all application
windows closed first, so every app tile launched cold. The dock drew **seven**
tiles; the centres were derived from AT-SPI at click time: 765, 830, 895, 960,
1025, 1090, 1155 at y=832. Evidence in
`docs/evidence/dock-withheld-calendar-20261210/`.

```
TILE Browser -> reported launched window=52428821 -> title Mozilla Firefox [Navigator, firefox_firefox] -> PASS (window=52428821)
TILE Mail -> reported launched window=54525973 -> title Mozilla Thunderbird [Mail, thunderbird_thunderbird] -> PASS (window=54525973)
TILE Files -> reported preview -> title - [-] -> PASS (in_window_preview)
TILE Photos -> reported launched window=56623117 -> title Gwenview [gwenview, gwenview] -> PASS (window=56623117)
TILE Music -> reported launched window=58720274 -> title Elisa [elisa, elisa] -> PASS (window=58720274)
TILE Terminal -> reported launched window=60817421 -> title canopy-click-accept-fb5ea66084a0 : bash — Konsole [konsole, konsole] -> PASS (window=60817421)
TILE Settings -> reported panel -> title - [-] -> PASS (in_window_panel)
TILE Calendar -> withheld -> not-installed (reason stated by the shell)
VERDICT: PASS offered=7 pass=7 fail=0 withheld=1
```

The eighth declared tile, Calendar, is not drawn. The round does not take that
on trust: the shell's own log states it and the harness requires the line.

```
CANOPY_DOCK_TILE_WITHHELD Calendar not-installed
CANOPY_DOCK_TILES_OFFERED offered=7 declared=8
```

Screenshots: `tile-01-Browser.png` … `tile-07-Settings.png`; per-tile log
slices `slice-01-Browser.log` … `slice-07-Settings.log`; window snapshots
`windows-before.txt` / `windows-after.txt`.

## Measured run — trunk `adf556fb`, 2026-12-08

Guest `Canopy-Test-Plasma6`, 1920 x 1080 X11, shell restarted from
`/home/canopy/canopy-adf556fb/prototype/classic/build/canopy-classic-spike`
(sha256 `39c6c25b93e00bb0a4428e2f7dd9bf19a2038d413357bf07d812c78bea7ab4a9`),
all five application windows closed first, so every app tile launched cold.
Tile centres were derived from AT-SPI at click time: 732, 797, 862, 927, 992,
1057, 1122, 1187 at y=832.

```
TILE Browser -> reported launched window=56623125 -> title Mozilla Firefox [Navigator, firefox_firefox] -> PASS (window=56623125)
TILE Mail -> reported launched window=58720277 -> title Mozilla Thunderbird [Mail, thunderbird_thunderbird] -> PASS (window=58720277)
TILE Files -> reported preview -> title - [-] -> PASS (in_window_preview)
TILE Calendar -> reported refused:unavailable -> title - [-] -> FAIL (refused:unavailable missing=org.gnome.Calendar.desktop,org.gnome.Evolution.desktop)
TILE Photos -> reported launched window=60817421 -> title Gwenview [gwenview, gwenview] -> PASS (window=60817421)
TILE Music -> reported launched window=62914578 -> title Elisa [elisa, elisa] -> PASS (window=62914578)
TILE Terminal -> reported launched window=65011725 -> title canopy-adf556fb : bash — Konsole [konsole, konsole] -> PASS (window=65011725)
TILE Settings -> reported panel -> title - [-] -> PASS (in_window_panel)
VERDICT: FAIL tiles=8 pass=7 fail=1 failed=Calendar
```

| Tile | Reported | Window title | Status |
|---|---|---|---|
| Browser | `launched window=56623125` | Mozilla Firefox | PASS |
| Mail | `launched window=58720277` | Mozilla Thunderbird | PASS |
| Files | `preview` | in-window file view | PASS |
| Calendar | `refused:unavailable` | — | **FAIL** — no calendar entry installed |
| Photos | `launched window=60817421` | Gwenview | PASS |
| Music | `launched window=62914578` | Elisa | PASS |
| Terminal | `launched window=65011725` | canopy-adf556fb : bash — Konsole | PASS |
| Settings | `panel` | in-window Settings panel | PASS |

The one failure is the environment gap the hand round also found: no calendar
entry is installed in this guest, so the tile can only refuse. The script names
the two entries the allowlist would accept (`org.gnome.Calendar.desktop`,
`org.gnome.Evolution.desktop`), both `absent` in `candidates.tsv`. Install one
and the same command turns that row green; nothing in the product needs to
change for the tile to lead somewhere — measured on 2026-12-10 in the run above,
in both directions.

The second, warm run on the same build (the five apps already open) produced
`focused` for those five tiles with the same window ids and the same titles,
and the same verdict. `focused` is not a weaker pass than `launched`: it is the
same destination being raised instead of created, and the row says which one
happened.

The default path — no `--build-path` — was exercised end to end on the same
ref afterwards: `git archive` into the guest, `CONFIGURE_EXIT=0`,
`BUILD_EXIT=0`, fresh artifact sha256
`7593e02ae146341efbfd0b765b5f40362a9379b48891090e13499fa47919563a`, shell
restarted from that artifact, same seven passes and the same Calendar failure.
That is the repeatable form: one ref in, one binary that the guest actually ran,
one row per tile out.

## What evidence a run leaves

`--out-dir` must be new (a directory holding a `VERDICT` is refused, so two
runs can never overwrite each other). The script writes:

| File | What it is |
|---|---|
| `click-acceptance.tsv` | one row per tile: `tile, outcome, reported_window, window_title, wm_class, status, detail, screenshot` |
| `round.tsv` | the raw rows exactly as the guest wrote them (product line verbatim) |
| `tiles.tsv`, `tiles.json` | the live AT-SPI derivation: extents, centres, and every `* preview` candidate |
| `tile-NN-<Tile>.png` | one full-screen 1920x1080 frame per click, numbered in dock order (`tile-01-Browser.png` … `tile-08-Settings.png`) |
| `slice-NN-<Tile>.log` | the log bytes that tile's click produced, taken from the byte offset before the click |
| `candidates.tsv` | `tile, desktop-id, present/absent/broken, Exec` for every candidate the launcher may use |
| `windows-before.txt`, `windows-after.txt` | `wmctrl -l` at the start and end of the round |
| `plan.txt` | the resolved commit and the tile list |
| `console.log` | the transcript, including every click centre and every verdict line |
| `VERDICT` | the summary line, the commit, the binary sha256 and the table |

The screenshots are full frames, not crops, so the dock, the shell and the
destination window are in the same image. `slice-NN` is what makes a row
falsifiable: it is the product's own bytes between the offset taken immediately
before the click and the end of the read, so a line left by an earlier click
cannot satisfy a later tile.

The text artifacts of the measured run — `click-acceptance.tsv`, `round`'s
summary rows, `VERDICT`, `candidates.tsv`, `tiles.tsv` and the eight log
slices — are committed under
[`click-acceptance-20261208/`](click-acceptance-20261208/). The transcript and
the frames are not: the transcript names host paths, and the PNGs are ~15 MB
per run. Both stay in the run directory above.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | every tile led somewhere and every claimed window was found |
| 1 | at least one tile failed; `VERDICT` and the table name each one |
| 2 | refused before any click: bad ref, unreadable key, unreachable guest, existing output directory, missing artifact (named by path), tile declarations disagree |
| 3 | harness failure: a guest tool is missing, the shell did not come up, or the running shell does not render a tile the ref declares |

`--dry-run` prints the commit, the eight tiles and the build plan with no SSH,
no build and no click; it needs neither a key nor an output directory.

## What it never does

- No `pkill`. The shell is stopped by exact 15-character comm, one pid at a
  time, after `pgrep -x`.
- One SSH session at a time; scripts travel on stdin, and every argument that
  crosses the boundary is validated to `A-Z a-z 0-9 . _ / @ : + , = -`.
- One build job (`-j1`), one click per tile, one frame per click.
- It does not edit the repo, push, open a PR, resize the guest display or the
  window, or touch `.github/`.

## Why there is no Python test

The click path needs a live X session, AT-SPI and a real window manager, so a
test of the mechanics would either mock all three (and prove nothing about the
owner's sentence) or add a VM dependency to `foundation`. Neither is worth it,
and the tile list is not a constant that can drift: the script reads it from
the tree ref at run time and refuses when the two declarations disagree or when
the live shell does not render it. That check runs on every invocation,
including `--dry-run`, which is stronger than a unit test pinning a copy of the
list. No test methods were added and the Python suite is untouched.

## Limits

- `PASS` means each tile led to the window or in-window surface it claims. It
  does not prove the window is the *right* application beyond its title and
  `WM_CLASS`, both of which are recorded for the reader.
- A cold snap launch blocks the shell for up to ~50 s; the default wait is
  240 polls x 0.5 s per tile, which is the bound the 2026-12-07 measurements
  set. A launch that never happens still fails: the polls run out.
- The guest's X framebuffer can freeze after a long session (the 2026-12-08
  hand round hit it once). Every frame reading one colour is a display fault,
  not a product verdict; `sudo systemctl restart sddm` restores drawing and the
  same command then reproduces. The script does not restart the session.
