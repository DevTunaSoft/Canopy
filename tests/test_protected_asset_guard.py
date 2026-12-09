"""Permanent CI regressions for the protected-asset SHA-256 guard.

The negative controls below copy real protected files into a temporary
directory and mutate only those copies; the checked-in assets are never
modified. All assertions are byte-level and deterministic: no Qt, VM, network,
clock or visual-acceptance claim is made.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tools import protected_asset_guard as guard

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
WALLPAPER = (
    "prototype/classic/assets/approved/wallpaper/"
    "Canopy_Classic_Master_Wallpaper_1920x1080.png"
)
OWNER_ICON = "prototype/classic/assets/owner_icons_20261126/icons/Browser.png"
OWNER_DIR = "prototype/classic/assets/owner_icons_20261126/icons"


class ProtectedAssetGuardTests(unittest.TestCase):
    @staticmethod
    def _copy_protected_files(destination: Path) -> None:
        for relative in guard.PROTECTED_FILES:
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)

    def test_live_tree_passes_all_exact_pins(self) -> None:
        result = guard.check(ROOT)
        self.assertEqual(result["status"], "PASS", result["problems"])
        self.assertEqual(result["checked_files"], len(guard.PROTECTED_FILES))
        self.assertEqual(result["problems"], [])
        self.assertTrue(all(row["state"] == "ok" for row in result["files"]))

    def test_pins_cover_wallpaper_eight_masters_and_dock_blobs(self) -> None:
        pins = guard.PROTECTED_FILES
        self.assertEqual(len(pins), 12)
        wallpaper = [p for p in pins if "/wallpaper/" in p or "/wallpapers/" in p]
        self.assertEqual(len(wallpaper), 2)
        self.assertTrue(all(p.endswith("Canopy_Classic_Master_Wallpaper_1920x1080.png")
                            for p in wallpaper))
        self.assertEqual(len({pins[p][0] for p in wallpaper}), 1)
        icons = [p for p in pins if "/owner_icons_20261126/icons/" in p]
        self.assertEqual(len(icons), 8)
        self.assertEqual({Path(p).name for p in icons}, {
            "Browser.png", "Calendar.png", "Files.png", "Mail.png",
            "Music.png", "Photos.png", "Settings.png", "Terminal.png",
        })
        dock = [p for p in pins if p in (
            "prototype/classic/DockTile.qml", "prototype/classic/Theme.qml")]
        self.assertEqual(len(dock), 2)
        for path, (digest, size) in pins.items():
            with self.subTest(path=path):
                self.assertRegex(digest, re.compile(r"^[0-9a-f]{64}$"))
                self.assertIsInstance(size, int)
                self.assertGreater(size, 0)
                self.assertFalse(path.startswith("/"))
                self.assertNotIn("..", Path(path).parts)
        self.assertEqual(guard.PIN_TIP_COMMIT,
                         "3980d279bc8225fb310b28c18b8a50dbb6acfbe0")

    def test_negative_control_mutated_copy_fails_closed(self) -> None:
        before = hashlib.sha256((ROOT / WALLPAPER).read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory(prefix="asset-guard-wrong-") as temp:
            copied = Path(temp)
            self._copy_protected_files(copied)
            target = copied / WALLPAPER
            target.write_bytes(target.read_bytes() + b"\x00")
            result = guard.check(copied)
            self.assertEqual(result["status"], "FAIL")
            self.assertIn("SHA-256 mismatch: " + WALLPAPER, result["problems"])
            row = next(row for row in result["files"] if row["path"] == WALLPAPER)
            self.assertEqual(row["state"], "wrong_sha256")
        after = hashlib.sha256((ROOT / WALLPAPER).read_bytes()).hexdigest()
        self.assertEqual(before, after)

    def test_missing_protected_file_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="asset-guard-missing-") as temp:
            copied = Path(temp)
            self._copy_protected_files(copied)
            (copied / OWNER_ICON).unlink()
            result = guard.check(copied)
            self.assertEqual(result["status"], "FAIL")
            self.assertIn("missing protected file: " + OWNER_ICON,
                          result["problems"])
            row = next(row for row in result["files"] if row["path"] == OWNER_ICON)
            self.assertEqual(row["state"], "missing")

    def test_extra_protected_directory_file_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="asset-guard-extra-") as temp:
            copied = Path(temp)
            self._copy_protected_files(copied)
            extra = copied / OWNER_DIR / "Substitute.png"
            extra.write_bytes(b"unapproved substitute")
            result = guard.check(copied)
            self.assertEqual(result["status"], "FAIL")
            self.assertIn(
                "unexpected protected-directory member: %s/Substitute.png"
                % OWNER_DIR,
                result["problems"],
            )

    def test_symlinked_protected_file_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="asset-guard-symlink-") as temp:
            copied = Path(temp)
            self._copy_protected_files(copied)
            target = copied / OWNER_ICON
            original = target.read_bytes()
            target.unlink()
            outside = Path(temp) / "outside.png"
            outside.write_bytes(original)
            try:
                target.symlink_to(outside)
            except (OSError, NotImplementedError) as exc:
                self.skipTest("symlinks unavailable on this host: %s" % type(exc).__name__)
            result = guard.check(copied)
            self.assertEqual(result["status"], "FAIL")
            self.assertIn("symlinked protected file: " + OWNER_ICON,
                          result["problems"])

    def test_cli_verify_and_selftest(self) -> None:
        for arguments, marker in (
            (["verify", "--root", str(ROOT)], "PROTECTED ASSET GUARD PASS"),
            (["selftest"], "SELFTEST PASS"),
        ):
            with self.subTest(command=arguments[0]):
                result = run_required(
                    [sys.executable, "tools/protected_asset_guard.py", *arguments],
                    120, cwd=ROOT,
                    label="python tools/protected_asset_guard.py " + arguments[0],
                    )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(marker, result.stdout)


if __name__ == "__main__":
    unittest.main()
