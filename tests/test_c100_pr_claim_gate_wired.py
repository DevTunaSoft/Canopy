"""Contract tests for wiring the PR claim checker into check_foundation.

Run: python -m unittest tests.test_c100_pr_claim_gate_wired -v
"""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from tests.fixture_files_support import write_shape_files
import tools.check_foundation as cf
from tools.qa import pr_claim_check as pcc
from tests.subtest_tables_support import assert_one_rows, assert_rows

HEAD = "a" * 40
OTHER = "b" * 40
PR_NUMBER = 1060
ROOT = Path(__file__).resolve().parents[1]
SKIP_PREFIX = "SKIP: pr-claim-check: reason="
PASS_PREFIX = "PASS: pr-claim-check: "
FAIL_PREFIX = "FAIL: pr-claim-check: "
UNVERIFIABLE_PREFIX = "UNVERIFIABLE: pr-claim-check: "
INPUT_FAIL = "FAIL: pr-claim-check: the checker did not run: "
GATE_HOST = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request"}


def pull_event(body, number=PR_NUMBER, state="open", merged_at=None,
               head=HEAD, repo="DevTunaSoft/Canopy"):
    return {
        "repository": {"full_name": repo},
        "pull_request": {
            "number": number,
            "body": body,
            "state": state,
            "merged_at": merged_at,
            "draft": False,
            "html_url": "https://example.invalid/pull/%d" % number,
            "head": {"sha": head},
        },
    }


def suite_step():
    return cf.Step(cf.SUITE_STEP, (sys.executable, "-c", "pass"), "sharded")


class FakeShardedRunner:
    """Writes a canned sharded report where ``run_step`` would; records calls."""

    def __init__(self, report, code=0):
        self.report = report
        self.code = code
        self.calls = []

    def __call__(self, step, cwd=None, log_dir=None, echo=None):
        self.calls.append(step.name)
        if step.kind == "sharded" and self.report is not None:
            target = cf.shard_report_path(log_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(self.report), encoding="utf-8")
        return cf.StepResult(step, self.code, "canned output\n", 1.0, None)


class _EventRoot(unittest.TestCase):
    """A temp root and the event-writing helper the claim classes share."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def event_env(self, body, **kwargs):
        path = self.root / "event.json"
        path.write_text(json.dumps(pull_event(body, **kwargs)),
                        encoding="utf-8")
        return {"GITHUB_EVENT_PATH": str(path)}

    def check(self, environ):
        return cf.check_pr_claims(environ=environ)

    def assert_env_outcome(self, environ, outcome):
        result = self.check(environ)
        self.assertEqual(result["outcome"], outcome)
        return result


class ClaimGateTests(_EventRoot):
    def assert_outcome(self, body, outcome, **kwargs):
        result = self.check(self.event_env(body, **kwargs))
        self.assertEqual(result["outcome"], outcome)
        return result

    # ---- PASS ---------------------------------------------------------

    def test_pass_when_the_claimed_commit_is_the_head(self):
        result = self.assert_outcome("Commit tested: `%s`" % HEAD, "PASS")
        self.assertEqual(result["line"],
                         "PASS: pr-claim-check: claims=1 contradicted=0 "
                         "unverifiable=0")

    def test_pass_accepts_a_short_head_prefix(self):
        result = self.assert_outcome("Run at commit `%s`" % HEAD[:8], "PASS")
        self.assertTrue(result["line"].startswith(PASS_PREFIX))

    def test_pass_line_format_is_fixed(self):
        self.assertEqual(
            cf.CLAIM_PASS_FORMAT % (2, 1),
            "PASS: pr-claim-check: claims=2 contradicted=0 unverifiable=1")

    # ---- SKIP (developer host) ----------------------------------------

    def test_skip_without_a_pr_body(self):
        result = self.assert_env_outcome({}, "SKIP")
        self.assertTrue(result["line"].startswith(SKIP_PREFIX))
        self.assertIn("no PR body", result["line"])
        self.assertFalse(result["line"].startswith(PASS_PREFIX))

    def test_skip_line_format_is_fixed(self):
        result = self.check({})
        self.assertEqual(
            result["line"],
            "SKIP: pr-claim-check: reason=no PR body: GITHUB_EVENT_PATH is "
            "unset and no PR_CLAIM_CHECK_BODY[_FILE] was supplied")

    def test_skip_for_a_push_event_without_a_pull_request(self):
        path = self.root / "push.json"
        path.write_text(json.dumps({"ref": "refs/heads/main"}),
                        encoding="utf-8")
        result = self.assert_env_outcome({"GITHUB_EVENT_PATH": str(path)},
                                         "SKIP")
        self.assertIn("not a pull_request event", result["line"])

    def test_skip_for_unreadable_event_json(self):
        path = self.root / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        result = self.assert_env_outcome({"GITHUB_EVENT_PATH": str(path)},
                                         "SKIP")
        self.assertIn("unreadable or not JSON", result["line"])

    def test_skip_for_an_empty_pr_body(self):
        result = self.assert_outcome("", "SKIP")
        self.assertIn("empty body", result["line"])

    def test_skip_for_a_malformed_head_sha(self):
        result = self.assert_outcome("Commit tested: `%s`" % HEAD, "SKIP",
                                     head="not-a-sha")
        self.assertIn("head SHA", result["line"])

    def test_body_with_no_claims_is_a_skip_not_a_pass(self):
        result = self.assert_outcome(
            "Renames a constant. No behaviour change.", "SKIP")
        self.assertIn("NO_CLAIMS", result["line"])
        self.assertNotIn("PASS", result["line"])

    def test_a_body_that_claims_nothing_fails_the_gate(self):
        # Deleting every claim used to be the cheapest way to pass a required
        # check: NO_CLAIMS was a SKIP, i.e. green.  On a gate host it is now a
        # failure -- naming nothing must not be cheaper than naming a lie.
        env = self.event_env("Renames a constant. No behaviour change.")
        env["CANOPY_REQUIRE_PR_CLAIM"] = "1"
        result = self.check(env)
        self.assertEqual(result["outcome"], "FAIL")
        self.assertTrue(result["line"].startswith(INPUT_FAIL))
        self.assertIn("NO_CLAIMS", result["line"])
        self.assertIn("Commit tested", result["line"])

    def test_a_word_without_a_claim_is_not_a_failure(self):
        result = self.assert_outcome(
            "The word green appears here, but no run is described.", "SKIP")
        self.assertNotEqual(result["outcome"], "FAIL")

    def test_a_claim_with_no_observation_is_unverifiable_not_a_pass(self):
        # The defect this replaces: `claims=1 but none could be checked` was a
        # SKIP, so a required check that verified nothing stayed green and could
        # not be told apart from one that had verified the body.
        result = self.assert_outcome("All checks pass.", "UNVERIFIABLE")
        self.assertEqual(
            result["line"],
            "UNVERIFIABLE: pr-claim-check: claims=1 checked=0 unverifiable=1; "
            "claim 1 CHECK_GREEN claimed='all checks green' unobserved: no "
            "checks recorded at the head commit")
        assert_one_rows(self, (
            ('result["line"].startswith(PASS_PREFIX)', self.assertFalse, lambda: result["line"].startswith(PASS_PREFIX)),
            ('result["line"].startswith(SKIP_PREFIX)', self.assertFalse, lambda: result["line"].startswith(SKIP_PREFIX)),
            ('result["line"].startswith(UNVERIFIABLE_PREFIX)', self.assertTrue, lambda: result["line"].startswith(UNVERIFIABLE_PREFIX)),
        ))
        # Actionable: the hint names the two ways to make the claim observable.
        assert_rows(self, (
            ('"Commit tested"', self.assertIn, lambda: "Commit tested", lambda: result["hint"]),
            ('"tools/qa/pr_claim_check.py"', self.assertIn, lambda: "tools/qa/pr_claim_check.py", lambda: result["hint"]),
            ('str(PR_NUMBER)', self.assertIn, lambda: str(PR_NUMBER), lambda: result["hint"]),
        ))

    def test_unverifiable_claims_are_listed_bounded(self):
        result = self.assert_outcome(
            "7 tests passed, 8 tests passed, 9 tests passed, all checks pass, "
            "12 test cases passed, and guest verification ran on the vm.",
            "UNVERIFIABLE")
        self.assertIn("checked=0", result["line"])
        self.assertEqual(result["line"].count("claim "), 3, result["line"])
        self.assertIn("more unverifiable claim(s)", result["line"])

    def test_a_contradicted_claim_still_fails_beside_an_unverifiable_one(self):
        # The contradicted path is untouched: one claim this job can compare
        # fails the gate, and the claim it cannot compare neither rescues it nor
        # rewrites the fixed FAIL line.
        result = self.assert_outcome(
            "Commit tested: `%s`\n\nAll checks pass." % OTHER, "FAIL")
        self.assertEqual(
            result["line"],
            "FAIL: pr-claim-check: claims=2 contradicted=1; claim 2 "
            "COMMIT_SHA claimed='%s' observed='%s'" % (OTHER, HEAD))
        self.assertNotIn("UNVERIFIABLE", result["line"])

    def test_merge_sentence_about_another_pull_request_is_not_a_failure(self):
        result = self.assert_outcome(
            "The train halted while PR #895 had in fact merged at "
            "21:54:33Z.", "SKIP")
        self.assertIn("NO_CLAIMS", result["line"])

    # ---- FAIL: contradicted claims ------------------------------------

    def test_fail_when_the_claimed_commit_is_not_the_head(self):
        result = self.assert_outcome("Commit tested: `%s`" % OTHER, "FAIL")
        self.assertEqual(
            result["line"],
            "FAIL: pr-claim-check: claims=1 contradicted=1; claim 1 "
            "COMMIT_SHA claimed='%s' observed='%s'" % (OTHER, HEAD))

    def test_fail_line_format_is_fixed(self):
        result = self.check(self.event_env("Commit tested: `%s`" % OTHER))
        self.assertTrue(result["line"].startswith(FAIL_PREFIX))
        self.assertIn("contradicted=1", result["line"])
        self.assertIn("claim 1 COMMIT_SHA", result["line"])

    def test_fail_when_a_body_claims_the_open_pr_merged(self):
        result = self.assert_outcome("This PR is merged.", "FAIL")
        self.assertIn("MERGE", result["line"])
        self.assertIn("state=OPEN", result["line"])

    def test_a_merged_pr_with_a_timestamp_passes_a_merge_claim(self):
        self.assert_outcome(
            "This PR is merged.", "PASS", state="closed",
            merged_at="2026-12-04T10:00:00Z")

    # ---- invocation paths ---------------------------------------------

    def test_body_file_and_metadata_are_accepted(self):
        body = self.root / "body.md"
        body.write_text("Commit tested: `%s`" % HEAD, encoding="utf-8")
        result = self.assert_env_outcome({
            "PR_CLAIM_CHECK_BODY_FILE": str(body),
            "PR_CLAIM_CHECK_PR": str(PR_NUMBER),
            "PR_CLAIM_CHECK_HEAD_SHA": HEAD,
            "PR_CLAIM_CHECK_STATE": "OPEN",
        }, "PASS")

    def test_direct_body_environment_variable_is_accepted(self):
        result = self.assert_env_outcome({
            "PR_CLAIM_CHECK_BODY": "Commit tested: `%s`" % OTHER,
            "PR_CLAIM_CHECK_PR": str(PR_NUMBER),
            "PR_CLAIM_CHECK_HEAD_SHA": HEAD,
        }, "FAIL")
        self.assertIn("COMMIT_SHA", result["line"])

    def test_body_file_without_a_pr_number_is_a_skip(self):
        body = self.root / "body.md"
        body.write_text("Renames a constant.", encoding="utf-8")
        result = self.assert_env_outcome({"PR_CLAIM_CHECK_BODY_FILE": str(body)},
                                         "SKIP")
        self.assertIn("PR_CLAIM_CHECK_PR", result["line"])

    def test_body_file_without_a_head_sha_is_a_skip(self):
        body = self.root / "body.md"
        body.write_text("Commit tested: `%s`" % HEAD, encoding="utf-8")
        result = self.assert_env_outcome({
            "PR_CLAIM_CHECK_BODY_FILE": str(body),
            "PR_CLAIM_CHECK_PR": str(PR_NUMBER),
        }, "SKIP")
        self.assertIn("PR_CLAIM_CHECK_HEAD_SHA", result["line"])
        self.assertNotIn("FAIL", result["line"])


class GateHostTests(_EventRoot):
    """On a gate host missing input is a defect; a developer host may skip."""

    def test_missing_body_fails_on_github_actions(self):
        result = self.assert_env_outcome(dict(GATE_HOST), "FAIL")
        self.assertTrue(result["line"].startswith(INPUT_FAIL))
        self.assertIn("GITHUB_EVENT_PATH", result["line"])

    def test_missing_body_file_fails_on_github_actions(self):
        result = cf.check_pr_claims(environ={
            "GITHUB_ACTIONS": "1",
            "GITHUB_EVENT_NAME": "pull_request",
            "PR_CLAIM_CHECK_BODY_FILE": str(self.root / "absent.md"),
            "PR_CLAIM_CHECK_PR": str(PR_NUMBER),
            "PR_CLAIM_CHECK_HEAD_SHA": HEAD,
        })
        assert_rows(self, (
            ('result["outcome"]', self.assertEqual, lambda: result["outcome"], lambda: "FAIL"),
            ('"absent.md"', self.assertIn, lambda: "absent.md", lambda: result["line"]),
            ('"unreadable"', self.assertIn, lambda: "unreadable", lambda: result["line"]),
        ))

    def test_a_push_build_skips_instead_of_failing(self):
        # A push build has no pull request; failing there would red every push
        # to an integration branch for a check with nothing to check.
        result = cf.check_pr_claims(environ={
            "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"})
        self.assertEqual(result["outcome"], "SKIP")
        self.assertFalse(cf.claim_required(
            {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"}))

    def test_require_environment_variable_fails_closed_without_actions(self):
        result = self.assert_env_outcome({"CANOPY_REQUIRE_PR_CLAIM": "1"},
                                         "FAIL")
        self.assertTrue(result["line"].startswith(INPUT_FAIL))

    def test_empty_body_fails_on_github_actions(self):
        environ = dict(GATE_HOST)
        environ.update(self.event_env(""))
        result = self.assert_env_outcome(environ, "FAIL")
        self.assertIn("empty body", result["line"])

    def test_malformed_event_fails_on_github_actions(self):
        path = self.root / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        result = cf.check_pr_claims(environ={
            "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_EVENT_PATH": str(path)})
        self.assertEqual(result["outcome"], "FAIL")
        self.assertIn("unreadable or not JSON", result["line"])

    def test_a_truthful_claim_still_passes_on_a_gate_host(self):
        environ = dict(GATE_HOST)
        environ.update(self.event_env("Commit tested: `%s`" % HEAD))
        self.assert_env_outcome(environ, "PASS")

    def test_strict_mode_fails_an_unverifiable_claim(self):
        # The escape hatch for a job that *can* observe: without it this body is
        # UNVERIFIABLE, and an owner may decide that is not good enough.
        environ = dict(GATE_HOST)
        environ[cf.CLAIM_REQUIRE_OBSERVABLE_ENV] = "1"
        environ.update(self.event_env("All checks pass."))
        result = cf.check_pr_claims(environ=environ)
        self.assertEqual(result["outcome"], "FAIL")
        self.assertTrue(result["line"].startswith(FAIL_PREFIX))
        assert_rows(self, (
            ('"checked=0"', self.assertIn, lambda: "checked=0", lambda: result["line"]),
            ('cf.CLAIM_REQUIRE_OBSERVABLE_ENV + "=1"', self.assertIn, lambda: cf.CLAIM_REQUIRE_OBSERVABLE_ENV + "=1", lambda: result["line"]),
            ('"contradicted=1"', self.assertNotIn, lambda: "contradicted=1", lambda: result["line"]),
        ))

    def test_the_demand_for_an_observable_claim_is_off_by_default(self):
        assert_one_rows(self, (
            ('cf.claim_observable_required({})', self.assertFalse, lambda: cf.claim_observable_required({})),
            ('cf.claim_observable_required(dict(GATE_HOST))', self.assertFalse, lambda: cf.claim_observable_required(dict(GATE_HOST))),
            ('cf.claim_observable_required(\n            {cf.CLAIM_REQUIRE_OBSERVABLE_ENV: "1"})', self.assertTrue, lambda: cf.claim_observable_required(
            {cf.CLAIM_REQUIRE_OBSERVABLE_ENV: "1"})),
            ('cf.claim_observable_required(\n            {cf.CLAIM_REQUIRE_OBSERVABLE_ENV: "yes"})', self.assertFalse, lambda: cf.claim_observable_required(
            {cf.CLAIM_REQUIRE_OBSERVABLE_ENV: "yes"})),
        ))

    def test_a_developer_host_still_skips(self):
        self.assertEqual(cf.check_pr_claims(environ={})["outcome"], "SKIP")
        assert_one_rows(self, (
            ('cf.claim_required({})', self.assertFalse, lambda: cf.claim_required({})),
            ('cf.claim_required(dict(GATE_HOST))', self.assertTrue, lambda: cf.claim_required(dict(GATE_HOST))),
            ('cf.claim_required({"CANOPY_REQUIRE_PR_CLAIM": "1"})', self.assertTrue, lambda: cf.claim_required({"CANOPY_REQUIRE_PR_CLAIM": "1"})),
            ('cf.claim_required({"GITHUB_ACTIONS": "true"})', self.assertFalse, lambda: cf.claim_required({"GITHUB_ACTIONS": "true"})),
        ))


class GateWiringTests(unittest.TestCase):
    """``run_gate`` prints the claim line and stops before any step on FAIL."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        write_shape_files(self.root, cf.REQUIRED, cf.TAGLINE)

    def _event(self, body, **kwargs):
        path = self.root / "event.json"
        path.write_text(json.dumps(pull_event(body, **kwargs)), encoding="utf-8")
        return {"GITHUB_EVENT_PATH": str(path)}

    def _report(self):
        return {"tests": [{"id": "test_demo.Demo.test_a", "outcome": "success",
                           "seconds": 0.01, "message": ""}],
                "problems": [], "jobs": 1, "elapsed": 1.0, "serial": []}

    def _run(self, environ, runner=None, check_claims=True):
        buffer = io.StringIO()
        runner = runner or FakeShardedRunner(self._report())
        code = cf.run_gate(
            self.root,
            steps=(suite_step(),),
            runner=runner,
            log_dir=self.root,
            out=buffer,
            lock_path=self.root / "gate.lock",
            check_claims=check_claims,
            environ=environ,
            discover=lambda _root: (["test_demo.Demo.test_a"], "", 0.1),
        )
        return code, buffer.getvalue(), runner

    def test_local_run_prints_skip_and_still_passes(self):
        code, text, runner = self._run({})
        self.assertEqual(code, 0, text)
        assert_rows(self, (
            ('SKIP_PREFIX', self.assertIn, lambda: SKIP_PREFIX, lambda: text),
            ('PASS_PREFIX', self.assertNotIn, lambda: PASS_PREFIX, lambda: text),
            ('"PASS: foundation files"', self.assertIn, lambda: "PASS: foundation files", lambda: text),
            ('runner.calls', self.assertEqual, lambda: runner.calls, lambda: [cf.SUITE_STEP]),
        ))

    def test_an_unverifiable_claim_is_loud_and_the_suite_still_runs(self):
        code, text, runner = self._run(self._event("All checks pass."))
        self.assertEqual(code, 0, text)
        assert_rows(self, (
            ('UNVERIFIABLE_PREFIX + "claims=1 checked=0 unverifiable=1"', self.assertIn, lambda: UNVERIFIABLE_PREFIX + "claims=1 checked=0 unverifiable=1", lambda: text),
            ('PASS_PREFIX', self.assertNotIn, lambda: PASS_PREFIX, lambda: text),
            ('SKIP_PREFIX', self.assertNotIn, lambda: SKIP_PREFIX, lambda: text),
        ))
        # The last line -- what `tail` and a reviewer see -- carries the fact
        # that this green run checked none of the body's claims.
        tail = text.strip().splitlines()[-1]
        assert_rows(self, (
            ('"PASS: foundation files"', self.assertIn, lambda: "PASS: foundation files", lambda: tail),
            ('"pr-claim-check UNVERIFIABLE: none of the 1 claim(s)"', self.assertIn, lambda: "pr-claim-check UNVERIFIABLE: none of the 1 claim(s)", lambda: tail),
            ('runner.calls', self.assertEqual, lambda: runner.calls, lambda: [cf.SUITE_STEP]),
        ))

    def test_the_unverifiable_claim_reaches_the_run_page_and_the_record(self):
        record = self.root / "out" / "pr-claim-report.json"
        summary = self.root / "summary.md"
        summary.write_text("", encoding="utf-8")
        environ = dict(GATE_HOST)
        environ.update(self._event("All checks pass."))
        environ.update({"GITHUB_STEP_SUMMARY": str(summary),
                        cf.CLAIM_RECORD_ENV: str(record)})
        code, text, _ = self._run(environ)
        self.assertEqual(code, 0, text)
        self.assertIn("::warning title=pr-claim-check: no claim was checked::",
                      text)
        payload = json.loads(record.read_text(encoding="utf-8"))
        assert_rows(self, (
            ('payload["outcome"]', self.assertEqual, lambda: payload["outcome"], lambda: "UNVERIFIABLE"),
            ('payload["counts"]["checked"]', self.assertEqual, lambda: payload["counts"]["checked"], lambda: 0),
            ('payload["counts"]["unverifiable"]', self.assertEqual, lambda: payload["counts"]["unverifiable"], lambda: 1),
            ('payload["claims"][0]["verdict"]', self.assertEqual, lambda: payload["claims"][0]["verdict"], lambda: "UNVERIFIABLE"),
            ('payload["head_sha"]', self.assertEqual, lambda: payload["head_sha"], lambda: HEAD),
            ('"pr-claim-check: UNVERIFIABLE"', self.assertIn, lambda: "pr-claim-check: UNVERIFIABLE", lambda: summary.read_text(encoding="utf-8")),
        ))

    def test_the_record_defaults_to_the_runner_temp_directory(self):
        environ = self._event("All checks pass.")
        environ[cf.CLAIM_RECORD_TEMP_ENV] = str(self.root / "runner-temp")
        code, text, _ = self._run(environ)
        self.assertEqual(code, 0, text)
        self.assertTrue(
            (self.root / "runner-temp" / cf.CLAIM_RECORD_NAME).is_file())

    def test_a_claim_free_body_still_says_no_claims(self):
        code, text, runner = self._run(
            self._event("Renames a constant. No behaviour change."))
        self.assertEqual(code, 0, text)
        assert_rows(self, (
            ('"NO_CLAIMS"', self.assertIn, lambda: "NO_CLAIMS", lambda: text),
            ('"UNVERIFIABLE"', self.assertNotIn, lambda: "UNVERIFIABLE", lambda: text),
            ('runner.calls', self.assertEqual, lambda: runner.calls, lambda: [cf.SUITE_STEP]),
        ))

    def test_a_truthful_claim_prints_pass_and_runs_the_suite(self):
        code, text, runner = self._run(
            self._event("Commit tested: `%s`" % HEAD))
        self.assertEqual(code, 0, text)
        self.assertIn(PASS_PREFIX + "claims=1", text)
        self.assertEqual(runner.calls, [cf.SUITE_STEP])

    def test_a_contradicted_claim_fails_before_any_step(self):
        runner = FakeShardedRunner(self._report())
        code, text, _ = self._run(
            self._event("Commit tested: `%s`" % OTHER), runner)
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: 1),
            ('FAIL_PREFIX + "claims=1 contradicted=1"', self.assertIn, lambda: FAIL_PREFIX + "claims=1 contradicted=1", lambda: text),
            ('"FAIL: foundation gate is RED"', self.assertIn, lambda: "FAIL: foundation gate is RED", lambda: text),
        ))
        self.assertEqual(runner.calls, [], "no step may run when the claim fails")

    def test_a_gate_host_without_a_body_fails_before_any_step(self):
        runner = FakeShardedRunner(self._report())
        code, text, _ = self._run(dict(GATE_HOST), runner)
        assert_rows(self, (
            ('code', self.assertEqual, lambda: code, lambda: 1),
            ('INPUT_FAIL', self.assertIn, lambda: INPUT_FAIL, lambda: text),
            ('runner.calls', self.assertEqual, lambda: runner.calls, lambda: []),
        ))

    def test_a_push_build_without_a_body_still_runs_the_suite(self):
        runner = FakeShardedRunner(self._report())
        code, text, _ = self._run(
            {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push"}, runner)
        self.assertEqual(code, 0, text)
        self.assertIn(SKIP_PREFIX, text)
        self.assertEqual(runner.calls, [cf.SUITE_STEP])

    def test_the_check_is_off_for_a_throwaway_root_by_default(self):
        # A ``--root`` that is not this checkout has no pull request, so the
        # check must not consult the environment's GITHUB_EVENT_PATH.
        code, text, _ = self._run({"GITHUB_ACTIONS": "true"}, check_claims=None)
        self.assertEqual(code, 0, text)
        self.assertNotIn("pr-claim-check", text)


class ObservedClient:
    """Stands in for ``GitHubClient`` where ``gh api`` would be shelled out."""

    def __init__(self, runs, logs=None):
        self.runs = runs
        self.logs = logs or {}
        self.sha = None
        self.log_calls = []

    def check_runs(self, sha):
        self.sha = sha
        return list(self.runs)

    def job_log(self, job_id):
        self.log_calls.append(job_id)
        if job_id not in self.logs:
            raise pcc.ClaimCheckError("job log %d is unreadable" % job_id)
        return self.logs[job_id]


class CliClient(ObservedClient):
    """The CLI's client: a finished pull request plus its finished checks."""

    def __init__(self, body, runs, logs=None):
        super().__init__(runs, logs)
        self.body = body

    def pull_request(self, number):
        return {"number": number, "state": "OPEN", "mergedAt": None,
                "draft": False, "headSha": HEAD, "body": self.body,
                "url": "https://example.invalid/pull/%d" % number}


def check_run(name="foundation", status="completed", conclusion="success",
              job_id=146303033633, sha=None, summary=""):
    """One entry in the shape ``GitHubClient.check_runs`` returns."""
    return {"name": name, "status": status, "conclusion": conclusion,
            "head_sha": sha, "job_id": job_id, "summary": summary, "text": ""}


SUITE_LOG = ("STEP suite: ok (169.1s) — 4 shard(s), 10549 tests run, "
             "1 failed, 108 skipped\n")


class ObservedInCiTests(unittest.TestCase):
    """The CI path reads the head when it may, and says why when it may not.

    ``GITHUB_ACTIONS`` is the only switch: a developer host keeps the offline
    path, so nothing here changes what ``tools/qa/pr_claim_check.py`` prints.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        original = cf._claim_client
        self.addCleanup(setattr, cf, "_claim_client", original)

    def event_env(self, body, **kwargs):
        path = self.root / "event.json"
        path.write_text(json.dumps(pull_event(body, **kwargs)),
                        encoding="utf-8")
        return {"GITHUB_EVENT_PATH": str(path)}

    def ci_env(self, body, **kwargs):
        env = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request",
               "GH_TOKEN": "test-token"}
        env.update(self.event_env(body, **kwargs))
        return env

    def use(self, runs, logs=None):
        client = ObservedClient(runs, logs)
        cf._claim_client = lambda _pcc, _repo, _timeout: client
        return client

    # ---- observations present: the claim is checked --------------------

    def test_a_named_check_and_the_suite_count_are_checked_when_observable(self):
        # The post-suite job: foundation has finished, so its verdict and the
        # count line in its log are readable -- and the count is written as
        # `N tests run`, the sharded dialect, not unittest's `Ran N tests`.
        self.use([check_run("foundation"), check_run(
            "claims", status="in_progress", conclusion=None)],
            logs={146303033633: SUITE_LOG})
        result = cf.check_pr_claims(environ=self.ci_env(
            "`foundation` -> PASS\n\n10549 tests."))
        self.assertEqual(result["outcome"], "PASS", result["line"])
        self.assertEqual(
            result["line"],
            "PASS: pr-claim-check: claims=2 contradicted=0 unverifiable=0")
        self.assertTrue(result["report"]["observable"]["provisional"])
        self.assertEqual(result["report"]["observable"]["test_counts"],
                         [10549])

    def test_the_in_run_aggregate_is_unverifiable_not_contradicted(self):
        # The gate runs inside the run that produces the checks: its own entry
        # is in flight.  Reading that as a failure would fail every body that
        # says "all checks pass", so it is reported open instead.
        self.use([check_run("foundation"),
                  check_run("qt-evidence", status="in_progress",
                            conclusion=None)])
        result = cf.check_pr_claims(environ=self.ci_env("All checks pass."))
        assert_rows(self, (
            ('result["outcome"]', self.assertEqual, lambda: result["outcome"], lambda: "UNVERIFIABLE"),
            ('"1 of 2 check(s) at the head had not finished"', self.assertIn, lambda: "1 of 2 check(s) at the head had not finished", lambda: result["line"]),
            ('"CONTRADICTED"', self.assertNotIn, lambda: "CONTRADICTED", lambda: result["line"]),
            ('"GH_TOKEN read 2 check run(s)"', self.assertIn, lambda: "GH_TOKEN read 2 check run(s)", lambda: result["hint"]),
            ('"unfinished check is not a failed one"', self.assertIn, lambda: "unfinished check is not a failed one", lambda: result["hint"]),
        ))

    def test_a_suite_total_is_not_refuted_by_another_jobs_module_count(self):
        # Measured on this pull request: the pins job's check summary carries
        # "Ran 9 tests", so an in-run read sees a count of 9.  A body claiming
        # the suite total is not refuted by that -- the suite's own line is
        # written when the job that prints it ends.
        self.use([check_run("foundation"),
                  check_run("pins", summary="Ran 9 tests")])
        result = cf.check_pr_claims(environ=self.ci_env("10549 tests."))
        self.assertEqual(result["outcome"], "UNVERIFIABLE", result["line"])
        self.assertIn("the sharded suite count line is not readable",
                      result["line"])

    def test_a_suite_total_below_the_read_sharded_line_is_contradicted(self):
        # Once the suite's log exists, the comparison is real again: a larger
        # claim cannot have come from the head.
        self.use([check_run("foundation")], logs={146303033633: SUITE_LOG})
        result = cf.check_pr_claims(environ=self.ci_env("20000 tests."))
        self.assertEqual(result["outcome"], "FAIL")
        self.assertIn("contradicted=1", result["line"])

    # ---- observations absent: the chosen verdict, with the reason ------

    def test_no_token_is_named_as_the_reason_not_a_missing_head(self):
        # Before this, the line said "no checks recorded at the head commit"
        # whether the head had none or the job was not allowed to look.  Those
        # are different facts and the gate now prints the true one.
        environ = dict(GATE_HOST)
        environ.update(self.event_env("All checks pass."))
        result = cf.check_pr_claims(environ=environ)
        assert_rows(self, (
            ('result["outcome"]', self.assertEqual, lambda: result["outcome"], lambda: "UNVERIFIABLE"),
            ('"no API token is in this job"', self.assertIn, lambda: "no API token is in this job", lambda: result["line"]),
            ('"no API token is in this job" #2', self.assertIn, lambda: "no API token is in this job", lambda: result["hint"]),
            ('"no checks recorded at the head commit"', self.assertNotIn, lambda: "no checks recorded at the head commit", lambda: result["line"]),
        ))
        self.assertFalse(result["line"].startswith(PASS_PREFIX))

    def test_a_refused_read_names_the_status_and_never_passes(self):
        class Refused:
            def check_runs(self, sha):
                raise pcc.ClaimCheckError(
                    "gh api returned 1 for the check-runs request "
                    "(gh: Resource not accessible by integration (HTTP 403))")

        cf._claim_client = lambda _pcc, _repo, _timeout: Refused()
        result = cf.check_pr_claims(environ=self.ci_env("All checks pass."))
        assert_rows(self, (
            ('result["outcome"]', self.assertEqual, lambda: result["outcome"], lambda: "UNVERIFIABLE"),
            ('"could not be read"', self.assertIn, lambda: "could not be read", lambda: result["line"]),
            ('"HTTP 403"', self.assertIn, lambda: "HTTP 403", lambda: result["hint"]),
        ))
        self.assertFalse(result["outcome"] == "PASS")

    def test_a_pass_says_why_the_remaining_claims_are_open(self):
        # A PASS with claims=2 and unverifiable=1 is still a green check: the
        # one claim it could not read was not refuted.  When the job tried to
        # read and was refused, the reason is printed with the verdict rather
        # than left to the reader.
        environ = dict(GATE_HOST)
        environ.update(self.event_env(
            "Commit tested: `%s`\n\n10549 tests." % HEAD))
        result = cf.check_pr_claims(environ=environ)
        self.assertEqual(result["outcome"], "PASS", result["line"])
        self.assertIn("no API token is in this job", result["note"])

    # ---- the CLI path is unchanged -------------------------------------

    def test_the_cli_path_reads_a_finished_head_without_provisional(self):
        client = CliClient("All checks pass.\n\n10549 tests.",
                           [check_run("foundation"),
                            check_run("qt-evidence")],
                           logs={146303033633: SUITE_LOG})
        report = pcc.run(client, PR_NUMBER)
        self.assertFalse(report["observable"]["provisional"])
        self.assertEqual(report["observable"]["checks_note"], "")
        self.assertEqual([claim["verdict"] for claim in report["claims"]],
                         [pcc.MATCH, pcc.MATCH])
        text = pcc.render_text(report)
        self.assertIn("match=2 contradicted=0 unverifiable=0", text)
        self.assertIn("read_only=true", text)

    # ---- --claims-only --------------------------------------------------

    def test_claims_only_never_prints_the_foundation_pass(self):
        self.use([check_run("foundation"),
                  check_run("qt-evidence", status="in_progress",
                            conclusion=None)])
        buffer = io.StringIO()
        code = cf.run_gate(self.root, claims_only=True, out=buffer,
                           environ=self.ci_env("All checks pass."))
        text = buffer.getvalue()
        self.assertEqual(code, 0, text)
        assert_rows(self, (
            ('UNVERIFIABLE_PREFIX', self.assertIn, lambda: UNVERIFIABLE_PREFIX, lambda: text),
            ('"CLAIMS-ONLY: no step was run"', self.assertIn, lambda: "CLAIMS-ONLY: no step was run", lambda: text),
            ('"PASS: foundation"', self.assertNotIn, lambda: "PASS: foundation", lambda: text),
        ))


if __name__ == "__main__":
    unittest.main()
