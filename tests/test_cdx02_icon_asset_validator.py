"""Honest RED/GREEN tests for the T-CDX02 icon asset validator.

Every negative control mutates an in-memory synthetic fixture; no approved
master, manifest, SVG or QML is written. Pins used by the synthetic fixture are
derived from that fixture's own bytes so each mutation isolates one property.
The final test exercises the real committed blobs at the audited head.
"""
from __future__ import annotations

import importlib.util
import json
import struct
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_bounded
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_bounded

ROOT = Path(__file__).resolve().parents[1]
TOOL_PATH = ROOT / "tools" / "cdx02_icon_asset_validator.py"
SPEC = importlib.util.spec_from_file_location("cdx02_icon_asset_validator", TOOL_PATH)
validator = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = validator
SPEC.loader.exec_module(validator)

ROLES = tuple(validator.MASTERS)
SIGNATURE = validator.PNG_SIGNATURE


def png(width: int, height: int, marker: bytes) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (SIGNATURE + struct.pack(">I", 13) + b"IHDR" + header + b"\0\0\0\0"
            + marker + b"IEND\0\0\0\0")


def svg(width: int, height: int, marker: bytes) -> bytes:
    return (b'<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
            b'viewBox="0 0 %d %d">%s</svg>\n' % (width, height, width, height, marker))


def dumps(value: dict) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def fixture() -> tuple[dict[str, bytes], object]:
    """Build deterministic synthetic blobs and matching pins, entirely in memory."""
    blobs: dict[str, bytes] = {}
    masters = {}
    rejected = {}
    successor_rows = []
    approved_rows = []
    for role in ROLES:
        filename, _, width, height, rejected_sha = validator.MASTERS[role]
        raw = png(width, height, role.encode("ascii"))
        digest = validator.sha256(raw)
        blobs[validator.MASTER_DIR + filename] = raw
        blobs[validator.SUCCESSOR + "icons/" + role + ".png"] = png(
            width, height, role.encode("ascii"))
        preview_raw = png(1254, 1254, ("rejected-" + role).encode("ascii"))
        blobs[validator.PREVIEW + "icons/" + role + ".png"] = preview_raw
        masters[role] = (digest, width, height)
        rejected[role] = validator.sha256(preview_raw)
        approved_rows.append({"name": role, "path": "icons/" + filename, "sha256": digest})
        successor_rows.append({
            "name": role,
            "path": "icons/" + role + ".png",
            "sha256": digest,
            "derivative_sha256": digest,
            "source_sha256": digest,
            "approved_master_path": "icons/" + filename,
            "approved_master_sha256": digest,
            "transform": {"kind": "copy", "dx": 0, "dy": 0, "alpha_cleanup": False},
            "width": width,
            "height": height,
            "preserved_unchanged": False,
        })
    blobs["__tree__"] = tuple(sorted(validator.MASTER_DIR + validator.MASTERS[r][0]
                                     for r in ROLES))

    wallpaper_a = b"A" * 4096
    wallpaper_b = b"A" * 4096
    preview_wallpaper = b"W" * 256
    dock_tile = b"// synthetic frozen QML fixture\n"
    preview_manifest = b"synthetic preview manifest\n"
    for path, raw in ((validator.WALLPAPER_A, wallpaper_a),
                      (validator.WALLPAPER_B, wallpaper_b),
                      (validator.WALLPAPER_PREVIEW, preview_wallpaper),
                      (validator.DOCK_TILE, dock_tile),
                      (validator.PREVIEW_MANIFEST, preview_manifest)):
        blobs[path] = raw

    svg_expected = {}
    for path in validator.SVG_ROOTS:
        width, height = (128, 108) if path.endswith("folder-blue.svg") else (128, 128)
        raw = svg(width, height, Path(path).stem.encode("ascii"))
        blobs[path] = raw
        svg_expected[path] = (width, height)

    approved_manifest = {"schema_version": 1, "icons": approved_rows,
                         "wallpaper": {"sha256": validator.sha256(preview_wallpaper)}}
    successor_manifest = {
        "schema_version": 1,
        "icons": successor_rows,
        "provenance": {
            "approval_manifest_sha256": validator.sha256(dumps(approved_manifest)),
            "rejected_632_sha256": sorted(rejected.values()),
            "owner_visual_acceptance": validator.VISUAL_PENDING,
        },
    }
    blobs[validator.APPROVED_MANIFEST] = dumps(approved_manifest)
    blobs[validator.SUCCESSOR_MANIFEST] = dumps(successor_manifest)

    pins = validator.Pins(
        head=validator.AUDITED_HEAD,
        masters=masters,
        rejected=rejected,
        approved_manifest_sha=validator.sha256(blobs[validator.APPROVED_MANIFEST]),
        successor_manifest_sha=validator.sha256(blobs[validator.SUCCESSOR_MANIFEST]),
        preview_manifest_sha=validator.sha256(preview_manifest),
        wallpaper_sha=validator.sha256(wallpaper_a),
        wallpaper_bytes=len(wallpaper_a),
        wallpaper_preview_sha=validator.sha256(preview_wallpaper),
        dock_tile_sha=validator.sha256(dock_tile),
        svg=svg_expected,
        required_roles=validator.REQUIRED_ROLES,
        order=ROLES,
    )
    return blobs, pins


def mutated(blobs: dict[str, bytes], path: str, raw: bytes) -> dict[str, bytes]:
    result = dict(blobs)
    result[path] = raw
    return result


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    """Run git under the shared tree-wide bound; never an unbounded child."""
    result = run_bounded(["git", "-C", str(repo), *args], timeout=60,
                         label="git " + " ".join(args))
    if check and result.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), result.stderr))
    return result


def commit(repo: Path, message: str) -> None:
    git(repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-q", "-m", message)


def shallow_history(tmp: Path) -> tuple[Path, str, Any]:
    """Two-commit synthetic history, cloned at depth 1 with the base commit absent."""
    blobs, pins = fixture()
    source = tmp / "source"
    source.mkdir()
    for path, raw in blobs.items():
        if path == "__tree__":
            continue
        target = source / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    git(source, "init", "-q")
    git(source, "add", "-A")
    commit(source, "audited assets")
    audited = git(source, "rev-parse", "HEAD").stdout.strip()
    (source / "carrier.txt").write_text("carrier only\n", encoding="utf-8")
    git(source, "add", "-A")
    commit(source, "carrier commit")
    clone = tmp / "clone"
    source_uri = "file://" + str(source).replace("\\", "/")
    git(tmp, "clone", "-q", "--depth", "1", "--no-local", source_uri, str(clone))
    return clone, audited, replace(pins, head=audited)


def first_failure(report: dict) -> str | None:
    return report["first_failure"]


class Cdx02IconValidatorTests(unittest.TestCase):
    def assert_red(self, report: dict, expected_code: str) -> None:
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(first_failure(report), expected_code)
        failing = [item["code"] for item in report["checks"]
                   if item["status"] == "FAIL"]
        self.assertIn(expected_code, failing)

    def test_synthetic_fixture_is_green(self):
        blobs, pins = fixture()
        report = validator.check(blobs, pins)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["counts"]["fail"], 0)

    def test_master_byte_mutant_is_red(self):
        blobs, pins = fixture()
        path = validator.MASTER_DIR + validator.MASTERS["Browser"][0]
        bad = mutated(blobs, path, blobs[path] + b"tamper")
        self.assert_red(validator.check(bad, pins), "MASTER_BROWSER_SHA")

    def test_ihdr_dimension_probe_detects_height_change(self):
        blobs, pins = fixture()
        path = validator.MASTER_DIR + validator.MASTERS["Browser"][0]
        raw = bytearray(blobs[path])
        struct.pack_into(">I", raw, 20, 335)
        self.assertEqual(validator.png_dimensions(bytes(raw)), (345, 335))
        # The whole-file SHA guard fires first; the dimension probe is a separate
        # independently proven property, not a masked check.
        self.assert_red(validator.check(mutated(blobs, path, bytes(raw)), pins),
                        "MASTER_BROWSER_SHA")

    def test_manifest_declared_sha_mutant_is_red(self):
        blobs, pins = fixture()
        doc = json.loads(blobs[validator.APPROVED_MANIFEST])
        doc["icons"][0]["sha256"] = "0" * 64
        bad = mutated(blobs, validator.APPROVED_MANIFEST, dumps(doc))
        self.assert_red(validator.check(bad, pins), "MANIFEST_DECLARED_SHA")

    def test_manifest_bytes_mutant_is_red(self):
        blobs, pins = fixture()
        bad = mutated(blobs, validator.APPROVED_MANIFEST,
                      blobs[validator.APPROVED_MANIFEST] + b"\n")
        self.assert_red(validator.check(bad, pins), "APPROVED_MANIFEST_DIGEST")

    def test_extra_master_mutant_is_red(self):
        blobs, pins = fixture()
        bad = dict(blobs)
        bad["__tree__"] = tuple(bad["__tree__"]) + (
            validator.MASTER_DIR + "Substitute_Option_1.png",)
        self.assert_red(validator.check(bad, pins), "MASTER_SET")

    def test_successor_byte_mutant_is_red(self):
        blobs, pins = fixture()
        path = validator.SUCCESSOR + "icons/Browser.png"
        bad = mutated(blobs, path, blobs[path] + b"promoted-copy-tamper")
        self.assert_red(validator.check(bad, pins), "SUCCESSOR_BROWSER_BYTE")

    def test_successor_manifest_row_mutant_is_red(self):
        blobs, pins = fixture()
        doc = json.loads(blobs[validator.SUCCESSOR_MANIFEST])
        doc["icons"][0]["source_sha256"] = "1" * 64
        bad = mutated(blobs, validator.SUCCESSOR_MANIFEST, dumps(doc))
        self.assert_red(validator.check(bad, pins), "SUCCESSOR_MANIFEST_ROW")

    def test_preview_pack_byte_mutant_is_red(self):
        blobs, pins = fixture()
        path = validator.PREVIEW + "icons/Browser.png"
        bad = mutated(blobs, path, blobs[path] + b"reencode")
        self.assert_red(validator.check(bad, pins), "PREVIEW_BROWSER_PRESERVED")

    def test_promoted_rejected_digest_is_red(self):
        blobs, pins = fixture()
        rejected = dict(pins.rejected)
        rejected["Browser"] = pins.masters["Browser"][0]  # forbidden overlap
        doc = json.loads(blobs[validator.SUCCESSOR_MANIFEST])
        doc["provenance"]["rejected_632_sha256"] = sorted(rejected.values())
        raw = dumps(doc)
        bad_pins = replace(pins, rejected=rejected,
                           successor_manifest_sha=validator.sha256(raw))
        bad = mutated(blobs, validator.SUCCESSOR_MANIFEST, raw)
        bad = mutated(bad, validator.PREVIEW + "icons/Browser.png",
                      blobs[validator.MASTER_DIR + validator.MASTERS["Browser"][0]])
        self.assert_red(validator.check(bad, bad_pins), "REJECTED_NOT_PROMOTED")

    def test_wallpaper_copy_mutant_is_red(self):
        blobs, pins = fixture()
        bad = mutated(blobs, validator.WALLPAPER_B, blobs[validator.WALLPAPER_B] + b"x")
        self.assert_red(validator.check(bad, pins), "WALLPAPER_TWO_PATHS")

    def test_dock_tile_mutant_is_red(self):
        blobs, pins = fixture()
        bad = mutated(blobs, validator.DOCK_TILE,
                      blobs[validator.DOCK_TILE] + b"// geometry change\n")
        self.assert_red(validator.check(bad, pins), "DOCK_TILE_FROZEN")

    def test_svg_root_mutant_is_red(self):
        blobs, pins = fixture()
        path = validator.ASSETS + "ui/folder-blue.svg"
        bad = mutated(blobs, path, svg(128, 128, b"folder-blue"))
        self.assert_red(validator.check(bad, pins), "SVG_ROOTS_FOLDER_BLUE")

    def test_head_mismatch_is_red(self):
        blobs, pins = fixture()
        self.assert_red(validator.check(blobs, pins, head="f" * 40), "HEAD_EXACT")

    def test_visual_label_downgrade_is_red(self):
        blobs, pins = fixture()
        doc = json.loads(blobs[validator.SUCCESSOR_MANIFEST])
        doc["provenance"]["owner_visual_acceptance"] = "VISUAL_ACCEPTED"
        raw = dumps(doc)
        bad_pins = replace(pins, successor_manifest_sha=validator.sha256(raw))
        self.assert_red(validator.check(mutated(blobs, validator.SUCCESSOR_MANIFEST, raw),
                                        bad_pins), "SUCCESSOR_VISUAL_LABEL")

    def test_depth1_clone_without_audited_commit_loads_committed_blobs(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            clone, audited, pins = shallow_history(Path(tmp))
            self.assertEqual(git(clone, "rev-parse", "--is-shallow-repository").stdout.strip(),
                             "true")
            self.assertNotEqual(
                git(clone, "cat-file", "-e", audited + "^{commit}", check=False).returncode, 0)
            blobs = validator.load_head(clone, audited)
            self.assertEqual(blobs["__source__"], validator.BLOB_SOURCE_HEAD)
            report = validator.check(blobs, pins, head=audited)
            self.assertEqual(report["status"], "PASS", report["first_failure"])
            self.assertEqual(report["counts"]["fail"], 0)
            self.assertEqual(report["blob_source"], validator.BLOB_SOURCE_HEAD)

    def test_depth1_clone_stays_fail_closed_on_dirty_and_committed_tamper(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            clone, audited, pins = shallow_history(Path(tmp))
            path = clone / (validator.MASTER_DIR + validator.MASTERS["Browser"][0])
            path.write_bytes(path.read_bytes() + b"worktree-only-tamper")
            clean = validator.check(validator.load_head(clone, audited), pins, head=audited)
            self.assertEqual(clean["status"], "PASS", clean["first_failure"])
            git(clone, "add", "-A")
            commit(clone, "committed tamper")
            bad = validator.check(validator.load_head(clone, audited), pins, head=audited)
            self.assert_red(bad, "MASTER_BROWSER_SHA")

    def test_real_audited_head_is_green_with_explicit_shortfall(self):
        blobs = validator.load_head(ROOT, validator.AUDITED_HEAD)
        report = validator.check(blobs)
        self.assertEqual(report["status"], "PASS", report["first_failure"])
        self.assertIn(report["blob_source"],
                      (validator.BLOB_SOURCE_EXACT, validator.BLOB_SOURCE_HEAD))
        self.assertEqual(blobs["__source__"], report["blob_source"])
        self.assertEqual(report["counts"]["checks"], 56)
        self.assertEqual(report["counts"]["fail"], 0)
        self.assertEqual(report["counts"]["approved_roles"], 8)
        self.assertEqual(report["counts"]["required_roles"], 32)
        self.assertEqual(report["counts"]["missing_roles"], 24)
        self.assertTrue(any("ROLE_COVERAGE_SHORTFALL" in item
                            and "24 missing" in item for item in report["advisories"]))
        self.assertEqual(report["visual_status"], validator.VISUAL_PENDING)
        self.assertTrue(any("FINAL_VISUAL_ACCEPTANCE" in item
                            for item in report["advisories"]))


if __name__ == "__main__":
    unittest.main()
