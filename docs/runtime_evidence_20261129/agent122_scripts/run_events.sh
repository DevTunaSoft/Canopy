#!/bin/bash
cd /home/canopy/canopy_stress_122 || exit 9
KWPID=$(pgrep -x kwin_x11 | head -1)
export DISPLAY=:0 XAUTHORITY=$(tr '\0' '\n' < /proc/$KWPID/environ | sed -n 's/^XAUTHORITY=//p' | head -1)
export XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=KDE
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export CANOPY_OUT=/home/canopy/canopy_stress_122/logs
{
echo "=== DBUS_NAMES $(date -Is)"
gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.ListNames 2>&1 | tr ',' '\n' | grep -i -E 'kwin|plasma|screensaver|statusnotifier' || echo NO_MATCHING_NAMES
echo "=== COMPILED_DBUS_PROBE $(date -Is)"
./dbus_gdbus_probe 24 > logs/dbus_probe.stdout 2> logs/dbus_probe.stderr; echo "DBUS_PROBE_RC=$?"
cat logs/dbus_probe.stderr
DBUSLOG=$(ls -t logs/dbus_events_*.log | head -1); echo "DBUSLOG=$DBUSLOG"
echo "=== RAW_DBUS_DELIVERY_HEAD"
head -5 "$DBUSLOG"; tail -3 "$DBUSLOG"
echo "=== CONTRACT_BRIDGE $(date -Is)"
PYTHONPATH=/home/canopy/canopy_stress_122/pkg python3 host_event_bridge.py "$DBUSLOG" logs/contract_events.jsonl 2>&1; echo "BRIDGE_RC=$?"
tail -1 logs/contract_events.jsonl
} 2>&1 | tee logs/host_events_run.log
