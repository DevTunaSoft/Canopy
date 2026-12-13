"""Bounded CI tests for the caller-rooted software-source health executor.

All evidence is SYNTHETIC: small canonical files in TemporaryDirectory roots.
No guest, package manager, network, socket, process or real signature check is
used.  The merged software_sources evaluators are exercised unchanged.
"""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from canopy_features.backup_recovery.contract import canonical_bytes, digest_bytes
from canopy_features.software_sources import capability_manifest, source_probe
from canopy_features.source_health import executor
from tests.subtest_tables_support import assert_one_rows, assert_rows

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required


ECOSYSTEMS = capability_manifest.ECOSYSTEM_IDS
JOURNAL = "source_health.json"
POINTER = "active_health.json"
LOCK = ".source_health.lock"


def _write_raw(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)


def _write_doc(path, document):
    _write_raw(path, canonical_bytes(document))


def _read_doc(path):
    return json.loads(path.read_bytes().decode("utf-8"))


def _tree_digest(root):
    """Byte-stable snapshot of every regular file under root, excluding dirs."""
    result = {}
    for current, dirs, files in os.walk(str(root)):
        dirs.sort()
        for name in sorted(files):
            path = Path(current) / name
            result[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()).hexdigest()
    return result


def _win_kernel_stub(*, exit_ok, exit_code=259):
    """Deterministic kernel32 stand-in for read-only liveness tests (SYNTHETIC).

    ``exit_ok=False`` simulates GetExitCodeProcess failing after OpenProcess
    succeeded; no exit code is known in that case.  ``exit_code`` is written
    through the caller's byref pointer exactly as the real kernel would.
    """
    kernel = mock.Mock()
    kernel.OpenProcess.return_value = 0x1234
    kernel.CloseHandle.return_value = True

    def get_exit_code(_handle, out):
        ctypes.cast(out, ctypes.POINTER(ctypes.c_ulong)).contents.value = exit_code
        return exit_ok

    kernel.GetExitCodeProcess.side_effect = get_exit_code
    return kernel


def _observations_inventory(root, ecosystem):
    base = root / ecosystem / "observations"
    entries = []
    for path in sorted(base.iterdir(), key=lambda item: item.name):
        raw = path.read_bytes()
        entries.append([f"{ecosystem}/observations/{path.name}", len(raw),
                        hashlib.sha256(raw).hexdigest()])
    return digest_bytes(canonical_bytes({"schema": 1, "entries": entries}))


def _default_source(name):
    capabilities, provenance, signature = (
        sorted(capability_manifest.CAPABILITIES_BY_ECOSYSTEM[name]),
        sorted(capability_manifest.ECOSYSTEMS[name]["provenance"])[0],
        sorted(capability_manifest.ECOSYSTEMS[name]["signatures"])[0])
    return {
        "schema": 1,
        "ecosystem": name,
        "declaration": {
            "enabled": True,
            "on_demand": True,
            "runtime_installed_by_default": False,
            "capabilities": capabilities,
            "sources": [{
                "id": name.replace("_", "-") + "-src",
                "provenance": provenance,
                "signature": signature,
                "verified": True,
                "scope": "guest-only",
            }],
        },
    }


def _default_attestation(name, root, *, facts=None, observer="synthetic"):
    provenance, signature = (
        sorted(capability_manifest.ECOSYSTEMS[name]["provenance"])[0],
        sorted(capability_manifest.ECOSYSTEMS[name]["signatures"])[0])
    values = {key: True for key in source_probe.REQUIRED_FACT_KEYS}
    if facts:
        values.update(facts)
    return {
        "schema": 1,
        "observer": observer,
        "evidence_class": "synthetic" if observer == "synthetic" else "guest-readonly",
        "provenance": provenance,
        "signature": signature,
        "observations_digest": _observations_inventory(root, name),
        "facts": values,
    }


def build_catalog(path, *, source_mutator=None, attestation_mutator=None,
                  observation_count=2, observation_bytes=None, source_bytes=None,
                  observer="synthetic"):
    """Write a complete, canonical five-ecosystem catalog; return index digest."""
    root = Path(path)
    root.mkdir(parents=True, exist_ok=True)
    for name in ECOSYSTEMS:
        obs = root / name / "observations"
        obs.mkdir(parents=True, exist_ok=True)
        for index in range(observation_count):
            payload = (b"observation-%d-%d\n" % (ECOSYSTEMS.index(name), index))
            if observation_bytes is not None:
                payload = payload + b"x" * max(0, observation_bytes - len(payload))
            _write_raw(obs / ("obs-%d.txt" % (index + 1)), payload)
    entries = []
    for name in ECOSYSTEMS:
        attestation = _default_attestation(name, root, observer=observer)
        if attestation_mutator is not None:
            attestation_mutator(name, attestation)
        _write_doc(root / name / "attestation.json", attestation)
        source = _default_source(name)
        if source_mutator is not None:
            source_mutator(name, source)
        raw_source = canonical_bytes(source)
        if source_bytes is not None:
            raw_source = raw_source + b" " * max(0, source_bytes - len(raw_source))
        _write_raw(root / name / "source.json", raw_source)
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "catalog_index.json":
            relative = path.relative_to(root).as_posix()
            raw = path.read_bytes()
            entries.append([relative, len(raw), hashlib.sha256(raw).hexdigest()])
    entries.sort()
    index = {"schema": 1, "ecosystems": list(ECOSYSTEMS), "entries": entries}
    raw_index = canonical_bytes(index)
    _write_raw(root / "catalog_index.json", raw_index)
    return hashlib.sha256(raw_index).hexdigest()


def _replace_journal(root, document):
    _write_doc(root / JOURNAL, document)


def _state(root):
    return _read_doc(root / JOURNAL)["state"]


def _pointer(root):
    path = root / POINTER
    return _read_doc(path) if path.exists() else None


CRASH_ENV = "CANOPY_SOURCE_HEALTH_CRASH_MODE"
CRASH_RC = 97
_CRASH_STATES = {
    "evaluate_final": ("HEALTHY", "DEGRADED"),
    "quarantine_final": ("QUARANTINED",),
    "rollback_final": ("ROLLED_BACK",),
}


def _crash_child(mode, root, catalog, digest):
    """Real process exit at one pinned durable write; the lock is not cleaned."""
    # Perf cut (crash-child harness only, see setUp note): the pinned write
    # exits before delegating; every earlier write is flush+close+replace
    # visible to the parent reader without fsync.  No assertion reads fsync
    # ordering in this module.
    os.fsync = lambda _fd: None
    ex = executor.SourceHealthExecutor(Path(root), Path(catalog), digest)
    original = executor._atomic_write

    if mode == "lock_only":
        def hooked(path, raw):
            os._exit(CRASH_RC)
    else:
        target = _CRASH_STATES[mode]

        def hooked(path, raw):
            if path.name == JOURNAL:
                try:
                    document = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeError):
                    document = {}
                if document.get("state") in target:
                    os._exit(CRASH_RC)
            return original(path, raw)

    if mode == "rollback_final":
        # Leave an ABORTED journal with a retained prior pointer: that is the
        # only public path to a later rollback over a prior pointer.
        injected = {"done": False}

        def fail_pointer(path, raw):
            if path.name == POINTER and not injected["done"]:
                injected["done"] = True
                raise OSError("injected quarantine publish failure")
            return original(path, raw)

        first = ex.prepare()
        ex.evaluate(first.token)
        with mock.patch.object(executor, "_atomic_write", fail_pointer):
            ex.quarantine(first.token, ("pacman",))

    with mock.patch.object(executor, "_atomic_write", hooked):
        if mode == "lock_only":
            ex.prepare()
        elif mode == "evaluate_final":
            first = ex.prepare()
            ex.evaluate(first.token)
        elif mode == "quarantine_final":
            first = ex.prepare()
            ex.evaluate(first.token)
            ex.quarantine(first.token, ("pacman",))
        elif mode == "rollback_final":
            second_catalog = Path(catalog).with_name("catalog-2")
            second_digest = build_catalog(second_catalog, observation_count=3)
            second_ex = executor.SourceHealthExecutor(
                Path(root), second_catalog, second_digest)
            second = second_ex.prepare()
            second_ex.evaluate(second.token)
            second_ex.rollback(second.token)
        else:
            raise ValueError(mode)
    return 0


class SourceHealthExecutorTests(unittest.TestCase):
    # Perf cut (test setup only): no test in this module patches or asserts
    # os.fsync / executor._fsync_dir ordering (grep: zero fsync hits here;
    # the crash-child hooks at _crash_child wrap _atomic_write to exit/os._exit
    # BEFORE delegating, so skipping the delegated fsyncs in child mode still
    # leaves the pinned post-commit journal/pointer bytes exactly as written
    # on disk -- fsync orders durability against power loss, not visibility
    # to a later reader in the same OS).  We therefore defer fsync in the
    # parent-process tests: replace os.fsync (both executor.os and the global
    # os module share the same object here) with a no-op for the duration of
    # each test via addCleanup, restoring the real fsync afterwards.  Child
    # crash tests do not inherit this (separate process); they instead get a
    # deferred-fsync _atomic_write in _crash_child (see below), which still
    # writes+flushes+closes+replaces identically, only without syncing.
    # Assertion surface unchanged: 30 tests, no assertion edited.
    def setUp(self):
        self._real_fsync = os.fsync
        self.addCleanup(setattr, os, "fsync", self._real_fsync)
        os.fsync = lambda _fd: None
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root, self.catalog = self.base / "root", self.base / "catalog"
        self.root.mkdir()
        self.digest = build_catalog(self.catalog)
        self.ex = executor.SourceHealthExecutor(
            self.root, self.catalog, expected_index_digest=self.digest)

    def _prepared(self, ex=None):
        ex = ex or self.ex
        result = ex.prepare()
        self.assertTrue(result.ok, result.reasons)
        return result

    def _published(self, ex=None):
        ex = ex or self.ex
        first = self._prepared(ex)
        result = ex.evaluate(first.token)
        self.assertTrue(result.ok, result.reasons)
        return first, result

    def _grant_map(self, result):
        return {name: tuple(grants) for name, grants in result.grants.items()}

    def _rewrite_journal(self, **fields):
        """Read the run journal, set the named fields, and write it back."""
        _replace_journal(self.root, {**_read_doc(self.root / JOURNAL), **fields})

    def _fresh_root(self, tag, index=None, **options):
        """A private root and an executor over a catalog built for it."""
        name = "%s-%d" % (tag, index) if index is not None else tag
        root, catalog = self.base / ("root-" + name), self.base / ("catalog-" + name)
        root.mkdir()
        digest = build_catalog(catalog, **options)
        return root, executor.SourceHealthExecutor(
            root, catalog, expected_index_digest=digest)

    def _second_executor(self, tag, **options):
        """A second catalog on the same root, with its own executor."""
        catalog = self.base / ("catalog-" + tag)
        digest = build_catalog(catalog, **options)
        return executor.SourceHealthExecutor(
            self.root, catalog, expected_index_digest=digest)

    def _blocked_evaluation(self, root, ex, reason):
        """A prepared run whose evaluation must refuse, publishing nothing."""
        first = ex.prepare()
        self.assertTrue(first.ok, first.reasons)
        result = ex.evaluate(first.token)
        self.assertEqual("BLOCKED", result.status)
        self.assertIn(reason, result.reasons)
        self.assertFalse((root / POINTER).exists())

    def _refused_recovery(self, reason="concurrent-source-health-owner",
                          nonce="nonce-" + "ab" * 16):
        """Recovery must refuse by name and leave every byte of the root alone."""
        before = _tree_digest(self.root)
        blocked = self._fresh().recover(nonce)
        self.assertEqual("BLOCKED", blocked.status, blocked.reasons)
        self.assertIn(reason, blocked.reasons)
        self.assertEqual(before, _tree_digest(self.root))
        return blocked

    def _retire_and_reprepare(self, token):
        """Roll the published run back, then open a fresh one; both must be ok."""
        rolled = self._fresh().rollback(token)
        self.assertTrue(rolled.ok, rolled.reasons)
        follow_up = self._fresh().prepare()
        self.assertTrue(follow_up.ok, follow_up.reasons)

    def _interrupted(self, mode):
        """Crash a real child at one pinned write; return journal and pointer."""
        self._crash(mode)
        interrupted = _read_doc(self.root / JOURNAL)
        pointer = _pointer(self.root)
        self.assertIsNotNone(pointer)
        return interrupted, pointer

    def _recovered(self, interrupted, pointer, retained_before):
        """Recover the interrupted run; return the journal, snapshot and result."""
        recovered = self._fresh().recover(interrupted["owner_nonce"])
        self.assertTrue(recovered.ok, recovered.reasons)
        final = _read_doc(self.root / JOURNAL)
        self.assertGreaterEqual(final["generation"], pointer["generation"])
        self.assertEqual(retained_before, _tree_digest(self.root / "health"))
        self.assertFalse((self.root / LOCK).exists())
        snapshot = self._fresh().inspect()
        self.assertEqual("OK", snapshot.status, snapshot.reasons)
        return recovered, final, snapshot

    # 1 (star) -- success
    def test_01_success_healthy_publication(self):
        first, result = self._published()
        assert_rows(self, (
            ("'HEALTHY'", self.assertEqual, lambda: 'HEALTHY', lambda: result.state),
            ("'NOT_RUN'", self.assertEqual, lambda: 'NOT_RUN', lambda: result.guest_acceptance),
            ('{name: tuple(sorted(capability_manifest.CAPABILITIES_BY_ECOSY...', self.assertEqual,
             lambda: {name: tuple(sorted(capability_manifest.CAPABILITIES_BY_ECOSYSTEM[name])) for name in ECOSYSTEMS},
             lambda: self._grant_map(result)),
        ))
        pointer = _pointer(self.root)
        self.assertEqual("HEALTHY", result.state)
        self.assertEqual("NOT_RUN", pointer["guest_acceptance"])
        self.assertTrue(all(item["status"] == "HEALTHY"
                            for item in pointer["ecosystems"].values()))
        self.assertGreater(pointer["generation"], first.generation)
        self.assertEqual("HEALTHY", _state(self.root))
        retained = list((self.root / "health").iterdir())
        self.assertEqual(1, len(retained))
        before = {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in retained[0].rglob("*") if p.is_file()}
        rolled = self.ex.rollback(first.token)
        self.assertTrue(rolled.ok, rolled.reasons)
        cleaned = self.ex.cleanup(first.token)
        self.assertTrue(cleaned.ok, cleaned.reasons)
        self.assertEqual("CLEAN", _state(self.root))
        after = {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in retained[0].rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    # 2 (star) -- corruption, three subcases, no publication
    def test_02_corruption_three_ways(self):
        good_digest = self.digest
        source, attestation, observation = (
            self.catalog / "pacman" / "source.json",
            self.catalog / "apt_deb" / "attestation.json",
            self.catalog / "dnf_rpm" / "observations" / "obs-1.txt")
        good_source, good_attestation, good_observation = (
            source.read_bytes(), attestation.read_bytes(), observation.read_bytes())
        cases = (
            (source, b'{"schema":1,"schema":1}', "invalid-catalog-index"),
            (attestation, b'{"schema": 1, "observer": "synthetic"}',
             "invalid-catalog-index"),
            (observation, good_observation + b"mutated", "catalog-digest-mismatch"),
        )
        for path, raw, reason in cases:
            with self.subTest(reason=reason):
                _write_raw(path, raw)
                result = self.ex.prepare()
                self.assertEqual("BLOCKED", result.status)
                self.assertIn(reason, result.reasons)
                self.assertFalse((self.root / POINTER).exists())
                self.assertEqual([], list((self.root / "staging").iterdir())
                                 if (self.root / "staging").is_dir() else [])
                _write_raw(path, good_source if path == source else
                           good_attestation if path == attestation else good_observation)
                self.assertEqual(good_digest, build_catalog(self.catalog))

    # 3 (star) -- interruption recovery. This synthetic journal rewrite plants
    # the *final* generation; the genuine post-commit window is test_19/20.
    def test_03_interrupt_recovery(self):
        first = self._prepared()
        self._rewrite_journal(state="COLLECTING")
        (self.root / LOCK).write_bytes(b"crashed")
        recovered = self.ex.recover(first.owner_nonce)
        assert_rows(self, (
            ("'ABORTED'", self.assertEqual, lambda: 'ABORTED', lambda: recovered.state),
            ('recovered.ok', self.assertTrue, lambda: recovered.ok, lambda: recovered.reasons),
            ('[]', self.assertEqual,
             lambda: [],
             lambda: list((self.root / 'staging').iterdir()) if (self.root / 'staging').is_dir() else []),
        ))
        self.assertFalse((self.root / POINTER).exists())
        self.assertFalse((self.root / LOCK).exists())

        first2, published = self._published()
        pointer_before = (self.root / POINTER).read_bytes()
        self._rewrite_journal(state="EVALUATING")
        (self.root / LOCK).write_bytes(b"crashed")
        recovered2 = self.ex.recover(first2.owner_nonce)
        assert_rows(self, (
            ("'HEALTHY'", self.assertEqual, lambda: 'HEALTHY', lambda: recovered2.state),
            ('recovered2.ok', self.assertTrue, lambda: recovered2.ok, lambda: recovered2.reasons),
            ('pointer_before', self.assertEqual, lambda: pointer_before, lambda: (self.root / POINTER).read_bytes()),
            ("'HEALTHY'", self.assertEqual, lambda: 'HEALTHY', lambda: _state(self.root)),
        ))

    # 4 (star) -- rollback restores a prior pointer with a bumped generation
    def test_04_rollback_degraded_and_first_publication(self):
        def degrade(name, document):
            if name == "pacman":
                document["facts"]["signature_verified"] = False
        ex2 = self._second_executor("degraded", attestation_mutator=degrade)
        # First transaction on this root publishes HEALTHY with the good catalog.
        first_good, healthy = self._published()
        healthy_pointer = _pointer(self.root)
        self._rewrite_journal(state="CLEAN")
        shutil.rmtree(self.root / "staging")
        (self.root / "staging").mkdir()
        second = self._prepared(ex2)
        degraded = ex2.evaluate(second.token)
        self.assertEqual("DEGRADED", degraded.state)
        pointer = _pointer(self.root)
        self.assertEqual("QUARANTINED", pointer["ecosystems"]["pacman"]["status"])
        self.assertEqual([], pointer["ecosystems"]["pacman"]["grants"])
        self.assertTrue(all(pointer["ecosystems"][name]["status"] == "HEALTHY"
                            for name in ECOSYSTEMS if name != "pacman"))
        retained = [p for p in (self.root / "health").iterdir()]
        rolled = ex2.rollback(second.token)
        assert_rows(self, (
            ("'ROLLED_BACK'", self.assertEqual, lambda: 'ROLLED_BACK', lambda: rolled.state),
            ('rolled.ok', self.assertTrue, lambda: rolled.ok, lambda: rolled.reasons),
            ("'ROLLED_BACK' (assertEqual)", self.assertEqual, lambda: 'ROLLED_BACK', lambda: _state(self.root)),
        ))
        restored = _pointer(self.root)
        assert_rows(self, (
            ("healthy_pointer['ecosystems']", self.assertEqual,
             lambda: healthy_pointer['ecosystems'],
             lambda: restored['ecosystems']),
            ("restored['generation']", self.assertGreater,
             lambda: restored['generation'],
             lambda: pointer['generation']),
            ('len(retained)', self.assertEqual,
             lambda: len(retained),
             lambda: len(list((self.root / 'health').iterdir()))),
        ))

        # A fresh root has no prior pointer: rollback removes it instead.
        fresh_root = self.base / "root-first"
        fresh_root.mkdir()
        ex3 = executor.SourceHealthExecutor(fresh_root, self.catalog,
                                            expected_index_digest=self.digest)
        first, published = self._published(ex3)
        self.assertIsNone(_read_doc(fresh_root / JOURNAL)["previous_pointer_digest"])
        rolled3 = ex3.rollback(first.token)
        self.assertTrue(rolled3.ok, rolled3.reasons)
        self.assertFalse((fresh_root / POINTER).exists())
        self.assertTrue((fresh_root / "health").is_dir())

    # 5 (star) -- owner gate, nonce and read-only CLI
    def test_05_owner_gate(self):
        (self.root / LOCK).write_bytes(b"other-writer")
        before = _tree_digest(self.root)
        for result in (self.ex.prepare(), self.ex.evaluate("health-1-1"),
                       self.ex.quarantine("health-1-1", ("pacman",)),
                       self.ex.rollback("health-1-1"),
                       self.ex.cleanup("health-1-1")):
            self.assertEqual("BLOCKED", result.status)
            self.assertIn("concurrent-source-health-owner", result.reasons)
        self.assertEqual(before, _tree_digest(self.root))
        (self.root / LOCK).unlink()
        first = self._prepared()
        self.assertIn("stale-owner-nonce", self.ex.recover("nonce-wrong").reasons)
        # A digest compared against itself pins nothing.  The completed prepare
        # and the refused recovery must both have released the lock, a copy of
        # the root must digest the same, and then a second writer's edits must
        # make both halves of the gate notice: the digest by differing, the
        # executor by refusing.
        self.assertFalse((self.root / LOCK).exists(),
                         "prepare or the refused recovery left the owner lock")
        before = _tree_digest(self.root)
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "root"
            shutil.copytree(self.root, copy)
            self.assertEqual(before, _tree_digest(copy))
            # Same path set, different bytes: a digest that only listed files
            # would pass here and leave every unchanged-bytes check vacuous.
            (copy / JOURNAL).write_bytes((copy / JOURNAL).read_bytes() + b" ")
            self.assertNotEqual(before, _tree_digest(copy),
                                "_tree_digest ignores file contents")
            (copy / LOCK).write_bytes(b"other-writer")
            mutated = _tree_digest(copy)
            self.assertNotEqual(
                before, mutated,
                "_tree_digest cannot tell two different roots apart, so the "
                "unchanged-bytes assertions in this module prove nothing")
            blocked = executor.SourceHealthExecutor(
                copy, self.catalog, expected_index_digest=self.digest).prepare()
            self.assertEqual("BLOCKED", blocked.status, blocked.reasons)
            self.assertIn("concurrent-source-health-owner", blocked.reasons)
            self.assertEqual(mutated, _tree_digest(copy),
                             "a refused prepare wrote into the root")
        self.assertEqual(before, _tree_digest(self.root))
        # Recovery is the only operation allowed to rotate a stale lock.
        (self.root / LOCK).write_bytes(b"crashed")
        rotated = self.ex.recover(first.owner_nonce)
        self.assertTrue(rotated.ok, rotated.reasons)
        self.assertFalse((self.root / LOCK).exists())
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                executor.main(["--root", str(self.root), "prepare"])
        source = __import__("inspect").getsource(executor.main)
        assert_rows(self, (
            ("'prepare'", self.assertNotIn, lambda: 'prepare', lambda: source),
            ("'quarantine'", self.assertNotIn, lambda: 'quarantine', lambda: source),
            ("'rollback'", self.assertNotIn, lambda: 'rollback', lambda: source),
        ))

    # 6 -- forged guest claim
    def test_06_forged_guest_claim(self):
        def forge(name, document):
            document["guest_executed"] = True
        ex2 = self._second_executor("forged", attestation_mutator=forge)
        first = self._prepared(ex2)
        result = ex2.evaluate(first.token)
        self.assertEqual("BLOCKED", result.status)
        self.assertIn("guest-execution-claimed", result.reasons)
        self.assertFalse((self.root / POINTER).exists())
        # The merged evaluator still reports NOT_RUN for a forged guest claim.
        report = source_probe.evaluate_probe(
            capability_manifest.evaluate_manifest(self._manifest()),
            {"schema_version": 1, "context": "guest", "guest_executed": True,
             "evidence_class": "guest-readonly", "ecosystems": {}})
        self.assertEqual("NOT_RUN", report.guest_acceptance)
        self.assertFalse((self.root / POINTER).exists())

        def mismatch(name, document):
            document["observer"] = "synthetic"
            document["evidence_class"] = "guest-readonly"
        ex3 = self._second_executor("mismatch", attestation_mutator=mismatch)
        first3 = self._prepared(ex3)
        blocked = ex3.evaluate(first3.token)
        self.assertIn("invalid-attestation", blocked.reasons)

    def _manifest(self):
        document = {
            "schema_version": 1, "target": "lacos-guest",
            "no_core_mutation": True, "foreign_host_repo_mixing": False,
            "paid_tiers": False, "telemetry": False,
            "duplicate_always_on_services": False, "ecosystems": {},
        }
        for name in ECOSYSTEMS:
            document["ecosystems"][name] = _default_source(name)["declaration"]
        return document

    # 7 -- invalid manifest, three subcases
    def test_07_invalid_manifest(self):
        cases = (
            (lambda n, d: d["declaration"]["capabilities"].append("privileged"),
             "invalid-source-manifest"),
            (lambda n, d: d.update(ecosystem="unknown-ecosystem"),
             "invalid-source-manifest"),
            (lambda n, d: d["declaration"].update(enabled="yes"),
             "invalid-source-manifest"),
        )
        for index, (mutator, reason) in enumerate(cases):
            with self.subTest(index=index):
                root, ex = self._fresh_root(
                    "manifest", index, source_mutator=mutator)
                self._blocked_evaluation(root, ex, reason)

    # 8 -- unknown provenance and signature scheme
    def test_08_unknown_provenance_signature(self):
        cases = (
            (lambda n, d: d.update(provenance="unknown-upstream"),
             "provenance-unknown"),
            (lambda n, d: d.update(signature="magic-signature"),
             "signature-scheme-unknown"),
        )
        for index, (mutator, reason) in enumerate(cases):
            with self.subTest(reason=reason):
                root, ex = self._fresh_root(
                    "att", index, attestation_mutator=mutator)
                self._blocked_evaluation(root, ex, reason)

    # 9 -- merged policy import identity
    def test_09_merged_policy_identity(self):
        assert_rows(self, (
            ('capability_manifest.evaluate_manifest', self.assertIs, lambda: capability_manifest.evaluate_manifest, lambda: executor.evaluate_manifest),
            ('source_probe.evaluate_probe', self.assertIs, lambda: source_probe.evaluate_probe, lambda: executor.evaluate_probe),
            ('capability_manifest.ECOSYSTEMS', self.assertIs, lambda: capability_manifest.ECOSYSTEMS, lambda: executor.ECOSYSTEMS),
            ('capability_manifest.ECOSYSTEM_IDS', self.assertEqual, lambda: capability_manifest.ECOSYSTEM_IDS, lambda: executor.ECOSYSTEM_IDS),
            ('source_probe.REQUIRED_FACT_KEYS', self.assertIs, lambda: source_probe.REQUIRED_FACT_KEYS, lambda: executor.REQUIRED_FACT_KEYS),
            ('source_probe.FACT_RULES', self.assertIs, lambda: source_probe.FACT_RULES, lambda: executor.FACT_RULES),
        ))

    # 10 -- unsafe paths
    def test_10_unsafe_paths(self):
        for bad in ("..", "", None, 17, b"root", "bad\x00root"):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(executor.SourceHealthError) as caught:
                    executor.SourceHealthExecutor(
                        bad, self.catalog, expected_index_digest=self.digest)
                self.assertIn(caught.exception.reason,
                              ("unsafe-root", "unsafe-catalog"))
        for bad in ("..", "", None, 17, b"catalog", "bad\x00catalog"):
            with self.subTest(catalog=repr(bad)):
                with self.assertRaises(executor.SourceHealthError) as caught:
                    executor.SourceHealthExecutor(
                        self.root, bad, expected_index_digest=self.digest)
                self.assertIn(caught.exception.reason,
                              ("unsafe-root", "unsafe-catalog"))
        outside = self.base / "outside.txt"
        outside.write_bytes(b"secret")
        link = self.catalog / "apt_deb" / "observations" / "escape.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this host")
        with self.assertRaises(executor.SourceHealthError) as caught:
            executor.digest_catalog(self.catalog)
        self.assertEqual("unsafe-catalog", caught.exception.reason)

    # 11 -- untrusted durable bytes are never trusted or overwritten
    def test_11_untrusted_durable_state(self):
        _, published = self._published()
        journal_path, pointer_path = self.root / JOURNAL, self.root / POINTER
        good_journal, good_pointer = journal_path.read_bytes(), pointer_path.read_bytes()
        cases = (
            (journal_path, b'{"schema":1,"schema":1}', "untrusted-durable-state"),
            (pointer_path, canonical_bytes({"schema": 999}),
             "untrusted-durable-state"),
            (journal_path, b'{"schema":1,' + b" " * (1024 * 1024 + 1),
             "untrusted-durable-state"),
        )
        for path, raw, reason in cases:
            with self.subTest(path=path.name):
                current_journal, current_pointer = (
                    journal_path.read_bytes(), pointer_path.read_bytes())
                _write_raw(path, raw)
                snapshot = _tree_digest(self.root)
                blocked = self.ex.prepare()
                self.assertEqual("BLOCKED", blocked.status)
                self.assertIn(reason, blocked.reasons)
                self.assertEqual("UNKNOWN", self.ex.inspect().state)
                self.assertEqual(snapshot, _tree_digest(self.root))
                _write_raw(journal_path, current_journal)
                _write_raw(pointer_path, current_pointer)
        self.assertEqual(good_journal, journal_path.read_bytes())
        self.assertEqual(good_pointer, pointer_path.read_bytes())

    # 12 -- pointer/journal disagreement freezes
    def test_12_pointer_journal_disagreement(self):
        first, published = self._published()
        pointer = _pointer(self.root)
        pointer["run_id"] = "run-" + "1" * 28
        _write_doc(self.root / POINTER, pointer)
        before, snap = _tree_digest(self.root), self.ex.inspect()
        self.assertEqual("BLOCKED", snap.status)
        self.assertIn("pointer-mismatch", snap.reasons)
        for result in (self.ex.prepare(), self.ex.evaluate(first.token),
                       self.ex.quarantine(first.token, ("pacman",)),
                       self.ex.rollback(first.token),
                       self.ex.cleanup(first.token)):
            self.assertEqual("BLOCKED", result.status)
        self.assertEqual(before, _tree_digest(self.root))

    # 13 -- staged byte mutation
    def test_13_staged_byte_mutation(self):
        first = self._prepared()
        staged = list((self.root / "staging").iterdir())[0]
        target = staged / "pacman" / "observations" / "obs-1.txt"
        target.write_bytes(target.read_bytes() + b"mutated")
        result = self.ex.evaluate(first.token)
        self.assertEqual("BLOCKED", result.status)
        self.assertIn("catalog-digest-mismatch", result.reasons)
        self.assertFalse((self.root / POINTER).exists())
        self.assertEqual("ABORTED", _state(self.root))

    # 14 -- pointer publish failure after promote is undone
    def test_14_publish_failure_undo(self):
        first = self._prepared()
        with mock.patch.object(executor, "_pointer_publish_gate",
                               side_effect=OSError("injected")):
            result = self.ex.evaluate(first.token)
        assert_rows(self, (
            ("'BLOCKED'", self.assertEqual, lambda: 'BLOCKED', lambda: result.status),
            ("'pointer-publish-failed'", self.assertIn, lambda: 'pointer-publish-failed', lambda: result.reasons),
            ("'ABORTED'", self.assertEqual, lambda: 'ABORTED', lambda: _state(self.root)),
        ))
        self.assertFalse((self.root / POINTER).exists())
        self.assertEqual({"staging", "health"},
                         {p.name for p in self.root.iterdir() if p.is_dir()})
        self.assertEqual([], list((self.root / "health").iterdir()))

    # 15 -- restore failure freezes into NEEDS_REVIEW
    def test_15_restore_failure_needs_review(self):
        first, result = self._published()
        original = (self.root / POINTER).read_bytes()
        self._rewrite_journal(state="HEALTHY", token=first.token)
        with mock.patch.object(executor, "_pointer_publish_gate",
                               side_effect=OSError("injected")):
            rolled = self.ex.rollback(first.token)
        assert_rows(self, (
            ("'BLOCKED'", self.assertEqual, lambda: 'BLOCKED', lambda: rolled.status),
            ("'restore-failed'", self.assertIn, lambda: 'restore-failed', lambda: rolled.reasons),
            ("'NEEDS_REVIEW'", self.assertEqual, lambda: 'NEEDS_REVIEW', lambda: _state(self.root)),
            ('original', self.assertEqual, lambda: original, lambda: (self.root / POINTER).read_bytes()),
        ))
        for blocked in (self.ex.prepare(), self.ex.evaluate(first.token),
                        self.ex.rollback(first.token),
                        self.ex.quarantine(first.token, ("pacman",)),
                        self.ex.cleanup(first.token)):
            self.assertEqual("BLOCKED", blocked.status)
            self.assertIn("untrusted-durable-state", blocked.reasons)

    # 16 -- bounds
    def test_16_bounds(self):
        cases = (
            (dict(observation_count=5), "catalog-bound-exceeded"),
            (dict(observation_bytes=executor.MAX_OBSERVATION_BYTES + 1),
             "catalog-bound-exceeded"),
            (dict(source_bytes=executor.MAX_DOC_BYTES + 1),
             "catalog-bound-exceeded"),
        )
        for index, (options, reason) in enumerate(cases):
            with self.subTest(index=index):
                root, ex = self._fresh_root("bound", index, **options)
                result = ex.prepare()
                self.assertEqual("BLOCKED", result.status)
                self.assertIn(reason, result.reasons)
                self.assertFalse((root / POINTER).exists())
        # Generation cap
        first = self._prepared()
        self._rewrite_journal(generation=executor.MAX_GENERATION, state="CLEAN")
        shutil.rmtree(self.root / "staging")
        (self.root / "staging").mkdir()
        blocked = self.ex.prepare()
        self.assertEqual("BLOCKED", blocked.status)
        self.assertIn("generation-limit-exceeded", blocked.reasons)
        # Retained snapshot cap
        root = self.base / "root-retained"
        root.mkdir()
        (root / "health").mkdir()
        for index in range(executor.MAX_RETAINED):
            (root / "health" / ("run-%d" % index)).mkdir()
        self.assertIn("retained-limit-exceeded", executor.SourceHealthExecutor(
            root, self.catalog, expected_index_digest=self.digest).prepare().reasons)

    # 17 -- stale, wrong and spent tokens and nonces
    def test_17_tokens_and_nonces(self):
        first = self._prepared()
        self.assertIn("stale-token", self.ex.evaluate("health-1-2").reasons)
        self.assertIn("stale-token", self.ex.evaluate("").reasons)
        result = self.ex.evaluate(first.token)
        self.assertTrue(result.ok, result.reasons)
        self.assertIn("stale-token", self.ex.evaluate(first.token).reasons)
        self.assertTrue(self.ex.rollback(first.token).ok)
        self.assertTrue(self.ex.cleanup(first.token).ok)
        assert_rows(self, (
            ("'stale-token'", self.assertIn, lambda: 'stale-token', lambda: self.ex.evaluate(first.token).reasons),
            ("'stale-token' (assertIn)", self.assertIn,
             lambda: 'stale-token',
             lambda: self.ex.quarantine(first.token, ('pacman',)).reasons),
            ("'stale-owner-nonce'", self.assertIn,
             lambda: 'stale-owner-nonce',
             lambda: self.ex.recover('nonce-' + '0' * 32).reasons),
        ))

    # 18 -- restart after a terminal state; CLI
    def test_18_restart_after_terminal_cli(self):
        first, _ = self._published()
        rolled = self.ex.rollback(first.token)
        self.assertTrue(rolled.ok, rolled.reasons)
        next_run = self._prepared()
        self.assertEqual("COLLECTED", next_run.state)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, executor.main(["--root", str(self.root), "inspect"]))
        lines = [line for line in out.getvalue().splitlines() if line.strip()]
        self.assertEqual(1, len(lines))
        document = json.loads(lines[0])
        self.assertEqual("NOT_RUN", document["guest_acceptance"])
        before = _tree_digest(self.root)
        with contextlib.redirect_stdout(io.StringIO()):
            rc2 = executor.main(["--root", str(self.root), "recover",
                                 "--owner-nonce", "nonce-" + "0" * 32])
        assert_rows(self, (
            ('2', self.assertEqual, lambda: 2, lambda: rc2),
            ('before', self.assertEqual, lambda: before, lambda: _tree_digest(self.root)),
            ("'COLLECTED'", self.assertEqual, lambda: 'COLLECTED', lambda: _state(self.root)),
        ))


    # 19-23 -- genuine process-exit interruption windows (D1/D2) and controls

    def _crash(self, mode):
        resolved = Path(__file__).resolve()
        environment = dict(os.environ)
        environment[CRASH_ENV] = mode
        environment["PYTHONPATH"] = (str(resolved.parents[1]) + os.pathsep
                                     + environment.get("PYTHONPATH", ""))
        completed = run_required(
            [sys.executable, str(resolved), mode, str(self.root), str(self.catalog),
            self.digest],
            120, env=environment, text=False,
            label="python source health crash child")
        self.assertEqual(
            CRASH_RC, completed.returncode,
            completed.stderr.decode("utf-8", "replace")[-2000:])
        return completed

    def _fresh(self):
        return executor.SourceHealthExecutor(
            self.root, self.catalog, expected_index_digest=self.digest)

    def test_19_evaluate_post_commit_crash_recovers(self):
        interrupted, pointer = self._interrupted("evaluate_final")
        self.assertEqual("EVALUATING", interrupted["state"])
        self.assertGreater(pointer["generation"], interrupted["generation"])
        self.assertTrue((self.root / LOCK).exists())
        pointer_bytes, retained_before = (
            (self.root / POINTER).read_bytes(), _tree_digest(self.root / "health"))

        recovered, final, snapshot = self._recovered(
            interrupted, pointer, retained_before)
        assert_rows(self, (
            ('recovered.state', self.assertIn, lambda: recovered.state, lambda: ('HEALTHY', 'DEGRADED')),
            ('pointer_bytes', self.assertEqual, lambda: pointer_bytes, lambda: (self.root / POINTER).read_bytes()),
            ("final['state']", self.assertEqual, lambda: final['state'], lambda: snapshot.state),
        ))
        self._retire_and_reprepare(final["token"])

    def test_20_quarantine_post_commit_crash_recovers(self):
        interrupted, pointer = self._interrupted("quarantine_final")
        assert_rows(self, (
            ("'QUARANTINING'", self.assertEqual, lambda: 'QUARANTINING', lambda: interrupted['state']),
            ("pointer['generation']", self.assertGreater, lambda: pointer['generation'], lambda: interrupted['generation']),
            ("'QUARANTINED'", self.assertEqual, lambda: 'QUARANTINED', lambda: pointer['ecosystems']['pacman']['status']),
            ('[]', self.assertEqual, lambda: [], lambda: pointer['ecosystems']['pacman']['grants']),
        ))
        self.assertTrue((self.root / LOCK).exists())
        retained_before = _tree_digest(self.root / "health")

        recovered, final, snapshot = self._recovered(
            interrupted, pointer, retained_before)
        self.assertEqual("QUARANTINED", recovered.state)
        self.assertEqual("QUARANTINED", snapshot.state)
        self._retire_and_reprepare(final["token"])

    def test_21_lock_only_crash_is_rotatable_by_supervisor(self):
        self._crash("lock_only")
        assert_one_rows(self, (
            ('(self.root / JOURNAL).exists()', self.assertFalse, lambda: (self.root / JOURNAL).exists()),
            ('(self.root / POINTER).exists()', self.assertFalse, lambda: (self.root / POINTER).exists()),
            ('(self.root / LOCK).exists()', self.assertTrue, lambda: (self.root / LOCK).exists()),
        ))
        lock_bytes = (self.root / LOCK).read_bytes()

        refused = self._fresh().recover("not-a-nonce")
        assert_rows(self, (
            ("'BLOCKED'", self.assertEqual, lambda: 'BLOCKED', lambda: refused.status),
            ("'stale-owner-nonce'", self.assertIn, lambda: 'stale-owner-nonce', lambda: refused.reasons),
            ('lock_bytes', self.assertEqual, lambda: lock_bytes, lambda: (self.root / LOCK).read_bytes()),
        ))

        recovered = self._fresh().recover("nonce-" + "ab" * 16)
        self.assertEqual("OK", recovered.status, recovered.reasons)
        self.assertEqual("NONE", recovered.state)
        self.assertIn("no-transaction", recovered.reasons)
        self.assertFalse((self.root / LOCK).exists())
        self.assertFalse((self.root / JOURNAL).exists())
        follow_up = self._prepared(self._fresh())
        self.assertTrue((self.root / JOURNAL).exists())

    def test_25_live_owner_lock_is_never_rotated(self):
        (self.root / LOCK).write_bytes(str(os.getpid()).encode("ascii"))
        self._refused_recovery(nonce="nonce-" + "cd" * 16)
        prepared = self._fresh().prepare()
        self.assertEqual("BLOCKED", prepared.status)
        self.assertIn("concurrent-source-health-owner", prepared.reasons)

    def test_26_liveness_probe_never_signals_the_recorded_writer(self):
        """On Windows os.kill(pid, 0) terminates the writer; a probe must not."""
        if os.name != "nt":
            self.skipTest("Windows-only destructive os.kill(pid, 0) probe")
        child = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.readline()"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: child.kill() if child.poll() is None else None)
        try:
            (self.root / LOCK).write_bytes(str(child.pid).encode("ascii"))
            with mock.patch.object(
                    executor.os, "kill",
                    side_effect=AssertionError("destructive liveness probe")):
                self.assertFalse(executor._lock_pid_is_dead(self.root))
            deadline = time.monotonic() + 3.0
            while child.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertIsNone(child.poll(),
                              "liveness probe terminated a live lock owner")
        finally:
            if child.poll() is None:
                child.stdin.write(b"\n")
                child.stdin.flush()
            child.communicate(timeout=15)

    def test_27_stale_lock_rotation_uses_read_only_liveness_probe(self):
        """A dead writer rotates; a live writer blocks, without any signal."""
        dead_pid, live_pid, probed = 4100000000, 4100000001, []

        def fake_probe(pid):
            probed.append(pid)
            return pid == live_pid

        with mock.patch.object(executor, "_pid_is_live", fake_probe), \
                mock.patch.object(executor.os, "kill",
                                  side_effect=AssertionError("destructive probe")):
            live_bytes = str(live_pid).encode("ascii")
            (self.root / LOCK).write_bytes(live_bytes)
            self._refused_recovery(nonce="nonce-" + "ef" * 16)
            self.assertEqual(live_bytes, (self.root / LOCK).read_bytes())

            (self.root / LOCK).write_bytes(str(dead_pid).encode("ascii"))
            stale = self._fresh().recover("nonce-" + "ab" * 16)
            self.assertEqual("OK", stale.status, stale.reasons)
            self.assertIn("no-transaction", stale.reasons)
            self.assertFalse((self.root / LOCK).exists())
            self.assertFalse((self.root / JOURNAL).exists())
            self.assertTrue(self._fresh().prepare().ok)
            self.assertEqual([live_pid, dead_pid], probed)

    def test_28_unprobeable_pid_lock_is_never_rotated(self):
        """Malformed or out-of-range PIDs are unknown, never proven dead."""
        for raw in (b"crashed", b"0", b"-1", b"9" * 32):
            (self.root / LOCK).write_bytes(raw)
            self.assertFalse(executor._lock_pid_is_dead(self.root))
            self._refused_recovery(nonce="nonce-" + "12" * 16)
            (self.root / LOCK).unlink()

    def test_29_failed_exit_code_query_is_live_and_never_rotates(self):
        """A failed GetExitCodeProcess proves nothing: fail closed, no rotation."""
        kernel, lock_bytes = _win_kernel_stub(exit_ok=False, exit_code=0), b"424242"
        (self.root / LOCK).write_bytes(lock_bytes)
        host_os_name, host_path_type = os.name, type(self.root)
        with mock.patch.object(executor, "_is_win32", return_value=True), \
                mock.patch.object(executor, "_win32_kernel",
                                  return_value=kernel), \
                mock.patch.object(executor, "_win32_last_error", return_value=5), \
                mock.patch.object(executor.os, "kill",
                                  side_effect=AssertionError("destructive probe")):
            self.assertEqual(host_os_name, os.name,
                             "host platform must not be mutated")
            self.assertIs(host_path_type, type(self.root),
                          "pathlib flavour must not be mutated")
            self.assertTrue(executor._pid_is_live(424242))
            self.assertFalse(executor._lock_pid_is_dead(self.root))
            self._refused_recovery(nonce="nonce-" + "34" * 16)
            self.assertEqual(lock_bytes, (self.root / LOCK).read_bytes())
            self.assertFalse(list(self.root.glob(LOCK + ".rotated-*")))
        self.assertGreaterEqual(kernel.OpenProcess.call_count, 1)
        kernel.OpenProcess.assert_any_call(
            executor._QUERY_LIMITED_INFORMATION, False, 424242)
        self.assertGreaterEqual(kernel.GetExitCodeProcess.call_count, 1)
        self.assertGreaterEqual(kernel.CloseHandle.call_count, 1)
        kernel.CloseHandle.assert_any_call(0x1234)

    def test_30_proven_dead_exit_code_still_rotates(self):
        """A successful query returning a real exit code remains rotatable."""
        kernel = _win_kernel_stub(exit_ok=True, exit_code=0)
        (self.root / LOCK).write_bytes(b"424243")
        host_os_name, host_path_type = os.name, type(self.root)
        with mock.patch.object(executor, "_is_win32", return_value=True), \
                mock.patch.object(executor, "_win32_kernel",
                                  return_value=kernel), \
                mock.patch.object(executor, "_win32_last_error", return_value=5), \
                mock.patch.object(executor.os, "kill",
                                  side_effect=AssertionError("destructive probe")):
            self.assertEqual(host_os_name, os.name,
                             "host platform must not be mutated")
            self.assertIs(host_path_type, type(self.root),
                          "pathlib flavour must not be mutated")
            self.assertFalse(executor._pid_is_live(424243))
            self.assertTrue(executor._lock_pid_is_dead(self.root))
            recovered = self._fresh().recover("nonce-" + "56" * 16)
            self.assertEqual("OK", recovered.status, recovered.reasons)
            self.assertIn("no-transaction", recovered.reasons)
            self.assertFalse((self.root / LOCK).exists())
            self.assertTrue(self._fresh().prepare().ok)
        self.assertGreaterEqual(kernel.GetExitCodeProcess.call_count, 1)
        self.assertGreaterEqual(kernel.CloseHandle.call_count, 1)
        kernel.CloseHandle.assert_any_call(0x1234)

    def test_22_rollback_pointer_digest_continuity_controls(self):
        first = self._prepared()
        first_publish = self.ex.evaluate(first.token)
        self.assertTrue(first_publish.ok, first_publish.reasons)

        # An injected pointer-publish failure in quarantine restores the prior
        # pointer with a bumped generation and leaves an ABORTED journal: the
        # public precondition for a later rollback over a prior pointer.
        original, injected = executor._atomic_write, {"done": False}

        def fail_pointer(path, raw):
            if path.name == POINTER and not injected["done"]:
                injected["done"] = True
                raise OSError("injected quarantine publish failure")
            return original(path, raw)

        with mock.patch.object(executor, "_atomic_write", fail_pointer):
            failed = self.ex.quarantine(first.token, ("pacman",))
        self.assertIn("quarantine-failed", failed.reasons)
        pointer_before = _pointer(self.root)
        self.assertIsNotNone(pointer_before)
        # source_health pointers carry a snapshot digest, not a second pointer
        # digest; rollback continuity is judged from the retained bytes and run.
        self.assertNotIn("previous_pointer_digest", pointer_before)
        retained_before, ex2 = (_tree_digest(self.root / "health"),
                                self._second_executor("2", observation_count=3))
        second, second_publish = self._published(ex2)
        rolled = ex2.rollback(second.token)
        self.assertTrue(rolled.ok, rolled.reasons)
        self.assertEqual("ROLLED_BACK", rolled.state)

        restored = _pointer(self.root)
        assert_rows(self, (
            ("'previous_pointer_digest'", self.assertNotIn, lambda: 'previous_pointer_digest', lambda: restored),
            ('{key: value for key, value in pointer_before.items() if key !...', self.assertEqual,
             lambda: {key: value for key, value in pointer_before.items() if key != 'generation'},
             lambda: {key: value for key, value in restored.items() if key != 'generation'}),
            ("restored['generation']", self.assertGreater,
             lambda: restored['generation'],
             lambda: pointer_before['generation']),
        ))
        journal = _read_doc(self.root / JOURNAL)
        self.assertLessEqual(restored["generation"], journal["generation"])
        retained_after = _tree_digest(self.root / "health")
        for name, digest in retained_before.items():
            self.assertEqual(digest, retained_after[name])
        snapshot = ex2.inspect()
        self.assertEqual("OK", snapshot.status, snapshot.reasons)
        recovered = ex2.recover(journal["owner_nonce"])
        self.assertTrue(recovered.ok, recovered.reasons)
        follow_up = ex2.prepare()
        self.assertTrue(follow_up.ok, follow_up.reasons)

    def test_23_rollback_post_commit_crash_recovers_writable_root(self):
        interrupted, pointer = self._interrupted("rollback_final")
        self.assertEqual("ROLLING_BACK", interrupted["state"])
        self.assertGreater(pointer["generation"], interrupted["generation"])
        recovered = self._fresh().recover(interrupted["owner_nonce"])
        self.assertTrue(recovered.ok, recovered.reasons)
        self.assertEqual("ROLLED_BACK", recovered.state)
        final = _read_doc(self.root / JOURNAL)
        self.assertGreaterEqual(final["generation"], pointer["generation"])
        self.assertEqual("OK", self._fresh().inspect().status)
        follow_up = self._fresh().prepare()
        self.assertTrue(follow_up.ok, follow_up.reasons)

    def test_24_forged_commit_pointer_stays_frozen(self):
        for mutate in ("run_id", "decision_digest"):
            with self.subTest(mutate=mutate):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                saved_root, saved_catalog = self.root, self.catalog
                try:
                    self.root = Path(tmp.name) / "root"
                    self.root.mkdir()
                    self.catalog = Path(tmp.name) / "catalog"
                    build_catalog(self.catalog)
                    self.ex = executor.SourceHealthExecutor(
                        self.root, self.catalog, expected_index_digest=self.digest)
                    self._crash("evaluate_final")
                    interrupted = _read_doc(self.root / JOURNAL)
                    forged = _pointer(self.root)
                    if mutate == "run_id":
                        forged["run_id"] = "run-" + "b" * 28
                    else:
                        name = sorted(forged["ecosystems"])[0]
                        forged["ecosystems"][name]["decision_digest"] = "0" * 64
                    _write_doc(self.root / POINTER, forged)
                    durable_paths = (
                        self.root / JOURNAL, self.root / POINTER,
                        self.root / "health")
                    before = _tree_digest(self.root)
                    recovered = self._fresh().recover(interrupted["owner_nonce"])
                    self.assertEqual("BLOCKED", recovered.status)
                    self.assertIn("pointer-mismatch", recovered.reasons)
                    after = _tree_digest(self.root)
                    for path in durable_paths:
                        if path.is_dir():
                            self.assertEqual(
                                {name: value for name, value in before.items()
                                 if name.startswith("health/")},
                                {name: value for name, value in after.items()
                                 if name.startswith("health/")})
                        else:
                            key = path.relative_to(self.root).as_posix()
                            self.assertEqual(before[key], after[key])
                finally:
                    self.root, self.catalog, self.ex = (
                        saved_root, saved_catalog,
                        executor.SourceHealthExecutor(
                            saved_root, saved_catalog,
                            expected_index_digest=self.digest))


if __name__ == "__main__":
    if CRASH_ENV in os.environ:
        mode = os.environ[CRASH_ENV]
        _crash_child(mode, sys.argv[2], sys.argv[3], sys.argv[4])
        sys.exit(0)
    unittest.main()
