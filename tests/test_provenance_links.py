"""Regression tests for the permanent provenance link/hash gate."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

_MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "check_provenance_links.py"
_SPEC = importlib.util.spec_from_file_location("check_provenance_links", _MODULE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
provenance_gate = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(provenance_gate)

EXPECTED_NAMES, LINKED_DOCS, PROVENANCE_DOC, ROOT, check_all, check_links = (
    provenance_gate.EXPECTED_NAMES,
    provenance_gate.LINKED_DOCS,
    provenance_gate.PROVENANCE_DOC,
    provenance_gate.ROOT,
    provenance_gate.check_all,
    provenance_gate.check_links,
)
sha256_file = provenance_gate.sha256_file


class ProvenanceLinkGateTests(unittest.TestCase):
    def test_full_gate_passes_at_repo_root(self):
        result = check_all(ROOT)
        self.assertTrue(result["ok"], result["errors"])
        self.assertIn("MANIFEST_SHA256_PASS", result["checks"])
        self.assertIn("SOURCE_ZIP_SHA_CROSSCHECK_PASS", result["checks"])
        self.assertIn("LOCAL_MARKDOWN_LINKS_PASS", result["checks"])
        for name in EXPECTED_NAMES:
            self.assertIn(f"MASTER_{name.upper()}_PASS", result["checks"])

    def test_record_does_not_claim_recovered_original_or_rederivation(self):
        result = check_all(ROOT)
        self.assertIn("ABSENT_AND_NOT_PROVEN_LABELS_PASS", result["checks"])
        self.assertIn("NO_APPROVAL_OR_ABSENT_PATH_CLAIM_PASS", result["checks"])

    def test_missing_scratch_evidence_is_advisory_not_failure(self):
        result = check_all(ROOT)
        for line in result["advisories"]:
            self.assertTrue(line.startswith("SCRATCH_EVIDENCE_NOT_ON_DISK:"))
        self.assertTrue(result["ok"])

    def test_broken_local_link_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in LINKED_DOCS:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            (root / PROVENANCE_DOC).write_text("[missing](nope.md)\n", encoding="utf-8")
            errors, checks = [], []
            check_links(root, errors, checks)
            self.assertTrue(any("Broken local link" in item for item in errors))
            self.assertNotIn("LOCAL_MARKDOWN_LINKS_PASS", checks)

    def test_outside_repo_link_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, outside = Path(tmp) / "repo", Path(tmp) / "outside.md"
            outside.write_text("outside", encoding="utf-8")
            for relative in LINKED_DOCS:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            (root / PROVENANCE_DOC).write_text("[outside](../outside.md)\n", encoding="utf-8")
            errors, _ = [], []
            check_links(root, errors, [])
            self.assertTrue(any("Broken local link" in item for item in errors))

    def test_hash_helper_detects_changed_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.txt"
            path.write_bytes(b"provenance")
            first = sha256_file(path)
            path.write_bytes(b"provenance-modified")
            self.assertNotEqual(first, sha256_file(path))


if __name__ == "__main__":
    unittest.main()
