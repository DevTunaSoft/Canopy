"""Tests for the read-only shared-core capability catalog."""
from __future__ import annotations

import contextlib
import importlib
import sys
import unittest

from canopy_core import capabilities


class CapabilityCatalogTests(unittest.TestCase):
    def test_catalog_is_bounded_and_sorted(self):
        names = capabilities.names()
        self.assertLessEqual(len(names), capabilities.MAX_CAPABILITIES)
        self.assertEqual(names, tuple(sorted(names)))
        self.assertEqual(len(names), len(set(names)))

    @contextlib.contextmanager
    def evicted(self, target: str):
        """Remove ``target`` from ``sys.modules`` for one check, then restore it.

        The suite runs many modules in one process (``unittest discover``) and,
        under ``tools/run_tests.py``, one process per shard, so ``sys.modules``
        is shared state that outlives this class. Dropping an entry without
        putting the *same object* back hands every later importer a second copy
        of the file while earlier importers keep the first, and ``isinstance``
        then fails across modules (measured: PE-063 dock preview raised
        ``PreviewInputError: expected a PinnedItems source record``). Importing
        first and restoring the original object keeps the check local.
        """
        original = sys.modules[importlib.import_module(target).__name__]
        sys.modules.pop(target)
        try:
            yield original
        finally:
            sys.modules[target] = original

    def test_describe_does_not_import_feature_modules(self):
        target = "canopy_features.dock.dock_pinned_items"
        with self.evicted(target) as original:
            described = capabilities.describe("dock.pins.state")
            self.assertFalse(described.visual)
            self.assertEqual(described.module, target)
            self.assertNotIn(target, sys.modules)
        self.assertIs(sys.modules.get(target), original)

    def test_load_returns_real_callable(self):
        function = capabilities.load("launcher.focus.move")
        self.assertTrue(callable(function))
        self.assertEqual(function.__name__, "move")

    def test_load_is_lazy_for_other_entries(self):
        target = "canopy_features.installer.preview_install_plan"
        with self.evicted(target) as original:
            capabilities.load("dock.running.state")
            self.assertNotIn(target, sys.modules)
        self.assertIs(sys.modules.get(target), original)

    def test_unknown_and_malformed_names_fail_closed(self):
        for name in ("", "unknown.capability", "../etc/passwd",
                     "LAUNCHER.FOCUS.MOVE", None, 42):
            with self.subTest(name=name), self.assertRaises(capabilities.CapabilityError):
                capabilities.describe(name)

    def test_catalog_excludes_visual_presentation_modules(self):
        for described in (capabilities.describe(name) for name in capabilities.names()):
            self.assertFalse(described.visual)
            self.assertNotIn("qml", described.module.lower())
            self.assertNotIn("visual", described.module.lower())

    def test_descriptor_is_immutable(self):
        described = capabilities.describe("security.uri.validate")
        with self.assertRaises(Exception):
            described.area = "visual"


if __name__ == "__main__":
    unittest.main()
