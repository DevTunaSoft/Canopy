"""A bound the platform does not honour, measured on a real process tree.

``subprocess.run(timeout=)`` kills one process -- the direct child.  On Windows
it kills that process with ``TerminateProcess`` and then reaps the pipes with an
unbounded ``communicate()``; a child that spawned its own children keeps the
inherited pipe handles open, so two failures follow and neither is visible to a
test that only asserts "the call has a timeout":

* **the hang.**  Output is captured, a descendant holds the pipe, and the
  stdlib's post-kill ``communicate()`` waits for a handle that will not close.
  The *test process* blocks inside the handler: no green gate, no red gate.
* **the leak.**  Output is discarded, so there is no pipe to wait for.  The call
  returns at its bound and its descendants keep running -- holding the port,
  the temp path and the file lock that the test believed it had reclaimed.

Both are demonstrated here against one child: ``bash -c "python grandchild.py &
wait"``, where the grandchild inherits bash's stdout and writes a heartbeat.
The same child under ``run_bounded`` returns inside its bound and the tree is
gone: the heartbeat stops, and the grandchild's pid no longer exists.

The hang is observed without hanging this suite: the old-bound call runs in a
driver subprocess with its own outer bound, and the driver's transcript says
whether it ever reached its own end.
"""
from __future__ import annotations

import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.subprocess_tree_fixture import (
        run_with_captured_output,
        run_with_discarded_output,
    )
    from tests.test_c100_subprocess_bounds import (
        KILL_SLACK,
        BoundedCommandTimeout,
        run_bounded,
        run_required,
    )
except ImportError:  # pragma: no cover - only the direct-script path
    from subprocess_tree_fixture import (
        run_with_captured_output,
        run_with_discarded_output,
    )
    from test_c100_subprocess_bounds import (
        KILL_SLACK,
        BoundedCommandTimeout,
        run_bounded,
        run_required,
    )

BASH = shutil.which("bash") or ""

#: Where the driver subprocess imports the old-bound fixture from.
TESTS_DIR = pathlib.Path(__file__).resolve().parent

#: The bound under test everywhere in this module: long enough for bash and
#: python to start, short enough that a hang is obvious.
TREE_BOUND_SECONDS = 2

#: How long the driver may take before the outer bound kills it.  The driver's
#: own bound is 2 s, so anything near this is the hang, not slow startup.
DRIVER_BOUND_SECONDS = 25

#: A grandchild that inherits the parent's stdout, writes a heartbeat, and
#: never exits on its own.
GRANDCHILD = """\
import os, pathlib, sys, time
beat = pathlib.Path(sys.argv[1])
pathlib.Path(sys.argv[2]).write_text(str(os.getpid()), encoding="utf-8")
beats = 0
while True:
    beats += 1
    beat.write_text("%d %.3f" % (beats, time.time()), encoding="utf-8")
    sys.stdout.write("beat\\n")
    sys.stdout.flush()
    time.sleep(0.1)
"""

#: The old bound, run in its own process so a hang here is an observation
#: instead of a wedged suite.  It prints READY before the call, then EXPIRED if
#: the stdlib's handler ever returns, then DONE.
OLD_BOUND_DRIVER = """\
import subprocess, sys, time
tests_dir, bash, command = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, tests_dir)
from subprocess_tree_fixture import run_with_captured_output
print("READY", flush=True)
started = time.time()
try:
    run_with_captured_output([bash, "-c", command], %d)
except subprocess.TimeoutExpired:
    print("EXPIRED %%.2f" %% (time.time() - started), flush=True)
print("DONE %%.2f" %% (time.time() - started), flush=True)
""" % TREE_BOUND_SECONDS


def process_exists(pid):
    """True when *pid* is a live process on this platform."""
    if os.name == "nt":
        done = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
                              capture_output=True, text=True, timeout=60)
        return str(pid) in done.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def reap_tree(pid):
    """Kill *pid* and its descendants; used only to clean up a deliberate leak."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, timeout=60)
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except OSError:
        pass


def read_beat(path):
    """The heartbeat text, or ``""`` while the grandchild is still starting."""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def wait_for_beat(path, deadline_seconds=15.0):
    """Wait until the grandchild has written at least one heartbeat."""
    deadline = time.time() + deadline_seconds
    while time.time() < deadline:
        text = read_beat(path)
        if text:
            return text
        time.sleep(0.05)
    return ""


@unittest.skipUnless(BASH, "bash is required for the process-tree controls")
class ProcessTreeControlTests(unittest.TestCase):
    """One child, one grandchild, two bounds: the old one and the new one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = pathlib.Path(self.tmp.name)
        self.script = self.work / "grandchild.py"
        self.script.write_text(GRANDCHILD, encoding="utf-8")
        self.beat = self.work / "heartbeat.txt"
        self.pid_file = self.work / "grandchild.pid"
        self.command = "%s %s %s %s & wait" % (
            shlex.quote(sys.executable), shlex.quote(str(self.script)),
            shlex.quote(str(self.beat)), shlex.quote(str(self.pid_file)))
        self.addCleanup(self._reap_leftovers)

    def _reap_leftovers(self):
        """Never let a deliberate leak outlive the test that proved it."""
        pid = self.pid_file.read_text(encoding="utf-8").strip() \
            if self.pid_file.exists() else ""
        if pid.isdigit() and process_exists(int(pid)):
            reap_tree(int(pid))

    def grandchild_pid(self):
        text = self.pid_file.read_text(encoding="utf-8").strip() \
            if self.pid_file.exists() else ""
        return int(text) if text.isdigit() else None

    def start_child(self):
        """Start the child under the old bound's process handling, no pipes."""
        proc = subprocess.Popen([BASH, "-c", self.command],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        self.addCleanup(self._kill, proc)
        self.assertTrue(wait_for_beat(self.beat),
                        "the grandchild never started, so no control is proven")
        return proc

    @staticmethod
    def _kill(proc):
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

    # -- the fixture -------------------------------------------------------

    def test_the_child_really_spawns_a_grandchild(self):
        proc = self.start_child()
        pid = self.grandchild_pid()
        self.assertIsNotNone(pid, "the grandchild never recorded its pid")
        self.assertNotEqual(pid, proc.pid, "the pid is the child, not a grandchild")
        first = read_beat(self.beat)
        time.sleep(0.4)
        self.assertNotEqual(first, read_beat(self.beat),
                            "the grandchild is not running, so nothing is proven")
        self.assertTrue(process_exists(pid))

    # -- the old bound: a hang --------------------------------------------

    def test_old_bound_hangs_when_the_grandchild_holds_the_pipe(self):
        driver = self.work / "old_bound_driver.py"
        driver.write_text(OLD_BOUND_DRIVER, encoding="utf-8")
        started = time.time()
        result = run_bounded([sys.executable, str(driver), str(TESTS_DIR), BASH,
                              self.command],
                             timeout=DRIVER_BOUND_SECONDS,
                             label="the old-bound driver")
        elapsed = time.time() - started
        self.assertIn("READY", result.stdout,
                      "the driver never started its child:\n" + result.stderr)
        self.assertNotIn("DONE", result.stdout,
                         "the old bound returned on this platform in %.1fs; the "
                         "hang this module exists for did not reproduce" % elapsed)
        self.assertEqual(result.returncode, -9,
                         "the driver was expected to outlive its outer bound")
        self.assertGreaterEqual(elapsed, DRIVER_BOUND_SECONDS - 1,
                               "the driver returned early; it did not hang")

    # -- the old bound: a leak --------------------------------------------

    def test_old_bound_leaks_the_grandchild_when_output_is_discarded(self):
        started = time.time()
        with self.assertRaises(subprocess.TimeoutExpired):
            run_with_discarded_output([BASH, "-c", self.command],
                                      TREE_BOUND_SECONDS)
        elapsed = time.time() - started
        self.assertLess(elapsed, TREE_BOUND_SECONDS + KILL_SLACK,
                        "the discarded-output call did not return at its bound")
        pid = self.grandchild_pid()
        self.assertIsNotNone(pid, "the grandchild never recorded its pid")
        self.assertTrue(process_exists(pid),
                        "the grandchild is gone; the leak this module names did "
                        "not reproduce")
        before = read_beat(self.beat)
        time.sleep(0.6)
        self.assertNotEqual(before, read_beat(self.beat),
                            "the leaked grandchild is not running")

    def test_old_bound_leak_is_a_live_process_and_not_a_stale_pid(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            run_with_discarded_output([BASH, "-c", self.command],
                                      TREE_BOUND_SECONDS)
        pid = self.grandchild_pid()
        self.assertIsNotNone(pid)
        self.assertTrue(process_exists(pid),
                        "a pid that no longer exists proves nothing about a leak")
        reap_tree(pid)
        time.sleep(0.3)
        self.assertFalse(process_exists(pid),
                         "the control could not reclaim the tree it leaked")

    # -- the new bound: the tree goes -------------------------------------

    def test_new_bound_returns_within_its_bound(self):
        started = time.time()
        result = run_bounded([BASH, "-c", self.command],
                             timeout=TREE_BOUND_SECONDS,
                             label="bash spawning a grandchild that holds stdout")
        elapsed = time.time() - started
        self.assertLess(elapsed, TREE_BOUND_SECONDS + KILL_SLACK,
                        "run_bounded did not return inside its bound")
        self.assertEqual(result.returncode, -9)

    def test_new_bound_kills_the_tree_the_old_bound_leaked(self):
        result = run_bounded([BASH, "-c", self.command],
                             timeout=TREE_BOUND_SECONDS,
                             label="bash spawning a grandchild that holds stdout")
        self.assertEqual(result.returncode, -9)
        pid = self.grandchild_pid()
        self.assertIsNotNone(pid, "the grandchild never recorded its pid")
        self.assertFalse(process_exists(pid),
                         "the grandchild outlived the bound that killed its tree")
        before = read_beat(self.beat)
        time.sleep(0.6)
        self.assertEqual(before, read_beat(self.beat),
                         "the heartbeat still advances: the tree is alive")

    def test_new_bound_reports_the_kill_with_a_marker(self):
        result = run_bounded([BASH, "-c", self.command],
                             timeout=TREE_BOUND_SECONDS, label="the tree control")
        self.assertIn("<run_bounded:", result.stderr)
        self.assertIn("the tree control", result.stderr)
        self.assertIn("killed after %gs" % TREE_BOUND_SECONDS, result.stderr)

    def test_run_required_names_the_timeout_instead_of_hanging(self):
        with self.assertRaises(BoundedCommandTimeout) as caught:
            run_required([BASH, "-c", self.command], timeout=TREE_BOUND_SECONDS,
                         label="the tree control")
        message = str(caught.exception)
        self.assertIn("the tree control", message)
        self.assertIn("did not finish", message)
        pid = self.grandchild_pid()
        self.assertIsNotNone(pid)
        self.assertFalse(process_exists(pid),
                         "run_required left the tree behind")


if __name__ == "__main__":
    unittest.main()
