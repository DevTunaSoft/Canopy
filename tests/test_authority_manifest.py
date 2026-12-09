"""The in-repo Rev3 directive copy must match docs/authority/MANIFEST.sha256."""
import sys
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 0.72 s, the median child
# 0.69 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

REPO = Path(__file__).resolve().parents[1]
CHECK, MANIFEST, AUTHORITY, PROVENANCE = (
    REPO / "tools" / "check_authority_manifest.py",
    REPO / "docs" / "authority" / "MANIFEST.sha256",
    "docs/authority/MASTER_EXECUTION_DIRECTIVE_2026-11-28_Rev3.md",
    "Downloads/Canopy_LacOS_Master_Execution_Directive_2026-11-28_Rev3.md",
)


def run(root):
    return run_required(
        [sys.executable, str(CHECK), "--root", str(root)],
        CHILD_TIMEOUT_SECONDS, label="check_authority_manifest --root",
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
