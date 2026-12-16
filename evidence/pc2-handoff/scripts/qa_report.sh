#!/usr/bin/env bash
L=/home/cdxbuild/cdx-evidence/qa259b941
echo "=== activation ==="; cat "$L/activate.log" 2>/dev/null | tail -5
echo "=== minimize state ==="; cat "$L/minimize-state.txt" 2>/dev/null
echo "=== restore ==="; cat "$L/restore.log" 2>/dev/null | tail -5
echo "=== maximize state ==="; cat "$L/maximize-state.txt" 2>/dev/null
echo "=== relaunch ==="; cat "$L/relaunch.txt" 2>/dev/null
echo "=== perf artifacts ==="; ls -1 "$L"/perf.* 2>/dev/null | head -20
echo "=== baseline summary ==="; for f in "$L"/perf.baseline.*.json; do echo "FILE=$f"; grep -E '"status"|"rss|"pss|"cpu|"count|"method"' "$f" 2>/dev/null | head -25; done
echo "=== cdx summary ==="; for f in "$L"/perf.cdx.*.json; do echo "FILE=$f"; grep -E '"status"|"rss|"pss|"cpu|"count|"method"' "$f" 2>/dev/null | head -25; done
echo "=== final screenshot ==="; sha256sum "$L/cdx-qa-final.png" 2>/dev/null
