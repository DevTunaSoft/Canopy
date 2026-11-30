"""Offline regression tests for dock autohide state machine."""
from __future__ import annotations

import dataclasses
import inspect
import unittest

from canopy_features.dock import dock_autohide_state as autohide


class AutohideStateTests(unittest.TestCase):
    def test_initial_state(self):
        state = autohide.empty()
        self.assertFalse(state.autohide_enabled)
        self.assertTrue(state.visible)

    def test_enable_autohide_without_focus_hides(self):
        state = autohide.empty()
        state = autohide.apply_event(state, autohide.AutohideToggled(enabled=True))
        self.assertTrue(state.autohide_enabled)
        self.assertFalse(state.visible)

    def test_focus_shows_when_enabled(self):
        state = autohide.empty()
        state = autohide.apply_event(state, autohide.AutohideToggled(enabled=True))
        state = autohide.apply_event(state, autohide.FocusGained())
        self.assertTrue(state.visible)

    def test_focus_loss_hides(self):
        state = autohide.empty()
        state = autohide.apply_event(state, autohide.AutohideToggled(enabled=True))
        state = autohide.apply_event(state, autohide.FocusGained())
        state = autohide.apply_event(state, autohide.FocusLost())
        self.assertFalse(state.visible)

    def test_modal_hides_dock(self):
        state = autohide.empty()
        state = autohide.apply_event(state, autohide.AutohideToggled(enabled=True))
        state = autohide.apply_event(state, autohide.FocusGained())
        state = autohide.apply_event(state, autohide.ModalOpened())
        self.assertFalse(state.visible)
        state = autohide.apply_event(state, autohide.ModalClosed())
        self.assertTrue(state.visible)

    def test_edge_shows_dock(self):
        state = autohide.empty()
        state = autohide.apply_event(state, autohide.AutohideToggled(enabled=True))
        state = autohide.apply_event(state, autohide.EdgeEntered())
        self.assertTrue(state.visible)
        state = autohide.apply_event(state, autohide.EdgeLeft())
        self.assertFalse(state.visible)

    def test_disabled_autohide_always_visible(self):
        state = autohide.empty()
        state = autohide.apply_event(state, autohide.FocusLost())
        self.assertTrue(state.visible)

    def test_events_batch(self):
        state = autohide.empty()
        state = autohide.apply_events(state, [
            autohide.AutohideToggled(enabled=True),
            autohide.FocusGained(),
            autohide.FocusLost(),
        ])
        self.assertFalse(state.visible)

    def test_immutable(self):
        state = autohide.empty()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            state.visible = False

    def test_invalid_event_rejected(self):
        state = autohide.empty()
        with self.assertRaises(ValueError):
            autohide.apply_event(state, object())

    def test_purity_imports(self):
        source = inspect.getsource(autohide)
        imports = [line.strip() for line in source.splitlines()
                   if line.startswith(("import ", "from "))]
        self.assertEqual(imports, [
            "from __future__ import annotations",
            "from dataclasses import dataclass",
        ])


if __name__ == "__main__":
    unittest.main()