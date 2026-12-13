#!/usr/bin/env bash
# Quick Controls first-open campaign. One binary per arm, env-only differences
# where an arm is a behaviour switch, alternating labels inside every cycle,
# label order reversed as a control. Not part of the test suite: this is the
# recording script for the evidence file.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
# Native python must receive native paths (MSYS does not translate argv).
MS="$(cygpath -m "$HERE")"
STATE="$MS/raw/state-$(date +%H%M%S)"
OUT="$MS/raw"
BIN="$(cygpath -m "$ROOT/build-measure/canopy-classic-spike.exe")"
mkdir -p "$OUT" "$STATE"

compilers() { ps -ef | grep -E "[c]make --build|[n]inja |[c]c1plus|[q]mlcachegen" | grep -v grep; }
load() { powershell -NoProfile -Command \
  "(Get-CimInstance Win32_Processor).LoadPercentage" | tr -d '\r'; }
phase() {
  echo "=== $1"
  if compilers | head -1 | grep -q .; then
    echo "REFUSING: a build is running on this host:"; compilers | head -5; exit 1
  fi
  echo "load% $(load)"
}

phase "quick controls first open, 118 ms claim, 0 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 0 --binary trunk="$BIN" \
  --runs 6 --warmup 1 --state-dir "$STATE/q0" \
  --json-out "$OUT/qc-open-0.json" --decompose

phase "quick controls first open, 200 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 200 --binary trunk="$BIN" \
  --runs 8 --warmup 1 --state-dir "$STATE/q2" \
  --json-out "$OUT/qc-open-200.json" --decompose

phase "quick controls first open, 800 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 800 --binary trunk="$BIN" \
  --runs 6 --warmup 1 --state-dir "$STATE/q8" \
  --json-out "$OUT/qc-open-800.json" --decompose

phase "settings first open (regression guard)"
python3 "$MS/measure.py" --mode open --panel settings \
  --open-delay-ms 200 --binary trunk="$BIN" \
  --runs 6 --warmup 1 --state-dir "$STATE/s2" \
  --json-out "$OUT/settings-open-200.json"

echo "=== done"
