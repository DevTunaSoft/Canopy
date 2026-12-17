"""CORE-10 bounded first slice: the installer preview planner must not carry
active Mint acceptance commands.

These are source-contract absence checks plus a plan-output absence check.
They prove only that the retired Mint acceptance-command path is no longer
active in this planner; they are not native Plasma 6 acceptance evidence and
make no product-completion claim.
"""
from pathlib import Path
import tempfile
import unittest

from canopy_features.installer import preview_install_plan as plan

ROOT = Path(__file__).resolve().parents[1]
PLANNER = ROOT / "canopy_features" / "installer" / "preview_install_plan.py"
ARCHIVE = ROOT / "docs" / "archive" / "DO_NOT_USE_HISTORICAL_ONLY"


class Core10InstallerMintRetirementTests(unittest.TestCase):
    def _text(self):
        return PLANNER.read_bytes().decode("utf-8")

    def test_planner_does_not_import_mint_smoke_tool(self):
        self.assertNotIn("mint_classic_qt_smoke", self._text())

    def test_planner_does_not_import_mint_preflight_tool(self):
        self.assertNotIn("mint_guest_preflight", self._text())

    def test_planner_does_not_emit_mint_tool_paths(self):
        text = self._text()
        self.assertNotIn("tools/mint_classic_qt_smoke.py", text)
        self.assertNotIn("tools/mint_guest_preflight.py", text)

    def test_plan_output_has_no_mint_acceptance_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "canopy-classic-spike"
            binary.write_bytes(b"preview binary placeholder\n")
            binary.chmod(0o755)
            result = plan.build_plan(binary, data_home=root / "data")
        for step in result["steps"]:
            with self.subTest(phase=step["phase"]):
                self.assertNotIn("mint", str(step.get("command", "")).lower())
                self.assertNotIn("mint", str(step.get("tool", "")).lower())

    def test_archived_mint_evidence_is_preserved(self):
        archived = sorted(p.name for p in ARCHIVE.glob("MINT_*.md"))
        self.assertGreaterEqual(len(archived), 4)


if __name__ == "__main__":
    unittest.main()
