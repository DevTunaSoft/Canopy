"""C100: the three shipped contract modules no suite test ever imported.

``native_launcher_search``, ``daemon_owner`` and ``tray_interaction`` had zero
callers in ``tests/``; their only exercise was
``scratch/native_launcher/verify_native_launcher_search.py`` and
``scratch/native_notifications/tests/test_m3_contracts.py``, which no discovery
run reaches. Each test below fails when the single refusal that makes the
module safe is deleted, not when the import path changes.
"""
from __future__ import annotations

import json
import unittest

from canopy_features.launcher.native_launcher_search import (
    NativeSearchError, search_native_catalog_bytes)
from canopy_features.notifications.daemon_owner import (
    ACCEPT as OWNER_ACCEPT, REFUSED as OWNER_REFUSED, BUS_NAME, SINGLE_UPSTREAM_OWNER,
    DaemonOwnerProof)
from canopy_features.notifications.tray_interaction import (
    ACCEPT as TRAY_ACCEPT, REFUSED as TRAY_REFUSED, TrayInteraction)


class UntestedSurfaceContractTests(unittest.TestCase):
    def test_search_refuses_a_forged_app_id_and_keeps_the_catalog_index(self):
        with self.assertRaises(NativeSearchError):
            search_native_catalog_bytes(b"../../bin/sh.desktop\tTerminal\n", "term")
        rows = search_native_catalog_bytes(
            b"firefox.desktop\tFirefox\nfiles.desktop\tFiles\n", "file")
        self.assertEqual([(row.app_id, row.index) for row in rows], [("files.desktop", 1)])

    def test_owner_proof_refuses_a_second_owner_and_never_echoes_the_report(self):
        report = {"well_known_name": BUS_NAME, "owner": ":1.42", "owner_pid": 7,
                  "owner_comm": "plasmashell", "foreign_daemon_count": 0,
                  "canopy_daemon_count": 0, "activatable_service_files": 0}
        proof = DaemonOwnerProof()
        self.assertEqual(proof.observe(report), OWNER_ACCEPT)
        self.assertEqual(proof.state().status, SINGLE_UPSTREAM_OWNER)
        self.assertEqual(proof.observe(dict(report, owner=":1.43")), OWNER_REFUSED)
        self.assertEqual(proof.observe(dict(report, owner_comm="CANARY\ntelemetry")), OWNER_REFUSED)
        self.assertNotIn("CANARY", json.dumps(proof.state().as_dict(), default=str))

    def test_tray_requires_exact_true_acknowledgement_and_bounds_the_budget(self):
        report = {"facility": "org.kde.plasmashell", "action": "OPEN_CENTER",
                  "acknowledged": 1, "unique_name": ":1.7"}
        tray = TrayInteraction(max_observations=2)
        self.assertEqual(tray.observe(report), TRAY_REFUSED)
        self.assertEqual(tray.observe(dict(report, acknowledged=True)), TRAY_ACCEPT)
        self.assertEqual(tray.observe(dict(report, acknowledged=True)), TRAY_REFUSED)
        self.assertEqual((tray.state().accepted_count, tray.state().refused_count), (1, 2))


if __name__ == "__main__":
    unittest.main()
