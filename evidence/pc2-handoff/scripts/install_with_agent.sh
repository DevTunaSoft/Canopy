#!/usr/bin/env bash
# Final guest provisioning: autoinstall with a root-owned control agent on the
# isolated host-only network, then wait for the agent to answer.
set -uo pipefail
OPS='C:/Users/X2/CDX-ops'
VB='/c/Program Files/Oracle/VirtualBox/VBoxManage.exe'
VM='cdx-plasma6'
TPL="$OPS/preseed/cdx-ubuntu-autoinstall-http.cfg"
LOG="$OPS/logs/final-install.log"
exec > >(tee "$LOG") 2>&1

"$VB" controlvm "$VM" poweroff >/dev/null 2>&1 || true
sleep 8
"$VB" unattended install "$VM" \
  --iso="$OPS/iso/ubuntu-26.04.1-live-server-amd64.iso" \
  --user=cdxbuild --full-user-name='CDX Build' \
  --user-password-file="$OPS/keys/cdx-guest-password.txt" \
  --admin-password-file="$OPS/keys/cdx-guest-password.txt" \
  --hostname=cdx-plasma6.cdx.local --locale=en_US --country=US \
  --time-zone=America/Los_Angeles --install-additions \
  --additions-iso='C:/Program Files/Oracle/VirtualBox/VBoxGuestAdditions.iso' \
  --script-template="$TPL" \
  --extra-install-kernel-parameters='autoinstall ds=nocloud\;s=/cdrom/ console=ttyS0,115200' \
  --start-vm=none 2>&1 | grep -iE 'ready to be started|error' | head -4
"$VB" startvm "$VM" --type headless 2>&1 | tail -2

sleep 150
COUNT=$(grep -ciE 'subiquity' "$OPS/logs/cdx-plasma6-com1.log" 2>/dev/null || echo 0)
if [ "$COUNT" -lt 5 ]; then
  echo "INITRD_STALL power-cycling (subiquity_lines=$COUNT)"
  "$VB" controlvm "$VM" poweroff >/dev/null 2>&1 || true
  sleep 8
  "$VB" startvm "$VM" --type headless 2>&1 | tail -2
fi

for i in $(seq 1 80); do
  if curl -fsS --max-time 5 http://192.168.56.10:8000/ping 2>/dev/null | grep -q '^ok$'; then
    echo "AGENT_READY after $((i*15))s"
    curl -fsS --max-time 20 'http://192.168.56.10:8000/exec/'
    exit 0
  fi
  sleep 15
done
echo AGENT_TIMEOUT
exit 1
