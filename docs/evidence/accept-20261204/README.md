# Guest acceptance evidence — 2026-12-04

The first guest acceptance run of this cycle, captured on 2026-12-04 between
00:14 and 00:22 CST against the guest `Canopy-Test-Plasma6` (Kubuntu 26.04,
X11, 1920x1080, kernel 7.0.0-44-generic). This directory holds the six frames,
the application's own `overlay-capture.log`, and the verified `RECORD.json`.
The README states what those artifacts show — and what they do not.

**The guest binary's provenance is unknown.** The run executed
`./build/canopy-classic-spike` that was already present in the guest and
performed no install step: `installed_from` is `[]`. This is evidence that the
shell renders on this guest, not evidence that the trunk builds it. No hash of
the guest binary was captured, so it cannot be tied to `host_sha` or to any
commit.

## `RECORD.json`, field by field

The record was verified against its schema (`canopy.acceptance-record/1`); the
values below are the file's own, unedited.

| Field | Value |
|---|---|
| `schema` | `canopy.acceptance-record/1` |
| `host_sha` | `4ab27a5037187a8d57c6adafb493e83b173a17bf` |
| `installed_from` | `[]` — nothing was installed from a pull request |
| `guest.name` | `Canopy-Test-Plasma6` |
| `guest.resolution` | `1920x1080` |
| `guest.os` | `Ubuntu 26.04 LTS (Kubuntu), kernel 7.0.0-44-generic, X11 session` |
| `window_seconds` | `900` |
| `gates` | five entries, listed below |
| `not_observed` | nine entries, reproduced verbatim below |

`host_sha` is the integration trunk commit this evidence is committed on top
of. It identifies the host repository state, not the binary that ran in the
guest.

## The five gates

| Gate | Outcome | Evidence |
|---|---|---|
| `host_doctor` | `not-run` | — (JSON `null`) |
| `vm_preflight` | `not-run` | — (JSON `null`) |
| `launch` | `passed` | [overlay-capture.log](overlay-capture.log) |
| `capture` | `passed` | [guest-03.png](guest-03.png) |
| `bundle` | `not-run` | — (JSON `null`) |

`not-run` is not a failure: those three gates have no artifact because they
were not executed, and the record says so rather than omitting them. The run
therefore establishes nothing about host health (`host_doctor`), the VM
preflight (`vm_preflight`), or an installable bundle (`bundle`). `launch` and
`capture` are the only gates carried by evidence.

## What was run, and when

A guest acceptance run of the Canopy Classic shell: `./build/canopy-classic-spike`
was started inside `Canopy-Test-Plasma6`, and its own `overlay-capture.log` was
collected alongside six 1920x1080 frames.

- **00:14 CST** — the first frame: the guest's Kubuntu 26.04 login screen
  ([guest-01.png](guest-01.png), clock 06:14:26 guest time).
- **00:15 CST** — a black frame, then the first desktop frame with the Classic
  window open ([guest-02.png](guest-02.png), [guest-03.png](guest-03.png)).
- **00:20–00:22 CST** — the same desktop, then the Settings and Notifications
  overlays ([guest-04.png](guest-04.png),
  [guest-05-settings.png](guest-05-settings.png),
  [guest-06-notifications.png](guest-06-notifications.png), clocks 06:20–06:22
  guest time).

The guest clock is six hours ahead of the host's CST — consistent with UTC —
so the two readings describe the same instants. The record declares a
`window_seconds` of 900, while the frames themselves span about eight minutes
(06:14:26 to 06:22); the artifacts are not a continuous recording of the
declared window.

The log records the app's startup markers (window activation adapter, Classic
window ready, the quick-controls and settings panels registered hidden, one
overlay ordering driving z and focus rank, dock wiring for Files, Browser,
Photos, Terminal and Settings) and then fifteen overlay events — five opens,
five closes, five focuses. It contains the application's own markers only; it
has no timestamps and no per-frame trigger labels.

## What the screenshots show

- [guest-01.png](guest-01.png) — the first frame: the guest's Kubuntu 26.04
  login screen at 06:14:26.
- [guest-02.png](guest-02.png) — an entirely black 1920x1080 frame; no
  window, dock, cursor or desktop element is visible.
- [guest-03.png](guest-03.png) — the Classic window over the desktop with an
  empty, fully transparent body, beside an open Files window; the `capture`
  gate cites this frame.
- [guest-04.png](guest-04.png) — the same desktop at 06:20; a pixel diff
  against `guest-03.png` is confined to the clock readouts (the desktop clock
  and the panel clock, both 06:15 to 06:20), so it adds no new shell state.
- [guest-05-settings.png](guest-05-settings.png) — the Settings overlay open
  over the shell, its rows mostly marked `Unavailable` because no host control
  interface is present.
- [guest-06-notifications.png](guest-06-notifications.png) — the Notifications
  overlay open on its empty state: no notification service is connected.

These are engineering frames, not owner approval; visual acceptance remains a
human step ([ACCEPTANCE_HOWTO.md](../ACCEPTANCE_HOWTO.md)).

They also do not carry the artifacts of the documented eight-state capture
harness: that script emits `01-default-desktop.png` through
`08-after-escape.png`, a `run.log`, and a `manifest.json` carrying the built
`git_sha`, the binary SHA-256 and the `wmctrl` window list. None of those
accompany these frames, so the run cannot be tied to a binary hash, a capture
trigger, or a window list.

## Where the artifacts disagree

`not_observed` says no shortcut produced the quick-controls overlay and no dock
affordance was located, yet `overlay-capture.log` records
`open overlay=quick_controls` at rank 3, followed by
`close overlay=quick_controls target=topmost` and
`focus overlay=quick_controls target=dock`. No frame shows quick controls. The
artifacts do not establish whether that open was the in-process probe named
earlier in the log (`CANOPY_QUICK_CONTROLS_HOST_INJECTED: in-process view()
only`) or a user action, and this README does not choose between them. The
honest reading is that the overlay was opened by something, and that nothing
here shows what it looked like.

## What this run corrected in the operator

Two readings were corrected by the artifacts, and both corrections are
observations about the run rather than product changes:

1. **The transparent window body is by design.** The empty body in
   `guest-03.png` and `guest-04.png` is the 1200x750 surface rendering
   transparent, not a failed paint.
2. **The first shortcut did open an overlay.** It appeared not to, because the
   log's first event is `CLASSIC_OVERLAY_EVENT open overlay=settings`, closed
   immediately by `close overlay=settings target=peer`: the overlay opened and
   the peer rule closed it. The log shows three further Settings opens, and
   `guest-05-settings.png` shows the panel rendered.

## What this run does not establish

The record's `not_observed` list, reproduced verbatim:

- the window body with no overlay open renders nothing: the 1200x750 surface is transparent by design, so the empty body in guest-03 is not evidence of a fault
- quick controls overlay: no shortcut produced it and no dock affordance was located
- launcher overlay: not opened during this run
- menu overlay: not opened during this run
- dock tile hover, drag, keyboard focus on a tile
- locked-session state and active input method
- any notification row: the centre reported its empty state because no service is connected
- dock badge counts: the badge view is registered as absent and no producer is wired
- that the installed build matches host_sha: the guest runs ./build/canopy-classic-spike of unknown provenance, and no install step was performed in this run

## Files and integrity

The PNGs, the log and `RECORD.json` were copied byte-for-byte; no artifact was
edited. Sizes and SHA-256 digests of the committed files:

| File | Size (bytes) | SHA-256 |
|---|---|---|
| [guest-01.png](guest-01.png) | 129,345 | `ea827431dfaae1611bc8b6866bdf4c5adf9977e9bb9310d19ddbd4844aaf94d2` |
| [guest-02.png](guest-02.png) | 6,121 | `c1161e09bb43363d2777bdb410b3e59e98b33eae3b374322b5e86079ab089a12` |
| [guest-03.png](guest-03.png) | 2,534,642 | `e22706e2e03d14a9ae96c0a21cd9b9d232b80693801f209377d55b7b00c94545` |
| [guest-04.png](guest-04.png) | 2,535,156 | `67d3a2154750953a8f6236f0a4e397f876a948f3152436d8c97fe8dc47645d1f` |
| [guest-05-settings.png](guest-05-settings.png) | 2,449,442 | `aa21de490ae2b67e9672c67e2cef844822873b892c4b7003fbd02f7d543972f4` |
| [guest-06-notifications.png](guest-06-notifications.png) | 2,395,461 | `b4d7a6a4c3808f0c594fdb2d911daf4a60282292bcf00389e15b4bb82c330af1` |
| [overlay-capture.log](overlay-capture.log) | 1,917 | `e34a54ccaa4145dea5f98c151f7ebb00c6fa32670e905013f67add77a6a81881` |
| [RECORD.json](RECORD.json) | 1,692 | `cabaaee20edabab7691df6b04d9c5c583b3344f2c86830bcbbf1e468cd3aa90a` |
