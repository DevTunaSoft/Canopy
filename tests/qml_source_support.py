"""Shared text helpers for source-contract tests.

Every helper here was byte-identical (or differed only in a parameter name) in
several test modules before it was consolidated: ``strip_comments`` and
``block_body`` in three Classic a11y/menu modules, ``function_block`` in three
quick-controls wiring modules, ``function_body`` in the notification modules.
The copies drifted by formatting only, so one implementation is the honest
shape: a parser fix now lands once instead of once per PR.

Nothing here asserts anything. The assertions stay in the test modules, which
is why moving a helper here cannot change what a test proves.
"""
from __future__ import annotations

import re
from pathlib import Path

# The repo root and the Classic QML tree, defined once. Twenty source contracts
# recomputed these two paths identically; a checkout that moves now moves here.
ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"


def normalized(source: str) -> str:
    """LF-only text, so one body slice is stable on a CRLF checkout."""
    return source.replace("\r\n", "\n")


def strip_comments(text: str) -> str:
    """Drop // and /* */ comments without touching string contents."""
    out = []
    i = 0
    quote = None
    while i < len(text):
        char = text[i]
        if quote:
            out.append(char)
            if char == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue
        if char in "\"'":
            quote = char
            out.append(char)
            i += 1
            continue
        if text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        if text.startswith("/*", i):
            close = text.find("*/", i + 2)
            i = len(text) if close < 0 else close + 2
            continue
        out.append(char)
        i += 1
    return "".join(out)


def block_body(text: str, open_brace: int) -> tuple[str, int]:
    """Return the text between a balanced pair of braces and its end index."""
    depth = 0
    i = open_brace
    while i < len(text):
        char = text[i]
        if char == '"':
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    break
                i += 1
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace + 1:i], i
        i += 1
    raise AssertionError("unbalanced braces at offset %d" % open_brace)


def block_containing(source: str, needle: str) -> str:
    """The brace-balanced block whose opening brace precedes ``needle``."""
    index = source.index(needle)
    open_brace = source.rfind("{", 0, index)
    if open_brace < 0:
        raise AssertionError("no block around %r" % needle)
    body, _ = block_body(source, open_brace)
    return body


def function_block(source: str, name: str) -> str:
    """The whole ``function name(...) { ... }`` text, braces included."""
    lines = normalized(source).split("\n")
    starts = [i for i, line in enumerate(lines)
              if line.strip().startswith("function " + name + "(")]
    if len(starts) != 1:
        raise AssertionError("%s found %d times" % (name, len(starts)))
    depth = 0
    for index in range(starts[0], len(lines)):
        depth += lines[index].count("{") - lines[index].count("}")
        if depth == 0 and index > starts[0]:
            return "\n".join(lines[starts[0]:index + 1])
    raise AssertionError("unbalanced function " + name)


def function_body(source: str, header: str) -> str:
    """Balanced-brace body of one QML/JS function, header excluded."""
    if source.count(header) != 1:
        raise AssertionError("header %r found %d times"
                             % (header, source.count(header)))
    start = source.index(header)
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced function body for " + header)


def string_property(body: str, name: str) -> str:
    """A literal ``name: "value"`` binding's value, or "" when absent."""
    match = re.search(r'(?m)^[ \t]*%s:\s*"([^"]*)"' % re.escape(name), body)
    return match.group(1) if match else ""


def property_expression(body: str, name: str) -> str:
    """Return a (possibly multi-line) property value, whitespace-normalised."""
    match = re.search(r"(?m)^[ \t]*%s:[ \t]*(.+)$" % re.escape(name), body)
    if not match:
        return ""
    value = [match.group(1)]
    # A binding may continue on following, more-indented lines.
    lines = body[match.end():].splitlines()[1:]
    for line in lines:
        if not line.strip():
            break
        if re.match(r"^[ \t]*(?:Accessible\.|property |readonly |id:|[a-zA-Z]+\.[a-zA-Z]+:|[a-zA-Z]+:)", line):
            break
        value.append(line)
    return " ".join(part.strip() for part in value).strip()


def qml_function(source: str, name: str) -> str:
    """One top-level QML function, from its declaration to its four-space close.

    Line indentation is trusted instead of brace counting: a regex literal in
    the function (``{1,64}``) has braces that are not block braces. Nested
    blocks are indented further, so only a line that closes at the member
    indent ends the function.
    """
    lines = source.replace("\r\n", "\n").split("\n")
    starts = [index for index, line in enumerate(lines)
              if line.startswith("    function " + name + "(")]
    if len(starts) != 1:
        raise AssertionError("%s found %d times" % (name, len(starts)))
    block = [lines[starts[0]]]
    for line in lines[starts[0] + 1:]:
        block.append(line)
        if line == "    }":
            return "\n".join(block)
    raise AssertionError("unterminated function " + name)


def function_body_named(source: str, name: str) -> str:
    """Balanced-brace body of the first ``function name(...)``, header excluded.

    Unlike :func:`function_body` the header is found by name (not by an exact
    substring), so a caller that only knows the function name can slice it.
    """
    match = re.search(r"\bfunction\s+" + re.escape(name) + r"\s*\(", source)
    if not match:
        raise AssertionError("missing function " + name)
    brace = source.index("{", match.end())
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:index]
    raise AssertionError("unbalanced function " + name)


def code_only(source: str) -> str:
    """Drop // comments, whole-line and trailing, so none can satisfy a check."""
    return "\n".join(re.sub(r"//.*$", "", line) for line in source.split("\n"))


def scanned_code_only(source: str) -> str:
    """Drop ``//`` and ``/* */`` comments outside strings, keeping line structure.

    ``code_only`` above is line-wise and cannot see a block comment or a string
    that spans a line break, so it is not the same helper.  This one is: two
    overlay modules each carried a hand-written scanner for it, one dropping
    only ``//`` and one dropping both forms, and the second is a superset of
    the first.  Newlines are kept either way, so a caller that reports a line
    number still reports the same line.
    """
    text = normalized(source)
    out: list[str] = []
    index, in_string, in_line, in_block = 0, False, False, False
    while index < len(text):
        char, following = text[index], text[index + 1] if index + 1 < len(text) else ""
        if in_line:
            if char == "\n":
                in_line = False
                out.append(char)
            index += 1
            continue
        if in_block:
            if char == "*" and following == "/":
                in_block = False
                index += 2
                continue
            if char == "\n":
                out.append(char)
            index += 1
            continue
        if in_string:
            out.append(char)
            if char == "\\" and index + 1 < len(text):
                out.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == "/" and following == "/":
            in_line = True
            index += 2
            continue
        if char == "/" and following == "*":
            in_block = True
            index += 2
            continue
        if char == '"':
            in_string = True
        out.append(char)
        index += 1
    return "".join(out)


def code_without_comment_lines(source: str) -> str:
    """Drop whole-line comments only; trailing comments and line numbers stay.

    Not the same helper as :func:`code_only`: the overlay tests assert on a
    comment that ends a code line, so stripping it there would prove less.
    """
    return "\n".join(line for line in normalized(source).split("\n")
                     if not line.lstrip().startswith("//"))


def element_block(source: str, object_name: str) -> str:
    """The balanced QML element that declares ``objectName`` once, or \"\"."""
    lines = normalized(source).split("\n")
    hits = [i for i, line in enumerate(lines)
            if 'objectName: "%s"' % object_name in line]
    if not hits:
        # Absent is reported by each test's assertion, not by setUpClass, so a
        # regression names the behaviour it broke.
        return ""
    if len(hits) > 1:
        raise AssertionError("%s found %d times" % (object_name, len(hits)))
    start = None
    for i in range(hits[0], -1, -1):
        if re.search(r"^\s*(?:delegate:\s*)?"
                     r"(Rectangle|Label|Item|Button|FocusScope)\s*\{", lines[i]):
            start = i
            break
    if start is None:
        raise AssertionError("no element start for " + object_name)
    depth = 0
    for index in range(start, len(lines)):
        depth += lines[index].count("{") - lines[index].count("}")
        if depth == 0 and index > start:
            return "\n".join(lines[start:index + 1])
    raise AssertionError("unbalanced element " + object_name)


def rendered_visual_half(source: str) -> str:
    """From the ``visible: opened`` boundary to the end of the file."""
    lines = normalized(source).split("\n")
    for index, line in enumerate(lines):
        if line.strip() == "visible: opened":
            return "\n".join(lines[index:])
    raise AssertionError("no rendered visual boundary")


def instances(body: str, pattern) -> list[str]:
    """The balanced brace block each ``pattern`` match opens, in source order."""
    found = []
    for match in pattern.finditer(body):
        open_brace = body.index("{", match.start())
        child, _ = block_body(body, open_brace)
        found.append(child)
    return found


def mutate_once(text: str, old: str, new: str) -> str:
    """``text`` with its one ``old`` replaced by ``new``; a negative control."""
    if text.count(old) != 1:
        raise AssertionError("negative control needle is not unique: %r" % old)
    mutated = text.replace(old, new, 1)
    if mutated == text:
        raise AssertionError("negative control mutated nothing")
    return mutated
