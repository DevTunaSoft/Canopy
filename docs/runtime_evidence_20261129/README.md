# Canopy reproducible runtime evidence — 2026-11-29

Directive SHA-256 `532c65af560eaf83c2d61a1ca2387de36821c3c90c8d88c7fde57b3db8d35373`
("Publish reproducible evidence to GitHub"). This directory is **evidence only**:
no source, QML/C++, approved art, workflow, protected path or global config is
changed by this PR.

- Publisher branch: `docs/runtime-evidence-20261129-agent125`, branched from the
  exact requested live tip `1505f0e73c3f341972e355d8ea95b056d5a28751`.
- PR base / integration tip: `integration/canopy-plasma6-20261127` at
  `3980d279bc8225fb310b28c18b8a50dbb6acfbe0`. This is the tip the runtime
  workers actually built and launched (see `agent121_source_pin.txt`); the
  requested pin `1505f0e...` is its ancestor and the host-event contract source
  used by agent 122 was copied byte-exactly from that pin.
- VM: `Canopy-Test-Plasma6`, UUID `3aecd840-4dd6-4481-913f-64a289da406d`,
  Ubuntu 26.04, X11 `DISPLAY=:0`. Both exclusive leases are RELEASED:
  `vm_lease_20261129_runtime_build` at 03:32:22Z and
  `vm_lease_20261129_runtime_stress` at 04:04:24Z. The VM was left running.
- Content is copied **only** from the assigned agents' artifacts: agent 121
  (`runtime_native_20261129/**`, `agent121_native_build_startup.md`), agent 122
  (`agent122_runtime_artifacts/**`, `agent122_scripts/**`,
  `agent122_stress_events_perf.md`, its original manifest) and agent 123
  (`runtime_tooling_20261129/**`, `agent123_runtime_tooling.md`).

## Exact reproduction / verification commands (host, git-bash)

```bash
git clone https://github.com/DevTunaSoft/Canopy.git
git -C Canopy worktree add -b docs/runtime-evidence-20261129-agent125 \
  ../canopy_agent125_verify 1505f0e73c3f341972e355d8ea95b056d5a28751
cd ../canopy_agent125_verify/docs/runtime_evidence_20261129

# New publisher manifest: every published file except SHA256SUMS.txt itself.
sha256sum -c SHA256SUMS.txt

# Original manifests, re-verified unchanged from their copied roots.
sha256sum -c SHA256SUMS_agent122_20261129.txt
(cd agent123_runtime_tooling && sha256sum -c SHA256SUMS.txt)
grep -vE 'canopy_src_3980d27\.tar\.gz|build/canopy-classic-spike' \
  agent121_guest_evidence/SHA256SUMS | (cd agent121_guest_evidence && sha256sum -c -)
```

The last command intentionally filters two large original artifacts that are
**not published** here (the 104 MB source tarball and the 2.5 MB compiled
Canopy binary); their original digests remain visible in
`agent121_guest_evidence/SHA256SUMS`. All 15 other original guest artifacts
are present. The original manifests verify without filtering (agent 122: 79 entries including its report;
agent 123: 2 entries).

## Runtime reproduction (owner/lease-gated, not executed by the publisher)

The driver in `agent123_runtime_tooling/run_runtime_evidence.sh` contains the
exact command set copied from executed evidence. Local, no VM contact:

```bash
TOOL="$PWD/agent123_runtime_tooling/run_runtime_evidence.sh"
bash -n "$TOOL"          # observed SYNTAX_OK, rc=0
bash "$TOOL" help        # observed rc=0
bash "$TOOL" plan        # observed rc=0, prints planned commands only
```

Owner-gated guest reproduction requires the owner's own exclusive lease,
`export RUN_ROOT=<new scratch dir> SSH_KEY=<key path> KNOWN_HOSTS=<hosts path>
SRC_DIR=<source at 3980d27> SRC_TAR=<source archive> LEASE_ID=<lease id>
ALLOW_VM_MUTATION=1`; then `bash "$TOOL" preflight|probe|build|launch|inject|stress|sample|seal`.
Without `LEASE_ID`, mutation subcommands exit 2 before any VM call. The exact
guest commands and environment are in the executed scripts
`agent122_scripts/setup_compile.sh`, `run_events.sh`,
`run_x11_and_bridge.sh`, `stress_part1.sh`, `stress_part2.sh`,
`sample_proc.py`, `final_state.sh`, and `agent121_make_evidence.sh`.

## PASS / FAIL / observed defect

| Area | Result | Evidence |
| --- | --- | --- |
| Native compile at live tip `3980d27` in Linux guest | **PASS** rc=0, 53/53 Ninja steps, Qt6 6.10.2 + gio-unix-2.0 enabled | `agent121_guest_evidence/evidence/cmake-{configure,build}.log`, `provenance.txt` |
| Interactive desktop launch, process/window proof | **PASS** PID 151263, window `0x0340000e`, `CANOPY_CLASSIC_WINDOW_READY` | `agent121_guest_evidence/evidence/runtime.log`, `startup_probe.log` |
| Real screenshots 1920x1080 / 1200x750 / 760x500 | **PASS** dimensions and hashes recorded; no `xrandr --fb` | `agent121_guest_evidence/evidence/screenshot_*.png`, `screenshot_capture.log` |
| Guest SHA256SUMS seal | **PASS** 17/17 in guest and host at source; 15/17 subset published and verified here | `agent121_guest_evidence/SHA256SUMS` |
| Real D-Bus + X11 events through pinned-tip contract | **PASS** 24/24 D-Bus delivered, 20 real X11 events, 24 callbacks, 0 rejections | `agent122_runtime_artifacts/logs/{dbus_events_152419.log,contract_events.jsonl,x11_and_bridge.log}` |
| Stress / fault recovery S1–S4, S8, S9 | **PASS_RECOVERED** 1920x1080 and processes restored; final desktop unlocked | `agent122_runtime_artifacts/logs/stress_part{1,2}.log`, `shots/*` |
| Lock/unlock S5 | **PARTIAL_AT_IMMEDIATE_SAMPLE → PASS_AFTER_RECOVERY** | `shots/s5_after.png`, `shots/s6_after.png` |
| Invalid-CLI injection S6 | **OBSERVED_DEFECT** – 8/8 unknown-option launches timed out (rc=124), app did not reject; no fix made under this scope | `logs/s6_fail_*.out`, report §2 |
| CPU/memory measurement | **PASS** real `/proc` and `smaps_rollup` samples; no leak claim | `logs/sample_{idle,resize,part2}.tsv` |
| Publishing harness (agent 123) | **PASS** `SYNTAX_OK`, help/plan rc=0, seal selftest, mutation gate rc=2, manifests OK — classified `SYNTHETIC_LOCAL_TOOLING`, not runtime evidence | `agent123_runtime_tooling/README.md`, `agent123_runtime_tooling.md` |
| This publication | **PASS** new `SHA256SUMS.txt` verifies with zero failures; branch contains only `docs/runtime_evidence_20261129/**` | `SHA256SUMS.txt` |

## NOT_RUN — owner / other-worker gates

Final visual acceptance; protected PRs, named holds, merges, PR approvals or
self-approval, force-push and release decisions; CI gate conclusions; VM use
by the publisher (all VM work was done under the two closed leases); disk
pressure saturation S7 (insufficient free `/tmp`, deliberate safety skip);
physical monitor hotplug; AT-SPI/screen-reader announcement behavior;
24-hour endurance; interactive credential entry and VM start/stop/snapshot;
changes to other projects or global Hermes configuration. No product fix was
made for the observed invalid-CLI defect; it is reported, not remediated here.
