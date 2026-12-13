"""CI-visible tests for the caller-rooted immutable install/rollback executor.

Every byte is SYNTHETIC: tiny canonical files under TemporaryDirectory roots.
No host installer, signature verifier, guest, process, socket, VM or approval is
involved.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from canopy_features.atomic_updates import slot_transaction as _slot_module
from canopy_features.backup_recovery import contract as _contract
from canopy_features.backup_recovery import snapshot_executor as _snapshot_module
from canopy_features.backup_recovery.contract import (
    ProvenanceRecord,
    SourceSpec,
    build_plan,
    canonical_bytes,
    digest_bytes,
)
from canopy_features.software_sources import capability_manifest as _caps
import canopy_features.immutable_install.executor as executor_module
from canopy_features.immutable_install.executor import (
    ImmutableInstallError,
    ImmutableInstallExecutor,
    InstallBundle,
    SCHEMA,
    digest_install_source,
    install_key,
    main,
)
from tests.subtest_tables_support import assert_rows

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ECOSYSTEM = "flatpak_flathub"
GRANTS = ("install", "permissions")
DEPLOYMENT = "dep-001"
PLAN_ID = "plan_0001"
MODULE = "canopy_features.immutable_install.executor"
WORKTREE = Path(__file__).resolve().parents[1]


def _health_document(status: str = "HEALTHY", *, grants=GRANTS,
                     guest_acceptance: str = "NOT_RUN",
                     probe_digest: str = "ef" * 32) -> dict:
    return {
        "schema": SCHEMA,
        "generation": 3,
        "run_id": "run-" + "a" * 28,
        "snapshot_digest": "ab" * 32,
        "index_digest": "cd" * 32,
        "probe_digest": probe_digest,
        "ecosystems": {
            name: {
                "status": status if name == ECOSYSTEM else "QUARANTINED",
                "grants": list(grants) if name == ECOSYSTEM else [],
                "decision_digest": "01" * 32,
            }
            for name in _caps.ECOSYSTEM_IDS
        },
        "guest_acceptance": guest_acceptance,
    }


def _write_document(path: Path, document: dict) -> None:
    path.write_bytes(canonical_bytes(document))


def _read_document(path: Path) -> dict:
    return json.loads(path.read_bytes().decode("utf-8"))


def _tree_bytes(root: Path) -> dict:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


class World:
    """One synthetic caller-owned world rooted under a temporary directory."""

    def __init__(self, base: Path, *, version: str = "v1.2.0",
                 install_id: str = "inst-calc-001", payload: bytes = b"payload-1"):
        self.base = base
        self.root = base / "root"
        self.health = base / "health"
        self.bundle = base / "bundle"
        self.data = base / "data"
        for path in (self.root, self.health, self.bundle, self.data):
            path.mkdir(parents=True, exist_ok=True)
        self.write_health()
        (self.bundle / "app.txt").write_bytes(payload)
        (self.data / "settings.txt").write_bytes(b"setting=one")
        (self.data / "notes.txt").write_bytes(b"note=one")
        self.digest = digest_install_source(self.bundle)
        self.bundle_record = InstallBundle(
            install_id, version, ECOSYSTEM, self.bundle, self.digest, GRANTS)
        self.plan = build_plan(
            PLAN_ID, DEPLOYMENT,
            [SourceSpec("settings", "settings.txt", "owner_data"),
             SourceSpec("notes", "notes.txt", "versioned_state")],
            "synthetic")
        self.provenance = ProvenanceRecord(
            PLAN_ID, DEPLOYMENT, "SYNTHETIC", "2026-11-28T00:00:00Z", "synthetic")

    def write_health(self, document: dict = None) -> None:
        _write_document(self.health / "active_health.json",
                        document if document is not None else _health_document())

    def executor(self, cls=ImmutableInstallExecutor):
        return cls(self.root, self.health)

    def adopt(self, other: "World") -> "World":
        """Reuse ``other``'s durable root and health: same host, next version."""
        self.root, self.health = other.root, other.health
        return self

    def prepare(self, ex=None, *, bundle=None, data_root=None):
        ex = ex or self.executor()
        result = ex.prepare(bundle or self.bundle_record, self.plan,
                            self.provenance, data_root or self.data, DEPLOYMENT)
        return ex, result

    def staged(self, ex=None):
        """prepare and checkpoint; the caller asserts each outcome."""
        ex, prepared = self.prepare(ex)
        return ex, prepared, ex.checkpoint(prepared.token)

    def lifecycle(self, ex=None):
        """prepare, checkpoint and activate; the caller asserts each outcome."""
        ex, prepared, checkpointed = self.staged(ex)
        return ex, prepared, checkpointed, ex.activate(checkpointed.token)

    def run_to_active(self, ex=None):
        ex, prepared, checkpointed = self.staged(ex)
        assert prepared.ok, prepared
        assert checkpointed.ok, checkpointed
        active = ex.activate(checkpointed.token)
        assert active.ok, active
        return ex, prepared, checkpointed, active

    def journal(self) -> dict:
        return _read_document(self.root / "immutable_install.json")

    def rewrite_journal(self, **changes) -> dict:
        """Apply ``changes`` to the durable journal and return the document."""
        document = self.journal()
        document.update(changes)
        self.write_journal(document)
        return document

    def write_journal(self, document: dict) -> None:
        _write_document(self.root / "immutable_install.json", document)

    def pointer(self):
        path = self.root / "active_install.json"
        return _read_document(path) if path.exists() else None

    def stale_lock(self, nonce: str) -> None:
        _write_document(self.root / ".immutable_install.lock", {
            "schema": SCHEMA, "owner": "immutable-install", "nonce": nonce,
        })


def _seed_prior_pointer(world: World) -> str:
    """Install one version, retain its pointer and mark that run terminal."""
    world.run_to_active()
    prior_raw = (world.root / "active_install.json").read_bytes()
    prior_digest = digest_bytes(prior_raw)
    retained = world.root / "retained_pointers" / (
        "pointer_" + prior_digest[:16] + ".json")
    retained.parent.mkdir(parents=True, exist_ok=True)
    retained.write_bytes(prior_raw)
    terminal = world.journal()
    terminal["state"] = "CLEAN"
    terminal["generation"] += 1
    terminal["token"] = ""
    terminal["previous_pointer_digest"] = prior_digest
    world.write_journal(terminal)
    return prior_digest


_CHILD_CRASH_SCRIPT = r"""
import json
import os
import sys
from pathlib import Path
import canopy_features.immutable_install.executor as ex
from tests.test_lacos_immutable_install_executor import World, _seed_prior_pointer

base = Path(sys.argv[1])
target = sys.argv[2]
original = ex._atomic_write

def checked(path, payload):
    if path.name == ex.JOURNAL_NAME:
        try:
            state = json.loads(payload.decode('utf-8')).get('state')
        except Exception:
            state = ''
        if state == target:
            os._exit(97)
    return original(path, payload)

ex._atomic_write = checked
world = World(base)
executor = world.executor()
if target == 'PREPARING':
    executor.prepare(world.bundle_record, world.plan, world.provenance,
                     world.data, 'dep-001')
elif target == 'ACTIVE':
    prepared = executor.prepare(world.bundle_record, world.plan,
                                world.provenance, world.data, 'dep-001')
    assert prepared.ok, prepared
    checkpointed = executor.checkpoint(prepared.token)
    assert checkpointed.ok, checkpointed
    executor.activate(checkpointed.token)
elif target == 'ROLLED_BACK':
    _seed_prior_pointer(world)
    second = World(base / 'second', version='v2.0.0',
                   install_id='inst-calc-002', payload=b'payload-2')
    second.root = world.root
    second.health = world.health
    ex2 = second.executor()
    prepared = ex2.prepare(second.bundle_record, second.plan,
                           second.provenance, second.data, 'dep-001')
    assert prepared.ok, prepared
    checkpointed = ex2.checkpoint(prepared.token)
    assert checkpointed.ok, checkpointed
    active = ex2.activate(checkpointed.token)
    assert active.ok, active
    ex2.rollback(active.token)
raise AssertionError('crash injection did not fire')
"""


class TemporaryTreeCase(unittest.TestCase):
    """A throwaway directory to build synthetic install worlds inside."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)


class ImmutableInstallExecutorTests(TemporaryTreeCase):
    def setUp(self):
        super().setUp()
        self.w = World(self.base / "default")

    @staticmethod
    def _token():
        return "install-" + "0" * 32

    # 1 -- success control ------------------------------------------------
    def test_01_success_full_lifecycle_and_commit_boundary(self):
        ex, prepared, checkpointed, active = self.w.run_to_active()
        self.assertEqual(prepared.state, "PREPARED")
        self.assertEqual(checkpointed.state, "CHECKPOINTED")
        self.assertEqual(active.state, "ACTIVE")
        pointer = self.w.pointer()
        assert_rows(self, (
            ("pointer['install_id']", self.assertEqual, lambda: pointer['install_id'], lambda: 'inst-calc-001'),
            ("pointer['version']", self.assertEqual, lambda: pointer['version'], lambda: 'v1.2.0'),
            ("pointer['ecosystem']", self.assertEqual, lambda: pointer['ecosystem'], lambda: ECOSYSTEM),
            ("pointer['bundle_digest']", self.assertEqual, lambda: pointer['bundle_digest'], lambda: self.w.digest),
            ("pointer['health_digest']", self.assertEqual, lambda: pointer['health_digest'], lambda: digest_bytes(canonical_bytes(_read_document(self.w.health / 'active_health.json')))),
            ("pointer['guest_acceptance']", self.assertEqual, lambda: pointer['guest_acceptance'], lambda: 'NOT_RUN'),
            ("pointer['generation']", self.assertGreater, lambda: pointer['generation'], lambda: 0),
        ))
        snapshot = _snapshot_module.SnapshotExecutor(
            self.w.root / "snapshot", self.w.data)
        self.assertTrue(snapshot.verify(prepared.snapshot_id).verified)
        slot = _slot_module.SlotTransaction(self.w.root / "slot")
        self.assertEqual(_read_document(slot.marker_path)["state"], "ACTIVE")
        rolled = ex.rollback(active.token)
        self.assertTrue(rolled.ok, rolled)
        restore = self.w.root / "snapshot" / "restore" / (
            "restore_" + self.w.digest[:12])
        self.assertEqual((restore / "settings.txt").read_bytes(), b"setting=one")
        self.assertEqual((restore / "notes.txt").read_bytes(), b"note=one")
        self.assertIsNone(self.w.pointer())
        cleaned = ex.cleanup(rolled.token)
        self.assertTrue(cleaned.ok, cleaned)
        self.assertEqual(cleaned.state, "CLEAN")
        self.assertFalse(list(self.w.root.glob(".immutable_install-*")))
        self.assertTrue((self.w.root / "snapshot" / "snapshots").is_dir())
        for result in (prepared, checkpointed, active, rolled, cleaned):
            self.assertEqual(result.guest_acceptance, "NOT_RUN")

    # 2 -- corruption control --------------------------------------------
    def test_02_corruption_duplicate_key_mutated_bundle_tampered_snapshot(self):
        # Duplicate JSON key in the health pointer.
        w1 = World(self.base / "dup")
        (w1.health / "active_health.json").write_bytes(
            b'{"schema":1,"schema":1}')
        _, blocked = w1.prepare()
        self.assertFalse(blocked.ok)
        self.assertEqual(blocked.reasons, ("health-untrusted",))
        self.assertIsNone(w1.pointer())

        # Bundle mutated after staging: merged slot digesting refuses activation.
        w2 = World(self.base / "bundle")
        ex, prepared, checkpointed = w2.staged()
        self.assertTrue(checkpointed.ok, checkpointed)
        (w2.bundle / "app.txt").write_bytes(b"payload-corrupted")
        result = ex.activate(checkpointed.token)
        self.assertEqual(result.reasons, ("bundle-digest-mismatch",))
        self.assertIsNone(w2.pointer())

        # Tampered sealed snapshot manifest: no install publication.
        w3 = World(self.base / "snapshot")
        ex, prepared, checkpointed = w3.staged()
        manifest = (w3.root / "snapshot" / "snapshots" /
                    prepared.snapshot_id / "snapshot.json")
        raw = json.loads(manifest.read_bytes().decode("utf-8"))
        raw["checkpoint_digest"] = "ff" * 32
        manifest.write_bytes(canonical_bytes(raw))
        result = ex.activate(checkpointed.token)
        self.assertFalse(result.ok)
        self.assertIn(result.reasons[0], ("snapshot-unverified", "snapshot-failed"))
        self.assertIsNone(w3.pointer())

    # 3 -- interruption control ------------------------------------------
    def test_03_interruption_recover_abort_and_proven_commit(self):
        # Uncommitted PREPARING with a stale lock: abort, pointer untouched.
        w1 = World(self.base / "preparing")
        ex, prepared = w1.prepare()
        document = w1.rewrite_journal(state="PREPARING")
        w1.stale_lock(document["owner_nonce"])
        before = w1.pointer()
        outcome = ex.recover(document["owner_nonce"])
        self.assertTrue(outcome.ok, outcome)
        self.assertEqual(outcome.state, "ABORTED")
        self.assertEqual(w1.pointer(), before)
        self.assertFalse((w1.root / ".immutable_install.lock").exists())

        # Committed ACTIVATING with matching pointer and slot: commit proven.
        w2 = World(self.base / "activating")
        ex, _prepared, _checkpointed, active = w2.run_to_active()
        document = w2.rewrite_journal(state="ACTIVATING")
        pointer_before = (w2.root / "active_install.json").read_bytes()
        w2.stale_lock(document["owner_nonce"])
        outcome = ex.recover(document["owner_nonce"])
        assert_rows(self, (
            ('outcome.ok', self.assertTrue, lambda: outcome.ok, lambda: outcome),
            ('outcome.state', self.assertEqual, lambda: outcome.state, lambda: 'ACTIVE'),
            ("(w2.root / 'active_install.json').read_bytes()", self.assertEqual, lambda: (w2.root / 'active_install.json').read_bytes(), lambda: pointer_before),
            ('active.guest_acceptance', self.assertEqual, lambda: active.guest_acceptance, lambda: 'NOT_RUN'),
        ))

    # 4 -- rollback control -----------------------------------------------
    def test_04_rollback_over_prior_version_restores_pointer_and_stages_data(self):
        w = World(self.base / "prior")
        _seed_prior_pointer(w)
        prior = w.pointer()

        second = World(self.base / "prior" / "second", version="v2.0.0",
                       install_id="inst-calc-002", payload=b"payload-2").adopt(w)
        ex2, prepared, checkpointed, activated = second.lifecycle()
        assert_rows(self, (
            ('prepared.ok', self.assertTrue, lambda: prepared.ok, lambda: prepared),
            ('checkpointed.ok', self.assertTrue, lambda: checkpointed.ok, lambda: checkpointed),
            ('activated.ok', self.assertTrue, lambda: activated.ok, lambda: activated),
            ("w.pointer()['install_id']", self.assertEqual, lambda: w.pointer()['install_id'], lambda: 'inst-calc-002'),
        ))
        rolled = ex2.rollback(activated.token)
        self.assertTrue(rolled.ok, rolled)
        restored = w.pointer()
        self.assertEqual(restored["install_id"], prior["install_id"])
        self.assertEqual(restored["version"], "v1.2.0")
        self.assertGreater(restored["generation"], prior["generation"])
        stage = w.root / "snapshot" / "restore" / (
            "restore_" + prepared.bundle_digest[:12])
        self.assertEqual((stage / "settings.txt").read_bytes(), b"setting=one")
        deployments = w.root / "slot" / "deployments"
        self.assertGreaterEqual(len(list(deployments.iterdir())), 2)
        self.assertGreaterEqual(len(list(
            (w.root / "snapshot" / "snapshots").iterdir())), 1)

    # 5 -- owner/lock control ---------------------------------------------
    def test_05_single_writer_owner_gate_and_read_only_cli_surface(self):
        self.w.run_to_active()
        (self.w.root / ".immutable_install.lock").write_bytes(b"locked")
        before = _tree_bytes(self.w.root)
        _, prepared = self.w.prepare()
        self.assertEqual(prepared.reasons, ("concurrent-install-owner",))
        for result in (
                self.w.executor().checkpoint(self._token()),
                self.w.executor().activate(self._token()),
                self.w.executor().rollback(self._token()),
                self.w.executor().cleanup(self._token())):
            self.assertFalse(result.ok)
            self.assertEqual(result.reasons, ("concurrent-install-owner",))
        self.assertEqual(_tree_bytes(self.w.root), before)
        self.assertEqual(self.w.executor().recover("nonce-" + "1" * 32).reasons,
                         ("stale-owner-nonce",))
        self.assertEqual(_tree_bytes(self.w.root), before)
        env = dict(os.environ, PYTHONPATH=str(WORKTREE))
        help_run = run_required(
            [sys.executable, "-m", MODULE, "--help"], 30, env=env,
            label="python -m " + MODULE + " --help")
        self.assertEqual(help_run.returncode, 0)
        help_text = help_run.stdout.lower()
        for forbidden in ("stage", "activate", "rollback", "checkpoint", "prepare"):
            self.assertNotIn(forbidden, help_text)

    # 6 -- health status --------------------------------------------------
    def test_06_unhealthy_ecosystem_blocks_before_any_write(self):
        w = World(self.base / "degraded")
        w.write_health(_health_document(status="QUARANTINED"))
        before = _tree_bytes(w.root)
        _, result = w.prepare()
        self.assertEqual(result.reasons, ("health-not-healthy",))
        self.assertEqual(_tree_bytes(w.root), before)
        self.assertIsNone(w.pointer())

    # 7 -- guest trust boundary -------------------------------------------
    def test_07_forged_guest_claim_missing_field_and_changed_digest(self):
        w1 = World(self.base / "forged")
        w1.write_health(_health_document(guest_acceptance="REAL_GUEST"))
        _, blocked = w1.prepare()
        self.assertEqual(blocked.reasons, ("health-untrusted",))
        self.assertIsNone(w1.pointer())

        w2 = World(self.base / "missing")
        forged = _health_document()
        del forged["guest_acceptance"]
        w2.write_health(forged)
        _, blocked = w2.prepare()
        self.assertEqual(blocked.reasons, ("health-untrusted",))

        w3 = World(self.base / "changed")
        ex, prepared = w3.prepare()
        self.assertTrue(prepared.ok, prepared)
        w3.write_health(_health_document(probe_digest="12" * 32))
        blocked = ex.checkpoint(prepared.token)
        self.assertEqual(blocked.reasons, ("health-untrusted",))
        self.assertIsNone(w3.pointer())

    # 8 -- capability policy ----------------------------------------------
    def test_08_capability_grants_and_forbidden_set(self):
        w1 = World(self.base / "ungranted")
        ungranted = InstallBundle(
            "inst-calc-001", "v1.2.0", ECOSYSTEM, w1.bundle, w1.digest,
            ("update",))
        _, blocked = w1.prepare(bundle=ungranted)
        self.assertEqual(blocked.reasons, ("capability-not-granted",))

        w2 = World(self.base / "forbidden")
        forbidden = InstallBundle(
            "inst-calc-001", "v1.2.0", ECOSYSTEM, w2.bundle, w2.digest,
            ("privileged",))
        _, blocked = w2.prepare(bundle=forbidden)
        self.assertEqual(blocked.reasons, ("forbidden-capability",))
        self.assertIsNone(w2.pointer())

    # 9 -- primitive identity ---------------------------------------------
    def test_09_merged_primitive_import_identity(self):
        assert_rows(self, (
            ('executor_module._slots.digest_source', self.assertIs, lambda: executor_module._slots.digest_source, lambda: _slot_module.digest_source),
            ('executor_module._slots.SlotTransaction', self.assertIs, lambda: executor_module._slots.SlotTransaction, lambda: _slot_module.SlotTransaction),
            ('executor_module._SnapshotExecutor', self.assertIs, lambda: executor_module._SnapshotExecutor, lambda: _snapshot_module.SnapshotExecutor),
            ('executor_module.ECOSYSTEM_IDS', self.assertIs, lambda: executor_module.ECOSYSTEM_IDS, lambda: _caps.ECOSYSTEM_IDS),
            ('executor_module.FORBIDDEN_CAPABILITIES', self.assertIs, lambda: executor_module.FORBIDDEN_CAPABILITIES, lambda: _caps.FORBIDDEN_CAPABILITIES),
            ('executor_module._contract.canonical_bytes', self.assertIs, lambda: executor_module._contract.canonical_bytes, lambda: _contract.canonical_bytes),
            ("install_key('inst-calc-001', 'v1.2.0')", self.assertEqual, lambda: install_key('inst-calc-001', 'v1.2.0'), lambda: hashlib.sha256(canonical_bytes({'install_id': 'inst-calc-001', 'version': 'v1.2.0'})).hexdigest()[:12]),
            ('executor_module._slots.MAX_SLOTS', self.assertEqual, lambda: executor_module._slots.MAX_SLOTS, lambda: 8),
            ('_snapshot_module.DEFAULT_MAX_SNAPSHOTS', self.assertEqual, lambda: _snapshot_module.DEFAULT_MAX_SNAPSHOTS, lambda: 4),
        ))

    # 10 -- unsafe caller paths -------------------------------------------
    def test_10_unsafe_root_bundle_and_data_paths(self):
        with self.assertRaises(ImmutableInstallError) as caught:
            ImmutableInstallExecutor(self.w.root / "..")
        self.assertEqual(caught.exception.reason, "unsafe-root")
        with self.assertRaises(ImmutableInstallError) as caught:
            ImmutableInstallExecutor(123)
        self.assertEqual(caught.exception.reason, "unsafe-root")
        with self.assertRaises(ImmutableInstallError) as caught:
            ImmutableInstallExecutor("root\x00x")
        self.assertEqual(caught.exception.reason, "unsafe-root")
        with self.assertRaises(ImmutableInstallError) as caught:
            digest_install_source(b"not-a-path")
        self.assertEqual(caught.exception.reason, "unsafe-bundle")
        _, blocked = self.w.prepare(bundle=InstallBundle(
            "inst-calc-001", "v1.2.0", ECOSYSTEM, self.w.root / "..",
            self.w.digest, GRANTS))
        self.assertEqual(blocked.reasons, ("unsafe-bundle",))
        # A symlinked parent of the data root is refused during prepare.
        link = self.base / "linked-data"
        try:
            link.symlink_to(self.w.data, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("host did not permit the synthetic symlink")
        ex = self.w.executor()
        result = ex.prepare(self.w.bundle_record, self.w.plan,
                            self.w.provenance, link, DEPLOYMENT)
        self.assertEqual(result.reasons, ("unsafe-data-source",))
        self.assertIsNone(self.w.pointer())

    # 11 -- untrusted durable bytes ---------------------------------------
    def test_11_untrusted_journal_and_pointer_bytes_are_never_overwritten(self):
        w1 = World(self.base / "duplicate")
        raw = b'{"schema":1,"schema":1}'
        (w1.root / "immutable_install.json").write_bytes(raw)
        snap = w1.executor().inspect()
        self.assertEqual(snap.state, "UNKNOWN")
        self.assertFalse(snap.ok)
        _, blocked = w1.prepare()
        self.assertEqual(blocked.reasons, ("untrusted-durable-state",))
        self.assertEqual((w1.root / "immutable_install.json").read_bytes(), raw)

        w2 = World(self.base / "oversize")
        (w2.root / "immutable_install.json").write_bytes(b"x" * (1024 * 1024 + 1))
        self.assertFalse(w2.executor().inspect().ok)
        self.assertEqual((w2.root / "immutable_install.json").stat().st_size,
                         1024 * 1024 + 1)

        w3 = World(self.base / "schema")
        forged = _health_document()
        forged["schema"] = 99
        (w3.health / "active_health.json").write_bytes(canonical_bytes(forged))
        _, blocked = w3.prepare()
        self.assertEqual(blocked.reasons, ("health-untrusted",))
        self.assertIsNone(w3.pointer())

    # 12 -- cross-artifact invariants -------------------------------------
    def test_12_cross_artifact_disagreement_freezes_into_needs_review(self):
        w = World(self.base / "cross")
        ex, _p, _c, active = w.run_to_active()
        pointer = w.pointer()
        pointer["bundle_digest"] = "ff" * 32
        _write_document(w.root / "active_install.json", pointer)
        snap = ex.inspect()
        self.assertFalse(snap.ok)
        self.assertEqual(snap.state, "NEEDS_REVIEW")
        before = (w.root / "active_install.json").read_bytes()
        self.assertFalse(ex.rollback(active.token).ok)
        self.assertEqual((w.root / "active_install.json").read_bytes(), before)
        w2 = World(self.base / "cross2")
        ex2, _p2, _c2, _a2 = w2.run_to_active()
        w2.rewrite_journal(snapshot_digest="11" * 32)
        self.assertEqual(ex2.inspect().state, "NEEDS_REVIEW")

    # 13 -- bundle mutation -----------------------------------------------
    def test_13_bundle_mutation_between_prepare_and_activate(self):
        w = World(self.base / "mutate")
        ex, prepared, checkpointed = w.staged()
        self.assertTrue(checkpointed.ok, checkpointed)
        (w.bundle / "app.txt").write_bytes(b"payload-changed")
        result = ex.activate(checkpointed.token)
        self.assertEqual(result.reasons, ("bundle-digest-mismatch",))
        self.assertIsNone(w.pointer())
        self.assertEqual(w.journal()["state"], "CHECKPOINTED")

    # 14 -- injected publish failure --------------------------------------
    def test_14_injected_pointer_publish_failure_rolls_back_slot(self):
        class PublishFailExecutor(ImmutableInstallExecutor):
            def _publish_pointer(self, document):
                raise OSError("synthetic publish failure")

        w = World(self.base / "publish")
        ex = w.executor(PublishFailExecutor)
        ex, prepared, checkpointed = w.staged(ex)
        self.assertTrue(prepared.ok, prepared)
        self.assertTrue(checkpointed.ok, checkpointed)
        pointer_before = w.pointer()
        result = ex.activate(checkpointed.token)
        self.assertEqual(result.reasons, ("pointer-publish-failed",))
        self.assertEqual(result.state, "ABORTED")
        self.assertEqual(w.pointer(), pointer_before)
        slot = _slot_module.SlotTransaction(w.root / "slot")
        self.assertIn(_read_document(slot.marker_path)["state"],
                      ("ABORTED", "ROLLED_BACK"))

    # 15 -- injected rollback / restore failures --------------------------
    def test_15_injected_slot_rollback_and_staged_restore_failures(self):
        class FailingSlot:
            def __init__(self, real):
                self.real = real
                self.fail = False

            def __getattr__(self, name):
                return getattr(self.real, name)

            def rollback(self):
                if self.fail:
                    return _slot_module.TransactionResult(
                        "ACTIVE", "BLOCKED", ("pointer-activation-failed",),
                        self.real._read_marker()["generation"])
                return self.real.rollback()

        class SlotFailExecutor(ImmutableInstallExecutor):
            fail_rollback = False

            def _slot(self):
                wrapper = FailingSlot(super()._slot())
                wrapper.fail = self.fail_rollback
                return wrapper

        w1 = World(self.base / "slotfail")
        ex1 = w1.executor(SlotFailExecutor)
        ex1, prepared, checkpointed, active = w1.lifecycle(ex1)
        self.assertTrue(active.ok, active)
        pointer_before = (w1.root / "active_install.json").read_bytes()
        ex1.fail_rollback = True
        blocked = ex1.rollback(active.token)
        self.assertEqual(blocked.state, "NEEDS_REVIEW")
        self.assertEqual(blocked.reasons, ("slot-rollback-failed",))
        self.assertEqual((w1.root / "active_install.json").read_bytes(),
                         pointer_before)

        class FailingSnapshot:
            def __init__(self, real):
                self.real = real

            def __getattr__(self, name):
                return getattr(self.real, name)

            def restore(self, *args, **kwargs):
                return _snapshot_module.RestoreOutcome(
                    "REFUSE", args[0] if args else None, None, (), (),
                    ("copy-failed",))

        class RestoreFailExecutor(ImmutableInstallExecutor):
            fail_restore = False

            def _snapshot(self, data_root):
                real = super()._snapshot(data_root)
                return FailingSnapshot(real) if self.fail_restore else real

        w2 = World(self.base / "restorefail")
        ex2 = w2.executor(RestoreFailExecutor)
        ex2, prepared, checkpointed, active = w2.lifecycle(ex2)
        self.assertTrue(active.ok, active)
        ex2.fail_restore = True
        pointer_before = (w2.root / "active_install.json").read_bytes()
        data_before = _tree_bytes(w2.data)
        blocked = ex2.rollback(active.token)
        assert_rows(self, (
            ('blocked.state', self.assertEqual, lambda: blocked.state, lambda: 'NEEDS_REVIEW'),
            ('blocked.reasons', self.assertEqual, lambda: blocked.reasons, lambda: ('staged-restore-failed',)),
            ("(w2.root / 'active_install.json').read_bytes()", self.assertEqual, lambda: (w2.root / 'active_install.json').read_bytes(), lambda: pointer_before),
            ('_tree_bytes(w2.data)', self.assertEqual, lambda: _tree_bytes(w2.data), lambda: data_before),
        ))

    # 16 -- bounds ---------------------------------------------------------
    def test_16_bundle_capability_generation_and_retention_bounds(self):
        w1 = World(self.base / "manyfiles")
        for index in range(64):
            (w1.bundle / ("extra_%02d.txt" % index)).write_bytes(b"x")
        _, blocked = w1.prepare()
        self.assertEqual(blocked.reasons, ("unsafe-bundle",))
        self.assertIsNone(w1.pointer())

        w2 = World(self.base / "manycaps")
        over = InstallBundle("inst-calc-001", "v1.2.0", ECOSYSTEM,
                             w2.bundle, w2.digest,
                             ("install", "permissions", "update", "launch",
                              "remove", "search", "custom_a", "custom_b",
                              "custom_c"))
        self.assertGreater(len(over.capabilities), 8)
        _, blocked = w2.prepare(bundle=over)
        self.assertEqual(blocked.reasons, ("unsafe-bundle",))

        w3 = World(self.base / "generation")
        ex, _p, _c, active = w3.run_to_active()
        rolled = ex.rollback(active.token)
        ex.cleanup(rolled.token)
        w3.rewrite_journal(generation=executor_module.MAX_GENERATION - 1)
        result = ex.prepare(w3.bundle_record, w3.plan, w3.provenance,
                            w3.data, DEPLOYMENT)
        self.assertEqual(result.reasons, ("generation-limit-exceeded",))
        self.assertIsNone(w3.pointer())

        w4 = World(self.base / "slots")
        deployments = w4.root / "slot" / "deployments"
        deployments.mkdir(parents=True)
        for index in range(8):
            (deployments / ("slot-%012d" % index)).mkdir()
        _, blocked = w4.prepare()
        self.assertEqual(blocked.reasons, ("retained-limit-exceeded",))
        self.assertIsNone(w4.pointer())

    # 17 -- tokens, restart and nonce -------------------------------------
    def test_17_stale_tokens_wrong_nonce_and_terminal_restart(self):
        w = World(self.base / "tokens")
        ex, prepared = w.prepare()
        self.assertEqual(ex.checkpoint(self._token()).reasons, ("stale-token",))
        checkpointed = ex.checkpoint(prepared.token)
        self.assertTrue(checkpointed.ok, checkpointed)
        self.assertEqual(ex.checkpoint(prepared.token).reasons, ("stale-token",))
        nonce = prepared.owner_nonce
        before = _tree_bytes(w.root)
        self.assertEqual(ex.recover("nonce-" + "9" * 32).reasons,
                         ("stale-owner-nonce",))
        self.assertEqual(_tree_bytes(w.root), before)
        active = ex.activate(checkpointed.token)
        rolled = ex.rollback(active.token)
        self.assertTrue(rolled.ok, rolled)
        cleaned = ex.cleanup(rolled.token)
        self.assertTrue(cleaned.ok, cleaned)
        # Restart from the terminal CLEAN state with a new version.
        next_world = World(self.base / "tokens2", version="v2.0.0",
                           install_id="inst-calc-002", payload=b"payload-2").adopt(w)
        restart = next_world.prepare()
        self.assertTrue(restart[1].ok, restart[1])
        self.assertEqual(restart[1].state, "PREPARED")
        self.assertEqual(restart[1].owner_nonce != nonce, True)
        final = next_world.prepare()
        self.assertEqual(final[1].state, "PREPARED")

    # 18 -- CLI ------------------------------------------------------------
    def test_18_cli_inspect_and_supervisor_recover_are_read_only(self):
        env = dict(os.environ, PYTHONPATH=str(WORKTREE))
        inspect = run_required(
            [sys.executable, "-m", MODULE, "--root", str(self.w.root), "inspect"],
            30, env=env, label="python -m " + MODULE + " inspect")
        self.assertEqual(inspect.returncode, 0, inspect.stderr)
        lines = [line for line in inspect.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        document = json.loads(lines[0])
        self.assertEqual(document["state"], "NONE")
        self.assertEqual(document["guest_acceptance"], "NOT_RUN")
        before = _tree_bytes(self.w.root)
        recover = run_required(
            [sys.executable, "-m", MODULE, "--root", str(self.w.root),
            "recover", "--owner-nonce", "nonce-" + "5" * 32],
            30, env=env, label="python -m " + MODULE + " recover")
        self.assertEqual(recover.returncode, 2, recover.stderr)
        self.assertEqual(len([line for line in recover.stdout.splitlines()
                              if line.strip()]), 1)
        self.assertEqual(_tree_bytes(self.w.root), before)


class ImmutableInstallDurableRecoveryTests(TemporaryTreeCase):
    """Real child-process interruptions; no hand-planted crash-state lock."""

    def _crash(self, name: str, target: str) -> World:
        base = self.base / name
        World(base)
        env = dict(os.environ, PYTHONPATH=str(WORKTREE))
        run = run_required(
            [sys.executable, "-c", _CHILD_CRASH_SCRIPT, str(base), target],
            120, cwd=str(WORKTREE), env=env,
            label="python -c immutable install crash child")
        self.assertEqual(run.returncode, 97, (run.stdout, run.stderr))
        return World(base)

    def test_19_real_crash_after_pointer_commit_recovers_active(self):
        world = self._crash("postcommit", "ACTIVE")
        root = world.root
        lock = _read_document(root / ".immutable_install.lock")
        journal = world.journal()
        self.assertEqual(journal["state"], "ACTIVATING")
        # The writer's lock must carry the owner nonce it journaled, even when
        # the process dies before its finally block can remove the lock.
        self.assertEqual(lock["nonce"], journal["owner_nonce"])
        pointer_raw = (root / "active_install.json").read_bytes()
        outcome = world.executor().recover(lock["nonce"])
        self.assertTrue(outcome.ok, outcome)
        self.assertEqual(outcome.state, "ACTIVE")
        self.assertFalse((root / ".immutable_install.lock").exists())
        self.assertEqual((root / "active_install.json").read_bytes(), pointer_raw)
        snap = world.executor().inspect()
        self.assertTrue(snap.ok, snap)
        self.assertEqual(snap.state, "ACTIVE")

    def test_20_real_crash_before_first_journal_write_rotates_lock(self):
        world = self._crash("prejournal", "PREPARING")
        root = world.root
        self.assertFalse((root / "immutable_install.json").exists())
        lock = _read_document(root / ".immutable_install.lock")
        self.assertRegex(lock["nonce"], r"nonce-[0-9a-f]{32}")
        outcome = world.executor().recover(lock["nonce"])
        self.assertTrue(outcome.ok, outcome)
        self.assertEqual(outcome.state, "NONE")
        self.assertFalse((root / ".immutable_install.lock").exists())
        # A later writer must not inherit the crashed owner's lock.
        ex, prepared = world.prepare()
        self.assertTrue(prepared.ok, prepared)
        self.assertNotEqual(world.journal()["owner_nonce"], lock["nonce"])

    def test_21_successful_prior_pointer_rollback_stays_inspectable(self):
        world = World(self.base / "rollback")
        _seed_prior_pointer(world)
        second = World(self.base / "rollback" / "second", version="v2.0.0",
                       install_id="inst-calc-002", payload=b"payload-2").adopt(world)
        ex, prepared, checkpointed, active = second.lifecycle()
        self.assertTrue(prepared.ok, prepared)
        self.assertTrue(checkpointed.ok, checkpointed)
        self.assertTrue(active.ok, active)
        rolled = ex.rollback(active.token)
        self.assertTrue(rolled.ok, rolled)
        snap = ex.inspect()
        self.assertTrue(snap.ok, snap)
        self.assertEqual(snap.state, "ROLLED_BACK")
        recovered = ex.recover(world.journal()["owner_nonce"])
        self.assertTrue(recovered.ok, recovered)
        self.assertTrue(ex.inspect().ok)
        restart = World(self.base / "rollback" / "third", version="v3.0.0",
                        install_id="inst-calc-003", payload=b"payload-3")
        restart.root = world.root
        restart.health = world.health
        _, again = restart.prepare()
        self.assertTrue(again.ok, again)
        self.assertEqual(again.state, "PREPARED")

    def test_22_real_crash_during_rollback_recovers_to_restartable_state(self):
        world = self._crash("rollbackcrash", "ROLLED_BACK")
        root = world.root
        journal = world.journal()
        self.assertEqual(journal["state"], "ROLLING_BACK")
        lock = _read_document(root / ".immutable_install.lock")
        self.assertEqual(lock["nonce"], journal["owner_nonce"])
        outcome = world.executor().recover(lock["nonce"])
        self.assertTrue(outcome.ok, outcome)
        self.assertEqual(outcome.state, "ROLLED_BACK")
        snap = world.executor().inspect()
        self.assertTrue(snap.ok, snap)
        self.assertEqual(snap.state, "ROLLED_BACK")
        restart = World(self.base / "rollbackcrash" / "restart",
                        version="v3.0.0", install_id="inst-calc-003",
                        payload=b"payload-3").adopt(world)
        _, prepared = restart.prepare()
        self.assertTrue(prepared.ok, prepared)
        self.assertEqual(prepared.state, "PREPARED")


if __name__ == "__main__":
    unittest.main()
