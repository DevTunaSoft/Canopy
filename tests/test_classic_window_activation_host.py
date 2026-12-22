"""Source contracts for the compiled Classic window-activation host wiring.

These tests guard the shell integration of the PR #573 state component. They
never claim compiled Qt behaviour: the compiled host self-test is exercised by
``--self-test-window-activation-fixture`` in the Classic Qt build.
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from tests.cmake_target_membership import (
    REQUIRED_CLASSIC_SOURCES, classic_target_membership)

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
MAIN = CLASSIC / "main.cpp"
CMAKE = CLASSIC / "CMakeLists.txt"
DOCK = CLASSIC / "DockTile.qml"
HEADER = CLASSIC / "WindowActivationState.h"
SOURCE = CLASSIC / "WindowActivationState.cpp"
ADAPTER = CLASSIC / "WindowActivationIndicators.qml"

# PR #573 state component, byte-resynced for the ND-037 compiled wiring at
# integration tip 7535c0e9 (test-only pin sync; no visual source edit).
# Resynced again for the dock focus-actuation seam: WindowActivationState gains
# one decision-only accessor (liveWindowFor) and no behaviour change to any
# existing method.
# Digests are over LF-normalized whole-file bytes.
# Resynced for the dead-code sweep: runningPidCount() was dead (no caller,
# no string reference), so its declaration and definition left the component.
# No behaviour of any surviving method changed.
# Resynced for the refusal-text sweep: one read-only accessor
# (launcherEnabled) exposes the opt-in resolveActivation already reads, so a
# dock description can tell "not installed" from "launching is off" instead of
# calling both "not installed". No existing method changed.
PR573_HEADER_SHA = "2959d329861d704a3bf460289f9a99a80f9c0d9f2a447bc0e64be9321d2d7d5d"
PR573_SOURCE_SHA = "635b47c9aa6da1baf075c045e754377a4164c5929e054b3a0f697b08158c030e"


class ClassicWindowActivationHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = MAIN.read_text(encoding="utf-8")
        cls.cmake = CMAKE.read_text(encoding="utf-8")
        cls.dock = DOCK.read_text(encoding="utf-8")
        cls.adapter = ADAPTER.read_text(encoding="utf-8")

    def test_reuses_tested_pr573_state_component_verbatim(self):
        for path, expected in ((HEADER, PR573_HEADER_SHA),
                               (SOURCE, PR573_SOURCE_SHA)):
            with self.subTest(path=path.name):
                self.assertTrue(path.is_file())
                normalized = path.read_text(encoding="utf-8").replace(
                    chr(13) + chr(10), "\n").encode("utf-8")
                self.assertEqual(hashlib.sha256(normalized).hexdigest(),
                                 expected)

    def test_shell_build_registers_component_and_qml_adapter(self):
        members, commands = classic_target_membership()
        self.assertIn("qt_add_executable", commands)
        self.assertEqual(sorted(set(REQUIRED_CLASSIC_SOURCES) - members), [],
                         "not members of canopy-classic-spike")
        self.assertIn("ShellMenuPopupSet.qml WindowActivationIndicators.qml",
                      self.cmake)
        self.assertIn('qrc:/Canopy/Classic/WindowActivationIndicators.qml',
                      self.cpp)

    def test_host_supplies_snapshot_and_exposes_adapter_before_ui(self):
        cpp = self.cpp
        for marker in (
                "WindowActivationState activationState;",
                "hostActivationSnapshot(systemLauncher, activationBackend, 1)",
                'QStringLiteral("--window-activation-snapshot")',
                "loadActivationSnapshotFile(",
                'QStringLiteral("canopyWindowActivationState")',
                'QStringLiteral("canopyWindowActivation")',
                "activationComponent.create()",
                "WINDOW_ACTIVATION_ADAPTER_LOADED",
                "CANOPY_ACTIVATION_SNAPSHOT_REJECTED_FAIL_CLOSED",
                "CANOPY_ACTIVATION_BACKEND_UNKNOWN_FAIL_CLOSED"):
            with self.subTest(marker=marker):
                self.assertIn(marker, cpp)
        self.assertLess(cpp.index('setContextProperty(\n'
                                  '        QStringLiteral("canopyWindowActivationState")'),
                        cpp.index("activationComponent.create()"))

    def test_no_process_or_window_telemetry_is_invented(self):
        cpp = self.cpp
        # Owners are observational now: they may be filled only from a window
        # the observer actually read, and stay an empty list otherwise.
        self.assertIn('snapshot.insert(QStringLiteral("owners"),', cpp)
        self.assertIn("observed ? observed->owners() : QVariantList()", cpp)
        self.assertIn('snapshot.insert(QStringLiteral("grants"), QVariantList())',
                      cpp)
        # One child exists in the shell: the argv-only status probe
        # (tests/test_c100_probe_consumption.py). It reports no window or process
        # telemetry, and the activation snapshot still invents neither.
        self.assertEqual(cpp.count("QProcess probe;"), 1)
        self.assertNotIn("startDetached", cpp,
                         "the one probe child is never detached")
        self.assertIn("No process or\n// window telemetry is invented", cpp)

    def test_all_approved_dock_tiles_use_the_intent_gate(self):
        cpp = self.cpp
        for marker in (
                "class FilesDockLaunchBridge final : public QObject",
                "class BrowserDockLaunchBridge final : public QObject",
                "class MailDockLaunchBridge final : public QObject",
                "class IntentDockBridge final : public QObject",
                "m_state.resolveActivation(",
                'intent != QStringLiteral("LAUNCH")',
                'if (name != QStringLiteral("Trash"))',
                "CANOPY_INTENT_DOCK_CONNECTED",
                "CANOPY_FILES_DOCK_INTENT_REFUSED",
                "CANOPY_BROWSER_DOCK_INTENT_REFUSED",
                "CANOPY_MAIL_DOCK_INTENT_REFUSED"):
            with self.subTest(marker=marker):
                self.assertIn(marker, cpp)
        # The launcher gate is authoritative; no duplicate direct launch path
        # for approved tiles remains.
        self.assertIn("// approved names use the intent gate below", cpp)

    def test_unavailable_and_refused_intents_are_disclosed(self):
        cpp = self.cpp
        for marker in (
                # The refusal text is still composed by the shared helper, but
                # it is now shown on the dock's one status card.
                "m_disclosure->show(activationRefusal(m_state, m_launcher, name, intent))",
                "state.applySnapshot(QVariantMap());  // clear every indicator"):
            with self.subTest(marker=marker):
                self.assertIn(marker, cpp)
        # The four sentences live in the one pure table main.cpp delegates to;
        # that is what keeps the compiled arms and the offline truth-table test
        # from drifting apart.
        composer = (CLASSIC / "DockRefusalText.cpp").read_text(encoding="utf-8")
        for marker in ("window activation state unavailable",
                       "is running; focus is unavailable",
                       "activation ignored: launcher disabled",
                       "could not be launched"):
            with self.subTest(marker=marker):
                self.assertIn(marker, composer)

    def test_a_stopped_tile_names_the_cause_the_gate_holds(self):
        # REJECT is both "no entry on this machine" and "launching is off".
        # The description used to call both "not installed", a machine claim
        # the gate never made; each branch now names the fact the resolver
        # already reads, and the not-installed claim is guarded by the opt-in.
        block = self.cpp[self.cpp.index(
            "static void updateDockActivationProperties"):]
        block = block[:block.index("\n}\n")]
        self.assertIn(
            'QStringLiteral("; launching is off in this session")',
            block)
        self.assertIn(
            'QStringLiteral("; no launcher entry in this session")',
            block)
        off_branch = block.index("!state.launcherEnabled()")
        not_installed = block.index(
            "no launcher entry in this session")
        self.assertLess(off_branch, not_installed,
                        "the not-installed sentence must sit behind the "
                        "launcher opt-in check")
        # The accessor the branch depends on exists and is read-only.
        header = HEADER.read_text(encoding="utf-8")
        self.assertIn("Q_INVOKABLE bool launcherEnabled() const;", header)
        self.assertIn("bool m_launcherEnabled = false;", header)
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn("bool WindowActivationState::launcherEnabled() const",
                      source)

    def test_compiled_host_selftest_covers_live_closed_and_fail_closed(self):
        cpp = self.cpp
        for marker in (
                '--self-test-window-activation-fixture',
                "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: trusted snapshot",
                "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: indicators",
                "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: focus disclosed",
                "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: closed snapshot",
                "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: fail closed",
                "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: accessibility disclosure",
                "WINDOW_ACTIVATION_HOST_FIXTURE_FAIL: cleared disclosure",
                "SELF_TEST_PASS: dock running and active indicators reflect trusted snapshot",
                "SELF_TEST_PASS: dock activation intent reaches host gate without false focus",
                "SELF_TEST_PASS: closed snapshot clears running and active indicators",
                "SELF_TEST_PASS: untrusted snapshot clears all indicators",
                "WINDOW_ACTIVATION_HOST_SELF_TEST_PASS"):
            with self.subTest(marker=marker):
                self.assertIn(marker, cpp)

    def test_qml_adapter_remains_nonvisual_and_sequence_aware(self):
        adapter = self.adapter
        self.assertTrue(adapter.lstrip().startswith("//"))
        self.assertIn("import QtQml", adapter)
        self.assertIn("QtObject {", adapter)
        self.assertIn("canopyWindowActivationState", adapter)
        self.assertIn("readonly property int sequence", adapter)
        # Fail-closed now lives in the host: main.cpp sets "REJECT" itself when
        # indicatorsAvailable is false (updateDockActivationProperties). The
        # adapter is pure data, so it declares no callable and returns nothing.
        self.assertNotIn("return ", adapter)
        self.assertNotIn("function ", adapter)
        self.assertIn("indicatorsAvailable", adapter)
        for forbidden in ("Rectangle", "Image", "Timer", "Animation", ".png",
                          ".svg", "QProcess", "QQmlComponent"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, adapter)

    def test_dock_stays_byte_frozen_and_state_is_applied_by_host(self):
        import hashlib

        # The frozen DockTile.qml blob is deliberately untouched. State is
        # applied to the QObjects from main.cpp, not by editing visual QML.
        # Read universal-newline text so both LF CI and CRLF Windows checkouts
        # normalize back to the same committed blob bytes.
        tile_blob = DOCK.read_text(encoding="utf-8").encode("utf-8")
        blob_sha = hashlib.sha1(b"blob " + str(len(tile_blob)).encode() +
                                b"\0" + tile_blob).hexdigest()
        self.assertEqual(blob_sha, "a9c59ae79cc3656038f33890ed02b90384f92ed4")
        cpp = self.cpp
        for marker in (
                "static void updateDockActivationProperties(",
                "static void setTileProperty(",
                'setTileProperty(tile, QStringLiteral("activationAvailable"), available)',
                'setTileProperty(tile, QStringLiteral("activationSequence"), sequence)',
                'setTileProperty(tile, QStringLiteral("windowRunning"), running)',
                'setTileProperty(tile, QStringLiteral("windowActive"), active)',
                'setTileProperty(tile, QStringLiteral("activationIntent"), intent)',
                'QQmlProperty accessibleDescription(',
                '&WindowActivationState::stateChanged',
                "updateDockActivationProperties(\n"
                "        window->contentItem(), activationState, activationAdapter)"):
            with self.subTest(marker=marker):
                self.assertIn(marker, cpp)
        # No visual QML source was added or changed.
        self.assertNotIn("activationDescription", self.dock)
        self.assertNotIn("windowRunning", self.dock)
        self.assertIn(
            'ToolTip.text: iconName === "Files" ? "Toggle Files preview" '
            ': iconName === "Settings" ? "Open Settings panel" '
            ': "Open " + iconName', self.dock)


if __name__ == "__main__":
    unittest.main()
