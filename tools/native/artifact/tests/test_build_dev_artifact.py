"""Pure and pinned-source tests for the native dev-artifact builder.

Run with: PYTHONPATH=<worktree> python -m unittest discover -s tools/native/artifact/tests -v
No desktop, VM, network or repository mutation is performed.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.native.artifact import build_dev_artifact as bda
import baseline_common as bc  # importable after bda adds the native tools dir to sys.path

WORKTREE = Path(bda.__file__).resolve().parents[3]
import build_baseline as bb  # noqa: E402  (bda puts tools/native on sys.path)

LEGAL_PINS = {
    "LICENSE": "edaef632cbb643e4e7a221717a6c441a4c1a7c918e6e4d56debc3d8739b233f6",
    "LICENSE.GPL-3.0": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
    "NOTICE": "8561c8f0316bf54d4f5dc038bd82304bc9ee1005e2a5fb1d8fcf3d2842b24816",
    "SBOM.json": "9e0b0bcd6a4d47c2f9382787028f16ce13755d83aa4410ab2d7daea78f791d52",
}


class DevArtifactTests(unittest.TestCase):
    def test_pins_are_well_formed(self):
        self.assertTrue(bc.is_hex40(bda.SOURCE_COMMIT))
        self.assertTrue(bc.is_hex40(bda.BASELINE_COMMIT))
        for value in (bda.BINARY_SHA256, "4950fd793d067aa722a64ea8b09f0c1c65a55263b7f96c8fd418bf579e9f4a32"):
            self.assertEqual(bc.canonical_sha256(value), value)
        self.assertIn("NO_RELEASE", bda.SCOPE)
        self.assertIn("NO_MERGE", bda.SCOPE)

    def test_canonical_json_is_byte_stable_and_sorted(self):
        one = bda.canonical_json({"b": 1, "a": {"z": 2, "y": 3}})
        two = bda.canonical_json({"a": {"y": 3, "z": 2}, "b": 1})
        self.assertEqual(one, two)
        self.assertTrue(one.endswith(b"\n"))
        self.assertNotIn(b"\r", one)

    def test_doc_include_selector_is_fail_closed(self):
        self.assertTrue(bda.DOC_INCLUDE.match("docs/NATIVE_DEV_ARTIFACT.md"))
        self.assertTrue(bda.DOC_INCLUDE.match("docs/NATIVE_ROLLBACK.md"))
        self.assertFalse(bda.DOC_INCLUDE.match("docs/NOT_NATIVE_NOTES.md"))
        self.assertTrue("tools/native/build_baseline.py".startswith(bda.SOURCE_PREFIXES))

    def test_pinned_binary_and_manifest_agree_at_exact_commit(self):
        commit, tree = bda.resolve_commit(WORKTREE, bda.SOURCE_COMMIT)
        self.assertEqual(commit, bda.SOURCE_COMMIT)
        self.assertEqual(tree, "1b962fd2ab9f319409de895765d7b5c5f3261294")
        entries = bda.list_tree(WORKTREE, commit)
        paths = {item["path"]: item["oid"] for item in entries}
        self.assertIn(bda.BINARY_REL, paths)
        self.assertIn(bda.MANIFEST_REL, paths)
        oids = [paths[bda.BINARY_REL], paths[bda.MANIFEST_REL]]
        blobs = bda.hash_blobs(WORKTREE, oids, frozenset(oids))
        binary = blobs[paths[bda.BINARY_REL]][1]
        manifest = blobs[paths[bda.MANIFEST_REL]][1]
        self.assertEqual(len(binary), bda.BINARY_BYTES)
        self.assertEqual(bc.sha256_bytes(binary), bda.BINARY_SHA256)
        digest, claimed = bda.verify_binary(binary, manifest)
        self.assertEqual(digest, claimed)

    def test_verify_binary_rejects_tampered_bytes(self):
        entries = bda.list_tree(WORKTREE, bda.SOURCE_COMMIT)
        paths = {item["path"]: item["oid"] for item in entries}
        manifest_oid = paths[bda.MANIFEST_REL]
        manifest = bda.hash_blobs(WORKTREE, [manifest_oid], frozenset({manifest_oid}))[manifest_oid][1]
        with self.assertRaises(bda.ArtifactError):
            bda.verify_binary(b"tampered", manifest)
        with self.assertRaises(bda.ArtifactError):
            bda.verify_binary(b"\0" * bda.BINARY_BYTES, manifest)

    def test_stage_is_deterministic_and_inner_sums_exclude_self(self):
        source_id = {"schema": bda.SCHEMA_SOURCE_ID, "commit": bda.SOURCE_COMMIT,
                     "tree": "1b962fd2ab9f319409de895765d7b5c5f3261294",
                     "file_count": 1, "files": {"a.txt": "a" * 64}, "note": "test"}
        manifest = {"binary": {"sha256": "4950fd793d067aa722a64ea8b09f0c1c65a55263b7f96c8fd418bf579e9f4a32"}}
        doc = b"NO RELEASE\n# test document\n"
        selected = {"prototype/classic/a.txt": b"alpha\n"}
        legal = {name: WORKTREE.joinpath(name).read_bytes() for name in LEGAL_PINS}
        archive_shas = []
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("one", "two"):
                root = Path(tmp) / name / bda.STAGE_NAME
                bda.stage_bundle(root, doc, source_id, selected, list(selected), b"binary",
                                 manifest, legal)
                sums = bc.parse_sha256sums((root / "SHA256SUMS").read_text(encoding="utf-8"))
                self.assertNotIn("SHA256SUMS", sums)
                self.assertEqual(sorted(sums), ["ARTIFACT_ID.json", "LICENSE", "LICENSE.GPL-3.0",
                                                "NOTICE", "README.md", "SBOM.json",
                                                "SOURCE_ID.json", bda.BINARY_STAGE_REL,
                                                "source/prototype/classic/a.txt"])
                identity = json.loads((root / "ARTIFACT_ID.json").read_text(encoding="utf-8"))
                self.assertTrue(identity["scope"].startswith("DEVELOPMENT_ARTIFACT_ONLY"))
                self.assertEqual(identity["verdict"], "PASS")
                archive_shas.append(bc.write_deterministic_tarball(
                    root, Path(tmp) / (name + ".tar.gz")))
        self.assertEqual(archive_shas[0], archive_shas[1])

    def test_delivery_doc_contains_required_boundaries(self):
        text = (WORKTREE / bda.DOC_REL).read_text(encoding="utf-8")
        for token in ("NO RELEASE", "NO_RELEASE", "NO_MERGE", "NO_APPROVAL",
                      "## Install", "## Uninstall", "## Rollback to known-good",
                      "## Smoke checklist", bda.SOURCE_COMMIT, bda.BINARY_SHA256):
            self.assertIn(token, text, token)

    def test_verify_only_accepts_built_artifact(self):
        import tarfile
        out = bda.WORKTREE_DEFAULT / "scratch" / "native_dev_artifact"
        sums_path = out / "SHA256SUMS.txt"
        if not sums_path.is_file():
            self.skipTest("artifact not built yet")
        with tarfile.open(out / bda.ARCHIVE_NAME, "r:gz") as bundle:
            has_legal = set(LEGAL_PINS).issubset(set(bundle.getnames()))
        if not has_legal:
            with self.assertRaises(bda.ArtifactError):
                bda.verify_only(out)
            return
        manifest = bc.parse_sha256sums(sums_path.read_text(encoding="utf-8"))
        with self.assertRaises(bda.ArtifactError):
            bda.verify_only(out, "0" * 64)
        self.assertEqual(len(manifest), 1)
        result = bda.verify_only(out, manifest[bda.ARCHIVE_NAME])
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(result["sha256"], manifest[bda.ARCHIVE_NAME])
        self.assertEqual(result["embedded_binary_sha256"], bda.BINARY_SHA256)
        self.assertEqual(result["legal_docs"], LEGAL_PINS)


    def test_legal_pins_are_byte_exact_for_both_builders(self):
        for pins in (bb.LEGAL_FILES, bda.LEGAL_FILES):
            self.assertEqual(pins, LEGAL_PINS)
        for name, pin in LEGAL_PINS.items():
            self.assertEqual(bc.canonical_sha256(pin), pin)
            self.assertEqual(bc.sha256_file(WORKTREE / name), pin, name)

    def test_baseline_stage_carries_four_legal_docs_with_exact_digests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            approved = root / "source/prototype/classic/assets/approved"
            (approved / "icons").mkdir(parents=True)
            (approved / "wallpaper").mkdir(parents=True)
            (approved / "manifest.json").write_text("{}", encoding="utf-8")
            (approved / "wallpaper" / bc.WALLPAPER_NAME).write_bytes(b"wall\n")
            (approved / "wallpaper/canopy-wave-preview.png").write_bytes(b"wave\n")
            tools = root / "tools/templates"
            tools.mkdir(parents=True)
            (tools / "metadata.json.template").write_text(
                '{"version": "@PACKAGE_VERSION@"}', encoding="utf-8")
            for name in ("main.qml", "install.sh", "uninstall.sh", "verify.sh"):
                (tools / name).write_text("x\n", encoding="utf-8")
            binary = root / "binary"
            binary.write_bytes(b"binary\n")
            assets = {"tree_sha": "1" * 40, "icon_pins": {},
                      "wallpaper_sha256": "2" * 64}
            stage = bb._stage(root / "source", root / "tools", root / "out", binary,
                              "3" * 64, assets, [])
            sums = bc.parse_sha256sums((stage / "SHA256SUMS").read_text(encoding="utf-8"))
            for name, pin in LEGAL_PINS.items():
                self.assertEqual(sums.get(name), pin, name)
                self.assertEqual(bc.sha256_file(stage / name), pin, name)

    def test_baseline_stage_fails_closed_on_missing_legal_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legal_source = root / "legal"
            legal_source.mkdir()
            for name in LEGAL_PINS:
                (legal_source / name).write_bytes((WORKTREE / name).read_bytes())
            (legal_source / "NOTICE").unlink()
            with self.assertRaises(bb.BuildError):
                bb.stage_legal_docs(legal_source, root / "stage")

    def test_dev_artifact_fails_closed_on_missing_or_drifted_legal_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in LEGAL_PINS:
                (root / name).write_bytes((WORKTREE / name).read_bytes())
            (root / "NOTICE").unlink()
            with self.assertRaises(bda.ArtifactError):
                bda.collect_legal_docs(root)
            (root / "NOTICE").write_bytes((WORKTREE / "NOTICE").read_bytes())
            (root / "SBOM.json").write_bytes(b"drifted\n")
            with self.assertRaises(bda.ArtifactError):
                bda.collect_legal_docs(root)

    def test_dev_artifact_identity_records_byte_exact_legal_digests(self):
        source_id = {"schema": bda.SCHEMA_SOURCE_ID, "commit": bda.SOURCE_COMMIT,
                     "tree": "1b962fd2ab9f319409de895765d7b5c5f3261294",
                     "file_count": 1, "files": {"a.txt": "a" * 64}, "note": "test"}
        manifest = {"binary": {"sha256": "4950fd793d067aa722a64ea8b09f0c1c65a55263b7f96c8fd418bf579e9f4a32"}}
        legal = {name: (WORKTREE / name).read_bytes() for name in LEGAL_PINS}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / bda.STAGE_NAME
            bda.stage_bundle(root, b"NO RELEASE\n", source_id, {}, [], b"binary",
                             manifest, legal)
            identity = json.loads((root / "ARTIFACT_ID.json").read_text(encoding="utf-8"))
            self.assertEqual(identity["legal_docs"]["files"], LEGAL_PINS)
            sums = bc.parse_sha256sums((root / "SHA256SUMS").read_text(encoding="utf-8"))
            for name, pin in LEGAL_PINS.items():
                self.assertEqual(sums[name], pin)

    def test_dev_artifact_legal_check_rejects_tampered_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legal = bda.collect_legal_docs(WORKTREE)
            for name, data in legal.items():
                (root / name).write_bytes(data)
            sums = {name: bc.sha256_bytes(data) for name, data in legal.items()}
            self.assertEqual(bda.check_legal_docs(root, sums), LEGAL_PINS)
            (root / "LICENSE").write_bytes(b"tampered\n")
            with self.assertRaises(bda.ArtifactError):
                bda.check_legal_docs(root, sums)


    def test_fresh_dev_artifact_archive_contains_legal_docs_and_verifies(self):
        import tarfile
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "artifact"
            evidence = bda.build(WORKTREE, out, bda.SOURCE_COMMIT,
                                 WORKTREE / bda.DOC_REL)
            archive = out / bda.ARCHIVE_NAME
            with tarfile.open(archive, "r:gz") as bundle:
                names = set(bundle.getnames())
            for name in LEGAL_PINS:
                self.assertIn(name, names, name)
            verified = bda.verify_only(out, evidence["artifact"]["sha256"])
            self.assertEqual(verified["legal_docs"], LEGAL_PINS)
            self.assertEqual(evidence["legal_docs"]["files"], LEGAL_PINS)


if __name__ == "__main__":
    unittest.main()
