#!/usr/bin/env python3
"""Deterministic, dependency-free visual regression gate for QA screenshots.

The acceptance run produces PNG captures that used to be compared by eye.  This
gate compares a directory of fresh captures against a manifest of approved
baselines and reports, per image, one of three verdicts:

``identical``
    The exact SHA-256 of the capture bytes equals the approved baseline file
    hash -- bit-for-bit the same render.
``within_tolerance``
    The file hash differs (a decoder re-encode, a different PNG writer) but the
    downscaled luminance/alpha grid stays inside every threshold below.  This
    absorbs antialiasing and software-compositing noise without hiding a layout
    change.
``regressed``
    Anything else: a size change, a missing capture, or a grid difference past
    a threshold.  ``verify`` exits non-zero and prints the worst offending
    region as ``x=...,y=...,width=...,height=...`` in capture pixels.

Why a grid instead of a pixel diff
----------------------------------
Both images are reduced to ``GRID_COLS`` columns (rows follow the aspect ratio;
64x36 for a 1920x1080 capture, so a cell covers roughly 30x30 px) and each cell
holds the mean luminance and mean alpha.  Averaging kills per-pixel antialiasing
jitter while keeping structural motion: a one-pixel edge shift moves ~1/30 of a
cell's edge contrast, which is tens of luminance units near a hard edge.

Thresholds (module defaults, all overridable on the command line)
-----------------------------------------------------------------
``CELL_DELTA = 6.0``
    A cell counts as "changed" when ``|delta|`` exceeds 6 luminance/alpha units
    on a 0..255 scale.  Re-rendering the same tree under Xvfb moves cell means by
    only 1-2 units; 6 sits above that noise floor with margin.
``MAX_MEAN_DELTA = 1.0``
    Mean absolute cell delta across the whole grid.  A uniform brightness drift
    of one unit is invisible and passes; two units or more fails.
``MAX_CHANGED_RATIO = 0.004``
    0.4% of cells, i.e. 9 of 2304 on a 1080p capture.  Localized glyph
    antialiasing stays under it; a moved menu anchor, launcher grid or quick
    control panel changes far more cells.
``HARD_CELL_DELTA = 32.0``
    Any single cell above 32 units is a regression regardless of area, so a
    small (one-cell) icon or control change cannot hide inside the changed-cell
    budget.
``GRID_COLS = 64``
    Grid resolution, fixed at record time and stored in the manifest so verify
    always compares like with like.

Supported input is 8-bit RGB or 8-bit RGBA, non-interlaced PNG.  Everything
else fails closed with :class:`UnsupportedPNGError`; malformed or truncated data
raises :class:`PNGFormatError`.  Nothing is guessed and no image is repaired.

The gate never writes outside the ``--baselines`` directory and never resolves a
state name or filename outside it: names are restricted to
``[A-Za-z0-9][A-Za-z0-9._-]*`` and the resolved path must stay under the
baseline root (symlinks included).  ``record`` writes the manifest only -- the
approved PNGs stay where they were captured, outside the repository.

Usage
-----
    python tools/qa/visual_regression.py record \
        --shots <capture-dir> --baselines tools/qa/visual_baselines \
        --state default=01-default-desktop.png
    python tools/qa/visual_regression.py verify \
        --shots <capture-dir> --baselines tools/qa/visual_baselines

``record`` upserts the named states (without ``--state`` it records every PNG in
``--shots``) and keeps the grid resolution stored in the manifest authoritative.
``verify`` exits 0 when every capture is identical or within tolerance, 1 on any
regression and 2 on a manifest or decode error.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

SCHEMA = "canopy.visual-regression.manifest/1"
MANIFEST_NAME = "manifest.json"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_COLOR_RGB = 2
PNG_COLOR_RGBA = 6
PNG_CHANNELS = {PNG_COLOR_RGB: 3, PNG_COLOR_RGBA: 4}

GRID_COLS = 64
CELL_DELTA = 6.0
MAX_MEAN_DELTA = 1.0
MAX_CHANGED_RATIO = 0.004
HARD_CELL_DELTA = 32.0

MAX_PNG_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 50_000_000

IDENTICAL = "identical"
WITHIN_TOLERANCE = "within_tolerance"
REGRESSED = "regressed"

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class VisualGateError(Exception):
    """Base class for every failure this gate reports by name."""


class PNGError(VisualGateError):
    """The PNG could not be decoded."""


class PNGFormatError(PNGError):
    """Malformed, truncated or checksum-invalid PNG data."""


class UnsupportedPNGError(PNGError):
    """A valid-looking PNG variant this gate deliberately does not decode."""


class ManifestError(VisualGateError):
    """The baseline manifest is missing or does not match the schema."""


class PathEscapeError(VisualGateError):
    """A state name or filename would resolve outside the allowed directory."""


@dataclass(frozen=True)
class Image:
    width: int
    height: int
    mode: str  # "RGB" or "RGBA"
    data: bytes  # row-major, 3 or 4 bytes per pixel

    @property
    def channels(self) -> int:
        return PNG_CHANNELS[PNG_COLOR_RGBA if self.mode == "RGBA" else PNG_COLOR_RGB]


@dataclass(frozen=True)
class Grid:
    cols: int
    rows: int
    luma: tuple[int, ...]
    alpha: tuple[int, ...] | None


@dataclass(frozen=True)
class Thresholds:
    cell_delta: float = CELL_DELTA
    max_mean_delta: float = MAX_MEAN_DELTA
    max_changed_ratio: float = MAX_CHANGED_RATIO
    hard_cell_delta: float = HARD_CELL_DELTA

    def validate(self) -> "Thresholds":
        values = (
            self.cell_delta,
            self.max_mean_delta,
            self.max_changed_ratio,
            self.hard_cell_delta,
        )
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
            raise VisualGateError("thresholds must be numbers")
        if any(v < 0 for v in values):
            raise VisualGateError("thresholds must not be negative")
        if not 0.0 <= self.max_changed_ratio <= 1.0:
            raise VisualGateError("max-changed-ratio must be within 0..1")
        return self


@dataclass(frozen=True)
class Comparison:
    state: str
    filename: str
    status: str
    mean_delta: float = 0.0
    changed_cells: int = 0
    total_cells: int = 0
    max_delta: float = 0.0
    worst_region: tuple[int, int, int, int] | None = None
    detail: str = ""


# ---------------------------------------------------------------------------
# PNG decoding / encoding (stdlib only)
# ---------------------------------------------------------------------------


def _chunk(kind: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def encode_png(width: int, height: int, mode: str, pixels: bytes) -> bytes:
    """Encode 8-bit RGB/RGBA, non-interlaced, filter 0. Used by record/tests."""
    if mode not in ("RGB", "RGBA"):
        raise VisualGateError(f"unsupported mode for writer: {mode!r}")
    if width <= 0 or height <= 0:
        raise VisualGateError("image dimensions must be positive")
    channels = 3 if mode == "RGB" else 4
    stride = width * channels
    if len(pixels) != stride * height:
        raise VisualGateError(
            f"pixel buffer is {len(pixels)} bytes, expected {stride * height}"
        )
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type None
        raw += pixels[y * stride:(y + 1) * stride]
    colour_type = PNG_COLOR_RGB if mode == "RGB" else PNG_COLOR_RGBA
    ihdr = struct.pack(">IIBBBBB", width, height, 8, colour_type, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + _chunk(b"IEND", b"")
    )


def _unfilter(raw: bytes, width: int, height: int, bpp: int) -> bytes:
    stride = width * bpp
    expected = height * (stride + 1)
    if len(raw) != expected:
        raise PNGFormatError(
            f"decompressed data is {len(raw)} bytes, expected {expected}"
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
                if i >= bpp:
                    left = line[i - bpp]
                    upper_left = previous[i - bpp]
                else:
                    left = 0
                    upper_left = 0
                up = previous[i]
                estimate = left + up - upper_left
                pa = abs(estimate - left)
                pb = abs(estimate - up)
                pc = abs(estimate - upper_left)
                if pa <= pb and pa <= pc:
                    predictor = left
                elif pb <= pc:
                    predictor = up
                else:
                    predictor = upper_left
                line[i] = (line[i] + predictor) & 0xFF
        else:
            raise PNGFormatError(f"invalid row filter type {filter_type} at row {y}")
        out[y * stride:(y + 1) * stride] = line
        previous = line
    return bytes(out)


def decode_png(data: bytes) -> Image:
    """Decode 8-bit RGB/RGBA non-interlaced PNG data. Fail closed otherwise."""
    if len(data) > MAX_PNG_BYTES:
        raise PNGFormatError(f"file exceeds {MAX_PNG_BYTES} byte limit")
    if not data.startswith(PNG_SIGNATURE):
        raise PNGFormatError("PNG signature missing")
    position = len(PNG_SIGNATURE)
    header = None
    idat = bytearray()
    saw_iend = False
    while position < len(data):
        if position + 8 > len(data):
            raise PNGFormatError("truncated chunk header")
        (length,) = struct.unpack_from(">I", data, position)
        kind = data[position + 4:position + 8]
        end = position + 12 + length
        if end > len(data):
            raise PNGFormatError(f"truncated {kind!r} chunk")
        payload = data[position + 8:position + 8 + length]
        (expected_crc,) = struct.unpack_from(">I", data, position + 8 + length)
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != expected_crc:
            raise PNGFormatError(f"checksum mismatch in {kind!r} chunk")
        position = end
        if header is None and kind != b"IHDR":
            raise PNGFormatError("first chunk is not IHDR")
        if kind == b"IHDR":
            if header is not None:
                raise PNGFormatError("duplicate IHDR chunk")
            if length != 13:
                raise PNGFormatError("IHDR chunk has wrong length")
            header = payload
        elif kind == b"IDAT":
            idat += payload
        elif kind == b"PLTE":
            pass  # allowed as a suggested palette; not used for RGB/RGBA
        elif kind == b"IEND":
            if length != 0:
                raise PNGFormatError("IEND chunk has payload")
            if position != len(data):
                raise PNGFormatError("trailing bytes after IEND")
            saw_iend = True
            break
        elif kind[:1].isupper():
            raise UnsupportedPNGError(f"unsupported critical chunk {kind!r}")
        # Ancillary chunks (tEXt, gAMA, pHYs, ...) do not affect pixels here.
    if header is None:
        raise PNGFormatError("missing IHDR chunk")
    if not saw_iend:
        raise PNGFormatError("missing IEND chunk")
    if not idat:
        raise PNGFormatError("missing IDAT chunk")

    width, height, depth, colour_type, compression, filter_method, interlace = (
        struct.unpack(">IIBBBBB", header)
    )
    if width == 0 or height == 0:
        raise PNGFormatError("zero image dimension")
    if width * height > MAX_PIXELS:
        raise PNGFormatError(f"image exceeds {MAX_PIXELS} pixel limit")
    if depth != 8:
        raise UnsupportedPNGError(f"unsupported bit depth {depth} (only 8 is supported)")
    if colour_type not in PNG_CHANNELS:
        raise UnsupportedPNGError(
            f"unsupported colour type {colour_type} (only 2=RGB and 6=RGBA)"
        )
    if compression != 0:
        raise UnsupportedPNGError(f"unsupported compression method {compression}")
    if filter_method != 0:
        raise UnsupportedPNGError(f"unsupported filter method {filter_method}")
    if interlace != 0:
        raise UnsupportedPNGError("interlaced PNG is not supported")

    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise PNGFormatError("IDAT zlib stream is invalid") from exc
    bpp = PNG_CHANNELS[colour_type]
    return Image(
        width=width,
        height=height,
        mode="RGB" if colour_type == PNG_COLOR_RGB else "RGBA",
        data=_unfilter(raw, width, height, bpp),
    )


# ---------------------------------------------------------------------------
# Downscaled grids and comparison
# ---------------------------------------------------------------------------


def grid_rows_for(cols: int, width: int, height: int) -> int:
    if cols < 1:
        raise VisualGateError("grid columns must be positive")
    rows = round(cols * height / width)
    return max(1, rows)


def build_grid(image: Image, cols: int, rows: int | None = None) -> Grid:
    """Mean luminance (0.2126R+0.7152G+0.0722B) and mean alpha per cell."""
    if cols < 1:
        raise VisualGateError("grid columns must be positive")
    if rows is None:
        rows = grid_rows_for(cols, image.width, image.height)
    if rows < 1:
        raise VisualGateError("grid rows must be positive")
    channels = image.channels
    data = image.data
    width, height = image.width, image.height
    stride = width * channels
    # Cell boundaries are identical on every row, so resolve them once.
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
        sums = [0.0] * cols
        alpha_sums = [0] * cols if alpha is not None else None
        for y in range(y0, y1):
            row = data[y * stride:(y + 1) * stride]
            red = row[0::channels]
            green = row[1::channels]
            blue = row[2::channels]
            for gx, (x0, x1) in enumerate(spans):
                sums[gx] += (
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
            luma.append(round(sums[gx] / count))
            if alpha_sums is not None:
                alpha.append(round(alpha_sums[gx] / count))
    return Grid(cols=cols, rows=rows, luma=tuple(luma), alpha=alpha)


def _alpha_value(grid: Grid, index: int) -> float:
    """RGB is opaque; a stored RGBA alpha of 255 compares equal to it."""
    return float(grid.alpha[index]) if grid.alpha is not None else 255.0


def compare_grids(
    baseline: Grid, candidate: Grid, thresholds: Thresholds, width: int, height: int
) -> Comparison:
    """Compare two grids of identical dimensions; return a partial Comparison."""
    thresholds.validate()
    if baseline.cols != candidate.cols or baseline.rows != candidate.rows:
        raise VisualGateError("grid dimensions differ between baseline and capture")
    total = baseline.cols * baseline.rows
    if len(baseline.luma) != total or len(candidate.luma) != total:
        raise VisualGateError("grid cell count does not match its dimensions")
    changed = 0
    max_delta = 0.0
    total_delta = 0.0
    worst_index = 0
    for index in range(total):
        delta = abs(candidate.luma[index] - baseline.luma[index])
        alpha_delta = abs(
            _alpha_value(candidate, index) - _alpha_value(baseline, index)
        )
        if alpha_delta > delta:
            delta = alpha_delta
        total_delta += delta
        if delta > max_delta:
            max_delta = delta
            worst_index = index
        if delta > thresholds.cell_delta:
            changed += 1
    mean_delta = total_delta / total
    cols, rows = baseline.cols, baseline.rows
    gx, gy = worst_index % cols, worst_index // cols
    x = gx * width // cols
    y = gy * height // rows
    region = (
        x,
        y,
        max(1, (gx + 1) * width // cols - x),
        max(1, (gy + 1) * height // rows - y),
    )
    regressed = (
        mean_delta > thresholds.max_mean_delta
        or changed / total > thresholds.max_changed_ratio
        or max_delta > thresholds.hard_cell_delta
    )
    return Comparison(
        state="",
        filename="",
        status=REGRESSED if regressed else WITHIN_TOLERANCE,
        mean_delta=round(mean_delta, 3),
        changed_cells=changed,
        total_cells=total,
        max_delta=round(max_delta, 3),
        worst_region=region,
    )


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------


def _validate_name(value: str, what: str) -> str:
    if not isinstance(value, str) or not _NAME_RE.match(value):
        raise PathEscapeError(
            f"{what} {value!r} is not a plain name "
            "([A-Za-z0-9][A-Za-z0-9._-]*)"
        )
    return value


def _resolve_inside(root: Path, name: str, what: str) -> Path:
    _validate_name(name, what)
    root_resolved = root.resolve()
    try:
        candidate = (root_resolved / name).resolve()
    except (OSError, RuntimeError) as exc:
        raise PathEscapeError(f"{what} {name!r} cannot be resolved") from exc
    if candidate == root_resolved or not candidate.is_relative_to(root_resolved):
        raise PathEscapeError(f"{what} {name!r} escapes {root_resolved}")
    return candidate


def _read_file(path: Path, limit: int) -> bytes:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise VisualGateError(f"cannot stat {path.name}: {exc.strerror}") from exc
    if size > limit:
        raise VisualGateError(f"{path.name} exceeds the {limit} byte limit")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise VisualGateError(f"cannot read {path.name}: {exc.strerror}") from exc


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def _encode_cells(values: tuple[int, ...] | None) -> str | None:
    if values is None:
        return None
    return base64.b64encode(bytes(values)).decode("ascii")


def _decode_cells(encoded, expected: int, field: str) -> tuple[int, ...]:
    if not isinstance(encoded, str):
        raise ManifestError(f"{field} must be a base64 string")
    try:
        raw = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        raise ManifestError(f"{field} is not valid base64") from exc
    if len(raw) != expected:
        raise ManifestError(f"{field} has {len(raw)} cells, expected {expected}")
    return tuple(raw)


def _parse_entry(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ManifestError("baseline entry must be an object")
    required = ("state", "filename", "source", "sha256", "width", "height", "mode", "grid")
    missing = [key for key in required if key not in raw]
    if missing:
        raise ManifestError(f"baseline entry missing {', '.join(missing)}")
    state = _validate_name(raw["state"], "state") if isinstance(raw["state"], str) else None
    filename = (
        _validate_name(raw["filename"], "filename")
        if isinstance(raw["filename"], str)
        else None
    )
    if state is None or filename is None:
        raise ManifestError("state and filename must be plain names")
    if not isinstance(raw["sha256"], str) or not _SHA256_RE.match(raw["sha256"]):
        raise ManifestError(f"baseline {state} has an invalid sha256")
    width, height = raw["width"], raw["height"]
    if (
        isinstance(width, bool) or isinstance(height, bool)
        or not isinstance(width, int) or not isinstance(height, int)
        or width <= 0 or height <= 0
    ):
        raise ManifestError(f"baseline {state} has invalid dimensions")
    if raw["mode"] not in ("RGB", "RGBA"):
        raise ManifestError(f"baseline {state} has an invalid mode")
    grid = raw["grid"]
    if not isinstance(grid, dict):
        raise ManifestError(f"baseline {state} grid must be an object")
    cols, rows = grid.get("cols"), grid.get("rows")
    if (
        isinstance(cols, bool) or isinstance(rows, bool)
        or not isinstance(cols, int) or not isinstance(rows, int)
        or cols < 1 or rows < 1
    ):
        raise ManifestError(f"baseline {state} has invalid grid dimensions")
    cells = cols * rows
    luma = _decode_cells(grid.get("luma_b64"), cells, f"baseline {state} luma")
    alpha = grid.get("alpha_b64")
    alpha_values = (
        _decode_cells(alpha, cells, f"baseline {state} alpha") if alpha is not None else None
    )
    if (raw["mode"] == "RGBA") != (alpha_values is not None):
        raise ManifestError(f"baseline {state} alpha channel disagrees with its mode")
    return {
        "state": state,
        "filename": filename,
        "source": raw["source"],
        "sha256": raw["sha256"],
        "width": width,
        "height": height,
        "mode": raw["mode"],
        "grid": Grid(cols=cols, rows=rows, luma=luma, alpha=alpha_values),
    }


def load_manifest(baselines_dir: Path) -> dict:
    path = baselines_dir / MANIFEST_NAME
    if not path.is_file():
        raise ManifestError(f"no manifest at {path}")
    raw = _read_file(path, 16 * 1024 * 1024)
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ManifestError("manifest is not valid UTF-8 JSON") from exc
    if not isinstance(document, dict):
        raise ManifestError("manifest root must be an object")
    if document.get("schema") != SCHEMA:
        raise ManifestError(f"manifest schema is not {SCHEMA}")
    baselines = document.get("baselines")
    if not isinstance(baselines, list) or not baselines:
        raise ManifestError("manifest has no baselines")
    entries = {}
    for item in baselines:
        parsed = _parse_entry(item)
        if parsed["state"] in entries:
            raise ManifestError(f"duplicate baseline state {parsed['state']}")
        entries[parsed["state"]] = parsed
    return {"schema": SCHEMA, "thresholds": document.get("thresholds"), "entries": entries}


def _write_manifest(baselines_dir: Path, entries: dict, thresholds: Thresholds) -> Path:
    payload = {
        "schema": SCHEMA,
        "note": (
            "Approved acceptance captures stay outside the repository; this "
            "manifest records each PNG's exact SHA-256 plus a downscaled "
            "luminance/alpha grid (one byte per cell, row-major, base64)."
        ),
        "thresholds": {
            "cell_delta": thresholds.cell_delta,
            "max_mean_delta": thresholds.max_mean_delta,
            "max_changed_ratio": thresholds.max_changed_ratio,
            "hard_cell_delta": thresholds.hard_cell_delta,
        },
        "baselines": [entries[state] for state in sorted(entries)],
    }
    text = json.dumps(payload, indent=2) + "\n"
    baselines_dir.mkdir(parents=True, exist_ok=True)
    target = _resolve_inside(baselines_dir, MANIFEST_NAME, "manifest")
    temporary = baselines_dir / f".{MANIFEST_NAME}.tmp-{os.getpid()}"
    try:
        try:
            temporary.write_text(text, encoding="utf-8", newline="\n")
            os.replace(temporary, target)
        except OSError as exc:
            raise VisualGateError(f"cannot write manifest: {exc.strerror}") from exc
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass
    return target


# ---------------------------------------------------------------------------
# record / verify
# ---------------------------------------------------------------------------


def _parse_state_specs(specs) -> dict[str, str]:
    states: dict[str, str] = {}
    for spec in specs or ():
        if "=" not in spec:
            raise VisualGateError(f"--state expects name=filename, got {spec!r}")
        name, filename = spec.split("=", 1)
        _validate_name(name, "state")
        _validate_name(filename, "filename")
        if name in states:
            raise VisualGateError(f"duplicate state {name!r}")
        states[name] = filename
    return states


def record(
    shots_dir: Path,
    baselines_dir: Path,
    states: dict[str, str] | None = None,
    grid_cols: int = GRID_COLS,
    thresholds: Thresholds | None = None,
) -> dict:
    """Write/update baseline grids and the manifest; never copies the PNGs."""
    thresholds = (thresholds or Thresholds()).validate()
    selected = states or {
        path.stem: path.name for path in sorted(shots_dir.glob("*.png"))
    }
    if not selected:
        raise VisualGateError(f"no PNG captures found in {shots_dir}")

    existing: dict[str, dict] = {}
    if (baselines_dir / MANIFEST_NAME).is_file():
        existing = load_manifest(baselines_dir)["entries"]
    raw_entries = {
        state: {
            "state": entry["state"],
            "filename": entry["filename"],
            "source": entry["source"],
            "sha256": entry["sha256"],
            "width": entry["width"],
            "height": entry["height"],
            "mode": entry["mode"],
            "grid": {
                "cols": entry["grid"].cols,
                "rows": entry["grid"].rows,
                "luma_b64": _encode_cells(entry["grid"].luma),
                "alpha_b64": _encode_cells(entry["grid"].alpha),
            },
        }
        for state, entry in existing.items()
    }

    shots_root = shots_dir.resolve()
    for state in sorted(selected):
        _validate_name(state, "state")
        source = _resolve_inside(shots_root, selected[state], "capture")
        if not source.is_file():
            raise VisualGateError(f"capture for {state!r} not found: {source.name}")
        data = _read_file(source, MAX_PNG_BYTES)
        image = decode_png(data)
        grid = build_grid(image, grid_cols)
        raw_entries[state] = {
            "state": state,
            "filename": selected[state],
            "source": source.as_posix(),
            "sha256": hashlib.sha256(data).hexdigest(),
            "width": image.width,
            "height": image.height,
            "mode": image.mode,
            "grid": {
                "cols": grid.cols,
                "rows": grid.rows,
                "luma_b64": _encode_cells(grid.luma),
                "alpha_b64": _encode_cells(grid.alpha),
            },
        }
    _write_manifest(baselines_dir, raw_entries, thresholds)
    return {
        "manifest": str(baselines_dir / MANIFEST_NAME),
        "states": sorted(raw_entries),
        "sha256": {state: raw_entries[state]["sha256"] for state in sorted(raw_entries)},
    }


def _compare_entry(entry: dict, capture_path: Path, thresholds: Thresholds) -> Comparison:
    data = _read_file(capture_path, MAX_PNG_BYTES)
    if hashlib.sha256(data).hexdigest() == entry["sha256"]:
        return Comparison(
            state=entry["state"],
            filename=entry["filename"],
            status=IDENTICAL,
            total_cells=entry["grid"].cols * entry["grid"].rows,
        )
    image = decode_png(data)
    if (image.width, image.height) != (entry["width"], entry["height"]):
        return Comparison(
            state=entry["state"],
            filename=entry["filename"],
            status=REGRESSED,
            worst_region=(0, 0, image.width, image.height),
            detail=(
                f"size changed from {entry['width']}x{entry['height']} "
                f"to {image.width}x{image.height}"
            ),
        )
    candidate = build_grid(image, entry["grid"].cols, entry["grid"].rows)
    result = compare_grids(
        entry["grid"], candidate, thresholds, image.width, image.height
    )
    return Comparison(
        state=entry["state"],
        filename=entry["filename"],
        status=result.status,
        mean_delta=result.mean_delta,
        changed_cells=result.changed_cells,
        total_cells=result.total_cells,
        max_delta=result.max_delta,
        worst_region=result.worst_region,
        detail="file hash differs; grid compared",
    )


def verify(
    shots_dir: Path,
    baselines_dir: Path,
    thresholds: Thresholds | None = None,
) -> list[Comparison]:
    """Compare every baseline with its capture. Writes nothing."""
    thresholds = (thresholds or Thresholds()).validate()
    manifest = load_manifest(baselines_dir)
    shots_root = shots_dir.resolve()
    results = []
    for state in sorted(manifest["entries"]):
        entry = manifest["entries"][state]
        try:
            capture = _resolve_inside(shots_root, entry["filename"], "capture")
        except PathEscapeError as exc:
            results.append(
                Comparison(
                    state=state,
                    filename=entry["filename"],
                    status=REGRESSED,
                    detail=str(exc),
                )
            )
            continue
        if not capture.is_file():
            results.append(
                Comparison(
                    state=state,
                    filename=entry["filename"],
                    status=REGRESSED,
                    detail=f"missing capture {entry['filename']}",
                )
            )
            continue
        results.append(_compare_entry(entry, capture, thresholds))
    return results


def format_result(result: Comparison) -> str:
    if result.status == IDENTICAL:
        return f"{result.state}: identical ({result.filename})"
    if result.worst_region is None and result.total_cells == 0:
        line = f"{result.state}: REGRESSED ({result.filename})"
        return line + (f" [{result.detail}]" if result.detail else "")
    facts = (
        f"mean_delta={result.mean_delta} "
        f"changed={result.changed_cells}/{result.total_cells} "
        f"max_delta={result.max_delta}"
    )
    if result.status == WITHIN_TOLERANCE:
        return f"{result.state}: within_tolerance {facts} ({result.filename})"
    line = f"{result.state}: REGRESSED {facts} ({result.filename})"
    if result.worst_region is not None:
        x, y, width, height = result.worst_region
        line += f" worst x={x},y={y},width={width},height={height}"
    if result.detail:
        line += f" [{result.detail}]"
    return line


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _add_threshold_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cell-delta", type=float, default=CELL_DELTA)
    parser.add_argument("--mean-delta", type=float, default=MAX_MEAN_DELTA)
    parser.add_argument("--changed-ratio", type=float, default=MAX_CHANGED_RATIO)
    parser.add_argument("--hard-cell-delta", type=float, default=HARD_CELL_DELTA)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    record_parser = sub.add_parser("record", help="write baselines and manifest")
    record_parser.add_argument("--shots", type=Path, required=True)
    record_parser.add_argument("--baselines", type=Path, required=True)
    record_parser.add_argument(
        "--state",
        action="append",
        metavar="NAME=FILENAME",
        help="record only this state (repeatable); default: every PNG in --shots",
    )
    record_parser.add_argument("--grid-width", type=int, default=GRID_COLS)
    _add_threshold_arguments(record_parser)

    verify_parser = sub.add_parser("verify", help="compare captures with baselines")
    verify_parser.add_argument("--shots", type=Path, required=True)
    verify_parser.add_argument("--baselines", type=Path, required=True)
    _add_threshold_arguments(verify_parser)

    args = parser.parse_args(argv)
    thresholds = Thresholds(
        cell_delta=args.cell_delta,
        max_mean_delta=args.mean_delta,
        max_changed_ratio=args.changed_ratio,
        hard_cell_delta=args.hard_cell_delta,
    )
    try:
        if args.command == "record":
            summary = record(
                args.shots,
                args.baselines,
                _parse_state_specs(args.state),
                grid_cols=args.grid_width,
                thresholds=thresholds,
            )
            for state in summary["states"]:
                print(f"recorded {state}: sha256={summary['sha256'][state]}")
            print(f"manifest: {summary['manifest']}")
            return 0
        results = verify(args.shots, args.baselines, thresholds)
        regressions = 0
        for result in results:
            print(format_result(result))
            if result.status == REGRESSED:
                regressions += 1
        if regressions:
            print(f"FAIL: {regressions} of {len(results)} captures regressed", file=sys.stderr)
            return 1
        print(f"PASS: {len(results)} captures identical or within tolerance")
        return 0
    except VisualGateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
