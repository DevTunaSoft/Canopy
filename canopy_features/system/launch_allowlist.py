"""The Classic launch allowlist, read once from the compiled table.

``prototype/classic/SystemAppLauncher.cpp`` is the authority: eight dock
labels, a closed list of desktop ids each. Every Python module that has to
answer "which program is this tile" or "which tile is this window" needs that
same data, and until now each one carried its own hand copy. The copies went
stale: Elisa (``#1163``) and the Thunderbird snap id (``#1110``) were added to
the C++ and to no mirror, so the dock could launch a window the shell then
refused to attribute.

This module parses the table instead of restating it. A mirror imports
:data:`TABLE` (or one of the derived views) and therefore cannot disagree with
the C++; if the parse does not find what it expects it raises
:class:`AllowlistError` rather than falling back to a literal, because a silent
fallback is exactly the drift this module exists to prevent.

What the parse covers, and what it does not
-------------------------------------------

It reads the ``candidatesFor()`` literal table only: labels, ids, and their
order. It does not read the decision order in ``refusalFor()`` / ``launch()``
-- opt-in first, then the free-desktop probe, first installed id wins -- which
stays in the compiled shell and in the tests that model it. Comments are
stripped before parsing so an id quoted in prose (the table documents each
addition with the measurement that justified it) can never be read as a
candidate.

The shapes a mirror needs are *derived*, never listed again:

* :func:`ids_for` -- the exact ids for one label, in the table's order. This is
  what a launch-boundary mirror wants.
* :func:`owner_tiles` -- ``(desktop id, label)`` pairs for window attribution.
  An id the table gives to two labels (``org.gnome.Evolution.desktop`` is both
  Mail and Calendar) is excluded: ambiguity fails closed, it never guesses.
* :func:`class_tokens` / :func:`executable_tokens` -- the ``WM_CLASS`` and
  executable-basename candidates a desktop id implies, for the module that
  keys on those instead of on ids.

The token transforms are the reverse-DNS convention the desktop stack actually
uses: the whole stem (``org.gnome.Nautilus``) and its last component
(``nautilus``), plus both halves of a snap id (``firefox_firefox`` ->
``firefox``). Packaging names that no id can imply -- Firefox's ``Navigator``
class, Debian's ``chromium-browser`` -- are *not* invented here; each mirror
that needs one declares it as an explicit alias with the measurement behind it,
and says so.

Bounds
------

One file read of at most :data:`MAX_SOURCE_BYTES`, once per process, at import.
No network, no subprocess, no clock, no randomness, no Qt.
"""
from __future__ import annotations

import re
from pathlib import Path
from types import MappingProxyType
from typing import Dict, Mapping, Optional, Tuple

__all__ = [
    "ALLOWLIST",
    "AMBIGUOUS_IDS",
    "AllowlistError",
    "CAPABILITY_PROGRAMS",
    "CAPABILITY_SHIMS",
    "CAPABILITY_SOURCES",
    "DESKTOP_IDS",
    "LABELS",
    "SOURCE_RELPATH",
    "SUFFIX",
    "TABLE",
    "capability_programs_for",
    "class_tokens",
    "executable_tokens",
    "ids_for",
    "labels_for",
    "load_capability_programs",
    "load_table",
    "owner_tiles",
    "parse_capability_programs",
    "parse_table",
    "stem",
]

SUFFIX = ".desktop"
SOURCE_RELPATH = "prototype/classic/SystemAppLauncher.cpp"

# The table is ~250 lines; a megabyte is a generous ceiling that still bounds
# the read if the path is ever pointed somewhere else.
MAX_SOURCE_BYTES = 1 << 20

_LABEL_BLOCK = re.compile(
    r'\{\s*QStringLiteral\("([A-Za-z]+)"\),\s*\{(.*?)\}\}', re.S)
_ID_LITERAL = re.compile(r'QStringLiteral\("([^"]+\.desktop)"\)')
_LINE_COMMENT = re.compile(r"//[^\n]*")


class AllowlistError(ValueError):
    """The compiled table could not be read, or did not parse completely."""


def strip_comments(source: str) -> str:
    """Drop ``//`` comments; the table documents itself in prose."""
    return _LINE_COMMENT.sub("", source)


def parse_table(source: str) -> Dict[str, Tuple[str, ...]]:
    """``{label: (desktop id, ...)}`` in source order, or raise.

    Fails closed on three things: no labels at all, a label with no id, and --
    the subtle one -- ids left over outside a parsed label block, which would
    mean the block pattern no longer matches the file and every mirror check
    downstream would be vacuous.
    """
    if type(source) is not str:
        raise AllowlistError("table source must be text")
    text = strip_comments(source)
    table: Dict[str, Tuple[str, ...]] = {}
    for label, block in _LABEL_BLOCK.findall(text):
        ids = _ID_LITERAL.findall(block)
        if not ids:
            raise AllowlistError("label %r parsed with no desktop id" % (label,))
        if label in table:
            raise AllowlistError("label %r appears twice" % (label,))
        if len(ids) != len(set(ids)):
            raise AllowlistError("label %r repeats a desktop id" % (label,))
        table[label] = tuple(ids)
    if not table:
        raise AllowlistError("no allowlist label block found in the source")
    parsed = sum(len(ids) for ids in table.values())
    present = len(_ID_LITERAL.findall(text))
    if parsed != present:
        raise AllowlistError(
            "parsed %d of %d desktop ids; the table shape changed"
            % (parsed, present))
    return table


def _bounded_read(path: Path) -> str:
    if not isinstance(path, Path):
        raise AllowlistError("table path must be a pathlib.Path")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise AllowlistError("cannot stat the allowlist source: %s" % (path,)) from exc
    if not 0 < size <= MAX_SOURCE_BYTES:
        raise AllowlistError(
            "allowlist source is %d bytes (bound %d): %s"
            % (size, MAX_SOURCE_BYTES, path))
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise AllowlistError("cannot read the allowlist source: %s" % (path,)) from exc


def default_source_path() -> Path:
    """The authority in this checkout: ``<repo>/prototype/classic/...``."""
    return Path(__file__).resolve().parents[2] / SOURCE_RELPATH


def load_table(path: Optional[Path] = None) -> Mapping[str, Tuple[str, ...]]:
    """Parse the table from ``path`` (default: this checkout's C++ source)."""
    table = parse_table(_bounded_read(default_source_path() if path is None else path))
    return MappingProxyType(table)


TABLE: Mapping[str, Tuple[str, ...]] = load_table()
LABELS: Tuple[str, ...] = tuple(TABLE)
DESKTOP_IDS: Tuple[str, ...] = tuple(
    dict.fromkeys(desktop_id for ids in TABLE.values() for desktop_id in ids))


def labels_for(desktop_id: str) -> Tuple[str, ...]:
    """Every label that lists ``desktop_id``, in table order (empty if none)."""
    if type(desktop_id) is not str:
        return ()
    return tuple(label for label, ids in TABLE.items() if desktop_id in ids)


def ids_for(label: str) -> Tuple[str, ...]:
    """The exact candidate list for one dock label (empty if the label is unknown)."""
    if type(label) is not str:
        return ()
    return TABLE.get(label, ())


#: Ids the table gives to more than one label. Ambiguous, so never attributed.
AMBIGUOUS_IDS = frozenset(
    desktop_id for desktop_id in DESKTOP_IDS if len(labels_for(desktop_id)) > 1)


def owner_tiles() -> Tuple[Tuple[str, str], ...]:
    """``(desktop id, label)`` for the window-attribution allowlist.

    Source order, one entry per unambiguous id. This is the whole derivation
    for a mirror that maps a focused window's desktop id to a dock tile.
    """
    return tuple(
        (desktop_id, label)
        for label, ids in TABLE.items()
        for desktop_id in ids
        if desktop_id not in AMBIGUOUS_IDS)


#: The attribution allowlist as data, so a mirror only names it.
ALLOWLIST: Tuple[Tuple[str, str], ...] = owner_tiles()


def stem(desktop_id: str) -> str:
    """``org.gnome.Nautilus.desktop`` -> ``org.gnome.nautilus`` (lowercased)."""
    text = desktop_id[: -len(SUFFIX)] if desktop_id.endswith(SUFFIX) else desktop_id
    return text.lower()


def class_tokens(desktop_id: str) -> Tuple[str, ...]:
    """``WM_CLASS`` class candidates a desktop id implies, most specific first.

    The whole reverse-DNS stem, its last component, and both halves of a snap id
    (``firefox_firefox`` -> ``firefox``). Nothing is invented: a name that no id
    can imply belongs to the caller as a declared alias.
    """
    if type(desktop_id) is not str or not desktop_id:
        return ()
    base = stem(desktop_id)
    tokens = [base]
    tail = base.rsplit(".", 1)[-1]
    if tail != base:
        tokens.append(tail)
    if "_" in base:
        tokens.extend(part for part in base.split("_") if part)
    return tuple(dict.fromkeys(tokens))


def executable_tokens(desktop_id: str) -> Tuple[str, ...]:
    """Executable basenames a desktop id implies, most specific first.

    Only the last dot component and the snap halves: ``org.mozilla.firefox``
    names the binary ``firefox``, not ``org.mozilla.firefox``.
    """
    if type(desktop_id) is not str or not desktop_id:
        return ()
    tail = stem(desktop_id).rsplit(".", 1)[-1]
    tokens = [tail]
    if "_" in tail:
        tokens.extend(part for part in tail.split("_") if part)
    return tuple(dict.fromkeys(tokens))


# ---------------------------------------------------------------------------
# Capability backends: programs a tile may start with no desktop id at all
# ---------------------------------------------------------------------------
# When no desktop entry resolves, the Files and Terminal tiles can still start a
# real program from a closed table in ``FileManagerBackend.cpp`` and
# ``TerminalBackend.cpp``. That launch has no desktop id, so the window it opens
# can only be recognised by its executable basename or its WM_CLASS -- and those
# tables live in ``main.cpp``. Parsing the backends here keeps the launch set and
# the attribution set from drifting: a program a tile can start but the dock
# cannot recognise is a tile that starts a second copy instead of raising the
# window it already opened (measured: ``dolphin``, the first Files candidate).
CAPABILITY_SOURCES = MappingProxyType({
    "Files": "prototype/classic/FileManagerBackend.cpp",
    "Terminal": "prototype/classic/TerminalBackend.cpp",
})

# Programs that are launcher shims, not the window's owner. ``xdg-open`` execs
# the session's handler, and ``/proc/<pid>/exe`` of the resulting window names
# that handler; ``x-terminal-emulator`` is a Debian alternatives symlink whose
# target is what the kernel reports. Neither name can appear as a live window's
# executable, so neither is a token.
CAPABILITY_SHIMS = frozenset(("xdg-open", "x-terminal-emulator"))

_CANDIDATE_BLOCK = re.compile(r"candidates\(\)\s*\{(.*?)\n\}", re.S)
_CANDIDATE_ENTRY = re.compile(r"\{([^{}]*)\}")
_PROGRAM_LITERAL = re.compile(r'QStringLiteral\("([^"]+)"\)')


def parse_capability_programs(source: str) -> Tuple[str, ...]:
    """Programs one capability backend's ``candidates()`` table may start.

    The first string literal of each ``{...}`` entry is the program name (the
    later ones are display labels). Fails closed on a shape it cannot read: an
    empty table would silently make every capability launch unattributable.
    """
    if type(source) is not str:
        raise AllowlistError("capability table source must be text")
    block = _CANDIDATE_BLOCK.search(strip_comments(source))
    if block is None:
        raise AllowlistError("no candidates() table found in the backend")
    programs = []
    for entry in _CANDIDATE_ENTRY.findall(block.group(1)):
        literal = _PROGRAM_LITERAL.search(entry)
        if literal:
            programs.append(literal.group(1))
    if not programs:
        raise AllowlistError("backend candidates() table parsed with no program")
    return tuple(dict.fromkeys(programs))


def load_capability_programs() -> Mapping[str, Tuple[str, ...]]:
    """``{label: (program, ...)}`` for the backends that have one, from source."""
    root = Path(__file__).resolve().parents[2]
    table = {}
    for label, relative in CAPABILITY_SOURCES.items():
        table[label] = parse_capability_programs(_bounded_read(root / relative))
    return MappingProxyType(table)


#: Programs each capability backend may start, excluding the launcher shims.
CAPABILITY_PROGRAMS: Mapping[str, Tuple[str, ...]] = MappingProxyType({
    label: tuple(program for program in programs
                 if program not in CAPABILITY_SHIMS)
    for label, programs in load_capability_programs().items()})


def capability_programs_for(label: str) -> Tuple[str, ...]:
    """Programs one tile's capability backend may start (empty for other tiles)."""
    if type(label) is not str:
        return ()
    return CAPABILITY_PROGRAMS.get(label, ())
