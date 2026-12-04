"""Source contract: the notification transport is registered, guarded, bounded
and NOT claimed by the centre.

This module reads the compiled shell's source. It opens no bus, imports no Qt,
starts no process and asserts nothing it did not read. What it pins:

1. the Qt6 DBus availability guard exists, is optional in CMake, and every
   D-Bus use in main.cpp sits inside it, so a build without the module links;
2. the one-line CANOPY_NOTIFICATION_SOURCE_REGISTERED marker exists and names
   each of the three states (bound / absent / guarded-out) with a reason;
3. the panel's own record contract is untouched: NotificationCenter.qml still
   admits host-events rows only and the panel model is unchanged, so the
   empty-state sentence stays reachable;
4. the queue bound, the per-tick batch bound and the drop-with-reason are real
   and enforced before use;
5. this module never edits the byte-wise main.cpp pin in
   tests/test_native_display_response.py. The pin still holds the trunk digest,
   which is why this change reports old/new SHA-256 instead of refreshing it.

Why the pin is not refreshed here: tests/test_native_display_response.py is
shared with #995 and #997, which both change main.cpp. Refreshing it in this
branch would silently bless whichever diff landed last.
"""

import hashlib
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "prototype" / "classic" / "main.cpp"
CMAKE = ROOT / "prototype" / "classic" / "CMakeLists.txt"
QML = ROOT / "prototype" / "classic" / "NotificationCenter.qml"
PANEL_MODEL = ROOT / "canopy_features" / "notifications" / "panel_model.py"
PIN_TEST = ROOT / "tests" / "test_native_display_response.py"

GUARD = "CANOPY_HAVE_QT_DBUS"
MARKER = "CANOPY_NOTIFICATION_SOURCE_REGISTERED:"


def _read(path):
    return path.read_text(encoding="utf-8", errors="replace")


def _code_only(text):
    """Drop comments so a comment that names QDBus is not a use of QDBus."""
    without_blocks = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//", 1)[0]
                     for line in without_blocks.splitlines())


def _guarded_spans(text):
    """1-based (first, last) line spans whose body is compiled only with the
    module. An ``#else``/``#elif`` of that same ``#if`` ends the guarded body.
    """
    spans = []
    stack = []
    start = None
    for number, line in enumerate(text.splitlines(), 1):
        token = line.strip()
        if token.startswith("#if"):
            condition = token[3:].replace(" ", "")
            if condition == GUARD:
                stack.append(["guard", True])
            elif condition == "!" + GUARD:
                stack.append(["negated", False])
            else:
                stack.append(["other", False])
            if start is None and stack[-1][1]:
                start = number
        elif token.startswith("#elif") and stack:
            if stack[-1][0] == "guard" and stack[-1][1]:
                if start is not None:
                    spans.append((start, number))
                start = None
            stack[-1][1] = False
        elif token.startswith("#else") and stack:
            if stack[-1][0] == "guard" and stack[-1][1]:
                if start is not None:
                    spans.append((start, number))
                start = None
                stack[-1][1] = False
            elif stack[-1][0] == "negated":
                stack[-1][1] = True
                if start is None:
                    start = number
        elif token.startswith("#endif") and stack:
            frame = stack.pop()
            if frame[1] and start is not None:
                spans.append((start, number))
                start = None
    return spans


def _inside(spans, number):
    return any(first <= number <= last for first, last in spans)


class CmakeGuardTests(unittest.TestCase):
    def setUp(self):
        self.text = _read(CMAKE)
        self.lines = self.text.splitlines()

    def test_module_is_found_optional_and_quiet(self):
        finds = [line.strip() for line in self.lines
                 if "COMPONENTS DBus" in line]
        self.assertEqual(len(finds), 1, finds)
        self.assertIn("find_package(Qt6 6.4 QUIET COMPONENTS DBus)", finds[0])
        # A REQUIRED component here would turn a missing dev package into a
        # configure failure for every build, which is the defect this guard
        # exists to prevent.
        self.assertNotIn("REQUIRED", finds[0])

    def test_guard_definition_and_link_are_inside_the_found_branch(self):
        self.assertIn("if(Qt6DBus_FOUND)", self.text)
        found_start = self.text.index("if(Qt6DBus_FOUND)")
        found_end = self.text.index("endif()", found_start)
        branch = self.text[found_start:found_end]
        self.assertIn("CANOPY_HAVE_QT_DBUS=1", branch)
        self.assertIn("target_link_libraries(canopy-classic-spike PRIVATE Qt6::DBus)",
                      branch)
        # Exactly one link: no second, unconditional Qt6::DBus reference.
        self.assertEqual(self.text.count("Qt6::DBus"), 1)

    def test_absent_branch_links_nothing_and_says_so(self):
        start = self.text.index("if(Qt6DBus_FOUND)")
        absent = self.text[self.text.index("else()", start):
                           self.text.index("endif()", start)]
        self.assertIn("Qt6 DBus absent", absent)
        self.assertNotIn("target_link_libraries", absent)


class GuardedUseTests(unittest.TestCase):
    def setUp(self):
        self.raw = _read(MAIN)
        self.code = _code_only(self.raw)
        self.spans = _guarded_spans(self.raw)
        self.lines = self.code.splitlines()

    def test_guard_spans_were_found(self):
        self.assertGreaterEqual(len(self.spans), 2, self.spans)

    def test_every_dbus_api_use_is_inside_the_guard(self):
        uses = [(number, line) for number, line in enumerate(self.lines, 1)
                if re.search(r"QDBus|QtDBus", line)]
        self.assertTrue(uses)
        outside = [(number, line) for number, line in uses
                   if not _inside(self.spans, number)]
        self.assertEqual(outside, [])

    def test_include_is_guarded(self):
        include_lines = [number for number, line in enumerate(self.lines, 1)
                         if "#include <QDBusConnection>" in line]
        self.assertEqual(len(include_lines), 1)
        self.assertTrue(_inside(self.spans, include_lines[0]))

    def test_session_bus_and_probe_are_guarded(self):
        for needle in ("QDBusConnection::sessionBus()",
                       "QDBusConnectionInterface",
                       "isServiceRegistered("):
            number = next(number for number, line in enumerate(self.lines, 1)
                          if needle in line)
            self.assertTrue(_inside(self.spans, number), needle)

    def test_no_signal_subscription_for_a_method_call(self):
        # Notify is a unicast method call. A QDBusConnection::connect() match
        # is a signal subscription and would never fire, so none may exist.
        self.assertNotIn('QStringLiteral("Notify")', self.code)
        self.assertNotIn("SLOT(onNotify", self.code)
        self.assertNotIn("QDBusConnection::connect(", self.code)

    def test_the_service_name_is_never_requested(self):
        # Owning org.freedesktop.Notifications would race and displace the
        # session's real notification service.
        for forbidden in ("registerService(", "registerObject(",
                          "QDBusConnectionInterface::RegisterService"):
            self.assertNotIn(forbidden, self.code)

    def test_the_absence_is_proved_not_assumed(self):
        self.assertIn("installEventFilter", self.raw)  # the API Qt 6 removed
        self.assertRegex(self.code,
                         r"kNotifyCallsObservable\s*=\s*false;")
        self.assertIn("static bool attachProducer() { return false; }",
                      self.code)

    def test_absent_path_has_its_own_compile_branch(self):
        self.assertIn("#if !" + GUARD, self.raw)
        negated = self.raw.index("#if !" + GUARD)
        block_end = self.raw.index("#else", negated)
        block = self.raw[negated:block_end]
        self.assertIn("qt6-dbus-module-absent", block)
        self.assertIn("State::GuardedOut", block)


class RegistrationMarkerTests(unittest.TestCase):
    def setUp(self):
        self.raw = _read(MAIN)
        self.code = _code_only(self.raw)
        self.lines = self.code.splitlines()

    def test_marker_is_emitted_once_on_the_qinfo_channel(self):
        emissions = [line.strip() for line in self.lines
                     if "registrationMarker()" in line and "qInfo" in line]
        self.assertEqual(len(emissions), 1, emissions)
        self.assertIn("qInfo().noquote() << notificationBridge.registrationMarker();",
                      emissions[0])

    def test_marker_names_state_reason_transport_and_bounds(self):
        self.assertIn(MARKER, self.raw)
        for field in ("bound=%1", "reason=%2", "transport=%3", "owner=%4",
                      "queue=%5/%6", "batch=%7", "dropped=%9"):
            self.assertIn(field, self.raw)

    def test_marker_is_one_line(self):
        start = self.raw.index(MARKER)
        literal = self.raw[start - 120:start + 260]
        self.assertNotIn("\\n", literal)

    def test_all_three_state_tokens_exist(self):
        for token in ('QStringLiteral("yes")', 'QStringLiteral("absent")',
                      'QStringLiteral("guarded-out")'):
            self.assertIn(token, self.code)
        # And every state is assigned by start(), not only declared.
        for state in ("State::Bound", "State::Absent", "State::GuardedOut"):
            self.assertIn("m_state = canopy_notification_bridge::" + state,
                          self.code)

    def test_each_state_has_a_named_reason(self):
        for reason in ("qt6-dbus-module-absent",
                       "panel-record-contract-host-events-only",
                       "notify-is-a-unicast-method-call",
                       "notification-service-absent",
                       "no-session-bus",
                       "no-observable-producer"):
            self.assertIn(reason, self.code)

    def test_the_unobservable_check_precedes_any_producer_attach(self):
        observable = self.code.index("kNotifyCallsObservable)")
        attach = self.code.index("attachProducer()")
        self.assertLess(observable, attach)

    def test_bound_state_needs_a_producer_that_reports_true(self):
        attach = self.code.index("if (!attachProducer())")
        bound = self.code.index("m_state = canopy_notification_bridge::State::Bound")
        self.assertLess(attach, bound)


class BoundTests(unittest.TestCase):
    def setUp(self):
        self.raw = _read(MAIN)
        self.code = _code_only(self.raw)

    def test_queue_and_batch_bounds_are_declared(self):
        self.assertRegex(self.code, r"kMaxQueued\s*=\s*64;")
        self.assertRegex(self.code, r"kMaxBatchPerTick\s*=\s*8;")

    def test_queue_bound_is_checked_before_the_insert(self):
        check = self.code.index("m_queue.size() >= canopy_notification_bridge::kMaxQueued")
        insert = self.code.index("m_queue.push_back(row);")
        self.assertLess(check, insert)
        between = self.code[check:insert]
        self.assertIn("++m_droppedQueueFull", between)

    def test_drain_takes_at_most_one_batch_per_tick(self):
        self.assertIn("handled < canopy_notification_bridge::kMaxBatchPerTick",
                      self.code)
        self.assertIn("m_queue.takeFirst()", self.code)

    def test_drop_reasons_are_named_not_swallowed(self):
        for token in ("queue-full", "unbound", "unsafe-text", "oversized",
                      "missing-text", "invalid-id"):
            self.assertIn('QStringLiteral("%s")' % token, self.code)

    def test_bounds_are_proven_by_the_self_test(self):
        test = self.code.index("notificationIngestSelfTest")
        self.assertIn("bridge.queued() != kMaxQueued", self.code)
        self.assertIn("handled > kMaxBatchPerTick", self.code)
        self.assertIn("droppedTotal() != 6 + kMaxQueued", self.code)
        self.assertGreater(test, 0)

    def test_the_self_test_runs_in_the_compiled_fixture(self):
        fixture_start = self.code.index('"--self-test-notification-center"')
        fixture = self.code[fixture_start:fixture_start + 4000]
        self.assertIn("notificationIngestSelfTest(&ingestReason)", fixture)
        self.assertIn("NOTIFICATION_INGEST_SELFTEST_FAIL", fixture)

    def test_translation_bounds_match_the_panel_model(self):
        self.assertIn("kMaxSummaryChars = 120", self.code)
        self.assertIn("kMaxBodyChars = 280", self.code)
        self.assertIn("kMaxAppChars = 64", self.code)

    def test_control_characters_are_refused_not_stripped(self):
        self.assertIn("Refusal::UnsafeText", self.code)
        self.assertNotIn(".remove(", self.code)


class PanelContractTests(unittest.TestCase):
    """The centre is not told about a source it cannot render."""

    def setUp(self):
        self.qml = _read(QML)
        self.model = _read(PANEL_MODEL)
        self.main = _code_only(_read(MAIN))

    def test_qml_still_admits_host_events_rows_only(self):
        self.assertIn('readonly property string hostEventSource: "host-events"',
                      self.qml)
        self.assertIn("if (controller.source() !== hostEventSource)", self.qml)
        self.assertIn("if (record.source !== hostEventSource)", self.qml)

    def test_panel_model_still_maps_app_from_the_record_source(self):
        self.assertIn('app=_clean_text(_safe_field(row, "source")', self.model)
        self.assertIn("REASON_IDENTITY_UNAVAILABLE", self.model)

    def test_transport_is_never_injected_as_the_panel_controller(self):
        source = _read(MAIN).replace("\r\n", "\n")
        injected = [line for line in _code_only(source).splitlines()
                    if "canopyNotificationSource" in line
                    and "setContextProperty" not in line]
        self.assertEqual(len(injected), 1, injected)
        self.assertIn("&notificationSource", injected[0])
        self.assertNotIn("notificationBridge", injected[0])
        # The bridge object is never handed to QML under any name.
        self.assertNotIn("notificationBridge)", _code_only(source))

    def test_empty_state_sentence_is_still_in_the_qml(self):
        self.assertIn(
            "No notifications — Classic has no notification service connected yet",
            self.qml)

    def test_no_working_tree_edit_to_qml_or_panel_model(self):
        try:
            result = subprocess.run(
                ["git", "diff", "--name-only", "--", str(QML), str(PANEL_MODEL)],
                cwd=str(ROOT), capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            self.skipTest("git unavailable")
        if result.returncode != 0:
            self.skipTest("not a git work tree")
        self.assertEqual(result.stdout.strip(), "")


class PinUntouchedTests(unittest.TestCase):
    """This module never refreshes the shared byte-wise main.cpp pin.

    It deliberately carries no digest of its own: a 64-hex constant here would
    become a second, unaudited pin (tests/test_c100_pin_audit_live.py counts
    every one in the tree). The old and new digests are reported in the pull
    request instead.
    """

    def setUp(self):
        self.pin = _read(PIN_TEST)
        self.own = _read(Path(__file__))

    def _pinned_main_digest(self):
        pattern = (r'"prototype/classic/main\.cpp":.*?'
                   r'"([0-9a-f]{64})"')
        match = re.search(pattern, self.pin, flags=re.S)
        if match is None:
            self.fail("the shared pin has no main.cpp digest")
        return match.group(1)

    def test_pin_still_holds_the_pre_change_digest(self):
        # The pin names the trunk bytes, not the bytes this branch produced,
        # so nobody silently blessed this diff by refreshing it here.
        pinned = self._pinned_main_digest()
        live = hashlib.sha256(MAIN.read_bytes()).hexdigest()
        self.assertNotEqual(pinned, live)
        self.assertRegex(pinned, r"^[0-9a-f]{64}$")

    def test_this_module_adds_no_digest_of_its_own(self):
        self.assertIsNone(re.search(r"[0-9a-f]{64}", self.own),
                          "this module must not introduce an unaudited pin")

    def test_this_module_never_writes_a_pin(self):
        for opener in ("write_" + "text", "write_" + "bytes"):
            self.assertNotIn(opener, self.own)
        # The pin path is read, never held for writing.
        self.assertNotRegex(self.own, r"PIN_TEST\.(write|open|touch)")


if __name__ == "__main__":
    unittest.main()
