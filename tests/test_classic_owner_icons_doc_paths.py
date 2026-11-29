"""Regression: owner-icon capture links in docs must be committed and SHA-true.

The historical doc pointed at scratch ``.../final/owner-icons-WxH.png`` files
that are absent on the host and absent from the git tree, so the byte checks
could not be replayed. This test pins the replacement links to the committed
capture evidence published with PR #781.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "CLASSIC_OWNER_ICONS_OPTIN.md"
EVIDENCE_PREFIX = "docs/owner_icons_corrected_20261129/"
DOC_PATH = re.compile(r"`(" + re.escape(EVIDENCE_PREFIX) + r"[^`]+\.png)`")
SHA256 = re.compile(r"\b[0-9a-f]{64}\b")
EXPECTED_SIZES = {"1920x1080", "1200x750", "760x500"}


def doc_rows(text: str) -> list[tuple[str, list[str], list[str]]]:
    """Return (size, paths, digests) for each evidence row of the doc table."""
    rows = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or EVIDENCE_PREFIX not in stripped:
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        paths = [match.group(1) for cell in cells for match in DOC_PATH.finditer(cell)]
        digests = [match.group(0) for cell in cells for match in SHA256.finditer(cell)]
        rows.append((cells[0], paths, digests))
    return rows


def blob_bytes(relative: str) -> bytes | None:
    """Read exact committed blob bytes at HEAD (no autocrlf conversion)."""
    process = subprocess.run(
        ["git", "show", f"HEAD:{relative}"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if process.returncode != 0:
        return None
    return process.stdout


def verify_rows(rows, root: Path) -> list[str]:
    """Fail closed on missing files, stale digests or scratch/absolute links."""
    errors: list[str] = []
    if len(rows) != len(EXPECTED_SIZES):
        errors.append(f"expected {len(EXPECTED_SIZES)} evidence rows, found {len(rows)}")
    sizes = [size for size, _, _ in rows]
    if set(sizes) != EXPECTED_SIZES or len(sizes) != len(set(sizes)):
        errors.append(f"evidence sizes are not exactly {sorted(EXPECTED_SIZES)}: {sizes}")
    all_digests: list[str] = []
    for size, paths, digests in rows:
        if len(paths) != 2 or len(digests) != 2:
            errors.append(f"{size}: expected a screenshot and a crop with two SHA-256 values")
            continue
        for relative, digest in zip(paths, digests):
            if relative.startswith(("/", "C:", "c:")) or ".." in Path(relative).parts:
                errors.append(f"{size}: path is absolute or escapes the repo: {relative}")
                continue
            expected_dir = "screenshots" if "/screenshots/" in relative else "dock_crops"
            if f"/{expected_dir}/" not in relative or not relative.endswith(".png"):
                errors.append(f"{size}: unexpected capture path: {relative}")
            path = root / relative
            if not path.is_file():
                errors.append(f"{size}: missing committed capture: {relative}")
                continue
            file_digest = hashlib.sha256(path.read_bytes()).hexdigest()
            committed = blob_bytes(relative)
            if committed is None:
                errors.append(f"{size}: no git blob at HEAD for {relative}")
                continue
            blob_digest = hashlib.sha256(committed).hexdigest()
            if committed != path.read_bytes():
                errors.append(f"{size}: worktree bytes differ from git blob: {relative}")
            if file_digest != digest or blob_digest != digest:
                errors.append(f"{size}: SHA-256 mismatch for {relative}")
            all_digests.append(digest)
    if len(all_digests) != 2 * len(EXPECTED_SIZES) or len(set(all_digests)) != len(all_digests):
        errors.append("expected six distinct capture digests")
    return errors


class ClassicOwnerIconsDocPathsTest(unittest.TestCase):
    def test_committed_capture_rows_are_complete(self):
        rows = doc_rows(DOC.read_text(encoding="utf-8"))
        self.assertEqual({size for size, _, _ in rows}, EXPECTED_SIZES)

    def test_every_documented_sha_matches_committed_blob_bytes(self):
        rows = doc_rows(DOC.read_text(encoding="utf-8"))
        self.assertEqual(verify_rows(rows, ROOT), [])

    def test_regression_detects_stale_digest_and_missing_path(self):
        good = doc_rows(DOC.read_text(encoding="utf-8"))
        self.assertEqual(verify_rows(good, ROOT), [])  # not vacuous

        stale = [(size, paths, ["0" * 64] + digests[1:]) for size, paths, digests in good]
        self.assertTrue(any("SHA-256 mismatch" in error for error in verify_rows(stale, ROOT)))

        missing = [
            (size, ["docs/owner_icons_corrected_20261129/screenshots/absent.png"] + paths[1:], digests)
            for size, paths, digests in good
        ]
        self.assertTrue(any("missing committed capture" in error for error in verify_rows(missing, ROOT)))


if __name__ == "__main__":
    unittest.main()
