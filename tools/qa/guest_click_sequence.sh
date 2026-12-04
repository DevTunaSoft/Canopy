#!/usr/bin/env bash
# Drive the documented Canopy Classic guest acceptance sequence over SSH and
# record evidence that cannot lie about what it did not see.
#
# Tonight the sequence was performed by hand: screenshot, read pixels, guess a
# coordinate, click, read the log, repeat. Two clicks landed on the wrong
# target because the display had come back at 1024x768 instead of 1920x1080 and
# the coordinates had been computed for the old size. This script performs the
# whole sequence in one pass, fixes and VERIFIES the geometry before it clicks,
# and writes a VERDICT that says FAIL when a step's expected evidence is
# missing -- including the two panels whose event line cannot exist.
#
# It never starts, stops or resets the VM, never builds, never installs, and
# never kills a process. The guest must already be running with the app up, and
# the app's stdout/stderr must be going to --guest-log (guest_launch.sh does
# this).
#
# Required (flag or environment variable):
#   --ssh-host   CANOPY_SSH_HOST   guest address
#   --ssh-key    CANOPY_SSH_KEY    private key path (never written anywhere)
#   --out-dir    CANOPY_OUT_DIR    new evidence directory
#
# Optional:
#   --ssh-port N           default 2223
#   --ssh-user NAME        default canopy
#   --guest-log PATH       default /home/canopy/canopy-launch.log
#   --guest-home PATH      default /home/canopy
#   --display :N           default :0
#   --process-name NAME    default canopy-classic- (the 15-character comm)
#   --lock-path PATH       default: the guest's $XDG_RUNTIME_DIR/canopy-classic-spike.lock
#   --display-width N      default 1920   (set and verified before any click)
#   --display-height N     default 1080
#   --window-width N       default 1200   (window size, verified)
#   --window-height N      default 750
#   --settle SECONDS       default 2.5    (wait after each trigger)
#   --max-escapes N        default 6      (bound on the escape chain)
#   --dry-run              print the plan and exit 0 without SSH
#   --help                 print this header and exit 0
#
# Exit codes:
#   0  every step passed with its own evidence
#   2  configuration or preflight refusal; no step ran
#   3  at least one step failed: expected evidence missing or a trigger refused
#   4  no step failed, but at least one step is UNPROVEN and cannot be a pass
#   5  the guest stopped answering mid-run; the evidence directory is partial
#
# The SSH host, port and key are used in this process only. They are never
# echoed, logged, written to the evidence directory or stored anywhere else.

set -euo pipefail

PROG=guest-click
VERDICT_STATE=0
GUEST_TMP=""
GUEST_HELPER=""
OUT_DIR=""
RUN_LOG=""
STEP_LINES=()
EVENTS_TEXT=""
STEP_DRAIN_BEFORE=0
LOG_CURSOR=0
CURRENT_STEP=""
STEP_SLICE=""

die() { printf '%s: error: %s\n' "$PROG" "$*" >&2; exit 2; }
warn() { printf '%s: warning: %s\n' "$PROG" "$*" >&2; }
usage() { sed -n '2,47p' "$0" | sed 's/^# \{0,1\}//'; }

# ---------------------------------------------------------------------------
# Settings. Defaults are the documented ones from the acceptance runbook.
# ---------------------------------------------------------------------------
SSH_HOST="${CANOPY_SSH_HOST:-}"
SSH_PORT="${CANOPY_SSH_PORT:-2223}"
SSH_KEY="${CANOPY_SSH_KEY:-}"
SSH_USER="${CANOPY_SSH_USER:-canopy}"
OUT_DIR="${CANOPY_OUT_DIR:-}"
GUEST_LOG="${CANOPY_GUEST_LOG:-/home/canopy/canopy-launch.log}"
GUEST_HOME="${CANOPY_GUEST_HOME:-/home/canopy}"
GUEST_DISPLAY="${CANOPY_GUEST_DISPLAY:-:0}"
# Linux truncates comm to 15 characters, so canopy-classic-spike shows up as
# "canopy-classic-". pgrep -x matches that name exactly. pgrep -f would also
# match this script's own ssh command line, which carries the binary name and
# the log path; that is the self-kill trap, and -f is not used anywhere here.
PROCESS_NAME="${CANOPY_PROCESS_NAME:-canopy-classic-}"
# Empty means "ask the guest", which resolves the app's own defaultLockPath():
# ${XDG_RUNTIME_DIR}/canopy-classic-spike.lock.
LOCK_PATH="${CANOPY_LOCK_PATH:-}"
DISPLAY_WIDTH="${CANOPY_DISPLAY_WIDTH:-1920}"
DISPLAY_HEIGHT="${CANOPY_DISPLAY_HEIGHT:-1080}"
WINDOW_WIDTH="${CANOPY_WINDOW_WIDTH:-1200}"
WINDOW_HEIGHT="${CANOPY_WINDOW_HEIGHT:-750}"
SETTLE="${CANOPY_SETTLE:-2.5}"
MAX_ESCAPES="${CANOPY_MAX_ESCAPES:-6}"
DRY_RUN=0

arg_value() { [ "$#" -ge 2 ] && [ -n "${2:-}" ] || die "option $1 needs a value"; printf '%s' "$2"; }

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --ssh-host)       SSH_HOST=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-port)       SSH_PORT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-key)        SSH_KEY=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-user)       SSH_USER=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --out-dir)        OUT_DIR=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --guest-log)      GUEST_LOG=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --guest-home)     GUEST_HOME=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --display)        GUEST_DISPLAY=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --process-name)   PROCESS_NAME=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --lock-path)      LOCK_PATH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --display-width)  DISPLAY_WIDTH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --display-height) DISPLAY_HEIGHT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --window-width)   WINDOW_WIDTH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --window-height)  WINDOW_HEIGHT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --settle)         SETTLE=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --max-escapes)    MAX_ESCAPES=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --dry-run)        DRY_RUN=1; shift ;;
            --help|-h)        usage; exit 0 ;;
            *) die "unknown argument: $1 (see --help)" ;;
        esac
    done
}

is_uint() { case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac; }

validate_settings() {
    if [ "$DRY_RUN" -eq 0 ]; then
        [ -n "$SSH_HOST" ] || die "missing --ssh-host (or CANOPY_SSH_HOST)"
        [ -n "$SSH_KEY" ] || die "missing --ssh-key (or CANOPY_SSH_KEY)"
        [ -n "$OUT_DIR" ] || die "missing --out-dir (or CANOPY_OUT_DIR)"
        [ -r "$SSH_KEY" ] || die "ssh key is not readable: $SSH_KEY"
    fi
    is_uint "$SSH_PORT" || die "ssh port is not a number: $SSH_PORT"
    [ "$SSH_PORT" -ge 1 ] && [ "$SSH_PORT" -le 65535 ] || die "ssh port out of range: $SSH_PORT"
    is_uint "$DISPLAY_WIDTH" || die "display width is not a number: $DISPLAY_WIDTH"
    is_uint "$DISPLAY_HEIGHT" || die "display height is not a number: $DISPLAY_HEIGHT"
    is_uint "$WINDOW_WIDTH" || die "window width is not a number: $WINDOW_WIDTH"
    is_uint "$WINDOW_HEIGHT" || die "window height is not a number: $WINDOW_HEIGHT"
    is_uint "$MAX_ESCAPES" || die "max escapes is not a number: $MAX_ESCAPES"
    [ "$WINDOW_WIDTH" -le "$DISPLAY_WIDTH" ] || die "window is wider than the display"
    [ "$WINDOW_HEIGHT" -le "$DISPLAY_HEIGHT" ] || die "window is taller than the display"
    case "$GUEST_DISPLAY" in :*) ;; *) die "display must look like :0, got $GUEST_DISPLAY" ;; esac
    GUEST_HOME=${GUEST_HOME%/}
    case "$GUEST_LOG" in "$GUEST_HOME"/*) ;; *) die "guest log must be under $GUEST_HOME: $GUEST_LOG" ;; esac
    if [ -n "$LOCK_PATH" ]; then
        case "$LOCK_PATH" in /*) ;; *) die "lock path must be absolute: $LOCK_PATH" ;; esac
    fi
}

# ---------------------------------------------------------------------------
# SSH plumbing. One shape, one place: every guest action goes through remote().
# BatchMode=yes keeps a missing key a failure instead of a prompt, and
# accept-new pins a first-seen host key without ever disabling verification.
# ---------------------------------------------------------------------------
remote() {
    ssh -i "$SSH_KEY" -p "$SSH_PORT" \
        -o BatchMode=yes -o StrictHostKeyChecking=accept-new \
        -o ConnectTimeout=10 -o LogLevel=ERROR \
        "$SSH_USER@$SSH_HOST" "$@"
}

require_guest_reachable() {
    remote true >/dev/null 2>&1 || die "guest unreachable: no answer on the configured SSH endpoint (start the guest first; this script never starts it)"
}

guest() { remote "DISPLAY='$GUEST_DISPLAY' bash '$GUEST_HELPER' $*"; }

# ---------------------------------------------------------------------------
# Guest helper. Uploaded once into the guest cache, removed by the EXIT trap.
# It holds every guest-side action so the host side stays a driver, and so no
# step can smuggle in an unverified coordinate of its own.
# ---------------------------------------------------------------------------
write_guest_helper() {
    cat <<'GUEST_HELPER'
#!/usr/bin/env bash
# Uploaded by tools/qa/guest_click_sequence.sh; removed by its EXIT trap.
set -uo pipefail
: "${DISPLAY:?DISPLAY is required}"
export QT_QPA_PLATFORM=xcb
say() { printf '%s\n' "$*"; }
fail() { printf 'GUEST_ERROR: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || fail "missing_tool=$1"; }

# One instance, by exact comm, never by command line: -f would match the ssh
# command that carries the binary name and kill the wrong thing.
instance_list() { # process-name
    pgrep -x -- "$1" 2>/dev/null || true
}

window_for() { # process-name
    local id pid found=""
    local pids=" $(instance_list "$1" | tr '\n' ' ') "
    [ "$pids" != "  " ] || fail "no_process_named=$1"
    for id in $(xdotool search --onlyvisible --name "Canopy Classic" 2>/dev/null || true); do
        pid=$(xdotool getwindowpid "$id" 2>/dev/null || echo 0)
        case "$pids" in *" $pid "*) found=$id; break ;; esac
    done
    [ -n "$found" ] || fail "no_window_owned_by=$1"
    printf '%s' "$found"
}

cmd_preflight() { # process-name lock-path-or-empty
    local t pids lock pid
    for t in xdotool wmctrl xrandr import pgrep; do need "$t"; done
    xdotool getdisplaygeometry >/dev/null 2>&1 || fail "display_unusable=$DISPLAY"
    pids=$(instance_list "$1")
    say "INSTANCE=$(printf '%s' "$pids" | grep -c . || true)"
    say "INSTANCE_PID=$(printf '%s\n' "$pids" | head -1)"
    if [ -z "$2" ]; then
        lock="${XDG_RUNTIME_DIR:-/tmp}/canopy-classic-spike.lock"
    else
        lock=$2
    fi
    say "LOCK_PATH=$lock"
    if [ -e "$lock" ]; then
        pid=$(sed -n 's/.*"pid":[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$lock" | head -1)
        [ -n "$pid" ] || fail "lock_malformed=$lock"
        say "LOCK=held pid=$pid"
    else
        say "LOCK=absent"
    fi
    say "TOOLS=ok"
}

cmd_geometry() { # process-name
    local out win
    out=$(xdotool getdisplaygeometry) || fail "display_unreadable"
    say "DISPLAY=${out// /x}"
    win=$(window_for "$1") || fail "window_not_found=$1"
    say "WINDOW_ID=$win"
    xdotool getwindowgeometry --shell "$win" 2>/dev/null \
        | grep -E '^(WINDOW|X|Y|WIDTH|HEIGHT)=' || fail "window_geometry_unreadable=$win"
}

cmd_set_display() { # width height
    local w=$1 h=$2 out modes
    out=$(xrandr --current 2>/dev/null | awk '/ connected/ {print $1; exit}')
    [ -n "$out" ] || fail "no_connected_output"
    if xrandr --output "$out" --mode "${w}x${h}" 2>/dev/null; then
        say "DISPLAY_SET=$out ${w}x${h}"
        return 0
    fi
    modes=$(xrandr --current 2>/dev/null | sed -n 's/^  \([0-9][0-9]*x[0-9][0-9]*\).*/\1/p' | sort -u | tr '\n' ' ')
    fail "display_mode_unavailable output=$out want=${w}x${h} available=${modes:-none}"
}

cmd_resize() { # window width height
    local win=$1 w=$2 h=$3 geom got
    xdotool windowsize "$win" "$w" "$h" || fail "window_resize_failed=$win"
    sleep 0.4
    geom=$(xdotool getwindowgeometry --shell "$win" 2>/dev/null) || fail "window_geometry_unreadable=$win"
    got="$(printf '%s\n' "$geom" | sed -n 's/^WIDTH=//p')x$(printf '%s\n' "$geom" | sed -n 's/^HEIGHT=//p')"
    # Verify rather than assume: a window manager can refuse a size, and a
    # click computed for the requested size would then land elsewhere.
    [ "$got" = "${w}x${h}" ] || fail "window_geometry_mismatch want=${w}x${h} got=$got"
    printf '%s\n' "$geom" | grep -E '^(WINDOW|X|Y|WIDTH|HEIGHT)='
}

cmd_activate() { # window
    xdotool windowactivate --sync "$1" || fail "window_activate_failed=$1"
    xdotool windowfocus --sync "$1" 2>/dev/null || true
    sleep 0.3
    say "ACTIVATED=$1"
}

cmd_key() { # window keys
    xdotool windowactivate --sync "$1" || fail "window_activate_failed=$1"
    sleep 0.3
    xdotool key --clearmodifiers "$2" || fail "key_failed=$2"
    say "KEY=$2"
}

# Absolute screen click, from a measured rectangle only. The host refuses to
# call this without one, and refuses a rectangle outside the window.
cmd_click_at() { # x y
    local x=$1 y=$2
    case "$x" in ''|*[!0-9]*) fail "invalid_click_x=$x" ;; esac
    case "$y" in ''|*[!0-9]*) fail "invalid_click_y=$y" ;; esac
    xdotool mousemove --sync "$x" "$y" || fail "pointer_move_failed=$x,$y"
    sleep 0.2
    xdotool click 1 || fail "click_failed=$x,$y"
    say "CLICKED=$x,$y"
}

cmd_move() { # window x y
    xdotool windowactivate --sync "$1" || fail "window_activate_failed=$1"
    xdotool mousemove --window "$1" "$2" "$3" || fail "pointer_move_failed=$2,$3"
    say "MOVED=$2,$3"
}

# Accessibility-tree measurement. xdotool sees the X window, never the QML
# items inside it, so a pixel target must be read from the tree by accessible
# name and never derived from an offset. Emits TARGET lines in screen pixels,
# the same space click-at uses.
read -r -d '' MEASURE_PY <<'MEASURE_PY' || true
import sys

WANT = {}
for spec in sys.argv[1:]:
    if "=" not in spec:
        continue
    label, accessible = spec.split("=", 1)
    WANT[accessible.strip()] = label.strip()


def collect(root, children, name, extents):
    found, stack = [], [root]
    while stack:
        node = stack.pop()
        try:
            key = (name(node) or "").strip()
        except Exception:
            key = ""
        if key in WANT:
            try:
                box = extents(node)
            except Exception:
                box = None
            if box and box[2] > 0 and box[3] > 0:
                found.append((WANT[key], box))
        try:
            stack.extend(list(children(node)))
        except Exception:
            pass
    return found


def emit(found):
    seen = set()
    for label, (x, y, w, h) in sorted(found, key=lambda item: (item[1][1], item[1][0])):
        key = (label, x, y, w, h)
        if key in seen:
            continue
        seen.add(key)
        print("TARGET name=%s x=%d y=%d w=%d h=%d" % (label, x, y, w, h))


def via_pyatspi():
    import pyatspi

    def children(node):
        return [node.getChildAtIndex(i) for i in range(node.childCount)]

    def name(node):
        return node.name or ""

    def extents(node):
        e = node.queryComponent().getExtents(pyatspi.DESKTOP_COORDS)
        return (e.x, e.y, e.width, e.height)

    return collect(pyatspi.Registry.getDesktop(0), children, name, extents)


def via_gi():
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    def children(node):
        return [node.get_child_at_index(i) for i in range(node.get_child_count())]

    def name(node):
        return node.get_name() or ""

    def extents(node):
        r = node.get_component().get_extents(Atspi.CoordType.SCREEN)
        return (r.x, r.y, r.width, r.height)

    return collect(Atspi.get_desktop(0), children, name, extents)


attempted = 0
for attempt in (via_pyatspi, via_gi):
    try:
        found = attempt()
    except ImportError:
        continue
    except Exception as exc:
        attempted += 1
        sys.stderr.write("reason=atspi_error detail=%s\n" % exc)
        continue
    attempted += 1
    emit(found)
    sys.exit(0)

sys.stderr.write("reason=%s\n" % ("atspi_unavailable" if attempted else "no_atspi_client"))
sys.exit(3)
MEASURE_PY

cmd_measure() { # name...
    local out
    command -v python3 >/dev/null 2>&1 || fail "reason=measure_unavailable detail=no_python3"
    out=$(python3 -c "$MEASURE_PY" "$@" 2>&1) \
        || fail "reason=measure_unavailable detail=$(printf '%s' "$out" | tr '\n' ' ')"
    printf '%s\n' "$out"
    printf '%s\n' "$out" | grep -q '^TARGET ' || fail "reason=no_target_measured names=$*"
}

cmd_windows() { wmctrl -lG || fail "wmctrl_failed"; }

cmd_log_size() { # log
    [ -r "$1" ] || fail "log_unreadable=$1"
    printf '%s\n' "$(wc -c < "$1" | tr -d '[:space:]')"
}

cmd_log_tail() { # log offset
    local log=$1 off=$2 size
    [ -r "$log" ] || fail "log_unreadable=$log"
    size=$(wc -c < "$log" | tr -d '[:space:]')
    [ "$size" -ge "$off" ] || fail "log_rotated size=$size offset=$off"
    tail -c +"$((off + 1))" -- "$log"
}

verb_list() { declare -F | awk '{print $3}' | sed -n 's/^cmd_//p' | tr '_' '-' | sort; }

case "${1:-}" in
    -h|--help|help) printf 'verbs: %s\n' "$(verb_list | tr '\n' ' ')"; exit 0 ;;
    '') printf 'usage: %s <verb> [args...]\n' "$(basename "$0")" >&2; exit 2 ;;
esac
verb=$1; shift
declare -F "cmd_${verb//-/_}" >/dev/null 2>&1 || { printf 'unknown verb: %s\n' "$verb" >&2; exit 2; }
"cmd_${verb//-/_}" "$@"
GUEST_HELPER
}

# ---------------------------------------------------------------------------
# Evidence plumbing.
# ---------------------------------------------------------------------------
say() {
    printf '%s\n' "$*"
    [ -n "$RUN_LOG" ] && printf '%s\n' "$*" >>"$RUN_LOG"
    return 0
}

sha256_file() { # path
    local out
    if command -v sha256sum >/dev/null 2>&1; then
        out=$(sha256sum "$1" | awk '{print $1}')
    elif command -v shasum >/dev/null 2>&1; then
        out=$(shasum -a 256 "$1" | awk '{print $1}')
    else
        return 1
    fi
    out=${out#\\}
    case "$out" in *[!0-9a-f]*) return 1 ;; esac
    [ "${#out}" -eq 64 ] || return 1
    printf '%s' "$out"
}

# Width and height straight from the PNG IHDR, in shell arithmetic, so the
# harness needs neither ImageMagick nor Python on the host to check a frame.
png_size() { # path -> "<w> <h>"
    local f=$1 bytes w h
    [ -s "$f" ] || return 1
    [ "$(head -c 8 "$f" | od -An -tx1 | tr -d ' \n')" = "89504e470d0a1a0a" ] || return 1
    bytes=$(od -An -tu1 -j16 -N8 "$f") || return 1
    set -- $bytes
    [ "$#" -eq 8 ] || return 1
    w=$(( $1 * 16777216 + $2 * 65536 + $3 * 256 + $4 ))
    h=$(( $5 * 16777216 + $6 * 65536 + $7 * 256 + $8 ))
    [ "$w" -gt 0 ] && [ "$h" -gt 0 ] || return 1
    printf '%s %s' "$w" "$h"
}

capture_png() { # host-path
    local path=$1 part="$1.part" dims
    rm -f "$part"
    if ! remote "DISPLAY='$GUEST_DISPLAY' import -window root png:-" >"$part" 2>"$OUT_DIR/.capture.err"; then
        rm -f "$part"
        return 1
    fi
    dims=$(png_size "$part") || { rm -f "$part"; return 1; }
    # A frame that is not the size we verified is evidence of a different
    # display, so it is discarded rather than filed.
    if [ "${dims% *}" -ne "$DISPLAY_WIDTH" ] || [ "${dims#* }" -ne "$DISPLAY_HEIGHT" ]; then
        rm -f "$part"
        printf 'frame_not_at_verified_size want=%sx%s got=%s\n' \
            "$DISPLAY_WIDTH" "$DISPLAY_HEIGHT" "${dims/ /x}" >&2
        return 1
    fi
    mv -- "$part" "$path"
    rm -f "$OUT_DIR/.capture.err"
    return 0
}

# ---------------------------------------------------------------------------
# Geometry: set it, then prove it took, before any coordinate is clicked.
# ---------------------------------------------------------------------------
GEOM_DISPLAY=""; GEOM_WINDOW=""; WINDOW_ID=""; WIN_X=0; WIN_Y=0
INSTANCE_COUNT=""; INSTANCE_PID=""; LOCK_STATE=""; LOCK_PID=""; LOCK_USED=""

read_geometry() {
    local out
    out=$(guest geometry "$PROCESS_NAME") || return 1
    GEOM_DISPLAY=$(printf '%s\n' "$out" | sed -n 's/^DISPLAY=//p' | head -1)
    WINDOW_ID=$(printf '%s\n' "$out" | sed -n 's/^WINDOW_ID=//p' | head -1)
    WIN_X=$(printf '%s\n' "$out" | sed -n 's/^X=//p' | head -1)
    WIN_Y=$(printf '%s\n' "$out" | sed -n 's/^Y=//p' | head -1)
    GEOM_WINDOW="$(printf '%s\n' "$out" | sed -n 's/^WIDTH=//p' | head -1)x$(printf '%s\n' "$out" | sed -n 's/^HEIGHT=//p' | head -1)"
    [ -n "$GEOM_DISPLAY" ] && [ -n "$WINDOW_ID" ] || return 1
    case "$WINDOW_ID" in ''|*[!0-9]*) return 1 ;; esac
    case "$WIN_X" in ''|*[!0-9-]*) WIN_X=0 ;; esac
    case "$WIN_Y" in ''|*[!0-9-]*) WIN_Y=0 ;; esac
    return 0
}

verify_geometry() {
    local want_display="${DISPLAY_WIDTH}x${DISPLAY_HEIGHT}" want_window="${WINDOW_WIDTH}x${WINDOW_HEIGHT}"
    read_geometry || return 1
    [ "$GEOM_DISPLAY" = "$want_display" ] || { printf 'display=%s want=%s\n' "$GEOM_DISPLAY" "$want_display" >&2; return 1; }
    [ "$GEOM_WINDOW" = "$want_window" ] || { printf 'window=%s want=%s\n' "$GEOM_WINDOW" "$want_window" >&2; return 1; }
    return 0
}

set_and_verify_geometry() {
    local out
    out=$(guest preflight "$PROCESS_NAME" "$LOCK_PATH") || { say "PREFLIGHT status=FAIL"; return 1; }
    say "PREFLIGHT $(printf '%s' "$out" | tr '\n' ' ')"
    INSTANCE_COUNT=$(printf '%s\n' "$out" | sed -n 's/^INSTANCE=//p' | head -1)
    INSTANCE_PID=$(printf '%s\n' "$out" | sed -n 's/^INSTANCE_PID=//p' | head -1)
    LOCK_USED=$(printf '%s\n' "$out" | sed -n 's/^LOCK_PATH=//p' | head -1)
    LOCK_STATE=$(printf '%s\n' "$out" | sed -n 's/^LOCK=\([a-z]*\).*/\1/p' | head -1)
    LOCK_PID=$(printf '%s\n' "$out" | sed -n 's/^LOCK=held pid=\([0-9][0-9]*\).*/\1/p' | head -1)

    if [ "$INSTANCE_COUNT" != "1" ]; then
        say "PREFLIGHT instance=FAIL reason=instance_count_${INSTANCE_COUNT:-unknown} (exactly one $PROCESS_NAME must be running)"
        return 1
    fi
    case "$LOCK_STATE" in
        absent) say "PREFLIGHT lock=absent path=$LOCK_USED" ;;
        held)
            if [ "$LOCK_PID" != "$INSTANCE_PID" ]; then
                say "PREFLIGHT lock=FAIL reason=stale_lock pid=$LOCK_PID instance=$INSTANCE_PID path=$LOCK_USED"
                return 1
            fi
            say "PREFLIGHT lock=held_by_instance pid=$LOCK_PID path=$LOCK_USED"
            ;;
        *) say "PREFLIGHT lock=FAIL reason=lock_unreadable path=$LOCK_USED"; return 1 ;;
    esac

    out=$(guest set-display "$DISPLAY_WIDTH" "$DISPLAY_HEIGHT") || { say "GEOMETRY display=FAILED"; return 1; }
    say "GEOMETRY $out"

    read_geometry || { say "GEOMETRY window=FAILED reason=window_not_found"; return 1; }
    out=$(guest resize "$WINDOW_ID" "$WINDOW_WIDTH" "$WINDOW_HEIGHT") || { say "GEOMETRY window=FAILED"; return 1; }
    say "GEOMETRY window=$(printf '%s' "$out" | tr '\n' ' ')"

    if ! verify_geometry; then
        say "GEOMETRY verified=NO"
        return 1
    fi
    say "GEOMETRY verified=YES display=${GEOM_DISPLAY} window=${GEOM_WINDOW} id=${WINDOW_ID}"
    return 0
}

# Re-read the geometry at click time. This is the check that would have caught
# tonight's 1024x768 reset: a stale constant is refused, not clicked.
require_geometry_unchanged() { # step
    if ! verify_geometry; then
        say "STEP $1 status=FAIL reason=geometry_changed_at_click"
        return 1
    fi
    return 0
}

# ---------------------------------------------------------------------------
# Measured click targets. No step passes a literal coordinate.
# ---------------------------------------------------------------------------
CLICK_X=""; CLICK_Y=""; CLICK_NAME=""; CLICK_SOURCE=""

derive_click_target() { # measure-text wanted win_x win_y win_w win_h
    local text=$1 want=$2 wx=$3 wy=$4 ww=$5 wh=$6
    local matches count x y w h v
    CLICK_X=""; CLICK_Y=""; CLICK_NAME=""; CLICK_SOURCE=""
    matches=$(printf '%s\n' "$text" | awk -v want="$want" '
        $1 == "TARGET" {
            n = ""; x = ""; y = ""; w = ""; h = ""
            for (i = 2; i <= NF; i++) {
                split($i, kv, "=")
                if (kv[1] == "name") n = kv[2]
                else if (kv[1] == "x") x = kv[2]
                else if (kv[1] == "y") y = kv[2]
                else if (kv[1] == "w") w = kv[2]
                else if (kv[1] == "h") h = kv[2]
            }
            if (n == want) print x, y, w, h
        }')
    [ -n "$matches" ] || { printf 'reason=target_unmeasured name=%s\n' "$want" >&2; return 1; }
    count=$(printf '%s\n' "$matches" | grep -c .)
    [ "$count" -eq 1 ] || { printf 'reason=target_ambiguous name=%s count=%s\n' "$want" "$count" >&2; return 1; }
    read -r x y w h <<<"$matches"
    for v in "$x" "$y" "$w" "$h"; do
        case "$v" in ''|*[!0-9-]*) printf 'reason=target_invalid name=%s rect=%s,%s,%s,%s\n' "$want" "$x" "$y" "$w" "$h" >&2; return 1 ;; esac
    done
    if [ "$w" -lt 8 ] || [ "$h" -lt 8 ] || [ "$w" -gt "$ww" ] || [ "$h" -gt "$wh" ]; then
        printf 'reason=target_implausible name=%s rect=%s,%s,%s,%s\n' "$want" "$x" "$y" "$w" "$h" >&2
        return 1
    fi
    if [ "$x" -lt "$wx" ] || [ "$y" -lt "$wy" ] \
        || [ $((x + w)) -gt $((wx + ww)) ] || [ $((y + h)) -gt $((wy + wh)) ]; then
        printf 'reason=target_outside_window name=%s rect=%s,%s,%s,%s\n' "$want" "$x" "$y" "$w" "$h" >&2
        return 1
    fi
    CLICK_X=$((x + w / 2))
    CLICK_Y=$((y + h / 2))
    CLICK_NAME=$want
    CLICK_SOURCE=atspi
    return 0
}

measure_and_click() { # step label accessible-name
    local step=$1 label=$2 accessible=$3 out
    out=$(guest measure "${label}=${accessible}") || {
        say "STEP $step status=FAIL reason=measure_unavailable name=$label"
        return 1
    }
    if ! derive_click_target "$out" "$label" "$WIN_X" "$WIN_Y" \
        "$WINDOW_WIDTH" "$WINDOW_HEIGHT" 2>"$OUT_DIR/.derive.err"; then
        say "STEP $step status=FAIL $(tr '\n' ' ' <"$OUT_DIR/.derive.err")"
        rm -f "$OUT_DIR/.derive.err"
        return 1
    fi
    rm -f "$OUT_DIR/.derive.err"
    say "TARGET $CLICK_NAME x=$CLICK_X y=$CLICK_Y window=${WIN_X},${WIN_Y}+${WINDOW_WIDTH}x${WINDOW_HEIGHT} source=$CLICK_SOURCE"
    guest click-at "$CLICK_X" "$CLICK_Y" >/dev/null || {
        say "STEP $step status=FAIL reason=click_failed"
        return 1
    }
    return 0
}

# ---------------------------------------------------------------------------
# The sequence. Eight documented states plus the closing escape chain.
#
# name|path|evidence|trigger
#   path      how the panel is reachable at this trunk; keyboard is used where
#             the dock has no affordance, and the row says so.
#   evidence  event:<overlay>:<rank>  a CLASSIC_OVERLAY_EVENT open line must
#                                     appear in this step's own log window
#             frame_only              no event exists; the frame may show it but
#                                     the step can never count as passed
#             geometry                the step is proved by the verified size
#             drain                   no overlay event may remain open
# ---------------------------------------------------------------------------
STEPS=(
"01-default-desktop|none|geometry|activate the window and park the pointer bottom-right"
"02-menu-file|menu_bar|frame_only|click the File menu button at its measured centre"
"03-menu-edit|menu_bar|frame_only|click the Edit menu button at its measured centre"
"04-dock-files|dock_tile|frame_only|click the Files dock tile at its measured centre"
"05-launcher|keyboard:no_dock_affordance|frame_only|Ctrl+Space with the window focused"
"06-settings|keyboard:no_dock_affordance|event:settings:4|Ctrl+Alt+S with the window focused"
"07-quick-controls|keyboard:no_dock_affordance|event:quick_controls:3|Ctrl+Alt+Q with the window focused"
"08-notification-center|keyboard:no_dock_affordance|frame_only|Ctrl+Alt+N with the window focused"
"09-escape-chain|keyboard|drain|Escape until no overlay event remains open"
)

# The two overlay items that declare no overlayStackEvent. Their open line
# cannot exist, so no step that depends on it can pass. Named here so the
# verdict says why instead of leaving a silent gap.
NO_EVENT_PANELS="launcher and notification-centre (LauncherOverlay.qml and NotificationCenter.qml declare no overlayStackEvent)"

setup_01_default_desktop() {
    guest activate "$WINDOW_ID" >/dev/null
    guest move "$WINDOW_ID" "$((WINDOW_WIDTH - 40))" "$((WINDOW_HEIGHT - 40))" >/dev/null
}
setup_02_menu_file() { guest key "$WINDOW_ID" Escape >/dev/null; measure_and_click 02-menu-file "File" "File menu"; }
setup_03_menu_edit() { guest key "$WINDOW_ID" Escape >/dev/null; measure_and_click 03-menu-edit "Edit" "Edit menu"; }
setup_04_dock_files() {
    guest key "$WINDOW_ID" Escape >/dev/null
    measure_and_click 04-dock-files "Files" "Files preview" || return 1
    # The dock tile toggles the in-window Files preview. It has no close event
    # either, so the documented close shortcut puts the shell back before the
    # overlays open; the next step's before-frame is the only witness.
    guest key "$WINDOW_ID" ctrl+w >/dev/null || true
    return 0
}
setup_05_launcher() { guest key "$WINDOW_ID" ctrl+space >/dev/null; }
setup_06_settings() { guest key "$WINDOW_ID" ctrl+alt+s >/dev/null; }
setup_07_quick_controls() { guest key "$WINDOW_ID" ctrl+alt+q >/dev/null; }
setup_08_notification_center() { guest key "$WINDOW_ID" ctrl+alt+n >/dev/null; }

setup_09_escape_chain() {
    local i=0 after
    after=$(open_overlay_count)
    say "ESCAPE_CHAIN open_before=$after"
    while [ "$i" -lt "$MAX_ESCAPES" ]; do
        guest key "$WINDOW_ID" Escape >/dev/null || return 1
        sleep 0.6
        i=$((i + 1))
        # Read the log between presses: the event that a press closed is the
        # only way this loop can know it made progress.
        consume_log || return 1
        after=$(open_overlay_count)
        say "ESCAPE_CHAIN press=$i open=$after"
        [ "$after" -eq 0 ] && break
    done
    [ "$after" -eq 0 ]
}

# ---------------------------------------------------------------------------
# Event bookkeeping. Only lines written during the step count as its evidence;
# a line from an earlier run in the same log is invisible to it.
# ---------------------------------------------------------------------------
# Advances the log cursor, appends the new bytes to the run's event text and to
# the current step's slice, and returns non-zero if the log shrank (a restart,
# which makes every later offset a guess).
consume_log() {
    local size slice
    size=$(guest log-size "$GUEST_LOG") || return 1
    if [ "$size" -lt "$LOG_CURSOR" ]; then
        printf 'log rotated: size=%s cursor=%s\n' "$size" "$LOG_CURSOR" >&2
        return 1
    fi
    slice=$(guest log-tail "$GUEST_LOG" "$LOG_CURSOR" | tr -d '\r') || return 1
    LOG_CURSOR=$size
    printf '%s\n' "$slice" >>"$OUT_DIR/$CURRENT_STEP.events.txt"
    STEP_SLICE+="$slice"$'\n'
    EVENTS_TEXT+="$slice"$'\n'
    return 0
}

open_overlay_count() {
    printf '%s\n' "$EVENTS_TEXT" | awk '
        /^CLASSIC_OVERLAY_EVENT/ {
            action = $2; id = $3
            sub(/^overlay=/, "", id)
            if (action == "open") open[id]++
            else if (action == "close" && open[id] > 0) open[id]--
        }
        END { n = 0; for (id in open) if (open[id] > 0) n += open[id]; print n }'
}

open_overlay_names() {
    printf '%s\n' "$EVENTS_TEXT" | awk '
        /^CLASSIC_OVERLAY_EVENT/ {
            action = $2; id = $3
            sub(/^overlay=/, "", id)
            if (action == "open") open[id]++
            else if (action == "close" && open[id] > 0) open[id]--
        }
        END { for (id in open) if (open[id] > 0) printf "%s ", id }'
}

EV_STATUS=""; EV_REASON=""; EV_OBSERVED=""

classify_evidence() { # evidence slice
    local evidence=$1 slice=$2 id rank after before
    EV_STATUS=""; EV_REASON=""; EV_OBSERVED="none"

    case "$evidence" in
        event:*)
            id=${evidence#event:}; id=${id%:*}
            rank=${evidence##*:}
            EV_OBSERVED=absent
            # Exact shape from the runbook; a rank that does not belong to the
            # id is not this overlay's open.
            if printf '%s\n' "$slice" | grep -Eq \
                "^CLASSIC_OVERLAY_EVENT open overlay=${id} target= rank= ${rank}\$"; then
                EV_OBSERVED="open overlay=${id} rank=${rank}"
                # An open followed by its own peer close before the frame is a
                # panel that was not on screen when it was photographed.
                if printf '%s\n' "$slice" | awk -v id="$id" '
                        /^CLASSIC_OVERLAY_EVENT/ {
                            if ($2 == "open" && $3 == "overlay=" id) seen = 1
                            else if (seen && $2 == "close" && $3 == "overlay=" id && $4 == "target=peer") { bad = 1; exit }
                        }
                        END { exit bad ? 0 : 1 }'; then
                    EV_STATUS=FAIL
                    EV_REASON=peer_closed_before_capture
                    return
                fi
                EV_STATUS=PASS
                EV_REASON=""
                return
            fi
            EV_STATUS=FAIL
            EV_REASON=event_absent
            ;;
        frame_only)
            EV_OBSERVED=frame_only
            EV_STATUS=UNPROVEN
            EV_REASON=no_event_declared
            ;;
        geometry)
            EV_OBSERVED=verified_geometry
            EV_STATUS=PASS
            EV_REASON=""
            ;;
        drain)
            before=$STEP_DRAIN_BEFORE
            after=$(open_overlay_count)
            EV_OBSERVED="open_after=${after} open_before=${before}"
            if [ "$before" -eq 0 ]; then
                EV_STATUS=UNPROVEN
                EV_REASON=nothing_open_to_drain
            elif [ "$after" -ne 0 ]; then
                EV_STATUS=FAIL
                EV_REASON="overlay_still_open:$(open_overlay_names)"
            else
                EV_STATUS=PASS
                EV_REASON=""
            fi
            ;;
        *)
            EV_STATUS=FAIL
            EV_REASON="unknown_evidence_kind=$evidence"
            ;;
    esac
}

# ---------------------------------------------------------------------------
# One step: snapshot the log, photograph, trigger, photograph, classify.
# ---------------------------------------------------------------------------
run_step() { # name path evidence trigger
    local name=$1 path=$2 evidence=$3 trigger=$4
    local before="$OUT_DIR/$name-before.png" after="$OUT_DIR/$name-after.png"
    local sha_before sha_after visual

    say "STEP $name path=$path trigger=$trigger"
    CURRENT_STEP=$name
    STEP_SLICE=""
    LOG_CURSOR=$(guest log-size "$GUEST_LOG") || return 1
    if ! capture_png "$before"; then
        record_step "$name" FAIL capture_failed_before - - -
        return 1
    fi
    if ! require_geometry_unchanged "$name"; then
        record_step "$name" FAIL geometry_changed_at_click - - -
        return 1
    fi

    STEP_DRAIN_BEFORE=0
    [ "$evidence" = drain ] && STEP_DRAIN_BEFORE=$(open_overlay_count)

    if ! "setup_${name//-/_}"; then
        record_step "$name" FAIL trigger_failed - - -
        return 1
    fi
    sleep "$SETTLE"

    if ! consume_log; then
        record_step "$name" FAIL log_read_failed - - -
        return 1
    fi

    if ! capture_png "$after"; then
        record_step "$name" FAIL capture_failed_after "$evidence" - -
        return 1
    fi

    sha_before=$(sha256_file "$before") || sha_before=unreadable
    sha_after=$(sha256_file "$after") || sha_after=unreadable
    if [ "$sha_before" = "$sha_after" ]; then visual=identical; else visual=changed; fi

    classify_evidence "$evidence" "$STEP_SLICE"

    # A frame-only step whose frame did not move is a trigger that did
    # nothing, which is a failure, not an unproven step. A drain with nothing
    # open is allowed to look unchanged: it had nothing to do.
    if [ "$EV_STATUS" = UNPROVEN ] && [ "$evidence" = frame_only ] \
        && [ "$visual" = identical ]; then
        EV_STATUS=FAIL
        EV_REASON=no_visual_change
    fi

    record_step "$name" "$EV_STATUS" "$EV_REASON" "$evidence" "$visual" "$sha_after"
    [ "$EV_STATUS" = FAIL ] && return 1
    return 0
}

record_step() { # name status reason evidence visual sha
    STEP_LINES+=("$1|$2|${3:-none}|${4:--}|${5:--}|${6:--}")
    say "STEP $1 status=$2 reason=${3:-none} evidence=${4:--} visual=${5:--}"
    if [ "$2" = FAIL ]; then
        VERDICT_STATE=3
    elif [ "$2" = UNPROVEN ] && [ "$VERDICT_STATE" -eq 0 ]; then
        VERDICT_STATE=4
    fi
    return 0
}

# ---------------------------------------------------------------------------
# Verdict. PASS only when every step carried its own evidence.
# ---------------------------------------------------------------------------
write_verdict() {
    local line name status reason evidence visual sha pass=0 fail=0 unproven=0
    for line in "${STEP_LINES[@]}"; do
        IFS='|' read -r name status reason evidence visual sha <<<"$line"
        case "$status" in
            PASS) pass=$((pass + 1)) ;;
            FAIL) fail=$((fail + 1)) ;;
            *) unproven=$((unproven + 1)) ;;
        esac
    done
    local total=${#STEP_LINES[@]} verdict=PASS why=none
    if [ "$fail" -gt 0 ]; then
        verdict=FAIL; why=evidence_missing
    elif [ "$unproven" -gt 0 ]; then
        # Not a soft pass: a step whose evidence line cannot exist is not
        # evidence. Launcher and notification centre are in this set today.
        verdict=FAIL; why=unproven_steps
    fi
    {
        printf 'VERDICT: %s steps=%s pass=%s fail=%s unproven=%s reason=%s\n' \
            "$verdict" "$total" "$pass" "$fail" "$unproven" "$why"
        printf 'NO_EVENT_PANELS: %s\n' "$NO_EVENT_PANELS"
        for line in "${STEP_LINES[@]}"; do
            IFS='|' read -r name status reason evidence visual sha <<<"$line"
            printf '  %s status=%s evidence=%s reason=%s visual=%s frame_sha256=%s\n' \
                "$name" "$status" "$evidence" "${reason:-none}" "$visual" "$sha"
        done
    } >"$OUT_DIR/VERDICT"
    say "$(head -n 1 "$OUT_DIR/VERDICT")"
    [ "$verdict" = PASS ] && return 0
    return 1
}

write_steps_tsv() {
    {
        printf 'step\tstatus\treason\tevidence\tvisual\tframe_sha256\n'
        local line name status reason evidence visual sha
        for line in "${STEP_LINES[@]}"; do
            IFS='|' read -r name status reason evidence visual sha <<<"$line"
            printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$name" "$status" "$reason" "$evidence" "$visual" "$sha"
        done
    } >"$OUT_DIR/steps.tsv"
}

# ---------------------------------------------------------------------------
# Dry run: the whole plan, no guest, no SSH, no files.
# ---------------------------------------------------------------------------
print_plan() {
    say "PLAN: ${#STEPS[@]} steps"
    local row name path evidence trigger
    for row in "${STEPS[@]}"; do
        IFS='|' read -r name path evidence trigger <<<"$row"
        say "  $name path=$path evidence=$evidence trigger=$trigger"
        say "    frames: $name-before.png $name-after.png"
    done
    say "PLAN: display ${DISPLAY_WIDTH}x${DISPLAY_HEIGHT} window ${WINDOW_WIDTH}x${WINDOW_HEIGHT} settle=${SETTLE}s"
    say "PLAN: no event can exist for $NO_EVENT_PANELS"
    say "PLAN: those steps are UNPROVEN and the verdict is FAIL while they are"
    say "DRY-RUN: no SSH connection attempted"
}

# ---------------------------------------------------------------------------
# Main.
# ---------------------------------------------------------------------------
prepare_out_dir() {
    [ -n "$OUT_DIR" ] || die "missing --out-dir"
    [ ! -e "$OUT_DIR" ] || [ -d "$OUT_DIR" ] || die "output path is not a directory: $OUT_DIR"
    mkdir -p -- "$OUT_DIR" || die "cannot create output directory: $OUT_DIR"
    [ ! -e "$OUT_DIR/VERDICT" ] || die "output directory already holds a run (VERDICT): $OUT_DIR"
    RUN_LOG="$OUT_DIR/console.log"
    : >"$RUN_LOG"
}

cleanup() {
    local rc=$?
    if [ -n "$GUEST_HELPER" ] && [ -n "${SSH_HOST:-}" ]; then
        remote "rm -f -- '$GUEST_HELPER'" >/dev/null 2>&1 || true
        remote "rmdir -- '$GUEST_TMP' 2>/dev/null || true" >/dev/null 2>&1 || true
    fi
    if [ -n "$OUT_DIR" ] && [ -d "$OUT_DIR" ]; then
        rm -f -- "$OUT_DIR"/*.part "$OUT_DIR/.capture.err" "$OUT_DIR/.derive.err" \
            "$OUT_DIR/.replay.log" 2>/dev/null || true
    fi
    return "$rc"
}

main() {
    parse_args "$@"
    validate_settings
    if [ "$DRY_RUN" -eq 1 ]; then print_plan; exit 0; fi

    prepare_out_dir
    trap cleanup EXIT

    GUEST_TMP="$GUEST_HOME/.cache/canopy/click-sequence.$$"
    GUEST_HELPER="$GUEST_TMP/guest_click_sequence.sh"
    say "RUN out=$OUT_DIR display=$GUEST_DISPLAY guest_log=$GUEST_LOG"
    require_guest_reachable
    remote "mkdir -p -- '$GUEST_TMP' && chmod 700 '$GUEST_TMP'" \
        || die "cannot create the guest staging directory"
    write_guest_helper | remote "umask 077; cat > '$GUEST_HELPER'" \
        || die "cannot upload the guest helper"

    if ! set_and_verify_geometry; then
        record_step geometry FAIL geometry_not_established geometry - -
        write_steps_tsv
        write_verdict || true
        say "REFUSING: no click is made on an unverified geometry"
        exit 3
    fi

    guest windows >"$OUT_DIR/windows.txt" 2>/dev/null || true
    printf 'display=%s window=%s id=%s\n' "$GEOM_DISPLAY" "$GEOM_WINDOW" "$WINDOW_ID" >"$OUT_DIR/geometry.txt"
    say "WINDOWS_BEFORE $(head -n 3 "$OUT_DIR/windows.txt" | tr '\n' ' ')"

    # One read of the log gives both the replay state and the byte offset the
    # step slices start from, so a line can be neither counted twice nor lost
    # between two reads.
    local start_offset
    guest log-tail "$GUEST_LOG" 0 >"$OUT_DIR/.replay.log" \
        || die "cannot read the guest log: $GUEST_LOG"
    start_offset=$(wc -c <"$OUT_DIR/.replay.log" | tr -d '[:space:]')
    EVENTS_TEXT=$(tr -d '\r' <"$OUT_DIR/.replay.log" | grep '^CLASSIC_OVERLAY_EVENT' || true)
    rm -f "$OUT_DIR/.replay.log"
    if [ "$(open_overlay_count)" -ne 0 ]; then
        say "PREFLIGHT overlay_state=open_before_run panels=$(open_overlay_names)"
        record_step 00-preflight-overlay-state FAIL overlay_open_at_start - - -
        write_steps_tsv
        write_verdict || true
        say "REFUSING: the shell must start from the desktop, not from an open overlay"
        exit 3
    fi
    say "PREFLIGHT overlay_state=closed"

    local row name path evidence trigger

    for row in "${STEPS[@]}"; do
        IFS='|' read -r name path evidence trigger <<<"$row"
        run_step "$name" "$path" "$evidence" "$trigger" || true
    done

    # The guest log from the run start is copied down whole: the harness's
    # slices are extracts, and the raw file is what a reviewer reads.
    guest log-tail "$GUEST_LOG" "$start_offset" >"$OUT_DIR/guest.log" 2>/dev/null \
        || say "WARN guest_log_copy_failed"

    write_steps_tsv
    write_verdict || exit "$VERDICT_STATE"
    exit 0
}

# Sourced by tests/test_c100_guest_click_sequence.py to exercise the decision
# functions without a guest. Executed directly (the normal path), it runs.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
