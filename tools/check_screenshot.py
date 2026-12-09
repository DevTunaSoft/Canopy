#!/usr/bin/env python3
"""Validate CI screenshots: PNG integrity, dimensions, and that a frame shows something.

A frame can be a structurally perfect, correctly sized PNG and still be empty.
A uniform 1920x1080 black PNG passed every dimension gate while the evidence it
was gating is a dock focus ring measured as 492 changed pixels inside one 56x56
box.  The gate verified the envelope and never the contents.

The checks below are counts, not taste:

``distinct colors``
    After 5-bit-per-channel quantisation.  A rendered frame has hundreds; a
    flat fill has exactly one, and a frame with fewer than three cannot carry a
    surface, a glyph and a border.
``non-background pixels``
    The share of pixels that are not the single most common value.  Measured
    real frames on this tree are 52-70%; a blank frame is 0%.
``region``
    An optional rectangle the caller knows must carry content (the dock band),
    because a whole-frame average can be carried by wallpaper while the surface
    the caller cares about is blank.

Every threshold sits far below every measured frame, and every threshold is a
count: this never decides whether a frame looks right, only whether it is a
frame of anything at all.
"""
import argparse
import json
import struct
import zlib
from collections import Counter
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Quantisation stride for the content census.  5 bits per channel bounds the
# counter at 32768 buckets while still separating a rendered frame (hundreds of
# tones) from a flat fill (exactly one).
QUANTUM = 32
# Color types this gate reads: greyscale, RGB, greyscale+alpha, RGBA.  A
# palette PNG (3) is refused rather than counted, because its pixel bytes are
# indices into PLTE, not colours: counting them would call a uniform indexed
# image "contentful".  Refusing fails closed; guessing does not.
CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}
MAX_PIXELS = 50_000_000
# Measured on this tree: a real Qt capture is 214-243 quantised tones and
# 52-70% non-background pixels; a flat-shaded dark mock is 4 tones and 13%;
# a uniform frame of any colour is 1 tone and 0%.  The tone floor is therefore a
# degeneracy tripwire (a frame with fewer than three tones cannot render a
# surface, a glyph and a border), and the coverage fraction is the check that
# does the work.
MIN_DISTINCT_COLORS = 3
MIN_NON_BACKGROUND_PERCENT = 1.0
MIN_REGION_NON_BACKGROUND_PERCENT = 2.0

_QUANTIZE = bytes((value // QUANTUM) * QUANTUM for value in range(256))


class ScreenshotError(ValueError):
    """A screenshot failed a structural or content check."""


def read_png(path: Path):
    """Validate a PNG and return (width, height, channels, inflated scanlines).

    Chunk CRCs, the IHDR position, IDAT presence and the IEND tail are checked
    exactly as before; the IDAT payload is additionally inflated so the caller
    can see pixels.
    """
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ScreenshotError("PNG signature missing")
    cursor = len(PNG_SIGNATURE)
    header = None
    compressed = bytearray()
    ended = False
    while cursor < len(data):
        if cursor + 12 > len(data):
            raise ScreenshotError("Truncated PNG chunk")
        length = struct.unpack_from(">I", data, cursor)[0]
        kind = data[cursor + 4:cursor + 8]
        end = cursor + 12 + length
        if end > len(data):
            raise ScreenshotError("PNG chunk exceeds file")
        payload = data[cursor + 8:cursor + 8 + length]
        expected_crc = struct.unpack_from(">I", data, cursor + 8 + length)[0]
        actual_crc = zlib.crc32(kind + payload) & 0xffffffff
        if actual_crc != expected_crc:
            raise ScreenshotError("PNG checksum mismatch")
        if header is None:
            if kind != b"IHDR" or length != 13:
                raise ScreenshotError("Missing first IHDR chunk")
            width, height, depth, color, compression, filtering, interlace = (
                struct.unpack(">IIBBBBB", payload)
            )
            if depth != 8 or color not in CHANNELS or compression or filtering:
                raise ScreenshotError(
                    f"Unsupported PNG encoding: depth={depth} colour={color}"
                )
            if interlace:
                raise ScreenshotError("Interlaced PNG is not a frame this gate reads")
            if width < 1 or height < 1 or width * height > MAX_PIXELS:
                raise ScreenshotError(
                    f"Refusing {width}x{height}: outside bounded pixel budget"
                )
            header = (width, height, CHANNELS[color])
        elif kind == b"IHDR":
            raise ScreenshotError("Duplicate IHDR chunk")
        elif kind == b"IDAT":
            compressed.extend(payload)
        cursor = end
        if kind == b"IEND":
            if payload or cursor != len(data):
                raise ScreenshotError("Unexpected bytes at PNG end")
            ended = True
            break
    if header is None or not compressed or not ended:
        raise ScreenshotError("Incomplete PNG")
    width, height, channels = header
    stride = width * channels
    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(bytes(compressed), (stride + 1) * height + 1)
    except zlib.error as exc:
        raise ScreenshotError("Malformed PNG compressed stream") from exc
    if len(raw) != (stride + 1) * height or not stream.eof or stream.unused_data:
        raise ScreenshotError(f"PNG scanlines do not match the {width}x{height} header")
    return width, height, channels, raw


def scanlines(raw: bytes, width: int, height: int, channels: int):
    """Yield unfiltered rows one at a time so a 1080p frame never lands in memory."""
    stride = width * channels
    prior = bytearray(stride)
    position = 0
    for _ in range(height):
        filter_type = raw[position]
        position += 1
        line = bytearray(raw[position:position + stride])
        position += stride
        if filter_type == 0:
            pass
        elif filter_type == 1:
            for index in range(channels, stride):
                line[index] = (line[index] + line[index - channels]) & 0xFF
        elif filter_type == 2:
            line = bytearray((a + b) & 0xFF for a, b in zip(line, prior))
        elif filter_type == 3:
            for index in range(channels):
                line[index] = (line[index] + (prior[index] >> 1)) & 0xFF
            for index in range(channels, stride):
                line[index] = (
                    line[index] + ((line[index - channels] + prior[index]) >> 1)
                ) & 0xFF
        elif filter_type == 4:
            for index in range(channels):
                line[index] = (line[index] + prior[index]) & 0xFF
            for index in range(channels, stride):
                left = line[index - channels]
                above = prior[index]
                corner = prior[index - channels]
                estimate = left + above - corner
                to_left = abs(estimate - left)
                to_above = abs(estimate - above)
                to_corner = abs(estimate - corner)
                if to_left <= to_above and to_left <= to_corner:
                    predictor = left
                elif to_above <= to_corner:
                    predictor = above
                else:
                    predictor = corner
                line[index] = (line[index] + predictor) & 0xFF
        else:
            raise ScreenshotError(f"Unsupported PNG filter type {filter_type}")
        yield line
        prior = line


def _pixels(window: bytes, channels: int, quantise: bool):
    """Yield one comparable key per pixel; colours keep their quantised tuple."""
    if channels <= 2:
        for value in window[0::channels]:
            yield (value, value, value)
        return
    if quantise:
        window = window.translate(_QUANTIZE)
    yield from zip(*(window[index::channels] for index in range(channels)))


def census(raw: bytes, width: int, height: int, channels: int, regions=()):
    """One decode, one pass: the whole frame plus every requested rectangle.

    Rectangles are decoded from the same scanline stream rather than by reading
    the file again, so a call site can assert a dock band without paying for a
    second full decode.
    """
    boxes = [(0, 0, width, height)] + [
        (x0, y0, x1, y1) for x0, y0, x1, y1 in regions
    ]
    counters = [Counter() for _ in boxes]
    totals = [0] * len(boxes)
    quantise = channels > 2
    for row, line in enumerate(scanlines(raw, width, height, channels)):
        for index, (x0, y0, x1, y1) in enumerate(boxes):
            if row < y0 or row >= y1:
                continue
            window = line[x0 * channels:x1 * channels] if (x0 or x1 < width) else line
            counters[index].update(_pixels(bytes(window), channels, quantise))
            totals[index] += len(window) // channels
    return [_summarise(counter, total) for counter, total in zip(counters, totals)]


def _summarise(counts: Counter, total: int) -> dict:
    background, background_pixels = (
        counts.most_common(1)[0] if counts else ((0, 0, 0), 0))
    return {
        "pixels": total,
        "distinct_colors": len(counts),
        "background_rgb": list(background),
        "non_background_pixels": total - background_pixels,
        "non_background_percent": round(
            100.0 * (total - background_pixels) / total if total else 0.0, 3
        ),
    }


def verify_png(path: Path, width: int, height: int, *,
               region=None, min_distinct_colors: int = MIN_DISTINCT_COLORS,
               min_non_background_percent: float = MIN_NON_BACKGROUND_PERCENT,
               min_region_non_background_percent: float =
               MIN_REGION_NON_BACKGROUND_PERCENT) -> dict:
    """Validate structure, dimensions and content; return the measured census."""
    actual_width, actual_height, channels, raw = read_png(Path(path))
    if (actual_width, actual_height) != (width, height):
        raise ScreenshotError(
            f"Expected {width}x{height}; got {actual_width}x{actual_height}"
        )
    if region is not None:
        x0, y0, x1, y1 = region
        if not (0 <= x0 < x1 <= actual_width and 0 <= y0 < y1 <= actual_height):
            raise ScreenshotError(
                f"Region {region} is outside the {width}x{height} frame"
            )
    measured = census(raw, actual_width, actual_height, channels,
                      regions=(region,) if region else ())
    report = measured[0]
    if report["distinct_colors"] < min_distinct_colors:
        raise ScreenshotError(
            f"Frame shows nothing: {report['distinct_colors']} distinct colours "
            f"(minimum {min_distinct_colors})"
        )
    if report["non_background_percent"] < min_non_background_percent:
        raise ScreenshotError(
            f"Frame shows nothing: {report['non_background_percent']}% of pixels "
            f"differ from the background {report['background_rgb']} "
            f"(minimum {min_non_background_percent}%)"
        )
    if region is not None:
        band = measured[1]
        if band["non_background_percent"] < min_region_non_background_percent:
            raise ScreenshotError(
                f"Region {x0},{y0}-{x1},{y1} shows nothing: "
                f"{band['non_background_percent']}% of pixels differ from "
                f"{band['background_rgb']} "
                f"(minimum {min_region_non_background_percent}%)"
            )
        report["region"] = {
            "box": [x0, y0, x1, y1],
            "distinct_colors": band["distinct_colors"],
            "non_background_percent": band["non_background_percent"],
        }
    return report


def _parse_region(text: str):
    parts = [int(part) for part in text.replace(":", ",").split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("region must be x0,y0,x1,y1")
    return tuple(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("width", type=int)
    parser.add_argument("height", type=int)
    parser.add_argument("--region", type=_parse_region, default=None,
                        help="x0,y0,x1,y1 that must contain content (the dock band)")
    parser.add_argument("--json", action="store_true",
                        help="print the census as JSON instead of one line")
    args = parser.parse_args()
    try:
        report = verify_png(args.path, args.width, args.height, region=args.region)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print(f"PASS: valid PNG {args.width}x{args.height}: {args.path} "
              f"(distinct={report['distinct_colors']} "
              f"non-background={report['non_background_percent']}%"
              + (f" region={report['region']['non_background_percent']}%"
                 if "region" in report else "") + ")")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
