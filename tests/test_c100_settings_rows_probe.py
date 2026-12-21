"""Contract tests for the Settings row probe.

SYNTHETIC: every host state below is a temporary fixture tree the test writes
itself. Nothing here reads the live ``/proc`` or ``/sys``, starts a display,
compiles Qt or claims visual/guest acceptance. The probe prints the sentence
the Settings panel would render; these tests pin those sentences as text a
reviewer can compare with a screenshot, and pin the failure behaviour when the
QML and the probe disagree.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

from tests.test_c100_subprocess_bounds import run_bounded

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "tools" / "qa" / "settings_rows_probe.py"
QML = REPO / "prototype" / "classic" / "SettingsPanel.qml"


def load_tool():
    name = "settings_rows_probe_under_test"
    spec = importlib.util.spec_from_file_location(name, TOOL)
    module = importlib.util.module_from_spec(spec)
    # Dataclasses resolve their module through sys.modules during class
    # creation, so the module must be registered before it is executed.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


PROBE = load_tool()

ROUTE_HEADER = (
    "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\t"
    "MTU\tWindow\tIRTT\n")
ROUTE_CONNECTED = ROUTE_HEADER + (
    "eth0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n")
ROUTE_NO_DEFAULT = ROUTE_HEADER + (
    "eth0\t0000A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
CARDS_PRESENT = (
    " 0 [PCH              ]: HDA-Intel - HDA Intel PCH\n"
    "                      HDA Intel PCH at 0xf7f10000 irq 32\n")

SENTENCES = PROBE.load_sentences(QML)


def run_cli(*args):
    # Sibling idiom: run_bounded kills the child's whole tree on expiry; a
    # stdlib subprocess.run(timeout=) can wedge the test process on Windows.
    return run_bounded(
        [sys.executable, str(TOOL), *args], timeout=60, cwd=str(REPO),
        encoding="utf-8", label="settings rows probe")


class FixtureCase(unittest.TestCase):
    """A temporary host tree the provider reads and nothing else touches."""

    def setUp(self):
        handle = tempfile.TemporaryDirectory()
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="ascii")
        return path

    def battery(self, capacity="87\n", status="Charging\n", device="BAT0"):
        self.write("sys/power_supply/%s/type" % device, "Battery\n")
        if capacity is not None:
            self.write("sys/power_supply/%s/capacity" % device, capacity)
        if status is not None:
            self.write("sys/power_supply/%s/status" % device, status)

    def session(self, session_type="x11", desktop="X-Cinnamon",
                lock="unlocked"):
        payload = {}
        if session_type is not None:
            payload["XDG_SESSION_TYPE"] = session_type
        if desktop is not None:
            payload["XDG_CURRENT_DESKTOP"] = desktop
        if payload:
            self.write("env.json", json.dumps(payload))
        if lock is not None:
            self.write("run/lock-signal", lock + "\n")

    def host(self, route=ROUTE_CONNECTED, cards=CARDS_PRESENT,
             battery=True):
        if route is not None:
            self.write("proc/net/route", route)
        if cards is not None:
            self.write("proc/asound/cards", cards)
        if battery:
            self.battery()
        self.session()

    def rows(self, source="registered"):
        return PROBE.build_rows(SENTENCES, fixture=self.root, source=source)

    def sentence(self, domain, source="registered"):
        for row in self.rows(source=source):
            if row.domain == domain:
                return row.sentence
        self.fail("no row for %s" % domain)


class ObservedRowTests(FixtureCase):
    """Two host states for each of the four domains."""

    def test_network_connected_names_the_interface(self):
        self.host()
        self.assertEqual(self.sentence("network"),
                         "Read-only — Connected · eth0")

    def test_network_disconnected_claims_no_interface(self):
        self.host(route=ROUTE_NO_DEFAULT)
        self.assertEqual(self.sentence("network"),
                         "Read-only — Not connected")

    def test_audio_card_present_is_a_real_answer(self):
        self.host()
        self.assertEqual(self.sentence("audio"),
                         "Read-only — Sound card present · PCH")

    def test_audio_missing_audio_device_is_unreported(self):
        self.host(cards=None)
        self.assertEqual(self.sentence("audio"),
                         "Unavailable — no sound device was observed")

    def test_power_charging_carries_the_measured_percentage(self):
        self.host()
        self.assertEqual(self.sentence("power"),
                         "Read-only — Charging · 87%")

    def test_power_discharging_says_on_battery(self):
        self.host()
        self.battery(status="Discharging\n")
        self.assertEqual(self.sentence("power"),
                         "Read-only — On battery · 87%")

    def test_power_full_is_named_from_the_power_vocabulary(self):
        self.host()
        self.battery(capacity="100\n", status="Full\n")
        self.assertEqual(self.sentence("power"),
                         "Read-only — Fully charged · 100%")

    def test_session_active_states_type_seat_and_lock(self):
        self.host()
        self.assertEqual(self.sentence("session"),
                         "Read-only — X11 session · Seat unknown · Unlocked")

    def test_session_locked_uses_the_lock_signal(self):
        self.host()
        self.session(lock="locked")
        # The current panel states session type, seat and lock separately; it
        # no longer folds a desktop name into the status sentence.
        self.assertEqual(self.sentence("session"),
                         "Read-only — X11 session · Seat unknown · Locked")


class RefusalRowTests(FixtureCase):
    """Absent, unreadable, unreported, and a view that offers a control."""

    def test_absent_source_is_its_own_sentence(self):
        self.host()
        rows = self.rows(source="absent")
        self.assertEqual({row.sentence for row in rows},
                         {"Unavailable — no host status source is connected"})

    def test_unreadable_source_is_its_own_sentence(self):
        self.host()
        rows = self.rows(source="unreadable")
        self.assertEqual({row.sentence for row in rows},
                         {"Unavailable — host status could not be read"})

    def test_control_offering_view_is_refused_not_shown_read_only(self):
        self.host()
        rows = self.rows(source="control-offering")
        for row in rows:
            with self.subTest(domain=row.domain):
                self.assertEqual(row.sentence,
                                 "Unavailable — host status could not be read")
                self.assertNotIn("Read-only", row.sentence)
                self.assertFalse(row.read_only)
                self.assertEqual(row.badge, "Unavailable")

    def test_unreported_sentence_names_each_domain(self):
        # An empty tree answers nothing: every domain observed nothing, which
        # is a different sentence from a probe that is not connected at all.
        expected = {
            "network": "Unavailable — no network status was observed",
            "audio": "Unavailable — no sound device was observed",
            "power": "Unavailable — no battery was observed",
            "session": "Unavailable — no session status was observed",
        }
        rows = {row.domain: row for row in self.rows()}
        for domain, sentence in expected.items():
            with self.subTest(domain=domain):
                self.assertEqual(rows[domain].sentence, sentence)
                self.assertEqual(rows[domain].badge, "Unavailable")

    def test_absent_and_unreadable_are_distinct_sentences(self):
        self.assertNotEqual(SENTENCES.absent, SENTENCES.unreadable)


class RowShapeTests(FixtureCase):
    def test_read_only_rows_carry_no_value(self):
        self.host()
        for row in self.rows():
            with self.subTest(domain=row.domain):
                self.assertEqual(row.value, "")
                self.assertEqual(row.source, "host-status")
                self.assertEqual(row.badge, "Read-only")
                self.assertTrue(row.read_only)

    def test_titles_come_from_the_panel(self):
        self.host()
        titles = {row.domain: row.title for row in self.rows()}
        self.assertEqual(titles, {"network": "Network", "audio": "Sound",
                                  "power": "Power", "session": "Session"})

    def test_rows_are_ordered_like_the_panel(self):
        self.host()
        self.assertEqual([row.domain for row in self.rows()],
                         ["network", "audio", "power", "session"])


class OutputTests(FixtureCase):
    def test_json_payload_is_machine_readable(self):
        self.host()
        result = run_cli("--fixture", str(self.root), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["schema"], "canopy.settings-rows.v1")
        self.assertEqual(payload["source"], "registered")
        self.assertEqual([row["domain"] for row in payload["rows"]],
                         ["network", "audio", "power", "session"])
        power = payload["rows"][2]
        self.assertEqual(power["sentence"], "Read-only — Charging · 87%")
        self.assertEqual(power["badge"], "Read-only")
        self.assertTrue(power["readOnly"])
        # The parsed source of truth travels with the rows, so a machine can
        # see which QML literals produced them.
        self.assertEqual(payload["sentences"]["marker"], "Read-only")
        self.assertEqual(payload["sentences"]["absent"],
                         "Unavailable — no host status source is connected")

    def test_plain_table_lists_every_row_with_its_sentence(self):
        self.host()
        result = run_cli("--fixture", str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertTrue(lines[0].startswith("settings rows:"))
        for domain in ("network", "audio", "power", "session"):
            hits = [line for line in lines if line.startswith(domain + " ")]
            self.assertEqual(len(hits), 1, domain)
        self.assertIn("Read-only — Charging · 87%", result.stdout)

    def test_healthy_qml_exits_zero(self):
        self.host()
        self.assertEqual(run_cli("--fixture", str(self.root)).returncode, 0)


class ParsedFromQmlTests(FixtureCase):
    """The probe renders what the QML says, and fails when it cannot."""

    def test_probe_source_duplicates_no_sentence(self):
        source = TOOL.read_text(encoding="utf-8")
        for sentence in ("Read-only — ", "Unavailable — "):
            self.assertNotIn(sentence, source,
                             "the probe must parse %r, not own it" % sentence)

    def test_sentences_match_the_qml_text(self):
        text = QML.read_text(encoding="utf-8")
        for sentence in (SENTENCES.marker, SENTENCES.absent,
                         SENTENCES.unreadable,
                         *SENTENCES.unreported.values(),
                         *SENTENCES.labels.values()):
            self.assertIn(sentence, text)
        self.assertEqual(SENTENCES.labels["charging"], "Charging")
        self.assertEqual(SENTENCES.labels["locked"], "Locked")

    def mutated(self, old, new):
        text = QML.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path = self.root / "SettingsPanel.qml"
        path.write_text(text.replace(old, new, 1), encoding="utf-8")
        return path

    def test_mutated_label_changes_the_printed_row(self):
        # Not stale: the probe re-reads the sentence instead of caching one.
        qml = self.mutated('case "connected": return "Connected"',
                           'case "connected": return "Connected now"')
        self.host()
        result = run_cli("--qml", str(qml), "--fixture", str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Read-only — Connected now · eth0", result.stdout)
        self.assertNotIn("Read-only — Connected · eth0", result.stdout)

    def test_mutated_refusal_sentence_changes_the_printed_row(self):
        qml = self.mutated(
            '"Unavailable — no host status source is connected"',
            '"Unavailable — no status source is registered"')
        result = run_cli("--qml", str(qml), "--source", "absent")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Unavailable — no status source is registered",
                      result.stdout)

    def test_mutated_read_only_marker_fails(self):
        qml = self.mutated('readonlyMarker: "Read-only"',
                           'readonlyMarker: "Editable"')
        self.host()
        result = run_cli("--qml", str(qml), "--fixture", str(self.root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not claim read-only", result.stderr)

    def test_separator_changed_in_one_branch_fails(self):
        qml = self.mutated(
            'state += " · " + view.detail_value + "%"',
            'state += " - " + view.detail_value + "%"')
        self.host()
        result = run_cli("--qml", str(qml), "--fixture", str(self.root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("different separators", result.stderr)

    def test_collapsed_refusals_fail(self):
        qml = self.mutated(
            '"Unavailable — no host status source is connected"',
            '"Unavailable — host status could not be read"')
        result = run_cli("--qml", str(qml), "--source", "absent")
        self.assertEqual(result.returncode, 1)
        self.assertIn("share one sentence", result.stderr)

    def test_removed_unreported_case_fails(self):
        qml = self.mutated(
            '        case "power":\n'
            '            return "Unavailable — no battery was observed"\n', "")
        self.host()
        result = run_cli("--qml", str(qml), "--fixture", str(self.root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("hostUnreportedSentence", result.stderr)

    def test_qml_without_the_read_only_block_fails(self):
        # Today's trunk panel has no host-status rows: the probe must say so
        # rather than print an empty or invented row set.
        qml = self.root / "SettingsPanel.qml"
        qml.write_text("import QtQuick\nFocusScope { }\n", encoding="utf-8")
        result = run_cli("--qml", str(qml), "--source", "absent")
        self.assertEqual(result.returncode, 1)
        self.assertIn("hostStatusLabel", result.stderr)

    def test_missing_qml_fails(self):
        result = run_cli("--qml", str(self.root / "absent.qml"),
                         "--source", "absent")
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read", result.stderr)

    def test_unknown_source_is_a_usage_error(self):
        result = run_cli("--source", "invented")
        self.assertEqual(result.returncode, 2)

    def test_fixture_is_required_for_a_registered_source(self):
        result = run_cli("--source", "registered")
        self.assertEqual(result.returncode, 1)
        self.assertIn("needs --fixture", result.stderr)


if __name__ == "__main__":
    unittest.main()
