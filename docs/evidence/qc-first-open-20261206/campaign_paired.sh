#!/usr/bin/env bash
# Paired campaign: baseline (trunk 45f17c87 + measurement marks) against the
# same tree with the one product change. Both binaries carry the same stage
# marks, so every number is comparable; labels alternate inside every cycle and
# the second phase reverses the label order as a control.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
MS="$(cygpath -m "$HERE")"
STATE="$MS/raw/paired-$(date +%H%M%S)"
OUT="$MS/raw"
BASE="$(cygpath -m "$HERE/../../../build-baseline/canopy-classic-spike.exe")"
FIX="$(cygpath -m "$HERE/../../../build-measure/canopy-classic-spike.exe")"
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

ARM=(--binary base="$BASE" --binary fix="$FIX")

phase "quick controls first open, 200 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 200 "${ARM[@]}" \
  --runs 8 --warmup 1 --state-dir "$STATE/p200" \
  --json-out "$OUT/paired-qc-200.json" --decompose

phase "same, label order reversed (control)"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 200 "${ARM[@]}" --reverse \
  --runs 8 --warmup 1 --state-dir "$STATE/p200r" \
  --json-out "$OUT/paired-qc-200-reversed.json"

phase "quick controls first open, 0 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 0 "${ARM[@]}" \
  --runs 8 --warmup 1 --state-dir "$STATE/p0" \
  --json-out "$OUT/paired-qc-0.json"

phase "quick controls first open, 800 ms after frame.first"
python3 "$MS/measure.py" --mode open --panel quick_controls \
  --open-delay-ms 800 "${ARM[@]}" \
  --runs 6 --warmup 1 --state-dir "$STATE/p800" \
  --json-out "$OUT/paired-qc-800.json"

phase "settings first open, 200 ms (negative control: no probe on this path)"
python3 "$MS/measure.py" --mode open --panel settings \
  --open-delay-ms 200 "${ARM[@]}" \
  --runs 6 --warmup 1 --state-dir "$STATE/psettings" \
  --json-out "$OUT/paired-settings-200.json"

phase "startup to frame.first (regression guard)"
python3 "$MS/measure.py" --mode startup "${ARM[@]}" \
  --runs 8 --warmup 1 --state-dir "$STATE/pstart" \
  --json-out "$OUT/paired-startup.json"

echo "=== done"
