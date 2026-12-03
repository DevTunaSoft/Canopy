# Canopy Classic — first native acceptance run, 2026-12-03

What ran, what was seen, what is broken, and how to repeat it.

Base: `integration/canopy-plasma6-20261127` at
`88bdf78af120d896428dbd3ce12ebc19b37f1094`. Evidence only: no source, QML/C++,
approved art, workflow or protected path is changed, and no screenshot is copied
into the repository. The PNGs stay in the operator recovery directory, cited below.

## 1. Environment

| Item | Exact value |
|---|---|
| Guest | `Canopy-Test-Plasma6`, Ubuntu 26.04 LTS, 1 vCPU |
| Session | SDDM autologin, `plasmax11`, X11 on `:0`, `Compositing Enabled=false` |
| Toolchain | Qt 6.10.2, CMake 4.2.3 |
| Run date | 2026-12-03; first launch 05:03Z, repeat capture 05:45Z |

## 2. What was run

Run in the guest from the repository root, then build and launch:

```bash
cmake -S prototype/classic -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build
DISPLAY=:0 QT_QPA_PLATFORM=xcb ./build/canopy-classic-spike \
  2>&1 | tee /tmp/canopy-classic-run.log
```

Observed in the guest build of the trunk: 67 Ninja steps, rc 0; artifact
`build/canopy-classic-spike`, 2,670,152 bytes. Stdout, in order:
`CANOPY_CLASSIC_WINDOW_READY`, then the launch-handler connection markers for the
Files, Browser, Photos, Terminal and Settings dock tiles; no missing-asset lines.

The working directory is load-bearing: run from the repository root (D2); the clone line for a from-scratch repeat is in section 7.

## 3. Result

| Check | Verdict | Basis |
|---|---|---|
| Guest build of the Classic spike | PASS | 67 Ninja steps, rc 0 |
| Binary produced | PASS | `build/canopy-classic-spike`, 2,670,152 bytes |
| Process reaches window-ready state | PASS | `CANOPY_CLASSIC_WINDOW_READY` on stdout |
| Dock handlers connected: Files, Browser, Photos, Terminal, Settings | PASS | connection markers on stdout |
| Menu bar with clock, Files window with macOS-style controls, six-icon dock, approved alpine wallpaper rendered | PASS | `canopy-classic-run-3.png` |
| Files backend usable from the Files window | FAIL | D1 |
| Launch from a working directory other than the repository root | FAIL | D2 |
| Session stays unlocked through the run | FAIL | D3 |

## 4. Evidence

Directory: `C:/Users/X1/hermes-first-task/recovery/evidence/`

`PASS` means the artifact exists, was inspected, and shows the stated content; none of these files is tracked in this repository.

| File | Captured | Shows | Verdict |
|---|---|---|---|
| `canopy-classic-run-1.png` | 05:01Z | Plasma X11 desktop, Canopy not running: bottom Plasma panel, clock, desktop shortcuts | PASS |
| `canopy-classic-run-2.png` | 05:02Z | Kubuntu lock screen over the session; the spike window is not visible (D3) | PASS |
| `canopy-classic-run-3.png` | 05:03Z | Spike window: menu bar `Files File Edit View Go Window Help`, clock `Thu 3 Dec • 5:03 AM`, Files window with red/yellow/green controls, six-icon dock, `File manager unavailable` line | PASS |
| `canopy-classic-trunk-c1003f97.png` | 05:45Z | Same state from the trunk checkout `c1003f97`: same menu bar, six-icon dock, Files window, `File manager unavailable` line | PASS |

## 5. Defects

| ID | Defect | Severity | Evidence | State |
|---|---|---|---|---|
| D1 | Files window shows `File manager unavailable - Check availability, then try again`; `Open in file manager` is disabled and the dock Files intent resolves to no backend in this guest. | High | `canopy-classic-run-3.png`, `canopy-classic-trunk-c1003f97.png` | OPEN |
| D2 | Wallpaper path is relative (`file:prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png`, `prototype/classic/Main.qml:39`), so the binary must start from the repository root; otherwise the wallpaper fails to load with no error. | Medium | `prototype/classic/Main.qml:39` | OPEN |
| D3 | The Plasma session locks after idle and covers the running spike; recovery was `loginctl unlock-sessions`. | Low | `canopy-classic-run-2.png` | OPEN (environment) |

Severity: High = a visible function does not work; Medium = correct run needs undocumented setup; Low = environment setting with a known workaround.

## 6. What this is not, and what is not verified

- Not a Plasma panel. The spike is one Qt `ApplicationWindow` titled
  `Canopy Classic — Technology Spike — Canopy Classic Spike`, drawing a desktop
  inside a window over the Plasma desktop; the Plasma bottom panel stays visible.
- Not a session replacement. SDDM still logs into `plasmax11`; no session, panel or compositor component was installed or replaced.
- Not accepted. Owner visual acceptance is NOT RUN and issue #107 (`P0 architecture
  gate: real Mint session/compositor and reversible shell integration`) is open.
- NOT RUN in this session: idle CPU/RAM sampling, 1200x750 and 760x500 captures, keyboard and screen-reader behaviour, GIO-enabled dock launch.

## 7. Reproduce in ten minutes

Assumes a booted guest with the Qt 6.10.2 development packages present; if configure
fails on missing Qt, the toolchain is the gap, not this repository.

1. Log in to `Canopy-Test-Plasma6` (SDDM autologin, `plasmax11`); `echo $DISPLAY` must print `:0`.
2. `sudo systemd-inhibit --what=idle:sleep --why=canopy-run sleep 900 &` to keep D3 from covering the run.
3. `git clone --depth 1 --branch integration/canopy-plasma6-20261127 https://github.com/DevTunaSoft/Canopy.git canopy-native && cd canopy-native`
4. `cmake -S prototype/classic -B build -G Ninja -DCMAKE_BUILD_TYPE=Release`
5. `cmake --build build` — expect 67 steps, rc 0.
6. `DISPLAY=:0 QT_QPA_PLATFORM=xcb ./build/canopy-classic-spike 2>&1 | tee /tmp/canopy-classic-run.log` — expect `CANOPY_CLASSIC_WINDOW_READY` within seconds.
7. Click the Files dock tile: the Files window opens and D1 appears in its status line.
8. `grep -c CANOPY_CLASSIC_WINDOW_READY /tmp/canopy-classic-run.log` — expect `1`.
9. `scrot /tmp/canopy-classic-native.png` (or `import -window root /tmp/canopy-classic-native.png`).

## 8. Provenance of this note

- The guest build log and raw stdout were not archived. The 67-step count and the
  2,670,152-byte size come from the session record
  (`C:/Users/X1/hermes-first-task/recovery/RECOVERY_BASELINE_2026-12-02.md`, §11.4);
  that table lists them beside the 05:03Z clone at `cca0bde6`, while the 05:45Z
  capture is named for `c1003f97`, so no step count is claimed separately for each.
  `git diff c1003f97 88bdf78a -- prototype/classic` is empty, so the captured
  desktop code is the code at this base; `git diff cca0bde6 88bdf78a --
  prototype/classic` touches only `SafeUriOpen.cpp` and `README.md`.
- Marker names are the ones `prototype/classic/main.cpp` emits at lines 2781
  (`CANOPY_CLASSIC_WINDOW_READY`), 2966 (Files), 2982 (Browser) and 3018 (remaining
  dock tiles); order and count are from the session record.
- SHA attribution: the 05:03Z launch used a shallow clone at `cca0bde6`; the 05:45Z
  capture is named for `c1003f97`. `git diff c1003f97 88bdf78a -- prototype/classic`
  is empty, so the captured desktop code is the code at this base;
  `git diff cca0bde6 88bdf78a -- prototype/classic` touches only `SafeUriOpen.cpp`
  and `README.md`.
- `python tools/check_foundation.py` at this base: PASS, rc 0. Full suite at
  `c1003f97`: `Ran 5025 tests in 514.002s`, `OK (skipped=51)`, rc 0
  (`C:/Users/X1/hermes-first-task/recovery/evidence/trunk-suite.log`); not re-run
  for this documentation-only change.
