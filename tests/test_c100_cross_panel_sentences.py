"""C100 cross-panel sentence gate: one host, one set of words.

Two panels now describe the same four domains to the same user:

* ``prototype/classic/QuickControlsOverlay.qml`` — the quick controls, which
  badges a row ``Read-only`` when the host reported a status the shell may not
  change (PR #1012);
* ``prototype/classic/SettingsPanel.qml`` — the settings panel, which grew its
  own read-only vocabulary and a composed accessible name (PRs #986/#1024).

They were fixed independently in one night, and nothing asserted that the two
files say the same words for the same state. A user who opens both would then
be told two different things about one network connection, one commit at a
time.

This module does not restate either panel's strings as an expectation. It
*parses both QML files*, binds each file's own constants and functions into a
small evaluator for the subset of QML they use, runs the same host observation
through both panels' real switch/lookup, and compares the results with each
other. The only literal table here is ``SHARED_VOCABULARY``: the vocabulary
pinned once, as the contract both panels must quote. Every other assertion is
a comparison between the two files.

Scope: source-level only. Nothing here compiles Qt, opens a window, probes a
host or claims Mint/screen-reader acceptance. A QML runtime is NOT_RUN; the
compiled panels are read as text, exactly as the other C100 source gates do.

Two verdicts are possible and both are informative:

* the panels do not yet carry the shared vocabulary — every vocabulary test
  fails and says so, naming the panel and the symbols it lacks;
* the panels carry it and disagree — the failing test names both files and
  both strings, for example ``audio/status present but not controllable row
  text: QuickControlsOverlay.qml 'Muted · Volume 42%' != SettingsPanel.qml
  'Read-only — Muted'``.

The gate is meant to be green only when the two panels agree; a red gate here
is a finding about the panels, not a defect in the test.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not a package name
    from tests.cross_panel_sentences_support import (
        CONTROL_DISCLOSURE,
        NO_STATUS_CAUSES,
        Panel,
        QUICK_NAME,
        QUICK_PATH,
        ROOT,
        SETTINGS_NAME,
        SETTINGS_PATH,
        SHARED_VOCABULARY,
        _strip_badge_prefix,
        accessible_composition,
        compare_read_only_state,
        compare_vocabulary,
        quick_badge_node,
        quick_no_status,
        quick_sentence,
        settings_sentence,
    )
except ImportError:  # pragma: no cover - only the direct-script path
    from cross_panel_sentences_support import (
        CONTROL_DISCLOSURE,
        NO_STATUS_CAUSES,
        Panel,
        QUICK_NAME,
        QUICK_PATH,
        ROOT,
        SETTINGS_NAME,
        SETTINGS_PATH,
        SHARED_VOCABULARY,
        _strip_badge_prefix,
        accessible_composition,
        compare_read_only_state,
        compare_vocabulary,
        quick_badge_node,
        quick_no_status,
        quick_sentence,
        settings_sentence,
    )


class _Panels(unittest.TestCase):
    """Loads both files fresh for each test: bindings never leak between tests."""

    def setUp(self):
        self.quick = Panel(QUICK_PATH)
        self.settings = Panel(SETTINGS_PATH)

    # -- guards ----------------------------------------------------------
    def require(self, panel, *names):
        missing = [name for name in names
                   if name not in panel.properties
                   and not panel.has_function(name)]
        if missing:
            self.fail("%s declares none of %s; the panel still has no shared "
                      "status vocabulary, so the two panels cannot be "
                      "compared." % (panel.name, ", ".join(missing)))

    def require_vocabulary(self):
        self.require(self.quick, "readonlyMarker", "statusSourceAbsent",
                     "statusSourceUnreadable", "unreportedStatusFor",
                     "sentenceFor", "stateLabel")
        self.require(self.settings, "readonlyMarker", "hostStatusAbsent",
                     "hostStatusUnreadable", "hostUnreportedSentence",
                     "hostStateSentence", "rowBadgeText")

    def assert_same(self, quick_value, settings_value, what, detail=""):
        if quick_value != settings_value:
            self.fail("%s disagrees about the %s: %s says %r; %s says %r.%s"
                      % (QUICK_NAME, what, QUICK_NAME, quick_value,
                         SETTINGS_NAME, settings_value,
                         (" " + detail) if detail else ""))


class ExtractionTests(_Panels):
    """The gate reads the files; it does not restate them."""

    def test_quick_controls_declares_the_shared_status_vocabulary(self):
        self.require(self.quick, "readonlyMarker", "statusSourceAbsent",
                     "statusSourceUnreadable", "unreportedStatusFor",
                     "sentenceFor")
        self.assertEqual(self.quick.properties["readonlyMarker"],
                         SHARED_VOCABULARY["badge"])

    def test_settings_declares_the_same_shared_status_vocabulary(self):
        self.require(self.settings, "readonlyMarker", "hostStatusAbsent",
                     "hostStatusUnreadable", "hostUnreportedSentence",
                     "hostStateSentence")
        self.assertEqual(self.settings.properties["readonlyMarker"],
                         SHARED_VOCABULARY["badge"])

    def test_both_panels_describe_the_same_four_domains(self):
        self.require(self.quick, "domains")
        self.require(self.settings, "statusDomains")
        self.assert_same(self.quick.properties["domains"],
                         self.settings.properties["statusDomains"],
                         "set of described domains")
        self.assertEqual(self.quick.properties["domains"],
                         SHARED_VOCABULARY["domains"])

    def test_extraction_follows_the_file_not_a_hardcoded_table(self):
        self.require(self.settings, "hostUnreportedSentence")
        with tempfile.TemporaryDirectory() as scratch:
            copy = Path(scratch) / "SettingsPanel.qml"
            copy.write_text(SETTINGS_PATH.read_text(encoding="utf-8").replace(
                SHARED_VOCABULARY["unreported"]["audio"],
                "Unavailable — no audio device was observed"), encoding="utf-8")
            mutated = Panel(copy)
            self.assertEqual(
                mutated.call("hostUnreportedSentence", "audio"),
                "Unavailable — no audio device was observed",
                "the gate must read the sentence from the file; a one-word "
                "edit in a scratch copy has to change what it extracts")


class VocabularyTests(_Panels):
    def test_badge_word_is_one_word_in_both_panels(self):
        self.require_vocabulary()
        self.assert_same(self.quick.properties["readonlyMarker"],
                         self.settings.properties["readonlyMarker"],
                         "badge word")
        self.assert_same(self.quick.call("stateLabel", "read-only"),
                         self.settings.properties["readonlyMarker"],
                         "badge word")
        self.assertEqual(SHARED_VOCABULARY["badge"], "Read-only")

    def test_settings_badge_comes_from_its_own_constant(self):
        """One panel, one badge word: the row badge must not restate it."""
        self.require_vocabulary()
        self.settings.bind("viewFor", lambda key: {
            "key": key, "title": key, "value": "", "available": False,
            "disclosure": "", "readOnly": True, "source": "host-status"})
        self.assert_same(self.settings.properties["readonlyMarker"],
                         self.settings.call("rowBadgeText", "network"),
                         "badge word inside %s" % SETTINGS_NAME,
                         "the row badge restates the word instead of using "
                         "readonlyMarker, so the two can drift apart.")

    def test_status_source_sentences_are_identical(self):
        self.require_vocabulary()
        self.assert_same(self.quick.properties["statusSourceAbsent"],
                         self.settings.properties["hostStatusAbsent"],
                         "sentence for an absent status source")
        self.assert_same(self.quick.properties["statusSourceUnreadable"],
                         self.settings.properties["hostStatusUnreadable"],
                         "sentence for an unreadable status source")
        self.assert_same(self.quick.properties["statusSourceAbsent"],
                         SHARED_VOCABULARY["absent"],
                         "pinned absent sentence")
        self.assert_same(self.quick.properties["statusSourceUnreadable"],
                         SHARED_VOCABULARY["unreadable"],
                         "pinned unreadable sentence")

    def test_unreported_sentence_matches_per_domain(self):
        self.require_vocabulary()
        for domain in SHARED_VOCABULARY["domains"]:
            with self.subTest(domain=domain):
                quick = self.quick.call("unreportedStatusFor", domain)
                settings = self.settings.call("hostUnreportedSentence", domain)
                self.assert_same(quick, settings,
                                 "no-status sentence for %s" % domain)
                self.assert_same(quick, SHARED_VOCABULARY["unreported"][domain],
                                 "pinned no-status sentence for %s" % domain)

    def test_no_status_sentence_matches_for_every_cause(self):
        self.require_vocabulary()
        for domain in SHARED_VOCABULARY["domains"]:
            for cause in NO_STATUS_CAUSES:
                with self.subTest(domain=domain, cause=cause):
                    quick = quick_no_status(self.quick, domain, cause)
                    settings = settings_sentence(
                        self.settings, domain, cause=cause, observed=False)
                    self.assert_same(
                        quick, settings,
                        "no-status sentence for %s (%s)" % (domain, cause))

    def test_no_status_sentence_names_the_domain_not_a_guess(self):
        self.require_vocabulary()
        nouns = {"network": "network", "audio": "sound device",
                 "power": "battery", "session": "session"}
        for domain in SHARED_VOCABULARY["domains"]:
            sentence = self.quick.call("unreportedStatusFor", domain)
            with self.subTest(domain=domain):
                self.assertIn(nouns[domain], sentence)
                self.assertTrue(sentence.startswith("Unavailable — no "))


class StateSentenceTests(_Panels):
    def test_observation_under_the_badge_matches(self):
        self.require_vocabulary()
        badge = SHARED_VOCABULARY["badge"]
        for domain in SHARED_VOCABULARY["domains"]:
            with self.subTest(domain=domain):
                quick = quick_sentence(self.quick, domain, "read-only")
                settings = settings_sentence(self.settings, domain)
                self.assert_same(_strip_badge_prefix(quick, badge),
                                 _strip_badge_prefix(settings, badge),
                                 "observation for %s" % domain)

    def test_read_only_row_says_the_same_thing(self):
        self.require_vocabulary()
        problems = compare_read_only_state(self.quick, self.settings)
        self.assertEqual(
            [], [problem.flat() for problem in problems],
            "the two panels describe the same read-only row differently:\n"
            + "\n".join(problem.flat() for problem in problems))

    def test_status_present_and_controllable_keeps_the_same_words(self):
        self.require_vocabulary()
        for domain in SHARED_VOCABULARY["domains"]:
            with self.subTest(domain=domain):
                quick = quick_sentence(self.quick, domain, "available")
                settings = settings_sentence(self.settings, domain)
                self.assert_same(
                    _strip_badge_prefix(quick, SHARED_VOCABULARY["badge"]),
                    _strip_badge_prefix(settings, SHARED_VOCABULARY["badge"]),
                    "sentence for a controllable %s" % domain)

    def test_detail_values_use_one_separator(self):
        self.require_vocabulary()
        for domain in SHARED_VOCABULARY["domains"]:
            with self.subTest(domain=domain):
                for sentence in (quick_sentence(self.quick, domain, "read-only"),
                                 self.quick.call("unreportedStatusFor",
                                                 domain)):
                    if " · " in sentence:
                        self.assertIn(SHARED_VOCABULARY["detail_separator"],
                                      sentence)


class DisclosureTests(_Panels):
    """A control disclosure describes a control; a status line never says it."""

    def test_control_disclosure_is_unreachable_from_the_quick_status_line(self):
        self.require(self.quick, "statusFor", "sentenceFor")
        reachable = self.quick.reachable("statusFor")
        self.assertNotIn(
            "disclosureFor", reachable,
            "%s builds its status line through disclosureFor(); that sentence "
            "describes the control, not the host's status." % QUICK_NAME)
        # Only the functions that produce the row's status text are scanned:
        # the control-decision helpers legitimately name the disclosure they
        # attach to the button.
        for name in self.status_text_functions(self.quick):
            self.assertNotIn(
                CONTROL_DISCLOSURE, self.quick.call_source(name),
                "%s carries the control disclosure %r inside status function "
                "%s()." % (QUICK_NAME, CONTROL_DISCLOSURE, name))

    def status_text_functions(self, panel):
        reachable = panel.reachable("statusFor")
        control_side = {"fallbackView", "trustedDecision", "trustedView",
                        "defaultControlDisclosure", "disclosureForReason",
                        "disclosureFor", "controlState", "stateFor"}
        return [name for name in reachable if name not in control_side]

    def test_control_disclosure_is_unreachable_from_the_settings_status_line(self):
        self.require(self.settings, "hostStateSentence")
        reachable = self.settings.reachable("hostStateSentence")
        for name in reachable:
            self.assertNotIn(
                CONTROL_DISCLOSURE, self.settings.call_source(name),
                "%s carries the control disclosure %r inside status function "
                "%s()." % (SETTINGS_NAME, CONTROL_DISCLOSURE, name))

    def test_no_status_sentence_is_never_the_control_disclosure(self):
        self.require_vocabulary()
        for domain in SHARED_VOCABULARY["domains"]:
            for cause in NO_STATUS_CAUSES:
                with self.subTest(domain=domain, cause=cause):
                    sentence = quick_no_status(self.quick, domain, cause)
                    self.assertNotEqual(sentence, CONTROL_DISCLOSURE)
                    self.assertEqual(
                        settings_sentence(self.settings, domain, cause=cause,
                                          observed=False),
                        sentence)

    def test_the_disclosure_still_belongs_to_the_control(self):
        self.require(self.quick, "disclosureFor")
        self.assertIn("disclosure", self.quick.call_source("disclosureFor"),
                      "%s must keep the control disclosure on the control"
                      % QUICK_NAME)


class AccessibleNameTests(_Panels):
    def test_row_announcement_has_the_same_three_parts(self):
        self.require(self.quick, "statusFor")
        self.require(self.settings, "rowAccessibleName")
        quick = accessible_composition(self.quick)
        settings = accessible_composition(self.settings)
        self.assertEqual(
            ["title", "badge", "sentence"], settings["row_parts"],
            "%s composes its row name from %r" % (SETTINGS_NAME,
                                                  settings["row_parts"]))
        self.assert_same(
            quick["row_parts"], settings["row_parts"],
            "row announcement",
            "%s (%s) and %s (%s) do not announce the same parts in the same "
            "order." % (QUICK_NAME, quick["composer"], SETTINGS_NAME,
                        settings["composer"]))

    def test_row_announcement_uses_the_same_separator(self):
        self.require(self.quick, "statusFor")
        self.require(self.settings, "rowAccessibleName")
        settings = accessible_composition(self.settings)
        badge = quick_badge_node(self.quick)
        self.assertEqual(
            settings["separator"], badge["separator"],
            "%s joins a row's parts with %r; %s joins the badge to the "
            "domain with %r." % (SETTINGS_NAME, settings["separator"],
                                 QUICK_NAME, badge["separator"]))

    def test_badge_node_announces_the_badge_before_the_domain(self):
        self.require(self.quick, "stateLabel")
        node = quick_badge_node(self.quick)
        self.assertEqual(["badge", "title"], node["parts"],
                         "%s announces its badge as %r"
                         % (QUICK_NAME, node["parts"]))
        self.assertEqual(SHARED_VOCABULARY["badge_separator"],
                         node["separator"])


class GateFailureTests(_Panels):
    """The gate has to be able to fail: mutate a scratch copy by one word."""

    def _copy(self, scratch, name):
        target = Path(scratch) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((ROOT / name).read_text(encoding="utf-8"),
                          encoding="utf-8")
        return target

    def test_gate_fails_on_a_one_word_divergence(self):
        self.require_vocabulary()
        with tempfile.TemporaryDirectory() as scratch:
            quick = Panel(self._copy(scratch, QUICK_NAME))
            settings_path = self._copy(scratch, SETTINGS_NAME)
            settings_path.write_text(
                settings_path.read_text(encoding="utf-8").replace(
                    'if (view.readOnly === true)\n            return "Read-only"',
                    'if (view.readOnly === true)\n            return "Read only"',
                    1),
                encoding="utf-8")
            settings = Panel(settings_path)
            problems = compare_read_only_state(quick, settings)
            self.assertTrue(
                problems,
                "a one-word badge change in a scratch copy must fail the gate")
            badges = [problem for problem in problems
                      if problem.kind == "badge"]
            self.assertTrue(badges)
            self.assertEqual("Read-only", badges[0].quick)
            self.assertEqual("Read only", badges[0].settings)

    def test_failure_names_both_files_and_both_strings(self):
        self.require_vocabulary()
        with tempfile.TemporaryDirectory() as scratch:
            quick = Panel(self._copy(scratch, QUICK_NAME))
            settings_path = self._copy(scratch, SETTINGS_NAME)
            settings_path.write_text(
                settings_path.read_text(encoding="utf-8").replace(
                    SHARED_VOCABULARY["unreported"]["session"],
                    "Unavailable — no session was observed", 1),
                encoding="utf-8")
            settings = Panel(settings_path)
            problems = compare_vocabulary(quick, settings)
            self.assertTrue(problems)
            message = "\n".join(problem.flat() for problem in problems)
            for expected in (QUICK_NAME, SETTINGS_NAME,
                             SHARED_VOCABULARY["unreported"]["session"],
                             "Unavailable — no session was observed"):
                self.assertIn(expected, message)

    def test_gate_catches_a_control_disclosure_in_a_status_line(self):
        self.require_vocabulary()
        with tempfile.TemporaryDirectory() as scratch:
            quick_path = self._copy(scratch, QUICK_NAME)
            quick_path.write_text(
                quick_path.read_text(encoding="utf-8").replace(
                    "return statusSourceAbsent",
                    'return "Unavailable — no host control interface"', 1),
                encoding="utf-8")
            quick = Panel(quick_path)
            for domain in SHARED_VOCABULARY["domains"]:
                with self.subTest(domain=domain):
                    self.assertEqual(
                        CONTROL_DISCLOSURE,
                        quick_no_status(quick, domain, "absent"))
            self.assertIn(CONTROL_DISCLOSURE,
                          quick.call_source("statusSourceSentence"))

    def test_gate_compares_every_domain_and_cause(self):
        """The gate is not vacuous: it invokes both panels for every case."""
        self.require_vocabulary()
        calls = []
        original_quick, original_settings = self.quick.call, self.settings.call

        def record(panel, original):
            def wrapper(name, *arguments):
                calls.append((panel.name, name) + tuple(arguments))
                return original(name, *arguments)
            return wrapper

        self.quick.call = record(self.quick, original_quick)
        self.settings.call = record(self.settings, original_settings)
        compare_vocabulary(self.quick, self.settings)
        compare_read_only_state(self.quick, self.settings)
        for domain in SHARED_VOCABULARY["domains"]:
            self.assertIn((self.quick.name, "sentenceFor", "available", domain),
                          calls)
            self.assertIn((self.quick.name, "sentenceFor", "read-only", domain),
                          calls)
            self.assertIn((self.settings.name, "hostStateSentence", domain),
                          calls)
        for cause in NO_STATUS_CAUSES:
            for domain in SHARED_VOCABULARY["domains"]:
                self.assertEqual(
                    3,
                    len([entry for entry in calls
                         if entry[1] == "sentenceFor"
                         and entry[2] == "unavailable"
                         and entry[3] == domain]),
                    "the gate must evaluate the no-status sentence for %s "
                    "from all %d causes" % (domain, len(NO_STATUS_CAUSES)))
