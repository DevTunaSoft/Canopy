"""Offline unit tests for focused-window to dock-tile mapping.

No compositor, X11 connection or live focus is observed; every case is a pure
transition over frozen data.
"""
from dataclasses import FrozenInstanceError
import unittest

from canopy_features.dock import active_window_mapping as dock


def focus(window_id=11, owner="firefox.desktop", sequence=1):
    return dock.FocusEvent(window_id, owner, sequence)


class AllowlistTests(unittest.TestCase):
    def test_default_allowlist_only_targets_trusted_tiles(self):
        for owner, tile in dock.DEFAULT_OWNER_TILES:
            self.assertIn(tile, dock.TRUSTED_TILES)
            self.assertTrue(owner)

    def test_allowlist_refuses_an_untrusted_tile(self):
        with self.assertRaises(dock.MappingError):
            dock.OwnerAllowlist((("evil.desktop", "Evil"),))

    def test_allowlist_refuses_oversized_or_duplicate_entries(self):
        entries = tuple(("app%d.desktop" % index, "Files")
                        for index in range(dock.MAX_OWNER_ENTRIES + 1))
        with self.assertRaises(dock.MappingError):
            dock.OwnerAllowlist(entries)
        with self.assertRaises(dock.MappingError):
            dock.OwnerAllowlist((("a.desktop", "Files"), ("a.desktop", "Mail")))

    def test_allowlist_entries_are_immutable(self):
        allowlist = dock.OwnerAllowlist()
        with self.assertRaises(FrozenInstanceError):
            allowlist.entries = ()


class FocusTransitionTests(unittest.TestCase):
    def test_trusted_owner_maps_to_its_tile(self):
        state, result = dock.apply_focus(dock.FocusState(), focus())
        self.assertEqual(result.status, dock.MAPPED)
        self.assertEqual(state.tile, "Browser")
        self.assertEqual(state.window_id, 11)
        self.assertTrue(result.active)

    def test_unknown_owner_fails_closed_to_no_tile(self):
        state, result = dock.apply_focus(
            dock.FocusState(), focus(owner="org.gnome.Evolution.desktop"))
        self.assertEqual(result.status, dock.UNKNOWN_OWNER)
        self.assertIsNone(state.tile)
        self.assertFalse(result.active)
        self.assertEqual(state.window_id, 11)

    def test_stale_event_cannot_override_newer_focus(self):
        state, _ = dock.apply_focus(dock.FocusState(), focus(sequence=5))
        stale, result = dock.apply_focus(
            state, focus(window_id=12, owner="nemo.desktop", sequence=4))
        self.assertEqual(result.status, dock.STALE_EVENT)
        self.assertEqual(stale, state)
        self.assertEqual(stale.tile, "Browser")

    def test_equal_sequence_is_last_writer_wins(self):
        state, _ = dock.apply_focus(dock.FocusState(), focus(sequence=5))
        state, result = dock.apply_focus(
            state, focus(window_id=12, owner="nemo.desktop", sequence=5))
        self.assertEqual(result.status, dock.MAPPED)
        self.assertEqual(state.tile, "Files")

    def test_closing_the_focused_window_clears_focus(self):
        state, _ = dock.apply_focus(dock.FocusState(), focus(sequence=2))
        state, result = dock.close_window(state, 11, 3)
        self.assertEqual(result.status, dock.WINDOW_CLOSED)
        self.assertIsNone(state.window_id)
        self.assertIsNone(state.tile)

    def test_closing_another_window_is_ignored(self):
        state, _ = dock.apply_focus(dock.FocusState(), focus(sequence=2))
        same, result = dock.close_window(state, 99, 3)
        self.assertEqual(result.status, dock.IGNORED)
        self.assertEqual(same, state)

    def test_stale_close_is_ignored(self):
        state, _ = dock.apply_focus(dock.FocusState(), focus(sequence=6))
        same, result = dock.close_window(state, 11, 5)
        self.assertEqual(result.status, dock.STALE_EVENT)
        self.assertEqual(same, state)

    def test_clear_focus_keeps_the_sequence(self):
        state, _ = dock.apply_focus(dock.FocusState(), focus(sequence=4))
        cleared = dock.clear_focus(state)
        self.assertIsNone(cleared.tile)
        self.assertEqual(cleared.sequence, 4)


class PayloadTests(unittest.TestCase):
    def test_host_payload_maps_and_closes(self):
        state, result = dock.from_host_payload(
            dock.FocusState(),
            {"window_id": 5, "owner": "nemo.desktop", "sequence": 1})
        self.assertEqual(result.status, dock.MAPPED)
        state, result = dock.from_host_payload(
            state, {"window_id": 5, "sequence": 2, "state": "closed"})
        self.assertEqual(result.status, dock.WINDOW_CLOSED)

    def test_unknown_state_name_is_an_explicit_noop(self):
        state, _ = dock.apply_focus(dock.FocusState(), focus())
        same, result = dock.from_host_payload(
            state, {"window_id": 5, "sequence": 9, "state": "minimized"})
        self.assertEqual(result.status, dock.IGNORED)
        self.assertEqual(same, state)

    def test_payload_refuses_a_missing_owner(self):
        with self.assertRaises(dock.MappingError):
            dock.from_host_payload(dock.FocusState(),
                                   {"window_id": 5, "sequence": 1})

    def test_payload_refuses_a_non_mapping(self):
        for payload in (None, "window", 7, ("window_id", 5)):
            with self.assertRaises(dock.MappingError):
                dock.from_host_payload(dock.FocusState(), payload)


class ValidationTests(unittest.TestCase):
    def test_invalid_window_ids_and_sequences_are_refused(self):
        for window_id in (0, -1, True, "5", dock.MAX_WINDOW_ID + 1):
            with self.assertRaises(dock.MappingError):
                focus(window_id=window_id)
        for sequence in (-1, True, "1", dock.MAX_SEQUENCE + 1):
            with self.assertRaises(dock.MappingError):
                focus(sequence=sequence)

    def test_state_refuses_an_untrusted_tile(self):
        with self.assertRaises(dock.MappingError):
            dock.FocusState(1, "Evil", 1)

    def test_transitions_refuse_foreign_objects(self):
        with self.assertRaises(dock.MappingError):
            dock.apply_focus("state", focus())
        with self.assertRaises(dock.MappingError):
            dock.apply_focus(dock.FocusState(), {"window_id": 1})
        with self.assertRaises(dock.MappingError):
            dock.apply_focus(dock.FocusState(), focus(), {"a": "Files"})


if __name__ == "__main__":
    unittest.main()
