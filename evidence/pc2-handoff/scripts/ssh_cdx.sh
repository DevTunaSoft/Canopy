#!/usr/bin/env bash
# Host-side helper: run a command in the CDX guest over the pinned SSH key.
# Usage: ssh_cdx.sh 'command ...'
set -euo pipefail
OPS='C:/Users/X2/CDX-ops'
exec ssh \
  -i "$OPS/keys/cdx_plasma6_ed25519" \
  -o IdentitiesOnly=yes \
  -o UserKnownHostsFile="$OPS/keys/known_hosts_cdx" \
  -o StrictHostKeyChecking=yes \
  -o ConnectTimeout=20 \
  -p 2222 cdxbuild@127.0.0.1 "$@"
