"""Brace scanners the source-contract modules kept re-deriving.

Every module that asserts something about a QML or C++ body has to answer the
same question first: where does the block that starts at this signature end?
The answer is a brace counter, and it was written out by hand in six modules --
fourteen to eighteen lines each -- so those modules carried the same loop six
times and were measured for it six times.

``collect_suite_cost`` only measures ``tests/test_*.py``, so a scanner in a
``_support`` module costs nothing however many modules import it.  The loop is a
fixture concern: no test is *about* counting braces.  What a test is about
everywhere here is the body it gets back, and that is unchanged.

Two of these were the same function under two names -- ``braced_block`` and
``cpp_function_body`` were byte-identical apart from the parameter name and one
docstring, and neither call site used a keyword argument, so the C++ module now
imports ``braced_block`` and says so in the import.

``braced_block`` returns the block with its braces; ``braced_block_inner``
returns what is between them, which is what the C++ ``Reading`` fixtures want.
``balanced_body`` additionally requires its header to be unique, so it stays a
separate function rather than a flag on ``braced_block``: a scanner that silently
picked the first of two matches would pass a test that should have failed."""
from __future__ import annotations


def braced_block(source: str, marker: str) -> str:
    """The braces-delimited body that starts at ``marker``."""
    start = source.index(marker)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening:index + 1]
    raise AssertionError("unbalanced body for " + marker)

def braced_block_inner(source, signature):
    """Return the text between the first ``{`` after ``signature`` and its match."""
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:index]
    raise AssertionError("unbalanced braces after: " + signature)

def balanced_body(source, header):
    """Balanced-brace body of one QML function."""
    if source.count(header) != 1:
        raise AssertionError("%r found %d times" % (header, source.count(header)))
    start = source.index(header)
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening:index + 1]
    raise AssertionError("unbalanced body for " + header)

def _strip_comment(line):
    """Drop a ``//`` comment that is not inside a string literal."""
    in_string = False
    index = 0
    while index < len(line):
        char = line[index]
        if in_string:
            if char == "\\":
                index += 2
                continue
            if char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
            elif char == "/" and line[index + 1:index + 2] == "/":
                return line[:index]
        index += 1
    return line

def _unbalanced_quote_lines(text: str) -> list[int]:
    """Line numbers whose double-quote count is odd (a string spanning lines).

    QML tolerates a line break inside a quoted string, so a literal that is
    accidentally split compiles and still ships. It is never intended here, so
    the contract treats it as a failure.
    """
    body = text.split("*/", 1)[-1]
    offenders = []
    for index, line in enumerate(body.splitlines(), start=1):
        code = line.split("//", 1)[0]
        quotes = 0
        escaped = False
        for char in code:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quotes += 1
        if quotes % 2:
            offenders.append(index)
    return offenders
