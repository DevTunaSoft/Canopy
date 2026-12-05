"""Contract tests for tools/ci/build_locked.sh - the shared Qt build lock.

Every agent that compiles the Qt tree serialises on one lock file. These tests
pin the behaviour a waiting agent depends on: the holder is named (pid, command,
age, wait budget), a dead holder is reported as stale instead of busy, a lock
with no owner record is bounded, --status never lies, and no caller ever leaves
the lock behind.
"""
from __future__ import annotations

import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 0.13 s, the median child
# 0.12 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "ci" / "build_locked.sh"

BASH = shutil.which("bash") or ""
HOST = socket.gethostname()
POLL = "0.2"

# A `ps` that never answers: models the ps -W fallback wedging on a loaded
# Windows host. It self-terminates in 15s: MSYS `timeout` kills the wrapper it
# started, but the interpreter process that actually sleeps can outlive that
# kill, so the shim is deliberately short-lived instead of leaving a 10-minute
# sleeper behind after a test.
FAKE_PS = "#!/bin/sh\n# liveness probe that never answers\nexec sleep 15\n"

# After a hard kill, how long the killed tree is given to drop the inherited
# stdout/stderr handles before they are closed and abandoned. Bounded: a hung
# test helper is a defect in the suite, not a slow test.
REAP_TIMEOUT = 15.0


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the process *and its descendants*.

    `proc.kill()` on Windows terminates only the direct child. build_locked.sh
    spawns ps/timeout/rm, so a wedged probe would survive and keep the test
    pipes open. taskkill /T /F is the only reliable tree kill here.
    """
    if os.name == "nt":
        killer = shutil.which("taskkill")
        if killer:
            try:
                subprocess.run([killer, "/F", "/T", "/PID", str(proc.pid)],
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=30)
            except (OSError, subprocess.SubprocessError):
                pass
    try:
        proc.kill()
    except OSError:
        pass


def run_bounded(argv: list[str], timeout: float, env=None) -> subprocess.CompletedProcess:
    """subprocess.run, but a wedged child can never hang the suite.

    subprocess.run(timeout=...) is not a bound on Windows: it raises after the
    timeout, then reaps with an unbounded communicate() that waits for every
    inherited pipe handle to close. A script whose `ps` child is stuck keeps
    those handles, so the *test process* blocks forever inside the timeout
    handler. This helper kills the whole tree first, reaps with a second hard
    bound, then abandons the pipes. It always returns; a child that had to be
    killed comes back with returncode -9 and a marker in stderr, so the test
    that expected output fails loudly instead of hanging.
    """
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=env)
    try:
        out, err = proc.communicate(timeout=timeout)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    except subprocess.TimeoutExpired:
        pass
    _kill_tree(proc)
    try:
        out, err = proc.communicate(timeout=REAP_TIMEOUT)
    except subprocess.TimeoutExpired:
        out, err = "", ""
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    marker = "\n<run_bounded: killed after %.0fs; the child did not terminate>\n" % timeout
    return subprocess.CompletedProcess(argv, -9, out or "", (err or "") + marker)


def _bash_ok() -> bool:
    return BASH is not None and SCRIPT.is_file()


@unittest.skipUnless(_bash_ok(), "bash or tools/ci/build_locked.sh missing")
class BuildLockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.lock = pathlib.Path(self.tmp.name) / "build.lock"
        self.addCleanup(self.tmp.cleanup)

    # -- helpers ---------------------------------------------------------
    def run_script(self, *args: str, timeout: float | None = None,
                   env=None) -> subprocess.CompletedProcess:
        """Run the lock script with a bound that always expires.

        The default bound is the caller's own --wait budget plus one probe
        timeout and generous start-up headroom, so a script that ignores its
        deadline is reported as a killed child instead of stalling the module.
        """
        if timeout is None:
            budget = 60.0
            for index, arg in enumerate(args):
                if arg == "--wait" and index + 1 < len(args):
                    try:
                        budget = float(args[index + 1])
                    except ValueError:
                        pass
            timeout = budget + 60.0
        return run_bounded(
            [BASH, str(SCRIPT), "--lock", str(self.lock), *args],
            timeout=timeout, env=env,
        )

    def wedged_ps_env(self, probe_timeout: str = "1") -> dict:
        """PATH whose `ps` never answers, plus the probe ceiling to honour it."""
        bindir = pathlib.Path(self.tmp.name) / "bin"
        bindir.mkdir(exist_ok=True)
        shim = bindir / "ps"
        shim.write_text(FAKE_PS, encoding="utf-8", newline="\n")
        os.chmod(shim, 0o755)
        env = dict(os.environ)
        env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
        env["CANOPY_BUILD_LOCK_PROBE_TIMEOUT"] = probe_timeout
        return env

    def start_event_holder(self) -> subprocess.Popen:
        """A holder that lives until the test releases it, never on a timer.

        A fixture holder with ``sleep 30`` expires if the machine stalls for
        30s between starting it and asserting. Nothing the test is checking is
        about how long a holder lives, so its lifetime is an event: the test
        creates the release file in cleanup and the holder exits then. The
        180s self-limit only stops an orphaned holder (wrapper killed before it
        saw the release file on a starved host) from looping forever; if it
        ever fires, the dependent test fails loudly rather than passing.
        """
        release = pathlib.Path(self.tmp.name) / "release-holder"
        pidfile = pathlib.Path(self.tmp.name) / "holder.pid"
        self.release = release
        proc = subprocess.Popen(
            [BASH, str(SCRIPT), "--lock", str(self.lock), "--",
             BASH, "-c",
             'trap \'rm -f "$2"\' EXIT; echo $$ > "$2"; '
             'while [ ! -e "$1" ] && [ "$SECONDS" -lt 180 ]; do sleep 0.05; done',
             "hold", str(release), str(pidfile)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.addCleanup(self._release, proc, release, pidfile)
        self.wait_for_lock()
        return proc

    def _release(self, proc: subprocess.Popen, release: pathlib.Path,
                 pidfile: pathlib.Path | None = None) -> None:
        release.touch(exist_ok=True)
        # Give the holder the event it is waiting on before forcing TERM: under
        # CPU saturation a hard terminate can take seconds to be scheduled,
        # while the released holder exits on its own. 15s is a cleanup ceiling;
        # if it expires the normal terminate/kill path still bounds the wait.
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            pass
        # The wrapper exits while the lock still exists only when it was killed
        # without running its trap (the crash test). Its command child is then
        # detached: wait for the child's own pidfile to disappear, so the temp
        # directory is not removed while the child is still polling for the
        # release file. The child also self-limits (180s) if the host never
        # schedules it.
        if pidfile is not None:
            deadline = time.time() + 15
            while time.time() < deadline and pidfile.exists():
                time.sleep(0.05)
        if proc.poll() is None:
            self._stop(proc)
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                pipe.close()

    def _stop(self, proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_tree(proc)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                pipe.close()

    def wait_for_lock(self, timeout: float = 60.0) -> None:
        """Wait for the holder's complete owner record, not for a duration.

        An empty read is a Windows filesystem visibility artifact (the lock may
        be observable a moment before its bytes), so it is retried. Only a
        complete record satisfies this wait; a lock that never publishes one
        still fails, just after the ceiling. 60s is a harness ceiling, not an
        assertion about the script's speed: the holder is started by the same
        test process and normally publishes within milliseconds.
        """
        deadline = time.time() + timeout
        saw_file = False
        while time.time() < deadline:
            if self.lock.exists():
                saw_file = True
                if "pid=" in self._read():
                    return
            time.sleep(0.02)
        if saw_file:
            self.fail("lock file existed for 60s without ever publishing an owner record")
        self.fail("holder never created the lock file")

    def _read(self) -> str:
        try:
            return self.lock.read_text(encoding="utf-8", errors="replace")
        except OSError:          # absent, or briefly locked by the writer
            return ""

    def holder_pid(self) -> int:
        """The pid recorded in the lock (an MSYS pid, not the Windows Popen pid)."""
        for line in self._read().splitlines():
            if line.startswith("pid="):
                return int(line[4:])
        self.fail("lock record has no pid")

    def holder_cmd(self) -> str:
        """The command line the lock record actually carries."""
        for line in self._read().splitlines():
            if line.startswith("cmd="):
                return line[4:]
        self.fail("lock record has no cmd")

    def write_record(self, **overrides: object) -> None:
        fields = {
            "version": 1,
            "pid": 999_999_999,
            "host": HOST,
            "start": "",
            "token": "test-token",
            "epoch": int(time.time()),
            "ts": "2026-12-03T20:00:00Z",
            "cwd": "/tmp/test",
            "cmd": "sleep 999",
        }
        fields.update(overrides)
        self.lock.write_text(
            "".join("%s=%s\n" % (key, value) for key, value in fields.items()),
            encoding="utf-8",
        )

    def age_the_lock(self, seconds: int) -> None:
        stamp = time.time() - seconds
        os.utime(self.lock, (stamp, stamp))

    # -- acquire / release -----------------------------------------------
    def test_acquires_runs_command_and_releases(self) -> None:
        result = self.run_script("--wait", "10", "--", "echo", "compiled")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "compiled")
        self.assertFalse(self.lock.exists(), "lock must be released after the command")

    def test_record_names_the_holder(self) -> None:
        self.start_event_holder()
        record = self._read()
        self.assertRegex(record, r"(?m)^pid=\d+$")
        self.assertIn("host=%s" % HOST, record)
        self.assertRegex(record, r"(?m)^cmd=\S.*$")
        self.assertIn("while", record)   # the fixture command, shell-quoted
        self.assertIn("hold", record)
        self.assertRegex(record, r"(?m)^token=\S+$")
        self.assertRegex(record, r"(?m)^epoch=\d+$")
        self.assertRegex(record, r"(?m)^ts=\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_lock_is_never_visible_without_an_owner_record(self) -> None:
        """The record is published atomically with the lock (link, not create+write)."""
        release = pathlib.Path(self.tmp.name) / "release-atomic"
        proc = subprocess.Popen(
            [BASH, str(SCRIPT), "--lock", str(self.lock), "--",
             BASH, "-c",
             'while [ ! -e "$1" ] && [ "$SECONDS" -lt 180 ]; do sleep 0.05; done',
             "hold", str(release)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self._release, proc, release)
        complete = 0
        partial = []
        # Sample a fixed number of complete records rather than "whatever fits
        # in N seconds": the holder cannot leave until cleanup, so the only
        # clock here is a 120s harness ceiling that cannot end the sampling
        # early into a pass. Empty reads are not sampled at all: on Windows a
        # lock can be observable a moment before its bytes, and an empty read
        # therefore says nothing about atomicity. The invariant that can be
        # violated is a *non-empty* prefix of the record being visible.
        deadline = time.time() + 120
        while complete < 50 and time.time() < deadline:
            text = self._read()
            if text.strip():
                if all(field in text for field in
                       ("version=1", "pid=", "host=", "token=", "cmd=")):
                    complete += 1
                else:
                    partial.append(text)
            time.sleep(0.005)
        self.assertGreater(complete, 0, "never observed a complete lock record")
        self.assertEqual(partial, [], "a partially written record was visible")

    def test_passthrough_exit_code_and_release(self) -> None:
        result = self.run_script("--wait", "10", "--", BASH, "-c", "exit 7")
        self.assertEqual(result.returncode, 7)
        self.assertFalse(self.lock.exists())

    def test_caller_releases_lock_on_command_failure(self) -> None:
        failing = run_required(
            [BASH, "-c", "echo boom >&2; exit 3"], CHILD_TIMEOUT_SECONDS,
            label="bash -c 'echo boom >&2; exit 3'",
        )
        self.assertEqual(failing.returncode, 3)
        result = self.run_script("--wait", "10", "--", BASH, "-c", "exit 3")
        self.assertEqual(result.returncode, 3)
        self.assertFalse(self.lock.exists(), "a failed command must still release the lock")

    def test_caller_releases_lock_on_sigterm(self) -> None:
        holder = self.start_event_holder()
        pid = self.holder_pid()
        sent = run_required([BASH, "-c", "kill -TERM %d" % pid],
                            CHILD_TIMEOUT_SECONDS, label="kill -TERM the lock holder")
        if sent.returncode != 0:
            self.skipTest("cannot deliver SIGTERM to the holder from this shell")
        # Wait for the process exit event, not for a deadline. The trap releases
        # the lock before the wrapper exits, so observing the exit is the
        # ordering the test cares about; 60s is a hang ceiling only.
        try:
            holder.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.fail("SIGTERM did not make the holder exit")
        self.assertIsNotNone(holder.poll())
        self.assertFalse(self.lock.exists(), "SIGTERM must release the lock")

    def test_hard_killed_holder_is_detected_stale_and_reclaimed(self) -> None:
        """A crash (TerminateProcess, no trap runs) must not block the next caller."""
        holder = self.start_event_holder()
        holder.kill()          # no cleanup handler runs, like a real crash
        holder.wait(timeout=20)
        status = None
        # Wait for the event "status calls this stale". A live holder never
        # becomes stale, so a ceiling of 120s cannot turn a busy lock green; it
        # only tolerates a loaded host where each --status invocation is slow.
        # The old 30s ceiling was tuned for an idle machine.
        deadline = time.time() + 120
        while time.time() < deadline:
            status = self.run_script("--status")
            if "BUILD_LOCK_STATUS: stale" in status.stdout:
                break
            time.sleep(0.5)
        else:
            self.fail("a crashed holder was still reported as busy: %s"
                      % (status.stdout if status else "<no status output>"))
        result = self.run_script("--wait", "20", "--poll", POLL, "--", "echo", "after-crash")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "after-crash")

    def test_concurrent_callers_never_overlap(self) -> None:
        trace = pathlib.Path(self.tmp.name) / "trace.txt"
        inside = pathlib.Path(self.tmp.name) / "inside"
        # mkdir is the atomic admission test: if any two commands are inside the
        # critical section at once, the second mkdir fails and writes OVERLAP to
        # the trace, which the final assertion rejects. This observes the
        # mutual-exclusion event itself instead of inferring it from timing.
        script = (
            "mkdir %(inside)s 2>/dev/null || echo OVERLAP >> %(trace)s; "
            "echo start >> %(trace)s; sleep 0.4; "
            "echo end >> %(trace)s; rmdir %(inside)s 2>/dev/null"
            % {"inside": inside.as_posix(), "trace": trace.as_posix()}
        )
        procs = [
            subprocess.Popen(
                [BASH, str(SCRIPT), "--lock", str(self.lock), "--wait", "60",
                 "--poll", POLL, "--", BASH, "-c", script],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            for _ in range(3)
        ]
        for proc in procs:
            self.addCleanup(self._stop, proc)
        for proc in procs:
            proc.wait(timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr.read() if proc.stderr else "")
        self.assertEqual(trace.read_text().split(), ["start", "end"] * 3)

    # -- waiting caller sees the holder ----------------------------------
    def test_second_caller_waits_and_reports_holder(self) -> None:
        # The holder never times out, so the waiter cannot race a `sleep 30`
        # expiring on a stalled host. The pid/cmd are captured before the
        # waiter runs, so the assertions compare against the holder that was
        # actually there rather than re-reading a record that may be gone.
        self.start_event_holder()
        pid = self.holder_pid()
        cmd = self.holder_cmd()
        result = self.run_script("--wait", "4", "--poll", POLL, "--", "echo", "late")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.strip(), "", "waiting must not run the command")
        err = result.stderr
        # The busy banner is the event: it must be printed whenever a live lock
        # is encountered, even if startup consumed the whole 4s budget. The
        # script now announces the holder before checking the budget.
        self.assertIn("BUILD_LOCK_WAIT", err)
        self.assertIn("is busy", err)
        self.assertIn("holder pid:  %d" % pid, err)
        self.assertIn("holder cmd:  %s" % cmd, err)
        self.assertIn("holder host: %s" % HOST, err)
        self.assertIn("held since:", err)
        self.assertIn("wait budget: 4s", err)

    def test_wait_expiry_prints_the_exact_clear_command(self) -> None:
        self.start_event_holder()
        result = self.run_script("--wait", "3", "--poll", POLL, "--", "true")
        self.assertEqual(result.returncode, 1)
        self.assertIn("still held after 3s", result.stderr)
        self.assertIn("--clear", result.stderr)
        self.assertIn("--lock %s" % self.lock, result.stderr)
        self.assertIn("rm -f -- %s" % self.lock, result.stderr)
        self.assertTrue(self.lock.exists(), "a live lock must survive a timeout")

    def test_second_caller_acquires_once_the_holder_releases(self) -> None:
        holder = self.start_event_holder()
        # Release is an event scheduled independently of any assertion. A slow
        # host only delays it; the waiter's 90s budget is a harness ceiling, and
        # the assertions are the outcome (command ran, lock gone), not a time.
        releaser = threading.Timer(0.5, lambda: self.release.touch(exist_ok=True))
        releaser.daemon = True
        releaser.start()
        self.addCleanup(releaser.cancel)
        result = self.run_script("--wait", "90", "--poll", POLL, "--", "echo", "second")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "second")
        holder.wait(timeout=60)
        self.assertFalse(self.lock.exists())

    def test_wait_zero_fails_fast_and_keeps_the_live_lock(self) -> None:
        holder = self.start_event_holder()
        started = time.time()
        result = self.run_script("--wait", "0", "--", "true")
        self.assertEqual(result.returncode, 1)
        # The holder is event-controlled and never releases during this test, so
        # a bug that waits for the lock cannot pass by finishing at 59s: it
        # would block until the harness timeout. 60s only proves the zero-budget
        # call returned instead of hanging; it cannot hide a waiting defect.
        self.assertLess(time.time() - started, 60)
        self.assertTrue(self.lock.exists())
        self.assertIsNone(holder.poll(), "the live holder must not be disturbed")

    # -- --status --------------------------------------------------------
    def test_status_while_free(self) -> None:
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: free", result.stdout)
        self.assertIn("wait budget:", result.stdout)
        self.assertFalse(self.lock.exists(), "--status must not create a lock")

    def test_status_while_held(self) -> None:
        self.start_event_holder()
        pid = self.holder_pid()
        cmd = self.holder_cmd()
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        self.assertIn("BUILD_LOCK_STATUS: busy", out)
        self.assertIn("holder pid:  %d (alive)" % pid, out)
        self.assertIn("holder cmd:  %s" % cmd, out)
        self.assertIn("wait budget: 1800s", out)

    def test_status_reports_dead_owner_as_stale(self) -> None:
        self.write_record(pid=999_999_999)
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: stale", result.stdout)
        self.assertIn("no longer running", result.stdout)
        self.assertIn("--clear", result.stdout)

    def test_status_reports_missing_record(self) -> None:
        self.lock.write_text("", encoding="utf-8")
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: busy", result.stdout)
        self.assertIn("no owner record", result.stdout)
        self.assertIn("120s", result.stdout)

    def test_status_pid_reuse_is_stale(self) -> None:
        """An alive pid that was started at a different tick is a recycled pid."""
        # /proc is an MSYS view that native Python cannot see, so the holder
        # reports its own pid and start tick from inside bash. It then stays
        # until cleanup releases it: the pid must be alive for the status call,
        # and "alive" is an event here, not a 60s wall-clock window.
        release = pathlib.Path(self.tmp.name) / "release-pidreuse"
        proc = subprocess.Popen(
            [BASH, "-c",
             'if [ -r /proc/$$/stat ]; then read -r -a f </proc/$$/stat; '
             'echo "$$ ${f[21]}"; else echo none; fi; '
             'while [ ! -e "$1" ] && [ "$SECONDS" -lt 180 ]; do sleep 0.05; done',
             "hold", str(release)],
            stdout=subprocess.PIPE, text=True,
        )
        self.addCleanup(self._release, proc, release)
        stdout = proc.stdout
        line = stdout.readline().strip() if stdout is not None else ""
        if line == "none" or len(line.split()) != 2:
            self.skipTest("platform does not expose /proc/<pid>/stat")
        pid_text, tick = line.split()
        self.write_record(pid=int(pid_text), start=str(int(tick) + 1))
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: stale", result.stdout)
        self.assertIn("reused", result.stdout)

    # -- staleness bounds ------------------------------------------------
    def test_dead_owner_lock_is_reclaimed_automatically(self) -> None:
        """Reclaim is the event "the owner is dead", not the budget expiring."""
        self.write_record(pid=999_999_999)
        started = time.time()
        result = self.run_script("--wait", "300", "--poll", POLL, "--", "echo", "reclaimed")
        elapsed = time.time() - started
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "reclaimed")
        self.assertIn("BUILD_LOCK_STALE", result.stderr)
        self.assertIn("no longer running", result.stderr)
        self.assertIn("BUILD_LOCK_RECLAIMED", result.stderr)
        self.assertFalse(self.lock.exists())
        # A 300s budget that had to be waited out would be a hang for every
        # caller behind a crashed holder; the dead owner is reclaimed on
        # observation instead.
        self.assertLess(elapsed, 120.0,
                        "reclaim waited on the budget instead of the dead owner")

    def test_live_owner_is_refused_and_the_child_is_reaped(self) -> None:
        """The live case uses a real child this test started, and it is reaped."""
        holder = self.start_event_holder()
        result = self.run_script("--wait", "1", "--poll", POLL, "--", "echo", "must-not-run")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.strip(), "", "a live lock must never be broken")
        self.assertIn("is busy", result.stderr)
        self.assertTrue(self.lock.exists())
        self.assertIsNone(holder.poll(), "the live holder must not be disturbed")
        # Reap it ourselves: release the event, then observe the exit event.
        self.release.touch(exist_ok=True)
        holder.wait(timeout=60)
        self.assertIsNotNone(holder.poll(), "the holder must be reaped by the test")
        self.assertFalse(self.lock.exists())

    def test_unreadable_owner_pid_is_named_and_reclaimed(self) -> None:
        """A pid that is not a number cannot name a live process; say so, reclaim."""
        self.write_record(pid="not-a-pid")
        status = self.run_script("--status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn("BUILD_LOCK_STATUS: stale", status.stdout)
        self.assertIn("not a number", status.stdout)
        self.assertIn("unreadable pid", status.stdout)
        result = self.run_script("--wait", "20", "--poll", POLL, "--", "echo", "recovered")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "recovered")
        self.assertIn("BUILD_LOCK_RECLAIMED", result.stderr)

    def test_stale_lock_without_a_pid_is_reclaimed_after_the_bound(self) -> None:
        """A record with no pid at all is bounded by --unrecorded-stale-after."""
        self.lock.write_text("version=1\ntoken=orphan\n", encoding="utf-8")
        self.age_the_lock(600)
        status = self.run_script("--status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn("BUILD_LOCK_STATUS: stale", status.stdout)
        self.assertIn("no owner record", status.stdout)
        result = self.run_script("--wait", "20", "--poll", POLL, "--", "echo", "after-orphan")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "after-orphan")
        self.assertFalse(self.lock.exists())

    # -- bounded liveness (the hang regression) --------------------------
    def test_wedged_liveness_probe_fails_by_name_within_the_deadline(self) -> None:
        """The ps fallback wedges: the script must fail by name, not block.

        Before the fix, `ps -W` ran unbounded before the budget was consulted,
        so --wait 2 blocked for as long as ps did (forever, here).
        """
        env = self.wedged_ps_env()
        self.write_record(pid=999_999_999)
        started = time.time()
        result = self.run_script("--wait", "2", "--probe-timeout", "1",
                                 "--poll", POLL, "--", "echo", "x",
                                 timeout=90, env=env)
        elapsed = time.time() - started
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("BUILD_LOCK_PROBE_TIMEOUT", result.stderr)
        self.assertIn("did not answer within 1s", result.stderr)
        self.assertIn("still held after 2s", result.stderr)
        self.assertEqual(result.stdout.strip(), "", "an unverifiable lock is never broken")
        self.assertTrue(self.lock.exists(), "an unverifiable lock must survive")
        self.assertLess(elapsed, 90.0, "the probe ceiling did not bound the wait")

    def test_status_reports_an_unverifiable_owner_without_claiming_alive(self) -> None:
        env = self.wedged_ps_env()
        self.write_record(pid=999_999_999)
        result = self.run_script("--status", timeout=60, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: unknown", result.stdout)
        self.assertIn("unverified", result.stdout)
        self.assertNotIn("(alive)", result.stdout)

    def test_clear_refuses_a_lock_it_cannot_verify(self) -> None:
        env = self.wedged_ps_env()
        self.write_record(pid=999_999_999)
        result = self.run_script("--clear", timeout=60, env=env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("BUILD_LOCK_PROBE_TIMEOUT", result.stderr)
        self.assertIn("REFUSED", result.stderr)
        self.assertTrue(self.lock.exists(), "an unverifiable lock must never be cleared")

    def test_reclaim_retries_are_bounded_when_the_lock_keeps_changing(self) -> None:
        """A stale lock that is rewritten under every removal attempt is named."""
        stop = threading.Event()

        def churn() -> None:
            counter = 0
            while not stop.is_set():
                counter += 1
                try:
                    self.lock.write_text(
                        "version=1\npid=999999999\nhost=%s\nstart=\ntoken=churn%d\n"
                        "epoch=%d\nts=2026-12-03T20:00:00Z\ncwd=/tmp\ncmd=x\n"
                        % (HOST, counter, int(time.time())),
                        encoding="utf-8")
                except OSError:
                    pass
                time.sleep(0.01)

        writer = threading.Thread(target=churn, daemon=True)
        writer.start()
        self.addCleanup(stop.set)
        try:
            started = time.time()
            result = self.run_script("--wait", "2", "--probe-timeout", "1",
                                     "--poll", POLL, "--", "echo", "x", timeout=90)
        finally:
            stop.set()
            writer.join(timeout=10)
        elapsed = time.time() - started
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(
            "BUILD_LOCK_RECLAIM_FAILED" in result.stderr
            or "still held after 2s" in result.stderr,
            "a lost reclaim race must end in a named failure: %r" % result.stderr)
        self.assertLess(elapsed, 90.0, "the reclaim retry loop is not bounded")
        self.assertLess(len(result.stderr.splitlines()), 200,
                        "the reclaim retry loop spammed stderr (it was spinning)")

    def test_negative_control_without_the_probe_ceiling_hangs(self) -> None:
        """Negative control: remove the deadline and the same script never returns.

        This is what the suite did before the fix. It is safe to run because
        run_bounded kills the whole tree; it is skipped where a tree kill is not
        available, since then the control could leak a sleeping process.
        """
        if os.name == "nt" and not shutil.which("taskkill"):
            self.skipTest("taskkill is unavailable, so the wedged child cannot be reaped")
        env = self.wedged_ps_env(probe_timeout="0")
        self.write_record(pid=999_999_999)
        started = time.time()
        result = self.run_script("--wait", "2", "--probe-timeout", "0",
                                 "--poll", POLL, "--", "echo", "x",
                                 timeout=8, env=env)
        elapsed = time.time() - started
        self.assertEqual(result.returncode, -9,
                         "without a probe ceiling the script must not terminate")
        self.assertIn("run_bounded: killed", result.stderr)
        self.assertGreaterEqual(elapsed, 7.0)

    def test_run_bounded_kills_a_wedged_child(self) -> None:
        """The harness itself is bounded: a child that ignores its timeout dies."""
        started = time.time()
        result = run_bounded([BASH, "-c", "exec sleep 300"], timeout=2)
        self.assertLess(time.time() - started, 40.0, "run_bounded did not return")
        self.assertEqual(result.returncode, -9)
        self.assertIn("run_bounded: killed", result.stderr)

    def test_probe_timeout_flag_is_validated(self) -> None:
        self.assertEqual(self.run_script("--probe-timeout", "soon").returncode, 2)

    def test_lock_without_owner_record_past_bound_is_stale(self) -> None:
        self.lock.write_text("", encoding="utf-8")
        self.age_the_lock(600)
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: stale", result.stdout)
        self.assertIn("no owner record", result.stdout)

    def test_unrecorded_bound_is_configurable(self) -> None:
        self.lock.write_text("", encoding="utf-8")
        self.age_the_lock(30)
        default = self.run_script("--status")
        self.assertIn("busy", default.stdout)
        tight = run_bounded(
            [BASH, str(SCRIPT), "--lock", str(self.lock), "--status",
             "--unrecorded-stale-after", "10"],
            timeout=60,
        )
        self.assertIn("stale", tight.stdout)

    def test_foreign_host_lock_is_honoured_within_max_age(self) -> None:
        self.write_record(host="build-runner-elsewhere", epoch=int(time.time()))
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: busy", result.stdout)
        self.assertIn("build-runner-elsewhere", result.stdout)

    def test_foreign_host_lock_past_max_age_is_stale(self) -> None:
        self.write_record(host="build-runner-elsewhere", epoch=int(time.time()) - 90_000)
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: stale", result.stdout)
        self.assertIn("max-age", result.stdout)

    def test_legacy_plain_tag_lock_is_read_for_its_pid(self) -> None:
        release = pathlib.Path(self.tmp.name) / "release-legacy"
        holder = subprocess.Popen(
            [BASH, "-c",
             'echo $$; while [ ! -e "$1" ] && [ "$SECONDS" -lt 180 ]; do sleep 0.05; done',
             "hold", str(release)],
            stdout=subprocess.PIPE, text=True,
        )
        self.addCleanup(self._release, holder, release)
        pid = int(holder.stdout.readline().strip())
        self.lock.write_text(
            "run_qt_tests.sh %d 2026-12-03T20:00:00Z\n" % pid, encoding="utf-8"
        )
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_STATUS: busy", result.stdout)
        self.assertIn("holder pid:  %d (alive)" % pid, result.stdout)
        self.assertIn("legacy", result.stdout)

    # -- --clear ---------------------------------------------------------
    def test_clear_refuses_a_live_lock(self) -> None:
        holder = self.start_event_holder()
        result = self.run_script("--clear")
        self.assertEqual(result.returncode, 1)
        self.assertIn("REFUSED", result.stderr)
        self.assertTrue(self.lock.exists(), "a live lock must never be cleared")
        self.assertIsNone(holder.poll())

    def test_clear_removes_a_stale_lock(self) -> None:
        self.write_record(pid=999_999_999)
        result = self.run_script("--clear")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_LOCK_CLEARED", result.stderr)
        self.assertFalse(self.lock.exists())

    def test_clear_on_a_free_lock_is_a_no_op(self) -> None:
        result = self.run_script("--clear")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("nothing to do", result.stdout)

    # -- usage -----------------------------------------------------------
    def test_usage_errors_exit_2(self) -> None:
        self.assertEqual(self.run_script().returncode, 2)
        self.assertEqual(self.run_script("--wait", "soon", "--", "true").returncode, 2)
        self.assertEqual(self.run_script("--bogus", "--", "true").returncode, 2)

    def test_help_exits_0(self) -> None:
        result = self.run_script("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--status", result.stdout)
        self.assertIn("--wait", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
