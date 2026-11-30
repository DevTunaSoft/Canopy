"""Offline unit tests for the shell single-instance lock and takeover policy.

No real desktop, Qt runtime, Linux Mint session or background service is used.
PID liveness is injected as a deterministic callable. One test exercises the
real default probe against this test process on the current host only.
"""

import os
import subprocess
import sys
import tempfile
import unittest

from canopy_features.reliability.single_instance_guard import (
    ACQUIRED,
    ALREADY_OWNED,
    COMPETING_INSTANCE,
    INVALID_LOCK,
    LIVE_TAKEN_OVER,
    MAX_LOCK_BYTES,
    STALE_LOCK_BLOCKED,
    STALE_TAKEN_OVER,
    LockRecord,
    SingleInstanceGuard,
    TakeoverPolicy,
    _win32_pid_is_alive,
    pid_is_alive,
)


class SingleInstanceGuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="canopy-sig-test-")
        self.addCleanup(temporary.cleanup)
        self.dir = temporary.name
        self.path = os.path.join(self.dir, "shell.lock")
        self.probe_calls = []

    def guard(self, alive=None):
        def probe(pid):
            self.probe_calls.append(pid)
            return bool(alive) if alive is not None else False
        return SingleInstanceGuard(self.path, probe=probe)

    def seed(self, pid, owner="old-shell"):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(LockRecord(pid=pid, owner=owner).to_text())

    def raw(self):
        with open(self.path, "r", encoding="utf-8") as handle:
            return handle.read()

    # Acquisition ---------------------------------------------------------

    def test_first_acquire_claims_lock_without_probing(self):
        guard = self.guard()
        decision = guard.acquire(pid=2001, owner="classic-shell")
        self.assertEqual(decision.status, ACQUIRED)
        self.assertTrue(decision.granted)
        self.assertEqual(decision.pid, 2001)
        self.assertIsNone(decision.previous_pid)
        self.assertEqual(self.probe_calls, [])
        self.assertEqual(LockRecord.parse(self.raw()),
                         LockRecord(pid=2001, owner="classic-shell"))

    def test_own_pid_is_already_owned_noop(self):
        self.seed(2002)
        guard = self.guard(alive=True)
        decision = guard.acquire(pid=2002)
        self.assertEqual(decision.status, ALREADY_OWNED)
        self.assertTrue(decision.granted)
        self.assertEqual(self.probe_calls, [])
        self.assertIn('"pid": 2002', self.raw())

    # Competing instance ---------------------------------------------------

    def test_competing_live_instance_is_refused(self):
        self.seed(3001, owner="other-shell")
        guard = self.guard(alive=True)
        before = self.raw()
        decision = guard.acquire(pid=4001, owner="classic-shell")
        self.assertEqual(decision.status, COMPETING_INSTANCE)
        self.assertFalse(decision.granted)
        self.assertEqual(decision.previous_pid, 3001)
        self.assertEqual(self.probe_calls, [3001])
        self.assertEqual(self.raw(), before)
        self.assertIn("another live process", decision.reason)

    def test_competing_instance_survives_stale_only_default(self):
        self.seed(3002)
        decision = self.guard(alive=True).acquire(pid=4002)
        self.assertFalse(decision.granted)
        self.assertEqual(decision.status, COMPETING_INSTANCE)

    def test_explicit_always_policy_takes_over_live_owner(self):
        self.seed(3003)
        guarded = self.guard(alive=True)
        decision = guarded.acquire(pid=4003,
                                   policy=TakeoverPolicy.ALWAYS)
        self.assertEqual(decision.status, LIVE_TAKEN_OVER)
        self.assertTrue(decision.granted)
        self.assertEqual(decision.previous_pid, 3003)
        self.assertEqual(LockRecord.parse(self.raw()).pid, 4003)

    # Stale PID ------------------------------------------------------------

    def test_stale_pid_is_taken_over(self):
        self.seed(5001, owner="crashed-shell")
        guard = self.guard(alive=False)
        decision = guard.acquire(pid=6001, owner="classic-shell")
        self.assertEqual(decision.status, STALE_TAKEN_OVER)
        self.assertTrue(decision.granted)
        self.assertEqual(decision.previous_pid, 5001)
        self.assertEqual(self.probe_calls, [5001])
        self.assertEqual(LockRecord.parse(self.raw()),
                         LockRecord(pid=6001, owner="classic-shell"))

    def test_policy_never_blocks_stale_takeover(self):
        self.seed(5002)
        before = self.raw()
        guard = self.guard(alive=False)
        decision = guard.acquire(pid=6002, policy=TakeoverPolicy.NEVER)
        self.assertEqual(decision.status, STALE_LOCK_BLOCKED)
        self.assertFalse(decision.granted)
        self.assertEqual(self.raw(), before)

    # Invalid / bounded input ----------------------------------------------

    def test_malformed_lock_is_refused_without_overwrite(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        guard = self.guard()
        decision = guard.acquire(pid=7001)
        self.assertEqual(decision.status, INVALID_LOCK)
        self.assertFalse(decision.granted)
        self.assertEqual(self.probe_calls, [])
        self.assertEqual(self.raw(), "{not json")

    def test_oversized_lock_is_invalid_bounded_read(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("x" * (MAX_LOCK_BYTES + 1))
        self.assertEqual(self.guard().read()[0], "INVALID")
        decision = self.guard().acquire(pid=7002)
        self.assertEqual(decision.status, INVALID_LOCK)
        self.assertEqual(os.path.getsize(self.path), MAX_LOCK_BYTES + 1)

    def test_explicit_always_can_replace_malformed_lock(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("garbage")
        decision = self.guard().acquire(pid=7003,
                                        policy=TakeoverPolicy.ALWAYS)
        self.assertEqual(decision.status, STALE_TAKEN_OVER)
        self.assertEqual(LockRecord.parse(self.raw()).pid, 7003)

    def test_invalid_pid_and_policy_rejected(self):
        guard = self.guard()
        with self.assertRaises(ValueError):
            guard.acquire(pid=0)
        with self.assertRaises(TypeError):
            guard.acquire(pid="123")
        with self.assertRaises(TypeError):
            guard.acquire(policy="always")
        with self.assertRaises(ValueError):
            guard.acquire(owner="")

    # Release --------------------------------------------------------------

    def test_release_removes_only_own_lock(self):
        self.seed(8001)
        guard = self.guard()
        self.assertFalse(guard.release(pid=9001))
        self.assertIn('"pid": 8001', self.raw())
        self.assertTrue(guard.release(pid=8001))
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(guard.release(pid=8001))

    def test_release_ignores_invalid_lock(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("broken")
        self.assertFalse(self.guard().release(pid=8002))
        self.assertTrue(os.path.exists(self.path))

    # Real default probe on this host only --------------------------------

    def test_default_probe_finds_current_process_on_this_host(self):
        current = os.getpid()
        self.assertTrue(pid_is_alive(current))
        self.assertFalse(pid_is_alive(0))
        self.assertFalse(pid_is_alive(-5))

    # Windows liveness parity (fake kernel32; runs on any host) ------------

    def test_win32_dead_process_with_lingering_handle_is_not_alive(self):
        # OpenProcess succeeds, but the process already exited: exit code 1.
        fake = FakeKernel32(open_ok=True, exit_code=1)
        self.assertFalse(_win32_pid_is_alive(9911, fake))
        self.assertEqual(fake.closed, [FakeKernel32.HANDLE])

    def test_win32_running_process_is_alive(self):
        fake = FakeKernel32(open_ok=True, exit_code=259)  # STILL_ACTIVE
        self.assertTrue(_win32_pid_is_alive(9912, fake))
        self.assertEqual(fake.closed, [FakeKernel32.HANDLE])

    def test_win32_open_not_found_is_not_alive(self):
        # (b) OpenProcess NULL with ERROR_INVALID_PARAMETER (87): no such PID.
        fake = FakeKernel32(open_ok=False, open_error=87)
        self.assertFalse(_probe_fake(fake, 9913))
        self.assertEqual(fake.closed, [])

    def test_win32_open_access_denied_is_alive(self):
        # (a) OpenProcess NULL with ERROR_ACCESS_DENIED (5): live but not
        # openable (elevated, protected or other-user process).
        fake = FakeKernel32(open_ok=False, open_error=5)
        self.assertTrue(_probe_fake(fake, 9915))
        self.assertEqual(fake.closed, [])

    def test_win32_open_other_error_fails_closed_as_alive(self):
        # Unknown failure codes never authorise a takeover.
        fake = FakeKernel32(open_ok=False, open_error=6)  # ERROR_INVALID_HANDLE
        self.assertTrue(_probe_fake(fake, 9916))
        self.assertEqual(fake.closed, [])

    def test_win32_default_probe_does_not_mutate_shared_windll(self):
        if os.name != "nt":
            self.skipTest("Windows only")
        import ctypes
        shared = ctypes.windll.kernel32
        saved = shared.OpenProcess.restype
        shared.OpenProcess.restype = ctypes.c_int  # sentinel
        try:
            pid_is_alive(os.getpid())
            self.assertIs(ctypes.windll.kernel32, shared)
            self.assertIs(shared.OpenProcess.restype, ctypes.c_int)
        finally:
            shared.OpenProcess.restype = saved

    def test_win32_typed_signatures_are_set(self):
        if os.name != "nt":
            self.skipTest("Windows only")
        import ctypes
        from canopy_features.reliability.single_instance_guard import (
            _win32_kernel32_api,
        )
        lib = _win32_kernel32_api()
        self.assertEqual(len(lib.OpenProcess.argtypes), 3)
        self.assertIs(lib.OpenProcess.restype, ctypes.c_void_p)
        self.assertEqual(len(lib.GetExitCodeProcess.argtypes), 2)
        self.assertEqual(lib.CloseHandle.argtypes, [ctypes.c_void_p])

    def test_win32_unqueryable_exit_code_is_alive_like_cpp(self):
        fake = FakeKernel32(open_ok=True, query_ok=False)
        self.assertTrue(_win32_pid_is_alive(9914, fake))
        self.assertEqual(fake.closed, [FakeKernel32.HANDLE])


def _probe_fake(fake, pid):
    """Run the Win32 probe against a fake, supplying its GetLastError value."""
    return _win32_pid_is_alive(pid, fake, last_error=lambda: fake.error)


def _raw_open(pid):
    """Open a process with a private, typed kernel32; return (handle, error)."""
    import ctypes
    lib = ctypes.WinDLL("kernel32", use_last_error=True)
    lib.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    lib.OpenProcess.restype = ctypes.c_void_p
    handle = lib.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    return handle, ctypes.get_last_error()


def _raw_close(handle):
    import ctypes
    lib = ctypes.WinDLL("kernel32", use_last_error=True)
    lib.CloseHandle.argtypes = [ctypes.c_void_p]
    lib.CloseHandle.restype = ctypes.c_int
    lib.CloseHandle(handle)


def _protected_pids():
    """PIDs of well-known protected processes on this host (may be empty)."""
    import csv
    import subprocess
    pids = [4]  # System
    for image in ("lsass.exe", "csrss.exe", "dwm.exe"):
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=20,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for row in csv.reader(out.splitlines()):
            if len(row) >= 2 and row[1].isdigit():
                pids.append(int(row[1]))
    return pids


@unittest.skipUnless(sys.platform == "win32", "Windows process handles only")
class Win32RealProcessTests(unittest.TestCase):
    def test_real_child_killed_with_open_handle_is_not_alive(self):
        # (c) A real child is killed and reaped while this test keeps a handle
        # open. OpenProcess still succeeds on the exited process, so the exit
        # code check is the only thing that can return False here.
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(120)"])
        handle = None
        try:
            handle, err = _raw_open(child.pid)
            self.assertIsNotNone(handle, f"could not open child (error {err})")
            self.assertTrue(pid_is_alive(child.pid))
            child.kill()
            child.wait(timeout=30)
            again, err = _raw_open(child.pid)
            self.assertIsNotNone(
                again, f"precondition: handle must linger (error {err})")
            _raw_close(again)
            self.assertFalse(pid_is_alive(child.pid))
        finally:
            if handle:
                _raw_close(handle)
            if child.poll() is None:
                child.kill()
                child.wait()

    def test_access_denied_protected_process_is_alive(self):
        # (d) A live protected process this user cannot open must be alive.
        denied = None
        for pid in _protected_pids():
            handle, err = _raw_open(pid)
            if handle:
                _raw_close(handle)
                continue
            if err == 5:  # ERROR_ACCESS_DENIED
                denied = pid
                break
        if denied is None:
            self.skipTest("no access-denied protected PID available on this host")
        self.assertTrue(pid_is_alive(denied))


class FakeKernel32:
    """Minimal kernel32 stand-in: a handle that lingers after process exit."""

    HANDLE = 0xBEEF

    def __init__(self, open_ok=True, exit_code=0, query_ok=True, open_error=0):
        self.open_ok = open_ok
        self.exit_code = exit_code
        self.query_ok = query_ok
        self.open_error = open_error
        self.error = 0
        self.closed = []

    def OpenProcess(self, access, inherit, pid):
        self.last_access = access
        if not self.open_ok:
            self.error = self.open_error
            return None
        return self.HANDLE

    def GetExitCodeProcess(self, handle, out_ptr):
        self.last_handle = handle
        if self.query_ok:
            out_ptr.contents.value = self.exit_code
        return 1 if self.query_ok else 0

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


if __name__ == "__main__":
    unittest.main()
