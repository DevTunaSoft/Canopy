#!/usr/bin/env bash
# Run on the host once the Ubuntu Server 26.04.1 ISO is fully downloaded.
# Swaps the VM's DVD, verifies the ISO hash, prepares Subiquity autoinstall
# and boots the VM headless. Password is read from a host-local file and is
# never echoed by this script.
set -euo pipefail
OPS='C:/Users/X2/CDX-ops'
VB='/c/Program Files/Oracle/VirtualBox/VBoxManage.exe'
VM='cdx-plasma6'
ISO="$OPS/iso/ubuntu-26.04.1-live-server-amd64.iso"
EXPECTED='cc8a95cde20f6ced61a322420de00f10cc3c90ced545daa46cb9c1a117f1d927'
EXPECTED_SIZE=2927861760
LOG="$OPS/logs/ubuntu-server-autoinstall.log"

SIZE=$(stat -c '%s' "$ISO")
if [ "$SIZE" != "$EXPECTED_SIZE" ]; then
  echo "ISO_SIZE_FAIL size=$SIZE expected=$EXPECTED_SIZE"; exit 2
fi
ACTUAL=$(sha256sum "$ISO" | awk '{print $1}')
if [ "$ACTUAL" != "$EXPECTED" ]; then
  echo "ISO_HASH_FAIL actual=$ACTUAL expected=$EXPECTED"; exit 3
fi
echo "ISO_VERIFIED sha256=$ACTUAL size=$SIZE"

STATE=$("$VB" showvminfo "$VM" --machinereadable | grep '^VMState=' | tr -d '"')
if [ "${STATE#VMState=}" != poweroff ]; then
  echo "VM_NOT_POWERED_OFF $STATE"; exit 4
fi

"$VB" storageattach "$VM" --storagectl 'IDE Controller' --port 0 --device 0 --type dvddrive --medium none
"$VB" storageattach "$VM" --storagectl 'IDE Controller' --port 0 --device 0 --type dvddrive --medium "$ISO"
"$VB" modifyvm "$VM" --boot1 dvd --boot2 disk --boot3 none --boot4 none

"$VB" unattended install "$VM" \
  --iso="$ISO" \
  --user=cdxbuild --full-user-name='CDX Build' \
  --user-password-file="$OPS/keys/cdx-guest-password.txt" \
  --admin-password-file="$OPS/keys/cdx-guest-password.txt" \
  --hostname=cdx-plasma6.cdx.local --locale=en_US --country=US \
  --time-zone=America/Los_Angeles \
  --install-additions --additions-iso='C:/Program Files/Oracle/VirtualBox/VBoxGuestAdditions.iso' \
  --script-template="$OPS/preseed/cdx-ubuntu-autoinstall-user-data" \
  --start-vm=none 2>&1 | grep -viE 'password' | tee "$LOG"
echo "AUTOINSTALL_PREP_EXIT=${PIPESTATUS[0]}"

"$VB" startvm "$VM" --type headless
echo "VM_STARTED $(date -u +%FT%TZ)"
