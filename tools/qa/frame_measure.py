#!/usr/bin/env python3
"""Measure two PNG frames over one rectangle and print numbers a reviewer can repeat.

An acceptance manifest recorded pixel counts for a focus ring and a clock.  A
reviewer who recomputed them got different numbers -- 1652, 62 and 260 versus
1576, 45 and 145 full-frame, and 1515, 62 and 123 on a window crop -- because
nothing in the record said which rectangle was measured, what counted as a
difference, or which threshold separated a real change from antialiasing.  A
count with no stated region and no stated threshold is not falsifiable, so the
manifest could not be checked.  This tool exists to remove that ambiguity: one
command, one rectangle, one delta rule, one report.

What is measured
----------------
Given two PNGs and a rectangle, every pixel in the rectangle is compared.  The
per-pixel *delta* is the largest absolute difference over the channels the two
images share (R, G, B and, when both are RGBA, A; an RGB frame is compared
against an RGBA frame with alpha treated as opaque 255).  Two counts are
reported because the discrepancy above was exactly this distinction:

``pixels_differing``
    delta > 0 -- every pixel whose bytes are not identical.
``pixels_over_threshold``
    delta > ``--threshold`` -- every pixel past the noise floor.  The default
    threshold is 6, the same 6/255 cell floor the visual regression gate uses
    for re-render noise; the number is printed in the report so it can never be
    assumed.

``mean_delta`` is the mean over every pixel in the rectangle, zeros included;
``mean_delta_differing`` is the mean over only the pixels that differ.  Both
are printed, with ``max_delta``, because a mean that includes zeros and a mean
that excludes them answer different questions and silently swapping one for the
other moves the number a reviewer is trying to reproduce.

The region is always explicit
-----------------------------
``--region x,y,w,h`` measures exactly that rectangle; it is never inferred from
the image and never clipped.  A rectangle outside the frame is refused rather
than silently shrunk, because a clipped region silently measures less than the
caller asked for.

``--auto-region`` measures the bounding box of every pixel past the threshold
across the whole frame.  It reports the box, how many over-threshold pixels are
inside it, how many over-threshold pixels are outside it (zero by construction
-- a non-zero value would be a bug, and it is computed rather than asserted),
and how many merely differing pixels fall inside and outside.  Those last two
are the halo: pixels that moved but not enough to cross the floor.  A reviewer
sees the soft edge instead of trusting a single count.  When nothing exceeds
the threshold the region is ``null`` and every count is zero; that is a
measurement, not an error.

One of the two modes is required.  Supplying neither, or both, is a usage error
rather than a guess about intent.

Frames must be comparable
-------------------------
The frame size is reported on every run.  Two frames of different size are
refused (``size_mismatch``) instead of compared pixel-by-pixel against a
misaligned grid; there is no resize and no padding.  The same holds for
non-PNG input, a truncated file, a missing file and a frame larger than
4096x4096 on either axis -- each refusal names its reason, listed under
:data:`REFUSAL_REASONS`, and never produces a partial report.

Decoding is not reimplemented here.  :func:`decode_png` in
``tools/qa/visual_regression.py`` is the project's one stdlib PNG decoder; this
module imports it, so a frame that gate accepts is read by the same code here
and a format the gate refuses is refused identically.  The only thing read
before that call is the eight IHDR dimension bytes, so an oversized frame can
be refused without allocating its full pixel buffer; that probe never decides
that a file is valid.

Output
------
Default output is text, one line per number, each line carrying the tool
version in the header, so a log is readable without a JSON viewer.  ``--json``
prints one JSON object instead; ``--json-out PATH`` also writes it to a file so
a manifest can embed the record verbatim.  The object names its schema,
``canopy.frame-measure.report/1``, and the tool version, so a stored record can
be re-read by a future consumer without guessing its shape.

Usage
-----
    python tools/qa/frame_measure.py before.png after.png \
        --region 100,200,40,20
    python tools/qa/frame_measure.py before.png after.png \
        --auto-region --json --json-out focus.json

Exit codes: 0 a report was produced (however many pixels differ), 2 usage
error, 3 a named refusal.  A report of zero differing pixels is a successful
measurement, not a failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

# Support direct script execution (``python tools/qa/frame_measure.py``) as well
# as package import (``from tools.qa import frame_measure``).
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.qa.visual_regression import (
    MAX_PNG_BYTES,
    PNG_SIGNATURE,
    Image,
    PNGError,
    PNGFormatError,
    UnsupportedPNGError,
    decode_png,
)

TOOL_NAME = "frame-measure"
TOOL_VERSION = "1.0.0"
SCHEMA = "canopy.frame-measure.report/1"

DEFAULT_THRESHOLD = 6
MAX_DIMENSION = 4096

REGION = "region"
AUTO_REGION = "auto_region"

MISSING_FILE = "missing_file"
NOT_PNG = "not_png"
TRUNCATED = "truncated"
OVERSIZE = "oversize"
UNSUPPORTED_PNG = "unsupported_png"
DECODE_ERROR = "decode_error"
SIZE_MISMATCH = "size_mismatch"
REGION_OUT_OF_BOUNDS = "region_out_of_bounds"
REGION_REQUIRED = "region_required"
REGION_CONFLICT = "region_conflict"
INVALID_REGION = "invalid_region"
INVALID_THRESHOLD = "invalid_threshold"

REFUSAL_REASONS = (
    MISSING_FILE,
    NOT_PNG,
    TRUNCATED,
    OVERSIZE,
    UNSUPPORTED_PNG,
    DECODE_ERROR,
    SIZE_MISMATCH,
    REGION_OUT_OF_BOUNDS,
    REGION_REQUIRED,
    REGION_CONFLICT,
    INVALID_REGION,
    INVALID_THRESHOLD,
)

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_REFUSED = 3


class MeasurementRefused(Exception):
    """A named refusal. ``reason`` is one of :data:`REFUSAL_REASONS`."""

    def __init__(self, reason: str, detail: str) -> None:
        if reason not in REFUSAL_REASONS:
            raise ValueError(f"unknown refusal reason {reason!r}")
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


# ---------------------------------------------------------------------------
# Frame loading
# ---------------------------------------------------------------------------


def _png_header_dimensions(data: bytes) -> tuple[int, int] | None:
    """Return (width, height) from IHDR when it is intact, else ``None``.

    This reads no pixel data and never certifies a file.  It exists only so an
    oversized frame is refused before :func:`decode_png` allocates its buffer;
    when it returns ``None`` the decoder below still produces the named error.
    """
    if len(data) < 33 or not data.startswith(PNG_SIGNATURE):
        return None
    length, kind = struct.unpack_from(">I4s", data, 8)
    if kind != b"IHDR" or length != 13:
        return None
    return struct.unpack_from(">II", data, 16)


def _classify_decode_error(exc: PNGError, path: Path) -> MeasurementRefused:
    """Map the decoder's exception to one of this tool's named refusals."""
    message = str(exc)
    lowered = message.lower()
    if isinstance(exc, UnsupportedPNGError):
        return MeasurementRefused(UNSUPPORTED_PNG, f"{path}: {message}")
    if isinstance(exc, PNGFormatError):
        if "pixel limit" in lowered or "byte limit" in lowered:
            return MeasurementRefused(OVERSIZE, f"{path}: {message}")
        if "truncated" in lowered or "missing iend" in lowered:
            return MeasurementRefused(TRUNCATED, f"{path}: {message}")
        if "signature" in lowered:
            return MeasurementRefused(NOT_PNG, f"{path}: {message}")
        return MeasurementRefused(DECODE_ERROR, f"{path}: {message}")
    return MeasurementRefused(DECODE_ERROR, f"{path}: {message}")


def load_frame(path: Path) -> Image:
    """Read and decode one frame, refusing with a named reason."""
    if not path.is_file():
        raise MeasurementRefused(MISSING_FILE, f"{path}: not a regular file")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise MeasurementRefused(MISSING_FILE, f"{path}: {exc}") from exc
    if size > MAX_PNG_BYTES:
        raise MeasurementRefused(
            OVERSIZE, f"{path}: {size} bytes exceeds decoder limit {MAX_PNG_BYTES}"
        )
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise MeasurementRefused(MISSING_FILE, f"{path}: {exc}") from exc
    if not data.startswith(PNG_SIGNATURE):
        raise MeasurementRefused(NOT_PNG, f"{path}: PNG signature missing")
    header = _png_header_dimensions(data)
    if header is not None and (header[0] > MAX_DIMENSION or header[1] > MAX_DIMENSION):
        raise MeasurementRefused(
            OVERSIZE,
            f"{path}: {header[0]}x{header[1]} exceeds {MAX_DIMENSION}x{MAX_DIMENSION}",
        )
    try:
        image = decode_png(data)
    except PNGError as exc:
        raise _classify_decode_error(exc, path) from exc
    if image.width > MAX_DIMENSION or image.height > MAX_DIMENSION:
        raise MeasurementRefused(
            OVERSIZE,
            f"{path}: {image.width}x{image.height} exceeds "
            f"{MAX_DIMENSION}x{MAX_DIMENSION}",
        )
    return image


# ---------------------------------------------------------------------------
# Pixel comparison
# ---------------------------------------------------------------------------


def _row_deltas(row_a: bytes, row_b: bytes, channels: int) -> list[int]:
    """Per-pixel max-channel absolute deltas for one aligned row pair."""
    deltas: list[int] = []
    if channels == 4:
        iterator = range(0, len(row_a), 4)
        for i in iterator:
            delta = 0
            for k in range(3):
                value = row_a[i + k] - row_b[i + k]
                if value < 0:
                    value = -value
                if value > delta:
                    delta = value
            value = row_a[i + 3] - row_b[i + 3]
            if value < 0:
                value = -value
            if value > delta:
                delta = value
            deltas.append(delta)
        return deltas
    iterator = range(0, len(row_a), 3)
    for i in iterator:
        delta = 0
        for k in range(3):
            value = row_a[i + k] - row_b[i + k]
            if value < 0:
                value = -value
            if value > delta:
                delta = value
        deltas.append(delta)
    return deltas


def _pixel_delta_rgb_vs_rgba(
    row_rgb: bytes, row_rgba: bytes
) -> list[int]:
    """Compare an RGB row against an RGBA row, treating RGB alpha as 255."""
    deltas: list[int] = []
    for i in range(0, len(row_rgb), 3):
        j = (i // 3) * 4
        delta = 0
        for k in range(3):
            value = row_rgb[i + k] - row_rgba[j + k]
            if value < 0:
                value = -value
            if value > delta:
                delta = value
        value = 255 - row_rgba[j + 3]
        if value < 0:
            value = -value
        if value > delta:
            delta = value
        deltas.append(delta)
    return deltas


def _iter_region_deltas(
    before: Image,
    after: Image,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
):
    """Yield ``(y, deltas)`` for each row of a rectangle; identical rows yield none.

    A row whose bytes are equal contributes only zero deltas, so it is skipped
    without per-pixel work.  Real captures are mostly identical rows, which
    keeps a full-frame pass over a 1080p frame fast without changing a number.
    """
    channels = before.channels
    mixed = before.mode != after.mode
    stride_before = before.width * before.channels
    stride_after = after.width * after.channels
    for y in range(y0, y1):
        start_before = y * stride_before
        start_after = y * stride_after
        row_a = before.data[start_before:start_before + stride_before][
            x0 * before.channels:x1 * before.channels
        ]
        row_b = after.data[start_after:start_after + stride_after][
            x0 * after.channels:x1 * after.channels
        ]
        if row_a == row_b:
            continue
        if mixed:
            if before.mode == "RGB":
                deltas = _pixel_delta_rgb_vs_rgba(row_a, row_b)
            else:
                deltas = _pixel_delta_rgb_vs_rgba(row_b, row_a)
        else:
            deltas = _row_deltas(row_a, row_b, channels)
        yield y, deltas


def _region_metrics(
    before: Image, after: Image, region: tuple[int, int, int, int], threshold: float
) -> dict[str, float | int]:
    x, y, width, height = region
    pixels = width * height
    differing = 0
    over = 0
    total = 0
    total_differing = 0
    maximum = 0
    for _row, deltas in _iter_region_deltas(before, after, x, y, x + width, y + height):
        for delta in deltas:
            total += delta
            if delta > maximum:
                maximum = delta
            if delta:
                differing += 1
                total_differing += delta
                if delta > threshold:
                    over += 1
    return {
        "pixels_in_region": pixels,
        "pixels_differing": differing,
        "pixels_over_threshold": over,
        "mean_delta": round(total / pixels, 4) if pixels else 0.0,
        "mean_delta_differing": (
            round(total_differing / differing, 4) if differing else 0.0
        ),
        "max_delta": maximum,
    }


def _auto_region(
    before: Image, after: Image, threshold: float
) -> dict[str, object]:
    """Bounding box of over-threshold pixels plus the halo counts around it."""
    left = top = None
    right = bottom = None
    over_total = 0
    differing_total = 0
    for y, deltas in _iter_region_deltas(before, after, 0, 0, before.width, before.height):
        for x, delta in enumerate(deltas):
            if not delta:
                continue
            differing_total += 1
            if delta <= threshold:
                continue
            over_total += 1
            if left is None or x < left:
                left = x
            if right is None or x > right:
                right = x
            if top is None or y < top:
                top = y
            if bottom is None or y > bottom:
                bottom = y
    if left is None:
        return {
            "bounding_box": None,
            "pixels_over_threshold_inside": 0,
            "pixels_over_threshold_outside": 0,
            "pixels_differing_inside": 0,
            "pixels_differing_outside": 0,
        }
    region = (left, top, right - left + 1, bottom - top + 1)
    inside_metrics = _region_metrics(before, after, region, threshold)
    inside_over = int(inside_metrics["pixels_over_threshold"])
    inside_differing = int(inside_metrics["pixels_differing"])
    return {
        "bounding_box": {
            "x": region[0],
            "y": region[1],
            "width": region[2],
            "height": region[3],
        },
        "pixels_over_threshold_inside": inside_over,
        "pixels_over_threshold_outside": over_total - inside_over,
        "pixels_differing_inside": inside_differing,
        "pixels_differing_outside": differing_total - inside_differing,
    }


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _validate_threshold(threshold: object) -> float:
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise MeasurementRefused(INVALID_THRESHOLD, "threshold must be a number")
    if threshold < 0:
        raise MeasurementRefused(INVALID_THRESHOLD, "threshold must not be negative")
    return float(threshold)


def _validate_region(region: object, width: int, height: int) -> tuple[int, int, int, int]:
    try:
        values = tuple(region)  # type: ignore[arg-type]
    except TypeError as exc:
        raise MeasurementRefused(
            INVALID_REGION, "region must be four integers x,y,w,h"
        ) from exc
    if len(values) != 4 or any(
        isinstance(value, bool) or not isinstance(value, int) for value in values
    ):
        raise MeasurementRefused(
            INVALID_REGION, "region must be four integers x,y,w,h"
        )
    x, y, w, h = values
    if w <= 0 or h <= 0:
        raise MeasurementRefused(
            INVALID_REGION, f"region {w}x{h} must have positive width and height"
        )
    if x < 0 or y < 0:
        raise MeasurementRefused(
            INVALID_REGION, f"region origin {x},{y} must not be negative"
        )
    if x + w > width or y + h > height:
        raise MeasurementRefused(
            REGION_OUT_OF_BOUNDS,
            f"region x={x} y={y} w={w} h={h} exceeds frame {width}x{height}",
        )
    return x, y, w, h


def measure(
    before_path: Path | str,
    after_path: Path | str,
    *,
    region: tuple[int, int, int, int] | None = None,
    auto_region: bool = False,
    threshold: float = DEFAULT_THRESHOLD,
) -> dict[str, object]:
    """Measure two frames and return the report object.

    Exactly one of ``region`` and ``auto_region`` must be supplied.  Raises
    :class:`MeasurementRefused` with a named reason on any refusal.
    """
    threshold = _validate_threshold(threshold)
    if region is not None and auto_region:
        raise MeasurementRefused(
            REGION_CONFLICT, "supply either an explicit region or --auto-region"
        )
    if region is None and not auto_region:
        raise MeasurementRefused(
            REGION_REQUIRED, "supply --region x,y,w,h or --auto-region"
        )

    before_file = Path(before_path)
    after_file = Path(after_path)
    before = load_frame(before_file)
    after = load_frame(after_file)
    if (before.width, before.height) != (after.width, after.height):
        raise MeasurementRefused(
            SIZE_MISMATCH,
            f"before is {before.width}x{before.height}, "
            f"after is {after.width}x{after.height}",
        )

    auto = None
    if auto_region:
        mode = AUTO_REGION
        auto = _auto_region(before, after, threshold)
        box = auto["bounding_box"]
        if box is None:
            measured_region = None
            metrics = _region_metrics(before, after, (0, 0, 0, 0), threshold)
        else:
            measured_region = box
            metrics = _region_metrics(
                before,
                after,
                (box["x"], box["y"], box["width"], box["height"]),
                threshold,
            )
        source = "auto_bounding_box"
    else:
        mode = REGION
        assert region is not None
        x, y, w, h = _validate_region(region, before.width, before.height)
        measured_region = {"x": x, "y": y, "width": w, "height": h}
        metrics = _region_metrics(before, after, (x, y, w, h), threshold)
        source = "explicit"

    if measured_region is not None:
        measured_region = {"source": source, **measured_region}

    return {
        "schema": SCHEMA,
        "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
        "frames": {
            "width": before.width,
            "height": before.height,
            "before": {
                "path": str(before_file),
                "width": before.width,
                "height": before.height,
                "mode": before.mode,
                "sha256": _sha256(before_file),
            },
            "after": {
                "path": str(after_file),
                "width": after.width,
                "height": after.height,
                "mode": after.mode,
                "sha256": _sha256(after_file),
            },
        },
        "threshold": threshold,
        "mode": mode,
        "region": measured_region,
        "metrics": metrics,
        "auto": auto,
    }


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def format_text(report: dict[str, object]) -> str:
    """One line per number, every line attributable to this tool version."""
    frames = report["frames"]
    region = report["region"]
    metrics = report["metrics"]
    auto = report["auto"]
    lines = [
        f"{TOOL_NAME} {TOOL_VERSION}",
        f"schema: {report['schema']}",
        f"mode: {report['mode']}",
        f"frame_width: {frames['width']}",
        f"frame_height: {frames['height']}",
        f"threshold: {report['threshold']:g}",
    ]
    for side in ("before", "after"):
        entry = frames[side]
        lines.append(
            f"{side}: {entry['path']} sha256={entry['sha256']} "
            f"size={entry['width']}x{entry['height']} mode={entry['mode']}"
        )
    if region is None:
        lines.append("region_source: auto_bounding_box")
        lines.append("region: none (no pixel exceeds threshold)")
        lines.append("region_x: 0")
        lines.append("region_y: 0")
        lines.append("region_width: 0")
        lines.append("region_height: 0")
    else:
        lines.append(f"region_source: {region['source']}")
        lines.append(f"region_x: {region['x']}")
        lines.append(f"region_y: {region['y']}")
        lines.append(f"region_width: {region['width']}")
        lines.append(f"region_height: {region['height']}")
    lines.append(f"pixels_in_region: {metrics['pixels_in_region']}")
    lines.append(f"pixels_differing: {metrics['pixels_differing']}")
    lines.append(f"pixels_over_threshold: {metrics['pixels_over_threshold']}")
    lines.append(f"mean_delta: {metrics['mean_delta']:.4f}")
    lines.append(f"mean_delta_differing: {metrics['mean_delta_differing']:.4f}")
    lines.append(f"max_delta: {metrics['max_delta']}")
    if auto is not None:
        box = auto["bounding_box"]
        if box is None:
            lines.append("auto_bounding_box: none")
        else:
            lines.append(
                "auto_bounding_box: "
                f"x={box['x']} y={box['y']} width={box['width']} height={box['height']}"
            )
        lines.append(
            f"pixels_over_threshold_inside: {auto['pixels_over_threshold_inside']}"
        )
        lines.append(
            f"pixels_over_threshold_outside: {auto['pixels_over_threshold_outside']}"
        )
        lines.append(f"pixels_differing_inside: {auto['pixels_differing_inside']}")
        lines.append(f"pixels_differing_outside: {auto['pixels_differing_outside']}")
    return "\n".join(lines)


def _parse_region(value: str) -> tuple[int, int, int, int]:
    parts = value.split(",")
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("region must be x,y,w,h")
    try:
        return tuple(int(part) for part in parts)  # type: ignore[return-value]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("region values must be integers") from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="frame_measure.py",
        description="Measure two PNG frames over one explicit rectangle.",
    )
    parser.add_argument("before", type=Path, help="baseline frame")
    parser.add_argument("after", type=Path, help="frame to compare")
    parser.add_argument(
        "--region",
        type=_parse_region,
        metavar="X,Y,W,H",
        help="rectangle to measure, in frame pixels",
    )
    parser.add_argument(
        "--auto-region",
        action="store_true",
        help="measure the bounding box of every pixel past the threshold",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD,
        help=f"per-pixel max-channel delta floor (default {DEFAULT_THRESHOLD})",
    )
    parser.add_argument("--json", action="store_true", help="print the JSON report")
    parser.add_argument(
        "--json-out", type=Path, metavar="PATH", help="also write the JSON report"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)

    try:
        report = measure(
            args.before,
            args.after,
            region=args.region,
            auto_region=args.auto_region,
            threshold=args.threshold,
        )
    except MeasurementRefused as exc:
        print(
            f"{TOOL_NAME} {TOOL_VERSION}: REFUSED {exc.reason}: {exc.detail}",
            file=sys.stderr,
        )
        # A missing or contradictory mode, a malformed region or a malformed
        # threshold is the caller's invocation being wrong, not the frames
        # being unmeasurable; those exit 2, every data refusal exits 3.
        if exc.reason in (REGION_REQUIRED, REGION_CONFLICT, INVALID_REGION, INVALID_THRESHOLD):
            return EXIT_USAGE
        return EXIT_REFUSED

    text = json.dumps(report, indent=2, sort_keys=False)
    if args.json_out is not None:
        try:
            args.json_out.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"{TOOL_NAME} {TOOL_VERSION}: cannot write {args.json_out}: {exc}",
                  file=sys.stderr)
            return EXIT_USAGE
    if args.json:
        print(text)
    else:
        print(format_text(report))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
