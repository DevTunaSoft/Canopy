#!/bin/sh
# Install the canopy-status binary at a documented prefix.
#
# This is deliberately an install script plus an ownership manifest, not a
# package: the crate is one dependency-free binary, it has no service, no
# maintainer scripts and no config tree. A deb/snap/systemd unit would add a
# second source of truth for the prefix and a distro-specific lifecycle this
# tree cannot test. See rust/canopy-status/README.md ("Why no packaging
# format").
#
# The script is idempotent. It refuses to overwrite a binary it did not write,
# proven by the manifest it records. It never edits PATH or a shell profile;
# when the prefix bin directory is not on PATH it prints the exact line to add
# and says that it did not add it.
#
# Exit codes:
#   0  installed, upgraded, repaired, or already unchanged
#   2  usage error
#   3  refusal (foreign binary, foreign manifest, unsafe prefix)
#   4  build or version-contract failure
#   5  filesystem failure

set -u

PACKAGE=canopy-status
DEFAULT_PREFIX=/usr/local
DEFAULT_MANIFEST=lib/canopy-status/install-manifest

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 2
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd) || exit 2

PREFIX=${PREFIX:-$DEFAULT_PREFIX}
FROM=
MANIFEST_REL=$DEFAULT_MANIFEST

usage() {
    cat <<EOF
Install canopy-status at a documented prefix.

USAGE:
    tools/qa/rust_status_install.sh [--prefix DIR] [--from FILE]

OPTIONS:
    --prefix DIR   Install prefix. Default: $DEFAULT_PREFIX
                   Binary:   DIR/bin/$PACKAGE (DIR/bin/$PACKAGE.exe on Windows)
                   Manifest: DIR/$DEFAULT_MANIFEST
    --from FILE    Install an already built binary instead of running cargo.
    -h, --help     Show this help.

ENVIRONMENT:
    PREFIX         Default for --prefix.

BEHAVIOUR:
    * Builds rust/canopy-status with cargo when --from is omitted.
    * Refuses to replace a binary at the target path unless this script's
      manifest records that exact file (a foreign binary is never overwritten).
    * Re-running with the same binary is a no-op that says "unchanged".
    * Never modifies PATH or a shell profile; it reports the PATH state instead.

EOF
}

die() {
    code=$1
    shift
    printf 'canopy-status install: %s\n' "$*" >&2
    exit "$code"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --prefix)
            [ "$#" -ge 2 ] || die 2 "--prefix needs a directory"
            PREFIX=$2
            shift 2
            ;;
        --prefix=*)
            PREFIX=${1#--prefix=}
            shift
            ;;
        --from)
            [ "$#" -ge 2 ] || die 2 "--from needs a file"
            FROM=$2
            shift 2
            ;;
        --from=*)
            FROM=${1#--from=}
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            die 2 "unknown argument: $1 (try --help)"
            ;;
    esac
done

[ -n "$PREFIX" ] || die 2 "prefix is empty"

# Normalise trailing slashes; refuse the filesystem root, where /bin is not a
# local install directory and an accidental overwrite would be unrecoverable.
case "$PREFIX" in
    *'
'*) die 3 "prefix contains a newline" ;;
esac
while [ "$PREFIX" != "/" ] && [ "${PREFIX%/}" != "$PREFIX" ]; do
    PREFIX=${PREFIX%/}
done
[ "$PREFIX" = "/" ] && die 3 "refusing / as an install prefix; use /usr/local or a staging directory"

case "$(uname -s 2>/dev/null || printf unknown)" in
    CYGWIN*|MINGW*|MSYS*) BIN_NAME=$PACKAGE.exe ;;
    *) BIN_NAME=$PACKAGE ;;
esac

TMP_TARGET=
TMP_MANIFEST=

BIN_DIR=$PREFIX/bin
TARGET=$BIN_DIR/$BIN_NAME
MANIFEST=$PREFIX/$MANIFEST_REL
MANIFEST_DIR=$(dirname -- "$MANIFEST")

digest() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum -- "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 -- "$1" | cut -d' ' -f1
    elif command -v openssl >/dev/null 2>&1; then
        openssl dgst -sha256 -- "$1" | sed 's/^.*= //'
    else
        die 4 "no SHA-256 tool found (sha256sum, shasum or openssl)"
    fi
}

manifest_value() {
    sed -n "s/^$1=//p" "$MANIFEST" 2>/dev/null | sed -n '1p'
}

# --- choose and validate the source binary --------------------------------

if [ -n "$FROM" ]; then
    SOURCE=$FROM
    printf 'source: %s (prebuilt, cargo not run)\n' "$SOURCE"
else
    CARGO_BIN=${CARGO:-cargo}
    command -v "$CARGO_BIN" >/dev/null 2>&1 \
        || die 4 "cargo not found; build first and pass --from FILE"
    CARGO_MANIFEST=$ROOT/rust/canopy-status/Cargo.toml
    # Cygwin/MSYS bash keeps POSIX paths, but cargo.exe is a native program
    # that does not translate them. Give it the Windows spelling when we can.
    case "$(uname -s 2>/dev/null || printf unknown)" in
        CYGWIN*|MINGW*|MSYS*)
            if command -v cygpath >/dev/null 2>&1; then
                CARGO_MANIFEST=$(cygpath -w -- "$CARGO_MANIFEST")
            fi
            ;;
    esac
    printf 'building: %s/rust/canopy-status (cargo build --release)\n' "$ROOT"
    "$CARGO_BIN" build --release --manifest-path "$CARGO_MANIFEST" \
        || die 4 "cargo build failed"
    SOURCE=$ROOT/rust/canopy-status/target/release/$BIN_NAME
    printf 'source: %s (built here)\n' "$SOURCE"
fi

[ -f "$SOURCE" ] || die 4 "source binary is not a regular file: $SOURCE"
[ -r "$SOURCE" ] || die 4 "source binary is not readable: $SOURCE"
[ -x "$SOURCE" ] || die 4 "source binary is not executable: $SOURCE"

VERSION_OUTPUT=$("$SOURCE" --version 2>/dev/null) \
    || die 4 "source binary does not answer --version: $SOURCE"
LINE_COUNT=$(printf '%s\n' "$VERSION_OUTPUT" | wc -l | tr -d '[:space:]')
[ "$LINE_COUNT" = "2" ] \
    || die 4 "version contract: expected exactly 2 lines, got $LINE_COUNT"

FIRST_LINE=$(printf '%s\n' "$VERSION_OUTPUT" | sed -n '1p')
SECOND_LINE=$(printf '%s\n' "$VERSION_OUTPUT" | sed -n '2p')
case "$FIRST_LINE" in
    "$PACKAGE "*) ;;
    *) die 4 "version contract: line 1 is not '$PACKAGE <version>'" ;;
esac
VERSION=${FIRST_LINE#"$PACKAGE "}
case "$VERSION" in
    ''|*' '*) die 4 "version contract: line 1 has no single version token" ;;
esac
case "$SECOND_LINE" in
    "wire-schema "*) ;;
    *) die 4 "version contract: line 2 is not 'wire-schema <schema>'" ;;
esac
WIRE_SCHEMA=${SECOND_LINE#wire-schema }
case "$WIRE_SCHEMA" in
    ''|*' '*) die 4 "version contract: line 2 has no single schema token" ;;
esac

# --- ownership: never overwrite a binary we did not write ------------------

ACTION=installed
PREVIOUS_SHA=

if [ -L "$TARGET" ]; then
    die 3 "refusing to overwrite a symlink at $TARGET (not written by this script)"
fi

if [ -e "$TARGET" ] && [ ! -f "$TARGET" ]; then
    die 3 "refusing to overwrite a non-file at $TARGET"
fi

if [ -f "$MANIFEST" ]; then
    [ "$(manifest_value format)" = "1" ] \
        || die 3 "refusing to touch $TARGET: $MANIFEST is not a format-1 canopy-status manifest"
    [ "$(manifest_value package)" = "$PACKAGE" ] \
        || die 3 "refusing to touch $TARGET: $MANIFEST belongs to another package"
    RECORDED_TARGET=$(manifest_value target)
    [ "$RECORDED_TARGET" = "$TARGET" ] \
        || die 3 "refusing to touch $TARGET: $MANIFEST records $RECORDED_TARGET"
    PREVIOUS_SHA=$(manifest_value sha256)
    [ -n "$PREVIOUS_SHA" ] \
        || die 3 "refusing to touch $TARGET: $MANIFEST records no sha256"
fi

if [ -e "$TARGET" ]; then
    [ -f "$MANIFEST" ] \
        || die 3 "refusing to overwrite $TARGET: it exists and $MANIFEST is absent, so this script did not write it"
    ACTUAL_SHA=$(digest "$TARGET")
    [ "$ACTUAL_SHA" = "$PREVIOUS_SHA" ] \
        || die 3 "refusing to overwrite $TARGET: its sha256 no longer matches $MANIFEST, so it is not the file this script installed"
fi

SOURCE_SHA=$(digest "$SOURCE")

if [ -e "$TARGET" ]; then
    if [ "$SOURCE_SHA" = "$PREVIOUS_SHA" ]; then
        ACTION=unchanged
    else
        ACTION=upgraded
    fi
elif [ -f "$MANIFEST" ]; then
    ACTION=repaired
fi

# --- install ---------------------------------------------------------------

case "$ACTION" in
    unchanged)
        printf 'unchanged: %s (already this exact binary; nothing written)\n' "$TARGET"
        ;;
    *)
        mkdir -p -- "$BIN_DIR" "$MANIFEST_DIR" \
            || die 5 "cannot create $BIN_DIR and $MANIFEST_DIR (run as root or choose --prefix)"
        TMP_TARGET=$TARGET.tmp.$$
        trap 'rm -f -- "$TMP_TARGET" "$TMP_MANIFEST"' EXIT HUP INT TERM
        cp -- "$SOURCE" "$TMP_TARGET" || die 5 "cannot copy $SOURCE to $TMP_TARGET"
        chmod 0755 "$TMP_TARGET" || die 5 "cannot chmod $TMP_TARGET"
        mv -f -- "$TMP_TARGET" "$TARGET" || die 5 "cannot move $TMP_TARGET to $TARGET"

        case "$ACTION" in
            installed) printf 'installed: %s\n' "$TARGET" ;;
            upgraded)  printf 'installed: %s (replaced the binary this manifest owns)\n' "$TARGET" ;;
            repaired)  printf 'installed: %s (manifest existed, binary was missing)\n' "$TARGET" ;;
        esac

        INSTALLED_SHA=$(digest "$TARGET")
        TMP_MANIFEST=$MANIFEST.tmp.$$
        {
            printf 'format=1\n'
            printf 'package=%s\n' "$PACKAGE"
            printf 'version=%s\n' "$VERSION"
            printf 'wire-schema=%s\n' "$WIRE_SCHEMA"
            printf 'target=%s\n' "$TARGET"
            printf 'sha256=%s\n' "$INSTALLED_SHA"
            printf 'installed-by=tools/qa/rust_status_install.sh\n'
        } > "$TMP_MANIFEST" || die 5 "cannot write $TMP_MANIFEST"
        mv -f -- "$TMP_MANIFEST" "$MANIFEST" || die 5 "cannot move $TMP_MANIFEST to $MANIFEST"
        ;;
esac

# --- report exactly what happened, including PATH -------------------------

FINAL_SHA=$(digest "$TARGET")
printf 'version: %s\n' "$VERSION"
printf 'wire-schema: %s\n' "$WIRE_SCHEMA"
printf 'prefix: %s\n' "$PREFIX"
printf 'target: %s\n' "$TARGET"
printf 'manifest: %s\n' "$MANIFEST"
printf 'sha256: %s\n' "$FINAL_SHA"

ON_PATH=0
case ":$PATH:" in
    *":$BIN_DIR:"*) ON_PATH=1 ;;
esac
case ";$PATH;" in
    *";$BIN_DIR;"*) ON_PATH=1 ;;
esac
if [ "$ON_PATH" = "1" ]; then
    printf 'PATH: %s is already on PATH; this script did not modify PATH.\n' "$BIN_DIR"
else
    printf 'PATH: %s is not on PATH; this script did not modify PATH or any shell profile.\n' "$BIN_DIR"
    printf 'PATH: to call canopy-status by name, add this line yourself: export PATH="%s:$PATH"\n' "$BIN_DIR"
fi

exit 0
