> **ARCHIVED — HISTORICAL ONLY — DO NOT USE FOR CURRENT ENGINEERING.** This scratch PR body records a point-in-time performance evidence claim and superseded target assumptions. It is retained for traceability only and is not current implementation, testing, acceptance or release guidance. The active desktop target is KDE Plasma 6/KWin with Qt 6/KF6.

---

## M5 native performance/resource baseline (evidence-provenance correction)

Branch from exact `ec910d7a7275296ecbc8b5e5c459d356205165d1`; no shared prototype, visual, QML, asset or compiled-input file changed. Owned paths only: `tools/perf/**`, `docs/NATIVE_PERF_BASELINE.md`, `scratch/native_perf/**`. Draft only — no merge or self-approval.

### What ran (`NATIVE RUNTIME`, scoped to the existing X11 Plasma 6 guest)
- Guest facts `RAW` in `scratch/native_perf/raw/env_probe.txt`: Ubuntu 26.04, `canopy-plasma6` kernel `7.0.0-14-generic`, Plasma 6.6.7 / kwin-x11 6.6.4, Qt 6.10.2, 2 vCPU i5-1135G7 / KVM, 1920x1080@60 Hz. Host-side VirtualBox version, VM name/UUID, RAM and "no snapshot" are `NOT_RUN` (no host `VBoxManage` raw capture); SSH command endpoint is a documented command, not guest evidence.
- Two requested 300-second idle windows: STOCK_PLASMA6 shell (startplasma/kwin_x11/plasmashell) from SSH invocation `2026-11-28T04:40:20Z` (first sample `04:40:27Z`) to `04:45:38Z`, and CANOPY_CLASSIC shell + Canopy process `04:47:11Z`–`04:52:38Z`. Requested sampling interval 5 s, realised ~10 s: **30 sample instants / 120 parsed rows (302 s) stock and 44 / 176 (311 s) Canopy — 74 instants / 296 rows total**, not the earlier "61 instants" wording. Same guest and process set; per-window window identity is `EVIDENCE_GAP`.
- Stock shell: PSS 601,866 KiB mean / 610,423 KiB sum of peaks; 2.1291 % of one core. Canopy Classic itself: PSS 140,896 KiB (stock window) / 133,139 KiB (Canopy window), CPU 0.2185 % / 0.2090 % of one core; 106/102 context switches in 302/311 s. `kwin_x11` context switches 26.25 -> 43.47 /s.
- Frame pacing: wakeup-cadence `PROXY` (`kwin_x11` 42.567/s stock vs 71.733/s Canopy; p95 bucket 5 vs 7 at 20 ms). Real frame timestamps `NOT_RUN` (`perf_event_paranoid=4`, no KWin frame-time API).
- Background services: 28 system + 48 user units (`RAW` counts in `env_probe.txt`), including `app-canopy\x2dclassic@autostart.service`. The sibling rebuild hash `f7497694e81890e119a5f3b3b1306e13229dc585c87aeb15632f553eb4ca4011` is `RAW`; **executed-binary SHA is `EVIDENCE_GAP`** — no raw `/proc/5667/exe` hash exists, so the earlier running-binary SHA `4089251cf6a557d74ca308f3e32f59fea318f62d3285204e9ec7872bcc6b3f14` is withdrawn as evidence. Process start time, SDDM autologin and `DISPLAY=:0` are likewise `EVIDENCE_GAP`. Fresh binary probe: `NOT_RUN`.

### Evidence and honesty
- All numbers are recomputable from `scratch/native_perf/raw/*.tsv`, `*.json` and `SHA256SUMS.txt` with `tools/perf/native_idle_report.py`. `SYNTHETIC`: none. The stock TSV contains 120 malformed `S <n>` continuation lines that the parser skips; those raw bytes are retained and not counted as samples.
- Confound corrected: the sibling build's raw mtime is `2026-11-28T04:46:31Z` — **after** the stock window ended (`04:45:38Z`) and **before** the Canopy window began (`04:47:11Z`), i.e. in the gap, not "inside the stock window". Harness windows were visible in the between-window probe; per-window relaunch events are `NOT_RUN`. System-wide idle was only 19.8 % / 41.2 %, so shell CPU is **not a clean A/B**. Clean serialized A/B re-run: `NOT_RUN`.
- `NOT_RUN`: real frame timestamps, Canopy-free clean desktop, Linux Mint guest, hardware GPU, screen-reader behavior, CI-on-guest, visual acceptance, merge/release, live `/proc/<pid>/exe` hash, host VM-config capture, per-window inventory, clean serialized A/B.
- Verdict: `BASELINE_CAPTURED_NOT_ACCEPTED`. Stock shell PSS and Canopy's PSS/CPU exceed the engineering targets under this scoped, contended measurement; no release claim follows from it. No merge, no approval.
