# Agent 121 — consolidated native build, interactive startup and real screenshots

Directive SHA-256: `532c65af560eaf83c2d61a1ca2387de36821c3c90c8d88c7fde57b3db8d35373`
Lease: `agent121-runtime-build` (`EXCLUSIVE` while active), released `2026-11-29T03:32:22+00:00`
VM: `Canopy-Test-Plasma6`, UUID `3aecd840-4dd6-4481-913f-64a289da406d`, left **running** (`VMState="running"` at final check); VM was not stopped/restarted.

## Exact PASS/FAIL per deliverable

| # | Deliverable | Verdict | Evidence |
|---|---|---|---|
| 1 | Fetch exact integrated tip into isolated scratch dir | **PASS** | Requested pin `1505f0e73c3f341972e355d8ea95b056d5a28751` verified as a real commit and as an ancestor of the live integration tip. Live tip had advanced, so the **live exact SHA `3980d279bc8225fb310b28c18b8a50dbb6acfbe0`** was used (`Merge pull request #774 from DevTunaSoft/feature/native-display-response-kscreen-20261128-agent105`, 2026-11-29 02:42:51 +0000). Archive extracted to `.../runtime_native_20261129/src_tip`; tarball SHA-256 `369d3adeba05b176904b03184e4687d49392ba38612c64e61fc41d0d722763b1`. |
| 2 | scp to guest + successful consolidated native compile with real logs, SHA256SUMS, binary/provenance | **PASS** | Guest dir `/home/canopy/canopy_runtime_3980d27`; source tarball SHA-256 re-verified **in guest** as `369d3ade...763b1`, 1439 source files. `cmake -S src/prototype/classic -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -Wno-dev` → **rc=0**; `cmake --build build --parallel 2` → **rc=0**, **53/53** Ninja steps, final line `[53/53] Linking CXX executable canopy-classic-spike`. Binary `build/canopy-classic-spike` SHA-256 `ca9f6ac4aa8f98e6021fd0573d6aa2f1155165396a9ca7b709ff3b376b778e8a`, ELF 64-bit PIE x86-64, BuildID `ab3d0afd303a266a5f8a7bbe51b04518f58eb4ab`. Toolchain: cmake 4.2.3, ninja 1.13.2, g++ 15.2.0, Qt6Quick 6.10.2, gio-unix-2.0 2.88.0 (GIO compile path enabled). |
| 3 | Interactive desktop launch on `DISPLAY=:0` with process/window/X11 proof | **PASS** | Launched from `/home/canopy/canopy_runtime_3980d27/src` with `DISPLAY=:0 QT_QPA_PLATFORM=xcb setsid <binary>`. PID `151263`, PPID `1`, state `Ssl`, RSS ~226–235 MB, 12 threads. Window `0x0340000e` / `54525966`, title `Canopy Classic — Technology Spike — Canopy Classic Spike`, `_NET_WM_PID=151263`, `Map State: IsViewable`. Runtime log contains `CANOPY_CLASSIC_WINDOW_READY`, `CANOPY_QUICK_CONTROLS_REGISTERED`, `CANOPY_FILES_DOCK_NATIVE_LAUNCH_CONNECTED`. `xdpyinfo`: `1920x1080 pixels`, depth 24. Process and window still alive at final check. |
| 4 | Real scrot screenshots at 1920x1080, 1200x750, 760x500 via `xdotool windowsize --sync` | **PASS** | Screen held at 1920x1080 throughout; **no `xrandr --fb` was used**. `xdotool windowsize --sync` applied for each size; `scrot -u -o` captured the focused window. 1920x1080 additionally used `_NET_WM_STATE_FULLSCREEN` so the window could occupy the entire screen (without it KWin constrained it to 1920x998 because of the panel/title bar). PNG dimensions verified with `file`: 1920x1080, 1200x750, 760x500. Hashes below. |
| 5 | Hash/seal every artifact, leave VM running, release lease | **PASS** | Guest `SHA256SUMS` covered 17 artifacts; `sha256sum -c SHA256SUMS` returned **17/17 OK in guest** and again **17/17 OK on the host copy**. Lease JSON now `status=RELEASED`, `released_utc=2026-11-29T03:32:22+00:00`; `LEASE_RELEASED` heartbeat appended. VM still running. |

## Artifact paths and SHA-256

Host root: `C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/`

- Report: `agent121_native_build_startup.md` (sidecar `agent121_native_build_startup.md.sha256`)
- Isolated source checkout: `runtime_native_20261129/src_tip/`; source archive `runtime_native_20261129/canopy_src_3980d27.tar.gz` — `369d3adeba05b176904b03184e4687d49392ba38612c64e61fc41d0d722763b1`
- Guest-evidence mirror: `runtime_native_20261129/guest_evidence/`
  - `SHA256SUMS` — `e0079371a539643de2a47e86749e20efc2aa6dc1a2b6818833ff0525bda59e01`
  - `provenance.txt` — `e421c53d6c322e4a63e12a44c47105183e4f294b7d13cffb9161324522949d31`
  - `build/canopy-classic-spike` — `ca9f6ac4aa8f98e6021fd0573d6aa2f1155165396a9ca7b709ff3b376b778e8a`
  - `evidence/cmake-configure.log` — configure stdout/stderr, rc=0
  - `evidence/cmake-build.log` — 53 real Ninja steps, rc=0
  - `evidence/toolchain.txt`, `evidence/build_rc.txt`, `evidence/binary_sha256.txt`, `evidence/binary_file.txt`, `evidence/binary_ldd.txt`
  - `evidence/runtime.log` — live startup log
  - `evidence/runtime_attempt1_cwd_root.log` — retained diagnostic attempt with wrong working directory (wallpaper relative path unresolved); superseded by correct `src` cwd relaunch
  - `evidence/startup_probe.log` — ps, `/proc`, xdpyinfo, wmctrl, xdotool, xprop, xwininfo, runtime strings
  - `evidence/screenshot_capture.log` — exact resize/capture commands, geometry, state, PNG `file` output and per-image SHA-256
  - `evidence/screenshot_1920x1080.png` — `21f324682a46e3496050d1f091e0196775a693d04595b68f4a8bdc772d65764e`
  - `evidence/screenshot_1200x750.png` — `fb947f60acb483881b990054681689bd90e6e4a53d1eefb74fe366598a9b884e`
  - `evidence/screenshot_760x500.png` — `99885a198f316e941cc1292952a746a1bd8253c2e079d8451d5ceb3305128cf6`
- Guest originals: `/home/canopy/canopy_runtime_3980d27/` (same relative layout; tarball, provenance, SHA256SUMS, `build/`, `evidence/`)
- Lease: `vm_runtime_20261129/vm_lease_20261129_runtime_build.json`; heartbeat: `vm_runtime_20261129/lease_heartbeat_build.jsonl` (`LEASE_ACQUIRED`, `LEASE_VERIFIED`, `PHASE_FETCH`, `PHASE_FETCH_DONE`, `PHASE_TRANSFER`, `PHASE_BUILD_START`, `PHASE_BUILD_DONE`, `PHASE_STARTUP`, `PHASE_STARTUP_DONE`, `PHASE_SCREENSHOTS`, `PHASE_SEAL`, `LEASE_RELEASED`)

## Observed caveats (not failures of the runtime deliverables)

- CMake emitted static-QML-plugin link-target warnings (`qtquick2plugin`, `qmlplugin`, etc.) during configure; configure and build both exited 0.
- Runtime log contains Qt deprecation warnings about undeclared `text` parameters in signal handlers; the app reached `CANOPY_CLASSIC_WINDOW_READY`.
- Functional pixel inspection only: captured images show a rendered top bar, dock, Files window, sidebar, folder icons and readable text; they are not blank. The visible `File manager unavailable · Check availability, then try again` status and disabled `Open in file manager` button are application-state observations, not validated semantics.
- **No visual acceptance claim. No owner gate was filled. No merges, approvals, repo edits, visual asset edits, global config changes or named-hold changes were made. VM was not stopped or restarted.**
