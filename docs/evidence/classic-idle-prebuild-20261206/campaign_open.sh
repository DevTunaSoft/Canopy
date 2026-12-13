#!/usr/bin/env bash
# The first-open half of the campaign, run when the host has no compiler on it.
# A sibling agent builds on this box; each phase waits for a quiet moment
# instead of measuring through someone else's -j12.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
MS="$(cygpath -m "$HERE")"
STATE="$MS/raw/state-open-$(date +%H%M%S)"
OUT="$MS/raw"
BIN="$(cygpath -m "$ROOT/build-startup/canopy-classic-spike.exe")"
mkdir -p "$OUT" "$STATE"
ARM=(--binary warm="$BIN" --binary lazy="$BIN"
     --env-for lazy:CANOPY_STARTUP_WARM_OFF=1)

busy() { ps -ef | grep -E "[c]make --build|[n]inja |[c]c1plus" | grep -v grep; }
wait_quiet() {
  for _ in $(seq 1 80); do busy | head -1 | grep -q . || return 0; sleep 15; done
  echo "REFUSING: host never went quiet"; exit 1
}

run_phase() {
  local name="$1"; shift
  wait_quiet
  echo "=== $name (load $(powershell -NoProfile -Command \
    "(Get-CimInstance Win32_Processor).LoadPercentage" | tr -d '\r')%)"
  python3 "$MS/measure.py" "$@" || echo "PHASE FAILED: $name"
}

run_phase "settings open at 0 ms" --mode open --panel settings \
  --open-delay-ms 0 "${ARM[@]}" --runs 8 --state-dir "$STATE/o1" \
  --json-out "$OUT/open-settings-0.json"
run_phase "settings dock click at 200 ms" --mode open --panel settings_dock \
  --open-delay-ms 200 "${ARM[@]}" --runs 8 --state-dir "$STATE/o2" \
  --json-out "$OUT/open-settings-dock-200.json"
run_phase "quick controls open at 200 ms" --mode open --panel quick_controls \
  --open-delay-ms 200 "${ARM[@]}" --runs 8 --state-dir "$STATE/o3" \
  --json-out "$OUT/open-qc-200.json"
run_phase "settings dock click at 800 ms (both warm)" --mode open \
  --panel settings_dock --open-delay-ms 800 "${ARM[@]}" --runs 8 \
  --state-dir "$STATE/o4" --json-out "$OUT/open-settings-dock-800.json"
run_phase "quick controls open at 800 ms (both warm)" --mode open \
  --panel quick_controls --open-delay-ms 800 "${ARM[@]}" --runs 8 \
  --state-dir "$STATE/o5" --json-out "$OUT/open-qc-800.json"
run_phase "control: one binary, two labels" --mode open --panel settings_dock \
  --open-delay-ms 200 --binary controlA="$BIN" --binary controlB="$BIN" \
  --runs 6 --state-dir "$STATE/c1" --json-out "$OUT/control-labels.json"
echo "=== done"
