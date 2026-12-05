"""Contract tests for tools/qa/bug_pinning_tests.py on synthetic fragments.

Every case here is a tiny, self-contained test module written into a temporary
tree.  None of them reads this repository, so the classifications are stable
while the real inventory changes.  The six shapes named in the audit brief are
each present: a pinned function body, a forbidden string, a digest pin, a
mirror-of-mirror, a behaviour assertion and a comment that mentions
``assertIn``.
"""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import textwrap
import unittest
from pathlib import Path

from tools.qa import bug_pinning_tests as bp

PRODUCT = """\
Item {
    function sentenceFor(state, domain) {
        if (state === stateUnavailable)
            return disclosureFor(domain)
        return observedSentence(domain, state)
    }
    function labelForStatus(state) {
        switch (state) {
        case stateUnavailable: return "UNAVAILABLE"
        default: return "Unknown"
        }
    }
}
"""

FRAGMENT = """\
from pathlib import Path
import hashlib
import unittest

ROOT = Path(__file__).resolve().parents[1]
QML = (ROOT / "product.qml").read_text(encoding="utf-8")
TEXT = (ROOT / "product.qml").read_text(encoding="utf-8")
SHA256_PIN = "{digest}"


def function_block(source, name):
    start = source.index("function " + name)
    end = source.index("\\n    }}", start)
    return source[start:end]


class Fragment(unittest.TestCase):
{body}
"""


class AuditTests(unittest.TestCase):
    """One temporary tree per case; the repository is never read."""

    def audit(self, body: str, files: dict[str, str] | None = None):
        with tempfile.TemporaryDirectory(prefix="bugpin-") as directory:
            root = Path(directory)
            tests = root / "tests"
            tests.mkdir()
            (root / "product.qml").write_text(PRODUCT, encoding="utf-8")
            for name, content in (files or {}).items():
                (root / name).write_text(content, encoding="utf-8")
            fragment = FRAGMENT.format(digest="a" * 64,
                                       body=textwrap.indent(textwrap.dedent(body), "    "))
            (tests / "test_fragment.py").write_text(fragment, encoding="utf-8")
            return bp.Analyzer(root).run()

    def one(self, body: str, files: dict[str, str] | None = None) -> bp.Finding:
        findings = self.audit(body, files)
        self.assertEqual(len(findings), 1, findings)
        return findings[0]

    # -- the six required shapes -----------------------------------------
    def test_pinned_function_body_is_source_shape(self):
        finding = self.one("""
            def test_pin(self):
                sentence = function_block(QML, "sentenceFor")
                self.assertIn("return disclosureFor(domain)", sentence)
        """)
        self.assertEqual(finding.klass, "source-shape")
        self.assertIn("function body", finding.reason)

    def test_forbidden_string_is_legitimate(self):
        finding = self.one("""
            def test_forbidden(self):
                self.assertNotIn("Qt.createQmlObject", QML)
        """)
        self.assertEqual(finding.klass, "legitimate")
        self.assertEqual(finding.blocking_score, 0)

    def test_digest_pin_is_legitimate(self):
        finding = self.one("""
            def test_digest(self):
                self.assertEqual(hashlib.sha256(QML.encode()).hexdigest(),
                                 SHA256_PIN)
        """)
        self.assertEqual(finding.klass, "legitimate")
        self.assertIn("frozen bytes", finding.reason)

    def test_mirror_of_mirror_reads_another_test(self):
        finding = self.one("""
            def test_mirror(self):
                other = (ROOT / "tests" / "test_other.py").read_text(
                    encoding="utf-8")
                self.assertIn("EXPECTED_STATUS = 3", other)
        """, files={"tests/test_other.py": "EXPECTED_STATUS = 3\n"})
        self.assertEqual(finding.klass, "mirror-of-mirror")
        self.assertIn("another test", finding.reason)

    def test_behaviour_assertion_is_not_flagged(self):
        self.assertEqual(self.audit("""
            def test_behaviour(self):
                self.assertEqual(sentence_for("up"), "Connected")
        """), [])

    def test_comment_mentioning_assertin_is_not_a_pin(self):
        self.assertEqual(self.audit("""
            def test_comment(self):
                # self.assertIn("return disclosureFor(domain)", sentence)
                self.assertEqual(sentence_for("up"), "Connected")
        """), [])

    # -- classification details ------------------------------------------
    def test_exact_return_call_scores_above_a_property_literal(self):
        code = self.one("""
            def test_code(self):
                self.assertIn("return disclosureFor(domain)", QML)
        """)
        literal = self.one("""
            def test_literal(self):
                self.assertIn('objectName: "canopyQuickControlsOverlay"', QML)
        """)
        self.assertEqual(code.klass, "source-shape")
        self.assertEqual(literal.klass, "literal-presence")
        self.assertGreater(code.blocking_score, literal.blocking_score)

    def test_numeric_rank_pin_is_the_highest_signal(self):
        finding = self.one("""
            def test_rank(self):
                top = function_block(QML, "sentenceFor")
                self.assertIn("quick.opened === true && %d < bestPriority" % 3,
                              top)
        """)
        self.assertEqual(finding.klass, "source-shape")
        self.assertGreaterEqual(finding.blocking_score, 80)
        self.assertIn("numeric rank", finding.reason)

    def test_percent_template_keeps_the_pinned_shape(self):
        finding = self.one("""
            def test_template(self):
                self.assertIn('case stateUnavailable: return "%s"' % "UNAVAILABLE",
                              QML)
        """)
        self.assertEqual(finding.klass, "source-shape")

    def test_prose_sentence_outranks_a_bare_identifier(self):
        prose = self.one("""
            def test_prose(self):
                self.assertIn("Unavailable — no host status source is connected",
                              QML)
        """)
        bare = self.one("""
            def test_bare(self):
                self.assertIn("canopyQuickControlsOverlay", QML)
        """)
        self.assertEqual(prose.klass, "literal-presence")
        self.assertEqual(bare.klass, "literal-presence")
        self.assertGreater(prose.blocking_score, bare.blocking_score)

    def test_assert_true_membership_is_source_shape(self):
        finding = self.one("""
            def test_true(self):
                self.assertTrue("return disclosureFor(domain)" in QML)
        """)
        self.assertEqual(finding.klass, "source-shape")

    def test_assert_false_membership_is_a_forbidden_string(self):
        finding = self.one("""
            def test_false(self):
                self.assertFalse("Qt.quit()" in QML)
        """)
        self.assertEqual(finding.klass, "legitimate")

    def test_forbidden_regex_is_legitimate(self):
        finding = self.one("""
            def test_regex(self):
                self.assertNotRegex(QML, r"\\d+\\s*<\\s*bestPriority")
        """)
        self.assertEqual(finding.klass, "legitimate")

    def test_regex_subject_is_the_text_argument(self):
        finding = self.one("""
            def test_regex_subject(self):
                self.assertRegex(QML, r"function sentenceFor\\(")
        """)
        self.assertEqual(finding.klass, "source-shape")

    # -- exclusions -------------------------------------------------------
    def test_json_fixture_read_is_not_source_text(self):
        finding = self.one("""
            def test_json(self):
                data = (ROOT / "config.json").read_text(encoding="utf-8")
                self.assertIn("theme", data)
        """, files={"config.json": '{"theme": "dark"}\n'})
        self.assertEqual(finding.klass, "legitimate")
        self.assertIn("parsed data", finding.reason)

    def test_debt_name_alone_is_not_a_pin(self):
        # A name is not evidence: only a read from a file plus a debt-named
        # constant is treated as a known-debt ledger.
        self.assertEqual(self.audit("""
            def test_ledger(self):
                self.assertIn("known broken", KNOWN_DEBT_LEDGER)
        """), [])

    def test_debt_named_source_read_is_legitimate(self):
        with tempfile.TemporaryDirectory(prefix="bugpin-") as directory:
            root = Path(directory)
            (root / "tests").mkdir()
            (root / "product.qml").write_text(PRODUCT, encoding="utf-8")
            (root / "KNOWN_DEBT.md").write_text("known broken\n", encoding="utf-8")
            (root / "tests" / "test_fragment.py").write_text(
                "from pathlib import Path\n"
                "import unittest\n"
                "ROOT = Path(__file__).resolve().parents[1]\n"
                "KNOWN_DEBT = (ROOT / 'KNOWN_DEBT.md').read_text()\n"
                "class T(unittest.TestCase):\n"
                "    def test_ledger(self):\n"
                "        self.assertIn('known broken', KNOWN_DEBT)\n",
                encoding="utf-8")
            findings = bp.Analyzer(root).run()
        self.assertEqual(findings[0].klass, "legitimate")
        self.assertIn("known-debt", findings[0].reason)

    def test_frozen_asset_bytes_are_not_source_text(self):
        self.assertEqual(self.audit("""
            def test_bytes(self):
                blob = (ROOT / "approved.png").read_bytes()
                self.assertEqual(blob, b"\\x89PNG")
        """, files={"approved.png": "not really a png"}), [])

    def test_docstring_mentioning_assertin_is_not_a_pin(self):
        self.assertEqual(self.audit('''
            def test_doc(self):
                """The old shape was assertIn("return x", body)."""
                self.assertEqual(sentence_for("up"), "Connected")
        '''), [])

    def test_assertin_on_a_list_is_not_a_pin(self):
        self.assertEqual(self.audit("""
            def test_list(self):
                self.assertIn("up", ["up", "down"])
        """), [])

    def test_module_level_assertion_is_ignored(self):
        # A module-level assert is not inside a test method, so it is not a
        # test expectation at all.
        with tempfile.TemporaryDirectory(prefix="bugpin-") as directory:
            root = Path(directory)
            (root / "tests").mkdir()
            (root / "product.qml").write_text(PRODUCT, encoding="utf-8")
            (root / "tests" / "test_fragment.py").write_text(
                "from pathlib import Path\n"
                "QML = (Path(__file__).resolve().parents[1] / 'product.qml')"
                ".read_text()\n"
                "assert 'return disclosureFor(domain)' in QML\n",
                encoding="utf-8")
            self.assertEqual(bp.Analyzer(root).run(), [])

    def test_shadowed_local_name_is_not_treated_as_source(self):
        # TEXT is source at module level; this method rebinds it to a rendered
        # report, so an assertion on it is not a pin on product source.
        self.assertEqual(self.audit("""
            def test_shadow(self):
                TEXT = render_report()
                self.assertIn("status", TEXT)
        """), [])

    # -- reporting --------------------------------------------------------
    def test_summary_counts_every_class(self):
        findings = self.audit("""
            def test_shape(self):
                self.assertIn("return disclosureFor(domain)", QML)
            def test_literal(self):
                self.assertIn("Unavailable — no host status source is connected",
                              QML)
            def test_forbidden(self):
                self.assertNotIn("Qt.quit()", QML)
        """)
        summary = bp.summarize(findings)
        self.assertEqual(summary["assertions"], 3)
        self.assertEqual(summary["by_class"]["source-shape"], 1)
        self.assertEqual(summary["by_class"]["literal-presence"], 1)
        self.assertEqual(summary["by_class"]["legitimate"], 1)
        self.assertEqual(summary["by_class"]["mirror-of-mirror"], 0)

    def test_report_lists_the_class_counts(self):
        findings = self.audit("""
            def test_shape(self):
                self.assertIn("return disclosureFor(domain)", QML)
        """)
        output = bp.render(findings, top=1)
        self.assertIn("source-shape", output)
        self.assertIn("literal-presence", output)
        self.assertIn("mirror-of-mirror", output)
        self.assertIn("legitimate", output)

    def test_json_mode_emits_parseable_findings(self):
        with tempfile.TemporaryDirectory(prefix="bugpin-") as directory:
            root = Path(directory)
            (root / "tests").mkdir()
            (root / "product.qml").write_text(PRODUCT, encoding="utf-8")
            (root / "tests" / "test_fragment.py").write_text(
                "from pathlib import Path\n"
                "import unittest\n"
                "QML = (Path(__file__).resolve().parents[1] / 'product.qml')"
                ".read_text()\n"
                "class T(unittest.TestCase):\n"
                "    def test_pin(self):\n"
                "        self.assertIn('return disclosureFor(domain)', QML)\n",
                encoding="utf-8")
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = bp.main(["json", "--root", directory])
        self.assertEqual(code, 0)
        payload = json.loads(stream.getvalue())
        self.assertEqual(payload["summary"]["assertions"], 1)
        self.assertEqual(payload["findings"][0]["klass"], "source-shape")

    def test_missing_tests_directory_returns_two(self):
        with tempfile.TemporaryDirectory(prefix="bugpin-") as directory:
            stream = io.StringIO()
            with contextlib.redirect_stderr(stream):
                code = bp.main(["summary", "--root", directory])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
