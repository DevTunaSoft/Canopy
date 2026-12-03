"""Offline unit tests for reconciling a partial install of owned files.

The planning cases are pure: they build observations by hand and never touch a
filesystem. The unlink cases use a temporary directory only, and no installer,
package manager, desktop entry or real HOME is exercised.
"""
from pathlib import Path
import hashlib
import tempfile
import unittest
from unittest.mock import patch

from canopy_features.installer import rollback_ownership as rollback


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _owned(path, data=b"x"):
    return rollback.OwnedFile(Path(path), _digest(data))


def _observed(path, state, data=b"x"):
    return rollback.FileObservation(_owned(path, data), state)


class RollbackPlanTests(unittest.TestCase):
    def test_interrupted_install_plans_to_remove_only_our_bytes(self):
        plan = rollback.plan_rollback([
            _observed("C:/staged/app.desktop", rollback.STATE_OURS),
            _observed("C:/staged/ownership.json", rollback.STATE_MISSING),
        ])
        self.assertTrue(plan.partial)
        self.assertEqual([item.path for item in plan.remove],
                         [Path("C:/staged/app.desktop")])
        self.assertEqual(plan.missing, (Path("C:/staged/ownership.json"),))
        self.assertEqual(plan.kept_foreign, ())
        self.assertEqual(plan.retained, ())

    def test_complete_install_is_retained_not_removed(self):
        plan = rollback.plan_rollback([
            _observed("C:/staged/app.desktop", rollback.STATE_OURS),
            _observed("C:/staged/ownership.json", rollback.STATE_OURS),
        ])
        self.assertFalse(plan.partial)
        self.assertEqual(plan.remove, ())
        self.assertEqual(plan.retained,
                         (Path("C:/staged/app.desktop"),
                          Path("C:/staged/ownership.json")))

    def test_nothing_of_ours_is_a_noop(self):
        plan = rollback.plan_rollback([
            _observed("C:/staged/app.desktop", rollback.STATE_MISSING),
            _observed("C:/staged/ownership.json", rollback.STATE_MISSING),
        ])
        self.assertFalse(plan.partial)
        self.assertEqual(plan.remove, ())
        self.assertEqual(len(plan.missing), 2)

    def test_plan_is_frozen_and_does_not_mutate_its_input(self):
        observations = [
            _observed("C:/staged/app.desktop", rollback.STATE_OURS),
            _observed("C:/staged/ownership.json", rollback.STATE_FOREIGN),
        ]
        before = tuple(observations)
        plan = rollback.plan_rollback(observations)
        self.assertEqual(tuple(observations), before)
        self.assertEqual(plan.kept_foreign, (Path("C:/staged/ownership.json"),))
        with self.assertRaises(Exception):
            plan.partial = True
        with self.assertRaises(Exception):
            plan.remove = ()


class RollbackFilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.desktop = self.base / "org.canopy.ClassicPreview.desktop"
        self.manifest = self.base / "ownership.json"
        self.desktop_bytes = b"owned desktop payload"
        self.manifest_bytes = b'{"schema":1}'

    def _pair(self):
        return [rollback.OwnedFile(self.desktop, _digest(self.desktop_bytes)),
                rollback.OwnedFile(self.manifest, _digest(self.manifest_bytes))]

    def test_interrupted_install_removes_only_the_existing_owned_file(self):
        self.desktop.write_bytes(self.desktop_bytes)
        result = rollback.reconcile_partial(self._pair())
        self.assertTrue(result.partial)
        self.assertEqual(result.removed, (self.desktop,))
        self.assertEqual(result.missing, (self.manifest,))
        self.assertEqual(result.kept_foreign, ())
        self.assertEqual(result.retained, ())
        self.assertFalse(self.desktop.exists())

    def test_foreign_file_at_an_owned_path_is_preserved(self):
        self.desktop.write_bytes(self.desktop_bytes)
        foreign = b"another program wrote this"
        self.manifest.write_bytes(foreign)
        result = rollback.reconcile_partial(self._pair())
        self.assertTrue(result.partial)
        self.assertEqual(result.removed, (self.desktop,))
        self.assertEqual(result.kept_foreign, (self.manifest,))
        self.assertFalse(self.desktop.exists())
        self.assertEqual(self.manifest.read_bytes(), foreign)

    def test_directory_and_oversized_entries_are_preserved(self):
        for kind in ("directory", "oversized"):
            with self.subTest(kind=kind):
                with tempfile.TemporaryDirectory() as name:
                    base = Path(name)
                    desktop, manifest = base / "desktop", base / "ownership"
                    desktop.write_bytes(b"abc")
                    if kind == "directory":
                        manifest.mkdir()
                        with patch.object(rollback, "MAX_OWNED_BYTES", 8):
                            result = rollback.reconcile_partial(
                                self._pair_at(desktop, manifest, b"abc",
                                              b"x" * 32))
                    else:
                        manifest.write_bytes(b"x" * 32)
                        with patch.object(rollback, "MAX_OWNED_BYTES", 8):
                            result = rollback.reconcile_partial(
                                self._pair_at(desktop, manifest, b"abc",
                                              b"x" * 32))
                    self.assertTrue(result.partial)
                    self.assertEqual(result.removed, (desktop,))
                    self.assertEqual(result.kept_foreign, (manifest,))
                    self.assertFalse(desktop.exists())

    def test_unreadable_owned_file_is_preserved(self):
        self.desktop.write_bytes(self.desktop_bytes)
        self.manifest.write_bytes(self.manifest_bytes)
        original = Path.open

        def refuse(path, *args, **kwargs):
            if path == self.manifest:
                raise OSError("simulated permission denial")
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", autospec=True, side_effect=refuse):
            result = rollback.reconcile_partial(self._pair())
        self.assertTrue(result.partial)
        self.assertEqual(result.removed, (self.desktop,))
        self.assertEqual(result.kept_foreign, (self.manifest,))
        self.assertEqual(self.manifest.read_bytes(), self.manifest_bytes)

    def test_unrelated_files_and_parent_directories_are_never_touched(self):
        sentinel = self.base / "user-notes.txt"
        sentinel.write_bytes(b"keep")
        self.desktop.write_bytes(self.desktop_bytes)
        rollback.reconcile_partial(self._pair())
        self.assertEqual(sentinel.read_bytes(), b"keep")
        self.assertTrue(self.base.is_dir())

    def test_symlink_at_an_owned_path_is_foreign_when_supported(self):
        target = self.base / "elsewhere.json"
        target.write_bytes(self.manifest_bytes)
        self.desktop.write_bytes(self.desktop_bytes)
        try:
            self.manifest.symlink_to(target)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("symlink creation unavailable: " + str(exc))
        result = rollback.reconcile_partial(self._pair())
        self.assertTrue(result.partial)
        self.assertEqual(result.kept_foreign, (self.manifest,))
        self.assertTrue(self.manifest.is_symlink())
        self.assertEqual(target.read_bytes(), self.manifest_bytes)
        self.assertFalse(self.desktop.exists())

    def _pair_at(self, desktop, manifest, desktop_data, manifest_data):
        return [rollback.OwnedFile(desktop, _digest(desktop_data)),
                rollback.OwnedFile(manifest, _digest(manifest_data))]


class RollbackRefusalTests(unittest.TestCase):
    def test_invalid_owned_declarations_are_refused(self):
        digest = _digest(b"x")
        cases = {
            "empty": lambda: rollback.reconcile_partial([]),
            "relative": lambda: rollback.reconcile_partial(
                [rollback.OwnedFile(Path("relative"), digest)]),
            "not-a-path": lambda: rollback.OwnedFile("C:/x", digest),
            "bad-sha": lambda: rollback.OwnedFile(Path("C:/x"), "bad"),
            "not-a-tuple": lambda: rollback.reconcile_partial("C:/x"),
            "wrong-type": lambda: rollback.reconcile_partial(["not-owned"]),
        }
        for name, call in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(rollback.RollbackError):
                    call()

    def test_duplicate_and_unknown_observation_states_are_refused(self):
        with self.assertRaises(rollback.RollbackError):
            rollback.FileObservation(_owned("C:/x"), "installed")
        with self.assertRaises(rollback.RollbackError):
            rollback.plan_rollback([
                _observed("C:/x", rollback.STATE_OURS),
                _observed("C:/x", rollback.STATE_OURS),
            ])
        with self.assertRaises(rollback.RollbackError):
            rollback.plan_rollback(())
        with self.assertRaises(rollback.RollbackError):
            rollback.plan_rollback([{"state": "ours"}])

    def test_oversized_owned_set_is_refused(self):
        owned = [rollback.OwnedFile(Path("C:/x/%d" % index), _digest(b"x"))
                 for index in range(rollback.MAX_OWNED_FILES + 1)]
        with self.assertRaisesRegex(rollback.RollbackError, "file bound"):
            rollback.plan_rollback(
                [rollback.FileObservation(item, rollback.STATE_OURS)
                 for item in owned])

    def test_module_has_no_polling_network_or_privilege_dependency(self):
        code = (Path(__file__).resolve().parents[1] /
                "canopy_features/installer/rollback_ownership.py").read_text()
        for token in ("QTimer", "asyncio", "subprocess", "import socket",
                      "Thread(", "importlib", "time.sleep", "geteuid",
                      "requests"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


if __name__ == "__main__":
    unittest.main()
