#!/bin/bash
KWPID=$(pgrep -x kwin_x11 | head -1)
export DISPLAY=:0 XAUTHORITY=$(tr '\0' '\n' < /proc/$KWPID/environ | sed -n 's/^XAUTHORITY=//p' | head -1)
export XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
echo "FINAL_CHECK_TS=$(date -Is)"
pgrep -a -x kwin_x11; pgrep -a -x plasmashell; pgrep -a -f '/build/canopy-classic-spike' | grep -v bash || true
echo "MODE=$(xrandr --current | sed -n '2p')"
echo "SS_ACTIVE=$(timeout 10 gdbus call --session --dest org.freedesktop.ScreenSaver --object-path /ScreenSaver --method org.freedesktop.ScreenSaver.GetActive 2>&1)"
echo "SESSION=$(loginctl show-session 1085 -p LockedHint -p State -p Active 2>&1)"
scrot -o /home/canopy/canopy_stress_122/shots/s10_seal.png; echo "SCROT_RC=$?"
