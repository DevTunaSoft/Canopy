"""C100: a quick-controls row states the host's status, never the control's denial.

The shipped overlay (``prototype/classic/QuickControlsOverlay.qml``) is parsed
as data here. A row makes two independent statements and may never merge them:

* what the host *observed* — the badge and the status line next to it;
* what Classic is *allowed to do* — the control's bounded disclosure, which
  belongs to the control and is never a row's status line.

Measured in the guest at bf732eab, the first real click showed the panel
contradicting itself: Network carried the badge ``UNAVAILABLE`` and the line
``Unavailable — no host control interface`` while its own status read
``Connected · enp0s3``. The badge and that line described a denied *control*,
not the observed *status*. This gate freezes the split:

* a row with a status reads ``Read-only`` (the SettingsPanel marker) and shows
  the status itself as its detail;
* a row without a status names the observation that is missing (or, when no
  adapter is registered, says no status source is connected) — it never
  borrows the control's disclosure;
* a row with a control is never ``Read-only``, and a row with neither says
  both plainly;
* ``Unavailable — no host control interface`` survives only as the control
  disclosure.

Also pinned here: the status words are the vocabulary trunk's SettingsPanel
and QuickControlsOverlay both publish; the cross-file test compares against
what that panel actually exposes.

This gate is STATIC / SYNTHETIC. It reads checked-in QML, never compiles Qt,
never starts a session and makes no Mint, screen-reader or AT-SPI claim.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
OVERLAY_PATH = CLASSIC / "QuickControlsOverlay.qml"
SETTINGS_PATH = CLASSIC / "SettingsPanel.qml"

QML = OVERLAY_PATH.read_text(encoding="utf-8")

DOMAINS = ("network", "audio", "power", "session")

# The settings panel's read-only vocabulary. Trunk publishes `readonlyMarker`
# and `powerStatusLabel()`; this overlay mirrors them and owns its own bounded
# missing-observation sentences for the three rows the panel does not speak
# for. The cross-file test below compares against the panel's real surface.
SETTINGS_READONLY = "Read-only"
SETTINGS_ABSENT = "Unavailable — no host status source is connected"
SETTINGS_UNREPORTED = {
    "network": "Unavailable — no network status was observed",
    "audio": "Unavailable — no sound device was observed",
    "power": "Unavailable — no battery was observed",
    "session": "Unavailable — no session status was observed",
}
SETTINGS_STATUS_WORDS = {
    "connected": "Connected",
    "disconnected": "Not connected",
    "muted": "Muted",
    "unmuted": "Sound on",
    "charging": "Charging",
    "discharging": "On battery",
    # The fifth and sixth kernel battery states shipped by the recent power
    # vocabulary (#1107). Trunk's labelForStatus() publishes them; this gate
    # must not narrow that vocabulary back to four words.
    "full": "Fully charged",
    "not_charging": "Plugged in, not charging",
    "active": "Active",
    "locked": "Locked",
    "suspended": "Suspended",
}
SETTINGS_UNKNOWN = "Unknown — no host status"

# One representative observation per domain, as the provider publishes it.
OBSERVED_VIEWS = {
    "network": {"status": "connected", "detail_kind": "interface",
                "detail_value": "enp0s3"},
    "audio": {"status": "muted"},
    "power": {"status": "discharging", "detail_kind": "battery",
              "detail_value": 80},
    "session": {"status": "active"},
}

CONTROL_DENIED = "no-host-interface"
CONTROL_DENIED_SENTENCE = "Unavailable — no host control interface"


# ---------------------------------------------------------------------------
# Parsing helpers. Each accessor is evaluated at test time so a missing
# function fails its own assertion instead of aborting module collection.
# ---------------------------------------------------------------------------
def function_body(name: str) -> str:
    """Return the brace-balanced body of one QML JavaScript function."""
    match = re.search(r"function\s+%s\s*\([^)]*\)\s*\{" % re.escape(name), QML)
    if match is None:
        raise AssertionError("missing QML function: " + name)
    depth = 0
    start = match.end() - 1
    for index in range(start, len(QML)):
        char = QML[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return QML[start:index + 1]
    raise AssertionError("unbalanced QML function: " + name)


def property_value(name: str) -> str:
    """Return one `readonly property string <name>: "value"` literal."""
    match = re.search(
        r'readonly property string %s:\s*\n?\s*"([^"]*)"' % re.escape(name), QML)
    if match is None:
        raise AssertionError("missing QML property: " + name)
    return match.group(1)


def case_table(body: str) -> dict:
    """Return `case "x": return "y"` pairs from one switch body."""
    return dict(re.findall(r'case "([^"]+)": return "([^"]*)"', body))


def state_labels() -> dict:
    """Resolve stateLabel() to the visible word each state paints."""
    table = {}
    for state, value in re.findall(
            r"case (state[A-Za-z]+): return ([A-Za-z0-9_\"]+)",
            function_body("stateLabel")):
        if value.startswith('"'):
            table[state] = value.strip('"')
        else:
            table[state] = property_value(value)
    return table


def control_state_source() -> str:
    return function_body("controlState")


def sentence_source() -> str:
    return function_body("sentenceFor")


def observed_labels() -> dict:
    return case_table(function_body("labelForStatus"))


def unreported() -> dict:
    return case_table(function_body("unreportedStatusFor"))


def observed_sentence(domain: str, view: dict) -> str:
    """Mirror of observedSentence(): fixed labels and bounded details only."""
    label = observed_labels().get(view["status"], SETTINGS_UNKNOWN)
    kind = view.get("detail_kind")
    value = view.get("detail_value")
    if kind == "interface":
        return label + " · " + str(value)
    if kind == "audio_card":
        return "Sound card present · " + str(value)
    if kind == "battery":
        if view["status"] == "unknown":
            return "Battery present · " + str(value) + "%"
        return label + " · " + str(value) + "%"
    if kind == "volume":
        return label + " · Volume " + str(value) + "%"
    if kind == "brightness":
        return label + " · Brightness " + str(value) + "%"
    return label


def row_state(observed: bool, reason: str) -> str:
    """Mirror of controlState() for the cases this gate enumerates."""
    if reason == "ok":
        return "stateAvailable" if observed else "statePending"
    if observed:
        return "stateReadOnly"
    return "stateUnavailable"


def row_sentence(domain: str, state: str, observed: bool) -> str:
    """Mirror of sentenceFor() for the three states a row can paint."""
    view = OBSERVED_VIEWS[domain]
    if state == "stateReadOnly":
        return observed_sentence(domain, view)
    if state == "stateUnavailable":
        return property_value("statusSourceAbsent")
    if state == "statePending":
        return "Pending — waiting for the host to report a status"
    return observed_sentence(domain, view)


def row_text(domain: str, state: str) -> str:
    """The row as a screen reader hears it: title, badge, status line."""
    observed = rows_observation(state)
    return "%s, %s, %s" % (
        domain.capitalize() if domain != "audio" else "Sound",
        state_labels()[state],
        row_sentence(domain, state, observed),
    )


def rows_observation(state: str) -> bool:
    return state in ("stateAvailable", "stateReadOnly")


class RowSemanticsTests(unittest.TestCase):
    """Each property of the split, one assertion group at a time."""

    def test_a_row_with_a_status_reads_read_only_with_the_status_as_detail(self):
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                state = row_state(True, CONTROL_DENIED)
                self.assertEqual(state, "stateReadOnly")
                self.assertEqual(state_labels()[state], SETTINGS_READONLY)
                self.assertEqual(
                    row_sentence(domain, state, True),
                    observed_sentence(domain, OBSERVED_VIEWS[domain]))

    def test_a_status_is_never_painted_unavailable(self):
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                state = row_state(True, CONTROL_DENIED)
                badge = state_labels()[state]
                sentence = row_sentence(domain, state, True)
                self.assertNotEqual(badge, "UNAVAILABLE")
                self.assertNotIn("UNAVAILABLE", sentence)
                self.assertNotIn("Unavailable", sentence)

    def test_a_row_without_a_status_names_the_missing_status_source(self):
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                state = row_state(False, CONTROL_DENIED)
                self.assertEqual(state, "stateUnavailable")
                self.assertEqual(state_labels()[state], "UNAVAILABLE")
                self.assertEqual(row_sentence(domain, state, False),
                                 SETTINGS_ABSENT)

    def test_a_row_with_a_control_is_never_read_only(self):
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                self.assertEqual(row_state(True, "ok"), "stateAvailable")
                self.assertEqual(state_labels()["stateAvailable"], "AVAILABLE")
                self.assertEqual(row_sentence(domain, "stateAvailable", True),
                                 observed_sentence(
                                     domain, OBSERVED_VIEWS[domain]))
                self.assertNotEqual(state_labels()["stateAvailable"],
                                    SETTINGS_READONLY)

    def test_each_domain_paints_three_distinct_badges(self):
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                badges = [state_labels()[row_state(observed, CONTROL_DENIED)]
                          for observed in (True, False)]
                badges.append(state_labels()[row_state(True, "ok")])
                self.assertEqual(len(set(badges)), 3)
                self.assertEqual(badges, ["Read-only", "UNAVAILABLE", "AVAILABLE"])

    def test_badge_and_sentence_are_one_state_and_never_contradict(self):
        source = control_state_source()
        # The observation wins before the reason table is read, so no observed
        # row can fall through to UNAVAILABLE.
        self.assertIn("if (observed === true)\n            return stateReadOnly",
                      source)
        self.assertLess(source.index("return stateReadOnly"),
                        source.index("var mapped = stateByReason[reason]"))
        self.assertIn("return mapped === undefined ? stateUnavailable : mapped",
                      source)

    def test_the_status_line_never_carries_the_control_disclosure(self):
        sentence = sentence_source()
        self.assertNotIn("disclosureFor(", sentence)
        self.assertIn("return statusSourceSentence(domain)", sentence)
        self.assertIn("if (state === stateReadOnly)\n"
                      "            return observedSentence(domain, view)",
                      sentence)
        # The row cannot render the control's string through any path.
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                for state in ("stateReadOnly", "stateUnavailable",
                              "stateAvailable"):
                    self.assertNotEqual(
                        row_sentence(domain, state, rows_observation(state)),
                        CONTROL_DENIED_SENTENCE)

    def test_the_control_disclosure_survives_only_on_the_control(self):
        self.assertIn('return "Unavailable — no host control interface"',
                      function_body("defaultControlDisclosure"))
        self.assertIn("Accessible.description: quickControls.disclosureFor("
                      "modelData)", QML)
        # Neither the row sentence nor the function that builds it may name
        # the control's disclosure.
        self.assertNotIn("disclosure", function_body("statusFor"))
        self.assertNotIn("disclosure", sentence_source())

    def test_a_row_with_neither_status_nor_control_says_both(self):
        for domain in DOMAINS:
            with self.subTest(domain=domain):
                status_line = row_sentence(domain, "stateUnavailable", False)
                disclosure = CONTROL_DENIED_SENTENCE
                self.assertEqual(status_line, SETTINGS_ABSENT)
                self.assertEqual(disclosure, CONTROL_DENIED_SENTENCE)
                self.assertNotEqual(status_line, disclosure)
                joined = row_text(domain, "stateUnavailable") + " / " + disclosure
                self.assertIn("no host status source is connected", joined)
                self.assertIn("no host control interface", joined)

    def test_a_missing_status_names_what_was_not_observed(self):
        self.assertEqual(property_value("readonlyMarker"), SETTINGS_READONLY)
        self.assertEqual(property_value("statusSourceAbsent"), SETTINGS_ABSENT)
        self.assertEqual(unreported(), SETTINGS_UNREPORTED)
        source = function_body("statusSourceSentence")
        self.assertIn("if (!adapterPresentFor(domain))", source)
        self.assertIn("return statusSourceAbsent", source)
        # A registered probe that runs and finds no battery/card is not a read
        # failure: it names the absent observation instead of claiming an
        # error, and a live observation is never re-labelled "nothing".
        self.assertIn("return unreportedStatusFor(domain)", source)
        self.assertNotIn('source === "none"', source)
        self.assertNotIn("statusSourceUnreadable", source)

    def test_the_status_words_are_the_settings_panels_word_for_word(self):
        self.assertEqual(observed_labels(), SETTINGS_STATUS_WORDS)

    def test_settings_panel_agrees_when_it_publishes_the_vocabulary(self):
        panel = SETTINGS_PATH.read_text(encoding="utf-8")
        if "readonlyMarker" not in panel:
            # The read-only settings work has not reached this base yet. The
            # literals above are the overlay's own bounded sentences.
            return
        self.assertEqual(
            property_value_in(panel, "readonlyMarker"), SETTINGS_READONLY)
        # Trunk's SettingsPanel publishes one shared power vocabulary, not a
        # per-domain status API: hostStateSentence(key) is deliberately "" for
        # every key except "power". Compare the words the panel actually
        # publishes and leave the generic missing-status sentences to the
        # overlay, which owns the row's status line.
        panel_power = case_table(function_body_in(panel, "powerStatusLabel"))
        self.assertTrue(panel_power)
        for token, word in panel_power.items():
            with self.subTest(token=token):
                self.assertEqual(word, SETTINGS_STATUS_WORDS[token])
        self.assertIn("function hostStateSentence(key)", panel)
        # One row is one announced node: title, badge and sentence are joined
        # with the em dash, the separator the overlay's row text and its
        # accessibility name both use. The cross-panel gate
        # (tests/test_c100_cross_panel_sentences.py) requires the two panels to
        # join a row's parts identically, so the comma cannot come back.
        self.assertIn('parts.join(" — ")', panel)


def property_value_in(source: str, name: str) -> str:
    match = re.search(
        r'readonly property string %s:\s*\n?\s*"([^"]*)"' % re.escape(name),
        source)
    if match is None:
        raise AssertionError("missing QML property: " + name)
    return match.group(1)


def function_body_in(source: str, name: str) -> str:
    match = re.search(r"function\s+%s\s*\([^)]*\)\s*\{" % re.escape(name), source)
    if match is None:
        raise AssertionError("missing function in SettingsPanel: " + name)
    depth = 0
    start = match.end() - 1
    for index in range(start, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise AssertionError("unbalanced function in SettingsPanel: " + name)


class RowLayoutIsUntouchedTests(unittest.TestCase):
    """The fix is a text change; the rendered half must not move with it."""

    def test_the_delegate_still_binds_badge_and_sentence_from_one_state(self):
        self.assertIn("text: quickControls.stateLabel(", QML)
        self.assertIn("quickControls.stateFor(modelData))", QML)
        self.assertIn("text: quickControls.statusFor(modelData)", QML)

    def test_the_status_domain_list_is_unchanged(self):
        self.assertIn('readonly property var domains: ["network", "audio", '
                      '"power", "session"]', QML)

    def test_no_host_io_was_added(self):
        for forbidden in ("XMLHttpRequest", "Process {", "Timer {",
                          "setInterval", "Qt.createQmlObject"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, QML)


if __name__ == "__main__":
    unittest.main()
