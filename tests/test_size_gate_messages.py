"""Refusal messages must name the cause the size gate actually found.

The three sites below (SIZE_GATES_20261204 rank 3) refused for the right
reason but reported absence, unsafety or manifest corruption.  These tests
pin three things per site: the old condition still refuses, the message names
the real cause, and the word "unsafe" is only used for a path that is really
a symlink or not a regular file.

The Classic site is pinned as a source contract because this suite does not
build the Qt binary; the branch, its bounds and its sentences are the
contract that the binary executes.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from canopy_features.mint import install_recovery_plan as planner
from canopy_features.settings.shell_pack_selection import BUILTIN_IDS
from canopy_features.shell_packs import switch_transaction as sps

ROOT = Path(__file__).resolve().parents[1]
MAIN_CPP = ROOT / "prototype" / "classic" / "main.cpp"

ONE_MIB = 1024 * 1024


def _refinement_site() -> str:
    """Return the Classic terminal-refinement size gate and its messages."""
    text = MAIN_CPP.read_text(encoding="utf-8")
    start = text.index("const QFileInfo candidate(")
    end = text.index("const QString filePath", start)
    return text[start:end]


class InstallRecoveryPlanMessageTests(unittest.TestCase):
    """canopy_features/mint/install_recovery_plan.py:589."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)

    def _oversized_plan(self) -> Path:
        path = self.base / "plan.json"
        with path.open("wb") as handle:
            handle.seek(planner.MAX_PLAN_BYTES)
            handle.write(b"x")
        return path

    def test_oversized_regular_plan_is_refused_as_too_large(self):
        verdict = planner.verify_plan_file(self._oversized_plan())
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("plan_file_too_large", verdict["reasons"])

    def test_oversized_regular_plan_no_longer_blames_unsafety(self):
        verdict = planner.verify_plan_file(self._oversized_plan())
        self.assertNotIn("unsafe_plan_file", verdict["reasons"])

    def test_oversized_regular_plan_is_still_refused(self):
        # The old condition refused this file; the split must not accept it.
        verdict = planner.verify_plan_file(self._oversized_plan())
        self.assertEqual(verdict["verdict"], "FAIL")

    def test_directory_plan_is_refused_as_unsafe_non_regular_file(self):
        path = self.base / "directory.json"
        path.mkdir()
        verdict = planner.verify_plan_file(path)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertEqual(verdict["reasons"], ["unsafe_plan_file"])
        self.assertFalse(path.is_file())

    def test_plan_at_metadata_limit_is_not_refused_for_size(self):
        path = self.base / "at-limit.json"
        path.write_bytes(b" " * planner.MAX_PLAN_BYTES)
        verdict = planner.verify_plan_file(path)
        self.assertNotIn("plan_file_too_large", verdict["reasons"])
        self.assertNotIn("unsafe_plan_file", verdict["reasons"])
        # Content is not a plan, so the refusal is about parsing, not size.
        self.assertTrue(any(reason.startswith("unreadable_plan:")
                            for reason in verdict["reasons"]))

    def test_symlinked_plan_is_refused_as_unsafe_when_supported(self):
        target = self.base / "target.json"
        target.write_bytes(b"{}")
        link = self.base / "link.json"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("host cannot create symlinks")
        verdict = planner.verify_plan_file(link)
        self.assertEqual(verdict["verdict"], "FAIL")
        # A symlink is refused before the size gate; it is never reported as
        # merely "too large".
        self.assertNotIn("plan_file_too_large", verdict["reasons"])
        self.assertTrue(link.is_symlink())


class BuiltinManifestMessageTests(unittest.TestCase):
    """canopy_features/shell_packs/switch_transaction.py:611."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "pack"
        self.root.mkdir()
        self.pack_id = BUILTIN_IDS[0]
        (self.root / "ui").mkdir()
        self.entrypoint = self.root / "ui" / "Shell.qml"
        self.entrypoint.write_bytes(b"x")
        self._write_manifest()

    def _write_manifest(self, entrypoint="ui/Shell.qml"):
        manifest = {
            "manifest_version": 1,
            "id": self.pack_id,
            "name": "Bounded Test Pack",
            "description": "Synthetic pack for a refusal-message contract",
            "shell_api": 1,
            "kind": "presentation",
            "ui_engine": "qt-qml",
            "entrypoint": entrypoint,
            "capabilities": ["dock"],
            "switch_strategy": "same-session",
            "permissions": [],
        }
        raw = json.dumps(manifest, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
        (self.root / "manifest.json").write_bytes(raw)

    def _reason(self) -> str:
        with self.assertRaises(sps.PackSwitchError) as raised:
            sps._validate_builtin_manifest(self.root, self.pack_id)
        return raised.exception.reason

    def test_oversized_entrypoint_is_refused_as_too_large(self):
        self.entrypoint.write_bytes(b"x" * (ONE_MIB + 1))
        self.assertEqual(self._reason(), sps.FILE_TOO_LARGE)

    def test_oversized_entrypoint_no_longer_blames_the_manifest(self):
        self.entrypoint.write_bytes(b"x" * (ONE_MIB + 1))
        self.assertNotEqual(self._reason(), sps.INVALID_MANIFEST)

    def test_oversized_entrypoint_is_still_refused(self):
        self.entrypoint.write_bytes(b"x" * (ONE_MIB + 1))
        with self.assertRaises(sps.PackSwitchError):
            sps._validate_builtin_manifest(self.root, self.pack_id)

    def test_entrypoint_at_limit_is_still_accepted(self):
        self.entrypoint.write_bytes(b"x" * ONE_MIB)
        document = sps._validate_builtin_manifest(self.root, self.pack_id)
        self.assertEqual(document["entrypoint"], "ui/Shell.qml")

    def test_directory_entrypoint_is_still_an_invalid_manifest(self):
        self.entrypoint.unlink()
        self.entrypoint.mkdir()
        self.assertEqual(self._reason(), sps.INVALID_MANIFEST)

    def test_missing_entrypoint_is_still_an_invalid_manifest(self):
        self.entrypoint.unlink()
        self.assertEqual(self._reason(), sps.INVALID_MANIFEST)


class TerminalRefinementMessageSourceTests(unittest.TestCase):
    """prototype/classic/main.cpp:3448, pinned as a source contract."""

    def setUp(self):
        self.site = _refinement_site()

    def test_old_upper_size_bound_reaches_the_size_sentence(self):
        self.assertIn("candidate.size() > 5'000'000", self.site)
        self.assertIn("PNG is %1 bytes; expected 256-5000000 bytes", self.site)
        self.assertLess(self.site.index("candidate.size() > 5'000'000"),
                        self.site.index("PNG is %1 bytes"))

    def test_old_lower_size_bound_reaches_the_size_sentence(self):
        self.assertIn("candidate.size() < 256", self.site)
        self.assertLess(self.site.index("candidate.size() < 256"),
                        self.site.index("PNG is %1 bytes"))

    def test_size_sentence_names_bytes_and_range_without_unsafe(self):
        sentence = self.site[self.site.index("PNG is %1 bytes"):]
        self.assertIn("bytes", sentence)
        self.assertIn("256-5000000", sentence)
        self.assertNotIn("unsafe", sentence.split(";", 1)[0].lower())
        self.assertNotIn("missing", sentence.split(";", 1)[0].lower())

    def test_unsafe_sentence_is_guarded_by_a_non_regular_check(self):
        self.assertIn('QStringLiteral("unsafe or missing PNG")', self.site)
        self.assertIn("const bool regular = candidate.exists() && "
                      "candidate.isFile() &&", self.site)
        self.assertIn("!candidate.isSymLink();", self.site)
        # The size sentence is the override for a regular file; it is the
        # last assignment before the log line.
        self.assertLess(self.site.index("if (regular) {"),
                        self.site.index("PNG is %1 bytes"))
        self.assertLess(self.site.index("PNG is %1 bytes"),
                        self.site.index("qCritical().noquote()"))

    def test_stable_log_token_and_old_condition_are_preserved(self):
        self.assertIn('"TERMINAL_REFINEMENT_FAIL:"', self.site)
        self.assertIn("!candidate.exists() || !candidate.isFile() ||",
                      self.site)
        self.assertIn("candidate.isSymLink() ||", self.site)


class UnsafeBlameTests(unittest.TestCase):
    """The word 'unsafe' is only true for a link or a non-regular file."""

    def test_unsafe_word_requires_a_non_regular_plan_file(self):
        with tempfile.TemporaryDirectory() as name:
            base = Path(name)
            oversized = base / "plan.json"
            with oversized.open("wb") as handle:
                handle.seek(planner.MAX_PLAN_BYTES)
                handle.write(b"x")
            regular_reasons = planner.verify_plan_file(oversized)["reasons"]
            self.assertFalse(any("unsafe" in reason for reason in regular_reasons))

            directory = base / "directory.json"
            directory.mkdir()
            non_regular_reasons = planner.verify_plan_file(directory)["reasons"]
            self.assertFalse(directory.is_file())
            self.assertTrue(any("unsafe" in reason
                                for reason in non_regular_reasons))

    def test_oversized_manifest_entrypoint_never_says_unsafe(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name) / "pack"
            root.mkdir()
            (root / "ui").mkdir()
            (root / "ui" / "Shell.qml").write_bytes(b"x" * (ONE_MIB + 1))
            manifest = {
                "manifest_version": 1,
                "id": BUILTIN_IDS[0],
                "name": "Bounded Test Pack",
                "description": "Synthetic pack for a refusal-message contract",
                "shell_api": 1,
                "kind": "presentation",
                "ui_engine": "qt-qml",
                "entrypoint": "ui/Shell.qml",
                "capabilities": ["dock"],
                "switch_strategy": "same-session",
                "permissions": [],
            }
            (root / "manifest.json").write_bytes(
                json.dumps(manifest, sort_keys=True,
                           separators=(",", ":")).encode("utf-8"))
            with self.assertRaises(sps.PackSwitchError) as raised:
                sps._validate_builtin_manifest(root, BUILTIN_IDS[0])
            self.assertNotIn("unsafe", raised.exception.reason)

    def test_classic_size_sentence_never_says_unsafe(self):
        site = _refinement_site()
        size_sentence = site[site.index("PNG is %1 bytes"):]
        self.assertNotIn("unsafe", size_sentence.split(";", 1)[0].lower())
        # The only unsafe literal is the fallback for missing/not-file/link.
        self.assertEqual(site.count("unsafe"), 1)


if __name__ == "__main__":
    unittest.main()
