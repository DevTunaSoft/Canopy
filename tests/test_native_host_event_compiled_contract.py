"""Compile-and-run regressions for the pure C++ host-event wire gate.

The harness exercises the same fail-closed contract the compiled Classic
source uses before any Qt/GIO signal reaches the injected host controller.
It is a gate exercise, not a claim that synthetic rows are real OS delivery.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.cmake_target_membership import (
    REQUIRED_CLASSIC_SOURCES, classic_target_membership)

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
HEADER, SOURCE, MAIN, CLI, CMAKE = (
    CLASSIC / "NativeHostEventContract.h",
    CLASSIC / "NativeHostEventSource.cpp",
    CLASSIC / "main.cpp",
    CLASSIC / "cli_argument_validation.h",
    CLASSIC / "CMakeLists.txt",
)

HARNESS = r'''
#include "NativeHostEventContract.h"
#include <iostream>
#include <string>

using namespace canopy_native_events;

static int failures = 0;
static void check(bool ok, const char *label) {
    std::cout << (ok ? "PASS " : "FAIL ") << label << "\n";
    if (!ok) ++failures;
}
static Event make(const std::string &topic, std::int64_t seq,
                  const std::string &source) {
    Event e;
    e.version = PROTOCOL_VERSION;
    e.topic = topic;
    e.sequence = seq;
    e.source = source;
    return e;
}

int main() {
    {
        Gate gate(false);
        std::string outcome;
        Event e = make("window.state.changed", 1, "qt.xcb");
        e.fields["window_count"] = Value(std::int64_t(1));
        check(!gate.apply(e, &outcome) && outcome == "source-unavailable",
              "source-failure");
        check(gate.records().empty(), "source-failure-no-record");
    }
    {
        Gate gate(true);
        std::string outcome;
        Event first = make("window.state.changed", 1, "qt.xcb");
        first.fields["window_count"] = Value(std::int64_t(2));
        check(gate.apply(first, &outcome) && outcome == "accepted", "first-accept");
        Event replay = make("window.state.changed", 1, "qt.wayland");
        replay.fields["window_count"] = Value(std::int64_t(3));
        check(!gate.apply(replay, &outcome) && outcome == "replayed-sequence",
              "replay-rejected");
        Event duplicate = make("window.state.changed", 2, "qt.xcb");
        duplicate.fields["window_count"] = Value(std::int64_t(2));
        check(!gate.apply(duplicate, &outcome) && outcome == "duplicate",
              "duplicate-rejected");
        check(gate.records().size() == 1, "atomic-snapshot");
        check(gate.accepted() == 1 && gate.rejected() == 2, "bounded-counters");
    }
    {
        Gate gate(true);
        std::string outcome;
        Event control = make("capabilities.report", 1, "qt.xcb");
        control.fields["status"] = Value(std::string("CAPABILITY_REPORT"));
        control.fields["network_connected"] = Value(false);
        check(gate.apply(control, &outcome) && outcome == "accepted",
              "accepted-control");
        Event hostile = make("capabilities.report", 2, "qt.xcb");
        hostile.fields["password"] = Value(std::string("SECRET-do-not-commit"));
        check(!gate.apply(hostile, &outcome) && outcome == "rejected",
              "credential-field-rejected");
        Event unknown = make("wifi.scan.changed", 3, "qt.xcb");
        check(!gate.apply(unknown, &outcome) && outcome == "rejected",
              "unknown-topic-rejected");
        check(gate.records().size() == 1, "control-snapshot-unchanged");
    }
    std::cout << (failures == 0 ? "NATIVE_HOST_EVENT_CONTRACT_PASS"
                                : "NATIVE_HOST_EVENT_CONTRACT_FAIL") << "\n";
    return failures == 0 ? 0 : 1;
}
'''


def _compiler():
    for name in ("CXX",):
        explicit = os.environ.get(name)
        if explicit and shutil.which(explicit):
            return shutil.which(explicit)
    for candidate in ("g++", "clang++", "c++"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


class CompiledContractTests(unittest.TestCase):
    @unittest.skipUnless(_compiler(), "no C++17 compiler on this host")
    def test_gate_regressions_execute_in_compiled_cpp(self):
        compiler = _compiler()
        with tempfile.TemporaryDirectory(prefix="canopy-native-host-events-") as folder:
            work = Path(folder)
            harness, binary = (
                work / "harness.cpp",
                work / ("harness.exe" if os.name == "nt" else "harness"),
            )
            harness.write_text(HARNESS, encoding="utf-8")
            built = run_required(
                [compiler, "-std=c++17", "-I" + str(CLASSIC),
                str(harness), "-o", str(binary)],
                120, label="g++ compiled host-event contract")
            self.assertEqual(built.returncode, 0, built.stderr[-2000:])
            # bounds: leaf probe - this child is the compiled probe whose C++ source is a constant in
            # this module; that source has no QProcess, std::system or popen, and the
            # test drives one pure computation, so it cannot spawn.
            run = subprocess.run([str(binary)], capture_output=True,
                                 text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stdout[-2000:])
            self.assertIn("NATIVE_HOST_EVENT_CONTRACT_PASS", run.stdout)
            for marker in ("source-failure", "replay-rejected", "duplicate-rejected",
                           "accepted-control", "credential-field-rejected"):
                self.assertIn("PASS " + marker, run.stdout)


class CompiledBoundaryWiringTests(unittest.TestCase):
    def test_compiled_source_is_added_without_editing_qml_or_assets(self):
        self.assertTrue(HEADER.is_file())
        self.assertTrue(SOURCE.is_file())
        members, commands = classic_target_membership()
        self.assertIn("target_sources", commands)
        self.assertEqual(sorted(set(REQUIRED_CLASSIC_SOURCES) - members), [],
                         "not members of canopy-classic-spike")
        cmake = CMAKE.read_text(encoding="utf-8")
        self.assertNotIn("QML_FILES NativeHostEvent", cmake)

    def test_main_wires_the_opt_in_source_and_one_shot_adapter(self):
        text = MAIN.read_text(encoding="utf-8")
        for marker in (
            '#include "NativeHostEventSource.h"',
            "--native-host-events",
            "--native-host-event-json",
            "--self-test-native-host-events",
            "NativeHostEventSource nativeHostEvents;",
            "nativeHostEvents.install(&app)",
            "CANOPY_NATIVE_HOST_EVENTS_UNAVAILABLE_FAIL_CLOSED",
            "adapter.refreshFromSignals();",
            "CANOPY_NATIVE_HOST_EVENT_ADAPTER_JSON",
        ):
            with self.subTest(marker=marker):
                self.assertTrue(marker in text,
                                "missing compiled wiring marker: " + marker)

    def test_cli_allowlist_covers_new_controls(self):
        text = CLI.read_text(encoding="utf-8")
        for option in ("--native-host-events", "--native-host-event-json",
                       "--self-test-native-host-events"):
            self.assertTrue('"' + option + '"' in text,
                            "missing CLI allowlist entry: " + option)
        self.assertNotIn("QProcess", SOURCE.read_text(encoding="utf-8"))

    def test_gio_include_scopes_qt_signals_macro(self):
        header = (CLASSIC / "NativeHostEventSource.h").read_text(encoding="utf-8")
        for marker in ('#pragma push_macro("signals")', '#undef signals',
                       '#pragma pop_macro("signals")'):
            with self.subTest(marker=marker):
                self.assertTrue(marker in header,
                                "missing GIO/Qt macro guard: " + marker)

    def test_gate_header_has_no_timer_thread_poll_or_queue(self):
        text = HEADER.read_text(encoding="utf-8")
        for token in ("QTimer", "std::thread", "sleep", "while (true)",
                      "socket", "subprocess", "fopen", "ifstream"):
            with self.subTest(token=token):
                self.assertNotIn(token, text)
        self.assertLessEqual(len(re.findall(r"std::deque<[^>]+> m_", text)), 2)


if __name__ == "__main__":
    unittest.main()
