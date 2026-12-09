"""Small binary/tool fixture builders shared by the manifest and rust gates.

Three screenshot-manifest modules carried the same ``_chunk`` + ``_png`` pair
(a valid nonuniform RGBA PNG), two shell-composition modules carried the same
metadata-only pack writer, and two rust-status modules carried the same cargo
lookup. Same bytes, same lookup order; one copy each keeps them that way.

``build_tree`` and ``write_shape_files`` are the two tree builders: two gates
wrote the temporary-tree writer and two wrote the foundation shape tree, both
AST-identical, and the second one takes the required list and tagline as
arguments so this module does not have to import the gate that owns them.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import zlib


def png_chunk(kind: bytes, data: bytes) -> bytes:
    """One PNG chunk: length, type, payload, CRC."""
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff))


def png_bytes(width: int = 8, height: int = 8) -> bytes:
    """Build a valid nonuniform RGBA PNG accepted by mint_classic_qt_smoke."""
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            row.extend((32 + x % 2 + y % 2, 40, 52, 255))
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header)
            + png_chunk(b"IDAT", zlib.compress(b"".join(rows)))
            + png_chunk(b"IEND", b""))


def write_metadata_pack(root: Path, dirname: str, pack_id: str,
                        capabilities=("dock",)) -> Path:
    """Create one valid metadata-only Shell Pack fixture under ``root``."""
    directory = root / dirname
    (directory / "ui").mkdir(parents=True)
    (directory / "ui" / "Main.qml").write_text(
        "// composition fixture; never loaded\n", encoding="utf-8")
    manifest = {
        "manifest_version": 1, "id": pack_id,
        "name": pack_id.rsplit(".", 1)[-1].title(),
        "description": "Composition test fixture pack", "shell_api": 1,
        "kind": "presentation", "ui_engine": "qt-qml",
        "entrypoint": "ui/Main.qml", "capabilities": list(capabilities),
        "switch_strategy": "same-session", "permissions": [],
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory


def valid_pack_manifest():
    """A safe, schema-shaped untrusted Shell Pack metadata mapping."""
    return {
        "manifest_version": 1,
        "id": "com.community.calm.desktop",
        "name": "Calm Desktop",
        "description": "An original Canopy presentation pack",
        "shell_api": 1,
        "kind": "presentation",
        "ui_engine": "qt-qml",
        "entrypoint": "ui/Main.qml",
        "capabilities": ["dock", "app-launcher"],
        "switch_strategy": "same-session",
        "permissions": [],
    }


def cargo_executable():
    """PATH first, then the per-user cargo bin dir; None when absent."""
    exe = "cargo.exe" if os.name == "nt" else "cargo"
    found = shutil.which("cargo")
    if found:
        return found
    fallback = Path.home() / ".cargo" / "bin" / exe
    if fallback.is_file():
        return str(fallback)
    return None


def build_tree(case, files):
    """Write ``files`` under one temporary root, cleaned up with ``case``.

    Text is written with ``newline=""`` so a fixture containing ``\\r\\n`` stays
    byte-identical on every host; ``bytes`` values are written unwrapped.
    """
    directory = tempfile.TemporaryDirectory()
    case.addCleanup(directory.cleanup)
    root = Path(directory.name)
    for relative_path, content in files.items():
        target = root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8", newline="")
    return root


def write_shape_files(root, required, tagline):
    """One placeholder per required shape file, plus the README the gate reads.

    ``required`` and ``tagline`` are the gate's own ``REQUIRED`` and ``TAGLINE``;
    the caller passes them so this module stays independent of that gate.
    """
    for relative in required:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Example\n", encoding="utf-8")
    (root / "README.md").write_text("# Canopy\n" + tagline + "\n", encoding="utf-8")
