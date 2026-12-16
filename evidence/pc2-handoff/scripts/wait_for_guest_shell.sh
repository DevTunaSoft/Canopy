#!/usr/bin/env bash
set -uo pipefail
OPS='C:/Users/X2/CDX-ops'
VB='/c/Program Files/Oracle/VirtualBox/VBoxManage.exe'
sleep 180
N=$(grep -ciE 'subiquity' "$OPS/logs/cdx-plasma6-com1.log" 2>/dev/null || true)
N=${N:-0}
N=$(echo "$N" | head -1)
echo "SUBIQUITY_LINES=$N"
if [ "$N" -lt 5 ]; then
  echo INITRD_STALL_POWER_CYCLE
  "$VB" controlvm cdx-plasma6 poweroff >/dev/null 2>&1 || true
  sleep 8
  "$VB" startvm cdx-plasma6 --type headless 2>&1 | tail -1
fi
for i in $(seq 1 40); do
  if netstat -an 2>/dev/null | grep -q '192.168.68.75:4444 .*ESTABLISHED'; then
    echo "GUEST_SHELL_CONNECTED after $((i*15))s"
    exit 0
  fi
  sleep 15
done
echo GUEST_SHELL_TIMEOUT
exit 1
