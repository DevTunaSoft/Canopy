"""Offline tests for the badge service, the tick's only caller.

No file, clock, thread, Qt object or QML is touched. The writer is a recording
callable and the clock is an ordinary object, so every assertion is about the
contract: when the writer is called, what it is called with, what the service
remembers, and what it reports for one tick.
"""
import hashlib
import unittest
import uuid
from unittest import mock

from canopy_features.notifications.badge_service import (
    REASON_ERROR,
    REASON_UNCHANGED,
    BadgeRefreshResult,
    BadgeService,
)
from canopy_features.notifications.badge_tick import document_digest

UNSET = object()
MAIL = "org.canopy.mail"
CHAT = "org.canopy.chat"


def ident(label):
    """A stable 64-hex identity, the shape the panel model emits."""
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def row(app, label, urgency=UNSET):
    value = {"app_id": app, "identity": ident(label)}
    if urgency is not UNSET:
        value["urgency"] = urgency
    return value


def one_row(label="m1", app=MAIL, urgency=UNSET):
    return [row(app, label, urgency)]


def two_rows():
    return [row(MAIL, "m1"), row(CHAT, "c1")]


def counts(result):
    """The five per-refresh counters in a fixed order."""
    return (result.attempted, result.written, result.failed, result.skipped,
            result.refused)


def absent_literal():
    """The refused-build document pinned by badge_tick / badge_document."""
    return {
        "status": "absent",
        "reason": "build-failed",
        "status_line": (
            "Badge unavailable - the badge document could not be built"),
        "total": 0,
        "counts": {},
        "breakdown": [],
        "unrendered": 0,
        "notices": ["build-failed"],
    }


class Clock:
    """A clock the test controls; it counts how often the service reads it."""

    def __init__(self, now=100.0):
        self.now = now
        self.reads = 0

    def __call__(self):
        self.reads += 1
        return self.now


class RecordingWriter:
    """A writer that records ``(document, path)`` and never raises."""

    def __init__(self):
        self.calls = []

    def __call__(self, document, path):
        self.calls.append((document, path))
        return None

    @property
    def count(self):
        return len(self.calls)

    @property
    def last_document(self):
        return self.calls[-1][0]


class CodedError(Exception):
    """An exception carrying the named code a writer would report."""

    code = "disk-full"


class FailingWriter(RecordingWriter):
    """A writer that raises on selected (1-based) calls, then succeeds."""

    def __init__(self, error=None, fail_calls=None):
        super().__init__()
        self.error = error or OSError("unwritable runtime directory")
        self.fail_calls = fail_calls

    def __call__(self, document, path):
        number = len(self.calls) + 1
        self.calls.append((document, path))
        if self.fail_calls is None or number in self.fail_calls:
            raise self.error
        return None


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        # A unique path per test keeps every service's memory its own.
        self.path = "mem://badge/" + uuid.uuid4().hex
        self.clock = Clock()
        self.writer = RecordingWriter()
        self.service = BadgeService(clock=self.clock, writer=self.writer,
                                    path=self.path)


class FirstWriteTests(ServiceTestCase):
    def test_first_refresh_writes_the_projected_document(self):
        result = self.service.refresh(one_row(), None)

        self.assertEqual(self.writer.count, 1)
        self.assertEqual(counts(result), (1, 1, 0, 0, 0))
        self.assertEqual(result.reason, "initial")
        document = self.writer.last_document
        self.assertEqual(document["status"], "ok")
        self.assertEqual(document["total"], 1)
        self.assertEqual(document["counts"], {MAIL: 1})

    def test_path_is_passed_to_the_writer_exactly(self):
        self.service.refresh(one_row(), None)

        self.assertEqual(self.writer.calls[0][1], self.path)
        self.assertEqual(self.service.path, self.path)

    def test_a_successful_write_remembers_the_decision_digest(self):
        result = self.service.refresh(one_row(), None)

        expected = document_digest(self.writer.last_document)
        self.assertEqual(result.digest, expected)
        self.assertEqual(self.service.last_digest, expected)


class SkipTests(ServiceTestCase):
    def test_identical_refresh_writes_nothing(self):
        self.service.refresh(one_row(), None)
        result = self.service.refresh(one_row(), None)

        self.assertEqual(self.writer.count, 1)
        self.assertEqual(counts(result), (0, 0, 0, 1, 0))
        self.assertEqual(result.reason, REASON_UNCHANGED)
        self.assertEqual(result.outcome, "skipped")

    def test_skip_keeps_the_previous_digest(self):
        first = self.service.refresh(one_row(), None)
        second = self.service.refresh(one_row(), None)

        self.assertEqual(second.digest, first.digest)
        self.assertEqual(self.service.last_digest, first.digest)

    def test_repeated_identical_refreshes_stay_quiet(self):
        self.service.refresh(one_row(), None)
        results = [self.service.refresh(one_row(), None) for _ in range(5)]

        self.assertEqual(self.writer.count, 1)
        self.assertTrue(all(r.skipped == 1 for r in results))
        self.assertTrue(all(r.attempted == 0 for r in results))

    def test_a_dismissal_that_changes_nothing_does_not_write(self):
        self.service.refresh(one_row(), None)
        # Dismissing an identity that is not present changes no projected byte.
        result = self.service.refresh(one_row(), {ident("not-here")})

        self.assertEqual(self.writer.count, 1)
        self.assertEqual(result.skipped, 1)

    def test_a_clock_change_alone_does_not_write(self):
        self.service.refresh(one_row(), None)
        self.clock.now = 999.0
        result = self.service.refresh(one_row(), None)

        self.assertEqual(self.writer.count, 1)
        self.assertEqual(result.skipped, 1)


class ChangeTests(ServiceTestCase):
    def test_a_changed_row_writes(self):
        self.service.refresh(one_row(), None)
        result = self.service.refresh(one_row() + [row(CHAT, "c1")], None)

        self.assertEqual(self.writer.count, 2)
        self.assertEqual(result.attempted, 1)
        self.assertEqual(result.reason, "changed")
        self.assertEqual(self.writer.last_document["total"], 2)

    def test_a_removed_row_writes(self):
        self.service.refresh(two_rows(), None)
        result = self.service.refresh(one_row(), None)

        self.assertEqual(self.writer.count, 2)
        self.assertEqual(result.reason, "changed")
        self.assertEqual(self.writer.last_document["total"], 1)

    def test_an_urgency_change_writes(self):
        self.service.refresh(one_row(urgency="normal"), None)
        result = self.service.refresh(one_row(urgency="urgent"), None)

        self.assertEqual(self.writer.count, 2)
        self.assertEqual(result.attempted, 1)
        self.assertEqual(
            self.writer.last_document["breakdown"][0]["urgent"], 1)

    def test_a_dismissal_writes(self):
        self.service.refresh(one_row(), None)
        result = self.service.refresh(one_row(), {ident("m1")})

        self.assertEqual(self.writer.count, 2)
        self.assertEqual(result.reason, "dismissal")
        self.assertEqual(result.refused, 0)
        self.assertEqual(self.writer.last_document["total"], 0)

    def test_empty_rows_write_once_then_skip(self):
        first = self.service.refresh([], None)
        second = self.service.refresh([], None)

        self.assertEqual(self.writer.count, 1)
        self.assertEqual(first.attempted, 1)
        self.assertEqual(second.skipped, 1)
        self.assertEqual(self.writer.last_document["status"], "ok")


class ClockTests(ServiceTestCase):
    def test_a_future_timestamped_dismissal_is_not_applied(self):
        record = {"identity": ident("m1"), "at": 200.0}
        result = self.service.refresh(one_row(), record)

        self.assertEqual(result.attempted, 1)
        self.assertEqual(self.writer.last_document["total"], 1)

    def test_the_clock_makes_the_dismissal_due(self):
        record = {"identity": ident("m1"), "at": 200.0}
        self.service.refresh(one_row(), record)
        self.clock.now = 200.0
        result = self.service.refresh(one_row(), record)

        self.assertEqual(self.writer.count, 2)
        self.assertEqual(result.reason, "dismissal")
        self.assertEqual(self.writer.last_document["total"], 0)

    def test_the_clock_is_read_once_per_refresh(self):
        self.service.refresh(one_row(), None)
        self.service.refresh(one_row(), None)

        self.assertEqual(self.clock.reads, 2)

    def test_a_raising_clock_does_not_raise_into_the_caller(self):
        def broken_clock():
            raise RuntimeError("no clock")

        service = BadgeService(clock=broken_clock, writer=self.writer,
                               path=self.path)
        # ``now=None`` makes tick apply a record rather than lose the dismissal.
        result = service.refresh(one_row(), {"identity": ident("m1")})

        self.assertIsInstance(result, BadgeRefreshResult)
        self.assertEqual(result.attempted, 1)
        self.assertEqual(self.writer.last_document["total"], 0)


class RefusalTests(ServiceTestCase):
    def test_a_refusal_writes_the_absent_document(self):
        result = self.service.refresh([row("bad app!", "m1")], None)

        self.assertEqual(self.writer.count, 1)
        self.assertEqual(self.writer.last_document, absent_literal())
        self.assertEqual(result.attempted, 1)
        self.assertEqual(result.written, 1)

    def test_a_refusal_is_counted_and_named(self):
        result = self.service.refresh([row("bad app!", "m1")], None)

        self.assertEqual(result.reason, "refused")
        self.assertEqual(result.refused, 1)
        self.assertEqual(result.refusal, "invalid-app-id")
        self.assertIsNone(result.failure)

    def test_an_identical_refusal_is_not_rewritten(self):
        self.service.refresh([row("bad app!", "m1")], None)
        result = self.service.refresh([row("bad app!", "m1")], None)

        self.assertEqual(self.writer.count, 1)
        self.assertEqual(counts(result), (0, 0, 0, 1, 0))
        self.assertIsNone(result.refusal)

    def test_a_refusal_after_a_good_document_replaces_it(self):
        first = self.service.refresh(one_row(), None)
        result = self.service.refresh([row("bad app!", "m1")], None)

        self.assertEqual(self.writer.count, 2)
        self.assertNotEqual(result.digest, first.digest)
        self.assertEqual(self.writer.last_document["status"], "absent")


class WriterFailureTests(ServiceTestCase):
    def test_a_writer_exception_is_reported_not_raised(self):
        writer = FailingWriter()
        service = BadgeService(clock=self.clock, writer=writer, path=self.path)

        result = service.refresh(one_row(), None)

        self.assertIsInstance(result, BadgeRefreshResult)
        self.assertEqual(counts(result), (1, 0, 1, 0, 0))
        self.assertEqual(result.outcome, "failed")
        self.assertEqual(result.failure, "OSError")
        self.assertFalse(result.ok)

    def test_a_writer_exception_uses_its_named_code(self):
        writer = FailingWriter(error=CodedError("no space"))
        service = BadgeService(clock=self.clock, writer=writer, path=self.path)

        result = service.refresh(one_row(), None)

        self.assertEqual(result.failure, "disk-full")

    def test_a_failed_write_does_not_advance_the_digest(self):
        writer = FailingWriter(fail_calls={1})
        service = BadgeService(clock=self.clock, writer=writer, path=self.path)

        first = service.refresh(one_row(), None)
        second = service.refresh(one_row(), None)

        self.assertEqual(first.failed, 1)
        self.assertIsNone(first.digest)
        self.assertEqual(second.attempted, 1)
        self.assertEqual(second.written, 1)
        self.assertEqual(writer.count, 2)
        self.assertIsNotNone(service.last_digest)

    def test_a_failure_after_a_good_write_is_retried(self):
        writer = FailingWriter(fail_calls={2})
        service = BadgeService(clock=self.clock, writer=writer, path=self.path)

        first = service.refresh(one_row(), None)
        failed = service.refresh(one_row() + [row(CHAT, "c1")], None)
        retried = service.refresh(one_row() + [row(CHAT, "c1")], None)

        self.assertEqual(writer.count, 3)
        self.assertEqual(failed.failed, 1)
        self.assertEqual(failed.digest, first.digest)
        self.assertEqual(retried.written, 1)
        self.assertNotEqual(retried.digest, first.digest)


class CounterTests(ServiceTestCase):
    def test_counters_are_exact_for_each_phase(self):
        phases = [
            self.service.refresh(one_row(), None),                      # initial
            self.service.refresh(one_row(), None),                      # identical
            self.service.refresh(one_row() + [row(CHAT, "c1")], None),  # changed
            self.service.refresh(one_row() + [row(CHAT, "c1")],
                                 {ident("m1")}),                        # dismissal
            self.service.refresh([row("bad app!", "m1")], None),        # refusal
            self.service.refresh([row("bad app!", "m1")], None),        # repeat
        ]

        self.assertEqual([counts(r) for r in phases], [
            (1, 1, 0, 0, 0),
            (0, 0, 0, 1, 0),
            (1, 1, 0, 0, 0),
            (1, 1, 0, 0, 0),
            (1, 1, 0, 0, 1),
            (0, 0, 0, 1, 0),
        ])
        self.assertEqual(phases[3].reason, "dismissal")
        self.assertEqual(phases[4].reason, "refused")

    def test_attempted_is_written_plus_failed(self):
        phases = [
            self.service.refresh(one_row(), None),
            self.service.refresh(one_row(), None),
            self.service.refresh(two_rows(), None),
        ]

        for result in phases:
            self.assertEqual(result.attempted,
                             result.written + result.failed)

    def test_a_skip_reports_no_attempt(self):
        self.service.refresh(one_row(), None)
        result = self.service.refresh(one_row(), None)

        self.assertEqual(result.attempted, 0)
        self.assertEqual(result.written, 0)
        self.assertEqual(result.failed, 0)
        self.assertEqual(result.skipped, 1)


class LogLineTests(ServiceTestCase):
    def test_log_line_is_one_line_with_counts(self):
        result = self.service.refresh(one_row(), None)
        line = result.log_line()

        self.assertNotIn("\n", line)
        self.assertNotIn("\r", line)
        for fragment in ("badge-refresh", "outcome=written",
                         "attempted=1", "written=1", "failed=0",
                         "skipped=0", "refused=0", "path=" + self.path):
            self.assertIn(fragment, line)

    def test_a_skip_log_line_names_the_skip(self):
        self.service.refresh(one_row(), None)
        line = self.service.refresh(one_row(), None).log_line()

        self.assertIn("outcome=skipped", line)
        self.assertIn("skipped=1", line)
        self.assertIn("attempted=0", line)

    def test_log_line_escapes_a_hostile_path(self):
        path = "mem://badge/with space/\nline/\u00e9"
        service = BadgeService(clock=self.clock, writer=self.writer,
                               path=path)

        line = service.refresh(one_row(), None).log_line()

        self.assertNotIn("\n", line)
        self.assertIn("\\n", line)
        self.assertNotIn("\u00e9", line)

    def test_failure_log_line_names_the_failure(self):
        writer = FailingWriter()
        service = BadgeService(clock=self.clock, writer=writer, path=self.path)

        line = service.refresh(one_row(), None).log_line()

        self.assertIn("outcome=failed", line)
        self.assertIn("failed=1", line)
        self.assertIn("failure=OSError", line)


class MultiServiceTests(ServiceTestCase):
    def test_a_second_service_does_not_change_the_first_digest(self):
        writer_a = RecordingWriter()
        writer_b = RecordingWriter()
        service_a = BadgeService(clock=self.clock, writer=writer_a,
                                 path=self.path)
        service_b = BadgeService(clock=self.clock, writer=writer_b,
                                 path=self.path)

        first = service_a.refresh(one_row(), None)
        second = service_b.refresh(two_rows(), None)
        again = service_a.refresh(one_row(), None)

        # B published a different document; A's memory is untouched, so A
        # skips. The file is B's document until A's rows change: this is the
        # one case in which the dock can still show a count A did not publish.
        self.assertEqual(writer_a.count, 1)
        self.assertEqual(writer_b.count, 1)
        self.assertEqual(again.skipped, 1)
        self.assertEqual(again.digest, first.digest)
        self.assertEqual(service_a.last_digest, first.digest)
        self.assertEqual(service_b.last_digest, second.digest)
        self.assertNotEqual(service_a.last_digest, service_b.last_digest)
        self.assertEqual(writer_b.last_document["total"], 2)

    def test_a_second_service_starts_with_its_own_memory(self):
        service_a = BadgeService(clock=self.clock, writer=self.writer,
                                 path=self.path)
        service_a.refresh(one_row(), None)

        writer_b = RecordingWriter()
        service_b = BadgeService(clock=self.clock, writer=writer_b,
                                 path=self.path)
        first_b = service_b.refresh(one_row(), None)

        # Construction does not inherit or clear A's digest; B proposes its own
        # first write, and A still skips its unchanged refresh.
        self.assertEqual(first_b.attempted, 1)
        self.assertEqual(writer_b.count, 1)
        self.assertEqual(service_a.refresh(one_row(), None).skipped, 1)
        self.assertEqual(self.writer.count, 1)

    def test_services_over_different_paths_are_independent(self):
        other_path = "mem://badge/" + uuid.uuid4().hex
        writer_a = RecordingWriter()
        writer_b = RecordingWriter()
        service_a = BadgeService(clock=self.clock, writer=writer_a,
                                 path=self.path)
        service_b = BadgeService(clock=self.clock, writer=writer_b,
                                 path=other_path)

        service_a.refresh(one_row(), None)
        service_b.refresh(two_rows(), None)

        self.assertEqual(writer_a.count, 1)
        self.assertEqual(writer_b.count, 1)
        self.assertEqual(service_a.refresh(one_row(), None).skipped, 1)
        self.assertEqual(service_b.refresh(two_rows(), None).skipped, 1)


class ErrorPathTests(ServiceTestCase):
    def test_a_hostile_row_set_publishes_absence(self):
        class HostileRows(list):
            def __iter__(self):
                raise RuntimeError("hostile rows")

        result = self.service.refresh(HostileRows(), None)

        # badge_tick already turns a hostile row set into an absent document;
        # the service publishes it and names the failure rather than raising.
        self.assertIsInstance(result, BadgeRefreshResult)
        self.assertEqual(result.reason, "refused")
        self.assertEqual(result.refused, 1)
        self.assertEqual(result.refusal, "RuntimeError")
        self.assertEqual(self.writer.last_document["status"], "absent")

    def test_a_tick_exception_is_reported_not_raised(self):
        with mock.patch(
                "canopy_features.notifications.badge_service.tick",
                side_effect=RuntimeError("tick broke")):
            result = self.service.refresh(one_row(), None)

        self.assertIsInstance(result, BadgeRefreshResult)
        self.assertEqual(result.outcome, "error")
        self.assertEqual(result.reason, REASON_ERROR)
        self.assertEqual(result.failure, "RuntimeError")
        self.assertEqual(result.attempted, 0)
        self.assertEqual(result.skipped, 1)
        self.assertEqual(self.writer.count, 0)


if __name__ == "__main__":
    unittest.main()
