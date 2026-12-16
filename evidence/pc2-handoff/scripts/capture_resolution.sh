#!/usr/bin/env bash
set -uo pipefail
NUM="${1:?display number}"
SIZE="${2:?WxH}"
NAME="${3:?name}"
W=${SIZE%x*}; H=${SIZE#*x}
D=":$NUM"
LOG=/home/cdxbuild/cdx-evidence/desktop
BUS="unix:path=/tmp/cdx-bus-$NUM"
mkdir -p "$LOG"
pkill -f "Xvfb $D" 2>/dev/null || true
sleep 1
nohup Xvfb "$D" -screen 0 "${W}x${H}x24" -ac +extension RANDR >"$LOG/xvfb-$NUM.log" 2>&1 &
sleep 3
nohup dbus-daemon --session --fork --address="$BUS" >"$LOG/dbus-$NUM.txt" 2>&1 || true
export DISPLAY="$D" XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11
export QT_QPA_PLATFORM=xcb DBUS_SESSION_BUS_ADDRESS="$BUS"
nohup kwin_x11 --replace >"$LOG/kwin-$NUM.log" 2>&1 &
sleep 6
nohup plasmashell --replace >"$LOG/plasma-$NUM.log" 2>&1 &
sleep 8
BIN=/home/cdxbuild/CDX-src/build-startup/canopy-classic-spike
nohup "$BIN" >"$LOG/app-$NUM.log" 2>&1 &
sleep 8
echo "=== processes $D ==="
pgrep -af 'canopy-classic-spike|kwin_x11|plasmashell' | head -6 || true
echo "=== xrandr ==="
xrandr --display "$D" 2>&1 | head -4
echo "=== capture ==="
scrot -o "$LOG/$NAME.png"
sha256sum "$LOG/$NAME.png"
echo "CAPTURE_${NAME}_DONE"
