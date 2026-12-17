"""REPO-05: historical owner-directive text must not claim live authority.

``docs/MASTER_OWNER_DIRECTIVE.md`` carries a top-of-file
``SUPERSEDED_POINT_IN_TIME`` banner, but the REQ-REPO-05 audit found residual
active-language lines inside the historical body: a self-declaration as the
single governing directive, a stale ``Review PR #722`` goal, a stale
production-base selection claim, and a stale ``Begin immediately`` goal.

This module pins those exact audit needles. Each one must either be marked
``SUPERSEDED_POINT_IN_TIME`` on the same line or point at the canonical
authority ``CANOPY_HERMES_AUTHORITY.md``. The doc is read as bytes so a
checkout with a different EOL policy cannot change the contract.
"""
from __future__ import annotations

import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DOC = ROOT / "docs" / "MASTER_OWNER_DIRECTIVE.md"
AUTHORITY = ROOT / "CANOPY_HERMES_AUTHORITY.md"
MARK = "SUPERSEDED_POINT_IN_TIME"
CANONICAL = "CANOPY_HERMES_AUTHORITY.md"

# (exact phrase from the audit, audit line number) -> must carry a cue.
STALE_ACTIVE_LINES = (
    ("This is the single governing owner directive.", 7),
    ("Review PR #722 before integration.", 7),
    ("Fedora Kinoite as leading production candidate/early acceptance lane", 19),
    ("Review PR #722, integrate into new integration branch", 43),
    ("Begin immediately: finish current work", 46),
)


def text_of(path: Path) -> str:
    """Decode a tracked doc independent of checkout EOL conversion."""
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


class HistoricalDirectiveConsistency(unittest.TestCase):
    """The superseded doc must defer to the canonical authority everywhere."""

    def test_top_banner_marks_the_document_superseded_and_points_at_authority(self):
        head = text_of(DOC).split("\n")[:4]
        self.assertTrue(any(MARK in line and CANONICAL in line for line in head),
                        "line 1 must mark the directive superseded and name the canonical authority")

    def test_residual_active_language_lines_carry_a_supersession_cue(self):
        lines = text_of(DOC).split("\n")
        for needle, audit_line in STALE_ACTIVE_LINES:
            with self.subTest(needle=needle, audit_line=audit_line):
                hits = [line for line in lines if needle in line]
                self.assertEqual(len(hits), 1, "audit needle from line %d must appear exactly once" % audit_line)
                line = hits[0]
                self.assertTrue(MARK in line or CANONICAL in line,
                                "line %d (%r) still reads as active authority; mark it %s or point at %s"
                                % (audit_line, needle, MARK, CANONICAL))

    def test_canonical_authority_target_resolves(self):
        self.assertTrue(AUTHORITY.is_file(), "the canonical authority link target is missing")
        self.assertIn("single repository-backed operational authority", text_of(AUTHORITY))
