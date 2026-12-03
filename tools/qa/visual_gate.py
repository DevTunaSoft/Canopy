#!/usr/bin/env python3
"""Measure two PNG captures against the ledger's visual thresholds.

The acceptance harness captures frames; comparing them to a master by eye is
how "the wallpaper matches" was once claimed without a measurement.  This gate
returns the measurement with the verdict, and says ``UNMEASURABLE`` when no
honest comparison is possible instead of reporting ``DIFFERENT``.

Measurements
------------
Both images are reduced to the ledger's fixed ``64x36`` grid.  Each cell holds
the mean luminance (``0.2126R + 0.7152G + 0.0722B``) and, for RGBA, the mean
alpha.  For every cell the delta is the larger of the luminance delta and the
alpha delta (RGB is treated as opaque).  The gate reports:

``mean_delta``
    Mean absolute delta over all 2304 cells.
``changed_ratio``
    Fraction of cells whose delta exceeds ``hard_cell_delta``.
``max_cell_delta``
    Largest single-cell delta.
``whole_image_mean_delta``
    Mean absolute luminance delta over every pixel, not every cell.  This is
    diagnostic; the verdict thresholds apply to the grid measurements above,
    which is the unit the ledger specifies.

Thresholds (defaults are the ledger values, every one is an argument)
---------------------------------------------------------------------
``max_mean_delta = 1.0``        mean cell delta must not exceed 1.0
``max_changed_ratio = 0.004``   at most 0.4% of cells may exceed the hard delta
``hard_cell_delta = 32.0``      a cell above 32 units is a changed cell and a
                                single such cell also fails the comparison
``grid_cols = 64`` / ``grid_rows = 36``   the ledger grid

Verdicts
--------
``MATCH``         every threshold held.
``DIFFERENT``     at least one threshold failed; the text names each threshold
                  and its measured value side by side.
``UNMEASURABLE``  the inputs cannot be compared honestly: a file is absent, is
                  not a PNG, is truncated/unsupported, the dimensions differ,
                  or an image is larger than ``max_dimension`` (4096) on either
                  axis.  ``reason`` carries a stable token and ``detail`` the
                  exact finding.  The gate never rescales, repairs or guesses.

PNG support
-----------
The tree already carries a dependency-free decoder in
``tools/qa/visual_regression.py`` (8-bit RGB/RGBA, non-interlaced, all five
filter types), so this gate reuses it rather than adding a second decoder.
Everything else is standard library: no PIL, no numpy, no subprocess, no
writes.

Usage
-----
    python tools/qa/visual_gate.py before.png after.png
    python tools/qa/visual_gate.py --json before.png after.png > verdict.json

Exit codes: 0 MATCH, 1 DIFFERENT, 2 UNMEASURABLE.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from dataclasses import dataclass
from operator import sub
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.qa.visual_regression import (  # noqa: E402
    Image,
    PNGError,
    PNG_SIGNATURE,
    UnsupportedPNGError,
    decode_png,
)

SCHEMA = "canopy.visual-gate/1"

GRID_COLS = 64
GRID_ROWS = 36
MAX_MEAN_DELTA = 1.0
MAX_CHANGED_RATIO = 0.004
HARD_CELL_DELTA = 32.0
MAX_DIMENSION = 4096

MATCH = "MATCH"
DIFFERENT = "DIFFERENT"
UNMEASURABLE = "UNMEASURABLE"

# Stable, machine-readable refusal reasons.
FILE_ABSENT = "file_absent"
FILE_UNREADABLE = "file_unreadable"
NOT_PNG = "not_png"
TRUNCATED = "truncated"
INVALID_PNG = "invalid_png"
UNSUPPORTED_PNG = "unsupported_png"
DIMENSIONS_DIFFER = "dimensions_differ"
TOO_LARGE = "too_large"


class UnmeasurableInput(Exception):
    """An input the gate will not guess about."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Thresholds:
    """Ledger thresholds; all are overridable by callers and the CLI."""

    max_mean_delta: float = MAX_MEAN_DELTA
    max_changed_ratio: float = MAX_CHANGED_RATIO
    hard_cell_delta: float = HARD_CELL_DELTA
    grid_cols: int = GRID_COLS
    grid_rows: int = GRID_ROWS
    max_dimension: int = MAX_DIMENSION

    def validate(self) -> "Thresholds":
        numbers = (
            self.max_mean_delta,
            self.max_changed_ratio,
            self.hard_cell_delta,
        )
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            for value in numbers
        ):
            raise ValueError("thresholds must be numbers")
        if any(value < 0 for value in numbers):
            raise ValueError("thresholds must not be negative")
        if not 0.0 <= self.max_changed_ratio <= 1.0:
            raise ValueError("max_changed_ratio must be within 0..1")
        for name in ("grid_cols", "grid_rows", "max_dimension"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} must be an integer")
            if value < 1:
                raise ValueError(f"{name} must be positive")
        return self

    def as_dict(self) -> dict:
        return {
            "max_mean_delta": self.max_mean_delta,
            "max_changed_ratio": self.max_changed_ratio,
            "hard_cell_delta": self.hard_cell_delta,
            "grid_cols": self.grid_cols,
            "grid_rows": self.grid_rows,
            "max_dimension": self.max_dimension,
        }


def _read_input(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise UnmeasurableInput(
            FILE_ABSENT, f"{path}: {exc.strerror or 'no such file'}"
        ) from exc
    except OSError as exc:
        raise UnmeasurableInput(
            FILE_UNREADABLE, f"{path}: {exc.strerror or str(exc)}"
        ) from exc


def _declared_size(data: bytes, path: Path, max_dimension: int) -> tuple[int, int]:
    """Read the IHDR dimensions before decoding so an oversized file is cheap."""
    if not data.startswith(PNG_SIGNATURE):
        raise UnmeasurableInput(NOT_PNG, f"{path}: PNG signature missing")
    if len(data) < 24:
        raise UnmeasurableInput(TRUNCATED, f"{path}: file ends inside the PNG header")
    length, kind = struct.unpack_from(">I4s", data, 8)
    if kind != b"IHDR" or length != 13:
        raise UnmeasurableInput(
            INVALID_PNG, f"{path}: first chunk is not a 13-byte IHDR"
        )
    width, height = struct.unpack_from(">II", data, 16)
    if width == 0 or height == 0:
        raise UnmeasurableInput(INVALID_PNG, f"{path}: zero image dimension")
    if width > max_dimension or height > max_dimension:
        raise UnmeasurableInput(
            TOO_LARGE,
            f"{path}: {width}x{height} exceeds the {max_dimension}x{max_dimension} "
            "bound",
        )
    return width, height


def _looks_truncated(message: str) -> bool:
    lowered = message.lower()
    return (
        "truncated" in lowered
        or "missing iend" in lowered
        or "decompressed data is" in lowered
    )


def _decode(path: Path, data: bytes) -> object:
    try:
        return decode_png(data)
    except UnsupportedPNGError as exc:
        raise UnmeasurableInput(
            UNSUPPORTED_PNG, f"{path}: {exc}"
        ) from exc
    except PNGError as exc:
        reason = TRUNCATED if _looks_truncated(str(exc)) else INVALID_PNG
        raise UnmeasurableInput(reason, f"{path}: {exc}") from exc


def _cell_spans(length: int, cells: int) -> list[tuple[int, int]]:
    spans = []
    for index in range(cells):
        start = min(index * length // cells, length - 1)
        stop = max((index + 1) * length // cells, start + 1)
        spans.append((start, stop))
    return spans


def _build_grid(image, cols: int, rows: int) -> tuple[list[float], list[float] | None]:
    """Mean luminance and mean alpha per cell, row-major, kept as floats."""
    channels = image.channels
    data = image.data
    width, height = image.width, image.height
    stride = width * channels
    spans = _cell_spans(width, cols)
    luma: list[float] = []
    alpha: list[float] | None = [] if channels == 4 else None
    for gy in range(rows):
        y0 = min(gy * height // rows, height - 1)
        y1 = max((gy + 1) * height // rows, y0 + 1)
        luma_sums = [0.0] * cols
        alpha_sums = [0.0] * cols if alpha is not None else None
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
            luma.append(luma_sums[gx] / count)
            if alpha_sums is not None:
                alpha.append(alpha_sums[gx] / count)
    return luma, alpha


def _alpha_at(alpha: list[float] | None, index: int) -> float:
    return alpha[index] if alpha is not None else 255.0


def _whole_image_mean_delta(before, after) -> float:
    """Mean absolute luminance delta over every pixel (diagnostic)."""
    pixels = before.width * before.height
    if before.mode == after.mode and before.data == after.data:
        return 0.0
    channels = before.channels

    def abs_channel(index: int) -> bytes:
        return bytes(
            map(
                abs,
                map(
                    sub,
                    before.data[index::channels],
                    after.data[index::channels],
                ),
            )
        )

    red = sum(abs_channel(0))
    green = sum(abs_channel(1))
    blue = sum(abs_channel(2))
    return (0.2126 * red + 0.7152 * green + 0.0722 * blue) / pixels


def _normalise_opacity(before, after):
    """Compare RGB with RGBA by treating the RGB side as fully opaque."""
    if before.mode == after.mode:
        return before, after
    if before.mode == "RGB" and after.mode == "RGBA":
        pixels = before.width * before.height
        data = bytearray(pixels * 4)
        data[0::4] = before.data[0::3]
        data[1::4] = before.data[1::3]
        data[2::4] = before.data[2::3]
        data[3::4] = b"\xff" * pixels
        return Image(before.width, before.height, "RGBA", bytes(data)), after
    if before.mode == "RGBA" and after.mode == "RGB":
        pixels = after.width * after.height
        data = bytearray(pixels * 4)
        data[0::4] = after.data[0::3]
        data[1::4] = after.data[1::3]
        data[2::4] = after.data[2::3]
        data[3::4] = b"\xff" * pixels
        return before, Image(after.width, after.height, "RGBA", bytes(data))
    raise ValueError("cannot normalise PNG modes")


def _facts(path: Path, data: bytes, image) -> dict:
    return {
        "path": str(path),
        "name": path.name,
        "width": image.width,
        "height": image.height,
        "mode": image.mode,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def _verdict_text(
    verdict: str,
    metrics: dict | None,
    thresholds: Thresholds,
    reason: str = "",
    detail: str = "",
) -> str:
    if verdict == UNMEASURABLE:
        suffix = f" ({detail})" if detail else ""
        return f"{UNMEASURABLE}: {reason}{suffix}"
    mean_delta = metrics["mean_delta"]
    ratio = metrics["changed_ratio"]
    max_cell = metrics["max_cell_delta"]
    count = metrics["changed_cells"]
    total = metrics["total_cells"]
    mean_op = ">" if mean_delta > thresholds.max_mean_delta else "<="
    ratio_op = ">" if ratio > thresholds.max_changed_ratio else "<="
    hard_op = ">" if max_cell > thresholds.hard_cell_delta else "<="
    return (
        f"{verdict}: "
        f"mean_delta {mean_delta:.6f} {mean_op} "
        f"max_mean_delta {thresholds.max_mean_delta:.6f}; "
        f"changed_ratio {ratio:.6f} ({count}/{total} cells over "
        f"hard_cell_delta {thresholds.hard_cell_delta:.6f}) {ratio_op} "
        f"max_changed_ratio {thresholds.max_changed_ratio:.6f}; "
        f"max_cell_delta {max_cell:.6f} {hard_op} "
        f"hard_cell_delta {thresholds.hard_cell_delta:.6f}"
    )


def _unmeasurable(
    reason: str, detail: str, thresholds: Thresholds, before=None, after=None
) -> dict:
    document = {
        "schema": SCHEMA,
        "verdict": UNMEASURABLE,
        "reason": reason,
        "detail": detail,
        "verdict_text": _verdict_text(
            UNMEASURABLE, None, thresholds, reason=reason, detail=detail
        ),
        "thresholds": thresholds.as_dict(),
        "metrics": None,
        "cell_deltas": None,
    }
    if before is not None:
        document["before"] = before
    if after is not None:
        document["after"] = after
    return document


def compare_files(
    before_path,
    after_path,
    thresholds: Thresholds | None = None,
) -> dict:
    """Compare two PNG files and return the measured verdict document."""
    thresholds = (thresholds or Thresholds()).validate()
    before_path = Path(before_path)
    after_path = Path(after_path)

    try:
        before_bytes = _read_input(before_path)
        after_bytes = _read_input(after_path)
        before_width, before_height = _declared_size(
            before_bytes, before_path, thresholds.max_dimension
        )
        after_width, after_height = _declared_size(
            after_bytes, after_path, thresholds.max_dimension
        )
        if (before_width, before_height) != (after_width, after_height):
            raise UnmeasurableInput(
                DIMENSIONS_DIFFER,
                f"before is {before_width}x{before_height}, "
                f"after is {after_width}x{after_height}",
            )
        before = _decode(before_path, before_bytes)
        after = _decode(after_path, after_bytes)
    except UnmeasurableInput as exc:
        return _unmeasurable(exc.reason, exc.detail, thresholds)

    before_facts = _facts(before_path, before_bytes, before)
    after_facts = _facts(after_path, after_bytes, after)

    before, after = _normalise_opacity(before, after)
    width, height = before.width, before.height
    cols, rows = thresholds.grid_cols, thresholds.grid_rows
    total = cols * rows
    if before.mode == after.mode and before.data == after.data:
        metrics = {
            "mean_delta": 0.0,
            "changed_cells": 0,
            "total_cells": total,
            "changed_ratio": 0.0,
            "max_cell_delta": 0.0,
            "whole_image_mean_delta": 0.0,
            "grid": {
                "cols": cols,
                "rows": rows,
                "cell_width": width / cols,
                "cell_height": height / rows,
            },
        }
        return {
            "schema": SCHEMA,
            "verdict": MATCH,
            "reason": None,
            "detail": None,
            "verdict_text": _verdict_text(MATCH, metrics, thresholds),
            "failed_thresholds": [],
            "primary_failure": None,
            "thresholds": thresholds.as_dict(),
            "metrics": metrics,
            "cell_deltas": {"cols": cols, "rows": rows, "values": [0.0] * total},
            "before": before_facts,
            "after": after_facts,
        }
    before_luma, before_alpha = _build_grid(before, cols, rows)
    after_luma, after_alpha = _build_grid(after, cols, rows)

    cell_deltas: list[float] = []
    changed_cells = 0
    total_delta = 0.0
    max_cell_delta = 0.0
    for index in range(total):
        delta = abs(after_luma[index] - before_luma[index])
        alpha_delta = abs(
            _alpha_at(after_alpha, index) - _alpha_at(before_alpha, index)
        )
        delta = max(delta, alpha_delta)
        cell_deltas.append(delta)
        total_delta += delta
        if delta > max_cell_delta:
            max_cell_delta = delta
        if delta > thresholds.hard_cell_delta:
            changed_cells += 1

    mean_delta = total_delta / total
    changed_ratio = changed_cells / total
    whole_image_mean = _whole_image_mean_delta(before, after)

    failed = []
    if mean_delta > thresholds.max_mean_delta:
        failed.append("max_mean_delta")
    if changed_ratio > thresholds.max_changed_ratio:
        failed.append("max_changed_ratio")
    if max_cell_delta > thresholds.hard_cell_delta:
        failed.append("hard_cell_delta")

    verdict = DIFFERENT if failed else MATCH
    metrics = {
        "mean_delta": mean_delta,
        "changed_cells": changed_cells,
        "total_cells": total,
        "changed_ratio": changed_ratio,
        "max_cell_delta": max_cell_delta,
        "whole_image_mean_delta": whole_image_mean,
        "grid": {
            "cols": cols,
            "rows": rows,
            "cell_width": width / cols,
            "cell_height": height / rows,
        },
    }
    return {
        "schema": SCHEMA,
        "verdict": verdict,
        "reason": None,
        "detail": None,
        "verdict_text": _verdict_text(verdict, metrics, thresholds),
        "failed_thresholds": failed,
        "primary_failure": failed[0] if failed else None,
        "thresholds": thresholds.as_dict(),
        "metrics": metrics,
        "cell_deltas": {
            "cols": cols,
            "rows": rows,
            "values": cell_deltas,
        },
        "before": before_facts,
        "after": after_facts,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--json", action="store_true", help="emit the full document")
    parser.add_argument(
        "--max-mean-delta", type=float, default=MAX_MEAN_DELTA
    )
    parser.add_argument(
        "--max-changed-ratio", type=float, default=MAX_CHANGED_RATIO
    )
    parser.add_argument(
        "--hard-cell-delta", type=float, default=HARD_CELL_DELTA
    )
    parser.add_argument("--grid-cols", type=int, default=GRID_COLS)
    parser.add_argument("--grid-rows", type=int, default=GRID_ROWS)
    parser.add_argument("--max-dimension", type=int, default=MAX_DIMENSION)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    thresholds = Thresholds(
        max_mean_delta=args.max_mean_delta,
        max_changed_ratio=args.max_changed_ratio,
        hard_cell_delta=args.hard_cell_delta,
        grid_cols=args.grid_cols,
        grid_rows=args.grid_rows,
        max_dimension=args.max_dimension,
    )
    result = compare_files(args.before, args.after, thresholds=thresholds)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(result["verdict_text"])
    if result["verdict"] == MATCH:
        return 0
    if result["verdict"] == DIFFERENT:
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
