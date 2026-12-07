"""Run the three contract suites no discovery root reached.

``app_isolation`` (orphan gate O3), ``session_recovery`` and
``atomic_updates.fixture`` (O4) each ship a real contract suite under ``tools/``
or inside their own package. Nothing executes them: no workflow names the
paths, ``tests/`` never imports the modules, and ``run_tests_sharded.py``
walks ``tests/`` only. The suite therefore stayed green while the guards were
unobserved -- the defect was reachability, not the assertions.

This module bridges those suites into the one tree ``python -m unittest
discover -s tests`` walks. The suites are unchanged; the only new assertions are the two below,
for the one guard the suites prove vacuously: their hostile duplicate-key
documents are rejected by schema validation even when the duplicate-key hook is
removed, so nothing there notices a *valid* document that names a field twice.

Cost is counted where the tests live: 20 + 33 + 32 bridged methods, plus 2 here.
"""
from __future__ import annotations

import unittest
from pathlib import Path

from canopy_features.app_isolation import AppIsolationError, parse_request_document
from canopy_features.atomic_updates.contract import AtomicUpdatesError
from canopy_features.atomic_updates.fixture import parse_fixture

ROOT = Path(__file__).resolve().parents[1]

# Paths, not imports: each suite is run from its own directory exactly as its
# README documents, so ``synthetic_fixtures`` and ``probe_readonly`` resolve.
ORPHAN_SUITES = (
    "tools/lacos_app_isolation",
    "tools/session_recovery",
    "canopy_features/atomic_updates/tests",
)
REQUEST_FIXTURE = ROOT / "scratch/lacos_app_isolation/fixtures/F001_valid_flatpak.json"
UPDATE_FIXTURE = (
    ROOT / "scratch/lacos_atomic_updates/fixtures/F001-ready-handoff.json")


class DuplicateKeyContractTests(unittest.TestCase):
    """A field named twice is refused, never collapsed to its last value."""

    def test_request_that_names_host_context_twice_is_refused(self):
        # A reader sees "guest"; last-key-wins would decide "host". The
        # untrusted document must not be readable two ways.
        text = REQUEST_FIXTURE.read_text(encoding="utf-8").replace(
            '"host_context":"guest"',
            '"host_context":"guest","host_context":"host"')
        self.assertEqual(text.count('"host_context"'), 2)
        with self.assertRaises(AppIsolationError):
            parse_request_document(text.encode("utf-8"))

    def test_fixture_that_names_its_expectation_twice_is_refused(self):
        # The gate compares against ``expect``; a second declaration would let
        # a fixture assert a decision nobody can see in the file.
        text = UPDATE_FIXTURE.read_text(encoding="utf-8").replace(
            '"expect": "READY_FOR_HANDOFF"',
            '"expect": "BLOCKED", "expect": "READY_FOR_HANDOFF"')
        self.assertEqual(text.count('"expect"'), 2)
        with self.assertRaises(AtomicUpdatesError):
            parse_fixture(text)


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    suite.addTests(tests)
    for relative in ORPHAN_SUITES:
        directory = ROOT / relative
        # ``discover(top_level_dir=...)`` puts the suite's own directory on
        # ``sys.path`` while it imports, exactly as running the suite from that
        # directory does. Adding it here as well would be a second dynamic
        # entry: tests/test_c100_test_module_identity_isolation.py refuses one.
        loaded = loader.discover(str(directory), pattern="test_*.py",
                                 top_level_dir=str(directory))
        # A filesystem check, not a test count: ``-k`` filters test names, so a
        # filtered run legitimately discovers zero tests here. A deleted suite
        # is the failure this guards.
        if not list(directory.glob("test_*.py")):
            raise AssertionError(f"{relative}: contract suite is missing")
        suite.addTests(loaded)
    return suite
