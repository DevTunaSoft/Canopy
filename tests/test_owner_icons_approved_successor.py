"""Provenance gate regressions for the approved-master #778 icon successor."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ARTIFACT = (REPO / "prototype" / "classic" / "assets"
            / "owner_icons_approved_successor_20261129")
MODULE_PATH = ARTIFACT / "generate_approved_successor.py"


def load_successor_module():
    spec = importlib.util.spec_from_file_location(
        "canopy_approved_icon_successor_199", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ApprovedIconSuccessorTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_successor_module()

    def test_committed_bytes_equal_deterministic_rebuild(self):
        manifest, files, gate = self.mod.build()
        committed = json.loads(
            (ARTIFACT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(committed, manifest)
        for relative, blob in files.items():
            self.assertEqual((ARTIFACT / relative).read_bytes(), blob,
                             relative)
        self.assertEqual(gate["rejected_632_digest_equality_count"], 0)
        self.assertEqual(gate["approved_master_sha256s_verified"], 8)

    def test_approved_manifest_and_master_pins_reverify(self):
        approval = (REPO / "prototype" / "classic" / "assets" / "approved"
                    / "manifest.json").read_bytes()
        self.assertEqual(hashlib.sha256(approval).hexdigest(),
                         self.mod.APPROVED_MANIFEST_SHA256)
        manifest, _, _ = self.mod.build()
        for row in manifest["icons"]:
            master = (REPO / "prototype" / "classic" / "assets" / "approved"
                      / row["approved_master_path"]).read_bytes()
            self.assertEqual(hashlib.sha256(master).hexdigest(),
                             row["approved_master_sha256"])
            self.assertEqual((ARTIFACT / row["path"]).read_bytes(), master)

    def test_every_icon_is_a_copy_with_no_632_digest(self):
        manifest, _, _ = self.mod.build()
        self.assertEqual([row["name"] for row in manifest["icons"]],
                         list(self.mod.NAMES))
        for row in manifest["icons"]:
            self.assertEqual(row["transform"],
                             {"kind": "copy", "dx": 0, "dy": 0,
                              "alpha_cleanup": False})
            self.assertEqual(row["sha256"], row["source_sha256"])
            self.assertEqual(row["sha256"], row["approved_master_sha256"])
            self.assertNotIn(row["sha256"], self.mod.REJECTED_632_SHA256S)
            self.assertNotIn(row["derivative_sha256"],
                             self.mod.REJECTED_632_SHA256S)
        preserved = {row["name"] for row in manifest["icons"]
                     if row["preserved_unchanged"]}
        self.assertEqual(preserved, self.mod.PRESERVED_UNCHANGED)

    def test_gate_rejects_632_digest_equality(self):
        manifest, _, _ = self.mod.build()
        rejected = sorted(self.mod.REJECTED_632_SHA256S)
        for field in ("sha256", "source_sha256", "derivative_sha256",
                      "approved_master_sha256"):
            with self.subTest(field=field):
                tampered = copy.deepcopy(manifest)
                tampered["icons"][0][field] = rejected[0]
                with self.assertRaisesRegex(self.mod.DerivativeError,
                                            "#632 digest rejected"):
                    self.mod.provenance_gate(tampered)

    def test_gate_rejects_unauthorized_transform_and_master_pin(self):
        manifest, _, _ = self.mod.build()
        tampered = copy.deepcopy(manifest)
        tampered["icons"][2]["transform"]["dx"] = 1
        with self.assertRaisesRegex(self.mod.DerivativeError,
                                    "unauthorized transform"):
            self.mod.provenance_gate(tampered)
        tampered = copy.deepcopy(manifest)
        tampered["icons"][4]["approved_master_sha256"] = "0" * 64
        with self.assertRaisesRegex(self.mod.DerivativeError,
                                    "approved master SHA pin mismatch"):
            self.mod.provenance_gate(tampered)

    def test_no_runtime_wallpaper_dock_or_qml_wiring(self):
        marker = ARTIFACT.name
        for relative in ("prototype/classic/CMakeLists.txt",
                         "prototype/classic/main.cpp"):
            self.assertNotIn(marker,
                             (REPO / relative).read_text(encoding="utf-8"))
        for qml in (REPO / "prototype" / "classic").rglob("*.qml"):
            self.assertNotIn(marker, qml.read_text(encoding="utf-8"))
        for path in ARTIFACT.rglob("*"):
            if path.is_file():
                lowered = path.name.lower()
                self.assertFalse(any(
                    token in lowered
                    for token in ("wallpaper", "dock", ".qml")))


if __name__ == "__main__":
    unittest.main()
