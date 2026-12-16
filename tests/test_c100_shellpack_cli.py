"""Contract tests for the Shell Pack command line.

The loader tests prove the decisions, the installer tests prove the writes and
the host tests prove the report. These prove the last mile: a person at a
terminal can ask four verbs, read one fact per line in a fixed order, and get
a non-zero exit whenever the answer is a refusal. Nothing here asserts an exit
code without also asserting the lines it printed.
"""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from canopy_features.shellpack import cli
from tests.subtest_tables_support import forbid_each, require_each, require_values

QML, CARD, PACK_ID, VERSION = (
    b"import QtQuick 2.15\nItem {}\n",
    b"import QtQuick\nRectangle {}\n",
    "org.example.shell.demo",
    "1.0.0",
)

STATE_KEYS = {
    "verb",
    "status",
    "pack_id",
    "version",
    "api_minimum",
    "trust",
    "file_count",
    "total_bytes",
    "refusal_code",
    "offending_path",
    "declares_executable_qml",
    "message",
}
INSTALL_KEYS = {
    "verb",
    "ok",
    "outcome",
    "pack",
    "version",
    "status",
    "files",
    "bytes",
    "refusal",
    "reason",
    "path",
    "journal",
    "applied",
    "message",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ShellPackCliTests(unittest.TestCase):
    """Shared fixture: a real pack root, a real target and real temporary files."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory(
            prefix="canopy-cli-", ignore_cleanup_errors=True
        )
        self.addCleanup(self._temporary.cleanup)
        self.base = Path(self._temporary.name)
        self.pack = self.base / "pack"
        self.pack.mkdir()
        self.target, self.files = (
            self.base / "pool" / PACK_ID / VERSION,
            {"ui/Main.qml": QML, "ui/widgets/Card.qml": CARD},
        )
        self.modes = {path: "0644" for path in self.files}

    # -- fixtures ---------------------------------------------------------

    def write_pack(self, files=None) -> None:
        for relative, data in (files or self.files).items():
            target = self.pack / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    def manifest_document(
        self,
        *,
        files=None,
        modes=None,
        trust="third-party",
        api_minimum=1,
        digests=None,
    ) -> dict:
        files, modes = files or self.files, modes or self.modes
        digests = digests or {}
        return {
            "id": PACK_ID,
            "version": VERSION,
            "api_minimum": api_minimum,
            "trust": trust,
            "files": [
                {
                    "path": relative,
                    "sha256": digests.get(relative, digest(data)),
                    "mode": modes[relative],
                }
                for relative, data in files.items()
            ],
        }

    def write_manifest(self, document: dict) -> None:
        (self.pack / cli.MANIFEST_NAME).write_text(
            json.dumps(document), encoding="utf-8"
        )

    def make_pack(self, document=None, files=None) -> dict:
        document = document or self.manifest_document()
        self.write_pack(files)
        self.write_manifest(document)
        return document

    def write_journal(self, document: dict, root: Path) -> Path:
        """A journal shaped like the installer's, for states it cannot create."""
        journal = Path(str(root) + ".journal")
        journal_document = {
            "journal_version": 1,
            "pack_id": document["id"],
            "version": document["version"],
            "install_root": root.as_posix(),
            "staging_root": str(root) + ".staging",
            "pack_root": self.pack.as_posix(),
            "journal_path": journal.as_posix(),
            "state": "committed",
            "seq": 3,
            "mode_enforced": os.name == "posix",
            "applied": [item["path"] for item in document["files"]],
            "pending": None,
            "pending_kind": None,
            "manifest": document,
        }
        journal.write_text(json.dumps(journal_document), encoding="utf-8")
        return journal

    def write_recovery_journal(self, document: dict, root: Path, state: str) -> Path:
        """A version-2 journal for a state the installer can only find on disk."""
        journal = Path(str(root) + ".journal")
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal_document = {
            "journal_version": 2,
            "pack_id": document["id"],
            "version": document["version"],
            "install_root": root.as_posix(),
            "staging_root": str(root) + ".staging",
            "pack_root": self.pack.as_posix(),
            "journal_path": journal.as_posix(),
            "state": state,
            "seq": 3,
            "mode_enforced": os.name == "posix",
            "applied": [item["path"] for item in document["files"]],
            "pending": None,
            "pending_kind": None,
            "tree_digest": None,
            "manifest": document,
        }
        journal.write_text(json.dumps(journal_document), encoding="utf-8")
        return journal

    def install(self, *, trust="third-party", document=None) -> tuple:
        self.make_pack(document)
        return self.run_cli(
            "install",
            str(self.pack),
            str(self.target),
            "--trust",
            trust,
        )

    def run_cli(self, *argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = cli.main(list(argv))
            except SystemExit as exit_code:
                code = exit_code.code
        return code, stdout.getvalue(), stderr.getvalue()

    def assert_rows(self, output: str, expected: list) -> None:
        self.assertEqual(output.splitlines(), expected, output)

    def assert_clean(self, output: str, error: str) -> None:
        self.assertNotIn("\x1b", output)
        self.assertNotIn("Traceback", error)
        for line in output.splitlines():
            self.assertTrue(line.isascii(), line)
            self.assertTrue(all(ch.isprintable() for ch in line), line)

    def snapshot(self) -> dict:
        state = {}
        for directory, _parents, names in os.walk(self.base.as_posix()):
            for name in names:
                path = Path(directory) / name
                st = path.lstat()
                state[str(path)] = (
                    st.st_mode,
                    st.st_size,
                    st.st_mtime_ns,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
        return state

    # -- status: present, absent, broken ---------------------------------

    def _check_status_verified_prints_every_field_in_order(self):
        code, out, err = self.install()
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 0, err)
        self.assert_rows(out, [
            "status: present-verified",
            "pack: %s" % PACK_ID,
            "version: %s" % VERSION,
            "api: 1",
            "trust: third-party",
            "files: 2",
            "bytes: %d" % (len(QML) + len(CARD)),
            "refusal: -",
            "path: -",
            "message: %s %s verified: 2 file(s), %d bytes"
            % (PACK_ID, VERSION, len(QML) + len(CARD)),
        ])
        self.assert_clean(out, err)

    def _check_status_absent_root_reports_absent_and_does_not_create_it(self):
        code, out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 1, err)
        self.assert_rows(out, [
            "status: absent",
            "pack: -",
            "version: -",
            "api: -",
            "trust: -",
            "files: 0",
            "bytes: 0",
            "refusal: -",
            "path: -",
            "message: no shell pack is installed at this root",
        ])
        self.assertFalse(self.target.exists())
        self.assert_clean(out, err)

    def _check_status_changed_byte_names_the_refusal_code_and_path(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        (self.target / "ui" / "Main.qml").write_bytes(
            QML.replace(b"Item", b"Xtem")
        )
        code, out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 1, err)
        self.assert_rows(out, [
            "status: present-unverified",
            "pack: %s" % PACK_ID,
            "version: %s" % VERSION,
            "api: 1",
            "trust: third-party",
            "files: 2",
            "bytes: %d" % (len(QML) + len(CARD)),
            "refusal: INSTALL_VERIFY_DIGEST",
            "path: ui/Main.qml",
            "message: installed digest differs: ui/Main.qml",
        ])
        self.assert_clean(out, err)

    def _check_status_extra_file_names_the_unowned_path(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        (self.target / "ui" / "Extra.qml").write_bytes(b"extra\n")
        code, out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), (
            "status: present-unverified", "refusal: INSTALL_VERIFY_EXTRA",
            "path: ui/Extra.qml", "files: 3",
        ))
        self.assertIn(
            "message: installed tree has unowned entry ui/Extra.qml",
            out.splitlines(),
        )
        self.assert_clean(out, err)

    def _check_status_missing_file_names_the_owned_path(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        (self.target / "ui" / "widgets" / "Card.qml").unlink()
        code, out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), ("refusal: INSTALL_VERIFY_MISSING", "path: ui/widgets/Card.qml"))
        self.assertIn(
            "message: installed file is missing: ui/widgets/Card.qml",
            out.splitlines(),
        )
        self.assert_clean(out, err)

    def _check_status_api_too_new_is_unverified_without_a_path(self):
        self.write_pack()
        document = self.manifest_document(api_minimum=3)
        self.target.mkdir(parents=True)
        for relative, data in self.files.items():
            installed = self.target / relative
            installed.parent.mkdir(parents=True, exist_ok=True)
            installed.write_bytes(data)
        self.write_journal(document, self.target)
        code, out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), (
            "status: present-unverified", "api: 3", "refusal: API_TOO_NEW", "path: -",
        ))
        self.assertIn(
            "message: prepared pack needs API 3 but host maximum is 2",
            out.splitlines(),
        )
        self.assert_clean(out, err)

    def _check_status_missing_manifest_is_unreadable_and_named(self):
        self.target.mkdir(parents=True)
        (self.target / "ui").mkdir()
        (self.target / "ui" / "Main.qml").write_bytes(QML)
        code, out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 1, err)
        self.assert_rows(out, [
            "status: present-but-unreadable",
            "pack: -",
            "version: -",
            "api: -",
            "trust: -",
            "files: 0",
            "bytes: 0",
            "refusal: MANIFEST_UNAVAILABLE",
            "path: -",
            "message: no install journal attests a manifest for this root",
        ])
        self.assert_clean(out, err)

    def _check_status_root_is_a_file_is_unreadable(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"not a directory")
        code, out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), (
            "status: present-but-unreadable", "refusal: ROOT_NOT_DIRECTORY",
        ))
        self.assert_clean(out, err)

    def _check_status_never_writes(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        before = self.snapshot()
        code, _out, err = self.run_cli("status", str(self.target))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.snapshot(), before)

    def _check_status_json_is_one_object(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("status", str(self.target), "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(set(payload), STATE_KEYS)
        require_values(self, payload, (("verb", "status"), ("status", "present-verified"), ("file_count", 2)))
        self.assertEqual(payload["pack_id"], PACK_ID)
        self.assertEqual(payload["total_bytes"], len(QML) + len(CARD))
        self.assertIsNone(payload["refusal_code"])
        self.assertIsNone(payload["offending_path"])
        self.assertEqual(len(out.splitlines()), 1)
        self.assert_clean(out, err)

    # -- verify: the same record as a gate -------------------------------

    def _check_verify_verified_pack_exits_zero_with_the_same_record(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("verify", str(self.target))
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[0], "status: present-verified")
        self.assertEqual(len(out.splitlines()), 10)
        self.assert_clean(out, err)

    def _check_verify_changed_byte_exits_one_and_prints_the_record(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        (self.target / "ui" / "Main.qml").write_bytes(
            QML.replace(b"Item", b"Xtem")
        )
        code, out, err = self.run_cli("verify", str(self.target))
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), (
            "status: present-unverified", "refusal: INSTALL_VERIFY_DIGEST",
            "path: ui/Main.qml",
        ))
        self.assert_clean(out, err)

    def _check_verify_absent_root_exits_one(self):
        code, out, err = self.run_cli("verify", str(self.target))
        self.assertEqual(code, 1, err)
        self.assertIn("status: absent", out.splitlines())
        self.assert_clean(out, err)

    def _check_verify_extra_file_exits_one(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        (self.target / "ui" / "Extra.qml").write_bytes(b"extra\n")
        code, out, err = self.run_cli("verify", str(self.target))
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), ("refusal: INSTALL_VERIFY_EXTRA", "path: ui/Extra.qml"))
        self.assert_clean(out, err)

    def _check_verify_api_too_new_exits_one(self):
        self.write_pack()
        self.target.mkdir(parents=True)
        for relative, data in self.files.items():
            installed = self.target / relative
            installed.parent.mkdir(parents=True, exist_ok=True)
            installed.write_bytes(data)
        self.write_journal(self.manifest_document(api_minimum=3), self.target)
        code, out, err = self.run_cli("verify", str(self.target))
        self.assertEqual(code, 1, err)
        self.assertIn("refusal: API_TOO_NEW", out.splitlines())
        self.assert_clean(out, err)

    def _check_verify_missing_manifest_exits_one(self):
        self.target.mkdir(parents=True)
        code, out, err = self.run_cli("verify", str(self.target))
        self.assertEqual(code, 1, err)
        self.assertIn("refusal: MANIFEST_UNAVAILABLE", out.splitlines())
        self.assert_clean(out, err)

    def _check_verify_json_shape_on_success_and_failure(self):
        code, _out, err = self.install()
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("verify", str(self.target), "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(set(payload), STATE_KEYS)
        self.assertEqual(payload["verb"], "verify")
        self.assertEqual(payload["status"], "present-verified")

        (self.target / "ui" / "Main.qml").write_bytes(b"short\n")
        code, out, err = self.run_cli("verify", str(self.target), "--json")
        self.assertEqual(code, 1, err)
        payload = json.loads(out)
        self.assertEqual(payload["status"], "present-unverified")
        self.assertEqual(payload["refusal_code"], "INSTALL_VERIFY_DIGEST")
        self.assertEqual(payload["offending_path"], "ui/Main.qml")
        self.assertEqual(len(out.splitlines()), 1)

    # -- install ---------------------------------------------------------

    def _check_install_success_prints_journal_and_resulting_state(self):
        code, out, err = self.install()
        self.assertEqual(code, 0, err)
        journal = self.target.as_posix() + ".journal"
        self.assert_rows(out, [
            "outcome: INSTALLED",
            "pack: %s" % PACK_ID,
            "version: %s" % VERSION,
            "status: present-verified",
            "files: 2",
            "bytes: %d" % (len(QML) + len(CARD)),
            "refusal: -",
            "reason: -",
            "path: -",
            "journal: %s" % journal,
            "applied: 2",
            "message: installed %s %s (2 file(s))" % (PACK_ID, VERSION),
        ])
        self.assertTrue(Path(journal).is_file())
        self.assert_clean(out, err)

    def _check_install_then_status_then_verify_all_exit_zero(self):
        code, out, err = self.install()
        self.assertEqual(code, 0, err)
        status_code, status_out, status_err = self.run_cli(
            "status", str(self.target)
        )
        verify_code, verify_out, verify_err = self.run_cli(
            "verify", str(self.target)
        )
        self.assertEqual(status_code, 0, status_err)
        self.assertEqual(verify_code, 0, verify_err)
        self.assertIn("status: present-verified", status_out.splitlines())
        self.assertIn("status: present-verified", verify_out.splitlines())

    def _check_install_missing_manifest_is_a_named_refusal(self):
        self.write_pack()
        code, out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 1, err)
        self.assert_rows(out, [
            "outcome: REFUSED",
            "refusal: MANIFEST_UNAVAILABLE",
            "path: manifest.json",
            "message: pack root has no manifest.json",
        ])
        self.assertFalse(self.target.exists())
        self.assert_clean(out, err)

    def _check_install_missing_pack_root_is_a_named_refusal(self):
        missing = self.base / "no-such-pack"
        code, out, err = self.run_cli(
            "install", str(missing), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), ("refusal: PACK_ROOT_UNAVAILABLE", "path: -"))
        self.assert_clean(out, err)

    def _check_install_existing_target_reports_code_and_absolute_path(self):
        self.make_pack()
        self.target.mkdir(parents=True)
        code, out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), ("outcome: REFUSED", "refusal: TARGET_EXISTS"))
        self.assertIn("path: %s" % self.target.as_posix(), out.splitlines())
        self.assertIn(
            "message: install root already exists: %s"
            % self.target.as_posix(),
            out.splitlines(),
        )
        self.assert_clean(out, err)

    def _check_install_api_too_new_refuses_with_both_codes(self):
        document = self.manifest_document(api_minimum=3)
        self.make_pack(document)
        code, out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), ("refusal: LOADER_REFUSED", "reason: API_TOO_NEW", "path: -"))
        self.assertIn(
            "message: pack needs API 3 but host maximum is 2", out.splitlines()
        )
        self.assertFalse(self.target.exists())
        self.assert_clean(out, err)

    def _check_install_digest_mismatch_names_the_offending_path(self):
        document = self.manifest_document(
            digests={"ui/Main.qml": "0" * 64}
        )
        self.make_pack(document)
        code, out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 1, err)
        require_each(self, out.splitlines(), (
            "refusal: LOADER_REFUSED", "reason: DIGEST_MISMATCH", "path: ui/Main.qml",
        ))
        self.assertIn(
            "message: digest mismatch for ui/Main.qml", out.splitlines()
        )
        self.assertFalse(self.target.exists())
        self.assert_clean(out, err)

    def _check_install_provenance_contradiction_is_refused(self):
        document = self.manifest_document(trust="first-party")
        self.make_pack(document)
        code, out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 1, err)
        self.assertIn(
            "refusal: PROVENANCE_CONTRADICTS_DECLARATION", out.splitlines()
        )
        self.assertIn(
            "message: manifest claims first-party but provenance is third-party",
            out.splitlines(),
        )
        self.assertFalse(self.target.exists())
        self.assert_clean(out, err)

    def _check_install_executable_qml_from_third_party_is_refused(self):
        modes = {"ui/Main.qml": "0755", "ui/widgets/Card.qml": "0644"}
        document = self.manifest_document(modes=modes)
        self.make_pack(document)
        code, out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 1, err)
        self.assertIn("refusal: EXECUTABLE_QML_UNVERIFIED", out.splitlines())
        self.assertIn(
            "message: pack ships executable QML but provenance is third-party",
            out.splitlines(),
        )
        self.assertFalse(self.target.exists())
        self.assert_clean(out, err)

    def _check_install_first_party_executable_qml_succeeds(self):
        modes = {"ui/Main.qml": "0755", "ui/widgets/Card.qml": "0644"}
        document = self.manifest_document(modes=modes, trust="first-party")
        code, out, err = self.install(trust="first-party", document=document)
        self.assertEqual(code, 0, err)
        self.assertIn("status: present-verified", out.splitlines())
        code, out, err = self.run_cli("verify", str(self.target))
        self.assertEqual(code, 0, err)
        self.assert_clean(out, err)

    def _check_install_refusal_prints_no_stack_trace(self):
        self.make_pack()
        self.target.mkdir(parents=True)
        code, _out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        self.assertEqual(err, "")

    def _check_install_json_flag_before_positionals(self):
        self.make_pack()
        code, out, err = self.run_cli(
            "install", "--json", str(self.pack), str(self.target),
            "--trust", "third-party",
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(set(payload), INSTALL_KEYS)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(out.splitlines()), 1)

    def _check_install_json_shape(self):
        self.make_pack()
        code, out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party", "--json",
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(set(payload), INSTALL_KEYS)
        require_values(self, payload, (
            ("verb", "install"),
            ("outcome", "INSTALLED"),
            ("status", "present-verified"),
        ))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["pack"], PACK_ID)
        self.assertEqual(payload["applied"], ["ui/Main.qml", "ui/widgets/Card.qml"])
        self.assertTrue(payload["journal"].endswith(".journal"))
        self.assertIsNone(payload["refusal"])
        self.assertEqual(len(out.splitlines()), 1)

    def _check_install_json_refusal_shape(self):
        self.make_pack()
        self.target.mkdir(parents=True)
        code, out, err = self.run_cli(
            "install", str(self.pack), str(self.target),
            "--trust", "third-party", "--json",
        )
        self.assertEqual(code, 1, err)
        payload = json.loads(out)
        self.assertEqual(set(payload), INSTALL_KEYS)
        self.assertFalse(payload["ok"])
        require_values(self, payload, (("outcome", "REFUSED"), ("refusal", "TARGET_EXISTS")))
        self.assertEqual(payload["path"], self.target.as_posix())
        self.assertEqual(len(out.splitlines()), 1)

    # -- recover ---------------------------------------------------------

    def _check_recover_refuses_because_no_recovery_entry_point_is_merged(self):
        journal = self.base / "missing.journal"
        code, out, err = self.run_cli("recover", str(journal))
        self.assertEqual(code, 1, err)
        # PR #900 supplies ``recover``, so the CLI now relays the report's own
        # bounded journal-missing sentence instead of its old "no entry point"
        # notice. The refusal code and JSON shape contract are unchanged; only
        # this message is reworded. The test name is historical.
        self.assert_rows(out, [
            "outcome: REFUSED",
            "refusal: RECOVERY_UNAVAILABLE",
            "path: %s" % journal.as_posix(),
            "message: recovery is not available: no journal at %s; nothing to recover"
            % journal.as_posix(),
        ])
        self.assert_clean(out, err)

    def _check_recover_json_shape(self):
        journal = self.base / "missing.journal"
        code, out, err = self.run_cli("recover", str(journal), "--json")
        self.assertEqual(code, 1, err)
        payload = json.loads(out)
        self.assertEqual(
            set(payload),
            {"verb", "ok", "outcome", "refusal", "path", "message"},
        )
        require_values(self, payload, (("verb", "recover"), ("refusal", "RECOVERY_UNAVAILABLE")))
        self.assertFalse(payload["ok"])
        self.assertIn("recovery is not available", payload["message"])
        self.assertEqual(len(out.splitlines()), 1)

    def _check_recover_renders_documented_state_found_and_kept(self):
        journal = self.write_recovery_journal(
            self.manifest_document(), self.target, "removed"
        )
        code, out, err = self.run_cli("recover", str(journal))
        self.assertEqual(code, 1, err)
        rows = out.splitlines()
        self.assertIn("outcome: NOTHING_TO_DO", rows)
        self.assertIn("state_found: removed", rows)
        self.assertIn("kept: 0", rows)
        self.assertIn("message: journal already records a completed removal", rows)
        self.assert_clean(out, err)

    def _check_recover_json_renders_documented_state_found_and_kept(self):
        journal = self.write_recovery_journal(
            self.manifest_document(), self.target, "removed"
        )
        code, out, err = self.run_cli("recover", str(journal), "--json")
        self.assertEqual(code, 1, err)
        payload = json.loads(out)
        self.assertEqual(payload["verb"], "recover")
        self.assertEqual(payload["outcome"], "NOTHING_TO_DO")
        self.assertEqual(payload["state_found"], "removed")
        self.assertEqual(payload["kept"], [])
        self.assertEqual(len(out.splitlines()), 1)

    # -- argument surface ------------------------------------------------

    def _check_source_imports_no_shell_and_no_colour_library(self):
        source = Path(cli.__file__).read_text(encoding="utf-8")
        tree, imported = ast.parse(source), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.level == 0
            ):
                imported.add(node.module.split(".")[0])
        self.assertEqual(
            imported - {"__future__", "argparse", "json", "os", "stat", "typing"},
            set(),
        )
        for forbidden in ("subprocess", "shlex", "pty", "termcolor", "colorama"):
            self.assertNotIn(forbidden, imported)
        forbid_each(self, source, ("os.system(", "os.popen("))

    def _check_unknown_verb_exits_two_without_a_traceback(self):
        code, out, err = self.run_cli("frobnicate", str(self.target))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("invalid choice", err)
        self.assertNotIn("Traceback", err)

    def _check_missing_argument_exits_two(self):
        code, out, err = self.run_cli("status")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("required", err)
        self.assertNotIn("Traceback", err)

    def _check_install_missing_install_root_exits_two(self):
        code, _out, err = self.run_cli(
            "install", str(self.pack), "--trust", "third-party"
        )
        self.assertEqual(code, 2, err)
        self.assertIn("required", err)

    def _check_invalid_trust_exits_two(self):
        self.make_pack()
        code, _out, err = self.run_cli(
            "install", str(self.pack), str(self.target), "--trust", "trusted"
        )
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)
        self.assertFalse(self.target.exists())

    def _check_help_lists_all_four_verbs(self):
        code, out, err = self.run_cli("--help")
        self.assertEqual(code, 0, err)
        for verb in ("status", "verify", "install", "recover"):
            self.assertIn(verb, out)
        self.assert_clean(out, err)

    def test_folded_contract_rows(self):
        """PR #900 contract rows; each row re-runs setUp for isolation."""
        for label, check in (
            ("test_help_lists_all_four_verbs", self._check_help_lists_all_four_verbs),
            ("test_install_api_too_new_refuses_with_both_codes", self._check_install_api_too_new_refuses_with_both_codes),
            ("test_install_digest_mismatch_names_the_offending_path", self._check_install_digest_mismatch_names_the_offending_path),
            ("test_install_executable_qml_from_third_party_is_refused", self._check_install_executable_qml_from_third_party_is_refused),
            ("test_install_existing_target_reports_code_and_absolute_path", self._check_install_existing_target_reports_code_and_absolute_path),
            ("test_install_first_party_executable_qml_succeeds", self._check_install_first_party_executable_qml_succeeds),
            ("test_install_json_flag_before_positionals", self._check_install_json_flag_before_positionals),
            ("test_install_json_refusal_shape", self._check_install_json_refusal_shape),
            ("test_install_json_shape", self._check_install_json_shape),
            ("test_install_missing_install_root_exits_two", self._check_install_missing_install_root_exits_two),
            ("test_install_missing_manifest_is_a_named_refusal", self._check_install_missing_manifest_is_a_named_refusal),
            ("test_install_missing_pack_root_is_a_named_refusal", self._check_install_missing_pack_root_is_a_named_refusal),
            ("test_install_provenance_contradiction_is_refused", self._check_install_provenance_contradiction_is_refused),
            ("test_install_refusal_prints_no_stack_trace", self._check_install_refusal_prints_no_stack_trace),
            ("test_install_success_prints_journal_and_resulting_state", self._check_install_success_prints_journal_and_resulting_state),
            ("test_install_then_status_then_verify_all_exit_zero", self._check_install_then_status_then_verify_all_exit_zero),
            ("test_invalid_trust_exits_two", self._check_invalid_trust_exits_two),
            ("test_missing_argument_exits_two", self._check_missing_argument_exits_two),
            ("test_recover_json_shape", self._check_recover_json_shape),
            ("test_recover_json_renders_documented_state_found_and_kept", self._check_recover_json_renders_documented_state_found_and_kept),
            ("test_recover_refuses_because_no_recovery_entry_point_is_merged", self._check_recover_refuses_because_no_recovery_entry_point_is_merged),
            ("test_recover_renders_documented_state_found_and_kept", self._check_recover_renders_documented_state_found_and_kept),
            ("test_source_imports_no_shell_and_no_colour_library", self._check_source_imports_no_shell_and_no_colour_library),
            ("test_status_absent_root_reports_absent_and_does_not_create_it", self._check_status_absent_root_reports_absent_and_does_not_create_it),
            ("test_status_api_too_new_is_unverified_without_a_path", self._check_status_api_too_new_is_unverified_without_a_path),
            ("test_status_changed_byte_names_the_refusal_code_and_path", self._check_status_changed_byte_names_the_refusal_code_and_path),
            ("test_status_extra_file_names_the_unowned_path", self._check_status_extra_file_names_the_unowned_path),
            ("test_status_json_is_one_object", self._check_status_json_is_one_object),
            ("test_status_missing_file_names_the_owned_path", self._check_status_missing_file_names_the_owned_path),
            ("test_status_missing_manifest_is_unreadable_and_named", self._check_status_missing_manifest_is_unreadable_and_named),
            ("test_status_never_writes", self._check_status_never_writes),
            ("test_status_root_is_a_file_is_unreadable", self._check_status_root_is_a_file_is_unreadable),
            ("test_status_verified_prints_every_field_in_order", self._check_status_verified_prints_every_field_in_order),
            ("test_unknown_verb_exits_two_without_a_traceback", self._check_unknown_verb_exits_two_without_a_traceback),
            ("test_verify_absent_root_exits_one", self._check_verify_absent_root_exits_one),
            ("test_verify_api_too_new_exits_one", self._check_verify_api_too_new_exits_one),
            ("test_verify_changed_byte_exits_one_and_prints_the_record", self._check_verify_changed_byte_exits_one_and_prints_the_record),
            ("test_verify_extra_file_exits_one", self._check_verify_extra_file_exits_one),
            ("test_verify_json_shape_on_success_and_failure", self._check_verify_json_shape_on_success_and_failure),
            ("test_verify_missing_manifest_exits_one", self._check_verify_missing_manifest_exits_one),
            ("test_verify_verified_pack_exits_zero_with_the_same_record", self._check_verify_verified_pack_exits_zero_with_the_same_record),
        ):
            with self.subTest(label=label):
                self.setUp()
                check()



if __name__ == "__main__":
    unittest.main()
