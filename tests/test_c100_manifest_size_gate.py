"""Owner-icon manifest loader: size is decided by bytes read, never by st_size.

PR #995 removed a ``st_size`` refusal from ``readBounded`` because a five-byte
sysfs value reported 4096 bytes. The owner-icon loader carried the same shape in
two places (the startup verifier and the provider it registers), so a manifest
entry whose metadata claimed more than 4 MB was refused *before* being read and
reported as ``missing or unsafe`` -- indistinguishable from an absent, a
symlinked, an out-of-root or an unreadable file.

These checks pin the repaired contract:

* no owner-icon code path refuses from ``st_size``;
* the read is bounded at ``limit + 1``, so the 4 MB ceiling is still enforced
  without trusting metadata and an over-limit file is never silently truncated;
* over-limit has its own diagnostic, so the four caller-visible cases (valid
  under limit, over limit, absent, unreadable) stay distinguishable.

Source assertions plus a fixture directory whose manifest names one file over
the limit. The fixture exercises the bounded-read semantics in Python against
the exact constant and comparison the C++ uses; it does not claim a compiled
Qt run.
"""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
SOURCE = CLASSIC / "main.cpp"
PROVIDER = CLASSIC / "RoundedDockIconProvider.h"

LIMIT = 4_000_000
CONSTANT = "static constexpr qint64 kOwnerIconMaxBytes = 4'000'000;"
VERIFY_OVER_LIMIT = "owner icon exceeds the 4000000-byte limit: "
PROVIDER_OVER_LIMIT = "owner icon file exceeds the 4000000-byte limit: "
VERIFY_MISSING = (
    "owner icon is missing, unsafe or outside the directory: ")
PROVIDER_MISSING = "owner icon file is missing or unsafe: "
VERIFY_UNREADABLE = "cannot read owner icon: "
PROVIDER_UNREADABLE = "owner icon file is unreadable: "
EMPTY_MANIFEST = "owner icons manifest needs exactly eight entries"


def bounded_reason(path, limit=LIMIT):
    """Mirror of the loader's per-entry decision, in the same order.

    Returns "" for a usable file and a short reason otherwise. Reasons are
    deliberately one-per-case: size is decided by bytes read, not by lstat.
    """
    target = Path(path)
    try:
        target.lstat()
    except OSError:
        return "absent"
    if target.is_symlink() or not target.is_file():
        return "not-regular-file"
    try:
        with open(target, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return "unreadable"
    if len(data) > limit:
        return "too-large"
    return ""


def walk_manifest(root, limit=LIMIT):
    """First (path, reason) the loader would refuse, or (None, "")."""
    manifest = json.loads((Path(root) / "manifest.json").read_text("utf-8"))
    for entry in manifest["icons"]:
        reason = bounded_reason(Path(root) / entry["path"], limit)
        if reason:
            return entry["path"], reason
    return None, ""


class ManifestSizeGateSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SOURCE.read_text(encoding="utf-8")
        start = cls.source.index("static constexpr qint64 kOwnerIconMaxBytes")
        end = cls.source.index("QImage OwnerIconsPreviewProvider::requestImage")
        cls.loader = cls.source[start:end]
        cls.verify_block = cls.source[
            cls.source.index("static bool verifyOwnerIconsPreview"):
            cls.source.index("OwnerIconsPreviewProvider::OwnerIconsPreviewProvider")]
        cls.provider_block = cls.source[
            cls.source.index("OwnerIconsPreviewProvider::OwnerIconsPreviewProvider"):
            cls.source.index("QImage OwnerIconsPreviewProvider::requestImage")]

    def test_the_ceiling_is_one_named_constant(self):
        self.assertIn(CONSTANT, self.source)
        # The old literal appeared inline in both gates; only the constant may
        # now carry the number, so the two call sites cannot drift. The
        # wallpaper's 24'000'000 ceiling is a different bound and must not be
        # mistaken for this one.
        inline = re.findall(r"(?<![\d])4'000'000", self.source)
        self.assertEqual(inline, ["4'000'000"])
        self.assertEqual(self.source.count("= 4'000'000;"), 1)
        self.assertEqual(self.source.count("kOwnerIconMaxBytes"), 5)

    def test_no_owner_icon_refusal_is_decided_from_st_size(self):
        self.assertNotIn("asset.size() >", self.loader)
        self.assertNotIn("info.size() >", self.loader)
        self.assertNotIn(".size() > 4", self.loader)
        self.assertNotIn("4'000'000 ||", self.loader)

    def test_no_unbounded_read_remains_for_an_on_disk_icon(self):
        # manifest.readAll() is a compile-time Qt resource, not an on-disk file
        # whose metadata could disagree with its content.
        self.assertNotIn("file.readAll()", self.loader)
        self.assertEqual(self.loader.count("manifest.readAll()"), 2)
        self.assertEqual(self.loader.count("file.read(kOwnerIconMaxBytes + 1)"), 2)

    def test_over_limit_is_detected_from_the_bytes_read(self):
        self.assertEqual(
            self.loader.count("if (bytes.size() > kOwnerIconMaxBytes) {"), 2)
        # Truncation must be refused before the digest, never hashed as a
        # prefix: the digest of limit+1 bytes can never match the manifest.
        over = self.verify_block.index(VERIFY_OVER_LIMIT)
        digest = self.verify_block.index("QCryptographicHash::hash(")
        self.assertLess(over, digest)

    def test_verifier_reports_over_limit_as_its_own_reason(self):
        self.assertIn(VERIFY_OVER_LIMIT, self.verify_block)
        self.assertNotIn(VERIFY_OVER_LIMIT, self.provider_block)

    def test_provider_reports_over_limit_as_its_own_reason(self):
        self.assertIn(PROVIDER_OVER_LIMIT, self.provider_block)
        self.assertNotIn(PROVIDER_OVER_LIMIT, self.verify_block)

    def test_over_limit_cannot_be_confused_with_missing_or_unreadable(self):
        for reason in (VERIFY_OVER_LIMIT, PROVIDER_OVER_LIMIT):
            self.assertNotIn("missing", reason)
            self.assertNotIn("unsafe", reason)
            self.assertNotIn("unreadable", reason)
        self.assertNotEqual(VERIFY_OVER_LIMIT, VERIFY_MISSING)

    def test_absent_and_out_of_root_stay_one_documented_reason(self):
        # The string is quoted in docs/CLASSIC_OWNER_ICONS_OPTIN.md; the fix
        # must not rename it, only stop folding size into it.
        self.assertIn(VERIFY_MISSING, self.verify_block)
        self.assertIn(PROVIDER_MISSING, self.provider_block)
        self.assertIn("!asset.isFile() || asset.isSymLink()", self.verify_block)
        self.assertIn("!info.isFile() || info.isSymLink()", self.provider_block)

    def test_unreadable_stays_its_own_reason_on_both_sides(self):
        self.assertIn(VERIFY_UNREADABLE, self.verify_block)
        self.assertIn(PROVIDER_UNREADABLE, self.provider_block)
        unreadable = self.verify_block.index(VERIFY_UNREADABLE)
        bounded = self.verify_block.index("file.read(kOwnerIconMaxBytes + 1)")
        self.assertLess(unreadable, bounded)

    def test_empty_manifest_is_a_different_reason_than_over_limit(self):
        self.assertIn(EMPTY_MANIFEST, self.provider_block)
        self.assertIn("owner icons manifest is invalid", self.provider_block)
        self.assertNotEqual(EMPTY_MANIFEST, PROVIDER_OVER_LIMIT)

    def test_caller_surfaces_the_reason_and_fails_closed(self):
        caller = self.source[
            self.source.index("if (!ownerIcons->isValid()) {"):]
        self.assertIn('qCritical().noquote() << "OWNER_ICONS_PREVIEW_FAIL:"',
                      caller)
        self.assertIn("<< ownerProviderError;", caller)
        self.assertIn("return 3;", caller)

    def test_provider_is_valid_only_with_all_eight_images(self):
        header = PROVIDER.read_text(encoding="utf-8")
        self.assertIn("bool isValid() const { return m_images.size() == 8; }",
                      header)

    def test_no_regenerated_fallback_can_mask_a_refusal(self):
        self.assertIn("No SVG or regenerated fallback is ever consulted.",
                      self.source)
        self.assertNotIn("QPainter", self.loader)


class ManifestSizeGateFixtureTests(unittest.TestCase):
    """One fixture manifest whose entry is genuinely over the limit."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "icons").mkdir()
        self.entries = []
        for name in ("Browser", "Mail", "Files", "Calendar", "Photos",
                     "Music", "Terminal", "Settings"):
            relative = "icons/{0}.png".format(name)
            (self.root / relative).write_bytes(b"\x89PNG" + b"\0" * 60)
            self.entries.append({"name": name, "path": relative,
                                 "sha256": "0" * 64})
        (self.root / "manifest.json").write_text(
            json.dumps({"schema_version": 1, "icons": self.entries}),
            encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_fixture_manifest_has_the_eight_required_entries(self):
        manifest = json.loads((self.root / "manifest.json").read_text("utf-8"))
        self.assertEqual(len(manifest["icons"]), 8)

    def test_valid_under_limit_is_accepted(self):
        self.assertEqual(bounded_reason(self.root / "icons" / "Mail.png"), "")

    def test_exactly_at_the_limit_is_accepted(self):
        target = self.root / "icons" / "Files.png"
        with open(target, "wb") as handle:
            handle.truncate(LIMIT)
        self.assertEqual(bounded_reason(target), "")

    def test_one_byte_over_the_limit_is_over_limit(self):
        target = self.root / "icons" / "Music.png"
        with open(target, "wb") as handle:
            handle.truncate(LIMIT + 1)
        self.assertEqual(bounded_reason(target), "too-large")

    def test_fixture_manifest_surfaces_the_over_limit_entry(self):
        oversized = self.root / "icons" / "Photos.png"
        with open(oversized, "wb") as handle:
            handle.truncate(LIMIT + 4096)
        path, reason = walk_manifest(self.root)
        self.assertEqual(path, "icons/Photos.png")
        self.assertEqual(reason, "too-large")
        self.assertNotEqual(reason, "absent")

    def test_absent_entry_is_reported_as_absent_not_over_limit(self):
        (self.root / "icons" / "Terminal.png").unlink()
        path, reason = walk_manifest(self.root)
        self.assertEqual(path, "icons/Terminal.png")
        self.assertEqual(reason, "absent")
        self.assertNotEqual(reason, "too-large")

    @unittest.skipIf(os.name == "nt", "POSIX chmod/symlink semantics required")
    def test_symlink_is_refused_as_not_regular(self):
        target = self.root / "icons" / "Browser.png"
        link = self.root / "icons" / "Browser.link.png"
        link.symlink_to(target)
        self.assertEqual(bounded_reason(link), "not-regular-file")

    @unittest.skipIf(
        os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0,
        "root can read a 0o000 file; Windows has no POSIX mode bits")
    def test_unreadable_file_is_unreadable_not_over_limit(self):
        target = self.root / "icons" / "Settings.png"
        os.chmod(target, 0o000)
        try:
            self.assertEqual(bounded_reason(target), "unreadable")
        finally:
            os.chmod(target, 0o644)


if __name__ == "__main__":
    unittest.main()
