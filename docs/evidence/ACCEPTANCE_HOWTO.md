# Classic acceptance capture — run it, and the three ways it used to fail

`tools/qa/capture_classic_acceptance.sh` drives an already-reachable guest over
SSH, captures the VirtualBox display (not a guest-side screenshot), and writes
eight named states plus a manifest. It never builds, clones, or changes the VM.

## Run
```bash
export CANOPY_SSH_HOST=127.0.0.1 CANOPY_SSH_PORT=2223 \
       CANOPY_SSH_KEY="$HOME/.ssh/canopy_plasma6_ed25519" \
       CANOPY_VBOXMANAGE='C:/Program Files/Oracle/VirtualBox/VBoxManage.exe' \
       CANOPY_VM_NAME=Canopy-Test-Plasma6 \
       CANOPY_OUT_DIR="C:/Users/X1/acceptance/$(date +%Y%m%d-%H%M)"
tools/qa/capture_classic_acceptance.sh \
  --workdir /home/canopy/canopy-native \
  --enable-system-apps \
  --build-lock C:/Users/X1/scratch/build.lock
```
Every required setting may be a flag instead (`--ssh-host`, `--ssh-port`,
`--ssh-key`, `--vboxmanage`, `--vm-name`, `--out-dir`, `--workdir`). Missing any
one exits 2 before the guest, the output directory or a lock is touched.
`--enable-system-apps` is what makes the Files footer and dock intents real; a
run without it is evidence of the opt-out path only.

Output: `01-default-desktop.png` … `08-after-escape.png`, `run.log`, and
`manifest.json` with the built `git_sha`, binary SHA-256, each state's trigger,
and the `wmctrl -lG` window list taken at capture. The script kills its app,
stops its idle inhibitor, re-checks the unlock, and releases the build lock on
exit. It does not re-lock the guest.

## Offscreen self-tests (no VM, no display)
The two interaction contracts run against the compiled shell before any capture.
They need no guest, SSH, X server, compositor or build lock, are capped at ten
seconds each, and print one bounded report:
```bash
QT_QPA_PLATFORM=offscreen ./build/classic/canopy-classic-spike --self-test-overlays
QT_QPA_PLATFORM=offscreen ./build/classic/canopy-classic-spike --self-test-menus
```
A green run ends with `SELFTEST_OVERLAYS_DONE: checks=N failures=0` and
`SELFTEST_MENUS_DONE: checks=N failures=0`; any `_FAIL:` line exits non-zero.
`tools/ci/run_qt_tests.sh` builds and runs both on Linux CI. They prove overlay
exclusivity, Escape precedence, focus restoration, and that every menu item is
ACTS or DISCLOSES; they do not prove real window-manager focus, screen-reader
speech or a human visual result.

## 1. The session re-locked
**Looks like:** state 01 shows Canopy, every later frame is the Kubuntu lock
screen covering a still-running app; `loginctl show-session <id> -p LockedHint`
says `yes`. The captures are of the lock screen, not of a crash.

**One line:**
```bash
sudo loginctl unlock-sessions && pkill -f kscreenlocker_greet
```
Permanent setting: `[Daemon] Autolock=false` and `LockOnStart=false` in
`~/.config/kscreenlockerrc`, then restart the session. The script also takes an
`idle:sleep` inhibitor and repeats the unlock on exit.

## 2. The console showed the wrong virtual terminal
**Looks like:** the frame is the SDDM greeter with the Kubuntu logo and a clock,
no Plasma panel. `xdotool` can still drive the app on `:0`, so the run appears
to work while every capture is of another VT. `sudo fgconsole` is not the
Plasma VT.

**One line:**
```bash
sudo chvt 1
```
Confirm with `loginctl list-sessions` and `pgrep -a plasmashell`; if Plasma is
on another VT, pass `--vt N`. The script refuses to capture unless `fgconsole`
matches the requested VT.

## 3. A stale single-instance lock
**Looks like:** launch exits immediately with no window; `run.log` says
`CANOPY_SINGLE_INSTANCE_REJECTED` (or is empty if stderr was lost).
`/run/user/1000/canopy-classic-spike.lock` names a PID that no longer exists.

**One line (only when nothing is running):**
```bash
! ps -eo args | grep -q '[c]anopy-classic-spike' && rm -f /run/user/1000/canopy-classic-spike.lock*
```

The script parses the lock PID, checks `/proc`, scans every `/proc/*/exe`, and
removes the lock and `.lock.guard` only when both checks show no holder. It
refuses, naming the live PID, otherwise.

## Window selection

`xdotool search --name "Canopy Classic"` returns a 1x1 helper window first.
The script accepts only a window wider and taller than 100 px whose
`getwindowpid` is the PID it launched; it never captures the helper.

Owner visual acceptance is still a human step: these frames are engineering
evidence, not approval.
