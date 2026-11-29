#!/bin/bash
cd /home/canopy/canopy_stress_122 || exit 9
KWPID=$(pgrep -x kwin_x11 | head -1)
export DISPLAY=:0 XAUTHORITY=$(tr '\0' '\n' < /proc/$KWPID/environ | sed -n 's/^XAUTHORITY=//p' | head -1)
export XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=KDE
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export CANOPY_OUT=/home/canopy/canopy_stress_122/logs
restore_all() {
  xrandr --output VGA-1 --auto >/dev/null 2>&1
  xrandr --output VGA-1 --mode 1920x1080 >/dev/null 2>&1
  xrandr --output VGA-1 --primary >/dev/null 2>&1
  loginctl unlock-session 1085 >/dev/null 2>&1
  rm -f /tmp/canopy_stress_122_disk
}
trap restore_all EXIT
pss_snap() {
  local label="$1"
  for n in kwin_x11 plasmashell canopy-classic-; do
    local p=$(pgrep -x "$n" | head -1)
    if [ -n "$p" ]; then printf '%s pid=%s PSS_kib=%s\n' "$label" "$p" "$(awk '/^Pss:/{print $2}' /proc/$p/smaps_rollup 2>/dev/null)"; else printf '%s pid=%s ABSENT\n' "$label" "$n"; fi
  done
}
{
echo "=== STRESS_PART2_START $(date -Is)"
pss_snap BEFORE
echo "DF_BEFORE=$(df -h /tmp | tail -1)"
echo "=== S4_DISPLAY_DISCONNECT_RECONNECT $(date -Is)"
echo "MODE_BEFORE=$(xrandr --current | sed -n '2p')"
scrot -o shots/s4_before.png; echo "SCROT_BEFORE_RC=$?"
timeout 15 xrandr --output VGA-1 --off > logs/s4_off.out 2>&1; echo "XRANDR_OFF_RC=$?"
echo "XRANDR_DURING=$(xrandr --current | sed -n '2p')"
sleep 2
timeout 20 xrandr --output VGA-1 --auto --primary > logs/s4_on.out 2>&1; echo "XRANDR_AUTO_RC=$?"
timeout 15 xrandr --output VGA-1 --mode 1920x1080 >/dev/null 2>&1; echo "XRANDR_MODE_RC=$?"
sleep 2
echo "MODE_AFTER=$(xrandr --current | sed -n '2p')"
echo "APP_ALIVE=$(pgrep -f '/build/canopy-classic-spike' | head -1)"
scrot -o shots/s4_after.png; echo "SCROT_AFTER_RC=$?"
cat logs/s4_off.out logs/s4_on.out
echo "=== S5_LOCK_UNLOCK $(date -Is)"
echo "SS_ACTIVE_BEFORE=$(timeout 10 gdbus call --session --dest org.freedesktop.ScreenSaver --object-path /ScreenSaver --method org.freedesktop.ScreenSaver.GetActive 2>&1)"
timeout 15 gdbus call --session --dest org.freedesktop.ScreenSaver --object-path /ScreenSaver --method org.freedesktop.ScreenSaver.Lock > logs/s5_lock.out 2>&1; echo "LOCK_RC=$?"
sleep 3
echo "SS_ACTIVE_LOCKED=$(timeout 10 gdbus call --session --dest org.freedesktop.ScreenSaver --object-path /ScreenSaver --method org.freedesktop.ScreenSaver.GetActive 2>&1)"
timeout 20 loginctl unlock-session 1085 > logs/s5_unlock.out 2>&1; echo "UNLOCK_RC=$?"
sleep 2
echo "SS_ACTIVE_AFTER=$(timeout 10 gdbus call --session --dest org.freedesktop.ScreenSaver --object-path /ScreenSaver --method org.freedesktop.ScreenSaver.GetActive 2>&1)"
timeout 10 gdbus call --session --dest org.freedesktop.ScreenSaver --object-path /ScreenSaver --method org.freedesktop.ScreenSaver.SimulateUserActivity >/dev/null 2>&1
scrot -o shots/s5_after.png; echo "SCROT_UNLOCK_RC=$?"; cat logs/s5_lock.out logs/s5_unlock.out
echo "=== S6_REPEATED_LAUNCH_FAILURES $(date -Is)"
BASEPID=$(pgrep -f '/build/canopy-classic-spike' | head -1); echo "BASEPID=$BASEPID"
BASEWID=$(xdotool search --pid "$BASEPID" | head -1); echo "BASEWID=$BASEWID"
for i in $(seq 1 8); do
  timeout 6 /home/canopy/canopy_runtime_3980d27/build/canopy-classic-spike --definitely-not-a-real-option-$i > logs/s6_fail_$i.out 2>&1
  echo "FAIL_LAUNCH=$i RC=$? OUT_LAST=$(tail -1 logs/s6_fail_$i.out | cut -c1-120)"
done
echo "BASE_AFTER_FAILURES=$(pgrep -f '/build/canopy-classic-spike' | head -1) WID=$(xdotool search --pid "$BASEPID" | head -1)"
scrot -o shots/s6_after.png; echo "SCROT_FAILURES_RC=$?"
echo "=== S7_BOUNDED_DISK_PRESSURE $(date -Is)"
AVAIL=$(df -k /tmp | tail -1 | awk '{print $4}'); echo "AVAIL_KIB=$AVAIL"
if [ "$AVAIL" -gt 2097152 ]; then
  dd if=/dev/zero of=/tmp/canopy_stress_122_disk bs=1M count=128 status=none; echo "DD_RC=$?"; sync
  echo "DF_DURING=$(df -h /tmp | tail -1)"; echo "FILE_BYTES=$(stat -c %s /tmp/canopy_stress_122_disk)"
else
  echo "DISK_PRESSURE_SKIPPED_INSUFFICIENT_FREE_SPACE"
fi
rm -f /tmp/canopy_stress_122_disk; echo "DF_AFTER=$(df -h /tmp | tail -1)"
echo "=== S8_SHELL_HOST_KILL_RESTART $(date -Is)"
APP=/home/canopy/canopy_runtime_3980d27/build/canopy-classic-spike
OLDPID=$(pgrep -f "$APP" | head -1); echo "OLDPID=$OLDPID"
kill -TERM "$OLDPID" 2>/dev/null; sleep 2
if kill -0 "$OLDPID" 2>/dev/null; then kill -KILL "$OLDPID"; sleep 1; fi
echo "AFTER_KILL_ALIVE=$(kill -0 "$OLDPID" 2>/dev/null && echo YES || echo NO)"
QT_QPA_PLATFORM=xcb DISPLAY=:0 XAUTHORITY="$XAUTHORITY" XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS" nohup "$APP" > logs/s8_restart_app.log 2>&1 &
NEWPID=$!; sleep 5
echo "NEWPID=$NEWPID ALIVE=$(kill -0 "$NEWPID" 2>/dev/null && echo YES || echo NO)"
echo "NEW_WID=$(xdotool search --pid "$NEWPID" | head -1)"
scrot -o shots/s8_after.png; echo "SCROT_RESTART_RC=$?"
echo "=== S9_IDLE_RECOVERY $(date -Is)"
python3 sample_proc.py logs/sample_part2.tsv 35 1 kwin_x11 plasmashell canopy-classic- > logs/sample_part2.out 2>&1 & SPID=$!
sleep 12
WID=$(xdotool search --pid "$NEWPID" | head -1); echo "RECOVERY_WID=$WID"
[ -n "$WID" ] && xdotool windowactivate --sync "$WID" && xdotool key --window "$WID" ctrl+alt+q && xdotool key --window "$WID" ctrl+alt+q
echo "ACTIVATION_RC=$?"
./dbus_gdbus_probe 24 > logs/dbus_probe_final.stdout 2> logs/dbus_probe_final.stderr; echo "FINAL_DBUS_RC=$?"
wait $SPID; echo "PART2_SAMPLE_RC=$?"
python3 summarize.py logs/sample_part2.tsv
sleep 3
scrot -o shots/s9_final.png; echo "SCROT_FINAL_RC=$?"
pss_snap FINAL
echo "FINAL_MODE=$(xrandr --current | sed -n '2p')"
echo "FINAL_PROCS"; pgrep -a -x kwin_x11; pgrep -a -x plasmashell; pgrep -a -f '/build/canopy-classic-spike' | grep -v bash || true
echo "=== STRESS_PART2_END $(date -Is)"
} 2>&1 | tee logs/stress_part2.log
