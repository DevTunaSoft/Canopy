#!/usr/bin/env bash
set -uo pipefail
PIN=812e720f0a1d3b655b3d090b4ba962a9e6589f6c
SRC=/home/cdxbuild/CDX-src
cd "$SRC" || exit 1
export PATH="$HOME/.cargo/bin:$PATH"
git fetch -q origin integration/canopy-plasma6-20261127
git checkout -q "$PIN" || exit 1
grep -qxF 'build-startup/' .git/info/exclude || echo 'build-startup/' >> .git/info/exclude
echo "HEAD=$(git rev-parse HEAD)"
echo "STATUS=[$(git status --porcelain | head -5)]"
echo "=== rebuild in-source fixture at new pin ==="
cmake -S prototype/classic -B build-startup -G Ninja -DCMAKE_BUILD_TYPE=Release -Wno-author >/home/cdxbuild/cdx-evidence/build-startup-812e-configure.log 2>&1 && \
cmake --build build-startup --parallel 2 >/home/cdxbuild/cdx-evidence/build-startup-812e-build.log 2>&1 && echo IN_SOURCE_BUILD_OK
sha256sum build-startup/canopy-classic-spike
echo "STATUS_AFTER=[$(git status --porcelain | head -5)]"
