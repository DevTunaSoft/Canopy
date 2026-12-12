"""Deterministic shipped-archive gates for the #800 FOSS document rebuild.

SYNTHETIC: tar/JSON fixtures and on-disk byte verification only. No install,
VM, CI, approval, merge, release or visual claim is made here.
"""
from __future__ import annotations

import gzip
import io
import json
import shutil
import tarfile
import tempfile
import unittest
from pathlib import Path

from tools import check_foss_evidence as fos
from tools.native import repack_baseline_archive as ra
from tools.native import baseline_common as bc
from tools.native.artifact import build_dev_artifact as bda

ROOT = Path(__file__).resolve().parents[1]
LEGAL_PINS = {
    "LICENSE": "edaef632cbb643e4e7a221717a6c441a4c1a7c918e6e4d56debc3d8739b233f6",
    "LICENSE.GPL-3.0": "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
    "NOTICE": "8561c8f0316bf54d4f5dc038bd82304bc9ee1005e2a5fb1d8fcf3d2842b24816",
    "SBOM.json": "9e0b0bcd6a4d47c2f9382787028f16ce13755d83aa4410ab2d7daea78f791d52",
}
BUILD = ROOT / "scratch" / "native_build_baseline" / "build"
SHIPPED, SOURCE_SNAPSHOT, DEV_OUT = (
    BUILD / "dist" / ra.ARCHIVE_NAME,
    ROOT / "scratch" / "native_build_baseline" / "source_baseline.tar.gz",
    ROOT / "scratch" / "native_dev_artifact",
)
KPKG_SHA256 = "4ff33d0172a3dba30da2af12224e3d4692033b9e45d082fed0123d61deb27e17"
EXECUTABLE_MEMBERS = frozenset({
    "contents/bin/canopy-classic-spike",
    "install.sh",
    "uninstall.sh",
    "verify.sh",
})


def _member_modes(archive: Path) -> dict[str, int]:
    with tarfile.open(archive, "r:gz") as bundle:
        return {item.name: item.mode & 0o7777
                for item in bundle.getmembers() if item.isfile()}


def _old_shaped_copy(shipped: Path, destination: Path) -> Path:
    """Simulate the pre-#800 shipped package by removing the four documents."""
    return _old_shaped_copy_with_modes(shipped, destination)


def _old_shaped_copy_with_modes(shipped: Path, destination: Path) -> Path:
    """Old-shaped fixture whose tar members still carry the shipped exec bits."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        stage = Path(temporary) / "root"
        stage.mkdir()
        with tarfile.open(shipped, "r:gz") as bundle:
            bundle.extractall(stage, filter="data")
        for name in LEGAL_PINS:
            (stage / name).unlink(missing_ok=True)
        (stage / "SHA256SUMS").write_bytes(
            bc.make_sha256sums(stage, frozenset({"SHA256SUMS"})).encode("utf-8"))
        entries, seen_dirs = bc.collect_files(stage), set()
        for relative, _ in entries:
            parts = relative.split("/")
            for depth in range(1, len(parts)):
                seen_dirs.add("/".join(parts[:depth]))
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as archive:
            for directory in sorted(seen_dirs):
                archive.addfile(bc._dir_info(directory))
            for relative, source in entries:
                data = source.read_bytes()
                info = bc._tar_info(relative, data, relative in EXECUTABLE_MEMBERS)
                archive.addfile(info, io.BytesIO(data))
        with open(destination, "wb") as stream:
            with gzip.GzipFile(filename="", mode="wb", compresslevel=9,
                               mtime=0, fileobj=stream) as zipped:
                zipped.write(raw.getvalue())
    return destination


def _prepare_out(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name in ("configure.log", "compile.log"):
        shutil.copyfile(BUILD / name, out / name)


def _members(archive: Path) -> dict[str, bytes]:
    with tarfile.open(archive, "r:gz") as bundle:
        return {name: bundle.extractfile(name).read() for name in LEGAL_PINS}


class ShippedArchiveTests(unittest.TestCase):
    def test_legal_pins_match_repository_evidence_and_both_builders(self):
        self.assertEqual(set(fos.REQUIRED_FILES), set(LEGAL_PINS))
        for name, pin in LEGAL_PINS.items():
            self.assertEqual(bc.sha256_file(ROOT / name), pin, name)

    def test_repack_adds_four_byte_exact_documents_and_preserves_binary(self):
        with tempfile.TemporaryDirectory() as temporary:
            old = _old_shaped_copy(SHIPPED, Path(temporary) / "old.tar.gz")
            old_sha = bc.sha256_file(old)
            out = Path(temporary) / "out"
            _prepare_out(out)
            evidence = ra.repack(ROOT, old, out)
            result = evidence["result"]
            self.assertEqual(result["legal_files"], 4)
            self.assertEqual(result["inner_members"], 21)
            self.assertEqual(result["binary_sha256"], ra.LEGACY_BINARY_SHA256)
            self.assertEqual(result["verdict"], "PASS")
            self.assertEqual(evidence["verified"]["verdict"], "PASS")
            self.assertEqual(evidence["manifest"]["repack"]["source_archive_sha256"], old_sha)
            self.assertEqual(evidence["manifest"]["legal_docs"]["files"], LEGAL_PINS)
            self.assertIn(["legal_docs_four_exact", "PASS", "4 files"],
                          evidence["manifest"]["gates"])
            modes = _member_modes(out / "dist" / ra.ARCHIVE_NAME)
            self.assertEqual(
                {name for name, mode in modes.items() if mode & 0o111},
                set(EXECUTABLE_MEMBERS),
            )
            for name in sorted(EXECUTABLE_MEMBERS):
                self.assertEqual(modes.get(name), 0o755, name)
            for name in ("LICENSE", "SBOM.json", "SHA256SUMS"):
                self.assertEqual(modes.get(name), 0o644, name)
            for name, data in _members(out / "dist" / ra.ARCHIVE_NAME).items():
                self.assertEqual(bc.sha256_bytes(data), LEGAL_PINS[name], name)

    def test_repack_is_byte_identical_on_repeat(self):
        with tempfile.TemporaryDirectory() as temporary:
            old = _old_shaped_copy(SHIPPED, Path(temporary) / "old.tar.gz")
            shas = []
            for suffix in ("one", "two"):
                out = Path(temporary) / suffix
                _prepare_out(out)
                shas.append(ra.repack(ROOT, old, out)["result"]["archive_sha256"])
            self.assertEqual(shas[0], shas[1])
            self.assertEqual(bc.sha256_file(Path(temporary) / "one/dist" / ra.ARCHIVE_NAME),
                             bc.sha256_file(Path(temporary) / "two/dist" / ra.ARCHIVE_NAME))

    def test_verify_only_fails_closed_on_drift_and_wrong_pin(self):
        with tempfile.TemporaryDirectory() as temporary:
            old, out = (
                _old_shaped_copy(SHIPPED, Path(temporary) / "old.tar.gz"),
                Path(temporary) / "out",
            )
            _prepare_out(out)
            archive = ra.repack(ROOT, old, out)["archive"]
            self.assertEqual(ra.verify_only(archive, bc.sha256_file(archive))["verdict"], "PASS")
            with self.assertRaises(ra.RepackError):
                ra.verify_only(archive, "0" * 64)
            tampered = Path(temporary) / "tampered.tar.gz"
            with tempfile.TemporaryDirectory() as inner:
                root = Path(inner) / "root"
                root.mkdir()
                with tarfile.open(archive, "r:gz") as bundle:
                    bundle.extractall(root, filter="data")
                (root / "SBOM.json").write_bytes(b"drifted\n")
                (root / "SHA256SUMS").write_bytes(
                    bc.make_sha256sums(root, frozenset({"SHA256SUMS"})).encode("utf-8"))
                bc.write_deterministic_tarball(root, tampered)
            with self.assertRaises(ra.RepackError):
                ra.verify_only(tampered)

    def test_shipped_archives_pass_verify_only_and_carry_legal_docs(self):
        kpackage_sha = bc.parse_sha256sums(
            (BUILD / "SHA256SUMS").read_text(encoding="utf-8"))["dist/" + ra.ARCHIVE_NAME]
        self.assertEqual(kpackage_sha, KPKG_SHA256)
        self.assertEqual(bc.sha256_file(SHIPPED), KPKG_SHA256)
        verified = ra.verify_only(SHIPPED, kpackage_sha)
        self.assertEqual(verified["legal_docs"], LEGAL_PINS)
        self.assertEqual(verified["inner_members"], 21)
        self.assertEqual(verified["executable_members"], sorted(EXECUTABLE_MEMBERS))
        shipped_modes = _member_modes(SHIPPED)
        self.assertEqual(
            {name for name, mode in shipped_modes.items() if mode & 0o111},
            set(EXECUTABLE_MEMBERS),
        )
        for name in sorted(EXECUTABLE_MEMBERS):
            self.assertEqual(shipped_modes.get(name), 0o755, name)
        for name, data in _members(SHIPPED).items():
            self.assertEqual(bc.sha256_bytes(data), LEGAL_PINS[name], name)
        dev_sha = bc.parse_sha256sums(
            (DEV_OUT / "SHA256SUMS.txt").read_text(encoding="utf-8"))[bda.ARCHIVE_NAME]
        dev = bda.verify_only(DEV_OUT, dev_sha)
        self.assertEqual(dev["verdict"], "PASS")
        self.assertEqual(dev["legal_docs"], LEGAL_PINS)

    def test_source_snapshot_pin_is_untouched(self):
        self.assertEqual(bc.sha256_file(SOURCE_SNAPSHOT),
                         "70539d8e89d1cdcc8c6ca825ce2199bc43872c0dc5f1e439625d85545ef36a8c")
        self.assertEqual(SOURCE_SNAPSHOT.stat().st_size, 22116292)


if __name__ == "__main__":
    unittest.main()
