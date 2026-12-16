#!/usr/bin/env bash
# One-time guest access repair via the isolated control agent, then verify SSH.
set -euo pipefail
OPS='C:/Users/X2/CDX-ops'
PUB=$(cat "$OPS/keys/cdx_plasma6_ed25519.pub")

echo "=== agent ping ==="
curl -fsS --max-time 10 http://192.168.56.10:8000/ping

CMD="mkdir -p /home/cdxbuild/.ssh /root/.ssh && \
printf '%s\n' '$PUB' > /home/cdxbuild/.ssh/authorized_keys && \
printf '%s\n' '$PUB' > /root/.ssh/authorized_keys && \
chown -R cdxbuild:cdxbuild /home/cdxbuild/.ssh && \
chown -R root:root /root/.ssh && \
chmod 700 /home/cdxbuild/.ssh /root/.ssh && \
chmod 600 /home/cdxbuild/.ssh/authorized_keys /root/.ssh/authorized_keys && \
printf '%s\n' 'cdxbuild ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/cdxbuild && \
chmod 440 /etc/sudoers.d/cdxbuild && \
printf '%s\n' '/etc/sudoers.d/cdxbuild installed'"

B64=$(printf '%s' "$CMD" | base64 -w0)
curl -fsS --max-time 60 "http://192.168.56.10:8000/exec/$B64"

echo "=== direct SSH over host-only ==="
ssh-keygen -R '192.168.56.10' -f "$OPS/keys/known_hosts_hostonly" >/dev/null 2>&1 || true
timeout 40 ssh -i "$OPS/keys/cdx_plasma6_ed25519" -o IdentitiesOnly=yes \
  -o StrictHostKeyChecking=no -o UserKnownHostsFile="$OPS/keys/known_hosts_hostonly" \
  -o ConnectTimeout=10 cdxbuild@192.168.56.10 \
  'whoami; hostname; sudo -n whoami; head -2 /etc/os-release; findmnt -no SOURCE /'
echo "GUEST_ACCESS_OK"
