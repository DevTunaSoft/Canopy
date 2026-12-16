#!/usr/bin/env bash
set -uo pipefail
LOG=/home/cdxbuild/cdx-evidence/desktop
mkdir -p "$LOG"
pkill -f 'Xvfb :99' 2>/dev/null || true
pkill -f kwin_x11 2>/dev/null || true
pkill -f plasmashell 2>/dev/null || true
sleep 2
export DISPLAY=:99
export XDG_RUNTIME_DIR=/run/user/1000
export XDG_SESSION_TYPE=x11
export QT_QPA_PLATFORM=xcb
export QT_LOGGING_RULES='*.debug=false'
nohup Xvfb :99 -screen 0 1920x1080x24 -ac +extension RANDR >"$LOG/xvfb.log" 2>&1 &
sleep 3
nohup dbus-daemon --session --fork --address=unix:path=/tmp/cdx-session-bus --print-address >"$LOG/dbus-address.txt" 2>&1 || true
export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/cdx-session-bus
nohup kwin_x11 --replace >"$LOG/kwin.log" 2>&1 &
sleep 8
nohup plasmashell --replace >"$LOG/plasmashell.log" 2>&1 &
sleep 12
echo "=== processes ==="
ps -eo pid,comm,args | grep -E 'Xvfb|kwin_x11|plasmashell' | grep -v grep | head -10
echo "=== xrandr ==="
xrandr --display :99 2>&1 | head -8
echo "=== screenshot ==="
DISPLAY=:99 scrot -o "$LOG/desktop-probe.png" && ls -l "$LOG/desktop-probe.png"
echo "PLASMA_X11_STARTED"
