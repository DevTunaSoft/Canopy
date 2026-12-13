"""Offline tests for the badge service, the tick's only caller.

No file, clock, thread, Qt object or QML is touched. The writer is a recording
callable and the clock is an ordinary object, so every assertion is about the
contract: when the writer is called, what it is called with, what the service
remembers, and what it reports for one tick.

Sibling cases that differ only in their input are rows of one table, and each
row's label is the method name it used to carry, so a failure still names the
case. A row that needs its own service memory calls ``setUp`` first, exactly as
the separate method it replaces did.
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

# The two phases a first write and a no-op refresh always report.
INITIAL = ((1, 1, 0, 0, 0), "initial", "written", None, None, True)
UNCHANGED = ((0, 0, 0, 1, 0), REASON_UNCHANGED, "skipped", None, None, True)
REFUSED = ((1, 1, 0, 0, 1), "refused", "written", "invalid-app-id", None, True)


def ident(label):
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def row(app, label, urgency=UNSET):
    value = {"app_id": app, "identity": ident(label)}
    if urgency is not UNSET:
        value["urgency"] = urgency
    return value


def one_row(label="m1", app=MAIL, urgency=UNSET):
    return [row(app, label, urgency)]


def raising_clock():
    raise RuntimeError("no clock")


def phase(result):
    """Counters in their fixed order, then reason, outcome, names and ``ok``."""
    return ((result.attempted, result.written, result.failed, result.skipped,
             result.refused), result.reason, result.outcome, result.refusal,
            result.failure, result.ok)


def absent_literal():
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
    def __init__(self, now=100.0):
        self.now, self.reads = now, 0

    def __call__(self):
        self.reads += 1
        return self.now


class RecordingWriter:
    def __init__(self):
        self.calls = []

    def __call__(self, document, path):
        self.calls.append((document, path))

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
    def __init__(self, error=None, fail_calls=None):
        super().__init__()
        self.error = error or OSError("unwritable runtime directory")
        self.fail_calls = fail_calls

    def __call__(self, document, path):
        number = len(self.calls) + 1
        self.calls.append((document, path))
        if self.fail_calls is None or number in self.fail_calls:
            raise self.error


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        # A unique path per test keeps every service's memory its own.
        self.path = "mem://badge/" + uuid.uuid4().hex
        self.clock = Clock()
        self.writer = RecordingWriter()
        self.service = BadgeService(clock=self.clock, writer=self.writer,
                                    path=self.path)

    def publish(self, rows, dismissed=None, now=None):
        if now is not None:
            self.clock.now = now
        return self.service.refresh(rows, dismissed)


class FirstWriteTests(ServiceTestCase):
    def test_the_first_write_is_the_projected_document_at_the_given_path(self):
        result = self.publish(one_row())
        document = self.writer.last_document

        self.assertEqual(phase(result), INITIAL)
        self.assertEqual(self.writer.count, 1)
        self.assertEqual(
            (self.writer.calls[0][1], self.service.path, document["status"],
             document["total"], document["counts"]),
            (self.path, self.path, "ok", 1, {MAIL: 1}))
        self.assertEqual(
            (result.digest, self.service.last_digest),
            (document_digest(document), document_digest(document)))


class SkipTests(ServiceTestCase):
    # One row per former method: every step after the first changes no written byte.
    NO_WRITE_ROWS = (
        ("test_identical_refresh_writes_nothing",
         tuple((one_row(), None, None) for _ in range(2))),
        ("test_a_dismissal_that_changes_nothing_does_not_write",
         ((one_row(), None, None), (one_row(), {ident("not-here")}, None))),
        ("test_a_clock_change_alone_does_not_write",
         ((one_row(), None, None), (one_row(), None, 999.0))),
        ("test_repeated_identical_refreshes_stay_quiet",
         tuple((one_row(), None, None) for _ in range(6))),
    )

    def test_an_unchanged_projection_writes_nothing(self):
        for label, steps in self.NO_WRITE_ROWS:
            with self.subTest(label):
                self.setUp()
                results = [self.publish(*step) for step in steps]

                self.assertEqual([phase(r) for r in results],
                                 [INITIAL] + [UNCHANGED] * (len(steps) - 1))
                self.assertEqual(self.writer.count, 1)
                self.assertEqual({r.digest for r in results}, {results[0].digest})
                self.assertEqual(self.service.last_digest, results[0].digest)


class ChangeTests(ServiceTestCase):
    # One row per former method: first rows, second rows, dismissal, the phase
    # the second refresh reports, the write count, the written total and the
    # urgent count the second document must carry.
    WRITE_ROWS = (
        ("test_a_changed_row_writes", one_row(),
         one_row() + [row(CHAT, "c1")], None,
         ((1, 1, 0, 0, 0), "changed", "written", None, None, True), 2, 2, None),
        ("test_a_removed_row_writes",
         [row(MAIL, "m1"), row(CHAT, "c1")], one_row(), None,
         ((1, 1, 0, 0, 0), "changed", "written", None, None, True), 2, 1, None),
        ("test_a_dismissal_writes", one_row(), one_row(), {ident("m1")},
         ((1, 1, 0, 0, 0), "dismissal", "written", None, None, True),
         2, 0, None),
        ("test_an_urgency_change_writes", one_row(urgency="normal"),
         one_row(urgency="urgent"), None,
         ((1, 1, 0, 0, 0), "changed", "written", None, None, True), 2, 1, 1),
        ("test_empty_rows_write_once_then_skip", [], [], None,
         UNCHANGED, 1, 0, None),
    )

    def test_a_changed_projection_writes_once(self):
        for (label, first, second, dismissed, expected,
             writes, total, urgent) in self.WRITE_ROWS:
            with self.subTest(label):
                self.setUp()
                self.assertEqual(phase(self.publish(first)), INITIAL)
                result = self.publish(second, dismissed)

                self.assertEqual(phase(result), expected)
                self.assertEqual((self.writer.count,
                                  self.writer.last_document["total"],
                                  self.writer.last_document["status"]),
                                 (writes, total, "ok"))
                if urgent is not None:
                    self.assertEqual(
                        self.writer.last_document["breakdown"][0]["urgent"],
                        urgent)


class ClockTests(ServiceTestCase):
    # One row per former method: whether the clock raises, the record, the clock
    # value per refresh, the writes, the totals each write carried, and reason.
    CLOCK_ROWS = (
        ("test_a_future_timestamped_dismissal_is_not_applied", False,
         {"identity": ident("m1"), "at": 200.0}, (None,), 1, (1,), "initial"),
        ("test_the_clock_makes_the_dismissal_due", False,
         {"identity": ident("m1"), "at": 200.0}, (None, 200.0), 2, (1, 0),
         "dismissal"),
        ("test_a_raising_clock_does_not_raise_into_the_caller", True,
         {"identity": ident("m1")}, (None,), 1, (0,), "dismissal"),
    )

    def test_the_clock_value_decides_each_refresh(self):
        for label, broken, record, nows, writes, totals, reason in self.CLOCK_ROWS:
            with self.subTest(label):
                self.setUp()
                if broken:
                    self.service = BadgeService(raising_clock, self.writer,
                                                self.path)
                results = [self.publish(one_row(), record, now) for now in nows]

                # One clock read per refresh, whether or not the tick writes.
                self.assertEqual(self.clock.reads, 0 if broken else len(nows))
                self.assertEqual(self.writer.count, writes)
                self.assertEqual([document["total"]
                                  for document, _ in self.writer.calls], list(totals))
                self.assertEqual((results[-1].reason, results[-1].attempted),
                                 (reason, 1))


class RefusalTests(ServiceTestCase):
    def test_a_refusal_writes_the_absent_document_once(self):
        refused_first = self.publish([row("bad app!", "m1")])
        good = self.publish(one_row())
        refused = self.publish([row("bad app!", "m1")])
        refused_again = self.publish([row("bad app!", "m1")])

        self.assertEqual(
            [phase(r) for r in (refused_first, good, refused, refused_again)],
            [REFUSED,
             ((1, 1, 0, 0, 0), "changed", "written", None, None, True),
             REFUSED, UNCHANGED])
        self.assertEqual(self.writer.calls[0][0], absent_literal())
        self.assertEqual((self.writer.count, refused.digest != good.digest),
                         (3, True))
        self.assertEqual(self.writer.last_document["status"], "absent")


class WriterFailureTests(ServiceTestCase):
    def test_a_writer_exception_is_reported_with_its_named_code(self):
        for label, error, name in (
                ("test_a_writer_exception_is_reported_not_raised",
                 None, "OSError"),
                ("test_a_writer_exception_uses_its_named_code",
                 CodedError("no space"), "disk-full")):
            with self.subTest(label):
                writer = FailingWriter(error=error)
                service = BadgeService(self.clock, writer, self.path)
                result = service.refresh(one_row(), None)

                self.assertIsInstance(result, BadgeRefreshResult)
                self.assertEqual(phase(result), ((1, 0, 1, 0, 0), "initial",
                                                 "failed", None, name, False))

    def test_a_failed_write_keeps_the_digest_and_is_retried(self):
        writer = FailingWriter(fail_calls={1, 3})
        service = BadgeService(self.clock, writer, self.path)
        changed = one_row() + [row(CHAT, "c1")]

        failed = service.refresh(one_row(), None)      # first write fails
        written = service.refresh(one_row(), None)     # same document retried
        failed_again = service.refresh(changed, None)  # a good digest, then fails
        retried = service.refresh(changed, None)       # the failed document again

        self.assertEqual((failed.failed, failed.digest), (1, None))
        self.assertEqual((written.attempted, written.written), (1, 1))
        self.assertEqual((failed_again.failed, failed_again.digest,
                          retried.written, retried.digest != written.digest,
                          writer.count), (1, written.digest, 1, True, 4))


class CounterTests(ServiceTestCase):
    def test_counters_are_exact_for_each_phase(self):
        phases = [
            self.publish(one_row()),                                    # initial
            self.publish(one_row()),                                    # identical
            self.publish(one_row() + [row(CHAT, "c1")]),                # changed
            self.publish(one_row() + [row(CHAT, "c1")], {ident("m1")}),  # dismissal
            self.publish([row("bad app!", "m1")]),                      # refusal
            self.publish([row("bad app!", "m1")]),                      # repeat
        ]

        # ``attempted`` is a writer call: it is written plus failed, always.
        self.assertEqual([(phase(r)[0], r.reason,
                           r.attempted == r.written + r.failed) for r in phases], [
            ((1, 1, 0, 0, 0), "initial", True),
            ((0, 0, 0, 1, 0), REASON_UNCHANGED, True),
            ((1, 1, 0, 0, 0), "changed", True),
            ((1, 1, 0, 0, 0), "dismissal", True),
            ((1, 1, 0, 0, 1), "refused", True),
            ((0, 0, 0, 1, 0), REASON_UNCHANGED, True),
        ])


class LogLineTests(ServiceTestCase):
    # One row per former method: the path to write to, then fragments the line
    # must carry. A hostile path must also come out escaped, on one line.
    LINE_ROWS = (
        ("test_log_line_is_one_line_naming_the_path_and_every_counter", None,
         ("badge-refresh", "outcome=written", "reason=initial", "attempted=1",
          "written=1", "failed=0", "skipped=0", "refused=0")),
        ("test_log_line_escapes_a_hostile_path",
         "mem://badge/with space/\nline/\u00e9", ("\\n", "with space")),
    )

    def test_a_written_log_line_is_one_line_naming_path_and_counters(self):
        for label, path, fragments in self.LINE_ROWS:
            with self.subTest(label):
                self.setUp()
                writer = RecordingWriter()
                service = BadgeService(self.clock, writer, path or self.path)
                line = service.refresh(one_row(), None).log_line()

                self.assertEqual((line.count("\n"), line.count("\r")), (0, 0))
                for fragment in fragments:
                    self.assertIn(fragment, line)
                if path is None:
                    self.assertIn("path=" + self.path, line)
                else:
                    self.assertNotIn("\u00e9", line)

    def test_a_skip_log_line_names_the_skip(self):
        self.publish(one_row())
        line = self.publish(one_row()).log_line()

        for fragment in ("outcome=skipped", "skipped=1", "attempted=0"):
            self.assertIn(fragment, line)

    def test_failure_log_line_names_the_failure(self):
        writer = FailingWriter()
        service = BadgeService(self.clock, writer, self.path)

        line = service.refresh(one_row(), None).log_line()

        for fragment in ("outcome=failed", "failed=1", "failure=OSError"):
            self.assertIn(fragment, line)


class MultiServiceTests(ServiceTestCase):
    def test_a_second_service_does_not_change_the_first_digest(self):
        writer_a, writer_b = RecordingWriter(), RecordingWriter()
        service_a = BadgeService(self.clock, writer_a, self.path)
        service_b = BadgeService(self.clock, writer_b, self.path)

        first = service_a.refresh(one_row(), None)
        second = service_b.refresh([row(MAIL, "m1"), row(CHAT, "c1")], None)
        again = service_a.refresh(one_row(), None)

        # B published a different document; A's memory is untouched, so A
        # skips. The file is B's document until A's rows change: this is the
        # one case in which the dock can still show a count A did not publish.
        self.assertEqual(
            (writer_a.count, writer_b.count, again.skipped, again.digest,
             service_a.last_digest, service_b.last_digest,
             writer_b.last_document["total"]),
            (1, 1, 1, first.digest, first.digest, second.digest, 2))
        self.assertNotEqual(service_a.last_digest, service_b.last_digest)

    def test_a_new_service_starts_with_its_own_memory(self):
        # One row per former method: whether the second service gets a path of
        # its own, and whether its rows match the first service's.
        rows = (
            ("test_a_second_service_starts_with_its_own_memory", False),
            ("test_services_over_different_paths_are_independent", True),
        )
        for label, other_path in rows:
            with self.subTest(label):
                self.setUp()
                self.service.refresh(one_row(), None)
                path_b = ("mem://badge/" + uuid.uuid4().hex
                          if other_path else self.path)
                rows_b = ([row(MAIL, "m1"), row(CHAT, "c1")]
                          if other_path else one_row())
                writer_b = RecordingWriter()
                service_b = BadgeService(self.clock, writer_b, path_b)
                first_b = service_b.refresh(rows_b, None)

                # Construction does not inherit or clear A's digest; B proposes
                # its own first write, and A still skips its unchanged refresh.
                self.assertEqual((first_b.attempted, writer_b.count,
                                  self.writer.count,
                                  self.service.refresh(one_row(), None).skipped,
                                  service_b.refresh(rows_b, None).skipped),
                                 (1, 1, 1, 1, 1))


class ErrorPathTests(ServiceTestCase):
    def test_a_hostile_row_set_publishes_absence(self):
        class HostileRows(list):
            def __iter__(self):
                raise RuntimeError("hostile rows")

        result = self.service.refresh(HostileRows(), None)

        # badge_tick already turns a hostile row set into an absent document;
        # the service publishes it and names the failure rather than raising.
        self.assertIsInstance(result, BadgeRefreshResult)
        self.assertEqual(phase(result), ((1, 1, 0, 0, 1), "refused", "written",
                                         "RuntimeError", None, True))
        self.assertEqual(self.writer.last_document["status"], "absent")

    def test_a_tick_exception_is_reported_not_raised(self):
        with mock.patch(
                "canopy_features.notifications.badge_service.tick",
                side_effect=RuntimeError("tick broke")):
            result = self.service.refresh(one_row(), None)

        self.assertIsInstance(result, BadgeRefreshResult)
        self.assertEqual(phase(result)[:2], ((0, 0, 0, 1, 0), REASON_ERROR))
        self.assertEqual((result.outcome, result.failure),
                         ("error", "RuntimeError"))
        self.assertEqual(self.writer.count, 0)


if __name__ == "__main__":
    unittest.main()
