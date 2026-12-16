#!/usr/bin/env bash
set -uo pipefail
echo "=== plasma/kwin dpkg ==="
dpkg-query -W -f='${Package} ${Version}\n' 2>/dev/null | grep -iE '^(plasma|kwin|kubuntu|kde)' | head -30 || true
echo "=== kwin binaries ==="
ls /usr/bin/kwin* 2>/dev/null | head -20 || true
echo "=== session scripts ==="
ls /usr/share/xsessions/ /usr/share/wayland-sessions/ 2>/dev/null | head -20 || true
echo "=== screenshot tools ==="
for t in scrot import grim maim xwd convert; do printf '%s=' "$t"; command -v "$t" 2>/dev/null || echo MISSING; done
