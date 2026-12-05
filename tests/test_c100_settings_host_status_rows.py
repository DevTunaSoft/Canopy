"""C100: the settings rows describe the host instead of denying it.

Measured in the guest (2026-12-04, X11, 1920x1080): six rows read
``Unavailable — no host control interface`` while the compiled host-status
probe was injected (``CANOPY_QUICK_CONTROLS_HOST_INJECTED``). That sentence
was true when nothing could read the host; it is false for the four domains
the probe answers (network, audio, power, session).

Static, source-level gates for the one owned QML panel. They prove that:
  * each of the four domains binds a real host state, marked read-only;
  * reading is separated from changing (no control is added anywhere);
  * absent and unreadable are different sentences;
  * Notifications keeps its existing, still-true sentence;
  * the panel's layout literals are untouched.

SYNTHETIC / NOT_RUN: no Qt compilation, desktop session or device read is
claimed here.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "prototype" / "classic" / "SettingsPanel.qml"

FORBIDDEN = (
    "Timer {", "setInterval", "setTimeout", "Qt.createQmlObject",
    "LocalStorage", "NetworkRequest", "XmlHttp", "Qt.openUrlExternally",
    "QProcess", "Process {", "socket", "dbus", "systemd", "pkexec", "sudo ",
    "Switch {", "CheckBox {", "ToggleButton {", "Slider {", "Dial {",
)

# Every geometry, colour, font and spacing literal the approved panel renders.
# None of these may move: the row text changes, the layout does not.
LAYOUT_LITERALS = (
    "width: Math.min(parent.width - 42, 540)",
    "height: Math.min(parent.height - 50, 468)",
    "radius: 22",
    'color: "#f3f8fc"',
    'border.color: "#b7d0dce8"',
    "height: 40",
    "radius: 12",
    'color: "#ffffff"',
    'border.color: "#d5e1ec"',
    "spacing: 4",
    "spacing: 8",
    "font.pixelSize: 19",
    "font.pixelSize: 12",
    "font.pixelSize: 11",
    "font.pixelSize: 10",
    'color: "#2b3e52"',
    'color: "#69798b"',
    'color: "#273345"',
    "anchors.topMargin: 14",
    "anchors.bottomMargin: 12",
    "Layout.preferredHeight: 24",
    'objectName: "canopySettingsDisclosure"',
    'objectName: "canopySettingsUnavailableButton"',
    'objectName: "canopySettingsRow"',
)


def normalized(source: str) -> str:
    return source.replace("\r\n", "\n")


def function_block(source: str, name: str) -> str:
    lines = normalized(source).split("\n")
    starts = [i for i, line in enumerate(lines)
              if line.strip().startswith("function " + name + "(")]
    if len(starts) != 1:
        raise AssertionError("%s found %d times" % (name, len(starts)))
    depth = 0
    for index in range(starts[0], len(lines)):
        depth += lines[index].count("{") - lines[index].count("}")
        if depth == 0 and index > starts[0]:
            return "\n".join(lines[starts[0]:index + 1])
    raise AssertionError("unbalanced function " + name)


def code_only(source: str) -> str:
    return "\n".join(line for line in normalized(source).split("\n")
                     if not line.lstrip().startswith("//"))


class SettingsHostStatusRowsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = SETTINGS.read_text(encoding="utf-8")
        cls.qml = normalized(cls.raw)

    # ---- Four domains bind a real state ---------------------------------

    def test_status_domains_are_exactly_the_four_probed_domains(self):
        block = function_block(self.qml, "isStatusDomain")
        self.assertIn("statusDomains.indexOf(key) >= 0", block)
        domains = re.search(
            r"readonly property var statusDomains: \[(.*?)\]",
            self.qml, re.S)
        self.assertIsNotNone(domains)
        assert domains is not None
        listed = re.findall(r'"([a-z_]+)"', domains.group(1))
        self.assertEqual(listed, ["network", "audio", "power", "session"])

    def test_view_for_binds_host_rows_before_the_preference_adapter(self):
        block = function_block(self.qml, "viewFor")
        self.assertIn("if (isStatusDomain(key))", block)
        self.assertIn("return hostStatusRow(key)", block)
        self.assertIn("return preferenceViewFor(key)", block)
        self.assertLess(block.index("return hostStatusRow(key)"),
                        block.index("return preferenceViewFor(key)"))

    def test_host_row_is_read_only_and_carries_no_value(self):
        block = function_block(self.qml, "hostStatusRow")
        for marker in ('value: ""', "available: false",
                       "disclosure: hostStateSentence(key)",
                       "readOnly: reading.state === hostStateObserved"):
            with self.subTest(marker=marker):
                self.assertIn(marker, block)
        # Nothing in the row construction may offer an action.
        for forbidden in ("onClicked", "setPreference", "canSet", "Button {"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, block)

    def test_network_state_includes_the_interface_when_connected(self):
        block = function_block(self.qml, "hostStateSentence")
        self.assertIn('if (key === "network")', block)
        self.assertIn("hostStatusLabel(view.status)", block)
        self.assertIn('view.status === "connected"', block)
        self.assertIn('view.detail_kind === "interface"', block)
        self.assertIn('state += " · " + view.detail_value', block)

    def test_network_connected_and_not_connected_labels(self):
        block = function_block(self.qml, "hostStatusLabel")
        self.assertIn('case "connected": return "Connected"', block)
        self.assertIn('case "disconnected": return "Not connected"', block)

    def test_audio_state_says_present_with_the_card(self):
        block = function_block(self.qml, "audioStatusLabel")
        self.assertIn('return "Sound card present · " + view.detail_value',
                      block)
        self.assertIn('return "Sound card present"', block)
        self.assertIn('if (view.status === "muted")', block)
        self.assertIn('return "Muted"', block)
        self.assertIn('if (view.status === "unmuted")', block)
        self.assertIn('return "Sound on"', block)

    def test_power_state_binds_all_five_statuses(self):
        block = function_block(self.qml, "powerStatusLabel")
        for label in ('"Charging"', '"On battery"', '"Full"',
                      '"Not charging"', '"Battery present"'):
            with self.subTest(label=label):
                self.assertIn("return " + label, block)
        self.assertIn('detail === "full"', block)
        self.assertIn('detail === "not charging"', block)
        self.assertIn('view.status === "charging"', block)
        self.assertIn('view.status === "discharging"', block)

    def test_power_state_appends_a_bounded_percentage(self):
        block = function_block(self.qml, "hostStateSentence")
        self.assertIn('if (key === "power")', block)
        self.assertIn("boundedPercent(view.detail_value)", block)
        self.assertIn('state += " · " + view.detail_value + "%"', block)

    def test_session_state_binds_type_desktop_and_lock(self):
        block = function_block(self.qml, "sessionStatusLabel")
        self.assertIn("hostStatusLabel(view.status)", block)
        self.assertIn('view.detail_kind === "desktop"', block)
        self.assertIn('view.detail_kind === "session_type"', block)
        labels = function_block(self.qml, "hostStatusLabel")
        self.assertIn('case "active": return "Active"', labels)
        self.assertIn('case "locked": return "Locked"', labels)
        self.assertIn('case "suspended": return "Suspended"', labels)

    # ---- The read-only marker -------------------------------------------

    def test_read_only_marker_exists_and_is_unambiguous(self):
        # One badge word, declared as the shared vocabulary both status panels
        # quote (#1036); rowBadgeText() is what paints it on the row.
        self.assertIn('readonly property string readonlyMarker: "Read-only"',
                      self.qml)
        badge = function_block(self.qml, "rowBadgeText")
        self.assertIn("if (view.readOnly === true)", badge)
        self.assertIn('return "Read-only"', badge)
        self.assertIn('"Unavailable"', badge)

    def test_row_badge_is_bound_instead_of_the_hardcoded_word(self):
        # The badge comes from the keyboard work's rowBadgeText(), which reads
        # the row's own view, instead of one hardcoded disabled-button word.
        self.assertIn("text: settingsPanel.rowBadgeText(modelData)", self.qml)
        self.assertNotIn('text: "Unavailable"', self.qml)
        self.assertIn('Accessible.name: settingsPanel.titleFor(modelData)',
                      self.qml)
        self.assertIn("+ settingsPanel.rowBadgeText(modelData)", self.qml)

    def test_the_status_sentence_never_repeats_the_badge(self):
        # #1036 measured the duplication: a "Read-only" badge sat above a
        # sentence that opened "Read-only — Muted", so one row said the same
        # thing twice. The sentence is the observation and nothing else.
        sentence = function_block(self.qml, "hostStateSentence")
        self.assertNotIn("readonlyMarker", sentence)
        self.assertNotIn('"Read-only"', sentence)
        self.assertIn("return state", sentence)

    def test_the_observation_is_the_sentence(self):
        block = function_block(self.qml, "hostStatusRow")
        self.assertIn("disclosure: hostStateSentence(key)", block)
        sentence = function_block(self.qml, "hostStateSentence")
        self.assertIn("state = hostStatusLabel(view.status)", sentence)
        self.assertIn('state += " · " + view.detail_value', sentence)

    def test_the_control_disclosure_stays_off_the_status_line(self):
        # "Unavailable — no host control interface" describes a control, not a
        # host. This panel declares no such string at all, and no status
        # sentence may borrow the word: absent and unreadable are built from
        # hostStatusAbsent / hostStatusUnreadable, never from a control.
        self.assertNotIn("no host control interface", self.qml)
        sentence = function_block(self.qml, "hostStateSentence")
        self.assertNotIn("disclosure", sentence)
        self.assertNotIn('"Unavailable', sentence)

    # ---- Absent versus unreadable ---------------------------------------

    def test_absent_and_unreadable_are_different_sentences(self):
        absent = ('"Unavailable — no host status source is connected"')
        unreadable = ('"Unavailable — host status could not be read"')
        self.assertIn(absent, self.qml)
        self.assertIn(unreadable, self.qml)
        self.assertNotEqual(absent, unreadable)
        block = function_block(self.qml, "hostStateSentence")
        self.assertIn("if (reading.state === hostStateAbsent)", block)
        self.assertIn("if (reading.state === hostStateUnreadable)", block)
        self.assertIn("return hostStatusAbsent", block)
        self.assertIn("return hostStatusUnreadable", block)

    def test_absent_is_only_used_when_no_adapter_is_registered(self):
        block = function_block(self.qml, "hostReading")
        self.assertIn("if (adapter === null)", block)
        self.assertIn("return { state: hostStateAbsent }", block)
        self.assertIn("return { state: hostStateUnreadable }", block)
        self.assertIn("return { state: hostStateUnreported }", block)

    def test_unreported_readings_name_the_domain_not_a_guess(self):
        block = function_block(self.qml, "hostUnreportedSentence")
        for sentence in (
                '"Unavailable — no network status was observed"',
                '"Unavailable — no sound device was observed"',
                '"Unavailable — no battery was observed"',
                '"Unavailable — no session status was observed"'):
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, block)

    # ---- Notifications stays untouched ----------------------------------

    def test_notifications_is_not_a_status_domain(self):
        block = function_block(self.qml, "isStatusDomain")
        self.assertNotIn("notifications", block)
        domains = re.search(
            r"readonly property var statusDomains: \[(.*?)\]",
            self.qml, re.S)
        self.assertIsNotNone(domains)
        assert domains is not None
        self.assertNotIn("notifications", domains.group(1))
        # Notifications still resolves through the preferences adapter, whose
        # sentence ("no host control interface") remains true: no service is
        # connected for it.
        self.assertIn("return preferenceViewFor(key)", self.qml)

    # ---- Reading is not changing ----------------------------------------

    def test_a_view_that_offers_a_control_is_refused(self):
        block = function_block(self.qml, "trustedHostView")
        self.assertIn("!boundedDecision(supplied.control)", block)
        self.assertIn("supplied.control.allowed !== false", block)
        self.assertIn("return null", block)
        self.assertIn("/^[a-z0-9_.:-]*$/.test(supplied.source)", block)

    def test_no_polling_transport_or_privileged_call(self):
        code = code_only(self.qml)
        for forbidden in FORBIDDEN:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, code)

    def test_one_bounded_probe_per_open_and_no_timer(self):
        block = function_block(self.qml, "openPanel")
        self.assertEqual(block.count("refreshHostStatus()"), 1)
        self.assertLess(block.index("refreshHostStatus()"),
                        block.index("refreshStore()"))
        refresh = function_block(self.qml, "refreshHostStatus")
        self.assertIn('typeof adapter.refresh === "function"', refresh)
        self.assertIn("adapter.refresh()", refresh)
        self.assertNotIn("Timer", self.qml)

    # ---- Layout literals are unchanged ----------------------------------

    def test_every_layout_literal_is_unchanged(self):
        for literal in LAYOUT_LITERALS:
            with self.subTest(literal=literal):
                self.assertIn(literal, self.qml)

    def test_row_count_and_key_order_are_unchanged(self):
        self.assertIn('readonly property var keys: [\n        '
                      '"reduced_motion", "network", "audio", "power",\n'
                      '        "session", "shell_pack", "notifications", '
                      '"theme"\n    ]', self.qml)
        self.assertIn("readonly property int rowCount: keys.length",
                      self.qml)


if __name__ == "__main__":
    unittest.main()
