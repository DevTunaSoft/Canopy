"""The ``MAX_PATH_CHARS`` bound on XDG user paths.

ADR-0001 (#184) folds in one behaviour from the divergent draft: every
path-shaped input this module accepts is refused, not truncated, once its text
exceeds ``MAX_PATH_CHARS``. The two tests here pin the boundary from both
sides across all three entry points that share ``_path_text``:
``validate``, ``base_dir`` (an oversized ``XDG_*_HOME``) and ``target``.

Refusal, not truncation, is the contract: a truncated path names a different
target than the caller asked for, so no truncated value may come back.
"""
import os
from pathlib import Path
import tempfile
import unittest

from canopy_features.installer import xdg_user_paths as xp


class MaxPathCharsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.empty_env = {}

    def _exact_length(self, length, *, prefix):
        """A path-shaped string of exactly *length* chars under *prefix*."""
        filler = "a" * (length - len(prefix) - 1)
        return prefix + os.sep + filler

    def test_path_of_exactly_max_path_chars_is_accepted(self):
        self.assertEqual(xp.MAX_PATH_CHARS, 4096)

        # validate(): an absolute target whose text is exactly at the bound.
        target = self._exact_length(xp.MAX_PATH_CHARS, prefix=str(self.home))
        self.assertEqual(len(target), xp.MAX_PATH_CHARS)
        self.assertEqual(
            xp.validate(target, home=self.home, env=self.empty_env),
            Path(os.path.normpath(target)),
        )

        # base_dir(): an XDG_DATA_HOME whose text is exactly at the bound.
        self.assertEqual(
            xp.base_dir("data", home=self.home,
                        env={"XDG_DATA_HOME": target}),
            Path(os.path.normpath(target)),
        )

        # target(): a relative subpath sized so the joined absolute candidate
        # lands exactly on the bound, so the whole chain is accepted.
        base = xp.base_dir("data", home=self.home, env=self.empty_env)
        relative = "a" * (xp.MAX_PATH_CHARS - len(str(base)) - 1)
        built = xp.target("data", relative, home=self.home, env=self.empty_env)
        self.assertEqual(len(str(built)), xp.MAX_PATH_CHARS)
        self.assertTrue(str(built).startswith(str(base)))

    def test_path_past_max_path_chars_is_refused_not_truncated(self):
        too_long = self._exact_length(
            xp.MAX_PATH_CHARS + 1, prefix=str(self.home)
        )
        self.assertEqual(len(too_long), xp.MAX_PATH_CHARS + 1)
        cases = {
            "validate": lambda: xp.validate(
                too_long, home=self.home, env=self.empty_env),
            "base_dir": lambda: xp.base_dir(
                "data", home=self.home, env={"XDG_DATA_HOME": too_long}),
            "target": lambda: xp.target(
                "data", "a" * (xp.MAX_PATH_CHARS + 1),
                home=self.home, env=self.empty_env),
        }
        for name, call in cases.items():
            with self.subTest(entry_point=name):
                with self.assertRaises(xp.UnsafeXdgPath) as caught:
                    call()
                # Refused as a length violation, and nothing came back that
                # could be used as a truncated stand-in for the real path.
                self.assertIn("path too long", str(caught.exception))
                self.assertIsNone(caught.exception.__cause__)


if __name__ == "__main__":
    unittest.main()
