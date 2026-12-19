"""ART-08 regression: compiled-consumer wiring over the verified persistence contract.

Every test is host-side and tempfile-isolated: no Qt instance, no VM, no
protected artwork and no visual claim. The stores' own contracts are already
covered elsewhere; this module proves the *wiring* decisions — which document a
shell reads and writes, that a catalogue gates pin identifiers, that a corrupt
or future document is never overwritten, that a legacy choice migrates without
loss and that a fresh consumer is a real restart boundary.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from canopy_features.accessibility import reduced_motion_contract as motion
from canopy_features.dock import dock_customisation_persistence as dock_custom
from canopy_features.dock import dock_pin_persistence as pins
from canopy_features.dock import persistence_consumer as consumer
from canopy_features.installer import uninstall_integrity as uninstall
from canopy_features.settings import persisted_preferences as prefs
from canopy_features.shell_packs import (
    taskbar_customisation_persistence as taskbar,
)
from tests.test_c100_subprocess_bounds import run_bounded

factory = consumer.DockPersistenceConsumer


class _RootMixin:
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="canopy-art08-")
        self.addCleanup(shutil.rmtree, self._tmp, ignore_errors=True)
        self.root = Path(self._tmp)
        self.user = "alice"


class WiringAndIsolationTests(_RootMixin, unittest.TestCase):
    def test_paths_are_per_user_per_shell_with_one_shared_pin_list(self):
        cup = factory.for_cupertino(self.root, self.user, ("browser",))
        red = factory.for_redmond(self.root, self.user, ("browser",))
        cup_paths, red_paths = cup.state_paths(), red.state_paths()
        self.assertEqual(cup_paths["pins"], pins.state_path_for_user(
            self.root, self.user))
        self.assertEqual(cup_paths["pins"], red_paths["pins"])
        self.assertEqual(cup_paths["customisation"],
                         self.root / "users" / self.user / "cupertino"
                         / dock_custom.STATE_BASENAME)
        self.assertEqual(red_paths["customisation"],
                         self.root / "users" / self.user / "modern"
                         / taskbar.STATE_BASENAME)
        self.assertEqual(cup_paths["preferences"], red_paths["preferences"])
        self.assertEqual(cup.shell, consumer.CUPERTINO)
        self.assertEqual(red.shell, consumer.REDMOND)

    def test_cupertino_and_redmond_keep_separate_autohide_choices(self):
        cup = factory.for_cupertino(self.root, self.user)
        red = factory.for_redmond(self.root, self.user)
        self.assertTrue(cup.set_autohide(True))
        self.assertFalse(red.view()["autohide_enabled"])
        self.assertFalse(red.state_paths()["customisation"].exists())
        self.assertTrue(red.set_autohide(False))
        self.assertTrue(cup.view()["autohide_enabled"])
        self.assertEqual(json.loads(cup.state_paths()[
            "customisation"].read_bytes())["autohide_enabled"], True)
        self.assertEqual(json.loads(red.state_paths()[
            "customisation"].read_bytes())["autohide_enabled"], False)

    def test_pin_list_is_shared_across_shells(self):
        cup = factory.for_cupertino(self.root, self.user, ("browser", "mail"))
        self.assertTrue(cup.pin("browser"))
        red = factory.for_redmond(self.root, self.user, ("browser", "mail"))
        self.assertEqual(red.view()["pins"], ["browser"])
        self.assertTrue(red.pin("mail"))
        self.assertEqual(cup.reload()["pins"], ["browser", "mail"])

    def test_view_is_json_serializable_and_bounded(self):
        view = factory.for_cupertino(self.root, self.user).view()
        self.assertEqual(set(view), {"shell", "user", "pins",
                                     "autohide_enabled", "reduced_motion",
                                     "status", "revision"})
        self.assertEqual(json.loads(json.dumps(view)), view)
        self.assertEqual(view["status"]["pins"], pins.STATUS_ABSENT)
        self.assertEqual(view["pins"], [])
        self.assertEqual(view["reduced_motion"], motion.UNSET)


class RestartSurvivalTests(_RootMixin, unittest.TestCase):
    def test_pin_order_customisation_and_preference_survive_a_fresh_consumer(self):
        first = factory.for_cupertino(
            self.root, self.user, ("browser", "mail", "files"))
        self.assertTrue(first.pin("browser"))
        self.assertTrue(first.pin("mail"))
        self.assertTrue(first.pin("files"))
        self.assertTrue(first.move("browser", 2))
        self.assertTrue(first.set_autohide(True))
        self.assertTrue(first.set_reduced_motion(motion.REDUCE))
        expected = first.view()
        restarted = factory.for_cupertino(
            self.root, self.user, ("browser", "mail", "files"))
        self.assertEqual(restarted.view(), expected)
        self.assertEqual(restarted.view()["pins"], ["mail", "files", "browser"])
        self.assertEqual(restarted.view()["status"]["pins"], pins.STATUS_OK)

    def test_reload_matches_a_fresh_consumer_after_external_write(self):
        live = factory.for_cupertino(self.root, self.user, ("browser", "mail"))
        self.assertTrue(live.pin("browser"))
        other = factory.for_cupertino(self.root, self.user, ("browser", "mail"))
        self.assertTrue(other.pin("mail"))
        self.assertEqual(live.reload(), other.view())

    def test_redmond_restart_survives_with_its_own_document(self):
        first = factory.for_redmond(self.root, self.user, ("browser",))
        self.assertTrue(first.pin("browser"))
        self.assertTrue(first.set_autohide(True))
        self.assertTrue(first.set_reduced_motion(motion.FULL))
        restarted = factory.for_redmond(self.root, self.user, ("browser",))
        self.assertEqual(restarted.view(), first.view())
        self.assertEqual(restarted.view()["pins"], ["browser"])

    def test_uninstall_restart_reread_shared_pin_contract(self):
        """One integrated host-side path: uninstall -> restart -> re-read pin.

        The head decides the pin list is one per-user document shared by both
        shells; only customisation is per-shell. An ownership-managed uninstall
        removes one installed app payload, a bounded fresh interpreter is the
        restart boundary, and its view is the re-read. The removed app's pin
        must not reappear, the survivor and the shared pin list must survive,
        and autohide must stay per-shell.
        """
        repo = Path(__file__).resolve().parents[1]
        install = self.root / "install"
        install.mkdir()
        payloads = {
            "apps/browser/app.desktop": b"browser installed",
            "apps/mail/app.desktop": b"mail installed",
        }
        for rel, data in payloads.items():
            path = install.joinpath(*rel.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        manifest = self.root / "ownership.json"
        manifest.write_bytes(json.dumps({
            "schema": uninstall.SCHEMA,
            "files": {"apps/mail/app.desktop": hashlib.sha256(
                payloads["apps/mail/app.desktop"]).hexdigest()},
        }).encode("utf-8"))

        live = factory.for_cupertino(self.root, self.user, ("browser", "mail"))
        self.assertTrue(live.pin("browser"))
        self.assertTrue(live.pin("mail"))
        self.assertTrue(live.set_autohide(True))
        pin_path = live.state_paths()["pins"]
        self.assertEqual(pin_path, pins.state_path_for_user(self.root, self.user))
        self.assertNotIn(consumer.CUPERTINO, pin_path.parts)
        pin_raw = pin_path.read_bytes()
        self.assertNotIn(consumer.REDMOND, pin_path.parts,
                         "the pin list is shared, not per-shell")

        plan = uninstall.plan_uninstall_file(install, manifest)
        self.assertTrue(plan.safe)
        self.assertEqual(plan.remove_files, ("apps/mail/app.desktop",))
        self.assertTrue(any("apps/browser" in reason
                            for reason in plan.preserved))
        for rel in plan.remove_files:
            install.joinpath(*rel.split("/")).unlink()
        for rel in plan.remove_dirs:
            install.joinpath(*rel.split("/")).rmdir()
        self.assertFalse((install / "apps" / "mail" / "app.desktop").exists())
        self.assertTrue((install / "apps" / "browser" / "app.desktop").is_file())
        self.assertEqual(pin_path.read_bytes(), pin_raw,
                         "uninstall must not erase or rewrite user pin state")
        surviving = factory.for_cupertino(self.root, self.user, ("browser",))
        self.assertEqual(surviving.reconcile_removed_apps(), ("mail",))
        self.assertEqual(surviving.view()["pins"], ["browser"])

        child = (
            "import json,sys\n"
            "repo,state,user=sys.argv[1],sys.argv[2],sys.argv[3]\n"
            "sys.path.insert(0,repo)\n"
            "from canopy_features.dock import persistence_consumer as c\n"
            "out={}\n"
            "for name,make in ((\"cupertino\",c.DockPersistenceConsumer.for_cupertino),(\"redmond\",c.DockPersistenceConsumer.for_redmond)):\n"
            " v=make(state,user,(\"browser\",)).view()\n"
            " out[name]={\"pins\":v[\"pins\"],\"status\":v[\"status\"][\"pins\"],\"autohide\":v[\"autohide_enabled\"]}\n"
            "print(json.dumps(out))\n"
        )
        completed = run_bounded(
            [sys.executable, "-c", child, str(repo), str(self.root), self.user],
            timeout=90, cwd=str(repo), label="art08 uninstall restart reread")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        reread = json.loads(completed.stdout)
        self.assertEqual(reread["cupertino"]["pins"], ["browser"])
        self.assertEqual(reread["redmond"]["pins"],
                         reread["cupertino"]["pins"],
                         "one shared per-user pin list across shells")
        self.assertEqual(reread["cupertino"]["status"], pins.STATUS_OK)
        self.assertEqual(reread["redmond"]["status"], pins.STATUS_OK)
        self.assertTrue(reread["cupertino"]["autohide"])
        self.assertFalse(reread["redmond"]["autohide"],
                         "customisation stays per-shell")


class MigrationAndRecoveryTests(_RootMixin, unittest.TestCase):
    def test_legacy_flat_preference_migrates_without_losing_the_choice(self):
        live = factory.for_cupertino(self.root, self.user)
        path = live.state_paths()["preferences"]
        legacy = json.dumps({"reduced_motion": motion.REDUCE}).encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(legacy)
        migrated = factory.for_cupertino(self.root, self.user)
        self.assertEqual(migrated.view()["reduced_motion"], motion.REDUCE)
        self.assertEqual(path.read_bytes(), legacy,
                         "reading must not rewrite the legacy document")
        self.assertTrue(migrated.set_reduced_motion(motion.FULL))
        corrupt = Path(str(path) + prefs.CORRUPT_SUFFIX)
        self.assertEqual(corrupt.read_bytes(), legacy)
        self.assertEqual(json.loads(path.read_bytes())["values"],
                         {"reduced_motion": motion.FULL})

    def test_corrupt_documents_fall_back_without_being_rewritten(self):
        live = factory.for_cupertino(self.root, self.user)
        documents = live.state_paths()
        corrupt = b"{not json"
        for path in documents.values():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(corrupt)
        recovered = factory.for_cupertino(self.root, self.user)
        view = recovered.view()
        self.assertEqual(view["pins"], [])
        self.assertFalse(view["autohide_enabled"])
        self.assertEqual(view["reduced_motion"], motion.UNSET)
        self.assertEqual(view["status"]["pins"], pins.STATUS_CORRUPT)
        self.assertEqual(view["status"]["preferences"], "CORRUPT")
        for path in documents.values():
            self.assertEqual(path.read_bytes(), corrupt)

    def test_future_documents_are_refused_without_rewrite(self):
        live = factory.for_cupertino(self.root, self.user, ("browser",))
        documents = live.state_paths()
        documents["pins"].parent.mkdir(parents=True, exist_ok=True)
        payloads = {
            "pins": {"version": pins.FORMAT_VERSION + 10, "revision": 0,
                     "items": []},
            "customisation": {"version": dock_custom.FORMAT_VERSION + 10,
                              "revision": 0, "autohide_enabled": True},
            "preferences": {"version": prefs.SCHEMA_VERSION + 10,
                            "values": {}},
        }
        originals = {}
        for role, document in payloads.items():
            raw = json.dumps(document).encode("utf-8")
            documents[role].parent.mkdir(parents=True, exist_ok=True)
            documents[role].write_bytes(raw)
            originals[role] = raw
        future = factory.for_cupertino(self.root, self.user, ("browser",))
        for action in (lambda: future.pin("browser"),
                       lambda: future.set_autohide(True),
                       lambda: future.set_reduced_motion(motion.REDUCE)):
            with self.assertRaises(consumer.PersistenceConsumerError) as ctx:
                action()
            self.assertEqual(ctx.exception.code, consumer.FUTURE_DOCUMENT)
        for role, raw in originals.items():
            self.assertEqual(documents[role].read_bytes(), raw)


class InvalidAndRemovedAppTests(_RootMixin, unittest.TestCase):
    def test_invalid_ids_are_refused_and_write_nothing(self):
        live = factory.for_cupertino(self.root, self.user)
        for app_id in (None, 7, "", " ", "x" * (pins.MAX_ID_LENGTH + 1),
                       "\ud800"):
            with self.subTest(app_id=repr(app_id)):
                with self.assertRaises(ValueError):
                    live.pin(app_id)
                self.assertFalse(live.state_paths()["pins"].exists())

    def test_duplicate_pin_and_unknown_catalogue_id_are_refused(self):
        live = factory.for_cupertino(self.root, self.user, ("browser",))
        self.assertTrue(live.pin("browser"))
        self.assertFalse(live.pin("browser"), "an existing pin is an idempotent no-op")
        with self.assertRaises(consumer.PersistenceConsumerError) as ctx:
            live.pin("mail")
        self.assertEqual(ctx.exception.code, consumer.UNKNOWN_APP_ID)
        self.assertEqual(json.loads(live.state_paths()[
            "pins"].read_bytes())["items"], ["browser"])

    def test_invalid_catalogue_is_refused_before_any_store_write(self):
        for catalogue in ("browser", ["browser", "browser"], [""], [7]):
            with self.subTest(catalogue=repr(catalogue)):
                with self.assertRaises(consumer.PersistenceConsumerError) as ctx:
                    factory.for_cupertino(self.root, self.user, catalogue)
                self.assertEqual(ctx.exception.code,
                                 consumer.INVALID_CATALOGUE)
        self.assertFalse((self.root / "users").exists())

    def test_removed_app_reconciliation_survives_restart(self):
        live = factory.for_cupertino(
            self.root, self.user, ("browser", "mail", "files"))
        for app_id in ("browser", "mail", "files"):
            self.assertTrue(live.pin(app_id))
        self.assertTrue(live.set_autohide(True))
        updated = factory.for_cupertino(
            self.root, self.user, ("browser", "files"))
        self.assertEqual(updated.reconcile_removed_apps(), ("mail",))
        restarted = factory.for_cupertino(
            self.root, self.user, ("browser", "files"))
        self.assertEqual(restarted.view()["pins"], ["browser", "files"])
        self.assertTrue(restarted.view()["autohide_enabled"])
        self.assertEqual(restarted.reconcile_removed_apps(), ())

    def test_reconcile_without_a_catalogue_is_refused(self):
        live = factory.for_cupertino(self.root, self.user)
        with self.assertRaises(consumer.PersistenceConsumerError) as ctx:
            live.reconcile_removed_apps()
        self.assertEqual(ctx.exception.code, consumer.NO_CATALOGUE)

    def test_shell_and_user_boundaries_are_refused(self):
        for shell, user, code in (
                ("unknown", self.user, consumer.INVALID_SHELL),
                (consumer.CUPERTINO, "../root", consumer.INVALID_USER),
                (consumer.CUPERTINO, 7, consumer.INVALID_USER)):
            with self.subTest(shell=shell, user=user):
                with self.assertRaises(consumer.PersistenceConsumerError) as ctx:
                    consumer.DockPersistenceConsumer(self.root, user, shell)
                self.assertEqual(ctx.exception.code, code)
        with self.assertRaises(consumer.PersistenceConsumerError) as ctx:
            factory.for_cupertino(self.root / "missing", self.user)
        self.assertEqual(ctx.exception.code, consumer.INVALID_ROOT)


if __name__ == "__main__":
    unittest.main()
