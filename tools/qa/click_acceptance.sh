#!/usr/bin/env bash
# Click every dock tile the shell declares, on a live guest, and record for
# each one:
#
#     tile -> what the product reported -> the window that opened -> PASS/FAIL
#
# The owner's rule is one sentence: you click an icon, it has to lead where it
# is supposed to. This script is that sentence as a command. It is the
# repeatable form of the 2026-12-08 hand round: same SSH target, same build
# shape, same evidence names, one exit code.
#
# The tile list is not written down here. It is read from the tree under test,
# twice, and the two declarations must agree before a single click is made:
#
#   prototype/classic/Main.qml                     approvedDockCandidates: the
#                                                  declared approved tiles
#   prototype/classic/WindowActivationState.cpp    approvedDockNames(): the
#                                                  compiled allowlist a tile
#                                                  must pass to be actionable
#
# The *names* come from that pair of sources. The *centres* are read from the
# live AT-SPI tree at click time, never from a constant. A declared tile the
# shell does not draw is accepted only when the shell's own log explains it
# (`CANOPY_DOCK_TILE_WITHHELD <Tile> <reason>`); any other missing or extra
# tile stops the run and names it. A withheld tile is reported as its own row
# with the launcher's reason and is never counted as a pass: the verdict scores
# the offered tiles ("offered=7 pass=7 withheld=1"), so seven cannot read as
# eight.
#
# Usage:
#   tools/qa/click_acceptance.sh --tree-ref REF --out-dir DIR [options]
#   tools/qa/click_acceptance.sh --tree-ref REF --dry-run
#
# Options:
#   --tree-ref REF        commit/ref/branch the guest must run (default HEAD)
#   --out-dir DIR         new evidence directory (required unless --dry-run)
#   --ssh-target TARGET   user@host (default canopy@127.0.0.1)
#   --ssh-port N          default 2223
#   --ssh-key PATH        default ~/.ssh/canopy_plasma6_ed25519
#   --build-path PATH     guest path to an existing canopy-classic-spike
#                         (default: sync the ref with `git archive` and build)
#   --guest-src DIR       existing guest source tree; build in place instead of
#                         syncing a new one (implies no archive)
#   --keep-shell          leave the shell running on exit
#   --line-polls N        polls for the activation line (default 240)
#   --poll-sleep SECONDS  sleep between polls (default 0.5)
#   --dry-run             print the ref, the tiles and the plan; no SSH, no
#                         build, no click
#   --help                print this header
#
# Environment equivalents: CANOPY_SSH_TARGET, CANOPY_SSH_PORT, CANOPY_SSH_KEY,
# CANOPY_TREE_REF, CANOPY_OUT_DIR, CANOPY_BUILD_PATH, CANOPY_GUEST_SRC.
#
# What the product writes (prototype/classic/main.cpp, logDockActivated): one
# line per click, naming its tile, in a closed vocabulary:
#
#     CANOPY_DOCK_ACTIVATED "<tile>" launched launch_window=late window=N ...
#     CANOPY_DOCK_ACTIVATED "<tile>" focused
#     CANOPY_DOCK_ACTIVATED "<tile>" preview [opened|closed]
#     CANOPY_DOCK_ACTIVATED "<tile>" panel
#     CANOPY_DOCK_ACTIVATED "<tile>" refused:<reason>
#
# `focused` carries its window id on the companion line
# `CANOPY_DOCK_FOCUS_RAISE_REQUESTED "<tile>" <id>`.
#
# Pass rule, per tile, checked against the destination and not against the
# claim:
#   launched / focused   a window must exist: the id the product reported must
#                        answer `xprop` with a title. Claiming a window that is
#                        not there is FAIL, and the tile is named.
#   preview / panel      an in-window destination; it passes as itself, and the
#                        screenshot is the evidence.
#   refused:<reason>     FAIL. A tile that refuses to lead anywhere does not
#                        meet the owner's rule. The failure names the artifact:
#                        the candidate desktop entries are probed on the guest
#                        and every absent or broken one is printed.
#   no line at all       FAIL, named, with the log slice kept.
#
# A missing build artifact is a failure naming the path, never a skip.
#
# Exit codes:
#   0  every tile led somewhere, and every claimed window was found
#   1  at least one tile failed; the table names each one and the run keeps
#      going so the report is complete
#   2  configuration/refusal before any click (bad ref, no key, unreachable
#      guest, bad output directory, tile lists disagree)
#   3  harness failure: the guest stopped answering, a tool is missing, or the
#      running shell does not render the ref's tile set
#
# Evidence written into --out-dir (see docs/evidence/click-acceptance.md):
#   click-acceptance.tsv   one row per tile, with status
#   round.tsv              the raw rows exactly as the guest wrote them
#   tiles.tsv / tiles.json the live AT-SPI derivation and its candidates
#   tile-NN-<Tile>.png     one full-screen frame per click
#   slice-NN-<Tile>.log    the log bytes that tile's click produced
#   candidates.tsv         per candidate desktop entry: present|absent|broken
#   console.log            this transcript, including every decision
#   VERDICT                the summary line and the table
#
# It never edits the repo, never touches GitHub, and never uses pkill: the
# guest shell is stopped by exact comm (`pgrep -x`), one pid at a time.

set -euo pipefail

export LC_ALL=C
PROG=click-acceptance

SELF=${BASH_SOURCE[0]}
REPO_ROOT=$(cd -- "$(dirname -- "$SELF")/../.." && pwd)
# git is a native binary on the Windows host: it does not understand the MSYS
# /c/... form that bash's `pwd` returns.
GIT_ROOT=$REPO_ROOT
if command -v cygpath >/dev/null 2>&1; then
    GIT_ROOT=$(cygpath -m "$REPO_ROOT")
fi

SSH_TARGET=${CANOPY_SSH_TARGET:-canopy@127.0.0.1}
SSH_PORT=${CANOPY_SSH_PORT:-2223}
SSH_KEY=${CANOPY_SSH_KEY:-$HOME/.ssh/canopy_plasma6_ed25519}
TREE_REF=${CANOPY_TREE_REF:-HEAD}
OUT_DIR=${CANOPY_OUT_DIR:-}
BUILD_PATH=${CANOPY_BUILD_PATH:-}
GUEST_SRC=${CANOPY_GUEST_SRC:-}
LINE_POLLS=${CANOPY_LINE_POLLS:-240}
POLL_SLEEP=${CANOPY_POLL_SLEEP:-0.5}
DRY_RUN=0
KEEP_SHELL=0

# The shell's own artifacts, and the desktop IDs the launcher may use. The
# approved dock is the owner-facing eight-tile composition; the six-tile
# preview is not what the owner sees and is not what this script measures.
DOCK_FLAGS=(--dock-clean-edges-review --enable-system-apps)

say() {
    printf '%s\n' "$*"
    [ -n "${RUN_LOG:-}" ] && printf '%s\n' "$*" >>"$RUN_LOG"
    return 0
}

die() { printf '%s: error: %s\n' "$PROG" "$*" >&2; exit 2; }

usage() { sed -n '2,/^set -euo pipefail$/p' "$0" | sed 's/^# \{0,1\}//' | sed '$d'; }

arg_value() { [ "$#" -ge 2 ] && [ -n "${2:-}" ] || die "option $1 needs a value"; printf '%s' "$2"; }

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --tree-ref)      TREE_REF=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --out-dir)       OUT_DIR=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-target)    SSH_TARGET=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-port)      SSH_PORT=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --ssh-key)       SSH_KEY=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --build-path)    BUILD_PATH=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --guest-src)     GUEST_SRC=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --line-polls)    LINE_POLLS=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --poll-sleep)    POLL_SLEEP=$(arg_value "$1" "${2:-}"); shift 2 ;;
            --keep-shell)    KEEP_SHELL=1; shift ;;
            --dry-run)       DRY_RUN=1; shift ;;
            --help|-h)       usage; exit 0 ;;
            *) die "unknown argument: $1 (see --help)" ;;
        esac
    done
}

is_uint() { case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac; }
is_decimal() { case "$1" in ''|*[!0-9.]*|*.*.*|.*|*.) return 1 ;; *) return 0 ;; esac; }

# Every token that crosses the SSH boundary is validated here. A guest path or
# label with a space or a quote is refused by name, so an argument can never
# turn into a second command.
is_safe_token() {
    case "$1" in
        ''|*[!A-Za-z0-9._/@:+,=-]*) return 1 ;;
    esac
    return 0
}

require_token() { # value label
    is_safe_token "$1" || die "unsafe $2 (allowed: A-Z a-z 0-9 . _ / @ : + , = -): $1"
}

validate_settings() {
    if [ "$DRY_RUN" -eq 0 ]; then
        [ -n "$OUT_DIR" ] || die "missing --out-dir"
        [ -r "$SSH_KEY" ] || die "ssh key is not readable: $SSH_KEY"
    fi
    is_uint "$SSH_PORT" && [ "$SSH_PORT" -ge 1 ] && [ "$SSH_PORT" -le 65535 ] \
        || die "ssh port out of range: $SSH_PORT"
    is_uint "$LINE_POLLS" && [ "$LINE_POLLS" -ge 1 ] || die "line polls is not a number: $LINE_POLLS"
    is_decimal "$POLL_SLEEP" || die "poll sleep is not a number: $POLL_SLEEP"
    require_token "$SSH_TARGET" "ssh target"
    case "$SSH_TARGET" in *@*) ;; *) die "ssh target must be user@host: $SSH_TARGET" ;; esac
    [ -n "$BUILD_PATH" ] && require_token "$BUILD_PATH" "guest build path"
    [ -n "$GUEST_SRC" ] && require_token "$GUEST_SRC" "guest source dir"
    git -C "$GIT_ROOT" rev-parse --git-dir >/dev/null 2>&1 \
        || die "not a git repository: $REPO_ROOT"
}

# ---------------------------------------------------------------------------
# Source of truth. Names are read at the ref, not from the checked-out tree:
# the guest runs the ref, so the tile list must be the ref's.
# ---------------------------------------------------------------------------
ref_show() { git -C "$GIT_ROOT" show "$1:$2"; }

SHELL_DECLARED_TILES=()   # Main.qml approved branch, row order
LAUNCHER_DECLARED_TILES=() # WindowActivationState.cpp approvedDockNames()

read_shell_tiles() { # sha
    ref_show "$1" prototype/classic/Main.qml | awk '
        /readonly property var approvedDockCandidates: *\[/ { inblock = 1; next }
        !inblock { next }
        /^[ \t]*\]/ { exit }
        {
            if (match($0, /title: *"[A-Za-z]+"/)) {
                name = substr($0, RSTART, RLENGTH)
                sub(/^title: *"/, "", name)
                sub(/"$/, "", name)
                print name
            }
        }'
}

read_launcher_tiles() { # sha
    ref_show "$1" prototype/classic/WindowActivationState.cpp | awk '
        /QStringList approvedDockNames\(\)/ { inside = 1 }
        inside && /^}/ { exit }
        inside {
            while (match($0, /QStringLiteral\("[A-Za-z]+"\)/)) {
                name = substr($0, RSTART, RLENGTH)
                sub(/^QStringLiteral\("/, "", name)
                sub(/"\)$/, "", name)
                print name
                $0 = substr($0, RSTART + RLENGTH)
            }
        }'
}

# tile -> candidate desktop ids, from the compiled allowlist. Used to name the
# artifact when a tile refuses: an absent entry is the missing thing, a broken
# one names the binary that is not there.
read_candidates() { # sha
    ref_show "$1" prototype/classic/SystemAppLauncher.cpp | awk '
        match($0, /\{QStringLiteral\("[A-Za-z]+"\), *\{/) {
            s = substr($0, RSTART, RLENGTH)
            sub(/^\{QStringLiteral\("/, "", s)
            sub(/"\), *\{$/, "", s)
            current = s
            next
        }
        current != "" {
            if (match($0, /QStringLiteral\("[A-Za-z0-9._+-]+\.desktop"\)/)) {
                id = substr($0, RSTART, RLENGTH)
                sub(/^QStringLiteral\("/, "", id)
                sub(/"\)$/, "", id)
                print current "\t" id
            }
            if ($0 ~ /}}/) current = ""
        }'
}

load_tile_list() { # sha
    local shell_list launcher_list
    shell_list=$(read_shell_tiles "$1") \
        || die "cannot read prototype/classic/Main.qml at $1"
    launcher_list=$(read_launcher_tiles "$1") \
        || die "cannot read prototype/classic/WindowActivationState.cpp at $1"
    [ -n "$shell_list" ] || die "Main.qml at $1 declares no approved dock tiles"
    [ -n "$launcher_list" ] || die "WindowActivationState.cpp at $1 declares no approved names"
    if [ "$shell_list" != "$launcher_list" ]; then
        die "tile declarations disagree at ${1:0:12}: Main.qml=$(printf '%s' "$shell_list" | tr '\n' ',') compiled=$(printf '%s' "$launcher_list" | tr '\n' ',')"
    fi
    mapfile -t SHELL_DECLARED_TILES <<<"$shell_list"
    mapfile -t LAUNCHER_DECLARED_TILES <<<"$launcher_list"
}

tile_list_csv() {
    local out="" t
    for t in "${SHELL_DECLARED_TILES[@]}"; do
        out=${out:+$out,}$t
    done
    printf '%s' "$out"
}

# ---------------------------------------------------------------------------
# SSH. One shape, one place, no nested quotes: scripts are piped on stdin and
# arguments are validated tokens.
# ---------------------------------------------------------------------------
remote() { # remote-command-string
    ssh -i "$SSH_KEY" -p "$SSH_PORT" -T \
        -o BatchMode=yes -o StrictHostKeyChecking=accept-new \
        -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
        -o LogLevel=ERROR "$SSH_TARGET" "$1"
}

run_guest_script() { # script-file arg...
    local script=$1
    shift
    local args="$*" a
    for a in "$@"; do is_safe_token "$a" || die "unsafe guest argument (allowed: A-Z a-z 0-9 . _ / @ : + , = -): $a"; done
    # shellcheck disable=SC2086
    ssh -i "$SSH_KEY" -p "$SSH_PORT" -T \
        -o BatchMode=yes -o StrictHostKeyChecking=accept-new \
        -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
        -o LogLevel=ERROR "$SSH_TARGET" "bash -s -- $args" <"$script"
}

WORK=$(mktemp -d "${TMPDIR:-/tmp}/click-acceptance.XXXXXX") || die "cannot create scratch dir"
cleanup() {
    local rc=$?
    rm -rf -- "$WORK" 2>/dev/null || true
    return "$rc"
}
trap cleanup EXIT

# ---------------------------------------------------------------------------
# Guest-side programs. All X work happens in the guest; the host stays a
# driver and owns the verdict.
# ---------------------------------------------------------------------------
write_round_script() {
    cat >"$WORK/round.sh" <<'GUEST_ROUND'
#!/usr/bin/env bash
# Uploaded by tools/qa/click_acceptance.sh through `bash -s`; never written to
# the guest filesystem. Reads the live AT-SPI tree for the tile centres, clicks
# each tile in row order, and writes one raw row per tile.
set -uo pipefail
OUT=$1
LOG=$2
EXPECTED=$3
POLLS=$4
SLEEP=$5

export DISPLAY=:0
export XDG_RUNTIME_DIR=/run/user/1000
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export XDG_DATA_DIRS=/usr/share/plasma:/usr/local/share:/usr/share:/var/lib/snapd/desktop
export XDG_CURRENT_DESKTOP=KDE
export XDG_SESSION_TYPE=x11
export QT_QPA_PLATFORM=xcb

say() { printf '%s\n' "$*"; }
err() { printf 'GUEST_ERROR: %s\n' "$*" >&2; }
need() { command -v "$1" >/dev/null 2>&1 || { err "missing_tool=$1"; exit 3; }; }
for tool in xdotool wmctrl xprop xwd convert python3; do need "$tool"; done

mkdir -p "$OUT" || { err "cannot_create=$OUT"; exit 3; }

# A tile the product withheld cannot be clicked: the dock does not draw it. The
# product states the launcher's reason at startup and that line is the only
# accepted explanation. A declared tile missing without one is still a hard
# failure of the shell, so the expected set is reduced only by names the log
# explains, never by names that merely failed to appear.
WITHHELD_TSV="$OUT/withheld.tsv"
: >"$WITHHELD_TSV"
EXPECTED_OFFERED="$EXPECTED"
if [ -r "$LOG" ]; then
    while read -r _ name reason; do
        [ -n "$name" ] || continue
        case ",$EXPECTED," in
            *",$name,"*) ;;
            *) err "withheld_tile_not_declared=$name"; exit 4 ;;
        esac
        printf '%s\t%s\n' "$name" "$reason" >>"$WITHHELD_TSV"
        EXPECTED_OFFERED=$(printf '%s' ",$EXPECTED_OFFERED," \
            | sed "s/,$name,/,/; s/^,//; s/,$//")
    done < <(grep -a '^CANOPY_DOCK_TILE_WITHHELD ' "$LOG" || true)
fi
if [ -s "$WITHHELD_TSV" ]; then
    say "WITHHELD $(cut -f1 "$WITHHELD_TSV" | paste -sd, -)"
fi

# The shell's real top-level window: the accessibility name also matches a 1x1
# helper, so accept only a window bigger than 100px owned by the shell's pid.
pick_window() {
    local id w h pid
    for id in $(xdotool search --onlyvisible --name "Canopy Classic" 2>/dev/null); do
        w=$(xdotool getwindowgeometry --shell "$id" 2>/dev/null | sed -n 's/^WIDTH=//p')
        h=$(xdotool getwindowgeometry --shell "$id" 2>/dev/null | sed -n 's/^HEIGHT=//p')
        pid=$(xdotool getwindowpid "$id" 2>/dev/null || echo 0)
        case "$w" in ''|*[!0-9]*) continue ;; esac
        case "$h" in ''|*[!0-9]*) continue ;; esac
        [ "$w" -ge 100 ] && [ "$h" -ge 100 ] || continue
        case " $(pgrep -x canopy-classic- | tr '\n' ' ') " in
            *" $pid "*) printf '%s' "$id"; return 0 ;;
        esac
    done
    return 1
}

WID=$(pick_window) || { err "no_window=Canopy Classic"; exit 3; }
say "WINDOW id=$WID"
xdotool getwindowgeometry --shell "$WID" 2>/dev/null | sed 's/^/WINDOW_GEOMETRY /'

# Centres from the live tree. The expected set is the tree ref's declaration;
# a missing or extra tile means the running shell is not that ref, so stop.
python3 - "$OUT/tiles.json" "$OUT/tiles.tsv" "$EXPECTED_OFFERED" <<'PY'
import json
import sys

import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi

json_path, tsv_path, expected_arg = sys.argv[1], sys.argv[2], sys.argv[3]
expected = [t for t in expected_arg.split(',') if t]
expected_set = set(expected)


def showing(node):
    try:
        state = node.get_state_set()
    except Exception:
        return False
    try:
        return (state.contains(Atspi.StateType.SHOWING)
                and state.contains(Atspi.StateType.VISIBLE))
    except Exception:
        return False


desktop = Atspi.get_desktop(0)
candidates = []
for app_index in range(desktop.get_child_count()):
    try:
        app = desktop.get_child_at_index(app_index)
        app_name = app.get_name() or ''
    except Exception:
        continue
    if 'canopy' not in app_name.lower():
        continue
    stack = [(app, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > 20:
            continue
        try:
            role = node.get_role_name()
            name = node.get_name() or ''
        except Exception:
            continue
        # DockTile exposes Accessible.name: iconName (DockTile.qml), so a dock
        # tile is the button whose name is exactly one of the declared labels.
        # The old probe looked for "<Tile> preview", a name no DockTile has;
        # other controls that do end in " preview" (the Files panel's Close
        # button) are recorded but are not dock tiles and are never clicked.
        if role == 'button' and name in expected_set:
            try:
                ext = node.get_extents(Atspi.CoordType.SCREEN)
                geometry = [ext.x, ext.y, ext.width, ext.height]
            except Exception:
                geometry = [0, 0, 0, 0]
            candidates.append({'tile': name, 'extents': geometry,
                               'showing': showing(node)})
        try:
            count = node.get_child_count()
        except Exception:
            continue
        for index in range(min(count, 200)):
            try:
                child = node.get_child_at_index(index)
            except Exception:
                continue
            if child is not None:
                stack.append((child, depth + 1))

chosen = {}
for candidate in candidates:
    x, y, width, height = candidate['extents']
    if width <= 0 or height <= 0 or not candidate['showing']:
        continue
    if candidate['tile'] in chosen:
        continue          # the first live box wins; duplicates are recorded
    chosen[candidate['tile']] = {
        'x': x, 'y': y, 'w': width, 'h': height,
        'cx': x + width // 2, 'cy': y + height // 2,
    }

with open(json_path, 'w') as handle:
    json.dump({'tiles': chosen, 'candidates': candidates}, handle, indent=1)

missing = [tile for tile in expected if tile not in chosen]
# Other controls also end in " preview" (the Files panel's Close button is
# named "Close Files preview"). They are recorded for the reader but are not
# dock tiles and are never clicked.
others = sorted(tile for tile in chosen if tile not in expected)
if missing:
    print('MISSING=' + ','.join(missing))
    sys.exit(4)
if others:
    print('OTHER_PREVIEW_BUTTONS=' + ','.join(others))

with open(tsv_path, 'w') as handle:
    handle.write('tile\tx\ty\tw\th\tcx\tcy\n')
    for tile in expected:
        row = chosen[tile]
        handle.write('%s\t%d\t%d\t%d\t%d\t%d\t%d\n' % (
            tile, row['x'], row['y'], row['w'], row['h'], row['cx'], row['cy']))
print('TILES=' + ','.join(expected))
PY
derive_rc=$?
[ "$derive_rc" -eq 0 ] || exit "$derive_rc"
[ -s "$OUT/tiles.tsv" ] || { err "tiles_tsv_empty"; exit 3; }

clean() { printf '%s' "$1" | tr '\t\n' '  ' | sed 's/[[:space:]]*$//'; }

: >"$OUT/round.tsv"
printf 'tile\tline\treported_window\ttitle\twm_class\tscreenshot\tslice\n' >>"$OUT/round.tsv"
wmctrl -l >"$OUT/windows-before.txt" 2>/dev/null

index=0
while IFS=$'\t' read -r tile x y w h cx cy; do
    [ "$tile" = "tile" ] && continue
    index=$((index + 1))
    num=$(printf '%02d' "$index")

    # Bring the shell back and put the dock pointer back where it belongs: a
    # launch may have raised a foreign window over the dock.
    xdotool windowactivate --sync "$WID" >/dev/null 2>&1 || true
    xdotool windowraise "$WID" >/dev/null 2>&1 || true
    xdotool key --clearmodifiers Escape >/dev/null 2>&1 || true
    sleep 0.3
    xdotool mousemove --sync "$cx" "$cy" >/dev/null 2>&1 || true
    sleep 0.15
    under=$(xdotool getmouselocation --shell 2>/dev/null | sed -n 's/^WINDOW=//p')
    if [ "$under" != "$WID" ]; then
        say "POINTER_MISMATCH tile=$tile at=$cx,$cy under=${under:-none}"
    fi

    before=$(wmctrl -l 2>/dev/null | awk '{print $1}' | sort)
    start=$(stat -c %s "$LOG" 2>/dev/null || echo 0)
    xdotool click 1 >/dev/null 2>&1 || { err "click_failed tile=$tile at=$cx,$cy"; exit 3; }
    say "CLICK tile=$tile centre=$cx,$cy"

    line=""
    polls=0
    while [ "$polls" -lt "$POLLS" ]; do
        sleep "$SLEEP"
        polls=$((polls + 1))
        line=$(tail -c +"$((start + 1))" "$LOG" 2>/dev/null \
            | grep -a "^CANOPY_DOCK_ACTIVATED \"$tile\" " | head -1)
        [ -n "$line" ] && break
    done

    reported="-"
    case "$line" in
        *" launched"*)
            reported=$(printf '%s' "$line" \
                | sed -n 's/.* launch_window=[a-z]* window=\([0-9][0-9]*\).*/\1/p')
            if [ -z "$reported" ]; then
                # A line without a resolved window: look for a NEW window.
                for _ in $(seq 1 30); do
                    now=$(wmctrl -l 2>/dev/null | awk '{print $1}' | sort)
                    reported=$(comm -13 <(printf '%s\n' "$before") \
                        <(printf '%s\n' "$now") | head -1)
                    [ -n "$reported" ] && break
                    sleep 1
                done
            fi
            ;;
        *" focused"*)
            reported=$(tail -c +"$((start + 1))" "$LOG" 2>/dev/null \
                | grep -a "^CANOPY_DOCK_FOCUS_RAISE_REQUESTED \"$tile\" " \
                | head -1 | sed 's/.* //')
            ;;
    esac
    [ -n "$reported" ] || reported="-"

    title="-"
    klass="-"
    if [ "$reported" != "-" ]; then
        title=$(xprop -id "$reported" _NET_WM_NAME 2>/dev/null \
            | sed -n 's/^_NET_WM_NAME(UTF8_STRING) = "\(.*\)"$/\1/p')
        [ -n "$title" ] || title=$(xprop -id "$reported" WM_NAME 2>/dev/null \
            | sed -n 's/^WM_NAME(STRING) = "\(.*\)"$/\1/p')
        klass=$(xprop -id "$reported" WM_CLASS 2>/dev/null \
            | sed 's/^WM_CLASS(STRING) = //; s/"//g')
        [ -n "$title" ] || title="-"
        [ -n "$klass" ] || klass="-"
    fi

    sleep 1
    shot="$OUT/tile-$num-$tile.png"
    if xwd -root -silent -out "$OUT/.shot.xwd" 2>/dev/null; then
        convert "xwd:$OUT/.shot.xwd" "$shot" 2>/dev/null || say "SCREENSHOT_FAIL tile=$tile"
        rm -f "$OUT/.shot.xwd"
    else
        say "SCREENSHOT_FAIL tile=$tile"
    fi

    slice="$OUT/slice-$num-$tile.log"
    tail -c +"$((start + 1))" "$LOG" >"$slice" 2>/dev/null || : >"$slice"

    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
        "$tile" "$(clean "${line:-}")" "$reported" "$(clean "$title")" \
        "$(clean "$klass")" "$shot" "$slice" >>"$OUT/round.tsv"
done <"$OUT/tiles.tsv"

wmctrl -l >"$OUT/windows-after.txt" 2>/dev/null
say "ROUND_DONE tiles=$index withheld=$(wc -l <"$WITHHELD_TSV")"
exit 0
GUEST_ROUND
}

write_probe_script() {
    cat >"$WORK/probe.sh" <<'GUEST_PROBE'
#!/usr/bin/env bash
# Candidate desktop entries, resolved the way the shell resolves them: under
# XDG_DATA_DIRS (plus the user's own share dir). Prints
#   tile<TAB>desktop-id<TAB>present|absent|broken<TAB>exec
# so a refusal can name the artifact instead of saying "not available".
set -uo pipefail
export XDG_DATA_DIRS=/usr/share/plasma:/usr/local/share:/usr/share:/var/lib/snapd/desktop
for spec in "$@"; do
    tile=${spec%%=*}
    ids=${spec#*=}
    [ -n "$ids" ] || continue
    IFS=',' read -r -a list <<<"$ids"
    for id in "${list[@]}"; do
        path=""
        for dir in ${XDG_DATA_DIRS//:/ } "${XDG_DATA_HOME:-$HOME/.local/share}"; do
            if [ -r "$dir/applications/$id" ]; then
                path="$dir/applications/$id"
                break
            fi
        done
        if [ -z "$path" ]; then
            printf '%s\t%s\tabsent\t-\n' "$tile" "$id"
            continue
        fi
        exec_line=$(sed -n 's/^Exec=//p' "$path" | head -1)
        exe=${exec_line%% *}
        exe=${exe#\"}
        exe=${exe%\"}
        if [ -n "$exe" ] && command -v "$exe" >/dev/null 2>&1; then
            printf '%s\t%s\tpresent\t%s\n' "$tile" "$id" "$exe"
        else
            printf '%s\t%s\tbroken\t%s\n' "$tile" "$id" "${exe:--}"
        fi
    done
done
GUEST_PROBE
}

write_build_script() {
    cat >"$WORK/build.sh" <<'GUEST_BUILD'
#!/usr/bin/env bash
# Configure and build the Classic spike in the guest, one job at a time.
# Every failure names the step and the artifact it did not produce.
set -uo pipefail
SRC=$1
BIN_REL=$2
TARGET=$3

for tool in cmake ninja git tar; do
    command -v "$tool" >/dev/null 2>&1 || { echo "MISSING_TOOL=$tool" >&2; exit 4; }
done

cd "$SRC" || { echo "SRC_MISSING=$SRC" >&2; exit 4; }
[ -d prototype/classic ] || { echo "SRC_INCOMPLETE=$SRC/prototype/classic" >&2; exit 4; }

cmake -S prototype/classic -B prototype/classic/build -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DCANOPY_RUST_LAUNCH=OFF \
    >"$SRC/configure.log" 2>&1
rc=$?
if [ "$rc" -ne 0 ] \
    && grep -q "Configure once more with -DCANOPY_RUST_LAUNCH=OFF" "$SRC/configure.log"; then
    # A fresh build tree drops an explicit OFF exactly once, to establish the
    # tree's ON-default marker; the second configure honours it (the two-pass
    # contract documented in prototype/classic/CMakeLists.txt). The first pass
    # fails only on the cargo probe that this OFF avoids, so retry after the
    # marker is written; anything else stays a real failure below.
    cmake -S prototype/classic -B prototype/classic/build -G Ninja \
        -DCMAKE_BUILD_TYPE=Release -DCANOPY_RUST_LAUNCH=OFF \
        >>"$SRC/configure.log" 2>&1
    rc=$?
fi
echo "CONFIGURE_EXIT=$rc"
[ "$rc" -eq 0 ] || { echo "CONFIGURE_FAILED log=$SRC/configure.log" >&2; exit 4; }

cmake --build prototype/classic/build -j1 --target "$TARGET" >"$SRC/build.log" 2>&1
rc=$?
echo "BUILD_EXIT=$rc"
[ "$rc" -eq 0 ] || { echo "BUILD_FAILED artifact=$BIN_REL log=$SRC/build.log" >&2; exit 4; }

if [ ! -x "$BIN_REL" ]; then
    echo "ARTIFACT_MISSING=$BIN_REL" >&2
    exit 4
fi
echo "ARTIFACT=$BIN_REL"
echo "ARTIFACT_SHA256=$(sha256sum "$BIN_REL" | awk '{print $1}')"
echo "ARTIFACT_BYTES=$(stat -c %s "$BIN_REL")"
GUEST_BUILD
}

write_launch_script() {
    cat >"$WORK/launch.sh" <<'GUEST_LAUNCH'
#!/usr/bin/env bash
# Stop the shell by exact comm, one pid at a time (never pkill -f: this script
# arrives on the ssh command line and -f would match itself), then start the
# artifact under test the documented way.
set -uo pipefail
ROOT=$1
BIN=$2
ART=$3
LOG=$4
KEEP=$5

export DISPLAY=:0
export XDG_RUNTIME_DIR=/run/user/1000
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export XDG_DATA_DIRS=/usr/share/plasma:/usr/local/share:/usr/share:/var/lib/snapd/desktop
export XDG_CURRENT_DESKTOP=KDE
export XDG_SESSION_TYPE=x11
export QT_QUICK_BACKEND=software
export LIBGL_ALWAYS_SOFTWARE=1

if [ "$KEEP" = "1" ]; then
    echo "KEEP_SHELL=1"
    exit 0
fi

# A KDE distro-release notifier popup appears at the dock's own band and eats
# the first click. It is a session extra, not part of the shell under test.
# Stop it by exact comm (comm truncates at 15 characters); never pkill -f,
# because this script arrives on the ssh command line and -f would match it.
for pid in $(pgrep -x distro-release- 2>/dev/null); do
    kill "$pid" 2>/dev/null || true
done

for pid in $(pgrep -x canopy-classic- 2>/dev/null); do
    kill "$pid" 2>/dev/null || true
done
for _ in $(seq 1 20); do
    pgrep -x canopy-classic- >/dev/null 2>&1 || break
    sleep 0.5
done
for pid in $(pgrep -x canopy-classic- 2>/dev/null); do
    kill -9 "$pid" 2>/dev/null || true
done
sleep 0.5

cd "$ROOT" || { echo "ROOT_MISSING=$ROOT" >&2; exit 4; }
: >"$LOG"
setsid nohup env DISPLAY=:0 \
    XDG_RUNTIME_DIR=/run/user/1000 \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
    XDG_DATA_DIRS=/usr/share/plasma:/usr/local/share:/usr/share:/var/lib/snapd/desktop \
    XDG_CURRENT_DESKTOP=KDE XDG_SESSION_TYPE=x11 \
    QT_QUICK_BACKEND=software LIBGL_ALWAYS_SOFTWARE=1 \
    "$BIN" --approved-art-dir "$ART" --dock-clean-edges-review --enable-system-apps \
    >>"$LOG" 2>&1 </dev/null &
echo "LAUNCHED pid=$! log=$LOG"

for _ in $(seq 1 120); do
    sleep 1
    if pgrep -x canopy-classic- >/dev/null 2>&1; then
        if xdotool search --onlyvisible --name "Canopy Classic" >/dev/null 2>&1; then
            echo "WINDOW_READY=1"
            exit 0
        fi
    fi
done
echo "WINDOW_READY=0"
tail -n 20 "$LOG" 2>/dev/null
exit 4
GUEST_LAUNCH
}

# ---------------------------------------------------------------------------
# Plan and build.
# ---------------------------------------------------------------------------
SHA=""
short_sha() { printf '%s' "${SHA:0:12}"; }

resolve_ref() {
    SHA=$(git -C "$GIT_ROOT" rev-parse --verify "${TREE_REF}^{commit}" 2>/dev/null) \
        || die "unknown tree ref: $TREE_REF"
    case "$SHA" in
        [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]*) ;;
        *) die "tree ref did not resolve to a commit: $TREE_REF" ;;
    esac
}

TILE_SPECS=()   # "Tile=id,id"

load_candidates() { # sha
    local line tile ids
    local -A by_tile=()
    while IFS=$'\t' read -r tile ids; do
        [ -n "$tile" ] || continue
        by_tile[$tile]=${by_tile[$tile]:+${by_tile[$tile]},}$ids
    done < <(read_candidates "$1")
    TILE_SPECS=()
    for tile in "${SHELL_DECLARED_TILES[@]}"; do
        # `Tile=id,id` — `|` would be a pipe in the remote command string, so
        # the separator is `=`, which is validated as an ordinary token byte.
        TILE_SPECS+=("$tile=${by_tile[$tile]:-}")
    done
}

print_plan() {
    say "PLAN ref=$TREE_REF commit=$SHA"
    say "PLAN tiles=${#SHELL_DECLARED_TILES[@]} $(tile_list_csv)"
    say "PLAN source=Main.qml approved branch; compiled allowlist agrees"
    if [ -n "$BUILD_PATH" ]; then
        say "PLAN build=existing artifact $BUILD_PATH"
    elif [ -n "$GUEST_SRC" ]; then
        say "PLAN build=in place at $GUEST_SRC (cmake -G Ninja -j1)"
    else
        say "PLAN build=git archive $SHA -> guest, cmake -G Ninja -j1 --target canopy-classic-spike"
    fi
    say "PLAN ssh=$SSH_TARGET port=$SSH_PORT key=set"
    say "PLAN out=$OUT_DIR"
}

prepare_out_dir() {
    [ -n "$OUT_DIR" ] || die "missing --out-dir"
    [ ! -e "$OUT_DIR" ] || [ -d "$OUT_DIR" ] || die "output path is not a directory: $OUT_DIR"
    mkdir -p -- "$OUT_DIR" || die "cannot create output directory: $OUT_DIR"
    [ ! -e "$OUT_DIR/VERDICT" ] || die "output directory already holds a run (VERDICT): $OUT_DIR"
    RUN_LOG="$OUT_DIR/console.log"
    : >"$RUN_LOG"
}

sync_and_build() {
    local guest_root sync=0
    if [ -n "$BUILD_PATH" ]; then
        say "ARTIFACT check $BUILD_PATH"
        remote "test -x $BUILD_PATH" >/dev/null 2>&1 \
            || die "artifact missing in guest: $BUILD_PATH (canopy-classic-spike was not built or is not executable)"
        return 0
    fi

    if [ -n "$GUEST_SRC" ]; then
        guest_root=$GUEST_SRC
        say "SOURCE guest tree $guest_root (no sync)"
    else
        guest_root="/home/${SSH_TARGET%%@*}/canopy-click-accept-$(short_sha)"
        sync=1
    fi
    say "ARTIFACT build in $guest_root"

    if [ "$sync" -eq 1 ]; then
        remote "rm -rf $guest_root && mkdir -p $guest_root" >/dev/null \
            || die "cannot prepare guest source dir: $guest_root"
        git -C "$GIT_ROOT" archive --format=tar "$SHA" \
            | remote "tar -x -C $guest_root" >/dev/null 2>&1 \
            || die "sync failed: git archive $SHA | tar -x -C $guest_root"
        say "SOURCE synced $SHA -> $guest_root"
    fi

    local bin_rel="$guest_root/prototype/classic/build/canopy-classic-spike"
    local out rc
    set +e
    out=$(run_guest_script "$WORK/build.sh" "$guest_root" "$bin_rel" canopy-classic-spike 2>&1)
    rc=$?
    set -e
    printf '%s\n' "$out" | tee -a "$RUN_LOG" >/dev/null
    [ "$rc" -eq 0 ] || die "build failed (exit $rc): $(printf '%s' "$out" | tr '\n' ' ')"
    BUILD_PATH=$bin_rel
    say "ARTIFACT built $bin_rel"
}

approved_art_for() { # build-path -> approved art dir
    local root=${1%/prototype/classic/build/*}
    [ "$root" != "$1" ] || root=${1%/build/*}
    printf '%s/prototype/classic/assets/approved' "$root"
}

restart_shell() {
    local art out rc
    art=$(approved_art_for "$BUILD_PATH")
    remote "test -d $art" >/dev/null 2>&1 \
        || die "approved art dir missing in guest: $art (needed by --approved-art-dir)"
    local root=${BUILD_PATH%/prototype/classic/build/*}
    [ "$root" != "$BUILD_PATH" ] || root=${BUILD_PATH%/build/*}
    say "SHELL restart artifact=$BUILD_PATH art=$art keep=$KEEP_SHELL"
    set +e
    out=$(run_guest_script "$WORK/launch.sh" "$root" "$BUILD_PATH" "$art" \
        "/home/${SSH_TARGET%%@*}/canopy-launch.log" "$KEEP_SHELL" 2>&1)
    rc=$?
    set -e
    printf '%s\n' "$out" | tee -a "$RUN_LOG" | sed 's/^/SHELL /'
    [ "$rc" -eq 0 ] || die "shell did not come up (exit $rc): artifact=$BUILD_PATH"
}

probe_candidates() {
    local out rc
    set +e
    out=$(run_guest_script "$WORK/probe.sh" "${TILE_SPECS[@]}" 2>&1)
    rc=$?
    set -e
    [ "$rc" -eq 0 ] || say "WARN candidate probe failed (exit $rc)"
    printf '%s\n' "$out" >"$OUT_DIR/candidates.tsv"
}

# ---------------------------------------------------------------------------
# Verdict. The host owns the rule: the guest only reports what it saw.
# ---------------------------------------------------------------------------
candidate_summary() { # tile
    local tile=$1 line id state exe missing="" broken=""
    while IFS=$'\t' read -r t id state exe; do
        [ "$t" = "$tile" ] || continue
        case "$state" in
            absent) missing=${missing:+$missing,}$id ;;
            broken) broken=${broken:+$broken,}$id:$exe ;;
        esac
    done <"$OUT_DIR/candidates.tsv"
    printf '%s' "${missing}${broken:+${missing:+,}broken:$broken}"
}

classify_and_report() {
    local tsv=$OUT_DIR/round.tsv
    [ -s "$tsv" ] || die "guest wrote no rows: $tsv"

    local final=$OUT_DIR/click-acceptance.tsv
    printf 'tile\toutcome\treported_window\twindow_title\twm_class\tstatus\tdetail\tscreenshot\n' >"$final"

    local pass=0 fail=0 rows=0 withheld_count=0
    local failed_names=""
    local tile line reported title klass shot slice outcome status detail shot_local shot_name

    while IFS=$'\t' read -r tile line reported title klass shot slice; do
        [ "$tile" = "tile" ] && continue
        rows=$((rows + 1))
        shot_local=""
        shot_name="-"
        if [ -n "${shot:-}" ]; then
            shot_local=$OUT_DIR/$(basename "$shot")
            shot_name=$(basename "$shot")
        fi
        outcome="-"
        status=FAIL
        detail=""

        if [ -z "${line:-}" ] || [ "$line" = "-" ]; then
            detail="no_activation_line"
        else
            # The tile is always quoted field 2 and the outcome is always the
            # bare field after it, so the outcome is read, never guessed:
            #   CANOPY_DOCK_ACTIVATED "<tile>" <outcome> [detail ...]
            outcome=$(printf '%s' "$line" | awk '{print $3}')
            case "$outcome" in
                launched|focused)
                    if [ "${reported:-'-'}" = "-" ]; then
                        detail="${outcome}_reported_but_no_window"
                    elif [ "${title:-'-'}" = "-" ]; then
                        detail="reported_window_${reported}_has_no_title"
                    elif [ -z "$shot_local" ] || [ ! -s "$shot_local" ]; then
                        detail="window_ok_but_screenshot_missing"
                    else
                        status=PASS
                        detail="window=$reported"
                    fi
                    ;;
                preview)
                    if [ -n "$shot_local" ] && [ -s "$shot_local" ]; then
                        status=PASS
                        detail="in_window_preview"
                    else
                        detail="in_window_preview_but_screenshot_missing"
                    fi
                    ;;
                panel)
                    if [ -n "$shot_local" ] && [ -s "$shot_local" ]; then
                        status=PASS
                        detail="in_window_panel"
                    else
                        detail="in_window_panel_but_screenshot_missing"
                    fi
                    ;;
                refused:*)
                    local what
                    what=$(candidate_summary "$tile")
                    detail="$outcome missing=${what:-unknown_candidate}"
                    ;;
                *)
                    detail="outcome_not_in_vocabulary:$outcome"
                    ;;
            esac
        fi

        printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
            "$tile" "${outcome:--}" "${reported:--}" "${title:--}" \
            "${klass:--}" "$status" "$detail" "$shot_name" >>"$final"

        if [ "$status" = PASS ]; then
            pass=$((pass + 1))
        else
            fail=$((fail + 1))
            failed_names=${failed_names:+$failed_names,}$tile
        fi

        local target="reported ${outcome:--}"
        [ "${reported:--}" != "-" ] && target="$target window=$reported"
        say "TILE $tile -> $target -> title ${title:--} [${klass:--}] -> $status${detail:+ ($detail)}"
    done <"$tsv"

    # A declared tile the product withheld is a row, not a silence: it carries
    # the launcher's reason and counts as `withheld`, never as a pass. The
    # offered tiles are the ones the owner's rule is scored against, and the
    # verdict says both numbers so 7-of-7 cannot read as 8-of-8.
    #
    # The product's own log is pulled as evidence too: a withheld row is only
    # accepted when the shell printed that exact name and reason, and the
    # offered/declared totals it printed must match what this round measured.
    remote "cat /home/${SSH_TARGET%%@*}/canopy-launch.log" \
        >"$OUT_DIR/shell.log" 2>/dev/null || true
    if [ -s "$OUT_DIR/withheld.tsv" ]; then
        local w_tile w_reason
        while IFS=$'\t' read -r w_tile w_reason; do
            [ -n "$w_tile" ] || continue
            grep -q "^CANOPY_DOCK_TILE_WITHHELD $w_tile ${w_reason:-unknown}$" \
                "$OUT_DIR/shell.log" \
                || die "withheld tile $w_tile is not stated in the shell log"
            withheld_count=$((withheld_count + 1))
            printf '%s\t-\t-\t-\t-\tWITHHELD\twithheld:%s\t-\n' \
                "$w_tile" "${w_reason:-unknown}" >>"$final"
            say "TILE $w_tile -> withheld -> ${w_reason:-unknown} (reason stated by the shell)"
        done <"$OUT_DIR/withheld.tsv"
    fi

    [ $((rows + withheld_count)) -eq "${#SHELL_DECLARED_TILES[@]}" ] \
        || die "row count $((rows + withheld_count)) does not match ${#SHELL_DECLARED_TILES[@]} declared tiles (offered=$rows withheld=$withheld_count)"
    grep -q "^CANOPY_DOCK_TILES_OFFERED offered=$rows declared=${#SHELL_DECLARED_TILES[@]}$" \
        "$OUT_DIR/shell.log" \
        || die "shell log totals disagree with the round: shell=$(grep -m1 '^CANOPY_DOCK_TILES_OFFERED' "$OUT_DIR/shell.log") round=offered=$rows declared=${#SHELL_DECLARED_TILES[@]}"

    local verdict
    if [ "$fail" -eq 0 ]; then
        verdict="PASS offered=$rows pass=$pass fail=0 withheld=$withheld_count"
    else
        verdict="FAIL offered=$rows pass=$pass fail=$fail withheld=$withheld_count failed=$failed_names"
    fi
    say "VERDICT: $verdict"
    {
        printf '%s\n' "$verdict"
        printf 'commit=%s\n' "$SHA"
        printf 'artifact=%s sha256=%s\n' "$BUILD_PATH" "${ARTIFACT_SHA256:-unknown}"
        printf 'tile\toutcome\treported_window\twindow_title\tstatus\tdetail\n'
        tail -n +2 "$final" | awk -F'\t' '{printf "%s\t%s\t%s\t%s\t%s\t%s\n", $1,$2,$3,$4,$6,$7}'
    } >"$OUT_DIR/VERDICT"

    if [ "$fail" -eq 0 ]; then return 0; fi
    return 1
}

pull_evidence() {
    local guest_out=$1
    say "EVIDENCE pull $guest_out -> $OUT_DIR"
    remote "tar -C $guest_out -cf - ." >"$WORK/evidence.tar" 2>/dev/null \
        || die "cannot read guest evidence dir: $guest_out"
    tar -C "$OUT_DIR" -xmf "$WORK/evidence.tar" || die "cannot extract evidence into $OUT_DIR"
}

# ---------------------------------------------------------------------------
# Main.
# ---------------------------------------------------------------------------
main() {
    parse_args "$@"
    validate_settings
    resolve_ref
    load_tile_list "$SHA"
    load_candidates "$SHA"

    if [ "$DRY_RUN" -eq 1 ]; then
        print_plan
        say "DRY_RUN no ssh, no build, no click"
        exit 0
    fi

    prepare_out_dir
    print_plan
    printf '%s\n' "commit=$SHA" "ref=$TREE_REF" "tiles=$(tile_list_csv)" >"$OUT_DIR/plan.txt"

    write_round_script
    write_probe_script
    write_build_script
    write_launch_script

    remote "true" >/dev/null 2>&1 || die "guest unreachable: $SSH_TARGET port $SSH_PORT"

    sync_and_build
    # Record the binary identity from the guest, whichever path produced it.
    ARTIFACT_SHA256=$(remote "sha256sum $BUILD_PATH 2>/dev/null | awk '{print \$1}'" 2>/dev/null || true)
    say "ARTIFACT $BUILD_PATH sha256=${ARTIFACT_SHA256:-unknown}"

    restart_shell
    probe_candidates

    local guest_out="/home/${SSH_TARGET%%@*}/click-acceptance-$(short_sha)"
    remote "rm -rf $guest_out && mkdir -p $guest_out" >/dev/null \
        || die "cannot create guest evidence dir: $guest_out"

    local rc=0
    set +e
    run_guest_script "$WORK/round.sh" "$guest_out" \
        "/home/${SSH_TARGET%%@*}/canopy-launch.log" "$(tile_list_csv)" \
        "$LINE_POLLS" "$POLL_SLEEP" 2>&1 | tee -a "$RUN_LOG"
    rc=${PIPESTATUS[0]}
    set -e
    case "$rc" in
        0) ;;
        4) die "the running shell does not render a tile the ref declares: $(grep -a '^MISSING=' "$RUN_LOG" | tail -1)";;
        *) die "guest round aborted (exit $rc); see $OUT_DIR/console.log";;
    esac

    pull_evidence "$guest_out"
    remote "rm -rf $guest_out" >/dev/null 2>&1 || true

    local verdict_rc=0
    classify_and_report || verdict_rc=$?
    return "$verdict_rc"
}

main "$@"
