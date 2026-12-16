#!/usr/bin/env bash
# Execute a command as root inside the isolated CDX guest via its control agent.
# Usage: guest_exec.sh 'command ...'
set -euo pipefail
CMD="${1:?command required}"
B64=$(printf '%s' "$CMD" | base64 -w0)
curl -fsS --max-time 900 "http://192.168.56.10:8000/exec/$B64"
