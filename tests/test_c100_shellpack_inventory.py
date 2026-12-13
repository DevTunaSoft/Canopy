"""Contract tests for the read-only multi-root Shell Pack inventory.

Every test builds temporary install roots and journals, then asks the module
what is there. No test writes through the module; the no-write and no-process
tests assert that separately, both by source inspection and by a before/after
snapshot of the temporary tree.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from canopy_features.shellpack.inventory import (
    MAX_JOURNAL_BYTES,
    MAX_PACKS,
    MAX_ROOTS,
    DuplicatePack,
    PackInventory,
    PackRecord,
    PackStatus,
    ProbeReason,
    inventory,
)
from canopy_features.shellpack.loader import MAX_FILE_BYTES, MAX_FILES
from tests.subtest_tables_support import assert_one_rows, assert_rows

QML = b"import QtQuick 2.15\nItem {}\n"
CARD = b"import QtQuick\nRectangle {}\n"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fwd(path) -> str:
    return str(path).replace("\\", "/")


def manifest_document(
    pack_id: str,
    version: str,
    files,
    *,
    trust: str = "third-party",
    api_minimum: int = 1,
) -> dict:
    return {
        "id": pack_id,
        "version": version,
        "api_minimum": api_minimum,
        "trust": trust,
        "files": [
            {"path": path, "sha256": digest(data), "mode": "%04o" % mode}
            for path, data, mode in files
        ],
    }


def write_journal(root: Path, document: dict, *, install_root=None) -> Path:
    journal = Path(str(root) + ".journal")
    payload = {
        "journal_version": 1,
        "install_root": fwd(install_root if install_root is not None else root),
        "manifest": document,
    }
    journal.write_text(json.dumps(payload), encoding="utf-8")
    return journal


def build_pack(
    base: Path,
    name: str,
    *,
    pack_id: str = "org.example.alpha",
    version: str = "1.0.0",
    files=None,
    trust: str = "third-party",
    api_minimum: int = 1,
):
    """Create one install root, its files and its sibling journal."""

    root = base / name
    root.mkdir(parents=True)
    if files is None:
        files = [("ui/Main.qml", QML, 0o644)]
    for relative, data, mode in files:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if os.name == "posix":
            os.chmod(target, mode)
    document = manifest_document(
        pack_id, version, files, trust=trust, api_minimum=api_minimum
    )
    write_journal(root, document)
    return root, document


def snapshot(base: Path):
    """Describe every entry under ``base`` without reading timestamps we change."""

    state = []
    for path in sorted(base.rglob("*")):
        relative = fwd(path.relative_to(base))
        if path.is_symlink():
            state.append((relative, "symlink", os.readlink(path)))
        elif path.is_file():
            state.append((
                relative,
                "file",
                path.stat().st_size,
                digest(path.read_bytes()),
            ))
        else:
            state.append((relative, "directory"))
    return state


class ShellPackInventoryTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.base = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def probe(self, *roots):
        return inventory([fwd(root) for root in roots], host_api_max=2)

    # -- sound and broken packs ------------------------------------------

    def test_one_sound_pack_is_verified_and_reported(self):
        root, document = build_pack(self.base, "user")
        result = self.probe(root)
        self.assertIsInstance(result, PackInventory)
        self.assertEqual(len(result.records), 1)
        record = result.records[0]
        assert_rows(self, (
            ('record.root', self.assertEqual, lambda: record.root, lambda: fwd(root)),
            ('record.status', self.assertIs, lambda: record.status, lambda: PackStatus.PRESENT_VERIFIED),
            ('record.pack_id', self.assertEqual, lambda: record.pack_id, lambda: 'org.example.alpha'),
            ('record.version', self.assertEqual, lambda: record.version, lambda: '1.0.0'),
            ('record.trust', self.assertEqual, lambda: record.trust, lambda: 'third-party'),
            ('record.file_count', self.assertEqual, lambda: record.file_count, lambda: 1),
            ('record.total_bytes', self.assertEqual, lambda: record.total_bytes, lambda: len(QML)),
        ))
        assert_one_rows(self, (
            ('record.refusal_code', self.assertIsNone, lambda: record.refusal_code),
            ('record.offending_path', self.assertIsNone, lambda: record.offending_path),
            ('record.message', self.assertTrue, lambda: record.message),
        ))
        self.assertEqual(result.duplicates, ())

    def test_one_broken_pack_names_digest_mismatch_and_path(self):
        root, _ = build_pack(self.base, "user")
        (root / "ui" / "Main.qml").write_bytes(b"tampered")
        record = self.probe(root).records[0]
        assert_rows(self, (
            ('record.status', self.assertIs, lambda: record.status, lambda: PackStatus.PRESENT_UNVERIFIED),
            ('record.refusal_code', self.assertEqual, lambda: record.refusal_code, lambda: 'INSTALL_VERIFY_DIGEST'),
            ('record.offending_path', self.assertEqual, lambda: record.offending_path, lambda: 'ui/Main.qml'),
            ('record.pack_id', self.assertEqual, lambda: record.pack_id, lambda: 'org.example.alpha'),
            ('record.version', self.assertEqual, lambda: record.version, lambda: '1.0.0'),
        ))
        self.assertFalse(record.offending_path.startswith("/"))
        self.assertNotIn(":", record.offending_path)

    def test_missing_declared_file_is_named(self):
        root, _ = build_pack(self.base, "user")
        (root / "ui" / "Main.qml").unlink()
        record = self.probe(root).records[0]
        assert_rows(self, (
            ('record.status', self.assertIs, lambda: record.status, lambda: PackStatus.PRESENT_UNVERIFIED),
            ('record.refusal_code', self.assertEqual, lambda: record.refusal_code, lambda: "INSTALL_VERIFY_MISSING"),
            ('record.offending_path', self.assertEqual, lambda: record.offending_path, lambda: "ui/Main.qml"),
        ))

    def test_extra_unowned_file_is_named(self):
        root, _ = build_pack(self.base, "user")
        (root / "ui" / "Extra.qml").write_bytes(CARD)
        record = self.probe(root).records[0]
        assert_rows(self, (
            ('record.status', self.assertIs, lambda: record.status, lambda: PackStatus.PRESENT_UNVERIFIED),
            ('record.refusal_code', self.assertEqual, lambda: record.refusal_code, lambda: "INSTALL_VERIFY_EXTRA"),
            ('record.offending_path', self.assertEqual, lambda: record.offending_path, lambda: "ui/Extra.qml"),
        ))

    @unittest.skipUnless(os.name == "posix", "POSIX mode bits required")
    def test_changed_mode_is_refused(self):
        root, _ = build_pack(self.base, "user")
        os.chmod(root / "ui" / "Main.qml", 0o600)
        record = self.probe(root).records[0]
        assert_rows(self, (
            ('record.status', self.assertIs, lambda: record.status, lambda: PackStatus.PRESENT_UNVERIFIED),
            ('record.refusal_code', self.assertEqual, lambda: record.refusal_code, lambda: "INSTALL_VERIFY_MODE"),
            ('record.offending_path', self.assertEqual, lambda: record.offending_path, lambda: "ui/Main.qml"),
        ))

    # -- several roots and duplicates ------------------------------------

    def test_two_roots_with_the_same_pack_are_both_listed_and_marked(self):
        user, _ = build_pack(self.base, "user")
        system, _ = build_pack(self.base, "system")
        result = self.probe(user, system)
        self.assertEqual(len(result.records), 2)
        self.assertEqual(
            [record.root for record in result.records], sorted([fwd(user), fwd(system)])
        )
        self.assertTrue(all(
            record.status is PackStatus.PRESENT_VERIFIED
            for record in result.records
        ))
        self.assertEqual(len(result.duplicates), 1)
        duplicate = result.duplicates[0]
        assert_rows(self, (
            ('duplicate', self.assertIsInstance, lambda: duplicate, lambda: DuplicatePack),
            ('duplicate.pack_id', self.assertEqual, lambda: duplicate.pack_id, lambda: 'org.example.alpha'),
            ('duplicate.version', self.assertEqual, lambda: duplicate.version, lambda: '1.0.0'),
            ('duplicate.roots', self.assertEqual, lambda: duplicate.roots, lambda: tuple(sorted([fwd(user), fwd(system)]))),
        ))

    def test_three_roots_with_different_packs_have_no_duplicate(self):
        alpha, _ = build_pack(self.base, "a", pack_id="org.example.alpha")
        beta, _ = build_pack(self.base, "b", pack_id="org.example.beta")
        gamma, _ = build_pack(self.base, "c", pack_id="org.example.gamma")
        result = self.probe(gamma, alpha, beta)
        assert_rows(self, (
            ('len(result.records)', self.assertEqual, lambda: len(result.records), lambda: 3),
            ('[record.pack_id for record in result.records]', self.assertEqual, lambda: [record.pack_id for record in result.records], lambda: ["org.example.alpha", "org.example.beta", "org.example.gamma"]),
            ('result.duplicates', self.assertEqual, lambda: result.duplicates, lambda: ()),
        ))

    def test_same_id_with_a_different_version_is_not_a_duplicate(self):
        one, _ = build_pack(self.base, "one", version="1.0.0")
        two, _ = build_pack(self.base, "two", version="2.0.0")
        result = self.probe(one, two)
        assert_rows(self, (
            ('len(result.records)', self.assertEqual, lambda: len(result.records), lambda: 2),
            ('sorted(record.version for record in result.records)', self.assertEqual, lambda: sorted(record.version for record in result.records), lambda: ["1.0.0", "2.0.0"]),
            ('result.duplicates', self.assertEqual, lambda: result.duplicates, lambda: ()),
        ))

    def test_same_pack_at_three_roots_is_one_duplicate_with_three_roots(self):
        roots = [
            build_pack(self.base, name)[0]
            for name in ("user", "system", "experimental")
        ]
        result = self.probe(*roots)
        assert_rows(self, (
            ('len(result.duplicates)', self.assertEqual, lambda: len(result.duplicates), lambda: 1),
            ('result.duplicates[0].roots', self.assertEqual, lambda: result.duplicates[0].roots, lambda: tuple(sorted(map(fwd, roots)))),
            ('len(result.duplicates[0].roots)', self.assertEqual, lambda: len(result.duplicates[0].roots), lambda: 3),
        ))

    def test_a_broken_copy_still_participates_in_duplicate_reporting(self):
        sound, _ = build_pack(self.base, "sound")
        broken, _ = build_pack(self.base, "broken")
        (broken / "ui" / "Main.qml").write_bytes(b"tampered")
        result = self.probe(sound, broken)
        self.assertEqual(len(result.duplicates), 1)
        self.assertEqual(len(result.duplicates[0].roots), 2)
        statuses = {record.status for record in result.records}
        self.assertEqual(
            statuses,
            {PackStatus.PRESENT_VERIFIED, PackStatus.PRESENT_UNVERIFIED},
        )

    def test_duplicates_are_ordered_by_pack_id_then_version(self):
        for name, pack_id, version in (
            ("z", "org.example.zeta", "1.0.0"),
            ("a", "org.example.alpha", "2.0.0"),
            ("a2", "org.example.alpha", "1.0.0"),
        ):
            build_pack(self.base, name + "1", pack_id=pack_id, version=version)
            build_pack(self.base, name + "2", pack_id=pack_id, version=version)
        result = inventory(
            [fwd(path) for path in sorted(self.base.iterdir())],
            host_api_max=2,
        )
        self.assertEqual(
            [(item.pack_id, item.version) for item in result.duplicates],
            [
                ("org.example.alpha", "1.0.0"),
                ("org.example.alpha", "2.0.0"),
                ("org.example.zeta", "1.0.0"),
            ],
        )

    # -- root shape ------------------------------------------------------

    def test_a_root_that_does_not_exist_is_absent(self):
        missing = self.base / "missing"
        result = self.probe(missing)
        self.assertEqual(len(result.records), 1)
        record = result.records[0]
        self.assertEqual(record.root, fwd(missing))
        self.assertIs(record.status, PackStatus.ABSENT)
        self.assertIsNone(record.pack_id)
        self.assertEqual(record.file_count, 0)
        self.assertEqual(record.total_bytes, 0)
        self.assertIsNone(record.refusal_code)

    def test_a_root_that_is_a_file_is_unreadable(self):
        path = self.base / "not-a-directory"
        path.write_bytes(b"x")
        record = self.probe(path).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_BUT_UNREADABLE)
        self.assertEqual(record.refusal_code, ProbeReason.ROOT_NOT_DIRECTORY.value)

    def test_a_symlinked_root_is_refused_without_following_it(self):
        target, _ = build_pack(self.base, "real")
        link = self.base / "linked"
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available")
        record = self.probe(link).records[0]
        assert_rows(self, (
            ('record.status', self.assertIs, lambda: record.status, lambda: PackStatus.PRESENT_BUT_UNREADABLE),
            ('record.refusal_code', self.assertEqual, lambda: record.refusal_code, lambda: ProbeReason.ROOT_SYMLINK.value),
            ('record.file_count', self.assertEqual, lambda: record.file_count, lambda: 0),
        ))

    def test_empty_root_list_is_an_empty_inventory(self):
        result = inventory([], host_api_max=2)
        self.assertEqual(result.records, ())
        self.assertEqual(result.duplicates, ())

    def test_the_same_root_twice_yields_one_record(self):
        root, _ = build_pack(self.base, "user")
        result = self.probe(root, root)
        self.assertEqual(len(result.records), 1)

    # -- bounds and caller errors ---------------------------------------

    # One row per former sibling method; the label is that method's name and the
    # row body is that method's own call with the differing roots bound.
    CALLER_ERROR_ROWS = (
        # label, roots argument that the caller should not have passed
        ('test_more_than_the_root_bound_is_refused_before_probing',
         lambda t: [fwd(t.base / ("root-%02d" % index))
                    for index in range(MAX_ROOTS + 1)]),
        ('test_a_non_absolute_root_is_a_caller_error',
         lambda t: ["relative/path"]),
        ('test_a_root_with_a_parent_segment_is_a_caller_error',
         lambda t: ["/tmp/../etc"]),
        ('test_a_root_that_is_not_a_string_is_a_caller_error',
         lambda t: [42]),
        ('test_a_string_is_not_accepted_as_a_root_list',
         lambda t: "/tmp/one"),
    )

    def test_caller_error_rows(self):
        for label, roots in self.CALLER_ERROR_ROWS:
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    inventory(roots(self), host_api_max=2)

    def test_exactly_the_root_bound_is_accepted(self):
        roots = [fwd(self.base / ("root-%02d" % index)) for index in range(MAX_ROOTS)]
        result = inventory(roots, host_api_max=2)
        self.assertEqual(len(result.records), MAX_ROOTS)
        self.assertTrue(all(
            record.status is PackStatus.ABSENT for record in result.records
        ))

    def test_host_api_max_must_be_a_plain_integer_in_range(self):
        for value in (0, -1, 10_001, True, 2.0, "2"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    inventory([], host_api_max=value)

    def test_pack_bound_is_at_least_the_root_bound(self):
        self.assertGreaterEqual(MAX_PACKS, MAX_ROOTS)

    # -- ordering --------------------------------------------------------

    def test_records_are_ordered_by_root_regardless_of_input_order(self):
        names = ["c", "a", "b"]
        roots = [build_pack(self.base, name)[0] for name in names]
        forward = self.probe(*roots).records
        backward = self.probe(*reversed(roots)).records
        self.assertEqual([record.root for record in forward], sorted(map(fwd, roots)))
        self.assertEqual(forward, backward)

    def test_two_runs_return_the_same_records_and_duplicates(self):
        one, _ = build_pack(self.base, "one", pack_id="org.example.alpha")
        two, _ = build_pack(self.base, "two", pack_id="org.example.alpha")
        three, _ = build_pack(
            self.base, "three", pack_id="org.example.beta", version="2.0.0"
        )
        first = self.probe(three, one, two)
        second = self.probe(one, two, three)
        self.assertEqual(first.as_dict(), second.as_dict())
        self.assertEqual(
            json.dumps(first.as_dict()),
            json.dumps(second.as_dict()),
        )

    # -- journal and manifest acquisition -------------------------------

    def test_missing_journal_is_unreadable(self):
        root, _ = build_pack(self.base, "user")
        Path(str(root) + ".journal").unlink()
        record = self.probe(root).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_BUT_UNREADABLE)
        self.assertEqual(
            record.refusal_code, ProbeReason.MANIFEST_UNAVAILABLE.value
        )

    def test_malformed_journal_is_unreadable(self):
        root, _ = build_pack(self.base, "user")
        Path(str(root) + ".journal").write_text("{not json", encoding="utf-8")
        record = self.probe(root).records[0]
        self.assertEqual(record.refusal_code, ProbeReason.JOURNAL_MALFORMED.value)

    def test_journal_with_an_unsupported_version_is_unreadable(self):
        root, document = build_pack(self.base, "user")
        journal = Path(str(root) + ".journal")
        journal.write_text(json.dumps({
            "journal_version": 2,
            "install_root": fwd(root),
            "manifest": document,
        }), encoding="utf-8")
        record = self.probe(root).records[0]
        self.assertEqual(record.refusal_code, ProbeReason.JOURNAL_MALFORMED.value)

    def test_journal_without_a_manifest_is_unreadable(self):
        root, _ = build_pack(self.base, "user")
        Path(str(root) + ".journal").write_text(json.dumps({
            "journal_version": 1,
            "install_root": fwd(root),
        }), encoding="utf-8")
        record = self.probe(root).records[0]
        self.assertEqual(record.refusal_code, ProbeReason.JOURNAL_MALFORMED.value)

    def test_journal_for_another_root_is_refused(self):
        root, document = build_pack(self.base, "user")
        write_journal(root, document, install_root=self.base / "elsewhere")
        record = self.probe(root).records[0]
        self.assertEqual(
            record.refusal_code, ProbeReason.MANIFEST_FOREIGN_ROOT.value
        )

    def test_oversized_journal_is_refused_before_parsing(self):
        root, _ = build_pack(self.base, "user")
        Path(str(root) + ".journal").write_bytes(
            b"{" + b"x" * MAX_JOURNAL_BYTES + b"}"
        )
        record = self.probe(root).records[0]
        self.assertEqual(record.refusal_code, ProbeReason.JOURNAL_TOO_LARGE.value)

    def test_symlinked_journal_is_never_followed(self):
        root, document = build_pack(self.base, "user")
        journal = Path(str(root) + ".journal")
        real = self.base / "journal-elsewhere"
        real.write_text(json.dumps({
            "journal_version": 1,
            "install_root": fwd(root),
            "manifest": document,
        }), encoding="utf-8")
        journal.unlink()
        try:
            os.symlink(real, journal)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available")
        record = self.probe(root).records[0]
        self.assertEqual(record.refusal_code, ProbeReason.MANIFEST_UNSAFE.value)

    def test_manifest_with_a_missing_field_is_unverified(self):
        root, _ = build_pack(self.base, "user")
        Path(str(root) + ".journal").write_text(json.dumps({
            "journal_version": 1,
            "install_root": fwd(root),
            "manifest": {"id": "org.example.alpha"},
        }), encoding="utf-8")
        record = self.probe(root).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_UNVERIFIED)
        self.assertEqual(record.refusal_code, "MISSING_FIELD")
        self.assertIsNone(record.pack_id)
        self.assertEqual(record.file_count, 0)

    def test_oversized_manifest_is_unreadable(self):
        root, document = build_pack(self.base, "user")
        document["padding"] = "x" * 70_000
        write_journal(root, document)
        record = self.probe(root).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_BUT_UNREADABLE)
        self.assertEqual(record.refusal_code, ProbeReason.MANIFEST_TOO_LARGE.value)

    # -- tree bounds and symlinks ---------------------------------------

    def test_a_symlink_inside_the_tree_is_refused_and_not_followed(self):
        root, _ = build_pack(self.base, "user")
        outside = self.base / "outside.bin"
        outside.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
        link = root / "ui" / "Link.qml"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available")
        record = self.probe(root).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_UNVERIFIED)
        self.assertEqual(record.refusal_code, "INSTALL_VERIFY_EXTRA")
        self.assertEqual(record.offending_path, "ui/Link.qml")
        # If the target had been followed, FILE_TOO_LARGE would have won.
        self.assertNotEqual(record.refusal_code, ProbeReason.FILE_TOO_LARGE.value)

    def test_unsupported_tree_path_is_unreadable(self):
        root, _ = build_pack(self.base, "user")
        (root / "ui" / "Bad Name.qml").write_bytes(CARD)
        record = self.probe(root).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_BUT_UNREADABLE)
        self.assertEqual(record.refusal_code, ProbeReason.PATH_UNSUPPORTED.value)

    def test_file_count_bound_is_enforced(self):
        files = [
            ("ui/File%03d.qml" % index, CARD, 0o644)
            for index in range(MAX_FILES)
        ]
        root, _ = build_pack(self.base, "user", files=files)
        (root / "ui" / "Extra.qml").write_bytes(CARD)
        record = self.probe(root).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_BUT_UNREADABLE)
        self.assertEqual(
            record.refusal_code, ProbeReason.FILE_COUNT_EXCEEDED.value
        )
        self.assertIsNotNone(record.offending_path)

    def test_single_file_size_bound_is_enforced(self):
        large = b"x" * (MAX_FILE_BYTES + 1)
        root, _ = build_pack(
            self.base, "user", files=[("ui/Main.qml", large, 0o644)]
        )
        record = self.probe(root).records[0]
        assert_rows(self, (
            ('record.status', self.assertIs, lambda: record.status, lambda: PackStatus.PRESENT_BUT_UNREADABLE),
            ('record.refusal_code', self.assertEqual, lambda: record.refusal_code, lambda: ProbeReason.FILE_TOO_LARGE.value),
            ('record.offending_path', self.assertEqual, lambda: record.offending_path, lambda: "ui/Main.qml"),
        ))

    def test_total_size_bound_is_enforced(self):
        files = [
            ("ui/Part%d.qml" % index, b"x" * 1_000_000, 0o644)
            for index in range(9)
        ]
        root, _ = build_pack(self.base, "user", files=files)
        record = self.probe(root).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_BUT_UNREADABLE)
        self.assertEqual(record.refusal_code, ProbeReason.PACK_TOO_LARGE.value)

    def test_tree_depth_bound_is_enforced(self):
        parts = ["d%d" % index for index in range(34)]
        relative = "/".join(parts + ["Main.qml"])
        root, _ = build_pack(
            self.base, "user", files=[(relative, QML, 0o644)]
        )
        record = self.probe(root).records[0]
        self.assertIs(record.status, PackStatus.PRESENT_BUT_UNREADABLE)
        self.assertEqual(record.refusal_code, ProbeReason.TREE_TOO_DEEP.value)

    # -- no side effects -------------------------------------------------

    def test_inventory_writes_nothing_and_leaves_the_tree_identical(self):
        root, _ = build_pack(self.base, "user")
        build_pack(self.base, "system", pack_id="org.example.beta")
        before = snapshot(self.base)
        result = inventory(
            [fwd(root), fwd(self.base / "system")], host_api_max=2
        )
        self.assertEqual(len(result.records), 2)
        self.assertEqual(snapshot(self.base), before)

    def test_source_has_no_write_process_or_network_call(self):
        source_path = (
            Path(__file__).resolve().parents[1]
            / "canopy_features"
            / "shellpack"
            / "inventory.py"
        )
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        banned_modules = {"subprocess", "socket", "random", "time", "datetime"}
        banned_attributes = {
            "system", "popen", "remove", "unlink", "rename", "replace",
            "mkdir", "makedirs", "rmdir", "chmod", "chown", "truncate",
            "symlink", "link", "write",
        }
        banned_calls = {"open", "exec", "eval", "compile", "__import__"}

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name.split(".")[0], banned_modules)
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn(
                    (node.module or "").split(".")[0], banned_modules
                )
            elif isinstance(node, ast.Call):
                function = node.func
                if isinstance(function, ast.Name):
                    self.assertNotIn(function.id, banned_calls)
                    self.assertNotEqual(function.id, "open")
                elif isinstance(function, ast.Attribute):
                    if (
                        isinstance(function.value, ast.Name)
                        and function.value.id == "os"
                    ):
                        self.assertNotIn(function.attr, banned_attributes)
                    rendered = ast.unparse(node)
                    if rendered.startswith("os.open("):
                        self.assertIn("O_RDONLY", rendered)
                        for flag in (
                            "O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC",
                            "O_APPEND",
                        ):
                            self.assertNotIn(flag, rendered)

        self.assertNotIn("subprocess.", source)

    def test_inventory_reuses_the_probe_instead_of_copying_it(self):
        from canopy_features.shellpack import host as host_module
        from canopy_features.shellpack import inventory as inventory_module

        assert_rows(self, (
            ('inventory_module.probe', self.assertIs, lambda: inventory_module.probe, lambda: host_module.probe),
            ('inventory_module.PackStatus', self.assertIs, lambda: inventory_module.PackStatus, lambda: host_module.PackStatus),
            ('inventory_module.ProbeReason', self.assertIs, lambda: inventory_module.ProbeReason, lambda: host_module.ProbeReason),
        ))
        for name in (
            "_scan",
            "_read_bounded",
            "_manifest_from_journal",
            "_first_offending_path",
            "_digest_file",
            "_hash_tree",
        ):
            self.assertFalse(hasattr(inventory_module, name), name)

    def test_records_and_duplicates_are_json_safe(self):
        root, _ = build_pack(self.base, "user")
        second, _ = build_pack(self.base, "system")
        payload = self.probe(root, second).as_dict()
        encoded = json.dumps(payload)
        assert_rows(self, (
            ('"present-verified"', self.assertIn, lambda: "present-verified", lambda: encoded),
            ('"duplicates"', self.assertIn, lambda: "duplicates", lambda: payload),
            ('"records"', self.assertIn, lambda: "records", lambda: payload),
        ))

    def test_record_is_a_frozen_dataclass(self):
        root, _ = build_pack(self.base, "user")
        record = self.probe(root).records[0]
        self.assertIsInstance(record, PackRecord)
        with self.assertRaises(Exception):
            record.status = PackStatus.ABSENT


if __name__ == "__main__":
    unittest.main()
