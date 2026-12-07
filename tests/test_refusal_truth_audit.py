"""Product-wide audit: can a refusal string appear while its cause is false?

The product standard is that a surface which cannot do what it says must say so
honestly and name the real reason. The Mail tile broke it: it answered "could
not be launched" for a program that launches fine from a shell, because the
sentence was chosen from ``canLaunch()`` -- a boolean that is false for three
different facts. Photos broke it the same way: "not installed" for an installed
program whose launcher was merely not opted in.

This module is the acceptance gate for the audit. It does not grep for pretty
words: for every sentence the shell can show, it *constructs the condition that
would make the stated cause false* and asserts the sentence is not produced.

Three layers:

1. ``DockRefusalComposerTests`` -- the C++ sentence table is one pure function
   (``DockRefusalText``) that the shell and its compiled truth-table test
   (``prototype/classic/tests/DockRefusalTextTest.cpp``) share. main.cpp may not
   re-inline a sentence, so the two cannot drift.
2. ``LauncherSentencesTests`` / ``FilesFooterTests`` / ``SettingsSentencesTests``
   -- the QML sentences are executed under ``node`` against a stubbed launcher,
   so each arm is exercised, not grepped.
3. ``ClearedSurfacesTests`` -- the surfaces the audit cleared (terminal and file
   manager backends, notification panel, preferences store, file-browse
   feedback) keep the property that made them honest: the sentence names the
   checked fact, and the claim-of-absence appears in exactly one place.

Static/synthetic except layer 2's ``node`` execution of the real QML text: no
Qt compile, no shell launch, no host probe, no screen reader.

Run: python -m unittest tests.test_refusal_truth_audit -v
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
    from tests.qml_source_support import qml_function
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
    from qml_source_support import qml_function

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN_CPP = (CLASSIC / "main.cpp").read_text(encoding="utf-8")
COMPOSER_H = (CLASSIC / "DockRefusalText.h").read_text(encoding="utf-8")
COMPOSER_CPP = (CLASSIC / "DockRefusalText.cpp").read_text(encoding="utf-8")
LAUNCHER = (CLASSIC / "LauncherOverlay.qml").read_text(encoding="utf-8")
PREVIEW = (CLASSIC / "PreviewWindow.qml").read_text(encoding="utf-8")
SETTINGS = (CLASSIC / "SettingsPanel.qml").read_text(encoding="utf-8")
QUICK = (CLASSIC / "QuickControlsOverlay.qml").read_text(encoding="utf-8")
TERMINAL_CPP = (CLASSIC / "TerminalBackend.cpp").read_text(encoding="utf-8")
FILEMANAGER_CPP = (CLASSIC / "FileManagerBackend.cpp").read_text(encoding="utf-8")

ABSENT = "is not installed"
FAILED_LAUNCH = "could not be launched"
OFF = "launching is off"
NO_ENTRY = "no desktop entry support"


# --------------------------------------------------------------------------
# QML slicing helpers (the text is executed, so it must be the real text)
# --------------------------------------------------------------------------



def qml_string_property(source: str, name: str) -> str:
    """A top-level ``readonly property string`` body, rewrapped as a function.

    ``fileManagerUnavailableLine`` is a binding, not a function, but it is the
    code that produces the visible sentence -- so it is executed exactly as
    written, with only its declaration line replaced by a callable header.
    """
    lines = source.replace("\r\n", "\n").split("\n")
    header = "    readonly property string " + name + ": {"
    starts = [index for index, line in enumerate(lines) if line == header]
    if len(starts) != 1:
        raise AssertionError("%s found %d times" % (name, len(starts)))
    body = []
    for line in lines[starts[0] + 1:]:
        if line == "    }":
            return "function %s() {\n%s\n}" % (name, "\n".join(body))
        body.append(line)
    raise AssertionError("unterminated property " + name)


def run_js(program: str):
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("node is not installed")
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "refusal_truth.js"
        script.write_text(program, encoding="utf-8")
        completed = run_required(
            [node, str(script)], 60,
            label="node running the refusal sentence functions")
    if completed.returncode != 0:
        raise AssertionError("node refused the QML function: "
                             + completed.stderr.strip()[:400])
    return json.loads(completed.stdout)


# --------------------------------------------------------------------------
# 1. The C++ sentence table is one pure function
# --------------------------------------------------------------------------

class DockRefusalComposerTests(unittest.TestCase):
    def test_the_shell_composes_no_sentence_of_its_own(self):
        # main.cpp delegates; it must not carry its own arms, or the compiled
        # truth-table test would prove strings the shell no longer shows.
        self.assertIn('#include "DockRefusalText.h"', MAIN_CPP)
        self.assertIn("DockRefusalText::activationRefusal(", MAIN_CPP)
        self.assertIn("DockRefusalText::launchRefusal(", MAIN_CPP)
        self.assertNotIn('QStringLiteral(" could not be launched")', MAIN_CPP)
        self.assertNotIn('QStringLiteral(" is not installed on this system")',
                         MAIN_CPP)

    def test_the_table_is_pure(self):
        for forbidden in ("QProcess", "QFile", "qgetenv", "QStandardPaths",
                          "QDateTime", "getenv", "std::getenv"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, COMPOSER_CPP)
        self.assertIn("SystemAppLauncher::Refusal refusal", COMPOSER_H)

    def test_each_claim_has_exactly_one_home(self):
        # One return per sentence: a second copy would be a place for the old
        # "every rejection says could not be launched" answer to grow back.
        self.assertEqual(COMPOSER_CPP.count(FAILED_LAUNCH), 1)
        self.assertEqual(COMPOSER_CPP.count(ABSENT), 1)
        self.assertEqual(COMPOSER_CPP.count("this build has no desktop entry support"), 1)
        self.assertEqual(COMPOSER_CPP.count("is off in this session"), 1)

    def test_absence_is_behind_a_not_installed_arm(self):
        # The sentence exists only inside the switch case that proves it.
        head, _, tail = COMPOSER_CPP.partition("Refusal::NotInstalled:")
        self.assertIn(ABSENT, tail.split("case ")[0])

    def test_the_hidden_arm_is_distinct_and_claims_no_absence(self):
        # The conflation this arm exists for: an entry that the session does
        # not show is presence. Its sentence may not be the absence sentence,
        # and the word "install" may not appear in it at all.
        self.assertIn("case SystemAppLauncher::Refusal::HiddenEntry:", COMPOSER_CPP)
        head, _, tail = COMPOSER_CPP.partition("Refusal::HiddenEntry:")
        arm = tail.split("case ")[0]
        self.assertIn("hidden from this session", arm)
        self.assertNotIn("install", arm.lower())

    def test_the_launcher_enum_names_both_facts(self):
        # The composer can only be honest if the launcher distinguishes the two
        # causes it renders. One enum, both arms, in the launcher's own header.
        launcher_h = (CLASSIC / "SystemAppLauncher.h").read_text(encoding="utf-8")
        self.assertRegex(
            launcher_h,
            r"enum class Refusal \{ None, NotInstalled, HiddenEntry, Disabled, Unsupported \};")


# --------------------------------------------------------------------------
# 2. The QML sentences, executed
# --------------------------------------------------------------------------

class LauncherSentencesTests(unittest.TestCase):
    NAME = "Mail"

    def _lines(self, tokens):
        """Sentence for each token; ``None`` means no bridge in the context."""
        program = "\n".join((
            qml_function(LAUNCHER, "refusalToken"),
            qml_function(LAUNCHER, "launchRefusalLine"),
            "const tokens = %s;" % json.dumps(tokens),
            "const out = [];",
            "tokens.forEach(function (t) {",
            "  globalThis.canopySystemLauncher = (t === null) ? undefined",
            "      : { refusal: function () { return t; } };",
            "  out.push(launchRefusalLine(%s));" % json.dumps(self.NAME),
            "});",
            "console.log(JSON.stringify(out));",
        ))
        return run_js(program)

    def test_each_token_says_its_own_cause(self):
        sent = dict(zip(["not-installed", "hidden", "disabled", "unsupported",
                         "available", None], self._lines(
                             ["not-installed", "hidden", "disabled", "unsupported",
                              "available", None])))
        self.assertIn(ABSENT, sent["not-installed"])
        self.assertIn("hidden from this session", sent["hidden"])
        self.assertIn(OFF, sent["disabled"])
        self.assertIn(NO_ENTRY, sent["unsupported"])
        self.assertIn(FAILED_LAUNCH, sent["available"])
        # No bridge in the preview is not a claim about the machine.
        self.assertIn("is not connected in this preview", sent[None])
        self.assertNotIn(ABSENT, sent[None])

    def test_negative_control_absence_only_with_not_installed(self):
        tokens = ["not-installed", "hidden", "disabled", "unsupported",
                  "available", None]
        for token, sentence in zip(tokens, self._lines(tokens)):
            with self.subTest(token=token):
                if token != "not-installed":
                    self.assertNotIn(ABSENT, sentence)
                    # "installed" must not appear at all: "not installed",
                    # "could not be installed" -- any of them would be a claim
                    # the launcher never made.
                    self.assertNotIn("install", sentence.lower())

    def test_negative_control_a_disabled_launcher_is_not_a_failed_start(self):
        tokens = ["not-installed", "disabled", "unsupported", "available", None]
        sent = dict(zip(tokens, self._lines(tokens)))
        # The Mail-class lie in one line: the launcher was off, so nothing was
        # handed to GIO and nothing "could not be launched".
        self.assertNotIn(FAILED_LAUNCH, sent["disabled"])
        self.assertNotIn(FAILED_LAUNCH, sent["unsupported"])
        self.assertNotIn(FAILED_LAUNCH, sent[None])


class FilesFooterTests(unittest.TestCase):
    def _lines(self, pairs):
        """pairs: [(token, probeReady)] -> sentence per pair."""
        program = "\n".join((
            qml_string_property(PREVIEW, "fileManagerRefusalToken"),
            qml_string_property(PREVIEW, "fileManagerUnavailableLine"),
            "const pairs = %s;" % json.dumps(pairs),
            "const out = [];",
            "pairs.forEach(function (p) {",
            "  globalThis.canopySystemLauncher = (p[0] === null) ? undefined",
            "      : { refusal: function () { return p[0]; } };",
            "  globalThis.preview = { fileManagerDockName: 'Files',",
            "                         fileManagerProbeReady: p[1] };",
            "  preview.fileManagerRefusalToken = fileManagerRefusalToken();",
            "  out.push(fileManagerUnavailableLine());",
            "});",
            "console.log(JSON.stringify(out));",
        ))
        return run_js(program)

    def test_each_condition_names_itself(self):
        pairs = [["not-installed", True], ["disabled", True],
                 ["unsupported", True], [None, True], [None, False]]
        sent = self._lines(pairs)
        self.assertEqual(sent[0], "No file manager is installed")
        self.assertEqual(sent[1], "File launching is off in this session")
        self.assertEqual(sent[2], "No desktop entry support in this build")
        self.assertEqual(sent[3], "No usable file manager backend")
        self.assertEqual(sent[4], "No file manager probe from the host")

    def test_a_hidden_entry_is_named_as_hidden_not_missing(self):
        # Present but not shown. The footer keeps its width budget, so the
        # sentence is short - but it may not borrow the absence claim.
        sentence = self._lines([["hidden", True]])[0]
        self.assertEqual(sentence, "File manager is hidden from this session")
        self.assertNotIn("install", sentence.lower())
        self.assertNotIn("no file manager", sentence.lower())

    def test_negative_control_a_resolvable_launch_is_not_called_absent(self):
        # The footer is only shown when the action path failed. A launcher that
        # answers "available" is a working candidate, so the sentence falls
        # back to the probe's own fact and must never say a program is missing.
        sentence = self._lines([["available", True]])[0]
        self.assertEqual(sentence, "No usable file manager backend")
        self.assertNotIn("installed", sentence.lower())
        self.assertNotIn("bridge unavailable", sentence)

    def test_negative_control_no_bridge_word_and_no_false_absence(self):
        pairs = [["not-installed", True], ["disabled", True],
                 ["unsupported", True], [None, True], [None, False]]
        for pair, sentence in zip(pairs, self._lines(pairs)):
            with self.subTest(pair=pair):
                # The footer used to print "bridge unavailable" while the
                # bridge was connected and merely refused: one phrase for four
                # different facts.
                self.assertNotIn("bridge unavailable", sentence)
                if pair[0] != "not-installed":
                    self.assertNotIn("is installed", sentence)


class SettingsSentencesTests(unittest.TestCase):
    def _lines(self, tokens):
        program = "\n".join((
            "globalThis.settingsApp = 'systemsettings';",
            qml_function(SETTINGS, "settingsRefusalToken"),
            qml_function(SETTINGS, "settingsUnavailableLine"),
            "const tokens = %s;" % json.dumps(tokens),
            "const out = [];",
            "tokens.forEach(function (t) {",
            "  globalThis.canopySystemLauncher = (t === null) ? undefined",
            "      : { refusal: function () { return t; } };",
            "  out.push(settingsUnavailableLine());",
            "});",
            "console.log(JSON.stringify(out));",
        ))
        return run_js(program)

    def test_each_token_says_its_own_cause(self):
        tokens = ["disabled", "not-installed", "unsupported", "available", None]
        sent = self._lines(tokens)
        self.assertEqual(sent[0], "system app launching is off in this session")
        self.assertEqual(sent[1], "no Settings program is installed")
        self.assertEqual(sent[2], "this build has no desktop entry support")
        self.assertEqual(sent[3], "the Settings program could not be started")
        self.assertEqual(sent[4], "no system application bridge is connected")

    def test_a_hidden_entry_is_named_as_hidden_not_missing(self):
        sentence = self._lines(["hidden"])[0]
        self.assertEqual(sentence,
                         "the Settings program is hidden from this session")
        self.assertNotIn("install", sentence.lower())

    def test_negative_control_the_bridge_is_never_the_blamed_cause(self):
        tokens = ["disabled", "not-installed", "unsupported", "available"]
        for token, sentence in zip(tokens, self._lines(tokens)):
            with self.subTest(token=token):
                # "host control bridge disabled" was printed for every false
                # canLaunch(), including a missing program and a build with no
                # entry support, where the bridge is not the cause at all.
                self.assertNotIn("bridge disabled", sentence)
                self.assertNotIn("host control bridge", sentence)

    def test_the_buttons_spoken_description_reads_the_derived_answer(self):
        # #1110's published settings entry replaced the handler's own refusal
        # with three sentences of its own ("no settings-page launch entry", an
        # unreadable target, and a refused launch), so the derived line has one
        # reader left in this panel: the Settings button's spoken description,
        # which is the surface with no other answer to give. It reads the
        # function rather than a copy of the vocabulary, and the entry guard's
        # sentence is the fact it checked.
        self.assertEqual(SETTINGS.count("settingsUnavailableLine()"), 2)
        self.assertIn('"Unavailable — " + settingsPanel.settingsUnavailableLine()',
                      SETTINGS)
        self.assertIn('if (!settingsEntryAvailable())', SETTINGS)

    def test_an_unreadable_row_is_not_reported_as_no_store(self):
        # Two different facts used to share one sentence: no adapter at all,
        # and an adapter that answered with a row nobody could read.
        self.assertIn(
            '"Unavailable — the preferences store returned an unreadable row"',
            SETTINGS)
        self.assertIn(
            '"Unavailable — no persisted preference store"', SETTINGS)
        # Negative control: the unreadable-row branch may not fall through to
        # the no-store sentence.
        branch = SETTINGS.split("return fallbackView(key,")[1]
        self.assertIn("unreadable row", branch.split(")")[0])


# --------------------------------------------------------------------------
# 3. Surfaces the audit cleared: the property that makes them honest
# --------------------------------------------------------------------------

def function_body(source: str, signature: str) -> str:
    start = source.index(signature)
    rest = source[start:]
    end = rest.find("\n}\n")
    if end < 0:
        end = len(rest)
    return rest[:end]


class ClearedSurfacesTests(unittest.TestCase):
    def test_terminal_backend_names_the_programs_it_probed(self):
        body = function_body(TERMINAL_CPP,
                             "QString TerminalBackend::statusReason() const")
        self.assertIn("probed %1 on PATH", body)
        self.assertIn("present but not executable", body)
        # Negative control: a probe that found nothing may not claim the
        # programs are not installed -- it only knows they are not on PATH.
        self.assertNotIn("not installed", body)

    def test_file_manager_backend_names_the_programs_it_probed(self):
        body = function_body(FILEMANAGER_CPP,
                             "QString FileManagerBackend::reason() const")
        self.assertIn("probed %1 on PATH", body)
        self.assertIn("present but not executable", body)
        # Negative control: a probe that found nothing may not claim the
        # programs are not installed -- it only knows they are not on PATH.
        self.assertNotIn("not installed", body)
        # Disabled is a different fact from absent, and says so.
        self.assertIn("launching is disabled", body)

    def test_terminal_reason_prefers_the_failed_attempts_own_cause(self):
        # The dock card once said "Terminal unavailable - Terminal backend
        # ready" because reason() re-ran the probe and answered with the probe's
        # glow instead of the attempt's failure.
        body = function_body(TERMINAL_CPP, "QString TerminalBackend::reason() const")
        self.assertIn("m_lastFailure", body)
        self.assertIn("statusReason()", body)

    def test_notification_lines_are_a_total_map_over_probed_states(self):
        from canopy_features.notifications import panel_model as model
        lines = model.STATUS_LINES
        # Every state the probe can return as *degraded* has a sentence; the
        # key is the observation itself, so no sentence is a guess.
        for status in (model.STATUS_CORRUPT, model.STATUS_OVERSIZED,
                       model.STATUS_UNREADABLE,
                       model.STATUS_UNSUPPORTED_VERSION,
                       model.STATUS_READ_ONLY, model.STATUS_UNAVAILABLE,
                       model.STATUS_ERROR):
            with self.subTest(status=status):
                self.assertIn(status, lines)
        for sentence in lines.values():
            self.assertTrue(sentence.startswith("Dismissals unavailable - "),
                            sentence)
        # One sentence per fact: two states sharing a line would tell the user
        # the wrong cause for one of them.
        self.assertEqual(len(set(lines.values())), len(lines))

    def test_negative_control_a_working_store_has_no_refusal_sentence(self):
        # The sentence names a degraded store. A healthy store -- including the
        # ordinary "missing" empty store -- must produce no sentence at all, so
        # "Dismissals unavailable" can never appear while dismissal works.
        from canopy_features.notifications import panel_model as model

        class HealthyStore:
            status = "missing"   # an empty store is healthy
            writable = True

            def prune(self, horizon):
                return 0

            def is_dismissed(self, identity):
                return False

        view = model.NotificationPanelModel(HealthyStore()).render([])
        self.assertEqual(view.status_line, "")
        self.assertFalse(view.degraded)
        # Negative control, stated as data: neither healthy spelling is a key.
        self.assertNotIn(model.STATUS_OK, model.STATUS_LINES)
        self.assertNotIn("missing", model.STATUS_LINES)

    def test_preferences_disclosures_are_all_reachable(self):
        from canopy_features.settings import preferences_store as store
        import inspect
        source = inspect.getsource(store)
        names = [n for n in dir(store) if n.startswith("DISCLOSURE_")]
        self.assertGreaterEqual(len(names), 6)
        for name in names:
            with self.subTest(name=name):
                self.assertGreaterEqual(
                    source.count(name), 2,
                    "%s is declared but never used" % name)

    def test_file_browse_feedback_never_claims_absence_of_a_package(self):
        from canopy_features.apps import file_browse_feedback as feedback
        for reason, sentence in feedback.FEEDBACK.items():
            with self.subTest(reason=reason):
                self.assertNotIn("not installed", sentence.lower())
        self.assertIn("could not be found",
                      feedback.FEEDBACK[feedback.REASON_HANDLER_MISSING])


if __name__ == "__main__":
    unittest.main()
