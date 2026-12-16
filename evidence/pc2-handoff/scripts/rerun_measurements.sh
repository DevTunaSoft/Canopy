#!/usr/bin/env bash
set -uo pipefail
L=/home/cdxbuild/cdx-evidence/qa812e720f
mkdir -p "$L"
export PATH="$HOME/.cargo/bin:$PATH" DISPLAY=:99 XDG_RUNTIME_DIR=/run/user/1000
export XDG_SESSION_TYPE=x11 QT_QPA_PLATFORM=xcb DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/cdx-bus-99
pkill -f canopy-classic-spike 2>/dev/null || true
sleep 3
echo "=== baseline 45s ==="
CDX_PIN_SHA=812e720f0a1d3b655b3d090b4ba962a9e6589f6c bash /home/cdxbuild/perf_capture.sh baseline 45 3 "$L/perf" >"$L/baseline.log" 2>&1
grep -E 'sample_rows|capture_status' "$L"/perf.baseline.*.meta | tail -3
echo "=== launch app ==="
nohup /home/cdxbuild/CDX-src/build-startup/canopy-classic-spike >"$L/app.log" 2>&1 &
sleep 10
pgrep -af canopy-classic-spike | head -2
echo "=== cdx 45s ==="
CDX_PIN_SHA=812e720f0a1d3b655b3d090b4ba962a9e6589f6c bash /home/cdxbuild/perf_capture.sh cdx 45 3 "$L/perf" >"$L/cdx.log" 2>&1
grep -E 'sample_rows|capture_status' "$L"/perf.cdx.*.meta | tail -3
echo "=== summaries ==="
for f in "$L"/perf.*.json; do echo "FILE=$f"; grep -E '"capture_status"|"status": "OK"|"rss_kib"|"pss_kib"|"cpu_pct"|"peak' "$f" | head -20; done
pkill -f canopy-classic-spike 2>/dev/null || true
echo MEASURE_DONE
