#!/usr/bin/env python3
"""Deterministic icon-asset integrity validator for the T-CDX01 audit.

Scope: read-only verification of committed git blobs at the exact audited head
812e720f0a1d3b655b3d090b4ba962a9e6589f6c. Every pin below is a literal taken
from the T-CDX01 audit report (scratch/cdx01_icon_audit_812e720f_20261215.md),
not read from a manifest that the same tool is checking.

The tool intentionally separates three facts:

* integrity  -- approved masters, manifest pins, successor byte copies,
  rejected-pack provenance and frozen assets are unchanged (PASS/FAIL);
* coverage   -- the audited family has 8 of the >=32 roles required by #1380;
  this is reported as a WARN, never silently converted into compliance;
* visual     -- owner-gated. This tool never grants or implies final visual
  acceptance for either shell.

No file is written, generated, recompressed, renamed or promoted. A different
requested head is a hard FAIL: pins are exact-head facts, not a moving baseline.

Shallow-checkout behavior: CI checks out only the carrier tip, so the audited
commit object may be absent. In that case the tool reads the *committed* blobs
of HEAD instead of the worktree. Every in-scope blob is still compared with the
same literal SHA-256 pins byte-for-byte, so a changed asset fails its named
check; nothing is skipped and no pin is relaxed. The report names the object
actually read (`blob_source`, `blob_commit`) so the fallback is never hidden.

Usage:
    python tools/cdx02_icon_asset_validator.py verify --repo . --head <sha> [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import struct
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

AUDITED_HEAD = "812e720f0a1d3b655b3d090b4ba962a9e6589f6c"
BLOB_SOURCE_EXACT = "audited-commit-object"
BLOB_SOURCE_HEAD = "checked-out-commit-object"

ASSETS = "prototype/classic/assets/"
APPROVED = ASSETS + "approved/"
SUCCESSOR = ASSETS + "owner_icons_approved_successor_20261129/"
PREVIEW = ASSETS + "owner_icons_20261126/"
MASTER_DIR = APPROVED + "icons/"
DOCK_TILE = "prototype/classic/DockTile.qml"
WALLPAPER_A = APPROVED + "wallpaper/Canopy_Classic_Master_Wallpaper_1920x1080.png"
WALLPAPER_B = ASSETS + "wallpapers/Canopy_Classic_Master_Wallpaper_1920x1080.png"
WALLPAPER_PREVIEW = APPROVED + "wallpaper/canopy-wave-preview.png"
APPROVED_MANIFEST = APPROVED + "manifest.json"
SUCCESSOR_MANIFEST = SUCCESSOR + "manifest.json"
PREVIEW_MANIFEST = PREVIEW + "manifest.json"

SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
SHA1_RE = re.compile(r"[0-9a-f]{40}\Z")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_BLOB_BYTES = 12_000_000
VISUAL_PENDING = "AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE"

# role -> (master filename, master sha256, width, height, rejected #632 sha256)
MASTERS: dict[str, tuple[str, str, int, int, str]] = {
    "Browser": ("Browser_Option_3.png",
                "28283672dec0621172f3cf793dc6f00174fdce944d986ff144a1d2d1a881469a",
                345, 333,
                "a6fc7c60e418cd4b7ea2c9d96141c2ebbc0e237f14d69550327d6735fd3dd6e9"),
    "Mail": ("Mail_Option_5.png",
             "7baad00f0ddd507b1def24dc067e949e32991e3db06d246bf3a61ec9eaf98b79",
             345, 333,
             "5e7cff302bc2ff1f0ada410f7b74db7e9ebb8e76894c28ed1257c5752531d08a"),
    "Files": ("Files_Option_2.png",
              "aa659307d1a5273fdaa61a9df6f8f70546882d6e89b1380b23ff0f9eb59bf57b",
              345, 333,
              "cb3282b4b246f720b0125fab0432135560acb9084ec5b1c3588dc1766713a31f"),
    "Calendar": ("Calendar_Option_3.png",
                 "c99c3356a178f8d0a28c809fada712c8df571c12db8d0f3472521f732fa559b2",
                 345, 333,
                 "093af486630b972395a47b4b1732c89a5fb9f1badf984f1c3d8e8b9e6e8bf267"),
    "Photos": ("Photos_Option_2.png",
               "8ed643b8f67e676ae1ffddfd997cc1156fbc859acfd1e9c935c2b9085e11fc5f",
               345, 334,
               "2dde5b6084d17efb85efe97bf1d55d9b70b9ff3c62f89defee2bbbe4461a6df2"),
    "Music": ("Music_Option_3.png",
              "57ca966467597ad0ea8485b51701d8856b2584dd3b28bd194010ffeed149c43f",
              345, 334,
              "be3dfeffaf0d51f8f72a005963b1f940a7cea8b996319ab66eff5dd23eb9eb62"),
    "Terminal": ("Terminal_Option_4.png",
                 "40473e715b42037d2619c87e37fa1757419b6a1cdf99cb9ce5236d6bbfd929a5",
                 345, 334,
                 "e9cc4b2787c1200e16f71e2058a21a9308e84dcebadd451bdb933d05e1b126cc"),
    "Settings": ("Settings_Option_8.png",
                 "7ee4434d0acf34c676a3d3d908ee363b2553228debd5f7157b3693f7faee6a79",
                 345, 334,
                 "9b790a50a4c04eb7d579c4b9fe54e0d9b2d0d3fd0b45d58b1fa5bf256dd971d9"),
}

SVG_ROOTS: dict[str, tuple[int, int]] = {
    ASSETS + "icons/browser.svg": (128, 128),
    ASSETS + "icons/files.svg": (128, 128),
    ASSETS + "icons/photos.svg": (128, 128),
    ASSETS + "icons/settings.svg": (128, 128),
    ASSETS + "icons/terminal.svg": (128, 128),
    ASSETS + "icons/trash.svg": (128, 128),
    ASSETS + "brand/penguin-launcher.svg": (128, 128),
    # Audit INCONSISTENT-03: pinned as found, not silently "corrected".
    ASSETS + "ui/folder-blue.svg": (128, 108),
}

REQUIRED_ROLES = 32  # issue #1380 §A


@dataclass(frozen=True)
class Pins:
    """All expected values, supplied as literals or by an in-memory fixture."""

    head: str
    masters: Mapping[str, tuple[str, int, int]]  # role -> (sha256, w, h)
    rejected: Mapping[str, str]  # role -> rejected #632 sha256
    approved_manifest_sha: str
    successor_manifest_sha: str
    preview_manifest_sha: str
    wallpaper_sha: str
    wallpaper_bytes: int
    wallpaper_preview_sha: str
    dock_tile_sha: str
    svg: Mapping[str, tuple[int, int]]
    required_roles: int
    order: tuple[str, ...]


AUDIT_PINS = Pins(
    head=AUDITED_HEAD,
    masters={role: (row[1], row[2], row[3]) for role, row in MASTERS.items()},
    rejected={role: row[4] for role, row in MASTERS.items()},
    approved_manifest_sha="5aa040ddbfeddbd38dcbd1808710676982efbc4146987c42e93eaa57ad0d4737",
    successor_manifest_sha="10a5400a9246a0f32e0e168b8d0df582620e0979ffe6149ce166c496bcc4ad7e",
    preview_manifest_sha="98890a2e13dd2b8a349effd93118f5d3e67a839a38c3d2a7766b88ca54d4642b",
    wallpaper_sha="8c6cab50a0977fc129c0d2a20523d9361646f36da66f2f3f2b2436a0d9001381",
    wallpaper_bytes=3107170,
    wallpaper_preview_sha="1efa6e83deee160ce9cf225db010025f4f162975f4dfc23e6da3f3ca0973528a",
    dock_tile_sha="841a77a11fa1124a42eb85b130cd969fdcc401fd90597f261e16c75391d0567d",
    svg=SVG_ROOTS,
    required_roles=REQUIRED_ROLES,
    order=tuple(MASTERS),
)


class ValidatorError(ValueError):
    """A bounded, expected parsing failure; only the class name is reported."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def png_dimensions(data: bytes) -> tuple[int, int]:
    """Read IHDR width/height without decoding or modifying image pixels."""
    if len(data) < 24 or not data.startswith(PNG_SIGNATURE) or data[12:16] != b"IHDR":
        raise ValidatorError("PNGHeader")
    width, height = struct.unpack(">II", data[16:24])
    if width == 0 or height == 0 or width * height > 4_000_000:
        raise ValidatorError("PNGBounds")
    return width, height


def svg_dimensions(data: bytes) -> tuple[int, int]:
    """Read the width/height of the first <svg> root element only."""
    if len(data) > 200_000:
        raise ValidatorError("SVGBounds")
    match = re.search(rb"<svg\b[^>]*>", data)
    if match is None:
        raise ValidatorError("SVGRoot")
    root = match.group(0)
    width = re.search(rb'\bwidth="([0-9]+)"', root)
    height = re.search(rb'\bheight="([0-9]+)"', root)
    viewbox = re.search(rb'\bviewBox="\s*0\s+0\s+([0-9]+)\s+([0-9]+)\s*"', root)
    if width is None or height is None or viewbox is None:
        raise ValidatorError("SVGDimensions")
    pair = (int(width.group(1)), int(height.group(1)))
    if pair != (int(viewbox.group(1)), int(viewbox.group(2))):
        raise ValidatorError("SVGViewBoxMismatch")
    return pair


def load_head(repo: Path, head: str) -> dict[str, Any]:
    """Read committed blobs; fall back to HEAD when *head* is not local.

    Never reads the worktree. When the audited commit object is absent (the
    normal CI shallow checkout), HEAD's committed tree is used instead and the
    literal pins in check() still prove every in-scope blob byte-for-byte.
    `__source__` / `__blob_commit__` record which git object was actually read.
    """
    repo = str(repo)
    resolved = subprocess.run(
        ["git", "-C", repo, "rev-parse", head + "^{commit}"],
        capture_output=True, text=True, timeout=60,
    )
    if resolved.returncode == 0 and resolved.stdout.strip() == head:
        source, blob_commit = BLOB_SOURCE_EXACT, head
    else:
        checked_out = subprocess.run(
            ["git", "-C", repo, "rev-parse", "HEAD^{commit}"],
            capture_output=True, text=True, timeout=60,
        )
        candidate = checked_out.stdout.strip()
        if checked_out.returncode != 0 or not SHA1_RE.fullmatch(candidate):
            raise ValidatorError("HeadNotCommit")
        source, blob_commit = BLOB_SOURCE_HEAD, candidate

    tree = subprocess.run(
        ["git", "-C", repo, "ls-tree", "-r", "--name-only", blob_commit, MASTER_DIR],
        capture_output=True, text=True, timeout=60,
    )
    if tree.returncode != 0:
        raise ValidatorError("TreeRead")
    blobs: dict[str, Any] = {
        "__tree__": tuple(sorted(
            line for line in tree.stdout.splitlines() if line.startswith(MASTER_DIR)
        )),
        "__source__": source,
        "__blob_commit__": blob_commit,
    }
    paths = [
        APPROVED_MANIFEST, SUCCESSOR_MANIFEST, PREVIEW_MANIFEST,
        WALLPAPER_A, WALLPAPER_B, WALLPAPER_PREVIEW, DOCK_TILE,
    ]
    paths.extend(MASTER_DIR + row[0] for row in MASTERS.values())
    paths.extend(SUCCESSOR + "icons/" + role + ".png" for role in MASTERS)
    paths.extend(PREVIEW + "icons/" + role + ".png" for role in MASTERS)
    paths.extend(SVG_ROOTS)
    for path in paths:
        result = subprocess.run(
            ["git", "-C", repo, "show", blob_commit + ":" + path],
            capture_output=True, timeout=60,
        )
        if result.returncode != 0 or len(result.stdout) > MAX_BLOB_BYTES:
            continue  # absent/oversized blobs fail their own named check below
        blobs[path] = result.stdout
    return blobs


def check(blobs: Mapping[str, bytes], pins: Pins = AUDIT_PINS,
          head: str | None = None, skip: frozenset[str] = frozenset()) -> dict:
    """Return a fail-closed report. *skip* exists only for test mutation modes."""
    head = AUDITED_HEAD if head is None else head
    checks: list[dict] = []
    advisories: list[str] = []

    def record(code: str, ok: bool, detail: str) -> None:
        if code in skip:
            return
        checks.append({
            "code": code,
            "status": "PASS" if ok else "FAIL",
            "detail": detail,
        })

    def digest_of(path: str) -> tuple[bool, str, int]:
        data = blobs.get(path)
        if data is None or len(data) > MAX_BLOB_BYTES:
            return False, "missing-or-oversized", 0
        return True, sha256(data), len(data)

    def json_of(path: str) -> dict:
        data = blobs.get(path)
        if data is None or len(data) > MAX_BLOB_BYTES:
            raise ValidatorError("ManifestMissing")
        try:
            value = json.loads(data.decode("utf-8"))
        except (UnicodeError, ValueError) as exc:
            raise ValidatorError(type(exc).__name__) from exc
        if not isinstance(value, dict):
            raise ValidatorError("ManifestNotObject")
        return value

    record("HEAD_EXACT", head == pins.head, "head=%s expected=%s" % (head, pins.head))

    tree = blobs.get("__tree__", ())
    expected_tree = tuple(sorted(MASTER_DIR + MASTERS[role][0] for role in MASTERS))
    record("MASTER_SET", tuple(tree) == expected_tree,
           "entries=%d expected=%d" % (len(tree), len(expected_tree)))

    for role in pins.order:
        expected_sha, width, height = pins.masters[role]
        path = MASTER_DIR + MASTERS[role][0]
        present, actual, _ = digest_of(path)
        record("MASTER_%s_SHA" % role.upper(), present and hmac.compare_digest(actual, expected_sha),
               "%s observed=%s" % (path, actual))

    for role in pins.order:
        expected_sha, width, height = pins.masters[role]
        path = MASTER_DIR + MASTERS[role][0]
        data = blobs.get(path)
        try:
            observed = png_dimensions(data) if data is not None else None
        except ValidatorError as exc:
            observed = None
            detail = type(exc).__name__
        else:
            detail = "%dx%d" % observed
        record("MASTER_%s_DIMS" % role.upper(), observed == (width, height),
               "%s observed=%s" % (path, detail))

    try:
        approved = json_of(APPROVED_MANIFEST)
        rows = approved.get("icons")
        names = tuple(row.get("name") for row in rows) if isinstance(rows, list) else ()
    except ValidatorError as exc:
        approved, names = {}, ()
        declared_detail = type(exc).__name__
    else:
        declared_detail = "names=%d" % len(names)
    record("MANIFEST_ROLE_SET", names == pins.order, declared_detail)

    declared_ok = False
    if approved and isinstance(approved.get("icons"), list):
        declared_ok = all(
            isinstance(row, dict)
            and hmac.compare_digest(str(row.get("sha256", "")), pins.masters[role][0])
            and row.get("path") == "icons/" + MASTERS[role][0]
            for role, row in zip(pins.order, approved["icons"])
        ) and len(approved["icons"]) == len(pins.order)
    record("MANIFEST_DECLARED_SHA", declared_ok, "approved manifest declared pins")

    wallpaper_declared = False
    if approved and isinstance(approved.get("wallpaper"), dict):
        wallpaper_declared = hmac.compare_digest(
            str(approved["wallpaper"].get("sha256", "")), pins.wallpaper_preview_sha)
    record("MANIFEST_WALLPAPER_DECLARED", wallpaper_declared, "approved wallpaper pin")

    present, actual, _ = digest_of(APPROVED_MANIFEST)
    record("APPROVED_MANIFEST_DIGEST",
           present and hmac.compare_digest(actual, pins.approved_manifest_sha),
           "observed=%s" % actual)

    for role in pins.order:
        path = SUCCESSOR + "icons/" + role + ".png"
        present, actual, _ = digest_of(path)
        expected = pins.masters[role][0]
        record("SUCCESSOR_%s_BYTE" % role.upper(),
               present and hmac.compare_digest(actual, expected),
               "%s observed=%s" % (path, actual))

    row_ok = False
    try:
        successor = json_of(SUCCESSOR_MANIFEST)
        rows = successor.get("icons")
        if isinstance(rows, list) and len(rows) == len(pins.order):
            row_ok = all(
                isinstance(row, dict)
                and all(hmac.compare_digest(str(row.get(key, "")), pins.masters[role][0])
                        for key in ("sha256", "derivative_sha256", "source_sha256",
                                    "approved_master_sha256"))
                and row.get("width") == pins.masters[role][1]
                and row.get("height") == pins.masters[role][2]
                and row.get("approved_master_path") == "icons/" + MASTERS[role][0]
                and row.get("transform") == {
                    "kind": "copy", "dx": 0, "dy": 0, "alpha_cleanup": False}
                for role, row in zip(pins.order, rows)
            )
    except ValidatorError:
        pass
    record("SUCCESSOR_MANIFEST_ROW", row_ok, "copy-transform provenance rows")

    present, actual, _ = digest_of(SUCCESSOR_MANIFEST)
    record("SUCCESSOR_MANIFEST_DIGEST",
           present and hmac.compare_digest(actual, pins.successor_manifest_sha),
           "observed=%s" % actual)

    link_ok = False
    if successor:
        provenance = successor.get("provenance", {})
        if isinstance(provenance, dict):
            link_ok = hmac.compare_digest(
                str(provenance.get("approval_manifest_sha256", "")),
                pins.approved_manifest_sha)
    record("SUCCESSOR_APPROVAL_LINK", link_ok, "approval manifest sha256")

    visual_ok = bool(successor) and isinstance(successor.get("provenance"), dict) \
        and successor["provenance"].get("owner_visual_acceptance") == VISUAL_PENDING
    record("SUCCESSOR_VISUAL_LABEL", visual_ok, "owner acceptance gate label")

    for role in pins.order:
        path = PREVIEW + "icons/" + role + ".png"
        present, actual, _ = digest_of(path)
        record("PREVIEW_%s_PRESERVED" % role.upper(),
               present and hmac.compare_digest(actual, pins.rejected[role]),
               "%s observed=%s" % (path, actual))

    present, actual, _ = digest_of(PREVIEW_MANIFEST)
    record("PREVIEW_MANIFEST_DIGEST",
           present and hmac.compare_digest(actual, pins.preview_manifest_sha),
           "observed=%s" % actual)

    rejected_literal = sorted(pins.rejected.values())
    rejected_declared = []
    if successor:
        provenance = successor.get("provenance", {})
        if isinstance(provenance, dict) and isinstance(provenance.get("rejected_632_sha256"), list):
            rejected_declared = sorted(
                value for value in provenance["rejected_632_sha256"]
                if isinstance(value, str) and SHA256_RE.fullmatch(value))
    record("REJECTED_LIST_LITERAL", rejected_declared == rejected_literal,
           "declared=%d expected=%d" % (len(rejected_declared), len(rejected_literal)))

    master_digests = {row[0] for row in pins.masters.values()}
    promoted = set(rejected_declared) & master_digests
    record("REJECTED_NOT_PROMOTED", not promoted,
           "overlap=%d" % len(promoted))

    wallpaper_ok = True
    for path in (WALLPAPER_A, WALLPAPER_B):
        present, actual, size = digest_of(path)
        wallpaper_ok = wallpaper_ok and present \
            and hmac.compare_digest(actual, pins.wallpaper_sha) and size == pins.wallpaper_bytes
    record("WALLPAPER_TWO_PATHS", wallpaper_ok, "both owned copies byte-identical")

    present, actual, _ = digest_of(WALLPAPER_PREVIEW)
    record("WALLPAPER_PREVIEW",
           present and hmac.compare_digest(actual, pins.wallpaper_preview_sha),
           "observed=%s" % actual)

    present, actual, _ = digest_of(DOCK_TILE)
    record("DOCK_TILE_FROZEN",
           present and hmac.compare_digest(actual, pins.dock_tile_sha),
           "observed=%s" % actual)

    for path, expected in pins.svg.items():
        data = blobs.get(path)
        try:
            observed = svg_dimensions(data) if data is not None else None
        except ValidatorError as exc:
            observed = None
            detail = type(exc).__name__
        else:
            detail = "%dx%d" % observed
        record("SVG_ROOTS_%s" % Path(path).stem.upper().replace("-", "_"),
               observed == expected, "%s observed=%s" % (path, detail))

    covered = len(names) if names else 0
    missing = max(0, pins.required_roles - covered)
    if missing:
        advisories.append(
            "ROLE_COVERAGE_SHORTFALL: %d of %d roles present (%d missing); "
            "not #1380 family compliance" % (covered, pins.required_roles, missing))
    else:
        advisories.append("ROLE_COVERAGE_MET: %d of %d roles present"
                          % (covered, pins.required_roles))
    advisories.append(
        "FINAL_VISUAL_ACCEPTANCE: %s (owner-only; never granted by this tool)" % VISUAL_PENDING)
    if ASSETS + "ui/folder-blue.svg" in pins.svg:
        advisories.append(
            "SVG_DIMENSION_EXCEPTION: ui/folder-blue.svg is 128x108, not the 128x128 "
            "dock family (audit INCONSISTENT-03; pinned as found)")

    failures = [item for item in checks if item["status"] == "FAIL"]
    first = failures[0]["code"] if failures else None
    return {
        "tool": "cdx02_icon_asset_validator",
        "head": head,
        "audited_head": AUDITED_HEAD,
        "blob_source": blobs.get("__source__", BLOB_SOURCE_EXACT),
        "blob_commit": blobs.get("__blob_commit__"),
        "status": "FAIL" if failures else "PASS",
        "checks": checks,
        "advisories": advisories,
        "first_failure": first,
        "counts": {
            "checks": len(checks),
            "pass": len(checks) - len(failures),
            "fail": len(failures),
            "advisories": len(advisories),
            "approved_roles": covered,
            "required_roles": pins.required_roles,
            "missing_roles": missing,
        },
        "visual_status": VISUAL_PENDING,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    verify = sub.add_parser("verify", help="verify committed blobs at an exact head")
    verify.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    verify.add_argument("--head", default=AUDITED_HEAD)
    verify.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        blobs = load_head(args.repo, args.head)
        report = check(blobs, head=args.head)
    except (ValidatorError, OSError, subprocess.SubprocessError) as exc:
        print("VERIFIER_FAIL: %s" % type(exc).__name__, file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for item in report["checks"]:
            print("CHECK %s %s" % (item["code"], item["status"]))
        for advisory in report["advisories"]:
            print("WARN %s" % advisory)
        counts = report["counts"]
        print("SUMMARY checks=%d pass=%d fail=%d approved_roles=%d required_roles=%d missing_roles=%d"
              % (counts["checks"], counts["pass"], counts["fail"],
                 counts["approved_roles"], counts["required_roles"], counts["missing_roles"]))
        print("BLOB_SOURCE %s commit=%s" % (report["blob_source"], report["blob_commit"]))
        print("VERDICT %s visual_status=%s" % (report["status"], report["visual_status"]))
        if report["first_failure"]:
            print("FIRST %s" % report["first_failure"], file=sys.stderr)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
