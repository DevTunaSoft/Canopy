"""PE-018: the Qt smoke wait is event-driven, not a fixed duration.

The observation loop is driven here by a scripted process double, so each rule
of the poll is proved in milliseconds with no OS process and no real waiting:
the marker ends it, an exit ends it, a closed channel ends it.  The production
pump over a real child — the one path a double cannot prove — is
``test_pe018_qt_smoke_real_pump``; the cleanup that runs on every failing path
is ``test_pe051_qt_smoke_cleanup``, which reuses this module's double.
"""
import time
import unittest
from unittest import mock

from tools.qt_smoke import (
    CLEANUP_TIMEOUT_SECONDS,
    READY_MARKER,
    StartupFailure,
    observe_startup,
)

CLEANUP_CALL = {"timeout": CLEANUP_TIMEOUT_SECONDS}


class ScriptedProcess:
    """Scripted ``poll()`` results; cleanup calls are recorded as ``mock`` calls."""

    def __init__(self, polls=(), communicate_error=None):
        self.polls, self.returncode, self.waits = list(polls), None, []
        self.terminates, self.kills = 0, 0
        self.communicate = mock.Mock(side_effect=communicate_error or (b"", b""))

    def poll(self):
        code = self.polls.pop(0) if self.polls else None
        if code is not None:
            self.returncode = code
        return self.returncode

    def wait(self, timeout=None):
        self.waits.append(timeout)

    def terminate(self):
        self.terminates += 1
        self.returncode = self.returncode or 1

    def kill(self):
        self.kills += 1
        self.returncode = 9


class EventDrivenStartupTests(unittest.TestCase):
    def test_marker_ends_the_wait_within_the_liveness_bound(self):
        chunks = iter([b"WINDOW_ACTIVATION_ADAPTER_LOADED\n", READY_MARKER + b"\n"])
        process = ScriptedProcess()
        captured = observe_startup(process, pump=lambda timeout: next(chunks, None),
                                   deadline_seconds=1.0, liveness_seconds=0.25)
        self.assertIn(READY_MARKER, captured)
        self.assertEqual(len(process.waits), 1)
        self.assertLessEqual(process.waits[0], 0.25 + 1e-6)

    def test_exit_before_the_marker_fails_naming_it_and_never_pumps(self):
        calls = []
        process = ScriptedProcess(polls=[9])
        started = time.monotonic()
        with self.assertRaises(StartupFailure) as raised:
            observe_startup(process, pump=lambda timeout: calls.append(timeout),
                            deadline_seconds=2.0, liveness_seconds=0.25)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(calls, [], "a channel that is never needed is never polled")
        self.assertIn("exited", str(raised.exception))
        self.assertEqual(process.communicate.call_args.kwargs, CLEANUP_CALL)
        self.assertEqual((process.terminates, process.returncode), (0, 9))

    def test_an_early_end_of_the_observation_fails_and_reaps_the_helper(self):
        """At the marker or on a closed channel: a named failure, a reaped helper."""
        cases = (("exit at the marker", [None, 3], READY_MARKER, 0, 3),
                 ("closed channel", [], b"", 1, 1))
        for name, polls, chunk, terminations, code in cases:
            with self.subTest(name), self.assertRaises(StartupFailure):
                process = ScriptedProcess(polls=polls)
                observe_startup(process, pump=lambda timeout: chunk,
                                deadline_seconds=1.0, liveness_seconds=0.25)
            self.assertEqual(process.waits, [], "no soak after an early end")
            self.assertEqual(process.communicate.call_args.kwargs, CLEANUP_CALL)
            self.assertEqual((process.terminates, process.returncode), (terminations, code))


if __name__ == "__main__":
    unittest.main()
