"""Contract tests for the Shell Pack installer (the I/O half).

The loader tests prove the decisions; these prove that the caller performs
them without ever showing a partial install, without losing the ability to
roll back, and without deciding trust for itself.
"""

from __future__ import annotations

import ast
import errno
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from canopy_features.shellpack import RefusalReason
from canopy_features.shellpack import installer as installer_module
from canopy_features.shellpack.installer import (
    InstallFailure,
    InstallRequest,
    JournalState,
    Outcome,
    ProvenanceDecision,
    install,
    read_journal,
    rollback,
)

ROOT = Path(__file__).resolve().parents[1]
INSTALLER_SOURCE = ROOT / "canopy_features" / "shellpack" / "installer.py"

QML = b"import QtQuick 2.15\nItem {}\n"
CARD = b"import QtQuick\nRectangle {}\n"
PACK_ID = "org.example.shell.demo"
VERSION = "1.0.0"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class InstallerTestCase(unittest.TestCase):
    """Shared fixture: a pack tree, an empty pool and real temporary files."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory(prefix="shellpack-")
        self.addCleanup(self._temporary.cleanup)
        self.base = Path(self._temporary.name)
        self.pack = self.base / "pack"
        self.pool = self.base / "pool"
        self.pack.mkdir()
        self.pool.mkdir()
        self.files = {"ui/Main.qml": QML, "ui/widgets/Card.qml": CARD}
        self.modes = {path: "0644" for path in self.files}

    # -- fixture builders ------------------------------------------------

    def write_pack(self) -> None:
        for relative, data in self.files.items():
            target = self.pack / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    def manifest_document(
        self,
        *,
        pack_id: str = PACK_ID,
        version: str = VERSION,
        trust: str = "third-party",
        api_minimum: int = 1,
        digests: dict | None = None,
    ) -> dict:
        digests = digests or {}
        return {
            "id": pack_id,
            "version": version,
            "api_minimum": api_minimum,
            "trust": trust,
            "files": [
                {
                    "path": relative,
                    "sha256": digests.get(relative, digest(data)),
                    "mode": self.modes[relative],
                }
                for relative, data in self.files.items()
            ],
        }

    def request(
        self,
        *,
        document: dict | None = None,
        pack_root: Path | None = None,
        install_root: Path | None = None,
        provenance: ProvenanceDecision = ProvenanceDecision.THIRD_PARTY,
        host_api_max: int = 2,
        staging_root: Path | None = None,
    ) -> InstallRequest:
        if document is None:
            document = self.manifest_document()
        if install_root is None:
            install_root = self.pool / PACK_ID / VERSION
        return InstallRequest(
            manifest_bytes=json.dumps(document),
            pack_root=(pack_root or self.pack).as_posix(),
            install_root=install_root.as_posix(),
            host_api_max=host_api_max,
            provenance=provenance,
            staging_root=staging_root.as_posix() if staging_root else None,
        )

    def target(self) -> Path:
        return self.pool / PACK_ID / VERSION

    def journal(self) -> Path:
        return Path(str(self.target()) + ".journal")

    def assertRefused(self, result, failure: InstallFailure) -> None:
        self.assertFalse(result.ok, result.message)
        self.assertIs(result.failure, failure, result.message)
        self.assertIs(result.outcome, Outcome.REFUSED)
        self.assertTrue(result.message)
        self.assertLessEqual(len(result.message), 160)
        self.assertNotIn("\n", result.message)

    def assertNoInstallArtifacts(self) -> None:
        self.assertFalse(self.target().exists(), "install root must not exist")
        self.assertFalse(Path(str(self.target()) + ".staging").exists())
        self.assertFalse(self.journal().exists())

    def assertInstalledTree(self) -> None:
        for relative, data in self.files.items():
            installed = self.target() / relative
            self.assertTrue(installed.is_file(), relative)
            self.assertEqual(installed.read_bytes(), data)

    # -- happy path ------------------------------------------------------

    def test_install_writes_declared_files_and_leaves_no_staging(self):
        self.write_pack()
        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.INSTALLED)
        self.assertEqual(result.pack_id, PACK_ID)
        self.assertEqual(result.applied, ("ui/Main.qml", "ui/widgets/Card.qml"))
        self.assertInstalledTree()
        self.assertFalse(Path(str(self.target()) + ".staging").exists())
        self.assertTrue(self.journal().is_file())
        self.assertEqual(read_journal(str(self.journal())).state, JournalState.COMMITTED)

    def test_journal_has_the_documented_bounded_shape(self):
        self.write_pack()
        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        document = json.loads(self.journal().read_text(encoding="utf-8"))
        self.assertEqual(
            set(document),
            {
                "journal_version",
                "pack_id",
                "version",
                "install_root",
                "staging_root",
                "pack_root",
                "journal_path",
                "state",
                "seq",
                "mode_enforced",
                "applied",
                "pending",
                "pending_kind",
                "manifest",
            },
        )
        self.assertEqual(document["journal_version"], 1)
        self.assertEqual(document["state"], "committed")
        self.assertEqual(document["applied"], ["ui/Main.qml", "ui/widgets/Card.qml"])
        self.assertIsNone(document["pending"])
        self.assertEqual(document["manifest"]["id"], PACK_ID)
        self.assertEqual(document["manifest"]["files"][0]["mode"], "0644")
        self.assertLessEqual(self.journal().stat().st_size, installer_module.MAX_JOURNAL_BYTES)

    def test_second_install_of_the_same_pack_is_a_no_op(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        again = install(self.request())
        self.assertTrue(again.ok, again.message)
        self.assertIs(again.outcome, Outcome.ALREADY_INSTALLED)

    def test_journal_bytes_are_deterministic_for_the_same_inputs(self):
        self.write_pack()
        first = install(self.request())
        self.assertTrue(first.ok, first.message)
        before = self.journal().read_bytes()
        self.assertTrue(rollback(self.request()).ok)
        second = install(self.request())
        self.assertTrue(second.ok, second.message)
        self.assertEqual(self.journal().read_bytes(), before)

    # -- trust is the caller's decision ----------------------------------

    def test_install_refuses_executable_qml_from_third_party_provenance(self):
        self.modes["ui/Main.qml"] = "0755"
        self.write_pack()
        result = install(self.request())
        self.assertRefused(result, InstallFailure.EXECUTABLE_QML_UNVERIFIED)
        self.assertNoInstallArtifacts()

    def test_install_refuses_first_party_claim_without_first_party_provenance(self):
        self.write_pack()
        document = self.manifest_document(trust="first-party")
        result = install(self.request(document=document))
        self.assertRefused(
            result, InstallFailure.PROVENANCE_CONTRADICTS_DECLARATION
        )
        self.assertNoInstallArtifacts()

    def test_install_refuses_unverified_provenance_for_a_first_party_claim(self):
        self.write_pack()
        document = self.manifest_document(trust="first-party")
        result = install(
            self.request(document=document, provenance=ProvenanceDecision.UNVERIFIED)
        )
        self.assertRefused(
            result, InstallFailure.PROVENANCE_CONTRADICTS_DECLARATION
        )

    def test_install_accepts_first_party_executable_qml_when_the_caller_says_so(self):
        self.modes["ui/Main.qml"] = "0755"
        self.write_pack()
        document = self.manifest_document(trust="first-party")
        result = install(
            self.request(document=document, provenance=ProvenanceDecision.FIRST_PARTY)
        )
        self.assertTrue(result.ok, result.message)
        self.assertInstalledTree()
        if os.name != "nt":
            mode = (self.target() / "ui/Main.qml").stat().st_mode & 0o777
            self.assertEqual(mode, 0o755)

    def test_install_refuses_a_provenance_value_it_did_not_receive(self):
        self.write_pack()
        result = install(self.request(provenance="first-party"))
        self.assertRefused(result, InstallFailure.PROVENANCE_INVALID)
        self.assertNoInstallArtifacts()

    # -- staged bytes and the manifest -----------------------------------

    def test_pack_byte_that_differs_from_the_manifest_is_refused(self):
        self.write_pack()
        document = self.manifest_document(digests={"ui/Main.qml": digest(QML)})
        (self.pack / "ui/Main.qml").write_bytes(b"import QtQuick 2.15\nItem { }\n")
        result = install(self.request(document=document))
        self.assertRefused(result, InstallFailure.LOADER_REFUSED)
        self.assertIs(result.reason, RefusalReason.DIGEST_MISMATCH)
        self.assertNoInstallArtifacts()

    def test_staged_byte_that_differs_from_the_manifest_is_refused(self):
        self.write_pack()
        real_copy = installer_module._copy_to_staging

        def corrupting_copy(source, destination, expected_sha256, mode):
            real_copy(source, destination, expected_sha256, mode)
            handle = open(destination, "r+b")
            try:
                first = handle.read(1)
                handle.seek(0)
                handle.write(bytes([first[0] ^ 0x01]))
            finally:
                handle.close()

        with mock.patch.object(
            installer_module, "_copy_to_staging", corrupting_copy
        ):
            result = install(self.request())
        self.assertRefused(result, InstallFailure.STAGED_VERIFY_FAILED)
        self.assertIs(result.reason, RefusalReason.INSTALL_VERIFY_DIGEST)
        self.assertNoInstallArtifacts()

    # -- interruption and resume -----------------------------------------

    def test_interrupted_install_is_resumed_from_its_journal(self):
        self.write_pack()
        real_copy = installer_module._copy_to_staging
        seen = {"calls": 0}

        def dying_copy(source, destination, expected_sha256, mode):
            seen["calls"] += 1
            if seen["calls"] == 2:
                raise KeyboardInterrupt("power cut")
            real_copy(source, destination, expected_sha256, mode)

        with mock.patch.object(installer_module, "_copy_to_staging", dying_copy):
            with self.assertRaises(KeyboardInterrupt):
                install(self.request())

        self.assertFalse(self.target().exists(), "no partial install may appear")
        journal = read_journal(str(self.journal()))
        self.assertIsNotNone(journal)
        assert journal is not None  # narrowing for the type checker
        self.assertIs(journal.state, JournalState.STAGING)
        self.assertEqual(journal.applied, ("ui/Main.qml",))
        self.assertTrue(Path(str(self.target()) + ".staging").is_dir())

        resumed = install(self.request())
        self.assertTrue(resumed.ok, resumed.message)
        self.assertIs(resumed.outcome, Outcome.INSTALLED)
        self.assertInstalledTree()
        self.assertFalse(Path(str(self.target()) + ".staging").exists())

    def test_resume_sweeps_a_scratch_file_left_by_the_crash(self):
        self.write_pack()
        real_copy = installer_module._copy_to_staging
        seen = {"calls": 0}

        def dying_copy(source, destination, expected_sha256, mode):
            seen["calls"] += 1
            if seen["calls"] == 2:
                Path(destination + ".partial").write_bytes(b"half a file")
                raise KeyboardInterrupt("power cut")
            real_copy(source, destination, expected_sha256, mode)

        with mock.patch.object(installer_module, "_copy_to_staging", dying_copy):
            with self.assertRaises(KeyboardInterrupt):
                install(self.request())
        self.assertTrue(list(self.base.rglob("*.partial")))

        self.assertTrue(install(self.request()).ok)
        self.assertEqual(list(self.base.rglob("*.partial")), [])
        self.assertInstalledTree()

    def test_a_failed_copy_never_publishes_a_partial_tree(self):
        self.write_pack()
        real_copy = installer_module._copy_to_staging
        observed = {"root_visible": 0, "calls": 0}

        def failing_copy(source, destination, expected_sha256, mode):
            observed["calls"] += 1
            if self.target().exists():
                observed["root_visible"] += 1
            if observed["calls"] == 2:
                raise OSError(errno.EIO, "disk went away")
            real_copy(source, destination, expected_sha256, mode)

        with mock.patch.object(installer_module, "_copy_to_staging", failing_copy):
            result = install(self.request())
        self.assertRefused(result, InstallFailure.IO_ERROR)
        self.assertEqual(observed["root_visible"], 0)
        self.assertNoInstallArtifacts()

    def test_journal_names_each_mutation_before_it_happens(self):
        self.write_pack()
        real_mkdir = installer_module._make_directory

        def dying_mkdir(path, mode):
            if path.endswith("/ui/widgets"):
                raise KeyboardInterrupt("power cut")
            real_mkdir(path, mode)

        with mock.patch.object(installer_module, "_make_directory", dying_mkdir):
            with self.assertRaises(KeyboardInterrupt):
                install(self.request())

        journal = read_journal(str(self.journal()))
        self.assertIsNotNone(journal)
        assert journal is not None  # narrowing for the type checker
        self.assertIs(journal.state, JournalState.STAGING)
        self.assertEqual(journal.pending, "ui/widgets")
        self.assertEqual(journal.pending_kind, "directory")
        self.assertFalse((Path(str(self.target()) + ".staging/ui/widgets").exists()))

    def test_journal_path_that_is_a_symlink_is_refused(self):
        self.write_pack()
        elsewhere = self.base / "elsewhere.json"
        elsewhere.write_bytes(b"{}")
        journal_path = Path(str(self.target()) + ".journal")
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(elsewhere, journal_path)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available to this user")
        result = install(self.request())
        self.assertRefused(result, InstallFailure.SYMLINK_REFUSED)
        self.assertEqual(elsewhere.read_bytes(), b"{}")
        self.assertFalse(self.target().exists())

    def test_a_crash_between_rename_and_journal_write_is_recovered(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        document = json.loads(self.journal().read_text(encoding="utf-8"))
        document["state"] = "commit"
        self.journal().write_text(json.dumps(document), encoding="utf-8")

        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.RECOVERED)
        self.assertInstalledTree()
        self.assertEqual(read_journal(str(self.journal())).state, JournalState.COMMITTED)

    def test_recovery_refuses_a_tree_that_changed_in_that_window(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        document = json.loads(self.journal().read_text(encoding="utf-8"))
        document["state"] = "commit"
        self.journal().write_text(json.dumps(document), encoding="utf-8")
        (self.target() / "ui/Main.qml").write_bytes(b"someone else was here\n")

        result = install(self.request())
        self.assertRefused(result, InstallFailure.INSTALLED_TREE_MODIFIED)
        self.assertEqual(
            (self.target() / "ui/Main.qml").read_bytes(),
            b"someone else was here\n",
        )

    def test_commit_journal_with_a_verified_staging_tree_is_published(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        staging = Path(str(self.target()) + ".staging")
        os.rename(self.target(), staging)
        document = json.loads(self.journal().read_text(encoding="utf-8"))
        document["state"] = "commit"
        self.journal().write_text(json.dumps(document), encoding="utf-8")

        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.RESUMED)
        self.assertInstalledTree()
        self.assertFalse(staging.exists())

    def test_install_settles_a_half_finished_removal_before_installing(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        document = json.loads(self.journal().read_text(encoding="utf-8"))
        document["state"] = "removing"
        self.journal().write_text(json.dumps(document), encoding="utf-8")

        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.INSTALLED)
        self.assertInstalledTree()
        self.assertEqual(read_journal(str(self.journal())).state, JournalState.COMMITTED)

    # -- journal identity ------------------------------------------------

    def _tamper(self, mutate) -> None:
        document = json.loads(self.journal().read_text(encoding="utf-8"))
        mutate(document)
        self.journal().write_text(json.dumps(document), encoding="utf-8")

    def test_journal_from_another_pack_version_is_refused(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)

        def bump(document):
            document["version"] = "2.0.0"
            document["manifest"]["version"] = "2.0.0"

        self._tamper(bump)
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.JOURNAL_FOREIGN_PACK)
        self.assertInstalledTree()

    def test_journal_from_another_pack_id_is_refused(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)

        def rename(document):
            document["pack_id"] = "org.example.shell.other"
            document["manifest"]["id"] = "org.example.shell.other"

        self._tamper(rename)
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.JOURNAL_FOREIGN_PACK)
        self.assertInstalledTree()

    def test_journal_written_against_another_manifest_is_refused(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)

        def swap_digest(document):
            document["manifest"]["files"][0]["sha256"] = digest(b"something else")

        self._tamper(swap_digest)
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.JOURNAL_MANIFEST_MISMATCH)
        self.assertInstalledTree()

    def test_journal_that_claims_another_location_is_refused(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        self._tamper(lambda document: document.__setitem__("journal_path", "/elsewhere"))
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.JOURNAL_MALFORMED)

    def test_journal_recording_an_uncontained_path_is_refused(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        self._tamper(lambda document: document.__setitem__("applied", ["../escape"]))
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.JOURNAL_MALFORMED)
        self.assertInstalledTree()

    def test_oversized_journal_is_refused_without_reading_it_all(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        self.journal().write_bytes(b"{" + b" " * (installer_module.MAX_JOURNAL_BYTES + 8))
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.JOURNAL_TOO_LARGE)
        self.assertInstalledTree()

    def test_journal_replacement_is_atomic_when_the_swap_fails(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        before = self.journal().read_bytes()
        with mock.patch.object(
            installer_module, "_replace_path", side_effect=OSError(errno.EIO, "boom")
        ):
            result = rollback(self.request())
        self.assertFalse(result.ok)
        self.assertEqual(self.journal().read_bytes(), before)
        self.assertInstalledTree()
        self.assertEqual(read_journal(str(self.journal())).state, JournalState.COMMITTED)

    # -- rollback --------------------------------------------------------

    def test_rollback_removes_the_installed_tree_and_marks_the_journal(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        result = rollback(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.ROLLED_BACK)
        self.assertFalse(self.target().exists())
        self.assertEqual(read_journal(str(self.journal())).state, JournalState.REMOVED)

    def test_rollback_refuses_a_file_modified_after_install(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        (self.target() / "ui/Main.qml").write_bytes(b"edited by the user\n")
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.LOADER_REFUSED)
        self.assertIs(result.reason, RefusalReason.ROLLBACK_MODIFIED_FILE)
        self.assertEqual(
            (self.target() / "ui/Main.qml").read_bytes(), b"edited by the user\n"
        )
        self.assertTrue((self.target() / "ui/widgets/Card.qml").is_file())
        self.assertEqual(read_journal(str(self.journal())).state, JournalState.COMMITTED)

    def test_rollback_refuses_a_path_the_manifest_does_not_own(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        self._tamper(
            lambda document: document["applied"].append("notes.txt")
        )
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.LOADER_REFUSED)
        self.assertIs(result.reason, RefusalReason.ROLLBACK_UNOWNED_PATH)
        self.assertInstalledTree()

    def test_rollback_keeps_a_foreign_file_inside_an_owned_directory(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        foreign = self.target() / "ui/extra.txt"
        foreign.write_bytes(b"mine")
        result = rollback(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertEqual(foreign.read_bytes(), b"mine")
        self.assertTrue(any("ui" in item for item in result.kept), result.kept)
        self.assertFalse((self.target() / "ui/Main.qml").exists())

    def test_rollback_without_a_journal_is_refused(self):
        self.write_pack()
        result = rollback(self.request())
        self.assertRefused(result, InstallFailure.JOURNAL_MISSING)

    def test_rollback_after_a_completed_rollback_is_a_no_op(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        self.assertTrue(rollback(self.request()).ok)
        again = rollback(self.request())
        self.assertTrue(again.ok, again.message)
        self.assertIs(again.outcome, Outcome.NOTHING_TO_DO)

    def test_rollback_of_an_interrupted_install_only_discards_staging(self):
        self.write_pack()
        real_copy = installer_module._copy_to_staging
        seen = {"calls": 0}

        def dying_copy(source, destination, expected_sha256, mode):
            seen["calls"] += 1
            if seen["calls"] == 2:
                raise KeyboardInterrupt("power cut")
            real_copy(source, destination, expected_sha256, mode)

        with mock.patch.object(installer_module, "_copy_to_staging", dying_copy):
            with self.assertRaises(KeyboardInterrupt):
                install(self.request())
        result = rollback(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.STAGING_DISCARDED)
        self.assertFalse(Path(str(self.target()) + ".staging").exists())
        self.assertFalse(self.target().exists())

    def test_host_api_below_the_manifest_minimum_is_refused(self):
        self.write_pack()
        result = install(self.request(host_api_max=0))
        self.assertRefused(result, InstallFailure.LOADER_REFUSED)
        self.assertIs(result.reason, RefusalReason.HOST_API_INVALID)
        self.assertNoInstallArtifacts()

    def test_capability_claiming_manifest_field_is_refused_by_the_loader(self):
        self.write_pack()
        document = self.manifest_document()
        document["permissions"] = ["network"]
        result = install(self.request(document=document))
        self.assertRefused(result, InstallFailure.LOADER_REFUSED)
        self.assertIs(result.reason, RefusalReason.CAPABILITY_FIELD_CLAIM)
        self.assertNoInstallArtifacts()

    @unittest.skipIf(os.name == "nt", "POSIX permission bits only")
    def test_unwritable_parent_directory_is_refused(self):
        self.write_pack()
        lockable = self.base / "locked"
        lockable.mkdir()
        os.chmod(lockable, 0o500)
        self.addCleanup(os.chmod, lockable, 0o700)
        result = install(self.request(install_root=lockable / "pack"))
        self.assertRefused(result, InstallFailure.TARGET_NOT_WRITABLE)
        self.assertEqual(list(lockable.iterdir()), [])

    # -- filesystem refusals ---------------------------------------------

    def test_read_only_target_is_refused_before_anything_is_written(self):
        self.write_pack()

        def refuse(path, *, create):
            raise PermissionError(errno.EACCES, "read-only")

        with mock.patch.object(installer_module, "_open_write", refuse):
            result = install(self.request())
        self.assertRefused(result, InstallFailure.TARGET_NOT_WRITABLE)
        self.assertNoInstallArtifacts()

    def test_rename_across_filesystems_is_refused_without_a_corrupt_tree(self):
        self.write_pack()

        def cross_device(source, destination):
            raise OSError(errno.EXDEV, "different filesystem")

        with mock.patch.object(installer_module, "_rename_path", cross_device):
            result = install(self.request())
        self.assertRefused(result, InstallFailure.RENAME_CROSS_FILESYSTEM)
        self.assertNoInstallArtifacts()

    def test_staging_on_a_foreign_filesystem_is_refused_before_staging(self):
        self.write_pack()
        devices = {"calls": 0}

        def device(path):
            devices["calls"] += 1
            return 7 if devices["calls"] == 1 else 9

        with mock.patch.object(installer_module, "_device_of", device):
            result = install(self.request())
        self.assertRefused(result, InstallFailure.STAGING_FOREIGN_FILESYSTEM)
        self.assertNoInstallArtifacts()

    def test_existing_install_root_is_refused_and_left_untouched(self):
        self.write_pack()
        self.target().mkdir(parents=True)
        marker = self.target() / "keep.txt"
        marker.write_bytes(b"existing")
        result = install(self.request())
        self.assertRefused(result, InstallFailure.TARGET_EXISTS)
        self.assertEqual(marker.read_bytes(), b"existing")

    def test_install_root_under_a_file_component_is_refused(self):
        self.write_pack()
        blocker = self.pool / "blocker"
        blocker.write_bytes(b"not a directory")
        request = self.request(install_root=blocker / "pack")
        result = install(request)
        self.assertRefused(result, InstallFailure.TARGET_NOT_DIRECTORY)
        self.assertEqual(blocker.read_bytes(), b"not a directory")

    def test_symlink_inside_the_pack_is_refused(self):
        self.write_pack()
        link = self.pack / "ui/link.qml"
        try:
            os.symlink(self.pack / "ui/Main.qml", link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available to this user")
        result = install(self.request())
        self.assertRefused(result, InstallFailure.LOADER_REFUSED)
        self.assertIs(result.reason, RefusalReason.PACK_SYMLINK)
        self.assertNoInstallArtifacts()

    def test_symlinked_install_path_is_refused_not_followed(self):
        self.write_pack()
        outside = self.base / "outside"
        outside.mkdir()
        link = self.pool / "link"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available to this user")
        result = install(self.request(install_root=link / PACK_ID / VERSION))
        self.assertRefused(result, InstallFailure.SYMLINK_REFUSED)
        self.assertEqual(list(outside.iterdir()), [])

    def test_unusable_request_is_refused(self):
        self.assertRefused(
            install(None), InstallFailure.REQUEST_INVALID
        )
        self.write_pack()
        result = install(
            InstallRequest(
                manifest_bytes=json.dumps(self.manifest_document()),
                pack_root="relative/pack",
                install_root=self.target().as_posix(),
                host_api_max=2,
                provenance=ProvenanceDecision.THIRD_PARTY,
            )
        )
        self.assertRefused(result, InstallFailure.REQUEST_INVALID)

    def test_staging_and_journal_may_not_live_inside_the_install_root(self):
        self.write_pack()
        result = install(
            self.request(staging_root=self.target() / "scratch")
        )
        self.assertRefused(result, InstallFailure.REQUEST_INVALID)

    def test_journal_is_not_written_inside_the_pack(self):
        self.write_pack()
        request = InstallRequest(
            manifest_bytes=json.dumps(self.manifest_document()),
            pack_root=self.pack.as_posix(),
            install_root=self.target().as_posix(),
            host_api_max=2,
            provenance=ProvenanceDecision.THIRD_PARTY,
            journal_path=(self.pack / "journal.json").as_posix(),
        )
        result = install(request)
        self.assertRefused(result, InstallFailure.REQUEST_INVALID)

    def test_rollback_is_not_gated_by_the_host_api_version(self):
        self.write_pack()
        document = self.manifest_document(api_minimum=2)
        self.assertTrue(install(self.request(document=document, host_api_max=2)).ok)
        result = install(
            self.request(document=document, host_api_max=1)
        )
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.ALREADY_INSTALLED)
        self.assertIs(result.failure, None)
        self.assertTrue((self.target() / "ui/Main.qml").is_file())

        removed = rollback(self.request(document=document, host_api_max=1))
        self.assertTrue(removed.ok, removed.message)
        self.assertFalse(self.target().exists())

    def test_interrupted_install_for_a_newer_api_still_resumes(self):
        self.write_pack()
        real_copy = installer_module._copy_to_staging
        seen = {"calls": 0}

        def dying_copy(source, destination, expected_sha256, mode):
            seen["calls"] += 1
            if seen["calls"] == 2:
                raise KeyboardInterrupt("power cut")
            real_copy(source, destination, expected_sha256, mode)

        document = self.manifest_document(api_minimum=2)
        request = self.request(document=document, host_api_max=2)
        with mock.patch.object(installer_module, "_copy_to_staging", dying_copy):
            with self.assertRaises(KeyboardInterrupt):
                install(request)
        resumed = install(request)
        self.assertTrue(resumed.ok, resumed.message)
        self.assertInstalledTree()

    # -- module hygiene --------------------------------------------------

    def test_module_uses_no_shell_process_clock_network_or_random(self):
        tree = ast.parse(INSTALLER_SOURCE.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for forbidden in (
            "subprocess",
            "socket",
            "random",
            "secrets",
            "time",
            "datetime",
            "shutil",
            "pty",
            "ctypes",
            "multiprocessing",
            "asyncio",
            "http",
            "urllib",
        ):
            self.assertNotIn(forbidden, imported)
        source = INSTALLER_SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("shell=True", source)
        self.assertNotIn("os.system", source)
        self.assertNotIn("popen", source.lower())


if __name__ == "__main__":
    unittest.main()
