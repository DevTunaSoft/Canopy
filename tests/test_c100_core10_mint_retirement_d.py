"""CORE-10 final bounded slice D: the last Mint CLI tools and flag are gone.

Source-contract absence checks only. Nothing here runs a guest, Qt, a build,
native Plasma acceptance or visual approval, and no product completion is
claimed.
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path
import unittest

from canopy_features.installer import preview_install_plan as planner

ROOT = Path(__file__).resolve().parents[1]

RETIRED_PATHS = (
    "tools/mint_classic_qt_smoke.py",
    "tools/mint_guest_preflight.py",
    "tests/test_mint_classic_qt_smoke.py",
    "tests/test_mint_guest_preflight.py",
    "tests/test_mint_guest_preflight_contradictory_release.py",
)
RETIRED_MODULES = (
    "tools.mint_classic_qt_smoke",
    "tools.mint_guest_preflight",
)
PLANNER = "canopy_features/installer/preview_install_plan.py"
LIVE_FOLDERS = ("canopy_features", "tools", "tests")
ARCHIVED = (
    "MINT_ACCEPTANCE_REPORT_GATE.md",
    "MINT_CLASSIC_QT_SMOKE.md",
    "MINT_GUEST_PREFLIGHT.md",
    "MINT_SESSION_ARCHITECTURE.md",
)


def _import_targets(text):
    """Yield dotted import targets in *text* without importing any module."""
    tree = ast.parse(text.lstrip("\ufeff"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            for alias in node.names:
                yield base + "." + alias.name if base else alias.name


class Core10FinalMintRetirementTests(unittest.TestCase):
    def test_retired_tools_and_their_tests_are_absent(self):
        for rel in RETIRED_PATHS:
            with self.subTest(path=rel):
                self.assertFalse((ROOT / rel).exists(), rel)

    def test_planner_source_has_no_mint_release_flag_or_field(self):
        text = (ROOT / PLANNER).read_bytes().decode("utf-8")
        self.assertNotIn("mint_release", text)
        self.assertNotIn("--mint-release", text)

    def test_planner_api_has_no_mint_release_parameter(self):
        self.assertNotIn(
            "mint_release", inspect.signature(planner.build_plan).parameters
        )

    def test_no_live_import_of_retired_tools(self):
        for folder in LIVE_FOLDERS:
            for path in sorted((ROOT / folder).rglob("*.py")):
                targets = _import_targets(path.read_bytes().decode("utf-8"))
                for target in targets:
                    for retired in RETIRED_MODULES:
                        if target == retired or target.startswith(retired + "."):
                            self.fail(f"{path.relative_to(ROOT)} imports {target}")

    def test_archived_mint_evidence_is_still_present(self):
        folder = ROOT / "docs/archive/DO_NOT_USE_HISTORICAL_ONLY"
        for name in ARCHIVED:
            with self.subTest(name=name):
                blob = folder / name
                self.assertTrue(blob.is_file(), name)
                self.assertGreater(blob.stat().st_size, 0, name)


if __name__ == "__main__":
    unittest.main()
