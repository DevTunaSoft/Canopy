#!/usr/bin/env python3
"""Compare two PNG captures and print one JSON visual verdict.

This gate is deliberately boring: it decodes both PNGs with :mod:`zlib` and
:mod:`struct` (no Pillow, no numpy), reduces them to the same 64-column grid the
approved ``tools/qa/visual_regression.py`` gate records, and reports the
numbers behind the verdict instead of only a boolean.

Verdict
-------
``PASS``
    Every configured threshold held.
``REGRESSED``
    At least one threshold failed; ``failed_thresholds`` names them in a fixed
    order and ``primary_failure`` is the first.
``REFUSED``
    An input was not something this gate can compare honestly (different
    dimensions, non-8-bit, palette, interlaced, truncated, oversized).  The
    gate never rescales, repairs or guesses; ``reason`` and ``detail`` say why.

Merged thresholds (unchanged from ``visual_regression.py``)
-----------------------------------------------------------
``CELL_DELTA = 6.0``       cell counts as changed above 6 luma/alpha units
``MAX_MEAN_DELTA = 1.0``   mean absolute cell delta over the grid
``MAX_CHANGED_RATIO = 0.004``  at most 0.4% of cells may change
``HARD_CELL_DELTA = 32.0`` any single cell above 32 units fails
``GRID_COLS = 64``         rows follow the aspect ratio (64x36 at 16:9)

Supplementary thin-defect rule
------------------------------
The ratio threshold is blind to a narrow but visible defect: on a 1920x1080
frame a 2-pixel vertical line changes ~0.35% of cells (under 0.4%) and moves
each cell mean by only ~16 units (under 32), so all three merged thresholds
pass.  ``MIN_CHANGED_PIXELS`` therefore additionally fails a comparison when
at least that many pixels differ by more than ``PIXEL_DELTA``:

``PIXEL_DELTA = 8.0``          per-pixel max channel/alpha difference
``MIN_CHANGED_PIXELS = 24``    absolute strong-pixel count

This is an additional, named rule, not a re-tuning of the merged thresholds:
the JSON always reports ``merged_thresholds_verdict`` next to ``verdict`` so the
difference stays visible.  A single antialiased pixel is one strong pixel and
stays under the count.

Usage
-----
    python tools/qa/visual_gate.py before.png after.png
    python tools/qa/visual_gate.py --json before.png after.png > verdict.json

Exit codes: 0 PASS, 1 REGRESSED, 2 REFUSED or usage/IO error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

SCHEMA = "canopy.visual-gate.verdict/1"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_COLOUR_RGB = 2
PNG_COLOUR_RGBA = 6
PNG_CHANNELS = {PNG_COLOUR_RGB: 3, PNG_COLOUR_RGBA: 4}

GRID_COLS = 64
CELL_DELTA = 6.0
MAX_MEAN_DELTA = 1.0
MAX_CHANGED_RATIO = 0.004
HARD_CELL_DELTA = 32.0

PIXEL_DELTA = 8.0
MIN_CHANGED_PIXELS = 24

MAX_PNG_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 50_000_000
WORST_CELLS = 5

PASS = "PASS"
REGRESSED = "REGRESSED"
REFUSED = "REFUSED"

# Refusal reasons; each is a stable machine-readable token.
FILE_TOO_LARGE = "file_too_large"
INVALID_PNG = "invalid_png"
TRUNCATED_PNG = "truncated_png"
DIMENSIONS_DIFFER = "dimensions_differ"
BIT_DEPTH_NOT_8 = "bit_depth_not_8"
PALETTE_NOT_SUPPORTED = "palette_not_supported"
INTERLACED_NOT_SUPPORTED = "interlaced_not_supported"
COLOUR_TYPE_NOT_SUPPORTED = "colour_type_not_supported"
UNSUPPORTED_CHUNK = "unsupported_critical_chunk"
PIXEL_BUDGET_EXCEEDED = "pixel_budget_exceeded"
INPUT_UNREADABLE = "input_unreadable"


class VisualGateError(Exception):
    """Base class for failures this gate reports by name."""


class RefusedInput(VisualGateError):
    """An input the gate will not guess about."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Image:
    width: int
    height: int
    mode: str  # "RGB" or "RGBA"
    data: bytes  # row-major, 3 or 4 bytes per pixel

    @property
    def channels(self) -> int:
        return 4 if self.mode == "RGBA" else 3


@dataclass(frozen=True)
class Thresholds:
    grid_cols: int = GRID_COLS
    cell_delta: float = CELL_DELTA
    max_mean_delta: float = MAX_MEAN_DELTA
    max_changed_ratio: float = MAX_CHANGED_RATIO
    hard_cell_delta: float = HARD_CELL_DELTA
    pixel_delta: float = PIXEL_DELTA
    min_changed_pixels: int = MIN_CHANGED_PIXELS

    def validate(self) -> "Thresholds":
        numbers = (
            self.cell_delta,
            self.max_mean_delta,
            self.max_changed_ratio,
            self.hard_cell_delta,
            self.pixel_delta,
        )
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in numbers):
            raise VisualGateError("thresholds must be numbers")
        if any(v < 0 for v in numbers):
            raise VisualGateError("thresholds must not be negative")
        if not 0.0 <= self.max_changed_ratio <= 1.0:
            raise VisualGateError("max_changed_ratio must be within 0..1")
        if isinstance(self.grid_cols, bool) or not isinstance(self.grid_cols, int):
            raise VisualGateError("grid_cols must be an integer")
        if self.grid_cols < 1:
            raise VisualGateError("grid_cols must be positive")
        if isinstance(self.min_changed_pixels, bool) or not isinstance(
            self.min_changed_pixels, int
        ):
            raise VisualGateError("min_changed_pixels must be an integer")
        if self.min_changed_pixels < 0:
            raise VisualGateError("min_changed_pixels must not be negative")
        return self

    def as_json(self) -> dict:
        return {
            "source": "tools/qa/visual_regression.py + supplementary thin-defect rule",
            "grid_cols": self.grid_cols,
            "grid_rows": None,  # filled per comparison
            "cell_delta": self.cell_delta,
            "max_mean_delta": self.max_mean_delta,
            "max_changed_ratio": self.max_changed_ratio,
            "hard_cell_delta": self.hard_cell_delta,
            "pixel_delta": self.pixel_delta,
            "min_changed_pixels": self.min_changed_pixels,
        }


# ---------------------------------------------------------------------------
# PNG decoding (stdlib only, fail closed)
# ---------------------------------------------------------------------------


def _paeth(left: int, up: int, upper_left: int) -> int:
    estimate = left + up - upper_left
    pa = abs(estimate - left)
    pb = abs(estimate - up)
    pc = abs(estimate - upper_left)
    if pa <= pb and pa <= pc:
        return left
    if pb <= pc:
        return up
    return upper_left


def _unfilter(raw: bytes, width: int, height: int, bpp: int) -> bytes:
    stride = width * bpp
    expected = height * (stride + 1)
    if len(raw) != expected:
        raise RefusedInput(
            TRUNCATED_PNG,
            f"decompressed data is {len(raw)} bytes, expected {expected}",
        )
    out = bytearray(height * stride)
    previous = bytearray(stride)
    offset = 0
    for y in range(height):
        filter_type = raw[offset]
        line = bytearray(raw[offset + 1:offset + 1 + stride])
        offset += stride + 1
        if filter_type == 0:
            pass
        elif filter_type == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif filter_type == 2:
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 0xFF
        elif filter_type == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif filter_type == 4:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                upper_left = previous[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(left, previous[i], upper_left)) & 0xFF
        else:
            raise RefusedInput(
                INVALID_PNG, f"invalid row filter type {filter_type} at row {y}"
            )
        out[y * stride:(y + 1) * stride] = line
        previous = line
    return bytes(out)


def decode_png(data: bytes, max_bytes: int = MAX_PNG_BYTES) -> Image:
    """Decode 8-bit RGB/RGBA, non-interlaced, non-palette PNG; refuse the rest."""
    if len(data) > max_bytes:
        raise RefusedInput(
            FILE_TOO_LARGE, f"file is {len(data)} bytes, limit is {max_bytes}"
        )
    if not data.startswith(PNG_SIGNATURE):
        raise RefusedInput(INVALID_PNG, "PNG signature missing")
    position = len(PNG_SIGNATURE)
    header: bytes | None = None
    idat = bytearray()
    saw_iend = False
    while position < len(data):
        if position + 8 > len(data):
            raise RefusedInput(TRUNCATED_PNG, "truncated chunk header")
        (length,) = struct.unpack_from(">I", data, position)
        kind = data[position + 4:position + 8]
        end = position + 12 + length
        if end > len(data):
            raise RefusedInput(TRUNCATED_PNG, f"truncated {kind!r} chunk")
        payload = data[position + 8:position + 8 + length]
        (expected_crc,) = struct.unpack_from(">I", data, position + 8 + length)
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != expected_crc:
            raise RefusedInput(INVALID_PNG, f"checksum mismatch in {kind!r} chunk")
        position = end
        if header is None and kind != b"IHDR":
            raise RefusedInput(INVALID_PNG, "first chunk is not IHDR")
        if kind == b"IHDR":
            if header is not None:
                raise RefusedInput(INVALID_PNG, "duplicate IHDR chunk")
            if length != 13:
                raise RefusedInput(INVALID_PNG, "IHDR chunk has wrong length")
            header = payload
        elif kind == b"IDAT":
            idat += payload
        elif kind == b"PLTE":
            pass  # legal in truecolour images as a suggested palette
        elif kind == b"IEND":
            if length != 0:
                raise RefusedInput(INVALID_PNG, "IEND chunk has payload")
            if position != len(data):
                raise RefusedInput(INVALID_PNG, "trailing bytes after IEND")
            saw_iend = True
            break
        elif kind[:1].isupper():
            raise RefusedInput(UNSUPPORTED_CHUNK, f"unsupported chunk {kind!r}")
        # Ancillary chunks (tEXt, gAMA, pHYs, ...) do not affect pixels here.
    if header is None:
        raise RefusedInput(INVALID_PNG, "missing IHDR chunk")
    if not saw_iend:
        raise RefusedInput(TRUNCATED_PNG, "missing IEND chunk (file is truncated)")
    if not idat:
        raise RefusedInput(INVALID_PNG, "missing IDAT chunk")

    width, height, depth, colour_type, compression, filter_method, interlace = (
        struct.unpack(">IIBBBBB", header)
    )
    if width == 0 or height == 0:
        raise RefusedInput(INVALID_PNG, "zero image dimension")
    if width * height > MAX_PIXELS:
        raise RefusedInput(
            PIXEL_BUDGET_EXCEEDED, f"image is {width * height} pixels, limit is {MAX_PIXELS}"
        )
    if depth != 8:
        raise RefusedInput(BIT_DEPTH_NOT_8, f"bit depth {depth} is not 8")
    if colour_type == 3:
        raise RefusedInput(PALETTE_NOT_SUPPORTED, "colour type 3 (palette) is not supported")
    if colour_type not in PNG_CHANNELS:
        raise RefusedInput(
            COLOUR_TYPE_NOT_SUPPORTED,
            f"colour type {colour_type} is not RGB (2) or RGBA (6)",
        )
    if compression != 0:
        raise RefusedInput(INVALID_PNG, f"unknown compression method {compression}")
    if filter_method != 0:
        raise RefusedInput(INVALID_PNG, f"unknown filter method {filter_method}")
    if interlace != 0:
        raise RefusedInput(
            INTERLACED_NOT_SUPPORTED, f"interlace method {interlace} (Adam7) is not supported"
        )

    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise RefusedInput(INVALID_PNG, "IDAT zlib stream is invalid") from exc
    bpp = PNG_CHANNELS[colour_type]
    return Image(
        width=width,
        height=height,
        mode="RGB" if colour_type == PNG_COLOUR_RGB else "RGBA",
        data=_unfilter(raw, width, height, bpp),
    )


def _read_png(path: Path, max_bytes: int) -> tuple[bytes, Image]:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise RefusedInput(INPUT_UNREADABLE, f"{path.name}: {exc.strerror}") from exc
    if size > max_bytes:
        raise RefusedInput(
            FILE_TOO_LARGE, f"{path.name} is {size} bytes, limit is {max_bytes}"
        )
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise RefusedInput(INPUT_UNREADABLE, f"{path.name}: {exc.strerror}") from exc
    return data, decode_png(data, max_bytes=max_bytes)


# ---------------------------------------------------------------------------
# Grid and pixel metrics
# ---------------------------------------------------------------------------


def grid_rows_for(cols: int, width: int, height: int) -> int:
    if cols < 1:
        raise VisualGateError("grid columns must be positive")
    return max(1, round(cols * height / width))


def build_grid(image: Image, cols: int, rows: int) -> tuple[list[int], list[int] | None]:
    """Mean luminance and mean alpha per cell, row-major."""
    channels = image.channels
    data = image.data
    width, height = image.width, image.height
    stride = width * channels
    spans = []
    for gx in range(cols):
        x0 = min(gx * width // cols, width - 1)
        x1 = max((gx + 1) * width // cols, x0 + 1)
        spans.append((x0, x1))
    luma: list[int] = []
    alpha: list[int] | None = [] if channels == 4 else None
    for gy in range(rows):
        y0 = min(gy * height // rows, height - 1)
        y1 = max((gy + 1) * height // rows, y0 + 1)
        luma_sums = [0.0] * cols
        alpha_sums = [0] * cols if alpha is not None else None
        for y in range(y0, y1):
            row = data[y * stride:(y + 1) * stride]
            red = row[0::channels]
            green = row[1::channels]
            blue = row[2::channels]
            for gx, (x0, x1) in enumerate(spans):
                luma_sums[gx] += (
                    0.2126 * sum(red[x0:x1])
                    + 0.7152 * sum(green[x0:x1])
                    + 0.0722 * sum(blue[x0:x1])
                )
            if alpha_sums is not None:
                opacity = row[3::channels]
                for gx, (x0, x1) in enumerate(spans):
                    alpha_sums[gx] += sum(opacity[x0:x1])
        for gx, (x0, x1) in enumerate(spans):
            count = (x1 - x0) * (y1 - y0)
            luma.append(round(luma_sums[gx] / count))
            if alpha_sums is not None:
                alpha.append(round(alpha_sums[gx] / count))
    return luma, alpha


def _alpha_at(alpha: list[int] | None, index: int) -> int:
    return alpha[index] if alpha is not None else 255


def pixel_metrics(before: Image, after: Image, pixel_delta: float) -> tuple[int, int]:
    """Return (strongly changed pixel count, max per-pixel delta).

    Per-pixel delta is the largest absolute difference across R, G, B and A;
    a missing alpha channel is treated as fully opaque.  Differences are
    computed per channel with C-level ``map``/``bytes`` passes, because a pure
    Python triple loop over a 1920x1080 frame takes tens of seconds.
    """
    from operator import sub

    channels = before.channels
    if channels != after.channels:
        raise VisualGateError("images were not normalised to the same channel count")
    per_channel = [
        bytes(
            map(
                abs,
                map(sub, before.data[c::channels], after.data[c::channels]),
            )
        )
        for c in range(channels)
    ]
    per_pixel = bytes(map(max, *per_channel))
    max_delta = max(per_pixel) if per_pixel else 0
    table = bytes(1 if value > pixel_delta else 0 for value in range(256))
    changed = per_pixel.translate(table).count(1)
    return changed, max_delta


def _normalise_modes(before: Image, after: Image) -> tuple[Image, Image]:
    """Compare RGB with RGBA by treating the RGB side as opaque."""
    if before.mode == after.mode:
        return before, after
    if before.mode == "RGB" and after.mode == "RGBA":
        data = bytearray(after.width * after.height * 4)
        data[0::4] = before.data[0::3]
        data[1::4] = before.data[1::3]
        data[2::4] = before.data[2::3]
        data[3::4] = b"\xff" * (before.width * before.height)
        return (
            Image(before.width, before.height, "RGBA", bytes(data)),
            after,
        )
    if before.mode == "RGBA" and after.mode == "RGB":
        data = bytearray(before.width * before.height * 4)
        data[0::4] = after.data[0::3]
        data[1::4] = after.data[1::3]
        data[2::4] = after.data[2::3]
        data[3::4] = b"\xff" * (after.width * after.height)
        return (
            before,
            Image(after.width, after.height, "RGBA", bytes(data)),
        )
    raise VisualGateError("cannot normalise PNG modes")


def _image_facts(path: Path, data: bytes, image: Image) -> dict:
    return {
        "name": path.name,
        "width": image.width,
        "height": image.height,
        "mode": image.mode,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def compare_files(
    before_path: Path,
    after_path: Path,
    thresholds: Thresholds | None = None,
    max_bytes: int = MAX_PNG_BYTES,
) -> dict:
    """Compare two PNG files and return the verdict document.

    Refusals are returned as a verdict document (verdict ``REFUSED``); they do
    not raise, so a caller always receives the reason in the same shape.
    """
    thresholds = (thresholds or Thresholds()).validate()
    before_path = Path(before_path)
    after_path = Path(after_path)
    try:
        before_bytes, before = _read_png(before_path, max_bytes)
        after_bytes, after = _read_png(after_path, max_bytes)
    except RefusedInput as exc:
        return {
            "schema": SCHEMA,
            "verdict": REFUSED,
            "reason": exc.reason,
            "detail": exc.detail,
            "thresholds": thresholds.as_json(),
        }

    before_facts = _image_facts(before_path, before_bytes, before)
    after_facts = _image_facts(after_path, after_bytes, after)
    if (before.width, before.height) != (after.width, after.height):
        return {
            "schema": SCHEMA,
            "verdict": REFUSED,
            "reason": DIMENSIONS_DIFFER,
            "detail": (
                f"before is {before.width}x{before.height}, "
                f"after is {after.width}x{after.height}"
            ),
            "before": before_facts,
            "after": after_facts,
            "thresholds": thresholds.as_json(),
        }

    before_image, after_image = _normalise_modes(before, after)
    width, height = before.width, before.height
    cols = thresholds.grid_cols
    rows = grid_rows_for(cols, width, height)
    before_luma, before_alpha = build_grid(before_image, cols, rows)
    after_luma, after_alpha = build_grid(after_image, cols, rows)

    total = cols * rows
    changed_cells = 0
    max_cell_delta = 0.0
    total_delta = 0.0
    deltas: list[tuple[int, int, float]] = []
    for index in range(total):
        delta = abs(after_luma[index] - before_luma[index])
        alpha_delta = abs(
            _alpha_at(after_alpha, index) - _alpha_at(before_alpha, index)
        )
        if alpha_delta > delta:
            delta = alpha_delta
        deltas.append((index % cols, index // cols, float(delta)))
        total_delta += delta
        if delta > max_cell_delta:
            max_cell_delta = delta
        if delta > thresholds.cell_delta:
            changed_cells += 1
    mean_delta = total_delta / total
    changed_ratio = changed_cells / total

    ranked = sorted(deltas, key=lambda item: (-item[2], item[1], item[0]))
    worst = []
    for gx, gy, delta in ranked[:WORST_CELLS]:
        x0 = gx * width // cols
        y0 = gy * height // rows
        x1 = (gx + 1) * width // cols
        y1 = (gy + 1) * height // rows
        worst.append(
            {
                "cell_x": gx,
                "cell_y": gy,
                "x": x0,
                "y": y0,
                "width": max(1, x1 - x0),
                "height": max(1, y1 - y0),
                "delta": round(delta, 3),
            }
        )
    cell_width = max(1, width // cols)
    cell_height = max(1, height // rows)

    changed_pixels, max_pixel_delta = pixel_metrics(
        before_image, after_image, thresholds.pixel_delta
    )

    merged_failures = []
    if mean_delta > thresholds.max_mean_delta:
        merged_failures.append("mean_delta")
    if changed_ratio > thresholds.max_changed_ratio:
        merged_failures.append("changed_ratio")
    if max_cell_delta > thresholds.hard_cell_delta:
        merged_failures.append("hard_cell_delta")
    supplementary_failed = changed_pixels >= thresholds.min_changed_pixels > 0
    failed = list(merged_failures)
    if supplementary_failed:
        failed.append("min_changed_pixels")

    verdict = REGRESSED if failed else PASS
    threshold_doc = thresholds.as_json()
    threshold_doc["grid_rows"] = rows
    return {
        "schema": SCHEMA,
        "verdict": verdict,
        "merged_thresholds_verdict": REGRESSED if merged_failures else PASS,
        "failed_thresholds": failed,
        "primary_failure": failed[0] if failed else None,
        "thresholds": threshold_doc,
        "before": before_facts,
        "after": after_facts,
        "metrics": {
            "mean_delta": round(mean_delta, 6),
            "changed_cells": changed_cells,
            "total_cells": total,
            "changed_ratio": round(changed_ratio, 6),
            "max_cell_delta": round(max_cell_delta, 3),
            "changed_pixels": changed_pixels,
            "max_pixel_delta": max_pixel_delta,
            "grid": {
                "cols": cols,
                "rows": rows,
                "cell_width": cell_width,
                "cell_height": cell_height,
                "cell_delta": thresholds.cell_delta,
            },
        },
        "worst_cells": worst,
        "supplementary_rule": {
            "name": "min_changed_pixels",
            "changed_pixels": changed_pixels,
            "pixel_delta": thresholds.pixel_delta,
            "min_changed_pixels": thresholds.min_changed_pixels,
            "failed": supplementary_failed,
        },
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--json", action="store_true", help="emit JSON (default)")
    parser.add_argument("--grid-width", type=int, default=GRID_COLS)
    parser.add_argument("--cell-delta", type=float, default=CELL_DELTA)
    parser.add_argument("--mean-delta", type=float, default=MAX_MEAN_DELTA)
    parser.add_argument("--changed-ratio", type=float, default=MAX_CHANGED_RATIO)
    parser.add_argument("--hard-cell-delta", type=float, default=HARD_CELL_DELTA)
    parser.add_argument("--pixel-delta", type=float, default=PIXEL_DELTA)
    parser.add_argument("--min-changed-pixels", type=int, default=MIN_CHANGED_PIXELS)
    parser.add_argument("--max-bytes", type=int, default=MAX_PNG_BYTES)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    thresholds = Thresholds(
        grid_cols=args.grid_width,
        cell_delta=args.cell_delta,
        max_mean_delta=args.mean_delta,
        max_changed_ratio=args.changed_ratio,
        hard_cell_delta=args.hard_cell_delta,
        pixel_delta=args.pixel_delta,
        min_changed_pixels=args.min_changed_pixels,
    )
    try:
        verdict = compare_files(
            args.before, args.after, thresholds=thresholds, max_bytes=args.max_bytes
        )
    except VisualGateError as exc:
        verdict = {
            "schema": SCHEMA,
            "verdict": REFUSED,
            "reason": "error",
            "detail": str(exc),
        }
        print(json.dumps(verdict, indent=2, sort_keys=True))
        return 2
    print(json.dumps(verdict, indent=2, sort_keys=True))
    if verdict["verdict"] == PASS:
        return 0
    if verdict["verdict"] == REGRESSED:
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
