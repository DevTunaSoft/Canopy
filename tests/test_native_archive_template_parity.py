"""The committed KPackage scripts must byte-match the HEAD source templates.

Read-only gate over committed bytes: no guest, install, VM, approval, merge,
release or visual claim.  It closes QA-05 Gap 1 and Gap 4: the shipped
verify.sh predates the user-scope fix (#1387), so a bare invocation wrote
diagnostics at /.  A rebuild that forgets the template must fail CI.
"""
from __future__ import annotations

import io
import tarfile
import unittest
from pathlib import Path

from tools.native import baseline_common as bc
from tools.native import repack_baseline_archive as ra

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = (ROOT / "scratch" / "native_build_baseline" / "build" / "dist"
           / ra.ARCHIVE_NAME)
TEMPLATES = ROOT / "tools" / "native" / "templates"
SCRIPTS = ("install.sh", "uninstall.sh", "verify.sh")


def _archive_bytes() -> bytes:
    """Committed archive bytes; indirect so a RED probe can overlay old bytes."""
    return ARCHIVE.read_bytes()


def _packaged_scripts(raw: bytes) -> dict[str, bytes]:
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as bundle:
        return {name: bundle.extractfile(name).read() for name in SCRIPTS}


class ArchiveTemplateParityTests(unittest.TestCase):
    def test_shipped_scripts_byte_match_head_templates(self):
        packaged = _packaged_scripts(_archive_bytes())
        self.assertEqual(tuple(sorted(packaged)), tuple(sorted(SCRIPTS)))
        for name in SCRIPTS:
            with self.subTest(script=name):
                self.assertEqual(packaged[name], (TEMPLATES / name).read_bytes())

    def test_packaged_verify_sh_is_user_scope(self):
        verify = _packaged_scripts(_archive_bytes())["verify.sh"]
        self.assertIn(b'STATE="${1:-$HOME}"', verify)
        self.assertIn(b"# A bare invocation is user-scope", verify)
        self.assertNotIn(b'STATE="${1:-}"', verify)
        self.assertNotIn(b"# Usage: verify.sh <state-dir>", verify)

    def test_inner_sha256sums_cover_exact_template_bytes(self):
        with tarfile.open(fileobj=io.BytesIO(_archive_bytes()), mode="r:gz") as bundle:
            sums = bc.parse_sha256sums(
                bundle.extractfile("SHA256SUMS").read().decode("utf-8"))
            packaged = {name: bundle.extractfile(name).read() for name in SCRIPTS}
        for name in SCRIPTS:
            with self.subTest(script=name):
                self.assertEqual(sums[name], bc.sha256_bytes(packaged[name]))
                self.assertEqual(sums[name],
                                 bc.sha256_bytes((TEMPLATES / name).read_bytes()))

    def test_repack_declares_the_same_template_set(self):
        self.assertEqual(tuple(ra.SCRIPT_TEMPLATES), SCRIPTS)


if __name__ == "__main__":
    unittest.main()
