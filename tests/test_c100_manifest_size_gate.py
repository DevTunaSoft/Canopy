"""Owner-icon manifest loader: absent, unsafe and too-large are three reasons.

``#1037`` measured the same defect twice on the Plasma 6 trunk: an overstated
``st_size`` in ``info.size() > 4'000'000`` shared one ``if`` with the
missing-file and symlink checks, so an existing, safe file was reported as
``missing or unsafe`` -- false about both. ``#997`` fixed it on a base the
train no longer had (``WRONG_BASE``); this test pins the relaunch on the
current trunk.

The repaired contract, enforced for both call sites (the startup verifier
``verifyOwnerIconsPreview`` and the provider constructor
``OwnerIconsPreviewProvider::OwnerIconsPreviewProvider``):

* the three judgements are separate and each owns its words -- absent is not
  unsafe, and too-large is neither of them;
* too-large is decided from the bytes the bounded read returned, never from
  ``st_size``; the read asks for ``limit + 1`` so the ceiling is still
  enforced and an over-limit file is never hashed as a truncated prefix;
* one shared helper performs the per-entry refusal gate for both call sites,
  so their ordering cannot drift;
* a file that passes yields the same manifest bytes as before -- this is a
  refusal-path fix, not a transform.

Source assertions plus a fixture directory whose entries exercise the
bounded-read semantics in Python against the exact constant and comparisons
the C++ uses. The fixture does not claim a compiled Qt run.
"""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from tests.subtest_tables_support import assert_rows

ROOT = Path(__file__).resolve().parents[1]
CLASSIC = ROOT / "prototype" / "classic"
SOURCE = CLASSIC / "main.cpp"
PROVIDER = CLASSIC / "RoundedDockIconProvider.h"

LIMIT = 4_000_000
CONSTANT = "static constexpr qint64 kOwnerIconMaxBytes = 4'000'000;"
HELPER_DEF = "static bool readBoundedOwnerIcon("
VERIFY_SIG = "static bool verifyOwnerIconsPreview"
CTOR = "OwnerIconsPreviewProvider::OwnerIconsPreviewProvider"
REQUEST = "QImage OwnerIconsPreviewProvider::requestImage"

# The three judgements. The helper composes "<noun>" + fragment + relative;
# the noun differs per call site, the fragments must not.
ABSENT_FRAGMENT = " is absent: "
UNSAFE_FRAGMENT = " is unsafe (symlink, non-regular or outside the directory): "
OVER_FRAGMENT = " exceeds the 4000000-byte limit: "
UNREADABLE_FRAGMENT = " is unreadable: "
VERIFIER_NOUN = 'QStringLiteral("owner icon")'
PROVIDER_NOUN = 'QStringLiteral("owner icon file")'

EMPTY_MANIFEST = "owner icons manifest needs exactly eight entries"


def bounded_reason(path, limit=LIMIT):
    """Mirror of the shared helper's per-entry decision, in the same order.

    Returns "" for a usable file and a short reason otherwise. Size is decided
    by the bytes read; nothing here consults ``st_size`` for the verdict.
    """
    target = Path(path)
    if target.is_symlink():
        return "unsafe"
    if not target.exists():
        return "absent"
    if not target.is_file():
        return "unsafe"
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
        end = cls.source.index(REQUEST)
        cls.loader = cls.source[start:end]
        cls.helper = cls.source[
            cls.source.index(HELPER_DEF):
            cls.source.index(VERIFY_SIG)]
        cls.verify_block = cls.source[
            cls.source.index(VERIFY_SIG):cls.source.index(CTOR)]
        cls.provider_block = cls.source[
            cls.source.index(CTOR):cls.source.index(REQUEST)]

    def test_the_ceiling_is_one_named_constant(self):
        self.assertIn(CONSTANT, self.source)
        # The old literal appeared inline in both gates; only the constant may
        # now carry the number, so the two call sites cannot drift. The
        # wallpaper's 24'000'000 ceiling is a different bound.
        inline = re.findall(r"(?<![\d])4'000'000", self.source)
        self.assertEqual(inline, ["4'000'000"])
        self.assertEqual(self.source.count("= 4'000'000;"), 1)

    def test_both_call_sites_share_one_helper(self):
        # Definition plus exactly one call per call site: the refusal gate is
        # expressed once so verifier and provider cannot order it differently.
        assert_rows(self, (
            ('self.source.count(HELPER_DEF)', self.assertEqual, lambda: self.source.count(HELPER_DEF), lambda: 1),
            ("self.verify_block.count('readBoundedOwnerIc...", self.assertEqual, lambda: self.verify_block.count('readBoundedOwnerIcon('), lambda: 1),
            ("self.provider_block.count('readBoundedOwner...", self.assertEqual, lambda: self.provider_block.count('readBoundedOwnerIcon('), lambda: 1),
            ("self.source.count('readBoundedOwnerIcon(')", self.assertEqual, lambda: self.source.count('readBoundedOwnerIcon('), lambda: 3),
            ('VERIFIER_NOUN', self.assertIn, lambda: VERIFIER_NOUN, lambda: self.verify_block),
            ('PROVIDER_NOUN', self.assertIn, lambda: PROVIDER_NOUN, lambda: self.provider_block),
            ('PROVIDER_NOUN', self.assertNotIn, lambda: PROVIDER_NOUN, lambda: self.verify_block),
        ))

    def test_no_owner_icon_refusal_is_decided_from_st_size(self):
        assert_rows(self, (
            ("'asset.size() >'", self.assertNotIn, lambda: 'asset.size() >', lambda: self.loader),
            ("'info.size() >'", self.assertNotIn, lambda: 'info.size() >', lambda: self.loader),
            ("'.size() > 4'", self.assertNotIn, lambda: '.size() > 4', lambda: self.loader),
            ("'4'000'000 ||'", self.assertNotIn, lambda: "4'000'000 ||", lambda: self.loader),
        ))

    def test_the_three_judgements_are_separate_messages(self):
        for fragment in (ABSENT_FRAGMENT, UNSAFE_FRAGMENT, OVER_FRAGMENT,
                         UNREADABLE_FRAGMENT):
            self.assertIn(fragment, self.helper)
        reasons = (ABSENT_FRAGMENT, UNSAFE_FRAGMENT, OVER_FRAGMENT)
        self.assertEqual(len(set(reasons)), 3)
        for reason in reasons:
            self.assertEqual(reasons.count(reason), 1)

    def test_absent_does_not_borrow_unsafety_words(self):
        # The defect's user-visible symptom: an absent file called "unsafe".
        assert_rows(self, (
            ("'unsafe'", self.assertNotIn, lambda: 'unsafe', lambda: ABSENT_FRAGMENT),
            ("'non-regular'", self.assertNotIn, lambda: 'non-regular', lambda: ABSENT_FRAGMENT),
            ("'outside'", self.assertNotIn, lambda: 'outside', lambda: ABSENT_FRAGMENT),
            ("'absent'", self.assertNotIn, lambda: 'absent', lambda: UNSAFE_FRAGMENT),
            ("'missing or unsafe'", self.assertNotIn, lambda: 'missing or unsafe', lambda: self.loader),
        ))

    def test_too_large_does_not_borrow_absent_or_unsafe_words(self):
        for reason in (OVER_FRAGMENT,):
            self.assertNotIn("absent", reason)
            self.assertNotIn("unsafe", reason)
            self.assertNotIn("missing", reason)
            self.assertNotIn("unreadable", reason)
            self.assertNotIn("symlink", reason)

    def test_too_large_is_detected_from_the_bytes_read(self):
        self.assertEqual(
            self.helper.count("file.read(kOwnerIconMaxBytes + 1)"), 1)
        self.assertIn("data.size() > kOwnerIconMaxBytes", self.helper)
        read = self.helper.index("file.read(kOwnerIconMaxBytes + 1)")
        bound = self.helper.index("data.size() > kOwnerIconMaxBytes")
        self.assertLess(read, bound)
        # The digest is computed by the caller after the bound, never here,
        # so a truncated prefix can never be hashed and compared.
        self.assertNotIn("QCryptographicHash::hash(", self.helper)

    def test_no_unbounded_read_remains_for_an_on_disk_icon(self):
        # manifest.readAll() is a compile-time Qt resource, not an on-disk file
        # whose metadata could disagree with its content.
        self.assertNotIn("file.readAll()", self.loader)
        self.assertEqual(self.loader.count("manifest.readAll()"), 2)
        self.assertEqual(self.loader.count("file.read(kOwnerIconMaxBytes + 1)"), 1)

    def test_absent_is_checked_before_reading_and_apart_from_safety(self):
        self.assertIn("!asset.exists()", self.helper)
        self.assertIn("asset.isSymLink()", self.helper)
        self.assertIn("asset.isFile()", self.helper)
        absent = self.helper.index("!asset.exists()")
        read = self.helper.index("file.read(kOwnerIconMaxBytes + 1)")
        self.assertLess(absent, read)
        # The old single `if` joined them with `||`; each now returns alone.
        self.assertNotIn("!asset.exists() ||", self.helper)

    def test_no_owner_icon_refusal_folds_size_into_another_reason(self):
        # Both call sites must hand the whole gate to the helper, so neither
        # keeps a local `if` that could re-merge the judgements.
        for block in (self.verify_block, self.provider_block):
            self.assertNotIn("size() > 4'000'000", block)
            self.assertNotIn("size() > kOwnerIconMaxBytes", block)
            self.assertNotIn("missing or unsafe", block)

    def test_passing_bytes_are_handed_back_unchanged(self):
        # Refusal-path fix: the helper returns the bytes exactly as read, and
        # the caller hashes those bytes -- no truncation, padding or re-encode.
        assert_rows(self, (
            ("'*bytes = data;'", self.assertIn, lambda: '*bytes = data;', lambda: self.helper),
            ("'left('", self.assertNotIn, lambda: 'left(', lambda: self.helper),
            ("'.truncate('", self.assertNotIn, lambda: '.truncate(', lambda: self.helper),
            ("'.resize('", self.assertNotIn, lambda: '.resize(', lambda: self.helper),
            ("'QCryptographicHash::hash(\\n'", self.assertIn, lambda: 'QCryptographicHash::hash(\n', lambda: self.verify_block),
            ("'QCryptographicHash::hash(\\n'", self.assertIn, lambda: 'QCryptographicHash::hash(\n', lambda: self.provider_block),
        ))

    def test_unreadable_stays_its_own_reason(self):
        self.assertIn(UNREADABLE_FRAGMENT, self.helper)
        absent = self.helper.index(ABSENT_FRAGMENT)
        unreadable = self.helper.index(UNREADABLE_FRAGMENT)
        over = self.helper.index(OVER_FRAGMENT)
        self.assertLess(absent, unreadable)
        self.assertLess(unreadable, over)

    def test_empty_manifest_is_a_different_reason_than_over_limit(self):
        self.assertIn(EMPTY_MANIFEST, self.provider_block)
        self.assertIn("owner icons manifest is invalid", self.provider_block)
        self.assertNotEqual(EMPTY_MANIFEST, OVER_FRAGMENT)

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
    """One fixture manifest whose entries exercise each refusal reason."""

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
        self.assertNotIn(reason, ("too-large", "unsafe"))

    def test_a_directory_is_unsafe_not_absent(self):
        target = self.root / "icons" / "Calendar.png"
        target.unlink()
        target.mkdir()
        self.assertEqual(bounded_reason(target), "unsafe")

    @unittest.skipIf(os.name == "nt", "POSIX chmod/symlink semantics required")
    def test_symlink_is_refused_as_unsafe(self):
        target = self.root / "icons" / "Browser.png"
        link = self.root / "icons" / "Browser.link.png"
        link.symlink_to(target)
        self.assertEqual(bounded_reason(link), "unsafe")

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
