"""A small QML/JS reader: tokenizer, statement parser and evaluator.

Panels are not pattern-matched by the gates that use this. Their own function
bodies are parsed and executed, so a sentence a test compares is the sentence
the panel would build from the branch it ships. The supported subset is what
the Classic panels use — switch, if/else, return, var/let/const, assignment,
string concatenation, comparisons, object/array literals, regex literals and
member/call postfixes. Unsupported syntax raises instead of being guessed.

Nothing here asserts anything and nothing here knows about a specific test.
This is a tool: it reads QML source and returns values, and the gates that want
those values import it (``tests/test_c100_cross_panel_sentences.py`` and
``tests/test_classic_quick_controls_state.py``). It lives under ``tools/qa/``
for the same reason the other gates' readers do — it is code a test drives, not
a test — and because the suite-cost collector counts ``tests/test_*.py`` only,
so test-adjacent tooling belongs outside that glob by the project's own scope
rule, not by an exemption invented for one PR.

What this reader deliberately does *not* absorb:

* The CMake parser in ``tests/test_c100_qrc_asset_references.py``, the runbook
  parser in ``tests/test_c100_runbook_flags.py`` and the pin-line parser in
  ``tests/test_c100_pin_kind_contract.py`` read different dialects. Sharing a
  lexer with them would mean guessing, which is the failure this module exists
  to avoid.
* ``tests/test_c100_qml_tree_integrity.py`` masks a *whole file* before
  scanning declarations, and must keep going on input this tokenizer rejects
  (an unterminated quote, a template literal, a stray ``/``). It also has to
  read backticks, which are not part of the expression subset here. That is a
  different contract — total and tolerant versus partial and strict — so it
  stays its own function.

``typeof`` follows JavaScript: the one operator that can name an undeclared
binding answers "undefined", which is how a panel asks whether the host
registered a probe. ``undefined`` and ``null`` are distinct values here for
the same reason: a panel that writes ``x === undefined`` must not also match a
null, and ``typeof null`` is "object", not "undefined".
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # tools/qa/<this file>
QUICK_NAME = "prototype/classic/QuickControlsOverlay.qml"
SETTINGS_NAME = "prototype/classic/SettingsPanel.qml"
QUICK_PATH = ROOT / QUICK_NAME
SETTINGS_PATH = ROOT / SETTINGS_NAME

# The control disclosure. It describes what Classic may change, so it may only
# ever be attached to a control — never to a row's status line.
CONTROL_DISCLOSURE = "Unavailable — no host control interface"

# ---------------------------------------------------------------------------
# The shared vocabulary, pinned once.
#
# Both panels describe one host probe, so both must quote these exact strings.
# A sentence is pinned here only because it is a *contract* between the two
# panels; the per-domain sentences are still compared file-to-file below, so a
# drift is reported as "quick says X, settings says Y", not as "differs from
# this constant".
# ---------------------------------------------------------------------------
SHARED_VOCABULARY = {
    "badge": "Read-only",
    "absent": "Unavailable — no host status source is connected",
    "unreadable": "Unavailable — host status could not be read",
    "unreported": {
        "network": "Unavailable — no network status was observed",
        "audio": "Unavailable — no sound device was observed",
        "power": "Unavailable — no battery was observed",
        "session": "Unavailable — no session status was observed",
    },
    "detail_separator": " · ",
    "badge_separator": " — ",
    "domains": ["network", "audio", "power", "session"],
}

# The three states both panels describe, in the words of the row rather than of
# either file's internal token.
STATE_CONTROLLABLE = "status present and controllable"
STATE_READ_ONLY = "status present but not controllable"
STATE_NO_STATUS = "no status"

# The no-status sentence is chosen from three different causes; the gate walks
# all three so a panel cannot agree on one branch and drift on another.
NO_STATUS_CAUSES = ("absent", "unreadable", "unreported")

# A probe-shaped observation per domain. ``power_row``/``power_state`` are
# deliberately absent: those are the quick-controls model's total-power row,
# which the settings panel never receives. The shared claim is about the probe
# vocabulary both panels read, so the gate feeds both panels the probe view.
OBSERVATIONS = {
    "network": {"status": "connected", "detail_kind": "interface",
                "detail_value": "wlan0"},
    "audio": {"status": "muted", "detail_kind": "volume",
              "detail_value": 42},
    "power": {"status": "discharging", "detail_kind": "battery",
              "detail_value": 42},
    "session": {"status": "active", "detail_kind": "desktop",
                "detail_value": "GNOME"},
}


# ---------------------------------------------------------------------------
# A very small QML evaluator.
#
# The panels are not pattern-matched: their own function bodies are parsed and
# executed, so the sentence a test compares is the sentence the panel would
# build from the same branch it ships. The supported subset is exactly what
# these two files use — switch, if/else, return, var/let/const, assignment,
# string concatenation, comparisons, object/array literals, regex literals and
# member/call postfixes. Unsupported syntax raises instead of being guessed.
# ---------------------------------------------------------------------------


class QmlSyntaxError(Exception):
    """The file used syntax this gate does not understand."""


class MissingSymbol(Exception):
    """The panel does not declare a function/property the gate needs."""


class _Undefined:
    """JavaScript's ``undefined``: a value of its own, distinct from null."""

    __slots__ = ()

    def __repr__(self):
        return "undefined"


UNDEFINED = _Undefined()


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Regex:
    def __init__(self, pattern, flags=""):
        self.pattern = pattern
        self.flags = flags

    def matches(self, value):
        if not isinstance(value, str):
            return False
        compiled = self.pattern
        return re.search(compiled, value) is not None


class _Namespace:
    def __init__(self, **members):
        self.members = members

    def get(self, name):
        return self.members.get(name)


_TOKEN_RE = re.compile(
    r"""(?P<ws>\s+)
      | (?P<line_comment>//[^\n]*)
      | (?P<block_comment>/\*.*?\*/)
      | (?P<number>\d+(?:\.\d+)?)
      | (?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
      | (?P<ident>[A-Za-z_$][A-Za-z0-9_$]*)
      | (?P<op>===|!==|==|!=|<=|>=|&&|\|\||\+=|-=|\+\+|--|[+\-*/%!<>=?:;,.(){}\[\]])
    """,
    re.S | re.X,
)

_BINARY_BP = {
    "||": 1, "&&": 2,
    "===": 3, "!==": 3, "==": 3, "!=": 3,
    "<": 4, ">": 4, "<=": 4, ">=": 4,
    "+": 5, "-": 5,
    "*": 6, "/": 6, "%": 6,
}
_KEYWORDS = {"if", "else", "switch", "case", "default", "return", "var",
             "let", "const", "typeof", "true", "false", "null", "undefined",
             "break", "function"}


def _tokenize(source):
    tokens = []
    pos = 0
    length = len(source)
    while pos < length:
        match = _TOKEN_RE.match(source, pos)
        if not match:
            raise QmlSyntaxError("unexpected character %r at %d"
                                 % (source[pos], pos))
        kind = match.lastgroup
        text = match.group()
        if kind not in ("ws", "line_comment", "block_comment"):
            tokens.append((kind, text, match.start(), match.end()))
        pos = match.end()
    tokens.append(("eof", "", length, length))
    return tokens


def _js_string(literal):
    body = literal[1:-1]
    # QML strings only use the escapes JSON understands here; anything else is
    # kept literally rather than silently re-interpreted.
    try:
        return json.loads('"' + body.replace('"', '\\"') + '"')
    except ValueError:
        return body


_REGEX_STARTERS = set("(,=:!&|?{};+-*%<>[")


def _mask_regex(source):
    """Replace JS regex literals with placeholder identifiers.

    The panels test bounded detail values with literals such as
    ``/^[\\x20-\\x7e]{1,64}$/``, whose characters are not valid tokens. A
    regex is only legal where an expression may start, so a ``/`` directly
    after an operator, ``(``, ``,`` or a statement keyword is a regex and a
    ``/`` after a name, number, ``)`` or ``]`` is division.
    """
    masked = []
    regexes = {}
    index = 0
    last = ""            # last significant character outside a literal
    while index < len(source):
        char = source[index]
        if source.startswith("//", index):
            end = source.find("\n", index)
            end = len(source) if end < 0 else end
            masked.append(source[index:end])
            index = end
            continue
        if source.startswith("/*", index):
            end = source.find("*/", index + 2)
            end = len(source) - 2 if end < 0 else end
            masked.append(source[index:end + 2])
            index = end + 2
            continue
        if char in ("'", '"'):
            end = index + 1
            while end < len(source):
                if source[end] == "\\":
                    end += 2
                    continue
                if source[end] == char:
                    end += 1
                    break
                end += 1
            masked.append(source[index:end])
            last = char
            index = end
            continue
        if char == "/" and (last == "" or last in _REGEX_STARTERS):
            end = index + 1
            in_class = False
            while end < len(source):
                current = source[end]
                if current == "\\":
                    end += 2
                    continue
                if current == "[":
                    in_class = True
                elif current == "]":
                    in_class = False
                elif current == "/" and not in_class:
                    break
                elif current == "\n":
                    break
                end += 1
            if end < len(source) and source[end] == "/":
                flags = re.match(r"[a-z]*", source[end + 1:]).group()
                placeholder = "__REGEX%d__" % len(regexes)
                regexes[placeholder] = _Regex(source[index + 1:end], flags)
                masked.append(placeholder)
                index = end + 1 + len(flags)
                last = "\\0"
                continue
        masked.append(char)
        if not char.isspace():
            last = char
        index += 1
    return "".join(masked), regexes


def mask(source):
    """Blank comments and quoted literals, keeping every offset.

    Whole-file structure scans use this: a brace or a declaration inside a
    string or a comment must not be read as code, and a match offset still has
    to map back to the line a person can open. Unlike ``_mask_regex`` this is
    total — a file under audit may be malformed, and the scan has to report the
    defect rather than abort — and it reads backtick template literals, which
    the expression subset does not. Newlines are preserved so line numbers do
    not shift.
    """
    out = list(source)
    index, length = 0, len(source)
    while index < length:
        char = source[index]
        if source.startswith("//", index):
            end = source.find("\n", index)
            end = length if end < 0 else end
            for position in range(index, end):
                out[position] = " "
            index = end
        elif source.startswith("/*", index):
            end = source.find("*/", index + 2)
            end = length if end < 0 else end + 2
            for position in range(index, end):
                if out[position] != "\n":
                    out[position] = " "
            index = end
        elif char in "\"'`":
            quote, end = char, index + 1
            while end < length:
                if source[end] == "\\":
                    end += 2
                    continue
                if source[end] == quote:
                    end += 1
                    break
                if source[end] == "\n":
                    break
                end += 1
            for position in range(index, min(end, length)):
                if out[position] != "\n":
                    out[position] = " "
            index = end
        else:
            index += 1
    return "".join(out)


class _Parser:
    def __init__(self, source, tokens=None, index=0, regexes=None):
        self.source = source
        self.regexes = regexes or {}
        self.tokens = tokens if tokens is not None else _tokenize(source)
        self.index = index

    # -- token helpers ----------------------------------------------------
    def peek(self, offset=0):
        return self.tokens[min(self.index + offset, len(self.tokens) - 1)]

    def take(self):
        token = self.tokens[self.index]
        self.index += 1
        return token

    def accept(self, value):
        token = self.peek()
        if token[1] == value and token[0] in ("op", "ident"):
            self.index += 1
            return True
        return False

    def expect(self, value):
        token = self.take()
        if token[1] != value:
            raise QmlSyntaxError("expected %r, found %r at %d"
                                 % (value, token[1], token[2]))
        return token

    # -- statements -------------------------------------------------------
    def parse_statements(self):
        statements = []
        while self.peek()[0] != "eof":
            statements.append(self.parse_statement())
        return statements

    def parse_block(self):
        self.expect("{")
        statements = []
        while not self.accept("}"):
            if self.peek()[0] == "eof":
                raise QmlSyntaxError("unterminated block")
            statements.append(self.parse_statement())
        return statements

    def parse_statement(self):
        token = self.peek()
        value = token[1]
        if token[0] == "op" and value == "{":
            return ("block", self.parse_block())
        if value == "if":
            self.take()
            self.expect("(")
            condition = self.parse_expression()
            self.expect(")")
            then = self.parse_statement()
            other = None
            if self.accept("else"):
                other = self.parse_statement()
            return ("if", condition, then, other)
        if value == "switch":
            self.take()
            self.expect("(")
            subject = self.parse_expression()
            self.expect(")")
            self.expect("{")
            cases = []
            current = None
            while not self.accept("}"):
                if self.accept("case"):
                    label = self.parse_expression()
                    self.expect(":")
                    current = (label, [])
                    cases.append(current)
                elif self.accept("default"):
                    self.expect(":")
                    current = (None, [])
                    cases.append(current)
                else:
                    if current is None:
                        raise QmlSyntaxError("switch statement before its "
                                             "first case")
                    current[1].append(self.parse_statement())
            return ("switch", subject, cases)
        if value == "return":
            self.take()
            if self.peek()[1] in (";", "}"):
                self.accept(";")
                return ("return", None)
            expression = self.parse_expression()
            self.accept(";")
            return ("return", expression)
        if value in ("var", "let", "const"):
            self.take()
            name = self.take()[1]
            initial = None
            if self.accept("="):
                initial = self.parse_expression()
            self.accept(";")
            return ("var", name, initial)
        if value == "break":
            self.take()
            self.accept(";")
            return ("noop",)
        if value == ";":
            self.take()
            return ("noop",)
        expression = self.parse_expression()
        target = expression
        if self.peek()[1] in ("=", "+=", "-="):
            operator = self.take()[1]
            if target[0] != "id":
                raise QmlSyntaxError("assignment to a non-name at %d"
                                     % self.peek()[2])
            value_expr = self.parse_expression()
            self.accept(";")
            return ("assign", target[1], operator, value_expr)
        self.accept(";")
        return ("expr", expression)

    # -- expressions ------------------------------------------------------
    def parse_expression(self, min_bp=0):
        left = self.parse_unary()
        while True:
            token = self.peek()
            if token[1] == "?" and min_bp == 0:
                self.take()
                yes = self.parse_expression()
                self.expect(":")
                no = self.parse_expression()
                left = ("cond", left, yes, no)
                continue
            bp = _BINARY_BP.get(token[1])
            if token[0] == "op" and bp is not None and bp >= min_bp:
                self.take()
                right = self.parse_expression(bp + 1)
                left = ("bin", token[1], left, right)
                continue
            return left

    def parse_unary(self):
        token = self.peek()
        if token[1] in ("!", "-", "+") and token[0] == "op":
            self.take()
            return ("un", token[1], self.parse_unary())
        if token[1] == "typeof":
            self.take()
            return ("typeof", self.parse_unary())
        return self.parse_postfix()

    def parse_postfix(self):
        node = self.parse_primary()
        while True:
            if self.accept("."):
                name = self.take()[1]
                node = ("member", node, name)
            elif self.peek()[1] == "(":
                self.take()
                arguments = []
                if not self.accept(")"):
                    while True:
                        arguments.append(self.parse_expression())
                        if self.accept(")"):
                            break
                        self.expect(",")
                node = ("call", node, arguments)
            elif self.peek()[1] == "[":
                self.take()
                index = self.parse_expression()
                self.expect("]")
                node = ("index", node, index)
            else:
                return node

    def parse_primary(self):
        token = self.take()
        kind, value = token[0], token[1]
        if kind == "number":
            return ("lit", float(value) if "." in value else int(value))
        if kind == "string":
            return ("lit", _js_string(value))
        if value == "true":
            return ("lit", True)
        if value == "false":
            return ("lit", False)
        if value == "null":
            return ("lit", None)
        if value == "undefined":
            return ("lit", UNDEFINED)
        if kind == "ident":
            if value in self.regexes:
                return ("lit", self.regexes[value])
            return ("id", value)
        if value == "(":
            # A parenthesised object literal: ({ "ok": "available" }).
            inner = self.parse_expression()
            self.expect(")")
            return inner
        if value == "[":
            items = []
            if not self.accept("]"):
                while True:
                    items.append(self.parse_expression())
                    if self.accept("]"):
                        break
                    self.expect(",")
            return ("array", items)
        if value == "{":
            pairs = []
            if not self.accept("}"):
                while True:
                    key_token = self.take()
                    key = _js_string(key_token[1]) if key_token[0] == "string" \
                        else key_token[1]
                    self.expect(":")
                    pairs.append((key, self.parse_expression()))
                    if self.accept("}"):
                        break
                    self.expect(",")
            return ("object", pairs)
        if value == "/":
            raise QmlSyntaxError(
                "regex literal outside a masked position at %d" % token[2])
        raise QmlSyntaxError("unexpected token %r at %d" % (value, token[2]))


def _truthy(value):
    if value is None or value is False or value is UNDEFINED:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    if isinstance(value, str):
        return value != ""
    return True


def _strict_equal(left, right):
    if left is UNDEFINED or right is UNDEFINED:
        return left is right
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if left is None or right is None:
        return left is None and right is None
    if isinstance(left, str) != isinstance(right, str):
        return False
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, str) and isinstance(right, str):
        return left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left == right
    if isinstance(left, list) and isinstance(right, list):
        return left == right
    return left is right


def _js_string_of(value):
    if value is UNDEFINED:
        return "undefined"
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, str):
        return value
    return str(value)


def _member(target, name):
    if target is UNDEFINED or target is None:
        return UNDEFINED
    if isinstance(target, dict):
        return target.get(name, UNDEFINED)
    if isinstance(target, _Namespace):
        return target.members.get(name, UNDEFINED)
    if isinstance(target, _Regex):
        if name == "test":
            return target.matches
        return UNDEFINED
    if isinstance(target, str):
        if name == "length":
            return len(target)
        if name == "indexOf":
            return lambda needle: target.find(needle)
        if name == "trim":
            return lambda: target.strip()
        if name == "toLowerCase":
            return lambda: target.lower()
        if name == "toUpperCase":
            return lambda: target.upper()
        return UNDEFINED
    if isinstance(target, list):
        if name == "length":
            return len(target)
        if name == "indexOf":
            return lambda needle: target.index(needle) \
                if needle in target else -1
        if name == "join":
            return lambda sep=",": sep.join(_js_string_of(i) for i in target)
        if name == "push":
            return target.append
        return UNDEFINED
    return UNDEFINED


def _evaluate(node, env):
    kind = node[0]
    if kind == "lit":
        return node[1]
    if kind == "id":
        if node[1] not in env:
            raise MissingSymbol(node[1])
        return env[node[1]]
    if kind == "member":
        return _member(_evaluate(node[1], env), node[2])
    if kind == "index":
        target = _evaluate(node[1], env)
        key = _evaluate(node[2], env)
        if isinstance(target, dict):
            return target.get(key, UNDEFINED)
        if isinstance(target, list) and isinstance(key, (int, float)):
            index = int(key)
            return target[index] if 0 <= index < len(target) else UNDEFINED
        return UNDEFINED
    if kind == "array":
        return [_evaluate(item, env) for item in node[1]]
    if kind == "object":
        return {key: _evaluate(value, env) for key, value in node[1]}
    if kind == "un":
        value = _evaluate(node[2], env)
        if node[1] == "!":
            return not _truthy(value)
        if node[1] == "-":
            return -value
        return value
    if kind == "typeof":
        # JavaScript's typeof is the one operator that can name an undeclared
        # binding: `typeof canopyHostStatus` is how a panel asks whether the
        # host registered the probe, so an unknown name is "undefined" here
        # too, never MissingSymbol.
        if isinstance(node[1], tuple) and node[1][0] == "id" \
                and node[1][1] not in env:
            return "undefined"
        value = _evaluate(node[1], env)
        if value is UNDEFINED:
            return "undefined"
        if value is None:
            return "object"
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, (int, float)):
            return "number"
        if isinstance(value, str):
            return "string"
        if callable(value):
            return "function"
        return "object"
    if kind == "cond":
        return _evaluate(node[2] if _truthy(_evaluate(node[1], env)) else node[3],
                         env)
    if kind == "bin":
        operator = node[1]
        if operator == "&&":
            left = _evaluate(node[2], env)
            return _evaluate(node[3], env) if _truthy(left) else left
        if operator == "||":
            left = _evaluate(node[2], env)
            return left if _truthy(left) else _evaluate(node[3], env)
        left = _evaluate(node[2], env)
        right = _evaluate(node[3], env)
        if operator == "+":
            if isinstance(left, str) or isinstance(right, str):
                return _js_string_of(left) + _js_string_of(right)
            return left + right
        if operator == "-":
            return left - right
        if operator == "*":
            return left * right
        if operator == "/":
            return left / right
        if operator == "%":
            return left % right
        if operator == "===":
            return _strict_equal(left, right)
        if operator == "!==":
            return not _strict_equal(left, right)
        if operator == "==":
            return _js_string_of(left) == _js_string_of(right)
        if operator == "!=":
            return _js_string_of(left) != _js_string_of(right)
        if operator == "<":
            return left < right
        if operator == ">":
            return left > right
        if operator == "<=":
            return left <= right
        if operator == ">=":
            return left >= right
        raise QmlSyntaxError("unsupported binary operator %r" % operator)
    if kind == "call":
        callee = _evaluate(node[1], env)
        if not callable(callee):
            raise QmlSyntaxError("call of a non-function")
        arguments = [_evaluate(argument, env) for argument in node[2]]
        return callee(*arguments)
    raise QmlSyntaxError("unsupported expression %r" % (kind,))


def _execute(statements, env):
    for statement in statements:
        _execute_statement(statement, env)


def _execute_statement(statement, env):
    kind = statement[0]
    if kind == "block":
        _execute(statement[1], env)
        return
    if kind == "noop":
        return
    if kind == "return":
        raise _Return(None if statement[1] is None
                      else _evaluate(statement[1], env))
    if kind == "var":
        env[statement[1]] = UNDEFINED if statement[2] is None \
            else _evaluate(statement[2], env)
        return
    if kind == "assign":
        value = _evaluate(statement[3], env)
        if statement[2] == "=":
            env[statement[1]] = value
        elif statement[2] == "+=":
            current = env.get(statement[1])
            if isinstance(current, str) or isinstance(value, str):
                env[statement[1]] = _js_string_of(current) + \
                    _js_string_of(value)
            else:
                env[statement[1]] = current + value
        elif statement[2] == "-=":
            env[statement[1]] = env.get(statement[1]) - value
        return
    if kind == "expr":
        _evaluate(statement[1], env)
        return
    if kind == "if":
        if _truthy(_evaluate(statement[1], env)):
            _execute_statement(statement[2], env)
        elif statement[3] is not None:
            _execute_statement(statement[3], env)
        return
    if kind == "switch":
        subject = _evaluate(statement[1], env)
        cases = statement[2]
        start = None
        default = None
        for position, (label, _body) in enumerate(cases):
            if label is None:
                default = position
            elif _strict_equal(subject, _evaluate(label, env)):
                start = position
                break
        if start is None:
            start = default
        if start is None:
            return
        # JavaScript falls through every later case until a return.
        for _label, body in cases[start:]:
            _execute(body, env)
        return
    raise QmlSyntaxError("unsupported statement %r" % (kind,))


# ---------------------------------------------------------------------------
# Panels as data
# ---------------------------------------------------------------------------

_FUNCTION_RE = re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)\s*\{")
_PROPERTY_RE = re.compile(
    r"\breadonly\s+property\s+(string|int|bool|real|var)\s+"
    r"([A-Za-z_$][\w$]*)\s*:")


def _balanced(source, opening):
    """Return the index of the brace closing ``source[opening]``."""
    depth = 0
    index = opening
    in_string = None
    while index < len(source):
        char = source[index]
        if in_string is not None:
            if char == "\\":
                index += 2
                continue
            if char == in_string:
                in_string = None
            index += 1
            continue
        if char == '"' or char == "'":
            in_string = char
        elif source.startswith("//", index):
            newline = source.find("\n", index)
            index = len(source) if newline < 0 else newline
            continue
        elif source.startswith("/*", index):
            end = source.find("*/", index + 2)
            if end < 0:
                raise QmlSyntaxError("unterminated block comment")
            index = end + 2
            continue
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise QmlSyntaxError("unbalanced braces")


class Panel:
    """One QML file, parsed and executable under the small evaluator above."""

    def __init__(self, path=None, source=None):
        if source is not None:
            self.path = Path(path) if path is not None else None
            self.name = self.path.name if self.path is not None else "<source>"
            self.source = source
        else:
            self.path = Path(path)
            self.name = self.path.name
            self.source = self.path.read_text(encoding="utf-8")
        self.functions = {}
        self.bodies = {}
        self.unparsed = {}
        self.properties = {}
        self._collect_functions()
        self._collect_properties()
        self.overrides = {}

    @classmethod
    def from_source(cls, source, name="<source>"):
        """A panel built from text already in memory, not from a path.

        The callers that need this parse a mutated copy of a shipped file or a
        fixture string; tying them to a path would mean writing a temp file to
        read back what they already hold.
        """
        panel = cls(source=source)
        panel.name = name
        return panel

    # -- parsing ---------------------------------------------------------
    def _collect_functions(self):
        for match in _FUNCTION_RE.finditer(self.source):
            opening = match.end() - 1
            closing = _balanced(self.source, opening)
            body = self.source[opening + 1:closing]
            name = match.group(1)
            self.bodies[name] = body
            masked, regexes = _mask_regex(body)
            try:
                self.functions[name] = _Parser(
                    masked, regexes=regexes).parse_statements()
            except QmlSyntaxError as error:
                # ``for``/``while`` loops and other constructs outside the
                # gate's subset are recorded, never guessed at. The call graph
                # still walks the raw body, so reachability stays honest.
                self.unparsed[name] = str(error)

    def _collect_properties(self):
        env = {"Math": _Namespace(floor=lambda value: int(value // 1))}
        for match in _PROPERTY_RE.finditer(self.source):
            kind, name = match.group(1), match.group(2)
            try:
                masked, regexes = _mask_regex(self.source[match.end():])
                parser = _Parser(masked, regexes=regexes)
                node = parser.parse_expression()
                value = _evaluate(node, env)
            except (QmlSyntaxError, MissingSymbol, TypeError, ValueError,
                    ZeroDivisionError):
                value = None
            if kind == "string" and isinstance(value, str):
                env[name] = value
                self.properties[name] = value
            elif kind == "var" and isinstance(value, (list, dict)):
                env[name] = value
                self.properties[name] = value
            elif kind in ("int", "real", "bool") and isinstance(
                    value, (int, float, bool)):
                env[name] = value
                self.properties[name] = value

    def _base_env(self):
        env = {"Math": _Namespace(floor=lambda value: int(value // 1))}
        env.update(self.properties)
        for name in self.functions:
            env[name] = (lambda *args, _name=name: self.call(_name, *args))
        env.update(self.overrides)
        return env

    # -- execution -------------------------------------------------------
    def has_function(self, name):
        return name in self.functions

    def bind(self, name, function):
        """Replace a panel function with a supplied observation."""
        self.overrides[name] = function

    def call(self, name, *arguments):
        if name not in self.functions:
            raise MissingSymbol(name)
        env = self._base_env()
        parameters = self._parameters(name)
        if len(arguments) > len(parameters):
            raise QmlSyntaxError("%s() takes %d arguments"
                                 % (name, len(parameters)))
        for parameter, value in zip(parameters, arguments):
            env[parameter] = value
        try:
            _execute(self.functions[name], env)
        except _Return as returned:
            return returned.value
        return None

    def call_source(self, name):
        if name not in self.bodies:
            raise MissingSymbol(name)
        return self.bodies[name]

    def _parameters(self, name):
        match = re.search(r"\bfunction\s+%s\s*\(([^)]*)\)" % re.escape(name),
                          self.source)
        if not match:
            raise MissingSymbol(name)
        return [part.strip().split("=")[0].strip()
                for part in match.group(1).split(",") if part.strip()]

    def reachable(self, entry):
        """Every function name reachable from ``entry`` through its body."""
        seen = set()
        pending = [entry]
        while pending:
            current = pending.pop()
            if current in seen or current not in self.functions:
                continue
            seen.add(current)
            body = self.call_source(current)
            for called in re.findall(r"\b([A-Za-z_$][\w$]*)\s*\(", body):
                if called in self.functions:
                    pending.append(called)
        return seen


def observation_view(domain, **overrides):
    """The probe view both panels read when the host reported a status."""
    view = {
        "domain": domain,
        "status": "unknown",
        "status_label": "Unknown — no host status",
        "source": "host-status",
        "observed": True,
        "availability": "AVAILABLE",
        "control": {"allowed": False, "reason": "no-host-interface",
                    "disclosure": CONTROL_DISCLOSURE},
        "settings": {"allowed": False, "reason": "bridge-disabled",
                     "disclosure": "Unavailable — host control bridge disabled"},
    }
    view.update(OBSERVATIONS[domain])
    view.update(overrides)
    return view


def unobserved_view(domain, source):
    """The same probe, registered but reporting nothing for this domain."""
    view = observation_view(domain)
    view.update({"status": "unknown", "observed": False,
                 "availability": "UNAVAILABLE", "source": source})
    for key in ("detail_kind", "detail_value"):
        view.pop(key, None)
    return view


def _strip_badge_prefix(sentence, badge):
    """Return the sentence without a leading ``<badge> — `` marker.

    Both panels badge a read-only row with the same word. Settings folds that
    word into its sentence; quick controls keeps it in the badge only. The
    *observation* is the same either way, and this helper is what lets the gate
    compare the observation separately from the composition (which is compared
    verbatim by its own test).
    """
    prefix = badge + SHARED_VOCABULARY["badge_separator"]
    if isinstance(sentence, str) and sentence.startswith(prefix):
        return sentence[len(prefix):]
    return sentence


class Disagreement:
    """One state where the two panels say different things.

    The file names are the two *panels*, not the (possibly scratch-copy) path
    each side was loaded from: a copy stands in for the shipped file.
    """

    def __init__(self, domain, state, kind, quick, settings,
                 quick_file=QUICK_NAME, settings_file=SETTINGS_NAME):
        self.domain = domain
        self.state = state
        self.kind = kind
        self.quick = quick
        self.settings = settings
        self.quick_file = quick_file
        self.settings_file = settings_file

    def __str__(self):
        return ("%s/%s %s disagrees: %s (%s) says %r; %s says %r"
                % (self.domain, self.state, self.kind,
                   self.quick_file, self.quick_file.split("/")[-1],
                   self.quick, self.settings_file, self.settings,
                   ))

    def flat(self):
        return ("%s/%s %s: %s %r != %s %r"
                % (self.domain, self.state, self.kind,
                   self.quick_file, self.quick,
                   self.settings_file, self.settings))

def quick_sentence(panel, domain, state, view=None, adapter=True):
    """The sentence quick controls builds for ``state`` from one probe view."""
    supplied = view if view is not None else observation_view(domain)
    panel.bind("viewFor", lambda key: supplied if key == domain
               else observation_view(key))
    panel.bind("adapterPresentFor", lambda key: adapter)
    return panel.call("sentenceFor", state, domain)


def quick_no_status(panel, domain, cause):
    """The sentence quick controls builds when the probe reported nothing."""
    if cause == "absent":
        return quick_sentence(panel, domain, "unavailable",
                              view=unobserved_view(domain, "none"),
                              adapter=False)
    if cause == "unreadable":
        return quick_sentence(panel, domain, "unavailable",
                              view=unobserved_view(domain, "none"))
    return quick_sentence(panel, domain, "unavailable",
                          view=unobserved_view(domain, "host-status"))


def settings_sentence(panel, domain, cause=None, observed=True):
    """The sentence settings builds for the same probe reading."""
    if observed:
        reading = {"state": "observed", "view": observation_view(domain)}
    else:
        reading = {"state": cause}
    panel.bind("hostReading", lambda key: reading)
    return panel.call("hostStateSentence", domain)


def compare_vocabulary(quick, settings):
    """Compare every shared sentence, naming both files and both strings."""
    problems = []

    def record(domain, state, kind, quick_text, settings_text):
        if quick_text != settings_text:
            problems.append(Disagreement(
                domain, state, kind, quick_text, settings_text))

    for domain in SHARED_VOCABULARY["domains"]:
        # Status present and controllable.
        record(domain, STATE_CONTROLLABLE, "sentence",
               quick_sentence(quick, domain, "available"),
               settings_sentence(settings, domain))
        # No status, from each of the three causes.
        for cause in NO_STATUS_CAUSES:
            record(domain, STATE_NO_STATUS + " (%s)" % cause, "sentence",
                   quick_no_status(quick, domain, cause),
                   settings_sentence(settings, domain, cause=cause,
                                     observed=False))
    return problems


def compare_read_only_state(quick, settings):
    """Compare the state both panels render identically: observed, no control.

    Quick controls paints ``stateReadOnly``; settings paints ``readOnly``. Both
    are answering the same question — the host reported a status Classic may
    not change — so both the badge word and the sentence must match.
    """
    problems = []
    badge = SHARED_VOCABULARY["badge"]
    for domain in SHARED_VOCABULARY["domains"]:
        quick_badge = quick.call("stateLabel", "read-only")
        settings.bind("viewFor", lambda key: {
            "key": key, "title": domain, "value": "", "available": False,
            "disclosure": settings_sentence(settings, domain),
            "readOnly": True, "source": "host-status"})
        settings_badge = settings.call("rowBadgeText", domain)
        if quick_badge != settings_badge:
            problems.append(Disagreement(
                domain, STATE_READ_ONLY, "badge", quick_badge, settings_badge))
        quick_text = quick_sentence(quick, domain, "read-only")
        settings_text = settings_sentence(settings, domain)
        if quick_text != settings_text:
            problems.append(Disagreement(
                domain, STATE_READ_ONLY, "row text", quick_text, settings_text))
        # The observation underneath the composition must still be one sentence.
        if _strip_badge_prefix(quick_text, badge) != \
                _strip_badge_prefix(settings_text, badge):
            problems.append(Disagreement(
                domain, STATE_READ_ONLY, "observation",
                _strip_badge_prefix(quick_text, badge),
                _strip_badge_prefix(settings_text, badge)))
    return problems


# ---------------------------------------------------------------------------
# Accessible name composition
#
# Each panel announces a row as three parts: the domain, the badge word, the
# sentence. How it builds that name is read from the file: settings declares a
# composer (``rowAccessibleName``) with an explicit part list and join
# separator; quick controls composes the name inline in its delegate. Both are
# parsed, never restated.
# ---------------------------------------------------------------------------

_PART_BY_CALL = (
    ("titleFor", "title"),
    ("rowBadgeText", "badge"),
    ("rowBadgeFor", "badge"),
    ("stateLabel", "badge"),
    ("statusFor", "sentence"),
    ("rowSentence", "sentence"),
    ("stateDetailFor", "detail"),
)


def _classify_part(expression):
    for call, part in _PART_BY_CALL:
        if re.search(r"\b%s\s*\(" % re.escape(call), expression):
            return part
    return None


def _node_text_binding(panel, position):
    """The ``text:`` binding of the object that owns ``position``."""
    start = panel.source.rfind("objectName:", 0, position)
    segment = panel.source[max(start, 0):position]
    match = re.search(r"\btext:\s*(.+?)(?=\n\s*(?:Accessible\.|objectName:|"
                      r"color:|font\.|Layout\.|horizontalAlignment:|"
                      r"elide:|wrapMode:|activeFocusOnTab:))", segment, re.S)
    return match.group(1).strip() if match else ""


def _resolve_part_expression(body, expression):
    """Follow a bare local variable to the value it was assigned."""
    expression = expression.strip().rstrip(";")
    if re.fullmatch(r"[A-Za-z_$][\w$]*", expression):
        assigned = re.search(r"\b(?:var|let|const)\s+%s\s*=\s*([^\n;]+)"
                             % re.escape(expression), body)
        if assigned:
            return assigned.group(1)
    return expression


def accessible_composition(panel):
    """The row announcement: ordered parts plus the separator between them."""
    if panel.has_function("rowAccessibleName"):
        body = panel.call_source("rowAccessibleName")
        head = re.search(r"var\s+parts\s*=\s*\[([^\]]*)\]", body)
        expressions = []
        if head:
            expressions.extend(part.strip()
                               for part in head.group(1).split(",")
                               if part.strip())
        expressions.extend(re.findall(r"parts\.push\(\s*([^;]+?)\)\s*[;\n]",
                                      body))
        separator = re.search(r"\.join\(\s*\"([^\"]*)\"\s*\)", body)
        parts = []
        for expression in expressions:
            part = _classify_part(_resolve_part_expression(body, expression))
            if part and part not in parts:
                parts.append(part)
        return {"row_parts": parts,
                "separator": separator.group(1) if separator else None,
                "composer": "rowAccessibleName"}
    marker = panel.source.find('objectName: "canopyQuickControlRow"')
    if marker < 0:
        raise MissingSymbol("canopyQuickControlRow")
    name_at = panel.source.find("Accessible.name:", marker)
    if name_at < 0:
        raise MissingSymbol("Accessible.name on the row")
    expression = panel.source[name_at + len("Accessible.name:"):]
    end = re.search(r"\n\s*(?:Accessible\.|\}|Button|Label|RowLayout|"
                    r"ColumnLayout|Rectangle)", expression)
    expression = expression[:end.start()] if end else expression
    parts = []
    for piece in expression.split("+"):
        part = _classify_part(piece)
        if part and part not in parts:
            parts.append(part)
    separator = None
    return {"row_parts": parts, "separator": separator,
            "composer": "row Accessible.name"}


def quick_badge_node(panel):
    """The quick-controls badge label and its own accessible name parts."""
    anchor = panel.source.find('objectName: "canopyQuickState"')
    if anchor < 0:
        raise MissingSymbol("canopyQuickState")
    name_at = panel.source.find("Accessible.name:", anchor)
    if name_at < 0:
        raise MissingSymbol("Accessible.name on the badge")
    expression = panel.source[name_at + len("Accessible.name:"):]
    end = re.search(r"\n\s*(?:Accessible\.|color:|font\.|\})", expression)
    expression = expression[:end.start()] if end else expression
    parts = []
    for piece in expression.split("+"):
        piece = piece.strip()
        if piece == "text":
            part = _classify_part(_node_text_binding(panel, name_at))
        else:
            part = _classify_part(piece)
        if part and part not in parts:
            parts.append(part)
    literal = re.search(r"\"([^\"]*)\"", expression)
    return {"parts": parts, "separator": literal.group(1) if literal else None}
