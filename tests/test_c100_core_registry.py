"""Core module registry: every rejection code, seal, ordering and purity.

The registry is the host's only answer to "what exists?". A bad name, a
foreign module path or a non-callable factory must be refused where it is
registered, in one pass that reports everything, and registration must never
import the module it records.
"""

import sys
import tempfile
import unittest
from pathlib import Path

from canopy_core.registry import (
    DUPLICATE_MODULE,
    DUPLICATE_NAME,
    EMPTY_NAME,
    FACTORY_NOT_CALLABLE,
    INVALID_GROUP,
    INVALID_MODULE,
    INVALID_NAME,
    MODULE_OUTSIDE_PACKAGE,
    NAME_TOO_LONG,
    NON_ASCII_NAME,
    REGISTRY_FULL,
    REGISTRY_SEALED,
    REJECTION_CODES,
    UNKNOWN_NAME,
    ModuleRegistry,
    ModuleSpec,
    RegistrationError,
)


def factory():
    return "built"


def _explode():
    raise AssertionError("registration must never call the factory")


def spec(name="dock.pins", module="canopy_features.dock.dock_pinned_items", **kwargs):
    kwargs.setdefault("factory", factory)
    return ModuleSpec(name=name, module=module, **kwargs)


class RejectionCodeTests(unittest.TestCase):
    """One test per named rejection code, each asserting the code and that
    nothing was stored."""

    def setUp(self):
        self.registry = ModuleRegistry()

    def assertRejected(self, candidate, code):
        with self.assertRaises(RegistrationError) as caught:
            self.registry.register(candidate)
        self.assertEqual(caught.exception.code, code)
        self.assertTrue(str(caught.exception).startswith(code + ":"))
        self.assertEqual(len(self.registry), 0)
        self.assertNotIn(candidate.name, self.registry)

    def test_empty_name_rejected(self):
        self.assertRejected(spec(name=""), EMPTY_NAME)

    def test_non_ascii_name_rejected(self):
        self.assertRejected(spec(name="döck.pins"), NON_ASCII_NAME)

    # One row per former sibling method; the label is that method's name.
    REJECTED_ROWS_CASES = (
        # label, v0
        ('test_space_in_name_rejected', 'dock pins'),
        ('test_leading_digit_rejected', '9dock'),
        ('test_empty_dotted_segment_rejected', 'dock..pins'),
        ('test_leading_separator_rejected', '.dock'),
        ('test_trailing_separator_rejected', 'dock.'),
        ('test_non_string_name_rejected', 42),
    )

    def test_rejected_rows(self):
        for label, v0 in self.REJECTED_ROWS_CASES:
            with self.subTest(label):
                # The fixture is per-row: setUp() is what a method
                # used to get from unittest, and the row mutates it.
                self.setUp()
                self.assertRejected(spec(name=v0), INVALID_NAME)

    def test_name_over_64_bytes_rejected(self):
        self.assertRejected(spec(name="a" * 65), NAME_TOO_LONG)

    def test_name_at_64_bytes_accepted(self):
        self.registry.register(spec(name="a" * 64))
        self.assertEqual(self.registry.names(), ("a" * 64,))

    # One row per former sibling method; the label is that method's name.
    REJECTED_ROWS_1_CASES = (
        # label, v0
        # A syntactically legal path that does not start with a project
        # package is refused as outside the package, not as malformed.
        ('test_relative_module_path_rejected', 'dock.dock_pinned_items'),
        ('test_module_outside_package_rejected', 'os.path'),
        ('test_package_prefix_confusion_rejected', 'canopy_featuresX.dock'),
        ('test_bare_package_rejected', 'canopy_features'),
    )

    def test_rejected_rows_1(self):
        for label, v0 in self.REJECTED_ROWS_1_CASES:
            with self.subTest(label):
                # The fixture is per-row: setUp() is what a method
                # used to get from unittest, and the row mutates it.
                self.setUp()
                self.assertRejected(spec(module=v0), MODULE_OUTSIDE_PACKAGE)

    # One row per former sibling method; the label is that method's name.
    REJECTED_ROWS_2_CASES = (
        # label, v0
        ('test_invalid_module_identifier_rejected', 'canopy_features.9dock'),
        ('test_empty_module_segment_rejected', 'canopy_features..dock'),
    )

    def test_rejected_rows_2(self):
        for label, v0 in self.REJECTED_ROWS_2_CASES:
            with self.subTest(label):
                # The fixture is per-row: setUp() is what a method
                # used to get from unittest, and the row mutates it.
                self.setUp()
                self.assertRejected(spec(module=v0), INVALID_MODULE)

    # One row per former sibling method; the label is that method's name.
    REJECTED_ROWS_3_CASES = (
        # label, v0
        ('test_non_callable_factory_rejected', 42),
        ('test_none_factory_rejected', None),
    )

    def test_rejected_rows_3(self):
        for label, v0 in self.REJECTED_ROWS_3_CASES:
            with self.subTest(label):
                # The fixture is per-row: setUp() is what a method
                # used to get from unittest, and the row mutates it.
                self.setUp()
                self.assertRejected(spec(factory=v0), FACTORY_NOT_CALLABLE)

    def test_invalid_group_rejected(self):
        self.assertRejected(spec(group="Dock UI"), INVALID_GROUP)

    def test_duplicate_name_rejected(self):
        self.registry.register(spec())
        before = self.registry.names()
        with self.assertRaises(RegistrationError) as caught:
            self.registry.register(
                spec(module="canopy_features.dock.dock_running_indicators"))
        self.assertEqual(caught.exception.code, DUPLICATE_NAME)
        self.assertEqual(self.registry.names(), before)

    def test_duplicate_module_under_another_name_rejected(self):
        self.registry.register(spec())
        with self.assertRaises(RegistrationError) as caught:
            self.registry.register(
                spec(name="dock.pins.again",
                     module="canopy_features.dock.dock_pinned_items"))
        self.assertEqual(caught.exception.code, DUPLICATE_MODULE)
        self.assertEqual(self.registry.names(), ("dock.pins",))

    def test_registration_after_seal_rejected(self):
        self.registry.register(spec())
        self.registry.seal()
        with self.assertRaises(RegistrationError) as caught:
            self.registry.register(
                spec(name="dock.running",
                     module="canopy_features.dock.dock_running_indicators"))
        self.assertEqual(caught.exception.code, REGISTRY_SEALED)
        self.assertEqual(self.registry.names(), ("dock.pins",))

    def test_registry_full_rejected(self):
        bounded = ModuleRegistry(max_entries=1)
        bounded.register(spec())
        with self.assertRaises(RegistrationError) as caught:
            bounded.register(
                spec(name="dock.running",
                     module="canopy_features.dock.dock_running_indicators"))
        self.assertEqual(caught.exception.code, REGISTRY_FULL)

    def test_unknown_name_load_code(self):
        with self.assertRaises(RegistrationError) as caught:
            self.registry.load("nobody.home")
        self.assertEqual(caught.exception.code, UNKNOWN_NAME)

    def test_every_rejection_code_is_declared_once(self):
        self.assertEqual(len(REJECTION_CODES), len(set(REJECTION_CODES)))
        self.assertNotIn(UNKNOWN_NAME, REJECTION_CODES)
        for code in REJECTION_CODES:
            self.assertIsInstance(code, str)
            self.assertTrue(code.islower())


class ValidateTests(unittest.TestCase):
    """validate() reports every problem in one pass, in a stable order."""

    def setUp(self):
        self.registry = ModuleRegistry()

    def test_validate_reports_three_problems_at_once(self):
        batch = [
            spec(name="bad name", module="canopy_features.a"),
            spec(name="called", module="canopy_features.b", factory=42),
            spec(name="elsewhere", module="os.path"),
        ]
        report = self.registry.validate(batch)
        self.assertFalse(report.ok)
        self.assertEqual(len(report), 3)
        self.assertEqual(
            report.codes,
            (INVALID_NAME, FACTORY_NOT_CALLABLE, MODULE_OUTSIDE_PACKAGE))
        self.assertEqual(
            [problem.name for problem in report.problems],
            ["bad name", "called", "elsewhere"])
        self.assertEqual(self.registry.validate(batch).codes, report.codes)

    def test_validate_does_not_mutate_the_registry(self):
        report = self.registry.validate([spec()])
        self.assertTrue(report.ok)
        self.assertEqual(len(self.registry), 0)
        self.assertEqual(self.registry.names(), ())

    def test_validate_order_is_independent_of_input_order(self):
        batch = [
            spec(name="", module="canopy_features.empty"),
            spec(name="zeta", module="os.path"),
            spec(name="alpha", module="canopy_features.alpha", factory=None),
        ]
        forward = [(p.code, p.name, p.module)
                   for p in self.registry.validate(batch).problems]
        backward = [(p.code, p.name, p.module)
                    for p in self.registry.validate(reversed(batch)).problems]
        self.assertEqual(forward, backward)
        self.assertEqual(forward, [
            (EMPTY_NAME, "", "canopy_features.empty"),
            (FACTORY_NOT_CALLABLE, "alpha", "canopy_features.alpha"),
            (MODULE_OUTSIDE_PACKAGE, "zeta", "os.path"),
        ])

    def test_validate_catches_duplicates_against_the_catalog(self):
        self.registry.register(spec())
        report = self.registry.validate([
            spec(name="dock.pins.again",
                 module="canopy_features.dock.dock_pinned_items"),
        ])
        self.assertEqual(report.codes, (DUPLICATE_MODULE,))

    def test_validate_reports_every_problem_for_one_entry(self):
        report = self.registry.validate([
            spec(name="x y", module="os.path", factory=42, group="BAD"),
        ])
        self.assertEqual(len(report), 4)
        self.assertEqual(
            report.codes,
            (FACTORY_NOT_CALLABLE, INVALID_GROUP,
             INVALID_NAME, MODULE_OUTSIDE_PACKAGE))

    def test_validate_of_a_healthy_catalog_is_empty(self):
        self.registry.register(spec())
        self.registry.seal()
        report = self.registry.validate()
        self.assertTrue(report.ok)
        self.assertEqual(report.render(), "core registry: no problems")

    def test_report_raise_if_invalid_raises_first_problem(self):
        report = self.registry.validate([spec(name="")])
        with self.assertRaises(RegistrationError) as caught:
            report.raise_if_invalid()
        self.assertEqual(caught.exception.code, EMPTY_NAME)


class RegisterAllTests(unittest.TestCase):
    """register_all keeps valid entries and reports every invalid one."""

    def test_register_all_keeps_valid_and_reports_all_problems(self):
        registry = ModuleRegistry()
        report = registry.register_all([
            spec(name="good.one", module="canopy_features.a"),
            spec(name="", module="canopy_features.b"),
            spec(name="good.two", module="os.path"),
            spec(name="good.three", module="canopy_features.c", factory=None),
        ])
        self.assertEqual(registry.names(), ("good.one",))
        self.assertEqual(
            report.codes,
            (EMPTY_NAME, FACTORY_NOT_CALLABLE, MODULE_OUTSIDE_PACKAGE))

    def test_register_all_after_seal_reports_seal_for_every_spec(self):
        registry = ModuleRegistry()
        registry.register(spec())
        registry.seal()
        report = registry.register_all([
            spec(name="a.one", module="canopy_features.a"),
            spec(name="a.two", module="canopy_features.b"),
        ])
        self.assertEqual(report.codes, (REGISTRY_SEALED, REGISTRY_SEALED))
        self.assertEqual(registry.names(), ("dock.pins",))

    def test_register_all_rejects_duplicates_within_the_batch(self):
        registry = ModuleRegistry()
        report = registry.register_all([
            spec(name="first", module="canopy_features.same"),
            spec(name="second", module="canopy_features.same"),
        ])
        self.assertEqual(registry.names(), ("first",))
        self.assertEqual(report.codes, (DUPLICATE_MODULE,))


class SealTests(unittest.TestCase):
    def test_seal_is_idempotent_and_keeps_the_catalog_readable(self):
        registry = ModuleRegistry()
        registry.register(spec())
        registry.seal()
        registry.seal()
        self.assertTrue(registry.sealed)
        self.assertEqual(registry.names(), ("dock.pins",))
        self.assertEqual(len(registry), 1)
        self.assertIn("dock.pins", registry)
        self.assertEqual(registry.summary().sealed, True)

    def test_validate_still_works_on_a_sealed_registry(self):
        registry = ModuleRegistry()
        registry.seal()
        self.assertTrue(registry.validate([spec()]).ok)
        self.assertFalse(registry.validate([spec(name="")]).ok)

    def test_unsealed_registry_reports_open(self):
        self.assertFalse(ModuleRegistry().summary().sealed)


class SummaryTests(unittest.TestCase):
    def build(self):
        registry = ModuleRegistry()
        registry.register(spec(name="dock.pins",
                               module="canopy_features.dock.dock_pinned_items",
                               group="dock"))
        registry.register(spec(name="dock.running",
                               module="canopy_features.dock.dock_running_indicators",
                               group="dock"))
        registry.register(spec(name="launcher.search",
                               module="canopy_features.launcher.app_search_ranking",
                               group="launcher"))
        return registry

    def test_summary_counts_by_group(self):
        summary = self.build().summary()
        self.assertEqual(summary.total, 3)
        self.assertEqual(
            [(group.group, group.count) for group in summary.groups],
            [("dock", 2), ("launcher", 1)])

    def test_summary_lists_names_in_order_and_all_resolvable(self):
        summary = self.build().summary()
        self.assertEqual(
            [entry.name for entry in summary.entries],
            ["dock.pins", "dock.running", "launcher.search"])
        self.assertTrue(all(entry.resolvable for entry in summary.entries))

    def test_summary_render_is_stable(self):
        first = self.build().summary().render()
        second = self.build().summary().render()
        self.assertEqual(first, second)
        lines = first.splitlines()
        self.assertEqual(lines[0], "core registry: 3 entries, 2 groups, open")
        self.assertIn("  group dock: 2", lines)
        self.assertIn(
            "  dock.pins -> canopy_features.dock.dock_pinned_items [resolvable]",
            lines)

    def test_summary_marks_rejected_candidates_unresolvable(self):
        summary = self.build().summary([
            spec(name="new.good", module="canopy_features.new", group="new"),
            spec(name="new.bad", module="os.path", group="new"),
        ])
        flags = {entry.name: entry.resolvable for entry in summary.entries}
        self.assertEqual(flags, {"new.good": True, "new.bad": False})
        self.assertEqual(summary.total, 1)
        self.assertEqual([(g.group, g.count) for g in summary.groups], [("new", 1)])

    def test_summary_render_shows_unresolvable(self):
        summary = self.build().summary([spec(name="bad", module="os.path")])
        self.assertIn("  bad -> os.path [unresolvable]", summary.render().splitlines())


class PurityTests(unittest.TestCase):
    """Registration must not import, and must not call, the registered module."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        package = self.root / "probe_pkg"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "target.py").write_text(
            "from pathlib import Path\n"
            "Path(__file__).with_name('imported.flag').write_text('x', encoding='utf-8')\n"
            "def make():\n"
            "    return 'made'\n",
            encoding="utf-8",
        )
        self.package = package
        self.flag = package / "imported.flag"
        sys.path.insert(0, str(self.root))
        self.addCleanup(sys.path.remove, str(self.root))
        self.addCleanup(sys.modules.pop, "probe_pkg.target", None)
        self.addCleanup(sys.modules.pop, "probe_pkg", None)

    def test_registration_imports_no_module(self):
        registry = ModuleRegistry(packages=("probe_pkg",))
        registry.register(ModuleSpec(
            name="probe.target", module="probe_pkg.target", factory=factory))
        self.assertFalse(self.flag.exists())
        self.assertNotIn("probe_pkg", sys.modules)
        self.assertNotIn("probe_pkg.target", sys.modules)
        # seal, validate and summarize are equally inert
        registry.seal()
        self.assertTrue(registry.validate().ok)
        registry.summary().render()
        self.assertFalse(self.flag.exists())

    def test_load_imports_only_when_the_host_asks(self):
        registry = ModuleRegistry(packages=("probe_pkg",))
        spec_ = ModuleSpec(
            name="probe.target", module="probe_pkg.target", factory=factory)
        registry.register(spec_)
        self.assertFalse(self.flag.exists())
        self.assertIs(registry.load("probe.target"), factory)
        self.assertTrue(self.flag.exists())
        self.assertIn("probe_pkg.target", sys.modules)

    def test_registration_of_a_missing_module_succeeds(self):
        registry = ModuleRegistry()
        registry.register(spec(name="ghost", module="canopy_features.ghost_xyz"))
        self.assertEqual(registry.names(), ("ghost",))
        with self.assertRaises(ModuleNotFoundError):
            registry.load("ghost")

    def test_registration_never_calls_the_factory(self):
        registry = ModuleRegistry()
        registry.register(spec(factory=_explode))
        registry.validate([spec(name="other", module="canopy_features.other",
                                factory=_explode)])
        registry.summary().render()
        registry.seal()


class CatalogApiTests(unittest.TestCase):
    def test_names_are_sorted_and_iteration_matches(self):
        registry = ModuleRegistry()
        registry.register(spec(name="zeta", module="canopy_features.z"))
        registry.register(spec(name="alpha", module="canopy_features.a"))
        self.assertEqual(registry.names(), ("alpha", "zeta"))
        self.assertEqual(list(registry), ["alpha", "zeta"])
        self.assertEqual([s.name for s in registry.specs()], ["alpha", "zeta"])

    def test_get_returns_the_frozen_spec(self):
        registry = ModuleRegistry()
        stored = registry.register(spec())
        self.assertIs(registry.get("dock.pins"), stored)
        self.assertIsNone(registry.get("missing"))
        with self.assertRaises(Exception):
            stored.name = "mutated"

    def test_register_requires_a_module_spec(self):
        registry = ModuleRegistry()
        with self.assertRaises(TypeError):
            registry.register(("name", "module", factory))

    def test_registry_rejects_an_empty_package_allowlist(self):
        with self.assertRaises(ValueError):
            ModuleRegistry(packages=())

    def test_existing_shell_pack_api_is_preserved(self):
        from canopy_core.registry import PackScan, scan_shell_packs
        self.assertTrue(callable(scan_shell_packs))
        self.assertTrue(hasattr(PackScan, "compatible"))


if __name__ == "__main__":
    unittest.main()
