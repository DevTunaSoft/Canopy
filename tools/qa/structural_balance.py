#!/usr/bin/env python3
"""Millisecond structural check for QML and C++ source text.

A merge conflict resolved by keeping both sides can leave a file that still
parses far enough for the eye to accept it but has one brace too many or too
few.  The older ``tests/test_c100_overlay_registry_gate.py`` guard discovers
that only when a class is instantiated and only for the QML roots it already
knows about; the failure then arrives from CI as ``Main.qml: has an unbalanced
body`` five minutes later.  This tool answers the narrow question locally and
immediately: does each source document have balanced ``{}``, ``()`` and ``[]``
outside strings and comments?

What is checked
---------------
* every ``prototype/classic/**/*.qml``, ``*.cpp`` and ``*.h`` (the default
  root).  Shell files are deliberately excluded: shell is a different
  language, a brace check there would need a different lexer, and a gate that
  guesses produces false positives rather than confidence.
* brace, parenthesis and bracket balance after masking QML/JS strings
  (``"..."``, ``'...'``), template literals, line comments and block comments,
  and C++ ordinary strings, character literals, raw strings and comments.
* the first unbalanced position, with its line, column and the lines around
  it -- a location, not a verdict.
* duplicate ``id:`` values in one QML document (error), and an ``id:`` inside a
  ``delegate:`` or ``Component`` scope that reuses an outer id (warning, not a
  failure; QML itself treats that as a shadowing mistake, but a merge report
  should not block on it).

Known blind spots, stated so the gate cannot overclaim
------------------------------------------------------
* QML/JS regular-expression literals are not lexed.  A regex is treated as
  code, so a regex containing an unbalanced ``(``, ``[`` or ``{`` would be a
  false positive.  The current tree's only regex (the dock badge app-id
  matcher in ``Main.qml``) is balanced.  Treating ``/`` as division versus a
  regex start needs the previous token; this gate does not carry that state.
* C/C++ preprocessor conditionals are not evaluated.  Both arms of an
  ``#if``/``#else`` are counted, so a file whose two arms have different brace
  shapes could report an imbalance that no compiler would see.
* An unterminated string or raw string is masked to the end of the document.
  The resulting unclosed openers are still reported, but the message names the
  opener rather than the unterminated literal.
* ``id:`` is found only at the start of a statement (line start, after ``{``
  or after ``;``).  An ``id:`` in a JS object literal (``{ id: name }``) is
  indistinguishable from a QML id and would be counted.  Shadowing is only
  recognised across a ``delegate:``/``Component`` boundary; any other repeated
  id in one document fails.
* This is a text check.  It proves balanced delimiters, not valid QML or C++;
  it never starts Qt and never compiles anything.

Exit status: 0 clean or warnings only, 1 any structural error, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "prototype" / "classic"

LANGUAGES = {".qml": "qml", ".cpp": "cpp", ".h": "cpp"}
CLOSERS = {"}": "{", ")": "(", "]": "["}

# C++ raw string: optional encoding prefix, up to 16 delimiter characters.
_CPP_RAW = re.compile(r'(?:u8|u|U|L)?R"([^\s()\\]{0,16})\(')
_CPP_CHAR = re.compile(r"'(?:\\.|[^'\\\n])'")
# The next construct that can hide structure.  Scanned in C, not per character.
_CPP_START = re.compile(r'R"|//|/\*|"|\'')
_JS_START = re.compile(r"//|/\*|\"|'|`")
_DELIMITER = re.compile(r"[{}()\[\]]")
_QML_BOUNDARY = re.compile(r"[{};]")
# QML id at the start of a statement.  ``match.start(1)`` is the value.
_QML_ID = re.compile(r"(?:^|[{;])[ \t]*id[ \t]*:[ \t]*([A-Za-z_]\w*)", re.MULTILINE)
_DELEGATE_HEADER = re.compile(r"\bdelegate\s*:\s*[^:;{}]*$")
_COMPONENT_HEADER = re.compile(r"(?<![\w.])Component\s*$")


@dataclass
class Diagnostic:
    """One finding, anchored at a line so the message is a location."""

    path: str
    line: int
    column: int
    message: str
    severity: str = "error"
    kind: str = "balance"
    offset: int = 0


@dataclass
class Frame:
    """A ``{`` scope in a QML document, used for id shadow detection."""

    opening: int
    closing: int | None
    kind: str  # object | delegate | component
    ids: list[tuple[str, int]] = field(default_factory=list)

    def contains(self, offset: int) -> bool:
        return self.opening < offset and (self.closing is None or offset < self.closing)


@dataclass
class FileReport:
    path: str
    language: str
    errors: list[Diagnostic] = field(default_factory=list)
    warnings: list[Diagnostic] = field(default_factory=list)
    source: str = ""

    @property
    def ok(self) -> bool:
        return not self.errors


def language_for_path(path: str | Path) -> str | None:
    return LANGUAGES.get(Path(path).suffix.lower())


def _blank(chars: list[str], start: int, end: int) -> None:
    """Replace a span with spaces, preserving newlines so offsets stay stable."""

    for index in range(max(0, start), min(end, len(chars))):
        if chars[index] not in "\r\n":
            chars[index] = " "


def _scan_js_string(source: str, chars: list[str], index: int, quote: str) -> int:
    """Mask a single- or double-quoted string starting at ``index``."""

    length = len(source)
    cursor = index + 1
    while cursor < length:
        character = source[cursor]
        if character == "\\":
            cursor += 2
            continue
        if character == quote:
            cursor += 1
            _blank(chars, index, cursor)
            return cursor
        if character == "\n":  # unterminated: do not swallow the file
            _blank(chars, index, cursor)
            return cursor
        cursor += 1
    _blank(chars, index, length)
    return length


def _scan_template(source: str, chars: list[str], index: int) -> int:
    """Mask a JS template literal, leaving ``${...}`` interpolation as code."""

    length = len(source)
    _blank(chars, index, index + 1)  # opening backtick
    cursor = index + 1
    literal_start = cursor
    while cursor < length:
        character = source[cursor]
        if character == "\\":
            cursor += 2
            continue
        if character == "`":
            _blank(chars, literal_start, cursor)
            _blank(chars, cursor, cursor + 1)
            return cursor + 1
        if character == "$" and cursor + 1 < length and source[cursor + 1] == "{":
            _blank(chars, literal_start, cursor + 2)  # literal text and ``${``
            cursor = _scan_interpolation(source, chars, cursor + 2)
            literal_start = cursor
            continue
        cursor += 1
    _blank(chars, literal_start, length)
    return length


def _scan_interpolation(source: str, chars: list[str], index: int) -> int:
    """Scan ``${...}`` body; return index just past the closing ``}``."""

    length = len(source)
    braces = 0
    parens = 0
    brackets = 0
    cursor = index
    while cursor < length:
        character = source[cursor]
        if character == "/" and cursor + 1 < length and source[cursor + 1] == "/":
            newline = source.find("\n", cursor)
            end = length if newline < 0 else newline
            _blank(chars, cursor, end)
            cursor = end
        elif character == "/" and cursor + 1 < length and source[cursor + 1] == "*":
            closing = source.find("*/", cursor + 2)
            end = length if closing < 0 else closing + 2
            _blank(chars, cursor, end)
            cursor = end
        elif character in "\"'":
            cursor = _scan_js_string(source, chars, cursor, character)
        elif character == "`":
            cursor = _scan_template(source, chars, cursor)
        elif character == "{":
            braces += 1
            cursor += 1
        elif character == "}":
            if braces == 0 and parens == 0 and brackets == 0:
                _blank(chars, cursor, cursor + 1)  # closing interpolation marker
                return cursor + 1
            if braces == 0:
                # A ``}`` with a paren still open inside ``${}`` is itself the
                # imbalance.  Leave it visible so balance reports this line and
                # resume literal scanning after it.
                cursor += 1
                return cursor
            braces -= 1
            cursor += 1
        elif character == "(":
            parens += 1
            cursor += 1
        elif character == ")":
            parens = max(0, parens - 1)
            cursor += 1
        elif character == "[":
            brackets += 1
            cursor += 1
        elif character == "]":
            brackets = max(0, brackets - 1)
            cursor += 1
        else:
            cursor += 1
    return length


def _scan_js_code(source: str, chars: list[str], index: int) -> int:
    length = len(source)
    cursor = index
    while cursor < length:
        match = _JS_START.search(source, cursor)
        if match is None:
            return length
        token = match.group()
        start = match.start()
        if token == "//":
            newline = source.find("\n", start)
            end = length if newline < 0 else newline
            _blank(chars, start, end)
            cursor = end
        elif token == "/*":
            closing = source.find("*/", start + 2)
            end = length if closing < 0 else closing + 2
            _blank(chars, start, end)
            cursor = end
        elif token == "`":
            cursor = _scan_template(source, chars, start)
        else:
            cursor = _scan_js_string(source, chars, start, token)
    return length


def _scan_cpp_code(source: str, chars: list[str], index: int) -> int:
    length = len(source)
    cursor = index
    while cursor < length:
        match = _CPP_START.search(source, cursor)
        if match is None:
            return length
        token = match.group()
        start = match.start()
        if token == "//":
            newline = source.find("\n", start)
            end = length if newline < 0 else newline
            _blank(chars, start, end)
            cursor = end
            continue
        if token == "/*":
            closing = source.find("*/", start + 2)
            end = length if closing < 0 else closing + 2
            _blank(chars, start, end)
            cursor = end
            continue
        if token == 'R"':
            prefix_ok = True
            if start > 0:
                previous = source[start - 1]
                if previous in "uUL8":
                    before = start - 2
                    if previous == "8" and before >= 0 and source[before] in "uUL":
                        before -= 1
                    prefix_ok = before < 0 or not (
                        source[before].isalnum() or source[before] == "_")
                elif previous.isalnum() or previous == "_":
                    prefix_ok = False
            if not prefix_ok:
                cursor = start + 1
                continue
            raw = _CPP_RAW.match(source, start)
            if raw:
                terminator = ")" + raw.group(1) + '"'
                closing = source.find(terminator, raw.end())
                end = length if closing < 0 else closing + len(terminator)
                _blank(chars, start, end)
                cursor = end
                continue
            cursor = start + 1
            continue
        if token == '"':
            end = start + 1
            while end < length:
                if source[end] == "\\":
                    end += 2
                    continue
                if source[end] == '"':
                    end += 1
                    break
                if source[end] == "\n":
                    break
                end += 1
            _blank(chars, start, end)
            cursor = end
            continue
        if token == "'":
            character = _CPP_CHAR.match(source, start)
            if character:
                _blank(chars, start, character.end())
                cursor = character.end()
                continue
        cursor = start + 1
    return length


def mask_source(source: str, language: str) -> str:
    """Return ``source`` with string/comment bodies replaced by spaces.

    Length and newline positions are preserved, so every offset and line number
    in the masked text is the same as in the original.
    """

    chars = list(source)
    if language == "qml":
        _scan_js_code(source, chars, 0)
    elif language == "cpp":
        _scan_cpp_code(source, chars, 0)
    else:
        raise ValueError("unsupported language: " + language)
    return "".join(chars)


def line_of(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def column_of(source: str, offset: int) -> int:
    newline = source.rfind("\n", 0, offset)
    return offset - newline


def context_block(source: str, line: int, radius: int = 1) -> str:
    """Numbered lines around ``line``; one before and one after by default."""

    lines = source.splitlines()
    if not lines:
        return ""
    low = max(1, line - radius)
    high = min(len(lines), line + radius)
    rendered = []
    for number in range(low, high + 1):
        marker = ">" if number == line else " "
        rendered.append("{0} {1:>5} | {2}".format(marker, number, lines[number - 1]))
    return "\n".join(rendered)


def _diagnostic(source: str, path: str, offset: int, message: str,
                severity: str = "error", kind: str = "balance") -> Diagnostic:
    return Diagnostic(
        path=path,
        line=line_of(source, offset),
        column=column_of(source, offset),
        message=message,
        severity=severity,
        kind=kind,
        offset=offset,
    )


def check_balance(source: str, masked: str, path: str) -> Diagnostic | None:
    """Return the first unbalanced position, or None.  ``source`` is original."""

    stack: list[tuple[str, int]] = []
    for match in _DELIMITER.finditer(masked):
        character = match.group()
        offset = match.start()
        if character in "{[(":
            stack.append((character, offset))
        else:
            if not stack:
                return _diagnostic(
                    source, path, offset,
                    "unexpected '{0}' with no matching opener".format(character))
            opener, opener_offset = stack.pop()
            if opener != CLOSERS[character]:
                return _diagnostic(
                    source, path, offset,
                    "'{0}' closes '{1}' opened at line {2}".format(
                        character, opener, line_of(source, opener_offset)))
    if stack:
        # A missing closer can only be known at end of file.  Point at the
        # innermost opener (nearest the damage) and cite the first unclosed.
        opener, opener_offset = stack[-1]
        first, first_offset = stack[0]
        return _diagnostic(
            source, path, opener_offset,
            "end of file with {0} unclosed opener(s); first is '{1}' at line {2}".format(
                len(stack), first, line_of(source, first_offset)))
    return None


def build_frames(masked: str) -> list[Frame]:
    """Build QML brace frames and classify delegate/Component boundaries."""

    frames: list[Frame] = []
    stack: list[Frame] = []
    boundary = 0
    for match in _QML_BOUNDARY.finditer(masked):
        character = match.group()
        offset = match.start()
        if character == "{":
            header = masked[boundary:offset]
            if _DELEGATE_HEADER.search(header):
                kind = "delegate"
            elif _COMPONENT_HEADER.search(header):
                kind = "component"
            else:
                kind = "object"
            frame = Frame(opening=offset, closing=None, kind=kind)
            frames.append(frame)
            stack.append(frame)
        elif character == "}" and stack:
            stack.pop().closing = offset
        boundary = offset + 1
    return frames


def _innermost_frame(frames: list[Frame], offset: int) -> Frame | None:
    candidates = [frame for frame in frames if frame.contains(offset)]
    if not candidates:
        return None
    return max(candidates, key=lambda frame: frame.opening)


def _shadow_boundary(frames: list[Frame], inner: Frame, outer: Frame) -> bool:
    """True if a delegate/Component boundary sits between inner and outer."""

    for frame in frames:
        if frame is outer or frame is inner:
            continue
        if outer.contains(frame.opening) and frame.contains(inner.opening):
            if frame.kind in ("delegate", "component"):
                return True
    return inner.kind in ("delegate", "component")


def check_ids(source: str, masked: str, path: str,
              frames: list[Frame]) -> tuple[list[Diagnostic], list[Diagnostic]]:
    """Return (errors, warnings) for duplicate and shadowed QML ids."""

    occurrences: list[tuple[str, int, Frame | None]] = []
    for match in _QML_ID.finditer(masked):
        name = match.group(1)
        offset = match.start(1)
        occurrences.append((name, offset, _innermost_frame(frames, offset)))

    by_name: dict[str, list[tuple[str, int, Frame | None]]] = {}
    for item in occurrences:
        by_name.setdefault(item[0], []).append(item)

    errors: list[Diagnostic] = []
    warnings: list[Diagnostic] = []
    for name, items in sorted(by_name.items()):
        if len(items) < 2:
            continue
        items.sort(key=lambda item: item[1])
        _, first_offset, _ = items[0]
        for index in range(1, len(items)):
            _, offset, frame = items[index]
            shadowed = False
            if frame is not None:
                for earlier in range(index):
                    _, _, outer_frame = items[earlier]
                    if outer_frame is None or outer_frame is frame:
                        continue
                    if outer_frame.contains(frame.opening) and _shadow_boundary(
                            frames, frame, outer_frame):
                        shadowed = True
                        break
            if shadowed:
                warnings.append(_diagnostic(
                    source, path, offset,
                    "id '{0}' shadows outer id '{0}' declared at line {1} "
                    "inside a delegate/Component scope".format(
                        name, line_of(source, first_offset)),
                    severity="warning", kind="id-shadow"))
            else:
                errors.append(_diagnostic(
                    source, path, offset,
                    "duplicate id '{0}' (first declared at line {1})".format(
                        name, line_of(source, first_offset)),
                    kind="duplicate-id"))
    return errors, warnings


def analyze_source(source: str, path: str = "<memory>",
                   language: str | None = None) -> FileReport:
    """Analyze one document's text."""

    resolved = language or language_for_path(path)
    if resolved is None:
        raise ValueError("unsupported file type: " + path)
    masked = mask_source(source, resolved)
    report = FileReport(path=path, language=resolved, source=source)
    imbalance = check_balance(source, masked, path)
    if imbalance is not None:
        report.errors.append(imbalance)
    if resolved == "qml":
        frames = build_frames(masked)
        id_errors, id_warnings = check_ids(source, masked, path, frames)
        report.errors.extend(id_errors)
        report.warnings.extend(id_warnings)
    return report


def analyze_file(path: Path, display_path: str | None = None) -> FileReport:
    language = language_for_path(path)
    if language is None:
        raise ValueError("unsupported file type: " + str(path))
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        report = FileReport(path=display_path or str(path), language=language)
        report.errors.append(Diagnostic(
            path=display_path or str(path), line=1, column=1,
            message="cannot read file: {0}".format(error), kind="io"))
        return report
    return analyze_source(source, display_path or str(path), language)


def discover(root: Path = DEFAULT_ROOT) -> list[Path]:
    """Every ``*.qml``, ``*.cpp`` and ``*.h`` under ``root``, sorted."""

    return sorted(
        path for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in LANGUAGES
    )


def analyze_paths(paths: list[Path], display_root: Path | None = None) -> list[FileReport]:
    reports = []
    for path in paths:
        if display_root is not None:
            try:
                shown = str(path.relative_to(display_root))
            except ValueError:
                shown = str(path)
        else:
            shown = str(path)
        reports.append(analyze_file(path, shown))
    return reports


def print_report(report: FileReport, source: str | None = None,
                 stream=sys.stdout) -> None:
    for diagnostic in report.errors + report.warnings:
        label = "FAIL" if diagnostic.severity == "error" else "WARN"
        print("{0} {1}:{2}:{3}: {4}".format(
            label, diagnostic.path, diagnostic.line, diagnostic.column,
            diagnostic.message), file=stream)
        if source is not None:
            print(context_block(source, diagnostic.line), file=stream)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check QML/C++ delimiter balance and QML id structure.")
    parser.add_argument(
        "paths", nargs="*", type=Path,
        help="files or directories; defaults to prototype/classic")
    parser.add_argument(
        "--root", type=Path, default=None,
        help="repository root used to shorten displayed paths")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    root = args.root
    if args.paths:
        files: list[Path] = []
        for given in args.paths:
            if given.is_dir():
                files.extend(discover(given))
            elif given.is_file():
                if language_for_path(given) is None:
                    print("skip {0}: not .qml/.cpp/.h".format(given), file=sys.stderr)
                    continue
                files.append(given)
            else:
                print("error: no such path: {0}".format(given), file=sys.stderr)
                return 2
    else:
        files = discover()
        if root is None:
            root = DEFAULT_ROOT

    reports = analyze_paths(files, root)
    errors = sum(len(report.errors) for report in reports)
    warnings = sum(len(report.warnings) for report in reports)

    if args.json:
        print(json.dumps({
            "scanned": len(reports),
            "errors": errors,
            "warnings": warnings,
            "files": [
                {
                    "path": report.path,
                    "language": report.language,
                    "errors": [diagnostic.__dict__ for diagnostic in report.errors],
                    "warnings": [diagnostic.__dict__ for diagnostic in report.warnings],
                }
                for report in reports if report.errors or report.warnings
            ],
        }, indent=2))
    else:
        for report in reports:
            if not report.errors and not report.warnings:
                continue
            print_report(report, report.source or None)
        print("scanned {0} files: {1} error(s), {2} warning(s)".format(
            len(reports), errors, warnings))
        if warnings:
            print("warnings do not affect the exit status", file=sys.stderr)

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
