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
#     busy) and is reclaimed automatically, with the reason printed. Reclaim is
#     an event (the dead owner was observed), never "wait for the budget to
#     expire", and it is attempted a bounded number of times.
#   * Liveness is probed with kill(0)/proc/ps, and the ps fallback is bounded by
#     --probe-timeout through a Python deadline wrapper (no GNU `timeout`, which
#     is absent on the Windows host). A probe that cannot answer in time is
#     reported as unverifiable (a named failure), never treated as alive or as
#     dead, and never allowed to outlive the caller's --wait budget by more than
#     one probe.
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
#   --probe-timeout SECS        ceiling for one liveness probe of the owner pid
#                               (default 5; 0 disables the ceiling and is only
#                               for reproducing the unbounded probe)
#   --status                    print lock state and holder, exit 0
#   --clear                     remove the lock only if it is stale; refuses
#                               (exit 1) while the owner is alive
#   -h, --help                  this text
#
# Environment (flag wins when both are given):
#   CANOPY_BUILD_LOCK, CANOPY_BUILD_LOCK_WAIT, CANOPY_BUILD_LOCK_POLL,
#   CANOPY_BUILD_LOCK_MAX_AGE, CANOPY_BUILD_LOCK_UNRECORDED_STALE_AFTER,
#   CANOPY_BUILD_LOCK_PROBE_TIMEOUT
#
# Exit status: the command's own status when the lock was acquired; 1 when the
# lock could not be acquired in the wait budget, when the owner could not be
# verified within --probe-timeout (BUILD_LOCK_PROBE_TIMEOUT), or when a stale
# lock kept changing under every reclaim attempt (BUILD_LOCK_RECLAIM_FAILED);
# 2 on usage error.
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

SELF=${BASH_SOURCE[0]}
case "$SELF" in
    */*) : ;;                      # invoked with a path: no fork needed
    *) SELF=$(command -v -- "$SELF" 2>/dev/null || printf '%s' "$SELF") ;;
esac
# The environment on this host exports HOSTNAME with a trailing newline, so it
# is stripped before it is written into a record that is parsed line by line.
HOSTNAME_NOW=${HOSTNAME:-$(hostname 2>/dev/null || echo unknown)}
HOSTNAME_NOW=${HOSTNAME_NOW%%$'\n'*}
HOSTNAME_NOW=${HOSTNAME_NOW%%$'\r'*}
HOSTNAME_NOW=${HOSTNAME_NOW// /}
[ -n "$HOSTNAME_NOW" ] || HOSTNAME_NOW=$(hostname 2>/dev/null || echo unknown)
# Assign a clock reading without forking (every external `date` costs ~0.45s on
# this host and the wait loop samples the clock on both sides of an assessment).
read_clock() {
    printf -v "$1" '%(%s)T' -1
}

NOW=0
read_clock NOW

LOCK_PATH=${CANOPY_BUILD_LOCK:-${HOME:-.}/scratch/build.lock}
WAIT_SECS=${CANOPY_BUILD_LOCK_WAIT:-1800}
POLL_SECS=${CANOPY_BUILD_LOCK_POLL:-5}
MAX_AGE=${CANOPY_BUILD_LOCK_MAX_AGE:-21600}
UNRECORDED_STALE_AFTER=${CANOPY_BUILD_LOCK_UNRECORDED_STALE_AFTER:-120}
PROBE_TIMEOUT=${CANOPY_BUILD_LOCK_PROBE_TIMEOUT:-5}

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
  --probe-timeout SECS        ceiling for one liveness probe of the owner pid
                              (default 5); a probe that cannot answer in time is
                              reported as unverifiable, never as alive or dead
  --status                    print lock state and holder, exit 0
  --clear                     remove the lock only if it is stale; refuses a
                              live lock
  -h, --help                  this text

Environment: CANOPY_BUILD_LOCK, CANOPY_BUILD_LOCK_WAIT,
CANOPY_BUILD_LOCK_POLL, CANOPY_BUILD_LOCK_MAX_AGE,
CANOPY_BUILD_LOCK_UNRECORDED_STALE_AFTER, CANOPY_BUILD_LOCK_PROBE_TIMEOUT.

Exit status: the command's own status once the lock is held; 1 when the lock
could not be acquired within the wait budget, when the owner could not be
verified within --probe-timeout, or when a stale lock kept changing under every
reclaim attempt; 2 on usage error.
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
        --probe-timeout) [ $# -ge 2 ] || usage_error "--probe-timeout needs seconds"; PROBE_TIMEOUT=$2; require_uint --probe-timeout "$2"; shift 2 ;;
        --probe-timeout=*) PROBE_TIMEOUT=${1#*=}; require_uint --probe-timeout "$PROBE_TIMEOUT"; shift ;;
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
require_uint --probe-timeout "$PROBE_TIMEOUT"
case "$POLL_SECS" in
    ''|*[!0-9.]*) usage_error "--poll expects seconds (may be fractional), got '$POLL_SECS'" ;;
esac

if [ "$MODE" = run ] && [ ${#CMD[@]} -eq 0 ]; then
    usage_error "no command given (use -- COMMAND [ARG...])"
fi

# ---------------------------------------------------------------------------
# Time and formatting helpers
# (read_clock is defined at the top, before NOW is first sampled)
# ---------------------------------------------------------------------------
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
#
# The `ps -W` fallback is an external process, and on a loaded Windows host it
# can take minutes or wedge: it is the one probe that is not a syscall. It is
# therefore run under a small Python deadline wrapper (PROBE_WRAPPER_PY), which
# is portable here -- `timeout` on this host is Windows timeout.exe and rejects
# GNU syntax -- and answers one of four things:
#
#   alive       kill(0), /proc, or a bounded ps listing contains the pid
#   dead        every probe answered and none contains the pid
#   unknown     the ps probe did not answer within PROBE_TIMEOUT (or failed)
#   unreadable  the pid in the lock record is not a number at all
#
# "unknown" is never collapsed into alive or dead: breaking a live build is the
# worst outcome, and waiting forever on a wedged ps is the second worst. The
# caller reports it and fails by name at its deadline.
# ---------------------------------------------------------------------------
# Portable bounded probe. GNU `timeout` is not installed in the pinned ucrt64
# toolchain; the `timeout` on PATH is Windows timeout.exe, which rejects GNU
# syntax and exits 1. This wrapper owns the deadline in Python and returns GNU
# timeout's 124 deadline code, so the four-way probe result below keeps exactly
# the same meaning on every host. ps is started through bash so a PATH-provided
# ps (the settled/wedged test shims included) resolves the same way as everywhere
# else in this script; a native Windows python would otherwise find ps.exe.
PROBE_WRAPPER_PY='
import os, shutil, subprocess, sys

deadline = float(sys.argv[1])
# The BASH variable in bash is a POSIX path a native Windows python cannot open;
# resolve bash from this process PATH (a native path) instead.
shell = shutil.which("bash") or os.environ.get("BASH") or "/bin/sh"
argv = [shell] + sys.argv[2:]
try:
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
except OSError:
    sys.exit(127)
try:
    out, _ = proc.communicate(timeout=deadline)
except subprocess.TimeoutExpired:
    if os.name == "nt":
        killer = shutil.which("taskkill")
        if killer:
            try:
                kp = subprocess.Popen(
                    [killer, "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                kp.communicate(timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.communicate(timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass
    sys.exit(124)
sys.stdout.buffer.write(out)
sys.exit(proc.returncode)
'

PROBE_STATE=""
PROBE_REASON=""

ps_lists_pid() {
    local pid=$1 out rc
    # Deterministic liveness-probe injection. On Git-for-Windows hosts a shim
    # prepended to PATH is reordered after /usr/bin, so `ps -W` reaches the real
    # binary and a wedged/dead owner is answered immediately instead of timing
    # out. An explicit binary name removes that ambiguity; the four-way result
    # contract (alive/dead/unknown/unreadable) is unchanged.
    local ps_cmd='exec ps -W'
    if [ -n "${CANOPY_BUILD_LOCK_PS:-}" ]; then
        ps_cmd="exec \"$CANOPY_BUILD_LOCK_PS\" -W"
    fi
    command -v ps >/dev/null 2>&1 || {
        PROBE_STATE=unknown
        PROBE_REASON="no ps on PATH, so pid $pid cannot be verified from this host"
        return 0
    }
    if [ "${PROBE_TIMEOUT:-0}" -gt 0 ]; then
        command -v python3 >/dev/null 2>&1 || {
            PROBE_STATE=unknown
            PROBE_REASON="no python3 command, so the ps probe for pid $pid cannot be bounded"
            return 0
        }
        out=$(python3 -c "$PROBE_WRAPPER_PY" "$PROBE_TIMEOUT" -c "$ps_cmd" 2>/dev/null)
        rc=$?
        case "$rc" in
            0) ;;
            124|137)
                PROBE_STATE=unknown
                PROBE_REASON="the liveness probe for pid $pid did not answer within ${PROBE_TIMEOUT}s, so it cannot be verified from this host"
                return 0
                ;;
            *)
                PROBE_STATE=unknown
                PROBE_REASON="the liveness probe for pid $pid failed (ps exited $rc), so it cannot be verified from this host"
                return 0
                ;;
        esac
        # Field 4 of `ps -W` is the WINPID, which is what a native Windows pid
        # in a lock record is. Parsed in bash: an awk spawn costs ~0.45s here.
        PROBE_STATE=dead
        while read -r _p _pp _pg winpid _rest; do
            if [ "$winpid" = "$pid" ]; then
                PROBE_STATE=alive
                break
            fi
        done <<<"$out"
        return 0
    fi
    # Reached only when PROBE_TIMEOUT=0, i.e. the caller explicitly asked for
    # the old unbounded probe (the negative-control test uses this on purpose).
    PROBE_STATE=dead
    while read -r _p _pp _pg winpid _rest; do
        if [ "$winpid" = "$pid" ]; then
            PROBE_STATE=alive
            break
        fi
    done < <(
        if [ -n "${CANOPY_BUILD_LOCK_PS:-}" ]; then
            "$CANOPY_BUILD_LOCK_PS" -W 2>/dev/null
        else
            ps -W 2>/dev/null
        fi
    )
    return 0
}

# Sets PROBE_STATE / PROBE_REASON. Never blocks longer than PROBE_TIMEOUT
# (plus one kill(0) syscall), whatever the ps implementation does.
pid_probe() {
    local pid=$1
    PROBE_STATE=dead
    PROBE_REASON=""
    case "$pid" in
        ''|*[!0-9]*)
            PROBE_STATE=unreadable
            PROBE_REASON="owner pid '$pid' in the lock record is not a number"
            return 0
            ;;
    esac
    [ "$pid" -gt 0 ] 2>/dev/null || {
        PROBE_STATE=unreadable
        PROBE_REASON="owner pid '$pid' in the lock record is not a positive pid"
        return 0
    }
    kill -0 "$pid" 2>/dev/null && { PROBE_STATE=alive; return 0; }
    [ -d "/proc/$pid" ] && { PROBE_STATE=alive; return 0; }
    ps_lists_pid "$pid"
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
        # Legacy tag written by older callers: "<name> <pid> <iso>". The first
        # line and the numeric field are taken with builtins: `head` and `awk`
        # are two process spawns per read on a host where a spawn costs ~1s.
        local first="" field
        { IFS= read -r first; } <"$LOCK_PATH" 2>/dev/null || true
        case "$first" in
            *pid=*) : ;;
            *)
                local n=0
                for field in $first; do
                    n=$(( n + 1 ))
                    # Field 1 is the tag name, never the pid.
                    [ "$n" -gt 1 ] || continue
                    case "$field" in
                        ''|*[!0-9]*) : ;;
                        *) REC_PID=$field; REC_LEGACY=1; break ;;
                    esac
                done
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

    pid_probe "$REC_PID"
    case "$PROBE_STATE" in
        unreadable)
            LOCK_STATE=stale
            LOCK_STALE_BY=owner_unreadable
            LOCK_REASON="$PROBE_REASON, so it cannot name a running process"
            return 0
            ;;
        unknown)
            # Never break a lock whose owner cannot be verified, and never spin
            # on the probe: the acquire loop re-checks its deadline around this.
            LOCK_STATE=unknown
            LOCK_STALE_BY=probe_unverified
            LOCK_REASON="$PROBE_REASON; the lock is not broken while its owner cannot be verified"
            return 0
            ;;
        alive)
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
            ;;
    esac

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
        elif [ "$PROBE_STATE" = alive ]; then
            printf '%s (alive)' "$REC_PID"
        elif [ "$PROBE_STATE" = unknown ]; then
            # Never claim liveness that was not observed.
            printf '%s (unverified: %s)' "$REC_PID" "${PROBE_REASON:-probe did not answer}"
        elif [ "$PROBE_STATE" = unreadable ]; then
            printf '%s (unreadable pid)' "$REC_PID"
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
        unknown)
            printf '  reason:      %s\n' "$LOCK_REASON"
            print_holder_block
            printf '  the owner cannot be verified, so the lock is neither free nor reclaimable\n'
            printf '  re-check with: bash %s --status --lock %s\n' "$SELF" "$LOCK_PATH"
            ;;
    esac
    exit 0
}

# Remove the lock only if its contents did not change between the staleness
# decision and the removal, so a fresh holder that won the race is not deleted.
# Both samples are read with one bash builtin each: a `cksum` spawn per sample
# costs about a second on a loaded host, and the comparison only needs bytes.
remove_if_unchanged() {
    local before="" after=""
    [ -r "$LOCK_PATH" ] || return 1
    IFS= read -r -d '' before <"$LOCK_PATH" 2>/dev/null || true
    sleep 0.05 2>/dev/null || sleep 1
    [ -r "$LOCK_PATH" ] || return 1
    IFS= read -r -d '' after <"$LOCK_PATH" 2>/dev/null || true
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
    # While the lock exists, link(2) is guaranteed to fail; checking first
    # keeps each waiting poll from paying for two process spawns.
    [ -e "$LOCK_PATH" ] && return 1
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
    local line held=""
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            token=*) held=$line; break ;;
        esac
    done <"$LOCK_PATH" 2>/dev/null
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
        unknown)
            printf 'REFUSED: BUILD_LOCK_PROBE_TIMEOUT: the owner of %s could not be verified\n' "$LOCK_PATH" >&2
            printf '  probe:       %s\n' "$LOCK_REASON" >&2
            print_holder_block
            printf 'An unverifiable lock is never broken; re-run --status once the probe answers.\n' >&2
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

# The directory is usually the caller's own scratch dir and already exists, so
# test it with a builtin first: `dirname` plus `mkdir` are two spawns per call.
LOCK_DIR=${LOCK_PATH%/*}
[ "$LOCK_DIR" = "$LOCK_PATH" ] && LOCK_DIR="."
[ -d "$LOCK_DIR" ] \
    || mkdir -p -- "$LOCK_DIR" 2>/dev/null \
    || die "cannot create lock directory for $LOCK_PATH"

DEADLINE=$(( NOW + WAIT_SECS ))
LAST_TOKEN=""
LAST_NOTICE=0
ANNOUNCED=0
RECLAIM_ATTEMPTS=0
# A stale lock that changes under every removal attempt is not going to be
# reclaimed by trying again harder; name the failure instead of spinning.
MAX_RECLAIM_ATTEMPTS=3

sleep_poll() {
    if [ "$POLL_SECS" = "0" ]; then
        sleep 0.2
    else
        sleep "$POLL_SECS"
    fi
}

# The one exit that says "I did not get the lock within the budget". `probe`
# adds the named liveness failure, so an unverifiable owner is never reported
# as a plain timeout.
fail_wait() {
    local probe=${1:-}
    if [ -n "$probe" ]; then
        printf 'FAIL: BUILD_LOCK_PROBE_TIMEOUT: %s\n' "$LOCK_REASON" >&2
    fi
    printf 'FAIL: build lock %s is still held after %ss\n' "$LOCK_PATH" "$WAIT_SECS" >&2
    print_holder_block 0
    if [ "$LOCK_PID_ALIVE" = 1 ]; then
        printf 'The holder is alive, so the lock is not stale and must not be deleted.\n' >&2
    elif [ "$LOCK_STATE" = unknown ]; then
        printf 'The holder could not be verified from this host; the lock is not deleted.\n' >&2
    else
        printf 'The lock could not be verified as live from this host; see the reason above.\n' >&2
    fi
    printf 'If the holder is gone, clear it with:\n' >&2
    clear_hint
    exit 1
}

while :; do
    read_clock NOW
    if try_create_lock; then
        LOCK_ACQUIRED=1
        printf 'BUILD_LOCK_ACQUIRED: %s (pid %s)\n' "$LOCK_PATH" "$$" >&2
        break
    fi

    # Bounded: one liveness probe at most, and only the ps fallback costs time.
    assess_lock
    read_clock now
    left=$(( DEADLINE - now ))
    [ "$left" -lt 0 ] && left=0

    if [ "$LOCK_STATE" = stale ]; then
        printf 'BUILD_LOCK_STALE: %s\n' "$LOCK_PATH" >&2
        printf '  stale:       %s\n' "$LOCK_REASON" >&2
        if remove_if_unchanged; then
            printf 'BUILD_LOCK_RECLAIMED: removed the stale lock, retrying\n' >&2
            LAST_TOKEN=""
            ANNOUNCED=0
            RECLAIM_ATTEMPTS=0
            # The retry re-checks the budget at the top of the loop, so a
            # reclaim that consumed it cannot loop unaccounted.
            continue
        else
            RECLAIM_ATTEMPTS=$(( RECLAIM_ATTEMPTS + 1 ))
            if [ "$RECLAIM_ATTEMPTS" -ge "$MAX_RECLAIM_ATTEMPTS" ]; then
                printf 'FAIL: BUILD_LOCK_RECLAIM_FAILED: the stale lock %s changed under %d removal attempts; another process keeps replacing it\n' \
                    "$LOCK_PATH" "$RECLAIM_ATTEMPTS" >&2
                print_holder_block 0
                clear_hint
                exit 1
            fi
            printf 'BUILD_LOCK_WAIT: another process changed the lock while it was being reclaimed (attempt %d of %d)\n' \
                "$RECLAIM_ATTEMPTS" "$MAX_RECLAIM_ATTEMPTS" >&2
        fi
    else
        # Busy or unverifiable. Report the holder in full the first time and
        # whenever it changes. This happens before the budget check on purpose:
        # a caller whose startup already consumed the whole budget is still
        # entitled to see who holds the lock.
        if [ "$ANNOUNCED" = 0 ] || [ "$REC_TOKEN" != "$LAST_TOKEN" ]; then
            if [ "$LOCK_STATE" = unknown ]; then
                printf 'BUILD_LOCK_WAIT: %s is held by an owner that cannot be verified\n' "$LOCK_PATH" >&2
            else
                printf 'BUILD_LOCK_WAIT: %s is busy\n' "$LOCK_PATH" >&2
            fi
            print_holder_block "$left"
            ANNOUNCED=1
            LAST_TOKEN=$REC_TOKEN
            LAST_NOTICE=$now
        elif [ $(( now - LAST_NOTICE )) -ge 60 ]; then
            printf 'BUILD_LOCK_WAIT: still waiting on pid %s (%s held, %ss left)\n' \
                "${REC_PID:-?}" "$(fmt_duration "$LOCK_AGE")" "$left" >&2
            LAST_NOTICE=$now
        fi
    fi

    if [ "$left" -le 0 ]; then
        if [ "$LOCK_STATE" = unknown ]; then
            fail_wait probe
        fi
        fail_wait
    fi

    sleep_poll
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
