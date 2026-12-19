#!/usr/bin/env python3
"""Deterministic, provenance-linked owner icon derivative builder.

Scope: the eight SHA-locked Classic owner masters at
``prototype/classic/assets/owner_icons_20261126/``. This builder writes ONLY
into its own directory and never touches a master, approved-art copy, QML,
C++, wallpaper, dock geometry or global configuration.

Owner-gated decision (agent140 provenance spec, 2026-11-29):
  * provenance is verified; there is no transparency defect;
  * no optical defect is proven by the edge-energy heuristic;
  * all eight default transforms are ``copy`` (dx=0, dy=0, alpha_cleanup=false);
  * the optional Terminal (0,+12) A/B candidate is NOT applied by this builder.

Modes:
  generate   rebuild the eight PNGs and the additive manifest in this folder
  verify     fail-closed proof that committed bytes equal a fresh rebuild and
             that every derivative pixel change is translation/alpha-only

No Pillow, network, clock, random input or metadata is used. Re-running this
script on the same masters always emits identical bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.audit_approved_icon_optics import (  # noqa: E402
    AuditError, audit_art, decode_rgba_png,
)

SOURCE_DIR = ROOT / "prototype" / "classic" / "assets" / "owner_icons_20261126"
OUTPUT_DIR = Path(__file__).resolve().parent
SOURCE_MANIFEST_SHA256 = (
    "98890a2e13dd2b8a349effd93118f5d3e67a839a38c3d2a7766b88ca54d4642b"
)
SOURCE_ZIP_SHA256 = (
    "d84916fbe66f05821167c73b3fa5bde1a039547fb6f5d7969c666b1f2457415d"
)
NAMES = (
    "Browser", "Mail", "Files", "Calendar",
    "Photos", "Music", "Terminal", "Settings",
)
CANVAS = 1254
ALPHA_THRESHOLD = 8
CORNER_ALPHA_MAX = 8
BBOX_TOLERANCE = 2
MAX_SHIFT_PX = 12
MAX_FILE_BYTES = 4_000_000
ENCODER = "png-rgba8-filter0-single-idat-zlib6-no-ancillary"

# Default, owner-gated decisions. There is deliberately no translation in
# this set; keep the full transform vocabulary so verify() can prove that a
# future owner-approved shift would still be bounded and design-invariant.
DECISIONS = {
    name: {"kind": "copy", "dx": 0, "dy": 0, "alpha_cleanup": False}
    for name in NAMES
}


class DerivativeError(ValueError):
    """Fail closed on any source, manifest, transform or output mismatch."""


def sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def read_regular(path: Path, limit: int = MAX_FILE_BYTES) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise DerivativeError("missing or linked path: " + str(path))
    size = path.stat().st_size
    if not 1 <= size <= limit:
        raise DerivativeError("unsafe file size: " + str(path))
    return path.read_bytes()


def measure(width: int, height: int, rgba: bytes) -> dict:
    if (width, height) != (CANVAS, CANVAS) or len(rgba) != width * height * 4:
        raise DerivativeError("unexpected RGBA canvas")
    min_x, min_y, max_x, max_y = width, height, -1, -1
    border_max = 0
    transparent_rgb = 0
    for y in range(height):
        row = y * width * 4
        for x in range(width):
            i = row + x * 4
            alpha = rgba[i + 3]
            if alpha > ALPHA_THRESHOLD:
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)
            if x in (0, width - 1) or y in (0, height - 1):
                border_max = max(border_max, alpha)
            if alpha == 0 and (rgba[i] or rgba[i + 1] or rgba[i + 2]):
                transparent_rgb += 1
    if max_x < 0:
        raise DerivativeError("empty alpha bbox")
    bbox = [min_x, min_y, max_x + 1, max_y + 1]
    if not (0 <= bbox[0] < bbox[2] <= width and
            0 <= bbox[1] < bbox[3] <= height):
        raise DerivativeError("alpha bbox outside canvas")
    corners = [rgba[4 * (y * width + x) + 3]
               for x, y in ((0, 0), (width - 1, 0),
                            (0, height - 1), (width - 1, height - 1))]
    return {
        "alpha_bbox": bbox,
        "corner_alphas": corners,
        "border_max_alpha": border_max,
        "transparent_nonzero_rgb": transparent_rgb,
    }


def validate_decision(name: str, decision: dict) -> None:
    if not isinstance(decision, dict):
        raise DerivativeError("invalid transform for " + name)
    kind = decision.get("kind")
    if kind not in ("copy", "translate"):
        raise DerivativeError("unsupported transform kind for " + name)
    dx, dy = decision.get("dx"), decision.get("dy")
    if (type(dx) is not int or type(dy) is not int or
            abs(dx) > MAX_SHIFT_PX or abs(dy) > MAX_SHIFT_PX):
        raise DerivativeError("transform exceeds bounded shift for " + name)
    if kind == "copy" and (dx, dy) != (0, 0):
        raise DerivativeError("copy transform must use zero offset")
    if decision.get("alpha_cleanup") is not False:
        raise DerivativeError("alpha cleanup is not authorized in this set")


def transform_rgba(source: bytes, decision: dict) -> bytes:
    if decision["kind"] == "copy":
        return source
    dx, dy = decision["dx"], decision["dy"]
    out = bytearray(len(source))
    stride = CANVAS * 4
    for y in range(CANVAS):
        sy = y - dy
        if not 0 <= sy < CANVAS:
            continue
        src_row = sy * stride
        dst_row = y * stride
        if dx >= 0:
            span = CANVAS - dx
            if span > 0:
                out[dst_row + dx * 4:dst_row + stride] = (
                    source[src_row:src_row + span * 4]
                )
        else:
            span = CANVAS + dx
            if span > 0:
                out[dst_row:dst_row + span * 4] = (
                    source[src_row - dx * 4:src_row + stride]
                )
    return bytes(out)


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + kind + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))


def encode_rgba(rgba: bytes) -> bytes:
    raw = bytearray()
    stride = CANVAS * 4
    for y in range(CANVAS):
        raw.append(0)  # filter type 0 on every scanline
        raw.extend(rgba[y * stride:(y + 1) * stride])
    return (b"\x89PNG\r\n\x1a\n"
            + png_chunk(b"IHDR", struct.pack(">IIBBBBB", CANVAS, CANVAS,
                                             8, 6, 0, 0, 0))
            + png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + png_chunk(b"IEND", b""))


def translation_proof(source: bytes, derivative: bytes, decision: dict) -> dict:
    """Every changed pixel must be the declared whole-pixel move, nothing else."""
    dx, dy = decision["dx"], decision["dy"]
    moved = vacated = unexpected = 0
    stride = CANVAS * 4
    for y in range(CANVAS):
        sy = y - dy
        for x in range(CANVAS):
            d = y * stride + x * 4
            if 0 <= sy < CANVAS and 0 <= x - dx < CANVAS:
                s = sy * stride + (x - dx) * 4
                unexpected += int(derivative[d:d + 4] != source[s:s + 4])
                moved += int(s != d and derivative[d:d + 4] != b"\x00\x00\x00\x00")
            else:
                vacated += 1
                unexpected += int(derivative[d:d + 4] != b"\x00\x00\x00\x00")
    return {
        "kind": decision["kind"],
        "dx": dx,
        "dy": dy,
        "moved_pixels": moved,
        "vacated_pixels": vacated,
        "unexpected_rgba_pixels": unexpected,
    }


def build() -> tuple[dict, dict[str, bytes], dict]:
    source_manifest_bytes = read_regular(
        SOURCE_DIR / "manifest.json", limit=128_000)
    if sha256(source_manifest_bytes) != SOURCE_MANIFEST_SHA256:
        raise DerivativeError("source manifest SHA mismatch")
    source_manifest = json.loads(source_manifest_bytes.decode("utf-8"))
    if (source_manifest.get("schema_version") != 1 or
            source_manifest.get("kind") != "owner-icons-preview-not-approved" or
            source_manifest.get("source_zip_sha256") != SOURCE_ZIP_SHA256):
        raise DerivativeError("source manifest provenance mismatch")
    if [row["name"] for row in source_manifest["icons"]] != list(NAMES):
        raise DerivativeError("source manifest icon inventory changed")
    by_name = {row["name"]: row for row in source_manifest["icons"]}

    files: dict[str, bytes] = {}
    proofs: dict[str, dict] = {}
    rows = []
    for name in NAMES:
        decision = DECISIONS[name]
        validate_decision(name, decision)
        row = by_name[name]
        relative = "icons/" + name + ".png"
        if row.get("path") != relative:
            raise DerivativeError("unexpected source path: " + name)
        source_bytes = read_regular(SOURCE_DIR / relative)
        if sha256(source_bytes) != row["sha256"]:
            raise DerivativeError("source PNG SHA mismatch: " + name)
        width, height, source_rgba = decode_rgba_png(source_bytes)
        source_measure = measure(width, height, source_rgba)
        declared = row.get("alpha_bbox")
        if not (isinstance(declared, list) and len(declared) == 4 and
                all(type(v) is int for v in declared) and
                all(abs(a - b) <= BBOX_TOLERANCE
                    for a, b in zip(source_measure["alpha_bbox"], declared))):
            raise DerivativeError("source alpha bbox outside tolerance: " + name)

        derivative_rgba = transform_rgba(source_rgba, decision)
        if decision["kind"] == "copy":
            derivative_bytes = source_bytes
        else:
            derivative_bytes = encode_rgba(derivative_rgba)
        derivative_width, derivative_height, decoded = decode_rgba_png(
            derivative_bytes)
        if (derivative_width, derivative_height) != (CANVAS, CANVAS) or (
                decoded != derivative_rgba):
            raise DerivativeError("deterministic re-encode failed: " + name)
        result = measure(derivative_width, derivative_height, decoded)
        if (max(result["corner_alphas"]) > CORNER_ALPHA_MAX or
                result["border_max_alpha"] > ALPHA_THRESHOLD):
            raise DerivativeError("transparent canvas invariant failed: " + name)
        if result["transparent_nonzero_rgb"] != 0:
            raise DerivativeError("RGB bled into transparent pixels: " + name)
        if result["alpha_bbox"] != source_measure["alpha_bbox"] and (
                decision["kind"] != "translate"):
            raise DerivativeError("copy changed alpha bbox: " + name)

        proof = translation_proof(source_rgba, decoded, decision)
        if proof["unexpected_rgba_pixels"]:
            raise DerivativeError("pixel change is not translation-only: " + name)
        if decision["kind"] == "copy" and (
                derivative_bytes != source_bytes or decoded != source_rgba):
            raise DerivativeError("copy is not byte-identical: " + name)
        proofs[name] = proof
        files[relative] = derivative_bytes
        digest = sha256(derivative_bytes)
        rows.append({
            "name": name,
            "path": relative,
            "sha256": digest,
            "derivative_sha256": digest,
            "source_sha256": row["sha256"],
            "transform": {
                "kind": decision["kind"],
                "dx": decision["dx"],
                "dy": decision["dy"],
                "alpha_cleanup": decision["alpha_cleanup"],
            },
            "width": CANVAS,
            "height": CANVAS,
            "alpha_bbox": result["alpha_bbox"],
        })

    manifest = {
        "schema_version": 1,
        "kind": "owner-icons-preview-not-approved",
        "source_zip_sha256": SOURCE_ZIP_SHA256,
        "canvas": {
            "width": CANVAS,
            "height": CANVAS,
            "alpha_threshold": ALPHA_THRESHOLD,
            "corner_alpha_max": CORNER_ALPHA_MAX,
            "bbox_tolerance": BBOX_TOLERANCE,
        },
        "provenance": {
            "kind": "bounded-optical-preview-derivatives-only",
            "source_manifest_sha256": SOURCE_MANIFEST_SHA256,
            "transform_cap_px": MAX_SHIFT_PX,
            "encoder": ENCODER,
            "owner_visual_acceptance": "AWAITING_OWNER_FINAL_VISUAL_ACCEPTANCE",
        },
        "icons": rows,
    }
    files["manifest.json"] = (
        json.dumps(manifest, indent=2, ensure_ascii=True) + "\n"
    ).encode("utf-8")
    return manifest, files, proofs


def safe_output_dir() -> None:
    out = OUTPUT_DIR.resolve()
    src = SOURCE_DIR.resolve()
    if out == src or src in out.parents or out in src.parents:
        raise DerivativeError("refusing to write into the master directory")


def generate() -> int:
    safe_output_dir()
    manifest, files, proofs = build()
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
        "icons": [
            {
                "name": row["name"],
                "source_sha256": row["source_sha256"],
                "derivative_sha256": row["derivative_sha256"],
                "byte_identical": (
                    row["source_sha256"] == row["derivative_sha256"]),
                "transform": row["transform"],
                "proof": proofs[row["name"]],
            }
            for row in manifest["icons"]
        ],
    }
    print(json.dumps(report, indent=2))
    return 0


def verify() -> int:
    safe_output_dir()
    manifest, expected, proofs = build()
    manifest_path = OUTPUT_DIR / "manifest.json"
    if read_regular(manifest_path, limit=128_000) != expected["manifest.json"]:
        raise DerivativeError("manifest is not a fresh deterministic rebuild")
    actual_files = {
        str(path.relative_to(OUTPUT_DIR)).replace("\\", "/")
        for path in OUTPUT_DIR.rglob("*") if path.is_file()
    }
    allowed = set(expected) | {"generate_derivatives.py", "README.md"}
    if actual_files - allowed:
        raise DerivativeError("unexpected files in derivative directory: " +
                              ", ".join(sorted(actual_files - allowed)))
    if not allowed - {"README.md", "generate_derivatives.py"} <= actual_files:
        raise DerivativeError("missing derivative artifact")
    for relative, blob in expected.items():
        if read_regular(OUTPUT_DIR / relative) != blob:
            raise DerivativeError("derivative is not a fresh rebuild: " + relative)
    try:
        optics = audit_art(OUTPUT_DIR, manifest_path)
    except AuditError as exc:
        raise DerivativeError("verifier-incompatible manifest: " + str(exc)) from exc
    if not optics["all_sha256_verified"] or len(optics["icons"]) != len(NAMES):
        raise DerivativeError("optics audit failed on derivative set")
    report = {
        "status": "PASS",
        "manifest_sha256": sha256(expected["manifest.json"]),
        "source_manifest_sha256": SOURCE_MANIFEST_SHA256,
        "verifier_compatible": True,
        "all_transforms_copy": all(
            row["transform"]["kind"] == "copy" and
            row["transform"]["dx"] == 0 and
            row["transform"]["dy"] == 0 and
            row["transform"]["alpha_cleanup"] is False
            for row in manifest["icons"]),
        "all_derivatives_byte_identical_to_master": all(
            row["source_sha256"] == row["derivative_sha256"]
            for row in manifest["icons"]),
        "icons": [
            {
                "name": row["name"],
                "source_sha256": row["source_sha256"],
                "derivative_sha256": row["derivative_sha256"],
                "alpha_bbox": row["alpha_bbox"],
                "proof": proofs[row["name"]],
            }
            for row in manifest["icons"]
        ],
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
        print("CANOPY_OWNER_DERIVATIVE_FAIL: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
