#!/usr/bin/env python3
"""Generate the committed PNG fixtures for tests/test_c100_visual_gate.py.

Run from the repository root:

    python tests/fixtures/visual_gate/generate_fixtures.py

The encoder here is intentionally independent of ``tools/qa/visual_gate.py``:
it is a small second implementation of the PNG container and of scanline
filters 0-4, so a decoder bug cannot be hidden by round-tripping through the
gate's own writer.  Every file is deterministic; re-running the script must
produce byte-identical output.

Frames
------
``identical_*``     320x180, both files are the same bytes.
``aa_pixel_*``      320x180, the after frame differs at exactly one pixel by
                    96 units per channel (antialiasing, not a layout change).
``thin_line_*``     1920x1080, the acceptance-run geometry.  The after frame
                    adds a 2-pixel-wide, 240-pixel-tall vertical line: the
                    shape of the menu/popup edge that was invisible before.
``block_*``         320x180, the after frame fills a 100x60 rectangle.
``dimensions_*``    320x180 vs 320x181, to prove the gate refuses, not rescales.
``rgba16_*``        32x32, 16-bit RGB.
``palette_*``       32x32, 8-bit palette (colour type 3).
``interlaced_*``    32x32, genuinely Adam7-interlaced 8-bit RGB.
``truncated_*``     a valid 64x64 RGB PNG cut mid-IDAT.
``oversize_*``      96x96 random RGBA; over a deliberately small byte bound.
``alpha_*``         64x64 RGBA, the after frame changes alpha only.
"""
from __future__ import annotations

import random
import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent

SIGNATURE = b"\x89PNG\r\n\x1a\n"


def chunk(kind: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def paeth(left: int, up: int, upper_left: int) -> int:
    estimate = left + up - upper_left
    pa = abs(estimate - left)
    pb = abs(estimate - up)
    pc = abs(estimate - upper_left)
    if pa <= pb and pa <= pc:
        return left
    if pb <= pc:
        return up
    return upper_left


def filter_rows(pixels: bytes, width: int, height: int, bpp: int, filters: int | str = "cycle") -> bytes:
    """Apply the given (or cycled) PNG row filters and return scanlines."""
    stride = width * bpp
    out = bytearray()
    previous = bytes(stride)
    for y in range(height):
        row = pixels[y * stride:(y + 1) * stride]
        if filters == "cycle":
            filter_type = y % 5
        else:
            filter_type = filters
        out.append(filter_type)
        encoded = bytearray(stride)
        for i in range(stride):
            left = row[i - bpp] if i >= bpp else 0
            up = previous[i]
            upper_left = previous[i - bpp] if i >= bpp else 0
            if filter_type == 0:
                encoded[i] = row[i]
            elif filter_type == 1:
                encoded[i] = (row[i] - left) & 0xFF
            elif filter_type == 2:
                encoded[i] = (row[i] - up) & 0xFF
            elif filter_type == 3:
                encoded[i] = (row[i] - ((left + up) >> 1)) & 0xFF
            elif filter_type == 4:
                encoded[i] = (row[i] - paeth(left, up, upper_left)) & 0xFF
            else:
                raise ValueError(f"bad filter {filter_type}")
        out += encoded
        previous = row
    return bytes(out)


def write_png(
    path: Path,
    width: int,
    height: int,
    depth: int,
    colour_type: int,
    scanlines: bytes,
    plte: bytes | None = None,
    interlace: int = 0,
    compression: int = 9,
) -> None:
    ihdr = struct.pack(
        ">IIBBBBB", width, height, depth, colour_type, 0, 0, interlace
    )
    body = SIGNATURE + chunk(b"IHDR", ihdr)
    if plte is not None:
        body += chunk(b"PLTE", plte)
    body += chunk(b"IDAT", zlib.compress(scanlines, compression))
    body += chunk(b"IEND", b"")
    path.write_bytes(body)


def write_rgb(path: Path, width: int, height: int, pixels: bytes, filters: int | str = "cycle") -> None:
    write_png(
        path,
        width,
        height,
        8,
        2,
        filter_rows(pixels, width, height, 3, filters),
    )


def write_rgba(path: Path, width: int, height: int, pixels: bytes, filters: int | str = "cycle") -> None:
    write_png(
        path,
        width,
        height,
        8,
        6,
        filter_rows(pixels, width, height, 4, filters),
    )


def fill_rgb(width: int, height: int, colour: tuple[int, int, int]) -> bytearray:
    return bytearray(bytes(colour) * (width * height))


def draw_rect(
    buffer: bytearray,
    width: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    colour: tuple[int, int, int],
) -> None:
    for y in range(y0, y1):
        start = (y * width + x0) * 3
        buffer[start:start + (x1 - x0) * 3] = bytes(colour) * (x1 - x0)


def desktop(width: int, height: int) -> bytearray:
    """Deterministic, Canopy-plausible frame: wallpaper, top bar, dock."""
    buffer = fill_rgb(width, height, (18, 20, 24))
    draw_rect(buffer, width, 0, 0, width, max(8, height // 24), (28, 30, 36))
    dock_height = max(6, height // 12)
    dock_width = max(24, width // 3)
    dock_x = (width - dock_width) // 2
    draw_rect(
        buffer,
        width,
        dock_x,
        height - dock_height - max(4, height // 36),
        dock_x + dock_width,
        height - max(4, height // 36),
        (26, 28, 32),
    )
    return buffer


def add_vertical_line(
    buffer: bytearray,
    width: int,
    height: int,
    x: int,
    y0: int,
    y1: int,
    thickness: int,
    colour: tuple[int, int, int],
) -> None:
    for y in range(y0, y1):
        start = (y * width + x) * 3
        buffer[start:start + thickness * 3] = bytes(colour) * thickness


def rgb16_gradient(width: int, height: int) -> bytes:
    out = bytearray()
    for y in range(height):
        for x in range(width):
            out += struct.pack(">HHH", x * 2000 % 65536, y * 2000 % 65536, (x + y) * 700 % 65536)
    return bytes(out)


def palette_image(width: int, height: int) -> tuple[bytes, bytes]:
    palette = bytes((0, 0, 0, 64, 96, 160, 200, 210, 220, 255, 255, 255))
    indices = bytes((x + y) % 4 for y in range(height) for x in range(width))
    return indices, palette


ADAM7 = (
    (0, 0, 8, 8),
    (4, 0, 8, 8),
    (0, 4, 4, 8),
    (2, 0, 4, 4),
    (0, 2, 2, 4),
    (1, 0, 2, 2),
    (0, 1, 1, 2),
)


def adam7_scanlines(pixels: bytes, width: int, height: int) -> bytes:
    """Encode real Adam7 passes (filter 0) for a 3-channel 8-bit image."""
    out = bytearray()
    for x0, y0, dx, dy in ADAM7:
        pass_width = (width - x0 + dx - 1) // dx
        pass_height = (height - y0 + dy - 1) // dy
        if pass_width <= 0 or pass_height <= 0:
            continue
        for py in range(pass_height):
            out.append(0)
            y = y0 + py * dy
            for px in range(pass_width):
                x = x0 + px * dx
                start = (y * width + x) * 3
                out += pixels[start:start + 3]
    return bytes(out)


def main() -> None:
    # identical: one buffer, encoded twice with identical settings.
    base = desktop(320, 180)
    write_rgb(HERE / "identical_before.png", 320, 180, bytes(base), filters="cycle")
    write_rgb(HERE / "identical_after.png", 320, 180, bytes(base), filters="cycle")

    # one antialiased pixel: +96 on every channel, invisible at cell scale.
    base = desktop(320, 180)
    noisy = bytearray(base)
    index = (90 * 320 + 160) * 3
    noisy[index:index + 3] = bytes((114, 116, 120))
    write_rgb(HERE / "aa_pixel_before.png", 320, 180, bytes(base), filters=4)
    write_rgb(HERE / "aa_pixel_after.png", 320, 180, bytes(noisy), filters=4)

    # thin vertical line on a 1920x1080 frame: 2 px wide, 240 px tall.
    base = desktop(1920, 1080)
    line = bytearray(base)
    add_vertical_line(line, 1920, 1080, 900, 300, 540, 2, (255, 255, 255))
    write_rgb(HERE / "thin_line_before.png", 1920, 1080, bytes(base), filters=0)
    write_rgb(HERE / "thin_line_after.png", 1920, 1080, bytes(line), filters=0)

    # large block: 100x60 white rectangle.
    base = desktop(320, 180)
    block = bytearray(base)
    draw_rect(block, 320, 40, 40, 140, 100, (255, 255, 255))
    write_rgb(HERE / "block_before.png", 320, 180, bytes(base), filters="cycle")
    write_rgb(HERE / "block_after.png", 320, 180, bytes(block), filters="cycle")

    # differing dimensions: 320x180 vs 320x181.
    write_rgb(HERE / "dimensions_before.png", 320, 180, bytes(desktop(320, 180)), filters=2)
    write_rgb(HERE / "dimensions_after.png", 320, 181, bytes(desktop(320, 181)), filters=2)

    # 16-bit RGB: a valid PNG this gate must refuse.
    scanlines = filter_rows(rgb16_gradient(32, 32), 32, 32, 6, 0)
    write_png(HERE / "rgba16_before.png", 32, 32, 16, 2, scanlines)
    write_png(HERE / "rgba16_after.png", 32, 32, 16, 2, scanlines)

    # palette (colour type 3).
    indices, palette = palette_image(32, 32)
    write_png(
        HERE / "palette_before.png", 32, 32, 8, 3,
        filter_rows(indices, 32, 32, 1, 0), plte=palette,
    )
    write_png(
        HERE / "palette_after.png", 32, 32, 8, 3,
        filter_rows(indices, 32, 32, 1, 0), plte=palette,
    )

    # genuinely interlaced 32x32 RGB.
    pixels = bytes(desktop(32, 32))
    write_png(
        HERE / "interlaced_before.png", 32, 32, 8, 2,
        adam7_scanlines(pixels, 32, 32), interlace=1,
    )
    write_png(
        HERE / "interlaced_after.png", 32, 32, 8, 2,
        adam7_scanlines(pixels, 32, 32), interlace=1,
    )

    # truncated: cut 40% off a valid 64x64 file.
    valid = SIGNATURE
    body = desktop(64, 64)
    valid += chunk(
        b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)
    )
    valid += chunk(b"IDAT", zlib.compress(filter_rows(bytes(body), 64, 64, 3, 0), 9))
    valid += chunk(b"IEND", b"")
    (HERE / "truncated_before.png").write_bytes(valid[: int(len(valid) * 0.6)])
    (HERE / "truncated_after.png").write_bytes(valid)

    # oversize: seeded incompressible RGBA, so the byte bound is testable.
    rng = random.Random(20261203)
    noise = bytes(rng.getrandbits(8) for _ in range(96 * 96 * 4))
    write_rgba(HERE / "oversize_before.png", 96, 96, noise, filters=0)
    write_rgba(HERE / "oversize_after.png", 96, 96, noise, filters=0)

    # alpha-only change: 16x16 translucent block.
    opaque = bytearray(b"\xff" * (64 * 64 * 4))
    for y in range(64):
        for x in range(64):
            i = (y * 64 + x) * 4
            opaque[i:i + 3] = bytes((40, 44, 52))
    translucent = bytearray(opaque)
    for y in range(16, 32):
        for x in range(16, 32):
            translucent[(y * 64 + x) * 4 + 3] = 128
    write_rgba(HERE / "alpha_before.png", 64, 64, bytes(opaque), filters=0)
    write_rgba(HERE / "alpha_after.png", 64, 64, bytes(translucent), filters=0)


if __name__ == "__main__":
    main()
