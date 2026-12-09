"""Unittest coverage for the LacOS filesystem snapshot/restore executor.

All fixtures live in temporary directories supplied by the test itself; no
real host, deployment, immutable-system or live owner-data path is touched.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required
# Measured per site over three runs of this module at this tip (2026-12-04,
# loaded host): the slowest child took 1.65 s, the median child
# 0.90 s.  The bound is six times the median, never less than twice the
# slowest observation, rounded up to a 30 s multiple; the per-site table is
# pinned in tests/test_c100_subprocess_bounds.py (MEASUREMENTS).
CHILD_TIMEOUT_SECONDS = 30

from canopy_features.backup_recovery import checkpoint, snapshot_executor
from canopy_features.backup_recovery.contract import (
    DEPLOYMENT_CHANGED,
    INTEGRITY_FAILED,
    OWNER_DATA_CONFLICT,
    PROVENANCE_MISMATCH,
    BackupRecoveryError,
    ProvenanceRecord,
    SourceSpec,
    build_plan,
    canonical_bytes,
    digest_bytes,
    parse_bounded_document,
)
from canopy_features.backup_recovery.integrity import UNSAFE_PATH
from canopy_features.backup_recovery.restore import (
    ROLLBACK_IN_FLIGHT,
    ROLLBACK_NOT_PINNED,
    TARGET_NOT_CONTAINED,
    RollbackCheckpointView,
)
from canopy_features.backup_recovery.snapshot_executor import (
    COPY_FAILED,
    FAILED,
    MANIFEST_DIGEST_NAME,
    MANIFEST_INVALID,
    MANIFEST_NAME,
    REFUSE,
    SNAPSHOT_IN_PROGRESS,
    SnapshotExecutor,
)

DEPLOYMENT, CAPTURED = "deploy_one", "2026-11-28T00:00:00Z"


class SnapshotExecutorTests(unittest.TestCase):
    def _fixture(self, *, max_snapshots=4):
        temporary = tempfile.TemporaryDirectory(prefix="agent56-lacos-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        source, store = root / "source", root / "store"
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
        executor = SnapshotExecutor(store, source, max_snapshots=max_snapshots)
        return root, source, store, plan, provenance, executor

    def _refusing_cli(self, store, *arguments):
        """Run a subcommand and prove the CLI fails closed with bounded JSON."""
        module, env = "canopy_features.backup_recovery.snapshot_executor", dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        completed = run_required(
            [sys.executable, "-m", module, "--store", str(store), *arguments],
            CHILD_TIMEOUT_SECONDS, label="snapshot_executor refusing CLI",
            cwd=str(Path(__file__).resolve().parents[1]), env=env)
        self.assertNotEqual(0, completed.returncode, completed.stdout)
        self.assertNotIn("Traceback", completed.stderr)
        self.assertLessEqual(len(completed.stdout), 4096, completed.stdout)
        payload = json.loads(completed.stdout)
        self.assertEqual(REFUSE, payload["status"], payload)
        self.assertIn(MANIFEST_INVALID, payload["reasons"], payload)
        return payload

    def test_create_verify_and_staged_restore_success(self):
        root, source, store, plan, provenance, executor = self._fixture()
        created = executor.create("snap001", plan, provenance, DEPLOYMENT)
        self.assertTrue(created.ok, created)
        self.assertEqual((), created.pruned)
        self.assertEqual(("snap001",), executor.list())

        checked = executor.verify("snap001")
        self.assertTrue(checked.verified, checked.reasons)
        self.assertIsNotNone(checked.record)
        self.assertIsNotNone(checked.checkpoint)
        self.assertEqual(plan.digest(), checked.record.manifest.plan_digest)
        self.assertTrue(checked.checkpoint.sealed)

        outcome = executor.restore("snap001", "stage_one", DEPLOYMENT)
        self.assertTrue(outcome.applied, outcome)
        self.assertEqual("restore/stage_one", outcome.target_root)
        stage = store / "restore" / "stage_one"
        for name in ("notes.txt", "settings.cfg"):
            self.assertEqual((source / name).read_bytes(), (stage / name).read_bytes())
        self.assertIn("REVIEW_REQUIRED before any promotion", outcome.steps)

    def test_corrupt_payload_digest_refuses_restore(self):
        root, source, store, plan, provenance, executor = self._fixture()
        executor.create("snap001", plan, provenance, DEPLOYMENT)
        target = store / "snapshots" / "snap001" / "files" / "notes.txt"
        target.write_bytes(b"tampered bytes\n")

        checked = executor.verify("snap001")
        self.assertEqual(REFUSE, checked.status)
        self.assertEqual(("notes",), checked.mismatches)
        self.assertEqual((), checked.reasons)
        outcome = executor.restore("snap001", "stage_one", DEPLOYMENT)
        self.assertEqual(REFUSE, outcome.status)
        self.assertIn(INTEGRITY_FAILED, outcome.reasons)
        self.assertFalse((store / "restore" / "stage_one").exists())

    def test_missing_file_refuses_restore(self):
        root, source, store, plan, provenance, executor = self._fixture()
        executor.create("snap001", plan, provenance, DEPLOYMENT)
        (store / "snapshots" / "snap001" / "files" / "settings.cfg").unlink()

        checked = executor.verify("snap001")
        self.assertEqual(REFUSE, checked.status)
        self.assertIn("MISSING", checked.reasons)
        outcome = executor.restore("snap001", "stage_one", DEPLOYMENT)
        self.assertEqual(REFUSE, outcome.status)
        self.assertFalse((store / "restore" / "stage_one").exists())

    def test_corrupt_manifest_sidecar_refuses(self):
        root, source, store, plan, provenance, executor = self._fixture()
        executor.create("snap001", plan, provenance, DEPLOYMENT)
        sidecar = store / "snapshots" / "snap001" / MANIFEST_DIGEST_NAME
        sidecar.write_bytes(b"0" * 64 + b"\n")
        checked = executor.verify("snap001")
        self.assertEqual(REFUSE, checked.status)
        self.assertIn(MANIFEST_INVALID, checked.reasons)

    def test_tampered_checkpoint_refuses_on_mismatch(self):
        root, source, store, plan, provenance, executor = self._fixture()
        executor.create("snap001", plan, provenance, DEPLOYMENT)
        path = (store / "snapshots" / "snap001" / "state"
                / checkpoint.CHECKPOINT_NAME)
        document = parse_bounded_document(path.read_bytes())
        document["deployment_id"] = "deploy_two"
        path.write_bytes(canonical_bytes(document))

        checked = executor.verify("snap001")
        self.assertEqual(REFUSE, checked.status)
        self.assertIn(INTEGRITY_FAILED, checked.reasons)
        self.assertIn(PROVENANCE_MISMATCH, checked.reasons)
        outcome = executor.restore("snap001", "stage_one", DEPLOYMENT)
        self.assertEqual(REFUSE, outcome.status)
        self.assertFalse((store / "restore" / "stage_one").exists())

    def test_interrupted_snapshot_is_visible_abortable_and_never_published(self):
        root, source, store, plan, provenance, executor = self._fixture()
        original, calls = snapshot_executor._copy_file_into, []

        def fail_on_second(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise BackupRecoveryError("simulated interruption")
            return original(*args, **kwargs)

        # A killed process cannot run the cleanup handler: keep the staged
        # directory to prove the restart path detects and refuses it.
        with mock.patch.object(SnapshotExecutor, "_abort", lambda _self, _sid: None), \
                mock.patch.object(snapshot_executor, "_copy_file_into",
                                  fail_on_second):
            failed = executor.create("snap001", plan, provenance, DEPLOYMENT)
        self.assertEqual(FAILED, failed.status)
        self.assertIn(COPY_FAILED, failed.reasons)
        self.assertEqual(("snap001",), executor.in_progress())
        self.assertEqual((), executor.list())
        self.assertFalse((store / "snapshots" / "snap001").exists())

        refused = executor.create("snap002", plan, provenance, DEPLOYMENT)
        self.assertEqual(REFUSE, refused.status)
        self.assertIn(SNAPSHOT_IN_PROGRESS, refused.reasons)

        aborted = executor.abort_interrupted("snap001")
        self.assertTrue(aborted.ok)
        self.assertEqual((), executor.in_progress())
        recovered = executor.create("snap001", plan, provenance, DEPLOYMENT)
        self.assertTrue(recovered.ok, recovered)
        self.assertTrue(executor.verify("snap001").verified)

    def test_atomic_manifest_write_failure_publishes_nothing(self):
        root, source, store, plan, provenance, executor = self._fixture()
        original = snapshot_executor._atomic_write_bytes

        def fail_on_sidecar(path, payload):
            if path.name == MANIFEST_DIGEST_NAME:
                raise OSError("simulated crash before digest publish")
            return original(path, payload)

        with mock.patch.object(snapshot_executor, "_atomic_write_bytes", fail_on_sidecar):
            failed = executor.create("snap001", plan, provenance, DEPLOYMENT)
        self.assertEqual(FAILED, failed.status)
        self.assertEqual((), executor.in_progress())
        self.assertEqual((), executor.list())
        snapshot_dir = store / "snapshots" / "snap001"
        self.assertFalse(snapshot_dir.exists())
        self.assertFalse((store / "snapshots" / ".in_progress-snap001").exists())
        self.assertFalse((store / "snapshots" / (".canopy-snapshot-" + MANIFEST_NAME)).exists())

    def test_rollback_view_refuses_create_and_staged_restore(self):
        root, source, store, plan, provenance, executor = self._fixture()
        unpinned = RollbackCheckpointView(
            "deploy_previous", "a" * 64, False, CAPTURED)
        refused = executor.create(
            "snap001", plan, provenance, DEPLOYMENT, rollback_view=unpinned)
        self.assertEqual(REFUSE, refused.status)
        self.assertIn(ROLLBACK_NOT_PINNED, refused.reasons)
        self.assertEqual((), executor.list())

        pinned = replace(unpinned, pinned=True)
        self.assertTrue(executor.create(
            "snap001", plan, provenance, DEPLOYMENT, rollback_view=pinned).ok)
        outcome = executor.restore(
            "snap001", "stage_one", DEPLOYMENT, rollback_view=unpinned)
        self.assertEqual(REFUSE, outcome.status)
        self.assertIn(ROLLBACK_NOT_PINNED, outcome.reasons)
        self.assertFalse((store / "restore" / "stage_one").exists())

    def test_retention_prunes_oldest_verified_snapshots(self):
        root, source, store, plan, provenance, executor = self._fixture(
            max_snapshots=2)
        results = []
        for snapshot_id, captured in (
                ("snap_a", "2026-11-28T00:00:00Z"),
                ("snap_b", "2026-11-28T00:01:00Z"),
                ("snap_c", "2026-11-28T00:02:00Z")):
            record = replace(provenance, captured_at=captured)
            result = executor.create(snapshot_id, plan, record, DEPLOYMENT)
            self.assertTrue(result.ok, result)
            results.append(result)
        self.assertEqual(("snap_b", "snap_c"), executor.list())
        self.assertEqual(("snap_a",), results[-1].pruned)
        self.assertFalse((store / "snapshots" / "snap_a").exists())
        self.assertTrue(executor.verify("snap_c").verified)
        outcome = executor.restore("snap_c", "stage_one", DEPLOYMENT)
        self.assertTrue(outcome.applied, outcome)

    def test_deployment_changed_refuses_restore(self):
        root, source, store, plan, provenance, executor = self._fixture()
        executor.create("snap001", plan, provenance, DEPLOYMENT)
        outcome = executor.restore("snap001", "stage_one", "deploy_two")
        self.assertEqual(REFUSE, outcome.status)
        self.assertIn(DEPLOYMENT_CHANGED, outcome.reasons)
        self.assertFalse((store / "restore" / "stage_one").exists())

    def test_existing_target_requires_explicit_acknowledgement(self):
        root, source, store, plan, provenance, executor = self._fixture()
        executor.create("snap001", plan, provenance, DEPLOYMENT)
        blocked = executor.restore(
            "snap001", "stage_one", DEPLOYMENT, existing_targets=("notes",))
        self.assertEqual(REFUSE, blocked.status)
        self.assertIn(OWNER_DATA_CONFLICT, blocked.reasons)
        allowed = executor.restore(
            "snap001", "stage_two", DEPLOYMENT, existing_targets=("notes",),
            acked_targets=("notes",))
        self.assertTrue(allowed.applied, allowed)
        self.assertEqual(
            b"owner notes, version 1\n",
            (store / "restore" / "stage_two" / "notes.txt").read_bytes())

    def test_hostile_paths_and_types_fail_closed(self):
        root, source, store, plan, provenance, executor = self._fixture()
        with self.assertRaises(BackupRecoveryError):
            executor.create("Snap001", plan, provenance, DEPLOYMENT)
        with self.assertRaises(BackupRecoveryError):
            SnapshotExecutor(store, source, max_snapshots=True)
        self.assertTrue(executor.create(
            "snap001", plan, provenance, DEPLOYMENT).ok)
        escaped = executor.restore("snap001", "../escape", DEPLOYMENT)
        self.assertEqual(REFUSE, escaped.status)
        self.assertIn(TARGET_NOT_CONTAINED, escaped.reasons)

        (source / "alias.txt").symlink_to(source / "notes.txt")
        alias_plan = build_plan("alias_set", DEPLOYMENT, (
            SourceSpec("alias", "alias.txt", "owner_data"),))
        refused = executor.create("snap002", alias_plan,
                                  replace(provenance, plan_id="alias_set"),
                                  DEPLOYMENT)
        self.assertEqual(REFUSE, refused.status)
        self.assertIn(UNSAFE_PATH, refused.reasons)
        self.assertEqual(("snap001",), executor.list())

    def test_untrusted_checkpoint_state_is_refused(self):
        root, source, store, plan, provenance, executor = self._fixture()
        executor.create("snap001", plan, provenance, DEPLOYMENT)
        state = store / "snapshots" / "snap001" / "state"
        journal = checkpoint.CheckpointJournal(state)
        journal.mark_rollback("deploy_previous")
        checked = executor.verify("snap001")
        self.assertEqual(REFUSE, checked.status)
        self.assertIn(ROLLBACK_IN_FLIGHT, checked.reasons)
        outcome = executor.restore("snap001", "stage_one", DEPLOYMENT)
        self.assertEqual(REFUSE, outcome.status)
        self.assertFalse((store / "restore" / "stage_one").exists())

    def test_cli_roundtrip(self):
        root, source, store, plan, provenance, executor = self._fixture()
        root_str, plan_path, provenance_path = (
            str(root),
            root / "plan.json",
            root / "provenance.json",
        )
        plan_path.write_text(json.dumps(plan.to_document()), encoding="utf-8")
        provenance_path.write_text(
            json.dumps(provenance.to_document()), encoding="utf-8")
        module, env = "canopy_features.backup_recovery.snapshot_executor", dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])

        def run(*arguments):
            completed = run_required(
                [sys.executable, "-m", module, "--store", str(store), *arguments],
                CHILD_TIMEOUT_SECONDS,
                label="snapshot_executor " + (arguments[0] if arguments else "cli"),
                cwd=str(Path(__file__).resolve().parents[1]), env=env)
            self.assertEqual(0, completed.returncode, completed.stderr)
            return json.loads(completed.stdout)

        created = run("create", "--source", str(source), "--snapshot-id",
                      "snap001", "--plan", str(plan_path), "--provenance",
                      str(provenance_path), "--deployment", DEPLOYMENT)
        self.assertEqual("OK", created["status"])
        self.assertEqual("OK", run("verify", "--snapshot-id", "snap001")["status"])
        self.assertEqual(
            ["snap001"], run("list")["snapshots"])
        restored = run("restore", "--snapshot-id", "snap001", "--restore-name",
                       "stage_one", "--deployment", DEPLOYMENT)
        self.assertEqual("OK", restored["status"])
        self.assertEqual(
            b"owner notes, version 1\n",
            (store / "restore" / "stage_one" / "notes.txt").read_bytes())

    def test_non_ascii_sidecar_refuses_verify_restore_and_cli(self):
        root, source, store, plan, provenance, executor = self._fixture()
        self.assertTrue(executor.create(
            "snap001", plan, provenance, DEPLOYMENT).ok)
        sidecar = store / "snapshots" / "snap001" / MANIFEST_DIGEST_NAME
        sidecar.write_bytes(b"\xff" * 8)

        checked = executor.verify("snap001")
        self.assertEqual(REFUSE, checked.status)
        self.assertEqual((MANIFEST_INVALID,), checked.reasons)
        self.assertIsNone(checked.record)

        outcome = executor.restore("snap001", "stage_one", DEPLOYMENT)
        self.assertEqual(REFUSE, outcome.status)
        self.assertIn(MANIFEST_INVALID, outcome.reasons)
        self.assertFalse((store / "restore" / "stage_one").exists())
        self.assertEqual((), executor.list())
        pruned = executor.prune()
        self.assertEqual(REFUSE, pruned.status)
        self.assertEqual((), pruned.pruned)

        for payload in (
                self._refusing_cli(store, "verify", "--snapshot-id", "snap001"),
                self._refusing_cli(store, "restore", "--snapshot-id", "snap001",
                                   "--restore-name", "stage_cli",
                                   "--deployment", DEPLOYMENT)):
            self.assertNotIn("Unicode", " ".join(payload["reasons"]))

    def test_surrogate_identifier_refuses_verify_restore_and_cli(self):
        root, source, store, plan, provenance, executor = self._fixture()
        self.assertTrue(executor.create(
            "snap001", plan, provenance, DEPLOYMENT).ok)
        snapshot_dir = store / "snapshots" / "snap001"
        document = parse_bounded_document(
            (snapshot_dir / MANIFEST_NAME).read_bytes())
        document["snapshot_id"] = "\ud800bad"
        tampered = canonical_bytes(document)
        (snapshot_dir / MANIFEST_NAME).write_bytes(tampered)
        (snapshot_dir / MANIFEST_DIGEST_NAME).write_bytes(
            (digest_bytes(tampered) + "\n").encode("ascii"))

        checked = executor.verify("snap001")
        self.assertEqual(REFUSE, checked.status)
        self.assertEqual((MANIFEST_INVALID,), checked.reasons)
        self.assertIsNone(checked.record)

        outcome = executor.restore("snap001", "stage_one", DEPLOYMENT)
        self.assertEqual(REFUSE, outcome.status)
        self.assertIn(MANIFEST_INVALID, outcome.reasons)
        self.assertFalse((store / "restore" / "stage_one").exists())
        self.assertEqual((), executor.list())
        pruned = executor.prune()
        self.assertEqual(REFUSE, pruned.status)
        self.assertEqual((), pruned.pruned)

        for payload in (
                self._refusing_cli(store, "verify", "--snapshot-id", "snap001"),
                self._refusing_cli(store, "restore", "--snapshot-id", "snap001",
                                   "--restore-name", "stage_cli",
                                   "--deployment", DEPLOYMENT)):
            self.assertNotIn("ud800", json.dumps(payload).lower())

        # A surrogate caller identifier also fails closed in the in-process CLI.
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = snapshot_executor.main(
                ["--store", str(store), "verify", "--snapshot-id", "\ud800bad"])
        self.assertEqual(1, code)
        self.assertLessEqual(len(buffer.getvalue()), 4096)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(REFUSE, payload["status"])
        self.assertIn(MANIFEST_INVALID, payload["reasons"])


if __name__ == "__main__":
    unittest.main()
