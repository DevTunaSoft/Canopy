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
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "ci" / "build_locked.sh"

BASH = shutil.which("bash") or ""
HOST = socket.gethostname()
POLL = "0.2"


def _bash_ok() -> bool:
    return BASH is not None and SCRIPT.is_file()


@unittest.skipUnless(_bash_ok(), "bash or tools/ci/build_locked.sh missing")
class BuildLockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.lock = pathlib.Path(self.tmp.name) / "build.lock"
        self.addCleanup(self.tmp.cleanup)

    # -- helpers ---------------------------------------------------------
    def run_script(self, *args: str, timeout: float = 120.0) -> subprocess.CompletedProcess:
        return subprocess.run(
            [BASH, str(SCRIPT), "--lock", str(self.lock), *args],
            capture_output=True, text=True, timeout=timeout,
        )

    def start_holder(self, *command: str, extra: tuple[str, ...] = ()) -> subprocess.Popen:
        proc = subprocess.Popen(
            [BASH, str(SCRIPT), "--lock", str(self.lock), *extra, "--", *command],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.addCleanup(self._stop, proc)
        self.wait_for_lock()
        return proc

    def _stop(self, proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                pipe.close()

    def wait_for_lock(self, timeout: float = 60.0) -> None:
        deadline = time.time() + timeout
        recordless = 0
        while time.time() < deadline:
            if self.lock.exists():
                if "pid=" in self._read():
                    return
                # link(2) publishes the record with the lock, so a single empty
                # read is a filesystem visibility artifact. Only a lock that
                # stays recordless is a real failure.
                recordless += 1
                if recordless > 50:      # ~1s of consistently empty reads
                    self.fail("lock file stayed without an owner record")
            time.sleep(0.02)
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
        self.start_holder("sleep", "20")
        record = self._read()
        self.assertRegex(record, r"(?m)^pid=\d+$")
        self.assertIn("host=%s" % HOST, record)
        self.assertIn("cmd=sleep 20", record)
        self.assertRegex(record, r"(?m)^token=\S+$")
        self.assertRegex(record, r"(?m)^epoch=\d+$")
        self.assertRegex(record, r"(?m)^ts=\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_lock_is_never_visible_without_an_owner_record(self) -> None:
        """The record is published atomically with the lock (link, not create+write)."""
        proc = subprocess.Popen(
            [BASH, str(SCRIPT), "--lock", str(self.lock), "--", "sleep", "5"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self._stop, proc)
        samples = 0
        empty = 0
        partial = []
        deadline = time.time() + 60
        while time.time() < deadline:
            text = self._read()
            if text:
                samples += 1
                if "token=" not in text:
                    # A prefix of the record is what a create-then-write lock
                    # exposes. An empty read can be a Windows visibility
                    # artifact, so it is counted separately.
                    if text.strip():
                        partial.append(text)
                    else:
                        empty += 1
            if proc.poll() is not None:
                break
            time.sleep(0.005)
        self.assertGreater(samples, 0, "never observed the lock")
        self.assertEqual(partial, [], "a partially written record was visible")
        self.assertLessEqual(empty, 1, "lock was repeatedly visible with no record")

    def test_passthrough_exit_code_and_release(self) -> None:
        result = self.run_script("--wait", "10", "--", BASH, "-c", "exit 7")
        self.assertEqual(result.returncode, 7)
        self.assertFalse(self.lock.exists())

    def test_caller_releases_lock_on_command_failure(self) -> None:
        failing = subprocess.run(
            [BASH, "-c", "echo boom >&2; exit 3"],
            capture_output=True, text=True,
        )
        self.assertEqual(failing.returncode, 3)
        result = self.run_script("--wait", "10", "--", BASH, "-c", "exit 3")
        self.assertEqual(result.returncode, 3)
        self.assertFalse(self.lock.exists(), "a failed command must still release the lock")

    def test_caller_releases_lock_on_sigterm(self) -> None:
        self.start_holder("sleep", "30")
        pid = self.holder_pid()
        sent = subprocess.run([BASH, "-c", "kill -TERM %d" % pid], capture_output=True)
        if sent.returncode != 0:
            self.skipTest("cannot deliver SIGTERM to the holder from this shell")
        deadline = time.time() + 20
        while time.time() < deadline and self.lock.exists():
            time.sleep(0.05)
        self.assertFalse(self.lock.exists(), "SIGTERM must release the lock")

    def test_hard_killed_holder_is_detected_stale_and_reclaimed(self) -> None:
        """A crash (TerminateProcess, no trap runs) must not block the next caller."""
        holder = self.start_holder("sleep", "60")
        holder.kill()          # no cleanup handler runs, like a real crash
        holder.wait(timeout=20)
        status = None
        deadline = time.time() + 30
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
        script = (
            "echo start >> %s; sleep 0.4; echo end >> %s"
            % (trace.as_posix(), trace.as_posix())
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
        holder = self.start_holder("sleep", "30")
        result = self.run_script("--wait", "4", "--poll", POLL, "--", "echo", "late")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.strip(), "", "waiting must not run the command")
        err = result.stderr
        self.assertIn("BUILD_LOCK_WAIT", err)
        self.assertIn("is busy", err)
        self.assertIn("holder pid:  %d" % self.holder_pid(), err)
        self.assertIn("holder cmd:  sleep 30", err)
        self.assertIn("holder host: %s" % HOST, err)
        self.assertIn("held since:", err)
        self.assertIn("wait budget: 4s", err)

    def test_wait_expiry_prints_the_exact_clear_command(self) -> None:
        self.start_holder("sleep", "30")
        result = self.run_script("--wait", "3", "--poll", POLL, "--", "true")
        self.assertEqual(result.returncode, 1)
        self.assertIn("still held after 3s", result.stderr)
        self.assertIn("--clear", result.stderr)
        self.assertIn("--lock %s" % self.lock, result.stderr)
        self.assertIn("rm -f -- %s" % self.lock, result.stderr)
        self.assertTrue(self.lock.exists(), "a live lock must survive a timeout")

    def test_second_caller_acquires_once_the_holder_releases(self) -> None:
        holder = self.start_holder("sleep", "3")
        result = self.run_script("--wait", "90", "--poll", POLL, "--", "echo", "second")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "second")
        holder.wait(timeout=60)
        self.assertFalse(self.lock.exists())

    def test_wait_zero_fails_fast_and_keeps_the_live_lock(self) -> None:
        holder = self.start_holder("sleep", "30")
        started = time.time()
        result = self.run_script("--wait", "0", "--", "true")
        self.assertEqual(result.returncode, 1)
        self.assertLess(time.time() - started, 30)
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
        self.start_holder("sleep", "30")
        pid = self.holder_pid()
        result = self.run_script("--status")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        self.assertIn("BUILD_LOCK_STATUS: busy", out)
        self.assertIn("holder pid:  %d (alive)" % pid, out)
        self.assertIn("holder cmd:  sleep 30", out)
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
        # reports its own pid and start tick from inside bash.
        proc = subprocess.Popen(
            [BASH, "-c",
             'if [ -r /proc/$$/stat ]; then read -r -a f </proc/$$/stat; '
             'echo "$$ ${f[21]}"; else echo none; fi; exec sleep 60'],
            stdout=subprocess.PIPE, text=True,
        )
        self.addCleanup(self._stop, proc)
        line = (proc.stdout.readline() if proc.stdout else "").strip()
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
        self.write_record(pid=999_999_999)
        result = self.run_script("--wait", "20", "--poll", POLL, "--", "echo", "reclaimed")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "reclaimed")
        self.assertIn("BUILD_LOCK_STALE", result.stderr)
        self.assertIn("no longer running", result.stderr)
        self.assertIn("BUILD_LOCK_RECLAIMED", result.stderr)
        self.assertFalse(self.lock.exists())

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
        tight = subprocess.run(
            [BASH, str(SCRIPT), "--lock", str(self.lock), "--status",
             "--unrecorded-stale-after", "10"],
            capture_output=True, text=True, timeout=60,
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
        holder = subprocess.Popen(
            [BASH, "-c", "echo $$; sleep 30"],
            stdout=subprocess.PIPE, text=True,
        )
        self.addCleanup(self._stop, holder)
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
        holder = self.start_holder("sleep", "30")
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
