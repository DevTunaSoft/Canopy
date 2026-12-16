#!/usr/bin/env bash
set -uo pipefail
OUT=/home/cdxbuild/cdx-evidence/gates-812e720f
mkdir -p "$OUT"
export PATH="$HOME/.cargo/bin:$PATH"
cd /home/cdxbuild/CDX-src || exit 1
printf '=== rust tests ===\n'
(cd rust && cargo test --locked 2>&1) | tee "$OUT/rust-tests.log"
echo "RUST_EXIT=${PIPESTATUS[0]}" | tee -a "$OUT/rust-tests.log"
printf '=== qt compiled tests ===\n'
bash tools/ci/run_qt_tests.sh --require-toolchain --jobs 2 --no-lock \
  --artifacts "$OUT/qt-artifacts" --build-dir "$OUT/qt-build" 2>&1 | tee "$OUT/qt-tests.log"
echo "QT_EXIT=${PIPESTATUS[0]}" | tee -a "$OUT/qt-tests.log"
