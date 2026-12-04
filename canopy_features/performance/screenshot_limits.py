"""Bounded pre-flight limits for PNG screenshots, before any image inspection.

This is a size/dimension gate, not a decoder. :func:`inspect_header` is pure: it
parses the 8-byte signature and the 13-byte IHDR payload from caller-supplied
bytes and never touches a filesystem. :func:`check_limits` is the only I/O
boundary - it opens one absolute path with ``O_NOFOLLOW``, refuses symlinked
paths and non-regular files, and reads exactly the 33 leading bytes needed for
that decision.

Structural and decompression validation stay with the existing validators such
as ``tools.check_screenshot.verify_png`` or
``tools.mint_classic_qt_smoke.png_size``; this module does not replace them and
does not decide whether an image is correct, complete or acceptable. It does
not poll, run a background service, decode pixel data, escalate privilege or
read more than the bounded header.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import stat
import struct
from typing import Optional

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Signature (8) plus one chunk header (8). Anything shorter cannot be a PNG.
MIN_PNG_BYTES = 16
# Signature, IHDR chunk header, 13-byte IHDR payload and its CRC.
PNG_HEADER_BYTES = 33
_IHDR_LENGTH = 13

MAX_LIMIT_VALUE = 2 ** 31 - 1


class ScreenshotLimitError(ValueError):
    """A screenshot is missing, unsafe or outside the configured limits."""


@dataclass(frozen=True)
class ScreenshotLimits:
    """Hard bounds applied before a screenshot is inspected."""

    max_bytes: int = 40_000_000
    max_width: int = 3840
    max_height: int = 2160

    def __post_init__(self) -> None:
        for name in ("max_bytes", "max_width", "max_height"):
            value = getattr(self, name)
            if type(value) is not int or not 0 < value <= MAX_LIMIT_VALUE:
                raise ScreenshotLimitError(
                    name + " must be a positive bounded integer")


@dataclass(frozen=True)
class ScreenshotInfo:
    """Small result returned by the bounded pre-flight."""

    width: int
    height: int
    byte_size: int

    def __post_init__(self) -> None:
        for name in ("width", "height", "byte_size"):
            if type(getattr(self, name)) is not int:
                raise ScreenshotLimitError(name + " must be an int")


DEFAULT_LIMITS = ScreenshotLimits()


def _require_limits(limits: object) -> ScreenshotLimits:
    if not isinstance(limits, ScreenshotLimits):
        raise ScreenshotLimitError("limits must be a ScreenshotLimits instance")
    return limits


def inspect_header(
    data: bytes,
    *,
    byte_size: Optional[int] = None,
    limits: Optional[ScreenshotLimits] = None,
) -> ScreenshotInfo:
    """Validate leading PNG bytes and return their dimensions. Pure.

    ``data`` must hold at least the 33 leading bytes; image data is never
    parsed. ``byte_size`` is the whole-file size used for the byte limit and
    defaults to ``len(data)``. A wrong signature, a non-IHDR first chunk, zero
    or oversized dimensions and a short buffer are refused.
    """
    if type(data) is not bytes:
        raise ScreenshotLimitError("image header must be bytes")
    limits = DEFAULT_LIMITS if limits is None else _require_limits(limits)
    if byte_size is None:
        byte_size = len(data)
    if type(byte_size) is not int or byte_size < 0:
        raise ScreenshotLimitError("byte_size must be a non-negative int")
    if byte_size > limits.max_bytes:
        raise ScreenshotLimitError(
            "screenshot file {} bytes exceeds {} byte limit".format(
                byte_size, limits.max_bytes))
    if len(data) < MIN_PNG_BYTES or byte_size < MIN_PNG_BYTES:
        raise ScreenshotLimitError("truncated PNG: file too small")
    if data[:8] != PNG_SIGNATURE:
        raise ScreenshotLimitError("invalid PNG signature")
    if len(data) < PNG_HEADER_BYTES:
        raise ScreenshotLimitError("truncated PNG: incomplete image header")
    length, kind = struct.unpack(">I4s", data[8:16])
    if kind != b"IHDR" or length != _IHDR_LENGTH:
        raise ScreenshotLimitError("missing PNG image header")
    width, height = struct.unpack(">II", data[16:24])
    if width == 0 or height == 0:
        raise ScreenshotLimitError("invalid PNG dimensions")
    if width > limits.max_width:
        raise ScreenshotLimitError(
            "PNG width {} exceeds {} pixel limit".format(width, limits.max_width))
    if height > limits.max_height:
        raise ScreenshotLimitError(
            "PNG height {} exceeds {} pixel limit".format(
                height, limits.max_height))
    return ScreenshotInfo(width, height, byte_size)


def _has_symlink_component(path: Path) -> bool:
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        if current.is_symlink():
            return True
    return False


def check_limits(
    path: object,
    limits: Optional[ScreenshotLimits] = None,
) -> ScreenshotInfo:
    """Return ``ScreenshotInfo`` for a PNG that passes bounded pre-flight.

    This is the I/O boundary. The path must be absolute and free of symlink
    components; the file must be a regular file within the byte limit. Only
    the 33 leading bytes are read, and the descriptor is always closed.
    """
    limits = DEFAULT_LIMITS if limits is None else _require_limits(limits)
    if not isinstance(path, (str, Path)):
        raise ScreenshotLimitError("screenshot path must be a str or Path")
    path = Path(path)
    if not path.is_absolute():
        raise ScreenshotLimitError("absolute screenshot path required")
    if _has_symlink_component(path):
        raise ScreenshotLimitError("screenshot path contains a symlink")
    # O_BINARY avoids CR/LF translation on Windows; absent on Linux (no-op).
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise ScreenshotLimitError("screenshot missing or unsafe") from exc
    try:
        file_stat = os.fstat(descriptor)
        if not stat.S_ISREG(file_stat.st_mode):
            raise ScreenshotLimitError("screenshot is not a regular file")
        byte_size = file_stat.st_size
        if byte_size > limits.max_bytes:
            raise ScreenshotLimitError(
                "screenshot file {} bytes exceeds {} byte limit".format(
                    byte_size, limits.max_bytes))
        if byte_size < MIN_PNG_BYTES:
            raise ScreenshotLimitError("truncated PNG: file too small")
        data = _read_exact(descriptor, PNG_HEADER_BYTES)
    finally:
        os.close(descriptor)
    return inspect_header(data, byte_size=byte_size, limits=limits)


def _read_exact(descriptor: int, count: int) -> bytes:
    """Read at most ``count`` bytes from a descriptor; never more."""
    parts = []
    remaining = count
    while remaining:
        chunk = os.read(descriptor, remaining)
        if not chunk:
            break
        parts.append(chunk)
        remaining -= len(chunk)
    return b"".join(parts)


def guard(
    path: object,
    inspector: object,
    limits: Optional[ScreenshotLimits] = None,
):
    """Pre-flight ``path``, then call ``inspector(path)`` only when safe.

    Composes this bounded gate with an existing full validator supplied by the
    caller. Returns ``(inspector_result, ScreenshotInfo)``. The inspector is
    never called when the pre-flight rejects the file, and this module makes no
    claim about what the inspector checks.
    """
    info = check_limits(path, limits)
    if not callable(inspector):
        raise ScreenshotLimitError("inspector must be callable")
    return inspector(path), info
