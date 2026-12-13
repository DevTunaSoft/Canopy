"""PE-051: the Qt helper is reaped within a bounded time on every exit path.

The process double comes from ``test_pe018_qt_smoke_event_driven`` and the CLI
runner from ``test_pe018_qt_smoke_real_pump``, so the only thing new here is
what each exit path does to the helper.
"""
from pathlib import Path
import subprocess
import unittest

from tools.qt_smoke import (
    CLEANUP_TIMEOUT_SECONDS,
    LIVENESS_SECONDS,
    MAX_STARTUP_BYTES,
    READY_DEADLINE_SECONDS,
    StartupFailure,
    cleanup_process,
    observe_startup,
)
from tests.test_pe018_qt_smoke_event_driven import ScriptedProcess
from tests.test_pe018_qt_smoke_real_pump import SLOW, run_cli

SOURCE = Path(__file__).resolve().parents[1] / "tools" / "qt_smoke.py"


class CleanupRegressionTests(unittest.TestCase):
    def test_the_cli_failure_path_reaps_the_helper_before_returning_one(self):
        return_code, _, launched = run_cli(
            SLOW, deadline_seconds=0.2, pump=lambda timeout: None)
        self.assertEqual(return_code, 1)
        self.assertEqual(len(launched), 1)
        self.assertIsNotNone(launched[0].poll(),
                             "main returned 1 while its helper was resident")

    def test_a_stuck_helper_is_killed_with_a_second_bounded_wait(self):
        process = ScriptedProcess(
            communicate_error=subprocess.TimeoutExpired("helper", 0.05))
        cleanup_process(process, timeout_seconds=0.05)
        self.assertEqual(process.kills, 1)
        self.assertEqual([call.kwargs["timeout"] for call in process.communicate.call_args_list],
                         [0.05, 0.05])

    def test_a_cleanup_failure_does_not_mask_the_original_error(self):
        process = ScriptedProcess(polls=[7], communicate_error=OSError("pipe already gone"))
        with self.assertRaises(StartupFailure) as raised:
            observe_startup(process, pump=lambda timeout: None, deadline_seconds=1.0,
                            liveness_seconds=0.25)
        self.assertIn("exited", str(raised.exception))

    def test_the_product_contract_bounds_are_preserved(self):
        text = SOURCE.read_text(encoding="utf-8")
        self.assertEqual((READY_DEADLINE_SECONDS, LIVENESS_SECONDS), (12.0, 0.0))
        self.assertEqual((MAX_STARTUP_BYTES, CLEANUP_TIMEOUT_SECONDS), (262144, 5.0))
        self.assertNotIn("time.sleep(5", text)
        # The wait must be pipe-compatible: select() raises WinError 10093 on a
        # Windows pipe, and there is no platform where selectors is the only
        # way to read one.
        self.assertNotIn("import selectors", text)
        self.assertNotIn("DefaultSelector", text)
        self.assertIn("os.set_blocking(", text)
        self.assertIn("cleanup_process(process)", text)


if __name__ == "__main__":
    unittest.main()
