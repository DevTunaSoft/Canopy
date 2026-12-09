"""Permanent regressions for read-only Software Center pointer consumption.

All cases use tiny canonical JSON documents in TemporaryDirectory roots
(SYNTHETIC). No real guest, installer journal, lock, slot, snapshot, protected
asset or Software Center runtime is touched. The module under test performs no
I/O; the CLI helper reads caller paths only.
"""

import ast
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest

from canopy_features.backup_recovery.contract import canonical_bytes, digest_bytes
from canopy_features.software_sources.capability_manifest import (
    CAPABILITIES_BY_ECOSYSTEM,
    ECOSYSTEM_IDS,
)
from canopy_features.software_center import pointer_consumer as pc
from tools.lacos_software_center import check_pointers as cp

ROOT, RUN_ID, INSTALL_ID, BUNDLE, ECOSYSTEM = (
    Path(__file__).resolve().parents[1],
    "run-" + "a" * 28,
    "inst-center-001",
    "b" * 64,
    "flatpak_flathub",
)
DIGEST = "d" * 64


def digests(seed: str) -> str:
    return digest_bytes(seed.encode("utf-8"))


class PointerConsumptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sc-pointer-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def health(self, *, generation=3, run_id=RUN_ID, status="HEALTHY",
               grants=None, guest=pc.NOT_RUN, snapshot=None):
        ecosystems = {}
        for name in ECOSYSTEM_IDS:
            value = sorted(CAPABILITIES_BY_ECOSYSTEM[name]) if grants is None else grants
            ecosystems[name] = {
                "status": status,
                "grants": list(value),
                "decision_digest": digests("decision-" + name),
            }
        return {
            "schema": 1,
            "generation": generation,
            "run_id": run_id,
            "snapshot_digest": snapshot or digests("health-snapshot"),
            "index_digest": digests("catalog-index"),
            "probe_digest": digests("probe"),
            "ecosystems": ecosystems,
            "guest_acceptance": guest,
        }

    def install(self, health_digest, *, generation=7, install_id=INSTALL_ID,
                bundle=BUNDLE, guest=pc.NOT_RUN, ecosystem=ECOSYSTEM):
        return {
            "schema": 1,
            "generation": generation,
            "install_id": install_id,
            "version": "v1.2.0",
            "ecosystem": ecosystem,
            "slot": "slot-" + bundle[:12],
            "bundle_digest": bundle,
            "health_digest": health_digest,
            "snapshot_id": "snap_" + bundle[:16],
            "snapshot_digest": digests("install-snapshot"),
            "guest_acceptance": guest,
        }

    def write(self, name, document):
        raw, path = canonical_bytes(document), self.root / name
        path.write_bytes(raw)
        return path, digest_bytes(raw)

    def fixture(self, *, health=None, install=None):
        health = health if health is not None else self.health()
        health_path, health_digest = self.write(cp.HEALTH_NAME, health)
        health_pin = health_digest
        if install is None:
            install = self.install(health_pin)
        install_path, install_digest = self.write(cp.INSTALL_NAME, install)
        pins = pc.PublishedPointerPins(
            health_sha256=health_pin,
            install_sha256=install_digest,
            run_id=health["run_id"],
            install_id=install["install_id"],
            health_generation=health["generation"],
            install_generation=install["generation"],
        )
        return health_path, install_path, health, install, pins

    def args(self, pins, health=None, install=None):
        health, install = (
            health or self.root / cp.HEALTH_NAME,
            install or self.root / cp.INSTALL_NAME,
        )
        return argparse_like(health, install, pins)

    def assert_code(self, fn, code):
        with self.assertRaises(pc.PointerConsumerError) as caught:
            fn()
        self.assertEqual(caught.exception.code, code)

    # -- valid controls -------------------------------------------------

    def test_valid_published_pointers_produce_read_only_view(self):
        _, _, health, install, pins = self.fixture()
        before, view = (
            (copy.deepcopy(health), copy.deepcopy(install)),
            pc.consume_published_pointers(health, install, pins),
        )
        self.assertEqual(view.status, "CONSUMED_READ_ONLY")
        self.assertEqual(view.guest_acceptance, pc.NOT_RUN)
        self.assertEqual(tuple(view.evidence_labels), pc.EVIDENCE_LABELS)
        self.assertEqual(view.ecosystem, ECOSYSTEM)
        self.assertEqual(view.install_id, INSTALL_ID)
        self.assertEqual(view.health_snapshot_digest, health["snapshot_digest"])
        self.assertEqual(view.slot, "slot-" + BUNDLE[:12])
        self.assertEqual(view.grants, tuple(
            sorted(CAPABILITIES_BY_ECOSYSTEM[ECOSYSTEM])))
        self.assertEqual((health, install), before)
        document = view.to_document()
        document["grants"].append("mutated")
        self.assertNotIn("mutated", view.grants)
        with self.assertRaises(Exception):
            view.install_id = "other"

    def test_cli_pins_and_verify_are_read_only_and_pass(self):
        health_path, install_path, _, _, pins = self.fixture()
        before, args = (
            (health_path.read_bytes(), install_path.read_bytes()),
            self.args(pins, health_path, install_path),
        )
        self.assertEqual(
            cp.main(["pins", "--health", str(health_path),
                     "--install", str(install_path)]), 0)
        checks, view, code = cp.run_checks(args)
        self.assertIsNone(code)
        self.assertIsNotNone(view)
        self.assertTrue(all(status == "PASS" for _, status in checks))
        self.assertEqual(
            (health_path.read_bytes(), install_path.read_bytes()), before)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         sorted((cp.HEALTH_NAME, cp.INSTALL_NAME)))

    # -- missing pointers ----------------------------------------------

    def test_missing_health_pointer_fails_closed(self):
        install_path, _, _, _, pins = self.fixture()
        args = self.args(pins, self.root / "absent_health.json", install_path)
        checks, view, code = cp.run_checks(args)
        self.assertIsNone(view)
        self.assertEqual(code, cp.POINTER_MISSING)
        self.assertEqual(checks[-1], ("POINTER_CONSUMPTION", "FAIL"))

    def test_missing_install_pointer_fails_closed(self):
        health_path, _, _, _, pins = self.fixture()
        args = self.args(pins, health_path, self.root / "absent_install.json")
        _, view, code = cp.run_checks(args)
        self.assertIsNone(view)
        self.assertEqual(code, cp.POINTER_MISSING)

    # -- corrupt pointers ----------------------------------------------

    def test_duplicate_json_key_is_rejected_as_corrupt(self):
        path = self.root / cp.HEALTH_NAME
        path.write_bytes(b'{"schema":1,"schema":1}')
        self.assert_code(
            lambda: cp.read_pointer(path, DIGEST), cp.POINTER_CORRUPT)

    def test_noncanonical_bytes_are_rejected_as_corrupt(self):
        path = self.root / cp.INSTALL_NAME
        path.write_bytes(b'{ "schema": 1 }')
        self.assert_code(lambda: cp.read_pointer(path), cp.POINTER_CORRUPT)

    def test_health_guest_execution_claim_fails_closed(self):
        health = self.health(guest="READY")
        _, _, health, install, pins = self.fixture(health=health)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, pins),
            pc.POINTER_CORRUPT)

    def test_install_guest_execution_claim_fails_closed(self):
        health_path, _, health, _, pins = self.fixture()
        install = self.install(pins.health_sha256, guest="GUEST_ACCEPTED")
        install_path, install_digest = self.write(cp.INSTALL_NAME, install)
        pins = pc.PublishedPointerPins(
            health_sha256=pins.health_sha256,
            install_sha256=install_digest,
            run_id=pins.run_id,
            install_id=pins.install_id,
            health_generation=pins.health_generation,
            install_generation=pins.install_generation)
        args = self.args(pins, health_path, install_path)
        _, view, code = cp.run_checks(args)
        self.assertIsNone(view)
        self.assertEqual(code, pc.POINTER_CORRUPT)

    def test_zero_and_malformed_digests_fail_closed(self):
        health = self.health()
        health["index_digest"] = pc.ZERO
        _, _, health, install, pins = self.fixture(health=health)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, pins),
            pc.POINTER_CORRUPT)
        health = self.health()
        health["probe_digest"] = "not-a-digest"
        self.assert_code(
            lambda: pc.consume_published_pointers(health, self.install(DIGEST), pins),
            pc.POINTER_CORRUPT)

    def test_wrong_types_fail_closed_with_domain_error(self):
        _, _, health, install, pins = self.fixture()
        self.assert_code(
            lambda: pc.consume_published_pointers([], install, pins),
            pc.POINTER_CORRUPT)
        bad = copy.deepcopy(health)
        bad["ecosystems"][ECOSYSTEM]["grants"] = "search"
        self.assert_code(
            lambda: pc.consume_published_pointers(bad, install, pins),
            pc.POINTER_CORRUPT)
        bad = copy.deepcopy(health)
        bad["generation"] = True
        self.assert_code(
            lambda: pc.consume_published_pointers(bad, install, pins),
            pc.POINTER_CORRUPT)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, vars(pins)),
            pc.PIN_INVALID)

    def test_duplicate_grants_are_rejected(self):
        grants = ["search", "search"]
        health = self.health(grants=grants)
        _, _, health, install, pins = self.fixture(health=health)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, pins),
            pc.POINTER_CORRUPT)

    def test_forbidden_capability_is_rejected(self):
        health = self.health(grants=["privileged"])
        _, _, health, install, pins = self.fixture(health=health)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, pins),
            pc.FORBIDDEN_CAPABILITY)

    def test_empty_grants_fail_closed(self):
        health = self.health(grants=[])
        _, _, health, install, pins = self.fixture(health=health)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, pins),
            pc.CAPABILITY_NOT_GRANTED)

    def test_quarantined_ecosystem_is_not_presentable(self):
        health = self.health(status="QUARANTINED")
        _, _, health, install, pins = self.fixture(health=health)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, pins),
            pc.HEALTH_NOT_HEALTHY)

    def test_symlinked_pointer_fails_closed(self):
        health_path, install_path, _, _, pins = self.fixture()
        alias = self.root / "alias_health.json"
        try:
            alias.symlink_to(health_path)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable on this host")
        args = self.args(pins, alias, install_path)
        _, view, code = cp.run_checks(args)
        self.assertIsNone(view)
        self.assertEqual(code, cp.POINTER_UNSAFE)

    # -- stale pointers -------------------------------------------------

    def test_stale_health_pointer_sha_pin_fails_closed(self):
        _, _, health, install, pins = self.fixture()
        stale = pc.PublishedPointerPins(
            health_sha256="1" * 64,
            install_sha256=pins.install_sha256,
            run_id=pins.run_id,
            install_id=pins.install_id,
            health_generation=pins.health_generation,
            install_generation=pins.install_generation)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, stale),
            pc.POINTER_STALE)

    def test_stale_health_generation_fails_closed(self):
        health = self.health(generation=4)
        _, _, health, install, pins = self.fixture(health=health)
        stale = pc.PublishedPointerPins(
            health_sha256=pins.health_sha256,
            install_sha256=pins.install_sha256,
            run_id=pins.run_id,
            install_id=pins.install_id,
            health_generation=3,
            install_generation=pins.install_generation)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, stale),
            pc.POINTER_STALE)

    def test_stale_install_generation_fails_closed(self):
        install = self.install(pc.digest_bytes(canonical_bytes(self.health())),
                               generation=9)
        health_path, install_path, _, _, pins = self.fixture(install=install)
        stale = pc.PublishedPointerPins(
            health_sha256=pins.health_sha256,
            install_sha256=pins.install_sha256,
            run_id=pins.run_id,
            install_id=pins.install_id,
            health_generation=pins.health_generation,
            install_generation=7)
        args = self.args(stale, health_path, install_path)
        checks, view, code = cp.run_checks(args)
        self.assertIsNone(view)
        self.assertEqual(code, pc.POINTER_STALE)

    def test_stale_install_id_fails_closed(self):
        health = self.health()
        install = self.install(pc.digest_bytes(canonical_bytes(health)),
                               install_id="inst-older-002")
        _, _, health, install, pins = self.fixture(install=install)
        stale = pc.PublishedPointerPins(
            health_sha256=pins.health_sha256,
            install_sha256=pins.install_sha256,
            run_id=pins.run_id,
            install_id=INSTALL_ID,
            health_generation=pins.health_generation,
            install_generation=pins.install_generation)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, stale),
            pc.POINTER_STALE)

    def test_install_naming_an_older_health_pointer_fails_closed(self):
        health, older = self.health(generation=3), self.health(generation=2)
        healthy_path, healthy_digest = self.write(cp.HEALTH_NAME, health)
        older_path, older_digest = self.write("older_health.json", older)
        install = self.install(older_digest)
        install_path, install_digest = self.write(cp.INSTALL_NAME, install)
        pins = pc.PublishedPointerPins(
            health_sha256=healthy_digest,
            install_sha256=install_digest,
            run_id=health["run_id"],
            install_id=install["install_id"],
            health_generation=health["generation"],
            install_generation=install["generation"])
        del older_path
        args = self.args(pins, healthy_path, install_path)
        _, view, code = cp.run_checks(args)
        self.assertIsNone(view)
        self.assertEqual(code, pc.POINTER_STALE)

    def test_derived_slot_and_snapshot_id_must_match_bundle_digest(self):
        health = self.health()
        install = self.install(pc.digest_bytes(canonical_bytes(health)))
        install["slot"] = "slot-" + "f" * 12
        _, _, health, install, pins = self.fixture(install=install)
        self.assert_code(
            lambda: pc.consume_published_pointers(health, install, pins),
            pc.NOT_CONSUMABLE)

    # -- structural proof ----------------------------------------------

    def test_consumer_module_is_pure_and_has_no_write_surface(self):
        source = (ROOT / "canopy_features/software_center/pointer_consumer.py")
        tree, roots, calls = ast.parse(source.read_text(encoding="utf-8")), set(), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                roots.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    calls.add(func.id)
                elif isinstance(func, ast.Attribute):
                    calls.add(func.attr)
        self.assertTrue(roots <= {
            "collections", "dataclasses", "re", "typing", "canopy_features"})
        self.assertFalse(calls & {
            "open", "write", "write_text", "write_bytes", "mkdir", "unlink",
            "rmtree", "replace", "rename", "touch", "symlink_to", "chmod",
            "Popen", "run", "call", "system", "socket", "urlopen"})


def argparse_like(health, install, pins):
    return SimpleArgs(
        health=health,
        install=install,
        health_sha256=pins.health_sha256,
        install_sha256=pins.install_sha256,
        run_id=pins.run_id,
        install_id=pins.install_id,
        health_generation=pins.health_generation,
        install_generation=pins.install_generation,
    )


class SimpleArgs:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


if __name__ == "__main__":
    unittest.main()
