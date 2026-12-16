#!/usr/bin/env bash
# One-time host material + VM definition for the CDX Plasma 6 guest.
# Does NOT start the VM and does NOT run an unattended install.
set -euo pipefail
OPS='C:/Users/X2/CDX-ops'
VB='/c/Program Files/Oracle/VirtualBox/VBoxManage.exe'
TPL='/c/Program Files/Oracle/VirtualBox/UnattendedTemplates/ubuntu_preseed.cfg'
VM='cdx-plasma6'
ISO="$OPS/iso/kubuntu-26.04.1-desktop-amd64.iso"
NET='VirtualBox Host-Only Ethernet Adapter'

mkdir -p "$OPS/keys" "$OPS/vms/cdx-plasma6" "$OPS/preseed" "$OPS/logs"
cp -n "$OPS/secrets/cdx_guest_ed25519" "$OPS/keys/cdx_plasma6_ed25519"
cp -n "$OPS/secrets/cdx_guest_ed25519.pub" "$OPS/keys/cdx_plasma6_ed25519.pub"
if [ ! -s "$OPS/keys/cdx-guest-password.txt" ]; then
  python -c 'import secrets,string; print("".join(secrets.choice(string.ascii_letters+string.digits) for _ in range(24)),end="")' > "$OPS/keys/cdx-guest-password.txt"
fi
chmod 600 "$OPS/keys/cdx-guest-password.txt" 2>/dev/null || true

# Copy the shipped template and fold host-key authorization into its existing
# late_command (a second d-i preseed/late_command would override the first).
cp "$TPL" "$OPS/preseed/cdx-ubuntu-preseed.cfg"
python - "$OPS/preseed/cdx-ubuntu-preseed.cfg" "$OPS/keys/cdx_plasma6_ed25519.pub" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
pub = Path(sys.argv[2]).read_text().strip()
s = p.read_text()
old = ' && /bin/bash /root/vboxpostinstall.sh --preseed-late-command'
assert old in s, 'stock late_command anchor missing'
add = (" ; in-target sh -c 'mkdir -p /home/cdxbuild/.ssh && "
       'printf "%s\\n" "' + pub + '" > /home/cdxbuild/.ssh/authorized_keys && '
       'chmod 700 /home/cdxbuild/.ssh && chmod 600 /home/cdxbuild/.ssh/authorized_keys && '
       'chown -R cdxbuild:cdxbuild /home/cdxbuild/.ssh\'')
s = s.replace(old, old + add, 1)
p.write_text(s)
print('PRESEED_OK anchor_replaced=1 pub_chars=%d' % len(pub))
PY

# VM definition (headless; no install, no boot).
if "$VB" showvminfo "$VM" >/dev/null 2>&1; then
  echo "VM_EXISTS $VM (leaving definition untouched)"
else
  "$VB" createvm --name "$VM" --ostype Ubuntu_64 --register --basefolder 'C:/Users/X2/CDX-ops/vms'
  "$VB" createhd --filename 'C:/Users/X2/CDX-ops/vms/cdx-plasma6/cdx-plasma6.vdi' --size 81920 --format VDI --variant Standard
  "$VB" storagectl "$VM" --name 'SATA Controller' --add sata --controller IntelAhci --bootable on
  "$VB" storageattach "$VM" --storagectl 'SATA Controller' --port 0 --device 0 --type hdd --medium 'C:/Users/X2/CDX-ops/vms/cdx-plasma6/cdx-plasma6.vdi'
  "$VB" storagectl "$VM" --name 'IDE Controller' --add ide
  "$VB" storageattach "$VM" --storagectl 'IDE Controller' --port 0 --device 0 --type dvddrive --medium "$ISO"
  "$VB" modifyvm "$VM" --memory 4096 --cpus 4 --vram 128 --graphicscontroller vmsvga \
    --ioapic on --rtcuseutc on --boot1 dvd --boot2 disk --boot3 none --boot4 none \
    --nic1 nat --nic2 hostonly --hostonlyadapter2 "$NET" \
    --natpf1 'guestssh,tcp,127.0.0.1,2222,,22'
  echo "VM_CREATED $VM"
fi
echo "=== key fingerprint (public) ==="
ssh-keygen -lf "$OPS/keys/cdx_plasma6_ed25519.pub"
echo "=== VM summary ==="
"$VB" showvminfo "$VM" --machinereadable | grep -iE '^VMState=|^memory=|^cpus=|^graphicscontroller=|^natpf1=|^hostonlyadapter2=|^BootDevice' || true
