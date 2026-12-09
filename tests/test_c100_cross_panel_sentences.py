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
small evaluator for the subset of QML they use (``tools/qa/qml_js_lexer.py``),
runs the same host observation
through both panels' real switch/lookup, and compares the results with each
other. The only literal table here is ``SHARED_VOCABULARY``: the vocabulary
pinned once, as the contract both panels must quote. Every other assertion is
a comparison between the two files.

The sibling cases are rows of one table: each row keeps the method name it used
to carry as its ``subTest`` label, and each check keeps the assert method, its
arguments and the number of runs the method performed. A row that mutates a
panel calls ``setUp`` first, so no row inherits another row's binding.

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

from tools.qa.qml_js_lexer import (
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

CONTROL_SIDE = {"fallbackView", "trustedDecision", "trustedView",
                "defaultControlDisclosure", "disclosureForReason",
                "disclosureFor", "controlState", "stateFor"}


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

    def _copy(self, scratch, name):
        target = Path(scratch) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((ROOT / name).read_text(encoding="utf-8"),
                          encoding="utf-8")
        return target

    def assert_same(self, quick_value, settings_value, what, detail=""):
        if quick_value != settings_value:
            self.fail("%s disagrees about the %s: %s says %r; %s says %r.%s"
                      % (QUICK_NAME, what, QUICK_NAME, quick_value,
                         SETTINGS_NAME, settings_value,
                         (" " + detail) if detail else ""))

class SentenceTests(_Panels):
    """Positive comparisons: one row per former method."""

    # -- the row table ---------------------------------------------------
    def _panel(self, which):
        return self.quick if which == "q" else self.settings

    def _value(self, spec, context):
        if not isinstance(spec, tuple) or not spec:
            return spec
        tag = spec[0]
        if tag == "prop":
            return getattr(self._panel(spec[1]), "properties")[spec[2]]
        if tag == "call":
            arguments = tuple(self._format(a, context) for a in spec[3:])
            return self._panel(spec[1]).call(spec[2], *arguments)
        if tag == "vocab":
            value = SHARED_VOCABULARY[spec[1]]
            return value if len(spec) == 2 else value[self._format(spec[2],
                                                                   context)]
        if tag == "qs":
            return quick_sentence(self.quick, self._format(spec[1], context),
                                  spec[2])
        if tag == "ss":
            return settings_sentence(self.settings,
                                     self._format(spec[1], context),
                                     cause=spec[2], observed=spec[3])
        if tag == "qns":
            return quick_no_status(self.quick, self._format(spec[1], context),
                                   spec[2])
        if tag == "strip":
            return _strip_badge_prefix(self._value(spec[1], context),
                                       SHARED_VOCABULARY["badge"])
        if tag == "acc":
            return accessible_composition(self._panel(spec[1]))
        if tag == "badge":
            return quick_badge_node(self.quick)
        if tag == "item":
            return self._value(spec[1], context)[spec[2]]
        if tag == "reach":
            return self._panel(spec[1]).reachable(spec[2])
        if tag == "src":
            return self._panel(spec[1]).call_source(spec[2])
        self.fail("unknown value spec %r" % (spec,))

    def _format(self, value, context):
        return value.format(**context) if isinstance(value, str) else value

    def _apply(self, check, context):
        kind = check[0]
        if kind == "each":
            for domain in SHARED_VOCABULARY["domains"]:
                for inner in check[1]:
                    self._apply(inner, dict(context, domain=domain))
            return
        if kind == "each_cause":
            for cause in NO_STATUS_CAUSES:
                for domain in SHARED_VOCABULARY["domains"]:
                    for inner in check[1]:
                        self._apply(inner, dict(context, domain=domain,
                                                cause=cause))
            return
        if kind == "require_vocabulary":
            self.require_vocabulary()
            return
        if kind == "require":
            self.require(self._panel(check[1]), *check[2])
            return
        values = [self._value(argument, context) for argument in check[1:]]
        if kind == "same":
            self.assert_same(values[0], values[1],
                             self._format(values[2], context),
                             self._format(values[3], context) if len(values) > 3
                             else "")
        elif kind == "equal":
            self.assertEqual(*values)
        elif kind == "ne":
            self.assertNotEqual(*values)
        elif kind == "in":
            self.assertIn(*values)
        elif kind == "notin":
            self.assertNotIn(*values)
        elif kind == "true":
            self.assertTrue(*values)
        elif kind == "startswith":
            self.assertTrue(values[0].startswith(values[1]))
        elif kind == "no_problems":
            problems = compare_read_only_state(self.quick, self.settings)
            self.assertEqual([], [problem.flat() for problem in problems],
                             "the two panels describe the same read-only row "
                             "differently:\n"
                             + "\n".join(problem.flat() for problem in problems))
        elif kind == "noun_each":
            noun = check[1][context["domain"]]
            sentence = self._value(check[2], context)
            self.assertIn(noun, sentence)
            self.assertTrue(sentence.startswith("Unavailable — no "))
        elif kind == "separator":
            for state in ("read-only", "unreported"):
                sentence = (quick_sentence(self.quick, context["domain"], state)
                            if state == "read-only" else
                            self.quick.call("unreportedStatusFor",
                                            context["domain"]))
                if " · " in sentence:
                    self.assertIn(SHARED_VOCABULARY["detail_separator"],
                                  sentence)
        elif kind == "source_notin":
            panel = self._panel(check[1])
            for name in panel.reachable(check[2]):
                if name not in check[3]:
                    self.assertNotIn(
                        CONTROL_DISCLOSURE, panel.call_source(name),
                        "%s carries the control disclosure %r inside status "
                        "function %s()." % (panel.name, CONTROL_DISCLOSURE,
                                            name))
        elif kind == "bind_viewfor":
            self.settings.bind("viewFor", lambda key: {
                "key": key, "title": key, "value": "", "available": False,
                "disclosure": "", "readOnly": True, "source": "host-status"})
        elif kind == "same_parts":
            quick = accessible_composition(self.quick)
            settings = accessible_composition(self.settings)
            self.assert_same(
                quick["row_parts"], settings["row_parts"], "row announcement",
                "%s (%s) and %s (%s) do not announce the same parts in the "
                "same order." % (QUICK_NAME, quick["composer"], SETTINGS_NAME,
                                 settings["composer"]))
        else:
            self.fail("unknown check %r" % (kind,))

    ROWS = (
        ("test_quick_controls_declares_the_shared_status_vocabulary", (
            ("require", "q", ("readonlyMarker", "statusSourceAbsent",
                              "statusSourceUnreadable", "unreportedStatusFor",
                              "sentenceFor")),
            ("equal", ("prop", "q", "readonlyMarker"), ("vocab", "badge")),
        )),
        ("test_settings_declares_the_same_shared_status_vocabulary", (
            ("require", "s", ("readonlyMarker", "hostStatusAbsent",
                              "hostStatusUnreadable", "hostUnreportedSentence",
                              "hostStateSentence")),
            ("equal", ("prop", "s", "readonlyMarker"), ("vocab", "badge")),
        )),
        ("test_both_panels_describe_the_same_four_domains", (
            ("require", "q", ("domains",)),
            ("require", "s", ("statusDomains",)),
            ("same", ("prop", "q", "domains"), ("prop", "s", "statusDomains"),
             "set of described domains"),
            ("equal", ("prop", "q", "domains"), ("vocab", "domains")),
        )),
        ("test_badge_word_is_one_word_in_both_panels", (
            ("require_vocabulary",),
            ("same", ("prop", "q", "readonlyMarker"),
             ("prop", "s", "readonlyMarker"), "badge word"),
            ("same", ("call", "q", "stateLabel", "read-only"),
             ("prop", "s", "readonlyMarker"), "badge word"),
            ("equal", ("vocab", "badge"), "Read-only"),
        )),
        ("test_settings_badge_comes_from_its_own_constant", (
            ("require_vocabulary",),
            ("bind_viewfor",),
            ("same", ("prop", "s", "readonlyMarker"),
             ("call", "s", "rowBadgeText", "network"),
             "badge word inside " + SETTINGS_NAME,
             "the row badge restates the word instead of using readonlyMarker, "
             "so the two can drift apart."),
        )),
        ("test_status_source_sentences_are_identical", (
            ("require_vocabulary",),
            ("same", ("prop", "q", "statusSourceAbsent"),
             ("prop", "s", "hostStatusAbsent"),
             "sentence for an absent status source"),
            ("same", ("prop", "q", "statusSourceUnreadable"),
             ("prop", "s", "hostStatusUnreadable"),
             "sentence for an unreadable status source"),
            ("same", ("prop", "q", "statusSourceAbsent"), ("vocab", "absent"),
             "pinned absent sentence"),
            ("same", ("prop", "q", "statusSourceUnreadable"),
             ("vocab", "unreadable"), "pinned unreadable sentence"),
        )),
        ("test_unreported_sentence_matches_per_domain", (
            ("require_vocabulary",),
            ("each", (
                ("same", ("call", "q", "unreportedStatusFor", "{domain}"),
                 ("call", "s", "hostUnreportedSentence", "{domain}"),
                 "no-status sentence for {domain}"),
                ("same", ("call", "q", "unreportedStatusFor", "{domain}"),
                 ("vocab", "unreported", "{domain}"),
                 "pinned no-status sentence for {domain}"),
            )),
        )),
        ("test_no_status_sentence_matches_for_every_cause", (
            ("require_vocabulary",),
            ("each_cause", (
                ("same", ("qns", "{domain}", "{cause}"),
                 ("ss", "{domain}", "{cause}", False),
                 "no-status sentence for {domain} ({cause})"),
            )),
        )),
        ("test_no_status_sentence_names_the_domain_not_a_guess", (
            ("require_vocabulary",),
            ("each", (
                ("noun_each", {"network": "network", "audio": "sound device",
                               "power": "battery", "session": "session"},
                 ("call", "q", "unreportedStatusFor", "{domain}")),
            )),
        )),
        ("test_observation_under_the_badge_matches", (
            ("require_vocabulary",),
            ("each", (
                ("same", ("strip", ("qs", "{domain}", "read-only")),
                 ("strip", ("ss", "{domain}", None, True)),
                 "observation for {domain}"),
            )),
        )),
        ("test_read_only_row_says_the_same_thing", (
            ("require_vocabulary",),
            ("no_problems",),
        )),
        ("test_status_present_and_controllable_keeps_the_same_words", (
            ("require_vocabulary",),
            ("each", (
                ("same", ("strip", ("qs", "{domain}", "available")),
                 ("strip", ("ss", "{domain}", None, True)),
                 "sentence for a controllable {domain}"),
            )),
        )),
        ("test_detail_values_use_one_separator", (
            ("require_vocabulary",),
            ("each", (("separator",),)),
        )),
        ("test_control_disclosure_is_unreachable_from_the_quick_status_line", (
            ("require", "q", ("statusFor", "sentenceFor")),
            ("notin", "disclosureFor", ("reach", "q", "statusFor")),
            ("source_notin", "q", "statusFor", CONTROL_SIDE),
        )),
        ("test_control_disclosure_is_unreachable_from_the_settings_status_line", (
            ("require", "s", ("hostStateSentence",)),
            ("source_notin", "s", "hostStateSentence", ()),
        )),
        ("test_no_status_sentence_is_never_the_control_disclosure", (
            ("require_vocabulary",),
            ("each_cause", (
                ("ne", ("qns", "{domain}", "{cause}"), CONTROL_DISCLOSURE),
                ("equal", ("ss", "{domain}", "{cause}", False),
                 ("qns", "{domain}", "{cause}")),
            )),
        )),
        ("test_the_disclosure_still_belongs_to_the_control", (
            ("require", "q", ("disclosureFor",)),
            ("in", "disclosure", ("src", "q", "disclosureFor")),
        )),
        ("test_row_announcement_has_the_same_three_parts", (
            ("require", "q", ("statusFor",)),
            ("require", "s", ("rowAccessibleName",)),
            ("equal", ("item", ("acc", "s"), "row_parts"),
             ["title", "badge", "sentence"]),
            ("same_parts",),
        )),
        ("test_row_announcement_uses_the_same_separator", (
            ("require", "q", ("statusFor",)),
            ("require", "s", ("rowAccessibleName",)),
            ("equal", ("item", ("acc", "s"), "separator"),
             ("item", ("badge",), "separator")),
        )),
        ("test_badge_node_announces_the_badge_before_the_domain", (
            ("require", "q", ("stateLabel",)),
            ("equal", ("item", ("badge",), "parts"), ["badge", "title"]),
            ("equal", ("vocab", "badge_separator"),
             ("item", ("badge",), "separator")),
        )),
    )

    def test_each_row_keeps_its_case_and_its_assertions(self):
        for label, checks in self.ROWS:
            with self.subTest(label=label):
                self.setUp()
                for check in checks:
                    self._apply(check, {})


class ExtractionMutationTests(_Panels):
    """The gate reads the sentence from the file, not from a table in the test."""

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


class GateFailureTests(_Panels):
    """The gate has to be able to fail: mutate a scratch copy by one word."""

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


if __name__ == "__main__":
    unittest.main()
