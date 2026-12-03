"""Regression tests for the documentation claim register (tools/qa/claim_matrix.py).

Every case builds a throw-away document tree, so the assertions describe the
checker's contract rather than the current docs. The last class runs the seeded
register against the real repository, which is the gate that keeps a doc from
claiming something no test proves.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.qa import claim_matrix  # noqa: E402

DOC = (
    "# Spec\n"
    "\n"
    "Intro prose.\n"
    "\n"
    "| Feature | Proof |\n"
    "|---|---|\n"
    "| Alpha ships. | `tests/test_alpha.py` |\n"
    "| Beta is planned. | none |\n"
)

ALPHA = "Alpha ships."
BETA = "Beta is planned."


def claim(identifier, text, *, document="docs/spec.md", lines=(7, 7), test="tests/test_alpha.py", **extra):
    entry = {
        "id": identifier,
        "claim": text,
        "document": document,
        "lines": list(lines),
        "test": test,
    }
    entry.update(extra)
    return entry


def register(claims, *, spans=((7, 8),), document="docs/spec.md"):
    return {
        "version": 1,
        "documents": {document: {"claim_spans": [list(span) for span in spans]}},
        "claims": claims,
    }


class Fixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "tests").mkdir()
        self.write_doc(DOC)
        self.write_test("test_alpha.py")

    def tearDown(self):
        self._tmp.cleanup()

    def write_doc(self, text, name="spec.md"):
        path = self.root / "docs" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def write_test(self, name, text="import unittest\n"):
        path = self.root / "tests" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def write_register(self, data):
        path = self.root / "register.json"
        path.write_text(json.dumps(data), encoding="utf-8", newline="\n")
        return path

    def check(self, data):
        return claim_matrix.check(self.root, data)

    def codes(self, report):
        return [error["code"] for error in report.errors]

    def clean_register(self):
        return register([
            claim("alpha-ships", ALPHA),
            claim("beta-planned", BETA, lines=(8, 8), test=None, unproven_reason="no test yet"),
        ])


class CleanRunTests(Fixture):
    def test_clean_register_reports_no_violations(self):
        report = self.check(self.clean_register())
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.errors, [])
        self.assertEqual(len(report.claims), 2)

    def test_summary_counts_proven_and_unproven_separately(self):
        report = self.check(self.clean_register())
        self.assertEqual(report.summary()["proven"], 1)
        self.assertEqual(report.summary()["unproven"], 1)
        self.assertEqual(report.summary()["claims"], 2)
        self.assertEqual(report.summary()["violations"], 0)

    def test_unproven_claim_is_counted_not_failed(self):
        report = self.check(self.clean_register())
        self.assertTrue(report.ok)
        self.assertEqual([item.identifier for item in report.unproven], ["beta-planned"])

    def test_unproven_reason_is_surfaced(self):
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            status = claim_matrix.main([
                "--root", str(self.root), "--register", str(self.write_register(self.clean_register())),
            ])
        self.assertEqual(status, 0)
        self.assertIn("UNPROVEN beta-planned docs/spec.md:8 - no test yet", text.getvalue())
        self.assertIn("SUMMARY claims=2 proven=1 unproven=1 violations=0", text.getvalue())

    def test_whitespace_only_differences_still_match(self):
        data = register([claim("alpha-ships", "  Alpha\n ships.  "), claim("beta-planned", BETA, lines=(8, 8), test=None)])
        self.assertTrue(self.check(data).ok)

    def test_structural_lines_inside_surface_are_ignored(self):
        data = register(
            [claim("alpha-ships", ALPHA), claim("beta-planned", BETA, lines=(8, 8), test=None)],
            spans=((5, 8),),
        )
        self.assertTrue(self.check(data).ok, self.check(data).errors)


class DriftTests(Fixture):
    def test_claim_in_document_but_not_in_register(self):
        self.write_doc(DOC.rstrip("\n") + "\n| Gamma ships. | `tests/test_alpha.py` |\n")
        data = register(
            [claim("alpha-ships", ALPHA), claim("beta-planned", BETA, lines=(8, 8), test=None)],
            spans=((7, 9),),
        )
        report = self.check(data)
        self.assertFalse(report.ok)
        self.assertIn("UNREGISTERED_CLAIM", self.codes(report))
        unregistered = [e for e in report.errors if e["code"] == "UNREGISTERED_CLAIM"]
        self.assertEqual([error["line"] for error in unregistered], [9])

    def test_registered_claim_removed_from_document(self):
        self.write_doc(DOC.replace("| Alpha ships. |", "| Alpha shipped. |"))
        report = self.check(self.clean_register())
        self.assertFalse(report.ok)
        self.assertIn("CLAIM_NOT_IN_DOCUMENT", self.codes(report))

    def test_registered_claim_moved_to_another_line(self):
        lines = DOC.splitlines()
        lines[6], lines[7] = lines[7], lines[6]
        self.write_doc("\n".join(lines) + "\n")
        report = self.check(self.clean_register())
        self.assertIn("CLAIM_NOT_IN_DOCUMENT", self.codes(report))

    def test_missing_document_fails_closed(self):
        (self.root / "docs" / "spec.md").unlink()
        report = self.check(self.clean_register())
        self.assertFalse(report.ok)
        self.assertIn("DOCUMENT_MISSING", self.codes(report))

    def test_missing_document_is_not_counted_as_proven(self):
        (self.root / "docs" / "spec.md").unlink()
        report = self.check(self.clean_register())
        self.assertEqual(report.summary()["violations"], 1)
        self.assertEqual(report.summary()["proven"], 0)

    def test_missing_test_fails_closed(self):
        (self.root / "tests" / "test_alpha.py").unlink()
        report = self.check(self.clean_register())
        self.assertFalse(report.ok)
        self.assertIn("TEST_MISSING", self.codes(report))
        self.assertEqual(report.summary()["proven"], 0)

    def test_directory_instead_of_test_fails_closed(self):
        data = register([claim("alpha-ships", ALPHA, test="tests"), claim("beta-planned", BETA, lines=(8, 8), test=None)])
        report = self.check(data)
        self.assertIn("TEST_MISSING", self.codes(report))

    def test_test_path_escaping_root_fails_closed(self):
        data = register([claim("alpha-ships", ALPHA, test="../outside.py"), claim("beta-planned", BETA, lines=(8, 8), test=None)])
        (self.root.parent / "outside.py").write_text("", encoding="utf-8")
        report = self.check(data)
        self.assertIn("TEST_MISSING", self.codes(report))

    def test_document_path_escaping_root_fails_closed(self):
        (self.root.parent / "outside.md").write_text("Alpha ships.\n", encoding="utf-8")
        data = {
            "version": 1,
            "documents": {"../outside.md": {"claim_spans": [[1, 1]]}},
            "claims": [claim("alpha-ships", ALPHA, document="../outside.md", lines=(1, 1))],
        }
        report = self.check(data)
        self.assertIn("DOCUMENT_MISSING", self.codes(report))


class RegisterShapeTests(Fixture):
    def test_duplicate_identifier_fails(self):
        data = register([claim("same-id", ALPHA), claim("same-id", BETA, test=None)])
        report = self.check(data)
        self.assertFalse(report.ok)
        self.assertIn("DUPLICATE_ID", self.codes(report))

    def test_duplicate_identifier_across_documents_fails(self):
        self.write_doc("# Second\n\nAlpha ships.\n", name="second.md")
        data = {
            "version": 1,
            "documents": {
                "docs/spec.md": {"claim_spans": [[7, 8]]},
                "docs/second.md": {"claim_spans": [[3, 3]]},
            },
            "claims": [
                claim("shared", ALPHA),
                claim("beta-planned", BETA, lines=(8, 8), test=None),
                claim("shared", ALPHA, document="docs/second.md", lines=(3, 3)),
            ],
        }
        report = self.check(data)
        self.assertIn("DUPLICATE_ID", self.codes(report))

    def test_claim_line_range_outside_document_fails(self):
        data = register([claim("alpha-ships", ALPHA, lines=(99, 99))])
        report = self.check(data)
        self.assertIn("LINE_RANGE_INVALID", self.codes(report))

    def test_reversed_line_range_is_invalid_register(self):
        data = register([claim("alpha-ships", ALPHA, lines=(8, 7))])
        with self.assertRaises(claim_matrix.RegisterError):
            self.check(data)

    def test_claim_outside_declared_surface_fails(self):
        data = register([claim("intro", "Intro prose.", lines=(3, 3))], spans=((7, 8),))
        report = self.check(data)
        self.assertIn("CLAIM_OUTSIDE_SURFACE", self.codes(report))

    def test_claim_document_must_be_declared(self):
        data = {
            "version": 1,
            "documents": {"docs/spec.md": {"claim_spans": [[7, 8]]}},
            "claims": [claim("alpha-ships", ALPHA), claim("beta-planned", BETA, lines=(8, 8), test=None),
                       claim("elsewhere", ALPHA, document="docs/other.md", lines=(1, 1))],
        }
        report = self.check(data)
        self.assertIn("DOCUMENT_NOT_DECLARED", self.codes(report))

    def test_entry_without_test_key_is_invalid(self):
        broken = claim("alpha-ships", ALPHA)
        del broken["test"]
        with self.assertRaises(claim_matrix.RegisterError):
            self.check(register([broken]))

    def test_unknown_claim_field_is_invalid(self):
        with self.assertRaises(claim_matrix.RegisterError):
            self.check(register([claim("alpha-ships", ALPHA, tests="typo")]))

    def test_empty_claims_list_is_invalid(self):
        with self.assertRaises(claim_matrix.RegisterError):
            self.check({"version": 1, "documents": {"docs/spec.md": {"claim_spans": [[7, 8]]}}, "claims": []})

    def test_span_past_end_of_document_fails(self):
        data = register([claim("alpha-ships", ALPHA), claim("beta-planned", BETA, lines=(8, 8), test=None)], spans=((7, 8), (20, 21)))
        report = self.check(data)
        self.assertIn("CLAIM_SPAN_INVALID", self.codes(report))


class CliTests(Fixture):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = claim_matrix.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    def test_cli_json_report_shape(self):
        status, out, _ = self.run_cli(
            "--root", str(self.root), "--register", str(self.write_register(self.clean_register())), "--json",
        )
        self.assertEqual(status, 0)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["claims"], 2)
        self.assertEqual(payload["proven"], 1)
        self.assertEqual(payload["unproven"], 1)
        self.assertEqual([item["id"] for item in payload["unproven_claims"]], ["beta-planned"])

    def test_cli_exit_one_on_violation(self):
        (self.root / "tests" / "test_alpha.py").unlink()
        status, out, _ = self.run_cli(
            "--root", str(self.root), "--register", str(self.write_register(self.clean_register())),
        )
        self.assertEqual(status, 1)
        self.assertIn("FAIL: 1 violation(s)", out)

    def test_cli_exit_two_on_unreadable_register(self):
        path = self.root / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        status, _, err = self.run_cli("--root", str(self.root), "--register", str(path))
        self.assertEqual(status, 2)
        self.assertIn("FAIL:", err)

    def test_cli_exit_two_on_duplicate_json_key(self):
        path = self.root / "duplicate.json"
        path.write_text('{"version": 1, "version": 2, "documents": {}, "claims": []}', encoding="utf-8")
        status, _, err = self.run_cli("--root", str(self.root), "--register", str(path))
        self.assertEqual(status, 2)
        self.assertIn("duplicate JSON object key", err)

    def test_emit_register_reports_unwritable_path(self):
        status, _, err = self.run_cli(
            "--root", str(self.root), "--emit-register", str(self.root / "missing-dir" / "register.json"),
        )
        self.assertEqual(status, 2)
        self.assertIn("cannot write register", err)

    def test_emit_register_roundtrip(self):
        out = self.root / "emitted.json"
        status, _, _ = self.run_cli("--root", str(self.root), "--emit-register", str(out))
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), claim_matrix.SEED_REGISTER)


class SeededRegisterTests(unittest.TestCase):
    def test_seeded_register_matches_repository(self):
        report = claim_matrix.check(ROOT, claim_matrix.SEED_REGISTER)
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.summary(), {
            "ok": True,
            "documents": 3,
            "claims": 22,
            "proven": 17,
            "unproven": 5,
            "violations": 0,
        })

    def test_seeded_identifiers_are_unique(self):
        identifiers = [entry["id"] for entry in claim_matrix.SEED_REGISTER["claims"]]
        self.assertEqual(len(identifiers), len(set(identifiers)))

    def test_seeded_claims_cover_three_documents(self):
        documents = {entry["document"] for entry in claim_matrix.SEED_REGISTER["claims"]}
        self.assertEqual(documents, {"docs/QUALITY.md", "docs/ARCHITECTURE.md", "docs/ROADMAP.md"})

    def test_check_stays_under_ten_seconds(self):
        started = time.monotonic()
        claim_matrix.check(ROOT, claim_matrix.SEED_REGISTER)
        self.assertLess(time.monotonic() - started, 10.0)


if __name__ == "__main__":
    unittest.main()
