#!/usr/bin/env bash
set -uo pipefail
LOG=/home/cdxbuild/cdx-evidence/desktop
export DISPLAY=:99
export XDG_RUNTIME_DIR=/run/user/1000
export XDG_SESSION_TYPE=x11
export QT_QPA_PLATFORM=xcb
export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/cdx-session-bus
BIN=/home/cdxbuild/CDX-src/build-startup/canopy-classic-spike
pkill -f canopy-classic-spike 2>/dev/null || true
sleep 2
nohup "$BIN" >"$LOG/app-1920.log" 2>&1 &
sleep 8
echo "=== app process ==="
pgrep -af canopy-classic-spike | head -3 || true
echo "=== app log ==="
tail -12 "$LOG/app-1920.log"
echo "=== capture ==="
scrot -o "$LOG/cdx-app-1920x1080.png" && sha256sum "$LOG/cdx-app-1920x1080.png"
echo "CAPTURE_DONE"
