#!/usr/bin/env bash
# Bounded, deterministic fake-GIO fixture runner for Canopy Classic.
# Reads production sources from a git object only (default HEAD), verifies
# their exact SHA-256, builds two Qt6::Core binaries against a fake GIO shim,
# and gates on 11 mapping/refusal cases + 1 no-GIO refusal case.
#
# No GLib/GIO dev package, desktop database, real launch or X server is used.
# No tracked repository file is written: exports and logs live under OUTPUT_DIR.
# This is SYNTHETIC evidence; it is not Linux Mint and not desktop acceptance.
#
# PIN_MODE (default enforce): enforce stops at STAGE 1 when SystemAppLauncher.{h,cpp}
# do not match expected-source-sha256.txt. report keeps compiling and running for
# diagnostic evidence, then exits 1 with GIO_LAUNCH_FIXTURE_FAIL. This script never
# edits the pin file.
#
# LAUNCHER_TABLE (default auto): cpp compiles the launcher's own QHash literal and
# needs nothing Rust. rust compiles the same unmodified launcher with
# CANOPY_RUST_LAUNCH=1 and links rust/canopy-launch-capi, which is the table that
# survives deleting the C++ literal. auto selects from the exported bytes: an id
# literal in SystemAppLauncher.cpp means the C++ table is still there. The case
# contract is the same twelve cases in both modes.
set -euo pipefail

PIN_MODE="${PIN_MODE:-enforce}"
case "$PIN_MODE" in
  enforce|report) ;;
  *) echo "PIN_MODE must be enforce or report (got: $PIN_MODE)" >&2; exit 2 ;;
esac

LAUNCHER_TABLE="${LAUNCHER_TABLE:-auto}"
case "$LAUNCHER_TABLE" in
  auto|cpp|rust) ;;
  *) echo "LAUNCHER_TABLE must be auto, cpp or rust (got: $LAUNCHER_TABLE)" >&2; exit 2 ;;
esac

FIXTURE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${REPO:-${GITHUB_WORKSPACE:-C:/Users/X1/Projects/Canopy}}"
TIP="${TIP:-HEAD}"
OUTPUT_DIR="${OUTPUT_DIR:-${RUNNER_TEMP:-/tmp}/canopy-fake-gio-launch-fixture}"

to_native() {
  if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi
}

FIXTURE_NATIVE="$(to_native "$FIXTURE_DIR")"
SRC="$OUTPUT_DIR/src"
BUILD="$OUTPUT_DIR/build"
SRC_NATIVE="$(to_native "$SRC")"
BUILD_NATIVE="$(to_native "$BUILD")"

mkdir -p "$SRC" "$BUILD"

echo "STAGE 1: export exact production sources from $TIP (git objects, read-only)"
git -C "$REPO" rev-parse --verify "$TIP^{commit}" >/dev/null
git -C "$REPO" show "$TIP:prototype/classic/SystemAppLauncher.cpp" > "$SRC/SystemAppLauncher.cpp"
git -C "$REPO" show "$TIP:prototype/classic/SystemAppLauncher.h" > "$SRC/SystemAppLauncher.h"
# SafeUriOpen is optional per TIP: the PR head provides it, and the integration
# base predates the gate and must still run. It is hashed for the record only.
# The pin file covers the two launcher sources; a SafeUriOpen pin is an owner decision.
if git -C "$REPO" cat-file -e "$TIP:prototype/classic/SafeUriOpen.cpp" 2>/dev/null; then
  git -C "$REPO" show "$TIP:prototype/classic/SafeUriOpen.cpp" > "$SRC/SafeUriOpen.cpp"
  git -C "$REPO" show "$TIP:prototype/classic/SafeUriOpen.h" > "$SRC/SafeUriOpen.h"
  (cd "$SRC" && sha256sum SafeUriOpen.cpp SafeUriOpen.h) \
    | tee "$OUTPUT_DIR/source-sha256-safeuri.txt"
else
  echo "SafeUriOpen: not present at $TIP (launcher must not include it)" \
    | tee "$OUTPUT_DIR/source-sha256-safeuri.txt"
fi
if [ ! -f "$SRC/SafeUriOpen.h" ] && grep -q 'SafeUriOpen.h' "$SRC/SystemAppLauncher.cpp"; then
  echo "FAIL: SystemAppLauncher.cpp includes SafeUriOpen.h but $TIP does not provide it" >&2
  exit 1
fi
(cd "$SRC" && sha256sum SystemAppLauncher.cpp SystemAppLauncher.h) \
  | tee "$OUTPUT_DIR/source-sha256-check.txt"
PIN_OK=1
(cd "$SRC" && sha256sum -c "$FIXTURE_DIR/expected-source-sha256.txt") \
  | tee "$OUTPUT_DIR/source-sha256-verify.txt" || PIN_OK=0
if [ "$PIN_OK" -eq 0 ]; then
  echo "PIN_VERIFY: FAIL exported sources do not match expected-source-sha256.txt at $TIP (owner decision required)"
  if [ "$PIN_MODE" = enforce ]; then
    exit 1
  fi
  echo "PIN_MODE=report: continuing to build for diagnostic evidence; final verdict will stay FAIL"
fi

# auto reads the exported bytes, not the repository: the C++ literal is the only
# place SystemAppLauncher.cpp names a desktop id, so zero id literals means the
# Rust table is the only table this TIP carries. That is what keeps the fixture
# green across the commit that deletes the literal, with no caller edit.
if [ "$LAUNCHER_TABLE" = "auto" ]; then
  if grep -qE 'QStringLiteral\("[^"]+\.desktop"\)' "$SRC/SystemAppLauncher.cpp"; then
    LAUNCHER_TABLE=cpp
  else
    LAUNCHER_TABLE=rust
  fi
fi
echo "LAUNCHER_TABLE=$LAUNCHER_TABLE (selected from $TIP's exported SystemAppLauncher.cpp)"

EXE_SUFFIX=""
case "$(uname -s)" in
  MINGW*|MSYS*) EXE_SUFFIX=".exe" ;;
esac

echo "STAGE 2: prepare the launch table under test"
TABLE_ARGS=("-DLAUNCHER_TABLE=$LAUNCHER_TABLE")
if [ "$LAUNCHER_TABLE" = "rust" ]; then
  echo "STAGE 2a: build rust/canopy-launch-capi staticlib (the table that outlives the literal)"
  CARGO="${CARGO:-cargo}"
  if ! command -v "$CARGO" >/dev/null 2>&1; then
    echo "FAIL: LAUNCHER_TABLE=rust needs cargo on PATH" >&2
    exit 1
  fi
  RUST_TARGET_DIR="$OUTPUT_DIR/rust-launch"
  RUST_ARCHIVE="$RUST_TARGET_DIR/release/libcanopy_launch_capi.a"
  (cd "$REPO/rust/canopy-launch-capi" && \
    CARGO_TARGET_DIR="$(to_native "$RUST_TARGET_DIR")" "$CARGO" build --release --locked) \
    2>&1 | tee "$OUTPUT_DIR/cargo.log"
  if [ ! -f "$RUST_ARCHIVE" ]; then
    echo "FAIL: cargo produced no $RUST_ARCHIVE" >&2
    exit 1
  fi
  TABLE_ARGS+=("-DRUST_LAUNCH_ARCHIVE=$(to_native "$RUST_ARCHIVE")")
  TABLE_ARGS+=("-DRUST_LAUNCH_INCLUDE_DIR=$(to_native "$REPO/rust/canopy-launch-capi/include")")
else
  echo "STAGE 2a: cpp table, no Rust artefact built or linked"
fi
echo "STAGE 2b: configure with Qt6 Core + AUTOMOC (no GLib/GIO dev package needed)"
EXTRA=()
case "$(uname -s)" in
  MINGW*|MSYS*)
    # Resolve the MSYS2 UCRT64 bin dir to POSIX form for PATH (a native C:/ entry
    # would split at the drive colon) and to native form for CMake's prefix.
    UCRT_BIN="$(cygpath -u "${MSYS2_UCRT64_BIN:-C:/msys64/ucrt64/bin}")"
    if [ -x "$UCRT_BIN/cmake.exe" ]; then
      export PATH="$UCRT_BIN:$PATH"
      EXTRA+=("-DCMAKE_PREFIX_PATH=$(cygpath -m "$(dirname "$UCRT_BIN")")")
    fi
    ;;
esac
echo "toolchain: cmake=$(command -v cmake || echo MISSING) ninja=$(command -v ninja || echo MISSING) c++=$(command -v g++ || echo MISSING)"
cmake -S "$FIXTURE_NATIVE" -B "$BUILD_NATIVE" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  "-DLAUNCHER_SRC_DIR=$SRC_NATIVE" "${TABLE_ARGS[@]}" "${EXTRA[@]}" 2>&1 \
  | tee "$OUTPUT_DIR/configure.log"

echo "STAGE 3: build fake-GIO library, mapped-launch binary, no-GIO binary"
cmake --build "$BUILD_NATIVE" --parallel 2 2>&1 | tee "$OUTPUT_DIR/build.log"

echo "STAGE 4: run target-mapping and refusal cases"
LOG="$OUTPUT_DIR/fake-gio.log"
LOG_NATIVE="$(to_native "$LOG")"
"$BUILD_NATIVE/gio_fixture${EXE_SUFFIX}" "$LOG_NATIVE" 2>&1 \
  | tee "$OUTPUT_DIR/gio-fixture.log"
"$BUILD_NATIVE/gio_fixture_fallback${EXE_SUFFIX}" "$LOG_NATIVE" 2>&1 \
  | tee "$OUTPUT_DIR/gio-fallback.log"

echo "STAGE 5: verify all case summaries"
grep -q 'SUMMARY: cases=11 result=ALL_PASS' "$OUTPUT_DIR/gio-fixture.log"
grep -q 'SUMMARY: cases=1 result=ALL_PASS' "$OUTPUT_DIR/gio-fallback.log"
cp "$LOG" "$OUTPUT_DIR/fake-gio-call-log.txt"

if [ "$PIN_OK" -eq 0 ]; then
  echo "GIO_LAUNCH_FIXTURE_FAIL: source pin mismatch at $TIP; the compile and run above are diagnostic evidence only"
  exit 1
fi

echo "CLASSIFICATION: SYNTHETIC fake GIO shim; no real GLib/GIO, no desktop database"
echo "NOT_MINT: no Linux Mint guest, real desktop session or application launch here"
echo "GIO_LAUNCH_FIXTURE_PASS: 6 dock mappings, 1 fallback order, 4 GIO refusals, 1 no-GIO refusal, table=$LAUNCHER_TABLE"
