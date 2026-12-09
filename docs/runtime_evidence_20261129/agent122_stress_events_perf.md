# Agent 122 — real host events, runtime stress/fault injection/recovery and CPU/memory measurement

Owner directive SHA-256 `532c65af560eaf83c2d61a1ca2387de36821c3c90c8d88c7fde57b3db8d35373`; task scope: items 5–7 of the immediate runtime priority. All results below are real guest observations; no synthetic decision log is presented as a runtime result.

## Lease, environment and provenance

- Stress lease `vm_lease_20261129_runtime_stress` (`agent122-runtime-stress`): acquired **2026-11-29T03:32:46+00:00**, released **2026-11-29T04:04:24+00:00**. Acquisition was atomic (`O_CREAT|O_EXCL` equivalent: assert PENDING → write temp → `os.replace`) and only after reading build lease `vm_lease_20261129_runtime_build` at `status=RELEASED`, `released_utc=2026-11-29T03:32:22+00:00`. Heartbeat: `vm_runtime_20261129/lease_heartbeat_stress.jsonl` (LEASE_PENDING, LEASE_ACQUIRED, PHASE_PROBE, PHASE_TRANSFER, PHASE_HOST_EVENTS_DONE, PHASE_STRESS_PART1_DONE, PHASE_STRESS_PART2_DONE, PHASE_SEAL_PREP, LEASE_RELEASED).
- VM: `Canopy-Test-Plasma6`, UUID `3aecd840-4dd6-4481-913f-64a289da406d`, 4 GiB / 2 vCPU, NAT SSH `canopy@127.0.0.1:2223` with the supplied key only; no password, snapshot, revert, power change, other VM/process, repo edit, merge, approval, visual asset or global config was touched.
- Guest: Ubuntu 26.04 LTS, kernel `7.0.0-14-generic`, X11 `DISPLAY=:0`, `VGA-1` 1920x1080@60, `kwin_x11 --replace`, `plasmashell --no-respawn`. Compiled Canopy binary from agent121's exact live-tip build `3980d279bc8225fb310b28c18b8a50dbb6acfbe0`: `/home/canopy/canopy_runtime_3980d27/build/canopy-classic-spike`, ELF x86-64, SHA-256 `ca9f6ac4aa8f98e6021fd0573d6aa2f1155165396a9ca7b709ff3b376b778e8a`. The merged `scratch/native_host_wiring/**` evidence and reconciliation note were used to scope the runtime adapter boundary (its prior runtime status was `NOT_RUN`; no claim is made from its offscreen vectors here).
- Host-event contract source at pinned tip `1505f0e73c3f341972e355d8ea95b056d5a28751`, copied byte-exactly into the guest (guest SHA-256 rechecked, equal to `git show 1505f0e:<path> | sha256sum`):
  - `canopy_core/host_events.py` → `6d4b31b7e268f375f3f8548e02be863c2afa728fce6458628077c1a8c8e1b895`
  - `canopy_features/reliability/native_host_event_ceilings.py` → `4dba15f5cc8336d0385168746cdb9b9d7b87fcd7fc9b7ce25f33dd84a86dc51d`

## 1. NATIVE HOST-EVENT INTEGRATION — REAL GUEST DELIVERY

Two producers/listeners were compiled **inside the Linux guest** with the guest toolchain (gcc 15.2.0) and executed on the real session bus and real X server. Raw logs are in `agent122_runtime_artifacts/logs/`; local copies of the guest ELF binaries are in `agent122_runtime_artifacts/guest_binaries/`.

| Artifact | Exact source | Guest compile | SHA-256 (binary) | Result |
| --- | --- | --- | --- | --- |
| `dbus_gdbus_probe` | `agent122_scripts/dbus_gdbus_probe.c` (GDBus producer + signal subscriber) | `gcc -O2 -Wall -Wextra ... $(pkg-config --cflags --libs gio-unix-2.0)`, rc=0 (two unused-parameter warnings only) | `312f2319db7cf36d47cf7b6ed3d3b1d4e76bc718a56e88cb24d0261a24fe3d7d` | 24 signals sent, **24 truly delivered** by the guest session bus (`org.canopy.stress.Event.GuestEvent`), `PASS_REAL_DBUS_DELIVERY` |
| `x11_event_probe` | `agent122_scripts/x11_event_probe.c` (Xlib `XNextEvent` listener) | `gcc -O2 -Wall -Wextra ... $(pkg-config --cflags --libs x11)`, rc=0 | `55ddf18b3a4aabd6d2c0482663e17bf0fe209e1b16da9f25c5e61e266da2d9b2` | **20 real X11 events** from X server/KWin and `xdotool` input: 7 KeyPress, 6 KeyRelease, 3 Expose, 2 ConfigureNotify, 1 MapNotify, 1 Other; `PASS_REAL_X11_DELIVERY` |

- Real D-Bus log `logs/dbus_events_152419.log`: bus unique name `:1.613`, owner id 1, subscription id 3; 24 `SENT` and 24 `DELIVERED` rows with sender, path, `emitted_us`, `mono_us`, pid and UTC timestamps. Measured delivery latency (monotonic emitted→delivered) **mean 33.454 ms, peak 70.871 ms** over 24 real deliveries.
- Real KWin/Plasma bus names were observed on the session bus (`org.kde.KWin`, `org.kde.plasmashell`, `org.kde.screensaver`, `org.kde.StatusNotifierWatcher`, others). `gdbus monitor --dest org.kde.KWin` during rapid resize produced only the monitor banner (no KWin signals in that 16 s window); this is reported as an observation, not as a delivery failure of our compiled probe.
- `agent122_scripts/host_event_bridge.py` consumes only `DELIVERED` rows from the compiled listener and feeds **real event identifiers** through the exact pinned-tip contract (trusted callback allowlist + explicit subscribe + `HostEvents.emit` + `RefreshEpochController`). Result (`logs/contract_events.jsonl`, final summary): `real_dbus_records=24`, `callback_seen=24`, `epoch_events=24`, `epoch_producer_calls=24`, `epoch_rejections=0`, `accepted=48`, `dispatch_count=48`, `outcome_count=16`, `fingerprint_count=4`, `refresh_requests=8`, `rejected=0`, `status=PASS_REAL_EVENTS_THROUGH_CONTRACT`. The terminal `catalog-refresh-pending` latch/0 tokens is the contract's documented bounded-limiter behavior after a fast burst, not a dropped event.
- Label: **REAL_GUEST** for compiled D-Bus/X11 delivery and contract dispatch. The contract modules themselves are source-faithful copies of tip `1505f0e`; the values passed to them came from real bus events, not injected test payloads.

## 2. STRESS / FAULT INJECTION / RECOVERY (bounded, reversible)

Every scenario ran with a shell trap that restored `VGA-1` to 1920x1080 and unlocked the session; all commands were `timeout`-wrapped. Before/during/after logs: `logs/stress_part1.log` (SHA-256 `5b5814fbf0ea9f5e14de5e19b7351e16c966e4424b4120acf17b88e78f461640`) and `logs/stress_part2.log` (`907a02c75236bd6229c6ccf0edf0aa31442782ff20c06d75440ea497c23706db`).

| Scenario | Real injection | Observed during | Recovery evidence | Verdict |
| --- | --- | --- | --- | --- |
| Rapid resize (S1) | 12 × `xrandr --output VGA-1 --mode` cycling 1600x900 → 1366x768 → 1920x1080; compiled D-Bus probe repeated concurrently | Each logged ACTUAL mode matched request; Canopy PID 151263 alive on all 12 steps; KWin signal monitor ran 16 s | `MODE_AFTER=...1920x1080...`; `shots/s1_before.png` `943c2e67…`, `shots/s1_after.png` `516157e2…`; D-Bus rc=0 | PASS_RECOVERED |
| Compositor reconfigure + restart (S2) | `gdbus call org.kde.KWin /KWin org.kde.KWin.reconfigure` (rc=0), then `systemctl --user restart plasma-kwin_x11.service` (rc=0) | One transient black frame was captured (`shots/s2_reconfigured.png`, 6,136 bytes, SHA `86625d26…`) during reconfigure | KWin PID 113506 → **153004**, `xrandr` 1920x1080, `shots/s2_after.png` `c52ce81a…` shows desktop and Canopy window | PASS_RECOVERED; transient blank frame is real and recorded, not hidden |
| Shell-host restart (S3) | `systemctl --user restart plasma-plasmashell.service` (rc=0) | plasmashell PID 113528 → **153036** | `shots/s3_after.png` `280ca33b…`; Canopy PID 151263 unaffected | PASS_RECOVERED |
| Display disconnect/reconnect (S4) | `xrandr --output VGA-1 --off` (rc=0), 2 s, `--auto --primary` + forced 1920x1080 | During: `VGA-1 connected primary (no mode)`; app PID still 151263; `logs/s4_off.out`, `logs/s4_on.out` | `MODE_AFTER=...1920x1080...`; `shots/s4_after.png` `642d66bb…` | PASS_RECOVERED |
| Lock/unlock (S5) | `org.freedesktop.ScreenSaver.Lock()` (rc=0), 3 s, `loginctl unlock-session 1085` (rc=0), then `SimulateUserActivity()` | `GetActive` false → true → still true at immediate post-unlock sample; `shots/s5_after.png` `ceb0491d…` visibly shows the locked Kubuntu greeter (clock 03:48:44, no password prompt yet) | `shots/s6_after.png` `889d3f8e…` (03:49) shows the unlocked Plasma desktop with the Canopy window; final read-only check at 03:59:31: `SS_ACTIVE=false`, `LockedHint=no`, `State=active`; `shots/s10_seal.png`, host-side `shots/vbox_host_seal.png` `5d9bb715…` also unlocked | PARTIAL_AT_IMMEDIATE_SAMPLE → PASS_AFTER_RECOVERY |
| Repeated launch attempts (S6) | 8 × compiled binary with `--definitely-not-a-real-option-N`, 6 s timeout each | **All 8 rc=124 (timeout)**: the binary ignored the unknown option and stayed running; observed graphical output in `logs/s6_fail_*.out`. Original PID 151263 and window `54525966` unchanged; `shots/s6_after.png` | No orphaned extra Canopy processes at the end; base process/window intact | OBSERVED_DEFECT: no invalid-CLI rejection (not a clean launch-failure test) |
| Bounded disk pressure (S7) | Guarded by free-space check; `/tmp` free was **1,792,804 KiB (<2 GiB threshold)** | No file written; `df` before/after identical (tmpfs 2.0G, 205M used) | No cleanup needed | NOT_RUN (safety gate, deliberate) |
| Canopy shell-host kill/restart (S8) | `kill -TERM` PID 151263, `kill -KILL` fallback if still alive, then relaunch with same binary and X11/DBus env | `AFTER_KILL_ALIVE=NO`; new PID **153436** alive, window `54525970`; `logs/s8_restart_app.log` | `shots/s8_after.png` `2b96880b…`; no desktop break | PASS_RECOVERED |
| Idle recovery (S9) | 12 s idle, reactivate new window, two real `Ctrl+Alt+Q` toggles, 24 more real D-Bus events | `RECOVERY_WID=54525970`, activation rc=0, final D-Bus rc=0 | `shots/s9_final.png` `83b696a2…` shows unlocked desktop + Canopy window; final state check below | PASS |
| Genuine instability stop | None observed after recovery; display, compositor, shell and app all alive at release | — | — | NO_STOP_CONDITION |

Final read-only state at **2026-11-29T03:59:31+00:00** (`logs/final_state.sh` output captured in session): `kwin_x11` 153004, `plasmashell` 153036, `canopy-classic-spike` 153436; `VGA-1 connected primary 1920x1080+0+0`; ScreenSaver `GetActive=(false,)`, session `LockedHint=no`, `State=active`. VM remained running; no snapshot/revert/power change.

## 3. ACTUAL CPU / MEMORY MEASUREMENTS

Sampling used `/proc/<pid>/stat` (utime+stime, rss pages, threads, vsize) at 1 s intervals via `agent122_scripts/sample_proc.py`; CPU is percentage of **one core**, computed as Δ(utime+stime)/(CLK_TCK·Δt)·100. Raw TSV: `logs/sample_idle.tsv`, `logs/sample_resize.tsv`, `logs/sample_part2.tsv`. Point PSS came from `/proc/<pid>/smaps_rollup` (`Pss:`). `pidstat` was present but `/proc` sampling was chosen for per-PID consistency and raw reproducibility.

| Window | Process (pid) | Samples | RSS mean / peak (KiB) | VSZ peak (KiB) | CPU mean / peak (% of one core) | Threads peak |
| --- | --- | --- | --- | --- | --- | --- |
| Idle 20 s (before stress) | Canopy `canopy-classic-` (151263) | 20 | 235,012 / 235,012 | 1,259,724 | 0.00 / 0.00 | 10 |
| Idle 20 s | `kwin_x11` (113506) | 20 | 134,308 / 134,308 | 1,445,240 | 1.85 / 5.85 | 10 |
| Idle 20 s | `plasmashell` (113528) | 20 | 619,852 / 619,852 | 2,228,260 | 0.20 / 0.99 | 17 |
| Rapid-resize + D-Bus 18 s | Canopy (151263) | 16 | 235,012 / 235,012 | 1,259,724 | 7.31 / 15.55 | 10 |
| Rapid-resize + D-Bus 18 s | `kwin_x11` (113506) | 16 | 131,664.5 / 136,140 | 1,447,304 | 14.69 / 26.16 | 10 |
| Rapid-resize + D-Bus 18 s | `plasmashell` (113528) | 16 | 637,473.2 / 713,964 | 2,299,988 | 42.18 / 95.74 | 21 |
| Fault/recovery 35 s | Canopy (153436, after restart) | 35 | 243,451.3 / 245,676 | 1,319,140 | 3.48 / 44.97 | 12 |
| Fault/recovery 35 s | `kwin_x11` (153004, restarted) | 35 | 253,110.3 / 253,220 | 1,500,404 | 4.80 / 43.01 | 12 |
| Fault/recovery 35 s | `plasmashell` (153036, restarted) | 35 | 429,308 / 429,308 | 1,999,704 | 0.20 / 0.99 | 17 |

PSS point snapshots (KiB) before part 2 → after all scenarios: `kwin_x11` 139,336 → 137,899; `plasmashell` 311,468 → 307,505; Canopy 141,376 → 139,004. During the resize burst, plasmashell RSS peaked at 713,964 KiB and its CPU peaked at 95.74% of one core; after its later systemd restart it settled at 429,308 KiB RSS. These are observed values, not attributed root causes; no memory-leak claim is made from these short windows.

## 4. Limitations / NOT_RUN

- Disk-pressure saturation: NOT_RUN (free `/tmp` below the safety threshold); no fabricated pressure data.
- AT-SPI/screen-reader announcements and real physical monitor hotplug: NOT_RUN. D-Bus and X11 cover the compiled runtime integration requested; KWin D-Bus monitor captured no signals in the sampled window.
- Invalid-CLI rejection: observed failure of the compiled app to reject unknown options (8 timeouts); no product fix, repo edit or CI change was made under this scope.
- Final visual acceptance, protected PRs/holds, merges, approvals, CI gates, release decisions: NOT_RUN / out of scope. No repo file was modified.
- No 24-hour soak verdict is implied; earlier directives' resource targets are engineering targets, and these are scoped measured samples.

## 5. Sealing and handoff

- All raw logs, TSVs, screenshots, guest ELF binaries, exact contract sources, scripts and this report are hashed in `SHA256SUMS_agent122_20261129.txt` (generated from current bytes; verify with `sha256sum -c` from `.../canopy_reconcile_20261128/`).
- Stress lease is RELEASED at 2026-11-29T04:04:24+00:00 with final heartbeat `LEASE_RELEASED`. VM `Canopy-Test-Plasma6` left running, desktop unlocked, 1920x1080, processes listed above alive.
