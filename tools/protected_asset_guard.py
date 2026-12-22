#!/usr/bin/env python3
"""Permanent, read-only SHA-256 guard for owner-approved Classic assets.

The pins below were recomputed from the exact bytes of integration tip
3980d279bc8225fb310b28c18b8a50dbb6acfbe0. They cover:

* both byte-identical copies of the approved alpine-lake master wallpaper;
* the eight owner-selected icon masters from the verified source ZIP;
* the frozen dock tile and shared theme QML blobs.

The guard never generates artwork, edits assets or consults a mutable manifest:
every digest is compared against a literal pin in this file. Missing files,
symlinks, wrong bytes and unexpected extra files in a protected asset directory
all fail closed. ``selftest`` mutates synthetic copies inside a temporary
directory only; it never touches the real asset tree.

Usage:
    python tools/protected_asset_guard.py verify --root . [--json]
    python tools/protected_asset_guard.py selftest
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import shutil
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

PIN_TIP_COMMIT = "3980d279bc8225fb310b28c18b8a50dbb6acfbe0"

# path -> (SHA-256 of exact tip bytes, byte count).
PROTECTED_FILES: dict[str, tuple[str, int]] = {
    # Approved alpine-lake master: both owned copies, 3,107,170 bytes each.
    "prototype/classic/assets/approved/wallpaper/"
    "Canopy_Classic_Master_Wallpaper_1920x1080.png": (
        "8c6cab50a0977fc129c0d2a20523d9361646f36da66f2f3f2b2436a0d9001381",
        3107170,
    ),
    "prototype/classic/assets/wallpapers/"
    "Canopy_Classic_Master_Wallpaper_1920x1080.png": (
        "8c6cab50a0977fc129c0d2a20523d9361646f36da66f2f3f2b2436a0d9001381",
        3107170,
    ),
    # Eight byte-locked masters from Canopy_Tux_Transparent_Icons.zip
    # (ZIP SHA-256 d84916fbe66f05821167c73b3fa5bde1a039547fb6f5d7969c666b1f2457415d).
    "prototype/classic/assets/owner_icons_20261126/icons/Browser.png": (
        "a6fc7c60e418cd4b7ea2c9d96141c2ebbc0e237f14d69550327d6735fd3dd6e9",
        1486089,
    ),
    "prototype/classic/assets/owner_icons_20261126/icons/Calendar.png": (
        "093af486630b972395a47b4b1732c89a5fb9f1badf984f1c3d8e8b9e6e8bf267",
        1335224,
    ),
    "prototype/classic/assets/owner_icons_20261126/icons/Files.png": (
        "cb3282b4b246f720b0125fab0432135560acb9084ec5b1c3588dc1766713a31f",
        1361122,
    ),
    "prototype/classic/assets/owner_icons_20261126/icons/Mail.png": (
        "5e7cff302bc2ff1f0ada410f7b74db7e9ebb8e76894c28ed1257c5752531d08a",
        1349678,
    ),
    "prototype/classic/assets/owner_icons_20261126/icons/Music.png": (
        "be3dfeffaf0d51f8f72a005963b1f940a7cea8b996319ab66eff5dd23eb9eb62",
        1376747,
    ),
    "prototype/classic/assets/owner_icons_20261126/icons/Photos.png": (
        "2dde5b6084d17efb85efe97bf1d55d9b70b9ff3c62f89defee2bbbe4461a6df2",
        1753021,
    ),
    "prototype/classic/assets/owner_icons_20261126/icons/Settings.png": (
        "9b790a50a4c04eb7d579c4b9fe54e0d9b2d0d3fd0b45d58b1fa5bf256dd971d9",
        1399959,
    ),
    "prototype/classic/assets/owner_icons_20261126/icons/Terminal.png": (
        "e9cc4b2787c1200e16f71e2058a21a9308e84dcebadd451bdb933d05e1b126cc",
        1349088,
    ),
    # Approved dock blobs in QML/Theme (tile geometry plus dock colours/spacing).
    "prototype/classic/DockTile.qml": (
        "4f108c8f2d4f13f2e58c219e58b2669febad72ba3f9f4c3c412aaa2eea552315",
        3878,
    ),
    "prototype/classic/Theme.qml": (
        # Moved by hand under docs/PIN_WORKFLOW.md for #876; pinned refresh
        # refuses a protected_asset entry by design and prints the value, so
        # the digest below is the value it printed, not one typed from memory.
        # Old value (899 bytes, the single-palette Theme):
        # f79ab1eb44c4ad953c03e17ac2f045dadadb289f89372aa118f7f19f3cffd866
        # Old value (11367 bytes, the light/dark palettes and reduced-motion
        # router, before the reserved-word rename):
        # e2070e81a0156a1e3eed8a70e9f19b4590bddec72668dee1a86f252f8d5214d5
        # The 11367 -> 11363 move is the QML cache compiler's reserved word:
        # resolveReducedMotion(user, native) was renamed to (user, host) with
        # the argument position and the call site unchanged. No token name,
        # colour value, geometry or byte of text moved. 4 characters shorter.
        # Owner #876: LF-only text (11363 -> 11088 bytes, 275 CR removed),
        # then the unused `import QtCore` line dropped (14 bytes) for Qt 6.4.2.
        # Old value (11363 bytes, CRLF text):
        # 44e33eed8cfea216761df994c0fb6ecbeae6e2057606453d446d9eb120d70fc3
        # Intermediate value (11088 bytes, LF text):
        # f244e07652ec8b65796d246f7e71d45774f1989b73fe446ac1c5803df8f62553
        # #1370: the drop was the cause of the Qt 6.4.2 headless ReferenceError
        # (StandardPaths is exported by the QtCore QML module since 6.2), so
        # `import QtCore` is restored. No token, colour, geometry or visible
        # text moved; only the import line returns.
        # Old value (11074 bytes, import dropped):
        # f327a8394495e8936525ccc30babf0408dc89f8de638b662a901984ccc03fa11
        "f244e07652ec8b65796d246f7e71d45774f1989b73fe446ac1c5803df8f62553",
        11088,
    ),
}

# Directories scanned for unexpected substitute files. Only bounded asset
# folders are scanned; the whole prototype/classic source tree is not.
EXTRA_SCAN_DIRECTORIES: tuple[str, ...] = (
    "prototype/classic/assets/approved/wallpaper",
    "prototype/classic/assets/wallpapers",
    "prototype/classic/assets/owner_icons_20261126/icons",
)

# Historical, non-pinned members that were already present at the pin tip.
# Anything else inside these protected directories is an unexpected substitute.
HISTORICAL_MEMBERS: dict[str, frozenset[str]] = {
    "prototype/classic/assets/approved/wallpaper": frozenset({
        "INTEGRATION_EVIDENCE.md",
        "canopy-wave-preview.png",
    }),
    "prototype/classic/assets/wallpapers": frozenset({
        "blue-current.svg",
    }),
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_file(path: Path) -> tuple[str, int]:
    """Stream a file into (hex digest, byte count). Callers must reject symlinks."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def check(
    root: Path,
    pins: Mapping[str, tuple[str, int]] | None = None,
) -> dict:
    """Return a fail-closed report for *root*. Read-only; never writes.

    A custom *pins* mapping is accepted only so the self-test can exercise the
    same predicates on synthetic copies. Production verification always uses
    :data:`PROTECTED_FILES`.
    """
    root = Path(root)
    selected = PROTECTED_FILES if pins is None else pins
    problems: list[str] = []
    files: list[dict] = []

    for relative in sorted(selected):
        expected_sha, expected_size = selected[relative]
        path = root / relative
        row = {
            "path": relative,
            "expected_sha256": expected_sha,
            "actual_sha256": None,
            "expected_bytes": expected_size,
            "actual_bytes": None,
            "state": "unknown",
        }
        if path.is_symlink():
            row["state"] = "symlink"
            problems.append("symlinked protected file: " + relative)
        elif not path.is_file():
            row["state"] = "missing"
            problems.append("missing protected file: " + relative)
        else:
            try:
                actual_sha, actual_size = sha256_file(path)
            except OSError as exc:
                row["state"] = "unreadable"
                problems.append(
                    "unreadable protected file: %s (%s)" % (relative, type(exc).__name__))
            else:
                row["actual_sha256"] = actual_sha
                row["actual_bytes"] = actual_size
                if not hmac.compare_digest(actual_sha, expected_sha):
                    row["state"] = "wrong_sha256"
                    problems.append("SHA-256 mismatch: " + relative)
                elif actual_size != expected_size:
                    row["state"] = "wrong_size"
                    problems.append("wrong byte count: " + relative)
                else:
                    row["state"] = "ok"
        files.append(row)

    allowed: dict[str, set[str]] = {}
    for relative in selected:
        parts = PurePosixPath(relative)
        allowed.setdefault(str(parts.parent), set()).add(parts.name)
    for directory, historical in HISTORICAL_MEMBERS.items():
        allowed.setdefault(directory, set()).update(historical)

    for directory in EXTRA_SCAN_DIRECTORIES:
        folder = root / directory
        if folder.is_symlink():
            problems.append("symlinked protected directory: " + directory)
            continue
        if not folder.is_dir():
            problems.append("missing protected directory: " + directory)
            continue
        try:
            children = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            problems.append(
                "unreadable protected directory: %s (%s)" % (directory, type(exc).__name__))
            continue
        for child in children:
            if child.name not in allowed.get(directory, set()):
                problems.append(
                    "unexpected protected-directory member: %s/%s"
                    % (directory, child.name))

    return {
        "status": "FAIL" if problems else "PASS",
        "pin_tip_commit": PIN_TIP_COMMIT,
        "checked_files": len(files),
        "problems": problems,
        "files": files,
    }


def _write_synthetic_fixture(root: Path, contents: Mapping[str, bytes]) -> None:
    for relative, raw in contents.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)


def selftest() -> int:
    """Prove the guard is green on synthetic copies and red on three controls.

    All fixture bytes are generated in a temporary directory. No approved
    asset, manifest, QML file or theme file is read or written by this mode.
    """
    with tempfile.TemporaryDirectory(prefix="canopy-protected-asset-guard-") as temp:
        root = Path(temp) / "fixture"
        contents = {
            relative: ("synthetic fixture bytes for " + relative + "\n").encode("utf-8")
            for relative in sorted(PROTECTED_FILES)
        }
        pins = {
            relative: (hashlib.sha256(raw).hexdigest(), len(raw))
            for relative, raw in contents.items()
        }
        _write_synthetic_fixture(root, contents)
        green = check(root, pins)
        if green["status"] != "PASS":
            print("SELFTEST_FAIL: green synthetic fixture", green["problems"])
            return 1

        wallpaper = next(path for path in PROTECTED_FILES if "/wallpaper/" in path)
        owner_icon = next(path for path in PROTECTED_FILES
                          if "/owner_icons_20261126/" in path)
        owner_dir = str(PurePosixPath(owner_icon).parent)

        controls = {
            "wrong_bytes": lambda base: (base / wallpaper).write_bytes(
                (base / wallpaper).read_bytes() + b"x"),
            "missing_file": lambda base: (base / owner_icon).unlink(),
            "extra_file": lambda base: (base / owner_dir / "Substitute.png").write_bytes(
                b"not an approved icon"),
        }
        for name, mutate in controls.items():
            case_root = Path(temp) / name
            shutil.copytree(root, case_root)
            mutate(case_root)
            result = check(case_root, pins)
            if result["status"] != "FAIL":
                print("SELFTEST_FAIL: negative control passed guard:", name)
                return 1
            if not result["problems"]:
                print("SELFTEST_FAIL: negative control reported no problem:", name)
                return 1

    print("SELFTEST PASS green=PASS negatives=wrong_bytes,missing_file,extra_file")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    verify = sub.add_parser("verify", help="verify real protected assets")
    verify.add_argument("--root", type=Path, default=Path.cwd())
    verify.add_argument("--json", action="store_true")
    sub.add_parser("selftest", help="run synthetic negative controls")
    args = parser.parse_args(argv)

    if args.command == "selftest":
        return selftest()
    result = check(args.root)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print("PROTECTED ASSET GUARD %s checked=%d problems=%d"
              % (result["status"], result["checked_files"], len(result["problems"])))
        for problem in result["problems"]:
            print("FAIL: " + problem, file=sys.stderr)
    return 1 if result["status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
