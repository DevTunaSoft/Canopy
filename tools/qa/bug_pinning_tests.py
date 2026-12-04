#!/usr/bin/env python3
"""Find test assertions that pin a defect instead of guarding behaviour.

A bug-pinning test is one that can only stay green while the product is
wrong.  It reads source text (a function body or a whole file), extracts a
literal, and asserts that the literal is present.  When someone fixes the
defect, the source text changes in exactly the place the test pinned, and the
test goes red even though behaviour improved.  That is worse than no test: it
reports green while the defect is live and blocks the repair.

This tool parses the test tree and classifies every assertion that reads
source text:

``source-shape``
    The assertion requires a code expression or statement to be written a
    particular way: ``return disclosureFor(domain)``, ``3 < bestPriority``,
    ``if (state === stateUnavailable) {``.  A behaviour-preserving refactor or
    a correct fix changes the shape and fails the test.

``literal-presence``
    The assertion requires a particular literal token to occur somewhere in
    the source: UI copy, an ``objectName``, a property binding, a constant
    value.  Less about logic, but still a text pin, and still able to block a
    correct change of that literal.

``mirror-of-mirror``
    The test's only subject is another test's expectation: it reads
    ``tests/test_*.py`` (or imports a constant from one) and asserts that the
    other test's table/line is present.  The expectation is duplicated, so a
    fix has to be made twice and the copy can certify the stale value.

``legitimate``
    A real pin on a frozen artifact: a digest/checksum, frozen asset bytes, a
    FIXME/known-debt ledger, or an assertion about a *forbidden* string
    (``assertNotIn``/``assertNotRegex``/``assertFalse(x in text)``).  These
    are excluded from the ranking.  The exclusion rule is stated once, here:

        A pin is legitimate when the pinned value is the thing under
        contract (bytes, a digest, a known-debt record), or when the
        assertion forbids text rather than requiring it.  A digest pin
        cannot block a correct fix because a correct fix to behaviour does
        not change the frozen bytes; a forbidden-string assertion cannot
        block a fix because removing the bad token keeps it green.  Any
        assertion that *requires* an implementation-shaped string in live
        source is not a pin on an artifact and is in scope.

Ranking
-------
Findings carry a ``blocking_score`` (0-100): the estimated chance that a
correct behavioural fix fails the assertion.  Frozen-artifact pins score 0.
The ranking is a heuristic, printed with its reasons so a reviewer can
disagree; it is not a gate.  The tool is read-only and exits 0 in report
mode even when findings exist.

Usage
    python tools/qa/bug_pinning_tests.py [report|summary|json] [--root PATH]
        [--top N] [--class CLASS]

Exit codes
    0  analysis completed
    2  the root or tests directory is missing/unreadable
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]

CLASSES = ("source-shape", "literal-presence", "mirror-of-mirror", "legitimate")

# Calls that produce live source text or a slice of it.  The list is
# deliberately name-based: these helpers are local to each test module, so
# there is no shared import to introspect.  Any function whose body reads a
# file or slices a source parameter is also discovered dynamically.
READER_CALLS = frozenset({
    "read_text", "read_text_utf8", "getsource", "getsourcefile",
    "qml_function", "function_block", "function_body", "block_body",
    "_function", "_function_body", "_body", "body", "block",
    "code_only", "strip_comments", "source_of", "read_source",
    "function_source", "extract_function", "_code", "codes",
})

# Calls/methods whose presence means a function returns live source text.
SOURCE_SLICERS = frozenset({"index", "rindex", "splitlines", "split",
                            "getsource", "read_text"})

# Tokens that make a required string look like code rather than prose.
CODE_PATTERN = re.compile(
    r"(?:^|\s)(?:return|if|else|elif|for|while|switch|case|var|let|const|"
    r"function|try|catch|throw|new)\b"
    r"|===|!==|&&|\|\||\+\+|--|=>"
    r"|\b[a-zA-Z_$][\w$.]*\s*\([^)]*\)"
    r"|\b[\w$.]+\s*(?:<|>|<=|>=|==|!=)\s*[\w$.\-]"
    r"|[{};]"
)

# A comparison with a hard-coded rank/priority/count is the classic pinned
# defect: the number *is* the bug.
RANK_PATTERN = re.compile(r"\b\d+\s*(?:<|>|<=|>=|===|==|!==|!=)\s*[A-Za-z_$]")

DIGEST_PATTERN = re.compile(r"^[0-9a-f]{32,128}$")
DIGEST_NAME = re.compile(
    r"(?:sha256|sha1|sha512|digest|checksum|manifest_sha)", re.I)
DEBT_NAME = re.compile(r"(?:FIXME|KNOWN[_ ]?DEBT|TODO|KNOWN[_ ]?BAD|"
                       r"LEDGER|ACCEPTED[_ ]?DEFECT)", re.I)
PROSE_PATTERN = re.compile(r"^[A-Z][^(){}=;&]*[.!?]?$")

DATA_SUFFIXES = (".json", ".toml", ".yaml", ".yml", ".txt", ".csv")

ASSERT_IN = frozenset({"assertIn", "assertNotIn", "assertRegex",
                       "assertNotRegex", "assertMultiLineEqual"})
ASSERT_BOOL = frozenset({"assertTrue", "assertFalse"})

FORBIDDEN_ASSERTS = frozenset({"assertNotIn", "assertNotRegex",
                               "assertNotEqual"})


def _call_name(node: ast.AST) -> str:
    """Dotted name for a Call's func, or '' when it is not a plain name."""
    func = getattr(node, "func", None)
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts = [func.attr]
        base = func.value
        while isinstance(base, ast.Attribute):
            parts.append(base.attr)
            base = base.value
        if isinstance(base, ast.Name):
            parts.append(base.id)
        return ".".join(reversed(parts))
    return ""


def _assert_name(call: ast.Call) -> str:
    name = _call_name(call)
    return name.rsplit(".", 1)[-1] if name else ""


def _string_value(node: ast.AST) -> str | None:
    """Best-effort literal text for a constant, f-string or ``%`` template."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        chunks = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                chunks.append(str(value.value))
            else:
                chunks.append("<expr>")
        return "".join(chunks)
    if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod)
            and isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, str)):
        # ``"quick.opened === true && %d < bestPriority" % rank``: the template
        # is the pinned shape; the substituted value is not.
        return re.sub(r"%[-+ #0]*\d*(?:\.\d+)?[drifixX]",
                      "0", re.sub(r"%[-+ #0]*\d*(?:\.\d+)?[seEgGc]",
                                  "<expr>", node.left.value))
    return None


def _unparse(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:  # pragma: no cover - old/invalid AST
        return "<unprintable>"


def _targets(node: ast.AST) -> Iterator[str]:
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if isinstance(target, ast.Name):
                yield target.id
            elif isinstance(target, ast.Attribute):
                # ``self.text`` / ``cls.text``: store by attribute name so an
                # instance read in a test resolves to the class-level value.
                yield "@" + target.attr
    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        yield node.target.id


def _looks_like_source_assignment(value: ast.AST) -> bool:
    if isinstance(value, ast.Call):
        name = _call_name(value).rsplit(".", 1)[-1]
        if name in READER_CALLS:
            return True
    if isinstance(value, (ast.ListComp, ast.GeneratorExp)):
        return _looks_like_source_assignment(value.elt)
    if isinstance(value, ast.DictComp):
        return (_looks_like_source_assignment(value.key)
                or _looks_like_source_assignment(value.value))
    if isinstance(value, ast.Dict):
        return any(_looks_like_source_assignment(v) for v in value.values)
    if isinstance(value, (ast.BinOp, ast.JoinedStr, ast.Subscript)):
        for child in ast.walk(value):
            if isinstance(child, ast.Call):
                name = _call_name(child).rsplit(".", 1)[-1]
                if name in READER_CALLS:
                    return True
    return False


FUNCTION_BODY_CALLS = frozenset({
    "qml_function", "function_block", "function_body", "block_body",
    "_function", "_function_body", "_body", "body", "block",
    "function_source", "extract_function",
})


def _is_body_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    return _call_name(node).rsplit(".", 1)[-1] in FUNCTION_BODY_CALLS


def _is_test_python(path: str) -> bool:
    """A path that names another test module (``test_*.py``)."""
    name = Path(path.replace("\\", "/")).name
    return name.endswith(".py") and name.startswith("test_")


def _parses_data(node: ast.AST) -> bool:
    """True when the expression parses a data file rather than source."""
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            name = _call_name(child)
            if name in ("json.loads", "json.load", "tomllib.load",
                        "tomllib.loads", "yaml.safe_load", "csv.reader"):
                return True
    return False


def _static_path(node: ast.AST) -> str | None:
    """Recover a literal path such as 'tests/test_x.py' from an expression."""
    candidates = []
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            text = child.value
            if re.search(r"\.(?:py|qml|cpp|h|json|md|txt|sh|cmake)$", text):
                candidates.append(text)
    if not candidates:
        return None
    # Prefer the longest concrete path; the read call usually names the file.
    candidates.sort(key=len)
    return candidates[-1]


@dataclass
class Finding:
    path: str
    line: int
    test: str
    klass: str
    assertion: str
    subject: str
    reason: str
    blocking_score: int

    def key(self) -> tuple:
        return (self.path, self.line, self.assertion, self.klass)


@dataclass
class _Facts:
    source_names: set[str] = field(default_factory=set)
    source_attrs: set[str] = field(default_factory=set)
    source_dicts: set[str] = field(default_factory=set)
    helpers: set[str] = field(default_factory=set)
    test_file_sources: set[str] = field(default_factory=lambda: set())
    data_names: set[str] = field(default_factory=lambda: set())
    body_names: set[str] = field(default_factory=lambda: set())
    digest_names: set[str] = field(default_factory=set)
    debt_names: set[str] = field(default_factory=set)

    def clone(self) -> "_Facts":
        return _Facts(
            source_names=set(self.source_names),
            source_attrs=set(self.source_attrs),
            source_dicts=set(self.source_dicts),
            helpers=set(self.helpers),
            test_file_sources=set(self.test_file_sources),
            data_names=set(self.data_names),
            body_names=set(self.body_names),
            digest_names=set(self.digest_names),
            debt_names=set(self.debt_names),
        )


def _record_source(facts: _Facts, name: str) -> None:
    if name.startswith("@"):
        facts.source_attrs.add(name)
    else:
        facts.source_names.add(name)


def _scope_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Descendants of one scope, excluding nested defs and classes."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                              ast.ClassDef, ast.Lambda)):
            continue
        yield child
        yield from _scope_nodes(child)


def _mentions_source(node: ast.AST, facts: _Facts) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id in facts.source_names:
            return True
        if isinstance(child, ast.Call):
            name = _call_name(child).rsplit(".", 1)[-1]
            if name in facts.helpers or name in READER_CALLS:
                return True
    return False


class _Collector(ast.NodeVisitor):
    """First pass: module-level names/functions that hold live source text."""

    def __init__(self, facts: _Facts):
        self.facts = facts
        self.test_nodes: list[ast.FunctionDef] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if node.name.startswith("test_"):
            # Test bodies are analysed separately so a local name cannot
            # inherit the meaning of an unrelated module-level name.
            self.test_nodes.append(node)
            return
        if _function_returns_source(node):
            self.facts.helpers.add(node.name)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        names = list(_targets(node))
        if not names:
            self.generic_visit(node)
            return
        name = names[0]
        if _looks_like_source_assignment(node.value):
            _record_source(self.facts, name)
            if isinstance(node.value, ast.Dict) or isinstance(
                    node.value, (ast.DictComp, ast.ListComp)):
                self.facts.source_dicts.add(name)
            path = _static_path(node.value)
            if path and _is_test_python(path):
                self.facts.test_file_sources.add(name)
            if path and path.lower().endswith(DATA_SUFFIXES):
                self.facts.data_names.add(name)
            if _parses_data(node.value):
                self.facts.data_names.add(name)
            if _is_body_call(node.value):
                self.facts.body_names.add(name)
        if DIGEST_NAME.search(name) or _value_is_digest(node.value):
            self.facts.digest_names.add(name)
        if DEBT_NAME.search(name):
            self.facts.debt_names.add(name)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name) and node.value is not None:
            if _looks_like_source_assignment(node.value):
                self.facts.source_names.add(node.target.id)
                path = _static_path(node.value)
                if path and _is_test_python(path):
                    self.facts.test_file_sources.add(node.target.id)
                if path and path.lower().endswith(DATA_SUFFIXES):
                    self.facts.data_names.add(node.target.id)
            if DIGEST_NAME.search(node.target.id) or _value_is_digest(node.value):
                self.facts.digest_names.add(node.target.id)
        self.generic_visit(node)


def _value_is_digest(node: ast.AST) -> bool:
    text = _string_value(node)
    if text and DIGEST_PATTERN.match(text):
        return True
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and _call_name(child).rsplit(".", 1)[-1] in (
                "hexdigest", "sha256", "sha1", "md5"):
            return True
    return False


def _function_returns_source(node: ast.FunctionDef) -> bool:
    """A local helper that returns a slice/read of source text."""
    params = {arg.arg for arg in node.args.args}
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            name = _call_name(child).rsplit(".", 1)[-1]
            if name in SOURCE_SLICERS:
                # `text.index(...)` / `read_text()`: slicing a source string.
                base = child.func.value if isinstance(child.func, ast.Attribute) else None
                if isinstance(base, ast.Name) and base.id in params:
                    return True
                if name in ("getsource", "read_text"):
                    return True
        if isinstance(child, ast.Return) and child.value is not None:
            value = child.value
            if isinstance(value, ast.Subscript) and isinstance(value.value, ast.Name):
                if value.value.id in params:
                    return True
            if isinstance(value, ast.BinOp) and _mentions_name(value, params):
                if isinstance(value.op, (ast.Add, ast.Mod)):
                    return True
    return False


def _mentions_name(node: ast.AST, names: set[str]) -> bool:
    return any(isinstance(child, ast.Name) and child.id in names
               for child in ast.walk(node))


class Analyzer:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.findings: list[Finding] = []

    # -- name tracing -----------------------------------------------------
    def _is_source_expr(self, node: ast.AST, facts: _Facts) -> bool:
        if isinstance(node, ast.Name):
            return node.id in facts.source_names
        if isinstance(node, ast.Attribute):
            return ("@" + node.attr) in facts.source_attrs
        if isinstance(node, ast.Subscript):
            base = node.value
            return (self._is_source_expr(base, facts)
                    or (isinstance(base, ast.Name) and base.id in facts.source_dicts))
        if isinstance(node, ast.Call):
            name = _call_name(node).rsplit(".", 1)[-1]
            return name in facts.helpers or name in READER_CALLS
        if isinstance(node, (ast.BinOp, ast.JoinedStr)):
            return any(self._is_source_expr(child, facts)
                       for child in ast.iter_child_nodes(node))
        return False

    def _is_function_body(self, node: ast.AST) -> bool:
        return _is_body_call(node)

    def _source_is_test_file(self, node: ast.AST, facts: _Facts) -> bool:
        if isinstance(node, ast.Name) and node.id in facts.test_file_sources:
            return True
        path = _static_path(node)
        return bool(path and _is_test_python(path))

    def _is_data_expr(self, node: ast.AST, facts: _Facts) -> bool:
        if isinstance(node, ast.Name) and node.id in facts.data_names:
            return True
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            if node.value.id in facts.data_names:
                return True
        if _parses_data(node):
            return True
        path = _static_path(node)
        return bool(path and path.lower().endswith(DATA_SUFFIXES))

    # -- classification ---------------------------------------------------
    def _bool_subject(self, node: ast.AST,
                      facts: _Facts) -> tuple[ast.AST | None, ast.AST | None]:
        """Resolve ``assertTrue/False(x in text)`` to (source, member)."""
        if (isinstance(node, ast.Compare) and len(node.ops) == 1
                and isinstance(node.ops[0], (ast.In, ast.NotIn))):
            return node.comparators[0], node.left
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("startswith", "endswith", "count",
                                       "find", "index")):
            if self._is_source_expr(node.func.value, facts):
                return node.func.value, node
        return node, None

    def _classify(self, call: ast.Call, member: ast.AST | None, subject: ast.AST,
                  facts: _Facts,
                  expression: ast.AST | None = None) -> tuple[str, str, int]:
        assertion = _assert_name(call)
        literal = _string_value(member) if member is not None else None
        subject_text = _unparse(subject)

        # Forbidden-string assertions cannot block a fix: removing the bad
        # token keeps them green.  This is the documented exclusion rule.
        if assertion in FORBIDDEN_ASSERTS:
            return ("legitimate",
                    "forbids text instead of requiring it; a correct fix that "
                    "removes the token stays green", 0)
        if member is not None and facts.digest_names & _names(member):
            return ("legitimate",
                    "digest/checksum pin on frozen bytes; a behavioural fix "
                    "does not change the pinned bytes", 0)
        if assertion in ASSERT_BOOL:
            # ``assertFalse("bad" in text)`` / ``assertTrue("bad" not in text)``
            # is the same forbidden shape.
            expression_text = _unparse(expression if expression is not None
                                       else (member if member is not None
                                             else subject))
            if re.search(r"\b(?:not\s+)?in\b", expression_text):
                forbidden = (assertion == "assertFalse"
                             or " not in " in " %s " % expression_text)
                if forbidden:
                    return ("legitimate",
                            "forbids text (`assertFalse(x in source)` or "
                            "`assertTrue(x not in source)`); cannot block the "
                            "removal of a defect", 0)

        if DIGEST_NAME.search(subject_text) or (
                literal is not None and DIGEST_PATTERN.match(literal)):
            return ("legitimate",
                    "digest/checksum pin on frozen bytes; a behavioural fix "
                    "does not change the pinned bytes", 0)

        if facts.debt_names & _names(subject):
            return ("legitimate",
                    "known-debt/FIXME ledger entry, not a product expectation", 0)

        if self._is_data_expr(subject, facts):
            return ("legitimate",
                    "assertion is over parsed data (JSON/TOML/text fixture), "
                    "not over source text; it does not pin an implementation",
                    0)

        if self._source_is_test_file(subject, facts) or (
                member is not None and self._source_is_test_file(member, facts)):
            return ("mirror-of-mirror",
                    "asserts that another test's own expectation table/line "
                    "is present; the expectation is duplicated, so a fix must "
                    "be made twice and the copy can certify the stale value",
                    55)

        if literal is None:
            # A table lookup (DISCLOSURES[reason]) or computed expectation.
            text = _unparse(member) if member is not None else _unparse(subject)
            return ("literal-presence",
                    "requires a literal from a test-side table to appear in "
                    "source; the table duplicates product text", 25)

        in_body = self._is_function_body(subject) or (
            isinstance(subject, ast.Name) and subject.id in facts.body_names)
        code_like = bool(CODE_PATTERN.search(literal))
        rank_like = bool(RANK_PATTERN.search(literal))

        if code_like:
            score = 50
            reasons = ["requires an implementation-shaped expression in source"]
            if in_body:
                score += 12
                reasons.append("pin is scoped to a function body, so any "
                               "refactor of that body fails it")
            if re.search(r"\breturn\b", literal):
                score += 8
                reasons.append("pins an exact return statement")
            if re.search(r"\breturn\b[^;]*\(", literal):
                score += 10
                reasons.append("pins an exact call expression as the return "
                               "value, so replacing the call fails it")
            if rank_like:
                score += 20
                reasons.append("pins a numeric rank/comparison; the number "
                               "itself is the defect")
            if "\n" in literal or "  " in literal:
                score += 5
                reasons.append("pins exact indentation/newlines")
            return ("source-shape", "; ".join(reasons), min(score, 95))

        score = 20
        reasons = ["requires an exact literal to appear in source"]
        if literal and PROSE_PATTERN.match(literal) and len(literal) >= 30:
            score += 22
            reasons.append("pins exact user-visible wording, so any copy fix "
                           "fails it")
        if ":" in literal and re.search(r"\w\s*:", literal):
            score += 8
            reasons.append("pins a property binding line")
        if assertion in ("assertRegex", "assertNotRegex"):
            score += 5
            reasons.append("regular expression couples the test to formatting")
        return ("literal-presence", "; ".join(reasons), min(score, 60))

    # -- walk -------------------------------------------------------------
    def analyze_file(self, path: Path) -> list[Finding]:
        try:
            source = path.read_text(encoding="utf-8-sig")
            tree = ast.parse(source, filename=str(path))
        except (OSError, SyntaxError, UnicodeError):
            return []
        facts = _Facts()
        collector = _Collector(facts)
        collector.visit(tree)
        relative = path.relative_to(self.root).as_posix()
        found: list[Finding] = []
        for test_node in collector.test_nodes:
            local = facts.clone()
            self._apply_locals(local, test_node)
            for call in _assert_calls(test_node):
                finding = self._finding(relative, test_node.name, call, local)
                if finding is not None:
                    found.append(finding)
        found.sort(key=lambda item: item.line)
        return found

    @staticmethod
    def _apply_locals(facts: _Facts, test_node: ast.FunctionDef) -> None:
        """Fold the test method's own assignments into a scoped fact set."""
        assignments = [node for node in _scope_nodes(test_node)
                       if isinstance(node, (ast.Assign, ast.AnnAssign))]
        for _ in range(3):
            for node in assignments:
                if not isinstance(node.value, ast.AST):
                    continue
                names = list(_targets(node))
                if not names:
                    continue
                name = names[0]
                if _looks_like_source_assignment(node.value):
                    _record_source(facts, name)
                    if isinstance(node.value, (ast.Dict, ast.DictComp,
                                               ast.ListComp)):
                        facts.source_dicts.add(name)
                    path = _static_path(node.value)
                    if path and _is_test_python(path):
                        facts.test_file_sources.add(name)
                    if path and path.lower().endswith(DATA_SUFFIXES):
                        facts.data_names.add(name)
                    if _parses_data(node.value):
                        facts.data_names.add(name)
                    if _is_body_call(node.value):
                        facts.body_names.add(name)
                elif name in facts.source_names and not _mentions_source(
                        node.value, facts):
                    # Explicit shadow: this method's ``text`` is built from
                    # something else, not read from the product source.
                    facts.source_names.discard(name)
                    facts.source_attrs.discard(name)

    def _finding(self, relative: str, test: str, call: ast.Call,
                 facts: _Facts) -> Finding | None:
        assertion = _assert_name(call)
        if not assertion:
            return None
        args = list(call.args)
        if not args:
            return None
        if _digest_assertion(assertion, args):
            return Finding(
                path=relative, line=call.lineno, test=test, klass="legitimate",
                assertion=assertion,
                subject=_unparse(args[0])[:160],
                reason="digest/checksum regex or computed hash compared with a "
                       "literal; it pins frozen bytes, not live source shape",
                blocking_score=0,
            )

        member: ast.AST | None = None
        subject: ast.AST | None = None
        if assertion in ("assertIn", "assertNotIn"):
            if len(args) < 2:
                return None
            member, subject = args[0], args[1]
        elif assertion in ("assertRegex", "assertNotRegex"):
            # unittest signature: assertRegex(text, expected_regex).
            if len(args) < 2:
                return None
            subject, member = args[0], args[1]
        elif assertion in ("assertEqual", "assertNotEqual",
                           "assertMultiLineEqual"):
            if len(args) < 2:
                return None
            first_is_source = self._is_source_expr(args[0], facts)
            second_is_source = self._is_source_expr(args[1], facts)
            if first_is_source and not second_is_source:
                subject, member = args[0], args[1]
            elif second_is_source and not first_is_source:
                subject, member = args[1], args[0]
            else:
                return None
        elif assertion in ASSERT_BOOL:
            subject, member = self._bool_subject(args[0], facts)
            if subject is None:
                return None
        else:
            return None

        if subject is None or not self._is_source_expr(subject, facts):
            return None

        klass, reason, score = self._classify(
            call, member, subject, facts,
            expression=args[0] if assertion in ASSERT_BOOL else None)
        literal = _string_value(member) if member is not None else None
        quoted = literal if literal is not None else _unparse(member) if member is not None else ""
        quoted = quoted.replace("\n", "\\n")
        if len(quoted) > 160:
            quoted = quoted[:157] + "..."
        return Finding(
            path=relative,
            line=call.lineno,
            test=test,
            klass=klass,
            assertion=assertion,
            subject=quoted,
            reason=reason,
            blocking_score=score,
        )

    def run(self) -> list[Finding]:
        tests = self.root / "tests"
        if not tests.is_dir():
            raise SystemExit("FAIL: tests directory not found under %s"
                             % self.root)
        for path in sorted(tests.rglob("test_*.py")):
            self.findings.extend(self.analyze_file(path))
        # Deduplicate identical (path, line, assertion) from subTest loops.
        seen = set()
        unique = []
        for finding in self.findings:
            if finding.key() in seen:
                continue
            seen.add(finding.key())
            unique.append(finding)
        unique.sort(key=lambda item: (-item.blocking_score, item.path, item.line))
        self.findings = unique
        return unique


def _digest_assertion(assertion: str, args: Sequence[ast.AST]) -> bool:
    """True when an equality/regex assertion pins a digest, not source text."""
    if assertion not in ("assertEqual", "assertNotEqual", "assertRegex",
                         "assertNotRegex"):
        return False
    for arg in args:
        if isinstance(arg, ast.Call):
            name = _call_name(arg).rsplit(".", 1)[-1]
            if name in ("hexdigest", "sha256", "sha1", "sha512", "md5"):
                return True
        if isinstance(arg, ast.Name) and DIGEST_NAME.search(arg.id):
            return True
        text = _string_value(arg)
        if text:
            if DIGEST_PATTERN.match(text):
                return True
            if re.search(r"\[\^?0-9a-f\]\{?(?:32|40|64)", text):
                return True
    return False


def _names(node: ast.AST | None) -> set[str]:
    if node is None:
        return set()
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _assert_calls(node: ast.AST) -> Iterator[ast.Call]:
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and _assert_name(child).startswith(
                ("assert", "failUnless", "failIf")):
            yield child


def summarize(findings: Sequence[Finding]) -> dict:
    counts = {klass: 0 for klass in CLASSES}
    files = set()
    for finding in findings:
        counts[finding.klass] = counts.get(finding.klass, 0) + 1
        files.add(finding.path)
    return {
        "assertions": len(findings),
        "files": len(files),
        "by_class": counts,
        "top": findings[0].blocking_score if findings else 0,
    }


def render(findings: Sequence[Finding], top: int = 10) -> str:
    summary = summarize(findings)
    lines = [
        "Bug-pinning assertion audit",
        "===========================",
        "Scanned %(files)d test files, classified %(assertions)d assertions "
        "that pin source text or a frozen artifact." % summary,
        "",
        "By class:",
    ]
    for klass in CLASSES:
        lines.append("  %-18s %4d" % (klass, summary["by_class"].get(klass, 0)))
    lines += ["", "Top %d by blocking score (would a correct fix fail it?):" % top]
    for index, finding in enumerate(findings[:top], 1):
        lines.append("")
        lines.append("%2d. [%d] %s:%d %s" % (
            index, finding.blocking_score, finding.path, finding.line,
            finding.klass))
        lines.append("    assertion: %s(%r, <source>)" % (
            finding.assertion, finding.subject))
        lines.append("    test: %s" % finding.test)
        lines.append("    why: %s" % finding.reason)
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", nargs="?", default="report",
                        choices=("report", "summary", "json"))
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--class", dest="klass", choices=CLASSES)
    arguments = parser.parse_args(argv)
    try:
        findings = Analyzer(arguments.root).run()
    except SystemExit as error:
        print(error, file=sys.stderr)
        return 2
    if arguments.klass:
        findings = [f for f in findings if f.klass == arguments.klass]
    if arguments.mode == "json":
        print(json.dumps({
            "summary": summarize(findings),
            "findings": [asdict(finding) for finding in findings],
        }, indent=2, sort_keys=True))
    elif arguments.mode == "summary":
        print(json.dumps(summarize(findings), indent=2, sort_keys=True))
    else:
        print(render(findings, arguments.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
