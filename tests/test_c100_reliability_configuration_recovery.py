"""Offline unit tests for config-backup validation and the recovery plan.

No directory is scanned: the backup inventory is a declared tuple of relative
paths, so each case isolates one validation rule.
"""
import unittest

from canopy_features.reliability import configuration_recovery as recovery

FILES = "c" * 64
WALLPAPER = "d" * 64


def manifest(extra=None, digest=FILES):
    entries = [recovery.ManifestEntry("icons/Files.png", digest)]
    if extra is not None:
        entries.append(extra)
    return recovery.ConfigManifest(tuple(entries))


def inventory(*extra):
    return recovery.BackupInventory(("manifest.json", "icons/Files.png") + extra)


class ValidationTests(unittest.TestCase):
    def test_intact_backup_passes_and_lists_every_expected_file(self):
        report = recovery.validate_backup(manifest(), manifest(), inventory())
        self.assertTrue(report.ok)
        self.assertEqual(report.version, recovery.MANIFEST_VERSION)
        self.assertEqual(report.files, ("icons/Files.png", "manifest.json"))
        self.assertEqual(report.reason, "")

    def test_allowed_extra_entries_do_not_invalidate_a_backup(self):
        extra = recovery.ALLOWED_EXTRA_ENTRIES[0]
        report = recovery.validate_backup(
            manifest(), manifest(), inventory(extra))
        self.assertTrue(report.ok)
        self.assertNotIn(extra, report.files)

    def test_manifest_that_differs_from_the_trusted_lock_is_refused(self):
        report = recovery.validate_backup(
            manifest(digest="e" * 64), manifest(), inventory())
        self.assertFalse(report.ok)
        self.assertIn("trusted config lock", report.reason)

    def test_missing_and_unexpected_entries_are_refused(self):
        report = recovery.validate_backup(
            manifest(), manifest(), recovery.BackupInventory(("manifest.json",)))
        self.assertFalse(report.ok)
        self.assertIn("missing backup file", report.reason)
        report = recovery.validate_backup(
            manifest(), manifest(), inventory("icons/Extra.png"))
        self.assertFalse(report.ok)
        self.assertIn("unexpected backup entry", report.reason)

    def test_interrupted_write_artifact_is_refused(self):
        report = recovery.validate_backup(
            manifest(), manifest(), inventory("icons/Files.png.part"))
        self.assertFalse(report.ok)
        self.assertIn("interrupted write artifact", report.reason)


class PlanTests(unittest.TestCase):
    def report(self, ok=True):
        if not ok:
            return recovery.BackupReport(False, None, "backup is torn")
        return recovery.BackupReport(True, 1, "", ("manifest.json",))

    def test_absent_destination_restores_without_quarantine(self):
        plan = recovery.plan_recovery(self.report(), recovery.ABSENT)
        self.assertEqual(plan.status, recovery.RESTORE)
        self.assertTrue(plan.writes)
        self.assertFalse(plan.quarantine_required)
        self.assertEqual(plan.files, ("manifest.json",))

    def test_corrupt_destination_requires_quarantine(self):
        plan = recovery.plan_recovery(self.report(), recovery.CORRUPT)
        self.assertEqual(plan.status, recovery.RESTORE)
        self.assertTrue(plan.quarantine_required)

    def test_valid_destination_is_unchanged_and_unsafe_one_is_refused(self):
        self.assertEqual(
            recovery.plan_recovery(self.report(), recovery.VALID).status,
            recovery.UNCHANGED)
        self.assertEqual(
            recovery.plan_recovery(self.report(), recovery.UNSAFE).status,
            recovery.REFUSE)

    def test_a_refused_report_can_only_plan_a_refusal(self):
        for state in recovery.DESTINATION_STATES:
            plan = recovery.plan_recovery(self.report(ok=False), state)
            self.assertEqual(plan.status, recovery.REFUSE, state)
            self.assertFalse(plan.writes)
            self.assertEqual(plan.reason, "backup is torn")


class RefusalTests(unittest.TestCase):
    def test_unsafe_manifest_paths_and_digests_are_refused(self):
        for path in ("/etc/passwd", "../icons/Files.png", "icons\\Files.png", "icons"):
            with self.assertRaises(recovery.RecoveryError):
                recovery.ManifestEntry(path, FILES)
        with self.assertRaises(recovery.RecoveryError):
            recovery.ManifestEntry("icons/Files.png", "NOTAHASH")

    def test_duplicate_paths_and_empty_manifests_are_refused(self):
        entry = recovery.ManifestEntry("icons/Files.png", FILES)
        with self.assertRaises(recovery.RecoveryError):
            recovery.ConfigManifest((entry, entry))
        with self.assertRaises(recovery.RecoveryError):
            recovery.ConfigManifest(())

    def test_manifest_mapping_with_extra_fields_is_refused(self):
        with self.assertRaises(recovery.RecoveryError):
            recovery.ConfigManifest.from_mapping({
                "schema_version": 1, "icons": [], "wallpaper": {}, "extra": 1})

    def test_inventory_duplicates_and_escaping_paths_are_refused(self):
        with self.assertRaises(recovery.RecoveryError):
            recovery.BackupInventory(("manifest.json", "manifest.json"))
        with self.assertRaises(recovery.RecoveryError):
            recovery.BackupInventory(("../manifest.json",))

    def test_plan_and_report_contradictions_are_refused(self):
        with self.assertRaises(recovery.RecoveryError):
            recovery.BackupReport(True, 1, "why", ())
        with self.assertRaises(recovery.RecoveryError):
            recovery.RecoveryPlan(recovery.RESTORE)
        with self.assertRaises(recovery.RecoveryError):
            recovery.plan_recovery("ok", recovery.ABSENT)


if __name__ == "__main__":
    unittest.main()
