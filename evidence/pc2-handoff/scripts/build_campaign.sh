#!/usr/bin/env bash
# build_campaign.sh -- pinned Classic Linux build campaign.
#
# Intended host: Kubuntu 26.04.1 Plasma 6 guest, 2 parallel build jobs.
# The source tree is treated as read-only: every log, build tree and evidence
# file is written under --evidence-dir. No install, no network, no git writes,
# no VM action, no merge, no release. Nothing here invents a package version.
#
# Verdict honesty: a step is PASS only when its process actually ran and exited
# 0. Steps that never ran are recorded NOT_RUN, never PASS. The campaign prints
# CAMPAIGN PASS only when every required step is PASS.
#
# Usage:
#   bash build_campaign.sh \
#     --source /home/canopy/CDX-src \
#     --evidence-dir /home/canopy/evidence/campaign-1 \
#     [--repro]

set -euo pipefail
# rustup installs cargo/rustc into ~/.cargo/bin, which a non-login ssh shell
# does not source. Add it explicitly so the pinned Rust toolchain is visible.
export PATH="$HOME/.cargo/bin:$PATH"

# The one commit this campaign is allowed to build. Never inferred from a
# branch name, a doc, or the worktree. A differing HEAD fails closed.
PIN_SHA='812e720f0a1d3b655b3d090b4ba962a9e6589f6c'
JOBS=2
STEPS_ORDER="pin_check toolchain configure build binary_hash repro foundation_gate rust_tests qt_tests"

SOURCE=""
EVIDENCE=""
DO_REPRO=0
RUN_ID=""
CAMPAIGN_LOG=""
STEPS_TSV=""
TOOLCHAIN_FILE=""
COMMANDS_FILE=""
BINARY_SHA=""
FINAL_STATUS="1"

usage() {
    cat <<'EOF'
Usage: bash build_campaign.sh --source DIR --evidence-dir DIR [--repro]

  --source DIR        clean checkout of integration/canopy-plasma6-20261127
                      (must be exactly at 812e720f0a1d3b655b3d090b4ba962a9e6589f6c)
  --evidence-dir DIR  scratch directory for all logs, build trees and the JSON
                      evidence manifest; must be outside --source
  --repro             optional second clean build; compares binary SHA-256 to
                      the first pass (recorded NOT_RUN when not requested)
  -h, --help          this text

All outputs go under --evidence-dir. Two parallel jobs are fixed by the
campaign specification; there is no --jobs override.
EOF
}

die_usage() {
    printf 'FAIL: %s\n' "$*" >&2
    usage >&2
    exit 2
}

while [ $# -gt 0 ]; do
    case "$1" in
        --source) SOURCE=${2:-}; shift 2 ;;
        --evidence-dir) EVIDENCE=${2:-}; shift 2 ;;
        --repro) DO_REPRO=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die_usage "unknown argument: $1" ;;
    esac
done

[ -n "$SOURCE" ] || die_usage "--source is required"
[ -n "$EVIDENCE" ] || die_usage "--evidence-dir is required"
case "$PIN_SHA" in
    *[!0-9a-f]*|"") printf 'FAIL: campaign pin is not 40 lowercase hex\n' >&2; exit 2 ;;
esac
[ "${#PIN_SHA}" -eq 40 ] || die_usage "campaign pin is not 40 hex characters"

# Resolve both paths before deciding containment, and refuse to write inside
# the source worktree.
[ -d "$SOURCE" ] || die_usage "source is not a directory: $SOURCE"
SOURCE=$(cd -- "$SOURCE" && pwd -P)
mkdir -p -- "$EVIDENCE" || die_usage "cannot create evidence dir: $EVIDENCE"
EVIDENCE=$(cd -- "$EVIDENCE" && pwd -P)
case "$EVIDENCE/" in
    "$SOURCE/"*) die_usage "evidence dir must be outside the source worktree" ;;
esac
[ -f "$SOURCE/prototype/classic/CMakeLists.txt" ] || die_usage "not a Canopy checkout: $SOURCE"
[ -f "$SOURCE/tools/check_foundation.py" ] || die_usage "missing tools/check_foundation.py"
[ -d "$SOURCE/rust" ] || die_usage "missing rust/ workspace"

RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-$$"
CAMPAIGN_LOG="$EVIDENCE/${RUN_ID}-campaign.log"
STEPS_TSV="$EVIDENCE/${RUN_ID}-steps.tsv"
TOOLCHAIN_FILE="$EVIDENCE/${RUN_ID}-toolchain.txt"
COMMANDS_FILE="$EVIDENCE/${RUN_ID}-commands.txt"
BUILD_DIR="$EVIDENCE/build"
: >"$CAMPAIGN_LOG"
: >"$STEPS_TSV"
: >"$TOOLCHAIN_FILE"
: >"$COMMANDS_FILE"

# Reproducible-environment settings, exported to every child process.
export SOURCE_DATE_EPOCH=0 TZ=UTC LANG=C
export QT_QPA_PLATFORM=offscreen QT_LOGGING_TO_CONSOLE=1 QT_FORCE_STDERR_LOGGING=1

say() {
    printf '%s %s\n' "$(date -u +%Y%m%dT%H%M%SZ)" "$*" | tee -a "$CAMPAIGN_LOG"
}

# Run one named step, capture its combined output to a timestamped log, and
# record PASS/FAIL from its real exit status. Never mark a step PASS on skip.
step_run() {
    local name="$1"; shift
    local log="$EVIDENCE/${RUN_ID}-${name}.log"
    local started ended rc status
    say "STEP $name start"
    printf '# %s: %s\n' "$name" "$*" >>"$COMMANDS_FILE"
    started=$(date +%s)
    set +e
    "$@" >"$log" 2>&1
    rc=$?
    set -e
    ended=$(date +%s)
    status=PASS
    [ "$rc" -eq 0 ] || status=FAIL
    printf '%s\t%s\t%d\t%d\t%s\n' \
        "$name" "$status" "$rc" "$((ended - started))" "${log#$EVIDENCE/}" >>"$STEPS_TSV"
    say "STEP $name $status rc=$rc seconds=$((ended - started)) log=$log"
    if [ "$rc" -ne 0 ]; then
        FINAL_STATUS="1"
        say "FAIL: $name did not pass; later steps will be recorded NOT_RUN"
        return 1
    fi
    return 0
}

# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------

step_pin_check() {
    local head tree
    head=$(git -C "$SOURCE" rev-parse HEAD) || { printf 'FAIL: cannot read HEAD\n'; return 1; }
    tree=$(git -C "$SOURCE" rev-parse 'HEAD^{tree}') || { printf 'FAIL: cannot read tree\n'; return 1; }
    printf 'HEAD  %s\npin   %s\ntree  %s\n' "$head" "$PIN_SHA" "$tree"
    if [ "$head" != "$PIN_SHA" ]; then
        printf 'FAIL: HEAD %s differs from campaign pin %s\n' "$head" "$PIN_SHA"
        return 1
    fi
    if ! git -C "$SOURCE" diff --quiet; then
        printf 'FAIL: source has modified tracked files\n'; return 1
    fi
    if ! git -C "$SOURCE" diff --cached --quiet; then
        printf 'FAIL: source has staged changes\n'; return 1
    fi
    printf 'PIN CHECK PASS: exact commit, clean tracked and staged state\n'
    export CDX_HEAD_SHA="$head" CDX_TREE_SHA="$tree"
}

step_toolchain() {
    local cmake_v ninja_v gpp_v rustc_v cargo_v python_v qt_version qt_dir qt_prefix qt_qmake
    cmake_v=$(cmake --version 2>&1 | awk 'NR==1') || true
    ninja_v=$(ninja --version 2>&1 | awk 'NR==1') || true
    gpp_v=$(g++ --version 2>&1 | awk 'NR==1') || true
    rustc_v=$(rustc --version 2>&1 | awk 'NR==1') || true
    cargo_v=$(cargo --version 2>&1 | awk 'NR==1') || true
    python_v=$(python3 --version 2>&1 | awk 'NR==1') || true

    # Qt6 is queried through CMake (the way this project finds Qt), not through
    # qmake and not from a remembered version. The probe is configure-only and
    # lives in the evidence dir, outside the source tree.
    local probe="$EVIDENCE/qt6-probe" probe_log="$EVIDENCE/${RUN_ID}-qt6-probe.log"
    mkdir -p "$probe"
    cat >"$probe/CMakeLists.txt" <<'CMAKE_PROBE'
cmake_minimum_required(VERSION 3.21)
project(canopy_qt6_probe LANGUAGES CXX)
find_package(Qt6 6.4 REQUIRED COMPONENTS Core Quick QuickControls2)
message(STATUS "CANOPY_QT6_VERSION=${Qt6_VERSION}")
message(STATUS "CANOPY_QT6_DIR=${Qt6_DIR}")
get_target_property(_q6qmake Qt6::qmake IMPORTED_LOCATION)
message(STATUS "CANOPY_QT6_QMAKE=${_q6qmake}")
get_filename_component(_bindir "${_q6qmake}" DIRECTORY)
get_filename_component(_prefix "${_bindir}" DIRECTORY)
message(STATUS "CANOPY_QT6_PREFIX=${_prefix}")
CMAKE_PROBE
    cmake -S "$probe" -B "$probe/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
        >"$probe_log" 2>&1 || true
    cat "$probe_log"
    local probe_value
    probe_value() {
        { grep -m1 "CANOPY_QT6_$1=" "$probe_log" || true; } | cut -d= -f2-
    }
    qt_version=$(probe_value VERSION)
    qt_dir=$(probe_value DIR)
    qt_prefix=$(probe_value PREFIX)
    qt_qmake=$(probe_value QMAKE)

    {
        printf 'cmake: %s\n' "$cmake_v"
        printf 'ninja: %s\n' "$ninja_v"
        printf 'gplusplus: %s\n' "$gpp_v"
        printf 'rustc: %s\n' "$rustc_v"
        printf 'cargo: %s\n' "$cargo_v"
        printf 'python: %s\n' "$python_v"
        printf 'qt6_version_cmake_query: %s\n' "$qt_version"
        printf 'qt6_dir_cmake_query: %s\n' "$qt_dir"
        printf 'qt6_prefix_cmake_query: %s\n' "$qt_prefix"
        printf 'qt6_qmake_cmake_query: %s\n' "$qt_qmake"
        printf 'source_date_epoch: %s\n' "$SOURCE_DATE_EPOCH"
        printf 'qt_qpa_platform: %s\n' "$QT_QPA_PLATFORM"
        printf 'observed_os_pretty: %s\n' "$CDX_OS_PRETTY"
        printf 'observed_kernel: %s\n' "$CDX_KERNEL"
    } >"$TOOLCHAIN_FILE"
    cat "$TOOLCHAIN_FILE"

    local key value missing=0
    for key in cmake ninja gplusplus rustc cargo python qt6_version_cmake_query; do
        value=$(grep -m1 "^$key: " "$TOOLCHAIN_FILE" | cut -d' ' -f2-) || true
        if [ -z "$value" ] || [ "$value" = "unavailable" ]; then
            printf 'FAIL: toolchain field %s is unavailable\n' "$key"
            missing=1
        fi
    done
    [ "$missing" -eq 0 ] || return 1
    printf 'TOOLCHAIN PASS: all required versions recorded (Qt6 via CMake query)\n'
}

step_configure() {
    rm -rf -- "$BUILD_DIR"
    cmake -S "$SOURCE/prototype/classic" -B "$BUILD_DIR" -G Ninja \
        -DCMAKE_BUILD_TYPE=Release -Wno-author || return 1
    # qmldir is regenerated at configure time and rcc embeds its mtime. Pinning
    # it to SOURCE_DATE_EPOCH makes a second clean build byte-comparable.
    find "$BUILD_DIR" -type f -name qmldir -exec touch -d @0 {} +
    [ -f "$BUILD_DIR/build.ninja" ] || { printf 'FAIL: no build.ninja after configure\n'; return 1; }
    printf 'CONFIGURE PASS: build tree %s\n' "$BUILD_DIR"
}

step_build() {
    cmake --build "$BUILD_DIR" --parallel "$JOBS" || return 1
    [ -f "$BUILD_DIR/canopy-classic-spike" ] || { printf 'FAIL: binary not produced by build\n'; return 1; }
    printf 'BUILD PASS: --parallel %d\n' "$JOBS"
}

step_binary_hash() {
    local bin="$BUILD_DIR/canopy-classic-spike" head sha size
    [ -f "$bin" ] || { printf 'FAIL: binary not produced: %s\n' "$bin"; return 1; }
    # A source moved underneath the build would make the recorded pin a lie.
    head=$(git -C "$SOURCE" rev-parse HEAD) || { printf 'FAIL: cannot re-read HEAD\n'; return 1; }
    [ "$head" = "$PIN_SHA" ] || { printf 'FAIL: HEAD changed during build: %s\n' "$head"; return 1; }
    git -C "$SOURCE" diff --quiet || { printf 'FAIL: tracked files changed during build\n'; return 1; }
    git -C "$SOURCE" diff --cached --quiet || { printf 'FAIL: staged files changed during build\n'; return 1; }
    sha=$(sha256sum "$bin" | awk '{print $1}')
    size=$(stat -c %s "$bin")
    printf '%s\n' "$sha" >"$EVIDENCE/binary.sha256"
    printf '%s\n' "$size" >"$EVIDENCE/binary.size"
    cp -- "$bin" "$EVIDENCE/canopy-classic-spike"
    printf 'BINARY sha256=%s size=%s\n' "$sha" "$size"
    printf 'PIN RECHECK PASS: HEAD still %s, tree still clean\n' "$head"
    export CDX_BINARY_SHA="$sha" CDX_BINARY_SIZE="$size"
}

step_repro() {
    local bin="$BUILD_DIR/canopy-classic-spike" sha2
    rm -rf -- "$BUILD_DIR"
    cmake -S "$SOURCE/prototype/classic" -B "$BUILD_DIR" -G Ninja \
        -DCMAKE_BUILD_TYPE=Release -Wno-author || return 1
    find "$BUILD_DIR" -type f -name qmldir -exec touch -d @0 {} +
    cmake --build "$BUILD_DIR" --parallel "$JOBS" || return 1
    [ -f "$bin" ] || { printf 'FAIL: pass-2 binary missing\n'; return 1; }
    sha2=$(sha256sum "$bin" | awk '{print $1}')
    printf '%s\n' "$sha2" >"$EVIDENCE/binary-pass2.sha256"
    printf 'REPRO pass1=%s pass2=%s\n' "$CDX_BINARY_SHA" "$sha2"
    [ "$sha2" = "$CDX_BINARY_SHA" ] || { printf 'FAIL: clean rebuild not byte-identical\n'; return 1; }
    printf 'REPRO PASS: two clean builds produced the same SHA-256\n'
}

step_foundation_gate() {
    # The full verdict, not --shape-only. --verbose keeps each step's output in
    # this campaign's timestamped log; the lock lives under the evidence dir.
    (
        cd "$SOURCE"
        python3 tools/check_foundation.py --verbose \
            --lock-path "$EVIDENCE/foundation-gate.lock"
    )
}

step_rust_tests() {
    (
        cd "$SOURCE/rust"
        cargo test
    )
}

step_qt_tests() {
    # --require-toolchain makes a missing Qt6Test/Matrix a hard failure, never
    # a quiet NOT RUN. All of its outputs are redirected under the evidence dir.
    bash "$SOURCE/tools/ci/run_qt_tests.sh" \
        --source "$SOURCE" \
        --build-dir "$EVIDENCE/qt-tests-build" \
        --artifacts "$EVIDENCE/qt-tests-artifacts" \
        --jobs "$JOBS" --require-toolchain --no-lock
}

# ---------------------------------------------------------------------------
# Evidence manifest
# ---------------------------------------------------------------------------

write_manifest() {
    export CDX_EVIDENCE="$EVIDENCE" CDX_RUN_ID="$RUN_ID"
    export CDX_STEPS_FILE="${STEPS_TSV#$EVIDENCE/}"
    export CDX_TOOLCHAIN_FILE="${TOOLCHAIN_FILE#$EVIDENCE/}"
    export CDX_COMMANDS_FILE="${COMMANDS_FILE#$EVIDENCE/}"
    export CDX_PIN="$PIN_SHA" CDX_JOBS="$JOBS" CDX_DO_REPRO="$DO_REPRO"
    export CDX_STEPS_ORDER="$STEPS_ORDER" CDX_FINAL="$FINAL_STATUS"
    export CDX_STARTED="$STARTED_UTC" CDX_FINISHED="$(date -u +%Y%m%dT%H%M%SZ)"
    python3 - <<'PY'
import json
import os
import pathlib

ev = pathlib.Path(os.environ["CDX_EVIDENCE"])
run_id = os.environ["CDX_RUN_ID"]
order = os.environ["CDX_STEPS_ORDER"].split()


def rel_text(name, default=""):
    path = ev / name
    return path.read_text(encoding="utf-8", errors="replace").strip() if path.is_file() else default


toolchain = {}
for line in rel_text(os.environ["CDX_TOOLCHAIN_FILE"]).splitlines():
    key, sep, value = line.partition(":")
    if sep:
        toolchain[key.strip()] = value.strip()

steps = {
    name: {"name": name, "status": "NOT_RUN", "rc": None, "seconds": None, "log": None}
    for name in order
}
for line in rel_text(os.environ["CDX_STEPS_FILE"]).splitlines():
    if not line.strip():
        continue
    name, status, rc, seconds, log = line.split("\t", 4)
    steps[name] = {
        "name": name,
        "status": status,
        "rc": int(rc),
        "seconds": int(seconds),
        "log": log,
    }

required = [name for name in order if name != "repro"]
all_required_pass = all(steps[name]["status"] == "PASS" for name in required)
verdict = "PASS" if os.environ["CDX_FINAL"] == "0" and all_required_pass else "FAIL"

manifest = {
    "schema_version": 1,
    "campaign": "pinned-linux-classic-build",
    "run_id": run_id,
    "started_utc": os.environ["CDX_STARTED"],
    "finished_utc": os.environ["CDX_FINISHED"],
    "source": {
        "path": os.environ.get("CDX_SOURCE", ""),
        "branch": "integration/canopy-plasma6-20261127",
        "pin_sha": os.environ["CDX_PIN"],
        "head_sha": os.environ.get("CDX_HEAD_SHA", ""),
        "tree_sha": os.environ.get("CDX_TREE_SHA", ""),
    },
    "guest": {
        "expected": "Kubuntu 26.04.1 Plasma 6",
        "observed_os_pretty": os.environ.get("CDX_OS_PRETTY", ""),
        "observed_kernel": os.environ.get("CDX_KERNEL", ""),
        "jobs": int(os.environ["CDX_JOBS"]),
    },
    "toolchain": toolchain,
    "binary": {
        "relpath": "canopy-classic-spike",
        "sha256": os.environ.get("CDX_BINARY_SHA", ""),
        "size_bytes": os.environ.get("CDX_BINARY_SIZE", ""),
    },
    "reproducibility": {
        "requested": os.environ["CDX_DO_REPRO"] == "1",
        "source_date_epoch": "0",
        "qmldir_mtime_epoch": 0,
        "clean_builds": 2 if os.environ["CDX_DO_REPRO"] == "1" else 1,
        "byte_identical_rebuild": (
            steps["repro"]["status"] if os.environ["CDX_DO_REPRO"] == "1" else "NOT_RUN"
        ),
    },
    "steps": [steps[name] for name in order],
    "commands": [line for line in rel_text(os.environ["CDX_COMMANDS_FILE"]).splitlines() if line],
    "verdict": verdict,
    "verdict_basis": (
        "PASS requires every required step to have actually run and exited 0; "
        "NOT_RUN and SKIPPED steps are never counted as PASS"
    ),
    "unresolved_or_not_run": {
        "kf6_plasma6_package_version_license_inventory": (
            "UNRESOLVED: no authoritative inventory exists in this repo; no version or license invented"
        ),
        "guest_acceptance": "NOT_RUN",
        "visual_acceptance": "NOT_RUN (owner-gated)",
        "installer_behaviour": "NOT_RUN",
        "five_minute_idle_cpu_pss": "NOT_RUN",
        "cargo_fmt_check": "NOT_RUN",
        "cargo_clippy": "NOT_RUN",
        "release_publication": "NOT_RUN",
        "main_merge": "NOT_RUN",
    },
}
out = ev / f"{run_id}-evidence-manifest.json"
out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(f"MANIFEST {out}")
print(f"CAMPAIGN {verdict}")
PY
}

# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

STARTED_UTC="$(date -u +%Y%m%dT%H%M%SZ)"
export CDX_SOURCE="$SOURCE"
CDX_OS_PRETTY=$(grep -m1 '^PRETTY_NAME=' /etc/os-release 2>/dev/null | cut -d= -f2- | tr -d '"') || true
CDX_KERNEL=$(uname -r 2>/dev/null || echo unavailable)
export CDX_OS_PRETTY CDX_KERNEL

say "CAMPAIGN start pin=$PIN_SHA source=$SOURCE evidence=$EVIDENCE jobs=$JOBS repro=$DO_REPRO"

step_run pin_check step_pin_check || { write_manifest; exit 1; }
step_run toolchain step_toolchain || { write_manifest; exit 1; }
step_run configure step_configure || { write_manifest; exit 1; }
step_run build step_build || { write_manifest; exit 1; }
step_run binary_hash step_binary_hash || { write_manifest; exit 1; }
if [ "$DO_REPRO" -eq 1 ]; then
    step_run repro step_repro || { write_manifest; exit 1; }
fi
step_run foundation_gate step_foundation_gate || { write_manifest; exit 1; }
step_run rust_tests step_rust_tests || { write_manifest; exit 1; }
step_run qt_tests step_qt_tests || { write_manifest; exit 1; }

FINAL_STATUS="0"
write_manifest
say "CAMPAIGN PASS (all required steps PASS)"
exit 0
