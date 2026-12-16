#!/usr/bin/env bash
set -uo pipefail
PIN=812e720f0a1d3b655b3d090b4ba962a9e6589f6c
SRC=/home/cdxbuild/package-src-812e
OUT=/home/cdxbuild/cdx-evidence/package-812e720f
BIN=/home/cdxbuild/cdx-evidence/campaign-812e720f/canopy-classic-spike
mkdir -p "$OUT"
if [ ! -d "$SRC/.git" ]; then
  git clone https://github.com/DevTunaSoft/Canopy.git "$SRC" >"$OUT/clone.log" 2>&1 || exit 1
  git -C "$SRC" checkout -q "$PIN" || exit 1
fi
HEADSHA=$(git -C "$SRC" rev-parse HEAD)
[ "$HEADSHA" = "$PIN" ] || { echo "PIN_MISMATCH $HEADSHA"; exit 2; }
[ -z "$(git -C "$SRC" status --porcelain)" ] || { echo DIRTY_PACKAGE_SOURCE; exit 3; }
cd "$SRC" || exit 1
TREE=$(git rev-parse "$PIN^{tree}")
echo "TREE=$TREE"
python3 tools/native/build_baseline.py --source "$SRC" --out "$OUT" \
  --source-sha "$PIN" --tree-sha "$TREE" \
  --emit-source-id "$SRC/SOURCE_ID.json" >"$OUT/source-id.log" 2>&1
echo "SOURCE_ID_EXIT=$?"
python3 tools/native/build_baseline.py \
  --source "$SRC" --out "$OUT" \
  --source-sha "$PIN" --tree-sha "$TREE" \
  --binary "$BIN" 2>&1 | tee "$OUT/package-build.log"
echo "PACKAGE_EXIT=${PIPESTATUS[0]}"
echo "=== outputs ==="
find "$OUT" -maxdepth 2 -type f -printf '%f %s\n' | head -30
