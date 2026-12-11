#!/usr/bin/env python3
"""Bounded, symlink-safe JSON readers shared by the offline gates.

Six offline gates grew the same two readers by copy: one that decodes bounded
UTF-8 JSON text and one that reads it from an absolute, symlink-safe regular
file. Only four things ever differed between them -- the exception class each
gate raises, the fixed noun in its messages (``bundle``, ``comparison``,
``digest``, ``verification``), the ``MAX_*`` byte bound it enforces and the
validator it calls with the parsed document.

This module holds the one implementation of the checks those readers must never
disagree about:

* text or bytes only; UTF-8 encodable; non-empty and within the caller's bound;
* an absolute path with every component checked for a symlink, opened with
  ``O_NOFOLLOW`` and required to be a regular file;
* one ``OSError`` boundary around the whole descriptor path, because POSIX
  ``os.open()`` accepts a directory and only fails later at ``fdopen()`` or
  ``read()``, while Windows fails at ``os.open()``;
* a re-read bound of ``max_bytes + 1`` so an oversized file is refused without
  being read in full.

Everything that differs stays with the caller: the exception class, the noun,
the bound, the ``parse_constant`` hook and the function that validates the
parsed document. Every message is ``f"{noun} ..."`` plus a fixed phrase, so a
gate's output text is unchanged by moving here.

Nothing in this module measures, executes or launches anything; it imports no
clock, process, network or repository state, and it never echoes a caller value
into an error or a report.
"""
import json
import os
from pathlib import Path
import stat


def parse_json_text(text, *, error, noun, max_bytes, parse_constant):
    """Decode bounded UTF-8 JSON text into a parsed document.

    ``text`` must be ``bytes`` or a real ``str`` (a subclass is refused), the
    encoded form must be non-empty and no longer than ``max_bytes``, and
    ``parse_constant`` is the gate's hook that refuses a non-finite number.
    """
    if isinstance(text, bytes):
        data = text
    elif type(text) is str:
        try:
            data = text.encode("utf-8")
        except UnicodeError as exc:
            raise error(f"{noun} text cannot be encoded") from exc
    else:
        raise error(f"{noun} JSON must be text or bytes")
    if not data or len(data) > max_bytes:
        raise error(f"{noun} JSON is missing or oversized")
    try:
        return json.loads(data.decode("utf-8"), parse_constant=parse_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise error(f"{noun} JSON could not be parsed") from exc


def read_json_file(path, *, error, noun, max_bytes, decode):
    """Read a bounded, symlink-safe regular file and hand its bytes to ``decode``.

    ``decode`` is the gate's own text reader (its ``*_json`` function), so the
    file path and the in-memory path keep validating through the same entry
    point and stay distinguishable in a traceback and in any monkeypatched
    test seam.
    """
    p = Path(path)
    if not p.is_absolute():
        raise error(f"absolute {noun} path required")
    current = Path(p.anchor)
    for part in p.parts[1:]:
        current /= part
        if current.is_symlink():
            raise error(f"symlinked {noun} path rejected")
    try:
        fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise error(f"{noun} path is not a regular file")
            data = handle.read(max_bytes + 1)
    except OSError as exc:
        raise error(f"{noun} file missing or unsafe") from exc
    if not data or len(data) > max_bytes:
        raise error(f"{noun} JSON is missing or oversized")
    return decode(data)
