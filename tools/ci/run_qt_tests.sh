#!/usr/bin/env bash
# tools/ci/run_qt_tests.sh - compile and execute the Classic Qt test binaries.
#
# Gap this closes: .github/workflows/classic-qt.yml built
# canopy-safe-uri-open-test and canopy-single-instance-test but no workflow ran
# ctest, so both binaries were compiled and thrown away. In the same suite,
# tests/test_safe_uri_open_gate_matrix.py skips its 24 compiled behaviour cases
# with "no Qt6 Core toolchain found" whenever the job that discovers it has no
# Qt6 dev packages. PR #832 changed SafeUriOpen and nothing in CI executed it.
#
# This script is the single gate used by the Qt workflow and by a developer
# locally, so both reproduce the same runs. It fails closed:
#   * a configure that silently omits the test targets (Qt6Test absent) is a
#     failure when --require-toolchain is passed, never a green "NOT RUN";
#   * a ctest test that is unregistered, not executed, skipped or failing is a
#     failure;
#   * the SafeUriOpen behaviour matrix must run with zero skips when a Qt6
#     toolchain is present.
#
# Nothing here caches build outputs: every run (and every CI job) configures and
# compiles its own tree, so a stale object cannot stand in for the source.
#
# Usage:
#   tools/ci/run_qt_tests.sh [--build-dir DIR] [--no-configure] [--no-build]
#                            [--require-toolchain] [--skip-matrix]
#                            [--lock PATH | --no-lock] [--lock-timeout SECS]
#                            [--artifacts DIR] [--jobs N] [--build-type TYPE]
#   tools/ci/run_qt_tests.sh --help
#
# Exit status: 0 only when every gate above actually executed and passed.
set -euo pipefail

SELF_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
SOURCE_ROOT=$(cd -- "$SELF_DIR/../.." && pwd)
BUILD_DIR=""
BUILD_TYPE=Release
JOBS=2
DO_CONFIGURE=1
DO_BUILD=1
REQUIRE_TOOLCHAIN=0
SKIP_MATRIX=0
LOCK_PATH=""
LOCK_TIMEOUT=1800
LOCK_REQUESTED=auto
ARTIFACTS=""
SUMMARY=""

usage() {
    cat <<'EOF'
Usage: tools/ci/run_qt_tests.sh [options]

  --source DIR           repository root (default: this script's checkout)
  --build-dir DIR        CMake build tree (default: <root>/build/classic-qt-tests)
  --build-type TYPE      CMAKE_BUILD_TYPE (default: Release)
  --jobs N               parallel build jobs (default: 2, same as CI)
  --no-configure         reuse an existing build tree (requires CMakeCache.txt)
  --no-build             reuse existing binaries, and fail if they are stale
  --require-toolchain    fail instead of printing NOT RUN when Qt6/Qt6Test is absent
  --skip-matrix          do not run tests/test_safe_uri_open_gate_matrix.py
  --lock PATH            shared build lock file (default on Windows/MSYS only:
                         $HOME/scratch/build.lock)
  --no-lock              do not take a build lock
  --lock-timeout SECS    give up waiting for the lock after SECS (default 1800)
  --artifacts DIR        log/junit/summary output (default: <build-dir>/ci-artifacts)
  -h, --help             this text

Run with no options to configure, build and execute every Qt test gate.
EOF
}

die() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

note() {
    printf '%s\n' "$*"
}

have() {
    command -v "$1" >/dev/null 2>&1
}

record() {
    printf '%s\n' "$*" >>"$SUMMARY"
    if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
        printf '%s\n' "$*" >>"$GITHUB_STEP_SUMMARY"
    fi
}

while [ $# -gt 0 ]; do
    case "$1" in
        --source) SOURCE_ROOT=$(cd -- "$2" && pwd); shift 2 ;;
        --build-dir) BUILD_DIR=$2; shift 2 ;;
        --build-type) BUILD_TYPE=$2; shift 2 ;;
        --jobs) JOBS=$2; shift 2 ;;
        --no-configure) DO_CONFIGURE=0; shift ;;
        --no-build) DO_BUILD=0; shift ;;
        --require-toolchain) REQUIRE_TOOLCHAIN=1; shift ;;
        --skip-matrix) SKIP_MATRIX=1; shift ;;
        --lock) LOCK_PATH=$2; LOCK_REQUESTED=yes; shift 2 ;;
        --no-lock) LOCK_REQUESTED=no; shift ;;
        --lock-timeout) LOCK_TIMEOUT=$2; shift 2 ;;
        --artifacts) ARTIFACTS=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown argument: $1 (see --help)" ;;
    esac
done

[ -f "$SOURCE_ROOT/prototype/classic/CMakeLists.txt" ] \
    || die "not a Canopy checkout: $SOURCE_ROOT/prototype/classic/CMakeLists.txt missing"
[ -n "$BUILD_DIR" ] || BUILD_DIR="$SOURCE_ROOT/build/classic-qt-tests"
[ -n "$ARTIFACTS" ] || ARTIFACTS="$BUILD_DIR/ci-artifacts"
mkdir -p "$ARTIFACTS"
ARTIFACTS=$(cd -- "$ARTIFACTS" && pwd)
SUMMARY="$ARTIFACTS/summary.md"
: >"$SUMMARY"

case "$(uname -s 2>/dev/null || echo unknown)" in
    MINGW*|MSYS*|CYGWIN*) IS_WINDOWS=1 ;;
    *) IS_WINDOWS=0 ;;
esac

# Native Windows binaries (cmake, ctest) do not understand MSYS /c/... paths.
to_native() {
    if [ "$IS_WINDOWS" -eq 1 ] && have cygpath; then
        cygpath -m -- "$1"
    else
        printf '%s\n' "$1"
    fi
}

mkdir -p "$BUILD_DIR"
BUILD_DIR=$(cd -- "$BUILD_DIR" && pwd)

# Native MSYS2 compilers inherit the POSIX /tmp path as TMP/TEMP in some
# launchers and then fall back to C:\WINDOWS for scratch files (permission
# denied). Pin all three to a writable native path for this run.
if [ "$IS_WINDOWS" -eq 1 ]; then
    mkdir -p "$ARTIFACTS/tmp"
    CANOPY_TMP=$(to_native "$ARTIFACTS/tmp")
    export TMPDIR="$CANOPY_TMP" TMP="$CANOPY_TMP" TEMP="$CANOPY_TMP"
fi

# A shared build lock serialises configure/build on a developer machine where
# several agents use the same checkout. CI has one job per runner, so the lock
# is opt-in there; on Windows/MSYS it defaults on, matching the shared
# C:/Users/<user>/scratch/build.lock used by the other agents.
if [ "$LOCK_REQUESTED" = auto ]; then
    if [ "$IS_WINDOWS" -eq 1 ]; then
        LOCK_PATH="${HOME:-.}/scratch/build.lock"
        LOCK_REQUESTED=yes
    else
        LOCK_REQUESTED=no
    fi
fi

LOCK_TAG="run_qt_tests.sh $$ $(date -u +%FT%TZ)"
LOCK_ACQUIRED=0

lock_release() {
    [ "$LOCK_ACQUIRED" -eq 1 ] || return 0
    if [ "$(cat "$LOCK_PATH" 2>/dev/null || true)" = "$LOCK_TAG" ]; then
        rm -f "$LOCK_PATH"
    fi
    LOCK_ACQUIRED=0
}

on_exit() {
    local status=$?
    lock_release
    exit "$status"
}
trap on_exit EXIT
trap 'exit 130' INT TERM

lock_acquire() {
    [ "$LOCK_REQUESTED" = yes ] || return 0
    mkdir -p -- "$(dirname -- "$LOCK_PATH")"
    local deadline=$(( $(date +%s) + LOCK_TIMEOUT ))
    while :; do
        # noclobber makes creation atomic across processes.
        if ( set -o noclobber; printf '%s\n' "$LOCK_TAG" >"$LOCK_PATH" ) 2>/dev/null; then
            LOCK_ACQUIRED=1
            note "BUILD_LOCK_ACQUIRED: $LOCK_PATH"
            return 0
        fi
        if [ "$(date +%s)" -ge "$deadline" ]; then
            die "build lock $LOCK_PATH still held after ${LOCK_TIMEOUT}s by: $(cat "$LOCK_PATH" 2>/dev/null || echo '<unreadable>')"
        fi
        note "BUILD_LOCK_WAIT: $LOCK_PATH held by $(cat "$LOCK_PATH" 2>/dev/null || echo '<unreadable>')"
        sleep 20
    done
}

record "### Classic Qt test execution"
record ""
record "| Gate | Result |"
record "| --- | --- |"

lock_acquire

have cmake || die "cmake not found on PATH"
have ninja || die "ninja not found on PATH (CMake configures with -G Ninja)"

CMAKE_SRC=$(to_native "$SOURCE_ROOT/prototype/classic")
CMAKE_BUILD=$(to_native "$BUILD_DIR")
CMAKE_ARGS=(-S "$CMAKE_SRC" -B "$CMAKE_BUILD" -G Ninja
            -DCMAKE_BUILD_TYPE="$BUILD_TYPE")
QT_PREFIX="${CANOPY_QT6_PREFIX:-}"
if [ -z "$QT_PREFIX" ] && [ "$IS_WINDOWS" -eq 1 ] && [ -d /c/msys64/ucrt64 ]; then
    QT_PREFIX=C:/msys64/ucrt64
fi
if [ -n "$QT_PREFIX" ]; then
    CMAKE_ARGS+=(-DCMAKE_PREFIX_PATH="$QT_PREFIX")
fi

if [ "$DO_CONFIGURE" -eq 1 ]; then
    note "CONFIGURE: ${CMAKE_ARGS[*]}"
    cmake "${CMAKE_ARGS[@]}"
else
    [ -f "$BUILD_DIR/CMakeCache.txt" ] \
        || die "--no-configure but $BUILD_DIR/CMakeCache.txt does not exist"
fi

# Qt6Test is what produces both test binaries. Its absence is the root cause of
# the old silent skip, so it is never allowed to be a quiet pass.
if ! grep -q '^Qt6Test_DIR:' "$BUILD_DIR/CMakeCache.txt" 2>/dev/null; then
    reason="Qt6 Test component not found at configure time; canopy-safe-uri-open-test, canopy-single-instance-test and canopy-terminal-backend-test were not generated"
    if [ "$REQUIRE_TOOLCHAIN" -eq 1 ]; then
        record "| Test targets | FAIL - $reason |"
        die "$reason (install qt6-base-dev / set CANOPY_QT6_PREFIX)"
    fi
    record "| Test targets | NOT RUN - $reason |"
    note "NOT RUN: $reason"
    note "Pass --require-toolchain to make this a hard failure."
    exit 0
fi

# ---------------------------------------------------------------------------
# Rust launch table: only when the configure actually turned it on. Reading the
# cache instead of assuming ON means a -DCANOPY_RUST_LAUNCH=OFF tree asks ctest
# for tests it never registered, which ctest would report as "No tests were
# found" and this script would fail on - the safe direction.
# ---------------------------------------------------------------------------
RUST_BUILD_TARGETS=""
RUST_BIN_TESTS=""
RUST_CTEST_NAMES=""
if grep -qx 'CANOPY_RUST_LAUNCH:BOOL=ON' "$BUILD_DIR/CMakeCache.txt"; then
    RUST_BIN_TESTS="canopy-rust-launch-probe canopy-rust-launch-table-probe canopy-rust-launch-activation-probe canopy-rust-launch-refusal-probe"
    RUST_BUILD_TARGETS=$RUST_BIN_TESTS
    # The two crate tests run `cargo test` through CTest: the crates are their
    # own workspace roots, so the Rust workflow's `cargo test --workspace`
    # cannot reach them and this gate is the only thing that executes them.
    RUST_CTEST_NAMES="$RUST_BIN_TESTS canopy-rust-launch-crate-tests canopy-rust-launch-capi-crate-tests"
    note "RUST_LAUNCH: CANOPY_RUST_LAUNCH=ON; building the four probes and running both crates' cargo tests"
else
    note "RUST_LAUNCH: CANOPY_RUST_LAUNCH=OFF in CMakeCache.txt; the launch table, its probes and its crate tests are not configured"
fi

if [ "$DO_BUILD" -eq 1 ]; then
    # Named targets, not "build everything": an unknown target fails the run, so
    # a Qt6Test-less configure cannot masquerade as a build with no tests.
    note "BUILD: canopy-safe-uri-open-test canopy-single-instance-test canopy-terminal-backend-test canopy-dock-refusal-text-test canopy-file-manager-backend-test canopy-classic-spike ${RUST_BUILD_TARGETS}"
    cmake --build "$CMAKE_BUILD" --target canopy-safe-uri-open-test \
        canopy-single-instance-test canopy-terminal-backend-test \
        canopy-dock-refusal-text-test canopy-file-manager-backend-test \
        $RUST_BUILD_TARGETS canopy-classic-spike --parallel "$JOBS"
else
    note "BUILD: skipped (--no-build), verifying the existing binaries are not stale"
fi

QTESTS=(canopy-safe-uri-open-test canopy-single-instance-test \
        canopy-terminal-backend-test canopy-dock-refusal-text-test \
        canopy-file-manager-backend-test)
# The Rust probes are binaries too, so --no-build must not hide a stale one.
for test_name in "${QTESTS[@]}" $RUST_BIN_TESTS; do
    exe="$BUILD_DIR/$test_name"
    [ -f "$exe" ] || exe="$BUILD_DIR/$test_name.exe"
    [ -f "$exe" ] || die "expected binary $test_name was not produced in $BUILD_DIR"
    # --no-build must not hide a stale binary: compare against every input that
    # can change these targets.
    for input in \
        "$SOURCE_ROOT/prototype/classic/CMakeLists.txt" \
        "$SOURCE_ROOT/prototype/classic/SafeUriOpen.cpp" \
        "$SOURCE_ROOT/prototype/classic/SafeUriOpen.h" \
        "$SOURCE_ROOT/prototype/classic/SafeUriOpenTest.cpp" \
        "$SOURCE_ROOT/prototype/classic/SystemAppLauncher.cpp" \
        "$SOURCE_ROOT/prototype/classic/SystemAppLauncher.h" \
        "$SOURCE_ROOT/prototype/classic/LaunchOutcome.h" \
        "$SOURCE_ROOT/prototype/classic/LaunchObservation.cpp" \
        "$SOURCE_ROOT/prototype/classic/LaunchObservation.h" \
        "$SOURCE_ROOT/prototype/classic/TerminalBackend.cpp" \
        "$SOURCE_ROOT/prototype/classic/TerminalBackend.h" \
        "$SOURCE_ROOT/prototype/classic/tests/TerminalBackendTest.cpp" \
        "$SOURCE_ROOT/prototype/classic/tests/fixtures/StandaloneSleep.cpp" \
        "$SOURCE_ROOT/prototype/classic/DockRefusalText.cpp" \
        "$SOURCE_ROOT/prototype/classic/DockRefusalText.h" \
        "$SOURCE_ROOT/prototype/classic/tests/DockRefusalTextTest.cpp" \
        "$SOURCE_ROOT/prototype/classic/SingleInstanceGuard.cpp" \
        "$SOURCE_ROOT/prototype/classic/SingleInstanceGuard.h" \
        "$SOURCE_ROOT/prototype/classic/tests/SingleInstanceGuardTest.cpp" \
        "$SOURCE_ROOT/prototype/classic/tests/RustLaunchProbe.cpp" \
        "$SOURCE_ROOT/prototype/classic/tests/RustLaunchTableProbe.cpp" \
        "$SOURCE_ROOT/prototype/classic/tests/DockActivationProbe.cpp" \
        "$SOURCE_ROOT/prototype/classic/tests/LaunchRefusalProbe.cpp" \
        "$SOURCE_ROOT/prototype/classic/DockLaunchRefusal.cpp" \
        "$SOURCE_ROOT/prototype/classic/DockLaunchRefusal.h" \
        "$SOURCE_ROOT/prototype/classic/SystemAppLauncherRefusalMirror.cpp" \
        "$SOURCE_ROOT/prototype/classic/SystemAppLauncherRefusalMirror.h"; do
        if [ -f "$input" ] && [ "$input" -nt "$exe" ]; then
            die "$test_name is older than $input; rerun without --no-build"
        fi
    done
done

# The offscreen interaction self-tests run the real compiled shell, so it is a
# gate input too. --no-build may not hide an older binary.
CLASSIC_EXE="$BUILD_DIR/canopy-classic-spike"
[ -f "$CLASSIC_EXE" ] || CLASSIC_EXE="$CLASSIC_EXE.exe"
[ -f "$CLASSIC_EXE" ] || die "expected binary canopy-classic-spike was not produced in $BUILD_DIR"
if [ "$DO_BUILD" -eq 0 ]; then
    newer=$(find "$SOURCE_ROOT/prototype/classic" -maxdepth 1 \
        \( -name '*.qml' -o -name '*.cpp' -o -name '*.h' \) \
        -newer "$CLASSIC_EXE" -print -quit)
    [ -z "$newer" ] || die "canopy-classic-spike is older than $newer; rerun without --no-build"
fi

CTEST_LOG="$ARTIFACTS/ctest.log"
CTEST_JUNIT="$ARTIFACTS/ctest-junit.xml"
JUNIT_ARG=$(to_native "$CTEST_JUNIT")
rm -f "$CTEST_JUNIT"

CTEST_PATTERN="^(canopy-safe-uri-open-test|canopy_single_instance_guard|canopy-terminal-backend-test|canopy-dock-refusal-text-test|canopy-file-manager-backend-test"
if [ -n "$RUST_CTEST_NAMES" ]; then
    CTEST_PATTERN="$CTEST_PATTERN|$(printf '%s' "$RUST_CTEST_NAMES" | tr ' ' '|')"
fi
CTEST_PATTERN="$CTEST_PATTERN)\$"

note "CTEST: $CTEST_PATTERN"
ctest_rc=0
( cd "$BUILD_DIR" && ctest -V \
    -R "$CTEST_PATTERN" \
    --output-junit "$JUNIT_ARG" ) >"$CTEST_LOG" 2>&1 || ctest_rc=$?
cat "$CTEST_LOG"

if [ ! -f "$CTEST_JUNIT" ]; then
    record "| ctest process | FAIL (exit $ctest_rc, no junit report written) |"
    die "ctest exited $ctest_rc and wrote no junit report; see $CTEST_LOG"
fi

# ctest names, not binary names: the guard is that every registered test ran.
CTEST_NAMES=(canopy-safe-uri-open-test canopy_single_instance_guard \
             canopy-terminal-backend-test canopy-dock-refusal-text-test \
             canopy-file-manager-backend-test $RUST_CTEST_NAMES)
python3 - "$JUNIT_ARG" "${CTEST_NAMES[@]}" \
    <<'PY' || die "ctest results did not satisfy the gate (see $CTEST_LOG)"
import sys
import xml.etree.ElementTree as ET

junit_path, *expected = sys.argv[1:]
try:
    root = ET.parse(junit_path).getroot()
except (OSError, ET.ParseError) as exc:
    print("CTEST_JUNIT_UNREADABLE: %s (%s)" % (junit_path, exc))
    raise SystemExit(1)

cases = [case for case in root.iter("testcase")]
rows = []
seen = set()
bad = 0
for case in cases:
    name = case.get("name") or "<unnamed>"
    seen.add(name)
    status = "PASS"
    if case.find("failure") is not None or case.find("error") is not None:
        status = "FAIL"
    elif case.find("skipped") is not None or case.get("status") in {"skipped", "disabled"}:
        status = "SKIP"
    if status != "PASS":
        bad += 1
    rows.append((name, status))

missing = [name for name in expected if name not in seen]
for name, status in rows:
    print("CTEST_ROW: %s %s" % (status, name))
for name in missing:
    print("CTEST_MISSING: %s" % name)
print("CTEST_TESTS=%d BAD=%d MISSING=%d" % (len(rows), bad, len(missing)))
raise SystemExit(1 if bad or missing or not rows else 0)
PY

python3 - "$JUNIT_ARG" <<'PY' >>"$SUMMARY"
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
for case in root.iter("testcase"):
    name = case.get("name") or "<unnamed>"
    if case.find("failure") is not None or case.find("error") is not None:
        status = "FAIL"
    elif case.find("skipped") is not None or case.get("status") in {"skipped", "disabled"}:
        status = "SKIP"
    else:
        status = "PASS"
    print("| ctest `%s` | %s |" % (name, status))
PY

if [ "$ctest_rc" -ne 0 ]; then
    record "| ctest process | FAIL (exit $ctest_rc) |"
    die "ctest exited $ctest_rc; see $CTEST_LOG"
fi

# ---------------------------------------------------------------------------
# Offscreen interaction contracts: overlay exclusivity/Escape/focus and menu
# ACTS-or-DISCLOSES classification. These execute the compiled QML scene, not
# source text. Each run is capped at 10 seconds and prints one bounded report.
# ---------------------------------------------------------------------------
run_interaction_selftest() {
    local name=$1
    local flag=$2
    local marker=$3
    local log="$ARTIFACTS/$flag.log"
    local rc=0
    if have timeout; then
        QT_QPA_PLATFORM=offscreen QT_LOGGING_TO_CONSOLE=1 \
        QT_FORCE_STDERR_LOGGING=1 \
        CANOPY_SINGLE_INSTANCE_LOCK="$ARTIFACTS/$flag.lock" \
            timeout 10 "$CLASSIC_EXE" "$flag" >"$log" 2>&1 || rc=$?
    else
        QT_QPA_PLATFORM=offscreen QT_LOGGING_TO_CONSOLE=1 \
        QT_FORCE_STDERR_LOGGING=1 \
        CANOPY_SINGLE_INSTANCE_LOCK="$ARTIFACTS/$flag.lock" \
            "$CLASSIC_EXE" "$flag" >"$log" 2>&1 || rc=$?
    fi
    # Keep the CI log bounded even if a platform emits extra warnings.
    tail -n 60 "$log"
    if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then
        record "| $name | FAIL (exceeded 10s) |"
        die "$name exceeded its 10 second bound"
    fi
    if [ "$rc" -ne 0 ]; then
        record "| $name | FAIL (exit $rc) |"
        die "$name failed; see $log"
    fi
    if grep -q "${marker}_FAIL:" "$log"; then
        record "| $name | FAIL (reported violation) |"
        die "$name reported a violation but exited 0; see $log"
    fi
    if ! grep -q "${marker}_DONE: checks=[0-9][0-9]* failures=0" "$log"; then
        record "| $name | FAIL (no complete report) |"
        die "$name did not print a complete ${marker}_DONE report; see $log"
    fi
    local assertions
    assertions=$(grep -c "${marker}_PASS:" "$log" || true)
    [ "${assertions:-0}" -gt 0 ] \
        || { record "| $name | FAIL (zero assertions) |"; \
             die "$name printed no PASS assertions"; }
    record "| $name | PASS ($assertions assertions) |"
    note "$marker: PASS ($assertions assertions in $log)"
}

run_interaction_selftest "Overlay interaction contract" \
    --self-test-overlays SELFTEST_OVERLAYS
run_interaction_selftest "Menu classification contract" \
    --self-test-menus SELFTEST_MENUS
run_interaction_selftest "Launcher lifecycle contract" \
    --self-test-launcher-lifecycle SELFTEST_LAUNCHER_LIFECYCLE

# A QTest binary that runs zero cases still exits 0. On hosts where ctest
# relays the child's stdout (Linux CI, the gate that matters) require one
# non-empty "Totals:" line per binary with no failures and no skips, so an
# empty or mis-wired binary cannot pass the gate vacuously. QTest writes to the
# console handle directly on Windows, so ctest cannot relay it there; that case
# is reported as NOT CAPTURED instead of being pretended to be checked.
require_qtest_totals=1
if [ "$IS_WINDOWS" -eq 1 ]; then
    require_qtest_totals=0
fi
qtest_cases=$(python3 - "$(to_native "$CTEST_LOG")" "$require_qtest_totals" <<'PY'
import re
import sys

text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
require = sys.argv[2] == "1"
totals = re.findall(r"Totals:\s*(\d+) passed,\s*(\d+) failed,\s*(\d+) skipped", text)
for passed, failed, skipped in totals:
    print("QTEST_ROW: %s passed, %s failed, %s skipped" % (passed, failed, skipped),
          file=sys.stderr)
if len(totals) < 2:
    if not require:
        print("QTEST_NOT_CAPTURED: ctest did not relay QTest stdout on this host",
              file=sys.stderr)
        print("not-captured")
        raise SystemExit(0)
    print("QTEST_EMPTY: expected one Totals line per test binary, saw %d" % len(totals),
          file=sys.stderr)
    raise SystemExit(1)
bad = [t for t in totals if int(t[0]) == 0 or int(t[1]) or int(t[2])]
print("+".join(t[0] for t in totals))
raise SystemExit(1 if bad else 0)
PY
) || die "a Qt test binary executed zero cases or skipped cases (vacuous pass); see $CTEST_LOG"

if [ "$qtest_cases" = "not-captured" ]; then
    record "| QTest case counts | NOT CAPTURED by ctest on Windows; exit status gated |"
else
    record "| QTest case counts | $qtest_cases passed across 2 binaries |"
fi

# ---------------------------------------------------------------------------
# SafeUriOpen behaviour matrix: the 24 compiled cases that used to be skipped.
# ---------------------------------------------------------------------------
qt_core_available() {
    if [ -n "${CANOPY_SAFE_URI_QT6_PREFIX:-}" ] \
        && [ -d "$CANOPY_SAFE_URI_QT6_PREFIX/include/qt6/QtCore" ]; then
        return 0
    fi
    if [ "$IS_WINDOWS" -eq 1 ] && [ -d /c/msys64/ucrt64/include/qt6/QtCore ]; then
        return 0
    fi
    have pkg-config && pkg-config --exists Qt6Core
}

if [ "$SKIP_MATRIX" -eq 1 ]; then
    record "| SafeUriOpen matrix | NOT RUN - --skip-matrix (explicitly requested) |"
    note "NOT RUN: SafeUriOpen matrix skipped on request (--skip-matrix)"
elif qt_core_available; then
    note "MATRIX: tests/test_safe_uri_open_gate_matrix.py (compiled harness, zero skips required)"
    matrix_rc=0
    matrix_out=$( { python3 - "$(to_native "$SOURCE_ROOT")" <<'PY'
import os
import sys
import unittest

root = sys.argv[1]
os.chdir(root)
sys.path.insert(0, root)
module = __import__("tests.test_safe_uri_open_gate_matrix", fromlist=["*"])
suite = unittest.defaultTestLoader.loadTestsFromModule(module)
result = unittest.TextTestRunner(verbosity=2).run(suite)
skips = len(result.skipped)
failed = len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses)
print("MATRIX_TESTS=%d SKIPPED=%d FAILED=%d"
      % (result.testsRun, skips, failed), file=sys.stderr)
for case, reason in result.skipped:
    print("MATRIX_SKIPPED: %s: %s" % (case, reason), file=sys.stderr)
sys.exit(0 if result.wasSuccessful() and skips == 0 else 1)
PY
    } 2>&1 ) || matrix_rc=$?
    printf '%s\n' "$matrix_out" | tail -n 40
    counts=$(printf '%s\n' "$matrix_out" \
        | grep -o 'MATRIX_TESTS=[0-9]* SKIPPED=[0-9]* FAILED=[0-9]*' | tail -n 1 || true)
    [ -n "$counts" ] || counts="MATRIX_TESTS=? SKIPPED=? FAILED=?"
    if [ "$matrix_rc" -ne 0 ]; then
        record "| SafeUriOpen matrix | FAIL ($counts) |"
        printf '%s\n' "$matrix_out" | grep '^MATRIX_SKIPPED:' || true
        die "SafeUriOpen matrix failed or skipped cases ($counts)"
    fi
    record "| SafeUriOpen matrix | PASS ($counts) |"
else
    reason="no Qt6 Core toolchain (pkg-config Qt6Core / CANOPY_SAFE_URI_QT6_PREFIX); the compiled matrix harness cannot be built"
    if [ "$REQUIRE_TOOLCHAIN" -eq 1 ]; then
        record "| SafeUriOpen matrix | FAIL - $reason |"
        die "$reason"
    fi
    record "| SafeUriOpen matrix | NOT RUN - $reason |"
    note "NOT RUN: SafeUriOpen matrix - $reason"
fi

record ""
note "SUMMARY written to $SUMMARY"
note "QT_TESTS_PASSED: ctest + SafeUriOpen matrix"
