# Resource / stability measurement protocol — CDX Classic on Plasma 6

**Status: METHODOLOGY ONLY — no metric in this document is a measurement.**
Every value stated here as a budget is a **target**, not an observed result.
This protocol is authored at pinned source SHA
`6cd4f264cd82fce4232f619fb40d2d73a3d504da` and must be executed only by the
owner-authorized campaign, under the host lock, with no repo/GitHub writes from
the authoring step.

Labels follow the repo convention: `NATIVE RUNTIME (SCOPED_ON_GUEST_RUNTIME)`,
`NOT_RUN`, `EVIDENCE_GAP`, `PROXY`, `SYNTHETIC`, `NOT_MEASURED`. Every reported
figure carries one of these labels; a number without a label is not reportable.

## 0. Governing rules (inherited from the cited evidence docs)

1. No synthesis, no extrapolation, no fabricated RSS. A figure exists only if
   it is recomputable from a retained raw CSV/TSV plus a hashed tool.
2. Process identity is taken from an exact PID and exact `argv0` role
   (`startplasma-x11`, `kwin_x11`, `plasmashell`, `canopy-classic*`), never from
   substring guessing. Record `starttime_ticks` so PID reuse is detectable.
3. One exact SHA per campaign. Record the source pin and the SHA-256 of the
   *executed* binary via `/proc/<pid>/exe`; if that probe is absent the binary
   identity is `EVIDENCE_GAP`, never an inferred value.
4. Serialize heavy VM work with the host lock (`cdx_lock.sh` / `onlyone.sh`).
   No sibling build or harness window may overlap a sampling window.
5. Samplers are read-only: `/proc`, `ps`, `journalctl`, `coredumpctl`,
   `VBoxManage showvminfo`. No VM start/stop/snapshot/revert, no package,
   service, compositor or persistent setting change inside a measurement.
6. A target is never a measurement and no tool converts a target into a PASS.
   A numeric PASS still leaves `release_approved=false`,
   `linux_mint_guest_proven=false`, `visual_approval=false`.

## 1. Metric → exact command map

| Metric | Command that samples it | Source counter | Rate / duration | Artifact |
| --- | --- | --- | --- | --- |
| Machine / environment | `ssh … canopy@127.0.0.1 'bash -s' < tools/perf/native_env_probe.sh > env_probe.txt` (add a `/proc/<pid>/exe` hash line) | `uname -a`, `/etc/os-release`, `lscpu`, `dpkg-query`, `xrandr`, `systemctl` counts | once per window boundary | `env_probe.txt` |
| VM overhead (host layer) | `VBoxManage showvminfo cdx-plasma6 --machinereadable` + host process RSS (`Get-Process VBox*` / `ps -eo rss,comm`) | host VM config + host hypervisor RSS | at baseline start and end | `host_overhead.txt` |
| Idle RAM, RSS, PSS | `ssh … canopy@127.0.0.1 'bash -s STOCK 300 5' < tools/perf/native_idle_sampler.sh > stock_idle.tsv`; repeat with label `CANOPY`; then `python3 tools/perf/native_idle_report.py RAW.tsv OUT.json` | `/proc/<pid>/smaps_rollup` `Pss`/`Rss`; `/proc/<pid>/stat` field 24 | 5 s requested / 300 s | `stock_idle.{tsv,json}`, `canopy_idle.{tsv,json}` |
| RSS cross-check | `tools/measure-memory.sh <pid> 300 5 out.csv` | `VmRSS` only (`/proc/<pid>/status`) | 1 s default / 60 s default | `memory-sample.csv` (historically syntax-checked only) |
| Incremental over Plasma baseline | same sampler/report: labels `STOCK` vs `CANOPY`; emit `aggregate_stock_shell` and `aggregate_canopy` separately | same counters | as above | both report JSONs |
| Idle / active CPU | `native_idle_report.py` `cpu_percent_one_core` / `_two_cores`, `system_idle`; `python3 tools/perf/native_wakeup_probe.py` for cadence | `/proc/<pid>/stat` utime+stime at `CLK_TCK`; `/proc/stat` idle ticks | idle run as above; wakeup probe 20 Hz / 60 s | report JSON, `*_wakeup.json` |
| Startup time | `python tools/qa/classic_startup_measure.py …` → `wall_ms`, `stage_ms`, `pre_main_ms` | binary built with `CANOPY_STARTUP_TIMING` | per cold/warm run | host-harness JSON (`NOT_RUN` on guest acceptance path) |
| App launch latency | dock round `CANOPY_DOCK_ACTIVATED … launch_window=` plus the round's own `window=<id>` / `product_claim=late`; 60 s derived observation bound (§35g) | event markers, not a latency distribution | per tile | dock-round log (`PARTIAL`: attribution bound only) |
| Peak memory | `native_idle_report.py` per-process PSS/RSS `max`; `native_soak_report.py` soak maxima | `smaps_rollup` maxima | as above / soak | report JSONs |
| Wakeups | `tools/perf/native_wakeup_probe.py` (label `PROXY_NOT_FRAME_TIMESTAMPS`); sampler `se.nr_wakeups` column when exported | `se.nr_wakeups` or ctx-switch deltas | 20 Hz / 60 s; idle run | wakeup JSON |
| Reclamation after close | no repo tool defines an allocation→release trigger; post-close time series only | `/proc` memory time series | ≥300 s at 5 s after close | time series only — **NOT_COVERED** as a gate |
| Soak / stability | `DURATION=3600 INTERVAL=60 LABEL=NATIVE_SOAK_60M bash tools/stability/run_native_soak.sh`, then `python3 tools/stability/native_soak_report.py RAW.tsv REPORT.json` | RSS/PSS/CPU, ctx switches, process + service-count drift, journal/coredumps | 60 s / 3600 s requested | `soak.{tsv,err,meta,json}` |

Guest capture skeleton for new campaigns: `scripts/perf_capture.sh` writes a
timestamped CSV and JSON summary using the same counters. It is fail-closed:
an unreadable counter is recorded as `NOT_MEASURED`, never as `0` or a guess.
It does **not** replace the repo tools above; it is the authoring-side skeleton
for a fresh run.

## 2. Sample rate and duration

| Run | Requested interval | Requested duration | Realised behaviour to record |
| --- | --- | --- | --- |
| Idle `STOCK` | 5 s | 300 s | the `/proc` walk costs ~5 s, so the realised interval is ~10 s; expect ~30 sample instants / ~120 rows. |
| Idle `CANOPY` | 5 s | 300 s | same; expect ~44 instants / ~176 rows in the historical run. |
| Wakeup cadence proxy | 20 ms (`0.02 s`) | 60 s | 20 Hz sampling of cumulative context switches; buckets are 20 ms. |
| Soak | 60 s | 3600 s | historical observed span 3659 s, 51 instants / 204 rows. |
| Reclamation after close | 5 s | ≥300 s | begin at the close event, not at process creation. |
| 24 h soak | — | 86400 s | **NOT_RUN** target; the bounded 60 min run is not a substitute. |

The sampler loop uses a monotonic clock: sample at `t=0`, then sleep
`min(interval, remaining)`. Always record both the **requested** interval and
the **realised** interval (from distinct sample instants) in the `.meta`
sidecar. Never report the requested value as if it were the observed cadence.

## 3. Baseline acquisition before CDX install

The baseline must be a genuinely unmodified Plasma session on the *same*
guest that will later run CDX.

1. Confirm pinned SHA, clean tree, host lock held, and no sibling build or
   harness process in the guest (`pgrep -af 'canopy|harness'`).
2. Confirm no CDX is installed or running: `pgrep -af canopy-classic` empty.
   Capture the host VM config and host hypervisor RSS (L0 below).
3. Capture `env_probe.txt` (machine, kernel, Plasma/Qt versions, screen,
   running units) and record the absence of a CDX binary as an observation.
4. Run the idle sampler with label `STOCK`, 300 s / 5 s, and report it. This
   JSON is the unmodified Plasma baseline.
5. **Install CDX (owner action, outside this protocol).** Record the installed
   binary SHA-256 and the SHA-256 of `/proc/<pid>/exe` for the launched PID.
6. Re-capture `env_probe.txt`; run the idle sampler with label `CANOPY`,
   300 s / 5 s, with an **identical open-window inventory** to the baseline.
   Record that inventory or mark it `EVIDENCE_GAP`.
7. Compare. Report the Canopy process set and the **shell delta between the
   two runs separately**. If system idle fraction is low, a sibling build is
   present, or windows differ, mark the A/B `CONTENDED` and do not attribute
   shell CPU changes to CDX; queue a clean serialized rerun.
8. Stability: run the bounded 60 min soak on a quiesced exclusive guest. 24 h
   remains `NOT_RUN`.
9. Reclamation: sample ≥300 s after the CDX process closes; compare to the
   pre-close steady-state PSS/RSS. Without an allocation trigger this is an
   observation, not a reclamation assertion.

## 4. Attributing VM overhead vs Plasma vs CDX

Keep three additive layers separate; **never fold L0 into L1+L2**.

- **L0 — Windows host / hypervisor overhead.** `VBoxManage showvminfo` config
  and host `VBox*` process RSS, measured host-side only. Guest `/proc` cannot
  see it. Report as its own line with its own method.
- **L1 — Plasma baseline (`STOCK`).** The shell-owned process set
  `startplasma-x11 + kwin_x11 + plasmashell`: sum of mean PSS and sum of
  per-process peak PSS, plus aggregate CPU (`cpu_percent_one_core` and
  `_two_cores`).
- **L2 — CDX-specific (`CANOPY` run, canopy process set).** Exact-role canopy
  PIDs only; this is the incremental consumption over the baseline.

Delta accounting requires reporting all three of:
(a) CANOPY-run canopy PSS/CPU; (b) CANOPY-run shell minus STOCK-run shell —
labelled **drift, not attributed to CDX**; (c) host-layer L0 as a separate
figure. Conditions for a valid attribution: exclusive quiesced guest,
identical window inventory, no concurrent build, high system idle fraction,
stable PID identity via `starttime_ticks`, and a recorded executed-binary hash.
If any condition fails, the label is `SCOPED_ON_GUEST_RUNTIME / CONTENDED`,
not a clean A/B.

## 5. What counts as a valid sample

1. A **row** is valid for a counter only if the PID is live, matched by exact
   role, and the kernel file is readable: `/proc/<pid>/stat` parseable with
   numeric `utime`, `stime`, `starttime`, `rss`; PSS valid only if
   `smaps_rollup` has a `Pss:` line. Otherwise that counter is `NOT_MEASURED`
   (CSV/TSV token) / `null` (JSON) with a reason. `NA`/empty is **never**
   coerced to `0`.
2. One unreadable counter invalidates only that counter, not the whole row.
   A row with no valid memory counter is excluded from memory statistics but
   still counted in the raw line count. Malformed continuation lines are
   skipped by the parser while their raw bytes are retained.
3. A **sample instant** is one distinct `t_rel_s` per pass; **rows** =
   instants × live target processes. Report both counts. A reported mean over
   44 instants is not the same evidence as one over 30.
4. CPU% is valid only from two numeric tick reads at different instants. It
   divides by the **observed span** (`last.t − first.t`), not the nominal
   duration; record `coverage_pct`. `0.0000 %` means no ticks observed in those
   instants, **not** proof of zero CPU elsewhere.
5. Sampling duration is the observed wall/monotonic span, not requested time.
   Any gap **>120 s** between consecutive instants is classified from read-only
   guest journal and VirtualBox log evidence (`GUEST_STALL_PROVEN`,
   `UNCLASSIFIED_NO_READONLY_EVIDENCE`, or `NOT_RUN_NO_READONLY_EVIDENCE`).
   **No rows are synthesised to fill a gap.**
6. Wakeups are valid only if `se.nr_wakeups` is actually exported; otherwise
   the wakeup figure is `NOT_RUN`. Context-switch deltas are a labelled
   **proxy**, and `native_wakeup_probe.py` output is
   `PROXY_NOT_FRAME_TIMESTAMPS` — never "frames per second".
7. Startup time, launch latency and reclamation require their own external
   inputs (timing-instrumented binary, dock-round markers, a close event).
   If absent, record `NOT_MEASURED`; do not derive them from `/proc` polling.
8. "At least five continuous idle minutes" requires continuous valid coverage
   with no >120 s gap; a gapped 300 s wall span does not satisfy it.

## 6. Targets — targets only, never measurements

| Metric | Target | Source | Gate status |
| --- | --- | --- | --- |
| CDX incremental idle PSS | < 100 MiB | `qa-checklist.md`, `NATIVE_PERF_BASELINE.md` | target only; no PASS gate |
| Shell-owned PSS | ≤ 200 MiB | `docs/QT_PERFORMANCE_EVIDENCE_GATE.md` | target only |
| CDX idle CPU | ≤ 0.1 % of one core | `qa-checklist.md`, `NATIVE_PERF_BASELINE.md` | target only |
| Shell-owned average CPU | ≤ 1 % of one core for ≥5 continuous idle minutes | `docs/QT_PERFORMANCE_EVIDENCE_GATE.md` | target only |
| 24 h soak stability | 24 h | `NATIVE_STABILITY_SMOKE.md` | `NOT_RUN`; only 3659 s observed historically |
| Peak memory / startup / launch latency / wakeups | no numeric acceptance target in the cited docs | `qa-checklist.md` | report measured value or `NOT_MEASURED`; no PASS |
| Reclamation | no target or gate defined | `qa-checklist.md` | **NOT_COVERED** |

A comparison against any row above must be written as "measured X vs target Y
— target comparison, not a measurement". No tool turns a target into a PASS,
and a numeric PASS never grants release, Linux-guest acceptance or visual
approval. No merge, no self-approval.

## 7. Artifacts, provenance, reporting format

Retain: raw CSV/TSV, `.meta` (exact commands, launch/end UTC, return code),
`.err`, report JSON, `env_probe.txt`, `host_overhead.txt`, and a
`SHA256SUMS.txt` covering raw artifacts plus a tool manifest. Recompute with
`sha256sum -c`. Report resource evidence in the form:
`PSS peak <KiB>, CPU <%, duration <s>, sample count <n>, method <proc smaps_rollup/stat>, target "<…>"` — or `NOT MEASURED`.

Source documents: `docs/NATIVE_PERF_BASELINE.md`,
`docs/NATIVE_STABILITY_SMOKE.md`, `docs/CLASSIC_BUILD_EVIDENCE.md`,
`docs/BETA_READINESS_20261214.md`, `tools/measure-memory.sh`,
`tools/perf/**`, `tools/stability/**`, plus `queue/qa-checklist.md` §3 and
`queue/github-coordination.md` Rank 9.
