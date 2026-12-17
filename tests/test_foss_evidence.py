# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright 2026 Canopy contributors
"""Deterministic regressions for the draft FOSS evidence foundation check.

SYNTHETIC: only in-memory and temporary-directory copies of repository bytes;
no build, VM, network, runtime resource or visual claim is made here.
"""
from __future__ import annotations

import contextlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tools import check_foss_evidence as fos


ROOT = Path(__file__).resolve().parents[1]


@contextlib.contextmanager
def _copied():
    """A temp root holding working copies of every required evidence file."""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for relative in fos.REQUIRED_FILES:
            shutil.copyfile(ROOT / relative, root / relative)
        yield root


class FossEvidenceTests(unittest.TestCase):
    def test_repository_evidence_passes_the_foundation_check(self):
        self.assertEqual(fos.validate(ROOT), [])

    def test_all_required_files_are_present_and_nonempty(self):
        for relative in fos.REQUIRED_FILES:
            with self.subTest(path=relative):
                path = ROOT / relative
                self.assertTrue(path.is_file(), relative)
                self.assertTrue(path.read_bytes().strip(), relative)

    def test_missing_files_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            issues = fos.validate(Path(temp))
        for relative in fos.REQUIRED_FILES:
            self.assertTrue(
                any(relative in issue for issue in issues), relative
            )

    def test_substituted_license_text_fails(self):
        with _copied() as root:
            (root / "LICENSE").write_bytes(b"not the GNU GPL-2.0 text\n")
            issues = fos.validate(root)
        self.assertTrue(any("SHA-256 mismatch for LICENSE" in i for i in issues), issues)

    def test_unverified_license_cannot_be_asserted_as_fact(self):
        with _copied() as root:
            sbom = json.loads((root / "SBOM.json").read_text(encoding="utf-8"))
            for component in sbom["components"]:
                if component["name"] == "Qt (qmake6, Qt6Core, Qt6Quick)":
                    component["license"]["id"] = "LGPL-3.0-only"
                    component["license"]["status"] = "ASSUMED"
            (root / "SBOM.json").write_text(
                json.dumps(sbom, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            issues = fos.validate(root)
        self.assertTrue(
            any("unverified license asserted as fact: Qt" in i for i in issues), issues
        )

    def test_stale_base_pin_fails(self):
        with _copied() as root:
            sbom = json.loads((root / "SBOM.json").read_text(encoding="utf-8"))
            sbom["generated_for"]["base_commit"] = "0" * 40
            (root / "SBOM.json").write_text(
                json.dumps(sbom, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            issues = fos.validate(root)
        self.assertTrue(any("pinned to the reviewed base commit" in i for i in issues), issues)

    def test_stale_base_against_the_tree_fails_and_an_accepted_base_passes(self):
        # The committed SBOM names a commit 1,871 behind this tree.  Comparing
        # it with the tree (not with a constant in the tool) is what makes the
        # step able to fail; a dated acceptance is the only way it stays green.
        with _copied() as root:
            head = "1" * 40
            issues = fos.validate(root, head_commit=head, today="2026-12-06")
            self.assertTrue(
                any(fos.EXPECTED_BASE_COMMIT in issue and head in issue
                    for issue in issues), issues)
            (root / fos.ACCEPTED_BASES_FILE).write_text(json.dumps({
                "accepted_bases": [{
                    "base_commit": fos.EXPECTED_BASE_COMMIT,
                    "accepted_by": "owner", "reason": "no generator exists",
                    "expires_on": "2027-03-06"}]}), encoding="utf-8")
            self.assertEqual(
                fos.validate(root, head_commit=head, today="2026-12-06"), [])
            for day, tree in (("2027-03-07", head), ("2026-12-06", "unavailable")):
                self.assertNotEqual(
                    fos.validate(root, head_commit=tree, today=day), [])

    def test_the_foundation_step_binds_the_check_to_the_tree(self):
        # Without the flag the checker cannot see the tree, so the step's argv
        # is part of the fix: deleting it would restore the hollow pass.
        from tools import check_foundation as cf
        step = next(s for s in cf.foundation_steps(ROOT)
                    if s.name == "foss-evidence")
        self.assertIn("--head-commit", step.argv)
        self.assertRegex(step.argv[-1], r"^[0-9a-f]{40}$")

    def test_scope_audit_matches_the_shipped_archive_foss_contents(self):
        # The scope audit once claimed the shipped KPackage had no FOSS docs.
        # The tracked archive is the source of truth; the doc must agree with it.
        import hashlib
        import tarfile

        audit = (ROOT / "docs" / "certified-scope-audit-20261211.md").read_bytes().decode("utf-8")
        archive = (ROOT / "scratch" / "native_build_baseline" / "build" / "dist" /
                   "org.kde.plasma.canopyclassic-0.1.0-dev-baseline.tar.gz")
        with tarfile.open(archive, "r:gz") as bundle:
            names = {Path(m.name).name for m in bundle.getmembers()}
            sums = bundle.extractfile("SHA256SUMS").read().decode("utf-8")
        required = {"LICENSE", "LICENSE.GPL-3.0", "NOTICE", "SBOM.json", "SHA256SUMS"}
        self.assertTrue(required <= names, sorted(required - names))
        self.assertIn(hashlib.sha256(archive.read_bytes()).hexdigest(), audit)
        self.assertIn("%d-member inner `SHA256SUMS`" % len(sums.splitlines()), audit)
        for stale in ("carries no licence text/NOTICE/SBOM",
                      "carries no licence text, NOTICE or SBOM"):
            self.assertNotIn(stale, audit)

    def test_cli_is_dependency_free(self):
        source = (ROOT / "tools" / "check_foss_evidence.py").read_text(encoding="utf-8")
        self.assertIn("import hashlib", source)
        self.assertNotIn("subprocess", source)
        self.assertNotIn("requests", source)


if __name__ == "__main__":
    unittest.main()
