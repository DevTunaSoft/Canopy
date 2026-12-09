"""Offline regression checks for community-extensible Shell Pack v1 metadata.

No runtime loader, trusted package installer or live switching is claimed.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from tools.check_shell_pack import PackValidationError, validate_pack

try:  # direct execution: tests/ is sys.path[0], tests is not importable
    from tests.test_c100_subprocess_bounds import run_required
except ImportError:  # pragma: no cover - only the direct-script path
    from test_c100_subprocess_bounds import run_required

ROOT = Path(__file__).resolve().parents[1]
STARTER = ROOT / "examples" / "shell-pack-starter"
CHECKER = ROOT / "tools" / "check_shell_pack.py"

# Measured max for one checker run at this tip: 1.68 s (3 runs, loaded host,
# 2026-12-04).  60 s is a ~35x margin: a cold interpreter on a loaded host
# still fits, and a checker that never exits fails by name instead of hanging
# the module.
CHECKER_TIMEOUT_SECONDS = 60


class ShellPackContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "new-pack"
        (self.root / "ui").mkdir(parents=True)
        (self.root / "ui" / "Main.qml").write_text(
            "import QtQuick\nItem {}\n", encoding="utf-8"
        )
        self.manifest = json.loads(
            (STARTER / "manifest.json").read_text(encoding="utf-8")
        )
        self.write_manifest()

    def write_manifest(self):
        (self.root / "manifest.json").write_text(
            json.dumps(self.manifest, indent=2), encoding="utf-8"
        )

    def reject(self, key, value, message):
        self.manifest[key] = value
        self.write_manifest()
        with self.assertRaisesRegex(PackValidationError, message):
            validate_pack(self.root)

    def test_checked_in_starter_is_valid(self):
        self.assertEqual(validate_pack(STARTER)["id"],
                         "org.example.canopy.minimal")

    def test_copy_and_rebrand_without_core_changes(self):
        self.manifest["id"] = "com.community.shell.calm"
        self.manifest["name"] = "Calm Workspace"
        self.manifest["capabilities"] = ["top-bar", "workspace-list"]
        self.write_manifest()
        self.assertEqual(validate_pack(self.root)["name"], "Calm Workspace")

    # One row per former sibling method; the label is that method's name.
    REJECT_ROWS_CASES = (
        # label, key, value, message
        ('test_future_unsupported_host_api_fails_closed', 'shell_api', 2, 'unsupported shell_api'),
        ('test_boolean_host_api_fails_closed', 'shell_api', True, 'unsupported shell_api'),
        ('test_unknown_manifest_schema_fails_closed', 'manifest_version', 2, 'unsupported manifest_version'),
        ('test_reject_invalid_permission_shape', 'permissions', 'none', 'permissions'),
        ('test_reserved_core_identity_rejected', 'id', 'org.canopy.shell.classic', 'nonreserved'),
        ('test_future_toolkit_not_implied_supported', 'ui_engine', 'gtk', 'only supports Qt'),
        ('test_future_full_session_not_implied_supported', 'kind', 'compositor', 'presentation'),
        ('test_entrypoint_path_traversal_rejected', 'entrypoint', 'ui/../../etc/passwd', 'safe relative'),
        ('test_entrypoint_absolute_path_rejected', 'entrypoint', '/tmp/evil.qml', 'safe relative'),
        ('test_entrypoint_uri_rejected', 'entrypoint', 'https://invalid.test/Main.qml', 'safe relative'),
        ('test_missing_entrypoint_rejected', 'entrypoint', 'ui/Absent.qml', 'entrypoint QML file is missing'),
        ('test_unknown_fields_rejected', 'execute_script', '/bin/sh', 'unexpected manifest fields'),
        ('test_newline_in_display_name_rejected', 'name', 'Fake\nName', 'clean string'),
    )

    def test_reject_rows(self):
        for label, key, value, message in self.REJECT_ROWS_CASES:
            with self.subTest(label):
                # The fixture is per-row: setUp() is what a method
                # used to get from unittest, and the row mutates it.
                self.setUp()
                self.reject(key, value, message)

    def test_duplicates_in_capabilities_rejected(self):
        self.reject("capabilities", ["dock", "dock"], "capabilities")

    # One row per former sibling method; the label is that method's name.
    REJECT_ROWS_1_CASES = (
        # label, key, message, v2
        ('test_unknown_capability_rejected', 'capabilities', 'capabilities', 'arbitrary-process-execution'),
        ('test_reject_nonempty_permissions', 'permissions', 'permissions', 'root'),
    )

    def test_reject_rows_1(self):
        for label, key, message, v2 in self.REJECT_ROWS_1_CASES:
            with self.subTest(label):
                # The fixture is per-row: setUp() is what a method
                # used to get from unittest, and the row mutates it.
                self.setUp()
                self.reject(key, [v2], message)

    def test_symlinked_entrypoint_rejected(self):
        target = self.root / "ui" / "Main.qml"
        target.unlink()
        target.symlink_to(STARTER / "ui" / "Main.qml")
        with self.assertRaisesRegex(PackValidationError, "symlinks"):
            validate_pack(self.root)

    def test_symlinked_manifest_rejected(self):
        path = self.root / "manifest.json"
        path.unlink()
        path.symlink_to(STARTER / "manifest.json")
        with self.assertRaisesRegex(PackValidationError, "regular local file"):
            validate_pack(self.root)

    def test_duplicate_json_keys_rejected(self):
        path = self.root / "manifest.json"
        path.write_text(
            '{"id":"com.example.test","id":"com.other.test"}',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(PackValidationError, "duplicate JSON key"):
            validate_pack(self.root)

    def test_manifest_size_is_bounded(self):
        (self.root / "manifest.json").write_bytes(b" " * 16_385)
        with self.assertRaisesRegex(PackValidationError, "16 KiB"):
            validate_pack(self.root)

    def test_empty_capabilities_rejected(self):
        self.reject("capabilities", [], "capabilities")

    def test_cli_accepts_starter_and_rejects_missing_pack(self):
        good = run_required(
            [sys.executable, str(CHECKER), str(STARTER)],
            CHECKER_TIMEOUT_SECONDS,
            label="check_shell_pack.py accepts the starter pack",
        )
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertIn("SHELL_PACK_MANIFEST_PASS", good.stdout)
        bad = run_required(
            [sys.executable, str(CHECKER), str(self.root / "missing")],
            CHECKER_TIMEOUT_SECONDS,
            label="check_shell_pack.py rejects a missing pack",
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn("SHELL_PACK_FAIL", bad.stderr)


if __name__ == "__main__":
    unittest.main()
