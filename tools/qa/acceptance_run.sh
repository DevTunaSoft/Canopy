#!/usr/bin/env bash
# One command for one guest acceptance run, in one fixed order, that refuses
# to skip a step silently and refuses to call an incomplete run clean.
#
# Each step runs through run_step(), which gives the step its own output file
# and records its exit code, so a failure names the step and nothing later is
# run. A step's WARN rows are tolerable because the tool itself says so (those
# tools exit 0 on warnings); a non-zero exit from any tool stops the run.
# doctor and preflight are the only steps that can warn without failing.
#
# A skip is not silent: --skip requires --reason, the reason lands in the run
# record, and any skipped step makes the verdict `incomplete`, never `clean`.
# --only runs one step for debugging and records the other four as skipped,
# so a debugging run is incomplete too.
#
# Usage:
#   bash tools/qa/acceptance_run.sh [options]
#
# Steps, always attempted in this order:
#   doctor     tools/doctor.py                  host environment traps
#   preflight  tools/qa/vm_preflight.py         the VM is fit to drive
#   launch     tools/qa/guest_launch.sh         one launch, one ready frame
#   capture    tools/qa/capture_classic_acceptance.sh   states + per-state digests
#   bundle     tools/qa/acceptance_bundle.py    one record, missing named as missing
#
# Options:
#   --dry-run              print the exact command line for every step and
#                          exit; nothing is executed and no file is written.
#                          Works on a host with no VM and no tools installed.
#   --only STEP            run exactly one step and nothing else (debugging)
#   --skip STEP            do not run STEP; requires a following --reason
#   --reason TEXT          reason for the immediately preceding --skip
#   --out-dir DIR          artefacts and step logs (default:
#                          <repo>/out/acceptance-<UTC timestamp>)
#   --record PATH          run record (default: OUT_DIR/acceptance-run.json)
#   --startup-log PATH     passed to the bundle step
#   --before PATH          passed to the bundle step (visual pair)
#   --after PATH           passed to the bundle step (visual pair)
#   --build-sha SHA        passed to the bundle step (default: this repo's HEAD)
#   --doctor-arg ARG       append one argument to the doctor step (repeatable)
#   --preflight-arg ARG    append one argument to the preflight step
#   --launch-arg ARG       append one argument to the launch step
#   --capture-arg ARG      append one argument to the capture step
#   --bundle-arg ARG       append one argument to the bundle step
#   --help                 print this list
#
# Tool versions in the record are SHA-256 digests of the tool files: none of
# the five tools has a --version, and a digest names the exact code that ran.
#
# Environment overrides (useful for a fake PATH in tests):
#   CANOPY_ACCEPTANCE_DOCTOR_TOOL, _PREFLIGHT_TOOL, _LAUNCH_TOOL,
#   _CAPTURE_TOOL, _BUNDLE_TOOL   absolute tool paths
#   CANOPY_ACCEPTANCE_PYTHON      interpreter for the Python tools
#   CANOPY_ACCEPTANCE_BASH        shell for the shell tools
#
# Exit codes: 0 clean, 1 failed, 3 incomplete, 2 usage or IO error.
#
# What a clean record does not prove: the frames show the claimed states, the
# run happened in the guest, the bytes were not altered after hashing, or that
# a human looked at the result. See the record's "cannot_prove" list.

set -uo pipefail

PROG=acceptance-run
SCHEMA=canopy.acceptance-run/1
STEPS=(doctor preflight launch capture bundle)
PROTECTED_CANNOT_PROVE=(
    "the frame shows the claimed state: a valid PNG can show the wrong window"
    "the run was on a guest: a log can name a VM without proof it ran there"
    "bytes were not altered after hashing: this record compares recorded digests"
    "a human looked at it: no part of this record is owner visual acceptance"
)

REPO_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." 2>/dev/null && pwd -P) || {
    printf '%s: error: cannot locate the repository root\n' "$PROG" >&2
    exit 2
}

DRY_RUN=0
ONLY=
OUT_DIR=${CANOPY_ACCEPTANCE_OUT_DIR:-}
RECORD=
STARTUP_LOG=
BEFORE=
AFTER=
BUILD_SHA=
BUNDLE_JSON=

SKIP_doctor=0
SKIP_preflight=0
SKIP_launch=0
SKIP_capture=0
SKIP_bundle=0
SKIP_REASON_doctor=
SKIP_REASON_preflight=
SKIP_REASON_launch=
SKIP_REASON_capture=
SKIP_REASON_bundle=
PENDING_SKIP=

ARGS_doctor=()
ARGS_preflight=()
ARGS_launch=()
ARGS_capture=()
ARGS_bundle=()

SKIPPED_STEPS=()
STEP_JSONS=()
CMD=()
ARTIFACTS=()
TAIL_LINES=()
VERDICT=
RUN_EXIT=0

die() { printf '%s: error: %s\n' "$PROG" "$*" >&2; exit 2; }

usage() { sed -n '/^# Usage:/,/^# Exit codes:/p' "$0" | sed 's/^# \{0,1\}//'; }

is_step() {
    case ${1:-} in
        doctor|preflight|launch|capture|bundle) return 0 ;;
    esac
    return 1
}

is_skipped() {
    local var=SKIP_$1
    [ "${!var}" = 1 ]
}

skip_reason() {
    local var=SKIP_REASON_$1
    printf '%s' "${!var}"
}

skip_kind() {
    local var=SKIP_KIND_$1
    printf '%s' "${!var:-}"
}

set_skip() { # step reason kind
    printf -v "SKIP_$1" '%s' 1
    printf -v "SKIP_REASON_$1" '%s' "$2"
    printf -v "SKIP_KIND_$1" '%s' "$3"
}

take_value() { # option-name remaining-args...
    [ "$2" -ge 2 ] || die "missing value for $1"
    printf '%s' "$3"
}

parse_args() {
    while [ "$#" -gt 0 ]; do
        case $1 in
            --dry-run)   DRY_RUN=1; shift ;;
            --help|-h)   usage; exit 0 ;;
            --only)
                [ "$#" -ge 2 ] || die "missing value for --only"
                [ -z "$ONLY" ] || die "--only accepts one step (already: $ONLY)"
                is_step "$2" || die "unknown step for --only: $2 (steps: ${STEPS[*]})"
                ONLY=$2; shift 2 ;;
            --skip)
                [ "$#" -ge 2 ] || die "missing value for --skip"
                is_step "$2" || die "unknown step for --skip: $2 (steps: ${STEPS[*]})"
                [ "$PENDING_SKIP" != "$2" ] || die "step skipped twice: $2"
                is_skipped "$2" && die "step skipped twice: $2"
                set_skip "$2" "" "--skip"
                PENDING_SKIP=$2; shift 2 ;;
            --reason)
                [ "$#" -ge 2 ] || die "missing value for --reason"
                [ -n "$PENDING_SKIP" ] || die "--reason must follow --skip STEP"
                [ -n "$(skip_reason "$PENDING_SKIP")" ] \
                    && die "--skip $PENDING_SKIP already has a reason"
                [ -n "$2" ] || die "--reason must not be empty"
                printf -v "SKIP_REASON_$PENDING_SKIP" '%s' "$2"
                PENDING_SKIP=; shift 2 ;;
            --out-dir)      OUT_DIR=$(take_value "$1" "$#" "${2:-}"); shift 2 ;;
            --record)       RECORD=$(take_value "$1" "$#" "${2:-}"); shift 2 ;;
            --startup-log)  STARTUP_LOG=$(take_value "$1" "$#" "${2:-}"); shift 2 ;;
            --before)       BEFORE=$(take_value "$1" "$#" "${2:-}"); shift 2 ;;
            --after)        AFTER=$(take_value "$1" "$#" "${2:-}"); shift 2 ;;
            --build-sha)    BUILD_SHA=$(take_value "$1" "$#" "${2:-}"); shift 2 ;;
            --doctor-arg)   ARGS_doctor+=("$(take_value "$1" "$#" "${2:-}")"); shift 2 ;;
            --preflight-arg) ARGS_preflight+=("$(take_value "$1" "$#" "${2:-}")"); shift 2 ;;
            --launch-arg)   ARGS_launch+=("$(take_value "$1" "$#" "${2:-}")"); shift 2 ;;
            --capture-arg)  ARGS_capture+=("$(take_value "$1" "$#" "${2:-}")"); shift 2 ;;
            --bundle-arg)   ARGS_bundle+=("$(take_value "$1" "$#" "${2:-}")"); shift 2 ;;
            *) die "unknown argument: $1 (try --help)" ;;
        esac
    done
}

validate_args() {
    local step reason
    if [ -n "$PENDING_SKIP" ]; then
        die "--skip $PENDING_SKIP requires a reason (--reason TEXT)"
    fi
    for step in "${STEPS[@]}"; do
        if is_skipped "$step"; then
            reason=$(skip_reason "$step")
            [ -n "$reason" ] || die "--skip $step requires a reason (--reason TEXT)"
            if [ "$step" = "$ONLY" ]; then
                die "cannot --skip $ONLY and also --only $ONLY"
            fi
        fi
    done
}

resolve_tools() {
    PYTHON_BIN=${CANOPY_ACCEPTANCE_PYTHON:-}
    if [ -z "$PYTHON_BIN" ]; then
        PYTHON_BIN=$(command -v python3 2>/dev/null || command -v python 2>/dev/null || true)
    fi
    [ -n "$PYTHON_BIN" ] || PYTHON_BIN=python3
    BASH_BIN=${CANOPY_ACCEPTANCE_BASH:-}
    if [ -z "$BASH_BIN" ]; then
        BASH_BIN=$(command -v bash 2>/dev/null || true)
    fi
    [ -n "$BASH_BIN" ] || BASH_BIN=bash
    NATIVE_MODE=${CANOPY_ACCEPTANCE_NATIVE_PATHS:-auto}
    local step
    for step in "${STEPS[@]}"; do
        tool_path "$step"
        to_native "$TOOL_PATH"
        printf -v "TOOLCMD_$step" '%s' "$NATIVE"
    done
}

tool_path() { # sets TOOL_PATH (shell/native-neutral form, for hashing)
    case $1 in
        doctor)    TOOL_PATH=${CANOPY_ACCEPTANCE_DOCTOR_TOOL:-$REPO_ROOT/tools/doctor.py} ;;
        preflight) TOOL_PATH=${CANOPY_ACCEPTANCE_PREFLIGHT_TOOL:-$REPO_ROOT/tools/qa/vm_preflight.py} ;;
        launch)    TOOL_PATH=${CANOPY_ACCEPTANCE_LAUNCH_TOOL:-$REPO_ROOT/tools/qa/guest_launch.sh} ;;
        capture)   TOOL_PATH=${CANOPY_ACCEPTANCE_CAPTURE_TOOL:-$REPO_ROOT/tools/qa/capture_classic_acceptance.sh} ;;
        bundle)    TOOL_PATH=${CANOPY_ACCEPTANCE_BUNDLE_TOOL:-$REPO_ROOT/tools/qa/acceptance_bundle.py} ;;
    esac
}

build_command() { # step; fills CMD
    local step=$1 toolvar=TOOLCMD_$1
    local tool=${!toolvar}
    case $step in
        doctor)
            CMD=("$PYTHON_BIN" "$tool")
            [ ${#ARGS_doctor[@]} -eq 0 ] || CMD+=("${ARGS_doctor[@]}") ;;
        preflight)
            CMD=("$PYTHON_BIN" "$tool")
            [ ${#ARGS_preflight[@]} -eq 0 ] || CMD+=("${ARGS_preflight[@]}") ;;
        launch)
            CMD=("$BASH_BIN" "$tool")
            [ ${#ARGS_launch[@]} -eq 0 ] || CMD+=("${ARGS_launch[@]}") ;;
        capture)
            CMD=("$BASH_BIN" "$tool" --out-dir "$OUT_ARG")
            [ ${#ARGS_capture[@]} -eq 0 ] || CMD+=("${ARGS_capture[@]}") ;;
        bundle)
            CMD=("$PYTHON_BIN" "$tool" \
                --manifest-dir "$OUT_ARG" \
                --json "$BUNDLE_JSON_ARG")
            [ -n "$STARTUP_LOG" ] && CMD+=(--startup-log "$(native_path "$STARTUP_LOG")")
            [ -n "$BEFORE" ] && CMD+=(--before "$(native_path "$BEFORE")")
            [ -n "$AFTER" ] && CMD+=(--after "$(native_path "$AFTER")")
            [ -n "$BUILD_SHA" ] && CMD+=(--build-sha "$BUILD_SHA")
            [ ${#ARGS_bundle[@]} -eq 0 ] || CMD+=("${ARGS_bundle[@]}") ;;
    esac
}

QUOTED=
quote_command() { # sets QUOTED; pure bash, no subshell
    local out= token quoted
    for token in "$@"; do
        quoted=$token
        case $quoted in
            ''|*[!A-Za-z0-9_./:=+@%,-]*)
                quoted=${quoted//\'/\'\\\'\'}
                quoted="'$quoted'" ;;
        esac
        out+="$quoted "
    done
    QUOTED=${out% }
}

JSON=
json_str() { # sets JSON to one quoted JSON string; no output, no subshell
    local s=$1
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    s=${s//$'\n'/\\n}
    s=${s//$'\r'/\\r}
    s=${s//$'\t'/\\t}
    JSON="\"$s\""
}

json_int_or_null() {
    if [ -n "${1:-}" ]; then JSON=$1; else JSON=null; fi
}

file_sha256() {
    local file=$1
    [ -r "$file" ] || return 1
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum -- "$file" 2>/dev/null | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 -- "$file" 2>/dev/null | awk '{print $1}'
    else
        return 1
    fi
}

VERSION_JSON=null
file_sha256() {
    local file=$1
    [ -r "$file" ] || return 1
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum -- "$file" 2>/dev/null | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 -- "$file" 2>/dev/null | awk '{print $1}'
    else
        return 1
    fi
}

# One hash process for all five tool files when all exist, in step order. The
# digest names the exact code that ran; none of the five tools has a --version.
# If a tool is missing, hash the rest one by one so a hash can never be
# attributed to the wrong step.
VERSION_LINES=()
load_tool_versions() {
    local step toolvar tool line all_present=1 sha
    local files=()
    for step in "${STEPS[@]}"; do
        toolvar=TOOLCMD_$step
        tool=${!toolvar}
        files+=("$tool")
        printf -v "VERSION_$step" '%s' ""
        [ -r "$tool" ] || all_present=0
    done
    if [ "$all_present" = 1 ]; then
        if command -v sha256sum >/dev/null 2>&1; then
            mapfile -t VERSION_LINES < <(sha256sum -- "${files[@]}" 2>/dev/null || true)
        elif command -v shasum >/dev/null 2>&1; then
            mapfile -t VERSION_LINES < <(shasum -a 256 -- "${files[@]}" 2>/dev/null || true)
        fi
        local index=0
        for step in "${STEPS[@]}"; do
            line=${VERSION_LINES[$index]:-}
            printf -v "VERSION_$step" '%s' "${line%% *}"
            index=$((index + 1))
        done
        return
    fi
    for step in "${STEPS[@]}"; do
        toolvar=TOOLCMD_$step
        tool=${!toolvar}
        sha=$(file_sha256 "$tool" || true)
        printf -v "VERSION_$step" '%s' "$sha"
    done
}

tool_version_json() { # step; sets VERSION_JSON
    local var sha
    var=VERSION_$1
    sha=${!var:-}
    if [ -n "$sha" ]; then
        json_str "sha256:$sha"
        VERSION_JSON=$JSON
    else
        VERSION_JSON=null
    fi
}

iso_now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

ARGV_JSON=
append_argv_json() { # CMD must already be built in this shell; sets ARGV_JSON
    local out= token
    for token in "${CMD[@]}"; do json_str "$token"; out+="$JSON,"; done
    ARGV_JSON="[${out%,}]"
}

ARTIFACTS_JSON=
artifacts_json() {
    local out= item
    for item in "${ARTIFACTS[@]}"; do json_str "$item"; out+="$JSON,"; done
    ARTIFACTS_JSON="[${out%,}]"
}

TAIL_JSON=
tail_json() {
    local out= line
    for line in "${TAIL_LINES[@]}"; do json_str "$line"; out+="$JSON,"; done
    TAIL_JSON="[${out%,}]"
}

push_step_json() { STEP_JSONS+=("$1"); }

record_skipped() { # step kind reason
    local step=$1 kind=$2 reason=$3 obj
    build_command "$step"
    quote_command "${CMD[@]}"; local command=$QUOTED
    append_argv_json; local argv=$ARGV_JSON
    json_str "$step"; local j_step=$JSON
    json_str "$reason"; local j_reason=$JSON
    json_str "$kind"; local j_kind=$JSON
    json_str "$command"; local j_command=$JSON
    SKIPPED_STEPS+=("$step")
    printf -v obj '{"name":%s,"status":"skipped","exit_code":null,"skip_reason":%s,"skip_kind":%s,"argv":%s,"command":%s,"output":null,"warnings":0,"duration_s":0,"artifacts":[],"tail":[]}' \
        "$j_step" "$j_reason" "$j_kind" "$argv" "$j_command"
    push_step_json "$obj"
}

record_not_run() { # step
    local step=$1 obj
    build_command "$step"
    quote_command "${CMD[@]}"; local command=$QUOTED
    append_argv_json; local argv=$ARGV_JSON
    json_str "$step"; local j_step=$JSON
    json_str "$command"; local j_command=$JSON
    printf -v obj '{"name":%s,"status":"not_run","exit_code":null,"skip_reason":null,"skip_kind":null,"argv":%s,"command":%s,"output":null,"warnings":0,"duration_s":0,"artifacts":[],"tail":[]}' \
        "$j_step" "$argv" "$j_command"
    push_step_json "$obj"
}

record_executed() { # step status rc output warnings duration
    local step=$1 status=$2 rc=$3 output=$4 warnings=$5 duration=$6 obj
    build_command "$step"
    quote_command "${CMD[@]}"; local command=$QUOTED
    append_argv_json; local argv=$ARGV_JSON
    artifacts_json; local artifacts=$ARTIFACTS_JSON
    tail_json; local tail=$TAIL_JSON
    json_str "$step"; local j_step=$JSON
    json_str "$status"; local j_status=$JSON
    json_int_or_null "$rc"; local j_rc=$JSON
    to_native "$output"; json_str "$NATIVE"; local j_output=$JSON
    json_str "$command"; local j_command=$JSON
    printf -v obj '{"name":%s,"status":%s,"exit_code":%s,"skip_reason":null,"skip_kind":null,"argv":%s,"command":%s,"output":%s,"warnings":%s,"duration_s":%s,"artifacts":%s,"tail":%s}' \
        "$j_step" "$j_status" "$j_rc" "$argv" "$j_command" "$j_output" \
        "$warnings" "$duration" "$artifacts" "$tail"
    push_step_json "$obj"
}

print_failure_tail() { # step rc output
    printf '%s: FAILED at step %s (exit %s); refusing to continue\n' \
        "$PROG" "$1" "$2" >&2
    printf '%s: last 10 lines of %s\n' "$PROG" "$3" >&2
    if [ -s "$3" ]; then
        tail -n 10 "$3" | sed 's/^/  /' >&2
    else
        printf '  (no output)\n' >&2
    fi
}

run_step() { # step; sets STEP_RC
    local step=$1 toolvar tool output start duration warnings=0 line
    toolvar=TOOLCMD_$step
    tool=${!toolvar}
    output=$OUT_DIR/$step.log
    ARTIFACTS=()
    TAIL_LINES=()
    build_command "$step"
    quote_command "${CMD[@]}"
    printf '%s: step %s: %s\n' "$PROG" "$step" "$QUOTED"
    start=$SECONDS
    STEP_RC=0
    if [ ! -r "$tool" ]; then
        printf '%s: error: tool not found: %s\n' "$PROG" "$tool" >"$output" 2>&1
        STEP_RC=127
    else
        "${CMD[@]}" >"$output" 2>&1 || STEP_RC=$?
    fi
    duration=$((SECONDS - start))
    warnings=$(grep -cE '(^|[[:space:]])WARN([[:space:]]|$)' "$output" 2>/dev/null || true)
    [ -n "$warnings" ] || warnings=0
    while IFS= read -r line; do
        line=${line%$'\r'}
        TAIL_LINES+=("$line")
    done < <(tail -n 10 "$output" 2>/dev/null)
    to_native "$output"; ARTIFACTS+=("$NATIVE")
    case $step in
        capture)
            if [ -f "$OUT_DIR/manifest.json" ]; then
                to_native "$OUT_DIR/manifest.json"; ARTIFACTS+=("$NATIVE")
            fi ;;
        bundle)
            if [ -f "$BUNDLE_JSON" ]; then
                to_native "$BUNDLE_JSON"; ARTIFACTS+=("$NATIVE")
            fi ;;
    esac
    STEP_OUTPUT=$output
    STEP_WARNINGS=$warnings
    STEP_DURATION=$duration
}

print_dry_run() {
    local step
    printf '%s: dry run, %d steps in fixed order; nothing is executed\n' \
        "$PROG" "${#STEPS[@]}"
    for step in "${STEPS[@]}"; do
        if is_skipped "$step"; then
            printf '%s: (skipped: %s)\n' "$step" "$(skip_reason "$step")"
            continue
        fi
        if [ -n "$ONLY" ] && [ "$step" != "$ONLY" ]; then
            printf '%s: (not selected by --only %s)\n' "$step" "$ONLY"
            continue
        fi
        build_command "$step"
        quote_command "${CMD[@]}"
        printf '%s: %s\n' "$step" "$QUOTED"
    done
}

emit_record() {
    local steps_json= item step skips_json= versions_json= cannot= line
    local j_step j_reason j_only j_schema j_generated j_verdict
    local j_out j_record j_root j_branch j_head j_tool
    for item in "${STEP_JSONS[@]}"; do steps_json+="$item,"; done
    steps_json="[${steps_json%,}]"
    load_tool_versions
    for step in "${STEPS[@]}"; do
        json_str "$step"; j_step=$JSON
        skips_json+="$j_step:"
        if is_skipped "$step"; then
            local rvar=SKIP_REASON_$step
            json_str "${!rvar}"; skips_json+="$JSON,"
        elif [ -n "$ONLY" ] && [ "$step" != "$ONLY" ]; then
            json_str "not selected by --only $ONLY"; skips_json+="$JSON,"
        else
            skips_json+="null,"
        fi
        tool_version_json "$step"
        versions_json+="$j_step:$VERSION_JSON,"
    done
    skips_json="{${skips_json%,}}"
    versions_json="{${versions_json%,}}"
    for line in "${PROTECTED_CANNOT_PROVE[@]}"; do
        json_str "$line"; cannot+="$JSON,"
    done
    cannot="[${cannot%,}]"
    json_str "$SCHEMA"; j_schema=$JSON
    json_str "tools/qa/acceptance_run.sh"; j_tool=$JSON
    json_str "$(iso_now)"; j_generated=$JSON
    json_or_null "$ONLY"; j_only=$JSON
    json_str "$VERDICT"; j_verdict=$JSON
    json_str "$OUT_ARG"; j_out=$JSON
    json_str "$RECORD_ARG"; j_record=$JSON
    json_str "$REPO_ROOT"; j_root=$JSON
    json_or_null "$BRANCH"; j_branch=$JSON
    json_or_null "$HEAD_SHA"; j_head=$JSON
    printf '{\n'
    printf '  "schema": %s,\n' "$j_schema"
    printf '  "tool": %s,\n' "$j_tool"
    printf '  "generated_at": %s,\n' "$j_generated"
    printf '  "dry_run": false,\n'
    printf '  "only": %s,\n' "$j_only"
    printf '  "verdict": %s,\n' "$j_verdict"
    printf '  "exit_code": %s,\n' "$RUN_EXIT"
    printf '  "out_dir": %s,\n' "$j_out"
    printf '  "record": %s,\n' "$j_record"
    printf '  "repo_root": %s,\n' "$j_root"
    printf '  "branch": %s,\n' "$j_branch"
    printf '  "head": %s,\n' "$j_head"
    printf '  "tool_versions": %s,\n' "$versions_json"
    printf '  "skips": %s,\n' "$skips_json"
    printf '  "steps": %s,\n' "$steps_json"
    printf '  "cannot_prove": %s\n' "$cannot"
    printf '}\n'
}

json_or_null() {
    if [ -n "${1:-}" ]; then json_str "$1"; else JSON=null; fi
}

git_field() { # args...
    command -v git >/dev/null 2>&1 || return 1
    git -C "$REPO_ROOT" "$@" 2>/dev/null
}

# A path a native Windows program can open. Under git-bash/Cygwin an MSYS path
# such as /c/Users/x is not understood by python.exe or VBoxManage.exe, so
# command arguments use the mixed form (C:/Users/x) that bash and native tools
# both accept. On a POSIX host this is the identity. Set
# CANOPY_ACCEPTANCE_NATIVE_PATHS=0 to turn conversion off (tests and hosts
# where the supplied paths are already native).
NATIVE=
to_native() {
    local path=$1 converted
    case ${NATIVE_MODE:-auto} in
        0|off|no) NATIVE=$path; return ;;
    esac
    NATIVE=$path
    if command -v cygpath >/dev/null 2>&1; then
        converted=$(cygpath -m -- "$path" 2>/dev/null || true)
        [ -z "$converted" ] || NATIVE=$converted
    fi
}
native_path() { to_native "$1"; printf '%s' "$NATIVE"; }

finalize() {
    if [ "$RUN_FAILED" = 1 ]; then
        VERDICT=failed; RUN_EXIT=1
    elif [ "$RUN_INCOMPLETE" = 1 ] || [ "${#SKIPPED_STEPS[@]}" -gt 0 ]; then
        VERDICT=incomplete; RUN_EXIT=3
    else
        VERDICT=clean; RUN_EXIT=0
    fi
}

main() {
    parse_args "$@"
    validate_args

    if [ -z "$OUT_DIR" ]; then
        OUT_DIR=$REPO_ROOT/out/acceptance-$(date -u +%Y%m%dT%H%M%SZ)
    fi
    BUNDLE_JSON=$OUT_DIR/acceptance-bundle.json
    [ -n "$RECORD" ] || RECORD=$OUT_DIR/acceptance-run.json
    resolve_tools
    to_native "$OUT_DIR"; OUT_ARG=$NATIVE
    to_native "$BUNDLE_JSON"; BUNDLE_JSON_ARG=$NATIVE
    to_native "$RECORD"; RECORD_ARG=$NATIVE

    if [ "$DRY_RUN" = 1 ]; then
        print_dry_run
        return 0
    fi

    mkdir -p -- "$OUT_DIR" || die "cannot create out dir: $OUT_DIR"
    mkdir -p -- "$(dirname -- "$RECORD")" || die "cannot create record dir for: $RECORD"

    if [ -z "$BUILD_SHA" ]; then
        BUILD_SHA=$(git_field rev-parse HEAD || true)
    fi
    BRANCH=$(git_field rev-parse --abbrev-ref HEAD || true)
    HEAD_SHA=$(git_field rev-parse HEAD || true)

    RUN_FAILED=0
    RUN_INCOMPLETE=0
    local stopped_at= step
    for step in "${STEPS[@]}"; do
        if is_skipped "$step"; then
            build_command "$step"
            record_skipped "$step" "$(skip_kind "$step")" "$(skip_reason "$step")"
            printf '%s: step %s skipped: %s\n' "$PROG" "$step" "$(skip_reason "$step")"
            continue
        fi
        if [ -n "$ONLY" ] && [ "$step" != "$ONLY" ]; then
            build_command "$step"
            record_skipped "$step" "--only" "not selected by --only $ONLY"
            continue
        fi
        run_step "$step"
        if [ "$STEP_RC" -eq 0 ]; then
            record_executed "$step" passed "$STEP_RC" "$STEP_OUTPUT" \
                "$STEP_WARNINGS" "$STEP_DURATION"
            printf '%s: step %s passed (exit 0, %s warning(s), %ss)\n' \
                "$PROG" "$step" "$STEP_WARNINGS" "$STEP_DURATION"
        elif [ "$step" = bundle ] && [ "$STEP_RC" -eq 3 ]; then
            record_executed "$step" incomplete "$STEP_RC" "$STEP_OUTPUT" \
                "$STEP_WARNINGS" "$STEP_DURATION"
            RUN_INCOMPLETE=1
            printf '%s: step bundle is incomplete (exit 3): at least one part is missing or unverified\n' "$PROG" >&2
        else
            record_executed "$step" failed "$STEP_RC" "$STEP_OUTPUT" \
                "$STEP_WARNINGS" "$STEP_DURATION"
            RUN_FAILED=1
            stopped_at=$step
            print_failure_tail "$step" "$STEP_RC" "$STEP_OUTPUT"
            break
        fi
    done

    if [ "$RUN_FAILED" = 1 ]; then
        local skipping=0
        for step in "${STEPS[@]}"; do
            if [ "$skipping" = 1 ]; then
                if is_skipped "$step"; then
                    build_command "$step"
                    record_skipped "$step" "$(skip_kind "$step")" "$(skip_reason "$step")"
                else
                    build_command "$step"
                    record_not_run "$step"
                fi
            fi
            [ "$step" = "$stopped_at" ] && skipping=1
        done
    fi

    finalize
    emit_record >"$RECORD" || die "cannot write run record: $RECORD"

    case $VERDICT in
        clean)
            printf '%s: verdict clean: all %d steps passed\n' "$PROG" "${#STEPS[@]}" ;;
        failed)
            printf '%s: verdict failed at step %s; record: %s\n' "$PROG" "$stopped_at" "$RECORD" >&2 ;;
        incomplete)
            printf '%s: verdict incomplete: %d step(s) skipped; record: %s\n' \
                "$PROG" "${#SKIPPED_STEPS[@]}" "$RECORD" >&2 ;;
    esac
    printf '%s: record written: %s\n' "$PROG" "$RECORD"
    return "$RUN_EXIT"
}

main "$@"
