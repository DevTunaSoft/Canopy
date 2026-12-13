#!/usr/bin/env bash
# Final campaign: the shipped tree, one binary, one label. Three open delays so
# the answer does not depend on when the key arrives, Settings as the negative
# control (nothing here touches its path), and startup as the frame.first
# regression guard. Load is sampled by measure.py after every run.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
MS="$(cygpath -m "$HERE")"
STATE="$MS/raw/final-$(date +%H%M%S)"
OUT="$MS/raw"
BIN="$(cygpath -m "$HERE/../../../build-measure/canopy-classic-spike.exe")"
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

phase "quick controls first open, 200 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 200 --binary trunk="$BIN" \
  --runs 8 --warmup 1 --state-dir "$STATE/f200" \
  --json-out "$OUT/final-qc-200.json" --decompose

phase "quick controls first open, 0 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 0 --binary trunk="$BIN" \
  --runs 8 --warmup 1 --state-dir "$STATE/f0" \
  --json-out "$OUT/final-qc-0.json"

phase "quick controls first open, 800 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 800 --binary trunk="$BIN" \
  --runs 6 --warmup 1 --state-dir "$STATE/f800" \
  --json-out "$OUT/final-qc-800.json"

phase "settings first open, 200 ms (negative control)"
python3 "$MS/measure.py" --mode open --panel settings \
  --open-delay-ms 200 --binary trunk="$BIN" \
  --runs 6 --warmup 1 --state-dir "$STATE/fsettings" \
  --json-out "$OUT/final-settings-200.json"

phase "startup to frame.first (regression guard)"
python3 "$MS/measure.py" --mode startup --binary trunk="$BIN" \
  --runs 8 --warmup 1 --state-dir "$STATE/fstart" \
  --json-out "$OUT/final-startup.json"

echo "=== done"
