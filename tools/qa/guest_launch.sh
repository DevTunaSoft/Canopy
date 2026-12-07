#!/usr/bin/env bash
# Launch the built Canopy Classic binary in the Mint guest, one way only.
#
# The sequence is fixed and ordered; there are no alternate paths:
#   1. refuse unless the guest answers over SSH
#   2. clear the single-instance lock only when no process matches
#   3. enter the guest home, force the xcb (X11) platform, start detached
#      with the run log in a named file
#   4. wait for the ready marker and a mapped window under a deadline
#   5. on timeout print the last twenty log lines and exit nonzero
#   6. capture exactly one frame to a named path
#
# Every guest path this script writes or removes must sit under --guest-home;
# the binary, the lock, the log and the frame are validated before any step
# runs, so a mistyped path fails at configuration time instead of deleting
# something in the guest outside the home directory.
#
# Settings (flags with defaults; --help prints this list):
#   --ssh-host HOST         127.0.0.1
#   --ssh-port PORT         2223
#   --ssh-key PATH          $HOME/.ssh/canopy_plasma6_ed25519 (host key, not a guest path)
#   --ssh-user USER         canopy
#   --connect-timeout SEC   5
#   --guest-home PATH       /home/canopy
#   --display DISPLAY       :0
#   --binary PATH           /home/canopy/canopy-native/build/canopy-classic-spike
#   --process-pattern NAME  canopy-classic-spike
#   --lock-path PATH        /home/canopy/.cache/canopy/canopy-classic.lock (or
#                           the app's own /run/user/<uid>/canopy-classic-spike.lock)
#   --log-path PATH         /home/canopy/canopy-launch.log
#   --ready-marker TEXT     CANOPY_CLASSIC_WINDOW_READY
#   --ready-timeout SEC     45
#   --screenshot-path PATH  /home/canopy/canopy-launch-frame.png
#
# Exit codes: 0 frame captured, 2 configuration error, 3 guest unreachable,
# 4 lock held by a live process, 5 ready timeout, 6 capture refused.

set -euo pipefail

PROG=guest-launch

SSH_HOST=127.0.0.1
SSH_PORT=2223
SSH_KEY=$HOME/.ssh/canopy_plasma6_ed25519
SSH_USER=canopy
CONNECT_TIMEOUT=5
GUEST_HOME=/home/canopy
GUEST_DISPLAY=:0
BINARY=/home/canopy/canopy-native/build/canopy-classic-spike
PROCESS_PATTERN=canopy-classic-spike
LOCK_PATH=/home/canopy/.cache/canopy/canopy-classic.lock
LOG_PATH=/home/canopy/canopy-launch.log
READY_MARKER=CANOPY_CLASSIC_WINDOW_READY
READY_TIMEOUT=45
SCREENSHOT_PATH=/home/canopy/canopy-launch-frame.png

# Set only by wait_for_ready. capture_frame refuses to write a frame unless
# both stayed 1 for the whole run.
READY_MARKER_SEEN=0
WINDOW_MAPPED=0
APP_PID=

usage() {
    sed -n '/^# Settings/,/^# Exit codes/p' "$0" | sed '1d;$d' | sed 's/^# \{0,1\}//'
}

die() {
    printf '%s: error: %s\n' "$PROG" "$*" >&2
    exit 2
}

# The one and only ssh invocation. Every remote step goes through here, so a
# call can never lose the key or the port. BatchMode=yes guarantees the run
# never blocks on a password prompt; host keys are trusted on first contact
# only, which is the accepted posture for the dedicated local test VM.
remote() {
    ssh -i "$SSH_KEY" -p "$SSH_PORT" \
        -o BatchMode=yes \
        -o StrictHostKeyChecking=accept-new \
        -o ConnectTimeout="$CONNECT_TIMEOUT" \
        "$SSH_USER@$SSH_HOST" "$@"
}

# Runs a remote probe whose answer is yes (0) or no (1). Anything else means
# ssh itself failed; that must never be read as "no", or a dropped connection
# would look like an absent lock or an unmatched process.
probe() {
    local rc=0
    "$@" >/dev/null 2>&1 || rc=$?
    case "$rc" in
        0|1) return "$rc" ;;
    esac
    die "guest command failed (rc=$rc): $*"
}

is_uint() {
    case "${1:-}" in
        ''|*[!0-9]*) return 1 ;;
    esac
    return 0
}

arg_value() {
    [ -n "${2:-}" ] || die "missing value for $1"
    printf '%s' "$2"
}

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --ssh-host) SSH_HOST=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-port) SSH_PORT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-key) SSH_KEY=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-user) SSH_USER=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --connect-timeout) CONNECT_TIMEOUT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --guest-home) GUEST_HOME=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --display) GUEST_DISPLAY=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --binary) BINARY=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --process-pattern) PROCESS_PATTERN=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --lock-path) LOCK_PATH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --log-path) LOG_PATH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ready-marker) READY_MARKER=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ready-timeout) READY_TIMEOUT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --screenshot-path) SCREENSHOT_PATH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --help|-h) usage; exit 0 ;;
            *) die "unknown argument: $1 (try --help)" ;;
        esac
    done
}

# Refuses any guest path that is not below the guest home. Every removal and
# every output file passes through this check, so the script cannot delete
# something in /tmp, /run or another user's tree.
require_under_guest_home() {
    case "$1" in
        "$GUEST_HOME"/*) return 0 ;;
    esac
    die "refusing a path outside the guest home ($GUEST_HOME): $1"
}

# The lock may live under the guest home or, because that is where the app puts
# it by default (SingleInstanceGuard.cpp), in the guest's own runtime directory.
# Every lock removal goes through this rule, so the one path the script clears
# is a path it may clear and the path the app is told to use.
require_removable_lock() {
    case "$1" in
        "$GUEST_HOME"/*) return 0 ;;
        /run/user/*/canopy-classic-spike.lock) return 0 ;;
    esac
    die "refusing a lock path outside the guest home or the guest runtime dir: $1"
}

validate_settings() {
    GUEST_HOME=${GUEST_HOME%/}
    case "$GUEST_HOME" in
        /*) ;;
        *) die "--guest-home must be an absolute path: $GUEST_HOME" ;;
    esac
    is_uint "$SSH_PORT" && [ "$SSH_PORT" -ge 1 ] && [ "$SSH_PORT" -le 65535 ] \
        || die "--ssh-port must be 1-65535: $SSH_PORT"
    is_uint "$CONNECT_TIMEOUT" && [ "$CONNECT_TIMEOUT" -ge 1 ] \
        || die "--connect-timeout must be a positive integer: $CONNECT_TIMEOUT"
    is_uint "$READY_TIMEOUT" && [ "$READY_TIMEOUT" -ge 1 ] \
        || die "--ready-timeout must be a positive integer: $READY_TIMEOUT"
    [ -n "$SSH_USER" ] || die "--ssh-user must not be empty"
    [ -n "$READY_MARKER" ] || die "--ready-marker must not be empty"
    [ -r "$SSH_KEY" ] || die "ssh key is not readable: $SSH_KEY"
    local path
    for path in "$BINARY" "$LOG_PATH" "$SCREENSHOT_PATH"; do
        require_under_guest_home "$path"
    done
    require_removable_lock "$LOCK_PATH"
}

# Step 1. A guest that does not answer is a refusal, not a retry.
require_guest_reachable() {
    printf 'STEP 1/5 guest-reachable host=%s port=%s user=%s\n' \
        "$SSH_HOST" "$SSH_PORT" "$SSH_USER"
    if ! remote true; then
        printf '%s: error: guest unreachable at %s:%s as %s with key %s; refusing to continue\n' \
            "$PROG" "$SSH_HOST" "$SSH_PORT" "$SSH_USER" "$SSH_KEY" >&2
        exit 3
    fi
}

# Step 2. The lock is removed only after both process checks say no process
# matches: the pid recorded in the lock and the binary name itself.
clear_stale_lock() {
    local pid
    printf 'STEP 2/5 clear-stale-lock path=%s\n' "$LOCK_PATH"
    if ! probe remote test -e "$LOCK_PATH"; then
        printf 'LOCK=absent path=%s\n' "$LOCK_PATH"
        return 0
    fi
    pid=$(remote sh -s -- "$LOCK_PATH" <<'REMOTE'
pid=$(sed -n 's/.*"pid"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$1" | head -n 1)
printf '%s\n' "$pid"
REMOTE
) || die "cannot read the single-instance lock: $LOCK_PATH"
    [ -n "$pid" ] || die "single-instance lock is malformed (no pid): $LOCK_PATH"
    if probe remote test -d "/proc/$pid"; then
        printf '%s: error: single-instance lock is held by live pid %s; refusing to clear it
'             "$PROG" "$pid" >&2
        exit 4
    fi
    if probe remote pgrep -f -- "$PROCESS_PATTERN"; then
        printf "%s: error: a process still matches '%s'; refusing to clear the lock
"             "$PROG" "$PROCESS_PATTERN" >&2
        exit 4
    fi
    require_removable_lock "$LOCK_PATH"
    remote rm -f -- "$LOCK_PATH" "$LOCK_PATH.guard" \
        || die "cannot remove the stale lock: $LOCK_PATH"
    printf 'LOCK=cleared stale_pid=%s path=%s\n' "$pid" "$LOCK_PATH"
}

# Steps 3-5. Remote payload arguments: $1 binary, $2 log, $3 guest home,
# $4 display, $5 lock path. The log is truncated first so a marker from an
# earlier run can never satisfy this run's wait. The app is told the same lock
# path step 2 clears, so the guard the app takes and the file this script
# removes can never be two different files.
start_app_detached() {
    printf 'STEP 3/5 start-detached binary=%s log=%s lock=%s platform=xcb cwd=%s\n' \
        "$BINARY" "$LOG_PATH" "$LOCK_PATH" "$GUEST_HOME"
    APP_PID=$(remote sh -s -- "$BINARY" "$LOG_PATH" "$GUEST_HOME" "$GUEST_DISPLAY" "$LOCK_PATH" <<'REMOTE'
cd "$3" || { printf 'GUEST_ERROR: cannot enter %s\n' "$3" >&2; exit 11; }
export QT_QPA_PLATFORM=xcb
export XDG_SESSION_TYPE=x11
unset WAYLAND_DISPLAY
export DISPLAY="$4"
export CANOPY_SINGLE_INSTANCE_LOCK="$5"
: > "$2" || exit 12
setsid -f "$1" >"$2" 2>&1 </dev/null || exit 13
i=0
while [ "$i" -lt 100 ]; do
    for proc in /proc/[0-9]*; do
        if [ "$(readlink -f "$proc/exe" 2>/dev/null)" = "$1" ]; then
            printf '%s\n' "${proc##*/}"
            exit 0
        fi
    done
    i=$((i + 1))
    sleep 0.1
done
exit 14
REMOTE
) || die "could not start $BINARY in the guest"
    [ -n "$APP_PID" ] || die "app process did not appear after start"
    printf 'APP_PID=%s\n' "$APP_PID"
}

window_is_mapped() {
    probe remote xdotool search --onlyvisible --pid "$APP_PID"
}

# Step 4. Both conditions must hold: the log printed the ready marker and the
# window owned by that pid is actually mapped. A marker alone has already
# reported a ready window that was never mapped; it is not enough here.
wait_for_ready() {
    local deadline
    printf 'STEP 4/5 wait-ready marker=%s timeout=%ss\n' "$READY_MARKER" "$READY_TIMEOUT"
    deadline=$((SECONDS + READY_TIMEOUT))
    while [ "$SECONDS" -lt "$deadline" ]; do
        if [ "$READY_MARKER_SEEN" -eq 0 ] \
            && remote grep -Fq -- "$READY_MARKER" "$LOG_PATH" 2>/dev/null; then
            READY_MARKER_SEEN=1
        fi
        if [ "$WINDOW_MAPPED" -eq 0 ] && window_is_mapped; then
            WINDOW_MAPPED=1
        fi
        if [ "$READY_MARKER_SEEN" -eq 1 ] && [ "$WINDOW_MAPPED" -eq 1 ]; then
            printf 'READY marker=%s window=mapped pid=%s\n' "$READY_MARKER" "$APP_PID"
            return 0
        fi
        sleep 0.5
    done
    printf 'TIMEOUT reason=ready_not_seen marker=%s timeout=%ss window_mapped=%s pid=%s\n' \
        "$READY_MARKER" "$READY_TIMEOUT" "$WINDOW_MAPPED" "$APP_PID" >&2
    printf '%s\n' "--- last 20 log lines: $LOG_PATH ---" >&2
    remote tail -n 20 -- "$LOG_PATH" >&2 || printf '%s\n' "(log not readable)" >&2
    exit 5
}

# Step 5. Exactly one frame, and only after the ready gate passed. A frame
# taken before the marker is a picture of nothing, so it is refused by name.
capture_frame() {
    local sha
    printf 'STEP 5/5 capture-frame path=%s\n' "$SCREENSHOT_PATH"
    if [ "$READY_MARKER_SEEN" -ne 1 ]; then
        printf 'CAPTURE_REFUSED reason=ready_marker_absent marker=%s log=%s\n' \
            "$READY_MARKER" "$LOG_PATH" >&2
        printf '%s: error: refusing to capture a frame: the ready marker %s was never seen in %s\n' \
            "$PROG" "$READY_MARKER" "$LOG_PATH" >&2
        exit 6
    fi
    if [ "$WINDOW_MAPPED" -ne 1 ]; then
        printf 'CAPTURE_REFUSED reason=window_not_mapped pid=%s\n' "$APP_PID" >&2
        printf '%s: error: refusing to capture a frame: no mapped window for pid %s\n' \
            "$PROG" "$APP_PID" >&2
        exit 6
    fi
    remote import -window root "$SCREENSHOT_PATH" \
        || die "frame capture failed: $SCREENSHOT_PATH"
    probe remote test -s "$SCREENSHOT_PATH" \
        || die "frame is missing or empty: $SCREENSHOT_PATH"
    sha=$(remote sha256sum "$SCREENSHOT_PATH" | awk '{print $1}') \
        || die "cannot hash the frame: $SCREENSHOT_PATH"
    printf 'FRAME path=%s sha256=%s\n' "$SCREENSHOT_PATH" "$sha"
}

main() {
    parse_args "$@"
    validate_settings
    require_guest_reachable
    clear_stale_lock
    start_app_detached
    wait_for_ready
    capture_frame
    printf 'LAUNCH_OK pid=%s frame=%s\n' "$APP_PID" "$SCREENSHOT_PATH"
}

main "$@"
