#!/usr/bin/env bash
set -uo pipefail
L=/home/cdxbuild/cdx-evidence/package-install-812e
P=/home/cdxbuild/cdx-evidence/package-812e720f/dist/org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz
mkdir -p "$L"
rm -rf "$L/unpack"
mkdir -p "$L/unpack"
tar -xzf "$P" -C "$L/unpack"
echo "=== package scripts ==="
find "$L/unpack" -maxdepth 3 -type f -name '*.sh' -printf '%p\n'
export DISPLAY=:99 XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 QT_QPA_PLATFORM=xcb DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/cdx-session-bus
cd "$L/unpack" || exit 1
echo "=== baseline config hashes ==="
md5sum ~/.config/plasma-org.kde.plasma.desktop-appletsrc ~/.config/kwinrc 2>/dev/null | tee "$L/config-before.txt" || true
echo "=== install ==="
STATE="$L/state"; mkdir -p "$STATE/backup"
bash ./install.sh "$P" "$STATE" 2>&1 | tee "$L/install.log"; echo "INSTALL_EXIT=${PIPESTATUS[0]}"
kpackagetool6 --type Plasma/Applet --list 2>/dev/null | grep -i canopy | tee "$L/installed-list.txt" || true
echo "=== verify ==="
bash ./verify.sh 2>&1 | tee "$L/verify.log"; echo "VERIFY_EXIT=${PIPESTATUS[0]}"
echo "=== launch installed binary ==="
BIN=$(find "$HOME/.local/share" -type f -name canopy-classic-spike -perm -u+x 2>/dev/null | head -1)
echo "INSTALLED_BIN=$BIN"
if [ -n "$BIN" ]; then
  pkill -f canopy-classic-spike 2>/dev/null || true; sleep 2
  nohup "$BIN" >"$L/app.log" 2>&1 & sleep 8
  wmctrl -l | tee "$L/windows-installed.txt"
  WID=$(xdotool search --name 'Canopy Classic' 2>/dev/null | tail -1)
  echo "WINDOW_ID=$WID"
  scrot -o "$L/installed-launch.png"; sha256sum "$L/installed-launch.png"
  pkill -f canopy-classic-spike 2>/dev/null || true; sleep 3
fi
echo "=== uninstall ==="
bash ./uninstall.sh "$STATE" 2>&1 | tee "$L/uninstall.log"; echo "UNINSTALL_EXIT=${PIPESTATUS[0]}"
kpackagetool6 --type Plasma/Applet --list 2>/dev/null | grep -i canopy | tee "$L/after-uninstall-list.txt" || echo NO_CANOPY_PACKAGE
echo "=== config hashes after ==="
md5sum ~/.config/plasma-org.kde.plasma.desktop-appletsrc ~/.config/kwinrc 2>/dev/null | tee "$L/config-after.txt" || true
diff -u "$L/config-before.txt" "$L/config-after.txt" && echo CONFIG_UNCHANGED || echo CONFIG_CHANGED
echo INSTALL_CYCLE_DONE
