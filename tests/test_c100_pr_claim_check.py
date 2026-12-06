"""Contract tests for the read-only PR claim check.

Run: python -m unittest tests.test_c100_pr_claim_check -v
"""
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tools.qa import pr_claim_check as pcc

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
        sha=HEAD, job=None, summary="", text=""):
    return {"name": name, "status": status, "conclusion": conclusion,
            "head_sha": sha, "job_id": job, "summary": summary, "text": text}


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
        self.assertEqual(out["status"], pcc.STATUS_NO_CLAIMS)
        self.assertEqual(out["claims"], [])
        self.assertEqual(out["counts"]["total"], 0)
        self.assertEqual(out["contradicted_ids"], [])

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
        self.assertEqual(claim["verdict"], pcc.CONTRADICTED)
        self.assertIn("qt-evidence", claim["evidence"])
        self.assertIn("conclusion=failure", claim["evidence"])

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
        self.assertEqual(claim["claimed"], "qt-evidence green")
        self.assertEqual(claim["verdict"], pcc.CONTRADICTED)
        self.assertIn("conclusion=failure", claim["evidence"])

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

    def test_full_suite_count_not_in_the_ci_log_line(self):
        out, _ = report("The full suite: 42 tests, all green.",
                        good_checks(), logs={11: "Ran 6099 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        self.assertEqual(claim["verdict"], pcc.CONTRADICTED)
        self.assertEqual(claim["claimed"], 42)
        self.assertEqual(claim["observed"], [6099])
        self.assertIn("42", claim["evidence"])
        self.assertIn("6099", claim["evidence"])

    def test_count_larger_than_anything_the_head_printed(self):
        out, _ = report("6099 tests pass.", good_checks(),
                        logs={11: "Ran 46 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        self.assertEqual(claim["verdict"], pcc.CONTRADICTED)
        self.assertEqual(claim["observed"], [46])

    def test_narrower_count_the_head_never_printed_is_unverifiable(self):
        out, _ = report("42 tests, one new: a merge visible after three reads.",
                        good_checks(), logs={11: "Ran 6099 tests"})
        claim = claims_of(out, pcc.KIND_TEST_COUNT)[0]
        self.assertEqual(claim["verdict"], pcc.UNVERIFIABLE)
        self.assertEqual(claim["observed"], [6099])
        self.assertIn("narrower run", claim["evidence"])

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
            ("A wrong full-suite count is a claim",
             "The full suite: 42 tests, all green.", "Ran 6099 tests",
             pcc.KIND_TEST_COUNT, pcc.CONTRADICTED),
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

    def test_repeated_count_is_reported_once(self):
        out, _ = report("42 tests pass. Yes, 42 tests.", good_checks(), logs={})
        self.assertEqual(len(claims_of(out, pcc.KIND_TEST_COUNT)), 1)


class CommitShaTests(unittest.TestCase):
    def test_full_sha_that_differs_from_the_head(self):
        out, _ = report("Commit tested: `%s`" % OTHER, good_checks())
        claim = claims_of(out, pcc.KIND_COMMIT_SHA)[0]
        self.assertEqual(claim["verdict"], pcc.CONTRADICTED)
        self.assertEqual(claim["claimed"], OTHER)
        self.assertEqual(claim["observed"], HEAD)

    def test_short_sha_prefix_that_matches_the_head(self):
        out, _ = report("Run at commit `%s`" % HEAD[:8], good_checks())
        claim = claims_of(out, pcc.KIND_COMMIT_SHA)[0]
        self.assertEqual(claim["verdict"], pcc.MATCH)
        self.assertEqual(claim["observed"], HEAD)

    def test_full_sha_that_is_the_head(self):
        out, _ = report("verified at commit %s" % HEAD, good_checks())
        self.assertEqual(claims_of(out, pcc.KIND_COMMIT_SHA)[0]["verdict"],
                         pcc.MATCH)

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
        self.assertEqual(out["limits"]["max_checks"], pcc.MAX_CHECKS)
        self.assertIsInstance(out["limits"]["timeout_seconds"], float)
        self.assertEqual(json.loads(json.dumps(out)), out)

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
        self.assertEqual(code, 1)
        self.assertIn("CLAIM 1 MERGE CONTRADICTED", out)
        self.assertIn("SUMMARY status=CLAIMS_REPORTED claims=1", out)

    def test_exit_zero_when_every_claim_matches(self):
        code, out, _ = self._main("All checks pass.")
        self.assertEqual(code, 0)
        self.assertIn("MATCH", out)

    def test_exit_zero_and_no_claims_message(self):
        code, out, _ = self._main("Renames a constant.")
        self.assertEqual(code, 0)
        self.assertIn("NO_CLAIMS", out)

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
