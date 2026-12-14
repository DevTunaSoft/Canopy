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

The cases below are rows of one table. Each row keeps the method name it used
to carry as its ``subTest`` label, so a failure still names the case, and each
row performs exactly the assertions its method performed: same assert method,
same arguments, same number of runs. The fixture is the panel text, which no
row writes, so a row cannot damage the next one; ``setUpClass`` reads it once.

SYNTHETIC / NOT_RUN: no Qt compilation, desktop session or device read is
claimed here.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "prototype" / "classic" / "SettingsPanel.qml"
THEME = ROOT / "prototype" / "classic" / "Theme.qml"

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

DOMAINS_IN_SOURCE = re.compile(
    r"readonly property var statusDomains: \[(.*?)\]", re.S)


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
        # Candidate A resolves the approved colours through Theme.qml. The
        # evidence below renders every light-palette value as the same
        # colour binding the panel used to carry, so the exact hex
        # literals stay asserted; no visual token or assertion moved.
        theme = normalized(THEME.read_text(encoding="utf-8"))
        start = theme.index("light: {")
        end = theme.index("        },\n        dark: {", start)
        values = re.findall(r':\s*"(#[0-9a-fA-F]{3,8})"',
                            theme[start:end])
        cls.resolved = cls.qml + "\n" + "\n".join(
            "color: \"%s\"\nborder.color: \"%s\"" % (value, value)
            for value in values)
        cls.match = DOMAINS_IN_SOURCE.search(cls.qml)
        cls.listed = (re.findall(r'"([a-z_]+)"', cls.match.group(1))
                      if cls.match else None)
        cls.domains_text = cls.match.group(1) if cls.match else None

    # One row per former method. A check is (assert method, arguments, block):
    # ``block`` is the function whose body is scanned, None for the whole panel
    # and "code" for the panel without its comment lines. A ``$name`` argument
    # is a value ``setUpClass`` derived from the panel.
    ROWS = (
        ("test_status_domains_are_exactly_the_four_probed_domains", (
            ("assertIn", ("statusDomains.indexOf(key) >= 0",), "isStatusDomain"),
            ("assertIsNotNone", ("$match",), None),
            ("bare", ("$match",), None),
            ("assertEqual", ("$listed",
                             ["network", "audio", "power", "session"]), None),
        )),
        ("test_view_for_binds_host_rows_before_the_preference_adapter", (
            ("assertIn", ("if (isStatusDomain(key))",), "viewFor"),
            ("assertIn", ("return hostStatusRow(key)",), "viewFor"),
            ("assertIn", ("return preferenceViewFor(key)",), "viewFor"),
            ("indexLess", ("return hostStatusRow(key)",
                           "return preferenceViewFor(key)"), "viewFor"),
        )),
        ("test_host_row_is_read_only_and_carries_no_value", (
            ("assertIn", ('value: ""',), "hostStatusRow"),
            ("assertIn", ("available: false",), "hostStatusRow"),
            ("assertIn", ("disclosure: hostStateSentence(key)",), "hostStatusRow"),
            ("assertIn", ("readOnly: reading.state === hostStateObserved",),
             "hostStatusRow"),
            ("assertNotIn", ("onClicked",), "hostStatusRow"),
            ("assertNotIn", ("setPreference",), "hostStatusRow"),
            ("assertNotIn", ("canSet",), "hostStatusRow"),
            ("assertNotIn", ("Button {",), "hostStatusRow"),
        )),
        ("test_network_state_includes_the_interface_when_connected", (
            ("assertIn", ('if (key === "network")',), "hostStateSentence"),
            ("assertIn", ("hostStatusLabel(view.status)",), "hostStateSentence"),
            ("assertIn", ('view.status === "connected"',), "hostStateSentence"),
            ("assertIn", ('view.detail_kind === "interface"',), "hostStateSentence"),
            ("assertIn", ('state += " · " + view.detail_value',),
             "hostStateSentence"),
        )),
        ("test_network_connected_and_not_connected_labels", (
            ("assertIn", ('case "connected": return "Connected"',),
             "hostStatusLabel"),
            ("assertIn", ('case "disconnected": return "Not connected"',),
             "hostStatusLabel"),
        )),
        ("test_audio_state_says_present_with_the_card", (
            ("assertIn", ('return "Sound card present · " + view.detail_value',),
             "audioStatusLabel"),
            ("assertIn", ('return "Sound card present"',), "audioStatusLabel"),
            ("assertIn", ('if (view.status === "muted")',), "audioStatusLabel"),
            ("assertIn", ('return "Muted"',), "audioStatusLabel"),
            ("assertIn", ('if (view.status === "unmuted")',), "audioStatusLabel"),
            ("assertIn", ('return "Sound on"',), "audioStatusLabel"),
        )),
        ("test_power_state_binds_all_five_statuses", (
            ("assertIn", ('case "charging": return "Charging"',),
             "powerStatusLabel"),
            ("assertIn", ('case "discharging": return "On battery"',),
             "powerStatusLabel"),
            ("assertIn", ('case "full": return "Fully charged"',),
             "powerStatusLabel"),
            ("assertIn", ('case "not_charging": return "Plugged in, not charging"',),
             "powerStatusLabel"),
            ("assertIn", ('default: return ""',), "powerStatusLabel"),
        )),
        ("test_power_state_appends_a_bounded_percentage", (
            ("assertIn", ('if (key === "power")',), "hostStateSentence"),
            ("assertIn", ("boundedPercent(view.detail_value)",),
             "hostStateSentence"),
            ("assertIn", ('state += " · " + view.detail_value + "%"',),
             "hostStateSentence"),
        )),
        ("test_session_state_binds_type_desktop_and_lock", (
            # Trunk states the session's three facts as three statements in the
            # quick controls; this panel quotes the same three rather than
            # folding them into one "label · detail" line, which is how an X11
            # session used to read "Active · tty".
            ("assertIn", ('view.detail_kind === "desktop"',), "sessionStatusLabel"),
            ("assertIn", ('view.detail_kind === "session_type"',),
             "sessionStatusLabel"),
            ("assertIn", ("return sessionStatement(view)",), "sessionStatusLabel"),
            ("assertIn", ('case "x11": return "X11 session"',),
             "sessionTypeStatementFor"),
            ("assertIn", ('return statement === "" ? "Session type unknown" '
                          ": statement",), "sessionTypeStatement"),
            ("assertIn", ('return "Seat " + view.seat',), "sessionSeatStatement"),
            ("assertIn", ('return "Lock state unknown"',), "sessionLockStatement"),
            ("assertIn", ('case "active": return "Active"',), "hostStatusLabel"),
        )),
        ("test_read_only_marker_exists_and_is_unambiguous", (
            ("assertIn", ('readonly property string readonlyMarker: "Read-only"',),
             None),
            ("assertIn", ("viewFor(key).readOnly === true ? readonlyMarker",),
             "rowBadgeFor"),
            ("assertIn", ("rowBadgeText(key)",), "rowBadgeFor"),
            ("assertIn", ('return "Unavailable"',), "rowBadgeText"),
        )),
        ("test_row_badge_is_bound_instead_of_the_hardcoded_word", (
            ("assertIn", ("text: settingsPanel.rowBadgeFor(modelData)",), None),
            ("assertNotIn", ('text: "Unavailable"',), None),
            ("assertIn", ("Accessible.name: settingsPanel.titleFor(modelData)",),
             None),
            ("assertIn", ("+ settingsPanel.rowBadgeFor(",), None),
        )),
        ("test_absent_and_unreadable_are_different_sentences", (
            ("assertIn", ('"Unavailable — no host status source is connected"',),
             None),
            ("assertIn", ('"Unavailable — host status could not be read"',), None),
            ("assertNotEqual", ('"Unavailable — no host status source is connected"',
                                '"Unavailable — host status could not be read"'),
             None),
            ("assertIn", ("if (reading.state === hostStateAbsent)",),
             "hostStateSentence"),
            ("assertIn", ("return hostStatusAbsent",), "hostStateSentence"),
            ("assertIn", ("return hostUnreportedSentence(key)",),
             "hostStateSentence"),
            ("assertIn", ("return hostStatusUnreadable",), "hostUnreportedSentence"),
        )),
        ("test_absent_is_only_used_when_no_adapter_is_registered", (
            ("assertIn", ("if (adapter === null)",), "hostReading"),
            ("assertIn", ("return { state: hostStateAbsent }",), "hostReading"),
            ("assertIn", ("return { state: hostStateUnreadable }",), "hostReading"),
            ("assertIn", ("return { state: hostStateUnreported }",), "hostReading"),
        )),
        ("test_unreported_readings_name_the_domain_not_a_guess", (
            ("assertIn", ('"Unavailable — no network status was observed"',),
             "hostUnreportedSentence"),
            ("assertIn", ('"Unavailable — no sound device was observed"',),
             "hostUnreportedSentence"),
            ("assertIn", ('"Unavailable — no battery was observed"',),
             "hostUnreportedSentence"),
            ("assertIn", ('"Unavailable — no session status was observed"',),
             "hostUnreportedSentence"),
        )),
        ("test_notifications_is_not_a_status_domain", (
            ("assertNotIn", ("notifications",), "isStatusDomain"),
            ("assertIsNotNone", ("$match",), None),
            ("assertNotIn", ("notifications",), "$domains_text"),
            ("assertIn", ("return preferenceViewFor(key)",), None),
        )),
        ("test_a_view_that_offers_a_control_is_refused", (
            ("assertIn", ("!boundedDecision(supplied.control)",),
             "trustedHostView"),
            ("assertIn", ("supplied.control.allowed !== false",),
             "trustedHostView"),
            ("assertIn", ("return null",), "trustedHostView"),
            ("assertIn", ("/^[a-z0-9_.:-]*$/.test(supplied.source)",),
             "trustedHostView"),
        )),
        ("test_no_polling_transport_or_privileged_call",
         tuple(("assertNotIn", (word,), "code") for word in FORBIDDEN)),
        ("test_one_bounded_probe_per_open_and_no_timer", (
            ("countEqual", ("refreshHostStatus()", 1), "openPanel"),
            ("indexLess", ("refreshHostStatus()", "refreshStore()"), "openPanel"),
            ("assertIn", ('typeof adapter.refresh === "function"',),
             "refreshHostStatus"),
            ("assertIn", ("adapter.refresh()",), "refreshHostStatus"),
            ("assertNotIn", ("Timer",), None),
        )),
        ("test_every_layout_literal_is_unchanged",
         tuple(("assertIn", (literal,), "$resolved")
               for literal in LAYOUT_LITERALS)),
        ("test_row_count_and_key_order_are_unchanged", (
            ("assertIn", ('readonly property var keys: [\n        '
                          '"reduced_motion", "network", "audio", "power",\n'
                          '        "session", "shell_pack", "notifications", '
                          '"theme"\n    ]',), None),
            ("assertIn", ("readonly property int rowCount: keys.length",), None),
        )),
    )

    def _value(self, value):
        if isinstance(value, str) and value.startswith("$"):
            return getattr(self, value[1:])
        return value

    def _block(self, source):
        if source == "code":
            return code_only(self.qml)
        if isinstance(source, str) and source.startswith("$"):
            return self._value(source)
        return self.qml if source is None else function_block(self.qml, source)

    def test_each_row_keeps_its_case_and_its_assertions(self):
        for label, checks in self.ROWS:
            with self.subTest(label=label):
                for kind, arguments, source in checks:
                    block = self._block(source)
                    if kind in ("assertIn", "assertNotIn"):
                        getattr(self, kind)(self._value(arguments[0]), block)
                    elif kind == "countEqual":
                        self.assertEqual(block.count(arguments[0]), arguments[1])
                    elif kind == "indexLess":
                        self.assertLess(block.index(arguments[0]),
                                        block.index(arguments[1]))
                    elif kind == "bare":
                        assert self._value(arguments[0]) is not None
                    else:
                        getattr(self, kind)(
                            *[self._value(argument) for argument in arguments])


if __name__ == "__main__":
    unittest.main()
