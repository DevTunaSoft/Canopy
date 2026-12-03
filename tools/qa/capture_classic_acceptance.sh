#!/usr/bin/env bash
# Capture the Canopy Classic acceptance states from an already-reachable guest.
#
# Host side only: it drives the guest over SSH (xdotool/wmctrl) and captures the
# VirtualBox display, so the frame is what the console actually shows. It never
# builds, never clones, and never changes the VM.
#
# Required (flag or environment variable):
#   --ssh-host      CANOPY_SSH_HOST
#   --ssh-port      CANOPY_SSH_PORT
#   --ssh-key       CANOPY_SSH_KEY
#   --vboxmanage    CANOPY_VBOXMANAGE
#   --vm-name       CANOPY_VM_NAME
#   --out-dir       CANOPY_OUT_DIR
#   --workdir       CANOPY_GUEST_WORKDIR   (guest checkout; run the binary here)
#
# Useful optional settings:
#   --binary PATH            guest binary, relative to --workdir (build/canopy-classic-spike)
#   --enable-system-apps     pass --enable-system-apps to the app
#   --vt N                   guest virtual terminal to show (default 1)
#   --build-lock PATH        host build lock to hold for the run (default: none)
#   --known-hosts PATH       ssh UserKnownHostsFile
#   --settle SECONDS         wait after each trigger before capture (default 2.5)
#   --window-timeout SECONDS wait for a real window (default 45)
#
# Verify a capture (no guest, no VM, no SSH):
#   --verify                 re-hash every screenshot named in the manifest
#   --manifest PATH          manifest to verify (default: OUT_DIR/manifest.json)
#
# Exit codes: 0 all states captured or verified, 2 configuration/guest failure.

set -euo pipefail

PROG=acceptance
die() { printf '%s: error: %s\n' "$PROG" "$*" >&2; exit 2; }
warn() { printf '%s: warning: %s\n' "$PROG" "$*" >&2; }

usage() {
    sed -n '3,30p' "$0" | sed 's/^# \{0,1\}//'
}

# Manifest shape version. Bump when a field changes meaning, not when an
# additive field is appended; the schema string stays canopy.classic.acceptance/1
# so the existing verifier keeps accepting these manifests.
HARNESS_VERSION="canopy.classic.acceptance.capture/2"
VERIFY=0
MANIFEST=""

is_uint() {
    case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac
}

# Hashes one host file. The capture path needs this on the host now that the
# manifest records image digests, so a missing tool is a hard failure.
sha256_file() {
    local f=$1 out
    if command -v sha256sum >/dev/null 2>&1; then
        out=$(sha256sum "$f" | awk '{print $1}') || return 1
    elif command -v shasum >/dev/null 2>&1; then
        out=$(shasum -a 256 "$f" | awk '{print $1}') || return 1
    else
        return 1
    fi
    [ "${#out}" -eq 64 ] || return 1
    case "$out" in *[!0-9a-f]*) return 1 ;; esac
    printf '%s' "$out"
}

file_bytes() {
    wc -c < "$1" | tr -d '[:space:]'
}

# Reads width and height from a PNG's IHDR in one read. Fails closed on
# anything that is not a PNG, and on a zero dimension. Output: "<width> <height>".
png_dimensions() {
    local f=$1 hdr whex hhex w h
    [ -f "$f" ] && [ -r "$f" ] || return 1
    hdr=$(od -An -tx1 -N24 "$f" 2>/dev/null | tr -d ' \n') || return 1
    [ "${#hdr}" -ge 48 ] || return 1
    [ "${hdr:0:16}" = "89504e470d0a1a0a" ] || return 1
    [ "${hdr:24:8}" = "49484452" ] || return 1
    whex=${hdr:32:8}
    hhex=${hdr:40:8}
    case "$whex$hhex" in *[!0-9a-f]*) return 1 ;; esac
    w=$((16#$whex))
    h=$((16#$hhex))
    [ "$w" -gt 0 ] && [ "$h" -gt 0 ] || return 1
    printf '%s %s\n' "$w" "$h"
}

# Flush the just-written screenshot before its size and digest are read. GNU
# sync accepts a file; where it does not (or on Windows), fall back to a global
# sync so the bytes are at least on stable storage before they are attested.
fsync_file() {
    local f=$1
    command -v sync >/dev/null 2>&1 || return 1
    sync -- "$f" 2>/dev/null && return 0
    sync 2>/dev/null || return 1
    return 0
}

# Plain-bash extraction from the script's one-line state entries. Keeping this
# in-process matters: a verify run reads six fields from each of eight states,
# and one sed/head per field is slow on Windows hosts.
json_field_string() { # line key
    local line=$1 key=$2 needle rest
    needle="\"$2\": \""
    rest=${line#*"$needle"}
    if [ "$rest" = "$line" ]; then
        return 0
    fi
    printf '%s' "${rest%%\"*}"
}

json_field_uint() { # line key
    local line=$1 key=$2 needle rest
    needle="\"$2\": "
    rest=${line#*"$needle"}
    if [ "$rest" = "$line" ]; then
        return 0
    fi
    rest=${rest%%[!0-9]*}
    printf '%s' "$rest"
}

VERIFY_FAILURES=0
vfail() {
    VERIFY_FAILURES=$((VERIFY_FAILURES + 1))
    printf '%s: verify: FAIL %s\n' "$PROG" "$*" >&2
}

# Re-hash every screenshot the manifest names. Never reaches the guest, SSH or
# VBoxManage. Every rejection names its reason so a caller can tell a missing
# file from an edited image.
verify_manifest() {
    local manifest=$1 base line name shot sha bytes width height file
    local actual_bytes actual_sha dims actual_w actual_h expected_count count=0
    local hv cs
    VERIFY_FAILURES=0

    base=$(dirname "$manifest")
    if [ ! -e "$manifest" ]; then
        vfail "reason=manifest_missing manifest=$manifest"
        return 1
    fi
    if [ ! -f "$manifest" ] || [ ! -r "$manifest" ]; then
        vfail "reason=manifest_unreadable manifest=$manifest"
        return 1
    fi
    if [ ! -s "$manifest" ]; then
        vfail "reason=manifest_empty manifest=$manifest"
        return 1
    fi

    hv=$(sed -n 's/^  "harness_version": "\([^"]*\)".*/\1/p' "$manifest" | head -1)
    cs=$(sed -n 's/^  "capture_script_sha256": "\([^"]*\)".*/\1/p' "$manifest" | head -1)
    if [ -n "$hv" ]; then
        printf '%s: verify: manifest harness_version=%s\n' "$PROG" "$hv"
    else
        printf '%s: verify: manifest has no harness_version (older capture)\n' "$PROG" >&2
    fi
    if [ -n "$cs" ]; then
        printf '%s: verify: manifest capture_script_sha256=%s\n' "$PROG" "$cs"
    fi

    expected_count=$(sed -n 's/^  "state_count": \([0-9][0-9]*\),*$/\1/p' "$manifest" | head -1)

    while IFS= read -r line; do
        [ -n "$line" ] || continue
        count=$((count + 1))
        name=$(json_field_string "$line" "name")
        shot=$(json_field_string "$line" "screenshot")
        sha=$(json_field_string "$line" "screenshot_sha256")
        bytes=$(json_field_uint "$line" "screenshot_bytes")
        width=$(json_field_uint "$line" "screenshot_width")
        height=$(json_field_uint "$line" "screenshot_height")
        if [ -z "$name" ] || [ -z "$shot" ] || [ -z "$sha" ] \
            || ! is_uint "$bytes" || ! is_uint "$width" || ! is_uint "$height" \
            || [ "$bytes" -eq 0 ] || [ "$width" -eq 0 ] || [ "$height" -eq 0 ]; then
            vfail "state=${name:-unknown} reason=manifest_state_incomplete"
            continue
        fi
        case "$shot" in
            */*|*\\*|*..*|*:*)
                vfail "state=$name reason=screenshot_path_unsafe path=$shot"
                continue ;;
            *.png) ;;
            *)
                vfail "state=$name reason=screenshot_path_unsafe path=$shot"
                continue ;;
        esac

        file="$base/$shot"
        if [ ! -e "$file" ]; then
            vfail "state=$name reason=screenshot_missing path=$shot"
            continue
        fi
        if [ ! -f "$file" ] || [ ! -r "$file" ]; then
            vfail "state=$name reason=screenshot_unreadable path=$shot"
            continue
        fi

        actual_bytes=$(file_bytes "$file") || actual_bytes=""
        if ! is_uint "$actual_bytes" || [ "$actual_bytes" != "$bytes" ]; then
            vfail "state=$name reason=screenshot_size_mismatch path=$shot expected_bytes=$bytes actual_bytes=${actual_bytes:-unknown}"
        fi

        actual_sha=$(sha256_file "$file" 2>/dev/null) || actual_sha=""
        if [ "$actual_sha" != "$sha" ]; then
            vfail "state=$name reason=screenshot_sha256_mismatch path=$shot expected_sha256=$sha actual_sha256=${actual_sha:-unreadable}"
        fi

        if dims=$(png_dimensions "$file"); then
            actual_w=${dims% *}
            actual_h=${dims#* }
            if [ "$actual_w" != "$width" ] || [ "$actual_h" != "$height" ]; then
                vfail "state=$name reason=screenshot_dimension_mismatch path=$shot expected=${width}x${height} actual=${actual_w}x${actual_h}"
            fi
        else
            vfail "state=$name reason=screenshot_not_png path=$shot"
        fi
    done < <(grep -F '{"name":' "$manifest" || true)

    if [ "$count" -eq 0 ]; then
        vfail "reason=no_states manifest=$manifest"
    fi
    if ! is_uint "$expected_count"; then
        vfail "reason=manifest_state_count_invalid manifest=$manifest"
    elif [ "$count" != "$expected_count" ]; then
        vfail "reason=state_count_mismatch manifest=$manifest expected=$expected_count actual=$count"
    fi

    if [ "$VERIFY_FAILURES" -ne 0 ]; then
        printf '%s: verify: FAILED manifest=%s states=%s failures=%s\n' \
            "$PROG" "$manifest" "$count" "$VERIFY_FAILURES" >&2
        return 1
    fi
    printf '%s: verify: OK manifest=%s states=%s\n' "$PROG" "$manifest" "$count"
    return 0
}

SSH_HOST="${CANOPY_SSH_HOST:-}"
SSH_PORT="${CANOPY_SSH_PORT:-}"
SSH_KEY="${CANOPY_SSH_KEY:-}"
SSH_USER="${CANOPY_SSH_USER:-canopy}"
VBOXMANAGE="${CANOPY_VBOXMANAGE:-}"
VM_NAME="${CANOPY_VM_NAME:-}"
OUT_DIR="${CANOPY_OUT_DIR:-}"
WORKDIR="${CANOPY_GUEST_WORKDIR:-}"
BINARY="${CANOPY_GUEST_BINARY:-build/canopy-classic-spike}"
GUEST_VT="${CANOPY_GUEST_VT:-1}"
GUEST_DISPLAY="${CANOPY_GUEST_DISPLAY:-:0}"
ENABLE_SYSTEM_APPS=0
BUILD_LOCK="${CANOPY_BUILD_LOCK:-}"
KNOWN_HOSTS="${CANOPY_KNOWN_HOSTS:-}"
SETTLE="${CANOPY_SETTLE:-2.5}"
WINDOW_TIMEOUT="${CANOPY_WINDOW_TIMEOUT:-45}"

while [ $# -gt 0 ]; do
    case "$1" in
        --ssh-host) SSH_HOST="${2:-}"; shift 2 ;;
        --ssh-port) SSH_PORT="${2:-}"; shift 2 ;;
        --ssh-key) SSH_KEY="${2:-}"; shift 2 ;;
        --ssh-user) SSH_USER="${2:-}"; shift 2 ;;
        --vboxmanage) VBOXMANAGE="${2:-}"; shift 2 ;;
        --vm-name) VM_NAME="${2:-}"; shift 2 ;;
        --out-dir) OUT_DIR="${2:-}"; shift 2 ;;
        --workdir) WORKDIR="${2:-}"; shift 2 ;;
        --binary) BINARY="${2:-}"; shift 2 ;;
        --vt) GUEST_VT="${2:-}"; shift 2 ;;
        --build-lock) BUILD_LOCK="${2:-}"; shift 2 ;;
        --known-hosts) KNOWN_HOSTS="${2:-}"; shift 2 ;;
        --settle) SETTLE="${2:-}"; shift 2 ;;
        --window-timeout) WINDOW_TIMEOUT="${2:-}"; shift 2 ;;
        --verify) VERIFY=1; shift ;;
        --manifest) MANIFEST="${2:-}"; shift 2 ;;
        --enable-system-apps) ENABLE_SYSTEM_APPS=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown argument: $1 (try --help)" ;;
    esac
done

# ---------------------------------------------------------------------------
# --verify is a host-only operation: no SSH, no VBoxManage, no output dir.
# It runs before any required capture setting is checked for that reason.
# ---------------------------------------------------------------------------
if [ "$VERIFY" = 1 ]; then
    case "$OUT_DIR" in "~/"*) OUT_DIR="$HOME/${OUT_DIR#\~/}" ;; esac
    case "$MANIFEST" in "~/"*) MANIFEST="$HOME/${MANIFEST#\~/}" ;; esac
    if [ -z "$MANIFEST" ]; then
        [ -n "$OUT_DIR" ] || die "missing --out-dir or --manifest for --verify"
        OUT_DIR="${OUT_DIR%/}"
        MANIFEST="$OUT_DIR/manifest.json"
    fi
    if verify_manifest "$MANIFEST"; then
        exit 0
    fi
    exit 2
fi

# ---------------------------------------------------------------------------
# Fail closed before touching the guest, the output directory or a build lock.
# ---------------------------------------------------------------------------
[ -n "$SSH_HOST" ] || die "missing --ssh-host (or CANOPY_SSH_HOST)"
[ -n "$SSH_PORT" ] || die "missing --ssh-port (or CANOPY_SSH_PORT)"
[ -n "$SSH_KEY" ] || die "missing --ssh-key (or CANOPY_SSH_KEY)"
[ -n "$VBOXMANAGE" ] || die "missing --vboxmanage (or CANOPY_VBOXMANAGE)"
[ -n "$VM_NAME" ] || die "missing --vm-name (or CANOPY_VM_NAME)"
[ -n "$OUT_DIR" ] || die "missing --out-dir (or CANOPY_OUT_DIR)"
[ -n "$WORKDIR" ] || die "missing --workdir (or CANOPY_GUEST_WORKDIR)"
[ -n "$SSH_USER" ] || die "missing --ssh-user (or CANOPY_SSH_USER)"
case "$SSH_PORT" in ''|*[!0-9]*) die "--ssh-port must be numeric: $SSH_PORT" ;; esac
[ "$((10#$SSH_PORT))" -ge 1 ] && [ "$((10#$SSH_PORT))" -le 65535 ] \
    || die "--ssh-port out of range: $SSH_PORT"
case "$GUEST_VT" in ''|*[!0-9]*) die "--vt must be numeric: $GUEST_VT" ;; esac

# Native tools (VBoxManage.exe, OpenSSH) need native paths, not /c/... paths.
host_path() {
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -m -- "$1"
    else
        printf '%s' "$1"
    fi
}
VBOXMANAGE=$(host_path "$VBOXMANAGE")
case "$SSH_KEY" in "~/"*) SSH_KEY="$HOME/${SSH_KEY#\~/}" ;; esac
case "$OUT_DIR" in "~/"*) OUT_DIR="$HOME/${OUT_DIR#\~/}" ;; esac
case "$BUILD_LOCK" in "~/"*) BUILD_LOCK="$HOME/${BUILD_LOCK#\~/}" ;; esac
case "$KNOWN_HOSTS" in "~/"*) KNOWN_HOSTS="$HOME/${KNOWN_HOSTS#\~/}" ;; esac
SSH_KEY=$(host_path "$SSH_KEY")
OUT_DIR=$(host_path "$OUT_DIR")
OUT_DIR="${OUT_DIR%/}"

command -v ssh >/dev/null 2>&1 || die "ssh is not on PATH"
command -v od >/dev/null 2>&1 || die "od is not on PATH (needed to read PNG dimensions)"
[ -f "$VBOXMANAGE" ] || die "VBoxManage is not a file: $VBOXMANAGE"
"$VBOXMANAGE" --version >/dev/null 2>&1 || die "VBoxManage is not executable: $VBOXMANAGE"
[ -r "$SSH_KEY" ] || die "SSH key is not readable: $SSH_KEY"
SCRIPT_SHA256=$(sha256_file "$0") \
    || die "cannot sha256 the capture script (need sha256sum or shasum): $0"
mkdir -p "$OUT_DIR" || die "cannot create output directory: $OUT_DIR"
[ -w "$OUT_DIR" ] || die "output directory is not writable: $OUT_DIR"
[ ! -e "$OUT_DIR/manifest.json" ] \
    || die "output directory already holds a run (manifest.json): $OUT_DIR"

"$VBOXMANAGE" showvminfo "$VM_NAME" --machinereadable >/dev/null 2>&1 \
    || die "VBoxManage cannot see VM: $VM_NAME"

# ---------------------------------------------------------------------------
# Embedded guest helper: uploaded once, invoked over SSH for each action.
# Keeping the guest commands in a file avoids quoting a path-bearing pkill or
# an eval'd command line on the host.
# ---------------------------------------------------------------------------
HELPER_TMP=$(mktemp "${TMPDIR:-/tmp}/canopy-acceptance-helper.XXXXXX")
cat > "$HELPER_TMP" <<'GUEST_HELPER'
#!/usr/bin/env bash
set -uo pipefail
: "${DISPLAY:?DISPLAY is required}" "${XDG_RUNTIME_DIR:?XDG_RUNTIME_DIR is required}"
export QT_QPA_PLATFORM=xcb
LOCK_NAME=canopy-classic-spike.lock
say() { printf '%s\n' "$*"; }
fail() { printf 'GUEST_ERROR: %s\n' "$*" >&2; exit 1; }

cmd_inspect() { # workdir binary
    local wd=$1 bin=$2 abs sha git
    [ -d "$wd" ] || fail "working directory not found: $wd"
    abs=$(cd "$wd" && realpath -- "$bin" 2>/dev/null) || fail "binary not found: $bin under $wd"
    [ -x "$abs" ] || fail "binary is not executable: $abs"
    sha=$(sha256sum "$abs" | awk '{print $1}')
    git=$(git -C "$wd" rev-parse HEAD 2>/dev/null) || fail "not a git checkout: $wd"
    printf 'WORKDIR=%s\nBIN=%s\nBIN_SHA256=%s\nGIT_SHA=%s\n' "$wd" "$abs" "$sha" "$git"
}

cmd_preflight() {
    local t
    for t in xdotool wmctrl sha256sum git setsid realpath pgrep sudo loginctl; do
        command -v "$t" >/dev/null || fail "missing guest tool: $t"
    done
    xdotool getdisplaygeometry >/dev/null 2>&1 || fail "DISPLAY=$DISPLAY is not usable"
    sudo -n true 2>/dev/null || fail "sudo -n is not available for the SSH user"
    say "PREFLIGHT_OK"
}

cmd_xauth() {
    local p a
    for p in $(pgrep -x kwin_x11) $(pgrep -x plasmashell); do
        a=$(tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | sed -n 's/^XAUTHORITY=//p' | head -1)
        [ -n "$a" ] && { printf '%s\n' "$a"; return 0; }
    done
    printf '%s\n' "$HOME/.Xauthority"
}

cmd_unlock() { # vt
    local vt=$1 cur sid="" active hint me s
    me=$(id -un)
    sudo -n chvt "$vt" || fail "sudo -n chvt $vt failed (passwordless sudo required)"
    sudo -n loginctl unlock-sessions || fail "sudo -n loginctl unlock-sessions failed"
    pkill -f kscreenlocker_greet || true
    sleep 1
    cur=$(sudo -n fgconsole) || fail "cannot read the foreground VT"
    [ "$cur" = "$vt" ] || fail "foreground VT is $cur, expected $vt"
    for s in $(loginctl list-sessions --no-legend | awk -v u="$me" '$3==u {print $1}'); do
        [ "$(loginctl show-session "$s" -p Type --value)" = x11 ] || continue
        [ "$(loginctl show-session "$s" -p Display --value)" = "$DISPLAY" ] || continue
        sid=$s
        break
    done
    [ -n "$sid" ] || fail "no X11 logind session for $me on $DISPLAY"
    active=$(loginctl show-session "$sid" -p Active --value)
    hint=$(loginctl show-session "$sid" -p LockedHint --value)
    [ "$active" = yes ] || fail "logind session $sid is not active"
    [ "$hint" = no ] || fail "session $sid is still locked (LockedHint=$hint)"
    say "UNLOCKED vt=$cur session=$sid"
}

cmd_inhibit_start() { # seconds pidfile
    local secs=$1 pidfile=$2 i
    rm -f "$pidfile"
    setsid -f sh -c 'echo $$ > "$1"; shift; exec "$@"' sh "$pidfile" \
        sudo -n systemd-inhibit --what=idle:sleep \
        --why="canopy acceptance capture" --mode=block sleep "$secs" \
        >/dev/null 2>&1 || { say "INHIBIT=none"; return 0; }
    for i in $(seq 1 20); do
        [ -s "$pidfile" ] && { say "INHIBIT_PID=$(cat "$pidfile")"; return 0; }
        sleep 0.1
    done
    say "INHIBIT=none"
}

cmd_inhibit_stop() { # pidfile
    local f=$1 p
    [ -r "$f" ] || return 0
    p=$(cat "$f")
    [ -n "$p" ] && kill "$p" 2>/dev/null || true
    rm -f "$f"
}

cmd_clear_lock() { # binary absolute path
    local bin=$1 lock="${XDG_RUNTIME_DIR}/$LOCK_NAME" pid p
    if [ ! -e "$lock" ]; then
        say "LOCK=absent"
        return 0
    fi
    pid=$(sed -n 's/.*"pid":[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$lock" | head -1)
    [ -n "$pid" ] || fail "single-instance lock is malformed: $lock"
    [ -d "/proc/$pid" ] && fail "single-instance lock held by live pid $pid ($lock)"
    for p in /proc/[0-9]*; do
        [ "$(readlink -f "$p/exe" 2>/dev/null)" = "$bin" ] \
            && fail "a process still runs $bin (pid ${p##*/})"
    done
    rm -f "$lock" "${lock}.guard"
    say "LOCK=removed stale_pid=$pid"
}

cmd_launch() { # workdir binary enable_system_apps log
    local wd=$1 bin=$2 flag=$3 log=$4 p found="" i
    cd "$wd" || fail "cannot cd to $wd"
    : > "$log"
    if [ "$flag" = yes ]; then
        setsid -f "$bin" --enable-system-apps >"$log" 2>&1 </dev/null
    else
        setsid -f "$bin" >"$log" 2>&1 </dev/null
    fi
    for i in $(seq 1 50); do
        for p in /proc/[0-9]*; do
            if [ "$(readlink -f "$p/exe" 2>/dev/null)" = "$bin" ]; then
                found=${p##*/}
                break
            fi
        done
        [ -n "$found" ] && break
        sleep 0.1
    done
    if [ -z "$found" ]; then
        printf '%s\n' '--- run log ---' >&2
        tail -n 20 "$log" >&2 || true
        fail "app exited before a process became visible"
    fi
    say "PID=$found"
}

cmd_alive() { # pid
    [ -d "/proc/$1" ] || fail "process $1 is gone"
    say "ALIVE=$1"
}

cmd_wait_window() { # pid timeout
    local pid=$1 timeout=$2 deadline id geom found=""
    deadline=$((SECONDS + timeout))
    while [ "$SECONDS" -lt "$deadline" ]; do
        for id in $(xdotool search --name "Canopy Classic" 2>/dev/null || true); do
            geom=$(xdotool getwindowgeometry --shell "$id" 2>/dev/null) || continue
            eval "$geom"
            if [ "${WIDTH:-0}" -gt 100 ] && [ "${HEIGHT:-0}" -gt 100 ]; then
                [ "$(xdotool getwindowpid "$id" 2>/dev/null || echo 0)" = "$pid" ] || continue
                found=$id
                break
            fi
        done
        [ -n "$found" ] && break
        sleep 0.5
    done
    [ -n "$found" ] || fail "no Canopy Classic window wider than 100x100 owned by pid $pid in ${timeout}s"
    geom=$(xdotool getwindowgeometry --shell "$found") || fail "cannot read geometry for $found"
    eval "$geom"
    say "WIN=$found X=$X Y=$Y WIDTH=$WIDTH HEIGHT=$HEIGHT"
}

cmd_windows() { wmctrl -lG || fail "wmctrl -lG failed"; }

cmd_activate() { # window
    xdotool windowactivate --sync "$1" || fail "cannot activate window $1"
}

cmd_key() { # window keys
    xdotool windowactivate --sync "$1" || fail "cannot activate window $1"
    sleep 0.3
    xdotool key --clearmodifiers "$2" || fail "xdotool key $2 failed"
}

cmd_click() { # window x y
    xdotool windowactivate --sync "$1" || fail "cannot activate window $1"
    sleep 0.3
    xdotool mousemove --window "$1" "$2" "$3" || fail "cannot move pointer in $1"
    sleep 0.2
    xdotool click 1 || fail "click failed in window $1"
}

cmd_move() { # window x y
    xdotool windowactivate --sync "$1" || fail "cannot activate window $1"
    sleep 0.2
    xdotool mousemove --window "$1" "$2" "$3" || fail "cannot move pointer in $1"
}

cmd_kill() { # pid
    local pid=$1 i
    kill "$pid" 2>/dev/null || true
    for i in $(seq 1 25); do
        [ -d "/proc/$pid" ] || { say "KILLED=$pid"; return 0; }
        sleep 0.2
    done
    kill -9 "$pid" 2>/dev/null || true
    say "KILLED=$pid"
}

cmd_kill_exe() { # binary
    local bin=$1 p pid
    for p in /proc/[0-9]*; do
        [ "$(readlink -f "$p/exe" 2>/dev/null)" = "$bin" ] || continue
        pid=${p##*/}
        kill "$pid" 2>/dev/null || true
    done
    say "KILL_EXE_DONE=$bin"
}

cmd_read_log() { # log
    [ -r "$1" ] || fail "run log is not readable: $1"
    cat "$1"
}

GUEST_HELPER
chmod 700 "$HELPER_TMP"

# ---------------------------------------------------------------------------
# SSH plumbing.
# ---------------------------------------------------------------------------
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes
          -o ServerAliveInterval=15 -o ServerAliveCountMax=4)
[ -n "$KNOWN_HOSTS" ] && SSH_OPTS+=(-o "UserKnownHostsFile=$(host_path "$KNOWN_HOSTS")")
SSH=(ssh -p "$SSH_PORT" -i "$SSH_KEY" "${SSH_OPTS[@]}" "${SSH_USER}@${SSH_HOST}")

GUEST_RUNTIME_DIR=""
GUEST_XAUTHORITY=""
REMOTE_HELPER=""
REMOTE_LOG=""
INHIBIT_PIDFILE=""
APP_PID=""
BIN_ABS=""
GIT_SHA=""
BIN_SHA256=""
WINDOW=""
WIN_X=0; WIN_Y=0; WIDTH=0; HEIGHT=0
LOCKED_HINT="unknown"
UNLOCKED=0
LAUNCH_ATTEMPTED=0
BUILD_LOCK_HELD=0
LOCK_TOKEN=""
STATE_JSON=()
STATES=()
INHIBIT_ACTIVE=0

guest() {
    local sub=$1; shift
    local args="" a pre
    for a in "$@"; do args+=" $(printf '%q' "$a")"; done
    pre="export DISPLAY=$(printf '%q' "$GUEST_DISPLAY") XDG_RUNTIME_DIR=$(printf '%q' "$GUEST_RUNTIME_DIR")"
    [ -n "$GUEST_XAUTHORITY" ] && pre+=" XAUTHORITY=$(printf '%q' "$GUEST_XAUTHORITY")"
    "${SSH[@]}" "$pre; exec bash $(printf '%q' "$REMOTE_HELPER") $(printf '%q' "$sub")$args"
}

host_utc() { date -u '+%Y-%m-%dT%H:%M:%SZ'; }

json_escape() {
    local s=$1
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    s=${s//$'\t'/\\t}
    s=${s//$'\r'/}
    s=${s//$'\n'/\\n}
    printf '%s' "$s"
}

acquire_build_lock() {
    [ -n "$BUILD_LOCK" ] || return 0
    [ -d "$(dirname "$BUILD_LOCK")" ] || die "build lock directory does not exist: $BUILD_LOCK"
    LOCK_TOKEN="acceptance-$$ $(host_utc)"
    if ! ( set -o noclobber; printf '%s\n' "$LOCK_TOKEN" > "$BUILD_LOCK" ) 2>/dev/null; then
        die "build lock is held: $BUILD_LOCK ($(head -1 "$BUILD_LOCK" 2>/dev/null || echo unreadable))"
    fi
    BUILD_LOCK_HELD=1
}

release_build_lock() {
    [ "$BUILD_LOCK_HELD" = 1 ] || return 0
    if [ "$(head -1 "$BUILD_LOCK" 2>/dev/null || true)" = "$LOCK_TOKEN" ]; then
        rm -f "$BUILD_LOCK"
    else
        warn "build lock changed owner; leaving it in place: $BUILD_LOCK"
    fi
    BUILD_LOCK_HELD=0
}

write_manifest() { # exit_code
    local rc=$1 complete=false body="" entry shot state_count
    [ "$rc" -eq 0 ] && [ "${#STATE_JSON[@]}" -eq "${#STATES[@]}" ] && complete=true
    state_count=${#STATE_JSON[@]}
    for entry in "${STATE_JSON[@]}"; do
        [ -n "$body" ] && body+=$',\n'
        body+="$entry"
    done
    {
        printf '{\n'
        printf '  "schema": "canopy.classic.acceptance/1",\n'
        printf '  "generated_utc": "%s",\n' "$(host_utc)"
        printf '  "harness_version": "%s",\n' "$(json_escape "$HARNESS_VERSION")"
        printf '  "capture_script_sha256": "%s",\n' "$(json_escape "$SCRIPT_SHA256")"
        printf '  "complete": %s,\n' "$complete"
        printf '  "exit_code": %s,\n' "$rc"
        printf '  "build": {\n'
        printf '    "git_sha": "%s",\n' "$(json_escape "$GIT_SHA")"
        printf '    "binary": "%s",\n' "$(json_escape "$BIN_ABS")"
        printf '    "binary_sha256": "%s",\n' "$(json_escape "$BIN_SHA256")"
        printf '    "workdir": "%s",\n' "$(json_escape "$WORKDIR")"
        if [ "$ENABLE_SYSTEM_APPS" = 1 ]; then
            printf '    "enable_system_apps": true\n'
        else
            printf '    "enable_system_apps": false\n'
        fi
        printf '  },\n'
        printf '  "guest": {\n'
        printf '    "vm": "%s",\n' "$(json_escape "$VM_NAME")"
        printf '    "ssh_host": "%s",\n' "$(json_escape "$SSH_HOST")"
        printf '    "ssh_port": %s,\n' "$((10#$SSH_PORT))"
        printf '    "vt": %s,\n' "$((10#$GUEST_VT))"
        printf '    "display": "%s",\n' "$(json_escape "$GUEST_DISPLAY")"
        printf '    "locked_hint": "%s",\n' "$(json_escape "$LOCKED_HINT")"
        if [ "$INHIBIT_ACTIVE" = 1 ]; then
            printf '    "idle_inhibitor": true\n'
        else
            printf '    "idle_inhibitor": false\n'
        fi
        printf '  },\n'
        printf '  "artifacts": {\n'
        printf '    "run_log": "run.log"\n'
        printf '  },\n'
        printf '  "state_count": %s,\n' "$state_count"
        if [ "$state_count" -eq 0 ]; then
            printf '  "states": []\n'
        else
            printf '  "states": [\n%s\n  ]\n' "$body"
        fi
        printf '}\n'
    } > "$OUT_DIR/manifest.json.tmp"
    mv -f "$OUT_DIR/manifest.json.tmp" "$OUT_DIR/manifest.json"
}

finalize() {
    local rc=$?
    trap - EXIT INT TERM
    set +e
    release_build_lock
    if [ -n "$APP_PID" ]; then
        guest kill "$APP_PID" >/dev/null 2>&1
    elif [ "$LAUNCH_ATTEMPTED" = 1 ] && [ -n "$BIN_ABS" ]; then
        guest kill-exe "$BIN_ABS" >/dev/null 2>&1
    fi
    if [ -n "$REMOTE_LOG" ] && [ -n "$REMOTE_HELPER" ]; then
        guest read-log "$REMOTE_LOG" > "$OUT_DIR/run.log" 2>/dev/null || true
    fi
    [ -n "$INHIBIT_PIDFILE" ] && guest inhibit-stop "$INHIBIT_PIDFILE" >/dev/null 2>&1
    if [ "$UNLOCKED" = 1 ]; then
        guest unlock "$GUEST_VT" >/dev/null 2>&1 || warn "could not re-verify an unlocked guest session"
    fi
    if [ -n "$REMOTE_HELPER" ]; then
        "${SSH[@]}" "rm -f $(printf '%q' "$REMOTE_HELPER")" >/dev/null 2>&1
    fi
    rm -f "$HELPER_TMP"
    if ! write_manifest "$rc"; then
        warn "could not write $OUT_DIR/manifest.json"
        [ "$rc" -eq 0 ] && rc=1
    fi
    exit "$rc"
}
trap finalize EXIT INT TERM

# ---------------------------------------------------------------------------
# Reach the guest and inspect the build before changing guest state.
# ---------------------------------------------------------------------------
if ! "${SSH[@]}" true 2>"$OUT_DIR/ssh-preflight.err"; then
    sed 's/^/  /' "$OUT_DIR/ssh-preflight.err" >&2 || true
    die "cannot SSH to ${SSH_USER}@${SSH_HOST}:${SSH_PORT} with key $SSH_KEY"
fi
rm -f "$OUT_DIR/ssh-preflight.err"

REMOTE_HELPER="/tmp/canopy-acceptance-$$.sh"
REMOTE_LOG="/tmp/canopy-acceptance-$$.log"
if ! "${SSH[@]}" "umask 077; cat > $(printf '%q' "$REMOTE_HELPER")" < "$HELPER_TMP"; then
    die "cannot upload the guest helper to $REMOTE_HELPER"
fi
"${SSH[@]}" "chmod 700 $(printf '%q' "$REMOTE_HELPER")" || die "cannot chmod the guest helper"

GUEST_RUNTIME_DIR="${CANOPY_GUEST_RUNTIME_DIR:-/run/user/$( "${SSH[@]}" id -u )}"
GUEST_XAUTHORITY=$("${SSH[@]}" "export DISPLAY=$(printf '%q' "$GUEST_DISPLAY") XDG_RUNTIME_DIR=$(printf '%q' "$GUEST_RUNTIME_DIR"); bash $(printf '%q' "$REMOTE_HELPER") xauth" | tr -d '\r')

inspect=$(guest inspect "$WORKDIR" "$BINARY" | tr -d '\r')
BIN_ABS=$(printf '%s\n' "$inspect" | sed -n 's/^BIN=//p')
BIN_SHA256=$(printf '%s\n' "$inspect" | sed -n 's/^BIN_SHA256=//p')
GIT_SHA=$(printf '%s\n' "$inspect" | sed -n 's/^GIT_SHA=//p')
[ -n "$BIN_ABS" ] && [ -n "$GIT_SHA" ] && [ -n "$BIN_SHA256" ] \
    || die "guest inspect failed: $inspect"

guest preflight >/dev/null || die "guest preflight failed (xdotool/wmctrl/DISPLAY)"
printf 'build %s, binary %s\n' "$GIT_SHA" "$BIN_ABS"

acquire_build_lock
INHIBIT_PIDFILE="/tmp/canopy-acceptance-$$.inhibit.pid"

# ---------------------------------------------------------------------------
# Unlock, show the right VT, drop an idle inhibitor, clear only a dead lock.
# ---------------------------------------------------------------------------
unlock_out=$(guest unlock "$GUEST_VT" | tr -d '\r') || die "guest unlock failed"
UNLOCKED=1
printf '%s\n' "$unlock_out"
LOCKED_HINT=no

inhibit_out=$(guest inhibit-start 1800 "$INHIBIT_PIDFILE" | tr -d '\r') || true
case "$inhibit_out" in
    INHIBIT_PID=*)
        INHIBIT_ACTIVE=1
        printf 'idle inhibitor pid %s\n' "${inhibit_out#INHIBIT_PID=}" ;;
    *) warn "no idle inhibitor; the session can still re-lock mid-run" ;;
esac

lock_out=$(guest clear-lock "$BIN_ABS" | tr -d '\r') || die "stale single-instance lock check failed"
printf '%s\n' "$lock_out"

# ---------------------------------------------------------------------------
# Launch from the caller's working directory.
# ---------------------------------------------------------------------------
LAUNCH_ATTEMPTED=1
flag=no
[ "$ENABLE_SYSTEM_APPS" = 1 ] && flag=yes
launch_out=$(guest launch "$WORKDIR" "$BIN_ABS" "$flag" "$REMOTE_LOG" | tr -d '\r') \
    || die "launch failed; see $OUT_DIR/run.log"
APP_PID=$(printf '%s\n' "$launch_out" | sed -n 's/^PID=//p')
[ -n "$APP_PID" ] || die "launch did not report a pid: $launch_out"
printf 'launched pid %s%s\n' "$APP_PID" "$([ "$flag" = yes ] && echo ' with --enable-system-apps')"

window_out=$(guest wait-window "$APP_PID" "$WINDOW_TIMEOUT" | tr -d '\r') \
    || die "no usable window (a 1x1 helper does not count); see the window list and run.log"
WINDOW=$(printf '%s\n' "$window_out" | sed -n 's/^WIN=\([^ ]*\).*/\1/p')
WIN_X=$(printf '%s\n' "$window_out" | sed -n 's/.* X=\([0-9-]*\).*/\1/p')
WIN_Y=$(printf '%s\n' "$window_out" | sed -n 's/.* Y=\([0-9-]*\).*/\1/p')
WIDTH=$(printf '%s\n' "$window_out" | sed -n 's/.* WIDTH=\([0-9]*\).*/\1/p')
HEIGHT=$(printf '%s\n' "$window_out" | sed -n 's/.* HEIGHT=\([0-9]*\).*/\1/p')
[ -n "$WINDOW" ] && [ "${WIDTH:-0}" -gt 100 ] && [ "${HEIGHT:-0}" -gt 100 ] \
    || die "window probe returned no real window: $window_out"
printf 'window %s at %s,%s size %sx%s\n' "$WINDOW" "$WIN_X" "$WIN_Y" "$WIDTH" "$HEIGHT"

# ---------------------------------------------------------------------------
# The acceptance set. One line per state: name|operator-visible trigger.
# setup_<name with - replaced by _> performs exactly that trigger.
# ---------------------------------------------------------------------------
STATES=(
"01-default-desktop|window activated, pointer parked bottom-right, no further input"
"02-menu-first|click the first top-bar menu button at window +46,+12"
"03-menu-second|click the second top-bar menu button at window +120,+12"
"04-launcher|Ctrl+Space with the Canopy window focused"
"05-settings|Ctrl+Alt+S with the Canopy window focused"
"06-quick-controls|Ctrl+Alt+Q with the Canopy window focused"
"07-notification-center|Ctrl+Alt+N with the Canopy window focused"
"08-after-escape|Escape pressed once from the notification-centre state"
)

setup_01_default_desktop() {
    guest activate "$WINDOW"
    guest move "$WINDOW" "$((WIDTH - 40))" "$((HEIGHT - 40))"
}
setup_02_menu_first() {
    guest key "$WINDOW" Escape
    guest click "$WINDOW" 46 12
}
setup_03_menu_second() {
    guest key "$WINDOW" Escape
    guest click "$WINDOW" 120 12
}
setup_04_launcher() {
    guest key "$WINDOW" Escape
    guest key "$WINDOW" ctrl+space
}
setup_05_settings() {
    guest key "$WINDOW" Escape
    guest key "$WINDOW" ctrl+alt+s
}
setup_06_quick_controls() {
    guest key "$WINDOW" Escape
    guest key "$WINDOW" ctrl+alt+q
}
setup_07_notification_center() {
    guest key "$WINDOW" Escape
    guest key "$WINDOW" ctrl+alt+n
}
setup_08_after_escape() {
    guest key "$WINDOW" Escape
}

for row in "${STATES[@]}"; do
    IFS='|' read -r name trigger <<< "$row"
    setup_fn="setup_${name//-/_}"
    declare -F "$setup_fn" >/dev/null || die "state $name has no trigger implementation ($setup_fn)"

    guest alive "$APP_PID" >/dev/null || die "the app exited before state $name"
    "$setup_fn"
    sleep "$SETTLE"

    shot="$OUT_DIR/$name.png"
    "$VBOXMANAGE" controlvm "$VM_NAME" screenshotpng "$shot" >/dev/null 2>&1 \
        || die "VBoxManage screenshotpng failed for state $name"
    fsync_file "$shot" \
        || die "cannot fsync screenshot for state $name: $shot"
    shot_bytes=$(file_bytes "$shot") \
        || die "cannot stat screenshot for state $name: $shot"
    is_uint "$shot_bytes" || die "screenshot size is not numeric for state $name: $shot"
    [ "$shot_bytes" -gt 0 ] || die "screenshot is empty for state $name: $shot"
    shot_sha256=$(sha256_file "$shot") \
        || die "cannot sha256 screenshot for state $name: $shot"
    dims=$(png_dimensions "$shot") \
        || die "screenshot is not a readable PNG for state $name: $shot"
    shot_width=${dims% *}
    shot_height=${dims#* }

    windows=$(guest windows | tr -d '\r') || die "wmctrl window list failed at state $name"
    windows_json=""
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        windows_json+="\"$(json_escape "$line")\","
    done <<< "$windows"
    windows_json="[${windows_json%,}]"

    entry=$(printf '    {"name": "%s", "trigger": "%s", "captured_utc": "%s", "screenshot": "%s", "screenshot_sha256": "%s", "screenshot_bytes": %s, "screenshot_width": %s, "screenshot_height": %s, "window_list": %s}' \
        "$(json_escape "$name")" "$(json_escape "$trigger")" "$(host_utc)" \
        "$(json_escape "$name.png")" "$(json_escape "$shot_sha256")" \
        "$shot_bytes" "$shot_width" "$shot_height" "$windows_json")
    STATE_JSON+=("$entry")
    printf 'captured %s (%s)\n' "$name" "$trigger"
done

printf 'captured %s/%s states; manifest %s/manifest.json\n' \
    "${#STATE_JSON[@]}" "${#STATES[@]}" "$OUT_DIR"
exit 0
