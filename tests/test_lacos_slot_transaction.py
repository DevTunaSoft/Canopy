"""Behavioural tests for the caller-rooted LacOS deployment-slot transaction.

All writes happen in per-test TemporaryDirectory roots; no host deployment,
core file, package manager or guest state is touched. Covers success, corrupt
digest, interrupted staging, rollback, concurrency and tamper/unsafe inputs.
"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from canopy_features.atomic_updates import slot_transaction as st


class SlotTransactionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root = base / "root"
        self.root.mkdir()
        self.source = base / "source"
        self.source.mkdir()

    def write_source(self, files):
        for name, payload in files.items():
            target = self.source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        return st.digest_source(self.source)

    def txn(self):
        return st.SlotTransaction(self.root)

    def marker(self):
        return json.loads((self.root / st.MARKER_NAME).read_bytes())

    def pointer(self):
        path = self.root / st.POINTER_NAME
        if not path.exists():
            return None
        return json.loads(path.read_bytes())

    def test_success_stage_verify_activate_and_rollback(self):
        digest = self.write_source({"bin/app.txt": b"v1", "note.txt": b"hello"})
        transaction = self.txn()

        staged = transaction.stage(self.source, "slot-a", digest)
        self.assertTrue(staged.ok)
        self.assertEqual(staged.state, st.STATE_STAGED)
        self.assertEqual(staged.manifest_digest, digest)
        self.assertEqual(self.marker()["state"], st.STATE_STAGED)
        self.assertIsNone(self.pointer())

        verified = transaction.verify()
        self.assertTrue(verified.ok)
        self.assertEqual(verified.manifest_digest, digest)

        active = transaction.activate()
        self.assertTrue(active.ok)
        self.assertEqual(active.state, st.STATE_ACTIVE)
        pointer = self.pointer()
        self.assertEqual(pointer["slot"], "slot-a")
        self.assertEqual(pointer["manifest_digest"], digest)
        deployed = self.root / st.DEPLOYMENTS_DIR / "slot-a"
        self.assertEqual((deployed / "bin/app.txt").read_bytes(), b"v1")
        self.assertEqual((deployed / "note.txt").read_bytes(), b"hello")
        self.assertFalse((self.root / st.STAGING_DIR / f"slot-a-{digest[:12]}").exists())

        recovered = transaction.recover()
        self.assertTrue(recovered.ok)
        self.assertEqual(recovered.state, st.STATE_ACTIVE)

        rolled = transaction.rollback()
        self.assertTrue(rolled.ok)
        self.assertEqual(rolled.state, st.STATE_ROLLED_BACK)
        self.assertIsNone(self.pointer())
        self.assertEqual((deployed / "bin/app.txt").read_bytes(), b"v1")
        self.assertEqual((deployed / "note.txt").read_bytes(), b"hello")
        self.assertEqual(self.marker()["state"], st.STATE_ROLLED_BACK)

    def test_rollback_restores_previous_slot_after_second_activation(self):
        first = self.write_source({"app.txt": b"first"})
        transaction = self.txn()
        self.assertTrue(transaction.stage(self.source, "slot-a", first).ok)
        self.assertTrue(transaction.activate().ok)

        for child in self.source.iterdir():
            child.unlink()
        second = self.write_source({"app.txt": b"second"})
        self.assertNotEqual(first, second)
        self.assertTrue(transaction.stage(self.source, "slot-b", second).ok)
        self.assertTrue(transaction.activate().ok)
        self.assertEqual(self.pointer()["slot"], "slot-b")

        rolled = transaction.rollback()
        self.assertTrue(rolled.ok)
        restored = self.pointer()
        self.assertEqual(restored["slot"], "slot-a")
        self.assertEqual(restored["manifest_digest"], first)
        self.assertEqual(
            (self.root / st.DEPLOYMENTS_DIR / "slot-a" / "app.txt").read_bytes(), b"first")
        self.assertTrue((self.root / st.DEPLOYMENTS_DIR / "slot-b").is_dir())
        self.assertEqual(self.marker()["previous_slot"], "slot-a")

    def test_corrupt_expected_digest_blocks_stage_without_activation(self):
        self.write_source({"app.txt": b"payload"})
        result = self.txn().stage(self.source, "slot-a", "0" * 64)
        self.assertFalse(result.ok)
        self.assertEqual(result.reasons, (st.DIGEST_MISMATCH,))
        self.assertEqual(result.state, st.STATE_ABORTED)
        self.assertEqual(self.marker()["state"], st.STATE_ABORTED)
        self.assertIsNone(self.pointer())
        self.assertEqual(list((self.root / st.STAGING_DIR).iterdir()), [])

    def test_staged_byte_corruption_fails_verification_and_activate(self):
        digest = self.write_source({"app.txt": b"exact bytes"})
        transaction = self.txn()
        self.assertTrue(transaction.stage(self.source, "slot-a", digest).ok)
        staged_file = (
            self.root / st.STAGING_DIR / f"slot-a-{digest[:12]}" / "app.txt")
        staged_file.write_bytes(b"tampered")

        result = transaction.verify()
        self.assertFalse(result.ok)
        self.assertEqual(result.reasons, (st.VERIFY_FAILED,))
        self.assertEqual(result.state, st.STATE_ABORTED)
        self.assertIsNone(self.pointer())
        self.assertEqual(list((self.root / st.STAGING_DIR).iterdir()), [])
        with self.assertRaises(st.SlotTransactionError) as caught:
            transaction.activate()
        self.assertEqual(caught.exception.reason, st.STATE_MISMATCH)

    def test_interrupted_staging_recovers_to_aborted(self):
        digest = self.write_source({"app.txt": b"partial"})
        transaction = self.txn()
        with mock.patch.object(st, "_verify_entries", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                transaction.stage(self.source, "slot-a", digest)
        self.assertEqual(self.marker()["state"], st.STATE_STAGING)
        self.assertTrue(
            (self.root / st.STAGING_DIR / f"slot-a-{digest[:12]}").is_dir())
        self.assertIsNone(self.pointer())

        recovered = transaction.recover()
        self.assertEqual(recovered.state, st.STATE_ABORTED)
        self.assertEqual(self.marker()["state"], st.STATE_ABORTED)
        self.assertEqual(list((self.root / st.STAGING_DIR).iterdir()), [])
        self.assertIsNone(self.pointer())
        with self.assertRaises(st.SlotTransactionError) as caught:
            transaction.activate()
        self.assertEqual(caught.exception.reason, st.STATE_MISMATCH)

    def test_concurrent_owner_is_refused_without_marker_change(self):
        digest = self.write_source({"app.txt": b"guarded"})
        (self.root / st.LOCK_NAME).write_bytes(b"99999")
        with self.assertRaises(st.SlotTransactionError) as caught:
            self.txn().stage(self.source, "slot-a", digest)
        self.assertEqual(caught.exception.reason, st.CONCURRENT_OWNER)
        self.assertFalse((self.root / st.MARKER_NAME).exists())
        self.assertIsNone(self.pointer())

        (self.root / st.LOCK_NAME).unlink()
        self.assertTrue(self.txn().stage(self.source, "slot-a", digest).ok)
        self.assertFalse((self.root / st.LOCK_NAME).exists())

    def test_noncanonical_or_tampered_marker_fails_closed(self):
        digest = self.write_source({"app.txt": b"trusted"})
        transaction = self.txn()
        self.assertTrue(transaction.stage(self.source, "slot-a", digest).ok)
        path = self.root / st.MARKER_NAME
        original = path.read_bytes()
        path.write_bytes(json.dumps(json.loads(original)).encode("utf-8"))
        with self.assertRaises(st.SlotTransactionError) as caught:
            transaction.verify()
        self.assertEqual(caught.exception.reason, st.UNTRUSTED_STATE)
        recovered = transaction.recover()
        self.assertFalse(recovered.ok)
        self.assertEqual(recovered.reasons, (st.UNTRUSTED_STATE,))
        self.assertEqual(recovered.state, "UNKNOWN")
        self.assertEqual(path.read_bytes(), json.dumps(json.loads(original)).encode("utf-8"))

    def test_pointer_mismatch_is_quarantined_on_recover(self):
        digest = self.write_source({"app.txt": b"active"})
        transaction = self.txn()
        self.assertTrue(transaction.stage(self.source, "slot-a", digest).ok)
        self.assertTrue(transaction.activate().ok)
        pointer_path = self.root / st.POINTER_NAME
        forged = {
            "schema": st.SCHEMA, "slot": "slot-b", "manifest_digest": digest,
            "generation": self.pointer()["generation"],
        }
        pointer_path.write_bytes(json.dumps(
            forged, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))

        recovered = transaction.recover()
        self.assertFalse(recovered.ok)
        self.assertEqual(recovered.reasons, (st.POINTER_MISMATCH,))
        self.assertEqual(recovered.state, st.STATE_NEEDS_REVIEW)
        self.assertEqual(self.marker()["state"], st.STATE_NEEDS_REVIEW)
        with self.assertRaises(st.SlotTransactionError) as caught:
            transaction.rollback()
        self.assertEqual(caught.exception.reason, st.STATE_MISMATCH)

    def test_pointer_write_failure_reverts_directory_move(self):
        digest = self.write_source({"app.txt": b"revert me"})
        transaction = self.txn()
        self.assertTrue(transaction.stage(self.source, "slot-a", digest).ok)
        with mock.patch.object(
                st.SlotTransaction, "_write_pointer",
                side_effect=st.SlotTransactionError(st.ACTIVATION_FAILED)):
            result = transaction.activate()
        self.assertFalse(result.ok)
        self.assertEqual(result.reasons, (st.ACTIVATION_FAILED,))
        self.assertIsNone(self.pointer())
        self.assertEqual(self.marker()["state"], st.STATE_ABORTED)
        self.assertFalse(
            (self.root / st.DEPLOYMENTS_DIR / "slot-a").exists())
        staged = self.root / st.STAGING_DIR / f"slot-a-{digest[:12]}"
        self.assertEqual((staged / "app.txt").read_bytes(), b"revert me")

    def test_unsafe_source_symlink_and_bounds_fail_closed(self):
        digest = self.write_source({"app.txt": b"clean"})
        outside = self.source.parent / "outside.txt"
        outside.write_bytes(b"outside")
        (self.source / "link.txt").symlink_to(outside)
        with self.assertRaises(st.SlotTransactionError) as caught:
            st.digest_source(self.source)
        self.assertEqual(caught.exception.reason, st.UNSAFE_FILE)
        result = self.txn().stage(self.source, "slot-a", digest)
        self.assertFalse(result.ok)
        self.assertEqual(result.reasons, (st.UNSAFE_FILE,))
        self.assertIsNone(self.pointer())

        (self.source / "link.txt").unlink()
        (self.source / "oversize.bin").write_bytes(b"x" * (st.MAX_FILE_BYTES + 1))
        with self.assertRaises(st.SlotTransactionError) as caught:
            st.digest_source(self.source)
        self.assertEqual(caught.exception.reason, st.FILE_TOO_LARGE)

    def test_file_count_bound_is_enforced(self):
        files = {f"file-{index:03d}.txt": b"x" for index in range(st.MAX_FILES + 1)}
        with self.assertRaises(st.SlotTransactionError) as caught:
            self.write_source(files)
        self.assertEqual(caught.exception.reason, st.UNSAFE_FILE)

    def test_unsafe_slot_digest_and_root_inputs_are_rejected(self):
        digest = self.write_source({"app.txt": b"input guards"})
        transaction = self.txn()
        with self.assertRaises(st.SlotTransactionError) as caught:
            transaction.stage(self.source, "../escape", digest)
        self.assertEqual(caught.exception.reason, st.INVALID_SLOT)
        with self.assertRaises(st.SlotTransactionError) as caught:
            transaction.stage(self.source, "slot-a", "XYZ")
        self.assertEqual(caught.exception.reason, st.INVALID_DIGEST)
        self.assertFalse((self.root / st.MARKER_NAME).exists())

        link = self.source.parent / "linked-root"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(st.SlotTransactionError) as caught:
            st.SlotTransaction(link)
        self.assertEqual(caught.exception.reason, st.UNSAFE_ROOT)
        with self.assertRaises(st.SlotTransactionError) as caught:
            st.SlotTransaction(self.root / "absent-root")
        self.assertEqual(caught.exception.reason, st.UNSAFE_ROOT)

    def test_duplicate_stage_while_staged_is_refused(self):
        digest = self.write_source({"app.txt": b"once"})
        transaction = self.txn()
        self.assertTrue(transaction.stage(self.source, "slot-a", digest).ok)
        before = (self.root / st.MARKER_NAME).read_bytes()
        with self.assertRaises(st.SlotTransactionError) as caught:
            transaction.stage(self.source, "slot-b", digest)
        self.assertEqual(caught.exception.reason, st.STATE_MISMATCH)
        self.assertEqual((self.root / st.MARKER_NAME).read_bytes(), before)

    def test_cli_runs_full_lifecycle_and_reports_blocked_inputs(self):
        digest = self.write_source({"app.txt": b"cli payload"})

        def run(*arguments):
            output = io.StringIO()
            with redirect_stdout(output):
                code = st.main(list(arguments))
            return code, json.loads(output.getvalue())

        base = [
            "--root", str(self.root), "--source", str(self.source),
            "--slot", "slot-a", "--digest", digest,
        ]
        code, staged = run(*base, "stage")
        self.assertEqual(code, 0)
        self.assertEqual(staged["state"], st.STATE_STAGED)
        code, verified = run("--root", str(self.root), "verify")
        self.assertEqual(code, 0)
        self.assertEqual(verified["state"], st.STATE_STAGED)
        code, active = run("--root", str(self.root), "activate")
        self.assertEqual(code, 0)
        self.assertEqual(active["state"], st.STATE_ACTIVE)
        code, recovered = run("--root", str(self.root), "recover")
        self.assertEqual(code, 0)
        self.assertEqual(recovered["reasons"], [st.ACTIVE_CONFIRMED])
        code, rolled = run("--root", str(self.root), "rollback")
        self.assertEqual(code, 0)
        self.assertEqual(rolled["state"], st.STATE_ROLLED_BACK)
        code, settled = run("--root", str(self.root), "recover")
        self.assertEqual(code, 0)
        self.assertEqual(settled["state"], st.STATE_ROLLED_BACK)
        code, blocked = run(
            "--root", str(self.root / "missing"), "--source", str(self.source),
            "--slot", "slot-a", "--digest", digest, "stage")
        self.assertEqual(code, 2)
        self.assertEqual(blocked["reasons"], [st.UNSAFE_ROOT])


    def test_rollback_restart_recovers_and_stages_a_new_transaction(self):
        first = self.write_source({"app.txt": b"first"})
        transaction = self.txn()
        self.assertTrue(transaction.stage(self.source, "slot-a", first).ok)
        self.assertTrue(transaction.activate().ok)

        for child in self.source.iterdir():
            child.unlink()
        second = self.write_source({"app.txt": b"second"})
        self.assertTrue(transaction.stage(self.source, "slot-b", second).ok)
        self.assertTrue(transaction.activate().ok)
        self.assertTrue(transaction.rollback().ok)

        retained = self.pointer()
        self.assertEqual(retained["slot"], "slot-a")
        self.assertEqual(retained["manifest_digest"], first)
        settled = transaction.recover()
        self.assertTrue(settled.ok)
        self.assertEqual(settled.state, st.STATE_ROLLED_BACK)
        self.assertEqual(self.pointer(), retained)
        self.assertEqual(self.marker()["state"], st.STATE_ROLLED_BACK)

        for child in self.source.iterdir():
            child.unlink()
        third = self.write_source({"app.txt": b"third"})
        staged = transaction.stage(self.source, "slot-c", third)
        self.assertTrue(staged.ok)
        self.assertEqual(staged.state, st.STATE_STAGED)
        self.assertEqual(staged.manifest_digest, third)
        self.assertEqual(self.pointer(), retained)
        self.assertEqual(self.marker()["previous_slot"], "slot-a")
        self.assertEqual(self.marker()["previous_digest"], first)
        self.assertTrue(transaction.activate().ok)
        self.assertEqual(self.pointer()["slot"], "slot-c")
        self.assertTrue(transaction.rollback().ok)
        restored = self.pointer()
        self.assertEqual(restored["slot"], "slot-a")
        self.assertEqual(restored["manifest_digest"], first)
        self.assertGreater(restored["generation"], retained["generation"])

    def test_failed_second_stage_recovers_and_allows_a_new_stage(self):
        first = self.write_source({"app.txt": b"first"})
        transaction = self.txn()
        self.assertTrue(transaction.stage(self.source, "slot-a", first).ok)
        self.assertTrue(transaction.activate().ok)

        for child in self.source.iterdir():
            child.unlink()
        self.write_source({"app.txt": b"bad second payload"})
        failed = transaction.stage(self.source, "slot-b", "0" * 64)
        self.assertFalse(failed.ok)
        self.assertEqual(failed.reasons, (st.DIGEST_MISMATCH,))
        retained = self.pointer()
        self.assertEqual(retained["slot"], "slot-a")

        recovered = transaction.recover()
        self.assertTrue(recovered.ok)
        self.assertEqual(recovered.state, st.STATE_ABORTED)
        self.assertEqual(self.pointer(), retained)

        for child in self.source.iterdir():
            child.unlink()
        third = self.write_source({"app.txt": b"third"})
        staged = transaction.stage(self.source, "slot-c", third)
        self.assertTrue(staged.ok)
        self.assertEqual(staged.state, st.STATE_STAGED)
        self.assertEqual(staged.manifest_digest, third)
        self.assertEqual(self.pointer(), retained)
        self.assertEqual(self.marker()["previous_slot"], "slot-a")
        self.assertEqual(self.marker()["previous_digest"], first)
        self.assertTrue(transaction.activate().ok)
        self.assertEqual(self.pointer()["slot"], "slot-c")
        self.assertEqual(self.pointer()["manifest_digest"], third)


if __name__ == "__main__":
    unittest.main()
