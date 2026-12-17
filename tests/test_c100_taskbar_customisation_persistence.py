"""T-CDX06: durable wiring for the one existing taskbar customisation model.

T-CDX05 proved at 812e720f that the Redmond-equivalent (Modern) taskbar has
no runtime, no customisation key and no durable surface; autohide exists only
as a pure state machine with a safe default. These tests exercise a new
host-side persistence layer only: per-user and per-shell isolation, additive
migration, corrupt/future preservation, bounded values, compare-and-swap
writes and restart survival.

They are synthetic and host-side. They do not instantiate Qt, do not read host
geometry and make no visual-acceptance claim. "Redmond" is the issue's
friendly name; no owner-confirmed mapping or approved control vocabulary is
assumed. Compiled-UI consumption stays owner-gated (#1380, AGENTS.md).
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from canopy_features.dock import autohide_state
from canopy_features.shell_packs import taskbar_customisation_persistence as persistence
from canopy_features.security import path_jail_checks as jail

SHELL = persistence.SHELL
SOURCE = persistence.SOURCE
ROOT = Path(__file__).resolve().parents[1]
MAIN_QML = ROOT / "tools" / "shell_packs" / "modern" / "ui" / "Main.qml"


class TaskbarCustomisationPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "root"
        self.root.mkdir()
        self.addCleanup(self.tmp.cleanup)

    def _raw(self, user="alice", document=None):
        """Write a raw document at the user/shell path without the API."""
        path = persistence.state_path_for_user(self.root, user)
        path.parent.mkdir(parents=True, exist_ok=True)
        if document is not None:
            path.write_bytes(document if isinstance(document, bytes)
                             else json.dumps(document).encode("utf-8"))
        return path

    def test_default_is_derived_from_the_existing_autohide_model(self):
        path = self._raw()
        state = persistence.read_state(path, root=self.root)
        self.assertFalse(state.autohide_enabled)
        self.assertEqual(state.revision, 0)
        self.assertEqual(state.version, persistence.FORMAT_VERSION)
        self.assertEqual(
            persistence.defaults()["autohide_enabled"],
            autohide_state.AutohideState().autohide_enabled)
        report = persistence.inspect_state(path, root=self.root)
        self.assertEqual(report.status, persistence.STATUS_ABSENT)
        self.assertFalse(path.exists(), "a read must never create a document")

    def test_set_survives_a_restart_in_isolated_modern_user_path(self):
        self.assertEqual(persistence.SHELL, "modern")
        self.assertEqual(persistence.STATE_BASENAME,
                         "taskbar_customisation.json")
        self.assertEqual(persistence.SOURCE, "taskbar_customisation_store")
        store = persistence.TaskbarCustomisationStore.for_user(
            self.root, "alice")
        self.assertEqual(store.status, persistence.STATUS_ABSENT)
        self.assertTrue(store.set("autohide_enabled", True))
        self.assertEqual(store.revision, 1)
        self.assertEqual(store.path.parts[-4:-1], ("users", "alice", SHELL))
        restarted = persistence.TaskbarCustomisationStore.for_user(
            self.root, "alice")
        self.assertTrue(restarted.autohide_enabled)
        self.assertEqual(restarted.status, persistence.STATUS_OK)
        self.assertEqual(restarted.revision, 1)
        self.assertEqual(restarted.view()["autohide_enabled"]["source"],
                         SOURCE)
        other = persistence.TaskbarCustomisationStore.for_user(
            self.root, "bob")
        self.assertFalse(other.autohide_enabled)
        self.assertEqual(other.revision, 0)

    def test_unknown_key_and_non_boolean_value_are_refused_without_writing(self):
        store = persistence.TaskbarCustomisationStore.for_user(
            self.root, "alice")
        before = store.path.read_bytes() if store.path.exists() else None
        with self.assertRaises(persistence.TaskbarCustomisationError) as caught:
            store.set("opacity", 0.5)
        self.assertEqual(caught.exception.code, persistence.UNKNOWN_KEY)
        with self.assertRaises(persistence.TaskbarCustomisationError) as caught:
            store.set("autohide_enabled", "true")
        self.assertEqual(caught.exception.code, persistence.INVALID_VALUE)
        after = store.path.read_bytes() if store.path.exists() else None
        self.assertEqual(before, after, "a refusal must not touch the bytes")

    def test_legacy_flat_document_migrates_without_losing_the_user_choice(self):
        path = self._raw(document={"autohide_enabled": True})
        store = persistence.TaskbarCustomisationStore(path, root=self.root)
        self.assertEqual(store.status, persistence.STATUS_OK)
        self.assertEqual(store.version, persistence.FORMAT_VERSION)
        self.assertTrue(store.autohide_enabled)
        self.assertEqual(store.revision, 0)
        self.assertTrue(store.set("autohide_enabled", False))
        migrated = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(migrated["autohide_enabled"], False)
        self.assertEqual(migrated["version"], persistence.FORMAT_VERSION)
        self.assertEqual(migrated["revision"], 1)

    def test_corrupt_and_future_documents_are_preserved_verbatim(self):
        corrupt = self._raw(user="alice", document=b"{not json")
        future = self._raw(user="bob", document={
            "version": persistence.FORMAT_VERSION + 1,
            "revision": 7, "autohide_enabled": True})
        for path, expected in ((corrupt, persistence.STATUS_CORRUPT),
                               (future, persistence.STATUS_FUTURE)):
            with self.subTest(path=path):
                report = persistence.inspect_state(path, root=self.root)
                self.assertEqual(report.status, expected)
                self.assertTrue(report.code)
                store = persistence.TaskbarCustomisationStore(
                    path, root=self.root)
                self.assertEqual(store.status, expected)
                original = path.read_bytes()
                with self.assertRaises(persistence.TaskbarCustomisationError):
                    store.set("autohide_enabled", not store.autohide_enabled)
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                    hashlib.sha256(original).hexdigest())

    def test_stale_revision_write_is_refused(self):
        path = self._raw(user="alice")
        first = persistence.write_state(
            path, {"autohide_enabled": True}, root=self.root,
            expected_revision=0)
        self.assertEqual(first.revision, 1)
        with self.assertRaises(persistence.TaskbarCustomisationError) as caught:
            persistence.write_state(
                path, {"autohide_enabled": False}, root=self.root,
                expected_revision=0)
        self.assertEqual(caught.exception.code, persistence.STALE_VERSION)
        self.assertTrue(persistence.read_state(
            path, root=self.root).autohide_enabled)

    def test_atomic_write_leaves_one_bounded_document_and_no_temporary_files(self):
        path = self._raw(user="alice")
        persistence.write_state(path, {"autohide_enabled": True},
                                root=self.root, expected_revision=0)
        names = sorted(item.name for item in path.parent.iterdir())
        self.assertEqual(names, [persistence.STATE_BASENAME])
        self.assertLessEqual(path.stat().st_size, persistence.MAX_STATE_BYTES)
        with self.assertRaises(persistence.TaskbarCustomisationError) as caught:
            persistence.write_state(
                path, {"autohide_enabled": True, "extra": "x" * 8192},
                root=self.root, expected_revision=1)
        self.assertEqual(caught.exception.code, persistence.UNKNOWN_KEY)

    def test_path_jail_and_user_component_are_enforced(self):
        with self.assertRaises(persistence.TaskbarCustomisationError):
            persistence.state_path_for_user(self.root, "../escape")
        with self.assertRaises(persistence.TaskbarCustomisationError):
            persistence.state_path_for_user(self.root, "Alice")
        outside = Path(self.tmp.name).parent / "outside.json"
        with self.assertRaises(persistence.TaskbarCustomisationError):
            persistence.read_state(outside, root=self.root)
        target = self.base / "outside"
        target.mkdir()
        linked = self.root / "users" / "carol"
        linked.parent.mkdir(parents=True, exist_ok=True)
        try:
            linked.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable on this host")
        with self.assertRaises(persistence.TaskbarCustomisationError):
            persistence.state_path_for_user(self.root, "carol")

    def test_module_does_not_touch_approved_artwork_or_read_host_state(self):
        module = Path(persistence.__file__).read_text(encoding="utf-8")
        for token in ("DockTile.qml", "Theme.qml", "Main.qml",
                      "manifest.json", "QSettings", "QProcess", "dbus"):
            with self.subTest(token=token):
                self.assertNotIn(token, module)
        self.assertNotIn("os.system", module)
        self.assertNotIn("subprocess", module)
        self.assertIsInstance(jail.PathJailError, type)


    def test_new_preference_defaults_are_safe_and_bounded(self):
        defaults = persistence.defaults()
        self.assertEqual(defaults["autohide_enabled"],
                         autohide_state.AutohideState().autohide_enabled)
        self.assertEqual(defaults["density"], "comfortable")
        self.assertEqual(defaults["position"], "bottom")
        self.assertEqual(defaults["appearance"], "system")
        self.assertNotIn("opacity", defaults)
        self.assertEqual(set(persistence.ENUMS),
                         {"density", "position", "appearance"})
        for key, (allowed, default) in persistence.ENUMS.items():
            with self.subTest(key=key):
                self.assertIsInstance(allowed, tuple)
                self.assertGreaterEqual(len(allowed), 2)
                self.assertIn(default, allowed)
        store = persistence.TaskbarCustomisationStore.for_user(
            self.root, "alice")
        self.assertEqual(store.snapshot(), defaults)

    def test_user_can_set_bounded_enums_and_out_of_range_is_refused(self):
        store = persistence.TaskbarCustomisationStore.for_user(
            self.root, "alice")
        self.assertTrue(store.set("density", "compact"))
        self.assertTrue(store.set("position", "top"))
        self.assertTrue(store.set("appearance", "dark"))
        self.assertEqual(
            (store.density, store.position, store.appearance),
            ("compact", "top", "dark"))
        before = store.path.read_bytes()
        for key in ("density", "position", "appearance"):
            with self.subTest(key=key):
                with self.assertRaises(
                        persistence.TaskbarCustomisationError) as caught:
                    store.set(key, "unsupported")
                self.assertEqual(caught.exception.code,
                                 persistence.INVALID_VALUE)
                with self.assertRaises(
                        persistence.TaskbarCustomisationError) as caught:
                    store.set(key, 7)
                self.assertEqual(caught.exception.code,
                                 persistence.INVALID_VALUE)
        self.assertEqual(store.path.read_bytes(), before)

    def test_additive_migration_defaults_new_keys_and_keeps_choice(self):
        path = self._raw(document={
            "version": 1, "revision": 2, "autohide_enabled": True})
        state = persistence.read_state(path, root=self.root)
        self.assertTrue(state.autohide_enabled)
        self.assertEqual(state.revision, 2)
        self.assertEqual((state.density, state.position, state.appearance),
                         ("comfortable", "bottom", "system"))
        updated = persistence.write_state(
            path, {"position": "left"}, root=self.root,
            expected_revision=2)
        self.assertEqual(updated.revision, 3)
        migrated = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(migrated["autohide_enabled"])
        self.assertEqual(migrated["position"], "left")
        self.assertEqual(migrated["density"], "comfortable")
        self.assertEqual(migrated["appearance"], "system")

    def test_restore_defaults_resets_every_user_setting(self):
        store = persistence.TaskbarCustomisationStore.for_user(
            self.root, "alice")
        store.set("autohide_enabled", True)
        store.set("density", "roomy")
        store.set("position", "right")
        store.set("appearance", "dark")
        revision = store.revision
        self.assertTrue(store.restore_defaults())
        self.assertEqual(store.revision, revision + 1)
        self.assertEqual(store.snapshot(), persistence.defaults())
        restarted = persistence.TaskbarCustomisationStore.for_user(
            self.root, "alice")
        self.assertEqual(restarted.snapshot(), persistence.defaults())

    def test_modern_descriptor_uses_bounded_settings_and_keyboard(self):
        qml = MAIN_QML.read_text(encoding="utf-8")
        for declaration in (
                "property string density:", "property string position:",
                "property string appearance:", "Keys.onPressed",
                "function restoreDefaults(", "function setDensity(",
                "function setPosition(", "function setAppearance(",
                "tileSpacing", "tileWidth", "tileHeight"):
            with self.subTest(declaration=declaration):
                self.assertIn(declaration, qml)
        for value in ("compact", "comfortable", "roomy", "bottom", "top",
                      "left", "right", "system", "light", "dark"):
            with self.subTest(value=value):
                self.assertIn('"%s"' % value, qml)
        for hardcoded in ("spacing: 4", "width: 48", "height: 40"):
            with self.subTest(hardcoded=hardcoded):
                self.assertNotIn(hardcoded, qml)
        self.assertNotIn("opacity", qml)


if __name__ == "__main__":
    unittest.main()
