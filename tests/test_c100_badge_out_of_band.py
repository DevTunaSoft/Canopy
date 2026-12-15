"""Offline tests for the badge service's out-of-band file check.

The service carries the digest of the last document it published. That digest
still matches when the watched file is deleted, replaced by another writer or
truncated, so the tick would skip forever while the dock showed the wrong
count. These tests drive a real file through a real atomic writer and prove
that the service notices the divergence, repairs it, names the reason, and
stops before it fights a second writer forever.

No clock, thread, Qt object or QML is touched. The clock is an ordinary object
and every assertion is about observable behaviour: whether the writer was
called, what is on disk, and what the refresh reports.
"""
import errno
import hashlib
import os
import shutil
import tempfile
import unittest
from unittest import mock

from canopy_features.notifications import badge_service as badge_service_module
from canopy_features.notifications.badge_service import (
    MAX_CONTENDED_REWRITES,
    MAX_PROBE_BYTES,
    REASON_CONTENDED,
    REASON_FILE_MISSING,
    REASON_FILE_MODIFIED,
    REASON_FILE_REPLACED,
    REASON_UNCHANGED,
    BadgeRefreshResult,
    BadgeService,
)
from canopy_features.notifications.badge_tick import document_bytes
from tests.pr1032_assert_support import eqs, eqs3, ins, ins3, trues, trues2, false, false2, isnone, isin, is_, nes

DOCUMENT_NAME = "canopy-classic-notification-badges.json"; FOREIGN = b'{"reason":"another-writer","status":"absent"}\n'

UNSET = object(); MAIL = "org.canopy.mail"; CHAT = "org.canopy.chat"


def ident(label):
    """A stable 64-hex identity, the shape the panel model emits."""
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def row(app, label, urgency=UNSET):
    value = {"app_id": app, "identity": ident(label)}
    if urgency is not UNSET:
        value["urgency"] = urgency
    return value


def one_row(label="m1", app=MAIL):
    return [row(app, label)]


def two_rows():
    return [row(MAIL, "m1"), row(CHAT, "c1")]


def counts(result):
    """The five original per-refresh counters, in a fixed order."""
    return (result.attempted, result.written, result.failed, result.skipped,
            result.refused)


class Clock:
    """A clock the test controls; it counts how often the service reads it."""

    def __init__(self, now=100.0):
        self.now = now; self.reads = 0

    def __call__(self):
        self.reads += 1
        return self.now


class AtomicWriter:
    """A writer that publishes the document's bytes the way #1006 does."""

    def __init__(self):
        self.calls = []; self.writes = 0

    def __call__(self, document, path):
        self.calls.append((document, path)); data = document_bytes(document); seed = "%s.%d.seed" % (path, len(self.calls))
        with open(seed, "wb") as handle:
            handle.write(data)
        os.replace(seed, path); self.writes += 1
        return None

    @property
    def count(self):
        return len(self.calls)

    @property
    def last_document(self):
        return self.calls[-1][0]


class FlakyWriter(AtomicWriter):
    """An atomic writer that raises on selected (1-based) calls."""

    def __init__(self, fail_calls=()):
        super().__init__(); self.fail_calls = set(fail_calls)

    def __call__(self, document, path):
        number = len(self.calls) + 1
        if number in self.fail_calls:
            self.calls.append((document, path))
            raise OSError("disk full")
        return super().__call__(document, path)


class RecordingWriter:
    """A writer that records the call and persists nothing (a test double)."""

    def __init__(self):
        self.calls = []

    def __call__(self, document, path):
        self.calls.append((document, path))

    @property
    def count(self):
        return len(self.calls)


class OutOfBandTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="canopy-badge-oob-"); self.addCleanup(shutil.rmtree, self.directory, True); self.path = os.path.join(self.directory, DOCUMENT_NAME); self.clock = Clock(); self.writer = AtomicWriter()
        self.service = BadgeService(clock=self.clock, writer=self.writer,
                                    path=self.path)

    # -- file surgery -----------------------------------------------------
    def publish(self, rows=None):
        return self.service.refresh(one_row() if rows is None else rows, None)

    def read_bytes(self):
        with open(self.path, "rb") as handle:
            return handle.read()

    def write_in_place(self, data, advance=1.0):
        """Truncate and rewrite the existing file, keeping its inode."""
        with open(self.path, "wb") as handle:
            handle.write(data)
        self.advance_mtime(advance)

    def replace_with(self, data):
        """Atomically swap a different file onto the path (new inode)."""
        seed = self.path + ".replacement"
        with open(seed, "wb") as handle:
            handle.write(data)
        os.replace(seed, self.path)

    def advance_mtime(self, seconds=1.0):
        stat = os.stat(self.path)
        os.utime(self.path, ns=(stat.st_atime_ns,
                               stat.st_mtime_ns + int(seconds * 1e9)))

    def ensure_missing(self):
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass


class MissingFileTests(OutOfBandTestCase):
    def _check_MissingFileTests_test_a_deleted_file_is_republished(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); os.unlink(self.path)

            result = self.publish()

            eqs(self, (lambda: result.reason, lambda: REASON_FILE_MISSING), (lambda: result.written, lambda: 1), (lambda: self.writer.count, lambda: 2)); self.assertTrue(os.path.exists(self.path))
    def _check_MissingFileTests_test_the_repaired_file_holds_the_document_that_was_published(self, case):
        with self.subTest(case=case):
            self.setUp()
            first = self.publish(); os.unlink(self.path)

            self.publish()

            eqs(self, (lambda: self.read_bytes(), lambda: document_bytes(self.writer.calls[0][0])), (lambda: self.service.last_digest, lambda: first.digest))
    def _check_MissingFileTests_test_a_repair_keeps_the_same_digest_and_counts_as_one_write(self, case):
        with self.subTest(case=case):
            self.setUp()
            first = self.publish(); os.unlink(self.path)

            result = self.publish()

            with self.subTest(case="test_a_repair_keeps_the_same_digest"):
                self.assertEqual(result.digest, first.digest)
            with self.subTest(case="test_a_repair_counts_as_one_write_and_no_skip"):
                eqs(self, (lambda: counts(result), lambda: (1, 1, 0, 0, 0)), (lambda: result.outcome, lambda: "written"), (lambda: result.contended, lambda: 0))
    def _check_MissingFileTests_test_a_missing_file_is_named_in_the_log_line(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); os.unlink(self.path)

            line = self.publish().log_line()

            ins(self, (lambda: "reason=file-missing", lambda: line), (lambda: "contended=0", lambda: line))
    def test_folded_MissingFileTests(self):
        self._check_MissingFileTests_test_a_deleted_file_is_republished("test_a_deleted_file_is_republished")
        self._check_MissingFileTests_test_the_repaired_file_holds_the_document_that_was_published("test_the_repaired_file_holds_the_document_that_was_published")
        self._check_MissingFileTests_test_a_repair_keeps_the_same_digest_and_counts_as_one_write("test_a_repair_keeps_the_same_digest_and_counts_as_one_write")
        self._check_MissingFileTests_test_a_missing_file_is_named_in_the_log_line("test_a_missing_file_is_named_in_the_log_line")


class IdenticalBytesTests(OutOfBandTestCase):
    def _check_IdenticalBytesTests_test_a_replacement_with_identical_bytes_is_not_rewritten(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); ours = self.read_bytes(); self.replace_with(ours)

            result = self.publish()

            eqs(self, (lambda: self.writer.count, lambda: 1), (lambda: result.reason, lambda: REASON_UNCHANGED), (lambda: result.skipped, lambda: 1), (lambda: result.contended, lambda: 0))
    def _check_IdenticalBytesTests_test_an_identical_replacement_is_adopted_for_the_fast_path(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.replace_with(self.read_bytes())
            self.publish()  # adopts the replacement's identity

            with mock.patch.object(
                    badge_service_module, "_read_bytes",
                    wraps=badge_service_module._read_bytes) as read:
                result = self.publish()

            eqs(self, (lambda: read.call_count, lambda: 0), (lambda: result.skipped, lambda: 1), (lambda: self.writer.count, lambda: 1))
    def _check_IdenticalBytesTests_test_an_identical_replacement_keeps_the_digest(self, case):
        with self.subTest(case=case):
            self.setUp()
            first = self.publish(); self.replace_with(self.read_bytes())

            result = self.publish()

            eqs(self, (lambda: result.digest, lambda: first.digest), (lambda: self.service.last_digest, lambda: first.digest))
    def _check_IdenticalBytesTests_test_an_identical_replacement_does_not_lose_the_file(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); ours = self.read_bytes(); self.replace_with(ours)

            self.publish()

            self.assertEqual(self.read_bytes(), ours)
    def test_folded_IdenticalBytesTests(self):
        self._check_IdenticalBytesTests_test_a_replacement_with_identical_bytes_is_not_rewritten("test_a_replacement_with_identical_bytes_is_not_rewritten")
        self._check_IdenticalBytesTests_test_an_identical_replacement_is_adopted_for_the_fast_path("test_an_identical_replacement_is_adopted_for_the_fast_path")
        self._check_IdenticalBytesTests_test_an_identical_replacement_keeps_the_digest("test_an_identical_replacement_keeps_the_digest")
        self._check_IdenticalBytesTests_test_an_identical_replacement_does_not_lose_the_file("test_an_identical_replacement_does_not_lose_the_file")


class MtimeOnlyTests(OutOfBandTestCase):
    def test_mtime_only_observations(self):
        with self.subTest(case="test_a_touched_file_is_not_rewritten"):
            self.setUp()
            self.publish(); self.advance_mtime()
            result = self.publish()
            eqs(self, (lambda: self.writer.count, lambda: 1), (lambda: result.reason, lambda: REASON_UNCHANGED), (lambda: result.skipped, lambda: 1))
        with self.subTest(case="test_a_touched_file_is_adopted_for_the_fast_path"):
            self.setUp()
            self.publish(); self.advance_mtime(); self.publish()  # reads once, sees identical bytes, adopts the mtime
            with mock.patch.object(badge_service_module, "_read_bytes", wraps=badge_service_module._read_bytes) as read:
                self.publish()
            self.assertEqual(read.call_count, 0)
        with self.subTest(case="test_a_touch_alone_never_calls_the_writer"):
            self.setUp()
            self.publish()
            for _ in range(3):
                self.advance_mtime(0.5); self.publish()
            self.assertEqual(self.writer.count, 1)


class ReplacedFileTests(OutOfBandTestCase):
    def _check_ReplacedFileTests_test_a_different_document_at_the_path_is_replaced(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.replace_with(FOREIGN)

            result = self.publish()

            eqs(self, (lambda: result.reason, lambda: REASON_FILE_REPLACED), (lambda: result.written, lambda: 1), (lambda: self.read_bytes(), lambda: document_bytes(self.writer.calls[0][0])))
    def _check_ReplacedFileTests_test_a_same_length_foreign_document_is_replaced(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); ours = self.read_bytes(); foreign = b"X" * len(ours); self.replace_with(foreign)

            result = self.publish()

            eqs(self, (lambda: result.reason, lambda: REASON_FILE_REPLACED), (lambda: self.writer.count, lambda: 2), (lambda: self.read_bytes(), lambda: ours))
    def _check_ReplacedFileTests_test_a_replacement_is_named_in_the_log_line(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.replace_with(FOREIGN)

            self.assertIn("reason=file-replaced", self.publish().log_line())
    def _check_ReplacedFileTests_test_a_replacement_that_arrives_with_a_row_change_writes_once(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.replace_with(FOREIGN)

            result = self.publish(two_rows())

            eqs(self, (lambda: self.writer.count, lambda: 2), (lambda: result.reason, lambda: "changed"), (lambda: result.written, lambda: 1), (lambda: self.read_bytes(), lambda: document_bytes(self.writer.last_document)))
    def test_folded_ReplacedFileTests(self):
        self._check_ReplacedFileTests_test_a_different_document_at_the_path_is_replaced("test_a_different_document_at_the_path_is_replaced")
        self._check_ReplacedFileTests_test_a_same_length_foreign_document_is_replaced("test_a_same_length_foreign_document_is_replaced")
        self._check_ReplacedFileTests_test_a_replacement_is_named_in_the_log_line("test_a_replacement_is_named_in_the_log_line")
        self._check_ReplacedFileTests_test_a_replacement_that_arrives_with_a_row_change_writes_once("test_a_replacement_that_arrives_with_a_row_change_writes_once")


class ModifiedFileTests(OutOfBandTestCase):
    def _check_ModifiedFileTests_test_a_truncated_file_is_modified_and_repaired(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.write_in_place(b'{"status":')

            result = self.publish()

            eqs(self, (lambda: result.reason, lambda: REASON_FILE_MODIFIED), (lambda: result.written, lambda: 1))
    def _check_ModifiedFileTests_test_a_truncated_file_is_restored_whole(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); ours = self.read_bytes(); self.write_in_place(ours[: len(ours) // 3])

            self.publish()

            self.assertEqual(self.read_bytes(), ours)
    def _check_ModifiedFileTests_test_a_same_size_in_place_edit_is_detected(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); ours = self.read_bytes(); self.write_in_place(b"Y" * len(ours))

            result = self.publish()

            eqs(self, (lambda: result.reason, lambda: REASON_FILE_MODIFIED), (lambda: self.writer.count, lambda: 2), (lambda: self.read_bytes(), lambda: ours))
    def _check_ModifiedFileTests_test_an_in_place_edit_is_named_in_the_log_line(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.write_in_place(FOREIGN)

            self.assertIn("reason=file-modified", self.publish().log_line())
    def _check_ModifiedFileTests_test_an_empty_file_is_modified_and_repaired(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.write_in_place(b"")

            result = self.publish()

            self.assertEqual(result.reason, REASON_FILE_MODIFIED); self.assertTrue(self.read_bytes())
    def test_folded_ModifiedFileTests(self):
        self._check_ModifiedFileTests_test_a_truncated_file_is_modified_and_repaired("test_a_truncated_file_is_modified_and_repaired")
        self._check_ModifiedFileTests_test_a_truncated_file_is_restored_whole("test_a_truncated_file_is_restored_whole")
        self._check_ModifiedFileTests_test_a_same_size_in_place_edit_is_detected("test_a_same_size_in_place_edit_is_detected")
        self._check_ModifiedFileTests_test_an_in_place_edit_is_named_in_the_log_line("test_an_in_place_edit_is_named_in_the_log_line")
        self._check_ModifiedFileTests_test_an_empty_file_is_modified_and_repaired("test_an_empty_file_is_modified_and_repaired")


class FastPathTests(OutOfBandTestCase):
    def _check_FastPathTests_test_an_unchanged_refresh_reads_no_file(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish()

            with mock.patch.object(
                    badge_service_module, "_read_bytes",
                    wraps=badge_service_module._read_bytes) as read:
                result = self.publish()

            eqs(self, (lambda: read.call_count, lambda: 0), (lambda: self.writer.count, lambda: 1), (lambda: result.skipped, lambda: 1))
    def _check_FastPathTests_test_an_unchanged_refresh_hashes_no_bytes(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish()

            with mock.patch.object(
                    badge_service_module, "_digest_bytes",
                    wraps=badge_service_module._digest_bytes) as digest:
                self.publish()

            self.assertEqual(digest.call_count, 0)
    def _check_FastPathTests_test_an_unchanged_refresh_never_calls_the_writer(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish()

            for _ in range(5):
                self.publish()

            self.assertEqual(self.writer.count, 1)
    def _check_FastPathTests_test_a_clock_change_does_not_perturb_the_fast_path(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.clock.now = 999.0

            with mock.patch.object(
                    badge_service_module, "_read_bytes",
                    wraps=badge_service_module._read_bytes) as read:
                result = self.publish()

            eqs(self, (lambda: read.call_count, lambda: 0), (lambda: result.reason, lambda: REASON_UNCHANGED))
    def _check_FastPathTests_test_a_file_larger_than_the_watcher_ceiling_is_replaced_unread(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish()

            self.replace_with(b"Z" * (MAX_PROBE_BYTES + 1))

            sizes = []; original = badge_service_module._read_bytes

            def guarded_read(path):
                sizes.append(os.path.getsize(path))
                return original(path)

            with mock.patch.object(
                    badge_service_module, "_read_bytes", side_effect=guarded_read):
                result = self.publish()

            # The oversized file is rejected by the size gate; the only read is the
            # post-write verification, and by then the file holds our document.
            eqs(self, (lambda: [size for size in sizes if size > MAX_PROBE_BYTES], lambda: []), (lambda: result.reason, lambda: REASON_FILE_REPLACED), (lambda: self.writer.count, lambda: 2))
    def test_folded_FastPathTests(self):
        self._check_FastPathTests_test_an_unchanged_refresh_reads_no_file("test_an_unchanged_refresh_reads_no_file")
        self._check_FastPathTests_test_an_unchanged_refresh_hashes_no_bytes("test_an_unchanged_refresh_hashes_no_bytes")
        self._check_FastPathTests_test_an_unchanged_refresh_never_calls_the_writer("test_an_unchanged_refresh_never_calls_the_writer")
        self._check_FastPathTests_test_a_clock_change_does_not_perturb_the_fast_path("test_a_clock_change_does_not_perturb_the_fast_path")
        self._check_FastPathTests_test_a_file_larger_than_the_watcher_ceiling_is_replaced_unread("test_a_file_larger_than_the_watcher_ceiling_is_replaced_unread")


class ContentionTests(OutOfBandTestCase):
    def fight(self, rounds):
        """Let a foreign writer take the file, then refresh once per round."""
        for _ in range(rounds):
            self.write_in_place(FOREIGN); self.publish()

    def _check_ContentionTests_test_repairs_are_bounded_then_reported_contended(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.fight(MAX_CONTENDED_REWRITES)

            self.write_in_place(FOREIGN); result = self.publish()

            eqs(self, (lambda: result.reason, lambda: REASON_CONTENDED), (lambda: result.contended, lambda: 1), (lambda: result.attempted, lambda: 0), (lambda: result.skipped, lambda: 1))
    def _check_ContentionTests_test_a_contended_service_stops_writing(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.fight(MAX_CONTENDED_REWRITES); writes_before = self.writer.writes

            self.write_in_place(FOREIGN)
            for _ in range(4):
                self.publish()

            self.assertEqual(self.writer.writes, writes_before)
    def _check_ContentionTests_test_contended_leaves_the_foreign_file_untouched(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.fight(MAX_CONTENDED_REWRITES); self.write_in_place(FOREIGN); before = self.read_bytes(); before_stat = os.stat(self.path)

            self.publish()

            eqs(self, (lambda: self.read_bytes(), lambda: before), (lambda: os.stat(self.path).st_mtime_ns, lambda: before_stat.st_mtime_ns))
    def _check_ContentionTests_test_the_bound_is_exact(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.fight(MAX_CONTENDED_REWRITES); self.assertEqual(self.writer.writes, 1 + MAX_CONTENDED_REWRITES)

            self.write_in_place(FOREIGN); self.publish()

            self.assertEqual(self.writer.writes, 1 + MAX_CONTENDED_REWRITES)
    def _check_ContentionTests_test_a_clean_observation_clears_contention(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); ours = self.read_bytes(); self.fight(MAX_CONTENDED_REWRITES); self.write_in_place(FOREIGN); self.assertEqual(self.publish().reason, REASON_CONTENDED)

            self.replace_with(ours)      # the file is ours again
            recovered = self.publish()   # observes it, clears the count

            self.assertEqual(recovered.reason, REASON_UNCHANGED); writes_before = self.writer.writes; self.write_in_place(FOREIGN); repaired = self.publish()

            eqs(self, (lambda: repaired.reason, lambda: REASON_FILE_MODIFIED), (lambda: self.writer.writes, lambda: writes_before + 1))
    def _check_ContentionTests_test_a_row_change_still_writes_while_contended(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.fight(MAX_CONTENDED_REWRITES); self.write_in_place(FOREIGN); self.assertEqual(self.publish().reason, REASON_CONTENDED); writes_before = self.writer.writes

            result = self.publish(two_rows())

            eqs(self, (lambda: result.reason, lambda: "changed"), (lambda: result.written, lambda: 1), (lambda: self.writer.writes, lambda: writes_before + 1))
    def _check_ContentionTests_test_contended_is_named_in_the_log_line(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.fight(MAX_CONTENDED_REWRITES); self.write_in_place(FOREIGN)

            line = self.publish().log_line()

            ins(self, (lambda: "reason=contended", lambda: line), (lambda: "contended=1", lambda: line), (lambda: "attempted=0", lambda: line))
    def test_folded_ContentionTests(self):
        self._check_ContentionTests_test_repairs_are_bounded_then_reported_contended("test_repairs_are_bounded_then_reported_contended")
        self._check_ContentionTests_test_a_contended_service_stops_writing("test_a_contended_service_stops_writing")
        self._check_ContentionTests_test_contended_leaves_the_foreign_file_untouched("test_contended_leaves_the_foreign_file_untouched")
        self._check_ContentionTests_test_the_bound_is_exact("test_the_bound_is_exact")
        self._check_ContentionTests_test_a_clean_observation_clears_contention("test_a_clean_observation_clears_contention")
        self._check_ContentionTests_test_a_row_change_still_writes_while_contended("test_a_row_change_still_writes_while_contended")
        self._check_ContentionTests_test_contended_is_named_in_the_log_line("test_contended_is_named_in_the_log_line")


class SafetyTests(OutOfBandTestCase):
    def _check_SafetyTests_test_a_writer_that_never_persists_keeps_the_digest_only_behaviour(self, case):
        with self.subTest(case=case):
            self.setUp()
            path = "mem://badge/" + hashlib.sha256(b"x").hexdigest(); writer = RecordingWriter(); service = BadgeService(clock=self.clock, writer=writer, path=path)

            service.refresh(one_row(), None); result = service.refresh(one_row(), None)

            eqs(self, (lambda: writer.count, lambda: 1), (lambda: result.reason, lambda: REASON_UNCHANGED)); self.assertIsNone(result.failure)
    def _check_SafetyTests_test_an_unreadable_file_is_not_rewritten(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); self.write_in_place(b"Q" * len(self.read_bytes()))

            with mock.patch.object(
                    badge_service_module, "_read_bytes",
                    side_effect=PermissionError(errno.EACCES, "denied")):
                result = self.publish()

            eqs(self, (lambda: self.writer.count, lambda: 1), (lambda: result.skipped, lambda: 1)); self.assertIsNone(result.failure)
    def _check_SafetyTests_test_an_unstatable_path_is_not_rewritten(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish()

            with mock.patch.object(
                    badge_service_module.os, "stat",
                    side_effect=PermissionError(errno.EACCES, "denied")):
                result = self.publish()

            eqs(self, (lambda: self.writer.count, lambda: 1), (lambda: result.skipped, lambda: 1)); self.assertIsNone(result.failure)
    def _check_SafetyTests_test_a_failed_repair_write_keeps_the_digest(self, case):
        with self.subTest(case=case):
            self.setUp()
            writer = FlakyWriter(fail_calls={2}); service = BadgeService(clock=self.clock, writer=writer, path=self.path); first = service.refresh(one_row(), None); os.unlink(self.path)

            failed = service.refresh(one_row(), None)

            eqs(self, (lambda: failed.failed, lambda: 1), (lambda: failed.digest, lambda: first.digest)); self.assertFalse(os.path.exists(self.path))
    def _check_SafetyTests_test_failed_repairs_do_not_consume_the_contention_bound(self, case):
        with self.subTest(case=case):
            self.setUp()
            writer = FlakyWriter(fail_calls={2, 3, 4}); service = BadgeService(clock=self.clock, writer=writer, path=self.path); service.refresh(one_row(), None)

            for _ in range(MAX_CONTENDED_REWRITES):
                self.ensure_missing(); self.assertEqual(service.refresh(one_row(), None).failed, 1)

            self.ensure_missing(); recovered = service.refresh(one_row(), None)

            eqs(self, (lambda: recovered.reason, lambda: REASON_FILE_MISSING), (lambda: recovered.written, lambda: 1), (lambda: recovered.contended, lambda: 0))
    def _check_SafetyTests_test_a_repair_returns_a_result_and_never_raises(self, case):
        with self.subTest(case=case):
            self.setUp()
            self.publish(); os.unlink(self.path)

            result = self.publish()

            self.assertIsInstance(result, BadgeRefreshResult); self.assertTrue(result.ok)
    def test_folded_SafetyTests(self):
        self._check_SafetyTests_test_a_writer_that_never_persists_keeps_the_digest_only_behaviour("test_a_writer_that_never_persists_keeps_the_digest_only_behaviour")
        self._check_SafetyTests_test_an_unreadable_file_is_not_rewritten("test_an_unreadable_file_is_not_rewritten")
        self._check_SafetyTests_test_an_unstatable_path_is_not_rewritten("test_an_unstatable_path_is_not_rewritten")
        self._check_SafetyTests_test_a_failed_repair_write_keeps_the_digest("test_a_failed_repair_write_keeps_the_digest")
        self._check_SafetyTests_test_failed_repairs_do_not_consume_the_contention_bound("test_failed_repairs_do_not_consume_the_contention_bound")
        self._check_SafetyTests_test_a_repair_returns_a_result_and_never_raises("test_a_repair_returns_a_result_and_never_raises")


class TwoServiceTests(OutOfBandTestCase):
    def _check_TwoServiceTests_test_identical_documents_converge_without_a_second_write(self, case):
        with self.subTest(case=case):
            self.setUp()
            writer_b = AtomicWriter()
            service_b = BadgeService(clock=self.clock, writer=writer_b,
                                     path=self.path)
            self.publish()
            service_b.refresh(one_row(), None)   # same bytes, new inode

            first_again = self.publish(); second_again = service_b.refresh(one_row(), None)

            eqs(self, (lambda: first_again.skipped, lambda: 1), (lambda: second_again.skipped, lambda: 1), (lambda: self.writer.count, lambda: 1), (lambda: writer_b.count, lambda: 1))
    def _check_TwoServiceTests_test_a_second_service_publishing_a_different_document_is_repaired(self, case):
        with self.subTest(case=case):
            self.setUp()
            writer_b = AtomicWriter()
            service_b = BadgeService(clock=self.clock, writer=writer_b,
                                     path=self.path)
            self.publish(); service_b.refresh(two_rows(), None)

            result = self.publish()

            # This is the case #1027 pinned as a known hole: the first service
            # used to skip and leave the second service's count on the dock.
            eqs(self, (lambda: result.reason, lambda: REASON_FILE_REPLACED), (lambda: result.written, lambda: 1), (lambda: self.writer.count, lambda: 2), (lambda: self.read_bytes(), lambda: document_bytes(self.writer.calls[0][0])), (lambda: self.writer.last_document["total"], lambda: 1))
    def test_folded_TwoServiceTests(self):
        self._check_TwoServiceTests_test_identical_documents_converge_without_a_second_write("test_identical_documents_converge_without_a_second_write")
        self._check_TwoServiceTests_test_a_second_service_publishing_a_different_document_is_repaired("test_a_second_service_publishing_a_different_document_is_repaired")


if __name__ == "__main__":
    unittest.main()
