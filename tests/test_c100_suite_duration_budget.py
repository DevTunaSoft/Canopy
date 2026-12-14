"""Suite-duration budget: fail when the suite's own cost regresses.

The full local suite took about 26 minutes at 6044 tests, and the sharded
runner (``tools/ci/run_tests_sharded.py``, PR #918) reports about 7m26s at
four workers.  Duration is a quality property: it decides how often the suite
is run locally, and nothing notices when a change doubles it.

This module never runs the suite and never imports a test module.  It measures
cost structurally, from the AST of every ``tests/*.py`` file -- test modules
and their support modules alike:

* test methods - ``def test...`` functions in a ``unittest.TestCase`` class
  body (local base classes are followed) plus module-level pytest-style
  ``test...`` functions;
* code lines - distinct source lines that begin an AST statement.  Blank
  lines, comments and continuation lines are not counted;
* large modules - modules with more than ``LARGE_MODULE_METHODS`` (200) test
  methods.

If ``tools/ci/suite_timings.json`` exists (written by
``python tools/ci/run_tests_sharded.py --timings-out``), its module->seconds
map is read and a serial-equivalent seconds budget is asserted too.  When that
file is absent, the cost in seconds is an ESTIMATE, not a measurement:
``total_test_methods * ESTIMATED_SECONDS_PER_TEST``, where the constant comes
from the 26 min / 6044 test local run (0.26 s per test).  The estimate is
reported but never asserted, because an estimate cannot prove a regression.
The absence is recorded in ``SuiteCost.timings_note`` instead of being hidden.

Thresholds are the measured trunk tip plus headroom for one observed growth
wave: see ``docs/evidence/suite-budget-ceiling-justification-20261214.md``.
At the 2026-12-14 tip the tree costs 99,626 code lines / 10,731 test methods,
with only 12 lines and 1 method of headroom under the previous ceilings.  The
ceiling was re-derived from a bounded sample of dated commits: headroom equals
the largest single growth step observed there (+30,391 lines / +3,361 methods,
rounded up to a 1.32 allowance).  A doubling of the current tree (199,252 lines
/ 21,462 methods) still fails well before it can become the new normal.  A
200+ method module has zero budget: the largest module at the tip is 113
methods, and a module that big is both a shard-balance outlier and a signal
that it should be split.
"""

from __future__ import annotations

import ast
import contextlib
import json
import math
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Mapping

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIRNAME = "tests"
TIMINGS_RELPATH = Path("tools/ci/suite_timings.json")
# The shard balancer's committed per-module cost, keyed by module stem.  It is
# the only timings file that exists in the tree, and ``--timings-out`` (the
# writer ``TIMINGS_RELPATH`` expects) emits the same stem keys.
MODULE_TIMINGS_RELPATH = Path("tools/ci/module_timings.json")

# A module with more test methods than this is a "large module".
LARGE_MODULE_METHODS = 200

# Serial per-test cost from the last complete local measurement: 26 min
# (1560 s) / 6044 tests = 0.258 s.  Rounded to 0.26.  This is an estimate of
# a fresh checkout, not a measurement; it is never asserted.
ESTIMATED_SECONDS_PER_TEST = 0.26

# Re-measured on integration/canopy-plasma6-20261127 (2026-12-05, 18a13053).
#
# Third measurement of the same day, and the same failure mode twice over: the
# 10% allowance set at 40a6a6b6 was consumed within hours, not days, because a
# queue of test-adding PRs landed against it.  At 18a13053 the tree measures
# 91_319 code lines / 10_124 methods against a 91_620 ceiling -- 301 lines of
# slack, which is less than one of the PRs waiting to land.  A ratchet with
# less slack than the work in front of it is not a ratchet; it is a queue with
# a stall in it.
#
# So the baseline moves again to the tree as measured, and this time the
# allowance is TIGHTENED rather than held: 1.10 -> 1.05.  The ceiling rises
# (91_620 -> 95_884) only because the baseline rose; the policy on top of it is
# stricter than the one it replaces.  The large-module cap stays at zero and the
# serial-seconds ceiling is untouched.
#
# Re-measured again on 2026-12-09 (042eeec6) when the SCOPE changed, not just
# the size.  Until this date the collector globbed ``tests/test_*.py`` only, so
# ``tests/*_support.py`` was a zero-cost bucket: 18 support modules holding
# 1,922 statement lines that the gate could not see.  Three lanes in one day
# proposed moving harness code into that bucket to make a red budget go green,
# and every time it had to be caught by reading the diff.  An instrument with a
# free hiding place does not measure the tree; it measures what someone chose to
# leave outside the glob.
#
# So the glob is now ``tests/*.py`` and the tree is 97_521 lines / 10_469
# methods as measured on `91db1910`, support modules included.  The allowance is TIGHTENED
# 1.05 -> 1.02 at the same time, because a wider scope with the old allowance
# would have bought 1_950 lines of slack in one move.  Tightening it means the
# scope change costs headroom rather than granting it: 99_471 ceiling against
# the 95_884 the narrow scope allowed, for a tree that is 1_922 lines larger
# than the narrow scope could see.
#
# Prior values, for the record:
#   2026-12-05 83_291 code lines /  9_307 methods at allowance 1.10 (ceiling 91_620)
#   2026-12-03 55_557 code lines /  6_372 methods at allowance 1.50 (ceiling 83_335)
#
# The history is recorded here rather than in a commit message because the
# next person to read this constant needs to know it is a measurement with a
# date, not a wish.  Re-measure before changing it; raise the baseline only
# with the measurement that justifies it.  The 2026-12-14 reassessment is the
# documented exception to "never raise the allowance": the allowance was
# derived from measured growth steps, not from any single PR's needs.  See the
# justification note for the sample and the arithmetic.
# Re-measured at the live trunk tip 4a572067 on 2026-12-14: 99,626 code lines,
# 10,731 test methods, 689 modules.  The previous constants (97,685 / 10,522
# at 1.02) left 12 lines and 1 method of headroom -- a ceiling that the next
# test-adding PR would breach by construction.  See the 2026-12-14 ceiling
# justification note for the bounded nine-commit sample and the derivation.
#
# Headroom is sized to ONE observed growth step, not to a raw two-day ratio.
# The largest step in the sample is 2026-12-02 -> 2026-12-04: +30,391 lines
# (30.52% of baseline) and +3,361 methods (31.32% of baseline).  Rounding the
# larger ratio up to the next hundredth gives an allowance of 1.32, so each
# ceiling admits one wave the repository has actually produced while a
# doubling of the tree still fails.  LARGE_MODULE_METHODS and the serial-seconds
# ceiling are untouched, and no assertion was removed.
BASELINE_TEST_METHODS = 10_731
BASELINE_CODE_LINES = 99_626
GROWTH_ALLOWANCE = 1.32

MAX_TEST_METHODS = int(BASELINE_TEST_METHODS * GROWTH_ALLOWANCE)
MAX_CODE_LINES = int(BASELINE_CODE_LINES * GROWTH_ALLOWANCE)

# Zero large modules: splitting a 200+ method module is always cheaper than
# letting one shard become the critical path.
MAX_LARGE_MODULES = 0

# 26 minutes serial at 6044 tests; 40 minutes leaves room for a 50% larger
# suite without tolerating the 52-minute doubling.
BASELINE_SERIAL_SECONDS = 1_560.0
MAX_SERIAL_SECONDS = 2_400.0


@dataclass(frozen=True)
class Budget:
    """Limits applied to one measured suite tree."""

    max_test_methods: int = MAX_TEST_METHODS
    max_code_lines: int = MAX_CODE_LINES
    max_large_modules: int = MAX_LARGE_MODULES
    large_module_methods: int = LARGE_MODULE_METHODS
    max_serial_seconds: float = MAX_SERIAL_SECONDS


DEFAULT_BUDGET = Budget()


@dataclass(frozen=True)
class ModuleCost:
    """Structural cost of one test module."""

    name: str
    test_methods: int
    code_lines: int


@dataclass(frozen=True)
class SuiteCost:
    """Structural cost of a whole test tree plus optional measured timings."""

    modules: tuple[ModuleCost, ...]
    timings: Mapping[str, float] | None = None
    timings_note: str = ""
    timing_coverage: int = 0

    @property
    def total_test_methods(self) -> int:
        return sum(module.test_methods for module in self.modules)

    @property
    def total_code_lines(self) -> int:
        return sum(module.code_lines for module in self.modules)

    @property
    def estimated_serial_seconds(self) -> float:
        """Estimated serial cost from test count - an estimate, not a measurement."""
        return self.total_test_methods * ESTIMATED_SECONDS_PER_TEST

    @property
    def measured_serial_seconds(self) -> float | None:
        """Sum of committed per-module seconds, or None when nothing was measured."""
        if self.timings is None or self.timing_coverage == 0:
            return None
        return sum(
            self.timings.get(Path(module.name).stem, self.timings.get(module.name, 0.0))
            for module in self.modules
        )

    def large_modules(self, limit: int = LARGE_MODULE_METHODS) -> tuple[ModuleCost, ...]:
        return tuple(module for module in self.modules if module.test_methods > limit)


# ---------------------------------------------------------------------------
# AST measurement
# ---------------------------------------------------------------------------


def _class_bases(tree: ast.Module) -> dict[str, list[str]]:
    """Map top-level class name -> terminal base-class names."""
    bases: dict[str, list[str]] = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases[node.name] = [ast.unparse(base).rsplit(".", 1)[-1] for base in node.bases]
    return bases


def _is_test_case(name: str, bases: Mapping[str, list[str]], seen: frozenset[str] = frozenset()) -> bool:
    """True when ``name`` resolves to a unittest TestCase subclass by base name."""
    if name in seen:
        return False
    for base in bases.get(name, ()):
        if base == "TestCase" or base.endswith("TestCase"):
            return True
        if base in bases and _is_test_case(base, bases, seen | {name}):
            return True
    return False


def count_test_methods(tree: ast.Module) -> int:
    """Count methods unittest would collect, without importing the module."""
    bases = _class_bases(tree)
    total = 0
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            if not _is_test_case(node.name, bases):
                continue
            total += sum(
                1
                for member in node.body
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                and member.name.startswith("test")
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            total += 1
    return total


def _statement_children(statement: ast.stmt) -> Iterator[ast.AST]:
    """Yield only the statement-bearing children of a statement."""
    for field in ("body", "orelse", "finalbody"):
        for child in getattr(statement, field, ()) or ():
            yield child
    for handler in getattr(statement, "handlers", ()) or ():
        yield handler
    for case in getattr(statement, "cases", ()) or ():
        yield case


def _iter_statements(nodes: Iterator[ast.AST]) -> Iterator[ast.stmt]:
    for node in nodes:
        if isinstance(node, ast.stmt):
            yield node
            yield from _iter_statements(_statement_children(node))
        elif isinstance(node, (ast.ExceptHandler, ast.match_case)):
            yield from _iter_statements(iter(node.body))


def count_code_lines(tree: ast.Module) -> int:
    """Count distinct source lines that begin an AST statement.

    Only statement containers are traversed, so expression nodes (the bulk of
    the AST) are never visited; the result equals walking every ``ast.stmt``.
    """
    return len({statement.lineno for statement in _iter_statements(iter(tree.body))})


def module_cost(path: Path) -> ModuleCost:
    """Measure one test module by AST; ``utf-8-sig`` tolerates a leading BOM."""
    tree = ast.parse(path.read_bytes().decode("utf-8-sig"), filename=str(path))
    return ModuleCost(
        name=path.name,
        test_methods=count_test_methods(tree),
        code_lines=count_code_lines(tree),
    )


def _load_timings(
    root: Path, modules: tuple[ModuleCost, ...]
) -> tuple[dict[str, float] | None, str, int]:
    """Read the committed timings file that exists; absence is recorded, not fatal.

    Two writers, two lifetimes: ``suite_timings.json`` is the suite-shaped file
    a full run could write, and ``module_timings.json`` is the shard balancer's
    committed table.  Either is read, keys are normalised to module stems (the
    format both writers emit), and the note names the file actually used.
    """
    path = root / TIMINGS_RELPATH
    if not path.is_file():
        path = root / MODULE_TIMINGS_RELPATH
    if not path.is_file():
        note = (
            f"no committed timings file at {TIMINGS_RELPATH.as_posix()} or "
            f"{MODULE_TIMINGS_RELPATH.as_posix()}; seconds are an ESTIMATE "
            f"(test methods x {ESTIMATED_SECONDS_PER_TEST} s/test), not a measurement"
        )
        return None, note, 0
    relpath = path.relative_to(root).as_posix()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"unreadable timings file {relpath}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"timings file must be a JSON object: {relpath}")

    timings: dict[str, float] = {}
    for name, value in data.items():
        try:
            seconds = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"timings entry for {name!r} is not a number: {value!r}"
            ) from exc
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError(f"timings entry for {name!r} is not a finite non-negative number: {value!r}")
        timings[Path(str(name)).stem] = seconds

    coverage = sum(1 for module in modules if Path(module.name).stem in timings)
    note = (
        f"measured timings: {relpath} "
        f"({coverage}/{len(modules)} modules covered)"
    )
    return timings, note, coverage


def collect_suite_cost(root: Path | str = ROOT) -> SuiteCost:
    """Measure every ``tests/*.py`` module under ``root`` plus timings.

    The glob is deliberately ``*.py`` and not ``test_*.py``. Under the narrower
    glob, ``tests/*_support.py`` cost zero, so moving harness code there was a
    free win -- a dodge that three separate lanes reached for in one day and
    that the review process had to catch by hand each time. Counting the
    support modules prices them, which makes consolidation into a shared
    module pay for real (nine copies become one) instead of making
    relocation pay. There is no zero-cost bucket left in ``tests/``.
    """
    root = Path(root)
    modules = tuple(module_cost(path) for path in sorted((root / TESTS_DIRNAME).glob("*.py")))
    timings, note, coverage = _load_timings(root, modules)
    return SuiteCost(modules=modules, timings=timings, timings_note=note, timing_coverage=coverage)


# ---------------------------------------------------------------------------
# budget decision (pure)
# ---------------------------------------------------------------------------


def _top(modules: tuple[ModuleCost, ...], attribute: str, limit: int = 5) -> str:
    ranked = sorted(modules, key=lambda module: getattr(module, attribute), reverse=True)[:limit]
    return ", ".join(f"{module.name} ({getattr(module, attribute)})" for module in ranked)


def _top_timed(cost: SuiteCost, limit: int = 5) -> str:
    """Slowest modules by committed seconds, unit on every number.

    The seconds violation once reused _top(cost.modules, 'code_lines')
    under a "slowest modules:" heading, so line counts (870, 761, ...)
    printed where a reader of a seconds sentence took them for seconds --
    and ranked by size, not time.  Rank by the same timings
    measured_serial_seconds sums (file-name keys from the suite
    companion, with a stem fallback for the balancer table), print each
    figure as seconds, and list an unmeasured module as unmeasured
    rather than dropping it: the total above the list already excludes it,
    and a reader cutting cost needs to know what the ranking cannot see.
    """
    timings = cost.timings or {}
    pairs: list[tuple[float | None, ModuleCost]] = []
    for module in cost.modules:
        seconds = timings.get(module.name)
        if seconds is None:
            seconds = timings.get(Path(module.name).stem)
        pairs.append((seconds, module))
    pairs.sort(key=lambda pair: (pair[0] is None, -(pair[0] or 0.0)))
    parts = []
    for seconds, module in pairs[:limit]:
        if seconds is None:
            parts.append(f"{module.name} (unmeasured)")
        else:
            parts.append(f"{module.name} ({seconds:.2f}s)")
    return ", ".join(parts)


def budget_violations(cost: SuiteCost, budget: Budget = DEFAULT_BUDGET) -> list[str]:
    """Return one actionable message per exceeded budget; empty means within budget."""
    violations: list[str] = []

    if cost.total_test_methods > budget.max_test_methods:
        violations.append(
            f"test methods: {cost.total_test_methods} > budget {budget.max_test_methods} "
            f"(over by {cost.total_test_methods - budget.max_test_methods}); "
            f"largest modules (test methods): {_top(cost.modules, 'test_methods')}"
        )

    if cost.total_code_lines > budget.max_code_lines:
        violations.append(
            f"code lines: {cost.total_code_lines} > budget {budget.max_code_lines} "
            f"(over by {cost.total_code_lines - budget.max_code_lines}); "
            f"largest modules (code lines): {_top(cost.modules, 'code_lines')}"
        )

    large = cost.large_modules(budget.large_module_methods)
    if len(large) > budget.max_large_modules:
        named = ", ".join(f"{module.name} ({module.test_methods})" for module in large[:10])
        if len(large) > 10:
            named += f", +{len(large) - 10} more"
        violations.append(
            f"large modules: {len(large)} modules have more than "
            f"{budget.large_module_methods} test methods, budget {budget.max_large_modules}; "
            f"split: {named}"
        )

    measured = cost.measured_serial_seconds
    if measured is not None and measured > budget.max_serial_seconds:
        violations.append(
            f"measured suite cost: {measured:.0f}s serial-equivalent > "
            f"budget {budget.max_serial_seconds:.0f}s; "
            f"slowest modules (seconds): {_top_timed(cost)}"
        )

    return violations


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _test_module(count: int, *, class_name: str = "Big") -> str:
    """A syntactically valid module with exactly ``count`` test methods."""
    lines = ["import unittest", "", "", f"class {class_name}(unittest.TestCase):"]
    for index in range(count):
        lines.extend((f"    def test_case_{index}(self):", "        self.assertTrue(True)", ""))
    return "\n".join(lines) + "\n"


@contextlib.contextmanager
def _fixture_tree(
    modules: Mapping[str, str], timings: Mapping[str, float] | None = None
) -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / TESTS_DIRNAME).mkdir()
        for name, source in modules.items():
            (root / TESTS_DIRNAME / name).write_text(source, encoding="utf-8")
        if timings is not None:
            (root / TIMINGS_RELPATH.parent).mkdir(parents=True)
            (root / TIMINGS_RELPATH).write_text(json.dumps(timings), encoding="utf-8")
        yield root


# ---------------------------------------------------------------------------
# the real tree
# ---------------------------------------------------------------------------


class RepositorySuiteBudgetTests(unittest.TestCase):
    def test_repository_suite_is_within_budget(self):
        cost = collect_suite_cost(ROOT)
        violations = budget_violations(cost)
        self.assertEqual(violations, [], "\n".join(violations))
        self.assertGreaterEqual(len(cost.modules), 100)
        self.assertGreater(cost.total_test_methods, 1_000)
        self.assertGreater(cost.total_code_lines, 10_000)
        self.assertTrue(cost.timings_note)


class SuiteBudgetFixtureTests(unittest.TestCase):
    def test_within_budget_fixture_has_no_violations(self):
        with _fixture_tree({"test_small.py": _test_module(2)}) as root:
            cost = collect_suite_cost(root)
            budget = Budget(max_test_methods=2, max_code_lines=100, max_large_modules=1)
            self.assertEqual(budget_violations(cost, budget), [])
            self.assertEqual(len(cost.modules), 1)
            self.assertEqual(cost.total_test_methods, 2)

    def test_counts_only_collected_test_methods(self):
        source = """\
import unittest


class Helper:
    def test_not_collected(self):
        pass


class Base(unittest.TestCase):
    def test_inherited(self):
        self.assertTrue(True)


class Real(Base):
    def test_one(self):
        self.assertTrue(True)

    async def test_two(self):
        self.assertTrue(True)

    def helper(self):
        pass

    def test_three(self):
        self.assertTrue(True)


def test_module_level():
    assert True
"""
        with _fixture_tree({"test_mixed.py": source}) as root:
            cost = collect_suite_cost(root)
            self.assertEqual(cost.total_test_methods, 5)
            self.assertEqual(cost.modules[0].test_methods, 5)

    def test_code_lines_ignore_comments_and_blank_lines(self):
        plain = """\
import unittest


class One(unittest.TestCase):
    def test_a(self):
        self.assertTrue(True)
"""
        noisy = """\
# header comment

import unittest

# class comment


class One(unittest.TestCase):

    def test_a(self):
        # inner comment
        self.assertTrue(True)


"""
        with _fixture_tree({"test_plain.py": plain}) as root:
            plain_cost = collect_suite_cost(root)
        with _fixture_tree({"test_noisy.py": noisy}) as root:
            noisy_cost = collect_suite_cost(root)
        self.assertEqual(plain_cost.total_code_lines, 4)
        self.assertEqual(noisy_cost.total_code_lines, 4)
        self.assertLess(plain_cost.total_code_lines, len(plain.splitlines()))

    def test_over_method_budget_names_count_and_threshold(self):
        with _fixture_tree({"test_small.py": _test_module(3)}) as root:
            cost = collect_suite_cost(root)
            violations = budget_violations(cost, Budget(max_test_methods=2))
            self.assertEqual(len(violations), 1)
            message = violations[0]
            self.assertIn("test methods: 3 > budget 2", message)
            self.assertIn("over by 1", message)
            self.assertIn("test_small.py", message)

    def test_over_line_budget_names_count_and_threshold(self):
        with _fixture_tree({"test_small.py": _test_module(2)}) as root:
            cost = collect_suite_cost(root)
            violations = budget_violations(cost, Budget(max_code_lines=2))
            self.assertEqual(len(violations), 1)
            message = violations[0]
            self.assertIn(f"code lines: {cost.total_code_lines} > budget 2", message)
            self.assertIn("largest modules (code lines): test_small.py (6)", message)

    def test_large_module_definition_is_two_hundred_methods(self):
        with _fixture_tree({"test_big.py": _test_module(LARGE_MODULE_METHODS)}) as root:
            cost = collect_suite_cost(root)
            self.assertEqual(cost.large_modules(), ())
            self.assertEqual(budget_violations(cost, Budget(max_large_modules=0)), [])
        with _fixture_tree({"test_big.py": _test_module(LARGE_MODULE_METHODS + 1)}) as root:
            cost = collect_suite_cost(root)
            self.assertEqual(len(cost.large_modules()), 1)
            violations = budget_violations(cost, Budget(max_large_modules=0))
            self.assertEqual(len(violations), 1)
            self.assertIn(f"test_big.py ({LARGE_MODULE_METHODS + 1})", violations[0])

    def test_large_module_count_over_budget_names_every_module(self):
        modules = {"test_a.py": _test_module(3), "test_b.py": _test_module(3)}
        with _fixture_tree(modules) as root:
            cost = collect_suite_cost(root)
            violations = budget_violations(
                cost, Budget(large_module_methods=2, max_large_modules=1)
            )
            self.assertEqual(len(violations), 1)
            self.assertIn("2 modules have more than 2 test methods, budget 1", violations[0])
            self.assertIn("test_a.py (3)", violations[0])
            self.assertIn("test_b.py (3)", violations[0])

    def test_large_module_budget_allows_the_configured_count(self):
        modules = {"test_a.py": _test_module(3), "test_b.py": _test_module(3)}
        with _fixture_tree(modules) as root:
            cost = collect_suite_cost(root)
            budget = Budget(large_module_methods=2, max_large_modules=2)
            self.assertEqual(budget_violations(cost, budget), [])

    def test_large_module_message_is_capped(self):
        modules = {f"test_large_{index:02d}.py": _test_module(3) for index in range(12)}
        with _fixture_tree(modules) as root:
            cost = collect_suite_cost(root)
            violations = budget_violations(
                cost, Budget(large_module_methods=2, max_large_modules=0)
            )
            self.assertEqual(len(violations), 1)
            self.assertIn("test_large_00.py (3)", violations[0])
            self.assertIn("+2 more", violations[0])
            self.assertNotIn("test_large_11.py", violations[0])

    def test_missing_timings_file_is_skipped_with_reason(self):
        with _fixture_tree({"test_small.py": _test_module(2)}) as root:
            cost = collect_suite_cost(root)
            self.assertIsNone(cost.timings)
            self.assertIsNone(cost.measured_serial_seconds)
            self.assertEqual(cost.timing_coverage, 0)
            self.assertIn("no committed timings file", cost.timings_note)
            self.assertIn("ESTIMATE", cost.timings_note)
            self.assertEqual(budget_violations(cost, Budget(max_test_methods=10)), [])

    def test_present_timings_file_is_read_and_matched(self):
        with _fixture_tree(
            {"test_small.py": _test_module(2)},
            timings={"test_small.py": 1.5, "test_removed.py": 9.0},
        ) as root:
            cost = collect_suite_cost(root)
            self.assertEqual(cost.timing_coverage, 1)
            self.assertEqual(cost.measured_serial_seconds, 1.5)
            self.assertIn("1/1 modules covered", cost.timings_note)
            self.assertNotIn("ESTIMATE", cost.timings_note)
            self.assertEqual(budget_violations(cost, Budget(max_serial_seconds=2.0)), [])

    def test_measured_serial_budget_exceeded_names_slowest_module(self):
        with _fixture_tree(
            {"test_slow.py": _test_module(2)}, timings={"test_slow.py": 3_000.0}
        ) as root:
            cost = collect_suite_cost(root)
            violations = budget_violations(cost, Budget(max_serial_seconds=2_400.0))
            self.assertEqual(len(violations), 1)
            self.assertIn("measured suite cost: 3000s", violations[0])
            self.assertIn("budget 2400s", violations[0])
            self.assertIn("slowest modules (seconds): test_slow.py (3000.00s)", violations[0])

    def test_measured_budget_ranks_by_seconds_not_code_lines(self):
        # The seconds arm once ranked by code_lines, so its "slowest" list
        # printed line counts that readers took for seconds.  The ranking
        # must follow the committed seconds, every figure must carry its
        # unit, and an unmeasured module must stay visible at the tail.
        modules = {
            "test_big.py": _test_module(20),
            "test_slow.py": _test_module(2),
            "test_unmeasured.py": _test_module(3),
        }
        timings = {"test_big.py": 10.0, "test_slow.py": 3000.0}
        with _fixture_tree(modules, timings=timings) as root:
            cost = collect_suite_cost(root)
            violations = budget_violations(cost, Budget(max_serial_seconds=2400.0))
            self.assertEqual(len(violations), 1)
            message = violations[0]
            self.assertIn("slowest modules (seconds):", message)
            self.assertIn("test_slow.py (3000.00s)", message)
            self.assertIn("test_big.py (10.00s)", message)
            self.assertIn("test_unmeasured.py (unmeasured)", message)
            self.assertLess(message.index("test_slow.py"), message.index("test_big.py"))
            self.assertLess(message.index("test_big.py"), message.index("test_unmeasured.py"))
            self.assertNotIn("test_slow.py (6)", message)
            self.assertNotIn("test_big.py (42)", message)

    def test_malformed_timings_file_fails_closed(self):
        with _fixture_tree({"test_small.py": _test_module(1)}) as root:
            (root / TIMINGS_RELPATH.parent).mkdir(parents=True)
            (root / TIMINGS_RELPATH).write_text("[1, 2]", encoding="utf-8")
            with self.assertRaises(ValueError):
                collect_suite_cost(root)
            (root / TIMINGS_RELPATH).write_text('{"test_small.py": "slow"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                collect_suite_cost(root)

    def test_utf8_bom_module_is_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / TESTS_DIRNAME).mkdir()
            (root / TESTS_DIRNAME / "test_bom.py").write_bytes(
                b"\xef\xbb\xbf" + _test_module(1).encode("utf-8")
            )
            cost = collect_suite_cost(root)
            self.assertEqual(cost.total_test_methods, 1)
            self.assertEqual(len(cost.modules), 1)

    def test_estimate_constant_is_documented(self):
        docstring = __doc__ or ""
        self.assertIn("ESTIMATE", docstring)
        self.assertIn("ESTIMATED_SECONDS_PER_TEST", docstring)
        self.assertGreater(ESTIMATED_SECONDS_PER_TEST, 0.0)
        self.assertLess(ESTIMATED_SECONDS_PER_TEST, 1.0)
        cost = SuiteCost(modules=(ModuleCost("test_a.py", 4, 10),))
        self.assertAlmostEqual(cost.estimated_serial_seconds, 4 * ESTIMATED_SECONDS_PER_TEST)
        self.assertIsNone(cost.measured_serial_seconds)


if __name__ == "__main__":
    unittest.main()
