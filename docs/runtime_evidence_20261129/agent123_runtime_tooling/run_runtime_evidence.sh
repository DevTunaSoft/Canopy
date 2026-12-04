#!/usr/bin/env bash
# Canopy / LacOS host-side runtime evidence driver (agent123, 2026-11-29).
# Prepared from executed commands in vm_visual/exact_commands.md,
# agent48_vm_build_stress.md + agent48_evidence/logs/commands.jsonl,
# agent127_vm_probe_collect.py, agent100_exact_tip/docs/NATIVE_*.md and
# agent104_wt/scratch/native_host_wiring/. This script is tooling, not evidence.
# VM subcommands NEVER run unless LEASE_ID and ALLOW_VM_MUTATION=1 are set.
# No key, password, token or credential is embedded: SSH_KEY / KNOWN_HOSTS are paths.
set -uo pipefail

VERSION="agent123-runtime-tooling-1"
SELF="$(basename "$0")"

usage() {
  cat <<'USAGE'
Usage: run_runtime_evidence.sh <subcommand> [args]

Local-only (no VM, no credentials):
  help                 print this help
  plan                 print the exact planned commands without executing them
  seal                 write and verify SHA256SUMS.txt under RUN_ROOT

Read-only VM probes (still require SSH_KEY/KNOWN_HOSTS paths):
  preflight            VBoxManage version/list vms/list runningvms/showvminfo/guestproperty/hostinfo
  probe                bounded TCP connect probe plus read-only SSH guest probe

Owner-gated VM actions (require LEASE_ID and ALLOW_VM_MUTATION=1):
  build                verify exact tip, transfer source tar, native guest CMake/Ninja build
  launch               install guest helpers, launch app, xdotool window, scrot captures
  inject               real X11 host-event injection (xdotool keys/clicks, optional JSON files)
  stress               bounded live scenarios S1b/S4d/S5/S6/S7 with trap-based recovery
  sample LABEL PID...  two /proc samples (PSS + utime/stime) and CPU% calculation

Environment (all paths parameterized; no secrets embedded):
  VBOX                 VBoxManage.exe path
  VM_NAME / VM_UUID    target VM identity
  SSH_KEY              private key PATH (never a key value)
  KNOWN_HOSTS          SSH known_hosts PATH
  SSH_HOST / SSH_PORT / SSH_USER
  TIP                  exact source commit to build
  SRC_DIR              local exact-tip checkout; SRC_TAR its LF-preserving tar.gz
  RUN_ROOT             scratch output directory (host)
  GUEST_ROOT           guest work directory
  APP_REL              binary path relative to GUEST_ROOT
  APP_FLAGS            full argument string for the app launch
  GUEST_ART_DIR / GUEST_WALLPAPER
  TOGGLES / BURST / IDLE_SECONDS / SAMPLE_INTERVAL / CMD_TIMEOUT
  LEASE_ID             lease id from vm_runtime_20261129; gates all mutation
  ALLOW_VM_MUTATION=1  explicit second gate for mutation
USAGE
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 2; }
log() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
require_cmd() { command -v "$1" >/dev/null 2>&1 || die "missing command: $1"; }

# ---- Defaults derived from executed evidence (identity only, no credentials) ----
: "${VBOX:=C:/Program Files/Oracle/VirtualBox/VBoxManage.exe}"
: "${VM_NAME:=Canopy-Test-Plasma6}"
: "${VM_UUID:=3aecd840-4dd6-4481-913f-64a289da406d}"
: "${SSH_HOST:=127.0.0.1}"
: "${SSH_PORT:=2223}"
: "${SSH_USER:=canopy}"
: "${CONNECT_TIMEOUT:=12}"
: "${CMD_TIMEOUT:=300}"
: "${TIP:=3980d279bc8225fb310b28c18b8a50dbb6acfbe0}"
: "${APP_REL:=build/canopy-classic-spike}"
: "${GUEST_ROOT:=/home/canopy/canopy_runtime_evidence}"
: "${TOGGLES:=60}"
: "${BURST:=40}"
: "${IDLE_SECONDS:=25}"
: "${SAMPLE_INTERVAL:=2}"
: "${DISPLAY_FB:=1920x1080}"
: "${DISPLAY_DPI:=96}"
: "${XDG_RUNTIME_DIR_GUEST:=/run/user/1000}"

# Remote shell prefix copied from the executed agent48/vm_visual commands.
GUEST_ENV="export DISPLAY=:0; KWPID=\$(pgrep -x kwin_x11 | head -1); export XAUTHORITY=\$(tr '\\0' '\\n' < /proc/\$KWPID/environ | sed -n 's/^XAUTHORITY=//p' | head -1); export XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR_GUEST XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=KDE"

require_keys() {
  [ -n "${SSH_KEY:-}" ] || die "SSH_KEY path is not set"
  [ -f "$SSH_KEY" ] || die "SSH_KEY path does not exist: $SSH_KEY"
  [ -n "${KNOWN_HOSTS:-}" ] || die "KNOWN_HOSTS path is not set"
  [ -f "$KNOWN_HOSTS" ] || die "KNOWN_HOSTS path does not exist: $KNOWN_HOSTS"
}
require_run_root() {
  : "${RUN_ROOT:?RUN_ROOT must be set to a scratch output directory}"
  mkdir -p "$RUN_ROOT/logs" "$RUN_ROOT/host" "$RUN_ROOT/guest" "$RUN_ROOT/samples" "$RUN_ROOT/guest_helpers" || die "cannot create RUN_ROOT"
}
require_lease() {
  [ -n "${LEASE_ID:-}" ] || die "LEASE_ID is required for VM mutation"
  [ "${ALLOW_VM_MUTATION:-0}" = 1 ] || die "set ALLOW_VM_MUTATION=1 for VM mutation"
  require_keys
  require_run_root
  log "LEASE_ID=$LEASE_ID ALLOW_VM_MUTATION=1 TIP=$TIP"
}

ssh_argv() {
  SSH_ARGV=(ssh -i "$SSH_KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes \
    -o "UserKnownHostsFile=$KNOWN_HOSTS" -o "ConnectTimeout=$CONNECT_TIMEOUT" \
    -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -p "$SSH_PORT" \
    "$SSH_USER@$SSH_HOST")
}
scp_argv() {
  SCP_ARGV=(scp -i "$SSH_KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes \
    -o "UserKnownHostsFile=$KNOWN_HOSTS" -o "ConnectTimeout=$CONNECT_TIMEOUT" -P "$SSH_PORT")
}

# Bounded execution with verbatim command + rc + stdout/stderr sidecars.
RC=0
run_capture() {
  local label="$1"; shift
  mkdir -p "$RUN_ROOT/logs"
  {
    printf '%q ' "$@"
    printf '\n'
  } > "$RUN_ROOT/logs/$label.cmd"
  RC=0
  timeout "$CMD_TIMEOUT" "$@" > "$RUN_ROOT/logs/$label.out" 2> "$RUN_ROOT/logs/$label.err" || RC=$?
  printf '%s\n' "$RC" > "$RUN_ROOT/logs/$label.rc"
  printf '%s rc=%s out=%s err=%s\n' "$label" "$RC" \
    "$(wc -c < "$RUN_ROOT/logs/$label.out")" "$(wc -c < "$RUN_ROOT/logs/$label.err")"
}
ssh_run() { local label="$1"; shift; ssh_argv; run_capture "$label" "${SSH_ARGV[@]}" "$@"; }
scp_run() { local label="$1"; shift; scp_argv; run_capture "$label" "${SCP_ARGV[@]}" "$@"; }
vbox_run() { local label="$1"; shift; run_capture "$label" "$VBOX" "$@"; }

# ---- Local-only helpers ----
write_guest_helpers() {
  require_run_root
  cat > "$RUN_ROOT/guest_helpers/a48_sample.sh" <<'EOS'
#!/usr/bin/env bash
# usage: a48_sample.sh LABEL PID [PID ...]; PSS KiB + utime/stime ticks from /proc.
# Byte-for-byte behavior of the executed agent48 helper (SHA 9095b667...).
label=$1; shift
ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
for pid in "$@"; do
  if [ ! -r /proc/$pid/stat ]; then echo "$ts $label $pid NA"; continue; fi
  comm=$(cat /proc/$pid/comm 2>/dev/null)
  ut=$(awk '{print $14}' /proc/$pid/stat); st=$(awk '{print $15}' /proc/$pid/stat)
  pss=$(awk '/^Pss:/{print $2; exit}' /proc/$pid/smaps_rollup 2>/dev/null)
  rss=$(awk '{print $24}' /proc/$pid/stat)
  echo "$ts $label $pid $comm pss_kib=${pss:-NA} rss_pages=${rss:-NA} utime=$ut stime=$st"
done
EOS
  cat > "$RUN_ROOT/guest_helpers/a48_capture.sh" <<'EOS'
#!/usr/bin/env bash
# usage: a48_capture.sh ROOT LABEL WIDTH HEIGHT; 'native' keeps current mode.
# Byte-for-byte behavior of the executed agent48 helper (SHA f2498e4a...).
set -u
R=$1; label=$2; W=$3; H=$4
KWPID=$(pgrep -x kwin_x11 | head -1)
export DISPLAY=:0
export XAUTHORITY=$(tr '\0' '\n' < /proc/$KWPID/environ | sed -n 's/^XAUTHORITY=//p' | head -1)
export XDG_RUNTIME_DIR=/run/user/1000 XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=KDE
echo "ACTIVE_VT=$(cat /sys/class/tty/tty0/active 2>/dev/null)"
if [ "$W" != native ]; then
  xrandr --fb ${W}x${H} 2>&1 | head -2
  echo FB_SET ${W}x${H}
fi
sleep 1
out="$R/screenshots/${label}.png"
scrot -o "$out" 2>&1 | head -2
python3 - "$out" <<'PY'
import struct,sys
try:
    with open(sys.argv[1],'rb') as f: d=f.read(33)
    print('DIMS', struct.unpack('>II', d[16:24]) if d[:8]==b'\x89PNG\r\n\x1a\n' else 'NOT_PNG')
except Exception as e: print('DIMS_ERR', e)
PY
echo CAPTURED "$label"
EOS
  chmod +x "$RUN_ROOT/guest_helpers/a48_sample.sh" "$RUN_ROOT/guest_helpers/a48_capture.sh"
}

plan() {
  cat <<PLAN
# $VERSION plan (commands printed, never executed by 'plan')
# ---- preflight ----
"$VBOX" --version
"$VBOX" list vms
"$VBOX" list runningvms
"$VBOX" showvminfo "$VM_UUID" --machinereadable
"$VBOX" guestproperty enumerate "$VM_UUID"
"$VBOX" list hostinfo
# ---- probe ----
ssh -i "\$SSH_KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile="\$KNOWN_HOSTS" -o ConnectTimeout=$CONNECT_TIMEOUT -p $SSH_PORT $SSH_USER@$SSH_HOST 'id; uname -a; cat /etc/os-release; uptime; date -Is; pgrep -a -f "kwin_x11|plasmashell"; DISPLAY=:0 xrandr --current | sed -n "1,12p"; cat /proc/loadavg; free -m'
# ---- build (exact tip $TIP) ----
git -C "\$SRC_DIR" rev-parse HEAD  # must equal TIP
scp -i "\$SSH_KEY" -P $SSH_PORT "\$SRC_TAR" $SSH_USER@$SSH_HOST:$GUEST_ROOT/
ssh ... 'cd $GUEST_ROOT && tar -xzf <src.tar.gz> -C src && SOURCE_DATE_EPOCH=0 cmake -S src/prototype/classic -B build -G Ninja -DCMAKE_BUILD_TYPE=Release && SOURCE_DATE_EPOCH=0 cmake --build build --parallel 2 && sha256sum $APP_REL'
# ---- launch / inject / stress use the real X11 env prefix ----
$GUEST_ENV
# inject defaults from agent48 evidence: xdotool windowactivate --sync \$WID;
#   xdotool key --clearmodifiers ctrl+alt+q; xdotool mousemove 858 834 click 1
# stress: timeout-wrapped S1b/S4d/S5/S6/S7; EXIT trap restores xrandr --fb $DISPLAY_FB and --dpi $DISPLAY_DPI
# sample: bash $GUEST_ROOT/a48_sample.sh LABEL PIDS (PSS from smaps_rollup, CPU from utime+stime ticks)
# seal: python3 hash walker writing SHA256SUMS.txt under \$RUN_ROOT
PLAN
}

seal() {
  require_run_root
  python3 - "$RUN_ROOT" <<'PY'
import hashlib, os, sys
root = os.path.abspath(sys.argv[1])
target = os.path.join(root, "SHA256SUMS.txt")
files = []
for dp, dns, fns in os.walk(root):
    dns[:] = sorted(d for d in dns if d != ".git")
    for fn in sorted(fns):
        p = os.path.join(dp, fn)
        if os.path.abspath(p) == target:
            continue
        files.append(p)
lines = []
for p in sorted(files):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    lines.append(h.hexdigest() + "  " + os.path.relpath(p, root).replace(os.sep, "/"))
with open(target, "w", encoding="utf-8", newline="\n") as f:
    f.write("\n".join(lines) + "\n")
bad = []
for line in lines:
    digest, rel = line.split("  ", 1)
    p = os.path.join(root, rel)
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    if h.hexdigest() != digest:
        bad.append(rel)
print("SEAL_OK n=%d manifest=%s verify_bad=%d" % (len(lines), target, len(bad)))
sys.exit(1 if bad else 0)
PY
}

# ---- Read-only VM probes ----
cmd_preflight() {
  require_keys; require_run_root
  vbox_run vbox_01_version --version
  vbox_run vbox_02_list_vms list vms
  vbox_run vbox_03_list_runningvms list runningvms
  vbox_run vbox_04_showvminfo showvminfo "$VM_UUID" --machinereadable
  vbox_run vbox_05_guestproperty guestproperty enumerate "$VM_UUID"
  vbox_run vbox_06_list_hostinfo list hostinfo
}

cmd_probe() {
  require_keys; require_run_root
  python3 - "$SSH_HOST" "$SSH_PORT" "$RUN_ROOT" <<'PY'
import json, socket, sys, time
host, port, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
recs = []
for i in range(3):
    t0 = time.monotonic()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM); s.settimeout(3.0)
    try: rc = s.connect_ex((host, port))
    except Exception as e: rc = repr(e)
    finally: s.close()
    recs.append({"attempt": i+1, "connect_ex": rc, "elapsed_ms": round((time.monotonic()-t0)*1000, 2)})
with open(out + "/host/tcp_probe.json", "w", encoding="utf-8", newline="\n") as f:
    json.dump({"host": host, "port": port, "timeout_s": 3.0, "attempts": recs}, f, indent=2, sort_keys=True)
print("TCP_PROBE", recs)
PY
  local remote="echo '=== WHOAMI_ID ==='; id; echo '=== UNAME ==='; uname -a; echo '=== OS_RELEASE ==='; cat /etc/os-release; echo '=== UPTIME ==='; uptime; echo '=== DATE ==='; date -Is; echo '=== PLASMA_PROCS ==='; pgrep -a -f 'kwin_x11|plasmashell' || true; echo '=== DISPLAY_ENV ==='; for p in \$(pgrep -f kwin_x11 | head -3); do echo PID=\$p; tr '\\0' '\\n' < /proc/\$p/environ | grep -E '^(DISPLAY|XAUTHORITY)=' || true; done; echo '=== XRANDR ==='; DISPLAY=:0 xrandr --current 2>&1 | sed -n '1,12p'; echo '=== SERVICES ==='; systemctl is-active vboxguest.service vboxservice.service ssh.service 2>&1 || true; echo '=== LOADAVG_MEM ==='; cat /proc/loadavg; free -m; echo '=== PROBE_DONE ==='"
  ssh_run ssh_01_readonly_probe "$remote"
}

# ---- Owner-gated VM actions ----
cmd_build() {
  require_lease
  : "${SRC_DIR:?SRC_DIR must be an exact-tip checkout}"
  : "${SRC_TAR:?SRC_TAR must be the LF-preserving source tar.gz}"
  [ -f "$SRC_TAR" ] || die "SRC_TAR does not exist"
  local actual=""
  if [ -d "$SRC_DIR/.git" ]; then
    actual="$(git -C "$SRC_DIR" rev-parse HEAD 2>/dev/null)"
    [ "$actual" = "$TIP" ] || die "SRC_DIR HEAD $actual != TIP $TIP"
  elif [ -f "$SRC_DIR/../evidence/source_pin.txt" ]; then
    grep -Fq "TIP_SHA=$TIP" "$SRC_DIR/../evidence/source_pin.txt" || die "source_pin.txt does not pin TIP"
  fi
  printf 'TIP=%s LOCAL_HEAD=%s\n' "$TIP" "$actual" > "$RUN_ROOT/host/build_pin.txt"
  scp_run build_01_transfer_src "$SRC_TAR" "$SSH_USER@$SSH_HOST:$GUEST_ROOT/"
  local tarname; tarname="$(basename "$SRC_TAR")"
  ssh_run build_02_unpack "mkdir -p '$GUEST_ROOT/src' '$GUEST_ROOT/log' '$GUEST_ROOT/guest' && cd '$GUEST_ROOT' && tar -xzf '$tarname' -C src && sha256sum '$tarname' | tee guest/src_tar_sha256.txt"
  ssh_run build_03_configure "$GUEST_ENV; cd '$GUEST_ROOT' && SOURCE_DATE_EPOCH=0 cmake -S src/prototype/classic -B build -G Ninja -DCMAKE_BUILD_TYPE=Release > guest/configure.log 2>&1; echo CONFIGURE_RC=\$?; tail -5 guest/configure.log"
  ssh_run build_04_compile "$GUEST_ENV; cd '$GUEST_ROOT' && SOURCE_DATE_EPOCH=0 cmake --build build --parallel 2 > guest/compile.log 2>&1; echo COMPILE_RC=\$?; tail -8 guest/compile.log; sha256sum '$APP_REL' | tee guest/binary_sha256.txt"
  scp_run build_05_fetch_logs "$SSH_USER@$SSH_HOST:$GUEST_ROOT/guest/configure.log" "$RUN_ROOT/guest/configure.log" || true
  scp_run build_06_fetch_binary_sha "$SSH_USER@$SSH_HOST:$GUEST_ROOT/guest/binary_sha256.txt" "$RUN_ROOT/guest/binary_sha256.txt" || true
}

cmd_launch() {
  require_lease
  write_guest_helpers
  scp_run launch_01_helpers "$RUN_ROOT/guest_helpers/a48_sample.sh" "$RUN_ROOT/guest_helpers/a48_capture.sh" "$SSH_USER@$SSH_HOST:$GUEST_ROOT/"
  ssh_run launch_02_prepare "mkdir -p '$GUEST_ROOT/state' '$GUEST_ROOT/log' '$GUEST_ROOT/screenshots' '$GUEST_ROOT/stress' && chmod +x '$GUEST_ROOT/a48_sample.sh' '$GUEST_ROOT/a48_capture.sh'"
  local art="${GUEST_ART_DIR:-$GUEST_ROOT/src/prototype/classic/assets/approved}"
  local wall="${GUEST_WALLPAPER:-$art/wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png}"
  local flags="${APP_FLAGS:---native-display-host --approved-art-dir '$art' --landscape-wallpaper '$wall'}"
  ssh_run launch_03_start "$GUEST_ENV; cd '$GUEST_ROOT'; nohup '$APP_REL' $flags > log/runtime.log 2>&1 & echo \$! > state/app.pid; sleep 4; echo APP_PID=\$(cat state/app.pid); pgrep -af 'canopy-classic-spike' | head -4; tail -6 log/runtime.log"
  ssh_run launch_04_window "$GUEST_ENV; cd '$GUEST_ROOT'; PID=\$(cat state/app.pid); WID=\$(xdotool search --pid \"\$PID\" | head -1); echo \"\$WID\" > state/window.id; echo WINDOW_ID=\$WID; xdotool getwindowname \"\$WID\" || true; echo ACTIVE_VT=\$(cat /sys/class/tty/tty0/active 2>/dev/null)"
  ssh_run launch_05_capture "bash '$GUEST_ROOT/a48_capture.sh' '$GUEST_ROOT' launch_native native 0 && bash '$GUEST_ROOT/a48_capture.sh' '$GUEST_ROOT' launch_1200x750 1200 750 && bash '$GUEST_ROOT/a48_capture.sh' '$GUEST_ROOT' launch_760x500 760 500 && xrandr --fb $DISPLAY_FB >/dev/null 2>&1"
  vbox_run launch_06_host_capture screenshotpng "$RUN_ROOT/host/vbox_launch.png" || true
  scp_run launch_07_fetch_screens "$SSH_USER@$SSH_HOST:$GUEST_ROOT/screenshots/*.png" "$RUN_ROOT/guest/" || true
}

cmd_inject() {
  require_lease
  local wid="${1:-}"
  local remote="$GUEST_ENV; cd '$GUEST_ROOT'; WID=${wid:-\$(cat state/window.id)}; echo WID=\$WID"
  remote="$remote; xdotool windowactivate --sync \"\$WID\"; echo INJECT_WINDOW_ACTIVATE_RC=\$?"
  # Real key/click events from agent48 evidence; counts parameterized.
  remote="$remote; for i in \$(seq 1 $TOGGLES); do xdotool key --clearmodifiers ctrl+alt+q; done; echo KEY_TOGGLES=$TOGGLES"
  if [ -n "${INJECT_CLICK_X:-}" ] && [ -n "${INJECT_CLICK_Y:-}" ]; then
    remote="$remote; for i in \$(seq 1 $BURST); do xdotool mousemove $INJECT_CLICK_X $INJECT_CLICK_Y click 1; done; echo MOUSE_BURST=$BURST"
  fi
  if [ -n "${HOST_EVENT_JSON:-}" ] && [ -n "${CATALOG_JSONL:-}" ]; then
    # Exact opt-in flags from agent48 S2 (both paths are guest-side parameters).
    scp_run inject_01_fixtures "$HOST_EVENT_JSON" "$CATALOG_JSONL" "$SSH_USER@$SSH_HOST:$GUEST_ROOT/stress/" || die "fixture scp failed"
    remote="$remote; timeout 90 '$APP_REL' --approved-art-dir '$GUEST_ART_DIR' --landscape-wallpaper '$GUEST_WALLPAPER' --window-activation-snapshot '$GUEST_ROOT/stress/$(basename "$HOST_EVENT_JSON")' --launcher-catalog '$GUEST_ROOT/stress/$(basename "$CATALOG_JSONL")' --self-test-quick-controls > stress/inject_host_event.log 2>&1; echo INJECT_RC=\$?; grep -E 'REJECTED_FAIL_CLOSED|SELF_TEST_PASS|FAIL' stress/inject_host_event.log | tail -12"
  fi
  remote="$remote; echo APP_ALIVE=\$(pgrep -f 'canopy-classic-spike' | head -1); xdotool getwindowname \"\$WID\"; bash '$GUEST_ROOT/a48_capture.sh' '$GUEST_ROOT' inject_after native 0 | tail -3; echo INJECT_DONE"
  ssh_run inject_02_events "$remote"
}

STRESS_ACTIVE=0
on_signal() { log "signal $1: stress cleanup"; STRESS_ACTIVE=1; exit 130; }
on_exit() {
  local rc=$?
  if [ "$STRESS_ACTIVE" = 1 ]; then
    ssh_run stress_99_restore "$GUEST_ENV; xrandr --fb $DISPLAY_FB >/dev/null 2>&1; xrandr --dpi $DISPLAY_DPI >/dev/null 2>&1; echo RESTORED_FB=$DISPLAY_FB DPI=$DISPLAY_DPI" || true
  fi
  exit "$rc"
}
trap 'on_signal INT' INT
trap 'on_signal TERM' TERM
trap on_exit EXIT

cmd_stress() {
  require_lease
  write_guest_helpers
  scp_run stress_00_helpers "$RUN_ROOT/guest_helpers/a48_sample.sh" "$RUN_ROOT/guest_helpers/a48_capture.sh" "$SSH_USER@$SSH_HOST:$GUEST_ROOT/" || die "helper scp failed"
  STRESS_ACTIVE=1
  ssh_run stress_01_pid "$GUEST_ENV; cd '$GUEST_ROOT'; echo APP_PID=\$(cat state/app.pid); echo WID=\$(cat state/window.id); pgrep -af canopy-classic-spike | head -2"
  # S1b: bounded rapid real key events (agent48: 60 toggles, PID/window survived).
  ssh_run stress_02_S1b "$GUEST_ENV; cd '$GUEST_ROOT'; WID=\$(cat state/window.id); xdotool windowactivate --sync \"\$WID\"; for i in \$(seq 1 $TOGGLES); do xdotool key --clearmodifiers ctrl+alt+q; sleep 0.02; done; echo TOGGLES=$TOGGLES; echo S1B_PID=\$(pgrep -f 'canopy-classic-spike' | head -1); xdotool getwindowname \"\$WID\""
  # S4d: real output-mode changes with the one-shot adapter probe; restore mode.
  ssh_run stress_03_S4d "$GUEST_ENV; cd '$GUEST_ROOT'; for mode in 1920x1080 1200x750 1024x768 1366x768 1920x1080; do xrandr --output VGA-1 --mode \$mode >/dev/null 2>&1; sleep 1; echo MODE=\$mode; echo XRANDR=\$(xrandr --current | sed -n '2p'); timeout 60 '$APP_REL' --native-display-json 2>&1 | tail -1; done; xrandr --fb $DISPLAY_FB >/dev/null 2>&1; echo S4D_DONE"
  # S5: bounded burst of real X11 input; coordinates parameterized from evidence.
  local click="${INJECT_CLICK_X:+xdotool mousemove $INJECT_CLICK_X $INJECT_CLICK_Y click 1}"
  ssh_run stress_04_S5 "$GUEST_ENV; cd '$GUEST_ROOT'; WID=\$(cat state/window.id); xdotool windowactivate --sync \"\$WID\"; for i in \$(seq 1 $BURST); do ${click:-xdotool key --clearmodifiers ctrl+alt+q}; xdotool key --clearmodifiers ctrl+alt+q; done; echo BURST=$BURST; echo S5_PID=\$(pgrep -f 'canopy-classic-spike' | head -1); bash a48_capture.sh '$GUEST_ROOT' stress_burst_after native 0 | tail -3"
  # S6: TERM/KILL of OUR recorded PID only, then restart; never pkill a shared process.
  ssh_run stress_05_S6 "$GUEST_ENV; cd '$GUEST_ROOT'; OLDPID=\$(cat state/app.pid); kill -TERM \"\$OLDPID\"; sleep 2; kill -0 \"\$OLDPID\" 2>/dev/null && echo TERM_STILL_ALIVE || echo TERM_GONE; nohup '$APP_REL' --native-display-host > log/restart_term.log 2>&1 & echo \$! > state/app.pid; sleep 4; NP1=\$(cat state/app.pid); echo RESTART1_PID=\$NP1 WID=\$(xdotool search --pid \"\$NP1\" | head -1); kill -9 \"\$NP1\"; sleep 2; kill -0 \"\$NP1\" 2>/dev/null && echo KILL9_STILL_ALIVE || echo KILL9_GONE; nohup '$APP_REL' --native-display-host > log/restart_kill9.log 2>&1 & echo \$! > state/app.pid; sleep 4; NP2=\$(cat state/app.pid); echo RESTART2_PID=\$NP2 WID=\$(xdotool search --pid \"\$NP2\" | head -1)"
  # S7: bounded idle then reactivation and a real capture.
  ssh_run stress_06_S7 "$GUEST_ENV; cd '$GUEST_ROOT'; NP=\$(cat state/app.pid); WID=\$(xdotool search --pid \"\$NP\" | head -1); echo IDLE_WINDOW=\$WID; sleep $IDLE_SECONDS; echo IDLE_${IDLE_SECONDS}S_DONE; xdotool windowactivate --sync \"\$WID\" && echo REACTIVATE_OK; xdotool key --clearmodifiers ctrl+alt+q; sleep 1; bash a48_capture.sh '$GUEST_ROOT' stress_idle_recovery native 0 | tail -3; echo S7_DONE"
  # Bounded traps restore the framebuffer/scale even when a scenario fails.
  ssh_run stress_99_restore "$GUEST_ENV; xrandr --fb $DISPLAY_FB >/dev/null 2>&1; xrandr --dpi $DISPLAY_DPI >/dev/null 2>&1; echo RESTORED_FB=$DISPLAY_FB DPI=$DISPLAY_DPI"
  STRESS_ACTIVE=0
  scp_run stress_10_fetch "$SSH_USER@$SSH_HOST:$GUEST_ROOT/stress/*.log" "$RUN_ROOT/guest/" || true
  log "stress scenarios finished; run 'seal' to hash raw captures"
}

cmd_sample() {
  require_lease
  [ $# -ge 2 ] || die "usage: sample LABEL PID [PID ...]"
  local label="$1"; shift
  [ "$STRESS_ACTIVE" = 0 ] || true
  local pids="$*"
  write_guest_helpers
  scp_run "sample_${label}_helper" "$RUN_ROOT/guest_helpers/a48_sample.sh" "$SSH_USER@$SSH_HOST:$GUEST_ROOT/" || true
  local out="$GUEST_ROOT/stress/sample_$label.tsv"
  ssh_run "sample_${label}" "bash '$GUEST_ROOT/a48_sample.sh' '${label}_before' $pids > '$out'; sleep $SAMPLE_INTERVAL; bash '$GUEST_ROOT/a48_sample.sh' '${label}_after' $pids >> '$out'; cat '$out'"
  scp_run "sample_${label}_fetch" "$SSH_USER@$SSH_HOST:$out" "$RUN_ROOT/samples/sample_$label.tsv" || true
  python3 - "$RUN_ROOT/samples/sample_$label.tsv" "$SAMPLE_INTERVAL" "$RUN_ROOT/samples/$label.cpu_mem.json" <<'PY'
import datetime as dt, json, os, sys
src, interval, dst = sys.argv[1], float(sys.argv[2]), sys.argv[3]
rows = {}
if os.path.exists(src):
    for line in open(src, encoding="utf-8", errors="replace"):
        f = line.split()
        if len(f) < 8 or f[3] == "NA":
            continue
        ts, label, pid, comm = f[0], f[1], f[2], f[3]
        kv = dict(x.split("=", 1) for x in f[4:] if "=" in x)
        rows.setdefault(pid, {})[label.split("_")[-1]] = {"ts": ts, "comm": comm, **kv}
out = {}
for pid, pair in rows.items():
    a, b = pair.get("before"), pair.get("after")
    if not a or not b:
        out[pid] = {"status": "INCOMPLETE"}
        continue
    da = dt.datetime.strptime(a["ts"], "%Y-%m-%dT%H:%M:%SZ")
    db = dt.datetime.strptime(b["ts"], "%Y-%m-%dT%H:%M:%SZ")
    elapsed = (db - da).total_seconds() or interval
    try:
        cpu = ((int(b["utime"]) + int(b["stime"])) - (int(a["utime"]) + int(a["stime"]))) / (100.0 * elapsed) * 100.0
    except (KeyError, ValueError):
        cpu = None
    out[pid] = {"comm": b["comm"], "pss_kib_before": a.get("pss_kib"), "pss_kib_after": b.get("pss_kib"),
                "elapsed_s": elapsed, "cpu_percent_interval": None if cpu is None else round(cpu, 4),
                "formula": "delta(utime+stime)/(100*elapsed_s)*100", "source": "/proc/<pid>/stat,smaps_rollup"}
with open(dst, "w", encoding="utf-8", newline="\n") as f:
    json.dump({"label": os.path.basename(src), "pids": out}, f, indent=2, sort_keys=True)
    f.write("\n")
print("SAMPLE_JSON", dst, "pids", len(out))
PY
}

case "${1:-help}" in
  help|--help|-h) usage ;;
  plan) plan ;;
  seal) seal ;;
  preflight) cmd_preflight ;;
  probe) cmd_probe ;;
  build) cmd_build ;;
  launch) cmd_launch ;;
  inject) shift; cmd_inject "${1:-}" ;;
  stress) cmd_stress ;;
  sample) shift; cmd_sample "$@" ;;
  *) usage; die "unknown subcommand: $1" ;;
esac
