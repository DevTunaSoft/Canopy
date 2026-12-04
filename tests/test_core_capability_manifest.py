"""Static capability-manifest audit: import-free, deterministic, fail-closed.

The audit reads catalog target source as text and parses it with ``ast``; it
must never import or execute a feature module. Bad entries become reported
problems, never escaped exceptions.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path
import sys
import tempfile
import unittest

from canopy_core import capabilities
from canopy_core.capability_manifest import (
    EMPTY,
    INVALID,
    MISSING,
    NO_CALLABLE,
    UNREADABLE,
    UNSAFE,
    VISUAL,
    ManifestProblem,
    ManifestReport,
    verify,
)


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class RealCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # verify() reads and parses every catalog module source (~30 ms,
        # ~1 MiB traced peak here). These two independent results are reused
        # by the content and determinism tests; the no-import test below still
        # calls verify() itself after clearing sys.modules.
        cls.clean_report = verify()
        cls.second_report = verify()

    def test_real_catalog_audits_clean(self):
        report = self.clean_report
        self.assertTrue(report.ok, report.problems)
        self.assertEqual(report.checked, len(capabilities.names()))
        self.assertEqual(report.problems, ())

    def test_audit_does_not_import_any_feature_module(self):
        targets = {capabilities.describe(name).module
                   for name in capabilities.names()}
        saved = {name: sys.modules[name]
                 for name in targets if name in sys.modules}
        for name in targets:
            sys.modules.pop(name, None)
        try:
            verify()
            leaked = sorted(name for name in targets if name in sys.modules)
            self.assertEqual(leaked, [])
        finally:
            for name in targets:
                sys.modules.pop(name, None)
            sys.modules.update(saved)

    def test_source_has_no_import_or_exec_paths(self):
        source = (Path(capabilities.__file__).parent
                  / "capability_manifest.py").read_text(encoding="utf-8")
        for forbidden in ("import_module", "__import__", "exec(", "eval("):
            with self.subTest(token=forbidden):
                self.assertNotIn(forbidden, source)

    def test_reports_are_immutable_and_ordered(self):
        report = self.clean_report
        self.assertIsInstance(report, ManifestReport)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            report.checked = 0
        again = self.second_report
        self.assertEqual(report, again)


class SyntheticCatalogTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        _write(self.root, "canopy_features/dummy/ok_mod.py",
               "def target():\n    return 1\n")

    def entries(self, **overrides):
        base = {"dummy.ok": ("canopy_features.dummy.ok_mod", "target", "dummy")}
        base.update(overrides)
        return base

    def test_valid_entry_passes(self):
        report = verify(entries=self.entries(), root=self.root)
        self.assertTrue(report.ok, report.problems)
        self.assertEqual(report.checked, 1)
        self.assertEqual(report.problems, ())

    def test_missing_module_is_reported_not_raised(self):
        report = verify(entries=self.entries(
            **{"dummy.bad": ("canopy_features.dummy.missing_mod",
                             "target", "dummy")}), root=self.root)
        self.assertFalse(report.ok)
        self.assertEqual(report.checked, 2)
        self.assertIn(("dummy.bad", MISSING),
                      [(p.name, p.reason) for p in report.problems])
        problem = report.problems[0]
        self.assertIsInstance(problem, ManifestProblem)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            problem.name = "x"

    def test_missing_callable_is_reported(self):
        report = verify(entries=self.entries(
            **{"dummy.bad": ("canopy_features.dummy.ok_mod",
                             "absent", "dummy")}), root=self.root)
        self.assertIn(("dummy.bad", NO_CALLABLE),
                      [(p.name, p.reason) for p in report.problems])

    def test_visual_target_is_rejected(self):
        _write(self.root, "canopy_features/dummy/visual_panel.py",
               "def target():\n    return 1\n")
        report = verify(entries=self.entries(
            **{"dummy.panel": ("canopy_features.dummy.visual_panel",
                               "target", "dummy")}), root=self.root)
        self.assertIn(("dummy.panel", VISUAL),
                      [(p.name, p.reason) for p in report.problems])

    def test_unreadable_source_is_reported_not_raised(self):
        _write(self.root, "canopy_features/dummy/broken_mod.py",
               "def target(:\n    pass\n")
        report = verify(entries=self.entries(
            **{"dummy.bad": ("canopy_features.dummy.broken_mod",
                             "target", "dummy")}), root=self.root)
        self.assertIn(("dummy.bad", UNREADABLE),
                      [(p.name, p.reason) for p in report.problems])

    def test_traversal_module_name_is_reported_without_path_access(self):
        probe = self.root / "canopy_features/dummy/evil_target.py"
        probe.write_text("def target():\n    return 1\n", encoding="utf-8")
        report = verify(entries=self.entries(
            **{"dummy.bad": ("canopy_features.dummy..evil_target",
                             "target", "dummy")}), root=self.root)
        self.assertIn(("dummy.bad", INVALID),
                      [(p.name, p.reason) for p in report.problems])
        # The malformed name must never be converted into a filesystem path.
        self.assertFalse((self.root / "canopy_features/dummy/..evil_target.py").exists())

    def test_symlinked_target_is_rejected(self):
        outside = self.root / "outside" / "outside_mod.py"
        outside.parent.mkdir(parents=True, exist_ok=True)
        outside.write_text("def target():\n    return 1\n", encoding="utf-8")
        link = self.root / "canopy_features/dummy/linked_mod.py"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this host")
        report = verify(entries=self.entries(
            **{"dummy.bad": ("canopy_features.dummy.linked_mod",
                             "target", "dummy")}), root=self.root)
        self.assertIn(("dummy.bad", UNSAFE),
                      [(p.name, p.reason) for p in report.problems])

    def test_empty_catalog_is_a_problem(self):
        report = verify(entries={}, root=self.root)
        self.assertFalse(report.ok)
        self.assertEqual([(p.name, p.reason) for p in report.problems],
                         [("", EMPTY)])

    def test_problems_are_sorted_and_deterministic(self):
        _write(self.root, "canopy_features/dummy/aaa.py", "x = 1\n")
        entries = self.entries(
            **{"dummy.zzz": ("canopy_features.dummy.aaa", "target", "dummy"),
               "dummy.aaa": ("canopy_features.dummy.nope", "target", "dummy")})
        first = verify(entries=entries, root=self.root)
        second = verify(entries=entries, root=self.root)
        self.assertEqual(first, second)
        names = [p.name for p in first.problems]
        self.assertEqual(names, sorted(names))
        # Literal findings: the missing module sorts first, then the present
        # module without the declared callable.
        self.assertEqual([(p.name, p.reason) for p in first.problems],
                         [("dummy.aaa", "module file missing"),
                          ("dummy.zzz", "callable missing")])


class MalformedKeyTests(unittest.TestCase):
    """Malformed mapping keys must become bounded problems, never a raise.

    ``verify`` validates each key with ``isinstance(name, str)`` but used to
    sort the raw keys first, so a mapping mixing strings with other key types
    escaped a built-in ``TypeError`` instead of reporting INVALID problems.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def target(self):
        return ("canopy_features.dummy.ok_mod", "target", "dummy")

    def _pairs(self, entries):
        report = verify(entries=entries, root=self.root)
        return report, [(p.name, p.reason) for p in report.problems]

    def test_mixed_string_and_int_keys_are_reported(self):
        report, pairs = self._pairs({"dummy.ok": self.target(), 7: self.target()})
        self.assertFalse(report.ok)
        self.assertEqual(report.checked, 2)
        self.assertIn(("dummy.ok", MISSING), pairs)
        self.assertIn(("7", INVALID), pairs)

    def test_mixed_string_and_none_keys_are_reported(self):
        report, pairs = self._pairs({"dummy.ok": self.target(), None: self.target()})
        self.assertEqual(report.checked, 2)
        self.assertIn(("None", INVALID), pairs)

    def test_mixed_string_and_tuple_keys_are_reported(self):
        key = (1, 2)
        report, pairs = self._pairs({"dummy.ok": self.target(), key: self.target()})
        self.assertEqual(report.checked, 2)
        self.assertIn((str(key), INVALID), pairs)

    def test_every_mixed_key_pair_fails_closed(self):
        bad_keys = (7, None, (1, 2), 3.5, b"bytes", object())
        for key in bad_keys:
            with self.subTest(key_type=type(key).__name__):
                report, pairs = self._pairs(
                    {"dummy.ok": self.target(), key: self.target()})
                self.assertEqual(report.checked, 2)
                self.assertEqual(len(pairs), 2)
                self.assertIn(INVALID, [reason for _, reason in pairs])

    def test_valid_string_keys_keep_sorted_problem_order(self):
        _write(self.root, "canopy_features/dummy/aaa.py", "x = 1\n")
        entries = {"dummy.zzz": ("canopy_features.dummy.aaa", "target", "dummy"),
                   "dummy.aaa": ("canopy_features.dummy.nope", "target", "dummy")}
        report, pairs = self._pairs(entries)
        names = [name for name, _ in pairs]
        self.assertEqual(names, sorted(names))
        first, _ = self._pairs(entries)
        second, _ = self._pairs(entries)
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
