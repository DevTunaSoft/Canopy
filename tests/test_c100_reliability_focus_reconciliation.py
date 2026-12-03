"""Offline unit tests for deterministic focus-selection recovery.

Every case is a pure transition over frozen data. No QML view, compositor, Qt
window, Linux Mint host or live desktop focus behaviour is exercised here.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_features.reliability import focus_reconciliation as fr


def step(state, transition):
    """Follow one transition and return ``(new_state, result)``."""
    return transition.state, transition.result


class FocusSelectionTests(unittest.TestCase):
    def test_initial_selection_focuses_the_first_window(self):
        state = fr.new_focus(["a", "b", "c"])
        self.assertEqual(state.windows, ("a", "b", "c"))
        self.assertEqual(state.focus, "a")
        self.assertEqual(len(state), 3)
        self.assertEqual(fr.new_focus().focus, None)

    def test_add_focuses_the_first_window_then_keeps_focus(self):
        state = fr.new_focus()
        state, first = step(state, fr.add(state, "a"))
        self.assertTrue(first.changed)
        self.assertEqual(first.reason, fr.FOCUSED_FIRST)
        self.assertEqual((first.previous, first.current), (None, "a"))
        state, later = step(state, fr.add(state, "b"))
        self.assertFalse(later.changed)
        self.assertEqual(later.reason, fr.ADDED)
        self.assertEqual(state.focus, "a")
        _, again = step(state, fr.add(state, "b"))
        self.assertEqual(again.reason, fr.ALREADY_PRESENT)

    def test_focus_window_selects_a_live_window(self):
        state = fr.new_focus(["a", "b"])
        state, result = step(state, fr.focus_window(state, "b"))
        self.assertEqual((result.previous, result.current), ("a", "b"))
        self.assertEqual(result.reason, fr.SELECTED)
        self.assertTrue(result.changed)
        self.assertEqual(state.focus, "b")
        _, same = step(state, fr.focus_window(state, "b"))
        self.assertEqual(same.reason, fr.UNCHANGED)
        self.assertFalse(same.changed)

    def test_focus_tracks_identity_not_a_positional_index(self):
        state = fr.new_focus(["a", "b", "c"])
        state, _ = step(state, fr.focus_window(state, "c"))
        state, result = step(state, fr.remove(state, "a"))
        self.assertEqual(result.reason, fr.REMOVED_UNFOCUSED)
        self.assertEqual(state.focus, "c")
        self.assertEqual(state.windows, ("b", "c"))
        # Focus cycles against the new order ("b", "c"), not the old index.
        _, moved = step(state, fr.next_window(state))
        self.assertEqual(moved.current, "b")

    def test_death_of_the_focused_window_recovers_to_next(self):
        state = fr.new_focus(["a", "b", "c"])
        state, _ = step(state, fr.focus_window(state, "b"))
        state, result = step(state, fr.remove(state, "b"))
        self.assertTrue(result.changed)
        self.assertEqual(result.reason, fr.RECOVERED_NEXT)
        self.assertEqual((result.previous, result.current), ("b", "c"))
        self.assertEqual(state.windows, ("a", "c"))
        self.assertEqual(state.focus, "c")

    def test_death_of_the_last_focused_window_recovers_to_previous(self):
        state = fr.new_focus(["a", "b", "c"])
        state, _ = step(state, fr.focus_window(state, "c"))
        state, result = step(state, fr.remove(state, "c"))
        self.assertEqual(result.reason, fr.RECOVERED_PREVIOUS)
        self.assertEqual(state.focus, "b")

    def test_death_of_an_unfocused_window_keeps_focus(self):
        state = fr.new_focus(["a", "b", "c"])
        state, _ = step(state, fr.focus_window(state, "b"))
        state, result = step(state, fr.remove(state, "a"))
        self.assertFalse(result.changed)
        self.assertEqual(result.reason, fr.REMOVED_UNFOCUSED)
        self.assertEqual(state.focus, "b")
        self.assertEqual(state.windows, ("b", "c"))

    def test_death_of_the_last_window_clears_focus(self):
        state = fr.new_focus(["only"])
        state, result = step(state, fr.remove(state, "only"))
        self.assertTrue(result.changed)
        self.assertEqual(result.reason, fr.FOCUS_LOST_EMPTY)
        self.assertIsNone(state.focus)
        self.assertEqual(len(state), 0)
        empty, cycled = step(state, fr.next_window(state))
        self.assertIsNone(cycled.current)
        self.assertFalse(cycled.changed)
        self.assertEqual(cycled.reason, fr.EMPTY)
        self.assertEqual(empty, state)

    def test_removing_an_unknown_window_is_a_noop(self):
        state = fr.new_focus(["a"])
        same, result = step(state, fr.remove(state, "missing"))
        self.assertFalse(result.changed)
        self.assertEqual(result.reason, fr.ALREADY_ABSENT)
        self.assertEqual(same, state)

    def test_repeated_shortcuts_wrap_deterministically(self):
        state = fr.new_focus(["a", "b", "c"])
        seen = [state.focus]
        for _ in range(6):
            state, result = step(state, fr.next_window(state))
            seen.append(result.current)
        self.assertEqual(seen, ["a", "b", "c", "a", "b", "c", "a"])
        seen = [state.focus]
        for _ in range(6):
            state, result = step(state, fr.previous_window(state))
            seen.append(result.current)
        self.assertEqual(seen, ["a", "c", "b", "a", "c", "b", "a"])

    def test_churn_keeps_focus_inside_the_window_set_and_bounded(self):
        state = fr.new_focus(list(range(8)))
        for index in range(60):
            if index % 3 == 0:
                state, _ = step(state, fr.next_window(state))
            elif index % 3 == 1 and len(state) > 1:
                state, _ = step(state, fr.previous_window(state))
            else:
                victim = state.windows[index % len(state.windows)]
                state, _ = step(state, fr.remove(state, victim))
                if len(state) == 0:
                    state, _ = step(state, fr.add(state, index))
            self.assertLessEqual(len(state), fr.DEFAULT_MAX_WINDOWS)
            self.assertIn(state.focus, state.windows)

    def test_transitions_do_not_mutate_their_input(self):
        state = fr.new_focus(["a", "b"])
        before = state
        fr.add(state, "c")
        fr.remove(state, "a")
        fr.next_window(state)
        fr.focus_window(state, "b")
        self.assertEqual(state, before)
        with self.assertRaises(FrozenInstanceError):
            state.current = "b"
        with self.assertRaises(FrozenInstanceError):
            fr.FocusResult("a", "b", fr.SELECTED, True).current = "c"


class FocusRefusalTests(unittest.TestCase):
    def test_capacity_bound_is_enforced(self):
        state = fr.new_focus(list(range(5)), max_windows=5)
        with self.assertRaisesRegex(fr.FocusError, "capacity"):
            fr.add(state, 5)
        for bad in (0, -1, True, 5.0, fr.DEFAULT_MAX_WINDOWS + 1):
            with self.subTest(max_windows=bad):
                with self.assertRaises(fr.FocusError):
                    fr.new_focus(max_windows=bad)

    def test_unknown_window_selection_is_refused(self):
        state = fr.new_focus(["a"])
        with self.assertRaisesRegex(fr.FocusError, "not present"):
            fr.focus_window(state, "missing")
        self.assertEqual(state.focus, "a")

    def test_invalid_window_identities_are_refused(self):
        state = fr.new_focus(["a"])
        for bad in (None, ["x"], 1.5, b"a", "x" * (fr.MAX_ID_BYTES + 1)):
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(fr.FocusError):
                    fr.add(state, bad)
                with self.assertRaises(fr.FocusError):
                    fr.remove(state, bad)
        self.assertEqual(state.windows, ("a",))

    def test_duplicate_ids_and_dangling_focus_are_refused(self):
        with self.assertRaisesRegex(fr.FocusError, "duplicate"):
            fr.new_focus(["a", "a"])
        with self.assertRaisesRegex(fr.FocusError, "current"):
            fr.WindowFocus(("a",), "b")
        with self.assertRaises(fr.FocusError):
            fr.WindowFocus(["a"], "a")

    def test_bad_delta_and_unknown_reason_are_refused(self):
        state = fr.new_focus(["a"])
        for delta in (0, True, 1.0, None):
            with self.subTest(delta=delta):
                with self.assertRaises(fr.FocusError):
                    fr.cycle(state, delta)
        with self.assertRaisesRegex(fr.FocusError, "reason"):
            fr.FocusResult("a", "b", "teleported", True)
        with self.assertRaises(fr.FocusError):
            fr.next_window({"windows": ("a",)})

    def test_module_has_no_clock_thread_or_qt_dependency(self):
        from pathlib import Path
        import ast
        source = (Path(__file__).resolve().parents[1] /
                  "canopy_features/reliability/focus_reconciliation.py").read_text()
        # Scan the executable module, not the prose that names what it avoids.
        docstring = ast.get_docstring(ast.parse(source)) or ""
        code = source.replace(docstring, "")
        for token in ("QTimer", "import time", "Thread(", "threading", "socket",
                      "subprocess", "random", "from PyQt", "from PySide"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
