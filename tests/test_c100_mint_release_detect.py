'Offline unit tests for read-only Linux Mint release detection.'
import json; import tempfile; import unittest; from pathlib import Path; from canopy_features.mint.release_detect import DEFAULT_RELEASE_PATH, clean_version, detect; from tests.test_c100_mint_rows_support import branch, each, setitem, withall
VALID_MINT = 'ID=linuxmint\nVERSION_ID="22.3"\nPRETTY_NAME="Linux Mint 22.3"\n'
if __name__ == '__main__': unittest.main()
ROWS = (
    ('ReleaseDetectTests.test_default_path_is_system_os_release', lambda t: t.assertEqual(DEFAULT_RELEASE_PATH, '/etc/os-release')),
    ('ReleaseDetectTests.test_default_path_probe_is_safe_on_any_host', lambda t: ((report := detect()), t.assertTrue(report['probe_only']), t.assertEqual(report['release_acceptance'], 'NOT_RUN'), t.assertIn(report['compatibility'], ('unknown', 'not_mint', 'supported', 'unsupported')))),
    ('ReleaseDetectTests.test_real_mint_release_matches_supported_major', lambda t: ((path := t.write('os-release', VALID_MINT)), (report := detect(path, supported=('22',))), t.assertEqual(report['read_status'], 'ok'), t.assertTrue(report['mint_identified']), t.assertEqual(report['version_id'], '22.3'), t.assertEqual(report['compatibility'], 'supported'), t.assertTrue(report['probe_only']), t.assertEqual(report['release_acceptance'], 'NOT_RUN'))),
    ('ReleaseDetectTests.test_exact_version_and_unsupported_release', lambda t: ((path := t.write('os-release', VALID_MINT)), t.assertEqual(detect(path, supported=('22.3',))['compatibility'], 'supported'), (report := detect(path, supported=('20', '21'))), t.assertEqual(report['compatibility'], 'unsupported'), t.assertTrue(report['mint_identified']))),
    ('ReleaseDetectTests.test_empty_support_matrix_never_claims_acceptance', lambda t: ((path := t.write('os-release', VALID_MINT)), (report := detect(path)), t.assertEqual(report['compatibility'], 'unsupported'), t.assertEqual(report['release_acceptance'], 'NOT_RUN'))),
    ('ReleaseDetectTests.test_missing_release_file', lambda t: ((report := detect(t.dir / 'absent', supported=('22',))), t.assertEqual(report['read_status'], 'missing-or-unreadable'), t.assertFalse(report['mint_identified']), t.assertEqual(report['version_id'], ''), t.assertEqual(report['compatibility'], 'unknown'))),
    ('ReleaseDetectTests.test_empty_release_file', lambda t: ((path := t.write('os-release', '')), (report := detect(path)), t.assertEqual(report['read_status'], 'empty'), t.assertEqual(report['compatibility'], 'unknown'))),
    ('ReleaseDetectTests.test_non_mint_distro_not_passed_as_mint', lambda t: ((path := t.write('os-release', 'ID=ubuntu\nVERSION_ID="24.04"\n')), (report := detect(path, supported=('22',))), t.assertFalse(report['mint_identified']), t.assertEqual(report['version_id'], ''), t.assertEqual(report['compatibility'], 'not_mint'))),
    ('ReleaseDetectTests.test_forged_version_is_rejected_not_matched', lambda t: ((path := t.write('os-release', 'ID=linuxmint\nVERSION_ID="22.3; rm -rf /"\nTOKEN=forged\n')), (report := detect(path, supported=('22.3',))), t.assertTrue(report['mint_identified']), t.assertEqual(report['version_id'], ''), t.assertEqual(report['compatibility'], 'unknown'))),
    ('ReleaseDetectTests.test_forged_extra_fields_are_ignored', lambda t: ((path := t.write('os-release', 'ID=linuxmint\nVERSION_ID=22.3\nHOME=/root\nCANOPY_SECRET=leak\n')), (report := detect(path, supported=('22',))), (serialized := json.dumps(report)), t.assertNotIn('CANOPY_SECRET', serialized), t.assertNotIn('/root', serialized), t.assertNotIn('leak', serialized))),
    ('ReleaseDetectTests.test_malformed_identity_not_treated_as_mint', lambda t: ((path := t.write('os-release', 'ID="linuxmint\nVERSION_ID=22.3\n')), (report := detect(path, supported=('22',))), t.assertFalse(report['mint_identified']), t.assertEqual(report['compatibility'], 'not_mint'))),
    ('ReleaseDetectTests.test_control_character_version_is_ignored', lambda t: ((path := t.write('os-release', 'ID=linuxmint\nVERSION_ID=22.' + chr(0) + '3\n')), (report := detect(path, supported=('22',))), t.assertTrue(report['mint_identified']), t.assertEqual(report['version_id'], ''), t.assertEqual(report['compatibility'], 'unknown'))),
    ('ReleaseDetectTests.test_oversized_release_file_is_bounded', lambda t: ((path := t.write('os-release', 'ID=linuxmint\nVERSION_ID=22.3\n#' + 'x' * 10000)), (report := detect(path, supported=('22',))), t.assertEqual(report['read_status'], 'oversized'), t.assertEqual(report['compatibility'], 'unknown'))),
    ('ReleaseDetectTests.test_clean_version_accepts_dotted_numeric', lambda t: each(t, ('22', '22.3', '21.3.1'), lambda t, good: withall(t, (t.subTest(version=good),), lambda t: t.assertEqual(clean_version(good), good)))),
    ('ReleaseDetectTests.test_clean_version_rejects_forged_values', lambda t: each(t, ('', 'abc', '22.x', '22.3.4.5', '-1', '9' * 20, 22, None), lambda t, bad: withall(t, (t.subTest(version=bad),), lambda t: t.assertEqual(clean_version(bad), '')))),
)
class MintRowTests(unittest.TestCase):
    def setUp(self): self.tmp = tempfile.TemporaryDirectory(prefix='canopy-release-detect-'); self.addCleanup(self.tmp.cleanup); self.dir = Path(self.tmp.name)
    def write(self, name, text): path = self.dir / name; path.write_text(text, encoding='utf-8'); return path
    def test_all_rows(self):
        for label, run in ROWS:
            with self.subTest(label=label): self.setUp(); run(self)

if __name__ == "__main__": unittest.main()
