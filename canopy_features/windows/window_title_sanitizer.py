"""Bounded, display-safe labels derived from untrusted window titles.

Pure text transformation: one caller-supplied title string in, one bounded
label out. Control characters, bidi overrides/isolates, lone surrogate halves
and C1 controls are removed; runs of whitespace collapse to one ASCII space.

It does not read window titles, talk to X11 or Wayland, render text, measure
glyphs, keep history, log the raw title or guarantee that two different titles
produce different labels. A label is lossy on purpose: it is a display hint,
not an identifier, and it proves nothing about the window it came from.
"""
from __future__ import annotations

MAX_LABEL_CHARS = 64
MAX_TITLE_CHARS = 4096
FALLBACK_LABEL = "Untitled window"

# ASCII whitespace controls become word separators. Every other C0 control,
# DEL/C1, lone surrogate half and bidi override/isolate is unsafe in a label.
_ASCII_WHITESPACE = frozenset((0x09, 0x0A, 0x0B, 0x0C, 0x0D))


class WindowTitleError(ValueError):
    """The title is not a bounded string and cannot be sanitized."""


def _unsafe(codepoint: int) -> bool:
    return (
        (codepoint < 0x20 and codepoint not in _ASCII_WHITESPACE)
        or 0x7F <= codepoint <= 0x9F
        or 0xD800 <= codepoint <= 0xDFFF
        or 0x202A <= codepoint <= 0x202E
        or 0x2066 <= codepoint <= 0x2069
    )


def sanitize_window_title_label(title: str) -> str:
    """Return a short, safe UI label for an external window title.

    ``title`` must be an exact ``str`` of at most ``MAX_TITLE_CHARS``
    characters; anything else raises :class:`WindowTitleError` rather than
    being coerced, so a caller cannot pass bytes or ``None`` and receive a
    plausible-looking label. Hostile code points are dropped, never escaped.

    The result is never empty and never longer than ``MAX_LABEL_CHARS``:
    empty, whitespace-only or fully sanitized-away input yields
    ``FALLBACK_LABEL``. Output length is bounded independently of input size.
    """
    if type(title) is not str:
        raise WindowTitleError("title must be a string")
    if len(title) > MAX_TITLE_CHARS:
        raise WindowTitleError("title exceeds the character bound")

    chars = []
    space_pending = False
    for char in title:
        codepoint = ord(char)
        if _unsafe(codepoint):
            continue
        if char.isspace():
            if chars:
                space_pending = True
            continue
        if space_pending:
            chars.append(" ")
            space_pending = False
        chars.append(char)
        if len(chars) >= MAX_LABEL_CHARS:
            break
    return "".join(chars) or FALLBACK_LABEL
