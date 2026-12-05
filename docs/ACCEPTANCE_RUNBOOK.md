# Acceptance runbook: Canopy Classic in the Plasma guest

One acceptance run is five gates in order: host doctor, VM preflight, launch,
capture, bundle. Every gate has a pass condition that is a tool's exit status or
a named row in its output. A gate that does not pass ends the run; it does not
become a sentence in the report. This document is the procedure, not a claim
that a run passed. Owner visual acceptance remains a separate human step.

Angle-bracket placeholders stand for ids and paths measured during the run.
Nothing else in a command is substituted.

## 0. The tools this runbook calls

| Gate | Tool | On the trunk at this head |
|---|---|---|
| 0 | `tools/doctor.py` | **No — PR #903** |
| 1 | `tools/qa/vm_preflight.py` | Yes (landed with PR #907) |
| 2 | `tools/qa/guest_launch.sh` | **No — PR #920** |
| 3 | `tools/qa/capture_classic_acceptance.sh` | Yes |
| 4 | `tools/qa/acceptance_bundle.py` | **No — PR #910** |

A run that cannot execute gate 0, 2 or 4 is not an acceptance run under this
procedure. Record the capture, say which gate was unavailable and name the pull
request; do not narrate an unavailable gate as passed.

## 1. Step zero — the host doctor

1. `python tools/doctor.py`
2. `python tools/doctor.py --json > <out>/doctor.json`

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
4. `CANOPY_SSH_KEY`, `CANOPY_VM_NAME`, `CANOPY_VBOXMANAGE`,
   `CANOPY_BUILD_LOCK` and `CANOPY_UCRT64_BIN` override what the doctor looks
   at. Set them deliberately, or not at all — a run that redirects the doctor is
   no longer auditing the environment the rest of the procedure uses.

## 2. Step one — the VM preflight

5. `python tools/qa/vm_preflight.py --vm-name Canopy-Test-Plasma6 --ssh-port 2223 --key "$HOME/.ssh/canopy_plasma6_ed25519"`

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

7. Start the VM the way this guest is configured to start:
   `"C:/Program Files/Oracle/VirtualBox/VBoxManage.exe" startvm Canopy-Test-Plasma6`

### Pass B — after it answers

8. Run the preflight again, adding `--json > <out>/preflight.json` when the run
   must produce evidence. Pass A's host rows must still hold; now the guest
   rows are read.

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

10. **The one WARN-tolerable row is `lock` in the form `stale lock <path> (no
    canopy process); remove before launch`.** It is tolerable only because step
    2c removes that file behind two independent process probes and refuses if
    either one matches. The other `lock` outcomes are not tolerable: a live
    process holding the lock (`FAIL`) means an app is already up and the capture
    would photograph it instead of yours; `canopy process running without a lock
    file` is the same situation with the file missing; a probe timeout is not a
    pass — re-run the preflight.

11. Do not read `WARNINGS` as ready. The verdict only separates `BLOCKED` from
    not-`BLOCKED`; steps 8–10 decide whether the run may continue.

## 3. Step two — the launch

### 3a. Build at an exact commit

12. `git -C /home/canopy/canopy-build-src fetch origin integration/canopy-plasma6-20261127`
13. `git -C /home/canopy/canopy-build-src checkout <full-sha>`
14. Record the commit: `git -C /home/canopy/canopy-build-src rev-parse HEAD`
15. Build on the one vCPU: `cd /home/canopy/canopy-build-src && cmake --build build -j 2`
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
22. Hold an idle inhibitor for the run:
    `sudo -n systemd-inhibit --what=idle:sleep --why="canopy acceptance capture" --mode=block sleep 1800`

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

#### The stale-lock rule

24. `STEP 2/5 clear-stale-lock` reads the pid out of the lock file and removes
    the file **only when two probes both say no process matches**: no
    `/proc/<pid>` directory, and no `pgrep -f -- <process-pattern>` match. A
    lock whose pid is live stops the run with `single-instance lock is held by
    live pid <pid>; refusing to clear it`; a lock with no readable pid stops it
    with `single-instance lock is malformed (no pid)`. When it does clear, it
    removes `<lock>` and `<lock>.guard` and prints
    `LOCK=cleared stale_pid=<pid> path=<lock>`. There is no `rm` in this runbook
    for that file, and no `pkill -f` either — both are how a run kills its own
    session.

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
    `LAUNCH_OK pid=<pid> frame=<path>`. Exit codes: `0` frame captured, `2`
    configuration error (including a lock held by a live process — the header
    names a separate `4` for that case, but that path exits through the same
    `die`), `3` guest unreachable, `5` ready timeout, `6` capture refused. The
    script does not preflight ImageMagick's `import`; a guest without it fails
    at `5/5` with `frame capture failed`.

28. This smoke frame is a gate, not the evidence: it proves the app maps in the
    named session under the marker rule. The eight states are step three.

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

30. The output directory must not already hold a run: the script dies if
    `<out>/manifest.json` exists. A second run needs a second directory, not a
    second attempt in the first.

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
    `bash tools/qa/capture_classic_acceptance.sh --verify --manifest <out>/manifest.json`.
    It re-hashes every screenshot the manifest names and fails by name on
    `manifest_missing`, `manifest_empty`, `state_count_mismatch`,
    `manifest_state_incomplete`, `screenshot_path_unsafe`, `screenshot_missing`,
    `screenshot_size_mismatch`, `screenshot_sha256_mismatch`,
    `screenshot_dimension_mismatch` and `screenshot_not_png`. It never reaches
    the guest, SSH or the VM.

35. Check the harness itself before trusting it:
    `bash tools/qa/capture_classic_acceptance.sh --self-check`. It proves the
    dispatch table covers every `cmd_*` verb, that an unknown verb exits `2`,
    that an empty success is rejected, and that a menu state with no measured
    button fails by name (`reason=button_unmeasured`) rather than clicking a
    guess. Host-only: no SSH, no VM.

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
     does not paint" — and both were wrong: `Main.qml:32` places
     `Wallpaper { anchors.fill: parent }` over the declared colour, and
     `Wallpaper.qml` draws a screen-sized image at the window's global
     position (`:29-30`, `:52-53`), so the client area is a viewport into the
     same picture as the desktop behind it. Sample with the interpreter that
     was already used for the frames:

         python - <<'PY'
         from PIL import Image
         for f in ["guest-03.png", "guest-08-trunk-desktop.png"]:
             im = Image.open(f).convert("RGB")
             print(f, im.size, "px400,400=", im.getpixel((400, 400)),
                   "px960,560=", im.getpixel((960, 560)))
         PY

     That printed `(254, 202, 139)` at 400,400 for both frames. Three cases
     look identical in a screenshot; only these observations separate them:

     | Case | What the frame shows | The observation that settles it |
     |---|---|---|
     | opaque viewport into the wallpaper | body continuous with the desktop, no edge | the body pixel equals the shipped master `assets/approved/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png` at the same 1:1 point: (254,202,139) at 400,400 and (40,100,94) at 1500,700 both match; the window's own framebuffer grab contains the wallpaper, and moving the window translates the artwork with it rather than restarting it at the window origin |
     | transparent window | the same continuity | the body pixel equals the desktop *outside* the window at the same screen point and does not equal the master, the window's own grab has no wallpaper where the screen has it, and the window carries a `_NET_WM_WINDOW_OPACITY` property |
     | failed image load | a flat body, no texture | the body is uniform (238,242,248) `#eef2f8` (the `ApplicationWindow` colour that the wallpaper item normally covers) or (146,199,217) `#92c7d9` (`Wallpaper.qml:87`'s base colour), and the log carries `QML QQuickImage*: Cannot open` naming the wallpaper resource. The trunk run's 58 `Cannot open` lines name icon SVGs, not the wallpaper, so grep for the path rather than the message |

     A sample that lands on another child proves nothing either way: 960,300
     in the same frames reads (229,223,193) because the Files window covers
     it, not because the shell failed to paint. Pick a point inside the body
     that no other window covers, and read the source before the pixel.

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

### The rule that makes a frame evidence

36. **A frame without a marker is not evidence.** The capture script does not
    look for the ready marker — nothing in it can tell a ready window from a
    leftover one — so the marker gate lives in step 2c and again in step four's
    startup-log part, and each state's own marker is required by step 35a. A
    capture is admissible only when all of these hold for the same run:

    - step 2c printed `READY marker=CANOPY_CLASSIC_WINDOW_READY window=mapped pid=<pid>` and `LAUNCH_OK` for the binary whose `sha256sum` is in the manifest;
    - the run log handed to the bundle carries exactly one `CANOPY_CLASSIC_WINDOW_READY` line (zero is `window_ready_marker_missing`, two is `window_ready_marker_duplicated`, and either one is `failed`);
    - the state's own trigger marker followed the trigger and preceded the frame — `CLASSIC_OVERLAY_EVENT open overlay=<name> ...`, with no `close overlay=<name> target=peer` in between. `CANOPY_CLASSIC_WINDOW_READY` is emitted once at startup and cannot satisfy this;
    - `<out>/manifest.json` says `complete: true` with `state_count: 8`;
    - `--verify` printed `verify: OK manifest=<path> states=8`.

    A frame that satisfies the digests but not the marker is a picture of
    something, and the run says so instead of filing it.

## 5. Step four — the bundle

37. `python tools/qa/acceptance_bundle.py --manifest-dir <out> --startup-log /home/canopy/canopy-launch.log --before <before.png> --after <after.png> --build-sha <full-sha> --json <out>/bundle.json`

    Flags: `--manifest-dir`, `--startup-log`, `--before`, `--after`,
    `--visual-verdict`, `--build-sha`, `--json`. Every input is optional and
    named; nothing is inferred from what happens to be on disk.

38. The bundle assembles four parts — `capture_manifest`, `startup_log`,
    `visual_pair`, `build_sha` — and for each one records what the producing
    tool said plus the SHA-256 of the bytes it read. A part it cannot judge is
    `unverified`, never `clean`: equal PNG digests are clean by byte identity,
    differing digests without a visual verdict are `unverified`. A producing
    tool that says `warnings`, `REGRESSED` or `REFUSED` is recorded as `failed`
    with its own verdict preserved, because none of those is a clean result.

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
    `canopy.startup-report` JSON; the log is parsed in-process with the marker
    and finding rules, so the marker requirement above does not depend on
    `tools/qa/startup_report.py` (PR #892), which is not at this head. Likewise
    `--visual-verdict` accepts a `canopy.visual-gate.verdict/1` document without
    importing `tools/qa/visual_gate.py`. Each part's `fallback` field says when
    it was not produced by its own tool.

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
    capture script digest, so an old capture no longer describes the current
    harness, and a launch that skipped the marker rule is not the current
    launch.
46. Repeat after any change to the pinned package or the binary pin: the
    manifest `binary_sha256` and `git_sha` must match the package under test.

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
    hash one blob — `git show <full-sha>:<path> | sha256sum` — quote line
    numbers from `git show <full-sha>:<path> | nl -ba`, and record the digest
    beside them. A different digest from `sha256sum <path>` means the working
    file is not the blob you quoted.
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

See [the capture howto](evidence/ACCEPTANCE_HOWTO.md) for the original three
failure modes and the environment-variable form of the capture settings.
