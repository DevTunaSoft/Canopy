#!/usr/bin/env python3
"""Deterministic, fail-closed successor to the unmerged #778 icon preview.

Provenance rule: the ONLY accepted source art is the eight SHA-locked owner
masters in ``prototype/classic/assets/approved/``. Every output PNG is an exact
byte copy (copy transform, dx=0, dy=0, alpha_cleanup=false); there is no
re-encode, redraw, recolor, alpha cleanup, translation, wallpaper/dock/QML or
global-configuration change.

The manifest provenance gate rejects any equality with the eight digests of
the unapproved #632 pack (``owner_icons_20261126``), which agent191 proved were
reused byte-for-byte by #778. It also re-verifies the approved manifest SHA
and all eight approved-master SHA-256 pins on every generate/verify run.

Modes:
  generate   rebuild only this directory's eight PNG copies + manifest
  verify     fail-closed proof of byte identity, provenance gate and optics

Standard library only; no network, clock, random input or metadata is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path
import sys

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.audit_approved_icon_optics import (  # noqa: E402
    AuditError, audit_art,
)

APPROVED_DIR = ROOT / "prototype" / "classic" / "assets" / "approved"
OUTPUT_DIR = Path(__file__).resolve().parent

# Exact approved manifest at base tip f1186683a0bc35d12870fcf87555841ec031e96b.
APPROVED_MANIFEST_BLOB = (
    "b120dc891a614ddbc5ef863514424112c02efee6"
)
APPROVED_MANIFEST_SHA256 = (
    "5aa040ddbfeddbd38dcbd1808710676982efbc4146987c42e93eaa57ad0d4737"
)
BASE_TIP = "f1186683a0bc35d12870fcf87555841ec031e96b"

NAMES = (
    "Browser", "Mail", "Files", "Calendar",
    "Photos", "Music", "Terminal", "Settings",
)
APPROVED_MASTER_PATHS = {
    "Browser": "icons/Browser_Option_3.png",
    "Mail": "icons/Mail_Option_5.png",
    "Files": "icons/Files_Option_2.png",
    "Calendar": "icons/Calendar_Option_3.png",
    "Photos": "icons/Photos_Option_2.png",
    "Music": "icons/Music_Option_3.png",
    "Terminal": "icons/Terminal_Option_4.png",
    "Settings": "icons/Settings_Option_8.png",
}
APPROVED_MASTER_SHA256S = {
    "Browser": "28283672dec0621172f3cf793dc6f00174fdce944d986ff144a1d2d1a881469a",
    "Mail": "7baad00f0ddd507b1def24dc067e949e32991e3db06d246bf3a61ec9eaf98b79",
    "Files": "aa659307d1a5273fdaa61a9df6f8f70546882d6e89b1380b23ff0f9eb59bf57b",
    "Calendar": "c99c3356a178f8d0a28c809fada712c8df571c12db8d0f3472521f732fa559b2",
    "Photos": "8ed643b8f67e676ae1ffddfd997cc1156fbc859acfd1e9c935c2b9085e11fc5f",
    "Music": "57ca966467597ad0ea8485b51701d8856b2584dd3b28bd194010ffeed149c43f",
    "Terminal": "40473e715b42037d2619c87e37fa1757419b6a1cdf99cb9ce5236d6bbfd929a5",
    "Settings": "7ee4434d0acf34c676a3d3d908ee363b2553228debd5f7157b3693f7faee6a79",
}

# Unapproved #632 pack digests, recomputed from the exact bytes at #632 head
# be73e4f38d81773b0cb239158ff229bda30d7cb7 by agent191 and independently
# re-verified for this successor. Any equality is an automatic hard failure.
REJECTED_632_SHA256S = frozenset({
    "a6fc7c60e418cd4b7ea2c9d96141c2ebbc0e237f14d69550327d6735fd3dd6e9",
    "5e7cff302bc2ff1f0ada410f7b74db7e9ebb8e76894c28ed1257c5752531d08a",
    "cb3282b4b246f720b0125fab0432135560acb9084ec5b1c3588dc1766713a31f",
    "093af486630b972395a47b4b1732c89a5fb9f1badf984f1c3d8e8b9e6e8bf267",
    "2dde5b6084d17efb85efe97bf1d55d9b70b9ff3c62f89defee2bbbe4461a6df2",
    "be3dfeffaf0d51f8f72a005963b1f940a7cea8b996319ab66eff5dd23eb9eb62",
    "e9cc4b2787c1200e16f71e2058a21a9308e84dcebadd451bdb933d05e1b126cc",
    "9b790a50a4c04eb7d579c4b9fe54e0d9b2d0d3fd0b45d58b1fa5bf256dd971d9",
})

# These three icons must remain exactly as the approved masters define them.
PRESERVED_UNCHANGED = frozenset({"Calendar", "Photos", "Music"})

MAX_FILE_BYTES = 12_000_000
DIGEST_FIELDS = ("sha256", "source_sha256", "approved_master_sha256",
                 "derivative_sha256")


class DerivativeError(ValueError):
    """Fail closed on any source, transform, digest or output mismatch."""


def sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def read_regular(path: Path, limit: int = MAX_FILE_BYTES) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise DerivativeError("missing or linked path: " + str(path))
    size = path.stat().st_size
    if not 1 <= size <= limit:
        raise DerivativeError("unsafe file size: " + str(path))
    return path.read_bytes()


def png_dimensions(blob: bytes) -> tuple[int, int]:
    if not blob.startswith(b"\x89PNG\r\n\x1a\n") or len(blob) < 33:
        raise DerivativeError("invalid PNG signature")
    if blob[12:16] != b"IHDR":
        raise DerivativeError("first PNG chunk is not IHDR")
    width, height, depth, mode, comp, filt, interlace = struct.unpack(
        ">IIBBBBB", blob[16:29])
    if not (32 <= width <= 4096 and 32 <= height <= 4096
            and depth == 8 and mode == 6 and comp == 0
            and filt == 0 and interlace == 0):
        raise DerivativeError("unsupported PNG encoding for approved master")
    return width, height


def safe_output_dir() -> None:
    out = OUTPUT_DIR.resolve()
    if out == APPROVED_DIR.resolve() or out in APPROVED_DIR.resolve().parents \
            or APPROVED_DIR.resolve() in out.parents:
        raise DerivativeError("refusing to write into the approved master dir")


def provenance_gate(manifest: dict) -> dict:
    """Reject #632 equality and re-prove the approved-master digest chain.

    Every claim digest in the eight icon rows and the approved-manifest pin is
    checked against the #632 deny list. The deny list itself is intentionally
    NOT treated as a claim, because it must be allowed to record those hashes.
    """
    if not isinstance(manifest, dict):
        raise DerivativeError("manifest is not an object")
    if manifest.get("schema_version") != 1:
        raise DerivativeError("unsupported manifest schema")
    if manifest.get("kind") != "owner-icons-approved-copy-successor":
        raise DerivativeError("unexpected manifest kind")
    provenance = manifest.get("provenance")
    if not isinstance(provenance, dict):
        raise DerivativeError("missing provenance block")
    if provenance.get("approval_manifest_sha256") != APPROVED_MANIFEST_SHA256:
        raise DerivativeError("approved manifest SHA pin changed")
    if provenance.get("approval_manifest_blob") != APPROVED_MANIFEST_BLOB:
        raise DerivativeError("approved manifest blob pin changed")
    if set(provenance.get("rejected_632_sha256", [])) != REJECTED_632_SHA256S:
        raise DerivativeError("#632 deny list changed")
    if provenance.get("owner_visual_acceptance") != (
            "AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE"):
        raise DerivativeError("owner acceptance marker changed")
    if not set(APPROVED_MASTER_SHA256S.values()).isdisjoint(
            REJECTED_632_SHA256S):
        raise DerivativeError("approved and #632 digest sets overlap")

    if provenance.get("approval_manifest_sha256") in REJECTED_632_SHA256S:
        raise DerivativeError("#632 digest used as approved manifest pin")

    rows = manifest.get("icons")
    if not isinstance(rows, list) or len(rows) != len(NAMES):
        raise DerivativeError("manifest icon inventory changed")
    if [row.get("name") for row in rows] != list(NAMES):
        raise DerivativeError("manifest icon order changed")
    for row in rows:
        name = row["name"]
        if row.get("approved_master_path") != APPROVED_MASTER_PATHS[name]:
            raise DerivativeError("approved master path changed: " + name)
        for field in DIGEST_FIELDS:
            claim = row.get(field)
            if claim in REJECTED_632_SHA256S:
                raise DerivativeError(
                    "#632 digest rejected in manifest: " + name + "/" + field)
        if row.get("approved_master_sha256") != APPROVED_MASTER_SHA256S[name]:
            raise DerivativeError("approved master SHA pin mismatch: " + name)
        if not (row.get("source_sha256") == row.get("sha256")
                == row.get("derivative_sha256")
                == APPROVED_MASTER_SHA256S[name]):
            raise DerivativeError("copy chain is not byte-identical: " + name)
        transform = row.get("transform")
        if transform != {"kind": "copy", "dx": 0, "dy": 0,
                         "alpha_cleanup": False}:
            raise DerivativeError("unauthorized transform for " + name)
        expected_preserved = name in PRESERVED_UNCHANGED
        if row.get("preserved_unchanged") is not expected_preserved:
            raise DerivativeError("preserved marker mismatch: " + name)
        if row.get("path") != "icons/" + name + ".png":
            raise DerivativeError("unexpected derivative path: " + name)
    return {
        "status": "PASS",
        "approved_manifest_sha256_verified": True,
        "approved_master_sha256s_verified": len(NAMES),
        "rejected_632_digest_equality_count": 0,
        "all_transforms_copy_zero_offset_no_alpha_cleanup": True,
        "preserved_unchanged": sorted(PRESERVED_UNCHANGED),
        "wallpaper_dock_qml_change": False,
    }


def build() -> tuple[dict, dict[str, bytes], dict]:
    approval_bytes = read_regular(
        APPROVED_DIR / "manifest.json", limit=128_000)
    if sha256(approval_bytes) != APPROVED_MANIFEST_SHA256:
        raise DerivativeError("approved manifest SHA-256 mismatch")
    approval = json.loads(approval_bytes.decode("utf-8"))
    if approval.get("schema_version") != 1:
        raise DerivativeError("approved manifest schema changed")
    approved_rows = {
        row["name"]: row for row in approval.get("icons", [])
    }
    if set(approved_rows) != set(NAMES):
        raise DerivativeError("approved manifest icon inventory changed")

    files: dict[str, bytes] = {}
    rows = []
    for name in NAMES:
        relative = APPROVED_MASTER_PATHS[name]
        row = approved_rows[name]
        if row.get("path") != relative:
            raise DerivativeError("approved manifest path changed: " + name)
        if row.get("sha256") != APPROVED_MASTER_SHA256S[name]:
            raise DerivativeError("approved manifest digest changed: " + name)
        source = read_regular(APPROVED_DIR / relative)
        if sha256(source) != APPROVED_MASTER_SHA256S[name]:
            raise DerivativeError("approved master bytes changed: " + name)
        # The only accepted transform is an exact byte copy.
        derivative = source
        width, height = png_dimensions(derivative)
        target = "icons/" + name + ".png"
        files[target] = derivative
        rows.append({
            "name": name,
            "path": target,
            "sha256": sha256(derivative),
            "derivative_sha256": sha256(derivative),
            "source_sha256": APPROVED_MASTER_SHA256S[name],
            "approved_master_path": relative,
            "approved_master_sha256": APPROVED_MASTER_SHA256S[name],
            "transform": {"kind": "copy", "dx": 0, "dy": 0,
                          "alpha_cleanup": False},
            "width": width,
            "height": height,
            "preserved_unchanged": name in PRESERVED_UNCHANGED,
        })

    manifest = {
        "schema_version": 1,
        "kind": "owner-icons-approved-copy-successor",
        "base_tip": BASE_TIP,
        "supersedes": {
            "pr": 778,
            "head": "effe9e822e27c14581a9fe34494a3ff6aeea35e3",
            "defect": "eight PNGs byte-identical to unapproved #632 pack",
        },
        "provenance": {
            "approval_source": "prototype/classic/assets/approved/manifest.json",
            "approval_manifest_blob": APPROVED_MANIFEST_BLOB,
            "approval_manifest_sha256": APPROVED_MANIFEST_SHA256,
            "source_policy": "exact byte copies of the eight approved masters",
            "transform": "copy; dx=0; dy=0; alpha_cleanup=false",
            "rejected_632_sha256": sorted(REJECTED_632_SHA256S),
            "wallpaper_dock_qml_change": False,
            "owner_visual_acceptance": (
                "AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE"
            ),
        },
        "icons": rows,
    }
    gate = provenance_gate(manifest)
    files["manifest.json"] = (
        json.dumps(manifest, indent=2, ensure_ascii=True) + "\n"
    ).encode("utf-8")
    return manifest, files, gate


def generate() -> int:
    safe_output_dir()
    manifest, files, gate = build()
    (OUTPUT_DIR / "icons").mkdir(parents=True, exist_ok=True)
    for relative, blob in files.items():
        path = OUTPUT_DIR / relative
        if path.is_symlink():
            raise DerivativeError("refusing to replace a symlink: " + str(path))
        if not path.exists() or path.read_bytes() != blob:
            path.write_bytes(blob)
    report = {
        "status": "GENERATED",
        "manifest_sha256": sha256(files["manifest.json"]),
        "provenance_gate": gate,
        "icons": [
            {
                "name": row["name"],
                "approved_master_sha256": row["approved_master_sha256"],
                "derivative_sha256": row["sha256"],
                "byte_identical": (
                    row["approved_master_sha256"] == row["sha256"]),
                "transform": row["transform"],
            }
            for row in manifest["icons"]
        ],
    }
    print(json.dumps(report, indent=2))
    return 0


def verify() -> int:
    safe_output_dir()
    manifest, expected, gate = build()
    manifest_path = OUTPUT_DIR / "manifest.json"
    if read_regular(manifest_path, limit=128_000) != expected["manifest.json"]:
        raise DerivativeError("manifest is not a deterministic rebuild")
    actual = {
        str(path.relative_to(OUTPUT_DIR)).replace("\\", "/")
        for path in OUTPUT_DIR.rglob("*") if path.is_file()
    }
    allowed = set(expected) | {"generate_approved_successor.py", "README.md"}
    if actual - allowed:
        raise DerivativeError("unexpected files: " + ", ".join(
            sorted(actual - allowed)))
    if not set(expected) <= actual:
        raise DerivativeError("missing derivative artifact")
    for relative in ("wallpaper", "dock", "QML"):
        if any(relative.lower() in path.lower() for path in actual):
            raise DerivativeError("visual-scope path in successor dir: "
                                  + relative)
    for relative, blob in expected.items():
        if read_regular(OUTPUT_DIR / relative) != blob:
            raise DerivativeError("not a deterministic rebuild: " + relative)
    try:
        optics = audit_art(OUTPUT_DIR, manifest_path)
    except AuditError as exc:
        raise DerivativeError("optics audit failed: " + str(exc)) from exc
    if not optics["all_sha256_verified"] or len(optics["icons"]) != len(NAMES):
        raise DerivativeError("optics verifier did not accept the manifest")
    report = {
        "status": "PASS",
        "manifest_sha256": sha256(expected["manifest.json"]),
        "provenance_gate": gate,
        "verifier_compatible": True,
        "all_derivatives_byte_identical_to_approved_masters": all(
            row["approved_master_sha256"] == row["sha256"]
            for row in manifest["icons"]),
        "optics_icons_verified": len(optics["icons"]),
    }
    print(json.dumps(report, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("generate", "verify"), nargs="?",
                        default="verify")
    args = parser.parse_args(argv)
    try:
        return generate() if args.mode == "generate" else verify()
    except (DerivativeError, AuditError, OSError, ValueError, KeyError,
            TypeError, json.JSONDecodeError) as exc:
        print("CANOPY_APPROVED_SUCCESSOR_FAIL: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
