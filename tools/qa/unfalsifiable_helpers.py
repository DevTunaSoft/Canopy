#!/usr/bin/env python3
"""Find equality assertions that cannot fail.

Three shapes are reported:

``tautology``
    Both operands are the same expression (directly, through a variable bound
    to that expression, or through a test-local helper that returns its
    argument).  The two sides share one evaluation path, so only
    non-determinism or a side effect inside the call can separate them.

``self-referential``
    The expected operand is produced by the module under test -- directly, via
    a test-local helper/fixture that calls the module, or via a fixture
    attribute built in ``setUp``.  The assertion can only fail if that helper
    is non-deterministic or drifts from the actual call path, so it tracks no
    independent contract.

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
from typing import Iterable, Iterator, Sequence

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


def _finding(
    path: str,
    func: ast.FunctionDef,
    line: int,
    shape: str,
    classification: str,
    expression: str,
    reason: str,
    production: dict[str, str],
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
    )


def analyze_source(source: str, path: str = "<memory>") -> list[Finding]:
    """Return every unfalsifiable-equality finding in one Python source string."""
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
                    findings.append(
                        _finding(
                            path, func, line, "fixture-expectation", "self-referential",
                            expected_text,
                            f"expected value comes from '{helper}', which calls the module under test",
                            production,
                        )
                    )
                    break

                # 5. A genuine round trip: the pair is the contract, the input is the oracle.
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


def analyze_paths(paths: Iterable[Path]) -> list[Finding]:
    """Analyze files, or every ``test_*.py`` below a directory."""
    findings: list[Finding] = []
    for path in paths:
        candidates = sorted(path.rglob("test_*.py")) if path.is_dir() else [path]
        for candidate in candidates:
            source = candidate.read_text(encoding="utf-8", errors="replace")
            findings.extend(analyze_source(source, str(candidate)))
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
    args = parser.parse_args(argv)

    findings = [item for item in rank(analyze_paths(args.paths)) if item.score >= args.min_score]
    if args.json:
        print(json.dumps([item.as_dict() for item in findings], indent=2))
    else:
        _print_text(findings, args.include_legitimate)
        counts: dict[str, int] = {}
        for item in findings:
            counts[item.classification] = counts.get(item.classification, 0) + 1
        summary = ", ".join(f"{name}={count}" for name, count in sorted(counts.items()))
        print(f"summary: {summary}")
    return 0 if findings else 1 if not args.json else 0


if __name__ == "__main__":
    sys.exit(main())
