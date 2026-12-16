"""Contract tests for the read-only Shell Pack startup probe."""

from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock

from canopy_features.shellpack import host
from canopy_features.shellpack.host import (
    MAX_JOURNAL_BYTES,
    PackStatus,
    ProbeReason,
    ShellPackState,
    probe,
)
from canopy_features.shellpack.loader import (
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_MANIFEST_BYTES,
    MAX_MESSAGE_CHARS,
    MAX_TOTAL_BYTES,
    RefusalReason,
)

ROOT = Path(__file__).resolve().parents[1]
HOST_SOURCE = ROOT / "canopy_features" / "shellpack" / "host.py"

QML = b"import QtQuick 2.15\nItem {}\n"
CARD = b"import QtQuick\nRectangle {}\n"
PACK_ID = "org.example.shell.demo"
VERSION = "1.0.0"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def native(path) -> str:
    return str(path).replace("\\", "/")


def document(files=None, *, trust="third-party", api_minimum=1):
    if files is None:
        files = [
            ("ui/Main.qml", QML, 0o644),
            ("ui/Card.qml", CARD, 0o644),
        ]
    return {
        "id": PACK_ID,
        "version": VERSION,
        "api_minimum": api_minimum,
        "trust": trust,
        "files": [
            {"path": path, "sha256": digest(data), "mode": "0%03o" % mode}
            for path, data, mode in files
        ],
    }


def _prep_nothing(test):
    """Nothing to install: the root does not exist yet."""


def _prep_empty_root(test):
    test.root.mkdir()


def _prep_installed(test):
    test.install()


def _prep_first_party_executable(test):
    test.install([("ui/Panel.qml", QML, 0o755)], trust="first-party")


def _prep_third_party_executable(test):
    test.install([("ui/Panel.qml", QML, 0o755)], trust="third-party")


def _prep_changed_byte(test):
    test.install()
    test.put("ui/Main.qml", QML + b"// changed\n")


def _prep_extra_file(test):
    test.install()
    test.put("ui/Extra.qml", CARD)


def _prep_missing_file(test):
    test.install()
    (test.root / "ui" / "Card.qml").unlink()


def _prep_directory_where_file_expected(test):
    test.install()
    path = test.root / "ui" / "Card.qml"
    path.unlink()
    path.mkdir()


def _prep_api_too_new(test):
    test.install(api_minimum=3)


class ShellPackHostTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(
            prefix="canopy-host-", ignore_cleanup_errors=True
        )
        self.addCleanup(self._temporary.cleanup)
        self.tmp = Path(self._temporary.name)
        self.root = self.tmp / "pack"

    # -- fixtures ---------------------------------------------------------

    def put(self, relative, data, mode=0o644):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        try:
            os.chmod(path, mode)
        except OSError:
            pass
        return path

    def write_journal(self, manifest_document, *, path=None, **overrides):
        journal = Path(path) if path is not None else Path(
            native(self.root) + ".journal"
        )
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal_document = {
            "journal_version": 1,
            "pack_id": manifest_document["id"],
            "version": manifest_document["version"],
            "install_root": native(self.root),
            "staging_root": native(self.root) + ".staging",
            "pack_root": native(self.root) + ".pack",
            "journal_path": native(journal),
            "state": "committed",
            "seq": 3,
            "mode_enforced": os.name == "posix",
            "applied": [
                item["path"] for item in manifest_document["files"]
            ],
            "pending": None,
            "pending_kind": None,
            "manifest": manifest_document,
        }
        journal_document.update(overrides)
        journal.write_text(json.dumps(journal_document), encoding="utf-8")
        return journal

    def install(self, files=None, *, trust="third-party", api_minimum=1,
                manifest_document=None):
        self.root.mkdir(parents=True, exist_ok=True)
        if manifest_document is None:
            manifest_document = document(
                files, trust=trust, api_minimum=api_minimum
            )
        else:
            files = []
        if files is None:
            files = [
                ("ui/Main.qml", QML, 0o644),
                ("ui/Card.qml", CARD, 0o644),
            ]
        for relative, data, mode in files:
            self.put(relative, data, mode)
        self.write_journal(manifest_document)
        return manifest_document

    def probe_here(self, **kwargs):
        return probe(native(self.root), host_api_max=2, **kwargs)

    def assert_state(self, state, **expected):
        self.assertIsInstance(state, ShellPackState)
        for field, value in expected.items():
            self.assertEqual(getattr(state, field), value, field)
        self.assertLessEqual(len(state.message), MAX_MESSAGE_CHARS)
        self.assertTrue(all(ch.isprintable() for ch in state.message))
        self.assertNotIn("\n", state.message)

    def snapshot(self):
        result = {}
        for directory, _parents, names in os.walk(native(self.tmp)):
            for name in names:
                path = os.path.join(directory, name)
                st = os.lstat(path)
                relative = os.path.relpath(path, native(self.tmp)).replace(
                    "\\", "/"
                )
                content = b""
                if stat.S_ISREG(st.st_mode):
                    with open(path, "rb") as stream:
                        content = stream.read()
                result[relative] = (
                    st.st_mode,
                    st.st_size,
                    st.st_mtime_ns,
                    hashlib.sha256(content).hexdigest(),
                )
        return result

    # -- absent and empty -------------------------------------------------

    # One row per former sibling method; the label is that method's name.  Every
    # row runs its own setUp first, so no row sees the tree the row before built.
    STATE_ROWS = (
        # label, fixture preparation, expected state fields
        ('test_absent_root_is_absent', _prep_nothing,
         dict(status=PackStatus.ABSENT)),
        ('test_absent_root_has_empty_record', _prep_nothing,
         dict(pack_id=None, version=None, api_minimum=None, trust=None,
              file_count=0, total_bytes=0, refusal_code=None,
              offending_path=None, declares_executable_qml=False)),
        ('test_empty_root_is_unreadable_without_manifest', _prep_empty_root,
         dict(status=PackStatus.PRESENT_BUT_UNREADABLE,
              refusal_code=ProbeReason.MANIFEST_UNAVAILABLE.value)),
        ('test_empty_root_has_no_identity', _prep_empty_root,
         dict(pack_id=None, version=None, api_minimum=None, trust=None,
              file_count=0, total_bytes=0, offending_path=None)),
        ('test_valid_pack_is_verified', _prep_installed,
         dict(status=PackStatus.PRESENT_VERIFIED, refusal_code=None,
              offending_path=None)),
        ('test_valid_pack_reports_identity', _prep_installed,
         dict(pack_id=PACK_ID, version=VERSION, api_minimum=1,
              trust="third-party")),
        ('test_valid_pack_reports_counts', _prep_installed,
         dict(file_count=2, total_bytes=len(QML) + len(CARD))),
        ('test_first_party_executable_qml_is_reported_and_verified',
         _prep_first_party_executable,
         dict(status=PackStatus.PRESENT_VERIFIED, trust="first-party",
              declares_executable_qml=True)),
        ('test_third_party_executable_qml_is_refused',
         _prep_third_party_executable,
         dict(status=PackStatus.PRESENT_UNVERIFIED,
              refusal_code=RefusalReason.EXECUTABLE_QML_UNTRUSTED.value,
              offending_path=None, declares_executable_qml=True)),
        ('test_changed_byte_is_unverified_digest', _prep_changed_byte,
         dict(status=PackStatus.PRESENT_UNVERIFIED,
              refusal_code=RefusalReason.INSTALL_VERIFY_DIGEST.value)),
        ('test_extra_unowned_file_is_refused', _prep_extra_file,
         dict(status=PackStatus.PRESENT_UNVERIFIED,
              refusal_code=RefusalReason.INSTALL_VERIFY_EXTRA.value)),
        ('test_missing_file_is_refused', _prep_missing_file,
         dict(status=PackStatus.PRESENT_UNVERIFIED,
              refusal_code=RefusalReason.INSTALL_VERIFY_MISSING.value)),
        ('test_api_too_new_is_refused', _prep_api_too_new,
         dict(status=PackStatus.PRESENT_UNVERIFIED,
              refusal_code=RefusalReason.API_TOO_NEW.value,
              offending_path=None)),
        ('test_api_too_new_keeps_identity', _prep_api_too_new,
         dict(pack_id=PACK_ID, version=VERSION, api_minimum=3, file_count=2)),
        ('test_directory_where_file_expected_is_refused',
         _prep_directory_where_file_expected,
         dict(status=PackStatus.PRESENT_UNVERIFIED,
              refusal_code=RefusalReason.INSTALL_VERIFY_KIND.value)),
    )

    def test_probe_state_rows(self):
        for label, prepare, expected in self.STATE_ROWS:
            with self.subTest(label):
                self.setUp()
                prepare(self)
                self.assert_state(self.probe_here(), **expected)

    # -- valid pack -------------------------------------------------------

    def test_valid_pack_without_executable_qml(self):
        self.install()
        self.assertFalse(self.probe_here().declares_executable_qml)

    # -- changed, extra, missing -----------------------------------------

    def test_changed_byte_names_path(self):
        self.install()
        self.put("ui/Main.qml", QML + b"// changed\n")
        self.assertEqual(self.probe_here().offending_path, "ui/Main.qml")

    def test_extra_unowned_file_names_first_path(self):
        self.install()
        self.put("zz/Later.qml", CARD)
        self.put("aa/Earlier.qml", CARD)
        self.assertEqual(self.probe_here().offending_path, "aa/Earlier.qml")

    def test_missing_file_names_path(self):
        self.install()
        (self.root / "ui" / "Card.qml").unlink()
        self.assertEqual(self.probe_here().offending_path, "ui/Card.qml")

    # -- host API ---------------------------------------------------------

    # -- symlinks ---------------------------------------------------------

    def test_escaping_symlink_is_refused(self):
        self.install([("ui/Main.qml", QML, 0o644)])
        secret = self.tmp / "outside.txt"
        secret.write_bytes(b"SECRET-OUTSIDE-CONTENT")
        target = self.root / "ui" / "Main.qml"
        target.unlink()
        os.symlink(native(secret), target)
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_UNVERIFIED,
            refusal_code=RefusalReason.INSTALL_VERIFY_SYMLINK.value,
            offending_path="ui/Main.qml",
        )

    def test_escaping_symlink_target_is_not_read(self):
        self.install([("ui/Main.qml", QML, 0o644)])
        secret = self.tmp / "outside.txt"
        secret.write_bytes(b"SECRET-OUTSIDE-CONTENT")
        target = self.root / "ui" / "Main.qml"
        target.unlink()
        os.symlink(native(secret), target)
        state = self.probe_here()
        self.assertEqual(state.total_bytes, 0)
        self.assertEqual(state.file_count, 0)

    def test_internal_symlink_is_refused(self):
        self.install()
        link = self.root / "ui" / "Link.qml"
        os.symlink("Main.qml", link)
        # The manifest must declare the link path for this to be an owned
        # symlink; add a declaration whose digest cannot matter.
        document_ = document()
        document_["files"].append({
            "path": "ui/Link.qml",
            "sha256": digest(QML),
            "mode": "0644",
        })
        self.write_journal(document_)
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_UNVERIFIED,
            refusal_code=RefusalReason.INSTALL_VERIFY_SYMLINK.value,
            offending_path="ui/Link.qml",
        )

    # -- wrong kind -------------------------------------------------------

    def test_directory_where_file_expected_names_path(self):
        self.install()
        path = self.root / "ui" / "Card.qml"
        path.unlink()
        path.mkdir()
        self.assertEqual(self.probe_here().offending_path, "ui/Card.qml")

    # -- unreadable -------------------------------------------------------

    def test_unreadable_file_is_unreadable(self):
        self.install([("ui/Main.qml", QML, 0o644)])
        with mock.patch.object(
            host, "_digest_file", side_effect=OSError(13, "denied")
        ):
            state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.IO_ERROR.value,
        )

    def test_unreadable_file_names_path(self):
        self.install([("ui/Main.qml", QML, 0o644)])
        with mock.patch.object(
            host, "_digest_file", side_effect=OSError(13, "denied")
        ):
            state = self.probe_here()
        self.assert_state(
            state,
            offending_path="ui/Main.qml",
            pack_id=PACK_ID,
            file_count=1,
        )

    def test_unreadable_directory_is_unreadable(self):
        self.install()
        with mock.patch.object(
            host.os, "scandir", side_effect=PermissionError(13, "denied")
        ):
            state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.IO_ERROR.value,
            offending_path=None,
        )

    # -- bounds -----------------------------------------------------------

    def test_oversized_manifest_bytes(self):
        self.root.mkdir()
        state = self.probe_here(
            manifest_bytes=b" " * (MAX_MANIFEST_BYTES + 1)
        )
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.MANIFEST_TOO_LARGE.value,
            pack_id=None,
            offending_path=None,
        )

    def test_oversized_manifest_in_journal(self):
        self.root.mkdir()
        deep = "d" * 200
        manifest_document = {
            "id": PACK_ID,
            "version": VERSION,
            "api_minimum": 1,
            "trust": "third-party",
            "files": [
                {
                    "path": "%s%d" % (deep, index),
                    "sha256": digest(b""),
                    "mode": "0644",
                }
                for index in range(250)
            ],
        }
        self.write_journal(manifest_document)
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.MANIFEST_TOO_LARGE.value,
            pack_id=None,
        )

    def test_too_many_files_in_tree(self):
        self.install([("ui/Main.qml", QML, 0o644)])
        for index in range(MAX_FILES):
            self.put("extra/%03d.bin" % index, b"x")
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.FILE_COUNT_EXCEEDED.value,
            file_count=MAX_FILES + 1,
            offending_path="ui/Main.qml",
        )

    def test_too_many_manifest_entries(self):
        self.root.mkdir()
        manifest_document = {
            "id": PACK_ID,
            "version": VERSION,
            "api_minimum": 1,
            "trust": "third-party",
            "files": [
                {
                    "path": "f/%03d.bin" % index,
                    "sha256": digest(b""),
                    "mode": "0644",
                }
                for index in range(MAX_FILES + 1)
            ],
        }
        self.write_journal(manifest_document)
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_UNVERIFIED,
            refusal_code=RefusalReason.FILES_INVALID.value,
            offending_path=None,
        )

    def test_per_file_size_bound(self):
        oversized = b"x" * (MAX_FILE_BYTES + 1)
        self.install([("ui/Big.qml", oversized, 0o644)])
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.FILE_TOO_LARGE.value,
            offending_path="ui/Big.qml",
            file_count=1,
            total_bytes=MAX_FILE_BYTES + 1,
        )

    def test_total_bytes_bound(self):
        files = [
            ("data/%d.bin" % index, b"x" * MAX_FILE_BYTES, 0o644)
            for index in range(9)
        ]
        self.install(files)
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.PACK_TOO_LARGE.value,
            offending_path="data/8.bin",
            file_count=9,
        )

    def test_tree_depth_bound(self):
        self.root.mkdir()
        self.write_journal(document())
        deep = self.root
        for _index in range(34):
            deep = deep / "a"
            deep.mkdir()
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.TREE_TOO_DEEP.value,
        )

    def test_unsupported_entry_name(self):
        self.install()
        self.put("bad name.txt", b"x")
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.PATH_UNSUPPORTED.value,
            offending_path="bad name.txt",
        )

    # -- root shapes ------------------------------------------------------

    def test_root_is_file_is_unreadable(self):
        self.root.write_bytes(b"not a directory")
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.ROOT_NOT_DIRECTORY.value,
        )

    def test_root_is_file_has_no_identity(self):
        self.root.write_bytes(b"not a directory")
        state = self.probe_here()
        self.assert_state(
            state,
            pack_id=None,
            file_count=0,
            total_bytes=0,
            offending_path=None,
        )

    def test_root_symlink_is_refused(self):
        self.root.mkdir()
        link = self.tmp / "pack-link"
        os.symlink(native(self.root), link)
        state = probe(native(link), host_api_max=2)
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.ROOT_SYMLINK.value,
        )

    # -- journal failures -------------------------------------------------

    def test_missing_journal_with_files(self):
        self.root.mkdir()
        self.put("ui/Main.qml", QML)
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.MANIFEST_UNAVAILABLE.value,
            pack_id=None,
        )

    def test_malformed_journal(self):
        self.root.mkdir()
        Path(native(self.root) + ".journal").write_text(
            "{not json", encoding="utf-8"
        )
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.JOURNAL_MALFORMED.value,
        )

    def test_journal_version_rows(self):
        """Carry coverage: the host probe attests v2 journals the installer writes."""
        rows = (
            ("v1_is_still_attested", {}, PackStatus.PRESENT_VERIFIED, None),
            (
                "v2_with_a_digest_is_attested",
                {"journal_version": 2, "tree_digest": "a" * 64},
                PackStatus.PRESENT_VERIFIED,
                None,
            ),
            (
                "v2_without_a_digest_is_malformed",
                {"journal_version": 2},
                PackStatus.PRESENT_BUT_UNREADABLE,
                ProbeReason.JOURNAL_MALFORMED.value,
            ),
            (
                "v2_with_a_non_hex_digest_is_malformed",
                {"journal_version": 2, "tree_digest": "z" * 64},
                PackStatus.PRESENT_BUT_UNREADABLE,
                ProbeReason.JOURNAL_MALFORMED.value,
            ),
        )
        for label, overrides, status, refusal in rows:
            with self.subTest(label=label):
                self.setUp()
                manifest_document = document()
                for item in manifest_document["files"]:
                    data = QML if item["path"].endswith("Main.qml") else CARD
                    self.put(item["path"], data)
                self.write_journal(manifest_document, **overrides)
                self.assert_state(
                    self.probe_here(), status=status, refusal_code=refusal
                )

    def test_oversized_journal(self):
        self.root.mkdir()
        Path(native(self.root) + ".journal").write_bytes(
            b"x" * (MAX_JOURNAL_BYTES + 1)
        )
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.JOURNAL_TOO_LARGE.value,
        )

    def test_foreign_journal_root(self):
        self.root.mkdir()
        self.write_journal(document(), install_root="C:/canopy/other-pack")
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.MANIFEST_FOREIGN_ROOT.value,
        )

    def test_symlinked_journal_is_refused(self):
        self.root.mkdir()
        real = self.tmp / "real.journal"
        self.write_journal(document(), path=real)
        os.symlink(native(real), native(self.root) + ".journal")
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.MANIFEST_UNSAFE.value,
        )

    # -- manifest overrides ----------------------------------------------

    def test_manifest_bytes_override_skips_journal(self):
        self.root.mkdir()
        manifest_document = document()
        for item in manifest_document["files"]:
            data = QML if item["path"].endswith("Main.qml") else CARD
            self.put(item["path"], data)
        state = self.probe_here(
            manifest_bytes=json.dumps(manifest_document).encode("utf-8")
        )
        self.assert_state(state, status=PackStatus.PRESENT_VERIFIED)

    def test_journal_path_override(self):
        self.install()
        alternate = self.tmp / "elsewhere.journal"
        Path(native(self.root) + ".journal").replace(alternate)
        state = self.probe_here(journal_path=native(alternate))
        self.assert_state(state, status=PackStatus.PRESENT_VERIFIED)

    # -- caller contract --------------------------------------------------

    def test_invalid_host_api_raises(self):
        self.root.mkdir()
        for value in (0, 10_001, True, "2", None):
            with self.assertRaises(ValueError):
                probe(native(self.root), host_api_max=value)

    def test_invalid_root_raises(self):
        with self.assertRaises(ValueError):
            probe("relative/pack", host_api_max=2)

    def test_record_as_dict_is_json_safe(self):
        self.install()
        mapping = self.probe_here().as_dict()
        self.assertEqual(
            set(mapping),
            {
                "status",
                "pack_id",
                "version",
                "api_minimum",
                "trust",
                "file_count",
                "total_bytes",
                "refusal_code",
                "offending_path",
                "declares_executable_qml",
                "message",
            },
        )
        self.assertEqual(mapping["status"], "present-verified")
        json.dumps(mapping)

    # -- platform-specific mode checks -----------------------------------

    @unittest.skipUnless(os.name == "posix", "POSIX permission bits only")
    def test_mode_mismatch_is_refused(self):
        self.install([("ui/Main.qml", QML, 0o644)])
        os.chmod(self.root / "ui" / "Main.qml", 0o600)
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_UNVERIFIED,
            refusal_code=RefusalReason.INSTALL_VERIFY_MODE.value,
            offending_path="ui/Main.qml",
        )

    @unittest.skipUnless(
        os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() != 0,
        "needs an unprivileged POSIX user",
    )
    def test_unreadable_file_permission_denied(self):
        self.install([("ui/Main.qml", QML, 0o644)])
        target = self.root / "ui" / "Main.qml"
        os.chmod(target, 0o000)
        self.addCleanup(os.chmod, target, 0o644)
        state = self.probe_here()
        self.assert_state(
            state,
            status=PackStatus.PRESENT_BUT_UNREADABLE,
            refusal_code=ProbeReason.IO_ERROR.value,
            offending_path="ui/Main.qml",
        )

    # -- side-effect proofs ----------------------------------------------

    def test_probe_does_not_mutate_tree(self):
        self.install()
        before = self.snapshot()
        state = self.probe_here()
        after = self.snapshot()
        self.assertEqual(state.status, PackStatus.PRESENT_VERIFIED)
        self.assertEqual(before, after)

    def test_probe_only_opens_for_reading(self):
        self.install()
        real_open = os.open
        flags_seen = []

        def guarded(path, flags, *args, **kwargs):
            flags_seen.append(flags)
            for forbidden in (
                os.O_WRONLY,
                os.O_RDWR,
                os.O_CREAT,
                os.O_TRUNC,
                os.O_APPEND,
            ):
                self.assertFalse(flags & forbidden)
            return real_open(path, flags, *args, **kwargs)

        with mock.patch.object(host.os, "open", side_effect=guarded):
            state = self.probe_here()
        self.assertEqual(state.status, PackStatus.PRESENT_VERIFIED)
        self.assertTrue(flags_seen)

    def test_probe_makes_no_forbidden_calls(self):
        self.install()
        import contextlib
        import subprocess
        import socket

        with contextlib.ExitStack() as stack:
            for name in (
                "chmod",
                "chown",
                "remove",
                "unlink",
                "rename",
                "replace",
                "mkdir",
                "makedirs",
                "rmdir",
                "system",
                "popen",
                "write",
                "truncate",
                "symlink",
                "link",
            ):
                if hasattr(os, name):
                    stack.enter_context(mock.patch.object(
                        host.os,
                        name,
                        side_effect=AssertionError("forbidden call: %s" % name),
                    ))
            stack.enter_context(mock.patch.object(subprocess, "Popen"))
            stack.enter_context(mock.patch.object(socket, "socket"))
            state = self.probe_here()
        self.assertEqual(state.status, PackStatus.PRESENT_VERIFIED)

    def test_source_has_no_forbidden_imports_or_calls(self):
        tree = ast.parse(HOST_SOURCE.read_text(encoding="utf-8"))
        modules = set()
        calls = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    modules.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                name = node.func
                if isinstance(name, ast.Attribute) and isinstance(
                    name.value, ast.Name
                ):
                    calls.add("%s.%s" % (name.value.id, name.attr))
                elif isinstance(name, ast.Name):
                    calls.add(name.id)
        for module in (
            "subprocess",
            "socket",
            "shutil",
            "ctypes",
            "multiprocessing",
            "http",
            "urllib",
            "ssl",
            "asyncio",
            "installer",
        ):
            self.assertNotIn(module, modules)
        for call in (
            "open",
            "eval",
            "exec",
            "compile",
            "__import__",
            "os.system",
            "os.popen",
            "os.execv",
            "os.execve",
            "os.spawnv",
            "os.chmod",
            "os.chown",
            "os.remove",
            "os.unlink",
            "os.rename",
            "os.replace",
            "os.mkdir",
            "os.makedirs",
            "os.rmdir",
            "os.write",
            "os.truncate",
            "os.link",
            "os.symlink",
        ):
            self.assertNotIn(call, calls)
        self.assertIn("os.open", calls)
        self.assertIn("verify", calls)


if __name__ == "__main__":
    unittest.main()
