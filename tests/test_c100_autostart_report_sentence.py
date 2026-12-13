"""The autostart report says which files Canopy left alone.

The ownership gate in #1040 split a healthy-but-unreadable ``.desktop`` from
an unsafe one, but the installer's own summary only ever counted refusals.
The distinction lived in the record and not in the sentence a user reads.

Contract proved here:

* three outcomes read differently: adopted, adopted with caution (reason plus
  the fact that Canopy will not manage the file) and refused (reason plus the
  fact that the operation stopped);
* a run with nothing refused and one file adopted with caution is not a clean
  run, and the text says how it differs;
* reporting is read-only: every verdict, digest and disposition is
  byte-identical to #1040's for the same inputs;
* twenty mixed entries stay on one screen, and no outcome is merged into
  another's word or count.

Every case uses in-memory observations or a throwaway directory.
"""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from canopy_features.installer import autostart_consent as autostart

DENIED = "PermissionError: [Errno 13] Permission denied"
CLEAN_TWO = (
    "All 2 entries are healthy and adopted: firefox.desktop, "
    "nemo.desktop; Canopy manages and can remove each one.")
CAUTION_ONE = (
    "Adopted with caution, 1 of 2 entries: thunderbird.desktop (%s); "
    "Canopy left that file exactly as found and will not manage or remove "
    "it." % DENIED)
REFUSED_ONE = (
    "Refused 1 of 1 entry: steam.desktop (symbolic link); the autostart "
    "operation stopped there and Canopy wrote nothing.")
EMPTY = ("No autostart entries were found; nothing was adopted, left "
         "alone or refused.")


def healthy(app_id):
    return autostart.ObservedEntry(app_id, "/usr/bin/" + app_id,
                                   "a" * 64, True)


def unreadable(app_id, reason=DENIED):
    return autostart.ObservedEntry.unreadable(app_id, reason)


def unsafe(app_id, reason="symbolic link"):
    return autostart.ObservedEntry.unsafe(app_id, reason)


def twenty_mixed():
    """Return twenty entries with every outcome present."""
    items = []
    for index in range(20):
        app_id = "app%02d" % index
        if index % 5 == 0:
            reason = (DENIED if index % 10
                      else "OSError: input/output error")
            items.append(unreadable(app_id, reason))
        elif index % 7 == 0:
            reason = ("symbolic link" if index % 2
                      else "content exceeds 8192 byte bound")
            items.append(unsafe(app_id, reason))
        else:
            items.append(healthy(app_id))
    return tuple(items)


def open_root(testcase):
    directory = tempfile.TemporaryDirectory()
    testcase.addCleanup(directory.cleanup)
    return Path(directory.name)


class AdoptedSentenceTests(unittest.TestCase):
    def test_clean_run_sentence_is_exact(self):
        report = autostart.report((healthy("nemo"), healthy("firefox")))
        self.assertEqual(report.text, CLEAN_TWO)

    def test_clean_run_marks_itself_clean(self):
        report = autostart.report((healthy("nemo"), healthy("firefox")))
        self.assertTrue(report.clean)
        self.assertEqual(len(report.sentences), 1)

    def test_clean_run_never_mentions_caution_or_refusal(self):
        report = autostart.report((healthy("nemo"), healthy("firefox")))
        self.assertNotIn("caution", report.text)
        self.assertNotIn("Refused", report.text)


class CautionSentenceTests(unittest.TestCase):
    def setUp(self):
        self.report = autostart.report((healthy("nemo"),
                                        unreadable("thunderbird")))
        self.caution = self.report.sentences[0]

    def test_caution_sentence_is_exact(self):
        self.assertEqual(self.caution, CAUTION_ONE)

    def test_caution_sentence_keeps_the_reason(self):
        self.assertIn(DENIED, self.caution)

    def test_caution_sentence_says_canopy_will_not_manage_it(self):
        self.assertIn("left that file exactly as found", self.caution)
        self.assertIn("will not manage or remove it", self.caution)

    def test_caution_run_is_not_a_clean_run(self):
        self.assertFalse(self.report.clean)
        self.assertNotEqual(self.report.text, CLEAN_TWO)

    def test_caution_run_never_says_every_entry_was_adopted(self):
        self.assertNotIn("All 2 entries", self.report.text)
        self.assertIn("1 of 2 entries", self.caution)

    def test_left_alone_names_every_caution_file(self):
        self.assertEqual(self.report.left_alone,
                         ("thunderbird.desktop",))

    def test_clean_run_leaves_nothing_alone(self):
        clean = autostart.report((healthy("nemo"), healthy("firefox")))
        self.assertEqual(clean.left_alone, ())


class RefusedSentenceTests(unittest.TestCase):
    def setUp(self):
        self.report = autostart.report((unsafe("steam"),))
        self.refused = self.report.sentences[0]

    def test_refused_sentence_is_exact(self):
        self.assertEqual(self.refused, REFUSED_ONE)

    def test_refused_sentence_states_the_reason(self):
        self.assertIn("(symbolic link)", self.refused)

    def test_refused_sentence_says_the_operation_stopped(self):
        self.assertIn("the autostart operation stopped", self.refused)
        self.assertIn("Canopy wrote nothing", self.refused)

    def test_refused_sentence_claims_no_adoption(self):
        self.assertNotIn("adopted", self.refused)
        self.assertEqual(
            self.report.count(autostart.OUTCOME_ADOPTED), 0)
        self.assertFalse(self.report.clean)


class MixedRunTests(unittest.TestCase):
    def setUp(self):
        self.report = autostart.report((
            healthy("nemo"),
            unreadable("thunderbird"),
            unsafe("steam"),))

    def test_mixed_run_has_one_sentence_per_outcome(self):
        self.assertEqual(len(self.report.sentences), 3)
        self.assertTrue(self.report.sentences[0].startswith("Refused"))
        self.assertTrue(
            self.report.sentences[1].startswith("Adopted with caution"))
        self.assertTrue(
            self.report.sentences[2].startswith("Adopted 1 of 3"))

    def test_mixed_run_sentences_are_pairwise_distinct(self):
        sentences = self.report.sentences
        self.assertEqual(len(set(sentences)), 3)

    def test_outcome_counts_partition_the_run(self):
        counts = [self.report.count(outcome)
                  for outcome in (autostart.OUTCOME_ADOPTED,
                                  autostart.OUTCOME_ADOPTED_WITH_CAUTION,
                                  autostart.OUTCOME_REFUSED)]
        self.assertEqual(counts, [1, 1, 1])
        self.assertEqual(sum(counts), len(self.report.entries))

    def test_caution_is_never_counted_as_plain_adoption(self):
        for entry in self.report.entries:
            if entry.filename == "thunderbird.desktop":
                self.assertEqual(
                    entry.outcome,
                    autostart.OUTCOME_ADOPTED_WITH_CAUTION)
        self.assertEqual(
            self.report.count(autostart.OUTCOME_ADOPTED), 1)

    def test_refusal_is_not_described_with_adoption_words(self):
        refused = [s for s in self.report.sentences
                   if s.startswith("Refused")]
        self.assertEqual(len(refused), 1)
        self.assertNotIn("adopted", refused[0])

    def test_mixed_run_names_the_single_left_alone_file(self):
        self.assertEqual(self.report.left_alone,
                         ("thunderbird.desktop",))


class TwentyEntryTests(unittest.TestCase):
    def setUp(self):
        self.observed = twenty_mixed()
        self.report = autostart.report(self.observed)

    def test_twenty_mixed_entries_still_three_sentences(self):
        self.assertEqual(len(self.report.sentences), 3)

    def test_twenty_mixed_entries_fit_one_screen(self):
        text = self.report.text
        self.assertLessEqual(len(text), autostart.MAX_REPORT_CHARS)
        # 80 columns per row: the wrapped block stays inside a terminal.
        rows = sum(-(-len(line) // 80) for line in text.splitlines())
        self.assertLessEqual(rows, 14)

    def test_twenty_mixed_entries_keep_every_file_in_a_count(self):
        counts = [self.report.count(outcome)
                  for outcome in (autostart.OUTCOME_ADOPTED,
                                  autostart.OUTCOME_ADOPTED_WITH_CAUTION,
                                  autostart.OUTCOME_REFUSED)]
        self.assertEqual(sum(counts), 20)
        self.assertEqual(counts, [14, 4, 2])

    def test_twenty_mixed_entries_say_how_many_are_hidden(self):
        text = self.report.text
        self.assertIn("and 11 more files", text)
        self.assertIn("and 1 more file", text)

    def test_twenty_mixed_entries_name_the_files_left_alone(self):
        self.assertEqual(self.report.left_alone, (
            "app00.desktop", "app05.desktop", "app10.desktop",
            "app15.desktop"))

    def test_twenty_entries_with_hostile_reasons_stay_in_bounds(self):
        long = "X" * 140
        items = [unreadable("m%02d" % n, long + "%02d" % n)
                 for n in range(7)]
        items += [unsafe("m%02d" % n, long + "%02d" % n)
                  for n in range(7, 14)]
        items += [healthy("m%02d" % n) for n in range(14, 20)]
        report = autostart.report(tuple(items))
        self.assertLessEqual(len(report.text), autostart.MAX_REPORT_CHARS)
        self.assertNotIn("X" * (autostart.MAX_REPORT_REASON_CHARS + 3),
                         report.text)


class VerdictParityTests(unittest.TestCase):
    """The report copies #1040's verdicts; it never makes one."""

    def test_verdict_tokens_are_the_pre_change_values(self):
        self.assertEqual(autostart.FILE_OK, "ok")
        self.assertEqual(autostart.FILE_UNSAFE, "unsafe")
        self.assertEqual(autostart.FILE_UNREADABLE, "unreadable")
        self.assertEqual(autostart.REGISTERED, "REGISTERED")
        self.assertEqual(autostart.MODIFIED_OR_UNOWNED,
                         "MODIFIED_OR_UNOWNED")
        self.assertEqual(autostart.DUPLICATE, "DUPLICATE")
        self.assertEqual(autostart.UNREADABLE, "UNREADABLE")
        self.assertEqual(autostart.UNSAFE, "UNSAFE")
        self.assertEqual(autostart.NOT_REGISTERED, "NOT_REGISTERED")

    def test_outcome_mapping_follows_the_record_states(self):
        self.assertEqual(autostart.outcome_for(healthy("nemo")),
                         autostart.OUTCOME_ADOPTED)
        self.assertEqual(autostart.outcome_for(unreadable("nemo")),
                         autostart.OUTCOME_ADOPTED_WITH_CAUTION)
        self.assertEqual(autostart.outcome_for(unsafe("nemo")),
                         autostart.OUTCOME_REFUSED)

    def test_status_verdicts_are_unchanged_by_reporting(self):
        ownership = autostart.OwnershipRecord((("nemo", "a" * 64),))
        cases = (
            ((), None, autostart.NOT_REGISTERED),
            ((healthy("nemo"),), ownership, autostart.REGISTERED),
            ((healthy("nemo"),), None, autostart.MODIFIED_OR_UNOWNED),
            ((healthy("nemo"), healthy("nemo")), ownership,
             autostart.DUPLICATE),
            ((unreadable("nemo"),), ownership, autostart.UNREADABLE),
            ((unsafe("nemo"),), ownership, autostart.UNSAFE),
        )
        for observed, record, expected in cases:
            self.assertEqual(
                autostart.assess_status("nemo", observed, record), expected)
            autostart.report(observed)
            self.assertEqual(
                autostart.assess_status("nemo", observed, record), expected)

    def test_report_leaves_the_observation_records_byte_identical(self):
        observed = (healthy("nemo"), unreadable("thunderbird"),
                    unsafe("steam"))
        before = tuple(repr(item) for item in observed)
        autostart.report(observed)
        self.assertEqual(tuple(repr(item) for item in observed), before)

    def test_report_does_not_change_a_real_directory(self):
        root = open_root(self)
        folder = root / "autostart"
        folder.mkdir()
        payload = autostart.desktop_payload(
            autostart.AutostartEntry("nemo", "/usr/bin/nemo"))
        target = folder / "nemo.desktop"
        target.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        (folder / ".canopy-ownership.json").write_text(
            '{"nemo": "%s"}' % digest, encoding="utf-8")

        before_status = autostart.status(root, "nemo")
        before_bytes = target.read_bytes()
        before_owned = (folder / ".canopy-ownership.json").read_bytes()
        report = autostart.report(autostart.observe(root))

        self.assertEqual(before_status, autostart.REGISTERED)
        self.assertEqual(autostart.status(root, "nemo"), before_status)
        self.assertEqual(target.read_bytes(), before_bytes)
        self.assertEqual((folder / ".canopy-ownership.json").read_bytes(),
                         before_owned)
        self.assertEqual(report.count(autostart.OUTCOME_ADOPTED), 1)
        self.assertTrue(report.clean)

    def test_unreadable_file_stays_untouched_and_is_named(self):
        root = open_root(self)
        folder = root / "autostart"
        folder.mkdir()
        target = folder / "blocked.desktop"
        target.write_bytes(b"[Desktop Entry]\nExec=/usr/bin/x\n")
        original = target.read_bytes()
        real_open = Path.open

        def denied(self, *args, **kwargs):
            if self.name == "blocked.desktop":
                raise PermissionError(13, "Permission denied")
            return real_open(self, *args, **kwargs)

        observer = autostart.observe
        with mock.patch.object(Path, "open", new=denied):
            observed = observer(root)
            report = autostart.report(observed)

        self.assertEqual(observed[0].state, autostart.FILE_UNREADABLE)
        self.assertIsNone(observed[0].digest)
        self.assertEqual(report.left_alone, ("blocked.desktop",))
        self.assertEqual(report.count(autostart.OUTCOME_ADOPTED), 0)
        self.assertEqual(target.read_bytes(), original)


class ReportShapeTests(unittest.TestCase):
    def test_shuffled_observations_render_the_same_block(self):
        observed = (healthy("nemo"), unreadable("thunderbird"),
                    unsafe("steam"))
        forward = autostart.report(observed)
        backward = autostart.report(tuple(reversed(observed)))
        self.assertEqual(forward.text, backward.text)
        self.assertEqual(forward.left_alone, backward.left_alone)

    def test_empty_observation_is_its_own_sentence(self):
        report = autostart.report(())
        self.assertEqual(report.text, EMPTY)
        self.assertFalse(report.clean)
        self.assertEqual(report.left_alone, ())

    def test_long_reason_is_bounded_in_the_report_only(self):
        reason = "y" * (autostart.MAX_REASON_CHARS - 1)
        item = unreadable("nemo", reason)
        report = autostart.report((item,))
        self.assertLessEqual(len(report.text), autostart.MAX_REPORT_CHARS)
        self.assertNotIn(reason, report.text)
        self.assertEqual(item.reason, reason)

    def test_report_refuses_things_that_are_not_observations(self):
        for bogus in (None, "nemo", (object(),), [1, 2]):
            with self.assertRaises(autostart.ConsentError):
                autostart.report(bogus)
        with self.assertRaises(autostart.ConsentError):
            autostart.outcome_for("nemo")

    def test_report_entry_rejects_an_unknown_outcome(self):
        with self.assertRaises(autostart.ConsentError):
            autostart.ReportEntry("nemo.desktop", "maybe")


if __name__ == "__main__":
    unittest.main()
