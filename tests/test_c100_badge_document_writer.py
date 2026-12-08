"""Contract tests for the dock badge document writer.

``prototype/classic/main.cpp`` watches one file - the badge document named by
``DOCUMENT_FILENAME`` in the per-user runtime directory - and publishes whatever
valid document appears there. Nothing wrote it, so the watcher had nothing to
watch. ``canopy_features.notifications.badge_document`` is that writer. These
tests pin the four properties the watcher depends on:

1. **Atomicity.** One write is one whole document. The target is replaced, never
   truncated in place, so a reader sees the previous document or the new one and
   never a half-document. The temp file lives in the same directory, so the
   rename cannot cross a filesystem, and no temp file is left behind.
2. **Change detection.** Identical bytes are not rewritten: the inode and mtime
   of an unchanged document do not move, checked by stat, and a touched mtime
   with unchanged content still writes nothing - the comparison is on bytes.
3. **Absence on failure.** A build the model refuses replaces the last good
   document with ``absent`` and a named reason, because a stale ``ok`` file is
   the silently-stale dock the producer contract exists to prevent.
4. **A narrow surface.** Refuse a path outside the runtime directory, refuse a
   symlink, and name the reason. A named refusal is a failure the caller can
   branch on, not a silently skipped write.

The bytes that land on disk are re-parsed through
``parse_badge_document``, which mirrors the C++ watcher's validator reason for
reason; a document the writer accepts is one the watcher publishes. Every test
uses a real temporary directory and the real filesystem.

Run::

    python -m unittest tests.test_c100_badge_document_writer -v
"""
import errno
import hashlib
import json
import os
import shutil
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

from canopy_features.notifications.badge_document import (
    BADGE_KEYS,
    CODE_BAD_APP_ID,
    CODE_BAD_BREAKDOWN,
    CODE_BAD_BREAKDOWN_ENTRY,
    CODE_BAD_COUNT,
    CODE_BAD_COUNTS,
    CODE_BAD_NOTICES,
    CODE_BAD_STATUS,
    CODE_BAD_TOTAL,
    CODE_COUNTS_DO_NOT_SUM,
    CODE_COUNTS_NOT_THE_PROJECTION,
    CODE_DEGRADED_WITHOUT_REASON,
    CODE_DUPLICATE_APP,
    CODE_FILE_TOO_LARGE,
    CODE_KEY_SET,
    CODE_NOT_A_JSON_OBJECT,
    CODE_NOT_ASCII,
    CODE_NOT_REGULAR_FILE,
    CODE_OK_WITH_A_REFUSAL,
    CODE_OUTSIDE_RUNTIME_DIR,
    CODE_RUNTIME_DIR_ABSENT,
    CODE_RUNTIME_DIR_NOT_A_DIRECTORY,
    CODE_RUNTIME_DIR_UNWRITABLE,
    CODE_SYMLINK_PATH,
    CODE_WRITE_FAILED,
    CODE_WRONG_FILENAME,
    DOCUMENT_FILENAME,
    DOCUMENT_KEYS,
    MAX_DOCUMENT_BYTES,
    REASON_BUILD_FAILED,
    STATUS_LINE_BUILD_FAILED,
    BadgeDocumentError,
    absent_badge_document,
    parse_badge_document,
    serialize_badge_document,
    write_badge_document,
)
from tests.subtest_tables_support import assert_rows

MAIL = "org.example.Mail"
FILES = "org.example.Files"


def ident(label):
    """A stable 64-hex identity, the shape the notification panel emits."""
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def row(app_id, label, urgency="normal"):
    return {"app_id": app_id, "identity": ident(label), "urgency": urgency}


def rendered(app_id, label):
    return {"app_id": app_id, "identity": ident(label)}


def rows_and_rendered():
    """Three unread rows across two applications, all rendered."""
    rows = [row(MAIL, "mail-1"), row(MAIL, "mail-2", "urgent"),
            row(FILES, "files-1")]
    return rows, [rendered(MAIL, "mail-1"), rendered(MAIL, "mail-2"),
                  rendered(FILES, "files-1")]


def bad_rows():
    """Rows the badge model refuses: an application id outside the dock rule."""
    return [{"app_id": "not a valid id", "identity": ident("bad")}]


class WriterTestCase(unittest.TestCase):
    def setUp(self):
        self.runtime = tempfile.mkdtemp(prefix="canopy-badge-runtime-")
        self.addCleanup(shutil.rmtree, self.runtime, True)
        self.path = os.path.join(self.runtime, DOCUMENT_FILENAME)

    def write(self, rows=None, rendered_rows=None, **kwargs):
        if rows is None and rendered_rows is None:
            rows, rendered_rows = rows_and_rendered()
        return write_badge_document(rows, rendered_rows,
                                    runtime_dir=self.runtime, **kwargs)

    def read_bytes(self, path=None):
        with open(path or self.path, "rb") as handle:
            return handle.read()

    def read_document(self, path=None):
        return parse_badge_document(self.read_bytes(path))

    def assert_refused(self, code, *args, **kwargs):
        with self.assertRaises(BadgeDocumentError) as caught:
            write_badge_document(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertIn(code, str(caught.exception))
        return caught.exception


class WritesOneWholeDocument(WriterTestCase):
    def test_writes_the_eight_keys_of_the_projection(self):
        result = self.write()
        document = self.read_document()
        self.assertTrue(result.written)
        assert_rows(self, (
            ('frozenset(document)', self.assertEqual, lambda: frozenset(document), lambda: DOCUMENT_KEYS),
            ("document['status']", self.assertEqual, lambda: document['status'], lambda: 'ok'),
            ("document['reason']", self.assertEqual, lambda: document['reason'], lambda: 'none'),
            ("document['counts']", self.assertEqual, lambda: document['counts'], lambda: {MAIL: 2, FILES: 1}),
            ("document['total']", self.assertEqual, lambda: document['total'], lambda: 3),
            ("sorted((a['app_id'] for a in document['brea...", self.assertEqual, lambda: sorted((a['app_id'] for a in document['breakdown'])), lambda: [FILES, MAIL]),
        ))

    def test_written_bytes_reparse_through_the_watcher_validator(self):
        result = self.write()
        on_disk = self.read_bytes()
        parsed = parse_badge_document(on_disk)
        self.assertEqual(parsed, result.document)
        self.assertEqual(result.byte_count, len(on_disk))

    def test_document_is_pure_ascii_with_one_object_and_a_newline(self):
        self.write()
        data = self.read_bytes()
        self.assertTrue(data.endswith(b"\n"))
        self.assertTrue(all(byte <= 0x7E for byte in data))
        self.assertIsInstance(json.loads(data.decode("ascii")), dict)

    def test_serialisation_is_deterministic_for_the_same_rows(self):
        first = self.write()
        second = self.write()
        self.assertFalse(second.written)
        self.assertEqual(second.byte_count, first.byte_count)
        self.assertEqual(self.read_document(), first.document)

    def test_result_names_the_absolute_document_path(self):
        result = self.write()
        self.assertEqual(result.path, os.path.abspath(self.path))
        self.assertIsNone(result.failure)
        self.assertTrue(os.path.isfile(result.path))

    def test_default_path_is_the_watched_filename_in_the_runtime_directory(self):
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.runtime}):
            result = write_badge_document(*rows_and_rendered())
        self.assertEqual(os.path.basename(result.path), DOCUMENT_FILENAME)
        self.assertEqual(os.path.dirname(result.path), os.path.abspath(self.runtime))
        self.assertTrue(os.path.isfile(result.path))

    def test_default_path_falls_back_to_the_system_temporary_directory(self):
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": ""}, clear=False):
            with mock.patch(
                    "canopy_features.notifications.badge_document"
                    ".tempfile.gettempdir",
                    return_value=self.runtime):
                result = write_badge_document(*rows_and_rendered())
        self.assertEqual(os.path.basename(result.path), DOCUMENT_FILENAME)
        self.assertEqual(os.path.dirname(result.path),
                         os.path.abspath(self.runtime))
        self.assertTrue(os.path.isfile(result.path))


class AtomicReplace(WriterTestCase):
    def test_target_is_replaced_from_a_complete_temp_file_in_its_own_directory(self):
        self.write()
        old_bytes = self.read_bytes()
        observed = {}
        real_replace = os.replace

        def spy(source, destination):
            observed["source"] = source
            observed["source_dir"] = os.path.dirname(source)
            observed["destination"] = destination
            with open(source, "rb") as handle:
                observed["source_bytes"] = handle.read()
            with open(destination, "rb") as handle:
                observed["target_before"] = handle.read()
            return real_replace(source, destination)

        changed = [row(MAIL, "mail-1"), row(MAIL, "mail-2", "urgent")]
        changed_rendered = [rendered(MAIL, "mail-1"), rendered(MAIL, "mail-2")]
        with mock.patch("canopy_features.notifications.badge_document.os.replace",
                        side_effect=spy):
            result = self.write(changed, changed_rendered)

        self.assertTrue(result.written)
        self.assertEqual(observed["destination"], os.path.abspath(self.path))
        self.assertEqual(observed["source_dir"], os.path.dirname(self.path))
        # The temp file already held the whole new document...
        self.assertEqual(parse_badge_document(observed["source_bytes"]),
                         result.document)
        # ...while the visible target still held the previous whole document.
        self.assertEqual(observed["target_before"], old_bytes)
        self.assertEqual(self.read_document(), result.document)

    def test_replace_leaves_no_temporary_files_behind(self):
        self.write()
        self.assertEqual(os.listdir(self.runtime), [DOCUMENT_FILENAME])
        self.write(bad_rows(), [])
        self.assertEqual(os.listdir(self.runtime), [DOCUMENT_FILENAME])

    def test_a_failed_replace_keeps_the_previous_document_and_cleans_up(self):
        first = self.write()
        old_bytes = self.read_bytes()
        with mock.patch(
                "canopy_features.notifications.badge_document.os.replace",
                side_effect=OSError(errno.ENOSPC, "no space")):
            with self.assertRaises(BadgeDocumentError) as caught:
                self.write([row(MAIL, "mail-1")], [rendered(MAIL, "mail-1")])
        assert_rows(self, (
            ('caught.exception.code', self.assertEqual, lambda: caught.exception.code, lambda: CODE_WRITE_FAILED),
            ('self.read_bytes()', self.assertEqual, lambda: self.read_bytes(), lambda: old_bytes),
            ('self.read_document()', self.assertEqual, lambda: self.read_document(), lambda: first.document),
            ('os.listdir(self.runtime)', self.assertEqual, lambda: os.listdir(self.runtime), lambda: [DOCUMENT_FILENAME]),
        ))

    def test_document_mode_is_0600(self):
        if os.name != "posix":
            self.skipTest("POSIX mode bits; Windows has ACLs, not 0600")
        self.write()
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_reader_thread_never_observes_a_partial_document(self):
        if os.name != "posix":
            self.skipTest("concurrent replace semantics are POSIX here")
        self.write()
        small = [row(MAIL, "mail-1")]
        small_rendered = [rendered(MAIL, "mail-1")]
        failures = []
        stop = threading.Event()

        def reader():
            while not stop.is_set():
                try:
                    data = self.read_bytes()
                except FileNotFoundError:
                    continue
                try:
                    parse_badge_document(data)
                except BadgeDocumentError as exc:
                    failures.append(exc.code)
                    return

        thread = threading.Thread(target=reader)
        thread.start()
        try:
            for index in range(40):
                if index % 2:
                    self.write()
                else:
                    self.write(small, small_rendered)
        finally:
            stop.set()
            thread.join(10)
        self.assertEqual(failures, [])


class ChangeDetection(WriterTestCase):
    def test_unchanged_document_keeps_its_inode_and_mtime(self):
        self.write()
        before = os.stat(self.path)
        time.sleep(0.02)
        result = self.write()
        after = os.stat(self.path)
        self.assertFalse(result.written)
        self.assertEqual(after.st_ino, before.st_ino)
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(after.st_size, before.st_size)

    def test_comparison_is_on_bytes_not_mtime(self):
        self.write()
        # Move the mtime without changing content: an mtime-based writer would
        # rewrite here, a byte-based one must not.
        os.utime(self.path, (time.time() + 60, time.time() + 60))
        touched = os.stat(self.path)
        result = self.write()
        after = os.stat(self.path)
        self.assertFalse(result.written)
        self.assertEqual(after.st_ino, touched.st_ino)
        self.assertEqual(after.st_mtime_ns, touched.st_mtime_ns)

    def test_changed_document_replaces_the_inode_and_content(self):
        self.write()
        before = os.stat(self.path)
        result = self.write(*([row(MAIL, "mail-1")], [rendered(MAIL, "mail-1")]))
        after = os.stat(self.path)
        self.assertTrue(result.written)
        self.assertNotEqual(after.st_ino, before.st_ino)
        self.assertEqual(self.read_document()["total"], 1)

    def test_a_foreign_document_with_the_same_bytes_is_still_left_alone(self):
        self.write()
        document = self.read_document()
        os.unlink(self.path)
        with open(self.path, "wb") as handle:
            handle.write(serialize_badge_document(document))
        before = os.stat(self.path)
        result = self.write()
        after = os.stat(self.path)
        self.assertFalse(result.written)
        self.assertEqual(after.st_ino, before.st_ino)


class AbsenceOnFailure(WriterTestCase):
    def test_failed_build_writes_absent_with_the_reason(self):
        result = self.write(bad_rows(), [])
        document = self.read_document()
        self.assertTrue(result.written)
        assert_rows(self, (
            ("document['status']", self.assertEqual, lambda: document['status'], lambda: 'absent'),
            ("document['reason']", self.assertEqual, lambda: document['reason'], lambda: REASON_BUILD_FAILED),
            ("document['status_line']", self.assertEqual, lambda: document['status_line'], lambda: STATUS_LINE_BUILD_FAILED),
            ("document['counts']", self.assertEqual, lambda: document['counts'], lambda: {}),
            ("document['total']", self.assertEqual, lambda: document['total'], lambda: 0),
            ("document['notices']", self.assertEqual, lambda: document['notices'], lambda: [REASON_BUILD_FAILED]),
            ('result.failure', self.assertEqual, lambda: result.failure, lambda: 'invalid-app-id'),
        ))

    def test_failed_build_replaces_the_last_good_document(self):
        good = self.write()
        self.assertEqual(self.read_document()["status"], "ok")
        self.write(bad_rows(), [])
        document = self.read_document()
        self.assertEqual(document["status"], "absent")
        self.assertEqual(document["total"], 0)
        self.assertNotEqual(document, good.document)

    def test_absent_document_passes_the_watcher_validator(self):
        data = serialize_badge_document(absent_badge_document())
        self.assertEqual(parse_badge_document(data), absent_badge_document())

    def test_absent_write_is_skipped_when_the_file_is_already_absent(self):
        self.write(bad_rows(), [])
        before = os.stat(self.path)
        result = self.write(bad_rows(), [])
        after = os.stat(self.path)
        self.assertFalse(result.written)
        self.assertEqual(after.st_ino, before.st_ino)
        self.assertEqual(result.failure, "invalid-app-id")

    def test_absent_document_for_excess_rows_names_the_model_code(self):
        rows = [row(MAIL, "identity-%d" % index) for index in range(501)]
        result = self.write(rows, [])
        document = self.read_document()
        self.assertEqual(document["status"], "absent")
        self.assertEqual(result.failure, "too-many-rows")


class RefusedPaths(WriterTestCase):
    def test_path_outside_the_runtime_directory_is_refused(self):
        other = tempfile.mkdtemp(prefix="canopy-badge-elsewhere-")
        self.addCleanup(shutil.rmtree, other, True)
        target = os.path.join(other, DOCUMENT_FILENAME)
        with self.assertRaises(BadgeDocumentError) as caught:
            self.write(path=target)
        self.assertEqual(caught.exception.code, CODE_OUTSIDE_RUNTIME_DIR)
        self.assertFalse(os.path.exists(target))

    def test_relative_escape_is_refused(self):
        target = os.path.join(self.runtime, "..", "elsewhere", DOCUMENT_FILENAME)
        self.assert_refused(CODE_OUTSIDE_RUNTIME_DIR,
                            *rows_and_rendered(), path=target)

    def test_document_name_other_than_the_watched_one_is_refused(self):
        target = os.path.join(self.runtime, "other-badge-document.json")
        with self.assertRaises(BadgeDocumentError) as caught:
            self.write(path=target)
        self.assertEqual(caught.exception.code, CODE_WRONG_FILENAME)
        self.assertFalse(os.path.exists(target))

    def test_symlinked_document_path_is_refused(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no symlink support")
        outside = tempfile.mkdtemp(prefix="canopy-badge-symlink-")
        self.addCleanup(shutil.rmtree, outside, True)
        victim = os.path.join(outside, "victim.json")
        with open(victim, "wb") as handle:
            handle.write(b"{}")
        try:
            os.symlink(victim, self.path)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation needs a privilege this host lacks")
        with self.assertRaises(BadgeDocumentError) as caught:
            self.write()
        self.assertEqual(caught.exception.code, CODE_SYMLINK_PATH)
        self.assertIn(CODE_SYMLINK_PATH, str(caught.exception))
        self.assertEqual(self.read_bytes(victim), b"{}")

    def test_a_directory_on_the_document_path_is_refused(self):
        os.mkdir(self.path)
        with self.assertRaises(BadgeDocumentError) as caught:
            self.write()
        self.assertEqual(caught.exception.code, CODE_NOT_REGULAR_FILE)

    def test_missing_runtime_directory_is_named(self):
        missing = os.path.join(self.runtime, "does-not-exist")
        with self.assertRaises(BadgeDocumentError) as caught:
            write_badge_document(*rows_and_rendered(), runtime_dir=missing)
        self.assertEqual(caught.exception.code, CODE_RUNTIME_DIR_ABSENT)
        self.assertIn(CODE_RUNTIME_DIR_ABSENT, str(caught.exception))

    def test_runtime_directory_that_is_a_file_is_named(self):
        not_a_directory = os.path.join(self.runtime, "file-not-dir")
        with open(not_a_directory, "wb") as handle:
            handle.write(b"x")
        with self.assertRaises(BadgeDocumentError) as caught:
            write_badge_document(*rows_and_rendered(), runtime_dir=not_a_directory)
        self.assertEqual(caught.exception.code, CODE_RUNTIME_DIR_NOT_A_DIRECTORY)

    def test_unwritable_runtime_directory_is_named(self):
        with mock.patch(
                "canopy_features.notifications.badge_document.tempfile.mkstemp",
                side_effect=PermissionError(errno.EACCES, "denied")):
            with self.assertRaises(BadgeDocumentError) as caught:
                self.write()
        self.assertEqual(caught.exception.code, CODE_RUNTIME_DIR_UNWRITABLE)
        self.assertIn(CODE_RUNTIME_DIR_UNWRITABLE, str(caught.exception))

    def test_unwritable_directory_mode_is_named_on_posix(self):
        if os.name != "posix" or os.geteuid() == 0:
            self.skipTest("POSIX non-root mode bits are required")
        os.chmod(self.runtime, 0o500)
        self.addCleanup(os.chmod, self.runtime, 0o700)
        try:
            self.write()
        except BadgeDocumentError as exc:
            self.assertEqual(exc.code, CODE_RUNTIME_DIR_UNWRITABLE)
        else:
            self.skipTest("this filesystem still allows writes in mode 0500")


class WatcherValidator(WriterTestCase):
    """The writer's parser is the watcher's parser, reason for reason."""

    def document(self):
        self.write()
        return self.read_document()

    def rejected(self, document):
        with self.assertRaises(BadgeDocumentError) as caught:
            parse_badge_document(serialize_badge_document(document))
        return caught.exception.code

    def test_missing_key_is_key_set(self):
        document = self.document()
        document.pop("notices")
        self.assertEqual(self.rejected(document), CODE_KEY_SET)

    def test_extra_key_is_key_set(self):
        document = self.document()
        document["tally"] = 1
        self.assertEqual(self.rejected(document), CODE_KEY_SET)

    def test_non_object_json_is_refused(self):
        with self.assertRaises(BadgeDocumentError) as caught:
            parse_badge_document(b"[1,2,3]")
        self.assertEqual(caught.exception.code, CODE_NOT_A_JSON_OBJECT)

    def test_non_ascii_bytes_are_refused(self):
        with self.assertRaises(BadgeDocumentError) as caught:
            parse_badge_document('{"status":"ok"}'.encode("utf-8") + b"\xc3\xa9")
        self.assertEqual(caught.exception.code, CODE_NOT_ASCII)

    def test_oversize_document_is_refused(self):
        data = b" " * (MAX_DOCUMENT_BYTES + 1)
        with self.assertRaises(BadgeDocumentError) as caught:
            parse_badge_document(data)
        self.assertEqual(caught.exception.code, CODE_FILE_TOO_LARGE)

    def test_unknown_status_is_refused(self):
        document = self.document()
        document["status"] = "maybe"
        self.assertEqual(self.rejected(document), CODE_BAD_STATUS)

    def test_counts_that_do_not_sum_are_refused(self):
        document = self.document()
        document["total"] = 9
        self.assertEqual(self.rejected(document), CODE_COUNTS_DO_NOT_SUM)

    def test_non_integer_total_is_refused(self):
        document = self.document()
        document["total"] = 3.5
        self.assertEqual(self.rejected(document), CODE_BAD_TOTAL)

    def test_boolean_count_is_not_an_integer(self):
        document = self.document()
        document["counts"][MAIL] = True
        self.assertEqual(self.rejected(document), CODE_BAD_COUNT)

    def test_invalid_application_id_is_refused(self):
        document = self.document()
        document["counts"] = {"bad id": 3}
        self.assertEqual(self.rejected(document), CODE_BAD_APP_ID)

    def test_counts_that_are_not_an_object_are_refused(self):
        document = self.document()
        document["counts"] = []
        self.assertEqual(self.rejected(document), CODE_BAD_COUNTS)

    def test_ok_document_carrying_a_refusal_is_refused(self):
        document = self.document()
        document["status_line"] = "something went wrong"
        self.assertEqual(self.rejected(document), CODE_OK_WITH_A_REFUSAL)

    def test_degraded_document_with_counts_is_refused(self):
        document = absent_badge_document()
        document["counts"] = {MAIL: 1}
        document["total"] = 1
        document["breakdown"] = [{"app_id": MAIL, "unread": 1,
                                  "urgent": 0, "suppressed": 0}]
        self.assertEqual(self.rejected(document), CODE_DEGRADED_WITHOUT_REASON)

    def test_duplicate_application_in_breakdown_is_refused(self):
        document = self.document()
        document["breakdown"].append(dict(document["breakdown"][0]))
        self.assertEqual(self.rejected(document), CODE_DUPLICATE_APP)

    def test_urgent_greater_than_unread_is_refused(self):
        document = self.document()
        entry = document["breakdown"][0]
        entry["urgent"] = entry["unread"] + 1
        self.assertEqual(self.rejected(document), CODE_BAD_BREAKDOWN_ENTRY)

    def test_counts_not_matching_the_breakdown_are_refused(self):
        document = self.document()
        # Still sums to total, but no longer the breakdown's per-app counts.
        document["counts"] = {MAIL: document["total"]}
        self.assertEqual(self.rejected(document), CODE_COUNTS_NOT_THE_PROJECTION)

    def test_multiline_notice_is_refused(self):
        document = self.document()
        document["notices"] = ["one\ntwo"]
        self.assertEqual(self.rejected(document), CODE_BAD_NOTICES)

    def test_breakdown_entry_missing_a_key_is_refused(self):
        document = self.document()
        document["breakdown"][0].pop("suppressed")
        self.assertEqual(self.rejected(document), CODE_BAD_BREAKDOWN_ENTRY)

    def test_projection_key_set_is_shared_with_the_model(self):
        from canopy_features.notifications.badge_model import (
            AppBadge, build_badge)
        view = build_badge(*rows_and_rendered())
        self.assertEqual(frozenset(view.as_dict()), DOCUMENT_KEYS)
        self.assertEqual(frozenset(AppBadge("app", 1, 0, 0).as_dict()), BADGE_KEYS)

    def test_refusal_tokens_match_the_compiled_watcher_when_present(self):
        """If the C++ watcher has landed, its reason tokens must match ours.

        The watcher lives in ``prototype/classic/main.cpp`` on its own branch
        (#1003); this branch is based on the integration trunk, where it may not
        be present yet. When it is, every token below must appear in the C++
        source, so the two validators cannot drift into different vocabularies.
        """
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        source_path = os.path.join(root, "prototype", "classic", "main.cpp")
        try:
            with open(source_path, "r", encoding="utf-8", errors="replace") as handle:
                source = handle.read()
        except OSError:
            self.skipTest("main.cpp is not readable in this checkout")
        if "NotificationBadgePublisher" not in source:
            self.skipTest("the badge publisher (#1003) is not on this base")
        for code in (CODE_FILE_TOO_LARGE, CODE_NOT_ASCII, CODE_NOT_A_JSON_OBJECT,
                     CODE_KEY_SET, CODE_BAD_STATUS, CODE_BAD_TOTAL, CODE_BAD_COUNTS,
                     CODE_BAD_APP_ID, CODE_BAD_COUNT, CODE_COUNTS_DO_NOT_SUM,
                     CODE_BAD_BREAKDOWN, CODE_DUPLICATE_APP,
                     CODE_COUNTS_NOT_THE_PROJECTION, CODE_BAD_NOTICES,
                     CODE_OK_WITH_A_REFUSAL, CODE_DEGRADED_WITHOUT_REASON):
            self.assertIn("QStringLiteral(\"%s\")" % code, source)


if __name__ == "__main__":
    unittest.main()
