# Acceptance runbook: Canopy Classic in the Plasma guest

One acceptance run is five gates in order: host doctor, VM preflight, launch,
capture, bundle. Every gate has a pass condition that is a tool's exit status or
a named row in its output. A gate that does not pass ends the run; it does not
become a sentence in the report. This document is the procedure, not a claim
that a run passed. Owner visual acceptance remains a separate human step.

Angle-bracket placeholders stand for ids and paths measured during the run.
Nothing else in a command is substituted. A command is host-side unless its
step says **Guest only**; a guest-only command cannot run at the trunk and its
output is not evidence until it is read in the guest that Pass B names.

## 0. The tools this runbook calls

| Gate | Tool | On the trunk at this head |
|---|---|---|
| 0 | `tools/doctor.py` | Yes |
| 1 | `tools/qa/vm_preflight.py` | Yes |
| 2 | `tools/qa/guest_launch.sh` | Yes |
| 3 | `tools/qa/capture_classic_acceptance.sh` | Yes |
| 4 | `tools/qa/acceptance_bundle.py` | Yes |

All five are present at this head. If a later head drops one, that gate is
unavailable: record the capture, name the missing gate, and do not narrate an
unavailable gate as passed.

## 1. Step zero — the host doctor

1. `python tools/doctor.py`

   Expected: a header `Canopy doctor - 13 checks - <repo>` and a final
   `VERDICT:` line. `VERDICT: PASS (...) - environment ready` or a
   `VERDICT: WARN (...)` line is a usable machine; `VERDICT: FAIL` and exit
   `1` stop the run before the VM.
2. `python tools/doctor.py --json > <out>/doctor.json`

   Expected: `<out>/doctor.json` parses and its `"verdict"` value equals the
   table's verdict (`PASS`, `WARN` or `FAIL`).

`--json` is the tool's only flag; it prints the same thirteen checks as the
table. The doctor is read-only — no installs, no network, no VM start, no file
writes — and it exits `1` only when a FAIL row makes work impossible. Read every
WARN row anyway: the exit code is about the machine, not about what this run
needs from it.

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
| `lock` | build lock live, stale, or unknown | A live lock means a build owns the tree: wait, never clear it by hand. A stale one is clearable with the lock tool. This is the host **build** lock, not the app's single-instance lock of step 2c. |
| `vm-key` | no key at `~/.ssh/canopy_plasma6_ed25519` | **Not tolerable**: gate 1 cannot SSH, so the run stops here. |
| `vm` | VBoxManage missing, or the VM not registered | **Not tolerable**: gate 1 fails. |
| `elevated` | shell is not elevated | Tolerable: `powercfg`, `schtasks` and WSL setup need elevation; starting a registered VM and capturing from it do not. |

3. A FAIL row stops the run before the VM is touched. A WARN marked not
   tolerable above also stops it, even though the doctor exits `0`.

   Command: step 1. Expected: any row with `FAIL` in the `STAT` column, or a
   `WARN` row named not tolerable above, ends the run here.
4. `CANOPY_SSH_KEY`, `CANOPY_VM_NAME`, `CANOPY_VBOXMANAGE`,
   `CANOPY_BUILD_LOCK` and `CANOPY_UCRT64_BIN` override what the doctor looks
   at. Set them deliberately, or not at all — a run that redirects the doctor is
   no longer auditing the environment the rest of the procedure uses.

   Command: `CANOPY_SSH_KEY=<key> python tools/doctor.py`. Expected: the `key`
   row's detail names `<key>`, not the default.

## 2. Step one — the VM preflight

5. `python tools/qa/vm_preflight.py --vm-name Canopy-Test-Plasma6 --ssh-port 2223 --key "$HOME/.ssh/canopy_plasma6_ed25519"`

   Expected: `VM PREFLIGHT (read-only)  VM=Canopy-Test-Plasma6
   target=canopy@127.0.0.1:2223`, one row per check, and a final
   `VERDICT` line: `WARNINGS  pass=<n> warn=<n> fail=0 skipped=<n>` on the
   powered-off pass (step 6), `READY  pass=<n> warn=0 fail=0 skipped=0` on Pass
   B (step 8) or `WARNINGS` whose only WARN is step 10's stale lock. Exit `1`
   means at least one `FAIL` row.

   Flags: `--json`, `--vm-name`, `--vboxmanage`, `--ssh-host`, `--ssh-port`,
   `--ssh-user`, `--key`, `--ssh-timeout`, `--command-timeout`,
   `--host-disk-path`, `--min-free-gb`, `--guest-min-free-gb`,
   `--no-enforce-key-permissions`. The last one only matters on a host whose
   SSH client checks POSIX modes; on Windows the tool already skips the `0600`
   rule.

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
   | `key` | `<key> mode 0600 (<n> bytes)` — on this host also `; Windows mode not enforced` |
   | `disk_host` | at least 10.0 GiB free on the host disk path |

   A powered-off VM cannot produce a `vm` PASS, so on this pass the row is a
   WARN, `registered, state=poweroff` (or `saved`), and that WARN is tolerable
   here and only here: starting it is the next step. An `aborted` or
   `gurumeditation` state is a FAIL and needs repair before a run.

   Expected on this pass: every `ssh`, `session`, `screen`, `session_type`,
   `lock` and `disk_guest` row reads `SKIPPED`, `vm` reads `WARN`, and the
   verdict is `WARNINGS`; a `READY` verdict here means the guest rows were not
   actually skipped and Pass A is not evidence.

7. Start the VM the way this guest is configured to start:
   `"C:/Program Files/Oracle/VirtualBox/VBoxManage.exe" startvm Canopy-Test-Plasma6`

   Expected: `Waiting for VM "Canopy-Test-Plasma6" to power on...` and
   `VM "Canopy-Test-Plasma6" has been successfully started.`

### Pass B — after it answers

8. Run the preflight again, adding `--json > <out>/preflight.json` when the run
   must produce evidence. Pass A's host rows must still hold; now the guest
   rows are read.

   Expected: `VERDICT  READY  pass=<n> warn=0 fail=0 skipped=0`, or
   `WARNINGS` whose only WARN is step 10's stale lock; any other WARN is not
   ready by itself (step 11).

The rows that **must be PASS before continuing**:

| Row | PASS means | WARN tolerable? |
|---|---|---|
| `vboxmanage` | `VirtualBox <version>` | no |
| `vm` | `registered, state=running` | no — on this pass a powered-off VM skips every guest row |
| `nat` | `tcp <ip>:2223 -> guest <ip>:<port> (<rule name>)` | no |
| `key` | `<key> mode 0600 (<n> bytes)` | no |
| `ssh` | `canopy@127.0.0.1:2223 answered 'true'` | no |
| `session` | `session <id> on <seat> (<tty>)` — a graphical logind session for `canopy` | no |
| `screen` | `unlocked, active` (`LockedHint=no`, `Active=yes`) | no — a locked screen captures the lock screen for all eight states |
| `session_type` | `XDG_SESSION_TYPE=x11` (optionally ` desktop=<name>`) | no — both WARN forms are the black-frame case, see step 25 |
| `lock` | `no canopy lock file` | **yes, for one form only** — step 10 |
| `disk_guest` | `>= 3.0 GiB free on /home/canopy` | no |
| `disk_host` | `>= 10.0 GiB free on <path>` | no |

9. The four rows this run actually stands on are `session`, `screen`,
   `session_type` and `disk_guest`. A run that continues past a WARN in any of
   them is not evidence of anything: the frames will be of the lock screen, of a
   Wayland session that renders black, or truncated by a full disk.

   Command: step 8. Expected: `session <id> on <seat> (<tty>)`,
   `unlocked, active`, `XDG_SESSION_TYPE=x11` and
   `<n.n> GiB free on /home/canopy (min 3.0 GiB)`.

10. **The one WARN-tolerable row is `lock` in the form `stale lock <path> (no
    canopy process); remove before launch`.** It is tolerable only because step
    2c removes that file behind two independent process probes and refuses if
    either one matches. The other `lock` outcomes are not tolerable: a live
    process holding the lock (`FAIL`) means an app is already up and the capture
    would photograph it instead of yours; `canopy process running without a lock
    file` is the same situation with the file missing; a probe timeout is not a
    pass — re-run the preflight.

    Command: step 8. Expected: `no canopy lock file`, or exactly `stale lock
    <path> (no canopy process); remove before launch`.

11. Do not read `WARNINGS` as ready. The verdict only separates `BLOCKED` from
    not-`BLOCKED`; steps 8–10 decide whether the run may continue.

    Command: step 8. Expected: `VERDICT  READY  ... fail=0`; a `WARNINGS`
    verdict is acceptable only when its only WARN is step 10's stale lock.

## 3. Step two — the launch

### 3a. Build at an exact commit

**Guest only** — steps 12–16 run in the guest shell on `/home/canopy`.

12. `git -C /home/canopy/canopy-build-src fetch origin integration/canopy-plasma6-20261127`

    Expected: `From <url>` with a branch line, or no output when the remote
    ref is already current; either way step 13 must resolve the commit.
13. `git -C /home/canopy/canopy-build-src checkout <full-sha>`

    Expected: `HEAD is now at <short-sha> <subject>` (detached), or
    `Already on '<branch>'` when the same commit is already checked out.
14. Record the commit: `git -C /home/canopy/canopy-build-src rev-parse HEAD`

    Expected: one 40-hex line equal to `<full-sha>`.
15. Build on the one vCPU: `cd /home/canopy/canopy-build-src && cmake --build build -j 2`

    Expected: `[100%] Built target canopy-classic-spike` and exit `0`.
16. Record the binary: `sha256sum build/canopy-classic-spike`

    Expected: `<64-hex>  build/canopy-classic-spike`.

The manifest and the bundle both name this SHA and this digest; a run that
cannot state either has nothing to compare against.

### 3b. Session, VT, unlock, inhibitor

**Guest only** — steps 17–22 run in the guest shell.

17. Switch to the Plasma VT: `sudo -n chvt 1`

    Expected: no output, exit `0`.
18. Prove the console is on it: `sudo -n fgconsole` must print `1`.

    Expected: `1`.
19. Unlock: `sudo -n loginctl unlock-sessions`

    Expected: no output, exit `0`.
20. Drop the greeter: `pkill -x kscreenlocker_greet`

    Expected: no output; exit `1` means no greeter was running, which is also
    acceptable.
21. Confirm the graphical session is active and unlocked:
    `loginctl show-session <id> -p Type -p Active -p LockedHint` must report
    `x11`, `yes`, `no`.

    Expected, in order: `Type=x11`, `Active=yes`, `LockedHint=no`.
22. Hold an idle inhibitor for the run, in a second guest shell:
    `sudo -n systemd-inhibit --what=idle:sleep --why="canopy acceptance capture" --mode=block sleep 1800`

    Expected: no output and the shell stays blocked until the timeout; any
    output is an error. Do not put this command in the same shell as step 23.

### 3c. Launch through the one script

23. `bash tools/qa/guest_launch.sh --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519" --binary /home/canopy/canopy-build-src/build/canopy-classic-spike --lock-path /home/canopy/.cache/canopy/canopy-classic.lock --log-path /home/canopy/canopy-launch.log --screenshot-path /home/canopy/launch-frame.png`

    Flags and defaults: `--ssh-host` (`127.0.0.1`), `--ssh-port` (`2223`),
    `--ssh-key` (`/home/canopy/.ssh/id_ed25519`), `--ssh-user` (`canopy`),
    `--connect-timeout` (`5`), `--guest-home` (`/home/canopy`), `--display`
    (`:0`), `--binary` (`/home/canopy/canopy-native/build/canopy-classic-spike`),
    `--process-pattern` (`canopy-classic-spike`), `--lock-path`
    (`/home/canopy/.cache/canopy/canopy-classic.lock`), `--log-path`
    (`/home/canopy/canopy-launch.log`), `--ready-marker`
    (`CANOPY_CLASSIC_WINDOW_READY`), `--ready-timeout` (`45`),
    `--screenshot-path` (`/home/canopy/canopy-launch-frame.png`), `--help`.

    Every guest path the script writes or removes must sit under `--guest-home`;
    it validates the binary, lock, log and frame before the first step, so a
    mistyped path fails at configuration time instead of deleting something
    outside the home directory. The key default is a Linux host path, so on this
    Windows host `--ssh-key` is always passed.

    The sequence is fixed and there is no alternate path: guest reachable,
    stale lock, detached start, ready gate, one frame.

    Expected on success: `READY marker=<text> window=mapped pid=<pid>`,
    `FRAME path=<path> sha256=<digest>` and
    `LAUNCH_OK pid=<pid> frame=<path>`, exit `0`. A `TIMEOUT` or
    `CAPTURE_REFUSED` line ends the run at that step.

#### The stale-lock rule

24. **Guest only:** `STEP 2/5 clear-stale-lock` reads the pid out of the lock
    file and removes the file **only when two probes both say no process
    matches**: no `/proc/<pid>` directory, and no `pgrep -f -- <process-pattern>`
    match. A lock whose pid is live stops the run with `single-instance lock is
    held by live pid <pid>; refusing to clear it`; a lock with no readable pid
    stops it with `single-instance lock is malformed (no pid)`. When it does
    clear, it removes `<lock>` and `<lock>.guard` and prints
    `LOCK=cleared stale_pid=<pid> path=<lock>`. There is no `rm` in this runbook
    for that file, and no `pkill -f` on a remote command line either — both are
    how a run kills its own session.

    Command: step 23. Expected: `LOCK=cleared stale_pid=<pid> path=<lock>` or
    `LOCK=absent path=<lock>`, or the named refusal line above; any other lock
    output stops the run.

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

    **Guest only**, after the launch, on the pid step 23 printed:

    `tr '\0' '\n' < /proc/<pid>/environ | grep -E '^(QT_QPA_PLATFORM|XDG_SESSION_TYPE|DISPLAY)='`

    Expected, in any order: `QT_QPA_PLATFORM=xcb`, `XDG_SESSION_TYPE=x11`,
    `DISPLAY=:0`.

#### The ready marker

26. `STEP 4/5 wait-ready` requires **both** conditions inside `--ready-timeout`:
    the log contains the ready marker (`CANOPY_CLASSIC_WINDOW_READY` by
    default), and **Guest only** `xdotool search --onlyvisible --pid <pid>`
    finds a mapped window owned by the process the script started. A marker
    alone has already been recorded for a window that never mapped, so a marker
    alone is not enough here. On success it prints
    `READY marker=<text> window=mapped pid=<pid>`; on timeout it prints
    `TIMEOUT reason=ready_not_seen marker=<text> timeout=<n>s window_mapped=<0|1> pid=<pid>`,
    the last twenty log lines, and exits `5`. The app log is truncated before
    the launch, so a marker from an earlier run cannot satisfy this wait.

    Command: step 23. Expected: `READY marker=CANOPY_CLASSIC_WINDOW_READY
    window=mapped pid=<pid>`; the timeout line is a failed gate, not a retry
    signal.

27. `STEP 5/5 capture-frame` refuses by name when either condition was not seen:
    `CAPTURE_REFUSED reason=ready_marker_absent` or
    `CAPTURE_REFUSED reason=window_not_mapped`, both exiting `6`. On success it
    prints `FRAME path=<path> sha256=<digest>` and
    `LAUNCH_OK pid=<pid> frame=<path>`. Exit codes: `0` frame captured, `2`
    configuration error (including a lock held by a live process — the header
    names a separate `4` for that case, but that path exits through the same
    `die`), `3` guest unreachable, `5` ready timeout, `6` capture refused. The
    script does not preflight ImageMagick's `import`; a guest without it fails
    at `5/5` with `frame capture failed`.

    Command: step 23. Expected: `FRAME path=<path> sha256=<digest>` then
    `LAUNCH_OK pid=<pid> frame=<path>`, exit `0`.

28. This smoke frame is a gate, not the evidence: it proves the app maps in the
    named session under the marker rule. The eight states are step three.

    Command: step 23. Expected: `LAUNCH_OK pid=<pid> frame=<path>`; the frame
    file exists at that path with the printed digest.

## 4. Step three — capture

29. `bash tools/qa/capture_classic_acceptance.sh --ssh-host 127.0.0.1 --ssh-port 2223 --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519" --vboxmanage "C:/Program Files/Oracle/VirtualBox/VBoxManage.exe" --vm-name Canopy-Test-Plasma6 --out-dir <out> --workdir /home/canopy/canopy-build-src --enable-system-apps --settle 3`

    Flags: `--ssh-host`, `--ssh-port`, `--ssh-key`, `--ssh-user`,
    `--vboxmanage`, `--vm-name`, `--out-dir`, `--workdir`, `--binary`, `--vt`,
    `--build-lock`, `--known-hosts`, `--settle`, `--window-timeout`,
    `--enable-system-apps`, `--verify`, `--manifest`, `--self-check`. Each
    required setting also has an environment variable (`CANOPY_SSH_HOST`,
    `CANOPY_SSH_PORT`, `CANOPY_SSH_KEY`, `CANOPY_VBOXMANAGE`, `CANOPY_VM_NAME`,
    `CANOPY_OUT_DIR`, `CANOPY_GUEST_WORKDIR`). `--enable-system-apps` is what
    makes the Files footer and the dock intents real; a run without it is
    evidence of the opt-out path only.

    Expected on success: eight `captured <state> (<trigger>)` lines and
    `captured 8/8 states; manifest <out>/manifest.json`, exit `0`.

30. The output directory must not already hold a run: the script dies if
    `<out>/manifest.json` exists. A second run needs a second directory, not a
    second attempt in the first.

    Expected when it refuses: `acceptance: error: output directory already
    holds a run (manifest.json): <out>`, exit `2`.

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

    Command: step 29. Expected: one `captured <state> (<trigger>)` line for
    each row above, in this order, then `captured 8/8 states`.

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

    Command: `python -m json.tool <out>/manifest.json`. Expected: valid JSON
    with `"state_count": 8`, eight entries under `"states"`, and a non-empty
    `"git_sha"` and `"binary_sha256"`.

33. `complete` is true only when the process exited `0` **and** the captured
    state count equals the eight declared states. `state_count: 0` means no
    frame was captured, whatever the screenshots directory contains.

    Command: `python -m json.tool <out>/manifest.json`. Expected:
    `"complete": true` and `"state_count": 8`; `"complete": false` is not a
    partial pass.

34. Verify without a guest:
    `bash tools/qa/capture_classic_acceptance.sh --verify --manifest <out>/manifest.json`.
    It re-hashes every screenshot the manifest names and fails by name on
    `manifest_missing`, `manifest_empty`, `state_count_mismatch`,
    `manifest_state_incomplete`, `screenshot_path_unsafe`, `screenshot_missing`,
    `screenshot_size_mismatch`, `screenshot_sha256_mismatch`,
    `screenshot_dimension_mismatch` and `screenshot_not_png`. It never reaches
    the guest, SSH or the VM.

    Expected: `acceptance: verify: OK manifest=<out>/manifest.json states=8`.

35. Check the harness itself before trusting it:
    `bash tools/qa/capture_classic_acceptance.sh --self-check`. It proves the
    dispatch table covers every `cmd_*` verb, that an unknown verb exits `2`,
    that an empty success is rejected, and that a menu state with no measured
    button fails by name (`reason=button_unmeasured`) rather than clicking a
    guess. Host-only: no SSH, no VM.

    Expected: nine `self-check: PASS ...` lines and
    `acceptance: self-check: OK 9 checks (no guest, no VM)`.

### The rule that makes a frame evidence

36. **The overlay's own open event, not the readiness marker, makes an overlay
    frame evidence — and only two overlays emit one.** The app writes this line
    when the QML overlay stack opens an overlay that declares
    `overlayStackEvent`:

        CLASSIC_OVERLAY_EVENT open overlay=<id> target= rank=<rank>

    This is the exact grep, host-side after the capture has copied the guest
    log to `<out>/run.log` (the prompt does not reach the guest):

        grep -nE '^CLASSIC_OVERLAY_EVENT open overlay=(quick_controls target= rank= 3|settings target= rank= 4)$' <out>/run.log

    Expected on a clean eight-state run: two lines, in capture order (line
    numbers are the only variable part):

        101:CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4
        117:CLASSIC_OVERLAY_EVENT open overlay=quick_controls target= rank= 3

    A repeated open for a panel adds a line; the last open before that state's
    frame governs. A missing line, a rank that does not belong to the id, or an
    `open` immediately followed by `close overlay=<same id> target=peer` before
    the state's screenshot means that panel was not open when it was
    photographed.

    **The other two states have no overlay event.** `LauncherOverlay.qml` and
    `NotificationCenter.qml` do not declare `overlayStackEvent`;
    `applyClassicOverlayOrder` connects only items that do. There is no line
    naming `overlay=launcher`, `overlay=notifications` or an
    `overlay=notifications` close, and waiting for one is a wasted cycle. Their
    absence is not a pass: those frames stand only on the operator's visual
    reading and the manifest state entry. This is a logging gap in the product,
    named here so it is not rediscovered as a mystery.

    **The readiness marker is not this marker.** `CANOPY_CLASSIC_WINDOW_READY`
    is emitted once by `main.cpp` after the root window is visible and before
    the overlay order is wired. It is present in every log whether or not any
    overlay ever opens; a run can carry the marker and no panel, which is the
    failure this step exists to catch. It names no overlay and carries no rank,
    so it cannot tell `settings` from `quick_controls`, and it cannot tell an
    open from a close.

    A capture is admissible only when all of these hold for the same run:

    - step 2c printed `READY marker=CANOPY_CLASSIC_WINDOW_READY window=mapped pid=<pid>` and `LAUNCH_OK` for the binary whose `sha256sum` is in the manifest;
    - the run log carries exactly one `CANOPY_CLASSIC_WINDOW_READY` line (zero is `window_ready_marker_missing`, two is `window_ready_marker_duplicated`, and either one is `failed`), plus both overlay `open` lines above;
    - `<out>/manifest.json` says `complete: true` with `state_count: 8`;
    - `--verify` printed `verify: OK manifest=<path> states=8`.

    A frame that satisfies the digests but not its state's overlay event is a
    picture of something, and the run says so instead of filing it.

## 5. Step four — the bundle

37. `python tools/qa/acceptance_bundle.py --manifest-dir <out> --startup-log <out>/run.log --before <before.png> --after <after.png> --build-sha <full-sha> --json <out>/bundle.json`

    Flags: `--manifest-dir`, `--startup-log`, `--before`, `--after`,
    `--visual-verdict`, `--build-sha`, `--json`. Every input is optional and
    named; nothing is inferred from what happens to be on disk.

    Expected on a clean run: `ACCEPTANCE BUNDLE: CLEAN`, four part lines,
    `coverage: 4 of 4 parts present, 4 clean`, exit `0`. A `3` exit is
    `INCOMPLETE`; a `1` is `FAILED`.

38. The bundle assembles four parts — `capture_manifest`, `startup_log`,
    `visual_pair`, `build_sha` — and for each one records what the producing
    tool said plus the SHA-256 of the bytes it read. A part it cannot judge is
    `unverified`, never `clean`: equal PNG digests are clean by byte identity,
    differing digests without a visual verdict are `unverified`. A producing
    tool that says `warnings`, `REGRESSED` or `REFUSED` is recorded as `failed`
    with its own verdict preserved, because none of those is a clean result.

    Command: step 37. Expected: one part line each for `capture_manifest`,
    `startup_log`, `visual_pair` and `build_sha`, then the `coverage:` line.

39. **A missing part makes the run incomplete, not passing.** An absent
    artefact gets `status: missing`, its name goes into the top-level `missing`
    array, and its verdict is `null` — nothing is synthesised for it. The
    overall verdict is `failed` if any present part is not clean, `incomplete`
    if anything is missing or unverified, and `clean` only when all four parts
    are present and clean. `failed` outranks `incomplete`: a proven failure is
    not softened by a second absent part. Exit codes: `0` clean, `1` failed,
    `3` incomplete, `2` usage or IO error — a run that treats `3` as success has
    turned four attempted parts into a claim of four verified behaviours.

    Command: step 37. Expected: `ACCEPTANCE BUNDLE: INCOMPLETE`, a
    `missing:` line naming each absent part, and exit `3` (or `1` for a
    present-but-failed part).

40. `--startup-log` accepts the captured log or a pre-produced
    `canopy.startup-report` JSON; the log is parsed in-process with the marker
    and finding rules, so the marker requirement above does not depend on the
    standalone startup-report tool being on the path. Likewise `--visual-verdict`
    accepts a `canopy.visual-gate.verdict/1` document without importing the
    standalone visual-gate tool. Each part's `fallback` field says when it was
    not produced by its own tool.

    Command: step 37, then `python -m json.tool <out>/bundle.json`. Expected:
    the part's `fallback.method` value names the in-process parser when the
    standalone tool did not produce it.

## 6. What a green run does not prove

41. The bundle carries this list as `cannot_prove`, the same on every run, and
    echoes the short form in its human summary. It is not a disclaimer to be
    dropped from a report:

    - **bytes were not altered after hashing** — the record compares recorded digests, not the chain that produced them;
    - **the frame shows the claimed state** — a correct render of the wrong window, overlay or scroll position is still a valid PNG;
    - **the guest provenance of the run** — a manifest or log can name a VM without proof the process ran there;
    - **a human looked at it** — no part of this record is owner visual acceptance.

    Command: step 37. Expected: the summary ends with `cannot prove: ` followed
    by those four short forms; `<out>/bundle.json` carries the same list under
    `cannot_prove`.

42. A green manifest, a `clean` bundle and a green run are the same claim: the
    bytes on disk match the recorded digests, for the states that were
    attempted, for the build that was named. The frame itself, the provenance of
    the guest and the owner's judgement are separate evidence.

    Command: step 37. Expected: `ACCEPTANCE BUNDLE: CLEAN` and exit `0`; that
    line is the whole claim, not owner acceptance.

### Reading a green run

A green line is only as strong as what it compared. Two kinds appear in this
procedure, and they are not interchangeable.

**A consistency check** re-reads bytes and compares them to a record made from
the same tree. It proves two files agree; it does not prove the product ran.

- `python tools/check_foundation.py` → `PASS: foundation files, tagline, and local Markdown links`: required files and links compared to each other.
- `python -m unittest tests.test_c100_runbook_flags` → `RUNBOOK-FLAGS ... missing_in_tool=0 ... undocumented=0`: runbook `--flag` claims compared to the tools' parsers.
- `bash tools/qa/capture_classic_acceptance.sh --self-check` → `acceptance: self-check: OK 9 checks (no guest, no VM)`: dispatch table and coordinate derivation compared to a stub.
- `bash tools/qa/capture_classic_acceptance.sh --verify --manifest <out>/manifest.json` → `acceptance: verify: OK manifest=<path> states=8`: each screenshot compared to the digest the manifest recorded for it.
- `python tools/qa/acceptance_bundle.py ...` → `ACCEPTANCE BUNDLE: CLEAN`: four parts compared to their own recorded verdicts and digests.

**A product exercise** comes from a process that ran the built binary and names
what it observed. Only these lines can support "the product did this":

- step 23 `guest_launch.sh` → `READY marker=CANOPY_CLASSIC_WINDOW_READY window=mapped pid=<pid>`: the named pid mapped a window.
- step 29 capture → `captured 8/8 states; manifest <out>/manifest.json`: the capture loop drove eight triggers and wrote eight frames.
- step 36 grep → `CLASSIC_OVERLAY_EVENT open overlay=settings target= rank= 4`: the QML stack opened Settings at rank 4.

The rule: **a green that re-reads files is not evidence that the product was
exercised.** `verify: OK` re-hashes the screenshots against the manifest the
same run wrote; `ACCEPTANCE BUNDLE: CLEAN` with equal before/after PNG digests
is byte identity, not a rendered change; `--self-check` never starts the app;
`check_foundation.py` never opens a panel. Report those as consistency checks.
A green counts as exercise only when the line names a pid, a mapped window or an
overlay event from the binary whose digest is in the manifest — and even then it
proves the event, not that the frame's pixels show it. The pixels remain the
operator's reading.

## 7. When to repeat a run

43. Repeat after any change to the popup loader (`ShellMenuBar.qml`,
    `menusLoader`, `ShellMenuPopupSet.qml`): the menu states depend on the popup
    opening at the measured button.

    `git -C <repo> log --oneline <build-sha>..origin/integration/canopy-plasma6-20261127 -- prototype/classic/ShellMenuBar.qml prototype/classic/ShellMenuPopupSet.qml`

    Expected: no output (no popup change) or one line per change (repeat the
    run). Exit `128` means `<build-sha>` is not in this repository.
44. Repeat after any change to the overlay focus rules (launcher, settings,
    quick controls, notification centre): the Escape and stacking states depend
    on which overlay holds focus.

    `git -C <repo> log --oneline <build-sha>..origin/integration/canopy-plasma6-20261127 -- prototype/classic/LauncherOverlay.qml prototype/classic/SettingsPanel.qml prototype/classic/QuickControlsOverlay.qml prototype/classic/NotificationCenter.qml prototype/classic/main.cpp`

    Expected: no output (no overlay change) or one line per change (repeat).
45. Repeat after any change to `tools/qa/capture_classic_acceptance.sh`,
    `tools/qa/guest_launch.sh` or either contract test: the manifest names the
    capture script digest, so an old capture no longer describes the current
    harness, and a launch that skipped the marker rule is not the current
    launch.

    `sha256sum tools/qa/capture_classic_acceptance.sh`

    Expected: `<64-hex>  tools/qa/capture_classic_acceptance.sh`, equal to
    `capture_script_sha256` in `<out>/manifest.json`. A different digest means
    the capture predates the harness (repeat).
46. Repeat after any change to the pinned package or the binary pin: the
    manifest `binary_sha256` and `git_sha` must match the package under test.

    **Guest only:** `git -C /home/canopy/canopy-build-src rev-parse HEAD` and
    `sha256sum /home/canopy/canopy-build-src/build/canopy-classic-spike`.

    Expected: the 40-hex SHA equals manifest `git_sha`; the 64-hex digest equals
    manifest `binary_sha256`. Either mismatch means the manifest describes a
    different binary (repeat).

## 8. The traps that still exist

47. **Two instances keep running after the kill that was meant to stop them.**
    Symptom: `pkill -x "canopy-classic-spike"` exits `1`, both instances keep
    running, and the next screenshot is answered by the other instance. Cause:
    Linux stores `comm` in 15 bytes, so the
    process name is `canopy-classic-` (15 characters), never the full
    `canopy-classic-spike`; `pkill -x` matches the truncated name exactly.
    Fix (**guest only**): `pgrep -x "canopy-classic-"` prints one pid per line
    (expected `4242`; two lines for two instances), then
    `kill $(pgrep -x "canopy-classic-")` (expected no output), then
    `pgrep -x "canopy-classic-"; echo "remaining=$?"` (expected
    `remaining=1` and no pid line).
48. **The SSH command returns `255` and the target is still alive.** Symptom:
    the remote command exits `255` with no output, or the connection drops
    mid-command, and the process you meant to kill keeps running. Cause:
    `pkill -f` sees the pattern in the remote `bash -c` argv, so it matches that
    shell's own command line and kills its parent along with the target. Fix: do
    not put the pattern in the remote command line; use trap 47's `pgrep -x` +
    `kill`, or upload a helper whose argv does not contain the pattern and run
    `pkill -f` there. Safe check (**guest only**):
    `ssh ... 'pgrep -x "canopy-classic-" | wc -l'` expected `1` or `2`;
    `ssh ... 'pkill -x "canopy-classic-"'; echo "exit=$?"` expected `exit=0`
    when a match existed.
49. **The second menu click opens the wrong menu.** Symptom:
    `03-menu-second` opens the File menu or nothing, while the manifest shows
    the same `click_x` and `click_y` as `02-menu-first`; moving the window or
    changing scale shifts every target. Cause: screenshot pixel coordinates are
    absolute for one frame, not window-relative, and they do not survive the
    next screenshot. Fix (**guest only**): re-measure in the state that clicks —
    `xdotool getwindowgeometry --shell <window>` expected
    `WINDOW=<id> X=<x> Y=<y> WIDTH=1200 HEIGHT=750`, then click the centre of
    the current AT-SPI rectangle; keep `"click_source": "measured"` in the
    manifest. Equal `click_x` across two states with any other source is not
    evidence.
50. **The pin names a file the commit does not contain.** Symptom:
    `manifest.json` or the bundle carries `git_sha=df9edb83...`, and
    `git show df9edb83...:prototype/classic/main.cpp` answers `fatal: path
    'prototype/classic/main.cpp' does not exist in 'df9edb83...'`; the SHA is
    not an ancestor of the trunk. Cause: the pin was read in a feature worktree
    before the branch was rebased or merged, so it names a tree only that branch
    had. Fix (host, at the trunk):
    `git merge-base --is-ancestor <pinned-sha> origin/integration/canopy-plasma6-20261127 && echo "PIN_ON_TRUNK sha=<pinned-sha>"`
    expected `PIN_ON_TRUNK sha=<pinned-sha>`; then
    `git cat-file -e <pinned-sha>:prototype/classic/main.cpp && echo "PIN_PATH_OK sha=<pinned-sha> path=prototype/classic/main.cpp"`
    expected `PIN_PATH_OK sha=<pinned-sha> path=prototype/classic/main.cpp`.
    Either command printing nothing (exit `1`) means the pin is unusable.
51. **The Actions run is red before any job starts.** Symptom: the run opens
    with no job and no step log within seconds, and the annotation reads
    `Invalid workflow file`; there is no failing step to read. Cause: the YAML
    did not parse — a conflict marker, a bad key or a tab — so GitHub never
    created the job. Fix (host, at the trunk):
    `git grep -nE '^(<<<<<<<|=======|>>>>>>>)' -- .github/workflows` expected
    no output and exit `1` (exit `1` means no marker, not failure). If that is
    clean, `git diff --stat origin/integration/canopy-plasma6-20261127 --
    .github/workflows` expected no output; any line means the workflow that ran
    is not the trunk's. Re-run only after the file at the named commit parses.
52. **A document changes between two reads.** Symptom: the same path gives
    different line counts or hashes, a sentence quoted from line 40 is gone on
    the next command, and a line number in the report points at different text.
    Cause: another worktree, checkout or generator wrote the path between reads;
    a live working-tree file is not a stable object. Fix (host, at the trunk):
    read one blob and hash that stream —
    `git show <full-sha>:docs/ACCEPTANCE_RUNBOOK.md | sha256sum` expected one
    64-hex digest. Quote line numbers from
    `git show <full-sha>:docs/ACCEPTANCE_RUNBOOK.md | nl -ba` and record the
    digest beside them. `sha256sum docs/ACCEPTANCE_RUNBOOK.md` must print the
    same digest; a different digest means the working file is not the blob you
    quoted.
53. **The row stays after dismiss returns `false`.** Symptom: the panel shows
    one notification, `dismiss(identity)` returns `false`, and the row remains;
    or a report counts two notifications where the frame shows one. Cause:
    `record.id` (1–64 characters, from the host event) and `row.identity` (64
    hex, minted by the panel model) are different keys; dismissal and read-state
    use the latter. Fix: compare and dismiss by the 64-hex `identity` from
    `panelRows`, never by `record.id`, and say which one a log line names. A row
    with `dismiss_available: false` has no identity and cannot be dismissed;
    that is the model refusing, not a failed click.
54. **The test is green after the feature is gone.** Symptom: the test stays
    green when the feature is reverted, when the function returns `None`, or
    when the fixture is empty; coverage rises and nothing is protected. Cause:
    the assertion accepts both outcomes, the test asserts on a mock instead of
    the real return, or the loop body never runs because the fixture list is
    empty. Fix: add the negative control to the test — feed the violating input
    and assert the exact refusal token — then run
    `python -m unittest <module> -v` on the reverted tree, expected
    `FAILED (failures=1)` for the control and `OK` only on the fixed tree. A
    test with no input that makes it fail is not a test.
55. **The suite goes red when the bug is fixed.** Symptom: the fix cannot land
    because a test now fails; the change is reverted "to keep CI green", or the
    test is skipped. Cause: the assertion encodes the observed defect — the
    truncated name, the duplicated row, the missing marker — as the contract.
    Fix: assert the contract instead of the symptom:
    `pgrep -x "canopy-classic-"` returns the pids, not zero; one notification
    yields one row. Run it on the fixed tree expected `OK`, and on the commit
    before the fix expected `FAILED`, and name the guarded bug in the test
    docstring.
56. **The app disappears when the SSH shell exits.** Symptom: no process, no
    window, and the log ends where the SSH command returned. Cause: the app is
    a child of the SSH shell without `setsid`, so it receives `SIGHUP` when the
    shell exits. Fix: use step 23's `bash tools/qa/guest_launch.sh ...`, which
    prints `STEP 3/5 start-detached ... platform=xcb` and expected
    `LAUNCH_OK pid=<pid> frame=<path>`; a hand-written launch without
    `setsid -f` is not this procedure.
57. **The frame is one title-bar strip high.** Symptom: the window exists in
    `wmctrl -lG` and `xdotool` reports a sane id, but the frame is one bar high.
    Cause: the window manager still has the shaded hint set from an earlier
    state. Fix (**guest only**): `wmctrl -i -r <id> -b remove,shaded` then
    `xdotool windowsize <id> 1200 750`; expected `wmctrl -lG | grep <id>` to
    show `<id>` with height `750`.
58. **The frame shows the login screen.** Symptom: the frame is the SDDM
    greeter with a clock, while `xdotool` can still drive the app on `:0`.
    Cause: the console is parked on a different virtual terminal after a
    relogin or a lock. Fix (**guest only**): `sudo -n chvt 1`, confirm
    `sudo -n fgconsole` prints `1`, and check `pgrep -a plasmashell` prints the
    Plasma shell process.
59. **Every SSH action exits `0` and prints nothing.** Symptom: the run dies at
    `guest inspect failed:` and the manifest reports `complete: false`,
    `exit_code: 2`, `state_count: 0`, while each individual SSH call looked
    successful. Cause: the uploaded helper's dispatch table has no arm for the
    verb, so the empty function returns success. Fix:
    `bash tools/qa/capture_classic_acceptance.sh --self-check`, expected
    `acceptance: self-check: OK 9 checks (no guest, no VM)`; repair the
    dispatcher before capturing.

See [the capture howto](evidence/ACCEPTANCE_HOWTO.md) for the original three
failure modes and the environment-variable form of the capture settings.
