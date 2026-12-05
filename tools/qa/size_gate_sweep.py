#!/usr/bin/env python3
"""Find size gates that refuse a file whose bytes would have been fine.

Two shipped defects were the same mistake twice:

* ``readBounded`` compared ``st_size`` to a byte limit and refused a five-byte
  ``Full\\n`` from sysfs because the metadata claimed 4096 bytes (#995).
* the owner-icon loader refused an existing, correctly hashed PNG with
  "missing or unsafe" because a pre-read ``QFileInfo::size()`` gate said the
  file was too big while the following ``readAll()`` was never bounded (#997).

The common shape is *a metadata number used as if it described content*.  This
tool locates every comparison of a size expression to a limit in Python, C++ and
Rust, then classifies what the comparison actually protects.

Classes
-------
``real_bound``
    The compared value is content already in hand (``len(bytes)``), or the gate
    is followed by a read that is independently capped at or below the gate.
    The number describes bytes, not a claim about bytes.
``refusal_before_unbounded_read``
    The gate is the *only* thing standing between the caller and an unbounded
    read (``readAll()``, ``read_bytes()``, ``fs::read``).  An overstated
    ``st_size`` refuses a working file; an understated one is read forever.
    This is the #997 shape.
``refusal_before_bounded_read``
    Milder #997: the following read has its own byte cap, so memory is safe,
    but the metadata gate still refuses content that would have been accepted.
``display_decision``
    The number is compared only to present it (a report, a clamp, a note), or
    the branch records it rather than refusing.
``wrong_blame_message``
    The refusal is caused by size but its message reports absence, unsafety,
    corruption or modification.  A user is told the file is missing when it is
    merely larger than the gate claims to allow.

Precedence when a finding is several shapes at once: unbounded read, then
bounded read, then wrong-blame message, then display, then real bound.
``message_blames_wrong_thing`` stays set as a flag on the primary class.

Usage
-----
    python tools/qa/size_gate_sweep.py                  # human table
    python tools/qa/size_gate_sweep.py --format json
    python tools/qa/size_gate_sweep.py --root . --paths canopy_features prototype rust tools
    python tools/qa/size_gate_sweep.py --check           # exit 1 on worst shapes

Read-only: the tool never opens a file it finds, only reads the source text.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------
# Classes and ranking
# --------------------------------------------------------------------------

REAL_BOUND = "real_bound"
UNBOUNDED = "refusal_before_unbounded_read"
BOUNDED = "refusal_before_bounded_read"
DISPLAY = "display_decision"
WRONG_BLAME = "wrong_blame_message"

CLASS_ORDER = (UNBOUNDED, BOUNDED, WRONG_BLAME, DISPLAY, REAL_BOUND)

# Lower rank is worse: a refusal that hides a working feature, silently.
RANK_BY_CLASS = {
    UNBOUNDED: 1,
    WRONG_BLAME: 3,
    BOUNDED: 4,
    DISPLAY: 5,
    REAL_BOUND: 6,
}

DEFAULT_PATHS = ("canopy_features", "prototype", "rust", "tools")
DEFAULT_EXCLUDES = (
    "tests/",
    "scratch/",
    "build/",
    "vendor/",
    "node_modules/",
    "/.git/",
    "third_party/",
)
SOURCE_SUFFIXES = {".py", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".hh", ".rs"}

# How far past a gate to look for the read it protects.  Sixty lines covers the
# longest refusal block in this tree with room to spare; ``confidence`` records
# when the read was found late or not at all.
READ_WINDOW = 60

# --------------------------------------------------------------------------
# Language handling
# --------------------------------------------------------------------------


def language_for(suffix: str) -> Optional[str]:
    suffix = suffix.lower()
    if suffix == ".py":
        return "python"
    if suffix == ".rs":
        return "rust"
    if suffix in (".cpp", ".cc", ".cxx", ".h", ".hpp", ".hh"):
        return "cpp"
    return None


_DOCSTYLE = {
    "python": ("#",),
    "cpp": ("//", "/*"),
    "rust": ("//", "/*"),
}


def mask_source(lines: Sequence[str], language: str) -> List[str]:
    """Blank comments and string bodies while preserving line length.

    A candidate only counts when its operator is visible in the code.  This is
    what keeps ``# never consult st_size`` and ``//! st_size is wrong`` from
    being reported, while leaving the literal message text available to the
    message classifier (which re-reads the *raw* line).
    """
    masked: List[str] = []
    block_comment = False
    doc_quote: Optional[str] = None

    for line in lines:
        out = list(line)
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]
            pair = line[i:i + 2]
            triple = line[i:i + 3]

            if doc_quote is not None:
                if triple == doc_quote:
                    out[i:i + 3] = [" "] * 3
                    i += 3
                    doc_quote = None
                    continue
                out[i] = " "
                i += 1
                continue
            if block_comment:
                if pair == "*/":
                    out[i:i + 2] = [" ", " "]
                    i += 2
                    block_comment = False
                    continue
                out[i] = " "
                i += 1
                continue

            if language == "python" and triple in ('"""', "'''"):
                out[i:i + 3] = [" "] * 3
                i += 3
                doc_quote = triple
                continue
            if ch == "#" and language == "python":
                for j in range(i, n):
                    out[j] = " "
                break
            if pair == "//" and language != "python":
                # Covers //, /// and //! uniformly.
                for j in range(i, n):
                    out[j] = " "
                break
            if pair == "/*" and language != "python":
                out[i:i + 2] = [" ", " "]
                i += 2
                block_comment = True
                continue
            if ch in ('"', "'"):
                # A C++/Rust digit separator (5'000'000) is not a string.
                digit_sep = (
                    language != "python"
                    and ch == "'"
                    and i > 0
                    and line[i - 1].isdigit()
                    and i + 1 < n
                    and line[i + 1].isdigit()
                )
                if digit_sep:
                    i += 1
                    continue
                quote = ch
                # Raw/triple prefixes are close enough for a source scanner.
                out[i] = " "
                i += 1
                while i < n:
                    if line[i] == "\\" and quote != "`":
                        out[i] = " "
                        if i + 1 < n:
                            out[i + 1] = " "
                        i += 2
                        continue
                    if line[i] == quote:
                        out[i] = " "
                        i += 1
                        break
                    out[i] = " "
                    i += 1
                continue
            i += 1
        masked.append("".join(out))
    return masked


# --------------------------------------------------------------------------
# Per-language size expressions
# --------------------------------------------------------------------------

_METADATA_PY = re.compile(
    r"\b(?:[\w.]+(?:\([^()]*\))?\.st_size|os\.path\.getsize\([^()]*\))"
)
_METADATA_CPP = re.compile(r"\b([A-Za-z_]\w*)\.size\(\)")
_METADATA_RUST = re.compile(
    r"\b(?:[\w.]+\.len\(\)|[\w.]+\.st_size\b|file_size\()"
)

_ASSIGNED_CONTENT_PY = re.compile(
    r"\b(\w+)\s*(?::[^=]+)?=\s*[^\n]*?"
    r"(?:read_bytes\(|read_text\(|\.read\(|os\.read\(|read1\(|readline\()"
)
_ASSIGNED_CONTENT_CPP = re.compile(r"\bQByteArray\s*(?:const\s*)?[&*]*\s*(\w+)")
_ASSIGNED_METADATA_CPP = re.compile(r"\bQFileInfo\s+(\w+)\b")
_ASSIGNED_FILE_CPP = re.compile(r"\bQFile\s+(\w+)\b")
_ASSIGNED_METADATA_RUST = re.compile(
    r"\blet\s+(\w+)\s*=\s*[^;]*?(?:fs::metadata|symlink_metadata|\.metadata\()"
)

# Local aliases for a metadata size: ``size = path.stat().st_size`` and friends.
_LOCAL_SIZE = {
    "python": re.compile(
        r"^\s*(\w+)\s*=\s*(?:[\w.\[\]]+(?:\([^()]*\))?\.st_size"
        r"|os\.path\.getsize\([^()]*\))\s*$"
    ),
    "cpp": re.compile(
        r"\b(?:qint64|quint64|const\s+qint64|auto|const\s+auto)\s+(\w+)\s*=\s*"
        r"([\w.\[\]]+)\.size\(\)\s*;"
    ),
    "rust": re.compile(
        r"\blet\s+(\w+)\s*=\s*([\w.]+)\.(?:len|st_size)\(\)\s*;"
    ),
}

# How far a declaration stays usable.  Long enough for any function in this
# tree, short enough that a reused local name in another function is not
# mistaken for the same file handle.
DECLARATION_REACH = 600


def _declared(lines: Sequence[str], pattern: re.Pattern) -> dict:
    """Map declared name -> every line index where it is declared."""
    found: dict = {}
    for index, line in enumerate(lines):
        for match in pattern.finditer(line):
            found.setdefault(match.group(1), []).append(index)
    return found


def _collect_size_locals(
    masked: Sequence[str], language: str, file_vars: dict
) -> dict:
    """Map local name -> every line where it was assigned a *metadata* size.

    In C++ a local fed from ``QByteArray::size()`` is content, not metadata, so
    the receiver must be a known ``QFile``/``QFileInfo``.
    """
    pattern = _LOCAL_SIZE[language]
    found: dict = {}
    for index, line in enumerate(masked):
        for match in pattern.finditer(line):
            name = match.group(1)
            if language == "cpp":
                receiver = match.group(2).split(".")[-1]
                if not _near(file_vars, receiver, index):
                    continue
            found.setdefault(name, []).append(index)
    return found


def _visible(mapping: dict, name: str, line_index: int) -> bool:
    return any(
        declared < line_index and line_index - declared <= DECLARATION_REACH
        for declared in mapping.get(name, ())
    )


def _near(mapping: dict, name: str, line_index: int) -> bool:
    """Declaration either before or after: a file handle is often opened after
    the gate that justifies the read (``if size > limit: return`` then
    ``QFile file(path)``)."""
    return any(
        abs(declared - line_index) <= DECLARATION_REACH
        for declared in mapping.get(name, ())
    )


def _size_expressions(
    masked_line: str,
    language: str,
    file_vars: dict,
    content_vars: dict,
    size_locals: Optional[dict] = None,
    line_index: int = -1,
) -> List[Tuple[str, str]]:
    """Return (expression_text, kind) for each size expression on a line."""
    found: List[Tuple[str, str]] = []
    size_locals = size_locals or {}

    if language == "python":
        for match in _METADATA_PY.finditer(masked_line):
            found.append((match.group(0), "metadata"))
        for match in re.finditer(r"\blen\(\s*(\w+)\s*\)", masked_line):
            name = match.group(1)
            kind = "content" if _visible(content_vars, name, line_index) else "pathlen"
            found.append((match.group(0), kind))
    elif language == "cpp":
        for match in _METADATA_CPP.finditer(masked_line):
            name = match.group(1)
            if _visible(file_vars, name, line_index):
                found.append((match.group(0), "metadata"))
            elif _visible(content_vars, name, line_index):
                found.append((match.group(0), "content"))
        for match in re.finditer(r"\bQFileInfo\([^()]*\)\.size\(\)", masked_line):
            found.append((match.group(0), "metadata"))
    else:
        for match in _METADATA_RUST.finditer(masked_line):
            text = match.group(0)
            if text.endswith(".len()"):
                base = text.split(".len()")[0]
                if _visible(content_vars, base, line_index):
                    found.append((text, "content"))
                elif _visible(file_vars, base, line_index):
                    found.append((text, "metadata"))
                else:
                    # ``value.len()`` on a slice/String is content in hand, not
                    # a claim about a file on disk.
                    found.append((text, "content"))
                continue
            found.append((text, "metadata"))

    for name in size_locals:
        if _visible(size_locals, name, line_index) and re.search(
            r"\b%s\b" % re.escape(name), masked_line
        ):
            found.append((name, "metadata"))
    return found


_COMPARISON = re.compile(r"(<=|>=|==|!=|<|>)")


def _rhs_token(fragment: str, take_last: bool = False) -> str:
    """Extract the limit token adjacent to the comparison operator."""
    text = fragment.strip()
    text = re.sub(r"[(]", " ", text) if take_last else re.sub(r"^(?:\(|not\s+|!)", "", text)
    tokens = re.findall(r"[A-Za-z_][\w:.]*|\d[\d_']*", text)
    if not tokens:
        return ""
    token = tokens[-1] if take_last else tokens[0]
    return token.rstrip(":;,{")


def _size_in(fragment: str, sizes: Sequence[Tuple[str, str]]):
    for text, kind in sizes:
        if not text:
            continue
        if re.fullmatch(r"\w+", text):
            # A bare local name matches a standalone use of that name.  It must
            # not match the tail of ``fileName.size()`` or ``data->size()``.
            if re.search(r"(?<![\w.>])%s\b(?!\s*[.\w])" % re.escape(text), fragment):
                return text, kind
            continue
        if text in fragment:
            return text, kind
    return None


def _resolve_comparisons(
    masked_line: str, sizes: Sequence[Tuple[str, str]]
) -> List[Tuple[str, str, str, str, str]]:
    """Return (op, size_text, limit, kind, display) for each size comparison."""
    # ``->`` and shift operators are not comparisons; without this,
    # ``data->size()`` splits at the arrow and invents a comparison against a
    # local named ``size``.
    normalised = (
        masked_line.replace("->", "..").replace("<<", "  ").replace(">>", "  ")
    )
    parts = _COMPARISON.split(normalised)
    if len(parts) < 3:
        return []
    operands = [parts[0]]
    ops: List[str] = []
    for index in range(1, len(parts), 2):
        ops.append(parts[index])
        operands.append(parts[index + 1])

    results: List[Tuple[str, str, str, str, str]] = []
    for index, op in enumerate(ops):
        left, right = operands[index], operands[index + 1]
        left_size = _size_in(left, sizes)
        right_size = _size_in(right, sizes)
        if left_size and not right_size:
            limit = _rhs_token(right)
            if limit:
                display = "%s %s %s" % (left_size[0], op, limit)
                results.append((op, left_size[0], limit, left_size[1], display))
        elif right_size and not left_size:
            limit = _rhs_token(left, take_last=True)
            if limit:
                display = "%s %s %s" % (limit, op, right_size[0])
                results.append((op, right_size[0], limit, right_size[1], display))
    return results


# --------------------------------------------------------------------------
# Read detection
# --------------------------------------------------------------------------

_READ_CALLS = (
    (re.compile(r"(\w+)\.readAll\(\s*\)"), "readAll", "unbounded"),
    (re.compile(r"(\w+)\.read_bytes\(\s*(?:[^)]*)\)"), "read_bytes", "unbounded"),
    (re.compile(r"(\w+)\.read_text\(\s*(?:[^)]*)\)"), "read_text", "unbounded"),
    (re.compile(r"\bfs::read\(\s*"), "fs::read", "unbounded"),
    (re.compile(r"(\w+)\.read_to_end\(\s*"), "read_to_end", "unbounded"),
    (re.compile(r"\bfile_digest\(\s*"), "file_digest", "streaming"),
    (re.compile(r"(\w+)\.read_to_string\(\s*"), "read_to_string", "unbounded"),
)
_READ_N = re.compile(r"(\w+)\.read\(\s*([^)]*)\)")
_TAKE = re.compile(r"\.take\(\s*([^)]*)\)")
_RUNNING_TOTAL = re.compile(
    r"\b(total|size|seen|read)\s*\+=\s*len\("
)
_RUNNING_CHECK = re.compile(
    r"\bif\s+(?:total|size|seen|read)\s*>\s*[\w.]*(?:limit|LIMIT|MAX|max|cap|CAP)"
)
_CHUNKED = re.compile(
    r"(?:os\.read\(|\b\w+\.read\(\s*_?CHUNK|\b\w+\.read\(\s*READ_CHUNK)"
)
_PY_READ_RECEIVERS = {
    "handle", "stream", "fh", "file", "reader", "descriptor", "fd", "fp",
}


@dataclass
class ReadUse:
    line: int
    text: str
    kind: str  # bounded | unbounded | streaming | none


def _find_read(
    masked: Sequence[str],
    gate_line: int,
    limit: str,
    language: str = "python",
    file_vars: Optional[dict] = None,
) -> ReadUse:
    """Locate the first read the gate plausibly protects.

    For C++ only ``QFile`` variables count as byte reads: ``QImageReader::read``
    decodes pixels and is bounded by the decoder, not by the gate.
    """
    file_vars = file_vars or {}
    end = min(len(masked), gate_line + READ_WINDOW)
    for index in range(gate_line, end):
        text = masked[index]
        # Do not credit the gate with a read in the next function: a policy
        # check on one path is not a bound on another path's read.
        if index > gate_line:
            if language == "python" and re.match(r"(?:def|class)\s", text):
                break
            if language in ("cpp", "rust") and text.startswith("}"):
                break
        if _CHUNKED.search(text):
            window = masked[index:min(len(masked), index + 15)]
            if any(_RUNNING_TOTAL.search(line) for line in window):
                return ReadUse(index + 1, "read(chunk)+total", "bounded")
            return ReadUse(index + 1, "read(chunk)", "streaming")
        for pattern, name, kind in _READ_CALLS:
            match = pattern.search(text)
            if not match:
                continue
            receiver = match.group(1) if match.groups() else ""
            if language == "cpp" and receiver and not _near(
                file_vars, receiver, index
            ):
                continue
            if kind == "unbounded" and _TAKE.search(text):
                return ReadUse(index + 1, name, "bounded")
            return ReadUse(index + 1, name, kind)
        match = _READ_N.search(text)
        if match:
            receiver = match.group(1)
            if language == "cpp" and not _near(file_vars, receiver, index):
                continue
            if language == "python" and receiver not in _PY_READ_RECEIVERS:
                # ``zipfile.read(name)`` and ``dict.read`` are not file reads.
                continue
            argument = match.group(2).strip()
            if argument:
                return ReadUse(index + 1, "read(%s)" % argument, "bounded")
            return ReadUse(index + 1, "read()", "unbounded")
        if _CHUNKED.search(text):
            window = masked[index:min(len(masked), index + 15)]
            if any(_RUNNING_TOTAL.search(line) for line in window) and any(
                _RUNNING_CHECK.search(line) for line in window
            ):
                return ReadUse(index + 1, "read(chunk)+total", "bounded")
            if any(_RUNNING_TOTAL.search(line) for line in window):
                return ReadUse(index + 1, "read(chunk)+total", "bounded")
            return ReadUse(index + 1, "read(chunk)", "streaming")
    return ReadUse(0, "", "none")


# --------------------------------------------------------------------------
# Refusal message extraction and blame tokens
# --------------------------------------------------------------------------

_MESSAGE_PATTERNS = {
    "python": (
        re.compile(r"raise\s+[\w.]*Error\(\s*([\"'])(.*?)\1"),
        re.compile(r"raise\s+[\w.]*\(\s*([\"'])(.*?)\1"),
        re.compile(r"raise\s+[\w.]*\(\s*([A-Z][A-Z0-9_]{3,})\s*\)"),
        re.compile(r"([\"'])([^\"']*ossize[^\"']*|missing[^\"']*|unsafe[^\"']*)\1"),
        re.compile(r"([\"'])([A-Z][A-Z0-9_]{3,})\1"),
    ),
    "cpp": (
        re.compile(r"QStringLiteral\(\s*\"([^\"]*)\""),
        re.compile(r"\"([^\"]{4,})\""),
    ),
    "rust": (
        re.compile(r"Refusal::(\w+)"),
        re.compile(r"\"([^\"]{4,})\""),
    ),
}

_ABSENCE_TOKENS = {
    "missing", "absent", "unsafe", "unreadable", "corrupt", "invalid",
    "modified", "unmanaged", "unavailable", "mismatch", "notfound",
    "refused", "refusal", "blocked", "hostile", "escape", "outside",
}
_SIZE_TOKENS = {
    "size", "large", "oversize", "oversized", "bytes", "limit", "bound",
    "exceed", "exceeds", "exceeded", "big", "cap", "capacity",
}


def _tokens(text: str) -> set:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return set(re.findall(r"[a-zA-Z]+", text.lower()))


_LITERAL = re.compile(r"\"([^\"\\\n]{3,})\"|'([^'\\\n]{3,})'")
_ENUM_ONLY = re.compile(r"^\s*(?:[A-Z]\w+\.)?([A-Z][A-Z0-9_]{3,}),?\s*$")
_REFUSAL_LINE = re.compile(
    r"\braise\b|\bthrow\b|\*error\s*=|qCritical\(|qWarning\(|qFatal\("
    r"|\bRefused\b|\bRefusal::|\bFailure\(|_Failure\(|\breason\s*="
    r"|return\s+.*Error|return\s+\w+,\s*\""
)


def _extract_message(raw: Sequence[str], gate_line: int, language: str):
    """Find the text a user would see when this gate refuses.

    Structured forms (``raise X("...")``, ``QStringLiteral("...")``,
    ``Refusal::Token``) are tried first; then a literal on a refusal line, then
    a bare enum token.  Encoding names and mode flags are never mistaken for
    messages because only refusal lines contribute prose.
    """
    end = min(len(raw), gate_line + 9)
    for index in range(gate_line, end):
        for pattern in _MESSAGE_PATTERNS[language]:
            match = pattern.search(raw[index])
            if match:
                return match.groups()[-1].strip(), index + 1
    for index in range(gate_line, end):
        if not _REFUSAL_LINE.search(raw[index]):
            continue
        # The message is often the next line of a multi-line raise:
        #     raise _Refusal(InstallFailure.LOADER_REFUSED,
        #                    "pack file exceeds %d bytes: %s" % ...)
        for probe in range(index, min(end, index + 4)):
            match = _LITERAL.search(raw[probe])
            if match:
                return (match.group(1) or match.group(2)).strip(), probe + 1
    for index in range(gate_line, end):
        match = _ENUM_ONLY.search(raw[index])
        if match:
            return match.group(1), index + 1
    return "", 0


def _blame(message: str) -> Tuple[bool, bool]:
    """Return (blames_wrong_thing, conflates_size_with_absence)."""
    if not message:
        return False, False
    tokens = _tokens(message)
    absence = tokens & _ABSENCE_TOKENS
    size = tokens & _SIZE_TOKENS
    return (bool(absence) and not size), (bool(absence) and bool(size))


def _is_silent(raw: Sequence[str], gate_line: int, read_line: int) -> bool:
    end = min(len(raw), max(gate_line + 6, read_line or 0))
    for index in range(gate_line, end):
        line = raw[index]
        if re.search(r"\braise\b|\bthrow\b", line):
            return False
        if re.search(r"\*error\s*=", line):
            return False
        if re.search(r"qCritical\(|qWarning\(|qFatal\(", line):
            return False
        if re.search(r"return\s+Verdict::Refused|Refusal::\w+", line):
            return False
        if re.search(r"_?Failure\(|\bRefused\(", line):
            return False
        if re.search(r"return\s+\{\s*\"verdict\"", line):
            return False
        if re.search(r"return\s+(?:\w+,\s*)?\"", line):
            return False
    return True


# --------------------------------------------------------------------------
# Findings
# --------------------------------------------------------------------------


@dataclass
class Finding:
    path: str
    line: int
    language: str
    expression: str
    comparison: str
    limit: str
    classification: str
    message: str
    message_line: int
    read: str
    read_line: int
    silent: bool
    blames_wrong_thing: bool
    conflates: bool
    metadata_can_refuse_valid_file: bool
    confidence: str
    rank: int
    note: str = ""
    value_kind: str = "metadata"
    secondary: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _note_for(finding: Finding) -> str:
    if finding.classification == REAL_BOUND:
        return "value is content, or the read is independently capped"
    if finding.classification == UNBOUNDED:
        return "metadata is the only bound; read has no byte cap"
    if finding.classification == BOUNDED:
        return "read has its own cap; the metadata gate still refuses early"
    if finding.classification == WRONG_BLAME:
        return "size refusal reported as absence/unsafety/corruption"
    return "size shown or recorded, not used to refuse"


def classify(
    *,
    path: str,
    line: int,
    language: str,
    expression: str,
    comparison: str,
    limit: str,
    kind: str,
    read: ReadUse,
    message: str,
    message_line: int,
    silent: bool,
) -> Finding:
    blames, conflates = _blame(message)
    refuses = not silent

    if kind in ("content", "pathlen"):
        classification = REAL_BOUND
    elif read.kind == "none":
        if not refuses:
            classification = DISPLAY
        else:
            classification = WRONG_BLAME if blames else BOUNDED
    elif read.kind in ("unbounded", "streaming"):
        classification = UNBOUNDED
    else:
        classification = WRONG_BLAME if blames else BOUNDED

    rank = RANK_BY_CLASS[classification]
    if classification == UNBOUNDED and silent:
        rank = 0

    confidence = "high"
    if read.kind == "none":
        confidence = "medium"
    elif read.line - (line + 1) > 25:
        confidence = "low"
    if kind == "pathlen":
        confidence = "high"

    secondary = []
    if classification == UNBOUNDED and blames:
        secondary.append("message_blames_wrong_thing")
    if conflates:
        secondary.append("message_conflates_size_with_absence")
    if silent and classification in (UNBOUNDED, BOUNDED):
        secondary.append("silent_fallback")
    if kind == "metadata" and classification in (UNBOUNDED, BOUNDED, WRONG_BLAME):
        secondary.append("metadata_can_overstate")
    if language == "rust" and "metadata" in expression and classification in (
        UNBOUNDED,
        BOUNDED,
    ):
        secondary.append("stat_before_read")

    finding = Finding(
        path=path,
        line=line,
        language=language,
        expression=expression,
        comparison=comparison,
        limit=limit,
        classification=classification,
        message=message,
        message_line=message_line,
        read=read.text,
        read_line=read.line,
        silent=silent,
        blames_wrong_thing=blames,
        conflates=conflates,
        metadata_can_refuse_valid_file=kind == "metadata",
        confidence=confidence,
        rank=rank,
        secondary=secondary,
    )
    finding.note = _note_for(finding)
    return finding


# --------------------------------------------------------------------------
# Source scanning
# --------------------------------------------------------------------------


def scan_text(text: str, path: str = "<fragment>", language: Optional[str] = None) -> List[Finding]:
    """Scan one source text.  Public so tests can feed synthetic fragments."""
    if language is None:
        language = language_for(Path(path).suffix) or "python"
    lines = text.splitlines()
    masked = mask_source(lines, language)

    content_vars: dict = {}
    file_vars: dict = {}
    if language == "python":
        content_vars = _declared(masked, _ASSIGNED_CONTENT_PY)
    elif language == "cpp":
        file_vars = _declared(masked, _ASSIGNED_METADATA_CPP)
        file_vars.update(_declared(masked, _ASSIGNED_FILE_CPP))
        content_vars = _declared(masked, _ASSIGNED_CONTENT_CPP)
    else:
        file_vars = _declared(masked, _ASSIGNED_METADATA_RUST)

    findings: List[Finding] = []
    size_locals = _collect_size_locals(masked, language, file_vars)
    for index, line in enumerate(masked):
        sizes = _size_expressions(
            line, language, file_vars, content_vars, size_locals, index
        )
        if not sizes:
            continue
        for op, size_text, limit, kind, display in _resolve_comparisons(line, sizes):
            # ``st_size != size`` compares two metadata readings for identity;
            # it is not a limit and must not be reported as a gate.
            if op in ("==", "!=") and not re.fullmatch(r"[\d_']+", limit):
                continue
            read = _find_read(masked, index + 1, limit, language, file_vars)
            message, message_line = _extract_message(lines, index, language)
            silent = _is_silent(lines, index, read.line)
            finding = classify(
                path=path,
                line=index + 1,
                language=language,
                expression=size_text,
                comparison=display,
                limit=limit,
                kind=kind,
                read=read,
                message=message,
                message_line=message_line,
                silent=silent,
            )
            finding.value_kind = kind
            findings.append(finding)
    return findings


def iter_sources(root: Path, paths: Sequence[str], excludes: Sequence[str]) -> Iterable[Path]:
    for relative in paths:
        base = root / relative
        if base.is_file():
            yield base
            continue
        if not base.is_dir():
            continue
        for candidate in sorted(base.rglob("*")):
            if not candidate.is_file() or candidate.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            text = candidate.as_posix()
            if any(fragment in text for fragment in excludes):
                continue
            yield candidate


def scan_tree(
    root: Path,
    paths: Sequence[str] = DEFAULT_PATHS,
    excludes: Sequence[str] = DEFAULT_EXCLUDES,
) -> List[Finding]:
    findings: List[Finding] = []
    for source in iter_sources(root, paths, excludes):
        language = language_for(source.suffix)
        if language is None:
            continue
        try:
            text = source.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        findings.extend(
            scan_text(text, path=source.relative_to(root).as_posix(), language=language)
        )
    findings.sort(key=lambda item: (item.rank, item.path, item.line))
    return findings


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------


def summarize(findings: Sequence[Finding]) -> dict:
    counts = {name: 0 for name in CLASS_ORDER}
    for finding in findings:
        counts[finding.classification] += 1
    return {
        "total": len(findings),
        "by_class": counts,
        "by_language": {
            language: sum(1 for item in findings if item.language == language)
            for language in ("python", "cpp", "rust")
        },
        "by_value_kind": {
            kind: sum(1 for item in findings if item.value_kind == kind)
            for kind in ("metadata", "content", "pathlen")
        },
        "worst_rank": min((item.rank for item in findings), default=None),
    }


def format_table(
    findings: Sequence[Finding], summary: dict, show_all: bool = False
) -> str:
    out = []
    out.append("size gate sweep: %d comparisons" % summary["total"])
    out.append(
        "  "
        + "  ".join(
            "%s=%d" % (name, summary["by_class"][name]) for name in CLASS_ORDER
        )
    )
    out.append(
        "  values: "
        + "  ".join("%s=%d" % (k, v) for k, v in summary["by_value_kind"].items())
    )
    out.append(
        "  languages: "
        + "  ".join("%s=%d" % (k, v) for k, v in summary["by_language"].items())
    )
    out.append("")

    shown = [
        item
        for item in findings
        if show_all or item.classification != REAL_BOUND
    ]
    hidden = summary["by_class"][REAL_BOUND]
    if not shown:
        out.append("no gates refuse on metadata alone")
        if hidden and not show_all:
            out.append(
                "  + %d real_bound comparisons hidden; pass --all to list them"
                % hidden
            )
        return "\n".join(out)

    header = "rank  class                          file:line                        gate -> read"
    out.append(header)
    out.append("-" * len(header))
    for finding in shown:
        read = finding.read or "(no read)"
        out.append(
            "%4d  %-30s %-32s %s -> %s"
            % (
                finding.rank,
                finding.classification,
                "%s:%d" % (finding.path, finding.line),
                finding.comparison,
                read,
            )
        )
        if finding.message:
            out.append(
                "      message: %r%s"
                % (
                    finding.message,
                    "  [blames wrong thing]" if finding.blames_wrong_thing else "",
                )
            )
        if finding.secondary:
            out.append("      flags: " + ", ".join(finding.secondary))
    if not show_all and summary["by_class"][REAL_BOUND]:
        out.append("")
        out.append(
            "  + %d real_bound comparisons hidden; pass --all to list them"
            % summary["by_class"][REAL_BOUND]
        )
    return "\n".join(out)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument("--paths", nargs="*", default=list(DEFAULT_PATHS))
    parser.add_argument("--exclude", nargs="*", default=list(DEFAULT_EXCLUDES))
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--output", help="write the report to this path")
    parser.add_argument(
        "--all", action="store_true", help="also list real_bound comparisons"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 when any gate precedes an unbounded read",
    )
    args = parser.parse_args(argv)

    findings = scan_tree(Path(args.root), args.paths, args.exclude)
    summary = summarize(findings)

    if args.format == "json":
        payload = json.dumps(
            {"summary": summary, "findings": [item.as_dict() for item in findings]},
            indent=2,
            sort_keys=True,
        )
    else:
        payload = format_table(findings, summary, show_all=args.all)

    if args.output:
        Path(args.output).write_text(payload + "\n", encoding="utf-8")
    print(payload)

    if args.check:
        return 1 if summary["by_class"][UNBOUNDED] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
