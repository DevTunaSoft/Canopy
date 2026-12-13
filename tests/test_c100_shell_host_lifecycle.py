"""Bounded, observable host process lifecycle tests.

Every adapter is a fake: the runner never spawns, the child never exists, the
lock store is in memory, the clock is virtual and the liveness probe is a set.
No test executes a process, touches a lock file on disk or sleeps.

Run: python -m unittest tests.test_c100_shell_host_lifecycle -v
"""

import json
import os
from pathlib import Path
import tempfile
import unittest

from canopy_core.registry import PackScan, ShellPackInfo
from canopy_core.shell_host import (
    ALREADY_GONE, ALREADY_RUNNING, CANCELLED, EXITED, LIVE_LOCK, NOT_READY,
    NO_PROCESS, READY, STARTED, START_FAILED, STOPPED_GRACEFUL, STOPPED_KILLED,
    BoundedOutput, FileLockStore, HostProcessLifecycle, LaunchHandle,
    LifecycleError, MAX_LINES_PER_DRAIN, MAX_PID, ShellHost, StopResult,
    process_is_alive,
)
from tests.subtest_tables_support import assert_rows

MARKER = "CANOPY_WINDOW_READY"


class FakeClock:
    """Virtual monotonic clock: sleeping moves time by exactly that amount."""

    def __init__(self, start=1000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def pause(self, seconds):
        self.now += seconds


class FakeChild:
    """In-memory child with scripted output and scripted exit behaviour."""

    def __init__(self, pid=4242, lines=(), *, exit_code=None,
                 terminate_exit=None, kill_exit=None, clock=None, emit=None):
        self.pid = pid
        self._lines = list(lines)
        self._exit_code = exit_code
        self._terminate_exit = terminate_exit
        self._kill_exit = kill_exit
        self._clock = clock
        self._emit = dict(emit or {})
        self._polls = 0
        self.reads = 0
        self.terminated = 0
        self.killed = 0
        self.closed = False
        self.waits = []
        self.read_raises = None
        self.terminate_raises = None

    @property
    def remaining(self):
        return len(self._lines)

    def exit_now(self, code):
        self._exit_code = code

    def _status(self):
        if self._exit_code is not None:
            return self._exit_code
        if self.terminated and self._terminate_exit is not None:
            return self._terminate_exit
        if self.killed and self._kill_exit is not None:
            return self._kill_exit
        return None

    def read_line(self):
        self.reads += 1
        if self.read_raises is not None:
            raise self.read_raises
        if self._lines:
            return self._lines.pop(0)
        return None

    def poll(self):
        self._polls += 1
        batch = self._emit.get(self._polls)
        if batch:
            self._lines.extend(batch)
        return self._status()

    def wait(self, timeout):
        self.waits.append(timeout)
        code = self._status()
        if code is None and self._clock is not None:
            self._clock.pause(timeout)
        return code

    def terminate(self):
        self.terminated += 1
        if self.terminate_raises is not None:
            raise self.terminate_raises

    def kill(self):
        self.killed += 1

    def close(self):
        self.closed = True


class FakeRunner:
    """Records argv and returns one prepared child; optionally advances time."""

    def __init__(self, child=None, *, error=None, clock=None, tick=0.0):
        self.child = child
        self.error = error
        self.clock = clock
        self.tick = tick
        self.argv = []
        self.calls = 0

    def __call__(self, argv):
        self.calls += 1
        self.argv.append(argv)
        if self.clock is not None:
            self.clock.pause(self.tick)
        if self.error is not None:
            raise self.error
        return self.child


class FakeLock:
    """In-memory advisory lock body with a removal counter."""

    def __init__(self, text=None):
        self.text = text
        self.removals = 0

    def read(self):
        return self.text

    def remove(self):
        self.text = None
        self.removals += 1


def make_lifecycle(*, lock=None, alive=(), clock=None, max_bytes=None,
                   max_lines=None):
    clock = clock or FakeClock()
    options = {}
    if lock is not None:
        options["lock_store"] = lock
    if max_bytes is not None:
        options["max_output_bytes"] = max_bytes
    if max_lines is not None:
        options["max_output_lines"] = max_lines
    return HostProcessLifecycle(
        "test-host",
        pid_alive=lambda pid: pid in set(alive),
        clock=clock,
        pause=clock.pause,
        **options,
    )


def make_host():
    pack = ShellPackInfo(
        pack_id="com.example.classic", name="classic", description="test pack",
        directory=Path("/nonexecuted/classic"), entrypoint="ui/Main.qml",
        shell_api=1, ui_engine="qt-qml", capabilities=frozenset({"dock"}))
    return ShellHost(PackScan((pack,), (), 1), {}, frozenset({"dock"}))


class StartPathTests(unittest.TestCase):
    def test_start_reports_pid_empty_marker_and_bounded_elapsed(self):
        clock = FakeClock()
        child = FakeChild(pid=4242, clock=clock)
        runner = FakeRunner(child, clock=clock, tick=0.25)
        life = make_lifecycle(clock=clock)

        handle = life.start(runner, ("/usr/bin/canopy",))

        self.assertEqual(handle.status, STARTED)
        self.assertTrue(handle.started)
        assert_rows(self, (
            ('handle.pid', self.assertEqual, lambda: handle.pid, lambda: 4242),
            ('handle.marker', self.assertEqual, lambda: handle.marker, lambda: ''),
            ('handle.elapsed', self.assertEqual, lambda: handle.elapsed, lambda: 0.25),
            ('handle.polls', self.assertEqual, lambda: handle.polls, lambda: 0),
        ))
        self.assertFalse(handle.ready)

    def test_start_passes_argv_tuple_to_the_injected_runner(self):
        child = FakeChild()
        runner = FakeRunner(child)
        life = make_lifecycle()

        life.start(runner, ["--mode", "classic"])

        self.assertEqual(runner.argv, [("--mode", "classic")])

    def test_second_start_is_refused_while_the_process_is_live(self):
        first = FakeRunner(FakeChild(pid=11))
        second = FakeRunner(FakeChild(pid=22))
        life = make_lifecycle()
        life.start(first)

        handle = life.start(second)

        self.assertEqual(handle.status, ALREADY_RUNNING)
        self.assertEqual(handle.pid, 11)
        self.assertEqual(second.calls, 0)

    def test_start_is_allowed_again_after_stop(self):
        child = FakeChild(pid=11, terminate_exit=0)
        life = make_lifecycle()
        life.start(FakeRunner(child))
        self.assertEqual(life.stop().status, STOPPED_GRACEFUL)

        handle = life.start(FakeRunner(FakeChild(pid=12)))

        self.assertEqual(handle.status, STARTED)
        self.assertEqual(handle.pid, 12)

    def test_start_after_an_exited_child_reaps_it_and_starts_again(self):
        old = FakeChild(pid=11)
        life = make_lifecycle()
        life.start(FakeRunner(old))
        old.exit_now(3)

        handle = life.start(FakeRunner(FakeChild(pid=12)))

        self.assertEqual(handle.status, STARTED)
        self.assertEqual(handle.pid, 12)
        self.assertTrue(old.closed)

    def test_start_failure_returns_code_without_leaking_the_message(self):
        runner = FakeRunner(error=RuntimeError("SECRET-TOKEN-42"))
        life = make_lifecycle()

        handle = life.start(runner)

        self.assertEqual(handle.status, START_FAILED)
        self.assertEqual(handle.note, "runner failed: RuntimeError")
        self.assertNotIn("SECRET", handle.note)
        self.assertIsNone(handle.pid)

    def test_runner_without_a_valid_pid_is_refused_and_closed(self):
        child = FakeChild(pid=0)
        life = make_lifecycle()

        handle = life.start(FakeRunner(child))

        self.assertEqual(handle.status, START_FAILED)
        self.assertEqual(handle.note, "runner returned no valid pid")
        self.assertTrue(child.closed)

    def test_child_that_exits_during_launch_is_not_started(self):
        child = FakeChild(pid=77, exit_code=7)
        life = make_lifecycle()

        handle = life.start(FakeRunner(child))

        self.assertEqual(handle.status, START_FAILED)
        self.assertEqual(handle.exit_code, 7)
        self.assertEqual(handle.note, "process exited during launch")
        self.assertTrue(child.closed)

    def test_handle_rejects_an_unknown_status(self):
        with self.assertRaises(LifecycleError):
            LaunchHandle("MADE_UP")


class StaleLockTests(unittest.TestCase):
    def test_stale_json_lock_is_removed_and_recorded(self):
        lock = FakeLock(json.dumps({"pid": 31337}))
        life = make_lifecycle(lock=lock, alive=())

        handle = life.start(FakeRunner(FakeChild()))

        self.assertEqual(handle.status, STARTED)
        self.assertTrue(handle.stale_lock_removed)
        self.assertEqual(handle.previous_lock_pid, 31337)
        self.assertEqual(handle.note, "removed stale lock for dead pid")
        self.assertEqual(lock.removals, 1)
        self.assertIsNone(lock.text)

    def test_stale_bare_pid_lock_is_removed(self):
        lock = FakeLock("31337")
        life = make_lifecycle(lock=lock, alive=())

        handle = life.start(FakeRunner(FakeChild()))

        self.assertTrue(handle.stale_lock_removed)
        self.assertEqual(handle.previous_lock_pid, 31337)

    def test_live_lock_refuses_start_and_names_the_pid(self):
        lock = FakeLock(json.dumps({"pid": 31337}))
        runner = FakeRunner(FakeChild())
        life = make_lifecycle(lock=lock, alive={31337})

        handle = life.start(runner)

        assert_rows(self, (
            ('handle.status', self.assertEqual, lambda: handle.status, lambda: LIVE_LOCK),
            ('handle.previous_lock_pid', self.assertEqual, lambda: handle.previous_lock_pid, lambda: 31337),
            ("'31337'", self.assertIn, lambda: '31337', lambda: handle.note),
            ('handle.note', self.assertEqual, lambda: handle.note, lambda: 'refused: lock names live pid 31337'),
            ('runner.calls', self.assertEqual, lambda: runner.calls, lambda: 0),
            ('lock.removals', self.assertEqual, lambda: lock.removals, lambda: 0),
        ))

    def test_unreadable_lock_is_removed_and_recorded(self):
        lock = FakeLock("this is not a lock")
        life = make_lifecycle(lock=lock, alive=())

        handle = life.start(FakeRunner(FakeChild()))

        self.assertEqual(handle.status, STARTED)
        self.assertTrue(handle.stale_lock_removed)
        self.assertIsNone(handle.previous_lock_pid)
        self.assertEqual(handle.note, "removed unreadable lock")
        self.assertEqual(lock.removals, 1)

    def test_oversized_lock_is_treated_as_unreadable(self):
        lock = FakeLock("9" * 5000)
        life = make_lifecycle(lock=lock, alive=())

        handle = life.start(FakeRunner(FakeChild()))

        self.assertTrue(handle.stale_lock_removed)
        self.assertIsNone(handle.previous_lock_pid)

    def test_no_lock_store_leaves_the_start_path_clean(self):
        life = make_lifecycle()

        handle = life.start(FakeRunner(FakeChild()))

        self.assertFalse(handle.stale_lock_removed)
        self.assertIsNone(handle.previous_lock_pid)


class ReadinessTests(unittest.TestCase):
    def test_ready_on_the_first_poll_reports_the_marker_it_saw(self):
        child = FakeChild(lines=["booting", MARKER + " id=42"])
        life = make_lifecycle()
        life.start(FakeRunner(child))

        handle = life.wait_ready(MARKER, 1.0, 0.25)

        self.assertEqual(handle.status, READY)
        self.assertTrue(handle.ready)
        assert_rows(self, (
            ('handle.marker', self.assertEqual, lambda: handle.marker, lambda: MARKER),
            ('handle.polls', self.assertEqual, lambda: handle.polls, lambda: 1),
            ('handle.last_line', self.assertEqual, lambda: handle.last_line, lambda: MARKER + ' id=42'),
            ('handle.elapsed', self.assertEqual, lambda: handle.elapsed, lambda: 0.0),
        ))

    def test_ready_after_several_polls(self):
        clock = FakeClock()
        child = FakeChild(lines=["booting"], clock=clock, emit={2: [MARKER]})
        life = make_lifecycle(clock=clock)
        life.start(FakeRunner(child))

        handle = life.wait_ready(MARKER, 1.0, 0.25)

        self.assertEqual(handle.status, READY)
        self.assertEqual(handle.polls, 2)
        self.assertEqual(handle.elapsed, 0.25)

    def test_marker_inside_a_longer_line_counts(self):
        child = FakeChild(lines=["window ready: " + MARKER + " (pid 4242)"])
        life = make_lifecycle()
        life.start(FakeRunner(child))

        handle = life.wait_ready(MARKER, 1.0, 0.25)

        self.assertEqual(handle.status, READY)
        self.assertEqual(handle.marker, MARKER)

    def test_timeout_reports_the_last_line_and_poll_count(self):
        clock = FakeClock()
        child = FakeChild(lines=["booting", "loading modules"], clock=clock)
        life = make_lifecycle(clock=clock)
        life.start(FakeRunner(child))

        handle = life.wait_ready(MARKER, 0.5, 0.25)

        assert_rows(self, (
            ('handle.status', self.assertEqual, lambda: handle.status, lambda: NOT_READY),
            ('handle.polls', self.assertEqual, lambda: handle.polls, lambda: 3),
            ('handle.last_line', self.assertEqual, lambda: handle.last_line, lambda: 'loading modules'),
            ('handle.elapsed', self.assertEqual, lambda: handle.elapsed, lambda: 0.5),
            ('handle.marker', self.assertEqual, lambda: handle.marker, lambda: ''),
        ))

    def test_timeout_never_reports_ready_without_the_marker(self):
        life = make_lifecycle()
        life.start(FakeRunner(FakeChild(lines=["still booting"])))

        handle = life.wait_ready(MARKER, 0.5, 0.25)

        self.assertFalse(handle.ready)
        self.assertEqual(handle.marker, "")

    def test_marker_seen_then_exit_is_not_ready(self):
        child = FakeChild(lines=[MARKER])
        life = make_lifecycle()
        life.start(FakeRunner(child))
        child.exit_now(0)

        handle = life.wait_ready(MARKER, 1.0, 0.25)

        self.assertEqual(handle.status, EXITED)
        self.assertFalse(handle.ready)
        self.assertEqual(handle.marker, MARKER)
        self.assertEqual(handle.exit_code, 0)
        self.assertEqual(handle.note,
                         "marker seen but process had already exited")

    def test_child_exit_before_the_marker_is_exited_not_a_timeout(self):
        child = FakeChild(lines=["booting"])
        life = make_lifecycle()
        life.start(FakeRunner(child))
        child.exit_now(9)

        handle = life.wait_ready(MARKER, 1.0, 0.25)

        assert_rows(self, (
            ('handle.status', self.assertEqual, lambda: handle.status, lambda: EXITED),
            ('handle.exit_code', self.assertEqual, lambda: handle.exit_code, lambda: 9),
            ('handle.marker', self.assertEqual, lambda: handle.marker, lambda: ''),
            ('handle.last_line', self.assertEqual, lambda: handle.last_line, lambda: 'booting'),
            ('handle.note', self.assertEqual, lambda: handle.note, lambda: 'process exited before the readiness marker'),
        ))

    def test_cancel_before_the_marker_returns_cancelled(self):
        life = make_lifecycle()
        life.start(FakeRunner(FakeChild(lines=["booting"])))

        handle = life.wait_ready(MARKER, 1.0, 0.25, cancel=lambda: True)

        self.assertEqual(handle.status, CANCELLED)
        self.assertEqual(handle.polls, 1)
        self.assertFalse(handle.ready)

    def test_cancel_after_the_marker_is_still_not_ready(self):
        life = make_lifecycle()
        life.start(FakeRunner(FakeChild(lines=[MARKER])))

        handle = life.wait_ready(MARKER, 1.0, 0.25, cancel=lambda: True)

        self.assertEqual(handle.status, CANCELLED)
        self.assertEqual(handle.marker, "")

    def test_raising_cancel_predicate_is_treated_as_cancelled(self):
        def broken():
            raise RuntimeError("cancel probe failed")

        life = make_lifecycle()
        life.start(FakeRunner(FakeChild()))

        handle = life.wait_ready(MARKER, 1.0, 0.25, cancel=broken)

        self.assertEqual(handle.status, CANCELLED)

    def test_wait_ready_without_a_process_reports_no_process(self):
        life = make_lifecycle()

        handle = life.wait_ready(MARKER, 1.0, 0.25)

        self.assertEqual(handle.status, NO_PROCESS)
        self.assertEqual(handle.polls, 0)
        self.assertFalse(handle.ready)

    def test_invalid_readiness_inputs_are_refused(self):
        life = make_lifecycle()
        life.start(FakeRunner(FakeChild()))
        for marker in ("", b"READY", "x" * 200):
            with self.assertRaises(LifecycleError):
                life.wait_ready(marker, 1.0, 0.25)
        for deadline in (0, -1, float("nan"), float("inf"), True, "1"):
            with self.assertRaises(LifecycleError):
                life.wait_ready(MARKER, deadline, 0.25)
        for interval in (0, -2, float("nan"), False):
            with self.assertRaises(LifecycleError):
                life.wait_ready(MARKER, 1.0, interval)


class StopPathTests(unittest.TestCase):
    def test_stop_with_nothing_started_is_already_gone(self):
        life = make_lifecycle()

        result = life.stop()

        self.assertEqual(result.status, ALREADY_GONE)
        self.assertFalse(result.stopped)
        self.assertIsNone(result.pid)

    def test_stop_after_the_child_exited_is_already_gone(self):
        child = FakeChild(pid=55)
        life = make_lifecycle()
        life.start(FakeRunner(child))
        child.exit_now(4)

        result = life.stop()

        self.assertEqual(result.status, ALREADY_GONE)
        self.assertEqual(result.exit_code, 4)
        self.assertEqual(result.note, "process had already exited")
        self.assertFalse(result.stopped)

    def test_stop_terminates_and_reports_graceful_exit(self):
        child = FakeChild(pid=55, terminate_exit=0)
        life = make_lifecycle()
        life.start(FakeRunner(child))

        result = life.stop(grace=0.5, kill_wait=0.25)

        assert_rows(self, (
            ('result.status', self.assertEqual, lambda: result.status, lambda: STOPPED_GRACEFUL),
            ('result.exit_code', self.assertEqual, lambda: result.exit_code, lambda: 0),
            ('child.terminated', self.assertEqual, lambda: child.terminated, lambda: 1),
            ('child.killed', self.assertEqual, lambda: child.killed, lambda: 0),
            ('child.waits', self.assertEqual, lambda: child.waits, lambda: [0.5]),
        ))
        self.assertTrue(child.closed)
        self.assertTrue(result.exited)

    def test_silent_child_that_ignores_terminate_is_killed(self):
        child = FakeChild(pid=55, terminate_exit=None, kill_exit=-9)
        life = make_lifecycle()
        life.start(FakeRunner(child))

        result = life.stop(grace=0.5, kill_wait=0.25)

        assert_rows(self, (
            ('result.status', self.assertEqual, lambda: result.status, lambda: STOPPED_KILLED),
            ('child.terminated', self.assertEqual, lambda: child.terminated, lambda: 1),
            ('child.killed', self.assertEqual, lambda: child.killed, lambda: 1),
            ('result.exit_code', self.assertEqual, lambda: result.exit_code, lambda: -9),
        ))
        self.assertTrue(result.exited)
        self.assertEqual(child.waits, [0.5, 0.25])

    def test_child_that_never_exits_is_killed_after_both_bounds(self):
        clock = FakeClock()
        child = FakeChild(pid=55, clock=clock)
        life = make_lifecycle(clock=clock)
        life.start(FakeRunner(child))

        result = life.stop(grace=2.0, kill_wait=1.0)

        self.assertEqual(result.status, STOPPED_KILLED)
        self.assertFalse(result.exited)
        self.assertIsNone(result.exit_code)
        self.assertEqual(result.elapsed, 3.0)
        self.assertTrue(child.closed)

    def test_stop_waits_are_exactly_the_supplied_bounds(self):
        child = FakeChild(terminate_exit=None, kill_exit=None)
        life = make_lifecycle()
        life.start(FakeRunner(child))

        life.stop(grace=0.125, kill_wait=0.0625)

        self.assertEqual(child.waits, [0.125, 0.0625])

    def test_stop_without_a_process_stays_already_gone_after_a_stop(self):
        child = FakeChild(terminate_exit=0)
        life = make_lifecycle()
        life.start(FakeRunner(child))
        life.stop()

        result = life.stop()

        self.assertEqual(result.status, ALREADY_GONE)
        self.assertFalse(result.stopped)
        self.assertEqual(result.pid, 4242)

    def test_negative_stop_bounds_are_refused(self):
        life = make_lifecycle()
        with self.assertRaises(LifecycleError):
            life.stop(grace=-1)
        with self.assertRaises(LifecycleError):
            life.stop(kill_wait=-1)
        with self.assertRaises(LifecycleError):
            life.stop(grace=True)
        with self.assertRaises(LifecycleError):
            life.stop(grace=float("nan"))

    def test_stop_result_rejects_an_unknown_status(self):
        with self.assertRaises(LifecycleError):
            StopResult("SUCCESS")


class OutputBoundTests(unittest.TestCase):
    def test_byte_bound_keeps_only_the_tail(self):
        clock = FakeClock()
        child = FakeChild(lines=["a" * 20, "b" * 20, "LAST"], clock=clock)
        life = make_lifecycle(clock=clock, max_bytes=32)
        life.start(FakeRunner(child))

        handle = life.wait_ready(MARKER, 0.25, 0.25)

        assert_rows(self, (
            ('handle.status', self.assertEqual, lambda: handle.status, lambda: NOT_READY),
            ('handle.last_line', self.assertEqual, lambda: handle.last_line, lambda: 'LAST'),
            ("len(life.output.encode('utf-8'))", self.assertLessEqual, lambda: len(life.output.encode('utf-8')), lambda: 32),
            ('life.dropped_lines', self.assertGreaterEqual, lambda: life.dropped_lines, lambda: 1),
        ))
        self.assertTrue(life.output_truncated)

    def test_line_count_bound_keeps_only_the_tail(self):
        clock = FakeClock()
        child = FakeChild(lines=["line-" + str(i) for i in range(10)], clock=clock)
        life = make_lifecycle(clock=clock, max_lines=3)
        life.start(FakeRunner(child))

        handle = life.wait_ready(MARKER, 0.25, 0.25)

        self.assertEqual(handle.last_line, "line-9")
        self.assertEqual(life.captured_lines, 10)
        self.assertEqual(life.dropped_lines, 7)
        self.assertTrue(life.output_truncated)

    def test_single_oversized_line_is_truncated(self):
        child = FakeChild(lines=["x" * 5000])
        life = make_lifecycle(max_bytes=64)
        life.start(FakeRunner(child))

        life.wait_ready(MARKER, 0.25, 0.25)

        self.assertLessEqual(len(life.last_line.encode("utf-8")), 64)
        self.assertTrue(life.output_truncated)

    def test_chatty_child_drain_is_capped_per_poll(self):
        clock = FakeClock()
        child = FakeChild(lines=["noise-" + str(i) for i in range(1000)],
                          clock=clock)
        life = make_lifecycle(clock=clock)
        life.start(FakeRunner(child))

        life.wait_ready(MARKER, 0.5, 0.25)

        self.assertEqual(life.captured_lines, 3 * MAX_LINES_PER_DRAIN)
        self.assertEqual(child.remaining, 1000 - 3 * MAX_LINES_PER_DRAIN)

    def test_output_bound_rejects_invalid_limits(self):
        with self.assertRaises(LifecycleError):
            BoundedOutput(0, 1)
        with self.assertRaises(LifecycleError):
            BoundedOutput(1, 0)
        with self.assertRaises(LifecycleError):
            BoundedOutput(True, 1)

    def test_contains_searches_only_the_retained_window(self):
        # contains() backs the readiness-marker check in _drain/wait_ready:
        # it must find markers still in the window and must not resurrect
        # lines already evicted by the line bound.
        output = BoundedOutput(1000, 2)
        output.feed("NEEDLE-old")
        output.feed("alpha")
        output.feed("beta")
        self.assertEqual(output.text(), "alpha\nbeta")
        self.assertTrue(output.contains("alpha"))
        self.assertTrue(output.contains("bet"))
        self.assertFalse(output.contains("NEEDLE"))
        self.assertFalse(output.contains("gamma"))

    def test_output_preserves_arrival_order_and_replays_deterministically(self):
        # The window is a rolling tail in arrival order, never sorted:
        # out-of-order labels stay in feed order, and replaying the same
        # feed sequence yields byte-identical text and counters.
        def replay():
            output = BoundedOutput(1000, 10)
            for line in ("zeta", "alpha", "mid"):
                output.feed(line)
            return output.text(), output.total_lines, output.dropped_lines

        self.assertEqual(replay(), ("zeta\nalpha\nmid", 3, 0))
        self.assertEqual(replay(), replay())

        def replay_bounded():
            output = BoundedOutput(64, 3)
            for index in range(10):
                output.feed("line-%d" % index)
            return (output.text(), output.total_lines,
                    output.dropped_lines, output.truncated, output.last_line)

        expected = ("line-7\nline-8\nline-9", 10, 7, True, "line-9")
        self.assertEqual(replay_bounded(), expected)
        self.assertEqual(replay_bounded(), replay_bounded())

    def test_read_line_failure_does_not_break_the_bounded_wait(self):
        clock = FakeClock()
        child = FakeChild(clock=clock)
        child.read_raises = OSError("pipe gone")
        life = make_lifecycle(clock=clock)
        life.start(FakeRunner(child))

        handle = life.wait_ready(MARKER, 0.5, 0.25)

        self.assertEqual(handle.status, NOT_READY)
        self.assertEqual(handle.polls, 3)


class FileLockStoreTests(unittest.TestCase):
    def test_reads_and_removes_one_lock_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shell.lock"
            store = FileLockStore(path)
            self.assertIsNone(store.read())

            path.write_text(json.dumps({"pid": 1234}), encoding="utf-8")
            self.assertEqual(json.loads(store.read())["pid"], 1234)
            store.remove()
            self.assertFalse(path.exists())
            store.remove()
            self.assertIsNone(store.read())

    def test_stale_lock_file_is_removed_before_start(self):
        clock = FakeClock()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shell.lock"
            path.write_text(json.dumps({"pid": 31337}), encoding="utf-8")
            life = HostProcessLifecycle(
                "file-host", clock=clock, pause=clock.pause,
                lock_store=FileLockStore(path),
                pid_alive=lambda pid: False)

            handle = life.start(FakeRunner(FakeChild()))

            self.assertEqual(handle.status, STARTED)
            self.assertTrue(handle.stale_lock_removed)
            self.assertEqual(handle.previous_lock_pid, 31337)
            self.assertFalse(path.exists())


class ProbeAndHostOwnershipTests(unittest.TestCase):
    def test_process_probe_finds_this_process_and_not_an_impossible_pid(self):
        self.assertTrue(process_is_alive(os.getpid()))
        self.assertFalse(process_is_alive(MAX_PID))

    def test_process_probe_rejects_an_invalid_pid(self):
        for pid in (0, -1, True, "42"):
            with self.assertRaises(LifecycleError):
                process_is_alive(pid)

    def test_two_hosts_start_independently(self):
        one = make_lifecycle()
        two = make_lifecycle()

        first = one.start(FakeRunner(FakeChild(pid=101)))
        second = two.start(FakeRunner(FakeChild(pid=202)))

        self.assertEqual(first.status, STARTED)
        self.assertEqual(second.status, STARTED)
        self.assertEqual((first.pid, second.pid), (101, 202))

    def test_shell_host_owns_one_lifecycle(self):
        host = make_host()
        clock = FakeClock()

        first = host.process_lifecycle(clock=clock, pause=clock.pause)

        self.assertIs(first, host.process_lifecycle())
        self.assertIsNot(first, make_host().process_lifecycle(
            clock=clock, pause=clock.pause))

    def test_lifecycle_rejects_a_blank_host_id(self):
        clock = FakeClock()
        for host_id in ("", "   ", 42):
            with self.assertRaises(LifecycleError):
                HostProcessLifecycle(host_id, clock=clock, pause=clock.pause,
                                     pid_alive=lambda pid: False)

    def test_lifecycle_requires_callable_clock_and_pause(self):
        with self.assertRaises(LifecycleError):
            HostProcessLifecycle("host", clock=None, pause=lambda s: None)
        with self.assertRaises(LifecycleError):
            HostProcessLifecycle("host", clock=lambda: 0.0, pause=None)


if __name__ == "__main__":
    unittest.main()
