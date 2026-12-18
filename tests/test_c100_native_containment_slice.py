"""Source-contract tests for the CUP-01 Plasma/Containment vertical slice.

SYNTHETIC: these tests read the two new templates and stage them into a
temporary directory. No Qt, X11, shell process, install, VM, build, native
session or visual claim is made here. The working panel-launcher applet and
its measured CI shard are untouched: this is an additive second package.

The Redmond (Modern) slice is folded into these same methods: it mirrors the
Classic slice with inert NOT_RUN consumer tokens for ui/Main.qml and shares the
suite-budget footprint (zero net new statement lines).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools" / "native"; MODERN = ROOT / "tools" / "shell_packs" / "modern"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import build_baseline as bb  # noqa: E402
import containment_slice as cs; import importlib.util; _ms = importlib.util.spec_from_file_location("modern_containment_slice", MODERN / "containment_slice.py"); mcs = importlib.util.module_from_spec(_ms); _ms.loader.exec_module(mcs)  # noqa: E402

from tests.source_scan_support import _unbalanced_quote_lines
from tests.subtest_tables_support import forbid_each, require_each

TEMPLATE_DIR = TOOLS / "templates"
BASE = "e6ff12b795836a126257467c4dba42cb03f647dd"; COMMIT = "6d378f1b3cd47fbb6f3b29bb75f95614ed163965"
ADR = ROOT / "docs" / "decisions" / "ADR-0010-native-containment-vertical-slice.md"


def _stage(temporary: Path) -> Path:
    return cs.stage_containment_package(
        TOOLS, temporary,
        version="0.1.0-dev-containment-slice",
        source_sha=BASE,
        tree_sha="1" * 40,
    )


class ContainmentTemplateTests(unittest.TestCase):
    def test_metadata_declares_plasma_containment_not_an_applet(self):
        text = (TEMPLATE_DIR / "containment-metadata.json.template").read_text(encoding="utf-8") + (MODERN / "containment-metadata.json.template").read_text(encoding="utf-8")
        require_each(self, text, (
            '"KPackageStructure": "Plasma/Containment"',
            '"X-Plasma-ContainmentType": "Desktop"',
            '"X-Canopy-Role": "DESKTOP_CONTAINMENT_VERTICAL_SLICE"',
            '"X-Canopy-Consumer-Contracts": "WALLPAPER_HOST;APPLET_HOST;LAUNCHER;NOTIFICATION_CONSUMER"',
            '"X-Canopy-Consumer-Scope": "SOURCE_CONTRACT_ONLY;NOT_RUN"',
            '"X-Canopy-Not": "NOT_A_SHELL;NOT_A_SESSION;NO_RELEASE;NO_VISUAL_APPROVAL;NO_NATIVE_CLAIM"',
            '"Id": "org.kde.plasma.canopymoderncontainment"',
            '"X-Canopy-Consumer-Contracts": "WALLPAPER_HOST;APPLET_HOST;LAUNCHER;NOTIFICATION_CONSUMER;REDMOND_TASKBAR_DESCRIPTOR"',
        ))
        forbid_each(self, text, (
            '"Plasma/Applet"', '"PANEL_LAUNCHER_APPLET"',
            '"DESKTOP_CONTAINMENT;NOT_A_SHELL"',
        ))

    def test_metadata_declares_stock_fallback_and_no_native_claim(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _stage(Path(temporary)); modern_root = mcs.stage_containment_package(MODERN, Path(temporary) / "modern", version="0.1.0-dev-redmond-containment-slice", source_sha=COMMIT, tree_sha="2" * 40)
            metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8")); modern_metadata = json.loads((modern_root / "metadata.json").read_text(encoding="utf-8"))
            self.assertIn(cs.STOCK_FALLBACK_PLUGIN, metadata["X-Canopy-Fallback"]); self.assertIn(mcs.STOCK_FALLBACK_PLUGIN, modern_metadata["X-Canopy-Fallback"])
            require_each(self, metadata["X-Canopy-Not"] + modern_metadata["X-Canopy-Not"],
                         ("NOT_A_SHELL", "NO_VISUAL_APPROVAL", "NO_NATIVE_CLAIM"))
            self.assertEqual(metadata["X-Canopy-Source-Commit"], BASE); self.assertEqual(modern_metadata["X-Canopy-Source-Commit"], COMMIT); self.assertEqual(modern_metadata["KPlugin"]["Id"], mcs.CONTAINMENT_PACKAGE_ID); self.assertEqual(modern_metadata["X-Canopy-Consumer-Scope"], "SOURCE_CONTRACT_ONLY;NOT_RUN")

    def test_qml_root_is_containmentitem_with_plasmoid_import(self):
        text = (TEMPLATE_DIR / "containment-main.qml").read_text(encoding="utf-8") + (MODERN / "containment-main.qml").read_text(encoding="utf-8")
        require_each(self, text, (
            "ContainmentItem {", "import org.kde.plasma.plasmoid",
            'wallpaperConsumer: "PLASMA_WALLPAPER_HOST;NOT_RUN"',
            'appletHostConsumer: "PLASMA_APPLET_HOST;NOT_RUN"',
            'launcherConsumer: "PANEL_LAUNCHER_APPLET;NOT_RUN"',
            'notificationConsumer: "PLASMA_NOTIFICATION_CONSUMER;NOT_RUN"',
            'packageId: "org.kde.plasma.canopymoderncontainment"',
            'taskbarDescriptor: "ui/Main.qml;REDMOND_TASKBAR_DESCRIPTOR;NOT_RUN"',
        ))
        forbid_each(self, text, ("PlasmoidItem {", "import QtQuick.Controls"))

    def test_qml_header_discloses_not_run_and_stock_fallback(self):
        text = (TEMPLATE_DIR / "containment-main.qml").read_text(encoding="utf-8"); modern_text = (MODERN / "containment-main.qml").read_text(encoding="utf-8")
        header = text[:text.index("*/")].lower(); modern_header = modern_text[:modern_text.index("*/")].lower()
        require_each(self, header + modern_header, (
            "must be of type containmentitem", "not_run",
            "stock plasma", "does not replace plasmashell",
            "redmond", "source-contract",
        ))

    def test_qml_code_has_no_process_engine_or_unbalanced_quote(self):
        text = (TEMPLATE_DIR / "containment-main.qml").read_text(encoding="utf-8"); modern_text = (MODERN / "containment-main.qml").read_text(encoding="utf-8")
        self.assertEqual(_unbalanced_quote_lines(text), []); self.assertEqual(_unbalanced_quote_lines(modern_text), [])
        _head, marker, code = text.partition("*/"); _mhead, mmarker, mcode = modern_text.partition("*/")
        self.assertTrue(marker); self.assertTrue(mmarker)
        code = "\n".join(line for line in code.splitlines() if not line.strip().startswith("//")); mcode = "\n".join(line for line in mcode.splitlines() if not line.strip().startswith("//"))
        forbid_each(self, code, cs.CONTAINMENT_QML_FORBIDDEN); forbid_each(self, mcode, mcs.CONTAINMENT_QML_FORBIDDEN)


class StagedSliceTests(unittest.TestCase):
    def test_staged_slice_passes_the_fail_closed_verifier(self):
        with tempfile.TemporaryDirectory() as temporary:
            verdict = cs.verify_containment_package(_stage(Path(temporary))); mverdict = mcs.verify_containment_package(mcs.stage_containment_package(MODERN, Path(temporary) / "modern", version="0.1.0-dev-redmond-containment-slice", source_sha=COMMIT, tree_sha="2" * 40))
            self.assertEqual(verdict["scope"], "SYNTHETIC"); self.assertEqual(mverdict["scope"], "SYNTHETIC")
            self.assertEqual(verdict["status"], "PASS"); self.assertEqual(mverdict["status"], "PASS")
            self.assertEqual(verdict["native"], "NOT_RUN"); self.assertEqual(mverdict["native"], "NOT_RUN")
            self.assertEqual(verdict["package_id"], cs.CONTAINMENT_PACKAGE_ID); self.assertEqual(mverdict["package_id"], mcs.CONTAINMENT_PACKAGE_ID)
            self.assertGreaterEqual(verdict["files_checked"], 2); self.assertGreaterEqual(mverdict["files_checked"], 2)
            self.assertEqual(verdict["consumer_contracts"], len(cs.CONSUMER_CONTRACT_TOKENS)); self.assertEqual(mverdict["consumer_contracts"], len(mcs.CONSUMER_CONTRACT_TOKENS))

    def test_root_type_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _stage(Path(temporary))
            qml = root / "contents/ui/main.qml"
            qml.write_text(qml.read_text(encoding="utf-8").replace(
                "ContainmentItem {", "PlasmoidItem {"), encoding="utf-8")
            with self.assertRaises(cs.ContainmentSliceError):
                cs.verify_containment_package(root)

    def test_package_structure_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _stage(Path(temporary))
            metadata_path = root / "metadata.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            metadata["KPackageStructure"] = "Plasma/Applet"
            metadata_path.write_text(json.dumps(metadata, indent=4, sort_keys=True) + "\n",
                                     encoding="utf-8")
            with self.assertRaises(cs.ContainmentSliceError):
                cs.verify_containment_package(root)

    def test_consumer_contract_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = _stage(Path(temporary))
            metadata_path = root / "metadata.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            metadata["X-Canopy-Consumer-Contracts"] = "WALLPAPER_HOST"
            metadata_path.write_text(json.dumps(metadata, indent=4, sort_keys=True) + "\n",
                                     encoding="utf-8")
            with self.assertRaises(cs.ContainmentSliceError):
                cs.verify_containment_package(root)

    def test_build_guard_admits_slice_role_only(self):
        self.assertTrue(bb.containment_type_guard(
            {"X-Canopy-Role": cs.CONTAINMENT_ROLE, "X-Plasma-ContainmentType": "Desktop"},
            role=cs.CONTAINMENT_ROLE))
        with self.assertRaises(bb.BuildError):
            bb.containment_type_guard(
                {"X-Canopy-Role": "PANEL_LAUNCHER_APPLET", "X-Plasma-ContainmentType": "Desktop"},
                role="PANEL_LAUNCHER_APPLET")
        self.assertFalse(bb.containment_type_guard({}, role="PANEL_LAUNCHER_APPLET"))

    def test_fallback_claim_is_read_back_from_the_adr(self):
        doc = ADR.read_text(encoding="utf-8")
        self.assertIn(cs.fallback_config_line(1), doc)
        for token in ("PASS", "NOT_RUN", "SYNTHETIC"):
            self.assertIn(token, doc)


class ScopeGuardTests(unittest.TestCase):
    def test_launcher_applet_and_its_gate_are_untouched(self):
        # The applet template set is unchanged, so its measured CI shard still
        # stages and checks the same package it always did.
        self.assertEqual(bb.TEMPLATES, (
            "metadata.json.template", "main.qml", "install.sh",
            "uninstall.sh", "verify.sh",
        ))
        applet_metadata = (TEMPLATE_DIR / "metadata.json.template").read_text(encoding="utf-8")
        self.assertIn('"KPackageStructure": "Plasma/Applet"', applet_metadata)
        self.assertNotEqual(
            (TEMPLATE_DIR / "containment-main.qml").read_bytes(),
            (TEMPLATE_DIR / "main.qml").read_bytes(),
        )


if __name__ == "__main__":
    unittest.main()
