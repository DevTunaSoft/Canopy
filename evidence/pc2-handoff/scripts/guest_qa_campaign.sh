#!/usr/bin/env bash
set -uo pipefail
L=/home/cdxbuild/cdx-evidence/qa259b941
mkdir -p "$L"
export DISPLAY=:99 XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 QT_QPA_PLATFORM=xcb DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/cdx-bus-99
cd /home/cdxbuild || exit 1
pkill -f canopy-classic-spike 2>/dev/null || true
sleep 2

echo "=== start plasma session ==="
nohup Xvfb :99 -screen 0 1920x1080x24 -ac +extension RANDR >"$L/xvfb.log" 2>&1 &
sleep 4
nohup dbus-daemon --session --fork --address=unix:path=/tmp/cdx-bus-99 >"$L/dbus.txt" 2>&1 || true
nohup kwin_x11 --replace >"$L/kwin.log" 2>&1 &
sleep 8
nohup plasmashell --replace >"$L/plasma.log" 2>&1 &
sleep 10
wmctrl -l >"$L/windows-baseline.txt"

echo "=== baseline sample (Plasma only, 60s) ==="
CDX_PIN_SHA=259b94127b6f6a0c5aed48f0dfc5c59450ef02f7 bash /home/cdxbuild/perf_capture.sh baseline 60 3 "$L/perf" >"$L/perf-baseline.log" 2>&1
tail -3 "$L/perf-baseline.log"

echo "=== launch app ==="
nohup /home/cdxbuild/CDX-src/build-startup/canopy-classic-spike >"$L/app-run1.log" 2>&1 &
sleep 8
wmctrl -l | tee "$L/windows-app.txt"
WID=$(xdotool search --name 'Canopy Classic' 2>/dev/null | tail -1)
echo "WID=$WID"
xdotool windowactivate --sync "$WID" 2>&1 | tee "$L/activate.log"
echo "ACTIVE=$(xdotool getactivewindow getwindowname 2>&1)" | tee -a "$L/activate.log"
xdotool windowminimize "$WID" 2>&1 | tee "$L/minimize.log"
sleep 2
xwininfo -id "$WID" 2>&1 | grep -i 'Map State' | tee "$L/minimize-state.txt"
wmctrl -i -a "$WID" 2>&1 | tee "$L/restore.log"
sleep 2
echo "ACTIVE_RESTORED=$(xdotool getactivewindow getwindowname 2>&1)" | tee -a "$L/restore.log"
wmctrl -i -r "$WID" -b add,maximized_vert,maximized_horz 2>&1 | tee "$L/maximize.log"
sleep 2
xwininfo -id "$WID" 2>&1 | grep -E 'Width:|Height:|Map State' | tee "$L/maximize-state.txt"
wmctrl -i -r "$WID" -b remove,maximized_vert,maximized_horz 2>&1 | tee "$L/unmaximize.log"

echo "=== CDX sample (60s) ==="
CDX_PIN_SHA=259b94127b6f6a0c5aed48f0dfc5c59450ef02f7 bash /home/cdxbuild/perf_capture.sh cdx 60 3 "$L/perf" >"$L/perf-cdx.log" 2>&1
tail -3 "$L/perf-cdx.log"
scrot -o "$L/cdx-qa-final.png"

echo "=== repeated launches and reclamation ==="
for i in 1 2 3; do
  pkill -f canopy-classic-spike 2>/dev/null || true
  sleep 3
  echo "closed_$i count=$(pgrep -cf canopy-classic-spike || echo 0)" | tee -a "$L/relaunch.txt"
  nohup /home/cdxbuild/CDX-src/build-startup/canopy-classic-spike >"$L/app-run$((i+1)).log" 2>&1 &
  sleep 6
  echo "launched_$i count=$(pgrep -cf canopy-classic-spike || echo 0)" | tee -a "$L/relaunch.txt"
done
pkill -f canopy-classic-spike 2>/dev/null || true
sleep 5
echo "final_closed count=$(pgrep -cf canopy-classic-spike || echo 0)" | tee -a "$L/relaunch.txt"
free -h | tee "$L/memory-after.txt"
echo "=== QA_CAMPAIGN_DONE ==="
