#!/usr/bin/env bash
# tools/ci/build_locked.sh - run a command while holding the shared build lock.
#
# Why this exists: several agents compile the same Qt tree on one host and all
# serialise on $HOME/scratch/build.lock. The old lock was a bare text tag, so a
# waiting agent could see "held" but not who held it, how long it had been held,
# or whether the holder was even still alive. A crash left the file behind and
# everything stopped until a human deleted it.
#
# What this script guarantees:
#   * The lock file is created atomically *with* its owner record. The record is
#     written to a private temp file and published with link(2), which fails if
#     the lock already exists - a crash can never leave a half-written owner.
#   * Every wait prints the holder: pid, host, command line, age, wait budget.
#   * A lock whose owner pid is no longer running is reported as STALE (not as
#     busy) and is reclaimed automatically, with the reason printed.
#   * A lock with no owner record is reported as such and only treated as stale
#     once it is older than --unrecorded-stale-after (default 120s).
#   * A lock from another host cannot have its pid verified, so it is honoured
#     until it exceeds --max-age (default 6h), then reported stale.
#   * A lock with a live owner is NEVER broken - not by waiting, not by --clear.
#   * --status prints the same information and always exits 0.
#
# Usage:
#   tools/ci/build_locked.sh [options] -- COMMAND [ARG...]
#   tools/ci/build_locked.sh --status [--lock PATH]
#   tools/ci/build_locked.sh --clear  [--lock PATH]
#
# Options:
#   --lock PATH                 lock file (default $CANOPY_BUILD_LOCK or
#                               $HOME/scratch/build.lock)
#   --wait SECS                 how long to wait for the lock (default 1800)
#   --poll SECS                 retry interval while waiting (default 5)
#   --max-age SECS              honoured age for an unverifiable (foreign-host)
#                               lock before it is called stale (default 21600)
#   --unrecorded-stale-after SECS
#                               age after which a lock with no owner record is
#                               stale (default 120)
#   --status                    print lock state and holder, exit 0
#   --clear                     remove the lock only if it is stale; refuses
#                               (exit 1) while the owner is alive
#   -h, --help                  this text
#
# Environment (flag wins when both are given):
#   CANOPY_BUILD_LOCK, CANOPY_BUILD_LOCK_WAIT, CANOPY_BUILD_LOCK_POLL,
#   CANOPY_BUILD_LOCK_MAX_AGE, CANOPY_BUILD_LOCK_UNRECORDED_STALE_AFTER
#
# Exit status: the command's own status when the lock was acquired; 1 when the
# lock could not be acquired in the wait budget; 2 on usage error.
#
# Lock file format (one key=value per line, so a human can read it):
#   version=1
#   pid=<owner pid>            host=<owner hostname>
#   start=<pid start tick>     token=<unique per acquisition>
#   epoch=<unix seconds>       ts=<ISO-8601 UTC>
#   cmd=<command line, shell-quoted>
# Legacy plain-tag locks ("<name> <pid> <iso>") are still understood: the pid is
# read from the tag, and they are reported as having no command line.
set -uo pipefail

SELF_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
SELF="$SELF_DIR/$(basename -- "${BASH_SOURCE[0]}")"
# The environment on this host exports HOSTNAME with a trailing newline, so it
# is stripped before it is written into a record that is parsed line by line.
HOSTNAME_NOW=${HOSTNAME:-$(hostname 2>/dev/null || echo unknown)}
HOSTNAME_NOW=${HOSTNAME_NOW%%$'\n'*}
HOSTNAME_NOW=${HOSTNAME_NOW%%$'\r'*}
HOSTNAME_NOW=${HOSTNAME_NOW// /}
[ -n "$HOSTNAME_NOW" ] || HOSTNAME_NOW=$(hostname 2>/dev/null || echo unknown)
NOW=$(date +%s)

LOCK_PATH=${CANOPY_BUILD_LOCK:-${HOME:-.}/scratch/build.lock}
WAIT_SECS=${CANOPY_BUILD_LOCK_WAIT:-1800}
POLL_SECS=${CANOPY_BUILD_LOCK_POLL:-5}
MAX_AGE=${CANOPY_BUILD_LOCK_MAX_AGE:-21600}
UNRECORDED_STALE_AFTER=${CANOPY_BUILD_LOCK_UNRECORDED_STALE_AFTER:-120}

MODE=run
CMD=()

usage() {
    cat <<'EOF'
Usage: tools/ci/build_locked.sh [options] -- COMMAND [ARG...]
       tools/ci/build_locked.sh --status [--lock PATH]
       tools/ci/build_locked.sh --clear  [--lock PATH]

Run COMMAND while holding the shared build lock. While the lock is held by
someone else, the holder's pid, host, command, age and the remaining wait
budget are printed. A lock whose owner pid is gone is reported (and reclaimed)
as stale instead of busy.

Options:
  --lock PATH                 lock file (default $CANOPY_BUILD_LOCK or
                              $HOME/scratch/build.lock)
  --wait SECS                 how long to wait for the lock (default 1800)
  --poll SECS                 retry interval while waiting (default 5)
  --max-age SECS              honoured age for a foreign-host lock before it is
                              called stale (default 21600)
  --unrecorded-stale-after SECS
                              age at which a lock with no owner record becomes
                              stale (default 120)
  --status                    print lock state and holder, exit 0
  --clear                     remove the lock only if it is stale; refuses a
                              live lock
  -h, --help                  this text

Environment: CANOPY_BUILD_LOCK, CANOPY_BUILD_LOCK_WAIT,
CANOPY_BUILD_LOCK_POLL, CANOPY_BUILD_LOCK_MAX_AGE,
CANOPY_BUILD_LOCK_UNRECORDED_STALE_AFTER.

Exit status: the command's own status once the lock is held; 1 when the lock
could not be acquired within the wait budget; 2 on usage error.
EOF
}

die() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

usage_error() {
    printf 'ERROR: %s\n' "$*" >&2
    printf 'Run %s --help\n' "$SELF" >&2
    exit 2
}

require_uint() {
    case "$2" in
        ''|*[!0-9]*) usage_error "$1 expects a whole number of seconds, got '$2'" ;;
    esac
}

while [ $# -gt 0 ]; do
    case "$1" in
        --lock) [ $# -ge 2 ] || usage_error "--lock needs a path"; LOCK_PATH=$2; shift 2 ;;
        --lock=*) LOCK_PATH=${1#*=}; shift ;;
        --wait) [ $# -ge 2 ] || usage_error "--wait needs seconds"; WAIT_SECS=$2; require_uint --wait "$2"; shift 2 ;;
        --wait=*) WAIT_SECS=${1#*=}; require_uint --wait "$WAIT_SECS"; shift ;;
        --poll) [ $# -ge 2 ] || usage_error "--poll needs seconds"; POLL_SECS=$2; shift 2 ;;
        --poll=*) POLL_SECS=${1#*=}; shift ;;
        --max-age) [ $# -ge 2 ] || usage_error "--max-age needs seconds"; MAX_AGE=$2; require_uint --max-age "$2"; shift 2 ;;
        --max-age=*) MAX_AGE=${1#*=}; require_uint --max-age "$MAX_AGE"; shift ;;
        --unrecorded-stale-after) [ $# -ge 2 ] || usage_error "--unrecorded-stale-after needs seconds"; UNRECORDED_STALE_AFTER=$2; require_uint --unrecorded-stale-after "$2"; shift 2 ;;
        --unrecorded-stale-after=*) UNRECORDED_STALE_AFTER=${1#*=}; require_uint --unrecorded-stale-after "$UNRECORDED_STALE_AFTER"; shift ;;
        --status) MODE=status; shift ;;
        --clear) MODE=clear; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; CMD=("$@"); break ;;
        -*) usage_error "unknown option '$1'" ;;
        *) CMD=("$@"); break ;;
    esac
done

require_uint --wait "$WAIT_SECS"
require_uint --max-age "$MAX_AGE"
require_uint --unrecorded-stale-after "$UNRECORDED_STALE_AFTER"
case "$POLL_SECS" in
    ''|*[!0-9.]*) usage_error "--poll expects seconds (may be fractional), got '$POLL_SECS'" ;;
esac

if [ "$MODE" = run ] && [ ${#CMD[@]} -eq 0 ]; then
    usage_error "no command given (use -- COMMAND [ARG...])"
fi

# ---------------------------------------------------------------------------
# Time and formatting helpers
# ---------------------------------------------------------------------------
now_epoch() {
    date +%s
}

fmt_duration() {
    local secs=$1
    [ "$secs" -lt 0 ] && secs=0
    if [ "$secs" -lt 60 ]; then
        printf '%ds' "$secs"
    elif [ "$secs" -lt 3600 ]; then
        printf '%dm%02ds' $((secs / 60)) $((secs % 60))
    else
        printf '%dh%02dm' $((secs / 3600)) $(((secs % 3600) / 60))
    fi
}

# ---------------------------------------------------------------------------
# Process liveness
#
# Three probes are needed on this host: MSYS pids answer kill(0) and have a
# /proc entry, while native Windows pids answer neither and are only visible in
# `ps -W` as the fourth column (WINPID). A live holder must never be mistaken
# for a dead one, so all three are tried before declaring a pid gone.
# ---------------------------------------------------------------------------
pid_alive() {
    local pid=$1
    case "$pid" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$pid" -gt 0 ] 2>/dev/null || return 1
    kill -0 "$pid" 2>/dev/null && return 0
    [ -d "/proc/$pid" ] && return 0
    if command -v ps >/dev/null 2>&1; then
        if ps -W 2>/dev/null | awk -v p="$pid" '$4 == p { found = 1 } END { exit(found ? 0 : 1) }'; then
            return 0
        fi
    fi
    return 1
}

# Start tick of a live pid, used to detect pid reuse. Empty when the platform
# does not expose it (native Windows pids), in which case the check is skipped.
# Read with a bash builtin: spawning awk on every attempt costs seconds here.
pid_start_tick() {
    local pid=$1 fields
    [ -r "/proc/$pid/stat" ] || return 0
    { read -r -a fields <"/proc/$pid/stat"; } 2>/dev/null || return 0
    printf '%s' "${fields[21]:-}"
}

# ---------------------------------------------------------------------------
# Lock record
# ---------------------------------------------------------------------------
REC_PID=""
REC_HOST=""
REC_START=""
REC_TOKEN=""
REC_EPOCH=""
REC_TS=""
REC_CWD=""
REC_CMD_TEXT=""
REC_CMD_B64=""
REC_LEGACY=0

load_record() {
    REC_PID=""; REC_HOST=""; REC_START=""; REC_TOKEN=""
    REC_EPOCH=""; REC_TS=""; REC_CWD=""; REC_CMD_TEXT=""; REC_CMD_B64=""; REC_LEGACY=0
    [ -r "$LOCK_PATH" ] || return 1
    local line
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}    # accept CRLF records, e.g. written by a Windows tool
        case "$line" in
            pid=*) REC_PID=${line#pid=} ;;
            host=*) REC_HOST=${line#host=} ;;
            start=*) REC_START=${line#start=} ;;
            token=*) REC_TOKEN=${line#token=} ;;
            epoch=*) REC_EPOCH=${line#epoch=} ;;
            ts=*) REC_TS=${line#ts=} ;;
            cwd=*) REC_CWD=${line#cwd=} ;;
            cmd=*) REC_CMD_TEXT=${line#cmd=} ;;
            # Older records of this format stored a NUL-joined argv in base64.
            cmd_b64=*) REC_CMD_B64=${line#cmd_b64=} ;;
        esac
    done <"$LOCK_PATH"
    if [ -z "$REC_PID" ]; then
        # Legacy tag written by older callers: "<name> <pid> <iso>".
        local first
        first=$(head -n 1 "$LOCK_PATH" 2>/dev/null || true)
        case "$first" in
            *pid=*) : ;;
            *)
                REC_PID=$(printf '%s\n' "$first" \
                    | awk '{ for (i = 2; i <= NF; i++) if ($i ~ /^[0-9]+$/) { print $i; exit } }')
                [ -n "$REC_PID" ] && REC_LEGACY=1
                ;;
        esac
    fi
    [ -n "$REC_PID" ]
}

record_age() {
    local mtime
    if [ -n "$REC_EPOCH" ]; then
        case "$REC_EPOCH" in
            *[!0-9]*|'') : ;;
            *)
                # Guard against a clock jump or a bogus epoch in the record.
                if [ "$REC_EPOCH" -le $((NOW + 60)) ]; then
                    printf '%s' $((NOW - REC_EPOCH))
                    return 0
                fi
                ;;
        esac
    fi
    mtime=$(stat -c %Y "$LOCK_PATH" 2>/dev/null || echo "$NOW")
    case "$mtime" in
        ''|*[!0-9]*) mtime=$NOW ;;
    esac
    printf '%s' $((NOW - mtime))
}

file_age() {
    local mtime
    mtime=$(stat -c %Y "$LOCK_PATH" 2>/dev/null || echo "$NOW")
    case "$mtime" in
        ''|*[!0-9]*) mtime=$NOW ;;
    esac
    printf '%s' $((NOW - mtime))
}

# ---------------------------------------------------------------------------
# Assessment: free | busy | stale, plus the reason and holder facts
# ---------------------------------------------------------------------------
LOCK_STATE=free
LOCK_REASON=""
LOCK_AGE=0
LOCK_PID_ALIVE=0
LOCK_STALE_BY=""

assess_lock() {
    LOCK_STATE=free
    LOCK_REASON="no lock file - nobody is building"
    LOCK_AGE=0
    LOCK_PID_ALIVE=0
    LOCK_STALE_BY=""
    [ -e "$LOCK_PATH" ] || return 0

    if ! load_record; then
        LOCK_AGE=$(file_age)
        if [ "$LOCK_AGE" -gt "$UNRECORDED_STALE_AFTER" ]; then
            LOCK_STATE=stale
            LOCK_STALE_BY="unrecorded"
            LOCK_REASON="no owner record in the lock file and it is $(fmt_duration "$LOCK_AGE") old (bound ${UNRECORDED_STALE_AFTER}s)"
        else
            LOCK_STATE=busy
            LOCK_REASON="no owner record in the lock file yet; only $(fmt_duration "$LOCK_AGE") old, so it is still treated as busy (stale once older than ${UNRECORDED_STALE_AFTER}s)"
        fi
        return 0
    fi

    LOCK_AGE=$(record_age)
    # A legacy tag carries no host; it was written by a local caller.
    if [ "$REC_LEGACY" = 1 ] && [ -z "$REC_HOST" ]; then
        REC_HOST=$HOSTNAME_NOW
    fi
    [ -n "$REC_HOST" ] || REC_HOST="unknown"

    if [ "$REC_HOST" != "$HOSTNAME_NOW" ]; then
        if [ "$LOCK_AGE" -gt "$MAX_AGE" ]; then
            LOCK_STATE=stale
            LOCK_STALE_BY="max_age"
            LOCK_REASON="owner is on host '$REC_HOST', its pid cannot be checked here, and the lock is $(fmt_duration "$LOCK_AGE") old (max-age ${MAX_AGE}s)"
        else
            LOCK_STATE=busy
            LOCK_REASON="owner is on host '$REC_HOST'; its pid cannot be checked from this host, so the lock is honoured for up to ${MAX_AGE}s"
        fi
        return 0
    fi

    if pid_alive "$REC_PID"; then
        LOCK_PID_ALIVE=1
        if [ -n "$REC_START" ]; then
            local current_start
            current_start=$(pid_start_tick "$REC_PID")
            if [ -n "$current_start" ] && [ "$current_start" != "$REC_START" ]; then
                LOCK_PID_ALIVE=0
                LOCK_STATE=stale
                LOCK_STALE_BY="pid_reuse"
                LOCK_REASON="pid $REC_PID is alive but was started at tick $current_start, not $REC_START - the original owner is gone and the pid was reused"
                return 0
            fi
        fi
        LOCK_STATE=busy
        LOCK_REASON="owner pid $REC_PID is running; a live lock is never broken"
        return 0
    fi

    LOCK_STATE=stale
    LOCK_STALE_BY="owner_dead"
    LOCK_REASON="owner pid $REC_PID is no longer running"
}

holder_cmd_text() {
    if [ -n "$REC_CMD_TEXT" ]; then
        printf '%s' "$REC_CMD_TEXT"
        return 0
    fi
    if [ -n "$REC_CMD_B64" ]; then
        local decoded
        decoded=$(printf '%s' "$REC_CMD_B64" | base64 -d 2>/dev/null | tr '\0' ' ')
        if [ -n "${decoded// /}" ]; then
            printf '%s' "${decoded% }"
            return 0
        fi
        printf '<command line unreadable>'
        return 0
    fi
    if [ "$REC_LEGACY" = 1 ]; then
        printf '<not recorded: legacy lock file>'
    else
        printf '<not recorded>'
    fi
}

holder_pid_text() {
    if [ -n "$REC_PID" ]; then
        if [ -n "$REC_HOST" ] && [ "$REC_HOST" != "$HOSTNAME_NOW" ]; then
            # A pid from another host cannot be checked here, so do not claim
            # it is dead just because this host has no such process.
            printf '%s (on %s, not checked here)' "$REC_PID" "$REC_HOST"
        elif [ "$LOCK_PID_ALIVE" = 1 ]; then
            printf '%s (alive)' "$REC_PID"
        elif pid_alive "$REC_PID"; then
            printf '%s (alive)' "$REC_PID"
        else
            printf '%s (not running)' "$REC_PID"
        fi
    else
        printf '<none recorded>'
    fi
}

# The block a waiting caller sees. `budget_left` is "" when unknown.
# BLOCK_FD routes the holder description to stderr while waiting (so a caller's
# own stdout stays clean) and to stdout for --status (so it can be piped).
BLOCK_FD=2

block() {
    printf '%s\n' "$*" >&"$BLOCK_FD"
}

print_holder_block() {
    local budget_left=${1:-}
    block "  holder pid:  $(holder_pid_text)"
    block "  holder host: ${REC_HOST:-unknown}"
    block "  holder cwd:  ${REC_CWD:-<not recorded>}"
    block "  holder cmd:  $(holder_cmd_text)"
    if [ -n "$REC_TS" ]; then
        block "  held since:  $REC_TS ($(fmt_duration "$LOCK_AGE") ago)"
    else
        block "  held since:  <not recorded> (lock file is $(fmt_duration "$LOCK_AGE") old)"
    fi
    if [ -n "$budget_left" ]; then
        block "  wait budget: ${WAIT_SECS}s total, ${budget_left}s left"
    else
        block "  wait budget: ${WAIT_SECS}s"
    fi
}

clear_hint() {
    block "  clear with:  bash $SELF --clear --lock $LOCK_PATH"
    block "               (refuses while the holder is alive)"
    block "  or directly: rm -f -- $LOCK_PATH"
}

print_status() {
    BLOCK_FD=1
    assess_lock
    printf 'BUILD_LOCK_STATUS: %s\n' "$LOCK_STATE"
    printf 'LOCK: %s\n' "$LOCK_PATH"
    case "$LOCK_STATE" in
        free)
            printf '  reason:      %s\n' "$LOCK_REASON"
            printf '  wait budget: %ss (default per caller)\n' "$WAIT_SECS"
            ;;
        busy)
            printf '  reason:      %s\n' "$LOCK_REASON"
            print_holder_block
            ;;
        stale)
            printf '  reason:      %s\n' "$LOCK_REASON"
            print_holder_block
            clear_hint
            ;;
    esac
    exit 0
}

# Remove the lock only if its contents did not change between the staleness
# decision and the removal, so a fresh holder that won the race is not deleted.
remove_if_unchanged() {
    local before after
    before=$( { cksum <"$LOCK_PATH"; stat -c %Y "$LOCK_PATH"; } 2>/dev/null ) || return 1
    sleep 0.05 2>/dev/null || sleep 1
    after=$( { cksum <"$LOCK_PATH"; stat -c %Y "$LOCK_PATH"; } 2>/dev/null ) || return 1
    [ "$before" = "$after" ] || return 1
    rm -f -- "$LOCK_PATH" 2>/dev/null
}

build_record() {
    local ts
    ts=$(TZ=UTC printf '%(%FT%TZ)T' "$NOW" 2>/dev/null || true)
    [ -n "$ts" ] || ts=$(date -u +%FT%TZ)
    printf 'version=1\n'
    printf 'pid=%s\n' "$$"
    printf 'host=%s\n' "$HOSTNAME_NOW"
    printf 'start=%s\n' "$(pid_start_tick "$$")"
    printf 'token=%s\n' "$TOKEN"
    printf 'epoch=%s\n' "$NOW"
    printf 'ts=%s\n' "$ts"
    printf 'cwd=%s\n' "${PWD//$'\n'/ }"
    printf 'cmd=%s\n' "$CMD_TEXT"
}

# Publish a fully written record atomically. link(2) fails when the lock exists,
# so the record and the lock appear together or not at all.
TMP_LOCK_FILE=""
try_create_lock() {
    local tmp="$LOCK_PATH.tmp.$$.$RANDOM"
    TMP_LOCK_FILE=$tmp
    if ! build_record >"$tmp" 2>/dev/null; then
        rm -f -- "$tmp"
        TMP_LOCK_FILE=""
        return 1
    fi
    local err
    if err=$(ln -- "$tmp" "$LOCK_PATH" 2>&1); then
        rm -f -- "$tmp"
        TMP_LOCK_FILE=""
        return 0
    fi
    rm -f -- "$tmp"
    TMP_LOCK_FILE=""
    case "$err" in
        *xist*|*XIST*) return 1 ;;   # contended, the normal case
        *)
            # Hard links unsupported on this filesystem: fall back to an
            # exclusive (noclobber) copy. The record is complete before the
            # file is created, so it is still never empty.
            if ( set -o noclobber; build_record >"$LOCK_PATH" ) 2>/dev/null; then
                return 0
            fi
            return 1
            ;;
    esac
}

# Ownership is decided by the token in the file, not by a flag: a signal can
# arrive in the window between link(2) succeeding and LOCK_ACQUIRED being set,
# and that lock is still ours to release. A lock owned by anyone else never
# matches the token and is left untouched.
release_lock() {
    LOCK_ACQUIRED=0
    [ -n "${TOKEN:-}" ] || return 0
    [ -e "$LOCK_PATH" ] || return 0
    local held
    held=$(grep -m1 '^token=' "$LOCK_PATH" 2>/dev/null || true)
    if [ "$held" = "token=$TOKEN" ]; then
        rm -f -- "$LOCK_PATH" 2>/dev/null
    fi
}

if [ "$MODE" = status ]; then
    print_status
fi

if [ "$MODE" = clear ]; then
    assess_lock
    case "$LOCK_STATE" in
        free)
            printf 'BUILD_LOCK_CLEAR: nothing to do, %s is free\n' "$LOCK_PATH"
            exit 0
            ;;
        busy)
            printf 'REFUSED: %s is held by a live owner\n' "$LOCK_PATH" >&2
            print_holder_block
            printf 'A live lock is never broken. Re-run with --status for details.\n' >&2
            exit 1
            ;;
        stale)
            printf 'BUILD_LOCK_STALE: %s\n' "$LOCK_PATH" >&2
            printf '  stale:       %s\n' "$LOCK_REASON" >&2
            if remove_if_unchanged; then
                printf 'BUILD_LOCK_CLEARED: %s\n' "$LOCK_PATH" >&2
                exit 0
            fi
            printf 'REFUSED: the lock changed while it was being cleared; another process owns it now\n' >&2
            exit 1
            ;;
    esac
fi

# ---------------------------------------------------------------------------
# Acquire
# ---------------------------------------------------------------------------
TOKEN="$$-${NOW}-${RANDOM}${RANDOM}"

# One shell-quoted string for the record and for display: no subprocess, and a
# literal newline (which would break the line-based record) becomes a space.
CMD_TEXT=""
if [ ${#CMD[@]} -gt 0 ]; then
    for arg in "${CMD[@]}"; do
        CMD_TEXT+="$(printf '%q ' "$arg")"
    done
    CMD_TEXT=${CMD_TEXT% }
    CMD_TEXT=${CMD_TEXT//$'\n'/ }
fi

LOCK_ACQUIRED=0
CHILD_PID=""
on_exit() {
    local status=$?
    [ -n "${TMP_LOCK_FILE:-}" ] && rm -f -- "$TMP_LOCK_FILE" 2>/dev/null
    release_lock
    exit "$status"
}
# The command runs as a child and waits interruptibly: otherwise bash defers a
# trap until the foreground child exits, and a terminated wrapper would keep the
# lock while its build kept running. The signal is forwarded to the child first
# so the lock is never released under a build that is still alive.
on_signal() {
    local sig=$1 code=$2
    if [ -n "$CHILD_PID" ]; then
        kill -s "$sig" "$CHILD_PID" 2>/dev/null
        wait "$CHILD_PID" 2>/dev/null
    fi
    exit "$code"
}
trap on_exit EXIT
trap 'on_signal INT 130' INT
trap 'on_signal TERM 143' TERM
trap 'on_signal HUP 129' HUP

mkdir -p -- "$(dirname -- "$LOCK_PATH")" 2>/dev/null \
    || die "cannot create lock directory for $LOCK_PATH"

DEADLINE=$(( NOW + WAIT_SECS ))
LAST_TOKEN=""
LAST_NOTICE=0
ANNOUNCED=0

while :; do
    NOW=$(now_epoch)
    if try_create_lock; then
        LOCK_ACQUIRED=1
        printf 'BUILD_LOCK_ACQUIRED: %s (pid %s)\n' "$LOCK_PATH" "$$" >&2
        break
    fi

    assess_lock
    now=$(now_epoch)
    left=$(( DEADLINE - now ))
    [ "$left" -lt 0 ] && left=0

    if [ "$LOCK_STATE" = stale ]; then
        printf 'BUILD_LOCK_STALE: %s\n' "$LOCK_PATH" >&2
        printf '  stale:       %s\n' "$LOCK_REASON" >&2
        if remove_if_unchanged; then
            printf 'BUILD_LOCK_RECLAIMED: removed the stale lock, retrying\n' >&2
            LAST_TOKEN=""
            ANNOUNCED=0
            continue
        fi
        printf 'BUILD_LOCK_WAIT: another process changed the lock while it was being reclaimed\n' >&2
        continue
    fi

    # Busy. Report the holder in full the first time and whenever it changes.
    # This happens before the budget check on purpose: a caller whose startup
    # already consumed the whole budget is still entitled to see who holds the
    # lock, and which holder it saw must not depend on how long this process
    # took to get here.
    if [ "$ANNOUNCED" = 0 ] || [ "$REC_TOKEN" != "$LAST_TOKEN" ]; then
        printf 'BUILD_LOCK_WAIT: %s is busy\n' "$LOCK_PATH" >&2
        print_holder_block "$left"
        ANNOUNCED=1
        LAST_TOKEN=$REC_TOKEN
        LAST_NOTICE=$now
    elif [ $(( now - LAST_NOTICE )) -ge 60 ]; then
        printf 'BUILD_LOCK_WAIT: still waiting on pid %s (%s held, %ss left)\n' \
            "${REC_PID:-?}" "$(fmt_duration "$LOCK_AGE")" "$left" >&2
        LAST_NOTICE=$now
    fi

    if [ "$left" -le 0 ]; then
        printf 'FAIL: build lock %s is still held after %ss\n' "$LOCK_PATH" "$WAIT_SECS" >&2
        print_holder_block 0
        if [ "$LOCK_PID_ALIVE" = 1 ]; then
            printf 'The holder is alive, so the lock is not stale and must not be deleted.\n' >&2
        else
            printf 'The lock could not be verified as live from this host; see the reason above.\n' >&2
        fi
        printf 'If the holder is gone, clear it with:\n' >&2
        clear_hint
        exit 1
    fi

    # Never oversleep the deadline by more than a second.
    if [ "$left" -le 1 ] || [ "$POLL_SECS" = "0" ]; then
        sleep 0.2
    else
        sleep "$POLL_SECS"
    fi
done

# ---------------------------------------------------------------------------
# Run the caller's command and release on any exit path
# ---------------------------------------------------------------------------
"${CMD[@]}" <&0 &
CHILD_PID=$!
wait "$CHILD_PID"
rc=$?
CHILD_PID=""
exit "$rc"
