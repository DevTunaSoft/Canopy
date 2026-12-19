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
#   --verify                 re-hash every screenshot named in the manifest,
#                            and compare the manifest's capture_script_sha256
#                            with this script; a manifest from another harness
#                            (or one with no digest at all) fails by name
#   --manifest PATH          manifest to verify (default: OUT_DIR/manifest.json)
#
# Check the harness itself (no guest, no VM, no SSH):
#   --self-check             exercise the guest dispatcher and the menu-button
#                            coordinate derivation against a stub window
#
# Exit codes: 0 all states captured or verified, 2 configuration/guest failure.

set -euo pipefail

PROG=acceptance
die() { printf '%s: error: %s\n' "$PROG" "$*" >&2; exit 2; }
warn() { printf '%s: warning: %s\n' "$PROG" "$*" >&2; }

usage() {
    sed -n '3,35p' "$0" | sed 's/^# \{0,1\}//'
}

# ---------------------------------------------------------------------------
# Embedded guest helper: uploaded once, invoked over SSH for each action.
# Kept in a function so --self-check can generate and run it with no guest.
# ---------------------------------------------------------------------------
write_guest_helper() { # destination path
    cat > "$1" <<'GUEST_HELPER'
#!/usr/bin/env bash
set -uo pipefail
: "${DISPLAY:?DISPLAY is required}" "${XDG_RUNTIME_DIR:?XDG_RUNTIME_DIR is required}"
export QT_QPA_PLATFORM=xcb
LOCK_NAME=canopy-classic-spike.lock
say() { printf '%s\n' "$*"; }
fail() { printf 'GUEST_ERROR: %s\n' "$*" >&2; exit 1; }

# The dispatch table is derived from the cmd_* functions that exist, so a new
# verb cannot be added without becoming reachable. Verb names are the function
# names with underscores turned into dashes.
verb_list() {
    declare -F | awk '{print $3}' | sed -n 's/^cmd_//p' | tr '_' '-' | sort
}
guest_usage() {
    printf 'usage: %s <verb> [args...]\n' "$(basename "$0")"
    printf 'verbs: %s\n' "$(verb_list | tr '\n' ' ')"
}

# True when this guest can read the window's accessibility tree. The menu
# states depend on it; they fail by name when it is missing, never by guessing.
measure_available() {
    command -v python3 >/dev/null 2>&1 || return 1
    python3 -c 'import pyatspi' >/dev/null 2>&1 && return 0
    python3 -c 'import gi; gi.require_version("Atspi", "2.0")' >/dev/null 2>&1 && return 0
    return 1
}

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
    if measure_available; then
        say "PREFLIGHT_OK MEASURE=atspi"
    else
        say "PREFLIGHT_OK MEASURE=unavailable (menu states will fail by name)"
    fi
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
    [ -r "$f" ] || { say "INHIBIT=absent"; return 0; }
    p=$(cat "$f")
    [ -n "$p" ] && kill "$p" 2>/dev/null || true
    rm -f "$f"
    say "INHIBIT_STOPPED=$p"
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
    # The accessibility bridge must be on from the first frame or the menu
    # buttons have no extents to measure later.
    if [ "$flag" = yes ]; then
        QT_QPA_PLATFORM=xcb QT_ACCESSIBILITY=1 QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 \
            setsid -f "$bin" --enable-system-apps >"$log" 2>&1 </dev/null
    else
        QT_QPA_PLATFORM=xcb QT_ACCESSIBILITY=1 QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 \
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
    say "ACTIVATED=$1"
}

cmd_key() { # window keys
    xdotool windowactivate --sync "$1" || fail "cannot activate window $1"
    sleep 0.3
    xdotool key --clearmodifiers "$2" || fail "xdotool key $2 failed"
    say "KEY=$2"
}

cmd_click() { # window x y
    xdotool windowactivate --sync "$1" || fail "cannot activate window $1"
    sleep 0.3
    xdotool mousemove --window "$1" "$2" "$3" || fail "cannot move pointer in $1"
    sleep 0.2
    xdotool click 1 || fail "click failed in window $1"
    say "CLICKED=$2,$3 window=$1"
}

# Absolute screen click, used with a rectangle measured on screen. Keeping the
# two spaces separate means a measured AT-SPI rect never needs a frame offset.
cmd_click_at() { # x y
    local x=$1 y=$2
    case "$x" in ''|*[!0-9-]*) fail "invalid click target: x=$x" ;; esac
    case "$y" in ''|*[!0-9-]*) fail "invalid click target: y=$y" ;; esac
    xdotool mousemove --sync "$x" "$y" || fail "cannot move pointer to $x,$y"
    sleep 0.2
    xdotool click 1 || fail "click failed at $x,$y"
    say "CLICKED=$x,$y source=measured"
}

cmd_move() { # window x y
    xdotool windowactivate --sync "$1" || fail "cannot activate window $1"
    sleep 0.2
    xdotool mousemove --window "$1" "$2" "$3" || fail "cannot move pointer in $1"
    say "MOVED=$2,$3 window=$1"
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

# ---------------------------------------------------------------------------
# Menu-button measurement. The six top-bar buttons carry the QML accessible
# names "<File> menu" ... "<Help> menu" (Main.qml). Reading their extents from
# the window's own accessibility tree is the only honest source of pixel
# targets: xdotool can see the X window, not the QML items inside it. Output is
# one MENU_BUTTON line per button in absolute screen pixels, which is the same
# space `xdotool mousemove --sync X Y` clicks in, so no frame offset is needed.
# ---------------------------------------------------------------------------
read -r -d '' MEASURE_PY <<'MEASURE_PY' || true
import sys

LABELS = ("File", "Edit", "View", "Go", "Window", "Help")
WANT = {label + " menu": label for label in LABELS}


def collect(root, children, name, extents):
    found, stack = [], [root]
    while stack:
        node = stack.pop()
        try:
            label = WANT.get((name(node) or "").strip())
        except Exception:
            label = None
        if label:
            try:
                box = extents(node)
            except Exception:
                box = None
            if box and box[2] > 0 and box[3] > 0:
                found.append((label, box))
        try:
            stack.extend(list(children(node)))
        except Exception:
            pass
    return found


def emit(found):
    seen = set()
    for label, (x, y, w, h) in sorted(found, key=lambda item: item[1][0]):
        key = (label, x, y, w, h)
        if key in seen:
            continue
        seen.add(key)
        print("MENU_BUTTON name=%s x=%d y=%d w=%d h=%d" % (label, x, y, w, h))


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

cmd_measure_menu() { # window
    local win=$1 out
    measure_available || fail "reason=measure_unavailable detail=no_atspi_client"
    xdotool getwindowgeometry --shell "$win" >/dev/null 2>&1 \
        || fail "reason=window_geometry_unreadable window=$win"
    out=$(python3 -c "$MEASURE_PY" 2>&1) \
        || fail "reason=measure_unavailable detail=$(printf '%s' "$out" | tr '\n' ' ')"
    printf '%s\n' "$out"
    printf '%s\n' "$out" | grep -q '^MENU_BUTTON ' \
        || fail "reason=no_menu_buttons_measured window=$win"
}

# Test-only verbs. They are unreachable unless CANOPY_HELPER_SELFTEST=1, so a
# production run cannot call them, but --self-check can prove the dispatcher
# fails a verb that reports success with no output.
cmd_selftest_ok() { say "SELFTEST_OK"; }
cmd_selftest_empty() { return 0; }

# ---------------------------------------------------------------------------
# Dispatcher. Without this the helper defined cmd_* and exited 0 with no
# output for every action. Non-negotiables: an unknown verb exits 2 and names
# itself, and no verb may exit 0 without printing something.
# ---------------------------------------------------------------------------
dispatch() {
    local verb=${1:-} fn out status=0
    [ $# -gt 0 ] && shift
    case "$verb" in
        -h|--help|help) guest_usage; exit 0 ;;
        '') guest_usage >&2; exit 2 ;;
        --verbs|verbs) verb_list; exit 0 ;;
        selftest-ok|selftest-empty)
            [ "${CANOPY_HELPER_SELFTEST:-0}" = 1 ] \
                || { printf 'GUEST_ERROR: unknown verb: %s\n' "$verb" >&2; exit 2; } ;;
    esac
    fn="cmd_${verb//-/_}"
    if ! declare -F "$fn" >/dev/null 2>&1; then
        printf 'GUEST_ERROR: unknown verb: %s\n' "$verb" >&2
        printf 'known verbs: %s\n' "$(verb_list | tr '\n' ' ')" >&2
        exit 2
    fi
    out=$(mktemp "${TMPDIR:-/tmp}/canopy-verb.XXXXXX") \
        || { printf 'GUEST_ERROR: cannot create a temporary file\n' >&2; exit 1; }
    "$fn" "$@" >"$out"
    status=$?
    if [ "$status" -ne 0 ]; then
        cat "$out" >&2
        rm -f "$out"
        exit "$status"
    fi
    if ! grep -q '[^[:space:]]' "$out"; then
        rm -f "$out"
        printf 'GUEST_ERROR: verb %s returned success with empty output\n' "$verb" >&2
        exit 1
    fi
    cat "$out"
    rm -f "$out"
}

dispatch "$@"

GUEST_HELPER
    chmod 700 "$1"
}

# ---------------------------------------------------------------------------
# --self-check: proves the two things this harness got wrong, with no guest.
#  1. the dispatcher runs a verb, rejects an unknown one, and refuses to pass
#     a verb that exits 0 with no output;
#  2. a click target is the centre of the measured rectangle, and a missing
#     button fails by name instead of clicking a guess.
# ---------------------------------------------------------------------------
SELF_CHECK_FAILURES=0
sc_pass() { printf 'self-check: PASS %s\n' "$*"; }
sc_fail() { printf 'self-check: FAIL %s\n' "$*" >&2; SELF_CHECK_FAILURES=$((SELF_CHECK_FAILURES + 1)); }

run_self_check() {
    local tmp helper verbs fn verb missing out rc
    local stub
    tmp=$(mktemp -d "${TMPDIR:-/tmp}/canopy-selfcheck.XXXXXX") \
        || die "cannot create a self-check directory"
    helper="$tmp/helper.sh"
    write_guest_helper "$helper"

    # 1. The dispatch table covers every cmd_* function that exists.
    verbs=$(DISPLAY=:0 XDG_RUNTIME_DIR="$tmp" bash "$helper" --verbs)
    missing=""
    for fn in $(grep -o '^cmd_[a-z_]*()' "$helper" | sed 's/()$//'); do
        verb=${fn#cmd_}
        verb=${verb//_/-}
        printf '%s\n' "$verbs" | grep -qx -- "$verb" || missing+="$verb "
    done
    if [ -z "$missing" ]; then
        sc_pass "dispatch_covers_every_verb ($(printf '%s\n' "$verbs" | grep -c .) verbs)"
    else
        sc_fail "dispatch_covers_every_verb missing=$missing"
    fi

    # 2. An unknown verb exits non-zero and names the verb it rejected.
    rc=0
    out=$(DISPLAY=:0 XDG_RUNTIME_DIR="$tmp" bash "$helper" no-such-verb 2>&1) || rc=$?
    if [ "$rc" -ne 0 ] && printf '%s' "$out" | grep -q 'unknown verb: no-such-verb'; then
        sc_pass "unknown_verb_fails rc=$rc message_names_verb"
    else
        sc_fail "unknown_verb_fails rc=$rc out=$out"
    fi

    # 3. A verb that exits 0 with no output is reported as a failure.
    rc=0
    out=$(CANOPY_HELPER_SELFTEST=1 DISPLAY=:0 XDG_RUNTIME_DIR="$tmp" \
        bash "$helper" selftest-empty 2>&1) || rc=$?
    if [ "$rc" -ne 0 ] && printf '%s' "$out" | grep -q 'empty output'; then
        sc_pass "empty_output_fails rc=$rc"
    else
        sc_fail "empty_output_fails rc=$rc out=$out"
    fi

    # 4. A real verb still succeeds and prints something.
    rc=0
    out=$(CANOPY_HELPER_SELFTEST=1 DISPLAY=:0 XDG_RUNTIME_DIR="$tmp" \
        bash "$helper" selftest-ok 2>&1) || rc=$?
    if [ "$rc" -eq 0 ] && [ "$out" = "SELFTEST_OK" ]; then
        sc_pass "dispatch_runs_verb rc=0"
    else
        sc_fail "dispatch_runs_verb rc=$rc out=$out"
    fi

    # 5. Coordinates come from the measured rectangle, not a fixed offset.
    stub="MENU_BUTTON name=Launcher x=224 y=106 w=30 h=29
MENU_BUTTON name=File x=272 y=106 w=31 h=21
MENU_BUTTON name=Edit x=321 y=106 w=36 h=21
MENU_BUTTON name=View x=375 y=106 w=38 h=21"
    if derive_button_target "$stub" File 200 100 800 600 \
        && [ "$CLICK_X" = 287 ] && [ "$CLICK_Y" = 116 ]; then
        sc_pass "derive_centre_file=287,116 source=$CLICK_SOURCE"
    else
        sc_fail "derive_centre_file got=${CLICK_X:-none},${CLICK_Y:-none} ${DERIVE_REASON}"
    fi
    if derive_button_target "$stub" Edit 200 100 800 600 \
        && [ "$CLICK_X" = 339 ] && [ "$CLICK_Y" = 116 ]; then
        sc_pass "derive_centre_edit=339,116"
    else
        sc_fail "derive_centre_edit got=${CLICK_X:-none},${CLICK_Y:-none} ${DERIVE_REASON}"
    fi

    # 6. A missing button fails with a named reason, never a guessed click.
    if derive_button_target "$stub" Go 200 100 800 600; then
        sc_fail "missing_button_should_fail got=${CLICK_X},${CLICK_Y}"
    elif [ "$DERIVE_REASON" = "reason=button_unmeasured button=Go" ]; then
        sc_pass "missing_button_fails reason=button_unmeasured"
    else
        sc_fail "missing_button_fails reason=$DERIVE_REASON"
    fi

    # 7. A plausible rectangle outside the top bar is still refused.
    if derive_button_target "MENU_BUTTON name=Help x=400 y=500 w=40 h=20" \
        Help 200 100 800 600; then
        sc_fail "offbar_button_should_fail got=${CLICK_X},${CLICK_Y}"
    elif [ "$DERIVE_REASON" = "reason=button_outside_menu_bar button=Help rect=400,500,40,20" ]; then
        sc_pass "offbar_button_fails reason=button_outside_menu_bar"
    else
        sc_fail "offbar_button_fails reason=$DERIVE_REASON"
    fi

    # 8. The state-level path dies with exit 2 and the named reason, so a run
    #    cannot continue past an unmeasured button.
    rc=0
    out=$(
        {
            guest() { printf '%s\n' "MENU_BUTTON name=File x=272 y=106 w=31 h=21"; }
            WINDOW=1 WIN_X=200 WIN_Y=100 WIDTH=800 HEIGHT=600
            measure_menu_required 03-menu-second Edit
        } 2>&1
    ) || rc=$?
    if [ "$rc" -eq 2 ] \
        && printf '%s' "$out" | grep -q 'state 03-menu-second failed: reason=button_unmeasured button=Edit'; then
        sc_pass "state_fails_by_name rc=2 reason=button_unmeasured"
    else
        sc_fail "state_fails_by_name rc=$rc out=$out"
    fi

    rm -rf -- "$tmp"
    if [ "$SELF_CHECK_FAILURES" -ne 0 ]; then
        printf '%s: self-check: FAILED checks=%s\n' "$PROG" "$SELF_CHECK_FAILURES" >&2
        return 1
    fi
    printf '%s: self-check: OK 9 checks (no guest, no VM)\n' "$PROG"
    return 0
}

# Manifest shape version. Bump when a field changes meaning, not when an
# additive field is appended; the schema string stays canopy.classic.acceptance/1
# so the existing verifier keeps accepting these manifests.
HARNESS_VERSION="canopy.classic.acceptance.capture/2"
VERIFY=0
MANIFEST=""
SELF_CHECK=0

is_uint() {
    case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac
}

# True for exactly 64 lowercase hex digits: the only shape a sha256 can have.
# A recorded digest that fails this was never computed from any file, so it is
# reported as a different event from one that is well formed and disagrees.
is_sha256() {
    [ "${#1}" -eq 64 ] || return 1
    case "$1" in *[!0-9a-f]*) return 1 ;; esac
    return 0
}

# Derives an absolute click target from measured MENU_BUTTON lines. On success
# it sets CLICK_X/CLICK_Y/CLICK_SOURCE; on failure it sets DERIVE_REASON to a
# machine-readable name and returns 1. It never falls back to an offset.
derive_button_target() { # measure_text button win_x win_y win_w win_h
    local text=$1 button=$2 wx=$3 wy=$4 ww=$5 wh=$6
    local matches x y w h v
    CLICK_X=""; CLICK_Y=""; CLICK_SOURCE=""; DERIVE_REASON=""
    matches=$(printf '%s\n' "$text" | awk -v want="$button" '
        $1 == "MENU_BUTTON" {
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
    if [ -z "$matches" ]; then
        DERIVE_REASON="reason=button_unmeasured button=$button"
        return 1
    fi
    if [ "$(printf '%s\n' "$matches" | grep -c .)" -ne 1 ]; then
        DERIVE_REASON="reason=button_ambiguous button=$button"
        return 1
    fi
    read -r x y w h <<< "$matches"
    for v in "$x" "$y" "$w" "$h"; do
        case "$v" in
            ''|*[!0-9-]*)
                DERIVE_REASON="reason=button_geometry_invalid button=$button rect=$x,$y,$w,$h"
                return 1 ;;
        esac
    done
    if [ "$w" -lt 8 ] || [ "$h" -lt 8 ] || [ "$w" -gt "$ww" ] || [ "$h" -gt "$wh" ]; then
        DERIVE_REASON="reason=button_geometry_implausible button=$button rect=$x,$y,$w,$h window=${ww}x${wh}"
        return 1
    fi
    # The centre must be inside the window and in its top bar: a rectangle that
    # drifts out of either is a measurement bug, not a click target.
    if [ "$x" -lt "$wx" ] || [ "$y" -lt "$wy" ] \
        || [ $((x + w)) -gt $((wx + ww)) ] || [ $((y + h)) -gt $((wy + wh)) ]; then
        DERIVE_REASON="reason=button_outside_window button=$button rect=$x,$y,$w,$h"
        return 1
    fi
    if [ $((y + h)) -gt $((wy + wh / 4)) ]; then
        DERIVE_REASON="reason=button_outside_menu_bar button=$button rect=$x,$y,$w,$h"
        return 1
    fi
    CLICK_X=$((x + w / 2))
    CLICK_Y=$((y + h / 2))
    CLICK_SOURCE="atspi"
    return 0
}

# Measures one top-bar button on the guest and leaves CLICK_X/CLICK_Y set to
# its centre. Every failure path names the reason and stops the run. Defined
# here so --self-check can prove the state-level failure without a guest.
measure_menu_required() { # state button
    local state=$1 button=$2 out
    out=$(guest measure-menu "$WINDOW" | tr -d '\r') \
        || die "state $state failed: reason=measure_unavailable (the guest could not report menu-button geometry)"
    derive_button_target "$out" "$button" "$WIN_X" "$WIN_Y" "$WIDTH" "$HEIGHT" \
        || die "state $state failed: $DERIVE_REASON"
    CLICK_BUTTON=$button
    printf 'measured %s at %s,%s (window %s,%s size %sx%s)\n' \
        "$button" "$CLICK_X" "$CLICK_Y" "$WIN_X" "$WIN_Y" "$WIDTH" "$HEIGHT"
}

# Hashes one host file. The capture path needs this on the host now that the
# manifest records image digests, so a missing tool is a hard failure.
sha256_file() {
    local f=$1 out
    if command -v sha256sum >/dev/null 2>&1; then
        out=$(sha256sum "$f") || return 1
    elif command -v shasum >/dev/null 2>&1; then
        out=$(shasum -a 256 "$f") || return 1
    else
        return 1
    fi
    # GNU coreutils escapes a path containing a backslash by prefixing the
    # whole output line with one; first field only (pure bash, no awk spawn).
    out=${out#\\}
    out=${out%%[[:space:]]*}
    [ "${#out}" -eq 64 ] || return 1
    case "$out" in *[!0-9a-f]*) return 1 ;; esac
    printf '%s' "$out"
}

file_bytes() {
    local n
    n=$(wc -c < "$1") || return 1
    while [[ $n == [[:space:]]* ]]; do n=${n#[[:space:]]}; done
    while [[ $n == *[[:space:]] ]]; do n=${n%[[:space:]]}; done
    printf '%s' "$n"
}

# Reads width and height from a PNG's IHDR in one read. Fails closed on
# anything that is not a PNG, and on a zero dimension. Output: "<width> <height>".
png_dimensions() {
    local f=$1 hdr whex hhex w h
    [ -f "$f" ] && [ -r "$f" ] || return 1
    hdr=$(od -An -tx1 -N24 "$f" 2>/dev/null) || return 1
    hdr=${hdr//[[:space:]]/}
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

# The manifest records the digest of the script that wrote it (runbook step 45).
# Reading that value back and printing it proved nothing: a manifest claiming
# `"capture_script_sha256": "deadbeef"` still exited 0, so "repeat after any
# change" had no gate behind it. Compare it with the script running now, and
# name the event in the vocabulary the pin audit uses (match, stale, missing),
# where every outcome other than a match fails closed:
#   missing   no digest recorded: a capture older than the field, or hand built
#   mismatch  a value that is not a sha256, so it was never computed from a file
#   stale     a well-formed digest of a different harness: repeat the capture
# The digest is over this checkout's bytes, the same convention the screenshots
# use. A capture carried between hosts that disagree about line endings reads as
# stale, which repeats the capture rather than passing quietly.
verify_capture_script_digest() {
    local manifest=$1 recorded actual script
    script=$0
    recorded=$(sed -n 's/^  "capture_script_sha256": "\([^"]*\)".*/\1/p' "$manifest" | head -1)
    actual=$(sha256_file "$script" 2>/dev/null) || actual=""
    if [ -z "$recorded" ]; then
        vfail "reason=capture_script_digest_missing script=$script expected_sha256=absent actual_sha256=${actual:-unreadable}"
    elif ! is_sha256 "$recorded"; then
        vfail "reason=capture_script_digest_mismatch script=$script expected_sha256=$recorded actual_sha256=${actual:-unreadable}"
    elif [ -z "$actual" ]; then
        vfail "reason=capture_script_unreadable script=$script expected_sha256=$recorded"
    elif [ "$recorded" != "$actual" ]; then
        vfail "reason=capture_script_digest_stale script=$script expected_sha256=$recorded actual_sha256=$actual action=repeat_the_capture"
    else
        printf '%s: verify: capture script digest matches capture_script_sha256=%s\n' \
            "$PROG" "$recorded"
    fi
}

# Re-hash every screenshot the manifest names, and compare the harness digest it
# records. Never reaches the guest, SSH or VBoxManage. Every rejection names its
# reason so a caller can tell a missing file from an edited image.
verify_manifest() {
    local manifest=$1 base line name shot sha bytes width height file
    local actual_bytes actual_sha dims actual_w actual_h expected_count count=0
    local hv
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
    if [ -n "$hv" ]; then
        printf '%s: verify: manifest harness_version=%s\n' "$PROG" "$hv"
    else
        printf '%s: verify: manifest has no harness_version (older capture)\n' "$PROG" >&2
    fi
    verify_capture_script_digest "$manifest"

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
        --self-check) SELF_CHECK=1; shift ;;
        --enable-system-apps) ENABLE_SYSTEM_APPS=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown argument: $1 (try --help)" ;;
    esac
done

# ---------------------------------------------------------------------------
# --self-check is host-only too: it generates the guest helper locally and
# exercises it plus the coordinate derivation. No SSH, no VM, no VBoxManage.
# ---------------------------------------------------------------------------
if [ "$SELF_CHECK" = 1 ]; then
    if run_self_check; then
        exit 0
    fi
    exit 2
fi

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

# Deterministic SSH injection: a PATH-prepended shim is reordered after
# /usr/bin on Git-for-Windows. CANOPY_SSH_BIN names it outright; the default
# stays ssh and StrictHostKeyChecking=yes is untouched.
SSH_BIN="${CANOPY_SSH_BIN:-ssh}"
command -v "$SSH_BIN" >/dev/null 2>&1 || die "ssh is not on PATH: $SSH_BIN"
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
write_guest_helper "$HELPER_TMP"

# ---------------------------------------------------------------------------
# SSH plumbing.
# ---------------------------------------------------------------------------
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes
          -o ServerAliveInterval=15 -o ServerAliveCountMax=4)
[ -n "$KNOWN_HOSTS" ] && SSH_OPTS+=(-o "UserKnownHostsFile=$(host_path "$KNOWN_HOSTS")")
SSH=("$SSH_BIN" -p "$SSH_PORT" -i "$SSH_KEY" "${SSH_OPTS[@]}" "${SSH_USER}@${SSH_HOST}")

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
    local args="" a pre out
    for a in "$@"; do args+=" $(printf '%q' "$a")"; done
    pre="export DISPLAY=$(printf '%q' "$GUEST_DISPLAY") XDG_RUNTIME_DIR=$(printf '%q' "$GUEST_RUNTIME_DIR")"
    [ -n "$GUEST_XAUTHORITY" ] && pre+=" XAUTHORITY=$(printf '%q' "$GUEST_XAUTHORITY")"
    # A verb that exits 0 with no output is a harness failure, not a result:
    # that is exactly how the missing dispatcher hid every action.
    out=$("${SSH[@]}" "$pre; exec bash $(printf '%q' "$REMOTE_HELPER") $(printf '%q' "$sub")$args") || return $?
    if [ -z "$(printf '%s' "$out" | tr -d '[:space:]')" ]; then
        printf '%s: error: guest verb %s exited 0 with empty output\n' "$PROG" "$sub" >&2
        return 1
    fi
    printf '%s\n' "$out"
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

# Two digests in this manifest are checked and two are not, and the difference
# is stated here instead of being inferred from the field names:
#   screenshot_sha256      checked: --verify re-hashes every named file
#   capture_script_sha256  checked: --verify compares it with this script
#   build.binary_sha256    informational: the binary is on the guest and no
#                          host-side copy exists to hash; acceptance_bundle.py
#                          cross-checks it against the startup log's value
#   build.git_sha          informational: the checkout is on the guest; the
#                          bundle compares it with --build-sha when supplied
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
#
# Menu states never carry pixel offsets: they measure the named button's
# rectangle on the guest and click its centre. If the rectangle is missing or
# implausible the state fails by name; it does not click a guess.
# ---------------------------------------------------------------------------
STATES=(
"01-default-desktop|window activated, pointer parked bottom-right, no further input"
"02-menu-first|click the File menu button at its measured centre, no fixed offset"
"03-menu-second|click the Edit menu button at its measured centre, no fixed offset"
"04-launcher|Ctrl+Space with the Canopy window focused"
"05-settings|Ctrl+Alt+S with the Canopy window focused"
"06-quick-controls|Ctrl+Alt+Q with the Canopy window focused"
"07-notification-center|Ctrl+Alt+N with the Canopy window focused"
"08-after-escape|Escape pressed once from the notification-centre state"
)

CLICK_BUTTON=""; CLICK_X=""; CLICK_Y=""; CLICK_SOURCE=""

setup_01_default_desktop() {
    guest activate "$WINDOW"
    guest move "$WINDOW" "$((WIDTH - 40))" "$((HEIGHT - 40))"
}
setup_02_menu_first() {
    guest key "$WINDOW" Escape
    measure_menu_required 02-menu-first File
    guest click-at "$CLICK_X" "$CLICK_Y"
}
setup_03_menu_second() {
    guest key "$WINDOW" Escape
    measure_menu_required 03-menu-second Edit
    guest click-at "$CLICK_X" "$CLICK_Y"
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
    CLICK_BUTTON=""; CLICK_X=""; CLICK_Y=""; CLICK_SOURCE=""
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

    click_json=""
    if [ -n "$CLICK_BUTTON" ]; then
        click_json=$(printf ', "click_button": "%s", "click_x": %s, "click_y": %s, "click_source": "%s"' \
            "$(json_escape "$CLICK_BUTTON")" "$CLICK_X" "$CLICK_Y" \
            "$(json_escape "$CLICK_SOURCE")")
    fi
    entry=$(printf '    {"name": "%s", "trigger": "%s", "captured_utc": "%s", "screenshot": "%s", "screenshot_sha256": "%s", "screenshot_bytes": %s, "screenshot_width": %s, "screenshot_height": %s, "window_list": %s%s}' \
        "$(json_escape "$name")" "$(json_escape "$trigger")" "$(host_utc)" \
        "$(json_escape "$name.png")" "$(json_escape "$shot_sha256")" \
        "$shot_bytes" "$shot_width" "$shot_height" "$windows_json" "$click_json")
    STATE_JSON+=("$entry")
    printf 'captured %s (%s)\n' "$name" "$trigger"
done

printf 'captured %s/%s states; manifest %s/manifest.json\n' \
    "${#STATE_JSON[@]}" "${#STATES[@]}" "$OUT_DIR"
exit 0
