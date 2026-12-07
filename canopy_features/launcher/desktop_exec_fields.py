"""Parse a Desktop Entry ``Exec`` value into a safe argv tuple.

Small, standalone, offline component. It implements the quoting and field-code
rules of the freedesktop.org Desktop Entry Specification *without* invoking a
shell. Shell metacharacters in an Exec value or in a supplied field value stay
literal data inside argv elements: no command substitution, variable
expansion, globbing or re-tokenization ever happens, and the caller must still
pass the result to an exec-style API rather than a shell string.

Input is bounded in length, in field-value count and in argv size; malformed
values fail closed with :class:`ExecParseError` instead of guessing.

It does not read ``.desktop`` files, launch programs, resolve paths, expand
environment variables, validate that the binary exists, or touch the compiled
Classic Qt application. Wiring it into the shell is future work, and a parsed
argv is not proof that a launch will succeed.
"""
from __future__ import annotations

from typing import Mapping, Optional, Sequence, Tuple

MAX_EXEC_CHARS = 4096
MAX_FIELD_VALUES = 256
MAX_ARGV = 512

# Whitespace that separates Exec arguments (space and tab per the spec).
_WS = " \t"

# Field codes from the Desktop Entry Specification.
# One value -> one argv element.
SINGLE_FIELD_CODES = frozenset("fudnckv")  # %f %u %d %n %c %k %v
# One sequence -> zero or more argv elements.
LIST_FIELD_CODES = frozenset("FUDNm")      # %F %U %D %N %m (m is deprecated)
# %i is special: it expands to two argv elements ("--icon", value), or none.
SUPPORTED_FIELD_CODES = frozenset(SINGLE_FIELD_CODES | LIST_FIELD_CODES | {"i"})


class ExecParseError(ValueError):
    """Malformed Exec value, unsupported field code, or bad field data."""


def _flush(buf, token):
    if buf:
        token.append(("text", "".join(buf)))
        buf.clear()


def _tokenize(exec_value: str):
    """Split ``exec_value`` into tokens of text / field-code parts.

    Quoting follows the Desktop Entry rules: a whole argument may be wrapped
    in double quotes; inside quotes only ``\\"`` is an escape, any other
    backslash is literal. Outside quotes every backslash is literal.
    """
    if type(exec_value) is not str:
        raise ExecParseError("Exec value must be a string")
    if not exec_value:
        raise ExecParseError("empty Exec value")
    if len(exec_value) > MAX_EXEC_CHARS:
        raise ExecParseError("Exec value exceeds the length bound")

    tokens = []
    token = []
    buf = []
    in_quotes = False
    token_started = False
    index = 0
    length = len(exec_value)

    while index < length:
        char = exec_value[index]

        if char in "\x00\n\r":
            raise ExecParseError("control character in Exec value")

        if char in _WS and not in_quotes:
            _flush(buf, token)
            if token_started:
                tokens.append(token)
                token = []
                token_started = False
            index += 1
            continue

        if char == '"':
            in_quotes = not in_quotes
            token_started = True
            index += 1
            continue

        if char == "\\":
            # Only \" inside a quoted argument is an escape. Every other
            # backslash is a literal character (no shell-style escaping).
            if in_quotes and index + 1 < length and exec_value[index + 1] == '"':
                buf.append('"')
                index += 2
            else:
                buf.append("\\")
                index += 1
            token_started = True
            continue

        if char == "%":
            if index + 1 >= length:
                raise ExecParseError("truncated field code")
            code = exec_value[index + 1]
            if code == "%":
                buf.append("%")
                index += 2
                token_started = True
                continue
            if code not in SUPPORTED_FIELD_CODES:
                raise ExecParseError("unsupported field code %" + code)
            _flush(buf, token)
            token.append(("field", code))
            token_started = True
            index += 2
            continue

        buf.append(char)
        token_started = True
        index += 1

    if in_quotes:
        raise ExecParseError("unterminated quoted argument")
    _flush(buf, token)
    if token_started:
        tokens.append(token)

    if not tokens:
        raise ExecParseError("empty Exec value")
    return tokens


def _value(code: str, supplied: object) -> str:
    if type(supplied) is not str:
        raise ExecParseError("field %" + code + " value must be a string")
    if "\x00" in supplied or "\n" in supplied or "\r" in supplied:
        raise ExecParseError("control character in field %" + code + " value")
    return supplied


def _values(code: str, supplied: object) -> Tuple[object, ...]:
    if type(supplied) is str:
        return (supplied,)
    if not isinstance(supplied, (tuple, list)):
        raise ExecParseError(
            "field %" + code + " value must be a string or a sequence")
    if len(supplied) > MAX_FIELD_VALUES:
        raise ExecParseError("field %" + code + " has too many values")
    return tuple(supplied)


def _expand(tokens, fields) -> Tuple[str, ...]:
    """Turn parsed tokens into argv, expanding field codes as opaque data."""
    argv = []
    for parts in tokens:
        if len(parts) == 1 and parts[0][0] == "field":
            code = parts[0][1]
            if code == "i":
                icon = fields.get("i")
                if icon is not None and icon != "":
                    argv.extend(("--icon", _value("i", icon)))
            elif code in LIST_FIELD_CODES:
                if code not in fields:
                    raise ExecParseError("missing field value %" + code)
                argv.extend(_value(code, value)
                            for value in _values(code, fields[code]))
            else:
                if code not in fields:
                    raise ExecParseError("missing field value %" + code)
                argv.append(_value(code, fields[code]))
        else:
            pieces = []
            for kind, payload in parts:
                if kind == "text":
                    pieces.append(payload)
                    continue
                code = payload
                if code == "i":
                    raise ExecParseError("%i must be a whole argument")
                if code in LIST_FIELD_CODES:
                    raise ExecParseError(
                        "list field %" + code + " cannot be embedded")
                if code not in fields:
                    raise ExecParseError("missing field value %" + code)
                pieces.append(_value(code, fields[code]))
            argv.append("".join(pieces))
        if len(argv) > MAX_ARGV:
            raise ExecParseError("expanded argv exceeds the bound")
    return tuple(argv)


def parse_exec(
    exec_value: str,
    *,
    fields: Optional[Mapping[str, object]] = None,
) -> Tuple[str, ...]:
    """Parse a Desktop Entry ``Exec`` value into a tuple of argv strings.

    ``fields`` maps a field-code letter to its value. Single codes
    (``f u d n c k v``) take a string; list codes (``F U D N m``) take a string
    (treated as one element) or a tuple/list of strings. The special code ``i``
    takes an icon string and expands to ``--icon <value>`` (or to nothing when
    the value is missing or empty). ``%%`` needs no value and yields ``%``.

    Field values are inserted as opaque data and are never parsed as shell
    input, so metacharacters cannot create new arguments or run commands.
    """
    fields = {} if fields is None else fields
    if not isinstance(fields, dict):
        raise ExecParseError("fields must be a dict")
    return _expand(_tokenize(exec_value), fields)

