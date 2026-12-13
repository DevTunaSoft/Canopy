"""Exported v3 pack identity and activation contracts."""
import json
import tempfile
import unittest
from pathlib import Path

from tests.five_dock_centering_support import (
    ComparisonError,
    V3_NORMALIZED_PACK_SHA256,
    V3_NORMALIZED_RGB_BUCKET,
    V3_RENDERER,
    compare_pack_pixels,
    lf_approved_art,
    make_v3_pack,
    normalize_rgb_channel,
    normalized_pack_digest,
    verify_pack_activation,
    verify_v3_pack_identity,
)


class V3PackNormalizedIdentityTests(unittest.TestCase):
    """RED/GREEN controls for the bounded exported-pack identity gate."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.reference = make_v3_pack(self.root / "reference")
        self.candidate = make_v3_pack(self.root / "candidate")
        self.approved = lf_approved_art(self.root / "approved")

    def noise(self, count, value=26):
        return {"1x/browser.png": {
            (4 + i, 4): (value, 35, 45, 255) for i in range(count)}}

    def write_candidate(self, changes):
        make_v3_pack(self.candidate, changes)

    def test_identical_exports_pass_bounded_comparison(self):
        report = compare_pack_pixels(self.reference, self.candidate)
        self.assertEqual(set(report["per_png_changed_channels"].values()), {0})
        self.assertEqual(report["alpha_changes"], 0)
        self.assertEqual(report["missing_pngs"], 0)
        self.assertEqual(normalized_pack_digest(self.reference),
                         normalized_pack_digest(self.candidate))

    def test_one_level_noise_up_to_cap_is_recorded_not_rejected(self):
        self.write_candidate(self.noise(11))
        report = compare_pack_pixels(self.reference, self.candidate)
        self.assertEqual(report["per_png_changed_channels"]["1x/browser.png"], 11)
        self.assertEqual(normalized_pack_digest(self.reference),
                         normalized_pack_digest(self.candidate))

    def test_larger_delta_alpha_and_excess_channels_fail_closed(self):
        with self.subTest(case="two levels"):
            self.write_candidate(self.noise(1, 27))
            with self.assertRaisesRegex(ComparisonError, "per-channel delta"):
                compare_pack_pixels(self.reference, self.candidate)
        with self.subTest(case="alpha shift"):
            self.write_candidate({"1x/browser.png": {(4, 4): (25, 35, 45, 254)}})
            with self.assertRaisesRegex(ComparisonError, "alpha changed"):
                compare_pack_pixels(self.reference, self.candidate)
        with self.subTest(case="over channel cap"):
            self.write_candidate(self.noise(12))
            with self.assertRaisesRegex(ComparisonError,
                                        "exceeds 11 changed RGB channels"):
                compare_pack_pixels(self.reference, self.candidate)
        with self.subTest(case="aggregate over densities"):
            changes = self.noise(6)
            changes["2x/browser.png"] = {
                (4 + i, 4): (26, 35, 45, 255) for i in range(6)}
            self.write_candidate(changes)
            with self.assertRaisesRegex(ComparisonError,
                                        "icon browser exceeds 11 changed RGB channels"):
                compare_pack_pixels(self.reference, self.candidate)

    def test_missing_and_extra_pngs_fail_closed(self):
        (self.candidate / "2x/mail.png").unlink()
        with self.assertRaisesRegex(ComparisonError, "missing pack files"):
            compare_pack_pixels(self.reference, self.candidate)
        self.write_candidate({})
        (self.candidate / "stray.png").write_bytes(b"not a v3 PNG")
        with self.assertRaisesRegex(ComparisonError, "unexpected pack file"):
            compare_pack_pixels(self.reference, self.candidate)

    def test_rounding_merges_observed_aa_pairs_but_not_larger_steps(self):
        self.assertEqual(V3_NORMALIZED_PACK_SHA256,
                         "ccf5bf9f09d4235a266227ed46f1f39f77e17641fd618f2f438062503a7b6bf8")
        self.assertEqual(V3_NORMALIZED_RGB_BUCKET, 4)
        for old, new in ((128, 127), (43, 42), (26, 25), (60, 59),
                         (98, 97), (116, 115), (2, 1)):
            with self.subTest(pair=(old, new)):
                self.assertEqual(normalize_rgb_channel(old),
                                 normalize_rgb_channel(new))
        self.assertNotEqual(normalize_rgb_channel(128),
                            normalize_rgb_channel(130))
        # A two-level step can land in one bucket; the raw delta bound, not
        # the rounding alone, is what rejects it.
        self.write_candidate({"1x/browser.png": {(4, 4): (27, 35, 45, 255)}})
        with self.assertRaisesRegex(ComparisonError, "per-channel delta"):
            compare_pack_pixels(self.reference, self.candidate)

    def test_full_identity_gate_accepts_bounded_noise_and_rejects_wrong_pin(self):
        expected = normalized_pack_digest(self.reference)
        self.write_candidate(self.noise(11))
        result = verify_v3_pack_identity(
            self.reference, self.candidate, self.approved,
            expected_normalized_sha=expected)
        self.assertTrue(result["master_sha256_exact"])
        self.assertTrue(result["renderer_and_file_sha256_exact"])
        self.assertFalse(result["byte_exact_exported_manifest_gate"])
        self.assertEqual(result["per_png_changed_channels"]["1x/browser.png"], 11)
        with self.assertRaisesRegex(ComparisonError,
                                    "normalized pack identity mismatch"):
            verify_v3_pack_identity(
                self.reference, self.candidate, self.approved,
                expected_normalized_sha="0" * 64)


class VerifiedProductionPackActivationTests(unittest.TestCase):
    def test_verified_log_is_accepted(self):
        log = ("CANOPY_APPROVED_ART_VERIFIED\n"
               "DOCK_FIVE_CENTER_ACTIVE: Browser, Mail, Files, Terminal, Settings\n"
               "FIVE_PRODUCTION_PACK_VERIFIED: exactly five SHA-verified icons\n")
        result = verify_pack_activation(log)
        self.assertEqual(result["FIVE_PRODUCTION_PACK_VERIFIED"], 1)
        self.assertEqual(result["fallback_count"], 0)
        self.assertEqual(result["renderer"], V3_RENDERER)

    def test_fallback_fail_missing_and_duplicate_markers_fail_closed(self):
        verified = "FIVE_PRODUCTION_PACK_VERIFIED: exactly five SHA-verified icons\n"
        cases = {
            "fallback": verified + "FIVE_PRODUCTION_PACK_FALLBACK: renderer\n",
            "fail": verified + "FIVE_PRODUCTION_PACK_FAIL: pack absent or SHA-invalid\n",
            "missing": "DOCK_FIVE_CENTER_ACTIVE: no pack\n",
            "duplicate": verified + verified,
            "fallback only": "FIVE_PRODUCTION_PACK_FALLBACK: renderer\n",
        }
        for label, text in cases.items():
            with self.subTest(case=label), self.assertRaisesRegex(
                    ComparisonError, "FIVE_PRODUCTION_PACK_NOT_VERIFIED"):
                verify_pack_activation(text)
        with self.assertRaises(ComparisonError):
            verify_pack_activation(None)

    def test_cli_writes_activation_report_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "runtime.log"
            report = Path(d) / "activation.json"
            log.write_text(
                "FIVE_PRODUCTION_PACK_VERIFIED: exactly five SHA-verified icons\n",
                encoding="utf-8")
            self.assertEqual(0, __import__("tools.check_five_dock_centering",
                                           fromlist=["main"]).main(
                ["--pack-log", str(log), "--output", str(report)]))
            self.assertEqual(1, json.loads(report.read_text(encoding="utf-8"))[
                "FIVE_PRODUCTION_PACK_VERIFIED"])
            log.write_text("FIVE_PRODUCTION_PACK_FALLBACK: renderer\n",
                           encoding="utf-8")
            self.assertEqual(1, __import__("tools.check_five_dock_centering",
                                           fromlist=["main"]).main(
                ["--pack-log", str(log), "--output", str(report)]))


if __name__ == "__main__":
    unittest.main()
