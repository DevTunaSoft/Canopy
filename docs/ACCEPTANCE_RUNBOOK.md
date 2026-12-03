# Acceptance runbook: Canopy Classic in the Plasma guest

This is the procedure for one engineering acceptance capture in the VirtualBox Plasma guest. It exists because the 2026-12-03 run lost hours to five harness defects. It records how to reproduce a capture, not a claim that the capture passed. Owner visual acceptance remains a separate human step.

Angle-bracket placeholders stand for ids and paths measured during the run. The commands are the ones that were executed; the placeholder is the only substitution.

## 1. Prerequisites

1. Install VirtualBox on the Windows host. Use `C:/Program Files/Oracle/VirtualBox/VBoxManage.exe`.
2. Use the guest `Canopy-Test-Plasma6`: Ubuntu 26.04, Plasma 6.6.7, user `canopy`.
3. Reach it over NAT at `127.0.0.1:2223` with `$HOME/.ssh/canopy_plasma6_ed25519`.
4. Keep one vCPU. Under NEM the guest has no GL: a Wayland session starts but renders black. Log in to the X11 session (`plasmax11`) with `~/.config/kwinrc` containing `[Compositing]`, `Enabled=false`, `Backend=XRender`. Do not add vCPUs to chase GL.
5. Confirm the VM is visible: `"C:/Program Files/Oracle/VirtualBox/VBoxManage.exe" showvminfo Canopy-Test-Plasma6 --machinereadable`
6. Confirm SSH: `ssh -p 2223 -i "$HOME/.ssh/canopy_plasma6_ed25519" canopy@127.0.0.1 true`

## 2. Build at an exact commit

7. `git -C /home/canopy/canopy-build-src fetch origin integration/canopy-plasma6-20261127`
8. `git -C /home/canopy/canopy-build-src checkout <full-sha>`. This checkout is written generically; the measured run already had `f1fa1785` checked out and did not record the checkout invocation.
9. Record the commit: `git -C /home/canopy/canopy-build-src rev-parse HEAD`
10. Build on the one vCPU: `cd /home/canopy/canopy-build-src && cmake --build build -j 2`
11. Record the binary: `sha256sum build/canopy-classic-spike`

## 3. Prepare the session

12. Switch to the Plasma VT: `sudo -n chvt 1`
13. Prove the console is on it: `sudo -n fgconsole` must print `1`.
14. Unlock: `sudo -n loginctl unlock-sessions`
15. Drop the greeter: `pkill -x kscreenlocker_greet`
16. Confirm the graphical session is active and unlocked: `loginctl show-session <id> -p Type -p Active -p LockedHint` must report `x11`, `yes`, `no`.
17. Hold an idle inhibitor for the run: `sudo -n systemd-inhibit --what=idle:sleep --why="canopy acceptance capture" --mode=block sleep 1800`
18. Clear only a stale single-instance lock: `! ps -eo args | grep -q '[c]anopy-classic-spike' && rm -f /run/user/1000/canopy-classic-spike.lock*`. If a process matches, stop and kill it by name instead.

## 4. Launch and wait

19. Work from the checkout, not from `/`: `cd /home/canopy/canopy-build-src`
20. Launch detached from the SSH shell: `setsid -f ./build/canopy-classic-spike --enable-system-apps > /home/canopy/run.log 2>&1 </dev/null`
21. Wait for the readiness line: poll `grep -c CANOPY_CLASSIC_WINDOW_READY /home/canopy/run.log` until it prints `1`. Do not treat a missing line as a slow start; read the log.
22. Select the real window: `xdotool search --name "Canopy Classic"`, then `xdotool getwindowgeometry --shell <id>` and `xdotool getwindowpid <id>`. Accept only an id wider and taller than 100 px owned by the launched PID. The first result is a 1x1 helper.
23. If the frame is only a title bar, the window is shaded: `wmctrl -i -r <id> -b remove,shaded`, then resize it back to `1200x750` with `xdotool windowsize <id> 1200 750`. The run recorded the resize, not this exact invocation; the syntax is the tool's standard form.

## 5. Capture

24. Capture the console, not a guest-side grab: `"C:/Program Files/Oracle/VirtualBox/VBoxManage.exe" controlvm Canopy-Test-Plasma6 screenshotpng <out>/01-default-desktop.png`
25. Capture all eight states with the harness:

```
cd <repo>
bash tools/qa/capture_classic_acceptance.sh \
  --ssh-host 127.0.0.1 --ssh-port 2223 \
  --ssh-key "$HOME/.ssh/canopy_plasma6_ed25519" \
  --vboxmanage "C:/Program Files/Oracle/VirtualBox/VBoxManage.exe" \
  --vm-name Canopy-Test-Plasma6 \
  --out-dir <out> --workdir /home/canopy/canopy-build-src \
  --enable-system-apps --settle 3
```

26. Verify the written files with the VM-free verify mode: `bash tools/qa/capture_classic_acceptance.sh --verify --manifest <out>/manifest.json`. This mode was exercised against a synthetic manifest, not against tonight's failed run.

## 6. The five traps

27. `pkill -f` over SSH kills the session. The pattern sits in the remote shell's own command line, so pkill matches and kills its parent. Symptom: SSH returns with no output and no exit status from the guest command. Fix: `pkill -x canopy-classic-` (the kernel truncates `comm` to 15 characters), or `pkill -x kscreenlocker_greet`, or run `pkill -f` from an uploaded helper whose command line does not contain the pattern.
28. A launch without `setsid` dies with the shell. Symptom: no process, no window, and the log ends where the SSH command returned. Fix: `setsid -f <binary> > <log> 2>&1 </dev/null`.
29. A shaded window looks like a title-bar strip. Symptom: the window exists in `wmctrl -lG` and `xdotool` reports a sane id, but the frame is one bar high. Fix: `wmctrl -i -r <id> -b remove,shaded`, then resize.
30. The login screen appears on another VT. Symptom: the frame is the SDDM greeter with a clock, while `xdotool` can still drive the app on `:0`. Fix: `sudo -n chvt 1`, confirm `sudo -n fgconsole` prints `1`, and check `pgrep -a plasmashell`.
31. A helper that never dispatches returns success with empty output. Symptom: every SSH action exits 0 and prints nothing; the run dies at `guest inspect failed:` and the manifest reports `complete: false`, `exit_code: 2`, `state_count: 0`. Fix: `bash tools/qa/capture_classic_acceptance.sh --self-check`, which proves the dispatch table covers every `cmd_*` verb, an unknown verb exits 2, and an empty success is rejected. If self-check fails, fix the dispatcher before running the capture.

## 7. Reading the manifest

32. `complete` is true only when the process exited 0 and the captured state count equals the eight declared states.
33. `exit_code` is the run result: `0` for a full capture, `2` for a configuration or guest failure. `state_count: 0` means no frame was captured, whatever the screenshots directory contains.
34. Each state carries `screenshot_sha256`, `screenshot_bytes`, `screenshot_width`, `screenshot_height`, `trigger` and `window_list`, computed after the file was written and fsynced. `harness_version` and `capture_script_sha256` name the code that produced it; `build.git_sha` and `build.binary_sha256` name the inspected build.
35. A green manifest proves the bytes on disk match the recorded digests. It does not prove the frame shows the named state, that the popup or overlay actually opened, or that the pixels came from that build rather than a window already on screen. Those need the trigger evidence and the frame itself.
36. A green manifest is not owner visual acceptance.

## 8. When to repeat a run

37. Repeat after any change to the popup loader (`ShellMenuBar.qml`, `menusLoader`, `ShellMenuPopupSet.qml`): the menu states depend on the popup opening at the measured button.
38. Repeat after any change to the overlay focus rules (launcher, settings, quick controls, notification centre): the Escape and stacking states depend on which overlay holds focus.
39. Repeat after any change to `tools/qa/capture_classic_acceptance.sh` or its contract test: the manifest names the script digest, so an old capture no longer describes the current harness.
40. Repeat after any change to the pinned package or the binary pin: the manifest `binary_sha256` and `git_sha` must match the package under test.

See [the capture howto](evidence/ACCEPTANCE_HOWTO.md) for the original three failure modes and the script flags.
