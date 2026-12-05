#!/usr/bin/env bash
# One guest click round, run inside the guest session, that refuses to produce
# evidence from a shell the desktop never gave a browser to.
#
# Why this exists: twice in one shift an SSH shell had an empty XDG_DATA_DIRS,
# so `gio` could not resolve a default browser and a working Browser tile
# correctly answered `refused:unavailable`. The screenshot was then read as a
# product defect. The click round itself is sound; the *environment* was not a
# session environment. This script makes the session environment the default
# and makes a poisoned one a harness abort, never a product verdict.
#
# It is guest-side: copy it to the guest and run it from the SSH shell. It does
# not open an SSH connection itself. Use `--dry-run` on any host to prove the
# environment assertion and the click plan without X, xdotool or a screenshot.
#
# Session environment (exported unconditionally, overridable for a deliberate
# test only):
#   XDG_DATA_DIRS=/usr/share/plasma:/usr/local/share:/usr/share:/var/lib/snapd/desktop
#   DISPLAY=:0
#
# Before any click it asserts, and aborts with HARNESS_ENV_INVALID unless:
#   * every required XDG_DATA_DIRS entry is present;
#   * DISPLAY looks like a session display (:N);
#   * `xdg-settings get default-web-browser` names a .desktop handler;
#   * `gio mime x-scheme-handler/http` names a .desktop handler;
#   * each named handler resolves to applications/<id> under XDG_DATA_DIRS.
#
# Then, for each dock tile, in order, it moves the pointer to the measured
# dock geometry, clicks once with xdotool, captures exactly one screenshot of
# the root window, and requires exactly one
#
#     CANOPY_DOCK_ACTIVATED "<tile>" <outcome>
#
# line naming that tile in the bytes the log grew by since immediately before
# the click. A click that produced no line within the bounded wait is a
# HARNESS_TIMEOUT: the harness could not observe, so it does not call the
# product broken. A missing window is HARNESS_NO_WINDOW, and a log that never
# grew at all is HARNESS_EMPTY_LOG. Only a duplicate line or an outcome outside
# the product's closed vocabulary is a product failure.
#
# Cleanup kills the product by its exact 15-character comm with `pkill -x`.
# `pkill -f` is never used: this script runs under an SSH shell whose command
# line carries the binary name, so a `-f` match would kill its own session.
#
# Usage:
#   guest_click_round.sh --out-dir DIR [options]
#   guest_click_round.sh --dry-run [options]
#
# Options:
#   --out-dir DIR          new evidence directory (required unless --dry-run)
#   --guest-log PATH       product log (default /home/canopy/canopy-launch.log)
#   --process-name NAME    exact comm for cleanup (default canopy-classic-)
#   --wait-polls N         polls per tile for its activation line (default 30)
#   --poll-sleep SECONDS   sleep between polls (default 0.1)
#   --keep-running         do not kill the product on exit
#   --dry-run              assert the environment, print the plan, exit
#   --help                 print this help and exit
#
# Environment overrides (a deliberate test seam, not a tuning knob):
#   CANOPY_XDG_DATA_DIRS   replaces the session value verbatim, including an
#                          empty value, which HARNESS_ENV_INVALID rejects
#   CANOPY_DISPLAY         replaces :0
#   CANOPY_GUEST_LOG       same as --guest-log
#
# Exit codes:
#   0  every tile produced exactly one well-formed activation line
#   1  a product failure: duplicate activation line or invalid outcome token
#   2  usage/configuration error before any click
#   3  harness abort: HARNESS_ENV_INVALID, HARNESS_NO_WINDOW, HARNESS_TIMEOUT,
#      HARNESS_EMPTY_LOG, HARNESS_* tool/screenshot/window failure. No product
#      verdict is recorded.
#
# The round never builds, installs, restarts the session, resizes the display
# or window, and never starts or stops the VM.

set -euo pipefail

# Byte-oriented shell arithmetic and stable probe text. The product log is
# UTF-8, but ${#var} must count bytes for the log offsets to line up.
export LC_ALL=C

PROG=guest_click_round

# The session a desktop login would provide. The default is the point of the
# script; a test may replace it, but it may not silently become empty.
SESSION_XDG_DATA_DIRS="/usr/share/plasma:/usr/local/share:/usr/share:/var/lib/snapd/desktop"
SESSION_DISPLAY=":0"

if [ "${CANOPY_XDG_DATA_DIRS+x}" = "x" ]; then
    XDG_DATA_DIRS=$CANOPY_XDG_DATA_DIRS
else
    XDG_DATA_DIRS=$SESSION_XDG_DATA_DIRS
fi
if [ "${CANOPY_DISPLAY+x}" = "x" ]; then
    DISPLAY=$CANOPY_DISPLAY
else
    DISPLAY=$SESSION_DISPLAY
fi
export XDG_DATA_DIRS DISPLAY
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"

GUEST_LOG="${CANOPY_GUEST_LOG:-/home/canopy/canopy-launch.log}"
PROCESS_NAME="canopy-classic-"
OUT_DIR=""
WAIT_POLLS=30
POLL_SLEEP=0.1
DRY_RUN=0
KEEP_RUNNING=0

# Measured geometry of the 1200x750 window at 360,152 on the 1920x1080 guest.
# Dock tiles are addressed at their real screen pixels, not re-derived from a
# QML layout that may have moved since the measurement.
WINDOW_X=360
WINDOW_Y=152
WINDOW_WIDTH=1200
WINDOW_HEIGHT=750
DOCK_Y=817
DOCK_TILES=(
    "Files|787"
    "Browser|855"
    "Settings|923"
    "Photos|991"
    "Terminal|1059"
    "Trash|1127"
)

usage() {
    sed -n '2,/^set -euo pipefail$/p' "$0" | sed 's/^# \{0,1\}//' | sed '$d'
}

die() { printf '%s: error: %s\n' "$PROG" "$*" >&2; exit 2; }

# Every harness abort goes through here so a product reader can never mistake
# an unobserved click for a broken tile.
harness_fail() { # CODE detail...
    local code=$1
    shift
    printf 'HARNESS_%s: %s\n' "$code" "$*" >&2
    exit 3
}

env_invalid() { # detail...
    harness_fail ENV_INVALID "$*"
}

is_uint() { case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac; }

is_decimal() { case "$1" in ''|*[!0-9.]*|*.*.*|.*|*.) return 1 ;; *) return 0 ;; esac; }

is_desktop_id() {
    case "$1" in
        *.desktop) ;;
        *) return 1 ;;
    esac
    [ "$1" != ".desktop" ] || return 1
    case "$1" in
        *[!A-Za-z0-9._+-]*) return 1 ;;
    esac
    return 0
}

is_outcome() {
    case "$1" in
        launched|focused|preview|panel) return 0 ;;
        refused:*)
            case "${1#refused:}" in
                ''|*[!a-z0-9_]*) return 1 ;;
                *) return 0 ;;
            esac ;;
        *) return 1 ;;
    esac
}

arg_value() { [ "$#" -ge 2 ] && [ -n "${2:-}" ] || die "option $1 needs a value"; printf '%s' "$2"; }

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --out-dir)       OUT_DIR=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --guest-log)     GUEST_LOG=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --process-name)  PROCESS_NAME=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --wait-polls)    WAIT_POLLS=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --poll-sleep)    POLL_SLEEP=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --keep-running)  KEEP_RUNNING=1; shift ;;
            --dry-run)       DRY_RUN=1; shift ;;
            --help|-h)       usage; exit 0 ;;
            *) die "unknown argument: $1 (see --help)" ;;
        esac
    done
}

validate_settings() {
    if [ "$DRY_RUN" -eq 0 ]; then
        [ -n "$OUT_DIR" ] || die "missing --out-dir"
    fi
    is_uint "$WAIT_POLLS" || die "wait polls is not a number: $WAIT_POLLS"
    [ "$WAIT_POLLS" -ge 1 ] || die "wait polls must be at least 1"
    is_decimal "$POLL_SLEEP" || die "poll sleep is not a number: $POLL_SLEEP"
    [ -n "$PROCESS_NAME" ] || die "process name is empty"
    [ $((WINDOW_X + WINDOW_WIDTH)) -le 1920 ] || die "window exceeds the display width"
    [ $((WINDOW_Y + WINDOW_HEIGHT)) -le 1080 ] || die "window exceeds the display height"
    [ "$DOCK_Y" -gt "$WINDOW_Y" ] && [ "$DOCK_Y" -lt $((WINDOW_Y + WINDOW_HEIGHT)) ] \
        || die "dock y=$DOCK_Y is outside the window"
}

# ---------------------------------------------------------------------------
# Environment. The assertion is the deliverable: no handler, no evidence.
# ---------------------------------------------------------------------------
handler_resolves() { # desktop-id -> path
    local id=$1 dir data_home
    data_home=${XDG_DATA_HOME:-$HOME/.local/share}
    while IFS= read -r dir; do
        [ -n "$dir" ] || continue
        if [ -r "$dir/applications/$id" ]; then
            printf '%s' "$dir/applications/$id"
            return 0
        fi
    done <<<"$(printf '%s:%s' "$XDG_DATA_DIRS" "$data_home" | tr ':' '\n')"
    return 1
}

probe_default_browser() {
    command -v xdg-settings >/dev/null 2>&1 \
        || env_invalid "probe_missing=xdg-settings"
    local out
    out=$(LC_ALL=C xdg-settings get default-web-browser 2>/dev/null | head -1 | tr -d '\r' || true)
    out=${out#"${out%%[![:space:]]*}"}
    out=${out%"${out##*[![:space:]]}"}
    [ -n "$out" ] || env_invalid "no_default_web_browser"
    is_desktop_id "$out" || env_invalid "default_web_browser_not_a_handler=$out"
    printf '%s' "$out"
}

probe_http_handler() {
    command -v gio >/dev/null 2>&1 || env_invalid "probe_missing=gio"
    local line handler
    line=$(LC_ALL=C gio mime x-scheme-handler/http 2>/dev/null | head -1 | tr -d '\r' || true)
    [ -n "$line" ] || env_invalid "no_http_handler"
    case "$line" in
        *".desktop"*) handler=${line##* } ;;
        *) env_invalid "no_http_handler:$line" ;;
    esac
    is_desktop_id "$handler" || env_invalid "http_handler_not_a_handler=$handler"
    printf '%s' "$handler"
}

assert_session_env() {
    local dir xdg_settings_browser http_handler path missing=""
    [ -n "$DISPLAY" ] || env_invalid "display_empty"
    case "$DISPLAY" in
        :[0-9]*) ;;
        *) env_invalid "display_not_a_session=$DISPLAY" ;;
    esac
    [ -n "$XDG_DATA_DIRS" ] || env_invalid "xdg_data_dirs_empty"
    for dir in /usr/share/plasma /usr/local/share /usr/share /var/lib/snapd/desktop; do
        case ":$XDG_DATA_DIRS:" in
            *":$dir:"*) ;;
            *) missing="$missing $dir" ;;
        esac
    done
    [ -z "$missing" ] || env_invalid "xdg_data_dirs_missing=$missing"

    xdg_settings_browser=$(probe_default_browser)
    http_handler=$(probe_http_handler)

    path=$(handler_resolves "$xdg_settings_browser") \
        || env_invalid "handler_unresolvable=$xdg_settings_browser searched=$XDG_DATA_DIRS"
    path=$(handler_resolves "$http_handler") \
        || env_invalid "handler_unresolvable=$http_handler searched=$XDG_DATA_DIRS"

    DEFAULT_BROWSER=$xdg_settings_browser
    HTTP_HANDLER=$http_handler
}

# ---------------------------------------------------------------------------
# Click round.
#
# The log is read into one shell variable per poll. wc/tail/grep would each be
# a process per tile per poll; on the evidence host that dominated the run.
# LC_ALL=C makes ${#LOG_CONTENT} a byte count and keeps probe text stable.
# ---------------------------------------------------------------------------
read_log() {
    [ -r "$GUEST_LOG" ] || harness_fail LOG_UNREADABLE "path=$GUEST_LOG"
    IFS= read -r -d '' LOG_CONTENT <"$GUEST_LOG" || true
    LOG_SIZE=${#LOG_CONTENT}
}

resolve_window() {
    command -v xdotool >/dev/null 2>&1 || harness_fail TOOL_MISSING "tool=xdotool"
    command -v import >/dev/null 2>&1 || harness_fail TOOL_MISSING "tool=import"
    xdotool getdisplaygeometry >/dev/null 2>&1 \
        || harness_fail DISPLAY_UNUSABLE "display=$DISPLAY"
    local ids=() id geom
    mapfile -t ids < <(xdotool search --onlyvisible --name "Canopy Classic" 2>/dev/null || true)
    [ "${#ids[@]}" -eq 1 ] \
        || harness_fail NO_WINDOW "matches=${#ids[@]} want=1"
    WINDOW_ID=${ids[0]}
    geom=$(xdotool getwindowgeometry --shell "$WINDOW_ID" 2>/dev/null) \
        || harness_fail WINDOW_UNREADABLE "id=$WINDOW_ID"
    WIN_X=$(printf '%s\n' "$geom" | sed -n 's/^X=//p')
    WIN_Y=$(printf '%s\n' "$geom" | sed -n 's/^Y=//p')
    WIN_WIDTH=$(printf '%s\n' "$geom" | sed -n 's/^WIDTH=//p')
    WIN_HEIGHT=$(printf '%s\n' "$geom" | sed -n 's/^HEIGHT=//p')
    case "$WIN_X" in ''|*[!0-9-]*) harness_fail WINDOW_UNREADABLE "x=$WIN_X" ;; esac
    case "$WIN_Y" in ''|*[!0-9-]*) harness_fail WINDOW_UNREADABLE "y=$WIN_Y" ;; esac
    is_uint "$WIN_WIDTH" || harness_fail WINDOW_UNREADABLE "width=$WIN_WIDTH"
    is_uint "$WIN_HEIGHT" || harness_fail WINDOW_UNREADABLE "height=$WIN_HEIGHT"
    [ "$WIN_X" = "$WINDOW_X" ] && [ "$WIN_Y" = "$WINDOW_Y" ] \
        && [ "$WIN_WIDTH" = "$WINDOW_WIDTH" ] && [ "$WIN_HEIGHT" = "$WINDOW_HEIGHT" ] \
        || harness_fail WINDOW_MISMATCH \
            "got=${WIN_X},${WIN_Y} ${WIN_WIDTH}x${WIN_HEIGHT} want=${WINDOW_X},${WINDOW_Y} ${WINDOW_WIDTH}x${WINDOW_HEIGHT}"
}

wait_for_growth() { # before -> 0 when the log grew by at least one byte
    local before=$1 polls=$WAIT_POLLS
    while [ "$polls" -gt 0 ]; do
        pause
        read_log
        [ "$LOG_SIZE" -gt "$before" ] && return 0
        polls=$((polls - 1))
    done
    return 1
}

# `sleep 0` still costs a process. A zero poll interval is a test setting.
pause() { [ "$POLL_SLEEP" = "0" ] || sleep "$POLL_SLEEP"; }

settle_log() {
    local last quiet=0 polls=$WAIT_POLLS
    read_log
    last=$LOG_SIZE
    while [ "$polls" -gt 0 ]; do
        pause
        read_log
        if [ "$LOG_SIZE" -gt "$last" ]; then
            last=$LOG_SIZE
            quiet=0
        else
            quiet=$((quiet + 1))
            [ "$quiet" -ge 2 ] && break
        fi
        polls=$((polls - 1))
    done
}

activation_re() { printf '^CANOPY_DOCK_ACTIVATED "%s" [^[:space:]]+$' "$1"; }

# Count the activation lines in one log slice without spawning grep: the slice
# is already in memory, and a shell loop keeps a six-tile round cheap.
ACTIVATION_OTHER_RE='^CANOPY_DOCK_ACTIVATED "([^"]+)" '
classify_slice() { # tile slice -> sets SLICE_COUNT SLICE_LINE SLICE_OTHER
    local tile=$1 slice=$2 line
    local re
    SLICE_COUNT=0
    SLICE_LINE=""
    SLICE_OTHER=""
    re=$(activation_re "$tile")
    while IFS= read -r line; do
        if [[ $line =~ $re ]]; then
            SLICE_COUNT=$((SLICE_COUNT + 1))
            [ -n "$SLICE_LINE" ] || SLICE_LINE=$line
        elif [[ $line =~ $ACTIVATION_OTHER_RE ]] && [ -z "$SLICE_OTHER" ]; then
            SLICE_OTHER=${BASH_REMATCH[1]}
        fi
    done <<<"$slice"
}

run_round() {
    local entry name x index=0 before slice outcome
    read_log
    START_SIZE=$LOG_SIZE
    printf 'env default-web-browser=%s http-handler=%s\n' "$DEFAULT_BROWSER" "$HTTP_HANDLER" \
        >>"$OUT_DIR/console.log"
    printf 'window id=%s at=%s,%s size=%sx%s dock_y=%s\n' \
        "$WINDOW_ID" "$WIN_X" "$WIN_Y" "$WIN_WIDTH" "$WIN_HEIGHT" "$DOCK_Y" \
        >>"$OUT_DIR/console.log"

    for entry in "${DOCK_TILES[@]}"; do
        name=${entry%%|*}
        x=${entry##*|}
        read_log
        before=$LOG_SIZE
        printf 'CLICK %s x=%s y=%s\n' "$name" "$x" "$DOCK_Y"
        xdotool mousemove --sync "$x" "$DOCK_Y" >/dev/null 2>&1 \
            || harness_fail CLICK_FAILED "tile=$name at=$x,$DOCK_Y"
        xdotool click 1 >/dev/null 2>&1 \
            || harness_fail CLICK_FAILED "tile=$name at=$x,$DOCK_Y"

        printf -v shot '%02d' "$index"
        import -window root "$OUT_DIR/$shot-$name.png" >/dev/null 2>&1 \
            || harness_fail SCREENSHOT_FAILED "tile=$name"

        if wait_for_growth "$before"; then
            settle_log
            slice=${LOG_CONTENT:$before}
            classify_slice "$name" "$slice"
            if [ "$SLICE_COUNT" -eq 0 ]; then
                if [ -n "$SLICE_OTHER" ]; then
                    STATUS=HARNESS_MISATTRIBUTED
                    DETAIL="tile=$name line_belongs_to=$SLICE_OTHER"
                else
                    STATUS=HARNESS_TIMEOUT
                    DETAIL="tile=$name no_activation_line"
                fi
            elif [ "$SLICE_COUNT" -gt 1 ]; then
                STATUS=PRODUCT_DUPLICATE
                DETAIL="tile=$name lines=$SLICE_COUNT"
            else
                outcome=${SLICE_LINE##* }
                if is_outcome "$outcome"; then
                    STATUS=PASS
                    DETAIL="tile=$name outcome=$outcome"
                else
                    STATUS=PRODUCT_INVALID_OUTCOME
                    DETAIL="tile=$name outcome=$outcome"
                fi
            fi
        else
            STATUS=HARNESS_TIMEOUT
            DETAIL="tile=$name no_growth_after=${WAIT_POLLS}"
        fi
        printf 'TILE %s index=%s at=%s,%s status=%s %s\n' \
            "$name" "$index" "$x" "$DOCK_Y" "$STATUS" "$DETAIL"
        printf '%s\t%s\t%s\t%s\t%s\n' \
            "$name" "$x" "$DOCK_Y" "$STATUS" "$DETAIL" >>"$OUT_DIR/table.tsv"
        index=$((index + 1))
    done

    read_log
    END_SIZE=$LOG_SIZE
    if [ "$END_SIZE" -eq "$START_SIZE" ]; then
        HARNESS_REASON="EMPTY_LOG log=$GUEST_LOG bytes=0"
    fi
}

write_verdict() {
    local tile x y status detail body=$'tile\tx\ty\tstatus\tdetail\n'
    local rows=0 pass=0 harness=0 product=0 first="" line
    while IFS=$'\t' read -r tile x y status detail; do
        [ -n "${tile:-}" ] || continue
        body+="$tile"$'\t'"$x"$'\t'"$y"$'\t'"$status"$'\t'"$detail"$'\n'
        rows=$((rows + 1))
        case "$status" in
            PASS) pass=$((pass + 1)) ;;
            HARNESS_*)
                harness=$((harness + 1))
                [ -n "$first" ] || first="$status $detail" ;;
            *) product=$((product + 1)) ;;
        esac
    done <"$OUT_DIR/table.tsv"

    if [ -n "${HARNESS_REASON:-}" ]; then
        printf -v line 'VERDICT: HARNESS_%s tiles=%s pass=%s harness=%s product=%s' \
            "$HARNESS_REASON" "$rows" "$pass" "$harness" "$product"
    elif [ "$harness" -gt 0 ]; then
        printf -v line 'VERDICT: HARNESS tiles=%s pass=%s harness=%s product=%s first=%s' \
            "$rows" "$pass" "$harness" "$product" "$first"
    elif [ "$product" -gt 0 ]; then
        printf -v line 'VERDICT: FAIL tiles=%s pass=%s harness=%s product=%s' \
            "$rows" "$pass" "$harness" "$product"
    else
        printf -v line 'VERDICT: PASS tiles=%s pass=%s harness=%s product=%s' \
            "$rows" "$pass" "$harness" "$product"
    fi
    printf '%s\n' "$line"
    printf '%s%s\n' "$body" "$line" >"$OUT_DIR/VERDICT"
    case "$line" in
        "VERDICT: PASS"*) return 0 ;;
        "VERDICT: FAIL"*) return 1 ;;
        *) return 3 ;;
    esac
}

cleanup() {
    local rc=$?
    trap - EXIT
    if [ "$KEEP_RUNNING" -eq 0 ] && command -v pkill >/dev/null 2>&1; then
        # Exact comm only. `pkill -f` would also match this script's SSH
        # command line, which carries the binary name, and kill its own session.
        pkill -x -- "$PROCESS_NAME" >/dev/null 2>&1 || true
    fi
    exit "$rc"
}

prepare_out_dir() {
    [ ! -e "$OUT_DIR" ] || [ -d "$OUT_DIR" ] || die "output path is not a directory: $OUT_DIR"
    mkdir -p -- "$OUT_DIR" || die "cannot create output directory: $OUT_DIR"
    [ ! -e "$OUT_DIR/VERDICT" ] || die "output directory already holds a run: $OUT_DIR"
    : >"$OUT_DIR/console.log"
    : >"$OUT_DIR/table.tsv"
}

print_plan() {
    local entry name x
    printf 'PLAN: XDG_DATA_DIRS=%s\n' "$XDG_DATA_DIRS"
    printf 'PLAN: DISPLAY=%s default-web-browser=%s http-handler=%s\n' \
        "$DISPLAY" "$DEFAULT_BROWSER" "$HTTP_HANDLER"
    printf 'PLAN: window %sx%s at %s,%s dock_y=%s\n' \
        "$WINDOW_WIDTH" "$WINDOW_HEIGHT" "$WINDOW_X" "$WINDOW_Y" "$DOCK_Y"
    for entry in "${DOCK_TILES[@]}"; do
        name=${entry%%|*}
        x=${entry##*|}
        printf 'CLICKTARGET %s x=%s y=%s\n' "$name" "$x" "$DOCK_Y"
    done
    printf 'VOCABULARY launched focused preview panel refused:<reason>\n'
    printf 'DRY-RUN: environment asserted; no xdotool, screenshot or log read\n'
}

main() {
    parse_args "$@"
    validate_settings
    # The environment assertion runs before the evidence directory exists, so
    # a poisoned shell leaves no directory a reader could mistake for a run.
    assert_session_env
    if [ "$DRY_RUN" -eq 1 ]; then
        print_plan
        exit 0
    fi
    prepare_out_dir
    trap cleanup EXIT
    resolve_window
    run_round
    write_verdict
}

# Sourced by tests/test_c100_guest_click_round.py to exercise the pure
# decision functions without a guest. Executed directly, it runs.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
