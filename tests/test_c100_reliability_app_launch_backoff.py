"""Offline unit tests for the bounded relaunch backoff policy.

Time is always an explicit argument here: no clock is read, nothing sleeps, no
process is launched and no Qt or Mint behaviour is claimed.
"""
from dataclasses import FrozenInstanceError
from pathlib import Path
import ast
import unittest

from canopy_features.reliability import app_launch_backoff as backoff


class BackoffGrowthTests(unittest.TestCase):
    def test_backoff_grows_exponentially_then_caps(self):
        config = backoff.BackoffConfig(
            base_delay=1.0, max_delay=8.0, max_failures=10,
            max_attempts_per_window=20, window_seconds=1000.0)
        state = backoff.new_state(config)
        now = 0.0
        for attempt, expected in enumerate((1.0, 2.0, 4.0, 8.0, 8.0, 8.0), 1):
            transition = backoff.admit(state, "browser", now)
            self.assertTrue(transition.decision.allowed)
            state = transition.state
            failure = backoff.report_failure(state, "browser", now)
            state = failure.state
            self.assertFalse(failure.decision.allowed)
            self.assertEqual(failure.decision.reason, backoff.BACKOFF)
            self.assertAlmostEqual(failure.decision.retry_after, expected)
            self.assertEqual(failure.decision.failures, attempt)
            blocked = backoff.admit(state, "browser", now)
            self.assertFalse(blocked.decision.allowed)
            self.assertEqual(blocked.decision.reason, backoff.BACKOFF)
            self.assertAlmostEqual(blocked.decision.retry_after, expected)
            now += expected
        self.assertTrue(backoff.admit(state, "browser", now).decision.allowed)

    def test_repeated_crash_suspends_until_success_or_reset(self):
        config = backoff.BackoffConfig(max_failures=3, window_seconds=1000.0)
        state = backoff.new_state(config)
        for _ in range(3):
            state = backoff.admit(state, "files", 0.0).state
            failure = backoff.report_failure(state, "files", 0.0)
            state = failure.state
            expected = (backoff.SUSPENDED if failure.decision.failures == 3
                        else backoff.BACKOFF)
            self.assertEqual(failure.decision.reason, expected)
        suspended = backoff.admit(state, "files", 10_000.0)
        self.assertFalse(suspended.decision.allowed)
        self.assertEqual(suspended.decision.reason, backoff.SUSPENDED)
        self.assertEqual(suspended.decision.retry_after, 0.0)
        state = backoff.report_success(state, "files")
        self.assertTrue(backoff.admit(state, "files", 10_000.0).decision.allowed)

    def test_success_clears_a_pending_backoff(self):
        state = backoff.new_state()
        state = backoff.admit(state, "mail", 0.0).state
        state = backoff.report_failure(state, "mail", 0.0).state
        self.assertFalse(backoff.admit(state, "mail", 0.0).decision.allowed)
        state = backoff.report_success(state, "mail")
        self.assertTrue(backoff.admit(state, "mail", 0.0).decision.allowed)


class RateLimitTests(unittest.TestCase):
    def test_rate_limit_saturates_and_recovers_as_the_window_slides(self):
        config = backoff.BackoffConfig(
            max_attempts_per_window=3, window_seconds=10.0)
        state = backoff.new_state(config)
        for _ in range(3):
            transition = backoff.admit(state, "mail", 0.0)
            self.assertTrue(transition.decision.allowed)
            state = transition.state
        saturated = backoff.admit(state, "mail", 0.0)
        self.assertFalse(saturated.decision.allowed)
        self.assertEqual(saturated.decision.reason, backoff.RATE_LIMITED)
        self.assertEqual(saturated.decision.retry_after, 10.0)
        self.assertEqual(saturated.decision.failures, 0)

        # A reported success must not restore the exhausted rate budget.
        state = backoff.report_success(saturated.state, "mail")
        partial = backoff.admit(state, "mail", 5.0)
        self.assertEqual(partial.decision.reason, backoff.RATE_LIMITED)
        self.assertAlmostEqual(partial.decision.retry_after, 5.0)

        # The oldest attempts expire as the window slides.
        state = partial.state
        for _ in range(3):
            transition = backoff.admit(state, "mail", 10.0)
            self.assertTrue(transition.decision.allowed)
            state = transition.state
        self.assertEqual(backoff.admit(state, "mail", 10.0).decision.reason,
                         backoff.RATE_LIMITED)

    def test_hammering_never_exceeds_the_window_budget(self):
        config = backoff.BackoffConfig(
            max_attempts_per_window=2, window_seconds=30.0)
        state = backoff.new_state(config)
        admitted = 0
        for _ in range(200):
            transition = backoff.admit(state, "terminal", 0.0)
            admitted += 1 if transition.decision.allowed else 0
            state = transition.state
        self.assertEqual(admitted, 2)

    def test_backoff_reason_wins_while_the_delay_exceeds_the_window(self):
        config = backoff.BackoffConfig(
            base_delay=50.0, max_delay=50.0, max_attempts_per_window=1,
            window_seconds=10.0)
        state = backoff.new_state(config)
        state = backoff.admit(state, "photos", 0.0).state
        state = backoff.report_failure(state, "photos", 0.0).state
        decision = backoff.admit(state, "photos", 1.0).decision
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, backoff.BACKOFF)
        self.assertAlmostEqual(decision.retry_after, 49.0)


class StateBoundTests(unittest.TestCase):
    def test_tracked_keys_are_bounded_and_evicted_keys_start_fresh(self):
        state = backoff.new_state(backoff.BackoffConfig(max_keys=2))
        for key in ("browser", "files", "mail"):
            state = backoff.admit(state, key, 0.0).state
        self.assertLessEqual(state.tracked_key_count, 2)
        state = backoff.report_failure(state, "mail", 0.0).state
        self.assertFalse(backoff.admit(state, "mail", 0.0).decision.allowed)
        state = backoff.admit(state, "files", 0.0).state
        state = backoff.admit(state, "browser", 0.0).state  # evicts mail
        self.assertTrue(backoff.admit(state, "mail", 0.0).decision.allowed)
        self.assertLessEqual(state.tracked_key_count, 2)

    def test_reset_clears_one_key_or_all_state(self):
        state = backoff.new_state(backoff.BackoffConfig(max_failures=1))
        state = backoff.admit(state, "files", 0.0).state
        state = backoff.report_failure(state, "files", 0.0).state
        self.assertEqual(backoff.reset(state, "files").tracked_key_count, 0)
        self.assertEqual(backoff.reset(state).tracked_key_count, 0)
        self.assertTrue(backoff.admit(backoff.reset(state), "files",
                                      0.0).decision.allowed)

    def test_transitions_are_pure_and_do_not_mutate_their_input(self):
        state = backoff.new_state()
        before = state
        transition = backoff.admit(state, "files", 0.0)
        self.assertEqual(state, before)
        self.assertNotEqual(transition.state, before)
        with self.assertRaises(FrozenInstanceError):
            transition.state.keys = ()
        with self.assertRaises(FrozenInstanceError):
            transition.decision.allowed = True

    def test_identical_inputs_produce_identical_states(self):
        def run():
            state = backoff.new_state(backoff.BackoffConfig(max_keys=4))
            for step, key in enumerate(("a", "b", "a", "c")):
                state = backoff.admit(state, key, step * 1.5).state
                state = backoff.report_failure(state, key, step * 1.5).state
            return state

        # Oracle: the state the documented policy must produce, expressed as
        # literals -- LRU order, failure streak, next-allowed gate and the
        # attempts actually admitted.  A repeat of run() is not an oracle.
        expected = [
            ("b", 1, 2.5, (1.5,)),
            ("a", 2, 5.0, (0.0, 3.0)),
            ("c", 1, 5.5, (4.5,)),
        ]
        for state in (run(), run()):
            observed = [(key, value.failures, value.next_allowed, value.attempts)
                        for key, value in state.keys]
            self.assertEqual(observed, expected)


class BackoffRefusalTests(unittest.TestCase):
    def test_invalid_configuration_is_refused(self):
        bad = [
            {"base_delay": 0}, {"base_delay": -1}, {"base_delay": float("nan")},
            {"base_delay": float("inf")}, {"base_delay": True},
            {"max_delay": 0}, {"base_delay": 2, "max_delay": 1},
            {"max_failures": 0}, {"max_failures": 65},
            {"max_attempts_per_window": 0},
            {"max_attempts_per_window": 1025},
            {"window_seconds": 0}, {"window_seconds": float("nan")},
            {"window_seconds": backoff.MAX_WINDOW_SECONDS + 1},
            {"max_keys": 0}, {"max_keys": 257},
        ]
        for kwargs in bad:
            with self.subTest(kwargs=repr(kwargs)):
                with self.assertRaises(backoff.LaunchBackoffError):
                    backoff.BackoffConfig(**kwargs)

    def test_invalid_keys_are_refused(self):
        state = backoff.new_state()
        for key in ("", "Browser", "../etc", "has space", "a" * 129, 42, None):
            with self.subTest(key=repr(key)):
                with self.assertRaisesRegex(backoff.LaunchBackoffError,
                                            "invalid application key"):
                    backoff.admit(state, key, 0.0)

    def test_non_finite_time_is_refused(self):
        state = backoff.new_state()
        for now in ("0", float("nan"), float("inf"), True, None):
            with self.subTest(now=repr(now)):
                with self.assertRaises(backoff.LaunchBackoffError):
                    backoff.admit(state, "files", now)
                with self.assertRaises(backoff.LaunchBackoffError):
                    backoff.report_failure(state, "files", now)

    def test_malformed_state_and_decisions_are_refused(self):
        with self.assertRaises(backoff.LaunchBackoffError):
            backoff.admit({"keys": ()}, "files", 0.0)
        with self.assertRaises(backoff.LaunchBackoffError):
            backoff.LaunchDecision(True, "MAYBE", 0.0, 0)
        with self.assertRaises(backoff.LaunchBackoffError):
            backoff.BackoffState(keys=(("files", "not-a-state"),))
        with self.assertRaises(backoff.LaunchBackoffError):
            backoff.BackoffState(keys=(("files", backoff.KeyState(attempts=[0.0])),))

    def test_module_never_reads_a_clock_or_launches_anything(self):
        source = (Path(__file__).resolve().parents[1] /
                  "canopy_features/reliability/app_launch_backoff.py").read_text(
                      encoding="utf-8")
        docstring = ast.get_docstring(ast.parse(source)) or ""
        code = source.replace(docstring, "")
        for token in ("QTimer", "time.sleep", "import time", "Thread(",
                      "threading", "asyncio", "subprocess", "import socket",
                      "while True", "Popen", "os.system", "monotonic",
                      "random"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
