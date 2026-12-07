"""Offline unit tests for bounded process lifecycle events.

No process is started, signalled or inspected and no clock is read; every case
supplies its own monotonic timestamp and asserts a pure transition.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_features.apps import process_exit_events as lifecycle


def start(state, app_id="nemo", pid=100, observed_at=1.0):
    return lifecycle.start(state, app_id, pid, observed_at)


def stop(state, app_id="nemo", pid=100, generation=1, observed_at=2.0,
         exit_code=0):
    return lifecycle.exit_process(state, app_id, pid, generation,
                                  observed_at, exit_code)


class StartTests(unittest.TestCase):
    def test_start_emits_one_event_and_tracks_the_incarnation(self):
        state, events = start(lifecycle.new_state())
        self.assertEqual([event.kind for event in events], [lifecycle.START])
        self.assertEqual(events[0].sequence, 1)
        self.assertEqual(state.event_count, 1)
        self.assertEqual(state.live_generation("nemo"), 1)
        self.assertEqual(len(state.live), 1)

    def test_second_start_for_the_same_app_reuses_the_pid_incarnation(self):
        state, _ = start(lifecycle.new_state())
        state, events = start(state, pid=100, observed_at=3.0)
        self.assertEqual([event.kind for event in events],
                         [lifecycle.PID_REUSED, lifecycle.START])
        self.assertEqual(state.live_generation("nemo"), 2)


class ExitTests(unittest.TestCase):
    def test_clean_exit_emits_exit_and_clears_the_live_process(self):
        state, _ = start(lifecycle.new_state())
        state, events = stop(state)
        self.assertEqual([event.kind for event in events], [lifecycle.EXIT])
        self.assertEqual(events[0].exit_code, 0)
        self.assertIsNone(state.live_generation("nemo"))
        self.assertEqual(len(state.live), 0)

    def test_stale_generation_exit_is_ignored(self):
        state, _ = start(lifecycle.new_state())
        same, events = stop(state, generation=99)
        self.assertEqual(events, ())
        self.assertEqual(same, state)
        self.assertEqual(same.live_generation("nemo"), 1)

    def test_exit_for_an_unknown_process_is_ignored(self):
        state, _ = start(lifecycle.new_state())
        same, events = stop(state, pid=999, generation=1)
        self.assertEqual(events, ())
        self.assertEqual(same, state)

    def test_reused_pid_emits_pid_reused_before_the_new_start(self):
        state, _ = start(lifecycle.new_state(), "nemo", 100)
        state, events = start(state, "files", 100, 3.0)
        self.assertEqual([event.kind for event in events],
                         [lifecycle.PID_REUSED, lifecycle.START])
        self.assertEqual(events[0].app_id, "nemo")
        self.assertEqual(events[1].app_id, "files")
        self.assertIsNone(state.live_generation("nemo"))
        self.assertEqual(state.live_generation("files"), 2)


class CrashLoopTests(unittest.TestCase):
    def crash_once(self, state, moment):
        state, _ = start(state, observed_at=moment)
        generation = state.live_generation("nemo")
        return stop(state, generation=generation, observed_at=moment + 1,
                    exit_code=1)

    def test_threshold_crossing_emits_crash_loop_exactly_once(self):
        state = lifecycle.new_state()
        state, events = self.crash_once(state, 1.0)
        self.assertEqual([event.kind for event in events], [lifecycle.EXIT])
        self.assertFalse(state.is_crash_looping("nemo"))
        state, events = self.crash_once(state, 10.0)
        self.assertFalse(state.is_crash_looping("nemo"))
        state, events = self.crash_once(state, 20.0)
        self.assertEqual([event.kind for event in events],
                         [lifecycle.EXIT, lifecycle.CRASH_LOOP])
        self.assertTrue(state.is_crash_looping("nemo"))
        state, events = self.crash_once(state, 30.0)
        self.assertEqual([event.kind for event in events], [lifecycle.EXIT])

    def test_crashes_outside_the_window_do_not_accumulate(self):
        state = lifecycle.new_state(crash_window=5)
        for moment in (1.0, 100.0, 200.0):
            state, events = self.crash_once(state, moment)
            self.assertNotIn(lifecycle.CRASH_LOOP,
                             [event.kind for event in events])
        self.assertFalse(state.is_crash_looping("nemo"))

    def test_clean_exit_clears_crash_history(self):
        state = lifecycle.new_state()
        for moment in (1.0, 10.0, 20.0):
            state, _ = self.crash_once(state, moment)
        self.assertTrue(state.is_crash_looping("nemo"))
        state, _ = start(state, observed_at=30.0)
        state, events = stop(state, generation=state.live_generation("nemo"),
                             observed_at=31.0, exit_code=0)
        self.assertFalse(state.is_crash_looping("nemo"))
        state, events = self.crash_once(state, 40.0)
        self.assertEqual([event.kind for event in events], [lifecycle.EXIT])

    def test_clear_crash_state_rearms_detection(self):
        state = lifecycle.new_state()
        for moment in (1.0, 10.0, 20.0):
            state, _ = self.crash_once(state, moment)
        state = lifecycle.clear_crash_state(state, "nemo")
        self.assertFalse(state.is_crash_looping("nemo"))
        self.assertEqual(state.recent_exits, ())


class BoundTests(unittest.TestCase):
    def test_history_keeps_only_the_newest_events(self):
        state = lifecycle.new_state(max_events=2)
        for index in range(3):
            state, _ = start(state, "app%d" % index, 100 + index,
                             float(index + 1))
        self.assertEqual(state.event_count, 2)
        self.assertEqual([event.sequence for event in state.events], [2, 3])

    def test_application_capacity_is_bounded(self):
        state = lifecycle.new_state(max_apps=1)
        state, _ = start(state, "nemo", 100, 1.0)
        with self.assertRaises(lifecycle.ProcessEventError):
            start(state, "files", 200, 2.0)

    def test_time_moving_backwards_is_refused(self):
        state, _ = start(lifecycle.new_state(), observed_at=5.0)
        with self.assertRaises(lifecycle.ProcessEventError):
            start(state, "files", 200, 4.0)
        with self.assertRaises(lifecycle.ProcessEventError):
            stop(state, observed_at=4.0)

    def test_invalid_observations_are_refused(self):
        state = lifecycle.new_state()
        for pid in (0, -1, True, "100", lifecycle.MAX_PID + 1):
            with self.assertRaises(lifecycle.ProcessEventError):
                start(state, "nemo", pid, 1.0)
        for app_id in ("", "Nemo", "nemo\n", None):
            with self.assertRaises(lifecycle.ProcessEventError):
                start(state, app_id, 100, 1.0)
        with self.assertRaises(lifecycle.ProcessEventError):
            start(state, "nemo", 100, float("nan"))

    def test_invalid_exit_codes_are_refused(self):
        state, _ = start(lifecycle.new_state())
        with self.assertRaises(lifecycle.ProcessEventError):
            stop(state, exit_code=256)

    def test_state_bounds_are_refused(self):
        with self.assertRaises(lifecycle.ProcessEventError):
            lifecycle.new_state(max_events=0)
        with self.assertRaises(lifecycle.ProcessEventError):
            lifecycle.new_state(crash_threshold=lifecycle.MAX_CRASH_THRESHOLD + 1)


class LifecycleBoundaryTests(unittest.TestCase):
    def test_close_drops_state_and_refuses_later_transitions(self):
        state, _ = start(lifecycle.new_state())
        closed = lifecycle.close(state)
        self.assertTrue(closed.closed)
        self.assertEqual(closed.events, ())
        self.assertEqual(closed.live, ())
        self.assertEqual(lifecycle.close(closed), closed)
        with self.assertRaises(lifecycle.ProcessEventError):
            start(closed, "nemo", 100, 10.0)

    def test_transitions_refuse_a_foreign_state(self):
        with self.assertRaises(lifecycle.ProcessEventError):
            lifecycle.start({"live": ()}, "nemo", 100, 1.0)

    def test_state_and_events_are_frozen(self):
        state, events = start(lifecycle.new_state())
        with self.assertRaises(FrozenInstanceError):
            state.sequence = 99
        with self.assertRaises(FrozenInstanceError):
            events[0].kind = lifecycle.EXIT


if __name__ == "__main__":
    unittest.main()
