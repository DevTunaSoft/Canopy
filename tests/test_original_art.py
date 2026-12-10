"""Security and source-contract regression tests for original vector artwork."""
import tempfile
import unittest
from pathlib import Path

from tools.check_art_asset import verify_artwork

ART = (Path(__file__).resolve().parents[1] /
       "prototype/classic/assets/wallpapers/blue-current.svg")


class OriginalArtworkTests(unittest.TestCase):
    def setUp(self):
        self.source = ART.read_text(encoding="utf-8")

    def check_rejection(self, source: str, error: str):
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / "fixture.svg"
            candidate.write_text(source, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, error):
                verify_artwork(candidate)

    def test_original_artwork_is_self_contained(self):
        verify_artwork(ART)

    # One row per former method: the label it reported under, the single
    # substitution that breaks the artwork, and the message the refusal must
    # carry.  Every row asserts the same rule -- a tampered document is refused
    # by name -- so they run as one table.
    REJECTION_ROWS = (
        ("test_refuses_external_resources",
         '<rect width="1920"',
         '<rect href="https://evil.invalid/x" width="1920"',
         "Forbidden SVG attribute"),
        ("test_refuses_script_elements",
         "</svg>", "<script>alert('x')</script></svg>",
         "Forbidden SVG element"),
        ("test_refuses_doctype",
         "<svg ",
         '<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///tmp/x">]><svg ',
         "External entities"),
        ("test_refuses_missing_gradient",
         "url(#sky)", "url(#missing)",
         "Gradient references"),
        ("test_refuses_wrong_aspect_ratio",
         'viewBox="0 0 1920 1080"', 'viewBox="0 0 1920 1200"',
         "1920x1080"),
        ("test_refuses_unsupported_filters",
         "</svg>", '<filter id="evil"/></svg>',
         "Forbidden SVG element"),
    )

    def test_each_tampered_document_is_refused_by_name(self):
        for label, needle, replacement, error in self.REJECTION_ROWS:
            with self.subTest(label):
                self.check_rejection(
                    self.source.replace(needle, replacement, 1), error)


if __name__ == "__main__":
    unittest.main()
