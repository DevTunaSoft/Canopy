# The guest click sequence, as one script

`tools/qa/guest_click_sequence.sh` performs the Classic acceptance sequence
that the runbook (`docs/ACCEPTANCE_RUNBOOK.md`, PR #1072) documents and that
tonight was typed by hand: screenshot, read pixels, guess a coordinate, click,
read the log, repeat. It fixes and verifies the display geometry before it
clicks, photographs every step before and after, and writes a `VERDICT` that
says `FAIL` when a step's expected evidence is missing — including the two
panels whose evidence line cannot exist.

It never starts, stops or resets the VM, never builds, never installs and
never kills a process. It drives an app that is already running and leaves it
running.

## The command

```bash
bash tools/qa/guest_click_sequence.sh \
  --ssh-host 127.0.0.1 --ssh-port 2223 \
  --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519" \
  --guest-log /home/canopy/canopy-launch.log \
  --out-dir /c/Users/X1/canopy-evidence/clicks-20261204
```

`--ssh-host`, `--ssh-key` and `--out-dir` are the only required settings (or
`CANOPY_SSH_HOST`, `CANOPY_SSH_KEY`, `CANOPY_OUT_DIR`). The host, port and key
are used in the process only; they are never echoed, logged or written to the
evidence directory.

Exit codes: `0` every step passed, `2` configuration or preflight refusal (no
step ran), `3` a step failed, `4` nothing failed but a step is unproven, `5`
the guest stopped answering mid-run.

## What the parent must provide

- A reachable guest over SSH, already unlocked, on X11 (`DISPLAY=:0` by
  default), with the Classic binary running.
- The app's stdout/stderr in a readable file — `guest_launch.sh` writes
  `/home/canopy/canopy-launch.log`, which is the default. The `CLASSIC_OVERLAY_EVENT`
  lines only exist there.
- `xdotool`, `wmctrl`, `xrandr`, ImageMagick `import` and `pgrep` in the guest.
  `python3` plus `pyatspi` (or `gi`/`Atspi`) is required for the measured
  clicks; without it those steps fail by name with
  `reason=measure_unavailable`, which is a real failure, not a skip.
- A new output directory. The script refuses one that already holds a
  `VERDICT`, so a second run needs a second directory.

Before the first click it fixes the display to `1920x1080` and the window to
`1200x750`, then re-reads both and refuses to continue if either did not take.
It also re-reads them before **every** trigger and aborts on a mismatch, and it
discards any frame whose PNG header is not the verified size.

## The steps

Nine steps, eighteen numbered frames. Steps 01–08 are the eight documented
states; step 09 is the closing escape chain. `path=` is how the panel is
reachable at this trunk.

| Step | Path | Trigger | Expected evidence |
|---|---|---|---|
| `01-default-desktop` | none | activate the window, park the pointer bottom-right | the verified geometry itself |
| `02-menu-file` | `menu_bar` | click the File menu button at its measured centre | frame only |
| `03-menu-edit` | `menu_bar` | click the Edit menu button at its measured centre | frame only |
| `04-dock-files` | `dock_tile` | click the Files dock tile at its measured centre | frame only |
| `05-launcher` | `keyboard:no_dock_affordance` | `Ctrl+Space` | frame only |
| `06-settings` | `keyboard:no_dock_affordance` | `Ctrl+Alt+S` | `CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4` |
| `07-quick-controls` | `keyboard:no_dock_affordance` | `Ctrl+Alt+Q` | `CLASSIC_OVERLAY_EVENT open overlay=quick_controls target= rank= 3` |
| `08-notification-center` | `keyboard:no_dock_affordance` | `Ctrl+Alt+N` | frame only |
| `09-escape-chain` | `keyboard` | `Escape` until the event replay shows nothing open | `open_overlays == 0` |

The dock has exactly one real affordance at this trunk: `DockTile.onActivated`
toggles the in-window Files preview for the `Files` tile only. All other tiles
launch an application; the `Settings` tile does **not** open the settings
panel. That is why every overlay step uses the keyboard and says
`keyboard:no_dock_affordance`, while the one dock step is a measured click.

The clicks are never offsets. The File/Edit buttons and the Files tile are
located by accessible name in the window's accessibility tree, and the centre
is computed from the measured rectangle. A missing, duplicated, implausible or
out-of-window rectangle fails the step by name instead of clicking a guess.

## The two panels that emit nothing

`LauncherOverlay.qml` and `NotificationCenter.qml` declare no
`overlayStackEvent`, and `applyClassicOverlayOrder` connects only items that
do. There is no `overlay=launcher` and no `overlay=notifications` line to wait
for, and waiting for one wastes a cycle. Their frames stand on the operator's
eyes alone.

That gap is not softened here. Steps 02–05 and 08 have no machine-checkable
evidence, so they are recorded `UNPROVEN`, and an unproven step is not a pass:
while any step is unproven the `VERDICT` is `FAIL` with
`reason=unproven_steps`. A run of this harness cannot print `PASS` until the
product emits an event for those panels (or until the harness is changed to
claim less). The verdict names the gap every time instead of hiding it.

If one of those panels ever does emit `open overlay=<id>`, the step's log
slice will show it. The harness does not look for it today because the product
does not promise it; the frame is the only witness that exists.

## Evidence directory

```
console.log            the harness's own transcript, one line per decision
geometry.txt           verified display, window size and window id
windows.txt            wmctrl -lG before the run
01-…-before.png        18 numbered frames: <step>-before / <step>-after
09-escape-chain-after.png
<step>.events.txt      the guest log bytes written during that step only
guest.log              the guest log from the run start, copied whole
steps.tsv              one row per step: status, reason, evidence, visual, sha256
VERDICT                the verdict line, the named gap, and every step's evidence
```

`visual=changed|identical` is a comparison of the before and after frame
digests. It is never used to declare a pass: a clock tick changes pixels too.
It is used to declare a **failure** — a frame-only step whose frame did not
move at all is a trigger that did nothing, recorded as
`reason=no_visual_change`.

Evidence is scoped to the step. The harness records the guest log's byte
offset before the trigger and reads only the bytes written after it, so an
`open overlay=settings` left in the log by an earlier run cannot satisfy a
later step. If the log shrinks (the app restarted), the step fails with
`reason=log_rotated`.

A step also fails when the open is followed by its own
`close overlay=<same id> target=peer` before the frame: that panel was not on
screen when it was photographed.

## Re-runnable

- The guest helper is written to `$HOME/.cache/canopy/click-sequence.$$/`,
  removed by the `EXIT` trap, and its directory removed with `rmdir` (never
  `rm -rf`).
- Host-side `.part` frames and scratch files are removed by the same trap.
- The guest keeps running. Nothing is stopped, restarted or killed.
- One instance is required, and it is counted with `pgrep -x -- canopy-classic-`
  — the exact 15-character `comm`, because Linux truncates longer names. `pgrep
  -f` is never used: it would match this script's own SSH command line, which
  carries the binary name and the log path.
- The run refuses to start from a state that is not the desktop: if the log's
  own replay shows an overlay still open, it writes the verdict and exits
  without clicking.

## What a green would not prove

A `PASS` would mean every step carried its own evidence. It still would not
prove that the frames are what a human saw on the console — these are X root
window captures over SSH, not VirtualBox console screenshots — nor that the
binary under test equals a CI artifact, nor that the guest build equals trunk.
Those stay with `capture_classic_acceptance.sh` and the runbook's bundle step,
which record the binary SHA-256 and the window list.

## Dry run and tests

`--dry-run` prints the plan (step, path, expected evidence, frame names) and
exits `0` without opening a connection or writing a file. It needs no guest,
no key and no output directory.

`tests/test_c100_guest_click_sequence.py` pins the script without a VM: source
assertions for the SSH shape, the `pgrep -x` rule, the absence of kills and
suicide patterns, the step table and the verdict logic; plus dry-run runs and
source-level exercises of the click-target, event and replay decisions.
