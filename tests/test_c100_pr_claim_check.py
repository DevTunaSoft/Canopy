"""Contract tests for the read-only PR claim check.

Run: python -m unittest tests.test_c100_pr_claim_check -v
"""
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tools.qa import pr_claim_check as pcc
from tests.subtest_tables_support import assert_rows, require_values

HEAD = "a" * 40
OTHER = "b" * 40
PR_NUMBER = 905


class FakeClient:
    """Injected client: records every call, returns fixed observations."""

    def __init__(self, body="", state="OPEN", merged_at=None, runs=None,
                 logs=None, head=HEAD, draft=False):
        self._pull = {
            "number": PR_NUMBER, "state": state, "mergedAt": merged_at,
            "draft": draft, "headSha": head, "body": body,
            "url": "https://example.invalid/pull/905",
        }
        self._runs = [dict(r) for r in (runs if runs is not None else [])]
        self._logs = dict(logs or {})
        self.calls = []

    def pull_request(self, number):
        self.calls.append(("pull_request", number))
        return dict(self._pull)

    def check_runs(self, sha):
        self.calls.append(("check_runs", sha))
        return [dict(r) for r in self._runs]

    def job_log(self, job_id):
        self.calls.append(("job_log", job_id))
        if job_id not in self._logs:
            raise pcc.ClaimCheckError("job log unavailable")
        return self._logs[job_id]


def run(name="foundation", status="completed", conclusion="success",
        sha=HEAD, job=None, summary="", text="", started_at=None,
        completed_at=None):
    return {"name": name, "status": status, "conclusion": conclusion,
            "head_sha": sha, "job_id": job, "summary": summary, "text": text,
            "started_at": started_at, "completed_at": completed_at}


def good_checks():
    return [run("foundation", job=11), run("qt-evidence", job=12)]


def report(body, runs=None, **kwargs):
    client = FakeClient(body=body, runs=good_checks() if runs is None
                        else runs, **kwargs)
    return pcc.run(client, PR_NUMBER), client


def claims_of(report_dict, kind=None):
    items = report_dict["claims"]
    return [c for c in items if kind is None or c["kind"] == kind]


class NoClaimsTests(unittest.TestCase):
    def test_body_without_claims_reports_no_claims(self):
        out, _ = report("## Scope\n\nRenames a constant. No behaviour change.")
        assert_rows(self, (
            ("status", self.assertEqual, lambda: out["status"], lambda: pcc.STATUS_NO_CLAIMS),
            ("claims", self.assertEqual, lambda: out["claims"], lambda: []),
            ("total", self.assertEqual, lambda: out["counts"]["total"], lambda: 0),
            ("contradicted_ids", self.assertEqual, lambda: out["contradicted_ids"], lambda: []),
        ))

    def test_no_claims_is_not_reported_as_a_pass(self):
        out, _ = report("Nothing measurable here.")
        self.assertNotIn("PASS", json.dumps(out))
        self.assertEqual(out["status"], "NO_CLAIMS")

    def test_empty_body_reports_no_claims(self):
        out, _ = report("")
        self.assertEqual(out["status"], pcc.STATUS_NO_CLAIMS)


class GreenAggregateTests(unittest.TestCase):
    def test_all_checks_pass_while_a_check_failed(self):
        checks = [run("foundation"), run("qt-evidence", conclusion="failure")]
        out, _ = report("All checks pass.", checks)
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        assert_rows(self, (
            ("verdict", self.assertEqual, lambda: claim["verdict"], lambda: pcc.CONTRADICTED),
            ("qt-evidence", self.assertIn, lambda: "qt-evidence", lambda: claim["evidence"]),
            ("conclusion=failure", self.assertIn, lambda: "conclusion=failure", lambda: claim["evidence"]),
        ))

    def test_ci_green_while_a_check_is_pending(self):
        checks = [run("foundation"),
                  run("qt-evidence", status="in_progress", conclusion=None)]
        out, _ = report("CI green.", checks)
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["verdict"], pcc.CONTRADICTED)
        self.assertIn("status=pending", claim["evidence"])

    def test_all_checks_green_when_every_check_succeeded(self):
        out, _ = report("All checks are green.", good_checks())
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)
        self.assertEqual(claim["observed"], "2/2 green")

    def test_older_failed_run_of_a_check_does_not_contradict_its_newer_success(
            self):
        checks = [
            run("foundation", conclusion="success",
                started_at="2026-12-08T02:24:38Z",
                completed_at="2026-12-08T02:27:00Z"),
            run("foundation", conclusion="failure",
                started_at="2026-12-08T02:20:00Z",
                completed_at="2026-12-08T02:24:24Z"),
            run("qt-evidence", started_at="2026-12-08T02:30:00Z",
                completed_at="2026-12-08T02:38:00Z"),
        ]
        out, _ = report("All checks are green.", checks)
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)
        self.assertEqual(claim["observed"], "2/2 green")

    def test_newer_failed_run_of_a_check_still_contradicts(self):
        checks = [
            run("foundation", conclusion="failure",
                started_at="2026-12-08T02:24:38Z",
                completed_at="2026-12-08T02:27:00Z"),
            run("foundation", conclusion="success",
                started_at="2026-12-08T02:20:00Z",
                completed_at="2026-12-08T02:24:24Z"),
        ]
        out, _ = report("All checks are green.", checks)
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["verdict"], pcc.CONTRADICTED)
        self.assertEqual(claim["observed"], "0/1 green")

    def test_duplicate_check_without_timestamps_keeps_the_first_entry(self):
        checks = [run("foundation", conclusion="success"),
                  run("foundation", conclusion="cancelled")]
        out, _ = report("All checks are green.", checks)
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)
        self.assertEqual(claim["observed"], "1/1 green")

    def test_newest_run_without_a_stamp_keeps_its_place(self):
        # A run that has not finished carries no completed_at (and a queued
        # one no started_at), so list order -- newest first -- is its only
        # signal; an older attempt's stamp must not displace it, or a
        # failing or queued newest run is read as green from the run before
        # it.
        checks = [run("foundation", conclusion="failure"),
                  run("foundation", conclusion="success",
                      completed_at="2026-12-08T02:27:00Z")]
        self.assertEqual(
            [c["conclusion"] for c in pcc._collapse_latest(checks)],
            ["failure"])
        queued = [run("foundation", status="queued", conclusion=None),
                  run("foundation", conclusion="success",
                      completed_at="2026-12-08T02:27:00Z")]
        self.assertEqual(
            [c["status"] for c in pcc._collapse_latest(queued)],
            ["queued"])

    def test_green_claim_without_any_check_is_unverifiable(self):
        out, _ = report("Every check passed.", [])
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["verdict"], pcc.UNVERIFIABLE)
        self.assertIn("no checks recorded", claim["evidence"])

    def test_partial_green_reports_both_counts(self):
        checks = [run("foundation"), run("qt-evidence", conclusion="failure"),
                  run("fake-gio", conclusion="skipped")]
        out, _ = report("all checks green", checks)
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["observed"], "1/3 green")


class NamedCheckTests(unittest.TestCase):
    def test_named_check_claimed_green_but_failed(self):
        checks = [run("foundation"), run("qt-evidence", conclusion="failure")]
        out, _ = report("qt-evidence PASS", checks)
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        assert_rows(self, (
            ("claimed", self.assertEqual, lambda: claim["claimed"], lambda: "qt-evidence green"),
            ("verdict", self.assertEqual, lambda: claim["verdict"], lambda: pcc.CONTRADICTED),
            ("conclusion=failure", self.assertIn, lambda: "conclusion=failure", lambda: claim["evidence"]),
        ))

    def test_named_check_claimed_green_and_succeeded(self):
        out, _ = report("`foundation` -> PASS", good_checks())
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)

    def test_check_name_without_a_green_word_is_not_a_claim(self):
        out, _ = report("qt-evidence was still pending when this body was "
                        "written.", good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_CHECK_GREEN), [])

    def test_green_phrase_in_inline_code_is_quoting_not_claiming(self):
        out, _ = report("The class covers `all checks pass` and `CI green`.",
                        good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_CHECK_GREEN), [])

    def test_sentence_about_another_body_is_not_a_claim(self):
        body = ("One said every check was green while qt-evidence was still "
                "pending, and another described a guest run.")
        out, _ = report(body, good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_CHECK_GREEN), [])
        self.assertEqual(claims_of(out, pcc.KIND_GUEST_RUN), [])

    def test_repeated_green_phrases_collapse_to_one_claim(self):
        body = "All checks pass. Every check passed. CI green."
        out, _ = report(body, good_checks())
        self.assertEqual(len(claims_of(out, pcc.KIND_CHECK_GREEN)), 1)

    def test_check_recorded_at_another_sha_is_unverifiable(self):
        checks = [run("foundation", sha=OTHER)]
        out, _ = report("foundation passed", checks)
        claim = claims_of(out, pcc.KIND_CHECK_GREEN)[0]
        self.assertEqual(claim["verdict"], pcc.UNVERIFIABLE)
        self.assertIn("not at the head", claim["evidence"])


class TestCountTests(unittest.TestCase):
    def test_count_matches_the_ci_log_line(self):
        out, _ = report("Ran 46 tests in 0.1s, OK",
                        good_checks(), logs={11: "Ran 6099 tests\nRan 46 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        self.assertEqual(claim["claimed"], 46)
        self.assertEqual(claim["verdict"], pcc.MATCH)

    def test_full_suite_count_not_in_the_ci_log_line_is_not_refuted(self):
        out, _ = report("The full suite: 42 tests, all green.",
                        good_checks(), logs={11: "Ran 6099 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        assert_rows(self, (
            ("verdict", self.assertEqual, lambda: claim["verdict"], lambda: pcc.UNVERIFIABLE),
            ("claimed", self.assertEqual, lambda: claim["claimed"], lambda: 42),
            ("observed", self.assertEqual, lambda: claim["observed"], lambda: [6099]),
            ("42", self.assertIn, lambda: "42", lambda: claim["evidence"]),
            ("6099", self.assertIn, lambda: "6099", lambda: claim["evidence"]),
            ("no full-suite total", self.assertIn, lambda: "no full-suite total", lambda: claim["evidence"]),
        ))

    def test_count_larger_than_anything_the_head_printed_is_not_refuted(self):
        # The suite runs sharded through run_tests.py --json, so CI prints the
        # fixed-module unittest steps and never a full-suite total.  A count
        # above every line printed is a run the tool cannot see, not a lie.
        out, _ = report("6099 tests pass.", good_checks(),
                        logs={11: "Ran 46 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        assert_rows(self, (
            ("verdict", self.assertEqual, lambda: claim["verdict"], lambda: pcc.UNVERIFIABLE),
            ("observed", self.assertEqual, lambda: claim["observed"], lambda: [46]),
            ("contradicted_ids", self.assertEqual, lambda: out["contradicted_ids"], lambda: []),
        ))

    def test_narrower_count_the_head_never_printed_is_unverifiable(self):
        out, _ = report("42 tests, one new: a merge visible after three reads.",
                        good_checks(), logs={11: "Ran 6099 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        assert_rows(self, (
            ("verdict", self.assertEqual, lambda: claim["verdict"], lambda: pcc.UNVERIFIABLE),
            ("observed", self.assertEqual, lambda: claim["observed"], lambda: [6099]),
            ("cannot see", self.assertIn, lambda: "cannot see", lambda: claim["evidence"]),
        ))

    def test_full_suite_count_equal_to_the_largest_printed_line(self):
        out, _ = report("Full suite: 6099 tests, OK.", good_checks(),
                        logs={11: "Ran 46 tests\nRan 6099 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)

    def test_count_without_a_readable_log_is_unverifiable(self):
        out, _ = report("126 tests pass.", good_checks())
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        self.assertEqual(claim["verdict"], pcc.UNVERIFIABLE)
        self.assertIn("no job log", claim["evidence"])

    def test_every_count_in_the_body_is_reported_separately(self):
        out, _ = report("Ran 7 tests. Then Ran 21 tests.",
                        good_checks(), logs={11: "Ran 21 tests"})
        counts = claims_of(out, pcc.KIND_TEST_COUNT)
        self.assertEqual([c["claimed"] for c in counts], [7, 21])
        self.assertEqual([c["verdict"] for c in counts],
                         [pcc.UNVERIFIABLE, pcc.MATCH])

    def test_test_module_corpus_count_is_not_a_run_claim(self):
        out, _ = report("445 test modules across the tree.", good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_TEST_COUNT), [])

    def test_suite_measurement_is_not_a_test_count(self):
        # The field failure: collect_suite_cost's own output ("10,455 test
        # methods") became a phantom claim of "455 test".
        body = ("`collect_suite_cost` measures 10,455 test methods across "
                "the tree.")
        out, client = report(body, good_checks())
        found = claims_of(out, pcc.KIND_TEST_COUNT)
        print("NEGATIVE %r -> %r, job logs read %d, status %s"
              % (body, found,
                 len([c for c in client.calls if c[0] == "job_log"]),
                 out["status"]))
        self.assertEqual(found, [])
        self.assertEqual(out["status"], pcc.STATUS_NO_CLAIMS)

    def test_module_count_with_a_thousands_separator_is_not_a_test_count(self):
        body = "The tree carries 1,234 modules and 95,269 code lines."
        out, _ = report(body, good_checks())
        print("NEGATIVE %r -> %r"
              % (body, claims_of(out, pcc.KIND_TEST_COUNT)))
        self.assertEqual(claims_of(out, pcc.KIND_TEST_COUNT), [])

    def test_number_ending_a_line_is_not_joined_to_the_next_line(self):
        body = "Measured 10,455\ntest methods in 1,234\nmodules."
        out, _ = report(body, good_checks())
        print("NEGATIVE %r -> %r"
              % (body, claims_of(out, pcc.KIND_TEST_COUNT)))
        self.assertEqual(claims_of(out, pcc.KIND_TEST_COUNT), [])

    def test_flag_ending_in_cases_is_not_a_test_count(self):
        body = "Shard with `--max-cases=42` when the suite is slow."
        out, _ = report(body, good_checks())
        print("NEGATIVE %r -> %r"
              % (body, claims_of(out, pcc.KIND_TEST_COUNT)))
        self.assertEqual(claims_of(out, pcc.KIND_TEST_COUNT), [])

    def test_real_claims_survive_the_stricter_parser(self):
        cases = [
            ("A stale commit is a claim", "Commit tested: `%s`" % OTHER,
             None, pcc.KIND_COMMIT_SHA, pcc.CONTRADICTED),
            ("A full-suite count CI never printed is not decidable here",
             "The full suite: 42 tests, all green.", "Ran 6099 tests",
             pcc.KIND_TEST_COUNT, pcc.UNVERIFIABLE),
            ("A thousands-separated count is read whole",
             "Ran 1,234 tests in 0.4s, OK", "Ran 1234 tests",
             pcc.KIND_TEST_COUNT, pcc.MATCH),
            ("cases=N is a count",
             "cases=6099", "Ran 6099 tests",
             pcc.KIND_TEST_COUNT, pcc.MATCH),
            ("N test cases is a count",
             "9 test cases cover the two dismissals.", "Ran 46 tests",
             pcc.KIND_TEST_COUNT, pcc.UNVERIFIABLE),
        ]
        for label, body, log, kind, verdict in cases:
            out, _ = report(body, good_checks(),
                            logs={11: log} if log else None)
            claim = claims_of(out, kind)[0]
            print("POSITIVE %s: %r -> claimed=%r verdict=%s"
                  % (label, claim["text"], claim["claimed"],
                     claim["verdict"]))
            self.assertEqual(claim["verdict"], verdict, label)


class RefutationRuleTests(unittest.TestCase):
    """The observed set is not a suite total, so size never refutes a count."""

    # Verbatim rows from #1191's verification table (merged 2026-12-06).  Every
    # one of these four numbers is a real per-module count, re-measured at the
    # head with count_test_methods; the old rule refuted all four because the
    # head's CI output printed 21/25/32/39 and never a module total.
    PR_1191_TABLE = (
        "## Verification (per module, `python -m unittest`)\n"
        "\n"
        "All edited modules were run individually:\n"
        "\n"
        "| module | result |\n"
        "|---|---|\n"
        "| audio_volume_probe | 40 tests OK |\n"
        "| notification_center_containment | 33 tests OK |\n"
        "| notification_center_keyboard | 40 tests OK |\n"
        "| notification_closed_buffer | 43 tests OK |\n"
        "| overlay_arbitration | 32 tests OK |\n"
        "| probe_consumption | 69 tests, 1 setUpClass error |\n"
        "| window_observer | 52 tests OK |\n")

    # #1181: 51 = 26 + 9 + 16, three modules run together at the head.
    PR_1181_LINE = ("- `tests.test_c100_no_conflict_markers`, "
                    "`tests.test_c100_pin_kind_contract`,\n"
                    "  `tests.test_c100_suite_duration_budget`: 51 tests, OK.\n")

    CI_SET = {11: "Ran 21 tests\nRan 25 tests\nRan 32 tests\nRan 39 tests"}

    def test_1191_true_per_module_counts_are_not_contradicted(self):
        out, _ = report(self.PR_1191_TABLE, good_checks(), logs=self.CI_SET)
        claims = claims_of(out, pcc.KIND_TEST_COUNT)
        # Two modules share the count 40, so the identical claim collapses.
        self.assertEqual([c["claimed"] for c in claims], [40, 33, 43, 32,
                                                          69, 52])
        verdicts = {c["claimed"]: c["verdict"] for c in claims}
        # 32 was printed by a fixed-module step, so it is corroborated; the
        # other per-module totals were never printed and are not decidable.
        self.assertEqual(verdicts[32], pcc.MATCH)
        for number in (40, 33, 43, 69, 52):
            self.assertEqual(verdicts[number], pcc.UNVERIFIABLE, number)
        self.assertEqual(out["contradicted_ids"], [])

    def test_1181_single_module_total_is_not_contradicted(self):
        out, _ = report(self.PR_1181_LINE, good_checks(), logs=self.CI_SET)
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        assert_rows(self, (
            ("claimed", self.assertEqual, lambda: claim["claimed"], lambda: 51),
            ("verdict", self.assertEqual, lambda: claim["verdict"], lambda: pcc.UNVERIFIABLE),
            ("contradicted_ids", self.assertEqual, lambda: out["contradicted_ids"], lambda: []),
        ))

    def test_a_count_no_printed_line_reaches_is_unverifiable_not_refuted(self):
        # 6099 is the sharded total: no line at any commit carries it, because
        # the suite reports per-shard through run_tests.py --json.
        out, _ = report("Full suite: 6099 tests, all green.",
                        good_checks(), logs={11: "Ran 9 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        self.assertEqual(claim["verdict"], pcc.UNVERIFIABLE)
        self.assertNotEqual(claim["verdict"], pcc.CONTRADICTED)

    def test_no_count_verdict_ever_depends_on_the_maximum_printed(self):
        # Two bodies differing only in size must reach the same verdict class
        # when neither number was printed.
        small, _ = report("7 tests.", good_checks(),
                          logs={11: "Ran 6099 tests"})
        large, _ = report("7000 tests.", good_checks(),
                          logs={11: "Ran 6099 tests"})
        self.assertEqual(claims_of(small, pcc.KIND_TEST_COUNT)[0]["verdict"],
                         pcc.UNVERIFIABLE)
        self.assertEqual(claims_of(large, pcc.KIND_TEST_COUNT)[0]["verdict"],
                         pcc.UNVERIFIABLE)

    def test_repeated_count_is_reported_once(self):
        out, _ = report("42 tests pass. Yes, 42 tests.", good_checks(), logs={})
        self.assertEqual(len(claims_of(out, pcc.KIND_TEST_COUNT)), 1)


class ProseOnlyTests(unittest.TestCase):
    """A pasted run's output is an echo, not a claim the author made."""

    def test_indented_output_block_is_not_a_test_count(self):
        # #1179's body, verbatim shape: the numbers are its own example output.
        body = ("Positive cases, printed by the same run:\n"
                "\n"
                "    POSITIVE A wrong full-suite count is a claim: '42 tests'"
                " -> claimed=42 verdict=CONTRADICTED\n"
                "    POSITIVE A thousands-separated count is read whole:"
                " '1,234 tests' -> claimed=1234 verdict=MATCH\n"
                "    POSITIVE cases=N is a count: 'cases=6099' ->"
                " claimed=6099 verdict=MATCH\n")
        out, _ = report(body, good_checks(), logs={11: "Ran 58 tests"})
        self.assertEqual(claims_of(out, pcc.KIND_TEST_COUNT), [])
        self.assertEqual(out["status"], pcc.STATUS_NO_CLAIMS)

    def test_fenced_output_block_is_not_a_test_count(self):
        body = ("## Tests\n\n```\n"
                "python -m unittest tests.test_worktree_reclaim -v"
                " -> Ran 30 tests ... OK\n"
                "```\n")
        out, _ = report(body, good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_TEST_COUNT), [])

    def test_prose_count_beside_a_pasted_block_is_still_a_claim(self):
        body = ("Ran 58 tests, all passing.\n\n"
                "```\nRan 9 tests\n```\n")
        out, _ = report(body, good_checks())
        claims = claims_of(out, pcc.KIND_TEST_COUNT)
        self.assertEqual([c["claimed"] for c in claims], [58])

    def test_green_phrase_in_a_pasted_block_is_not_a_claim(self):
        body = ("## Checks\n\n```\nfoundation  PASS\nqt-evidence  PASS\n"
                "all checks pass\n```\n")
        out, _ = report(body, good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_CHECK_GREEN), [])
        self.assertEqual(out["status"], pcc.STATUS_NO_CLAIMS)

    def test_suite_measurement_never_yields_455(self):
        # #1179: 10,455 test methods is a tree measurement, and reading its
        # last three digits as a count is the defect that fix closed.
        out, _ = report("`collect_suite_cost` measures 10,455 test methods "
                        "across the tree. The module ran 58 tests.",
                        good_checks(), logs={11: "Ran 58 tests"})
        claimed = [c["claimed"] for c in claims_of(out, pcc.KIND_TEST_COUNT)]
        self.assertEqual(claimed, [58])
        self.assertNotIn(455, claimed)


class CommitShaTests(unittest.TestCase):
    def test_full_sha_that_differs_from_the_head(self):
        out, _ = report("Commit tested: `%s`" % OTHER, good_checks())
        claim = claims_of(out, pcc.KIND_COMMIT_SHA)[0]
        require_values(self, claim, (
            ('verdict', pcc.CONTRADICTED),
            ('claimed', OTHER),
            ('observed', HEAD),
        ))

    def test_short_sha_prefix_that_matches_the_head(self):
        out, _ = report("Run at commit `%s`" % HEAD[:8], good_checks())
        claim = claims_of(out, pcc.KIND_COMMIT_SHA)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)
        self.assertEqual(claim["observed"], HEAD)

    def test_full_sha_that_is_the_head(self):
        out, _ = report("verified at commit %s" % HEAD, good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_COMMIT_SHA)[0]["verdict"],
                         pcc.MATCH)

    def test_stale_final_head_is_contradicted(self):
        # #1178's shape: the body records the head it tested, then the branch
        # gains 43 commits before the merge.  Nothing else in the body moves,
        # which is why the line has to be read.
        body = ("Wallpaper art untouched.\n\n"
                "Final head: `%s`\n\nNo VM run.\n" % OTHER)
        out, _ = report(body, good_checks())
        claim = claims_of(out, pcc.KIND_COMMIT_SHA)[0]
        assert_rows(self, (
            ("claimed", self.assertEqual, lambda: claim["claimed"], lambda: OTHER),
            ("observed", self.assertEqual, lambda: claim["observed"], lambda: HEAD),
            ("verdict", self.assertEqual, lambda: claim["verdict"], lambda: pcc.CONTRADICTED),
            ("contradicted_ids", self.assertEqual, lambda: out["contradicted_ids"], lambda: [claim["id"]]),
        ))

    def test_every_head_cue_form_is_read(self):
        for cue in ("Final head:", "Current head:", "Full head:", "Head:",
                    "Commit tested:"):
            for template in ("%s `%s`", "%s %s", "**%s** `%s`",
                             "**%s** %s"):
                body = template % (cue, OTHER)
                out, _ = report(body, good_checks())
                claims = claims_of(out, pcc.KIND_COMMIT_SHA)
                self.assertEqual(len(claims), 1, body)
                self.assertEqual(claims[0]["claimed"], OTHER, body)
                self.assertEqual(claims[0]["verdict"], pcc.CONTRADICTED, body)

    def test_head_cue_naming_the_real_head_matches(self):
        out, _ = report("**Head:** `%s`" % HEAD, good_checks())
        claim = claims_of(out, pcc.KIND_COMMIT_SHA)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)

    def test_head_cue_about_another_pull_request_is_ignored(self):
        body = "`#1173`'s Current head: `%s` is 17 commits behind.\n" % OTHER
        out, _ = report(body, good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_COMMIT_SHA), [])
        self.assertEqual(out["status"], pcc.STATUS_NO_CLAIMS)

    def test_all_digit_run_after_a_head_cue_is_not_a_commit(self):
        out, _ = report("Head: 20261206\n", good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_COMMIT_SHA), [])

    def test_sha_without_a_claim_cue_is_not_extracted(self):
        out, _ = report("The pin table was audited at %s earlier." % OTHER,
                        good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_COMMIT_SHA), [])


class GuestRunTests(unittest.TestCase):
    def test_claimed_guest_run_is_unverifiable(self):
        out, _ = report("## Guest verification\n\nSix menus clicked at their "
                        "measured centres; screenshot each.", good_checks())
        claim = claims_of(out, pcc.KIND_GUEST_RUN)[0]
        self.assertEqual(claim["verdict"], pcc.UNVERIFIABLE)
        self.assertIsNone(claim["observed"])
        self.assertIn("cannot observe", claim["evidence"])

    def test_real_run_on_the_guest_is_unverifiable(self):
        out, _ = report("Real read-only run on the acceptance host.",
                        good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_GUEST_RUN)[0]["verdict"],
                         pcc.UNVERIFIABLE)

    def test_guest_mention_without_a_run_is_not_a_claim(self):
        out, _ = report("Guest checks are SKIPPED with a reason when the VM "
                        "is not running.", good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_GUEST_RUN), [])


class MergeClaimTests(unittest.TestCase):
    def test_claimed_merge_on_an_open_pull_request(self):
        out, _ = report("This PR is merged.", good_checks(), state="OPEN")
        claim = claims_of(out, pcc.KIND_MERGE)[0]
        self.assertEqual(claim["verdict"], pcc.CONTRADICTED)
        self.assertIn("state=OPEN", claim["observed"])

    def test_claimed_merge_on_a_merged_pull_request(self):
        out, _ = report("This PR is merged.",
                        good_checks(), state="MERGED",
                        merged_at="2026-12-03T21:54:33Z")
        claim = claims_of(out, pcc.KIND_MERGE)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)
        self.assertIn("21:54:33Z", claim["observed"])

    def test_merge_sentence_about_another_pull_request_is_ignored(self):
        body = ("The train halted while PR #895 had in fact merged at "
                "21:54:33Z and the trunk had moved.")
        out, _ = report(body, good_checks(), state="OPEN")
        self.assertEqual(claims_of(out, pcc.KIND_MERGE), [])

    def test_statement_of_no_merges_is_ignored(self):
        out, _ = report("No merges and no self-approval.", good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_MERGE), [])

    def test_merged_state_without_a_timestamp_is_unverifiable(self):
        out, _ = report("This PR is merged.", good_checks(), state="MERGED")
        claim = claims_of(out, pcc.KIND_MERGE)[0]
        self.assertEqual(claim["verdict"], pcc.UNVERIFIABLE)

    # #1205: "merged" is a claim only when the PR is the subject of the merge.
    # The heading below is accurate prose -- there ``merged`` modifies
    # "vocabulary", so there is no predicate -- and it failed foundation twice,
    # two ~8 minute runs, before the grammar required a subject.  Both
    # directions in one table, each row a (text, [(claim text, verdict)]):
    # no claim for the adjective or for another verb's object, and a
    # contradiction on an open PR for every copula or merge verb these bodies
    # use.  The text is pinned so the claim keeps its predicate, not the
    # neighbourhood the words happen to share.
    def test_merge_claim_needs_the_pr_as_the_subject_of_the_merge(self):
        for body, expected in (
                ("## Every sentence this PR introduces, re-derived against "
                 "the merged vocabulary", []),
                ("This PR adds a check for merged symbols in the table.", []),
                ("This PR's merged vocabulary is re-derived at the head.", []),
                ("This PR describes the merged-at column.", []),
                ("This PR merges the two tables into one file.", []),
                ("This PR merged the two tables into one file.", []),
                ("The merged vocabulary this PR introduces is derived again.",
                 []),
                ("This PR is merged.",
                 [("This PR is merged", pcc.CONTRADICTED)]),
                ("This PR has been merged.",
                 [("This PR has been merged", pcc.CONTRADICTED)]),
                ("This PR was merged into "
                 "`integration/canopy-plasma6-20261127`.",
                 [("This PR was merged", pcc.CONTRADICTED)]),
                ("This PR has now been merged.",
                 [("This PR has now been merged", pcc.CONTRADICTED)]),
                ("This PR had been merged before the cut.",
                 [("This PR had been merged", pcc.CONTRADICTED)]),
                ("This pull request is now merged.",
                 [("This pull request is now merged", pcc.CONTRADICTED)]),
                ("This PR merged into main at 21:54Z.",
                 [("This PR merged", pcc.CONTRADICTED)]),
                ("This PR merged with 3/3 checks and zero reviews.",
                 [("This PR merged", pcc.CONTRADICTED)]),
                ("This PR was merged at 2026-12-07.",
                 [("This PR was merged", pcc.CONTRADICTED)]),
                ("The dependency bump has now been merged.",
                 [("has now been merged", pcc.CONTRADICTED)]),
                ("Merged at 2026-12-07.",
                 [("Merged at 2026-12-07", pcc.CONTRADICTED)])):
            out, _ = report(body, good_checks(), state="OPEN")
            self.assertEqual(
                [(c["text"], c["verdict"])
                 for c in claims_of(out, pcc.KIND_MERGE)], expected, body)


class BoundsAndReadOnlyTests(unittest.TestCase):
    def test_only_read_calls_are_made(self):
        out, client = report("All checks pass. 42 tests. Commit tested: `%s`"
                             % HEAD, good_checks(), logs={11: "Ran 42 tests"})
        names = {call[0] for call in client.calls}
        self.assertEqual(names, {"pull_request", "check_runs", "job_log"})
        self.assertLessEqual(len(client.calls), 3 + pcc.MAX_LOGS)
        self.assertTrue(out["read_only"])
        self.assertEqual(out["limits"]["api_calls"], len(client.calls))

    def test_at_most_max_logs_jobs_are_read(self):
        checks = [run("foundation", job=11), run("a", job=12), run("b", job=13),
                  run("c", job=14)]
        _, client = report("42 tests", checks, logs={11: "Ran 42 tests"})
        log_calls = [c for c in client.calls if c[0] == "job_log"]
        self.assertEqual(len(log_calls), pcc.MAX_LOGS)

    def test_no_job_log_is_read_without_a_count_claim(self):
        _, client = report("All checks pass.", good_checks(),
                           logs={11: "Ran 42 tests"})
        self.assertEqual([c for c in client.calls if c[0] == "job_log"], [])

    def test_checks_beyond_max_checks_are_not_read(self):
        many = [run("check-%02d" % i) for i in range(pcc.MAX_CHECKS + 5)]
        body = "All checks pass."
        out, _ = report(body, many)
        self.assertEqual(out["observable"]["checks_read"], pcc.MAX_CHECKS)

    def test_oversized_body_is_refused(self):
        with self.assertRaises(pcc.ClaimCheckError):
            pcc.extract_claims("x" * (pcc.MAX_BODY_CHARS + 1))

    def test_invalid_pull_request_number_is_refused(self):
        with self.assertRaises(pcc.ClaimCheckError):
            pcc.run(FakeClient(), 0)

    def test_unbounded_timeout_is_refused(self):
        with self.assertRaises(pcc.ClaimCheckError):
            pcc.run(FakeClient(), PR_NUMBER, timeout=100_000)

    def test_unsupported_state_from_client_is_refused(self):
        with self.assertRaises(pcc.ClaimCheckError):
            pcc.run(FakeClient(state="DRAFT"), PR_NUMBER)


class JsonShapeTests(unittest.TestCase):
    def test_json_report_shape_and_counts(self):
        body = ("All checks pass.\n\n42 tests.\n\nCommit tested: `%s`\n\n"
                "## Guest verification\n\nRan on the guest.\n\n"
                "This PR is merged.\n" % OTHER)
        out, _ = report(body, good_checks(), logs={11: "Ran 46 tests"})
        self.assertEqual(out["schema"], pcc.SCHEMA)
        for key in ("repository", "pull_request", "status", "observable",
                    "claims", "counts", "contradicted_ids", "limits",
                    "read_only"):
            self.assertIn(key, out)
        self.assertEqual(out["pull_request"], PR_NUMBER)
        self.assertEqual(out["observable"]["head_sha"], HEAD)
        self.assertEqual(out["observable"]["state"], "OPEN")
        self.assertEqual(out["observable"]["test_counts"], [46])
        kinds = [c["kind"] for c in out["claims"]]
        self.assertEqual(kinds, [pcc.KIND_MERGE, pcc.KIND_CHECK_GREEN,
                                 pcc.KIND_COMMIT_SHA, pcc.KIND_TEST_COUNT,
                                 pcc.KIND_GUEST_RUN])
        self.assertEqual([c["id"] for c in out["claims"]], [1, 2, 3, 4, 5])
        verdicts = [c["verdict"] for c in out["claims"]]
        self.assertEqual(out["counts"]["total"], 5)
        self.assertEqual(out["counts"]["match"], verdicts.count(pcc.MATCH))
        self.assertEqual(out["counts"]["contradicted"],
                         verdicts.count(pcc.CONTRADICTED))
        self.assertEqual(out["counts"]["unverifiable"],
                         verdicts.count(pcc.UNVERIFIABLE))
        self.assertEqual(out["contradicted_ids"],
                         [c["id"] for c in out["claims"]
                          if c["verdict"] == pcc.CONTRADICTED])
        assert_rows(self, (
            ("max_checks", self.assertEqual, lambda: out["limits"]["max_checks"], lambda: pcc.MAX_CHECKS),
            ("timeout_seconds", self.assertIsInstance, lambda: out["limits"]["timeout_seconds"], lambda: float),
            ("json.loads(json.dumps(out))", self.assertEqual, lambda: json.loads(json.dumps(out)), lambda: out),
        ))

    def test_json_names_no_verdict_about_the_author(self):
        out, _ = report("All checks pass. This PR is merged.", good_checks())
        text = json.dumps(out).lower()
        for word in ("honest", "dishonest", "lie", "lied", "credible"):
            self.assertNotIn(word, text)

    def test_every_claim_kind_is_in_the_closed_set(self):
        body = ("This PR is merged. All checks pass. 42 tests. "
                "Commit tested: `%s`. Ran on the guest." % OTHER)
        out, _ = report(body, good_checks())
        for claim in out["claims"]:
            self.assertIn(claim["kind"], pcc.KINDS)

    def test_each_claim_carries_its_own_evidence(self):
        out, _ = report("All checks pass. 42 tests.", good_checks(),
                        logs={11: "Ran 6099 tests"})
        for claim in out["claims"]:
            self.assertTrue(claim["evidence"])
            self.assertIn(claim["verdict"], pcc.VERDICTS)


class CommandLineTests(unittest.TestCase):
    def _main(self, body, runs=None, logs=None):
        client = FakeClient(body=body, runs=runs or good_checks(),
                            logs=logs)
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(pcc, "GitHubClient",
                               lambda repo, timeout: client):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = pcc.main([str(PR_NUMBER)])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_exit_one_when_a_claim_is_contradicted(self):
        code, out, _ = self._main("This PR is merged.")
        assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("CLAIM 1 MERGE CONTRADICTED", self.assertIn, lambda: "CLAIM 1 MERGE CONTRADICTED", lambda: out),
            ("SUMMARY status=CLAIMS_REPORTED claims=1", self.assertIn, lambda: "SUMMARY status=CLAIMS_REPORTED claims=1", lambda: out),
        ))

    def test_exit_zero_when_every_claim_matches(self):
        code, out, _ = self._main("All checks pass.")
        self.assertEqual(code, 0)
        self.assertIn("MATCH", out)

    def test_exit_zero_and_no_claims_message(self):
        code, out, _ = self._main("Renames a constant.")
        self.assertEqual(code, 0)
        self.assertIn("NO_CLAIMS", out)

    def test_cli_reports_a_stale_head_and_exits_one(self):
        code, out, _ = self._main("Final head: `%s`\n\nNo VM run.\n" % OTHER)
        assert_rows(self, (
            ("code", self.assertEqual, lambda: code, lambda: 1),
            ("COMMIT_SHA CONTRADICTED", self.assertIn, lambda: "COMMIT_SHA CONTRADICTED", lambda: out),
            ("OTHER", self.assertIn, lambda: OTHER, lambda: out),
        ))

    def test_json_flag_prints_the_report(self):
        client = FakeClient(body="All checks pass.", runs=good_checks())
        stdout = io.StringIO()
        with mock.patch.object(pcc, "GitHubClient",
                               lambda repo, timeout: client):
            with redirect_stdout(stdout):
                pcc.main([str(PR_NUMBER), "--json"])
        parsed = json.loads(stdout.getvalue())
        self.assertEqual(parsed["claims"][0]["verdict"], pcc.MATCH)

    def test_client_error_exits_two(self):
        def boom(repo, timeout):
            raise pcc.ClaimCheckError("gh api call failed: TimeoutExpired")
        stderr = io.StringIO()
        with mock.patch.object(pcc, "GitHubClient", boom):
            with redirect_stderr(stderr):
                code = pcc.main([str(PR_NUMBER)])
        self.assertEqual(code, 2)
        self.assertIn("PR_CLAIM_CHECK_ERROR", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
