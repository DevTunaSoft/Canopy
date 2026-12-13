# Guest acceptance evidence — 2026-12-04

Two guest acceptance runs, both on 2026-12-04 against `Canopy-Test-Plasma6`
(Kubuntu 26.04, X11, 1920x1080, kernel 7.0.0-44-generic). The first ran a
binary that was already in the guest; the second ran a trunk build made inside
the guest. This directory holds nine frames, a dock crop, both application
logs, and the verified `RECORD.json`. The README states what they show and
what they do not.

**Provenance is known for the second run, not the first.** The second run's
binary was built in the guest from `integration/canopy-plasma6-20261127` at
`c470bcc` and ran there; `guest-07`–`guest-09` and
`trunk-run-c470bccf.log` belong to that build, while `dock-crop.png` is a crop
of the first run's `guest-03.png`. What remains unproven is that
this locally built binary is byte-identical to a CI artifact — no diff against
one exists. The first run executed `./build/canopy-classic-spike` already
present in the guest and performed no install step (`installed_from` is `[]`),
so `guest-01`–`guest-06` show that a shell rendered, not what produced it.


## The window body, and two wrong readings of it

Every frame shows wallpaper in the client area of the Canopy window. That is not
transparency and not a rendering defect: `Main.qml:32` places
`Wallpaper { anchors.fill: parent }` as the first full-size child, and
`Wallpaper.qml`'s header states that the artwork is screen-sized and drawn at
the window's global position so the client area is "a viewport into the same
continuous picture". `ApplicationWindow.color: "#eef2f8"` sits behind that item
and is never visible.

Two readings were tried on this run and both were wrong. Reading the screenshot
alone concludes "the window is transparent". Reading a pixel sample alone
concludes "the declared background does not paint". The source settles it, and
only the source could: an opaque window painting a screen-aligned wallpaper is
pixel-indistinguishable from a transparent window at a screenshot.

`host_sha` in the record is `c470bccfdc31b7d9d9938b652d9d63cae6abdfd4` — the
commit the guest actually built and ran for the frames the record's two passing
gates cite (`trunk-run-c470bccf.log`, `guest-08-trunk-desktop.png`). The earlier
commit `4ab27a50` no longer appears as the record's identity: it was the trunk
tip when the record was first written, not the code that produced the captured
frames. The first run's binary remains unidentified, and the record says so in
its `not_observed` list rather than inheriting either SHA.

## `RECORD.json`, field by field

The record was verified against its schema (`canopy.acceptance-record/1`); the
values below are the file's own, unedited.

| Field | Value |
|---|---|
| `schema` | `canopy.acceptance-record/1` |
| `host_sha` | `c470bccfdc31b7d9d9938b652d9d63cae6abdfd4` |
| `installed_from` | `[]` — nothing was installed from a pull request |
| `guest.name` | `Canopy-Test-Plasma6` |
| `guest.resolution` | `1920x1080` |
| `guest.os` | `Ubuntu 26.04 LTS (Kubuntu), kernel 7.0.0-44-generic, X11 session` |
| `window_seconds` | `900` |
| `gates` | five entries, listed below |
| `not_observed` | nine entries, reproduced verbatim below |

## The five gates

| Gate | Outcome | Evidence |
|---|---|---|
| `host_doctor` | `not-run` | — (JSON `null`) |
| `vm_preflight` | `not-run` | — (JSON `null`) |
| `launch` | `passed` | [trunk-run-c470bccf.log](trunk-run-c470bccf.log) |
| `capture` | `passed` | [guest-08-trunk-desktop.png](guest-08-trunk-desktop.png) |
| `bundle` | `not-run` | — (JSON `null`) |

`not-run` is not a failure: those three gates have no artifact because they
were not executed, and the record says so rather than omitting them. The run
therefore establishes nothing about host health (`host_doctor`), the VM
preflight (`vm_preflight`), or an installable bundle (`bundle`).

The `launch` and `capture` gates cite the trunk run's log and desktop frame.
The first run's launch and capture are not separately gated by the record,
although its frames and log are committed here.

## Build in the guest

The second run did not use the pre-existing binary. The guest cloned
`integration/canopy-plasma6-20261127` at `c470bcc` and built it in place:

```bash
cmake -S prototype/classic -B build -G Ninja
cmake --build build -j1
```

The build completed 75/75 targets with exit code 0, and the resulting
`./build/canopy-classic-spike` was the binary that ran. No build log was kept;
the target count and exit code are recorded in the record's last `not_observed`
entry. No install step was performed, and the binary stayed in the guest tree.

## What was run, and when

- **First run, 00:14–00:22 CST** — `./build/canopy-classic-spike` that was
  already in the guest, of unknown provenance. Six frames and
  `overlay-capture.log`.
- **Build** — after `c470bcc` was available, in the guest, with the commands
  above (75/75 targets, exit 0).
- **Second run, frames written 00:48:51–00:51:04 CST** — the trunk build. The
  locker had re-engaged between runs, so the set opens on the lock screen
  (`guest-07`, clock 06:48:53 guest time), then the desktop with the Classic
  window (`guest-08`, 06:49), then the Settings overlay (`guest-09`).
  `trunk-run-c470bccf.log` was collected with it; `RECORD.json` was written at
  00:51.

The guest clock is six hours ahead of the host's CST — consistent with UTC —
so the in-frame times and the host file times describe the same instants.

`overlay-capture.log` records the first run's startup markers (window
activation adapter, Classic window ready, the quick-controls and settings
panels registered hidden, one overlay ordering driving z and focus rank, dock
wiring for Files, Browser, Photos, Terminal and Settings) and fifteen overlay
events — five opens, five closes, five focuses. It has no timestamps.

`trunk-run-c470bccf.log` is 77 lines: the same startup and ordering markers,
one Settings open event, and 58 `QML QQuickImage*: Cannot open` errors naming
23 distinct `qrc:/Canopy/Classic/assets/icons/*.svg` resources. No frame in
this set shows the launcher, so the visual effect of those missing icons is not
captured. Neither log carries per-frame trigger labels.

## What the screenshots show

- [guest-01.png](guest-01.png) — the first run's first frame: the guest's
  Kubuntu 26.04 login screen at 06:14:26 guest time.
- [guest-02.png](guest-02.png) — an entirely black 1920x1080 frame captured
  between the login screen and the first desktop frame; no window, dock,
  cursor or desktop element is visible.
- [guest-03.png](guest-03.png) — the first run's desktop: the Classic window
  over the wallpaper with an empty, see-through body, with a Files window
  open; rows 820–1079 of this frame are the committed `dock-crop.png`.
- [guest-04.png](guest-04.png) — the same desktop at 06:20; a pixel diff
  against `guest-03.png` is confined to the clock readouts (the desktop clock
  and the panel clock, both 06:15 to 06:20), so it adds no new shell state.
- [guest-05-settings.png](guest-05-settings.png) — the first run's Settings
  overlay, its rows mostly marked `Unavailable` for lack of a host control
  interface.
- [guest-06-notifications.png](guest-06-notifications.png) — the first run's
  Notifications overlay on its empty state: no notification service is
  connected.
- [guest-07-trunk-c470bccf.png](guest-07-trunk-c470bccf.png) — the lock screen
  at 06:48:53, the locker having re-engaged between the two runs.
- [guest-08-trunk-desktop.png](guest-08-trunk-desktop.png) — the trunk build's
  desktop at 06:49: Classic window chrome and an empty, see-through body over
  the wallpaper, a Files window open, and a dock of five icons plus Trash; the
  `capture` gate cites this frame.
- [guest-09-trunk-settings.png](guest-09-trunk-settings.png) — the trunk
  build's Settings overlay, painted opaque: pixel (960,560) is pure white
  (255,255,255), so this overlay does paint.
- [dock-crop.png](dock-crop.png) — a 1920x260 crop used for the dock icon
  count, byte-identical to rows 820–1079 of `guest-03.png`; left to right:
  Files, Browser, Settings, Photos, Terminal, Trash.

These are engineering frames, not owner approval; visual acceptance remains a
human step ([ACCEPTANCE_HOWTO.md](../ACCEPTANCE_HOWTO.md)).

They also do not carry the artifacts of the documented eight-state capture
harness: that script emits `01-default-desktop.png` through
`08-after-escape.png`, a `run.log`, and a `manifest.json` carrying the built
`git_sha`, the binary SHA-256 and the `wmctrl` window list. None of those
accompany these frames, so the runs cannot be tied to a binary hash, a capture
trigger, or a window list.

## Open discrepancies

1. **The window body does not render its declared colour.**
   `prototype/classic/Main.qml` sets `ApplicationWindow.color: "#eef2f8"`
   (238,242,248), and nothing in `prototype/classic/main.cpp`
   sets translucency, yet pixels inside the 1200x750 body read
   wallpaper colours: (254,202,139) at (400,400) in `guest-03.png` and again
   in the trunk build's `guest-08.png`. The record lists this as an unresolved
   discrepancy, not a confirmed design choice; this README follows it and does
   not call the transparency by design.
2. **The quick-controls overlay opened, by an unidentified route.**
   `overlay-capture.log` records `open overlay=quick_controls` at rank 3,
   `close overlay=quick_controls target=topmost`, and
   `focus overlay=quick_controls target=dock`, while `not_observed` says no
   shortcut was found and no dock affordance was located. No frame shows quick
   controls. The artifacts do not establish whether the open was the
   in-process probe named earlier in the log
   (`CANOPY_QUICK_CONTROLS_HOST_INJECTED: in-process view() only`) or a user
   action.

## Readings the run corrected in the operator

Two readings changed while the run was being recorded:

1. **The transparent window body is not explained by design.** The earlier
   reading — that the empty body was a transparent surface working as intended
   — was wrong and is retracted. The declared colour is `#eef2f8`, no source
   sets window translucency, and the pixels inside the body are wallpaper. It
   is now recorded as an unresolved discrepancy (see above).
2. **The first shortcut did open an overlay.** It appeared not to, because the
   first run's log shows `CLASSIC_OVERLAY_EVENT open overlay=settings`
   immediately followed by `close overlay=settings target=peer`: the overlay
   opened and the peer rule closed it. The log shows three further Settings
   opens, and `guest-05-settings.png` and `guest-09-trunk-settings.png` show
   the panel painted.

## What this run does not establish

The record's `not_observed` list, reproduced verbatim:

- the window background: pixels inside the 1200x750 window body read wallpaper colours (254,202,139 at 400,400), not the ApplicationWindow colour #eef2f8 (238,242,248); no source sets translucency, so this is an unresolved discrepancy, not a confirmed design choice
- quick controls overlay: no shortcut was found and no dock affordance was located
- launcher overlay: not opened during this run
- menu overlay: not opened during this run
- dock tile hover, drag, keyboard focus on a tile
- locked-session state and active input method
- any notification row: the centre reports its empty state because no service is connected
- dock badge counts: the badge view is registered absent and no producer is wired
- that the guest build equals the trunk: two builds were run, the second cloned from integration/canopy-plasma6-20261127 at c470bcc and built in the guest (75/75 targets, exit 0), but no diff of the resulting binary against a CI artifact exists

## Files and integrity

The PNGs, the logs and `RECORD.json` were copied byte-for-byte; no artifact was
edited. Sizes and SHA-256 digests of the committed files:

| File | Size (bytes) | SHA-256 |
|---|---|---|
| [guest-01.png](guest-01.png) | 129,345 | `ea827431dfaae1611bc8b6866bdf4c5adf9977e9bb9310d19ddbd4844aaf94d2` |
| [guest-02.png](guest-02.png) | 6,121 | `c1161e09bb43363d2777bdb410b3e59e98b33eae3b374322b5e86079ab089a12` |
| [guest-03.png](guest-03.png) | 2,534,642 | `e22706e2e03d14a9ae96c0a21cd9b9d232b80693801f209377d55b7b00c94545` |
| [guest-04.png](guest-04.png) | 2,535,156 | `67d3a2154750953a8f6236f0a4e397f876a948f3152436d8c97fe8dc47645d1f` |
| [guest-05-settings.png](guest-05-settings.png) | 2,449,442 | `aa21de490ae2b67e9672c67e2cef844822873b892c4b7003fbd02f7d543972f4` |
| [guest-06-notifications.png](guest-06-notifications.png) | 2,395,461 | `b4d7a6a4c3808f0c594fdb2d911daf4a60282292bcf00389e15b4bb82c330af1` |
| [dock-crop.png](dock-crop.png) | 611,435 | `6c90fba204d286d8caa40f192e83cbd7ef8398bccecc26ed6ca20b6d967efd14` |
| [guest-07-trunk-c470bccf.png](guest-07-trunk-c470bccf.png) | 131,829 | `3f80d0d0f40e61a340a30298e44664f1490314a7b0261b6489c70154284d4cb7` |
| [guest-08-trunk-desktop.png](guest-08-trunk-desktop.png) | 2,533,789 | `997f7f0997c957bebae71fa04588a712735206ffb669cae456bac434dbb9c1c4` |
| [guest-09-trunk-settings.png](guest-09-trunk-settings.png) | 2,449,437 | `89883ca23a528944315ff1ec8dc19683045d1a9f612ca3918821eac4f00a798b` |
| [overlay-capture.log](overlay-capture.log) | 1,917 | `e34a54ccaa4145dea5f98c151f7ebb00c6fa32670e905013f67add77a6a81881` |
| [trunk-run-c470bccf.log](trunk-run-c470bccf.log) | 8,599 | `3f5c4b57819262d0dda27ff826804ed77d1291564fad4597c3b4b56eea6aa672` |
| [RECORD.json](RECORD.json) | 1,894 | `0691fda7048f1ad66aac92f3ac5f2a68b664459843387e00b981b220bb25a614` |
