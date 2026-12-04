"""Five-icon dock gates: bounded frozen jitter, verified v3 pack, CI contracts."""
import hashlib
import json
from pathlib import Path
import re
import struct
import tempfile
import unittest
import zlib

from tests.test_classic_icon_frame_diff import make_rgba_png, png_chunk
from tools.check_classic_icon_frame_diff import APPS, CENTERS, ComparisonError
from tools.check_five_dock_centering import (
    APPROVED_SOURCE_MANIFEST_SHA256, FROZEN, FROZEN_JITTER_MAX, TARGET,
    V3_NORMALIZED_PACK_SHA256, V3_NORMALIZED_RGB_BUCKET, V3_PACK_FILES,
    V3_PACK_RENDERER, compare_five, compare_pack_pixels,
    normalize_rgb_channel, normalized_pack_digest, verify_pack_activation,
    verify_v3_pack_identity
)

ROOT = Path(__file__).resolve().parents[1]
QT = ROOT / "prototype" / "classic"
WORKFLOW = ROOT / ".github" / "workflows" / "classic-qt.yml"
ACCEPTANCE = ROOT / "docs" / "CLASSIC_FIVE_DOCK_PRODUCTION_ACCEPTANCE.md"
V3_PACK_MANIFEST_SHA256 = (
    "df0b7166b0a3269d7f99484d5196633193162eba56b334b25a1ea39f9682a360"
)
# Historical evidence only: these raw exported-manifest bytes are NOT the
# gate, because software antialiasing makes them runner-dependent.
HISTORICAL_CI_EXPORT_SHA256S = (
    "3464d1d03648d8f7814f4337174691d874faa4415c38d5c245dc5fe3f09981ac",
    "8879e5272bad316f5dcc25e4a42666c9da89ab4472ebfbee7eeac3cf46a704d7",
)
V3_RENDERER = "canopy-five-qt-v3"


def make_exact_rgba_png(width, height, changes):
    """Build a PNG with explicit RGBA values at the given (x, y) pixels."""
    stride = width * 4
    pixels = bytearray(bytes((25, 35, 45, 255)) * (width * height))
    for (x, y), rgba in changes.items():
        offset = 4 * (y * width + x)
        pixels[offset:offset + 4] = bytes(rgba)
    scanlines = b"".join(
        b"\x00" + pixels[y * stride:(y + 1) * stride]
        for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr) +
            png_chunk(b"IDAT", zlib.compress(scanlines)) +
            png_chunk(b"IEND", b""))


def make_v3_pack(root, pixel_changes=None):
    """Build a synthetic but structurally valid five-icon v3 export pack."""
    pixel_changes = pixel_changes or {}
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for rel in sorted(V3_PACK_FILES):
        density = int(rel.split("x", 1)[0])
        side = 192 * density
        changes = dict(pixel_changes.get(rel, {}))
        for x, y in ((0, 0), (side - 1, 0), (0, side - 1), (side - 1, side - 1)):
            changes[(x, y)] = (25, 35, 45, 0)
        blob = make_exact_rgba_png(side, side, changes)
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
        rows.append({
            "path": rel, "sha256": hashlib.sha256(blob).hexdigest(),
            "pixels": side,
        })
    manifest = {
        "schema_version": 1, "renderer": V3_RENDERER,
        "source_manifest_sha256": APPROVED_SOURCE_MANIFEST_SHA256,
        "files": rows,
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return root


def lf_approved_art(root):
    """Copy approved art with LF manifest so Windows worktrees match CI bytes."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    source = QT / "assets" / "approved"
    for entry in source.rglob("*"):
        rel = entry.relative_to(source)
        target = root / rel
        if entry.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif entry.name == "manifest.json":
            target.write_bytes(entry.read_bytes().replace(b"\r\n", b"\n"))
        else:
            target.write_bytes(entry.read_bytes())
    return root
