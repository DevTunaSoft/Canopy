"""CORE-10 slice B regression: retired Mint acceptance paths stay absent.

Scope note: this pins only the sources retired in slice B. The two Mint CLI
tools still imported by the excluded installer preview planner, and the
general planner / plugin-discovery / dependency-contract modules needed by
non-Mint consumers, remain as explicit checkpoint items.
"""
from __future__ import annotations

import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

RETIRED_SOURCE = (
    "canopy_features/mint/compiler_capabilities.py",
    "canopy_features/mint/dependency_probe.py",
    "canopy_features/mint/display_backends.py",
    "canopy_features/mint/guest_acceptance_summary.py",
    "canopy_features/mint/qt_log_diagnostics.py",
    "canopy_features/mint/release_detect.py",
    "canopy_features/mint/screenshot_capture_manifest.py",
    "canopy_features/mint/ssh_noninteractive.py",
    "canopy_features/mint/vbox_guest_readiness.py",
    "tools/mint_acceptance_report_gate.py",
    "tools/qa/mint_acceptance_gate_type_tests.py",
    "tools/qa/mint_guest_preflight_type_tests.py",
    "tools/qa/mint_smoke_direct_invocation_tests.py",
    "tools/qa/mint_smoke_type_guard_tests.py",
)

RETIRED_TESTS = (
    "tests/test_c100_mint_compiler_capabilities.py",
    "tests/test_c100_mint_dependency_probe.py",
    "tests/test_c100_mint_dependency_probe_wrong_type.py",
    "tests/test_c100_mint_display_backends.py",
    "tests/test_c100_mint_guest_acceptance_contradiction.py",
    "tests/test_c100_mint_guest_acceptance_hostile_label_ca739e5.py",
    "tests/test_c100_mint_guest_acceptance_summary.py",
    "tests/test_c100_mint_manifest_output_symlink.py",
    "tests/test_c100_mint_qt_log_diagnostics.py",
    "tests/test_c100_mint_release_detect.py",
    "tests/test_c100_mint_rows_support.py",
    "tests/test_c100_mint_screenshot_capture_manifest.py",
    "tests/test_c100_mint_screenshot_manifest_hostile_path_types.py",
    "tests/test_c100_mint_screenshot_manifest_nonfinite.py",
    "tests/test_c100_mint_ssh_noninteractive.py",
    "tests/test_c100_mint_vbox_guest_readiness.py",
    "tests/test_c100_mint_vbox_ready_blocked_contradiction.py",
    "tests/test_c100_mint_vbox_vminfo_surrogate.py",
    "tests/test_mint_acceptance_gate_type.py",
    "tests/test_mint_acceptance_report_gate.py",
    "tests/test_mint_guest_preflight_type.py",
    "tests/test_mint_smoke_direct_invocation.py",
    "tests/test_mint_smoke_type_guard.py",
)

RETIRED_MODULES = tuple(
    path[:-3].replace("/", ".") for path in RETIRED_SOURCE
)

ARCHIVED = (
    "MINT_ACCEPTANCE_REPORT_GATE.md",
    "MINT_CLASSIC_QT_SMOKE.md",
    "MINT_GUEST_PREFLIGHT.md",
    "MINT_SESSION_ARCHITECTURE.md",
)

# These remain because the excluded installer preview planner still imports
# the two tools; their retirement is a later, sequenced slice. Each checkpoint
# lists every accepted preserved location: slice C relocates three deferred
# modules off their Mint/legacy installer names, so a checkpoint holds only
# while exactly one of its locations is a file (never zero, never duplicated).
CHECKPOINT_FILES = (
    ("tools/mint_classic_qt_smoke.py",),
    ("tools/mint_guest_preflight.py",),
    ("canopy_features/installer/recovery_plan.py",
     "canopy_features/mint/install_recovery_plan.py"),
    ("canopy_features/installer/qt_plugin_discovery.py",
     "canopy_features/mint/qt_plugin_discovery.py"),
    ("canopy_features/installer/version_contract.py",
     "canopy_features/installer/mint_dependency_contract.py"),
)


def _import_targets(text):
    """Yield every dotted import target in *text*, without importing it."""
    tree = ast.parse(text.lstrip("\ufeff"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            for alias in node.names:
                yield base + "." + alias.name if base else alias.name


class Core10MintRetirementBTests(unittest.TestCase):
    def test_retired_source_files_are_absent(self):
        for rel in RETIRED_SOURCE:
            with self.subTest(path=rel):
                self.assertFalse((ROOT / rel).exists(), rel)

    def test_retired_test_files_are_absent(self):
        for rel in RETIRED_TESTS:
            with self.subTest(path=rel):
                self.assertFalse((ROOT / rel).exists(), rel)

    def test_no_live_import_of_retired_modules(self):
        for folder in ("canopy_features", "tools", "tests"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                targets = _import_targets(path.read_bytes().decode("utf-8"))
                for target in targets:
                    for retired in RETIRED_MODULES:
                        if target == retired or target.startswith(retired + "."):
                            self.fail(f"{path.relative_to(ROOT)} imports {target}")

    def test_accessibility_module_has_no_mint_tool_dependency(self):
        text = (ROOT / "canopy_features/accessibility/resize_reflow_evidence.py").read_bytes()
        self.assertNotIn(b"mint_classic_qt_smoke", text)
        from canopy_features.accessibility import resize_reflow_evidence as evidence
        self.assertEqual(evidence.SIZES, ((1920, 1080), (1200, 750), (760, 500)))
        self.assertEqual(evidence.REDUCED_SIZE, (760, 500))

    def test_archived_evidence_preserved(self):
        folder = ROOT / "docs/archive/DO_NOT_USE_HISTORICAL_ONLY"
        for name in ARCHIVED:
            with self.subTest(name=name):
                blob = folder / name
                self.assertTrue(blob.is_file(), name)
                self.assertTrue(blob.stat().st_size > 0, name)
        self.assertIn(b"ARCHIVED", (folder / "README.md").read_bytes())

    def test_checkpoint_boundary_files_remain(self):
        for paths in CHECKPOINT_FILES:
            with self.subTest(paths=paths):
                self.assertEqual(
                    1, sum((ROOT / rel).is_file() for rel in paths), paths
                )
