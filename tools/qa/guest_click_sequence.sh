#!/usr/bin/env bash
# Click every Classic dock tile once, at the centre computed from Theme.qml,
# and require the guest log to answer for that tile within a bounded wait.
#
# The owner's rule is one sentence: you click an icon, it has to lead where it
# is supposed to. A tile that does nothing is a defect, and a harness that
# cannot tell "did nothing" from "passed" hides it. So this script has one
# failure mode it can never soften: SILENT. If a click produces no log line
# attributable to that tile, the run fails and names the tile. There is no
# unproven state and no visual guess.
#
# Geometry is derived, never guessed. Theme.qml gives dockSize 96,
# dockPadding 14 and dockSpacing 7; DockTile.qml gives a 58x70 tile; Main.qml
# gives bottomMargin 22 and the 32px window edge inset. The dock is centred in
# the window and the tile Row is centred in the dock, so:
#   row width      = n*58 + (n-1)*7
#   tile centre x  = (windowWidth - rowWidth)/2 + 58/2 + index*(58+7)
#   tile centre y  = windowHeight - 22 - 96/2
# The script prints every centre it computed. A wrong x is visible in the
# output before anything is clicked, and the guest helper refuses to click
# unless the pointer is over the app window at that pixel -- a guess that lands
# on the wallpaper is an error, not a silent no-op.
#
# Pass condition per tile: the dock's own activation line for the tile that
# was clicked --
#
#     CANOPY_DOCK_ACTIVATED "<tile>" <outcome> [<detail ...>]
#
# in the product's closed vocabulary:
#   launched         the tile started its application
#   focused          the tile raised a window that already existed
#   preview          the tile toggled its in-window surface
#   panel            the tile opened a panel/overlay
#   refused:<reason> the tile refused, with a stable reason token
# The optional detail suffix is evidence, not part of the outcome: since #1185
# a launch carries `launch_window=...` and a Files preview carries
# `opened`/`closed`. Only the outcome token is compared, and the whole line is
# kept verbatim in the table.
# A line naming another tile is MISATTRIBUTED (the click landed on a neighbour),
# a line outside the vocabulary or of the wrong outcome against today's truth is
# WRONG, and no activation line at all is SILENT. Every one of those fails.
#
# It never starts, stops or resets the VM, never builds, never installs, never
# resizes the guest display or window, and never kills a process. It refuses if
# the window it must click is missing or is not at the expected geometry.
#
# Required (flag or environment variable):
#   --ssh-host   CANOPY_SSH_HOST   guest address
#   --ssh-key    CANOPY_SSH_KEY    private key path (never written anywhere)
#   --out-dir    CANOPY_OUT_DIR    new evidence directory
#
# Optional:
#   --ssh-port N            default 2223
#   --ssh-user NAME         default canopy
#   --guest-log PATH        default /home/canopy/canopy-launch.log
#   --guest-home PATH       default /home/canopy
#   --display :N            default :0
#   --process-name NAME     default canopy-classic- (the 15-character comm)
#   --display-width N       default 1920  (verified, never set)
#   --display-height N      default 1080  (verified, never set)
#   --window-width N        default 1200  (verified, never set)
#   --window-height N       default 750   (verified, never set)
#   --wait-polls N          default 30    polls per tile for its line
#   --poll-sleep SECONDS    default 0.1   sleep between polls
#   --dry-run               print the computed centres and exit 0, no SSH
#   --help                  print this header and exit 0
#
# Exit codes:
#   0  every tile produced its expected line
#   1  at least one tile was SILENT, MISATTRIBUTED or WRONG
#   2  refusal before any click: unreachable guest, no window, wrong geometry,
#      unusable dock geometry, unwritable evidence directory
#   3  the guest stopped answering mid-run; the table so far is in VERDICT
#
# The SSH host, port and key are used in this process only. They are never
# echoed, logged, written to the evidence directory or stored anywhere else.

set -euo pipefail

PROG=dock-clicks
OUT_DIR=""
RUN_LOG=""
GUEST_TMP=""
GUEST_HELPER=""
GEOM_DISPLAY=""
WINDOW_ID=""
WIN_X=""
WIN_Y=""
WINDOW_WIDTH=""
WINDOW_HEIGHT=""
GEOM_WIDTH=""
GEOM_HEIGHT=""
GEOM_WINDOW=""
CURSOR=0
START_OFFSET=0
ROWS=()
TILE_STATUS=""
TILE_ACTUAL=""
TILE_LINE=""
TILE_REASON=""

# Derived from prototype/classic/Theme.qml, DockTile.qml and Main.qml. The
# tests re-read those files and fail if these drift; do not edit one without
# the other.
DOCK_SIZE=96
DOCK_PADDING=14
DOCK_SPACING=7
DOCK_TILE_WIDTH=58
DOCK_TILE_HEIGHT=70
DOCK_BOTTOM_MARGIN=22
DOCK_EDGE_INSET=32

# name|expected category. The order here is the on-screen order at this trunk
# (Main.qml, canopyApprovedMode false) and is the order the script clicks.
TILES=(
    "Files|preview"
    "Browser|refused:unavailable"
    "Settings|panel"
    "Photos|refused:unavailable"
    "Terminal|launched"
    "Trash|refused:no_trash_location"
)

die() { printf '%s: error: %s\n' "$PROG" "$*" >&2; exit 2; }
warn() { printf '%s: warning: %s\n' "$PROG" "$*" >&2; }
usage() { sed -n '2,/^set -euo pipefail$/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; }

# ---------------------------------------------------------------------------
# Settings.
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
# match this script's own ssh command line, which carries the binary name, so
# -f is never used here.
PROCESS_NAME="${CANOPY_PROCESS_NAME:-canopy-classic-}"
DISPLAY_WIDTH="${CANOPY_DISPLAY_WIDTH:-1920}"
DISPLAY_HEIGHT="${CANOPY_DISPLAY_HEIGHT:-1080}"
WINDOW_WIDTH="${CANOPY_WINDOW_WIDTH:-1200}"
WINDOW_HEIGHT="${CANOPY_WINDOW_HEIGHT:-750}"
WAIT_POLLS="${CANOPY_WAIT_POLLS:-30}"
POLL_SLEEP="${CANOPY_POLL_SLEEP:-0.1}"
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
            --display-width)  DISPLAY_WIDTH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --display-height) DISPLAY_HEIGHT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --window-width)   WINDOW_WIDTH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --window-height)  WINDOW_HEIGHT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --wait-polls)     WAIT_POLLS=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --poll-sleep)     POLL_SLEEP=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --dry-run)        DRY_RUN=1; shift ;;
            --help|-h)        usage; exit 0 ;;
            *) die "unknown argument: $1 (see --help)" ;;
        esac
    done
}

is_uint() { case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac; }
is_decimal() { case "$1" in ''|*[!0-9.]*|*.*.*|.*|*.) return 1 ;; *) return 0 ;; esac; }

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
    is_uint "$WAIT_POLLS" || die "wait polls is not a number: $WAIT_POLLS"
    [ "$WAIT_POLLS" -ge 1 ] || die "wait polls must be at least 1"
    is_decimal "$POLL_SLEEP" || die "poll sleep is not a number: $POLL_SLEEP"
    [ "$WINDOW_WIDTH" -le "$DISPLAY_WIDTH" ] || die "window is wider than the display"
    [ "$WINDOW_HEIGHT" -le "$DISPLAY_HEIGHT" ] || die "window is taller than the display"
    case "$GUEST_DISPLAY" in :*) ;; *) die "display must look like :0, got $GUEST_DISPLAY" ;; esac
    GUEST_HOME=${GUEST_HOME%/}
    case "$GUEST_LOG" in "$GUEST_HOME"/*) ;; *) die "guest log must be under $GUEST_HOME: $GUEST_LOG" ;; esac
}

# ---------------------------------------------------------------------------
# Geometry. Pure arithmetic on the constants above; every value is printed so
# a wrong pixel is a number in the transcript, not a mystery screenshot.
# ---------------------------------------------------------------------------
tile_count() { printf '%d' "${#TILES[@]}"; }

row_width_px() {
    local n
    n=$(tile_count)
    printf '%d' $(( n * DOCK_TILE_WIDTH + (n - 1) * DOCK_SPACING ))
}

dock_width_px() { # window-width
    local row max
    row=$(row_width_px)
    max=$(( $1 - DOCK_EDGE_INSET ))
    if [ $(( row + 2 * DOCK_PADDING )) -le "$max" ]; then
        printf '%d' $(( row + 2 * DOCK_PADDING ))
    else
        printf '%d' "$max"
    fi
}

dock_x_px() { printf '%d' $(( ($1 - $(dock_width_px "$1")) / 2 )); }
dock_y_px() { printf '%d' $(( $1 - DOCK_BOTTOM_MARGIN - DOCK_SIZE )); }

tile_centre_x() { # window-width tile-index
    local row centre2
    row=$(row_width_px)
    centre2=$(( ($1 - row) + DOCK_TILE_WIDTH + 2 * $2 * (DOCK_TILE_WIDTH + DOCK_SPACING) ))
    printf '%d' $(( (centre2 + 1) / 2 ))
}

tile_centre_y() { # window-height
    printf '%d' $(( $1 - DOCK_BOTTOM_MARGIN - DOCK_SIZE / 2 ))
}

# Refuse a window the dock cannot actually be clicked in. A clipped edge tile
# is not clickable at its true centre, so the run stops instead of pressing a
# part of the tile that is hidden under the dock clip.
geometry_fits() { # window-width window-height
    local row dock
    row=$(row_width_px)
    dock=$(dock_width_px "$1")
    if [ "$dock" -lt "$row" ]; then
        printf 'dock_tiles_clipped row=%s dock=%s\n' "$row" "$dock"
        return 1
    fi
    if [ "$DOCK_TILE_HEIGHT" -gt "$DOCK_SIZE" ]; then
        printf 'tile_taller_than_dock tile=%s dock=%s\n' "$DOCK_TILE_HEIGHT" "$DOCK_SIZE"
        return 1
    fi
    if [ $(( DOCK_BOTTOM_MARGIN + DOCK_SIZE )) -gt "$2" ]; then
        printf 'dock_below_window margin=%s dock=%s height=%s\n' \
            "$DOCK_BOTTOM_MARGIN" "$DOCK_SIZE" "$2"
        return 1
    fi
    return 0
}

# ---------------------------------------------------------------------------
# Tile table and the closed vocabulary.
#
# The dock writes exactly one line per click (prototype/classic/main.cpp,
# logDockActivated) and that line names the tile it belongs to:
#
#     CANOPY_DOCK_ACTIVATED "<tile>" <outcome> [<detail ...>]
#
# so attribution is not guessed from which bridge happened to answer: the
# product states it. The vocabulary is closed and is the product's own:
#
#     launched  the tile started its application
#     focused   the tile raised a window that already existed
#     preview   the tile toggled its in-window surface
#     panel     the tile opened a panel/overlay
#     refused:<reason>  the tile refused, with a stable reason token
#
# Anything else is not evidence of activation and can never be a pass.
# ---------------------------------------------------------------------------
# The dock's own tile list, read from Main.qml: `previewDockCandidates` is the
# declared six-tile (non-approved) composition this harness clicks, and the
# dock draws it through `root.previewDockTiles`. A table that disagrees with
# the rendered dock would click the wrong pixels and then blame the product, so
# it is refused.
SELF=${BASH_SOURCE[0]}
MAIN_QML=${CANOPY_MAIN_QML:-"$(cd -- "$(dirname -- "$SELF")/../.." >/dev/null 2>&1 && pwd)/prototype/classic/Main.qml"}

dock_tiles_from_main() { # main.qml -> one tile name per line, in row order
    local qml=$1
    [ -r "$qml" ] || return 1
    awk '
        /readonly property var previewDockCandidates: *\[/ { inblock = 1; next }
        !inblock { next }
        /^[ \t]*\]/ { exit }
        {
            if (match($0, /title: *"[A-Za-z]+"/)) {
                name = substr($0, RSTART, RLENGTH)
                sub(/^title: *"/, "", name)
                sub(/"$/, "", name)
                printf "%s\n", name
            }
        }
    ' "$qml"
}

check_tile_table_against_main() {
    local derived script_order
    derived=$(dock_tiles_from_main "$MAIN_QML") \
        || die "tile_list_unreadable main=$MAIN_QML"
    [ -n "$derived" ] || die "tile_list_empty main=$MAIN_QML"
    script_order=$(printf '%s\n' "${TILES[@]}" | sed 's/|.*//')
    if [ "$derived" != "$script_order" ]; then
        die "tile_table_mismatch main=$MAIN_QML derived=$(printf '%s' "$derived" | tr '\n' ',') script=$(printf '%s' "$script_order" | tr '\n' ',')"
    fi
}

expected_for() { # tile-name
    local row
    for row in "${TILES[@]}"; do
        if [ "${row%%|*}" = "$1" ]; then
            printf '%s' "${row#*|}"
            return 0
        fi
    done
    return 1
}

# The one line format. One place turns a log line into an outcome. The detail
# suffix is optional and ignored for classification: the outcome is the token
# immediately after the quoted tile, never the last token on the line.
ACTIVATION_RE='^CANOPY_DOCK_ACTIVATED "([^"]+)" ([^[:space:]]+)( .*)?$'

is_outcome() { # outcome-token
    case "$1" in
        launched|focused|preview|panel) return 0 ;;
        refused:*) case "${1#refused:}" in
                       ''|*[!a-z0-9_]*) return 1 ;;
                       *) return 0 ;;
                   esac ;;
        *) return 1 ;;
    esac
}

activation_for() { # tile slice -> the activation line naming that tile
    local tile=$1 slice=$2 line
    while IFS= read -r line; do
        [[ $line =~ $ACTIVATION_RE ]] || continue
        [ "${BASH_REMATCH[1]}" = "$tile" ] || continue
        printf '%s' "$line"
        return 0
    done <<<"$slice"
    return 1
}

other_activation() { # tile slice -> "tile|line" for a line naming another tile
    local tile=$1 slice=$2 line
    while IFS= read -r line; do
        [[ $line =~ $ACTIVATION_RE ]] || continue
        [ "${BASH_REMATCH[1]}" = "$tile" ] && continue
        printf '%s|%s' "${BASH_REMATCH[1]}" "$line"
        return 0
    done <<<"$slice"
    return 1
}

# classify_tile sets TILE_STATUS (PASS|SILENT|MISATTRIBUTED|WRONG),
# TILE_ACTUAL (the outcome the product logged, or the other tile's name),
# TILE_LINE (raw evidence line) and TILE_REASON. It never invents an outcome:
# a click with no activation line leaves the tile SILENT, which is the failure
# this script exists to expose.
classify_tile() { # tile slice
    local tile=$1 slice=$2 line other outcome
    TILE_STATUS=""; TILE_ACTUAL=""; TILE_LINE=""; TILE_REASON="none"
    if line=$(activation_for "$tile" "$slice"); then
        [[ $line =~ $ACTIVATION_RE ]]
        outcome=${BASH_REMATCH[2]}
        TILE_LINE=$line
        TILE_ACTUAL=$outcome
        is_outcome "$outcome" || {
            TILE_STATUS=WRONG
            TILE_REASON=outcome_not_in_vocabulary
            return 0
        }
        if [ "$outcome" = "$(expected_for "$tile")" ]; then
            TILE_STATUS=PASS
        else
            TILE_STATUS=WRONG
            TILE_REASON=category_mismatch
        fi
        return 0
    fi
    if other=$(other_activation "$tile" "$slice"); then
        TILE_STATUS=MISATTRIBUTED
        TILE_ACTUAL=${other%%|*}
        TILE_LINE=${other#*|}
        TILE_REASON=line_belongs_to_${TILE_ACTUAL}
        return 0
    fi
    TILE_STATUS=SILENT
    TILE_ACTUAL="-"
    TILE_LINE="-"
    TILE_REASON=no_line_for_tile
    return 0
}

# ---------------------------------------------------------------------------
# SSH plumbing. One shape, one place: every guest action goes through remote().
# BatchMode=yes keeps a missing key a failure instead of a prompt, and
# accept-new pins a first-seen host key without ever disabling verification.
# ---------------------------------------------------------------------------
# Deterministic SSH injection. A PATH-prepended extensionless `ssh` shim is
# reordered after /usr/bin by Git-for-Windows, so the real client is reached
# and every run refuses guest_unreachable before any click. CANOPY_SSH_BIN
# names the binary outright; BatchMode and StrictHostKeyChecking=accept-new
# are untouched, and every refusal still goes through remote().
SSH_BIN="${CANOPY_SSH_BIN:-ssh}"
remote() {
    "$SSH_BIN" -i "$SSH_KEY" -p "$SSH_PORT" \
        -o BatchMode=yes -o StrictHostKeyChecking=accept-new \
        -o ConnectTimeout=10 -o LogLevel=ERROR \
        "$SSH_USER@$SSH_HOST" "$@"
}

guest() { remote "DISPLAY='$GUEST_DISPLAY' bash '$GUEST_HELPER' $*"; }

# ---------------------------------------------------------------------------
# Guest helper. Uploaded once into the guest cache and removed by the EXIT
# trap. Every X action lives here so the host stays a driver and no step can
# smuggle in a coordinate the host did not compute.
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

# One instance, by exact comm, never by command line.
instance_list() { pgrep -x -- "$1" 2>/dev/null || true; }

window_for() { # process-name
    local id pid found="" pids
    pids=" $(instance_list "$1" | tr '\n' ' ') "
    [ "$pids" != "  " ] || fail "no_process_named=$1"
    for id in $(xdotool search --onlyvisible --name "Canopy Classic" 2>/dev/null || true); do
        pid=$(xdotool getwindowpid "$id" 2>/dev/null || echo 0)
        case "$pids" in *" $pid "*) found=$id; break ;; esac
    done
    [ -n "$found" ] || fail "no_window_owned_by=$1"
    printf '%s' "$found"
}

cmd_preflight() { # process-name log
    local pids
    need xdotool
    need pgrep
    xdotool getdisplaygeometry >/dev/null 2>&1 || fail "display_unusable=$DISPLAY"
    pids=$(instance_list "$1")
    [ -r "$2" ] || fail "log_unreadable=$2"
    say "INSTANCE=$(printf '%s' "$pids" | grep -c . || true)"
    say "INSTANCE_PID=$(printf '%s\n' "$pids" | head -1)"
    say "WINDOW_ID=$(window_for "$1")"
    say "LOG_SIZE=$(wc -c <"$2" | tr -d '[:space:]')"
}

cmd_geometry() { # process-name
    local out win
    need xdotool
    out=$(xdotool getdisplaygeometry) || fail "display_unreadable"
    say "DISPLAY=${out// /x}"
    win=$(window_for "$1") || fail "window_not_found=$1"
    say "WINDOW_ID=$win"
    xdotool getwindowgeometry --shell "$win" 2>/dev/null \
        | grep -E '^(WINDOW|X|Y|WIDTH|HEIGHT)=' || fail "window_geometry_unreadable=$win"
}

# One round trip per tile. The helper dismisses any overlay, re-verifies the
# display and the window at the expected geometry, proves the pointer is over
# the app window at the pixel, clicks once, waits for the log to answer, and
# returns LOG_OFFSET plus the bytes written since immediately before the click.
# Every guard runs before the click, so a non-zero exit without a CLICKED line
# means nothing was pressed.
cmd_tap() { # key=value ...
    local window="" display="" size="" x="" y="" log="" offset=0 polls=30 pause=0.1
    local field key value current got_w got_h last under grew=0 quiet=0
    for field in "$@"; do
        key=${field%%=*}
        value=${field#*=}
        case "$key" in
            window) window=$value ;;
            display) display=$value ;;
            size) size=$value ;;
            x) x=$value ;;
            y) y=$value ;;
            log) log=$value ;;
            offset) offset=$value ;;
            polls) polls=$value ;;
            pause) pause=$value ;;
            *) fail "unknown_tap_argument=$key" ;;
        esac
    done
    [ -n "$window" ] && [ -n "$display" ] && [ -n "$size" ] && [ -n "$log" ] \
        || fail "missing_tap_argument"
    case "$x" in ''|*[!0-9]*) fail "invalid_click_x=$x" ;; esac
    case "$y" in ''|*[!0-9]*) fail "invalid_click_y=$y" ;; esac
    [ -r "$log" ] || fail "log_unreadable=$log"

    # Geometry first: a window that moved or resized is refused, never clicked.
    current=$(xdotool getdisplaygeometry) || fail "display_unreadable"
    [ "${current// /x}" = "$display" ] \
        || fail "display_changed got=${current// /x} want=$display"
    got_w=$(xdotool getwindowgeometry --shell "$window" 2>/dev/null | sed -n 's/^WIDTH=//p')
    got_h=$(xdotool getwindowgeometry --shell "$window" 2>/dev/null | sed -n 's/^HEIGHT=//p')
    [ "${got_w}x${got_h}" = "$size" ] \
        || fail "window_changed got=${got_w}x${got_h} want=$size"

    # The centres are computed in window coordinates; the pointer lives in
    # screen coordinates. Adding the origin is the whole difference between
    # clicking a tile and clicking whatever happens to be 360px up and to the
    # left of it inside the same window - the window-under-pointer check below
    # cannot tell those apart, because both are over the app.
    got_x=$(xdotool getwindowgeometry --shell "$window" 2>/dev/null | sed -n 's/^X=//p')
    got_y=$(xdotool getwindowgeometry --shell "$window" 2>/dev/null | sed -n 's/^Y=//p')
    case "$got_x" in ''|*[!0-9-]*) fail "window_origin_unreadable x=$got_x" ;; esac
    case "$got_y" in ''|*[!0-9-]*) fail "window_origin_unreadable y=$got_y" ;; esac
    screen_x=$((got_x + x))
    screen_y=$((got_y + y))

    # Put the shell back on the desktop, then take the byte offset. A dismissal
    # written here can never be read as the next tile's answer.
    xdotool windowactivate --sync "$window" >/dev/null 2>&1 || fail "window_activate_failed=$window"
    xdotool windowraise "$window" 2>/dev/null || true
    xdotool key --clearmodifiers Escape >/dev/null 2>&1 || true
    sleep 0.2

    xdotool mousemove --sync "$screen_x" "$screen_y" || fail "pointer_move_failed=$screen_x,$screen_y"
    sleep 0.15
    # Both halves of the landing check: the pointer must be over this window,
    # and at the pixel we asked for. Only the second half proves the tile was
    # aimed at; a pointer that is merely somewhere over the app looks identical
    # in the log and clicks nothing.
    under=$(xdotool getmouselocation --shell 2>/dev/null | sed -n 's/^WINDOW=//p')
    [ "$under" = "$window" ] || fail "pointer_over_other_window want=$window got=${under:-none} at=$screen_x,$screen_y"
    pointer_x=$(xdotool getmouselocation --shell 2>/dev/null | sed -n 's/^X=//p')
    pointer_y=$(xdotool getmouselocation --shell 2>/dev/null | sed -n 's/^Y=//p')
    [ "$pointer_x" = "$screen_x" ] && [ "$pointer_y" = "$screen_y" ] \
        || fail "pointer_did_not_land want=$screen_x,$screen_y got=${pointer_x:-?},${pointer_y:-?}"

    last=$(wc -c <"$log" | tr -d '[:space:]')
    [ "$last" -ge "$offset" ] || fail "log_rotated size=$last offset=$offset"
    offset=$last

    xdotool click 1 || fail "click_failed=$screen_x,$screen_y"
    say "CLICKED=$screen_x,$screen_y window_relative=$x,$y window=$window"

    # Wait for the answer: the log grew and then went quiet for two polls, or
    # the deadline expired. Silence is measured, not assumed.
    last=$(wc -c <"$log" | tr -d '[:space:]')
    while [ "$polls" -gt 0 ]; do
        sleep "$pause"
        polls=$((polls - 1))
        current=$(wc -c <"$log" | tr -d '[:space:]')
        if [ "$current" -gt "$last" ]; then
            last=$current
            grew=1
            quiet=0
        elif [ "$grew" -eq 1 ]; then
            quiet=$((quiet + 1))
            [ "$quiet" -ge 2 ] && break
        fi
    done
    printf 'LOG_OFFSET=%s\n' "$last"
    tail -c +"$((offset + 1))" -- "$log"
}

cmd_log_tail() { # log offset
    local log=$1 off=$2 size
    [ -r "$log" ] || fail "log_unreadable=$log"
    size=$(wc -c <"$log" | tr -d '[:space:]')
    [ "$size" -ge "$off" ] || fail "log_rotated size=$size offset=$off"
    tail -c +"$((off + 1))" -- "$log"
}

case "${1:-}" in
    ''|-h|--help) printf 'usage: %s <verb> [args...]\n' "$(basename "$0")" >&2; exit 2 ;;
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

refuse() { # reason
    say "REFUSED: $1; no click was made"
    if [ -n "$OUT_DIR" ] && [ -d "$OUT_DIR" ]; then
        printf '%s\n' "$1" >"$OUT_DIR/REFUSAL"
    fi
    exit 2
}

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
        remote "rm -f -- '$GUEST_HELPER'; rmdir -- '$GUEST_TMP' 2>/dev/null || true" \
            >/dev/null 2>&1 || true
    fi
    return "$rc"
}

# ---------------------------------------------------------------------------
# Preflight: exactly one instance, the expected display, a window that belongs
# to that instance and sits at the exact size the centres were computed for.
# ---------------------------------------------------------------------------
read_geometry() {
    local out
    out=$(guest geometry "$PROCESS_NAME") || return 1
    GEOM_DISPLAY=$(printf '%s\n' "$out" | sed -n 's/^DISPLAY=//p' | head -1)
    WINDOW_ID=$(printf '%s\n' "$out" | sed -n 's/^WINDOW_ID=//p' | head -1)
    WIN_X=$(printf '%s\n' "$out" | sed -n 's/^X=//p' | head -1)
    WIN_Y=$(printf '%s\n' "$out" | sed -n 's/^Y=//p' | head -1)
    GEOM_WIDTH=$(printf '%s\n' "$out" | sed -n 's/^WIDTH=//p' | head -1)
    GEOM_HEIGHT=$(printf '%s\n' "$out" | sed -n 's/^HEIGHT=//p' | head -1)
    GEOM_WINDOW="${GEOM_WIDTH}x${GEOM_HEIGHT}"
    [ -n "$GEOM_DISPLAY" ] && [ -n "$WINDOW_ID" ] || return 1
    case "$WINDOW_ID" in ''|*[!0-9]*) return 1 ;; esac
    case "$WIN_X" in ''|*[!0-9-]*) return 1 ;; esac
    case "$WIN_Y" in ''|*[!0-9-]*) return 1 ;; esac
    is_uint "$GEOM_WIDTH" && is_uint "$GEOM_HEIGHT" || return 1
    return 0
}

# verify_window is also the per-click guard: it runs before every click so a
# window that moved or resized mid-run stops the run instead of receiving a
# stale coordinate.
verify_window() {
    local fits
    read_geometry || { say "GEOMETRY unreadable=no_window_or_process"; return 1; }
    [ "$GEOM_DISPLAY" = "${DISPLAY_WIDTH}x${DISPLAY_HEIGHT}" ] \
        || { say "GEOMETRY display=FAIL got=$GEOM_DISPLAY want=${DISPLAY_WIDTH}x${DISPLAY_HEIGHT}"; return 1; }
    [ "$GEOM_WINDOW" = "${WINDOW_WIDTH}x${WINDOW_HEIGHT}" ] \
        || { say "GEOMETRY window=FAIL got=$GEOM_WINDOW want=${WINDOW_WIDTH}x${WINDOW_HEIGHT}"; return 1; }
    if ! fits=$(geometry_fits "$WINDOW_WIDTH" "$WINDOW_HEIGHT"); then
        say "GEOMETRY dock=FAIL $fits"
        return 1
    fi
    return 0
}

preflight() {
    local out count pid fits
    out=$(guest preflight "$PROCESS_NAME" "$GUEST_LOG") || refuse "preflight_failed"
    count=$(printf '%s\n' "$out" | sed -n 's/^INSTANCE=//p' | head -1)
    pid=$(printf '%s\n' "$out" | sed -n 's/^INSTANCE_PID=//p' | head -1)
    START_OFFSET=$(printf '%s\n' "$out" | sed -n 's/^LOG_SIZE=//p' | head -1)
    is_uint "$START_OFFSET" || refuse "guest_log_unreadable"
    [ "${count:-0}" = "1" ] || refuse "instance_count=${count:-unknown} want=1 (exactly one $PROCESS_NAME)"
    say "PREFLIGHT instance=1 pid=${pid:-unknown} log_offset=$START_OFFSET"

    verify_window || refuse "window_geometry_not_expected"
    fits=$(geometry_fits "$WINDOW_WIDTH" "$WINDOW_HEIGHT") || refuse "dock_geometry=$fits"
    [ "$WIN_X" -ge 0 ] && [ "$WIN_Y" -ge 0 ] \
        || refuse "window_offscreen x=$WIN_X y=$WIN_Y"
    [ $((WIN_X + WINDOW_WIDTH)) -le "$DISPLAY_WIDTH" ] \
        || refuse "window_offscreen right=$((WIN_X + WINDOW_WIDTH)) display=$DISPLAY_WIDTH"
    [ $((WIN_Y + WINDOW_HEIGHT)) -le "$DISPLAY_HEIGHT" ] \
        || refuse "window_offscreen bottom=$((WIN_Y + WINDOW_HEIGHT)) display=$DISPLAY_HEIGHT"

    say "PREFLIGHT display=$GEOM_DISPLAY window=$GEOM_WINDOW id=$WINDOW_ID at=${WIN_X},${WIN_Y}"
    say "DOCK x=$(dock_x_px "$WINDOW_WIDTH") y=$(dock_y_px "$WINDOW_HEIGHT") w=$(dock_width_px "$WINDOW_WIDTH") h=$DOCK_SIZE row=$(row_width_px)"
}

# ---------------------------------------------------------------------------
# One tile: compute the centre, hand it to the guest helper, classify the bytes
# the guest returned for that click. The host never sees a line that arrived
# before the click it is judging.
# ---------------------------------------------------------------------------
record_tile() { # index name centre expected
    local idx=$1 name=$2 centre=$3 expected=$4
    ROWS+=("$idx|$name|$centre|$expected|$TILE_ACTUAL|$TILE_REASON|$TILE_STATUS|$TILE_LINE")
    say "TILE $name index=$idx centre=$centre expected=$expected actual=$TILE_ACTUAL status=$TILE_STATUS reason=$TILE_REASON evidence=$TILE_LINE"
    if [ -n "$TILE_LINE" ] && [ "$TILE_LINE" != "-" ]; then
        printf '%s\n' "$TILE_LINE" >"$OUT_DIR/$idx-$name.events.txt"
    fi
    return 0
}

run_tile() { # index name expected
    local idx=$1 name=$2 expected=$3 x y out slice rc=0
    x=$(tile_centre_x "$WINDOW_WIDTH" "$idx")
    y=$(tile_centre_y "$WINDOW_HEIGHT")
    say "CLICKTARGET $name index=$idx centre=$x,$y expected=$expected"

    out=$(guest tap "window=$WINDOW_ID" "display=${DISPLAY_WIDTH}x${DISPLAY_HEIGHT}" \
        "size=${WINDOW_WIDTH}x${WINDOW_HEIGHT}" "x=$x" "y=$y" \
        "log=$GUEST_LOG" "offset=$CURSOR" \
        "polls=$WAIT_POLLS" "pause=$POLL_SLEEP") || rc=$?
    if [ "$rc" -ne 0 ]; then
        if printf '%s\n' "$out" | grep -q '^CLICKED='; then
            say "ABORT: the click was made but the guest log could not be read after $name"
            TILE_STATUS=FAIL; TILE_ACTUAL="-"; TILE_LINE="-"; TILE_REASON=log_read_failed
            record_tile "$idx" "$name" "$x,$y" "$expected"
            write_table
            write_verdict >/dev/null 2>&1 || true
            exit 3
        fi
        TILE_STATUS=FAIL; TILE_ACTUAL="-"; TILE_LINE="-"; TILE_REASON=click_refused
        say "GUEST $name refused the click: $(printf '%s' "$out" | tr '\n' ' ')"
        record_tile "$idx" "$name" "$x,$y" "$expected"
        return 0
    fi

    CURSOR=$(printf '%s\n' "$out" | sed -n '2s/^LOG_OFFSET=//p')
    is_uint "$CURSOR" || { say "ABORT: the guest returned no log offset after $name"; exit 3; }
    slice=$(printf '%s\n' "$out" | tail -n +3)
    classify_tile "$name" "$slice"
    record_tile "$idx" "$name" "$x,$y" "$expected"
    return 0
}

# ---------------------------------------------------------------------------
# Verdict.
# ---------------------------------------------------------------------------
write_table() {
    local row
    {
        printf 'tile\tcentre\texpected\tactual\treason\tstatus\tevidence\n'
        for row in "${ROWS[@]}"; do
            IFS='|' read -r _ name centre expected actual reason status line <<<"$row"
            printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
                "$name" "$centre" "$expected" "$actual" "$reason" "$status" "$line"
        done
    } >"$OUT_DIR/table.tsv"
}

write_verdict() {
    local row name centre expected actual reason status line
    local pass=0 silent=0 misattributed=0 wrong=0 other=0 total=${#ROWS[@]}
    for row in "${ROWS[@]}"; do
        IFS='|' read -r _ name centre expected actual reason status line <<<"$row"
        case "$status" in
            PASS) pass=$((pass + 1)) ;;
            SILENT) silent=$((silent + 1)) ;;
            MISATTRIBUTED) misattributed=$((misattributed + 1)) ;;
            WRONG) wrong=$((wrong + 1)) ;;
            *) other=$((other + 1)) ;;
        esac
    done
    local verdict=PASS why=none
    if [ "$total" -ne "$(tile_count)" ]; then
        verdict=FAIL; why=incomplete_run
    elif [ "$pass" -ne "$total" ]; then
        verdict=FAIL; why=not_every_tile_answered
    fi
    {
        printf 'VERDICT: %s tiles=%s pass=%s silent=%s misattributed=%s wrong=%s other=%s reason=%s\n' \
            "$verdict" "$total" "$pass" "$silent" "$misattributed" "$wrong" "$other" "$why"
        printf 'TABLE tile | centre | expected | actual | evidence | status\n'
        for row in "${ROWS[@]}"; do
            IFS='|' read -r _ name centre expected actual reason status line <<<"$row"
            printf 'TABLE %s | %s | %s | %s | %s | %s\n' \
                "$name" "$centre" "$expected" "$actual" "${line:--}" "$status"
        done
    } >"$OUT_DIR/VERDICT"
    say "$(head -n 1 "$OUT_DIR/VERDICT")"
    printf 'TABLE tile | centre | expected | actual | evidence | status\n'
    for row in "${ROWS[@]}"; do
        IFS='|' read -r _ name centre expected actual reason status line <<<"$row"
        printf 'TABLE %s | %s | %s | %s | %s | %s\n' \
            "$name" "$centre" "$expected" "$actual" "${line:--}" "$status"
    done
    [ "$verdict" = PASS ] && return 0
    return 1
}

# ---------------------------------------------------------------------------
# Dry run: the computed table, no guest, no SSH, no files.
# ---------------------------------------------------------------------------
print_plan() {
    local idx name expected x y
    say "PLAN: $(tile_count) dock tiles, from Theme.qml dockSize=$DOCK_SIZE dockPadding=$DOCK_PADDING dockSpacing=$DOCK_SPACING"
    say "PLAN: DockTile.qml tile ${DOCK_TILE_WIDTH}x${DOCK_TILE_HEIGHT}, Main.qml bottomMargin=$DOCK_BOTTOM_MARGIN edgeInset=$DOCK_EDGE_INSET"
    say "PLAN: window ${WINDOW_WIDTH}x${WINDOW_HEIGHT} display ${DISPLAY_WIDTH}x${DISPLAY_HEIGHT} wait=${WAIT_POLLS}x${POLL_SLEEP}s"
    say "DOCK x=$(dock_x_px "$WINDOW_WIDTH") y=$(dock_y_px "$WINDOW_HEIGHT") w=$(dock_width_px "$WINDOW_WIDTH") h=$DOCK_SIZE row=$(row_width_px)"
    for idx in "${!TILES[@]}"; do
        name=${TILES[$idx]%%|*}
        expected=${TILES[$idx]#*|}
        x=$(tile_centre_x "$WINDOW_WIDTH" "$idx")
        y=$(tile_centre_y "$WINDOW_HEIGHT")
        say "CLICKTARGET $name index=$idx centre=$x,$y expected=$expected"
    done
    say "VOCABULARY launched focused preview panel refused:<reason>"
    say "SILENT fails the run: a tile with no attributable line is a defect, not an unproven step"
    say "DRY-RUN: no SSH connection attempted"
}

# ---------------------------------------------------------------------------
# Main.
# ---------------------------------------------------------------------------
main() {
    parse_args "$@"
    validate_settings
    check_tile_table_against_main
    if [ "$DRY_RUN" -eq 1 ]; then print_plan; exit 0; fi

    prepare_out_dir
    trap cleanup EXIT

    GUEST_TMP="$GUEST_HOME/.cache/canopy/dock-clicks.$$"
    GUEST_HELPER="$GUEST_TMP/guest_click_sequence.sh"
    say "RUN out=$OUT_DIR display=$GUEST_DISPLAY guest_log=$GUEST_LOG"
    remote true >/dev/null 2>&1 || refuse "guest_unreachable"
    write_guest_helper | remote "mkdir -p -- '$GUEST_TMP' && chmod 700 '$GUEST_TMP' && umask 077; cat > '$GUEST_HELPER'" \
        || refuse "guest_helper_upload_failed"

    preflight
    printf 'display=%s window=%s id=%s at=%s,%s\n' \
        "$GEOM_DISPLAY" "$GEOM_WINDOW" "$WINDOW_ID" "$WIN_X" "$WIN_Y" \
        >"$OUT_DIR/geometry.txt"

    local idx
    for idx in "${!TILES[@]}"; do
        run_tile "$idx" "${TILES[$idx]%%|*}" "${TILES[$idx]#*|}"
    done

    guest log-tail "$GUEST_LOG" "$START_OFFSET" >"$OUT_DIR/guest.log" 2>/dev/null \
        || warn "guest_log_copy_failed"

    write_table
    write_verdict && exit 0
    exit 1
}

# Sourced by tests/test_c100_guest_click_sequence.py to exercise the decision
# functions without a guest. Executed directly (the normal path), it runs.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
