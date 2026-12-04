#!/usr/bin/env python3
"""Read-only CLI for Software Center consumption of published pointer pairs.

Subcommands:
  pins     print the exact SHA-256 of both canonical pointer files (no writes)
  view     print the bounded declaration-only pointer view (or one error line)
  verify   print one CHECK per gate plus a terminal SUMMARY

No journal, lock, slot, snapshot, pointer, protected asset or installer state is
ever written. The consumer module performs no I/O; this CLI only reads caller
paths and hashes their exact bytes before validating the pinned identity.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from canopy_features.backup_recovery.contract import (  # noqa: E402
    BackupRecoveryError,
    MAX_DOC_BYTES,
    canonical_bytes,
    parse_bounded_document,
)
from canopy_features.software_center.pointer_consumer import (  # noqa: E402
    HEALTH_KEYS,
    INSTALL_KEYS,
    PublishedPointerPins,
    PointerConsumerError,
    consume_published_pointers,
)

POINTER_MISSING = "POINTER_MISSING"
POINTER_UNSAFE = "POINTER_UNSAFE"
POINTER_CORRUPT = "POINTER_CORRUPT"
POINTER_STALE = "POINTER_STALE"
VERIFIER_EXCEPTION = "VERIFIER_EXCEPTION"
MAX_PATH_CHARS = 512
HEALTH_NAME = "active_health.json"
INSTALL_NAME = "active_install.json"


def _code(exc: BaseException, fallback: str) -> str:
    return exc.code if isinstance(exc, PointerConsumerError) else fallback


def _path(value: object) -> Path:
    if type(value) is not str and not isinstance(value, Path):
        raise PointerConsumerError(POINTER_UNSAFE)
    text = str(value)
    if not text or len(text) > MAX_PATH_CHARS or "\x00" in text:
        raise PointerConsumerError(POINTER_UNSAFE)
    candidate = Path(text)
    for part in (candidate, *candidate.parents):
        if part == part.parent:
            break
        try:
            if part.is_symlink():
                raise PointerConsumerError(POINTER_UNSAFE)
        except OSError as exc:
            raise PointerConsumerError(POINTER_UNSAFE) from exc
    return candidate


def read_pointer(path: object, expected_sha256: object = None):
    """Read and hash one canonical pointer; never opens for writing."""
    candidate = _path(path)
    try:
        if not candidate.exists() or not candidate.is_file():
            raise PointerConsumerError(POINTER_MISSING)
        if candidate.stat().st_size > MAX_DOC_BYTES:
            raise PointerConsumerError(POINTER_CORRUPT)
        raw = candidate.read_bytes()
    except PointerConsumerError:
        raise
    except OSError as exc:
        raise PointerConsumerError(POINTER_MISSING) from exc
    try:
        document = parse_bounded_document(raw)
        if canonical_bytes(document) != raw:
            raise PointerConsumerError(POINTER_CORRUPT)
    except (BackupRecoveryError, ValueError, TypeError, OverflowError) as exc:
        if isinstance(exc, PointerConsumerError):
            raise
        raise PointerConsumerError(POINTER_CORRUPT) from exc
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise PointerConsumerError(POINTER_STALE)
    return document, raw, digest


def _pins(args: argparse.Namespace) -> PublishedPointerPins:
    return PublishedPointerPins(
        health_sha256=args.health_sha256,
        install_sha256=args.install_sha256,
        run_id=args.run_id,
        install_id=args.install_id,
        health_generation=args.health_generation,
        install_generation=args.install_generation,
    )


def run_checks(args: argparse.Namespace):
    """Return (checks, view_or_None, failure_code_or_None)."""
    checks = []
    try:
        health, health_raw, health_digest = read_pointer(
            args.health, args.health_sha256)
        checks.append(("HEALTH_POINTER_READ", "PASS"))
        install, install_raw, install_digest = read_pointer(
            args.install, args.install_sha256)
        checks.append(("INSTALL_POINTER_READ", "PASS"))
        if set(health) != HEALTH_KEYS or set(install) != INSTALL_KEYS:
            raise PointerConsumerError(POINTER_CORRUPT)
        checks.append(("POINTER_SCHEMAS", "PASS"))
        view = consume_published_pointers(health, install, _pins(args))
        checks.append(("EXACT_SHA_PINS", "PASS"))
        checks.append(("CROSS_POINTER_HEALTH_DIGEST", "PASS"))
        checks.append(("GUEST_ACCEPTANCE_NOT_RUN", "PASS"))
        checks.append(("READ_ONLY_VIEW", "PASS"))
        del health_raw, install_raw, health_digest, install_digest
        return checks, view, None
    except (PointerConsumerError, OSError, TypeError, ValueError, KeyError) as exc:
        code = _code(exc, VERIFIER_EXCEPTION)
        checks.append(("POINTER_CONSUMPTION", "FAIL"))
        return checks, None, code


def _emit(checks, view, code):
    for name, status in checks:
        print(f"CHECK\t{name}\t{status}")
    if code is not None:
        print(f"CODE\t{code}")
    if view is not None:
        print("VIEW\t" + json.dumps(view.to_document(), sort_keys=True,
                                    separators=(",", ":")))
    failed = sum(1 for _, status in checks if status == "FAIL")
    verdict = "PASS" if not failed else "FAIL"
    print(f"SUMMARY\tchecks={len(checks)}\tpass={len(checks) - failed}"
          f"\tfail={failed}\tverdict={verdict}")
    return 0 if verdict == "PASS" else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def with_paths(command: str):
        child = sub.add_parser(command)
        child.add_argument("--health", required=True)
        child.add_argument("--install", required=True)
        return child

    def with_pins(child):
        child.add_argument("--health-sha256", required=True)
        child.add_argument("--install-sha256", required=True)
        child.add_argument("--run-id", required=True)
        child.add_argument("--install-id", required=True)
        child.add_argument("--health-generation", required=True, type=int)
        child.add_argument("--install-generation", required=True, type=int)
        return child

    with_paths("pins")
    with_pins(with_paths("view"))
    with_pins(with_paths("verify"))
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "pins":
        try:
            _, health_raw, health_digest = read_pointer(args.health)
            _, install_raw, install_digest = read_pointer(args.install)
            del health_raw, install_raw
        except PointerConsumerError as exc:
            print(f"CODE\t{exc.code}")
            return 1
        print(f"HEALTH_SHA256\t{health_digest}")
        print(f"INSTALL_SHA256\t{install_digest}")
        return 0
    checks, view, code = run_checks(args)
    return _emit(checks, view, code)


if __name__ == "__main__":
    raise SystemExit(main())
