#!/usr/bin/env bash
# One campaign, in order, with a host-load check between phases.
# Not part of the test suite: it is the recording script for the evidence file.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
# Native python must receive native paths (MSYS does not translate argv).
MS="$(cygpath -m "$HERE")"
STATE="$MS/raw/state-$(date +%H%M%S)"
OUT="$MS/raw"
BIN="$(cygpath -m "$ROOT/build-startup/canopy-classic-spike.exe")"
mkdir -p "$OUT" "$STATE"

# Arms are ONE binary under two labels: the only difference is
# CANOPY_STARTUP_WARM_OFF, so every delta is a property of the change and not
# of a rebuild.
ARM=(--binary warm="$BIN" --binary lazy="$BIN"
     --env-for lazy:CANOPY_STARTUP_WARM_OFF=1)

compilers() { ps -ef | grep -E "[c]make --build|[n]inja |[c]c1plus" | grep -v grep; }
phase() {
  echo "=== $1"
  if compilers | head -1 | grep -q .; then
    echo "REFUSING: a build is running on this host:"; compilers | head -5; exit 1
  fi
  powershell -NoProfile -Command \
    "(Get-CimInstance Win32_Processor).LoadPercentage" | tr -d '\r' | sed 's/^/load% /'
}

phase "startup, warm vs lazy"
python3 "$MS/measure.py" --mode startup "${ARM[@]}" \
  --runs 8 --state-dir "$STATE/s1" --json-out "$OUT/startup-warm-lazy.json"

phase "startup, reversed label order (control)"
python3 "$MS/measure.py" --mode startup "${ARM[@]}" --reverse \
  --runs 8 --state-dir "$STATE/s2" --json-out "$OUT/startup-lazy-warm.json"

phase "settings open at 0 ms (open wins the race)"
python3 "$MS/measure.py" --mode open --panel settings --open-delay-ms 0 \
  "${ARM[@]}" --runs 8 --state-dir "$STATE/o1" \
  --json-out "$OUT/open-settings-0.json"

phase "settings dock click at 200 ms after first frame"
python3 "$MS/measure.py" --mode open --panel settings_dock --open-delay-ms 200 \
  "${ARM[@]}" --runs 8 --state-dir "$STATE/o2" \
  --json-out "$OUT/open-settings-dock-200.json"

phase "quick controls open at 200 ms after first frame"
python3 "$MS/measure.py" --mode open --panel quick_controls --open-delay-ms 200 \
  "${ARM[@]}" --runs 8 --state-dir "$STATE/o3" \
  --json-out "$OUT/open-qc-200.json"

phase "same-binary control: warm under two labels"
python3 "$MS/measure.py" --mode open --panel settings_dock --open-delay-ms 200 \
  --binary controlA="$BIN" --binary controlB="$BIN" \
  --runs 6 --state-dir "$STATE/c1" --json-out "$OUT/control-labels.json"

echo "=== done"
compilers | head -3
