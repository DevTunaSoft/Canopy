"""Offline tests for the pure badge tick.

No file, clock, thread, Qt object or QML is touched. ``now`` is an ordinary
number (or an ordinary object, for the incomparable-clock case), and the only
state carried between calls is the digest the test itself passes back in.
"""
import hashlib
import json
import unittest
from collections.abc import Mapping

from canopy_features.notifications.badge_tick import (
    MAX_WRITES_PER_TICK,
    REASON_BUILD_FAILED,
    REASON_CHANGED,
    REASON_DISMISSAL,
    REASON_INITIAL,
    REASON_REFUSED,
    STATUS_LINE_BUILD_FAILED,
    BadgeTickError,
    TickDecision,
    document_bytes,
    document_digest,
    tick,
)

import importlib.util

if importlib.util.find_spec(
        "canopy_features.notifications.badge_document") is None:
    BADGE_DOCUMENT = None  # #1006 is a separate, currently unmerged slice.
else:
    from canopy_features.notifications import badge_document as BADGE_DOCUMENT

UNSET = object()
MAIL = "org.canopy.mail"
CHAT = "org.canopy.chat"


def ident(label):
    """A stable 64-hex identity, the shape the panel model emits."""
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def row(app, label, urgency=UNSET):
    value = {"app_id": app, "identity": ident(label) if label else label}
    if urgency is not UNSET:
        value["urgency"] = urgency
    return value


def one_row(label="m1", app=MAIL, urgency=UNSET):
    return [row(app, label, urgency)]


def absent_literal():
    """The refused-build document pinned by badge_document (#1006)."""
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


class TriggerTests(unittest.TestCase):
    """Every material change proposes exactly one write the first time."""

    def test_initial_tick_writes_the_projected_document(self):
        decision = tick(one_row(), None, 100.0)
        self.assertIsInstance(decision, TickDecision)
        self.assertEqual(decision.reason, REASON_INITIAL)
        self.assertEqual(decision.document["status"], "ok")
        self.assertEqual(decision.document["total"], 1)
        self.assertEqual(decision.document["counts"], {MAIL: 1})
        self.assertEqual(len(decision.digest), 64)

    def test_new_row_writes(self):
        first = tick(one_row(), None, 100.0)
        second = tick(one_row() + [row(MAIL, "m2")], None, 100.0,
                      last_digest=first.digest)
        self.assertIsNotNone(second)
        self.assertEqual(second.reason, REASON_CHANGED)
        self.assertEqual(second.document["total"], 2)
        self.assertNotEqual(second.digest, first.digest)

    def test_removed_row_writes(self):
        first = tick(one_row() + [row(MAIL, "m2")], None, 100.0)
        second = tick(one_row(), None, 100.0, last_digest=first.digest)
        self.assertIsNotNone(second)
        self.assertEqual(second.document["total"], 1)
        self.assertNotEqual(second.digest, first.digest)

    def test_urgency_change_writes(self):
        first = tick(one_row(urgency="normal"), None, 100.0)
        second = tick(one_row(urgency="urgent"), None, 100.0,
                      last_digest=first.digest)
        self.assertIsNotNone(second)
        self.assertEqual(second.document["breakdown"][0]["urgent"], 1)

    def test_badge_state_change_writes(self):
        first = tick(one_row(), None, 100.0)
        # The row moves to another application: same identity, other badge.
        second = tick([row(CHAT, "m1")], None, 100.0,
                      last_digest=first.digest)
        self.assertIsNotNone(second)
        self.assertEqual(second.document["counts"], {CHAT: 1})
        self.assertNotEqual(second.digest, first.digest)

    def test_read_state_change_writes(self):
        rows = one_row()
        first = tick(rows, None, 100.0)
        second = tick(rows, None, 100.0, last_digest=first.digest,
                      read_state={ident("m1"): True})
        self.assertIsNotNone(second)
        self.assertEqual(second.document["counts"], {})
        self.assertEqual(second.document["total"], 0)

    def test_dismissal_writes(self):
        first = tick(one_row(), None, 100.0)
        second = tick(one_row(), {ident("m1")}, 100.0,
                      last_digest=first.digest)
        self.assertIsNotNone(second)
        self.assertEqual(second.reason, REASON_DISMISSAL)
        self.assertEqual(second.dismissal_applied, 1)
        self.assertEqual(second.document["total"], 0)

    def test_dismissing_the_last_row_writes_an_ok_zero(self):
        decision = tick(one_row(), [ident("m1")], 100.0)
        self.assertEqual(decision.document["status"], "ok")
        self.assertEqual(decision.document["reason"], "none")
        self.assertEqual(decision.document["total"], 0)

    def test_empty_rows_writes_once_then_stops(self):
        first = tick([], None, 100.0)
        self.assertIsNotNone(first)
        self.assertEqual(first.document["status"], "ok")
        self.assertEqual(first.document["total"], 0)
        second = tick([], None, 100.0, last_digest=first.digest)
        self.assertIsNone(second)

    def test_urgency_does_not_outrank_a_count_in_total(self):
        rows = [row(MAIL, "m1", "urgent"), row(CHAT, "c1")]
        decision = tick(rows, None, 100.0)
        self.assertEqual(decision.document["total"], 2)
        self.assertEqual(decision.document["counts"],
                         {MAIL: 1, CHAT: 1})


class NoWriteTests(unittest.TestCase):
    """An unchanged projection is never written again."""

    def test_identical_projection_returns_none(self):
        first = tick(one_row(), None, 100.0)
        second = tick(one_row(), None, 100.0, last_digest=first.digest)
        self.assertIsNone(second)

    def test_same_inputs_twice_does_nothing_the_second_time(self):
        inputs = (one_row() + [row(CHAT, "c1")], {ident("other")}, 100.0)
        first = tick(*inputs)
        self.assertIsNotNone(first)
        self.assertIsNone(tick(*inputs, last_digest=first.digest))

    def test_clock_alone_does_not_write(self):
        first = tick(one_row(), None, 100.0)
        later = tick(one_row(), None, 10_000.0, last_digest=first.digest)
        self.assertIsNone(later)

    def test_repeated_dismissal_does_not_write(self):
        first = tick(one_row(), {ident("m1")}, 100.0)
        again = tick(one_row(), {ident("m1")}, 100.0,
                     last_digest=first.digest)
        self.assertIsNone(again)

    def test_no_write_carries_no_document(self):
        first = tick(one_row(), None, 100.0)
        self.assertIsNone(tick(one_row(), None, 100.0,
                               last_digest=first.digest))

    def test_none_result_is_not_an_empty_document(self):
        first = tick([], None, 100.0)
        decision = tick([], None, 100.0, last_digest=first.digest)
        self.assertIsNone(decision)
        self.assertFalse(isinstance(decision, Mapping))


class RefusalTests(unittest.TestCase):
    """A build refusal publishes absence, not the last good count."""

    def test_invalid_app_id_writes_absent(self):
        decision = tick([row("not an app", "m1")], None, 100.0)
        self.assertEqual(decision.reason, REASON_REFUSED)
        self.assertEqual(decision.refusal, "invalid-app-id")
        self.assertEqual(decision.document, absent_literal())

    def test_missing_identity_writes_absent(self):
        decision = tick([{"app_id": MAIL}], None, 100.0)
        self.assertEqual(decision.refusal, "missing-identity")
        self.assertEqual(decision.document["status"], "absent")

    def test_non_sequence_rows_writes_absent(self):
        decision = tick(object(), None, 100.0)
        self.assertEqual(decision.refusal, "bad-rows")
        self.assertEqual(decision.document["status"], "absent")

    def test_hostile_mapping_row_writes_absent(self):
        class HostileRow(dict):
            def get(self, key, default=None):
                raise RuntimeError("hostile field")

        decision = tick([HostileRow()], None, 100.0)
        self.assertEqual(decision.refusal, "invalid-app-id")
        self.assertEqual(decision.document["status"], "absent")

    def test_hostile_row_sequence_writes_absent(self):
        class HostileRows(list):
            def __iter__(self):
                raise RuntimeError("hostile length")

        decision = tick(HostileRows([row(MAIL, "m1")]), None, 100.0)
        self.assertEqual(decision.refusal, "RuntimeError")
        self.assertEqual(decision.document, absent_literal())

    def test_too_many_rows_writes_absent(self):
        rows = [row(MAIL, "m%d" % index) for index in range(501)]
        decision = tick(rows, None, 100.0)
        self.assertEqual(decision.refusal, "too-many-rows")
        self.assertEqual(decision.document["status"], "absent")

    def test_absent_document_is_the_writer_contract(self):
        decision = tick([row("bad app!", "m1")], None, 100.0)
        self.assertEqual(decision.document, absent_literal())
        self.assertEqual(tuple(decision.document),
                         ("status", "reason", "status_line", "total",
                          "counts", "breakdown", "unrendered", "notices"))
        data = document_bytes(decision.document)
        self.assertTrue(all(byte < 0x7F for byte in data))

    def test_refusal_replaces_a_previous_ok_document(self):
        good = tick(one_row(), None, 100.0)
        refused = tick([row(MAIL, "m1"), row("bad app!", "m2")], None,
                       100.0, last_digest=good.digest)
        self.assertIsNotNone(refused)
        self.assertEqual(refused.reason, REASON_REFUSED)
        self.assertEqual(refused.document["total"], 0)
        self.assertEqual(refused.document["counts"], {})
        self.assertNotEqual(refused.digest, good.digest)

    def test_identical_absent_document_is_not_written_again(self):
        first = tick([row("bad app!", "m1")], None, 100.0)
        again = tick([row("bad app!", "m1")], None, 100.0,
                     last_digest=first.digest)
        self.assertIsNone(again)


class DismissalInputTests(unittest.TestCase):
    """Every documented dismissal shape is applied, and only when due."""

    DISMISSAL_SHAPE_ROWS = (
        ("test_set_of_identities", lambda: {ident("m1")}, 0),
        ("test_mapping_of_identity_to_true", lambda: {ident("m1"): True}, 0),
        ("test_mapping_false_does_not_dismiss", lambda: {ident("m1"): False}, 1),
        ("test_list_of_records", lambda: [{"identity": ident("m1")}], 0),
        ("test_mapping_record_value_honours_its_clock",
         lambda: {ident("m1"): {"at": 200}}, 1),
    )

    def test_dismissal_shape_rows(self):
        for label, dismissed, expected_total in self.DISMISSAL_SHAPE_ROWS:
            with self.subTest(label):
                decision = tick(one_row(), dismissed(), 100.0)
                self.assertEqual(decision.document["total"], expected_total)

    def test_store_like_handle(self):
        class Store:
            def __init__(self, dismissed):
                self._dismissed = set(dismissed)

            def is_dismissed(self, identity):
                return identity in self._dismissed

        decision = tick(one_row(), Store([ident("m1")]), 100.0)
        self.assertEqual(decision.document["total"], 0)

    def test_store_that_raises_leaves_the_row_visible(self):
        class BrokenStore:
            def is_dismissed(self, identity):
                raise RuntimeError("store down")

        decision = tick(one_row(), BrokenStore(), 100.0)
        self.assertEqual(decision.document["total"], 1)

    def test_future_dismissal_is_not_applied(self):
        decision = tick(
            one_row(), [{"identity": ident("m1"), "at": 200}], 100.0)
        self.assertEqual(decision.document["total"], 1)

    def test_dismissal_becomes_due_when_now_reaches_it(self):
        record = [{"identity": ident("m1"), "at": 200}]
        before = tick(one_row(), record, 100.0)
        after = tick(one_row(), record, 200.0, last_digest=before.digest)
        self.assertIsNotNone(after)
        self.assertEqual(after.reason, REASON_DISMISSAL)
        self.assertEqual(after.document["total"], 0)

    def test_incomparable_clock_applies_the_record(self):
        class OddClock:
            pass

        decision = tick(
            one_row(), [{"identity": ident("m1"), "at": 200}], OddClock())
        self.assertEqual(decision.document["total"], 0)

    def test_mapping_record_value_honours_its_clock(self):
        decision = tick(
            one_row(), {ident("m1"): {"at": 200}}, 100.0)
        self.assertEqual(decision.document["total"], 1)


class StateAndBoundTests(unittest.TestCase):
    """The digest is the only memory and one call writes at most one file."""

    def test_at_most_one_write_per_tick(self):
        self.assertEqual(MAX_WRITES_PER_TICK, 1)
        decision = tick(
            [row(MAIL, "m1"), row(CHAT, "c1"), row(MAIL, "m2")],
            None, 100.0)
        self.assertIsInstance(decision.document, dict)
        self.assertNotIsInstance(decision.document, list)

    def test_digest_is_the_sha256_of_the_written_bytes(self):
        decision = tick(one_row(), None, 100.0)
        expected = hashlib.sha256(
            document_bytes(decision.document)).hexdigest()
        self.assertEqual(decision.digest, expected)
        self.assertEqual(decision.digest,
                         document_digest(decision.document))

    def test_digest_is_deterministic(self):
        first = tick(one_row(), None, 100.0)
        second = tick(one_row(), None, 999.0)
        self.assertEqual(first.digest, second.digest)

    def test_no_hidden_state_between_calls(self):
        first = tick(one_row(), None, 100.0)
        # Without the digest the tick must decide again from scratch.
        again = tick(one_row(), None, 100.0)
        self.assertIsNotNone(again)
        self.assertEqual(again.digest, first.digest)
        # And a different projection is still seen even though the first
        # call was not "remembered".
        changed = tick(one_row("m2", CHAT), None, 100.0)
        self.assertNotEqual(changed.digest, first.digest)

    def test_repeated_unchanged_ticks_stay_quiet(self):
        decision = tick(one_row(), None, 100.0)
        digest = decision.digest
        for _ in range(5):
            self.assertIsNone(
                tick(one_row(), None, 100.0, last_digest=digest))

    def test_decision_unpacks_as_document_and_reason(self):
        decision = tick(one_row(), None, 100.0)
        document, reason = decision
        self.assertEqual(document, decision.document)
        self.assertEqual(reason, decision.reason)
        self.assertEqual(decision.as_tuple(),
                         (decision.document, decision.reason))

    def test_last_digest_may_be_positional(self):
        first = tick(one_row(), None, 100.0)
        self.assertIsNone(tick(one_row(), None, 100.0, first.digest))

    def test_bad_last_digest_is_named(self):
        with self.assertRaises(BadgeTickError) as caught:
            tick(one_row(), None, 100.0, last_digest=object())
        self.assertEqual(caught.exception.code, "bad-last-digest")

    def test_empty_last_digest_means_first_tick(self):
        decision = tick(one_row(), None, 100.0, last_digest="")
        self.assertIsNotNone(decision)
        self.assertEqual(decision.reason, REASON_INITIAL)


class ProjectionContractTests(unittest.TestCase):
    """The returned document is exactly what the writer and watcher accept."""

    def test_ok_document_has_the_eight_keys_and_round_trips(self):
        decision = tick(one_row(), None, 100.0)
        self.assertEqual(
            tuple(decision.document),
            ("status", "reason", "status_line", "total", "counts",
             "breakdown", "unrendered", "notices"))
        data = document_bytes(decision.document)
        self.assertEqual(json.loads(data), decision.document)
        self.assertTrue(all(byte < 0x7F for byte in data))
        self.assertTrue(data.endswith(b"\n"))

    @unittest.skipIf(BADGE_DOCUMENT is None,
                     "badge_document (#1006) is not on this base")
    def test_serialisation_and_absence_match_the_writer(self):
        decision = tick(one_row(), None, 100.0)
        self.assertEqual(
            document_bytes(decision.document),
            BADGE_DOCUMENT.serialize_badge_document(decision.document))
        refused = tick([row("bad app!", "m1")], None, 100.0)
        self.assertEqual(refused.document,
                         BADGE_DOCUMENT.absent_badge_document())


if __name__ == "__main__":
    unittest.main()
