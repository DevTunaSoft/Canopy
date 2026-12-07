# Acceptance runbook: Canopy Classic in the Plasma guest

One acceptance run is five gates in order: host doctor, VM preflight, launch,
capture, bundle. Every gate has a pass condition that is a tool's exit status or
a named row in its output. A gate that does not pass ends the run; it does not
become a sentence in the report. This document is the procedure, not a claim
that a run passed. Owner visual acceptance remains a separate human step.

The procedure is manual. No workflow in `.github/workflows/` invokes
`doctor.py`, `vm_preflight.py`, `guest_launch.sh`,
`capture_classic_acceptance.sh` or `acceptance_bundle.py`; the doctor itself
reports that `tools/qa/acceptance_run.sh` has no CI caller. A release accepted
by CI alone has not been through this document.

Angle-bracket placeholders stand for ids and paths measured during the run.
Nothing else in a command is substituted.

## What this revision corrects

This revision was checked against the trunk at `0b1b0fc5`. The 2026-12-06 dry
run in PR #1215 executed the previous revision literally and found these
statements false:

| Previous revision said | At this head |
|---|---|
| three of the five gates are absent (PRs #903/#920/#910) | all five are in the tree; those PRs merged 2026-12-03/04 |
| the doctor prints thirteen checks and exits `1` only when work is impossible | it prints 21 and exits `1` on a clean checkout, for gate-coverage rows |
| the preflight's tolerable lock and the launch's cleared lock are one file | they were two; this revision names one path and the tooling now enforces it |
| `launch_window=not_found` | the binary emits `pending poll_ms=`, `unattributable`, `found window=`, `unsupported` |
| a live lock exits `2` through `die` | `guest_launch.sh` exits `4` |
| `capture_script_sha256` is a recorded digest | `--verify` now compares it; `deadbeef` no longer verifies `OK` |

Two claims in the previous revision are kept because they are still true: the
four rows the run stands on (step 9) and the honest maximum of seven of eight
tiles (35f).

## Paths on a Windows host

The host commands run in git-bash. Bash tools (`*.sh`) and shell redirections
accept either `/c/Users/...` or `C:/Users/...`. Native Python does not: `$HOME`
expands to `/c/Users/<user>`, and `C:\Python\python.exe` receives that as
`\c\Users\<user>`, so a key or output path written that way fails with
`FAIL key` / `VERDICT BLOCKED` or `cannot write record`. **Type every path a
Python tool receives as `C:/...`.** Steps 2, 5, 37 and every `<out>` path below
use that form.

## 0. The tools this runbook calls

| Gate | Tool | On the trunk at this head |
|---|---|---|
| 0 | `tools/doctor.py` | Yes — landed with PR #903 |
| 1 | `tools/qa/vm_preflight.py` | Yes — landed with PR #907 |
| 2 | `tools/qa/guest_launch.sh` | Yes — landed with PR #920 |
| 3 | `tools/qa/capture_classic_acceptance.sh` | Yes |
| 4 | `tools/qa/acceptance_bundle.py` | Yes — landed with PR #910 |

A run that cannot execute gate 0, 2 or 4 is not an acceptance run under this
procedure. That is a statement about the checkout, not a prediction: all five
files are here. If one is missing, the checkout is wrong — restore it or check
out the release commit again. Record the capture, say which gate was
unavailable and name the missing path; do not narrate an unavailable gate as
passed.

## 1. Step zero — the host doctor

1. `python tools/doctor.py`
2. `python tools/doctor.py --json > <out>/doctor.json`

`--json` is the tool's only flag; it prints the same checks as the table. The
doctor is read-only — no installs, no network, no VM start, no file writes.
At this head it prints **21 checks** and ends with a literal line such as:

```text
VERDICT: FAIL (7 failed, 5 warning(s)) - fix the FAIL rows first
```

It exits `1` when any check is FAIL, whether or not the failure makes work
impossible. The previous revision's claim that it "exits `1` only when a FAIL
row makes work impossible" is false, and so is the count "thirteen".

### The FAIL rows that are expected at this head

On a clean checkout of this head the FAIL set is exactly these seven rows:

| Row | What it reports |
|---|---|
| `gates` | `6 of 46 gates have no caller - see gate:* rows` |
| `gate:kinoite/validate_evidence.py` | no caller in `check_foundation.py`, `.github/workflows/`, `tools/**` or `tests/**` |
| `gate:lacos_app_isolation/run_contract_checks.py` | same |
| `gate:lacos_atomic_updates/fixture_gate.py` | same |
| `gate:lacos_backup_recovery/run_contract_checks.py` | same |
| `gate:lacos_software_center/check_center.py` | same |
| `gate:lacos_sources/check_sources.py` | same |

These are coverage findings about the repository, not about the host, and none
of the six uncovered gates is part of this procedure. They are accepted for an
acceptance run **only because the FAIL set is exactly this one**. The rule is
the set, not the number: if the doctor adds a row, or one of these disappears
and another appears, stop and read it. A FAIL outside this set — `vm-key`,
`vm`, `disk`, a new `gates` row — stops the run at step 3.

The coverage finding is a real tree defect and is reported separately; it is
not repaired here and it is not evidence about the machine the run is on. A
checkout that later wires those six gates into a caller will print a different
FAIL count (probably zero), and that is not a reason to distrust it.

### What each WARN means for a run

| CHECK | The WARN says | What it means for this run |
|---|---|---|
| `python` | `pip` belongs to another interpreter, or no `pip` here | Tolerable only if the run installs nothing. A tool that needs a package is not installed "just for the run". |
| `git` | repository root differs from the worktree | Tolerable, but every SHA you record must be read from the checkout you actually built. |
| `tree` | uncommitted or untracked paths | **Not tolerable** if the bundle will claim a commit: the tree you ran is not the commit you name. Commit or stash before the run. |
| `cmake`, `ninja`, `compiler` | found outside MSYS2 UCRT64 | Tolerable: the acceptance binary is built in the guest, not here. Not tolerable if you rebuild on the host. |
| `qt` | no usable Qt, or the version query failed | Tolerable for a guest capture; host Qt work is blocked. |
| `rust` | no pinned toolchain, or rustup will switch on `cd` | Tolerable: this run has no Rust work. |
| `disk` | under 10 GiB free | Tolerable for a capture (frames are megabytes), not for a build in the same tree. Under 2 GiB is a FAIL. |
| `lock` | build lock live, stale, or unknown | A live lock means a build owns the tree: wait, never clear it by hand. A stale one is clearable with the lock tool. This is the host **build** lock, not the app's single-instance lock of steps 10 and 24. |
| `gate:*` (WARN form) | a gate is called by a script but no workflow runs that script | Tolerable: this procedure is manual by design. |
| `vm-key` | no key at `~/.ssh/canopy_plasma6_ed25519` | **Not tolerable**: gate 1 cannot SSH, so the run stops here. |
| `vm` | VBoxManage missing, or the VM not registered | **Not tolerable**: gate 1 fails. The row says `registered (not started)` whenever the VM is registered — it does not query runtime state. Read state with `VBoxManage showvminfo <name> \| grep VMState`; the preflight's `vm` row is state-aware. |
| `elevated` | shell is not elevated | Tolerable: `powercfg`, `schtasks` and WSL setup need elevation; starting a registered VM and capturing from it do not. |

3. Stop the run for any FAIL row **outside** the seven named above, and for a
   WARN marked not tolerable, even though the doctor may exit `0` on WARN.
4. `CANOPY_SSH_KEY`, `CANOPY_VM_NAME`, `CANOPY_VBOXMANAGE`,
   `CANOPY_BUILD_LOCK` and `CANOPY_UCRT64_BIN` override what the doctor looks
   at. Set them deliberately, or not at all — a run that redirects the doctor is
   no longer auditing the environment the rest of the procedure uses.

## 2. Step one — the VM preflight

5. `python tools/qa/vm_preflight.py --vm-name Canopy-Test-Plasma6 --ssh-port 2223 --key "C:/Users/<user>/.ssh/canopy_plasma6_ed25519"`

   Flags: `--json`, `--vm-name`, `--vboxmanage`, `--ssh-host`, `--ssh-port`,
   `--ssh-user`, `--key`, `--ssh-timeout`, `--command-timeout`,
   `--host-disk-path`, `--min-free-gb`, `--guest-min-free-gb`,
   `--no-enforce-key-permissions`. The last one only matters on a host whose
   SSH client checks POSIX modes; on Windows the tool already skips the `0600`
   rule.

   The key is the one path here that a Python tool receives, so it is written
   `C:/...` (see "Paths on a Windows host"). The literal `"$HOME/.ssh/..."`
   form fails before any SSH round trip: `FAIL key`, `VERDICT BLOCKED`, exit
   `1`.

The preflight proves, without driving anything: the host VirtualBox install, the
registered VM and its state, the NAT forward that carries port 2223, the SSH key
and its mode, an SSH round trip, a graphical logind session with a seat, the
lock hint, the session type, the app's single-instance lock, and free disk on
both sides. It is read-only: no VM start, no screenshot, no lock removal, no
`known_hosts` write. Each row is PASS, WARN, FAIL or SKIPPED, and the process
exits `1` only when a row is FAIL. The verdict is `READY`, `WARNINGS` or
`BLOCKED`.

### Pass A — before the VM is started

6. Run it with the VM powered off. Every guest row reports `SKIPPED`, which is
   expected and is **not** a pass. On this pass only the host rows are
   evidence:

   | Row | PASS means |
   |---|---|
   | `vboxmanage` | `VirtualBox <version>` |
   | `vm` | `registered, state=running` (when already running) |
   | `nat` | `tcp 127.0.0.1:2223 -> guest 127.0.0.1:22 (<rule name>)` |
   | `key` | `<key> mode 0600 (<n> bytes)`; on this host `mode 0666 (...; Windows mode not enforced)` |
   | `disk_host` | at least 10.0 GiB free on the host disk path |

   A powered-off VM cannot produce a `vm` PASS, so on this pass the row is a
   WARN, `registered, state=poweroff` (or `saved`), and that WARN is tolerable
   here and only here: starting it is the next step. An `aborted` or
   `gurumeditation` state is a FAIL and needs repair before a run.

7. Start the VM the way this guest is configured to start:
   `"C:/Program Files/Oracle/VirtualBox/VBoxManage.exe" startvm Canopy-Test-Plasma6`

### Pass B — after it answers

8. Run the preflight again, adding `--json > <out>/preflight.json` when the run
   must produce evidence. Pass A's host rows must still hold; now the guest
   rows are read.

   Observed on this host with the guest up (paths and numbers vary):

   ```text
   PASS    session       session 1 on seat0 (tty2)
   PASS    screen        unlocked, active
   PASS    session_type  XDG_SESSION_TYPE=x11 desktop=KDE (logind type=x11)
   PASS    lock          no canopy lock file
   PASS    disk_guest    17.3 GiB free on /home/canopy (min 3.0 GiB)
   VERDICT READY         pass=11 warn=0 fail=0 skipped=0
   ```

The rows that **must be PASS before continuing**:

| Row | PASS means | WARN tolerable? |
|---|---|---|
| `vboxmanage` | `VirtualBox <version>` | no |
| `vm` | `registered, state=running` | no — on this pass a powered-off VM skips every guest row |
| `nat` | `tcp <ip>:2223 -> guest <ip>:<port> (<rule name>)` | no |
| `key` | `<path> mode 0600 (<n> bytes)`; on Windows `mode 0666 (…; Windows mode not enforced)` | no |
| `ssh` | `canopy@127.0.0.1:2223 answered 'true'` | no |
| `session` | `session <id> on <seat> (<tty>)` — a graphical logind session for `canopy` | no |
| `screen` | `unlocked, active` (`LockedHint=no`, `Active=yes`) | no — a locked screen captures the lock screen for all eight states |
| `session_type` | `XDG_SESSION_TYPE=x11` (the host also appends ` desktop=<name> (logind type=x11)`) | no — both WARN forms are the black-frame case, see step 25 |
| `lock` | `no canopy lock file`, or the one stale form named in step 10 | **yes, for one form only** — step 10 |
| `disk_guest` | `>= 3.0 GiB free on /home/canopy` | no |
| `disk_host` | `>= 10.0 GiB free on <path>` | no |

9. The four rows this run actually stands on are `session`, `screen`,
   `session_type` and `disk_guest`. A run that continues past a WARN in any of
   them is not evidence of anything: the frames will be of the lock screen, of a
   Wayland session that renders black, or truncated by a full disk.

### The one lock path

The single-instance lock this procedure watches and clears is:

```text
/run/user/1000/canopy-classic-spike.lock
```

`1000` is `id -u` for `canopy` on this guest. This is the app's own default:
`SingleInstanceGuard.cpp` asks `QStandardPaths::RuntimeLocation` (i.e.
`$XDG_RUNTIME_DIR`) and files `canopy-classic-spike.lock` there, unless
`CANOPY_SINGLE_INSTANCE_LOCK` is non-empty. It is also exactly what
`vm_preflight.py`'s `lock` row searches for (`find /run/user/$(id -u) -maxdepth
1 -name 'canopy-classic-spike.lock*'`), and what step 23 passes as
`--lock-path`. `guest_launch.sh` exports `CANOPY_SINGLE_INSTANCE_LOCK` with that
path before it starts the binary, so the file step 24 clears and the file the
app guards are the same file even when the flag is mistyped.

`guest_launch.sh`'s own default is
`/home/canopy/.cache/canopy/canopy-classic.lock`. It is **not** this path.
Pass `--lock-path /run/user/1000/canopy-classic-spike.lock` every time (step 23),
or the preflight watches one file while the launch clears another.

10. **The one WARN-tolerable row is `lock` in the form `stale lock
    /run/user/1000/canopy-classic-spike.lock (no canopy process); remove before
    launch`.** It is tolerable only because step 24 removes that file behind two
    independent process probes and refuses if either one matches. The other
    `lock` outcomes are not tolerable: a live process holding the lock (`FAIL`,
    `live canopy process holds <path>: <pid>`) means an app is already up and
    the capture would photograph it instead of yours; `canopy process running
    without a lock file` is the same situation with the file missing; a probe
    timeout is not a pass — re-run the preflight.

11. Do not read `WARNINGS` as ready. The verdict only separates `BLOCKED` from
    not-`BLOCKED`; steps 8–10 decide whether the run may continue.

## 3. Step two — the launch

### 3a. Build at an exact commit

12. `git -C /home/canopy/canopy-build-src fetch origin integration/canopy-plasma6-20261127`
13. `git -C /home/canopy/canopy-build-src checkout <full-sha>`
14. Record the commit: `git -C /home/canopy/canopy-build-src rev-parse HEAD`
15. Build on the guest's one vCPU: `cd /home/canopy/canopy-build-src && cmake --build build -j1`

    The guest has one vCPU. `-j 2` builds two jobs on one core; it is not
    wrong, but it is not "on the one vCPU" either, and it makes the build time
    in the manifest incomparable. `-j1` is the form this procedure uses.
16. Record the binary: `sha256sum build/canopy-classic-spike`

The manifest and the bundle both name this SHA and this digest; a run that
cannot state either has nothing to compare against.

### 3b. Session, VT, unlock, inhibitor

17. Switch to the Plasma VT: `sudo -n chvt 1`
18. Prove the console is on it: `sudo -n fgconsole` must print `1`.
19. Unlock: `sudo -n loginctl unlock-sessions`
20. Drop the greeter: `pkill -x kscreenlocker_greet`
21. Confirm the graphical session is active and unlocked:
    `loginctl show-session <id> -p Type -p Active -p LockedHint` must report
    `x11`, `yes`, `no`.
22. Hold an idle inhibitor for the run, **in the background**:

    ```bash
    sudo -n systemd-inhibit --what=idle:sleep --why="canopy acceptance capture" \
        --mode=block sleep 1800 &
    INHIBIT_PID=$!
    ```

    `--mode=block` does not return until the sleep ends. Without the trailing
    `&` the command blocks the operator's own shell for 1800 s, and the run is
    driven from that shell. Record `$INHIBIT_PID` and release it after gate 4
    with `kill "$INHIBIT_PID"`. If the pid is lost, `sudo -n systemd-inhibit
    --list` names the inhibitor and its pid; kill that pid. Do not use `pkill -f`
    over SSH for it — step 47 is why.

### 3c. Launch through the one script

23. `bash tools/qa/guest_launch.sh --ssh-key "C:/Users/<user>/.ssh/canopy_plasma6_ed25519" --binary /home/canopy/canopy-build-src/build/canopy-classic-spike --lock-path /run/user/1000/canopy-classic-spike.lock --log-path /home/canopy/canopy-launch.log --screenshot-path /home/canopy/canopy-launch-frame.png`

    `--ssh-key` is read by the host shell and handed to `ssh`, so either path
    form works here; the `C:/...` form is used for consistency with step 5.

    Flags and defaults: `--ssh-host` (`127.0.0.1`), `--ssh-port` (`2223`),
    `--ssh-key` (`$HOME/.ssh/canopy_plasma6_ed25519`), `--ssh-user` (`canopy`),
    `--connect-timeout` (`5`), `--guest-home` (`/home/canopy`), `--display`
    (`:0`), `--binary` (`/home/canopy/canopy-native/build/canopy-classic-spike`),
    `--process-pattern` (`canopy-classic-spike`), `--lock-path`
    (`/home/canopy/.cache/canopy/canopy-classic.lock`), `--log-path`
    (`/home/canopy/canopy-launch.log`), `--ready-marker`
    (`CANOPY_CLASSIC_WINDOW_READY`), `--ready-timeout` (`45`),
    `--screenshot-path` (`/home/canopy/canopy-launch-frame.png`), `--help`.

    The `--lock-path` default is not this run's path; step 23 passes
    `/run/user/1000/canopy-classic-spike.lock` and the app is told the same path.

    `--help` prints this list from the `# Settings` block of the script itself
    and exits `0`. (The previous revision noted a stray `set -euo pipefail` line
    in that output; `usage()` no longer slices by line number, so it does not
    print one.)

    Every guest path the script writes or removes must sit under `--guest-home`,
    except the lock, which may also sit at
    `/run/user/<uid>/canopy-classic-spike.lock` — the app's own location. It
    validates the binary, lock, log and frame before the first step, so a
    mistyped path fails at configuration time instead of deleting something
    outside the home directory.

    The sequence is fixed and there is no alternate path: guest reachable,
    stale lock, detached start, ready gate, one frame.

#### The stale-lock rule

24. `STEP 2/5 clear-stale-lock` reads the pid out of the lock file and removes
    the file **only when two probes both say no process matches**: no
    `/proc/<pid>` directory, and no `pgrep -f -- <process-pattern>` match. A
    lock whose pid is live stops the run with `single-instance lock is held by
    live pid <pid>; refusing to clear it` and exit `4`; a lock with no readable
    pid stops it with `single-instance lock is malformed (no pid)` and exit `4`.
    When it does clear, it removes `<lock>` and `<lock>.guard` and prints
    `LOCK=cleared stale_pid=<pid> path=<lock>`. There is no `rm` in this runbook
    for that file, and no `pkill -f` either — both are how a run kills its own
    session.

    The path in that line is `/run/user/1000/canopy-classic-spike.lock` when
    step 23 is followed, which is the file step 10 tolerated or refused. The
    same path is exported to the app as `CANOPY_SINGLE_INSTANCE_LOCK` by step
    `3/5`, so the app cannot take a different lock from the one just cleared.

#### The X11 requirement, and why Wayland renders black

25. The script exports `QT_QPA_PLATFORM=xcb` and `XDG_SESSION_TYPE=x11`, unsets
    `WAYLAND_DISPLAY`, sets `DISPLAY` from `--display`, then starts detached
    with `setsid -f`. Under VirtualBox's NEM there is no GL: a Wayland session
    starts and composites nothing, so the frame is a black rectangle rather than
    the product. That is why the preflight's `session_type` row must read
    `XDG_SESSION_TYPE=x11`, and why both of its WARN forms — `wayland` and
    `XDG_SESSION_TYPE not found` — stop the run: one is the known-black session,
    the other is a display server nobody can name. Do not add vCPUs to chase GL;
    the guest is configured for `plasmax11` with `~/.config/kwinrc` holding
    `[Compositing]`, `Enabled=false`, `Backend=XRender`.

#### The ready marker

26. `STEP 4/5 wait-ready` requires **both** conditions inside `--ready-timeout`:
    the log contains the ready marker (`CANOPY_CLASSIC_WINDOW_READY` by
    default), and `xdotool search --onlyvisible --pid <pid>` finds a mapped
    window owned by the process the script started. A marker alone has already
    been recorded for a window that never mapped, so a marker alone is not
    enough here. On success it prints
    `READY marker=<text> window=mapped pid=<pid>`; on timeout it prints
    `TIMEOUT reason=ready_not_seen marker=<text> timeout=<n>s window_mapped=<0|1> pid=<pid>`,
    the last twenty log lines, and exits `5`. The app log is truncated before
    the launch, so a marker from an earlier run cannot satisfy this wait.

27. `STEP 5/5 capture-frame` refuses by name when either condition was not seen:
    `CAPTURE_REFUSED reason=ready_marker_absent` or
    `CAPTURE_REFUSED reason=window_not_mapped`, both exiting `6`. On success it
    prints `FRAME path=<path> sha256=<digest>` and
    `LAUNCH_OK pid=<pid> frame=<path>`.

    Exit codes, as the script's own header states them: `0` frame captured,
    `2` configuration error (`die`, including `frame capture failed` when the
    guest has no ImageMagick `import`), `3` guest unreachable, `4` the lock is
    held by a live process or by a process matching `--process-pattern`, `5`
    ready timeout, `6` capture refused. The live-lock path prints its error and
    exits `4`; it does not go through `die` and does not exit `2`. The previous
    revision's parenthetical said otherwise.

28. This smoke frame is a gate, not the evidence: it proves the app maps in the
    named session under the marker rule. The eight states are step three.

## 4. Step three — capture

29. `bash tools/qa/capture_classic_acceptance.sh --ssh-host 127.0.0.1 --ssh-port 2223 --ssh-key "C:/Users/<user>/.ssh/canopy_plasma6_ed25519" --vboxmanage "C:/Program Files/Oracle/VirtualBox/VBoxManage.exe" --vm-name Canopy-Test-Plasma6 --out-dir C:/<out> --workdir /home/canopy/canopy-build-src --enable-system-apps --settle 3`

    Flags: `--ssh-host`, `--ssh-port`, `--ssh-key`, `--ssh-user`,
    `--vboxmanage`, `--vm-name`, `--out-dir`, `--workdir`, `--binary`, `--vt`,
    `--build-lock`, `--known-hosts`, `--settle`, `--window-timeout`,
    `--enable-system-apps`, `--verify`, `--manifest`, `--self-check`. Each
    required setting also has an environment variable (`CANOPY_SSH_HOST`,
    `CANOPY_SSH_PORT`, `CANOPY_SSH_KEY`, `CANOPY_VBOXMANAGE`, `CANOPY_VM_NAME`,
    `CANOPY_OUT_DIR`, `CANOPY_GUEST_WORKDIR`). `--enable-system-apps` is what
    makes the Files footer and the dock intents real; a run without it is
    evidence of the opt-out path only.

30. The output directory must not already hold a run: the script dies with
    `output directory already holds a run (manifest.json)` and exit `2` before
    it opens SSH. A second run needs a second directory, not a second attempt in
    the first.

31. The capture drives the guest over SSH and photographs the VirtualBox
    display, so the frame is what the console shows. Eight states, one line
    each, with the operator-visible trigger:

    | State | Trigger |
    |---|---|
    | `01-default-desktop` | window activated, pointer parked bottom-right, no further input |
    | `02-menu-first` | click the File menu button at its measured centre, no fixed offset |
    | `03-menu-second` | click the Edit menu button at its measured centre, no fixed offset |
    | `04-launcher` | Ctrl+Space with the Canopy window focused |
    | `05-settings` | Ctrl+Alt+S with the Canopy window focused |
    | `06-quick-controls` | Ctrl+Alt+Q with the Canopy window focused |
    | `07-notification-center` | Ctrl+Alt+N with the Canopy window focused |
    | `08-after-escape` | Escape pressed once from the notification-centre state |

    The menu states never carry pixel offsets: they measure the named button's
    rectangle in the accessibility tree and click its centre. If the rectangle
    is missing, the state fails by name (`reason=measure_unavailable`,
    `reason=button_unmeasured`) instead of clicking a guess.

32. The manifest (`<out>/manifest.json`, schema `canopy.classic.acceptance/1`,
    harness `canopy.classic.acceptance.capture/2`) records, per state: `name`,
    `trigger`, `captured_utc`, `screenshot`, `screenshot_sha256`,
    `screenshot_bytes`, `screenshot_width`, `screenshot_height`, `window_list`,
    and — for the two menu states — `click_button`, `click_x`, `click_y`,
    `click_source`. `screenshot_sha256` is the per-state digest: eight states,
    eight digests, computed after the file was written and fsynced. Around them
    the manifest names the build (`git_sha`, `binary`, `binary_sha256`,
    `workdir`, `enable_system_apps`), the guest (`vm`, `ssh_host`, `ssh_port`,
    `vt`, `display`, `locked_hint`, `idle_inhibitor`), the harness
    (`harness_version`, `capture_script_sha256`), and `complete`, `exit_code`,
    `state_count`.

33. `complete` is true only when the process exited `0` **and** the captured
    state count equals the eight declared states. `state_count: 0` means no
    frame was captured, whatever the screenshots directory contains.

34. Verify without a guest:
    `bash tools/qa/capture_classic_acceptance.sh --verify --manifest C:/<out>/manifest.json`.
    It re-hashes every screenshot the manifest names and fails by name on
    `manifest_missing`, `manifest_empty`, `state_count_mismatch`,
    `manifest_state_incomplete`, `screenshot_path_unsafe`, `screenshot_missing`,
    `screenshot_size_mismatch`, `screenshot_sha256_mismatch`,
    `screenshot_dimension_mismatch`, `screenshot_not_png` and `no_states`.

    It also gates the harness itself: the manifest's `capture_script_sha256` is
    compared with the SHA-256 of the script that is running. A manifest naming
    another revision fails `reason=harness_digest_mismatch`, one from before the
    field existed fails `reason=harness_digest_missing`, and one with no
    `harness_version` fails `reason=harness_version_missing`. A run that
    recorded `deadbeef` does not verify `OK`.

    Success ends `verify: OK manifest=<path> states=8` and exits `0`; any
    failure ends `verify: FAILED … failures=<n>` and exits `2`. It never reaches
    the guest, SSH or the VM.

35. Check the harness itself before trusting it:
    `bash tools/qa/capture_classic_acceptance.sh --self-check`. It runs nine
    checks against a generated helper and prints each by name:

    ```text
    self-check: PASS dispatch_covers_every_verb (22 verbs)
    self-check: PASS unknown_verb_fails rc=2 message_names_verb
    self-check: PASS empty_output_fails rc=1
    self-check: PASS dispatch_runs_verb rc=0
    self-check: PASS derive_centre_file=287,116 source=atspi
    self-check: PASS derive_centre_edit=339,116
    self-check: PASS missing_button_fails reason=button_unmeasured
    self-check: PASS offbar_button_fails reason=button_outside_menu_bar
    self-check: PASS state_fails_by_name rc=2 reason=button_unmeasured
    acceptance: self-check: OK 9 checks (no guest, no VM)
    ```

    The first line is a count of the verbs `declare -F` reports, compared
    against itself; it cannot fail for a verb whose name contains a digit, so
    read it as a count, not as a coverage proof. The other eight do fail when
    their subject is broken — `empty_output_fails`, for example, reports
    `FAILED checks=1` and exit `2` when the empty-output guard is removed. A
    failing self-check ends `self-check: FAILED checks=<n>` and exits `2`.

    Host-only: no SSH, no VM.

### The click-and-read rule

35a. **A control is verified by its marker, not by its panel.** Before a state
     is filed, record the log length (`grep -c . <log>`), so a marker emitted
     before this click cannot answer for it; then click the control once and
     require the line the control emits:
     `CLASSIC_OVERLAY_EVENT open overlay=<name> target= rank= <n>`. The panel
     rendering is not the evidence. A panel can already be open, or have been
     opened by an earlier action, by the in-process probe
     (`CANOPY_QUICK_CONTROLS_HOST_INJECTED`) or by a shortcut, while the click
     that was supposed to open it returns null and does nothing. On 2026-12-04
     the quick-controls affordance rendered beside the dock and looked
     clickable, but its tree walk returned null on every click. The
     affordance's clicks produced no
     `CLASSIC_OVERLAY_EVENT open overlay=quick_controls` line until the host
     bridge (committed as `bf732eab`) replaced the tree walk, after which
     `~/qc-fix.log` line 77 read
     `CLASSIC_OVERLAY_EVENT open overlay=quick_controls target= rank= 3` and
     the same click painted the four-row panel. The tests asserted the call and
     passed while the click did nothing; a test proves a code path, not a
     pointer. Read the line after the open too:
     `CLASSIC_OVERLAY_EVENT close overlay=<name> target=peer` immediately
     after it means the overlay opened and the peer rule closed it, so the
     frame that follows is not that state. `overlay-capture.log` holds exactly
     that pair for `settings`.

35b. **A pixel is not a rendering verdict.** Sample the pixel, then read the
     source that declares the colour, before calling anything a fault. On
     2026-12-04 the window body read (254,202,139) where `Main.qml:13`
     declares `color: "#eef2f8"` (238,242,248). That was written up twice —
     first as "the window is transparent", then as "the declared background
     does not paint" — and both were wrong: `Main.qml:43` places
     `Wallpaper { anchors.fill: parent; … }` over the declared colour, and
     `Wallpaper.qml` draws a screen-sized image at the window's global
     position (`:29-30`, `:52-53`), so the client area is a viewport into the
     same picture as the desktop behind it. Sample the two frames the
     evidence pack kept:

     ```bash
     python - <<'PY'
     from PIL import Image
     for f in ["docs/evidence/accept-20261204/guest-03.png",
               "docs/evidence/accept-20261204/guest-08-trunk-desktop.png"]:
         im = Image.open(f).convert("RGB")
         print(f, im.size, "px400,400=", im.getpixel((400, 400)),
               "px960,560=", im.getpixel((960, 560)))
     PY
     ```

     At this head that prints `(1920, 1080)` and `px400,400=(254, 202, 139)`
     for both frames, and `px960,560=(249, 251, 255)` — the 960,560 sample
     lands on the Files window, not on the body, and proves nothing either way.
     The master wallpaper
     (`prototype/classic/assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png`)
     reads (254,202,139) at 400,400 and (40,100,94) at 1500,700. Three cases
     look identical in a screenshot; only these observations separate them:

     | Case | What the frame shows | The observation that settles it |
     |---|---|---|
     | opaque viewport into the wallpaper | body continuous with the desktop, no edge | the body pixel equals the shipped master at the same 1:1 point: (254,202,139) at 400,400 and (40,100,94) at 1500,700 both match; the window's own framebuffer grab contains the wallpaper, and moving the window translates the artwork with it rather than restarting it at the window origin |
     | transparent window | the same continuity | the body pixel equals the desktop *outside* the window at the same screen point and does not equal the master, the window's own grab has no wallpaper where the screen has it, and the window carries a `_NET_WM_WINDOW_OPACITY` property |
     | failed image load | a flat body, no texture | the body is uniform (238,242,248) `#eef2f8` (the `ApplicationWindow` colour that the wallpaper item normally covers) or (146,199,217) `#92c7d9` (`Wallpaper.qml:87`'s base colour), and the log carries `QML QQuickImage*: Cannot open` naming the wallpaper resource. The trunk run's 58 `Cannot open` lines name icon SVGs, not the wallpaper, so grep for the path rather than the message |

35c. **An empty-looking log is three different facts.** Before concluding a
     feature did nothing, establish which process and which window the click
     reached. Count the windows before the launch and require zero:

         xdotool search --name "Technology Spike" | wc -l

     Then record the process, using exactly the fifteen characters the kernel
     keeps in `comm`:

         pgrep -x "canopy-classic-"

     After the launch the count must be one window and the pid list one pid you
     started. Count again and ask where the pointer is:

         xdotool search --name "Technology Spike" | wc -l
         xdotool getmouselocation

     Tonight, before the final launch the process count
     `ps -eo comm | grep -c "canopy-classic-"` printed `0`; after it,
     `xdotool search --name "Technology Spike" | wc -l` printed `1`.

     Tonight each of the three failures looked the same — no event line:

     - **The click missed.** A click at 1200,786 produced only
       `CANOPY_QUICK_CONTROLS_REGISTERED`; the pill's measured box was
       1174,807–1241,838, whose centre is 1207,822. The click that worked was
       `xdotool mousemove 1207 822 sleep 0.4; xdotool click 1`.
     - **The process was not the one launched.** `xdotool search --name
       "Technology Spike"` listed three windows — 54525966 at 360,152,
       56623118 at 400,173, 58720270 at 440,194 — each launch forty pixels
       right and twenty-one down of the last. `pgrep -x "canopy-classic-"`
       printed the stale pid 60478. The kill that had been used,
       `pkill -x "canopy-class"`, matched nothing: `comm` is truncated to
       fifteen characters, so the name is `canopy-classic-` and a
       thirteen-character pattern never matches under `-x`. Kill the pid you
       read, then relaunch.
     - **The feature did nothing.** Only when the count is one, the pid is the
       one you launched, and `getmouselocation` names its window does an
       absent marker become a fact about the feature. A grep of the wrong name
       is not that fact: tonight
       `grep -E "QUICK_CONTROLS_EVENT|QUICK_CONTROLS_UNAVAIL"` returned
       nothing while `tail -4 ~/qc-fix.log` held
       `CLASSIC_OVERLAY_EVENT open overlay=quick_controls target= rank= 3`
       at line 77. Grep the marker the binary emits, and compare
       `grep -c .` before and after the click.

### The dock click round

35d. The eight-state capture proves the shell renders; it does not prove that a
     click on a dock tile goes where the tile says. That is one guest-side
     round. Copy the script to the guest and run it from the session shell — it
     opens no SSH connection itself, and it aborts as `HARNESS_ENV_INVALID`
     rather than score a product from a shell the desktop never gave a browser:

     ```bash
     bash guest_click_round.sh --approved-dock --out-dir <dir>
     ```

     `--dry-run` is the only host-checkable mode: it resolves the environment
     and the tile table without clicking. On a host without the guest session's
     probes it stops with `HARNESS_ENV_INVALID: probe_missing=xdg-settings`,
     exit `3`; a `--dry-run` that reaches `--approved-dock` on the guest is a
     configuration check, not a round.

     The script is `tools/qa/guest_click_round.sh` in this tree; because it is
     guest-side, the copy you run is the guest's, so its own digest belongs in
     the round's evidence beside the frames.

     `--approved-dock` clicks the eight-tile approved composition. Without it
     the round clicks the six-tile preview, whose table would hit neighbours on
     this dock. It activates Canopy and verifies it foreground before every
     click, clicks once, waits for that tile's own activation line, and takes
     exactly one screenshot per click. Exit codes: `0` every tile answered and
     no refusal was contradicted, `1` a product failure, `2` a configuration
     error before any click, `3` a harness abort that records no product
     verdict.

     It prints one row per tile, and the same rows in `table.tsv`:
     `TILE <name> index=<n> at=<x>,<y> status=<STATUS> <detail>`, then one
     `VERDICT: ... tiles=... pass=... harness=... product=... refused=...` line
     into `VERDICT`. Read the rows: the verdict only counts them.

     It is a separate evidence round, not a sixth gate: it says where the eight
     tiles lead, which the eight-state capture cannot, and it has its own
     output directory and its own `VERDICT` for that reason.

#### Derive the centres, never copy them

35e. Each tile is clicked at the centre of the rectangle the running app reports
     for it in the accessibility tree, derived in the round that clicks it with
     `tools/qa/guest_derive_tiles.py`. Measured that way on this guest:

     ```text
     Browser   732      Photos    992
     Mail      797      Music    1057
     Files     862      Terminal 1122
     Calendar  927      Settings 1187      y=832 for all eight, pitch 65
     ```

     Why derived and not copied: the tiles are 65 px apart and their boxes are
     59 px wide, so six pixels separate one tile's box from the next. A list
     carried over from the previous round drifts one pixel per tile — the table
     still in `guest_click_round.sh` at this head reads
     731 / 796 / 861 / 926 / 991 / 1056 / 1121 / 1186, one pixel left of these —
     and by the eighth tile that drift is seven pixels, more than the gap. A
     list one entry out is worse, and it is not a near miss: Photos' box spans
     963..1021, so a click aimed at Music at Photos' coordinate lands inside
     Photos and opens the photo browser. Neither mistake looks like a mistake
     afterwards — both tiles answer with a line, and only the tile named in that
     line says which one was clicked.

     The app also moves between rounds: the measured launches opened at 360,152
     and each relaunch offset the next window by 40 px right and 21 px down
     (step 47). A screen coordinate is absolute for the frame it was measured
     on; an extent read from the running app in the round that clicks it is not.

     `tools/qa/guest_derive_tiles.py` is not on the trunk at this head. Until it
     lands, take the same reading by hand — the AT-SPI extent block the capture
     already uses for the menu buttons (`DESKTOP_COORDS` under `pyatspi`,
     `SCREEN` under `gi`), applied to each dock tile's own name — and put the
     eight centres in the round's evidence beside the numbers above. A round
     whose centres were not derived in that round says so, and its coordinates
     are not evidence for the next one either.

#### The honest maximum is seven of eight

35f. Measured on this guest at this head:

     ```text
     VERDICT: REFUSED tiles=8 pass=7 harness=0 product=0 refused=1
     ```

     which is `tiles=8 pass=7 refused=1 fail=0` in the short form, and it exits
     `0`. Seven tiles led where their names say. Calendar is the one that
     cannot: no calendar application is installed, so the tile refuses, and it
     says so on the dock's status card. The exact sentences, in the order the
     click produces them:

     ```text
     CANOPY_REMAINING_DOCK_LAUNCH_REFUSED Calendar
     CANOPY_DOCK_ACTIVATED "Calendar" refused:unavailable
     Calendar is not installed on this system
     ```

     The third line is the card, and it is `DockRefusalText::launchRefusal`'s
     `NotInstalled` arm — the only arm allowed to claim absence, taken because
     the launcher's own allowlist found no desktop entry at all. A tile stopped
     by something else says something else; reading "not installed" off a
     disabled launcher, or off a snap with no id, is the false-absence class
     that one arm exists to prevent.

     The round checks the refusal instead of accepting it:

     ```text
     TILE Calendar index=4 at=927,832 status=REFUSED tile=Calendar outcome=refused:unavailable check=consistent reason=unavailable mime=text/calendar category=Calendar default=none no_handler_declares_intent
     ```

     `check=consistent` is the session agreeing with the tile: no installed
     entry both registers `text/calendar` and declares the `Calendar` category.
     A refusal the session contradicts is `PRODUCT_REFUSAL_CONTRADICTION` and
     fails the run; `check=unverified` is not a pass either — it says the
     harness could not check, never that the refusal was right.

     So do not re-run for a `PASS`. There is no calendar application on this
     guest to find, and a round reporting `pass=8` has either clicked a
     neighbour or stopped checking the refusal. The two verdicts that end a run
     are `VERDICT: FAIL` (a product failure) and `VERDICT: HARNESS_*` (no
     product verdict at all).

#### Reading a `launch_window=` suffix

35g. A launch writes one line, outcome then observation:

     ```text
     CANOPY_DOCK_ACTIVATED "Music" launched launch_window=pending poll_ms=2000
     ```

     `launched` is the outcome. The suffix reports what `finishDockLaunch` could
     attribute inside its own bound — `awaitWindowForTile(name, before,
     2000)`, two seconds. The strings the binary emits at this head are
     `launch_window=found window=<id> raise=<accepted|failed>`,
     `launch_window=pending poll_ms=2000` for an app the compiled token tables
     can attribute but that did not appear inside the bound,
     `launch_window=unattributable` for an app no token table can ever name, and
     `launch_window=unsupported` when the window source itself is null (non-xcb,
     explicit host snapshot, self-test). `launch_window=not_found` no longer
     exists; #1193 removed it on 2026-12-06.

     Measured on this guest: a warm open takes 250-350 ms, Music cold-starts in
     4.85-5.22 s and Mail in 23.6 s. Mail therefore reports `pending` on every
     cold start, and Mail has opened every one of those times. **The suffix is
     true about the poll and silent about the window. `pending` is not a failed
     launch and not an attribution failure.**

     The round keeps the two claims apart on purpose:

     ```text
     TILE Mail index=2 at=797,832 status=PASS tile=Mail outcome=launched window=<id> title=<title> class=<class> product_claim=pending
     ```

     `status=PASS` and `window=<id>` are the round's own proof that a new
     managed window appeared inside a bound that covers a cold snap start;
     `product_claim=pending` keeps the product's word beside it so that neither
     line is read as the other.

     The bound is not extended: covering Mail means holding the GUI thread for
     24 s, the stall class the same round disproved at 250-350 ms.

#### What an attribution failure does look like

35h. Two shapes, and only these two:

     - **no observation line at all.** After the click there is no
       `CANOPY_WINDOW_OBSERVER_APPLIED` line, so the shell never looked. The
       round's row is `HARNESS_TIMEOUT` in that case (`HARNESS_EMPTY_LOG` if the
       log never grew at all) and not a product verdict: the harness could not
       observe; step 35c decides whether the click ever reached the window.
     - **a line that stays empty while a window exists.** The observer is alive
       and reports `owners 0 refs 0` after a launch that put a window on screen
       (`wmctrl -lG` lists it, `xdotool search --class <name>` finds it). That
       is the shell unable to fold a window that is there — the #1182 shape,
       where the Music tile's Elisa window carried `WM_CLASS elisa` and no token
       table held `elisa`, so no observation could attribute it.

     The line to read is the observer's own:

     ```text
     CANOPY_WINDOW_OBSERVER_APPLIED observed <n> attributed <n> owners <n> refs <n>
     ```

     After a launch that produced a window, a later line must show at least
     `owners 1 refs 1`. Both token tables are now derived from the compiled
     launch table, and `tests/test_c100_window_token_table_parity.py` holds
     `main.cpp` to them, so an id that gains a desktop entry without a matching
     window token fails before a guest can. A slow launch and a missing token
     still need different words — `pending` answers the poll, and
     `unattributable` answers the tables — because a reader who cannot tell them
     apart files the second as a slow start and waits for a resolution that will
     never come.

#### The keyboard path, in a fresh process

35i. `Ctrl+Alt+S` opens the Settings panel, and the panel's one action starts
     `systemsettings kcm_networkmanagement`. Before #1178 only the dock tile
     wrote that target, so a fresh process that used the keyboard alone opened a
     panel whose action ran plain `systemsettings` — the control-centre home —
     while a process that had already clicked the Settings tile ran the page.
     The page depended on entry-point order. #1178 makes the target an initial
     property of the panel document, set at construction by the one lazy factory
     every opener goes through, and removes the bridge's open-time write.

     **So the check runs in a fresh process with no prior dock click:** start the
     binary, press `Ctrl+Alt+S`, open the panel's action, and read the argv of
     the process it started:

     ```bash
     pgrep -a systemsettings
     ```

     It must name `systemsettings kcm_networkmanagement`. Plain `systemsettings`
     with no argument is the untargeted panel, and `launchControlCentre()` is
     the allowlisted no-argument entry that panel ran. A run that clicks the
     Settings tile first and then presses the shortcut has already written the
     target on the old code and proves nothing about the keyboard.

     The same distinction, offline and in one process per entry point:

     ```bash
     build/canopy-classic-spike --self-test-settings-entrypoint keyboard
     ```

     It prints `CANOPY_SETTINGS_TARGET_PUBLISHED: "module" "module-targeted"`
     while loading, then
     `SETTINGS_ENTRYPOINT_FIXTURE_PASS: keyboard target=module kcm_networkmanagement`,
     and it carries no `CANOPY_DOCK_ACTIVATED` line: the keyboard open is not a
     dock activation. The modes are `dock`, `keyboard` and `qml`, and `qml` is
     the panel's own `openPanel()` with no host opener in front of it.

     The capture's `05-settings` state is admissible for this reason and only
     this one: states `01`-`05` press Escape, click the two menu buttons and
     send keys, and never click a dock tile, so the panel it photographs was
     built by the keyboard route in a process whose dock had not been used. The
     capture does not read the started process's argv; the two commands above
     do, and the frame alone is not evidence for the target.

### The rule that makes a frame evidence

36. **A frame without a marker is not evidence.** The capture script does not
    look for the ready marker — nothing in it can tell a ready window from a
    leftover one — so the marker gate lives in step 23's ready wait and again in
    the bundle's startup-log part, and each state's own marker is required by
    step 35a. A capture is admissible only when all of these hold for the same
    run:

    - step 23 printed `READY marker=CANOPY_CLASSIC_WINDOW_READY window=mapped pid=<pid>` and `LAUNCH_OK` for the binary whose `sha256sum` is in the manifest;
    - the run log handed to the bundle carries exactly one `CANOPY_CLASSIC_WINDOW_READY` line (zero is `window_ready_marker_missing`, two is `window_ready_marker_duplicated`, and either one is `failed`);
    - the state's own trigger marker followed the trigger and preceded the frame — `CLASSIC_OVERLAY_EVENT open overlay=<name> ...`, with no `close overlay=<name> target=peer` in between. `CANOPY_CLASSIC_WINDOW_READY` is emitted once at startup and cannot satisfy this;
    - `<out>/manifest.json` says `complete: true` with `state_count: 8`;
    - `--verify` printed `verify: OK manifest=<path> states=8` **and** compared `capture_script_sha256` to the script being run (step 34).

    A frame that satisfies the digests but not the marker is a picture of
    something, and the run says so instead of filing it.

## 5. Step four — the bundle

37. Copy the launch log out of the guest first; the bundle reads host paths:
    `scp -P 2223 -i C:/Users/<user>/.ssh/canopy_plasma6_ed25519 canopy@127.0.0.1:/home/canopy/canopy-launch.log C:/<out>/startup.log`

    Then:
    `python tools/qa/acceptance_bundle.py --manifest-dir C:/<out> --startup-log C:/<out>/startup.log --before C:/<out>/before.png --after C:/<out>/after.png --build-sha <full-sha> --json C:/<out>/bundle.json`

    Flags: `--manifest-dir`, `--startup-log`, `--before`, `--after`,
    `--visual-verdict`, `--build-sha`, `--json`. Every input is optional and
    named; nothing is inferred from what happens to be on disk.

    Every path here is read or written by native Python, so every one is
    `C:/...`. A `--json /c/Users/...` path fails with `ERROR: cannot write
    record: … '\c\Users\…'` and exit `2`. A guest path such as
    `/home/canopy/canopy-launch.log` does not exist on the host: the bundle
    records `startup_log: MISSING (file_not_found)` and the run is `incomplete`
    — copy the file as above.

38. The bundle assembles four parts — `capture_manifest`, `startup_log`,
    `visual_pair`, `build_sha` — and for each one records what the producing
    tool said plus the SHA-256 of the bytes it read. A part it cannot judge is
    `unverified`, never `clean`: equal PNG digests are clean by byte identity,
    differing digests without a visual verdict are `unverified`. A producing
    tool that says `warnings`, `REGRESSED` or `REFUSED` is recorded as `failed`
    with its own verdict preserved, because none of those is a clean result.
    `tools/qa/visual_gate.py` is at this head and is run on the pair when no
    `--visual-verdict` is supplied; the part then carries no `fallback` and its
    `said.format` is `canopy.visual-gate.verdict/1`.

39. **A missing part makes the run incomplete, not passing.** An absent
    artefact gets `status: missing`, its name goes into the top-level `missing`
    array, and its verdict is `null` — nothing is synthesised for it. The
    overall verdict is `failed` if any present part is not clean, `incomplete`
    if anything is missing or unverified, and `clean` only when all four parts
    are present and clean. `failed` outranks `incomplete`: a proven failure is
    not softened by a second absent part. Exit codes: `0` clean, `1` failed,
    `3` incomplete, `2` usage or IO error — a run that treats `3` as success has
    turned four attempted parts into a claim of four verified behaviours.

40. `--startup-log` accepts the captured log or a pre-produced
    `canopy.startup-report` JSON. Both `tools/qa/startup_report.py` and
    `tools/qa/visual_gate.py` are at this head. The log is parsed in-process
    with the marker and finding rules (fallback method `parse_captured_log`);
    the report JSON is read as-is (fallback method
    `read_recorded_startup_report_json`); neither path imports the tool. Each
    part's `fallback` field says *how* it was judged, not that the tool is
    absent. The bundle does not compare `capture_script_sha256`: that gate is
    `--verify` (step 34), and step 36 requires its `OK`.

## 6. What a green run does not prove

41. The bundle carries this list as `cannot_prove`, the same on every run, and
    echoes the short form in its human summary. It is not a disclaimer to be
    dropped from a report:

    - **bytes were not altered after hashing** — the record compares recorded digests, not the chain that produced them;
    - **the frame shows the claimed state** — a correct render of the wrong window, overlay or scroll position is still a valid PNG;
    - **the guest provenance of the run** — a manifest or log can name a VM without proof the process ran there;
    - **a human looked at it** — no part of this record is owner visual acceptance.

42. A green manifest, a `clean` bundle and a green run are the same claim: the
    bytes on disk match the recorded digests, for the states that were
    attempted, for the build that was named. The frame itself, the provenance of
    the guest and the owner's judgement are separate evidence.

## 7. When to repeat a run

43. Repeat after any change to the popup loader (`ShellMenuBar.qml`,
    `menusLoader`, `ShellMenuPopupSet.qml`): the menu states depend on the popup
    opening at the measured button.
44. Repeat after any change to the overlay focus rules (launcher, settings,
    quick controls, notification centre): the Escape and stacking states depend
    on which overlay holds focus.
45. Repeat after any change to `tools/qa/capture_classic_acceptance.sh`,
    `tools/qa/guest_launch.sh` or either contract test: the manifest names the
    capture script digest, `--verify` compares it (step 34), and a launch that
    skipped the marker rule is not the current launch. This is enforced now,
    not advisory: an old capture fails `--verify` with
    `harness_digest_mismatch`.
46. Repeat after any change to the pinned package or the binary pin: the
    manifest `binary_sha256` and `git_sha` must match the package under test.
46a. Repeat the dock click round after any change to the dock action table or
    to either window token table: the round's expected outcomes and its
    attribution both come from them, so an old round is evidence for neither.
    Derive the centres again in that round (step 35e); do not reuse the last
    round's list.

## 8. The traps that still exist

47. `pkill -f` over SSH kills the session. The pattern sits in the remote
    shell's own command line, so pkill matches and kills its parent. Symptom:
    SSH returns with no output and no exit status from the guest command. Fix:
    `pkill -x canopy-classic-` (the kernel truncates `comm` to 15 characters),
    or `pkill -x kscreenlocker_greet`, or run `pkill -f` from an uploaded helper
    whose command line does not contain the pattern. Use exactly those fifteen
    characters: `pkill -x canopy-class` matches nothing because `-x` is exact,
    so the old instance survives and the next launch opens a second window
    offset from the first (measured 2026-12-04: three windows at 360,152,
    400,173 and 440,194). Confirm with `pgrep -x canopy-classic-` before
    relaunching, and kill the pid you read rather than the pattern.
48. A launch without `setsid` dies with the shell. Symptom: no process, no
    window, and the log ends where the SSH command returned. `guest_launch.sh`
    always uses `setsid -f`; a hand-written launch that omits it is not this
    procedure.
49. A shaded window looks like a title-bar strip. Symptom: the window exists in
    `wmctrl -lG` and `xdotool` reports a sane id, but the frame is one bar high.
    Fix: `wmctrl -i -r <id> -b remove,shaded`, then
    `xdotool windowsize <id> 1200 750`.
50. The login screen appears on another VT. Symptom: the frame is the SDDM
    greeter with a clock, while `xdotool` can still drive the app on `:0`. Fix:
    `sudo -n chvt 1`, confirm `sudo -n fgconsole` prints `1`, and check
    `pgrep -a plasmashell`.
51. A helper that never dispatches returns success with empty output. Symptom:
    every SSH action exits 0 and prints nothing; the run dies at
    `guest inspect failed:` and the manifest reports `complete: false`,
    `exit_code: 2`, `state_count: 0`. Fix: run
    `bash tools/qa/capture_classic_acceptance.sh --self-check` and repair the
    dispatcher before capturing.

52. **A screenshot coordinate reused for the next click opens the wrong menu.**
    Symptom: `03-menu-second` opens the File menu or nothing, while the manifest
    records the same `click_x`/`click_y` as `02-menu-first`. Screenshot pixels
    are absolute for one frame; they do not survive the next one, and moving or
    rescaling the window shifts every target. Fix (**guest only**): re-measure
    in the state that clicks with
    `xdotool getwindowgeometry --shell <window>` (expected `WIDTH=1200
    HEIGHT=750`) and click the centre of the current AT-SPI rectangle, keeping
    `"click_source": "measured"`. Equal coordinates across two states with any
    other source are not evidence.
53. **The pin names a file the commit does not contain.** Symptom: the manifest
    or bundle carries `git_sha=<sha>` and
    `git show <sha>:prototype/classic/main.cpp` answers `fatal: path ... does
    not exist`. The pin was read in a feature worktree before it was rebased,
    so it names a tree only that branch had. Fix (host, at the trunk):
    `git merge-base --is-ancestor <pinned-sha>
    origin/integration/canopy-plasma6-20261127 && echo PIN_ON_TRUNK`, then
    `git cat-file -e <pinned-sha>:prototype/classic/main.cpp && echo
    PIN_PATH_OK`. Either command printing nothing (exit `1`) means the pin is
    unusable.
54. **The Actions run is red before any job starts.** Symptom: the run opens
    with no job and no step log within seconds; the annotation reads
    `Invalid workflow file`, so there is no failing step to read. The YAML did
    not parse — a conflict marker, a bad key or a tab — and GitHub never
    created the job. Fix (host): `git grep -nE '^(<<<<<<<|=======|>>>>>>>)' --
    .github/workflows` expected no output and exit `1` (exit `1` means no
    marker, not failure); then `git diff --stat
    origin/integration/canopy-plasma6-20261127 -- .github/workflows` expected
    no output. Re-run only after the file at the named commit parses.
55. **A document changes between two reads.** Symptom: the same path gives
    different line counts or hashes, and a line number quoted from one read
    points at different text. Another worktree, checkout or generator wrote the
    path; a live working-tree file is not a stable object. Fix (host): read and
    hash one blob — `git show <full-sha>:<path>` piped into `sha256sum` — quote
    line numbers from `git show <full-sha>:<path> | nl -ba`, and record the
    digest beside them. A different digest from `sha256sum <path>` means the
    working file is not the blob you quoted.
56. **The row stays after `dismiss` returns `false`.** Symptom: the panel shows
    one notification, `dismiss(identity)` returns `false`, and the row remains;
    or a report counts two where the frame shows one. `record.id` (1–64
    characters, from the host event) and `row.identity` (64 hex, minted by the
    panel model) are different keys. Compare and dismiss by the `identity` from
    `panelRows`, never by `record.id`, and say which one a log line names. A row
    with `dismiss_available: false` has no identity; that is the model refusing,
    not a failed click.
57. **The test is green after the feature is gone.** Symptom: the test stays
    green when the feature is reverted, when the function returns `None`, or
    when the fixture is empty. The assertion accepts both outcomes, asserts on
    a mock instead of the real return, or loops over an empty fixture. Fix: add
    the negative control — feed the violating input and assert the exact
    refusal token — then run `python -m unittest <module> -v` on the reverted
    tree (expected `FAILED (failures=1)`) and on the fixed tree (expected
    `OK`). A test with no input that makes it fail is not a test.
58. **The suite goes red when the bug is fixed.** Symptom: the fix cannot land
    because a test now encodes the observed defect — the truncated name, the
    duplicated row, the missing marker — as the contract. Fix: assert the
    contract instead of the symptom (`pgrep -x "canopy-classic-"` returns the
    pids, not zero; one notification yields one row), run it on the fixed tree
    (expected `OK`) and on the commit before the fix (expected `FAILED`), and
    name the guarded bug in the test docstring.

## 9. How each step was checked at `0b1b0fc5`

`RUN` — the command was executed on the host that wrote this revision.
`READ` — the command and its claimed output were checked against the tool
source at this head. `GUEST` — the step needs the guest and was not executed;
its command and output were checked against the source.
`NEITHER` — not executed and not checked (no step here).

| Step | Status | What was checked |
|---|---|---|
| 1 | RUN | 21 checks, 7 FAIL, exit 1; literal `VERDICT: FAIL` line |
| 2 | RUN | `--json` valid, 21 checks, exit 1 |
| 3 | READ | the FAIL set and the policy against the doctor's own rows |
| 4 | READ | five overrides present in `tools/doctor.py` |
| 5 | RUN | native key path: `VERDICT READY pass=11`; the `$HOME` form fails `FAIL key` |
| 6 | READ | Pass A row forms; the doctor's `vm` row is not state-aware |
| 7 | GUEST | `startvm` not run (a VM state change) |
| 8 | RUN | observed `session`, `screen`, `session_type`, `lock`, `disk_guest`, `key` lines |
| 9 | READ | four stand-on rows against the preflight source |
| 10 | READ | the preflight's `lock` glob and the one tolerable WARN form |
| 11 | READ | verdict precedence in `vm_preflight.py` |
| 12 | GUEST | remote and branch exist on origin |
| 13 | GUEST | checkout command unchanged |
| 14 | GUEST | `rev-parse` unchanged |
| 15 | GUEST | `-j1` matches the guest's one vCPU |
| 16 | GUEST | `sha256sum` path unchanged |
| 17 | GUEST | `chvt 1` unchanged |
| 18 | GUEST | `fgconsole` unchanged |
| 19 | GUEST | `loginctl unlock-sessions` unchanged |
| 20 | GUEST | `kscreenlocker_greet` name unchanged |
| 21 | GUEST | `loginctl show-session` properties unchanged |
| 22 | GUEST | backgrounded form; checked it no longer blocks the driving shell |
| 23 | RUN (--help) / GUEST | `--help` clean, defaults match the source; launch not run |
| 24 | READ | probes, messages and `exit 4` in `clear_stale_lock` |
| 25 | READ | the exported environment in `start_app_detached` |
| 26 | READ | both ready conditions and the timeout line |
| 27 | READ | exit-code block in the script header and both refusal paths |
| 28 | READ | smoke-frame role unchanged |
| 29 | GUEST | flag inventory enforced by `tests/test_c100_runbook_flags.py` |
| 30 | RUN | refuses an existing `manifest.json`, exit 2, before SSH |
| 31 | READ | eight states and triggers against `STATES` |
| 32 | READ | every field `write_manifest` writes |
| 33 | READ | the `complete` expression in `write_manifest` |
| 34 | RUN | synthetic manifest OK; `deadbeef` → `harness_digest_mismatch`; missing digest → `harness_digest_missing`; exit 2 |
| 35 | RUN | nine named checks, `OK 9 checks`, exit 0 |
| 35a | READ | `CLASSIC_OVERLAY_EVENT` shape in the product |
| 35b | RUN | both evidence frames and the master; `Main.qml:43` |
| 35c | READ | `pgrep -x "canopy-classic-"` and the 15-character `comm` |
| 35d | RUN (--dry-run) | `HARNESS_ENV_INVALID: probe_missing=xdg-settings`, exit 3; both flags in the parser |
| 35e | READ | `guest_derive_tiles.py` absent; carried table 731…1186 in the script |
| 35f | READ | verdict shape and refusal sentences against the round |
| 35g | READ | `pending`, `unattributable`, `found`, `unsupported` in `main.cpp` |
| 35h | READ | observer line and `tests/test_c100_window_token_table_parity.py` |
| 35i | READ | `--self-test-settings-entrypoint` modes and output |
| 36 | READ | admissibility list against steps 23, 34 and 40 |
| 37 | RUN | clean bundle exit 0; incomplete exit 3; failed exit 1; MSYS `--json` fails |
| 38 | RUN | four parts, `ran_visual_gate`, no fallback on the visual part |
| 39 | RUN | exit 0/1/3 observed; `2` for a bad path |
| 40 | RUN | gate executed, `said.format` is `canopy.visual-gate.verdict/1`; both tools present |
| 41 | RUN | `cannot_prove` text in the bundle summary |
| 42 | READ | same claim as 41 |
| 43 | READ | popup-loader files present |
| 44 | READ | overlay focus rules unchanged |
| 45 | RUN | `--verify` now fails a stale harness digest |
| 46 | READ | `binary_sha256` / `git_sha` fields |
| 46a | READ | round inputs named |
| 47 | READ | 15-character `comm`, `pkill -x` |
| 48 | READ | `setsid -f` in `start_app_detached` |
| 49 | READ | `wmctrl`/`xdotool` fix unchanged |
| 50 | READ | VT fix unchanged |
| 51 | READ | `--self-check` and the empty-output guard |
| 52 | READ | `1200x750` default window |
| 53 | RUN | `PIN_ON_TRUNK`, `PIN_PATH_OK` |
| 54 | RUN | conflict grep empty (exit 1), `.github/workflows` diff empty |
| 55 | RUN | `git show <sha>:<path>` piped into `sha256sum` equals `sha256sum <path>` |
| 56 | READ | `identity` vs `record.id` in the panel model |
| 57 | READ | negative-control rule |
| 58 | READ | contract-vs-symptom rule |

See [the capture howto](evidence/ACCEPTANCE_HOWTO.md) for the original three
failure modes and the environment-variable form of the capture settings.
