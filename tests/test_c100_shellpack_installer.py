"""Contract tests for the Shell Pack installer (the I/O half).

The loader tests prove the decisions; these prove that the caller performs
them without ever showing a partial install, without losing the ability to
roll back, and without deciding trust for itself.
"""

from __future__ import annotations

import ast
import contextlib
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from canopy_features.shellpack import RefusalReason
from canopy_features.shellpack import installer as installer_module
from canopy_features.shellpack.installer import (
    JOURNAL_VERSION,
    InstallFailure,
    InstallRequest,
    JournalState,
    Outcome,
    ProvenanceDecision,
    install,
    main,
    read_journal,
    recover,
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


class InstallerCase(unittest.TestCase):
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


class InstallerTestCase(InstallerCase):
    """The installer's own contract: install, refuse, interrupt, roll back."""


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
                "tree_digest",
                "manifest",
            },
        )
        self.assertEqual(document["journal_version"], JOURNAL_VERSION)
        self.assertEqual(document["state"], "committed")
        self.assertRegex(document["tree_digest"], r"^[0-9a-f]{64}$")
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
        self.assertRefused(result, InstallFailure.TREE_CHANGED_BEFORE_PUBLISH)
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


class CrashWindowTestCase(InstallerCase):
    """Close the window between publishing a tree and recording it.

    Every crash point is built as a real on-disk state (journal bytes plus the
    trees they name), then resolved through the public callers. Nothing here
    relies on an injected exception to *create* the state it asserts about.
    """

    # -- fixture helpers -------------------------------------------------

    def recorded_publish(self) -> dict:
        """Install this pack once in a private pool; return its journal."""

        install_root = self.base / "baseline" / PACK_ID / VERSION
        self.write_pack()
        result = install(self.request(install_root=install_root))
        self.assertTrue(result.ok, result.message)
        return json.loads(
            Path(str(install_root) + ".journal").read_text(encoding="utf-8")
        )

    def materialize(self, root: Path, only=None) -> None:
        """Build, by hand, the exact tree the installer would have staged."""

        for relative, data in self.files.items():
            if only is not None and relative not in only:
                continue
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            os.chmod(target, 0o644)
        for child in sorted(root.rglob("*")):
            if child.is_dir():
                os.chmod(child, 0o700)

    def staging(self) -> Path:
        return Path(str(self.target()) + ".staging")

    def write_state(
        self,
        *,
        state: str,
        publish: bool = False,
        stage: bool = False,
        stage_only: list | None = None,
        digest: str | None = None,
        applied: list | None = None,
        **overrides,
    ) -> dict:
        """Write a journal document (and any trees it names) straight to disk."""

        document = dict(self.recorded_publish())
        document.update({
            "install_root": self.target().as_posix(),
            "staging_root": self.staging().as_posix(),
            "journal_path": self.journal().as_posix(),
            "pack_root": self.pack.as_posix(),
            "state": state,
            "applied": list(self.files) if applied is None else list(applied),
        })
        if digest is not None:
            document["tree_digest"] = digest
        document.update(overrides)
        if publish:
            self.materialize(self.target())
        if stage:
            self.materialize(self.staging(), only=stage_only)
        self.journal().parent.mkdir(parents=True, exist_ok=True)
        self.journal().write_text(json.dumps(document), encoding="utf-8")
        return document

    def assertRecoveryRefused(self, report, failure: InstallFailure) -> None:
        self.assertFalse(report.ok, report.message)
        self.assertIs(report.failure, failure, report.message)
        self.assertIs(report.outcome, Outcome.REFUSED)
        self.assertLessEqual(len(report.message), 160)
        self.assertNotIn("\n", report.message)

    def digest_of(self, root: Path) -> str:
        journal = read_journal(str(self.journal()))
        assert journal is not None
        return installer_module._observed_digest(
            root.as_posix(),
            journal.manifest,
            mode_enforced=journal.mode_enforced,
        )

    # -- crash point 1: before the journal write -------------------------

    def test_crash_before_the_journal_write_leaves_nothing_to_recover(self):
        self.write_pack()
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.JOURNAL_MISSING)
        self.assertEqual(report.journal_path, self.journal().as_posix())
        self.assertFalse(self.target().exists())
        self.assertFalse(self.staging().exists())

        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.INSTALLED)
        self.assertInstalledTree()

    # -- crash point 2: after the journal write, before the rename -------

    def test_crash_after_the_journal_write_before_the_rename_publishes(self):
        self.write_pack()
        document = self.write_state(state="commit", stage=True)
        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.RESUMED)
        self.assertInstalledTree()
        self.assertFalse(self.staging().exists())
        journal = read_journal(str(self.journal()))
        assert journal is not None
        self.assertIs(journal.state, JournalState.COMMITTED)
        self.assertEqual(journal.tree_digest, document["tree_digest"])

    def test_recover_publishes_a_staged_tree_that_matches_the_record(self):
        self.write_pack()
        self.write_state(state="commit", stage=True)
        report = recover(str(self.journal()))
        self.assertTrue(report.ok, report.message)
        self.assertIs(report.outcome, Outcome.RESUMED)
        self.assertIs(report.state_found, JournalState.COMMIT)
        self.assertInstalledTree()
        self.assertFalse(self.staging().exists())
        journal = read_journal(str(self.journal()))
        assert journal is not None
        self.assertIs(journal.state, JournalState.COMMITTED)

    def test_a_staged_tree_that_changes_after_the_record_is_refused(self):
        self.write_pack()
        real_fsync = installer_module._fsync_directory
        meddled = {"done": False}

        def meddling_fsync(path, *, strict=False):
            if strict and not meddled["done"]:
                meddled["done"] = True
                (self.staging() / "ui/Main.qml").write_bytes(b"swapped bytes\n")
            return real_fsync(path, strict=strict)

        with mock.patch.object(installer_module, "_fsync_directory", meddling_fsync):
            result = install(self.request())
        self.assertRefused(result, InstallFailure.TREE_CHANGED_BEFORE_PUBLISH)
        self.assertNoInstallArtifacts()

    # -- crash point 3: after the rename, before the advance -------------

    def test_crash_after_the_rename_before_the_advance_is_recovered(self):
        self.write_pack()
        document = self.write_state(state="commit", publish=True)
        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.RECOVERED)
        self.assertInstalledTree()
        journal = read_journal(str(self.journal()))
        assert journal is not None
        self.assertIs(journal.state, JournalState.COMMITTED)
        self.assertEqual(journal.tree_digest, document["tree_digest"])
        self.assertEqual(self.digest_of(self.target()), document["tree_digest"])

    def test_recover_advances_a_publish_that_already_happened_twice_safely(self):
        self.write_pack()
        self.write_state(state="commit", publish=True)
        first = recover(str(self.journal()))
        self.assertTrue(first.ok, first.message)
        self.assertIs(first.outcome, Outcome.RECOVERED)
        settled = self.journal().read_bytes()
        tree = {
            item.relative_to(self.target()).as_posix(): item.read_bytes()
            for item in self.target().rglob("*")
            if item.is_file()
        }

        second = recover(str(self.journal()))
        self.assertTrue(second.ok, second.message)
        self.assertIs(second.outcome, Outcome.NOTHING_TO_DO)
        self.assertIs(second.state_found, JournalState.COMMITTED)
        self.assertEqual(self.journal().read_bytes(), settled)
        self.assertEqual(
            {
                item.relative_to(self.target()).as_posix(): item.read_bytes()
                for item in self.target().rglob("*")
                if item.is_file()
            },
            tree,
        )

    def test_a_published_tree_that_differs_from_the_record_is_refused(self):
        self.write_pack()
        self.write_state(state="commit", publish=True)
        (self.target() / "ui/Main.qml").write_bytes(b"someone else was here\n")
        result = install(self.request())
        self.assertRefused(result, InstallFailure.TREE_CHANGED_BEFORE_PUBLISH)
        self.assertEqual(
            (self.target() / "ui/Main.qml").read_bytes(), b"someone else was here\n"
        )

    def test_recover_refuses_a_published_tree_that_differs_from_the_record(self):
        self.write_pack()
        self.write_state(state="commit", publish=True)
        (self.target() / "ui/widgets/Card.qml").unlink()
        before = self.journal().read_bytes()
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.TREE_CHANGED_BEFORE_PUBLISH)
        self.assertEqual(self.journal().read_bytes(), before)
        self.assertFalse((self.target() / "ui/widgets/Card.qml").exists())

    # -- crash point 4: after the advance --------------------------------

    def test_crash_after_the_advance_is_already_installed(self):
        self.write_pack()
        self.write_state(state="committed", publish=True)
        before = self.journal().read_bytes()
        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.ALREADY_INSTALLED)
        self.assertEqual(self.journal().read_bytes(), before)
        self.assertInstalledTree()

    def test_recover_after_the_advance_reports_nothing_to_do(self):
        self.write_pack()
        self.write_state(state="committed", publish=True)
        before = self.journal().read_bytes()
        report = recover(str(self.journal()))
        self.assertTrue(report.ok, report.message)
        self.assertIs(report.outcome, Outcome.NOTHING_TO_DO)
        self.assertIs(report.state_found, JournalState.COMMITTED)
        self.assertEqual(report.applied, ("ui/Main.qml", "ui/widgets/Card.qml"))
        self.assertEqual(self.journal().read_bytes(), before)

    def test_a_committed_tree_that_lost_its_digest_agreement_is_modified(self):
        self.write_pack()
        self.write_state(state="committed", publish=True)
        (self.target() / "ui/Main.qml").write_bytes(b"edited after install\n")
        result = install(self.request())
        self.assertRefused(result, InstallFailure.INSTALLED_TREE_MODIFIED)
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.INSTALLED_TREE_MODIFIED)

    def test_an_unowned_empty_directory_does_not_break_attestation(self):
        self.write_pack()
        self.write_state(state="committed", publish=True)
        (self.target() / "ui/cache").mkdir()
        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.ALREADY_INSTALLED)
        self.assertTrue((self.target() / "ui/cache").is_dir())

    # -- crash point 5: during rollback ----------------------------------

    def test_crash_during_rollback_is_completed_before_a_new_install(self):
        self.write_pack()
        self.write_state(state="removing", publish=True)
        (self.target() / "ui/Main.qml").unlink()
        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.outcome, Outcome.INSTALLED)
        self.assertInstalledTree()
        journal = read_journal(str(self.journal()))
        assert journal is not None
        self.assertIs(journal.state, JournalState.COMMITTED)

    def test_crash_during_rollback_is_completed_by_recover(self):
        self.write_pack()
        self.write_state(state="removing", publish=True)
        (self.target() / "ui/Main.qml").unlink()
        report = recover(str(self.journal()))
        self.assertTrue(report.ok, report.message)
        self.assertIs(report.outcome, Outcome.ROLLED_BACK)
        self.assertIs(report.state_found, JournalState.REMOVING)
        self.assertFalse(self.target().exists())
        journal = read_journal(str(self.journal()))
        assert journal is not None
        self.assertIs(journal.state, JournalState.REMOVED)
        self.assertIsNone(journal.tree_digest)

        again = recover(str(self.journal()))
        self.assertTrue(again.ok, again.message)
        self.assertIs(again.outcome, Outcome.NOTHING_TO_DO)
        self.assertIs(again.state_found, JournalState.REMOVED)

    # -- ordering: the record exists before the tree does ----------------

    def test_the_publish_record_is_on_disk_before_the_rename(self):
        self.write_pack()
        seen: dict = {}
        real_rename = installer_module._rename_path

        def watched(source, destination):
            seen.update(json.loads(Path(self.journal()).read_text(encoding="utf-8")))
            real_rename(source, destination)

        with mock.patch.object(installer_module, "_rename_path", watched):
            result = install(self.request())
        self.assertTrue(result.ok, result.message)
        self.assertEqual(seen["state"], "commit")
        self.assertRegex(seen["tree_digest"], r"^[0-9a-f]{64}$")
        self.assertEqual(seen["tree_digest"], self.digest_of(self.target()))

    def test_the_journal_file_and_directory_are_flushed_before_the_rename(self):
        self.write_pack()
        trace: list = []
        real_rename = installer_module._rename_path
        real_fsync_file = installer_module._fsync_file
        real_fsync_directory = installer_module._fsync_directory

        def fsync_file(path):
            trace.append(("file", path))
            real_fsync_file(path)

        def fsync_directory(path, *, strict=False):
            trace.append(("dir", path, strict))
            real_fsync_directory(path, strict=strict)

        def rename(source, destination):
            trace.append(("rename", source, destination))
            real_rename(source, destination)

        with mock.patch.object(installer_module, "_fsync_file", fsync_file), \
                mock.patch.object(
                    installer_module, "_fsync_directory", fsync_directory
                ), \
                mock.patch.object(installer_module, "_rename_path", rename):
            result = install(self.request())
        self.assertTrue(result.ok, result.message)
        kinds = [entry[0] for entry in trace]
        flushes = [index for index, entry in enumerate(trace) if entry[0] == "file"]
        self.assertTrue(flushes, "the journal file must be flushed")
        self.assertEqual(trace[flushes[0]][1], self.journal().as_posix())
        # Windows has no directory handle to fsync; the call is still made in
        # the right place, and on POSIX it is a real flush.
        strict_flushes = [
            index for index, entry in enumerate(trace)
            if entry[0] == "dir" and entry[2]
        ]
        self.assertTrue(strict_flushes, "the journal directory must be flushed")
        rename_at = kinds.index("rename")
        self.assertLess(flushes[0], rename_at)
        self.assertLess(max(strict_flushes), rename_at)

    # -- recovery refuses what it cannot explain -------------------------

    def test_recover_on_a_journal_that_names_a_different_install_root(self):
        self.write_pack()
        self.write_state(
            state="committed",
            publish=True,
            install_root=(self.pool / "org.example.shell.other" / VERSION).as_posix(),
        )
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.JOURNAL_FOREIGN_TARGET)
        self.assertInstalledTree()

    def test_recover_refuses_a_staging_root_outside_the_journals_directory(self):
        self.write_pack()
        self.write_state(
            state="commit",
            staging_root=(self.base / "elsewhere" / "stage").as_posix(),
        )
        (self.base / "elsewhere" / "stage").mkdir(parents=True)
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.RECOVER_LAYOUT_UNSUPPORTED)
        self.assertFalse(self.target().exists())

    def test_recover_refuses_a_publish_record_with_no_tree_at_all(self):
        self.write_pack()
        self.write_state(state="commit")
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.PUBLISH_STATE_AMBIGUOUS)
        self.assertTrue(self.journal().is_file())

    def test_recover_refuses_when_both_roots_exist(self):
        self.write_pack()
        self.write_state(state="commit", publish=True, stage=True)
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.PUBLISH_STATE_AMBIGUOUS)
        self.assertInstalledTree()

    def test_recover_of_an_unstarted_staging_tree_discards_it(self):
        self.write_pack()
        self.write_state(
            state="staging",
            stage=True,
            stage_only=["ui/Main.qml"],
            applied=["ui/Main.qml"],
        )
        scratch = self.staging() / "ui/Main.qml.partial"
        scratch.write_bytes(b"half a file")
        report = recover(str(self.journal()))
        self.assertTrue(report.ok, report.message)
        self.assertIs(report.outcome, Outcome.STAGING_DISCARDED)
        self.assertIs(report.state_found, JournalState.STAGING)
        self.assertFalse(self.staging().exists())
        self.assertFalse(self.target().exists())
        journal = read_journal(str(self.journal()))
        assert journal is not None
        self.assertIs(journal.state, JournalState.REMOVED)

    # -- the record itself -----------------------------------------------

    def test_a_publish_record_without_a_tree_digest_is_refused(self):
        self.write_pack()
        self.write_state(state="commit", stage=True, digest="")
        result = install(self.request())
        self.assertRefused(result, InstallFailure.JOURNAL_MALFORMED)
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.JOURNAL_MALFORMED)
    def test_a_publish_record_with_a_null_tree_digest_is_refused(self):
        self.write_pack()
        document = self.write_state(state="commit", publish=True)
        document["tree_digest"] = None
        self.journal().write_text(json.dumps(document), encoding="utf-8")
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.JOURNAL_MALFORMED)
        self.assertInstalledTree()


    def test_a_publish_record_with_a_malformed_digest_is_refused(self):
        self.write_pack()
        self.write_state(state="commit", publish=True, digest="not-a-digest")
        report = recover(str(self.journal()))
        self.assertRecoveryRefused(report, InstallFailure.JOURNAL_MALFORMED)

    def test_the_published_tree_digest_matches_the_record_after_install(self):
        self.write_pack()
        result = install(self.request())
        self.assertTrue(result.ok, result.message)
        journal = read_journal(str(self.journal()))
        assert journal is not None
        self.assertEqual(self.digest_of(self.target()), journal.tree_digest)

    def test_one_changed_byte_changes_the_recorded_digest(self):
        self.write_pack()
        self.assertTrue(install(self.request()).ok)
        first = read_journal(str(self.journal()))
        assert first is not None

        other = self.pool / "org.example.shell.copy" / VERSION
        self.files["ui/Main.qml"] = b"import QtQuick 2.15\nItem { }\n"
        document = self.manifest_document(pack_id="org.example.shell.copy")
        self.write_pack()
        result = install(self.request(document=document, install_root=other))
        self.assertTrue(result.ok, result.message)
        second = read_journal(str(other) + ".journal")
        assert second is not None
        self.assertNotEqual(first.tree_digest, second.tree_digest)

    # -- the command line ------------------------------------------------

    def test_recover_command_line_prints_a_bounded_report(self):
        self.write_pack()
        self.write_state(state="commit", publish=True)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["--recover", str(self.journal())])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("state=commit", text)
        self.assertIn("outcome=RECOVERED", text)
        self.assertIn("journal=", text)
        self.assertIn("applied=2", text)
        self.assertIn("message=", text)
        self.assertLessEqual(len(text.splitlines()), 12)
        self.assertNotIn("\n\n", text)

    def test_recover_command_line_exits_nonzero_on_a_refusal(self):
        self.write_pack()
        self.write_state(state="committed", publish=True)
        (self.target() / "ui/Main.qml").write_bytes(b"edited after install\n")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["--recover", str(self.journal())])
        self.assertEqual(code, 1)
        self.assertIn("failure=INSTALLED_TREE_MODIFIED", output.getvalue())
        self.assertIn("outcome=REFUSED", output.getvalue())

    def test_recover_command_line_requires_a_journal_path(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main([])


if __name__ == "__main__":
    unittest.main()
