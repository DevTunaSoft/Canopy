"""The startup pump the production path uses, run against a real child.

No test here passes ``pump=``, so a host that cannot run the production path
fails here instead of hiding: on Windows the default selector is ``select()``,
which refuses a pipe with ``OSError: [WinError 10093]``, and the production
pump reads the same pipe with a non-blocking ``os.read`` on both platforms.
"""
import contextlib
import io
import subprocess
import sys
import time
import unittest
from unittest import mock

import tools.qt_smoke as qt_smoke
from tools.qt_smoke import (
    LIVENESS_SECONDS,
    READY_MARKER,
    StartupFailure,
    cleanup_process,
    observe_startup,
)

READY = READY_MARKER.decode()
SLOW = "import time\nwhile True: time.sleep(0.1)\n"


def spawn(script):
    return subprocess.Popen([sys.executable, "-c", script],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def ready_script(pause=0.1):
    """A helper that boots, says the marker, then stays alive."""
    return ("import sys, time\n"
            "sys.stderr.write('booting\\n'); sys.stderr.flush()\n"
            f"time.sleep({pause})\n"
            f"sys.stderr.write({READY!r} + '\\n'); sys.stderr.flush()\n" + SLOW)


def run_cli(script, **observe_overrides):
    """Run ``main()`` over a real child running ``script``: (code, stdout, children)."""
    launched, out = [], io.StringIO()
    real_popen, real_observe = subprocess.Popen, qt_smoke.observe_startup

    def popen(argv, **kwargs):
        launched.append(real_popen([sys.executable, "-c", script], **kwargs))
        return launched[-1]

    def observe(process, **kwargs):
        return real_observe(process, **{**kwargs, **observe_overrides})

    with mock.patch.object(qt_smoke.subprocess, "Popen", popen), \
            mock.patch.object(qt_smoke, "observe_startup", observe), \
            mock.patch.object(sys, "argv", ["qt_smoke.py", sys.executable]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        return qt_smoke.main(), out.getvalue(), launched


class RealStartupPumpTests(unittest.TestCase):
    def observe(self, child, **kwargs):
        """Call the production path with no pump; a host error names itself."""
        try:
            return observe_startup(child, **kwargs)
        except TimeoutError:
            raise  # the named give-up reason, not a host failure
        except OSError as error:
            self.fail("production startup pump raised %s on %s: winerror=%r errno=%r %s"
                      " (the wait must not select() on a pipe)"
                      % (type(error).__name__, sys.platform, getattr(error, "winerror", None),
                         getattr(error, "errno", None), error))

    def test_readiness_returns_at_once_and_burns_no_window(self):
        child = spawn(ready_script(pause=0.2))
        started = time.monotonic()
        try:
            captured = self.observe(child, deadline_seconds=10.0)
            elapsed = time.monotonic() - started
            self.assertIn(READY_MARKER, captured)
            self.assertIn(b"booting", captured)
            self.assertIsNone(child.poll(), "child must still be alive at readiness")
            self.assertGreaterEqual(elapsed, 0.2, "readiness is not a zero-wait")
            self.assertLess(elapsed, 2.0, "a fast app must not burn a 5 s window")
            self.assertEqual(LIVENESS_SECONDS, 0.0, "the default must not soak")
        finally:
            cleanup_process(child)

    def test_giving_up_names_the_marker_and_the_deadline_then_reaps(self):
        child = spawn(SLOW)
        started = time.monotonic()
        with self.assertRaises(TimeoutError) as raised:
            self.observe(child, deadline_seconds=0.3)
        self.assertLess(time.monotonic() - started, 3.0)
        self.assertIn(READY, str(raised.exception))
        self.assertIn("0.3s readiness deadline", str(raised.exception))
        self.assertIsNotNone(child.poll(), "the deadline must reap the child")

    def test_a_child_that_stops_talking_before_the_marker_is_named_and_reaped(self):
        """An exit and a closed stderr both end the wait; neither may hang it.

        Windows does not report EOF for a pipe whose writer closed while the
        child lives, so the deadline is what stops that wait there; POSIX names
        the closed channel at once.  Both are named failures, both reaped.
        """
        cases = (("exit", "import sys; sys.stderr.write('boom\\n'); sys.exit(3)",
                  5.0, "readiness", b"boom"),
                 ("closed channel", "import os, time; os.close(2); time.sleep(30)",
                  0.5, "startup channel|readiness deadline", b""))
        for name, script, deadline, reason, output in cases:
            with self.subTest(name), self.assertRaises(StartupFailure) as raised:
                child = spawn(script)
                self.observe(child, deadline_seconds=deadline)
            self.assertRegex(str(raised.exception), reason)
            self.assertIn(output, raised.exception.output)
            self.assertIsNotNone(child.poll(), "the wait must reap the child")

    def test_the_cli_passes_at_the_marker_not_after_a_window(self):
        """The CLI path: PASS as soon as the marker appears, not 5 s later."""
        started = time.monotonic()
        return_code, out, launched = run_cli(ready_script())
        elapsed = time.monotonic() - started
        self.assertEqual(return_code, 0, out)
        self.assertIn("PASS: visible Qt Quick window initialized in", out)
        self.assertLess(elapsed, 3.0, "the CLI still waits a fixed window")
        self.assertIsNotNone(launched[0].poll(), "helper survived a PASS")


if __name__ == "__main__":
    unittest.main()
