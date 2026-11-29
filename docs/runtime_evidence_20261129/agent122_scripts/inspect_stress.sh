#!/bin/bash
{
echo "=== STATE $(date -Is)"
pgrep -a -x kwin_x11; pgrep -a -x plasmashell; pgrep -a -f canopy-classic-spike | grep -v 'bash -c' || true
echo "=== KWIN_METHODS"
timeout 10 gdbus introspect --session --dest org.kde.KWin --object-path /KWin 2>&1 | grep -E 'interface |method |signal ' | head -40
echo "=== SCREENSAVER_METHODS"
timeout 10 gdbus introspect --session --dest org.freedesktop.ScreenSaver --object-path /ScreenSaver 2>&1 | grep -E 'interface |method |signal ' | head -30
echo "=== LOGIN_SESSIONS"
loginctl list-sessions --no-legend 2>&1; loginctl show-session $(loginctl | awk '/canopy/{print $1; exit}') -p Type -p Active -p State -p Class 2>&1 || true
echo "=== SYSTEMD_USER"
systemctl --user is-active plasma-plasmashell.service plasma-kwin_x11.service 2>&1 || true
echo "=== DISPLAY"
DISPLAY=:0 xrandr --current | sed -n '1,5p'
echo "=== CANOPY_WINDOW"
CWPID=$(pgrep -f '/build/canopy-classic-spike' | head -1); echo PID=$CWPID
[ -n "$CWPID" ] && DISPLAY=:0 wmctrl -lp | grep -i canopy || true
} 2>&1 | tee /home/canopy/canopy_stress_122/logs/inspect_stress.log
