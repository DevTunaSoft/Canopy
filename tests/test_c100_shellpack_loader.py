"""Contract tests for the pure Shell Pack loader decision engine."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from canopy_features.shellpack import (
    EntryFact,
    EntryKind,
    Manifest,
    ManifestFile,
    OperationKind,
    PreparedPack,
    RefusalReason,
    apply,
    parse_manifest,
    prepare,
    rollback,
    verify,
)
from canopy_features.shellpack.loader import (
    MAX_FILE_BYTES,
    MAX_MANIFEST_BYTES,
    MAX_MESSAGE_CHARS,
    MAX_TOTAL_BYTES,
)

ROOT = Path(__file__).resolve().parents[1]
LOADER_SOURCE = ROOT / "canopy_features" / "shellpack" / "loader.py"

QML = b"import QtQuick 2.15\nItem {}\n"
CARD = b"import QtQuick\nRectangle {}\n"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_fact(path: str, data: bytes, mode: int = 0o644) -> EntryFact:
    return EntryFact(
        path=path,
        kind=EntryKind.FILE,
        size=len(data),
        sha256=digest(data),
        mode=mode,
    )


def manifest_document(
    *,
    files=None,
    trust="third-party",
    api_minimum=1,
):
    if files is None:
        files = [
            {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"}
        ]
    return {
        "id": "org.example.shell.demo",
        "version": "1.0.0",
        "api_minimum": api_minimum,
        "trust": trust,
        "files": files,
    }


class ShellPackLoaderTests(unittest.TestCase):
    def prepare(self, document=None, *, host_api_max=2, pack_entries=None,
                pack_root="/packs/demo", install_root="/state/demo"):
        if document is None:
            document = manifest_document()
        if pack_entries is None:
            pack_entries = [file_fact("ui/Main.qml", QML)]
        return prepare(
            json.dumps(document),
            host_api_max=host_api_max,
            pack_root=pack_root,
            install_root=install_root,
            pack_entries=pack_entries,
        )

    def assertRefused(self, result, reason):
        self.assertFalse(result.ok, result.message)
        self.assertIs(result.reason, reason)
        self.assertTrue(result.message)
        self.assertLessEqual(len(result.message), MAX_MESSAGE_CHARS)
        self.assertTrue(all(ch.isprintable() for ch in result.message))
        self.assertNotIn("\n", result.message)

    # -- prepare success -------------------------------------------------

    def test_valid_third_party_manifest_prepares(self):
        result = self.prepare()
        self.assertTrue(result.ok, result.message)
        self.assertIsNone(result.reason)
        self.assertIsNotNone(result.prepared)
        self.assertEqual(result.manifest.pack_id, "org.example.shell.demo")
        self.assertEqual(result.manifest.version, "1.0.0")
        self.assertEqual(result.manifest.trust, "third-party")
        self.assertEqual(len(result.manifest.files), 1)
        self.assertEqual(result.prepared.pack_root, "/packs/demo")

    def test_valid_first_party_manifest_prepares(self):
        result = self.prepare(manifest_document(trust="first-party"))
        self.assertTrue(result.ok, result.message)
        self.assertTrue(result.manifest.is_first_party)

    def test_parse_manifest_is_structural_only(self):
        parsed = parse_manifest(json.dumps(manifest_document()))
        self.assertTrue(parsed.ok, parsed.message)
        self.assertIsInstance(parsed.manifest.files, tuple)
        self.assertEqual(parsed.manifest.files[0].path, "ui/Main.qml")

    # -- path containment ------------------------------------------------

    def test_parent_directory_path_escape(self):
        document = manifest_document(files=[
            {"path": "../escape.qml", "sha256": digest(QML), "mode": "0644"}
        ])
        self.assertRefused(
            self.prepare(document, pack_entries=[
                EntryFact("../escape.qml", EntryKind.FILE, len(QML), digest(QML))
            ]),
            RefusalReason.PATH_ESCAPE,
        )

    def test_absolute_path_escape(self):
        document = manifest_document(files=[
            {"path": "/etc/passwd", "sha256": digest(QML), "mode": "0644"}
        ])
        self.assertRefused(self.prepare(document), RefusalReason.PATH_ESCAPE)

    def test_backslash_path_escape(self):
        document = manifest_document(files=[
            {"path": "ui\\Main.qml", "sha256": digest(QML), "mode": "0644"}
        ])
        self.assertRefused(self.prepare(document), RefusalReason.PATH_ESCAPE)

    def test_drive_letter_path_escape(self):
        document = manifest_document(files=[
            {"path": "C:/Windows/Main.qml", "sha256": digest(QML), "mode": "0644"}
        ])
        self.assertRefused(self.prepare(document), RefusalReason.PATH_ESCAPE)

    def test_dot_segment_path_escape(self):
        document = manifest_document(files=[
            {"path": "ui/./Main.qml", "sha256": digest(QML), "mode": "0644"}
        ])
        self.assertRefused(self.prepare(document), RefusalReason.PATH_ESCAPE)

    # -- pack contents ---------------------------------------------------

    def test_symlink_in_pack_is_refused_even_when_unlisted(self):
        entries = [
            file_fact("ui/Main.qml", QML),
            EntryFact("docs/link", EntryKind.SYMLINK),
        ]
        self.assertRefused(
            self.prepare(pack_entries=entries), RefusalReason.PACK_SYMLINK
        )

    def test_non_regular_pack_entry_is_refused(self):
        entries = [EntryFact("ui/Main.qml", EntryKind.OTHER, len(QML))]
        self.assertRefused(
            self.prepare(pack_entries=entries),
            RefusalReason.PACK_ENTRY_NOT_REGULAR,
        )

    def test_missing_pack_file_is_refused(self):
        self.assertRefused(
            self.prepare(pack_entries=[]), RefusalReason.PACK_FILE_MISSING
        )

    def test_oversize_pack_file_is_refused(self):
        entries = [EntryFact(
            "ui/Main.qml", EntryKind.FILE, MAX_FILE_BYTES + 1, digest(QML)
        )]
        self.assertRefused(
            self.prepare(pack_entries=entries), RefusalReason.PACK_FILE_TOO_LARGE
        )

    def test_oversize_pack_total_is_refused(self):
        files = []
        entries = []
        for index in range(9):
            data = bytes([index]) * 1_000_000
            path = "ui/Part%d.qml" % index
            files.append({"path": path, "sha256": digest(data), "mode": "0644"})
            entries.append(file_fact(path, data))
        self.assertGreater(9 * 1_000_000, MAX_TOTAL_BYTES)
        self.assertRefused(
            self.prepare(manifest_document(files=files), pack_entries=entries),
            RefusalReason.PACK_TOO_LARGE,
        )

    # -- digests and modes ----------------------------------------------

    def test_digest_mismatch_is_refused(self):
        entries = [file_fact("ui/Main.qml", CARD)]
        self.assertRefused(
            self.prepare(pack_entries=entries), RefusalReason.DIGEST_MISMATCH
        )

    def test_missing_digest_is_refused(self):
        document = manifest_document(files=[
            {"path": "ui/Main.qml", "mode": "0644"}
        ])
        self.assertRefused(self.prepare(document), RefusalReason.DIGEST_MISSING)

    def test_malformed_digest_is_refused(self):
        document = manifest_document(files=[
            {"path": "ui/Main.qml", "sha256": "ABC123", "mode": "0644"}
        ])
        self.assertRefused(self.prepare(document), RefusalReason.DIGEST_INVALID)

    def test_malformed_mode_is_refused(self):
        document = manifest_document(files=[
            {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "644"}
        ])
        self.assertRefused(self.prepare(document), RefusalReason.MODE_INVALID)

    def test_execute_bit_on_qml_from_untrusted_pack_is_refused(self):
        document = manifest_document(files=[
            {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0755"}
        ])
        self.assertRefused(
            self.prepare(document), RefusalReason.EXECUTABLE_QML_UNTRUSTED
        )

    def test_execute_bit_on_qml_from_first_party_pack_is_allowed(self):
        document = manifest_document(trust="first-party", files=[
            {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0755"}
        ])
        self.assertTrue(self.prepare(document).ok)

    # -- host API and trust ---------------------------------------------

    def test_api_minimum_above_host_maximum_is_refused(self):
        self.assertRefused(
            self.prepare(manifest_document(api_minimum=3), host_api_max=2),
            RefusalReason.API_TOO_NEW,
        )

    def test_invalid_trust_value_is_refused(self):
        self.assertRefused(
            self.prepare(manifest_document(trust="trusted")),
            RefusalReason.TRUST_INVALID,
        )

    # -- schema closure --------------------------------------------------

    def test_capability_claiming_unknown_field_is_refused(self):
        document = manifest_document()
        document["capabilities"] = ["spawn"]
        self.assertRefused(
            self.prepare(document), RefusalReason.CAPABILITY_FIELD_CLAIM
        )

    def test_capability_claim_inside_file_entry_is_refused(self):
        document = manifest_document(files=[{
            "path": "ui/Main.qml",
            "sha256": digest(QML),
            "mode": "0644",
            "exec": "sh -c payload",
        }])
        self.assertRefused(
            self.prepare(document), RefusalReason.CAPABILITY_FIELD_CLAIM
        )

    def test_benign_unknown_field_is_refused(self):
        document = manifest_document()
        document["author"] = "someone"
        self.assertRefused(self.prepare(document), RefusalReason.UNKNOWN_FIELD)

    def test_missing_required_field_is_refused(self):
        document = manifest_document()
        del document["version"]
        self.assertRefused(self.prepare(document), RefusalReason.MISSING_FIELD)

    def test_duplicate_json_key_is_refused(self):
        raw = json.dumps(manifest_document())[:-1] + ', "trust": "first-party"}'
        self.assertRefused(
            prepare(
                raw,
                host_api_max=2,
                pack_root="/packs/demo",
                install_root="/state/demo",
                pack_entries=[file_fact("ui/Main.qml", QML)],
            ),
            RefusalReason.DUPLICATE_FIELD,
        )

    def test_duplicate_declared_path_is_refused(self):
        document = manifest_document(files=[
            {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"},
            {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"},
        ])
        self.assertRefused(
            self.prepare(document), RefusalReason.DUPLICATE_PATH
        )

    def test_oversize_manifest_is_refused(self):
        raw = b" " * (MAX_MANIFEST_BYTES + 1)
        self.assertRefused(
            prepare(
                raw,
                host_api_max=2,
                pack_root="/packs/demo",
                install_root="/state/demo",
                pack_entries=[],
            ),
            RefusalReason.MANIFEST_TOO_LARGE,
        )

    def test_non_object_manifest_is_refused(self):
        self.assertRefused(
            prepare(
                "[]",
                host_api_max=2,
                pack_root="/packs/demo",
                install_root="/state/demo",
                pack_entries=[],
            ),
            RefusalReason.MANIFEST_MALFORMED,
        )

    # -- apply -----------------------------------------------------------

    def test_apply_plan_is_data_and_creates_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            install_root = Path(temporary) / "installed"
            document = manifest_document(files=[
                {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"},
                {"path": "ui/widgets/Card.qml", "sha256": digest(CARD),
                 "mode": "0600"},
            ])
            prepared = self.prepare(
                document,
                pack_entries=[
                    file_fact("ui/Main.qml", QML),
                    file_fact("ui/widgets/Card.qml", CARD),
                ],
                install_root=str(install_root),
            )
            self.assertTrue(prepared.ok, prepared.message)
            plan = apply(prepared.prepared)
            self.assertTrue(plan.ok, plan.message)
            self.assertFalse(install_root.exists())
            self.assertEqual(
                [operation.kind for operation in plan.operations],
                [OperationKind.CREATE_DIRECTORY, OperationKind.CREATE_DIRECTORY,
                 OperationKind.WRITE_FILE, OperationKind.WRITE_FILE],
            )
            self.assertEqual(
                [operation.path for operation in plan.operations],
                [
                    str(install_root).replace("\\", "/") + "/ui",
                    str(install_root).replace("\\", "/") + "/ui/widgets",
                    str(install_root).replace("\\", "/") + "/ui/Main.qml",
                    str(install_root).replace("\\", "/") + "/ui/widgets/Card.qml",
                ],
            )
            writes = [op for op in plan.operations
                      if op.kind is OperationKind.WRITE_FILE]
            self.assertEqual(writes[0].mode, 0o644)
            self.assertEqual(writes[1].mode, 0o600)
            self.assertEqual(
                writes[0].source, "/packs/demo/ui/Main.qml"
            )
            self.assertEqual(writes[0].sha256, digest(QML))
            self.assertEqual(
                writes[1].source, "/packs/demo/ui/widgets/Card.qml"
            )

    def test_apply_is_deterministic(self):
        prepared = self.prepare().prepared
        first = apply(prepared)
        second = apply(prepared)
        self.assertTrue(first.ok and second.ok)
        self.assertEqual(first.operations, second.operations)
        # Literal plan: create the ui directory, then write Main.qml with the
        # manifest mode and the caller-observed digest.
        self.assertEqual(
            [(op.kind.value, op.path, op.source, op.sha256, op.mode)
             for op in first.operations],
            [("CREATE_DIRECTORY", "/state/demo/ui", None, None, None),
             ("WRITE_FILE", "/state/demo/ui/Main.qml",
              "/packs/demo/ui/Main.qml", digest(QML), 0o644)],
        )

    def test_forged_prepared_cannot_bypass_executable_qml_policy(self):
        forged = PreparedPack(
            manifest=Manifest(
                pack_id="org.example.shell.demo",
                version="1.0.0",
                api_minimum=1,
                trust="third-party",
                files=(ManifestFile("ui/Main.qml", digest(QML), 0o755),),
            ),
            pack_root="/packs/demo",
            install_root="/state/demo",
            host_api_max=2,
        )
        self.assertRefused(
            apply(forged), RefusalReason.EXECUTABLE_QML_UNTRUSTED
        )

    # -- verify ----------------------------------------------------------

    def build_prepared(self, *, trust="third-party", files=None, entries=None):
        result = self.prepare(
            manifest_document(trust=trust, files=files),
            pack_entries=entries,
        )
        self.assertTrue(result.ok, result.message)
        return result.prepared

    def test_verify_accepts_exactly_matching_tree(self):
        prepared = self.build_prepared()
        checked = verify(prepared, installed_entries=[
            EntryFact("ui/Main.qml", EntryKind.FILE, len(QML), digest(QML),
                      0o100644),
            EntryFact("ui", EntryKind.DIRECTORY),
        ])
        self.assertTrue(checked.ok, checked.message)

    def test_verify_fails_closed_on_extra_installed_file(self):
        prepared = self.build_prepared()
        checked = verify(prepared, installed_entries=[
            file_fact("ui/Main.qml", QML),
            file_fact("ui/Injected.qml", b"import QtQuick\nItem {}\n"),
        ])
        self.assertRefused(checked, RefusalReason.INSTALL_VERIFY_EXTRA)

    def test_verify_fails_on_missing_file(self):
        prepared = self.build_prepared()
        self.assertRefused(
            verify(prepared, installed_entries=[]),
            RefusalReason.INSTALL_VERIFY_MISSING,
        )

    def test_verify_fails_on_changed_digest(self):
        prepared = self.build_prepared()
        self.assertRefused(
            verify(prepared, installed_entries=[file_fact("ui/Main.qml", CARD)]),
            RefusalReason.INSTALL_VERIFY_DIGEST,
        )

    def test_verify_fails_on_changed_mode(self):
        prepared = self.build_prepared()
        self.assertRefused(
            verify(prepared, installed_entries=[
                file_fact("ui/Main.qml", QML, mode=0o600)
            ]),
            RefusalReason.INSTALL_VERIFY_MODE,
        )

    def test_verify_fails_on_symlinked_install(self):
        prepared = self.build_prepared()
        self.assertRefused(
            verify(prepared, installed_entries=[
                EntryFact("ui/Main.qml", EntryKind.SYMLINK)
            ]),
            RefusalReason.INSTALL_VERIFY_SYMLINK,
        )

    # -- rollback --------------------------------------------------------

    def two_file_prepared(self):
        files = [
            {"path": "ui/Main.qml", "sha256": digest(QML), "mode": "0644"},
            {"path": "ui/widgets/Card.qml", "sha256": digest(CARD),
             "mode": "0600"},
        ]
        return self.build_prepared(files=files, entries=[
            file_fact("ui/Main.qml", QML),
            file_fact("ui/widgets/Card.qml", CARD),
        ])

    def test_rollback_computes_inverse_operations(self):
        prepared = self.two_file_prepared()
        plan = rollback(
            prepared,
            applied_paths=["ui/Main.qml", "ui/widgets/Card.qml"],
            installed_entries=[
                file_fact("ui/Main.qml", QML),
                file_fact("ui/widgets/Card.qml", CARD),
            ],
        )
        self.assertTrue(plan.ok, plan.message)
        self.assertEqual(
            [operation.kind for operation in plan.operations],
            [
                OperationKind.REMOVE_FILE,
                OperationKind.REMOVE_FILE,
                OperationKind.REMOVE_DIRECTORY,
                OperationKind.REMOVE_DIRECTORY,
            ],
        )
        self.assertEqual(
            [operation.path for operation in plan.operations],
            [
                "/state/demo/ui/widgets/Card.qml",
                "/state/demo/ui/Main.qml",
                "/state/demo/ui/widgets",
                "/state/demo/ui",
            ],
        )

    def test_rollback_refuses_to_delete_unowned_path(self):
        prepared = self.two_file_prepared()
        self.assertRefused(
            rollback(
                prepared,
                applied_paths=["ui/Main.qml", "notes.txt"],
                installed_entries=[
                    file_fact("ui/Main.qml", QML),
                    file_fact("notes.txt", b"user data"),
                ],
            ),
            RefusalReason.ROLLBACK_UNOWNED_PATH,
        )

    def test_rollback_refuses_modified_file(self):
        prepared = self.two_file_prepared()
        self.assertRefused(
            rollback(
                prepared,
                applied_paths=["ui/Main.qml"],
                installed_entries=[file_fact("ui/Main.qml", CARD)],
            ),
            RefusalReason.ROLLBACK_MODIFIED_FILE,
        )

    def test_rollback_never_plans_removal_of_unowned_installed_file(self):
        prepared = self.two_file_prepared()
        plan = rollback(
            prepared,
            applied_paths=["ui/Main.qml"],
            installed_entries=[
                file_fact("ui/Main.qml", QML),
                file_fact("ui/extra.txt", b"keep me"),
            ],
        )
        self.assertTrue(plan.ok, plan.message)
        self.assertNotIn("extra.txt",
                         " ".join(operation.path for operation in plan.operations))

    # -- purity ----------------------------------------------------------

    def test_module_imports_no_shell_process_clock_network_or_random(self):
        tree = ast.parse(LOADER_SOURCE.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        forbidden = {
            "subprocess", "socket", "random", "secrets", "time", "datetime",
            "shutil", "os", "asyncio", "http", "urllib", "multiprocessing",
            "ctypes", "pty", "platform",
        }
        self.assertEqual(imported & forbidden, set())
        source = LOADER_SOURCE.read_text(encoding="utf-8")
        for token in ("subprocess.", "os.system", "os.popen", "shell=True"):
            self.assertNotIn(token, source)


if __name__ == "__main__":
    unittest.main()
