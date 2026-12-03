"""Offline tests for the pure dock autohide state machine."""
from dataclasses import FrozenInstanceError
import inspect
import unittest

from canopy_features.dock import autohide_state as autohide


class AutohideStateTests(unittest.TestCase):
    def test_initial_state_is_visible_with_autohide_off(self):
        state = autohide.initial_state()
        self.assertFalse(state.autohide_enabled)
        self.assertTrue(state.visible)
        self.assertEqual(state.reason, "initial")

    def test_enabling_autohide_without_focus_hides(self):
        state = autohide.transition(
            autohide.initial_state(), autohide.AutohideToggled(enabled=True))
        self.assertTrue(state.autohide_enabled)
        self.assertFalse(state.visible)

    def test_focus_shows_and_focus_loss_hides(self):
        state = autohide.transition(
            autohide.initial_state(), autohide.AutohideToggled(enabled=True))
        state = autohide.transition(state, autohide.FocusGained())
        self.assertTrue(state.visible)
        state = autohide.transition(state, autohide.FocusLost())
        self.assertFalse(state.visible)

    def test_modal_hides_and_closing_restores_prior_focus(self):
        state = autohide.transition(
            autohide.initial_state(), autohide.AutohideToggled(enabled=True))
        state = autohide.transition(state, autohide.FocusGained())
        state = autohide.transition(state, autohide.ModalOpened())
        self.assertFalse(state.visible)
        state = autohide.transition(state, autohide.ModalClosed())
        self.assertTrue(state.visible)

    def test_edge_entering_shows_even_without_focus(self):
        state = autohide.transition(
            autohide.initial_state(), autohide.AutohideToggled(enabled=True))
        state = autohide.transition(state, autohide.EdgeEntered())
        self.assertTrue(state.visible)
        state = autohide.transition(state, autohide.EdgeLeft())
        self.assertFalse(state.visible)

    def test_disabled_autohide_is_always_visible(self):
        state = autohide.initial_state()
        for event in (autohide.FocusLost(), autohide.ModalOpened(),
                      autohide.EdgeLeft()):
            with self.subTest(event=type(event).__name__):
                state = autohide.transition(state, event)
                self.assertTrue(state.visible)

    def test_event_batches_apply_in_order(self):
        state = autohide.apply_events(autohide.initial_state(), (
            autohide.AutohideToggled(enabled=True),
            autohide.FocusGained(),
            autohide.FocusLost(),
        ))
        self.assertFalse(state.visible)
        self.assertEqual(state.reason, "focus-lost")

    def test_unknown_event_is_refused(self):
        with self.assertRaises(autohide.AutohideError):
            autohide.transition(autohide.initial_state(), object())
        with self.assertRaises(autohide.AutohideError):
            autohide.transition(autohide.initial_state(), "focus")

    def test_invalid_states_and_batches_are_refused(self):
        with self.assertRaises(autohide.AutohideError):
            autohide.transition(object(), autohide.FocusGained())
        with self.assertRaises(autohide.AutohideError):
            autohide.apply_events(autohide.initial_state(), "events")
        with self.assertRaises(autohide.AutohideError):
            autohide.apply_events(
                autohide.initial_state(),
                (autohide.FocusGained(),) * (autohide.MAX_EVENTS + 1))

    def test_contradictory_state_is_refused(self):
        with self.assertRaises(autohide.AutohideError):
            autohide.AutohideState(autohide_enabled=True, visible=True)
        with self.assertRaises(autohide.AutohideError):
            autohide.AutohideState(reason="")

    def test_non_bool_toggle_is_refused(self):
        for value in (1, 0, "true", None):
            with self.subTest(value=repr(value)):
                with self.assertRaises(autohide.AutohideError):
                    autohide.AutohideToggled(enabled=value)

    def test_state_is_immutable(self):
        state = autohide.initial_state()
        with self.assertRaises(FrozenInstanceError):
            state.visible = False

    def test_source_imports_only_the_dataclass_helper(self):
        source = inspect.getsource(autohide)
        imports = [line.strip() for line in source.splitlines()
                   if line.startswith(("import ", "from "))]
        self.assertEqual(imports, [
            "from __future__ import annotations",
            "from dataclasses import dataclass",
        ])


if __name__ == "__main__":
    unittest.main()
