#!/usr/bin/env bash
# Run INSIDE the Kubuntu 26.04 guest after SSH identity is pinned.
# Installs verified build dependencies, the repo-pinned Rust toolchain, and
# clones the exact campaign commit. Records actual versions; invents nothing.
set -euo pipefail
PIN='259b94127b6f6a0c5aed48f0dfc5c59450ef02f7'
SRC='/home/cdxbuild/CDX-src'
EVID='/home/cdxbuild/cdx-evidence/provision'
mkdir -p "$EVID" /home/cdxbuild/cdx-evidence
export DEBIAN_FRONTEND=noninteractive

sudo -n apt-get update 2>&1 | tee "$EVID/apt-update.log"
PKGS='build-essential cmake ninja-build git pkg-config curl ca-certificates
qt6-base-dev qt6-base-dev-tools qt6-declarative-dev qt6-declarative-dev-tools
qml6-module-qtquick qml6-module-qtquick-controls qml6-module-qtquick-layouts
qml6-module-qtquick-window qml6-module-qtquick-templates qml6-module-qtqml
qml6-module-qtqml-workerscript qt6-svg-dev libqt6svg6 libglib2.0-dev
desktop-file-utils xvfb scrot x11-utils kubuntu-desktop python3 python3-pip'
sudo -n apt-get install -y --no-install-recommends $PKGS 2>&1 | tee "$EVID/apt-install.log"

# The repo pins rustc 1.100.1 in rust/rust-toolchain.toml; Ubuntu 26.04 apt
# offers 1.93.1/1.97.1, which do not satisfy it. Install the exact pin via
# rustup rather than weakening the pin or using a wrong apt compiler.
if ! command -v rustup >/dev/null 2>&1; then
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs -o "$EVID/rustup-init.sh"
  sh "$EVID/rustup-init.sh" -y --default-toolchain none --profile minimal --no-modify-path
fi
. "$HOME/.cargo/env"
rustup toolchain install 1.100.1 --profile minimal --component clippy --component rustfmt 2>&1 | tee "$EVID/rustup-install.log"
rustup default 1.100.1

if [ ! -d "$SRC/.git" ]; then
  git clone --depth 1 --branch integration/canopy-plasma6-20261127 \
    https://github.com/DevTunaSoft/Canopy.git "$SRC" 2>&1 | tee "$EVID/git-clone.log"
fi
HEAD_SHA=$(git -C "$SRC" rev-parse HEAD)
if [ "$HEAD_SHA" != "$PIN" ]; then
  echo "PIN_MISMATCH expected=$PIN observed=$HEAD_SHA" | tee "$EVID/pin-error.log"; exit 2
fi
test -z "$(git -C "$SRC" status --porcelain)" || { echo 'DIRTY_TREE' >&2; exit 3; }

{
  echo "recorded_utc=$(date -u +%FT%TZ)"
  echo "guest_os=$(. /etc/os-release; echo "$PRETTY_NAME")"
  echo "kernel=$(uname -r)"
  echo "head_sha=$HEAD_SHA"
  echo "head_tree=$(git -C "$SRC" rev-parse HEAD^{tree})"
  for t in cmake ninja g++ gcc git python3 pkg-config; do
    printf '%s=' "$t"; "$t" --version 2>/dev/null | head -1
  done
  echo "rustc=$(rustc --version)"
  echo "cargo=$(cargo --version)"
  echo "rustup=$(rustup --version | head -1)"
  echo "qt6_base_dev=$(dpkg-query -W -f='${Version}' qt6-base-dev 2>/dev/null || echo ABSENT)"
  echo "qt6_declarative_dev=$(dpkg-query -W -f='${Version}' qt6-declarative-dev 2>/dev/null || echo ABSENT)"
  echo "gio_unix_pc=$(pkg-config --modversion gio-unix-2.0 2>/dev/null || echo ABSENT)"
  echo "plasmashell=$(plasmashell --version 2>/dev/null | head -1 || echo ABSENT)"
  echo "kwin=$( (kwin_x11 --version 2>/dev/null || kwin_wayland --version 2>/dev/null || true) | head -1)"
  echo "--- dpkg candidates (installed) ---"
  for p in cmake ninja-build g++ qt6-base-dev qt6-declarative-dev qml6-module-qtquick-controls libglib2.0-dev plasma-workspace kwin-x11; do
    printf '%s=%s\n' "$p" "$(dpkg-query -W -f='${Version}' "$p" 2>/dev/null || echo ABSENT)"
  done
} > "$EVID/toolchain-versions.txt" 2>&1

echo "GUEST_BOOTSTRAP_PASS evidence=$EVID pin=$HEAD_SHA"
