"""C100: every pin states its kind, and the bad kinds only ratchet down.

The classifier under test consumes ``bug_pinning_tests.py`` findings (the #1050
audit) and answers, per pin: which kind is it, what would it fail on, and could
a correct fix trip it.  The ratchet fixes each file's current bad-kind count as
its ceiling.  These tests prove both without needing the audit branch checked
out: every finding below is a synthetic stand-in with the same shape.
"""
from __future__ import annotations

import doctest
import unittest

from tools.qa import pin_kind as pk


def finding(**overrides):
    """One finding in the shape ``bug_pinning_tests.py json`` emits."""
    base = {
        "path": "tests/test_example.py",
        "line": 10,
        "test": "test_example",
        "klass": "source-shape",
        "assertion": "assertIn",
        "subject": "return focusCycle(1)",
        "reason": "requires an implementation-shaped expression in source",
        "blocking_score": 60,
    }
    base.update(overrides)
    return base


def pin_of(**overrides) -> pk.Pin:
    return pk.Pin.from_finding(finding(**overrides))


BYTE_FREEZE = dict(
    klass="legitimate",
    assertion="assertEqual",
    subject="entry['sha256']",
    reason="digest/checksum pin on frozen bytes; a behavioural fix does not "
           "change the pinned bytes",
)
OUTPUT_DIGEST = dict(
    klass="legitimate",
    assertion="assertEqual",
    subject="hashlib.sha256(payload).hexdigest()",
    reason="digest/checksum regex or computed hash compared with a literal; "
           "it pins frozen bytes, not live source shape",
)


class KindClassificationTests(unittest.TestCase):
    def test_source_shape_classified(self):
        self.assertEqual(pk.classify_kind(pin_of()), "source-shape")

    def test_literal_presence_classified(self):
        pin = pin_of(klass="literal-presence", assertion="assertIn",
                     subject="Accessible.name: statusLabel.text")
        self.assertEqual(pk.classify_kind(pin), "literal-presence")

    def test_mirror_classified(self):
        pin = pin_of(klass="mirror-of-mirror",
                     subject='("TerminalBackend.cpp", "QProcess"): 2')
        self.assertEqual(pk.classify_kind(pin), "mirror")

    def test_byte_freeze_classified(self):
        self.assertEqual(pk.classify_kind(pin_of(**BYTE_FREEZE)),
                         "byte-freeze")

    def test_output_digest_classified(self):
        self.assertEqual(pk.classify_kind(pin_of(**OUTPUT_DIGEST)),
                         "output-digest")

    def test_file_digest_stays_byte_freeze(self):
        pin = pin_of(klass="legitimate", assertion="assertEqual",
                     subject="hashlib.sha256((root / rel).read_bytes())"
                             ".hexdigest()",
                     reason="digest/checksum pin on frozen bytes")
        self.assertEqual(pk.classify_kind(pin), "byte-freeze")

    def test_forbidden_assertion_is_not_a_pin(self):
        pin = pin_of(klass="legitimate", assertion="assertNotIn",
                     subject="OLD_STATUS",
                     reason="forbids text instead of requiring it")
        self.assertEqual(pk.classify_kind(pin), pk.NOT_A_PIN)

    def test_parsed_data_assertion_is_not_a_pin(self):
        pin = pin_of(klass="legitimate", assertion="assertIn",
                     subject="assets/approved/manifest.json",
                     reason="assertion is over parsed data (JSON/TOML), not "
                            "over source text")
        self.assertEqual(pk.classify_kind(pin), pk.NOT_A_PIN)

    def test_unknown_audit_class_fails_closed(self):
        with self.assertRaises(pk.PinKindError):
            pk.classify_kind(pin_of(klass="unknown"))


class FailureModeTests(unittest.TestCase):
    def test_each_kind_states_what_it_fails_on(self):
        for kind in pk.ALL_KINDS:
            self.assertTrue(pk.FAILS_ON[kind].strip(), kind)

    def test_source_shape_fails_on_any_rewrite(self):
        classified = pk.classify(pin_of())
        self.assertIn("rewrite", classified.fails_on)
        self.assertIn("refactor", classified.fails_on)

    def test_literal_presence_fails_on_a_literal_change(self):
        classified = pk.classify(pin_of(klass="literal-presence",
                                        subject="some copy"))
        self.assertIn("literal", classified.fails_on)

    def test_mirror_fails_on_the_other_tests_line(self):
        classified = pk.classify(pin_of(klass="mirror-of-mirror"))
        self.assertIn("other test", classified.fails_on)

    def test_correct_fix_can_trip_only_the_bad_kinds(self):
        for kind in pk.KINDS:
            classified = pk.classify(pin_of(**{
                "source-shape": {}, "literal-presence": {"klass":
                                                         "literal-presence"},
                "mirror": {"klass": "mirror-of-mirror"},
                "byte-freeze": BYTE_FREEZE, "output-digest": OUTPUT_DIGEST,
            }[kind]))
            self.assertEqual(classified.correct_fix_can_trip,
                             kind in pk.BAD_KINDS, kind)


class CeilingTests(unittest.TestCase):
    def setUp(self):
        self.ledger = pk.Ledger({"tests/a.py": 3, "tests/b.py": 0})

    def test_ceiling_permits_an_improvement(self):
        result = self.ledger.check({"tests/a.py": 2, "tests/b.py": 0})
        self.assertTrue(result.ok)
        self.assertEqual([row.path for row in result.improvements],
                         ["tests/a.py"])

    def test_ceiling_refuses_a_regression(self):
        result = self.ledger.check({"tests/a.py": 4})
        self.assertFalse(result.ok)
        self.assertEqual(len(result.regressions), 1)
        self.assertEqual(result.regressions[0].path, "tests/a.py")
        self.assertEqual(result.regressions[0].delta, 1)

    def test_ceiling_allows_staying_put(self):
        self.assertTrue(self.ledger.check({"tests/a.py": 3}).ok)

    def test_new_file_starts_at_zero(self):
        self.assertTrue(self.ledger.check({"tests/new.py": 0}).ok)
        self.assertFalse(self.ledger.check({"tests/new.py": 1}).ok)

    def test_ceiling_is_absolute_not_borrowed(self):
        # Improving b.py does not create headroom for a.py.
        result = self.ledger.check({"tests/a.py": 4, "tests/b.py": 0})
        self.assertFalse(result.ok)

    def test_embedded_ceilings_hold_at_baseline(self):
        ledger = pk.Ledger()
        result = ledger.check(pk.CEILINGS)
        self.assertTrue(result.ok, [row.__dict__ for row in
                                    result.regressions])

    def test_embedded_ceilings_are_current_files(self):
        self.assertEqual(pk.Ledger().stale(), [])

    def test_baseline_totals_match_the_1050_audit(self):
        retired = sum(pk.RETIRED_BASELINE_CEILINGS.values())
        retired_files = len(pk.RETIRED_BASELINE_CEILINGS)
        self.assertEqual(sum(pk.CEILINGS.values()) + retired, 1201)
        self.assertEqual(len(pk.CEILINGS) + retired_files, 93)
        self.assertEqual(pk.BASELINE_BAD, 1201)
        self.assertEqual(pk.BASELINE_BAD_FILES, 93)
        self.assertEqual(pk.BASELINE_BAD,
                         sum(pk.BASELINE_BY_KIND[k] for k in pk.BAD_KINDS))
        self.assertEqual(sum(pk.BASELINE_BY_KIND.values()), 1600)


class RepairSentenceTests(unittest.TestCase):
    def assert_one_sentence(self, sentence):
        self.assertTrue(sentence.endswith("."), sentence)
        self.assertNotRegex(sentence, r"[.!?]\s+[A-Z]")
        self.assertNotIn("loosen", sentence.lower())

    def test_source_shape_says_assert_the_decision(self):
        sentence = pk.REPAIR["source-shape"]
        self.assert_one_sentence(sentence)
        self.assertIn("call the function", sentence)
        self.assertIn("check the returned value", sentence)
        self.assertIn("instead of", sentence)

    def test_literal_presence_says_assert_the_runtime_value(self):
        sentence = pk.REPAIR["literal-presence"]
        self.assert_one_sentence(sentence)
        self.assertIn("at runtime", sentence)
        self.assertIn("objectName", sentence)
        self.assertIn("instead of", sentence)

    def test_mirror_says_state_the_property_once(self):
        sentence = pk.REPAIR["mirror"]
        self.assert_one_sentence(sentence)
        self.assertIn("once", sentence)
        self.assertIn("owning", sentence.replace("owns it", "owning"))
        self.assertIn("instead of", sentence)

    def test_byte_freeze_says_leave_it_alone(self):
        sentence = pk.REPAIR["byte-freeze"]
        self.assert_one_sentence(sentence)
        self.assertTrue(sentence.startswith("Leave it alone"))

    def test_output_digest_says_re_freeze_deliberately(self):
        sentence = pk.REPAIR["output-digest"]
        self.assert_one_sentence(sentence)
        self.assertIn("input", sentence)
        self.assertIn("re-freeze", sentence)

    def test_no_repair_loosens_an_assertion(self):
        forbidden = ("loosen", "relax", "weaken", "delete the assertion",
                     "remove the assertion", "skip the assertion",
                     "change the literal", "update the literal")
        for kind in pk.ALL_KINDS:
            sentence = pk.REPAIR[kind].lower()
            for word in forbidden:
                self.assertNotIn(word, sentence, kind)


class ByteFreezeUntouchedTests(unittest.TestCase):
    def test_byte_freeze_pin_is_legitimate_and_never_ratcheted(self):
        pin = pin_of(**BYTE_FREEZE)
        classified = pk.classify(pin)
        self.assertTrue(classified.legitimate)
        self.assertFalse(classified.is_bad)
        self.assertFalse(classified.correct_fix_can_trip)
        self.assertEqual(pk.bad_counts([pin]), {})
        self.assertTrue(pk.Ledger().check({}).ok)

    def test_ledger_ignores_legitimate_pins(self):
        pins = [pin_of(**BYTE_FREEZE), pin_of(**OUTPUT_DIGEST),
                pin_of(klass="legitimate", assertion="assertNotIn",
                       subject="OLD")]
        self.assertEqual(pk.bad_counts(pins), {})
        self.assertEqual(sum(pk.bad_counts(pins).values()), 0)


class LedgerRenderingTests(unittest.TestCase):
    def test_ledger_reports_ceiling_and_today(self):
        ledger = pk.Ledger({"tests/a.py": 3})
        text = pk.render({"tests/a.py": 2}, ledger, commit="test")
        self.assertIn("tests/a.py", text)
        self.assertIn("3", text)
        self.assertIn("2", text)
        self.assertIn("1 file(s)", text)

    def test_ledger_top_ten_is_ordered(self):
        counts = {"tests/f%02d.py" % i: 20 - i for i in range(12)}
        ledger = pk.Ledger({})
        top = ledger.top(counts, 10)
        self.assertEqual(len(top), 10)
        self.assertEqual(top[0].path, "tests/f00.py")
        self.assertEqual([row.count for row in top],
                         sorted((row.count for row in top), reverse=True))

    def test_live_findings_end_to_end(self):
        pins = pk.load_findings({"findings": [
            finding(), finding(klass="literal-presence"),
            finding(klass="mirror-of-mirror"),
            finding(**BYTE_FREEZE),
        ]})
        self.assertEqual(pk.counts_by_kind(pins),
                         {"byte-freeze": 1, "output-digest": 0,
                          "source-shape": 1, "literal-presence": 1,
                          "mirror": 1, "not-a-pin": 0})
        self.assertEqual(pk.bad_counts(pins), {"tests/test_example.py": 3})

    def test_bad_findings_document_fails_closed(self):
        with self.assertRaises(pk.PinKindError):
            pk.load_findings({"nope": []})


class DocstringTests(unittest.TestCase):
    def test_docstring_ceiling_example_runs(self):
        result = doctest.testmod(pk, verbose=False)
        self.assertGreater(result.attempted, 0)
        self.assertEqual(result.failed, 0)


if __name__ == "__main__":
    unittest.main()
