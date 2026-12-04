"""Pin the evidence behind ADR-0007's open preference-propagation question.

This file asserts only what exists in the tree at the change base. It does not
implement, simulate or predict any of the three candidate owners; it pins:

* the observed save/notification call chain, line by line;
* that the dependent reduced-motion policy is exposed but has no QML consumer;
* that the Python preference store has no subscriber and no host registration;
* that the ``DECISION REQUIRED`` marker exists, names the owner and sits in the
  ``preference_change`` section;
* that each option's falsifiable "what breaks" claim still describes the tree;
* that removing the marker is detected (negative control).

All checks are source-level. No Qt build, QML engine, desktop session or VM is
touched, and none is claimed.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "prototype" / "classic" / "SettingsPanel.qml"
MAIN = ROOT / "prototype" / "classic" / "main.cpp"
STORE = ROOT / "canopy_features" / "settings" / "preferences_store.py"
ADR = ROOT / "docs" / "decisions" / "ADR-0007-unhandled-intents.md"

MARKER_LINE = "> DECISION REQUIRED — `preference_change` propagation."
OWNER_LINE = "> Owner: repository owner (`DevTunaSoft`)."
SECTION_START = "## preference_change"
SECTION_END = "## What the table now reports"
STORE_TOKENS = ("connect", "subscribe", "listener", "callback", "signal")
OPTION_FIELDS = (
    "*Changes:*",
    "*What breaks:*",
    "*What a test can assert:*",
    "*Cost:*",
    "*Owner must accept:*",
)
PRODUCTION_DIRS = ("prototype", "canopy_features", "canopy_core",
                   "canopy_supervisor", "tools")
PRODUCTION_SUFFIXES = (".py", ".qml", ".cpp", ".h", ".rs")


def source(path):
    return path.read_text(encoding="utf-8")


def preference_section(text):
    start = text.index(SECTION_START)
    end = text.index(SECTION_END, start)
    return text[start:end]


def marker_errors(text):
    """Return every missing marker fact; empty means the marker is intact."""
    errors = []
    if MARKER_LINE not in text:
        errors.append("DECISION REQUIRED marker line missing")
    if OWNER_LINE not in text:
        errors.append("marker does not name the repository owner")
    try:
        section = preference_section(text)
    except ValueError:
        errors.append("preference_change section missing")
    else:
        if MARKER_LINE not in section:
            errors.append("marker is outside the preference_change section")
        if OWNER_LINE not in section:
            errors.append("owner line is outside the preference_change section")
    if not re.search(r"^> DECISION REQUIRED — `preference_change` propagation\.$",
                     text, re.MULTILINE):
        errors.append("marker is not the expected single-line shape")
    return errors


def production_files():
    for name in PRODUCTION_DIRS:
        base = ROOT / name
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if path.is_file() and path.suffix in PRODUCTION_SUFFIXES:
                yield path


class ObservedCallChainTests(unittest.TestCase):
    def test_panel_confirms_the_durable_write_before_emitting(self):
        text = source(PANEL)
        call = text.index(
            "accepted = preferencesController().setPreference(key, value) === true")
        confirm = text.index("if (accepted && viewFor(key).value === value)")
        emit = text.index("            preferenceChanged(key, value)")
        fail = text.index("preferenceSaveFailed(key, value)")
        self.assertLess(call, confirm)
        self.assertLess(confirm, emit)
        self.assertLess(emit, fail)

    def test_compiled_shell_injects_the_cpp_bridge_ahead_of_store_fallbacks(self):
        panel = source(PANEL)
        injected = panel.index("var injected = trustedController(controller)")
        store = panel.index('typeof canopyPreferencesStore !== "undefined"')
        bridge = panel.index('typeof canopySettingsPreferences')
        self.assertLess(injected, store)
        self.assertLess(store, bridge)
        main = source(MAIN)
        block = main[main.index('initial.insert(QStringLiteral("controller")'):
                     main.index('initial.insert(QStringLiteral("controller")') + 200]
        self.assertIn("QVariant::fromValue<QObject *>(&settingsPreferences)", block)

    def test_cpp_bridge_emits_only_after_sync_and_one_connection_reaches_policy(self):
        main = source(MAIN)
        start = main.index("Q_INVOKABLE bool setPreference")
        end = main.index("QString reducedMotion() const", start)
        body = main[start:end]
        self.assertLess(body.index("m_settings.sync();"),
                        body.index("emit preferenceChanged(key, value);"))
        self.assertEqual(main.count("&SettingsPreferencesBridge::preferenceChanged"), 1)
        at = main.index("&SettingsPreferencesBridge::preferenceChanged")
        window = main[at:at + 400]
        self.assertIn("reducedMotion.setUserPreference(value)", window)
        self.assertIn('QStringLiteral("reduced_motion")', window)

    def test_reduced_motion_is_exposed_but_no_qml_consumer_exists(self):
        main = source(MAIN)
        self.assertIn(
            'QStringLiteral("canopyReducedMotion"), &reducedMotion', main)
        for path in ROOT.rglob("*.qml"):
            text = source(path)
            with self.subTest(qml=path.name):
                self.assertNotIn("canopyReducedMotion", text)
                self.assertNotIn("duration(", text)
                self.assertNotIn("motionAllowed(", text)

    def test_store_has_no_subscriber_and_no_production_registration(self):
        store = source(STORE)
        for token in STORE_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, store)
        self.assertNotIn("QObject", store)
        self.assertIn("class PreferencesStore:", store)
        self.assertNotIn("class PreferencesStore(", store)

        mentions = []
        for path in production_files():
            if "canopyPreferencesStore" in source(path):
                mentions.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(mentions, ["prototype/classic/SettingsPanel.qml"])

        instantiated = [
            path.relative_to(ROOT).as_posix()
            for path in (ROOT / "canopy_features").rglob("*.py")
            if "PreferencesStore(" in source(path)
        ]
        self.assertEqual(instantiated, [])


class DecisionMarkerTests(unittest.TestCase):
    def test_marker_is_present_and_names_the_repository_owner(self):
        doc = source(ADR)
        self.assertEqual(marker_errors(doc), [])

    def test_marker_sits_inside_the_preference_change_section(self):
        section = preference_section(source(ADR))
        self.assertIn(MARKER_LINE, section)
        self.assertIn(OWNER_LINE, section)
        self.assertLess(section.index(MARKER_LINE),
                        section.index("#### The three candidates"))

    def test_negative_control_removing_the_marker_is_detected(self):
        doc = source(ADR)
        self.assertEqual(marker_errors(doc), [])
        self.assertTrue(marker_errors(doc.replace(MARKER_LINE, "", 1)))
        self.assertTrue(marker_errors(doc.replace(OWNER_LINE, "", 1)))


class OptionInvariantTests(unittest.TestCase):
    def option_blocks(self):
        doc = source(ADR)
        section = preference_section(doc)
        starts = [section.index("**Option %s —" % letter)
                  for letter in ("A", "B", "C")]
        ends = starts[1:] + [section.index("#### Invariants checked today")]
        return [section[start:end] for start, end in zip(starts, ends)]

    def test_each_option_documents_all_five_required_fields(self):
        for letter, block in zip("ABC", self.option_blocks()):
            for field in OPTION_FIELDS:
                with self.subTest(option=letter, field=field):
                    self.assertIn(field, block)

    def test_option_a_invariant_panel_is_policy_free_today(self):
        self.assertNotIn("canopyReducedMotion", source(PANEL))
        self.assertIn(
            "`prototype/classic/SettingsPanel.qml` contains no "
            "`canopyReducedMotion`", source(ADR))

    def test_option_b_invariant_exactly_one_delivery_path_today(self):
        main = source(MAIN)
        self.assertEqual(main.count("&SettingsPreferencesBridge::preferenceChanged"), 1)
        self.assertNotIn("SIGNAL(preferenceChanged", main)
        self.assertIsNone(
            re.search(r"settingsOverlay[^\n]*\n[^\n]*preferenceChanged", main))
        self.assertIsNone(
            re.search(r"preferenceChanged[^\n]*\n[^\n]*settingsOverlay", main))

    def test_option_c_invariant_store_is_observer_free(self):
        store = source(STORE)
        for token in STORE_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, store)
        self.assertNotIn("QObject", store)
        self.assertIn("Decisions are pure functions", store)
        for qt in ("PySide", "PyQt", "QtQml"):
            with self.subTest(qt=qt):
                self.assertNotIn(qt, store)
        self.assertIn("every import is\n  standard library", source(ADR))

    def test_ranking_states_a_criterion_and_a_recommendation(self):
        doc = source(ADR)
        self.assertIn("*Criterion:*", doc)
        self.assertIn("*Recommendation:* **B**", doc)
        order = [doc.index("1. **B"), doc.index("2. **A"), doc.index("3. **C")]
        self.assertEqual(order, sorted(order))

    def test_no_option_is_implemented_and_the_signal_stays_unhandled(self):
        panel = source(PANEL)
        self.assertNotIn("onPreferenceChanged", panel)
        self.assertNotIn("preferenceChanged.connect", panel)
        self.assertNotIn("Connections", panel)
        self.assertEqual(panel.count("preferenceChanged("), 2)  # decl + emit
        self.assertIn("Nothing above is implemented", source(ADR))


if __name__ == "__main__":
    unittest.main()
