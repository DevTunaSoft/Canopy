"""Single-writer lock regression tests for the LacOS snapshot executor.

The store lock is one O_EXCL file at the store root. Mutating entry points take
it and fail closed with BLOCKED while it is held; read-only entry points ignore
it; only ``recover_lock`` clears a stale lock, and only when the caller supplies
the exact owner nonce recorded in that lock.

Every fixture lives in a temporary directory created by the test. The tests are
deterministic and use no threads: contention is simulated by writing the lock
file directly, and lock ownership during a mutation is observed from an
injected hook.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from canopy_features.backup_recovery import snapshot_executor
from canopy_features.backup_recovery.contract import (
    BLOCKED,
    OK,
    BackupRecoveryError,
    ProvenanceRecord,
    SourceSpec,
    build_plan,
    canonical_bytes,
)
from canopy_features.backup_recovery.snapshot_executor import (
    FAILED,
    SnapshotExecutor,
)

# Pinned literals: a renamed constant must not silently change the on-disk lock
# name or the refusal tokens that operators and callers branch on.
LOCK_NAME = ".snapshot_executor.lock"
CONCURRENT_OWNER = "concurrent-snapshot-owner"
STALE_NONCE = "stale-owner-nonce"
OWNER_NONCE = "nonce-" + "5e" * 16
FOREIGN_NONCE = "nonce-" + "ab" * 16
NONCE_BYTES = re.compile(rb"nonce-[0-9a-f]{32}")

DEPLOYMENT = "deploy_one"
CAPTURED = "2026-11-28T00:00:00Z"
MUTATING = ("create", "restore", "prune", "abort_interrupted",
            "cli_create", "cli_restore", "cli_prune")


class SnapshotStoreLockTests(unittest.TestCase):
    def _fixture(self):
        temporary = tempfile.TemporaryDirectory(prefix="h6-snapshot-lock-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        source = root / "source"
        store = root / "store"
        source.mkdir()
        store.mkdir()
        (source / "notes.txt").write_bytes(b"owner notes, version 1\n")
        (source / "settings.cfg").write_bytes(b"[main]\nmode=synthetic\n")
        plan = build_plan("daily_set", DEPLOYMENT, (
            SourceSpec("notes", "notes.txt", "owner_data"),
            SourceSpec("settings", "settings.cfg", "versioned_state"),
        ))
        provenance = ProvenanceRecord(
            "daily_set", DEPLOYMENT, "SYNTHETIC", CAPTURED, "synthetic fixture")
        executor = SnapshotExecutor(store, source, max_snapshots=4)
        return root, source, store, plan, provenance, executor

    @staticmethod
    def _lock_doc(nonce, owner="snapshot-executor"):
        return canonical_bytes({"schema": 1, "owner": owner, "nonce": nonce})

    @staticmethod
    def _held(store):
        """True only while the lock file exists and carries an owner nonce."""
        path = store / LOCK_NAME
        return path.is_file() and NONCE_BYTES.search(path.read_bytes()) is not None

    @staticmethod
    def _store_digest(store):
        """SHA-256 over every directory and file path and every file byte."""
        rows = []
        for current, dirnames, filenames in os.walk(store):
            base = Path(current)
            for name in dirnames:
                rows.append("D " + (base / name).relative_to(store).as_posix())
            for name in filenames:
                path = base / name
                rows.append("F %s %s" % (
                    path.relative_to(store).as_posix(),
                    hashlib.sha256(path.read_bytes()).hexdigest()))
        return hashlib.sha256("\n".join(sorted(rows)).encode("utf-8")).hexdigest()

    def _publish(self, executor, plan, provenance, snapshot_id):
        result = executor.create(snapshot_id, plan, provenance, DEPLOYMENT)
        self.assertTrue(result.ok, result)

    def _leave_in_progress(self, executor, plan, provenance, snapshot_id):
        """Simulate a killed writer: a staged directory with no cleanup run."""
        original = snapshot_executor._copy_file_into
        calls = []

        def fail_on_second(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise BackupRecoveryError("simulated interruption")
            return original(*args, **kwargs)

        with mock.patch.object(SnapshotExecutor, "_abort", lambda _self, _sid: None), \
                mock.patch.object(snapshot_executor, "_copy_file_into", fail_on_second):
            failed = executor.create(snapshot_id, plan, provenance, DEPLOYMENT)
        self.assertEqual(FAILED, failed.status, failed)

    def _prepare(self, operation, executor, plan, provenance):
        """Put the store into the state each mutating entry point needs."""
        if operation in ("restore", "cli_restore"):
            self._publish(executor, plan, provenance, "snap001")
        elif operation in ("prune", "cli_prune"):
            self._publish(executor, plan, provenance, "snap001")
            self._publish(executor, plan, provenance, "snap002")
        elif operation == "abort_interrupted":
            self._leave_in_progress(executor, plan, provenance, "snap001")

    @staticmethod
    def _cli(store, *arguments):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = snapshot_executor.main(["--store", str(store), *arguments])
        payload = json.loads(buffer.getvalue())
        return payload["status"], tuple(payload["reasons"]), code

    def _invoke(self, operation, root, source, store, plan, provenance, executor):
        """Call one entry point; return (status, reasons, exit_code or None)."""
        if operation == "create":
            result = executor.create("snap001", plan, provenance, DEPLOYMENT)
            return result.status, result.reasons, None
        if operation == "restore":
            outcome = executor.restore("snap001", "stage_one", DEPLOYMENT)
            return outcome.status, outcome.reasons, None
        if operation == "prune":
            result = executor.prune(max_snapshots=1)
            return result.status, result.reasons, None
        if operation == "abort_interrupted":
            result = executor.abort_interrupted("snap001")
            return result.status, result.reasons, None
        if operation == "cli_create":
            plan_path = root / "plan.json"
            provenance_path = root / "provenance.json"
            plan_path.write_text(json.dumps(plan.to_document()), encoding="utf-8")
            provenance_path.write_text(
                json.dumps(provenance.to_document()), encoding="utf-8")
            return self._cli(
                store, "create", "--source", str(source), "--snapshot-id",
                "snap001", "--plan", str(plan_path), "--provenance",
                str(provenance_path), "--deployment", DEPLOYMENT)
        if operation == "cli_restore":
            return self._cli(
                store, "restore", "--snapshot-id", "snap001", "--restore-name",
                "stage_one", "--deployment", DEPLOYMENT)
        if operation == "cli_prune":
            return self._cli(store, "prune", "--max-snapshots", "1")
        raise AssertionError("unknown operation " + operation)

    # -- (1) contention: every mutating entry point fails closed ----------
    def test_pre_created_lock_blocks_every_mutating_entry_point(self):
        for lock_bytes in (b"99999", self._lock_doc(FOREIGN_NONCE)):
            for operation in MUTATING:
                with self.subTest(operation=operation, lock=lock_bytes):
                    root, source, store, plan, provenance, executor = self._fixture()
                    self._prepare(operation, executor, plan, provenance)
                    (store / LOCK_NAME).write_bytes(lock_bytes)
                    before = self._store_digest(store)

                    status, reasons, code = self._invoke(
                        operation, root, source, store, plan, provenance, executor)

                    self.assertEqual(BLOCKED, status, reasons)
                    self.assertIn(CONCURRENT_OWNER, reasons)
                    if code is not None:
                        self.assertEqual(1, code)
                    self.assertEqual(before, self._store_digest(store))
                    self.assertEqual(lock_bytes, (store / LOCK_NAME).read_bytes())

    # -- (2) the lock is held during the mutation and removed afterwards ---
    def test_mutations_hold_the_lock_while_running_and_release_it_on_success(self):
        for operation in ("create", "restore", "prune", "abort_interrupted"):
            with self.subTest(operation=operation):
                root, source, store, plan, provenance, executor = self._fixture()
                self._prepare(operation, executor, plan, provenance)
                seen = []
                if operation in ("create", "restore"):
                    original = snapshot_executor._copy_file_into

                    def spy_copy(*args, **kwargs):
                        seen.append(self._held(store))
                        return original(*args, **kwargs)

                    patch = mock.patch.object(
                        snapshot_executor, "_copy_file_into", spy_copy)
                elif operation == "prune":
                    original_remove = SnapshotExecutor._remove

                    def spy_remove(instance, path):
                        seen.append(self._held(store))
                        return original_remove(instance, path)

                    patch = mock.patch.object(SnapshotExecutor, "_remove", spy_remove)
                else:
                    original_abort = SnapshotExecutor._abort

                    def spy_abort(instance, snapshot_id):
                        seen.append(self._held(store))
                        return original_abort(instance, snapshot_id)

                    patch = mock.patch.object(SnapshotExecutor, "_abort", spy_abort)

                with patch:
                    status, reasons, _code = self._invoke(
                        operation, root, source, store, plan, provenance, executor)

                self.assertEqual(OK, status, reasons)
                self.assertTrue(seen, "no mutation hook ran")
                self.assertTrue(all(seen), seen)
                self.assertFalse((store / LOCK_NAME).exists())

    # -- (2b) an injected exception still releases the lock ----------------
    def test_injected_fault_still_releases_the_lock(self):
        for operation in ("create", "restore", "prune", "abort_interrupted"):
            with self.subTest(operation=operation):
                root, source, store, plan, provenance, executor = self._fixture()
                self._prepare(operation, executor, plan, provenance)
                seen = []

                def fault(*_args, **_kwargs):
                    seen.append(self._held(store))
                    raise RuntimeError("injected fault")

                if operation == "prune":
                    patch = mock.patch.object(SnapshotExecutor, "_remove", fault)
                elif operation == "abort_interrupted":
                    patch = mock.patch.object(SnapshotExecutor, "_abort", fault)
                else:
                    patch = mock.patch.object(
                        snapshot_executor, "_copy_file_into", fault)
                with patch:
                    with self.assertRaises(RuntimeError):
                        self._invoke(operation, root, source, store, plan,
                                     provenance, executor)

                self.assertEqual([True], seen)
                self.assertFalse((store / LOCK_NAME).exists())

    # -- (3) read-only entry points do not take the lock --------------------
    def test_read_only_entry_points_work_while_the_lock_is_held(self):
        root, source, store, plan, provenance, executor = self._fixture()
        self._publish(executor, plan, provenance, "snap001")
        lock_bytes = self._lock_doc(FOREIGN_NONCE)
        (store / LOCK_NAME).write_bytes(lock_bytes)

        self.assertEqual(("snap001",), executor.list())
        self.assertTrue(executor.verify("snap001").verified)
        self.assertEqual((), executor.in_progress())
        self.assertEqual(lock_bytes, (store / LOCK_NAME).read_bytes())

    # -- (4) a stale lock is cleared only by its exact owner nonce ----------
    def test_stale_lock_is_cleared_only_by_its_exact_owner_nonce(self):
        root, source, store, plan, provenance, executor = self._fixture()
        lock = store / LOCK_NAME
        lock_bytes = self._lock_doc(OWNER_NONCE)
        lock.write_bytes(lock_bytes)

        for wrong in ("nonce-" + "0" * 32, OWNER_NONCE.upper(),
                      OWNER_NONCE[:-1], "not-a-nonce", "", None):
            with self.subTest(wrong=wrong):
                refused = executor.recover_lock(wrong)
                self.assertEqual(BLOCKED, refused.status)
                self.assertIn(STALE_NONCE, refused.reasons)
                self.assertEqual(lock_bytes, lock.read_bytes())

        # A lock that is not this executor's document, or is unparseable,
        # is never rotated even when the nonce string itself matches.
        for other in (self._lock_doc(OWNER_NONCE, owner="someone-else"), b"99999"):
            with self.subTest(content=other):
                lock.write_bytes(other)
                refused = executor.recover_lock(OWNER_NONCE)
                self.assertEqual(BLOCKED, refused.status)
                self.assertIn(STALE_NONCE, refused.reasons)
                self.assertEqual(other, lock.read_bytes())

        lock.write_bytes(lock_bytes)
        blocked = executor.create("snap001", plan, provenance, DEPLOYMENT)
        self.assertEqual(BLOCKED, blocked.status, blocked)
        self.assertIn(CONCURRENT_OWNER, blocked.reasons)

        cleared = executor.recover_lock(OWNER_NONCE)
        self.assertEqual(OK, cleared.status, cleared)
        self.assertEqual((), cleared.reasons)
        self.assertFalse(lock.exists())
        self.assertEqual(OK, executor.recover_lock(OWNER_NONCE).status)
        self.assertEqual(OK, executor.create("snap001", plan, provenance,
                                             DEPLOYMENT).status)

    # -- (4b) release never deletes a lock another owner has taken over ----
    def test_release_never_removes_a_lock_taken_over_by_another_owner(self):
        root, source, store, plan, provenance, executor = self._fixture()
        takeover = self._lock_doc(FOREIGN_NONCE)
        original = snapshot_executor._copy_file_into
        seen = []

        def take_over(*args, **kwargs):
            seen.append(self._held(store))
            (store / LOCK_NAME).write_bytes(takeover)
            return original(*args, **kwargs)

        with mock.patch.object(snapshot_executor, "_copy_file_into", take_over):
            executor.create("snap001", plan, provenance, DEPLOYMENT)

        self.assertTrue(seen and seen[0], seen)
        self.assertEqual(takeover, (store / LOCK_NAME).read_bytes())

    # -- (4c) the CLI recovery path requires the exact nonce ----------------
    def test_cli_recover_lock_requires_the_exact_owner_nonce(self):
        root, source, store, plan, provenance, executor = self._fixture()
        lock = store / LOCK_NAME
        lock.write_bytes(self._lock_doc(OWNER_NONCE))

        status, reasons, code = self._cli(
            store, "recover-lock", "--owner-nonce", "nonce-" + "0" * 32)
        self.assertEqual((BLOCKED, 1), (status, code))
        self.assertIn(STALE_NONCE, reasons)
        self.assertTrue(lock.exists())

        status, reasons, code = self._cli(
            store, "recover-lock", "--owner-nonce", OWNER_NONCE)
        self.assertEqual((OK, 0), (status, code))
        self.assertEqual((), reasons)
        self.assertFalse(lock.exists())


if __name__ == "__main__":
    unittest.main()
