"""Behaviour and source contracts for the Classic shell's window observer.

What this proves
----------------
The dock's FOCUS decision needs a running app with a real pid and a live
window id. ``#1099`` implemented the raise and named the missing producer:
the host published ``owners: []`` and no ``windowRefs``. This module tests the
producer: the EWMH client-list reader specified by
``canopy_features/windows/x11_client_list.py`` and mirrored in
``prototype/classic/main.cpp``.

PROVEN, synthetically:

* a client list folds into the exact three host lists the compiled
  ``WindowActivationState`` parses (``owners``, ``grants``, ``windowRefs``);
* PID is primary and WM_CLASS is the fallback, and a disagreement between
  them leaves the window unattributed instead of guessing;
* a window without ``_NET_WM_PID`` cannot produce an owner and is dropped;
* a list that shrinks drops the retired reference, and a window that returns
  gets a new serial, so a recycled X id can never revive an old reference;
* an empty list cannot reach FOCUS (the negative control);
* Wayland is refused with the exact sentence, never a silent no-op;
* the compiled source reads ``_NET_CLIENT_LIST`` / ``_NET_WM_PID`` /
  ``WM_CLASS`` through Qt's own xcb connection with no helper process, and
  refreshes on a 2 s coarse timer, not per frame.

NOT PROVEN
----------
* RUN 2026-12-05 on the MSYS2 UCRT64 Qt 6.12 build: the compiled self-test
  (``--self-test-window-observer-fixture``) executes the fold, the shrink /
  regrow serial rule and the empty-list negative control, and passed
  (``WINDOW_OBSERVER_SELF_TEST_PASS``). That self-test is what caught the
  flattened-grants defect below; it had never been executed before.
* NOT_RUN: no X server exists on that machine, so no real window was ever
  observed and no ``_NET_ACTIVE_WINDOW`` request was ever delivered to a
  window manager. KWin's behaviour is the guest's measurement, not this
  module's.
* SYNTHETIC: every client list below is constructed in Python. No latency,
  X round-trip count or window-manager behaviour is measured here.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from canopy_features.dock.click_intents import APPROVED_DOCK_NAMES
from canopy_features.windows import x11_client_list as observer
from tests.subtest_tables_support import assert_rows

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "prototype" / "classic" / "main.cpp"
STATE_CPP = ROOT / "prototype" / "classic" / "WindowActivationState.cpp"


def _lookup(mapping):
    def resolve(pid):
        return mapping.get(pid)
    return resolve


def _files_window(window_id=7, pid=4242, wm_class="Nautilus"):
    return observer.ClientWindow(window_id, pid, wm_class)


def _block(text: str, start: int) -> str:
    open_at = text.index("{", start)
    depth = 0
    for index in range(open_at, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_at:index + 1]
    raise AssertionError("unbalanced block")


def _function(text: str, signature: str) -> str:
    return _block(text, text.index(signature))


class WmClassParsingTests(unittest.TestCase):
    def test_two_nul_separated_strings_use_the_class_half(self):
        self.assertEqual(observer.normalize_wm_class("Navigator\0Firefox\0"),
                         "firefox")

    def test_instance_is_used_only_when_class_is_empty(self):
        self.assertEqual(observer.normalize_wm_class("Nautilus\0\0"), "nautilus")
        self.assertEqual(observer.normalize_wm_class(b"Konsole"), "konsole")

    def test_control_characters_are_sanitized_and_bounded(self):
        self.assertEqual(observer.normalize_wm_class("Evil\x01Class\x7f"),
                         "evil class")
        self.assertEqual(len(observer.normalize_wm_class("X" * 400)), 128)

    def test_non_text_class_is_empty_never_guessed(self):
        for bad in (None, 1, [], {}, b""):
            with self.subTest(bad=repr(bad)):
                self.assertEqual(observer.normalize_wm_class(bad), "")

    def test_executable_basename_strips_path_and_deleted_suffix(self):
        assert_rows(self, (
            ("observer.executable_basename('/usr/bin/nemo')", self.assertEqual, lambda: observer.executable_basename('/usr/bin/nemo'), lambda: 'nemo'),
            ("observer.executable_basename('/app/bin/fire...", self.assertEqual, lambda: observer.executable_basename('/app/bin/firefox (deleted)'), lambda: 'firefox'),
            ("observer.executable_basename('/usr/bin/')", self.assertEqual, lambda: observer.executable_basename('/usr/bin/'), lambda: ''),
            ('observer.executable_basename(None)', self.assertEqual, lambda: observer.executable_basename(None), lambda: ''),
        ))


class ClientWindowValidationTests(unittest.TestCase):
    def test_window_id_and_pid_bounds_are_strict(self):
        for bad in (0, -1, 2 ** 32):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                observer.ClientWindow(bad, 10)
        for bad in (-1, 2 ** 31):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                observer.ClientWindow(7, bad)

    def test_bool_is_not_an_integer_identifier(self):
        with self.assertRaises(ValueError):
            observer.ClientWindow(True, 10)
        with self.assertRaises(TypeError):
            observer.ClientWindow(7, 10, wm_class=b"Nautilus")


class AttributionTests(unittest.TestCase):
    def test_pid_is_primary_even_when_class_also_matches(self):
        result = observer.attribute(_files_window(), "/usr/bin/nemo")
        self.assertEqual((result.app_id, result.via), ("Files", "pid"))

    def test_attribution_uses_class_or_pid_when_one_is_unrecognized(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_class_fallback_when_executable_is_unrecognized"):
            # Wrappers and sandboxes have unhelpful /proc/<pid>/exe basenames.
            result = observer.attribute(_files_window(wm_class="thunar"),
                                        "/usr/bin/bwrap")
            self.assertEqual((result.app_id, result.via), ("Files", "class"))
        with self.subTest(case="test_pid_wins_when_class_is_unrecognized"):
            result = observer.attribute(_files_window(wm_class="SomeToolkit"),
                                        "/usr/bin/firefox")
            self.assertEqual((result.app_id, result.via), ("Browser", "pid"))

    def test_disagreement_is_unattributed(self):
        # pid says Browser, class says Files. Neither wins.
        self.assertIsNone(observer.attribute(_files_window(), "/usr/bin/firefox"))

    def test_ambiguous_token_is_never_attributed(self):
        # evolution is both Mail and Calendar in the approved table.
        self.assertEqual(observer.app_for_executable("/usr/bin/evolution"), "")
        self.assertEqual(observer.app_for_class("Evolution"), "")
        self.assertIsNone(
            observer.attribute(observer.ClientWindow(9, 6000, "Evolution"),
                               "/usr/bin/evolution"))

    def test_unapproved_application_is_never_a_focus_target(self):
        self.assertIsNone(
            observer.attribute(observer.ClientWindow(9, 6000, "Slack"),
                               "/usr/bin/slack"))

    def test_missing_pid_cannot_be_attributed_by_class_alone(self):
        # The fold drops it: an owner row is a pid, and borrowing one would
        # claim an app is running when the shell does not know that.
        obs = observer.build_observation([observer.ClientWindow(10, 0, "Nautilus")])
        self.assertEqual(obs.owners, ())
        self.assertEqual(obs.refs, ())
        self.assertEqual(obs.missing_pid, 1)
        self.assertFalse(observer.focus_reachable(obs, "Files"))


class FoldTests(unittest.TestCase):
    def test_synthetic_client_list_folds_to_the_exact_host_shape(self):
        windows = [
            _files_window(8, 5000, "thunar"),
            _files_window(7, 4242, "Nautilus"),
            observer.ClientWindow(9, 6000, "Nautilus"),      # conflict
            observer.ClientWindow(10, 0, "Nautilus"),        # no pid
        ]
        obs = observer.build_observation(
            windows, executable_for_pid=_lookup({
                4242: "/usr/bin/nemo", 5000: "/usr/bin/bwrap",
                6000: "/usr/bin/firefox"}))
        fields = observer.snapshot_fields(obs)
        assert_rows(self, (
            ("fields['owners']", self.assertEqual, lambda: fields['owners'], lambda: [{'pid': 6000, 'app_id': 'Browser'}, {'pid': 4242, 'app_id': 'Files'}, {'pid': 5000, 'app_id': 'Files'}]),
            ("fields['grants']", self.assertEqual, lambda: fields['grants'], lambda: [['Canopy', 'Browser'], ['Canopy', 'Files']]),
            ("fields['windowRefs']", self.assertEqual, lambda: fields['windowRefs'], lambda: [{'window_id': 7, 'serial': 1, 'owner': 'Files'}, {'window_id': 8, 'serial': 2, 'owner': 'Files'}]),
            ('(obs.observed, obs.attributed, obs.missing_...', self.assertEqual, lambda: (obs.observed, obs.attributed, obs.missing_pid, obs.conflicts), lambda: (4, 2, 1, 1)),
        ))

    def test_pid_class_disagreement_marks_the_app_running_without_a_window(self):
        # The pid's executable names Browser; WM_CLASS says Files. The window
        # is never attributed -- no ref, no address, nothing the shell may
        # raise -- but the pid is still proof that Browser runs, so a FOCUS
        # click must refuse rather than launch a second instance.
        obs = observer.build_observation(
            [observer.ClientWindow(9, 6000, "Nautilus")],
            executable_for_pid=_lookup({6000: "/usr/bin/firefox"}))
        assert_rows(self, (
            ('obs.owners', self.assertEqual, lambda: obs.owners, lambda: (observer.Owner(6000, 'Browser'),)),
            ('obs.refs', self.assertEqual, lambda: obs.refs, lambda: ()),
            ("observer.addressable_window(obs, 'Browser')", self.assertEqual, lambda: observer.addressable_window(obs, 'Browser'), lambda: 0),
            ('(obs.attributed, obs.conflicts)', self.assertEqual, lambda: (obs.attributed, obs.conflicts), lambda: (0, 1)),
        ))
        self.assertTrue(observer.focus_reachable(obs, "Browser"))
        self.assertFalse(observer.focus_reachable(obs, "Files"))
        fields = observer.snapshot_fields(obs)
        self.assertEqual(fields["grants"], [["Canopy", "Browser"]])
        self.assertEqual(fields["windowRefs"], [])
        self.assertEqual(fields["owners"], [{"pid": 6000, "app_id": "Browser"}])

    def test_conflict_liveness_keeps_one_row_per_pid(self):
        # The same pid also owns an attributed window. Liveness merges into
        # the one row that pid already has; it never becomes a second owner.
        obs = observer.build_observation(
            [observer.ClientWindow(9, 6000, "Nautilus"),
             observer.ClientWindow(10, 6000, "Navigator")],
            executable_for_pid=_lookup({6000: "/usr/bin/firefox"}))
        assert_rows(self, (
            ('obs.owners', self.assertEqual, lambda: obs.owners, lambda: (observer.Owner(6000, 'Browser'),)),
            ('[ref.window_id for ref in obs.refs]', self.assertEqual, lambda: [ref.window_id for ref in obs.refs], lambda: [10]),
            ("observer.addressable_window(obs, 'Browser')", self.assertEqual, lambda: observer.addressable_window(obs, 'Browser'), lambda: 10),
            ('obs.conflicts', self.assertEqual, lambda: obs.conflicts, lambda: 1),
        ))

    def test_conflict_liveness_never_adds_a_ninth_pid_for_one_app(self):
        # The compiled parser refuses a snapshot with nine pids for one app,
        # so liveness must stop at the same bound the referenced path uses.
        windows = [observer.ClientWindow(1 + index, 4000 + index, "Navigator")
                   for index in range(8)]
        windows.append(observer.ClientWindow(9, 9000, "Nautilus"))  # conflict
        executables = {4000 + index: "/usr/bin/firefox" for index in range(8)}
        executables[9000] = "/usr/bin/firefox"
        obs = observer.build_observation(
            windows, executable_for_pid=_lookup(executables))
        self.assertEqual([o.pid for o in obs.owners], [4000 + i for i in range(8)])
        self.assertEqual(len(obs.refs), 8)
        self.assertEqual((obs.conflicts, obs.over_limit), (1, 1))

    def test_owners_are_one_row_per_pid_while_refs_keep_both_windows(self):
        # Two windows of one pid: the compiled parser refuses duplicate pids.
        obs = observer.build_observation(
            [_files_window(7, 4242), _files_window(8, 4242)],
            executable_for_pid=_lookup({4242: "/usr/bin/nemo"}))
        self.assertEqual(len(obs.owners), 1)
        self.assertEqual(len(obs.refs), 2)
        self.assertEqual(observer.addressable_window(obs, "Files"), 7)

    def test_snapshot_fields_are_deterministic_and_ordered(self):
        windows = [_files_window(9, 5000), _files_window(7, 4242)]
        first = observer.snapshot_fields(observer.build_observation(
            windows, executable_for_pid=_lookup({
                4242: "/usr/bin/nemo", 5000: "/usr/bin/nemo"})))
        second = observer.snapshot_fields(observer.build_observation(
            list(reversed(windows)), executable_for_pid=_lookup({
                4242: "/usr/bin/nemo", 5000: "/usr/bin/nemo"})))
        self.assertEqual(first, second)
        self.assertEqual([ref["window_id"] for ref in first["windowRefs"]],
                         [7, 9])

    def test_duplicate_window_ids_are_counted_once(self):
        obs = observer.build_observation(
            [_files_window(7, 4242), _files_window(7, 4242)],
            executable_for_pid=_lookup({4242: "/usr/bin/nemo"}))
        self.assertEqual(len(obs.refs), 1)
        self.assertEqual(obs.duplicates, 1)

    def test_unpublishable_high_window_id_is_dropped(self):
        obs = observer.build_observation(
            [observer.ClientWindow(2 ** 31, 4242, "Nautilus")],
            executable_for_pid=_lookup({4242: "/usr/bin/nemo"}))
        self.assertEqual(obs.refs, ())
        self.assertEqual(obs.unpublishable, 1)

    def test_ninth_pid_for_one_app_is_refused(self):
        windows = [observer.ClientWindow(100 + index, 4000 + index, "Nautilus")
                   for index in range(9)]
        obs = observer.build_observation(
            windows, executable_for_pid=_lookup(
                {4000 + index: "/usr/bin/nemo" for index in range(9)}))
        self.assertEqual(len(obs.owners), observer.MAX_PIDS_PER_APP)
        self.assertEqual(obs.over_limit, 1)

    def test_window_list_shrinks_and_drops_the_retired_reference(self):
        first = observer.build_observation(
            [_files_window(7, 4242), _files_window(8, 5000)],
            executable_for_pid=_lookup({
                4242: "/usr/bin/nemo", 5000: "/usr/bin/nemo"}))
        second = observer.build_observation(
            [_files_window(7, 4242)], executable_for_pid=_lookup(
                {4242: "/usr/bin/nemo"}), previous=first)
        self.assertEqual([ref.window_id for ref in second.refs], [7])
        self.assertEqual(second.refs[0].serial, first.refs[0].serial)
        self.assertEqual(second.next_serial, first.next_serial)

    def test_regrown_window_never_reuses_its_retired_serial(self):
        first = observer.build_observation(
            [_files_window(7, 4242), _files_window(8, 5000)],
            executable_for_pid=_lookup({
                4242: "/usr/bin/nemo", 5000: "/usr/bin/nemo"}))
        shrunk = observer.build_observation(
            [_files_window(7, 4242)], executable_for_pid=_lookup(
                {4242: "/usr/bin/nemo"}), previous=first)
        regrown = observer.build_observation(
            [_files_window(8, 5000)], executable_for_pid=_lookup(
                {5000: "/usr/bin/nemo"}), previous=shrunk)
        old = next(ref.serial for ref in first.refs if ref.window_id == 8)
        new = regrown.refs[0].serial
        self.assertGreater(new, old)
        self.assertEqual(regrown.refs[0].serial, shrunk.next_serial)
        self.assertEqual(regrown.next_serial, shrunk.next_serial + 1)


class ReachabilityTests(unittest.TestCase):
    def test_focus_reachable_for_an_attributed_running_app(self):
        obs = observer.build_observation(
            [_files_window()], executable_for_pid=_lookup(
                {4242: "/usr/bin/nemo"}))
        self.assertTrue(observer.focus_reachable(obs, "Files"))
        self.assertEqual(observer.addressable_window(obs, "Files"), 7)

    def test_negative_control_empty_list_cannot_reach_focus(self):
        obs = observer.build_observation([], executable_for_pid=_lookup({}))
        self.assertTrue(obs.ok)
        self.assertEqual(obs.owners, ())
        self.assertEqual(obs.grants, ())
        self.assertEqual(obs.refs, ())
        self.assertFalse(observer.focus_reachable(obs, "Files"))
        self.assertEqual(observer.addressable_window(obs, "Files"), 0)

    def test_focus_not_reachable_when_the_launcher_is_disabled(self):
        obs = observer.build_observation(
            [_files_window()], executable_for_pid=_lookup(
                {4242: "/usr/bin/nemo"}))
        self.assertFalse(observer.focus_reachable(
            obs, "Files", launcher_enabled=False))

    def test_no_grant_means_no_focus_even_with_a_live_window(self):
        obs = observer.build_observation(
            [_files_window()], executable_for_pid=_lookup(
                {4242: "/usr/bin/nemo"}))
        without_grant = observer.Observation(
            obs.status, obs.reason, obs.owners, obs.refs, (), obs.next_serial)
        self.assertFalse(observer.focus_reachable(without_grant, "Files"))
        self.assertEqual(observer.addressable_window(without_grant, "Files"), 7)


class PlatformRefusalTests(unittest.TestCase):
    def test_wayland_refuses_with_the_exact_sentence(self):
        obs = observer.build_observation([_files_window()], backend="wayland")
        assert_rows(self, (
            ('obs.status', self.assertEqual, lambda: obs.status, lambda: observer.STATUS_UNSUPPORTED),
            ('obs.reason', self.assertEqual, lambda: obs.reason, lambda: 'activation unsupported on this platform'),
            ('obs.owners', self.assertEqual, lambda: obs.owners, lambda: ()),
            ('obs.refs', self.assertEqual, lambda: obs.refs, lambda: ()),
        ))
        self.assertFalse(observer.focus_reachable(obs, "Files"))

    def test_headless_and_unknown_backends_refuse(self):
        for backend in ("headless", "unknown", ""):
            with self.subTest(backend=backend):
                obs = observer.build_observation([], backend=backend)
                self.assertEqual(obs.status, observer.STATUS_UNSUPPORTED)
                self.assertEqual(obs.reason, observer.HEADLESS_REASON)
                self.assertFalse(obs.ok)

    def test_backend_must_be_a_string(self):
        for bad in (None, 1, True, []):
            with self.subTest(bad=repr(bad)), self.assertRaises(TypeError):
                observer.build_observation([], backend=bad)


class CompiledSourceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN.read_text(encoding="utf-8")

    def test_reads_the_ewmh_client_list_and_both_attributes(self):
        for marker in ("_NET_CLIENT_LIST", "_NET_WM_PID", "WM_CLASS"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.cpp)
        for symbol in ("xcb_get_property", "xcb_intern_atom", "xcb_query_tree"):
            with self.subTest(symbol=symbol):
                self.assertIn('resolve("%s")' % symbol, self.cpp)

    def test_uses_qts_own_connection_not_a_second_or_a_helper(self):
        self.assertIn("QNativeInterface::QX11Application", self.cpp)
        self.assertIn("native->connection()", self.cpp)
        # display() is the Xlib Display*, not the xcb connection. Handing it to
        # libxcb blocks forever on the first reply, so it must not appear here.
        self.assertNotIn("native->display()", self.cpp)
        self.assertNotIn("xcb_connect(", self.cpp)
        # No detach and no shell-out primitive anywhere in the file: the one
        # child #1104 added is an argv-only QProcess that is waited on under a
        # fixed deadline, never a shell string and never a detached process.
        for forbidden in ("QProcess::startDetached", "QProcess::execute",
                          "popen(", "system(", "xdotool ", "wmctrl "):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.cpp)
        # The observer itself spawns nothing. Before #1104 this line said "no
        # QProcess anywhere"; #1104's subject is one bounded `canopy-status
        # probe` child, so the claim is now stated over the file: every
        # QProcess token outside the one function that reads that child is the
        # include, which cannot start anything. The shape of that child is
        # pinned in full by tests/test_c100_probe_consumption.py.
        probe = _function(self.cpp, "static CanopyProbeOutcome readCanopyStatusDocument")
        self.assertIn("QProcess probe;", probe)
        outside = self.cpp.replace(probe, "")
        self.assertEqual([line.strip() for line in outside.splitlines()
                          if "QProcess" in line], ["#include <QProcess>"],
                         "a QProcess token outside readCanopyStatusDocument: the"
                         " observer must read Qt's own xcb connection, not spawn")
        # No spawned process, no external window tool, no shell.
        for forbidden in ("QProcess::", "popen(", "system(", "xdotool ",
                          "wmctrl "):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, outside)

    def test_attribution_rule_matches_the_python_spec(self):
        body = _function(self.cpp, "static WindowAttribution attributeObservedWindow")
        pid = body.index("appForExecutable")
        klass = body.index("appForWindowClass")
        conflict = body.index("pidApp != classApp")
        self.assertLess(pid, klass)
        self.assertIn("return WindowAttribution{QString(), QString(), true};",
                      body[conflict - 40:conflict + 120])
        # A pid is required before attribution is even attempted.
        fold = _function(self.cpp, "static WindowObservation foldObservedWindows")
        self.assertLess(fold.index("if (window.pid < 1)"),
                        fold.index("attributeObservedWindow(window)"))

    def test_a_conflict_window_still_publishes_its_pids_liveness(self):
        # Same rule as the Python fold: the disagreed window earns no ref and
        # no serial, but its pid's executable still names a running app, so
        # the owner row must exist and the window must stay unaddressable.
        fold = _function(self.cpp, "static WindowObservation foldObservedWindows")
        conflict = fold.index("if (attribution.conflict)")
        insert = fold.index("liveOnly.insert(window.pid, "
                            "appForExecutable(window.executable));")
        self.assertLess(conflict, insert)
        self.assertLess(insert, fold.index("candidates.append("))
        branch = fold[conflict:insert + 80]
        self.assertNotIn("refMaps.append(", branch)
        self.assertNotIn("serials.value(", branch)
        # Liveness is merged after the fold, and under the same bounds as a
        # referenced pid, so it can never displace a real window or make the
        # compiled parser refuse the snapshot.
        merge = fold.index("liveOnly.constBegin()")
        self.assertLess(fold.index("refPid.insert("), merge)
        self.assertIn("kObservedMaxOwners", fold[merge:merge + 400])
        self.assertIn("kObservedMaxPidsPerApp", fold[merge:merge + 400])

    def test_snapshot_shape_is_exactly_the_three_host_lists(self):
        body = _function(self.cpp, "static QVariantMap observedActivationSnapshot")
        for key in ("owners", "grants", "windowRefs"):
            with self.subTest(key=key):
                self.assertIn('snapshot.insert(QStringLiteral("%s")' % key, body)
        self.assertNotIn('"focus"', body)

    def test_wayland_refusal_precedes_every_xcb_read(self):
        body = _function(self.cpp, "void start(QWindow *shellWindow)")
        guard = body.index('m_backend != QStringLiteral("x11")')
        attach = body.index("m_reader.attach")
        self.assertLess(guard, attach)
        self.assertIn("windowObserverRefusalReason()", body)
        reason = _function(self.cpp, "static QString windowObserverRefusalReason")
        self.assertIn('QStringLiteral("activation unsupported on this platform")',
                      reason)

    def test_bounds_and_cadence_match_the_python_spec(self):
        def constant(name):
            match = re.search(r"%s = (\d+);" % name, self.cpp)
            self.assertIsNotNone(match, name)
            return int(match.group(1))

        self.assertEqual(constant("kObservedMaxWindows"),
                         observer.MAX_OBSERVED_WINDOWS)
        self.assertEqual(constant("kObservedMaxOwners"), observer.MAX_OWNERS)
        self.assertEqual(constant("kObservedMaxPidsPerApp"),
                         observer.MAX_PIDS_PER_APP)
        self.assertEqual(constant("kWindowObserverIntervalMs"), 2000)
        self.assertIn("Qt::CoarseTimer", self.cpp)
        # Two seconds, not a per-frame read: no 16 ms refresh anywhere.
        self.assertNotIn("kWindowObserverIntervalMs = 16", self.cpp)

    def test_executable_table_matches_the_python_spec(self):
        table = _block(self.cpp, self.cpp.index("kExecutableTokens[]"))
        for token in ("nemo", "nautilus", "thunar", "firefox", "evolution",
                      "gnome-control-center"):
            with self.subTest(token=token):
                self.assertIn('{"%s", ' % token, table)
        # evolution is listed twice (Mail and Calendar) so it stays ambiguous.
        self.assertEqual(table.count('{"evolution", '), 2)

    def test_observer_is_started_only_for_a_non_override_run(self):
        self.assertIn("--self-test-window-observer-fixture", self.cpp)
        self.assertIn("CANOPY_WINDOW_OBSERVER_DEFERRED", self.cpp)
        self.assertIn("windowObserver->start(window);", self.cpp)
        # The explicit host snapshot file must win over the observer.
        defer = self.cpp.index("CANOPY_WINDOW_OBSERVER_DEFERRED")
        start = self.cpp.index("windowObserver->start(window);")
        self.assertLess(defer, start)

    def test_compiled_fixture_covers_fold_shrink_and_negative_control(self):
        for marker in (
                "WINDOW_OBSERVER_FIXTURE_FAIL: attribution rule",
                "WINDOW_OBSERVER_FIXTURE_FAIL: serial reuse",
                "WINDOW_OBSERVER_FIXTURE_FAIL: negative control",
                "SELF_TEST_PASS: client list fold makes FOCUS reachable",
                "SELF_TEST_PASS: empty client list cannot reach FOCUS",
                "WINDOW_OBSERVER_SELF_TEST_PASS"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.cpp)


class LaunchWindowTests(unittest.TestCase):
    """A launch must end with a window, and say so when it does not.

    The guest evidence: the terminal started, but its window opened behind
    Canopy, so the click looked like nothing happened. A pid is not a window.
    """

    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN.read_text(encoding="utf-8")

    @staticmethod
    def _body(source: str, declaration: str) -> str:
        start = source.index(declaration)
        return source[start:source.index("\n};", start) + 3]

    def test_every_launch_path_resolves_then_raises_the_window(self):
        for declaration, calls in (
                ("class FilesDockLaunchBridge", 1),
                ("class BrowserDockLaunchBridge", 1),
                ("class MailDockLaunchBridge", 1),
                ("class TerminalDockLaunchBridge", 2),
                ("class RemainingDockLaunchBridge", 1),
                ("class IntentDockBridge", 1)):
            with self.subTest(declaration=declaration):
                body = self._body(self.cpp, declaration)
                self.assertEqual(
                    body.count("finishDockLaunch(name, m_raiser, m_windows, "
                               "m_disclosure, before)"), calls)

    def test_the_launch_takes_a_snapshot_before_the_launcher_runs(self):
        body = self._body(self.cpp, "class FilesDockLaunchBridge")
        snapshot = body.index("windowIds()")
        # The observation PR routes this bridge through the outcome-returning
        # call; the snapshot must still precede the launcher call itself.
        launch = body.index("m_launcher.launchOutcome(name)")
        self.assertLess(snapshot, launch)

    def test_a_launch_names_three_different_outcomes(self):
        # The 2026-12-07 round on the real Plasma 6 guest measured the first
        # window at 6.9-55.9 s for all five windowed apps, and every line stayed
        # `pending` because the click stopped looking at 2 s. `pending` is gone:
        # a launch now ends `found` (inside the click bound), `late` (seen
        # afterwards, carrying the observed latency) or `not_found` (the derived
        # bound elapsed with no window). Three facts, three words, one line.
        for token in ("launch_window=found", "launch_window=late",
                      "launch_window=not_found waited_ms="):
            with self.subTest(token=token):
                self.assertIn(token, self.cpp)
        self.assertNotIn("launch_window=pending", self.cpp)

    def test_the_resolve_bound_is_derived_from_the_measured_round(self):
        # 55 900 ms is the slowest first window in the 2026-12-07 round and the
        # observer attributes only on its own 2 000 ms tick, so 57 900 ms is the
        # earliest it can be seen; 60 s is that sum rounded up to whole ten
        # seconds. The compiled fixture asserts the arithmetic; these two
        # numbers are the measurement it is derived from, pinned by source.
        self.assertIn("kLaunchWindowResolveMs = 60000;", self.cpp)
        self.assertIn("kWorstMeasuredColdStartMs = 55900;", self.cpp)

    def test_launch_window_record_and_click_bound_contracts(self):
        # Folded from 2 same-setup siblings; each original body and
        # scenario label is kept verbatim in its own subTest row.
        with self.subTest(case="test_the_record_resolves_on_the_observer_cadence"):
            # No second timer and no extra client-list read: the watcher rides the
            # 2 s WindowObservationFeed tick that already runs. The click still
            # holds the GUI thread only for the warm bound.
            self.assertIn("virtual bool watchLaunch(const QString &appId,", self.cpp)
            self.assertIn("resolvePendingLaunches();", self.cpp)
            self.assertIn("--self-test-launch-window-fixture", self.cpp)
        with self.subTest(case="test_the_click_bound_is_one_constant_and_is_not_extended"):
            # The bound is the click-to-line latency: the poll holds the GUI thread,
            # so it stays at the warm case and never at a cold start, which the
            # watcher covers asynchronously instead.
            self.assertIn("static constexpr int kLaunchWindowObservationMs = 2000;",
                          self.cpp)
            self.assertIn("name, before, kLaunchWindowObservationMs)", self.cpp)
            self.assertNotIn("awaitWindowForTile(name, before, 2000)", self.cpp)

    def test_a_launch_without_a_tile_has_no_line_to_write(self):
        # The kcalc shape, measured on the guest: started outside the shell,
        # its window was on screen and the shell wrote nothing. That is the
        # contract, not an omission -- no tile asked for it, so there is no
        # click to report. The old third outcome said "cannot attribute"; it
        # is gone, and the window detail left is the observation's own ending.
        assert_rows(self, (
            ("'launch_window=unattributable'", self.assertNotIn, lambda: 'launch_window=unattributable', lambda: self.cpp),
            ("'canAttribute'", self.assertNotIn, lambda: 'canAttribute', lambda: self.cpp),
            ("'logDockActivated'", self.assertNotIn, lambda: 'logDockActivated', lambda: self._body(self.cpp, 'class WindowObservationFeed')),
            ("set(re.findall('launch_window=([a-z_]+)', s...", self.assertEqual, lambda: set(re.findall('launch_window=([a-z_]+)', self.cpp)), lambda: {'unsupported', 'found', 'late', 'not_found'}),
        ))

    def test_the_shell_can_only_launch_a_tile(self):
        # The catalogue lists every desktop entry, but SystemAppLauncher is a
        # closed allowlist: a non-tile title reaches no GIO call, so it cannot
        # become a launch, a window claim, or a line saying it is unmanaged.
        launcher = (ROOT / "prototype" / "classic" /
                    "SystemAppLauncher.cpp").read_text(encoding="utf-8")
        labels = re.findall(r'\{\s*QStringLiteral\("([A-Za-z]+)"\),\s*\{',
                            launcher)
        self.assertEqual(set(labels), set(APPROVED_DOCK_NAMES))
        # The observation PR moved the allowlist guard, the plan lookup and the
        # GIO call into launchOutcome(); launch() is now a thin accepted() wrapper
        # around it. Assert the same ordering on the body that owns the call.
        body = _function(launcher, "LaunchOutcome SystemAppLauncher::launchOutcome(")
        # Unknown-label guard first; the plan names the one program after it.
        self.assertLess(body.index("approved.isEmpty()"),
                        body.index("g_app_info_launch("))
        self.assertLess(body.index("decideLaunch(dockName, m_enabled"),
                        body.index("g_app_info_launch("))
        tokens = set(re.findall(
            r'logDockActivated\([^,]+,\s*QStringLiteral\("([^"]+)"\)',
            self.cpp))
        self.assertTrue(tokens)
        # The Python owner's BARE_OUTCOMES includes `requested`: an accepted
        # GIO request with no observed process logs that token and raises no
        # card. Mirror the documented vocabulary here, not the pre-observation
        # four-token subset.
        for token in tokens:
            with self.subTest(token=token):
                self.assertTrue(token in ("launched", "focused", "preview",
                                          "panel", "requested")
                                or token.startswith("refused:"))

    def test_the_raise_uses_the_same_raiser_as_focus(self):
        start = self.cpp.index("static void finishDockLaunchObservation")
        body = self.cpp[start:self.cpp.index("\n}\n", start)]
        self.assertIn("raiser->requestRaise(int(window))", body)
        self.assertIn("raiser->supported()", body)

    def test_a_failed_raise_is_disclosed_not_claimed(self):
        start = self.cpp.index("static void finishDockLaunchObservation")
        body = self.cpp[start:self.cpp.index("\n}\n", start)]
        self.assertIn("opened behind Canopy", body)

    def test_the_feed_implements_the_dock_window_source(self):
        assert_rows(self, (
            ("'class WindowObservationFeed final : public...", self.assertIn, lambda: 'class WindowObservationFeed final : public QObject, public DockWindowSource', lambda: self.cpp),
            ("'QSet<quint32> windowIds() const override'", self.assertIn, lambda: 'QSet<quint32> windowIds() const override', lambda: self.cpp),
            ("'quint32 windowForTile(const QString &appId...", self.assertIn, lambda: 'quint32 windowForTile(const QString &appId) const override', lambda: self.cpp),
            ("'quint32 awaitWindowForTile(const QString &...", self.assertIn, lambda: 'quint32 awaitWindowForTile(const QString &appId,', lambda: self.cpp),
            ("'bool watchLaunch(const QString &appId,'", self.assertIn, lambda: 'bool watchLaunch(const QString &appId,', lambda: self.cpp),
        ))

    def test_the_poll_is_bounded_and_re_reads(self):
        feed = self.cpp.index("class WindowObservationFeed")
        start = self.cpp.index("quint32 awaitWindowForTile(const QString &appId,",
                               feed)
        body = self.cpp[start:self.cpp.index("\n    }", start)]
        assert_rows(self, (
            ("'QElapsedTimer'", self.assertIn, lambda: 'QElapsedTimer', lambda: body),
            ("'refresh();'", self.assertIn, lambda: 'refresh();', lambda: body),
            ("'timer.elapsed() >= budgetMs'", self.assertIn, lambda: 'timer.elapsed() >= budgetMs', lambda: body),
            ("'processEvents'", self.assertIn, lambda: 'processEvents', lambda: body),
        ))

    def test_the_liveness_query_is_public_so_the_host_can_ask_it(self):
        # main() asks the feed whether it started before wiring it; a query
        # reached only from a private section is a compile error at the call
        # site, and the right shape is a public read, never a friend.
        feed = self.cpp.index("class WindowObservationFeed")
        body = self.cpp[feed:self.cpp.index("\n};", feed)]
        query = body.index("bool isActive() const")
        self.assertGreater(body.rindex("public:", 0, query),
                           body.rindex("private", 0, query))
        self.assertNotIn("friend class", body)


class CompiledGrantShapeTests(unittest.TestCase):
    """The fold's grants must be the pair shape the parser accepts.

    ``WindowActivationState::parseGrants`` refuses a grants list whose
    elements are not two-string lists, and ``applySnapshot`` then clears the
    whole snapshot: no owners, no refs, no FOCUS. Qt's
    ``QList<QVariant>::append`` has an overload taking ``QList<QVariant>``, so
    a bare ``append(grant)`` silently flattens the pair.
    """

    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN.read_text(encoding="utf-8")

    def test_grants_are_wrapped_so_qt_cannot_flatten_the_pairs(self):
        start = self.cpp.index("for (const QString &app : sortedApps) {")
        body = self.cpp[start:self.cpp.index("\n    }", start)]
        self.assertIn("result.grants.append(QVariant(grant));", body)
        self.assertNotIn("result.grants.append(grant);", body)

    def test_the_parser_still_requires_two_element_pairs(self):
        # The wrap is only load-bearing because the parser rejects a flat
        # list; if that contract ever loosens, this test should be revisited.
        parser = STATE_CPP.read_text(encoding="utf-8")
        start = parser.index("WindowActivationState::parseGrants(")
        body = parser[start:parser.index("\n}", start)]
        self.assertIn("pair.size() != 2", body)
        self.assertIn("QMetaType::QVariantList", body)


if __name__ == "__main__":
    unittest.main()
