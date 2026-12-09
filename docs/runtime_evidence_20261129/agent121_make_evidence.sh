#!/usr/bin/env bash
set -euo pipefail
cd /home/canopy/canopy_runtime_3980d27
PID=$(cat runtime.pid)
BIN=build/canopy-classic-spike
{
  echo "CANOPY NATIVE BUILD / INTERACTIVE STARTUP PROVENANCE"
  echo "created_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "guest=$(hostname) user=$(id -un) os=$(. /etc/os-release && echo $PRETTY_NAME)"
  echo "directive_sha256=532c65af560eaf83c2d61a1ca2387de36821c3c90c8d88c7fde57b3db8d35373"
  echo "lease=agent121-runtime-build vm=Canopy-Test-Plasma6 uuid=3aecd840-4dd6-4481-913f-64a289da406d"
  echo "SOURCE_PIN"
  echo "  requested_tip=1505f0e73c3f341972e355d8ea95b056d5a28751"
  echo "  live_integration_tip_used=3980d279bc8225fb310b28c18b8a50dbb6acfbe0"
  echo "  live_tip_subject=Merge pull request #774 from DevTunaSoft/feature/native-display-response-kscreen-20261128-agent105"
  echo "  requested_tip_is_ancestor_of_live_tip=YES (git merge-base --is-ancestor rc=0)"
  echo "  source_archive_sha256=$(sha256sum canopy_src_3980d27.tar.gz | cut -d' ' -f1)"
  echo "  source_cmake_sha256=$(sha256sum src/prototype/classic/CMakeLists.txt | cut -d' ' -f1)"
  echo "  source_main_sha256=$(sha256sum src/prototype/classic/main.cpp | cut -d' ' -f1)"
  echo "BUILD"
  echo "  configure=cmake -S src/prototype/classic -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -Wno-dev (rc=0)"
  echo "  compile=cmake --build build --parallel 2 (rc=0, 53/53 ninja steps)"
  echo "  cmake=$(cmake --version | head -1)"
  echo "  ninja=$(ninja --version)"
  echo "  gpp=$(g++ --version | head -1)"
  echo "  Qt6Quick=$(pkg-config --modversion Qt6Quick)"
  echo "  gio_unix_2.0=$(pkg-config --modversion gio-unix-2.0) -> CANOPY_HAVE_GIO compile path enabled"
  echo "  configure_warnings=Qt static QML plugin link-target warnings only; no configure error"
  echo "  binary_sha256=$(sha256sum "$BIN" | cut -d' ' -f1)"
  echo "  binary_file=$(file -b "$BIN")"
  echo "STARTUP"
  echo "  launch_cwd=/home/canopy/canopy_runtime_3980d27/src"
  echo "  launch_cmd=DISPLAY=:0 QT_QPA_PLATFORM=xcb setsid <build>/canopy-classic-spike"
  echo "  pid=$PID ppid=$(awk '/^PPid:/{print $2}' /proc/$PID/status) state=$(awk '/^State:/{print $2}' /proc/$PID/status)"
  echo "  window_id=0x0340000e window_dec=54525966"
  echo "  window_title=Canopy Classic — Technology Spike — Canopy Classic Spike"
  echo "  observed_strings=CANOPY_CLASSIC_WINDOW_READY; CANOPY_QUICK_CONTROLS_REGISTERED; CANOPY_FILES_DOCK_NATIVE_LAUNCH_CONNECTED"
  echo "  first_attempt_with_wrong_cwd=saved as evidence/runtime_attempt1_cwd_root.log (wallpaper relative path unresolved, replaced by correct cwd relaunch)"
  echo "SCREENSHOTS"
  echo "  screen=1920x1080 held constant via xdpyinfo; xrandr --fb NOT USED"
  echo "  method=xdotool windowsize --sync + scrot -u; 1920x1080 used _NET_WM_STATE_FULLSCREEN so window occupied full screen"
  echo "  screenshot_1920x1080_sha256=$(sha256sum evidence/screenshot_1920x1080.png | cut -d' ' -f1)"
  echo "  screenshot_1200x750_sha256=$(sha256sum evidence/screenshot_1200x750.png | cut -d' ' -f1)"
  echo "  screenshot_760x500_sha256=$(sha256sum evidence/screenshot_760x500.png | cut -d' ' -f1)"
  echo "SCOPE"
  echo "  visual_acceptance=NOT_CLAIMED owner_gate=EMPTY no_repo_or_asset_edits"
} > provenance.txt
sha256sum \
  canopy_src_3980d27.tar.gz \
  provenance.txt \
  build/canopy-classic-spike \
  evidence/toolchain.txt \
  evidence/cmake-configure.log \
  evidence/cmake-build.log \
  evidence/build_rc.txt \
  evidence/binary_sha256.txt \
  evidence/binary_file.txt \
  evidence/binary_ldd.txt \
  evidence/runtime_attempt1_cwd_root.log \
  evidence/runtime.log \
  evidence/startup_probe.log \
  evidence/screenshot_capture.log \
  evidence/screenshot_1920x1080.png \
  evidence/screenshot_1200x750.png \
  evidence/screenshot_760x500.png \
  > SHA256SUMS
sha256sum -c SHA256SUMS
echo "PROVENANCE_AND_SEAL_OK $(date -u +%Y-%m-%dT%H:%M:%SZ)"
