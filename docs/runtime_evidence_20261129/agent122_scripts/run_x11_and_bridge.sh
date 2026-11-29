#!/bin/bash
cd /home/canopy/canopy_stress_122 || exit 9
KWPID=$(pgrep -x kwin_x11 | head -1)
export DISPLAY=:0 XAUTHORITY=$(tr '\0' '\n' < /proc/$KWPID/environ | sed -n 's/^XAUTHORITY=//p' | head -1)
export XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=KDE
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export CANOPY_OUT=/home/canopy/canopy_stress_122/logs
{
echo "=== CONTRACT_HASHES_GUEST $(date -Is)"
sha256sum pkg/canopy_core/host_events.py pkg/canopy_features/reliability/native_host_event_ceilings.py
echo "=== BRIDGE_RERUN $(date -Is)"
DBUSLOG=$(ls -t logs/dbus_events_*.log | head -1)
PYTHONPATH=/home/canopy/canopy_stress_122/pkg python3 host_event_bridge.py "$DBUSLOG" logs/contract_events.jsonl 2>&1; echo "BRIDGE_RC=$?"
tail -1 logs/contract_events.jsonl
echo "=== REAL_X11_EVENT_CAPTURE $(date -Is)"
./x11_event_probe 20 14 > logs/x11_probe.stdout 2> logs/x11_probe.stderr &
XPID=$!
sleep 1
WID=$(xdotool search --name CanopyX11Probe122 | head -1); echo "WID=$WID XPID=$XPID"
for k in a s d f j k l semicolon; do xdotool key --window "$WID" "$k"; done
xdotool mousemove --window "$WID" 60 60 click 1
xdotool mousemove --window "$WID" 180 120 click 1
xdotool windowsize "$WID" 400 300
wait $XPID; echo "X11_PROBE_RC=$?"
XLOG=$(ls -t logs/x11_events_*.log | head -1); echo "XLOG=$XLOG"
head -4 "$XLOG"; tail -4 "$XLOG"
echo "=== KWIN_DBUS_SIGNAL_CAPTURE $(date -Is)"
timeout 14 gdbus monitor --session --dest org.kde.KWin > logs/kwin_dbus_monitor.log 2>&1 &
GMON=$!
sleep 1
CWPID=$(pgrep -x canopy-classic-spike | head -1); CWID=$(xdotool search --pid "$CWPID" 2>/dev/null | head -1); echo "CANOPY_PID=$CWPID CANOPY_WID=$CWID"
[ -n "$CWID" ] && xdotool windowactivate --sync "$CWID" && xdotool key --window "$CWID" ctrl+alt+q && xdotool key --window "$CWID" ctrl+alt+q
xrandr --output VGA-1 --mode 1600x900 >/dev/null 2>&1; sleep 1; xrandr --output VGA-1 --mode 1920x1080 >/dev/null 2>&1
wait $GMON; echo "KWIN_MONITOR_RC=$?"
echo "KWIN_MONITOR_LINES=$(wc -l < logs/kwin_dbus_monitor.log)"; head -8 logs/kwin_dbus_monitor.log
echo "XRANDR_RESTORED=$(xrandr --current | sed -n '2p')"
} 2>&1 | tee logs/x11_and_bridge.log
