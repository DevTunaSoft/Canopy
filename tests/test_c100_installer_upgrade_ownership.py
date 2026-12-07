"""Offline unit tests for the upgrade ownership and version decision.

Nothing is hashed from disk: the installed and candidate digests are declared,
so each case isolates one gate.
"""
import unittest

from canopy_features.installer import upgrade_ownership as upgrade

OLD = "2.0.0"
NEW = "2.4.1"
INSTALLED_DIGEST = "a" * 64
CANDIDATE_DIGEST = "b" * 64


def installed(state=upgrade.OWNED, recorded=INSTALLED_DIGEST, observed=INSTALLED_DIGEST):
    return upgrade.InstalledOwnership(state, recorded, observed)


def manifest(version=NEW, digest=CANDIDATE_DIGEST, schema=upgrade.SCHEMA):
    return upgrade.ReleaseManifest(version, digest, schema)


class VersionTests(unittest.TestCase):
    def test_versions_compare_numerically_not_lexically(self):
        self.assertLess(upgrade.parse_version("2.9.0"), upgrade.parse_version("2.10.0"))
        self.assertEqual(upgrade.format_version(upgrade.parse_version("02.1")), "2.1")

    def test_manifest_mapping_is_strict(self):
        parsed = upgrade.ReleaseManifest.from_mapping({
            "schema": 1, "version": NEW, "payload_sha256": CANDIDATE_DIGEST})
        self.assertEqual(parsed, manifest())
        self.assertNotIn("checksum", parsed.as_mapping())


class DecisionTests(unittest.TestCase):
    def test_forward_upgrade_is_allowed(self):
        decision = upgrade.plan_upgrade(installed(), OLD, manifest(), CANDIDATE_DIGEST)
        self.assertEqual(decision.old_version, OLD)
        self.assertEqual(decision.new_version, NEW)
        self.assertEqual(
            decision.replaced,
            ((2, 0, 0), (2, 4, 1)),
        )

    def test_equal_version_is_refused(self):
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.plan_upgrade(installed(), NEW, manifest(NEW), CANDIDATE_DIGEST)

    def test_older_version_is_refused_as_a_rollback(self):
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.plan_upgrade(installed(), "2.10.0", manifest("2.9.9"), CANDIDATE_DIGEST)


class OwnershipTests(unittest.TestCase):
    def test_foreign_marker_refuses_the_upgrade(self):
        for state in (upgrade.FOREIGN, upgrade.MODIFIED, upgrade.UNREADABLE):
            with self.assertRaises(upgrade.UpgradeError):
                upgrade.plan_upgrade(
                    installed(state=state), OLD, manifest(), CANDIDATE_DIGEST)

    def test_modified_payload_refuses_even_with_an_owned_marker(self):
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.plan_upgrade(
                installed(observed="c" * 64), OLD, manifest(), CANDIDATE_DIGEST)

    def test_candidate_digest_mismatch_refuses(self):
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.plan_upgrade(installed(), OLD, manifest(), "d" * 64)

    def test_verify_helpers_return_their_inputs_when_intact(self):
        record = installed()
        self.assertIs(upgrade.verify_installed(record), record)
        candidate = manifest()
        self.assertIs(
            upgrade.verify_candidate(candidate, CANDIDATE_DIGEST), candidate)


class RefusalTests(unittest.TestCase):
    def test_bad_version_text_is_refused(self):
        for text in ("", "2.", "v2.0", "2..1", "2.0.0.0.0.0.0", "2.0\n", 2, None):
            with self.assertRaises(upgrade.UpgradeError):
                upgrade.parse_version(text)

    def test_manifest_with_extra_or_missing_fields_is_refused(self):
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.ReleaseManifest.from_mapping({
                "schema": 1, "version": NEW, "payload_sha256": CANDIDATE_DIGEST,
                "signature": "x"})
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.ReleaseManifest.from_mapping({
                "schema": 1, "version": NEW})

    def test_bad_schema_and_digest_are_refused(self):
        with self.assertRaises(upgrade.UpgradeError):
            manifest(schema=2)
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.ReleaseManifest(NEW, "B" * 64)
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.InstalledOwnership("MAYBE", INSTALLED_DIGEST, INSTALLED_DIGEST)

    def test_a_backwards_decision_cannot_be_constructed(self):
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.UpgradeDecision("2.4.1", "2.0.0")
        with self.assertRaises(upgrade.UpgradeError):
            upgrade.UpgradeDecision("2.0.0", "2.0.0")


if __name__ == "__main__":
    unittest.main()
