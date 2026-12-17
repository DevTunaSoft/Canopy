"""Bounded CORE-10 slice C contract: Mint-named active modules are retired.

The recovery planner, the Qt plugin inspector and the installer version
contract keep their general, pure behaviour but no longer live under a Mint
name.  Archived Mint evidence is retained verbatim; stale active documents
carry a superseding marker instead of silently losing their old claims.

No test here runs a guest, a build, Qt, a browser or any native acceptance.
"""
from __future__ import annotations

import importlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

RETIRED = (
    "canopy_features/mint/install_recovery_plan.py",
    "canopy_features/mint/qt_plugin_discovery.py",
    "canopy_features/installer/mint_dependency_contract.py",
)
RELOCATED = (
    ("canopy_features.installer.recovery_plan", "plan_install"),
    ("canopy_features.installer.recovery_plan", "verify_plan_file"),
    ("canopy_features.installer.qt_plugin_discovery", "parse_version"),
    ("canopy_features.installer.qt_plugin_discovery", "assess"),
    ("canopy_features.installer.version_contract", "parse_version"),
    ("canopy_features.installer.version_contract", "evaluate"),
)
OLD_IMPORT = "from canopy_features.mint import install_recovery_plan as planner"
NEW_IMPORT = "from canopy_features.installer import recovery_plan as planner"
CONSUMERS = (
    "tools/register_classic_preview.py",
    "tests/test_register_classic_preview.py",
    "tests/test_size_gate_messages.py",
)
ARCHIVED = (
    "MINT_ACCEPTANCE_REPORT_GATE.md",
    "MINT_CLASSIC_QT_SMOKE.md",
    "MINT_GUEST_PREFLIGHT.md",
    "MINT_SESSION_ARCHITECTURE.md",
)
STALE_DOCS = (
    ("DEVELOPMENT_STATUS.md", "Linux Mint guest acceptance: NOT RUN."),
    ("NEXT_TASKS.md", "Linux Mint guest acceptance: NOT RUN."),
    ("docs/DESKTOP_FEATURE_MATRIX_20261211.md", "| 3 | Mint install |"),
)
SUPERSEDE = "SUPERSEDED_POINT_IN_TIME"

SUPERSCRIPT_TWO = "\u00b2"
ARABIC_INDI_THREE = "\u0663"


class MintNameRetirementTests(unittest.TestCase):
    def test_retired_active_modules_are_absent(self):
        for relative in RETIRED:
            with self.subTest(relative=relative):
                self.assertFalse((ROOT / relative).exists(), relative)

    def test_general_behaviour_survives_at_non_mint_paths(self):
        for module_name, symbol in RELOCATED:
            with self.subTest(module=module_name, symbol=symbol):
                module = importlib.import_module(module_name)
                self.assertTrue(callable(getattr(module, symbol)))

    def test_live_consumers_no_longer_import_the_mint_planner(self):
        for relative in CONSUMERS:
            with self.subTest(relative=relative):
                source = (ROOT / relative).read_text(encoding="utf-8")
                self.assertNotIn(OLD_IMPORT, source)
                self.assertIn(NEW_IMPORT, source)

    def test_unicode_digit_guards_survive_both_relocations(self):
        version = importlib.import_module("canopy_features.installer.version_contract")
        plugins = importlib.import_module("canopy_features.installer.qt_plugin_discovery")
        self.assertIsNone(version.parse_version(SUPERSCRIPT_TWO))
        self.assertIsNone(plugins.parse_version(ARABIC_INDI_THREE))
        report = version.evaluate(
            {"cmake": "3.21", "qt6-core": SUPERSCRIPT_TWO,
             "qt6-declarative": "6.4"}, "22")
        self.assertEqual(report.status, "UNSATISFIED")
        core = next(f for f in report.findings if f.package == "qt6-core")
        self.assertEqual(core.status, "invalid_version")
        assessment = plugins.assess(
            ["qsvg.so"], ["qxcb.so"], qt_version=SUPERSCRIPT_TWO, session="x11")
        self.assertEqual(assessment["status"], "BLOCKED")
        self.assertTrue(any("unparseable" in b for b in assessment["blockers"]))

    def test_foundation_claim_points_at_the_relocated_test(self):
        source = (ROOT / "tests/test_c100_foundation_runs_the_suite.py").read_text(
            encoding="utf-8")
        self.assertNotIn("tests/test_mint_install_recovery_plan.py", source)
        self.assertIn("tests/test_install_recovery_plan.py", source)

    def test_archived_mint_evidence_is_preserved_verbatim(self):
        directory = ROOT / "docs/archive/DO_NOT_USE_HISTORICAL_ONLY"
        for name in ARCHIVED:
            with self.subTest(name=name):
                blob = directory / name
                self.assertTrue(blob.is_file(), name)
                self.assertGreater(blob.stat().st_size, 0, name)
        self.assertIn("ARCHIVED", (directory / "README.md").read_text(encoding="utf-8"))

    def test_stale_active_claims_are_marked_not_erased(self):
        for relative, claim in STALE_DOCS:
            with self.subTest(relative=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                self.assertIn(SUPERSEDE, text)
                self.assertIn(claim, text)


if __name__ == "__main__":
    unittest.main()
