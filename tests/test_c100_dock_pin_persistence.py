"""Targeted regression tests for durable Classic dock pin order (PE-004).

Offline source-contract tests only: no Qt, no VM, no full suite, no visual
assets. Every case runs in its own temporary directory. A fresh
``DockPinStore`` over the same path models an application restart and proves
that pinned order survives it; the strict module functions prove that a stale
or untrusted document is refused without changing a byte.
"""
from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock

from canopy_features.dock import dock_pinned_items as pins
from canopy_features.dock import dock_pin_persistence as persistence
from tests.subtest_tables_support import assert_rows


class PinPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="canopy-pe004-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = persistence.state_path_for_user(self.root, "alice")
        self.store = persistence.DockPinStore(self.path, root=self.root)

    # -- helpers ---------------------------------------------------------

    def _reopen(self, path=None, root=None):
        return persistence.DockPinStore(path or self.path, root=root or self.root)

    def _case_root(self, name):
        root = self.root / name
        root.mkdir()
        return root

    def _put(self, raw, path=None):
        path = path or self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return raw

    def _write(self, items, expected=0, known_ids=None, path=None, root=None):
        return persistence.write_order(
            path or self.path,
            items,
            root=root or self.root,
            expected_revision=expected,
            known_ids=known_ids,
        )

    def _refusal(self, code, call):
        with self.assertRaises(persistence.DockPinStateError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def _assert_untouched(self, raw, path=None):
        self.assertEqual((path or self.path).read_bytes(), raw)

    def _assert_no_temporaries(self):
        self.assertEqual(list(self.root.rglob(".canopy-dock-pins-*")), [])

    # -- first write and round trip -------------------------------------

    def test_first_write_creates_canonical_versioned_document(self):
        order = self._write(["nemo", "terminal"])
        assert_rows(self, (
            ('order.version', self.assertEqual, lambda: order.version, lambda: persistence.FORMAT_VERSION),
            ('order.revision', self.assertEqual, lambda: order.revision, lambda: 1),
            ('order.items', self.assertEqual, lambda: order.items, lambda: ('nemo', 'terminal')),
            ('self.path.read_bytes()', self.assertEqual, lambda: self.path.read_bytes(), lambda: b'{"items":["nemo","terminal"],"revision":1,"version":1}'),
            ('persistence.inspect_state(self.path, root=s...', self.assertEqual, lambda: persistence.inspect_state(self.path, root=self.root).status, lambda: persistence.STATUS_OK),
        ))

    def test_round_trip_through_a_fresh_store_preserves_order_and_revision(self):
        self._write(["nemo", "terminal", "files"])
        restarted = self._reopen()
        self.assertEqual(restarted.snapshot(), ("nemo", "terminal", "files"))
        self.assertEqual(restarted.revision, 1)
        self.assertEqual(restarted.status, persistence.STATUS_OK)
        restarted.move("files", 0)
        self.assertEqual(self._reopen().snapshot(), ("files", "nemo", "terminal"))
        self.assertEqual(self._reopen().revision, 2)

    def test_empty_order_is_valid_and_round_trips(self):
        order = self._write([])
        assert_rows(self, (
            ('order.items', self.assertEqual, lambda: order.items, lambda: ()),
            ('self._reopen().snapshot()', self.assertEqual, lambda: self._reopen().snapshot(), lambda: ()),
            ('self._reopen().status', self.assertEqual, lambda: self._reopen().status, lambda: persistence.STATUS_OK),
            ('self._reopen().revision', self.assertEqual, lambda: self._reopen().revision, lambda: 1),
        ))

    def test_unversioned_document_is_read_as_version_one(self):
        raw = self._put(b'{"items":["nemo","terminal"]}')
        order = persistence.read_order(self.path, root=self.root)
        self.assertEqual(order.version, 1)
        self.assertEqual(order.revision, 0)
        self.assertEqual(order.items, ("nemo", "terminal"))
        self._assert_untouched(raw)
        upgraded = self._write(["nemo", "terminal"], expected=order.revision)
        self.assertEqual(upgraded.revision, 1)
        document = json.loads(self.path.read_bytes())
        self.assertEqual(document, {
            "version": 1, "revision": 1, "items": ["nemo", "terminal"]})

    def test_revision_increments_monotonically_across_restarts(self):
        for expected in range(6):
            order = self._write(["nemo"], expected=expected)
            self.assertEqual(order.revision, expected + 1)
        self.assertEqual(self._reopen().revision, 6)
        self.assertEqual(self._write(["nemo"], expected=6).revision, 7)

    # -- versions --------------------------------------------------------

    def test_future_version_is_preserved_and_reported_never_rewritten(self):
        raw = self._put(b'{"version":2,"items":["nemo","browser"]}')
        error = self._refusal(
            persistence.FUTURE_VERSION,
            lambda: persistence.read_order(self.path, root=self.root))
        self.assertEqual(error.version, 2)
        report = persistence.inspect_state(self.path, root=self.root)
        assert_rows(self, (
            ('report.status', self.assertEqual, lambda: report.status, lambda: persistence.STATUS_FUTURE),
            ('report.code', self.assertEqual, lambda: report.code, lambda: persistence.FUTURE_VERSION),
            ('report.version', self.assertEqual, lambda: report.version, lambda: 2),
            ('report.order.items', self.assertEqual, lambda: report.order.items, lambda: ()),
        ))
        self._refusal(
            persistence.FUTURE_VERSION,
            lambda: self._write(["terminal"], expected=0))
        self._assert_untouched(raw)
        # The lenient store reports the future version and refuses to rewrite.
        store = self._reopen()
        self.assertEqual(store.status, persistence.STATUS_FUTURE)
        self.assertEqual(store.document_version, 2)
        self.assertEqual(store.snapshot(), ())
        self._refusal(persistence.FUTURE_VERSION, lambda: store.pin("terminal"))
        self._assert_untouched(raw)

    def test_unversioned_future_gap_is_not_a_corrupt_document(self):
        raw = self._put(b'{"version":3}')
        self._refusal(
            persistence.FUTURE_VERSION,
            lambda: persistence.read_order(self.path, root=self.root))
        self._assert_untouched(raw)

    # -- order validation ------------------------------------------------

    def test_non_list_order_is_refused(self):
        for raw in (b'{"version":1,"items":"nemo"}',
                    b'{"version":1,"items":{"first":"nemo"}}',
                    b'{"version":1,"items":7}'):
            with self.subTest(raw=raw):
                case = self._case_root("not-list-" + str(len(raw)))
                path = case / "dock_pins.json"
                self._put(raw, path)
                self._refusal(
                    persistence.ORDER_NOT_LIST,
                    lambda: persistence.read_order(path, root=case))
                self._assert_untouched(raw, path)
        self._refusal(
            persistence.ORDER_NOT_LIST,
            lambda: self._write("nemo"))
        self.assertFalse(self.path.exists())

    def test_duplicate_pin_id_is_refused(self):
        self._refusal(
            persistence.DUPLICATE_PIN_ID,
            lambda: self._write(["nemo", "terminal", "nemo"]))
        self.assertFalse(self.path.exists())
        raw = self._put(b'{"version":1,"items":["nemo","terminal","nemo"]}')
        self._refusal(
            persistence.DUPLICATE_PIN_ID,
            lambda: persistence.read_order(self.path, root=self.root))
        self._assert_untouched(raw)
        report = persistence.inspect_state(self.path, root=self.root)
        self.assertEqual(report.status, persistence.STATUS_CORRUPT)
        self.assertEqual(report.code, persistence.DUPLICATE_PIN_ID)

    def test_unknown_pin_id_is_refused_when_known_ids_are_supplied(self):
        raw = self._put(b'{"version":1,"items":["nemo","zombie"]}')
        known = ("nemo", "terminal")
        self.assertEqual(
            persistence.read_order(self.path, root=self.root).items,
            ("nemo", "zombie"))
        self._refusal(
            persistence.UNKNOWN_PIN_ID,
            lambda: persistence.read_order(
                self.path, root=self.root, known_ids=known))
        self._assert_untouched(raw)
        self._refusal(
            persistence.UNKNOWN_PIN_ID,
            lambda: self._write(["nemo", "zombie"], expected=0, known_ids=known))
        self._assert_untouched(raw)
        # A caller that does not know the catalogue may keep unknown ids.
        order = self._write(["nemo", "zombie"], expected=0)
        self.assertEqual(order.items, ("nemo", "zombie"))

    def test_pin_count_bound_is_enforced_on_read_and_write(self):
        too_many = ["pin-%03d" % index for index in range(pins.MAX_PINS + 1)]
        case = self._case_root("count-write")
        self._refusal(
            persistence.ORDER_TOO_LONG,
            lambda: self._write(too_many, root=case,
                                path=case / "dock_pins.json"))
        self.assertFalse((case / "dock_pins.json").exists())
        read_case = self._case_root("count-read")
        path = read_case / "dock_pins.json"
        raw = self._put(json.dumps({
            "version": 1, "revision": 0, "items": too_many}).encode("utf-8"),
            path)
        self._refusal(
            persistence.ORDER_TOO_LONG,
            lambda: persistence.read_order(path, root=read_case))
        self._assert_untouched(raw, path)
        exact = ["pin-%03d" % index for index in range(pins.MAX_PINS)]
        ok_case = self._case_root("count-exact")
        self.assertEqual(
            self._write(exact, root=ok_case,
                        path=ok_case / "dock_pins.json").revision, 1)

    def test_identifier_length_bound_is_enforced_on_read_and_write(self):
        longest = "x" * pins.MAX_ID_LENGTH
        too_long = "x" * (pins.MAX_ID_LENGTH + 1)
        write_case = self._case_root("length-write")
        self._refusal(
            persistence.PIN_ID_TOO_LONG,
            lambda: self._write([too_long], root=write_case,
                                path=write_case / "dock_pins.json"))
        read_case = self._case_root("length-read")
        path = read_case / "dock_pins.json"
        raw = self._put(json.dumps({
            "version": 1, "items": [too_long]}).encode("utf-8"), path)
        self._refusal(
            persistence.PIN_ID_TOO_LONG,
            lambda: persistence.read_order(path, root=read_case))
        self._assert_untouched(raw, path)
        ok_case = self._case_root("length-exact")
        self.assertEqual(
            self._write([longest], root=ok_case,
                        path=ok_case / "dock_pins.json").items, (longest,))

    def test_non_string_blank_and_unencodable_ids_are_refused(self):
        for items in ([7], [None], [""], [" nemo "], ["nemo\n"],
                      ["\ud800"], [True]):
            with self.subTest(items=items):
                self._refusal(
                    persistence.INVALID_PIN_ID,
                    lambda items=items: self._write(items))
        raw = self._put(b'{"version":1,"items":["\\ud800"]}')
        self._refusal(
            persistence.INVALID_PIN_ID,
            lambda: persistence.read_order(self.path, root=self.root))
        self._assert_untouched(raw)

    # -- corrupt documents -----------------------------------------------

    def _corrupt_samples(self):
        return (
            b"",
            b"{not json",
            b"[]",
            b"null",
            b"{}",
            b'{"items":[]} trailing',
            b'{"version":1}',
            b'{"version":1,"items":[],"extra":1}',
            b'{"version":null,"items":[]}',
            b'{"version":true,"items":[]}',
            b'{"version":"1","items":[]}',
            b'{"version":0,"items":[]}',
            b'{"version":1,"revision":-1,"items":[]}',
            b'{"version":1,"revision":true,"items":[]}',
            b'{"version":1,"items":[],"items":["nemo"]}',
            b'{"version":NaN,"items":[]}',
            b'{"version":1,"items":["nemo"]}\xff',
        )

    def test_corrupt_documents_are_refused_and_left_byte_identical(self):
        for number, raw in enumerate(self._corrupt_samples()):
            with self.subTest(corrupt=raw[:40]):
                case = self._case_root("corrupt-%02d" % number)
                path = case / "dock_pins.json"
                self._put(raw, path)
                self._refusal(
                    persistence.CORRUPT_DOCUMENT,
                    lambda path=path, case=case: persistence.read_order(
                        path, root=case))
                self._assert_untouched(raw, path)
                report = persistence.inspect_state(path, root=case)
                self.assertEqual(report.status, persistence.STATUS_CORRUPT)
                self.assertEqual(report.code, persistence.CORRUPT_DOCUMENT)
                self._refusal(
                    persistence.CORRUPT_DOCUMENT,
                    lambda path=path, case=case: persistence.write_order(
                        path, ["nemo"], root=case, expected_revision=0))
                self._assert_untouched(raw, path)

    def test_corrupt_document_is_replaced_only_on_explicit_request(self):
        raw = self._put(b"{not json")
        self._refusal(
            persistence.CORRUPT_DOCUMENT,
            lambda: self._write(["nemo"], expected=0))
        self._assert_untouched(raw)
        order = persistence.write_order(
            self.path, ["nemo"], root=self.root, expected_revision=0,
            replace_corrupt=True)
        self.assertEqual(order.revision, 1)
        self.assertEqual(persistence.read_order(
            self.path, root=self.root).items, ("nemo",))

    def test_explicit_recovery_never_rewrites_a_future_version(self):
        raw = self._put(b'{"version":2,"items":["nemo"]}')
        self._refusal(
            persistence.FUTURE_VERSION,
            lambda: persistence.write_order(
                self.path, ["terminal"], root=self.root, expected_revision=0,
                replace_corrupt=True))
        self._assert_untouched(raw)

    def test_state_file_size_bound_is_enforced(self):
        raw = b'{"version":1,"items":["' + b"x" * (
            persistence.MAX_STATE_BYTES + 1) + b'"]}'
        self._put(raw)
        self._refusal(
            persistence.STATE_TOO_LARGE,
            lambda: persistence.read_order(self.path, root=self.root))
        self._assert_untouched(raw)
        report = persistence.inspect_state(self.path, root=self.root)
        self.assertEqual(report.status, persistence.STATUS_CORRUPT)
        self.assertEqual(report.code, persistence.STATE_TOO_LARGE)

    # -- concurrent writers ----------------------------------------------

    def test_stale_revision_write_is_refused_and_caller_can_retry(self):
        first = self._write(["nemo"], expected=0)
        self.assertEqual(first.revision, 1)
        second = self._write(["nemo", "terminal"], expected=first.revision)
        self.assertEqual(second.revision, 2)
        before = self.path.read_bytes()
        error = self._refusal(
            persistence.STALE_VERSION,
            lambda: self._write(["browser"], expected=first.revision))
        self.assertIsInstance(error, persistence.DockPinStateError)
        self._assert_untouched(before)
        self.assertEqual(persistence.read_order(
            self.path, root=self.root).items, ("nemo", "terminal"))
        retried = self._write(["browser"], expected=second.revision)
        self.assertEqual(retried.revision, 3)
        self.assertEqual(persistence.read_order(
            self.path, root=self.root).items, ("browser",))

    def test_absent_file_write_requires_revision_zero(self):
        self._refusal(
            persistence.STALE_VERSION,
            lambda: self._write(["nemo"], expected=1))
        self.assertFalse(self.path.exists())

    def test_two_stores_refuse_a_lost_update(self):
        alice = self._reopen()
        rival = self._reopen()
        alice.pin("nemo")
        self._refusal(persistence.STALE_VERSION, lambda: rival.pin("terminal"))
        self.assertEqual(self._reopen().snapshot(), ("nemo",))
        rival.reload()
        self.assertEqual(rival.snapshot(), ("nemo",))
        rival.pin("terminal")
        self.assertEqual(self._reopen().snapshot(), ("nemo", "terminal"))
        self.assertEqual(self._reopen().revision, 2)

    def test_inspect_state_reports_revision_of_a_valid_document(self):
        self._write(["nemo", "terminal"])
        report = persistence.inspect_state(self.path, root=self.root)
        self.assertEqual(report.status, persistence.STATUS_OK)
        self.assertEqual(report.order.revision, 1)
        self.assertEqual(report.order.items, ("nemo", "terminal"))
        self.assertIsNone(report.code)

    # -- atomic replace --------------------------------------------------

    def test_interrupted_replace_keeps_previous_document_and_full_staging(self):
        self._write(["nemo"], expected=0)
        previous = self.path.read_bytes()
        observed = {}

        def crash_before_rename(source, target):
            observed["staged"] = Path(source).read_bytes()
            observed["target"] = Path(target).read_bytes()
            raise KeyboardInterrupt("injected crash between write and replace")

        with mock.patch.object(persistence.os, "replace",
                               side_effect=crash_before_rename):
            with self.assertRaises(KeyboardInterrupt):
                self._write(["nemo", "terminal"], expected=1)

        # The rename never ran: the old document is intact and the staged file
        # held the complete new document, not a partial one.
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(observed["target"], previous)
        self.assertEqual(json.loads(observed["staged"]), {
            "version": 1, "revision": 2, "items": ["nemo", "terminal"]})
        self._assert_no_temporaries()
        order = persistence.read_order(self.path, root=self.root)
        self.assertEqual((order.items, order.revision), (("nemo",), 1))

    def test_failed_replace_reports_write_failed_and_keeps_file(self):
        self._write(["nemo"], expected=0)
        previous = self.path.read_bytes()
        with mock.patch.object(persistence.os, "replace",
                               side_effect=OSError("injected rename failure")):
            self._refusal(
                persistence.WRITE_FAILED,
                lambda: self._write(["nemo", "terminal"], expected=1))
        self.assertEqual(self.path.read_bytes(), previous)
        self._assert_no_temporaries()

    def test_store_rolls_back_memory_and_disk_on_replace_failure(self):
        self.store.pin("nemo")
        previous = self.path.read_bytes()
        with mock.patch.object(persistence.os, "replace",
                               side_effect=OSError("injected rename failure")):
            self._refusal(persistence.WRITE_FAILED,
                          lambda: self.store.pin("terminal"))
        self.assertEqual(self.store.snapshot(), ("nemo",))
        self.assertEqual(self.path.read_bytes(), previous)
        self._assert_no_temporaries()

    def test_no_temporary_files_remain_after_success_or_refusal(self):
        self._write(["nemo"], expected=0)
        self._refusal(
            persistence.DUPLICATE_PIN_ID,
            lambda: self._write(["terminal", "terminal"], expected=1))
        self._assert_no_temporaries()
        self.assertEqual(
            {item.name for item in self.root.rglob("*") if item.is_file()},
            {"dock_pins.json"},
        )

    # -- argument and path boundaries ------------------------------------

    def test_invalid_expected_revision_is_refused(self):
        for value in (None, -1, True, "1", 1.5, persistence.MAX_REVISION + 1):
            with self.subTest(value=value):
                self._refusal(
                    persistence.INVALID_EXPECTED_REVISION,
                    lambda value=value: self._write(["nemo"], expected=value))
        self.assertFalse(self.path.exists())

    def test_invalid_known_ids_are_refused(self):
        for known in ("nemo", [7], [""], [None], 7):
            with self.subTest(known=known):
                self._refusal(
                    persistence.INVALID_KNOWN_IDS,
                    lambda known=known: self._write(
                        ["nemo"], expected=0, known_ids=known))
        self.assertFalse(self.path.exists())

    def test_future_document_is_not_corrupted_by_a_stale_revision_claim(self):
        raw = self._put(b'{"version":9,"revision":4,"items":["nemo"]}')
        self._refusal(
            persistence.FUTURE_VERSION,
            lambda: self._write(["browser"], expected=0))
        self._assert_untouched(raw)

    def test_each_profile_keeps_its_own_pinned_order(self):
        alice = persistence.DockPinStore.for_user(self.root, "alice")
        bob = persistence.DockPinStore.for_user(self.root, "bob")
        alice.pin("nemo")
        bob.pin("browser")
        bob.pin("files")
        assert_rows(self, (
            ('alice.snapshot()', self.assertEqual, lambda: alice.snapshot(), lambda: ('nemo',)),
            ('bob.snapshot()', self.assertEqual, lambda: bob.snapshot(), lambda: ('browser', 'files')),
            ('persistence.DockPinStore.for_user(self.root...', self.assertEqual, lambda: persistence.DockPinStore.for_user(self.root, 'alice').snapshot(), lambda: ('nemo',)),
            ('alice.path', self.assertNotEqual, lambda: alice.path, lambda: bob.path),
        ))

    def test_invalid_profile_and_path_boundaries_are_refused(self):
        for user in ("", "ALICE", "../bob", "a/b", None, 7):
            with self.subTest(user=user):
                with self.assertRaises(persistence.DockPinPersistenceError):
                    persistence.state_path_for_user(self.root, user)
        with self.assertRaises(persistence.DockPinPersistenceError):
            persistence.DockPinStore(self.path)  # root is mandatory
        outside = self.root.parent / "outside-dock-pins.json"
        with self.assertRaises(persistence.DockPinPersistenceError):
            persistence.DockPinStore(outside, root=self.root)
        with self.assertRaises(persistence.DockPinPersistenceError):
            persistence.DockPinStore(self.root / ".." / "escape.json",
                                     root=self.root)

    def test_hostile_pin_inputs_never_write(self):
        for app_id in ("", " nemo ", "x" * (pins.MAX_ID_LENGTH + 1),
                       7, None, b"x", "\ud800"):
            with self.subTest(app_id=app_id):
                with self.assertRaises(ValueError):
                    self.store.pin(app_id)
        for call in (lambda: self.store.unpin([]),
                     lambda: self.store.pin(True),
                     lambda: self.store.move("nemo", True)):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(self.store.snapshot(), ())
        self.assertFalse(self.path.exists())

    @unittest.skipIf(os.name == "nt",
                     "POSIX mode bits are not authoritative on Windows")
    def test_state_file_is_private_and_no_temporary_files_remain(self):
        self.store.pin("nemo")
        mode = stat.S_IMODE(self.path.stat().st_mode)
        self.assertEqual(mode, 0o600)
        self._assert_no_temporaries()
        self.assertEqual(
            {p.name for p in self.root.rglob("*") if p.is_file()},
            {"dock_pins.json"})

    # -- source contract -------------------------------------------------

    def test_source_contract_has_no_ui_or_runtime_dependencies(self):
        source = inspect.getsource(persistence)
        for token in ("PyQt", "PySide", "QML", "subprocess", "socket",
                      "threading", "QProcess", "while True"):
            with self.subTest(token=token):
                self.assertNotIn(token, source)
        assert_rows(self, (
            ('persistence.FORMAT_VERSION', self.assertEqual, lambda: persistence.FORMAT_VERSION, lambda: 1),
            ('persistence.STATE_BASENAME', self.assertEqual, lambda: persistence.STATE_BASENAME, lambda: 'dock_pins.json'),
            ('pins.MAX_PINS', self.assertEqual, lambda: pins.MAX_PINS, lambda: 64),
            ('pins.MAX_ID_LENGTH', self.assertEqual, lambda: pins.MAX_ID_LENGTH, lambda: 128),
        ))
        for code in (persistence.ORDER_NOT_LIST,
                     persistence.DUPLICATE_PIN_ID,
                     persistence.UNKNOWN_PIN_ID,
                     persistence.ORDER_TOO_LONG,
                     persistence.PIN_ID_TOO_LONG,
                     persistence.CORRUPT_DOCUMENT,
                     persistence.FUTURE_VERSION,
                     persistence.STALE_VERSION):
            self.assertIn(code, persistence.REFUSAL_CODES)
        # Canonical bytes are deterministic and carry no host-specific path.
        self.store.pin("nemo")
        self.assertEqual(
            self.path.read_bytes(),
            b'{"items":["nemo"],"revision":1,"version":1}',
        )
        self.assertEqual(json.loads(self.path.read_bytes())["items"], ["nemo"])


if __name__ == "__main__":
    unittest.main()
