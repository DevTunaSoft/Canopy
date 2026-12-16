#!/usr/bin/env bash
set -uo pipefail
PIN=812e720f0a1d3b655b3d090b4ba962a9e6589f6c
SRC=/home/cdxbuild/package-src-812e
OUT=/home/cdxbuild/cdx-evidence/package-812e720f
PKG="$OUT/dist/org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz"
cd "$SRC" || exit 1
echo "=== package verify ==="
python3 tools/native/build_baseline.py --source "$SRC" --out "$OUT" \
  --source-sha "$PIN" --tree-sha "$(git rev-parse "$PIN^{tree}")" \
  --verify "$PKG" 2>&1 | tee "$OUT/package-verify.log"
echo "VERIFY_EXIT=${PIPESTATUS[0]}"
echo "=== package manifest key fields ==="
python3 - "$OUT/MANIFEST.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
for k in ('schema','package_version','source','binary','build','artifact'):
    if k in d: print(k, json.dumps(d[k], sort_keys=True)[:700])
PY
echo "=== kpackagetool6 ==="
command -v kpackagetool6 || echo MISSING
