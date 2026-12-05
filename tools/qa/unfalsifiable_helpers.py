#!/usr/bin/env python3
"""Find equality assertions that cannot fail.

Three shapes are reported:

``tautology``
    Both operands are the same expression (directly, through a variable bound
    to that expression, or through a test-local helper that returns its
    argument).  The two sides share one evaluation path, so only
    non-determinism or a side effect inside the call can separate them.

``self-referential``
    The expected operand is produced by the module under test, in one of four
    shapes:

    ``fixture-expectation``
        A test-local helper or fixture calls the module to build the expected
        value (``assertEqual(view.rows, [identity_of("a")])``).
    ``setup-fixture``
        ``setUp`` builds the expected value by calling the module.
    ``copied-helper``
        A test-local helper's body is a verbatim copy of the production
        function it stands in for, so it cannot disagree with the module.
    ``instance-pair``
        Two locals are built by the module and compared through their
        attributes.  Built from the *same* input they are one value computed
        twice; built from *different* inputs the comparison can fail and is
        reported as ``legitimate`` instead.

    The assertion can only fail if the helper is non-deterministic or drifts
    from the actual call path, so it tracks no independent contract.  Every
    such finding carries a ``repair`` naming the expression that must become a
    literal expected value.

``legitimate``
    A round trip whose oracle is the original input, or a before/after
    invariant whose two reads straddle a real mutation.  These are recorded
    only so the exclusion is auditable; they are not defects.

The round-trip rule, stated once: a test is a genuine round trip when the
expected value comes from the *input* fixture or literal and the actual value
is the module's forward+inverse pair applied to it (``decode(encode(doc)) ==
doc``).  The contract is that the pair returns the input unchanged, so the
input -- never a second call to the module -- is the oracle.  If the expected
side is itself produced by the module under test, the round trip has been
short-circuited and is reported as ``self-referential`` instead.

Usage::

    python tools/qa/unfalsifiable_helpers.py tests
    python tools/qa/unfalsifiable_helpers.py tests --json --min-score 4
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

PRODUCTION_ROOTS = (
    "canopy_core",
    "canopy_features",
    "canopy_supervisor",
    "prototype",
    "tools",
)

EQUALITY_METHODS = frozenset(
    {
        "assertEqual",
        "assertAlmostEqual",
        "assertDictEqual",
        "assertListEqual",
        "assertMultiLineEqual",
        "assertSequenceEqual",
        "assertSetEqual",
        "assertTupleEqual",
    }
)

# Variable names that conventionally capture a pre-mutation snapshot.  A second
# read after real work is a genuine before/after invariant, not a tautology.
PRIOR_SNAPSHOT_NAMES = frozenset(
    {
        "before",
        "baseline",
        "initial",
        "old",
        "original",
        "pre",
        "previous",
        "prior",
        "saved",
        "snapshot",
        "unchanged",
    }
)

INVARIANT_TEST_WORDS = (
    "unchanged",
    "untouched",
    "preserved",
    "preserves",
    "no_mutation",
    "not_mutated",
    "does_not_mutate",
    "read_only",
    "no_write",
    "never_writes",
    "no_side_effect",
    "rolls_back",
    "rollback",
    "atomic",
    "restart",
    "reopen",
    "recover",
    "idempotent",
)

ROUND_TRIP_WORDS = ("round_trip", "roundtrip", "round-trip")

CLAIM_WORDS = (
    "all",
    "every",
    "exact",
    "full",
    "complete",
    "validation",
    "deterministic",
    "stable",
    "frozen",
    "bounded",
    "preserves",
    "identical",
    "same",
)


@dataclass(frozen=True)
class Finding:
    """One equality assertion that does or does not falsify anything."""

    path: str
    line: int
    test: str
    shape: str
    classification: str
    score: int
    expression: str
    reason: str
    repair: str = ""
    guard: str = ""

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _unparse(node: ast.AST) -> str:
    return " ".join(ast.unparse(node).split())


def _contains_call(node: ast.AST) -> bool:
    return any(isinstance(child, ast.Call) for child in ast.walk(node))


def _call_name(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    parts: list[str] = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        parts.append(func.id)
    elif isinstance(func, ast.Call):
        return None
    else:
        return None
    return ".".join(reversed(parts))


def _parse(source: str) -> ast.Module | None:
    try:
        return ast.parse(source.lstrip("\ufeff"))
    except SyntaxError:
        return None


def _imported_names(tree: ast.Module) -> dict[str, str]:
    """Map a local alias to the dotted production symbol it names."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(PRODUCTION_ROOTS):
                    aliases[alias.asname or alias.name.split(".")[0]] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            if not node.module.startswith(PRODUCTION_ROOTS):
                continue
            for alias in node.names:
                aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return aliases


def _call_uses_production(node: ast.AST, production: dict[str, str]) -> bool:
    for child in ast.walk(node):
        name = _call_name(child)
        if name and name.split(".")[0] in production:
            return True
    return False


def _calls_production_function(node: ast.AST, production: dict[str, str]) -> bool:
    """True when node calls a production *function*, not only a data class."""
    for child in ast.walk(node):
        name = _call_name(child)
        if not name or name.split(".")[0] not in production:
            continue
        if name.rsplit(".", 1)[-1][:1].islower():
            return True
    return False


def _function_returns_parameter(func: ast.FunctionDef) -> bool:
    """True for a test-local helper whose whole body is ``return <param>``."""
    if len(func.body) != 1 or not isinstance(func.body[0], ast.Return):
        return False
    value = func.body[0].value
    if not isinstance(value, ast.Name):
        return False
    params = {arg.arg for arg in func.args.args}
    return value.id in params


def _local_helpers(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    """Collect module-level helpers and class methods that are not tests."""
    helpers: dict[str, ast.FunctionDef] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and not node.name.startswith(("test", "setUp", "tearDown")):
            helpers[node.name] = node
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and not item.name.startswith(("test", "setUp", "tearDown")):
                    helpers[f"self.{item.name}"] = item
    return helpers


def _test_functions(tree: ast.Module) -> Iterator[ast.FunctionDef]:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test"):
            yield node


def _equality_operands(func: ast.FunctionDef) -> Iterator[tuple[ast.AST, ast.AST, int]]:
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr in EQUALITY_METHODS and len(node.args) >= 2:
            yield node.args[0], node.args[1], node.lineno
        elif (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in {"assertTrue", "assertFalse"}
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Compare)
            and len(node.args[0].ops) == 1
            and isinstance(node.args[0].ops[0], ast.Eq)
        ):
            compare = node.args[0]
            yield compare.left, compare.comparators[0], node.lineno


def _bindings(func: ast.FunctionDef) -> dict[str, list[tuple[str, int, ast.AST]]]:
    """Map each local name to the call expressions assigned to it."""
    bound: dict[str, list[tuple[str, int, ast.AST]]] = {}
    for node in ast.walk(func):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        expression = _unparse(node.value)
        for target in node.targets:
            if isinstance(target, ast.Name):
                bound.setdefault(target.id, []).append((expression, node.lineno, node.value))
    return bound


def _statements_between(func: ast.FunctionDef, start: int, end: int) -> Iterator[ast.stmt]:
    for node in ast.walk(func):
        if isinstance(node, ast.stmt) and start < node.lineno < end:
            yield node


def _invokes_action(arguments: Iterable[ast.AST], bound: dict[str, list[tuple[str, int, ast.AST]]]) -> bool:
    """True when an assertion's arguments call a method on a live fixture."""
    for argument in arguments:
        for child in ast.walk(argument):
            if not isinstance(child, ast.Call) or not isinstance(child.func, ast.Attribute):
                continue
            receiver = child.func.value
            if isinstance(receiver, ast.Name) and (receiver.id in bound or receiver.id == "self"):
                return True
    return False


def _has_intervening_work(
    func: ast.FunctionDef,
    start: int,
    end: int,
    bound: dict[str, list[tuple[str, int, ast.AST]]],
) -> bool:
    """True when any statement between a binding and its assertion calls code.

    Two reads separated by real work are a genuine before/after invariant
    (the second read checks that the work changed nothing), not a tautology.
    Assertions that merely compare values are ignored, but an assertion that
    *invokes* the system under test (``assertFalse(store.pin(...))``) is work.
    """
    for statement in _statements_between(func, start, end):
        if isinstance(statement, ast.Assert):
            continue
        if (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Attribute)
            and statement.value.func.attr.startswith("assert")
        ):
            arguments = list(statement.value.args) + [kw.value for kw in statement.value.keywords]
            if not _invokes_action(arguments, bound):
                continue
            return True
        if any(isinstance(child, ast.Call) for child in ast.walk(statement)):
            return True
    return False


def _production_derived(
    node: ast.AST,
    bound: dict[str, list[tuple[str, int, ast.AST]]],
    production: dict[str, str],
) -> bool:
    """True when an expression is (or reads through) module-under-test output."""
    if _call_uses_production(node, production):
        return True
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id in bound:
            if any(_call_uses_production(value, production) for _, _, value in bound[child.id]):
                return True
    return False


def _matches_helper(call_name: str, helper: str) -> bool:
    """Match a call to a local helper without confusing same-named methods."""
    if helper.startswith("self."):
        method = helper.rsplit(".", 1)[-1]
        return call_name == helper or call_name.endswith(f".{method}")
    return call_name == helper


def _expectation_helper(node: ast.AST, wrappers: dict[str, ast.FunctionDef]) -> str | None:
    """Return the local SUT wrapper that builds this expected value, if any.

    Only the outermost call (or an element of a literal/comprehension) counts;
    a helper used to build the *input* of the actual call is a fixture, not an
    oracle, and must not be reported.
    """
    candidates: list[ast.AST] = []
    if isinstance(node, ast.Call):
        candidates.append(node)
    elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        candidates.append(node.elt)
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        candidates.extend(node.elts)
    elif isinstance(node, ast.Dict):
        candidates.extend(node.values)
    for candidate in candidates:
        name = _call_name(candidate)
        if not name:
            continue
        for helper in wrappers:
            if _matches_helper(name, helper):
                return helper
    return None


def _helper_call_argument(node: ast.AST, helper: str) -> ast.AST | None:
    """Return the single argument of the first call to ``helper`` inside node."""
    for child in ast.walk(node):
        name = _call_name(child)
        if name and _matches_helper(name, helper) and isinstance(child, ast.Call) and len(child.args) == 1:
            return child.args[0]
    return None


def _score(func: ast.FunctionDef, production: dict[str, str]) -> int:
    """Base rank: production surface plus any breadth claimed by the name."""
    calls = {
        name
        for node in ast.walk(func)
        if isinstance(node, ast.Call)
        for name in [_call_name(node)]
        if name and name.split(".")[0] in production
    }
    claim = 2 if any(word in func.name for word in CLAIM_WORDS) else 0
    return len(calls) + claim


def _is_round_trip(func: ast.FunctionDef, expected: ast.AST, actual: ast.AST) -> bool:
    """A named round trip whose oracle is the input, not the module.

    The actual value must be a nested call that carries the expected value (or
    a name for it) through an inner call, e.g. ``parse(render(doc))`` compared
    with ``doc``.  A flat call such as ``status(home)`` in a test whose name
    merely contains "round_trip" is not a round trip.
    """
    if not any(word in func.name for word in ROUND_TRIP_WORDS):
        return False
    if not isinstance(actual, ast.Call) or _contains_call(expected):
        return False
    expected_text = _unparse(expected)
    for child in ast.walk(actual):
        if not isinstance(child, ast.Call):
            continue
        arguments = [_unparse(argument) for argument in child.args]
        if expected_text in arguments or any(
            _unparse(inner) == expected_text
            for argument in child.args
            for inner in ast.walk(argument)
        ):
            if isinstance(expected, (ast.Name, ast.Attribute, ast.Subscript)) or child is not actual:
                return True
    return False


def _receiver_root(node: ast.AST) -> str | None:
    """The local variable an attribute/subscript chain is read through."""
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    if isinstance(node, ast.Call):
        return _receiver_root(node.func)
    return node.id if isinstance(node, ast.Name) else None


def _prior_binding(
    bound: dict[str, list[tuple[str, int, ast.AST]]], name: str, line: int
) -> tuple[int, ast.AST] | None:
    """The last call bound to ``name`` before ``line``, with its line."""
    entries = [entry for entry in bound.get(name, []) if entry[1] < line]
    if not entries:
        return None
    _, line_no, node = max(entries, key=lambda entry: entry[1])
    return line_no, node


def _calls_between(
    func: ast.FunctionDef,
    first: int,
    second: int,
    bound: dict[str, list[tuple[str, int, ast.AST]]],
) -> bool:
    """True when a statement between two lines does real work.

    Assertions that only compare values are not work; an assertion that
    invokes the system under test is, exactly as in ``_has_intervening_work``.
    """
    for statement in _statements_between(func, first, second):
        if isinstance(statement, ast.Assert):
            continue
        if (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Attribute)
            and statement.value.func.attr.startswith("assert")
        ):
            arguments = list(statement.value.args) + [kw.value for kw in statement.value.keywords]
            if not _invokes_action(arguments, bound):
                continue
        if any(isinstance(child, ast.Call) for child in ast.walk(statement)):
            return True
    return False


def _call_signature(node: ast.AST) -> tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]:
    """Every call in an expression with its callee, arguments and keywords.

    Two bindings with the same signature are the same computation applied to
    the same input; two with different signatures consume different inputs.
    """
    calls: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = []
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        calls.append(
            (
                _unparse(child.func),
                tuple(_unparse(argument) for argument in child.args),
                tuple(f"{keyword.arg}={_unparse(keyword.value)}" for keyword in child.keywords),
            )
        )
    return tuple(sorted(calls))


def _instance_pair(
    left: ast.AST,
    right: ast.AST,
    bound: dict[str, list[tuple[str, int, ast.AST]]],
    line: int,
    production: dict[str, str],
    func: ast.FunctionDef,
    invariant_test: bool,
) -> tuple[str, str] | None:
    """Two locals built by the module and compared with each other.

    Returns ``(relation, compared)`` where relation is ``same`` when both were
    built from the same input, or ``different`` when the inputs differ.  Two
    instances built from different inputs can disagree, which is the only
    reason the comparison carries information.
    """
    left_root = _receiver_root(left)
    right_root = _receiver_root(right)
    if not left_root or not right_root or left_root == right_root:
        return None
    if "self" in {left_root, right_root}:
        return None
    # A before/after read pair is the existing legitimate-invariant shape.
    if invariant_test or {left_root, right_root} & PRIOR_SNAPSHOT_NAMES:
        return None
    left_binding = _prior_binding(bound, left_root, line)
    right_binding = _prior_binding(bound, right_root, line)
    if left_binding is None or right_binding is None:
        return None
    left_line, left_call = left_binding
    right_line, right_call = right_binding
    if not (
        _call_uses_production(left_call, production)
        and _call_uses_production(right_call, production)
    ):
        return None
    # Work between the two reads (or after the later one) means a real
    # mutation sits between them; the comparison is a before/after invariant.
    if _calls_between(func, min(left_line, right_line), max(left_line, right_line), bound):
        return None
    if _has_intervening_work(func, max(left_line, right_line), line, bound):
        return None
    relation = "same" if _call_signature(left_call) == _call_signature(right_call) else "different"
    return relation, f"{_unparse(left)} vs {_unparse(right)}"


def _production_module_source(production_source: Any, module: str) -> str | None:
    """Read one production module's source through a mapping or resolver."""
    if production_source is None:
        return None
    if callable(production_source):
        try:
            return production_source(module)
        except OSError:
            return None
    try:
        return production_source.get(module)  # type: ignore[union-attr]
    except AttributeError:
        return None


def _module_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    """Module-level functions and class methods, keyed by their short name."""
    functions: dict[str, ast.FunctionDef] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            functions.setdefault(node.name, node)
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    functions.setdefault(item.name, item)
    return functions


def _imported_production_functions(
    tree: ast.Module, production_source: object
) -> dict[str, tuple[str, ast.FunctionDef]]:
    """Map each imported production symbol to its definition, when readable.

    Nothing is imported or executed: the module file is parsed from disk (or
    from a caller-supplied source map) so the helper-vs-implementation body
    comparison stays static.
    """
    found: dict[str, tuple[str, ast.FunctionDef]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(PRODUCTION_ROOTS):
            source = _production_module_source(production_source, node.module)
            parsed = _parse(source) if source else None
            definitions = _module_functions(parsed) if parsed else {}
            for alias in node.names:
                definition = definitions.get(alias.name)
                if definition is not None:
                    found[alias.asname or alias.name] = (f"{node.module}.{alias.name}", definition)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if not alias.name.startswith(PRODUCTION_ROOTS):
                    continue
                source = _production_module_source(production_source, alias.name)
                parsed = _parse(source) if source else None
                if parsed is None:
                    continue
                prefix = alias.asname or alias.name.split(".")[0]
                for name, definition in _module_functions(parsed).items():
                    found[f"{prefix}.{name}"] = (f"{alias.name}.{name}", definition)
    return found


def _body_fingerprint(func: ast.FunctionDef) -> str | None:
    """Normalized body text, ignoring a leading docstring and formatting."""
    body = list(func.body)
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if not body:
        return None
    return "\n".join(_unparse(statement) for statement in body)


def _copied_helpers(
    helpers: dict[str, ast.FunctionDef],
    production_functions: dict[str, tuple[str, ast.FunctionDef]],
) -> dict[str, str]:
    """Test-local helpers whose body is a verbatim copy of a production one."""
    copied: dict[str, str] = {}
    if not production_functions:
        return copied
    for helper_name, helper in helpers.items():
        fingerprint = _body_fingerprint(helper)
        if not fingerprint:
            continue
        for production_name, definition in production_functions.values():
            if _body_fingerprint(definition) == fingerprint:
                copied[helper_name] = production_name
                break
    return copied


def _copied_helper_call(node: ast.AST, copied: dict[str, str]) -> tuple[str, str] | None:
    """The first call in ``node`` to a helper copied from production."""
    for child in ast.walk(node):
        name = _call_name(child)
        if not name:
            continue
        for helper, production_name in copied.items():
            if _matches_helper(name, helper):
                return helper, production_name
    return None


def _module_resolver(root: Path):
    """Read ``<root>/<dotted/module>.py`` for imported production modules."""

    def resolve(module: str) -> str | None:
        relative = Path(*module.split("."))
        for candidate in (root / relative.with_suffix(".py"), root / relative / "__init__.py"):
            if candidate.is_file():
                try:
                    return candidate.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    return None
        return None

    return resolve


def _literal_requirement(expression: str, detail: str) -> str:
    """Say exactly which expectation must be written as a literal instead."""
    return (
        f"`{expression}` must be a literal expected value, not a call: {detail}; "
        "write the exact string, list or dict the contract defines"
    )


def _has_literal_data(node: ast.AST) -> bool:
    """True when an expression is written as data, not computed by a call."""
    for child in ast.walk(node):
        if isinstance(child, ast.Constant):
            return True
        if isinstance(child, (ast.List, ast.Tuple, ast.Set, ast.Dict,
                              ast.JoinedStr)):
            return True
    return False


def _literal_pin_line(
    func: ast.FunctionDef,
    bound: dict[str, list[tuple[str, int, ast.AST]]],
    production: dict[str, str],
    exclude: int,
) -> int | None:
    """Line of an equality in the same test that pins literal expected data.

    A kept determinism comparison is only a defect in the test while the test
    has no oracle of its own; this looks for a sibling assertion whose expected
    operand contains literal data and is not produced by the module.  Report
    surface only: it never changes what counts as a finding.
    """
    for left, right, line in _equality_operands(func):
        if line == exclude:
            continue
        for expected in (left, right):
            if not _has_literal_data(expected):
                continue
            if _production_derived(expected, bound, production):
                continue
            return line
    return None


def _finding(
    path: str,
    func: ast.FunctionDef,
    line: int,
    shape: str,
    classification: str,
    expression: str,
    reason: str,
    production: dict[str, str],
    repair: str = "",
    guard: str = "",
) -> Finding:
    return Finding(
        path=path,
        line=line,
        test=func.name,
        shape=shape,
        classification=classification,
        score=_score(func, production),
        expression=expression,
        reason=reason,
        repair=repair,
        guard=guard,
    )


def analyze_source(
    source: str,
    path: str = "<memory>",
    production_source: object = None,
) -> list[Finding]:
    """Return every unfalsifiable-equality finding in one Python source string.

    ``production_source`` is an optional ``{module: source}`` map or a
    ``resolve(module) -> source`` callable used only to compare a test-local
    helper's body with the production function it shadows.  Nothing is
    imported or executed; missing sources simply disable that shape.
    """
    tree = _parse(source)
    if tree is None:
        return []
    production = _imported_names(tree)
    helpers = _local_helpers(tree)
    wrappers = {
        name: node
        for name, node in helpers.items()
        if _calls_production_function(node, production)
    }
    identities = {
        name: node for name, node in helpers.items() if _function_returns_parameter(node)
    }
    copied = _copied_helpers(helpers, _imported_production_functions(tree, production_source))

    findings: list[Finding] = []
    for func in _test_functions(tree):
        bound = _bindings(func)
        invariant_test = any(word in func.name for word in INVARIANT_TEST_WORDS)
        round_trip_test = any(word in func.name for word in ROUND_TRIP_WORDS)

        for left, right, line in _equality_operands(func):
            left_text, right_text = _unparse(left), _unparse(right)

            # 1. Literally the same call expression on both sides.
            if left_text == right_text and _contains_call(left):
                findings.append(
                    _finding(
                        path, func, line, "same-expression", "tautology",
                        left_text,
                        "both operands are the same expression; only non-determinism can separate them",
                        production,
                    )
                )
                continue

            # 2. Two instances of the module compared through their fields.
            #    Same input means one value computed twice; different inputs
            #    mean the comparison can actually fail.
            pair = _instance_pair(left, right, bound, line, production, func, invariant_test)
            if pair is not None:
                relation, compared = pair
                if relation == "same":
                    pin = _literal_pin_line(func, bound, production, line)
                    findings.append(
                        _finding(
                            path, func, line, "instance-pair", "self-referential",
                            compared,
                            "both sides are built by the module from the same input; "
                            "the comparison is true by construction",
                            production,
                            repair=_literal_requirement(
                                right_text,
                                "both instances were built from the same input, so no "
                                "independent expected value exists",
                            ),
                            guard=(f"literal pin at line {pin}" if pin else ""),
                        )
                    )
                else:
                    findings.append(
                        _finding(
                            path, func, line, "instance-pair", "legitimate",
                            compared,
                            "the two instances are built from different inputs, so the "
                            "comparison can fail and carries real coverage",
                            production,
                        )
                    )
                continue

            for expected, actual in ((left, right), (right, left)):
                expected_text, actual_text = _unparse(expected), _unparse(actual)

                # 2. A variable bound to the same expression used on the other side.
                if isinstance(actual, ast.Name) and actual.id in bound:
                    prior = [
                        (line_no, expression)
                        for expression, line_no, _ in bound[actual.id]
                        if expression == expected_text and line_no < line
                    ]
                    if prior:
                        if actual.id in PRIOR_SNAPSHOT_NAMES or invariant_test:
                            continue
                        binding_line = max(prior)[0]
                        if _has_intervening_work(func, binding_line, line, bound):
                            continue
                        findings.append(
                            _finding(
                                path, func, line, "variable-rebind", "tautology",
                                expected_text,
                                f"'{actual.id}' is bound to the same expression earlier in the test",
                                production,
                            )
                        )
                        break

                # 3. A test-local helper that returns its argument.
                for helper in identities:
                    argument = _helper_call_argument(expected, helper)
                    if argument is not None and _unparse(argument) == actual_text:
                        findings.append(
                            _finding(
                                path, func, line, "identity-helper", "tautology",
                                expected_text,
                                f"test helper '{helper}' returns its argument, so the oracle is a no-op",
                                production,
                            )
                        )
                        break

                # 4. A test-local helper/fixture that builds the expectation by
                #    calling the module under test.
                helper = _expectation_helper(expected, wrappers)
                if helper is not None and _production_derived(actual, bound, production):
                    built = next(
                        (
                            child
                            for child in ast.walk(expected)
                            if isinstance(child, ast.Call)
                            and _matches_helper(_call_name(child) or "", helper)
                        ),
                        None,
                    )
                    findings.append(
                        _finding(
                            path, func, line, "fixture-expectation", "self-referential",
                            expected_text,
                            f"expected value comes from '{helper}', which calls the module under test",
                            production,
                            repair=_literal_requirement(
                                _unparse(built) if built is not None else expected_text,
                                f"'{helper}' is a test-local wrapper around the module, so it "
                                "returns whatever the module returns",
                            ),
                        )
                    )
                    break

                # 5. A test-local helper whose body is a verbatim copy of the
                #    production function: it cannot disagree with the module.
                copied_match = _copied_helper_call(expected, copied)
                if copied_match is not None and _production_derived(actual, bound, production):
                    helper_name, production_name = copied_match
                    findings.append(
                        _finding(
                            path, func, line, "copied-helper", "self-referential",
                            expected_text,
                            f"helper '{helper_name}' has the same body as "
                            f"'{production_name}' under test, so the oracle repeats the implementation",
                            production,
                            repair=_literal_requirement(
                                expected_text,
                                f"'{helper_name}' duplicates '{production_name}' and moves with it",
                            ),
                        )
                    )
                    break

                # 6. A genuine round trip: the pair is the contract, the input is the oracle.
                if _is_round_trip(func, expected, actual):
                    findings.append(
                        _finding(
                            path, func, line, "round-trip", "legitimate",
                            f"{expected_text} == {actual_text}",
                            "expected value is the original input; the forward+inverse pair is the contract",
                            production,
                        )
                    )
                    break

        # 6. Fixture attributes are handled once, after every test is known.

    # setUp-built expectations are only meaningful when another test compares them.
    setups = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in {"setUp", "setUpClass"}
    ]
    fixture_attrs: dict[str, ast.AST] = {}
    for setup in setups:
        for node in ast.walk(setup):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"
                        and _call_uses_production(node.value, production)
                    ):
                        fixture_attrs[target.attr] = node.value
    if fixture_attrs:
        for func in _test_functions(tree):
            bound = _bindings(func)
            for node in ast.walk(func):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr not in EQUALITY_METHODS or len(node.args) < 2:
                    continue
                for expected, actual in ((node.args[0], node.args[1]), (node.args[1], node.args[0])):
                    if (
                        isinstance(expected, ast.Attribute)
                        and isinstance(expected.value, ast.Name)
                        and expected.value.id == "self"
                        and expected.attr in fixture_attrs
                        and _production_derived(actual, bound, production)
                    ):
                        findings.append(
                            _finding(
                                path, func, node.lineno, "setup-fixture", "self-referential",
                                _unparse(expected),
                                f"'{expected.attr}' is built in setUp by the module under test",
                                production,
                                repair=_literal_requirement(
                                    f"self.{expected.attr}",
                                    f"it is assigned in setUp by "
                                    f"'{_unparse(fixture_attrs[expected.attr])}'",
                                ),
                            )
                        )

    unique: dict[tuple[object, ...], Finding] = {}
    for item in findings:
        key = (item.path, item.line, item.test, item.shape, item.classification, item.expression)
        unique.setdefault(key, item)
    deduped = list(unique.values())

    # Apparent coverage: each additional unfalsifiable equality assertion makes
    # the test look broader while adding no evidence.
    counts: dict[tuple[str, str], int] = {}
    for item in deduped:
        if item.classification != "legitimate":
            key = (item.path, item.test)
            counts[key] = counts.get(key, 0) + 1
    return [
        replace(item, score=item.score + 2 * counts.get((item.path, item.test), 0))
        for item in deduped
    ]


def analyze_paths(paths: Iterable[Path], production_source: object = None) -> list[Finding]:
    """Analyze files, or every ``test_*.py`` below a directory."""
    findings: list[Finding] = []
    for path in paths:
        candidates = sorted(path.rglob("test_*.py")) if path.is_dir() else [path]
        for candidate in candidates:
            source = candidate.read_text(encoding="utf-8", errors="replace")
            findings.extend(analyze_source(source, str(candidate), production_source))
    return findings


def rank(findings: Sequence[Finding]) -> list[Finding]:
    """Most convincing-looking findings first."""
    return sorted(
        findings,
        key=lambda item: (-item.score, item.path, item.line, item.test),
    )


def _print_text(findings: Sequence[Finding], include_legitimate: bool) -> None:
    ranks = {"tautology": "T", "self-referential": "S", "legitimate": "L"}
    for item in findings:
        if item.classification == "legitimate" and not include_legitimate:
            continue
        print(
            f"{ranks[item.classification]} score={item.score:>3} "
            f"{item.path}:{item.line} {item.test} [{item.shape}] {item.expression}"
        )
        if item.guard:
            print(f"    guarded: {item.guard} (the test still pins a literal)")
        if item.repair:
            print(f"    repair: {item.repair}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(__doc__ or "Find unfalsifiable equality assertions.").splitlines()[0]
    )

    parser.add_argument("paths", nargs="+", type=Path, help="test files or directories")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument("--min-score", type=int, default=0, help="drop findings below this rank score")
    parser.add_argument(
        "--include-legitimate",
        action="store_true",
        help="also print round-trip and before/after controls",
    )
    parser.add_argument(
        "--production-root",
        type=Path,
        default=Path("."),
        help="repository root used to read production sources for helper-body comparison",
    )
    args = parser.parse_args(argv)

    resolver = _module_resolver(args.production_root)
    findings = [
        item
        for item in rank(analyze_paths(args.paths, resolver))
        if item.score >= args.min_score
    ]
    if args.json:
        print(json.dumps([item.as_dict() for item in findings], indent=2))
    else:
        _print_text(findings, args.include_legitimate)
        counts: dict[str, int] = {}
        for item in findings:
            key = "guarded" if item.guard else item.classification
            counts[key] = counts.get(key, 0) + 1
        summary = ", ".join(f"{name}={count}" for name, count in sorted(counts.items()))
        print(f"summary: {summary}")
    return 0 if findings else 1 if not args.json else 0


if __name__ == "__main__":
    sys.exit(main())
