"""Regression coverage for authorized Canopy integration base refs.

The supervisor queue must accept the named Canopy integration branches as
task bases without widening the other base or branch-name rules.
"""
from __future__ import annotations

import unittest

from canopy_supervisor import policy


def task(**overrides):
    definition = {
        "id": "base-ref-153",
        "title": "Authorized integration base ref",
        "objective": "Validate the base ref of a bounded supervisor task.",
        "scope": ["docs/base-ref-153.md"],
        "base": "main",
        "branch": "feat/canopy-supervisor-base-ref-153",
    }
    definition.update(overrides)
    return definition


class IntegrationBaseRefTests(unittest.TestCase):
    VALID = (
        "integration/canopy-plasma6-20261127",
        "integration/canopy-classic-20261123",
        "integration/canopy-plasma6-20261128",
        "integration/canopy-classic-20261124",
    )
    MALFORMED = (
        "integration/canopy-plasma6",
        "integration/canopy-plasma6-",
        "integration/canopy-plasma6-2026112",
        "integration/canopy-plasma6-202611270",
        "integration/canopy-plasma6-2026-11-27",
        "integration/canopy-plasma6-20261127-extra",
        "integration/canopy-plasma6-20261127/evil",
        "integration/canopy-plasma6-abcdefgh",
        "integration/canopy-plasma6_20261127",
        "integration/canopy-Plasma6-20261127",
        "integration/canopy-classic-2026112",
        "integration/canopy-classic-20261123-r2",
        "INTEGRATION/canopy-plasma6-20261127",
        "refs/heads/integration/canopy-plasma6-20261127",
    )
    OTHER_INTEGRATION = (
        "integration/mint-testlab-alpha",
        "integration/native-bundle-candidate-20261128",
        "integration/verified-fixes-20261123",
        "integration/canopy-modern-20261127",
        "integration/canopy-plasma6-legacy",
    )
    LEGACY_BASES = (
        "main",
        "feat/canopy-supervisor-base-ref-153",
        "feature/base-ref-variant",
        "fix/base-guard",
        "docs/base-refs",
        "qa/base-refs",
        "test/base-refs",
    )
    INVALID_BASES = (
        "develop",
        "master",
        "release/20261127",
        "main/feature",
        "feat/x",
        "FEAT/base-refs",
        "feat/base refs",
        "../main",
    )

    def assert_valid_base(self, base):
        clean = policy.validate_task(task(base=base))
        self.assertEqual(clean["base"], base)
        self.assertEqual(clean["branch"], "feat/canopy-supervisor-base-ref-153")
        self.assertEqual(clean["scope"], ["docs/base-ref-153.md"])

    def assert_invalid_base(self, base):
        with self.assertRaises(policy.PolicyError) as caught:
            policy.validate_task(task(base=base))
        self.assertIn("invalid base ref", str(caught.exception))

    def test_accepts_authorized_plasma6_integration_base(self):
        self.assert_valid_base("integration/canopy-plasma6-20261127")

    def test_accepts_all_authorized_canopy_integration_bases(self):
        for base in self.VALID:
            with self.subTest(base=base):
                self.assert_valid_base(base)

    def test_rejects_malformed_canopy_integration_refs(self):
        for base in self.MALFORMED:
            with self.subTest(base=base):
                self.assert_invalid_base(base)

    def test_rejects_other_integration_refs(self):
        for base in self.OTHER_INTEGRATION:
            with self.subTest(base=base):
                self.assert_invalid_base(base)

    def test_legacy_main_and_topic_bases_remain_valid(self):
        for base in self.LEGACY_BASES:
            with self.subTest(base=base):
                self.assert_valid_base(base)

    def test_invalid_bases_remain_rejected(self):
        for base in self.INVALID_BASES:
            with self.subTest(base=base):
                self.assert_invalid_base(base)

    def test_integration_ref_is_still_invalid_as_worker_branch(self):
        for branch in ("integration/canopy-plasma6-20261127",
                       "integration/canopy-classic-20261123"):
            with self.subTest(branch=branch):
                with self.assertRaises(policy.PolicyError) as caught:
                    policy.validate_task(task(branch=branch))
                self.assertIn("invalid branch name", str(caught.exception))

    def test_integration_base_does_not_bypass_other_task_validation(self):
        with self.assertRaises(policy.PolicyError):
            policy.validate_task(task(base="integration/canopy-plasma6-20261127",
                                      scope=["canopy/assets/icon.png"]))
        with self.assertRaises(policy.PolicyError):
            policy.validate_task(task(base="integration/canopy-plasma6-20261127",
                                      depends_on=["BAD DEPENDENCY"]))
        with self.assertRaises(policy.PolicyError):
            policy.validate_task(task(base="integration/canopy-plasma6-20261127",
                                      kind="implementation"))


if __name__ == "__main__":
    unittest.main()
