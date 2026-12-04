# Canopy runtime evidence tooling — reproduction guide

Prepared 2026-11-29 by agent123 under the 532c65af owner directive. **This is
reproducible host-side tooling, not runtime evidence and not a synthetic
validator deliverable.** No VM command was executed while preparing it.

## Deliverables

- `run_runtime_evidence.sh` — one self-contained driver with subcommands
  `help`, `plan`, `seal`, `preflight`, `probe`, `build`, `launch`, `inject`,
  `stress`, `sample`.
- `README.md` — this file, including the `NOT_RUN` register.
- `SHA256SUMS.txt` — hashes of the two deliverables (generated locally).

## Provenance — commands copied from real executed evidence

| Capability | Source of the exact commands |
| --- | --- |
| VM identity / VBoxManage state | `vm_visual/exact_commands.md` (`showvminfo 3aecd840-… --machinereadable`, `controlvm … screenshotpng`); SHA-256 `0db8d65de88759ccc2275546e91ff882aae729f4ce7fb3cca2f40ee33fe9af63` |
| SSH key-options, port, X11 env prefix, compile/launch/capture | `vm_visual/exact_commands.md` and `agent48_vm_build_stress.md` SHA-256 `9147c9b042b7ee86b6f66e2089a6f61883761394037fd0ca164eec51665e5448`; verbatim command log `agent48_evidence/logs/commands.jsonl` |
| xdotool/scrot window sizing and captures | `vm_visual/evidence/capture_sizes.sh` SHA-256 `bf698ea5de9b1f420c5173e2c02482107e7ba9f57ef1c183cd0578dbceeddf5c` |
| Guest sampler (PSS from `smaps_rollup`, CPU from `utime`/`stime`) and capture helper | `agent48_evidence/guest/a48_sample.sh` SHA-256 `9095b667e17e8348527403d1630ab0a3bbd0e3ac052a11d29b5b7d81e751e926`; `a48_capture.sh` SHA-256 `f2498e4aeae1a34463c8a3bdfce504df7f617bda3544f6ef4bb5d11804ff485a` |
| Read-only SSH probe | `agent127_vm_probe_collect.py` SHA-256 `03e50b42aed7f673cc0dab0f0ab86e452ea963da7f30fbb281d9f6e60d85be49` |
| Exact tip | `runtime_native_20261129/evidence/source_pin.txt` SHA-256 `04af5668489a6797de29c3de668277d2c5e178467e27605f4c2e93b873ec0382` → `TIP_SHA=3980d279bc8225fb310b28c18b8a50dbb6acfbe0` |
| Lease identity / gating | `vm_runtime_20261129/vm_lease_20261129_runtime_build.json` SHA-256 `340f4ed6dc4a9a3a024097f61c893cc5325198bce7813bfc68b8b90ee1a8771b`; `…runtime_stress.json` SHA-256 `a36a702afb7a1a590d213f8278505821cd1138825c1070d37d5e45635a02ec28` |
| Host-event adapter flags and bounded scenarios | `agent100_exact_tip/docs/NATIVE_HOST_EVENTS.md`, `NATIVE_HOST_WIRING.md`, `NATIVE_BUILD_BASELINE.md`; `agent104_wt/scratch/native_host_wiring/RECONCILIATION_NOTE.md` |

Every endpoint in the script comes from those files: VM UUID
`3aecd840-4dd6-4481-913f-64a289da406d`, SSH `canopy@127.0.0.1:2223`,
`VGA-1`, `DISPLAY=:0`, `Ctrl+Alt+Q`, and the compiled flags
`--native-display-host`, `--native-display-json`, `--approved-art-dir`,
`--landscape-wallpaper`, `--window-activation-snapshot`, `--launcher-catalog`.
No endpoint, flag, coordinate or hash was invented; variable defaults mirror
observed values and can all be overridden.

## Safety gates

- `preflight` and `probe` are read-only but still require the two key **paths**.
- `build`, `launch`, `inject`, `stress`, `sample` require **both**
  `LEASE_ID=<the owner's lease id>` and `ALLOW_VM_MUTATION=1`. Without them
  they exit 2 before any VBoxManage/SSH/scp call (verified locally).
- Private keys are never read into the script output; only their paths are
  passed to `ssh -i` / `scp -i`. No password, token or credential is embedded.
- Every remote or host command is wrapped in `timeout $CMD_TIMEOUT` and logged
  to `$RUN_ROOT/logs/<label>.{cmd,out,err,rc}` with a verbatim command line.
- The `stress` EXIT/INT/TERM trap restores `xrandr --fb $DISPLAY_FB` and
  `xrandr --dpi $DISPLAY_DPI`. Process recovery kills only the PID recorded in
  the guest's `state/app.pid` — no unscoped `pkill`.
- The script never starts/stops the VM, takes snapshots, changes branch
  protection, publishes PRs, or touches other workers' artifacts.

## Exact reproduction commands (host, git-bash)

Set the paths first (change `RUN_ROOT` for every independent run so raw
captures are never mixed):

```bash
TOOL=C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_tooling_20261129/run_runtime_evidence.sh
export RUN_ROOT=C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_tooling_20261129/run_$(date -u +%Y%m%dT%H%M%SZ)
export SSH_KEY=C:/Users/X1/AppData/Local/hermes/cache/scratch/g1_ubuntu_evidence/ssh/g1_ed25519
export KNOWN_HOSTS=C:/Users/X1/AppData/Local/hermes/cache/scratch/g1_ubuntu_evidence/ssh/known_hosts
export SRC_DIR=C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_native_20261129/src_tip
export SRC_TAR=C:/Users/X1/AppData/Local/hermes/cache/scratch/canopy_reconcile_20261128/runtime_native_20261129/canopy_src_3980d27.tar.gz
```

Local-only verification (executed during preparation, no VM contact):

```bash
bash -n "$TOOL"                 # SYNTAX_OK
bash "$TOOL" help               # usage, subcommand list
bash "$TOOL" plan               # planned commands printed, no execution
bash "$TOOL" seal               # SEAL_OK n=… verify_bad=0
(cd "$RUN_ROOT" && sha256sum -c SHA256SUMS.txt)
```

Read-only state and SSH probe (only under the owner's VM lease):

```bash
bash "$TOOL" preflight
bash "$TOOL" probe
```

Owner-gated runtime run (agents 121/122, each with its own lease):

```bash
export LEASE_ID=vm_lease_20261129_runtime_build
export ALLOW_VM_MUTATION=1
bash "$TOOL" build
bash "$TOOL" launch
# real host events: parameterized; the click coordinates below are the
# measured agent48 dock tile coordinates, not assumed geometry.
export INJECT_CLICK_X=858 INJECT_CLICK_Y=834 TOGGLES=60 BURST=40
bash "$TOOL" inject

# second lease for stress/CPU/mem:
export LEASE_ID=vm_lease_20261129_runtime_stress
export IDLE_SECONDS=25 SAMPLE_INTERVAL=2
bash "$TOOL" stress
PID=$(cat "$RUN_ROOT/logs/stress_01_pid.out" | sed -n 's/.*APP_PID=//p' | head -1)
bash "$TOOL" sample stress_summary "$PID"
bash "$TOOL" seal
```

Optional hostile-input injection uses real compiled flags from agent48 S2;
both fixture paths are guest-side parameters, not host secrets:

```bash
export HOST_EVENT_JSON=/home/canopy/canopy_vm_stress_20261128/stress/bad/bad_activation.json
export CATALOG_JSONL=/home/canopy/canopy_vm_stress_20261128/stress/bad/bad_catalog.jsonl
bash "$TOOL" inject
```

`sample` writes TSV from the original `/proc`-based helper plus
`$RUN_ROOT/samples/<label>.cpu_mem.json` with
`cpu_percent_interval = delta(utime+stime)/(100*elapsed_s)*100` and before/after
PSS in KiB. It is a measurement recipe, not a result: no CPU or memory number
is asserted here.

## Verification actually run while preparing this tooling

| Check | Command | Result |
| --- | --- | --- |
| Shell syntax | `bash -n run_runtime_evidence.sh` | `SYNTAX_OK`, rc=0 |
| Help surface | `bash … help` | subcommands and gates printed, rc=0 |
| No-side-effect plan | `bash … plan` | exact planned commands printed, rc=0 |
| Seal path | `RUN_ROOT=<scratch>/_seal_selftest bash … seal` then `sha256sum -c SHA256SUMS.txt` | `SEAL_OK n=1 … verify_bad=0`; `sub/a.txt: OK` |
| Mutation gate | `RUN_ROOT=… bash … launch` / `… build` without `LEASE_ID` | `ERROR: LEASE_ID is required for VM mutation`, rc=2, no VM call |

## NOT_RUN register (owner / other-worker gated)

Every item below is explicitly **NOT_RUN by agent123**. The script only makes
them reproducible for the assigned lease owner.

| Item | Status | Gate |
| --- | --- | --- |
| VBoxManage/SSH live probe (`preflight`, `probe`) | NOT_RUN | agent123 may not execute VM tasks |
| Native build at tip `3980d27…` in guest (`build`) | NOT_RUN | agent121 lease; agent123 prepared tooling only |
| Interactive desktop launch, xdotool/scrot captures (`launch`) | NOT_RUN | agent121 lease / exclusive VM ownership |
| Host-event injection, real X11 input (`inject`) | NOT_RUN | agent122 lease |
| Stress, fault injection, recovery (`stress`) | NOT_RUN | agent122 lease |
| Real CPU/PSS measurement (`sample`) | NOT_RUN | agent122 lease; no numbers claimed here |
| Owner-gated final visual acceptance | NOT_RUN | owner only |
| GitHub publication of evidence (PR/body/commit/push) | NOT_RUN | owner/release gate; no repo or PR was touched |
| Branch protection, merges, PR approvals | NOT_RUN | owner/release gate |
| Screen-reader announcement behavior | NOT_RUN | owner/hardware gate |
| 24-hour endurance / automatic CI-on-guest | NOT_RUN | separate gate |
| Interactive sudo / credential entry / VM start-stop or snapshot | NOT_RUN | no credentials used or stored here |

**Labels:** the verification table above is `SYNTHETIC_LOCAL_TOOLING` (shell
parsing and local hashing only). All runtime rows are `NOT_RUN`; nothing in
this directory is a real Plasma, CPU, memory or screenshot result.
