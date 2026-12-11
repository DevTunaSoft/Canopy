"""C-100 #1092: the power vocabulary must be able to say "Fully charged".

The kernel names five battery states. Two of them -- ``Full`` (plugged in and
topped off) and ``Not charging`` (plugged in and held below full) -- are real
observations that the published vocabulary could not express, so the product
said ``unknown`` (meaning "no information") while the kernel was stating the
fact plainly.

This gate pins the fix at both ends:

* the contract vocabulary (``status_contracts`` + ``quick_controls_state``)
  parses each kernel word to exactly one token and exactly one sentence;
* both panels (``QuickControlsOverlay.qml`` and ``SettingsPanel.qml``) render
  those two tokens through their own label function, executed here under
  ``node`` -- not merely grepped;
* ``unknown`` keeps its single meaning: it is what an absent or silent battery
  produces, never what a named kernel state produces.

Two negative controls run the same code with the mapping removed, so the tests
cannot pass against a tree where the words are gone.

Static/synthetic: no Qt compile, no shell launch, no host probe, no screen
reader. Every view is a literal supplied here.

Run: python -m unittest tests.test_c100_power_vocabulary -v
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from canopy_features.quick_controls import host_status_producer as producer
from canopy_features.quick_controls import status_contracts as contracts
from canopy_features.system import quick_controls_state as state

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
    from tests.qml_source_support import ROOT, qml_function
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
    from qml_source_support import ROOT, qml_function

QUICK = (ROOT / "prototype" / "classic" / "QuickControlsOverlay.qml").read_text(
    encoding="utf-8")
PANEL = (ROOT / "prototype" / "classic" / "SettingsPanel.qml").read_text(
    encoding="utf-8")

SOURCE = "host-status-file"
FULL = "full"
NOT_CHARGING = "not_charging"
FULL_LABEL = "Fully charged"
NOT_CHARGING_LABEL = "Plugged in, not charging"
UNKNOWN_LABEL = "Unknown — no host status"
# The sentence the panel and the quick controls both own for "the probe
# answered, and it has no power observation to report".
UNREPORTED_POWER = "Unavailable — no battery was observed"


def run_js(program: str):
    """Execute a JS program under node; skip when node is not installed."""
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("node is not installed")
    with tempfile.TemporaryDirectory() as root:
        script = Path(root) / "power_vocabulary.js"
        script.write_text(program, encoding="utf-8")
        # node can spawn; a direct timed call would kill only the interpreter and
        # leave whatever it started holding the pipes.
        completed = run_required(
            [node, str(script)], 60,
            label="node running the panel label function")
    if completed.returncode != 0:
        raise AssertionError("node refused the panel function: "
                             + completed.stderr.strip()[:400])
    return json.loads(completed.stdout)


def quick_labels(tokens):
    program = "\n".join((
        qml_function(QUICK, "labelForStatus"),
        "const tokens = " + json.dumps(list(tokens)) + ";",
        "console.log(JSON.stringify(tokens.map(t => labelForStatus(t))));",
    ))
    return run_js(program)


def quick_sentences(views):
    program = "\n".join((
        qml_function(QUICK, "labelForStatus"),
        qml_function(QUICK, "observedSentence"),
        "const views = " + json.dumps(views) + ";",
        "console.log(JSON.stringify(views.map(v => observedSentence("
        "\"power\", v))));",
    ))
    return run_js(program)


def panel_labels(tokens):
    program = "\n".join((
        qml_function(PANEL, "powerStatusLabel"),
        "const tokens = " + json.dumps(list(tokens)) + ";",
        "console.log(JSON.stringify(tokens.map(t => powerStatusLabel(t))));",
    ))
    return run_js(program)


def panel_sentences(views):
    program = "\n".join((
        qml_function(PANEL, "powerStatusLabel"),
        qml_function(PANEL, "hostStatusAdapter"),
        qml_function(PANEL, "hostUnreportedSentence"),
        qml_function(PANEL, "hostStateSentence"),
        "const views = " + json.dumps(views) + ";",
        "let index = 0;",
        "const canopyHostStatus = { view: () => views[index++] };",
        "const out = views.map(() => hostStateSentence(\"power\"));",
        "console.log(JSON.stringify(out));",
    ))
    return run_js(program)


def snapshot(*, charging=None, percent=98):
    return producer.compose(source=SOURCE, battery_charging=charging,
                            volume_percent=percent)


class TheContractNamesFiveBatteryStates(unittest.TestCase):
    def test_the_power_vocabulary_has_the_four_named_states(self):
        self.assertEqual(contracts.KNOWN_STATUSES["power"],
                         {"charging", "discharging", FULL, NOT_CHARGING})
        self.assertEqual(state.STATUS_TOKENS["power"],
                         {"charging", "discharging", FULL, NOT_CHARGING,
                          "unknown"})

    def test_the_labels_are_the_words_a_person_says(self):
        self.assertEqual(state.STATUS_LABELS[FULL], FULL_LABEL)
        self.assertEqual(state.STATUS_LABELS[NOT_CHARGING],
                         NOT_CHARGING_LABEL)

    def test_each_state_is_spelled_one_way_only(self):
        spellings = set(contracts.POWER_KERNEL_STATUS.values())
        self.assertLessEqual(spellings, {FULL, NOT_CHARGING, "charging",
                                         "discharging", "unknown"})
        self.assertNotIn("not-charging", spellings,
                         "the hyphenated spelling must never be a token")
        self.assertNotIn("not-charging", state.STATUS_TOKENS["power"])

    def test_full_parses_to_the_full_token(self):
        record = contracts.from_snapshot(
            snapshot(charging=False), battery_status="Full").record("power")
        self.assertEqual(record.status, FULL)
        self.assertEqual(record.status_label, FULL_LABEL)

    def test_not_charging_parses_to_one_token_from_every_kernel_spelling(self):
        for word in ("Not charging", "not charging", "NOT CHARGING",
                     "not-charging", "not_charging", "  Not charging\n"):
            with self.subTest(word=word):
                record = contracts.from_snapshot(
                    snapshot(charging=False),
                    battery_status=word).record("power")
                self.assertEqual(record.status, NOT_CHARGING)
                self.assertEqual(record.status_label, NOT_CHARGING_LABEL)

    def test_both_states_are_observations_and_inherit_a_named_state(self):
        # "full" inherits the "charging" path: a named, observed state.
        # "not_charging" inherits "discharging": a named, observed state with
        # no control attached. Neither ever falls back to "unknown".
        for word, token in (("Full", FULL), ("Not charging", NOT_CHARGING)):
            with self.subTest(word=word):
                record = contracts.from_snapshot(
                    snapshot(charging=False),
                    battery_status=word).record("power")
                self.assertEqual(record.status, token)
                self.assertTrue(record.observed, token)
                self.assertNotEqual(record.status, contracts.UNKNOWN)

    def test_an_absent_or_silent_battery_stays_unknown(self):
        absent = contracts.from_snapshot(snapshot(charging=None))
        self.assertEqual(absent.record("power").status, contracts.UNKNOWN)
        self.assertFalse(absent.record("power").observed)
        self.assertEqual(absent.record("power").status_label, UNKNOWN_LABEL)

    def test_the_kernel_word_unknown_is_still_no_information(self):
        record = contracts.from_snapshot(
            snapshot(charging=None), battery_status="unknown").record("power")
        self.assertEqual(record.status, contracts.UNKNOWN)
        self.assertFalse(record.observed)

    def test_an_unrecognised_word_is_refused_not_widened_into_unknown(self):
        for word in ("Melting", "FULLL", "0", "x" * 40, 7, True):
            with self.subTest(word=repr(word)):
                with self.assertRaises(contracts.StatusContractError):
                    contracts.from_snapshot(snapshot(), battery_status=word)

    def test_a_word_that_contradicts_the_boolean_is_refused(self):
        with self.assertRaises(contracts.StatusContractError):
            contracts.from_snapshot(snapshot(charging=True),
                                    battery_status="Full")
        with self.assertRaises(contracts.StatusContractError):
            contracts.from_snapshot(snapshot(charging=False),
                                    battery_status="Charging")

    def test_an_absence_event_cannot_carry_a_power_word(self):
        with self.assertRaises(contracts.StatusContractError):
            contracts.from_snapshot(producer.unavailable(source=SOURCE),
                                    battery_status="Full")

    def test_the_boolean_facts_are_unchanged(self):
        self.assertEqual(contracts.from_snapshot(snapshot(charging=True))
                         .record("power").status, "charging")
        self.assertEqual(contracts.from_snapshot(snapshot(charging=False))
                         .record("power").status, "discharging")

    def test_the_contract_refuses_to_import_without_the_new_labels(self):
        """Negative control: the label table is load-bearing, not decorative."""
        for token in (FULL, NOT_CHARGING):
            with self.subTest(token=token):
                stripped = {key: value for key, value in
                            state.STATUS_LABELS.items() if key != token}
                original = contracts.STATUS_LABELS
                contracts.STATUS_LABELS = stripped
                try:
                    with self.assertRaises(RuntimeError):
                        contracts._check_vocabulary()
                finally:
                    contracts.STATUS_LABELS = original


class QuickControlsRendersBothStates(unittest.TestCase):
    def test_both_labels_are_in_the_quick_controls_panel(self):
        self.assertEqual(quick_labels([FULL, NOT_CHARGING]),
                         [FULL_LABEL, NOT_CHARGING_LABEL])

    def test_known_status_accepts_both_power_tokens(self):
        program = "\n".join((
            qml_function(QUICK, "labelForStatus"),
            qml_function(QUICK, "knownStatus"),
            "console.log(JSON.stringify(["
            "knownStatus(\"power\", \"full\"),"
            "knownStatus(\"power\", \"not_charging\"),"
            "knownStatus(\"power\", \"unknown\")]));",
        ))
        self.assertEqual(run_js(program), [True, True, True])

    def test_the_quick_controls_row_says_each_state(self):
        sentences = quick_sentences([
            {"domain": "power", "status": FULL,
             "detail_kind": "battery", "detail_value": 98},
            {"domain": "power", "status": NOT_CHARGING,
             "detail_kind": "battery", "detail_value": 79},
        ])
        self.assertEqual(sentences,
                         [FULL_LABEL + " · 98%",
                          NOT_CHARGING_LABEL + " · 79%"])

    def test_the_power_row_still_wins_before_the_token_sentence(self):
        # #1044's row-naming order depends on this call order: the total power
        # row first, then the badge-state sentence.
        sentence = qml_function(QUICK, "sentenceFor")
        self.assertLess(sentence.index("powerSentence(view)"),
                        sentence.index("observedSentence(domain, view)"))

    def test_a_removed_mapping_fails_the_panel_contract(self):
        """Negative control: delete the label and the row loses the state."""
        stripped = QUICK.replace(
            '        case "full": return "Fully charged"\n', "")
        self.assertNotEqual(stripped, QUICK)
        program = "\n".join((
            qml_function(stripped, "labelForStatus"),
            "console.log(JSON.stringify(labelForStatus(\"full\")));",
        ))
        self.assertEqual(run_js(program), UNKNOWN_LABEL)


class SettingsRendersBothStates(unittest.TestCase):
    def test_both_labels_are_in_the_settings_panel(self):
        self.assertEqual(panel_labels([FULL, NOT_CHARGING]),
                         [FULL_LABEL, NOT_CHARGING_LABEL])

    def test_the_settings_power_row_says_each_state(self):
        sentences = panel_sentences([
            {"domain": "power", "status": FULL, "status_label": FULL_LABEL,
             "detail_kind": "battery", "detail_value": 100},
            {"domain": "power", "status": NOT_CHARGING,
             "status_label": NOT_CHARGING_LABEL,
             "detail_kind": "battery", "detail_value": 60},
        ])
        self.assertEqual(sentences,
                         [FULL_LABEL + " · 100%",
                          NOT_CHARGING_LABEL + " · 60%"])

    def test_the_settings_row_names_a_battery_the_probe_never_observed(self):
        # The probe answered, and it carries no power observation: a desktop,
        # a VM or a container. The row must say which fact is missing, exactly
        # as network, audio and session do -- an empty sentence is a row that
        # says nothing at all, and the compiled settings fixture refuses it.
        sentences = panel_sentences([
            {"domain": "power", "status": "unknown",
             "status_label": UNKNOWN_LABEL, "observed": False,
             "source": "none", "detail_kind": "", "detail_value": -1},
        ])
        self.assertEqual(sentences, [UNREPORTED_POWER])

    def test_the_settings_row_refuses_a_label_the_vocabulary_did_not_write(self):
        sentences = panel_sentences([
            {"domain": "power", "status": FULL, "status_label": "Charging",
             "detail_kind": "battery", "detail_value": 100},
            {"domain": "power", "status": "unknown",
             "status_label": UNKNOWN_LABEL,
             "detail_kind": "battery", "detail_value": 100},
        ])
        self.assertEqual(sentences, ["", ""],
                         "an observed row must never borrow another word, and "
                         "an unknown battery must stay unknown")

    def test_the_settings_power_row_is_read_only_never_unavailable(self):
        self.assertIn('readonlyMarker: "Read-only"', PANEL)
        self.assertIn("readOnly: true", PANEL)
        self.assertIn("settingsPanel.rowBadgeFor(modelData)", PANEL)
        view = qml_function(PANEL, "viewFor")
        self.assertIn('if (key === "power")', view)
        self.assertIn("hostStateSentence(\"power\")", view)


if __name__ == "__main__":
    unittest.main()
