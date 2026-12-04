"""The in-repo Rev3 directive copy must match docs/authority/MANIFEST.sha256."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "tools" / "check_authority_manifest.py"
MANIFEST = REPO / "docs" / "authority" / "MANIFEST.sha256"
AUTHORITY = "docs/authority/MASTER_EXECUTION_DIRECTIVE_2026-11-28_Rev3.md"
PROVENANCE = "Downloads/Canopy_LacOS_Master_Execution_Directive_2026-11-28_Rev3.md"


def run(root):
    return subprocess.run(
        [sys.executable, str(CHECK), "--root", str(root)],
        capture_output=True, text=True, check=False,
    )


class AuthorityManifestTests(unittest.TestCase):
    def test_repository_manifest_verifies(self):
        result = run(REPO)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OK", result.stdout)

    def test_manifest_records_hash_provenance_and_date(self):
        text = MANIFEST.read_text(encoding="utf-8")
        self.assertIn("1fba4b1e7128b6bc33aba577c05fdccfa45fcac56ee714f02e9d8b43e32a0f2a", text)
        self.assertIn("# source: ", text)
        self.assertIn("Canopy_LacOS_Master_Execution_Directive_2026-11-28_Rev3.md", text)
        self.assertIn("# copied: ", text)

    def test_agents_md_cites_the_manifest_hash(self):
        agents = (REPO / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("1fba4b1e7128b6bc33aba577c05fdccfa45fcac56ee714f02e9d8b43e32a0f2a", agents)

    def test_tampered_copy_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs" / "authority").mkdir(parents=True)
            (root / "docs" / "authority" / "MANIFEST.sha256").write_text(
                "# source: x\n# copied: 2026-12-02\n" + "0" * 64
                + "  docs/authority/COPY.md\n", encoding="utf-8")
            (root / "docs" / "authority" / "COPY.md").write_text("tampered\n", encoding="utf-8")
            result = run(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("hash mismatch", result.stderr)


if __name__ == "__main__":
    unittest.main()
