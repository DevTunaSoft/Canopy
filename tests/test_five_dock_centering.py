"""Five-icon dock source and CI documentation contracts."""
import re
import unittest

from tests.five_dock_centering_support import (
    ACCEPTANCE,
    APPS,
    CENTERS,
    FROZEN,
    QT,
    TARGET,
    V3_NORMALIZED_PACK_SHA256,
    V3_RENDERER,
    WORKFLOW,
)

# Pinned digests that the live pin inventory (tests/test_c100_pin_audit_live.py)
# declares against this module: keep them here, not in the support module.
V3_PACK_MANIFEST_SHA256 = (
    "df0b7166b0a3269d7f99484d5196633193162eba56b334b25a1ea39f9682a360"
)
# Historical evidence only: these raw exported-manifest bytes are NOT the
# gate, because software antialiasing makes them runner-dependent.
HISTORICAL_CI_EXPORT_SHA256S = (
    "3464d1d03648d8f7814f4337174691d874faa4415c38d5c245dc5fe3f09981ac",
    "8879e5272bad316f5dcc25e4a42666c9da89ab4472ebfbee7eeac3cf46a704d7",
)


class FiveIconSourceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provider = (QT / "RoundedDockIconProvider.cpp").read_text(encoding="utf-8")
        cls.main = (QT / "main.cpp").read_text(encoding="utf-8")
        cls.header = (QT / "RoundedDockIconProvider.h").read_text(encoding="utf-8")
        cls.centers = CENTERS["760x500"]["desktop"]
        cls.five = [pt for name, pt in zip(APPS, cls.centers) if name in TARGET]

    def test_only_five_optical_offsets_and_three_frozen(self):
        table = self.provider.split("kFiveDockCenterOffsets = {")[1].split("};")[0]
        entries = re.findall(
            r'QStringLiteral\("([a-z]+)"\), QPointF\((-?\d+), (-?\d+)\)', table)
        self.assertEqual(len(entries), 5)
        self.assertEqual({name.title() for name, _, _ in entries}, TARGET)
        self.assertFalse({name.title() for name, _, _ in entries} & FROZEN)
        self.assertTrue(all(abs(int(x)) <= 9 and abs(int(y)) <= 9
                            for _, x, y in entries))
        self.assertIn("kFiveDockCenterOffsets.constFind(id)", self.provider)

    def test_default_runtime_and_exact_rollbacks_are_preserved(self):
        self.assertIn('args.contains(QStringLiteral("--dock-five-center-review"))',
                      self.main)
        self.assertIn("const bool dockFiveCenterModeSelected =", self.main)
        self.assertIn("(dockFiveCenterReviewMode || !dockCleanEdgesReviewMode)",
                      self.main)
        self.assertIn("DOCK_FIVE_CENTER_FAIL", self.main)
        self.assertNotIn("dockFiveCenterReviewMode = true", self.main)
        self.assertIn('bool fiveOnlyCenterReviewMode = false', self.header)
        self.assertIn("if (fiveOnlyCenterReviewMode && !cleanSourceEdgesReviewMode)",
                      self.provider)
        self.assertIn('constexpr auto kPackRenderer = "canopy-five-qt-v3";',
                      self.provider)

    def test_runtime_distinguishes_verified_pack_from_fallback(self):
        self.assertIn('args.contains(QStringLiteral("--require-five-production-icons"))',
                      self.main)
        self.assertIn("FIVE_PRODUCTION_PACK_FAIL: pack absent or SHA-invalid",
                      self.main)
        self.assertIn("FIVE_PRODUCTION_PACK_VERIFIED: exactly five SHA-verified",
                      self.main)
        self.assertIn("FIVE_PRODUCTION_PACK_FALLBACK: exact original-derived",
                      self.main)
        self.assertIn("DOCK_FIVE_CENTER_ACTIVE", self.main)


class CiPackStagingContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")
        cls.acceptance = ACCEPTANCE.read_text(encoding="utf-8")

    def test_ci_exports_validates_and_stages_the_v3_pack(self):
        wf = self.workflow
        self.assertIn("--export-five-production-icons build/classic/production-icons", wf)
        self.assertIn("tools/validate_five_production_icons.py", wf)
        self.assertIn("--production-dir build/classic/production-icons", wf)
        self.assertIn("production-icons/manifest.json", wf)
        self.assertIn("sha256sum build/classic/production-icons/manifest.json", wf)
        self.assertIn("--pack-dir build/classic/production-icons", wf)
        self.assertIn("--reproducible-dir test-artifacts/reproducible-five-icons", wf)
        self.assertIn("--approved-art-dir prototype/classic/assets/approved", wf)
        self.assertIn("V3_PACK_NORMALIZED_IDENTITY_PASS", wf)
        self.assertIn("five-production-pack-identity.json", wf)
        # The exported raster is runner-dependent: no byte-exact gate remains.
        self.assertNotIn("| sha256sum -c -", wf)
        self.assertNotIn("diff -r build/classic/production-icons", wf)
        for raw_hash in HISTORICAL_CI_EXPORT_SHA256S:
            self.assertNotIn(raw_hash, wf)

    def test_ci_verifies_default_activation_identity_not_a_widened_rectangle(self):
        wf = self.workflow
        self.assertIn("--frozen-identity", wf)
        self.assertIn('--before "test-artifacts/classic-$size.png"', wf)
        self.assertIn("dock-five-center-identity-$size.json", wf)
        self.assertNotIn("--dock-clean-edges-review", wf)

    def test_ci_requires_verified_runtime_and_rejects_fallback(self):
        wf = self.workflow
        self.assertIn("--require-five-production-icons", wf)
        self.assertIn("--pack-log test-artifacts/five-production-runtime.log", wf)
        self.assertIn("FIVE_PRODUCTION_PACK_VERIFIED=1", wf)
        self.assertIn("tools.check_five_dock_centering", wf)
        # A staged log check must explicitly reject a fallback verdict.
        self.assertIn("verify_pack_activation", wf)

    def test_acceptance_doc_records_bounded_jitter_not_zero_pixels(self):
        doc = self.acceptance
        self.assertIn("bounded one-level compositing jitter", doc)
        self.assertIn("FROZEN_JITTER_MAX", doc)
        self.assertNotIn("rejects even **one changed", doc)
        self.assertNotIn("rejects even one changed", doc)
        self.assertIn(V3_PACK_MANIFEST_SHA256, doc)
        self.assertIn(V3_RENDERER, doc)

    def test_acceptance_doc_records_normalized_pack_identity_not_raw_hash(self):
        doc = self.acceptance
        self.assertIn(V3_NORMALIZED_PACK_SHA256, doc)
        self.assertIn("bounded normalized", doc)
        self.assertIn("MAX_PACK_CHANNELS_PER_ICON", doc)
        for raw_hash in HISTORICAL_CI_EXPORT_SHA256S:
            self.assertIn(raw_hash, doc)
        self.assertNotIn("An independent re-export must byte-match", doc)


if __name__ == "__main__":
    unittest.main()
