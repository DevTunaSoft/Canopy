"""Import-surface contracts shared by the module-purity test modules.

Fifteen test modules assert the same property over the source of a product
module: parse it, collect the module names it imports, and require that the set
is bounded.  Thirteen of them carried an AST-identical copy of the collector --
the same ``ast.walk``, the same ``node.names`` loop, the same top-level-name
split -- and the only difference between any two copies was the forbidden (or
allowed) set.  A set is data, so it is an argument here and the contract that
reads it has one definition.

``SNAPSHOT_FORBIDDEN_IMPORTS`` is the set that nine snapshot modules had
already copied byte for byte, including its wording in the assertion message.

The helpers live in ``tools/qa`` rather than in ``tests/*_support.py`` on
purpose: ``collect_suite_cost`` prices every ``tests/*.py``, so sharing a body
has to make the measured tree smaller.  A support module under ``tests/`` would
only move the cost of the copies, not remove it.

``assert_no_forbidden_imports`` fails with the intersection it found, so a
loosened set still produces a message that names the offending module.
"""
from __future__ import annotations

import ast
from pathlib import Path

# The forbidden set the snapshot modules assert: no clock, no thread, no
# process, no socket, no GUI toolkit.  A snapshot composes plain value objects
# and nothing else.
SNAPSHOT_FORBIDDEN_IMPORTS = frozenset({
    "os", "sys", "socket", "subprocess", "threading", "time", "datetime",
    "random", "asyncio", "PySide6", "PyQt6",
})


def source_of(subject) -> str:
    """Return source text for a module object, a path, or source itself.

    Accepting all three keeps a call site at one statement, which is the point
    of the consolidation: ``assert_no_forbidden_imports(self, _m())`` reads a
    module's own file, and a module that has only a path passes that instead.
    """
    if isinstance(subject, str):
        return subject
    if isinstance(subject, Path):
        return subject.read_text(encoding="utf-8")
    return Path(subject.__file__).read_text(encoding="utf-8")


def imported_roots(source: str) -> set[str]:
    """Top-level module names imported by ``source`` (``a.b`` becomes ``a``).

    A relative ``from . import x`` contributes ``""``: it can never collide with
    a forbidden name, and an equality check against an allowed stdlib set must
    see it rather than skip it.
    """
    roots: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            roots.add((node.module or "").split(".")[0])
    return roots


def imported_names(source: str) -> set[str]:
    """Module names imported by ``source``, dotted names left whole."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
    return names


def assert_no_forbidden_imports(case, subject, forbidden=SNAPSHOT_FORBIDDEN_IMPORTS):
    """Assert ``subject`` imports none of ``forbidden``'s top-level names."""
    roots = imported_roots(source_of(subject))
    contaminated = sorted(roots & set(forbidden))
    case.assertFalse(contaminated, "unexpected imports: %r" % (contaminated,))


def assert_imports_equal(case, subject, allowed, *, dotted=False):
    """Assert ``subject`` imports exactly ``allowed`` and nothing else."""
    collected = imported_names(source_of(subject)) if dotted else imported_roots(source_of(subject))
    case.assertEqual(collected, set(allowed))
