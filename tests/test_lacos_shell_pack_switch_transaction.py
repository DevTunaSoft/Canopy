"""Behavioural tests for the caller-rooted Shell Pack switching transaction.

Every write is inside a per-test TemporaryDirectory. The injected host is a
small fake returning frozen ``SwitchResult`` values: no QML is loaded, no
process or compositor is started, and no real host path is touched.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from canopy_core.shell_host import SwitchResult
from canopy_features.settings.shell_pack_selection import BUILTIN_IDS
from canopy_features.shell_packs import switch_transaction as sps
from tests.subtest_tables_support import assert_rows


ALPHA = "org.example.canopy.alpha"
BETA = "org.example.canopy.beta"
CLASSIC = BUILTIN_IDS[0]


class FakeHost:
    """Inert lifecycle adapter: records calls and returns frozen results."""

    def __init__(self, active_id=None, capabilities=None):
        self.active_id = active_id
        self.calls = []
        self.fail_for = frozenset()
        self.fail_restore = False
        self.fail_release = frozenset()
        self.host_capabilities = frozenset(capabilities or ("dock", "app-launcher"))

    def switch(self, pack_id):
        self.calls.append(("switch", pack_id))
        if self.fail_restore:
            return SwitchResult(self.active_id, pack_id, "RECOVERY_REQUIRED",
                                self.active_id, False, "injected restore failure")
        if pack_id in self.fail_for:
            return SwitchResult(self.active_id, pack_id, "ACTIVATE_FAILED",
                                self.active_id, True, "injected failure")
        previous = self.active_id
        self.active_id = pack_id
        return SwitchResult(previous, pack_id, "SWITCHED", pack_id, False)

    def stop(self):
        self.calls.append(("stop", None))
        if self.fail_restore:
            return SwitchResult(self.active_id, None, "RECOVERY_REQUIRED",
                                self.active_id, False, "injected restore failure")
        previous = self.active_id
        self.active_id = None
        return SwitchResult(previous, None, "STOPPED", None, False)

    def release_inactive(self, pack_id):
        self.calls.append(("release", pack_id))
        return pack_id not in self.fail_release


class ShellPackSwitchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root = base / "root"
        self.root.mkdir()
        self.catalog_root = base / "catalog"
        self.catalog_root.mkdir()
        self.catalog = {}
        self.host = FakeHost()
        self.counter = 0

    # ----- fixtures -------------------------------------------------
    def make_pack(self, pack_id, *, builtin=False, version=1,
                  declared_id=None, raw_manifest=None, files=None, digest=None):
        self.counter += 1
        name = "pack-%d" % self.counter
        directory = self.catalog_root / name
        directory.mkdir()
        (directory / "ui").mkdir()
        (directory / "ui" / "Shell.qml").write_text("Item {}\n", encoding="utf-8")
        for relative, payload in (files or {"app/main.txt": b"payload"}).items():
            target = directory / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        manifest = {
            "manifest_version": version,
            "id": pack_id if declared_id is None else declared_id,
            "name": "Test Pack %d" % self.counter,
            "description": "Bounded synthetic pack",
            "shell_api": 1,
            "kind": "presentation",
            "ui_engine": "qt-qml",
            "entrypoint": "ui/Shell.qml",
            "capabilities": ["dock"],
            "switch_strategy": "same-session",
            "permissions": [],
        }
        if raw_manifest is None:
            raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
        else:
            raw = raw_manifest(manifest)
        (directory / "manifest.json").write_bytes(raw)
        source = sps.PackSource(
            pack_id=pack_id, source_root=directory,
            expected_manifest_digest=(digest or sps.digest_pack_source(directory)),
            builtin=builtin,
        )
        self.catalog[pack_id] = source
        return source

    def txn(self, **kwargs):
        return sps.PackSwitchTransaction(
            self.root, self.catalog_root, self.catalog, host=self.host, **kwargs)

    def journal(self):
        path = self.root / sps.JOURNAL_NAME
        return json.loads(path.read_bytes()) if path.exists() else None

    def pointer(self):
        path = self.root / sps.POINTER_NAME
        return json.loads(path.read_bytes()) if path.exists() else None

    def write_journal(self, document):
        (self.root / sps.JOURNAL_NAME).write_bytes(
            json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8"))

    def journal_for(self, state, generation=1, target="", digest=None,
                    previous="", previous_digest=None, manifest=None,
                    previous_manifest=None, nonce=None, token=None,
                    retired=None, reasons=None):
        return {
            "schema": sps.SCHEMA,
            "generation": generation,
            "state": state,
            "owner_nonce": nonce or "nonce-" + "a" * 32,
            "token": token,
            "target_pack": target,
            "target_digest": digest or "0" * 64,
            "previous_pack": previous,
            "previous_digest": previous_digest,
            "manifest": manifest,
            "previous_manifest": previous_manifest,
            "retired_packs": retired or [],
            "reasons": reasons or [],
        }

    def write_pointer(self, pack_id, digest, generation):
        (self.root / sps.POINTER_NAME).write_bytes(json.dumps({
            "schema": sps.SCHEMA, "pack_id": pack_id,
            "manifest_digest": digest, "generation": generation,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8"))

    def staging(self, pack_id, digest):
        return self.root / sps.STAGING_DIR / ("%s-%s" % (
            sps.pack_key(pack_id), digest[:12]))

    def retained(self, pack_id, digest):
        return self.root / sps.PACKS_DIR / ("%s-%s" % (
            sps.pack_key(pack_id), digest[:12]))

    def build(self, pack_id, *, builtin=False):
        source = self.make_pack(pack_id, builtin=builtin)
        txn = self.txn()
        prepared = txn.prepare(pack_id)
        self.assertTrue(prepared.ok, prepared.reasons)
        activated = txn.activate(prepared.token)
        self.assertTrue(activated.ok, activated.reasons)
        return source, txn, prepared.token

    # ----- 1..5 named controls --------------------------------------
    def test_01_success_prepare_activate_publishes_pointer_and_releases_old(self):
        alpha, _, _ = self.build(ALPHA)
        self.host.active_id = ALPHA
        beta = self.make_pack(BETA)
        txn = self.txn()

        prepared = txn.prepare(BETA)
        self.assertTrue(prepared.ok, prepared.reasons)
        self.assertEqual(txn.inspect().state, sps.STATE_PREPARED)
        self.assertEqual(self.journal()["target_pack"], BETA)
        before_pointer = self.pointer()
        self.assertIsNotNone(before_pointer)
        self.assertEqual(before_pointer["pack_id"], ALPHA)

        activated = txn.activate(prepared.token)
        self.assertTrue(activated.ok, activated.reasons)
        pointer = self.pointer()
        self.assertIsNotNone(pointer)
        assert_rows(self, (
            ("pointer['pack_id']", self.assertEqual, lambda: pointer['pack_id'], lambda: BETA),
            ("pointer['manifest_digest']", self.assertEqual, lambda: pointer['manifest_digest'], lambda: beta.expected_manifest_digest),
            ("pointer['generation']", self.assertEqual, lambda: pointer['generation'], lambda: self.journal()['generation'] - 1),
            ("self.journal()['state']", self.assertEqual, lambda: self.journal()['state'], lambda: sps.STATE_ACTIVE),
            ('self.host.active_id', self.assertEqual, lambda: self.host.active_id, lambda: BETA),
            ('(self.retained(ALPHA, alpha.expected_manife...', self.assertEqual, lambda: (self.retained(ALPHA, alpha.expected_manifest_digest) / 'app/main.txt').read_bytes(), lambda: b'payload'),
        ))
        self.assertFalse(self.staging(BETA, beta.expected_manifest_digest).exists())

        rolled = txn.rollback(prepared.token)
        self.assertTrue(rolled.ok, rolled.reasons)
        cleaned = txn.cleanup(prepared.token)
        self.assertTrue(cleaned.ok, cleaned.reasons)
        self.assertEqual(self.journal()["state"], sps.STATE_CLEAN)
        self.assertEqual(
            [call for call in self.host.calls if call[0] == "release"],
            [("release", ALPHA)])

    def test_02_corrupt_manifest_is_blocked_without_host_or_staging(self):
        duplicate = (
            '{"id":"%s","id":"%s","name":"n","description":"d",'
            '"capabilities":["dock"],"entrypoint":"ui/Shell.qml",'
            '"manifest_version":1,"shell_api":1,"kind":"presentation",'
            '"ui_engine":"qt-qml","switch_strategy":"same-session",'
            '"permissions":[]}' % (BETA, BETA)).encode("utf-8")
        cases = (
            ("unknown-version", 2, None),
            ("duplicate-key", 1, lambda _manifest: duplicate),
            ("noncanonical", 1,
             lambda manifest: json.dumps(manifest, indent=2).encode("utf-8")),
        )
        for label, version, raw_manifest in cases:
            with self.subTest(case=label):
                self.setUp()
                self.make_pack(BETA, builtin=True, version=version,
                               raw_manifest=raw_manifest)
                result = self.txn().prepare(BETA)
                self.assertFalse(result.ok)
                self.assertEqual(result.reasons, (sps.INVALID_MANIFEST,))
                self.assertEqual(self.host.calls, [])
                staging_root = self.root / sps.STAGING_DIR
                if staging_root.exists():
                    self.assertEqual(list(staging_root.iterdir()), [])

    def test_03_interrupted_switch_recovers_from_durable_bytes_only(self):
        source = self.make_pack(ALPHA)
        digest = source.expected_manifest_digest

        # (a) crashed before the commit point: stale lock, PREPARING marker.
        nonce = "nonce-" + "b" * 32
        self.write_journal(self.journal_for(
            sps.STATE_PREPARING, target=ALPHA, digest=digest, nonce=nonce,
            token="selection-1"))
        staged = self.staging(ALPHA, digest)
        staged.mkdir(parents=True)
        (staged / "app").mkdir()
        (staged / "app" / "main.txt").write_bytes(b"partial")
        (self.root / sps.LOCK_NAME).write_bytes(b"99999")
        recovered = sps.PackSwitchTransaction(self.root, self.catalog_root, {}).recover(nonce)
        self.assertTrue(recovered.ok, recovered.reasons)
        self.assertEqual(recovered.state, sps.STATE_ABORTED)
        self.assertEqual(self.journal()["state"], sps.STATE_ABORTED)
        self.assertFalse(staged.exists())
        self.assertIsNone(self.pointer())

        # (b) crashed after pointer publish: commit proven by pointer + bytes.
        self.setUp()
        source = self.make_pack(ALPHA)
        digest = source.expected_manifest_digest
        entries = sps._entries_document(sps._read_entries(source.source_root,
                                                          sps.MAX_FILE_BYTES))
        retained = self.retained(ALPHA, digest)
        shutil.copytree(source.source_root, retained)
        self.write_pointer(ALPHA, digest, 4)
        nonce = "nonce-" + "c" * 32
        self.write_journal(self.journal_for(
            sps.STATE_ACTIVATING, generation=3, target=ALPHA, digest=digest,
            manifest=entries, nonce=nonce, token="selection-1"))
        (self.root / sps.LOCK_NAME).write_bytes(b"99999")
        recovered = sps.PackSwitchTransaction(self.root, self.catalog_root, {}).recover(nonce)
        assert_rows(self, (
            ('recovered.ok', self.assertTrue, lambda: recovered.ok, lambda: recovered.reasons),
            ('recovered.state', self.assertEqual, lambda: recovered.state, lambda: sps.STATE_ACTIVE),
            ("self.journal()['state']", self.assertEqual, lambda: self.journal()['state'], lambda: sps.STATE_ACTIVE),
            ("self.pointer()['pack_id']", self.assertEqual, lambda: self.pointer()['pack_id'], lambda: ALPHA),
        ))

    def test_04_rollback_restores_previous_and_can_remove_first_pointer(self):
        alpha, txn, alpha_token = self.build(ALPHA)
        self.host.active_id = ALPHA
        beta = self.make_pack(BETA)
        txn = self.txn()
        prepared = txn.prepare(BETA)
        self.assertTrue(prepared.ok, prepared.reasons)
        self.assertTrue(txn.activate(prepared.token).ok)
        active_generation = self.pointer()["generation"]

        rolled = txn.rollback(prepared.token)
        assert_rows(self, (
            ('rolled.ok', self.assertTrue, lambda: rolled.ok, lambda: rolled.reasons),
            ("self.pointer()['pack_id']", self.assertEqual, lambda: self.pointer()['pack_id'], lambda: ALPHA),
            ("self.pointer()['manifest_digest']", self.assertEqual, lambda: self.pointer()['manifest_digest'], lambda: alpha.expected_manifest_digest),
            ("self.pointer()['generation']", self.assertGreater, lambda: self.pointer()['generation'], lambda: active_generation),
            ("self.journal()['state']", self.assertEqual, lambda: self.journal()['state'], lambda: sps.STATE_ROLLED_BACK),
            ('self.host.active_id', self.assertEqual, lambda: self.host.active_id, lambda: ALPHA),
            ('list((self.root / sps.STAGING_DIR).iterdir())', self.assertEqual, lambda: list((self.root / sps.STAGING_DIR).iterdir()), lambda: []),
            ("list(self.root.glob('.pack_switch-*.tmp'))", self.assertEqual, lambda: list(self.root.glob('.pack_switch-*.tmp')), lambda: []),
        ))
        for retained in (self.retained(ALPHA, alpha.expected_manifest_digest),
                         self.retained(BETA, beta.expected_manifest_digest)):
            self.assertTrue((retained / "app/main.txt").is_file())

        # First activation rollback removes the pointer entirely.
        self.setUp()
        _, txn, token = self.build(ALPHA)
        rolled = txn.rollback(token)
        self.assertTrue(rolled.ok, rolled.reasons)
        self.assertIsNone(self.pointer())
        self.assertEqual(self.journal()["state"], sps.STATE_ROLLED_BACK)

    def test_05_concurrent_owner_never_changes_a_byte(self):
        self.make_pack(ALPHA)
        txn = self.txn()
        (self.root / sps.LOCK_NAME).write_bytes(b"12345")
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

        prepared = txn.prepare(ALPHA)
        self.assertFalse(prepared.ok)
        self.assertEqual(prepared.reasons, (sps.CONCURRENT_OWNER,))
        for call in (lambda: txn.activate("selection-1"),
                     lambda: txn.rollback("selection-1"),
                     lambda: txn.cleanup("selection-1")):
            result = call()
            self.assertEqual(result.reasons, (sps.CONCURRENT_OWNER,))
        after = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    # ----- 6..17 ----------------------------------------------------
    def test_06_digest_mismatch_before_copy(self):
        source = self.make_pack(ALPHA)
        bad = sps.PackSource(source.pack_id, source.source_root, "0" * 64, False)
        self.catalog[ALPHA] = bad
        result = self.txn().prepare(ALPHA)
        self.assertFalse(result.ok)
        self.assertIn(sps.DIGEST_MISMATCH, result.reasons)
        self.assertEqual(self.host.calls, [])
        self.assertFalse((self.root / sps.STAGING_DIR).exists())

    def test_07_staged_byte_mutation_blocks_activation(self):
        source = self.make_pack(ALPHA)
        txn = self.txn()
        prepared = txn.prepare(ALPHA)
        self.assertTrue(prepared.ok)
        victim = self.staging(ALPHA, source.expected_manifest_digest) / "app/main.txt"
        victim.write_bytes(b"tampered")
        result = txn.activate(prepared.token)
        self.assertFalse(result.ok)
        self.assertIn(sps.STAGED_BYTES_CHANGED, result.reasons)
        self.assertEqual(self.host.calls, [])
        self.assertIsNone(self.pointer())
        self.assertEqual(self.journal()["state"], sps.STATE_ABORTED)

    def test_08_host_failure_restores_host_and_aborts(self):
        self.make_pack(ALPHA)
        self.host.fail_for = frozenset({ALPHA})
        txn = self.txn()
        prepared = txn.prepare(ALPHA)
        self.assertTrue(prepared.ok)
        result = txn.activate(prepared.token)
        self.assertFalse(result.ok)
        self.assertIn(sps.HOST_ACTIVATION_FAILED, result.reasons)
        self.assertEqual(self.journal()["state"], sps.STATE_ABORTED)
        self.assertIsNone(self.pointer())
        self.assertIn(("stop", None), self.host.calls)
        self.assertEqual(list((self.root / sps.STAGING_DIR).iterdir()), [])

    def test_09_pointer_write_failure_undoes_promotion_and_restores(self):
        self.make_pack(ALPHA)
        txn = self.txn()
        prepared = txn.prepare(ALPHA)
        self.assertTrue(prepared.ok)
        with mock.patch.object(txn, "_write_pointer",
                               side_effect=sps.PackSwitchError(sps.POINTER_FAILED)):
            result = txn.activate(prepared.token)
        self.assertFalse(result.ok)
        self.assertIn(sps.POINTER_FAILED, result.reasons)
        self.assertEqual(self.journal()["state"], sps.STATE_ABORTED)
        self.assertIsNone(self.pointer())
        self.assertIn(("stop", None), self.host.calls)
        self.assertFalse(self.retained(ALPHA, txn.inspect().target_digest).exists())

    def test_10_undo_and_restore_failure_is_needs_review_and_frozen(self):
        self.make_pack(ALPHA)
        txn = self.txn()
        prepared = txn.prepare(ALPHA)
        self.assertTrue(prepared.ok)
        self.host.fail_for = frozenset({ALPHA})
        self.host.fail_restore = True
        with mock.patch.object(txn, "_undo_promote", side_effect=OSError("stuck")):
            result = txn.activate(prepared.token)
        self.assertFalse(result.ok)
        self.assertEqual(result.state, sps.STATE_NEEDS_REVIEW)
        self.assertEqual(self.journal()["state"], sps.STATE_NEEDS_REVIEW)
        for call in (lambda: txn.prepare(ALPHA),
                     lambda: txn.activate(prepared.token),
                     lambda: txn.rollback(prepared.token),
                     lambda: txn.cleanup(prepared.token)):
            blocked = call()
            self.assertFalse(blocked.ok)
            self.assertIn(sps.RECOVERY_REQUIRED, blocked.reasons)
        review = sps.PackSwitchTransaction(self.root, self.catalog_root, {}).recover(
            self.journal()["owner_nonce"])
        self.assertFalse(review.ok)
        self.assertEqual(review.state, sps.STATE_NEEDS_REVIEW)

    def test_11_unsafe_root_and_source_fail_closed(self):
        with self.assertRaises(sps.PackSwitchError) as caught:
            sps.PackSwitchTransaction(self.root / "..", self.catalog_root, {})
        self.assertEqual(caught.exception.reason, sps.UNSAFE_ROOT)

        source = self.make_pack(ALPHA)
        escaped = sps.PackSource(ALPHA, self.catalog_root / ".." / "catalog" / "pack-1",
                                 source.expected_manifest_digest, False)
        self.catalog[ALPHA] = escaped
        result = self.txn().prepare(ALPHA)
        self.assertFalse(result.ok)
        self.assertEqual(result.reasons, (sps.UNSAFE_SOURCE,))

        with self.assertRaises(sps.PackSwitchError):
            sps.PackSource(42, source.source_root, source.expected_manifest_digest, False)

    def test_12_reserved_impersonation_and_manifest_id_mismatch(self):
        source = self.make_pack(ALPHA)
        impostor = sps.PackSource(CLASSIC, source.source_root,
                                  source.expected_manifest_digest, False)
        self.catalog[CLASSIC] = impostor
        result = self.txn().prepare(CLASSIC)
        self.assertFalse(result.ok)
        self.assertEqual(result.reasons, (sps.RESERVED_IMPERSONATION,))

        self.setUp()
        self.make_pack(ALPHA, declared_id=BETA)
        result = self.txn().prepare(ALPHA)
        self.assertFalse(result.ok)
        self.assertIn(sps.MANIFEST_ID_MISMATCH, result.reasons)

        self.setUp()
        self.make_pack(CLASSIC, builtin=True, declared_id=BUILTIN_IDS[1])
        result = self.txn().prepare(CLASSIC)
        self.assertFalse(result.ok)
        self.assertIn(sps.MANIFEST_ID_MISMATCH, result.reasons)

    def test_13_untrusted_durable_documents_are_never_overwritten(self):
        bad_documents = [
            b'{"schema":1,"schema":1}',
            json.dumps(self.journal_for(sps.STATE_ABORTED, schema=2) if False else
                       dict(self.journal_for(sps.STATE_ABORTED), schema=2),
                       sort_keys=True, separators=(",", ":")).encode("utf-8"),
            json.dumps(dict(self.journal_for(sps.STATE_ABORTED),
                            target_digest="xyz"), sort_keys=True,
                       separators=(",", ":")).encode("utf-8"),
            b"x" * (sps.MAX_DOC_BYTES + 1),
        ]
        for raw in bad_documents:
            with self.subTest(size=len(raw)):
                self.setUp()
                (self.root / sps.JOURNAL_NAME).write_bytes(raw)
                before = (self.root / sps.JOURNAL_NAME).read_bytes()
                snapshot = sps.PackSwitchTransaction(
                    self.root, self.catalog_root, {}).inspect()
                self.assertFalse(snapshot.ok)
                self.assertIn(sps.UNTRUSTED_STATE, snapshot.reasons)
                recovered = sps.PackSwitchTransaction(
                    self.root, self.catalog_root, {}).recover("nonce-" + "a" * 32)
                self.assertFalse(recovered.ok)
                self.assertEqual((self.root / sps.JOURNAL_NAME).read_bytes(), before)

    def test_14_pointer_journal_disagreement_is_needs_review(self):
        source, txn, token = self.build(ALPHA)
        digest = source.expected_manifest_digest
        self.write_pointer(BETA, "1" * 64, self.pointer()["generation"] + 1)
        before = (self.root / sps.POINTER_NAME).read_bytes()
        recovered = sps.PackSwitchTransaction(self.root, self.catalog_root, {}).recover(
            self.journal()["owner_nonce"])
        self.assertFalse(recovered.ok)
        self.assertEqual(recovered.state, sps.STATE_NEEDS_REVIEW)
        self.assertEqual((self.root / sps.POINTER_NAME).read_bytes(), before)
        self.assertFalse(txn.prepare(BETA).ok)

    def test_15_bounds_are_enforced_before_any_host_call(self):
        source = self.make_pack(ALPHA)
        many = {"app/file-%02d.txt" % index: b"x" for index in range(25)}
        for relative, payload in many.items():
            target = source.source_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        result = self.txn().prepare(ALPHA)
        self.assertFalse(result.ok)
        self.assertIn(sps.UNSAFE_STAGED_FILE, result.reasons)

        self.setUp()
        source = self.make_pack(ALPHA, digest="1" * 64,
                                files={"app/big.bin": b"x" * (sps.MAX_FILE_BYTES + 1)})
        result = self.txn().prepare(ALPHA)
        self.assertFalse(result.ok)
        self.assertIn(sps.FILE_TOO_LARGE, result.reasons)

        self.setUp()
        source = self.make_pack(ALPHA, files={
            "app/%d.bin" % index: b"x" * sps.MAX_FILE_BYTES for index in range(9)},
            digest="2" * 64)
        result = self.txn().prepare(ALPHA)
        self.assertFalse(result.ok)
        self.assertIn(sps.TOTAL_TOO_LARGE, result.reasons)

        self.setUp()
        self.make_pack(ALPHA)
        self.write_journal(self.journal_for(
            sps.STATE_ABORTED, generation=sps.MAX_GENERATION,
            reasons=[sps.STAGING_ABORTED]))
        result = self.txn().prepare(ALPHA)
        self.assertFalse(result.ok)
        self.assertIn(sps.GENERATION_LIMIT, result.reasons)

        self.setUp()
        catalog = {}
        for index in range(17):
            source = self.make_pack("org.example.canopy.p%02d" % index)
            catalog[source.pack_id] = source
        with self.assertRaises(sps.PackSwitchError) as caught:
            sps.PackSwitchTransaction(self.root, self.catalog_root, catalog)
        self.assertEqual(caught.exception.reason, sps.CATALOG_LIMIT)

    def test_16_stale_wrong_and_spent_tokens_are_refused(self):
        self.make_pack(ALPHA)
        txn = self.txn()
        prepared = txn.prepare(ALPHA)
        self.assertFalse(txn.activate("selection-99").ok)
        activated = txn.activate(prepared.token)
        self.assertTrue(activated.ok, activated.reasons)
        self.assertFalse(txn.rollback("selection-99").ok)
        self.assertTrue(txn.rollback(prepared.token).ok)
        cleaned = txn.cleanup(prepared.token)
        self.assertTrue(cleaned.ok)
        replay = txn.cleanup(prepared.token)
        self.assertFalse(replay.ok)
        self.assertEqual(replay.reasons, (sps.STALE_TOKEN,))

    def test_17_restart_after_terminal_state_can_switch_again(self):
        _, _, _ = self.build(ALPHA)
        beta = self.make_pack(BETA)
        fresh = self.txn()
        first = fresh.prepare(BETA)
        self.assertTrue(first.ok, first.reasons)
        self.assertTrue(fresh.activate(first.token).ok)
        restarted = self.txn()
        self.assertTrue(restarted.inspect().ok)
        back = restarted.prepare(ALPHA)
        self.assertTrue(back.ok, back.reasons)
        self.assertTrue(restarted.activate(back.token).ok)
        self.assertEqual(self.pointer()["pack_id"], ALPHA)


if __name__ == "__main__":
    unittest.main()
