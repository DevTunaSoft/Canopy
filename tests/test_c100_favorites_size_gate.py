"""Contract tests for the launcher favorites read path and its size gate.

The defect these tests pin (issue #1037, audit commit 065b7084): the store
refused a favorites document when ``st_size`` was larger than
``MAX_STATE_BYTES``, returning the same empty tuple it returns for "the user
has no favorites". The panel then rendered as empty and the next mutation
persisted that empty list, deleting favorites that were present and valid.

The read now decides on the bytes returned (``readBounded`` shape in
``prototype/classic/main.cpp``), a failed read is reported through
``load_state``/``load_reason`` instead of masquerading as empty state, and a
mutation refuses to overwrite a document the store could not read.

Offline only: no Qt runtime, no desktop session, no network, no VM.
"""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from canopy_features.launcher import launcher_favorites as favorites

CANONICAL_EMPTY = b'{"favorites":[],"version":1}'
CANONICAL_TWO = b'{"favorites":["a.desktop","b.desktop"],"version":1}'


class _Stat:
    """Stand-in for ``os.stat_result`` with a caller-chosen size."""

    def __init__(self, size, mode=0o100644):
        self.st_size = size
        self.st_mode = mode


class _StoreCase(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.path = Path(self._temporary.name) / "config" / "favorites.json"

    def write(self, payload):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(payload)

    def overwrite_metadata(self, size):
        """Report ``size`` from every stat call inside the module's loader."""
        fake = mock.Mock(return_value=_Stat(size))
        return mock.patch.multiple(favorites.os, stat=fake, fstat=fake)


class ReadDecidesOnBytesTests(_StoreCase):
    def test_overstated_st_size_with_small_valid_content_loads(self):
        """#995 shape: metadata says huge, the document is small and valid."""
        self.write(CANONICAL_TWO)
        with self.overwrite_metadata(favorites.MAX_STATE_BYTES * 16):
            store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ("a.desktop", "b.desktop"))
        self.assertEqual(store.load_state, favorites.LOAD_OK)
        self.assertIsNone(store.load_reason)
        self.assertTrue(store.is_readable)

    def test_overstated_st_size_keeps_favorites_visible(self):
        self.write(CANONICAL_TWO)
        with self.overwrite_metadata(favorites.MAX_STATE_BYTES + 4096):
            store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.visible({"a.desktop", "b.desktop"}),
                         ("a.desktop", "b.desktop"))
        self.assertEqual(len(store), 2)

    def test_overstated_st_size_still_allows_a_save(self):
        self.write(CANONICAL_TWO)
        with self.overwrite_metadata(favorites.MAX_STATE_BYTES * 4):
            store = favorites.FavoritesStore(self.path)
        self.assertTrue(store.add("c.desktop"))
        self.assertEqual(favorites.FavoritesStore(self.path).ids(),
                         ("a.desktop", "b.desktop", "c.desktop"))

    def test_genuinely_oversized_document_refuses(self):
        payload = CANONICAL_TWO + b" " * favorites.MAX_STATE_BYTES
        self.assertGreater(len(payload), favorites.MAX_STATE_BYTES)
        self.write(payload)
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ())
        self.assertEqual(store.load_state, favorites.LOAD_INVALID)
        self.assertEqual(store.load_reason, favorites.REASON_TOO_LARGE)

    def test_document_of_exactly_the_bound_is_accepted(self):
        payload = CANONICAL_TWO + b" " * (
            favorites.MAX_STATE_BYTES - len(CANONICAL_TWO))
        self.assertEqual(len(payload), favorites.MAX_STATE_BYTES)
        self.write(payload)
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ("a.desktop", "b.desktop"))
        self.assertEqual(store.load_state, favorites.LOAD_OK)

    def test_document_of_one_byte_over_the_bound_refuses(self):
        payload = CANONICAL_TWO + b" " * (
            favorites.MAX_STATE_BYTES - len(CANONICAL_TWO) + 1)
        self.assertEqual(len(payload), favorites.MAX_STATE_BYTES + 1)
        self.write(payload)
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ())
        self.assertEqual(store.load_reason, favorites.REASON_TOO_LARGE)

    def test_oversized_is_distinguishable_from_an_empty_document(self):
        self.write(CANONICAL_EMPTY)
        empty = favorites.FavoritesStore(self.path)
        self.write(b"x" * (favorites.MAX_STATE_BYTES + 1))
        oversized = favorites.FavoritesStore(self.path)
        self.assertEqual(empty.ids(), oversized.ids())
        self.assertNotEqual(empty.load_state, oversized.load_state)

    def test_source_never_consults_st_size(self):
        source = Path(favorites.__file__).read_text(encoding="utf-8")
        self.assertNotIn(".st_size", source)

    def test_source_bounds_the_read_with_limit_plus_one(self):
        source = Path(favorites.__file__).read_text(encoding="utf-8")
        self.assertIn("read(MAX_STATE_BYTES + 1)", source)


class UnreadableStateTests(_StoreCase):
    def test_permission_denied_reports_unreadable_not_empty(self):
        self.write(CANONICAL_TWO)
        with mock.patch.object(favorites, "open", create=True,
                               side_effect=PermissionError(13, "denied")):
            store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ())
        self.assertEqual(store.load_state, favorites.LOAD_UNREADABLE)
        self.assertEqual(store.load_reason, favorites.REASON_UNREADABLE)
        self.assertFalse(store.is_readable)

    def test_directory_at_state_path_reports_unreadable(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.mkdir()
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ())
        self.assertEqual(store.load_state, favorites.LOAD_UNREADABLE)
        self.assertFalse(store.is_readable)

    def test_absent_file_is_ok_with_absent_reason(self):
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ())
        self.assertEqual(store.load_state, favorites.LOAD_OK)
        self.assertEqual(store.load_reason, favorites.REASON_ABSENT)
        self.assertTrue(store.is_readable)

    def test_empty_document_is_ok_without_a_reason(self):
        self.write(CANONICAL_EMPTY)
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ())
        self.assertEqual(store.load_state, favorites.LOAD_OK)
        self.assertIsNone(store.load_reason)

    def test_empty_and_unreadable_load_states_differ(self):
        self.write(CANONICAL_EMPTY)
        empty = favorites.FavoritesStore(self.path)
        self.path.unlink()
        self.path.mkdir()
        unreadable = favorites.FavoritesStore(self.path)
        self.assertEqual(empty.ids(), unreadable.ids())
        self.assertNotEqual(empty.load_state, unreadable.load_state)

    def test_corrupt_document_is_invalid_not_unreadable(self):
        self.write(b"not json")
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.load_state, favorites.LOAD_INVALID)
        self.assertEqual(store.load_reason, favorites.REASON_MALFORMED)
        self.assertTrue(store.is_readable)

    def test_zero_byte_document_is_invalid_not_clean_empty(self):
        self.write(b"")
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.ids(), ())
        self.assertEqual(store.load_state, favorites.LOAD_INVALID)

    def test_unreadable_store_recovers_when_the_document_becomes_readable(self):
        self.write(CANONICAL_TWO)
        with mock.patch.object(favorites, "open", create=True,
                               side_effect=PermissionError(13, "denied")):
            store = favorites.FavoritesStore(self.path)
        self.assertFalse(store.is_readable)
        repaired = favorites.FavoritesStore(self.path)
        self.assertEqual(repaired.ids(), ("a.desktop", "b.desktop"))
        self.assertEqual(repaired.load_state, favorites.LOAD_OK)


class SaveRefusesUnreadDocumentTests(_StoreCase):
    def unreadable_store(self, payload=CANONICAL_TWO):
        self.write(payload)
        with mock.patch.object(favorites, "open", create=True,
                               side_effect=PermissionError(13, "denied")):
            return favorites.FavoritesStore(self.path)

    def test_add_after_unreadable_load_refuses(self):
        store = self.unreadable_store()
        with self.assertRaises(favorites.FavoritesError):
            store.add("c.desktop")

    def test_remove_after_unreadable_load_refuses(self):
        store = self.unreadable_store()
        with self.assertRaises(favorites.FavoritesError):
            store.remove("a.desktop")

    def test_prune_after_unreadable_load_refuses(self):
        store = self.unreadable_store()
        with self.assertRaises(favorites.FavoritesError):
            store.prune(set())

    def test_refusal_message_names_the_reason(self):
        store = self.unreadable_store()
        with self.assertRaises(favorites.FavoritesError) as caught:
            store.add("c.desktop")
        message = str(caught.exception)
        self.assertIn(favorites.REASON_UNREADABLE, message)
        self.assertIn("refusing to overwrite", message)

    def test_refused_save_leaves_the_document_byte_identical(self):
        store = self.unreadable_store()
        before = self.path.read_bytes()
        for mutation in (lambda: store.add("c.desktop"),
                         lambda: store.remove("a.desktop"),
                         lambda: store.prune(set())):
            with self.assertRaises(favorites.FavoritesError):
                mutation()
        self.assertTrue(self.path.is_file())
        self.assertEqual(self.path.read_bytes(), before)

    def test_refused_save_keeps_no_temporary_files(self):
        store = self.unreadable_store()
        with self.assertRaises(favorites.FavoritesError):
            store.add("c.desktop")
        leftovers = [item.name for item in self.path.parent.iterdir()
                     if item.name.startswith(".favorites-")]
        self.assertEqual(leftovers, [])

    def test_refused_save_does_not_mutate_in_memory_state(self):
        store = self.unreadable_store()
        with self.assertRaises(favorites.FavoritesError):
            store.add("c.desktop")
        self.assertEqual(store.ids(), ())

    def test_absent_state_path_still_saves_normally(self):
        store = favorites.FavoritesStore(self.path)
        self.assertTrue(store.add("a.desktop"))
        self.assertEqual(self.path.read_bytes(),
                         b'{"favorites":["a.desktop"],"version":1}')


class FormatPreservationTests(_StoreCase):
    def test_empty_document_saves(self):
        store = favorites.FavoritesStore(self.path)
        self.assertTrue(store.add("a.desktop"))
        self.assertTrue(store.remove("a.desktop"))
        self.assertEqual(self.path.read_bytes(), CANONICAL_EMPTY)

    def test_empty_document_round_trips_byte_identically(self):
        self.write(CANONICAL_EMPTY)
        store = favorites.FavoritesStore(self.path)
        self.assertTrue(store.add("tmp.desktop"))
        self.assertTrue(store.remove("tmp.desktop"))
        self.assertEqual(self.path.read_bytes(), CANONICAL_EMPTY)
        self.assertEqual(favorites.FavoritesStore(self.path).load_state,
                         favorites.LOAD_OK)

    def test_document_round_trips_byte_identically(self):
        self.write(CANONICAL_TWO)
        store = favorites.FavoritesStore(self.path)
        self.assertTrue(store.add("tmp.desktop"))
        self.assertTrue(store.remove("tmp.desktop"))
        self.assertEqual(self.path.read_bytes(), CANONICAL_TWO)

    def test_saved_layout_is_unchanged(self):
        store = favorites.FavoritesStore(self.path)
        store.add("a.desktop")
        store.add("b.desktop")
        self.assertEqual(
            self.path.read_bytes(),
            b'{"favorites":["a.desktop","b.desktop"],"version":1}')

    def test_unreadable_refusal_is_not_a_format_change(self):
        """A store that can read the same bytes writes them back unchanged."""
        self.write(CANONICAL_TWO)
        store = favorites.FavoritesStore(self.path)
        self.assertEqual(store.load_state, favorites.LOAD_OK)
        store.add("c.desktop")
        store.remove("c.desktop")
        self.assertNotIn(b"st_size", self.path.read_bytes())
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),
                         {"version": 1,
                          "favorites": ["a.desktop", "b.desktop"]})


if __name__ == "__main__":
    unittest.main()
