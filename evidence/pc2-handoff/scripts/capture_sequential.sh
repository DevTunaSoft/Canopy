#!/usr/bin/env bash
set -uo pipefail
LOG=/home/cdxbuild/cdx-evidence/desktop
pkill -f Xvfb 2>/dev/null || true
pkill -f kwin_x11 2>/dev/null || true
pkill -f plasmashell 2>/dev/null || true
pkill -f canopy-classic-spike 2>/dev/null || true
sleep 3
for spec in '99:1920x1080:cdx-app-1920x1080-812e' '98:1200x750:cdx-app-1200x750-812e' '97:760x500:cdx-app-760x500-812e'; do
  NUM=${spec%%:*}; REST=${spec#*:}; SIZE=${REST%%:*}; NAME=${REST#*:}
  W=${SIZE%x*}; H=${SIZE#*x}; D=:$NUM; BUS=unix:path=/tmp/cdx-bus-$NUM
  export DISPLAY=$D XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 QT_QPA_PLATFORM=xcb DBUS_SESSION_BUS_ADDRESS=$BUS
  nohup dbus-daemon --session --fork --address="$BUS" >"$LOG/dbus-$NUM.txt" 2>&1 || true
  nohup Xvfb "$D" -screen 0 "${W}x${H}x24" -ac +extension RANDR >"$LOG/xvfb-$NUM.log" 2>&1 &
  sleep 4
  nohup kwin_x11 --replace >"$LOG/kwin-$NUM.log" 2>&1 &
  sleep 7
  nohup plasmashell --replace >"$LOG/plasma-$NUM.log" 2>&1 &
  sleep 9
  nohup /home/cdxbuild/CDX-src/build-startup/canopy-classic-spike >"$LOG/app-$NUM.log" 2>&1 &
  sleep 9
  scrot -o "$LOG/$NAME.png"
  SZ=$(stat -c %s "$LOG/$NAME.png")
  echo "CAPTURE $NAME size=$SZ sha=$(sha256sum "$LOG/$NAME.png" | awk '{print $1}')"
  pkill -f canopy-classic-spike 2>/dev/null || true
  pkill -f plasmashell 2>/dev/null || true
  pkill -f kwin_x11 2>/dev/null || true
  pkill -f "Xvfb $D" 2>/dev/null || true
  sleep 4
done
echo ALL_CAPTURES_DONE
