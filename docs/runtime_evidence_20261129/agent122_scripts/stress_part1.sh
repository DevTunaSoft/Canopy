#!/bin/bash
cd /home/canopy/canopy_stress_122 || exit 9
KWPID=$(pgrep -x kwin_x11 | head -1)
export DISPLAY=:0 XAUTHORITY=$(tr '\0' '\n' < /proc/$KWPID/environ | sed -n 's/^XAUTHORITY=//p' | head -1)
export XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=KDE
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export CANOPY_OUT=/home/canopy/canopy_stress_122/logs
restore_fb() { xrandr --output VGA-1 --mode 1920x1080 >/dev/null 2>&1; xrandr --output VGA-1 --primary >/dev/null 2>&1; }
trap restore_fb EXIT
{
echo "=== STRESS_PART1_START $(date -Is)"
echo "PROCS_BEFORE"; pgrep -a -x kwin_x11; pgrep -a -x plasmashell; pgrep -a -f '/build/canopy-classic-spike' | grep -v bash || true
echo "=== IDLE_SAMPLE_20S $(date -Is)"
python3 sample_proc.py logs/sample_idle.tsv 20 1 kwin_x11 plasmashell canopy-classic- > logs/sample_idle.out 2>&1; echo "IDLE_SAMPLE_RC=$?"
python3 summarize.py logs/sample_idle.tsv
echo "=== S1_RAPID_RESIZE $(date -Is)"
echo "MODE_BEFORE=$(xrandr --current | sed -n '2p')"
scrot -o shots/s1_before.png; echo "SCROT_BEFORE_RC=$?"
python3 sample_proc.py logs/sample_resize.tsv 18 1 kwin_x11 plasmashell canopy-classic- > logs/sample_resize.out 2>&1 & SPID=$!
timeout 16 gdbus monitor --session --dest org.kde.KWin > logs/kwin_signals_resize.log 2>&1 & GMON=$!
for i in $(seq 1 12); do
  case $((i % 3)) in 1) M=1600x900;; 2) M=1366x768;; 0) M=1920x1080;; esac
  xrandr --output VGA-1 --mode $M >/dev/null 2>&1
  echo "STEP=$i MODE=$M ACTUAL=$(xrandr --current | sed -n '2p') APP_ALIVE=$(pgrep -f '/build/canopy-classic-spike' | head -1)"
  sleep 0.4
done
./dbus_gdbus_probe 24 > logs/dbus_probe_resize.stdout 2> logs/dbus_probe_resize.stderr; echo "DBUS_UNDER_RESIZE_RC=$?"
wait $GMON; echo "KWIN_MONITOR_RC=$?"; echo "KWIN_SIGNAL_LINES=$(wc -l < logs/kwin_signals_resize.log)"
head -6 logs/kwin_signals_resize.log
wait $SPID; echo "SAMPLE_RC=$?"
restore_fb
echo "MODE_AFTER=$(xrandr --current | sed -n '2p')"
scrot -o shots/s1_after.png; echo "SCROT_AFTER_RC=$?"
python3 summarize.py logs/sample_resize.tsv
echo "=== S2_KWIN_RECONFIGURE_AND_RESTART $(date -Is)"
KW_BEFORE=$(pgrep -x kwin_x11 | head -1); echo "KW_BEFORE=$KW_BEFORE"
timeout 15 gdbus call --session --dest org.kde.KWin --object-path /KWin --method org.kde.KWin.reconfigure 2>&1; echo "RECONFIGURE_RC=$?"
sleep 2
scrot -o shots/s2_reconfigured.png; echo "SCROT_RECONFIG_RC=$?"
timeout 60 systemctl --user restart plasma-kwin_x11.service 2>&1; echo "KW_RESTART_RC=$?"
sleep 6
KW_AFTER=$(pgrep -x kwin_x11 | head -1); echo "KW_AFTER=$KW_AFTER"
if [ -z "$KW_AFTER" ]; then timeout 30 systemctl --user start plasma-kwin_x11.service; sleep 4; KW_AFTER=$(pgrep -x kwin_x11 | head -1); echo "KW_RECOVERED=$KW_AFTER"; fi
echo "XRANDR_AFTER_KW=$(xrandr --current | sed -n '2p')"
scrot -o shots/s2_after.png; echo "SCROT_KW_AFTER_RC=$?"
echo "=== S3_PLASMASHELL_RESTART $(date -Is)"
PS_BEFORE=$(pgrep -x plasmashell | head -1); echo "PS_BEFORE=$PS_BEFORE"
timeout 60 systemctl --user restart plasma-plasmashell.service 2>&1; echo "PLASMA_RESTART_RC=$?"
sleep 8
PS_AFTER=$(pgrep -x plasmashell | head -1); echo "PS_AFTER=$PS_AFTER"
if [ -z "$PS_AFTER" ]; then timeout 30 systemctl --user start plasma-plasmashell.service; sleep 4; PS_AFTER=$(pgrep -x plasmashell | head -1); echo "PS_RECOVERED=$PS_AFTER"; fi
scrot -o shots/s3_after.png; echo "SCROT_PLASMA_AFTER_RC=$?"
echo "PROCS_AFTER"; pgrep -a -x kwin_x11; pgrep -a -x plasmashell; pgrep -a -f '/build/canopy-classic-spike' | grep -v bash || true
echo "=== STRESS_PART1_END $(date -Is)"
} 2>&1 | tee logs/stress_part1.log
