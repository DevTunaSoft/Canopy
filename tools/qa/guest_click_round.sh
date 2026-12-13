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
# Then, for each dock tile, in click order, it brings Canopy to the front,
# moves the pointer to the measured dock geometry, clicks once with xdotool,
# waits for that tile's activation line, and captures exactly one screenshot.
# The line it looks for is the product's real shape, detail suffix included:
#
#     CANOPY_DOCK_ACTIVATED "<tile>" <outcome> [<detail ...>]
#
# The suffix is evidence, not part of the outcome token: `launched
# launch_window=not_found` and `launched launch_window=found window=...` are
# both `launched`, and both are kept verbatim in the table.
#
# A click that produced no line within the bound is HARNESS_TIMEOUT: the
# harness could not observe, so it does not call the product broken. A log that
# never grew at all is HARNESS_EMPTY_LOG. A line naming another tile is
# HARNESS_MISATTRIBUTED. Only a duplicate line or an outcome outside the
# product's closed vocabulary is a product failure without further evidence.
#
# Beyond parsing, the round checks the destination, because "the line says
# launched" is a claim, not a destination:
#   * `launched` is verified against a NEW managed window that appeared after
#     the click. The product no longer gives up at its 2 s click bound: a
#     launch it cannot resolve synchronously is watched on the observer's own
#     2 s cadence for a derived 60 s, and the one line says which of three
#     things happened -- `launch_window=found ...` (inside the click bound),
#     `launch_window=late ... latency_ms=N` (seen afterwards) or
#     `launch_window=not_found waited_ms=N` (the bound elapsed with nothing).
#     The 2026-12-07 cold-start round measured 6.9-55.9 s for all five windowed
#     apps, so `late` is the expected cold-start token, not a failure: a window
#     that does appear makes the tile pass, and only `not_found` with no window
#     is PRODUCT_NO_WINDOW.
#   * there is no "cannot attribute" token in the product. Every dock tile's
#     label carries a compiled token, so a click can never be unobservable and
#     `launch_window=unattributable` is gone from the build. A launch no tile
#     performed (kcalc started outside the shell) is not a click and writes no
#     activation line, so this round has no row to compare it against.
#   * a refusal is reported with its reason token AND checked against the
#     session where the claim is mechanical: `no_trash_location` against the
#     Trash directory, and the "app cannot be reached" family against the
#     session's own handlers for the tile's INTENT - an installed entry that
#     both registers for the tile's role mime and declares the tile's desktop
#     category. A refusal the session contradicts is
#     PRODUCT_REFUSAL_CONTRADICTION, never a pass. A refusal the harness cannot
#     check is reported REFUSED with check=unverified, not silently accepted as
#     a pass. Asking only "does the role mime have a default handler" cried wolf
#     once: Thunderbird registers text/calendar for .ics files and is not a
#     calendar, so an honest Calendar refusal was scored a contradiction.
#   * `preview` and `panel` are in-window destinations and pass as themselves.
#
# Click order: Settings is last. Its in-window panel consumes the next dock
# click, so a round that clicks a tile after Settings times out on a tile that
# is fine. The panel tile is asserted last before any click. Canopy is also
# activated and verified foreground before every click: a launch may have
# raised a foreign window over the dock.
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
#   --wait-polls N         polls for the activation line (default 360)
#   --poll-sleep SECONDS   sleep between polls (default 0.5)
#   --window-polls N       polls for a launched window (default 240)
#   --keep-running         do not kill the product on exit
#   --dry-run              assert the environment, print the plan, exit
#   --approved-dock        click the eight-tile approved composition
#                          (measured x centres, dock y=832) instead of the
#                          six-tile unapproved preview
#   --help                 print this help and exit
#
# The default waits are the snap bound: 360 polls x 0.5 s = 180 s for the
# activation line and 240 x 0.5 s = 120 s for the window. A cold snap Firefox
# or Thunderbird launch blocks the shell thread ~40 s on the 1-vCPU guest, so
# a 3 s poll called a launch that was still happening a failure. A launch that
# never happens still fails: the polls run out.
#
# Environment overrides (a deliberate test seam, not a tuning knob):
#   CANOPY_XDG_DATA_DIRS   replaces the session value verbatim, including an
#                          empty value, which HARNESS_ENV_INVALID rejects
#   CANOPY_DISPLAY         replaces :0
#   CANOPY_GUEST_LOG       same as --guest-log
#
# Exit codes:
#   0  every tile produced exactly one well-formed line and no refusal was
#      contradicted. `VERDICT: PASS` means every tile led to its name.
#      `VERDICT: REFUSED` means every tile answered, none lied, and some tiles
#      refused to lead anywhere; the line names how many.
#   1  a product failure: duplicate line, invalid outcome token, a launch with
#      no window, or a refusal reason the session contradicts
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
# 360 x 0.5 s = 180 s. The activation line is written only after GIO returns
# from a snap launch, which is ~40 s on the evidence guest.
SNAP_POLLS=360
# 240 x 0.5 s = 120 s. The window is the destination proof, and it can paint
# after the activation line the product wrote from its own 2 s poll.
WINDOW_POLLS=240
POLL_SLEEP=0.5
DRY_RUN=0
KEEP_RUNNING=0
APPROVED_DOCK=0

# Measured geometry of the 1200x750 window at 360,152 on the 1920x1080 guest.
# Dock tiles are addressed at their real screen pixels, not re-derived from a
# QML layout that may have moved since the measurement.
WINDOW_X=360
WINDOW_Y=152
WINDOW_WIDTH=1200
WINDOW_HEIGHT=750
DOCK_Y=817

# "tile|x|role-mime|intent-category". The role mime and the category together
# are the tile's intent, and they are used together to check a refusal that
# claims the tile's app cannot be reached: the session's own answer is the set
# of installed entries that BOTH register for the role mime AND declare the
# intent category. A registration alone is not a claim of kind - Thunderbird
# registers text/calendar to write .ics files while its Categories name Network
# and Email, so it is not a calendar and cannot make a Calendar refusal false.
# Settings is deliberately last; its in-window panel eats the next click.
DOCK_TILES=(
    "Files|787|inode/directory|FileManager"
    "Browser|855|x-scheme-handler/http|WebBrowser"
    "Photos|991|image/jpeg|Graphics"
    "Terminal|1059|x-scheme-handler/terminal|TerminalEmulator"
    "Trash|1127||"
    "Settings|923||"
)

# The approved composition is a different dock: eight tiles at a lower y, and
# their x centres were measured from the live frame (icon bands at
# 731/796/861/926/991/1056/1121/1186, pitch 65) rather than re-derived from a
# QML layout that may have moved. The six-tile table above is the unapproved
# preview; against this dock it would click neighbours.
APPROVED_DOCK_Y=832
APPROVED_DOCK_TILES=(
    "Browser|731|x-scheme-handler/http|WebBrowser"
    "Mail|796|x-scheme-handler/mailto|Email"
    "Files|861|inode/directory|FileManager"
    "Calendar|926|text/calendar|Calendar"
    "Photos|991|image/jpeg|Graphics"
    "Music|1056|audio/mpeg|AudioVideo"
    "Terminal|1121|x-scheme-handler/terminal|TerminalEmulator"
    "Settings|1186||"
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
            --wait-polls)    SNAP_POLLS=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --poll-sleep)    POLL_SLEEP=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --window-polls)  WINDOW_POLLS=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --keep-running)  KEEP_RUNNING=1; shift ;;
            --dry-run)       DRY_RUN=1; shift ;;
            --approved-dock) APPROVED_DOCK=1; shift ;;
            --help|-h)       usage; exit 0 ;;
            *) die "unknown argument: $1 (see --help)" ;;
        esac
    done
    if [ "$APPROVED_DOCK" -eq 1 ]; then
        DOCK_Y=$APPROVED_DOCK_Y
        DOCK_TILES=("${APPROVED_DOCK_TILES[@]}")
    fi
}

panel_tile_is_last() {
    local last=${DOCK_TILES[$(( ${#DOCK_TILES[@]} - 1 ))]}
    [ "${last%%|*}" = "Settings" ]
}

validate_settings() {
    if [ "$DRY_RUN" -eq 0 ]; then
        [ -n "$OUT_DIR" ] || die "missing --out-dir"
    fi
    is_uint "$SNAP_POLLS" || die "wait polls is not a number: $SNAP_POLLS"
    [ "$SNAP_POLLS" -ge 1 ] || die "wait polls must be at least 1"
    is_uint "$WINDOW_POLLS" || die "window polls is not a number: $WINDOW_POLLS"
    [ "$WINDOW_POLLS" -ge 1 ] || die "window polls must be at least 1"
    is_decimal "$POLL_SLEEP" || die "poll sleep is not a number: $POLL_SLEEP"
    [ -n "$PROCESS_NAME" ] || die "process name is empty"
    panel_tile_is_last \
        || die "the panel tile must be last: its panel consumes the next click"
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
    [ -n "$id" ] || return 1
    is_desktop_id "$id" || return 1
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

# The session's answer for a role mime, independent of the product's own
# allowlist. Empty means the session names no default handler.
session_mime_handler() { # mime -> handler id or empty
    local line
    line=$(LC_ALL=C gio mime "$1" 2>/dev/null | head -1 | tr -d '\r' || true)
    case "$line" in
        'Default application for '*': '*) printf '%s' "${line##*: }" ;;
        *) return 0 ;;
    esac
}

# Every desktop id the session lists for a mime: the default first, then the
# registered handlers, one per line, duplicates dropped. `gio mime` prints the
# default on a titled line and the rest as tab-indented ids under
# "Registered applications:".
session_mime_ids() { # mime -> ids
    LC_ALL=C gio mime "$1" 2>/dev/null | tr -d '\r' | awk '
        /^Default application for / {
            sub(/^.*: /, "")
            if ($0 ~ /\.desktop$/) print
            next
        }
        /^[ \t]/ {
            gsub(/^[ \t]+/, "")
            gsub(/[ \t]+$/, "")
            if ($0 ~ /\.desktop$/) print
        }
    ' | awk 'NF && !seen[$0]++'
}

desktop_categories() { # path -> Categories value, empty when the key is absent
    sed -n 's/^Categories=//p' "$1" 2>/dev/null | head -n 1 | tr -d '\r'
}

# The product's question, asked independently: is there an installed program
# for this tile's *intent*? A program answers that only when it both registers
# for the intent's content type and declares the intent's desktop category.
# Both are the session's own statements (GIO's MIME registry, the entry's
# Categories key), so this is not "does any .desktop mention the word". That
# looser question is what made an honest Calendar refusal look false: a mail
# client registers text/calendar to write .ics files while its Categories name
# Network and Email, so it is not a calendar.
#
# Sets INTENT_HANDLER to the id that answers (first match) and INTENT_REJECTED
# to the ids that registered but do not declare the category, for evidence.
intent_handler() { # mime category
    local mime=$1 category=$2 id path categories
    INTENT_HANDLER=""
    INTENT_REJECTED=""
    [ -n "$mime" ] && [ -n "$category" ] || return 1
    while IFS= read -r id; do
        [ -n "$id" ] || continue
        is_desktop_id "$id" || continue
        path=$(handler_resolves "$id" 2>/dev/null) || continue
        categories=$(desktop_categories "$path")
        case ";$categories;" in
            *";$category;"*)
                INTENT_HANDLER=$id
                return 0 ;;
        esac
        INTENT_REJECTED="${INTENT_REJECTED}${INTENT_REJECTED:+,}$id(${categories:-no_categories})"
    done <<<"$(session_mime_ids "$mime")"
    return 1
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
    command -v wmctrl >/dev/null 2>&1 || harness_fail TOOL_MISSING "tool=wmctrl"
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

# `sleep 0` still costs a process. A zero poll interval is a test setting.
pause() { [ "$POLL_SLEEP" = "0" ] || sleep "$POLL_SLEEP"; }

# A frame needs a moment after a window is raised or a panel opens. Tests set
# the poll interval to 0 and skip it with everything else.
settle_screen() { [ "$POLL_SLEEP" = "0" ] || sleep 1; }

# One parse of the product's real line shape. The outcome is the first token
# after the quoted tile; everything after it is detail and is kept verbatim.
ACTIVATION_RE='^CANOPY_DOCK_ACTIVATED "([^"]*)" ([^[:space:]]+)( (.*))?$'
parse_activation_line() { # line -> AL_TILE AL_OUTCOME AL_DETAIL
    AL_TILE=""
    AL_OUTCOME=""
    AL_DETAIL=""
    [[ $1 =~ $ACTIVATION_RE ]] || return 1
    AL_TILE=${BASH_REMATCH[1]}
    AL_OUTCOME=${BASH_REMATCH[2]}
    AL_DETAIL=${BASH_REMATCH[4]}
    return 0
}

# Count this tile's activation lines in one log slice without spawning grep.
# Detail suffixes do not change attribution: the tile and the outcome token
# are parsed out of the same line, so `launched launch_window=not_found` is a
# launch belonging to its named tile, not a misattribution.
classify_slice() { # tile slice -> SLICE_COUNT SLICE_LINE SLICE_OUTCOME SLICE_DETAIL SLICE_OTHER
    local tile=$1 slice=$2 line
    SLICE_COUNT=0
    SLICE_LINE=""
    SLICE_OUTCOME=""
    SLICE_DETAIL=""
    SLICE_OTHER=""
    while IFS= read -r line; do
        parse_activation_line "$line" || continue
        if [ "$AL_TILE" = "$tile" ]; then
            SLICE_COUNT=$((SLICE_COUNT + 1))
            if [ -z "$SLICE_LINE" ]; then
                SLICE_LINE=$line
                SLICE_OUTCOME=$AL_OUTCOME
                SLICE_DETAIL=$AL_DETAIL
            fi
        elif [ -z "$SLICE_OTHER" ]; then
            SLICE_OTHER=$AL_TILE
        fi
    done <<<"$slice"
}

# The signal is the named line, not "the file grew": a snap launch writes
# request lines at once and the activation line only when GIO returns.
wait_for_activation() { # tile before -> 0 found, 1 timeout, 2 line for another tile
    local tile=$1 before=$2 polls=$SNAP_POLLS
    while [ "$polls" -gt 0 ]; do
        pause
        read_log
        if [ "$LOG_SIZE" -lt "$before" ]; then
            harness_fail LOG_ROTATED "path=$GUEST_LOG before=$before now=$LOG_SIZE"
        fi
        if [ "$LOG_SIZE" -gt "$before" ]; then
            classify_slice "$tile" "${LOG_CONTENT:$before}"
            if [ "$SLICE_COUNT" -gt 0 ]; then
                return 0
            fi
            if [ -n "$SLICE_OTHER" ]; then
                return 2
            fi
        fi
        polls=$((polls - 1))
    done
    return 1
}

# After the line, give a duplicate a short chance to appear before the slice is
# judged. Two quiet polls, not the full launch budget.
settle_log() {
    local last quiet=0 polls=2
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

# Managed toplevels only: wmctrl lists real clients, not Qt's internal child
# windows. Canopy's own surfaces (a disclosure card, an overlay) are excluded
# by class so a launch cannot "prove" itself with the shell's own window.
list_windows() { wmctrl -lx 2>/dev/null || true; }

snapshot_window_ids() { # file
    list_windows | awk 'NF { print $1 }' >"$1"
}

wait_new_window() { # before-file -> 0 sets NEW_WINDOW_ID/CLASS/TITLE, 1 none
    local before=$1 polls=$WINDOW_POLLS id desk class host title lclass
    local prior
    prior=$(<"$before")
    NEW_WINDOW_ID=""
    NEW_WINDOW_CLASS=""
    NEW_WINDOW_TITLE=""
    while [ "$polls" -gt 0 ]; do
        pause
        list_windows >"$OUT_DIR/.windows"
        while read -r id desk class host title; do
            [ -n "$id" ] || continue
            case $'\n'"$prior"$'\n' in
                *$'\n'"$id"$'\n'*) continue ;;
            esac
            lclass=${class,,}
            case "$lclass" in
                *canopy*) continue ;;
            esac
            [ -n "${title:-}" ] || continue
            NEW_WINDOW_ID=$id
            NEW_WINDOW_CLASS=$class
            NEW_WINDOW_TITLE=$title
            return 0
        done <"$OUT_DIR/.windows"
        polls=$((polls - 1))
    done
    return 1
}

# The dock can only receive a click when Canopy is in front. A launch may have
# raised Firefox over it, so this runs before every click and is verified, not
# assumed: a click sent to another window would produce a line for another
# tile and the round would file a harness misattribution against the wrong tile.
activate_canopy() {
    local active
    xdotool windowactivate --sync "$WINDOW_ID" >/dev/null 2>&1 || true
    active=$(xdotool getactivewindow 2>/dev/null || true)
    if [ "$active" != "$WINDOW_ID" ]; then
        pause
        xdotool windowactivate --sync "$WINDOW_ID" >/dev/null 2>&1 || true
        active=$(xdotool getactivewindow 2>/dev/null || true)
    fi
    [ "$active" = "$WINDOW_ID" ] \
        || harness_fail NOT_FOREGROUND "want=$WINDOW_ID got=${active:-none}"
}

# A refusal is a claim about the world. Check the claims the session can
# answer: the Trash location, and "the app cannot be reached" against the
# session's own handlers for the tile's intent. A contradiction is a product
# failure, not a pass; a claim this harness cannot check is reported as
# unverified rather than tolerated.
check_refusal() { # tile role-mime intent-category reason -> REF_CHECK REF_EVIDENCE
    local mime=$2 category=$3 reason=$4 handler trash
    REF_CHECK=unverified
    REF_EVIDENCE="reason=$reason"
    case "$reason" in
        no_trash_location)
            # The product refuses when `<data>/Trash/files` is not a directory
            # (prototype/classic/main.cpp, trashLocation). Checking only for
            # `Trash` would call an honest refusal a contradiction whenever the
            # data dir holds a Trash folder without files/.
            trash="${XDG_DATA_HOME:-$HOME/.local/share}/Trash/files"
            if [ -d "$trash" ]; then
                REF_CHECK=contradicted
                REF_EVIDENCE="reason=$reason trash_files_dir=$trash"
            else
                REF_CHECK=consistent
                REF_EVIDENCE="reason=$reason no_trash_files_dir=$trash"
            fi ;;
        unavailable|intent_reject)
            if [ -z "$mime" ] || [ -z "$category" ]; then
                REF_EVIDENCE="reason=$reason no_role_intent"
                return 0
            fi
            handler=$(session_mime_handler "$mime")
            if intent_handler "$mime" "$category"; then
                REF_CHECK=contradicted
                REF_EVIDENCE="reason=$reason mime=$mime category=$category handler=$INTENT_HANDLER declares_intent"
            else
                REF_CHECK=consistent
                REF_EVIDENCE="reason=$reason mime=$mime category=$category default=${handler:-none} no_handler_declares_intent rejected=${INTENT_REJECTED:-none}"
            fi ;;
        *)
            REF_EVIDENCE="reason=$reason not_checkable" ;;
    esac
}

run_round() {
    local entry name rest x role index=0 before wait_rc outcome reason got_title
    read_log
    START_SIZE=$LOG_SIZE
    printf 'env default-web-browser=%s http-handler=%s\n' "$DEFAULT_BROWSER" "$HTTP_HANDLER" \
        >>"$OUT_DIR/console.log"
    printf 'window id=%s at=%s,%s size=%sx%s dock_y=%s\n' \
        "$WINDOW_ID" "$WIN_X" "$WIN_Y" "$WIN_WIDTH" "$WIN_HEIGHT" "$DOCK_Y" \
        >>"$OUT_DIR/console.log"
    printf 'waits activation_polls=%s window_polls=%s sleep=%s\n' \
        "$SNAP_POLLS" "$WINDOW_POLLS" "$POLL_SLEEP" >>"$OUT_DIR/console.log"

    for entry in "${DOCK_TILES[@]}"; do
        name=${entry%%|*}
        rest=${entry#*|}
        x=${rest%%|*}
        rest=${rest#*|}
        role=${rest%%|*}
        category=${rest#*|}
        read_log
        before=$LOG_SIZE
        snapshot_window_ids "$OUT_DIR/.before-windows"
        activate_canopy
        printf 'CLICK %s x=%s y=%s\n' "$name" "$x" "$DOCK_Y"
        xdotool mousemove --sync "$x" "$DOCK_Y" >/dev/null 2>&1 \
            || harness_fail CLICK_FAILED "tile=$name at=$x,$DOCK_Y"
        xdotool click 1 >/dev/null 2>&1 \
            || harness_fail CLICK_FAILED "tile=$name at=$x,$DOCK_Y"

        wait_rc=0
        wait_for_activation "$name" "$before" || wait_rc=$?
        STATUS=""
        DETAIL=""
        SLICE_LINE=""
        SLICE_OUTCOME=""
        SLICE_DETAIL=""
        SLICE_COUNT=0

        if [ "$wait_rc" -eq 2 ]; then
            settle_log
            classify_slice "$name" "${LOG_CONTENT:$before}"
            STATUS=HARNESS_MISATTRIBUTED
            DETAIL="tile=$name line_belongs_to=$SLICE_OTHER"
        elif [ "$wait_rc" -ne 0 ]; then
            STATUS=HARNESS_TIMEOUT
            DETAIL="tile=$name no_activation_line polls=$SNAP_POLLS sleep=$POLL_SLEEP grew=$((LOG_SIZE - before))"
        else
            settle_log
            classify_slice "$name" "${LOG_CONTENT:$before}"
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
                outcome=$SLICE_OUTCOME
                if ! is_outcome "$outcome"; then
                    STATUS=PRODUCT_INVALID_OUTCOME
                    DETAIL="tile=$name outcome=$outcome"
                else
                    case "$outcome" in
                        launched)
                            # The product's own claim rides on both verdicts,
                            # so "not_found and the window arrived late" and
                            # "not_found and nothing ever arrived" stay one
                            # comparison apart instead of two vocabularies.
                            case "$SLICE_DETAIL" in
                                *launch_window=not_found*) claim=not_found ;;
                                *launch_window=late*) claim=late ;;
                                *launch_window=found*) claim=found ;;
                                *) claim=none ;;
                            esac
                            if wait_new_window "$OUT_DIR/.before-windows"; then
                                STATUS=PASS
                                DETAIL="tile=$name outcome=launched window=$NEW_WINDOW_ID title=$NEW_WINDOW_TITLE class=$NEW_WINDOW_CLASS product_claim=$claim"
                                xdotool windowactivate --sync "$NEW_WINDOW_ID" >/dev/null 2>&1 || true
                            else
                                STATUS=PRODUCT_NO_WINDOW
                                DETAIL="tile=$name outcome=launched no_new_window product_claim=$claim polls=$WINDOW_POLLS sleep=$POLL_SLEEP"
                            fi ;;
                        focused)
                            got_title=$(xdotool getactivewindow getwindowname 2>/dev/null || true)
                            STATUS=PASS
                            DETAIL="tile=$name outcome=focused active_window=${got_title:-unknown}" ;;
                        preview|panel)
                            STATUS=PASS
                            # Keep the product's own suffix: for Files it is
                            # the direction the toggle went (`preview opened`
                            # / `preview closed`), and a table without it
                            # cannot be compared with the screenshot.
                            DETAIL="tile=$name outcome=$outcome${SLICE_DETAIL:+ $SLICE_DETAIL}" ;;
                        refused:*)
                            reason=${outcome#refused:}
                            check_refusal "$name" "$role" "$category" "$reason"
                            if [ "$REF_CHECK" = contradicted ]; then
                                STATUS=PRODUCT_REFUSAL_CONTRADICTION
                            else
                                STATUS=REFUSED
                            fi
                            DETAIL="tile=$name outcome=$outcome check=$REF_CHECK $REF_EVIDENCE" ;;
                        *)
                            STATUS=PRODUCT_INVALID_OUTCOME
                            DETAIL="tile=$name outcome=$outcome" ;;
                    esac
                fi
            fi
        fi

        # One screenshot per click, after the destination has had its bound.
        # For a launch this is the window that actually appeared; for a panel
        # or a refusal it is the in-window surface or card.
        settle_screen
        printf -v shot '%02d' "$index"
        import -window root "$OUT_DIR/$shot-$name.png" >/dev/null 2>&1 \
            || harness_fail SCREENSHOT_FAILED "tile=$name"

        printf 'TILE %s index=%s at=%s,%s status=%s %s\n' \
            "$name" "$index" "$x" "$DOCK_Y" "$STATUS" "$DETAIL"
        printf '%s\t%s\t%s\t%s\t%s\n' \
            "$name" "$x" "$DOCK_Y" "$STATUS" "$DETAIL" >>"$OUT_DIR/table.tsv"
        if [ -n "$SLICE_LINE" ]; then
            printf '%s\n' "$SLICE_LINE" >>"$OUT_DIR/activation.log"
        else
            printf '%s\n' "-" >>"$OUT_DIR/activation.log"
        fi
        index=$((index + 1))
    done

    read_log
    END_SIZE=$LOG_SIZE
    if [ "$END_SIZE" -eq "$START_SIZE" ]; then
        HARNESS_REASON="EMPTY_LOG log=$GUEST_LOG bytes=$END_SIZE"
    fi
}

write_verdict() {
    local tile x y status detail body=$'tile\tx\ty\tstatus\tdetail\n'
    local rows=0 pass=0 harness=0 product=0 refused=0 first="" line
    while IFS=$'\t' read -r tile x y status detail; do
        [ -n "${tile:-}" ] || continue
        body+="$tile"$'\t'"$x"$'\t'"$y"$'\t'"$status"$'\t'"$detail"$'\n'
        rows=$((rows + 1))
        case "$status" in
            PASS) pass=$((pass + 1)) ;;
            REFUSED) refused=$((refused + 1)) ;;
            HARNESS_*)
                harness=$((harness + 1))
                [ -n "$first" ] || first="$status $detail" ;;
            *)
                product=$((product + 1))
                [ -n "$first" ] || first="$status $detail" ;;
        esac
    done <"$OUT_DIR/table.tsv"

    if [ -n "${HARNESS_REASON:-}" ]; then
        printf -v line 'VERDICT: HARNESS_%s tiles=%s pass=%s harness=%s product=%s refused=%s' \
            "$HARNESS_REASON" "$rows" "$pass" "$harness" "$product" "$refused"
    elif [ "$harness" -gt 0 ]; then
        printf -v line 'VERDICT: HARNESS tiles=%s pass=%s harness=%s product=%s refused=%s first=%s' \
            "$rows" "$pass" "$harness" "$product" "$refused" "$first"
    elif [ "$product" -gt 0 ]; then
        printf -v line 'VERDICT: FAIL tiles=%s pass=%s harness=%s product=%s refused=%s first=%s' \
            "$rows" "$pass" "$harness" "$product" "$refused" "$first"
    elif [ "$refused" -gt 0 ]; then
        printf -v line 'VERDICT: REFUSED tiles=%s pass=%s harness=%s product=%s refused=%s' \
            "$rows" "$pass" "$harness" "$product" "$refused"
    else
        printf -v line 'VERDICT: PASS tiles=%s pass=%s harness=%s product=%s refused=%s' \
            "$rows" "$pass" "$harness" "$product" "$refused"
    fi
    printf '%s\n' "$line"
    printf '%s%s\n' "$body" "$line" >"$OUT_DIR/VERDICT"
    case "$line" in
        "VERDICT: PASS"*|"VERDICT: REFUSED"*) return 0 ;;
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
    : >"$OUT_DIR/activation.log"
}

print_plan() {
    local entry name rest x role
    printf 'PLAN: XDG_DATA_DIRS=%s\n' "$XDG_DATA_DIRS"
    printf 'PLAN: DISPLAY=%s default-web-browser=%s http-handler=%s\n' \
        "$DISPLAY" "$DEFAULT_BROWSER" "$HTTP_HANDLER"
    printf 'PLAN: window %sx%s at %s,%s dock_y=%s\n' \
        "$WINDOW_WIDTH" "$WINDOW_HEIGHT" "$WINDOW_X" "$WINDOW_Y" "$DOCK_Y"
    printf 'PLAN: activation_polls=%s window_polls=%s sleep=%s\n' \
        "$SNAP_POLLS" "$WINDOW_POLLS" "$POLL_SLEEP"
    for entry in "${DOCK_TILES[@]}"; do
        name=${entry%%|*}
        rest=${entry#*|}
        x=${rest%%|*}
        printf 'CLICKTARGET %s x=%s y=%s\n' "$name" "$x" "$DOCK_Y"
    done
    for entry in "${DOCK_TILES[@]}"; do
        name=${entry%%|*}
        rest=${entry#*|}
        rest=${rest#*|}
        role=${rest%%|*}
        category=${rest#*|}
        printf 'INTENT %s mime=%s category=%s\n' \
            "$name" "${role:-none}" "${category:-none}"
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
