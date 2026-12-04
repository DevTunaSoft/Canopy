# Agent 123 — host-side runtime tooling (2026-11-29)

Directive: `532c65af560eaf83c2d61a1ca2387de36821c3c90c8d88c7fde57b3db8d35373`
("actual runtime results only"). Scope: prepare reproducible host-side scripts
for agents 121/122 and GitHub publication. **No VM task was executed and no
repository, PR, protection, VM state, global config or other project was
touched.** Only the scratch deliverables below were written.

## Deliverables — exact paths and SHA-256

| Artifact | Absolute path | SHA-256 | Bytes |
| --- | --- | --- | --- |
| Single runtime driver | `C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_tooling_20261129/run_runtime_evidence.sh` | `4637104c2f9169eb9049d669c2e93ac386c7efd1b8ee428735588d603c5aec20` | 24090 |
| Reproduction guide + NOT_RUN register | `C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_tooling_20261129/README.md` | `16bb124a1d267fe21f3cdcdd1502f74f735e07a905b6255a67d94da78971dda1` | 8816 |
| Local manifest | `C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_tooling_20261129/SHA256SUMS.txt` | verify with `cd <dir> && sha256sum -c SHA256SUMS.txt` → both `OK` | 166 |

The driver is executable (`-rwxr-xr-x`) and LF-terminated. It implements the
requested surface as subcommands of one script:

- (a) `preflight` — `VBoxManage --version`, `list vms`, `list runningvms`,
  `showvminfo <UUID> --machinereadable`, `guestproperty enumerate`, `list hostinfo`.
- (b) `probe` — bounded 3× TCP connect to `127.0.0.1:2223` plus read-only SSH
  identity/OS/session/X11/service/loadavg probe.
- (c) `build` — exact-tip check (`TIP=3980d279bc8225fb310b28c18b8a50dbb6acfbe0`),
  LF-preserving source tar transfer, in-guest `cmake -S … -B build -G Ninja`,
  `SOURCE_DATE_EPOCH=0 cmake --build build --parallel 2`, binary SHA-256.
- (d) `launch` — scp of the two executed guest helpers, app launch with
  `--native-display-host`, `xdotool search --pid` window id, `scrot` captures
  at native/1200x750/760x500, and host `VBoxManage screenshotpng`.
- (e) `inject` — bounded real X11 events (`windowactivate --sync`, `ctrl+alt+q`
  × `TOGGLES`, measured dock click × `BURST`) and optional hostile JSON fixtures
  through the executed `--window-activation-snapshot` / `--launcher-catalog` flags.
- (f) `stress` — agent48 scenarios S1b/S4d/S5/S6/S7 with `timeout` wrappers,
  EXIT/INT/TERM trap restoring `xrandr --fb`/`--dpi`, and kill/restart restricted
  to the PID in `state/app.pid` (never unscoped `pkill`).
- (g) `sample` — two `/proc` samples of PSS (`smaps_rollup`) and utime/stime
  ticks with `cpu_percent_interval = Δ(utime+stime)/(100·elapsed_s)·100`.
- (h) `seal` — Python SHA-256 walker writing/verifying `SHA256SUMS.txt` under
  `RUN_ROOT`; also used on the deliverables themselves.

Every command is copied from executed evidence: `vm_visual/exact_commands.md`
(SHA `0db8d65d…`), `agent48_vm_build_stress.md` (SHA `9147c9b0…`) and its
`logs/commands.jsonl`, `agent127_vm_probe_collect.py` (SHA `03e50b42…`),
`capture_sizes.sh` (SHA `bf698ea5…`), `a48_sample.sh`/`a48_capture.sh`
(SHA `9095b667…` / `f2498e4a…`), `agent100_exact_tip/docs/NATIVE_*.md`,
`agent104_wt/scratch/native_host_wiring/**`, and the two 2026-11-29 lease files.
The provenance table with full 64-hex digests is in the README.

## Safety and credentials

`SSH_KEY` and `KNOWN_HOSTS` are **paths only** and must be exported by the
operator; no key value, password or token is embedded or printed. VM mutation
requires both `LEASE_ID` and `ALLOW_VM_MUTATION=1`; missing `LEASE_ID` exits 2
before any VBoxManage/SSH/scp call. All calls are bounded by `CMD_TIMEOUT` and
recorded as `<label>.cmd/.out/.err/.rc` sidecars. The script does not start,
stop, save or snapshot the VM, and does not edit GitHub or the repo.

## Reproduction (exact commands)

```bash
TOOL=C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_tooling_20261129/run_runtime_evidence.sh
bash -n "$TOOL"                 # observed: SYNTAX_OK
bash "$TOOL" help               # observed: subcommand list, rc=0
bash "$TOOL" plan               # observed: planned commands only, rc=0
export RUN_ROOT=C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_tooling_20261129/run_$(date -u +%Y%m%dT%H%M%SZ)
bash "$TOOL" seal               # observed on local selftest: SEAL_OK n=1 verify_bad=0
(cd "$RUN_ROOT" && sha256sum -c SHA256SUMS.txt)
```

Host paths to export before any VM subcommand (see README for the full block):
`SSH_KEY`, `KNOWN_HOSTS`, `SRC_DIR` (`runtime_native_20261129/src_tip`),
`SRC_TAR` (`canopy_src_3980d27.tar.gz`), `LEASE_ID`, `ALLOW_VM_MUTATION=1`.
Agents 121/122 should each use their own lease from
`vm_runtime_20261129/vm_lease_20261129_runtime_{build,stress}.json`.

## Verification actually performed by agent123

| Check | Real result |
| --- | --- |
| `bash -n run_runtime_evidence.sh` | `SYNTAX_OK`, rc=0 |
| `bash … help` / `bash … plan` | printed usage and exact planned commands, rc=0, no VM contact |
| `seal` on a local scratch self-test file | `SEAL_OK n=1 … verify_bad=0`; `sha256sum -c` → `sub/a.txt: OK` |
| `launch` / `build` without `LEASE_ID` | `ERROR: LEASE_ID is required for VM mutation`, rc=2, no VM call |
| `sha256sum -c SHA256SUMS.txt` in tooling dir | `run_runtime_evidence.sh: OK`, `README.md: OK`, rc=0 |

Classification: these are `SYNTHETIC_LOCAL_TOOLING` checks of the script only.
They are **not** runtime evidence. All VM/CPU/memory/screenshot rows are
`NOT_RUN` for agent123; see the README NOT_RUN register (owner-gated items:
live probes, build, launch, host events, stress, sampling, visual acceptance,
GitHub publication, protection/merges, screen reader, 24-hour endurance,
interactive credentials, VM start/stop/snapshot).

## Issues encountered

- The initial context paths `vm_visual/exact_commands.md`, `agent104_wt/**` and
  `agent100_exact_tip/**` were relative to the reconcile scratch root, not the
  repository root; they were located at
  `C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/…`.
- An empty `runtime_tooling_20261129/_seal_selftest/` directory could not be
  removed (Windows handle/"Device or resource busy") after the local seal test.
  It contains no files, is not part of the manifest, and does not affect the
  deliverables.
