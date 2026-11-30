"""Offline regression tests for active window to dock tile mapping."""
from __future__ import annotations

import dataclasses
import inspect
import unittest

from canopy_features.dock import dock_active_window_mapping as mapping


class ActiveWindowMappingTests(unittest.TestCase):
    def test_empty_state(self):
        state = mapping.empty_state()
        self.assertIsNone(mapping.map_focused_window(state))
        self.assertIsNone(mapping.focused_window_id(state))

    def test_register_owner_and_focus(self):
        state = mapping.empty_state()
        state = mapping.apply_event(state, mapping.WindowOwnerRegistered(0, 10, "nemo"))
        state = mapping.set_trusted_tiles(state, ("nemo",))
        state = mapping.apply_event(state, mapping.WindowFocusChanged(1, 10))
        self.assertEqual(mapping.map_focused_window(state), "nemo")

    def test_unknown_owner_returns_none(self):
        state = mapping.empty_state()
        state = mapping.set_trusted_tiles(state, ("nemo",))
        state = mapping.apply_event(state, mapping.WindowFocusChanged(0, 99))
        self.assertIsNone(mapping.map_focused_window(state))

    def test_untrusted_tile_returns_none(self):
        state = mapping.empty_state()
        state = mapping.apply_event(state, mapping.WindowOwnerRegistered(0, 10, "mail"))
        state = mapping.set_trusted_tiles(state, ("nemo",))
        state = mapping.apply_event(state, mapping.WindowFocusChanged(1, 10))
        self.assertIsNone(mapping.map_focused_window(state))

    def test_focus_race_ignored(self):
        state = mapping.empty_state()
        state = mapping.apply_event(state, mapping.WindowOwnerRegistered(0, 10, "nemo"))
        state = mapping.set_trusted_tiles(state, ("nemo",))
        state = mapping.apply_event(state, mapping.WindowFocusChanged(5, 10))
        earlier = mapping.apply_event(state, mapping.WindowFocusChanged(3, 99))
        self.assertEqual(earlier, state)

    def test_closed_window_clears_focus(self):
        state = mapping.empty_state()
        state = mapping.apply_event(state, mapping.WindowOwnerRegistered(0, 10, "nemo"))
        state = mapping.set_trusted_tiles(state, ("nemo",))
        state = mapping.apply_event(state, mapping.WindowFocusChanged(1, 10))
        state = mapping.apply_event(state, mapping.WindowClosed(2, 10))
        self.assertIsNone(mapping.map_focused_window(state))

    def test_functional_helper(self):
        self.assertEqual(mapping.map_window_to_tile(10, ((10, "nemo"),), ("nemo",)), "nemo")
        self.assertIsNone(mapping.map_window_to_tile(10, ((10, "mail"),), ("nemo",)))

    def test_immutable(self):
        state = mapping.empty_state()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            state.sequence = 5

    def test_purity_imports(self):
        source = inspect.getsource(mapping)
        imports = [line.strip() for line in source.splitlines()
                   if line.startswith(("import ", "from "))]
        self.assertEqual(imports, [
            "from __future__ import annotations",
            "from dataclasses import dataclass",
        ])


if __name__ == "__main__":
    unittest.main()