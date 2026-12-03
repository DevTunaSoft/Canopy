"""The unreadable-read error and the 2 MiB read bound for PSS evidence.

ADR-0001 (#200) folds in two behaviours: an ``EACCES`` (or any other
non-vanished ``OSError``) must surface as the module's own
``UnreadablePssError`` instead of escaping as a raw builtin, and the binary
read is bounded at ``MAX_PSS_BYTES`` so oversized evidence is refused as
``MalformedPssError`` rather than read whole.

Before the change the first case was a real fail-open gap: ``read_pss_kib``
caught only ``FileNotFoundError``/``NotADirectoryError``/``ProcessLookupError``,
so ``PermissionError`` escaped as a builtin that no caller's
``except PssError`` clause could catch.

The vanished-process case is deliberately untouched and stays
``ProcessDisappearedError``.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from canopy_features.performance import pss_samples as pss

ROLLUP = "Rss: 1652 kB\nPss: 900 kB\nPss_Dirty: 100 kB\n"


class UnreadablePssTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.proc = Path(self.tmp.name)
        self.pid_dir = self.proc / "4242"
        self.pid_dir.mkdir()
        self.file = self.pid_dir / "smaps_rollup"
        self.file.write_text(ROLLUP, encoding="utf-8")

    def test_permission_error_becomes_unreadable_pss_error(self):
        # A real EACCES cannot be posed portably (Windows ignores chmod and this
        # host is not root), so raise it from the one I/O call the module makes.
        denied = PermissionError(13, "Permission denied")
        with patch.object(Path, "open", side_effect=denied):
            with self.assertRaises(pss.UnreadablePssError) as caught:
                pss.read_pss_kib(4242, proc_root=self.proc)
        self.assertIs(caught.exception.__cause__, denied)
        # The old behaviour: the raw builtin escaped and __cause__ was None.
        self.assertNotIsInstance(caught.exception, PermissionError)
        self.assertIsInstance(caught.exception, pss.PssError)

    def test_unreadable_entry_fails_closed_without_a_mock(self):
        # A directory where the rollup file should be is a real, non-vanished
        # OS read failure on every platform (EACCES on Windows, EISDIR on
        # Linux), so it maps through the same OSError branch with no fake.
        self.file.unlink()
        self.file.mkdir()
        with self.assertRaises(pss.UnreadablePssError) as caught:
            pss.read_pss_kib(4242, proc_root=self.proc)
        cause = caught.exception.__cause__
        self.assertIsInstance(cause, OSError)
        self.assertNotIsInstance(
            cause, (FileNotFoundError, NotADirectoryError, ProcessLookupError)
        )

    def _write_sized(self, size):
        """Write a rollup of exactly *size* bytes whose Pss line is valid."""
        tail = b"\nPss: 7 kB\n"
        self.file.write_bytes(b"#" * (size - len(tail)) + tail)
        self.assertEqual(self.file.stat().st_size, size)

    def test_oversize_rollup_is_malformed_not_read_whole(self):
        self.assertEqual(pss.MAX_PSS_BYTES, 2 * 1024 * 1024)
        self._write_sized(pss.MAX_PSS_BYTES + 1)
        # The payload is otherwise valid, so only the bound can refuse it.
        with self.assertRaises(pss.MalformedPssError):
            pss.read_pss_kib(4242, proc_root=self.proc)

    def test_rollup_of_exactly_the_cap_still_parses(self):
        self._write_sized(pss.MAX_PSS_BYTES)
        self.assertEqual(pss.read_pss_kib(4242, proc_root=self.proc), 7)


if __name__ == "__main__":
    unittest.main()
