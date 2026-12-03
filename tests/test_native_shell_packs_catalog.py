"""Bounded eight-initial-Shell-Pack inventory contract (metadata only).

The eight first-party identities, their free-by-construction bindings, the
one-host shared-core ownership and the synthetic switch ledger are checked
without loading QML or touching a desktop session.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from canopy_features.settings import shell_pack_manifest as m
from tools.protected_asset_guard import check as check_protected_assets
from tools.check_shell_pack import (
    CAPABILITIES,
    INITIAL_CATALOG,
    PackValidationError,
    validate_catalog,
    validate_pack,
)

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "tools" / "shell_packs"
TRUNK_REF = "origin/integration/canopy-plasma6-20261127"
# Paths whose bytes must never move for an initial-catalog change. Classic
# keeps its approved identity, artwork and settings surface untouched.
PROTECTED_PATHS = (
    "prototype/classic",
    "docs/CLASSIC*",
    "canopy_features/settings/persisted_preferences.py",
)
BANNED_MANIFEST = (
    "paid", "purchase", "subscription", "activation", "unlock", "telemetry",
    "http://", "https://", "dbus", "daemon",
)
QML_HOOKS = (
    "Timer", "NetworkRequest", "createQmlObject", "Process", "DBus",
    "Qt.createComponent", "WebSocket",
)


def _git(*args, check=True, root=ROOT):
    """Run git with an argv list against a checkout and return the result."""
    result = subprocess.run(
        ["git", *args], cwd=str(root), capture_output=True, text=True,
        timeout=60, shell=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def fork_point(root=ROOT, base_refs=None):
    """Return the commit this change's own delta is measured from.

    A pinned base SHA is wrong the moment the base branch advances: the diff
    then reports the base's newer commits as work done here. The anchor is
    therefore resolved at runtime -- the merge-base with the PR base branch
    when that ref is fetched, otherwise the first parent of a merge head
    (which is what a GitHub merge ref and an integration merge both are).

    Raises when neither anchor exists (a depth-1 checkout whose head is not a
    merge); the caller then falls back to the byte pins.
    """
    candidates = list(base_refs or [])
    if not candidates:
        base_ref = os.environ.get("GITHUB_BASE_REF")
        if base_ref:
            candidates.append(f"origin/{base_ref}")
        candidates.append(TRUNK_REF)
    for ref in candidates:
        found = _git("merge-base", "HEAD", ref, check=False, root=root)
        if found.returncode == 0 and found.stdout.strip():
            return found.stdout.strip()
    parents = _git(
        "rev-list", "--parents", "-n", "1", "HEAD", root=root
    ).stdout.split()[1:]
    if len(parents) >= 2:
        return parents[0]
    raise AssertionError(
        "cannot resolve the base commit: no base branch ref and not a merge "
        f"head (git fetch origin {TRUNK_REF.split('/', 1)[1]})"
    )


def definition(**overrides):
    values = {
        "builtin_id": m.MODERN_BUILTIN_ID,
        "manifest_id": m.MODERN_MANIFEST_ID,
        "name": "Modern",
        "capabilities": frozenset({"app-launcher"}),
        "entrypoint": "ui/Main.qml",
        "source": "tools/shell_packs/modern",
    }
    values.update(overrides)
    return m.PackDefinition(**values)


class InitialShellPackCatalogTests(unittest.TestCase):
    def test_initial_eight_identities_are_bounded_and_unique(self):
        self.assertEqual(len(m.INITIAL_PACK_IDS), 8)
        self.assertEqual(len(set(m.INITIAL_PACK_IDS)), 8)
        self.assertEqual(m.MAX_DEFINITIONS, 8)
        self.assertEqual(m.BUILTIN_IDS, frozenset(m.INITIAL_PACK_IDS))
        self.assertEqual(len(m.CATALOG_IDS), 7)
        self.assertEqual(tuple(m.CATALOG_IDS), m.INITIAL_PACK_IDS[1:])
        self.assertEqual(m.CATALOG_IDS[m.MODERN_BUILTIN_ID], m.MODERN_MANIFEST_ID)
        self.assertEqual(set(INITIAL_CATALOG.values()), set(m.CATALOG_IDS.values()))

    def test_inventory_snapshot_contains_all_eight(self):
        snap = m.inventory_snapshot()
        self.assertEqual(snap.problems, ())
        self.assertEqual(snap.checked_manifests, 7)
        self.assertEqual(
            tuple(item.builtin_id for item in snap.definitions),
            m.INITIAL_PACK_IDS,
        )
        classic = snap.get(m.CLASSIC_BUILTIN_ID)
        self.assertIsNotNone(classic)
        self.assertEqual(classic.manifest_id, m.CLASSIC_BUILTIN_ID)
        self.assertEqual(classic.source, "built-in:approved-classic")
        self.assertEqual(classic.capabilities, frozenset())
        for builtin_id, manifest_id in m.CATALOG_IDS.items():
            item = snap.get(builtin_id)
            self.assertIsNotNone(item)
            self.assertEqual(item.manifest_id, manifest_id)
            self.assertTrue(item.capabilities)
            self.assertTrue(item.capabilities <= CAPABILITIES)
            self.assertEqual(item.source, m.PACK_DIRS[builtin_id].as_posix())
        self.assertEqual(snap.as_dict()["initial_pack_ids"], list(m.INITIAL_PACK_IDS))

    def test_shared_core_owns_every_service_once(self):
        services = m.shared_core_snapshot()
        self.assertEqual(len(services), len(m.SHARED_CORE_SERVICES))
        self.assertTrue(all(value == "host-owned" for value in services.values()))
        self.assertEqual(m.PACK_OWNED_SERVICES, frozenset())
        snap = m.inventory_snapshot()
        self.assertTrue(all(item.owned_services == frozenset()
                            for item in snap.definitions))

    def test_free_by_construction_fails_closed(self):
        self.assertEqual(m.PAID_TIERS, frozenset())
        self.assertFalse(m.ACTIVATION_REQUIRED)
        self.assertEqual(m.TELEMETRY_ENDPOINTS, frozenset())
        self.assertTrue(all(item.free for item in m.inventory_snapshot().definitions))
        with self.assertRaises(m.ShellPackManifestError):
            definition(tier="paid")
        with self.assertRaises(m.ShellPackManifestError):
            definition(owned_services=frozenset({"compositor-session"}))
        with self.assertRaises(m.ShellPackManifestError):
            definition(builtin_id="org.canopy.unlisted")

    def test_catalog_checker_accepts_seven_expected_manifests(self):
        descriptors = validate_catalog(CATALOG)
        self.assertEqual(
            [item["id"] for item in descriptors],
            [INITIAL_CATALOG[name] for name in sorted(INITIAL_CATALOG)],
        )
        cli = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "check_shell_pack.py"),
             "--catalog", str(CATALOG)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertIn("SHELL_PACK_CATALOG_PASS: 7", cli.stdout)
        for name in INITIAL_CATALOG:
            self.assertEqual(validate_pack(CATALOG / name)["id"], INITIAL_CATALOG[name])

    def test_catalog_checker_rejects_missing_or_extra_pack(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "packs"
            shutil.copytree(CATALOG, root)
            self.assertEqual(len(validate_catalog(root)), 7)
            shutil.rmtree(root / "lite")
            with self.assertRaisesRegex(PackValidationError, "unexpected catalog contents"):
                validate_catalog(root)
            shutil.copytree(root / "modern", root / "lite")
            with self.assertRaises(PackValidationError):
                validate_catalog(root)  # binding mismatch for io.canopy.modern
            shutil.copytree(CATALOG / "lite", root / "lite", dirs_exist_ok=True)
            (root / "future").mkdir()
            with self.assertRaisesRegex(PackValidationError, "unexpected catalog contents"):
                validate_catalog(root)

    def test_manifests_and_qml_have_no_paid_or_runtime_hooks(self):
        for name in INITIAL_CATALOG:
            manifest_text = (CATALOG / name / "manifest.json").read_text(encoding="utf-8")
            hits = [token for token in BANNED_MANIFEST if token in manifest_text.lower()]
            self.assertEqual(hits, [], name)
            descriptor = validate_pack(CATALOG / name)
            self.assertEqual(descriptor["permissions"], [])
            self.assertEqual(descriptor["switch_strategy"], "same-session")
            qml = (CATALOG / name / "ui" / "Main.qml").read_text(encoding="utf-8")
            code = "\n".join(
                line for line in qml.splitlines()
                if not line.lstrip().startswith("//")
            )
            for token in QML_HOOKS:
                self.assertNotIn(token, code, name)

    def test_all_eight_pairs_transition_and_roll_back(self):
        snap = m.inventory_snapshot()
        pairs = 0
        for source in m.INITIAL_PACK_IDS:
            for target in m.INITIAL_PACK_IDS:
                if source == target:
                    continue
                prepared = m.prepare_switch(snap, source, target)
                self.assertEqual(prepared.phase, "PREPARED")
                applied = m.apply_switch(prepared)
                self.assertEqual(applied.active_id, target)
                committed = m.verify_switch(applied, True)
                self.assertEqual(committed.committed_id, target)
                released = m.release_inactive(committed)
                self.assertEqual(released.phase, "RELEASED")
                self.assertEqual(released.active_id, target)
                failed = m.verify_switch(
                    m.apply_switch(m.prepare_switch(snap, source, target)), False
                )
                self.assertEqual(failed.phase, "ROLLED_BACK")
                self.assertEqual(failed.active_id, source)
                self.assertEqual(failed.committed_id, source)
                self.assertTrue(failed.as_dict()["real_runtime_verified"] is False)
                pairs += 1
        self.assertEqual(pairs, 56)

    def test_hundred_synthetic_round_trips(self):
        snap = m.inventory_snapshot()
        result = m.run_synthetic_round_trips(snap)
        self.assertEqual(result["round_trips"], 100)
        self.assertEqual(result["transitions"], 300)
        self.assertEqual(result["pack_ids"], list(m.INITIAL_PACK_IDS))
        self.assertEqual(len(result["sequence_sha256"]), 64)
        self.assertFalse(result["real_runtime_verified"])
        with self.assertRaises(m.ShellPackManifestError):
            m.run_synthetic_round_trips(snap, 101)
        with self.assertRaises(m.ShellPackManifestError):
            m.run_synthetic_round_trips(snap, 0)

    def test_unidentifiable_or_illegal_switch_rejected(self):
        snap = m.inventory_snapshot()
        cases = (
            lambda: m.prepare_switch(snap, "org.canopy.unlisted", m.MODERN_BUILTIN_ID),
            lambda: m.prepare_switch(snap, m.CLASSIC_BUILTIN_ID, "../escape"),
            lambda: m.verify_switch(
                m.apply_switch(m.prepare_switch(
                    snap, m.CLASSIC_BUILTIN_ID, m.HERITAGE_BUILTIN_ID)), "yes"
            ),
            lambda: m.rollback_switch(m.verify_switch(
                m.apply_switch(m.prepare_switch(
                    snap, m.CLASSIC_BUILTIN_ID, m.MODERN_BUILTIN_ID)), True)),
            lambda: m.load_pack_definition(m.CLASSIC_BUILTIN_ID),
            lambda: m.load_pack_definition("org.canopy.unlisted"),
        )
        for case in cases:
            with self.assertRaises(m.ShellPackManifestError):
                case()

    def test_fork_point_prefers_the_base_ref_over_the_merge_parent(self):
        """The resolver must anchor on the base branch, not the merge parent."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            repo = Path(tmp)
            _git("init", "-q", "-b", "trunk", root=repo)
            _git("config", "user.email", "test@example.invalid", root=repo)
            _git("config", "user.name", "Catalog", root=repo)
            (repo / "base.txt").write_text("base\n", encoding="utf-8")
            _git("add", "-A", root=repo)
            _git("commit", "-q", "-m", "base", root=repo)
            base = _git("rev-parse", "HEAD", root=repo).stdout.strip()
            _git("checkout", "-q", "-b", "work", root=repo)
            (repo / "base.txt").write_text("work\n", encoding="utf-8")
            _git("commit", "-q", "-am", "work", root=repo)
            # A merge head whose first parent is NOT the fork point: the
            # branch ref must win, exactly as with an integration merge.
            _git("checkout", "-q", "trunk", root=repo)
            (repo / "trunk.txt").write_text("trunk\n", encoding="utf-8")
            _git("add", "-A", root=repo)
            _git("commit", "-q", "-m", "trunk moves", root=repo)
            _git("checkout", "-q", "work", root=repo)
            _git("merge", "-q", "--no-ff", "-m", "merge", "trunk", root=repo)
            trunk_tip = _git("rev-parse", "trunk", root=repo).stdout.strip()
            merge_parent = _git(
                "rev-parse", "HEAD^1", root=repo).stdout.strip()
            # The ref-derived anchor is the trunk tip, not the merge's first
            # parent (the branch's own last commit), which the fallback would
            # return and which would hide the branch's whole delta.
            self.assertNotEqual(trunk_tip, merge_parent)
            self.assertNotEqual(base, trunk_tip)
            self.assertEqual(
                fork_point(root=repo, base_refs=["trunk"]), trunk_tip)

    def test_fork_point_fails_closed_without_base_or_merge_parent(self):
        """A depth-1 single-parent checkout has no anchor to resolve."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            repo = Path(tmp)
            _git("init", "-q", root=repo)
            _git("config", "user.email", "test@example.invalid", root=repo)
            _git("config", "user.name", "Catalog", root=repo)
            (repo / "only.txt").write_text("only\n", encoding="utf-8")
            _git("add", "-A", root=repo)
            _git("commit", "-q", "-m", "only", root=repo)
            with self.assertRaises(AssertionError) as raised:
                fork_point(root=repo, base_refs=["absent-ref"])
            self.assertIn("cannot resolve the base commit", str(raised.exception))

    def test_owner_pinned_classic_assets_are_intact(self):
        """Owner-approved classic bytes hold, and this branch moved none of them.

        The owner pin table in ``tools/protected_asset_guard`` is the single
        source of truth for approved classic artwork and identity, and it needs
        no git history, so this holds in a depth-1 CI checkout. The fork-point
        diff below adds provenance when a base commit is resolvable; it is
        scoped to the whole protected surface, not just the pinned assets.
        """
        report = check_protected_assets(ROOT)
        self.assertEqual(report["problems"], [], report["problems"])
        pinned = {row["path"] for row in report["files"]}
        self.assertIn("prototype/classic/Theme.qml", pinned)
        self.assertIn("prototype/classic/DockTile.qml", pinned)
        self.assertTrue(any(path.startswith("prototype/classic/assets/")
                            for path in pinned))
        try:
            base = fork_point()
        except AssertionError:
            return
        head = _git("rev-parse", "HEAD").stdout.strip()
        if base == head:
            return
        changed = _git("diff", "--name-only", base, head, "--", *PROTECTED_PATHS)
        self.assertEqual(changed.stdout.strip(), "", (
            "protected classic paths changed by this branch:\n" + changed.stdout
        ))

    def test_classic_identity_binding_unchanged(self):
        classic = m.inventory_snapshot().get(m.CLASSIC_BUILTIN_ID)
        self.assertIsNotNone(classic)
        self.assertEqual(classic.source, "built-in:approved-classic")
        self.assertEqual(classic.capabilities, frozenset())
        self.assertNotIn(m.CLASSIC_BUILTIN_ID, m.CATALOG_IDS)
        self.assertNotIn("classic", INITIAL_CATALOG)
        self.assertFalse((CATALOG / "classic").exists())
        for name in INITIAL_CATALOG:
            for rel in ("manifest.json", "ui/Main.qml", "README.md"):
                path = CATALOG / name / rel
                if not path.exists():
                    continue
                text = path.read_text(encoding="utf-8").lower()
                for token in ("alpine", "wallpaper", "tux",
                              "prototype/classic", "persisted_preferences"):
                    self.assertNotIn(token, text, (name, rel, token))


if __name__ == "__main__":
    unittest.main()
